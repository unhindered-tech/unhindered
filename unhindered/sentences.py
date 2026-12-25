"""Where sentences start and end, Dutch and English: used by everything that reads aloud (the selection, from the text
cursor, the sentence under the pointer).

A sentence ends at . ! ? or … (with closing quotes or brackets) before a space, except after an abbreviation ("bijv.",
"Dr."), an initial ("J. Smith"), a list number ("2. Then"), three dots that go on in lower case, or a quoted question
that goes on ('"Stop!" zei hij'). A line break ends one too (titles, lists, lines without punctuation), except where a
line was only wrapped: a long line without an end, whose next line's first word would not have fitted."""
import re

END = re.compile(r"[.!?\u2026]+[\"'\u201d\u2019)\]\u00bb]*(?=\s|$)")
# never the end of a sentence
TITLES = frozenset("mr mrs ms dr prof st drs ing ir mevr mw dhr hr bijv vb vs incl excl ca resp approx fig tel ds".split())
NUMBERED = frozenset("nr no p pp blz pag art vol ch hfst jan feb mrt mar apr jun jul aug sep sept okt oct nov dec".split())
# (only before a number: "No." and "art." are words too)
MAYBE = frozenset("etc enz jr sr inc ltd co".split())       # ends one only when the next word has a capital (as "e.g.")
DOTTED = re.compile(r"(?:[^\W\d_]\.)+[^\W\d_]$")            # e.g  d.w.z  a.u.b  p.m
WRAPPED_FROM = 38           # a line shorter than this was not wrapped (it is a title, a list item, a line of its own)
JOINERS = frozenset("de het een en of van in op aan met voor naar bij te om dat die is the a an and or of to in on at "
                    "for with by that is was from as".split())       # a line ending in one of these goes on


def _goes_on(text, m):
    """Whether the mark matched here is not the end of a sentence."""
    after = text[m.end():].lstrip()[:40]
    nxt = after.split(None, 1)[0] if after else ""
    if not nxt:
        return False
    first = nxt.lstrip("\"'\u201c\u2018([\u00ab")[:1]
    marks = m.group()
    if marks.startswith(("...", "\u2026")):
        return first.islower()
    if marks[0] in "!?":
        return len(marks.rstrip("\"'\u201d\u2019)]\u00bb")) < len(marks) and first.islower()     # "Stop!" said ...
    if marks != ".":
        return False
    line = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
    word = line.split()[-1].lstrip("\"'\u201c\u2018([\u00ab") if line.split() else ""
    low = word.lower()
    if word.isdigit():
        return len(word) <= 3 and line.strip() == word      # a list number
    if low in TITLES:
        return True
    if low in NUMBERED:
        return first.isdigit()
    if low in MAYBE or DOTTED.match(word):
        return not first.isupper()
    if len(word) == 1 and word.isupper():                   # an initial: before a name or another initial
        bare = nxt.strip("\"'()")
        return first.isupper() and (len(bare.rstrip(".,;")) > 1 or bare.endswith("."))
    return False


def _wrapped(lines, k):
    """Whether line k goes on in line k + 1: the text was cut there only to fit a width. lines: one block."""
    line, nxt = lines[k].rstrip(), lines[k + 1].lstrip()
    if re.search(r"[^\W\d_]-$", line) and nxt[:1].islower():
        return True                                         # (a word broken over two lines)
    if len(line) < WRAPPED_FROM or not nxt or re.match(r"[-*\u2022\u2013]\s|\d{1,3}[.)]\s", nxt):
        return False
    if re.search(r"[.!?:\u2026][\"'\u201d\u2019)\]\u00bb]*$", line):
        return False
    last = line.split()[-1]
    if last.endswith((",", "-")) or last.lower() in JOINERS:
        return True                                         # (no line of its own ends like that)
    width = max(len(x.rstrip()) for x in lines)
    if len(line) + 1 + len(nxt.split()[0]) <= width - 3:    # (the next word would have fitted: a break on purpose)
        return False
    return not nxt[0].isupper()


def spans(text):
    """[(start, end)] of the sentences in text, in order; the space between them belongs to none."""
    cuts, pos = [], 0                           # line breaks that end a sentence
    for gap in [*re.finditer(r"\n[^\S\n]*\n\s*", text), None]:       # block by block (an empty line between them)
        end = gap.start() if gap else len(text)
        lines, at = text[pos:end].split("\n"), pos
        for k, line in enumerate(lines[:-1]):
            at += len(line)
            if not _wrapped(lines, k):
                cuts.append(at)
            at += 1
        cuts.append(end)
        pos = gap.end() if gap else end
    cuts += [m.end() for m in END.finditer(text) if not _goes_on(text, m)]
    out, start = [], 0
    for cut in sorted(set(cuts + [len(text)])):
        a, b = start, cut
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
        start = cut
    return out


def plain(text):
    """A sentence as one line: line breaks as spaces, a word broken with a hyphen at a line's end joined again."""
    return " ".join(re.sub(r"(?<=[^\W\d_])-[^\S\n]*\n\s*(?=[a-z\u00df-\u00ff])", "", text).split())


def span_at(text, at):
    """The sentence (start, end) at a position; in the space after one: that one. None when there is none."""
    best = None
    for a, b in spans(text):
        if a > at and best is not None:
            break
        best = (a, b)
        if a > at:
            break
    return best


def word_at(text, at):
    """The word at (or just before) a position: (start, end), or None."""
    for m in re.finditer(r"\w+(?:['\u2019-]\w+)*", text):
        if m.start() <= at <= m.end():
            return m.span()
        if m.start() > at:
            break
    return None


def line_at(text, at):
    """The line (start, end) at a position, without its line break (a line as the text has it: a line the program
    wraps on the screen is one line here)."""
    at = max(0, min(at, len(text)))
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    return start, len(text) if end < 0 else end


def paragraph_at(text, at):
    """The paragraph (start, end) at a position: the lines between empty lines (one line when the text has none)."""
    at = max(0, min(at, len(text)))
    breaks = [(m.start(), m.end()) for m in re.finditer(r"\n[^\S\n]*\n\s*", text)]
    if not breaks:
        return line_at(text, at)
    start, end = 0, len(text)
    for a, b in breaks:
        if b <= at:
            start = b
        elif a >= at:
            end = a
            break
    return start, end


UNITS = ("character", "word", "line", "sentence", "paragraph")
# moving by a unit in the program itself: the keys most programs use (a sentence has none: counted instead)
MOVE_KEYS = {("next", "character"): "right", ("previous", "character"): "left",
             ("next", "word"): "ctrl+right", ("previous", "word"): "ctrl+left",
             ("next", "line"): "down", ("previous", "line"): "up",
             ("next", "paragraph"): "ctrl+down", ("previous", "paragraph"): "ctrl+up"}


def unit_at(text, at, unit):
    """(start, end) of the character, word, line, sentence or paragraph at a position; None for none."""
    if unit == "character":
        return (at, at + 1) if 0 <= at < len(text) else None
    if unit == "word":
        return word_at(text, at)
    if unit == "line":
        return line_at(text, at)
    if unit == "paragraph":
        return paragraph_at(text, at)
    return span_at(text, at)


def sentence_step(text, at, way):
    """Where the next / previous sentence starts, seen from a position; None when there is none."""
    all_ = spans(text)
    here = span_at(text, at)
    if way == "next":
        return next((a for a, _ in all_ if a > (here[0] if here else at)), None)
    before = [a for a, _ in all_ if a < (here[0] if here else at)]
    return before[-1] if before else None
