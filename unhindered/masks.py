"""Face masks for fun: drawn from the face points onto the camera picture (the meeting webcam, the Face masks
minigame), so they follow the face as it turns, tilts and comes closer. All drawn here (no pictures from elsewhere).
They react to expressions: a kiss sends hearts, a smile sparkles, an open mouth makes the cat say "meow" and the
clown "honk"."""
import math
import random
import time

import numpy as np

MASKS = ("sunglasses", "cat", "clown", "pirate", "party", "neon")
NAMES = {"sunglasses": "Sunglasses", "cat": "Cat", "clown": "Clown", "pirate": "Pirate", "party": "Party hat",
         "neon": "Neon mesh"}
# face points (MediaPipe face mesh): the person's right eye (picture left when not mirrored) and left eye
R_OUT, R_IN, L_IN, L_OUT = 33, 133, 362, 263
R_TOP, R_BOT, L_TOP, L_BOT = 159, 145, 386, 374
NOSE_TIP, NOSE_BASE, FOREHEAD, CHIN = 1, 2, 10, 152
MOUTH_R, MOUTH_L, LIP_TOP, LIP_BOT = 61, 291, 13, 14
CHEEK_R, CHEEK_L = 234, 454
KISS, SMILE, OPEN = 0.5, 0.5, 0.35   # blendshape levels that start the reactions


class MaskPainter:
    """Draws one mask per frame; keeps the reactions' particles (hearts, sparkles) from frame to frame."""

    def __init__(self):
        self.particles = []                     # [x, y, vx, vy, born, life, kind]
        self.last = time.monotonic()

    def draw(self, img, landmarks, mask, blend=None, mirrored=False):
        """img: a BGR picture (changed in place); landmarks: the face points (0-1 of the picture); blend: the
        expressions {name: 0-1} (reactions); mirrored: the picture is shown mirrored (the points are flipped)."""
        if not mask or mask not in MASKS:
            return
        from PySide6.QtGui import QImage, QPainter
        h, w = img.shape[:2]
        now = time.monotonic()
        dt, self.last = min(now - self.last, 0.1), now
        pts = None
        if landmarks is not None and len(landmarks) > 454:
            pts = np.array([((1 - p.x) if mirrored else p.x, p.y) for p in landmarks]) * (w, h)
        q = QImage(img.data, w, h, img.strides[0], QImage.Format_BGR888)
        p = QPainter(q)
        p.setRenderHint(QPainter.Antialiasing)
        try:
            if pts is not None:
                getattr(self, "_" + mask)(p, pts, blend or {}, now)
                self._react(pts, blend or {}, now, mirrored)
            self._particles(p, dt, now)
        finally:
            p.end()

    # -- helpers ------------------------------------------------------------------------------------------------
    @staticmethod
    def _frame_of(pts):
        """(eye distance, tilt in degrees, unit vectors along the eyes and down the face)."""
        a, b = pts[R_OUT], pts[L_OUT]
        if a[0] > b[0]:                         # (mirrored: the person's right eye is on the right)
            a, b = b, a
        d = float(np.hypot(*(b - a)))
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        ux = (b - a) / max(d, 1e-6)
        uy = np.array([-ux[1], ux[0]])
        return max(d, 1.0), ang, ux, uy

    @staticmethod
    def _poly(p, points, fill, pen=None):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QPen, QPolygonF
        p.setBrush(QColor(*fill) if isinstance(fill, tuple) else QColor(fill))
        p.setPen(QPen(QColor(pen), 2) if pen else Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in points]))

    @staticmethod
    def _ellipse(p, c, rx, ry, ang, fill, pen=None, width=2):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QPen
        p.save()
        p.translate(QPointF(float(c[0]), float(c[1])))
        p.rotate(ang)
        p.setBrush(QColor(*fill) if isinstance(fill, tuple) else QColor(fill) if fill else Qt.NoBrush)
        p.setPen(QPen(QColor(pen), width) if pen else Qt.NoPen)
        p.drawEllipse(QPointF(0, 0), rx, ry)
        p.restore()

    @staticmethod
    def _line(p, a, b, colour, width):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QPen
        pen = QPen(QColor(colour), width)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(float(a[0]), float(a[1])), QPointF(float(b[0]), float(b[1])))

    @staticmethod
    def _text(p, at, s, size, colour, ang=0.0):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QFont
        p.save()
        p.translate(QPointF(float(at[0]), float(at[1])))
        p.rotate(ang)
        f = QFont()
        f.setPixelSize(max(8, int(size)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(colour))
        p.drawText(QRectF(-200, -size, 400, 2 * size), Qt.AlignCenter, s)
        p.restore()

    # -- the masks ----------------------------------------------------------------------------------------------
    def _sunglasses(self, p, pts, blend, now):
        d, ang, ux, uy = self._frame_of(pts)
        lift = blend.get("browInnerUp", 0.0) * 0.12 * d      # raised eyebrows lift the glasses a little
        centres = [(pts[R_OUT] + pts[R_IN]) / 2 - uy * lift, (pts[L_OUT] + pts[L_IN]) / 2 - uy * lift]
        for c in centres:
            self._ellipse(p, c, 0.34 * d, 0.24 * d, ang, (15, 15, 25, 235), "#202020", max(2, d * 0.03))
            self._ellipse(p, c - ux * 0.1 * d - uy * 0.08 * d, 0.08 * d, 0.04 * d, ang - 20, (255, 255, 255, 90))
        self._line(p, centres[0] + ux * 0.32 * d, centres[1] - ux * 0.32 * d, "#202020", max(2, d * 0.05))
        for c, side, cheek in ((centres[0], -1, pts[CHEEK_R]), (centres[1], 1, pts[CHEEK_L])):
            a = c + side * ux * 0.34 * d
            self._line(p, a, a + side * ux * 0.25 * d + (cheek - a) * 0.2, "#202020", max(2, d * 0.04))

    def _cat(self, p, pts, blend, now):
        d, ang, ux, uy = self._frame_of(pts)
        top = pts[FOREHEAD] + uy * 0.12 * d       # (the forehead point is at the hairline: the ears sit on the head)
        for side in (-1, 1):
            base = top + side * ux * 0.55 * d
            tip = base + side * ux * 0.15 * d - uy * 0.75 * d
            self._poly(p, [base - ux * 0.32 * d, tip, base + ux * 0.32 * d], (40, 40, 40, 235))
            self._poly(p, [base - ux * 0.18 * d + uy * -0.05 * d, tip + uy * 0.2 * d,
                           base + ux * 0.18 * d - uy * 0.05 * d], (255, 150, 180, 220))
        nose = pts[NOSE_TIP]
        self._poly(p, [nose - ux * 0.1 * d, nose + ux * 0.1 * d, nose + uy * 0.1 * d], (255, 120, 160, 240))
        for side in (-1, 1):
            start = nose + uy * 0.1 * d + side * ux * 0.2 * d
            for k, slope in enumerate((-0.12, 0.0, 0.12)):
                end = start + side * ux * 0.7 * d + uy * slope * d
                self._line(p, start, end, "#f0f0f0", max(1, d * 0.015))
        if blend.get("jawOpen", 0.0) > OPEN:
            self._text(p, pts[CHIN] + uy * 0.35 * d, "meow!", 0.3 * d, "#ffffff", ang)

    def _clown(self, p, pts, blend, now):
        d, ang, ux, uy = self._frame_of(pts)
        self._ellipse(p, pts[NOSE_TIP], 0.22 * d, 0.22 * d, 0, (230, 30, 40, 245))
        self._ellipse(p, pts[NOSE_TIP] - ux * 0.07 * d - uy * 0.07 * d, 0.06 * d, 0.05 * d, 0, (255, 255, 255, 150))
        centre = (pts[LIP_TOP] + pts[LIP_BOT]) / 2
        width = float(np.hypot(*(pts[MOUTH_L] - pts[MOUTH_R])))
        opening = float(np.hypot(*(pts[LIP_BOT] - pts[LIP_TOP])))
        self._ellipse(p, centre, 0.75 * width, 0.18 * d + 0.6 * opening, ang, (210, 20, 40, 150), "#b00020",
                      max(2, d * 0.05))
        for side in (-1, 1):
            for k in range(4):
                c = pts[FOREHEAD] + side * ux * (0.6 + 0.12 * k) * d - uy * (0.15 - 0.22 * k) * d
                hue = (k * 70 + (0 if side < 0 else 35)) % 360
                from PySide6.QtGui import QColor
                col = QColor.fromHsv(hue, 200, 255, 230)
                self._ellipse(p, c, 0.22 * d, 0.22 * d, 0, (col.red(), col.green(), col.blue(), 230))
        if blend.get("jawOpen", 0.0) > OPEN:
            self._text(p, pts[CHIN] + uy * 0.35 * d, "HONK!", 0.32 * d, "#ffde00", ang)

    def _pirate(self, p, pts, blend, now):
        d, ang, ux, uy = self._frame_of(pts)
        eye = (pts[R_OUT] + pts[R_IN]) / 2
        self._line(p, pts[CHEEK_R] - uy * 0.45 * d, pts[CHEEK_L] - uy * 0.9 * d, "#151515", max(2, d * 0.05))
        self._ellipse(p, eye, 0.3 * d, 0.24 * d, ang, (20, 20, 20, 250))
        top = (pts[LIP_TOP] + pts[NOSE_BASE]) / 2
        for side in (-1, 1):
            a = top + side * ux * 0.05 * d
            b = top + side * ux * 0.45 * d - uy * 0.08 * d
            self._line(p, a, b, "#3a2410", max(3, d * 0.09))
            self._ellipse(p, b - uy * 0.06 * d, 0.06 * d, 0.06 * d, 0, None, "#3a2410", max(2, d * 0.04))

    def _party(self, p, pts, blend, now):
        d, ang, ux, uy = self._frame_of(pts)
        base = pts[FOREHEAD] + uy * 0.1 * d       # (on the head, the forehead point is at the hairline)
        tip = base - uy * 1.3 * d + ux * 0.1 * d
        left, right = base - ux * 0.5 * d, base + ux * 0.5 * d
        self._poly(p, [left, tip, right], (90, 60, 220, 235))
        for k in range(1, 4):                   # stripes
            f = k / 4
            self._line(p, left + (tip - left) * f, right + (tip - right) * f, "#ffd23f", max(2, d * 0.04))
        self._ellipse(p, tip, 0.12 * d, 0.12 * d, 0, (255, 80, 120, 240))

    def _neon(self, p, pts, blend, now):
        from PySide6.QtGui import QColor
        from .facequality import regions
        lines = np.array(regions()[1])
        lines = lines[(lines < len(pts)).all(axis=1)]
        hue = int(now * 60) % 360
        for k, (a, b) in enumerate(lines[::2]):
            col = QColor.fromHsv((hue + int(pts[a][1] / 3)) % 360, 255, 255, 200)
            self._line(p, pts[a], pts[b], col.name(), 1.5)

    # -- reactions ----------------------------------------------------------------------------------------------
    def _react(self, pts, blend, now, mirrored):
        d, _, ux, uy = self._frame_of(pts)
        mouth = (pts[LIP_TOP] + pts[LIP_BOT]) / 2
        if blend.get("mouthPucker", 0.0) > KISS and random.random() < 0.35:
            self.particles.append([mouth[0], mouth[1], random.uniform(-40, 40), random.uniform(-160, -90), now,
                                   1.6, "heart", d])
        smile = (blend.get("mouthSmileLeft", 0.0) + blend.get("mouthSmileRight", 0.0)) / 2
        if smile > SMILE and random.random() < 0.4:
            c = pts[random.choice((R_OUT, L_OUT))] + uy * random.uniform(-0.3, 0.3) * d
            self.particles.append([c[0], c[1], random.uniform(-60, 60), random.uniform(-80, -20), now, 0.9,
                                   "spark", d])
        self.particles = self.particles[-80:]

    def _particles(self, p, dt, now):
        keep = []
        for q in self.particles:
            age = now - q[4]
            if age > q[5]:
                continue
            q[0] += q[2] * dt
            q[1] += q[3] * dt
            fade = 1 - age / q[5]
            size = q[7] * (0.18 if q[6] == "heart" else 0.08)
            if q[6] == "heart":
                self._text(p, (q[0], q[1]), "♥", size * (1 + 0.5 * age), "#%02xff3366" % int(255 * fade))
            else:
                self._text(p, (q[0], q[1]), "✦", size * 2, "#%02xffe066" % int(255 * fade))
            keep.append(q)
        self.particles = keep


def blend_of(tracker):
    """The tracker's expressions as {name: score} (empty when unknown)."""
    bs = getattr(tracker, "blendshapes", None)
    return {c.category_name: c.score for c in bs} if bs else {}
