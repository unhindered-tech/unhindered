"""Calibration as steps, without any window: feed() the raw head values of every frame, confirm() when
the user says "now" (End, Space, a click). Used by the full-screen Tk version (cli --calibrate) and
the app's own Qt window (ui/calibrate.py), so both measure and check the same way.

Steps (7): centre, left, right, top, bottom edge: each with the mouth closed, then wide open (mouth
openness and the head movement opening causes, per head position); 6: far reach left/right/up/down
(games mode: as far as you can while still seeing the screen); 7: tilt left/right while looking at
the centre (tilting also turns the head a little).
"""
import time

from .i18n import tr

EDGES = [("centre", "the CENTRE of the screen"), ("left", "the LEFT edge"), ("right", "the RIGHT edge"),
         ("up", "the TOP edge"), ("down", "the BOTTOM edge")]          # (texts translated where shown)
REACH = [("left", "LEFT"), ("right", "RIGHT"), ("up", "UP"), ("down", "DOWN")]
TILTS = [("left", "LEFT"), ("right", "RIGHT")]
SIDE_WORDS = ("the CENTRE of the screen", "the LEFT edge", "the RIGHT edge", "the TOP edge", "the BOTTOM edge", "LEFT",
              "RIGHT", "UP", "DOWN")      # shown through tr() (listed here for i18n's text check)
SMALL_SIDE, LOPSIDED = 6.0, 4.0   # a side under 6 deg while the other is 4x larger: warn once, a 2nd confirm keeps it
MIN_SIDE = 1.0                  # degrees: a side confirmed with "as far as I can" counts at least this much
AVG_S = 0.5                     # seconds averaged before a confirm: one frame is noisy. By time, not by
                                # frame count: at 10 fps 15 frames reached back into the previous mark


class Calibration:
    def __init__(self):
        self.got = {}
        self.phase, self.i, self.mouth_step = "edges", 0, False
        self.recent, self.recent_eye = [], []    # (yaw, pitch, mouth, roll), eye_v of the last AVG_S
        self.times, self.eye_times = [], []
        self.msg = ""                             # what was wrong with the last confirm
        self.odd_ok = None                        # (step, degrees) of a very small side already warned about once
        self.face = False
        self.done = False

    def feed(self, yaw, pitch, mouth, roll, eye_v=None, t=None):
        """Raw head values of one frame (None: no face); t = its time (default: now)."""
        t = time.monotonic() if t is None else t
        self.face = yaw is not None
        if self.face:
            self.recent.append((yaw, pitch, mouth, roll))
            self.times.append(t)
            if eye_v is not None:
                self.recent_eye.append(eye_v)
                self.eye_times.append(t)
        keep = lambda ts: next((i for i, x in enumerate(ts) if t - x <= AVG_S), len(ts))
        k = keep(self.times)
        self.recent, self.times = self.recent[k:], self.times[k:]
        k = keep(self.eye_times)
        self.recent_eye, self.eye_times = self.recent_eye[k:], self.eye_times[k:]

    def mouth_now(self):
        return self.recent[-1][2] if self.recent else 0.0

    def screen(self):
        """(where the mark is, title, lines of text) for the current step."""
        if self.phase == "edges":
            name, text = EDGES[self.i]
            if self.mouth_step:
                return name, tr("Calibration %d/7: OPEN your mouth wide") % (self.i + 1), [
                    tr("Keep pointing your head at the mark and open your mouth wide."), tr("Then confirm.")]
            return name, tr("Calibration %d/7: look at %s, mouth closed") % (self.i + 1, tr(text)), [
                tr("Point your head (not just your eyes) at the mark."), tr("Then confirm.")]
        if self.phase == "reach":
            name, word = REACH[self.i]
            word = tr(word)
            return name, tr("Calibration 6/7: turn as far %s as you can") % word, [
                tr("Turn your head %s as far as you can while you can still see the screen") % word.lower(),
                tr("(your eyes may look back at it). Mouth closed. Then confirm."), tr("This is extra range for games mode.")]
        name, word = TILTS[self.i]
        word = tr(word)
        return "centre", tr("Calibration 7/7: TILT your head to the %s") % word, [
            tr("Keep looking at the mark, tilt your ear towards your %s shoulder.") % word.lower(), tr("Then confirm.")]

    def confirm(self):
        """The user says "now". Returns a line for the log (or None when nothing happened)."""
        if self.done or not self.face or not self.recent:
            self.msg = tr("no face: is the camera uncovered?") if not self.face else ""
            return None
        yaw, pitch, jaw, roll = (sum(v) / len(self.recent) for v in zip(*self.recent))
        got = self.got
        if self.phase == "edges":
            name = EDGES[self.i][0]
            if not self.mouth_step:
                if name == "centre":
                    got["centre_yaw"], got["centre_pitch"], got["centre_roll"] = yaw, pitch, roll
                    if self.recent_eye:
                        got["eye_look_centre"] = sum(self.recent_eye) / len(self.recent_eye)
                else:
                    d = (yaw - got["centre_yaw"]) if name in ("left", "right") else (pitch - got["centre_pitch"])
                    if (d > 3) != (name in ("right", "up")) or abs(d) <= 3:
                        self.msg = tr("only %+.0f degrees: turn your head further") % d
                        return None
                    other = got.get({"right": "left", "left": "right", "up": "down", "down": "up"}[name])
                    if (other is not None and abs(d) < SMALL_SIDE and abs(other) > LOPSIDED * abs(d)
                            and not (self.odd_ok and self.odd_ok[0] == self.i and abs(self.odd_ok[1] - d) <= 1.5)):
                        # seen in a real calibration: right 3.4 deg after left 26 (an earlier one: 18).
                        # The second confirm keeps it when the head is about where it was (a compare of rounded
                        # degrees would ask again for every 0.1 deg wobble)
                        self.odd_ok = (self.i, d)
                        self.msg = tr("only %+.0f degrees, the other side was %+.0f: is this really the edge? Turn "
                                      "further, or confirm again to keep it.") % (d, other)
                        return None
                    got[name] = d
                self.closed = (jaw, yaw, pitch)
                self.mouth_step, self.msg = True, ""
                return "%s: %+.1f° / %+.1f°" % (name, yaw, pitch)
            if jaw - self.closed[0] < 0.15:
                self.msg = tr("mouth barely opened (%.2f): open wider") % (jaw - self.closed[0])
                return None
            got["mouth_closed_" + name], got["mouth_open_" + name] = self.closed[0], jaw
            got["mouth_dyaw_" + name], got["mouth_dpitch_" + name] = yaw - self.closed[1], pitch - self.closed[2]
            self.mouth_step, self.msg = False, ""
            self.i += 1
            if self.i == len(EDGES):
                self.phase, self.i = "reach", 0
            return "%s: mouth %.2f closed, %.2f open; opening moved your head %+.1f° sideways, %+.1f° up" % (
                name, self.closed[0], jaw, yaw - self.closed[1], pitch - self.closed[2])
        if self.phase == "reach":
            name = REACH[self.i][0]
            d = (yaw - got["centre_yaw"]) if name in ("left", "right") else (pitch - got["centre_pitch"])
            if (d > 0) != (name in ("right", "up")) or abs(d) < abs(got[name]):
                self.msg = tr("%+.0f degrees: less than the screen edge (%+.0f), turn further") % (d, got[name])
                return None
            got["reach_" + name] = d
            self.msg = ""
            self.i += 1
            if self.i == len(REACH):
                self.phase, self.i = "tilt", 0
            return "far %s: %+.1f° (screen edge %+.1f°)" % (name, d, got[name])
        name = TILTS[self.i][0]
        r = roll - got["centre_roll"]
        if (r < -6) != (name == "left") or abs(r) <= 6:
            self.msg = tr("only %+.0f degrees: tilt further") % r
            return None
        got["tilt_%s_roll" % name] = r
        got["tilt_%s_dyaw" % name] = yaw - got["centre_yaw"]
        got["tilt_%s_dpitch" % name] = pitch - got["centre_pitch"]
        self.msg = ""
        self.i += 1
        if self.i == len(TILTS):
            self.done = True
        return "tilt %s %.0f°: your view moved %+.1f° sideways, %+.1f° up" % (
            name, r, yaw - got["centre_yaw"], pitch - got["centre_pitch"])

    def skip(self):
        """"This is as far as I can" (for a person who cannot turn far to one side): before, a side under 3 degrees
        (6 for a tilt) could not be confirmed and calibration got stuck.
        Edges: takes what you reach (at least MIN_SIDE towards that side) and goes on with the mouth step there;
        far reach: the screen edge; tilt: no tilt correction. Afterwards the screen centre can be put in the
        middle of your range (config.effective_cal, profile centre_mode)."""
        if self.done or not self.face or not self.recent:
            self.msg = tr("no face: is the camera uncovered?") if not self.face else ""
            return None
        yaw, pitch, jaw, roll = (sum(v) / len(self.recent) for v in zip(*self.recent))
        got = self.got
        self.msg = ""
        if self.phase == "edges" and not self.mouth_step:
            name = EDGES[self.i][0]
            if name == "centre":
                return self.confirm()
            d = (yaw - got["centre_yaw"]) if name in ("left", "right") else (pitch - got["centre_pitch"])
            sign = 1 if name in ("right", "up") else -1
            got[name] = sign * max(sign * d, MIN_SIDE)
            got.setdefault("limited", []).append(name)
            self.closed = (jaw, yaw, pitch)
            self.mouth_step = True
            return "%s: as far as you can, %+.1f°" % (name, got[name])
        if self.phase == "edges":
            return self.confirm()               # the mouth step has its own check
        if self.phase == "reach":
            name = REACH[self.i][0]
            got["reach_" + name] = got[name]
            self.i += 1
            if self.i == len(REACH):
                self.phase, self.i = "tilt", 0
            return "far %s: as far as you can (= the screen edge)" % name
        self.done = True                        # tilt: skipped, no tilt correction
        for k in [k for k in got if k.startswith("tilt_")]:
            del got[k]
        return "tilt: skipped (no tilt correction)"

    def result(self, old):
        """The calibration to save: what was measured + what was learned from clicks before."""
        from .mouthcal import CLICK_KEYS
        got = {k: v for k, v in self.got.items() if k != "limited"}
        got.update({k: old[k] for k in CLICK_KEYS if old.get(k) is not None})
        return got


class HoldStill:
    """Confirming hands-free: a step confirms itself when the head (and mouth) is held still for HOLD_S after it
    moved there (head angles MOVE_DEG, or the mouth MOVE_MOUTH, away from where the step began; the first step needs
    no move), and the step has been shown at least MIN_STEP_S (time to read it). A step that a confirm could not take
    (e.g. a side too small) is taken as "as far as I can" after holding still HOLD_S more. Keys and clicks still
    work alongside."""
    HOLD_S = 2.0
    MIN_STEP_S = 2.5
    MOVE_DEG, MOVE_MOUTH = 2.5, 0.25
    STILL_DEG, STILL_MOUTH = 0.8, 0.08      # still = within this of where it settled (a head held still: ~0.1 deg)

    def __init__(self):
        self.key = None

    def _reset(self, key, t):
        self.key, self.start, self.begin, self.anchor, self.since, self.tried = key, t, None, None, t, False
        self.moved = False

    def __call__(self, key, t, values, first=False):
        """key: the current step; values: (yaw, pitch, mouth, roll) of this frame or None. -> "confirm", "skip" or
        None."""
        if key != self.key:
            self._reset(key, t)
        if values is None:
            self.anchor, self.since = None, t
            return None
        if self.begin is None:
            self.begin = values
        a = self.anchor
        if a is None or max(abs(values[k] - a[k]) for k in (0, 1, 3)) > self.STILL_DEG \
                or abs(values[2] - a[2]) > self.STILL_MOUTH:
            self.anchor, self.since = values, t     # (moved: stillness starts again here)
            return None
        moved = self.moved = first or max(abs(a[k] - self.begin[k]) for k in (0, 1, 3)) >= self.MOVE_DEG \
            or abs(a[2] - self.begin[2]) >= self.MOVE_MOUTH
        if t - self.start < self.MIN_STEP_S or t - self.since < self.HOLD_S or not moved:
            return None
        self.since = t                      # (the next one needs a new HOLD_S of stillness)
        if not self.tried:
            self.tried = True
            return "confirm"
        return "skip"

    def progress(self, t):
        """0..1: how far the current hold is (for a ring around the mark)."""
        if self.key is None or t - self.start < self.MIN_STEP_S or self.anchor is None or not self.moved:
            return 0.0
        return min(1.0, (t - self.since) / self.HOLD_S)
