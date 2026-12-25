"""What you just triggered, on screen in whichever program is in front: a small block with the binding that fired
and what it did ("Raise eyebrows, 3 times → Loupe that follows your eyes"), and the count while a series is under way
("Kiss: 2 of 3"). It never takes the keyboard or a click, fades after SHOW_S, stays off full-screen programs (games,
videos, presentations) unless asked, and tells screen readers what fired (politely: after what they are saying).

Settings (General page, Messages): trigger_block on/off, trigger_block_place (a corner or the bottom middle),
trigger_block_size, trigger_block_fullscreen, trigger_block_speak."""
import html
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from . import rounded, theme
from ..i18n import tr

SHOW_S = 3.0            # a fired binding stays this long
MOST = 3                # at most this many fired bindings at once (the newest)
MARGIN = 24             # from the screen's edge
FULL_CHECK_S = 1.0      # whether the program in front is full screen: asked at most this often
PLACES = ("bottom_right", "bottom_left", "top_right", "top_left", "bottom_middle")


class TriggerBlock(QLabel):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        rounded.see_through(self)               # (outside the rounded corners: the program behind, not black)
        self.setWindowTitle("unhindered")
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.seen_n = 0                         # the newest fired number shown already
        self.shown = []                         # [(time, title, what)] still on screen
        self.place, self.size, self.over_full, self.speak = "bottom_right", 1.0, False, True
        self.full = (0.0, False)                # (when asked, full screen then)
        self.last_announcement = None           # (for checks)
        self.full_screen = None                 # () -> bool: the program in front is full screen (system.py)

    def setup(self, place, size, over_full, speak):
        self.place = place if place in PLACES else PLACES[0]
        self.size = max(0.8, min(float(size or 1.0), 2.5))
        self.over_full, self.speak = bool(over_full), bool(speak)
        self._text = None                       # (restyle at the next update)

    def _front_full(self, now):
        if self.over_full or self.full_screen is None:
            return False
        if now - self.full[0] >= FULL_CHECK_S:
            try:
                self.full = (now, bool(self.full_screen()))
            except Exception:                   # (unknown: shown)
                self.full = (now, False)
        return self.full[1]

    def update_from(self, fired, counting, now=None):
        """fired: the engine's [(number, t, title, what)] (newest last); counting: [(gesture, n, of)]. Shows,
        refreshes or hides the block."""
        now = time.monotonic() if now is None else now
        new = [f for f in fired or () if f[0] > self.seen_n]
        said = []
        if new:
            self.seen_n = new[-1][0]
            for _, _, title, what in new:
                self.shown.append((now, title, what))
                said.append("%s: %s" % (title, what))
        self.shown = [s for s in self.shown if now - s[0] < SHOW_S][-MOST:]
        from ..bindings import describe
        counts = [tr("%s: %d of %d") % (describe(g), n, of) for g, n, of in counting or ()]
        if not self.shown and not counts or self._front_full(now):
            if self.isVisible():
                self.hide()
            for message in said:
                self._announce(message)
            return
        lines = ["<b>%s</b> → %s" % (html.escape(t), html.escape(w)) for _, t, w in self.shown]
        lines += ['<span style="color:%s">%s</span>' % (theme.ACCENT, html.escape(c)) for c in counts]
        text = "<br>".join(lines)
        if text != getattr(self, "_text", None):
            self._text = text
            self.setStyleSheet("background: transparent; color: %s; border: none; padding: 10px 16px; "
                               "font-size: %dpx;" % (theme.TEXT, round(15 * self.size)))
            self.setText(text)
            self.setMaximumWidth(round(560 * self.size))
            self.adjustSize()
            self._move()
        if not self.isVisible():
            self.show()
        for message in said:                    # (after show: see _announce)
            self._announce(message)

    def paintEvent(self, ev):
        rounded.paint_box(self, theme.CARD, theme.EDGE)
        super().paintEvent(ev)

    def _move(self):
        scr = self.screen().availableGeometry() if self.screen() else None
        if scr is None:
            return
        w, h = self.width(), self.height()
        x = {"bottom_left": scr.x() + MARGIN, "top_left": scr.x() + MARGIN,
             "bottom_middle": scr.x() + (scr.width() - w) // 2}.get(self.place, scr.x() + scr.width() - w - MARGIN)
        y = scr.y() + MARGIN if self.place.startswith("top") else scr.y() + scr.height() - h - MARGIN
        self.move(x, y)

    def _announce(self, message):
        if not self.speak:
            return
        from .badge import announce
        announce(self, message)
        self.last_announcement = message
