"""Hand and face gestures.

Hands: MediaPipe Gesture Recognizer (models/gesture_recognizer.task, ~9 ms per frame), up to 2 hands.
Per hand, from its 7 built-in gestures (Open_Palm, Closed_Fist, Pointing_Up, Thumb_Up, Thumb_Down,
Victory, ILoveYou) and from the 21 hand points: finger count (Fingers_0..5), pointing
(Point_Left/Right/Down: only the index finger out, in that direction), OK (thumb and index tips
touch, other three out), Pinch (thumb and index tips touch, others not all out), Rock (index and
little finger out), Call_Me (thumb and little finger out), Gun (thumb and index out). Each hand
gesture is reported plain ("Open_Palm") and with the hand ("Right_Open_Palm"), so a key can go on
either. MediaPipe's handedness label is used as is: in a live test the right hand showed as
"Left" when it was swapped (the docs say it assumes a mirrored image; on this camera it does not
need swapping).

Face: from MediaPipe's face blendshapes (no extra cost): Brows_Up, Frown, Kiss, Smile, Wink_Left,
Wink_Right, Mouth_Left, Mouth_Right: a strength per expression (face model fitted to you, else FACE's
blendshape score) against a threshold set per expression, then rules for look-alikes (a wink
squeezes the brow down and read as Frown first: by default a wink wins over Frown). gesturenames.py.
jawOpen is not here: the mouth already clicks.

A gesture counts as ON once seen for CONFIRM_S and OFF after it has been gone for RELEASE_S, so a
single misread frame neither starts nor ends it. Several can be on at once.
Doubles ("Brows_Up_x2", any gesture + "_x2", e.g. raise the eyebrows twice for the magnifier):
an event (one frame, in .events), when a gesture is seen in 2 frames (SECOND_S), after an earlier run of it
(PULSE_S..PULSE_MAX long) that ended at most DOUBLE_GAP before. Meant for one-shot actions
(double click, magnifier); the single gesture is also seen on the way, so do not use both for actions.
--gesture-test: a window that shows all of it live (no keys sent).
"""
import base64
import math
import time
import types

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

from .gesturenames import (AFTER_WIN_S, ALL, DEFAULT_RULES, DOUBLE_GAP, DOUBLES, FACE, FACE_THR, FORMING, GESTURES, HAND,  # noqa: F401
                           HAND_EXTRA, LET_GO, apply_rules, needs_hands, parse_rule, repeat_of)

WIN_MIN_S, WIN_LEAD_S = 0.1, 0.2    # _after_win: the winner was on at least this long; the other may start this much earlier
CONFIRM_S = 0.25
# phases of a face expression (_phases): hold = steady for SETTLE_S (strength within STEADY x its threshold) or
# MAX_START_S after it started; release = below RELEASE of its peak while held
SETTLE_S, STEADY, MAX_START_S, RELEASE = 0.15, 0.1, 0.4, 0.0
RESUME_S = 0.3      # gone (under FORMING) at most this long after a hold: coming back continues the hold
PAUSE_MAX_S = 0.6   # a hold that dipped (release) keeps what it holds paused this long, then lets go
# profile grab_pace -> (SETTLE_S, MAX_START_S), a trade-off between responsiveness and false grabs: quick grabs
# ~0.05 s sooner but the quick raises of a double grab the pointer more often (replay)
GRAB_PACES = {"steady": (SETTLE_S, MAX_START_S), "quick": (0.1, 0.3)}
PLAIN_SHARE = 0.5   # side correction only for an expression that reaches this share of its threshold without it
ZONE_OK = 0.4       # safe zones: below this reliability (orange to red) an expression marked "only in its zone" cannot start
RELEASE_S = 0.3
PULSE_S, PULSE_MAX = 0.1, 1.5   # doubles: each run this long (at most DOUBLE_GAP apart: gesturenames). PULSE_MAX
#   was 1.0: a deliberate ~0.8 s kiss plus the lips relaxing (strength stays over the let-go line ~0.27 s in the
#   recording) ran 1.04 s in an engine replay and the pair was no double (double kisses felt slow)
DOUBLE_MIN_FRAMES = 2  # doubles: the gesture must have been gone this many camera frames (one misread frame is no
#                        double). Was 0.08 s = 3 frames at 30 fps: a quick double kiss whose lips relax for only 2
#                        frames merged into one long kiss (the double came late or not at all)
REPEAT_GAP = 0.12   # counting in a row: a gesture back within this many seconds is the same one (a smile read as gone
#                    for a few frames stays "Smile", not "Smile x2") unless it really relaxed; profile repeat_gap
RELAXED_SHARE = 0.35    # a gap counts as really relaxed under this share of the run's peak (or half its line). In
#                        the recordings: lips between two quick kisses fell to 21% of the kiss, a smile flickering at
#                        its line stayed at 48% (2 cases only)
SECOND_S = 0.03     # doubles: the second run fires after this (= its 2nd frame; was PULSE_S: felt slow)
MIN_SCORE = 0.5
TIPS, PIPS = (8, 12, 16, 20), (6, 10, 14, 18)


def _hand_shape(pts, w, h):
    """21 hand points -> (fingers out 0..5, list of shape names). Directions are the person's: the
    camera faces you, so your left is the image's right (not checked live yet)."""
    p = [(q.x * w, q.y * h) for q in pts]
    d = lambda a, b: math.dist(p[a], p[b])
    index, middle, ring, little = (d(0, tip) > 1.15 * d(0, pip) for tip, pip in zip(TIPS, PIPS))
    thumb = d(4, 5) > 1.2 * d(3, 5) and d(4, 17) > d(2, 17)       # tip away from the index base
    count = index + middle + ring + little + thumb
    palm = max(d(0, 9), 1.0)
    touch = d(4, 8) < 0.3 * palm                                  # thumb and index tips together
    shapes = []
    if index and not (middle or ring or little):
        dx, dy = p[8][0] - p[5][0], p[8][1] - p[5][1]
        if abs(dx) > 1.2 * abs(dy):
            shapes.append("Point_Left" if dx > 0 else "Point_Right")
        elif dy > 1.2 * abs(dx):
            shapes.append("Point_Down")
        if thumb and not touch:
            shapes.append("Gun")
    if touch:
        shapes.append("OK" if middle and ring and little else "Pinch")
    if index and little and not (middle or ring or thumb):
        shapes.append("Rock")
    if thumb and little and not (index or middle or ring):
        shapes.append("Call_Me")
    return count, shapes


GHOST_SIZE = 0.8        # a "hand" inside the face outline and smaller than this share of the face: seen in the face
SAME_HAND = 0.5         # two hands whose middles are closer than this share of the hand's size: the same hand


def _xy(p):
    return (p[0], p[1]) if isinstance(p, (tuple, list)) else (p.x, p.y)


def _inside(pt, hull):
    """Is the point inside the convex polygon (points in order)?"""
    x, y = pt
    sign = 0
    for (x1, y1), (x2, y2) in zip(hull, hull[1:] + hull[:1]):
        c = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        if c:
            if sign and (c > 0) != (sign > 0):
                return False
            sign = c
    return True


def _hull(points):
    """Convex hull (monotone chain) of (x, y) points."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out
    lower, upper = half(pts), half(reversed(pts))
    return lower[:-1] + upper[:-1]


def real_hands(found, face, aspect=1.0):
    """Hands the recogniser found, without the ones it saw in the face (a face can read as a small hand: seen as two
    "Left" hands on the face with both hands down) and without the same hand found twice. A hand is left out when all
    its points lie inside the face's outline and it is smaller than GHOST_SIZE of the face: a real hand in front of
    the face reaches past it. found: [(side, gesture, score, 21 points)]; face: face points (x, y) or None."""
    out = []
    hull = None
    if face is not None and len(face) > 2:
        fx = [_xy(p) for p in face]
        hull = _hull([(x * aspect, y) for x, y in fx])
        fsize = max(max(x for x, _ in hull) - min(x for x, _ in hull), max(y for _, y in hull) - min(y for _, y in hull))
    for hand in found:
        pts = [(x * aspect, y) for x, y in (_xy(p) for p in hand[3])]
        size = max(max(x for x, _ in pts) - min(x for x, _ in pts), max(y for _, y in pts) - min(y for _, y in pts))
        if hull is not None and size < GHOST_SIZE * fsize and all(_inside(p, hull) for p in pts):
            continue
        mid = (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))
        twin = False
        for other in out:
            o = [(x * aspect, y) for x, y in (_xy(p) for p in other[3])]
            om = (sum(x for x, _ in o) / len(o), sum(y for _, y in o) / len(o))
            if math.hypot(mid[0] - om[0], mid[1] - om[1]) < SAME_HAND * max(size, 1e-6):
                twin = True
                break
        if not twin:
            out.append(hand)
    return out


class Gestures:
    def __init__(self, model, hands=True, face_model=None, num_hands=1, worker=False):
        """hands=False: face gestures only (no camera image work at all). face_model: a loaded
        facemodel.FaceModel fitted to you (then it decides the face gestures, not FACE's thresholds)."""
        self.face_model = face_model if face_model is not None and face_model.ready else None
        self.face_class = set()             # face model: the face gestures (and Mouth_Open) in this frame
        if hands and worker:                    # in its own process (handworker.py): the head keeps its speed
            from .handworker import HandWorker
            self.rec = self.worker = HandWorker(model, num_hands)
            self._worker_args, self._restarts = (model, num_hands), 0
        else:
            from . import system
            self.worker = None
            hands = hands and not system.MODELS_OFF
            self.rec = vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
                base_options=BaseOptions(model_asset_path=str(model)),
                running_mode=vision.RunningMode.VIDEO, num_hands=num_hands)) if hands else None
        self.num_hands = num_hands              # 1: ~42 ms per frame, 2: ~71 ms (i5-1235U laptop)
        self.t0 = time.monotonic()
        self.last_ms = -1
        self.hands = []                     # per hand: dict(side, gesture, score, count, point, points)
        self.face = {}                      # face gesture -> score this frame
        self.seen = set()                   # gestures in this frame (before confirming)
        self.phase = {}                     # face expression -> "start" / "hold" / "release" (_phases)
        self.grab_pace = "steady"           # profile grab_pace (GRAB_PACES)
        self.grab_quick = set()             # profile grab_quick: expressions that grab quickly anyway
        self.letgo = {}                     # profile letgo_<name>: once on, stays on down to this share of the line
        self._strength_hist, self._phase_t, self._peak, self._release_t, self._gone_t = {}, {}, {}, {}, {}
        self.active = frozenset()           # confirmed gestures
        self._since = {}                    # name -> first time seen in the current run
        self._gone = {}                     # active name -> time it was last missing since
        self.events = frozenset()           # doubles ("Name_x2") that happened this frame
        self.thr = dict(FACE_THR)           # face expression -> where it counts (profile thr_<name>; set by the engine)
        self.rules = list(DEFAULT_RULES)    # which expressions may be on together (profile face_rules)
        self.blocked = {}                   # expression -> the rule that dropped it this frame
        self._over_t, self._won = {}, {}    # expression -> since when over its line; a rule's winner -> (first, last on)
        self.turned = False                 # face model: per-expression head-direction correction (profile face_turned)
        self.speed_gate = 60.0              # deg/s: faster head movement starts no new face expression (face_speed_gate)
        self.zone_only = set()              # expressions that may only start inside their safe zone (profile zone_only)
        self._zones = {}                    # (expression, threshold, turned, gate) -> reliability map
        self.head_speed, self._last_head = 0.0, None
        self._ended = {}                    # name -> (end time, frame, count in its series) of its last pulse
        self._dsince = {}                   # name -> (time, frame, count in its series) its current run started
        self._dgap = {}                     # name -> [time, frame, relaxed] it went away, while still within repeat_gap
        self._dpeak = {}                    # name -> its strongest reading in the current run (face expressions)
        self.quick_repeat = None            # gestures whose repeats are bound: a quick real relax counts at once
        #                                     (None = all; the engine sets the bound ones, the others wait repeat_gap)
        self.repeat_gap = REPEAT_GAP        # profile repeat_gap: back within this (s) = the same one, not one more
        self.repeat_gaps = {}               # a gesture's own gap (its setting or a binding's; overrides repeat_gap)
        self.repeat_pause = {}              # a gesture's own longest pause between two in a row (its setting)
        self.extra_seen = set()             # on now from outside (open mouth, tilts, nod / shake): counted in a row too
        self.hand_sides = None              # the hands that count: None = both, else {"Left"} / {"Right"} (a camera)
        # hands cameras (camstream.py), set by the engine per frame: [(camera index, its frame or None, sides)];
        # empty: the main camera's frame. The first uses the hand process above, the others one each
        self.hand_sources = []
        self._extra_workers = {}            # camera index -> HandWorker
        self.double_timing = {}             # learned per gesture (double trainer): (longest first half s, longest
                                            # pause s, strength line for doubles); profile double_timing
        self._dwas = set()                  # face expressions over their double line last frame
        self.dseen = set()                  # what the double detection sees this frame
        self.nframe = 0
        self._fired = set()                 # names whose current run already gave its repeat event
        self._dhold = {}                    # name -> count: a repeat still held (its last run goes on)
        self.held_doubles = frozenset()     # "Name_x2" while that second run lasts: hold actions stay held

    def set_num_hands(self, n):
        """Look for another number of hands. True when done without starting over (the hand process switches
        recognisers); False: the caller makes a new Gestures (in-process recogniser: fixed when made)."""
        if self.worker is None:
            return n == self.num_hands
        self.num_hands = self.worker.num_hands = n
        self._worker_args = (self._worker_args[0], n)       # (a restarted process looks for as many)
        return True

    def close(self):
        if self.worker is not None:
            self.worker.close()
            self.worker = self.rec = None
        elif self.rec is not None:              # (in this process: closed now, not by MediaPipe's own clean-up when
            try:                                # Python ends, which failed on a fresh Ubuntu: a traceback at exit)
                self.rec.close()
            except Exception:
                pass
            self.rec = None
        for w in self._extra_workers.values():
            try:
                w.close()
            except Exception:
                pass
        self._extra_workers = {}

    def _phases(self, now):
        """Start / hold / release per face expression, so a grab waits for the expression to settle (raising the
        eyebrows with the head still lowered the pointer a bit when it grabbed during the raise).
        start: from FORMING of its threshold while it is still changing; hold: seen and its strength steady (within
        STEADY x threshold over SETTLE_S), or MAX_START_S after the start; release: it drops below RELEASE of its peak
        while held, or is no longer seen, until it is under FORMING again. Gone = no entry."""
        for n in FACE:
            v, thr = self.face.get(n, 0.0), self.threshold(n)
            h = self._strength_hist.setdefault(n, [])
            h.append((now, v))
            while h and now - h[0][0] > GRAB_PACES["steady"][0]:
                h.pop(0)
            p = self.phase.get(n)
            if v < FORMING * thr:
                if p in ("hold", "release"):
                    self._gone_t[n] = now
                self.phase.pop(n, None)
                continue
            if p is None and now - self._gone_t.get(n, -1e9) <= RESUME_S:
                # back within RESUME_S of a hold: a dip (a kiss while the head moves or turns where it reads weaker),
                # not a new try (otherwise a kiss pointer was lost on every dip)
                p = "release"
            if p is None:
                p, self._phase_t[n] = "start", now
            if p == "release" and n in self.seen:
                p = "hold"                      # it came back: the hold goes on
            if p == "start" and n in self.seen:
                vals = [x for _, x in h]
                pace = "quick" if n in self.grab_quick else self.grab_pace      # per expression (gesturespeed.py)
                settle, most = GRAB_PACES.get(pace, GRAB_PACES["steady"])
                steady = now - h[0][0] >= settle * 0.8 and max(vals) - min(vals) <= STEADY * thr
                if steady or now - self._phase_t[n] >= most:
                    p, self._peak[n] = "hold", v
            if p == "hold":
                self._peak[n] = max(self._peak[n], v)
                if n not in self.seen or v < RELEASE * self._peak[n]:
                    p, self._release_t[n] = "release", now
            self.phase[n] = p

    def paused(self, name, now):
        """A held expression dipped (release phase, or gone for at most RESUME_S) no longer than PAUSE_MAX_S ago: what
        it holds (the pointer) waits for it to come back instead of letting go."""
        p = self.phase.get(name)
        if p == "release":
            return now - self._release_t.get(name, now) <= PAUSE_MAX_S
        return p is None and now - self._gone_t.get(name, -1e9) <= RESUME_S

    def counts(self, now):
        """Gestures counting in a row now: {name: count} (2 or more), while on and while the series can go on."""
        out = {n: c for n, (_, _, c) in self._dsince.items() if c >= 2}
        for n, (_, _, c) in self._ended.items():
            if c >= 2 and n not in self._dsince and self.series_open(n, now):
                out[n] = c
        return out

    def series_open(self, name, now):
        """Can the series of this gesture still go on (it is on now, or its last pulse ended recently enough for
        another to start)?"""
        if name in self.dseen or name in self._dsince:
            return True                         # (on, or just let go and its run not settled yet: _ended still
        e = self._ended.get(name)               # holds the run before, which would end the series too early)
        return e is not None and now - e[0] <= self.pause_of(name) + SECOND_S

    def count_now(self, name, now):
        """How many times in a row this gesture was done, the one going on included; 0 when no series is going on."""
        if name in self._dsince:
            return self._dsince[name][2]
        return self._ended[name][2] if name in self._ended and self.series_open(name, now) else 0

    def too_long(self, name, now):
        """Is this gesture held longer now than one that counts on (so its series ends with it)?"""
        longest = self.double_timing[name][0] if name in self.double_timing else PULSE_MAX
        return name in self._dsince and now - self._dsince[name][0] > longest

    def pause_of(self, name):
        """The longest pause between two of this gesture in a row: its own setting, else what the double trainer
        learned, else DOUBLE_GAP."""
        if name in self.repeat_pause:
            return self.repeat_pause[name]
        return self.double_timing[name][1] if name in self.double_timing else DOUBLE_GAP

    def forming(self, names):
        """Is one of these face gestures (doubles count as their single) half way to its threshold
        in this frame? Used to pause the pointer before a click gesture is confirmed."""
        for n in names:
            n = repeat_of(n)[0]
            if n in FACE and self.face.get(n, 0.0) >= FORMING * self.threshold(n) and n not in self.blocked:
                return True
        return False

    def zone_value(self, name, pose):
        """Reliability (0..1, nan = no data) of this expression at this head direction, from the person's own
        recordings with the current threshold and switches (facemodel.zone_grid)."""
        from .facemodel import GESTURES as FG, zone_at, zone_grid
        m = self.face_model
        if m is None or "zone" not in m.m or name not in FG:
            return float("nan")
        key = (name, round(self.threshold(name), 3), bool(self.turned and m.dirs is not None), self.speed_gate)
        if key not in self._zones:
            self._zones[key] = zone_grid(m.m["zone"], FG.index(name), key[1], key[2], key[3])[0]
        return zone_at(self._zones[key], *pose)

    def threshold(self, name):
        """Where a face expression counts (the bars' line; set per expression): its strength with a face model
        (1 = as in your recording), else FACE's blendshape score."""
        return self.thr.get(name, FACE_THR.get(name, 0.5))     # (Mouth_Open: only for undoing head movement)

    def __call__(self, frame, now, blendshapes=None, pose=None):
        """Camera frame (BGR) and the face blendshapes of the same frame -> set of confirmed names. pose: (yaw,
        pitch) of the head from where you look at the screen centre (face model: relaxed differs per direction)."""
        ms = int((now - self.t0) * 1000)
        self.events = frozenset()               # doubles happen in one frame only
        if frame is None or ms <= self.last_ms:
            return self.active
        self.last_ms = ms
        self.nframe += 1
        seen = self._hands(frame, ms)
        was = {n for n in self.seen if n in FACE} | {n for n, p in self.phase.items() if p in ("hold", "release")} \
            | {n for n, t in self._gone_t.items() if now - t <= RESUME_S}
        self._head_speed(pose, now)
        seen |= self._face(blendshapes, pose, was)
        self.seen = seen
        self._phases(now)
        self.events = frozenset(self._doubles(seen, now))
        self._confirm(seen, now)
        return self.active

    def _hands(self, frame, ms):
        """Hand shapes of this frame, or of the hands cameras' frames (hand_sources), from the hand process(es) or in
        this process -> their names (plain and with Left_/Right_); per hand the details in self.hands (with "src":
        the camera it was found on, None = the main camera)."""
        seen, self.hands = set(), []
        sources = self.hand_sources or [(None, frame, self.hand_sides)]
        for k, (src, f, sides) in enumerate(sources):
            if f is None:
                continue
            found = self._found(f, ms) if k == 0 else self._found_extra(src, f, ms)
            self._add_hands(found, f, sides, src, seen)
        return seen

    def _found_extra(self, src, frame, ms):
        """Another hands camera: its own hand process (made at first use, made again when it ended)."""
        from .handworker import HandWorker
        w = self._extra_workers.get(src)
        if w is not None and w.dead is not None and time.monotonic() - w.dead > 5.0:
            try:
                w.close()
            except Exception:
                pass
            w = None
        if w is None and self.worker is not None:
            w = self._extra_workers[src] = HandWorker(*self._worker_args)
        if w is None:
            return []
        w.submit(frame, ms)
        return w.latest

    def _found(self, frame, ms):
        """The first source's hands: (side, gesture name, score, 21 points) per hand."""
        found = []
        if self.worker is not None:             # newest result from the hand process (may be a frame old)
            if self.worker.dead is not None:    # it ended: a new one after a pause (longer each time, max 60 s)
                wait = min(2.0 * 2 ** self._restarts, 60.0)
                if time.monotonic() - self.worker.dead >= wait:
                    from .handworker import HandWorker
                    model, n = self._worker_args
                    try:
                        self.worker.close()
                    except Exception:
                        pass
                    self.rec = self.worker = HandWorker(model, n)
                    self._restarts += 1
            self.worker.submit(frame, ms)
            found = self.worker.latest
        elif self.rec is not None:
            res = self.rec.recognize_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(
                frame, cv2.COLOR_BGR2RGB)), ms)
            for i, pts in enumerate(res.hand_landmarks):
                side = res.handedness[i][0].category_name if i < len(res.handedness) and res.handedness[i] else None
                g = res.gestures[i][0] if i < len(res.gestures) and res.gestures[i] else None
                found.append((side, g.category_name if g else None, g.score if g else 0.0, pts))
        return found

    def _add_hands(self, found, frame, sides, src, seen):
        h, w = frame.shape[:2]
        if src is None:                         # (the main camera: its face points are known)
            found = real_hands(found, getattr(self, "face_points", None), w / max(h, 1))
        for side, gname, gscore, pts in found:  # side: MediaPipe's handedness as is (see docstring)
            if sides and side not in sides:
                continue                        # (a camera set to one hand only: the other is not looked at)
            g = types.SimpleNamespace(category_name=gname, score=gscore) if gname else None
            count, shapes = _hand_shape(pts, w, h)
            names = ["Fingers_%d" % count] + shapes
            if g is not None and g.category_name in GESTURES and g.score >= MIN_SCORE:
                names.append(g.category_name)
            for n in names:
                seen.add(n)
                if side:
                    seen.add("%s_%s" % (side, n))
            self.hands.append(dict(side=side, gesture=g.category_name if g else None, score=g.score if g else 0.0,
                                   count=count, shapes=shapes, points=pts, src=src))

    def _head_speed(self, pose, now):
        """Head speed (deg/s), smoothed over ~0.1 s."""
        if pose is None:
            return
        if self._last_head is not None and now > self._last_head[0]:
            v = math.hypot(pose[0] - self._last_head[1], pose[1] - self._last_head[2]) / (now - self._last_head[0])
            self.head_speed += min(1.0, (now - self._last_head[0]) / 0.1) * (v - self.head_speed)
        self._last_head = (now, pose[0], pose[1])

    def _after_win(self, on, over):
        """"A wins over B": letting go of A can read as B for a moment (the eyes coming back up from far down: a frown).
        A B that started while A was on (not one misread frame: WIN_MIN_S) or forming, or within AFTER_WIN_S after it, stays ignored until B itself lets go. One
        that was on before A came goes on as before."""
        now = self.last_ms / 1000
        for n in list(self._over_t):
            if n not in over:
                del self._over_t[n]
        for n in over:
            self._over_t.setdefault(n, now)
        for r in self.rules:
            p = parse_rule(r)
            if p is None or p[1] != ">":
                continue
            a, _, b = p
            if a in on:
                self._won[a] = (self._won[a][0] if a in self._won and now - self._won[a][1] <= AFTER_WIN_S else now, now)
            if b in on and a in self._won:
                start, last = self._won[a]
                if last - start >= WIN_MIN_S and start - WIN_LEAD_S <= self._over_t[b] <= last + AFTER_WIN_S:
                    on = on - {b}
                    self.blocked[b] = r
        return on

    def _face(self, blendshapes, pose, was):
        """Face expression strengths -> the expressions on (thresholds, let-go levels, speed gate, safe zones, rules).
        was: the ones already on before this frame. Also sets face, face_class, blocked and the double lines."""
        self.face, self.face_class, self.blocked = {}, set(), {}
        if not blendshapes:
            self._dwas = set()
            return set()
        if self.face_model is not None:
            plain = self.face_model.strengths(blendshapes, pose, False)
            self.face = plain
            if self.turned and pose is not None and self.face_model.dirs is not None:
                # side correction, but only for an expression that also shows without it (moving tests,
                # held-out halves: false 17.9% -> 8.6% of relaxed frames, recognised 75% -> 74%)
                turned = self.face_model.strengths(blendshapes, pose, True)
                self.face = {n: (turned[n] if n in FACE and plain[n] >= PLAIN_SHARE * self.threshold(n) else plain[n])
                             for n in plain}
        b = {c.category_name: c.score for c in blendshapes}
        for name, (score, _) in FACE.items():       # (the ones a face model has no class for: MediaPipe's reading)
            if name not in self.face:
                self.face[name] = score(b)
        # over its threshold (once on: down to LET_GO of it), then the rules (which may be on together)
        over = {n for n in FACE if self.face.get(n, 0.0) >= self.threshold(n) * (self.letgo.get(n, LET_GO) if n in was
                                                                                   else 1.0)}
        if self.speed_gate > 0 and self.head_speed > self.speed_gate:
            over &= was                     # moving the head fast: no NEW expression (one already on stays)
        if self.zone_only and pose is not None and self.face_model is not None:
            for n in (over - was) & self.zone_only:      # outside its safe zone (or no data there): no start
                if not self.zone_value(n, pose) >= ZONE_OK:
                    over.discard(n)
                    self.blocked[n] = "outside its safe zone"
        zone_blocked = dict(self.blocked)
        on, self.blocked = apply_rules(over, self.face, self.rules)
        on = self._after_win(on, over)
        self.blocked.update(zone_blocked)
        # for undoing the head movement of the expressions (and of an open mouth)
        self.face_class = on | ({"Mouth_Open"} if self.face.get("Mouth_Open", 0.0) >= 0.5 else set())
        # doubles may count from their own (learned, usually lower) line: a quick second kiss is weaker
        dn = {n for n, v in self.double_timing.items() if n in FACE and v[2] is not None}
        d_over = {n for n in dn if self.face.get(n, 0.0) >= self.double_timing[n][2] * (LET_GO if n in self._dwas else 1.0)}
        if self.speed_gate > 0 and self.head_speed > self.speed_gate:
            d_over &= self._dwas
        self._dwas = apply_rules(over | d_over, self.face, self.rules)[0] & d_over if d_over else set()
        return on

    def _doubles(self, seen, now):
        """Repeats from the runs of dseen (seen, plus face expressions over their learned double line): a run that
        starts soon after a pulse (a run of PULSE_S .. the longest) continues its series, so the 2nd run gives
        "<name>_x2", the 3rd "<name>_x3" and so on (the engine decides which count is final). -> this frame's
        repeat events."""
        dseen = self.dseen = seen | self._dwas | self.extra_seen
        for n in (n for n in dseen if n in FACE):
            self._dpeak[n] = max(self._dpeak.get(n, 0.0) if n in self._dsince else 0.0, self.face.get(n, 0.0))
        for n in list(self._dsince):
            if n in dseen:                      # back within repeat_gap: the same run goes on
                self._dgap.pop(n, None)
                continue
            gap = self._dgap.setdefault(n, [now, self.nframe, False])
            gone, gone_frame = gap[0], gap[1]
            v = self.face.get(n, 0.0)
            # (a binding's own gap is what the person asked for: no quick count then)
            quick = (self.quick_repeat is None or n in self.quick_repeat) and n not in self.repeat_gaps
            if quick and n in FACE and (v < FORMING * self.threshold(n) or v < RELAXED_SHARE * self._dpeak.get(n, 0.0)):
                gap[2] = True                   # really relaxed (not a flicker just under the line)
            # gone for good: gone for repeat_gap however it reads (a smile flickering at its line or read weaker
            # while the head turns, a misread hand), or, when its repeats are bound, really relaxed for
            # DOUBLE_MIN_FRAMES (the lips relax for about 2 frames between two quick kisses)
            wait = self.repeat_gaps.get(n, self.repeat_gap)
            if not (now - gone >= wait or gap[2] and self.nframe - gone_frame >= DOUBLE_MIN_FRAMES - 1):
                continue
            # a run ended (when it went away): a pulse keeps the series going, a long hold ends it
            del self._dgap[n]
            t0, _, count = self._dsince.pop(n)
            longest = self.double_timing[n][0] if n in self.double_timing else PULSE_MAX
            if PULSE_S <= gone - t0 <= longest:
                self._ended[n] = (gone, gone_frame, count)
            else:
                self._ended.pop(n, None)
            self._fired.discard(n)
        for n in dseen:
            if n not in self._dsince:           # a run starts: the next in its series, or the first of a new one
                e = self._ended.get(n)
                go_on = e is not None and now - e[0] <= self.pause_of(n) and self.nframe - e[1] >= DOUBLE_MIN_FRAMES
                self._dsince[n] = (now, self.nframe, e[2] + 1 if go_on else 1)
                if not go_on:
                    self._ended.pop(n, None)    # a new series: the last one is over
        events = set()
        for n in dseen:
            t0, _, count = self._dsince[n]
            if count >= 2 and n not in self._fired and now - t0 >= SECOND_S:
                events.add("%s_x%d" % (n, count))
                self._fired.add(n)
                self._dhold[n] = count
        return events

    def _confirm(self, seen, now):
        """Confirmed names: on after CONFIRM_S of unbroken run, off RELEASE_S after they were last seen; and the
        doubles that are held (their second run goes on)."""
        for n in list(self._since):
            if n not in seen:
                del self._since[n]
        for n in seen:
            if n not in self._since:
                self._since[n] = now
        active = set(self.active)
        for n in seen:
            self._gone.pop(n, None)
            if n not in active and now - self._since[n] >= CONFIRM_S:
                active.add(n)
        for n in list(active):
            if n not in seen:
                self._gone.setdefault(n, now)
                if now - self._gone[n] >= RELEASE_S:
                    active.discard(n)
                    del self._gone[n]
        self.active = frozenset(active)
        # a double "held": the second run goes on (seen, or confirmed with its release delay). Before, a double
        # was one frame only, so "Kiss twice -> left click (hold)" pressed for ~33 ms (attacks in a game
        # did not register); now kiss twice and keep kissing = button held
        self._dhold = {n: k for n, k in self._dhold.items() if n in self.dseen or n in self.active}
        self.held_doubles = frozenset("%s_x%d" % (n, k) for n, k in self._dhold.items())


def run_test(tracker, model):
    import tkinter as tk
    g = Gestures(model)
    root = tk.Tk()
    root.title("unhindered gesture test")
    W, H = 760, 570
    c = tk.Canvas(root, width=W, height=H, bg="#101418", highlightthickness=0)
    c.pack()
    quit_ = []
    root.bind("<Escape>", lambda e: quit_.append(1))
    root.protocol("WM_DELETE_WINDOW", lambda: quit_.append(1))
    counts, t_prev, cost, doubles = {}, time.monotonic(), [], []
    from .config import load_config
    from .handpad import HandPad
    cfg, pad = load_config(), HandPad()
    FG, DIM, ON, HAND_C = "#e8e8e8", "#8a96a0", "#40d070", "#ffb000"
    try:
        while not quit_:
            pose = tracker.read()
            now = time.monotonic()
            t = time.perf_counter()
            active = g(tracker.frame, now, getattr(tracker, "blendshapes", None))
            cost = (cost + [1000 * (time.perf_counter() - t)])[-30:]
            dt, t_prev = now - t_prev, now
            for n in active:
                counts[n] = counts.get(n, 0) + 1
            for n in g.events:
                counts[n] = counts.get(n, 0) + 1
                doubles = (doubles + [(now, n)])[-4:]
            c.delete("all")
            # confirmed gestures, big
            c.create_text(W / 2, 14, text="ON now (what would hold a key)", fill=DIM, font=("TkDefaultFont", 10))
            shown = sorted(active, key=lambda n: (n.startswith(("Left_", "Right_")), n))
            c.create_text(W / 2, 28, anchor="n", text="  ".join(shown) or "-", fill=ON if active else "#4a5560",
                          font=("TkDefaultFont", 16, "bold"), width=W - 20)
            recent = ["%s (%.0f s ago)" % (n, now - t) for t, n in reversed(doubles) if now - t < 10]
            c.create_text(14, H - 34, anchor="sw", text="doubles (_x2): " + ("  ".join(recent) or "-"),
                          fill=ON if recent and now - doubles[-1][0] < 1 else DIM, font=("TkDefaultFont", 10))
            # hands
            c.create_text(14, 90, anchor="nw", text="HANDS", fill=DIM, font=("TkDefaultFont", 10, "bold"))
            for i in range(2):
                y = 112 + i * 62
                if i < len(g.hands):
                    hd = g.hands[i]
                    c.create_text(14, y, anchor="nw", fill=FG, font=("TkFixedFont", 10), text=(
                        "%s hand: %s %.2f\n  fingers %d   %s" % (hd["side"] or "?", hd["gesture"] or "-", hd["score"],
                                                            hd["count"], " ".join(hd["shapes"]))))
                else:
                    c.create_text(14, y, anchor="nw", fill="#4a5560", font=("TkFixedFont", 10), text="(no hand)")
            # camera view with the hands, mirrored (like a mirror); shown here only, never stored
            bx, by, bw, bh = 426, 84, 320, 240
            if tracker.frame is not None:
                img = cv2.flip(cv2.resize(tracker.frame, (bw, bh)), 1)
                c.img = tk.PhotoImage(data=base64.b64encode(cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 0])[1].tobytes()), format="png")
                c.create_image(bx, by, image=c.img, anchor="nw")
            c.create_rectangle(bx, by, bx + bw, by + bh, outline="#4a5560")
            c.create_text(bx + bw / 2, by + bh + 10, text="camera view (mirrored)", fill="#4a5560", font=("TkDefaultFont", 9))
            # hand touchpad: safe zone (maps to the whole screen) and the pinch point
            zl, zr, zt, zb = (cfg["hand_zone_" + k] for k in ("left", "right", "top", "bottom"))
            c.create_rectangle(bx + zl * bw, by + zt * bh, bx + (1 - zr) * bw, by + (1 - zb) * bh,
                               outline="#40d0d0", dash=(4, 3))
            ppos, pdown = pad(g.hands, now, dt, cfg, (1000, 1000))
            if pad.raw is not None:
                x, y = bx + pad.raw[0] * bw, by + pad.raw[1] * bh
                c.create_oval(x - 6, y - 6, x + 6, y + 6, outline="#40d0d0", width=2)
            c.create_text(14, 250, anchor="nw", fill="#40d0d0", font=("TkDefaultFont", 10), width=400, text=(
                "CAMERAPAD (dashed = safe zone): %s" % ("pinch to point" if ppos is None else "pointer at %d%%, %d%%%s" % (
                    ppos[0] / 10, ppos[1] / 10, "   BUTTON DOWN" if pdown else ""))) + (
                "" if cfg.get("touchpad") else "  (off in settings)"))
            for hd in g.hands:
                for p in hd["points"]:
                    x, y = bx + (1 - p.x) * bw, by + p.y * bh
                    c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=HAND_C, outline="")
                p0 = hd["points"][0]
                c.create_text(bx + (1 - p0.x) * bw, by + p0.y * bh + 10, text=hd["side"] or "?", fill=HAND_C,
                              font=("TkDefaultFont", 9))
            # face: bars with the threshold
            c.create_text(14, 350, anchor="nw", text="FACE (bar = score, line = threshold)" + (
                "   ignored by a rule: " + ", ".join(g.blocked) if g.blocked else ""), fill=DIM,
                          font=("TkDefaultFont", 10, "bold"))
            for j, name in enumerate(FACE):
                thr = g.threshold(name)
                col, row = j % 3, j // 3
                x, y = 14 + col * 250, 376 + row * 48
                s = g.face.get(name)
                on = name in active
                c.create_text(x, y, anchor="nw", text=name, fill=ON if on else FG, font=("TkDefaultFont", 10, "bold" if on else "normal"))
                c.create_rectangle(x, y + 18, x + 200, y + 30, outline="#4a5560")
                if s is not None:
                    c.create_rectangle(x, y + 18, x + 200 * min(max(s, 0), 1), y + 30, fill=ON if on else "#4a90ff", outline="")
                    c.create_text(x + 204, y + 24, anchor="w", text="%.2f" % s, fill=DIM, font=("TkFixedFont", 8))
                c.create_line(x + 200 * thr, y + 15, x + 200 * thr, y + 33, fill="#ff6060", width=2)
            c.create_text(W - 14, H - 12, anchor="se", fill=DIM, font=("TkFixedFont", 9),
                          text="face: %s   gestures %.0f ms/frame   %.0f fps   Esc = quit" % (
                              "yes" if pose is not None else "no", sum(cost) / len(cost), 1 / max(dt, 1e-3)))
            root.update()
    finally:
        root.destroy()
    print("unhindered: gesture test: frames per gesture (confirmed):",
          dict(sorted(counts.items(), key=lambda kv: -kv[1])) or "none")
