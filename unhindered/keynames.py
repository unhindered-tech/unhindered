"""Key combinations as text ("ctrl+shift+e", "super", "f5") <-> Linux input key codes.

Codes are positions on a US/QWERTY-style keyboard (what the kernel sends); the desktop maps them
to your layout. Used for gesture keys: the settings window stores both the text and the codes.
"""
import sys

_ROWS = {"1234567890": 2, "qwertyuiop": 16, "asdfghjkl": 30, "zxcvbnm": 44}
CODES = {ch: start + i for row, start in _ROWS.items() for i, ch in enumerate(row)}
CODES.update({
    "esc": 1, "minus": 12, "equal": 13, "backspace": 14, "tab": 15, "enter": 28, "ctrl": 29,
    "semicolon": 39, "apostrophe": 40, "grave": 41, "shift": 42, "backslash": 43, "comma": 51,
    "dot": 52, "slash": 53, "rshift": 54, "alt": 56, "space": 57, "capslock": 58,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68,
    "f11": 87, "f12": 88, "rctrl": 97, "ralt": 100, "home": 102, "up": 103, "pageup": 104, "left": 105,
    "right": 106, "end": 107, "down": 108, "pagedown": 109, "insert": 110, "delete": 111,
    "super": 125, "rsuper": 126, "menu": 127, "pause": 119, "scrolllock": 70, "print": 99, "numlock": 69,
    "leftbrace": 26, "rightbrace": 27,
})
CODES.update({"f%d" % n: 183 + n - 13 for n in range(13, 25)})
# the number pad (older settings call these keys kp7, kpplus ...: aliases below)
_NUMPAD = {"7": 71, "8": 72, "9": 73, "minus": 74, "4": 75, "5": 76, "6": 77, "plus": 78, "1": 79, "2": 80, "3": 81,
           "0": 82, "dot": 83, "enter": 96, "slash": 98, "asterisk": 55}
CODES.update({"numpad" + k: v for k, v in _NUMPAD.items()})
# media keys: what headphones, earbuds and remotes send (their buttons can be bound as switches: a Bluetooth headset's
# play button sends playcd / pausecd, its double press nextsong)
CODES.update({"mute": 113, "volumedown": 114, "volumeup": 115, "nextsong": 163, "playpause": 164,
              "previoussong": 165, "stopcd": 166, "record": 167, "rewind": 168, "playcd": 200, "pausecd": 201,
              "fastforward": 208})
SHOWN = {"playcd": "Play (media)", "pausecd": "Pause (media)", "playpause": "Play/Pause", "nextsong": "Next track",
         "previoussong": "Previous track", "stopcd": "Stop (media)", "volumeup": "Volume up",
         "volumedown": "Volume down", "mute": "Mute", "fastforward": "Fast forward", "rewind": "Rewind",
         "record": "Record (media)",         # (how they are shown: the names above are what is stored)
         "esc": "Escape", "backspace": "Backspace", "enter": "Enter", "space": "Space bar", "tab": "Tab",
         "delete": "Delete", "insert": "Insert", "home": "Home", "end": "End", "pageup": "Page Up",
         "pagedown": "Page Down", "up": "Arrow up", "down": "Arrow down", "left": "Arrow left",
         "right": "Arrow right", "capslock": "Caps Lock", "numlock": "Num Lock", "scrolllock": "Scroll Lock",
         "super": "Super (Windows key)", "rsuper": "Right Super (Windows key)", "menu": "Menu key",
         "print": "Print Screen", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "rctrl": "Right Ctrl",
         "rshift": "Right Shift", "ralt": "Right Alt (AltGr)", "minus": "-", "equal": "=", "semicolon": ";",
         "apostrophe": "'", "grave": "`", "backslash": "\\", "comma": ",", "dot": ".", "slash": "/",
         "leftbrace": "[", "rightbrace": "]"}
ALIASES = {"control": "ctrl", "win": "super", "windows": "super", "meta": "super", "cmd": "super",
           "escape": "esc", "return": "enter", "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
           "period": "dot", "bracketleft": "leftbrace", "bracketright": "rightbrace", "caps": "capslock",
           "control_l": "ctrl", "control_r": "rctrl", "shift_l": "shift", "shift_r": "rshift",
           "alt_l": "alt", "alt_r": "ralt", "super_l": "super", "super_r": "rsuper", "prior": "pageup",
           "next": "pagedown", "iso_level3_shift": "ralt", "scroll_lock": "scrolllock", "num_lock": "numlock",
           "printscreen": "print", "sysrq": "print", "audioplay": "playcd", "audiopause": "pausecd",
           "audionext": "nextsong", "audioprev": "previoussong", "play": "playcd", "next song": "nextsong",
           "audiomute": "mute", "audioraisevolume": "volumeup", "audiolowervolume": "volumedown"}
ALIASES.update({"kp" + k: "numpad" + k for k in _NUMPAD})
NAMES = {v: k for k, v in CODES.items()}
MODIFIERS = {29, 42, 54, 56, 97, 100, 125, 126}


def parse(text):
    """'ctrl+shift+e' -> [29, 42, 18]; raises ValueError on an unknown name. '' -> []."""
    codes = []
    for part in (p.strip().lower() for p in text.replace(" ", "").split("+") if p.strip()):
        part = ALIASES.get(part, part)
        if part.startswith("key") and part[3:].isdigit() and 0 < int(part[3:]) < 248:
            codes.append(int(part[3:]))
            continue
        if part not in CODES:
            raise ValueError("unknown key: %s" % part)
        codes.append(CODES[part])
    return codes


def from_event(e):
    """The key code (as in CODES) of a Qt key event: on X11 its key code less 8; on Windows its scan code (an
    extended key: 0xE0 in front, or bit 8) or, for keys without one here (Pause, F13-F24), its virtual key. 0 when
    unknown."""
    if sys.platform != "win32":
        return e.nativeScanCode() - 8
    from .platforms.windows import EXTENDED, VIRTUAL
    vk, sc = e.nativeVirtualKey(), e.nativeScanCode()
    for code, v in VIRTUAL.items():
        if v == vk:
            return code
    if sc & 0x100 or sc >> 8 == 0xE0:
        return next((code for code, s in EXTENDED.items() if s == sc & 0xFF), 0)
    return sc if 0 < sc <= 88 else 0


def text(codes):
    """[29, 42, 18] -> 'ctrl+shift+e' (modifiers first)."""
    codes = sorted(codes, key=lambda c: c not in MODIFIERS)
    return "+".join(NAMES.get(c, "key%d" % c) for c in codes)


def shown(name):
    """One key name as people write it, in the app's language: "numpadplus" -> "Number pad +"."""
    from .i18n import tr
    if name.startswith("numpad"):
        part = name[len("numpad"):]
        return tr("Number pad %s") % ("*" if part == "asterisk" else tr(SHOWN.get(part, part)) if part != "plus" else "+")
    return tr(SHOWN[name]) if name in SHOWN else name.upper()


KEY_GROUPS = {
    "Ctrl, Shift, Alt …": ("ctrl", "shift", "alt", "super", "rctrl", "rshift", "ralt"),
    "Moving around": ("up", "down", "left", "right", "home", "end", "pageup", "pagedown", "tab"),
    "Editing": ("enter", "space", "backspace", "delete", "insert", "esc"),
    "Number pad": tuple("numpad" + k for k in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "plus", "minus",
                                               "asterisk", "slash", "dot", "enter")),
    "Function keys": tuple("f%d" % k for k in range(1, 25)),
    "Media": ("playpause", "nextsong", "previoussong", "stopcd", "volumeup", "volumedown", "mute"),
    "Other": ("capslock", "numlock", "scrolllock", "print", "pause", "menu"),
}
KEY_GROUP_NAMES = ("Ctrl, Shift, Alt …", "Moving around", "Editing", "Number pad", "Function keys", "Media",
                   "Other")             # (shown translated)


def nice(keys):
    """Keys as people write them: "ctrl+numpadplus" -> "Ctrl + Number pad +". Text that is not a key combination is
    given back as it is."""
    try:
        codes = parse(keys)
    except ValueError:
        return keys
    return " + ".join(shown(NAMES.get(c, "key %d" % c)) for c in codes) or keys
