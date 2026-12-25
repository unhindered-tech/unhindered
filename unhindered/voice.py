"""Voice commands and sound gestures (spoken words such as "recenter" or plain sounds), offline and in any language.

How: you record each command a few times (any word, any language, or a sound: tongue click, "sss", hum, whistle);
the app keeps only sound features of those takes (log-mel frames, no audio). While listening, the microphone is cut
into sounds by energy (a sound = louder than the room for a moment), each sound is compared with your takes by
dynamic time warping, and a clear match fires the trigger "Say:<name>" for the bindings. Tested first with synthetic
voices: Dutch 33/33 and English 31/33 other takes of the same voice recognised, a different
Dutch voice 11/11; plain sentences were farther from every command than the takes (rejected by the thresholds below).
Whisper (sherpa-onnx) read Dutch single words badly ("pauze" -> "koud"), so it is not used for commands.

Privacy: the microphone is only open while voice is switched on (app setting voice_on, off by default); audio stays
in memory (a few seconds) and is never written; the takes are stored as features in ~/.config/unhindered/voice/.
"""
import hashlib
import json
import zlib
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import system
from .config import DIR

PATH = DIR / "voice"
SR = 16000
HOP = 160                       # 10 ms frames
N_FFT = 400
N_MEL = 32
TAKES = 5                       # takes recorded per command (was 3: one odd take widened the line a lot)
# segmentation by energy: a sound starts when a frame is START_DB above the room's noise floor, ends after END_S
# below END_DB; sounds shorter than MIN_S or longer than MAX_S are ignored (a cough, a conversation)
START_DB, END_DB, END_S, MIN_S, MAX_S = 12.0, 7.0, 0.25, 0.08, 3.5
# phrases: a sound that has gone on for LONG_S (a word or more) ends only after END_LONG_S of quiet, so the pauses
# between the words of a phrase are bridged (with END_S, "dierenkoekjes zijn lekker" said with 0.3 s pauses became
# three sounds: it could be neither recorded nor recognised). The cost: such a sound acts 0.25 s later, so this is on
# only while recording or when a command is a phrase (Listener: Segmenter.bridge); clicks and short sounds never wait
LONG_S, END_LONG_S = 0.5, 0.45
PHRASE_S = 1.0          # a recorded command whose takes are this long or longer counts as a phrase
# a click (a tongue clack: 60-70 ms) ends after CLICK_END_S of quiet: with END_S two clacks in a row less than a
# quarter second apart became one sound that matched nothing ("clack twice" never fired); a sound loud for longer than
# CLICK_S (any word) still needs END_S, so the short pauses inside words do not cut them
CLICK_S, CLICK_END_S = 0.1, 0.1
HOLD_CHECK_S, HOLD_WINDOW_S, HOLD_CHECKS = 0.1, 0.3, 2   # held sounds: every 0.1 s the colour of the last 0.3 s;
HOLD_MIN, HOLD_MAX = 0.05, 0.15  # 2 matching checks in a row = on (until the sound ends); 1 - cosine limits
HOLD_STEADY = 0.015             # ... and the colour must stay this steady between checks: synthetic hum/hiss/whistle
                                # changed 0.000-0.004, speech 0.038-0.058 (median), a drawn-out "aaah" 0.016
FLOOR_MIN_DB = -65.0            # the room's level is taken as at least this (dB of a 10 ms frame, full scale = 0)
FLOOR_S = 2.0                   # the room's level: median over this much time outside sounds
SAY = "Say:"                    # trigger names of voice commands: "Say:<name>"
HOLD_S = 0.15                   # a heard command counts as "on" this long (hold actions get a short press)
MAX_STRETCH = 2.5               # sounds whose lengths differ more than this many times are not compared
MATCH_RATIO = 0.85              # the best command must be clearly closer than the next one (distance ratio)
# matching: nonsense words ("drollentol", "frankrijk") could fire a command. On recorded real takes, log-mel DTW put
# own takes 1.06-1.9 apart and other commands from 1.96: the line
# (1.5 x the widest own pair) sat at the cap 1.9). Now: features = MFCC 1-12 (mean removed) + deltas, made from the
# stored log-mel (old recordings keep working): worst-case gap own/other 26% -> 35% on those takes; the line comes
# from each take's NEAREST sibling (x LINE_SCALE) and stays below LINE_OTHER x the nearest other command; a sound
# On those takes (leave one out) own take / line vs other word / line: old rule without its
# caps 1.01 / 0.71 (other words easily in), this rule 1.17 / 1.17: better, still no clear gap with 3 varied takes,
# hence 5 takes, recorded "other words" (OTHER: never fires, a sound nearest to one is nothing) and a strictness.
# Follow-up: the command "drollentol" still reacted to "koffie en thee" and "pokemon" with Accept at 1.30 (loosest:
# lines x1.3). On those clips: drollentol's 5 new takes are
# 0.64-0.79 from each other, line 0.99; pokemon 1.13-1.21 and koffie en thee 1.09-1.24 from it: rejected at 1.0,
# accepted at 1.3. Two odd takes (koffie en thee 36 and 136 frames vs ~75: cut short / run on) widened lines; without
# them own takes reach 0.80 of their line, other words 1.10 at the closest. Now: odd takes (length off the command's
# median by more than ODD_LEN) are left out of matching (kept on disk), and a length difference costs a little (LEN_W).
ODD_LEN = 1.35
LEN_W = 0.5
LINE_SCALE, LINE_MIN, LINE_MAX = 1.25, 0.8, 1.35
LINE_OTHER = 0.85
OTHER = "__other__"             # the person's recorded non-command words (any number of takes)
THRESHOLD_SCALE = 1.5           # held sounds: accept up to 2x this many times the spread of the takes' colours

_mel = None


def _raw(x):
    """Audio -> log-mel frames (not normalised)."""
    global _mel
    if _mel is None:
        f = np.linspace(0, SR / 2, N_FFT // 2 + 1)
        mel = lambda h: 2595 * np.log10(1 + h / 700)
        pts = 700 * (10 ** (np.linspace(mel(60), mel(7600), N_MEL + 2) / 2595) - 1)
        _mel = np.array([np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None)
                         for a, b, c in zip(pts, pts[1:], pts[2:])])
    x = np.asarray(x, np.float64)
    if len(x) < N_FFT:
        x = np.pad(x, (0, N_FFT - len(x)))
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, (0, N_FFT)), N_FFT)[::HOP] * np.hanning(N_FFT)
    return np.log(_mel @ (np.abs(np.fft.rfft(frames, axis=1)) ** 2).T + 1e-8).T


def shape(x):
    """The colour of a steady sound (hum, hiss, whistle): its mean log-mel spectrum, level removed, unit length."""
    S = _raw(x)
    e = S.mean(1)
    S = S[e > e.max() - 6]
    v = S.mean(0) - S.mean()
    return (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)


def logmel(x):
    """Audio (float, 16 kHz) -> normalised log-mel frames of the sound, silence at the ends cut off."""
    S = _raw(x)
    e = S.mean(1)
    idx = np.where(e > e.max() - 6)[0]
    S = S[idx[0]:idx[-1] + 1]
    # one scale for the whole sound (scaling each band on its own blew a pure tone's empty bands up to noise:
    # hum and whistle were never recognised in the synthetic test); the mean per band is still removed
    return ((S - S.mean(0)) / (S.std() + 1e-3)).astype(np.float32)


_DCT = None


TRIM_REL = 0.15                  # matching: quiet frames at the start/end (below this share between the quietest
                                # and loudest frame) are cut off. logmel()'s own cut (6 natural-log units = ~26 dB
                                # below the peak) kept the room noise after a word: live words had 35-63
                                # quiet frames after them, the takes 9-20 (voice diagnostics): 1 of 21 fired;
                                # with this cut 15 of 21 right, 0 wrong at "loose" (0.25: same; 0.1: 9; the synthetic
                                # Dutch test: 0.15 12/12, 0.2 and 0.1 11/12); works on stored takes too


def match_feats(S):
    """Stored log-mel frames -> the features matched: quiet start/end cut off (TRIM_REL), MFCC 1-12 with the mean
    removed, plus their deltas."""
    global _DCT
    e = S.mean(1)
    rel = (e - e.min()) / (e.max() - e.min() + 1e-9)
    loud = np.where(rel >= TRIM_REL)[0]
    if len(loud) >= 3:
        S = S[max(loud[0] - 2, 0):min(loud[-1] + 3, len(S))]
    if _DCT is None:
        n = N_MEL
        _DCT = (np.array([[np.cos(np.pi * k * (2 * j + 1) / (2 * n)) for j in range(n)] for k in range(n)])
                * np.sqrt(2 / n))[1:13].T
    m = S.astype(np.float64) @ _DCT
    m = m - m.mean(0)
    p = np.pad(m, ((2, 2), (0, 0)), mode="edge")
    d = (p[3:-1] - p[1:-3] + 2 * (p[4:] - p[:-4])) / 10
    return np.hstack([m, d]).astype(np.float32)


def dtw(a, b, limit=float("inf")):
    """Dynamic time warping distance of two feature sequences, per step (comparable across lengths). Each row is
    computed at once: the step from the left is a min-plus scan = cumulative sum + running minimum (same result as
    the plain double loop, 3x faster; that loop held Python's lock ~150 ms per heard sound while the tracker
    thread waited). Sounds of very different length (> MAX_STRETCH) cannot be the same command: infinity.
    limit: a distance above it is not needed exactly: infinity as soon as it is certain (a row's smallest value
    never shrinks further down, and the result is at least that)."""
    n, m = len(a), len(b)
    if max(n, m) > MAX_STRETCH * min(n, m):
        return float("inf")
    D = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(-1))
    prev = np.full(m + 1, np.inf)
    prev[0] = 0.0
    stop = limit * (n + m)
    for i in range(n):
        d = D[i]
        best = np.minimum(prev[1:], prev[:-1]) + d      # from above or the diagonal
        S = np.cumsum(d)
        prev = np.concatenate(([np.inf], S + np.minimum.accumulate(best - S)))   # ... or from the left
        if i % 4 == 3 and prev[1:].min() > stop:
            return float("inf")
    return float(prev[m] / (n + m))


def odd_takes(takes):
    """Indices of takes whose length is far from the others' (cut short, or run on into another sound)."""
    if len(takes) < 3:
        return []
    med = float(np.median([len(t) for t in takes]))
    return [i for i, t in enumerate(takes) if abs(np.log(len(t) / med)) > np.log(ODD_LEN)]


def mdist(a, b, limit=float("inf")):
    """Matching distance: DTW of the features, plus a little for a different length (pokemon vs drollentol). The
    same both ways round. limit: see dtw()."""
    f = 1.0 + LEN_W * abs(float(np.log(len(a) / len(b))))
    return dtw(a, b, limit / f) * f


def held_names(path=PATH):
    """The recorded commands marked "can be held" (only those can be held for a time in a binding), from
    commands.json only."""
    try:
        meta = json.loads((Path(path) / "commands.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {n for n, info in meta.items() if isinstance(info, dict) and info.get("hold")} if isinstance(meta, dict) \
        else set()


def command_names(path=PATH):
    """The names of the recorded commands (not the "other words"), read from commands.json only: the recordings and
    their matching lines are not loaded (that takes about 0.1 s)."""
    try:
        meta = json.loads((Path(path) / "commands.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [n for n, info in meta.items() if isinstance(info, dict) and n != OTHER] if isinstance(meta, dict) else []


def _strict(v):
    """A stored strictness: a number from 0.5 to 2, else None (the general setting)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return min(max(v, 0.5), 2.0)


class Commands:
    """The recorded commands: {name: {"label": what you say, "takes": [features], "shapes": their colours, ...}}."""

    def __init__(self, path=PATH):
        self.path = Path(path)
        self.strict = 1.0                       # app setting voice_strict: multiplies every line (lower = stricter)
        self.items = {}
        self._measuring = threading.Lock()      # (the listener and the Voice page: one measures, the other waits)
        self.load()

    def load(self):
        items = {}
        try:
            meta = json.loads((self.path / "commands.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        if not isinstance(meta, dict):          # damaged by hand: start empty rather than not at all
            meta = {}
        for name, info in meta.items():
            if not isinstance(info, dict):
                continue
            stem = info.get("file") if isinstance(info.get("file"), str) else _file(name)
            n = info.get("takes", 0)
            takes = []
            for k in range(n if isinstance(n, int) else 0):
                try:
                    takes.append(np.load(self.path / ("%s_%d.npy" % (stem, k))))
                except (OSError, ValueError):
                    pass
            try:
                shapes = list(np.load(self.path / ("%s_shape.npy" % stem)))
            except (OSError, ValueError):
                shapes = []                     # recorded before held sounds: cannot be held until recorded again
            usable = _usable_shapes(shapes, takes)
            phrase = info.get("words") if isinstance(info.get("words"), str) else ""
            items[name] = {"label": str(info.get("label", name)), "takes": takes, "shapes": shapes,
                           "words": phrase, "lang": str(info.get("lang", "")), "hold_shapes": usable, "hold": bool(info.get("hold", False)),
                           "hold_threshold": hold_threshold(usable), "file": stem,
                           "strict": _strict(info.get("strict"))}
        self.items = items

    def save(self):
        self.path.mkdir(parents=True, exist_ok=True)
        meta = {}
        for name, c in self.items.items():
            for k, f in enumerate(c["takes"]):
                np.save(self.path / ("%s_%d.npy" % (c["file"], k)), f)
            if c.get("shapes"):
                np.save(self.path / ("%s_shape.npy" % c["file"]), np.array(c["shapes"]))
            meta[name] = {"label": c["label"], "takes": len(c["takes"]), "hold": bool(c.get("hold")), "file": c["file"]}
            if c.get("strict") is not None:     # (this command's own strictness; else the general one)
                meta[name]["strict"] = c["strict"]
            if c.get("words"):                  # (words heard by the recogniser: wordcommands.py)
                meta[name].update(words=c["words"], lang=c.get("lang", ""))
        tmp = self.path / "commands.json.tmp"
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path / "commands.json")

    def set_takes(self, name, label, takes, shapes=(), hold=None):
        """takes: feature arrays (logmel); shapes: their sound colours (shape()); hold: may it be held (keeps
        the setting it had). The list is replaced as a whole, never changed in place: the listener thread reads it
        meanwhile."""
        old = self.items.get(name, {})
        hold = old.get("hold", False) if hold is None else hold
        stem = old.get("file")
        if stem is None:                        # a file name of its own ("a b" and "a-b" would share one)
            used = {c["file"] for c in self.items.values()}
            stem = _file(name)
            if stem in used:
                stem = "%s_%08x" % (stem[:31], zlib.crc32(name.encode("utf-8")))
        usable = _usable_shapes(list(shapes), takes)
        self.items = dict(self.items, **{name: {
            "label": label, "takes": list(takes), "shapes": list(shapes), "words": old.get("words", ""),
            "lang": old.get("lang", ""),
            "hold_shapes": usable, "hold": bool(hold), "hold_threshold": hold_threshold(usable), "file": stem,
            "strict": old.get("strict")}})              # (recorded again: its own strictness stays)
        self.save()

    def set_words(self, name, phrase, lang):
        """A command heard as words (typed, no recording; wordcommands.py); a recorded command keeps its takes and
        then fires on either. phrase "": words off again (a command with neither is removed)."""
        from .wordcommands import clean
        phrase = clean(phrase)
        old = self.items.get(name)
        if old is None and not phrase:
            return
        if old is None:
            used = {c["file"] for c in self.items.values()}
            stem = _file(name)
            if stem in used:
                stem = "%s_%08x" % (stem[:31], zlib.crc32(name.encode("utf-8")))
            old = {"label": name, "takes": [], "shapes": [], "hold_shapes": [], "hold": False,
                   "hold_threshold": HOLD_MIN, "file": stem, "strict": None}
        item = dict(old, words=phrase, lang=lang if phrase else "")
        if not item["takes"] and not phrase:
            self.remove(name)
            return
        self.items = dict(self.items, **{name: item})
        self.save()

    def word_phrases(self):
        """{language: {phrase: command name}} of the commands heard as words."""
        out = {}
        for n, c in self.items.items():
            if c.get("words") and n != OTHER:
                out.setdefault(c.get("lang") or "en", {})[c["words"]] = n
        return out

    def set_strict(self, name, strict):
        """A command's own strictness (multiplies its line like voice_strict; None: the general setting)."""
        if name in self.items:
            self.items = dict(self.items, **{name: dict(self.items[name], strict=_strict(strict))})
            self.save()

    def strict_of(self, name):
        """The strictness that counts for a command: its own, else the general one."""
        own = self.items.get(name, {}).get("strict")
        return own if own is not None else self.strict

    def set_hold(self, name, hold):
        if name in self.items:
            self.items = dict(self.items, **{name: dict(self.items[name], hold=bool(hold))})
            self.save()

    def held(self, live):
        """A steady sound going on now (its shape) -> the held command it matches, or None. Compared with every
        command's colour, held or not: a held "eeee" that is not a held command must not count as the held "iiii"
        it merely resembles most among the held ones."""
        items = self.items                      # (one read)
        known = {n: c for n, c in items.items() if c.get("hold_shapes", c.get("shapes"))}
        if not any(c.get("hold") for c in known.values()):
            return None
        dist = {n: min(1.0 - float(live @ v) for v in c.get("hold_shapes", c["shapes"])) for n, c in known.items()}
        order = sorted(dist, key=dist.get)
        best = order[0]
        clear = len(order) == 1 or dist[best] <= MATCH_RATIO * dist[order[1]]
        ok = known[best].get("hold") and dist[best] <= known[best]["hold_threshold"] and clear
        return best if ok else None

    def remove(self, name):
        c = self.items.get(name)
        self.items = {n: v for n, v in self.items.items() if n != name}
        if c is not None:                       # exactly its own files (a glob also matched e.g. klik_links_*)
            for k in range(len(c["takes"])):
                (self.path / ("%s_%d.npy" % (c["file"], k))).unlink(missing_ok=True)
            (self.path / ("%s_shape.npy" % c["file"])).unlink(missing_ok=True)
        self.save()

    def match(self, feats):
        """-> (name or None, best distance, the distances per command). A command counts when its nearest take is
        within its line and it is clearly the nearest command, nearer than any recorded "other word" (OTHER)."""
        ready = {n: c for n, c in self.items.items() if c["takes"]}
        if not ready or len(feats) < 3:
            return None, float("inf"), {}
        lines = self.lines()
        q = match_feats(feats)
        near = {n: sorted(mdist(q, t) for t in self._mfeats(n)) for n in ready}
        dist = {n: d[0] for n, d in near.items()}
        order = sorted(dist, key=dist.get)
        best = order[0]
        clear = len(order) == 1 or dist[best] <= MATCH_RATIO * dist[order[1]]
        if best == OTHER:                       # nearest to a recorded "not a command" word: nothing
            return None, dist[best], dist
        line = lines[best] * self.strict_of(best)
        return (best if dist[best] <= line and clear else None), dist[best], dist

    def _mfeats(self, name):
        """Matching features of a command's takes, odd takes left out (not for the other words: all different)."""
        c = self.items[name]
        if c.get("_m") is None or c.get("_m_n") != len(c["takes"]):
            odd = [] if name == OTHER else odd_takes(c["takes"])
            c["_m"] = [match_feats(t) for i, t in enumerate(c["takes"]) if i not in odd]
            c["_m_n"] = len(c["takes"])
        return c["_m"]

    def lines(self):
        """Per command the distance a sound may have to its nearest take (see LINE_*); recomputed when the
        commands change (the cap depends on the others). Measuring compares every take with every other (14
        commands of 5 takes: about a second of work), so the result is also kept on disk (LINES_FILE) for the same
        recordings; known_lines() answers without measuring."""
        got = self.known_lines()
        if got is not None:
            return got
        with self._measuring:
            got = self.known_lines()            # (measured meanwhile by the other thread)
            if got is not None:
                return got
            items = self.items                  # (one read: the listener thread may replace it)
            key = tuple((n, len(c["takes"]), id(c)) for n, c in items.items())
            out = _measure_lines({n: self._mfeats(n) for n, c in items.items() if c["takes"]})
            try:
                self.path.mkdir(parents=True, exist_ok=True)
                tmp = self.path / (LINES_FILE + ".tmp")
                tmp.write_text(json.dumps({"digest": _digest(items), "lines": out}), encoding="utf-8")
                tmp.replace(self.path / LINES_FILE)
            except OSError:
                pass
            self._lines, self._lines_key = out, key
            return out

    def known_lines(self):
        """The lines when they are known without measuring (from memory, or the disk for the same recordings);
        None when they have to be measured (lines())."""
        items = self.items
        key = tuple((n, len(c["takes"]), id(c)) for n, c in items.items())
        if getattr(self, "_lines_key", None) == key:
            return self._lines
        try:
            kept = json.loads((self.path / LINES_FILE).read_text(encoding="utf-8"))
            out = kept["lines"] if kept.get("digest") == _digest(items) else None
            if out is not None and set(out) != {n for n, c in items.items() if c["takes"]}:
                out = None
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            out = None
        if out is not None:
            self._lines, self._lines_key = out, key
        return out


LINES_FILE = "lines.json"


def _digest(items):
    """A fingerprint of the recordings and of the rules that turn them into lines."""
    h = hashlib.blake2b(digest_size=16)
    h.update(repr((LINE_SCALE, LINE_MIN, LINE_MAX, LINE_OTHER, LEN_W, ODD_LEN, TRIM_REL, MAX_STRETCH)).encode())
    for n in sorted(items):
        h.update(n.encode("utf-8") + b"\0")
        for t in items[n]["takes"]:
            t = np.ascontiguousarray(t)
            h.update(repr((t.shape, t.dtype.str)).encode())
            h.update(t.tobytes())
    return h.hexdigest()


def _measure_lines(feats):
    """{command: its matching features} -> {command: line}. Each command's line comes from its own takes (each
    take's nearest sibling), then is capped by LINE_OTHER x the nearest take of any other command. Each pair of two
    commands' takes is compared once (the distance is the same both ways), and only as far as it can still lower one
    of the two lines (dtw's limit): far-apart words cost a few rows each. The result is the same as comparing all."""
    out = {}
    for n, T in feats.items():
        if len(T) >= 2:
            own = 0.0
            for i, a in enumerate(T):           # (the farthest take's nearest sibling)
                near = float("inf")
                for j, b in enumerate(T):
                    if j != i:
                        near = min(near, mdist(a, b, near))
                own = max(own, near)
            out[n] = min(max(LINE_SCALE * own, LINE_MIN), LINE_MAX)
        else:
            out[n] = LINE_MIN
    names = list(feats)
    for x, n in enumerate(names):
        for m in names[x + 1:]:                 # (other words too)
            for a in feats[n]:
                for b in feats[m]:
                    need = max(out[n], out[m]) / LINE_OTHER     # a distance at or above this changes neither line
                    d = mdist(a, b, need)
                    out[n] = min(out[n], LINE_OTHER * d)
                    out[m] = min(out[m], LINE_OTHER * d)
    return out


def _usable_shapes(shapes, takes):
    """The colours a held sound is compared with: one per take, the odd takes' (cut off, run on) left out."""
    if len(shapes) != len(takes):
        return list(shapes)
    odd = odd_takes(takes)
    return [s for i, s in enumerate(shapes) if i not in odd]


def hold_threshold(shapes):
    """How far (1 - cosine) a held sound's colour may be from the recorded ones."""
    if len(shapes) < 2:
        return HOLD_MIN
    d = [1.0 - float(a @ b) for i, a in enumerate(shapes) for b in shapes[i + 1:]]
    return float(min(max(THRESHOLD_SCALE * 2 * max(d), HOLD_MIN), HOLD_MAX))


def _file(name):
    return "".join(ch if ch.isalnum() else "_" for ch in name)[:40] or "command"


class Segmenter:
    """Cuts a stream of audio blocks into sounds by energy against the room's noise floor (slowly following it)."""

    def __init__(self):
        self.floor = None                       # dB of the quiet room (10 ms frames)
        self.buf = []                           # frames of the current sound
        self.pre = []                           # the frames just before (the start of a sound is quiet)
        self.quiet = 0.0
        self.active = False
        self.level = 0.0                        # dB above the floor, last frame (live meter)
        self.quiet_db = []                      # levels of the last frames outside sounds (the floor is their median)
        self.max_s = MAX_S                      # longer sounds are dropped (a held sound lifts this)
        self.dropped = []                       # (seconds, reason) of sounds not passed on (diagnostics)
        self.peak = 0.0                         # loudest frame of the current sound, dB above the floor
        self.lead = 0                           # quiet frames before the current sound (kept: its soft start)
        self.bridge = False                     # pauses inside phrases bridged (END_LONG_S; set by the Listener)
        self.last_info = None                   # (floor dB, peak dB above it) of the last finished sound
        self.wait_quiet = 0.0                   # after a too-long sound: seconds of quiet still needed before a new
                                                # one (its remainder was matched as a sound of its own: diagnostics)

    def feed(self, x):
        """Audio block (16 kHz floats) -> list of finished sounds (arrays)."""
        out = []
        for k in range(0, len(x) - HOP + 1, HOP):
            fr = x[k:k + HOP]
            db = 10 * np.log10(np.mean(fr ** 2) + 1e-10)
            if self.floor is None:
                self.floor = max(db, FLOOR_MIN_DB)
            self.level = db - self.floor
            if not self.active:
                # the room: the median level of the last FLOOR_S of quiet (following its quietest moments, or an
                # average, let a short very quiet stretch pull it down ~10 dB: ordinary room noise then never
                # counted as quiet again and no sound ever ended)
                self.quiet_db = (self.quiet_db + [db])[-int(FLOOR_S * SR / HOP):]
                # never below FLOOR_MIN_DB: a microphone delivers near-digital silence right after opening (-90 dB
                # measured on this laptop) or while muted; every small noise would then count as a sound
                self.floor = max(float(np.median(self.quiet_db)), FLOOR_MIN_DB)
                self.pre = (self.pre + [fr])[-10:]
                if self.wait_quiet > 0:
                    self.wait_quiet = self.wait_quiet - HOP / SR if self.level < END_DB else END_S
                    continue
                if self.level > START_DB:
                    self.active, self.buf, self.quiet, self.peak = True, list(self.pre), 0.0, self.level
                    self.lead = len(self.pre)       # (quiet frames kept before the sound: not part of its length)
            else:
                self.buf.append(fr)
                self.peak = max(self.peak, self.level)
                self.quiet = self.quiet + HOP / SR if self.level < END_DB else 0.0
                n = len(self.buf) * HOP / SR
                loud = n - self.quiet - self.lead * HOP / SR
                need = (CLICK_END_S if loud <= CLICK_S else END_LONG_S if loud >= LONG_S and self.bridge
                        else END_S)
                if self.quiet >= need or n > self.max_s:
                    self.active = False
                    self.last_info = (round(float(self.floor), 1), round(float(self.peak), 1))
                    if MIN_S <= n - self.quiet <= self.max_s:
                        out.append(np.concatenate(self.buf))
                    else:
                        self.dropped.append((round(n - self.quiet, 2), "too short" if n - self.quiet < MIN_S else "too long"))
                        if n - self.quiet > self.max_s:
                            self.wait_quiet = END_S
                    self.buf, self.pre = [], self.buf[-10:]   # (its quiet end leads into the next one)
        return out


def windows_microphone(sd, name):
    """(PortAudio device number, extra settings) for a microphone by name on Windows: its WASAPI device (its whole name;
    the older interfaces cut names off after 31 letters), Windows turning its sound into 16 kHz mono."""
    try:
        api = next(i for i, a in enumerate(sd.query_hostapis()) if "WASAPI" in a["name"])
        if not name:
            found = [sd.query_hostapis(api)["default_input_device"]]
        else:
            found = [i for i, d in enumerate(sd.query_devices()) if d["hostapi"] == api and d["max_input_channels"] > 0
                     and (d["name"] == name or len(name) >= 30 and d["name"].startswith(name))]
        if found and found[0] >= 0:
            return found[0], {"extra_settings": sd.WasapiSettings(auto_convert=True)}
    except (StopIteration, AttributeError, TypeError):
        pass
    return name, {}


def open_microphone(device, blocksize, take):
    """Start the microphone (16 kHz mono): take(block) gets each block of samples (float32), in sounddevice's
    thread. device: a PortAudio device, "pulse:<source>" (a sound-system microphone by name), or None. The sound only
    goes to take(): nothing is stored. Returns the stream (stop() and close() it)."""
    import os
    import sounddevice as sd
    more = {}
    if sys.platform == "win32":
        if device == "pulse:" + system.NS_SOURCE:       # the cleaned microphone, inside this app
            from .cleanmic import CLEAN
            return CLEAN.open(blocksize, take)
        device, more = windows_microphone(sd, device)
    elif device and device.startswith("pulse:"):   # a sound-system microphone by name (system.sound_sources)
        os.environ["PULSE_SOURCE"] = device[6:]
        device = "pulse"
    else:
        os.environ.pop("PULSE_SOURCE", None)
    stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=blocksize, device=device, **more,
                            callback=lambda data, frames, t, status: take(data[:, 0].copy()))
    stream.start()
    return stream


class Listener:
    """The microphone (sounddevice), the segmenter and the matcher in a thread. events(): commands heard since the
    last call. record(n): the next n sounds are returned as takes instead of being matched (recording a command)."""

    def __init__(self, commands=None, device=None):
        self.commands = commands or Commands()
        self.device = device
        self.seg = Segmenter()
        self._events = queue.Queue()
        self.last = None                        # (time, name or None, best distance) of the last sound
        self.recording = None                   # [n wanted, takes so far] while recording a command
        self.taken = None                       # the takes of the last finished recording
        self.holding = None                     # a held sound going on now (command name)
        self._was_held = False
        self._hold_hits, self._hold_next, self._hold_prev = (None, 0), 0.0, None
        self.error = None
        self._audio = queue.Queue(maxsize=200)
        self._stop = threading.Event()
        self._thread = None
        self.stream = None
        self.taps = []                          # also called with each block (dictation shares the open microphone)
        self.last_dropped = None                # (time, seconds, why) of the last sound too short or too long
        self.diag = None                        # folder to write diagnostics to (Voice page "Collect diagnostics")
        self.diag_n = 0

    def _diag(self, row, feats=None):
        """Diagnostics: one JSON line per sound (and its features, for re-matching offline). Features only: no
        audio is written."""
        d = self.diag
        if d is None:
            return
        try:
            d.mkdir(parents=True, exist_ok=True)
            if feats is not None:
                row["feats"] = "s%05d.npy" % self.diag_n
                np.save(d / row["feats"], feats)
            row["n"] = self.diag_n
            self.diag_n += 1
            with open(d / "sounds.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, default=float) + "\n")   # (numpy numbers: the microphone gives float32)
        except OSError as e:
            self.error = "diagnostics: %r" % e

    def _block(self, block):
        if not self._audio.full():
            self._audio.put_nowait(block)
        for tap in list(self.taps):
            tap(block)

    def start(self):
        self.stream = open_microphone(self.device, HOP * 3, self._block)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None

    def _words(self, sound):
        """The command whose words this sound is (wordcommands.py), or (None, None). The recognisers are made for
        the languages that have word commands, again when the phrases change."""
        phrases = self.commands.word_phrases()
        if not phrases:
            return None, None
        key = tuple(sorted((lang, tuple(sorted(p))) for lang, p in phrases.items()))
        if key != getattr(self, "_rec_key", None):
            for r in getattr(self, "_recs", {}).values():
                r.close()
            self._recs, self._rec_key, self.words_error = {}, key, None
            from .wordcommands import Recogniser, installed
            have = installed()
            for lang, p in phrases.items():
                if lang not in have:
                    self.words_error = "no %s word model installed" % lang
                    continue
                try:
                    self._recs[lang] = Recogniser(lang, list(p))
                except OSError as e:
                    self.words_error = str(e)
        tried = []
        for lang, rec in self._recs.items():
            got, conf = rec.heard(sound)
            tried.append((lang, rec.last[0] if rec.last else "", conf, got))
            if got:
                self.last_words = (time.monotonic(), tried)
                return phrases[lang].get(got), got
        self.last_words = (time.monotonic(), tried)   # (what each language's recogniser heard: the Voice page shows it)
        return None, None

    def _phrases(self):
        """Is a command a phrase (words with a space, or takes of PHRASE_S or longer)? Asked again when the
        commands change."""
        items = self.commands.items
        if getattr(self, "_phrase_key", None) is not items:
            self._phrase_key = items
            self._phrase = any(" " in (c.get("words") or "") or any(len(t) * HOP / SR >= PHRASE_S
                                                                      for t in c["takes"])
                               for n, c in items.items() if n != OTHER)
        return self._phrase

    def feed(self, block):
        """One audio block (also used by tests instead of the microphone)."""
        self.seg.bridge = self.recording is not None or self._phrases()
        sounds = self.seg.feed(block)
        self._hold_check()
        while self.seg.dropped:
            dur, why = self.seg.dropped.pop(0)
            self.last_dropped = (time.monotonic(), dur, why)     # (the recording dialog says why a take was lost)
            self._diag(dict(t=time.time(), seconds=dur, result="dropped: " + why, level=self.seg.last_info))
        for sound in sounds:
            feats = logmel(sound)
            rec = self.recording
            if rec is not None:
                rec[1].append(feats)
                rec[2].append(shape(sound))
                if len(rec[1]) >= rec[0]:
                    self.recording = None
                    self.taken = (rec[1], rec[2])     # picked up by whoever started the recording
                continue
            if self._was_held:                  # this sound was a held one: it already acted
                self._was_held = False
                self._diag(dict(t=time.time(), seconds=round(len(sound) / SR, 2), result="held sound",
                                level=self.seg.last_info, frames=len(feats)))
                continue
            name, d, dist = self.commands.match(feats)
            said = None
            if not name:                        # no recorded sound: maybe words of a word command
                name, said = self._words(sound)
            self.last = (time.monotonic(), name, d, dist)
            if name:
                self._events.put(SAY + name)
            if self.diag is not None:
                lines = self.commands.lines()
                order = sorted(dist, key=dist.get)
                why = ("fired (words)" if said else "fired" if name else "nothing recorded" if not dist else
                       "nearest is an other word" if order[0] == OTHER else
                       "not clearly nearer than %s" % order[1] if len(order) > 1 and dist[order[0]] > MATCH_RATIO * dist[order[1]]
                       else "beyond the line")
                self._diag(dict(t=time.time(), seconds=round(len(sound) / SR, 2), frames=len(feats),
                                level=self.seg.last_info, result=why, fired=name,
                                nearest=order[:3], dist={k: round(v, 3) for k, v in dist.items()},
                                lines={k: round(v, 3) for k, v in lines.items()}, strict=self.commands.strict), feats)

    def _hold_check(self):
        """While a sound goes on: does its colour match a command that may be held? (on until the sound ends)"""
        seg = self.seg
        if not seg.active or self.recording is not None:
            if self.holding is not None:
                self.holding = None
                self._was_held = not seg.active   # the sound that ends now was held
            seg.max_s, self._hold_hits, self._hold_next, self._hold_prev = MAX_S, (None, 0), 0.0, None
            return
        n = len(seg.buf) * HOP / SR
        if n < HOLD_WINDOW_S or n < self._hold_next:
            return
        self._hold_next = n + HOLD_CHECK_S
        live = shape(np.concatenate(seg.buf[-int(HOLD_WINDOW_S * SR / HOP):]))
        steady = self._hold_prev is not None and 1.0 - float(live @ self._hold_prev) <= HOLD_STEADY
        self._hold_prev = live
        name = self.commands.held(live) if steady else None      # speech changes colour all the time
        last, k = self._hold_hits
        self._hold_hits = (name, k + 1 if name is not None and name == last else (1 if name else 0))
        if self.holding is None and name is not None and self._hold_hits[1] >= HOLD_CHECKS:
            self.holding = name
            seg.max_s = 1e9                     # a held sound may last as long as you like
            self._events.put(SAY + name)
        elif self.holding is not None and name != self.holding and self._hold_hits[1] >= HOLD_CHECKS:
            self.holding = None                 # the sound changed (into another held one: next check)

    def held(self):
        """The command held right now ("Say:<name>"), or None."""
        return SAY + self.holding if self.holding else None

    def _run(self):
        while not self._stop.is_set():
            try:
                block = self._audio.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self.feed(block)
            except Exception as e:              # keep listening; show what went wrong
                self.error = repr(e)

    def record(self, n=TAKES):
        """The next n sounds become takes (self.taken when done) instead of being matched."""
        self.taken = None
        self.recording = [n, [], []]

    def events(self):
        out = []
        while True:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                return out
