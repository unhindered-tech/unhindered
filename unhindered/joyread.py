"""Reading a real game controller (for the minigames' "Play with: a game controller"): its left stick and its A
button. Linux: the kernel's joystick device /dev/input/jsN (8-byte events: time, value, type, number; readable for
the person at the desk through the desktop's own rules for game controllers); our own virtual controller
(gamepad.py, a uinput device under /sys/devices/virtual) is never read. Windows: XInput (the first connected one).
Elsewhere, or with none connected: nothing."""
import glob
import os
import struct
import sys

EVENT = struct.Struct("IhBB")                   # time (ms), value, type, number
BUTTON, AXIS, INIT = 0x01, 0x02, 0x80
DEAD = 0.15                                     # a stick this close to the middle counts as the middle


def _ours(js):
    """Our own virtual controller (a uinput device) is under /sys/devices/virtual."""
    try:
        return "/virtual/" in os.path.realpath("/sys/class/input/%s/device" % os.path.basename(js))
    except OSError:
        return False


class Controller:
    """poll() -> (x, y, a) with the stick -1..1 (right, down positive) and A held, or None when there is none."""

    def __init__(self, devices=None):
        self.fd, self.state = None, [0.0, 0.0, False]
        self.devices = devices                  # (checks: other device paths)
        self.windows = sys.platform == "win32"
        self._xinput = None

    def _open(self):
        for path in sorted(self.devices if self.devices is not None else glob.glob("/dev/input/js*")):
            if _ours(path):
                continue
            try:
                self.fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
                return True
            except OSError:
                continue
        return False

    def poll(self):
        if self.windows:
            return self._poll_windows()
        if self.fd is None and not self._open():
            return None
        while True:
            try:
                data = os.read(self.fd, EVENT.size * 32)
            except BlockingIOError:
                break
            except OSError:                     # unplugged: look again next time
                self.close()
                return None
            if not data:
                break
            for k in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _, value, kind, number = EVENT.unpack_from(data, k)
                kind &= ~INIT
                if kind == AXIS and number in (0, 1):
                    self.state[number] = value / 32767.0
                elif kind == BUTTON and number == 0:
                    self.state[2] = bool(value)
        return self._shaped()

    def _shaped(self):
        x, y, a = self.state
        x, y = (0.0 if abs(v) < DEAD else v for v in (x, y))
        return x, y, a

    def _poll_windows(self):
        import ctypes
        if self._xinput is None:
            for name in ("xinput1_4", "xinput9_1_0", "xinput1_3"):
                try:
                    self._xinput = ctypes.windll.LoadLibrary(name)
                    break
                except OSError:
                    continue
            else:
                self._xinput = False
        if not self._xinput:
            return None

        class State(ctypes.Structure):
            _fields_ = [("packet", ctypes.c_uint32), ("buttons", ctypes.c_uint16), ("lt", ctypes.c_uint8),
                        ("rt", ctypes.c_uint8), ("lx", ctypes.c_int16), ("ly", ctypes.c_int16),
                        ("rx", ctypes.c_int16), ("ry", ctypes.c_int16)]
        st = State()
        for user in range(4):
            if self._xinput.XInputGetState(user, ctypes.byref(st)) == 0:
                self.state = [st.lx / 32767.0, -st.ly / 32767.0, bool(st.buttons & 0x1000)]   # (XInput: up is +)
                return self._shaped()
        return None

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
