"""Eyes in an infrared picture, found by the reflection of the camera's own infrared light: a small, very bright spot
in each eye (what dedicated eye trackers measure against the pupil). Works when the rest of the face is covered,
where the face tracker finds nothing. Research (eye direction from an infrared webcam)."""
import numpy as np

BRIGHT = 150                    # a reflection is at least this bright (0-255; measured 244 on a Logitech BRIO)
STANDS_OUT = 60                 # ... and this much brighter than its surroundings (bright skin, raised eyebrows and
                                # lamps are wide; a reflection is a few pixels)
MAX_AREA = 40                   # pixels: bigger bright patches are lamps, glasses frames or skin, not a reflection
CROP = 40                       # the eye crop saved per eye (pixels of the camera picture)


def spots(grey):
    """Small bright spots: [(x, y, how much it stands out)] (centres weighted), the most standing out first. A spot
    must be bright and stand out from its surroundings (top-hat: the picture minus its 9x9 opening), so wide bright
    areas (skin under raised eyebrows, a lamp) do not count and do not hide the reflections."""
    import cv2
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    top = cv2.subtract(grey, cv2.morphologyEx(grey, cv2.MORPH_OPEN, k))
    mask = ((top >= STANDS_OUT) & (grey >= BRIGHT)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    h, wd = grey.shape[:2]
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] > MAX_AREA:
            continue
        ys, xs = np.nonzero(labels == i)
        w = top[ys, xs].astype(float)
        cx, cy = float((xs * w).sum() / w.sum()), float((ys * w).sum() / w.sum())
        # dark all around: a ring 4-7 px out, its brighter quarter still well below the spot (the corner or edge of a
        # wide bright area has brightness on one side)
        ring = [grey[int(round(cy + r * np.sin(a))), int(round(cx + r * np.cos(a)))]
                for r in (4, 5.5, 7) for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)
                if 0 <= cy + r * np.sin(a) < h - 0.5 and 0 <= cx + r * np.cos(a) < wd - 0.5]
        if ring and float(grey[ys, xs].max()) - float(np.percentile(ring, 75)) < STANDS_OUT:
            continue
        out.append((cx, cy, float(w.max())))
    return sorted(out, key=lambda s: -s[2])


def eye_pair(grey, near=None):
    """The two eye reflections: ((x, y) of the person's right eye, (x, y) of the left) in picture pixels, or None.
    A pair: side by side (height difference under 0.3 of the distance), 4-40% of the picture width apart.
    near: the pair of the previous frame (the nearest pair to it wins)."""
    s = spots(grey)[:8]
    h, w = grey.shape[:2]
    best, best_score = None, None
    for i in range(len(s)):
        for j in range(i + 1, len(s)):
            (x1, y1, _), (x2, y2, _) = s[i], s[j]
            dx, dy = abs(x2 - x1), abs(y2 - y1)
            if not (0.04 * w <= dx <= 0.4 * w and dy <= 0.3 * dx):
                continue
            pair = ((x1, y1), (x2, y2)) if x1 < x2 else ((x2, y2), (x1, y1))   # (picture left = person's right)
            score = (i + j) if near is None else sum(np.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(pair, near))
            if best_score is None or score < best_score:
                best, best_score = pair, score
    return best


def locate(grey, near=None, iris=None):
    """[person's right eye, left eye] reflections, either None when not seen (the head turned away, an eyelid).
    iris: the face tracker's two iris points when it sees the face: each eye's reflection is searched near its iris
    (other bright spots cannot be taken for an eye). Else the pair (eye_pair), else a single spot near where an eye
    was (near: the last [right, left])."""
    s = spots(grey)[:12]
    if iris is not None:
        d = float(np.hypot(iris[1][0] - iris[0][0], iris[1][1] - iris[0][1]))
        reach = max(5.0, 0.3 * d)
        out = []
        for ix, iy in iris:
            best = [p for p in s if np.hypot(p[0] - ix, p[1] - iy) <= reach]
            out.append((best[0][0], best[0][1]) if best else None)
        return out
    pair = eye_pair(grey, [n for n in near] if near and None not in near else None)
    if pair is not None:
        return [pair[0], pair[1]]
    if near:
        known = [n for n in near if n is not None]
        if len(known) == 2:
            reach = 0.3 * float(np.hypot(known[1][0] - known[0][0], known[1][1] - known[0][1]))
        else:
            reach = 0.05 * grey.shape[1]
        out = [None, None]
        for k, n in enumerate(near):
            if n is None:
                continue
            best = [p for p in s if np.hypot(p[0] - n[0], p[1] - n[1]) <= reach]
            if best:
                out[k] = (best[0][0], best[0][1])
        return out
    return [None, None]


CORNERS = ((33, 133), (362, 263))      # the face tracker's eye corners: person's right eye, left eye


def eye_crop_from_corners(grey, a, b, size=CROP, scale=1.6):
    """A normal (colour) camera has no reflections: an eye cut out around the middle of its two corners (a, b in
    picture pixels), a square scale x the eye's width, shrunk or enlarged to size x size (so a nearer or further
    head gives the same picture)."""
    import cv2
    cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    side = max(4.0, scale * float(np.hypot(b[0] - a[0], b[1] - a[1])))
    m = np.float32([[size / side, 0, size / 2 - cx * size / side], [0, size / side, size / 2 - cy * size / side]])
    return cv2.warpAffine(grey, m, (size, size), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT)


def crop(grey, centre, size=CROP):
    """A size x size crop around a point (zero padded at the picture's edges)."""
    out = np.zeros((size, size), np.uint8)
    x0, y0 = int(round(centre[0])) - size // 2, int(round(centre[1])) - size // 2
    h, w = grey.shape[:2]
    sx0, sy0, sx1, sy1 = max(x0, 0), max(y0, 0), min(x0 + size, w), min(y0 + size, h)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = grey[sy0:sy1, sx0:sx1]
    return out
