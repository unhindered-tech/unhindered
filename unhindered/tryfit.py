"""After a "Try new expressions" recording: fit a detector per candidate and test it, automatically after the
training round. Per candidate a shrunk
LDA on the 51 blendshapes plus 10 face-point measures, learned from the first round of holds and tested on the second;
negatives: relaxed frames, the other candidates, the existing expressions of the latest face recording; the line keeps
99.5% of the negatives under it. Also: how often it would start by itself in everyday recordings (runs >= 0.25 s).
Same method as the first manual analysis of a try-out recording. Results only: nothing is changed.
"""
import json

import numpy as np

from .collect import SESSIONS
from .experimental import Flick, NodShake

HEAD_MOVES = ("Nod", "Shake", "Flick_Left", "Flick_Right", "Flick_Up", "Flick_Down")   # from head angles, not the face
RUN_FRAMES = 7              # everyday: a start = this many frames in a row over the line (~0.25 s)


def _everyday(meta):
    """Finished recordings that count as everyday use: not the cued ones (face gestures, try-outs, doubles, gesture
    training), where the gestures are made on purpose."""
    from .collect import finished
    p = str(meta.get("protocol", ""))
    return finished(meta) and not (p.startswith("face") or p in ("doubles", "gesture_train"))


def _load(d):
    meta = json.loads((d / "meta.json").read_text())
    return meta, np.load(d / "frames.npz", allow_pickle=True)


def _mesh(L, size):
    px = L[..., :2] * np.array(size)
    fh = np.linalg.norm(px[:, 10] - px[:, 152], axis=1)
    fh = np.where(fh > 0, fh, np.nan)
    w = lambda a, b: np.linalg.norm(px[:, a] - px[:, b], axis=1) / fh
    z = L[..., 2]
    return np.column_stack([w(123, 352), w(192, 416), w(234, 454), w(168, 352), w(168, 123), w(61, 291), w(13, 14),
                            (z[:, 205] + z[:, 425]) / 2 - z[:, 1], z[:, 205] - z[:, 1], z[:, 425] - z[:, 1]])


def _features(meta, f, names):
    B = f["blendshapes"][:, [meta["blendshape_names"].index(n) for n in names]].astype(float)
    L = f["landmarks"]
    X = np.hstack([B, _mesh(L, meta.get("image_size") or [640, 480])])
    return X, ~np.isnan(X).any(1)


def analyze(session, progress=None):
    """-> list of dict(name, recognised, everyday_per_min, confused: {name: share}) and the nod/shake results."""
    meta, f = _load(session)
    names = [n for n in meta["blendshape_names"] if n != "_neutral"]
    X, ok = _features(meta, f, names)
    st = np.array([str(x) for x in f["step"]])
    since, t = f["since"], f["t"]
    cands = [s for s in dict.fromkeys(st) if s not in ("relax", "wait")]
    rnd, seen, prev = np.zeros(len(st), int), {}, None
    for i in range(len(st)):
        if st[i] != prev and st[i] in cands:
            seen[st[i]] = seen.get(st[i], 0) + 1
        prev = st[i]
        rnd[i] = seen.get(st[i], 0) if st[i] in cands else 0
    held = ok & (since >= 0.8)
    relax = ok & (st == "relax") & (since >= 1.0)
    half = t < t[len(t) // 2]
    from .collect import finished
    # existing expressions (latest face recording) and everyday recordings
    Xf = stf = None
    for d in sorted(SESSIONS.glob("*"), reverse=True):
        try:
            mf, ff = _load(d)
        except (OSError, ValueError):
            continue
        if mf.get("protocol") == "face" and finished(mf) and set(names) <= set(mf.get("blendshape_names") or []):
            Xf, okf = _features(mf, ff, names)
            stf = np.array([str(x) for x in ff["step"]])
            heldf = okf & (ff["since"] >= 1.0) & (stf != "relax")
            Xf, stf = Xf[heldf], stf[heldf]
            break
    every, every_s = [], 0.0
    for d in sorted(SESSIONS.glob("*")):
        try:
            me, fe = _load(d)
        except (OSError, ValueError):
            continue
        if not _everyday(me) or not set(names) <= set(me.get("blendshape_names") or []) or "landmarks" not in fe.files:
            continue
        Xe, oke = _features(me, fe, names)
        every.append((Xe, oke))
        every_s += float(fe["t"][-1] - fe["t"][0])
    out = []
    for k, c in enumerate(cands):
        if progress:
            progress(k, len(cands))
        if c in HEAD_MOVES:
            continue
        A = X[held & (st == c) & (rnd == 1)]
        negs = [X[(relax & half) | (held & (st != c) & (rnd == 1))]] + ([Xf[::2]] if Xf is not None else [])
        N = np.vstack(negs)
        if len(A) < 10:
            out.append(dict(name=c, recognised=None, everyday_per_min=None, confused={}))
            continue
        mu, sd = np.vstack([A, N]).mean(0), np.vstack([A, N]).std(0) + 1e-6
        a, b = (A - mu) / sd, (N - mu) / sd
        C = np.cov(np.vstack([a - a.mean(0), b - b.mean(0)]).T) + 0.3 * np.eye(a.shape[1])
        w = np.linalg.solve(C, a.mean(0) - b.mean(0))
        thr = max((a.mean(0) + b.mean(0)) @ w / 2, float(np.quantile(b @ w, 0.995)))
        s = ((X - mu) / sd) @ w
        test = held & (st == c) & (rnd == 2)
        confused = {}
        other = (relax & ~half) | (held & (st != c) & (rnd == 2))
        for o in cands + ["relax"]:
            m_ = other & (st == o)
            if o != c and m_.any() and np.mean(s[m_] > thr) > 0.1:
                confused[o] = float(np.mean(s[m_] > thr))
        if Xf is not None:
            sf = ((Xf - mu) / sd) @ w
            for g in sorted(set(stf)):
                r = float(np.mean(sf[stf == g] > thr))
                if r > 0.1:
                    confused[g] = r
        starts = 0
        for Xe, oke in every:
            over = (((np.nan_to_num(Xe) - mu) / sd) @ w > thr) & oke
            run = 0
            for v in over:
                run = run + 1 if v else 0
                starts += run == RUN_FRAMES
        out.append(dict(name=c, recognised=float(np.mean(s[test] > thr)) if test.any() else None,
                        everyday_per_min=starts / (every_s / 60) if every_s else None, confused=confused))
    # head movements (nod, shake, flicks): their detectors on the cued holds and in everyday recordings
    P = f["pose"]

    def detect(Pe, te):
        """-> {name: count of starts} over one stretch of head angles."""
        ns, fl, was, counts = NodShake(), Flick(), (False, False), {}
        for i in range(len(te)):
            p = Pe[i]
            y, pi = (None, None) if np.isnan(p).any() else (float(p[0]), float(p[1]))
            v = ns(y, pi, float(te[i]))
            for name, k in (("Nod", 0), ("Shake", 1)):
                if v[k] >= 1 and not was[k]:
                    counts[name] = counts.get(name, 0) + 1
            was = (v[0] >= 1, v[1] >= 1)
            got = fl(y, pi, float(te[i]))
            if got:
                counts[got] = counts.get(got, 0) + 1
        return counts
    heads = {}
    for c in HEAD_MOVES:
        if c not in cands:
            continue
        hits, wrong = [], {}
        for r in (1, 2):
            sel = np.where((st == c) & (rnd == r))[0]
            got = detect(P[sel], t[sel]) if len(sel) else {}
            hits.append(got.get(c, 0) >= 1)
            for k, v in got.items():
                if k != c:
                    wrong[k] = wrong.get(k, 0) + v
        heads[c] = {"hits": hits, "confused": wrong}
    counts = {}
    for d in sorted(SESSIONS.glob("*")):
        try:
            me, fe = _load(d)
        except (OSError, ValueError):
            continue
        if not _everyday(me) or "pose" not in fe.files:
            continue
        for k, v in detect(fe["pose"], fe["t"]).items():
            counts[k] = counts.get(k, 0) + v
    if every_s:
        for c in heads:
            heads[c]["per_min"] = counts.get(c, 0) / (every_s / 60)
    return out, heads, every_s / 60
