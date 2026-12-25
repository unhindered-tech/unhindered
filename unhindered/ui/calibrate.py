"""Calibration in the app: a full-screen window over the running tracker (no restart, no separate
program). Same steps and checks as `unhindered --calibrate` (calibration.py). Confirm a step by holding still
(calibration.HoldStill: hands-free), or with End, Space, Enter or a click; Esc cancels (nothing is saved). Tracking
output is off meanwhile."""
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..calibration import Calibration, HoldStill
from ..config import load_calibration, save_calibration
from . import theme
from ..i18n import tr

MARK = "#ffb000"


class CalibrationWindow(QWidget):
    finished = Signal(bool)                     # True = saved

    def __init__(self, runner):
        super().__init__()
        self.setWindowTitle(tr("unhindered calibration"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setCursor(Qt.BlankCursor)
        self.runner = runner
        self.cal = Calibration()
        self.hold = HoldStill()                 # hands-free: holding still confirms
        self.log = []                           # results of the confirmed steps, shown small
        self.was_on = runner.on_target()
        if runner.engine:
            runner.set_on(False)         # no pointer movement or clicks while calibrating
        runner.cal_confirms = 0
        runner.cal_samples = []
        self.timer = QTimer(self, interval=20)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.closed = False

    def _tick(self):
        r = self.runner
        samples, r.cal_samples = r.cal_samples or [], []
        for s in samples:
            self.cal.feed(*(s if s is not None else (None,) * 5))
        if samples and not self.cal.done:
            c = self.cal
            values = c.recent[-1] if c.face and c.recent else None
            first = c.phase == "edges" and c.i == 0 and not c.mouth_step
            act = self.hold((c.phase, c.i, c.mouth_step), time.monotonic(), values, first)
            if act == "confirm":
                self.confirm()
            elif act == "skip":
                self.skip()
        if r.cal_confirms:
            r.cal_confirms = 0
            self.confirm()
        if not r.isRunning():
            self.end(False)
        self._say_step()
        self.update()

    def _say_step(self):
        """Each new step's instructions are said by a screen reader (they are only painted)."""
        if self.closed or self.cal.done:
            return
        _, title, lines = self.cal.screen()
        if title != getattr(self, "_said", None):
            self._said = title
            from .badge import announce
            announce(self, " ".join([title] + list(lines)))

    def confirm(self):
        line = self.cal.confirm()
        if line:
            self.log = (self.log + [line])[-4:]
        if self.cal.done:
            save_calibration(self.cal.result(load_calibration()),
                             (getattr(self.runner, "cfg", None) or {}).get("camera"))   # (kept for this camera too)
            self.end(True)

    def end(self, saved):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.runner.cal_samples = None
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit(saved)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.end(False)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_End):
            self.confirm()
        elif e.key() == Qt.Key_S:               # "this is as far as I can"
            self.skip()

    def skip(self):
        line = self.cal.skip()
        if line:
            self.log = (self.log + [line])[-4:]
        if self.cal.done:
            save_calibration(self.cal.result(load_calibration()),
                             (getattr(self.runner, "cfg", None) or {}).get("camera"))   # (kept for this camera too)
            self.end(True)

    def mousePressEvent(self, e):
        self.confirm()

    def closeEvent(self, e):
        if not self.closed:
            self.end(False)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.NIGHT.BG))
        where, title, lines = self.cal.screen() if not self.cal.done else ("centre", "Saved", [])
        m = 60
        x, y = {"centre": (w / 2, h / 2), "left": (m, h / 2), "right": (w - m, h / 2),
                "up": (w / 2, m), "down": (w / 2, h - m)}[where]
        pen = QPen(QColor(MARK), 3)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for r in (40, 22):
            p.drawEllipse(QPointF(x, y), r, r)
        held = self.hold.progress(time.monotonic())
        if held > 0:                            # holding still: a ring fills up, then it confirms
            p.setPen(QPen(QColor(theme.NIGHT.OK), 6))
            p.drawArc(QRectF(x - 50, y - 50, 100, 100), 90 * 16, -int(360 * 16 * held))
            p.setPen(pen)
        p.setPen(QPen(QColor(MARK), 1))
        p.drawLine(QPointF(x - 55, y), QPointF(x + 55, y))
        p.drawLine(QPointF(x, y - 55), QPointF(x, y + 55))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(MARK))
        p.drawEllipse(QPointF(x, y), 6, 6)
        ty = h * (0.30 if where == "down" else 0.62)
        f = QFont()
        f.setPointSize(24)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(MARK))
        p.drawText(QRectF(0, ty - 40, w, 50), Qt.AlignCenter, title)
        f.setPointSize(15)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.TEXT))
        body = "\n".join(lines).replace(tr("Then confirm."), tr("Then hold still for 2 seconds (or press End or "
                                                                 "Space; Esc = cancel)."))
        if not self.cal.mouth_step and not (self.cal.phase == "edges" and self.cal.i == 0):
            body += "\n" + tr("Can't go further? Hold still a little longer, or press S: this is as far as I can.")
        p.drawText(QRectF(0, ty + 14, w, 120), Qt.AlignHCenter | Qt.AlignTop, body)
        # mouth bar and messages
        bw = 320
        bx, by = (w - bw) / 2, ty + 140
        p.fillRect(QRectF(bx, by, bw, 10), QColor(theme.NIGHT.PANEL))
        p.fillRect(QRectF(bx, by, bw * min(max(self.cal.mouth_now(), 0), 1), 10), QColor(theme.NIGHT.ACCENT))
        f.setPointSize(10)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.DIM))
        p.drawText(QRectF(0, by + 14, w, 20), Qt.AlignCenter, tr("mouth"))
        note = self.cal.msg if self.cal.face else "no face: is the camera uncovered?"
        if note:
            f.setPointSize(15)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.NIGHT.BAD))
            p.drawText(QRectF(0, by + 40, w, 30), Qt.AlignCenter, note)
        f.setPointSize(10)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.FAINT))
        p.drawText(QRectF(20, h - 20 - 16 * len(self.log), w - 40, 16 * len(self.log)), Qt.AlignLeft | Qt.AlignBottom,
                   "\n".join(self.log))
