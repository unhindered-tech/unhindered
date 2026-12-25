"""Gesture pads: a gesture dashboard laid out like an old phone keypad (abc def ghi ...), usable as a general macro
pad; several pads can be added, each with its own settings, and the keyboard is just a built-in default one.

A pad is a grid of cells; each cell has up to MAX_OPTIONS options (as many as the pad has option gestures). While a pad is open (binding action "pad", e.g. raise
your eyebrows twice), your head direction picks the cell (through your calibration, like the pointer in desktop
mode: looking left-up = the top-left cell) and one of four gestures picks the option (default: left wink = 1,
raise eyebrows = 2, right wink = 3, kiss = 4). A short gesture does the option when you let go; held longer it
does what the hold times say: "holds" [0.8] = held 0.8 s does the alternate at once (capital for a letter, when
auto_capital); [0.5, 1.0] = three choices by how long you hold, chosen when you let go (or at once at the last).
An option can list its choices itself: "a|A|á" (short | held | held longest). An open pad overrules everything else: the
pointer holds still and no other binding acts (engine.py).

Options (strings): one character ("a": types it; held: "A"); a key name or combination as in keynames
("backspace", "enter", "ctrl+c"; prefix "key:" to force it: "key:a"); "text:Hello there" (types the text); "say:Thank you" (says it aloud: "say" pads for
people who cannot speak);
"pad:Numbers" (switches to that pad); "close" (closes the pad); "word:1".."word:8" (types the rest of that word
suggestion and a space: word prediction, predict.py; the pad setting "predict" picks the language); and any other
binding action as "do:<action>:<keys>" (actions.py: a click, a controller button, read aloud, a macro …). Pads are stored for all profiles in
~/.config/unhindered/pads.json; the built-in ones (BUILTIN) are there until you change them.
"""
import json
import re
import string

from .config import DIR
from .gesturenames import repeat_of
from .i18n import tr
from .keynames import CODES, MODIFIERS, nice, parse

PATH = DIR / "pads.json"
SELECT = ["Wink_Left", "Brows_Up", "Wink_Right", "Kiss"]
HOLD_S = 0.8                    # held this long: the alternate (capital)
DOUBLE_WAIT_S = 0.7             # a gesture whose double is bound acts this long after a short press (no 2nd one)
ON_FRAMES, OFF_FRAMES = 3, 3     # pad options: seen in 3 frames in a row = pressed, gone 3 frames = let go. Presses
#   by themselves in 34 min of recorded normal use: 2 frames 0.57/min, 3 frames 0.48,
#   4 frames 0.42, the old confirmed state (0.25 s) 0.24
STICKY = 0.25                   # share of a cell the head must go past the border before another cell is picked
MAX_OPTIONS = 8                 # options per cell (= option gestures per pad)
LOOK_BACK_S = 0.15              # the cell is the one looked at this long before the gesture counted: it counts
                                # ON_FRAMES (~0.1 s) after it starts, and making it moves the head a little. Was 0.3
                                # while presses waited for the confirmed state (0.25 s): same moment, ~0.05 s before
# pace: the guards above suit some people but slow down rapid typing. steady = the guards above; quick = a press
# after 2 frames, let go after 1 frame and at the threshold itself (no let-go margin), less sticky cells, and no
# waiting for a possible double (if the double comes, the letter just typed is erased again)
SCANS = ("", "rows", "moves")   # how a cell is picked: by the head, by switch scanning (rows, then cells), or by
                                # gestures you choose that move between rows and columns (pad key "moves")
MOVE_STEPS = ("row_next", "row_prev", "col_next", "col_prev")
MOVE_KEYS = MOVE_STEPS + tuple("row_%d" % n for n in range(1, 11)) + tuple("col_%d" % n for n in range(1, 11))
# (a move: the next / previous row or column, round at the ends; row_N / col_N go straight to that row or column)
SCALE_MIN, SCALE_MAX = 0.6, 3.0     # a pad's size: x the normal cells and letters
OPACITY_MIN = 0.3               # a pad's least opacity (see-through: the text under it shows)
SCAN_S, SCAN_MIN_S, SCAN_MAX_S = 1.2, 0.4, 5.0     # scanning: how long each row / cell stays lit (s)
SCAN_ROUNDS = 2                 # scanning a row's cells this many times without a pick: back to the rows
PACES = {"steady": dict(on=ON_FRAMES, off=OFF_FRAMES, sticky=STICKY, look_back=LOOK_BACK_S, wait_double=True),
         "quick": dict(on=2, off=1, sticky=0.1, look_back=0.1, wait_double=False)}


def _cell(label, *options):
    return {"label": label, "options": list(options)}


def word_cell(label="words", n=4, first=1, span=(3, 1), lang="", size=0):
    """A cell showing word suggestions: n of them, from the `first`-th on (several cells can share the list)."""
    return {"label": label, "options": [], "kind": "words", "words": n, "from": first, "lang": lang, "size": size,
            "span": list(span)}


MAX_SIDE = 10                   # columns and rows of a pad, at most
KINDS = ("", "typed", "words")  # a cell: its options, the text typed on this pad so far (a preview line), or word
                                # suggestions (cell keys words = how many, from = the first one shown, lang, size)
WORDS_MAX = 8                   # suggestions in one cell, at most
WORD_LANGS = ("", "auto", "nl", "en", "both")   # a word cell's language: "" = the pad's (else the app's), "auto" =
                                # the one typed, "both" = Dutch and English together
TYPED_KEEP = 80                 # characters of the typed text kept for the preview


def layout(pad):
    """Where each cell sits: [(row, col, rows, cols)] in the cells' order, placed like a table: each cell in the
    first free place (row by row) where its span fits; None for a cell that does not fit. Also the grid of places
    -> the cell covering it (None: uncovered)."""
    cols, rows = pad["cols"], pad["rows"]
    grid = [[None] * cols for _ in range(rows)]
    out = []
    for i, cell in enumerate(pad["cells"]):
        cs, rs = span_of(cell)
        cs, rs = min(cs, cols), min(rs, rows)
        spot = None
        for r in range(rows):
            for c in range(cols):
                if grid[r][c] is None and c + cs <= cols and r + rs <= rows and all(
                        grid[rr][cc] is None for rr in range(r, r + rs) for cc in range(c, c + cs)):
                    spot = (r, c)
                    break
            if spot:
                break
        if spot is None:
            out.append(None)
            continue
        r, c = spot
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                grid[rr][cc] = i
        out.append((r, c, rs, cs))
    return out, grid


def span_of(cell):
    """(columns, rows) a cell covers."""
    sp = cell.get("span") or [1, 1]
    return max(1, int(sp[0])), max(1, int(sp[1]))


def placed(pad):
    """[(row, col, rows, cols, cell)] of the cells that fit."""
    where, _ = layout(pad)
    return [w + (c,) for w, c in zip(where, pad["cells"]) if w is not None]


def from_places(cols, rows, places):
    """Cells in reading order from [(row, col, rows, cols, cell)] (top-left corners), spans cut to the grid, places no
    cell covers filled with empty cells: what layout() gives back is where each one was."""
    cover, starts = {}, {}
    for r, c, rs, cs, cell in sorted(places, key=lambda x: (x[0], x[1])):
        if r >= rows or c >= cols or (r, c) in cover:
            continue
        cs, rs = min(cs, cols - c), min(rs, rows - r)
        while cs > 1 and any((rr, cc) in cover for rr in range(r, r + rs) for cc in range(c, c + cs)):
            cs -= 1
        while rs > 1 and any((rr, cc) in cover for rr in range(r, r + rs) for cc in range(c, c + cs)):
            rs -= 1
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                cover[(rr, cc)] = True
        starts[(r, c)] = dict(cell, span=[cs, rs]) if (cs, rs) != (1, 1) else {k: v for k, v in cell.items()
                                                                              if k != "span"}
    cells = []
    for r in range(rows):
        for c in range(cols):
            if (r, c) in starts:
                cells.append(starts[(r, c)])
            elif (r, c) not in cover:
                cells.append(_cell(""))
    return cells


def resize(pad, cols, rows):
    """Another number of columns / rows: every cell stays where it was (cut off at the new edge)."""
    pad["cells"] = from_places(cols, rows, placed(pad))
    pad["cols"], pad["rows"] = cols, rows


def insert_row(pad, at):
    """A new empty row before row `at` (0 = at the top); cells from there move down, cells across it grow."""
    if pad["rows"] >= MAX_SIDE:
        return
    moved = [(r + 1 if r >= at else r, c, rs + 1 if r < at < r + rs else rs, cs, cell)
             for r, c, rs, cs, cell in placed(pad)]
    pad["cells"] = from_places(pad["cols"], pad["rows"] + 1, moved)
    pad["rows"] += 1


def insert_col(pad, at):
    """A new empty column before column `at`; cells from there move right, cells across it grow."""
    if pad["cols"] >= MAX_SIDE:
        return
    moved = [(r, c + 1 if c >= at else c, rs, cs + 1 if c < at < c + cs else cs, cell)
             for r, c, rs, cs, cell in placed(pad)]
    pad["cells"] = from_places(pad["cols"] + 1, pad["rows"], moved)
    pad["cols"] += 1


def is_empty(cell):
    """Nothing in it: no label, no option, no special kind."""
    return not cell.get("label") and not any(cell.get("options") or ()) and not cell.get("kind")


def in_the_way(pad, i, cols, rows):
    """The cells (indexes) that are not empty and that cell i would cover at cols x rows: it may only grow over
    empty cells (a cell with something in it is never taken out by another one growing)."""
    where, _ = layout(pad)
    if not 0 <= i < len(where) or where[i] is None:
        return []
    r, c = where[i][:2]
    out = []
    for k, (w, cell) in enumerate(zip(where, pad["cells"])):
        if k == i or w is None:
            continue
        rr, cc, rs, cs = w
        if rr < r + rows and r < rr + rs and cc < c + cols and c < cc + cs and not is_empty(cell):
            out.append(k)
    return out


def set_span(pad, i, cols, rows):
    """Cell i covers cols x rows places from where it is, as far as the grid allows and only over empty cells (those
    are taken out; their places come back empty when it shrinks again). -> the cells in the way ([] = done)."""
    where, _ = layout(pad)
    if not 0 <= i < len(where) or where[i] is None:
        return []
    r, c = where[i][:2]
    cols, rows = max(1, min(cols, pad["cols"] - c)), max(1, min(rows, pad["rows"] - r))
    blocked = in_the_way(pad, i, cols, rows)
    if blocked:
        return blocked
    keep = [(rr, cc, rs, cs, cell) for k, (w, cell) in enumerate(zip(where, pad["cells"])) if w is not None and k != i
            for rr, cc, rs, cs in [w] if not (r <= rr < r + rows and c <= cc < c + cols)]
    keep = [k for k in keep if not (k[0] < r + rows and r < k[0] + k[2] and k[1] < c + cols and c < k[1] + k[3])]
    pad["cells"] = from_places(pad["cols"], pad["rows"], keep + [(r, c, rows, cols, pad["cells"][i])])
    return []


def _named(names, keys):
    """A cell whose options carry a readable name each (names[0] is the cell's title): the overlay lists them as
    "1 Say all", "2 Stop speech" … instead of the key combinations they press."""
    return {"label": names[0], "options": list(keys), "names": list(names[1:])}


# screen readers' own commands (screenreader.py), for people who use one and cannot use a keyboard
def _reader(*commands):
    return tuple(c if c in ("close", "") else "do:screen_reader:" + c for c in commands)


NVDA_KEYS = (_reader("say_all", "stop", "line", "where"), _reader("title", "status", "elements", "settings"),
             _reader("next_heading", "previous_heading", "next_link", "next_field"),
             ("tab", "shift+tab", "enter", "esc"), ("up", "down", "left", "right"),
             _reader("browse", "pause", "start", "close"))
NVDA_NAMES = (["Reading", "Say all", "Stop speech", "Read this line", "Read the focus"],
              ["Information", "Read the title", "Read the status bar", "List of elements", "NVDA menu"],
              ["Jump in a page", "Next heading", "Previous heading", "Next link", "Next form field"],
              ["Move", "Next (Tab)", "Back (Shift+Tab)", "Enter", "Escape"],
              ["Arrows", "Up", "Down", "Left", "Right"],
              ["Modes", "Browse / focus mode", "Pause speech", "Start / stop NVDA", "Close this pad"])
ORCA_KEYS = (_reader("say_all", "stop", "line", "where"),
             _reader("next_heading", "previous_heading", "next_link", "next_field"),
             ("tab", "shift+tab", "enter", "esc"), ("up", "down", "left", "right"),
             _reader("start", "title", "quick", "settings"), ("close",))
ORCA_NAMES = (["Reading", "Say all", "Stop speech", "Read this line", "Where am I"],
              ["Jump in a page", "Next heading", "Previous heading", "Next link", "Next form field"],
              ["Move", "Next (Tab)", "Back (Shift+Tab)", "Enter", "Escape"],
              ["Arrows", "Up", "Down", "Left", "Right"],
              ["Orca", "Start / stop Orca", "Read the title", "Quick navigation on / off", "Orca settings"],
              ["Close", "Close this pad"])
# Unhindered's own screen reader: exploring the window in front and reading where you type (explore.py, read_unit)
def _do(action, *keys):
    return tuple("do:%s:%s" % (action, k) for k in keys)


EXPLORE_KEYS = (_do("explore", "next", "previous", "child", "parent"),
                _do("explore", "activate", "focus", "pointer", "here"),
                _do("read_unit", "this line", "next line", "previous line", "this sentence"),
                _do("read_unit", "next word", "previous word", "next character", "previous character"),
                _do("read_unit", "next sentence", "previous sentence", "next paragraph", "previous paragraph"),
                ("do:explore:read on", "do:stop_reading:", "pad:Web page", "close"))
EXPLORE_NAMES = (["Move", "Next", "Previous", "Into it", "Out of it"],
                 ["Act", "Press it", "Give it the keyboard", "Pointer on it", "Back to the keyboard"],
                 ["Lines", "This line", "Next line", "Previous line", "This sentence"],
                 ["Words", "Next word", "Previous word", "Next letter", "Previous letter"],
                 ["Sentences", "Next sentence", "Previous sentence", "Next paragraph", "Previous paragraph"],
                 ["More", "Read on from here", "Stop reading", "The Web page pad", "Close this pad"])

WEB_KEYS = (_do("explore", "next heading", "previous heading", "next link", "previous link"),
            _do("explore", "next field", "previous field", "next button", "previous button"),
            _do("explore", "next list", "previous list", "next table", "previous table"),
            _do("explore", "next", "previous", "child", "parent"),
            _do("explore", "activate", "focus", "pointer", "here"),
            ("do:explore:read on", "do:stop_reading:", "pad:Explore", "close"),
            _do("explore", "list heading", "list link", "list field", "list button"),
            _do("explore", "list list", "list table", "first", "here"),
            _do("explore", "cell right", "cell left", "cell below", "cell above"))
WEB_NAMES = (["Headings & links", "Next heading", "Previous heading", "Next link", "Previous link"],
             ["Form", "Next form field", "Previous form field", "Next button", "Previous button"],
             ["Lists & tables", "Next list", "Previous list", "Next table", "Previous table"],
             EXPLORE_NAMES[0], EXPLORE_NAMES[1],
             ["Reading", "Read on from here", "Stop reading", "The Explore pad", "Close this pad"],
             ["Pick from a list", "Headings", "Links", "Form fields", "Buttons"],
             ["More lists", "Lists", "Tables", "The page's first thing", "Back to the keyboard"],
             ["In a table", "Cell to the right", "Cell to the left", "Cell below", "Cell above"])


# the cells of these pads before the commands had names (key combinations): a saved copy gets the new cell
_OLD_READER = {
    "NVDA": {("insert+down", "ctrl", "insert+up", "insert+tab"): 0, ("insert+t", "insert+end", "insert+f7", "insert+n"): 1,
             ("h", "shift+h", "k", "f"): 2, ("insert+space", "shift", "close"): 5},
    "Orca": {("kpplus", "kp8", "kpenter", "insert+kpenter"): 0, ("h", "shift+h", "k", "f"): 1,
             ("insert+space", "insert+z"): 4}}


def _renew(p):
    """A saved NVDA / Orca pad: its cells that still hold the first version's key combinations -> the named
    commands (cells the person changed stay)."""
    old, keys, names = _OLD_READER.get(p["name"]), {"NVDA": NVDA_KEYS, "Orca": ORCA_KEYS}, {"NVDA": NVDA_NAMES,
                                                                                               "Orca": ORCA_NAMES}
    for cell in p["cells"] if old else []:
        i = old.get(tuple(o for o in cell["options"] if isinstance(o, str)))
        if i is not None:
            cell["options"], cell["names"] = list(keys[p["name"]][i]), list(names[p["name"]][i][1:])
    return p


BUILTIN = {
    "Keyboard": {"name": "Keyboard", "cols": 3, "rows": 7, "select": list(SELECT), "hold_s": HOLD_S, "cells": [
        dict(_cell("typed"), kind="typed", span=[3, 1]),         # (what was typed: the pad may cover the text)
        _cell("abc", "a", "b", "c"), _cell("def", "d", "e", "f"), _cell("ghi", "g", "h", "i"),
        _cell("jkl", "j", "k", "l"), _cell("mno", "m", "n", "o"), _cell("pqrs", "p", "q", "r", "s"),
        _cell("tuv", "t", "u", "v"), _cell("wxyz", "w", "x", "y", "z"), _cell(".,?!", ".", ",", "?", "!"),
        _cell("␣ ⌫ ⏎", "space", "backspace", "enter", "close"), _cell("'-:@", "'", "-", ":", "@"),
        _cell("123", "pad:Numbers"),
        word_cell("words", 3, 1, (3, 1)),                         # (a whole row: one word per column, readable)
        word_cell("more words", 2, 4, (2, 1)),
        _cell("⌫ word", "ctrl+backspace")]},
    "NVDA": {"name": "NVDA", "cols": 3, "rows": 2, "select": list(SELECT), "hold_s": HOLD_S,
             "cells": [_named(n, k) for n, k in zip(NVDA_NAMES, NVDA_KEYS)]},
    "Orca": {"name": "Orca", "cols": 3, "rows": 2, "select": list(SELECT), "hold_s": HOLD_S,
             "cells": [_named(n, k) for n, k in zip(ORCA_NAMES, ORCA_KEYS)]},
    "Explore": {"name": "Explore", "cols": 3, "rows": 2, "select": list(SELECT), "hold_s": HOLD_S,
                "cells": [_named(n, k) for n, k in zip(EXPLORE_NAMES, EXPLORE_KEYS)]},
    "Web page": {"name": "Web page", "cols": 3, "rows": 3, "select": list(SELECT), "hold_s": HOLD_S,
                 "cells": [_named(n, k) for n, k in zip(WEB_NAMES, WEB_KEYS)]},
    "Numbers": {"name": "Numbers", "cols": 3, "rows": 2, "select": list(SELECT), "hold_s": HOLD_S, "cells": [
        _cell("1234", "1", "2", "3", "4"), _cell("5678", "5", "6", "7", "8"), _cell("90.,", "9", "0", ".", ","),
        _cell("+-*/", "+", "-", "*", "/"), _cell("␣ ⌫ ⏎", "space", "backspace", "enter", "close"),
        _cell("abc", "pad:Keyboard")]},
}

# US layout (setxkbmap: us): characters that need shift, and the key that makes them
SHIFTED = dict(zip('!@#$%^&*()_+{}|:"<>?~', "1234567890-=[]\\;',./`"))
PLAIN = {"-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace", "\\": "backslash", ";": "semicolon",
         "'": "apostrophe", ",": "comma", ".": "dot", "/": "slash", "`": "grave", " ": "space"}
SHIFT = CODES["shift"]


def char_codes(ch):
    """A character -> the key codes that type it (shift first when needed), or None if it cannot be typed."""
    if ch in string.ascii_lowercase or ch in string.digits:
        return [CODES[ch]]
    if ch in string.ascii_uppercase:
        return [SHIFT, CODES[ch.lower()]]
    if ch in PLAIN:
        return [CODES[PLAIN[ch]]]
    if ch in SHIFTED:
        base = SHIFTED[ch]
        return [SHIFT, CODES[PLAIN.get(base, base)]]
    if ch == "\n":
        return [CODES["enter"]]
    return None


def offered(all_pads, keep=None):
    """The pads to choose from: the pad for the other system's screen readers (NVDA / Narrator are Windows programs,
    Orca a Linux one) only when it was changed, or is the one chosen already (keep)."""
    from .screenreader import pad_name
    other = "Orca" if pad_name() == "NVDA" else "NVDA"
    return [n for n, p in all_pads.items() if n != other or n == keep or p != clean(BUILTIN[other])]


def option_gestures():
    """The gestures an option can have: every single gesture a binding can (face, head, hands, recorded sounds and
    words, printed markers), except the ones that are on for one picture only (a dwell, a marker turned a step)."""
    from .bindings import MOMENTS, TRIGGERS
    from .voice import SAY, command_names
    return [t for t in TRIGGERS if repeat_of(t)[1] == 1 and (t not in MOMENTS or t in ("Nod", "Shake"))] + [
        SAY + n for n in command_names()]


RENAMED = {"Say": "Talk", "Zeggen": "Praten"}     # built-in pads replaced by others: a link to the old one opens the
                                                # new one (a copy the person changed is kept under its own name)


def find(all_pads, name):
    """The pad called name (or the one that replaced it), or None."""
    return all_pads.get(name) or all_pads.get(RENAMED.get(name, ""))


def load():
    """All pads by name: the built-in ones, replaced/added to by pads.json."""
    pads = {k: json.loads(json.dumps(v)) for k, v in BUILTIN.items()}
    try:
        for p in json.loads(PATH.read_text()):
            if clean(p):
                pads[p["name"]] = _renew(clean(p))
    except (OSError, ValueError, TypeError):
        pass
    return pads


def _option(o):
    """An option as stored: a string, or a list of strings (one per hold time: short, held, held longer ...)."""
    if isinstance(o, (list, tuple)):
        out = [str(x) for x in o][:7]
        while len(out) > 1 and not out[-1]:
            out.pop()
        return out if len(out) > 1 else (out[0] if out else "")
    return str(o)


TEXT_KINDS = ("say:", "text:", "run:", "app:", "pad:", "do:")      # options that carry free text (phrases, commands, names)


def tiers(option):
    """The choices of an option per hold time: ["a", "A"]; old files wrote "a|A". Only short key options were ever
    written that way: an option of a kind that carries text (a phrase, a command, a pad's name) is never split, so
    a "|" inside such text cannot become a second option."""
    if isinstance(option, list):
        return list(option)
    if "|" in option and len(option) > 1 and not option.startswith(TEXT_KINDS):
        return option.split("|")
    return [option]


def _word_keys(c):
    """A word cell's own settings, within their limits."""
    def num(key, default, lo, hi):
        try:
            return max(lo, min(int(c.get(key, default)), hi))
        except (TypeError, ValueError):
            return default
    return {"words": num("words", 4, 1, WORDS_MAX), "from": num("from", 1, 1, WORDS_MAX),
            "lang": c.get("lang") if c.get("lang") in WORD_LANGS else "", "size": num("size", 0, 0, 40)}


def clean(p):
    """A pad as read from the file -> a valid one, or None. Older files (4 options, hold_s) still load."""
    try:
        cols, rows = max(1, min(int(p["cols"]), MAX_SIDE)), max(1, min(int(p["rows"]), MAX_SIDE))
        select = [str(s) for s in p.get("select", SELECT)][:MAX_OPTIONS] or list(SELECT)
        cells = [dict({"label": str(c.get("label", "")), "icon": str(c.get("icon", "")),
                       "options": [_option(o) for o in c.get("options", [])][:MAX_OPTIONS]},
                      **({"names": [str(x) for x in c["names"]][:MAX_OPTIONS]} if c.get("names") else {}),
                      **({"span": [max(1, min(int(c["span"][0]), MAX_SIDE)), max(1, min(int(c["span"][1]), MAX_SIDE))]}
                         if c.get("span") and list(c["span"]) != [1, 1] else {}),
                      **({"kind": c["kind"]} if c.get("kind") in KINDS[1:] else {}),
                      **(_word_keys(c) if c.get("kind") == "words" else {}))
                 for c in p["cells"]]
        # placed as a table (spans); cells that do not fit are left out, places nobody covers get an empty cell
        cells = from_places(cols, rows, placed({"cols": cols, "rows": rows, "cells": cells}))
        holds = p.get("holds") or [p.get("hold_s", HOLD_S)]
        holds = sorted({round(max(0.1, min(float(h), 10.0)), 2) for h in holds})[:6]
        return {"name": str(p["name"]), "cols": cols, "rows": rows, "cells": cells, "select": select,
                "hold_s": holds[0], "holds": holds, "auto_capital": bool(p.get("auto_capital", True)),
                "pace": p.get("pace") if p.get("pace") in PACES else "steady",
                # word prediction language: "" = the app's language, else as a word cell's, or "off"
                "predict": p.get("predict") if p.get("predict") in WORD_LANGS + ("off",) else "",
                "speak_words": bool(p.get("speak_words", False)),     # say each finished word (read aloud)
                "select_spare": [str(x) for x in p.get("select_spare", [])][:MAX_OPTIONS],   # removed, back first
                # how the head picks the cell (sensitivity and stabilisation; the region can be bigger than the
                # screen or smaller than the pad): range x your calibrated range = the whole pad;
                # steady = smoothing (s); sticky = share of a cell past its border before the next is picked
                "range": max(0.2, min(float(p.get("range", 1.0)), 3.0)),
                "steady": max(0.0, min(float(p.get("steady", 0.0)), 1.0)),
                "sticky": max(0.0, min(float(p.get("sticky", -1.0)), 0.5)) if p.get("sticky", -1) >= 0 else -1.0,
                # switch scanning instead of the head: "" (the head picks the cell) or "rows" (rows light up in
                # turn, one gesture picks the row, then its cells light up, the gesture picks the cell);
                # scan_s = how long each one stays lit
                "scan": p.get("scan") if p.get("scan") in SCANS else "",
                # scan "moves": trigger per move (any trigger a binding can have: a gesture, a key, a sound)
                "moves": {k: str(v) for k, v in dict(p.get("moves") or {}).items() if k in MOVE_KEYS and v},
                "scan_s": max(SCAN_MIN_S, min(float(p.get("scan_s", SCAN_S)), SCAN_MAX_S)),
                # the language its say: phrases are spoken in ("" = guessed from the words; a short "Ja" cannot be)
                "lang": p.get("lang") if p.get("lang") in ("", "nl", "en") else "",
                # how it shows: size (x the normal cells and letters), the whole screen (cells as big as fit, for
                # eyes or a pointer that need big targets), and how much shows through its background
                "scale": max(SCALE_MIN, min(float(p.get("scale", 1.0)), SCALE_MAX)),
                "full": bool(p.get("full", False)),
                "opacity": max(OPACITY_MIN, min(float(p.get("opacity", 1.0)), 1.0))}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _talk_pads():
    from .talkpads import pads
    return {k: dict(v, hold_s=HOLD_S) for k, v in pads().items()}


BUILTIN.update(_talk_pads())                                # the talk pads with pictures (talkpads.py)
BUILTIN = {k: clean(v) for k, v in BUILTIN.items()}         # with every setting (paces, hold times ...)


def save(pads):
    """pads: {name: pad}. Built-in pads that are unchanged are not written."""
    out = [p for name, p in pads.items() if BUILTIN.get(name) != p]
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1))
    tmp.replace(PATH)


DO_MARK = "⚙ "           # in front of an action's label on the pad (not typed text: the preview leaves it out)


def label(option):
    """How an option is shown on the pad."""
    o = option
    if o.startswith("text:"):
        return o[5:]
    if o.startswith("say:"):
        return "💬 " + o[4:]
    if o.startswith("pad:"):
        return "→ " + o[4:]
    if o.startswith("app:"):
        from .launch import app_info
        return app_info(o[4:].strip())[0]
    if o.startswith("run:"):
        return "▶ " + o[4:].strip().split(" ")[0]
    if o.startswith("do:"):
        from .actions import parse_do, short
        got = parse_do(o)
        return DO_MARK + short(*got[:2]) if got else "?"
    if o.startswith("key:"):
        o = o[4:]
    return {"space": "␣", "backspace": "⌫", "enter": "⏎", "tab": "⇥", "esc": "Esc", "close": "✕ close",
            "delete": "Del"}.get(o) or (nice(o) if len(o) > 1 else o)


def shown_names(cell):
    """The names of a cell's options, in the app's language ([] when it has none)."""
    return [tr(n) for n in cell.get("names") or []]


def describe_option(option):
    """An option in words, for the cell editor: 'Types "hello"', "Keys: Ctrl + C", "Next heading in a page"."""
    from .actions import describe, parse_do
    o = (option or "").strip()
    if not o:
        return ""
    if o == "close":
        return tr("Close the pad")
    if o.startswith("word:"):
        return tr("Word suggestion %s") % o[5:]
    for prefix, text in (("text:", tr('Types "%s"')), ("say:", tr('Says "%s"')), ("pad:", tr("Opens the pad %s")),
                         ("run:", tr("Runs %s"))):
        if o.startswith(prefix):
            return text % o[len(prefix):].strip()
    if o.startswith("app:"):
        from .launch import app_info
        return tr("Starts %s") % app_info(o[4:].strip())[0]
    if o.startswith("do:"):
        got = parse_do(o)
        return describe(*got[:2]) if got else o
    if o.startswith("key:"):
        o = o[4:]
    return o if len(o) == 1 else tr("Keys: %s") % nice(o)


def say_lang(text):
    """A phrase with its language in front ("[nl] Hallo": spoken with the Dutch voice; a short phrase cannot be
    told apart by itself) -> (words, "nl" / "en" or None)."""
    import re
    m = re.match(r"\s*\[(nl|en)\]\s*", text or "")
    return ((text[m.end():].strip(), m.group(1)) if m else ((text or "").strip(), None))


def action(option, held=False):
    """An option -> what to do: ("type", [[codes], ...]) one entry per key press, ("pad", name), ("close",) or
    None (empty / cannot be typed). held: the alternate (capital letter; keys and text stay the same)."""
    o = option
    if not o:
        return None
    if o == "close":
        return ("close",)
    if o.startswith("pad:"):
        return ("pad", o[4:].strip())
    if o.startswith("say:"):                    # spoken aloud (read aloud's voice for its language): an AAC phrase
        words, lang = say_lang(o[4:])
        return (("say", words, lang) if lang else ("say", words)) if words else None
    if o.startswith("app:"):                    # start an installed program (launch.py)
        return ("app", o[4:].strip()) if o[4:].strip() else None
    if o.startswith("run:"):                    # run a command line (launch.py)
        return ("run", o[4:].strip()) if o[4:].strip() else None
    if o.startswith("do:"):                     # any other binding action (actions.py)
        from .actions import parse_do
        got = parse_do(o)
        return ("do",) + got[:2] if got else None
    if o.startswith("text:"):
        presses = [char_codes(ch) for ch in o[5:]]
        return ("type", presses) if presses and None not in presses else None
    if len(o) == 1:
        ch = o.upper() if held else o
        codes = char_codes(ch)
        return ("type", [codes]) if codes else None
    try:
        codes = sorted(parse(o[4:] if o.startswith("key:") else o), key=lambda k: k not in MODIFIERS)
    except ValueError:
        return None
    if held and len(codes) == 1 and codes[0] not in MODIFIERS and o not in ("backspace", "delete"):
        codes = [SHIFT] + codes                 # e.g. held tab = shift+tab
    return ("type", [codes]) if codes else None


def choice(option, tier, auto_capital=True):
    """The action of an option held into hold tier `tier` (0 = short). "a|A|á": its own choices (the last one for
    longer holds); otherwise tier >= 1 is the alternate (capital) when auto_capital, else the same as short."""
    parts = tiers(option)
    if len(parts) > 1:
        return action(parts[min(tier, len(parts) - 1)])
    return action(parts[0], held=tier >= 1 and auto_capital)


def choices(option, n, auto_capital=True):
    """Labels of what an option does per hold tier (for the overlay and the editor)."""
    parts = tiers(option)
    if len(parts) > 1:
        return [label(parts[min(t, len(parts) - 1)]) for t in range(n)]
    o = parts[0]
    return [label(o)] + [label(o.upper()) if auto_capital and len(o) == 1 else label(o) for _ in range(1, n)]


SELF_RANK = 10000               # word suggestions: the typed word itself is shown first when this common or more


def word_suggestions(word, lang, n=8, typeable=None, before=None, app_lang=None):
    """Words for what was typed so far on a pad (only words the keyboard can type, unless typeable says otherwise),
    ranked like word prediction in any program (wordpredict.py: the typed word itself, completions, apostrophe forms,
    finger slips, corrections, mix-ups); before: the text typed before it on the pad (the word before ranks what
    usually follows it; with nothing of the word typed yet, what usually follows it)."""
    from .wordpredict import context, context2, suggestions
    recent = re.findall(r"[^\W\d_']+", before or "")[-12:] if lang == "auto" else ()
    typeable = typeable or (lambda w: all(char_codes(c) for c in w))
    ctx, ctx2 = (context(before), context2(before)) if before else (None, None)
    found = suggestions(word, recent, lang, app_lang or lang, n * 3, ctx, ctx2=ctx2)
    return [w for w in found if typeable(w)][:n]


class PadState:
    """An open pad: feed() every camera frame; it returns what to do."""

    def __init__(self, pad, now, already_on=()):
        self.pad = pad
        self.pace = PACES.get(pad.get("pace"), PACES["steady"])
        self.holds = pad.get("holds") or [pad.get("hold_s", HOLD_S)]
        self.cell = None                        # the cell looked at now
        self.cells = []                         # (time, cell) of the last second
        self.press = None                       # dict(gesture, k, t, cell, done) while an option gesture is on
        self.pending = None                     # (time to act, (cell, k), tier, gesture) waiting for a possible double
        self.typed = None                       # quick pace: (time, gesture, key presses) of the last short press
        self.ignore = dict.fromkeys(already_on, now)   # gesture -> since: not a press until let go (on at opening,
                                                       # or the second half of a double)
        self.flash = None                       # (time, cell, option index) of the last thing done (overlay)
        self.opened = now
        self.free_since = -1e9                  # when the last press was let go (the cell was locked until then)
        self.word = ""                          # the word being typed on this pad (for word prediction)
        self._suggested = {}                    # language -> (word, suggestions): looked up once per word
        self.sub = None                         # a word cell: which of its words the head points at
        self._said = []                         # finished words to say (pad setting speak_words)
        self.typed_text = ""                    # what was typed on this pad (a "typed" cell shows it)
        self.where, self.grid = layout(pad)     # each cell's place and span; place -> cell
        self.place = [0, 0]                     # scan "moves": the row and column moved to
        self.moves_was = set()                  # (the move triggers on the frame before: a move acts as one comes on)

    def _pick(self, fx, fy):
        """The cell the head points at, sticky: to change, the head must be a share (pace "sticky") of a cell past
        the border of the current one (a small movement, e.g. while winking, does not jump to the neighbour)."""
        p = self.pad
        sticky = p["sticky"] if p.get("sticky", -1) >= 0 else self.pace["sticky"]
        x, y = (fx + 1) / 2 * p["cols"], (1 - fy) / 2 * p["rows"]          # in places
        if self.cell is not None and self.where[self.cell] is not None:
            r0, c0, rs, cs = self.where[self.cell]
            if c0 - sticky <= x < c0 + cs + sticky and r0 - sticky <= y < r0 + rs + sticky:
                return self.cell                # (a cell covering several places: the whole of it, and a margin)
        col = min(max(int(x), 0), p["cols"] - 1)
        row = min(max(int(y), 0), p["rows"] - 1)
        return self.grid[row][col]

    def move_triggers(self):
        """The triggers that move between cells (scan "moves")."""
        return set(self.pad.get("moves", {}).values()) if self.pad.get("scan") == "moves" else set()

    def _moved(self, on):
        """scan "moves": each move trigger that came on moves the outlined cell. -> the cell."""
        p, moves = self.pad, self.pad.get("moves", {})
        new = {t for t in on if t not in self.moves_was}
        self.moves_was = set(on)
        r, c = self.place
        here = self.where[self.grid[r][c]] or [r, c, 1, 1]
        for key, trig in moves.items():
            if trig not in new:
                continue
            if key == "row_next":
                r = (here[0] + here[2]) % p["rows"]
            elif key == "row_prev":
                r = (here[0] - 1) % p["rows"]
            elif key == "col_next":
                c = (here[1] + here[3]) % p["cols"]
            elif key == "col_prev":
                c = (here[1] - 1) % p["cols"]
            elif key.startswith("row_") and int(key[4:]) <= p["rows"]:
                r = int(key[4:]) - 1
            elif key.startswith("col_") and int(key[4:]) <= p["cols"]:
                c = int(key[4:]) - 1
            here = self.where[self.grid[r][c]] or [r, c, 1, 1]
        self.place = [r, c]
        return self.grid[r][c]

    def _is_words(self, cell):
        return cell is not None and self.pad["cells"][cell].get("kind") == "words"

    def _sub(self, fx, fy, cell):
        """A word cell: which of its words the head points at (side by side, or one above the other in a cell taller
        than wide)."""
        if not self._is_words(cell) or self.where[cell] is None:
            return None
        p = self.pad
        r0, c0, rs, cs = self.where[cell]
        n = self.pad["cells"][cell].get("words", 4)
        x, y = (fx + 1) / 2 * p["cols"], (1 - fy) / 2 * p["rows"]
        share = (y - r0) / rs if rs > cs else (x - c0) / cs
        return min(max(int(share * n), 0), n - 1)

    def cell_words(self, cell):
        """The words a word cell shows now ("" where there is none)."""
        c = self.pad["cells"][cell]
        n, first = c.get("words", 4), c.get("from", 1)
        found = self.suggestions(c.get("lang") or self.language() or self._app_lang())
        got = found[first - 1:first - 1 + n]
        return got + [""] * (n - len(got))

    def _cell_at(self, t):
        """The cell looked at, at time t, but never from before the previous press was let go: while a press holds
        the cell, looking back would find that old cell (typing stayed stuck in the previous letter)."""
        free = [(tt, c) for tt, c in self.cells if tt >= self.free_since]
        before = [c for tt, c in free if tt <= t]
        return before[-1] if before else (free[0][1] if free else self.cell)

    def tier(self, held_s):
        """Hold tier of a press held this long: 0 = short, 1 = past the first hold time, ..."""
        return sum(held_s >= h for h in self.holds)

    def undo(self, events, now):
        """Quick pace: a double came whose first half already typed something: erase it again (backspaces)."""
        t = self.typed
        if t is None or not any(repeat_of(e)[0] == t[1] for e in events) or now - t[0] > 1.5:
            return []
        self.typed = None
        self.word = self.word[:-t[2]] if t[2] else self.word
        return [("type", [[CODES["backspace"]]] * t[2])] if t[2] else []

    def feed(self, now, fx, fy, on, events, doubled, moves=()):
        """fx, fy: head -1..1 (right, up) through the calibration (None: no face); on: option gestures on now;
        events: doubles this frame; doubled: gestures whose double is bound (steady pace: their short press waits);
        moves: the move triggers on now (scan "moves"). Returns a list of actions (see action())."""
        p, out = self.pad, []
        if p.get("scan") == "rows":
            return self._scan(now, on, events, doubled)
        if p.get("scan") == "moves":
            cell = self._moved(set(moves)) if self.press is None and self.pending is None else self.cell
            if cell != self.cell or self.cell is None:
                self.cell, self.sub = cell, None
            self.cells = [(t, c) for t, c in self.cells if now - t <= 1.0] + [(now, self.cell)]
        elif fx is not None and self.press is None and self.pending is None:
            # while an option is being pressed the cell stays where the press started, until the gesture is
            # released (before, the outline moved with the head mid-press)
            self.cell = self._pick(fx, fy)
            self.sub = self._sub(fx, fy, self.cell)
            self.cells = [(t, c) for t, c in self.cells if now - t <= 1.0] + [(now, self.cell)]
        events = {e for e in events if repeat_of(e)[0] in doubled}  # only a BOUND double: 2 quick winks = 2 letters
        # (before: any double's second half was ignored, so "a" then "d" with two quick left winks typed only "a")
        out += self.undo(events, now)
        for e in (e for e in events if repeat_of(e)[1] > 1):    # a double: its second half is not an option press
            self.ignore[repeat_of(e)[0]] = now
            if self.pending and repeat_of(e)[0] == self.pending[3]:
                self.pending = None             # the first half was not one either
        self.ignore = {g: t for g, t in self.ignore.items() if g in on or now - t < 0.5}
        select = p["select"]
        if self.pending and now >= self.pending[0]:
            out += self._do(self.pending[1], self.pending[2], now)
            self.pending = None
        pr = self.press
        last = len(self.holds)                  # the longest tier: done at once when reached
        if pr is None:
            for k, g in enumerate(select):
                if g in on and g not in self.ignore:
                    cell = self.cell if p.get("scan") == "moves" else self._cell_at(now - self.pace["look_back"])
                    if self._is_words(cell):            # (any option gesture picks the word pointed at)
                        k = self.sub if cell == self.cell and self.sub is not None else 0
                    self.press = dict(gesture=g, k=k, t=now, cell=cell, done=False)
                    self._hold(0, now)
                    break
        elif pr["gesture"] in on:
            if not pr["done"] and self.tier(now - pr["t"]) >= last:
                pr["done"] = True
                if not self._hold(last, now):
                    out += self._do((pr["cell"], pr["k"]), last, now)
        else:
            self.press = None
            self.free_since = now
            if not pr["done"]:
                tier = self.tier(now - pr["t"])
                if tier == 0 and pr["gesture"] in doubled and self.pace["wait_double"]:
                    self.pending = (now + DOUBLE_WAIT_S, (pr["cell"], pr["k"]), 0, pr["gesture"])
                else:
                    done = self._do((pr["cell"], pr["k"]), tier, now)
                    if tier == 0 and pr["gesture"] in doubled:      # quick pace: may be undone by a double
                        self.typed = (now, pr["gesture"], sum(len(a[1]) for a in done if a[0] == "type"))
                    out += done
        return out

    @property
    def holding(self):
        """The option that goes on while its gesture is held: (gesture, action, keys, repeat in ms), or None."""
        return self.press.get("hold") if self.press is not None else None

    def _hold(self, tier, now):
        """The press going on is of an option that lasts (actions.lasting: a held mouse button or key, a repeated
        press, moving the pointer, scrolling): it starts now and goes on until the gesture is let go. With several
        choices per hold time only the longest one lasts (until then it is not known which one is meant).
        -> whether it did."""
        from .actions import lasting
        pr = self.press
        if pr["cell"] is None or self._is_words(pr["cell"]):
            return False
        opts = self.pad["cells"][pr["cell"]]["options"]
        parts = tiers(opts[pr["k"]]) if pr["k"] < len(opts) else [""]
        if tier == 0 and len(parts) > 1:
            return False
        got = lasting(parts[min(tier, len(parts) - 1)])
        if got is None:
            return False
        pr["done"], pr["hold"] = True, (pr["gesture"],) + got
        self.flash = (now, pr["cell"], pr["k"])
        return True

    def scan_rows(self):
        """The rows scanning lights up: those with a cell to pick (not a row with only the typed-text preview, and a
        tall cell's row only where it starts)."""
        out = []
        for r in range(self.pad["rows"]):
            mine = [i for i in self.row_cells(r) if self.where[i][0] == r]
            if mine:
                out.append(r)
        return out

    def row_cells(self, row):
        """The cells in a row that can be picked, left to right, each once (a wide cell covers several places; a
        typed-text preview cannot be picked)."""
        out = []
        for c in range(self.pad["cols"]):
            i = self.grid[row][c] if 0 <= row < self.pad["rows"] else None
            if i is not None and i not in out and self.pad["cells"][i].get("kind", "") != "typed":
                out.append(i)
        return out

    def _scan_options(self, cell):
        """The options of a cell that scanning can pick (one per option gesture; empty ones left out)."""
        if self._is_words(cell):
            return [k for k, w in enumerate(self.cell_words(cell)) if w]
        opts = self.pad["cells"][cell]["options"][:len(self.pad["select"])]
        return [k for k, o in enumerate(opts) if o]

    def scanned(self, now):
        """Switch scanning: (phase, the lit row / cell / option). Rows light up in turn; after a row was picked its
        cells do, then (a cell with more than one option, like abc) its options; each SCAN_ROUNDS times without a
        pick, then the rows again. Nothing moves on while the switch is held."""
        p, sc = self.pad, self.scan_state
        if sc["phase"] == "rows":
            n = len(self.scan_rows())
        elif sc["phase"] == "cells":
            n = max(len(self.row_cells(sc["row"])), 1)
        else:
            n = len(self._scan_options(sc["cell"]))
        at = sc["held_at"] if sc["held_at"] is not None else now
        step = int(max(at - sc["start"], 0) / p.get("scan_s", SCAN_S))
        if sc["phase"] != "rows" and step >= n * SCAN_ROUNDS:
            sc.update(phase="rows", start=at, row=None, cell=None)     # (no pick: back to the rows, from the top)
            return self.scanned(now)
        i = step % max(n, 1)
        if sc["phase"] == "rows":
            rows = self.scan_rows()
            return "rows", rows[i] if i < len(rows) else None
        if sc["phase"] == "cells":
            got = self.row_cells(sc["row"])
            return "cells", got[i] if i < len(got) else None
        return "options", self._scan_options(sc["cell"])[i]

    def _scan(self, now, on, events, doubled):
        """feed() with switch scanning: any of the pad's gestures is the switch; letting go picks what is lit.
        An option picked (or the only one of a cell) is done; held longer, its held choice (as usual), at once at
        the longest hold."""
        out = []
        if not hasattr(self, "scan_state"):
            self.scan_state = dict(phase="rows", start=now, row=None, cell=None, held_at=None)
        sc = self.scan_state
        for e in events:                        # (a double's second half is not a press)
            self.ignore[repeat_of(e)[0]] = now
        self.ignore = {g: t for g, t in self.ignore.items() if g in on or now - t < 0.5}
        pr = self.press
        if pr is None:
            for g in self.pad["select"]:
                if g in on and g not in self.ignore:
                    phase, i = self.scanned(now)
                    sc["held_at"] = now         # (the light stays where it was)
                    cell = sc["cell"] if phase == "options" else i if phase == "cells" else None
                    k = i if phase == "options" else 0
                    acts = phase == "options" or (phase == "cells" and len(self._scan_options(i)) == 1)
                    self.press = dict(gesture=g, k=k, t=now, cell=cell, done=False, phase=phase, lit=i, acts=acts)
                    break
            return out
        if pr["gesture"] in on:
            if pr["acts"] and not pr["done"] and self.tier(now - pr["t"]) >= len(self.holds):
                pr["done"] = True
                out += self._do((pr["cell"], pr["k"]), len(self.holds), now)
            return out
        self.press, self.free_since, sc["held_at"] = None, now, None
        if pr["phase"] == "rows":               # a row picked: its cells next
            sc.update(phase="cells", start=now, row=pr["lit"])
        elif not pr["acts"]:                    # a cell with several options: they light up next
            if self._scan_options(pr["cell"]):
                sc.update(phase="options", start=now, cell=pr["cell"])
            else:
                sc.update(phase="rows", start=now, row=None, cell=None)
        else:
            if not pr["done"]:
                out += self._do((pr["cell"], pr["k"]), self.tier(now - pr["t"]), now)
            sc.update(phase="rows", start=now, row=None, cell=None)
        return out

    def _do(self, where, tier, now):
        cell, k = where
        if cell is None:
            return []
        if self._is_words(cell):                # the k-th word it shows
            c = self.pad["cells"][cell]
            a = self._word("word:%d" % (c.get("from", 1) + k), c.get("lang") or self.language() or self._app_lang())
            if a is None:
                return []
            self.flash = (now, cell, k)
            said, self._said = self._said, []
            return [a] + [("say", w) for w in said]
        opts = self.pad["cells"][cell]["options"]
        if k >= len(opts):
            return []
        if opts[k].startswith("word:"):
            a = self._word(opts[k])
        else:
            a = choice(opts[k], tier, self.pad.get("auto_capital", True))
            if a is not None:
                self._follow(choices(opts[k], tier + 1, self.pad.get("auto_capital", True))[tier])
        if a is None:
            return []
        if a[0] == "say" and len(a) < 3 and self.pad.get("lang"):
            a = ("say", a[1], self.pad["lang"])     # (spoken in the pad's language)
        self.flash = (now, cell, k)
        said, self._said = self._said, []
        return [a] + [("say", w) for w in said]

    def _finished(self, word):
        """A word was finished: say it, when the pad says typed words (speech feedback helps word prediction)."""
        if word and self.pad.get("speak_words"):
            self._said.append(word)

    def _follow(self, done):
        """Keep track of the word being typed: a letter adds to it, ⌫ takes one off, anything else starts anew. And of
        the text typed so far (the preview cell): letters and text added, ⌫ takes one off, ⏎ starts a new line."""
        if done == "⌫":
            self.typed_text = self.typed_text[:-1]
        elif done == "␣":
            self.typed_text += " "
        elif done == "⏎":
            self.typed_text = ""
        elif len(done) == 1 or (done and done not in ("Esc", "✕ close", "Del", "⇥") and not done.startswith(
                ("→ ", "💬 ", "▶ ", DO_MARK)) and "+" not in done):
            self.typed_text += done
        self.typed_text = self.typed_text[-TYPED_KEEP:]
        if len(done) == 1 and (done.isalpha() or done in "'-"):
            self.word += done
        elif done == "⌫":
            self.word = self.word[:-1]
        else:
            self._finished(self.word)
            self.word = ""

    def language(self):
        """The word prediction language of this pad (None = off)."""
        lang = self.pad.get("predict", "")
        if lang == "off":
            return None
        return lang or self._app_lang()

    @staticmethod
    def _app_lang():
        from .i18n import current
        return "nl" if current() == "nl" else "en"

    def suggestions(self, lang=None):
        """Word suggestions for the word typed so far (word_suggestions), looked up once per word and language."""
        lang = lang or self.language()
        if not lang:
            return []
        before = self.typed_text[:len(self.typed_text) - len(self.word)] if self.typed_text.endswith(self.word) \
            else None
        key = (self.word, before)
        if self._suggested.get(lang, (None,))[0] != key:
            self._suggested[lang] = (key, word_suggestions(self.word, lang, before=before, app_lang=self._app_lang()))
        return self._suggested[lang][1]

    def _word(self, option, lang=None):
        """'word:N': type the rest of the N-th suggestion and a space (a correction replaces the typed word)."""
        try:
            n = int(option[5:])
        except ValueError:
            return None
        found = self.suggestions(lang)
        if not 1 <= n <= len(found):
            return None
        word = found[n - 1]
        if word.lower().startswith(self.word.lower()):
            presses = [char_codes(c) for c in word[len(self.word):]]        # the rest of the word
        else:                                                               # a correction: replace what was typed
            presses = [[CODES["backspace"]]] * len(self.word) + [char_codes(c) for c in word]
        self._finished(word)
        if self.word and self.typed_text.endswith(self.word):
            self.typed_text = self.typed_text[:-len(self.word)]
        self.typed_text = (self.typed_text + word + " ")[-TYPED_KEEP:]
        self.word = ""
        return ("type", presses + [[CODES["space"]]])

    def _shown(self, option):
        """An option's label on the pad; a word option shows its suggestion (or nothing)."""
        if option.startswith("word:"):
            found = self.suggestions()
            try:
                return found[int(option[5:]) - 1]
            except (ValueError, IndexError):
                return ""
        return label(tiers(option)[0])

    def view(self, now):
        """For the overlay (JSON-able). press: [cell, option, share of the longest hold, the label it would do]."""
        p, pr = self.pad, self.press
        cell = pr["cell"] if pr is not None and pr["cell"] is not None else self.cell     # the press's cell while held
        if pr is None and self.pending and self.pending[1][0] is not None:
            cell = self.pending[1][0]           # and while it waits for a possible double
        press = None
        if pr is not None:
            held = now - pr["t"]
            tier = min(self.tier(held), len(self.holds))
            opts = p["cells"][pr["cell"]]["options"] if pr["cell"] is not None else []
            what = (choices(opts[pr["k"]], len(self.holds) + 1, p.get("auto_capital", True))[tier]
                    if pr["k"] < len(opts) else "")
            press = [pr["cell"], pr["k"], min(held / self.holds[-1], 1.0), what]
        elif self.pending:
            press = [self.pending[1][0], self.pending[1][1], 1.0, None]      # waiting: still shown
        scan = None
        if p.get("scan") == "rows" and hasattr(self, "scan_state"):
            phase, i = self.scanned(now)
            scan = [phase, i]
            if phase == "cells":
                cell = i if pr is None else cell
            elif phase == "options":            # the cell stays outlined, its lit option shown as being pressed
                cell = self.scan_state["cell"]
                if press is None:
                    press = [cell, i, 0.0, None]
            else:
                cell = None
        return {"name": p["name"], "cols": p["cols"], "rows": p["rows"], "select": p["select"], "scan": scan,
                "moves": dict(p.get("moves", {})) if p.get("scan") == "moves" else {}, "scale": p.get("scale", 1.0), "full": p.get("full", False),
                "opacity": p.get("opacity", 1.0),
                "cells": [[c["label"], self.cell_words(i) if c.get("kind") == "words" else
                           [self._shown(o) for o in c["options"][:len(p["select"])]],   # (more kept)
                           c.get("icon", ""), shown_names(c)[:len(p["select"])]] for i, c in enumerate(p["cells"])],
                "sizes": [c.get("size", 0) for c in p["cells"]],
                "sub": [self.cell, self.sub] if self.sub is not None and press is None else None,
                "word": self.word, "typed": self.typed_text,
                # each cell's place and span [row, col, rows, cols] (None: does not fit) and kind ("typed": preview)
                "where": [list(w) if w else None for w in self.where],
                "kinds": [c.get("kind", "") for c in p["cells"]],
                "cell": cell, "press": press, "pending": bool(self.pending), "holds": list(self.holds),
                "flash": [self.flash[1], self.flash[2]] if self.flash and now - self.flash[0] < 0.4 else None}


class Debounce:
    """The option gestures as the pad sees them: from the frame-by-frame expressions, on after ON_FRAMES in a row,
    off after OFF_FRAMES gone. Before, the pad used the confirmed gestures (on after 0.25 s, off 0.3 s
    after letting go): a wink under 0.25 s typed nothing, 'a' came 0.3 s after opening the eye and 'A' needed a
    ~1.05 s wink (pressing 'a' or 'A' was difficult)."""

    def __init__(self, on_frames=ON_FRAMES, off_frames=OFF_FRAMES):
        self.on_frames, self.off_frames = on_frames, off_frames
        self.seen_n, self.gone_n, self.on = {}, {}, set()

    def __call__(self, seen):
        for n in set(seen) | set(self.seen_n) | self.on:
            if n in seen:
                self.seen_n[n] = self.seen_n.get(n, 0) + 1
                self.gone_n.pop(n, None)
                if self.seen_n[n] >= self.on_frames:
                    self.on.add(n)
            else:
                self.seen_n.pop(n, None)
                self.gone_n[n] = self.gone_n.get(n, 0) + 1
                if self.gone_n[n] >= self.off_frames:
                    self.on.discard(n)
                    self.gone_n.pop(n, None)
        return set(self.on)
