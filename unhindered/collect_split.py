"""unhindered --collect split: head and eyes on different targets.

1. Head setup: point your head at 5 dots, tap Space at each (sets up the blue circle).
2. Per trial:
   a. put the blue circle (your head) in the blue ring, tap Space. The circle then hides; keep
      your head still from here (some drift is fine, it is recorded),
   b. look at the red dot with your eyes, mouth closed, tap Space (keep still half a second),
   c. same with your mouth open, tap Space.
Esc = stop (what was recorded is kept). No mouse movement, no images stored.

Recorded like --collect, plus per frame: "target" [eye x, y, head x, y] (NaN when not shown),
"cursor" (the blue circle) and "use": 1 = eyes on the red dot, mouth closed (the half second after
the tap), 2 = the same with the mouth open, 0 = otherwise.
"""
import math
import random
import time

import numpy as np

from .collect import Recording, window
from .filters import OneEuro

FG, DIM, HEAD, EYE, OK, MARK = "#e8e8e8", "#4a5560", "#4a90ff", "#ff4040", "#40d070", "#ffb000"
SAMPLE = 0.5            # seconds recorded after a tap (keep still that long)
TRIALS = 15
REPEAT_GAP = 0.35       # a held Space repeats; presses closer together than this are one tap
RING = 45               # head target ring radius, px


def pairs(w, h, n):
    rnd = lambda: (random.uniform(0.07, 0.93) * w, random.uniform(0.07, 0.93) * h)
    out = []
    while len(out) < n:
        a, b = rnd(), rnd()
        if math.dist(a, b) > 0.25 * w:
            out.append((a, b))                      # (head target, eye target)
    return out


def run(tracker, note, here):
    ov, keys, focus = window("unhindered data collection (split)", ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    rec = Recording(here, note, (w, h), protocol="split", sample_s=SAMPLE, ring_px=RING)
    meta, events = rec.meta, rec.meta["events"]
    m = 0.06
    setup = [(fx * w, fy * h) for fx, fy in ((0.5, 0.5), (m, 0.5), (1 - m, 0.5), (0.5, m), (0.5, 1 - m))]
    trials = pairs(w, h, TRIALS)
    meta["trials"] = trials
    calp, head_fit = [], None
    filt = [OneEuro(0.6, 0.01), OneEuro(0.6, 0.01)]
    stage = "setup"                                 # setup, head, eyes, mouth, done
    trial = 0
    sampling, buf, last_tap = None, [], 0.0
    msg, msg_until = "", 0.0
    t_prev = time.monotonic()
    try:
        while stage != "done":
            pose = tracker.read()
            now = time.monotonic()
            dt, t_prev = max(now - t_prev, 1e-3), now
            cur = None
            if pose is not None and head_fit is not None:
                p = np.array([pose.yaw, pose.pitch, 1.0]) @ head_fit
                cur = (min(max(filt[0](p[0], dt), 0), w - 1), min(max(filt[1](p[1], dt), 0), h - 1))
            tap = False
            while keys:
                k = keys.pop(0)
                if k == "Escape":
                    raise KeyboardInterrupt
                if k == "space":
                    tap = tap or now - last_tap > REPEAT_GAP
                    last_tap = now
            if tap:
                events.append((now, "%s %d" % (stage, trial), "tap"))
            head_t, eye_t = (trials[trial] if stage in ("head", "eyes", "mouth") else (None, None))

            if tap and sampling is None:
                if stage in ("setup", "eyes", "mouth") and pose is not None:
                    sampling, buf = now, []
                elif stage == "head" and cur:
                    if math.dist(cur, head_t) <= RING:
                        meta["steps"].append(dict(kind="head", trial=trial, t=now, head_px=head_t,
                                                  pose=[pose.yaw, pose.pitch], cursor=list(cur)))
                        stage = "eyes"
                    else:
                        msg, msg_until = "the blue circle is not in the ring yet", now + 1.5
            use = 0
            if sampling is not None:
                if pose is not None:
                    buf.append((pose.yaw, pose.pitch))
                use = {"eyes": 1, "mouth": 2}.get(stage, 0)
                if now - sampling >= SAMPLE:
                    if stage == "setup" and buf:
                        calp.append((*np.mean(buf, 0), *setup[len(calp)]))
                        meta["steps"].append(dict(kind="headcal", t_start=sampling, t_end=now,
                                                  head_px=setup[len(calp) - 1]))
                        if len(calp) == len(setup):
                            a = np.array(calp)
                            head_fit = np.linalg.lstsq(np.c_[a[:, :2], np.ones(len(a))], a[:, 2:], rcond=None)[0]
                            meta["head_fit"] = head_fit.tolist()
                            stage = "head"
                    elif stage in ("eyes", "mouth"):
                        meta["steps"].append(dict(kind=stage, trial=trial, t_start=sampling, t_end=now,
                                                  head_px=head_t, eye_px=eye_t))
                        if stage == "eyes":
                            stage = "mouth"
                        else:
                            trial += 1
                            stage = "head" if trial < len(trials) else "done"
                    sampling = None
            if stage in ("head", "eyes", "mouth"):          # the stage may have changed above
                head_t, eye_t = trials[trial]
            target = [*eye_t, *head_t] if stage in ("eyes", "mouth") else \
                [math.nan, math.nan, *head_t] if stage == "head" else [math.nan] * 4
            face = rec.add(tracker, pose, now, stage, target=target, use=use,
                           cursor=list(cur) if cur else [math.nan] * 2)
            if stage == "done":
                break

            c.delete("all")
            col = OK if sampling is not None else FG
            if stage == "setup":
                x, y = setup[len(calp)]
                dc = OK if sampling is not None else MARK
                c.create_oval(x - 18, y - 18, x + 18, y + 18, outline=dc, width=3)
                c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=dc, outline="")
                title = "HEAD SETUP %d/5" % (len(calp) + 1)
                text = "Point your head (and eyes) at the dot and tap Space. Keep still for a moment."
                ty = h * 0.30
            else:
                hx, hy = head_t
                c.create_oval(hx - RING, hy - RING, hx + RING, hy + RING, outline=HEAD, width=3)
                if stage == "head":
                    if cur:
                        c.create_oval(cur[0] - 14, cur[1] - 14, cur[0] + 14, cur[1] + 14, fill=HEAD, outline="")
                    title = "%d/%d  HEAD: blue circle into the ring" % (trial + 1, len(trials))
                    text = "Move the blue circle into the blue ring with your head, then tap Space."
                else:
                    ex, ey = eye_t
                    dc = OK if sampling is not None else EYE
                    c.create_oval(ex - 9, ey - 9, ex + 9, ey + 9, fill=dc, outline="")
                    if stage == "eyes":
                        title = "%d/%d  EYES on the red dot, mouth CLOSED" % (trial + 1, len(trials))
                        text = "Keep your head still, look at the red dot, tap Space."
                    else:
                        title = "%d/%d  EYES on the red dot, mouth OPEN" % (trial + 1, len(trials))
                        text = "Same, with your mouth open: keep your head still, look at the red dot, tap Space."
                ty = 34
            c.create_text(w / 2, ty, text=title, fill=col, font=("TkDefaultFont", 20, "bold"))
            c.create_text(w / 2, ty + 30, text=text, fill=FG, font=("TkDefaultFont", 13))
            msgs = [msg] if now < msg_until else []
            if not face:
                msgs.append("no face: is the camera uncovered?")
            if not focus[0]:
                msgs.append("PAUSED: this window lost the keyboard; click it")
            for j, s in enumerate(msgs):
                c.create_text(w / 2, h - 40 - 30 * j, text=s, fill="#ff6060", font=("TkDefaultFont", 15, "bold"))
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
