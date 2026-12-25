"""Maps for gestures the face model does not cover (it has maps for its 8 expressions only, so e.g. a nod training
added none). After a gesture's training (gesturetrain.py, protocol "gesture_train") in a
condition: a detector for it (shrunk LDA on the 51 blendshapes + face-point measures, as tryfit.py; the line keeps
99.5% of relaxed frames under it) and its map over head directions like the face model's safe zones (facemodel.ZONE_*):
reliability = share of held frames recognised - 3 x share of relaxed frames that would count as it, per direction.
Head movements (nod, shake, flicks): the map is where they were detected (each try at its head direction).
Saved per condition: config dir / gesture_maps / <condition> / <gesture>.npz. Maps only: these gestures do not act yet.
"""
import json

import numpy as np

from .collect import SESSIONS, finished
from .config import DIR
from .facemodel import ZONE_MIN_N, ZONE_PITCH, ZONE_SIGMA, ZONE_YAW
from .gesturetrain import HEAD_MOVES
from .tryfit import _features, _load

HELD_S, RELAX_S = 0.8, 1.0


FRAME_RATE = 30         # recordings run at about this many frames a second (for reporting seconds)


def neutral_for(condition, conds):
    """The relaxed-face recording every map of this condition is compared against: the newest complete
    "relaxed face, head moving" recording made in it. -> (folder, its own condition) or (None, None)."""
    from . import conditions
    for d in sorted(SESSIONS.glob("*"), reverse=True):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        if meta.get("protocol") != "face_neutral" or not finished(meta):
            continue
        if not condition or conditions.of(meta.get("posture") or {}, conds) == condition:
            return d, condition
    return None, None


def trained(condition):
    """The gestures that have a map in this condition."""
    folder = path(condition, "x").parent
    return sorted(p.stem for p in folder.glob("*.npz") if not p.stem.endswith(".tmp")) if folder.exists() else []


def refit_all(condition, conds):
    """Every map of the condition made again (after a new relaxed-face recording). -> [result text per map]."""
    return [fit(condition, g, conds) for g in trained(condition)]

def path(condition, gesture):
    from .conditions import file_name
    return DIR / "gesture_maps" / file_name(condition or "shared") / (gesture + ".npz")


def load(condition, gesture):
    p = path(condition, gesture)
    if not p.exists():
        return None
    try:
        z = np.load(p, allow_pickle=False)
        return {k: z[k] for k in z.files}
    except (OSError, ValueError):
        return None


def _dirs(meta, f):
    P = f["pose"][:, :2].astype(float)
    c = meta.get("centre") or [None, None]
    ok = ~np.isnan(P).any(1)
    centre = np.array(c, float) if None not in c else np.median(P[ok], 0)
    return P - centre


def _grid(dirs, weights_hit, dirs_neg=None, weights_neg=None):
    """Per cell: (reliability, n): weighted share recognised minus 3x weighted share of relaxed frames counted."""
    Y, Pp = np.meshgrid(ZONE_YAW, ZONE_PITCH)
    cells = np.column_stack([Y.ravel(), Pp.ravel()])

    def share(d, v):
        w = np.exp(-((cells[:, None, :] - d[None, :, :]) ** 2).sum(2) / (2 * ZONE_SIGMA ** 2))
        n = w.sum(1)
        return (w @ v) / np.maximum(n, 1e-9), n
    hit, n = share(dirs, weights_hit)
    false = np.zeros(len(cells))
    if dirs_neg is not None and len(dirs_neg):
        f_, nf = share(dirs_neg, weights_neg)
        false = np.where(nf >= ZONE_MIN_N, f_, 0.0)
    rel = np.where(n >= ZONE_MIN_N, np.clip(hit - 3 * false, 0.0, 1.0), np.nan)
    return rel.reshape(Y.shape)


def _sessions(condition, conds, gesture):
    from . import conditions
    out = []
    for d in sorted(SESSIONS.glob("*")):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        trained = meta.get("protocol") == "gesture_train" and meta.get("train") == gesture
        tried = meta.get("protocol") == "face_try" and any(x[0] == gesture for x in meta.get("plan") or ())
        if not (trained or tried):              # (try-out recordings that include it count too: centre only)
            continue
        if conditions.of(meta.get("posture") or {}, conds) == condition or (not condition):
            if finished(meta):
                out.append(d)
    return out


def fit(condition, gesture, conds):
    """Make and save the map of one gesture in one condition from its trainings. -> text (what came out)."""
    sessions = _sessions(condition, conds, gesture)
    if not sessions:
        return "no training of %s in %s yet" % (gesture, condition or "shared")
    if gesture in HEAD_MOVES:
        return _fit_head(condition, gesture, sessions)
    pos, neg, pos_d, neg_d = [], [], [], []
    names = None
    for d in sessions:
        meta, f = _load(d)
        names = [n for n in meta["blendshape_names"] if n != "_neutral"]
        X, ok = _features(meta, f, names)
        st = np.array([str(x) for x in f["step"]])
        since = f["since"]
        dirs = _dirs(meta, f)
        held = ok & (st == gesture) & (since >= HELD_S)
        rel = ok & (st == "relax") & (since >= RELAX_S)
        pos.append(X[held]); pos_d.append(dirs[held]); neg.append(X[rel]); neg_d.append(dirs[rel])
    neutral, _ = neutral_for(condition, conds)      # a relaxed face moving everywhere: false counts per direction
    if neutral is not None:
        mn, fn = _load(neutral)
        if set(names) <= set(mn.get("blendshape_names") or []):
            Xn, okn = _features(mn, fn, names)
            okn &= np.array([str(x) for x in fn["step"]]) != "wait"
            neg.append(Xn[okn]); neg_d.append(_dirs(mn, fn)[okn])
    A = np.vstack(pos)
    own = len(sessions)                             # neg: the trainings' rest frames, then the relaxed recording
    rest, rest_d = (np.vstack(neg[:own]), np.vstack(neg_d[:own])) if own else (np.zeros((0, A.shape[1])), np.zeros((0, 2)))
    other, other_d = (neg[own], neg_d[own]) if len(neg) > own else (np.zeros((0, A.shape[1])), np.zeros((0, 2)))
    left_out = 0
    if len(other) >= 20 and len(rest):
        # rest steps where the face still holds the expression are no relaxed face: measured against the relaxed
        # recording first, rest frames that already count as the gesture are left out (holding it through the
        # short rests left only its first seconds relaxed: 20% recognised instead of 90%)
        w0, thr0, _, _ = _line(A, other)
        keep = ~(((rest - w0[1]) / w0[2]) @ w0[0] > thr0)
        left_out = int((~keep).sum())
        rest, rest_d = rest[keep], rest_d[keep]
    N, N_d = np.vstack([rest, other]), np.vstack([rest_d, other_d])
    if len(A) < 20 or len(N) < 20:
        return "too little data"
    (w, mu, sd), thr, a, b = _line(A, N)
    hit = (a @ w > thr).astype(float)              # (on the training frames themselves: an optimistic share)
    false = (b @ w > thr).astype(float)
    grid = _grid(np.vstack(pos_d), hit, N_d, false)
    out = dict(grid=grid, w=w, mu=mu, sd=sd, thr=np.array(thr), recognised=np.array(hit.mean()),
               sessions=np.array(json.dumps([d.name for d in sessions])), names=np.array(names))
    _save(condition, gesture, out)
    text = "%s: %.0f%% of held frames over the line" % (gesture, 100 * hit.mean())
    if neutral is None:
        text += "; no relaxed-face recording in this condition to compare with (Maps page: Relaxed face)"
    if left_out:
        text += "; about %.0f s of the rests still looked like the gesture and were left out (relax fully in the " \
                "rests)" % (left_out / FRAME_RATE)
    return text


def _line(A, N):
    """The direction that best tells held frames A from relaxed frames N (shrunk LDA on standardised features) and
    the line on it (half way, but at least above 99.5% of the relaxed frames). -> ((w, mu, sd), line, a, b)."""
    mu, sd = np.vstack([A, N]).mean(0), np.vstack([A, N]).std(0) + 1e-6
    a, b = (A - mu) / sd, (N - mu) / sd
    C = np.cov(np.vstack([a - a.mean(0), b - b.mean(0)]).T) + 0.3 * np.eye(a.shape[1])
    w = np.linalg.solve(C, a.mean(0) - b.mean(0))
    thr = max((a.mean(0) + b.mean(0)) @ w / 2, float(np.quantile(b @ w, 0.995)))
    return (w, mu, sd), thr, a, b


def _fit_head(condition, gesture, sessions):
    from .experimental import Flick, NodShake
    tries_d, tries_hit = [], []
    for d in sessions:
        meta, f = _load(d)
        st = np.array([str(x) for x in f["step"]])
        P, t = f["pose"], f["t"]
        dirs = _dirs(meta, f)
        idx = np.where(st == gesture)[0]
        runs, cur = [], [idx[0]] if len(idx) else []
        for i in idx[1:]:
            if i == cur[-1] + 1:
                cur.append(i)
            else:
                runs.append(cur)
                cur = [i]
        if cur:
            runs.append(cur)
        for r in runs:                          # each try: detected? at its (median) head direction
            ns, fl, got = NodShake(), Flick(), False
            for i in r + list(range(r[-1] + 1, min(r[-1] + 12, len(t)))):   # (a flick is confirmed a moment later)
                p = P[i]
                if np.isnan(p).any():
                    continue
                v = ns(float(p[0]), float(p[1]), float(t[i]))
                fz = fl(float(p[0]), float(p[1]), float(t[i]))
                got |= (gesture == "Nod" and v[0] >= 1) or (gesture == "Shake" and v[1] >= 1) or fz == gesture
            dd = dirs[r]
            tries_d.append(np.nanmedian(dd, 0))
            tries_hit.append(1.0 if got else 0.0)
    D = np.repeat(np.array(tries_d), 30, axis=0)    # each try counts like ~1 s of frames
    H = np.repeat(np.array(tries_hit), 30)
    grid = _grid(D, H)
    out = dict(grid=grid, recognised=np.array(np.mean(tries_hit)),
               sessions=np.array(json.dumps([d.name for d in sessions])))
    _save(condition, gesture, out)
    return "%s: %d of %d tries detected" % (gesture, int(sum(tries_hit)), len(tries_hit))


def _save(condition, gesture, data):
    p = path(condition, gesture)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.stem + ".tmp.npz")
    np.savez(tmp, **data)
    tmp.replace(p)
