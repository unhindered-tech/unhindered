"""Read aloud (text-to-speech), offline: sherpa-onnx with Piper voices from models/voices/ (see NOTICE for their
licences). Text-to-speech has the strongest evidence of the reading aids for dyslexia (Wood et al. 2018, a meta-analysis: d = 0.35).

A Speaker loads one voice (per language, on first use), turns text into sound sentence by sentence in a thread and
plays it while the next sentence is being made, so speech starts after the first sentence instead of after the whole
text. stop() ends it at once. Nothing is stored or sent: the sound only goes to the speakers.
"""
import re
import sys
import threading
import time

from .system import app_dir

# language -> voices (folder names in models/voices/), the first is the default
VOICES = {"nl": ("piper-nl_NL-ronnie-medium", "piper-nl_BE-nathalie-medium", "piper-nl_NL-pim-medium",
                 "piper-nl_BE-rdh-medium"),
          "en": ("piper-en_GB-alba-medium", "piper-en_GB-cori-medium", "piper-en_US-joe-medium",
                 "vits-piper-en_US-kristin-medium-int8", "vits-piper-en_US-ljspeech-medium-int8")}
VOICE_NAMES = {"piper-nl_NL-ronnie-medium": "Ronnie (Nederlands)", "piper-nl_BE-nathalie-medium": "Nathalie (Vlaams)",
               "piper-nl_NL-pim-medium": "Pim (Nederlands)", "piper-nl_BE-rdh-medium": "RDH (Vlaams)",
               "piper-en_GB-alba-medium": "Alba (British English)", "piper-en_GB-cori-medium": "Cori (British English)",
               "piper-en_US-joe-medium": "Joe (American English)",
               "vits-piper-en_US-kristin-medium-int8": "Kristin (American English)",
               "vits-piper-en_US-ljspeech-medium-int8": "LJ (American English)"}
# what a voice says when there is no text to try it with
SAMPLES = {"nl": "Hallo, zo klinkt deze stem. Vandaag lezen we samen een stukje voor.",
           "en": "Hello, this is what this voice sounds like. Today we read a few lines together."}
MAX_CHARS = 20000                       # longer selections are cut (a whole book at once is not meant)
OWN_NOISE = {"noise_scale": 0.5, "noise_scale_w": 0.333}     # the "piper-" voices: as their makers advise
CALM = {"noise_scale": 0.3, "noise_scale_w": 0.4}    # the voice's variation for spelling (normal: 0.667 / 0.8)
MAX_SPELL_WORDS = 40                    # spelling: at most this many words (a selected page would take an hour)
SPELL_CHUNK = 4                         # spelling: at most this many characters per sentence
SHORT_WORDS = 3                         # up to this many words, a sentence is made with extra care (Speaker._make)
SHORT_KEEP = 200                        # short texts whose sound is kept (said again at once)
SHORT_AGREE = 1.3                       # two versions of a short sentence this close in length are both right
LOUDNESS = 10 ** (-16 / 20)             # every voice's speech brought to this loudness (RMS of its spoken parts)
CEILING = 10 ** (-1 / 20)               # ... unless that would take a peak above this (no distortion)
MAX_ENGINES = 4                         # voices kept loaded at once (~40-120 MB each)


def locale(voice):
    """"nl-NL" of a voice's folder name."""
    return re.search(r"[a-z]{2}_[A-Z]{2}", voice).group().replace("_", "-")


def language_of(voice):
    """The language ("nl") a voice speaks, or None for an unknown one."""
    return next((lang for lang, vs in VOICES.items() if voice in vs), None)


def current_name(voice):
    """The folder name of a voice saved in the settings before the voices were replaced ("vits-piper-...-int8")."""
    new = (voice or "").replace("vits-piper-", "piper-").replace("-int8", "")
    return new if new in VOICE_NAMES else voice


def voices_dir():
    return app_dir() / "models" / "voices"


def installed():
    """Voice folders that are present."""
    d = voices_dir()
    return [v for vs in VOICES.values() for v in vs if (d / v / "tokens.txt").exists()]


# the most common short words per language: enough to tell Dutch from English in a sentence or more
COMMON = {"nl": set("de het een en van ik je dat is niet op te zijn met voor er maar als ook wat aan bij nog naar "
                    "die dit hij zij wij we ze was heeft hebben geen of uit om dan wel wordt worden kan".split()),
          "en": set("the a an and of i you that is not on to be with for there but as also what at by still "
                    "this he she we they was has have no or out then can it are in will would".split())}


def guess_language(text, default="nl"):
    """'nl' or 'en' by counting common words (the first languages with voices); default when it cannot tell."""
    words = re.findall(r"[a-zà-ÿ']+", (text or "").lower())
    score = {lang: sum(w in common for w in words) for lang, common in COMMON.items()}
    if score["nl"] == score["en"]:
        return default
    return max(score, key=score.get)


def language_parts(text, default="nl"):
    """A text that mixes languages -> [(lang, part)]: each sentence in the language most of its common words belong
    to; a sentence without a clear answer (none, or as many of each) continues in the language before it (at the
    start: the whole text's). One foreign term in a sentence does not switch it: only the small common words count
    (the, het, is ...), and the sentence's own outnumber it. Neighbouring sentences in one language are one part."""
    current = guess_language(text, default)
    out = []
    for sentence in sentences(text):
        words = re.findall(r"[a-zà-ÿ']+", sentence.lower())
        score = {lang: sum(w in common for w in words) for lang, common in COMMON.items()}
        best = max(score, key=score.get)
        if score[best] > 0 and list(score.values()).count(score[best]) == 1:
            current = best
        if out and out[-1][0] == current:
            out[-1] = (current, out[-1][1] + " " + sentence)
        else:
            out.append((current, sentence))
    return out


SIGNS = {"nl": {",": "komma", ".": "punt", "@": "apenstaartje", "-": "streepje", "_": "laag streepje", "/": "schuine "
                "streep", "\\": "backslash", ":": "dubbele punt", ";": "puntkomma", "!": "uitroepteken", "?": "vraagteken",
                "'": "apostrof", '"': "aanhalingsteken", "(": "haakje openen", ")": "haakje sluiten", "+": "plus",
                "=": "is-gelijk", "&": "en-teken", "#": "hekje", "%": "procent", "*": "sterretje", "€": "euro",
                "$": "dollar"},
         "en": {",": "comma", ".": "dot", "@": "at", "-": "dash", "_": "underscore", "/": "slash", "\\": "backslash",
                ":": "colon", ";": "semicolon", "!": "exclamation mark", "?": "question mark", "'": "apostrophe",
                '"': "quote", "(": "open bracket", ")": "close bracket", "+": "plus", "=": "equals", "&": "ampersand",
                "#": "hash", "%": "percent", "*": "star", "€": "euro", "$": "dollar"}}
CAPITAL = {"nl": "hoofdletter", "en": "capital"}
SPACE = {"nl": "spatie", "en": "space"}


def spell(text, lang):
    """Text -> what to say to spell it letter by letter: each letter on its own (the voice's pronunciation dictionary
    says a lone letter by its name in its language; written-out names were misread: English "ay" came out as "I"),
    "capital" before capitals, names for signs, digits as they are. Sentences of at most SPELL_CHUNK characters and
    "space" as a sentence of its own: the voice starts babbling on long runs of letters (measured: a word spelled
    in one go came out as "E-F-E-F-E-F..."), while short pieces came out right every time."""
    lang = lang if lang in SIGNS else "en"
    pieces = []
    for i, word in enumerate((text or "").split()[:MAX_SPELL_WORDS]):
        if i:
            pieces.append(SPACE[lang])
        said = []
        for ch in word:
            if ch.isalpha():
                said.append(("%s %s" % (CAPITAL[lang], ch)) if ch.isupper() else ch.upper())
            elif ch in SIGNS[lang]:
                said.append(SIGNS[lang][ch])
            else:                               # digits and the rest: the voice says them itself
                said.append(ch)
        pieces += [", ".join(said[k:k + SPELL_CHUNK]) for k in range(0, len(said), SPELL_CHUNK)]
    return ". ".join(pieces) + "." if pieces else ""


def voice_for(lang, cfg=None):
    """The voice to use for a language: the one picked in the settings (if installed), else the first installed."""
    have = installed()
    picked = current_name((cfg or {}).get("read_voice_" + lang) or "")
    if picked in have:
        return picked
    return next((v for v in VOICES.get(lang, ()) if v in have), None)


LONGEST = 160       # a sentence longer than this (letters) is read in pieces: the voice loses its way in very long
                    # ones without punctuation, and the first sound waits until the first piece is made
FIRST = 90          # the first piece at most this long: the sound starts sooner


def even(samples, rate):
    """A sentence's sound at the same loudness for every voice: the voices come out 5-12 dB quieter than full scale and
    differ by up to 6 dB among themselves (measured on 30 texts each); Piper's own engine scales each sentence to
    full scale. The spoken parts (20 ms blocks above -45 dBFS) brought to LOUDNESS, the peak kept under CEILING."""
    import numpy as np
    x = np.asarray(samples, np.float32)
    n = max(1, int(rate * 0.02))
    blocks = x[:len(x) // n * n].reshape(-1, n) if len(x) >= n else x.reshape(1, -1)
    rms = np.sqrt((blocks ** 2).mean(axis=1)) if blocks.size else np.zeros(0)
    spoken = rms[rms > 10 ** (-45 / 20)]
    peak = float(np.abs(x).max()) if x.size else 0.0
    if not spoken.size or peak <= 0:
        return x
    gain = min(LOUDNESS / float(np.sqrt((spoken ** 2).mean())), CEILING / peak)
    return x * gain


def _pieces(p, longest):
    """A long sentence in pieces of at most `longest`: at a ; : or comma when there is one past the first third, else
    at a space (never inside a word)."""
    out = []
    while len(p) > longest:
        cut = max(p.rfind(c, 0, longest) for c in (", ", "; ", ": "))
        if cut < longest // 3:
            cut = p.rfind(" ", 0, longest)
        cut = cut + 1 if cut > 0 else longest
        out.append(p[:cut].strip())
        p = p[cut:].strip()
    return out + ([p] if p else [])


def sentences(text):
    """Split into sentences (sentences.py), long ones in pieces, so speech can start early, sounds natural and can
    stop between them."""
    from .sentences import plain, spans
    text = "\n".join((text or "")[:MAX_CHARS].splitlines())
    out = []
    for a, b in spans(text):
        out += _pieces(plain(text[a:b]), FIRST if not out else LONGEST)
    return [p for p in out if p]


OUT_BUFFER_S = 0.12             # (Windows: the sound buffer; WASAPI starts the sound within ~0.05 s of it anyway)


def output_stream(sd, rate):
    """The sound stream of a reading. On Windows through WASAPI: PortAudio's default there is the old MME output, whose
    "high" latency made the first sound come 0.21 s after it was written (WASAPI 0.04-0.06 s, measured in the speakers'
    peak meter); the default output when WASAPI cannot be opened. Elsewhere the default output ("high" is 0.035 s with
    ALSA / PipeWire)."""
    if sys.platform == "win32":
        try:
            api = next(a for a in sd.query_hostapis() if "WASAPI" in a["name"])
            if api["default_output_device"] >= 0:
                return sd.OutputStream(device=api["default_output_device"], samplerate=rate, channels=1,
                                       dtype="float32", latency=OUT_BUFFER_S,
                                       extra_settings=sd.WasapiSettings(auto_convert=True))
        except Exception:                       # (no WASAPI, or it refused: the default output)
            pass
    return sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="high")


class Speaker:
    def __init__(self, voice=None, speed=1.0):
        self.voice, self.speed = voice, speed
        self._engines = {}                      # (voice, calm) -> its speech engine, loaded on first use
        self._short = {}                        # (short text, voice, speed) -> its sound, the newest last
        self._load_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._gen_lock = threading.Lock()        # one sentence made at a time (an old reading may still be making one)
        self.speaking = False
        self.playing = None                     # the tag of the part being heard now (say(parts=...))
        self.error = None

    def _engine(self, voice, calm=False):
        """The voice's speech engine; calm: less variation from one time to the next (spelling: single letters
        were often unclear with the voice's normal variation; measured with offline speech recognition)."""
        key = (voice, calm)
        with self._load_lock:                   # (loaded once, also when the background preload asks at the same time)
            return self._engine_locked(key, voice, calm)

    def _engine_locked(self, key, voice, calm):
        if key not in self._engines:            # (kept: a mixed-language text switches voices without reloading)
            import glob
            import sherpa_onnx
            d = voices_dir() / voice
            data = d / "espeak-ng-data"
            data = data if data.exists() else voices_dir() / "espeak-ng-data"      # (the "piper-" voices share one)
            model = glob.glob(str(d / "*.onnx"))[0]
            cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=model, tokens=str(d / "tokens.txt"),
                                                           data_dir=str(data),
                                                           **(CALM if calm else OWN_NOISE if voice.startswith("piper-") else
                                                              {})),
                num_threads=2))
            while len(self._engines) >= MAX_ENGINES:            # (memory: the oldest goes)
                self._engines.pop(next(iter(self._engines)))
            self._engines[key] = sherpa_onnx.OfflineTts(cfg)
        return self._engines[key]

    def _make(self, p, voice, calm, speed, stop=None):
        samples, rate = self._make_plain(p, voice, calm, speed, stop)
        return even(samples, rate), rate

    def _make_plain(self, p, voice, calm, speed, stop=None):
        """One sentence -> (samples, rate). A voice can go on babbling after one or two words ("test" came out as
        "testshshsh", up to 4 s long; measured with the English voice Cori, seldom with the others): short sentences
        are made with the calm voice, once as they are and once with a full stop (words that babble one way came out
        right the other way). When the two differ in length, two more are made and the shortest one is the right one."""
        import numpy as np

        def once(text, engine):
            with self._gen_lock:
                a = engine.generate(text, sid=0, speed=speed)
            return np.asarray(a.samples, np.float32), a.sample_rate

        def length(made):
            loud = np.flatnonzero(np.abs(made[0]) > 0.02)
            return (loud[-1] - loud[0]) / made[1] if len(loud) else 0.0
        if len(p.split()) > SHORT_WORDS:
            return once(p, self._engine(voice, calm))
        key = (p, voice, speed)
        if key in self._short:                  # (said before: at once; a screen reader says "OK, button" often)
            self._short[key] = self._short.pop(key)
            return self._short[key]
        made = self._make_short(p, voice, speed, stop, once, length)
        if not (stop is not None and stop.is_set()):
            self._short[key] = made
            while len(self._short) > SHORT_KEEP:
                self._short.pop(next(iter(self._short)))
        return made

    def _make_short(self, p, voice, speed, stop, once, length):
        engine = self._engine(voice, True)
        bare = p.rstrip(".") or p
        first = once(bare, engine)
        if stop is not None and stop.is_set():  # (stopped meanwhile: nothing of it is heard)
            return first
        versions = [first, once(bare + ("" if bare[-1:] in "!?:;," else "."), engine)]
        a, b = sorted(length(v) for v in versions)
        if b > a * SHORT_AGREE and not (stop is not None and stop.is_set()):
            versions += [once(bare, engine), once(bare + ".", engine)]
        short = min(map(length, versions))      # (the shortest is not babbling; of those about as long the longest: a
        return max((v for v in versions if length(v) <= short * SHORT_AGREE), key=length)   # clipped "test" is "tess")

    def preload(self, voice):
        """Load a voice in the background now (both ways: short texts use the calm one), so the first thing said does
        not wait for it (~1 s)."""
        def load():
            for calm in (False, True):
                self._engine(voice, calm)
        if voice and not all((voice, c) in self._engines for c in (False, True)):
            threading.Thread(target=load, daemon=True).start()

    def say(self, text, voice=None, speed=None, calm=False, parts=None):
        """Start reading text aloud (stops what is being read now, and waits until it has). parts: [(text, voice)]
        or [(text, voice, tag)] instead, e.g. per language (language_parts); a part without its voice installed gets
        voice; playing: the tag of the part being heard now (e.g. where it is in a document, to highlight it)."""
        self.stop()
        old = self._thread
        if old is not None and old.is_alive():
            old.join(2.0)                       # its sound stream is closed before the new one opens
        voice = voice or self.voice or (installed() or [None])[0]
        pieces = [(p, item[1] or voice, item[2] if len(item) > 2 else None)
                  for item in (parts if parts is not None else [(text, voice)]) for p in sentences(item[0])]
        self.playing = None
        if not pieces:
            return
        if any(v is None for _, v, _ in pieces):
            self.error = "no voice installed (models/voices)"
            return
        later = list(dict.fromkeys(v for _, v, _ in pieces[1:] if v != pieces[0][1]))
        self._stop = threading.Event()
        if later:                               # the other voices loaded meanwhile (else a pause at the first switch),
            first, stop = (pieces[0][1], calm), self._stop      # after the first one (that one the reading waits for)

            def preload():
                end = time.monotonic() + 10     # (the first one failed to load: give up)
                while first not in self._engines and not stop.wait(0.05):
                    if time.monotonic() > end:
                        return
                for v in later:
                    if not stop.is_set():
                        self._engine(v, calm)
            threading.Thread(target=preload, daemon=True).start()
        self._thread = threading.Thread(target=self._run, args=(pieces, speed or self.speed, self._stop, calm),
                                        daemon=True)
        self.speaking = True
        self._thread.start()

    def _run(self, parts, speed, stop, calm=False):
        """Make the sentences one after the other (the next while the previous plays) and write them into ONE sound
        stream of this reading. A stream per sentence, through sounddevice's shared play()/stop(), garbled speech:
        many short sentences (spelling) opened and closed many streams, and a reading being stopped could stop the
        next one's sound."""
        import queue
        import numpy as np
        import sounddevice as sd
        made = queue.Queue(maxsize=2)

        def give(item):
            while not stop.is_set():            # (a stopped reading takes nothing more: the thread ends)
                try:
                    return made.put(item, timeout=0.2)
                except queue.Full:
                    continue

        def make():
            try:
                for p, voice, tag in parts:
                    if stop.is_set():
                        break
                    give((*self._make(p, voice, calm, speed, stop), tag))
            except Exception as e:              # a damaged voice file: say so, never crash the app
                self.error = str(e)
            give(None)
        threading.Thread(target=make, daemon=True).start()
        stream = stream_rate = None
        try:
            while not stop.is_set():
                try:
                    item = made.get(timeout=0.05)       # (stopping is quick also while a voice still loads)
                except queue.Empty:
                    continue
                if item is None:
                    break
                samples, rate, tag = item
                if stream is None:              # (the reading's first sound: the voice's own lead-in silence, ~0.05 s,
                    loud = np.flatnonzero(np.abs(samples) > 0.02)       # left out: it starts sooner)
                    if len(loud):
                        samples = samples[max(0, loud[0] - rate // 100):]
                if stop is self._stop:
                    self.playing = tag          # (heard from now on: its sound goes out next)
                if stream is not None and rate != stream_rate:          # (another voice with another rate)
                    stream.stop()
                    stream.close()
                    stream = None
                if stream is None:
                    stream = output_stream(sd, rate)
                    stream.start()
                    stream_rate = rate
                step = max(1, rate // 10)       # written in pieces of 0.1 s, so stopping is quick
                for i in range(0, len(samples), step):
                    if stop.is_set():
                        break
                    stream.write(samples[i:i + step].reshape(-1, 1))
            if stream is not None:
                if stop.is_set():
                    stream.abort()              # at once
                else:
                    stream.write(np.zeros((rate // 5, 1), np.float32))   # the last words are not cut off
                    stream.stop()               # (plays what is left)
        except Exception as e:                  # no sound device: say so
            self.error = str(e)
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            if stop is self._stop:
                self.speaking, self.playing = False, None

    def stop(self):
        self._stop.set()
        self.speaking, self.playing = False, None

    def save(self, text, path, voice=None, speed=None, done=None, calm=False, parts=None):
        """Speak text into a sound file (WAV, 16-bit mono; to listen to later or on a phone) in a thread; done(path,
        error) when finished (error None, or what went wrong). Sentences get a short pause between them. parts:
        [(text, voice)] as in say()."""
        voice = voice or self.voice or (installed() or [None])[0]
        pieces = [(p, v or voice) for part, v in (parts if parts is not None else [(text, voice)])
                  for p in sentences(part)]
        speed = speed or self.speed

        def work():
            import wave
            import numpy as np
            error = None
            try:
                if any(v is None for _, v in pieces):
                    raise RuntimeError("no voice installed (models/voices)")
                if not pieces:
                    raise RuntimeError("nothing to say")
                chunks, rate = [], None
                for p, v in pieces:
                    samples, made_rate = self._make(p, v, calm, speed)
                    if rate is not None and made_rate != rate:          # (another voice's rate: resampled)
                        samples = np.interp(np.arange(0, len(samples), made_rate / rate), np.arange(len(samples)),
                                            samples).astype(np.float32)
                    rate = rate or made_rate
                    chunks += [samples, np.zeros(rate // 4, np.float32)]
                pcm = (np.clip(np.concatenate(chunks), -1, 1) * 32767).astype("<i2")
                with open(path, "wb") as f, wave.open(f, "wb") as w:    # (the file first: a folder that cannot
                    w.setnchannels(1)                                       # be written fails cleanly)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(pcm.tobytes())
            except Exception as e:              # no voice, a damaged voice file, the folder not writable
                error = str(e)
            if done is not None:
                done(path, error)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t
