"""Exploring a window element by element, as a screen reader's object navigation does: the next or previous thing in
it (in reading order, depth first, leaving out empty containers), the thing it sits in, the first thing inside it;
then pressing, ticking or expanding the current one, giving it the keyboard focus, or putting the mouse pointer on it.
For people who cannot use a keyboard this replaces Tab and the arrow keys: any gesture, voice command or switch can
step through a window.

The walk is the same everywhere (Walk); a tree answers the questions (LinuxTree: AT-SPI with dbus-send; on Windows
platforms/winuia.WinTree: UI Automation's control view). Questions go to other programs: called on a thread of its
own, never from the window's thread. Nothing is stored or logged."""
import re
import subprocess

from .focusread import atspi_info

MAX_SKIP = 400                  # (empty containers left out in one step, at most)
CELL_UP, MAX_CELLS = 8, 2000   # (a cell's table at most this far up; rows / cells looked at)
LIST_MOST = 500                 # (a list of headings, links ...: at most this many)
READ_MOST, READ_WORDS = 400, 5000   # (reading on: at most this many parts / words at a time)
MAX_FIND = 6000                 # (elements looked at for the next heading, link ..., at most)
KINDS = ("heading", "link", "field", "button", "list", "table")     # (jumps, as screen readers' quick keys H K F B L T)
CELL_WAYS = ("cell right", "cell left", "cell below", "cell above")
WAYS = ("here", "next", "previous", "parent", "child", "first", "read on", "activate", "focus", "pointer") + tuple(
    "%s %s" % (w, k) for k in KINDS for w in ("next", "previous", "list")) + CELL_WAYS


class Walk:
    """Where the explorer is in one window. tree: root(start) -> (window, start element), parent, first, last, next,
    prev (each element or None), same(a, b), info(e) -> dict (focusread), act(e) -> what was done ("" for nothing),
    focus(e) -> bool, rect(e) -> (x, y, w, h) or None."""

    def __init__(self, tree):
        self.tree = tree
        self.window = self.here = None

    def start(self, focus=None):
        """Begin at what has the keyboard focus (or the window itself). -> the element."""
        self.window, self.here = self.tree.root(focus)
        return self.here

    def _worth(self, e):
        """Said: it has a name or a value, or can get the keyboard (an unnamed button still is one)."""
        info = self.tree.info(e) or {}
        return bool((info.get("name") or "").strip() or (info.get("value") or "").strip() or info.get("focusable"))

    def _after(self, e, top=None):
        """The next element in reading order (depth first) within the window (or top); None at its end."""
        t = self.tree
        top = top if top is not None else self.window
        c = t.first(e)
        if c is not None:
            return c
        while e is not None and not t.same(e, top):
            s = t.next(e)
            if s is not None:
                return s
            e = t.parent(e)
        return None

    def _before(self, e, top=None):
        t = self.tree
        if e is None or t.same(e, top if top is not None else self.window):
            return None
        s = t.prev(e)
        if s is None:
            return t.parent(e)
        while True:
            c = t.last(s)
            if c is None:
                return s
            s = c

    def find(self, kind, way):
        """The next / previous element of a kind (KINDS) in reading order, through the whole window; None when there
        is none (the explorer stays). tree.kind(e) answers cheaply (one or two questions, not all of info)."""
        t = self.tree
        if self.here is None:
            return None
        if hasattr(t, "fresh"):
            t.fresh()
        move = self._after if way == "next" else self._before
        e = self.here
        top = t.document(e) if hasattr(t, "document") else None     # (in a web page: its headings, not the browser's)
        for _ in range(MAX_FIND):
            e = move(e, top)
            if e is None:
                return None
            if t.kind(e) == kind:
                self.here = e
                return e
        return None

    def _past(self, e, top=None):
        """The next element in reading order after e and everything inside it."""
        t = self.tree
        top = top if top is not None else self.window
        while e is not None and not t.same(e, top):
            s = t.next(e)
            if s is not None:
                return s
            e = t.parent(e)
        return None

    def collect(self, most=READ_MOST):
        """What reading on from here says, in order: [(words, element)]. Headings, links, buttons and fields as a
        whole ("Welcome, heading level 1"), other text from the elements that hold it (the innermost); inside a web
        page or document only its own text. Starts with the element the explorer is on."""
        from .focusread import describe
        t = self.tree
        if self.here is None:
            return []
        if hasattr(t, "fresh"):
            t.fresh()
        top = t.document(self.here) if hasattr(t, "document") else None
        out, e, words = [], self.here, 0
        for _ in range(MAX_FIND):
            if e is None or len(out) >= most or words >= READ_WORDS:
                break
            kind = t.kind(e)
            if kind in ("heading", "link", "button", "field"):
                said = describe(t.info(e))
                after = self._past(e, top)
            else:
                first = t.first(e)
                info = t.info(e) if first is None else None
                said = " ".join(str((info or {}).get("name") or "").split()) if info else ""
                after = first if first is not None else self._past(e, top)
            if said:
                if out and out[-1][2] and (said == out[-1][0] or said.startswith(out[-1][0] + ",")):
                    out.pop()                   # (a field's label read as text, then again as the field's name)
                out.append((said, e, kind not in ("heading", "link", "button", "field")))
                words += len(said.split())
            e = after
        return [(said, e) for said, e, _ in out]

    def all_of(self, kind, most=LIST_MOST):
        """Every element of a kind in the page (or window) the explorer is in, from its start: [(words, element)]."""
        from .focusread import describe
        t = self.tree
        if self.here is None:
            return []
        if hasattr(t, "fresh"):
            t.fresh()
        top = (t.document(self.here) if hasattr(t, "document") else None) or self.window
        out, e = [], top
        for _ in range(MAX_FIND):
            e = self._after(e, top)
            if e is None or len(out) >= most:
                break
            if t.kind(e) == kind:
                out.append((describe(t.info(e)), e))
        if top is self.window and hasattr(t, "document"):     # (from outside a page: the page's own, if it has any,
            inside = [x for x in out if t.document(x[1]) is not None]   # not the browser's toolbar)
            out = inside or out
        return out

    def _cell(self):
        """The table cell the explorer is in (itself or one around it) and its row, or (None, None)."""
        t = self.tree
        e = self.here
        for _ in range(CELL_UP):
            if e is None or t.same(e, self.window):
                break
            if t.part(e) == "cell":
                return e, t.parent(e)
            e = t.parent(e)
        return None, None

    def _cells(self, row):
        out, c = [], self.tree.first(row)
        while c is not None and len(out) < MAX_CELLS:
            if self.tree.part(c) == "cell":
                out.append(c)
            c = self.tree.next(c)
        return out

    def _rows(self, row):
        """Every row of the table a row is in, in order (rows may sit in groups: head, body)."""
        t = self.tree
        table = row
        for _ in range(CELL_UP):
            table = t.parent(table)
            if table is None or t.kind(table) == "table":
                break
        if table is None:
            return [row]
        return self._rows_of(table) or [row]

    def _rows_of(self, table):
        t = self.tree
        rows = []

        def under(e, depth):
            c = t.first(e)
            while c is not None and len(rows) < MAX_CELLS:
                if t.part(c) == "row":
                    rows.append(c)
                elif depth < 3:
                    under(c, depth + 1)
                c = t.next(c)
        under(table, 0)
        return rows

    def cell(self, way):
        """Move in a table: "cell right", "cell left", "cell below", "cell above". -> {"cell": the element,
        "row": 1-based, "column": 1-based, "header": the column's first cell (moving sideways) or None}, None at the
        table's edge, or {} when the explorer is not in a table."""
        t = self.tree
        if not hasattr(t, "part") or self.here is None:
            return {}
        if hasattr(t, "fresh"):
            t.fresh()
        if hasattr(t, "grid_cell"):             # (the program's own table interface, when it has one)
            got = t.grid_cell(self.here, way)
            if got is not False:
                if got:
                    self.here = got["cell"]
                return got
        cell, row = self._cell()
        if cell is None and (t.kind(self.here) == "table" or t.part(self.here) == "row"):
            row = self.here if t.part(self.here) == "row" else next(iter(self._rows_of(self.here)), None)
            first = self._cells(row) if row is not None else []
            if first:                           # (on the table itself: its first cell)
                self.here = first[0]
                return {"cell": first[0], "row": 1, "column": 1, "header": None}
        if cell is None or row is None:
            return {}
        cells = self._cells(row)
        col = next((i for i, c in enumerate(cells) if t.same(c, cell)), 0)
        rows = self._rows(row)
        r = next((i for i, x in enumerate(rows) if t.same(x, row)), 0)
        if way in ("cell right", "cell left"):
            col += 1 if way == "cell right" else -1
            if not 0 <= col < len(cells):
                return None
            target = cells[col]
        else:
            r += 1 if way == "cell below" else -1
            if not 0 <= r < len(rows):
                return None
            others = self._cells(rows[r])
            if not others:
                return None
            target = others[min(col, len(others) - 1)]
            col = min(col, len(others) - 1)
        header = None
        if way in ("cell right", "cell left") and r > 0:
            top = self._cells(rows[0])
            header = top[col] if col < len(top) else None
        self.here = target
        return {"cell": target, "row": r + 1, "column": col + 1, "header": header}

    def step(self, way):
        """Move: "next", "previous", "parent", "child", "first" (the window's first thing). -> the new element, or
        None when there is nothing that way (the explorer stays)."""
        t = self.tree
        if self.here is None:
            return None
        if hasattr(t, "fresh"):
            t.fresh()                           # (the window may have changed since the last step)
        if way == "first":
            e = self.window
            way = "next"
        elif way == "parent":
            e = t.parent(self.here) if not t.same(self.here, self.window) else None
            for _ in range(MAX_SKIP):           # (an unnamed container: the one around it)
                if e is None or t.same(e, self.window) or self._worth(e):
                    break
                e = t.parent(e)
            if e is not None:
                self.here = e
            return e
        elif way == "child":
            e = t.first(self.here)
            for _ in range(MAX_SKIP):
                if e is None or self._worth(e):
                    break
                e = self._after(e)
            if e is not None:
                self.here = e
            return e
        else:
            e = self.here
        move = self._after if way == "next" else self._before
        for _ in range(MAX_SKIP):
            e = move(e)
            if e is None:
                return None
            if t.same(e, self.window) or self._worth(e):
                break
        else:
            return None
        self.here = e
        return e


# --- Linux: AT-SPI ------------------------------------------------------------------------------------------------
APP_ROOT = "/org/a11y/atspi/accessible/root"
# AT-SPI roles (atspi-constants.h) -> the kinds jumped to
ATSPI_KINDS = {83: "heading", 88: "link", 79: "field", 40: "field", 11: "field", 52: "field", 7: "field", 44: "field",
               51: "field", 98: "field", 43: "button", 62: "button", 31: "list", 55: "table", 66: "table"}
DOCUMENT_ROLES = {82, 94, 95}
ATSPI_CELLS, ATSPI_ROW = {56, 10, 47, 57, 58}, 90      # (table cell, column / row headers; table row)   # (document frame, document text, document web)
FOCUSABLE = 11                  # (AT-SPI StateType)


class LinuxTree:
    """AT-SPI asked with dbus-send (PySide cannot read its structured answers). An element is (bus name, path)."""

    def __init__(self, address, run=subprocess.run):
        self.address, self.run = address, run
        self._kids = {}

    def call(self, e, *method):
        try:
            r = self.run(["dbus-send", "--bus=" + self.address, "--print-reply", "--dest=" + e[0], e[1]] + list(method),
                         capture_output=True, text=True, timeout=1)
        except (OSError, subprocess.SubprocessError):
            return ""
        return r.stdout if r.returncode == 0 else ""

    def parent(self, e):
        got = re.search(r'string\s+"([^"]+)"\s+object path\s+"([^"]+)"', self.call(
            e, "org.freedesktop.DBus.Properties.Get", "string:org.a11y.atspi.Accessible", "string:Parent"))
        if not got or got.group(2) == APP_ROOT or got.group(2) == "/org/a11y/atspi/null":
            return None
        return got.group(1), got.group(2)

    def fresh(self):
        self._kids = {}

    def children(self, e):
        if e not in self._kids:
            self._kids[e] = re.findall(r'string\s+"([^"]+)"\s+object path\s+"([^"]+)"',
                                       self.call(e, "org.a11y.atspi.Accessible.GetChildren"))
        return self._kids[e]

    def root(self, focus):
        """The window (the top element under its program) around the focus."""
        self._kids = {}
        if focus is None:
            return None, None
        e = focus
        for _ in range(200):
            p = self.parent(e)
            if p is None:
                return e, focus
            e = p
        return e, focus

    def first(self, e):
        kids = self.children(e)
        return kids[0] if kids else None

    def last(self, e):
        kids = self.children(e)
        return kids[-1] if kids else None

    def _sibling(self, e, by):
        p = self.parent(e)
        kids = self.children(p) if p is not None else []
        if e not in kids:
            return None
        i = kids.index(e) + by
        return kids[i] if 0 <= i < len(kids) else None

    def next(self, e):
        return self._sibling(e, 1)

    def prev(self, e):
        return self._sibling(e, -1)

    def same(self, a, b):
        return a == b

    def document(self, e):
        """The web page or document around an element (its jumps stay inside it), or None."""
        for _ in range(200):
            if e is None:
                return None
            got = re.search(r"uint32\s+(\d+)", self.call(e, "org.a11y.atspi.Accessible.GetRole"))
            if got and int(got.group(1)) in DOCUMENT_ROLES:
                return e
            e = self.parent(e)
        return None

    def kind(self, e):
        got = re.search(r"uint32\s+(\d+)", self.call(e, "org.a11y.atspi.Accessible.GetRole"))
        return ATSPI_KINDS.get(int(got.group(1))) if got else None

    def _role(self, e):
        got = re.search(r"uint32\s+(\d+)", self.call(e, "org.a11y.atspi.Accessible.GetRole"))
        return int(got.group(1)) if got else None

    def _ints(self, e, *method):
        return [int(x) for x in re.findall(r"int32\s+(-?\d+)", self.call(e, *method))]

    def _table_size(self, table):
        got = [self._ints(table, "org.freedesktop.DBus.Properties.Get", "string:org.a11y.atspi.Table", "string:" + n)
               for n in ("NRows", "NColumns")]
        return (got[0][0], got[1][0]) if all(got) else None

    def grid_cell(self, e, way):
        """A move in a table through AT-SPI's Table interface (cells straight under the table, as in GTK lists, or in
        rows, through TableCell). -> as Walk.cell; False when the table has no such interface (Walk then follows its
        rows)."""
        table, cell = None, None
        x = e
        for _ in range(CELL_UP):
            if x is None:
                break
            role = self._role(x)
            if role in ATSPI_CELLS and cell is None:
                cell = x
            if role in (55, 66):
                table = x
                break
            x = self.parent(x)
        if table is None:
            return False
        size = self._table_size(table)
        if size is None:
            return False
        rows, cols = size
        if cell is None:                        # (on the table itself: its first cell)
            r, c = 0, 0
        elif self.parent(cell) == table:
            index = self._ints(cell, "org.a11y.atspi.Accessible.GetIndexInParent")
            got = [self._ints(table, "org.a11y.atspi.Table." + m, "int32:%d" % index[0])
                   for m in ("GetRowAtIndex", "GetColumnAtIndex")] if index else []
            if not all(got):
                return False
            r, c = got[0][0], got[1][0]
            if self._role(cell) in (10, 57):    # (a column header: above the first row)
                r = -1
        else:
            got = self._ints(cell, "org.a11y.atspi.TableCell.GetRowColumnSpan")
            if len(got) < 2:
                return False
            r, c = got[0], got[1]
        if cell is not None:
            r, c = {"cell right": (r, c + 1), "cell left": (r, c - 1), "cell below": (r + 1, c),
                    "cell above": (r - 1, c)}[way]
        if not (0 <= r < rows and 0 <= c < cols):
            return None
        got = re.search(r'string\s+"([^"]+)"\s+object path\s+"([^"]+)"', self.call(
            table, "org.a11y.atspi.Table.GetAccessibleAt", "int32:%d" % r, "int32:%d" % c))
        if not got or got.group(2) == "/org/a11y/atspi/null":
            return None
        header = None
        if way in ("cell right", "cell left"):
            h = re.search(r'string\s+"([^"]+)"\s+object path\s+"([^"]+)"', self.call(
                table, "org.a11y.atspi.Table.GetColumnHeader", "int32:%d" % c))
            if h and h.group(2) != "/org/a11y/atspi/null":
                header = (h.group(1), h.group(2))
        return {"cell": (got.group(1), got.group(2)), "row": r + 1, "column": c + 1, "header": header}

    def part(self, e):
        """"row" or "cell" of a table, else None."""
        got = re.search(r"uint32\s+(\d+)", self.call(e, "org.a11y.atspi.Accessible.GetRole"))
        role = int(got.group(1)) if got else None
        return "cell" if role in ATSPI_CELLS else "row" if role == ATSPI_ROW else None

    def info(self, e):
        info = atspi_info(self.address, e[0], e[1], self.run)
        if info.get("role") and ATSPI_KINDS.get(info.get("number")) == "heading":
            level = re.search(r'string\s+"level"\s+string\s+"(\d+)"', self.call(e, "org.a11y.atspi.Accessible.GetAttributes"))
            info["level"] = int(level.group(1)) if level else None
        kind = ATSPI_KINDS.get(info.get("number"))
        if kind == "list":
            info["items"] = len(self.children(e))
        elif kind == "table":
            got = [re.search(r"int32\s+(-?\d+)", self.call(e, "org.freedesktop.DBus.Properties.Get",
                                                           "string:org.a11y.atspi.Table", "string:" + n))
                   for n in ("NRows", "NColumns")]
            if all(got):
                info["rows"], info["columns"] = (int(g.group(1)) for g in got)
        words = [int(x) for x in re.findall(r"uint32\s+(\d+)", self.call(e, "org.a11y.atspi.Accessible.GetState"))]
        bits = sum(w << (32 * i) for i, w in enumerate(words))
        info["focusable"] = bool(bits >> FOCUSABLE & 1)
        return info

    def act(self, e):
        """Its first action (press, toggle, open ...): -> the action's name, or "" when it has none."""
        names = re.findall(r'string\s+"([^"]*)"', self.call(e, "org.a11y.atspi.Action.GetName", "int32:0"))
        if not self.call(e, "org.a11y.atspi.Action.DoAction", "int32:0"):
            return ""
        return names[0] if names else "done"

    def focus(self, e):
        return "true" in self.call(e, "org.a11y.atspi.Component.GrabFocus")

    def rect(self, e):
        got = [int(x) for x in re.findall(r"int32\s+(-?\d+)", self.call(e, "org.a11y.atspi.Component.GetExtents",
                                                                         "uint32:0"))]
        return tuple(got[:4]) if len(got) >= 4 and got[2] > 0 and got[3] > 0 else None


MOVES = ("next", "previous", "parent", "child", "first")


def run(walk, way, focus=None):
    """One explorer command (WAYS) on the window in front. A new window in front (or "here"): the explorer starts
    again at the keyboard focus. -> {"info": what the explorer is on, "rect": where, "new": started again, "edge":
    the way that had nothing more, "done": what activating did ("" nothing), "focused": bool}; {} with no window."""
    t = walk.tree
    if way == "go":                             # (an element picked from a list: given the keyboard, its window too)
        walk.here = focus
        out = {"focused": bool(t.focus(focus))}
        try:
            out["info"], out["rect"] = t.info(focus), t.rect(focus)
        except OSError:
            out["info"] = out["rect"] = None
        return out
    window, start = t.root(focus)
    if window is None:
        return {}
    out = {}
    if walk.window is None or not t.same(window, walk.window) or way == "here" or walk.here is None:
        walk.window, walk.here = window, start
        out["new"] = True
    if way in MOVES and (way == "first" or not out.get("new")):
        if walk.step(way) is None:
            out["edge"] = way
    elif way.startswith("list ") and way[5:] in KINDS:
        out["found"] = walk.all_of(way[5:])
    elif way.partition(" ")[2] in KINDS:
        direction, _, kind = way.partition(" ")
        if walk.find(kind, direction) is None:
            out["none"] = kind
    elif way in CELL_WAYS:
        got = walk.cell(way)
        if got is None:
            out["edge"] = way
        elif not got:
            out["none"] = "cell"
        else:
            out["row"], out["column"] = got["row"], got["column"]
            if got["header"] is not None:
                try:
                    out["header"] = t.info(got["header"]).get("name") or None
                except OSError:
                    pass
    elif way == "read on":
        out["parts"] = [(words, t.rect(e), e) for words, e in walk.collect()]
    elif way == "activate":
        out["done"] = t.act(walk.here)
    elif way == "focus":
        out["focused"] = bool(t.focus(walk.here))
    try:
        out["info"] = t.info(walk.here)
        out["rect"] = t.rect(walk.here)
    except OSError:                             # (pressing it closed its window: what it did is still told)
        out["info"] = out["rect"] = None
        walk.here = None
    return out
