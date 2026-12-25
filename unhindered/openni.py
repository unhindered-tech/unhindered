"""Depth cameras that are not webcams: PrimeSense-based ones (ASUS Xtion, Xtion PRO LIVE, PrimeSense Carmine) give
no /dev/video device; they are read through OpenNI2's library (libOpenNI2.so.0, Linux package libopenni2-0, whose
udev rule gives the person access to the USB device). Each such camera gets numbers next to the /dev/videoN ones:
BASE + 10 x (the k-th device found) + its stream (0 colour, 1 infrared), and Capture reads it like a
cv2.VideoCapture, so the tracker and the extra-camera streams need nothing else. The depth stream is not used yet.

Measured on an Xtion PRO LIVE (1d27:0601): colour, infrared and depth each ~30 frames a second at 320x240 - 640x480
(bigger modes: too slow or nothing, so they are not used);
its colour and infrared cannot stream at the same time (one sensor). On an unpowered USB hub it stopped answering
right after being plugged in (its microphone too); a USB reset or a direct port brought it back."""
import ctypes as C
import threading
from pathlib import Path

import numpy as np

BASE = 1000
STREAMS = {0: "colour", 1: "infrared"}
SENSOR = {0: 2, 1: 1}                   # OpenNI sensor types: 1 infrared, 2 colour, 3 depth
RGB888, GRAY16 = 200, 203               # OpenNI pixel formats
VIDEO_MODE, MIRRORING = 3, 7            # stream properties
API_VERSION = 2002                      # OpenNI 2.2
WAIT_MS = 2000
# PrimeSense USB ids: product -> (name, has colour)
DEVICES = {"0600": ("ASUS Xtion PRO / Carmine 1.08", True), "0601": ("ASUS Xtion PRO LIVE", True),
           "0609": ("PrimeSense Carmine 1.09", True)}
VENDOR = "1d27"
INSTALL = "OpenNI2 is needed for this camera: install the package libopenni2-0"

_lib, _lock = None, threading.Lock()
_closing = []       # closes still running (left behind): OpenNI2 is not opened again alongside them


def ours(index):
    """Whether a camera number is one of these (not a /dev/videoN)."""
    try:
        return int(index) >= BASE
    except (TypeError, ValueError):
        return False


def devices(root="/sys/bus/usb/devices"):
    """The PrimeSense devices plugged in, in a fixed order: [(usb path, product id, OpenNI uri)] (from sysfs: no
    library needed, nothing opened)."""
    out = []
    for d in sorted(Path(root).glob("*")):
        try:
            if (d / "idVendor").read_text().strip() != VENDOR:
                continue
            pid = (d / "idProduct").read_text().strip()
            bus, dev = int((d / "busnum").read_text()), int((d / "devnum").read_text())
        except (OSError, ValueError):
            continue
        if pid in DEVICES:
            out.append((d.name, pid, "%s/%s@%d/%d" % (VENDOR, pid, bus, dev)))
    return out


def cameras(found=None):
    """[(number, shown name)] for the camera list (nothing opened)."""
    from .i18n import tr
    out = []
    for k, (_, pid, _) in enumerate(devices() if found is None else found):
        name, colour = DEVICES[pid]
        for s, what in STREAMS.items():
            if s == 0 and not colour:
                continue
            out.append((BASE + 10 * k + s, "%s%s (%s)" % (name, tr(" — infrared") if s == 1 else "",
                                                        tr("depth camera"))))
    return out


USBDEVFS_IOCTL = 0xC0105512           # _IOWR('U', 18, struct usbdevfs_ioctl): a request for one interface
USBDEVFS_DISCONNECT = 0x5516          # _IO('U', 22): detach the kernel driver from that interface


def quiet_microphone(usb_path, root="/sys/bus/usb/devices", dev="/dev/bus/usb"):
    """Detaches the kernel's sound driver from the camera's own microphone (Xtion PRO LIVE). Each time the camera
    stopped answering, the sound system had just failed to talk to that microphone (USB time-outs every 5 s, which
    also hung the whole sound server); with it detached, the colour stream ran without a single error. Needs only
    the access OpenNI2's udev rule gives; back after unplugging. -> the interfaces detached."""
    import fcntl
    import os
    import struct
    base = Path(root, usb_path)
    try:
        node = "%s/%03d/%03d" % (dev, int((base / "busnum").read_text()), int((base / "devnum").read_text()))
    except (OSError, ValueError):
        return []
    audio = []
    for itf in sorted(Path(root).glob(usb_path + ":*")):
        try:
            if (itf / "bInterfaceClass").read_text().strip() == "01" and (itf / "driver").exists():
                audio.append(int((itf / "bInterfaceNumber").read_text(), 16))
        except (OSError, ValueError):
            continue
    if not audio:
        return []
    done = []
    try:
        fd = os.open(node, os.O_RDWR)
    except OSError:
        return []
    try:
        for n in audio:
            try:
                fcntl.ioctl(fd, USBDEVFS_IOCTL, bytearray(struct.pack("iiP", n, USBDEVFS_DISCONNECT, 0)))
                done.append(n)
            except OSError:
                pass
    finally:
        os.close(fd)
    if done:
        print("unhindered: depth camera: its microphone detached from the sound system", flush=True)
    return done


def device_of(index):
    """The USB device a number belongs to (its colour and infrared cannot stream at once), or None."""
    k = (int(index) - BASE) // 10
    found = devices()
    return "usb:" + found[k][0] if 0 <= k < len(found) else None


class _Mode(C.Structure):
    _fields_ = [("fmt", C.c_int), ("w", C.c_int), ("h", C.c_int), ("fps", C.c_int)]


class _Sensor(C.Structure):
    _fields_ = [("type", C.c_int), ("n", C.c_int), ("modes", C.POINTER(_Mode))]


class _Frame(C.Structure):
    _fields_ = [("size", C.c_int), ("data", C.c_void_p), ("type", C.c_int), ("ts", C.c_uint64), ("index", C.c_int),
                ("w", C.c_int), ("h", C.c_int), ("mode", _Mode), ("crop", C.c_int), ("cx", C.c_int),
                ("cy", C.c_int), ("stride", C.c_int)]


def library():
    """OpenNI2, started once per program; None when it is not installed (or does not start)."""
    global _lib
    with _lock:
        if _lib is None:
            try:
                lib = C.CDLL("libOpenNI2.so.0")
            except OSError:
                _lib = False
                return None
            lib.oniGetExtendedError.restype = C.c_char_p
            lib.oniDeviceOpen.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
            lib.oniDeviceClose.argtypes = [C.c_void_p]
            lib.oniDeviceGetSensorInfo.restype = C.POINTER(_Sensor)
            lib.oniDeviceGetSensorInfo.argtypes = [C.c_void_p, C.c_int]
            lib.oniDeviceCreateStream.argtypes = [C.c_void_p, C.c_int, C.POINTER(C.c_void_p)]
            lib.oniStreamStart.argtypes = lib.oniStreamStop.argtypes = lib.oniStreamDestroy.argtypes = [C.c_void_p]
            lib.oniStreamSetProperty.argtypes = [C.c_void_p, C.c_int, C.c_void_p, C.c_int]
            lib.oniStreamReadFrame.argtypes = [C.c_void_p, C.POINTER(C.POINTER(_Frame))]
            lib.oniFrameRelease.argtypes = [C.POINTER(_Frame)]
            lib.oniWaitForAnyStream.argtypes = [C.POINTER(C.c_void_p), C.c_int, C.POINTER(C.c_int), C.c_int]
            _lib = lib if lib.oniInitialize(API_VERSION) == 0 else False
        return _lib or None


MAX_PIXELS = 640 * 480     # bigger modes over USB 2: infrared 1280x1024 gave 9 frames a second, colour 1280x720
                           # none at all (Xtion PRO LIVE, measured); the face tracker shrinks pictures anyway


def pick_mode(modes, fmt, width, height, fps):
    """The camera's video mode nearest to the wish (in its pixel format), at most MAX_PIXELS: the size first, then
    the frame rate."""
    ok = [m for m in modes if m[0] == fmt and m[1] * m[2] <= MAX_PIXELS]
    if not ok:
        return None
    return min(ok, key=lambda m: (abs(m[1] * m[2] - width * height), abs(m[3] - fps)))


class Capture:
    """One stream of a PrimeSense camera, read like cv2.VideoCapture: read() -> (ok, BGR picture). Infrared comes as
    16 bits; it is scaled to 8 by a slowly following bright level (its own projector's light varies little)."""
    FOURCC = {0: int.from_bytes(b"RGB3", "little"), 1: int.from_bytes(b"GREY", "little")}

    def __init__(self, index, lib=None):
        self.index, self.stream_no = int(index), (int(index) - BASE) % 10
        self.dev, self.stream, self.error = None, None, None
        self.want = [640, 480, 30]
        self.mode, self.modes, self.level = None, [], None
        self.fmt = RGB888 if self.stream_no == 0 else GRAY16
        self.lib = lib or library()
        if self.lib is None:
            self.error = INSTALL
            return
        found = devices()
        k = (self.index - BASE) // 10
        if not 0 <= k < len(found):
            self.error = "the depth camera is not plugged in"
            return
        quiet_microphone(found[k][0])
        self.dev = self._open_device(found[k][2].encode())
        if self.dev is not None:
            self._start()

    OPEN_WAIT_S = 10.0      # opening takes 0.4-0.7 s; a stuck camera made it wait 60-80 s (measured)

    def _open_device(self, uri):
        """The device handle, or None (self.error says why). Opened in a thread: a camera that stopped answering
        would hold the tracker for over a minute. If it opens after all once given up on, it is closed again."""
        for t in list(_closing):            # (an open running alongside an unfinished close crashed the program)
            t.join(self.CLOSE_WAIT_S)
            if t.is_alive():
                self.error = "the depth camera does not answer: unplug it and plug it in again"
                return None
            _closing.remove(t)
        dev, state = C.c_void_p(), {"rc": None, "given_up": False}
        lock = threading.Lock()

        def run():
            rc = self.lib.oniDeviceOpen(uri, C.byref(dev))
            with lock:
                state["rc"] = rc
                late = state["given_up"]
            if late and rc == 0:
                self.lib.oniDeviceClose(dev)
        t = threading.Thread(target=run, daemon=True, name="openni-open")
        t.start()
        t.join(self.OPEN_WAIT_S)
        with lock:
            if state["rc"] is None:
                state["given_up"] = True
                self.error = "the depth camera does not answer: unplug it and plug it in again"
                return None
        if state["rc"] != 0:
            self.error = "the depth camera could not be opened: %s" % self._why()
            return None
        return dev

    def _why(self):
        return (self.lib.oniGetExtendedError() or b"").decode(errors="replace").strip()

    def _start(self):
        sensor = self.lib.oniDeviceGetSensorInfo(self.dev, SENSOR[self.stream_no])
        if not sensor:
            self.error = "the depth camera has no %s picture" % STREAMS[self.stream_no]
            return
        s = sensor.contents
        self.modes = [(s.modes[i].fmt, s.modes[i].w, s.modes[i].h, s.modes[i].fps) for i in range(s.n)]
        mode = pick_mode(self.modes, self.fmt, *self.want)
        stream = C.c_void_p()
        if mode is None or self.lib.oniDeviceCreateStream(self.dev, SENSOR[self.stream_no], C.byref(stream)) != 0:
            self.error = "the depth camera's %s picture could not start: %s" % (STREAMS[self.stream_no], self._why())
            return
        m = _Mode(*mode)
        self.lib.oniStreamSetProperty(stream, VIDEO_MODE, C.byref(m), C.sizeof(m))
        off = C.c_int(0)                        # (pictures as a webcam gives them: the views mirror them)
        self.lib.oniStreamSetProperty(stream, MIRRORING, C.byref(off), C.sizeof(off))
        if self.lib.oniStreamStart(stream) != 0:
            self.error = "the depth camera's %s picture could not start: %s" % (STREAMS[self.stream_no], self._why())
            self.lib.oniStreamDestroy(stream)
            return
        self.stream, self.mode = stream, mode

    def _stop(self):
        if self.stream is not None:
            self.lib.oniStreamStop(self.stream)
            self.lib.oniStreamDestroy(self.stream)
            self.stream = None

    def isOpened(self):
        return self.stream is not None

    def read(self):
        if self.stream is None:
            return False, None
        i = C.c_int()
        if self.lib.oniWaitForAnyStream(C.byref(self.stream), 1, C.byref(i), WAIT_MS) != 0:
            return False, None                  # (no picture in time: unplugged, or stuck)
        fp = C.POINTER(_Frame)()
        if self.lib.oniStreamReadFrame(self.stream, C.byref(fp)) != 0:
            return False, None
        try:
            f = fp.contents
            if self.stream_no == 0:
                rows = np.ctypeslib.as_array(C.cast(f.data, C.POINTER(C.c_uint8)), (f.h, f.stride))
                return True, np.ascontiguousarray(rows[:, :f.w * 3].reshape(f.h, f.w, 3)[:, :, ::-1])
            rows = np.ctypeslib.as_array(C.cast(f.data, C.POINTER(C.c_uint16)), (f.h, f.stride // 2))
            return True, self.to_8bit(rows[:, :f.w])
        finally:
            self.lib.oniFrameRelease(fp)

    def to_8bit(self, ir):
        """16-bit infrared -> an 8-bit BGR picture: its bright level (99th percentile, followed slowly) = 255."""
        top = float(np.percentile(ir[::4, ::4], 99)) or 1.0
        self.level = top if self.level is None else 0.9 * self.level + 0.1 * top
        g = np.clip(ir.astype(np.float32) * (255.0 / max(self.level, 1.0)), 0, 255).astype(np.uint8)
        return np.repeat(g[:, :, None], 3, axis=2)

    def get(self, prop):
        import cv2
        if prop == cv2.CAP_PROP_FOURCC:
            return float(self.FOURCC[self.stream_no])
        if self.mode is None:
            return 0.0
        return float({cv2.CAP_PROP_FRAME_WIDTH: self.mode[1], cv2.CAP_PROP_FRAME_HEIGHT: self.mode[2],
                      cv2.CAP_PROP_FPS: self.mode[3]}.get(prop, 0.0))

    def set(self, prop, value):
        """Size and frame rate (the nearest the camera has; the stream restarts when that changes); other settings
        (MJPG, buffers) mean nothing here."""
        import cv2
        k = {cv2.CAP_PROP_FRAME_WIDTH: 0, cv2.CAP_PROP_FRAME_HEIGHT: 1, cv2.CAP_PROP_FPS: 2}.get(prop)
        if k is None or self.dev is None:
            return False
        self.want[k] = int(value)
        if pick_mode(self.modes, self.fmt, *self.want) == self.mode:
            return self.stream is not None
        self._stop()
        self._start()
        self.level = None
        return self.stream is not None

    CLOSE_WAIT_S = 2.0      # closing a camera that was unplugged never returns inside OpenNI2 (measured): not waited for

    def release(self):
        """Stops and closes, in a thread: after the camera was unplugged (or moved to another port) OpenNI2's close
        hangs for good, and the tracker must go on to open it again where it is now."""
        stream, dev = self.stream, self.dev
        self.stream = self.dev = None
        if stream is None and dev is None:
            return

        def close():
            if stream is not None:
                self.lib.oniStreamStop(stream)
                self.lib.oniStreamDestroy(stream)
            if dev is not None:
                self.lib.oniDeviceClose(dev)
        t = threading.Thread(target=close, daemon=True, name="openni-close")
        t.start()
        t.join(self.CLOSE_WAIT_S)
        if t.is_alive():
            _closing.append(t)
            print("unhindered: the depth camera did not close (unplugged?); left behind", flush=True)
