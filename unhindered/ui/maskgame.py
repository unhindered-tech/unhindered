"""Face masks (a minigame): the camera picture as a mirror, full screen, wearing a mask that follows the face. Raise the
eyebrows (or press the arrow keys) for the next mask; kiss, smile or open the mouth for its reactions. M puts the mask
on the meeting webcam too. Tracking output is off meanwhile; nothing is recorded."""
import time

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from .. import masks
from . import theme

NEXT_WAIT_S = 0.8               # raised eyebrows switch the mask at most this often


class MaskGame(QWidget):
    finished = Signal()

    def __init__(self, runner, store=None):
        super().__init__()
        self.setWindowTitle(tr("unhindered face masks"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.runner, self.store = runner, store
        self.mask = 0
        self.painter = masks.MaskPainter()
        self.brows_was, self.switched = False, 0.0
        self.note, self.note_t = "", 0.0
        self.closed = False
        self.was_on, self.was_gestures = runner.on_target(), runner.show_gestures
        if runner.engine:
            runner.set_on(False)
        runner.show_gestures = True             # (raised eyebrows switch masks)
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def name(self):
        return masks.MASKS[self.mask]

    def next(self, step=1):
        self.mask = (self.mask + step) % len(masks.MASKS)
        self.switched = time.monotonic()

    def _tick(self):
        snap = self.runner.snapshot
        brows = snap is not None and "Brows_Up" in (snap.active or ())
        if brows and not self.brows_was and time.monotonic() - self.switched > NEXT_WAIT_S:
            self.next()
        self.brows_was = brows
        if not self.runner.isRunning():
            self.end()
        self.update()

    def to_webcam(self):
        """M: the meeting webcam wears this mask too (General page: the virtual camera)."""
        if self.store is not None:
            self.store.set("vcam_mask", self.name())
            self.note, self.note_t = tr("The meeting webcam wears it too (when it is on: General page)."), time.monotonic()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.end()
        elif e.key() in (Qt.Key_Right, Qt.Key_Space):
            self.next()
        elif e.key() == Qt.Key_Left:
            self.next(-1)
        elif e.key() == Qt.Key_M:
            self.to_webcam()

    def end(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.runner.show_gestures = self.was_gestures
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit()

    def closeEvent(self, e):
        if not self.closed:
            self.end()
        e.accept()

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(0, 0, 0))
        snap = self.runner.snapshot
        if snap is not None and snap.frame is not None:
            img = np.ascontiguousarray(snap.frame[:, ::-1])         # a mirror
            self.painter.draw(img, snap.landmarks, self.name(), snap.blend, mirrored=True)
            ih, iw = img.shape[:2]
            q = QImage(img.data, iw, ih, img.strides[0], QImage.Format_BGR888)
            scale = min(w / iw, h / ih)
            dw, dh = iw * scale, ih * scale
            p.drawImage(QRectF((w - dw) / 2, (h - dh) / 2, dw, dh), q)
        f = QFont()
        f.setPointSize(22)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.TEXT))
        p.drawText(QRectF(0, 16, w, 44), Qt.AlignCenter, tr(masks.NAMES[self.name()]))
        f.setPointSize(12)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.DIM))
        p.drawText(QRectF(0, h - 44, w, 30), Qt.AlignCenter,
                   tr("Raise your eyebrows (or the arrow keys) for the next mask; kiss, smile or open your mouth. "
                      "M = on the meeting webcam too, Esc = close."))
        if self.note and time.monotonic() - self.note_t < 3:
            p.setPen(QColor(theme.NIGHT.OK))
            p.drawText(QRectF(0, h - 80, w, 30), Qt.AlignCenter, self.note)
