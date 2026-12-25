"""The face gesture recording in the app (was only `--collect face`, a separate Tk program): the same
plan and recording format (collect_face.FACES, protocol "face"), recorded from the running tracker,
so the camera is not restarted. Space starts, Esc stops (what was recorded is kept). Tracking output
is off meanwhile, so making faces clicks nothing. The posture is asked before (sessions.py)."""
import math
import random
import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QWidget

from .. import collect
from ..collect_face import FACES, HOLD_S, RELAX_S, ROUNDS

# the expressions with the head turned (looking down can read as a frown; turned right a kiss can read as mouth
# right): each of these once per edge; with the face recording (looking ahead) the
# face model learns how each one looks per head direction (facemodel.fit)
DIRECTIONS = ("left", "right", "up", "down")
ANGLE_FACES = ("Brows_Up", "Frown", "Kiss", "Smile", "Wink_Left", "Wink_Right", "Mouth_Left", "Mouth_Right")
ANGLE_FIRST_S, ANGLE_HOLD_S, ANGLE_RELAX_S = 3.0, 3.0, 2.0
# neutral face, head moving freely in all directions, slow and fast (head movement alone can trigger expressions);
# the face model learns these as relaxed (facemodel.fit). Tested first on old recordings with a moving head (follow,
# pong): false triggers on 7 other recordings 1.65 -> 0.48 per minute, expressions still recognised.
PACE_WORDS = {"slow": "follow the dot with your head, slowly", "fast": "follow the dot with your head, fast",
              "free": "move your head freely: nod, shake, circles, slow and fast, also past the screen edges",
              "centre": "point your head at the mark in the middle", "left": "head at the mark", "right": "head at the mark",
              "up": "head at the mark", "down": "head at the mark"}


def beep(freq, secs=0.15):
    """A short tone (training with the eyes closed): played from memory, nothing recorded."""
    import threading

    def play():
        try:
            import numpy as np
            import sounddevice as sd
            t = np.arange(int(44100 * secs)) / 44100
            sd.play((0.25 * np.sin(2 * np.pi * freq * t) * np.hanning(len(t))).astype(np.float32), 44100)
        except Exception:                       # no sound device: the screen still shows the step
            pass
    threading.Thread(target=play, daemon=True).start()
READY_S = 6.0           # before each part: what comes next is explained, nothing has to be done yet
NEUTRAL_PLAN = [("ready", READY_S), ("slow", 30.0), ("ready", READY_S), ("fast", 20.0), ("ready", READY_S),
                ("free", 30.0)]                 # free: also past the screen edges
# one expression held while the head moves, one expression per recording:
# holds split up (a wink held 40 s is too much); the model learns how it looks at every head direction
MOVING_PLAN = [("relax", READY_S, "ready"), (None, 10.0, "slow"), ("relax", READY_S, "ready"), (None, 8.0, "fast"),
               ("relax", READY_S, "ready"), (None, 10.0, "free")]
from . import theme
from .widgets import auto_start
from ..i18n import tr

BAR = "#ffb000"
# every candidate expression, to try out (also those not built yet, so they can be recorded): which ones MediaPipe sees
# on this person's face and how often each happens by itself is measured from this recording against the everyday ones.
# Some never moved in earlier recordings (cheek puff, nose, jaw forward): included to check that on this face too.
TRY = {"Brow_Left_Up": "Raise only your LEFT eyebrow", "Brow_Right_Up": "Raise only your RIGHT eyebrow",
       "Mouth_O": "Make an O with your mouth (round and open, like 'oo')", "Lip_Up": "Push your lower lip up (a pout)",
       "Jaw_Left": "Move your JAW to YOUR LEFT (the jaw, not the lips)", "Jaw_Right": "Move your JAW to YOUR RIGHT",
       "Eyes_Wide": "Open your eyes WIDE", "Smile_Left": "Smile with only the LEFT corner of your mouth",
       "Smile_Right": "Smile with only the RIGHT corner of your mouth", "Squint": "Squint both eyes (narrow, not closed)",
       "Lips_Pressed": "Press your lips together firmly (they stay visible, pressed flat)",
       "Lips_In": "Suck your lips in, so they disappear into your mouth",
       "Nose_Wrinkle": "Wrinkle your nose", "Cheek_Puff": "Puff your cheeks", "Jaw_Forward": "Push your jaw forward",
       "Eyes_Closed": "Close both eyes (keep them closed)", "Nod": "Nod 'yes' a few times", "Shake": "Shake 'no' a few times",
       "Flick_Left": "Flick your head quickly to YOUR LEFT and back, a few times",
       "Flick_Right": "Flick your head quickly to YOUR RIGHT and back, a few times",
       "Flick_Up": "Flick your head quickly UP and back, a few times",
       "Flick_Down": "Flick your head quickly DOWN and back, a few times",
       "Look_Left": "Look far to YOUR LEFT with your eyes only (head still)",
       "Look_Right": "Look far to YOUR RIGHT with your eyes only (head still)",
       "Look_Up": "Look far UP with your eyes only (head still)", "Look_Down": "Look far DOWN with your eyes only (head still)",
       "Teeth": "Show your upper teeth (lift your upper lip)", "Sad_Mouth": "Pull your mouth corners down (a sad mouth)",
       "Grimace": "Grimace: stretch your mouth wide, teeth together"}
TRY_HOLD_S, TRY_RELAX_S, TRY_ROUNDS = 3.0, 3.0, 2
TRY_ROUNDS_ONE = 6          # training one head movement (nod, shake, flick) from the Test & train page: 6 times


def cue(step):
    """What to do for a step: an expression, or one done twice (the double trainer)."""
    if step in FACES:
        return tr(FACES[step])
    if step in TRY:
        return tr(TRY[step])
    if step.endswith("_x2") and step[:-3] in FACES:
        return tr("%s: TWICE, quickly, then relax") % tr(FACES[step[:-3]])
    return step


class FaceRecording(QWidget):
    finished = Signal(object)                   # the session folder, or None if nothing was saved

    def __init__(self, runner, here, posture, angles=False, neutral=False, expression=None, doubles=None,
                 try_out=False, train=None):
        """angles: the expressions with the head turned instead of looking ahead. neutral: no expressions, a relaxed
        face while the head follows a moving dot (slow, fast) and then moves freely."""
        super().__init__()
        self.setWindowTitle(tr("unhindered face recording"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setCursor(Qt.BlankCursor)
        self.runner, self.here = runner, here
        self.angles, self.neutral, self.expression = angles, neutral or bool(expression), expression
        self.dot = None                         # neutral: where the dot is (0..1 of the screen)
        self.plan = []                          # (step, seconds, where the head points / how fast it moves)
        self.doubles = doubles
        self.train, self.sound, self.last_i = train, False, -1
        protocol = None
        if train:                               # one gesture's training (gesturetrain.py): centre, dot, free ...
            from ..gesturetrain import plan as train_plan
            self.plan, protocol, self.sound = train_plan(train)
            self.neutral, self.expression = True, train
            if protocol == "doubles":
                doubles = self.doubles = [train[:-3]]
        elif try_out:                             # every candidate expression (or the listed ones), shuffled
            listed = list(try_out) if isinstance(try_out, (list, tuple)) else None
            for _ in range(TRY_ROUNDS if listed is None else TRY_ROUNDS_ONE):
                names = listed or list(TRY)
                random.shuffle(names)
                for n in names:
                    self.plan += [("relax", TRY_RELAX_S, "centre"), (n, TRY_HOLD_S, "centre")]
            self.plan.append(("relax", TRY_RELAX_S, "centre"))
        elif doubles:                             # the double trainer (doubles.py): each one twice, quickly, 6 times
            from ..doubles import plan
            self.plan = plan(doubles)
        elif expression:
            self.plan = [(step or expression, s_, pace) for step, s_, pace in MOVING_PLAN]
        elif neutral:
            self.plan = [("relax", s_, pace) for pace, s_ in NEUTRAL_PLAN]
        elif angles:
            dirs = list(DIRECTIONS)
            random.shuffle(dirs)
            for d in dirs:
                names = list(ANGLE_FACES)
                random.shuffle(names)
                self.plan.append(("relax", ANGLE_FIRST_S, d))     # time to turn there
                for n in names:
                    self.plan += [(n, ANGLE_HOLD_S, d), ("relax", ANGLE_RELAX_S, d)]
        else:
            for _ in range(ROUNDS):
                names = list(FACES)
                random.shuffle(names)
                for n in names:
                    self.plan += [("relax", RELAX_S, "centre"), (n, HOLD_S, "centre")]
        collect.POSTURE = posture
        size = self.screen().size()
        engine = runner.engine
        cal = engine.cal if engine else {}
        self.rec = collect.Recording(here, "", (size.width(), size.height()),
                                     doubles=doubles, train=train,
                                     protocol=protocol or ("face_try" if try_out else "doubles" if doubles else "face_moving" if expression else "face_neutral" if neutral
                                               else "face_angles" if angles else "face"),
                                     expression=train[:-3] if train and train.endswith("_x2") else (train or expression),
                                     relax_s=ANGLE_RELAX_S if angles else TRY_RELAX_S if try_out else RELAX_S,
                                     hold_s=ANGLE_HOLD_S if angles else TRY_HOLD_S if try_out else HOLD_S,
                                     plan=[list(x) for x in self.plan], app=True,
                                     centre=[cal.get("centre_yaw"), cal.get("centre_pitch")])
        views = getattr(getattr(runner, "multi", None), "views", [])
        if views:                               # (which extra cameras are in this recording: cam<label>_* columns)
            self.rec.meta["extra_cameras"] = [v.label for v in views]
        self.i, self.t0 = -1, None              # -1: waiting for Space
        self.face = True
        self.was_on = runner.on_target()
        if engine:
            runner.set_on(False)
        import threading
        self.lock = threading.Lock()            # rows are added in the tracker thread, saved here
        runner.frame_hook = self._frame         # called in the tracker thread, every frame
        # 60 Hz, precise: the fast dot crosses ~1500 px/s; at ~33 uneven redraws a second it jumps ~45 px at a time
        # and seems to flicker
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.closed = False

    def _frame(self, engine, tracker):
        """Tracker thread: one recorded row per camera frame (like collect.py)."""
        now = time.monotonic()
        i, t0 = self.i, self.t0
        step, _, where = self.plan[i] if 0 <= i < len(self.plan) else ("wait", 0, "")
        with self.lock:
            if not self.closed:
                extra = dict(where=where) if self.angles or self.neutral else {}
                if self.neutral:
                    extra["dot"] = list(self.dot) if self.dot else [math.nan, math.nan]
                    # how bright and detailed each face region is (numbers only; the picture is not kept)
                    from ..facequality import region_light
                    extra["light"] = region_light(tracker.frame, tracker.landmarks)
                # every extra face camera too (another angle on the same moment; its own face tracker)
                for v in getattr(getattr(self.runner, "multi", None), "views", []):
                    lm, bs, pose = v.sample()
                    extra["cam%s_landmarks" % v.label], extra["cam%s_blendshapes" % v.label] = lm, bs
                    extra["cam%s_pose" % v.label] = pose
                self.face = self.rec.add(tracker, engine.pose_raw, now, step, since=now - t0 if i >= 0 and t0 else -1.0,
                                         **extra)

    def _dot_at(self, now):
        """Where the dot is at this moment (0..1 of the screen; None when there is none): a figure over the whole
        screen, slow or fast."""
        pace = self.plan[self.i][2] if 0 <= self.i < len(self.plan) else None
        return self._dot_place(pace, now - (self.t0 or now))

    @staticmethod
    def _dot_place(pace, t):
        """Where the dot of a slow or fast part is t seconds after that part began."""
        hz = {"slow": 0.08, "fast": 0.3}.get(pace)
        return ((0.5 + 0.42 * math.sin(2 * math.pi * hz * t), 0.5 + 0.38 * math.sin(2 * math.pi * hz * 1.37 * t + 1.0))
                if hz else None)

    def _tick(self):
        auto_start(self, self.i < 0, self.start)       # (hands-free: starts by itself)
        now = time.monotonic()
        if self.neutral:
            self.dot = self._dot_at(now)
        if self.i >= 0 and now - self.t0 >= self.plan[self.i][1]:
            self.i, self.t0 = self.i + 1, now
            if self.i >= len(self.plan):
                self.end(True)
                return
        if self.sound and self.i >= 0 and self.i != self.last_i:     # eyes closed: a high beep = do it, low = relax
            self.last_i = self.i
            beep(880 if self.plan[self.i][0] != "relax" else 440)
        if self.runner.cal_confirms:            # End also starts it
            self.runner.cal_confirms = 0
            self.start()
        if not self.runner.isRunning():
            self.end(False)
        self.update()

    def start(self):
        if self.i < 0:
            self.i, self.t0 = 0, time.monotonic()
        elif self.neutral and self.plan[self.i][2] == "ready" and self.i + 1 < len(self.plan):
            self.i, self.t0 = self.i + 1, time.monotonic()      # (the explanation is read: begin now)

    def end(self, complete):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.runner.frame_hook = None
        with self.lock:                         # wait for a row being added right now
            pass
        out = None
        if self.i >= 0:
            self.rec.meta["completed_steps"] = max(self.i, 0) if not complete else len(self.plan)
            self.rec.save()
            out = self.rec.out if collect.RECORD else None
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit(out)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.end(False)
        elif e.key() in (Qt.Key_Space, Qt.Key_End):
            self.start()

    def closeEvent(self, e):
        if not self.closed:
            self.end(False)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.NIGHT.BG))
        f = QFont()

        def text(y, s, size, colour, bold=False, height=60):
            f.setPointSize(size)
            f.setBold(bold)
            wide = QFontMetricsF(f).horizontalAdvance(s)
            if wide > w * 0.96:                 # (a small screen: the whole line smaller, never cut off)
                f.setPointSizeF(size * w * 0.96 / wide)
            p.setFont(f)
            p.setPen(QColor(colour))
            p.drawText(QRectF(0, y, w, height), Qt.AlignCenter, s)
        if self.neutral:
            self._paint_neutral(p, w, h, text)
        elif self.i < 0:
            if self.angles:
                text(h / 2 - 50, tr("Point your HEAD at the orange mark, then make each face gesture when it is shown."),
                     20, theme.NIGHT.TEXT, True)
                text(h / 2 + 10, tr("The mark moves to each edge. About %d minutes. Space or End = start, Esc = stop.")
                     % round(sum(x[1] for x in self.plan) / 60), 15, theme.NIGHT.DIM)
            else:
                text(h / 2 - 50, tr("Make each face gesture when it is shown, relax in between."), 22, theme.NIGHT.TEXT, True)
                text(h / 2 + 10, tr("About 2.5 minutes. Look at the screen. Space or End = start, Esc = stop."), 15, theme.NIGHT.DIM)
        else:
            step, dur, where = self.plan[min(self.i, len(self.plan) - 1)]
            if self.angles:
                self._mark(p, where, w, h)
            frac = min((time.monotonic() - self.t0) / dur, 1.0)
            if step == "relax":
                text(h / 2 - 60, tr("Relax your face"), 34, theme.NIGHT.TEXT, True)
                text(h / 2 - 15, tr("let go of the expression completely"), 16, theme.NIGHT.DIM)
                nxt = self.plan[self.i + 1][0] if self.i + 1 < len(self.plan) else None
                if nxt == "relax":
                    nxt = None
                if nxt:
                    text(h / 2 + 10, tr("next: ") + cue(nxt), 16, theme.NIGHT.FAINT)
            else:
                text(h / 2 - 60, cue(step), 30, theme.NIGHT.TEXT, True)
                if self.angles:
                    text(h / 2 - 110, tr("head at the mark"), 14, BAR)
                text(h / 2 + 10, tr("hold it"), 16, theme.NIGHT.TEXT)
            p.fillRect(QRectF(w / 2 - 200, h / 2 + 80, 400, 10), QColor(theme.NIGHT.PANEL))
            p.fillRect(QRectF(w / 2 - 200, h / 2 + 80, 400 * frac, 10), QColor(BAR if step != "relax" else theme.NIGHT.FAINT))
            text(h - 50, tr("%d/%d") % (self.i // 2 + 1, len(self.plan) // 2), 10, theme.NIGHT.FAINT, height=30)
        if not self.face:
            text(h - 100, tr("no face: is the camera uncovered?"), 15, theme.NIGHT.BAD, True, 40)

    def _paint_neutral(self, p, w, h, text):
        """The dot the head follows (slow, then fast), then free movement; the face stays relaxed throughout."""
        what = cue(self.expression) if self.expression else None
        if self.i < 0:
            if what:                            # it starts relaxed: say when to begin, so nobody starts at once
                text(h / 2 - 90, tr("It starts with your face relaxed. Do the gesture only when it says so:"), 20,
                     theme.NIGHT.TEXT, True)
                text(h / 2 - 50, tr("\"%s\": do it and HOLD it.   \"Relax your face\": let go completely.") % what,
                     18, BAR)
            else:
                text(h / 2 - 50, tr("Keep your face RELAXED (no expression) and follow the dot with your HEAD."), 20,
                     theme.NIGHT.TEXT, True)
            text(h / 2 + 10, tr("Slowly, then fast, then move freely - also past the screen edges. About %d seconds. "
                 "Space or End = start, Esc = stop.") % round(sum(x[1] for x in self.plan)), 15, theme.NIGHT.DIM)
            return
        # what to do is explained before a part ("ready", nothing is asked meanwhile); while it runs only the dot or
        # the mark and the gesture's name are shown, so there is nothing to read while doing it
        step, dur, pace = self.plan[min(self.i, len(self.plan) - 1)]
        left = dur - (time.monotonic() - self.t0)
        nxt = next((x for x in self.plan[self.i + 1:] if x[0] != "relax" or not what and x[2] != "ready"), None)
        if pace == "ready" and nxt is not None:
            self._dot(p, w, h, self._dot_place(nxt[2], 0.0))        # (the dot waits where it will start)
            text(h / 2 - 150, tr("Next"), 18, theme.NIGHT.DIM)
            text(h / 2 - 105, tr(PACE_WORDS[nxt[2]]), 26, theme.NIGHT.TEXT, True)
            text(h / 2 - 50, tr("and meanwhile, all the time: %s") % cue(nxt[0]) if what and nxt[2] in (
                "slow", "fast", "free") else tr("when it says so: %s") % cue(nxt[0]) if what else
                tr("with your face relaxed, no expression"), 20, BAR)
            text(h / 2 + 5, tr("For now: relax, just read this"), 16, theme.NIGHT.DIM)
            text(h / 2 + 50, tr("starts in %d   (Space = now)") % max(math.ceil(left), 0), 18, theme.NIGHT.TEXT)
            return
        if step == "relax" and pace in ("left", "right", "up", "down"):   # turn to the next mark, face relaxed
            self._mark(p, pace, w, h)
            text(h / 2 - 60, tr("Relax and point your head at the mark"), 26, theme.NIGHT.FAINT, True)
            return
        if step == "relax" and what:            # (a rest between two times)
            text(h / 2 - 60, tr("Relax your face"), 34, theme.NIGHT.TEXT, True)
            text(h / 2 - 15, tr("let go of the expression completely"), 16, theme.NIGHT.DIM)
            if left > 0 and nxt is not None:
                text(h / 2 + 30, tr("again in %d") % math.ceil(left), 18, theme.NIGHT.DIM)
            return
        frac = min((time.monotonic() - self.t0) / dur, 1.0)
        if pace in ("centre", "left", "right", "up", "down"):          # gesture training: head at a mark
            self._mark(p, pace, w, h)
            text(h / 2 + 70 if pace != "down" else h / 2 - 160, cue(step), 26, BAR, True)
        else:
            self._dot(p, w, h, self._dot_at(time.monotonic()))         # (where it is now, not at the last tick)
            if what:
                text(60, what, 24, BAR, True)
        p.fillRect(QRectF(w / 2 - 200, h - 80, 400, 8), QColor(theme.NIGHT.PANEL))
        p.fillRect(QRectF(w / 2 - 200, h - 80, 400 * frac, 8), QColor(BAR if what else theme.NIGHT.FAINT))

    def _dot(self, p, w, h, at):
        """The dot the head follows, at a place 0..1 of the screen (None: no dot in this part)."""
        if at is None:
            return
        from PySide6.QtCore import QPointF
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BAR))
        p.drawEllipse(QPointF(at[0] * w, at[1] * h), 16, 16)

    def _mark(self, p, where, w, h):
        """The orange mark the head points at (like the calibration's), at an edge of the screen."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPen
        m = 60
        x, y = {"centre": (w / 2, h / 2), "left": (m, h / 2), "right": (w - m, h / 2),
                "up": (w / 2, m), "down": (w / 2, h - m)}[where]
        p.setPen(QPen(QColor(BAR), 3))
        p.setBrush(Qt.NoBrush)
        for r in (40, 22):
            p.drawEllipse(QPointF(x, y), r, r)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BAR))
        p.drawEllipse(QPointF(x, y), 6, 6)
