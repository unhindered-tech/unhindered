"""How well the camera sees each part of your face, from the relaxed-face recording: per region (eyes, brows, mouth,
the rest) how bright and how contrasty it was, how big it was in the picture, and how well the gestures that use it
were recognised in your trainings. Shown on your own face shape as a 3D mesh (ui/facemesh.py).

Light and contrast are measured from the live picture while recording (region_light: numbers only, the picture is
never kept). The face points themselves cannot show a weak region: MediaPipe always fits a whole, plausible face,
also where the camera sees little (measured: every region's points shook about equally, 0.65-0.8% of the eye
distance, in a recording with a dim, small face).
"""
import json

import numpy as np

REGIONS = ("left_eye", "right_eye", "brows", "mouth", "rest")     # left / right = the person's own
NAMES = {"left_eye": "Left eye", "right_eye": "Right eye", "brows": "Eyebrows", "mouth": "Mouth", "rest": "Rest of the face"}
# the gestures that depend on each region (face model expressions and trained maps)
USES = {"left_eye": ("Wink_Left",), "right_eye": ("Wink_Right",), "brows": ("Brows_Up", "Frown"),
        "mouth": ("Kiss", "Smile", "Mouth_Left", "Mouth_Right", "Mouth_Open", "Jaw_Left", "Jaw_Right", "Mouth_O",
                  "Lips_In", "Smile_Left", "Smile_Right", "Cheek_Puff"), "rest": ()}
# rough guides (no study behind them): below these a region is hard to read for a webcam face tracker
DARK, DIM, BRIGHT = 0.15, 0.28, 0.9    # mean brightness 0..1
FLAT, LOW = 0.035, 0.06                # contrast: brightness spread within the region
SMALL_EYE_PX, TINY_EYE_PX = 12, 7      # eye height in camera pixels
OK_SHARE, POOR_SHARE = 0.85, 0.6       # share of held frames recognised in the trainings

_INDEX = None


def regions():
    """{region: landmark indices} and the mesh's lines [(a, b)], from MediaPipe's face mesh tables."""
    global _INDEX
    if _INDEX is None:
        from mediapipe.tasks.python.vision import FaceLandmarksConnections as C

        def pts(*tables):
            return sorted({i for t in tables for c in t for i in (c.start, c.end)})
        idx = {"left_eye": pts(C.FACE_LANDMARKS_LEFT_EYE, C.FACE_LANDMARKS_LEFT_IRIS),
               "right_eye": pts(C.FACE_LANDMARKS_RIGHT_EYE, C.FACE_LANDMARKS_RIGHT_IRIS),
               "brows": pts(C.FACE_LANDMARKS_LEFT_EYEBROW, C.FACE_LANDMARKS_RIGHT_EYEBROW),
               "mouth": pts(C.FACE_LANDMARKS_LIPS)}
        used = {i for v in idx.values() for i in v}
        idx["rest"] = [i for i in range(468) if i not in used]      # (468..477: the irises, in the eyes above)
        lines = [(c.start, c.end) for c in C.FACE_LANDMARKS_TESSELATION]
        _INDEX = (idx, lines)
    return _INDEX


def region_of_points(n=478):
    """Per landmark: its region's number in REGIONS."""
    idx, _ = regions()
    out = np.full(n, REGIONS.index("rest"))
    for r, ii in idx.items():
        out[[i for i in ii if i < n]] = REGIONS.index(r)
    return out


def region_light(frame, landmarks):
    """One camera frame: per region (REGIONS) brightness, contrast (spread) and height in pixels, as one flat list
    of 15 numbers. Only these numbers are kept, never the picture."""
    if frame is None or not landmarks:
        return [float("nan")] * (3 * len(REGIONS))
    h, w = frame.shape[:2]
    xy = np.array([(p.x * w, p.y * h) for p in landmarks])
    idx, _ = regions()
    out = []
    for r in REGIONS:
        ii = [i for i in idx[r] if i < len(xy)]
        x0, y0 = np.clip(xy[ii].min(0).astype(int), 0, [w - 1, h - 1])
        x1, y1 = np.clip(xy[ii].max(0).astype(int) + 1, 1, [w, h])
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            out += [float("nan")] * 3
            continue
        g = crop.mean(axis=2) / 255.0 if crop.ndim == 3 else crop / 255.0
        out += [float(g.mean()), float(g.std()), float(y1 - y0)]
    return out


def mean_shape(landmarks):
    """The face's own shape from a recording: every frame turned and moved onto the first (head movement taken
    out), then the median per point, centred and scaled to the eye distance. (n, 478, 3) -> (478, 3)."""
    L = landmarks[~np.isnan(landmarks).any(axis=(1, 2))]
    if not len(L):
        return None
    L = L[:: max(1, len(L) // 400)]                 # (a few hundred frames are plenty)
    ref = L[0] - L[0].mean(0)
    out = []
    for x in L:
        xc = x - x.mean(0)
        u, _, vt = np.linalg.svd(xc.T @ ref)
        out.append(xc @ (u @ vt))
    m = np.median(np.array(out), axis=0)
    m -= m.mean(0)
    return m / max(np.linalg.norm(m[33] - m[263]), 1e-6)


def analyse(folder, condition, conds):
    """A relaxed-face recording -> {"mesh": (478, 3), "points": region per point, "regions": {region: dict(level,
    reasons, brightness, contrast, px, results)}, "measured_light": bool}. level: 0 good, 1 so-so, 2 poor, None
    unknown."""
    from . import gesturemaps
    from .facemodel import FaceModel, path_for
    meta = json.loads((folder / "meta.json").read_text())
    f = np.load(folder / "frames.npz", allow_pickle=True)
    light = np.array(f["light"], float) if "light" in f.files else None
    results = {}
    model = FaceModel(path_for({"condition": condition, "active_condition": condition}))
    if model.ready:
        results.update({g: float(a) for g, a in model.accuracy.items() if a == a})
    for g in gesturemaps.trained(condition):
        m = gesturemaps.load(condition, g)
        if m is not None and "recognised" in m:
            results[g] = float(m["recognised"])
    out = {}
    for k, r in enumerate(REGIONS):
        level, reasons = 0, []
        bright = contrast = px = None
        if light is not None and len(light):
            col = light[:, 3 * k: 3 * k + 3]
            col = col[~np.isnan(col).any(axis=1)]
            if len(col):
                bright, contrast, px = (float(v) for v in np.median(col, axis=0))
                if bright < DARK:
                    level, reasons = 2, reasons + ["dark"]
                elif bright < DIM:
                    level, reasons = max(level, 1), reasons + ["dim"]
                elif bright > BRIGHT:
                    level, reasons = max(level, 1), reasons + ["too bright"]
                if contrast < FLAT:
                    level, reasons = 2, reasons + ["little detail"]
                elif contrast < LOW:
                    level, reasons = max(level, 1), reasons + ["low detail"]
                if r in ("left_eye", "right_eye"):
                    if px < TINY_EYE_PX:
                        level, reasons = 2, reasons + ["very small in the picture"]
                    elif px < SMALL_EYE_PX:
                        level, reasons = max(level, 1), reasons + ["small in the picture"]
        got = {g: results[g] for g in USES[r] if g in results}
        for share in got.values():              # (the gestures themselves are listed with their shares)
            level = 2 if share < POOR_SHARE else max(level, 1) if share < OK_SHARE else level
        if light is None and not got:
            level = None
        out[r] = dict(level=level, reasons=reasons, brightness=bright, contrast=contrast, px=px, results=got)
    L = np.asarray(f["landmarks"], float).copy()
    w, h = meta.get("image_size") or (640, 480)
    L[..., 0] *= w / h                          # points are shares of the picture's width and height: square them
    L[..., 2] *= w / h                          # (depth comes on the width's scale)
    mesh = mean_shape(L)
    ok = ~np.isnan(L).any(axis=(1, 2))
    relaxed = align(L[ok][:: max(1, ok.sum() // 400)], mesh) if mesh is not None and ok.any() else None
    return dict(mesh=mesh, points=region_of_points(), regions=out, relaxed_frames=relaxed,
                measured_light=light is not None, face_width=_face_width(f, meta))


def _face_width(f, meta):
    """The face's width as a share of the picture's width (median)."""
    L = np.asarray(f["landmarks"], float)
    w = np.linalg.norm(L[:, 234, :2] - L[:, 454, :2], axis=1)
    return float(np.nanmedian(w)) if np.isfinite(w).any() else None


# --- how each gesture changes your face, from your recordings ------------------------------------------------------
SHAPE_PROTOCOLS = ("face", "gesture_train", "face_try")     # cued holds with rests (the moving tests are left out)
HELD_S, RELAX_S = 0.8, 1.0             # frames this far into a hold / a rest count
MOVES = 0.012                           # a point moving less than this (share of the eye distance) is not part of it
CLEAR, SOME = 6.0, 3.0                  # movement / shaking when relaxed: clear above CLEAR, faint below SOME


def align(L, ref, rotations=False):
    """Frames (n, 478, 3) turned, moved and scaled onto ref (478, 3) by the face's rigid points (forehead, nose,
    eye corners: tracker.RIGID), so only the face's own changes are left. (Fitted on all points, a big mouth
    movement shifted the whole face a little and every region seemed to move.)"""
    from .tracker import RIGID
    c = L[:, RIGID].mean(axis=1, keepdims=True)
    X = L - c
    X = X / np.linalg.norm(X[:, 33] - X[:, 263], axis=1)[:, None, None]
    r = ref - ref[RIGID].mean(0)
    H = np.einsum("nij,ik->njk", X[:, RIGID], r[RIGID])
    U, _, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(U @ Vt))
    U[:, :, 2] *= d[:, None]                    # (no mirror image)
    R = U @ Vt
    out = np.einsum("nij,njk->nik", X, R) + ref[RIGID].mean(0)
    return (out, R) if rotations else out     # (R: each frame's head turn, as seen by the camera -> onto ref)


def shape_sources(condition, conds):
    """{gesture: [recording folders]} with cued holds of it, in this condition."""
    from . import conditions
    from .collect import SESSIONS, finished
    out = {}
    for d in sorted(SESSIONS.glob("*")):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        if meta.get("protocol") not in SHAPE_PROTOCOLS:
            continue
        if not finished(meta):
            continue
        if condition and conditions.of(meta.get("posture") or {}, conds) != condition:
            continue
        for p in meta.get("plan") or ():
            g = p[0] if isinstance(p, (list, tuple)) else p
            if g and g not in ("relax", "wait") and "_x" not in g and g not in ("Nod", "Shake") and \
                    not g.startswith("Flick"):
                out.setdefault(g, [])
                if d not in out[g]:
                    out[g].append(d)
    return out


def gesture_shape(gesture, folders, ref, relaxed=None):
    """Your face relaxed and doing the gesture (mean shapes on ref's scale), and per point how far it moves compared
    with how much it shakes while relaxed. relaxed: aligned frames of a relaxed-face recording; rest frames nearer the
    held shape than that are left out (a gesture held through the rests). -> dict(relaxed, held, move, clarity,
    frames) or None."""
    held, rest = [], []
    for d in folders:
        f = np.load(d / "frames.npz", allow_pickle=True)
        st = np.array([str(s) for s in f["step"]])
        since = np.asarray(f["since"], float)
        L = np.asarray(f["landmarks"], float)
        meta = json.loads((d / "meta.json").read_text())
        w, h = meta.get("image_size") or (640, 480)
        ok = ~np.isnan(L).any(axis=(1, 2))
        for want, out, after in ((gesture, held, HELD_S), ("relax", rest, RELAX_S)):
            sel = np.where(ok & (st == want) & (since >= after))[0]
            if len(sel):
                x = L[sel] * [w / h, 1.0, w / h]
                out.append(align(x, ref))
    if not held or not rest:
        return None
    H, R = np.vstack(held), np.vstack(rest)
    if relaxed is not None and len(relaxed):
        hm, nm = np.median(H, axis=0), np.median(relaxed, axis=0)
        near_held = np.linalg.norm(R - hm, axis=(1, 2)) < np.linalg.norm(R - nm, axis=(1, 2))
        R = R[~near_held]
    if len(H) < 15 or len(R) < 15:
        return None
    hm, rm = np.median(H, axis=0), np.median(R, axis=0)
    move = np.linalg.norm(hm - rm, axis=1)
    shake = np.sqrt((np.linalg.norm(R - rm, axis=2) ** 2).mean(axis=0)) + 1e-6
    return dict(relaxed=rm, held=hm, move=move, clarity=move / shake, frames=len(H))


def gesture_summary(shape):
    """Per region: (largest movement, its clarity) of the points that really move; and a level for the whole
    gesture (0 clear, 1 so-so, 2 hard to see) from its most clearly moving points."""
    pr = region_of_points(len(shape["move"]))
    out = {}
    for k, r in enumerate(REGIONS):
        sel = np.where((pr == k) & (shape["move"] >= MOVES))[0]
        if len(sel):
            i = sel[np.argmax(shape["move"][sel])]
            out[r] = (float(shape["move"][i]), float(shape["clarity"][i]))
    main = shape["move"] >= max(MOVES, 0.5 * shape["move"].max())    # the points the gesture moves most
    best = float(np.median(shape["clarity"][main])) if main.any() else 0.0
    return out, (0 if best >= CLEAR else 1 if best >= SOME else 2), best
