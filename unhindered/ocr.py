"""Text from the screen (OCR), offline: pictures of text (scans, images, programs whose text cannot be selected) read
with Tesseract (Apache-2.0), Dutch and English, or with PaddleOCR's models (ppocr.py; app key ocr_engine).

Tesseract runs as its own program: the copy in models/ocr/ (bin/, lib/, tessdata/; install-dev.sh and the builds put
it there) or the system's (Linux: the tesseract-ocr package). It reads the picture from its input and writes the
words with their places; nothing is written to disk, and as a child of the app it is inside the network lock too.
Screen text is small for OCR (Tesseract wants letters about 20-30 pixels high), so the picture is enlarged first, and
light text on a dark background is turned into dark on light."""
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

LANGS = ("nld", "eng")          # the languages used when installed (Dutch and English first)
SCALE = 2.0                     # screen text enlarged this much before reading (measured: see check_ocr)
MIN_CONF = 30                   # words Tesseract is less sure of (0-100) are left out (mostly icons and lines)
TIMEOUT_S = 30
COLUMN_GAP = 2.0                # a gap between words wider than this x the text height: another column


ENGINES = ("paddle", "tesseract")


def installed(engine):
    if engine == "paddle":
        from . import ppocr
        return ppocr.installed()
    return find() is not None


def engine_for(wanted):
    """The engine to use: the chosen one when installed, else the other; None when neither is."""
    for e in (wanted,) + tuple(x for x in ENGINES if x != wanted):
        if e in ENGINES and installed(e):
            return e
    return None


@dataclass
class Word:
    text: str
    conf: float
    box: tuple                  # x, y, width, height in the picture given (not the enlarged one)
    block: int
    par: int
    line: int


def find(root=None):
    """(program, environment) of a usable Tesseract, or None. root: the app folder (default: the running app's)."""
    from .system import PLATFORM, app_dir
    base = Path(root or app_dir()) / "models" / "ocr"
    exe = base / "bin" / ("tesseract.exe" if PLATFORM == "windows" else "tesseract")
    env = dict(os.environ, OMP_THREAD_LIMIT="1")    # (Tesseract's own threads only make small pictures slower)
    if exe.exists():
        env["TESSDATA_PREFIX"] = str(base / "tessdata")
        if (base / "lib").is_dir():
            env["LD_LIBRARY_PATH"] = os.pathsep.join(p for p in (str(base / "lib"), env.get("LD_LIBRARY_PATH")) if p)
        return str(exe), env
    system = shutil.which("tesseract")
    return (system, env) if system else None


def languages(found=None):
    """The installed languages of LANGS, as Tesseract's "-l" value ("nld+eng"); "" when none or no Tesseract."""
    found = found or find()
    if not found:
        return ""
    try:
        out = subprocess.run([found[0], "--list-langs"], capture_output=True, text=True, env=found[1], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    have = set(out.stdout.split())
    return "+".join(lang for lang in LANGS if lang in have)


def prepare(bgr, scale=SCALE):
    """A screen picture -> grey, dark text on light, enlarged."""
    import cv2
    grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    if np.median(grey) < 128:                       # mostly dark: light text on a dark background
        grey = 255 - grey
    if scale != 1.0:
        grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return grey


def recognise(bgr, langs=None, found=None, scale=SCALE, block=False, engine="tesseract"):
    """The words in a picture (BGR, as from the screen) with their places. Raises RuntimeError when Tesseract is
    missing or fails. block: the picture is one block of text (a part the person picked): Tesseract's page mode 6
    instead of 3 (automatic page layout). On 84 test pictures (7 fonts, plain / dark / coloured / low contrast /
    text over a picture / game-style outlines) the character error went from 25% to 18%, the same on plain text;
    mode 3 stays for whole screens, which have columns and paragraphs to find. engine "paddle": ppocr.py instead."""
    import cv2
    if engine == "paddle":
        from . import ppocr
        return ppocr.recognise(bgr)
    found = found or find()
    if not found:
        raise RuntimeError("no OCR program (Tesseract) found")
    langs = langs or languages(found) or "eng"
    ok, png = cv2.imencode(".png", prepare(bgr, scale))
    if not ok:
        raise RuntimeError("could not prepare the picture")
    try:
        r = subprocess.run([found[0], "stdin", "stdout", "-l", langs, "--psm", "6" if block else "3", "tsv"],
                           input=png.tobytes(),
                           capture_output=True, env=found[1], timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("OCR failed: %s" % e) from e
    if r.returncode != 0:
        raise RuntimeError("OCR failed: %s" % r.stderr.decode(errors="replace").strip()[-300:])
    return parse_tsv(r.stdout.decode("utf-8", errors="replace"), scale)


def parse_tsv(tsv, scale=1.0):
    """Tesseract's TSV output -> the words (level 5 rows), boxes scaled back to the original picture."""
    words = []
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        try:
            conf = float(f[10])
            x, y, w, h = (int(v) / scale for v in f[6:10])
        except ValueError:
            continue
        if conf < MIN_CONF:
            continue
        words.append(Word(f[11].strip(), conf, (x, y, w, h), int(f[2]), int(f[3]), int(f[4])))
    return words


def _join(ws):
    """Words of one paragraph -> its text; a word broken with a hyphen at the end of a line is joined again."""
    text, last_line = "", None
    for w in ws:
        if not text:
            text = w.text
        elif w.line != last_line and text.endswith("-") and w.text[:1].islower():
            text = text[:-1] + w.text
        else:
            text += " " + w.text
        last_line = w.line
    return text


def _box(ws):
    x0, y0 = min(w.box[0] for w in ws), min(w.box[1] for w in ws)
    x1, y1 = max(w.box[0] + w.box[2] for w in ws), max(w.box[1] + w.box[3] for w in ws)
    return x0, y0, x1 - x0, y1 - y0


def _columns(ws):
    """Words -> their columns: Tesseract often reads two columns side by side as one (panes, two-column pages: a row
    across both columns, the next row as its next paragraph or block), so a line is cut where the gap between
    words is wider than COLUMN_GAP x the text height, and pieces that are above each other form one column."""
    heights = sorted(w.box[3] for w in ws)
    gap = COLUMN_GAP * heights[len(heights) // 2]
    pieces, lines = [], {}
    for w in ws:
        lines.setdefault((w.block, w.par, w.line), []).append(w)
    for line in sorted(lines):
        cur = []
        for w in sorted(lines[line], key=lambda w: w.box[0]):
            if cur and w.box[0] - (cur[-1].box[0] + cur[-1].box[2]) > gap:
                pieces.append(cur)
                cur = []
            cur.append(w)
        pieces.append(cur)
    cols = []                                   # [x0, x1, words]
    for piece in pieces:
        x0, _, width, _ = _box(piece)
        for col in cols:
            if x0 < col[1] and x0 + width > col[0]:
                col[0], col[1] = min(col[0], x0), max(col[1], x0 + width)
                col[2] += piece
                break
        else:
            cols.append([x0, x0 + width, list(piece)])
    return [c[2] for c in sorted(cols, key=lambda c: c[0])]


def paragraphs(words):
    """Words -> paragraphs [(text, box)] in reading order (columns left to right)."""
    out = []
    for col in _columns(words) if words else ():
        pars = {}
        for w in col:
            pars.setdefault((w.block, w.par), []).append(w)
        for key in sorted(pars):
            out.append((_join(pars[key]), _box(pars[key])))
    return out


def text_of(words):
    """All the text, paragraphs separated by an empty line."""
    return "\n\n".join(t for t, _ in paragraphs(words))


def paragraph_at(words, x, y, reach=40):
    """The paragraph at a point of the picture (x, y), or the nearest within `reach` pixels; "" when none."""
    best, best_d = "", reach
    for text, (bx, by, bw, bh) in paragraphs(words):
        dx = max(bx - x, 0, x - (bx + bw))
        dy = max(by - y, 0, y - (by + bh))
        d = (dx * dx + dy * dy) ** 0.5
        if d <= best_d:
            best, best_d = text, d
    return best


def sentence_at(words, x, y, reach=25):
    """The sentence at a point (x, y): of the word there, or the nearest within `reach` pixels; "" when none."""
    from .sentences import plain, span_at
    near = _nearest(words, x, y, reach)
    if near is None:
        return ""
    groups = {}
    for w in words:
        groups.setdefault((w.block, w.par), []).append(w)
    for ws in _columns(groups[(near.block, near.par)]):
        if not any(w is near for w in ws):
            continue
        text, at, line = "", 0, None
        for w in ws:                            # (its lines kept: a list or a title ends at the line's end)
            if text:
                text += " " if w.line == line else "\n"
            if w is near:
                at = len(text)
            text, line = text + w.text, w.line
        got = span_at(text, at)
        return plain(text[got[0]:got[1]]) if got else ""
    return ""


SENTENCE_H = 360                # "the sentence under the pointer": this high a strip around it, as wide as the screen
WORD_STRIP = (700, 140)         # "the word under the pointer": the part read around it (px; less work than the screen)


def word_at(words, x, y, reach=25):
    """The word at a point (x, y), or the nearest within `reach` pixels, without the punctuation around it; ""."""
    w = _nearest(words, x, y, reach)
    return w.text.strip(".,;:!?\"'()[]{}\u201c\u201d\u2018\u2019") if w is not None else ""


def _nearest(words, x, y, reach):
    best, best_d = None, reach
    for w in words:
        bx, by, bw, bh = w.box
        dx = max(bx - x, 0, x - (bx + bw))
        dy = max(by - y, 0, y - (by + bh))
        d = (dx * dx + dy * dy) ** 0.5
        if d < best_d:
            best, best_d = w, d
    return best
