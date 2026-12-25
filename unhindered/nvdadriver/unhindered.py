"""Unhindered's read-aloud voices for NVDA: a speech synthesizer driver (an NVDA add-on, put in place by Unhindered:
Visual aids, Screen reader). It runs inside NVDA and starts Unhindered's voice program (unhindered.speechmodule),
which it talks to in Speech Dispatcher's protocol, the same one Orca's speech service uses on Linux: SPEAK with the text
and NVDA's index marks, STOP, SET; back come the sound, the marks where they are spoken, and END. Everything happens on
this computer; nothing is stored or logged. COMMAND and FOLDER are filled in when the add-on is written."""
import html
import os
import re
import subprocess
import threading
from collections import deque

import config
import nvwave
from logHandler import log
from speech.commands import IndexCommand
from synthDriverHandler import SynthDriver as BaseDriver, VoiceInfo, synthDoneSpeaking, synthIndexReached

COMMAND = []
FOLDER = ""
LANGUAGES = []
ESCAPED = re.compile(rb"\x7d(.)", re.S)


class SynthDriver(BaseDriver):
    name = "unhindered"
    description = "Unhindered"
    supportedSettings = (BaseDriver.RateSetting(), BaseDriver.VolumeSetting())
    supportedCommands = {IndexCommand}
    supportedNotifications = {synthIndexReached, synthDoneSpeaking}

    @classmethod
    def check(cls):
        return bool(COMMAND) and os.path.exists(COMMAND[0])

    def _keep_errors(self):
        """What the voice program says when it fails, into NVDA's log."""
        for line in self.proc.stderr:
            log.warning("Unhindered voice: %s" % line.decode("utf-8", "replace").rstrip())

    def __init__(self):
        super().__init__()
        self._rate, self._volume = 50, 100
        self.lock = threading.Lock()
        self.waiting = deque()                  # texts not sent yet: one at a time, the next after its END
        self.sent = self.begun = self.dropped = 0   # SPEAKs sent / begun; those up to `dropped` are cancelled
        self.busy, self.rate_hz = False, 22050
        self.proc = subprocess.Popen(COMMAND, cwd=FOLDER or None, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, creationflags=0x08000000)   # CREATE_NO_WINDOW
        threading.Thread(target=self._keep_errors, name="unhindered voice errors", daemon=True).start()
        self.player = self._player(self.rate_hz)
        self._send(b"INIT\n")
        self._settings()
        threading.Thread(target=self._listen, name="unhindered voice", daemon=True).start()

    def _player(self, hz):
        return nvwave.WavePlayer(channels=1, samplesPerSec=hz, bitsPerSample=16,
                                 outputDevice=config.conf["audio"]["outputDevice"])

    def _send(self, data):
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except OSError:
            log.error("Unhindered's voice program ended")

    def _settings(self):
        self._send(("SET\nrate=%d\nvolume=%d\n.\n" % ((self._rate - 50) * 2, self._volume * 2 - 100)).encode())

    # -- NVDA's side -------------------------------------------------------------------------------------------------
    def speak(self, speechSequence):
        parts = []
        for item in speechSequence:
            if isinstance(item, str):
                parts.append(html.escape(item))
            elif isinstance(item, IndexCommand):
                parts.append('<mark name="%d"/>' % item.index)
        text = "<speak>%s</speak>" % "".join(parts).replace("\n", " ")
        with self.lock:
            self.waiting.append(text)
            if not self.busy:
                self._next()

    def _next(self):
        """(under the lock) The next text to the voice program."""
        if not self.waiting:
            return
        self.busy = True
        self.sent += 1
        self._send(("SPEAK\n%s\n.\n" % self.waiting.popleft()).encode("utf-8"))

    def cancel(self):
        with self.lock:
            self.waiting.clear()
            self.dropped, self.busy = self.sent, False
            self._send(b"STOP\n")
        self.player.stop()

    def pause(self, switch):
        self.player.pause(switch)

    def _getAvailableVoices(self):
        """One voice: the voice program picks the person's voice per language (the app's Reading & writing page)."""
        return {"unhindered": VoiceInfo("unhindered", "Unhindered", LANGUAGES[0] if LANGUAGES else None)}

    def _get_availableLanguages(self):
        return set(LANGUAGES)

    def _get_voice(self):
        return "unhindered"

    def _set_voice(self, value):
        pass

    def _get_rate(self):
        return self._rate

    def _set_rate(self, value):
        self._rate = int(value)
        self._settings()

    def _get_volume(self):
        return self._volume

    def _set_volume(self, value):
        self._volume = int(value)
        self._settings()

    def terminate(self):
        try:
            self._send(b"QUIT\n")
            self.proc.wait(2)
        except Exception:
            self.proc.kill()
        self.player.close()
        super().terminate()

    # -- the voice program's side ------------------------------------------------------------------------------------
    def _current(self):
        return self.begun > self.dropped

    def _mark(self, index):
        self.player.feed(b"\0\0", onDone=lambda: synthIndexReached.notify(synth=self, index=index))

    def _listen(self):
        out, head = self.proc.stdout, {}
        while True:
            line = out.readline()
            if not line:
                return
            if line.startswith(b"705-AUDIO\0"):
                data = ESCAPED.sub(lambda m: bytes([m.group(1)[0] ^ 0x20]), line[10:-1])
                hz = int(head.get(b"sample_rate", self.rate_hz))
                if hz != self.rate_hz:
                    self.player.idle()
                    self.player.close()
                    self.rate_hz, self.player = hz, self._player(hz)
                if self._current():
                    self.player.feed(data)
            elif line.startswith(b"705-"):
                k, _, v = line[4:].strip().partition(b"=")
                head[k] = v
            elif line.startswith(b"701 "):
                self.begun += 1
            elif line.startswith(b"700-"):
                name = line[4:].strip()
                if self._current() and name.isdigit():
                    self._mark(int(name))
            elif line.startswith(b"702 ") or line.startswith(b"703 ") or line.startswith(b"704 "):
                if line.startswith(b"702 ") and self._current():
                    self.player.idle()
                    with self.lock:
                        self.busy = False
                        if self.waiting:
                            self._next()
                            continue
                    synthDoneSpeaking.notify(synth=self)
