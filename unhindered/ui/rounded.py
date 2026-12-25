"""Windows with rounded corners on top of other programs (what was triggered, messages, word suggestions).

A window is square: a style sheet's rounded background left its corners drawn black. These windows are see-through
(WA_TranslucentBackground) and paint the rounded box themselves; outside it the program behind shows."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

RADIUS = 8


def see_through(win):
    win.setAttribute(Qt.WA_TranslucentBackground)


def paint_box(win, fill, edge, width=2):
    """The rounded box over the whole window: `fill` inside, an `edge` line `width` px wide."""
    p = QPainter(win)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(edge), width))
    p.setBrush(QColor(fill))
    half = width / 2
    p.drawRoundedRect(QRectF(win.rect()).adjusted(half, half, -half, -half), RADIUS, RADIUS)
    p.end()
