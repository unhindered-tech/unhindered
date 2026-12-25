"""Word commands: a voice command can be words typed in (no recording) instead of a recorded sound. Each sound the
voice listener cuts out is also given to an offline speech recogniser, limited to the person's phrases (plus "[unk]"
for anything else): it can only answer one of them or nothing, which is far more accurate for short commands than
open dictation (Whisper misread single Dutch words, and needs ~0.5-1.5 s per sound).

Recogniser: Vosk (Kaldi; Apache-2.0) with its small Dutch and English models (Apache-2.0, ~40 MB each) in
models/vosk/. It is used through its C library directly (ctypes on libvosk from the vosk package): the package's Python
part imports network code for downloading models, which is never loaded here. Everything stays on the computer
(the network lock is on as for everything else).
"""
import ctypes
import json
import locale
import sys
import threading
from pathlib import Path

from .system import app_dir

MODELS = {"nl": "vosk-model-small-nl-0.22", "en": "vosk-model-small-en-us-0.15"}
LANGS = {"nl": "Dutch", "en": "English"}
MIN_CONF = 0.8          # every word of the phrase heard with at least this confidence (Vosk's own 0..1)
DECOYS = 3000           # the language's most frequent words are in the list too: a near word is heard as itself
# measured on synthetic speech (the app's voices, 6 times each, 6 phrases + 9 other words / sentences per language):
# no decoys, confidence 0.6: right 59/72, wrong 15/108 ("clock" -> click, "volgen" -> volgende); 3000 decoys, 0.8:
# right 58/72, wrong 3/108 (only "paws" -> pause: they sound the same)
UNKNOWN = "[unk]"


def models_dir():
    return app_dir() / "models" / "vosk"


def installed():
    """Languages whose model is present."""
    return [lang for lang, folder in MODELS.items() if (models_dir() / folder / "am").is_dir()]


def clean(phrase):
    """A phrase as matched: lower case, single spaces, letters, digits and apostrophes only."""
    kept = "".join(ch if ch.isalnum() or ch in "' " else " " for ch in (phrase or "").lower())
    return " ".join(kept.split())


_lib, _lib_error = None, None
_lib_lock = threading.Lock()


def _library():
    """libvosk from the vosk package's folder, found without importing the package (see the module text)."""
    global _lib, _lib_error
    with _lib_lock:
        if _lib is not None or _lib_error is not None:
            return _lib
        try:
            import importlib.util
            folder = app_dir() / "vosk"         # (a packaged app: the library is bundled there)
            if not folder.is_dir():
                spec = importlib.util.find_spec("vosk")
                if spec is None or not spec.submodule_search_locations:
                    raise OSError("the vosk package is not installed")
                folder = Path(list(spec.submodule_search_locations)[0])
            if sys.platform == "win32":
                import os
                os.add_dll_directory(str(folder))
                lib = ctypes.CDLL(str(folder / "libvosk.dll"))
            else:
                lib = ctypes.CDLL(str(folder / "libvosk.so"))
            lib.vosk_set_log_level.argtypes = [ctypes.c_int]
            lib.vosk_model_new.argtypes = [ctypes.c_char_p]
            lib.vosk_model_new.restype = ctypes.c_void_p
            lib.vosk_model_free.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_new_grm.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_char_p]
            lib.vosk_recognizer_new_grm.restype = ctypes.c_void_p
            lib.vosk_recognizer_set_words.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.vosk_recognizer_accept_waveform_s.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
            lib.vosk_recognizer_final_result.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_final_result.restype = ctypes.c_char_p
            lib.vosk_recognizer_reset.argtypes = [ctypes.c_void_p]
            lib.vosk_recognizer_free.argtypes = [ctypes.c_void_p]
            lib.vosk_set_log_level(-1)          # (quiet: Kaldi prints a lot while loading)
            _lib = lib
        except OSError as e:
            _lib_error = str(e)
        return _lib


def common_words(lang, n=DECOYS):
    """The language's n most frequent words (the word prediction lists)."""
    from .predict import WORDS
    try:
        lines = (WORDS / ("%s.txt" % lang)).read_text(encoding="utf-8").split("\n")[:n]
    except OSError:
        return []
    return [line.split()[0] for line in lines if line.strip()]


def unavailable():
    """Why word commands cannot be used here (None: they can, for the installed languages)."""
    if _library() is None:
        return _lib_error or "the speech recogniser could not be loaded"
    if not installed():
        return "no word model installed (models/vosk)"
    return None


_VOCAB = {}     # language -> the model's word list file (bytes), read once


def known(lang, word):
    """Is the word in the model's vocabulary? (Its grammar file holds each word as a 4-byte length + the letters; a
    word it does not know is dropped from the word list silently, so the phrase could never be heard.)"""
    import struct
    if lang not in _VOCAB:
        try:
            _VOCAB[lang] = (models_dir() / MODELS[lang] / "graph" / "Gr.fst").read_bytes()
        except (OSError, KeyError):
            _VOCAB[lang] = None
    data = _VOCAB[lang]
    if data is None:
        return True                             # (cannot tell: assume it is)
    b = word.encode("utf-8")
    return struct.pack("<i", len(b)) + b in data


def prepare(lang, phrase):
    """A phrase -> (the words the recogniser listens for, the words it does not know). An unknown compound is split
    into known words when it can be ("dierenkoekjes" -> "dieren koekjes"): the model's vocabulary is limited."""
    out, unknown = [], []
    for word in clean(phrase).split():
        if known(lang, word):
            out.append(word)
            continue
        split = _split(lang, word)
        if split:
            out += split
        else:
            out.append(word)
            unknown.append(word)
    return " ".join(out), unknown


def _split(lang, word, depth=0):
    """Known words that make up word (two, or three when the second part splits again), longest first part first."""
    for k in range(len(word) - 2, 2, -1):
        head, tail = word[:k], word[k:]
        if not known(lang, head):
            continue
        if known(lang, tail):
            return [head, tail]
        if depth == 0:
            rest = _split(lang, tail, 1)
            if rest:
                return [head] + rest
    return None


ENDINGS = {"en": ("s", "es", "ed", "ing", "er", "ers"),
           "nl": ("s", "en", "e", "n", "t", "d", "je", "jes", "er", "ers")}


def forms(lang, word):
    """Other forms of a command's word that the model knows ("keyboard" -> "keyboards", "toetsenbord" ->
    "toetsenborden"): in the word list as decoys, so a plural or a verb form is heard as itself and does not set off
    the command (the most frequent words have few such forms)."""
    out = set()
    stems = {word, word[:-1] if word.endswith("e") else word}
    if lang == "nl" and len(word) > 2 and word[-1] in "kptfsgbdlmnr" and word[-2] in "aeiou" and word[-3] not in "aeiou":
        stems.add(word + word[-1])              # (klik -> klikken: a short vowel keeps its doubled consonant)
    if lang == "en" and word.endswith("y"):
        out.add(word[:-1] + "ies")
    for stem in stems:
        for ending in ENDINGS.get(lang, ()):
            out.add(stem + ending)
    return sorted(w for w in out - {word} if known(lang, w))


def _key(text):
    return clean(text).replace(" ", "")


class Recogniser:
    """One language, limited to a list of phrases. heard(samples) -> (phrase or None, confidences); last = (what it
    heard, its confidences) of the latest sound, for showing why a phrase did or did not count."""

    def __init__(self, lang, phrases, sample_rate=16000, decoys=None):
        lib = _library()
        if lib is None:
            raise OSError(unavailable())
        path = models_dir() / MODELS[lang]
        self.lib, self.lang = lib, lang
        self.phrases = sorted({clean(p) for p in phrases if clean(p)})
        # heard text without spaces -> the phrase ("pinda kaas" and "pindakaas" are the same command)
        self.by_key = {_key(p): p for p in self.phrases}
        listened = sorted({prepare(lang, p)[0] for p in self.phrases})
        self.last = None
        self.model = lib.vosk_model_new(str(path).encode())
        if not self.model:
            raise OSError("the %s word model could not be loaded (%s)" % (lang, path))
        words = {w for p in listened for w in p.split()}
        near = {f for w in words for f in forms(lang, w)}
        others = sorted(({clean(w) for w in (common_words(lang) if decoys is None else decoys)} | near) - words
                        - set(listened))
        # (ensure_ascii=False: escaped, "één" reached the recogniser as the letters \u00e9\u00e9n and was never heard)
        grammar = json.dumps(listened + others + [UNKNOWN], ensure_ascii=False)
        self.rec = lib.vosk_recognizer_new_grm(self.model, float(sample_rate), grammar.encode("utf-8"))
        if not self.rec:
            lib.vosk_model_free(self.model)
            raise OSError("the word list could not be used")
        lib.vosk_recognizer_set_words(self.rec, 1)
        self.lock = threading.Lock()

    def heard(self, samples):
        """samples: float audio (-1..1, the listener's sample rate). -> (one of the phrases or None, [conf...])."""
        import numpy as np
        pcm = np.clip(np.asarray(samples, np.float32) * 32767.0, -32768, 32767).astype("<i2")
        with self.lock:
            # Kaldi writes its result (JSON) with the C library's number format: with a Dutch desktop (LC_NUMERIC
            # nl_NL, which Qt takes over) "0,95" is not JSON. The standard format (Python itself does not use it)
            locale.setlocale(locale.LC_NUMERIC, "C")
            self.lib.vosk_recognizer_accept_waveform_s(self.rec, pcm.ctypes.data, len(pcm))
            out = json.loads(self.lib.vosk_recognizer_final_result(self.rec).decode("utf-8", "replace") or "{}")
            self.lib.vosk_recognizer_reset(self.rec)
        words = out.get("result") or []
        raw = out.get("text", "")
        conf = [float(w.get("conf", 0.0)) for w in words]
        self.last = (raw, conf)
        phrase = self.by_key.get(_key(raw)) if UNKNOWN not in raw else None
        if phrase is None or not conf or min(conf) < MIN_CONF:
            return None, conf
        return phrase, conf

    def close(self):
        if self.rec:
            self.lib.vosk_recognizer_free(self.rec)
            self.rec = None
        if self.model:
            self.lib.vosk_model_free(self.model)
            self.model = None
