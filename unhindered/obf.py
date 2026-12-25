"""Boards from other AAC programs as "say" pads: Open Board Format (https://www.openboardformat.org), exported by
Asterics Grid, Cboard, CoughDrop and others. A .obf file is one board (JSON); a .obz file is a zip with several
boards (manifest.json names them) that link to each other.

Each board becomes a pad (a board bigger than MAX x MAX cells, the most a pad has, is split into parts with arrows to
the previous / next part), each button a cell that says its words aloud ("vocalization", else its label), a button that opens
another board a cell that opens that pad. Pictures are left out, and nothing is fetched from the internet (a board may
hold picture addresses): only the words are taken."""
import json
import zipfile
from pathlib import Path

MAX = 6                         # pads are at most 6 x 6 cells


def _lang(locale):
    loc = (locale or "").lower()
    return "nl" if loc.startswith("nl") else "en" if loc.startswith("en") else ""


def _option(button, names):
    """A button -> a pad option: open the linked board's pad (only a board in the same file: remote ones are never
    fetched), space / backspace, or say its words. Hidden buttons and the other actions (":clear", "+ing" endings
    for a sentence box this app does not have) do nothing."""
    if button.get("hidden"):
        return ""
    link = button.get("load_board") or {}
    if link:
        target = names.get(link.get("id")) or names.get(link.get("path"))
        if target is None and link.get("name") in names.values():
            target = link["name"]
        return "pad:" + _plain(target) if target else ""
    act = str(button.get("action") or "")
    if act in (":space", ":backspace"):
        return act[1:]
    if act:
        return ""
    words = _plain(button.get("vocalization") or button.get("label") or "")
    return "say:" + words if words else ""


def _plain(text):
    """A board's text as one option's text: without "|" (the old notation for several options in one) and control
    characters, at most MAX_TEXT letters."""
    text = "".join(ch for ch in str(text) if ch == " " or ch.isprintable()).replace("|", " ")
    return " ".join(text.split())[:MAX_TEXT]


MAX_TEXT = 500                  # a phrase from a board: longer is cut
NAME_MAX = 60                   # a board's name
MAX_SIDE = 200                  # rows or columns of a board (more is not a real board; parts are capped anyway)
MAX_FILE = 20 * 2 ** 20         # one board file (bytes)
MAX_TOTAL = 200 * 2 ** 20       # a whole .obz unpacked (bytes)
PART_ROWS = MAX - 1             # a big board is split into parts of at most MAX columns and PART_ROWS rows of its
MAX_PARTS = 30                  # buttons, plus a row to go to the previous / next part (a sane limit on parts)


def board_to_pads(board, name, names=None, taken=None):
    """One board (dict) -> ([pads], buttons left out). A board bigger than MAX x MAX is split into parts ("Name",
    "Name (2/4)" ...), each with a bottom row: previous part (first cell), next part (last cell); links from other
    boards go to the first part."""
    from .pads import _cell, clean
    names, taken = names or {}, taken if taken is not None else set()
    grid = board.get("grid") or {}
    order = grid.get("order") or []
    rows = max(1, min(int(grid.get("rows") or len(order) or 1), MAX_SIDE))
    cols = max(1, min(int(grid.get("columns") or max((len(r) for r in order), default=1)), MAX_SIDE))
    buttons = {str(b.get("id")): b for b in board.get("buttons") or [] if isinstance(b, dict)}
    lang = _lang(board.get("locale"))

    def cell_at(r, c):
        line = order[r] if r < len(order) else []
        bid = line[c] if c < len(line) else None
        b = buttons.get(str(bid)) if bid is not None else None
        if b is None:
            return _cell(""), None
        option = _option(b, names)
        return _cell("" if option.startswith("say:") else str(b.get("label") or ""), option), str(bid)
    if rows <= MAX and cols <= MAX:
        cells = [cell_at(r, c)[0] for r in range(rows) for c in range(cols)]
        return [clean({"name": name, "cols": cols, "rows": rows, "cells": cells, "select": ["Brows_Up"],
                       "lang": lang})], 0
    bw = -(-cols // -(-cols // MAX))            # even parts (8 columns: 4 + 4, not 6 + 2), at most MAX wide
    bh = -(-rows // -(-rows // PART_ROWS))      # ... and at most PART_ROWS high
    blocks = [(r0, c0) for r0 in range(0, rows, bh) for c0 in range(0, cols, bw)][:MAX_PARTS]
    n = len(blocks)
    part_names = [name] + [_unique("%s (%d/%d)" % (name, k + 1, n), taken) for k in range(1, n)]
    pads, used = [], set()
    for k, (r0, c0) in enumerate(blocks):
        w, h = max(min(bw, cols - c0), 2), min(bh, rows - r0)
        cells = []
        for r in range(r0, r0 + h):
            for c in range(c0, c0 + w):
                cell, bid = cell_at(r, c) if c < cols else (_cell(""), None)
                cells.append(cell)
                if bid:
                    used.add(bid)
        nav = [_cell("") for _ in range(w)]
        if k > 0:
            nav[0] = _cell("←", "pad:" + part_names[k - 1])
        if k < n - 1:
            nav[-1] = _cell("→", "pad:" + part_names[k + 1])
        pads.append(clean({"name": part_names[k], "cols": w, "rows": h + 1, "cells": cells + nav,
                           "select": ["Brows_Up"], "lang": lang}))
    placed = {str(x) for line in order for x in line if x is not None}
    return pads, len(placed - used)


def _unique(name, taken):
    name = _plain(name or "Board")[:NAME_MAX] or "Board"
    out, n = name, 2
    while out in taken:
        out, n = "%s %d" % (name, n), n + 1
    taken.add(out)
    return out


def load(path, taken=()):
    """A .obf or .obz file -> ([pads], buttons left out in total). taken: pad names in use (new names avoid them).
    ValueError when it is not a board file."""
    path = Path(path)
    taken = set(taken)
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                def read(name):                 # (sizes checked first: a small zip can unpack to gigabytes)
                    if z.getinfo(name).file_size > MAX_FILE:
                        raise ValueError("%s is too big" % name)
                    return z.read(name)
                if sum(i.file_size for i in z.infolist()) > MAX_TOTAL:
                    raise ValueError("too big unpacked")
                manifest = json.loads(read("manifest.json"))
                paths = (manifest.get("paths") or {}).get("boards") or {}
                boards = {bid: json.loads(read(p)) for bid, p in paths.items()}
                root = manifest.get("root")
        else:
            if path.stat().st_size > MAX_FILE:
                raise ValueError("too big")
            b = json.loads(path.read_text(encoding="utf-8"))
            boards, paths, root = {str(b.get("id") or "1"): b}, {}, None
    except (KeyError, ValueError, TypeError, AttributeError, OSError, zipfile.BadZipFile) as e:
        raise ValueError("not an Open Board Format file: %s" % e)
    names = {}
    for bid, b in boards.items():
        if not isinstance(b, dict) or "buttons" not in b:
            raise ValueError("not an Open Board Format file: board %s has no buttons" % bid)
        names[bid] = _unique(str(b.get("name") or bid), taken)
        if bid in paths:
            names[paths[bid]] = names[bid]
        if root and paths.get(bid) == root:
            names[":root"] = names[bid]
    out, dropped = [], 0
    for bid, b in boards.items():
        try:
            made, d = board_to_pads(b, names[bid], names, taken)
        except (TypeError, ValueError, AttributeError) as e:     # (rows "many", a grid that is not a list ...)
            raise ValueError("not an Open Board Format file: board %s: %s" % (bid, e))
        out += [p for p in made if p is not None]
        dropped += d
    if root and ":root" in names:               # the root board first
        out.sort(key=lambda p: p["name"] != names[":root"])
    return out, dropped
