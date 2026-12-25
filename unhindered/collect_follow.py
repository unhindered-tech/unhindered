"""unhindered --collect follow: your head moves a circle, your eyes follow it.

1. Head setup: point your head at 5 dots, tap Space at each. This sets up the circle for how you
   sit now.
2. Follow (45 s, starts with Space): the circle follows your head; move your head slowly over the
   whole screen and keep your EYES on the circle. Squares light up where you have been.
3. Grid: put the circle in a square with your head, look at it, tap Space: the square turns green.
   Make them all green. Then the same grid again with your mouth open.
Esc = stop (what was recorded is kept). No mouse movement, no images stored.

Recorded like --collect, plus per frame: the circle position ("cursor") and "use": 1 = eyes on
the circle, mouth closed (follow, and the half second after a grid tap), 2 = the same with the
mouth open, 0 = otherwise.
"""
import math
import time

import numpy as np

from .collect import Recording, window
from .filters import OneEuro

BG, FG, DIM, CIRCLE, OK, MARK = "#101418", "#e8e8e8", "#4a5560", "#4a90ff", "#40d070", "#ffb000"
SAMPLE = 0.5            # seconds recorded after a tap (keep still that long)
FOLLOW_S = 45.0
COLS, ROWS = 5, 4
REPEAT_GAP = 0.35       # a held Space repeats; presses closer together than this are one tap


def run(tracker, note, here):
    ov, keys, focus = window("unhindered data collection (follow)", ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    rec = Recording(here, note, (w, h), protocol="follow", sample_s=SAMPLE, follow_s=FOLLOW_S, grid=[COLS, ROWS])
    meta, events = rec.meta, rec.meta["events"]
    m = 0.06
    setup = [(fx * w, fy * h) for fx, fy in ((0.5, 0.5), (m, 0.5), (1 - m, 0.5), (0.5, m), (0.5, 1 - m))]
    calp = []                                       # (yaw, pitch, x, y)
    head_fit = None
    filt = [OneEuro(0.6, 0.01), OneEuro(0.6, 0.01)]
    phase = "setup"                                 # setup, follow, grid, grid_mouth, done
    sampling, buf = None, []                        # time of the tap being sampled
    last_tap = 0.0
    followed, follow_on = 0.0, False
    visited = np.zeros((ROWS, COLS))                # follow: seconds spent in each square
    green = {"grid": np.zeros((ROWS, COLS), bool), "grid_mouth": np.zeros((ROWS, COLS), bool)}
    note_msg, note_until = "", 0.0
    t_prev = time.monotonic()

    def cell(p):
        return min(int(p[1] / h * ROWS), ROWS - 1), min(int(p[0] / w * COLS), COLS - 1)

    try:
        while phase != "done":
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
                if k == "space" and now - last_tap > REPEAT_GAP:
                    tap = True
                last_tap = now if k == "space" else last_tap

            # what happens on a tap, per phase
            if tap and sampling is None:
                if phase == "setup" and pose is not None:
                    sampling, buf = now, []
                elif phase == "follow" and not follow_on and cur:
                    follow_on = True
                    meta["steps"].append(dict(kind="follow", t_start=now))
                elif phase in green and cur:
                    r, q = cell(cur)
                    if green[phase][r, q]:
                        note_msg, note_until = "that square is already green: pick a grey one", now + 1.5
                    else:
                        sampling, buf = now, []
                        sample_cell = (r, q)
            use = 0
            if sampling is not None:
                if pose is not None:
                    buf.append((pose.yaw, pose.pitch))
                if phase in green:
                    use = 1 if phase == "grid" else 2
                if now - sampling >= SAMPLE:
                    if phase == "setup" and buf:
                        calp.append((*np.mean(buf, 0), *setup[len(calp)]))
                        meta["steps"].append(dict(kind="headcal", t_start=sampling, t_end=now, head_px=setup[len(calp) - 1]))
                        if len(calp) == len(setup):
                            a = np.array(calp)
                            head_fit = np.linalg.lstsq(np.c_[a[:, :2], np.ones(len(a))], a[:, 2:], rcond=None)[0]
                            meta["head_fit"] = head_fit.tolist()
                            phase = "follow"
                    elif phase in green:
                        green[phase][sample_cell] = True
                        meta["steps"].append(dict(kind=phase, cell=list(sample_cell), t_start=sampling, t_end=now))
                        if green[phase].all():
                            phase = "grid_mouth" if phase == "grid" else "done"
                    sampling = None
            if phase == "follow" and follow_on:
                use = 1
                followed += dt
                if cur:
                    visited[cell(cur)] += dt
                if followed >= FOLLOW_S:
                    meta["steps"][-1]["t_end"] = now
                    follow_on, phase = False, "grid"
            if tap:
                events.append((now, phase, "tap"))
            face = rec.add(tracker, pose, now, phase, cursor=list(cur) if cur else [math.nan] * 2, use=use)
            if phase == "done":
                break

            # draw
            c.delete("all")
            if phase == "setup":
                x, y = setup[len(calp)]
                col = OK if sampling is not None else MARK
                c.create_oval(x - 18, y - 18, x + 18, y + 18, outline=col, width=3)
                c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline="")
                title = "HEAD SETUP %d/5" % (len(calp) + 1)
                text = "Point your head (and eyes) at the dot and tap Space. Keep still for a moment."
            elif phase == "follow":
                cw, ch = w / COLS, h / ROWS
                for r in range(ROWS):
                    for q in range(COLS):
                        if visited[r, q] > 0.3:
                            c.create_rectangle(q * cw + 4, r * ch + 4, (q + 1) * cw - 4, (r + 1) * ch - 4,
                                               fill="#17301f", outline="")
                title = "FOLLOW  %.0f / %.0f s" % (followed, FOLLOW_S) if follow_on else "FOLLOW: tap Space to start"
                text = "Move your head slowly over the whole screen and keep your EYES on the blue circle."
            else:
                cw, ch = w / COLS, h / ROWS
                for r in range(ROWS):
                    for q in range(COLS):
                        g = green[phase][r, q]
                        c.create_rectangle(q * cw + 10, r * ch + 10, (q + 1) * cw - 10, (r + 1) * ch - 10,
                                           fill="#1d5a32" if g else "", outline=OK if g else DIM, width=2)
                if cur:
                    r, q = cell(cur)
                    c.create_rectangle(q * cw + 10, r * ch + 10, (q + 1) * cw - 10, (r + 1) * ch - 10,
                                       outline=OK if sampling is not None else FG, width=3)
                title = ("GRID, MOUTH CLOSED" if phase == "grid" else "GRID, MOUTH OPEN") + \
                    "  %d / %d green" % (green[phase].sum(), COLS * ROWS)
                text = ("Put the circle in a grey square with your HEAD, LOOK at the circle, tap Space."
                        + ("" if phase == "grid" else " Mouth open while you tap."))
            if cur:
                col = OK if sampling is not None else CIRCLE
                c.create_oval(cur[0] - 24, cur[1] - 24, cur[0] + 24, cur[1] + 24, outline=col, width=3)
                c.create_oval(cur[0] - 4, cur[1] - 4, cur[0] + 4, cur[1] + 4, fill=col, outline="")
            ty = h * 0.30 if phase == "setup" else 34
            c.create_text(w / 2, ty, text=title, fill=OK if sampling is not None else FG,
                          font=("TkDefaultFont", 20, "bold"))
            c.create_text(w / 2, ty + 30, text=text, fill=FG, font=("TkDefaultFont", 13))
            msgs = []
            if now < note_until:
                msgs.append(note_msg)
            if not face:
                msgs.append("no face: is the camera uncovered?")
            if not focus[0]:
                msgs.append("PAUSED: this window lost the keyboard; click it")
            for j, s in enumerate(msgs):
                c.create_text(w / 2, h - 40 - 30 * j, text=s, fill="#ff6060", font=("TkDefaultFont", 15, "bold"))
            c.create_text(w - 10, h - 10, text="Esc = stop", fill=DIM, anchor="se", font=("TkDefaultFont", 10))
            ov.root.update()
    except KeyboardInterrupt:
        events.append((time.monotonic(), phase, "stopped"))
    finally:
        ov.close()
        if follow_on:
            meta["steps"][-1]["t_end"] = time.monotonic()
        meta["finished_phase"] = phase
        meta["followed_s"] = followed
        meta["green"] = {k: int(v.sum()) for k, v in green.items()}
        rec.save()
    print("unhindered: recorded up to '%s', %d frames -> %s" % (phase, len(rec.frames["t"]), rec.out))
    return rec.out
