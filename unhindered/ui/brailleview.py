"""On-screen braille (braille.py): BrailleCells draws text as braille cells, dots and all (no braille font needed),
with the print text under each cell, in lines like a braille display; BrailleStrip is a small window on top that
shows what is read aloud (click-through, it never takes the keyboard)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from .. import braille
from ..i18n import tr
from . import theme

# dot k (1-8) -> (column, row) in a cell: 1 2 3 7 down the left, 4 5 6 8 down the right
DOT_AT = {1: (0, 0), 2: (0, 1), 3: (0, 2), 7: (0, 3), 4: (1, 0), 5: (1, 1), 6: (1, 2), 8: (1, 3)}


class BrailleCells(QWidget):
    """Text as braille cells, wrapped at `width` cells per line, each cell with its print text underneath."""

    def __init__(self, cell=32, width=40, rows=None):
        """cell: a cell's height in pixels (4 dot rows); its width follows (2 dot columns and a gap)."""
        super().__init__()
        self.cell, self.width_cells, self.rows = cell, width, rows
        self.text, self.table, self.lines, self.by_louis = "", "nl", [], False
        self.setMinimumHeight(self._line_h() + 8)

    def _pitch(self):
        return self.cell / 4                    # the distance between dots

    def _cell_w(self):
        return self._pitch() * 2.6              # 2 dot columns and the gap to the next cell

    def _line_h(self):
        return int(self.cell + self.cell * 0.75)    # dots, then the print text under them

    def set_text(self, text, table=None, width=None):
        self.text, self.table = text or "", table or self.table
        self.width_cells = width or self.width_cells
        cells, pos, self.by_louis = braille.translate(self.text, self.table)
        self.lines = braille.lines(cells, pos, self.text, self.width_cells)
        shown = self.lines[:self.rows] if self.rows else self.lines
        self.setMinimumHeight(max(1, len(shown)) * self._line_h() + 8)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))
        pitch = self._pitch()
        step = self._cell_w()
        r = max(1.5, pitch * 0.36)
        f = QFont()
        f.setPixelSize(max(8, int(self.cell * 0.4)))
        p.setFont(f)
        if not self.lines:
            p.setPen(QColor(theme.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter, tr("(no text)"))
            return
        shown = self.lines[-self.rows:] if self.rows else self.lines   # a strip shows the newest lines
        for row, (cells, under) in enumerate(shown):
            y0 = 4 + row * self._line_h()
            for k, ch in enumerate(cells):
                x0 = 4 + k * step
                raised = braille.dots(ch)
                unknown = ch == braille.UNKNOWN
                for dot, (cx, cy) in DOT_AT.items():
                    at = QPointF(x0 + (cx + 0.5) * pitch, y0 + (cy + 0.5) * pitch)
                    if dot in raised:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(theme.BAD if unknown else theme.TEXT))
                        p.drawEllipse(at, r, r)
                    elif dot <= 6:              # (empty dot places shown faintly, dots 7-8 only when raised)
                        p.setPen(QColor(theme.LINE))
                        p.setBrush(Qt.NoBrush)
                        p.drawEllipse(at, r * 0.55, r * 0.55)
                if k < len(under) and under[k].strip():
                    p.setPen(QColor(theme.DIM))
                    p.drawText(QRectF(x0, y0 + self.cell + 2, step * max(1, len(under[k])), self.cell * 0.55),
                               Qt.AlignLeft | Qt.AlignVCenter, under[k])


class BrailleStrip(QWidget):
    """What is read aloud, in braille, in a strip at the bottom of the screen (on top, click-through)."""

    def __init__(self, screen, table="nl", width=40):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.view = BrailleCells(cell=36, width=width, rows=2)
        self.view.setParent(self)
        self.table, self.width_cells = table, width
        g = screen.geometry()
        w = min(g.width() - 40, int(width * self.view._cell_w() + 16))
        h = 2 * self.view._line_h() + 12
        self.setGeometry(g.x() + (g.width() - w) // 2, g.y() + g.height() - h - 60, w, h)
        self.view.setGeometry(0, 0, w, h)

    def show_text(self, text):
        self.view.set_text(text, self.table, self.width_cells)
        self.view.setGeometry(0, 0, self.width(), self.height())
        self.show()
        self.raise_()
