"""Your face as a 3D mesh, each region coloured by how well the camera sees it (facequality.py). While the camera
runs it is your face now, as in a mirror: it turns with your head and shows your expressions; drag to turn it yourself
(your expressions still show, the head's turn taken out), double-click to follow your head again. Without the camera:
the shape from your relaxed-face recording."""
import math

import numpy as np
import time

from PySide6.QtCore import QLineF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import theme
from ..i18n import tr

FOLLOW = 0.25           # each repaint the view moves this share of the way to the head's direction (smooth)
LIVE_SMOOTH = 0.5       # live face points: this share of each new frame (the points shake a little)
LIMIT = 80.0            # degrees the mesh can be turned
BANDS = 4               # depth bands: lines further back are drawn fainter
REST = 4                # facequality.REGIONS.index("rest")


def _lines(sx, sy, a, b):
    """Qt lines between points a[k] and b[k] (screen positions sx, sy), made in one go from plain numbers."""
    return list(map(QLineF, sx[a].tolist(), sy[a].tolist(), sx[b].tolist(), sy[b].tolist()))


def level_colour(level):
    return QColor({0: theme.OK, 1: theme.WARN, 2: theme.BAD}.get(level, theme.FAINT))


class FaceMeshView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 320)
        self.mesh = self.lines = self.point_region = None
        self.colours = {}
        self.yaw = self.pitch = 0.0             # degrees the mesh is turned now
        self.goal = (0.0, 0.0)                  # where it is turning to (the head, or where it was dragged)
        self.follow = True                      # turn along with the head
        self.live = None                        # your expression now, on the mesh's shape (478, 3), or None
        self.turn = np.eye(3)                   # your head's turn now (smoothed)
        self.demo = None                        # a gesture played: (relaxed, held, colour per line), or None
        self._anim = QTimer(self, interval=33)
        self._anim.timeout.connect(self.update)
        self._drag = None
        self.setToolTip(tr("Drag to turn it; double-click: follow your head again"))

    def set_face(self, mesh, point_region, levels):
        """mesh (478, 3) or None; point_region: region number per point; levels: {region number: level}."""
        self.mesh = None if mesh is None else np.asarray(mesh, float)
        self.point_region = point_region
        self.colours = {k: level_colour(v) for k, v in levels.items()}
        if self.lines is None:
            from ..facequality import regions
            self.lines = np.array(regions()[1])
        self.update()

    def show_gesture(self, relaxed, held, move, clarity, moves, clear, some):
        """Play a gesture: your face from relaxed to the gesture and back, each line coloured by how clearly its
        points move (move / shaking: clear, some, too little), lines that do not move faint. None: your face now."""
        if relaxed is None:
            self.demo = None
            self._anim.stop()
            self.update()
            return
        a, b = self.lines[:, 0], self.lines[:, 1]
        m, c = (move[a] + move[b]) / 2, (clarity[a] + clarity[b]) / 2
        level = np.where(m < moves, -1, np.where(c >= clear, 0, np.where(c >= some, 1, 2)))
        self.demo = (np.asarray(relaxed, float), np.asarray(held, float), level)
        self._anim.start()

    def face_now(self, landmarks, size):
        """The live face points (MediaPipe landmarks with .x .y .z, shares of the picture) and the picture's size
        (w, h); None: no face now."""
        if landmarks is None or size is None or self.mesh is None:
            self.live = None
            return
        from ..facequality import align
        w, h = size
        x = np.array([(p.x * w / h, p.y, p.z * w / h) for p in landmarks], float)
        if not np.isfinite(x).all() or np.linalg.norm(x[33] - x[263]) < 1e-6:
            self.live = None                    # (no usable face: the eye corners on top of each other)
            return
        # your expression on the face's own shape (head turn taken out), and the head's turn separately: the face is
        # then turned as a whole (MediaPipe's own depth is flattened: drawn as it comes, a turn looked like warping)
        shape, rot = align(x[None], self.mesh, rotations=True)
        shape, turn = shape[0], rot[0].T        # (rot takes the camera's view onto the face's own; turn: back)
        if self.live is None:
            self.live, self.turn = shape, turn
        else:
            self.live = self.live + LIVE_SMOOTH * (shape - self.live)
            u, _, vt = np.linalg.svd(self.turn + LIVE_SMOOTH * (turn - self.turn))
            self.turn = u @ vt                  # (kept a pure rotation)
        self.update()

    def head(self, yaw_pitch):
        """The live head direction (degrees, from the calibrated centre), or None."""
        if self.follow and yaw_pitch is not None:
            self.goal = (max(-LIMIT, min(LIMIT, -yaw_pitch[0])), max(-LIMIT, min(LIMIT, -yaw_pitch[1])))
        dy, dp = self.goal[0] - self.yaw, self.goal[1] - self.pitch
        if abs(dy) + abs(dp) > 0.05:
            self.yaw += FOLLOW * dy
            self.pitch += FOLLOW * dp
            self.update()

    def mousePressEvent(self, e):
        self._drag = (e.position(), self.yaw, self.pitch)
        if self.follow:
            self.follow, self.live = False, None   # (from now on the head's turn is taken out)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            start, yaw, pitch = self._drag
            d = e.position() - start
            self.yaw = max(-LIMIT, min(LIMIT, yaw + d.x() * 0.5))
            self.pitch = max(-LIMIT, min(LIMIT, pitch - d.y() * 0.5))
            self.goal = (self.yaw, self.pitch)
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.follow = True
        self.live = None                        # (the next frame comes as the camera sees it)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))
        if self.mesh is None:
            p.setPen(QColor(theme.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, tr("No relaxed-face recording yet"))
            return
        mirror = np.array([-1.0, 1.0, 1.0])     # as in a mirror: your left on the left
        if self.demo is not None:
            self._paint_demo(p, mirror)
            return
        if self.live is not None and self.follow:
            pts = ((self.live - self.live.mean(0)) @ self.turn) * mirror        # your face now, turned as your head
        else:
            y, x = math.radians(self.yaw), math.radians(self.pitch)
            ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
            rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
            shape = self.live if self.live is not None else self.mesh
            pts = (shape * mirror) @ (rx @ ry).T
        size = min(self.width(), self.height()) * 0.42
        cx, cy = self.width() / 2, self.height() / 2
        sx, sy = cx + pts[:, 0] * size, cy + pts[:, 1] * size
        depth = pts[:, 2]
        a, b = self.lines[:, 0], self.lines[:, 1]
        mid = (depth[a] + depth[b]) / 2
        lo, hi = float(depth.min()), float(depth.max())
        band = np.clip(((mid - lo) / max(hi - lo, 1e-6) * BANDS).astype(int), 0, BANDS - 1)    # 0 = nearest
        reg = self.point_region[a]
        for k in range(BANDS - 1, -1, -1):                  # far lines first, near ones on top
            for r, colour in self.colours.items():
                sel = np.where((band == k) & (reg == r))[0]
                if not len(sel):
                    continue
                c = QColor(colour)
                rest = r == REST
                c.setAlphaF(0.45 - 0.08 * k if rest else 0.9 - 0.18 * k)    # the rest of the face fainter
                p.setPen(QPen(c, 1.0 if rest else 1.6))
                p.drawLines(_lines(sx, sy, a[sel], b[sel]))
        self._hint(p)

    def _paint_demo(self, p, mirror):
        relaxed, held, level = self.demo
        phase = (1 - math.cos(2 * math.pi * (time.monotonic() % 2.4) / 2.4)) / 2     # relaxed -> gesture -> relaxed
        shape = relaxed + phase * (held - relaxed)
        y, x = math.radians(self.yaw), math.radians(self.pitch)
        ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
        rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
        pts = (shape * mirror) @ (rx @ ry).T
        size = min(self.width(), self.height()) * 0.42
        sx, sy = self.width() / 2 + pts[:, 0] * size, self.height() / 2 + pts[:, 1] * size
        a, b = self.lines[:, 0], self.lines[:, 1]
        for lv in (-1, 2, 1, 0):                # still lines first, the clear ones on top
            sel = np.where(level == lv)[0]
            if not len(sel):
                continue
            c = level_colour(None if lv < 0 else lv)
            c.setAlphaF(0.3 if lv < 0 else 0.95)
            p.setPen(QPen(c, 1.0 if lv < 0 else 1.8))
            p.drawLines(_lines(sx, sy, a[sel], b[sel]))
        self._hint(p)

    def _hint(self, p):
        if not self.follow:
            p.setPen(QColor(theme.FAINT))
            p.drawText(self.rect().adjusted(8, 8, -8, -8), Qt.AlignBottom | Qt.AlignLeft,
                       tr("turned by hand · double-click: follow your head"))
