"""The word being typed on Windows (keytyping.KeyTyping, same signals and rules): from the keys as Windows reports them
(winraw.py), turned into characters with the keyboard layout of the program in front.

In a password field nothing is followed at all: at the start of each piece of typing Windows is asked whether the
field with the keyboard hides its text (winuia.password); without an answer it is taken to be one."""
import ctypes
import time
import unicodedata

from PySide6.QtCore import QTimer, Signal, Slot

from .. import keytyping
from ..keytyping import BACKSPACE, RECENT_KEEP

SHIFT, CTRL, ALT, CAPS, WINS = 0x10, 0x11, 0x12, 0x14, (0x5B, 0x5C)
ENTER, TAB, BACK = 0x0D, 0x09, 0x08
SYMS = {BACK: BACKSPACE, ENTER: 0xff0d, TAB: 0xff09}
OTHER_KEY = 0xffff                              # (a key without a character: arrows, Home, F-keys)
ACCENTS = {"'": "\u0301", "\u00b4": "\u0301", "`": "\u0300", '"': "\u0308", "\u00a8": "\u0308", "^": "\u0302",
           "~": "\u0303", "\u00b8": "\u0327", "\u00b0": "\u030a"}
TAKES = {"'": "aeiouy", '"': "aeiouy", "`": "aeiou", "^": "aeiou", "~": "ano"}   # (keys that are also quotes and
#                                                 signs, as on the US-International layout: "it's" has no \u015b)
LET_GO_S = 0.3
PAUSE_S = 2.0                                   # typing again after this long: asked again whether it is a password


def compose(accent, ch):
    """What a dead key and the next character make: "'" + "e" = "é", "'" + "s" = "'s", "'" + space = "'"."""
    if ch == " ":
        return accent
    if accent == "'" and ch in "cC":
        return "\u00e7" if ch == "c" else "\u00c7"
    if ch.lower() not in TAKES.get(accent, ch.lower()):
        return accent + ch
    one = unicodedata.normalize("NFC", ch + ACCENTS.get(accent, ""))
    return one if len(one) == 1 and one != ch else accent + ch


class KeyTyping(keytyping.KeyTyping):
    _raw = Signal(int, int, bool, bool)

    def start(self):
        from . import winraw
        u = self.u = ctypes.WinDLL("user32")
        u.GetForegroundWindow.restype = ctypes.c_void_p
        u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.GetKeyboardLayout.restype = ctypes.c_void_p
        u.ToUnicodeEx.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                  ctypes.c_uint, ctypes.c_void_p]
        self.caps = bool(u.GetKeyState(CAPS) & 1)
        self.down, self.accent = set(), ""      # keys held (vk, extended); a dead key waiting for its letter
        self.up = {}                            # of those: since when Windows says it is up
        self.secret, self.asked, self.where = None, 0.0, None
        self.buttons = 0
        self._raw.connect(self._key_event)
        self.call = lambda vk, scan, ext, down, _: self._raw.emit(vk, scan, ext, down)
        if not winraw.listen(self.call):
            winraw.unlisten(self.call)
            self.error = winraw.error
            return False
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._clicks)
        self.timer.start()
        return True

    def stop(self):
        from . import winraw
        if getattr(self, "call", None) is not None:
            winraw.unlisten(self.call)
            self.call = None
        if getattr(self, "timer", None) is not None:
            self.timer.stop()

    def _clicks(self):
        """A mouse button pressed since the last look: the text cursor may be elsewhere now."""
        now = sum(1 << i for i, vk in enumerate((1, 2, 4)) if self.u.GetAsyncKeyState(vk) & 0x8001)
        new, self.buttons = now & ~self.buttons, now
        if new and not self.ignore_click():
            self.secret = None
            self._send(self.state.reset())
            self.other.emit(*self.front())

    def _held(self, vk):
        return any(v == vk for v, _ in self.down)

    def _forget_let_go(self):
        """Keys Windows has said are up for a while: their let-go was missed. (Not at once: with fast typing Shift may
        be up already while the letter typed with it is still waiting here.)"""
        now = time.monotonic()
        for key in list(self.down):
            if self.u.GetAsyncKeyState(key[0]) & 0x8000:
                self.up.pop(key, None)
            elif now - self.up.setdefault(key, now) > LET_GO_S:
                self.down.discard(key)
        self.up = {k: t for k, t in self.up.items() if k in self.down}

    @Slot(int, int, bool, bool)
    def _key_event(self, vk, scan, ext, down):
        key = (vk, ext)
        if vk in (SHIFT, CTRL, ALT, *WINS):
            self.down.add(key) if down else self.down.discard(key)
            return
        if vk == CAPS:
            if down and key not in self.down:
                self.caps = not self.caps
            self.down.add(key) if down else self.down.discard(key)
            return
        if not down:
            return
        if self.down:                           # (a let-go that was not seen, e.g. behind an administrator's window)
            self._forget_let_go()
        altgr = (ALT, True) in self.down and self._held(CTRL)
        shortcut = not altgr and (self._held(CTRL) or self._held(ALT) or any(self._held(v) for v in WINS))
        text = "" if shortcut else self._chars(vk, scan, altgr)
        if text is None:                        # (a dead key: nothing typed yet)
            return
        sym = SYMS.get(vk, 0 if text else OTHER_KEY)
        if self._hidden():
            if sym != BACKSPACE and (shortcut or not text):
                self.secret = None              # (Tab, Enter ...: perhaps another field)
            return
        for ch in text or [""]:
            typed = ch or ("\t" if vk == TAB else "\n" if vk == ENTER else "")
            if typed and not shortcut:
                self.recent = self.recent[-(RECENT_KEEP - 1):] + [(time.monotonic(), typed)]
            self._send(self.state.feed(ch, sym, shortcut=shortcut))
            if sym == BACKSPACE and not shortcut:
                self.backspace.emit()
            if shortcut or not (ch and (ch.isalnum() or ch in "'\u2019-")):
                self.other.emit(*self.front())
        if shortcut or sym in (OTHER_KEY, SYMS[TAB], SYMS[ENTER]):
            self.secret = None

    def _hidden(self):
        """Whether the keyboard is in a password field (asked where typing starts, not at every key)."""
        now, where = time.monotonic(), self.front()[0]
        if self.secret is None or where != self.where or now - self.asked > PAUSE_S:
            from . import winuia
            self.secret, self.where = winuia.password() is not False, where
            if self.secret:
                had = self.state.reset()        # (what was typed before it, elsewhere)
                self.recent = []
                self._send(had)
        self.asked = now
        return self.secret

    def _chars(self, vk, scan, altgr):
        """The character(s) this key types ("" for none), in the layout of the program in front; None: a dead key."""
        if vk in SYMS:
            self.accent = ""
            return ""
        state = (ctypes.c_ubyte * 256)()
        if self._held(SHIFT):
            state[SHIFT] = 0x80
        if altgr:
            state[CTRL] = state[ALT] = 0x80
        if self.caps:
            state[CAPS] = 1
        buf = ctypes.create_unicode_buffer(8)
        layout = self.u.GetKeyboardLayout(self.u.GetWindowThreadProcessId(self.u.GetForegroundWindow(), None))
        n = self.u.ToUnicodeEx(vk, scan, state, buf, 8, 4, layout)       # (4: Windows' own dead key state is left alone)
        got = "".join(c for c in buf.value[:abs(n)] if c.isprintable())
        accent, self.accent = self.accent, ""
        if n < 0:
            if accent:                          # (a dead key twice: both characters)
                return accent + got
            self.accent = got
            return None
        return compose(accent, got) if accent and got else got

    def front(self):
        """(process id, program name) of the window in front."""
        hwnd = self.u.GetForegroundWindow()
        if not hwnd:
            return 0, ""
        if hwnd not in self._owner:
            from ..system import _windows_program
            pid = ctypes.c_ulong()
            self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if len(self._owner) > 200:
                self._owner.clear()
            self._owner[hwnd] = (pid.value, " ".join(_windows_program(hwnd) or ()))
        return self._owner[hwnd]


keytyping.KeyTyping = KeyTyping                  # (also when this module was imported before keytyping)
