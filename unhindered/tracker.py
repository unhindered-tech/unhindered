"""Webcam -> MediaPipe Face Landmarker -> head pose.

Frames are only held in memory for the current detection; nothing is stored or sent.
"""
import math
import time
from dataclasses import dataclass

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision


# Face mesh points that do not move with the mouth, jaw, eyebrows or eyelids: forehead, nose
# bridge and nose, outer/inner eye corners, temples, cheekbones. Rotation is measured from these
# only, so opening your mouth (click) does not turn the view.
RIGID = [10, 151, 9, 8, 168, 6, 197, 195, 5, 4, 1, 33, 133, 362, 263, 127, 356, 234, 454,
         116, 345, 123, 352, 98, 327]


def _angles(r):
    """yaw/pitch/roll in degrees (+ = your right / up / tilted right) from a rotation matrix in
    MediaPipe's camera space (x right in the image, y up, z towards the camera)."""
    yaw = math.degrees(math.atan2(r[0][2], r[2][2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, r[1][2]))))
    roll = math.degrees(math.atan2(r[1][0], r[1][1]))
    return -yaw, pitch, roll


def _rigid_points(landmarks, w, h):
    """Rigid landmarks in camera-like space (x right, y up, z towards camera), centred and scaled
    to unit size, so leaning closer or further does not count as rotation."""
    p = np.array([(landmarks[i].x * w, -landmarks[i].y * h, -landmarks[i].z * w) for i in RIGID])
    p -= p.mean(axis=0)
    return p / np.sqrt((p ** 2).sum(axis=1).mean())


def _kabsch(ref, cur):
    """Rotation r with cur ~ r @ ref (least squares)."""
    u, _, vt = np.linalg.svd(ref.T @ cur)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    return vt.T @ np.diag([1.0, 1.0, d]) @ u.T


@dataclass
class Pose:
    yaw: float     # degrees, + = head turned to your right
    pitch: float   # degrees, + = head up
    roll: float    # degrees, + = head tilted to your right (checked: strafe direction)
    x: float       # cm, + = head moved to your right
    y: float       # cm, + = head up
    z: float       # cm, + = head towards the screen


DARK = 3.0                      # a frame darker than this on average (0-255) is black: a light-off infrared frame


def is_dark(frame):
    """Is this frame (nearly) black? Looks at every 8th pixel: about 0.1 ms."""
    return float(frame[::8, ::8].mean()) < DARK


class LightOff:
    """An infrared camera's light-off frames: black, or (with daylight or other infrared around) much darker than the
    recent lit frames. Never more than MAX_RUN in a row: a room that really got darker is accepted after that."""
    SHARE, MAX_RUN = 0.45, 3
    MIN_LEVEL = 6.0         # lit frames at least this bright (0-255) for the comparison (a dim room's lit frames: ~11)

    def __init__(self):
        self.level, self.run = None, 0

    def __call__(self, frame):
        m = float(frame[::8, ::8].mean())
        off = m < DARK or (self.level is not None and self.level > self.MIN_LEVEL and m < self.SHARE * self.level)
        if off and self.run < self.MAX_RUN:
            self.run += 1
            return True
        self.run = 0
        self.level = m if self.level is None or off else 0.9 * self.level + 0.1 * m
        return False


REF_WAIT_S = 3.0        # a face with its mouth open all the time gets its head direction after this long
LOST_S = 2.0            # no picture at all from the camera for this long: it is gone (unplugged, a loose cable)


RUNNING_AFTER = 30               # pictures through the face model before the log says it runs

class Tracker:
    turn = "none"                               # the picture turned / flipped first (camstream.TURNS; set per camera)

    def __init__(self, model, camera=0, width=640, height=480, fps=30, capture=True, steady_fps=True,
                 face_model=True):
        """capture False: no camera of its own; frames are handed to process() (another camera's pictures, e.g. a
        second view of the face from camstream.py). face_model False: the face model is never loaded (a processor
        it cannot run on): pictures are passed on for printed markers and the camera views, nothing else."""
        self.fps, self.last_read = fps, 0.0
        import collections
        self.work_ms = collections.deque(maxlen=300)    # the face model's time per frame (ms): is the computer slow?
        self.cap, self.infrared = None, False
        self.open_args = (camera, width, height, fps, steady_fps)
        self.missing_since = None               # since when the camera gives no pictures at all
        if capture:
            self._open(camera, width, height, fps)
            if steady_fps:
                from .system import steady_frame_rate
                steady_frame_rate(camera)
        from . import system
        if face_model and not system.MODELS_OFF:
            self._landmarker(model)
        else:
            self.landmarker = None
            self._state()

    def _open(self, camera, width, height, fps):
        from .system import open_camera
        self.cap = open_camera(camera)
        self.infrared = int(self.cap.get(cv2.CAP_PROP_FOURCC)) == int.from_bytes(b"GREY", "little")
        if width > 640 and not self.infrared:             # webcams give bigger pictures mostly as MJPG only
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)
        # one buffer: the newest frame, not a queue of old ones. An infrared camera whose light is on every other
        # frame (Logitech BRIO) then only gives every other frame, always the dark ones (measured: 2-4 lit frames
        # a second); with two buffers 15 a second (all its lit frames)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 2 if self.infrared else 1)

    def _landmarker(self, model):
        opts = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            output_face_blendshapes=True,                 # jawOpen: mouth click
            output_facial_transformation_matrixes=True)
        self.landmarker = vision.FaceLandmarker.create_from_options(opts)
        self._state()

    def _state(self):
        """What a tracker keeps between frames (also without the face model)."""
        self.t0 = time.monotonic()
        self.last_ms = -1                                 # last timestamp given to MediaPipe
        self.frame = self.landmarks = None
        self.mouth = 0.0                                  # 0 = closed .. 1 = wide open
        self.blendshapes = self.matrix = None             # last frame's, for --collect
        self.eye_v = None                                 # eyes looking up (+) / down (-), MediaPipe eyeLook*
        self.ref = None                                   # (rigid points, rotation) of a closed-mouth frame
        self.dark_frames = 0                              # black frames skipped (infrared light off)
        self.light_off = LightOff()

    face_off = False        # set by the engine: no face tracking at all (Features page), only the picture is passed on

    def read(self):
        """Next head pose, or None when there is no frame or no face. With a frame rate below 30 (fps), frames that
        come sooner are dropped unprocessed (a camera may ignore the asked rate): the face model runs that often."""
        ok, frame = self.cap.read()
        gap = 1.0 / self.fps if self.fps < 30 else 0.0
        while ok and gap and time.monotonic() - self.last_read < gap * 0.85:
            ok, frame = self.cap.read()
        self.last_read = time.monotonic()
        # infrared cameras with their own light (e.g. Logitech BRIO's) can send every other frame black, the light
        # off: such frames are skipped (they would count as "face lost": the pointer re-anchors, a grab lets go, the
        # views flicker). Read on until a lit one: after a skipped frame the next can be dark too (LightOff gives
        # up after MAX_RUN, so a camera that only sends dark pictures still gives them)
        while ok and frame is not None and self.light_off(frame):
            self.dark_frames += 1
            ok, frame = self.cap.read()
        if not ok:
            if self.missing_since is None:
                self.missing_since = time.monotonic()
            return None
        self.missing_since = None
        if self.turn != "none":                 # a camera mounted on its side, upside down or seen in a mirror
            from .camstream import turn
            frame = turn(frame, self.turn)
        return self.process(frame)

    open_since = None                           # (since when, the least open mouth so far, its reference)

    def process(self, frame):
        """Head pose from one frame (BGR), or None when there is no face."""
        if frame is None:
            return None
        self.frame = frame
        if self.face_off or self.landmarker is None:
            self.landmarks = self.blendshapes = self.matrix = self.eye_v = None
            self.mouth = 0.0
            return None
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        # MediaPipe needs increasing timestamps; Windows' monotonic clock ticks only every ~15.6 ms, so two frames
        # could get the same one (it stopped the tracker in the Windows VM)
        self.last_ms = max(int((time.monotonic() - self.t0) * 1000), self.last_ms + 1)
        started = time.perf_counter()
        res = self.landmarker.detect_for_video(image, self.last_ms)
        if hasattr(self, "work_ms"):
            self.work_ms.append((time.perf_counter() - started) * 1000)
            if len(self.work_ms) == RUNNING_AFTER and not getattr(self, "said_running", False):
                self.said_running = True        # (verify-privacy.sh: proof that MediaPipe really ran in its run)
                print("unhindered: face model running (%d pictures)" % RUNNING_AFTER, flush=True)
        if not res.facial_transformation_matrixes:
            self.landmarks = None
            return None
        self.landmarks = res.face_landmarks[0]
        if res.face_blendshapes:
            self.blendshapes = res.face_blendshapes[0]
            self.mouth = next((c.score for c in self.blendshapes if c.category_name == "jawOpen"), 0.0)
            b = {c.category_name: c.score for c in self.blendshapes}
            self.eye_v = (b["eyeLookUpLeft"] + b["eyeLookUpRight"] - b["eyeLookDownLeft"] - b["eyeLookDownRight"])
        m = self.matrix = np.array(res.facial_transformation_matrixes[0])  # face model -> camera space, in cm
        h, w = frame.shape[:2]
        pts = _rigid_points(self.landmarks, w, h)
        # MediaPipe's own rotation also follows the jaw. Take it once from a frame with the mouth
        # closed, then track rotation from the rigid points relative to that frame.
        if self.ref is None:
            now = time.monotonic()
            if self.open_since is None:
                self.open_since = (now, 2.0, None)
            since, least, best = self.open_since
            if self.mouth < least:
                self.open_since = (since, self.mouth, (pts, m[:3, :3]))
            if self.mouth > 0.15 and now - since < REF_WAIT_S:
                return None
            self.ref = self.open_since[2]       # (a mouth that never closes: where it was open least)
        rot = _kabsch(self.ref[0], pts) @ self.ref[1]
        yaw, pitch, roll = _angles(rot)
        return Pose(yaw, pitch, roll, -m[0][3], m[1][3], m[2][3])

    def camera_lost(self):
        """No picture at all for LOST_S (not "no face": no frame): the camera was unplugged or stopped."""
        return self.missing_since is not None and time.monotonic() - self.missing_since >= LOST_S

    def reopen(self, camera=None):
        """Open the camera again (after it was lost), or another number (the same camera plugged in again may get
        one); RuntimeError while it is not there."""
        old, width, height, fps, steady_fps = self.open_args
        camera = old if camera is None else camera
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        self._open(camera, width, height, fps)
        self.open_args = (camera, width, height, fps, steady_fps)
        if steady_fps:
            from .system import steady_frame_rate
            steady_frame_rate(camera)
        self.missing_since = None

    def close(self):
        if self.landmarker is not None:
            self.landmarker.close()
        if self.cap is not None:
            self.cap.release()
