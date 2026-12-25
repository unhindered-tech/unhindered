"""The desktop's own screen magnifier, switched on/off by a binding (e.g. raising
the eyebrows twice); head movement then moves it around the screen.

Cinnamon (and GNOME) have a full-screen magnifier that follows the mouse pointer, so the head
pointer moves the zoomed view by itself. Switched through gsettings (dconf over a Unix socket, no
network): mag-factor first, then screen-magnifier-enabled. Runs in a thread so the camera loop
does not wait. The current state is read back each time, so a keyboard toggle stays in sync.
When the tracker exits it switches the zoom off again if it switched it on (not on End: the zoom
still follows your own mouse then).
"""
import shutil
import subprocess
import threading
import time

SCHEMAS = {"cinnamon": ("org.cinnamon.desktop.a11y.applications", "org.cinnamon.desktop.a11y.magnifier"),
           "gnome": ("org.gnome.desktop.a11y.applications", "org.gnome.desktop.a11y.magnifier")}
SAME_AS = {"unity": "gnome", "budgie": "gnome", "": None}      # desktops that use another's magnifier settings


def _run(*args):
    return subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5)


def schemas(desktop=None):
    """(applications schema, magnifier schema) of the desktop running now, or None (no full-screen magnifier there).
    By the running desktop: Linux Mint installs Cinnamon's settings in its MATE and Xfce editions too, where switching
    them does nothing. An unknown desktop: the first set that is installed."""
    from .system import desktop as running
    if not shutil.which("gsettings"):
        return None
    d = running() if desktop is None else desktop
    d = SAME_AS.get(d, d)
    if d is not None and d not in SCHEMAS:
        return None
    have = set(_run("list-schemas").stdout.split())
    pick = [SCHEMAS[d]] if d else list(SCHEMAS.values())
    return next((s for s in pick if set(s) <= have), None)


# Xfce: its window manager (xfwm4) zooms the whole screen around the pointer with a modifier key + the mouse wheel
# (needs its compositor). Zoom after N wheel notches, measured on Linux Mint 22.3's Xfce (xfwm4 4.18; the first notch
# changes nothing); wheel down enough always goes back to 1x.
XFCE_NOTCHES = ((1.0, 1), (1.14, 2), (1.44, 5), (2.0, 8), (2.64, 10), (4.0, 12), (5.0, 15))
XFCE_OUT = 60                           # notches down: back to 1x from any zoom
MODIFIER_KEYS = {"alt": 56, "super": 125, "control": 29, "shift": 42}
NOTCH_S = 0.03                          # between notches


def xfce_notches(zoom):
    """Wheel notches for (about) this zoom (the nearest measured one at or below it, so never more than asked)."""
    return max([n for z, n in XFCE_NOTCHES if z <= zoom + 0.05] or [1])


def _xfconf(prop):
    r = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", prop], capture_output=True, text=True, timeout=5)
    return r.stdout.strip() if r.returncode == 0 else None


class XfceZoom:
    """Xfce's own full-screen zoom, through the virtual mouse and keyboard: the modifier held, the wheel turned. The zoom
    cannot be read back: what was sent is remembered (on, notches)."""

    def __init__(self, device):
        self.device = device
        self.on = False
        self.notches = 0
        self.error = None

    def usable(self):
        """Whether the zoom can work here (its setting and the compositor on): else .error says why."""
        if not shutil.which("xfconf-query"):
            self.error = "xfconf-query is missing"
        elif _xfconf("/general/zoom_desktop") == "false":
            self.error = "zooming is switched off in Xfce's window manager settings (Accessibility)"
        elif _xfconf("/general/use_compositing") == "false":
            self.error = "Xfce's compositor is off (needed for its zoom): Window Manager Tweaks, Compositor"
        else:
            self.error = None
        return self.error is None

    def _turn(self, notches):
        key = MODIFIER_KEYS.get((_xfconf("/general/easy_click") or "Alt").lower(), 56)
        d = self.device
        d.button(True, key)
        time.sleep(0.05)
        try:
            for _ in range(abs(notches)):
                d.wheel(120 if notches > 0 else -120, 1 if notches > 0 else -1)
                time.sleep(NOTCH_S)
        finally:
            time.sleep(0.05)
            d.button(False, key)

    def toggle(self, zoom):
        if self.on:
            self._turn(-XFCE_OUT)
            self.on, self.notches = False, 0
        else:
            self.notches = xfce_notches(zoom)
            self._turn(self.notches)
            self.on = True
        return self.on

    def set_zoom(self, zoom):
        if self.on:
            want = xfce_notches(zoom)
            if want != self.notches:
                self._turn(want - self.notches)
                self.notches = want

    def off(self):
        if self.on:
            self.toggle(0)


class Magnifier:
    def __init__(self, device=None):
        self.schemas = None
        self.on = False                     # last known state (for the live panel)
        self._lock = threading.Lock()
        self.device = device                # the virtual mouse / keyboard (Xfce's zoom is steered with it)
        self.xfce = None

    def toggle(self, zoom):
        threading.Thread(target=self._toggle, args=(zoom,), daemon=True).start()

    def _xfce(self):
        """Xfce's zoom when that is the desktop and the device is there, else None."""
        from .system import desktop
        if self.xfce is None and self.device is not None and desktop() == "xfce":
            self.xfce = XfceZoom(self.device)
        return self.xfce

    def _toggle(self, zoom):
        with self._lock:
            try:
                x = self._xfce()
                if x is not None:
                    if not x.on and not x.usable():
                        print("unhindered: magnifier: %s" % x.error, flush=True)
                        return
                    self.on = x.toggle(zoom)
                    print("unhindered: magnifier", "on (%.1fx, Xfce)" % zoom if self.on else "off", flush=True)
                    return
                if self.schemas is None:
                    self.schemas = schemas() or ()
                if not self.schemas:
                    print("unhindered: this desktop has no full-screen magnifier to switch on (Cinnamon and GNOME have one)",
                          flush=True)
                    return
                apps, mag = self.schemas
                on = _run("get", apps, "screen-magnifier-enabled").stdout.strip() == "true"
                if not on:
                    _run("set", mag, "mag-factor", "%.2f" % zoom)
                _run("set", apps, "screen-magnifier-enabled", "false" if on else "true")
                self.on = not on
                print("unhindered: magnifier", "on (%.1fx)" % zoom if self.on else "off", flush=True)
            except (OSError, subprocess.SubprocessError) as e:
                print("unhindered: magnifier:", e, flush=True)

    def set_zoom(self, zoom):
        """Zoom slider moved while the magnifier is open (ours): apply it now, in a thread."""
        def run():
            with self._lock:
                if self.xfce is not None:
                    self.xfce.set_zoom(zoom)
                elif self.on and self.schemas:
                    try:
                        _run("set", self.schemas[1], "mag-factor", "%.2f" % zoom)
                    except (OSError, subprocess.SubprocessError) as e:
                        print("unhindered: magnifier:", e, flush=True)
        threading.Thread(target=run, daemon=True).start()

    def off_if_ours(self):
        """Tracker stopping: if a gesture switched the zoom on, switch it off again (nothing would
        move it any more). Waits for it, so it also happens when the process exits right after."""
        with self._lock:
            if self.xfce is not None and self.xfce.on:
                self.xfce.off()
                self.on = False
                print("unhindered: magnifier off (tracker stopped)", flush=True)
                return
            if not (self.on and self.schemas):
                return
            try:
                _run("set", self.schemas[0], "screen-magnifier-enabled", "false")
                self.on = False
                print("unhindered: magnifier off (tracker stopped)", flush=True)
            except (OSError, subprocess.SubprocessError) as e:
                print("unhindered: magnifier:", e, flush=True)


# other operating systems: their own parts (unhindered/platforms/; Linux keeps the code above)
from .system import backend as _backend  # noqa: E402
if _backend() is not None:
    Magnifier = _backend().Magnifier
