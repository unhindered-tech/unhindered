"""Make the word-pair tables for word prediction (unhindered/words/<lang>-pairs.txt): per word, the words that most
often come right after it in everyday sentences, so suggestions can follow the sentence ("thank" -> "you", "ik" ->
"heb"). A development tool, run once when the tables change; the app only reads the files.

Source: the Tatoeba sentence collection (https://tatoeba.org), sentences licensed CC BY 2.0 FR (credited in NOTICE).
Also <lang>-known.txt: the words of the sentences (seen at least KNOWN_MIN times) that the word list lacks, so
autocorrect leaves them alone. Also triples (words/<lang>-triples.txt): per two words, what most often comes next. With --test <out>: every 50th
sentence is left out of the tables and written to <out>/<lang>-test.txt (a test set the tables never saw).
Download the per-language exports first (nld_sentences.tsv.bz2, eng_sentences.tsv.bz2 from
https://downloads.tatoeba.org/exports/per_language/<code>/), then:  python tools/make_wordpairs.py <folder>

File format, one line per word: the word, a tab, then "next:count" pairs (most frequent first). "<s>" is the start of
a sentence. Pairs only within a clause (a comma, colon ... starts again), only between words of the word lists,
seen at least MIN_COUNT times; names (mostly written with a capital in the middle of a sentence) are never a next
word (the collection uses a few names very often).
"""
import bz2
import collections
import re
import sys
from pathlib import Path

WORDS = Path(__file__).resolve().parents[1] / "unhindered" / "words"
SOURCES = {"nl": "nld_sentences.tsv.bz2", "en": "eng_sentences.tsv.bz2"}
TOKEN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:['’-][A-Za-zÀ-ÖØ-öø-ÿ]+)*|[.!?;:,()\"“”]")
MIN_COUNT = 2
KEEP = 48                               # next words kept per word
KEEP_3 = 16                              # ... per two words
KNOWN_MIN = 2                           # words-known.txt: words of the sentences seen this often (not in the list)
MIN_COUNT_3 = 2                         # two words + the next seen at least this often
SHORT = {"en": {"i", "a"}, "nl": {"u"}}  # one-letter words (the word lists start at two letters)
NAME_SHARE = 0.6                        # a word written with a capital this often in mid-sentence counts as a name


def clauses(sentence):
    """Lists of words (lower case, ’ as ') between punctuation; the first starts with "<s>"."""
    out, cur = [], ["<s>"]
    for t in TOKEN.findall(sentence):
        if t[0].isalpha():
            cur.append(t.replace("’", "'"))
        else:
            if len(cur) > 1:
                out.append(cur)
            cur = []
    if len(cur) > 1:
        out.append(cur)
    return out


def held_out(sentence_id):
    """Every 50th sentence (by its number) is left out with --test: a fair test set (tests elsewhere)."""
    return int(sentence_id) % 50 == 7


def main(folder, out=WORDS, test=False):
    """Pairs (words/<lang>-pairs.txt) and triples ("a b" -> next, words/<lang>-triples.txt). test: leave out the
    held-out sentences, write to out (a scratch folder) and also write the held-out sentences there."""
    out = Path(out)
    for lang, name in SOURCES.items():
        known = set((WORDS / ("%s.txt" % lang)).read_text(encoding="utf-8").split()) | SHORT[lang]
        pairs = collections.defaultdict(collections.Counter)
        triples = collections.defaultdict(collections.Counter)
        caps, mid = collections.Counter(), collections.Counter()
        seen = collections.Counter()
        kept = []
        with bz2.open(Path(folder) / name, "rt", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                if test and held_out(parts[0]):
                    kept.append(parts[2])
                    continue
                for clause in clauses(parts[2]):
                    low = [w if w == "<s>" else w.lower() for w in clause]
                    seen.update(w for w in low[1:] if w != "<s>")
                    for k, (a, b) in enumerate(zip(clause, clause[1:])):
                        if k > 0 or a != "<s>":         # (mid-sentence: is it written with a capital?)
                            mid[b.lower()] += 1
                            caps[b.lower()] += b[0].isupper()
                    for k in range(1, len(low)):
                        a, b = low[k - 1], low[k]
                        if (a == "<s>" or a in known) and b in known:
                            pairs[a][b] += 1
                            if k >= 2 and (low[k - 2] == "<s>" or low[k - 2] in known):
                                triples[low[k - 2] + " " + a][b] += 1
        names = {w for w, n in mid.items() if n >= 5 and caps[w] / n >= NAME_SHARE and w not in SHORT[lang]}
        for table, keep, least, suffix in ((pairs, KEEP, MIN_COUNT, "pairs"), (triples, KEEP_3, MIN_COUNT_3, "triples")):
            lines = []
            for a in sorted(table):
                best = [(b, n) for b, n in table[a].most_common() if n >= least and b not in names][:keep]
                if best:
                    lines.append(a + "\t" + " ".join("%s:%d" % bn for bn in best))
            (out / ("%s-%s.txt" % (lang, suffix))).write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(lang, suffix, len(lines), "contexts")
        extra = sorted(w for w, n in seen.items() if n >= KNOWN_MIN and w not in known and w not in names
                       and not any(c.isdigit() for c in w))
        (out / ("%s-known.txt" % lang)).write_text("\n".join(extra) + "\n", encoding="utf-8")
        print(lang, len(extra), "more known words")
        if test:
            (out / ("%s-test.txt" % lang)).write_text("\n".join(kept) + "\n", encoding="utf-8")
        print(lang, len(names), "names left out")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0], args[1] if len(args) > 1 else WORDS, "--test" in sys.argv)
