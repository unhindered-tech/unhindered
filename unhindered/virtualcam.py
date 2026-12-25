"""The camera picture as a webcam for other programs (Zoom, Teams, Meet ...): while Unhindered uses the real camera
they cannot, so the app passes its picture on through a virtual camera.

Linux: the v4l2loopback kernel module (in recent kernels, or the v4l2loopback-dkms package) makes a camera device that
programs read and Unhindered writes to: frames in YUV 4:2:0 (I420), the format browsers and meeting programs take.
Loading the module needs administrator rights once (setup_command(): the system's own password prompt), after that
it loads at every start.
Windows: programs only take a camera made by an installed driver-like part. OBS Studio (free) brings one, "OBS Virtual
Camera", which shows the pictures any program puts in a piece of shared memory with an agreed name and layout
(ObsCamera); OBS itself need not run.
Only the picture goes to the device; what a meeting program does with it is up to that program.
"""
import os
import struct
from pathlib import Path

import numpy as np

LABEL = "Unhindered camera"             # the name meeting programs show
OBS_LABEL = "OBS Virtual Camera"        # ... on Windows
OBS_CLASS = r"CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32"
OBS_PAGE = "https://obsproject.com"
MODPROBE_CONF = "/etc/modprobe.d/unhindered-camera.conf"
MODULES_LOAD = "/etc/modules-load.d/unhindered-camera.conf"
OPTIONS = 'devices=1 exclusive_caps=1 card_label="%s"' % LABEL
# ioctl VIDIOC_S_FMT = _IOWR('V', 5, struct v4l2_format): struct of 208 bytes on 64-bit Linux (type, padding, then
# the 200-byte union, 8-aligned)
VIDIOC_S_FMT = (3 << 30) | (208 << 16) | (ord("V") << 8) | 5
BUF_TYPE_VIDEO_OUTPUT = 2
FIELD_NONE = 1
COLORSPACE_SRGB = 8
PIX_I420 = struct.unpack("<I", b"YU12")[0]


def available():
    """Can there be a virtual camera on this system (Linux, the module present)?"""
    from .system import PLATFORM
    if PLATFORM == "windows":
        return True                             # (with OBS Studio installed: find_device)
    if PLATFORM != "linux":
        return False
    release = os.uname().release
    return any(Path("/lib/modules", release).rglob("v4l2loopback.ko*")) or Path("/sys/module/v4l2loopback").exists()


def find_device(root="/sys/class/video4linux"):
    """The virtual camera's device (/dev/videoN; Windows: OBS's camera) when it is there, else None."""
    from .system import PLATFORM
    if PLATFORM == "windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, OBS_CLASS) as k:
                return OBS_LABEL if Path(winreg.QueryValueEx(k, "")[0]).exists() else None
        except (ImportError, OSError):
            return None
    for d in sorted(Path(root).glob("video*")):
        try:
            if (d / "name").read_text().strip() == LABEL:
                return "/dev/" + d.name
        except OSError:
            continue
    return None


def _script():
    """Writes the module's options and the load-at-start file, then (re)loads the module with those options."""
    import shlex
    return ("printf '%%s\\n' %s > %s && echo v4l2loopback > %s && modprobe -r v4l2loopback 2>/dev/null; "
            "modprobe v4l2loopback") % (shlex.quote("options v4l2loopback " + OPTIONS), MODPROBE_CONF, MODULES_LOAD)


def setup_command():
    """The command that loads the module now and at every start, with the system's password prompt. Started by
    the user's service manager (systemd-run --user): inside the app's network lock no program may gain
    administrator rights (the lock sets no_new_privs; pkexec there exits with 127 at once)."""
    import os
    from .launch import PASS_ENV
    env = ["--setenv=%s=%s" % (k, os.environ[k]) for k in PASS_ENV if os.environ.get(k)]
    return ["systemd-run", "--user", "--wait", "--pipe", "--quiet", "--collect", *env, "--",
            "pkexec", "/bin/sh", "-c", _script()]


def manual_command():
    """The same as a terminal command (when the password prompt cannot be shown)."""
    import shlex
    return "sudo sh -c %s" % shlex.quote(_script())


def format_struct(width, height):
    """struct v4l2_format for an I420 output stream of this size."""
    pix = struct.pack("<12I", width, height, PIX_I420, FIELD_NONE, width, width * height * 3 // 2, COLORSPACE_SRGB,
                      0, 0, 0, 0, 0)
    return struct.pack("<I4x", BUF_TYPE_VIDEO_OUTPUT) + pix + bytes(200 - len(pix))


def to_i420(bgr):
    """A camera frame (BGR) -> I420 bytes (sizes made even, as 4:2:0 needs)."""
    import cv2
    h, w = bgr.shape[:2]
    bgr = bgr[: h - h % 2, : w - w % 2]
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420).tobytes()


class VirtualCamera:
    """Writes frames to the virtual camera device; the format follows the first frame's size."""

    def __init__(self, device, ioctl=None, opener=None):
        self.device = device
        self._ioctl = ioctl
        self._open = opener or (lambda path: os.open(path, os.O_WRONLY))
        self.fd, self.size = None, None

    def write(self, bgr):
        h, w = bgr.shape[:2]
        size = (w - w % 2, h - h % 2)
        if self.fd is None or size != self.size:
            self.close()
            self.fd = self._open(self.device)
            if self._ioctl is None:
                import fcntl
                self._ioctl = fcntl.ioctl
            self._ioctl(self.fd, VIDIOC_S_FMT, format_struct(*size))
            self.size = size
        os.write(self.fd, to_i420(bgr))

    def blank(self):
        """A dark frame (tracking stopped: meeting programs show this instead of the last picture)."""
        if self.size is not None and self.fd is not None:
            w, h = self.size
            os.write(self.fd, to_i420(np.full((h, w, 3), 24, np.uint8)))

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None


class ObsCamera:
    """Pictures for the OBS virtual camera: shared memory with a header (which of three pictures is the newest, their
    size) and the pictures in NV12, each after a time stamp."""
    NAME, HEADER, FRAME_HEADER = "OBSVirtualCamVideo", 96, 32
    STARTING, READY, STOPPING = 1, 2, 3

    def __init__(self, device=None, memory=None):
        self.memory, self.map, self.size, self.count = memory, None, None, 0

    def _start(self, w, h):
        import mmap
        self.size, self.count = (w, h), 0
        frame = w * h * 3 // 2
        self.places, at = [], self.HEADER
        for _ in range(3):
            self.places.append(at)
            at = (at + frame + self.FRAME_HEADER + 31) // 32 * 32
        self.map = (self.memory or (lambda size: mmap.mmap(-1, size, tagname=self.NAME)))(at)
        self.map[:80] = struct.pack("<9I4xQ32x", 0, 0, self.STARTING, *self.places, 0, w, h, 10_000_000 // 30)

    def write(self, bgr):
        import cv2
        import time
        h, w = bgr.shape[:2]
        w, h = w - w % 4, h - h % 2
        if self.size != (w, h) or self.map is None:
            self.close()
            self._start(w, h)
        yuv = cv2.cvtColor(bgr[:h, :w], cv2.COLOR_BGR2YUV_I420).reshape(-1)
        n = w * h
        nv12 = np.empty(n * 3 // 2, np.uint8)
        nv12[:n], nv12[n::2], nv12[n + 1::2] = yuv[:n], yuv[n:n + n // 4], yuv[n + n // 4:]
        self.count += 1
        at = self.places[self.count % 3]
        self.map[:4] = struct.pack("<I", self.count)
        self.map[at:at + 8] = struct.pack("<Q", time.perf_counter_ns())
        self.map[at + self.FRAME_HEADER:at + self.FRAME_HEADER + len(nv12)] = nv12.tobytes()
        self.map[4:12] = struct.pack("<II", self.count, self.READY)

    def blank(self):
        if self.size is not None and self.map is not None:
            w, h = self.size
            self.write(np.full((h, w, 3), 24, np.uint8))

    def close(self):
        if self.map is not None:
            self.map[8:12] = struct.pack("<I", self.STOPPING)
            self.map.close()
        self.map = None


def loops(device, main):
    """Whether sending to this virtual camera would feed the picture back in: the camera Unhindered reads is that
    camera (Windows: OBS's camera is a normal camera in the list; Linux leaves Unhindered's own out of it)."""
    if device != OBS_LABEL:
        return False
    from .system import _windows_cameras
    them = _windows_cameras()
    return isinstance(main, int) and 0 <= main < len(them) and them[main][0] == OBS_LABEL


def camera(device):
    """What writes pictures to this device (find_device)."""
    return ObsCamera() if device == OBS_LABEL else VirtualCamera(device)


SIZE_SENDING = (1280, 720)              # the camera picture while meeting programs get it (sharper; MJPG)
SIZE_NORMAL = (640, 480)                # otherwise: enough for tracking, cheaper


# performance presets (app key "performance"): the main camera's size and frame rate
PRESETS = {"old": ((424, 240), 15), "balanced": (None, 30), "best": ((1280, 720), 30)}


def camera_size(cfg):
    """The size to open the camera at: bigger while the picture goes to meeting programs; else the performance
    preset's (old computer: small; balanced: the normal size; best: big)."""
    if cfg.get("virtual_camera", "off") != "off":
        return SIZE_SENDING
    size = PRESETS.get(cfg.get("performance", "balanced"), PRESETS["balanced"])[0]
    return size or SIZE_NORMAL


def camera_fps(cfg):
    """The main camera's frame rate: 15 for an old computer (about half the work), else 30."""
    return PRESETS.get(cfg.get("performance", "balanced"), PRESETS["balanced"])[1]


_HAND_LINES = None


def hand_lines():
    """The connections between a hand's 21 points (MediaPipe's hand skeleton), as (n, 2) indices."""
    global _HAND_LINES
    if _HAND_LINES is None:
        from mediapipe.tasks.python.vision import HandLandmarksConnections as H
        _HAND_LINES = np.array([(c.start, c.end) for c in H.HAND_CONNECTIONS])
    return _HAND_LINES


def draw_hand(img, points, colour=(48, 160, 240)):
    """A hand's 21 points and their connections (MediaPipe's hand skeleton) onto a BGR picture."""
    import cv2
    h, w = img.shape[:2]
    xy = np.array([(p.x * w, p.y * h) for p in points], np.int32)
    if len(xy) < 21:
        return
    cv2.polylines(img, xy[hand_lines()], False, colour, 2, cv2.LINE_AA)
    for x, y in xy:
        cv2.circle(img, (int(x), int(y)), 3, colour, -1, cv2.LINE_AA)


def caption(img, text):
    """Subtitles: a line of text in a dark band along the bottom of a BGR picture (drawn in place with Qt, so any
    letters work)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    if not text:
        return
    h, w = img.shape[:2]
    qimg = QImage(img.data, w, h, img.strides[0], QImage.Format_BGR888)
    p = QPainter(qimg)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    font = QFont()
    font.setPixelSize(max(12, int(h * 0.042)))
    p.setFont(font)
    band = int(h * 0.085)
    p.fillRect(QRectF(0, h - band, w, band), QColor(0, 0, 0, 160))
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRectF(w * 0.03, h - band, w * 0.94, band), Qt.AlignCenter | Qt.TextSingleLine,
               p.fontMetrics().elidedText(text, Qt.ElideRight, int(w * 0.94)))
    p.end()
