"""Where the head pose goes: a virtual mouse (uinput) or OpenTrack UDP on this machine."""
import ctypes
import threading
import time
import math
import os
import struct
import subprocess

from .bindings import ACTIONS as BINDING_ACTIONS, CLICKS as CLICK_ACTIONS, active as binding_active
from .keynames import MODIFIERS, parse

EV_SYN, EV_KEY, EV_REL, REL_X, REL_Y, BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0, 1, 2, 0, 1, 0x110, 0x111, 0x112
REL_WHEEL, REL_WHEEL_HI_RES = 8, 11     # wheel: 1 notch = 120 hi-res units (smooth scrolling where apps can)
REL_HWHEEL, REL_HWHEEL_HI_RES = 6, 12   # sideways wheel (horizontal scrolling)
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT = 0x40045564, 0x40045565, 0x40045566
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405C5503, 0x5501, 0x5502
EV_ABS, ABS_X, ABS_Y, UI_SET_ABSBIT, UI_ABS_SETUP = 3, 0, 1, 0x40045567, 0x401C5504
ABS_MAX = 65535         # absolute pointer: 0..ABS_MAX covers the whole screen


CURVES = ("power", "s-curve", "exponential")
BUTTON_CODES = {"left_click": BTN_LEFT, "right_click": BTN_RIGHT, "middle_click": BTN_MIDDLE}
# a "once" click holds the button this long: down + up in the same instant was missed by a game (games look at the
# button state once per frame). Up at the first camera frame after it (~33-66 ms). Also for a controller button
# (games read its state per frame too)
TAP_S = 0.05
TYPE_S = 0.02           # pads: each typed key is down this long, with this gap before the next (keys are events:
                        # programs get every one)
# Mouse buttons, keys and controller buttons work the same three ways (bindings.FAMILIES): held while the trigger is on,
# pressed (down + up, optionally repeated while it is on: binding "repeat" ms), toggled (once = down, again = up)
HOLDS = ("left_click", "right_click", "middle_click", "keys", "gamepad")
PRESS_ACTIONS = ("left_tap", "right_tap", "middle_tap", "press_keys", "gamepad_tap")
TOGGLES = ("left_toggle", "right_toggle", "middle_toggle", "keys_toggle", "gamepad_toggle")
_BUTTON_OF = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}


def codes_of(action, keys=""):
    """The buttons / keys / controller parts an action of the three-way families works on (keys: modifiers first;
    a controller part as ("pad", part)); [] when there is nothing to press (no keys set, an unknown part)."""
    from .bindings import family_of
    fam, _ = family_of(action)
    if fam in _BUTTON_OF:
        return [_BUTTON_OF[fam]]
    if fam == "gamepad":
        from .gamepad import PARTS
        return [("pad", keys)] if keys in PARTS else []
    if fam == "keys":
        try:
            return sorted(parse(keys), key=lambda k: k not in MODIFIERS)
        except ValueError:
            return []
    return []


def toggle_who(action, keys=""):
    """Who holds what a toggle put down (the same toggle from a binding, a pad cell or a macro is one toggle)."""
    return "t:%s:%s" % (action, "" if action in ("left_toggle", "right_toggle", "middle_toggle") else keys)


def curve(t, cfg):
    """0..1 -> 0..1 speed curve (joy_curve, strength joy_expo; 1 = straight line for all):
    power: t^p (gentle start, steepest at the end); s-curve: t^p / (t^p + (1-t)^p) (gentle start AND
    a gentle top: easy to hold full speed); exponential: slow for longer, then fast at the end."""
    t, p = min(max(t, 0.0), 1.0), max(cfg["joy_expo"], 1.0)
    kind = cfg.get("joy_curve", "power")
    if kind == "s-curve":
        return t ** p / (t ** p + (1.0 - t) ** p) if t < 1.0 else 1.0
    if kind == "exponential":
        k = 3.0 * (p - 1.0)
        return t if k < 1e-6 else math.expm1(k * t) / math.expm1(k)
    return t ** p


def full_range(yaw, pitch, cfg, cal):
    """Degrees off centre that give full speed, per side: joy_range, else the far reach measured by
    --calibrate (reach_*), else the screen edges."""
    if cfg["joy_range"] > 0:
        return cfg["joy_range"], cfg["joy_range"]
    side_x, side_y = ("right" if yaw > 0 else "left"), ("up" if pitch > 0 else "down")
    fx = cal.get("reach_" + side_x) or cal[side_x]
    fy = cal.get("reach_" + side_y) or cal[side_y]
    return abs(fx), abs(fy)


def stick(yaw, pitch, cfg, cal):
    """Games mode: head angles (degrees off centre, + = right / up) -> stick deflection -1..1 per
    axis, before smoothing. The dead zone is an ellipse (joy_deadzone_x/_y) and is taken off along
    the direction you look, so a diagonal stays diagonal (the earlier per-axis dead zone held the
    smaller axis at 0 until it left its own band: diagonals snapped to the axes).
    Full deflection at joy_range degrees (0 = the calibrated screen edge on that side), measured
    from the edge of the dead zone; the curve (joy_expo) works on the length, not per axis."""
    dzx, dzy = max(cfg["joy_deadzone_x"], 1e-3), max(cfg["joy_deadzone_y"], 1e-3)
    e = math.hypot(yaw / dzx, pitch / dzy)
    if e <= 1.0:
        return 0.0, 0.0
    fx, fy = full_range(yaw, pitch, cfg, cal)
    k = 1.0 - 1.0 / e                               # share of the angle outside the dead zone
    tx = yaw * k / (max(fx, dzx + 1.0) - dzx)
    ty = pitch * k / (max(fy, dzy + 1.0) - dzy)
    m = math.hypot(tx, ty)
    s = curve(m, cfg) / m
    return tx * s, ty * s


class VirtualMouse:
    def __init__(self, name=b"unhindered"):
        import fcntl                                    # Linux (uinput): imported here so the package loads elsewhere
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_LEFT)   # a mouse needs a button to be seen as one
        fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_RIGHT)
        fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_MIDDLE)
        for code in range(1, 248):                      # any key can be chosen for strafing
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_X)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_Y)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_WHEEL)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_WHEEL_HI_RES)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_HWHEEL)
        fcntl.ioctl(self.fd, UI_SET_RELBIT, REL_HWHEEL_HI_RES)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("<HHHH80sI", 0x06, 0x1209, 0x4243, 1, name, 0))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        threading.Thread(target=self._flat, args=(name.decode(),), daemon=True).start()

    @staticmethod
    def _flat(name):
        """The desktop applies its pointer acceleration to every mouse, this one too; that makes
        head movement uneven. Switch it to flat for this virtual mouse only (your own mouse keeps
        its settings). The device takes a moment to appear in X."""
        import shutil
        if not shutil.which("xinput"):          # (a lean system: say so instead of a traceback; movement may be uneven)
            print("unhindered: xinput is missing, so the desktop's pointer acceleration also applies to the head "
                  "pointer (sudo apt install xinput)", flush=True)
            return
        for _ in range(20):
            time.sleep(0.25)
            r = subprocess.run(["xinput", "set-prop", "pointer:" + name, "libinput Accel Profile Enabled",
                                "0", "1", "0"], capture_output=True)
            if r.returncode == 0:
                subprocess.run(["xinput", "set-prop", "pointer:" + name, "libinput Accel Speed", "0"],
                               capture_output=True)
                return

    def move(self, dx, dy):
        ev = b""
        if dx:
            ev += struct.pack("<qqHHi", 0, 0, EV_REL, REL_X, dx)
        if dy:
            ev += struct.pack("<qqHHi", 0, 0, EV_REL, REL_Y, dy)
        if ev:
            os.write(self.fd, ev + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))

    def wheel(self, hi_res, notches, horizontal=False):
        """Scroll: hi_res units (120 = one notch, + = up / right) and whole notches for programs that only know
        those (as a real mouse with a smooth wheel sends both). horizontal: the sideways wheel."""
        hi_code, code = (REL_HWHEEL_HI_RES, REL_HWHEEL) if horizontal else (REL_WHEEL_HI_RES, REL_WHEEL)
        ev = struct.pack("<qqHHi", 0, 0, EV_REL, hi_code, hi_res) if hi_res else b""
        if notches:
            ev += struct.pack("<qqHHi", 0, 0, EV_REL, code, notches)
        if ev:
            os.write(self.fd, ev + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))

    def close(self):
        """Remove the virtual device (a new one is made when tracking starts again)."""
        try:
            import fcntl
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            os.close(self.fd)
        except OSError:
            pass

    def button(self, down, code=BTN_LEFT):
        os.write(self.fd, struct.pack("<qqHHi", 0, 0, EV_KEY, code, int(down))
                 + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))


OWN_KEYS_S = 0.5       # a key we sent ourselves this recently is not a person pressing it (key triggers)


class AbsPointer:
    """A virtual absolute pointer (uinput, like a drawing tablet): puts the pointer at a place on the screen. Wayland
    desktops do not let programs warp the pointer, but take this device like any other (checked on Ubuntu 24.04's
    GNOME on Wayland: placed exactly, no permission asked beyond /dev/uinput)."""

    def __init__(self, width, height, name=b"unhindered-pointer", open_=os.open):
        import fcntl
        self.w, self.h = max(1, width), max(1, height)
        self.fd = open_("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_LEFT)   # (seen as a pointer only with a button)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
        for code in (ABS_X, ABS_Y):
            fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
            fcntl.ioctl(self.fd, UI_ABS_SETUP, struct.pack("<HxxIiiiii", code, 0, 0, ABS_MAX, 0, 0, 0))
        fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("<HHHH80sI", 0x06, 0x1209, 0x4244, 1, name, 0))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)

    def put(self, px, py):
        x = round(min(max(px, 0), self.w - 1) / max(self.w - 1, 1) * ABS_MAX)
        y = round(min(max(py, 0), self.h - 1) / max(self.h - 1, 1) * ABS_MAX)
        os.write(self.fd, struct.pack("<qqHHi", 0, 0, EV_ABS, ABS_X, x) + struct.pack("<qqHHi", 0, 0, EV_ABS, ABS_Y, y)
                 + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))

    def close(self):
        import fcntl
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            os.close(self.fd)
        except OSError:
            pass


class Screen:
    """Pointer position and screen size through X; warping the pointer is exact, whereas relative
    uinput moves on the desktop go through pointer acceleration. On Wayland the pointer is placed by a virtual
    absolute pointer (AbsPointer), and where it is cannot be read: the last place it was put stands in."""

    def __init__(self, wayland=None):
        from .system import wayland as is_wayland
        self.abs = None
        self.at = None                          # Wayland: where the pointer was put last
        if wayland if wayland is not None else is_wayland():
            self.w, self.h = _screen_size()
            self.abs = AbsPointer(self.w, self.h)
            self.at = (self.w // 2, self.h // 2)
            return
        x = self.x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x.XDisplayWidth.argtypes = x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong] + [ctypes.c_int] * 2 \
            + [ctypes.c_uint] * 2 + [ctypes.c_int] * 2
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise RuntimeError("no X display")
        s = x.XDefaultScreen(self.d)
        self.w, self.h = x.XDisplayWidth(self.d, s), x.XDisplayHeight(self.d, s)
        self.root = x.XDefaultRootWindow(self.d)

    def pointer(self):
        """Where the pointer is now."""
        if self.abs is not None:
            return self.at
        win, i, m = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_uint()
        rx, ry = ctypes.c_int(), ctypes.c_int()
        self.x.XQueryPointer(self.d, self.root, ctypes.byref(win), ctypes.byref(win), ctypes.byref(rx),
                             ctypes.byref(ry), ctypes.byref(i), ctypes.byref(i), ctypes.byref(m))
        return rx.value, ry.value

    def warp(self, px, py):
        if self.abs is not None:
            self.at = (int(px), int(py))
            self.abs.put(px, py)
            return
        self.x.XWarpPointer(self.d, 0, self.root, 0, 0, 0, 0, int(px), int(py))
        self.x.XFlush(self.d)


def _screen_size():
    """The desktop's size: from Xwayland when there is one (the whole layout), else from Qt, else a guess."""
    try:
        x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x.XDisplayWidth.argtypes = x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        d = x.XOpenDisplay(None)
        if d:
            s = x.XDefaultScreen(d)
            size = x.XDisplayWidth(d, s), x.XDisplayHeight(d, s)
            x.XCloseDisplay(d)
            return size
    except OSError:
        pass
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.instance() is not None:
            g = QGuiApplication.primaryScreen().virtualGeometry()
            return g.width(), g.height()
    except ImportError:
        pass
    print("unhindered: the screen size is unknown; 1920 x 1080 assumed", flush=True)
    return 1920, 1080


class MouseOutput:
    """screen:   head direction = pointer position; the calibrated range covers the whole screen.
    joystick: head away from the centre = keep moving, faster the further (games).
    direct:   head turn = mouse movement, like moving a mouse."""

    RATE = 250          # mouse updates per second; the camera only gives ~30 frames per second

    def __init__(self, cfg, cal):
        self.mouse = VirtualMouse()
        self.cfg, self.cal = cfg, cal
        self.mode = cfg["mode"]
        from .abilities import enabled
        self.head_off = not enabled(cfg, "head_pointer")       # (Features page: the head does not move the pointer)
        self.sx, self.sy = (-1 if cfg["invert_x"] else 1), (-1 if cfg["invert_y"] else 1)
        self.screen = Screen()                  # screen mode warps; direct mode needs the size
        self.last = None
        self.acc_x = self.acc_y = 0.0
        self.button = False                     # left button held
        self.rbutton = False                    # right button held
        self.bstate = {}                        # binding (trigger, action, keys) -> was on last frame
        self.holders = {}                       # button/key code -> who holds it (bindings, hand touchpad)
        self.sent_at = {}                       # key code -> when we last pressed or let go of it ourselves
        self.magnifier = None                   # magnifier.Magnifier, made when first used
        self.zoom = cfg["magnifier_zoom"]
        self.hand_ptr = None                    # hand touchpad (handpad.py): pointer goal while pinching
        self.frozen_until = 0.0
        # scroll per wheel (False = up/down, True = sideways): hi-res units not sent yet / sent so far / asked for but
        # not paid out yet
        self.scroll_acc, self.scroll_hi, self.scroll_pending = {False: 0.0, True: 0.0}, {False: 0, True: 0}, \
            {False: 0.0, True: 0.0}
        # presses (left/right click (press), "Press keys"): down now, up after a short time; with a repeat interval
        # again and again while the trigger is held. Run by the output thread (ms timing, not per camera frame)
        self.hold_lock = threading.RLock()      # holders: the camera thread (apply) and the output thread (presses)
        self.taps = []                          # [up time, codes, who] of presses that are down now
        self.repeats = {}                       # who -> [codes, interval s, next press time] while the trigger is on
        self.typeq = []                         # key presses still to type (pads): [codes], one after another (or
                                                # (codes, seconds down) for a mouse / controller button)
        self.loose_toggles = set()              # toggles put down by a pad cell or a macro (no binding keeps them)
        self.typing_at = None                   # (codes down now, up time) of the press being typed
        self.pointer = None                     # screen mode: target pointer position
        self.vx = self.vy = 0.0                 # joystick mode: smoothed speed (px/s)
        self.prev = None                        # joystick mode: previous yaw/pitch
        self.returning = [False, False]         # joystick mode: head on its way back, per axis
        # the output thread sends small steps at RATE per second between camera frames
        self.lock = threading.Lock()
        self.pad_dev, self.pad_error = None, None   # the virtual game controller (gamepad.py), made when first used
        self.pad_making = False                     # (being made in a thread)
        self.pad_sent = None                    # joystick mode with a stick: the deflection sent last
        self.out_v = (0.0, 0.0)                 # joystick: speed to send
        self.pending = [0.0, 0.0]               # direct: movement still to send
        self.spread = 1 / 30                    # direct: spread it over about one camera frame
        self.rate = (0.0, 0.0)                  # direct: pixels per second to send it at
        self.at = None                          # screen: where the pointer is now
        self.warped = None                      # screen: last pixel warped to
        self.t_frame = time.monotonic()
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    SCROLL_GLIDE_S = 0.1        # pending scroll is paid out over about this long

    def _run(self):
        """Send the movement in small, even steps: what makes a real mouse feel smooth."""
        t_prev = time.monotonic()
        while self.running:
            time.sleep(1 / self.RATE)
            now = time.monotonic()
            dt, t_prev = now - t_prev, now
            if self.taps or self.repeats:
                self._presses(now)
            if self.typeq or self.typing_at:
                self._typing(now)
            for horizontal in (False, True):
                if self.scroll_pending[horizontal]:
                    self._scroll_step(dt, horizontal)
            with self.lock:
                if self.mode == "screen" or self.hand_ptr is not None:
                    goal = self.hand_ptr if self.hand_ptr is not None else self.pointer
                    if goal is None or self.screen is None:
                        self.at = None
                        continue
                    if self.at is None:
                        self.at = goal
                    k = 1.0 if self.cfg["smoothing_off"] else min(1.0, dt / 0.04)   # glide in ~40 ms
                    nx = self.at[0] + (goal[0] - self.at[0]) * k
                    ny = self.at[1] + (goal[1] - self.at[1]) * k
                    self.at = (nx, ny)
                    # warp whenever the whole pixel changes; skipping sub-pixel steps instead
                    # made slow movements stall and fall behind
                    px = (int(round(nx)), int(round(ny)))
                    if px != self.warped:
                        self.warped = px
                        self.screen.warp(*px)
                    continue
                if self.mode == "joystick" and self.cfg.get("joy_output", "mouse") != "mouse":
                    self._head_stick()          # (the head drives a stick of the virtual controller, not the mouse)
                    continue
                if self.mode == "joystick":
                    self.acc_x += self.out_v[0] * dt
                    self.acc_y += self.out_v[1] * dt
                else:
                    # an even speed until the next frame (not fast-then-slow, which lags)
                    sx, sy = (r * dt if abs(r * dt) < abs(p) else p for r, p in zip(self.rate, self.pending))
                    self.pending[0] -= sx
                    self.pending[1] -= sy
                    self.acc_x += sx
                    self.acc_y += sy
                ix, iy = int(self.acc_x), int(self.acc_y)
                self.acc_x -= ix
                self.acc_y -= iy
            if ix or iy:
                # (mouse-like: without the system's pointer acceleration where the device cannot switch it off itself)
                move = getattr(self.mouse, "move_plain", None) if self.mode == "direct" else None
                (move or self.mouse.move)(ix, iy)

    def configure(self, cfg, cal):
        """New settings while running (settings window)."""
        with self.lock:
            self.cfg, self.cal, self.mode = cfg, cal, cfg["mode"]
            from .abilities import enabled
            self.head_off = not enabled(cfg, "head_pointer")    # (Features page: the head does not move the pointer)
            self.out_v, self.pending, self.pointer, self.at = (0.0, 0.0), [0.0, 0.0], None, None
        self.sx, self.sy = (-1 if cfg["invert_x"] else 1), (-1 if cfg["invert_y"] else 1)
        # bindings that changed or left this mode are let go by the next apply()
        if self.magnifier is not None and self.magnifier.on and cfg["magnifier_zoom"] != self.zoom:
            self.magnifier.set_zoom(cfg["magnifier_zoom"])
        self.zoom = cfg["magnifier_zoom"]

    def reset(self):
        with self.lock:
            self.last = None
            self.pointer = None
            self.vx = self.vy = 0.0
            self.prev = None
            self.returning = [False, False]
            self.out_v = (0.0, 0.0)
            self.pending = [0.0, 0.0]
            self.rate = (0.0, 0.0)

    def unfreeze(self):
        """Dragging with the mouth open: end the pause that started with the click."""
        self.frozen_until = 0.0

    def preview(self, yaw, pitch):
        """Games mode: the stick deflection these head angles would give (also while paused)."""
        c = self.cfg
        return stick(self.sx * yaw if c["use_yaw"] else 0.0, self.sy * pitch if c["use_pitch"] else 0.0, c, self.cal)

    def _target(self, yaw, pitch):
        """Screen position the calibrated head range maps (yaw, pitch) to."""
        cal = self.cal
        fx = yaw / (cal["right"] if yaw > 0 else -cal["left"])
        fy = pitch / (cal["up"] if pitch > 0 else -cal["down"])
        fx, fy = min(max(fx, -1.0), 1.0), min(max(fy, -1.0), 1.0)
        return (fx + 1) / 2 * (self.screen.w - 1), (1 - fy) / 2 * (self.screen.h - 1)

    def __call__(self, yaw, pitch, dt, now, frozen=False, aim=None):
        """New head angles from a camera frame: yaw/pitch in degrees relative to the centre
        (+ = right / up). frozen: mouth open with 'hold still' on - no movement; in mouse-like
        mode this works like lifting the mouse. The output thread does the actual moving."""
        self.spread = min(max(now - self.t_frame, 1 / 60), 0.1)   # time until the next frame, roughly
        self.t_frame = now
        with self.lock:
            if frozen or now < self.frozen_until or self.hand_ptr is not None or self.mode == "gestures" \
                    or self.head_off:
                self.last = None
                self.vx = self.vy = 0.0
                self.out_v = (0.0, 0.0)
                self.pending = [0.0, 0.0]
                self.rate = (0.0, 0.0)
                return
            cal, c = self.cal, self.cfg
            yaw = self.sx * yaw if c["use_yaw"] else 0.0
            pitch = self.sy * pitch if c["use_pitch"] else 0.0
            if self.mode == "screen":
                px, py = self._target(yaw, pitch)
                if self.pointer is not None and not c["use_yaw"]:
                    px = self.pointer[0]
                if self.pointer is not None and not c["use_pitch"]:
                    py = self.pointer[1]
                # hold still until the head moved more than jitter_px; then follow, staying that
                # far behind, so small tremor does not shake the pointer
                if self.pointer is not None:
                    ox, oy = self.pointer
                    # head at or past a screen edge: go all the way to it (close buttons sit in
                    # the corners), staying behind would stop jitter_px short of the edge
                    edge_x = px in (0, self.screen.w - 1) and ox != px
                    edge_y = py in (0, self.screen.h - 1) and oy != py
                    dist = math.hypot(px - ox, py - oy)
                    if dist > c["jitter_px"]:
                        k = (dist - c["jitter_px"]) / dist
                        tx, ty = ox + (px - ox) * k, oy + (py - oy) * k
                    elif edge_x or edge_y:
                        tx, ty = ox, oy
                    else:
                        return
                    px, py = (px if edge_x else tx), (py if edge_y else ty)
                self.pointer = (px, py)
                return
            if self.mode == "joystick":
                # speed from the angle, then smoothed over joy_speed_smooth seconds against jitter
                a = dt / (c["joy_speed_smooth"] + dt) if c["joy_speed_smooth"] > 0 else 1.0
                tx, ty = (v * c["joy_max_speed"] for v in stick(yaw, pitch, c, cal))
                if c["joy_return_stop"] and self.prev is not None:
                    # head moving back towards the centre: stop turning on that axis until it is
                    # back in the dead zone or moves outwards again (a head does not snap back)
                    for i, (ang, old) in enumerate(((yaw, self.prev[0]), (pitch, self.prev[1]))):
                        outward = (ang - old) / dt * (1 if ang >= 0 else -1)      # degrees/s away from centre
                        if outward < -c["joy_return_speed"]:
                            self.returning[i] = True
                        elif outward > c["joy_return_speed"] or abs(ang) <= c["joy_deadzone_" + "xy"[i]]:
                            self.returning[i] = False
                    if self.returning[0]:
                        tx, self.vx = 0.0, 0.0
                    if self.returning[1]:
                        ty, self.vy = 0.0, 0.0
                self.prev = (yaw, pitch)
                self.vx += a * (tx - self.vx)
                self.vy += a * (ty - self.vy)
                self.out_v = (self.vx, -self.vy)
                return
            if self.last is None:
                self.last = (yaw, pitch)
                return
            dyaw, dpitch = yaw - self.last[0], pitch - self.last[1]
            dist = math.hypot(dyaw, dpitch)
            if dist <= c["deadband"]:
                return
            # follow, staying deadband behind: tremor is ignored, real movement has no jump
            k = (dist - c["deadband"]) / dist
            dyaw, dpitch = dyaw * k, dpitch * k
            self.last = (self.last[0] + dyaw, self.last[1] + dpitch)
            # gain 1: your calibrated head range crosses the whole screen at a normal head speed
            # (15 deg/s); acceleration: slower = finer, faster = further, like a mouse
            f = c["direct_gain"]
            if c["direct_accel"] > 0:
                f *= min(max((dist / dt / 15.0) ** c["direct_accel"], 0.25), 4.0)
            step = [dyaw * f * self.screen.w / (cal["right"] - cal["left"]),
                    -dpitch * f * self.screen.h / (cal["up"] - cal["down"])]
            a = c["direct_anchor"]
            if aim is not None and a > 0:
                # keep the pointer near where your head points: movement towards that spot is
                # faster (up to 1 + 2a times, not past it), movement away from it slower. Nothing
                # moves while the head is still, so precise work is not disturbed.
                ax = self.sx * aim[0] if c["use_yaw"] else 0.0
                ay = self.sy * aim[1] if c["use_pitch"] else 0.0
                target = self._target(ax, ay)
                at = self.screen.pointer()
                for i in (0, 1):
                    gap = target[i] - (at[i] + self.pending[i])
                    if step[i] * gap > 0:
                        step[i] = math.copysign(min(abs(step[i]) * (1 + 2 * a), max(abs(step[i]), abs(gap))), step[i])
                    elif step[i] * gap < 0:
                        step[i] /= 1 + a
            self.pending[0] += step[0]
            self.pending[1] += step[1]
            self.rate = (self.pending[0] / self.spread, self.pending[1] / self.spread)

    # --- bindings (bindings.py): trigger -> action, per mode ---------------------------------------
    def apply(self, on, events, now, only=None, extra=None):
        """This frame's triggers (on: names that are on, e.g. "Mouth_Open", "Kiss", "Tilt_Left";
        events: one-shot doubles like "Brows_Up_x2") -> the actions of the bindings for this mode.
        Hold actions (clicks, keys) are held while the trigger is on; once actions (double click,
        magnifier) happen when it comes on. Whatever a binding held that is not on any more (trigger
        gone, face lost, binding removed, other mode, tracking off) is let go at the end. extra: one more binding for
        this frame (an open pad's held option)."""
        with self.hold_lock:
            self._apply(on, events, now, only, extra)

    def _apply(self, on, events, now, only=None, extra=None):
        """only: these actions only (an open macro pad overrules the other bindings; what they held is let go)."""
        c, state, keep = self.cfg, {}, set()
        for b in ([b for b in binding_active(c["bindings"], self.mode) if b["trigger"] != extra["trigger"]] + [extra]
                  if extra is not None else binding_active(c["bindings"], self.mode)):
            if only is not None and b["action"] not in only:
                continue
            key = (b["trigger"], b["action"], b["keys"])
            who = "b:%s:%s:%s" % key
            active = b["trigger"] in on or b["trigger"] in events or state.get(key, False)
            was, state[key] = self.bstate.get(key, False), active
            action = b["action"]
            if active and BINDING_ACTIONS[action][1] == "hold":
                keep.add(who)
            if active == was:
                continue
            if action in PRESS_ACTIONS:
                if active:
                    self._press(codes_of(action, b["keys"]), who, now, b.get("repeat", 0) / 1000.0)
                else:
                    self.repeats.pop(who, None)         # the press that is down still lets go on time
            elif action in HOLDS:
                codes = codes_of(action, b["keys"])     # (modifiers first down, last up)
                for code in (codes if active else reversed(codes)):
                    self._hold(code, who, active)
            elif action in TOGGLES and active:
                self._toggle(action, b["keys"])
            elif action in ("double_click", "magnifier") and active:
                self._once_other(action)
            if active and action in CLICK_ACTIONS:
                self.frozen_until = now + c["click_freeze"]   # the click lands where you pointed
        self.bstate = state
        # a toggled button stays down until toggled again, unless no binding of this mode can toggle it any more
        # (mode / profile switched, binding removed or switched off): then it lets go, never stuck
        toggles = {toggle_who(b["action"], b["keys"]) for b in binding_active(c["bindings"], self.mode)
                   if b["action"] in TOGGLES} | self.loose_toggles
        for code, held in list(self.holders.items()):
            for who in list(held):
                if (who.startswith("b:") and who not in keep) or (who.startswith("t:") and who not in toggles):
                    self._hold(code, who, False)

    def _toggle(self, action, keys, loose=False):
        """A toggle: down when it was up, up when it was down. loose: from a pad cell or a macro step, so no binding
        keeps it: it stays down until toggled again, tracking goes off or the tracker stops."""
        codes, who = codes_of(action, keys), toggle_who(action, keys)
        if not codes:
            return
        down = who not in self.holders.get(codes[0], set())
        for code in (codes if down else reversed(codes)):
            self._hold(code, who, down)
        if loose and down:
            self.loose_toggles.add(who)
        elif not down:
            self.loose_toggles.discard(who)

    def _once_other(self, action):
        if action == "double_click" and not self.button:
            # two presses through the press queue (each TAP_S down, TYPE_S apart: well within a double-click time);
            # down-up-down-up in one instant can be missed by programs that read the button's state per frame
            with self.hold_lock:
                self.typeq += [([BTN_LEFT], TAP_S), ([BTN_LEFT], TAP_S)]
        elif action == "magnifier":
            if self.magnifier is None:
                from .magnifier import Magnifier
                self.magnifier = Magnifier()
                self.magnifier.device = self.mouse          # (Xfce's zoom is steered with the virtual mouse)
            self.magnifier.toggle(self.cfg["magnifier_zoom"])

    def do(self, action, keys, now):
        """A pad cell's or a macro step's mouse / key / controller action, done once: a press goes through the same
        queue as a pad's typed keys (in order, one after another; a mouse or controller button TAP_S down, a key
        TYPE_S), a toggle toggles, a double click / the magnifier as from a binding. Held actions come here as their
        press (actions.AS_PRESS). -> True when it was one of these."""
        with self.hold_lock:
            if action in PRESS_ACTIONS:
                codes = codes_of(action, keys)
                if codes:
                    self.typeq.append((codes, TYPE_S if action == "press_keys" else TAP_S))
            elif action in TOGGLES:
                self._toggle(action, keys, loose=True)
            elif action in ("double_click", "magnifier"):
                self._once_other(action)
            else:
                return False
            if action in CLICK_ACTIONS:
                self.frozen_until = now + self.cfg["click_freeze"]
            return True

    def scroll(self, notches, horizontal=False):
        """Scroll this many notches (+ = up / right; fractions add up). Not sent at once: the output thread pays it
        out over about SCROLL_GLIDE_S in hi-res steps (scrolling with a hand gesture was not smooth: the
        hand results come in bursts of 10-15 per second and each went out as one jump)."""
        with self.lock:
            self.scroll_pending[horizontal] += notches * 120

    def _scroll_step(self, dt, horizontal=False):
        """Output thread: a part of the pending scroll of one wheel, in whole hi-res units (1/120 of a notch)."""
        with self.lock:
            p = self.scroll_pending[horizontal]
            if abs(p) < 0.5:
                return
            step = p * min(1.0, dt / self.SCROLL_GLIDE_S)
            if abs(step) < 1.0:
                step = math.copysign(min(1.0, abs(p)), p)
            self.scroll_pending[horizontal] -= step
        self.scroll_acc[horizontal] += step
        hi = int(self.scroll_acc[horizontal])
        self.scroll_acc[horizontal] -= hi
        before = self.scroll_hi[horizontal]
        self.scroll_hi[horizontal] += hi
        whole = self.scroll_hi[horizontal] // 120 - before // 120         # whole notches crossed
        if hi or whole:
            if horizontal:
                self.mouse.wheel(hi, whole, True)
            else:
                self.mouse.wheel(hi, whole)

    def holds_still(self, on, forming):
        """Should the pointer hold still? A binding with hold_still whose trigger is forming or on,
        or a "pause_pointer" or "scroll" binding whose trigger is on (you scroll where the pointer is)."""
        for b in binding_active(self.cfg["bindings"], self.mode):
            if (
                    (b["hold_still"] and (b["trigger"] in on or b["trigger"] in forming))
                    or (b["action"] in ("pause_pointer", "scroll") and b["trigger"] in on)):
                return True
        return False

    def held_keys(self):
        """Keyboard key codes our bindings hold now (typing detection must not count them)."""
        with self.hold_lock:                    # the output thread adds holders meanwhile (unlocked, a stress test
            return {code for code, held in self.holders.items()            # raised "changed size during iteration")
                    if held and isinstance(code, int) and code not in BUTTON_CODES.values()}

    def _press(self, codes, who, now, every=0.0, start=True):
        """Down now, up after TAP_S (half the interval when repeating faster); every > 0: again every that many
        seconds while the trigger stays on (start: register that). Not while something else holds the button/key
        (e.g. a drag)."""
        if every > 0 and start:
            self.repeats[who] = [codes, every, now + every]
        if not codes or any(self.holders.get(k) for k in codes):
            return
        for k in codes:
            self._hold(k, "press:" + who, True)
        self.taps.append([now + (min(TAP_S, every / 2) if every > 0 else TAP_S), codes, who])

    def _presses(self, now):
        """Output thread: let presses go up on time, start the next repeats."""
        with self.hold_lock:
            for t in [t for t in self.taps if now >= t[0]]:
                self.taps.remove(t)
                for k in reversed(t[1]):
                    self._hold(k, "press:" + t[2], False)
            for who, r in list(self.repeats.items()):
                if now >= r[2]:
                    r[2] = max(r[2] + r[1], now + r[1] / 2)    # no burst to catch up after a stall
                    if not any(t[2] == who for t in self.taps):
                        self._press(r[0], who, now, r[1], start=False)

    def type_keys(self, presses):
        """Pads: press these one after another ([codes] each: down together, up together), TYPE_S each."""
        with self.hold_lock:
            self.typeq.extend(presses)

    def _typing(self, now):
        """Output thread: the next queued press down, or the current one up (TYPE_S down, TYPE_S gap)."""
        with self.hold_lock:
            if self.typing_at is not None:
                codes, until = self.typing_at
                if now < until:
                    return
                for k in reversed(codes):
                    self._hold(k, "type", False)
                self.typing_at = None
                self.type_gap = now + TYPE_S
                return
            if self.typeq and now >= getattr(self, "type_gap", 0.0):
                codes = self.typeq.pop(0)
                down_s = TYPE_S
                if isinstance(codes, tuple):    # (codes, how long down): a mouse or controller button
                    codes, down_s = codes
                for k in codes:
                    self._hold(k, "type", True)
                self.typing_at = (codes, now + down_s)

    def _hold(self, code, who, on):
        """Button/key `code` is down while anyone holds it (a binding, the hand touchpad): one source
        letting go does not drop another's drag."""
        with self.hold_lock:
            self._hold_locked(code, who, on)

    def _hold_locked(self, code, who, on):
        held = self.holders.setdefault(code, set())
        before = bool(held)
        (held.add if on else held.discard)(who)
        if bool(held) != before:
            if isinstance(code, tuple):         # ("pad", part): a part of the virtual game controller
                pad = self.gamepad()
                if pad is not None:
                    pad.set(code[1], bool(held))
            else:
                self.mouse.button(bool(held), code)
                self.sent_at[code] = time.monotonic()   # (our own key presses never count as key triggers)
        self.button = bool(self.holders.get(BTN_LEFT))
        self.rbutton = bool(self.holders.get(BTN_RIGHT))

    def sent_recently(self, codes, within=OWN_KEYS_S):
        """Did we press or let go of one of these keys ourselves just now (a macro, a pad, a binding's keys)?"""
        now = time.monotonic()
        return any(now - self.sent_at.get(c, -1e9) <= within for c in codes)

    def hand(self, pos):
        """Hand touchpad: pos = screen position the pinch points at (None: the head has the pointer
        again; in desktop mode it goes back to where the head points)."""
        with self.lock:
            if pos is not None and self.hand_ptr is None and self.mode != "screen":
                self.at = None                  # glide from where the pointer is, not an old spot
            self.hand_ptr = pos

    def gamepad(self):
        """The virtual game controller, made at first use (None when this system has none: pad_error says why, or
        while it is being made). On Windows making it takes seconds (VIIPER starts, the device is attached): that
        happens in a thread, and the parts held meanwhile are pressed once it is there."""
        if self.pad_dev is None and self.pad_error is None and not self.pad_making:
            from .system import PLATFORM
            if PLATFORM == "windows":
                self.pad_making = True
                threading.Thread(target=self._make_gamepad, args=(True,), name="gamepad", daemon=True).start()
            else:
                self._make_gamepad()
        return self.pad_dev

    def _make_gamepad(self, later=False):
        """later: made in a thread, so the parts held meanwhile are pressed now."""
        from . import gamepad
        try:
            dev = gamepad.VirtualGamepad()
        except gamepad.Unavailable as e:
            self.pad_error = str(e)
            print("unhindered: game controller: %s" % e, flush=True)
            dev = None
        with self.hold_lock:
            self.pad_making = False
            if dev is not None and not self.running:        # (stopped meanwhile)
                dev.close()
                return
            self.pad_dev = dev
            if dev is not None and later:
                for code, held in list(self.holders.items()):
                    if isinstance(code, tuple) and held:
                        dev.set(code[1], True)

    def _head_stick(self):
        """Output thread, under the lock: the games-mode deflection to the chosen stick (only when it changed)."""
        from .gamepad import HEAD_STICK
        side = HEAD_STICK.get(self.cfg.get("joy_output"))
        top = max(self.cfg["joy_max_speed"], 1e-6)
        got = (side, round(self.out_v[0] / top, 3), round(self.out_v[1] / top, 3))
        if side is None or got == self.pad_sent:
            return
        if self.pad_sent is not None and self.pad_sent[0] != side and self.pad_dev is not None:
            self.pad_dev.stick(self.pad_sent[0], 0.0, 0.0)     # (the other stick now: this one goes back)
        pad = self.gamepad()
        if pad is not None:
            self.pad_sent = got
            pad.stick(side, got[1], got[2])

    def pointer_now(self):
        """Where the pointer is (X), under the lock: the output thread uses the same X connection."""
        with self.lock:
            return self.screen.pointer()

    def stop(self):
        """End the output thread and remove the virtual device (tracker stopped). Without this the
        thread went on sending the last games-mode stick speed after Stop (found in a review)."""
        self.release_all()
        with self.lock:
            self.out_v, self.pending, self.rate = (0.0, 0.0), [0.0, 0.0], (0.0, 0.0)
            self.pointer = self.hand_ptr = None
            self.running = False
        self.thread.join(1.0)
        close = getattr(self.mouse, "close", None)
        if close:
            close()
        if self.pad_dev is not None:
            self.pad_dev.close()
            self.pad_dev = None
        if getattr(self.screen, "abs", None) is not None:
            self.screen.abs.close()             # (Wayland: the virtual absolute pointer)

    def release_all(self):
        """Let go of everything (tracking off, exit)."""
        self.hand(None)
        with self.hold_lock:
            for code, held in list(self.holders.items()):
                for who in list(held):
                    self._hold(code, who, False)
            self.bstate, self.taps, self.repeats, self.typeq, self.typing_at = {}, [], {}, [], None
            self.loose_toggles = set()


class UdpOutput:
    """OpenTrack UDP format (6 little-endian doubles: x, y, z cm, yaw, pitch, roll degrees), sent
    to this machine only - for the Fallout: New Vegas mod and other OpenTrack games."""

    def __init__(self, port=4242):
        from . import netguard
        self.addr = ("127.0.0.1", port)
        self.sock = netguard.udp_socket     # made before the network lock; new ones are refused

    def __call__(self, pose):
        self.sock.sendto(struct.pack("<6d", pose.x, pose.y, pose.z, pose.yaw, pose.pitch, pose.roll),
                         self.addr)


# other operating systems: their own parts (unhindered/platforms/; Linux keeps the code above)
from .system import backend as _backend  # noqa: E402
if _backend() is not None:
    VirtualMouse = _backend().VirtualMouse
    Screen = _backend().Screen
