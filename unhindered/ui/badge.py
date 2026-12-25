"""A small status badge on screen for things that happen while you work in another program (dictation: listening,
writing, nothing heard, an error). Always on top, never takes the keyboard and lets clicks through."""
import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from . import rounded, theme

SHOW_RESULT_S = 4.0     # an outcome (nothing heard, an error) stays this long


_WARM = set()           # windows (Windows) that have sent a notification before
WARM_MS = 300           # ... the first one waits this long after a warm-up notification
WARM_UP = sys.platform == "win32"
ALSO = None             # set by the app: ALSO(message, problem) for each outcome (Narrator: a Windows notification)


def announce(widget, words, assertive=False):
    """Said by the screen reader (Qt 6.8+; nothing when none listens). assertive: it interrupts what the reader says.
    Windows: the first notification of a window never reaches the reader (tried with NVDA: the later ones do), so a
    window's first one is an empty warm-up (readers say nothing for it) and the words follow WARM_MS later.
    Windows' Narrator says notifications of the window in front only (tried: a message window beside it is silent,
    whatever its kind), so while one of Unhindered's windows is in front the words come from that window."""
    if WARM_UP:
        from PySide6.QtWidgets import QApplication
        front = QApplication.activeWindow()
        if front is not None and front.window() is not widget.window():
            widget = front
    hwnd = int(widget.window().winId())         # (also: a window with no native window yet announces nothing)
    if WARM_UP and hwnd not in _WARM:
        _WARM.add(hwnd)
        _raise(widget, "", False)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(WARM_MS, widget, lambda: _raise(widget, words, assertive))
        return
    _raise(widget, words, assertive)


def _raise(widget, words, assertive):
    from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
    event = QAccessibleAnnouncementEvent(widget, words)
    if assertive:
        event.setPoliteness(QAccessible.AnnouncementPoliteness.Assertive)
    QAccessible.updateAccessibility(event)


class Badge(QLabel):

    def paintEvent(self, ev):
        rounded.paint_box(self, theme.CARD, self.edge)
        super().paintEvent(ev)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        rounded.see_through(self)               # (outside the rounded corners: the program behind, not black)
        self.edge = theme.EDGE
        self.setWindowTitle("unhindered")
        self.setWordWrap(True)
        self.setMaximumWidth(520)
        self.until = None                       # an outcome shown until then (None: shown while set)

    def _announce(self, text, colour, lasting=False):
        """Screen readers (NVDA, Orca, Narrator ...) say the message too: an outcome (lasting) every time it is shown,
        a running status once per change (a sound level bar after it is left out: it changes all the time). Problems
        interrupt what the reader is saying."""
        message = text.rstrip("▮▯ ").strip()
        if not message or (message == getattr(self, "announced", None) and not lasting):
            return
        self.announced = message
        problem = colour == theme.BAD and not message.startswith("●")    # (an error, not "● Listening")
        message = message.lstrip("●✓ ")         # (symbols would be read out as "black circle", "check mark")
        announce(self, message, assertive=problem)
        self.last_announcement = message        # (for checks)
        if lasting and ALSO is not None:
            ALSO(message, problem)

    def say(self, text, colour, lasting=False):
        """Show text (None: hide). lasting: an outcome that hides itself after SHOW_RESULT_S."""
        if text is None:
            if self.until is None or time.monotonic() > self.until:
                self.until = None
                self.hide()
            return
        self.until = time.monotonic() + SHOW_RESULT_S if lasting else None
        style = "background: transparent; color: %s; border: none; padding: 10px 16px; font-size: 15px;" % theme.TEXT
        if colour != self.edge:
            self.edge = colour
            self.update()
        if self.text() != text or self.styleSheet() != style:
            self.setText(text)
            self.setStyleSheet(style)
            self.adjustSize()
            scr = self.screen().availableGeometry() if self.screen() else None
            if scr is not None:                 # bottom middle, above where a pad would be
                self.move(scr.x() + (scr.width() - self.width()) // 2, scr.y() + scr.height() - self.height() - 60)
        if not self.isVisible():
            self.show()
        self._announce(text, colour, lasting)   # (after show: a window never shown has nothing to announce from)
