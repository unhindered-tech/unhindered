"""Double gesture trainer, for doubles that are hard to trigger (a double kiss, for example); centre only for now.
The recording (ui/facerec.py, protocol "doubles") cues "<gesture> TWICE,
quickly" CUES times per gesture, looking at the screen centre. learn() replays it through the gesture detection with
the profile's settings and finds, per gesture, from the person's own doubles:
- the strength line for doubles: a quick second one is often weaker than a held one; the highest line (at most the
  expression's own threshold) at which both halves show in at least all but one cue, and the relaxed parts of the
  recording stay under it;
- the longest first half and the longest pause, with room (x1.3), never below the defaults.
Stored in the profile as double_timing lines; gestures.py uses them for that gesture's double only.
"""
import json
import types

import numpy as np

from .gesturenames import FACE
from .i18n import tr

CUES = 6                       # doubles per gesture
CUE_S, REST_S, FIRST_REST_S = 3.0, 2.0, 3.0
ROOM = 1.3                     # the learned longest first half / pause get this much room
SECOND_FRAMES = 2              # each half must be on at least this many frames to count


def plan(gestures):
    out = []
    for g in gestures:
        out.append(("relax", FIRST_REST_S, "centre"))
        for _ in range(CUES):
            out += [(g + "_x2", CUE_S, "centre"), ("relax", REST_S, "centre")]
    return out


def _runs(on, t):
    """[(start time, end time)] of the runs of True (each at least SECOND_FRAMES frames)."""
    runs, start, n = [], None, 0
    for k, v in enumerate(on):
        if v and start is None:
            start, n = k, 0
        if v:
            n += 1
        if not v and start is not None:
            if n >= SECOND_FRAMES:
                runs.append((t[start], t[k]))
            start = None
    if start is not None and n >= SECOND_FRAMES:
        runs.append((t[start], t[-1]))
    return runs


def learn(session, cfg):
    """-> (double_timing lines for the gestures in this recording, report text, per gesture details)."""
    from .bindings import describe
    from .facemodel import FaceModel
    from .gestures import DOUBLE_GAP, Gestures, PULSE_MAX
    meta = json.loads((session / "meta.json").read_text())
    f = np.load(session / "frames.npz", allow_pickle=True)
    names, t, B, P = meta["blendshape_names"], f["t"], f["blendshapes"], f["pose"]
    steps = [str(s) for s in f["step"]]
    c = meta.get("centre") or [0.0, 0.0]
    if c[0] is None:
        c = [0.0, 0.0]
    from .facemodel import path_for
    model = FaceModel(path_for(cfg))
    # 1. strengths per frame (as the tracker sees them) and what the current settings detect
    g = Gestures(None, hands=False, face_model=model)
    g.thr = {n: cfg["thr_" + n] for n in FACE if "thr_" + n in cfg}
    g.rules, g.turned, g.speed_gate = cfg["face_rules"], cfg["face_turned"], cfg["face_speed_gate"]
    from .engine import parse_timing
    old_timing = parse_timing(cfg.get("double_timing", []))
    g.double_timing = dict(old_timing)
    face, fired = [], []
    for i in range(len(t)):
        if np.isnan(B[i]).any():
            face.append({}); fired.append(set())
            continue
        bs = [types.SimpleNamespace(category_name=a, score=float(v)) for a, v in zip(names, B[i])]
        g(np.zeros((4, 4, 3), np.uint8), g.t0 + 1 + float(t[i] - t[0]), bs, (P[i][0] - c[0], P[i][1] - c[1]))
        face.append(dict(g.face)); fired.append(set(g.events))
    t = np.asarray(t, float)
    lines, report, details = [], [], {}
    for gest in meta.get("doubles") or sorted({s[:-3] for s in steps if s.endswith("_x2")}):
        cues = []                               # (frame indices of each cue window, extended 0.6 s into the rest)
        k = 0
        while k < len(steps):
            if steps[k] == gest + "_x2":
                a = k
                while k < len(steps) and steps[k] == gest + "_x2":
                    k += 1
                b = k
                while b < len(steps) and t[b] - t[k - 1] < 0.6:
                    b += 1
                cues.append(np.arange(a, b))
            else:
                k += 1
        relax = np.array([i for i, s in enumerate(steps) if s == "relax" and i > 0 and steps[i - 1] == "relax"])
        strength = np.array([fr.get(gest, np.nan) for fr in face])
        thr = cfg.get("thr_" + gest, 0.5)
        before = sum(any(gest + "_x2" in fired[i] for i in cue) for cue in cues)
        # 2. the highest line where both halves show in all but one cue, and the relaxed frames stay under it
        best = None
        relax_top = np.nanpercentile(strength[relax], 99.5) if len(relax) else 0.0
        for line in np.arange(thr, 0.09, -0.025):
            if line <= relax_top * 1.15:
                break
            pairs = []
            for cue in cues:
                runs = _runs(np.nan_to_num(strength[cue], nan=0.0) >= line, t[cue])
                if len(runs) >= 2:
                    pairs.append((runs[0][1] - runs[0][0], runs[1][0] - runs[0][1]))
            if len(pairs) >= max(len(cues) - 1, 1):
                best = (float(line), pairs)
                break
        if best is None:
            report.append(tr("%s: %d of %d doubles recognised; no line found where both halves show (do them a bit "
                             "more clearly, or lower its threshold on the Face page)") % (describe(gest), before, len(cues)))
            details[gest] = dict(before=before, cues=len(cues))
            continue
        line, pairs = best
        first = max(PULSE_MAX, ROOM * max(p[0] for p in pairs))
        gap = max(DOUBLE_GAP, ROOM * max(p[1] for p in pairs))
        first, gap = min(first, 3.0), min(gap, 1.5)
        lines.append("%s %.2f %.2f %.2f" % (gest, first, gap, line))
        # 3. what the learned settings detect in the same recording
        g2 = Gestures(None, hands=False, face_model=model)
        g2.thr, g2.rules, g2.turned, g2.speed_gate = g.thr, g.rules, g.turned, g.speed_gate
        g2.double_timing = dict(old_timing, **{gest: (first, gap, line)})
        fired2 = []
        for i in range(len(t)):
            if np.isnan(B[i]).any():
                fired2.append(set()); continue
            bs = [types.SimpleNamespace(category_name=a, score=float(v)) for a, v in zip(names, B[i])]
            g2(np.zeros((4, 4, 3), np.uint8), g2.t0 + 1 + float(t[i] - t[0]), bs, (P[i][0] - c[0], P[i][1] - c[1]))
            fired2.append(set(g2.events))
        after = sum(any(gest + "_x2" in fired2[i] for i in cue) for cue in cues)
        outside = sum(gest + "_x2" in fired2[i] for i in range(len(t)) if not any(i in cue for cue in cues))
        details[gest] = dict(before=before, after=after, cues=len(cues), line=line, first=first, gap=gap,
                             halves=[round(p[0], 2) for p in pairs], pauses=[round(p[1], 2) for p in pairs],
                             outside=outside)
        report.append(tr("%s: recognised %d of %d before, %d of %d with your timing (counts from %.2f instead of "
                         "%.2f, first half up to %.1f s, pause up to %.1f s)") % (
                          describe(gest), before, len(cues), after, len(cues), line, thr, first, gap)
                      + (tr("; %d by itself outside the cues") % outside if outside else ""))
    return lines, "\n".join(report), details
