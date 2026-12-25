"""A virtual Xbox One controller: games see a real gamepad, so gestures and the head can play any game that takes a
controller (Linux: uinput, like the virtual mouse; Windows: VIIPER with the usbip-win2 driver, see ViiperGamepad;
made only when something uses it).

The device has the codes the Linux xpad driver gives a real Xbox One controller (buttons BTN_SOUTH .. BTN_THUMBR,
sticks ABS_X/Y and ABS_RX/RY, triggers ABS_Z / ABS_RZ, the d-pad as ABS_HAT0X/Y) and the Xbox One S controller's
USB ids, which SDL (most games, Steam) and Proton read as an Xbox controller with the usual layout.

Parts (PARTS) are what a binding holds: a button, a trigger pulled all the way, a d-pad direction or a stick pushed
all the way one way. The head can also drive a stick (stick()); a stick direction held by a binding is added to it.
"""
import json
import os
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY, UI_ABS_SETUP = 0x405C5503, 0x5501, 0x5502, 0x401C5504
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 0x10, 0x11
STICK_MAX, TRIGGER_MAX = 32767, 1023
BUS_USB, VENDOR, PRODUCT, VERSION = 0x03, 0x045E, 0x02EA, 0x0301     # Microsoft Xbox One S controller
NAME = b"Microsoft X-Box One S pad"     # (the xpad driver's name for it)

# part -> (shown name, kind, code): kind "button" (a key code), "trigger" (an axis 0..TRIGGER_MAX), "hat" (axis,
# -1 / +1), "stick" (axis, -1 / +1: pushed all the way)
PARTS = {
    "A": ("A", "button", 0x130), "B": ("B", "button", 0x131), "X": ("X", "button", 0x133),
    "Y": ("Y", "button", 0x134),
    "LB": ("Left bumper (LB)", "button", 0x136), "RB": ("Right bumper (RB)", "button", 0x137),
    "LT": ("Left trigger (LT)", "trigger", ABS_Z), "RT": ("Right trigger (RT)", "trigger", ABS_RZ),
    "View": ("View", "button", 0x13A), "Menu": ("Menu", "button", 0x13B), "Xbox": ("Xbox button", "button", 0x13C),
    "LS": ("Left stick click (LS)", "button", 0x13D), "RS": ("Right stick click (RS)", "button", 0x13E),
    "Up": ("D-pad up", "hat", (ABS_HAT0Y, -1)), "Down": ("D-pad down", "hat", (ABS_HAT0Y, 1)),
    "Left": ("D-pad left", "hat", (ABS_HAT0X, -1)), "Right": ("D-pad right", "hat", (ABS_HAT0X, 1)),
    "LS_Up": ("Left stick up", "stick", (ABS_Y, -1)), "LS_Down": ("Left stick down", "stick", (ABS_Y, 1)),
    "LS_Left": ("Left stick left", "stick", (ABS_X, -1)), "LS_Right": ("Left stick right", "stick", (ABS_X, 1)),
    "RS_Up": ("Right stick up", "stick", (ABS_RY, -1)), "RS_Down": ("Right stick down", "stick", (ABS_RY, 1)),
    "RS_Left": ("Right stick left", "stick", (ABS_RX, -1)), "RS_Right": ("Right stick right", "stick", (ABS_RX, 1)),
}
STICKS = {"left": (ABS_X, ABS_Y), "right": (ABS_RX, ABS_RY)}
HEAD_STICK = {"left_stick": "left", "right_stick": "right"}    # profile joy_output -> the stick the head drives


def part_name(part):
    """The shown name of a part (translated)."""
    from .i18n import tr
    return tr(PARTS[part][0]) if part in PARTS else part


class Unavailable(Exception):
    """No virtual controller on this system (no uinput access, or not built for this system yet)."""


def VirtualGamepad(**kw):
    """The virtual controller for this system (Unavailable when it has none). Keyword arguments replace the
    device's system calls (checks): they always make the uinput one."""
    from .system import PLATFORM
    if PLATFORM == "windows" and not kw:
        return ViiperGamepad()
    return UinputGamepad(**kw)


class Gamepad:
    """What every virtual controller shares: parts held, the head's sticks, the state to send. A system's device
    sends what changed (_send)."""

    def _start(self):
        self.held = set()                       # parts held now
        self.head = {"left": (0.0, 0.0), "right": (0.0, 0.0)}   # stick deflection from the head (-1..1)
        self.sent = self.state()                # axis / key code -> the value last sent (a new one is at rest)

    def set(self, part, down):
        """A part held (True) or let go."""
        if part not in PARTS or (part in self.held) == bool(down):
            return
        (self.held.add if down else self.held.discard)(part)
        self._send()

    def stick(self, side, x, y):
        """The head's deflection of a stick (-1..1 each; + = right / down)."""
        self.head[side] = (max(-1.0, min(1.0, x)), max(-1.0, min(1.0, y)))
        self._send()

    def release(self):
        """Everything let go and the sticks centred (tracking off, stopped)."""
        self.held.clear()
        self.head = {"left": (0.0, 0.0), "right": (0.0, 0.0)}
        self._send()

    def state(self):
        """{key or axis code: value} for the parts held and the head's sticks."""
        out = {code: 0 for _, kind, code in PARTS.values() if kind == "button"}
        out.update({ABS_Z: 0, ABS_RZ: 0, ABS_HAT0X: 0, ABS_HAT0Y: 0})
        push = {a: 0.0 for a in (ABS_X, ABS_Y, ABS_RX, ABS_RY)}
        for side, (x, y) in self.head.items():
            ax, ay = STICKS[side]
            push[ax] += x
            push[ay] += y
        for part in self.held:
            _, kind, code = PARTS[part]
            if kind == "button":
                out[code] = 1
            elif kind == "trigger":
                out[code] = TRIGGER_MAX
            elif kind == "hat":
                out[code[0]] += code[1]         # (up and down together: centred, as a real d-pad cannot do both)
            else:
                push[code[0]] += code[1]
        for axis, v in push.items():
            out[axis] = round(max(-1.0, min(1.0, v)) * STICK_MAX)
        return out

class UinputGamepad(Gamepad):
    def __init__(self, open_=os.open, ioctl=None, write=os.write):
        if ioctl is None:
            import fcntl
            ioctl = fcntl.ioctl
        self._write = write
        try:
            self.fd = open_("/dev/uinput", os.O_WRONLY | getattr(os, "O_NONBLOCK", 0))   # (Linux; checks elsewhere)
        except OSError as e:
            raise Unavailable("no access to /dev/uinput: %s" % e)
        ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        for _, kind, code in PARTS.values():
            if kind == "button":
                ioctl(self.fd, UI_SET_KEYBIT, code)
        ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
        axes = [(a, -32768, STICK_MAX, 16, 128) for a in (ABS_X, ABS_Y, ABS_RX, ABS_RY)]
        axes += [(a, 0, TRIGGER_MAX, 0, 0) for a in (ABS_Z, ABS_RZ)] + [(a, -1, 1, 0, 0) for a in (ABS_HAT0X, ABS_HAT0Y)]
        for code, lo, hi, fuzz, flat in axes:
            ioctl(self.fd, UI_SET_ABSBIT, code)
            ioctl(self.fd, UI_ABS_SETUP, struct.pack("<HxxIiiiii", code, 0, lo, hi, fuzz, flat, 0))
        ioctl(self.fd, UI_DEV_SETUP, struct.pack("<HHHH80sI", BUS_USB, VENDOR, PRODUCT, VERSION, NAME, 0))
        ioctl(self.fd, UI_DEV_CREATE)
        self._ioctl = ioctl
        self._start()

    def _send(self):
        ev = b""
        for code, value in self.state().items():
            if self.sent.get(code) != value:
                self.sent[code] = value
                kind = EV_ABS if code < 0x100 else EV_KEY
                ev += struct.pack("<qqHHi", 0, 0, kind, code, value)
        if ev:
            self._write(self.fd, ev + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))

    def close(self):
        try:
            self.release()
            self._ioctl(self.fd, UI_DEV_DESTROY)
            os.close(self.fd)
        except OSError:
            pass


# ---- Windows: VIIPER (github.com/Alia5/VIIPER, GPL-3.0) + the usbip-win2 driver (BSD-2-Clause) -------------------
# VIIPER makes a USB Xbox 360 controller that Windows attaches through usbip-win2's virtual host controller: XInput,
# Steam and games see an ordinary wired controller. Unhindered starts its own VIIPER (VIIPER_EXE, bundled) on this
# computer's addresses only and with its update check off, talks to it over 127.0.0.1, and ends it on close.
API_PORT, USB_PORT = 3242, 3241
USBIP_DIR = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "USBip"
USBIP_PAGE = "https://github.com/vadimgrn/usbip-win2/releases"
ADD_WAIT_S, START_WAIT_S = 10.0, 8.0
# Linux code -> XInput button bit (VIIPER's packets carry XInput's layout)
XINPUT_BITS = {0x130: 0x1000, 0x131: 0x2000, 0x133: 0x4000, 0x134: 0x8000, 0x136: 0x100, 0x137: 0x200,
               0x13A: 0x20, 0x13B: 0x10, 0x13C: 0x400, 0x13D: 0x40, 0x13E: 0x80}
HAT_BITS = {(ABS_HAT0Y, -1): 0x1, (ABS_HAT0Y, 1): 0x2, (ABS_HAT0X, -1): 0x4, (ABS_HAT0X, 1): 0x8}


def viiper_exe():
    from .system import app_dir
    for p in (app_dir() / "viiper" / "viiper.exe", app_dir() / "models" / "viiper" / "viiper.exe"):
        if p.exists():
            return p
    return None


def driver_installed():
    """usbip-win2 (the driver VIIPER needs; installed by the person, with Windows' administrator question)."""
    return (USBIP_DIR / "usbip.exe").exists()


def xinput_packet(state):
    """The state (Linux codes, as Gamepad.state) as VIIPER's 20-byte Xbox 360 input: buttons, LT, RT (0..255), the
    sticks (XInput's y points up, Linux's down)."""
    buttons = 0
    for code, bit in XINPUT_BITS.items():
        if state.get(code):
            buttons |= bit
    for (axis, way), bit in HAT_BITS.items():
        if state.get(axis) == way:
            buttons |= bit
    trig = [round(state.get(a, 0) * 255 / TRIGGER_MAX) for a in (ABS_Z, ABS_RZ)]

    def axis(code, flip=False):
        v = max(-STICK_MAX, min(STICK_MAX, state.get(code, 0)))
        return -v if flip else v
    return struct.pack("<IBBhhhh6x", buttons, trig[0], trig[1], axis(ABS_X), axis(ABS_Y, True),
                       axis(ABS_RX), axis(ABS_RY, True))


def ask(command, port=API_PORT, timeout=ADD_WAIT_S, connect=socket.create_connection):
    """One VIIPER API command -> its JSON answer (Unavailable on an error answer or no answer)."""
    try:
        with connect(("127.0.0.1", port), timeout=timeout) as c:
            c.sendall(command.encode() + b"\0")
            data = b""
            while True:
                part = c.recv(4096)
                if not part:
                    break
                data += part
    except OSError as e:
        raise Unavailable("VIIPER did not answer: %s" % e)
    try:
        answer = json.loads(data.decode("utf-8", "replace").strip("\0 \r\n") or "{}")
    except ValueError:
        raise Unavailable("VIIPER answered something unexpected")
    if isinstance(answer, dict) and "status" in answer and "title" in answer:
        raise Unavailable("VIIPER: %s %s" % (answer.get("title"), answer.get("detail", "")))
    return answer


def running(connect=socket.create_connection, timeout=1.0):
    """Whether VIIPER answers on this computer (anything else on its port does not count)."""
    try:
        return ask("ping", timeout=timeout, connect=connect).get("server") == "VIIPER"
    except (Unavailable, AttributeError):
        return False


class ViiperGamepad(Gamepad):
    def __init__(self, exe=None, connect=socket.create_connection, start=subprocess.Popen, driver=None):
        self._connect, self.server, self.stream = connect, None, None
        if not (driver_installed() if driver is None else driver):
            from .i18n import tr
            raise Unavailable(tr("a virtual game controller on Windows needs the usbip-win2 driver (free, open "
                                 "source): install it with the button below, then start the tracker again"))
        if not running(connect):                                # (one already running: the person's own)
            exe = exe or viiper_exe()
            if exe is None:
                raise Unavailable("VIIPER is missing from this installation")
            env = dict(os.environ, VIIPER_NO_TRAY="true", VIIPER_UPDATE_NOTIFY="none")
            self.server = start([str(exe), "server", "--update-notify=none", "--api.addr=127.0.0.1:%d" % API_PORT,
                                 "--usb.addr=127.0.0.1:%d" % USB_PORT], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            end = time.monotonic() + START_WAIT_S
            while not running(connect):
                if time.monotonic() > end:
                    self._stop_server()
                    raise Unavailable("VIIPER did not start")
                time.sleep(0.2)
        try:
            self.bus = ask("bus/create", connect=connect)["busId"]
            self.dev = ask('bus/%s/add {"type":"xbox360"}' % self.bus, connect=connect)["devId"]
            # the device stream must open within 5 s of adding it, or VIIPER removes the device
            self.stream = connect(("127.0.0.1", API_PORT), timeout=ADD_WAIT_S)
            self.stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.stream.sendall(("bus/%s/%s" % (self.bus, self.dev)).encode() + b"\0")
        except (Unavailable, OSError, KeyError, TypeError) as e:
            self.close()
            raise e if isinstance(e, Unavailable) else Unavailable("VIIPER: %s" % e)
        self._lock = threading.Lock()
        threading.Thread(target=self._drain, name="viiper-rumble", daemon=True).start()
        self._start()
        self._send(force=True)

    def _drain(self):
        """What comes back (rumble: 2 bytes at a time) is read and dropped, so the stream never fills up."""
        try:
            self.stream.settimeout(None)
            while self.stream.recv(64):
                pass
        except OSError:
            pass

    def _send(self, force=False):
        state = self.state()
        if state == self.sent and not force:
            return
        self.sent = state
        try:
            with self._lock:
                self.stream.sendall(xinput_packet(state))
        except (OSError, AttributeError):
            pass

    def _stop_server(self):
        if self.server is not None:
            try:
                self.server.terminate()
                self.server.wait(3)
            except Exception:
                pass
            self.server = None

    def close(self):
        try:
            if getattr(self, "held", None) is not None:
                self.release()
        except Exception:
            pass
        if self.stream is not None:
            try:
                self.stream.shutdown(socket.SHUT_RDWR)          # (wakes the reader: a plain close would not)
                self.stream.close()
            except OSError:
                pass
            self.stream = None
        for command in ("bus/%s/remove %s" % (getattr(self, "bus", ""), getattr(self, "dev", "")),
                        "bus/remove %s" % getattr(self, "bus", "")):
            if hasattr(self, "dev") or (hasattr(self, "bus") and command.startswith("bus/remove")):
                try:
                    ask(command, timeout=2.0, connect=self._connect)
                except Unavailable:
                    pass
        self._stop_server()
