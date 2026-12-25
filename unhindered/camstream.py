"""More cameras next to the main one (the face), each with a role: "hands" (the hand recogniser looks at that camera:
a camera on a hand on the desk, a camerapad there). Each camera is read in its own thread that keeps only the newest
frame, so a slow or stalled camera never holds up the face. Any number of them (each costs CPU for what looks at
it); lower quality uses less USB bandwidth (cameras on one USB 2 bus share it).

Settings: the app key "cameras" (JSON list of {"camera": index, "role": ..., "size": "WxH", "fps": 15 | 30,
"region": [left, right, top, bottom] margins (0-1 of the picture; only the rest is used), "hands": "both" | "left" |
"right" (the hands role: which hands count), "turn": one of TURNS})."""
import json
import threading
import time

ROLES = ("hands", "face")       # what an extra camera is for: the hands; the face from another angle (faceviews.py)
SIZES = ("320x240", "424x240", "640x480", "1280x720")  # asked for (MJPG: compressed); smaller = less USB bandwidth
QUALITY = {"low": "424x240", "normal": "640x480"}       # (the first settings' "quality")
HANDS = ("both", "left", "right")
# turning the picture (before the margins are cut off): a camera looking back at a hand on the desk sees "forward"
# as down; flipped upside down, pushing the hand away moves the pointer up, as with a mouse
TURNS = {"none": None, "flip_vertical": 0, "flip_horizontal": 1, "rotate_180": -1,      # cv2.flip codes
         "rotate_90": "cw", "rotate_270": "ccw"}                                         # cv2.rotate (a quarter)
MAX_MARGIN = 0.45


def load(cfg):
    """The extra cameras from the settings: [{"camera", "role", "quality"}] (unknown roles, broken entries and the
    main camera itself left out)."""
    try:
        raw = json.loads(cfg.get("cameras") or "[]")
    except (TypeError, ValueError):
        return []
    out = []
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict) or c.get("role") not in ROLES:
            continue
        try:
            index = int(c.get("camera"))
        except (TypeError, ValueError):
            continue
        if index == cfg.get("camera") or any(o["camera"] == index for o in out):
            continue
        size = c.get("size") if c.get("size") in SIZES else QUALITY.get(c.get("quality"), "424x240")
        try:
            region = [min(max(float(v), 0.0), MAX_MARGIN) for v in c.get("region", [0, 0, 0, 0])][:4]
        except (TypeError, ValueError):
            region = [0.0] * 4
        out.append({"camera": index, "role": c["role"], "size": size, "fps": 15 if c.get("fps") == 15 else 30,
                    "region": region + [0.0] * (4 - len(region)),
                    "hands": c.get("hands") if c.get("hands") in HANDS else "both",
                    "turn": c.get("turn") if c.get("turn") in TURNS else "none"})
    return out


def same_device(cams, main, device_of=None):
    """{camera index: the camera it shares its physical device with} for extra cameras that cannot run next to the
    main camera or an earlier extra camera (the same device, e.g. a BRIO's colour and infrared cameras)."""
    from .system import camera_device
    device_of = device_of or camera_device
    taken = {}
    d = device_of(main)
    if d is not None:
        taken[d] = main
    out = {}
    for c in cams:
        d = device_of(c["camera"])
        if d is None:
            continue
        if d in taken:
            out[c["camera"]] = taken[d]
        else:
            taken[d] = c["camera"]
    return out


def turn(frame, how):
    """The picture flipped / turned as set (TURNS)."""
    code = TURNS.get(how)
    if code is None or frame is None:
        return frame
    import cv2
    if code in ("cw", "ccw"):
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE if code == "cw" else cv2.ROTATE_90_COUNTERCLOCKWISE)
    return cv2.flip(frame, code)


# the choices as shown (General page: the main camera and every extra one)
TURN_CHOICES = (("none", "as the camera gives it"), ("rotate_180", "turned around (180°)"),
                ("rotate_90", "turned a quarter clockwise"), ("rotate_270", "turned a quarter anticlockwise"),
                ("flip_vertical", "upside down (flipped)"), ("flip_horizontal", "mirrored left-right"))


def crop(frame, region):
    """The part of a picture inside the margins [left, right, top, bottom] (0-1)."""
    if not any(region):
        return frame
    h, w = frame.shape[:2]
    left, right, top, bottom = region
    return frame[int(top * h):h - int(bottom * h), int(left * w):w - int(right * w)]


def hand_sides(cam):
    """The hands that count on this camera: None (both) or the face tracker's side names (MediaPipe's own)."""
    return {"left": {"Left"}, "right": {"Right"}}.get(cam.get("hands"))


def dump(cams):
    return json.dumps(cams) if cams else ""


class Unavailable:
    """A camera that is not opened (it cannot run next to another one); it shows why."""

    def __init__(self, error):
        self.error, self.fps, self.frame = error, 0.0, None

    def latest(self, max_age=0.5):
        return None

    def close(self):
        pass


RETRY_S = 2.0           # an extra camera that cannot be opened or was lost: tried again this often


class CameraStream:
    """One extra camera, read in its own thread. latest(): the newest frame (BGR) or None; fps: frames a second."""

    def __init__(self, index, size="424x240", opener=None, fps=30, region=(0, 0, 0, 0), steady_fps=True,
                 turn="none"):
        self.index, self.size, self.fps_wanted, self.region, self.turn = index, size, fps, list(region), turn
        self.steady_fps = steady_fps
        self._open = opener or self._open_camera
        self.frame, self.t, self.fps, self.error = None, 0.0, 0.0, None
        self.whole = None                       # the newest picture before the margins are cut off (for drawing them)
        self._stop = False
        self._lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True, name="camera-%s" % index)
        self.thread.start()

    def _open_camera(self):
        import cv2
        from .system import open_camera
        cap = open_camera(self.index)
        infrared = int(cap.get(cv2.CAP_PROP_FOURCC)) == int.from_bytes(b"GREY", "little")
        w, h = (int(v) for v in self.size.split("x"))
        if not infrared:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        cap.set(cv2.CAP_PROP_FPS, self.fps_wanted)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2 if infrared else 1)
        if self.steady_fps:
            from .system import steady_frame_rate
            steady_frame_rate(self.index)
        return cap

    def _run(self):
        """Read pictures; a camera that cannot be opened or stops giving pictures (unplugged) is tried again every
        RETRY_S, with self.error saying so meanwhile (the General page shows it)."""
        from .tracker import LOST_S, LightOff
        light_off = LightOff()
        cap = None
        n, t0, last = 0, time.monotonic(), time.monotonic()
        try:
            while not self._stop:
                if cap is None:
                    try:
                        cap = self._open()
                        self.error, last = None, time.monotonic()
                    except Exception as e:      # (shown on the General page; the main camera goes on)
                        if self.error != str(e):
                            print("unhindered: extra camera %s: %s" % (self.index, e), flush=True)
                        self.error = str(e)
                        self._pause(RETRY_S)
                        continue
                ok, f = cap.read()
                if not ok:
                    if time.monotonic() - last >= LOST_S:     # unplugged: let go of it and try again
                        print("unhindered: extra camera %s: lost, waiting for it" % self.index, flush=True)
                        cap.release()
                        cap, self.error = None, "disconnected: waiting for it"
                        continue
                    time.sleep(0.05)
                    continue
                last = time.monotonic()
                if light_off(f):                # (an infrared camera's light-off frame)
                    continue
                whole = turn(f, self.turn)
                f = crop(whole, self.region)    # (only the part to look at: less work, bigger hands)
                now = time.monotonic()
                with self._lock:
                    self.frame, self.whole, self.t = f, whole, now
                n += 1
                if now - t0 >= 2.0:
                    self.fps, n, t0 = n / (now - t0), 0, now
        finally:
            if cap is not None:
                cap.release()

    def _pause(self, seconds):
        end = time.monotonic() + seconds
        while not self._stop and time.monotonic() < end:
            time.sleep(0.05)

    def latest(self, max_age=0.5):
        """The newest frame, or None when there is none newer than max_age seconds."""
        with self._lock:
            return self.frame if self.frame is not None and time.monotonic() - self.t <= max_age else None

    def close(self):
        self._stop = True
        self.thread.join(timeout=4.0)               # (a stuck camera: OpenCV gives up after 3 s, system.py)
