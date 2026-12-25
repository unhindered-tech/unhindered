"""Pictures in pad cells: a Mulberry symbol ("symbol:<name>", talkpads.py) or a picture file of the person's own
(SVG, PNG, JPEG ...). Both are drawn big, on a light card (symbols are drawn for white paper); a program's icon (a
theme name) stays a small icon beside the label. Pictures picked from a file are copied into the settings folder, so
the pad keeps them when the original is moved."""
import shutil
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from ..talkpads import SYMBOL, symbol_data

PAPER = "#fbfbf8"               # the card behind a picture, in every look
FILES = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
_MADE = {}                      # icon -> picture (made once)


class Picture:
    """A picture that draws itself into a rectangle, keeping its shape."""

    def __init__(self, svg=None, image=None):
        self.svg, self.image = svg, image

    def size(self):
        return self.svg.defaultSize() if self.svg is not None else self.image.size()

    def draw(self, p, area):
        """Draws it as big as fits in area (QRectF), centred."""
        size = self.size().scaled(max(int(area.width()), 1), max(int(area.height()), 1), Qt.KeepAspectRatio)
        box = QRectF(area.center().x() - size.width() / 2, area.center().y() - size.height() / 2, size.width(),
                     size.height())
        if self.svg is not None:
            self.svg.render(p, box)
        else:
            p.drawImage(box, self.image)


def is_picture(icon):
    """True for icons that are drawn as pictures (a symbol, a picture file)."""
    icon = str(icon or "")
    return icon.startswith(SYMBOL) or (icon.lower().endswith(FILES) and Path(icon).is_file())


def picture(icon):
    """The Picture for a cell's icon, or None (no icon, a program's icon, a missing or broken file)."""
    icon = str(icon or "")
    if not is_picture(icon):
        return None
    if icon not in _MADE:
        from PySide6.QtSvg import QSvgRenderer
        made = None
        if icon.startswith(SYMBOL):
            data = symbol_data(icon)
            if data:
                made = Picture(svg=QSvgRenderer(QByteArray(data)))
        elif icon.lower().endswith(".svg"):
            made = Picture(svg=QSvgRenderer(icon))
        else:
            made = Picture(image=QImage(icon))
        if made is not None and ((made.svg is not None and not made.svg.isValid())
                                 or (made.image is not None and made.image.isNull())):
            made = None
        _MADE[icon] = made
    return _MADE[icon]


def card(p, area, pic, margin=6):
    """The light card with the picture on it."""
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(PAPER))
    p.drawRoundedRect(area, 6, 6)
    pic.draw(p, area.adjusted(margin, margin, -margin, -margin))
    p.restore()


def pixmap(icon, side):
    """A square picture on its card (lists, the pad editor's grid), or None."""
    pic = picture(icon)
    if pic is None:
        return None
    pm = QPixmap(QSize(side, side))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    card(p, QRectF(0, 0, side, side), pic, max(2, side // 16))
    p.end()
    return pm


def keep(path, folder):
    """A picture file of the person's own -> a copy in folder (the settings), its path; the same file twice keeps one
    copy."""
    src = Path(path)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / src.name
    n = 1
    while dest.exists() and dest.read_bytes() != src.read_bytes():
        dest = folder / ("%s-%d%s" % (src.stem, n, src.suffix))
        n += 1
    if not dest.exists():
        shutil.copyfile(src, dest)
    return str(dest)
