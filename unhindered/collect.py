"""unhindered --collect: guided recording of face data to improve the app offline.

A full-screen sequence of instructions (look at a dot with your eyes only, point your head at it,
open your mouth, ...). Press Space when you are in the asked state and hold it for a second.
Backspace = redo the previous step, Esc = stop (what was recorded so far is kept).

Every camera frame is recorded, tagged with the step on screen: the 478 face points, the 52
blendshape scores, MediaPipe's head matrix and our own head pose. No camera images are stored.
Saved to ~/.local/share/unhindered/sessions/<date-time>/ (meta.json + frames.npz), nowhere else.
"""
import json
import subprocess
import time

import numpy as np

from .config import CALIBRATION, load_calibration, load_config
from .system import data_dir

SESSIONS = data_dir() / "sessions"
POSTURE = None      # how you sit etc., from the app's posture prompt (cli --posture JSON); stored in meta
RECORD = True       # False: nothing is saved (minigames played without data collection: cli --no-record)
HOLD = 1.0                                          # seconds to hold the state after Space
BG, FG, MARK, OK, DIM = "#101418", "#e8e8e8", "#ffb000", "#40d070", "#4a5560"

# dots: corners, edge middles, centre (fractions of the screen; 0.03 = near the edge)
GRID = [(0.5, 0.5), (0.03, 0.03), (0.5, 0.03), (0.97, 0.03), (0.97, 0.5),
        (0.97, 0.97), (0.5, 0.97), (0.03, 0.97), (0.03, 0.5)]

# per dot: (kind, title, instruction). "eyes" kinds: head points at the centre cross.
PER_DOT = [
    ("eyes", "EYES ONLY", "Point your head at the small centre cross, look at the dot with your eyes. Mouth closed."),
    ("eyes_mouth", "EYES ONLY + MOUTH OPEN", "Same: head at the centre cross, eyes on the dot, open your mouth."),
    ("head", "HEAD AT THE DOT", "Point your head at the dot (as for the mouse) and look at it. Mouth closed."),
    ("head_mouth", "HEAD AT THE DOT + MOUTH OPEN", "Same: head and eyes at the dot, open your mouth."),
    ("head_eyes_centre", "HEAD AT THE DOT, EYES AT THE CENTRE",
     "Keep your head pointed at the dot, but look at the centre cross with your eyes. Mouth closed."),
]

# extra steps at the centre: other expressions and movements
EXTRAS = [
    ("neutral", "RELAXED", "Look at the dot, relaxed face, as you would sit normally."),
    ("clicks", "CLICK 3 TIMES", "Look at the dot, open and close your mouth 3 times like clicks, then press Space."),
    ("brows_up", "EYEBROWS UP", "Look at the dot and raise your eyebrows."),
    ("brows_down", "FROWN", "Look at the dot and frown (eyebrows down)."),
    ("wink_left", "WINK LEFT", "Close only your LEFT eye."),
    ("wink_right", "WINK RIGHT", "Close only your RIGHT eye."),
    ("eyes_closed", "EYES CLOSED", "Close both eyes, head still pointed at the dot. Press Space with them closed."),
    ("smile", "SMILE", "Look at the dot and smile."),
    ("pucker", "PUCKER", "Look at the dot and pucker your lips (kiss)."),
    ("tilt_left", "TILT LEFT", "Look at the dot and tilt your head to the left (ear towards shoulder)."),
    ("tilt_right", "TILT RIGHT", "Look at the dot and tilt your head to the right."),
    ("lean_in", "LEAN CLOSER", "Look at the dot and lean closer to the screen."),
    ("lean_back", "LEAN BACK", "Look at the dot and lean back."),
]
CLICK_CORNER = [("clicks", "CLICK 3 TIMES", "Point your head at the dot, open and close your mouth 3 times like clicks, then press Space.")]


def steps():
    out = []
    for dot in GRID:
        out += [dict(kind=k, title=t, text=x, dot=dot) for k, t, x in PER_DOT]
    out += [dict(kind=k, title=t, text=x, dot=(0.5, 0.5)) for k, t, x in EXTRAS]
    for dot in ((0.97, 0.97), (0.03, 0.97)):           # where the mouth click had trouble
        out += [dict(kind=k, title=t, text=x, dot=dot) for k, t, x in CLICK_CORNER]
    return out


def _git_rev(here):
    try:
        return subprocess.run(["git", "-C", str(here), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except OSError:
        return ""


def window(title, keynames, release=()):
    """Full-screen window; returns (overlay, keys, focus). Key presses are appended to keys as
    names, releases of the keys in release as "-name". keys only count while this window has the
    focus; if something takes it (Alt+Tab, a notification), it is taken back, and focus[0] is
    False until then (show "paused")."""
    from .overlay import Overlay
    ov = Overlay()
    ov.root.title(title)
    keys = []
    for k in keynames:
        ov.root.bind("<KeyPress-%s>" % k, lambda e, k=k: keys.append(k))
    for k in release:
        ov.root.bind("<KeyRelease-%s>" % k, lambda e, k=k: keys.append("-" + k))
    focus = [True]

    def lost(e):
        if e.widget is ov.root:
            focus[0] = False
            ov.root.after(300, lambda: (ov.root.lift(), ov.root.focus_force()))

    def got(e):
        if e.widget is ov.root:
            focus[0] = True
    ov.root.bind("<FocusOut>", lost)
    ov.root.bind("<FocusIn>", got)
    ov.root.focus_force()
    return ov, keys, focus



def finished(meta):
    """Did the recording run to its end? Cued recordings: every step done; games: at least one round, every round
    played to its end. Recordings that never noted it (the earliest research ones) count as not finished: only
    recordings known to be complete are learned from."""
    if meta.get("protocol") == "game":
        rounds = meta.get("rounds") or []
        return bool(rounds) and all(r.get("complete", "t_end" in r and not r.get("unfinished")) for r in rounds)
    if "completed_steps" not in meta:
        return False
    return meta["completed_steps"] >= len(meta.get("plan") or ())

class Recording:
    """Every camera frame (face points, blendshapes, head matrix, our pose, plus extra per-frame
    values), and meta.json; saved to SESSIONS/<date-time>/."""

    def __init__(self, here, note, screen, **meta):
        self.started = time.strftime("%Y%m%d-%H%M%S")
        self.out = SESSIONS / self.started
        self.meta = dict(started=self.started, note=note, screen=list(screen), git=_git_rev(here),
                         config=load_config(), calibration=load_calibration() if CALIBRATION.exists() else None,
                         blendshape_names=None, image_size=None, steps=[], events=[], posture=POSTURE, **meta)
        self.frames = dict(t=[], step=[], face=[], landmarks=[], blendshapes=[], matrix=[], pose=[], mouth=[])

    def add(self, tracker, pose, now, step, **extra):
        f, lm = self.frames, tracker.landmarks
        face = lm is not None
        if face and self.meta["blendshape_names"] is None and tracker.blendshapes:
            self.meta["blendshape_names"] = [b.category_name for b in tracker.blendshapes]
            self.meta["image_size"] = list(tracker.frame.shape[1::-1])
        f["t"].append(now)
        f["step"].append(step)
        f["face"].append(face)
        f["landmarks"].append(np.array([(p.x, p.y, p.z) for p in lm], np.float32) if face
                              else np.full((478, 3), np.nan, np.float32))
        f["blendshapes"].append(np.array([b.score for b in tracker.blendshapes], np.float32)
                                if face and tracker.blendshapes else np.full(52, np.nan, np.float32))
        f["matrix"].append(tracker.matrix.astype(np.float32) if face and tracker.matrix is not None
                           else np.full((4, 4), np.nan, np.float32))
        f["pose"].append(np.array([pose.yaw, pose.pitch, pose.roll, pose.x, pose.y, pose.z], np.float32)
                         if pose is not None else np.full(6, np.nan, np.float32))
        f["mouth"].append(tracker.mouth)
        for k, v in extra.items():
            f.setdefault(k, []).append(v)
        return face

    def save(self):
        if not RECORD:
            print("unhindered: not recorded (data collection off)")
            return
        self.out.mkdir(parents=True, exist_ok=True)
        self.meta["frames"] = len(self.frames["t"])
        self.meta["finished"] = time.strftime("%Y%m%d-%H%M%S")
        (self.out / "meta.json").write_text(json.dumps(self.meta, indent=1, default=float))
        np.savez_compressed(self.out / "frames.npz", **{k: np.asarray(v) for k, v in self.frames.items()})


def run(tracker, note, here):
    ov, keys, focus = window("unhindered data collection", ("space", "BackSpace", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    plan = steps()
    rec = Recording(here, note, (w, h), protocol="guided", hold_s=HOLD)
    meta, events = rec.meta, rec.meta["events"]         # events: (t, step, what)
    i, pressed_at = 0, None

    def draw(step, face, holding):
        c.delete("all")
        c.create_line(w / 2 - 14, h / 2, w / 2 + 14, h / 2, fill=DIM, width=2)    # centre cross
        c.create_line(w / 2, h / 2 - 14, w / 2, h / 2 + 14, fill=DIM, width=2)
        x, y = step["dot"][0] * w, step["dot"][1] * h
        col = OK if holding else MARK
        c.create_oval(x - 18, y - 18, x + 18, y + 18, outline=col, width=3)
        c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline="")
        ty = h * (0.22 if step["dot"][1] > 0.6 else 0.62)
        c.create_text(w / 2, ty, text="%d/%d  %s" % (i + 1, len(plan), step["title"]), fill=col,
                      font=("TkDefaultFont", 24, "bold"))
        c.create_text(w / 2, ty + 40, text=step["text"], fill=FG, font=("TkDefaultFont", 16),
                      width=w * 0.6, justify="center", anchor="n")
        hint = ("HOLD IT..." if holding else "Space = in that state now   Backspace = redo previous   Esc = stop")
        c.create_text(w / 2, ty + 120, text=hint, fill=OK if holding else DIM, font=("TkDefaultFont", 14))
        if not focus[0]:
            c.create_text(w / 2, ty + 200, text="PAUSED: this window lost the keyboard; click it to continue",
                          fill="#ff6060", font=("TkDefaultFont", 16, "bold"))
        if not face:
            c.create_text(w / 2, ty + 160, text="no face: is the camera uncovered?", fill="#ff6060",
                          font=("TkDefaultFont", 16, "bold"))
        ov.root.update()

    events.append((time.monotonic(), 0, "shown"))
    try:
        while i < len(plan):
            pose = tracker.read()
            now = time.monotonic()
            face = rec.add(tracker, pose, now, i)

            k = keys.pop(0) if keys else None
            if k == "Escape":
                events.append((now, i, "stopped"))
                break
            if pressed_at is None and k == "space":
                pressed_at = now
                events.append((now, i, "space"))
            elif k == "BackSpace" and i > 0:
                pressed_at = None
                if meta["steps"]:
                    meta["steps"][-1]["redone"] = True
                events.append((now, i - 1, "redo"))
                i -= 1
                events.append((now, i, "shown"))
            if pressed_at is not None and now - pressed_at >= HOLD:
                s = plan[i]
                meta["steps"].append(dict(index=i, kind=s["kind"], dot_px=[s["dot"][0] * w, s["dot"][1] * h],
                                          t_space=pressed_at, t_end=now))
                events.append((now, i, "done"))
                pressed_at = None
                i += 1
                if i < len(plan):
                    events.append((now, i, "shown"))
            if i < len(plan):
                draw(plan[i], face, pressed_at is not None)
    finally:
        ov.close()
        meta["completed_steps"] = i
        rec.save()
    print("unhindered: recorded %d of %d steps, %d frames -> %s" % (i, len(plan), len(rec.frames["t"]), rec.out))
    return rec.out
