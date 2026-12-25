"""Marker pointer: a printed square tag (AprilTag 36h11, the "robot QR code") on a cap, headband, glasses or a mouth
stick gives the head's turn, as the face does. It works whatever the face looks like: covered, a mask, a beard, an
unusual face, or a face the face tracker loses. Face expressions still come from the face when it is seen.

Like a head mouse with a dot on the forehead, the tag's PLACE in the picture points: turning the head moves the tag
sideways and up / down (the tag is in front of the neck's turning point), and its middle (the mean of its four
corners, found to a fraction of a pixel) barely jitters. The tag's own turn (from its shape) jitters far too much for
pointing (measured on drawn tags: 4 cm at 70 cm, +-4 deg; ambiguous when it faces the camera). Yaw and pitch are the
directions from the camera to the tag's middle, roll the slope of its top edge, distance from its printed size. The
ranges are smaller than the face's (calibration takes care of that). The camera's focal length is a guess (a usual
webcam's field of view): it scales the angles and distance alike, calibration takes that too.

Modes (app key head_source): "face" (the face only, as before), "marker" (the tag only), "either" (the face; when the
face is lost the tag stands in, shifted by the difference learned while both were seen).

Triggers (MarkerTriggers): any of the 10 markers held up to the camera is a trigger of its own ("Marker_3"), and so is
the way its top points ("Marker_3_Up" / "_Left" / "_Right" / "_Down", seen from the person: "Left" = turned with its
top to the person's left), tilted a little sideways from that ("Marker_3_Tilt_Left" / "_Tilt_Right"), and one edge
nearer the camera than the other ("Marker_3_Left_Near" / "_Right_Near" / "_Top_Near" / "_Bottom_Near": turned like a
door, or tipped forward / back; left and right as the person sees them). Looked for while the feature "markers" is on (Features page): every picture when something
uses them, else every LOOK_IDLE-th (so one held up still shows)."""
import collections
import math

import cv2
import numpy as np

from .tracker import Pose

FAMILY = cv2.aruco.DICT_APRILTAG_36h11
MARKERS = 10            # markers 1..10 = AprilTag 36h11 ids 0..9: each person or set-up its own, or one that another
                        # tag in view (a second person's, a poster) cannot take over
ANY = -1                # app key marker_id: any of them (the biggest in view), else only that id
HEAD_CM = 10.0          # a tag on the forehead / cap: about this far in front of the neck's turning point
FOV_DEG = 65.0          # horizontal field of view assumed for the camera (a usual webcam: 60-78)
LEARN = 600             # pairs (face and tag seen together, about 20 s) for how the tag's place follows the face's turn
SPREAD = 0.3            # deg: the tag must have moved this much (sd) before the fit counts (else its scale is unknown)
SOURCES = ("face", "marker", "either")
WAYS = ("Up", "Left", "Down", "Right")     # where the marker's top points, seen from the person (a quarter turn apart)
LOOK_IDLE = 3           # nothing uses the markers: look in every 3rd picture only (~3-9 ms a look)
ON_LOOKS = 2            # a marker counts once seen in this many looks in a row (a false find is one look)
KEEP_S = 0.2            # ... and stays until unseen this long (a blurred picture or two); shown twice = hidden longer
TURN_HYST = 15.0        # deg past the half-way line before the way it points changes (no flapping at 45 deg)
KEEP_LOOKS = 2.5        # ... or this many looks, when looks are further apart (a slow computer, nothing using them)
TILT_ON, TILT_OFF = 20.0, 12.0      # deg tilted sideways (from upright, or the way it points) for "Tilt_Left/Right"
LEAN_ON, LEAN_OFF = 25.0, 15.0      # deg one edge nearer the camera than the other, for "Left_Near" ...
LEAN_LOOKS = 3
AMBIGUOUS, AMBIGUOUS_PX = 3.0, 0.3  # the square's two poses fit about equally (x worse, + px): take the flatter one
TILTS = ("Tilt_Left", "Tilt_Right")
NEARS = ("Left_Near", "Right_Near", "Top_Near", "Bottom_Near")
TURNS = ("Turn_Left", "Turn_Right")  # a dial: each step of TURN_STEP deg turned is one "Marker_N_Turn_Left/Right"
TURN_STEP = 15.0                     # deg per step (app key marker_turn_step)
TURN_GAP = 2                         # pictures between two steps (each step its own press: on one picture, off 2)
NEAR_SIGN = (-1.0, -1.0)             # the face direction's camera x / y -> + = left / bottom nearer (see leans)


def detector():
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX     # steadier corners: less jitter
    # small or blurred markers (a 3 cm one at arm's length is ~25 px): measured on drawn, blurred, JPEG-compressed
    # tags, 24 px at blur 1.2 found 38% -> 75%, 30 px at blur 2 10% -> 42%, at the same cost (~9 ms at 1280x720);
    # only ids 0..9 count (marker 1..10), which keeps false finds of the corrected bits out
    params.errorCorrectionRate = 1.0
    params.perspectiveRemovePixelPerCell = 8
    params.perspectiveRemoveIgnoredMarginPerCell = 0.2
    return cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(FAMILY), params)


def find(det, frame, want=ANY):
    """The biggest tag in the picture (want: only that id; ANY: any): (its 4 corners in pixels: top left, top right,
    bottom right, bottom left of the printed tag, its id), or None."""
    grey = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = det.detectMarkers(grey)
    if ids is None or not len(ids):
        return None
    ids = [int(i) for i in np.asarray(ids).ravel()]
    keep = [k for k, i in enumerate(ids) if want == ANY or i == want]
    if not keep:
        return None
    k = max(keep, key=lambda k: cv2.contourArea(np.asarray(corners[k], np.float32).reshape(4, 2)))
    return np.asarray(corners[k]).reshape(4, 2).astype(np.float64), ids[k]


def find_all(det, frame):
    """Every marker of the sheet (ids 0..9) in the picture: {id: its 4 corners} (the biggest when one shows twice)."""
    grey = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = det.detectMarkers(grey)
    out = {}
    for c, i in zip(corners, np.asarray(ids).ravel() if ids is not None else ()):
        i, c = int(i), np.asarray(c).reshape(4, 2).astype(np.float64)
        if 0 <= i < MARKERS and (i not in out or cv2.contourArea(c.astype(np.float32))
                                 > cv2.contourArea(out[i].astype(np.float32))):
            out[i] = c
    return out


FOLLOW_LOOKS = 45      # a marker found before but missed now is followed by its corners for at most this many looks
                       # in a row (~1.5 s at 30 a second: a long quick move stays blurred that long)
FOLLOW_FB = 1.0        # px: followed forward and back again, each corner must land within this of where it was


def follow(before, now, corners):
    """The marker's corners moved from the grey picture `before` to `now` (optical flow), or None when that is not
    sure. A moving card blurs: the detector loses a 30 px marker once the blur is ~8 px (drawn blurred tags: 100 ->
    7% found), while its corners can still be followed through the blur (the same drawn move: every missed picture
    bridged, within 0.5 px)."""
    pts = np.asarray(corners, np.float32).reshape(-1, 1, 2)
    nxt, ok, _ = cv2.calcOpticalFlowPyrLK(before, now, pts, None, winSize=(21, 21), maxLevel=3)
    if nxt is None or not ok.all():
        return None
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(now, before, nxt, None, winSize=(21, 21), maxLevel=3)
    if back is None or not ok2.all() or np.abs(back - pts).max() > FOLLOW_FB:
        return None
    out = nxt.reshape(4, 2).astype(np.float64)
    a0, a1 = cv2.contourArea(pts.reshape(4, 2)), cv2.contourArea(out.astype(np.float32))
    return out if a0 > 0 and 0.6 < a1 / a0 < 1.6 else None


def top_angle(corners):
    """Where the marker's top points, in degrees seen from the person: 0 = up, 90 = to their left, 180 = down,
    270 = to their right. (The camera faces the person: their left is the picture's right.)"""
    c = corners.mean(axis=0)
    top = (corners[0] + corners[1]) / 2 - c          # (the printed top edge's middle)
    return math.degrees(math.atan2(top[0], -top[1])) % 360


def way(angle, before=None):
    """The way (WAYS) for a top angle; with the way before, it changes only TURN_HYST past the half-way line."""
    if before is not None:
        mid = WAYS.index(before) * 90
        if abs((angle - mid + 180) % 360 - 180) <= 45 + TURN_HYST:
            return before
    return WAYS[int(((angle + 45) % 360) // 90)]


def leans(corners, w):
    """Which edge of the card is nearer the camera, in degrees (the card turned like a door, or tipped forward /
    back): (left, bottom), + = the left (as the person sees it) / the bottom edge nearer the camera, - = the right /
    the top. 0 = held flat towards the camera, wherever in the picture. In the camera's terms, so the same whichever
    way the marker is turned. From the square's pose: the best fitting of OpenCV's answers (the square's two (IPPE)
    and the general solver's, each refined); when they fit about equally (a square seen nearly face-on fits two
    poses) the flatter one. The camera's field of view is a guess (FOV_DEG): about right, not exact."""
    h = w * 3 / 4
    obj = np.array([[-1, 1, 0], [1, 1, 0], [1, -1, 0], [-1, -1, 0]], np.float64)
    img = corners.reshape(4, 1, 2).astype(np.float64)
    k = camera_matrix(w, h)
    poses = []
    try:        # (IPPE alone was wrong for a square seen face-on, measured)
        n, rvecs, tvecs, _ = cv2.solvePnPGeneric(obj, img, k, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        poses += [(r, t) for r, t in zip(rvecs[:n], tvecs[:n])]
        ok, r, t = cv2.solvePnP(obj, img, k, None, flags=cv2.SOLVEPNP_ITERATIVE)
        if ok:
            poses.append((r, t))
    except cv2.error:
        return 0.0, 0.0
    normals, errs = [], []
    for r, t in poses:
        if not (np.all(np.isfinite(r)) and np.all(np.isfinite(t))):
            continue                            # (IPPE gives NaN for some exact shapes)
        r, t = cv2.solvePnPRefineLM(obj, img, k, None, r.copy(), t.copy())
        errs.append(float(np.abs(cv2.projectPoints(obj, r, t, k, None)[0].reshape(4, 2) - corners).max()))
        normals.append(cv2.Rodrigues(r)[0][:, 2])       # the card's face direction, in the camera's terms
    if not normals:
        return 0.0, 0.0
    errs = np.array(errs)
    if len(normals) > 1 and errs.max() <= errs.min() * AMBIGUOUS + AMBIGUOUS_PX:
        nrm = min(normals, key=lambda v: v[2])          # (the flatter: facing the camera most)
    else:
        nrm = normals[int(np.argmin(errs))]
    deg = lambda v: math.degrees(math.asin(max(-1.0, min(1.0, float(v)))))     # noqa: E731
    return deg(NEAR_SIGN[0] * nrm[0]), deg(NEAR_SIGN[1] * nrm[1])


class MarkerTriggers:
    """Markers seen (find_all per look) -> the triggers on: a marker after ON_LOOKS looks in a row, kept KEEP_S (or
    KEEP_LOOKS looks, when looks are further apart) after the last look that saw it; the way it points changes after
    two looks agree (and TURN_HYST past half-way); tilted sideways from that way past TILT_ON deg (off under TILT_OFF),
    an edge nearer the camera past LEAN_ON (off under LEAN_OFF; the median of the last LEAN_LOOKS looks: the
    perspective is noisy on a small marker). As a dial: every `step` degrees turned (either way, from where it was at
    the last step) is one "Turn_Left" / "Turn_Right" (to the person's left = anticlockwise as they see it), each on
    for one picture with TURN_GAP off after it, so each step acts once; quick turns queue their steps."""

    def __init__(self, step=TURN_STEP):
        self.step = max(float(step), 1.0)
        self.dial = {}              # id -> [angle turned in all (unwrapped), the angle at the last step, last top angle]
        self.steps = {}             # id -> steps still to give ("Turn_Left" / "Turn_Right")
        self.step_wait = {}         # id -> pictures until the next step may be given
        self.run = {}               # id -> looks in a row that saw it
        self.last = {}              # id -> when last seen
        self.ways = {}              # id -> (way shown, a new way seen once, or None)
        self.tilt = {}              # id -> "Tilt_Left" / "Tilt_Right" / None
        self.leans = {}             # id -> recent (left, bottom) nearer angles
        self.lean_on = {}           # id -> (the side nearer: "Left_Near" / "Right_Near" / None, "Top_Near" / ...)
        self.gap = 0.0              # time between looks (smoothed)
        self.looked = None

    def update(self, tags, now, width=640):
        """tags: {id: corners} of a look, or None when this picture was not looked at; width: the picture's width
        (for the lean). -> set of trigger names."""
        if tags is not None:
            if self.looked is not None:
                self.gap += (min(now - self.looked, 1.0) - self.gap) * 0.3
            self.looked = now
            for i in list(self.run):
                if i not in tags:
                    self.run[i] = 0
            for i, c in tags.items():
                self.run[i] = self.run.get(i, 0) + 1
                self.last[i] = now
                shown, new = self.ways.get(i, (None, None))
                angle = top_angle(c)
                d = self.dial.get(i)
                if d is None:
                    self.dial[i] = [0.0, 0.0, angle]
                else:
                    d[0] += (angle - d[2] + 180) % 360 - 180
                    d[2] = angle
                    while d[0] - d[1] >= self.step:
                        d[1] += self.step
                        self.steps.setdefault(i, []).append("Turn_Left")
                    while d[1] - d[0] >= self.step:
                        d[1] -= self.step
                        self.steps.setdefault(i, []).append("Turn_Right")
                w = way(angle, shown)
                if shown is None or w == shown or new == w:
                    self.ways[i] = (w, None)
                else:
                    self.ways[i] = (shown, w)
                dev = (angle - WAYS.index(self.ways[i][0]) * 90 + 180) % 360 - 180     # + = towards your left
                was = self.tilt.get(i)
                self.tilt[i] = ("Tilt_Left" if dev >= TILT_ON or was == "Tilt_Left" and dev >= TILT_OFF else
                                "Tilt_Right" if dev <= -TILT_ON or was == "Tilt_Right" and dev <= -TILT_OFF else None)
                recent = (self.leans.get(i, []) + [leans(c, width)])[-LEAN_LOOKS:]
                self.leans[i] = recent
                was = self.lean_on.get(i, (None, None))
                now_on = []
                for axis, (plus, minus) in enumerate((("Left_Near", "Right_Near"), ("Bottom_Near", "Top_Near"))):
                    m = float(np.median([r[axis] for r in recent]))
                    now_on.append(plus if m >= LEAN_ON or was[axis] == plus and m >= LEAN_OFF else
                                  minus if m <= -LEAN_ON or was[axis] == minus and m <= -LEAN_OFF else None)
                self.lean_on[i] = tuple(now_on)
        keep = max(KEEP_S, KEEP_LOOKS * self.gap)
        on = set()
        for i, t in list(self.last.items()):
            if now - t > keep:
                for d in (self.last, self.run, self.ways, self.tilt, self.leans, self.lean_on, self.dial, self.steps,
                          self.step_wait):
                    d.pop(i, None)
            elif self.run.get(i, 0) >= ON_LOOKS or i in self.on_ids:
                on.add(i)
        self.on_ids = on
        out = set()
        for i in on:
            k = i + 1
            out |= {"Marker_%d" % k, "Marker_%d_%s" % (k, self.ways[i][0])}
            out |= {"Marker_%d_%s" % (k, t) for t in (self.tilt.get(i),) + self.lean_on.get(i, (None, None)) if t}
            wait = self.step_wait.get(i, 0)
            if wait:
                self.step_wait[i] = wait - 1
            elif self.steps.get(i):
                out.add("Marker_%d_%s" % (k, self.steps[i].pop(0)))
                self.step_wait[i] = TURN_GAP
        return out

    on_ids = frozenset()


def number(tag_id):
    """A tag id as the person sees it on the sheet: marker 1..10."""
    return tag_id + 1


def camera_matrix(w, h, fov=FOV_DEG):
    f = (w / 2) / math.tan(math.radians(fov) / 2)
    return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], np.float64)


def pose(corners, w, h, size_cm=5.0):
    """The tag's place in the tracker's terms (Pose: yaw / pitch = direction from the camera to its middle, + = your
    right / up; roll = its top edge's slope, + = tilted to your right; x / y / z in cm), or None."""
    k = camera_matrix(w, h)
    f = k[0][0]
    c = corners.mean(axis=0)
    side = np.mean([np.linalg.norm(corners[i] - corners[(i + 1) % 4]) for i in range(4)])
    if side < 4:
        return None
    dist = size_cm * f / side
    x, y = -(c[0] - w / 2) / f * dist, (h / 2 - c[1]) / f * dist    # cm, + = your right / up
    (x0, y0), (x1, y1) = corners[0], corners[1]          # top left -> top right of the printed tag
    roll = -math.degrees(math.atan2(y1 - y0, x1 - x0))
    # the tag's shift as a turn of a head with the tag HEAD_CM in front of its turning point (about degrees, so
    # dwell circles, nod swings and drag distances mean about the same as with the face)
    return Pose(math.degrees(x / HEAD_CM), math.degrees(y / HEAD_CM), roll, x, y, -dist)


def _values(p):
    return np.array([p.yaw, p.pitch, p.roll, p.x, p.y, p.z])


def fit(pairs):
    """(face, tag) value pairs -> (scale, shift) per value with face ~ scale x tag + shift (least squares), or None
    while the tag has not moved enough to tell its scale (yaw and pitch both need SPREAD)."""
    if len(pairs) < 30:
        return None
    face = np.array([a for a, _ in pairs])
    tag = np.array([b for _, b in pairs])
    if tag[:, 0].std() < SPREAD or tag[:, 1].std() < SPREAD:
        return None
    scale, shift = np.ones(6), np.zeros(6)
    for i in range(6):
        t, f = tag[:, i], face[:, i]
        if t.std() > 1e-6:
            scale[i] = np.cov(t, f)[0, 1] / t.var(ddof=1)
        shift[i] = f.mean() - scale[i] * t.mean()
    return scale, shift


class MarkerTracker:
    """The face tracker (tracker.Tracker or faceviews.MultiTracker) with the marker beside it; used by the engine like
    a Tracker. source: "face" / "marker" / "either" (see the module text)."""

    def __init__(self, inner, source="either", size_cm=5.0, want=ANY):
        self.inner, self.source, self.size_cm = inner, source, size_cm
        self.tags = None                # {id: corners} of every marker in the last look; None: this picture not looked at
        self.all_tags = {}              # ... of the last look (for drawing)
        self.used = True                # set by the engine: something uses the markers (look in every picture)
        self.look = True                # set by the engine: the feature is on (off: never looked for, unless they
                                        # give the head's turn)
        self._looks = 0
        self._grey = None               # the grey picture of the last look, and per marker how many looks followed
        self._followed = {}
        self.tag_width, self.tag_height = 640, 480
        self.want = want if want == ANY or 0 <= want < MARKERS else ANY
        self.seen_id = None             # the id of the tag found in the last picture
        self.det = detector()
        self.corners = None             # the tag's corners in the last picture (for drawing), or None
        self.marker_pose = None
        self.pairs = collections.deque(maxlen=LEARN)
        self.fit = None                 # "either": per value (scale, shift): face = scale x tag + shift, from the pairs
        self.standing_in = False        # "either": the tag gives the head now (the face is lost)
        self._last_frame = None

    def read(self):
        face = self.inner.read()
        frame = getattr(self.inner, "frame", None)
        fresh = frame is not None and frame is not self._last_frame
        self._last_frame = frame
        self.tags = None
        if not fresh:
            self.corners = self.marker_pose = self.seen_id = None
            self.standing_in = False
            return face if self.source != "marker" else None
        self._looks += 1
        if self.source == "face" and (not self.look or not self.used and self._looks % LOOK_IDLE):
            self.all_tags = {} if not self.look else self.all_tags
            if not self.look:
                self._grey, self._followed = None, {}
            return face                         # (nothing uses them: not every picture)
        grey = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        tags = find_all(self.det, grey)
        seen = set(tags)
        # missed now but found (or followed) in the last look: follow its corners through the blur of a moving card
        before = self.all_tags if self._grey is not None and self._grey.shape == grey.shape else {}
        for i, c in before.items():
            if i not in tags and self._followed.get(i, 0) < FOLLOW_LOOKS:
                moved = follow(self._grey, grey, c)
                if moved is not None:
                    tags[i] = moved
                    self._followed[i] = self._followed.get(i, 0) + 1
        self._followed = {i: n for i, n in self._followed.items() if i in tags and i not in seen}   # found: counts again
        self._grey = grey
        self.tags = self.all_tags = tags
        self.tag_height, self.tag_width = frame.shape[:2]
        found = self._pick(self.tags)
        if self.source == "face":
            self.corners, self.seen_id, self.marker_pose, self.standing_in = None, None, None, False
            return face
        self.corners = found[0] if found else None
        self.seen_id = found[1] if found else None
        h, w = frame.shape[:2]
        self.marker_pose = pose(found[0], w, h, self.size_cm) if found else None
        if self.source == "marker":
            self.standing_in = self.marker_pose is not None
            return self.marker_pose
        self.standing_in = False
        if face is not None:
            if self.marker_pose is not None:
                self.pairs.append((_values(face), _values(self.marker_pose)))
                if len(self.pairs) % 30 == 0:
                    self.fit = fit(self.pairs)
            return face
        if self.marker_pose is None or self.fit is None:
            return None
        self.standing_in = True
        scale, shift = self.fit
        return Pose(*map(float, scale * _values(self.marker_pose) + shift))

    def _pick(self, tags):
        """The marker that points: the wanted one, or the biggest (ANY): (corners, id) or None."""
        keep = [i for i in tags if self.want == ANY or i == self.want]
        if not keep:
            return None
        i = max(keep, key=lambda i: cv2.contourArea(tags[i].astype(np.float32)))
        return tags[i], i

    def __getattr__(self, name):
        # everything else (frame, face points, expressions, work_ms ...) from the face tracker
        if name in ("inner", "source", "size_cm", "det", "corners", "marker_pose", "pairs", "fit", "standing_in",
                    "_last_frame", "want", "seen_id", "tags", "all_tags", "used", "_looks", "look", "tag_width"):
            raise AttributeError(name)
        return getattr(self.__dict__["inner"], name)

    def close(self):
        self.inner.close()


def sheet_pages(size_cm=5.0, ids=range(MARKERS), dpi=300):
    """The printable markers: A4 pages (grey pictures, dpi) with each tag at size_cm (the black square's side), a white
    edge and a cut line around it, "Marker N" and its size under it; as many on a page as fit."""
    a4 = (int(210 / 25.4 * dpi), int(297 / 25.4 * dpi))
    mm = dpi / 25.4
    d = cv2.aruco.getPredefinedDictionary(FAMILY)
    px = int(size_cm * 10 * mm)
    margin = max(int(px / 8), int(4 * mm))      # (a white edge around it: the tag needs it to be found)
    cell = px + 2 * margin
    text_h, gap, side = int(9 * mm), int(7 * mm), int(15 * mm)
    cols = max(1, (a4[0] - 2 * side + gap) // (cell + gap))
    rows = max(1, (a4[1] - 2 * side - int(8 * mm) + gap) // (cell + text_h + gap))
    left = (a4[0] - cols * cell - (cols - 1) * gap) // 2         # (the grid in the middle of the page)
    pages, ids = [], list(ids)
    for start in range(0, len(ids), cols * rows):
        page = np.full((a4[1], a4[0]), 255, np.uint8)
        for k, tag_id in enumerate(ids[start:start + cols * rows]):
            r, c = divmod(k, cols)
            x, y = left + c * (cell + gap), side + r * (cell + text_h + gap)
            page[y + margin:y + margin + px, x + margin:x + margin + px] = cv2.aruco.generateImageMarker(
                d, tag_id, px, borderBits=1)
            cv2.rectangle(page, (x, y), (x + cell, y + cell), 180, 2)          # cut line
            cv2.putText(page, "Marker %d   (%g cm)" % (number(tag_id), size_cm), (x, y + cell + int(6 * mm)),
                        cv2.FONT_HERSHEY_SIMPLEX, dpi / 220, 0, max(1, dpi // 120))
        cv2.putText(page, "Unhindered markers (AprilTag 36h11): print at 100 %, cut out one with its white edge",
                    (side, a4[1] - int(10 * mm)), cv2.FONT_HERSHEY_SIMPLEX, dpi / 330, 0, max(1, dpi // 300))
        pages.append(page)
    return pages


def sheet_pdf(path, size_cm=5.0, ids=range(MARKERS), dpi=300):
    """The markers as an A4 PDF (sheet_pages; printed at 100 % each tag has its real size). Needs a running
    QGuiApplication. -> path."""
    from PySide6.QtCore import QMarginsF, QRectF
    from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter
    pdf = QPdfWriter(str(path))
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
    pdf.setResolution(dpi)
    pdf.setTitle("Unhindered markers")
    painter = QPainter(pdf)
    for i, page in enumerate(sheet_pages(size_cm, ids, dpi)):
        if i:
            pdf.newPage()
        img = QImage(page.data, page.shape[1], page.shape[0], page.strides[0], QImage.Format_Grayscale8)
        painter.drawImage(QRectF(0, 0, pdf.width(), pdf.height()), img)
    painter.end()
    return path
