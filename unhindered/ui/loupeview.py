"""The loupe that follows the eyes, on the desktop (loupe.Loupe decides where): a click-through window that shows the
part of the screen being looked at, enlarged. It never takes the keyboard or clicks, and it is not over the part it
shows (a grab of the screen would show the loupe itself).

With the pointer (app key loupe_pointer, like the desktop's own magnifier): the loupe shows the part around the
pointer, with the pointer drawn in it. When the eyes move the loupe (reading on at its side, resting elsewhere), the
pointer goes along; when something else moves the pointer (the head, a hand, a mouse), the loupe follows it at once.
So the eyes make the big jumps and the precise pointer the rest, and a click lands where the loupe shows."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..loupe import Loupe
from . import theme
from .pointer import pos as pointer_pos    # (the head pointer's place on Wayland)

SIZES = {"small": (460, 175), "medium": (520, 200), "large": (760, 290)}   # the loupe window (px), app key loupe_size
# (smaller than 460 px stalled reading with the eye estimate 100-200 px off: 440 px 31%, 400 px 18% of full speed)
SIZE = SIZES["medium"]


class LoupeView(QWidget):
    def __init__(self, source, screen, zoom, size=SIZE, follow="normal", pointer=True):
        """source: has .gaze (0-1 of the screen, steadied; None while unknown) and .blinking; size: the window (px);
        follow: how quickly it follows (loupe.FOLLOW); pointer: keep the pointer in it (see above)."""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.source, self.screen_, self.zoom = source, screen, zoom
        g = screen.geometry()
        self.loupe = Loupe((g.width(), g.height()), size, zoom, (g.x(), g.y()), follow)
        self.picture = None
        self.pointer = pointer
        self.put = None                 # where the loupe last put the pointer (desktop px)
        self.eyes_put = None            # ... when the eyes moved it there (else None)
        self.at = None                  # the pointer when the picture was taken

    def start(self):
        return True

    def gaze_px(self):
        """The steadied gaze in desktop px, or None (unknown, blinking, or well off the screen)."""
        g = getattr(self.source, "gaze", None)
        if g is None or getattr(self.source, "blinking", False):
            return None
        x, y = float(g[0]), float(g[1])
        if not (-0.05 <= x <= 1.05 and -0.05 <= y <= 1.05):
            return None
        geo = self.screen_.geometry()
        return (geo.x() + x * geo.width(), geo.y() + y * geo.height())

    def pointer_pos(self):
        p = pointer_pos()
        return (float(p.x()), float(p.y()))

    def move_pointer(self, x, y):
        QCursor.setPos(round(x), round(y))

    def follow(self, now):
        if self.pointer:
            here = self.pointer_pos()
            if self.put is None or math.dist(here, self.put) > 3:     # moved by something else: the loupe goes there
                self.loupe.place(here)
                self.put = here
                self.eyes_put = None
        before = self.loupe.src
        if self.loupe(self.gaze_px(), now) is None:
            return
        if self.pointer:
            if before is not None and self.loupe.src != before:         # the eyes moved it: the pointer goes along
                self.move_pointer(*self.loupe.src)
                self.put = self.eyes_put = self.loupe.src     # (a click there teaches the eyes nothing)
            self.at = self.put
        x, y, w, h = (round(v) for v in self.loupe.window_rect())
        sx, sy, sw, sh = (round(v) for v in self.loupe.source_rect())
        geo = self.screen_.geometry()
        self.picture = self.screen_.grabWindow(0, sx - geo.x(), sy - geo.y(), sw, sh)
        if self.geometry().getRect() != (x, y, w, h):
            self.setGeometry(x, y, w, h)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, _):
        if self.picture is None or self.picture.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setClipPath(path)
        p.drawPixmap(r, self.picture, QRectF(self.picture.rect()))
        if self.pointer and self.at is not None:       # the pointer is not in a screen grab: drawn here
            sx, sy, sw, sh = self.loupe.source_rect()
            px = r.x() + (self.at[0] - sx) / sw * r.width()
            py = r.y() + (self.at[1] - sy) / sh * r.height()
            k = 1.4 * self.zoom
            arrow = QPolygonF([QPointF(px + dx * k, py + dy * k) for dx, dy in
                               ((0, 0), (0, 16), (4, 12), (7, 19), (9, 18), (6, 11), (11, 11))])
            p.setPen(QPen(QColor("#000000"), 1.5))
            p.setBrush(QColor("#ffffff"))
            p.drawPolygon(arrow)
        p.setClipping(False)
        p.setPen(QPen(QColor(theme.ACCENT), 3))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def close(self):
        super().close()
