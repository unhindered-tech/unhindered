"""Face gestures fitted to you, from a face recording (--collect face / Training page).

Why (measured on a face recording): the fixed per-blendshape thresholds did
not fit: the right wink scored 0.34 (threshold 0.4: never on), the relaxed brows read as Frown 0.56-0.70,
Smile and Mouth_Right overlapped other gestures, and cheekPuff was 0 in every frame (puffing moves no
face point either: cheek widths +1% vs 4% normal spread; puff is not detectable with this model).
A classifier on all 51 blendshapes, one class per gesture + "relax" + "Mouth_Open", learned from one
half of the recording and tested on the other: Brows_Up, Frown, Kiss, Wink_Right, Mouth_Left 100%,
Mouth_Right 96%, Wink_Left 86%, Smile 59% of frames; on 9 earlier sessions (~30 min of normal use) no
false triggers except Smile during the bricks game (kids around: likely real smiles).

Model: blendshapes standardised, class centroids, one shared covariance (shrunk: few holds); a frame
is the class with the smallest Mahalanobis distance. Also stored: how far each gesture moves the head
(median yaw/pitch during the hold vs the relax before it), for the head-movement correction.
Saved to ~/.config/unhindered/face_model.npz (personal, like calibration.toml; all profiles).
"""
import json
from pathlib import Path

import numpy as np

from .config import DIR

PATH = DIR / "face_model.npz"
GESTURES = ("Brows_Up", "Frown", "Kiss", "Smile", "Wink_Left", "Wink_Right", "Mouth_Left", "Mouth_Right")
CLASSES = ("relax",) + GESTURES + ("Mouth_Open",)
SHRINK = 0.3                    # added to the covariance diagonal (standardised units)
SETTLED_S, RELAX_SETTLED_S = 0.8, 1.0


def _load_session(path):
    path = Path(path)
    meta = json.loads((path / "meta.json").read_text())
    f = np.load(path / "frames.npz")
    return meta, f


MOUTHS = ("Kiss", "Smile", "Mouth_Left", "Mouth_Right", "Mouth_Open")
UPPER = ("Brows_Up", "Frown", "Wink_Left", "Wink_Right")
COMBOS = tuple("%s+%s" % (a, b) for a in UPPER for b in MOUTHS)
MARGIN = 10.0           # a gesture counts when it is this much nearer than a relaxed face (squared distance)
EXTRA_RELAX = 1500      # frames of earlier normal-use sessions added as "relax"
# Why: gestures must work at the same time (open mouth to click/drag + eyebrows to move the touchpad); one class
# per frame could not do that. Combination classes
# made from real frames (the brows/eyes of one gesture + the mouth of another) were recognised 100%
# (median, half/half test). Plain argmin had 3.9 false triggers per minute in normal sessions (not the
# "almost none" reported before: that was measured with a margin the app never had); with MARGIN 10 and
# earlier sessions as extra relaxed faces: 1.2/min on sessions not trained on, singles 95-100% except
# Smile ~55% and Wink_Left ~81%. The app now decides by strength per expression (settable
# thresholds) + rules instead (strength_weights).


def _cols(names, prefixes):
    return [i for i, n in enumerate(names) if n.startswith(prefixes)]


def _splice(X, step, sel, names, rng, n=60):
    """Combination examples: the brows (or eyes) of an upper-face gesture frame + the rest of a mouth
    gesture frame. Region scores are nearly independent, so this is what doing both looks like."""
    # the whole upper face (brows + eyes: the part strength_weights reads for these gestures)
    region = dict.fromkeys(UPPER, _cols(names, ("brow", "eye")))
    out, lab = [], []
    for combo in COMBOS:
        a, b = combo.split("+")
        A, B = X[sel & (step == a)], X[sel & (step == b)]
        if not len(A) or not len(B):
            continue
        i, j = rng.integers(len(A), size=n), rng.integers(len(B), size=n)
        Z = B[j].copy()
        Z[:, region[a]] = A[i][:, region[a]]
        out.append(Z)
        lab += [combo] * n
    return (np.vstack(out), np.array(lab)) if out else (np.zeros((0, X.shape[1])), np.array([], str))


def _relax_from_sessions(names, skip, rng):
    """Normal faces from earlier recordings (not face recordings) as extra "relax" examples."""
    from .collect import SESSIONS, finished
    frames = []
    for d in sorted(SESSIONS.glob("*")):
        if d.name == skip:
            continue
        try:
            meta = json.loads((d / "meta.json").read_text())
            if str(meta.get("protocol")).startswith("face") or meta.get("blendshape_names") is None or \
                    not finished(meta):
                continue
            all_names = meta["blendshape_names"]
            Xs = np.load(d / "frames.npz")["blendshapes"].astype(float)
        except (OSError, ValueError, KeyError):
            continue
        if not set(names) <= set(all_names):
            continue
        Xs = Xs[:, [all_names.index(n) for n in names]]
        frames.append(Xs[~np.isnan(Xs).any(1)])
    if not frames:
        return np.zeros((0, len(names)))
    A = np.vstack(frames)
    return A[rng.choice(len(A), size=min(EXTRA_RELAX, len(A)), replace=False)]


BLINK_BOTH = 0.4            # "both eyes closing": eyeBlinkLeft and eyeBlinkRight both over this (everyday recordings)


def _blink_frames(names, skip):
    """Frames of everyday recordings (not face recordings) with both eyes closing: blinks, eyes shut."""
    from .collect import SESSIONS, finished
    out = []
    for d in sorted(SESSIONS.glob("*")):
        if d.name == skip:
            continue
        try:
            meta = json.loads((d / "meta.json").read_text())
            if str(meta.get("protocol")).startswith("face") or meta.get("blendshape_names") is None or \
                    not finished(meta):
                continue
            all_names = meta["blendshape_names"]
            Xs = np.load(d / "frames.npz")["blendshapes"].astype(float)
        except (OSError, ValueError, KeyError):
            continue
        if not set(names) <= set(all_names):
            continue
        Xs = Xs[:, [all_names.index(n) for n in names]]
        Xs = Xs[~np.isnan(Xs).any(1)]
        il, ir = names.index("eyeBlinkLeft"), names.index("eyeBlinkRight")
        out.append(Xs[(Xs[:, il] > BLINK_BOTH) & (Xs[:, ir] > BLINK_BOTH)])
    return np.vstack(out) if out else np.zeros((0, len(names)))


def blink_gate(winks, blinks):
    """Per wink: a direction (shrunk LDA over all blendshapes) that tells that wink from both eyes closing (both eyes
    closed was read as a wink: one eye can read more closed than the other in a blink, so the wink strengths are
    not about equal and the Wink_Left|Wink_Right rule lets a wink through). Tested on sessions it did not learn
    from: both-closed rejected 83-100%, wink frames kept 70-94%.
    winks: {gesture: frames}; -> (mu, sd, w, thr) arrays, one row per wink in WINKS, or None."""
    rows = []
    for g in WINKS:
        A = winks.get(g)
        if A is None or len(A) < 30 or len(blinks) < 30:
            return None
        mu = np.vstack([A, blinks]).mean(0)
        sd = np.vstack([A, blinks]).std(0) + 1e-3
        a, b = (A - mu) / sd, (blinks - mu) / sd
        C = np.cov(np.vstack([a - a.mean(0), b - b.mean(0)]).T) + 0.5 * np.eye(a.shape[1])
        w = np.linalg.solve(C, a.mean(0) - b.mean(0))
        mid = float((a.mean(0) + b.mean(0)) @ w / 2)
        rows.append((mu, sd, w, max(mid, float(np.quantile(a @ w, 1.0 - BLINK_KEEP)))))   # (see BLINK_KEEP)
    return tuple(np.array(x) for x in zip(*rows))


WINKS = ("Wink_Left", "Wink_Right")
BLINK_KEEP = 0.9            # the line keeps at least this share of the cued wink frames a wink (else: halfway)


POSE_CLIP = (40.0, 25.0)    # yaw, pitch (degrees from where you look at the screen centre): the most ever used; a
                            # model also keeps the range its data covered (pose_range) and never goes past that


def _clip(yaw, pitch, rng=None):
    lo_y, hi_y, lo_p, hi_p = rng if rng is not None else (-POSE_CLIP[0], POSE_CLIP[0], -POSE_CLIP[1], POSE_CLIP[1])
    return np.clip(yaw, lo_y, hi_y), np.clip(pitch, lo_p, hi_p)


def pose_feats(yaw, pitch, rng=None):
    """Head direction -> the terms the relaxed-face curve uses (0 at the centre), within rng."""
    y, p = _clip(yaw, pitch, rng)
    yr, yl, pu, pd = np.maximum(y, 0), np.minimum(y, 0), np.maximum(p, 0), np.minimum(p, 0)
    # each side its own straight + curved part (a face turned left is not the mirror of one turned right)
    return np.stack([yr, yl, pu, pd, yr * yr / 10, yl * yl / 10, pu * pu / 10, pd * pd / 10, y * p / 10], -1)


def _pose_feats_v1(yaw, pitch, rng=None):
    """The first curve's terms (older model files: 5 rows)."""
    y, p = _clip(yaw, pitch, rng)
    return np.stack([y, p, y * y / 10, p * p / 10, y * p / 10], -1)


def dir_feats(yaw, pitch, rng=None):
    """Head direction -> the terms of the per-expression change: one per side (left, right, up, down), because a
    face turned left is not the mirror of one turned right (in an angled recording a shared linear term
    made looking left worse, relaxed read as expressions 61% there)."""
    y, p = _clip(yaw, pitch, rng)
    return np.stack([np.maximum(y, 0), np.minimum(y, 0), np.maximum(p, 0), np.minimum(p, 0)], -1)


DIR_RIDGE = 50.0            # pose_dirs: shrinks the per-expression side terms (only ~3 s per expression and side)
MIN_BIN_CLEAN = 30          # pose_curve: frames of clean relaxed data that make a head-direction bin count


def pose_curve(names, mu, sd, skip=(), min_bin=150, extra=None):
    """How a relaxed face's blendshapes change with head direction (looking down read as a frown and looking up
    made a frown hard to trigger; in 55k frames of normal use the relaxed Frown strength
    went 0.67 looking down 6-12 deg, 0.11 ahead, -0.19 looking up). From the normal-use recordings (head relative to
    each session's usual direction): medians per head-direction bin (robust to the odd gesture), then a weighted
    least-squares fit of pose_feats. Returns (coefficients 5 x blendshapes in standardised units, the head range
    [yaw min, max, pitch min, max] the data covers) or None."""
    from .collect import SESSIONS, finished
    Z, P, clean = [], [], []
    for d in sorted(SESSIONS.glob("*")):
        if d.name in skip:
            continue
        try:
            meta = json.loads((d / "meta.json").read_text())
            if str(meta.get("protocol")).startswith("face") or not set(names) <= set(meta.get("blendshape_names") or ()) \
                    or not finished(meta):
                continue
            f = np.load(d / "frames.npz")
            X = f["blendshapes"].astype(float)[:, [meta["blendshape_names"].index(n) for n in names]]
            pose = f["pose"][:, :2].astype(float)
        except (OSError, ValueError, KeyError):
            continue
        ok = ~np.isnan(X).any(1) & ~np.isnan(pose).any(1)
        if ok.sum() < 300:
            continue
        Z.append((X[ok] - mu) / sd)
        P.append(pose[ok] - np.median(pose[ok], 0))
        clean.append(np.zeros(ok.sum(), bool))
    for ex in extra or ():                      # clean relaxed faces with known head direction (neutral recording,
        Z.append((ex[0] - mu) / sd)             # the relaxed moments of the angled one): (blendshapes, direction)
        P.append(ex[1])
        clean.append(np.ones(len(ex[0]), bool))
    if not Z:
        return None
    Z, P, clean = np.vstack(Z), np.vstack(P), np.concatenate(clean)
    by = np.floor(np.clip(P[:, 0], -POSE_CLIP[0], POSE_CLIP[0] - 1e-6) / 2.5)
    bp = np.floor(np.clip(P[:, 1], -POSE_CLIP[1], POSE_CLIP[1] - 1e-6) / 1.5)
    rows, meds, wts = [], [], []
    for key in set(zip(by, bp)):
        sel = (by == key[0]) & (bp == key[1])
        if sel.sum() >= min_bin or (sel & clean).sum() >= MIN_BIN_CLEAN:   # far turns: only clean data there
            rows.append(np.median(P[sel], 0))
            meds.append(np.median(Z[sel], 0))
            wts.append(np.sqrt(sel.sum()))
    if len(rows) < 12:
        return None
    rows = np.array(rows)
    rng = (rows[:, 0].min(), rows[:, 0].max(), rows[:, 1].min(), rows[:, 1].max())   # where there is data
    F = np.column_stack([np.ones(len(rows)), pose_feats(*rows.T, rng)])
    w = np.array(wts)[:, None]
    coef = np.linalg.lstsq(F * w, np.array(meds) * w, rcond=None)[0]
    return coef[1:], np.array(rng)              # without the intercept: the shift from the centre


FOLD_S = 5.0                # zone maps: recordings split into alternating blocks of this many seconds


def _fold(t, fold):
    """Frames of one half (alternating FOLD_S blocks) or all (fold None)."""
    return np.ones(len(t), bool) if fold is None else (np.floor((t - t[0]) / FOLD_S) % 2) == fold


def pose_dirs(model, names, classes, curve, rng, sessions, X0, step0, settled0, pose0, fold=None):
    """How each expression's look changes with head direction (beyond what a relaxed face does: pose_curve), from
    the angled face recording (each expression at the left/right/top/bottom edge), the "expression while moving"
    tests (one expression held while the head moves everywhere) and the face recording (looking ahead). Per
    gesture a linear change per degree towards each side (dir_feats: 4 x blendshapes, standardised units,
    ridge-shrunk). Example: a kiss with the head turned right reads partly as Mouth_Right."""
    Xs, sts, sns, Ps = [], [], [], []
    for ses in sessions:
        try:
            meta, f = _load_session(ses)
            an = meta.get("blendshape_names") or []
            X = f["blendshapes"].astype(float)[:, [an.index(n) for n in names]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        P = f["pose"][:, :2].astype(float)
        c = meta.get("centre") or [None, None]
        keep = _fold(f["t"], fold)
        Xs.append(X[keep])
        sts.append(f["step"].astype(str)[keep])
        sns.append(f["since"][keep])
        Ps.append((P - (np.array(c, float) if None not in c else np.nanmedian(P, 0)))[keep])
    if not Xs:
        return None
    X, st, sn, P = np.vstack(Xs), np.concatenate(sts), np.concatenate(sns), np.vstack(Ps)
    ok0 = settled0 & ~np.isnan(pose0).any(1)
    P0 = pose0 - np.nanmedian(pose0[ok0 & (step0 == "relax")], 0)        # looking ahead: its relaxed head = centre
    mu, sd, cents = model["mu"], model["sd"], model["cents"]
    relax = cents[classes.index("relax")]
    E = np.zeros((len(GESTURES), 4, len(names)))
    for k, g in enumerate(GESTURES):
        sel = (st == g) & (sn >= SETTLED_S) & ~np.isnan(X).any(1) & ~np.isnan(P).any(1)
        sel0 = ok0 & (step0 == g)
        if sel.sum() < 20:
            continue
        Z = np.vstack([(X[sel] - mu) / sd, (X0[sel0] - mu) / sd])
        PP = np.vstack([P[sel], P0[sel0]])
        R = Z - relax - pose_feats(*PP.T, rng) @ curve - (cents[classes.index(g)] - relax)
        A = dir_feats(*PP.T, rng)
        E[k] = np.linalg.solve(A.T @ A + DIR_RIDGE * np.eye(4), A.T @ R)    # ridge: little data per gesture
    return E


def _angle_relax(names, ang):
    """The relaxed moments of the angled recording (between its expressions, head at an edge)."""
    try:
        meta, f = _load_session(ang)
        an = meta["blendshape_names"]
        X = f["blendshapes"].astype(float)[:, [an.index(n) for n in names]]
        P = f["pose"][:, :2].astype(float)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    sel = (f["step"].astype(str) == "relax") & (f["since"] >= RELAX_SETTLED_S) & ~np.isnan(X).any(1) & ~np.isnan(P).any(1)
    c = meta.get("centre") or [None, None]
    centre = np.array(c, float) if None not in c else np.median(P[sel], 0)
    return (X[sel], P[sel] - centre) if sel.sum() >= 30 else None


ZONE_YAW = np.arange(-45.0, 45.1, 5.0)     # zone maps: grid of head directions (deg from the screen centre)
ZONE_PITCH = np.arange(-20.0, 45.1, 5.0)
ZONE_SIGMA = 6.0                            # deg: how far a recorded frame counts around itself
ZONE_MIN_N = 5.0                            # weighted frames a grid cell needs (else: no data)
ZONE_COLS = 4 + 2 * len(GESTURES)           # label (gesture index, -1 relaxed), yaw, pitch, speed, plain x8, turned x8


def _batch(fmodel, X, P, turned):
    """strengths() for many frames at once: (frames x gestures)."""
    m = fmodel.m
    z = (X - m["mu"]) / m["sd"] - fmodel.relax
    if fmodel.curve is not None:
        feats = _pose_feats_v1 if fmodel.curve.shape[0] == 5 else pose_feats
        z = z - feats(P[:, 0], P[:, 1], fmodel.rng) @ fmodel.curve
    out = np.column_stack([z @ fmodel.w[g] for g in GESTURES])
    if turned and fmodel.dirs is not None:
        D = dir_feats(P[:, 0], P[:, 1], fmodel.rng)
        for k, g in enumerate(GESTURES):
            cols, inv = fmodel.regions["up" if g in UPPER else "low"]
            d = (fmodel.diff[g] + D @ fmodel.dirs[k])[:, cols]
            w = d @ inv.T
            out[:, k] = np.einsum("ij,ij->i", z[:, cols], w) / np.maximum(np.einsum("ij,ij->i", d, w), 1e-9)
    return out


def zone_frames(model, names, classes, curve, rng, used, neutral, X0, step0, settled0, pose0):
    """Per-expression safe zones: some expressions cannot be made or read at some head angles, so the maps show
    where each is likely to work and where it is likely to fail, as a gradient that depends on the person's training
    data, the setup and the light. The frames of the angled / moving / neutral recordings,
    each scored by side terms learned from the OTHER half of the recordings (alternating FOLD_S blocks), so the maps
    are not flattered by having learned those frames. Rows: label, yaw, pitch, speed, plain and side-corrected
    strengths (ZONE_COLS); zone_grid() turns them into maps for the current thresholds and switches."""
    halves = [pose_dirs(model, names, classes, curve, rng, used, X0, step0, settled0, pose0, fold=k) for k in (0, 1)]
    rows = []
    for ses in list(used) + list(neutral):
        try:
            meta, f = _load_session(ses)
            an = meta["blendshape_names"]
            X = f["blendshapes"].astype(float)[:, [an.index(n) for n in names]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        st, sn, t = f["step"].astype(str), f["since"], f["t"]
        P = f["pose"][:, :2].astype(float)
        c = meta.get("centre") or [None, None]
        P = P - (np.array(c, float) if None not in c else np.nanmedian(P, 0))
        speed = np.r_[0.0, np.hypot(*np.diff(P, axis=0).T) / np.maximum(np.diff(t), 1e-3)]
        label = np.array([GESTURES.index(x) if x in GESTURES else -1 for x in st], float)
        if meta.get("protocol") == "face_moving":   # its rests follow a held expression (still letting go): only
            label[label < 0] = -2                   # the relaxed recordings count as relaxed
        use = ~np.isnan(X).any(1) & ~np.isnan(P).any(1) & (((label == -1) & (sn >= RELAX_SETTLED_S))
                                                           | ((label >= 0) & (sn >= SETTLED_S)))
        for k in (0, 1):
            sel = use & _fold(t, k)
            if not sel.any() or halves[1 - k] is None:
                continue
            fmodel = FaceModel(m=dict(model, pose_curve=curve, pose_range=np.array(rng), pose_dirs=halves[1 - k]))
            rows.append(np.column_stack([label[sel], P[sel], speed[sel], _batch(fmodel, X[sel], P[sel], False),
                                         _batch(fmodel, X[sel], P[sel], True)]))
    return np.vstack(rows).astype(np.float32) if rows else None


def zone_grid(zone, k, thr, turned, gate):
    """Map of expression k (index in GESTURES) over ZONE_YAW x ZONE_PITCH for these settings: (reliability 0..1,
    nan = no data; recognised share; false share). Reliability = recognised - 3 x false (clipped)."""
    lab, yaw, pitch, speed = zone[:, 0], zone[:, 1], zone[:, 2], zone[:, 3]
    plain, side = zone[:, 4 + k], zone[:, 4 + len(GESTURES) + k]
    s = np.where((plain >= 0.5 * thr) & turned, side, plain) if turned else plain
    on = s >= thr
    slow = speed <= (gate if gate > 0 else 1e9)
    Y, Pp = np.meshgrid(ZONE_YAW, ZONE_PITCH)
    out = []
    for which in (lab == k, lab == -1):
        sel = which & slow
        w = np.exp(-((Y.ravel()[:, None] - yaw[sel]) ** 2 + (Pp.ravel()[:, None] - pitch[sel]) ** 2) / (2 * ZONE_SIGMA ** 2))
        n = w.sum(1)
        out.append(((w @ on[sel]) / np.maximum(n, 1e-9)).reshape(Y.shape))
        out.append(n.reshape(Y.shape))
    hit, nh, false, nf = out
    false = np.where(nf >= ZONE_MIN_N, false, 0.0)
    rel = np.where(nh >= ZONE_MIN_N, np.clip(hit - 3 * false, 0.0, 1.0), np.nan)
    return rel, np.where(nh >= ZONE_MIN_N, hit, np.nan), np.where(nf >= ZONE_MIN_N, false, np.nan)


def zone_at(grid, yaw, pitch):
    """The map value at a head direction (nearest cell; nan outside the grid or without data)."""
    i = int(round((pitch - ZONE_PITCH[0]) / 5.0))
    j = int(round((yaw - ZONE_YAW[0]) / 5.0))
    if 0 <= i < grid.shape[0] and 0 <= j < grid.shape[1]:
        return float(grid[i, j])
    return float("nan")


def _neutral_frames(names, sessions):
    """Relaxed-face frames with the head moving (the "neutral, head moving" recording, ui/facerec.py) -> blendshapes
    and head direction from the centre (the recording's calibrated centre, else its median)."""
    Xs, Ps = [], []
    for d in sessions:
        try:
            meta, f = _load_session(d)
            an = meta["blendshape_names"]
            X = f["blendshapes"].astype(float)[:, [an.index(n) for n in names]]
            P = f["pose"][:, :2].astype(float)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        ok = ~np.isnan(X).any(1) & ~np.isnan(P).any(1)
        if meta.get("protocol") == "face_neutral":
            ok &= f["step"].astype(str) != "wait"
        c = meta.get("centre") or [None, None]
        centre = np.array(c, float) if None not in c else np.median(P[ok], 0)
        Xs.append(X[ok])
        Ps.append(P[ok] - centre)
    if not Xs:
        return None
    return np.vstack(Xs), np.vstack(Ps)


def fit(session, neutral=None, curve_skip=()):
    """Learn from a face recording folder. Returns (model dict, report text). neutral: recordings of a relaxed face
    with the head moving (default: the newest "face_neutral" recording): they teach the relaxed face per head
    direction and that moving is no expression (without them a relaxed face moving about triggered expressions).
    curve_skip: recordings the head-direction curve must not learn from (tests)."""
    meta, f = _load_session(session)
    if meta.get("protocol") != "face":
        raise ValueError("not a face recording: %s" % session)
    all_names = meta["blendshape_names"]
    keep = [i for i, n in enumerate(all_names) if n != "_neutral"]
    names = [all_names[i] for i in keep]
    step, since, t = f["step"].astype(str), f["since"], f["t"]
    X = f["blendshapes"].astype(float)[:, keep]
    ok = ~np.isnan(X).any(1)
    settled = ok & (((step != "relax") & (since >= SETTLED_S)) | ((step == "relax") & (since >= RELAX_SETTLED_S)))
    use = settled & np.isin(step, CLASSES)
    missing = [c for c in CLASSES if not (use & (step == c)).any()]
    if missing:
        raise ValueError("the recording has no settled frames for %s" % ", ".join(missing))
    rng = np.random.default_rng(0)
    extra = _relax_from_sessions(names, Path(session).name, rng)
    classes = list(CLASSES) + list(COMBOS)

    def data(sel):
        Xc, yc = _splice(X, step, sel & settled, names, rng)
        return (np.vstack([X[use & sel], Xc, extra]),
                np.concatenate([step[use & sel], yc, np.array(["relax"] * len(extra))]))
    # check: learn from one half, test on the other (singles and combinations)
    half = np.where(t < t[len(t) // 2], 1, 2)
    per = {}
    for tr, te in ((1, 2), (2, 1)):
        Xa, ya = data(half == tr)
        Xb, yb = _test_data(X, step, use, settled, half == te, names, rng)
        present = [c for c in classes if (ya == c).any()]
        if len(present) == len(classes):
            m = _fit(Xa, ya, names, classes)
            W = strength_weights(m, names, classes)
            Z = (Xb - m["mu"]) / m["sd"] - m["cents"][0]
            S = {g: Z @ w for g, w in W.items()}
            # as the app decides: default thresholds and rules (Mouth_Open: the calibrated mouth in the app)
            got = [decide({g: v[i] for g, v in S.items()}) | ({"Mouth_Open"} if S["Mouth_Open"][i] >= 0.5 else set())
                   for i in range(len(Xb))]
            for c in classes:
                if (yb == c).any():
                    want = set(c.split("+")) - {"relax"}
                    per.setdefault(c, []).append(np.mean([(want <= o if want else not o) for o, y in zip(got, yb) if y == c]))
    Xa, ya = data(np.ones(len(t), bool))
    model = _fit(Xa, ya, names, classes)
    if neutral is None:
        latest_n = latest("face_neutral")
        neutral = [latest_n] if latest_n is not None else []
    ang = latest("face_angles")
    extra = [x for x in (_neutral_frames(names, neutral) if neutral else None,
                         _angle_relax(names, ang) if ang is not None else None) if x is not None]
    pc = pose_curve(names, model["mu"], model["sd"], skip=(Path(session).name,) + tuple(curve_skip), extra=extra)
    curve, rng = pc if pc is not None else (None, None)
    if curve is not None and extra:
        # the clean relaxed frames as relaxed faces "seen from the centre" (head-direction part taken off): the
        # model then learns that the rest of what moving does to the face is no expression (test on old
        # recordings with a moving head: false triggers 1.65 -> 0.48 per minute, expressions kept)
        sd_old = model["sd"]
        Xn = np.vstack([x[0] - sd_old * (pose_feats(*x[1].T, rng) @ curve) for x in extra])
        model = _fit(np.vstack([Xa, Xn]), np.concatenate([ya, np.array(["relax"] * len(Xn))]), names, classes)
        curve = curve * sd_old / model["sd"]
        model["neutral_sessions"] = np.array([Path(d).name for d in neutral])
    if curve is not None:
        model["pose_curve"], model["pose_range"] = curve, rng
        moving = latest_moving()
        if ang is not None or moving:
            used = ([ang] if ang is not None else []) + moving
            E = pose_dirs(model, names, classes, curve, rng, used, X, step, settled, f["pose"][:, :2].astype(float))
            if E is not None:
                model["pose_dirs"], model["angles_session"] = E, np.array([d.name for d in used])
                zone = zone_frames(model, names, classes, curve, rng, used, neutral or [], X, step, settled,
                                   f["pose"][:, :2].astype(float))
                if zone is not None:
                    model["zone"] = zone
                    model["zone_setup"] = np.array(json.dumps(sorted({json.dumps(_setup(d), sort_keys=True)
                                                                     for d in used})))
    # both eyes closed is no wink: cued winks (this recording + the "wink while moving" tests) vs everyday blinks
    winks = {g: [X[settled & (step == g)]] for g in WINKS}
    for d in latest_moving():
        try:
            mmeta, mf = _load_session(d)
            if mmeta.get("expression") in WINKS and mmeta.get("blendshape_names") is not None:
                Xm = mf["blendshapes"].astype(float)[:, [mmeta["blendshape_names"].index(n) for n in names]]
                sm = mf["step"].astype(str)
                winks[mmeta["expression"]].append(Xm[(sm == mmeta["expression"]) & ~np.isnan(Xm).any(1)])
        except (OSError, ValueError, KeyError):
            pass
    gate = blink_gate({g: np.vstack(v) for g, v in winks.items()}, _blink_frames(names, Path(session).name))
    if gate is not None:
        model["blink_mu"], model["blink_sd"], model["blink_w"], model["blink_thr"] = gate
    model["shift"] = _shifts(f, step, since)
    model["session"] = np.array(str(Path(session).name))
    model["accuracy"] = np.array([np.mean(per[c]) if c in per else np.nan for c in CLASSES])
    from .gesturenames import DEFAULT_RULES, parse_rule
    ruled = {frozenset((r[0], r[2])) for r in map(parse_rule, DEFAULT_RULES) if r}
    combo = [np.mean(per[c]) for c in COMBOS if c in per and frozenset(c.split("+")) not in ruled]
    report = "Fitted to you from %s. Recognised (tested on the half it did not learn from): %s%s" % (
        Path(session).name, ", ".join("%s %.0f%%" % (c, 100 * np.mean(per[c])) for c in CLASSES if c != "relax" and c in per),
        "; two at once (e.g. eyebrows + open mouth, pairs without a rule): %.0f%% (median)" % (100 * np.median(combo)) if combo else "")
    return model, report


def _test_data(X, step, use, settled, sel, names, rng):
    Xc, yc = _splice(X, step, sel & settled, names, rng)
    return np.vstack([X[use & sel], Xc]), np.concatenate([step[use & sel], yc])


def _fit(X, y, names, classes):
    mu, sd = X.mean(0), X.std(0) + 0.02
    Z = (X - mu) / sd
    cents = np.array([Z[y == c].mean(0) for c in classes])
    R = Z - cents[[classes.index(c) for c in y]]
    prec = np.linalg.inv(np.cov(R.T) + SHRINK * np.eye(Z.shape[1]))
    return {"names": np.array(names), "mu": mu, "sd": sd, "cents": cents, "prec": prec,
            "classes": np.array(classes), "margin": np.array(MARGIN)}


def strength_weights(m, names, classes):
    """Per gesture (and Mouth_Open), weights w so that z @ w is its strength: 0 = a relaxed face, 1 = the
    gesture's average in the recording (z = standardised blendshapes minus the relaxed average). The
    direction that best tells it apart from relaxed (the model's covariance), using only its own part of the
    face (brows/eyes for Brows_Up, Frown, winks; the rest for mouth gestures), so the other part can do
    something else at the same time (two at once). Which of two look-alikes counts: rules (gesturenames).
    Replaced the nearest-class decision: that could not have a threshold per expression."""
    cov = np.linalg.inv(m["prec"])
    upper = [i for i, n in enumerate(names) if n.startswith(("brow", "eye"))]
    lower = [i for i in range(len(names)) if i not in upper]
    relax = m["cents"][classes.index("relax")]
    out = {}
    for g in GESTURES + ("Mouth_Open",):
        cols = upper if g in UPPER else lower
        d = m["cents"][classes.index(g)] - relax
        w = np.zeros(len(names))
        w[cols] = np.linalg.solve(cov[np.ix_(cols, cols)], d[cols])
        out[g] = w / max(float(d @ w), 1e-9)
    return out


def decide(strength, thr=None, rules=None):
    """Strengths of one frame -> set of gestures on (threshold per gesture, then the rules)."""
    from .gesturenames import DEFAULT_RULES, FACE_THR, apply_rules
    thr = thr or FACE_THR
    on = {g for g in GESTURES if strength.get(g, 0.0) >= thr.get(g, FACE_THR[g])}
    return apply_rules(on, strength, DEFAULT_RULES if rules is None else rules)[0]


def _shifts(f, step, since):
    """Per class: median (yaw, pitch) during the settled hold minus the settled relax just before."""
    pose = f["pose"][:, :2].astype(float)
    idx = np.arange(len(step))
    starts = idx[np.r_[True, step[1:] != step[:-1]]]
    out = np.zeros((len(CLASSES), 2))
    for k, c in enumerate(CLASSES):
        if c == "relax":
            continue
        sh = []
        for s in starts[step[starts] == c]:
            before = idx[(idx < s) & (idx >= s - 60) & (step == "relax") & (since >= 1.5)]
            hold = idx[(idx >= s) & (step == c) & (since >= SETTLED_S)]
            hold = hold[hold < s + 200]
            if len(before) > 3 and len(hold) > 3:
                sh.append(np.nanmedian(pose[hold], 0) - np.nanmedian(pose[before], 0))
        if sh:
            out[k] = np.median(sh, 0)
    return out


ONLY = None     # while fitting for a condition: meta -> bool, the recordings that belong to it (learn(condition=))


def latest(protocol="face"):
    """The newest finished face recording folder (or of another protocol, e.g. "face_angles"), or None."""
    from .collect import SESSIONS, finished
    for d in sorted(SESSIONS.glob("*"), reverse=True):
        try:
            meta = json.loads((d / "meta.json").read_text())
            if meta.get("protocol") == protocol and finished(meta) and (ONLY is None or ONLY(meta)):
                return d
        except (OSError, ValueError):
            pass
    return None


def latest_moving():
    """The newest complete "expression while moving" test per expression."""
    from .collect import SESSIONS, finished
    seen, out = set(), []
    for d in sorted(SESSIONS.glob("*"), reverse=True):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        if meta.get("protocol") == "face_moving" and meta.get("expression") not in seen \
                and finished(meta) and (ONLY is None or ONLY(meta)):
            seen.add(meta.get("expression"))
            out.append(d)
    return out


def _setup(session):
    """Where/light/screen of a recording (its posture answers), for "these maps hold for this setup"."""
    try:
        p = json.loads((Path(session) / "meta.json").read_text()).get("posture") or {}
    except (OSError, ValueError):
        return {}
    return {k: p.get(k) for k in ("where", "light", "screen", "glasses") if isinstance(p, dict) and p.get(k)}


def _protocol(session):
    try:
        return json.loads((Path(session) / "meta.json").read_text()).get("protocol")
    except (OSError, ValueError):
        return None


def model_path(condition=""):
    """Where a condition's face model is (the shared face_model.npz without a condition)."""
    from .conditions import file_name
    return DIR / "face_models" / (file_name(condition) + ".npz") if condition else PATH


def path_for(cfg):
    """The face model the tracker uses for these settings: the condition's own, else the shared one."""
    from .conditions import effective
    p = model_path(effective(cfg))
    return p if p.exists() else PATH


def learn(session=None, condition="", conditions=None):
    """Fit and save; returns the report (or why not). condition: fit only from recordings of that condition (the
    posture answers matching it, conditions.of) and save it as that condition's model."""
    global ONLY
    if condition:
        from . import conditions as cond
        conds = conditions if conditions is not None else cond.load(_app_scenarios())
        ONLY = lambda meta: cond.of(meta.get("posture") or {}, conds) == condition
    try:
        if session is not None and _protocol(session) in ("face_angles", "face_neutral", "face_moving"):
            session = None                      # the angled recording adds to the face recording (fit finds it)
        session = session or latest()
        if session is None:
            return ("No face recording yet for '%s': record Face gestures in that condition." % condition if condition
                    else "No face recording yet: Training page -> Face gestures (or unhindered --collect face).")
        try:
            model, report = fit(session)
        except ValueError as e:
            return "Could not fit: %s" % e
        model["condition"] = np.array(condition)
        p = model_path(condition)
        save(model, p)
        return ("[%s] " % condition if condition else "") + report
    finally:
        ONLY = None


def _app_scenarios():
    from .config import load_config
    return load_config().get("scenarios", "")


def save(model, path=PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.npz")
    np.savez(tmp, **model)
    tmp.replace(path)                           # atomic: a running tracker never reads half a file


class FaceModel:
    """Loaded model; strengths(blendshapes) -> {gesture: strength}; decide() / the rules say which count."""

    # Without a model (none fitted yet, or a damaged file) these stay None, so callers can read them either way.
    curve = None
    dirs = None
    blink = None

    def __init__(self, path=PATH, m=None):
        """path: a saved model; m: a model dict (fit) instead."""
        self.ready = m is not None or Path(path).exists()
        try:
            z = np.load(path) if self.ready and m is None else None
        except (OSError, ValueError) as e:      # damaged file: fixed thresholds instead of a crash
            print("unhindered: face model not loaded (%s); fit it again on the Face page" % e)
            self.ready = False
        if self.ready:
            self.m = dict(m) if m is not None else {k: z[k] for k in z.files}
            self.names = [str(n) for n in self.m["names"]]
            self.shift = dict(zip(CLASSES, self.m.get("shift", np.zeros((len(CLASSES), 2)))))
            self.session = str(self.m.get("session", ""))
            self.accuracy = dict(zip(CLASSES, self.m.get("accuracy", np.full(len(CLASSES), np.nan))))
            self.classes = [str(c) for c in self.m["classes"]] if "classes" in self.m else list(CLASSES)
            self.combos = "classes" in self.m      # fitted with combinations (two gestures at once)
            self.w = strength_weights(self.m, self.names, self.classes)
            self.relax = self.m["cents"][self.classes.index("relax")]
            self.curve = self.m.get("pose_curve")  # relaxed face per head direction (pose_curve); older files: none
            rng = self.m.get("pose_range")
            self.rng = tuple(rng) if rng is not None else (-20.0, 20.0, -12.0, 12.0)   # files from before ranges
            self.dirs = self.m.get("pose_dirs")    # expressions per head direction (pose_dirs); needs the angled recording
            self.blink = ((self.m["blink_mu"], self.m["blink_sd"], self.m["blink_w"], self.m["blink_thr"])
                          if "blink_w" in self.m else None)   # both eyes closed is no wink (models fitted from now)
            self.use_blink = True                  # profile face_blink_gate
            if self.dirs is not None:
                cov = np.linalg.inv(self.m["prec"])
                up = [i for i, n in enumerate(self.names) if n.startswith(("brow", "eye"))]
                low = [i for i in range(len(self.names)) if i not in up]
                self.regions = {"up": (up, np.linalg.inv(cov[np.ix_(up, up)])),
                                "low": (low, np.linalg.inv(cov[np.ix_(low, low)]))}
                self.diff = {g: self.m["cents"][self.classes.index(g)] - self.relax for g in GESTURES}

    def strengths(self, blendshapes, pose=None, turned=True):
        """-> {gesture (and Mouth_Open): strength}, 0 = relaxed, 1 = as in your recording (strength_weights).
        pose: (yaw, pitch) of the head from where you look at the screen centre: "relaxed" is then the relaxed
        face at that head direction (a relaxed face looking down reads partly as a frown)."""
        b = {c.category_name: c.score for c in blendshapes}
        x = np.array([b.get(n, 0.0) for n in self.names])
        z = (x - self.m["mu"]) / self.m["sd"] - self.relax
        if pose is not None and self.curve is not None:
            feats = _pose_feats_v1 if self.curve.shape[0] == 5 else pose_feats     # older model files
            z = z - feats(*pose, self.rng) @ self.curve
        out = {g: float(z @ w) for g, w in self.w.items()}
        if pose is not None and self.dirs is not None and turned:
            # each expression as it looks at this head direction: its direction from relaxed, re-weighted
            p = (dir_feats(*pose, self.rng) if self.dirs.shape[1] == 4
                 else np.array(_clip(*pose, self.rng)))     # files from the first version: one term per axis
            for k, g in enumerate(GESTURES):
                cols, inv = self.regions["up" if g in UPPER else "low"]
                d = (self.diff[g] + p @ self.dirs[k])[cols]
                w = inv @ d
                out[g] = float(z[cols] @ w / max(float(d @ w), 1e-9))
        if self.blink is not None and self.use_blink:
            mu, sd, w, thr = self.blink
            for k, g in enumerate(WINKS):          # looks more like both eyes closing than like this wink: none
                if float(((x - mu[k]) / sd[k]) @ w[k]) <= thr[k]:
                    out[g] = min(out[g], 0.0)
        return out

    def shift_of(self, gestures):
        """Head movement of these gestures together (the sum of each one's)."""
        sx = sy = 0.0
        for g in gestures:
            dx, dy = self.shift.get(g, (0.0, 0.0))
            sx, sy = sx + dx, sy + dy
        return sx, sy
