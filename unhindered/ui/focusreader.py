"""Following the keyboard focus everywhere and saying it (focusread.py has what is said): in this app's own windows
through Qt, in other programs through UI Automation (Windows, asked a few times a second on a thread) or AT-SPI's
focus and window events (Linux). said(text) is sent once per new focus or new window in front."""
import os
import threading
import time

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import QApplication

from .. import focusread
from ..system import PLATFORM

POLL_S = 0.15                   # (Windows: how often the focus is asked)


class FocusReader(QObject):
    said = Signal(str)          # the words for a new focus or window (sent in the window's thread)
    _found = Signal(object, object)     # (window title or None, focus info or None) from the asking thread

    def __init__(self):
        super().__init__()
        self.last_key = self.last_window = self.last_title = None
        self.running = False
        self.thread = self.watcher = None
        self.error = None
        self._found.connect(self._tell)

    def start(self):
        """Start following; False (and self.error) when other programs cannot be followed here (this app's own
        windows are said in any case)."""
        self.running = True
        app = QApplication.instance()
        if app is not None and hasattr(app, "focusChanged"):       # (a window-less helper has no focus of its own)
            app.focusChanged.connect(self._own_focus)
        if PLATFORM == "windows":
            self.thread = threading.Thread(target=self._poll_windows, name="focus reader", daemon=True)
            self.thread.start()
            return True
        if PLATFORM == "linux":
            self.watcher = _AtspiFocus(self)
            if self.watcher.start():
                return True
            self.error, self.watcher = self.watcher.error, None
            return False
        self.error = "not on this system"
        return False

    def stop(self):
        self.running = False
        app = QApplication.instance()
        if app is not None and hasattr(app, "focusChanged"):
            try:
                app.focusChanged.disconnect(self._own_focus)
            except (RuntimeError, TypeError):
                pass
        if self.watcher is not None:
            self.watcher.stop()
            self.watcher = None

    # -- this app's own windows ---------------------------------------------------------------------------------
    def _own_focus(self, old, new):
        if new is not None and self.running:
            window = new.window()
            title = window.windowTitle() if window is not None else ""
            self._tell(title if window is not None and ("qt", id(window)) != self.last_window else None,
                       focusread.qt_info(new), ("qt", id(window)) if window is not None else None)

    # -- other programs -----------------------------------------------------------------------------------------
    def _poll_windows(self):
        from ..platforms import winuia
        while self.running:
            hwnd, title = winuia.front_window()
            info = winuia.ask(winuia.focus_info, 1.0) if winuia.front_pid() != os.getpid() else None
            if info is not None:
                self._found.emit((hwnd, title), info)
            time.sleep(POLL_S)

    @Slot(object, object)
    def _tell(self, window, info, window_key=None):
        """A window (title, or (key, title) from another program) and what has the focus -> said when new."""
        if not self.running:
            return
        words = []
        if isinstance(window, tuple):
            window_key, window = window
        if window_key is not None and window_key != self.last_window:
            self.last_window = window_key
            if window and window != self.last_title:        # (Windows' desktop: two windows of one title)
                words.append(window)
            self.last_title = window
        key = focusread.key_of(info)
        if info is not None and key != self.last_key:
            self.last_key = key
            text = focusread.describe(info)
            if text and text != (words[0] if words else None):
                words.append(text)
        if words:
            self.said.emit(". ".join(words))


def _AtspiFocus(reader):
    """Linux: AT-SPI's focus events (and the window in front) for the reader; the questions on a thread."""
    from ..caret import ActiveWindow

    class AtspiFocus(ActiveWindow):
        @Slot("QDBusMessage")
        def _state(self, m):
            super()._state(m)
            args = m.arguments()
            if len(args) >= 2 and str(args[0]) == "focused" and int(args[1]) == 1 and not self.own(m.service()):
                service, path, address = m.service(), m.path(), self.address
                window = self.window

                def ask():
                    info = focusread.atspi_info(address, service, path, self.run)
                    w = ((window[0], window[1]), window[3]) if window is not None else None
                    reader._found.emit(w, info)
                threading.Thread(target=ask, daemon=True).start()
    return AtspiFocus()
