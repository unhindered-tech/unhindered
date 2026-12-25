"""Dictation (offline speech-to-text): speak, and the words are written into the program you are in.

Speech-to-text helps writers with dyslexia write longer and better texts (studies of assistive technology). The model is
OpenAI's Whisper (MIT licence) run by sherpa-onnx, from models/asr/: "small" (measured on clean Dutch and English
speech: 9.6% / 0% of words wrong, 1.5x faster than speech on a 2022 laptop) or, for slower computers, "base".

A Dictation records from the microphone into memory while on (start / stop), then turns the sound into text in a
thread; done() gives the text once. Nothing is stored or sent: the sound is dropped after the text is made.
"""
import re
import threading

import numpy as np

from .system import app_dir

SR = 16000
MAX_S = 120                             # one dictation at most this long (then it stops by itself)
LOUD_X = 4.0                            # speech: a block this many times above the room's level (about 12 dB)
MODELS = {"small": "sherpa-onnx-whisper-small", "base": "sherpa-onnx-whisper-base"}


def models_dir():
    return app_dir() / "models" / "asr"


def installed():
    """Model names (MODELS keys) whose files are present."""
    return [m for m, folder in MODELS.items() if (models_dir() / folder / ("%s-tokens.txt" % m)).exists()]


_recognizers = {}


def recognizer(model, language):
    """A Whisper recogniser (loaded once per model and language; language "" = recognised from the speech)."""
    key = (model, language)
    if key not in _recognizers:
        import sherpa_onnx
        d = models_dir() / MODELS[model]
        _recognizers[key] = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / ("%s-encoder.int8.onnx" % model)), decoder=str(d / ("%s-decoder.int8.onnx" % model)),
            tokens=str(d / ("%s-tokens.txt" % model)), language=language, task="transcribe", num_threads=4)
    return _recognizers[key]


QUIET_RMS = 0.003                       # quieter than this throughout: nothing was said (Whisper would make up text)


def clean(text):
    """Whisper's sound labels ("[music]", "(applause)", "*buzzer*") are not words: left out."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


last_language = None                    # the language the previous dictation was written in ("as heard")
LANGUAGES = ("nl", "en")               # what "as heard" chooses between (the languages with voices and word lists)
DETECT_S = 6                            # "as heard": the language is recognised from this much of the start


def detect_language(samples, model="small", default="nl"):
    """The language spoken, out of LANGUAGES: Whisper guesses it from the start of the sound, and that guess counts
    only when its words are recognisably Dutch or English; else default. Left to itself, Whisper picks from ~100
    languages per piece of sound and wrote parts of a Dutch dictation in English, Finnish and Hebrew."""
    from .speech import COMMON, guess_language
    text = transcribe(np.asarray(samples, np.float32)[:DETECT_S * SR], model, "")
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    if not any(w in common for w in words for common in COMMON.values()):
        return default
    lang = guess_language(text, default)
    return lang if lang in LANGUAGES else default


def transcribe(samples, model="small", language=""):
    """16 kHz mono float32 samples -> text ("" for silence or only sound labels)."""
    x = np.asarray(samples, np.float32)
    if not len(x) or float(np.sqrt(np.mean(x ** 2))) < QUIET_RMS:
        return ""
    rec = recognizer(model, language)
    stream = rec.create_stream()
    stream.accept_waveform(SR, x)
    rec.decode_stream(stream)
    return clean(stream.result.text)


class Dictation:
    def __init__(self, device=None, model=None, language="", listener=None, default_language="nl"):
        self.device, self.language, self.default_language = device, language, default_language
        self.listener = listener                # voice commands' Listener on the same microphone: its sound is used
        self.model = model or (installed() or [None])[0]
        self.recording = self.working = False
        self.error = None
        self.result = None                      # how the last one ended: "text", "nothing", "short" or "error"
        self.level = 0.0                        # loudness of the latest sound block (rms)
        self.last_text = ""                     # the last text made (shown briefly on screen, never stored)
        self._blocks, self._stream, self._text = [], None, None
        self._lock = threading.Lock()
        self.stop_after = None                  # seconds of silence after speech that end it by itself (None: never)
        self.wants_stop = False                 # (set from the sound thread; the window stops it)
        self._levels, self._since_loud, self._heard = [], 0, False

    def start(self):
        """Start listening (the microphone is open only while recording)."""
        if self.recording or self.working:
            return
        if self.model is None:
            self.error = "no dictation model installed (models/asr)"
            return
        from .voice import open_microphone
        self.error, self._blocks, self.result = None, [], None
        self.wants_stop, self._levels, self._since_loud, self._heard = False, [], 0, False
        self.recording = True                   # before opening: the first sound arrives at once
        lis = self.listener
        if lis is not None and lis.stream is not None:      # the microphone is open already: no second stream
            lis.taps.append(self._take)
            return
        try:
            self._stream = open_microphone(self.device, 1600, self._take)
        except Exception as e:                  # no microphone: say so
            self.error, self.recording = str(e), False

    def _take(self, block):
        self.level = float(np.sqrt(np.mean(block * block))) if len(block) else 0.0     # (shown while listening)
        with self._lock:
            if self.recording and sum(len(b) for b in self._blocks) < MAX_S * SR:
                self._blocks.append(block)
        if self.recording and self.stop_after:
            self._silence(len(block))

    def _silence(self, n):
        """Stop on silence: a block counts as speech when clearly above the room's level (the quietest tenth of the
        recording so far, times LOUD_X) and above QUIET_RMS; once speech was heard, stop_after seconds without it
        end the dictation (wants_stop: the window stops it, as the second gesture would)."""
        self._levels.append(self.level)
        floor = float(np.percentile(self._levels, 10))
        if self.level > max(floor * LOUD_X, QUIET_RMS):
            self._heard, self._since_loud = True, 0
        else:
            self._since_loud += n
        if self._heard and self._since_loud >= self.stop_after * SR:
            self.wants_stop = True

    def stop(self):
        """Stop listening and make the text (in a thread; done() gives it)."""
        if not self.recording:
            return
        self.recording = False
        lis = self.listener
        if lis is not None and self._take in lis.taps:
            lis.taps.remove(self._take)
        try:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
        except Exception:
            pass
        self._stream = None
        with self._lock:
            samples, self._blocks = (np.concatenate(self._blocks) if self._blocks else np.zeros(0, np.float32)), []
        if len(samples) < SR // 4:              # (under a quarter second: nothing said)
            self.result = "short"
            return
        self.working = True
        threading.Thread(target=self._work, args=(samples,), daemon=True).start()

    def _work(self, samples):
        global last_language
        try:
            lang = self.language
            if not lang:                        # "as heard": Dutch or English, else the language used last time
                lang = last_language = detect_language(samples, self.model, last_language or self.default_language)
            text = transcribe(samples, self.model, lang)
        except Exception as e:                  # a damaged model file: say so, never crash the app
            self.error, text = str(e), ""
        with self._lock:
            self._text, self.working, self.last_text = text, False, text
            self.result = "error" if self.error else ("text" if text else "nothing")

    def toggle(self):
        self.stop() if self.recording else self.start()

    def done(self):
        """The text of the last dictation, once (None while there is none)."""
        with self._lock:
            text, self._text = self._text, None
        return text
