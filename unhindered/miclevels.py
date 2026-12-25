"""How loud a microphone is right now, for choosing one (the microphone dialog). Only the loudness of the last moment
is worked out; the sound itself stays in memory for a tenth of a second and goes nowhere.

The sound system's microphones (PipeWire / PulseAudio) are each read by a small program of its own (parec), so all of
them can be open side by side; elsewhere through PortAudio (voice.open_microphone)."""
import math
import subprocess
import threading
from collections import deque

RATE = 16000
BLOCK = RATE // 10                      # samples per loudness value (0.1 s)
QUIET_DB = -90.0
HEARS_DB = 12.0                         # this much louder than its own background = it hears you
LOUD_DB = -55.0                         # ... and at least this loud


def loudness(x):
    """Samples (-1..1) -> dB."""
    import numpy as np
    rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0
    return max(20 * math.log10(rms), QUIET_DB) if rms > 0 else QUIET_DB


class Meter:
    """One microphone's loudness while it is open. device: as in the setting voice_device ("" = the default,
    "pulse:<source>", or a PortAudio name)."""

    def __init__(self, device, pulse=True):
        self.level, self.error, self.closed = None, None, False
        self.recent = deque(maxlen=60)          # the last 6 s: its background is the quiet end of these
        self._proc = self._stream = None
        self.device, self.pulse = device, pulse
        threading.Thread(target=self._run, name="microphone level", daemon=True).start()

    def _run(self):
        try:
            if self.pulse:
                self._read_pulse()
            else:
                from .voice import open_microphone
                self._stream = open_microphone(self.device or None, BLOCK, self._take)
                if self.closed:
                    self._end_stream()
        except Exception as e:                  # (one that cannot be opened: said beside it)
            self.error = str(e)

    def _read_pulse(self):
        import numpy as np
        cmd = ["parec", "--format=s16le", "--rate=%d" % RATE, "--channels=1", "--latency-msec=50",
               "--client-name=Unhindered"]
        if self.device:
            cmd.append("--device=" + self.device[len("pulse:"):])
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if self.closed:
            self._proc.terminate()
        while True:
            data = self._proc.stdout.read(BLOCK * 2)
            if not data:
                break
            self._take(np.frombuffer(data[:len(data) // 2 * 2], np.int16) / 32768.0)
        self._proc.wait()
        if not self.closed:
            self.error = "it gives no sound"

    def _take(self, x):
        self.level = loudness(x)
        self.recent.append(self.level)

    def hears(self):
        """Whether it picks something up now: clearly louder than its own background."""
        if self.level is None or len(self.recent) < 5:
            return False
        floor = sorted(self.recent)[len(self.recent) // 5]
        return self.level > max(floor + HEARS_DB, LOUD_DB)

    def close(self):
        self.closed = True
        if self._proc is not None:
            self._proc.terminate()
        self._end_stream()

    def _end_stream(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
