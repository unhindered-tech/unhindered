"""unhindered --gaze-test: try-out of eye tracking on top of head tracking. Only shows dots on a
full-screen window; the mouse is not touched.

Gaze = head pose (yaw, pitch) + where the eyes look inside the head (MediaPipe's eyeLook*
blendshapes) + the gaze network's two angles (gazenet.py, when a --collect dots session exists to
learn them from), averaged over AVG_S and mapped to the screen by a linear fit. The fit is learned
from the dots sessions (else all --collect sessions) and, after C, from a quick 9-dot calibration
in your current posture. The head-only part (HEAD mode speed, grey ring) learns from the other sessions.

Orange cross: a pointer. M switches what moves it: EYES (where it thinks you look; default),
EYES + HEAD (head moves it at half speed, moving your eyes far jumps it) or HEAD (like a mouse).
Space = click: in EYES + HEAD and HEAD you are looking at the pointer, so a click also teaches the
eye part where you were looking (adapts to how you sit now); in EYES mode it cannot (the pointer is
the estimate itself, looking at it moves it), there use C. A = aim test in the current mode: 12 targets of 3 sizes,
skipped after 10 s. G = show the rings (green: where it thinks you look, grey: head alone),
[ ] = head speed.
C = calibrate (look at 9 dots, move however you like, Space at each). T = test (9 random dots,
Space at each; shows the error of both). Esc = quit. Calibration and test data are saved to
~/.local/share/unhindered/gaze-tests/ for offline analysis (numbers only, no images).
"""
import json
import random
import time

import numpy as np

from .collect import SESSIONS
from .filters import OneEuro
from .gazenet import MODEL as NET_MODEL, GazeNet
from .system import data_dir

OUT = data_dir() / "gaze-tests"
BG, FG, GAZE, HEAD, MARK, DIM = "#101418", "#e8e8e8", "#40d070", "#8a96a0", "#ffb000", "#4a5560"
HOLD = 1.0
CAL_WEIGHT = 2.0            # after C / clicks: your current posture counts as much as 2 recorded sessions
# pointer modes (M cycles): "eyes" = the pointer is the gaze estimate (smoothed); "head" = head
# moves it like a mouse; "combined" = head at FINE speed + a jump when the EYES MOVE: a new fixation
# (FIX_FRAMES estimates within FIX_PX) more than JUMP_PX from the previous fixation and from the
# pointer. (First version jumped whenever the eyes rested > JUMP_PX from the pointer: with the
# estimate ~400+ px off in one posture it threw the pointer back while steering, 18 jumps
# for one target.)
MODES = ("eyes", "combined", "head")
JUMP_PX = 300
FIX_PX = 100                # gaze estimate noise frame to frame: median 16 px, 90% 71
FIX_FRAMES = 6              # ~0.2 s
FINE = 0.5
AIM_SIZES = (160, 110, 70)  # aim test target radii, px, each AIM_EACH times, shuffled
AIM_EACH = 4
AIM_TIMEOUT = 10.0          # s: a target not hit by then is skipped (counted as not hit)
# gaze inputs are averaged over the last AVG_S seconds: the net's wobble is frame noise, which this
# halves; the blendshapes mostly drift slowly. --collect dots 20261014-052007, causal replay: error
# 268 -> 223 px, jitter 150 -> 108 px, ~0.4 s slower to settle; an extra pointer filter added nothing.
AVG_S = 0.5
SETTLED_S = 1.0             # dots sessions: frames this long after a dot appeared (eyes have arrived)


def features(yaw, pitch, bs):
    """bs: blendshape name -> score. Eye terms: + = eyes look to the screen's left / up."""
    return [yaw, pitch,
            bs["eyeLookOutLeft"] - bs["eyeLookInLeft"],
            bs["eyeLookInRight"] - bs["eyeLookOutRight"],
            bs["eyeLookUpLeft"] + bs["eyeLookUpRight"] - bs["eyeLookDownLeft"] - bs["eyeLookDownRight"]]


class Linear:
    """Ridge regression, features standardised: X (n, k) -> Y (n, 2) screen pixels."""

    def fit(self, X, Y, w=None, lam=1e-2):
        X, Y = np.asarray(X, float), np.asarray(Y, float)
        w = np.ones(len(X)) if w is None else np.asarray(w, float)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        A = np.c_[(X - self.mu) / self.sd, np.ones(len(X))]
        Aw = A * w[:, None]
        self.c = np.linalg.solve(A.T @ Aw + lam * np.eye(A.shape[1]), Aw.T @ Y)
        return self

    def __call__(self, x):
        return np.r_[(np.asarray(x, float) - self.mu) / self.sd, 1.0] @ self.c


def session_samples(screen):
    """(names, X, Y gaze target, Y head target, weight) per frame, from all --collect sessions: the held
    steps of guided sessions, and the eyes-on-the-circle frames (mouth closed) of follow sessions and the
    eyes-on-the-red-dot frames (mouth closed) of split sessions, and the ball in pong games.
    Every session weighs the same in total: a follow session has ~30x more frames than a guided
    one and would otherwise drown out the guided steps, where the eyes move apart from the head."""
    names, X, G, H, W = [], [], [], [], []
    for meta_file in sorted(SESSIONS.glob("*/meta.json")):
        d = meta_file.parent
        m = json.loads(meta_file.read_text())
        if not m.get("blendshape_names") or not (d / "frames.npz").exists():
            continue
        f = np.load(d / "frames.npz")
        bn, t, P, B = m["blendshape_names"], f["t"], f["pose"], f["blendshapes"]
        sx, sy = screen[0] / m["screen"][0], screen[1] / m["screen"][1]
        ok = ~np.isnan(P[:, 0]) & ~np.isnan(B[:, 0])
        n0 = len(X)
        if m.get("protocol", "guided") == "guided":
            centre = [m["screen"][0] / 2, m["screen"][1] / 2]
            for s in m["steps"]:
                if s.get("redone") or s["kind"] not in ("eyes", "head", "head_eyes_centre"):
                    continue
                for i in np.where((t >= s["t_space"]) & (t <= s["t_end"]) & ok)[0]:
                    X.append(features(P[i, 0], P[i, 1], dict(zip(bn, B[i]))))
                    G.append(centre if s["kind"] == "head_eyes_centre" else s["dot_px"])
                    H.append(centre if s["kind"] == "eyes" else s["dot_px"])
        elif m["protocol"] in ("split", "chain"):
            # eyes on the red dot, head (roughly) on the ring, mouth closed
            # (chain sessions before the fix have 1 frame per trial labelled with the next target: NaN)
            for i in np.where((f["use"] == 1) & ok & ~np.isnan(f["target"][:, 0]))[0]:
                X.append(features(P[i, 0], P[i, 1], dict(zip(bn, B[i]))))
                G.append(f["target"][i, :2])
                H.append(f["target"][i, 2:])
        elif m["protocol"] == "game" and m["game"] == "pong":   # bricks: eyes also on bricks/paddle, not usable
            # eyes on the ball (checked: an eyes model from guided+split follows it, r 0.94 / 0.60),
            # about 2 frames behind; pong-side added nothing in a test, so it is left out
            k = np.where((f["step"] == "play") & ~np.isnan(f["object"][:, 0]) & ok)[0]
            k = k[(k + 2 < len(t))][::3]
            k = k[ok[k + 2] & ~np.isnan(f["cursor"][k + 2, 0])]
            for i in k:
                X.append(features(P[i + 2, 0], P[i + 2, 1], dict(zip(bn, B[i + 2]))))
                G.append(f["object"][i, :2])
                H.append(f["cursor"][i + 2])
        elif m["protocol"] == "follow":
            # eyes on the circle the head moves, mouth closed: both targets are the circle
            for i in np.where((f["use"] == 1) & ok & ~np.isnan(f["cursor"][:, 0]))[0]:
                X.append(features(P[i, 0], P[i, 1], dict(zip(bn, B[i]))))
                G.append(f["cursor"][i])
                H.append(f["cursor"][i])
        G[n0:] = [[g[0] * sx, g[1] * sy] for g in G[n0:]]
        H[n0:] = [[g[0] * sx, g[1] * sy] for g in H[n0:]]
        if len(X) > n0:
            names.append(d.name)
            W += [1.0 / (len(X) - n0)] * (len(X) - n0)
    if not X:
        return None
    return names, np.array(X, float), np.array(G, float), np.array(H, float), np.array(W)


def dots_samples(screen):
    """(names, X, G, W) from --collect dots sessions with the gaze net: features + net [yaw, pitch],
    averaged over AVG_S like live, frames SETTLED_S after the dot appeared. Equal weight per session."""
    names, X, G, W = [], [], [], []
    for meta_file in sorted(SESSIONS.glob("*/meta.json")):
        m = json.loads(meta_file.read_text())
        if m.get("protocol") != "dots" or not m.get("gaze_net") or not m.get("blendshape_names"):
            continue
        f = np.load(meta_file.parent / "frames.npz")
        bn, t, P, B, N = m["blendshape_names"], f["t"], f["pose"], f["blendshapes"], f["net"]
        ok = ~np.isnan(P[:, 0]) & ~np.isnan(B[:, 0]) & ~np.isnan(N[:, 0])
        raw = {i: features(P[i, 0], P[i, 1], dict(zip(bn, B[i]))) + list(N[i]) for i in np.where(ok)[0]}
        sx, sy = screen[0] / m["screen"][0], screen[1] / m["screen"][1]
        n0 = len(X)
        for i in np.where(ok & (f["since"] >= SETTLED_S))[0]:
            j0 = i
            while j0 > 0 and t[i] - t[j0 - 1] <= AVG_S:
                j0 -= 1
            win = [raw[j] for j in range(j0, i + 1) if j in raw]
            X.append(np.mean(win, 0))
            G.append([f["target"][i, 0] * sx, f["target"][i, 1] * sy])
        if len(X) > n0:
            names.append(meta_file.parent.name)
            W += [1.0 / (len(X) - n0)] * (len(X) - n0)
    if not X:
        return None
    return names, np.array(X, float), np.array(G, float), np.array(W)


def run(tracker):
    from .config import EYE_LOOK_CENTRE, load_calibration, load_config
    from .overlay import Overlay
    cfg, calib = load_config(), load_calibration()
    eye_gain = cfg["eye_pitch_gain"] if cfg["eye_compensate"] else 0.0
    eye_centre = calib["eye_look_centre"] if calib.get("eye_look_centre") is not None else EYE_LOOK_CENTRE
    ov = Overlay()
    ov.root.title("unhindered gaze test")
    w, h, c = ov.w, ov.h, ov.c
    keys, focus = [], [True]
    for k in ("space", "c", "t", "a", "m", "g", "bracketleft", "bracketright", "Escape"):
        ov.root.bind("<%s>" % k, lambda e, k=k: keys.append(k))
        if len(k) == 1:                             # Caps Lock / Shift: same key
            ov.root.bind("<%s>" % k.upper(), lambda e, k=k: keys.append(k))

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

    sess = session_samples((w, h))
    if sess is None:
        ov.close()
        print("unhindered: no --collect session found; record one first (unhindered --collect)")
        return
    sess_names, SX, SG, SH, SW = sess
    cal = dict(X=[], Y=[], W=[])                    # C, and clicks: your current posture
    # gaze net (gazenet.py): its two angles are extra gaze inputs when a --collect dots session with
    # the net exists to learn from (the older sessions have no images, so no net values). Then the
    # eye model learns from the dots sessions (+ C), the head model still from the other sessions.
    net = GazeNet()
    dots_s = dots_samples((w, h)) if net.ready else None
    use_net = dots_s is not None
    if use_net:
        dots_names, DX, DG, DW = dots_s

    def fit():
        gX, gY, gW = (DX, DG, DW) if use_net else (SX, SG, SW)
        hX, hY, hW = SX[:, :2], SH, SW
        if cal["X"]:
            CX, CY, cw = np.array(cal["X"], float), np.array(cal["Y"], float), np.array(cal["W"], float)
            # a calibration dot or a click counts 1 point; full weight from 9 points on, so one
            # sloppy click cannot pull the whole model
            cwt = CAL_WEIGHT * min(cw.sum() / 9, 1.0) * cw / cw.sum()
            gX, gY, gW = np.r_[gX, CX], np.r_[gY, CY], np.r_[gW, cwt]
            hX, hY, hW = np.r_[hX, CX[:, :2]], np.r_[hY, CY], np.r_[hW, cwt]   # natural looking: the head roughly points there too
        norm = lambda wt: wt * len(wt) / wt.sum()  # mean weight 1, so the ridge term keeps its scale
        return Linear().fit(gX, gY, norm(gW)), Linear().fit(hX, hY, norm(hW))
    gaze_m, head_m = fit()
    # head -> pointer movement: pixels per degree from the head-only fit (yaw/pitch cross terms kept)
    J = (head_m.c[:2] / head_m.sd[:, None]).T

    started = time.strftime("%Y%m%d-%H%M%S")
    log = dict(started=started, sessions=sess_names, screen=[w, h], calibrations=[], tests=[], aims=[],
               clicks=[], gaze_net=use_net and NET_MODEL, eye_sessions=dots_names if use_net else sess_names,
               features="yaw pitch eyeH_L eyeH_R eyeV" + (" net_yaw net_pitch" if use_net else ""),
               settings=dict(avg_s=AVG_S, jump_px=JUMP_PX, fix_px=FIX_PX, head_px_per_deg=J.tolist(), fine=FINE))

    def save():
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / ("%s.json" % started)).write_text(json.dumps(log, default=float))

    hfilt = [OneEuro(0.6, 0.01), OneEuro(0.6, 0.01)]
    mode, dots, i, pressed, buf = "live", [], 0, None, []
    ptr, hp_prev, recent, fix_prev = np.array([w / 2, h / 2]), None, [], None
    g = None
    pmode, show_rings, fine = "eyes", False, FINE
    xbuf = []                                       # (time, raw features) of the last AVG_S
    aim = None                                      # aim test: targets, current trial
    msg = ("Pointer follows your EYES. A = aim test (look at the circle, Space when the cross is in it), "
           "M = mode (eyes / eyes+head / head), G = rings, C/T = calibrate/test, Esc = quit.")
    t_prev = time.monotonic()

    def ring(x, y, r, col, width=3):
        c.create_oval(x - r, y - r, x + r, y + r, outline=col, width=width)

    def teach(x, at, weight=1.0):
        """eyes were on 'at' (a click): learn from it right away."""
        nonlocal gaze_m, head_m
        cal["X"].append(list(x))
        cal["Y"].append(list(at))
        cal["W"].append(weight)
        gaze_m, head_m = fit()

    def new_aim_target(r):
        while True:
            p = np.array([random.uniform(r, w - r), random.uniform(max(r, 80), h - r)])
            if np.hypot(*(p - ptr)) > 0.3 * w:
                return p

    def end_trial(tr, hit, now):
        tr.update(seconds=now - tr["t0"], hit=hit)
        aim["trials"].append(tr)
        save()
        aim["n"] += 1
        if aim["n"] < len(aim["sizes"]):
            aim["trial"] = None
            return "next"
        parts = []
        for r in AIM_SIZES:
            ts = [t for t in aim["trials"] if t["r"] == r]
            hits = [t["seconds"] for t in ts if t["hit"]]
            parts.append("r %d: %d/%d hit%s" % (r, len(hits), len(ts), ", median %.1f s" % np.median(hits) if hits else ""))
        return "Aim test (%s): %s." % (aim["mode"], "; ".join(parts))

    try:
        while True:
            pose = tracker.read()
            now = time.monotonic()
            dt, t_prev = max(now - t_prev, 1e-3), now
            x = None
            if pose is not None and tracker.blendshapes:
                x = features(pose.yaw, pose.pitch, {b.category_name: b.score for b in tracker.blendshapes})
                if use_net:
                    n = net(tracker.frame, tracker.landmarks)
                    x = x + list(n) if n is not None else None
            if x is not None:
                xbuf = [(tb, v) for tb, v in xbuf if now - tb < AVG_S] + [(now, x)]
                x = list(np.mean([v for _, v in xbuf], 0))     # from here on: the averaged inputs
            k = keys.pop(0) if keys else None
            if k == "Escape":
                break
            if k == "g":
                show_rings = not show_rings
            elif k in ("bracketleft", "bracketright"):
                fine = min(max(fine * (0.8 if k == "bracketleft" else 1.25), 0.15), 1.5)
                msg = "head speed %.0f%% of normal" % (100 * fine)
            elif k == "m" and aim is None:
                pmode = MODES[(MODES.index(pmode) + 1) % len(MODES)]
                msg = {"eyes": "EYES: the pointer follows where you look",
                       "combined": "EYES + HEAD: move your eyes far to jump, head steers (half speed)",
                       "head": "HEAD only: head moves the pointer (normal speed)"}[pmode]

            # the pointer: head moves it (relative), eyes jump it when they land far away
            if x is not None:
                pitch_c = pose.pitch + (eye_gain * (tracker.eye_v - eye_centre) if eye_gain and tracker.eye_v is not None else 0.0)
                hp = J @ np.array([pose.yaw, pitch_c])
                hp = np.array([hfilt[0](hp[0], dt), hfilt[1](hp[1], dt)])
                g = gaze_m(x)
                if pmode == "eyes":
                    ptr = g.copy()                  # already averaged over AVG_S
                else:
                    if hp_prev is not None:
                        ptr = ptr + (fine if pmode == "combined" else 1.0) * (hp - hp_prev)
                    recent = (recent + [g])[-FIX_FRAMES:]
                    if len(recent) == FIX_FRAMES:
                        med = np.median(recent, 0)
                        if np.max(np.hypot(*(np.array(recent) - med).T)) < FIX_PX:     # eyes resting
                            if (pmode == "combined" and fix_prev is not None and np.hypot(*(med - fix_prev)) > JUMP_PX
                                    and np.hypot(*(med - ptr)) > JUMP_PX):              # ... somewhere new
                                ptr = med.copy()
                                if aim is not None and aim["trial"] is not None:
                                    aim["trial"]["jumps"] += 1
                            fix_prev = med
                hp_prev = hp
                ptr = np.clip(ptr, 0, [w - 1, h - 1])
            else:
                hp_prev = None

            if mode == "live" and k in ("c", "t") and aim is None:
                mode, i, pressed, buf = ("cal" if k == "c" else "test"), 0, None, []
                if mode == "cal":
                    dots = [(fx * w, fy * h) for fx in (0.05, 0.5, 0.95) for fy in (0.05, 0.5, 0.95)]
                else:
                    dots = [(random.uniform(0.05, 0.95) * w, random.uniform(0.05, 0.95) * h) for _ in range(9)]
                random.shuffle(dots)
                log["calibrations" if mode == "cal" else "tests"].append(dict(t=time.time(), points=[]))
            elif mode == "live" and k == "a" and aim is None:
                # aim test in the current mode: targets of 3 sizes, shuffled
                sizes = list(AIM_SIZES) * AIM_EACH
                random.shuffle(sizes)
                aim = dict(n=0, sizes=sizes, trials=[], mode=pmode, trial=None)
                log["aims"].append(dict(mode=pmode, trials=aim["trials"]))
            elif mode == "live" and aim is not None:
                if aim["trial"] is None:
                    r = aim["sizes"][aim["n"]]
                    aim["target"] = new_aim_target(r)
                    aim["trial"] = dict(target=aim["target"].tolist(), r=r, t0=now, start=ptr.tolist(),
                                        misses=0, jumps=0, path=[])
                tr = aim["trial"]
                # per frame: time, pointer x, y, eye estimate x, y, yaw, pitch (to replay and tune offline)
                tr["path"].append([round(now - tr["t0"], 3), *np.round(ptr, 1).tolist(),
                                   *(np.round(g, 1).tolist() if x is not None else [None, None]),
                                   *([round(pose.yaw, 3), round(pose.pitch, 3)] if x is not None else [None, None])])
                res = None
                if k == "space" and x is not None:
                    if np.hypot(*(ptr - aim["target"])) <= tr["r"]:
                        tr.update(X=list(map(float, x)), at=ptr.tolist())
                        teach(x, aim["target"])            # eyes were on the target
                        res = end_trial(tr, True, now)
                    else:
                        tr["misses"] += 1
                elif now - tr["t0"] > AIM_TIMEOUT:
                    res = end_trial(tr, False, now)
                if res and res != "next":
                    msg = res
                    print("unhindered:", msg, flush=True)
                    aim = None
            elif mode == "live" and k == "space" and x is not None:
                log["clicks"].append(dict(t=time.time(), X=list(map(float, x)), at=ptr.tolist(), mode=pmode))
                if pmode == "eyes":
                    # the pointer IS the estimate: looking at it moves it (an endless
                    # chase), so a click there says nothing about where the eyes were
                    msg = "EYES mode: clicks do not teach here (looking at the pointer moves it). C calibrates."
                else:
                    teach(x, ptr)
                    msg = "click %d: learned (you were looking at the pointer)" % len(log["clicks"])
                save()
            elif mode != "live":
                if k == "space" and pressed is None and x is not None:
                    pressed, buf = now, []
                if pressed is not None and x is not None:
                    buf.append(x)
                if pressed is not None and now - pressed >= HOLD and buf:
                    pt = dict(dot=list(dots[i]), X=[list(map(float, v)) for v in buf])
                    if mode == "cal":
                        for v in buf:
                            cal["X"].append(list(v))
                            cal["Y"].append(list(dots[i]))
                            cal["W"].append(1.0 / len(buf))
                    else:
                        pt["gaze"] = np.mean([gaze_m(v) for v in buf], 0).tolist()
                        pt["head"] = np.mean([head_m(v[:2]) for v in buf], 0).tolist()
                    log["calibrations" if mode == "cal" else "tests"][-1]["points"].append(pt)
                    save()
                    pressed, i = None, i + 1
                    if i == len(dots):
                        if mode == "cal":
                            gaze_m, head_m = fit()
                            msg = "Calibrated (%d calibration(s) here + session). T = test." % len(log["calibrations"])
                        else:
                            pts = log["tests"][-1]["points"]
                            eg = [np.hypot(*(np.array(p["gaze"]) - p["dot"])) for p in pts]
                            eh = [np.hypot(*(np.array(p["head"]) - p["dot"])) for p in pts]
                            msg = "Test: gaze (green) median error %.0f px, head (grey) %.0f px." % (
                                np.median(eg), np.median(eh))
                            print("unhindered:", msg, flush=True)
                        mode = "live"

            c.delete("all")
            if x is not None and (show_rings or mode != "live"):
                (gx, gy), (hx, hy) = gaze_m(x), head_m(x[:2])
                ring(min(max(hx, 0), w), min(max(hy, 0), h), 22, HEAD)
                ring(min(max(gx, 0), w), min(max(gy, 0), h), 30, GAZE)
            if mode != "live":
                dx, dy = dots[i]
                col = GAZE if pressed is not None else MARK
                c.create_oval(dx - 8, dy - 8, dx + 8, dy + 8, fill=col, outline="")
                title = ("CALIBRATE: look at the dot (move head and eyes as you like)" if mode == "cal"
                         else "TEST: look at the dot") + ", Space   %d/9" % (i + 1)
                c.create_text(w / 2, h * 0.5 if not (0.4 < dy / h < 0.6) else h * 0.3, text=title,
                              fill=col, font=("TkDefaultFont", 18, "bold"))
            else:
                if aim is not None and aim["trial"] is not None:
                    tx, ty = aim["target"]
                    r = aim["trial"]["r"]
                    inside = np.hypot(*(ptr - aim["target"])) <= r
                    c.create_oval(tx - r, ty - r, tx + r, ty + r, outline=GAZE if inside else MARK, width=4)
                    title = "AIM %d/%d  (%s): pointer into the circle, Space  (skips after %.0f s)" % (
                        aim["n"] + 1, len(aim["sizes"]), aim["mode"], AIM_TIMEOUT)
                elif aim is not None:
                    title = "AIM"
                else:
                    title = msg
                c.create_text(w / 2, 30, text=title, fill=FG, font=("TkDefaultFont", 14))
                c.create_text(w / 2, 56, text="mode: %s   clicks learned: %d   (G: green ring = eyes, grey = head)" % (
                    {"eyes": "EYES", "combined": "EYES + HEAD", "head": "HEAD"}[pmode], len(cal["X"])),
                    fill=DIM, font=("TkDefaultFont", 12))
                if aim is None:                     # always visible: messages above replace the help line
                    c.create_text(w - 20, h - 20, anchor="se", fill=DIM, font=("TkDefaultFont", 12),
                                  text="C calibrate   T test   M mode   A aim test   G rings   Esc quit")
                c.create_text(20, h - 20, anchor="sw", fill=FG, font=("TkDefaultFont", 22, "bold"),
                              text={"eyes": "EYES", "combined": "EYES + HEAD", "head": "HEAD"}[pmode])
                px, py = ptr
                c.create_oval(px - 7, py - 7, px + 7, py + 7, fill=MARK, outline="")
                c.create_line(px - 16, py, px + 16, py, fill=MARK)
                c.create_line(px, py - 16, px, py + 16, fill=MARK)
            if x is None:
                c.create_text(w / 2, h - 40, text="no face: is the camera uncovered?", fill="#ff6060",
                              font=("TkDefaultFont", 16, "bold"))
            if not focus[0]:
                c.create_text(w / 2, h - 80, text="PAUSED: this window lost the keyboard; click it",
                              fill="#ff6060", font=("TkDefaultFont", 16, "bold"))
            ov.root.update()
    finally:
        ov.close()
        if log["calibrations"] or log["tests"] or log["aims"] or log["clicks"]:
            save()
            print("unhindered: saved %s" % (OUT / ("%s.json" % started)))
