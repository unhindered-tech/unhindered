"""Something is loading: a small spinner with a few words in the header, so a wait is never a frozen-looking window.

Only for waits that are felt: a task shows the indicator when it is still going after SHOW_AFTER_MS (quick ones never
do), and once shown it stays at least MIN_SHOWN_MS (no flicker). Tasks have a key; several at once show the newest's
words. Work that can run in a thread does (run(): the spinner turns meanwhile); work that has to happen in the window's
thread (a new style sheet for the whole app) shows the words first (blocking()) and then holds the window.

Module functions (begin, end, run, blocking) act on the window's indicator once it exists (INDICATOR); before that,
or in checks without a window, they still run the work and show nothing.
"""
import threading
import time
from contextlib import contextmanager

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from . import theme

SHOW_AFTER_MS = 400       # a task shorter than this shows nothing
MIN_SHOWN_MS = 500        # once shown, at least this long
TURN_MS = 40              # the spinner's frame time (25 a second)
INDICATOR = None          # the window's Indicator (set by the window)


class Spinner(QWidget):
    """A turning arc, as tall as a line of text; it only animates while shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle = 0
        self.timer = QTimer(self, interval=TURN_MS)
        self.timer.timeout.connect(self._turn)
        size = max(16, round(self.fontMetrics().height() * 1.1))
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def _turn(self):
        self.angle = (self.angle + 30) % 360
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = max(2.0, self.width() / 8)
        r = QRectF(w, w, self.width() - 2 * w, self.height() - 2 * w)
        p.setPen(QPen(QColor(theme.EDGE), w))
        p.drawEllipse(r)
        pen = QPen(QColor(theme.ACCENT), w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self.angle * 16, 100 * 16)    # (a quarter-and-a-bit of the ring, going round)


class Indicator(QWidget):
    """The spinner and the words of the newest task still going; hidden while nothing (long enough) is."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.spinner = Spinner()
        self.text = QLabel()
        self.text.setObjectName("faint")
        lay.addWidget(self.spinner)
        lay.addWidget(self.text)
        self.tasks = {}                         # key -> (words, since when)
        self.shown_at = None
        self.last_announcement = None           # (for checks)
        self._show_timer = QTimer(self, singleShot=True)
        self._show_timer.timeout.connect(self._update)
        self._hide_timer = QTimer(self, singleShot=True)
        self._hide_timer.timeout.connect(self._update)
        self.hide()

    def begin(self, key, words):
        self.tasks[key] = (words, time.monotonic())
        self._update()

    def end(self, key):
        self.tasks.pop(key, None)
        self._update()

    def now(self, key, words):
        """Shown at once and drawn before returning (the work after it holds the window)."""
        self.tasks[key] = (words, time.monotonic() - SHOW_AFTER_MS / 1000)
        self._update()
        if self.window().isVisible():           # (laid out and drawn now: no input is taken meanwhile)
            from PySide6.QtCore import QEventLoop
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)

    def _update(self):
        now = time.monotonic()
        due = [(since, words) for words, since in self.tasks.values() if now - since >= SHOW_AFTER_MS / 1000 - 0.005]
        if due:
            words = max(due)[1]
            if self.text.text() != words:
                self.text.setText(words)
                self.setAccessibleName(words)
                self.setToolTip(words)
            if not self.isVisible():
                self.shown_at = now
                self.show()
                self._announce(words)
        elif self.tasks:                        # (still going, not long enough yet)
            soonest = min(since for _, since in self.tasks.values())
            self._show_timer.start(max(1, round((soonest + SHOW_AFTER_MS / 1000 - now) * 1000)))
        if not self.tasks:
            self._show_timer.stop()
            if self.isVisible():
                left = MIN_SHOWN_MS / 1000 - (now - (self.shown_at or now))
                if left > 0:
                    self._hide_timer.start(max(1, round(left * 1000)))
                else:
                    self.hide()

    def _announce(self, words):
        """Screen readers say that something is loading (politely: they finish what they are saying first)."""
        from .badge import announce
        announce(self, words)
        self.last_announcement = words


class _Done(QObject):
    """Brings a thread's result back to the window's thread."""
    done = Signal(object)


def begin(key, words):
    if INDICATOR is not None:
        INDICATOR.begin(key, words)


def end(key):
    if INDICATOR is not None:
        INDICATOR.end(key)


def run(key, words, work, then=None):
    """work() in a thread with the indicator going (when it takes long enough); then(result) in the window's thread
    afterwards (result: the exception if work raised one). Call from the window's thread."""
    begin(key, words)
    relay = _Done()

    def finished(result):
        end(key)
        relay.deleteLater()
        if then is not None:
            then(result)
    relay.done.connect(finished, Qt.QueuedConnection)

    def go():
        try:
            result = work()
        except Exception as e:                  # (shown by then(), never a crash in the thread)
            result = e
        try:
            relay.done.emit(result)
        except RuntimeError:                    # (the app quit meanwhile)
            pass
    threading.Thread(target=go, name=key, daemon=True).start()
    return relay


@contextmanager
def blocking(key, words):
    """Work that holds the window (only where it cannot be helped): the words are shown and drawn first."""
    if INDICATOR is not None:
        INDICATOR.now(key, words)
    try:
        yield
    finally:
        end(key)
