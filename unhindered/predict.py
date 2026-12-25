"""Word prediction for the keyboard pad: the most frequent words that start with what has been typed so far, and
spelling help: for a word that is not in the list, the nearest real words by how they sound (corrections()).

Word prediction reduces spelling errors for writers with dyslexia in small studies, and
for someone typing with head and face gestures it also saves effort: one picked word instead of many letters.
The lists (words/<lang>.txt, most frequent first; made by tools/make_wordlists.py from wordfreq data, CC BY-SA 4.0)
are read from the app's own files; nothing is learned from or stored about what is typed.
"""
import bisect
from functools import lru_cache
from pathlib import Path

WORDS = Path(__file__).with_name("words")
LANGUAGES = ("nl", "en")


@lru_cache(maxsize=None)
def _lists(lang):
    """(words sorted alphabetically, their frequency ranks in the same order)."""
    try:
        ranked = [w for w in (WORDS / ("%s.txt" % lang)).read_text(encoding="utf-8").split("\n") if w]
    except OSError:
        ranked = []
    pairs = sorted((w, r) for r, w in enumerate(ranked))
    return [w for w, _ in pairs], [r for _, r in pairs]


def _case(word, prefix):
    """Follow the capitals of what was typed: "Hel" -> "Hello", "HEL" -> "HELLO"."""
    if len(prefix) > 1 and prefix.isupper():
        return word.upper()
    if prefix[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def suggest(prefix, lang, n=8, typeable=None):
    """Up to n words starting with prefix (longer than it), most frequent first; typeable(word) -> False leaves a word
    out (e.g. letters the keyboard cannot type)."""
    p = (prefix or "").lower()
    if not p or lang not in LANGUAGES:
        return []
    words, ranks = _lists(lang)
    i = bisect.bisect_left(words, p)
    found = []
    while i < len(words) and words[i].startswith(p):
        if len(words[i]) > len(p):
            found.append((ranks[i], words[i]))
        i += 1
    out = []
    for _, w in sorted(found):
        w = _case(w, prefix)
        if typeable is None or typeable(w):
            out.append(w)
            if len(out) == n:
                break
    return out


# spelling that sounds the same: replaced before comparing ("sounds-like" keys); doubled letters count once
SOUND_RULES = {
    "nl": (("ij", "ei"), ("y", "ei"), ("au", "ou"), ("ch", "g"), ("dt", "t"), ("th", "t"), ("c", "k"), ("ph", "f"),
           ("ie", "i"), ("oo", "o"), ("aa", "a"), ("ee", "e"), ("uu", "u")),
    "en": (("ph", "f"), ("ck", "k"), ("ght", "t"), ("wh", "w"), ("kn", "n"), ("wr", "r"), ("ee", "i"), ("ea", "e"),
           ("oo", "u"), ("c", "k"), ("q", "k"), ("z", "s"), ("y", "i"))}
SPELL_WORDS = 20000                     # corrections come from the most frequent words only


def sound_key(word, lang):
    """How a word sounds, roughly: equal keys for common misspellings of the same sound."""
    w = (word or "").lower()
    for a, b in SOUND_RULES.get(lang, ()):
        w = w.replace(a, b)
    if lang == "nl" and w.endswith("d"):
        w = w[:-1] + "t"                    # a final d sounds like t
    out = []
    for ch in w:
        if not out or out[-1] != ch:        # doubled letters count once
            out.append(ch)
    return "".join(out)


def _distance(a, b, limit):
    """Edit distance (insert, delete, replace, swap of neighbours), or limit + 1 when it is more than limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


@lru_cache(maxsize=None)
def _sound_index(lang):
    """sound key's first letter -> [(key, rank, word)] of the most frequent words."""
    words, ranks = _lists(lang)
    index = {}
    for w, r in zip(words, ranks):
        if r < SPELL_WORDS:
            k = sound_key(w, lang)
            index.setdefault(k[:1], []).append((k, r, w))
    return index


def known(word, lang):
    return rank(word, lang) is not None


def rank(word, lang):
    """The word's frequency rank in that language's list (0 = the most common), or None."""
    words, ranks = _lists(lang)
    w = (word or "").lower()
    i = bisect.bisect_left(words, w)
    return ranks[i] if i < len(words) and words[i] == w else None


def corrections(word, lang, n=4, typeable=None, known_too=False):
    """For a word that is not in the list (3+ letters): up to n real words that sound nearly the same, nearest first,
    then most frequent first. A known word gets none (known_too: it does; the word itself is left out)."""
    if len(word or "") < 3 or lang not in LANGUAGES or (known(word, lang) and not known_too):
        return []
    key = sound_key(word, lang)
    limit = 1 if len(key) <= 4 else 2
    found = []
    for k, r, w in _sound_index(lang).get(key[:1], ()):
        d = _distance(key, k, limit)
        if d <= limit and w != word.lower():
            found.append((d, r, w))
    out = []
    for _, _, w in sorted(found):
        w = _case(w, word)
        if typeable is None or typeable(w):
            out.append(w)
            if len(out) == n:
                break
    return out
