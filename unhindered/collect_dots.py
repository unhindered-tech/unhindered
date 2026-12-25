"""unhindered --collect dots: look at dots on a black screen, 5 s each, nothing else shown.

Design: no estimate on screen (it pulls the eyes), no keys per dot. Space starts,
then 17 dots (4x4 grid + centre, shuffled) each DOT_S seconds; move your head as you like.
Esc = stop (what was recorded is kept). No mouse movement, no images stored.

Per frame, besides the usual face data: "target" [x, y] (NaN before the first dot), "since"
(seconds since that dot appeared; the first ~0.5 s the eyes are still moving there) and "net"
[yaw, pitch] from the pretrained gaze network (gazenet.py; NaN when not available).
"""
import math
import random
import time

from .collect import Recording, window
from .gazenet import MODEL, GazeNet

FG, DIM, DOT, BAD = "#e8e8e8", "#4a5560", "#ffffff", "#ff6060"
DOT_S = 5.0
GRID = (0.06, 0.35, 0.65, 0.94)


def run(tracker, note, here):
    ov, keys, focus = window("unhindered data collection (dots)", ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    ov.c.configure(bg="black")
    net = GazeNet()
    dots = [(fx * w, fy * h) for fx in GRID for fy in GRID] + [(w / 2, h / 2)]
    random.shuffle(dots)
    rec = Recording(here, note, (w, h), protocol="dots", dot_s=DOT_S, dots=dots,
                    gaze_net=MODEL if net.ready else None)
    i, t_dot = -1, None                             # -1: waiting for Space
    last = time.monotonic()
    try:
        while i < len(dots):
            pose = tracker.read()
            now = time.monotonic()
            if not focus[0] and t_dot is not None:     # paused (window lost the keyboard): the clock waits
                t_dot += now - last
            last = now
            while keys:
                k = keys.pop(0)
                if k == "Escape":
                    raise KeyboardInterrupt
                if k == "space" and i < 0:
                    i, t_dot = 0, now
            if i >= 0 and now - t_dot >= DOT_S:
                i, t_dot = i + 1, now
                if i == len(dots):
                    break
            n = net(tracker.frame, tracker.landmarks) if pose is not None else None
            face = rec.add(tracker, pose, now, "dot" if i >= 0 else "wait",
                           target=list(dots[i]) if i >= 0 else [math.nan] * 2,
                           since=now - t_dot if i >= 0 else math.nan,
                           net=list(n) if n is not None else [math.nan] * 2)

            c.delete("all")
            if i < 0:
                c.create_text(w / 2, h / 2 - 20, text="Look at each dot until it jumps to the next one (5 s each).",
                              fill=FG, font=("TkDefaultFont", 20, "bold"))
                c.create_text(w / 2, h / 2 + 20, text="Move your head as you like. Space = start, Esc = stop.",
                              fill=FG, font=("TkDefaultFont", 14))
            else:
                x, y = dots[i]
                c.create_oval(x - 6, y - 6, x + 6, y + 6, fill=DOT, outline="")
                c.create_text(w - 10, h - 10, text="%d/%d" % (i + 1, len(dots)), fill=DIM, anchor="se",
                              font=("TkDefaultFont", 10))
            msgs = [] if face else ["no face: is the camera uncovered?"]
            if not focus[0]:
                msgs.append("PAUSED: this window lost the keyboard; click it")
            for j, s in enumerate(msgs):
                c.create_text(w / 2, h - 40 - 30 * j, text=s, fill=BAD, font=("TkDefaultFont", 15, "bold"))
            ov.root.update()
    except KeyboardInterrupt:
        rec.meta["events"].append((time.monotonic(), "stopped", i))
    finally:
        ov.close()
        rec.meta["completed_dots"] = max(i, 0)
        rec.save()
    print("unhindered: recorded %d of %d dots, %d frames -> %s" % (max(i, 0), len(dots), len(rec.frames["t"]), rec.out))
    return rec.out
