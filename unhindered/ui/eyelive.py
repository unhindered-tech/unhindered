"""Live eye tracking (infrared camera, research). A calibration in stages: first the head still (the centre, then 13
places), then the dot stays at a place while the head moves, a little and then more, so the model learns how the
head's position changes the eye pictures (it gets the head's position and angles next to the eye pictures). From the
second stage on, the live estimate is shown.

After it: a ring follows where the eyes look (an arrow at the edge when they look off the screen). Each calibration
point shows how far off a model that did not learn from it is. A click anywhere trains there, with the expression
chosen with 1 / 2 / 3 (normal = green, eyebrows raised = blue, frown = red: expressions change the eye pictures); a
click at the screen's edge trains looking past the edge (off screen). With one eye out of view (the head turned away)
a one-eye model takes over. Next to it: both eye pictures, the head's angles, the gestures on and what the bindings
would do. Tracking output is off meanwhile. Nothing is saved unless S is pressed (the calibration), or the Test page's
"record" box was ticked: then every frame while the window is open (eye crops, head numbers, the estimate, the
dot and expression while calibrating), saved into eye-tests/ when it closes."""
import json
import random
import threading
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import theme
from .eyerec import PLACES

MIN_SAMPLES = 60                # calibration frames needed for the first model
CENTRE = (0.5, 0.5)
MID = [(0.25, 0.3), (0.75, 0.3), (0.25, 0.7), (0.75, 0.7)]
WIDE = [(0.1, 0.12), (0.9, 0.12), (0.1, 0.88), (0.9, 0.88)]
EDGES = [(0.5, 0.12), (0.5, 0.88), (0.1, 0.5), (0.9, 0.5)]
# (stage, instruction, places, seconds per place, expression); each stage is announced first (PAUSE_S, a countdown)
STAGES = [("still", "Keep your head still and look at the dot.", None, 2.5, "normal"),
          ("small", "Keep your eyes on the dot and move your head a little: turn, nod, tilt, slowly.",
           [CENTRE] + MID, 5.0, "normal"),
          ("big", "Keep your eyes on the dot and move your head more: further left, right, up, down.",
           [CENTRE] + WIDE + EDGES, 6.0, "normal"),     # (more places: big head movements need more examples)
          ("brows", "Keep your head still and your eyes on the dot: raise your eyebrows and lower them again, "
                    "a few times.", [CENTRE, (0.25, 0.3), (0.75, 0.7)], 6.0, "brows"),
          ("frown", "Keep your head still and your eyes on the dot: frown and relax again, a few times.",
           [CENTRE, (0.75, 0.3), (0.25, 0.7)], 6.0, "frown"),
          ("smile", "Keep your head still and your eyes on the dot: smile (with your eyes too) and relax again, "
                    "a few times.", [CENTRE, (0.25, 0.7), (0.75, 0.3)], 6.0, "smile")]
PAUSE_S = 3.0                   # before each stage: what comes next, and a countdown (nothing is learned meanwhile)
EXTRA_PAUSE_S = 1.5             # before a clicked point
QUICK_S = 2.0                   # a quick correction's dot (the eyes settle in 0.6 s of it)
EXTRA_S = 6.0                   # a point added by a click: look at it while moving the head
EDGE_PX = 30                    # a click this close to the screen's edge trains looking past the edge
RECORD_MAX = 30 * 60 * 15       # frames recorded at most (30 minutes at 15 lit frames a second: ~100 MB in memory)
OFF = 0.12                      # ... that far beyond the edge (share of the screen)
# expressions trained by hand (keys 1 / 2 / 3): the colour of their dots
EXPRESSIONS = {"normal": ("1", "normal", "#3ec97a"), "brows": ("2", "eyebrows raised", "#4a9eff"),
               "frown": ("3", "frown", "#ff5a5a"), "smile": ("4", "smile", "#ffc83a")}
EXPR_DO = {"normal": "Keep your eyes on the dot and move your head a little.",
           "brows": "Raise your eyebrows, keep your eyes on the dot and move your head a little.",
           "frown": "Frown, keep your eyes on the dot and move your head a little.",
           "smile": "Smile, keep your eyes on the dot and move your head a little."}
QUICK_DO = "Look at the dot (a quick correction after moving a camera)."
OFF_DO = "Look past the edge of the screen, a hand's width beyond the arrow, and move your head a little."


def off_target(x, y, w, h):
    """A click at (x, y) px: the point to train, beyond the edge when the click is at the edge (0-1 of the screen;
    below 0 or above 1 = off the screen)."""
    tx, ty = x / w, y / h
    if x <= EDGE_PX:
        tx = -OFF
    elif x >= w - EDGE_PX:
        tx = 1 + OFF
    if y <= EDGE_PX:
        ty = -OFF
    elif y >= h - EDGE_PX:
        ty = 1 + OFF
    return round(tx, 3), round(ty, 3)


class GazeOverlay(QWidget):
    """Where the eyes look, on the desktop: a ring over every program (clicks go through it; it never takes the
    keyboard). Fed by the live eye test (phase "overlay")."""

    def __init__(self, source, screen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.source = source
        from .ruler import whole
        self.setGeometry(whole(screen.geometry()))

    def paintEvent(self, _):
        g = self.source.gaze
        if g is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        x, y = float(g[0]), float(g[1])
        colour = QColor(theme.NIGHT.OK)
        colour.setAlpha(170)
        if 0 <= x <= 1 and 0 <= y <= 1:
            p.setPen(QPen(colour, 3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x * w, y * h), 26, 26)
        else:                                   # off the screen: an arrow at the edge
            cx, cy = min(max(x, 0.0), 1.0) * w, min(max(y, 0.0), 1.0) * h
            dx, dy = int(x > 1) - int(x < 0), int(y > 1) - int(y < 0)
            EyeLive._arrow(p, cx - dx * 40, cy - dy * 40, dx, dy, colour.name())


LENSES = {"off": None, "2x": 2.0, "3x": 3.0, "loupe2": 2.0, "loupe3": 3.0}   # app key eye_lens: magnify where you
                                                # look: the whole screen (the desktop's magnifier) or a loupe


class EyeLive(QWidget):
    finished = Signal()
    overlaid = Signal()                         # the overlay started: the app shows its window (the stop button)
    lens_failed = Signal(str)                   # the zoom / loupe could not start: why

    @property
    def AUTO_START_S(self):  # hands-free (auto): the calibration starts by itself after this (0: only with Space)
        from .widgets import AUTO_START_S
        return AUTO_START_S if AUTO_START_S > 0 else float("inf")

    def __init__(self, runner, store=None, record=False, method="reflection", auto=False):
        super().__init__()
        self.setWindowTitle(tr("unhindered live eye tracking"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.runner, self.store = runner, store
        self.phase = "intro"                    # intro -> calibrate (stages) -> live (or "failed"); "extra": a click
        # hands-free (auto, from the Magnifier page): it starts by itself and closes itself once the calibration is
        # saved (or failed); result: what happened, for the app to say
        self.auto, self.opened, self.result = auto, time.monotonic(), None
        self.plan, self.i, self.t0 = [], -1, None   # [(stage, place, seconds, expression)]
        self.samples = []                       # dicts (eyegaze.sample_x) + target, expression, crops
        self.models, self.errors = {}, {}       # models: camera (None = main) -> {mode: model}; errors: the main's
        self.cam_err, self.cam_weight = {}, {}  # camera -> its median place error (0-1) and its weight in the estimate
        self.latest = None                      # the newest frame's sample (eyes found), or None
        self.latest_extra = {}                  # extra camera -> its newest sample
        self.cam_state = {}                     # camera -> its last eye positions, distance, angle, pose
        self.gaze, self.mode = None, None
        from ..eyegaze import BlinkGate, Stabiliser
        self.blink, self.blinking = BlinkGate(), False     # blink frames (and a moment after) are ignored
        self.steady = Stabiliser(store.get("eye_stabilise") if store is not None else "light",
                                 store.get("eye_smooth") if store is not None else "light")   # (F: hold, G: smoothing)
        if store is not None:                   # (the Test page's choices apply at once, also to the overlay)
            store.changed.connect(self._settings_changed)
        self.pose_last, self.d_last, self.angle_last = (0.0, 0.0, 0.0), None, 0.0
        self.near, self.last_t = None, time.monotonic()
        self.expr = "normal"
        self.head_seen = []                     # (yaw, pitch, roll) at the current place (the movement meter)
        self.note = ""
        self.show_text = True                   # H: hide the instructions and the panel (a clean screen)
        self.overlay, self.output_back = None, False    # O: the ring on the desktop instead (GazeOverlay)
        self.lens = None                                # ... and zoom where you look (gazezoom.GazeZoom), if set
        self.record, self.recorded, self.saved_to = record, [], None   # every frame while open (the Test page box)
        # "reflection": an infrared camera with its own light (the eyes found by their reflections); "face": any
        # camera (the eyes cut out between the face tracker's eye corners)
        self.method = method
        from ..eyegaze import load_models, model_path
        self.main_cam = (getattr(runner, "cfg", None) or {}).get("camera")
        self.correction = None                  # (A, b): the quick correction (C / 9) on top of the models
        # the last calibration, per physical camera (another main camera or fewer cameras: each its own model):
        # straight to live (Space recalibrates; C / 9: a quick correction after moving a camera)
        saved = load_models(model_path(method, self.main_cam), self.main_cam, [v.label for v in self._views()])
        self.saved_info = None
        from ..eyegaze import ClickLearner
        from .pointer import left_down
        self.clicks = ClickLearner()            # the calibration improving from clicks while the eyes are followed
        self.left_down, self.left_was = left_down, None     # (left_down: replaceable in checks)
        if saved is not None:
            self.models, self.cam_weight, self.saved_info = saved
            self.correction = self.saved_info.get("correction")
            self.clicks = ClickLearner(self.saved_info.get("clicks", ()))
            self.phase = "intro" if auto else "live"    # (hands-free "calibrate": a new calibration, by itself)
        self.lock = threading.Lock()
        self.closed = False
        self.was_on, self.was_gestures = runner.on_target(), runner.show_gestures
        if runner.engine:
            runner.set_on(False)
        runner.show_gestures = True             # (gestures computed for the panel, also hands)
        runner.frame_hook = self._frame
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # -- tracker thread ----------------------------------------------------------------------------------------
    def _frame(self, engine, tracker):
        """Tracker thread: the eyes of this frame from the main camera, and from every extra camera with the face role
        (General page: More cameras; their own face points): one sample per camera."""
        from ..eyegaze import SETTLE_S, blink_scores
        frame = tracker.frame
        if frame is None:
            return
        self.blinking = self.blink(blink_scores(getattr(tracker, "blendshapes", None)), time.monotonic())
        pose = getattr(engine, "pose_raw", None) if engine is not None else None
        main = self._sample(None, frame, getattr(tracker, "landmarks", None), self.method, pose)
        extra = {}
        for v in self._views():                 # (each costs its face tracker's time, only while this test runs)
            f = v.stream.latest()
            if f is None:
                continue
            vp = v.tracker.process(f)
            v.shown = (f, v.tracker.landmarks if vp is not None else None)    # (the Test page's strip)
            s = self._sample(v.label, f, v.tracker.landmarks, "face", vp)
            if s is not None:
                extra[v.label] = s
        now = time.monotonic()
        with self.lock:
            self.latest, self.latest_extra = main, extra
            if main is None and not extra:
                return
            cal = self.phase in ("calibrate", "extra") and 0 <= self.i < len(self.plan)
            if self.record and cal and len(self.recorded) < RECORD_MAX:    # (only while calibrating / training)
                pause = self.plan[self.i][0] == "pause"
                target = (np.nan, np.nan) if pause else self.plan[self.i][1]
                gaze = self.gaze if self.gaze is not None else (np.nan, np.nan)
                self.recorded.append((now, "pause" if pause else self.phase, target, "" if pause else
                                      self.plan[self.i][3], main, tuple(gaze), not pause and now - self.t0 >= SETTLE_S,
                                      extra))
            if cal and self.plan[self.i][0] != "pause" and now - self.t0 >= SETTLE_S and not self.blinking:
                _, place, _, expr = self.plan[self.i]
                for cam, s in [(None, main)] + list(extra.items()):
                    if s is not None:
                        self.samples.append(dict(s, target=place, expr=expr, cam=cam))
                self.head_seen.append(self.pose_last)

    def _views(self):
        multi = getattr(self.runner, "multi", None)
        return list(multi.views) if multi is not None else []

    def _sample(self, cam, frame, lm, method, pose):
        """One camera's eyes in one frame -> a sample (eyegaze.sample_x) with its crops, or None (no eyes). cam: None
        for the main camera, else the extra camera's name; each keeps its own last eye distance, angle and pose."""
        import cv2
        from .. import eyes
        from ..eyegaze import eye_features, straighten
        st = self.cam_state.setdefault(cam, {"near": None, "d": None, "angle": 0.0, "pose": (0.0, 0.0, 0.0)})
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        h, w = grey.shape[:2]
        if method == "face":
            if lm is None:
                return None
            corners = [((lm[a].x * w, lm[a].y * h), (lm[b].x * w, lm[b].y * h)) for a, b in eyes.CORNERS]
            found = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in corners]
            crops = [eyes.eye_crop_from_corners(grey, a, b) for a, b in corners]
        else:
            iris = [(lm[k].x * w, lm[k].y * h) for k in (468, 473)] if lm is not None and len(lm) > 473 else None
            found = eyes.locate(grey, st["near"], iris)
            crops = None
        if found[0] is None and found[1] is None:
            return None
        st["near"] = [found[k] or (st["near"][k] if st["near"] else None) for k in range(2)]
        if found[0] is not None and found[1] is not None:
            st["d"] = float(np.hypot(found[1][0] - found[0][0], found[1][1] - found[0][1]))
            st["angle"] = float(np.degrees(np.arctan2(found[1][1] - found[0][1], found[1][0] - found[0][0])))
        if pose is not None:
            st["pose"] = (pose.yaw, pose.pitch, pose.roll)
        if cam is None:                         # (the main camera's, for the movement meter and the panel)
            self.near, self.d_last, self.angle_last, self.pose_last = st["near"], st["d"], st["angle"], st["pose"]
        if crops is None:
            crops = [eyes.crop(grey, p) if p is not None else None for p in found]
        crops = [straighten(c, st["angle"]) if c is not None else None for c in crops]     # (the eye line level)
        refl = method != "face"
        return {"fr": eye_features(crops[0], refl) if crops[0] is not None else None,
                "fl": eye_features(crops[1], refl) if crops[1] is not None else None,
                "pr": found[0], "pl": found[1], "d": st["d"] or 0.15 * w, "angle": st["angle"],
                "pose": st["pose"], "crops": crops}

    # -- window thread -----------------------------------------------------------------------------------------
    def calibrate(self):
        """The whole calibration from the start: each stage announced with a countdown, then its places (the head
        still; moving a little; moving more; raising the eyebrows; frowning; smiling). A quick correction is
        dropped (the new models are made for the cameras as they are)."""
        self.correction = None
        self._auto_started = True
        places = list(PLACES)
        random.shuffle(places)
        plan = []
        for stage, _, spots, secs, expr in STAGES:
            plan.append(("pause", None, PAUSE_S, stage))            # ("what comes next" in the last field)
            plan += [(stage, p, secs, expr) for p in ([CENTRE] + places if spots is None else spots)]
        with self.lock:
            self.samples, self.plan, self.i, self.t0 = [], plan, 0, time.monotonic()
            self.phase, self.head_seen = "calibrate", []
        self.models, self.errors, self.gaze = {}, {}, None
        self.setCursor(Qt.BlankCursor)

    def add_point(self, place, expr=None):
        """A click: train there (with the chosen expression), then back to live."""
        with self.lock:
            self.plan = [("pause", None, EXTRA_PAUSE_S, "extra"), ("extra", place, EXTRA_S, expr or self.expr)]
            self.i, self.t0 = 0, time.monotonic()
            self.phase, self.head_seen = "extra", []
        self.setCursor(Qt.BlankCursor)

    def _settings_changed(self, key):
        if key in ("eye_lens", "loupe_size", "loupe_follow", "loupe_pointer", "*") and not self.closed:
            self._lens()
        if key in ("eye_stabilise", "eye_smooth", "*") and not self.closed and self.store is not None:
            from ..eyegaze import Stabiliser
            if (self.steady.level, self.steady.smooth) != (self.store.get("eye_stabilise"), self.store.get("eye_smooth")):
                self.steady = Stabiliser(self.store.get("eye_stabilise"), self.store.get("eye_smooth"))

    def _fit(self, final):
        from ..eyegaze import GazeModel, fit_modes, place_errors, sample_x
        with self.lock:
            samples = list(self.samples)
        if len(samples) < MIN_SAMPLES:
            if final:
                self.phase = "failed"
                self.unsetCursor()
            return
        by_cam = {}
        for s in samples:
            by_cam.setdefault(s.get("cam"), []).append(s)
        self.models = {cam: m for cam, ss in by_cam.items() for m in [fit_modes(ss)] if m}
        if final:
            self.cam_err, self.cam_weight = {}, {}
            for cam, ss in by_cam.items():      # each camera's accuracy (places it did not learn from)
                both = [(sample_x(s, "both"), s) for s in ss]
                both = [(x, s) for x, s in both if x is not None]
                if len(both) < MIN_SAMPLES:
                    continue
                errs = place_errors([x for x, _ in both], [s["target"] for _, s in both],
                                    [(tuple(s["target"]), s["expr"]) for _, s in both], GazeModel().ridge,
                                    key_place=lambda k: k[0])
                if cam is None:
                    self.errors = errs
                if errs:
                    e = float(np.median(list(errs.values())))
                    self.cam_err[cam] = e
                    self.cam_weight[cam] = 1.0 / max(e, 0.01) ** 2   # (a camera twice as good counts 4x)
            self.phase = "live" if self.models else "failed"
            self.unsetCursor()
            if self.models:                     # kept for next time (and for the overlay without the test)
                from ..eyegaze import ClickLearner, save_models, save_path
                self.clicks = ClickLearner()    # (points from clicks belonged to the old calibration)
                try:
                    save_models(save_path(self.method, self.main_cam), self.models, self.cam_weight,
                                [v.label for v in self._views()], self.main_cam, self.correction)
                    self.saved_info = None
                except OSError as e:
                    print("unhindered: the eye calibration could not be saved: %s" % e, flush=True)

    def estimate(self, raw=False, clicks=True):
        """Where the eyes look now (0-1 of the screen): every camera's model on its newest eyes, weighted by how
        accurate each camera was, then the quick correction (not with raw) and what clicks taught (not with raw or
        clicks False); None when no camera sees the eyes. Also sets mode (the main camera's eyes)."""
        from ..eyegaze import predict_modes
        with self.lock:
            latest = [(None, self.latest)] + list(self.latest_extra.items())
        points, weights, self.mode = [], [], None
        for cam, s in latest:
            if s is None or cam not in self.models:
                continue
            p, mode = predict_modes(self.models[cam], s)
            if p is None:
                continue
            if cam is None:
                self.mode = mode
            points.append(p)
            weights.append(self.cam_weight.get(cam, 1.0) * (0.5 if mode in ("right", "left") else 1.0))
        if not points:
            return None
        p = np.average(np.array(points), axis=0, weights=np.array(weights))
        if self.correction is not None and not raw:
            A, b = self.correction
            p = np.asarray(A) @ p + np.asarray(b)
        if clicks and not raw and self.learning():
            p = self.clicks(p)
        return p

    def learning(self):
        """Whether clicks in use improve the calibration (the setting; on unless switched off)."""
        return self.store is None or self.store.get("eye_learn_clicks") is not False

    def _click(self, now):
        """While the eyes are followed (the overlay): a left click = the eyes were on the pointer -> a calibration
        point (eyegaze.ClickLearner), saved with the calibration. Not where the eyes themselves put the pointer (the
        loupe's pointer mode: that would teach the estimate itself)."""
        down = self.left_down()
        was, self.left_was = self.left_was, down
        if not down or was is not False:        # (only a press seen going down; None = not known here)
            return
        from .pointer import pos
        at = pos()
        eyes_put = getattr(self.lens, "eyes_put", None)
        if eyes_put is not None and abs(at.x() - eyes_put[0]) <= 3 and abs(at.y() - eyes_put[1]) <= 3:
            return
        geo = self.screen().geometry()
        target = ((at.x() - geo.x()) / max(geo.width(), 1), (at.y() - geo.y()) / max(geo.height(), 1))
        if not self.clicks.click(now, target):
            return
        from ..eyegaze import save_models, save_path
        try:
            save_models(save_path(self.method, self.main_cam), self.models, self.cam_weight, [v.label for v in self._views()],
                        self.main_cam, self.correction, self.clicks.pairs)
        except OSError as e:
            print("unhindered: the eye calibration could not be saved: %s" % e, flush=True)
        print("unhindered: eye calibration: a point from a click (%d kept)" % len(self.clicks.pairs), flush=True)

    def quick(self, dots=1):
        """A quick correction after a camera was moved: look at one dot (the middle: a shift) or nine (shift, stretch
        and tilt); the models stay, a correction goes on top (saved with them)."""
        if not self.models:
            return
        places = [CENTRE] if dots == 1 else [(x, y) for y in (0.15, 0.5, 0.85) for x in (0.12, 0.5, 0.88)]
        with self.lock:
            self.plan = [("pause", None, EXTRA_PAUSE_S, "quick")] + [("quick", p, QUICK_S, "normal") for p in places]
            self.i, self.t0, self.phase = 0, time.monotonic(), "quick"
        self._auto_started = True
        self.quick_pairs = []
        self.setCursor(Qt.BlankCursor)

    def _fit_correction(self):
        """The correction from the quick dots: (estimate, dot) pairs -> a shift (one dot) or a 2-d affine map."""
        pairs = getattr(self, "quick_pairs", [])
        self.phase = "live"
        self.unsetCursor()
        if len(pairs) < 5:
            self.note = tr("The eyes were not seen enough for the correction: try again (C or 9).")
            return
        P = np.array([p for p, _ in pairs])
        T = np.array([t for _, t in pairs])
        if len({tuple(t) for t in T}) < 3:              # one place: only a shift
            A, b = np.eye(2), np.mean(T - P, 0)
        else:
            X = np.c_[P, np.ones(len(P))]
            coef, *_ = np.linalg.lstsq(X, T, rcond=None)
            A, b = coef[:2].T, coef[2]
        if self.correction is not None:                 # (on top of the one there was: combined into one)
            A0, b0 = (np.asarray(v) for v in self.correction)
            A, b = A @ A0, A @ b0 + b
        self.correction = (A, b)
        from ..eyegaze import ClickLearner, save_models, save_path
        self.clicks = ClickLearner()            # (points from clicks were measured against the old correction)
        try:
            save_models(save_path(self.method, self.main_cam), self.models, self.cam_weight, [v.label for v in self._views()],
                        self.main_cam, self.correction)
        except OSError as e:
            print("unhindered: the eye correction could not be saved: %s" % e, flush=True)
        self.note = tr("Corrected with %d dots.") % len({tuple(t) for t in T})

    def _tick(self):
        now = time.monotonic()
        self.last_t = now
        if self.auto and self.phase == "intro" and now - self.opened >= self.AUTO_START_S:
            self.calibrate()
        if self.auto and self.result is None and self.phase in ("live", "failed") and self.models is not None \
                and getattr(self, "_auto_started", False):
            ok = self.phase == "live"
            self.result = (tr("Your eyes are calibrated.") if ok else
                           tr("The eye calibration did not work: too few frames with both eyes seen.")), ok
            QTimer.singleShot(1500 if ok else 6000, self.end)
        if self.phase == "quick" and 0 <= self.i < len(self.plan) and self.plan[self.i][0] == "quick" \
                and now - self.t0 >= 0.6 and not self.blinking:     # (the eyes on the dot: the uncorrected
                                                                    # estimate against it)
            p = self.estimate(raw=True)
            if p is not None:
                self.quick_pairs.append((p, self.plan[self.i][1]))
        if self.phase in ("calibrate", "extra", "quick") and now - self.t0 >= self.plan[self.i][2]:
            with self.lock:
                self.i, self.t0, self.head_seen = self.i + 1, now, []
            if self.i >= len(self.plan):
                if self.phase == "quick":
                    self._fit_correction()
                else:
                    self._fit(final=True)
        if self.models and self.phase in ("live", "overlay") and not self.blinking:   # (not while calibrating: a
            p = self.estimate(clicks=False)                                               # moving ring distracts)
            learn = self.phase == "overlay" and self.learning()
            if learn:
                self.clicks.see(now, p)
            if p is not None and self.learning():
                p = self.clicks(p)
            if p is not None:
                p = np.clip(p, -0.35, 1.35)
                self.gaze = self.steady(p, now, self.height() / max(self.width(), 1))
            if learn:
                self._click(now)
        elif self.phase == "overlay" and self.left_was is not None:
            self.left_was = self.left_down()    # (a click while blinking teaches nothing; its press is not new later)
        if self.runner.cal_confirms and self.phase != "overlay":
            self.runner.cal_confirms = 0
            self.calibrate()
        if not self.runner.isRunning() or (self.phase == "overlay" and self.runner.frame_hook != self._frame):
            self.end()                          # (the tracker stopped, or a recording took the frames over)
            return
        if self.overlay is not None:
            self.overlay.update()
            if self.lens is not None:
                self.lens.follow(time.monotonic())
                if getattr(self.lens, "on", True) is False:     # switched itself off (could not be steered)
                    why = getattr(getattr(self.lens, "desktop", None), "error", None) or tr("could not start")
                    self.lens = None
                    if self.overlay is not None:
                        self.overlay.setVisible(self.ring)
                    self.lens_failed.emit(tr("Zoom where you look: %s") % why)
        else:
            self.update()

    def to_overlay(self):
        """O: keep following the eyes, shown as a ring on the desktop; the test window goes, tracking output comes
        back (the Test page's "Stop the eye overlay" ends it)."""
        if not self.models:
            return
        self.phase = "overlay"
        self.ring = getattr(self, "ring", True)     # (False: following the eyes for the reading ruler only)
        self.runner.show_gestures = self.was_gestures
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.output_back = True
        self.overlay = GazeOverlay(self, self.screen())
        self.overlay.setVisible(self.ring)
        self._lens()
        self.hide()
        self.overlaid.emit()

    def _lens(self):
        """Zoom where you look (the desktop's magnifier steered by the eyes): on while the overlay runs and the
        setting eye_lens says a zoom. The ring is hidden meanwhile (the magnifier would enlarge it too)."""
        from ..gazezoom import GazeZoom
        from .loupeview import LoupeView
        kind = self.store.get("eye_lens") if self.store is not None else "off"
        if not getattr(self, "lens_wanted", True):
            kind = "off"                        # (eye tracking for the reading ruler only: no loupe until asked)
        zoom, loupe = LENSES.get(kind), str(kind).startswith("loupe")
        size = self.store.get("loupe_size") if self.store is not None else "medium"
        if self.lens is not None and (zoom is None or self.overlay is None or self.lens.zoom != zoom
                                      or isinstance(self.lens, LoupeView) != loupe
                                      or getattr(self.lens, "size_name", size) != size
                                      or getattr(self.lens, "settings", None) not in (None, self._loupe_settings())):
            self.lens.close()
            self.lens = None
        if zoom and self.overlay is not None and self.lens is None:
            g = self.screen().geometry()
            from .loupeview import SIZES
            px = SIZES.get(size, SIZES["medium"])
            follow = self.store.get("loupe_follow") if self.store is not None else "normal"
            pointer = bool(self.store.get("loupe_pointer")) if self.store is not None else False
            self.lens = LoupeView(self, self.screen(), zoom, px, follow, pointer) if loupe else \
                GazeZoom(self, (g.width(), g.height()), zoom)
            self.lens.size_name = size
            self.lens.settings = self._loupe_settings()
            if not self.lens.start():
                why = getattr(getattr(self.lens, "desktop", None), "error", None) or tr("could not start")
                self.lens = None
                print("unhindered: zoom where you look: %s" % why, flush=True)
                self.lens_failed.emit(tr("Zoom where you look: %s") % why)
        if self.overlay is not None:
            self.overlay.setVisible(self.lens is None and self.ring)

    def _loupe_settings(self):
        return None if self.store is None else (self.store.get("loupe_follow"), self.store.get("loupe_pointer"))

    def save(self):
        """S: this calibration's eye crops, head numbers, places and expressions into eye-tests/ (for checking)."""
        from ..system import data_dir
        with self.lock:
            samples = list(self.samples)
        if not samples:
            return None
        out = data_dir() / "eye-tests" / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        blank = np.zeros((40, 40), np.uint8)
        nan2 = (np.nan, np.nan)
        np.savez_compressed(
            out / "calibration.npz",
            crops=np.array([[c if c is not None else blank for c in s["crops"]] for s in samples], np.uint8),
            seen=np.array([[s["pr"] is not None, s["pl"] is not None] for s in samples]),
            head=np.array([[*(s["pr"] or nan2), *(s["pl"] or nan2), s["d"], s["angle"], *s["pose"]]
                           for s in samples], float),
            target=np.array([s["target"] for s in samples], float),
            expr=np.array([s["expr"] for s in samples]),
            cam=np.array(["main" if s.get("cam") is None else str(s["cam"]) for s in samples]))
        size = self.screen().size()
        (out / "meta.json").write_text(json.dumps({
            "protocol": "eyes_ir_live", "screen": [size.width(), size.height()], "samples": len(samples),
            "errors": {"%.3f,%.3f %s" % (k[0][0], k[0][1], k[1]): v for k, v in self.errors.items()},
            "head": "reflection right x, y, left x, y (nan: not seen), eyes' distance and angle (last known), "
                    "head yaw, pitch, roll (degrees)",
            "crops": "per sample [right eye, left eye] 40x40 grey centred on the reflection (black: not seen)",
            "target": "where to look, 0-1 of the screen (below 0 / above 1: past the edge)"}, indent=1))
        print("unhindered: live eye calibration saved: %d samples" % len(samples), flush=True)
        return out

    def save_recording(self):
        """The frames recorded while the window was open (the Test page's box) into eye-tests/<date>/live.npz;
        None when nothing was recorded."""
        from ..system import data_dir
        with self.lock:
            rec = list(self.recorded)
        if not rec:
            return None
        out = data_dir() / "eye-tests" / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        blank = np.zeros((40, 40), np.uint8)
        nan2 = (np.nan, np.nan)
        t0 = rec[0][0]

        def arrays(samples, suffix=""):
            """one camera's crops, seen and head numbers per frame (a frame without its eyes: blank / nan)"""
            return {"crops" + suffix: np.array([[c if c is not None else blank for c in s["crops"]] if s else
                                                [blank, blank] for s in samples], np.uint8),
                    "seen" + suffix: np.array([[s is not None and s["pr"] is not None,
                                                s is not None and s["pl"] is not None] for s in samples]),
                    "head" + suffix: np.array([[*(s["pr"] or nan2), *(s["pl"] or nan2), s["d"], s["angle"], *s["pose"]]
                                               if s else [np.nan] * 9 for s in samples], float)}
        cams = sorted({cam for r in rec for cam in r[7]}, key=str)
        data = arrays([r[4] for r in rec])
        for cam in cams:                        # every extra camera's eyes, per frame ("_cam<name>")
            data.update(arrays([r[7].get(cam) for r in rec], "_cam%s" % cam))
        np.savez_compressed(
            out / "live.npz", **data,
            t=np.array([r[0] - t0 for r in rec]), phase=np.array([r[1] for r in rec]),
            target=np.array([r[2] for r in rec], float), expr=np.array([r[3] for r in rec]),
            gaze=np.array([r[5] for r in rec], float), settled=np.array([r[6] for r in rec]))
        size = self.screen().size()
        (out / "meta.json").write_text(json.dumps({
            "protocol": "eyes_live_recording", "method": self.method, "screen": [size.width(), size.height()],
            "extra_cameras": cams, "camera_errors": {str(k): v for k, v in self.cam_err.items()},
            "frames": len(rec), "seconds": round(rec[-1][0] - t0, 1),
            "errors": {"%.3f,%.3f %s" % (k[0][0], k[0][1], k[1]): v for k, v in self.errors.items()},
            "head": "eye position right x, y, left x, y (nan: not seen), eyes' distance and angle (last known), "
                    "head yaw, pitch, roll (degrees)",
            "crops": "per frame [right eye, left eye] 40x40 grey (reflection method: centred on the reflection; "
                     "face points method: the eye between its corners, scaled to its width; black: not seen)",
            "phase": "intro / calibrate / extra (a clicked point) / live / failed",
            "target": "the dot while calibrating (0-1 of the screen; nan otherwise), expr its expression",
            "gaze": "the live estimate shown at that moment (smoothed; nan before the first model)",
            "settled": "a calibrating frame after the eyes had time to reach the dot (these are learned from)"},
            indent=1))
        from .eyerec import preview
        cal = [k for k, r in enumerate(rec) if r[1] in ("calibrate", "extra")]
        if cal:
            places = sorted({tuple(rec[k][2]) for k in cal})
            rows = np.array([[0, places.index(tuple(rec[k][2])), rec[k][2][0], rec[k][2][1], 2.0] for k in cal], float)
            preview(out / "eyes-preview.png",
                    [[c if c is not None else blank for c in rec[k][4]["crops"]] if rec[k][4] else [blank, blank]
                     for k in cal], rows)
        print("unhindered: live eye test recorded: %d frames" % len(rec), flush=True)
        return out

    def end(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        if self.store is not None:
            try:
                self.store.changed.disconnect(self._settings_changed)
            except (RuntimeError, TypeError):
                pass
        if self.runner.frame_hook == self._frame:
            self.runner.frame_hook = None
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None
        if self.lens is not None:
            self.lens.close()
            self.lens = None
        with self.lock:                         # (a frame being added right now)
            pass
        if self.record:
            self.saved_to = self.save_recording()
        if not self.output_back:
            self.runner.show_gestures = self.was_gestures
            if self.runner.engine:
                self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit()

    def keyPressEvent(self, e):
        keys = {Qt.Key_1: "normal", Qt.Key_2: "brows", Qt.Key_3: "frown", Qt.Key_4: "smile"}
        if e.key() == Qt.Key_Escape:
            self.end()
        elif e.key() in (Qt.Key_Space, Qt.Key_End):
            self.calibrate()
        elif e.key() in keys:
            self.expr = keys[e.key()]
        elif e.key() == Qt.Key_H:
            self.show_text = not self.show_text
        elif e.key() in (Qt.Key_F, Qt.Key_G):  # F: holding fixations off / light / steady; G: smoothing levels
            from ..eyegaze import HOLD, SMOOTH, Stabiliser
            hold, smooth = self.steady.level, self.steady.smooth
            if e.key() == Qt.Key_F:
                hold = list(HOLD)[(list(HOLD).index(hold) + 1) % len(HOLD)]
            else:
                smooth = list(SMOOTH)[(list(SMOOTH).index(smooth) + 1) % len(SMOOTH)]
            self.steady = Stabiliser(hold, smooth)
            if self.store is not None:
                self.store.set("eye_stabilise", hold)
                self.store.set("eye_smooth", smooth)
        elif e.key() == Qt.Key_C and self.phase == "live":
            self.quick(1)
        elif e.key() == Qt.Key_9 and self.phase == "live":
            self.quick(9)
        elif e.key() == Qt.Key_O and self.phase == "live":
            self.to_overlay()
        elif e.key() == Qt.Key_S and self.phase == "live":
            out = self.save()
            self.note = tr("Saved: %s") % out if out else ""

    def mousePressEvent(self, e):
        if self.phase == "live" and e.button() == Qt.LeftButton:
            pos = e.position()
            self.add_point(off_target(pos.x(), pos.y(), self.width(), self.height()))

    def closeEvent(self, e):
        if not self.closed:
            self.end()
        e.accept()

    # -- drawing -------------------------------------------------------------------------------------------------
    def _panel_text(self):
        """The head, the gestures on now and what the bindings would do (as on the Test page)."""
        snap, engine = self.runner.snapshot, self.runner.engine
        lines = []
        head = engine.raw_head if engine is not None else None
        if head is not None:
            lines.append(tr("Head: turn %+.1f°, up/down %+.1f°, tilt %+.1f°") % (head[0], head[1], head[3]))
        else:
            lines.append(tr("Head: no face"))
        if snap is not None:
            from .widgets import gesture_text
            lines.append(tr("On now: %s") % (gesture_text(set(snap.active) | set(snap.counts or ()), snap.counts, 8)
                                            or "–"))
            if self.store is not None:
                from ..bindings import KEY_ACTIONS, action_name, active, describe
                on = set(snap.live["triggers"]) if snap.live else set()
                acts = ["%s%s ← %s" % (action_name(b["action"]).split(" (")[0],
                                       " " + b["keys"] if b["action"] in KEY_ACTIONS else "",
                                       describe(b["trigger"]))
                        for b in active(self.store.get("bindings"), self.store.get("mode")) if b["trigger"] in on]
                lines.append(tr("Would do: %s") % ("; ".join(acts) or "–"))
        return lines

    def _eye_images(self, p, x, y, size):
        with self.lock:
            latest = self.latest
        crops = latest["crops"] if latest is not None else [None, None]
        for k in range(2):
            r = QRectF(x + k * (size + 10), y, size, size)
            if crops[k] is None:
                p.setPen(QPen(QColor(theme.NIGHT.BAD), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)
                p.drawText(r, Qt.AlignCenter, tr("eye not found"))
                continue
            img = np.ascontiguousarray(crops[k])
            p.drawImage(r, QImage(img.data, 40, 40, 40, QImage.Format_Grayscale8))
            if self.method != "face":
                p.setPen(QPen(QColor(theme.NIGHT.ACCENT), 1))     # the reflection: the crop's centre
                c = r.center()
                p.drawLine(QPointF(c.x() - 8, c.y()), QPointF(c.x() - 3, c.y()))
                p.drawLine(QPointF(c.x() + 3, c.y()), QPointF(c.x() + 8, c.y()))

    def _meter(self, p, x, y):
        """How much head movement was seen at this place (turn / up-down / tilt ranges)."""
        with self.lock:
            seen = np.array(self.head_seen) if self.head_seen else None
        rng = np.ptp(seen, 0) if seen is not None and len(seen) > 1 else np.zeros(3)
        f = p.font()
        f.setPointSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.DIM))
        p.drawText(QRectF(x - 200, y + 34, 400, 22), Qt.AlignCenter,
                   tr("head moved: turn %.0f°, up/down %.0f°, tilt %.0f°") % tuple(rng))

    @staticmethod
    def _arrow(p, x, y, dx, dy, colour):
        """An arrow at (x, y) pointing (dx, dy) (off the screen)."""
        n = max(np.hypot(dx, dy), 1e-6)
        ux, uy = dx / n, dy / n
        tip = QPointF(x + ux * 22, y + uy * 22)
        base = QPointF(x - ux * 10, y - uy * 10)
        p.setPen(QPen(QColor(colour), 4))
        p.drawLine(base, tip)
        p.setBrush(QColor(colour))
        p.drawPolygon(QPolygonF([tip, QPointF(tip.x() - ux * 14 - uy * 10, tip.y() - uy * 14 + ux * 10),
                                 QPointF(tip.x() - ux * 14 + uy * 10, tip.y() - uy * 14 - ux * 10)]))

    def _point(self, p, place, w, h, colour, big=False):
        """A calibration point: a dot on the screen, or an arrow at the edge for a point past it."""
        x, y = float(place[0]), float(place[1])
        cx, cy = min(max(x, 0.0), 1.0) * w, min(max(y, 0.0), 1.0) * h
        if 0 <= x <= 1 and 0 <= y <= 1:
            r = 14 if big else 7
            p.setPen(Qt.NoPen if big else QPen(QColor(colour), 2))
            p.setBrush(QColor(colour) if big else Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r, r)
            if big:
                p.setBrush(QColor(0, 0, 0))
                p.drawEllipse(QPointF(cx, cy), 3, 3)
        else:
            dx, dy = int(x > 1) - int(x < 0), int(y > 1) - int(y < 0)
            self._arrow(p, cx - dx * 30, cy - dy * 30, dx, dy, colour)
        return cx, cy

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
        if self.phase == "intro":
            text(h / 2 - 90, tr("Live eye tracking with the infrared camera") if self.method != "face" else
                 tr("Live eye tracking with the camera (no infrared)"), 24, theme.NIGHT.TEXT, True)
            text(h / 2 - 40, tr("Calibration in 6 steps (about 3 minutes), each announced first: your head still; "
                                "eyes on the dot while you move your head, a little and then more; raising your "
                                "eyebrows; frowning; smiling."), 14, theme.NIGHT.DIM)
            if self.auto and self.AUTO_START_S < float("inf"):
                left = max(0.0, self.AUTO_START_S - (time.monotonic() - self.opened))
                text(h / 2, tr("It starts by itself in %d s and closes itself when done. Esc = close.")
                     % int(np.ceil(left)), 15, theme.NIGHT.DIM)
            else:
                text(h / 2, tr("Space or End = start, Esc = close."), 15, theme.NIGHT.DIM)
            if self.record:
                text(h / 2 + 40, tr("The eyes are recorded from the start on (the box on the Test page)."), 12,
                     theme.NIGHT.BAD)
        elif self.phase in ("calibrate", "extra", "quick") and 0 <= self.i < len(self.plan):
            stage, place, secs, expr = self.plan[self.i]
            if stage == "pause":                # what comes next, and a countdown: then start
                nxt = self.plan[self.i + 1] if self.i + 1 < len(self.plan) else None
                if expr in [x[0] for x in STAGES]:
                    text(h / 2 - 130, tr("Step %d of %d") % ([s[0] for s in STAGES].index(expr) + 1, len(STAGES)),
                         16, theme.NIGHT.DIM)
                text(h / 2 - 90, tr("Next:"), 14, theme.NIGHT.DIM)
                text(h / 2 - 55, tr(self._instruction(nxt)) if nxt else "", 18, theme.NIGHT.TEXT, True)
                left = max(0.0, secs - (time.monotonic() - self.t0))
                text(h / 2 + 10, str(int(np.ceil(left))), 44, theme.NIGHT.ACCENT, True)
            else:
                text(20, tr(self._instruction(self.plan[self.i])), 15, theme.NIGHT.TEXT, True)
                colour = EXPRESSIONS[expr][2] if stage in ("extra", "brows", "frown", "smile") else theme.NIGHT.ACCENT
                cx, cy = self._point(p, place, w, h, colour, big=True)
                if stage in ("small", "big", "extra"):     # (the head moves: how much it did at this place)
                    self._meter(p, min(max(cx, 220), w - 220), min(cy, h - 80))
        elif self.phase == "failed":
            text(h / 2 - 40, tr("Too few frames with both eyes: is the infrared camera chosen and your face in "
                                "view?") if self.method != "face" else
                 tr("Too few frames with both eyes: is your face in view and well lit?"), 18, theme.NIGHT.BAD, True)
            text(h / 2 + 10, tr("Space = calibrate again, Esc = close."), 15, theme.NIGHT.DIM)
        elif self.phase == "live":
            f.setPointSize(9)
            p.setFont(f)
            for (place, expr), err in self.errors.items():      # each point: how far off, in its expression colour
                colour = EXPRESSIONS[expr][2]
                cx, cy = self._point(p, place, w, h, colour)
                lx = min(max(cx, 45), w - 45)       # (labels of points at the edge stay on the screen)
                ly = cy + 9 if cy < h - 30 else cy - 26
                p.setPen(QColor(colour))
                p.drawText(QRectF(lx - 40, ly, 80, 16), Qt.AlignCenter, "%.0f px" % (err * min(w, h)))
            self._ring(p, w, h)
            # the instructions in the empty band between the top two rows of points (H hides them and the panel)
            legend = "   ".join("%s %s" % (k, tr(name)) for k, name, _ in EXPRESSIONS.values())
            lines = [(tr("Click where it does not work well to train there; at the screen's edge: looking past it."),
                      theme.NIGHT.DIM, 11, False),
                     (tr("Space = calibrate again, S = save, H = hide this text, Esc = close."), theme.NIGHT.DIM, 11, False),
                     (tr("F = holding still: %s · G = smoothing: %s") % (tr(self.steady.level), tr(self.steady.smooth)),
                      theme.NIGHT.DIM, 11, False),
                     (tr("O = show where you look on the desktop instead (a ring over your programs)"), theme.NIGHT.DIM, 11,
                      False),
                     (tr("Moved a camera? C = correct with the middle dot, 9 = with nine dots (quick)"), theme.NIGHT.DIM, 11,
                      False),
                     (tr("Expression for the next click: %s") % legend, theme.NIGHT.DIM, 11, False),
                     ("● " + tr(EXPRESSIONS[self.expr][1]), EXPRESSIONS[self.expr][2], 13, True)]
            if self.mode in ("right", "left"):
                lines.append((tr("one eye (%s)") % tr(self.mode), theme.NIGHT.WARN, 11, False))
            if len(self.cam_err) > 1:           # several cameras: each one's accuracy (its weight follows it)
                from ..system import camera_name
                lines.append((tr("Cameras: %s") % ", ".join(
                    "%s %.0f px" % (tr("main") if c is None else (camera_name(int(c)) if str(c).isdigit() else str(c)), e * min(w, h))
                    for c, e in sorted(self.cam_err.items(), key=lambda x: str(x[0]))), theme.NIGHT.DIM, 11, False))
            if self.note:
                lines.append((self.note, theme.NIGHT.DIM, 10, False))
            if self.saved_info:                 # (live straight away: the last calibration)
                lines.append((tr("Using the calibration of %s: Space calibrates again (after moving, or when it is "
                                 "off).") % self.saved_info.get("saved", "?"), theme.NIGHT.WARN, 11, False))
            top = 0.2 * h - 11 * len(lines)
            for k, (s, colour, size, bold) in enumerate(lines if self.show_text else []):
                f.setPointSize(size)
                f.setBold(bold)
                p.setFont(f)
                p.setPen(QColor(colour))
                p.drawText(QRectF(0, top + 22 * k, w, 22), Qt.AlignCenter, s)
        if self.phase in ("live", "failed", "intro") and self.show_text:
            size = 150
            self._eye_images(p, 30, h - size - 150, size)
            f.setPointSize(12)
            f.setBold(False)
            p.setFont(f)
            p.setPen(QColor(theme.NIGHT.TEXT))
            for k, line in enumerate(self._panel_text()):
                p.drawText(QRectF(30, h - 130 + k * 26, w - 60, 26), Qt.AlignLeft | Qt.AlignVCenter, line)
        if self.record and self.phase != "intro":       # (drawn last, on top of everything; from the start on)
            f.setPointSize(12)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.NIGHT.BAD))
            with self.lock:
                n = len(self.recorded)
            p.drawText(QRectF(w - 330, 12, 310, 24), Qt.AlignRight | Qt.AlignVCenter,
                       tr("● recording the eyes (%d frames)") % n)

    @staticmethod
    def _instruction(item):
        """What to do at a plan item (stage, place, seconds, expression)."""
        stage, place, _, expr = item
        if stage == "quick":
            return QUICK_DO
        if stage == "extra":
            return OFF_DO if not (0 <= place[0] <= 1 and 0 <= place[1] <= 1) else EXPR_DO[expr]
        return {s[0]: s[1] for s in STAGES}[stage]

    def _ring(self, p, w, h):
        if self.gaze is None:
            return
        x, y = float(self.gaze[0]), float(self.gaze[1])         # (plain floats: numpy booleans do not subtract)
        if 0 <= x <= 1 and 0 <= y <= 1:
            gx, gy = x * w, y * h
            p.setPen(QPen(QColor(theme.NIGHT.OK), 3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(gx, gy), 22, 22)
            p.drawEllipse(QPointF(gx, gy), 3, 3)
        else:                                   # off the screen: an arrow at the edge, pointing where
            cx, cy = min(max(x, 0.0), 1.0) * w, min(max(y, 0.0), 1.0) * h
            dx, dy = int(x > 1) - int(x < 0), int(y > 1) - int(y < 0)
            self._arrow(p, cx - dx * 40, cy - dy * 40, dx, dy, theme.NIGHT.OK)
