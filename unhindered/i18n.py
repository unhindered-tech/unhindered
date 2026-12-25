"""Languages. English is the source: tr("Some text") looks the text up in unhindered/lang/<code>.json
({"English text": "translation"}) and falls back to the English text when it is missing, so an incomplete language
file never breaks anything. Texts with numbers are translated as format strings before filling them in:
tr("%d frames") % n.

The language is the app setting "language": "auto" (the system's, from LANGUAGE/LANG), "en", "nl", ...; it is read
once at start (changing it needs a restart of the app).

`python -m unhindered.i18n` lists the texts of a language file that the code no longer uses and the texts the code
uses that the file lacks (texts passed to tr() and to the UI helpers that translate: label, card, slider, ...).
"""
import json
import os
from pathlib import Path

LANG_DIR = Path(__file__).with_name("lang")
NAMES = {"en": "English", "nl": "Nederlands"}     # languages offered (a file lang/<code>.json each, except English)
_table = {}
_code = "en"


def available():
    """[(code, name)] of the languages there are files for (and English)."""
    out = [("en", NAMES["en"])]
    for p in sorted(LANG_DIR.glob("*.json")):
        out.append((p.stem, NAMES.get(p.stem, p.stem)))
    return out


def system_language():
    """The system's language code (LANGUAGE, LC_ALL, LC_MESSAGES, LANG), e.g. "nl" for nl_NL.UTF-8."""
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "")
        if v and v not in ("C", "POSIX"):
            return v.split(":")[0].split("_")[0].split(".")[0].lower()
    return "en"


def load(setting="auto"):
    """Use this language from now on ("auto" = the system's). Unknown or broken files: English."""
    global _table, _code
    code = system_language() if setting in ("auto", "", None) else setting
    _code, _table = "en", {}
    path = LANG_DIR / ("%s.json" % code)
    if code != "en" and path.exists():
        try:
            table = json.loads(path.read_text(encoding="utf-8"))
            _table = {k: v for k, v in table.items() if isinstance(v, str) and v and not k.startswith("_")}
            _code = code
        except (OSError, ValueError):
            pass
    return _code


def current():
    return _code


def tr(text):
    """The text in the current language (English when there is no translation)."""
    if not text or not _table:
        return text
    return _table.get(text, text)


def _used_texts():
    """Texts the code translates, found by reading the source (ast): literal text arguments of tr() and of the UI
    helpers that translate (label, card, slider, check, combo and its choices, page titles), and the values of the
    name tables shown through tr() (gesture/action/mode names, face prompts, rule kinds)."""
    import ast
    helpers = {"tr": (0,), "label": (0,), "card": (0, 1), "Card": (0, 1), "slider": (3, 8), "check": (3, 4), "combo": (3, 5),
               "search_field": (1,), "number": (3, 7)}
    tables = {"NAMES", "ACTIONS", "MODE_NAMES", "SHORT_MODE", "MODE_CHOICES", "FACES", "RULE_KINDS", "TRAINING",
              "GAMES", "HELP", "SHORT", "SIDE_WORDS", "PACE_WORDS", "PILL", "COLS", "SETUP_ROWS", "SETUP_BUTTONS", "PAD_STATE",
              "SOUNDS", "TRAY", "TRY", "NO_FACE", "NO_FACE_BUTTONS", "TURN_CHOICES", "LEVEL_NAMES",
              "LIMITS", "EXTRA", "GAME_PARTS", "NVDA_NAMES", "ORCA_NAMES", "PARTS", "TEXT_HINTS", "FAMILIES", "WAY_NAMES", "MOMENT_WAYS", "PAGES", "HELP_CONTROL", "PACE_CHOICES", "HEAD_HELP", "CATEGORY_NAMES", "PURPOSES", "CATEGORY_HELP", "TRIGGER_CATEGORY_NAMES", "TRIGGER_HELP", "DIALOG_WORDS", "MARKER_WAYS", "SHOWN", "COMMAND_NAMES", "WAY_SHORT", "KEY_GROUP_NAMES", "SONG_NAMES", "PACE_NAMES", "SORTS", "QT_ROLES", "UNIT_NAMES", "WAY_UNIT", "EXPLORE_NAMES", "WEB_NAMES", "LIST_TITLES", "LEVEL_WORDS", "PART_NAMES", "MOVE_NAMES", "MOVE_SAID"}
    found = {}
    root = Path(__file__).parent

    def add(node, where, skip=("hold", "once")):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and len(sub.value) > 1 \
                    and any(ch.isalpha() for ch in sub.value) and sub.value not in skip:
                found.setdefault(sub.value, where)
    for py in sorted(root.rglob("*.py")):
        if py.name == "i18n.py":
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"))
        rel = str(py.relative_to(root.parent))
        for node in ast.walk(tree):
            names = {t.id for t in node.targets if isinstance(t, ast.Name)} if isinstance(node, ast.Assign) else set()
            if names & {"TYPING_LANGUAGES", "LANGUAGE_NAMES", "PAD_LANGUAGES", "CELL_LANGUAGES", "SPEECH_LANGUAGES",
                        "DICTATION_LANGUAGES", "OCR_ENGINES"}:
                for el in ast.walk(node.value):         # lists of (value, text), added together
                    if isinstance(el, ast.Tuple) and len(el.elts) == 2:
                        add(el.elts[1], "%s:%d" % (rel, node.lineno))
                continue
            if names & {"ORCA_OPTIONS", "NVDA_OPTIONS"}:  # (group, [(its name, default, text, choices, help)])
                for group in node.value.elts:
                    add(group.elts[0], "%s:%d" % (rel, node.lineno))
                    for option in group.elts[1].elts:
                        add(option.elts[2], "%s:%d" % (rel, option.lineno))
                        add(option.elts[4], "%s:%d" % (rel, option.lineno))
                        for choice in getattr(option.elts[3], "elts", ()):
                            add(choice.elts[1], "%s:%d" % (rel, option.lineno))
                continue
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in tables for t in node.targets):
                v = node.value
                if isinstance(v, ast.Dict):            # values only: the keys are internal names
                    for val in v.values:
                        add(val.elts[0] if isinstance(val, ast.Tuple) else val, "%s:%d" % (rel, node.lineno))
                elif isinstance(v, (ast.List, ast.Tuple)):      # [(key, title, text), ...]: all but the key
                    for el in v.elts:
                        for part in (el.elts[1:] if isinstance(el, ast.Tuple) else [el]):
                            add(part, "%s:%d" % (rel, node.lineno))
                continue
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if name == "__init__":
                idx = (0, 1)                            # super().__init__(title, help) of a page
            else:
                idx = helpers.get(name)
            if idx is None:
                continue
            for i in idx:
                if i < len(node.args):
                    arg = node.args[i]
                    if isinstance(arg, ast.BinOp):      # "text %s" % x: the format string
                        arg = arg.left
                    if isinstance(arg, (ast.Constant, ast.IfExp)):
                        add(arg, "%s:%d" % (rel, node.lineno))
            if name == "combo" and len(node.args) > 4 and isinstance(node.args[4], (ast.List, ast.BinOp)):
                lst = node.args[4] if isinstance(node.args[4], ast.List) else node.args[4].left
                for el in getattr(lst, "elts", []):
                    if isinstance(el, ast.Tuple) and len(el.elts) == 2:
                        add(el.elts[1], "%s:%d" % (rel, node.lineno))
    return found


# internal names the extraction picks up but that are never shown as text
NOT_TEXT = {"Fingers_%d", "%d finger%s", "pong", "pong-side", "bricks", "pop"}
# shown, but built in a loop or table the extraction cannot see (kept in the language files)
DYNAMIC = {"old or slow: a small picture, 15 frames a second", "fast: a big picture (1280x720)", "feet (body pose: hips, knees, ankles, heels, toes)", "Dutch, uncontracted", "English (UEB), uncontracted", "English (UEB), contracted", "as the camera gives it", "upside down (flipped)", "mirrored left-right", "turned around (180°)", "New profile…", "hands and face", "strict", "loose", "Look at the dot (a quick correction after moving a camera).", "off", "light", "steady", "medium", "strong", "learning", "stands in", "Hands (gestures and camera mouse from this camera)",
           "The face from another angle (the eye test uses its eyes too)",
           "both hands", "only the left hand", "only the right hand", "left", "right", "top", "bottom", "Keep your head still and your eyes on the dot: smile (with your eyes too) and relax again, a few times.",
           "Smile, keep your eyes on the dot and move your head a little.", "smile",
           "Keep your head still and your eyes on the dot: raise your eyebrows and lower them again, a few times.",
           "Keep your head still and your eyes on the dot: frown and relax again, a few times.", "Sunglasses", "Cat", "Clown", "Pirate", "Party hat", "Neon mesh", "normal", "eyebrows raised", "frown", "right", "left",
           "Keep your eyes on the dot and move your head a little.",
           "Raise your eyebrows, keep your eyes on the dot and move your head a little.",
           "Frown, keep your eyes on the dot and move your head a little.",
           "Look past the edge of the screen, a hand's width beyond the arrow, and move your head a little.",
           "Keep your head still and look at the dot.",
           "Keep your eyes on the dot and move your head a little: turn, nod, tilt, slowly.",
           "Keep your eyes on the dot and move your head more: further left, right, up, down.",
           "Read a part of the screen", "Copy text from a part of the screen", "alone", "then", "together with", "the camera picture (a normal webcam)", "a black background: only what is drawn below", "too short", "too long", "Search gestures…", "dark", "dim", "too bright", "little detail", "low detail", "very small in the picture",
           "small in the picture", "Left eye", "Right eye", "Eyebrows", "Mouth", "Rest of the face",
           " (left hand)", " (right hand)", "absolute: camera view = screen", "relative: like a touchpad", "Margin left",
           "Margin right", "Margin top", "Margin bottom", "once",
           "Nothing yet: add one below.", "Show", "left", "right", "up", "down",
           "steady: fewer accidental letters", "quick: letters in fast succession", "in the app's language",
           "accurate (Whisper small)", "lighter, for slower computers (Whisper base)", 
           "strict: fewer wrong words, you repeat more often", "normal", "loose: you repeat less, more wrong words",
           "Head movement", "Steadiness", "Stay on a cell", "Key", "Text", "Command", "other",
           "One eyebrow up: left", "One eyebrow up: right", "O mouth", "Lower lip up (pout)", "Jaw to the left",
           "Jaw to the right", "Wide eyes", "Half smile: left", "Half smile: right", "Squint", "Both eyes closed",
           "Lips pressed", "Lips in", "Nose wrinkle", "Jaw forward", "Puffed cheeks (MediaPipe)",
           "Puffed cheeks (face points)", "Nod (yes)", "Shake (no)", "Eyes far left", "Eyes far right", "Eyes far up",
           "Eyes far down", "Upper teeth showing", "Mouth corners down", "Grimace (mouth stretched)", "Head flick: left",
           "Head flick: right", "Head flick: up", "Head flick: down",
           "Give feedback", "Donate", "Donate on Ko-fi", "Offer hardware", "Feedback and suggestions", "Old hardware",
           "Code, reviews, testing and translations", "Open the code on GitHub", "Something does not work", "Report it on GitHub, where others can see it too and add what they found. Make a report on the General page first (Make a report…): it says which computer, camera and versions, without your name or anything you typed; add it if you like.", "Report a problem", "News, the latest version and how Unhindered came to be.", "Open the website",
           "Input", "Output", "Test & train", "Reading & writing", "Left hand: %s", "Right hand: %s", "Yes", "No", "Skip this step", "Make a sound.",
           "Make sounds (words, a tongue click, a hum…)", "Sound detection (words and noises)",
           "Left hand: show it to the camera and make shapes",
           "Right hand: show it to the camera and make shapes",
           "Head: turn left and right",
           "Head: look up and down",
           "Eyebrows: raise them",
           "Mouth: smile, kiss, move it sideways",
           "Eyes: wink one eye",
           "Show your LEFT hand to the camera, open.",
           "Show your RIGHT hand to the camera, open.",
           "Turn your head left and right, as far as is comfortable.",
           "Look up and down with your head, as far as is comfortable.",
           "Raise your eyebrows.",
           "Smile, or make a kiss.",
           "Wink one eye (left or right).",
           "Head moves the pointer",
           "Face expressions",
           "Hand gestures (camera mouse, scrolling, combinations)",
           "Keyboards & phrases (pads)",
           "Printed markers (held up as triggers, or pointing)",
           "Pads (keyboard, numbers, programs)",
           "Magnifier, dwell click, colour filter",
           "Reading support (read aloud)",
           "Minigames",
           "Training recordings",
           "not tested yet",
           "yes",
           "partly",
           "no",
           "Left",
           "Right",
           "left / right",
           "both ways",
           "up / down",
           "grabs %.2f s after you start",
           "(quick: %.2f s)",
           "dips a minute: still %s, moving %s",
           "lets go %.2f s after you relax",
           "barely reaches its line (%.2f vs %.2f)",
           "Speed (relative)",
           "Steadiness",
           "1 = hand across the zone / head across your calibrated range = pointer across the screen; lower = like a lower mouse DPI",
           "extra smoothing: lower = steadier, a little more lag. 0 = the normal smoothing",
           "share of the camera view left out (hands)",
           "Margin left",
           "Margin right",
           "Margin top",
           "Margin bottom",
           "What is in the file: per camera frame the positions of 478 dots on your face, scores for your expressions (like how far the mouth is open), your head angles, and which cue was shown. Also your answers about how you sat and your head calibration.",
           "How it is used: shared recordings are studied with the help of AI tools such as Claude Code, with training on your data switched off. The AI provider keeps what it was shown for 30 days by default, then deletes it.",
           "What is NOT in it: no pictures or video of you, no sound, no name, no settings of your own and no notes. The app sends nothing: you decide who gets the file.",
           "The dots still describe the shape of your face and how it moves, so treat the file as personal data and share it only with someone you trust.",
           "Write code, review it, test the app on your own computer and camera and report what breaks, or translate it into your language. Unhindered is free software (GPL-3): the source code is on GitHub, under unhindered.tech.",
           "What works, what doesn't, what you miss: every remark helps. Feel free to reach out, but I am not great at writing back: I will try, just don't expect an answer within a week.",
           "Money goes into hardware to develop and test with (webcams, older and newer computers) and into the time to build it.",
           "Old webcams, laptops and computers lying around are useful for testing (a 64-bit computer that runs Windows 10 or Linux, any webcam). They are securely wiped, used to test the app, and afterwards donated to hospitals, schools or other projects that try to improve the world. It is never sold, unless you explicitly allow it: then the money goes to Unhindered as a donation.",
           "how far you turn your head to cross the whole pad: 1 = your calibrated range (like the screen); more = bigger movements, easier to aim; less = small movements",
           "smooths a shaky head: the cell follows your head over about this time (0 = at once)",
           "how far past a cell's border you must go before the next cell is picked (share of a cell)",
           "A key or combination, e.g. enter, ctrl+c, alt+tab, super:", "The text to type:",
           "Say aloud", "The words to say aloud:", "Import a board…",
           "A command line (no shell), e.g. xdg-open https://example.org:"} | set(['An option is: one character (a; held: A), a key or combination (backspace, enter, ctrl+c), text:Some text, say:Words to say aloud, pad:Name (switch to that pad) or close. Empty = nothing. Different things per hold time: separate them with | (a|A|1 = short a, held A, held longest 1).', 'Bind: eyebrows twice opens it', 'Copy', 'Copy pad', 'Delete', 'New', 'New pad', 'Reset to built-in'])


def _check(code):
    """Print what lang/<code>.json lacks and what it has that the code does not use."""
    table = json.loads((LANG_DIR / ("%s.json" % code)).read_text(encoding="utf-8"))
    used = _used_texts()
    missing = [t for t in used if t not in table and t not in NOT_TEXT]
    unused = [t for t in table if t not in used and not t.startswith("_") and t not in DYNAMIC]
    import re
    spec = lambda t: re.findall(r"%[-+ #0-9.]*[sdfr]", t)       # the blanks, in order (filled in that order)
    wrong = [t for t, v in table.items() if not t.startswith("_") and spec(t) != spec(v)]
    print("%s: %d texts translated, %d used by the code, %d missing, %d not (or no longer) found in the code, "
          "%d with different blanks (%%s, %%d ...)" % (code, len(table), len(used), len(missing), len(unused), len(wrong)))
    for t in wrong:
        print("  BLANKS   %s  ->  %s" % (t[:60], table[t][:60]))
    for t in missing:
        print("  missing  %-30s %s" % (used[t], t[:90]))
    for t in unused:
        print("  unused?  %s" % t[:90])


if __name__ == "__main__":
    import sys
    for code in sys.argv[1:] or [p.stem for p in LANG_DIR.glob("*.json")]:
        _check(code)
