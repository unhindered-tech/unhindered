"""Gestures that are not built yet, shown live on the Test page when asked (a checkbox there shows every candidate
gesture that could possibly be supported, including the ones not implemented).
Raw measurements only (no thresholds fitted to the person, no rules): 0 = nothing, 1 = strong. Which of these work for
a face is measured from the "Try new expressions" recording (ui/facerec.py TRY) before any becomes a real gesture.
"""
import time

# name -> (shown as, raw value from MediaPipe's blendshapes {name: score}); "Left" = the person's left, as for winks
BLEND = {
    "Mouth_O": ("O mouth", lambda b: b["mouthFunnel"] * 2),
    "Jaw_Left": ("Jaw to the left", lambda b: b["jawLeft"] * 3),
    "Jaw_Right": ("Jaw to the right", lambda b: b["jawRight"] * 3),
    "Eyes_Wide": ("Wide eyes", lambda b: (b["eyeWideLeft"] + b["eyeWideRight"]) / 2 * 3),
    "Smile_Left": ("Half smile: left", lambda b: max(b["mouthSmileLeft"] - b["mouthSmileRight"], 0.0) * 2),
    "Smile_Right": ("Half smile: right", lambda b: max(b["mouthSmileRight"] - b["mouthSmileLeft"], 0.0) * 2),
    "Squint": ("Squint", lambda b: min(b["eyeSquintLeft"], b["eyeSquintRight"])),
    "Eyes_Closed": ("Both eyes closed", lambda b: min(b["eyeBlinkLeft"], b["eyeBlinkRight"])),
    "Lips_Pressed": ("Lips pressed", lambda b: (b["mouthPressLeft"] + b["mouthPressRight"]) / 2),
    "Nose_Wrinkle": ("Nose wrinkle", lambda b: (b["noseSneerLeft"] + b["noseSneerRight"]) / 2 * 3),
    "Jaw_Forward": ("Jaw forward", lambda b: b["jawForward"] * 3),
    "Cheek_Puff": ("Puffed cheeks (MediaPipe)", lambda b: b["cheekPuff"] * 3),
    "Sad_Mouth": ("Mouth corners down", lambda b: (b["mouthFrownLeft"] + b["mouthFrownRight"]) / 2 * 2),
    "Grimace": ("Grimace (mouth stretched)", lambda b: (b["mouthStretchLeft"] + b["mouthStretchRight"]) / 2 * 2),
}


def blend_values(blend):
    """{name: (shown as, value 0..1)} from raw blendshapes (missing names: 0)."""
    b = _Default(blend)
    return {n: (shown, min(max(float(f(b)), 0.0), 1.0)) for n, (shown, f) in BLEND.items()}


class _Default(dict):
    def __missing__(self, key):
        return 0.0


class NodShake:
    """Nod (yes) / shake (no) from the head angles of the last WINDOW_S: at least TURNS direction changes of at least
    STEP_DEG each, on one axis much more than on the other."""
    # tuned on recordings (offline tuning): all 4 cued nods/shakes of the try-out found; alone in 34 min of
    # everyday recordings 0 nods, 0.09 shakes/min (all in games, 0 outside); was 2 deg / 2 turns: 0.5 and 3.1 per minute
    WINDOW_S, STEP_DEG, TURNS = 1.5, 4.0, 3

    def __init__(self):
        self.hist = []

    def __call__(self, yaw, pitch, now=None):
        now = time.monotonic() if now is None else now
        if yaw is None:
            self.hist = []
            return 0.0, 0.0
        self.hist = [h for h in self.hist if now - h[0] <= self.WINDOW_S] + [(now, yaw, pitch)]
        return self._turns(2, 1), self._turns(1, 2)        # nod: pitch, shake: yaw

    def _turns(self, axis, other):
        v = [h[axis] for h in self.hist]
        o = [h[other] for h in self.hist]
        if len(v) < 6 or max(o) - min(o) > getattr(self, "ratio", 0.7) * (max(v) - min(v)):
            return 0.0
        turns, ext, direction = 0, v[0], 0
        for x in v[1:]:
            if direction >= 0 and x < ext - self.STEP_DEG:
                turns, direction, ext = turns + (direction > 0), -1, x
            elif direction <= 0 and x > ext + self.STEP_DEG:
                turns, direction, ext = turns + (direction < 0), 1, x
            elif (direction > 0 and x > ext) or (direction < 0 and x < ext):
                ext = x                         # (before the first move the start stays the reference)
        return min(turns / self.TURNS, 1.0)


class Flick:
    """A quick head flick: within WINDOW_S the head turns at least
    MIN_DEG away on one axis and comes back to within BACK_DEG of where it started. -> name of the direction or None.
    (Head flicks are relative: the direction is where the head went, left/right = yaw, up/down = pitch.)"""
    WINDOW_S, MIN_DEG, BACK_DEG = 0.7, 6.0, 2.5
    QUIET_S = 0.35              # a flick counts only if no new swing follows this soon (else: part of a nod / shake)

    def __init__(self):
        self.hist = []
        self.pending = None                     # (name, time found, yaw, pitch where it came back)

    def __call__(self, yaw, pitch, now=None):
        now = time.monotonic() if now is None else now
        if yaw is None:
            self.hist, self.pending = [], None
            return None
        if self.pending is not None:
            name, t0, y0, p0 = self.pending
            if max(abs(yaw - y0), abs(pitch - p0)) >= self.MIN_DEG:
                self.pending = None             # swung out again: a nod or shake, not a flick
            elif now - t0 >= self.QUIET_S:
                self.pending = None
                self.hist = [(now, yaw, pitch)]
                return name
            return None
        self.hist = [h for h in self.hist if now - h[0] <= self.WINDOW_S] + [(now, yaw, pitch)]
        if len(self.hist) < 4:
            return None
        t0, y0, p0 = self.hist[0]
        if abs(yaw - y0) > self.BACK_DEG or abs(pitch - p0) > self.BACK_DEG:
            return None                         # not back where it started (yet)
        dy = max((h[1] - y0 for h in self.hist), key=abs)
        dp = max((h[2] - p0 for h in self.hist), key=abs)
        if max(abs(dy), abs(dp)) < self.MIN_DEG:
            return None
        self.hist = [self.hist[-1]]             # one flick = one event
        name = ("Flick_Right" if dy > 0 else "Flick_Left") if abs(dy) >= abs(dp) else ("Flick_Up" if dp > 0 else "Flick_Down")
        self.pending = (name, now, yaw, pitch)   # confirmed when no new swing follows within QUIET_S
        return None
