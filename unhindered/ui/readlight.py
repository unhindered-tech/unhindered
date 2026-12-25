"""The sentence being read aloud, highlighted where it is on the screen (reading from the text cursor): a click-through
window over the screen with see-through boxes on the sentence's lines. It never changes the document (selecting the
sentence would: typing then would replace it)."""
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .ruler import COLOURS


class ReadLight(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.boxes, self.colour = [], COLOURS["yellow"]
        self.boxes_at = []                      # the boxes as given (desktop px)

    def show_boxes(self, boxes, colour=None):
        """boxes: [(x, y, w, h)] in desktop px (empty: hidden)."""
        self.colour = COLOURS.get(colour, self.colour) if colour else self.colour
        self.boxes_at = list(boxes)
        if not boxes:
            self.boxes = []
            self.hide()
            return
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
        screen = QGuiApplication.screenAt(QRect(x0, y0, 1, 1).center()) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        pad = 3
        area = QRect(max(x0 - pad, g.x()), max(y0 - pad, g.y()), 0, 0)
        area.setRight(min(x1 + pad, g.right()))
        area.setBottom(min(y1 + pad, g.bottom()))
        self.boxes = [(b[0] - area.x(), b[1] - area.y(), b[2], b[3]) for b in boxes]
        self.setGeometry(area)
        self.show()
        self.update()

    def paintEvent(self, _):
        if not self.boxes:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fill = QColor(self.colour)
        fill.setAlpha(80)
        edge = QColor(self.colour)
        edge.setAlpha(200)
        p.setPen(QPen(edge, 1.5))
        p.setBrush(fill)
        for x, y, w, h in self.boxes:
            p.drawRoundedRect(QRectF(x - 2, y - 1, w + 4, h + 2), 3, 3)
