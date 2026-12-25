"""Word suggestions while typing in any program: Dutch and English together, the way a phone keyboard ranks them.

Every candidate gets one score, its chance here x how likely its language is x how well it fits what was typed:
- its chance: how common the word is, and (when the word before it is known) how often it follows that word in
  everyday sentences (words/<lang>-pairs.txt, tools/make_wordpairs.py): "thank" -> "you", "ik" -> "heb";
- the language: from the last words typed (newer ones count more) and from the word being typed itself (which
  language has more common words starting like this); a language set by hand is the only one;
- the candidates: words that start with what was typed; the typed word itself; its forms with an apostrophe
  ("cant" -> "can't", "im" -> "I'm"); words that start like it with one slip of a finger (a neighbouring key, a
  letter left out, doubled or swapped; the first letter is taken as typed); for a whole word that is in no list (or a
  rare one that sounds like a far more common one: "definately"), words that sound nearly the same;
- right after a word, before anything of the next one is typed: the words that most often follow it;
- with "learn my words" switched on (Personal): the person's own words and word pairs, kept on this computer.
Frequencies come from the app's own word lists (predict.py).
"""
import bisect
import json
from array import array
import math
import re
import threading
import time
from functools import lru_cache

from .predict import LANGUAGES, _case, _lists, corrections, rank

APOSTROPHES = "'’"
START = "<s>"               # the context at the start of a sentence
CONTEXT = 0.6               # with a known previous word: this share of a word's chance comes from what follows it
TWO = 0.6                   # ... and of that, this share from what follows the last two words (when they are known)
ZIPF_SUM = 8.3              # sum over a 40,000-word list of 1 / (rank + 10): a word's chance = that / ZIPF_SUM
DECAY = 0.75                # a word typed one word earlier counts this much less for the language
WORD_CLIP = 3.0             # one word says at most this much (log odds) about the language
PREFIX_WEIGHT = 0.6         # how much the word being typed says about its language, next to the words before it
SLIP = {"neighbour": 0.12, "swap": 0.12, "missing": 0.06, "extra": 0.06}   # a slip's share of the score
SOUND = 0.05                # a correction by sound
FUZZY_FROM = 3              # slips are looked for from this many letters on
FUZZY_WORDS = 20000         # ... among the most frequent words only (the prefix index below)
FUZZY_PREFIX = 8            # ... prefixes up to this long are indexed
RARE_RANK = 15000           # a known word this rare (often a common misspelling: "definately") ...
RARE_TIMES = 20             # ... also gets words that sound nearly the same and are this many times more common
APOS_KEEP = 0.5             # "cant" typed: "can't" comes first unless "cant" is this much more common than it
TYPED_BOOST = 3.0           # the typed word itself, when it is a word (picking it adds the space)
NEXT_BOOST = 3.0            # right after a word: what follows it (nothing else competes)

ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")


@lru_cache(maxsize=None)
def _neighbours():
    """Letter -> the letters next to it on a QWERTY keyboard (the same row and the rows above and below)."""
    where = {c: (r, i) for r, row in enumerate(ROWS) for i, c in enumerate(row)}
    out = {}
    for c, (r, i) in where.items():
        out[c] = "".join(d for d, (r2, i2) in where.items() if d != c and abs(r2 - r) <= 1
                         and -1 <= i2 - i + (0.5 * (r2 - r)) <= 1)
    return out


def alone(r):
    """A frequency rank -> about the word's chance (Zipf's law: about 1 / rank); None (no rank) -> 0."""
    return (1.0 / (r + 10.0)) / ZIPF_SUM if r is not None else 0.0


@lru_cache(maxsize=None)
def _prefix_index(lang):
    """prefix (FUZZY_FROM..FUZZY_PREFIX letters) -> the 6 most frequent of the FUZZY_WORDS most frequent words starting
    with it, as (rank, word). Built once per language (~0.1 s; warm())."""
    words, ranks = _lists(lang)
    by_rank = sorted((r, w) for w, r in zip(words, ranks) if r < FUZZY_WORDS)
    index = {}
    for r, w in by_rank:
        for k in range(FUZZY_FROM, min(len(w), FUZZY_PREFIX) + 1):
            got = index.setdefault(w[:k], [])
            if len(got) < 6:
                got.append((r, w))
    return index


@lru_cache(maxsize=None)
def _apostrophe_forms(lang):
    """The word without its apostrophe -> [(rank, word with it)]: "cant" -> [(147, "can't")]."""
    words, ranks = _lists(lang)
    out = {}
    for w, r in zip(words, ranks):
        if any(a in w for a in APOSTROPHES):
            out.setdefault("".join(c for c in w if c not in APOSTROPHES), []).append((r, w))
    for v in out.values():
        v.sort()
    return out


@lru_cache(maxsize=None)
def _apostrophe_keys_sorted(lang):
    return sorted(_apostrophe_forms(lang))


@lru_cache(maxsize=4096)
def _apostrophe_keys(plain, lang):
    """Apostrophe-less forms that start with plain (longer than it): "did" -> ("didnt",)."""
    keys = _apostrophe_keys_sorted(lang)
    i = bisect.bisect_left(keys, plain)
    out = []
    while i < len(keys) and keys[i].startswith(plain) and len(out) < 6:
        if keys[i] != plain:
            out.append(keys[i])
        i += 1
    return tuple(out)


TABLES = None               # the folder of the pair tables (None: the app's words/; checks may point elsewhere)


class _Table:
    """A table file kept as one text, with its keys sorted for a binary search (as Python objects per line the
    tables would take several times the memory)."""

    def __init__(self, text):
        rows = sorted(line for line in text.split("\n") if "\t" in line)
        self.keys = [r.split("\t", 1)[0] for r in rows]
        self.text = "\n".join(r.split("\t", 1)[1] for r in rows)
        self.starts = array("I", [0])
        for r in rows:
            self.starts.append(self.starts[-1] + len(r) - len(r.split("\t", 1)[0]))
        # (each row's text part is len(row) - len(key) - 1 long, plus its "\n": starts step by len(row) - len(key))

    def get(self, key):
        i = bisect.bisect_left(self.keys, key)
        if i < len(self.keys) and self.keys[i] == key:
            return self.text[self.starts[i]:self.starts[i + 1] - 1]
        return None


@lru_cache(maxsize=None)
def _table(lang, kind):
    """word (or START), or "a b" for kind "triples" -> its line of next words ("next:count ..."), turned into numbers
    only when asked; empty without the file."""
    from .predict import WORDS
    try:
        return _Table(((TABLES or WORDS) / ("%s-%s.txt" % (lang, kind))).read_text(encoding="utf-8"))
    except OSError:
        return _Table("")


@lru_cache(maxsize=2048)
def _follows(lang, kind, key):
    """{next word: chance} after key (a word, START, or "a b" for kind "triples"); {} when not in the table."""
    rest = _table(lang, kind).get(key)
    if not rest:
        return {}
    counts = [(b, int(n)) for b, _, n in (x.rpartition(":") for x in rest.split())]
    total = sum(n for _, n in counts)
    return {b: n / total for b, n in counts}


def _completions(prefix, lang, n=12):
    """(rank, word) of up to n most frequent words starting with prefix (longer than it)."""
    words, ranks = _lists(lang)
    i = bisect.bisect_left(words, prefix)
    found = []
    while i < len(words) and words[i].startswith(prefix):
        if len(words[i]) > len(prefix):
            found.append((ranks[i], words[i]))
        i += 1
    found.sort()
    return found[:n]


def _slips(p):
    """Prefixes one slip away from p, with the kind of slip: (prefix, kind). The first letter is taken as typed (it
    is nearly always right, and changing it reaches far too many words: "cant" -> "antwoord")."""
    near = _neighbours()
    out = [(p[1] + p[0] + p[2:], "swap")] if len(p) > 1 and p[0] != p[1] else []
    for i in range(1, len(p)):
        for d in near.get(p[i], ""):
            out.append((p[:i] + d + p[i + 1:], "neighbour"))
        out.append((p[:i] + p[i + 1:], "extra"))                    # a letter too many (pressed twice, or by accident)
        if i + 1 < len(p) and p[i] != p[i + 1]:
            out.append((p[:i] + p[i + 1] + p[i] + p[i + 2:], "swap"))
    for i in range(1, len(p) + 1):                                  # a letter left out
        for d in "abcdefghijklmnopqrstuvwxyz":
            out.append((p[:i] + d + p[i:], "missing"))
    return out


def context(before):
    """The context of the word being typed, from the text right before it: the previous word (lower case), START at
    the start of a sentence (nothing before it, or after . ! ? or a new line), None after other punctuation or when
    the text is not known (None)."""
    if before is None:
        return None
    t = before.rstrip(" \t ")
    if not t or t[-1] in ".!?\n":
        return START
    if len(t) == len(before):                   # (no space before the word: nothing known about it)
        return None
    m = re.search(r"[^\W\d_]+(?:['’-][^\W\d_]+)*$", t)
    return m.group().lower().replace("’", "'") if m else None


def context2(before):
    """The last two words before the word being typed, "a b" (a may be START), within one clause; None if not known."""
    one = context(before)
    if one in (None, START):
        return None
    t = before.rstrip(" \t\u00a0")
    rest = t[:len(t) - len(re.search(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*$", t).group())]
    two = context(rest) if rest.strip(" ") or not rest else None
    return None if two is None else two + " " + one


def language_odds(recent, partial=""):
    """log(P(en) / P(nl)) from the last words typed (oldest first) and the word being typed."""
    odds = 0.0
    for age, w in enumerate(reversed(recent)):
        a, b = rank(w, "en"), rank(w, "nl")
        if a is None and b is None:
            continue
        lo = math.log(alone(a) or 1e-9) - math.log(alone(b) or 1e-9)
        odds += DECAY ** age * max(-WORD_CLIP, min(WORD_CLIP, lo))
    p = partial.lower()
    if len(p) >= 2:
        def mass(lang):
            return sum(alone(x) for x, _ in _completions(p, lang, 20)) + alone(rank(p, lang))
        en, nl = mass("en"), mass("nl")
        if en or nl:
            odds += PREFIX_WEIGHT * max(-WORD_CLIP, min(WORD_CLIP, math.log((en + 1e-9) / (nl + 1e-9))))
    return odds


def _fix_case(word, partial, lang):
    """English "i", "i'm", "i'll" ... are written with a capital; otherwise the case of what was typed."""
    if lang == "en" and (word == "i" or word[:2] in ("i'", "i’")):
        return "I" + word[1:]
    return _case(word, partial) if partial else word


def suggestions(partial, recent=(), setting="auto", app_lang="nl", n=8, ctx=None, mine=None, ctx2=None, scored=False):
    """Words for what was typed so far, best first. setting: "nl" / "en" (only that language), "both" or "auto".
    ctx: the previous word, START or None (context()): words that often follow it rank higher, and suggestions start
    from one letter (else two); with nothing typed yet, what follows it. mine: a Personal (the person's own words).
    ctx2: the last two words ("a b", context2()): what follows them weighs in too. scored: every candidate as
    (score, word, kind), best first (kind: typed, completion, apostrophe, slip, sound, next, own)."""
    p = (partial or "").lower().replace("’", "'")
    if p == "" and ctx in (None, START):
        return []
    if p and len(p) < (2 if ctx is None else 1):
        return []
    if setting in LANGUAGES:
        weights = {setting: 1.0}
    else:
        odds = language_odds(list(recent), partial) if setting == "auto" else 0.0
        odds += 0.2 if app_lang == "en" else -0.2           # (the app's language breaks a tie)
        en = 1.0 / (1.0 + math.exp(-odds))
        weights = {"en": en, "nl": 1.0 - en}
    scores = {}

    def add(word, lang, score, kind):
        word = _fix_case(word, partial, lang)
        key = word.lower()
        if score > scores.get(key, (0.0, "", ""))[0]:
            scores[key] = (score, word, kind)
    own_follows = mine.follows(ctx) if mine is not None and ctx is not None else {}
    plain = "".join(c for c in p if c not in APOSTROPHES)
    for lang, wl in weights.items():
        follows = _follows(lang, "pairs", ctx) if ctx is not None else {}
        after_two = _follows(lang, "triples", ctx2) if ctx2 is not None else {}
        if after_two:                           # the last two words: what follows them, with what follows the last
            follows = {w: TWO * after_two.get(w, 0.0) + (1.0 - TWO) * follows.get(w, 0.0)
                       for w in set(follows) | set(after_two)}
        if own_follows:
            follows = {**follows, **{w: max(c, follows.get(w, 0.0)) for w, c in own_follows.items()}}

        def chance(r, word, follows=follows):
            """This word's chance here: how common it is, and how often it follows the word before."""
            if mine is not None:
                r = mine.rank(word, r)
            if not follows:
                return alone(r)
            return (1.0 - CONTEXT) * alone(r) + CONTEXT * follows.get(word, 0.0)
        for w in follows:                       # what usually comes next ("i", "a" too: not in the lists)
            if w.startswith(p) and w != p:
                add(w, lang, wl * chance(rank(w, lang), w) * (1.0 if p else NEXT_BOOST), "next")
        if not p:
            continue
        r = rank(p, lang)
        if r is not None:                       # the typed word itself (picking it adds the space)
            add(p, lang, wl * chance(r, p) * (TYPED_BOOST if len(p) >= 3 else 1.0), "typed")
        for r2, w in _apostrophe_forms(lang).get(plain, ()):     # "cant" -> "can't"
            mine_r = rank(plain, lang)
            boost = TYPED_BOOST if mine_r is None or alone(r2) >= APOS_KEEP * alone(mine_r) else 0.5
            add(w, lang, wl * chance(r2, w) * boost, "apostrophe")
        exact = _completions(p, lang)
        for r2, w in exact:
            add(w, lang, wl * chance(r2, w), "completion")
        if plain == p:                          # words with an apostrophe being typed: "did" -> "didn't"
            for key in _apostrophe_keys(plain, lang):
                for r2, w in _apostrophe_forms(lang).get(key, ())[:1]:
                    add(w, lang, wl * chance(r2, w), "completion")
        if len(p) >= FUZZY_FROM and p.isalpha():
            shortest = len(p) if (exact or r is not None) else len(p) - 1    # (a shorter word only when nothing
            index = _prefix_index(lang)                                      # starts with what was typed: "thhe")
            for q, kind in _slips(p[:FUZZY_PREFIX]):
                for r2, w in index.get(q, ()):
                    if w.startswith(q + p[FUZZY_PREFIX:]) and len(w) >= shortest:
                        add(w, lang, wl * chance(r2, w) * SLIP[kind], "slip")
        rare = r is not None and r >= RARE_RANK and not any(alone(r2) >= RARE_TIMES * alone(r) for r2, _ in exact)
        if (r is None or rare) and len(p) >= 3 and not _apostrophe_forms(lang).get(plain) and not (
                mine is not None and mine.starting(p)):     # (the start of one of the person's own words)
            for k, w in enumerate(corrections(p, lang, 4, known_too=True)):
                r3 = rank(w, lang)
                if r is not None and (r3 is None or alone(r3) < RARE_TIMES * alone(r) or len(w) < len(p)):
                    continue                    # (a rare word, but nothing much more common sounds like it; "hel"
                                                # is the start of "help", not a misspelling of "he")
                score = wl * chance(r3 if r3 is not None else 30000, w) * SOUND / (k + 1)
                add(w, lang, score * (10.0 if r is not None else 1.0), "sound")    # (a likely misspelling: first)
    if mine is not None and p:                  # the person's own words (names, their jargon): any language
        for w, r in mine.starting(p):
            if w != p or len(p) >= 3:
                own = alone(r) if not own_follows else (1.0 - CONTEXT) * alone(r) + CONTEXT * own_follows.get(w, 0.0)
                add(w, "", max(weights.values()) * own * (TYPED_BOOST if w == p else 1.0), "typed" if w == p else "own")
    ranked = sorted(scores.values(), key=lambda s: -s[0])
    if scored:
        return ranked
    out = [w for _, w, _ in ranked]
    if out and p:                               # a word often mixed up (their / there): its others right after it
        from .confusables import alternatives
        lang = max(weights, key=weights.get)
        others = [w for w, _ in alternatives(partial, lang)[1]]
        if others:
            cap = partial[:1].isupper()
            others = [o[:1].upper() + o[1:] if cap else o for o in others]
            out = out[:1] + [o for o in others if o not in out[:1]] + [w for w in out[1:] if w not in others]
    return out[:n]


def warm():
    """Build the indexes ahead (~1 s together; otherwise the first word typed waits for them)."""
    for lang in LANGUAGES:
        _prefix_index(lang)
        _apostrophe_forms(lang)
        _table(lang, "pairs")
        _table(lang, "triples")
        _more_known(lang)
        _more(lang)


# --- the person's own words (opt in: app key predict_learn) -----------------------------------------------------------
LEARN_MIN = 2               # a word of one's own is suggested once typed this many times (a typo typed once is not)
OWN_RANK = 3000             # a word typed n times counts as common as a word of rank OWN_RANK / n
MAX_WORDS = 5000            # kept at most (the least used go first)
MAX_PAIRS = 20000
WORD_OK = re.compile(r"^[^\W\d_]+(?:['’-][^\W\d_]+)*$")     # letters, inner ' and - (no digits: codes, passwords)


class Personal:
    """The person's own words and word pairs, counted while "learn my words" is on, kept in one file on this computer
    (config_dir/my-words.json); never sent anywhere. Only words typed into fields that report their text and are not
    password fields reach learn() (app.py). A word of one's own is suggested once typed LEARN_MIN times."""

    def __init__(self, path):
        self.path, self.lock, self.dirty = path, threading.Lock(), False
        self.words, self.pairs = {}, {}         # word -> [count, last day], "a b" -> count
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            self.words = {w: list(v) for w, v in got.get("words", {}).items() if WORD_OK.match(w)}
            self.pairs = {k: int(v) for k, v in got.get("pairs", {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        self._sorted = None

    def learn(self, word, prev=None):
        """A finished word (and the word before it, or START / None)."""
        w = (word or "").lower().replace("’", "'").strip("'-")
        if not (2 <= len(w) <= 30 and WORD_OK.match(w)):
            return
        day = int(time.time() // 86400)
        with self.lock:
            c = self.words.setdefault(w, [0, day])
            c[0], c[1] = c[0] + 1, day
            if prev is not None and (prev == START or WORD_OK.match(prev)):
                key = prev + " " + w
                self.pairs[key] = self.pairs.get(key, 0) + 1
            if len(self.words) > MAX_WORDS:     # the least used and longest unused go first
                for k in sorted(self.words, key=lambda k: (self.words[k][0], self.words[k][1]))[:len(self.words) // 10]:
                    del self.words[k]
            if len(self.pairs) > MAX_PAIRS:
                for k in sorted(self.pairs, key=self.pairs.get)[:len(self.pairs) // 10]:
                    del self.pairs[k]
            self._sorted, self.dirty = None, True

    def forget(self, word):
        w = word.lower()
        with self.lock:
            self.words.pop(w, None)
            self.pairs = {k: v for k, v in self.pairs.items() if w not in k.split(" ")}
            self._sorted, self.dirty = None, True

    def clear(self):
        with self.lock:
            self.words, self.pairs, self._sorted, self.dirty = {}, {}, None, True

    def save(self):
        """Written when something changed (the app calls this now and then, and at quit)."""
        with self.lock:
            if not self.dirty:
                return
            data = json.dumps({"words": self.words, "pairs": self.pairs}, ensure_ascii=False)
            self.dirty = False
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(self.path)

    def knows(self, word):
        return self.words.get(word.lower(), [0])[0] >= LEARN_MIN

    def rank(self, word, r):
        """A list word's rank, made better by how often the person typed it."""
        n = self.words.get(word, [0])[0]
        if n < LEARN_MIN:
            return r
        own = OWN_RANK / n
        return own if r is None else min(r, own)

    def starting(self, p):
        """(word, rank as counted) of own words starting with p (or equal to it), typed often enough."""
        with self.lock:
            if self._sorted is None:
                self._sorted = sorted(w for w, (n, _) in self.words.items() if n >= LEARN_MIN)
            words = self._sorted
        i = bisect.bisect_left(words, p)
        out = []
        while i < len(words) and words[i].startswith(p) and len(out) < 20:
            out.append((words[i], OWN_RANK / self.words[words[i]][0]))
            i += 1
        return out

    def follows(self, ctx):
        """{word: chance} of what the person typed after ctx (pairs typed at least LEARN_MIN times)."""
        with self.lock:
            got = {k.split(" ", 1)[1]: v for k, v in self.pairs.items() if k.split(" ", 1)[0] == ctx}
        total = sum(got.values())
        return {w: v / total for w, v in got.items() if v >= LEARN_MIN} if total else {}

    def listing(self):
        """[(word, times typed)] most used first (for the person to look at and remove)."""
        with self.lock:
            return sorted(((w, n) for w, (n, _) in self.words.items()), key=lambda x: (-x[1], x[0]))


# --- correcting a finished word (opt in: app key predict_autocorrect) --------------------------------------------------
FIX_KINDS = ("apostrophe", "slip", "sound")   # what may replace a typed word by itself (never a longer completion)
COMPOUND_RANK = 20000       # both parts of a compound must be among this many most frequent words
FIX_RARER = 1.5             # a known rare word is corrected only when spelled like the fix (_misspelled) and the
                            # fix is 10^1.5 (~30) times more common
APOS_FIX = 10.0             # a word right as typed becomes its apostrophe form only when that is this much more common
FIX_SURE = 3.0              # the fix must score this many times more than the next fix and the typed word itself


@lru_cache(maxsize=None)
def _more_known(lang):
    """The words of everyday sentences the word lists lack (words/<lang>-known.txt; tools/make_wordpairs.py)."""
    from .predict import WORDS
    try:
        return frozenset(((TABLES or WORDS) / ("%s-known.txt" % lang)).read_text(encoding="utf-8").split())
    except OSError:
        return frozenset()


@lru_cache(maxsize=None)
def _more(lang):
    """The rarer real words beyond the word list, with their Zipf frequency x 10 (words/<lang>-more.txt;
    tools/make_wordlists.py): (sorted words, frequencies)."""
    from .predict import WORDS
    try:
        rows = ((TABLES or WORDS) / ("%s-more.txt" % lang)).read_text(encoding="utf-8").split("\n")
    except OSError:
        return [], bytes()
    pairs = sorted(r.rsplit(" ", 1) for r in rows if " " in r)
    return [w for w, _ in pairs], bytes(min(int(z), 255) for _, z in pairs)


def zipf(word, lang):
    """How common a word is on the Zipf scale (7 = "the", 3 = once in a million words), or None for no known word:
    from the word list's rank or the rarer words' list."""
    w = word.lower().replace("\u2019", "'")
    r = rank(w, lang)
    if r is not None:                           # (fitted on wordfreq at ranks 1000 and 40000: within ~0.3)
        return 4.97 - 1.39 * (math.log10(r + 10) - 3.0)
    words, z = _more(lang)
    i = bisect.bisect_left(words, w)
    return z[i] / 10.0 if i < len(words) and words[i] == w else None


LINKS = {"nl": ("", "s", "e", "en"), "en": ("",)}     # what may join two words into one (Dutch: tafel+s+kleed)


@lru_cache(maxsize=8192)
def is_word(word, lang):
    """A real word for sure (never corrected): in the word list, among the words of everyday sentences, or two
    common words written as one (Dutch compounds such as "ijskoffie", "rekenfout": no list has them all). The rarer
    words' list is not enough by itself: it also holds common misspellings ("teh")."""
    w = word.lower().replace("\u2019", "'")
    if rank(w, lang) is not None or w in _more_known(lang) or w in ("i", "a", "u"):
        return True
    for k in range(3, len(w) - 2):
        left, right = w[:k], w[k:]
        if rank(right, lang) is None or rank(right, lang) > COMPOUND_RANK:
            continue
        for link in LINKS.get(lang, ("",)):
            if left.endswith(link) and len(left) - len(link) >= 3:
                base = left[:len(left) - len(link)] if link else left
                r = rank(base, lang)
                if r is not None and r <= COMPOUND_RANK:
                    return True
    return False


def correction(word, recent=(), setting="auto", app_lang="nl", ctx=None, mine=None, ctx2=None):
    """The word a finished word should become, as a phone keyboard corrects when a space is typed, or None. Only a
    word that is no real word in either language (is_word) is fixed, and only a clear case: one slip of a finger or
    a misspelling that sounds the same, well ahead of every other fix. A real word only gets its apostrophe when
    that form is far more common ("cant" -> "can't", "im" -> "I'm"; not "its" -> "it's"), and so does a word with a
    capital (a name); a rare list word that sounds like a far more common one is fixed too ("definately"). Never one
    of the person's own words."""
    if len(word) < 2 or not WORD_OK.match(word) or (mine is not None and mine.knows(word)):
        return None
    ranked = suggestions(word, recent, setting, app_lang, 12, ctx, mine, ctx2, scored=True)
    low = word.lower()
    typed = next((sc for sc, w, kind in ranked if w.lower() == low), 0.0)
    fixes = [(sc, w, kind) for sc, w, kind in ranked if kind in FIX_KINDS and w.lower() != low
             and abs(len(w.replace("'", "")) - len(word.replace("'", ""))) <= 2]
    if not fixes:
        return None
    sc, best, kind = fixes[0]
    second = fixes[1][0] if len(fixes) > 1 else 0.0
    if sc < FIX_SURE * max(second, typed):
        return None
    listed = [r for r in (rank(low, x) for x in LANGUAGES) if r is not None]
    if kind == "apostrophe":
        if listed:                              # a real word as typed: only when the apostrophe form is far more common
            theirs = [r for r in (rank(best.lower(), x) for x in LANGUAGES) if r is not None]
            if not theirs or alone(min(theirs)) < APOS_FIX * alone(min(listed)):
                return None
        return best
    if len(word) < 3 or (word[:1].isupper() and not word.isupper()):
        return None                             # (short, or with a capital: a name)
    mine_z = max((z for z in (zipf(low, x) for x in LANGUAGES) if z is not None), default=None)
    if mine_z is None and any(is_word(low, x) for x in LANGUAGES):
        return None                             # (a word of everyday sentences or a compound, rare everywhere else)
    if any(rank(low, x) is not None and rank(low, x) < RARE_RANK for x in LANGUAGES):
        return None                             # (a common word)
    fix_z = max((z for z in (zipf(best.lower(), x) for x in LANGUAGES) if z is not None), default=0.0)
    if mine_z is not None and (fix_z - mine_z < FIX_RARER or not _misspelled(low, best.lower())):
        return None                             # (a rare real word, not a misspelling: "moped", "flung", "prei")
    return best


VOWELS = set("aeiouyàáâäèéêëìíîïòóôöùúûü")


def _skeleton(w):
    """The consonants of a word, doubled ones once: "definately" -> "dfntl"."""
    out = []
    for c in w:
        if c not in VOWELS and c.isalpha() and (not out or out[-1] != c):
            out.append(c)
    return "".join(out)


def _misspelled(typed, fix):
    """typed is spelled like fix with only its vowels wrong ("seperate", "recieve", "definately") or, in a long
    word, one consonant left out ("goverment", "eigelijk"), or two letters swapped; a different real word differs in
    its consonants
    ("flung" / "found", "gekust" / "geweest")."""
    a, b = _skeleton(typed), _skeleton(fix)
    if a == b or (len(a) == len(b) and any(a[:i] + a[i + 1] + a[i] + a[i + 2:] == b for i in range(len(a) - 1))):
        return True                             # (vowels only, or two letters swapped: "wiht", "hte")
    return len(typed) >= 7 and len(b) == len(a) + 1 and any(b[:i] + b[i + 1:] == a for i in range(len(b)))
