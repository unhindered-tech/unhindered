"""Progress bars said as they change (as screen readers do): "40 percent" each time a bar in the program in front
passes another step (every 10 or 25 percent), and when it is full. Linux: AT-SPI value changes; other systems: not
yet."""
import threading
import time

from PySide6.QtCore import Signal, Slot

from .caret import AtspiCaret   # (the AT-SPI watcher on every system: Windows reads bars through UI Automation)
from .system import PLATFORM

VALUE_EVENT = "object:property-change:accessible-value"
ROLE_PROGRESS_BAR = 42      # AT-SPI's role of a progress bar
MIN_GAP_S = 1.0             # at most one saying a second per bar (a bar that jumps steps is said at the newest)
POLL_S = 0.5                # Windows: how often the window in front's bars are read
FORGET_S = 60               # a bar not heard from this long starts over (the next job's bar at 10 % is said again)


class Steps:
    """Which percentages to say: per bar, each time it reaches another step (and full), not sooner than MIN_GAP_S
    after the last saying of that bar; a bar going back below its last step (a new job) starts over."""

    def __init__(self, step=10):
        self.step = step
        self.bars = {}                          # key -> (last step said, when said)
        self.heard = {}                         # key -> when a value was last heard

    def feed(self, key, percent, now):
        """-> the percentage to say now, or None."""
        percent = max(0, min(100, int(percent)))
        level = 100 if percent >= 100 else percent // self.step * self.step
        last = self.bars.get(key)
        if last is not None and now - self.heard.get(key, now) > FORGET_S:
            last = None
        self.heard[key] = now
        if last is None:
            self.bars[key] = (level, -1e9)      # (the first value heard: where it starts, not news)
            return None
        if level < last[0]:
            self.bars[key] = (level, -1e9)      # (started again)
            return None
        if level == last[0] or (now - last[1] < MIN_GAP_S and level < 100):
            return None
        self.bars[key] = (level, now)
        return level


def percent_of(current, low, high):
    """A value between low and high as a percentage (None when the range is empty)."""
    if high is None or low is None or current is None or high <= low:
        return None
    return (current - low) * 100.0 / (high - low)


class ProgressWatcher(AtspiCaret):
    """said(percent): a progress bar in the program in front reached another step."""
    said = Signal(int)

    def __init__(self, step=10, clock=time.monotonic, **kw):
        super().__init__(**kw)
        self.steps = Steps(step)
        self.clock = clock
        self.roles = {}                         # (service, path) -> its role, asked once

    def start(self):
        if PLATFORM == "windows":
            self.running = True
            threading.Thread(target=self._poll, daemon=True).start()
            return True
        if PLATFORM != "linux":
            self.error = "not on this system yet"
            return False
        if not super().start():
            return False
        from PySide6.QtCore import SLOT
        from PySide6.QtDBus import QDBusMessage
        msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                            "org.a11y.atspi.Registry", "RegisterEvent")
        msg.setArguments([VALUE_EVENT])
        self.bus.call(msg, timeout=2000)
        self.bus.connect("", "", "org.a11y.atspi.Event.Object", "PropertyChange", self, SLOT("_changed(QDBusMessage)"))
        return True

    def _get(self, service, path, interface, name):
        from PySide6.QtDBus import QDBusMessage
        msg = QDBusMessage.createMethodCall(service, path, "org.freedesktop.DBus.Properties", "Get")
        msg.setArguments([interface, name])
        reply = self.bus.call(msg, timeout=500)
        if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
            return None
        got = reply.arguments()[0]
        got = got.variant() if hasattr(got, "variant") else got
        return float(got) if isinstance(got, (int, float)) else None

    def _role(self, service, path):
        key = (service, path)
        if key not in self.roles:
            from PySide6.QtDBus import QDBusMessage
            msg = QDBusMessage.createMethodCall(service, path, "org.a11y.atspi.Accessible", "GetRole")
            reply = self.bus.call(msg, timeout=500)
            a = reply.arguments() if reply.type() == QDBusMessage.ReplyMessage else []
            self.roles[key] = int(a[0]) if a and isinstance(a[0], int) else None
            if len(self.roles) > 500:
                self.roles = {key: self.roles[key]}
        return self.roles[key]

    @Slot("QDBusMessage")
    def _changed(self, m):
        args = m.arguments()
        if not args or str(args[0]) != "accessible-value" or self.bus is None:
            return
        service, path = m.service(), m.path()
        if self.own(service):
            return                              # (this program's own bars: shown already, and asking would wait)
        if self.focused is not None and self.focused[0] != service:
            return                              # (only the program in front)
        if self._role(service, path) != ROLE_PROGRESS_BAR:
            return                              # (sliders and spin boxes change values too)
        v = "org.a11y.atspi.Value"
        p = percent_of(self._get(service, path, v, "CurrentValue"), self._get(service, path, v, "MinimumValue"),
                       self._get(service, path, v, "MaximumValue"))
        if p is None:
            return
        level = self.steps.feed((service, path), p, self.clock())
        if level is not None:
            self.said.emit(level)

    def _poll(self):
        """Windows: the window in front's progress bars, read every POLL_S on the UI Automation thread."""
        from .platforms import winuia
        while getattr(self, "running", False):
            for key, current, low, high in winuia.ask(winuia.progress_bars, 2) or []:
                p = percent_of(current, low, high)
                level = None if p is None else self.steps.feed(key, p, self.clock())
                if level is not None:
                    self.said.emit(level)       # (to the window's thread: a queued signal)
            time.sleep(POLL_S)

    def stop(self):
        self.running = False
        if self.bus is not None:
            from PySide6.QtCore import SLOT
            from PySide6.QtDBus import QDBusMessage
            msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                "org.a11y.atspi.Registry", "DeregisterEvent")
            msg.setArguments([VALUE_EVENT])
            self.bus.call(msg, timeout=1000)
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Object", "PropertyChange", self,
                                SLOT("_changed(QDBusMessage)"))
        super().stop()
