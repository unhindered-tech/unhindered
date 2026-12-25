"""Unhindered's read-aloud voices for the desktop's own speech service (Speech Dispatcher), so Orca can speak with them
instead of its default eSpeak voice.

Speech Dispatcher starts this program by itself (the small file screenreader.set_voice() puts in the person's own
module folder) and talks to it over its input and output; the sound goes back to Speech Dispatcher, which plays it.
The protocol is that of its module_process.c (0.12): SPEAK / CHAR / KEY with the text and a line ".", STOP, PAUSE, SET,
AUDIO, LIST VOICES. Everything happens on this computer; what is said is not stored or logged (short texts are kept in
memory, so a letter or a button's name said again comes at once)."""
import html
import os
import re
import sys
import threading
from collections import OrderedDict

NAME = "unhindered"
CHUNK = 4096                            # samples per piece of sound (stopping is quick)
KEEP = 300                              # short texts kept in memory
KEEP_CHARS = 40
EXPECT_S = (0.6, 0.13)                  # a short text takes at most about this: seconds + seconds per letter
KEYS = {"nl": {"return": "enter", "space": "spatie", "backspace": "backspace", "up": "omhoog", "down": "omlaag",
               "left": "links", "right": "rechts"}, "en": {"return": "enter"}}


def plain(ssml):
    """What to say and the marks in it: "<speak><mark name="0:3"/>num lock</speak>" -> ("num lock", [(0, "0:3")]); a
    mark's place is counted in letters without spaces."""
    text, marks, count = "", [], 0
    for tag, words in re.findall(r"(<[^<>]*>)|([^<]+|<)", ssml):
        if tag:
            m = re.match(r"<mark\s+name=[\"']([^\"']*)", tag)
            if m:
                marks.append((count, html.unescape(m.group(1))))
            continue
        words = html.unescape(words)
        text += words
        count += len(re.sub(r"\s", "", words))
    return text, marks


def speed(rate):
    """Speech Dispatcher's rate (-100..100) -> times the voice's own speed (a third .. three times)."""
    return 3 ** (max(-100, min(rate, 100)) / 100)


class Module:
    def __init__(self, read, write, speaker=None, prefs=None):
        self.read, self.write_, self.prefs = read, write, prefs or {}
        self.set = {"rate": 0, "volume": 100, "language": ""}
        self.lock = threading.Lock()            # one message at a time on the output
        self.job = 0                            # goes up with every text and every stop: an older one ends itself
        self.how = "STOP"                       # how the text going on was ended: STOP or PAUSE
        self.speaker, self.kept, self.thread = speaker, OrderedDict(), None
        self.fresh = None                       # -> the person's choices when they changed, else None

    def pace(self):
        """Times the voice's own speed: what Orca asks for and the speed set in the app."""
        try:
            own = float(self.prefs.get("reader_speed") or 1.0)
        except (TypeError, ValueError):
            own = 1.0
        return round(max(0.3, min(speed(self.set["rate"]) * own, 5.0)), 2)

    # -- output ----------------------------------------------------------------------------------------------------
    def tell(self, *lines):
        with self.lock:
            self.write_("".join(ln + "\n" for ln in lines).encode())

    def sound(self, samples, rate):
        import numpy as np
        gain = max(0, min((self.set["volume"] + 100) / 200, 1))
        data = (np.clip(samples * gain, -1, 1) * 32767).astype("<i2").tobytes()
        data = data.replace(b"\x7d", b"\x7d\x5d").replace(b"\n", b"\x7d\x2a")      # (its escapes: bit 5 turned over)
        head = "".join("705-%s=%d\n" % kv for kv in (("bits", 16), ("num_channels", 1), ("sample_rate", rate),
                                                     ("num_samples", len(samples)), ("big_endian", 0)))
        with self.lock:
            self.write_(head.encode() + b"705-AUDIO\0" + data + b"\n705 AUDIO\n")

    # -- speaking --------------------------------------------------------------------------------------------------
    def language(self, text):
        from . import speech
        lang = (self.set["language"] or os.environ.get("LANG", "en"))[:2].lower()
        lang = lang if lang in speech.VOICES else "en"
        return speech.guess_language(text, lang) if len(text.split()) > 2 else lang

    def words(self, kind, text):
        """A letter's or key's name, a lone sign's name; other texts as they are."""
        from . import speech
        lang = self.language(text)
        signs = speech.SIGNS[lang]
        if kind == "KEY":
            names = [KEYS[lang].get(k.lower(), k) for k in text.split("_") if k] or [text]
            text = " ".join(names)
        t = text.strip()
        if text and not t:
            return speech.SPACE[lang], lang
        if t and len(t) <= 3 and not any(c.isalnum() for c in t):
            return " ".join(signs.get(c, "") for c in dict.fromkeys(t)).strip(), lang
        return (t.upper() if len(t) == 1 else t), lang

    def make(self, text, lang):
        """A piece of text -> (samples, rate)."""
        import numpy as np
        from . import speech
        if self.speaker is None:
            self.speaker = speech.Speaker()
        voice, pace = speech.voice_for(lang, self.prefs), self.pace()
        key = (text, voice, pace)
        if key in self.kept:
            self.kept.move_to_end(key)
            return self.kept[key]
        short = len(text) <= KEEP_CHARS         # (always the calm voice: clear, and only one copy to load)
        a = self.speaker._engine(voice, True).generate(text, sid=0, speed=pace)
        x, rate = np.asarray(a.samples, np.float32), a.sample_rate
        loud = np.flatnonzero(np.abs(x) > 0.01)
        if len(loud):                           # (the voice's silence before and after: heard as slowness)
            x = x[max(loud[0] - rate // 100, 0):loud[-1] + rate // 12]
        if short and len(x) / rate * pace > EXPECT_S[0] + EXPECT_S[1] * len(text):    # (babbling on after a word)
            x, rate = self.speaker._make(text, voice, True, pace)
        x = speech.even(x, rate)                # (every voice equally loud; the screen reader's volume on top)
        if short:
            self.kept[key] = (x, rate)
            while len(self.kept) > KEEP:
                self.kept.popitem(last=False)
        return x, rate

    def speak(self, job, kind, data):
        from . import speech
        new = self.fresh() if self.fresh is not None else None
        self.prefs = new if new is not None else self.prefs     # (another voice or speed: from the next text on)
        text, marks = plain(data) if "<speak" in data else (data, [])
        words, lang = self.words(kind, text)
        done, total = 0, 0
        self.tell("701 BEGIN")
        try:
            pieces = speech.sentences(words)
            if pieces and len(pieces[0]) > KEEP_CHARS and ", " in pieces[0]:    # (the first words sooner)
                pieces[:1] = pieces[0].replace(", ", ",\n", 1).split("\n")
            for piece in pieces:
                if job != self.job:
                    break
                x, rate = self.make(piece, lang)
                n, at = len(re.sub(r"\s", "", piece)), 0
                total = done + n
                while at < len(x) and job == self.job:
                    # a mark is told about where its word is: its share of the piece's letters
                    while marks and marks[0][0] < total and (marks[0][0] - done) / max(n, 1) * len(x) <= at:
                        self.tell("700-" + marks[0][1], "700 INDEX MARK")
                        marks.pop(0)
                    end = at + CHUNK
                    if marks and marks[0][0] < total:
                        end = min(end, max(int((marks[0][0] - done) / max(n, 1) * len(x)) + 1, at + 1))
                    self.sound(x[at:end], rate)
                    at = end
                done = total
        except Exception as e:                  # (a missing or damaged voice: Speech Dispatcher goes on)
            print("unhindered voice: %s" % e, file=sys.stderr)
        if job == self.job:
            for _, mark in marks:
                self.tell("700-" + mark, "700 INDEX MARK")
            self.tell("702 END")
        else:
            self.tell("704 PAUSE" if self.how == "PAUSE" else "703 STOP")

    # -- commands --------------------------------------------------------------------------------------------------
    def lines(self):
        """The lines of a command's data, up to the "."."""
        out = []
        while True:
            line = self.read()
            if not line:
                return None
            line = line.decode("utf-8", "replace").rstrip("\n")
            if line == ".":
                return out
            out.append(line[1:] if line.startswith(".") else line)

    def settings(self, ack, done, check=None):
        self.tell(ack)
        for line in self.lines() or ():
            k, _, v = line.partition("=")
            if check is not None and not check(k, v):
                return self.tell("303 ERROR INVALID PARAMETER OR VALUE")
            if check is None and k in self.set:
                try:
                    self.set[k] = type(self.set[k])(v) if v != "NULL" else type(self.set[k])()
                except ValueError:
                    pass
        self.tell(done)

    def end(self, how):
        self.how = how
        self.job += 1

    def command(self, line):
        """One command; False = the last one."""
        from . import speech
        word = line.split(" ")[0]
        if word == "INIT":
            self.tell("299-Unhindered's voices", "299 OK LOADED SUCCESSFULLY")
        elif word in ("SPEAK", "CHAR", "KEY", "SOUND_ICON"):
            self.tell("202 OK RECEIVING MESSAGE")
            data = "\n".join(self.lines() or ())
            if not data or word == "SOUND_ICON":
                self.tell("301 ERROR CANT SPEAK")
                return True
            if data == "space" and word != "SPEAK":
                data = " "
            self.end("STOP")
            if self.thread is not None:
                self.thread.join(3)             # (one voice at a time; it ends within a piece of sound)
            self.tell("200 OK SPEAKING")
            self.thread = threading.Thread(target=self.speak, args=(self.job, word, data), daemon=True)
            self.thread.start()
        elif word in ("STOP", "PAUSE"):
            self.end(word)
        elif word == "LIST":
            have = [v for v in speech.installed()]
            rows = ["200-%s\t%s\tnone" % (speech.VOICE_NAMES[v].split(" (")[0], speech.locale(v))
                    for v in have]
            self.tell(*rows, "200 OK VOICE LIST SENT" if rows else "304 CANT LIST VOICES")
        elif word == "SET":
            self.settings("203 OK RECEIVING SETTINGS", "203 OK SETTINGS RECEIVED")
        elif word == "AUDIO":                   # (only the way in which Speech Dispatcher plays the sound itself)
            self.settings("207 OK RECEIVING AUDIO SETTINGS", "203 OK AUDIO INITIALIZED",
                          lambda k, v: k != "audio_output_method" or v == "server")
        elif word == "LOGLEVEL":
            self.settings("207 OK RECEIVING LOGLEVEL SETTINGS", "203 OK LOGLEVEL SET", lambda k, v: True)
        elif word == "DEBUG":
            self.tell("200 OK DEBUGGING " + (line.split(" ") + ["OFF"])[1])
        elif word == "QUIT":
            self.end("STOP")
            self.tell("210 OK QUIT")
            return False
        else:
            self.tell("300 ERR UNKNOWN COMMAND")
        return True

    def run(self):
        while True:
            line = self.read()
            if not line or self.command(line.decode("utf-8", "replace").strip()) is False:
                return


def voice_settings():
    """Which voice per language, and which speed, the person picked in the app (read only)."""
    import tomllib
    from .system import config_dir
    try:
        d = tomllib.loads((config_dir() / "config.toml").read_text())
    except (OSError, ValueError):
        return {}
    return {k: d.get(k, "") for k in ("read_voice_nl", "read_voice_en", "reader_speed")}


def watch_settings():
    """-> a function: the settings again when their file changed since the last call, else None."""
    from .system import config_dir
    path, last = config_dir() / "config.toml", [None]

    def changed():
        try:
            at = path.stat().st_mtime_ns
        except OSError:
            return None
        if at == last[0]:
            return None
        last[0] = at
        return voice_settings()
    return changed


def main():
    from . import netguard
    netguard.install_child()                    # (the same lock as the app: no internet, whatever a library tries)
    out = os.dup(1)
    os.dup2(2, 1)                               # (nothing a library prints may get between the answers)

    def write(data):
        while data:
            data = data[os.write(out, data):]
    m = Module(sys.stdin.buffer.readline, write, prefs=voice_settings())
    m.fresh = watch_settings()

    def warm_up():                              # the voices loaded before the first word, the desktop's language first
        first = m.language("")
        for lang in sorted(speech.VOICES, key=lambda k: k != first):
            try:
                m.speaker._engine(speech.voice_for(lang, m.prefs), True)
            except Exception:                   # (none installed for this language)
                pass
    from . import speech
    m.speaker = speech.Speaker()
    threading.Thread(target=warm_up, daemon=True).start()
    try:
        m.run()
    except OSError:                             # (Speech Dispatcher is gone)
        pass


if __name__ == "__main__":
    main()
