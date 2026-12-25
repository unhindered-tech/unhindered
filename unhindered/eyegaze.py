"""Where the eyes look, from an infrared camera's eye pictures (research: eye direction from an infrared
webcam). The two eyes are found by the reflections of the camera's own light (eyes.py); each eye's picture around
the reflection (iris, eyelids, everything: the eyelids follow looking up and down) is shrunk to 10x7 and a ridge
regression learns the screen point from both, after a short calibration with dots.

Measured on two recordings (head still, one person): for dot places it never saw, ~55-65 px off on a 1603 px wide
screen (20-50 px in the middle, more at the edges); the pupil-vs-reflection method on the same pictures: 170-320 px.
Not yet tried: head movement after the calibration, other people, other light."""
import collections

import numpy as np

SETTLE_S = 0.8                  # after a dot appears, the eyes need this long to get there
RIDGE = 10.0
GRID = (10, 7)                  # each eye's picture shrunk to this (width, height)


def eye_features(crop, reflection=True):
    """One 40x40 eye crop -> its shrunk, brightness-normalised picture (70 numbers). reflection: centred on an infrared
    reflection, which is taken out (always in the middle: no information); a colour camera's crop keeps everything
    (its white of the eye is bright too)."""
    import cv2
    c = crop.astype(np.float32)
    if reflection:
        c[c > 120] = np.median(c)
    s = cv2.resize(c[8:32, 4:36], GRID, interpolation=cv2.INTER_AREA).ravel()
    return (s - s.mean()) / (s.std() + 1e-6)


def straighten(crop, angle):
    """An eye crop turned so the line between the eyes is level (a tilted head gives the same picture). Measured on
    a recording: the eyebrow step 122 -> 86 px, the rest about the same."""
    import cv2
    if not angle:
        return crop
    m = cv2.getRotationMatrix2D((crop.shape[1] / 2, crop.shape[0] / 2), float(angle), 1.0)
    return cv2.warpAffine(crop, m, crop.shape[1::-1], flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


class FixationFilter:
    """Steadies the estimate the way eyes move: while looking at one spot it shows the median of the last WINDOW_S
    (the ring holds still); when two frames in a row agree on a spot further than JUMP away (the eyes jumped), it
    starts over there at once. Measured on a recording against the smoothing used before (0.25 s): jitter 7.4 -> 6.7
    px per frame, reaching a new dot after 0.64 -> 0.35 s (0.30 s with no filter at all), the same accuracy."""
    WINDOW_S = 0.35
    JUMP = 0.11                 # share of the screen width

    def __init__(self, window=WINDOW_S):
        self.buf = []           # (point, time)
        self.window = window

    def __call__(self, point, now, aspect=1.0):
        """point: 0-1 of the screen; aspect: height / width (distances in screen widths)."""
        p = np.asarray(point, float)
        scale = np.array([1.0, aspect])
        if self.buf:
            held = np.median([b[0] for b in self.buf], 0)
            far = np.hypot(*((p - held) * scale)) > self.JUMP
            agrees = np.hypot(*((p - self.buf[-1][0]) * scale)) < self.JUMP
            if now - self.buf[-1][1] > 1.0 or (far and agrees and len(self.buf) >= 2):
                self.buf = self.buf[-1:] if not now - self.buf[-1][1] > 1.0 else []
        self.buf.append((p, now))
        self.buf = [b for b in self.buf if now - b[1] <= self.window]
        return np.median([b[0] for b in self.buf], 0)


# two controls (measured on a recording with a jittery estimate, 60 px a frame raw; jitter within a fixation /
# reaching a new spot): holding fixations (the window) and smoothing after it (a time constant; jumps glide instead
# of landing at once). Hold light 10.5 px / 0.37 s, steady 7.6 / 0.37; with light hold, smoothing light 7.4 / 0.52,
# medium 7.5 / 0.60, strong 7.2 / 0.82 (and less accurate there); no hold at all 60 / 0.34
HOLD = {"off": 0.0, "light": 0.35, "steady": 0.7}
SMOOTH = {"off": 0.0, "light": 0.08, "medium": 0.15, "strong": 0.3}
STABILISE = HOLD                # (the hold levels; the first version's name)


class Stabiliser:
    """The live estimate steadied: holding fixations (HOLD), then smoothing (SMOOTH)."""

    def __init__(self, level="light", smooth="light"):
        self.level = level if level in HOLD else "light"
        self.smooth = smooth if smooth in SMOOTH else "light"
        window, self.tau = HOLD[self.level], SMOOTH[self.smooth]
        self.fix = FixationFilter(window) if window else None
        self.cur, self.last = None, None

    def __call__(self, point, now, aspect=1.0):
        p = self.fix(point, now, aspect) if self.fix is not None else np.asarray(point, float)
        if self.tau and self.cur is not None and self.last is not None and now - self.last < 1.0:
            self.cur = self.cur + min(1.0, (now - self.last) / self.tau) * (p - self.cur)
        else:
            self.cur = np.array(p, float)
        self.last = now
        return self.cur


class BlinkGate:
    """Blinks: while an eye closes, and for a moment after it opens again, the eye pictures say nothing about where
    the eyes look (measured on a recording of fixed dots: the estimate jumped far off in 24% of the frames, 14% with
    blink frames ignored). Per eye, closed = its blink score (the face tracker's eyeBlinkLeft / Right) RISE above
    its own usual value (the median of the last WINDOW_S; resting values differ per person and light: medians 0.19 -
    0.28 in recordings, so no fixed line); frames are ignored while closed and AFTER_S after."""
    RISE = 0.15
    AFTER_S = 0.3
    WINDOW_S = 10.0

    def __init__(self):
        self.log = collections.deque()          # (time, (left, right))
        self.closed_at = -1e9

    def __call__(self, scores, now):
        """scores: (left, right) blink scores of this frame, or None (not known: nothing changes). -> True while
        frames are to be ignored."""
        if scores is not None:
            self.log.append((now, tuple(scores)))
            while now - self.log[0][0] > self.WINDOW_S:
                self.log.popleft()
            usual = np.median([v for _, v in self.log], 0)
            if (np.asarray(scores) > usual + self.RISE).any():
                self.closed_at = now
        return now - self.closed_at < self.AFTER_S


def blink_scores(blendshapes):
    """The face tracker's blendshapes (MediaPipe categories) -> (left, right) blink scores, or None."""
    if not blendshapes:
        return None
    got = {c.category_name: c.score for c in blendshapes if c.category_name in ("eyeBlinkLeft", "eyeBlinkRight")}
    return (got["eyeBlinkLeft"], got["eyeBlinkRight"]) if len(got) == 2 else None


class ClickLearner:
    """The calibration improving from clicks in use: at a click the eyes are on the pointer, so (where the eyes
    were estimated just before, where the pointer was) is a calibration point. The newest MAX_PAIRS points give a
    correction on top of the calibration: a shift while there are few or they lie close together, then shift,
    stretch and tilt (pulled towards no change, so one odd click cannot bend it). A click far from the estimate
    (NEAR) is left out: the eyes were somewhere else. Points are 0-1 of the screen."""
    MAX_PAIRS = 40
    NEAR = 0.2                  # of the screen: further from the estimate = looking elsewhere while clicking
    SHIFT_K = 2.0               # a shift from n clicks counts n / (n + SHIFT_K) of the mean difference
    AFFINE_MIN = 8              # this many clicks, spread over SPREAD of the screen both ways: stretch and tilt too
    SPREAD = 0.3
    PULL = 4.0                  # how strongly stretch and tilt are pulled towards none (in clicks' worth)
    BEFORE = (0.5, 0.05)        # the estimate from this long before the click until just before it (s)

    def __init__(self, pairs=()):
        self.pairs = [(np.asarray(p, float), np.asarray(t, float)) for p, t in pairs][-self.MAX_PAIRS:]
        self.recent = collections.deque()       # (time, estimate): the estimates of the last moment
        self.A, self.b = np.eye(2), np.zeros(2)
        self._fit()

    def see(self, now, p):
        """An estimate (before this correction) at time now; None = not known (blink, no eyes)."""
        if p is not None:
            self.recent.append((now, np.asarray(p, float)))
        while self.recent and now - self.recent[0][0] > self.BEFORE[0] + 0.5:
            self.recent.popleft()

    def click(self, now, target):
        """A click at target (0-1 of the screen) at time now -> True when it was taken as a point."""
        ps = [p for t, p in self.recent if self.BEFORE[1] <= now - t <= self.BEFORE[0]]
        if len(ps) < 3:
            return False
        p, target = np.median(ps, 0), np.asarray(target, float)
        if not (0 <= target[0] <= 1 and 0 <= target[1] <= 1) or np.linalg.norm(self(p) - target) > self.NEAR:
            return False
        self.pairs = (self.pairs + [(p, target)])[-self.MAX_PAIRS:]
        self._fit()
        return True

    def __call__(self, p):
        return self.A @ np.asarray(p, float) + self.b

    def _fit(self):
        n = len(self.pairs)
        self.A, self.b = np.eye(2), np.zeros(2)
        if not n:
            return
        P = np.array([p for p, _ in self.pairs])
        T = np.array([t for _, t in self.pairs])
        if n < self.AFFINE_MIN or (np.ptp(T, 0) < self.SPREAD).any():
            self.b = np.mean(T - P, 0) * n / (n + self.SHIFT_K)
            return
        # least squares of T = A P + b with (A - I) pulled to 0: around the points' middle, the pull on A alone
        mp, mt = P.mean(0), T.mean(0)
        Pc, Tc = P - mp, T - mt
        lam = self.PULL * np.mean(np.sum(Pc ** 2, 1))
        A = np.linalg.solve(Pc.T @ Pc + lam * np.eye(2), Pc.T @ Tc + lam * np.eye(2)).T
        self.A, self.b = A, mt - A @ mp


def features(crops):
    """[right eye crop, left eye crop] -> one feature vector."""
    return np.r_[eye_features(crops[0]), eye_features(crops[1])]


def head_features(pair, pose=None):
    """Where the head is, for undoing its effect: from the two reflections (always there: their middle, distance and
    angle in the picture = position, distance to the camera, tilt) and the face tracker's head angles when it sees
    the face (yaw, pitch, roll in degrees; None: unknown, filled in by the caller)."""
    (x1, y1), (x2, y2) = pair
    d = float(np.hypot(x2 - x1, y2 - y1))
    pair_part = [(x1 + x2) / 2, (y1 + y2) / 2, d, float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))]
    return np.r_[pair_part, list(pose) if pose is not None else [np.nan] * 3]


MODES = ("both", "right", "left")              # which eyes a model uses (one eye: the head turned, an eyelid)


def sample_x(s, mode):
    """A sample's model input for one mode, or None when that mode's eyes are missing. s: dict with fr / fl (eye
    features or None), pr / pl (reflection positions or None), d and angle (the eyes' distance and angle, the last
    known when one eye is missing) and pose (yaw, pitch, roll)."""
    if mode == "both":
        if s["fr"] is None or s["fl"] is None:
            return None
        mid = ((s["pr"][0] + s["pl"][0]) / 2, (s["pr"][1] + s["pl"][1]) / 2)
        return np.r_[s["fr"], s["fl"], mid, s["d"], s["angle"], s["pose"]]
    f, pos = (s["fr"], s["pr"]) if mode == "right" else (s["fl"], s["pl"])
    if f is None:
        return None
    return np.r_[f, pos, s["d"], s["angle"], s["pose"]]


def fit_modes(samples, ridge=RIDGE, min_samples=30):
    """{mode: GazeModel} for each mode with enough samples."""
    out = {}
    for mode in MODES:
        X = [(sample_x(s, mode), s["target"]) for s in samples]
        X = [(x, t) for x, t in X if x is not None]
        if len(X) >= min_samples:
            out[mode] = GazeModel(ridge).fit([x for x, _ in X], [t for _, t in X])
    return out


def predict_modes(models, s):
    """The estimate from the best model the sample's eyes allow: (point, mode) or (None, None)."""
    for mode in MODES:
        if mode in models:
            x = sample_x(s, mode)
            if x is not None:
                return models[mode].predict(x), mode
    return None, None


def place_errors(X, Y, places, ridge=RIDGE, key_place=None):
    """How well each calibration place is predicted by a model that did not learn from it: {key: error (0-1 of the
    screen, distance of the average estimate)}. places: a key per sample (e.g. the place, or (place, expression));
    key_place(key) -> the place (default: the key itself)."""
    X, Y = np.asarray(X, float), np.asarray(Y, float)
    key_place = key_place or (lambda k: k)
    out = {}
    for k in sorted(set(places), key=str):
        te = np.array([p == k for p in places])
        if te.all() or not te.any():
            continue
        m = GazeModel(ridge).fit(X[~te], Y[~te])
        est = np.mean([m.predict(x) for x in X[te]], 0)
        out[k] = float(np.hypot(*(est - np.asarray(key_place(k), float))))
    return out


class GazeModel:
    """Ridge regression from eye features to a screen point (0-1 of the width and height)."""

    def __init__(self, ridge=RIDGE):
        self.ridge, self.w, self.mu, self.sd = ridge, None, None, None

    def fit(self, X, Y):
        X, Y = np.asarray(X, float), np.asarray(Y, float)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        A = np.c_[(X - self.mu) / self.sd, np.ones(len(X))]
        self.w = np.linalg.solve(A.T @ A + self.ridge * np.eye(A.shape[1]), A.T @ Y)
        return self

    def predict(self, x):
        return np.r_[(np.asarray(x, float) - self.mu) / self.sd, 1.0] @ self.w

    @property
    def ready(self):
        return self.w is not None


def model_path(method, camera=None):
    """Where the eye calibration of a method is kept: per main camera (config_dir/eye-calibrations/<method>-camera<N>.npz:
    each camera sees the eyes differently, and calibrating with one never replaces another's). An older single file
    (eye_model_<method>.npz) is still used for the cameras it has models for. camera=None: that older file."""
    from .system import config_dir
    legacy = config_dir() / ("eye_model_%s.npz" % method)
    if camera is None:
        return legacy
    own = save_path(method, camera)
    if not own.exists() and legacy.exists():
        keys = saved_cameras(legacy) or []
        if "main" in keys or str(camera) in keys:
            return legacy
    return own


def save_path(method, camera):
    """Where a new eye calibration with this main camera is written."""
    from .system import config_dir
    if camera is None:
        return model_path(method)
    return config_dir() / "eye-calibrations" / ("%s-camera%s.npz" % (method, camera))


def calibrated_cameras(method):
    """The main cameras (numbers as text) that have an eye calibration of their own (or in the older single file)."""
    from .system import config_dir
    found = {p.stem.split("-camera", 1)[1] for p in (config_dir() / "eye-calibrations").glob("%s-camera*.npz" % method)}
    found |= {k for k in (saved_cameras(model_path(method)) or []) if k != "main"}
    return sorted(found)


def save_models(path, models, weights, cams=(), main_cam=None, correction=None, clicks=()):
    """The calibrated models (camera -> {mode: GazeModel}; None = the main camera) and each camera's weight: numbers
    only (the models' weights and scales, no pictures). Kept per PHYSICAL camera (main_cam: the main camera's
    number), so another main camera or fewer cameras later still find each camera's own model. correction: the
    quick correction (A, b) on top (one or nine dots after moving a camera); clicks: the points learned from clicks
    in use (ClickLearner.pairs: estimate, pointer)."""
    import json
    import time as _time
    data, info = {}, {"saved": _time.strftime("%Y-%m-%d %H:%M"), "cams": [str(c) for c in cams], "models": []}
    if correction is not None:
        data["correction|A"], data["correction|b"] = np.asarray(correction[0]), np.asarray(correction[1])
    if len(clicks):
        data["clicks|P"] = np.array([p for p, _ in clicks], float)
        data["clicks|T"] = np.array([t for _, t in clicks], float)
    for cam, modes in models.items():
        key = (str(main_cam) if main_cam is not None else "main") if cam is None else str(cam)
        for mode, m in modes.items():
            base = "%s|%s" % (key, mode)
            data[base + "|w"], data[base + "|mu"], data[base + "|sd"] = m.w, m.mu, m.sd
            info["models"].append([key, mode, m.ridge])
        if cam in weights:
            data["%s|weight" % key] = np.array(weights[cam])
    path.parent.mkdir(parents=True, exist_ok=True)
    from .config import archive
    archive(path)                               # (the calibration it replaces is kept in the history)
    np.savez(path, info=np.array(json.dumps(info)), **data)


def saved_clicks(path):
    """How many points a saved calibration learned from clicks (0 when none or unreadable)."""
    try:
        with np.load(path) as z:
            return len(z["clicks|P"]) if "clicks|P" in z.files else 0
    except (OSError, KeyError, ValueError, TypeError):
        return 0


def forget_clicks(path):
    """Drops the points learned from clicks from a saved calibration (the calibration itself stays)."""
    try:
        with np.load(path) as z:
            data = {k: z[k] for k in z.files if not k.startswith("clicks|")}
    except (OSError, KeyError, ValueError, TypeError):
        return
    np.savez(path, **data)


def saved_cameras(path):
    """The cameras a saved calibration has models for (their numbers as text; "main" in old files), or None."""
    import json
    try:
        with np.load(path) as z:
            return sorted({key for key, _, _ in json.loads(str(z["info"]))["models"]})
    except (OSError, KeyError, ValueError, TypeError):
        return None


def calibration_problem(path, camera):
    """None when the saved eye calibration can be used with this main camera; else why not, for the person."""
    from .i18n import tr
    if not path.exists():
        others = calibrated_cameras(path.stem.split("-camera")[0].replace("eye_model_", ""))
        if others:
            return tr("Camera %s has no eye calibration of its own yet (camera %s has one, kept): calibrate your eyes "
                      "for this camera (Head & eyes page), or go back to camera %s (General page).") % (
                camera, ", ".join(others), others[0])
        return tr("No eye calibration yet: calibrate your eyes once (Head & eyes page); it is kept.")
    keys = saved_cameras(path)
    if keys is None:
        return tr("The eye calibration could not be read: calibrate your eyes again (Head & eyes page).")
    if "main" in keys or str(camera) in keys:
        return None
    return tr("Your eye calibration was made with camera %s, and camera %s is in use now: the eyes look different "
              "to each camera. Calibrate your eyes again for this camera (Head & eyes page), or go back to camera "
              "%s (General page).") % (", ".join(keys), camera, keys[0])


def load_models(path, main_cam=None, cams=None):
    """-> (models, weights, info) of a saved calibration for the cameras there are now, or None. main_cam: the main
    camera's number now (its model becomes the main one, None); cams: the extra cameras now (their models kept,
    others left out: a camera that is gone; None = keep all). info["correction"]: the quick correction or None;
    info["clicks"]: the points learned from clicks ([] when none)."""
    import json
    try:
        with np.load(path) as z:
            info = json.loads(str(z["info"]))
            info["correction"] = ((z["correction|A"], z["correction|b"]) if "correction|A" in z.files else None)
            info["clicks"] = (list(zip(z["clicks|P"], z["clicks|T"])) if "clicks|P" in z.files else [])
            models, weights = {}, {}
            for key, mode, ridge in info["models"]:
                if key == "main" or (main_cam is not None and key == str(main_cam)):
                    cam = None
                elif cams is None or key in {str(c) for c in cams}:
                    cam = key
                else:
                    continue                    # (a camera that is not there now)
                m = GazeModel(ridge)
                base = "%s|%s" % (key, mode)
                m.w, m.mu, m.sd = z[base + "|w"], z[base + "|mu"], z[base + "|sd"]
                models.setdefault(cam, {})[mode] = m
                if "%s|weight" % key in z.files:
                    weights[cam] = float(z["%s|weight" % key])
    except (OSError, KeyError, ValueError, TypeError):
        return None
    return (models, weights, info) if models else None
