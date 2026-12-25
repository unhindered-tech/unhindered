"""Eyes with the infrared camera (research): a dot jumps between places on the screen, the head stays still and the
eyes look at it. Saved per lit frame: small crops of both eyes (the only pictures this app ever saves, asked first),
where the eyes' light reflections are, the face tracker's eye points when it sees the face, and where the dot was.
For measuring whether eye direction can be read from the pupil and the reflection (research: eye direction from an
infrared webcam). Saved in data_dir()/eye-tests/<date-time>/ (eyes.npz + meta.json, and eyes-preview.png to look
at), apart from the recordings the app learns from."""
import json
import random
import threading
import time

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import theme
from .widgets import auto_start

ROUNDS = 2
PLACES = [(x, y) for y in (0.1, 0.5, 0.9) for x in (0.08, 0.5, 0.92)] + [(0.3, 0.3), (0.7, 0.3), (0.3, 0.7), (0.7, 0.7)]
DOT_S = 2.5                     # per place (the first ~0.5 s the eyes are still moving there)
IRIS = (468, 473)               # the face tracker's iris centres (person's right, left)
CORNERS = (33, 133, 362, 263)


def consent_text():
    return tr("This research recording saves small pictures of your EYES (two 40x40 pixel crops per camera frame, "
              "about a minute), plus where a dot on the screen was. Nothing else of the camera picture is saved. It "
              "stays on this computer, in its own folder (%s), apart from the recordings the app learns from: delete "
              "it any time. It is for measuring whether the infrared camera can tell where you look.")


def preview(path, crops, rows, per_row=4):
    """A picture to look at the recording: per dot place one frame (1.2 s in), both eyes enlarged 6x."""
    import cv2
    rows = np.asarray(rows, float)
    tiles = []
    for place in range(int(rows[:, 1].max()) + 1 if len(rows) else 0):
        idx = np.where((rows[:, 1] == place) & (rows[:, 4] > 1.2))[0]
        if not len(idx):                        # (a place left early: its first frame)
            idx = np.where(rows[:, 1] == place)[0]
        if not len(idx):
            continue
        c = crops[idx[0]]
        pair = np.hstack([cv2.resize(c[0], (240, 240), interpolation=cv2.INTER_NEAREST),
                          cv2.resize(c[1], (240, 240), interpolation=cv2.INTER_NEAREST)])
        cv2.putText(pair, "dot %.2f, %.2f" % tuple(rows[idx[0], 2:4]), (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 255, 1)
        tiles.append(pair)
    if not tiles:
        return
    while len(tiles) % per_row:
        tiles.append(np.zeros_like(tiles[0]))
    cv2.imwrite(str(path), np.vstack([np.hstack(tiles[i:i + per_row]) for i in range(0, len(tiles), per_row)]))


class EyeRecording(QWidget):
    finished = Signal(object)                   # the folder, or None when nothing was saved

    def __init__(self, runner, posture=None):
        super().__init__()
        self.setWindowTitle(tr("unhindered eye recording"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setCursor(Qt.BlankCursor)
        self.runner, self.posture = runner, posture
        self.plan = []
        for _ in range(ROUNDS):
            places = list(PLACES)
            random.shuffle(places)
            self.plan += places
        self.i, self.t0 = -1, None              # -1: waiting for Space
        self.rows, self.crops = [], []
        self.near, self.found = None, True
        self.lock = threading.Lock()
        self.closed = False
        self.was_on = runner.on_target()
        if runner.engine:
            runner.set_on(False)                # (looking around must not move the pointer or click)
        runner.frame_hook = self._frame
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _frame(self, engine, tracker):
        """Tracker thread: one row per lit frame while a dot is shown."""
        import cv2
        from .. import eyes
        frame = tracker.frame
        if frame is None or self.i < 0:
            return
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        pair = eyes.eye_pair(grey, self.near)
        lm = tracker.landmarks
        h, w = grey.shape[:2]
        pts = [(lm[k].x * w, lm[k].y * h) for k in IRIS + CORNERS] if lm is not None else [(np.nan, np.nan)] * 6
        centres = (pair or (pts[0], pts[1])) if lm is not None else pair
        now = time.monotonic()
        with self.lock:
            if self.closed or self.i >= len(self.plan):
                return
            self.found = centres is not None
            if centres is None or np.isnan(centres[0][0]):
                return
            self.near = pair or self.near
            dot = self.plan[self.i]
            self.crops.append(np.stack([eyes.crop(grey, centres[0]), eyes.crop(grey, centres[1])]))
            self.rows.append([now, self.i, dot[0], dot[1], now - self.t0]
                             + [v for c in (pair or ((np.nan, np.nan), (np.nan, np.nan))) for v in c]
                             + [v for c in centres for v in c] + [v for p in pts for v in p])

    def _tick(self):
        auto_start(self, self.i < 0, self.start)       # (hands-free: starts by itself)
        now = time.monotonic()
        if self.i >= 0 and now - self.t0 >= DOT_S:
            self.i, self.t0 = self.i + 1, now
            if self.i >= len(self.plan):
                self.end(True)
                return
        if self.runner.cal_confirms:
            self.runner.cal_confirms = 0
            self.start()
        if not self.runner.isRunning():
            self.end(False)
        self.update()

    def start(self):
        if self.i < 0:
            self.i, self.t0 = 0, time.monotonic()

    def end(self, complete):
        if self.closed:
            return
        with self.lock:
            self.closed = True
        self.timer.stop()
        self.runner.frame_hook = None
        out = self.save(complete) if self.rows else None
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit(out)

    def save(self, complete):
        from ..system import data_dir
        out = data_dir() / "eye-tests" / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out / "eyes.npz", crops=np.array(self.crops, np.uint8), rows=np.array(self.rows, float))
        size = self.screen().size()
        meta = {"protocol": "eyes_ir", "complete": complete, "places": len(self.plan) if complete else self.i,
                "dot_s": DOT_S, "screen": [size.width(), size.height()], "posture": self.posture,
                "rows": "time, place index, dot x, dot y (0-1 of the screen), seconds since the dot appeared, "
                        "reflection right x y, reflection left x y (nan: not found), crop centre right x y, left x y, "
                        "face tracker: iris right x y, iris left x y, corners 33 133 362 263 x y (nan: no face)",
                "crops": "per row: [right eye, left eye] 40x40 grey, centred on the reflection (else the iris point)"}
        (out / "meta.json").write_text(json.dumps(meta, indent=1))
        preview(out / "eyes-preview.png", self.crops, self.rows)
        print("unhindered: eye recording saved: %d frames" % len(self.rows), flush=True)
        return out

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.end(False)
        elif e.key() in (Qt.Key_Space, Qt.Key_End):
            self.start()

    def closeEvent(self, e):
        if not self.closed:
            self.end(False)
        e.accept()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(0, 0, 0))
        f = QFont()

        def text(y, s, size, colour, bold=False):
            f.setPointSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(colour))
            p.drawText(QRectF(0, y, w, 60), Qt.AlignCenter, s)
        if self.i < 0:
            text(h / 2 - 60, tr("Keep your head still and look at the dot with your eyes."), 22, theme.NIGHT.TEXT, True)
            text(h / 2, tr("It jumps to %d places (about %d s). Space or End = start, Esc = stop.")
                 % (len(self.plan), round(len(self.plan) * DOT_S)), 15, theme.NIGHT.DIM)
        elif self.i < len(self.plan):
            x, y = self.plan[self.i]
            r = 14
            p.setBrush(QColor(theme.NIGHT.ACCENT))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(x * w - r, y * h - r, 2 * r, 2 * r))
            p.setBrush(QColor(0, 0, 0))
            p.drawEllipse(QRectF(x * w - 3, y * h - 3, 6, 6))
        if not self.found:
            text(h - 90, tr("eyes not found: is the infrared camera chosen and your face in view?"), 14, theme.NIGHT.BAD, True)
