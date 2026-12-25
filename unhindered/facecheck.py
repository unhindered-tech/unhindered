"""How you are in the camera's picture, said in words (for video calls; as a screen reader's "face in view"): in view
or not, where (and which way to move, as the person moves, not as the picture shows it), near or far, light or dark.
From the face points the tracker has anyway and the picture's brightness around the face: nothing else is looked at,
nothing is kept."""
from .i18n import tr

MIDDLE = (0.36, 0.64)       # the face's middle within this share of the picture's width = centred
HEIGHT = (0.28, 0.62)       # ... and of its height (a face a little above the middle looks right in a call)
SMALL, LARGE = 0.14, 0.48   # the face's width as a share of the picture's: smaller = far away, larger = too close
EDGE = 0.01                 # face points this near the picture's edge: part of the face is cut off
DARK, BRIGHT = 70, 215      # mean brightness (0-255) of the face's part of the picture


def measure(points, frame=None):
    """points: the face's points [(x, y)] in 0-1 of the camera's picture (not mirrored); frame: the picture (BGR or
    grey) or None. -> {middle (x, y), width, cut, light} or None for no face."""
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    out = {"middle": ((left + right) / 2, (top + bottom) / 2), "width": right - left,
           "cut": left < EDGE or top < EDGE or right > 1 - EDGE or bottom > 1 - EDGE, "light": None}
    if frame is not None and getattr(frame, "size", 0):
        h, w = frame.shape[:2]
        x0, x1 = max(0, int(left * w)), min(w, int(right * w) + 1)
        y0, y1 = max(0, int(top * h)), min(h, int(bottom * h) + 1)
        if x1 > x0 and y1 > y0:
            part = frame[y0:y1:2, x0:x1:2]
            out["light"] = float(part.mean())
    return out


def advice(m):
    """-> (all well, [what to do, in words]) for measure()'s answer."""
    if m is None:
        return False, [tr("No face in the camera's picture")]
    says = []
    x, y = m["middle"]
    # (the camera looks at the person: a face on the picture's left is to the person's right, so they move left)
    if x < MIDDLE[0]:
        says.append(tr("move a little to your left"))
    elif x > MIDDLE[1]:
        says.append(tr("move a little to your right"))
    if y < HEIGHT[0]:
        says.append(tr("move down a little, or tilt the camera up"))
    elif y > HEIGHT[1]:
        says.append(tr("move up a little, or tilt the camera down"))
    if m["width"] < SMALL:
        says.append(tr("move closer"))
    elif m["width"] > LARGE:
        says.append(tr("move back a little"))
    if m["cut"]:
        says.append(tr("part of your face is outside the picture"))
    if m["light"] is not None and m["light"] < DARK:
        says.append(tr("your face is dark: more light in front of you"))
    elif m["light"] is not None and m["light"] > BRIGHT:
        says.append(tr("your face is very bright: less light on it"))
    return not says, says


def sentence(m):
    """One sentence to say: all well, or what to do."""
    ok, says = advice(m)
    if ok:
        return tr("Your face is in view and centred, the light is good.")
    if m is None:
        return says[0] + "."
    text = "; ".join(says)
    return tr("Your face is in view: %s.") % text
