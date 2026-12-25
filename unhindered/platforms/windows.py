"""Windows 10/11 parts, same interfaces as the Linux code, through the Windows API (user32, ctypes; no extra package).

- VirtualMouse (outputs.py): SendInput. Relative moves (games), buttons, the wheel (120 = one notch; smaller amounts
  scroll smoothly where programs allow), keys as scan codes (what games read; Linux key codes 1-88 are the same
  numbers, the rest are in EXTENDED / VIRTUAL).
- Screen (outputs.py): the whole desktop over all monitors (GetSystemMetrics virtual screen), GetCursorPos /
  SetCursorPos; DPI aware so the numbers are real pixels.
- Hotkey (hotkey.py): RegisterHotKey on its own message thread for the on/off key; GetAsyncKeyState for "a key is
  down" (pause while typing; nothing is recorded, only whether some key is down now).
- Magnifier (magnifier.py): the whole screen enlarged around the pointer (Magnification API).
- lock_screen (ui/app.py): LockWorkStation.
The network lock is in netguard.py (a Windows Firewall rule, checked at start).
"""
import ctypes
import sys
import threading

from . import NotSupported

BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112        # the Linux codes outputs.py uses for buttons
# Linux key code -> (scan code, extended); codes 1-88 are the same scan code and not extended
EXTENDED = {96: 0x1C, 97: 0x1D, 98: 0x35, 99: 0x37, 100: 0x38, 102: 0x47, 103: 0x48, 104: 0x49, 105: 0x4B,
            106: 0x4D, 107: 0x4F, 108: 0x50, 109: 0x51, 110: 0x52, 111: 0x53, 113: 0x20, 114: 0x2E, 115: 0x30,
            125: 0x5B, 126: 0x5C, 127: 0x5D, 163: 0x19, 164: 0x22, 165: 0x10, 166: 0x24}
VIRTUAL = {119: 0x13}                   # keys without a plain scan code: Pause (VK_PAUSE), F13-F24
VIRTUAL.update({183 + i: 0x7C + i for i in range(12)})
MODIFIER_VKS = {0x10, 0x11, 0x12, 0x14, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}   # shift, ctrl, alt, caps, win

WM_SET_TRIGGERS = 0x8001                # (WM_APP + 1) to the hotkey thread: register the key triggers again
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOVE, LEFTDOWN, LEFTUP, RIGHTDOWN, RIGHTUP, MIDDLEDOWN, MIDDLEUP = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40
WHEEL, HWHEEL = 0x800, 0x1000
KEYUP, SCANCODE, EXTENDEDKEY = 0x2, 0x8, 0x1
BUTTONS = {BTN_LEFT: (LEFTDOWN, LEFTUP), BTN_RIGHT: (RIGHTDOWN, RIGHTUP), BTN_MIDDLE: (MIDDLEDOWN, MIDDLEUP)}


def _user32():
    if not sys.platform.startswith("win"):
        raise NotSupported("the Windows parts need Windows")
    return ctypes.WinDLL("user32", use_last_error=True)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort), ("wParamH", ctypes.c_ushort)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNION)]


def key_input(code, down):
    """A Linux key code as a Windows keyboard INPUT (scan code, or virtual key for the few without one)."""
    flags = 0 if down else KEYUP
    if code in VIRTUAL:
        return _INPUT(INPUT_KEYBOARD, _UNION(ki=_KEYBDINPUT(VIRTUAL[code], 0, flags, 0, 0)))
    if code in EXTENDED:
        return _INPUT(INPUT_KEYBOARD, _UNION(ki=_KEYBDINPUT(0, EXTENDED[code], flags | SCANCODE | EXTENDEDKEY, 0, 0)))
    if 1 <= code <= 88:
        return _INPUT(INPUT_KEYBOARD, _UNION(ki=_KEYBDINPUT(0, code, flags | SCANCODE, 0, 0)))
    return None


def virtual_key(user32, code):
    """A Linux key code -> the Windows virtual key (for RegisterHotKey / GetAsyncKeyState); 0 if unknown."""
    if code in VIRTUAL:
        return VIRTUAL[code]
    if code in EXTENDED:
        return user32.MapVirtualKeyW(0xE000 | EXTENDED[code], 3)     # MAPVK_VSC_TO_VK_EX
    if 1 <= code <= 88:
        return user32.MapVirtualKeyW(code, 3)
    return 0


class _CURSORINFO(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("flags", ctypes.c_ulong), ("cursor", ctypes.c_void_p),
                ("x", ctypes.c_long), ("y", ctypes.c_long)]


class VirtualMouse:
    def __init__(self, name=b"unhindered"):
        self.user32 = _user32()
        self.user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int]

    def _send(self, *inputs):
        inputs = [i for i in inputs if i is not None]
        if inputs:
            arr = (_INPUT * len(inputs))(*inputs)
            self.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))

    @staticmethod
    def _mouse(flags, dx=0, dy=0, data=0):
        return _INPUT(INPUT_MOUSE, _UNION(mi=_MOUSEINPUT(dx, dy, ctypes.c_ulong(data & 0xFFFFFFFF).value, flags, 0, 0)))

    def move(self, dx, dy):
        if dx or dy:
            self._send(self._mouse(MOVE, int(dx), int(dy)))

    def move_plain(self, dx, dy):
        """The pointer moved by exactly this many pixels: Windows' own pointer acceleration, which applies to every
        mouse movement, is left out. A game that hides the pointer reads mouse movement instead: that is sent then."""
        info = _CURSORINFO(size=ctypes.sizeof(_CURSORINFO))
        if self.user32.GetCursorInfo(ctypes.byref(info)) and info.flags & 1:
            self.user32.SetCursorPos(info.x + int(dx), info.y + int(dy))
        else:
            self.move(dx, dy)

    def wheel(self, hi_res, notches, horizontal=False):
        """hi_res units (120 = one notch, + = up / right): Windows takes them as they are (smooth where programs
        allow), so the whole notches the Linux device also sends are not needed here."""
        amount = int(hi_res) if hi_res else 120 * int(notches)
        if amount:
            self._send(self._mouse(HWHEEL if horizontal else WHEEL, data=amount))

    def button(self, down, code=BTN_LEFT):
        if code in BUTTONS:
            self._send(self._mouse(BUTTONS[code][0 if down else 1]))
        else:
            self._send(key_input(code, down))

    def close(self):
        pass


class Screen:
    """The whole desktop (all monitors); positions are counted from its top left corner, as on Linux."""

    def __init__(self):
        u = self.user32 = _user32()
        try:                                    # real pixels, also with display scaling (Qt may have set it already)
            u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))            # PER_MONITOR_AWARE_V2
        except (AttributeError, OSError):
            pass
        self.x0, self.y0 = u.GetSystemMetrics(76), u.GetSystemMetrics(77)    # SM_X/YVIRTUALSCREEN
        self.w, self.h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)      # SM_CX/CYVIRTUALSCREEN

    def pointer(self):
        p = (ctypes.c_long * 2)()
        self.user32.GetCursorPos(p)
        return p[0] - self.x0, p[1] - self.y0

    def warp(self, px, py):
        self.user32.SetCursorPos(int(px) + self.x0, int(py) + self.y0)


class Hotkey:
    """The on/off key (any key or combination, as on Linux) and "is a key down now" (pause while typing)."""

    def __init__(self, key="End"):
        from ..keynames import MODIFIERS, parse
        u = self.user32 = _user32()
        self.vk, self._hits, self._lock, self._thread_id = 0, 0, threading.Lock(), None
        self.trigger_codes, self.taken, self._want, self._tapped = set(), [], [], set()
        self._ready = threading.Event()
        self.take, self._watch, self._own, self.switches = True, None, [], []
        try:
            codes = parse(key) if key and key.lower() != "none" else []
        except ValueError:
            print("unhindered: unknown on/off key %r; hotkey disabled" % key, flush=True)
            codes = []
        mods = 0
        mains = [c for c in codes if c not in MODIFIERS]
        if mains:
            mods = self._mods(codes)
            self.vk = virtual_key(u, mains[-1])
            self._own = list(codes)
        threading.Thread(target=self._listen, args=(mods,), daemon=True).start()
        self._ready.wait(2.0)

    @staticmethod
    def _mods(codes):
        mods = 0x4000                           # MOD_NOREPEAT
        for c in codes:
            mods |= {29: 2, 97: 2, 42: 4, 54: 4, 56: 1, 100: 1, 125: 8, 126: 8}.get(c, 0)   # ctrl, shift, alt, win
        return mods

    def _listen(self, mods):
        """RegisterHotKey delivers to the thread that registered it: this thread's message loop (the on/off key as
        id 1, key triggers from id 2: registered here on request, see set_triggers)."""
        from ..keynames import MODIFIERS, text
        u = self.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = (ctypes.c_byte * 48)()
        u.PeekMessageW(msg, None, 0, 0, 0)      # (makes this thread's message queue, so posts can reach it)
        self._ready.set()
        self._register_own(mods)
        ids, registered = [], {}
        ptr = ctypes.sizeof(ctypes.c_void_p)
        while u.GetMessageW(msg, None, 0, 0) > 0:
            kind = ctypes.c_uint.from_buffer(msg, ptr).value
            hot = ctypes.c_size_t.from_buffer(msg, 2 * ptr).value if kind == 0x0312 else 0     # WM_HOTKEY: its id
            if hot == 1:                        # the on/off key
                with self._lock:
                    self._hits += 1
            elif hot in registered:             # a key trigger: kept until keys_down (a tap shorter than a frame)
                with self._lock:
                    self._tapped |= set(registered[hot])
            elif kind == WM_SET_TRIGGERS:
                for i in ids + [1]:
                    u.UnregisterHotKey(None, i)
                ids, taken, registered = [], [], {}
                with self._lock:
                    want = list(self._want) if self.take else []
                if self.take:
                    self._register_own(mods)
                for codes in want:
                    mains = [c for c in codes if c not in MODIFIERS]
                    vk = virtual_key(u, mains[-1]) if mains else 0
                    if not vk or vk == self.vk:
                        continue
                    i = 2 + len(ids)
                    if u.RegisterHotKey(None, i, self._mods(codes), vk):
                        ids.append(i)
                        registered[i] = list(codes)
                    else:
                        taken.append(text(codes))
                self.taken = taken
                if taken:
                    print("unhindered: key trigger %s already taken by another program: it still works, but also "
                          "reaches the programs" % ", ".join(taken), flush=True)
        for i in [1] + ids:
            u.UnregisterHotKey(None, i)

    def _register_own(self, mods):
        if self.vk and not self.user32.RegisterHotKey(None, 1, mods, self.vk):
            print("unhindered: the on/off key is already taken by another program; hotkey disabled", flush=True)

    def set_take(self, take):
        """Take bound keys (and the on/off key) from other programs, or only watch them (winraw.py: they then also
        reach the program in front). A screen reader speaks a key only when the key reaches it."""
        from . import winraw
        take = bool(take)
        if take == self.take:
            return
        if not take:
            self._watch = self._seen
            if not winraw.listen(self._watch):      # (they cannot be watched: they stay taken)
                winraw.unlisten(self._watch)
                self._watch = None
                return
        elif self._watch is not None:
            winraw.unlisten(self._watch)
            self._watch = None
        self.take = take
        if self._thread_id:
            self.user32.PostThreadMessageW(self._thread_id, WM_SET_TRIGGERS, 0, 0)

    def _seen(self, vk, _scan, _ext, down, _device):
        """A key while keys are only watched: kept when it completes a bound combination (a tap may be shorter than a
        frame). Any other key is forgotten at once."""
        if not down:
            return
        u = self.user32
        held = lambda c: u.GetAsyncKeyState(virtual_key(u, c)) & 0x8000       # noqa: E731
        with self._lock:
            for codes in self._want:
                main = [c for c in codes if virtual_key(u, c) == vk]
                if main and all(c in main or held(c) for c in codes):
                    self._tapped |= set(codes)
            if self._own and vk == self.vk and all(held(c) for c in self._own if virtual_key(u, c) != vk):
                self._hits += 1

    def set_triggers(self, combos):
        """The keys of key triggers (lists of Linux key codes), kept from other programs while bound (as on Linux;
        modifier-only keys are not taken)."""
        with self._lock:
            self._want = [list(c) for c in combos]
        self.trigger_codes = {c for codes in combos for c in codes}
        if self._thread_id:
            self.user32.PostThreadMessageW(self._thread_id, WM_SET_TRIGGERS, 0, 0)

    def keys_down(self, codes):
        """Which of these keys (Linux key codes) are down right now, plus the keys of a trigger pressed since the last
        call even if already let go (a quick tap). Nothing else is kept."""
        with self._lock:
            tapped, self._tapped = self._tapped, set()
        return {c for c in codes if (vk := virtual_key(self.user32, c)) and self.user32.GetAsyncKeyState(vk) & 0x8000} \
            | (tapped & set(codes))

    def close(self):
        """Let go of the keys (the listening thread ends its message loop and unregisters them)."""
        if self._watch is not None:
            from . import winraw
            winraw.unlisten(self._watch)
            self._watch = None
        if self._thread_id:
            self.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)     # WM_QUIT
            self._thread_id = None

    def pressed(self):
        with self._lock:
            hit, self._hits = self._hits > 0, 0
        return hit

    def typing(self, ignore=()):
        """Is any key down right now (besides modifiers, mouse buttons, the on/off key and `ignore`, Linux key
        codes)? Only the state at this moment, nothing is kept."""
        skip = MODIFIER_VKS | {self.vk} | {virtual_key(self.user32, c) for c in tuple(ignore) + tuple(self.trigger_codes)}
        return any(self.user32.GetAsyncKeyState(vk) & 0x8000 for vk in range(0x08, 0xFF) if vk not in skip)


class Magnifier:
    """The whole screen enlarged around the pointer, through Windows' Magnification API (the Magnifier program started
    from here did not zoom, and takes a changed zoom only from its own window). The pointer keeps its place on the
    screen: at the left edge the view shows the left end, in the middle the middle. Windows ends the zoom when this
    program ends, however that happens."""
    EVERY_S = 0.008

    def __init__(self):
        self.user32 = _user32()
        self.on, self.zoom = False, 2.0
        self._lock, self._thread = threading.Lock(), None

    def toggle(self, zoom):
        with self._lock:
            self.zoom, self.on = max(float(zoom), 1.0), not self.on
            if self.on and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._run, name="magnifier", daemon=True)
                self._thread.start()
        print("unhindered: magnifier", "on (%.1fx)" % zoom if self.on else "off", flush=True)

    def _run(self):
        import time
        api = ctypes.WinDLL("magnification")
        api.MagSetFullscreenTransform.argtypes = [ctypes.c_float, ctypes.c_int, ctypes.c_int]
        if not api.MagInitialize():
            print("unhindered: magnifier: Windows' magnifier cannot be used", flush=True)
            self.on = False
            return
        u, at, last = self.user32, (ctypes.c_long * 2)(), None
        try:
            while True:
                with self._lock:                # (switched on again just now: this thread goes on)
                    if not self.on:
                        self._thread = None
                        break
                x0, y0, w, h = (u.GetSystemMetrics(k) for k in (76, 77, 78, 79))
                u.GetCursorPos(at)
                want = (self.zoom, *view(at[0] - x0, at[1] - y0, w, h, self.zoom))
                if want != last:
                    api.MagSetFullscreenTransform(want[0], want[1] + x0, want[2] + y0)
                    last = want
                time.sleep(self.EVERY_S)
        finally:
            api.MagSetFullscreenTransform(1.0, 0, 0)
            api.MagUninitialize()

    def set_zoom(self, zoom):
        self.zoom = max(float(zoom), 1.0)

    def off_if_ours(self):
        self.on = False
        t = self._thread
        if t is not None:
            t.join(0.5)


def view(x, y, w, h, zoom):
    """The top left corner of the part of a w x h desktop to show enlarged, with the pointer at (x, y)."""
    return round(x * (1 - 1 / zoom)), round(y * (1 - 1 / zoom))


def lock_screen():
    _user32().LockWorkStation()
    return "LockWorkStation"
