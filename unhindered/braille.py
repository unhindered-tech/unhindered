"""Text -> braille cells, for an on-screen braille view (what a braille display would show; for sighted helpers,
teachers and learners, and for trying braille output without a device).

liblouis (LGPL-2.1+) does the translation when it can be loaded: the copy in models/braille (the Windows builds bundle
liblouis's own Windows release: liblouis.dll and the tables below, loaded with ctypes as a separate, replaceable file),
the "louis" module, or the system's copy (Debian/Ubuntu/Mint package python3-louis, a thin ctypes binding). Without it
a basic built-in table covers letters, digits, the capital and number signs and common punctuation, one cell per
character (no contractions)."""
import ctypes
import importlib.util
import sys
from pathlib import Path

# key -> (shown name, liblouis tables, language of the basic fallback)
TABLES = {
    "nl": ("Dutch, uncontracted", ["nl-NL-g0.utb"], "nl"),
    "en1": ("English (UEB), uncontracted", ["en-ueb-g1.ctb"], "en"),
    "en2": ("English (UEB), contracted", ["en-ueb-g2.ctb"], "en"),
}
SYSTEM_LOUIS = "/usr/lib/python3/dist-packages/louis/__init__.py"
BLANK = 0x2800                                  # Unicode braille patterns start here (bit k = dot k + 1)
UNKNOWN = chr(BLANK + 0xFF)                     # all eight dots: a character the basic table does not know

# the basic table: dot numbers per character (standard 6-dot braille; the same in Dutch and English UEB for these)
_LETTERS = ["1", "12", "14", "145", "15", "124", "1245", "125", "24", "245", "13", "123", "134", "1345", "135", "1234",
            "12345", "1235", "234", "2345", "136", "1236", "2456", "1346", "13456", "1356"]
_PUNCT = {",": "2", ";": "23", ":": "25", ".": "256", "!": "235", "?": "236", "-": "36", "'": "3", " ": ""}
_CAPITAL = {"nl": "46", "en": "6"}
_NUMBER = "3456"

_louis = None
LIBRARY = {"win32": "liblouis.dll", "darwin": "liblouis.dylib"}.get(sys.platform, "liblouis.so")


class Bundled:
    """lou_translate of a liblouis library file (the part of the "louis" binding used here), with its tables in
    <folder>/liblouis/tables (lou_setDataPath)."""
    dotsIO, ucBrl = 4, 64

    def __init__(self, library, data):
        lib = ctypes.CDLL(str(library))
        lib.lou_charSize.restype = ctypes.c_int
        lib.lou_setDataPath.argtypes = (ctypes.c_char_p,)
        lib.lou_translate.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p,
                                      ctypes.POINTER(ctypes.c_int), ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                      ctypes.POINTER(ctypes.c_int), ctypes.c_int)
        self.size = lib.lou_charSize()
        self.coding = "utf_%d_le" % (self.size * 8)
        lib.lou_setDataPath(str(data).encode(sys.getfilesystemencoding()))
        self.lib = lib

    def translate(self, tables, text, mode=0):
        """(cells, the input position of each output cell, the output position of each input character, cursor)."""
        raw = text.encode(self.coding, "surrogatepass")
        inlen = ctypes.c_int(len(raw) // self.size)
        outlen = ctypes.c_int(inlen.value * (4 + self.size * 2))
        out = ctypes.create_string_buffer(outlen.value * self.size)
        in_pos, out_pos = (ctypes.c_int * outlen.value)(), (ctypes.c_int * max(1, inlen.value))()
        cursor = ctypes.c_int(0)
        if not self.lib.lou_translate(",".join(tables).encode(), raw, ctypes.byref(inlen), out, ctypes.byref(outlen),
                                      None, None, out_pos, in_pos, ctypes.byref(cursor), mode):
            raise RuntimeError("liblouis could not translate with %s" % tables)
        cells = out.raw[:outlen.value * self.size].decode(self.coding, "surrogatepass")
        return cells, in_pos[:outlen.value], out_pos[:inlen.value], cursor.value


def bundled(root=None):
    """The liblouis copy in models/braille, or None."""
    from .system import app_dir
    folder = Path(root or app_dir()) / "models" / "braille"
    library = folder / LIBRARY
    if not library.exists():
        return None
    try:
        return Bundled(library, folder)
    except (OSError, AttributeError):
        return None


def _cell(dots):
    return chr(BLANK + sum(1 << (int(d) - 1) for d in dots))


def louis():
    """The liblouis binding, or None."""
    global _louis
    if _louis is None:
        _louis = bundled() or False
        if _louis:
            return _louis
        try:
            import louis as mod                 # noqa: F811 (installed into this Python)
            _louis = mod
        except (ImportError, OSError):
            try:
                spec = importlib.util.spec_from_file_location("louis", SYSTEM_LOUIS)
                if spec is not None:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    sys.modules.setdefault("louis", mod)
                    _louis = mod
            except (ImportError, OSError, FileNotFoundError):
                _louis = False
    return _louis or None


def basic(text, lang="en"):
    """The built-in table: (cells, the input position of each cell)."""
    cells, pos, number = [], [], False
    for i, ch in enumerate(text):
        low = ch.lower()
        if ch.isdigit():
            if not number:
                cells.append(_cell(_NUMBER))
                pos.append(i)
                number = True
            cells.append(_cell(_LETTERS[(int(ch) - 1) % 10]))
        else:
            number = number and ch in ".,"      # (a decimal point keeps the number going)
            if "a" <= low <= "z":
                if ch != low:
                    cells.append(_cell(_CAPITAL.get(lang, "6")))
                    pos.append(i)
                cells.append(_cell(_LETTERS[ord(low) - ord("a")]))
            elif ch in _PUNCT:
                cells.append(_cell(_PUNCT[ch]))
            elif ch in "\n\t":
                cells.append(_cell(""))
            else:
                cells.append(UNKNOWN)
        pos.append(i)
    return "".join(cells), pos


def translate(text, table="nl"):
    """text -> (braille as Unicode cells, the input position of each cell, by_louis)."""
    name, tables, lang = TABLES.get(table, TABLES["nl"])
    lou = louis()
    if lou is not None and text:
        try:
            out, in_pos, _, _ = lou.translate(tables, text, mode=lou.dotsIO | lou.ucBrl)
            return out, list(in_pos), True
        except Exception:                       # (a table that is not installed: the basic one)
            pass
    cells, pos = basic(text, lang)
    return cells, pos, False


def lines(cells, pos, text, width=40):
    """Lines of at most width cells (broken at blank cells when possible): [(cells, print text under each cell)].
    The print text is shown under the last cell of the cells that stand for it (the letter, not the capital or
    number sign before it; a contraction's whole word under its cell)."""
    out, start = [], 0
    while start < len(cells):
        end = min(start + width, len(cells))
        if end < len(cells):
            blank = cells.rfind(chr(BLANK), start + 1, end + 1)
            if blank > start:
                end = blank + 1
        under = []
        for k in range(start, end):
            a = pos[k] if k < len(pos) else len(text)
            b = pos[k + 1] if k + 1 < len(pos) else len(text)
            under.append(text[a:b] if b > a else "")
        out.append((cells[start:end], under))
        start = end
    return out


def dots(cell):
    """The raised dots of a cell: a set of dot numbers 1-8."""
    v = ord(cell) - BLANK
    return {k + 1 for k in range(8) if v >> k & 1}
