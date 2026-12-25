"""Read aloud spells what is not a word: a voice pronounces any string as if it were one, so a typo, keyboard mash
("asdfjhasdkjf"), a code ("AB12CD") or an abbreviation without vowels ("KLM") came out as an odd made-up word.

A word in either word list (Dutch or English: texts mix them) is read. Any other string is judged by how usual its
three-letter sequences are in the words of those languages (the better of the two): the mean log-probability of each
letter given the two before it. Measured with the model built from the 30,000 most frequent words, tested on the
next 10,000 (real words it never saw) and on generated keyboard mash: at CUT -3.5, 1.4% (nl) / 1.6% (en) of the
real words would be spelled, 98% of the mash is. Letters and digits mixed, and two to five
capitals without a vowel, are spelled too; e-mail and web addresses are read in parts with "at" and "dot".

How it sounds, judged by the offline Whisper model on the English voice (Whisper has its own
habits, so a rough guide): with the voice's normal variation the letters often ran into the word before them
("typed S" heard as "desdkjfh"); with the calm voice (speech.CALM) and a comma before each spelled string, three test
sentences came back right or nearly right. So a text with spelled parts is read with the calm voice (prepare())."""
import math
import re
from collections import Counter
from functools import lru_cache

CUT = -3.5              # mean log-probability below this: not a pronounceable word
SMOOTH, ALPHABET = 0.1, 30
VOWELS = set("aeiouyàáâäèéêëìíîïòóôöùúûü")
TOKEN = re.compile(r"[\w.@+-]+", re.UNICODE)
AT = {"nl": "apenstaartje", "en": "at"}
DOT = {"nl": "punt", "en": "dot"}


@lru_cache(maxsize=None)
def _model(lang):
    from .predict import WORDS
    try:
        words = [w for w in (WORDS / ("%s.txt" % lang)).read_text(encoding="utf-8").split("\n") if w.isalpha()]
    except OSError:
        words = []
    tri, bi = Counter(), Counter()
    for w in words:
        s = "^^" + w.lower() + "$"
        for k in range(len(s) - 2):
            tri[s[k:k + 3]] += 1
            bi[s[k:k + 2]] += 1
    return tri, bi


def score(word, lang):
    """Mean log-probability of the word's letters in this language (higher = more word-like)."""
    tri, bi = _model(lang)
    if not tri:
        return 0.0
    s = "^^" + word.lower() + "$"
    lp = [math.log((tri[s[k:k + 3]] + SMOOTH) / (bi[s[k:k + 2]] + SMOOTH * ALPHABET)) for k in range(len(s) - 2)]
    return sum(lp) / len(lp)


def odd(word):
    """Whether a string should be spelled instead of read as a word."""
    from .predict import known
    if len(word) < 2 or not any(c.isalpha() for c in word):
        return False                            # a number (the voice reads those) or one letter ("don't": the t)
    if re.fullmatch(r"\d+[A-Za-z]{1,3}", word):
        return False                            # 10km, 2e, 3D: a number with a unit or ending
    if any(c.isdigit() for c in word):
        return True                             # letters and digits mixed: a code
    if 2 <= len(word) <= 5 and word.isupper() and not VOWELS & set(word.lower()):
        return True                             # KLM, BBC
    if any(known(word, lang) for lang in ("nl", "en")):
        return False
    if len(word) < 4:
        return not VOWELS & set(word.lower())   # too short to judge by its letters, unless it has no vowel
    return max(score(word, lang) for lang in ("nl", "en")) < CUT


def prepare(text, lang):
    """-> (the text as it should be read, whether anything was spelled): odd strings spelled (speech.spell) with a
    comma before them (a pause: the first letter ran into the word before), addresses in parts."""
    from .speech import spell
    lang = lang if lang in AT else "en"
    spelled = []

    def one(word):              # (spelled in lower case: "capital" before every letter of KLM only adds noise; the
        if not odd(word):       # final full stop gives a pause after it)
            return word
        spelled.append(word)
        return "\x00" + spell(word.lower(), lang)

    def replace(m):
        token = m.group()
        if "@" in token or token.lower().startswith("www.") or re.search(r"\w\.(com|nl|org|net|eu|be)\b", token):
            parts = re.split(r"([@.])", token.strip("."))
            return " ".join(AT[lang] if p == "@" else DOT[lang] if p == "." else one(p) for p in parts if p)
        core = token.strip(".-+")
        if not core:
            return token
        start = token.index(core)
        said = "-".join(one(part) if part else part for part in core.split("-"))     # (well-known: per part)
        return token[:start] + said + token[start + len(core):]
    out = TOKEN.sub(replace, text or "")
    out = re.sub(r"(?<=\w) \x00", ", ", out).replace("\x00", "")            # the pause before a spelled string
    return re.sub(r"\.(?=[.,;:!?])", "", out), bool(spelled)               # (a spelled word's stop + the text's)
