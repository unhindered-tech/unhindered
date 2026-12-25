"""unhindered --collect face: make each face gesture on cue, to set the face gesture rules from data.

Why: Cheek_Puff never fired; MediaPipe's cheekPuff blendshape stayed below
0.0014 in every earlier session, so puffing has to be read from the face points instead, and the
FACE thresholds in gesturenames.py were first guesses. Also: how much each gesture moves the head
(a kiss moves it differently from an open mouth), for a
per-gesture correction like the mouth's; Mouth_Open is there to compare; Brows_Up_x2 for doubles. Space starts; every gesture twice (shuffled), each
as RELAX_S seconds relaxed, then HOLD_S seconds holding the gesture. No keys per step.
Esc = stop (what was recorded is kept). No images stored.

Per frame, besides the usual face data: step = "wait" / "relax" / the gesture name, "since" (seconds
since that step began; the first ~0.7 s of a hold the face is still moving into it).
"""
import random
import time

from .collect import Recording, window

BG, FG, DIM, BAD, BAR = "#101418", "#e8e8e8", "#4a5560", "#ff6060", "#ffb000"
RELAX_S, HOLD_S, ROUNDS = 3.0, 4.0, 2
# gesture -> what to do ("left" / "right" = YOUR left / right)
FACES = {
    "Brows_Up": "Raise your eyebrows",
    "Frown": "Frown (pull your eyebrows down)",
    "Kiss": "Kiss: push your lips forward",
    "Smile": "Smile",
    "Wink_Left": "Wink: close your LEFT eye only",
    "Wink_Right": "Wink: close your RIGHT eye only",
    "Mouth_Left": "Pull your mouth to YOUR LEFT",
    "Mouth_Right": "Pull your mouth to YOUR RIGHT",
    "Brows_Up_x2": "Raise your eyebrows TWICE, quickly, then relax",
    "Mouth_Open": "Open your mouth and keep it open",
}


def run(tracker, note, here):
    ov, keys, focus = window("unhindered data collection (face gestures)", ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    c.configure(bg=BG)
    plan = []
    for _ in range(ROUNDS):
        names = list(FACES)
        random.shuffle(names)
        for n in names:
            plan += [("relax", RELAX_S), (n, HOLD_S)]
    rec = Recording(here, note, (w, h), protocol="face", relax_s=RELAX_S, hold_s=HOLD_S, plan=plan)
    i, t0 = -1, None                                # -1: waiting for Space
    last = time.monotonic()
    try:
        while i < len(plan):
            pose = tracker.read()
            now = time.monotonic()
            if not focus[0] and t0 is not None:     # paused (window lost the keyboard): the clock waits
                t0 += now - last
            last = now
            while keys:
                k = keys.pop(0)
                if k == "Escape":
                    raise KeyboardInterrupt
                if k == "space" and i < 0:
                    i, t0 = 0, now
            if i >= 0 and now - t0 >= plan[i][1]:
                i, t0 = i + 1, now
                if i == len(plan):
                    break
            step = plan[i][0] if i >= 0 else "wait"
            face = rec.add(tracker, pose, now, step, since=now - t0 if i >= 0 else -1.0)

            c.delete("all")
            if i < 0:
                c.create_text(w / 2, h / 2 - 20, text="Make each face gesture when it is shown, relax in between.",
                              fill=FG, font=("TkDefaultFont", 20, "bold"))
                c.create_text(w / 2, h / 2 + 20, text="About 2.5 minutes. Look at the screen. Space = start, Esc = stop.",
                              fill=FG, font=("TkDefaultFont", 14))
            else:
                if step == "relax":
                    nxt = plan[i + 1][0] if i + 1 < len(plan) else None
                    c.create_text(w / 2, h / 2 - 20, text="Relax", fill=DIM, font=("TkDefaultFont", 34, "bold"))
                    if nxt:
                        c.create_text(w / 2, h / 2 + 40, text="next: " + FACES[nxt], fill=DIM,
                                      font=("TkDefaultFont", 16))
                else:
                    c.create_text(w / 2, h / 2 - 20, text=FACES[step], fill=FG, font=("TkDefaultFont", 30, "bold"))
                    c.create_text(w / 2, h / 2 + 40, text="hold it", fill=FG, font=("TkDefaultFont", 16))
                frac = min((now - t0) / plan[i][1], 1.0)
                c.create_rectangle(w / 2 - 200, h / 2 + 90, w / 2 - 200 + 400 * frac, h / 2 + 100,
                                   fill=BAR if step != "relax" else DIM, outline="")
                c.create_text(w - 10, h - 10, text="%d/%d" % (i // 2 + 1, len(plan) // 2), fill=DIM, anchor="se",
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
        rec.meta["completed_steps"] = max(i, 0)
        rec.save()
    print("unhindered: recorded %d of %d steps, %d frames -> %s" % (max(i, 0), len(plan), len(rec.frames["t"]), rec.out))
    return rec.out
