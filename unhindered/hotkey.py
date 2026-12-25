"""Global hotkey through X (the keyboard devices themselves need root to read)."""
import ctypes
import struct

_XErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_errors = []
_on_error = _XErrorHandler(lambda display, event: _errors.append(1) or 0)   # don't exit on X errors

from .keynames import parse

# Linux key codes of modifiers -> X modifier masks (Shift 1, Control 4, Mod1 = Alt 8, Mod4 = Super 64, AltGr 128)
KEY_MODS = {42: 1, 54: 1, 29: 4, 97: 4, 56: 8, 100: 128, 125: 64, 126: 64}
# Ctrl, Shift, Alt, AltGr, Super, Caps Lock (Linux key codes): held with a click, not typing
MODIFIERS = (29, 97, 42, 54, 56, 100, 125, 126, 58)


class Hotkey:
    def __init__(self, key="End"):
        x = self.x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int]
        x.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        x.XPending.argtypes = [ctypes.c_void_p]
        x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x.XSetErrorHandler(_on_error)
        _errors.clear()                                      # (only errors of this grab count below)
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise RuntimeError("no X display")
        x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.keymap = ctypes.create_string_buffer(32)
        # the on/off key can be any key or combination: "End",
        # "ctrl+alt+h", "f9" ...; "" or "none" = no key. A single key works with any modifier held (as before);
        # a combination needs exactly its modifiers (Caps Lock / Num Lock on or off)
        self.code = None
        self.root = x.XDefaultRootWindow(self.d)
        self._grabs, self.trigger_codes, self.taken = [], set(), []      # key triggers (set_triggers)
        try:
            codes = parse(key) if key and key.lower() != "none" else []
        except ValueError:
            print("unhindered: unknown on/off key %r; hotkey disabled" % key, flush=True)
            codes = []
        mains = [c for c in codes if c not in KEY_MODS]
        self._own, self.mods = [], [c for c in codes if c in KEY_MODS]     # the on/off key's grabs; its modifiers
        self.take, self._combos, self._xi = True, [], None
        if mains:
            code = self.code = mains[-1] + 8                 # X key code = Linux key code + 8
            mask = 0
            for c in codes:
                mask |= KEY_MODS.get(c, 0)
            for m in ([1 << 15] if not mask else [mask | extra for extra in (0, 2, 16, 18)]):   # any modifier; or
                x.XGrabKey(self.d, code, m, self.root, 0, 1, 1)                  # exactly them (Caps / Num Lock)
                self._own.append((code, m))
        x.XSync(self.d, 0)
        if _errors:
            print("unhindered: the %s key is already taken by another program (Headmouse?);"
                  " hotkey disabled" % key, flush=True)
        self.ev = ctypes.create_string_buffer(192)
        self._hits, self._tapped = 0, set()     # presses read from X's queue, until asked (pressed / keys_down)
        self.switches = []                      # switch / pedal devices read directly (switchdev.SwitchReader)

    def close(self):
        """Let go of the key: closing the display connection ends its grabs, so a tracker started again in the same
        app can grab it. Switch devices are let go too."""
        for sw in self.switches:
            sw.close()
        self.switches = []
        d, self.d = self.d, None
        if d:
            self.x.XCloseDisplay(d)

    def _drain(self):
        """Read X's queue: presses of the on/off key are counted, presses of grabbed trigger keys remembered (a tap
        of a switch can be shorter than the time between two frames: keys_down reports it once)."""
        if not self.d:
            return
        while self.x.XPending(self.d):
            self.x.XNextEvent(self.d, self.ev)
            # XKeyEvent: type at 0, keycode at 84 (64-bit layout)
            kind = struct.unpack_from("<i", self.ev)[0]
            if kind == 35 and self._xi is not None:         # GenericEvent: XInput2's raw key press (keys not taken)
                code = self._raw_key()
                if code is None:
                    continue
                if code == self.code and (not self.mods or self.mods_down()):
                    self._hits += 1
                elif code - 8 in self.trigger_codes:
                    self._tapped.add(code - 8)
                continue
            if kind != 2:
                continue
            state, code = struct.unpack_from("<II", self.ev, 80)        # (XKeyEvent.state, .keycode)
            if code == self.code:
                self._hits += 1
            elif code - 8 in self.trigger_codes:
                self._tapped.add(code - 8)
                for combo in self._combos:      # its modifiers held at the press: a quick Alt+1 tap is let go of
                    if combo and combo[-1] == code - 8:     # before anyone looks at the keyboard's state
                        self._tapped |= {c for c in combo if KEY_MODS.get(c, 0) & state}

    def pressed(self):
        """Was the on/off key pressed since the last call?"""
        self._drain()
        hit, self._hits = self._hits > 0, 0
        return hit

    def _raw_key(self):
        """The key code of the XInput2 raw key press in self.ev, or None (another event)."""
        x = self.x
        cookie = ctypes.addressof(self.ev)
        ext, evtype = struct.unpack_from("<ii", self.ev, 32)          # XGenericEventCookie: extension, evtype
        if ext != self._xi or evtype != 13 or not x.XGetEventData(self.d, cookie):     # 13 = XI_RawKeyPress
            return None
        try:
            data = struct.unpack_from("<Q", self.ev, 48)[0]
            return ctypes.c_int.from_address(data + 56).value            # XIRawEvent.detail = the key code
        finally:
            x.XFreeEventData(self.d, cookie)

    def mods_down(self):
        """Whether the on/off key's modifiers are down (a raw press says nothing about them)."""
        return {c for c in self.keys_down(set(self.mods), drain=False)} == set(self.mods)

    def _raw_on(self):
        """Ask X for every key press as a raw event (XInput2 on the root window): seen without taking the key from
        the program in front. False when the X server cannot."""
        if self._xi is not None:
            return True
        x = self.x
        try:
            xi = ctypes.CDLL("libXi.so.6")
        except OSError:
            return False
        opcode, ev, err = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        x.XQueryExtension.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_void_p]
        if not x.XQueryExtension(self.d, b"XInputExtension", ctypes.byref(opcode), ctypes.byref(ev), ctypes.byref(err)):
            return False
        major, minor = ctypes.c_int(2), ctypes.c_int(2)      # (2.1+: raw events also while another program
        # holds the keyboard, as the Alt+Tab switcher does; asked as 2.0 the release of Alt was never seen)
        xi.XIQueryVersion.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        if xi.XIQueryVersion(self.d, ctypes.byref(major), ctypes.byref(minor)) != 0:
            return False

        class Mask(ctypes.Structure):
            _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int),
                        ("mask", ctypes.POINTER(ctypes.c_ubyte))]
        bits = (ctypes.c_ubyte * 4)()
        bits[13 // 8] |= 1 << (13 % 8)                                  # XI_RawKeyPress
        mask = Mask(1, 4, ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)))   # 1 = all master devices
        xi.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int]
        xi.XISelectEvents(self.d, self.root, ctypes.byref(mask), 1)
        x.XGetEventData.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x.XFreeEventData.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x.XSync(self.d, 0)
        self._xi, self._xi_lib = opcode.value, xi
        return True

    def set_take(self, take):
        """Take bound keys (and the on/off key) from other programs (grabbed), or only watch them. A grab makes the
        program in front lose the keyboard for a moment at every press: a screen reader then reads its whole window
        again. Watching needs XInput2; without it keys stay taken."""
        take = bool(take) or not self._raw_on()
        if take == self.take or not self.d:
            return
        self.take = take
        x = self.x
        for code, m in self._own:
            (x.XGrabKey(self.d, code, m, self.root, 0, 1, 1) if take else x.XUngrabKey(self.d, code, m, self.root))
        x.XSync(self.d, 0)
        self.set_triggers(self._combos)

    def set_triggers(self, combos):
        """The keys of key triggers (lists of Linux key codes), taken from other programs while bound (a foot pedal
        must not also type). Keys that are only modifiers are not taken (Shift would stop working for typing); a
        combination is taken with exactly its modifiers. Keys another program already took are still read (keys_down)
        but also reach the programs: listed in self.taken."""
        if not self.d:
            return
        x = self.x
        for code, mask in self._grabs:
            x.XUngrabKey(self.d, code, mask, self.root)
        self._grabs, self.trigger_codes, self.taken = [], set(), []
        x.XSync(self.d, 0)                      # (let go now, not with the next request)
        self._combos = [list(c) for c in combos]
        for codes in combos:
            self.trigger_codes |= set(codes)
            if not self.take:
                continue                        # (watched through raw presses, not taken)
            mains = [c for c in codes if c not in KEY_MODS]
            if not mains or mains[-1] + 8 == self.code:
                continue
            code, mask = mains[-1] + 8, 0
            for c in codes:
                mask |= KEY_MODS.get(c, 0)
            _errors.clear()
            for m in [mask | extra for extra in (0, 2, 16, 18)]:   # exactly its modifiers (with Caps / Num Lock):
                x.XGrabKey(self.d, code, m, self.root, 0, 1, 1)     # End is taken, Ctrl+End still reaches programs
                self._grabs.append((code, m))
            x.XSync(self.d, 0)
            if _errors:
                from .keynames import text
                self.taken.append(text(codes))
        if self.taken:
            print("unhindered: key trigger %s already taken by another program: it still works, but also reaches "
                  "the programs" % ", ".join(self.taken), flush=True)

    def keys_down(self, codes, drain=True):
        """Which of these keys (Linux key codes) are down right now (X's key state at this moment), plus trigger keys
        pressed since the last call even if already let go (a quick tap). Nothing else is kept: no key log."""
        if not self.d or not codes:
            return set()
        tapped = set()
        if drain:
            self._drain()
            tapped, self._tapped = self._tapped, set()
            for sw in self.switches:            # (their own devices: the same key codes)
                tapped |= sw.keys_down(codes)
        self.x.XQueryKeymap(self.d, self.keymap)
        raw = self.keymap.raw
        return {c for c in codes if 0 <= c + 8 < 256 and raw[(c + 8) // 8] >> ((c + 8) % 8) & 1} | (tapped & set(codes))

    def typing(self, ignore=()):
        """Is any key down right now (besides modifiers, the on/off key and `ignore`, Linux key
        codes)? X only says which keys are down at this moment; it is not a key log."""
        if not self.d:
            return False
        self.x.XQueryKeymap(self.d, self.keymap)
        skip = ({c + 8 for c in MODIFIERS + tuple(ignore) + tuple(self.trigger_codes)}    # X = Linux + 8
                | ({self.code} if self.code else set()))
        return any(byte >> bit & 1 and i * 8 + bit not in skip
                   for i, byte in enumerate(self.keymap.raw) if byte for bit in range(8))


# other operating systems: their own parts (unhindered/platforms/; Linux keeps the code above)
from .system import backend as _backend  # noqa: E402
if _backend() is not None:
    Hotkey = _backend().Hotkey
