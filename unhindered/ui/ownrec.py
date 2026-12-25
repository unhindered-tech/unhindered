"""Your own recording, labelled by you: any running camera (the main one or an extra one, e.g. a camera aimed down at
the desk), its hands, face or both, and a label per frame that you set: with the keys 1-9 (or clicking a label), or
prompted by the app in turn (every few seconds, so both hands can stay where they are). For trying out new ideas (a
mouse made of a desk camera ...) with your own data.

Saved in data_dir()/own-recordings/<date-time>-<name>/: frames.npz (per frame: time, label, hand points with their
side and the recogniser's gesture, face points and expressions) + meta.json; numbers only, unless "also the picture"
is ticked (then a small video next to it). Apart from the recordings the app learns from."""
import json
import threading
import time

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ..i18n import tr
from . import theme
from .widgets import frame_image

VIDEO_SIZE = (320, 240)         # "also the picture": a small video (MJPG)
MAX_FRAMES = 30 * 60 * 30       # 30 minutes at 30 frames a second


def cameras_running(runner):
    """[(key, shown name)] of the cameras running now: "main" and each extra camera's number."""
    from ..system import camera_name, cameras
    names = dict(cameras())
    out = [("main", tr("main camera (%s)") % names.get(runner.cfg.get("camera"), runner.cfg.get("camera")))]
    for c, s in getattr(runner, "streams", []):
        if not s.error:
            out.append((str(c["camera"]), names.get(c["camera"], camera_name(c["camera"]))))
    return out


class OwnRecording(QWidget):
    finished = Signal(object)                   # the folder, or None

    def __init__(self, runner, here):
        super().__init__()
        self.setWindowTitle(tr("unhindered: your own recording"))
        self.runner, self.here = runner, here
        self.recording, self.rows, self.closed, self.per_label = False, [], False, {}
        self.lock = threading.Lock()
        self.hand_worker = self.face_tracker = self.pose_tracker = None
        self.last_frame_id, self.shown = None, None
        self.video, self.out = None, None
        self.label_i, self.prompt_t = 0, None
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.camera = QComboBox()
        for key, name in cameras_running(runner):
            self.camera.addItem(name, key)
        form.addRow(tr("Camera"), self.camera)
        self.what = QComboBox()
        for v, t in (("hands", "hands"), ("face", "face"), ("both", "hands and face"),
                     ("feet", "feet (body pose: hips, knees, ankles, heels, toes)")):
            self.what.addItem(tr(t), v)
        form.addRow(tr("Record"), self.what)
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("e.g. desk mouse"))
        form.addRow(tr("Name"), self.name)
        self.labels = QLineEdit(tr("move, left click, right click, rest"))
        self.labels.setToolTip(tr("comma separated; keys 1-9 pick them while recording"))
        form.addRow(tr("Labels"), self.labels)
        prompt_row = QWidget()
        ph = QHBoxLayout(prompt_row)
        ph.setContentsMargins(0, 0, 0, 0)
        self.prompt = QCheckBox(tr("the app prompts the labels in turn, every"))
        self.prompt_s = QDoubleSpinBox()
        self.prompt_s.setRange(1.0, 60.0)
        self.prompt_s.setValue(4.0)
        self.prompt_s.setSuffix(" s")
        ph.addWidget(self.prompt)
        ph.addWidget(self.prompt_s)
        ph.addStretch(1)
        form.addRow("", prompt_row)
        self.picture = QCheckBox(tr("also the picture (a small video, 320x240)"))
        form.addRow("", self.picture)
        lay.addLayout(form)
        self.view = _View(self)
        lay.addWidget(self.view, 1)
        self.buttons = QWidget()
        bh = QHBoxLayout(self.buttons)
        bh.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.buttons)
        hint = QLabel(tr("Switch the label whenever you do something else: keys 1-9 or these buttons (or tick the "
                         "box above and the app switches them in turn). Each frame gets the label of that moment."))
        hint.setObjectName("faint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.start_b = QPushButton(tr("Start recording"))
        from .widgets import recording
        recording(self.start_b)
        self.start_b.setObjectName("primary")
        self.start_b.clicked.connect(self.toggle)
        row.addWidget(self.start_b)
        self.state = QLabel("")
        self.state.setObjectName("faint")
        row.addWidget(self.state, 1)
        lay.addLayout(row)
        self.labels.editingFinished.connect(self._label_buttons)
        self._label_buttons()
        self.resize(760, 640)
        runner.frame_hook = self._frame
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # -- labels ----------------------------------------------------------------------------------------------------
    def label_list(self):
        return [x.strip() for x in self.labels.text().split(",") if x.strip()][:9] or [tr("unlabelled")]

    def _label_buttons(self):
        while self.buttons.layout().count():
            w = self.buttons.layout().takeAt(0).widget()
            if w:
                w.hide()                        # gone now (deleteLater only acts in the next event loop turn)
                w.deleteLater()
        for k, name in enumerate(self.label_list()):
            b = QPushButton("%d  %s" % (k + 1, name))
            b.clicked.connect(lambda _=False, k=k: self.set_label(k))
            self.buttons.layout().addWidget(b)
        self.set_label(min(self.label_i, len(self.label_list()) - 1))

    def set_label(self, k):
        self.label_i = k
        for i in range(self.buttons.layout().count()):
            w = self.buttons.layout().itemAt(i).widget()
            if w is not None:
                w.setObjectName("primary" if i == k else "")
                w.style().unpolish(w)
                w.style().polish(w)

    def current_label(self):
        names = self.label_list()
        return names[min(self.label_i, len(names) - 1)]

    # -- recording ---------------------------------------------------------------------------------------------------
    def toggle(self):
        if self.recording:
            self.stop()
        else:
            self.recording, self.t0, self.prompt_t = True, time.monotonic(), time.monotonic()
            with self.lock:
                self.rows, self.per_label = [], {}
            for w in (self.camera, self.what, self.labels, self.picture):     # (the name can still change)
                w.setEnabled(False)
            self.start_b.setText(tr("Stop and save"))

    def stop(self):
        if not self.recording:
            return
        self.recording = False
        if self.video is not None:
            self.video.release()
            self.video = None
        self.out = self.save()
        self.state.setText(tr("Saved: %s") % self.out if self.out else tr("Nothing recorded."))
        for w in (self.camera, self.what, self.labels, self.picture, self.name):
            w.setEnabled(True)
        self.start_b.setText(tr("Start recording"))

    def _frame_of(self, tracker):
        key = self.camera.currentData()
        if key == "main":
            return tracker.frame, tracker
        for c, s in getattr(self.runner, "streams", []):
            if str(c["camera"]) == key:
                return s.latest(), None
        return None, None

    def _frame(self, engine, tracker):
        """Tracker thread: the chosen camera's newest frame -> its hands and face (what is asked for)."""
        frame, own = self._frame_of(tracker)
        if frame is None or id(frame) == self.last_frame_id:
            return
        self.last_frame_id = id(frame)
        what = self.what.currentData()
        now = time.monotonic()
        hands, face, blend, body = [], None, None, None
        from .. import system
        if system.MODELS_OFF:                   # (this processor cannot run the models: the picture only)
            what = "none"
        if what == "feet":
            if self.pose_tracker is None:
                from ..pose import MODEL, PoseTracker
                self.pose_tracker = PoseTracker(self.here / "models" / MODEL)
            body = self.pose_tracker.detect(frame)
        if what in ("hands", "both"):
            if self.hand_worker is None:
                from ..handworker import HandWorker
                self.hand_worker = HandWorker(self.here / "models" / "gesture_recognizer.task", 2)
            self.hand_worker.submit(frame, int(now * 1000))
            hands = list(self.hand_worker.latest)
        if what in ("face", "both"):
            if own is not None:                 # the main camera: its own face tracker has it
                lm, bs = own.landmarks, own.blendshapes
            else:
                if self.face_tracker is None:
                    from ..tracker import Tracker
                    self.face_tracker = Tracker(self.here / "models" / "face_landmarker.task", capture=False)
                self.face_tracker.process(frame)
                lm, bs = self.face_tracker.landmarks, self.face_tracker.blendshapes
            face = np.array([(p.x, p.y, p.z) for p in lm], np.float32) if lm else None
            blend = np.array([c.score for c in bs], np.float32) if bs else None
        with self.lock:
            self.shown = (frame, hands, face, body)
            if self.recording and len(self.rows) < MAX_FRAMES:
                label = self.current_label()
                self.rows.append((now - self.t0, label, hands, face, blend, body))
                self.per_label[label] = self.per_label.get(label, 0) + 1
                if self.picture.isChecked():
                    self._video_frame(frame)

    def _video_frame(self, frame):
        import cv2
        if self.video is None:
            from ..system import data_dir
            self.folder = data_dir() / "own-recordings" / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"),
                                                                      _safe(self.name.text()) or "recording"))
            self.folder.mkdir(parents=True, exist_ok=True)
            self.video = cv2.VideoWriter(str(self.folder / "video.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30,
                                         VIDEO_SIZE)
        self.video.write(cv2.resize(frame if frame.ndim == 3 else cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR), VIDEO_SIZE))

    def save(self):
        with self.lock:
            rows = list(self.rows)
        if not rows:
            return None
        from ..system import data_dir
        name = _safe(self.name.text()) or "recording"
        folder = getattr(self, "folder", None)
        if folder is None:
            folder = data_dir() / "own-recordings" / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), name))
        elif not folder.name.endswith("-" + name):     # renamed while recording (the video's folder follows)
            stamp = folder.name.split("-")[0] + "-" + folder.name.split("-")[1]
            new = folder.with_name("%s-%s" % (stamp, name))
            if not new.exists():
                folder.rename(new)
                folder = new
        folder.mkdir(parents=True, exist_ok=True)
        hands = np.full((len(rows), 2, 21, 3), np.nan, np.float32)
        sides = np.full((len(rows), 2), "", "<U5")
        gestures = np.full((len(rows), 2), "", "<U16")
        scores = np.zeros((len(rows), 2), np.float32)
        for k, r in enumerate(rows):
            for h, (side, g, score, pts) in enumerate(r[2][:2]):
                hands[k, h] = [(p.x, p.y, p.z) for p in pts]
                sides[k, h], gestures[k, h], scores[k, h] = side or "", g or "", score
        data = {"t": np.array([r[0] for r in rows]), "label": np.array([r[1] for r in rows]),
                "hands": hands, "hand_side": sides, "hand_gesture": gestures, "hand_score": scores}
        if any(r[3] is not None for r in rows):
            data["face"] = np.array([r[3] if r[3] is not None else np.full((478, 3), np.nan, np.float32)
                                     for r in rows], np.float32)
            data["blendshapes"] = np.array([r[4] if r[4] is not None else np.full(52, np.nan, np.float32)
                                            for r in rows], np.float32)
        if any(r[5] is not None for r in rows):
            data["pose"] = np.array([r[5] if r[5] is not None else np.full((33, 4), np.nan, np.float32)
                                     for r in rows], np.float32)
        np.savez_compressed(folder / "frames.npz", **data)
        cam = self.camera.currentText()
        (folder / "meta.json").write_text(json.dumps({
            "protocol": "own", "name": self.name.text(), "camera": cam, "record": self.what.currentData(),
            "labels": self.label_list(), "prompted_every_s": self.prompt_s.value() if self.prompt.isChecked() else None,
            "frames": len(rows), "seconds": round(rows[-1][0], 1), "video": (folder / "video.avi").exists(),
            "hands": "per frame up to 2 hands x 21 points (x, y 0-1 of the picture, z), hand_side as MediaPipe says, "
                     "hand_gesture / hand_score: its gesture recogniser",
            "face": "478 face points and 52 expression scores per frame (nan: no face)",
            "pose": "33 body points per frame (x, y 0-1, z, visibility; MediaPipe Pose: 27/28 ankles, 29/30 heels, "
                    "31/32 toes, odd = the person's left; nan: nobody seen)"}, indent=1))
        self.folder = None
        print("unhindered: own recording saved: %d frames" % len(rows), flush=True)
        return folder

    def _tick(self):
        if self.recording and self.prompt.isChecked() and time.monotonic() - self.prompt_t >= self.prompt_s.value():
            self.prompt_t = time.monotonic()
            self.set_label((self.label_i + 1) % len(self.label_list()))
        with self.lock:
            n, per = len(self.rows), dict(self.per_label)
        if self.recording:
            self.state.setText(tr("Recording: %d frames, now: %s") % (n, self.current_label()) + "   (" +
                               ", ".join("%s %d" % (k, v) for k, v in per.items()) + ")")
        if not self.runner.isRunning() or self.runner.frame_hook != self._frame:
            self.end()
            return
        self.view.update()

    def keyPressEvent(self, e):
        k = e.key() - Qt.Key_1
        if 0 <= k < 9 and k < len(self.label_list()):
            self.set_label(k)
        elif e.key() == Qt.Key_Space:
            self.toggle()
        elif e.key() == Qt.Key_Escape:
            self.close()

    def end(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.stop()
        if self.runner.frame_hook == self._frame:
            self.runner.frame_hook = None
        if self.hand_worker is not None:
            self.hand_worker.close()
        if self.face_tracker is not None:
            self.face_tracker.close()
        if self.pose_tracker is not None:
            self.pose_tracker.close()
        self.close()
        self.finished.emit(self.out)

    def closeEvent(self, e):
        if not self.closed:
            self.end()
        e.accept()


def _safe(name):
    return "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in name.strip())[:40]


class _View(QWidget):
    """The chosen camera's picture (mirrored) with the hands and face found, and the label now in large letters."""

    def __init__(self, rec):
        super().__init__()
        self.rec = rec
        self.setMinimumHeight(320)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0d0f12"))
        with self.rec.lock:
            shown = self.rec.shown
        if shown is None:
            p.setPen(QColor(theme.NIGHT.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter, tr("no picture from this camera yet"))
            return
        frame, hands, face, body = shown
        fh, fw = frame.shape[:2]
        k = min(self.width() / fw, self.height() / fh)
        W, H = fw * k, fh * k
        ox, oy = (self.width() - W) / 2, (self.height() - H) / 2
        p.drawImage(int(ox), int(oy), frame_image(frame, int(W), int(H)))
        from PySide6.QtCore import QLineF, QPointF
        from PySide6.QtGui import QPen
        at = lambda x, y: QPointF(ox + (1 - x) * W, oy + y * H)     # noqa: E731
        if face is not None:
            from PySide6.QtGui import QPolygonF
            p.setPen(QPen(QColor(63, 194, 122, 170), 1.6))
            p.drawPoints(QPolygonF([at(x, y) for x, y, _ in face[::4]]))
        if body is not None:                    # legs and feet (the feet's points bigger)
            from ..pose import FEET, LEGS
            p.setPen(QPen(QColor(theme.NIGHT.CYAN), 2.5))
            seen = lambda k: body[k][3] > 0.3                       # noqa: E731
            p.drawLines([QLineF(at(*body[a][:2]), at(*body[b][:2])) for a, b in LEGS if seen(a) and seen(b)])
            p.setBrush(QColor(theme.NIGHT.CYAN))
            for k in FEET:
                if seen(k):
                    p.drawEllipse(at(*body[k][:2]), 4.5, 4.5)
        from ..virtualcam import hand_lines
        for side, g, score, pts in hands:
            q = [at(pt.x, pt.y) for pt in pts]
            if len(q) >= 21:
                p.setPen(QPen(QColor(theme.NIGHT.WARN), 2))
                p.drawLines([QLineF(q[a], q[b]) for a, b in hand_lines()])
                p.drawText(q[0] + QPointF(-20, 18), "%s %s" % (side or "?", g or ""))
        f = QFont()
        f.setPointSize(26)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.BAD if self.rec.recording else theme.NIGHT.TEXT))
        p.drawText(QRectF(0, 8, self.width(), 50), Qt.AlignCenter,
                   ("● " if self.rec.recording else "") + self.rec.current_label())
