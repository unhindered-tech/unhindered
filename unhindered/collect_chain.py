"""unhindered --collect chain: head, eyes, head, eyes, ... without pressing keys.

1. Head setup: point your head at 5 dots; each one registers when your head has been still on it
   for a moment.
2. Per trial:
   a. HEAD: move the blue circle (your head) into the blue ring and keep it there for 1 s,
   b. EYES: the circle hides; keep your head there and look at the red dot with your eyes. It
      registers once your eyes have jumped and then stayed still for 1 s (measured from the eye
      blendshapes; see EYE_STILL).
   If the eyes do not register within 12 s, Space skips that dot.
Esc = stop (what was recorded is kept). No mouse movement, no images stored.

Recorded like --collect split: per frame "target" [eye x, y, head x, y] (NaN when not shown),
"cursor" (the circle) and "use": 1 = eyes on the red dot (the registered 1 s), 3 = head (and
presumably eyes) on the ring (the registered 1 s), 0 = otherwise.
"""
import math
import time

import numpy as np

from .collect import Recording, window
from .collect_split import pairs
from .config import load_calibration, load_config
from .games import HeadCursor
from .gazetest import features

FG, DIM, HEAD, EYE, OK, MARK, BAD = "#e8e8e8", "#4a5560", "#4a90ff", "#ff4040", "#40d070", "#ffb000", "#ff6060"
TRIALS = 25
RING = 60               # head target ring radius, px
DWELL = 1.0             # seconds to hold a head or eye position
HEAD_STILL = 0.5        # setup: head counts as still when yaw and pitch stay within this range (degrees)
# eyes count as still when, over 1 s, each eye term (left/right, left/right, up/down) stays within
# this range (10th..90th percentile, so a blink does not count). Measured on the guided session:
# 89% of real 1 s fixations pass, none of 24 windows with an eye jump in them.
EYE_STILL = (0.12, 0.12, 0.15)
EYE_JUMP = 0.1          # ... and that second differs this much from where the eyes were when the dot came
EYE_ANY = 6.0           # after this many seconds the jump is no longer required
SKIP_AFTER = 12.0       # Space may skip an eye dot after this long
REPEAT_GAP = 0.35


def run(tracker, note, here):
    cfg, cal = load_config(), load_calibration()
    ov, keys, focus = window("unhindered data collection (chain)", ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    rec = Recording(here, note, (w, h), protocol="chain", ring_px=RING, dwell_s=DWELL,
                    eye_compensate=cfg["eye_compensate"], eye_pitch_gain=cfg["eye_pitch_gain"])
    meta, events = rec.meta, rec.meta["events"]
    head = HeadCursor(w, h, cfg, cal)
    trials = pairs(w, h, TRIALS)
    meta["trials"] = trials
    stage, trial = "setup", 0                       # setup, head, eyes, done
    hist = []                                       # (t, values) of the current stage's still-check
    t_stage = time.monotonic()
    eye_start = None                                # eye terms when the red dot appeared
    setup_prev = None                               # head angles at the previous setup dot
    last_tap, msg, msg_until, flash_until = 0.0, "", 0.0, 0.0
    t_prev = time.monotonic()

    def still(now, vals, limit):
        """True once vals stayed within limit for DWELL seconds."""
        hist.append((now, vals))
        while hist and now - hist[0][0] > DWELL:
            hist.pop(0)
        if now - t_stage < DWELL or hist[-1][0] - hist[0][0] < DWELL * 0.9:
            return False
        a = np.array([v for _, v in hist])
        return bool((np.percentile(a, 90, 0) - np.percentile(a, 10, 0) <= limit).all())

    def next_stage(name, now):
        nonlocal stage, t_stage, eye_start
        stage, t_stage, eye_start = name, now, None
        hist.clear()

    try:
        while stage != "done":
            pose = tracker.read()
            now = time.monotonic()
            dt, t_prev = max(now - t_prev, 1e-3), now
            cur = head(pose, tracker, dt)
            tap = False
            while keys:
                k = keys.pop(0)
                if k == "Escape":
                    raise KeyboardInterrupt
                if k == "space":
                    tap = tap or now - last_tap > REPEAT_GAP
                    last_tap = now
            eyes = None
            if pose is not None and tracker.blendshapes:
                eyes = features(pose.yaw, pose.pitch, {b.category_name: b.score for b in tracker.blendshapes})[2:]
            head_t, eye_t = trials[trial] if stage in ("head", "eyes") else (None, None)
            use, done_window = 0, None

            if stage == "setup" and pose is not None and head.sampling is None:
                ang = head.angles(pose, tracker)
                moved = setup_prev is None or math.dist(ang, setup_prev) > 2.0
                if moved and still(now, ang, HEAD_STILL):
                    setup_prev = ang
                    meta["steps"].append(dict(kind="headcal", t=now, head_px=head.points[len(head.cal)]))
                    head.setup(pose, tracker, now, True)        # samples the next 0.5 s
                    hist.clear()
                    t_stage = now
            elif stage == "setup":
                if head.setup(pose, tracker, now, False):
                    meta["head_fit"] = head.fit.tolist()
                    next_stage("head", now)
            elif stage == "head":
                if cur and math.dist(cur, head_t) <= RING:
                    if still(now, (0.0,), 1.0):                 # only time in the ring counts
                        done_window = "head"
                else:
                    hist.clear()
            elif stage == "eyes" and eyes is not None:
                if eye_start is None:
                    eye_start = [eyes]
                elif len(eye_start) < 3:
                    eye_start.append(eyes)              # where the eyes were: first 3 frames
                if still(now, eyes, np.array(EYE_STILL)):
                    held = np.median([v for _, v in hist], 0)
                    if (np.abs(held - np.median(eye_start, 0)).max() >= EYE_JUMP
                            or now - t_stage > EYE_ANY):
                        done_window = "eyes"
                if tap and now - t_stage > SKIP_AFTER:
                    meta["steps"].append(dict(kind="eyes_skipped", trial=trial, t=now, head_px=head_t, eye_px=eye_t))
                    events.append((now, "eyes %d" % trial, "skip"))
                    trial += 1
                    next_stage("head" if trial < len(trials) else "done", now)
            if done_window:
                t0 = hist[0][0]
                meta["steps"].append(dict(kind=done_window, trial=trial, t_start=t0, t_end=now,
                                          head_px=head_t, eye_px=eye_t))
                # label the registered second (frames already recorded) and this frame
                use = 3 if done_window == "head" else 1
                k = np.where(np.array(rec.frames["t"]) >= t0)[0]
                for i in k:
                    rec.frames["use"][i] = use
                flash_until = now + 0.35
                if done_window == "head":
                    next_stage("eyes", now)
                else:
                    trial += 1
                    next_stage("head" if trial < len(trials) else "done", now)
            if done_window:                         # this frame still belongs to the registered window
                target = [*eye_t, *head_t] if done_window == "eyes" else [math.nan, math.nan, *head_t]
            else:
                if stage in ("head", "eyes"):
                    head_t, eye_t = trials[trial]
                target = ([*eye_t, *head_t] if stage == "eyes" else
                          [math.nan, math.nan, *head_t] if stage == "head" else [math.nan] * 4)
            face = rec.add(tracker, pose, now, stage, target=target, use=use,
                           cursor=list(cur) if cur else [math.nan] * 2)
            if stage == "done":
                break

            c.delete("all")
            flash = now < flash_until
            if stage == "setup":
                x, y = head.points[len(head.cal)]
                col = OK if head.sampling is not None else MARK
                c.create_oval(x - 18, y - 18, x + 18, y + 18, outline=col, width=3)
                c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline="")
                title = "HEAD SETUP %d/5" % (len(head.cal) + 1)
                text = "Point your head (and eyes) at the dot and hold still. It goes on by itself."
                ty = h * 0.30
            else:
                hx, hy = head_t
                c.create_oval(hx - RING, hy - RING, hx + RING, hy + RING,
                              outline=OK if flash else HEAD, width=3)
                prog = 0.0
                if hist and stage == "head":
                    prog = min((now - hist[0][0]) / DWELL, 1.0)
                if stage == "head":
                    if prog > 0:
                        c.create_arc(hx - RING - 8, hy - RING - 8, hx + RING + 8, hy + RING + 8,
                                     start=90, extent=-359.9 * prog, style="arc", outline=OK, width=4)
                    if cur:
                        c.create_oval(cur[0] - 14, cur[1] - 14, cur[0] + 14, cur[1] + 14, fill=HEAD, outline="")
                    title = "%d/%d  HEAD: blue circle into the ring, hold it there" % (trial + 1, len(trials))
                    text = "Look at the circle too."
                else:
                    ex, ey = eye_t
                    c.create_oval(ex - 9, ey - 9, ex + 9, ey + 9, fill=EYE, outline="")
                    title = "%d/%d  EYES on the red dot, head stays" % (trial + 1, len(trials))
                    text = "Keep your head where it is, look at the red dot and keep looking."
                    if now - t_stage > SKIP_AFTER:
                        text += "  (Not registering? Space = skip this one.)"
                ty = 34
            c.create_text(w / 2, ty, text=title, fill=OK if flash else FG, font=("TkDefaultFont", 20, "bold"))
            c.create_text(w / 2, ty + 30, text=text, fill=FG, font=("TkDefaultFont", 13))
            msgs = [msg] if now < msg_until else []
            if not face:
                msgs.append("no face: is the camera uncovered?")
            if not focus[0]:
                msgs.append("PAUSED: this window lost the keyboard; click it")
            for j, s in enumerate(msgs):
                c.create_text(w / 2, h - 40 - 30 * j, text=s, fill=BAD, font=("TkDefaultFont", 15, "bold"))
            c.create_text(w - 10, h - 10, text="Esc = stop", fill=DIM, anchor="se", font=("TkDefaultFont", 10))
            ov.root.update()
    except KeyboardInterrupt:
        events.append((time.monotonic(), stage, "stopped"))
    finally:
        ov.close()
        meta["finished_stage"] = stage
        meta["completed_trials"] = trial
        rec.save()
    print("unhindered: recorded %d of %d trials, %d frames -> %s" % (trial, len(trials), len(rec.frames["t"]), rec.out))
    return rec.out
