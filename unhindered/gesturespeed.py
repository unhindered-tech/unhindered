"""How fast and steady each face expression is for this person, from the training data, so that the app can show
the measured speed, recommend settings for the gesture and set expectations about it. Replays the condition's
recordings with cues (face, expression while moving, head turned) through
Gestures with the profile's thresholds and rules, once per grab pace, and per expression measures over its cues:
- rise_s: from half-formed (FORMING of the threshold) to counting (the threshold)
- grab_s: {pace: from half-formed (starting) to the hold phase, i.e. when it takes the pointer}
- dips_still / dips_moving: hold -> dip (release or gone) and back while the cue lasts, per minute of holding
  (still = head still or turned; moving = the "expression while moving" recordings)
- release_s: from the last frame over the threshold to under FORMING (relaxing)
- held: median strength while held (1 s into a cue); thr: the threshold used
Saved per condition (config dir / gesture_speed / <condition>.json); recommend() turns it into settings + expectations.
"""
import json
import time
import types

import numpy as np

from .config import DIR
from .gesturenames import FACE, FORMING

STILL = ("face", "face_angles")
MOVING = ("face_moving",)
QUICK_GAIN_S = 0.04         # recommend the quick grab when it is at least this much sooner ...
SLOW_GRAB_S = 0.25          # ... and the steady one takes at least this long
LOW_REACH = 1.15            # held strength under this x the threshold: the line is hard to reach


def path(condition):
    from .conditions import file_name
    return DIR / "gesture_speed" / (file_name(condition or "shared") + ".json")


def load(condition):
    try:
        return json.loads(path(condition).read_text())
    except (OSError, ValueError):
        return None


def _recordings(condition, conds):
    from . import conditions
    from .collect import SESSIONS, finished
    out = []
    for d in sorted(SESSIONS.glob("*")):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        if meta.get("protocol") not in STILL + MOVING:
            continue
        if not meta.get("plan") or not finished(meta):
            continue
        if condition and conditions.of(meta.get("posture") or {}, conds) != condition:
            continue
        out.append((d, meta))
    return out


def measure(cfg, condition, conds, progress=None):
    """-> the result dict (also saved). Takes a while (every frame of the recordings, twice)."""
    from . import gestures as G
    from .config import load_calibration
    from .facemodel import FaceModel, path_for
    fm = FaceModel(path_for(cfg))
    cal = load_calibration()
    recs = _recordings(condition, conds)
    per = {n: dict(rise=[], grab={"steady": [], "quick": []}, dips={"still": 0, "moving": 0},
                   hold_s={"still": 0.0, "moving": 0.0}, release=[], held=[], cues=0) for n in FACE}
    frame = np.zeros((48, 64, 3), np.uint8)
    for k, (d, meta) in enumerate(recs):
        if progress:
            progress(k, len(recs))
        f = np.load(d / "frames.npz", allow_pickle=True)
        B, P, T = f["blendshapes"], f["pose"], f["t"]
        steps = [str(s) for s in f["step"]]
        names = meta["blendshape_names"]
        c = meta.get("centre") or [cal["centre_yaw"], cal["centre_pitch"]]
        gs = {}
        for pace in ("steady", "quick"):
            g = G.Gestures(None, hands=False, face_model=fm if fm.ready else None)
            g.thr = {n: cfg["thr_" + n] for n in FACE}
            g.rules, g.turned, g.speed_gate = cfg["face_rules"], cfg["face_turned"], cfg["face_speed_gate"]
            g.grab_pace = pace
            g.t0 = float(T[0]) - 1.0            # its clock starts at the recording's (frames before t0 are dropped)
            gs[pace] = g
        rows = []
        for i in range(len(T)):
            bs = None if np.isnan(B[i]).any() else [types.SimpleNamespace(category_name=n, score=float(v))
                                                    for n, v in zip(names, B[i])]
            pose = None if np.isnan(P[i]).any() or c[0] is None else (float(P[i][0] - c[0]), float(P[i][1] - c[1]))
            for g in gs.values():
                g(frame, float(T[i]), bs, pose)
            rows.append((dict(gs["steady"].face), dict(gs["steady"].phase), dict(gs["quick"].phase)))
        kind = "moving" if meta["protocol"] in MOVING else "still"
        thr = gs["steady"].threshold
        i = 0
        while i < len(T):
            n = steps[i]
            if n not in FACE:
                i += 1
                continue
            j = i
            while j < len(T) and steps[j] == n:
                j += 1
            r = per[n]
            r["cues"] += 1
            s = [rows[q][0].get(n, 0.0) for q in range(i, min(j + 45, len(T)))]
            f1 = next((q for q, v in enumerate(s) if v >= FORMING * thr(n)), None)
            f2 = next((q for q, v in enumerate(s) if v >= thr(n)), None)
            if s and s[0] < FORMING * thr(n) and f1 is not None and f2 is not None and f2 >= f1:
                # (only cues where it really starts: in the moving/turned recordings a cue may begin while it is held)
                r["rise"].append(float(T[i + f2] - T[i + f1]))
                for pace, col in (("steady", 1), ("quick", 2)):     # from starting (half-formed) to taking the pointer
                    h = next((q for q in range(i + f1, j) if rows[q][col].get(n) == "hold"), None)
                    if h is not None:
                        r["grab"][pace].append(float(T[h] - T[i + f1]))
            held_q = [q for q in range(i, j) if rows[q][1].get(n) == "hold"]
            r["hold_s"][kind] += len(held_q) / 30.0
            for q in range(i + 1, j):           # a dip that comes back while the cue lasts
                if rows[q - 1][1].get(n) == "hold" and rows[q][1].get(n) != "hold":
                    if any(rows[x][1].get(n) == "hold" for x in range(q + 1, j)):
                        r["dips"][kind] += 1
            last = max((q for q in range(i, min(j + 45, len(T))) if rows[q][0].get(n, 0.0) >= thr(n)), default=None)
            if last is not None:
                end = next((q for q in range(last, min(last + 60, len(T))) if rows[q][0].get(n, 0.0) < FORMING * thr(n)),
                           None)
                if end is not None and last >= j - 1:
                    r["release"].append(float(T[end] - T[last]))
            r["held"] += [rows[q][0].get(n, 0.0) for q in range(i, j) if T[q] - T[i] >= 1.0]
            i = j
    med = lambda v: round(float(np.median(v)), 3) if len(v) else None
    out = {"condition": condition, "measured": time.strftime("%Y-%m-%d %H:%M"), "recordings": [d.name for d, _ in recs],
           "expressions": {}}
    for n, r in per.items():
        if not r["cues"]:
            continue
        out["expressions"][n] = dict(
            cues=r["cues"], rise_s=med(r["rise"]), grab_s={p: med(v) for p, v in r["grab"].items()},
            dips_still=round(r["dips"]["still"] / (r["hold_s"]["still"] / 60), 2) if r["hold_s"]["still"] > 5 else None,
            dips_moving=round(r["dips"]["moving"] / (r["hold_s"]["moving"] / 60), 2) if r["hold_s"]["moving"] > 5 else None,
            release_s=med(r["release"]), held=med(r["held"]), thr=float(cfg["thr_" + n]))
    p = path(condition)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1))
    return out


def recommend(m, cfg, name):
    """One expression's measurement -> (settings {key: value} worth changing, expectation lines (English, for tr))."""
    if not m:
        return {}, []
    lines, rec = [], {}
    grab = m["grab_s"]
    if grab.get("steady") is not None:
        quick = name in cfg["grab_quick"] or cfg["grab_pace"] == "quick"
        lines.append(("grabs %.2f s after you start", (grab.get("quick") or grab["steady"]) if quick else grab["steady"]))
        if grab.get("quick") is not None and grab["steady"] >= SLOW_GRAB_S \
                and grab["steady"] - grab["quick"] >= QUICK_GAIN_S:
            rec["grab_quick"] = True
            if not quick:
                lines.append(("(quick: %.2f s)", grab["quick"]))
    if m.get("dips_still") is not None or m.get("dips_moving") is not None:
        lines.append(("dips a minute: still %s, moving %s", tuple("%.0f" % x if x is not None else "-"
                                                                  for x in (m.get("dips_still"), m.get("dips_moving")))))
    if m["release_s"] is not None:
        lines.append(("lets go %.2f s after you relax", m["release_s"]))
    if m["held"] is not None and m["held"] < LOW_REACH * cfg["thr_" + name]:
        rec["thr_" + name] = round(max(0.1, 0.75 * m["held"]), 2)
        lines.append(("barely reaches its line (%.2f vs %.2f)", (m["held"], cfg["thr_" + name])))
    return rec, lines
