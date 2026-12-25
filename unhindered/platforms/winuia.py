"""UI Automation (the accessibility interface of Windows, the one screen readers use), as far as this app needs it: the
text field that has the keyboard, its text, its text cursor and where they are on the screen, and whether it is a
password field. Called directly through its COM interface (ctypes; no extra package).

The questions go to other programs, which may be slow or hang: all of them are asked on one thread of its own
(ask()), with a time limit, and never about this program's own windows (it would wait for itself).
Text comes back with line breaks as one character ("\\n"), as UI Automation counts them in its moves; places in it
are counted the same way. Nothing is stored or logged."""
import ctypes
import os
import queue
import threading
import uuid

CLSID, IID = "ff48dba4-60ef-4201-aa87-54103eef594e", "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"    # CUIAutomation, IUIAutomation
TEXT, TEXT2, VALUE = 10014, 10024, 10002        # pattern numbers
IID_TEXT = "32eba289-3583-42c9-9c59-3b6d9a1e9b6a"
IID_TEXT2 = "506a921a-fcc9-409f-b23b-37eb74106872"
START, END = 0, 1
CHARACTER, DOCUMENT = 0, 6
LONGEST = 400_000               # a longer document is not asked for as a whole
TIMEOUT_S = 0.6


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class RECT(ctypes.Structure):
    _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]


class ComError(OSError):
    pass


class Com:
    """A COM object: call(number of the method, argument types, arguments); let go of when no longer used."""

    def __init__(self, ptr):
        self.ptr = ptr

    def call(self, n, types=(), *args):
        table = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        hr = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[n])(self.ptr, *args)
        if hr < 0:
            raise ComError("0x%08x" % (hr & 0xFFFFFFFF))
        return hr

    def get(self, n, kind=ctypes.c_void_p, types=(), *args):
        """A method whose last argument gives the answer back."""
        out = kind()
        self.call(n, (*types, ctypes.POINTER(kind)), *args, ctypes.byref(out))
        return out.value

    def obj(self, n, types=(), *args):
        ptr = self.get(n, ctypes.c_void_p, types, *args)
        return type(self)(ptr) if ptr else None

    def obj_first(self, n, types=(), *args, after=((), ())):
        """obj() for a method whose answer is not its last argument: after = the types and values that follow it."""
        out = ctypes.c_void_p()
        self.call(n, (*types, ctypes.c_void_p, *after[0]), *args, ctypes.byref(out), *after[1])
        return type(self)(out.value) if out.value else None

    def text(self, n, types=(), *args):
        ptr = self.get(n, ctypes.c_void_p, types, *args)
        if not ptr:
            return ""
        ole = _ole()
        try:
            return ctypes.wstring_at(ptr, ole.SysStringLen(ptr))
        finally:
            ole.SysFreeString(ptr)

    def __del__(self):
        ptr, self.ptr = self.ptr, None
        if ptr:
            self._let_go(ptr)

    def _let_go(self, ptr):
        if THREAD is not None and threading.current_thread() is THREAD:
            table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(ptr)
        elif THREAD is not None:                # (let go of on the thread it belongs to)
            JOBS.put((lambda: Com(ptr) and None, None, None))


_OLE = None


def _ole():
    global _OLE
    if _OLE is None:
        o = ctypes.WinDLL("oleaut32")
        o.SysStringLen.argtypes, o.SysFreeString.argtypes = [ctypes.c_void_p], [ctypes.c_void_p]
        for n, args in (("SafeArrayGetUBound", [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]),
                        ("SafeArrayAccessData", [ctypes.c_void_p, ctypes.c_void_p]),
                        ("SafeArrayUnaccessData", [ctypes.c_void_p]), ("SafeArrayDestroy", [ctypes.c_void_p])):
            getattr(o, n).argtypes = args
        _OLE = o
    return _OLE


# --- the thread that asks --------------------------------------------------------------------------------------------
JOBS, THREAD, _LOCK, _AUTO = queue.Queue(), None, threading.Lock(), None


def _run():
    global _AUTO
    ole = ctypes.WinDLL("ole32")
    ole.CoInitializeEx(None, 0)                 # (multithreaded: the way for UI Automation clients)
    ptr = ctypes.c_void_p()
    ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
    hr = ole.CoCreateInstance(ctypes.byref(GUID(CLSID)), None, 1, ctypes.byref(GUID(IID)), ctypes.byref(ptr))
    _AUTO = Com(ptr.value) if hr >= 0 and ptr.value else None
    while True:
        work, out, done = JOBS.get()
        try:
            got = work()
        except (ComError, OSError, ValueError):
            got = None
        if done is not None:
            out.append(got)
            done.set()


def ask(work, timeout=TIMEOUT_S):
    """work() on the asking thread. -> its answer; None when it failed or took too long (the answer is then dropped)."""
    global THREAD
    if THREAD is not None and threading.current_thread() is THREAD:
        return work()
    with _LOCK:
        if THREAD is None:
            THREAD = threading.Thread(target=_run, name="ui automation", daemon=True)
            THREAD.start()
    out, done = [], threading.Event()
    JOBS.put((work, out, done))
    return out[0] if done.wait(timeout) and out else None


# --- the field with the keyboard ------------------------------------------------------------------------------------
def front_pid():
    """The process of the window in front (0: none)."""
    u, pid = ctypes.WinDLL("user32"), ctypes.c_ulong()
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    hwnd = u.GetForegroundWindow()
    if hwnd:
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


class Field:
    """The element that has the keyboard. Its methods are called on the asking thread (ask)."""

    def __init__(self, element):
        self.element = element
        self.pid = element.get(20, ctypes.c_int)
        self.password = bool(element.get(35, ctypes.c_int))
        self.two = False
        self.pattern = None
        if self.password:
            return                              # (never asked for its text)
        for number, iid in ((TEXT2, IID_TEXT2), (TEXT, IID_TEXT)):
            try:
                ptr = element.get(14, ctypes.c_void_p, (ctypes.c_int, ctypes.c_void_p), number, ctypes.byref(GUID(iid)))
            except ComError:
                ptr = None
            if ptr:
                self.pattern, self.two = Com(ptr), number == TEXT2
                break

    def key(self):
        """Tells one field from another."""
        try:
            arr = self.element.get(4)
            return tuple(_array(arr, ctypes.c_int))
        except (ComError, OSError):
            return ()

    def document(self):
        return self.pattern.obj(7) if self.pattern is not None else None

    def caret(self):
        """The text cursor as an empty range (the end of the selection being made when there is one); None: unknown."""
        if self.pattern is None:
            return None
        if self.two:
            active = ctypes.c_int()
            try:
                got = self.pattern.obj(10, (ctypes.c_void_p,), ctypes.byref(active))
                if got is not None:
                    return got
            except ComError:
                pass
        some = self.pattern.obj(5)              # (the selection: an empty one is the cursor)
        if some is None or not some.get(3, ctypes.c_int):
            return None
        r = some.obj(4, (ctypes.c_int,), 0)
        if r is not None:
            _endpoint(r, START, r, END)
        return r

    def place(self, caret):
        """How many characters come before the cursor (counted by the program: no text is sent)."""
        return -_move(caret.obj(3), START, -10_000_000)

    def before(self, caret, n):
        """Up to n characters before the cursor."""
        r = caret.obj(3)
        _move(r, START, -n)
        return _text(r)

    def after(self, caret, n):
        r = caret.obj(3)
        _move(r, END, n)
        return _text(r)

    def whole(self):
        """(text, the cursor's place in it), or None."""
        caret, doc = self.caret(), self.document()
        if caret is None or doc is None:
            return None
        text = _text(doc)
        return text, min(self.place(caret), len(text))

    def between(self, start, end):
        r = self.document()
        _endpoint(r, END, r, START)
        _move(r, END, end)
        _move(r, START, start)
        return r

    def slice(self, start, end):
        return _text(self.between(max(start, 0), end))

    def caret_rect(self):
        """Where the cursor is on the screen (x, y, w, h): the edge of the character after or before it."""
        caret = self.caret()
        if caret is None:
            return None
        for which, n in ((END, 1), (START, -1)):
            r = caret.obj(3)
            _move(r, which, n)
            if _text(r) in ("\n", "", "\r"):
                continue                        # (a line's end has no box of its own)
            boxes = [b for b in _boxes(r) if b[3] > 0]
            if boxes:
                x, y, w, h = boxes[0] if n > 0 else boxes[-1]
                return (round(x if n > 0 else x + w), round(y), 1, round(h))
        for b in _boxes(caret):
            if b[3] > 0:
                return round(b[0]), round(b[1]), 1, round(b[3])
        r = RECT()                              # an empty field: its left edge
        self.element.call(43, (ctypes.c_void_p,), ctypes.byref(r))
        if 0 < r.bottom - r.top < 80 and not self.before(caret, 1):
            return r.left + 2, r.top, 1, r.bottom - r.top
        return None

    def boxes(self, start, end):
        """The screen rectangles of text[start:end], one per line."""
        r = self.between(start, end)
        return [tuple(round(v) for v in b) for b in _boxes(r) if b[2] > 0 and b[3] > 0]


def _endpoint(r, mine, other, theirs):
    r.call(15, (ctypes.c_int, ctypes.c_void_p, ctypes.c_int), mine, other.ptr, theirs)


def _move(r, which, n):
    return r.get(14, ctypes.c_int, (ctypes.c_int, ctypes.c_int, ctypes.c_int), which, CHARACTER, n) if n else 0


def _text(r):
    return r.text(12, (ctypes.c_int,), LONGEST).replace("\r\n", "\n").replace("\r", "\n")


def _array(ptr, kind):
    """The numbers of a SAFEARRAY (let go of after)."""
    if not ptr:
        return []
    ole, top, data = _ole(), ctypes.c_long(), ctypes.c_void_p()
    try:
        if ole.SafeArrayGetUBound(ptr, 1, ctypes.byref(top)) < 0 or ole.SafeArrayAccessData(ptr, ctypes.byref(data)) < 0:
            return []
        out = list(ctypes.cast(data, ctypes.POINTER(kind))[:top.value + 1])
        ole.SafeArrayUnaccessData(ptr)
        return out
    finally:
        ole.SafeArrayDestroy(ptr)


def _boxes(r):
    v = _array(r.get(10), ctypes.c_double)
    return [tuple(v[i:i + 4]) for i in range(0, len(v) - 3, 4)]


def focused():
    """The Field with the keyboard in another program, or None. On the asking thread."""
    if _AUTO is None or front_pid() == os.getpid():
        return None
    e = _AUTO.obj(8)
    if e is None:
        return None
    f = Field(e)
    return None if f.pid == os.getpid() else f


def password():
    """Whether the keyboard is in a password field: True / False, None = no answer."""
    got = ask(lambda: (lambda e: ("yes" if e.get(35, ctypes.c_int) else "no") if e is not None else None)(
        _AUTO.obj(8) if _AUTO is not None else None), 0.25)
    return None if got is None else got == "yes"


# --- what has the focus (focusread.py) -------------------------------------------------------------------------------
DOCUMENT_TYPE = 50030                           # (UIA_DocumentControlTypeId)
# pattern -> (number, interface, the method giving its state); the interfaces' ids from UIAutomationClient.h
PATTERNS = {"value": (VALUE, "a94cd8b1-0844-4cd6-9d2d-640537ab39e9", 4),
            "range": (10003, "59213f4f-7346-49e5-b120-80555987a148", 4),
            "expand": (10005, "619be086-1f4e-4ee4-bafa-210128738730", 5),
            "toggle": (10015, "94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70", 4)}


def _pattern(element, which):
    number, iid, _ = PATTERNS[which]
    try:
        ptr = element.get(14, ctypes.c_void_p, (ctypes.c_int, ctypes.c_void_p), number, ctypes.byref(GUID(iid)))
    except ComError:
        return None
    return Com(ptr) if ptr else None


def focus_info():
    """What has the keyboard focus in another program, for saying it: {key, name, role, value, checked, expanded,
    enabled, password}, or None (this program, or nothing). On the asking thread."""
    if _AUTO is None or front_pid() == os.getpid():
        return None
    e = _AUTO.obj(8)
    if e is None or e.get(20, ctypes.c_int) == os.getpid():
        return None
    return element_info(e)


def element_info(e):
    """What an element is (focus_info's answer for any element). On the asking thread."""
    info = {"name": e.text(23), "role": e.text(22), "enabled": bool(e.get(28, ctypes.c_int)),
            "password": bool(e.get(35, ctypes.c_int)), "value": "", "checked": None, "expanded": None}
    try:
        info["key"] = tuple(_array(e.get(4), ctypes.c_int))
    except (ComError, OSError):
        info["key"] = (info["name"], info["role"])
    if not info["password"] and e.get(21, ctypes.c_int) not in (DOCUMENT_TYPE, 50005):    # (a whole document: not read
        # out; a link's value is its web address, not said)
        p = _pattern(e, "value")
        if p is not None:
            info["value"] = p.text(PATTERNS["value"][2])
        else:
            p = _pattern(e, "range")
            if p is not None:
                info["value"] = "%g" % p.get(PATTERNS["range"][2], ctypes.c_double)
    p = _pattern(e, "toggle")
    if p is not None:
        info["checked"] = {0: False, 1: True}.get(p.get(PATTERNS["toggle"][2], ctypes.c_int))
    p = _pattern(e, "expand")
    if p is not None:
        info["expanded"] = {0: False, 1: True, 2: True}.get(p.get(PATTERNS["expand"][2], ctypes.c_int))
    info["focusable"] = bool(e.get(27, ctypes.c_int))
    info["level"] = heading_level(e)
    kind = e.get(21, ctypes.c_int)
    if kind == 50008:                           # (a list: how many items)
        walker, n = _AUTO.obj(14), 0
        c = walker.obj(4, (ctypes.c_void_p,), e.ptr) if walker is not None else None
        while c is not None and n < 10000:
            n += 1
            c = walker.obj(6, (ctypes.c_void_p,), c.ptr)
        info["items"] = n
    elif kind in (50036, 50028):                # (a table: rows and columns, from its grid)
        try:
            ptr = e.get(14, ctypes.c_void_p, (ctypes.c_int, ctypes.c_void_p), 10006,
                        ctypes.byref(GUID("414c3cdc-856b-4f5b-8538-3131c6302550")))
        except ComError:
            ptr = None
        if ptr:
            g = Com(ptr)
            info["rows"], info["columns"] = g.get(4, ctypes.c_int), g.get(5, ctypes.c_int)   # (row / column count)
    return info


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("value", ctypes.c_longlong), ("more", ctypes.c_longlong)]


HEADING_LEVEL, HEADING_NONE = 30173, 80050     # (UIA_HeadingLevelPropertyId; HeadingLevel_None, then 1-9)
# control types (UIA_*ControlTypeId) -> the kinds jumped to (explore.KINDS)
WIN_KINDS = {50005: "link", 50004: "field", 50003: "field", 50016: "field", 50002: "field", 50013: "field",
             50015: "field", 50000: "button", 50031: "button", 50008: "list", 50036: "table", 50028: "table"}


def heading_level(e):
    """1-9 for a heading (web pages, documents), else None. Asked only of text elements (cheap for the rest)."""
    try:
        if e.get(21, ctypes.c_int) != 50020:    # (a heading is a Text element with a level)
            return None
        v = VARIANT()
        e.call(10, (ctypes.c_int, ctypes.POINTER(VARIANT)), HEADING_LEVEL, ctypes.byref(v))
    except ComError:
        return None
    level = (v.value & 0xFFFFFFFF) - HEADING_NONE if v.vt == 3 else 0     # (VT_I4)
    return level if 1 <= level <= 9 else None


GRID_ITEM_AVAILABLE = 30029    # (UIA_IsGridItemPatternAvailablePropertyId: a table or grid cell)


def is_grid_item(e):
    try:
        v = VARIANT()
        e.call(10, (ctypes.c_int, ctypes.POINTER(VARIANT)), GRID_ITEM_AVAILABLE, ctypes.byref(v))
    except ComError:
        return False
    return v.vt == 11 and v.value & 0xFFFF != 0     # (VT_BOOL)


# --- exploring a window (explore.py) ---------------------------------------------------------------------------------
ACTIONS = {"invoke": (10000, "fb377fbe-8ea6-46d5-9c73-6499642d3059"),
           "select": (10010, "a8efa66a-0fda-421a-9194-38021f3578ea")}


class WinTree:
    """The window in front as UI Automation's control view (what a screen reader walks), for explore.Walk. Every
    method on the asking thread (the whole step is one ask())."""

    def __init__(self):
        self.walker = _AUTO.obj(14) if _AUTO is not None else None     # (IUIAutomation::get_ControlViewWalker)

    def root(self, focus=None):
        u = ctypes.WinDLL("user32")
        u.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = u.GetForegroundWindow()
        if self.walker is None or not hwnd or front_pid() == os.getpid():
            return None, None
        window = _AUTO.obj(6, (ctypes.c_void_p,), hwnd)                  # (ElementFromHandle)
        if window is None:
            return None, None
        e = _AUTO.obj(8)
        if e is not None and e.get(20, ctypes.c_int) == window.get(20, ctypes.c_int):
            return window, e
        return window, window

    def _go(self, n, e):
        try:
            return self.walker.obj(n, (ctypes.c_void_p,), e.ptr)
        except ComError:
            return None

    def parent(self, e):
        return self._go(3, e)

    def first(self, e):
        return self._go(4, e)

    def last(self, e):
        return self._go(5, e)

    def next(self, e):
        return self._go(6, e)

    def prev(self, e):
        return self._go(7, e)

    def same(self, a, b):
        return bool(a is not None and b is not None and
                    _AUTO.get(3, ctypes.c_int, (ctypes.c_void_p, ctypes.c_void_p), a.ptr, b.ptr))

    def info(self, e):
        return element_info(e)

    def document(self, e):
        """The web page or document around an element (jumps stay inside it), or None."""
        for _ in range(200):
            if e is None:
                return None
            try:
                if e.get(21, ctypes.c_int) == DOCUMENT_TYPE:
                    return e
            except ComError:
                return None
            e = self.parent(e)
        return None

    def kind(self, e):
        try:
            kind = WIN_KINDS.get(e.get(21, ctypes.c_int))
        except ComError:
            return None
        return kind or ("heading" if heading_level(e) else None)

    def part(self, e):
        """"row" (its first child is a cell: some browsers give rows the cells' GridItem pattern too), "cell" (it has
        the GridItem pattern) or None."""
        c = self.first(e)
        if c is not None and is_grid_item(c):
            return "row"
        return "cell" if is_grid_item(e) else None

    def act(self, e):
        """Press, tick, pick or open it: -> "pressed", "checked", "not checked", "selected", "expanded", "collapsed",
        or "" when it can do none of those."""
        for name in ("invoke", "select"):
            number, iid = ACTIONS[name]
            try:
                ptr = e.get(14, ctypes.c_void_p, (ctypes.c_int, ctypes.c_void_p), number, ctypes.byref(GUID(iid)))
            except ComError:
                ptr = None
            if ptr:
                p = Com(ptr)
                if name == "select" and _pattern(e, "toggle") is not None:
                    break
                p.call(3)
                return "pressed" if name == "invoke" else "selected"
        p = _pattern(e, "toggle")
        if p is not None:
            p.call(3)
            return "checked" if p.get(4, ctypes.c_int) == 1 else "not checked"
        p = _pattern(e, "expand")
        if p is not None:
            if p.get(5, ctypes.c_int) == 0:
                p.call(3)
                return "expanded"
            p.call(4)
            return "collapsed"
        return ""

    def focus(self, e):
        try:
            e.call(3)                           # (SetFocus)
            return True
        except ComError:
            return False

    def rect(self, e):
        r = RECT()
        try:
            e.call(43, (ctypes.POINTER(RECT),), ctypes.byref(r))
        except ComError:
            return None
        w, h = r.right - r.left, r.bottom - r.top
        return (r.left, r.top, w, h) if w > 0 and h > 0 else None


def front_window():
    """(window handle, its title) of the window in front; (0, "") for none."""
    u = ctypes.WinDLL("user32")
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return 0, ""
    buf = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd, buf, 512)
    return hwnd, buf.value


# --- progress bars (progressread.py) ---------------------------------------------------------------------------------
PROGRESS_TYPE = 50012           # (UIA_ProgressBarControlTypeId)
CONTROL_TYPE = 30003            # (UIA_ControlTypePropertyId)
DESCENDANTS = 4                 # (TreeScope_Descendants)
MOST_BARS = 20


def progress_bars():
    """The progress bars of the window in front: [(their key, current, minimum, maximum)]; [] for none or this
    program's own window. One search of the window (a condition on the control type), then each bar's range."""
    u = ctypes.WinDLL("user32")
    u.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = u.GetForegroundWindow()
    if _AUTO is None or not hwnd or front_pid() == os.getpid():
        return []
    window = _AUTO.obj(6, (ctypes.c_void_p,), hwnd)                          # (ElementFromHandle)
    if window is None:
        return []
    kind = VARIANT()
    kind.vt, kind.value = 3, PROGRESS_TYPE                                   # (VT_I4)
    cond = _AUTO.obj(23, (ctypes.c_int, ctypes.POINTER(VARIANT)), CONTROL_TYPE, ctypes.byref(kind))
    if cond is None:                                                         # (CreatePropertyCondition; a VARIANT
        return []                                                            # by value goes by reference on x64)
    found = window.obj(6, (ctypes.c_int, ctypes.c_void_p), DESCENDANTS, cond.ptr)          # (FindAll)
    if found is None:
        return []
    out = []
    for i in range(min(found.get(3, ctypes.c_int), MOST_BARS)):             # (IUIAutomationElementArray)
        bar = found.obj(4, (ctypes.c_int,), i)
        r = _pattern(bar, "range") if bar is not None else None
        if r is None:
            continue
        try:
            key = tuple(_array(bar.get(4), ctypes.c_int))
        except (ComError, OSError):
            key = (i,)
        try:
            out.append((key, r.get(4, ctypes.c_double), r.get(7, ctypes.c_double), r.get(6, ctypes.c_double)))
        except ComError:
            continue
    return out
