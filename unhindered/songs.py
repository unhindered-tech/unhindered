"""The song game without its window: a few old songs (all in the public domain, arranged here), when which gesture is
asked, the sound (made from the notes: no sound files) and the score.

A gesture takes a moment to make and to be seen, far slower than a finger on a string, so the gestures are not the
notes: each one stands for a phrase. Done in time, the melody goes on; missed, the melody falls silent until the next one
while the accompaniment plays on. How late the gestures come in is measured while playing and taken off (LAG)."""
import random
import statistics

import numpy as np

RATE = 44100
LEAD_IN_S = 4.0                 # before the first note: four ticks, the first gestures already on their way
WINDOW_S = 0.38                 # a gesture this much too early or late still counts ...
PERFECT_S = 0.14                # ... and within this it is perfect
LAG_S, LAG_MAX_S = 0.12, 0.6    # how late a gesture is seen after it was meant: assumed at first, then measured
SPAN = {"slow": 2.6, "normal": 1.8, "fast": 1.15}      # at least this many seconds between two gestures
SEMI = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_ODE = "E E F G G F E D C C D E "
_JB = "E E E:2 E E E:2 E G C:1.5 D:.5 E:4 F F F:1.5 F:.5 F E E E:.5 E:.5 "
_MK = ("A3:.5 B3:.5 C:.5 D:.5 E:.5 C:.5 E:1 D#:.5 B3:.5 D#:1 D:.5 A#3:.5 D:1 "
       "A3:.5 B3:.5 C:.5 D:.5 E:.5 C:.5 E:.5 A:.5 G:.5 E:.5 C:.5 E:.5 G:2 ")
_FJ = "C D E C C D E C E F G:2 E F G:2 G:.5 A:.5 G:.5 F:.5 E C G:.5 A:.5 G:.5 F:.5 E C C G3 C:2 C G3 C:2 "
_TW = "C C G G A A G:2 F F E E D D C:2 "
# name -> parts [(beats a minute, octaves up, notes "name:beats", a chord per two beats)]
SONGS = {
    "ode": [(116, 0, _ODE + "E:1.5 D:.5 D:2 " + _ODE + "D:1.5 C:.5 C:2 " + "D D E C D E:.5 F:.5 E C D E:.5 F:.5 E D C D G3:2 "
             + _ODE + "D:1.5 C:.5 C:2", "C C G G C C G G C C G G C C G C G C G C G E D G C C G G C C G C")],
    "jingle": [(152, 0, _JB + "E D D E D:2 G:2 " + _JB + "G G F D C:4", "C C C C C C C C F F C C D D G G "
                "C C C C C C C C F F C C G G C C")] * 2,
    "king": [(bpm, up, _MK, "Am Am E E Am Am C C") for bpm, up in ((96, 0), (108, 0), (122, 1), (138, 0), (156, 1), (176, 1))]
            + [(176, 1, "A3:.5 E:.5 A:1 A3:.5 E:.5 A:1 A3:2 A:2", "Am Am Am Am")],
    "jacques": [(112, 0, _FJ, "C C C C C C C C C C C C G C G C"), (120, 1, _FJ, "C C C C C C C C C C C C G C G C"),
                (128, 0, _FJ, "C C C C C C C C C C C C G C G C")],
    "twinkle": [(104, 0, _TW + "G G F F E E D:2 G G F F E E D:2 " + _TW, "C C F C F C G C C F C G C F C G C C F C F C G C")] * 2,
}
SONG_NAMES = {"ode": "Ode to Joy (Beethoven)", "jingle": "Jingle Bells", "king": "In the Hall of the Mountain King (Grieg; "
              "it speeds up)", "jacques": "Frère Jacques", "twinkle": "Twinkle, Twinkle, Little Star"}
PACE_NAMES = {"slow": "slow: a gesture every 3 seconds or so", "normal": "normal: about every 2 seconds",
              "fast": "fast: more than one every 2 seconds"}


def pitch(name):
    """"C" / "D#" / "G3" -> frequency (octave 4 when none is named)."""
    octave = int(name[-1]) if name[-1].isdigit() else 4
    name = name.rstrip("0123456789")
    return 440.0 * 2 ** ((SEMI[name[0]] + name.count("#") - 9) / 12 + octave - 4)


def notes(song):
    """-> (melody [(time, seconds, frequency)], chords [(time, seconds, [frequencies])], beats [time], its length in
    seconds); times from the first note."""
    melody, chords, beats, t0 = [], [], [], 0.0
    for bpm, up, tune, harmony in SONGS[song]:
        beat, at = 60.0 / bpm, 0.0
        for n in tune.split():
            name, _, length = n.partition(":")
            length = float(length or 1)
            melody.append((t0 + at * beat, length * beat, pitch(name) * 2 ** up))
            at += length
        for k, c in enumerate(harmony.split()):
            root = pitch(c.rstrip("m") + "3")
            chords.append((t0 + 2 * k * beat, 2 * beat, [root / 2, root, root * 2 ** ((3 if c.endswith("m") else 4) / 12),
                                                        root * 2 ** (7 / 12)]))
        beats += [t0 + k * beat for k in range(round(at))]
        t0 += at * beat
    return melody, chords, beats, t0


def chart(song, lanes, pace="normal", seed=0):
    """When which gesture is asked: [(time from the first note, lane)]. On a beat where a note starts, at least
    SPAN[pace] apart, never the same lane twice in a row (it would have to be let go in between)."""
    melody, _, beats, _ = notes(song)
    starts = [t for t, _, _ in melody]
    rng = random.Random("%s %s %d %d" % (song, pace, lanes, seed))
    out, last, lane = [], -99.0, None
    for t in beats:
        if t - last < SPAN[pace] - 1e-6 or min(abs(t - s) for s in starts) > 1e-3:
            continue
        lane = rng.choice([k for k in range(lanes) if k != lane or lanes == 1])
        out.append((t, lane))
        last = t
    return out


def _tone(freq, secs, soft=False):
    """A plucked tone: a few harmonics that die away, the high ones first."""
    n = int(RATE * (secs + 0.12))
    t = np.arange(n, dtype=np.float32) / RATE
    out = np.zeros(n, np.float32)
    for k, a in ((1, 1.0), (2, 0.5), (3, 0.28), (4, 0.12)) if not soft else ((1, 1.0), (2, 0.2)):
        out += a * np.sin(2 * np.pi * freq * k * t) * np.exp(-t * (1.6 + 1.3 * k))
    out *= np.minimum(t / 0.006, 1.0) * np.minimum((n / RATE - t) / 0.08, 1.0)
    return out


def render(song):
    """The sound as two tracks as long as each other, the lead-in included: (melody, accompaniment)."""
    melody, chords, beats, length = notes(song)
    total = int(RATE * (LEAD_IN_S + length + 1.5))
    lead, back = np.zeros(total, np.float32), np.zeros(total, np.float32)

    def put(track, t, sound, gain):
        i = int(RATE * (LEAD_IN_S + t))
        part = track[i:i + len(sound)]
        part += gain * sound[:len(part)]
    for t, secs, f in melody:
        put(lead, t, _tone(f, secs), 0.24)
    for t, secs, fs in chords:
        for f in fs:
            put(back, t, _tone(f, secs, soft=True), 0.075)
    rng = np.random.default_rng(1)
    n = int(RATE * 0.05)
    tick = (rng.standard_normal(n) * np.exp(-np.arange(n) / (RATE * 0.008))).astype(np.float32)
    first = beats[1] - beats[0]
    for t in beats:
        put(back, t, tick, 0.035)
    for k in range(4, 0, -1):                       # four ticks before the first note
        put(back, -k * first, tick, 0.12)
    return lead, back


class Play:
    """One round: which gestures were asked, which came. Times are from the first note (negative: the lead-in)."""

    def __init__(self, cues):
        self.cues = [dict(t=t, lane=lane, state="") for t, lane in cues]    # state "", "perfect", "good", "missed"
        self.score, self.streak, self.best = 0, 0, 0
        self.lags, self.late = {}, {}           # per lane: a voice command comes in later than a raised eyebrow

    def lag(self, lane):
        return self.lags.get(lane, LAG_S)

    def press(self, lane, now):
        """A gesture came on: the nearest open cue of its lane within the window counts. -> that cue or None."""
        near = [c for c in self.cues if not c["state"] and c["lane"] == lane
                and abs(now - self.lag(lane) - c["t"]) <= WINDOW_S]
        if not near:
            return None
        cue = min(near, key=lambda c: abs(now - self.lag(lane) - c["t"]))
        off = now - self.lag(lane) - cue["t"]
        cue["state"] = "perfect" if abs(off) <= PERFECT_S else "good"
        self.streak += 1
        self.best = max(self.best, self.streak)
        self.score += (100 if cue["state"] == "perfect" else 60) * self.times()
        late = self.late[lane] = (self.late.get(lane, []) + [now - cue["t"]])[-6:]
        if len(late) >= 2:
            self.lags[lane] = min(max(statistics.median(late), 0.0), LAG_MAX_S)
        return cue

    def times(self):
        """What a hit counts: x2 from 5 in a row, x3 from 10, x4 from 15."""
        return min(1 + self.streak // 5, 4)

    def tick(self, now):
        """-> the cues missed just now."""
        out = [c for c in self.cues if not c["state"] and now - self.lag(c["lane"]) - c["t"] > WINDOW_S]
        for c in out:
            c["state"] = "missed"
            self.streak = 0
        return out

    def heard(self, now):
        """Whether the melody sounds: until the first cue, and unless the latest cue that has come by was missed."""
        last = None
        for c in self.cues:
            if c["t"] > now:
                break
            last = c
        return last is None or last["state"] != "missed"

    def share(self):
        return sum(c["state"] in ("perfect", "good") for c in self.cues) / max(len(self.cues), 1)

    def stars(self):
        """0 to 5."""
        return int(self.share() * 5 + 0.25)


def open_stream(callback):
    """The sound device (replaced in checks)."""
    import sounddevice as sd
    s = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", callback=callback)
    s.start()
    return s


class Player:
    """Plays the two tracks; loud() switches the melody. time() = what is heard now, seconds from the first note.
    Without a sound device the clock runs all the same."""

    def __init__(self, song, clock=None):
        import time
        self.clock = clock or time.monotonic
        self.lead, self.back = render(song)
        self.gain, self.want, self.pos = 1.0, 1.0, 0
        self.stream, self.latency, self.mark, self.error = None, 0.0, None, None

    def start(self):
        self.mark = (self.clock(), 0)
        try:
            self.stream = open_stream(self._fill)
            self.latency = float(getattr(self.stream, "latency", 0.0) or 0.0)
        except Exception as e:                      # (no sound: the game still runs)
            self.stream, self.error = None, str(e)

    def loud(self, on):
        self.want = 1.0 if on else 0.0

    def _fill(self, out, frames, _time, _status):
        a, b = self.pos, self.pos + frames
        lead, back = self.lead[a:b], self.back[a:b]
        step = frames / (RATE * 0.02)               # (faded in 20 ms: no click)
        to = min(self.gain + step, self.want) if self.want > self.gain else max(self.gain - step, self.want)
        ramp = np.linspace(self.gain, to, frames, dtype=np.float32)
        self.gain = to
        out[:] = 0
        out[:len(back), 0] = np.tanh(back + lead * ramp[:len(lead)])
        self.pos, self.mark = b, (self.clock(), a)

    def time(self):
        if self.mark is None:
            return -LEAD_IN_S
        at, pos = self.mark
        return pos / RATE + (self.clock() - at) - self.latency - LEAD_IN_S

    def over(self):
        return self.time() > len(self.back) / RATE - LEAD_IN_S

    def stop(self):
        s, self.stream = self.stream, None
        if s is not None:
            s.stop()
            s.close()
