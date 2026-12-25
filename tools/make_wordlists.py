"""Make the word lists for word prediction (unhindered/words/<lang>.txt): the most frequent words per language,
most frequent first, one per line. A development tool, run once when the lists change; the app only reads the files.

Source: wordfreq (Robyn Speer et al.), whose word frequency data is licensed CC BY-SA 4.0 (credited in NOTICE).
Also <lang>-more.txt: the rarer real words beyond those (wordfreq's large lists, Zipf frequency >= MORE_ZIPF), one
per line with its Zipf frequency x 10, so autocorrect knows them as words (and how rare they are: a misspelling such
as "teh" is in that list too, but thousands of times rarer than "the").
Run with wordfreq installed:  python tools/make_wordlists.py
"""
import re
from pathlib import Path

import wordfreq

OUT = Path(__file__).resolve().parents[1] / "unhindered" / "words"
SIZE = 40000                            # words per language
MORE_ZIPF = 1.5                         # <lang>-more.txt: rarer words down to about once in 30 million words
WORD = re.compile(r"^[a-zà-öø-ÿ][a-zà-öø-ÿ'-]*[a-zà-öø-ÿ]$")   # letters (with accents), inner ' and -; 2+ letters

for lang in ("nl", "en"):
    words = [w for w in wordfreq.top_n_list(lang, SIZE * 2) if WORD.match(w)][:SIZE]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / ("%s.txt" % lang)).write_text("\n".join(words) + "\n", encoding="utf-8")
    print(lang, len(words), "words")
    big = wordfreq.top_n_list(lang, 400000, wordlist="large")
    have = set(words)
    more = []
    for w in big:
        z = wordfreq.zipf_frequency(w, lang, wordlist="large")
        if z < MORE_ZIPF:
            break
        if w not in have and WORD.match(w):
            more.append("%s %d" % (w, round(z * 10)))
    (OUT / ("%s-more.txt" % lang)).write_text("\n".join(sorted(more)) + "\n", encoding="utf-8")
    print(lang, len(more), "more words")
