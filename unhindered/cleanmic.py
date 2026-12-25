"""A noise-reduced copy of a microphone, for this app's voice commands and every other program (Teams ...).

A neural speech denoiser (sherpa-onnx, offline) takes the noise out; how much, the level below which the copy is
silent, and its loudness are settings that act at once. The sound system (PipeWire / PulseAudio) shows the copy as a
microphone of its own: a helper process plays the cleaned sound into an output nobody hears (a null sink), whose
monitor is offered as the microphone (about 40 ms; PipeWire's module-pipe-source was more than half a second late). The helper listens to the real microphone only while some program uses the copy. No sound is stored.

Measured on synthetic speech with a fan, hiss and typing added at about the speech's own loudness: the noise in the
pauses went from -24..-31 dB to -52..-72 dB. "strong" keeps the speech itself more whole than "light" (hiss louder
than the speech: words recognised 33% against 9%; untouched 39%) at about two to three times the work. Cleaning the
sound a second or third time took nothing more away (pauses -69 / -69 / -68 dB): what is left then is what the model
takes for speech (other voices, a television). The gate is for those.

Windows takes no microphone of our making without a driver: there the cleaned microphone is for this app itself (voice
commands, dictation), cleaned on its way in (InsideClean)."""
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

RATE = 16000                            # what both models work at
BLOCK = RATE // 50                      # 20 ms
MODELS = {"light": "gtcrn_simple.onnx", "strong": "dpdfnet2.onnx"}
LATE = {"light": 0, "strong": 488}       # samples a model's output lies later than its input (measured)
RANGE_DB = 96                           # the whole range of the sound worked with (16 bits)
ALL = RANGE_DB                          # "amount" at its end: nothing of the noise is left in
OFF_DB = -RANGE_DB                      # "gate" at its low end: never silent
DEFAULTS = {"quality": "strong", "amount": ALL, "gate": OFF_DB, "hold": 0.35, "gain": 0}
# hold: the copy stays open this many seconds after the last sound above the gate
CHECK_S = 1.0                           # how often the helper asks whether the copy is in use


SINK = "unhindered_noise_reduced_sink"  # (contains system.NS_SOURCE: that is how our modules are found again)
NAME = "Microphone noise reduced (unhindered)"


def models_dir():
    from .system import app_dir
    return app_dir() / "models" / "denoise"


def available():
    """Whether a noise-reduced copy can be made here: the model files, and a sound system that takes one."""
    import shutil
    from . import system
    return all((models_dir() / f).exists() for f in MODELS.values()) and (
        inside() or system.PLATFORM == "linux" and all(shutil.which(p) for p in ("pactl", "parec")))


def inside():
    """Whether the cleaned microphone is only for this app (no microphone for other programs can be made)."""
    from . import system
    return system.PLATFORM == "windows"


def settings(cfg):
    """The app settings mic_clean_* -> what Cleaner takes."""
    return {k: cfg.get("mic_clean_" + k, v) for k, v in DEFAULTS.items()}


def db(x):
    from .miclevels import loudness
    return loudness(x)


class Cleaner:
    """The cleaning itself: feed(samples at RATE) -> as many samples, a moment later in time. set() changes the
    settings while it runs."""

    def __init__(self, **values):
        import numpy as np
        self.v, self.engines = dict(DEFAULTS), {}
        self.dry = np.zeros(LATE[self.v["quality"]], np.float32)    # what went in and has not come out yet (the denoiser is a bit late)
        self.ready = np.zeros(0, np.float32)
        self.open_for, self.level = 0.0, 1.0    # seconds the gate still stays open; its loudness now, 0..1
        self.heard = -90.0                      # the cleaned sound's level before the gate, for the settings window
        self.set(**values)

    def set(self, **values):
        import numpy as np
        old = self.v.get("quality")
        self.v.update({k: v for k, v in values.items() if k in DEFAULTS})
        if self.v["quality"] not in MODELS:
            self.v["quality"] = DEFAULTS["quality"]
        if self.v["quality"] != old:            # (another model starts afresh: what the old one still held is dropped)
            self.dry, self.ready = np.zeros(LATE[self.v["quality"]], np.float32), np.zeros(0, np.float32)

    def _engine(self):
        q = self.v["quality"]
        if q not in self.engines:
            import sherpa_onnx
            cfg = sherpa_onnx.OnlineSpeechDenoiserConfig()
            (cfg.model.gtcrn if q == "light" else cfg.model.dpdfnet).model = str(models_dir() / MODELS[q])
            cfg.model.num_threads = 1
            self.engines = {q: sherpa_onnx.OnlineSpeechDenoiser(cfg)}
        return self.engines[q]

    def feed(self, x):
        import numpy as np
        x = np.asarray(x, np.float32)
        clean = np.asarray(self._engine()(x, RATE).samples, np.float32)
        self.dry = np.concatenate([self.dry, x])
        dry, self.dry = self.dry[:len(clean)], self.dry[len(clean):]
        if self.v["amount"] < ALL and len(dry) == len(clean):      # (some of the noise left in: sounds more natural)
            clean = clean + (dry - clean) * 10 ** (-self.v["amount"] / 20)
        self.ready = np.concatenate([self.ready, clean])
        if len(self.ready) < len(x):            # (the first moments: the denoiser has not given anything yet)
            self.ready = np.concatenate([np.zeros(len(x) - len(self.ready), np.float32), self.ready])
        out, self.ready = self.ready[:len(x)], self.ready[len(x):]
        self.heard = db(out)
        if self.v["gate"] <= OFF_DB or self.heard > self.v["gate"]:
            self.open_for = max(float(self.v["hold"]), len(x) / RATE)
        else:
            self.open_for = max(self.open_for - len(x) / RATE, 0.0)
        to = 1.0 if self.open_for > 0 else 0.0
        out = out * np.linspace(self.level, to, len(out), dtype=np.float32) * 10 ** (self.v["gain"] / 20)
        self.level = to
        return np.tanh(out * 0.9) / 0.9 if np.max(np.abs(out), initial=0) > 0.7 else out    # (loud: rounded, not cut)


def clean(x, values):
    """A whole recording cleaned with these settings (the settings window's before / after)."""
    import numpy as np
    c = Cleaner(**values)
    x = np.concatenate([np.asarray(x, np.float32), np.zeros(RATE // 4, np.float32)])
    return np.concatenate([c.feed(x[i:i + BLOCK]) for i in range(0, len(x) - BLOCK + 1, BLOCK)])


# -- the sound system ---------------------------------------------------------------------------------------------
def _pactl(*args):
    """-> (what it printed, None) or (None, what went wrong)."""
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=10,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)
    return (r.stdout, None) if r.returncode == 0 else (None, r.stderr.strip() or "pactl failed (%d)" % r.returncode)


def in_use(name):
    """Whether a program listens to this microphone now."""
    sources, _ = _pactl("list", "short", "sources")
    ids = [w[0] for w in (line.split("\t") for line in (sources or "").splitlines()) if w[1:2] == [name]]
    outs, _ = _pactl("list", "short", "source-outputs")
    return any(w[1:2] == ids[:1] for w in (line.split("\t") for line in (outs or "").splitlines()) if ids)


class CleanMic:
    """The copy while the app runs. start() / stop() take a moment: call them in a thread."""

    def __init__(self):
        self.proc, self.master, self.levels = None, None, (None, None)  # (levels: the real microphone's, the copy's)
        self.error = None
        self._lock = threading.Lock()

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, master, values):
        """Make the copy of a microphone (its name in the sound system; "" = the default one). -> None or an error."""
        from . import system
        with self._lock:
            self._stop()
            if not available():
                return "not available on this system"
            if not master:                      # (by name: the copy may become the default microphone itself)
                out, err = _pactl("get-default-source")
                if err:
                    return err
                master = out.strip()
            if master == system.NS_SOURCE or not master:
                return "there is no microphone to copy"
            for args in (("module-null-sink", "sink_name=" + SINK, "rate=48000", "channels=1", "channel_map=mono",
                          'sink_properties=device.description="Noise-reduced microphone: its input (unhindered)"'),
                         ("module-remap-source", "master=%s.monitor" % SINK, "source_name=" + system.NS_SOURCE,
                          "channels=1", "channel_map=mono", "remix=no",
                          'source_properties=device.description="%s"' % NAME)):
                _, err = _pactl("load-module", *args)
                if err:
                    self._stop()
                    return err
            cmd = system.self_command("--clean-mic") if system.FROZEN else [sys.executable, "-m",
                                                                             "unhindered.cleanmic"]
            try:
                self.proc = subprocess.Popen(cmd + [master], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, text=True,
                                             cwd=str(Path(__file__).resolve().parent.parent))
            except OSError as e:
                self._stop()
                return str(e)
            self.master, self.error = master, None
            threading.Thread(target=self._read, args=(self.proc,), name="clean microphone", daemon=True).start()
            self.set(values)
            return None

    def _read(self, proc):
        for line in proc.stdout:
            try:
                got = json.loads(line)
            except ValueError:
                continue
            self.levels = (got.get("in"), got.get("out"))
            self.error = got.get("error") or None

    def set(self, values):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.stdin.write(json.dumps(values) + "\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def _stop(self):
        from . import system
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.stdin.close()              # (it ends by itself)
                proc.wait(2)
            except (OSError, subprocess.SubprocessError):
                proc.kill()
        self.master, self.levels = None, (None, None)
        return system.noise_mic_remove()

    def stop(self):
        with self._lock:
            return self._stop()


class InsideClean:
    """The cleaned microphone where only this app can use it: nothing is made in the sound system; open() gives the
    real microphone's sound, cleaned. Same use as CleanMic."""

    def __init__(self):
        self.running, self.master, self.levels, self.error = False, None, (None, None), None
        self.values, self.streams = dict(DEFAULTS), []

    def start(self, master, values):
        if not available():
            return "not available on this system"
        self.running, self.master, self.values = True, master, dict(values)
        return None

    def set(self, values):
        self.values = dict(values)

    def stop(self):
        self.running, self.master, self.levels = False, None, (None, None)

    def open(self, blocksize, take):
        """The cleaned sound of the real microphone in blocks to take(); -> the stream (stop() and close() it)."""
        if not self.running:
            raise OSError("the noise-reduced microphone is switched off")
        return _InsideStream(self, blocksize, take)


class _InsideStream:
    def __init__(self, owner, blocksize, take):
        import numpy as np
        from .voice import open_microphone
        self.owner, self.size, self.take, self.sound = owner, blocksize or BLOCK, take, queue.Queue(maxsize=200)
        self.cleaner, self.rest = Cleaner(**owner.values), np.zeros(0, np.float32)
        self.cleaner._engine()                  # (loaded before the microphone opens)
        self.real = open_microphone(owner.master or None, BLOCK, self._in)
        self.thread = threading.Thread(target=self._run, name="clean microphone", daemon=True)
        self.thread.start()

    def _in(self, x):
        try:
            self.sound.put_nowait(x)
        except queue.Full:                      # (read too slowly: this moment is lost, not delayed)
            pass

    def _run(self):
        import numpy as np
        values = self.owner.values
        while (x := self.sound.get()) is not None:
            if self.owner.values is not values:
                values = self.owner.values
                self.cleaner.set(**values)
            out = self.cleaner.feed(x)
            self.owner.levels = (db(x), self.cleaner.heard)
            self.rest = np.concatenate([self.rest, out.astype(np.float32)])
            while len(self.rest) >= self.size:
                self.take(self.rest[:self.size].copy())
                self.rest = self.rest[self.size:]

    def stop(self):
        self.real.stop()
        self.sound.put(None)
        self.thread.join(2)

    def close(self):
        self.real.close()


CLEAN = InsideClean() if inside() else CleanMic()       # (one copy at a time)


# -- the helper process -------------------------------------------------------------------------------------------
def record(device, seconds, rate=RATE):
    """A few seconds of a microphone, in memory (the settings window's try-out)."""
    import numpy as np
    if inside():
        got, enough = [], threading.Event()
        from .voice import open_microphone
        stream = open_microphone(device or None, BLOCK, lambda x: (got.append(x), len(got) * BLOCK >= seconds * RATE
                                                                   and enough.set()))
        enough.wait(seconds + 3)
        stream.stop()
        stream.close()
        return np.concatenate(got) if got else np.zeros(0, np.float32)
    n = int(seconds * rate) * 2
    p = subprocess.Popen(parec(device), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        return np.frombuffer(p.stdout.read(n), np.int16) / 32768.0
    finally:
        p.terminate()
        p.wait()


def play(x, rate=RATE):
    """Samples through the loudspeaker; returns the player (terminate() stops it)."""
    import numpy as np
    if inside():
        return _Player(x, rate)
    p = subprocess.Popen(["pacat", "--playback", "--format=s16le", "--rate=%d" % rate, "--channels=1",
                          "--client-name=Unhindered"], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def write():
        try:
            p.stdin.write((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
            p.stdin.close()
        except (OSError, ValueError):
            pass
    threading.Thread(target=write, daemon=True).start()
    return p


class _Player:
    """Samples through the default loudspeaker (used like the player program on Linux: poll(), terminate())."""

    def __init__(self, x, rate):
        import numpy as np
        import sounddevice as sd
        self.x, self.at = np.clip(np.asarray(x, np.float32), -1, 1), 0
        self.stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", callback=self._next)
        self.stream.start()

    def _next(self, out, frames, _time, _status):
        import sounddevice as sd
        part = self.x[self.at:self.at + frames]
        out[:len(part), 0], out[len(part):] = part, 0
        self.at += frames
        if self.at >= len(self.x):
            raise sd.CallbackStop

    def poll(self):
        return None if self.stream.active else 0

    def terminate(self):
        self.stream.abort()
        self.stream.close()


def parec(device):
    return ["parec", "--format=s16le", "--rate=%d" % RATE, "--channels=1", "--latency-msec=20",
            "--client-name=Unhindered"] + (["--device=" + device] if device else [])


def main(argv=None):
    """unhindered.cleanmic <microphone>: settings come in as JSON lines, levels go out as JSON lines; ends when
    its input is closed (also when the app is gone)."""
    from . import netguard
    from .system import NS_SOURCE
    netguard.install_child()
    import fcntl
    import numpy as np
    device = (argv or sys.argv[1:])[0]
    cleaner, news, ended = Cleaner(), {}, threading.Event()

    def listen():
        for line in sys.stdin:
            try:
                news.update(json.loads(line))
            except ValueError:
                pass
        ended.set()
    threading.Thread(target=listen, daemon=True).start()

    def tell(**what):
        try:
            print(json.dumps(what), flush=True)
        except OSError:
            ended.set()
    while not ended.is_set():
        if not in_use(NS_SOURCE):           # nobody listens to the copy: the real microphone stays closed
            ended.wait(CHECK_S)
            continue
        if news:
            cleaner.set(**dict(news))
            news.clear()
        cleaner._engine()                   # (loaded before the microphone opens: else all of it comes late)
        source = subprocess.Popen(parec(device), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        copy = subprocess.Popen(["pacat", "--playback", "--device=" + SINK, "--format=s16le", "--rate=%d" % RATE,
                                 "--channels=1", "--latency-msec=40", "--process-time-msec=10",
                                 "--client-name=Unhindered"], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        fd = copy.stdin.fileno()
        os.set_blocking(fd, False)
        try:
            fcntl.fcntl(fd, 1031, 4096)     # F_SETPIPE_SZ: at most 0.13 s waits in the pipe (normally 2 s)
        except OSError:
            pass
        used = [True]

        def watch():
            while used[0] and not ended.wait(CHECK_S):
                used[0] = in_use(NS_SOURCE)
            source.terminate()
        threading.Thread(target=watch, daemon=True).start()
        k = 0
        while used[0] and not ended.is_set():
            data = source.stdout.read(BLOCK * 2)
            if len(data) < BLOCK * 2:
                if used[0] and not ended.is_set():
                    tell(error="the microphone gives no sound")
                    ended.wait(2)
                break
            if news:
                cleaner.set(**dict(news))
                news.clear()
            x = np.frombuffer(data, np.int16) / 32768.0
            out = cleaner.feed(x)
            try:
                os.write(fd, (np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes())
            except (BlockingIOError, BrokenPipeError):      # (full: read too slowly; this moment is lost, not delayed)
                pass
            k += 1
            if k % 3 == 0:
                tell(**{"in": round(db(x), 1), "out": round(cleaner.heard, 1)})
        used[0] = False
        for p in (source, copy):
            p.terminate()
            p.wait()


if __name__ == "__main__":
    main()
