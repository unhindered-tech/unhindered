"""Commands for the person's own screen reader (NVDA or Narrator on Windows, Orca on Linux), so a binding, a pad cell or a macro
can say "read everything from here" instead of naming the reader's key combination: action "screen_reader", keys = one
of COMMANDS. The command goes out as the key presses that reader listens to.

Orca has two sets of keys. Its desktop set uses the number pad, and Orca ignores those keys while Num Lock is on (they
arrive in the document as "+" or "8" instead: checked with Orca 46.1 on a display of its own), so Num Lock is switched
off before such a command and stays off (Orca announces each change of it, and that cut its own reading off when Num
Lock came back on right after the command). Its laptop set has other keys; Orca's own settings file says which
set, and which key is the Orca key. NVDA: its desktop keys (Insert = the NVDA key, the default). Narrator (built into
Windows): its standard keys (Insert is a Narrator key by default, like Caps Lock). On Windows the reader that runs is the one used (NVDA,
then Narrator); with none running, NVDA when installed, else Narrator."""
import glob
import json
import os
import re
import sys
from pathlib import Path

from . import system
from .keynames import CODES, parse

NUMLOCK = CODES["numlock"]
COMMAND_NAMES = {
    "say_all": "Read everything from here",
    "stop": "Stop speaking",
    "line": "Read this line",
    "where": "Where am I (read what has the focus)",
    "title": "Read the window title",
    "status": "Read the status bar",
    "next_heading": "Next heading in a page",
    "previous_heading": "Previous heading in a page",
    "next_link": "Next link in a page",
    "next_field": "Next form field in a page",
    "elements": "List of links and headings",
    "browse": "Browse or focus mode",
    "quick": "Quick navigation keys on / off",
    "pause": "Pause speaking",
    "settings": "The screen reader's menu or settings",
    "start": "Start or stop the screen reader",
}                                       # (shown translated)
# command -> (NVDA's keys, Orca's desktop keys, Orca's laptop keys, Narrator's standard keys);
# * = the reader's key;
# a tuple = one press after the other (pressed twice quickly is another command for Orca); None = that reader has
# no key for it. Narrator's from Microsoft's list (Appendix B and Chapter 3 of its guide: h / k / f in scan mode)
COMMANDS = {
    "say_all": ("*+down", "numpadplus", "*+semicolon", "*+r"),
    "stop": ("ctrl", "ctrl", "ctrl", "ctrl"),
    "line": ("*+up", "numpad8", "*+i", "*+i"),
    "where": ("*+tab", "numpadenter", "*+enter", "*+tab"),
    "title": ("*+t", "*+numpadenter", "*+slash", "*+t"),
    "status": ("*+end", ("*+numpadenter", "*+numpadenter"), ("*+slash", "*+slash"), "*+backslash"),
    "next_heading": ("h", "h", "h", "h"),
    "previous_heading": ("shift+h", "shift+h", "shift+h", "shift+h"),
    "next_link": ("k", "k", "k", "k"),
    "next_field": ("f", "f", "f", "f"),
    "elements": ("*+f7", None, None, "*+f7"),
    "browse": ("*+space", None, None, "*+space"),
    "quick": (None, "*+z", "*+z", None),
    "pause": ("shift", None, None, None),
    "settings": ("*+n", "*+space", "*+space", "super+ctrl+n"),
    "start": ((), (), (), ()),     # (not keys: the app starts or ends it)
}
NARRATOR = r"C:\Windows\System32\Narrator.exe"
COLUMN = {"NVDA": 0, "Orca": 1, "Narrator": 3}
NVDA_LAPTOP = {"say_all": "*+a", "line": "*+l", "status": "*+shift+end"}     # (its laptop layout's own keys)
ORCA_KEY = {"Insert": "insert", "KP_Insert": "numpad0", "Caps_Lock": "capslock"}


_ASKED = [0.0, None]                            # (when the reader in use was last worked out, and the answer)
ASK_EVERY_S = 3.0


def reader():
    """The screen reader the commands are for: Orca (Linux); on Windows the one that runs (NVDA, Narrator),
    else NVDA when it is installed, else Narrator (always there)."""
    if system.PLATFORM != "windows":
        return "Orca"
    import time
    now = time.monotonic()
    if _ASKED[1] is None or now - _ASKED[0] > ASK_EVERY_S:
        running = _running_images()
        _ASKED[1] = ("NVDA" if "nvda.exe" in running else "Narrator" if "narrator.exe" in running else
                     "NVDA" if _nvda_program() else "Narrator")
        _ASKED[0] = now
    return _ASKED[1]


def pad_name():
    """The built-in pad with this system's screen reader commands (on Windows the NVDA pad also drives Narrator:
    its cells are named commands, sent with the keys of the reader in use)."""
    return "Orca" if system.PLATFORM != "windows" else "NVDA"


def available():
    """The commands this system's screen reader has: [(command, its English name)]."""
    col = COLUMN[reader()]
    return [(c, COMMAND_NAMES[c]) for c, v in COMMANDS.items() if v[col] is not None]


def orca_settings(path=None):
    """(laptop keys?, the Orca key) from Orca's own settings file; its defaults without one."""
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    try:
        d = json.loads(Path(path or base / "orca" / "user-settings.conf").read_text())
        general = dict(d.get("general") or {})
        start = general.get("startingProfile") or ["", "default"]
        general.update((d.get("profiles") or {}).get(start[1]) or {})
        laptop = general.get("keyboardLayout") == 2
        keys = general.get("orcaModifierKeys") or (["Caps_Lock"] if laptop else ["Insert"])
        return laptop, next((ORCA_KEY[k] for k in keys if k in ORCA_KEY), "insert")
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        return False, "insert"


def nvda_settings(path=None):
    """(laptop keys?, the NVDA key) from NVDA's settings file; its defaults (desktop, Insert) without one."""
    try:
        text = Path(path or _nvda_file()).read_text(encoding="utf-8-sig")
    except OSError:
        return False, "insert"
    laptop = ini_get(text, ("keyboard",), "keyboardLayout") == "laptop"
    try:
        keys = int(ini_get(text, ("keyboard",), "NVDAModifierKeys") or 6)
    except ValueError:
        keys = 6
    return laptop, "insert" if keys & 6 else "capslock"     # (1: Caps Lock, 2: number pad Insert, 4: Insert)


def numlock_on(pattern="/sys/class/leds/*::numlock/brightness"):
    """Whether Num Lock is on (Linux: a keyboard's Num Lock light)."""
    for f in glob.glob(pattern):
        try:
            if Path(f).read_text().strip() not in ("", "0"):
                return True
        except OSError:
            continue
    return False


def presses(command, name=None, orca=None, numlock=None):
    """A command -> the key presses for it, [[codes], ...]; [] when this reader has none. name / orca / numlock:
    instead of this system's reader, the reader's settings (laptop layout?, its key) and the Num Lock light."""
    name = name or reader()
    entry = COMMANDS.get(command)
    if entry is None:
        return []
    if name == "Narrator":
        keys = entry[COLUMN[name]]
        keys = tuple(k.replace("*", "insert") for k in ((keys,) if isinstance(keys, str) else keys or ()))
    elif name == "NVDA":
        laptop, nvda_key = orca or nvda_settings()
        keys = NVDA_LAPTOP.get(command, entry[0]) if laptop else entry[0]
        keys = tuple(k.replace("*", nvda_key) for k in ((keys,) if isinstance(keys, str) else keys or ()))
    else:
        laptop, orca_key = orca or orca_settings()
        keys = entry[2 if laptop else 1]
        keys = tuple(k.replace("*", orca_key) for k in ((keys,) if isinstance(keys, str) else keys or ()))
    out = [parse(k) for k in ((keys,) if isinstance(keys, str) else keys or ())]
    if name == "Orca" and any("numpad" in k for k in keys) and (numlock_on() if numlock is None else numlock):
        out = [[NUMLOCK]] + out
    return out


def running():
    return system.screen_reader_running()


def installed():
    """Whether the screen reader can be started here (its program is there)."""
    return bool(_program())


def _program():
    import shutil
    if reader() == "Orca":
        return shutil.which("orca")
    if reader() == "Narrator":
        return NARRATOR if Path(NARRATOR).exists() else None
    return _nvda_program()


def _nvda_program():
    for base in ("ProgramFiles", "ProgramFiles(x86)"):
        p = Path(os.environ.get(base, "")) / "NVDA" / "nvda.exe"
        if os.environ.get(base) and p.exists():
            return str(p)
    return None


def start():
    """Start the screen reader, outside this app's network lock. -> None, or why not."""
    program = _program()
    if program is None:
        return "%s is not installed" % reader()
    if reader() in ("NVDA", "Narrator"):
        try:
            os.startfile(program)
        except OSError as e:
            return str(e)
        return None
    from . import launch
    return launch.run(program)


def stop():
    """End the screen reader. -> None, or why not."""
    import subprocess
    narrator = reader() == "Narrator"
    if narrator:
        cmd = ["taskkill", "/f", "/im", "narrator.exe"]       # (it ignores a polite request; nothing to save)
    elif reader() == "NVDA":
        cmd = [_program() or "nvda.exe", "--quit"]
    else:
        cmd = ["pkill", "-u", str(os.getuid()), "-x", "orca"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode != 0:
        return r.stderr.strip() or "it did not stop"
    others = {"nvda.exe", "narrator.exe"} & _running_images()
    if narrator and not others:                # (ended so, the reader leaves Windows' "a screen reader runs" flag on)
        import ctypes
        ctypes.windll.user32.SystemParametersInfoW(0x0047, 0, None, 2)       # SPI_SETSCREENREADER off, told to all
    _ASKED[1] = None
    return None


# -- Orca's voice --------------------------------------------------------------------------------------------------
# Orca speaks through Speech Dispatcher. A small file in the person's own module folder adds the app's voices there
# (speechmodule.py), and Orca's settings say which speech module it uses. eSpeak, Orca's default, stays the default.
OWN_VOICE = "unhindered"


def _data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def _module_file():
    return _data_home().parent / "libexec" / "speech-dispatcher-modules" / "sd_unhindered"


def voice_available():
    """Whether the screen reader can speak with the app's voices here: the reader (Orca: and Speech Dispatcher) and a
    voice are installed."""
    import shutil
    from .speech import installed as voices
    if reader() == "Narrator":
        return False                            # (it speaks with its own voices only: no add-on for ours yet)
    if reader() == "NVDA":
        return bool(_program()) and bool(voices())
    return bool(_program()) and bool(shutil.which("speech-dispatcher")) and bool(voices())


def _orca_file():
    return _data_home() / "orca" / "user-settings.conf"


def voice(path=None):
    """Who speaks for the screen reader, as its settings say: OWN_VOICE or "" (its own)."""
    if reader() == "NVDA" and path is None:
        try:
            text = _nvda_file().read_text(encoding="utf-8-sig")
        except OSError:
            return ""
        return OWN_VOICE if ini_get(text, ("speech",), "synth") == OWN_VOICE else ""
    try:
        d = json.loads(Path(path or _orca_file()).read_text())
        places = [d.get("general") or {}] + list((d.get("profiles") or {}).values())
        return OWN_VOICE if any((p.get("speechServerInfo") or ["", ""])[1] == OWN_VOICE for p in places) else ""
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        return ""


def _write_voice(which, path, before):
    """Orca's settings changed to a voice; what was there is kept in the file `before` and put back later."""
    d = json.loads(path.read_text())
    general = d.setdefault("general", {})
    places = {"general": general, **{"profile " + k: p for k, p in (d.get("profiles") or {}).items()}}
    if which == OWN_VOICE:
        if voice(path) != OWN_VOICE:
            before.parent.mkdir(parents=True, exist_ok=True)
            before.write_text(json.dumps({k: p["speechServerInfo"] for k, p in places.items()
                                          if "speechServerInfo" in p}))
        for k, p in places.items():
            if k == "general" or "speechServerInfo" in p:
                p["speechServerInfo"] = [OWN_VOICE, OWN_VOICE]
    else:
        try:
            old = json.loads(before.read_text())
        except (OSError, ValueError):
            old = {}
        for k, p in places.items():
            if (p.get("speechServerInfo") or ["", ""])[1] == OWN_VOICE:
                p["speechServerInfo"] = old.get(k)
        before.unlink(missing_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps(d, indent=4))
    os.replace(new, path)                       # (whole or not at all)


def _changed(change):
    """The screen reader ended (it writes its settings itself when it ends), change() done, the reader started again
    when it ran. Takes a few seconds: call it in a thread. -> None, or what went wrong."""
    import subprocess
    import time
    nvda = reader() == "NVDA"
    if not (_nvda_file() if nvda else _orca_file()).exists():
        return "%s has no settings yet: start it once first" % reader()
    on = running() or nvda and _nvda_runs()
    if on:
        error = stop()
        if error:
            return error
        mine = [] if nvda else ["-u", str(os.getuid()), "-x", "orca"]
        for _ in range(50):
            if not (_nvda_runs() if nvda else
                    subprocess.run(["pgrep", *mine], capture_output=True).returncode == 0):
                break
            time.sleep(0.1)
        else:                                   # (it does not always end when asked)
            if nvda:
                return "NVDA did not end"
            subprocess.run(["pkill", "-KILL", *mine], capture_output=True)
    error = None
    try:
        change()
    except (OSError, ValueError, TypeError, AttributeError) as e:
        error = str(e) or type(e).__name__
    back = start() if on else None              # (also after a failure: the person needs it)
    return error or back


def set_voice(which):
    """Let the screen reader speak with the app's voices (OWN_VOICE) or its own (""). -> None, or what went wrong (see
    _changed)."""
    if reader() == "NVDA":
        return _changed(lambda: _nvda_voice(which, _nvda_file(), system.config_dir() / "nvda-voice-before.json"))
    import shlex
    import subprocess

    def change():
        module = _module_file()
        if which == OWN_VOICE:
            module.parent.mkdir(parents=True, exist_ok=True)
            command = system.self_command("--speech-module") if system.FROZEN else \
                [sys.executable, "-m", "unhindered.speechmodule"]
            module.write_text("#!/bin/sh\n# Unhindered's voices for Speech Dispatcher (made by Unhindered: Visual aids, "
                              "Screen reader)\ncd %s && exec %s\n" % (shlex.quote(str(system.app_dir())),
                                                                    shlex.join(command)))
            module.chmod(0o755)
        else:
            module.unlink(missing_ok=True)
        _write_voice(which, _orca_file(), system.config_dir() / "orca-voice-before.json")
        # Speech Dispatcher looks for modules when it starts; whoever speaks next starts it again
        subprocess.run(["pkill", "-u", str(os.getuid()), "-x", "speech-dispatch"], capture_output=True)
    return _changed(change)


# -- Orca's settings -----------------------------------------------------------------------------------------------
# the ones people change most, with Orca's own names and values (its settings.py, version 46):
# (group, [(name, its default, English text, None = on / off or [(value, English text)], help)])
ORCA_OPTIONS = [
    ("Typing", [
        ("enableKeyEcho", True, "Say the keys I press", None, "off: nothing is said while you type; which keys: below"),
        ("enableAlphabeticKeys", True, "Letters", None, ""),
        ("enableNumericKeys", True, "Digits", None, ""),
        ("enablePunctuationKeys", True, "Punctuation", None, ""),
        ("enableSpace", True, "The space bar", None, ""),
        ("enableModifierKeys", True, "Shift, Ctrl and Alt", None, ""),
        ("enableFunctionKeys", True, "F1 to F12", None, ""),
        ("enableActionKeys", True, "Enter, Tab, Escape, Delete ...", None, ""),
        ("enableNavigationKeys", False, "Arrows, Home, End ...", None, ""),
        ("enableEchoByCharacter", False, "Say each letter as it appears", None, "also letters that were typed for you, "
         "by a pad or a word suggestion"),
        ("enableEchoByWord", False, "Say each finished word", None, ""),
        ("enableEchoBySentence", False, "Say each finished sentence", None, "")]),
    ("How much it says", [
        ("speechVerbosityLevel", 1, "Detail", [(0, "short: the name only, where that is enough"),
                                               (1, "full: also what kind of thing it is, and hints")], ""),
        ("verbalizePunctuationStyle", 1, "Punctuation while reading", [(3, "none"), (2, "some"), (1, "most"),
                                                                       (0, "all")], ""),
        ("messagesAreDetailed", True, "Long messages from Orca itself", None, ""),
        ("speakDescription", True, "Descriptions of buttons and fields", None, "the help texts of programs"),
        ("enableTutorialMessages", False, "Hints about how to use what is selected", None, ""),
        ("enableMnemonicSpeaking", False, "Shortcut letters of menus and buttons", None, ""),
        ("enablePositionSpeaking", False, "The place in a list (3 of 12)", None, ""),
        ("onlySpeakDisplayedText", False, "Only the text on the screen", None, "nothing about what kind of thing it "
         "is"),
        ("speakProgressBarUpdates", True, "Progress bars", None, "")]),
    ("Reading", [
        ("speakBlankLines", True, "Say \"blank\" on empty lines", None, ""),
        ("speakNumbersAsDigits", False, "Numbers digit by digit", None, "123 as one two three"),
        ("speakMultiCaseStringsAsWords", False, "Split joined words", None, "ReadThisLine as read this line"),
        ("speakMisspelledIndicator", True, "Say that a word is misspelled", None, ""),
        ("enableSpeechIndentation", False, "How far a line is indented", None, "for program code"),
        ("enablePauseBreaks", True, "Short pauses between the parts", None, ""),
        ("capitalizationStyle", "none", "Capital letters", [("none", "nothing special"), ("spell", "said"),
                                                            ("icon", "a sound")], ""),
        ("sayAllStyle", 1, "Reading everything goes per", [(1, "sentence"), (0, "line")], "")]),
    ("Mouse", [
        ("enableMouseReview", False, "Say what the pointer is on", None, ""),
        ("presentToolTips", False, "Say tooltips", None, "")]),
]


def orca_places(d):
    """The parts of Orca's settings that count: the general ones and, over them, those of its starting profile."""
    general = d.setdefault("general", {})
    start_profile = general.get("startingProfile") or ["", "default"]
    return general, (d.get("profiles") or {}).get(start_profile[1])


def orca_values(path=None):
    """What Orca's settings are now: {name: value}, for the names of ORCA_OPTIONS; None without a settings file."""
    try:
        general, profile = orca_places(json.loads(Path(path or _orca_file()).read_text()))
        have = {**general, **(profile or {})}
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        return None
    return {o[0]: have.get(o[0], o[1]) for _, options in ORCA_OPTIONS for o in options}


def _write_values(values, path):
    d = json.loads(path.read_text())
    general, profile = orca_places(d)
    general.update(values)
    if profile is not None:                     # (Orca keeps in a profile what differs from the general settings)
        profile.update({k: v for k, v in values.items() if k in profile})
    new = path.with_suffix(".new")
    new.write_text(json.dumps(d, indent=4))
    os.replace(new, path)


def set_orca_values(values):
    """Change Orca's settings {name: value}. -> None, or what went wrong (see _changed)."""
    return _changed(lambda: _write_values(values, _orca_file()))


# -- NVDA's settings -----------------------------------------------------------------------------------------------
# the ones people change most, with NVDA's own names ("section.name"; * = the speech synthesizer in use) and values
# (its configSpec.py, version 2026.2): (group, [(name, its default, English text, None = on / off or choices, help)])
NVDA_OPTIONS = [
    ("Typing", [
        ("keyboard.speakTypedCharacters", 1, "Say the letters I type", [(0, "never"), (1, "in text fields"),
                                                                         (2, "always")], ""),
        ("keyboard.speakTypedWords", 0, "Say each finished word", [(0, "never"), (1, "in text fields"),
                                                                   (2, "always")], ""),
        ("keyboard.speakCommandKeys", False, "Say shortcut keys I press", None, "Ctrl+C, Alt+Tab ..."),
        ("keyboard.speechInterruptForCharacters", True, "A key press stops the speech", None, ""),
        ("keyboard.alertForSpellingErrors", True, "A sound for a misspelled word", None, "")]),
    ("How much it says", [
        ("speech.*.rate", 50, "How fast it speaks", [(20, "slow"), (35, "a little slow"), (50, "normal"),
                                                     (65, "a little quick"), (80, "quick"), (100, "quickest")], ""),
        ("speech.symbolLevel", 100, "Punctuation while reading", [(0, "none"), (100, "some"), (200, "most"),
                                                                  (300, "all")], ""),
        ("speech.*.sayCapForCapitals", False, "Say \"cap\" before a capital letter", None, ""),
        ("speech.*.beepForCapitals", False, "A beep for a capital letter", None, ""),
        ("presentation.reportObjectDescriptions", True, "Descriptions of buttons and fields", None,
         "the help texts of programs"),
        ("presentation.reportObjectPositionInformation", True, "The place in a list (3 of 12)", None, ""),
        ("presentation.reportKeyboardShortcuts", True, "Shortcut keys of menus and buttons", None, ""),
        ("presentation.reportHelpBalloons", True, "Notifications", None, "")]),
    ("Mouse", [
        ("mouse.enableMouseTracking", True, "Say what the pointer is on", None, ""),
        ("mouse.mouseTextUnit", "paragraph", "Under the pointer it reads", [
            ("character", "a letter"), ("word", "a word"), ("line", "a line"), ("paragraph", "a paragraph")], ""),
        ("presentation.reportTooltips", False, "Say tooltips", None, "")]),
]
SYNTH = "oneCore"                               # what NVDA's "auto" speaks with on Windows 10 and later


def _nvda_file():
    return Path(os.environ.get("APPDATA", "")) / "nvda" / "nvda.ini"


def _nvda_runs():
    return _runs("nvda.exe")


def _running_images():
    """The program names running now, lower case (Windows)."""
    import subprocess
    try:
        r = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=5,
                           creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.split(",")[0].strip('"').lower() for line in r.stdout.splitlines() if line}


def _runs(image):
    """Whether a program of this name runs (Windows)."""
    import subprocess
    try:
        r = subprocess.run(["tasklist", "/fi", "imagename eq %s" % image, "/fo", "csv", "/nh"], capture_output=True,
                           text=True, timeout=5, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return False
    return image in r.stdout.lower()


HEADER = re.compile(r"^(\s*)(\[+)\s*(.*?)\s*\]+\s*$")
VALUE = re.compile(r"^\s*([^=\[#\s][^=]*?)\s*=\s*(.*?)\s*$")


def _blocks(lines):
    """[(section path, index of its header, index after its last line)] of a ConfigObj file ("[a]", "\t[[b]]")."""
    out, stack = [], []
    for i, line in enumerate(lines):
        m = HEADER.match(line)
        if not m:
            continue
        depth = len(m.group(2))
        while stack and stack[-1][0] >= depth:
            d, path, start = stack.pop()
            out.append((path, start, i))
        parent = stack[-1][1] if stack else ()
        stack.append((depth, parent + (m.group(3),), i))
    while stack:
        d, path, start = stack.pop()
        out.append((path, start, len(lines)))
    return out


def ini_get(text, section, key):
    """A value of a ConfigObj file (NVDA's settings), or None."""
    lines = text.splitlines()
    for path, start, end in _blocks(lines):
        if tuple(path) == tuple(section):
            for line in lines[start + 1:end]:
                if HEADER.match(line):
                    break                       # (a section's own values come before its subsections)
                m = VALUE.match(line)
                if m and m.group(1) == key:
                    return m.group(2).strip("\"'")
    return None


def ini_set(text, section, key, value):
    """The file with one value set (the section made when missing)."""
    lines = text.splitlines()
    blocks = {tuple(p): (s, e) for p, s, e in _blocks(lines)}
    section = tuple(section)
    for n in range(1, len(section) + 1):        # (the sections on the way, made when missing)
        part = section[:n]
        if part in blocks:
            continue
        at = blocks[section[:n - 1]][1] if n > 1 else len(lines)
        lines.insert(at, "\t" * (n - 1) + "[" * n + part[-1] + "]" * n)
        blocks = {tuple(p): (s, e) for p, s, e in _blocks(lines)}
    start, end = blocks[section]
    shown = ("True" if value else "False") if isinstance(value, bool) else str(value)
    indent = "\t" * len(section[:-1]) + ("\t" if len(section) else "")
    for i in range(start + 1, end):
        if HEADER.match(lines[i]):
            break
        m = VALUE.match(lines[i])
        if m and m.group(1) == key:
            lines[i] = indent + "%s = %s" % (key, shown)
            return "\n".join(lines) + "\n"
    lines.insert(start + 1, indent + "%s = %s" % (key, shown))
    return "\n".join(lines) + "\n"


def _nvda_place(name, text):
    """"speech.*.rate" -> (("speech", "oneCore"), "rate") for the synthesizer in use."""
    *section, key = name.split(".")
    if "*" in section:
        synth = ini_get(text, ("speech",), "synth") or "auto"
        section[section.index("*")] = SYNTH if synth == "auto" else synth
    return tuple(section), key


def nvda_values(path=None):
    """What NVDA's settings are now: {name: value} for the names of NVDA_OPTIONS; None without a settings file."""
    try:
        text = Path(path or _nvda_file()).read_text(encoding="utf-8-sig")
    except OSError:
        return None
    out = {}
    for _, options in NVDA_OPTIONS:
        for name, default, *_ in options:
            got = ini_get(text, *_nvda_place(name, text))
            try:
                out[name] = default if got is None else (got.lower() == "true") if isinstance(default, bool) else \
                    type(default)(got)
            except ValueError:
                out[name] = default
    return out


def write_nvda_values(values, path):
    text = path.read_text(encoding="utf-8-sig")
    for name, value in values.items():
        text = ini_set(text, *_nvda_place(name, text), value)
    new = path.with_suffix(".new")
    new.write_text(text, encoding="utf-8")
    os.replace(new, path)


def set_nvda_values(values):
    """Change NVDA's settings {name: value}. -> None, or what went wrong (see _changed)."""
    return _changed(lambda: write_nvda_values(values, _nvda_file()))


def options():
    """This system's reader's settings: (its OPTIONS list, now: {name: value} or None, set(values) -> error); None for
    Narrator (its settings are Windows' own: Win+Ctrl+N)."""
    if reader() == "Narrator":
        return None
    if reader() == "NVDA":
        return NVDA_OPTIONS, nvda_values(), set_nvda_values
    return ORCA_OPTIONS, orca_values(), set_orca_values


# -- NVDA's voice ---------------------------------------------------------------------------------------------------
# NVDA speaks through synthesizer drivers; an add-on in its own folder adds one with the app's voices
# (nvdadriver/unhindered.py, which starts speechmodule.py). NVDA's own choice (its "synth") is kept and put back.
ADDON_MANIFEST = """name = unhindered
summary = "Unhindered"
description = "Speaks with the voices of Unhindered and says its messages also while another program is in front (made by Unhindered: Visual aids, Screen reader)."
author = "Unhindered"
version = 1.1.0
minimumNVDAVersion = 2024.1.0
lastTestedNVDAVersion = 2026.4.0
"""                                             # (NVDA reads it as ConfigObj: a ' would open a quote)
MESSAGES_PLUGIN = "unhinderedmessages.py"


def _addon_folder(nvda_ini):
    return nvda_ini.parent / "addons" / "unhindered"


def addon_parts(folder):
    """(voice, messages): which parts of the add-on are in its folder now."""
    return (folder / "synthDrivers" / "unhindered.py").exists(), (folder / "globalPlugins" / MESSAGES_PLUGIN).exists()


def write_addon(folder, voice=True, messages=None):
    """The add-on with the parts wanted: voice = the driver, with the command that starts the app's voice program;
    messages = the plugin that says the app's messages while another program is in front (None: as it is now).
    Without either part the add-on is removed."""
    import shutil
    if messages is None:
        messages = addon_parts(folder)[1]
    if not (voice or messages):
        shutil.rmtree(folder, ignore_errors=True)
        return
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.ini").write_text(ADDON_MANIFEST, encoding="utf-8")
    here = Path(__file__).parent / "nvdadriver"
    if voice:
        if system.FROZEN:
            command = system.self_command("--speech-module")
        else:                                   # (the copy of Python the firewall rule names: ownpython.py)
            from . import ownpython
            command = [str(ownpython.path() if ownpython.path().exists() else sys.executable), "-m",
                       "unhindered.speechmodule"]
        from .speech import VOICES
        source = (here / "unhindered.py").read_text(encoding="utf-8")
        source = source.replace("\nLANGUAGES = []\n", "\nLANGUAGES = %r\n" % sorted(VOICES), 1)
        source = source.replace("\nCOMMAND = []\n", "\nCOMMAND = %r\n" % [str(c) for c in command], 1)
        source = source.replace('\nFOLDER = ""\n', "\nFOLDER = %r\n" % str(system.app_dir()), 1)
        (folder / "synthDrivers").mkdir(exist_ok=True)
        (folder / "synthDrivers" / "unhindered.py").write_text(source, encoding="utf-8")
    else:
        shutil.rmtree(folder / "synthDrivers", ignore_errors=True)
    if messages:
        (folder / "globalPlugins").mkdir(exist_ok=True)
        (folder / "globalPlugins" / MESSAGES_PLUGIN).write_text((here / MESSAGES_PLUGIN).read_text(encoding="utf-8"),
                                                                encoding="utf-8")
    else:
        shutil.rmtree(folder / "globalPlugins", ignore_errors=True)


def messages_said():
    """NVDA: whether it says the app's messages also while another program is in front (the add-on's plugin). None
    for other screen readers (Orca says them anyway)."""
    if reader() != "NVDA":
        return None
    return addon_parts(_addon_folder(_nvda_file()))[1]


def set_messages(on):
    """NVDA: add or remove the add-on's messages part (NVDA restarts: it loads add-ons when it starts). -> None, or
    what went wrong (see _changed)."""
    folder = _addon_folder(_nvda_file())
    return _changed(lambda: write_addon(folder, voice=addon_parts(folder)[0], messages=bool(on)))


def _nvda_voice(which, path, before):
    """NVDA's settings changed to a voice (the add-on written or removed); its own choice kept in `before`."""
    text = path.read_text(encoding="utf-8-sig")
    now = ini_get(text, ("speech",), "synth")
    if which == OWN_VOICE:
        write_addon(_addon_folder(path), voice=True)
        if now != OWN_VOICE:
            before.parent.mkdir(parents=True, exist_ok=True)
            before.write_text(json.dumps({"synth": now}))
        text = ini_set(text, ("speech",), "synth", OWN_VOICE)
    else:
        try:
            old = json.loads(before.read_text()).get("synth") or "auto"
        except (OSError, ValueError, AttributeError):
            old = "auto"
        if now == OWN_VOICE:
            text = ini_set(text, ("speech",), "synth", old)
        write_addon(_addon_folder(path), voice=False)     # (the messages part, if there, stays)
        before.unlink(missing_ok=True)
    new = path.with_suffix(".new")
    new.write_text(text, encoding="utf-8")
    os.replace(new, path)
