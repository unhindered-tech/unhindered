"""The word being typed, from the keyboard itself (X11): for programs that do not report their text to the desktop's
accessibility interface (Chromium and Electron programs started normally, a program opened from Firefox, older
toolkits), so word suggestions and typing echo work in any program without setting each one up.

XInput2 raw key presses (seen without taking a key from the program in front; the same events the key triggers watch)
are turned into characters with the keyboard layout in use (XLookupString). Only the current word is kept, in memory:
letters add to it, Backspace takes one off, a space or punctuation ends it (word()), anything that may move the text
cursor (arrows, Home, Enter, a mouse click, a shortcut with Ctrl / Alt / Super) starts over. Nothing is stored or
logged. Each change says which program has the keyboard (its process id and window class), so the caller can leave
alone programs that report their text themselves (they hide password fields) and terminals (a password typed there
is not shown, but its keys are pressed all the same).
"""
import ctypes
import struct
import sys
import time

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

RAW_PRESS, RAW_RELEASE, RAW_BUTTON = 13, 14, 15        # XI_RawKeyPress, XI_RawKeyRelease, XI_RawButtonPress
SHIFTS = (0xffe1, 0xffe2)
LEVEL3 = (0xfe03, 0xff7e)                               # AltGr (ISO_Level3_Shift, Mode_switch)
SHORTCUT = (0xffe3, 0xffe4, 0xffe9, 0xffea, 0xffeb, 0xffec, 0xffe7, 0xffe8)   # Ctrl, Alt, Super, Meta
BACKSPACE = 0xff08
ENDS = (0xff0d, 0xff8d, 0xff09)                         # Enter, keypad Enter, Tab: the word is finished
LOCK, SHIFT_MASK, LEVEL3_MASK = 2, 1, 128
WHEEL = (4, 5, 6, 7)                                    # mouse wheel "buttons": the text cursor stays
RECENT_KEEP = 8                                         # characters kept (typed(): matched against reported text)
TYPED_WITHIN_S = 0.6                                    # a reported character this soon after its key press


def keysym_char(sym):
    """The character of a keysym ("" for a key without one): Latin-1 keysyms are their character, Unicode ones are
    0x01000000 + the code point."""
    if 0x20 <= sym <= 0x7e or 0xa0 <= sym <= 0xff:
        return chr(sym)
    if 0x01000100 <= sym <= 0x0110ffff:
        return chr(sym - 0x01000000)
    return ""


LINE_KEEP = 100             # characters of the line typed kept (in memory) for the word before the one being typed


class Word:
    """The typing rules without X: feed(char, sym, shortcut) -> ("typing", word) / ("word", word) / ("letter", c)
    events in order."""

    def __init__(self):
        self.text = ""
        self.line = None                # what was typed since the cursor was last moved (None: not known)

    @property
    def before(self):
        """The text before the word being typed, as far as typed here (None: not known, e.g. after a click, or before
        the first word typed since then: what is in the field before it is not seen)."""
        if self.line is None:
            return None
        b = self.line[:len(self.line) - len(self.text)]
        return b if b.strip(" ") else None

    def reset(self):
        had, self.text, self.line = self.text, "", None
        return [("typing", "")] if had else []

    def _add(self, ch):
        self.line = ((self.line or "") + ch)[-LINE_KEEP:]

    def feed(self, ch, sym, shortcut=False):
        if shortcut:
            return self.reset()
        if sym == BACKSPACE:
            if self.line:
                self.line = self.line[:-1]
            if not self.text:
                return []
            self.text = self.text[:-1]
            return [("typing", self.text)]
        if ch and (ch.isalnum() or (ch in "'’-" and self.text)):
            self.text += ch
            self._add(ch)
            return ([("letter", ch)] if ch.isalnum() else []) + [("typing", self.text)]
        if ch or sym in ENDS:                           # a space or punctuation: the word is finished
            done, self.text = self.text.rstrip("'’-"), ""
            self._add(ch or "\n")
            return ([("word", done)] if any(c.isalpha() for c in done) else []) + [("typing", "")]
        return self.reset()                             # arrows, Home, Delete, F-keys ...: the cursor may move


class KeyTyping(QObject):
    typing = Signal(str, int, str)              # the word so far ("": none), process id and window class in front
    word = Signal(str, int, str)                # a finished word
    letter = Signal(str, int, str)              # each letter or digit typed
    other = Signal(int, str)                    # any other key (Backspace, Escape, arrows, a shortcut) or a click
    backspace = Signal()                        # Backspace pressed (autocorrect: right after a fix it undoes it)

    def __init__(self):
        super().__init__()
        self.d, self.error, self.state = None, "", Word()
        self.held = {}                          # modifier keysym -> its key code, while down (shift, AltGr, Ctrl ...)
        self.ignore_click = lambda: False       # a click that must not end the word (on the suggestion strip)
        self._owner = {}                        # window -> (pid, class), asked once per window
        self.recent = []                        # (time, character) of the last few keys typed (typed() asks)

    def start(self):
        x = self.x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.d = x.XOpenDisplay(None)
        if not self.d:
            self.error = "no X display"
            return False
        for name, args, res in (
                ("XDefaultRootWindow", [ctypes.c_void_p], ctypes.c_ulong),
                ("XConnectionNumber", [ctypes.c_void_p], ctypes.c_int),
                ("XPending", [ctypes.c_void_p], ctypes.c_int),
                ("XNextEvent", [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int),
                ("XGetEventData", [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int),
                ("XFreeEventData", [ctypes.c_void_p, ctypes.c_void_p], None),
                ("XLookupString", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p],
                 ctypes.c_int),
                ("XQueryPointer", [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7, ctypes.c_int),
                ("XGetInputFocus", [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int),
                ("XQueryTree", [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 4, ctypes.c_int),
                ("XInternAtom", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int], ctypes.c_ulong),
                ("XGetWindowProperty", [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
                                        ctypes.c_int, ctypes.c_ulong] + [ctypes.c_void_p] * 5, ctypes.c_int),
                ("XFree", [ctypes.c_void_p], ctypes.c_int),
                ("XQueryKeymap", [ctypes.c_void_p, ctypes.c_char_p], ctypes.c_int),
                ("XSync", [ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
                ("XCloseDisplay", [ctypes.c_void_p], ctypes.c_int)):
            f = getattr(x, name)
            f.argtypes, f.restype = args, res
        self.root = x.XDefaultRootWindow(self.d)
        if not self._select():
            self.stop()
            self.error = "the X server cannot report key presses (XInput2)"
            return False
        self.atoms = {n: x.XInternAtom(self.d, n, 0) for n in (b"_NET_WM_PID", b"WM_CLASS")}
        self.ev = ctypes.create_string_buffer(192)
        self.notifier = QSocketNotifier(x.XConnectionNumber(self.d), QSocketNotifier.Read, self)
        self.notifier.activated.connect(self._drain)
        self.timer = QTimer(self)               # (events Xlib already read during a question wait in its queue)
        self.timer.timeout.connect(self._drain)
        self.timer.start(100)
        return True

    def _select(self):
        x = self.x
        try:
            xi = ctypes.CDLL("libXi.so.6")
        except OSError:
            return False
        opcode, ev, err = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        x.XQueryExtension.argtypes = [ctypes.c_void_p, ctypes.c_char_p] + [ctypes.c_void_p] * 3
        if not x.XQueryExtension(self.d, b"XInputExtension", ctypes.byref(opcode), ctypes.byref(ev),
                                 ctypes.byref(err)):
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
        for e in (RAW_PRESS, RAW_RELEASE, RAW_BUTTON):
            bits[e // 8] |= 1 << (e % 8)
        mask = Mask(1, 4, ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)))      # 1 = all master devices
        xi.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int]
        xi.XISelectEvents(self.d, self.root, ctypes.byref(mask), 1)
        x.XSync(self.d, 0)
        self.xi, self.xi_lib = opcode.value, xi
        return True

    def stop(self):
        for name in ("notifier", "timer"):
            w = getattr(self, name, None)
            if w is not None:
                w.setEnabled(False) if name == "notifier" else w.stop()
        d, self.d = self.d, None
        if d:
            self.x.XCloseDisplay(d)

    # -- events --------------------------------------------------------------------------------------------------
    def _drain(self, *_):
        x = self.x
        while self.d and x.XPending(self.d):
            x.XNextEvent(self.d, self.ev)
            if struct.unpack_from("<i", self.ev)[0] != 35:          # GenericEvent
                continue
            ext, kind = struct.unpack_from("<ii", self.ev, 32)
            if ext != self.xi:
                continue
            cookie = ctypes.addressof(self.ev)
            if not x.XGetEventData(self.d, cookie):
                continue
            try:
                data = struct.unpack_from("<Q", self.ev, 48)[0]
                detail = ctypes.c_int.from_address(data + 56).value      # XIRawEvent.detail: key code / button
            finally:
                x.XFreeEventData(self.d, cookie)
            if kind == RAW_BUTTON:
                if detail not in WHEEL and not self.ignore_click():
                    self._send(self.state.reset())
                    self.other.emit(*self.front())
            elif kind in (RAW_PRESS, RAW_RELEASE):
                self._key(detail, kind == RAW_PRESS)

    def _lookup(self, code, state):
        """(character, keysym) of key code with these modifiers, in the keyboard layout in use."""
        ev = ctypes.create_string_buffer(96)                # an XKeyEvent: type, display, state, keycode
        struct.pack_into("<i", ev, 0, 2)
        struct.pack_into("<Q", ev, 24, self.d)
        struct.pack_into("<II", ev, 80, state, code)
        buf, sym = ctypes.create_string_buffer(8), ctypes.c_ulong()
        self.x.XLookupString(ev, buf, 8, ctypes.byref(sym), None)
        return keysym_char(sym.value), sym.value

    def _key(self, code, down):
        base = self._lookup(code, 0)[1]
        if base in SHIFTS + LEVEL3 + SHORTCUT or base in (0xffe5, 0xffe6):     # (Caps / Shift Lock themselves)
            if down:
                self.held[base] = code
            else:
                self.held.pop(base, None)
            return
        if not down:
            return
        if self.held:                           # (a let-go that was not seen must not leave Alt "held" for good)
            keys = ctypes.create_string_buffer(32)
            self.x.XQueryKeymap(self.d, keys)
            self.held = {s: c for s, c in self.held.items() if keys.raw[c // 8] >> (c % 8) & 1}
        state = SHIFT_MASK if self.held.keys() & set(SHIFTS) else 0
        state |= LEVEL3_MASK if self.held.keys() & set(LEVEL3) else 0
        state |= self._lock()
        ch, sym = self._lookup(code, state)
        shortcut = bool(self.held.keys() & set(SHORTCUT))
        typed = ch or ("\t" if sym == 0xff09 else "\n" if sym in ENDS else "")
        if typed and not shortcut:
            self.recent = self.recent[-(RECENT_KEEP - 1):] + [(time.monotonic(), typed)]
        self._send(self.state.feed(ch, sym, shortcut=shortcut))
        if sym == BACKSPACE and not shortcut:
            self.backspace.emit()
        if shortcut or not (ch and (ch.isalnum() or ch in "'’-")):
            self.other.emit(*self.front())

    def _lock(self):
        """Caps Lock on? (the pointer query carries the lock state; it does not change mid-word)"""
        r, w, i = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_int()
        mask = ctypes.c_uint()
        self.x.XQueryPointer(self.d, self.root, ctypes.byref(r), ctypes.byref(w), ctypes.byref(i), ctypes.byref(i),
                             ctypes.byref(i), ctypes.byref(i), ctypes.byref(mask))
        return mask.value & LOCK

    def _send(self, events):
        if not events:
            return
        pid, cls = self.front()
        for kind, text in events:
            getattr(self, kind).emit(text, pid, cls)

    def typed(self, ch, within=None):
        """Was this character typed on the keyboard just now? Text a program reports may also be new text on a page
        (a chat answer streaming in, a live feed): only what was typed counts as typing."""
        now = time.monotonic()
        return any(c == ch and now - t <= (within or TYPED_WITHIN_S) for t, c in self.recent)

    # -- the program in front ------------------------------------------------------------------------------------
    def front(self):
        """(process id, window class) of the window with the keyboard: its top window's _NET_WM_PID and WM_CLASS
        (0, "" when unknown)."""
        win, revert = ctypes.c_ulong(), ctypes.c_int()
        self.x.XGetInputFocus(self.d, ctypes.byref(win), ctypes.byref(revert))
        w = win.value
        if w in self._owner:
            return self._owner[w]
        found, cur = (0, ""), w
        for _ in range(20):
            if cur in (0, 1, self.root):
                break
            pid = self._prop(cur, b"_NET_WM_PID", 6)                # CARDINAL
            if pid:
                cls = self._prop(cur, b"WM_CLASS", 31) or b""        # STRING: instance\0class\0
                found = (struct.unpack_from("<Q", pid)[0] & 0xffffffff,
                         " ".join(p.decode("latin-1").lower() for p in cls.split(b"\0") if p))
                break
            cur = self._parent(cur)
        if len(self._owner) > 200:
            self._owner.clear()
        self._owner[w] = found
        return found

    def _prop(self, win, name, kind):
        typ, fmt, n, left, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), \
            ctypes.c_void_p()
        ok = self.x.XGetWindowProperty(self.d, win, self.atoms[name], 0, 64, 0, kind, ctypes.byref(typ),
                                       ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
        if ok != 0 or not data.value:
            return None
        try:
            if not n.value:
                return None
            size = n.value * (8 if fmt.value == 32 else fmt.value // 8)     # (format 32 = longs in memory)
            return ctypes.string_at(data.value, size)
        finally:
            self.x.XFree(data)

    def _parent(self, win):
        root, parent, kids, n = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p(), ctypes.c_uint()
        if not self.x.XQueryTree(self.d, win, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids),
                                 ctypes.byref(n)):
            return 0
        if kids.value:
            self.x.XFree(kids)
        return parent.value


if sys.platform == "win32":
    try:
        from .platforms.winkeys import KeyTyping                # noqa: E402, F811
    except ImportError:                         # (winkeys imported first: it puts its class here itself)
        pass
