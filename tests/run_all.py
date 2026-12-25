"""Checks that need no camera, microphone or user data: `.venv/bin/python -m tests.run_all` (from the project folder).

Each check runs the real code (engine, gestures, voice, pads, languages) with fakes for the virtual mouse and the
screen and with throwaway settings in a temporary folder (never ~/.config). Nothing is clicked or typed for real.
Kept in the repository so the checks survive outside any temporary working folder.
"""
import json
import re
import math
import struct
import subprocess
import os
import shutil
import sys
import tempfile
import time
import types
import traceback
from pathlib import Path

if __name__ == "__main__":                                  # Windows from source: under Unhindered's own interpreter,
    from unhindered.ownpython import relaunch               # the one the firewall rule names (ownpython.py)
    relaunch("tests.run_all", sys.argv[1:])

TMP = Path(tempfile.mkdtemp(prefix="unhindered-tests-"))
__import__("atexit").register(shutil.rmtree, TMP, True)     # (also when a check fails)
os.environ["QT_QPA_PLATFORM"] = "offscreen"              # no check ever opens a window on the person's desktop
os.environ["XDG_CONFIG_HOME"] = str(TMP / "config")       # before anything reads the config folder
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
os.environ["XDG_CACHE_HOME"] = str(TMP / "cache")
os.environ["APPDATA"] = str(TMP / "config")              # the same on Windows (system.config_dir) ...
os.environ["LOCALAPPDATA"] = str(TMP / "data")           # ... data and log
os.environ["UNHINDERED_RUN_KEY"] = r"Software\UnhinderedTests\Run"     # ... and the login programs (Windows)
os.environ["UNHINDERED_RUNTIME_DIR"] = str(TMP / "run")  # ... and the running app's pid / state files
(TMP / "run").mkdir()
if sys.platform == "darwin":
    os.environ["HOME"] = str(TMP / "home")              # macOS: folders under the home folder
if sys.platform == "win32" and "QT_QPA_FONTDIR" not in os.environ:     # Qt's offscreen screen on Windows finds no
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")   # fonts by itself
                                                        # (text drawn for the OCR checks came out blank)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unhindered.system import config_dir  # noqa: E402   (reads the folders set above; loads no settings)
CONFIG = config_dir()
CONFIG.mkdir(parents=True)
assert TMP in CONFIG.parents, CONFIG                    # never the real settings
(CONFIG / "calibration.toml").write_text(
    "centre_yaw = 0.0\ncentre_pitch = 0.0\nleft = -15.0\nright = 15.0\nup = 8.0\ndown = -8.0\n")

import numpy as np  # noqa: E402

from unhindered import config, outputs  # noqa: E402
import unhindered.engine as he  # noqa: E402
import unhindered.tracker as htr  # noqa: E402
from unhindered.bindings import FAMILIES, binding  # noqa: E402

N = [0]                                         # the current frame number (the fakes read it)
FRAME_S = [1 / 30]                              # time per fake camera frame
EVENTS = []                                     # (frame, code, down) of buttons and keys
WHEELS = []                                     # (frame, hi-res units, sideways) of the wheels
NAMES = ['_neutral', 'browDownLeft', 'browDownRight', 'browInnerUp', 'eyeBlinkLeft', 'eyeBlinkRight', 'mouthLeft',
         'mouthPucker', 'mouthRight', 'mouthSmileLeft', 'mouthSmileRight', 'mouthUpperUpLeft', 'mouthUpperUpRight',
         'browOuterUpLeft', 'browOuterUpRight', 'mouthShrugLower', 'mouthRollLower', 'mouthRollUpper',
         'eyeLookDownLeft', 'eyeLookDownRight', 'eyeLookInLeft', 'eyeLookInRight', 'eyeLookOutLeft', 'eyeLookOutRight',
         'eyeLookUpLeft', 'eyeLookUpRight']


class FakeMouse:
    def __init__(self, *a): pass
    def move(self, *a): pass
    def button(self, down, code=0x110): EVENTS.append((N[0], code, down))
    def wheel(self, hi, notches, horizontal=False): WHEELS.append((N[0], hi, bool(horizontal)))
    def close(self): pass


class FakeScreen:
    w, h = 1920, 1080
    def pointer(self): return (960, 540)
    def warp(self, *a): pass


REAL_SCREEN = outputs.Screen      # (check_wayland_pointer uses the real one, with a fake device)
outputs.VirtualMouse, outputs.Screen = FakeMouse, FakeScreen
from unhindered import gamepad as _gamepad  # noqa: E402
REAL_GAMEPAD = _gamepad.VirtualGamepad
PAD_EVENTS = []                                  # (frame, part or stick, value) sent to the virtual controller


class FakeGamepad:
    """Takes the place of the virtual game controller (never a real uinput device in checks)."""
    def __init__(self, *a, **k):
        self.held, self.head = set(), {}

    def set(self, part, down):
        (self.held.add if down else self.held.discard)(part)
        PAD_EVENTS.append((N[0], part, bool(down)))

    def stick(self, side, x, y):
        self.head[side] = (x, y)
        PAD_EVENTS.append((N[0], side, (x, y)))

    def release(self):
        self.held.clear()

    def close(self):
        pass


_gamepad.VirtualGamepad = FakeGamepad
from unhindered import launch as _launch  # noqa: E402
STARTED = []                                     # programs the app asked to start (never really started in checks)
REAL_OUTSIDE = _launch._outside
_launch._outside = lambda argv: STARTED.append(list(argv))
if sys.platform == "win32":
    from unhindered.platforms import winshell as _winshell
    _winshell.start_app = lambda app_id: STARTED.append(["gtk-launch", app_id.removesuffix(".desktop")])
    _winshell.run = lambda command: STARTED.append(command.split())


class as_linux:
    """with as_linux(module, ...): the Linux code of these modules (and of system.py), on any system."""

    def __init__(self, *modules):
        from unhindered import system
        self.modules = (system,) + modules

    def __enter__(self):
        self.was = [m.PLATFORM for m in self.modules]
        for m in self.modules:
            m.PLATFORM = "linux"

    def __exit__(self, *_):
        for m, p in zip(self.modules, self.was):
            m.PLATFORM = p


def on_linux(*names):
    """A check of the Linux code of these modules, run on any system."""
    def wrap(check):
        def run():
            import importlib
            with as_linux(*(importlib.import_module("unhindered." + n) for n in names)):
                check()
        run.__name__, run.__doc__ = check.__name__, check.__doc__
        return run
    return wrap


class FakeTracker:
    """Head pose and face blendshapes from a script: script(frame) -> (yaw, pitch, {blendshape: score})."""
    eye_v = None
    mouth = 0.0
    landmarks = None
    frame = np.zeros((48, 64, 3), np.uint8)

    def __init__(self, script):
        self.script = script

    def read(self):
        time.sleep(FRAME_S[0])
        got = self.script(N[0])
        if got is None:                         # no face in this frame
            self.blendshapes = None
            return None
        yaw, pitch, faces = got
        self.blendshapes = [types.SimpleNamespace(category_name=k, score=faces.get(k, 0.0)) for k in NAMES]
        return htr.Pose(yaw, pitch, 0.0, 0.0, 0.0, 50.0)


# a pad opened by raising the eyebrows twice: it opens once no third raise can follow (a short pause keeps the scripts
# below short)
SOON = dict(repeat_timing=json.dumps({"Brows_Up": {"pause": 0.4}}))


def engine(bindings, script, mode="screen", virtual=False, **cfg_over):
    """An engine on the scripted face. virtual: its clock moves exactly one frame per frame (FRAME_S), so the
    result does not depend on how busy the computer is; the mouse output thread keeps real time."""
    EVENTS.clear()
    cfg = config.load_config()
    cfg.update(mode=mode, click_log=False, eye_compensate=False, face_compensate=False, bindings=bindings, **cfg_over)
    cal = config.load_calibration()
    e = he.Engine(cfg, cal, FakeTracker(script), mouse=outputs.MouseOutput(cfg, cal), models=ROOT / "models")
    if virtual:
        start = time.monotonic()
        e.clock = lambda: start + N[0] * FRAME_S[0]
        e.t_prev = e.clock()
    return e


def run(e, frames, each=None):
    for n in range(1, frames + 1):
        N[0] = n
        e.step()
        if each:
            each(n, e)
    time.sleep(0.15)                            # let the output thread finish presses
    e.close()


class Skip(Exception):
    """A check that cannot run on this system (the reason is printed)."""


def needs_lock():
    """Checks that start MediaPipe for real need the network lock: skipped where there is none yet."""
    from unhindered import netguard
    if not netguard.available():
        raise Skip("needs the network lock (Linux only so far)")


def kb_fxy(label):
    """Where the head points (fx, fy: -1..1, + = right / up) for the middle of the built-in Keyboard's cell with
    this label (from its layout: rows, columns, spans)."""
    from unhindered import pads
    kb = pads.BUILTIN["Keyboard"]
    i = next(k for k, c in enumerate(kb["cells"]) if c["label"] == label)
    r, c, rs, cs = pads.layout(kb)[0][i]
    return (c + cs / 2) / kb["cols"] * 2 - 1, 1 - (r + rs / 2) / kb["rows"] * 2


def kb_index(label):
    from unhindered import pads
    return next(k for k, c in enumerate(pads.BUILTIN["Keyboard"]["cells"]) if c["label"] == label)


def kb_at(label):
    """Head angles (yaw, pitch) for that cell with the checks' calibration (15 / 8 degrees to the edges)."""
    fx, fy = kb_fxy(label)
    return fx * 15, fy * 8


# --- the checks --------------------------------------------------------------------------------------------
def check_pad():
    """Keyboard pad: eyebrows twice opens it, left wink at abc types a, held types A, eyebrows twice closes."""
    from unhindered.keynames import CODES
    def script(n):
        faces = {}
        if 20 <= n < 26 or 33 <= n < 39 or 220 <= n < 226 or 233 <= n < 239:
            faces["browInnerUp"] = 0.8
        if 60 <= n < 75 or 110 <= n < 160:
            faces["eyeBlinkLeft"] = 0.9
        return (*kb_at("abc"), faces)
    opened = []
    run(engine([binding("Brows_Up_x2", "pad", "Keyboard")], script, smoothing_off=True, **SOON), 270,
        lambda n, e: opened.append(e.pad is not None))
    typed = [c for f, c, d in EVENTS if d and c != CODES["shift"]]
    shifted = any(c == CODES["shift"] and d for f, c, d in EVENTS)
    assert opened[55] and not opened[-1], "pad open %s / closed at the end %s" % (opened[55], not opened[-1])
    assert typed == [CODES["a"], CODES["a"]] and shifted, "typed %s, shift %s" % (typed, shifted)


def check_pad_quick():
    """Keyboard pad, quick winks: a 0.17 s wink types a (typed within 0.15 s of opening the eye); a wink with one
    misread frame in the middle types one a, not two."""
    from unhindered.keynames import CODES
    def script(n):
        faces = {}
        if 20 <= n < 26 or 33 <= n < 39:
            faces["browInnerUp"] = 0.8
        if 70 <= n < 75 or (110 <= n < 125 and n != 117):
            faces["eyeBlinkLeft"] = 0.9
        return (*kb_at("abc"), faces)            # head at the abc cell
    run(engine([binding("Brows_Up_x2", "pad", "Keyboard")], script, smoothing_off=True, **SOON), 160)
    typed = [(f, c) for f, c, d in EVENTS if d and c != CODES["shift"]]
    assert [c for f, c in typed] == [CODES["a"], CODES["a"]], typed
    assert typed[0][0] - 75 <= 4, "a typed %d frames after the wink ended" % (typed[0][0] - 75)


def check_presses():
    """Press keys every 100 ms while a kiss is held; a left click once."""
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.8} if 30 <= n < 60 else {})
    run(engine([binding("Kiss", "press_keys", "e", repeat=100)], kiss, mode="joystick"), 90)
    downs = [f for f, c, d in EVENTS if d]
    assert 8 <= len(downs) <= 14, "%d presses in ~1 s at 100 ms" % len(downs)
    run(engine([binding("Kiss", "left_tap")], kiss, mode="joystick"), 90)
    assert [d for f, c, d in EVENTS] == [True, False], EVENTS


def check_voice_engine():
    """Voice triggers: 'Say:klik' gives a short click; a held hum keeps the right button down; 'stop'/'start'
    switch tracking off and on, also while it is off."""
    class FakeVoice:
        def events(self):
            return {30: ["Say:klik"], 60: ["Say:hum"], 120: ["Say:stop"], 150: ["Say:start"]}.get(N[0], [])

        def held(self):
            return "Say:hum" if 60 <= N[0] < 100 else None
    e = engine([binding("Say:klik", "left_tap"), binding("Say:hum", "right_click"), binding("Say:stop", "tracking_off"),
                binding("Say:start", "tracking_on")], lambda n: (0.0, 0.0, {}), mode="joystick")
    e.voice = FakeVoice()
    states = []
    run(e, 170, lambda n, e: states.append(e.on))
    right = [(f, d) for f, c, d in EVENTS if c == 0x111]
    assert right and right[0][0] == 60 and 100 <= right[1][0] <= 106, "right button %s" % right
    assert states[118] and not states[130] and states[160], "tracking %s/%s/%s" % (states[118], states[130], states[160])


def check_voice_counted():
    """Voice commands counted in a row: with "clack" and "clack twice" bound, two clacks are the double and
    one clack is the single, once the series is over; with only the plain command bound it acts at once, as before;
    only "twice" bound: four clacks are nothing, one clack is nothing. A tongue clack (60-70 ms) ends after
    CLICK_END_S of quiet, so two quick clacks stay two sounds (with END_S they became one that matched nothing);
    a word with a short pause inside stays one sound."""
    from unhindered import voice
    gap = he.VOICE_GAP_S

    def vc(e, heard, now):
        return e._moment_counts(heard, now, gap, e.voice_series)
    e = engine([binding("Say:clack", "left_tap"), binding("Say:clack_x2", "right_tap")], lambda n: (0.0, 0.0, {}))
    assert vc(e, ["Say:clack"], 0.0) == []                    # (a second one may follow)
    assert vc(e, ["Say:clack"], 0.4) == []                    # (a third may)
    assert vc(e, [], 0.4 + gap + 0.1) == ["Say:clack_x2"]     # twice: when no third came
    assert vc(e, ["Say:clack"], 5.0) == []
    assert vc(e, [], 5.0 + gap / 2) == []
    assert vc(e, [], 5.0 + gap + 0.05) == ["Say:clack"]       # once: when no second came
    e.close()
    e = engine([binding("Say:clack", "left_tap")], lambda n: (0.0, 0.0, {}))
    assert vc(e, ["Say:clack"], 0.0) == ["Say:clack"]        # only the plain one bound: no waiting
    e.close()
    e = engine([binding("Say:clack_x2", "right_tap")], lambda n: (0.0, 0.0, {}))
    got = [x for t in (0.0, 0.3, 0.6, 0.9) for x in vc(e, ["Say:clack"], t)]
    assert got == [] and vc(e, [], 0.9 + gap + 0.1) == [], got     # (four times is not twice)
    assert vc(e, ["Say:clack"], 9.0) == [] and vc(e, [], 9.0 + gap + 0.1) == []
    e.close()
    # "once" and "3 times" bound: twice is neither; the count shows meanwhile
    e = engine([binding("Say:clack", "pad", "Say"), binding("Say:clack_x3", "pad", "Numbers")], lambda n: (0.0, 0.0, {}))
    assert vc(e, ["Say:clack"], 0.0) == [] and vc(e, ["Say:clack"], 0.4) == []
    assert e.moment_counts() == {"Say:clack": 2}
    assert vc(e, [], 0.4 + gap + 0.1) == [] and e.moment_counts() == {}
    assert [x for t in (5.0, 5.4, 5.8) for x in vc(e, ["Say:clack"], t)] == []
    assert vc(e, [], 5.8 + gap + 0.1) == ["Say:clack_x3"]
    e.close()

    class FakeVoice:                            # two clacks heard 0.3 s apart (frames of FRAME_S)
        def events(self):
            return ["Say:clack"] if N[0] in (10, 10 + round(0.3 / FRAME_S[0])) else []

        def held(self):
            return None
    e = engine([binding("Say:clack", "left_tap"), binding("Say:clack_x2", "right_tap")], lambda n: (0.0, 0.0, {}),
               mode="joystick", virtual=True)
    e.voice = FakeVoice()
    run(e, 10 + round((0.3 + gap + 0.8) / FRAME_S[0]))
    pressed = {c for f, c, d in EVENTS if d}
    assert 0x111 in pressed and 0x110 not in pressed, EVENTS                # the double, not also the single

    rng = np.random.default_rng(4)
    sr = voice.SR

    def quiet(s):
        return (rng.normal(0, 0.002, int(s * sr))).astype(np.float32)

    def click():                                # a 60 ms burst, like a tongue clack
        return (rng.normal(0, 0.3, int(0.06 * sr)) * np.hanning(int(0.06 * sr))).astype(np.float32)

    def tone(s):
        t = np.arange(int(s * sr)) / sr
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    seg = voice.Segmenter()
    sounds = seg.feed(np.concatenate([quiet(1.0), click(), quiet(0.15), click(), quiet(0.6)]))
    assert len(sounds) == 2, [len(x) / sr for x in sounds]
    seg = voice.Segmenter()
    sounds = seg.feed(np.concatenate([quiet(1.0), tone(0.3), quiet(0.15), tone(0.3), quiet(0.6)]))
    assert len(sounds) == 1, [len(x) / sr for x in sounds]


def check_every_trigger_shape():
    """Every kind of gesture in every shape a binding can give it fires when a person does it: a face expression, a
    smile, open mouth, a head tilt, a nod, a shake, a hand shape, a voice command, a key and a printed marker held up
    (turned), each alone, twice in a
    row, held 1 s, first and last step of "then", "and" with another gesture, and counted as a last step; also a
    gesture 26 times in a row. What cannot fire is not a valid trigger (the editor does not offer it): a nod or shake
    held for a time, a dwell counted or in a combination. Found: voice commands could not be counted, nor be a last
    step or part of "and" (on for 0.15 s, a step needs 0.25 s); nods could not be counted (found 2-3 s apart; one long
    nod was found 3 times); keys could not be counted."""
    import math
    import unhindered.gestures as hg
    from unhindered.bindings import is_trigger
    fps = 30
    do = {}                                     # frame -> what the person does

    def doing(kind, n):
        return kind in do.get(n, ())

    class Tracker(FakeTracker):
        def read(self):
            n = N[0]
            faces = {"mouthPucker": 0.9} if doing("Kiss", n) else {}
            if doing("Smile", n):
                faces.update(mouthSmileLeft=0.9, mouthSmileRight=0.9)
            self.blendshapes = [types.SimpleNamespace(category_name=k, score=faces.get(k, 0.0)) for k in NAMES]
            self.mouth = 1.0 if doing("Mouth_Open", n) else 0.0
            # marker 3 held up with its top to the person's left (the picture's right)
            self.tags = {2: 300 + 40 * np.array([[1, -1], [1, 1], [-1, 1], [-1, -1]], float)} \
                if doing("Marker", n) else {}
            swing = 6 * math.sin(2 * math.pi * 2 * n / fps)
            return htr.Pose(swing if doing("Shake", n) else 0.0, swing if doing("Nod", n) else 0.0,
                            -25.0 if doing("Tilt_Left", n) else 0.0, 0.0, 0.0, 50.0)

    class Scripted(hg.Gestures):                # hands as the recogniser would report them
        def __init__(self, model, hands=True, *a, **k):
            super().__init__(model, False, *a, **k)
            self.rec = object()

        def _hands(self, frame, ms):
            on = doing("Closed_Fist", N[0])
            self.hands = [dict(side="Right", gesture="Closed_Fist", score=0.9, count=0, shapes=[], points=None,
                               src=None)] if on else []
            return {"Closed_Fist", "Right_Closed_Fist"} if on else set()

    held_sound = [False]                        # (a command recorded as "can be held": a hum held on)

    class Voice:
        def events(self):
            return ["Say:clack"] if doing("Say", N[0]) and not doing("Say", N[0] - 1) else []

        def held(self):
            return "Say:clack" if held_sound[0] and doing("Say", N[0]) else None

    def presses(trigger, parts, seconds):
        do.clear()
        for kind, a, d in parts:
            for n in range(int(a * fps), int((a + d) * fps)):
                do.setdefault(n, set()).add(kind)
        real = hg.Gestures, FRAME_S[0]
        hg.Gestures, FRAME_S[0] = Scripted, 0.0
        try:
            e = engine([binding(trigger, "left_tap")], lambda n: (0.0, 0.0, {}), mode="gestures", roll_deadzone=10)
            e.tracker, e.voice = Tracker(None), Voice()
            e.keys = FakeKeys(lambda n: {183} if doing("Key", n) else set())
            start = time.monotonic()
            e.clock = lambda: start + N[0] / fps        # (a person's pace, however fast this computer is)
            e.t_prev = e.clock()
            run(e, int(seconds * fps))
        finally:
            hg.Gestures, FRAME_S[0] = real
        return len([f for f, c, d in EVENTS if d and c == 0x110])
    kinds = {"Kiss": "Kiss", "Smile": "Smile", "Mouth_Open": "Mouth_Open", "Tilt_Left": "Tilt_Left", "Nod": "Nod",
             "Shake": "Shake", "Closed_Fist": "Closed_Fist", "Say": "Say:clack", "Key": "Key:f13",
             "Marker": "Marker_3_Left"}
    wrong = []
    for k, g in kinds.items():
        d = 1.6 if k in ("Nod", "Shake") else 0.5          # (a nod takes three swings)
        pause = 1.0 if k in ("Nod", "Shake") else 0.6 if k == "Marker" else 0.3    # (closer nods are one long nod;
        # a card shown twice is out of view for a moment between)
        o = "Smile" if k != "Smile" else "Kiss"
        shapes = [("alone", g, [(k, 0.5, d)]),
                  ("twice", g + "_x2", [(k, 0.5, d), (k, 0.5 + d + pause, d)]),
                  ("held 1 s", g + "@1", [(k, 0.5, max(d, 1.8))]),
                  ("first step", "%s>%s" % (g, o), [(k, 0.5, d), (o, 0.5 + d + 0.3, 0.6)]),
                  ("last step", "%s>%s" % (o, g), [(o, 0.5, 0.6), (k, 1.4, d)]),
                  ("and", "%s+%s" % (g, o), [(k, 0.5, d), (o, 0.5, d)]),
                  ("twice as last step", "%s>%s_x2" % (o, g), [(o, 0.5, 0.6), (k, 1.4, d), (k, 1.4 + d + pause, d)])]
        for shape, trigger, parts in shapes:
            if not is_trigger(trigger):
                if not (shape == "held 1 s" and k in ("Nod", "Shake", "Say")):
                    wrong.append("%s: not a trigger" % trigger)
                continue
            held_sound[0] = trigger == "Say:clack@1"
            # (a nod or shake is counted for NOD_GAP_S)
            got = presses(trigger, parts, 12.0 if ("Nod" in trigger or "Shake" in trigger) else 8.0)
            if got != 1:
                wrong.append("%s (%s): %d presses" % (trigger, shape, got))
    assert not is_trigger("Nod@1") and not is_trigger("Kiss>Nod@1") and is_trigger("Say:clack@1")
    assert not is_trigger("Dwell_x2") and not is_trigger("Dwell>Kiss") and not is_trigger("Kiss_x100")
    got = presses("Kiss_x26", [("Kiss", 0.5 + 0.8 * j, 0.5) for j in range(26)], 24.0)   # 26 kisses: once
    if got != 1:
        wrong.append("Kiss_x26: %d presses" % got)
    assert not wrong, wrong


def check_viiper_gamepad():
    """The virtual controller on Windows (gamepad.ViiperGamepad) against a stand-in VIIPER (a local socket speaking its
    API): without the usbip-win2 driver it is Unavailable with where to get it; it starts VIIPER on 127.0.0.1 only and
    with the update check off when none answers; makes a bus and an Xbox 360 device and opens its stream; a held A,
    a trigger, a d-pad direction and a stick go out as XInput's packet (y up); rumble coming back is read and dropped;
    close removes the device and the bus and ends the VIIPER it started."""
    import socket as so
    import struct
    import threading
    from unhindered import gamepad as gp
    try:
        gp.ViiperGamepad(driver=False, exe="x")
        raise AssertionError("made without the driver")
    except gp.Unavailable as e:
        assert "usbip-win2" in str(e)
    srv = so.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    commands, packets, alive = [], [], {"up": False}

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            data = b""
            while not data.endswith(b"\0"):
                part = c.recv(1024)
                if not part:
                    break
                data += part
            cmd = data.rstrip(b"\0").decode()
            commands.append(cmd)
            if cmd == "ping":
                if not alive["up"]:
                    c.close()
                    continue
                c.sendall(b'{"server":"VIIPER","version":"v0.10.1"}\n')
            elif cmd == "bus/create":
                c.sendall(b'{"busId":1}\n')
            elif cmd.startswith("bus/1/add "):
                c.sendall(b'{"busId":1,"devId":"1","type":"xbox360"}\n')
            elif cmd == "bus/1/1":
                c.sendall(bytes([10, 20]))                  # rumble
                buf = b""
                while True:
                    part = c.recv(1024)
                    if not part:
                        break
                    buf += part
                    while len(buf) >= 20:
                        packets.append(struct.unpack("<IBBhhhh6x", buf[:20]))
                        buf = buf[20:]
                continue
            else:
                c.sendall(b'{}\n')
            c.close()
    threading.Thread(target=serve, daemon=True).start()
    started = []

    class Server:
        def __init__(self, args, **kw):
            started.append((args, kw.get("env", {})))
            alive["up"] = True

        def terminate(self):
            started.append("ended")

        def wait(self, t):
            return 0
    connect = lambda address, timeout=None: so.create_connection(("127.0.0.1", port), timeout=timeout)
    pad = gp.ViiperGamepad(exe="viiper.exe", connect=connect, start=Server, driver=True)
    args, env = started[0]
    assert args[1] == "server" and "--update-notify=none" in args and env.get("VIIPER_UPDATE_NOTIFY") == "none"
    assert "--api.addr=127.0.0.1:3242" in args and "--usb.addr=127.0.0.1:3241" in args, args

    def last(n=1):
        end = time.monotonic() + 3
        while len(packets) < n and time.monotonic() < end:
            time.sleep(0.01)
        return packets[-1]
    assert last() == (0, 0, 0, 0, 0, 0, 0)
    pad.set("A", True)
    pad.set("RT", True)
    pad.set("Up", True)
    pad.set("LS_Up", True)          # pushed up: XInput's y is +
    assert last(5) == (0x1000 | 0x1, 0, 255, 0, 32767, 0, 0), packets[-1]
    pad.stick("right", 0.5, 0.0)
    assert last(6)[5] == round(0.5 * gp.STICK_MAX)
    pad.close()
    end = time.monotonic() + 3
    while "bus/remove 1" not in commands and time.monotonic() < end:
        time.sleep(0.01)
    assert packets[-1] == (0, 0, 0, 0, 0, 0, 0)                # let go before the device went
    assert "bus/1/remove 1" in commands and "bus/remove 1" in commands and started[-1] == "ended", commands
    srv.close()


def check_gamepad():
    """The virtual Xbox One controller (gamepad.py): made with the Xbox One S controller's ids and the xpad driver's
    codes; a held button, a trigger pulled, a d-pad direction and a stick pushed send what a real one sends, a stick
    direction adds to the head's deflection (clipped), letting go centres everything. Through the engine: a kiss holds
    A while it lasts; in Games mode with "the head moves the left stick" a head turn to the right pushes it right and
    the mouse does not move. The Game controller page: a click on a part of the picture opens the binding for it."""
    import struct
    from unhindered import gamepad as gp
    calls, writes = [], []
    dev = REAL_GAMEPAD(open_=lambda *a: 99, ioctl=lambda fd, req, arg=0: calls.append((req, arg)),
                       write=lambda fd, data: writes.append(data))
    setup = [a for r, a in calls if r == gp.UI_DEV_SETUP][0]
    bus, vendor, product, version, name = struct.unpack("<HHHH80sI", setup)[:5]
    assert (bus, vendor, product) == (3, 0x045E, 0x02EA) and name.rstrip(b"\0") == gp.NAME
    keys = {a for r, a in calls if r == gp.UI_SET_KEYBIT}
    assert {0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E} == keys, sorted(map(hex, keys))

    def sent():
        out = {}
        for data in writes:
            for k in range(0, len(data), 24):
                _, _, kind, code, value = struct.unpack("<qqHHi", data[k:k + 24])
                if kind != 0:
                    out[code] = value
        writes.clear()
        return out
    dev.set("A", True)
    assert sent() == {0x130: 1}
    dev.set("LT", True)
    dev.set("Up", True)
    assert sent() == {gp.ABS_Z: gp.TRIGGER_MAX, gp.ABS_HAT0Y: -1}
    dev.stick("left", 0.6, 0.0)
    dev.set("LS_Right", True)                   # (added to the head's deflection, never past full)
    assert sent()[gp.ABS_X] == gp.STICK_MAX
    dev.release()
    got = sent()
    assert got[0x130] == 0 and got[gp.ABS_Z] == 0 and got[gp.ABS_HAT0Y] == 0 and got[gp.ABS_X] == 0, got
    dev.set("A", False)                         # (already up: nothing sent)
    assert sent() == {}
    # through the engine: a kiss holds A
    PAD_EVENTS.clear()
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 30 else {})   # noqa: E731
    run(engine([binding("Kiss", "gamepad", "A")], kiss, mode="gestures"), 50)
    a = [(f, v) for f, part, v in PAD_EVENTS if part == "A"]
    assert len(a) == 2 and a[0][1] is True and a[1][1] is False and 10 <= a[0][0] < 30 <= a[1][0], a
    # Games mode, the head on the left stick: turned right -> pushed right, the mouse stays still
    PAD_EVENTS.clear()
    moves = []
    real_move = FakeMouse.move
    FakeMouse.move = lambda self, dx, dy: moves.append((dx, dy))
    try:
        e = engine([], lambda n: (15.0 if n > 20 else 0.0, 0.0, {}), mode="joystick", joy_output="left_stick")
        run(e, 60)
    finally:
        FakeMouse.move = real_move
    left = [v for f, side, v in PAD_EVENTS if side == "left"]
    assert left and max(x for x, y in left) > 0.3 and not moves, (left[-3:], moves[:3])
    # Windows: the controller takes seconds to make (VIIPER), so it is made in a thread; a part held meanwhile is
    # pressed once it is there, and the output lock is never held that long
    import threading
    from unhindered import outputs, system as sy
    slow_made = []

    class Slow(FakeGamepad):
        def __init__(self, *a, **k):
            time.sleep(0.4)
            super().__init__()
            slow_made.append(self)
    real_vg, real_platform = gp.VirtualGamepad, sy.PLATFORM
    gp.VirtualGamepad, sy.PLATFORM = Slow, "windows"
    try:
        out = outputs.MouseOutput.__new__(outputs.MouseOutput)
        out.holders, out.hold_lock, out.running = {}, threading.RLock(), True
        out.pad_dev, out.pad_error, out.pad_making = None, None, False
        out.button = out.rbutton = False
        t = time.monotonic()
        out._hold(("pad", "B"), "kiss", True)
        assert time.monotonic() - t < 0.2 and out.pad_dev is None
        end = time.monotonic() + 3
        while out.pad_dev is None and time.monotonic() < end:
            time.sleep(0.01)
        assert out.pad_dev is slow_made[0] and out.pad_dev.held == {"B"}, out.pad_dev
    finally:
        gp.VirtualGamepad, sy.PLATFORM = real_vg, real_platform
    # the page: picture parts, and a click binds that part
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import controllerpage as cp
    from unhindered.ui.widgets import Store
    assert cp.part_at(410, 184) == "A" and cp.part_at(150, 150) == "LS" and cp.part_at(120, 150) == "LS_Left"
    assert cp.part_at(345, 200) == "RS_Up" and cp.part_at(140, 25) == "LT" and cp.part_at(10, 10) is None
    store = Store()
    page = cp.ControllerPage(store)
    edited = []

    class Done:
        removed = False

        def __init__(self, b):
            self.b = b

        def result_binding(self):
            return dict(self.b, trigger="Smile")
    page._editor = lambda b, new, record=False: (edited.append((b["action"], b["keys"], new, record)) or Done(b), True)
    from PySide6.QtCore import QPoint
    page.menu("B", QPoint(0, 0))                # a click on B: record it, or set it up by hand
    texts = [x.text() for x in page._menu.actions() if x.text()]
    assert texts[-2:] == ["Record: do the gesture now", "Set it up by hand…"], texts
    page._menu.actions()[-2].trigger()          # record
    assert edited == [("gamepad", "B", True, True)] and any(
        b["action"] == "gamepad" and b["keys"] == "B" and b["trigger"] == "Smile" for b in store.get("bindings"))
    page.menu("B", QPoint(0, 0))                # bound now: edit and remove too
    texts = [x.text() for x in page._menu.actions() if x.text()]
    assert any(t.startswith("Edit: ") for t in texts) and any(t.startswith("Remove: ") for t in texts), texts
    next(x for x in page._menu.actions() if x.text().startswith("Edit: ")).trigger()
    assert edited[-1] == ("gamepad", "B", False, False) and "B" in page.view.bound
    t = page.table                              # the list is a table: a part, its gesture, the buttons, per row
    row = [t.item(r, 0).text() for r in range(t.rowCount())].index("B")
    assert t.item(row, 1).text() == "Smile" and t.cellWidget(row, 2) is not None
    from unhindered.ui import widgets
    real_q = widgets.ask_box
    try:
        for answer in (False, True):            # (asked first: "No" keeps it)
            assert "B" in page.view.bound
            widgets.ask_box = lambda parent, question, answer=answer: (answer, False)
            next(x for x in page._menu.actions() if x.text().startswith("Remove: ")).trigger()
    finally:
        widgets.ask_box = real_q
    assert "B" not in page.view.bound and not any(b["action"] == "gamepad" for b in store.get("bindings"))


def check_word_commands():
    """Voice commands as words (wordcommands.py, Vosk with the small Dutch / English models, no recording): synthetic
    speech of the phrase through the whole listener (segmenter, then the recorded sounds, then the words) fires its
    command; other sentences and a near word do not; a command with words is kept in commands.json; a recorded
    command still fires as a sound alongside. Other forms of a command's words are in the word list as decoys
    ("keyboards" next to "keyboard": on synthetic voices with noise wrong commands 3.9% -> 1.0%, right 59 -> 58%)."""
    import glob
    from unhindered import speech, voice, wordcommands
    if wordcommands.unavailable() or not speech.installed():
        raise Skip("no word models (models/vosk) or voices (models/voices): downloaded for builds, not in git")
    assert "keyboards" in wordcommands.forms("en", "keyboard"), wordcommands.forms("en", "keyboard")
    assert "toetsenborden" in wordcommands.forms("nl", "toetsenbord")
    assert "klikken" in wordcommands.forms("nl", "klik") and "klik" not in wordcommands.forms("nl", "klik")
    import sherpa_onnx

    def spoken(lang, text):
        d = speech.voices_dir() / speech.VOICES[lang][0]
        tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=glob.glob(str(d / "*.onnx"))[0],
                                                       tokens=str(d / "tokens.txt"), data_dir=str(speech.voices_dir() / "espeak-ng-data"),
                                                       noise_scale=0.0, noise_scale_w=0.0), num_threads=2)))
        a = tts.generate(text, sid=0, speed=1.0)
        x = np.asarray(a.samples, np.float32)
        return np.interp(np.arange(0, len(x), a.sample_rate / 16000), np.arange(len(x)), x).astype(np.float32)
    folder = Path(tempfile.mkdtemp(dir=TMP))
    c = voice.Commands(folder)
    c.set_words("open het toetsenbord", "Open het toetsenbord!", "nl")
    c.set_words("stop listening", "stop listening", "en")
    assert voice.Commands(folder).word_phrases() == {"nl": {"open het toetsenbord": "open het toetsenbord"},
                                                     "en": {"stop listening": "stop listening"}}
    listener = voice.Listener(commands=voice.Commands(folder))
    import locale
    try:                                        # (a Dutch desktop: decimal commas in the C library, as Qt sets it)
        locale.setlocale(locale.LC_NUMERIC, "nl_NL.UTF-8")
    except locale.Error:
        pass
    rng = np.random.default_rng(6)
    quiet = lambda s: rng.normal(0, 0.002, int(s * 16000)).astype(np.float32)   # noqa: E731

    def heard(lang, text):
        x = np.concatenate([quiet(1.0), spoken(lang, text), quiet(0.8)])
        for k in range(0, len(x), 1600):       # (blocks of 0.1 s, as from the microphone)
            listener.feed(x[k:k + 1600])
        return listener.events()
    assert heard("nl", "open het toetsenbord") == ["Say:open het toetsenbord"]
    assert heard("en", "stop listening") == ["Say:stop listening"]
    assert heard("nl", "het regent vandaag") == [] and heard("en", "coffee and tea") == []
    assert heard("nl", "toetsen") == []        # (near: the language's common words are in the list too)
    c.set_words("stop listening", "", "en")     # words off and nothing recorded: the command is gone
    assert "stop listening" not in voice.Commands(folder).items
    # a sentence with a word the model does not know, said with natural 0.3 s pauses: one sound, the unknown compound
    # split into known words, matched back to the command (before: three sounds, and "dierenkoekjes" heard as "boek")
    assert wordcommands.prepare("nl", "Dierenkoekjes zijn lekker") == ("dieren koekjes zijn lekker", [])
    assert wordcommands.prepare("nl", "zzqxv") == ("zzqxv", ["zzqxv"])
    c.set_words("dierenkoekjes zijn lekker", "dierenkoekjes zijn lekker", "nl")
    listener = voice.Listener(commands=voice.Commands(folder))

    def trimmed(lang, text):
        y = spoken(lang, text)
        f = y[: len(y) // 160 * 160].reshape(-1, 160)
        e = 10 * np.log10((f ** 2).mean(1) + 1e-10)
        on = np.where(e > e.max() - 35)[0]
        return y[on[0] * 160:(on[-1] + 1) * 160]
    x = np.concatenate([quiet(1.0)] + sum([[trimmed("nl", t), quiet(0.3)] for t in ("dierenkoekjes", "zijn",
                                                                                     "lekker")], []) + [quiet(0.8)])
    for k in range(0, len(x), 1600):
        listener.feed(x[k:k + 1600])
    assert listener.events() == ["Say:dierenkoekjes zijn lekker"], listener.last_words
    r = wordcommands.Recogniser("nl", ["pindakaas"], decoys=["pinda", "kaas"])
    assert r.by_key == {"pindakaas": "pindakaas"}       # ("pinda kaas" heard counts as the command)
    r.close()


def check_record_any_gesture():
    """The binding editor's Record (do the gesture, it is filled in) takes every kind of trigger: a head tilt (it
    missed one: it only looked at the gesture tracker, while tilts, open mouth, nod, shake, voice and keys come from
    the engine), a voice command, a tilt twice, a face expression, a key or pedal (pressed while recording); a hand
    shape's repeat is not taken (flicker); a printed marker held up wins over the face (which always does something).
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import bindingedit as be
    snap = types.SimpleNamespace(active=set(), seen=set(), live={"triggers": []})
    runner = types.SimpleNamespace(snapshot=snap, events_log=[], engine=None)

    def record(now_on, first=("Mouth_Open", "left_tap")):
        d = be.BindingEditor(None, binding(*first), config.load_config(), runner)
        snap.active, snap.seen, snap.live = set(), set(), {"triggers": []}
        d._detect()
        face = {n for n in now_on if n in ("Kiss", "Smile")}
        snap.active, snap.seen, snap.live = face, face, {"triggers": sorted(now_on - face)}
        d._detect_tick()
        if d.detecting is not None:             # (a single one is taken after it lasted a moment)
            d.detecting["found_t"] -= 2.0
            d._detect_tick()
        return d.result_binding()["trigger"]
    assert record({"Tilt_Left"}) == "Tilt_Left"
    assert record({"Say:clack"}) == "Say:clack"
    assert record({"Tilt_Left", "Tilt_Left_x2"}) == "Tilt_Left_x2"
    assert record({"Kiss"}) == "Kiss"
    assert record({"Closed_Fist", "Closed_Fist_x2"}) == "Closed_Fist"
    # a printed marker wins over whatever the face does meanwhile; the most specific form of it
    assert record({"Kiss", "Brows_Up", "Marker_3", "Marker_3_Up"}) == "Marker_3"
    assert record({"Smile", "Marker_3", "Marker_3_Left", "Marker_3_Tilt_Right"}) == "Marker_3_Tilt_Right"
    assert record({"Marker_3", "Marker_3_Up", "Marker_3_Tilt_Left", "Marker_3_Left_Near"}) == "Marker_3_Left_Near"
    assert record({"Marker_7", "Marker_7_Down", "Marker_9", "Marker_9_Up"}) == "Marker_7_Down"
    # a pedal (a keyboard sending F13): pressed and let go while recording
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    d = be.BindingEditor(None, binding("Mouth_Open", "left_tap"), config.load_config(), runner)
    snap.active, snap.seen, snap.live = set(), set(), {"triggers": []}
    d._detect()
    for kind in (QEvent.KeyPress, QEvent.KeyRelease):
        QApplication.sendEvent(d, QKeyEvent(kind, Qt.Key_F13, Qt.NoModifier, 191, 0x7C, 0))  # (X: key code 191; Windows: VK_F13)
    assert d.detecting is None and d.result_binding()["trigger"] == "Key:f13", d.result_binding()["trigger"]
    assert d.rows[0].is_key() and d.rows[0].key.edit.text() == "f13"


def check_suggestions_stay():
    """Word suggestions in any program stay while the person pauses: the program reporting its text cursor again at
    the spot the typing left it (late: Chromium does) is not a move. Before, a report after 0.5 s emptied the
    suggestions before one could be picked; so is a report at that spot under a new object (Chrome makes one per key).
    A real move elsewhere (another place, another field) still ends the
    word. A second copy of the text in the same program (Xed's minimap) is ignored. Text that was not typed on the
    keyboard (a page adding text by itself) is not typing, and another program's cursor does not end the word."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import caret

    class Msg:
        def __init__(self, args, path="/doc", service=":1.42"):
            self.args, self.p, self.s = args, path, service

        def arguments(self):
            return self.args

        def service(self):
            return self.s

        def path(self):
            return self.p
    echo = caret.AtspiTyping()
    echo.own = lambda service: False
    echo._text = lambda start, end: "he"
    echo._queue = lambda item: None             # (no D-Bus questions about where the cursor is)
    got = []
    echo.typing.connect(lambda word, at: got.append(word))
    echo._changed(Msg(["insert", 0, 2, "he"]))
    assert got == ["he"], got
    time.sleep(0.6)                             # a pause, then the cursor reported again where it is
    echo._event(Msg(["object:text-caret-moved", 2]))
    assert got == ["he"], got
    echo._event(Msg(["object:text-caret-moved", 2], path="/doc#2"))     # the same place under a new object (Chrome
    assert got == ["he"], got                                           # does so for every key): still typing
    echo._event(Msg(["object:text-caret-moved", 5], path="/other"))     # another field: the word ends
    echo._changed(Msg(["insert", 0, 2, "he"]))
    echo._event(Msg(["object:text-caret-moved", 7]))                     # clicked elsewhere: it ends
    assert got == ["he", "", "he", ""], got
    # a program showing the same text twice (Xed's minimap): each key and cursor move is reported for both; only the
    # focused one counts (following both made the suggestions jump to a place-less copy and back)
    got.clear()
    echo._state(Msg(["focused", 1, 0, None]))
    echo._changed(Msg(["insert", 0, 2, "he"], path="/minimap"))
    echo._event(Msg(["object:text-caret-moved", 2], path="/minimap"))
    echo._changed(Msg(["insert", 0, 2, "he"]))
    echo._event(Msg(["object:text-caret-moved", 2]))
    echo._event(Msg(["object:text-caret-moved", 2], path="/minimap"))
    assert got == ["he"] and echo.focus == (":1.42", "/doc"), (got, echo.focus)
    echo._event(Msg(["object:text-caret-moved", 3]))         # one further (browsers report so): the same place
    assert got == ["he"], got
    echo._event(Msg(["object:text-caret-moved", 4]))         # two: moved
    assert got == ["he", ""], got
    # with the keyboard as witness: text a page adds by itself (a chat answer streaming in) is not typing, and a
    # busy page's cursor in another program does not end the word being typed
    got.clear()
    pressed = set("he")
    echo.typed = lambda ch: ch in pressed
    echo._changed(Msg(["insert", 0, 2, "xy"], path="/chat", service=":1.77"))
    assert got == [] and echo.focus == (":1.42", "/doc"), (got, echo.focus)
    echo._changed(Msg(["insert", 0, 2, "he"]))
    echo._event(Msg(["object:text-caret-moved", 9000], path="/chat", service=":1.77"))
    assert got == ["he"], got
    # a terminal where a program prints while the person types: its text grows or is drawn again, so the cursor is
    # reported at other places all the time. A real move comes with a key or a click (KeyTyping.other), not with this
    for at in (4, 122, 0, 4989):
        echo._event(Msg(["object:text-caret-moved", at]))
    assert got == ["he"], got
    # the text read back may have shifted between the report and the question: the keyboard's word is the right one
    pressed.add("l")
    word = ["hel"]
    echo.keyboard_word = lambda: word[0]
    echo._text = lambda start, end: "  $ make out"
    echo._changed(Msg(["insert", 4991, 1, "l"]))
    assert got == ["he", "hel"], got
    word[0] = ""                                # (nothing known from the keyboard: what the program says)
    echo._text = lambda start, end: "say hel"
    echo._changed(Msg(["insert", 6, 1, "l"]))
    assert got == ["he", "hel", "hel"], got
    word[0] = "l"                               # (clicked behind "he" and typed on: the whole word)
    echo._changed(Msg(["insert", 6, 1, "l"]))
    assert got[-1] == "hel" and echo.before == "say ", (got, echo.before)


def check_binding_pad_options():
    """Whatever a pad cell can do, a binding can too: type text, say a phrase aloud, start a program, run a command
    (done exactly as the pad's option); once when the gesture comes, nothing without the text / program. The edit
    window gives a text field for them (kept as typed) and a searchable list of programs."""
    STARTED.clear()
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 40 else {})    # noqa: E731
    e = engine([binding("Kiss", "start_program", "firefox.desktop"), binding("Kiss", "run_command", "xdg-open ~/Docs"),
                binding("Kiss", "say_phrase", "Goedemorgen"), binding("Kiss", "type_text", "Hi"),
                binding("Kiss", "start_program", "")], kiss, mode="gestures")
    typed = []
    e.mouse.type_keys = lambda presses: typed.extend(presses)
    run(e, 60)
    assert STARTED == [["gtk-launch", "firefox"], ["xdg-open", "~/Docs"]], STARTED
    assert ("say", "Goedemorgen") in e.requests, list(e.requests)
    from unhindered.pads import char_codes
    assert typed == [char_codes("H"), char_codes("i")], typed
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import bindingedit as be
    d = be.BindingEditor(None, binding("Brows_Up", "type_text", "Met vriendelijke groet,"), config.load_config())
    assert isinstance(d.keys, QLineEdit) and d.keys_value() == "Met vriendelijke groet,"    # (as typed: capitals)
    d.picker.set_action("start_program")
    assert isinstance(d.keys, QComboBox) and d.keys.isEditable()


def check_voice_sounds():
    """Voice pipeline on synthetic sounds: record 3 takes each, then recognise; a keyboard-like click is rejected;
    a long hum is held."""
    from unhindered import voice
    rng = np.random.default_rng(3)
    sr = voice.SR

    def env(n):
        t = np.arange(n) / sr
        return np.minimum(1, t / 0.01) * np.minimum(1, (t[-1] - t) / 0.05 + 1e-9)

    def hum(secs=0.6, f=150):
        t = np.arange(int(secs * sr)) / sr
        return 0.2 * sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 5)) * env(len(t))

    def click(v=0):
        t = np.arange(int(sr * (0.03 + 0.01 * v))) / sr
        return 0.4 * np.sin(2 * np.pi * (1400 + 300 * v) * t) * np.exp(-t / 0.006)

    def hiss(v=0):
        n = int(sr * (0.5 + 0.15 * v))
        return 0.08 * np.diff(np.r_[0, rng.normal(0, 1, n)]) * env(n)

    def keyclick(v=0):
        n = int(sr * 0.012)
        return 0.3 * rng.normal(0, 1, n) * np.exp(-np.arange(n) / sr / 0.002)
    listener = voice.Listener(voice.Commands(TMP / "voice"))
    held = []

    def stream(x):
        x = np.concatenate([x + rng.normal(0, 0.003, len(x)), rng.normal(0, 0.003, 8000)])
        out = []
        for k in range(0, len(x), 480):
            listener.feed(x[k:k + 480])
            held.append(listener.held())
            out += listener.events()
        return out
    stream(rng.normal(0, 0.003, sr))
    for name, make in (("hum", lambda v: hum(0.6 + 0.15 * v, 150 + 15 * v)), ("click", click), ("hiss", hiss)):
        listener.record(3)
        for v in (-1, 0, 1):
            stream(make(v))
        assert listener.taken, "no takes for " + name
        listener.commands.set_takes(name, name, *listener.taken, hold=name == "hum")
    got = {name: stream(make(0.5)) for name, make in (("click", click), ("hiss", hiss), ("keyboard", keyclick))}
    assert got == {"click": ["Say:click"], "hiss": ["Say:hiss"], "keyboard": []}, got
    held.clear()
    ev = stream(hum(3.0))
    assert ev == ["Say:hum"] and held.count("Say:hum") * 480 / sr > 2.5, (ev, held.count("Say:hum") * 480 / sr)


def check_languages():
    """Every text the code shows has a Dutch translation with the same blanks (%s, %d ...) in the same order, and
    the language file has no texts the code no longer uses."""
    import json
    import re
    from unhindered.i18n import DYNAMIC, LANG_DIR, NOT_TEXT, _used_texts
    table = json.loads((LANG_DIR / "nl.json").read_text(encoding="utf-8"))
    used = _used_texts()
    missing = [t for t in used if t not in table and t not in NOT_TEXT]
    unused = [t for t in table if t not in used and not t.startswith("_") and t not in DYNAMIC]
    spec = lambda t: re.findall(r"%[-+ #0-9.]*[sdfr]", t)
    wrong = [t for t, v in table.items() if not t.startswith("_") and spec(t) != spec(v)]
    assert not missing and not wrong and not unused, "missing %s / different blanks %s / unused %s" % (
        missing[:3], wrong[:3], unused[:3])


def check_platform():
    """Wiring for other systems: with the platform forced to windows/mac (and fcntl missing), every module loads,
    the input/output parts are that system's (clear "not built yet" errors), and the network lock refuses."""
    import subprocess
    code = ("import sys, importlib, pkgutil; sys.modules['fcntl'] = None\n"
            "import unhindered, unhindered.ui\n"
            "for pkg in (unhindered, unhindered.ui):\n"
            "    for _, n, _ in pkgutil.iter_modules(pkg.__path__, pkg.__name__ + '.'):\n"
            "        n.endswith('__main__') or importlib.import_module(n)\n"
            "from unhindered import outputs, hotkey, magnifier, netguard, system\n"
            "from unhindered.platforms import NotSupported\n"
            "from unhindered.ui.app import lock_screen\n"
            "for make in (outputs.VirtualMouse, outputs.Screen, hotkey.Hotkey, magnifier.Magnifier, lock_screen):\n"
            "    try:\n        make(); print('BUILT', make)\n"
            "    except NotSupported as e:\n        print('STUB', e)\n"
            "try:\n    netguard.install(); print('LOCKED')\nexcept netguard.NoLock:\n    print('REFUSED')\n")
    host = "windows" if sys.platform.startswith("win") else "mac" if sys.platform == "darwin" else "linux"
    for plat in ("windows", "mac"):
        if plat == host:                        # (there the parts are real: building them would e.g. lock the screen)
            continue
        env = dict(os.environ, UNHINDERED_PLATFORM=plat, QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
        lines = [l for l in r.stdout.splitlines() if l.startswith(("STUB", "BUILT", "LOCKED", "REFUSED"))]
        assert len(lines) == 6 and all(l.startswith("STUB") for l in lines[:5]) and lines[5] == "REFUSED", \
            (plat, r.stdout[-600:], r.stderr[-800:])


def check_app_pages():
    """The whole app (window, tray, runner, engine) with a scripted face, offscreen: every page opens and shows
    live values, and buttons on the editing pages (bindings, touchpads, combinations, profiles, pads) do what they
    say, and every setting on every page is changed while frames run (sliders to both ends, checkboxes off and on,
    dropdowns through their choices), without an error in the window or the tracker thread."""
    log = _app_run()
    acts = [l for l in log.splitlines() if l.startswith("ACT ")]
    failed = [l for l in acts if not l.endswith(" ok")]
    detail = [l for l in log.splitlines() if l.startswith(("WIDE ", "SMALL ", "TABORDER "))]
    assert len(acts) >= 5 and not failed, (failed or acts, detail[:20])
    unnamed = [l for l in log.splitlines() if l.startswith("A11Y ")]
    assert not unnamed, "controls without a name for screen readers:\n" + "\n".join(unnamed[:600])
    churn = [l for l in log.splitlines() if l.startswith("CHURN ") and "changes" in l]
    assert churn and int(churn[0].split()[1]) >= 300, (churn, log[-1500:])


def check_app_pages_dutch():
    """The app in Dutch (its words are longer, and so is the menu): no page scrolls sideways in a 1280 x 860 window
    at normal, 1.5x and 2x text, and every control's spoken name holds its visible words (two of the app check's
    steps, run in Dutch: a translation can break either)."""
    log = _app_run("nl", "text size|every control has a name", "app-nl")
    acts = [l for l in log.splitlines() if l.startswith("ACT ")]
    detail = [l for l in log.splitlines() if l.startswith(("WIDE ", "A11Y "))]
    assert len(acts) == 2 and all(a.endswith(" ok") for a in acts), (acts, detail[:40])
    unnamed = [l for l in log.splitlines() if l.startswith("A11Y ")]
    assert not unnamed, "Dutch: spoken names without the visible words:\n" + "\n".join(unnamed[:100])


def _app_run(language="en", steps=None, folder="app"):
    """tests/app_pages.py in its own process (offscreen, its own settings): the log and output."""
    needs_lock()                                # (the app refuses to start without it)
    import subprocess
    home = TMP / folder
    shutil.copytree(TMP / "config", home / "config")    # its own settings: the app saves what it changes
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}     # never a real screen
    # (a 1920 x 1080 screen: Qt's offscreen one is 800 x 800 by itself, which caps the window; the layout checks need
    # a real 1280 x 860 window)
    # (relative to cwd: Qt splits the platform's options at ":", so a Windows path "C:\..." broke it)
    env.update(QT_QPA_PLATFORM="offscreen:configfile=tests/offscreen-screen.json",
               LANGUAGE=language, LANG="C.UTF-8", XDG_CONFIG_HOME=str(home / "config"),
               XDG_DATA_HOME=str(home / "data"), XDG_CACHE_HOME=str(home / "cache"), APPDATA=str(home / "config"),
               LOCALAPPDATA=str(home / "data"), PYTHONFAULTHANDLER="1")   # (a crash prints where it was)
    env.pop("APP_STEPS", None)
    if steps:
        env["APP_STEPS"] = steps
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "app_pages.py")], cwd=ROOT, env=env, capture_output=True,
                       text=True, timeout=560)
    logs = list(home.rglob("unhindered.log"))   # (Linux: cache/; Windows: under LOCALAPPDATA)
    log = "".join(f.read_text(errors="replace") for f in logs) + r.stdout + r.stderr
    pages = [int(l.split()[1]) for l in log.splitlines() if l.startswith("PAGES ")]
    frames = [int(l.split()[1]) for l in log.splitlines() if l.startswith("FRAMES ")]
    at = log.find("Traceback")
    assert r.returncode == 0 and at < 0, "exit code %s\n" % r.returncode + (
        log[at:at + 3000] if at >= 0 else log[-3000:])  # (the traceback itself)
    assert pages and pages[0] >= 15 and frames and frames[0] > 100, (pages, frames, log[-1500:])
    return log


def check_camera_backends():
    """Each system opens the camera with backends that exist in this OpenCV (Linux V4L2, Windows DirectShow then
    Media Foundation, macOS AVFoundation); the tracker tries them in order and says clearly when none opens."""
    import cv2
    from unhindered import system, tracker
    for plat in ("linux", "windows", "mac"):
        apis = system.camera_apis(plat)
        assert apis and all(isinstance(getattr(cv2, a, None), int) for a in apis), (plat, apis)
    tried = []

    class Closed:
        def __init__(self, cam, api):
            tried.append(api)

        def isOpened(self):
            return False
    real = tracker.cv2.VideoCapture
    tracker.cv2.VideoCapture = Closed
    try:
        tracker.Tracker(None, 3)
        raise AssertionError("no error for a camera that does not open")
    except RuntimeError as e:
        assert "could not be opened" in str(e) and tried == [getattr(cv2, a) for a in system.camera_apis()], tried
    finally:
        tracker.cv2.VideoCapture = real


def check_command_line():
    """Started without arguments (the menu entry, the packaged app) the app opens: no option counts as given;
    --tray and --mode do count, but --tray (start hidden, "Start with the computer") still opens the app, while a
    setting such as --mode means the headless loop."""
    from unhindered.cli import opens_app, settings
    assert settings([])[2] == {}, settings([])[2]
    assert settings(["--tray"])[2] == {"tray": True} and settings(["--mode", "direct"])[2] == {"mode": "direct"}
    for argv, app in (([], True), (["--tray"], True), (["--settings"], True), (["--mode", "direct"], False),
                      (["--headless"], False), (["--tray", "--mode", "direct"], False)):
        _, args, over = settings(argv)
        assert opens_app(args, over) is app, (argv, app)


def check_read_aloud():
    """Read aloud (speech.py): text is split into sentences, each one spoken by an offline voice (a fake sound device
    records what would be played); speech starts before the whole text is made, and stop() ends it at once. Every
    voice's sound is brought to one loudness, a peak never above the ceiling."""
    from unhindered import speech
    t = np.arange(22050) / 22050
    for level in (0.02, 0.1, 0.5):                                      # quiet, normal, loud speech-like sound
        x = (level * np.sin(2 * np.pi * 220 * t) * (t < 0.6)).astype(np.float32)   # (then silence)
        y = speech.even(x, 22050)
        spoken = y[t < 0.6]
        assert abs(20 * np.log10(np.sqrt((spoken ** 2).mean())) + 16) < 0.5, level
        assert np.abs(y).max() <= speech.CEILING + 1e-6
    spike = np.zeros(22050, np.float32)
    spike[100:2000] = 0.01
    spike[500] = 0.9                                                    # a click: limited by the ceiling, not raised past it
    assert np.abs(speech.even(spike, 22050)).max() <= speech.CEILING + 1e-6
    assert not speech.even(np.zeros(100, np.float32), 22050).any()      # silence stays silence
    assert speech.sentences("One. Two!  Three?") == ["One.", "Two!", "Three?"]
    assert speech.guess_language("Dit is een zin in het Nederlands.") == "nl"
    assert speech.guess_language("This is a sentence in English.") == "en"
    assert speech.spell("Hi x_1", "en") == "capital H, I. space. X, underscore, 1."
    assert speech.spell("ij@b.nl", "nl") == "I, J, apenstaartje, B. punt, N, L."
    assert speech.spell("", "nl") == "" and len(speech.spell("a " * 500, "en").split("space")) == speech.MAX_SPELL_WORDS
    assert all(len(p.split(", ")) <= speech.SPELL_CHUNK for p in speech.sentences(speech.spell("nederlandse", "nl")))
    assert speech.guess_language("ok", "en") == "en"                  # cannot tell: the default
    long_one = "word, " * 100
    assert all(len(x) <= 300 for x in speech.sentences(long_one)), speech.sentences(long_one)
    assert speech.sentences('He said: "The end." Daarna sliep ik.') == ['He said: "The end."', "Daarna sliep ik."]
    # line breaks end a sentence (lines without punctuation were read as one long babbled sentence); long ones are
    # read in pieces at a comma or a space, the first one short (the sound starts sooner)
    lines = speech.sentences("dit is een test\n\ndit is een test\ndit is een testdit is een test\n" + "woord " * 60)
    assert lines[:3] == ["dit is een test", "dit is een test", "dit is een testdit is een test"], lines
    assert all(len(x) <= speech.LONGEST for x in lines) and len(speech.sentences("woord " * 60)[0]) <= speech.FIRST
    assert all(x.split() and all(w == "woord" for w in x.split()) for x in lines[3:]), lines     # (never mid-word)
    parts = speech.language_parts('Ik las het boek. He said: "I think that is not the end." Daarna ging ik slapen. '
                                  "Ik heb de update gedaan.", "nl")     # (a sentence switches; one English term not)
    assert [lang for lang, _ in parts] == ["nl", "en", "nl"] and parts[2][1].endswith("update gedaan."), parts
    assert [lang for lang, _ in speech.language_parts("Dat is the best. Ja.", "nl")] == ["nl"]    # (a tie: stays)
    if not speech.installed():
        raise Skip("no voices in models/voices (they are downloaded for builds, not kept in git)")
    import sounddevice as sd
    played = []

    open_streams = []

    class FakeStream:
        """Takes the place of a sounddevice output stream: records what is written, 'plays' it in real time (sped up
        x10), and notes whether two streams were ever open at once."""

        def __init__(self, samplerate, **kw):
            self.rate, self.got = samplerate, 0
            assert not open_streams, "two readings had a sound stream open at once"
            open_streams.append(self)

        def start(self):
            pass

        def write(self, block):
            self.got += len(block)
            time.sleep(len(block) / self.rate / 10)

        def stop(self):
            played.append((time.time(), self.got / self.rate))

        abort = stop

        def close(self):
            open_streams.remove(self)
    real = sd.OutputStream
    sd.OutputStream = FakeStream
    sp = speech.Speaker()                       # a mixed text: each part with its own voice, one engine per voice kept
    used = []

    class FakeEngine:
        def __init__(self, voice): self.voice = voice
        def generate(self, text, sid=0, speed=1.0):
            used.append((self.voice, text))
            return types.SimpleNamespace(samples=[0.0] * 2205, sample_rate=22050)
    sp._engine = lambda voice, calm=False: FakeEngine(voice)
    sp.say("", parts=[("Een zin.", "nl-voice"), ("An English one. Two.", "en-voice"), ("Weer.", None)], voice="nl-voice")
    sp._thread.join(5)
    short = [("en-voice", "Two"), ("en-voice", "Two."), ("nl-voice", "Weer"), ("nl-voice", "Weer.")]   # (made twice)
    assert used == [("nl-voice", "Een zin"), ("nl-voice", "Een zin."), ("en-voice", "An English one"),
                    ("en-voice", "An English one.")] + short, used
    calm_used, takes = [], iter((3.0, 0.4, 0.4, 2.0))    # a voice that babbles on after one word (seconds made)

    class Babbler:
        def generate(self, text, sid=0, speed=1.0):
            return types.SimpleNamespace(samples=[0.5] * int(22050 * next(takes)), sample_rate=22050)
    real_engine, sp._engine = sp._engine, lambda voice, calm=False: calm_used.append(calm) or Babbler()
    x, rate = sp._make("test", "v", False, 1.0)
    assert len(x) == int(0.4 * rate) and calm_used == [True], (len(x) / rate, calm_used)
    takes = iter(())                            # (said again: its sound was kept, nothing made)
    assert len(sp._make("test", "v", False, 1.0)[0]) == int(0.4 * rate)
    sp._short.clear()
    takes = iter((0.4, 0.45))
    assert len(sp._make("test", "v", False, 1.0)[0]) == int(0.45 * rate) and next(takes, None) is None  # (they agree)
    takes = iter((2.0,))
    assert len(sp._make("one two three four", "v", False, 1.0)[0]) == 2 * rate and calm_used[-1] is False
    sp._engine = real_engine
    heard = []                                  # the part being heard, for highlighting it (reading from the cursor)
    sp.say("", parts=[("Een.", "v", (0, 4)), ("Twee. Drie.", "v", (5, 16))], voice="v")
    while sp.speaking:
        if not heard or heard[-1] != sp.playing:
            heard.append(sp.playing)
        time.sleep(0.001)
    assert [h for h in heard if h is not None] == [(0, 4), (5, 16)] and sp.playing is None, heard
    try:
        for lang, text in (("nl", "Dit is de eerste zin. En dit is de tweede zin."),
                           ("en", "This is the first sentence. And this is the second one.")):
            played.clear()
            assert speech.voice_for(lang) == speech.VOICES[lang][0]
            assert speech.voice_for(lang, {"read_voice_" + lang: speech.VOICES[lang][1]}) == speech.VOICES[lang][1]
            sp = speech.Speaker(speech.VOICES[lang][0])
            sp.say(text)
            sp._thread.join(30)
            assert sp.error is None and len(played) == 1 and played[0][1] > 2.0, (lang, played, sp.error)   # 2 sentences
            assert not sp.speaking
        played.clear()
        sp.say("One sentence. " * 30)
        end = time.time() + 20                  # (its voice loads first)
        while not (open_streams and open_streams[0].got) and time.time() < end:
            time.sleep(0.01)
        t1 = time.time()
        sp.stop()
        sp._thread.join(5)
        assert not sp._thread.is_alive() and time.time() - t1 < 1.0 and len(played) == 1, played
        for _ in range(3):                      # quickly one after the other: never two at once (FakeStream checks)
            sp.say("Een korte zin. En nog een.")
            time.sleep(0.15)
        sp._thread.join(30)
        assert sp.error is None, sp.error
    finally:
        sd.OutputStream = real


def check_word_prediction():
    """Word prediction on the keyboard pad: after typing "voo" the word cell offers the most frequent Dutch words
    starting with it; picking one types only the missing letters and a space; backspace and capitals are followed;
    English works the same; spelling help replaces "fone" with "phone"; spoken feedback; "off" offers nothing."""
    from unhindered import pads, predict
    from unhindered.keynames import CODES
    assert predict.suggest("voo", "nl", 3) == ["voor", "vooral", "voordat"], predict.suggest("voo", "nl", 3)
    assert predict.suggest("Th", "en", 2) == ["The", "That"] and predict.suggest("", "en") == []
    kb = dict(pads.BUILTIN["Keyboard"], predict="nl")
    cell = {c["label"]: i for i, c in enumerate(kb["cells"])}
    st = pads.PadState(kb, 0.0)

    def press(label, k, tier=0):
        return st._do((cell[label], k), tier, 1.0)
    press("tuv", 2)                             # v
    press("mno", 2)                             # o
    press("mno", 2)                             # o
    assert st.word == "voo" and st.suggestions()[:2] == ["voor", "vooral"], (st.word, st.suggestions())
    v = st.view(1.0)
    assert v["cells"][cell["words"]][1][:2] == ["voor", "vooral"], v["cells"][cell["words"]]
    got = press("words", 0)
    assert got == [("type", [[CODES["r"]], [CODES["space"]]])] and st.word == "", (got, st.word)
    press("mno", 2, tier=1)                     # held: capital O
    press("pqrs", 2)                            # r
    press("␣ ⌫ ⏎", 1)                           # backspace
    assert st.word == "O" and st.suggestions()[0][0] == "O", (st.word, st.suggestions())
    press("␣ ⌫ ⏎", 0)                           # space: a new word
    assert st.word == "" and st.suggestions() == []
    en = pads.PadState(dict(kb, predict="en"), 0.0)
    en._do((cell["tuv"], 0), 0, 1.0)
    en._do((cell["ghi"], 1), 0, 1.0)
    assert en.suggestions()[0] == "the", en.suggestions()
    talk = pads.PadState(dict(kb, speak_words=True), 0.0)            # speech feedback: finished words are said
    for label, k in (("tuv", 2), ("mno", 2), ("mno", 2)):          # v, o, o
        talk._do((cell[label], k), 0, 1.0)
    assert talk.word == "voo" and talk._do((cell["words"], 0), 0, 1.0)[-1] == ("say", "voor")
    talk._do((cell["ghi"], 1), 0, 1.0)
    assert talk._do((cell["␣ ⌫ ⏎"], 0), 0, 1.0)[-1] == ("say", "h")
    fix = pads.PadState(dict(kb, predict="en"), 0.0)       # spelling help: "fone" -> phone (sounds the same)
    assert predict.corrections("fone", "en", 1) == ["phone"] and predict.corrections("phone", "en") == []
    for label, k in (("def", 2), ("mno", 2), ("mno", 1), ("def", 1)):   # f o n e
        fix._do((cell[label], k), 0, 1.0)
    assert fix.word == "fone" and "phone" in fix.suggestions(), fix.suggestions()
    k = fix.suggestions().index("phone")
    got = fix._do((cell["words"], k) if k < 3 else (cell["more words"], k - 3), 0, 1.0)
    assert got[0][1] == [[CODES["backspace"]]] * 4 + [[CODES[c]] for c in "phone"] + [[CODES["space"]]], got
    mix = pads.PadState(dict(kb, predict="en"), 0.0)       # a mix-up: "their" offers there / they're next
    mix.word = "their"
    assert {"there", "they're"} <= set(mix.suggestions()[:3]), mix.suggestions()
    mix.word, mix._suggested = "Its", {}
    assert "It's" in mix.suggestions()[:3], mix.suggestions()
    # a word typed right is shown itself first; a misspelling's fix first; after a word, what usually follows it
    anyw = lambda w: True                       # noqa: E731
    assert pads.word_suggestions("lekker", "nl", typeable=anyw)[0] == "lekker"
    assert pads.word_suggestions("vandaach", "nl", typeable=anyw)[0] == "vandaag"      # (a real misspelling: fixed)
    assert pads.word_suggestions("", "nl", typeable=anyw, before="ik ")[:2] == ["heb", "ben"], \
        pads.word_suggestions("", "nl", typeable=anyw, before="ik ")
    nxt = pads.PadState(kb, 0.0)
    nxt.typed_text = "ik "
    assert nxt.suggestions()[:2] == ["heb", "ben"], nxt.suggestions()
    off = pads.PadState(dict(kb, predict="off"), 0.0)
    off._do((cell["tuv"], 0), 0, 1.0)
    assert off.suggestions() == []
    # a word cell has its own language, number of words and first word; the head picks one of its words
    own = [dict(c, lang="en", words=2, size=20) if c["label"] == "words" else c for c in kb["cells"]]
    en2 = pads.PadState(pads.clean(dict(kb, predict="nl", cells=own)), 0.0)
    for lab, k in (("tuv", 0), ("ghi", 1)):     # t h
        en2._do((cell[lab], k), 0, 1.0)
    shown = en2.cell_words(cell["words"])
    assert len(shown) == 2 and shown[0] == "the", shown
    v = en2.view(1.0)
    assert v["cells"][cell["words"]][1] == shown and v["sizes"][cell["words"]] == 20
    r0, c0, rs, cs = en2.where[cell["words"]]
    fy = 1 - 2 * (r0 + 0.5) / kb["rows"]
    assert en2._sub(-0.9, fy, cell["words"]) == 0 and en2._sub(0.9, fy, cell["words"]) == 1
    got = en2._do((cell["words"], 1), 0, 1.0)  # the second word: its rest and a space
    rest = shown[1][2:]
    assert got[0] == ("type", [[CODES[c]] for c in rest] + [[CODES["space"]]]), (got, shown)


def check_focused_window():
    """Read aloud copies the selection with Ctrl+C except in terminals (Ctrl+C would stop the running program): the
    focused window's class is read from xprop's answers, terminals are recognised, and anything unknown is None; the
    copy / paste keys suit terminals on both systems. (Fake answers only: runs on every system.)"""
    from unhindered import system
    if system.PLATFORM == "linux":              # (xprop: X11; Windows asks the foreground window itself)
        answers = {"_NET_ACTIVE_WINDOW": "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3c00003\n",
                   "WM_CLASS": 'WM_CLASS(STRING) = "Navigator", "firefox"\n'}
        run = lambda cmd: answers[cmd[-1]]
        assert system.focused_window_class(run) == "navigator firefox"
        assert system.focused_window_class(lambda cmd: "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n") is None
        assert system.focused_window_class(lambda cmd: "") is None
        xfce = {"_NET_ACTIVE_WINDOW": "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3600012, 0x0\n",
                "WM_CLASS": answers["WM_CLASS"]}             # (Xfce's window manager adds a second value)
        assert system.focused_window(lambda cmd: xfce[cmd[-1]]) == "0x3600012"
        assert system.focused_window_class(lambda cmd: xfce[cmd[-1]]) == "navigator firefox"
    keys = system.clipboard_keys                    # terminals: Ctrl+C would stop the program, Ctrl+V type ^V
    assert keys("copy", ("windowsterminal",), "windows") == ("ctrl", "insert")
    assert keys("paste", ("windowsterminal",), "windows") == ("shift", "insert")
    assert keys("paste", ("gnome-terminal-server", "gnome-terminal"), "linux") == ("ctrl", "shift", "v")
    assert keys("copy", ("notepad",), "windows") == ("ctrl", "c") and keys("paste", None, "linux") == ("ctrl", "v")
    for cls, term in (("gnome-terminal-server gnome-terminal-server", True), ("kitty kitty", True),
                      ("tilix com.gexperts.tilix", True), ("navigator firefox", False), ("code code", False),
                      ("google-chrome google-chrome", False), (None, False)):
        assert system.is_terminal(cls) == term, cls


def check_focus_reader():
    """Saying what gets the focus (focusread.py, ui/focusreader.py): name, kind, value and state in that order, never
    a password's value; this app's own controls through Qt; another program's through AT-SPI (dbus-send answers
    faked); each new focus said once, a window's title when it comes first."""
    from PySide6.QtWidgets import QApplication, QCheckBox, QLineEdit, QPushButton, QVBoxLayout, QWidget
    from unhindered import focusread as fr
    from unhindered.ui import focusreader
    assert fr.describe({"name": "Save", "role": "button", "enabled": True}) == "Save, button"
    assert fr.describe({"name": "Bold", "role": "check box", "checked": True}) == "Bold, check box, checked"
    assert fr.describe({"name": "Password", "role": "edit", "value": "secret", "password": True}) == "Password, edit"
    assert fr.describe({"name": "Tree", "role": "tree item", "expanded": False, "enabled": False}) == (
        "Tree, tree item, collapsed, unavailable")
    assert fr.describe({"name": "Name", "role": "edit", "value": "x " * 300}).endswith("…")
    app = QApplication.instance() or QApplication([])
    w = QWidget()
    w.setWindowTitle("Test window")
    lay = QVBoxLayout(w)
    save, bold, name = QPushButton("Save"), QCheckBox("Bold"), QLineEdit("Anna")
    secret = QLineEdit("hunter2")
    secret.setEchoMode(QLineEdit.Password)
    secret.setAccessibleName("Password")
    name.setAccessibleName("Name")
    bold.setChecked(True)
    for x in (save, bold, name, secret):
        lay.addWidget(x)
    w.show()
    said = []
    r = focusreader.FocusReader()
    r.said.connect(said.append)
    r.running = True                            # (only this app's own windows: nothing outside is asked)
    app.focusChanged.connect(r._own_focus)
    try:
        for x in (save, bold, name, secret, secret):
            x.setFocus()
            app.processEvents()
            r._own_focus(None, x)               # (offscreen windows are not always active: the signal is unsure)
    finally:
        app.focusChanged.disconnect(r._own_focus)
        w.close()
    said = [t for i, t in enumerate(said) if i == 0 or t != said[i - 1]]
    assert said == ["Test window. Save, button", "Bold, check box, checked", "Name, edit, Anna", "Password, edit"], said

    answers = {"GetState": "   array [\n      uint32 1107297280\n      uint32 512\n   ]",    # (focusable, enabled ...)
               "GetLocalizedRoleName": '   string "check box"', "GetRole": "   uint32 7",
               "Accessible string:Name": '   variant       string "Bold"'}

    def run(cmd, **kw):
        out = next((v for k, v in answers.items() if all(p in " ".join(cmd) for p in k.split())), "")
        return subprocess.CompletedProcess(cmd, 0 if out else 1, out, "")
    bits = (1 << fr.ENABLED) | (1 << fr.CHECKED) | (1 << fr.CHECKABLE - 32 + 32)
    answers["GetState"] = "array [ uint32 %d uint32 %d ]" % (bits & 0xFFFFFFFF, bits >> 32)
    info = fr.atspi_info("unix:abstract=x", ":1.5", "/org/a11y/atspi/accessible/7", run)
    assert fr.describe(info) == "Bold, check box, checked", info
    answers["GetRole"] = "uint32 %d" % fr.PASSWORD_ROLE
    answers["GetLocalizedRoleName"] = 'string "password text"'
    answers["Accessible string:Name"] = 'variant string "PIN"'
    answers["Value string:CurrentValue"] = 'variant string "1234"'
    assert "1234" not in fr.describe(fr.atspi_info("x", ":1.5", "/o/7", run))


def check_read_units():
    """Reading by unit where you type (sentences.py): the character, word, line, sentence or paragraph at a place,
    and where the next / previous sentence starts (a sentence has no moving key in programs)."""
    from unhindered.sentences import UNITS, line_at, paragraph_at, sentence_step, unit_at
    t = "First line here.\nSecond one. Third bit!\n\nNew para starts. Ends."
    got = {u: t[slice(*unit_at(t, 20, u))] for u in UNITS}
    assert got == {"character": "o", "word": "Second", "line": "Second one. Third bit!", "sentence": "Second one.",
                   "paragraph": "First line here.\nSecond one. Third bit!"}, got
    assert t[slice(*paragraph_at(t, 45))] == "New para starts. Ends." and line_at("abc", 3) == (0, 3)
    assert t[sentence_step(t, 20, "next"):].startswith("Third bit!") and sentence_step(t, 20, "previous") == 0
    assert sentence_step(t, len(t) - 2, "next") is None and unit_at("", 0, "character") is None


def check_explore_walk():
    """Exploring a window (explore.py): next / previous in reading order, depth first, empty containers left out;
    out of and into an element; the window's own edges said, never a step outside it; a new window in front starts
    again at the keyboard focus; pressing acts on the current element; jumps to the next heading, button ... of the
    whole window."""
    from unhindered import explore
    from unhindered.focusread import describe

    class Tree:                                 # name -> (parent, [children]); "" names: unnamed containers
        def __init__(self, windows, focus):
            self.kids, self.up, self.front, self.focus_in, self.acted = {}, {}, windows[0], focus, []
            for root, tree in windows:
                self._add(root, tree)
            self.windows = dict(windows)

        def _add(self, node, kids):
            self.kids[node] = [k if isinstance(k, str) else k[0] for k in kids]
            for k in kids:
                name, sub = (k, []) if isinstance(k, str) else k
                self.up[name] = node
                self._add(name, sub)

        def root(self, focus):
            return self.front[0], self.focus_in.get(self.front[0], self.front[0])
        parent = lambda self, e: self.up.get(e)              # noqa: E731
        first = lambda self, e: (self.kids.get(e) or [None])[0]     # noqa: E731
        last = lambda self, e: (self.kids.get(e) or [None])[-1]     # noqa: E731

        def next(self, e):
            sib = self.kids.get(self.up.get(e), [])
            i = sib.index(e) + 1 if e in sib else len(sib)
            return sib[i] if i < len(sib) else None

        def prev(self, e):
            sib = self.kids.get(self.up.get(e), [])
            i = sib.index(e) - 1 if e in sib else -1
            return sib[i] if i >= 0 else None
        same = lambda self, a, b: a == b                     # noqa: E731

        def info(self, e):
            return {"name": "" if e.startswith("_") else e, "role": "x", "focusable": e == "_icon"}

        def act(self, e):
            self.acted.append(e)
            return "pressed"
        kind = lambda self, e: {"Title": "heading", "Group": "heading", "OK": "button", "Cancel": "button",   # noqa: E731
                                "Field": "field"}.get(e)
        focus = lambda self, e: True                         # noqa: E731
        rect = lambda self, e: (0, 0, 10, 10)                # noqa: E731

    form = ("Form", ["Title", ("_panel", [("_box", ["Name", "Field"]), "_icon", ("Group", ["Bold", "Italic"])]),
                     "OK", "Cancel"])
    other = ("Other", ["Hello"])
    t = Tree([form, other], {"Form": "Field"})
    walk = explore.Walk(t)
    out = explore.run(walk, "next")
    assert out["new"] and out["info"]["name"] == "Field"            # (starts at the focus, says it)
    seen = [explore.run(walk, "next")["info"]["name"] for _ in range(6)]
    assert seen == ["", "Group", "Bold", "Italic", "OK", "Cancel"], seen     # (the unnamed focusable icon is said)
    out = explore.run(walk, "next")
    assert out["edge"] == "next" and out["info"]["name"] == "Cancel"     # (the end: stays)
    back = [explore.run(walk, "previous")["info"]["name"] for _ in range(4)]
    assert back == ["OK", "Italic", "Bold", "Group"], back
    assert explore.run(walk, "parent")["info"]["name"] == "Form"    # (_panel is unnamed: out to the window)
    assert explore.run(walk, "parent")["edge"] == "parent"
    assert explore.run(walk, "child")["info"]["name"] == "Title"
    assert explore.run(walk, "first")["info"]["name"] == "Title"
    assert explore.run(walk, "previous")["info"]["name"] == "Form" and explore.run(walk, "previous")["edge"]
    explore.run(walk, "next")
    assert explore.run(walk, "activate")["done"] == "pressed" and t.acted == ["Title"]
    t.front = other                             # (another window in front: begins there)
    out = explore.run(walk, "next")
    assert out["new"] and out["info"]["name"] == "Other"
    assert explore.run(walk, "next")["info"]["name"] == "Hello"
    t.front = form
    assert explore.run(walk, "here")["info"]["name"] == "Field"
    # a table: a head group and a body group of rows (cells "r1c1" ...; the first row's cells are its headers)
    grid = ("Sheet", [("T", [("_head", [("R0", ["Name", "Age"])]),
                             ("_body", [("R1", [("C11", ["Anna"]), "C12"]), ("R2", ["C21", "C22"])])]), "After"])
    g = Tree([grid], {"Sheet": "Anna"})
    g.kind = lambda e: "table" if e == "T" else None                        # noqa: E731
    g.part = lambda e: "row" if e[:1] == "R" else "cell" if e in ("Name", "Age") or e[:1] == "C" else None   # noqa
    gw = explore.Walk(g)
    out = explore.run(gw, "cell right")         # (from the text inside a cell: that cell is where it starts)
    assert out["new"] and (out["row"], out["column"], out["header"], out["info"]["name"]) == (2, 2, "Age", "C12"), out
    assert explore.run(gw, "cell right")["edge"] == "cell right"
    out = explore.run(gw, "cell below")
    assert (out["row"], out["column"], out.get("header"), out["info"]["name"]) == (3, 2, None, "C22"), out
    assert explore.run(gw, "cell below")["edge"] == "cell below"
    assert [explore.run(gw, "cell above")["info"]["name"] for _ in range(2)] == ["C12", "Age"]   # (across groups)
    assert explore.run(gw, "cell above")["edge"] == "cell above"
    assert explore.run(gw, "cell left")["info"]["name"] == "Name"
    gw.here = "T"                               # (on the table itself: its first cell)
    assert explore.run(gw, "cell below")["info"]["name"] == "Name"
    gw.here = "After"
    assert explore.run(gw, "cell left")["none"] == "cell"           # (not in a table)
    out = explore.run(walk, "list heading")     # (a list of the window's headings, from its start)
    assert [w for w, _ in out["found"]] == ["Title, x", "Group, x"], out
    out = explore.run(walk, "go", out["found"][1][1])
    assert out["focused"] and walk.here == "Group" and explore.run(walk, "next")["info"]["name"] == "Bold"
    explore.run(walk, "here")
    out = explore.run(walk, "read on")      # (reading on from the focus: whole headings / fields, other text once)
    assert [p[0] for p in out["parts"]] == ["Field, x", "Group, x", "OK, x", "Cancel, x"], out["parts"]
    walk.here = "Form"
    assert [w for w, _ in walk.collect()] == ["Title, x", "Name", "Field, x", "Group, x", "OK, x", "Cancel, x"]
    t.kids["_box"] = ["Name", "Name2"]      # (a label, then its field named by it: said once)
    t.up["Name2"] = "_box"
    real_kind, real_info = t.kind, t.info
    t.kind = lambda e: "field" if e == "Name2" else real_kind(e)
    t.info = lambda e: {"name": "Name", "role": "edit", "value": "Anna"} if e == "Name2" else real_info(e)
    assert [w for w, _ in walk.collect()][:3] == ["Title, x", "Name, edit, Anna", "Group, x"]
    t.kids["_box"], t.kind, t.info = ["Name", "Field"], real_kind, real_info
    assert [w for w, _ in walk.collect(most=2)] == ["Title, x", "Name"]
    explore.run(walk, "here")
    assert explore.run(walk, "next heading")["info"]["name"] == "Group"      # (jumps, through the whole window)
    out = explore.run(walk, "next heading")
    assert out["none"] == "heading" and out["info"]["name"] == "Group"      # (none further: stays)
    assert explore.run(walk, "previous heading")["info"]["name"] == "Title"
    assert explore.run(walk, "next button")["info"]["name"] == "OK"
    assert explore.run(walk, "previous field")["info"]["name"] == "Field"
    assert describe({"name": "News", "role": "heading", "level": 2}) == "News, heading level 2"
    assert describe({"name": "", "role": "list", "items": 3}) == "list, 3 items"
    assert describe({"name": "", "role": "table", "rows": 2, "columns": 4}) == "table, 2 rows, 4 columns"

    def inside_panel(e):                        # (a web page in a browser: jumps stay in the page)
        while e is not None and e != "_panel":
            e = t.up.get(e)
        return e
    t.document = inside_panel
    walk.here = "OK"                            # (outside the page: its list still has the page's own only)
    assert [w for w, _ in walk.all_of("field")] == ["Field, x"]
    explore.run(walk, "here")                   # (Field, in the page)
    out = explore.run(walk, "next button")
    assert out["none"] == "button" and out["info"]["name"] == "Field"      # (OK / Cancel are the browser's own)
    assert explore.run(walk, "next heading")["info"]["name"] == "Group"
    # the built-in Explore pad: every option is a command the engine passes to the window
    from unhindered import pads
    from unhindered.engine import Engine
    for cell in pads.load()["Explore"]["cells"] + pads.load()["Web page"]["cells"]:
        for o in cell["options"]:
            got = pads.action(o)
            assert got is not None, o
            if got[0] == "do" and got[1] in ("explore", "read_unit"):
                assert got[2] and Engine.REQUESTS[got[1]] in ("explore", "read_unit"), got


def check_braille_display():
    """A braille display through BRLTTY (brailledisplay.py): a separate BRLTTY with its TTY driver on a
    pseudo-terminal stands in for the display (its own socket name, no screen or speech driver); what the display
    shows is read back from the terminal: the same cells as braille.translate (contracted here), panning forward
    starts at a word, back and home return; the display's keys (BrlAPI codes) pan and route."""
    if sys.platform != "linux" or not shutil.which("brltty"):
        raise Skip("needs Linux with BRLTTY (brltty)")
    import pty
    import select
    import subprocess
    from unhindered import braille, brailledisplay
    master, slave = pty.openpty()
    work = TMP / "brltty"
    for d in ("w", "u"):
        (work / d).mkdir(parents=True, exist_ok=True)
    host = ":%d" % (60 + os.getpid() % 30)
    p = subprocess.Popen(["brltty", "-n", "-e", "-q", "-f", "/dev/null", "-P", str(work / "pid"), "-b", "tt", "-d",
                          "serial:" + os.ttyname(slave), "-B", "lines=1,columns=40", "-x", "no", "-s", "no",
                          "-A", "host=%s,auth=none" % host, "-W", str(work / "w"), "-U", str(work / "u")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shown():
        out, end = b"", time.monotonic() + 0.6
        while time.monotonic() < end:
            if select.select([master], [], [], 0.1)[0]:
                out += os.read(master, 65536)
        screen = out.decode("utf8", "replace").split("\x1b[H\x1b[J")[-1]
        return "".join(c for c in screen if "\u2800" <= c <= "\u28ff")[:40]
    d = brailledisplay.Display(host=host, auth="none")
    try:
        for _ in range(30):                     # (BRLTTY takes a moment to start)
            if d.open():
                break
            time.sleep(0.2)
        assert d.width == 40, d.error
        shown()
        text = "Save, button. This is a longer sentence that does not fit on the display."
        cells = braille.translate(text, "en2")[0]
        d.show(cells)
        assert shown() == cells[:40], shown()
        assert d.pan(1) and cells[d.offset - 1] == "\u2800"        # (a word not cut)
        assert shown() == cells[d.offset:d.offset + 40].ljust(40, "\u2800")
        assert not d.pan(1)                     # (the end: stays)
        d.key(brailledisplay.KEY_TYPE_CMD | brailledisplay.HOME)
        assert d.offset == 0 and shown() == cells[:40]
        d.key(brailledisplay.KEY_TYPE_CMD | brailledisplay.FWINRT)
        assert d.offset > 0
        d.key(brailledisplay.KEY_TYPE_CMD | brailledisplay.FWINLT)
        assert d.offset == 0
        d.show(cells, at=45)                    # (a cursor in the second part: that part is shown)
        assert d.offset == 40 and shown() == cells[40:80].ljust(40, "\u2800")
        routed = []
        d.routed = routed.append
        d.key(brailledisplay.KEY_TYPE_CMD | brailledisplay.ROUTE | 5)
        assert routed == [45]                   # (the cell in the whole text: the second part is shown)
    finally:
        d.close()
        p.terminate()
        p.wait(5)
        os.close(master)
        os.close(slave)


def check_autostart():
    """"Start with the computer": Linux an autostart entry that starts the app hidden in the panel; Windows a value
    among the person's login programs (checks: a key of their own), the project folder in the command from source
    (a login entry has no working folder); unticked = gone."""
    from unhindered import system
    assert system.autostart_supported() is (system.PLATFORM in ("linux", "windows"))
    here = Path(__file__).resolve().parents[1]
    cmd = system.autostart_command(here)
    assert cmd[-1] == "--tray"
    if system.PLATFORM == "windows":
        import winreg
        assert "UnhinderedTests" in system.RUN_KEY                  # (never the person's real login programs)
        system.set_autostart(True, here)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, system.RUN_KEY) as k:
            value = winreg.QueryValueEx(k, system.RUN_NAME)[0]
        assert "--tray" in value and (system.FROZEN or str(here) in value), value
        system.set_autostart(False, here)
        system.set_autostart(False, here)                           # (twice: nothing to remove is fine)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, system.RUN_KEY) as k:
            try:
                winreg.QueryValueEx(k, system.RUN_NAME)
                raise AssertionError("still there")
            except FileNotFoundError:
                pass
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, system.RUN_KEY)
    elif system.PLATFORM == "linux":
        system.set_autostart(True, here)
        text = system.autostart_file().read_text()
        assert str(system.autostart_file()).startswith(str(TMP)) and "--tray" in text and "Path=%s" % here in text
        system.set_autostart(False, here)
        assert not system.autostart_file().exists()


def check_dictation_shared_microphone():
    """Dictation while voice commands listen: it uses the listener's open microphone (no second stream on the same
    device, which some sound systems refuse), keeps only what came while dictating, and says how it ended."""
    from unhindered import dictation, voice
    opened = []
    real = voice.open_microphone
    voice.open_microphone = lambda *a, **k: opened.append(a) or types.SimpleNamespace(stop=lambda: None,
                                                                                     close=lambda: None)
    try:
        lis = voice.Listener(commands=voice.Commands.__new__(voice.Commands))
        lis.stream = object()                   # (as if started: the microphone is open)
        d = dictation.Dictation(model="small", listener=lis)
        d.model = "small"
        lis._block(np.ones(1600, np.float32))   # before dictating: not kept
        d.start()
        assert not opened and lis.taps == [d._take], (opened, lis.taps)
        for _ in range(3):
            lis._block(np.full(1600, 0.1, np.float32))
        dictation.transcribe = lambda samples, model, language: "x" * len(samples)
        d.stop()
        for _ in range(100):
            if not d.working:
                break
            time.sleep(0.01)
        assert lis.taps == [] and d.done() == "x" * 4800 and d.result == "text", (lis.taps, d.result)
        d.start()
        d.stop()                                # nothing came: too short
        assert d.result == "short" and not opened
    finally:
        voice.open_microphone = real
        import importlib
        importlib.reload(dictation)


def check_dictation():
    """Dictation (dictation.py): sound from the microphone (a fake one playing synthetic Dutch and English speech)
    is kept while dictating and turned into text when stopped; the words come back (offline Whisper)."""
    from unhindered import dictation, speech, voice
    if not dictation.installed() or not speech.installed():
        raise Skip("no dictation model or voices in models/ (downloaded for builds, not kept in git)")
    import glob
    import sherpa_onnx
    tests = (("nl", "Ik ga morgen met de trein naar Amsterdam."), ("en", "The children are playing in the garden."))
    model = "small" if "small" in dictation.installed() else dictation.installed()[0]   # (what the app uses)
    assert dictation.clean("[muziek] Hallo *buzzer* wereld (applaus)") == "Hallo wereld"
    assert dictation.transcribe(np.zeros(32000, np.float32), model) == ""     # silence: nothing made up
    real = voice.open_microphone
    try:
        for lang, sentence in tests:
            d = speech.voices_dir() / speech.VOICES[lang][0]
            tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=glob.glob(str(d / "*.onnx"))[0],
                                                           tokens=str(d / "tokens.txt"),
                                                           data_dir=str(speech.voices_dir() / "espeak-ng-data"),
                                                           noise_scale=0.0, noise_scale_w=0.0),   # (the same sound
                num_threads=2)))                                                                   # every run)
            a = tts.generate(sentence, sid=0, speed=1.0)
            x = np.asarray(a.samples, np.float32)
            x = np.interp(np.arange(0, len(x), a.sample_rate / 16000), np.arange(len(x)), x).astype(np.float32)

            class FakeMic:
                def stop(self): pass
                def close(self): pass

            def fake_open(device, blocksize, take, x=x):
                for i in range(0, len(x), blocksize):           # the whole sentence arrives at once
                    take(x[i:i + blocksize])
                return FakeMic()
            voice.open_microphone = fake_open
            dic = dictation.Dictation(model=model, language=lang)
            dic.toggle()
            assert dic.recording and dic.done() is None
            dic.toggle()
            end = time.time() + 60
            while dic.working and time.time() < end:
                time.sleep(0.05)
            text = dic.done()
            words = lambda t: [w.strip(".,").lower() for w in t.split()]                # noqa: E731
            right = sum(w in words(text) for w in words(sentence))
            # (the pipeline is checked, not the model: Whisper small got ~10% of Dutch words wrong in tests)
            assert dic.error is None and right >= 0.7 * len(words(sentence)), (lang, text, dic.error)
            # "as heard": Dutch or English, whichever default was given; never another language
            for default in ("nl", "en"):
                assert dictation.detect_language(x, model, default) == lang, (lang, default)
            assert dic.done() is None                           # the text is given once
        assert dictation.detect_language(np.zeros(16000, np.float32), model, "en") == "en"   # nothing heard
    finally:
        voice.open_microphone = real


def check_migration():
    """The former name's folders are taken over once at the first start: settings copied (the old ones stay as a
    backup), data moved; a second start changes nothing."""
    from unhindered import system
    base = TMP / "migrate"
    old_cfg, old_data = base / "config" / system.OLD_APP, base / "data" / system.OLD_APP
    (old_cfg / "profiles").mkdir(parents=True)
    (old_cfg / "profiles" / "Default.toml").write_text("mode = 'screen'\n")
    (old_data / "sessions" / "20260101-000000").mkdir(parents=True)
    (old_data / "sessions" / "20260101-000000" / "meta.json").write_text("{}")
    real = system.config_dir, system.data_dir
    system.config_dir = lambda: base / "config" / system.APP
    system.data_dir = lambda: base / "data" / system.APP
    try:
        done = system.migrate()
        assert len(done) == 2, done
        assert (base / "config" / system.APP / "profiles" / "Default.toml").exists() and old_cfg.exists()
        assert (base / "data" / system.APP / "sessions" / "20260101-000000" / "meta.json").exists()
        assert not old_data.exists()
        assert system.migrate() == []
    finally:
        system.config_dir, system.data_dir = real


def check_colour_blind_palette():
    """The colour-blind safe status colours stay apart under simulated protan, deutan and tritan colour blindness
    (Machado et al. 2009, full severity; CIE76 delta E >= 30), where the standard green / red does not; the safe-zone
    maps follow the palette in use."""
    import itertools
    from unhindered.ui import theme
    sim = {"protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
           "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
           "tritan": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}

    def linear(c):
        v = np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)]) / 255
        return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)

    def lab(rgb):
        xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]) @ np.clip(rgb, 0, 1)
        f = np.cbrt(xyz / [0.95047, 1.0, 1.08883])
        return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])

    def closest(colours, kind):
        seen = [lab(np.array(sim[kind]) @ linear(c)) for c in colours]
        return min(np.linalg.norm(a - b) for a, b in itertools.combinations(seen, 2))
    assert all(closest(theme.PALETTES["colour-blind"], k) >= 30 for k in sim), \
        {k: closest(theme.PALETTES["colour-blind"], k) for k in sim}
    assert all(closest(theme.LIGHT_PALETTES["colour-blind"], k) >= 30 for k in sim)
    assert closest(theme.PALETTES["standard"], "deutan") < 20          # why the option exists
    from unhindered.ui import zones
    try:
        theme.set_palette("colour-blind")
        assert zones.colour(1.0).name() == theme.PALETTES["colour-blind"][0]
        assert zones.colour(0.0).name() == theme.PALETTES["colour-blind"][2]
    finally:
        theme.set_palette("standard")


def check_colour_filter():
    """The screen colour filter for colour blindness: identity is encoded as the display reports it, negative numbers
    in sign-magnitude form; outputs with a colour matrix are found; and the deutan correction makes green and red
    (the app's standard colours) further apart for deutan colour vision (simulated) than without the filter."""
    from unhindered import colourfilter as cf
    assert cf.ctm_words(np.eye(3))[:4] == [0, 1, 0, 0] and len(cf.ctm_words(np.eye(3))) == 18
    assert cf.ctm_words([[-0.5, 0, 0], [0, 0, 0], [0, 0, 0]])[:2] == [2 ** 31, 2 ** 31]     # sign bit + 0.5
    props = "eDP-1 connected primary 1920x1080+0+0\n\tCTM: 0 1 0 0\nHDMI-1 disconnected\n\tCTM: 0 1\n"
    assert cf.outputs_with_ctm(props) == ["eDP-1"]
    assert np.allclose(cf.matrix("off"), np.eye(3))

    def lab(rgb):
        xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]) @ np.clip(rgb, 0, 1)
        f = np.cbrt(xyz / [0.95047, 1.0, 1.08883])
        return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])

    def linear(c):
        v = np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)]) / 255
        return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    green, red = linear("#3fc27a"), linear("#ef5a5a")
    sim = np.array(cf.SIMULATE["deutan"])
    before = np.linalg.norm(lab(sim @ green) - lab(sim @ red))
    m = cf.matrix("deutan")
    after = np.linalg.norm(lab(sim @ np.clip(m @ green, 0, 1)) - lab(sim @ np.clip(m @ red, 0, 1)))
    assert after > before * 1.5, (before, after)


def check_config_roundtrip():
    """New settings survive saving and loading (rules, thresholds, voice, repeat, pads binding, a binding's name)."""
    cfg = config.load_config()
    cfg.update(thr_Brows_Up=0.3, face_rules=["Frown>Wink_Left"], scroll_speed=1.5, voice_on=True,
               bindings=[binding("Say:klik", "press_keys", "e", repeat=120, name='Type "e"'),
                         binding("Brows_Up_x2", "pad", "Numbers")])
    config.save_config(cfg)
    back = config.load_config()
    assert (back["thr_Brows_Up"], back["face_rules"], back["voice_on"]) == (0.3, ["Frown>Wink_Left"], True)
    assert [(b["trigger"], b["action"], b["keys"], b["repeat"], b["name"]) for b in back["bindings"]] == [
        ("Say:klik", "press_keys", "e", 120, 'Type "e"'), ("Brows_Up_x2", "pad", "Numbers", 0, "")], back["bindings"]


def check_calibration_restore():
    """A new calibration keeps the previous one; restoring swaps them, restoring again undoes it."""
    before = config.load_calibration()
    config.save_calibration(dict(before, right=22.0))
    assert config.load_calibration()["right"] == 22.0
    assert config.restore_calibration() and config.load_calibration()["right"] == before["right"]
    assert config.restore_calibration() and config.load_calibration()["right"] == 22.0
    config.restore_calibration()                # back to the start for the other checks
    assert config.load_calibration()["right"] == before["right"]


def check_pad_layout():
    """Pads are not only a grid: a cell can span columns and rows (a whole row of word suggestions), rows and columns
    can be added at any side with every cell staying where it was, a cell can show what was typed (a preview line
    when the pad covers the text). The head picks a wide cell anywhere along it; scanning skips the preview line;
    the preview follows letters, backspace and a picked word."""
    from unhindered import pads
    p = pads.clean({"name": "t", "cols": 3, "rows": 2, "cells": [
        {"label": "wide", "options": ["a"], "span": [2, 1]}, {"label": "b", "options": ["b"]},
        {"label": "c", "options": ["c"]}]})
    assert pads.layout(p)[0][:3] == [(0, 0, 1, 2), (0, 2, 1, 1), (1, 0, 1, 1)], pads.layout(p)[0]
    assert len(p["cells"]) == 5                 # (the places nobody covered: empty cells)
    pads.insert_row(p, 0)                       # a row at the top: everything moves down, nothing else changes
    assert p["rows"] == 3 and [w for w, c in zip(pads.layout(p)[0], p["cells"]) if c["label"] == "wide"] == [
        (1, 0, 1, 2)]
    pads.insert_col(p, 0)
    assert p["cols"] == 4 and pads.placed(p)[[c["label"] for *_, c in pads.placed(p)].index("wide")][:4] == (
        1, 1, 1, 2)
    first = next(i for i, c in enumerate(p["cells"]) if pads.layout(p)[0][i][:2] == (0, 0))
    pads.set_span(p, first, 4, 1)               # the top row one cell: a whole-width line
    assert pads.layout(p)[0][0] == (0, 0, 1, 4) and p["rows"] == 3
    pads.resize(p, 2, 3)                        # narrower: cut at the edge, the wide one shrinks with it
    assert pads.layout(p)[0][0] == (0, 0, 1, 2) and all(w is not None for w in pads.layout(p)[0])
    assert pads.clean({"name": "x", "cols": 2, "rows": 1, "cells": [{"label": "a", "options": [], "span": [5, 5],
                                                                     "kind": "typed"}]})["cells"][0]["span"] == [2, 1]
    # growing never takes out a cell with something in it (5x5: B4 spans B4-B5, then B3 asks for 3 rows)
    g = pads.clean({"name": "g", "cols": 5, "rows": 5, "cells": [{"label": "", "options": []} for _ in range(25)]})
    g["cells"][3 * 5 + 1] = {"label": "B4", "options": ["x"]}
    assert pads.set_span(g, 3 * 5 + 1, 1, 2) == []
    b3 = next(i for i, w in enumerate(pads.layout(g)[0]) if w and w[:2] == (2, 1))
    assert pads.set_span(g, b3, 1, 3) != [] and any(c["label"] == "B4" for c in g["cells"])
    assert pads.set_span(g, b3, 1, 1) == [] and pads.layout(g)[0][b3][:2] == (2, 1)
    # the built-in Keyboard: a preview line on top, a whole row of word suggestions
    kb = dict(pads.BUILTIN["Keyboard"], predict="nl")
    st = pads.PadState(kb, 0.0)
    words = kb_index("words")
    for fx in (-0.9, 0.0, 0.9):                 # the head anywhere along the word row: that one cell
        y = kb_fxy("words")[1]
        st.cell = None
        assert st._pick(fx, y) == words, (fx, st._pick(fx, y))
    cell = {c["label"]: i for i, c in enumerate(kb["cells"])}
    for lab, k in (("tuv", 2), ("mno", 2), ("mno", 2)):         # v o o
        st._do((cell[lab], k), 0, 1.0)
    assert st.view(1.0)["typed"] == "voo"
    st._do((cell["␣ ⌫ ⏎"], 1), 0, 1.0)          # backspace
    assert st.typed_text == "vo"
    st._do((cell["mno"], 2), 0, 1.0)
    st._do((words, 0), 0, 1.0)                  # a suggestion: the whole word and a space
    assert st.typed_text == "voor ", st.typed_text
    v = st.view(1.0)
    assert v["kinds"][kb_index("typed")] == "typed" and v["where"][words] == [5, 0, 1, 3], v["where"][words]
    scan = pads.PadState(pads.clean(dict(pads.BUILTIN["Keyboard"], scan="rows")), 0.0)
    assert 0 not in scan.scan_rows() and scan.row_cells(0) == [], scan.scan_rows()     # (nothing to pick there)


def check_word_suggestions_quality():
    """Word suggestions in any program, as a phone keyboard: the apostrophe form of a word typed without one first
    ("cant" -> "can't", "im" -> "I'm"); a slip of a finger or a common misspelling still finds the word ("teh",
    "omdta", "definately" is in the English list itself); Dutch and English ranked together by how likely each is
    from the words typed before and the word itself; a language set by hand is the only one; quick once built."""
    from unhindered import wordpredict as wp
    wp.warm()
    s = wp.suggestions
    en = ["the", "weather", "is", "really", "nice", "today"]
    nl = ["het", "weer", "is", "echt", "mooi", "vandaag"]
    for typed, want in (("cant", "can't"), ("dont", "don't"), ("im", "I'm"), ("thats", "that's"),
                        ("definately", "definitely"), ("teh", "the"), ("becuase", "because")):
        assert s(typed, en, "auto", "nl")[0] == want, (typed, s(typed, en, "auto", "nl"))
    for typed, want in (("omdta", "omdat"), ("eigelijk", "eigenlijk"), ("volgnede", "volgende")):
        assert s(typed, nl, "auto", "en")[0] == want, (typed, s(typed, nl, "auto", "en"))
    assert s("wi", en, "auto", "nl")[0] == "with" and s("wi", nl, "auto", "en")[0] == "wil", (
        s("wi", en, "auto", "nl"), s("wi", nl, "auto", "en"))
    assert "can't" in s("cant", nl, "auto", "nl")[:2]                 # (an English word in Dutch text: still found)
    assert not any(w in ("with", "will") for w in s("wi", en, "nl", "en")), s("wi", en, "nl", "en")
    assert s("Hel", [], "en", "nl")[:3] == ["Help", "Held", "Hell"] and s("HEL", [], "en", "nl")[0] == "HELP", (
        s("Hel", [], "en", "nl"), s("HEL", [], "en", "nl"))      # (capitals follow what was typed; no shorter
    assert s("thhe", en, "auto", "nl")[0] == "the", s("thhe", en, "auto", "nl")     # word while longer ones fit)
    # the sentence so far: the word before ranks what usually follows it; right after a word, what comes next
    assert s("h", nl, "auto", "nl", ctx="ik")[0] == "heb" and s("", en, "auto", "nl", ctx="thank")[0] == "you"
    assert s("", en, "auto", "nl", ctx=wp.START) == [] and s("y", en, "auto", "nl", ctx="thank")[0] == "you"
    assert s("", en, "auto", "nl", ctx="i")[0] == "don't" and s("d", en, "auto", "nl", ctx=wp.START)[:1] == ["do"], \
        (s("", en, "auto", "nl", ctx="i"), s("d", en, "auto", "nl", ctx=wp.START))
    assert wp.context("Hallo. ") == wp.START and wp.context("") == wp.START and wp.context("ik ") == "ik"
    assert wp.context("Can’t ") == "can't" and wp.context("wat, ") is None and wp.context(None) is None
    # the person's own words (opt in): typed twice, a name is suggested; once is not enough (a typo); kept in a file
    import tempfile
    from pathlib import Path
    folder = Path(tempfile.mkdtemp())
    mine = wp.Personal(folder / "my-words.json")
    mine.learn("Wouterina", "met")
    assert "Wouterina" not in s("Wou", nl, "auto", "nl", mine=mine)
    mine.learn("wouterina", "met")
    mine.learn("abc123")                        # (digits: never learned)
    assert "Wouterina" in s("Wou", nl, "auto", "nl", mine=mine)[:3], s("Wou", nl, "auto", "nl", mine=mine)
    assert s("Wout", nl, "auto", "nl", mine=mine)[0] == "Wouterina", s("Wout", nl, "auto", "nl", mine=mine)
    assert "wouterina" in s("", nl, "auto", "nl", ctx="met", mine=mine)[:3], s("", nl, "auto", "nl", ctx="met", mine=mine)
    mine.save()
    back = wp.Personal(folder / "my-words.json")
    assert back.listing() == [("wouterina", 2)], back.listing()
    back.forget("wouterina")
    assert back.listing() == [] and back.follows("met") == {}
    # where the word before comes from: the keyboard's own line (not known after a click), the reported text
    from unhindered.keytyping import Word
    kw = Word()
    for ch in "ik h":
        kw.feed(ch, 0)
    assert kw.text == "h" and kw.before == "ik ", (kw.text, kw.before)
    kw.reset()
    kw.feed("h", 0)
    assert kw.before is None
    # a password field: its typing is never followed (shown masked, or by its role)
    from unhindered.caret import AtspiTyping as TypingEcho
    assert TypingEcho._secret(types.SimpleNamespace(bus=None), None, "••") is True
    # two words before: what follows them weighs in ("i want" -> to)
    assert s("", en, "en", "en", ctx="want", ctx2="i want")[0] == "to" and wp.context2("Ik heb ") == "ik heb"
    assert wp.context2("wat, ik ") is None and wp.context2("Hallo. Ik ") == wp.START + " ik"
    # autocorrect (a finished word): clear misspellings and missing apostrophes; never a real word (also a rare one,
    # a Dutch compound no list has, or a word right in the other language), a name, a chat word or an own word
    fix = wp.correction
    for typed, ctx, want in (("teh", None, "the"), ("dont", "i", "don't"), ("im", wp.START, "I'm"), ("hte", "in", "the"),
                             ("becuase", "it", "because"), ("definately", "is", "definitely"), ("jsut", "i", "just"),
                             ("seperate", "a", "separate"), ("goverment", "the", "government"),
                             ("thier", "with", "their")):
        assert fix(typed, en, "auto", "nl", ctx) == want, (typed, fix(typed, en, "auto", "nl", ctx))
    for typed, ctx, want in (("omdta", "later", "omdat"), ("misschein", wp.START, "misschien"),
                             ("eigelijk", "is", "eigenlijk")):
        assert fix(typed, nl, "auto", "en", ctx) == want, (typed, fix(typed, nl, "auto", "en", ctx))
    for typed, ctx in (("its", "and"), ("were", wp.START), ("well", "oh"), ("moped", "a"), ("flung", "he"),
                       ("Bas", "with"), ("lol", None), ("btw", None), ("alot", "thanks")):
        assert fix(typed, en, "auto", "nl", ctx) is None, (typed, fix(typed, en, "auto", "nl", ctx))
    for typed, ctx in (("prei", "de"), ("gekust", "heeft"), ("ijskoffie", "een"), ("rekenfout", "een"),
                       ("Amsterdam", "naar"), ("ofzo", "koffie"), ("lekker", "echt"), ("wordt", "ik")):
        assert fix(typed, nl, "auto", "en", ctx) is None, (typed, fix(typed, nl, "auto", "en", ctx))
    mine.learn("Wouterinaa"); mine.learn("Wouterinaa")
    assert fix("wouterinaa", nl, "auto", "nl", None, mine=mine) is None
    import time as _t
    start = _t.perf_counter()
    for word in ("becuase", "vandaach", "tomorow", "misschein", "x"):
        s(word, en + nl, "auto", "nl")
    # ~0.05 s each alone; the budget leaves room for a loaded computer, an index rebuilt per lookup takes seconds
    assert _t.perf_counter() - start < 0.75, _t.perf_counter() - start


def check_suggestion_pick_keys():
    """Picking a word suggestion is an ordinary binding (any gesture, sound, word, key or switch): a key bound to it is
    taken from other programs only while suggestions show (Alt+1 or F1 keeps its own use otherwise), picks only
    then, and also works with tracking off (typing with the head pointer switched off); a gesture bound to it too."""
    F1 = 59
    bs = [binding("Key:f1", "pick_suggestion", "2"), binding("Kiss", "pick_suggestion", "1")]
    for on in (True, False):
        e = engine(bs, lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 30 <= n < 40 else {}), mode="joystick",
                   virtual=True)
        e.keys = keys = FakeKeys(lambda n: {F1} if 10 <= n < 14 or 50 <= n < 54 else set())
        time.sleep(0.5)                         # (a busy computer: the real clock runs ahead of the virtual one)
        if not on:
            e.set_on(False)
        picks = []
        run(e, 24, lambda n, e: picks.extend(r for r in e.requests if r[0] == "pick"))
        e.requests.clear()
        assert picks == [] and all(g == [] for g in keys.grabs), (on, picks, keys.grabs)   # (not suggesting)
        e.suggesting = True
        run(e, 40, lambda n, e: (picks.extend(r for r in e.requests if r[0] == "pick"), e.requests.clear()))
        assert keys.grabs[-1] == [(F1,)], keys.grabs
        assert sorted(picks) == [("pick", "1"), ("pick", "2")], (on, picks)   # the kiss and F1, once each
        e.suggesting = False
        run(e, 2)
        assert keys.grabs[-1] == [], keys.grabs # (let go when they are gone)


def check_suggest_head():
    """Choosing a word suggestion with the head: while suggestions show, the first is lit; each suggest_head_deg of
    head turn to the right lights the next, left the one before; turning on past the last keeps it lit and moves the
    edge along (turning back moves the light at once); the pointer holds still meanwhile; a binding with keys "lit"
    asks for the lit one. Off (the default): nothing is lit and the pointer moves."""
    def script(n):
        yaw = 0.0 if n < 20 else 4.0 if n < 30 else 8.0 if n < 40 else 30.0 if n < 50 else 25.0
        return (yaw, 0.0, {"mouthPucker": 0.9} if 60 <= n < 75 else {})
    for head in (True, False):
        e = engine([binding("Kiss", "pick_suggestion", "lit")], script, smoothing_off=True, suggest_head=head,
                   suggest_head_deg=4.0)
        seen, picks = {}, []

        def each(n, e):
            if n == 5:
                e.suggesting, e.suggest_count = True, 5
            seen[n] = (e.suggest_lit, e.frozen)
            picks.extend((r, e.suggest_lit) for r in e.requests if r[0] == "pick")
            e.requests.clear()
        run(e, 80, each)
        if not head:
            assert all(lit is None for lit, _ in seen.values()) and not seen[35][1], seen[35]
            continue
        assert [seen[n][0] for n in (10, 25, 35, 45, 55)] == [0, 1, 2, 4, 3], [seen[n] for n in (10, 25, 35, 45, 55)]
        assert seen[35][1] and seen[55][1], "the pointer should hold still while choosing"
        assert picks == [(("pick", "lit"), 3)], picks


def check_ghost_hands():
    """The hand recogniser sometimes sees a hand in the face (two "Left" hands on the face with both hands down): a
    "hand" whose points all lie inside the face outline and that is smaller than the face is left out; a real hand
    in front of the face (reaching past it) and a hand beside it stay; the same hand found twice counts once."""
    from unhindered.gestures import real_hands
    face = [(0.5 + 0.12 * math.cos(a), 0.45 + 0.16 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 40)]

    def hand(cx, cy, size, side="Left"):
        pts = [(cx + size * math.cos(a) * r, cy + size * math.sin(a) * r)
               for a, r in zip(np.linspace(0, 2 * math.pi, 21), np.linspace(0.2, 1.0, 21))]
        return (side, None, 0.0, [types.SimpleNamespace(x=x, y=y, z=0.0) for x, y in pts])
    ghost, twin = hand(0.48, 0.47, 0.05), hand(0.485, 0.475, 0.05)
    in_front, beside = hand(0.5, 0.45, 0.2), hand(0.85, 0.6, 0.08, "Right")
    got = real_hands([ghost, twin, in_front, beside], face, 640 / 480)
    assert got == [in_front, beside], [h[3][0] for h in got]
    assert real_hands([ghost], None) == [ghost]             # (no face known: nothing to compare with)
    assert len(real_hands([beside, hand(0.852, 0.602, 0.08)], face)) == 1


def check_quick_pick():
    """Picking a word suggestion with a plain gesture is as quick as a pad's option: seen in a few frames in a row
    picks (a 0.2 s kiss, within 4 frames of its start), not after the usual ~0.25 s confirmation; once per kiss; only
    while suggestions show (else the usual confirmation: the short kiss does nothing)."""
    def script(n):
        return (0.0, 0.0, {"mouthPucker": 0.9} if 20 <= n < 26 or 50 <= n < 70 else {})
    for showing in (True, False):
        e = engine([binding("Kiss", "pick_suggestion", "1")], script, smoothing_off=True)
        picks = []

        def each(n, e):
            if n == 2:
                e.suggesting, e.suggest_count = showing, 5
            picks.extend(n for r in e.requests if r[0] == "pick")
            e.requests.clear()
        run(e, 80, each)
        if showing:
            assert len(picks) == 2 and picks[0] - 20 <= 4 and picks[1] - 50 <= 4, picks
        else:                                   # (no suggestions: the usual confirmation; the short kiss is too short)
            assert len(picks) == 1 and picks[0] - 50 >= 6, picks


def check_quick_pick_counted():
    """A gesture bound to picking a suggestion AND to a count (raise the eyebrows once = pick 1, 3 times = pick 2):
    no quick pick on the first raise (it waits to see whether more follow), the count acts. Two texts on one gesture
    (two "type text" bindings) are typed one after the other in binding order, never mixed; two picks at the same
    moment are two requests (the window acts on the first; the strip is gone for the second)."""
    from unhindered.keynames import CODES
    def brows(n):
        return (0.0, 0.0, {"browInnerUp": 0.8} if n in range(20, 25) or n in range(30, 35) or n in range(40, 45)
                else {})
    e = engine([binding("Brows_Up", "pick_suggestion", "1"), binding("Brows_Up_x3", "pick_suggestion", "2")], brows,
               smoothing_off=True)
    picks = []

    def each(n, e):
        if n == 2:
            e.suggesting, e.suggest_count = True, 5
        picks.extend(r for r in e.requests if r[0] == "pick")
        e.requests.clear()
    run(e, 90, each)
    assert picks == [("pick", "2")], picks
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 20 <= n < 40 else {})    # noqa: E731
    run(engine([binding("Kiss", "type_text", "ab"), binding("Kiss", "type_text", "cd")], kiss, smoothing_off=True), 70)
    names = {v: k for k, v in CODES.items()}
    typed = "".join(names.get(c, "?") for f, c, d in EVENTS if d)
    assert typed == "abcd", typed
    e = engine([binding("Kiss", "pick_suggestion", "1"), binding("Kiss", "pick_suggestion", "2")], kiss,
               smoothing_off=True)
    picks = []
    run(e, 60, each)
    assert sorted(picks) == [("pick", "1"), ("pick", "2")], picks


def check_pad_lock():
    """While an option gesture is held, the pad stays on the cell where it started (outline and letter), even if the
    head moves to another cell; afterwards it follows the head again. Cells are sticky near their border."""
    from unhindered import pads
    st = pads.PadState(pads.BUILTIN["Keyboard"], 0.0)
    abc, defc = kb_fxy("abc"), kb_fxy("def")       # head (fx, fy) at the cells abc and def
    t, out, seen = 0.0, [], []
    for k in range(60):                             # 2 s: wink from 0.5 s to 1.2 s, head to def from 0.7 s
        t = k / 30
        head = defc if t >= 0.7 else abc
        on = {"Wink_Left"} if 0.5 <= t < 1.2 else set()
        out += st.feed(t, *head, on, set(), set())
        seen.append((round(t, 2), st.view(t)["cell"]))
    during = {c for tt, c in seen if 0.5 <= tt < 1.2}
    after = seen[-1][1]
    assert during == {kb_index("abc")} and after == kb_index("def"), "cell during the press %s, after %s" % (
        during, after)
    assert len(out) == 1 and out[0][1] == [[pads.char_codes("a")[0]]], out
    st = pads.PadState(pads.BUILTIN["Keyboard"], 0.0)
    y = kb_fxy("abc")[1]
    st.feed(0.0, kb_fxy("abc")[0], y, set(), set(), set())
    st.feed(0.1, -0.30, y, set(), set(), set())    # 0.05 of a cell past the border to def: still abc
    assert st.cell == kb_index("abc"), st.cell
    st.feed(0.2, -0.10, y, set(), set(), set())    # well into def
    assert st.cell == kb_index("def"), st.cell


def check_voice_recenter():
    """A voice Recenter in Desktop mode: the head now becomes the centre (pointer to the screen middle), and the live
    view built every frame (as the app does) does not crash (it did: the centre was None in the middle of a frame)."""
    class FakeVoice:
        def events(self):
            return ["Say:recenter"] if N[0] == 40 else []

        def held(self):
            return None
    e = engine([binding("Say:recenter", "recenter")], lambda n: (9.0, -4.0, {}), mode="screen")
    e.voice = FakeVoice()
    live = []
    run(e, 60, lambda n, e: live.append(e.live()))
    before, after = live[30], live[-1]
    assert abs(before["yaw"] - 9.0) < 0.5 and abs(after["yaw"]) < 0.5 and abs(after["pitch"]) < 0.5, (before, after)


def check_double_gap():
    """Doubles: a held kiss with one misread frame is no double; two kisses with 2 really relaxed frames between are
    a double (a quick double kiss); a kiss read just under its line for 0.1 s is the same kiss (the profile's
    repeat_gap, default 0.12 s; also in the shown count), for 0.17 s it counts again."""
    import types
    import numpy as np
    from unhindered.gestures import Gestures
    from unhindered.gestures import REPEAT_GAP

    def frames(pattern):                    # 1 = kissing, 0 = relaxed, 2 = just under the line; 30 fps
        g = Gestures(None, hands=False)
        g.speed_gate = 0
        g.repeat_gap = REPEAT_GAP
        fired = []
        for i, k in enumerate(pattern):
            import inspect
            names = set(__import__("re").findall(r'b\["(\w+)"\]', inspect.getsource(__import__("unhindered.gesturenames", fromlist=["x"]))))
            bs = [types.SimpleNamespace(category_name=n, score=({1: 0.9, 2: 0.35}.get(k, 0.0) if n == "mouthPucker" else 0.0)) for n in names]
            g(np.zeros((4, 4, 3), np.uint8), g.t0 + 1 + i / 30, bs, None)
            if "Kiss_x2" in g.events:
                fired.append(i)
            counted[0] = max(counted[0], g.counts(g.t0 + 1 + i / 30).get("Kiss", 1))
        return fired
    counted = [1]
    assert frames([0] * 5 + [1] * 8 + [0] + [1] * 20) == [], "one misread frame made a double"
    assert frames([0] * 5 + [1] * 8 + [0] * 2 + [1] * 20) == [5 + 8 + 2 + 1], frames([0] * 5 + [1] * 8 + [0] * 2 + [1] * 20)
    assert frames([0] * 5 + [1] * 8 + [0] * 25 + [1] * 20) == [], "0.83 s apart is two singles, not a double"
    assert frames([0] * 5 + [1] * 36 + [0] * 6 + [1] * 20) == [5 + 36 + 6 + 1], "a 1.2 s first kiss is half a double"
    assert frames([0] * 5 + [1] * 60 + [0] * 6 + [1] * 20) == [], "a 2 s hold is no half of a double"
    counted[0] = 1
    assert frames([0] * 5 + [1] * 8 + [2] * 3 + [1] * 20) == [] and counted[0] == 1, \
        "a kiss just under its line for 0.1 s counted as a second one"
    assert frames([0] * 5 + [1] * 8 + [2] * 5 + [1] * 20) == [5 + 8 + 5 + 1], "0.17 s under the line is a double"


def check_every_action():
    """Every binding action, fired by a voice command in the middle of a frame (held for a while, then let go), in
    every mode, with the face lost for a moment, while the live view is built every frame as the app does: no
    crash (a voice Recenter crashed the app's live view before). The magnifier is a fake (never the real desktop)."""
    from unhindered import magnifier
    from unhindered.bindings import ACTIONS
    class FakeMag:
        on = False

        def __init__(self, *a, **k): pass
        def toggle(self, *a): pass
        def set_zoom(self, *a): pass
        def off_if_ours(self): pass
    real, magnifier.Magnifier = magnifier.Magnifier, FakeMag
    class FakeVoice:
        def events(self):
            return ["Say:x"] if N[0] in (10, 40) else []

        def held(self):
            return "Say:x" if 10 <= N[0] < 25 or 40 <= N[0] < 44 else None
    keys = {"keys": "a", "press_keys": "a", "pad": "Keyboard"}
    FRAME_S[0] = 1 / 120
    try:
        for mode in ("screen", "joystick", "direct", "gestures"):
            for action in ACTIONS:
                e = engine([binding("Say:x", action, keys.get(action, ""))],
                           lambda n: None if 15 <= n < 18 or 41 <= n < 43 else (6.0 * (n % 7 - 3), 2.0, {}), mode=mode)
                e.voice = FakeVoice()
                try:
                    run(e, 55, lambda n, e: e.live())
                except Exception as ex:
                    raise AssertionError("%s in %s mode: %s: %s" % (action, mode, type(ex).__name__, ex)) from ex
    finally:
        FRAME_S[0] = 1 / 30
        magnifier.Magnifier = real


def _recording(folder, protocol, steps, extra=None, seed=0):
    """A synthetic recording like the app's (meta.json + frames.npz, no pictures). steps: (name, seconds, yaw,
    pitch) at 30 fps; while a step names a gesture, mouthFunnel is raised (the "gesture"); "Nod" swings the pitch;
    "relax+" is a rest step in which the gesture is still held (stored as "relax")."""
    import json
    rng = np.random.default_rng(seed)
    names = ["_neutral", "browInnerUp", "eyeBlinkLeft", "eyeBlinkRight", "jawOpen", "mouthFunnel", "mouthPucker",
             "mouthSmileLeft", "mouthSmileRight"]
    rows = []
    for name, secs, yaw, pitch in steps:
        for i in range(int(secs * 30)):
            rows.append((name, i / 30, yaw, pitch))
    n = len(rows)
    t = np.arange(n) / 30.0
    B = rng.normal(0.05, 0.02, (n, len(names))).clip(0, 1)
    P = np.zeros((n, 6))
    for k, (name, since, yaw, pitch) in enumerate(rows):
        P[k, :2] = yaw + rng.normal(0, 0.2), pitch + rng.normal(0, 0.2)
        if name not in ("relax", "wait", "Nod"):
            B[k, names.index("mouthFunnel")] = (0.7 if name == "relax+" else min(1.0, since * 3) * 0.7) + rng.normal(0, 0.03)
        if name == "Nod":
            P[k, 1] += 6 * np.sin(2 * np.pi * 1.5 * since)
    L = np.tile(rng.uniform(0.3, 0.7, (1, 478, 3)), (n, 1, 1)) + rng.normal(0, 0.001, (n, 478, 3))
    L[:, 10, 1], L[:, 152, 1] = 0.3, 0.7                # forehead and chin: the face height
    folder.mkdir(parents=True)
    np.savez(folder / "frames.npz", t=t, step=np.array([r[0].rstrip("+") for r in rows]), since=np.array([r[1] for r in rows]),
             blendshapes=B, pose=P, landmarks=L.astype(np.float32))
    meta = dict(protocol=protocol, blendshape_names=names, image_size=[640, 480], centre=[0.0, 0.0],
                plan=[[s[0], s[1], "centre"] for s in steps], completed_steps=len(steps), posture={})
    meta.update(extra or {})
    (folder / "meta.json").write_text(json.dumps(meta))


def check_virtual_camera():
    """The camera picture as a webcam for meeting programs (virtualcam.py): the format block is laid out as Linux's
    struct v4l2_format (I420 output), the device is found by its name, and frames go out as I420 of the right size
    (a fake device: nothing real is opened); a dark frame when it stops."""
    import struct
    from unhindered import virtualcam as vc
    fmt = vc.format_struct(640, 480)
    assert len(fmt) == 208 and vc.VIDIOC_S_FMT == 0xC0D05605
    assert struct.unpack_from("<I", fmt, 0)[0] == vc.BUF_TYPE_VIDEO_OUTPUT
    w, h, pix, field, bpl, size = struct.unpack_from("<6I", fmt, 8)
    assert (w, h, pix, field, bpl, size) == (640, 480, struct.unpack("<I", b"YU12")[0], 1, 640, 640 * 480 * 3 // 2)
    sysfs = TMP / "sysfs"
    for n, name in (("video0", "HP TrueVision HD Camera"), ("video7", vc.LABEL)):
        (sysfs / n).mkdir(parents=True)
        (sysfs / n / "name").write_text(name + "\n")
    with as_linux():
        assert vc.find_device(sysfs) == "/dev/video7" and vc.find_device(TMP / "nothing") is None
    out = TMP / "fake-video7"                   # (a file stands in for the device: a pipe would fill up and wait)
    calls = []
    cam = vc.VirtualCamera("/dev/video7", ioctl=lambda fd, req, arg: calls.append((req, len(arg))),
                           opener=lambda path: os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC))
    cam.write(np.zeros((481, 641, 3), np.uint8))          # odd sizes: made even for 4:2:0
    frame = 640 * 480 * 3 // 2
    assert calls == [(vc.VIDIOC_S_FMT, 208)] and out.stat().st_size == frame and cam.size == (640, 480)
    cam.blank()
    assert out.stat().st_size == 2 * frame
    cam.close()
    # sharper while sending (the camera opens at 1280x720), and the hands drawn into the picture
    assert vc.camera_size({"virtual_camera": "on"}) == (1280, 720)
    # the earlier single choice converts into on + background + demo parts
    from unhindered import config
    before = config.CONFIG.read_text() if config.CONFIG.exists() else None
    try:
        for old, want in (("mesh", ("black", True, True)), ("picture", ("picture", False, False)),
                          ("picture_mesh", ("picture", True, True))):
            config.CONFIG.parent.mkdir(parents=True, exist_ok=True)
            config.CONFIG.write_text('virtual_camera = "%s"\n' % old)
            cfg = config.load_config()
            got = (cfg["vcam_background"], cfg["vcam_mesh"], cfg["vcam_hands"])
            assert cfg["virtual_camera"] == "on" and got == want, (old, got)
    finally:
        config.CONFIG.write_text(before) if before is not None else config.CONFIG.unlink()
    assert vc.camera_size({"virtual_camera": "off"}) == (640, 480)
    img = np.zeros((720, 1280, 3), np.uint8)
    hand = [types.SimpleNamespace(x=0.5 + 0.01 * (k % 5), y=0.5 + 0.02 * (k // 5)) for k in range(21)]
    vc.draw_hand(img, hand)
    assert img.any() and not img[:300].any()            # drawn where the hand is, nowhere else
    # subtitles: what is recognised, along the bottom only (any letters: drawn with Qt)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() or QApplication([])       # (fonts need the application)
    assert qt is not None
    img = np.full((720, 1280, 3), 90, np.uint8)
    vc.caption(img, "Wenkbrauwen omhoog ×2; Rechterhand: één vinger")
    assert (img[:600] == 90).all() and (img[-40:] != 90).any() and img[-40:].max() > 200, "no subtitles"


def check_finished_recordings():
    """Only recordings known to have run to their end are learned from: a cued one with every step done, a game with
    every round played out; one stopped early, a game round broken off, or one that never noted it, is not."""
    from unhindered.collect import finished
    plan = [["relax", 3, ""], ["Kiss", 3, ""]]
    assert finished(dict(protocol="face", plan=plan, completed_steps=2))
    assert not finished(dict(protocol="face", plan=plan, completed_steps=1))
    assert not finished(dict(protocol="chain"))                     # (no note of it)
    assert finished(dict(protocol="game", rounds=[{"complete": True}]))
    assert finished(dict(protocol="game", rounds=[{"t_start": 1, "t_end": 2}]))
    assert not finished(dict(protocol="game", rounds=[{"t_start": 1, "t_end": 2, "unfinished": True}]))
    assert not finished(dict(protocol="game", rounds=[{"complete": False}])) and not finished(dict(protocol="game"))


def check_face_quality():
    """How well each face region is seen (facequality.py): measured per frame from the picture (numbers only), a
    region in shadow is called dark and poor while a well-lit one is good; the face's shape comes out as a 478-point
    mesh; without light numbers (an older recording) a region with no results is "not measured"."""
    import types
    from unhindered import facequality as fq
    from unhindered.conditions import DEFAULT
    idx, lines = fq.regions()
    assert set(idx) == set(fq.REGIONS) and len(lines) > 2000
    # a face filling the middle of a 640x480 picture: the eyes in shadow, the rest well lit and textured
    rng = np.random.default_rng(0)
    frame = (120 + rng.normal(0, 30, (480, 640, 3))).clip(0, 255).astype(np.uint8)
    pts = np.zeros((478, 2))
    for k, r in enumerate(fq.REGIONS):
        centre = {"left_eye": (0.6, 0.4), "right_eye": (0.4, 0.4), "brows": (0.5, 0.33), "mouth": (0.5, 0.65),
                  "rest": (0.5, 0.5)}[r]
        spread = 0.25 if r == "rest" else 0.04
        pts[idx[r]] = np.array(centre) + rng.uniform(-spread, spread, (len(idx[r]), 2))
    for r in ("left_eye", "right_eye"):
        xy = pts[idx[r]] * [640, 480]
        x0, y0 = xy.min(0).astype(int)
        x1, y1 = xy.max(0).astype(int) + 1
        frame[y0:y1, x0:x1] = 15
    lm = [types.SimpleNamespace(x=float(x), y=float(y)) for x, y in pts]
    light = fq.region_light(frame, lm)
    assert len(light) == 3 * len(fq.REGIONS) and light[0] < fq.DARK and light[3 * 4] > fq.DIM, light
    folder = TMP / "quality" / "20260101-090000"
    _recording(folder, "face_neutral", [("relax", 4, 0, 0)], seed=6)
    f = dict(np.load(folder / "frames.npz", allow_pickle=True))
    n = len(f["t"])
    f["light"] = np.tile(light, (n, 1))
    np.savez(folder / "frames.npz", **f)
    a = fq.analyse(folder, "", DEFAULT)
    assert a["mesh"].shape == (478, 3) and a["measured_light"]
    assert a["regions"]["left_eye"]["level"] == 2 and "dark" in a["regions"]["left_eye"]["reasons"], a["regions"]
    assert a["regions"]["brows"]["level"] == 0, a["regions"]["brows"]
    del f["light"]
    np.savez(folder / "frames.npz", **f)
    assert fq.analyse(folder, "", DEFAULT)["regions"]["rest"]["level"] is None
    # a gesture that moves the mouth points: played from relaxed to held, clear, the mouth moving most, eyes still
    ref = fq.mean_shape(np.tile(rng.uniform(0, 1, (1, 478, 3)), (5, 1, 1)))
    train = TMP / "quality" / "20260101-100000"
    _recording(train, "face", [("relax", 3, 0, 0), ("Smile", 3, 0, 0)] * 2, seed=7)
    f = dict(np.load(train / "frames.npz", allow_pickle=True))
    steps = [str(s) for s in f["step"]]
    L = np.array([ref + rng.normal(0, 0.002, ref.shape) for _ in steps])
    held = np.where(np.array(steps) == "Smile")[0]
    L[np.ix_(held, idx["mouth"], [0])] += 0.15
    f["landmarks"] = (L / [640 / 480, 1, 640 / 480]).astype(np.float32)
    np.savez(train / "frames.npz", **f)
    s = fq.gesture_shape("Smile", [train], ref)
    regions, level, best = fq.gesture_summary(s)
    assert level == 0 and best >= fq.CLEAR and max(regions, key=lambda r: regions[r][0]) == "mouth", (regions, best)
    assert "left_eye" not in regions, regions


def check_research_tools_load():
    """The older research tools (the Training page's research recordings with Experimental on, --gaze-test,
    --learn-clicks) have no checks of their own: each module still loads, every research recording the Training page
    starts through --collect is one the command line accepts, and the click learner answers without a calibration
    instead of failing."""
    import contextlib
    import importlib
    import io
    from unhindered import cli
    from unhindered.ui import sessions
    for m in ("collect", "collect_chain", "collect_dots", "collect_follow", "collect_split", "collect_face",
              "gazetest", "gazenet", "clicklearn", "overlay", "games"):
        importlib.import_module("unhindered." + m)
    own = ("face_try", "own", "eyes_ir")                    # (recorded in the app itself, not through --collect)
    for key in sessions.RESEARCH:
        if key not in own:
            assert cli.settings(["--collect", key])[1].collect == key, key
    from unhindered import clicklearn
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        clicklearn.run()
    assert "calibration" in out.getvalue() or "clicks" in out.getvalue(), out.getvalue()


def check_region_picker():
    """Picking a part of the screen to read (text from the screen): a drag gives that rectangle in the picture's
    pixels (display scaling 2 here); by keyboard an arrow puts a box in the middle, arrows move it, Shift + arrows
    size it, Enter reads it; Esc cancels. The instructions are announced to screen readers."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QKeyEvent, QMouseEvent
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from unhindered.ui import badge, screentext
    screen = app.primaryScreen()
    pic = np.zeros((screen.geometry().height() * 2, screen.geometry().width() * 2, 3), np.uint8)

    def picker():
        got = []
        p = screentext.RegionPicker(pic, screen, 2.0)
        p.done.connect(got.append)
        return p, got

    def key(p, k, mods=Qt.NoModifier):
        p.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))

    def mouse(p, kind, x, y):
        b = Qt.LeftButton
        e = QMouseEvent(kind, QPointF(x, y), QPointF(x, y), b, b if kind != QEvent.MouseButtonRelease else Qt.NoButton,
                        Qt.NoModifier)
        {QEvent.MouseButtonPress: p.mousePressEvent, QEvent.MouseMove: p.mouseMoveEvent,
         QEvent.MouseButtonRelease: p.mouseReleaseEvent}[kind](e)
    said, real = [], badge.announce
    badge.announce = lambda w, words, assertive=False: said.append(words)
    try:
        p, got = picker()
        p.show()
        assert said and "Enter reads it" in said[0], said
        mouse(p, QEvent.MouseButtonPress, 100, 50)
        mouse(p, QEvent.MouseMove, 300, 150)
        mouse(p, QEvent.MouseButtonRelease, 300, 150)
        assert [(r.x(), r.y(), r.width(), r.height()) for r in got] == [(200, 100, 402, 202)], got
        p, got = picker()
        key(p, Qt.Key_Return)                               # (nothing picked yet: Enter does nothing)
        assert got == []
        key(p, Qt.Key_Right)
        first = p._rect()
        c = p.rect().center()
        assert abs(first.center().x() - c.x()) <= 1 and abs(first.center().y() - c.y()) <= 1
        key(p, Qt.Key_Right)
        key(p, Qt.Key_Down, Qt.AltModifier)
        key(p, Qt.Key_Right, Qt.ShiftModifier)
        r = p._rect()
        assert (r.x() - first.x(), r.y() - first.y()) == (p.STEP, p.FINE) and r.width() == first.width() + p.STEP, r
        key(p, Qt.Key_Enter)
        assert len(got) == 1 and (got[0].x(), got[0].width()) == (2 * r.x(), 2 * r.width()), got
        p, got = picker()
        key(p, Qt.Key_Left)
        key(p, Qt.Key_Escape)
        assert got == [None]
    finally:
        badge.announce = real


def check_face_model_fit():
    """Fitting the face model to a person (facemodel.fit / learn) on a synthetic face recording, every expression with
    its own blendshape pattern, plus an everyday recording with blinks: every expression is recognised on the half it
    did not learn from; a frame of each expression reads as that one only, a relaxed face as none, the eyebrows with a
    kiss as both (combinations); both eyes closing, one more than the other, is no wink (the blink gate); an open
    mouth's head movement is learned; learn() saves the model where the tracker reads it."""
    import json
    from unhindered import collect, facemodel as fm
    from unhindered.facemodel import FaceModel
    from types import SimpleNamespace as NS
    rng = np.random.default_rng(11)
    names = ["_neutral", "browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
             "cheekSquintLeft", "cheekSquintRight", "eyeBlinkLeft", "eyeBlinkRight", "eyeSquintLeft", "eyeSquintRight",
             "jawOpen", "mouthLeft", "mouthPucker", "mouthRight", "mouthSmileLeft", "mouthSmileRight"]
    look = {"Brows_Up": {"browInnerUp": 0.8, "browOuterUpLeft": 0.6, "browOuterUpRight": 0.6},
            "Frown": {"browDownLeft": 0.7, "browDownRight": 0.7},
            "Kiss": {"mouthPucker": 0.9}, "Smile": {"mouthSmileLeft": 0.8, "mouthSmileRight": 0.8,
                                                    "cheekSquintLeft": 0.4, "cheekSquintRight": 0.4},
            "Wink_Left": {"eyeBlinkLeft": 0.9, "eyeSquintLeft": 0.5, "cheekSquintLeft": 0.3},
            "Wink_Right": {"eyeBlinkRight": 0.9, "eyeSquintRight": 0.5, "cheekSquintRight": 0.3},
            "Mouth_Left": {"mouthLeft": 0.8}, "Mouth_Right": {"mouthRight": 0.8}, "Mouth_Open": {"jawOpen": 0.8}}

    def frame(shape, noise=0.03):
        x = rng.normal(0.05, noise, len(names)).clip(0, 1)
        for n, v in shape.items():
            x[names.index(n)] = v + rng.normal(0, noise)
        return x
    sessions = TMP / "facefit-sessions"
    saved = collect.SESSIONS
    collect.SESSIONS = sessions
    before = fm.PATH.read_bytes() if fm.PATH.exists() else None     # (learn() saves where every later check reads)
    try:
        rows = []
        for _ in range(2):
            for g in fm.CLASSES[1:]:
                rows += [("relax", i / 30, {}) for i in range(60)] + [(g, i / 30, look[g]) for i in range(90)]
        rows += [("relax", i / 30, {}) for i in range(60)]
        n = len(rows)
        B = np.array([frame(shape if since >= 0.3 else {}) for _, since, shape in rows])
        P = np.zeros((n, 6))
        P[:, :2] = rng.normal(0, 0.1, (n, 2))
        for k, (step, since, _) in enumerate(rows):
            if step == "Mouth_Open" and since >= 0.3:
                P[k, 1] += 3.0                                  # (opening the mouth lifts the head 3 degrees)
        face = sessions / "20260101-100000"
        face.mkdir(parents=True)
        np.savez(face / "frames.npz", t=np.arange(n) / 30.0, step=np.array([r[0] for r in rows]),
                 since=np.array([r[1] for r in rows]), blendshapes=B, pose=P)
        steps = [[g, 3.0, "centre"] for g in fm.CLASSES]
        (face / "meta.json").write_text(json.dumps(dict(protocol="face", blendshape_names=names, plan=steps,
                                                        completed_steps=len(steps), posture={})))
        day = sessions / "20260101-090000"                      # everyday use: relaxed, with lopsided blinks
        day.mkdir(parents=True)
        E = np.array([frame({"eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.45, "eyeSquintLeft": 0.5, "cheekSquintLeft": 0.3, "eyeSquintRight": 0.25} if k % 20 == 0 else {}) for k in range(1800)])
        np.savez(day / "frames.npz", t=np.arange(1800) / 30.0, step=np.array(["play"] * 1800), blendshapes=E,
                 pose=np.zeros((1800, 6)))
        (day / "meta.json").write_text(json.dumps(dict(protocol="game", blendshape_names=names, rounds=[{"complete": True}],
                                                       completed_steps=1, posture={})))
        model, report = fm.fit(face, neutral=[])
        assert "Recognised" in report, report
        acc = dict(zip(fm.CLASSES, model["accuracy"]))
        assert all(acc[c] >= 0.9 for c in fm.CLASSES), acc
        assert "blink_w" in model, "no blink gate"
        m = FaceModel(m=model)

        def on(shape):
            st = m.strengths([NS(category_name=k, score=float(v)) for k, v in zip(names, frame(shape, 0.01))])
            return fm.decide(st) | ({"Mouth_Open"} if st["Mouth_Open"] >= 0.5 else set())
        for g in fm.CLASSES[1:]:
            assert on(look[g]) == {g}, (g, on(look[g]))
        assert on({}) == set(), on({})
        assert on({**look["Brows_Up"], **look["Kiss"]}) == {"Brows_Up", "Kiss"}       # (two at once)
        assert not on({"eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.45, "eyeSquintLeft": 0.5, "cheekSquintLeft": 0.3, "eyeSquintRight": 0.25}) & set(fm.WINKS)     # (a blink is no wink)
        dx, dy = m.shift_of(["Mouth_Open"])
        assert abs(dy - 3.0) < 0.3 and abs(dx) < 0.3, (dx, dy)
        assert fm.learn().startswith("Fitted to you from 20260101-100000"), "learn"
        saved_model = FaceModel(fm.PATH)
        assert saved_model.ready and saved_model.session == "20260101-100000"
        bad = sessions / "20260101-110000"                       # a face recording missing an expression: refused
        bad.mkdir()
        np.savez(bad / "frames.npz", t=np.arange(90) / 30.0, step=np.array(["Kiss"] * 90),
                 since=np.arange(90) / 30.0, blendshapes=B[:90], pose=P[:90])
        (bad / "meta.json").write_text(json.dumps(dict(protocol="face", blendshape_names=names, plan=[["Kiss", 3]],
                                                       completed_steps=1, posture={})))
        assert fm.learn(bad).startswith("Could not fit: the recording has no settled frames for relax"), fm.learn(bad)
    finally:
        collect.SESSIONS = saved
        if before is None:
            fm.PATH.unlink(missing_ok=True)
        else:
            fm.PATH.write_bytes(before)


def check_gesture_maps_and_tryout():
    """Maps for trained gestures (gesturemaps) and the try-out analysis (tryfit) on synthetic recordings: an
    expression held at several head directions gets a map that is reliable where it was trained and empty far away;
    a nod is detected at its directions; a try-out candidate is recognised in its second round, the relaxed face
    is not, and everyday use counts no false starts."""
    from unhindered import collect, gesturemaps, tryfit
    from unhindered.conditions import DEFAULT
    from unhindered.facemodel import ZONE_PITCH, ZONE_YAW
    sessions = TMP / "maps-sessions"
    saved = collect.SESSIONS, gesturemaps.SESSIONS, tryfit.SESSIONS
    collect.SESSIONS = gesturemaps.SESSIONS = tryfit.SESSIONS = sessions
    try:
        steps = []
        for yaw, pitch in ((0, 0), (-15, 0), (15, 0), (0, 10), (0, -10)):
            steps += [("relax", 3, yaw, pitch), ("Mouth_O", 3, yaw, pitch)] * 2
        _recording(sessions / "20260101-100000", "gesture_train", steps, {"train": "Mouth_O"})
        got = gesturemaps.fit("", "Mouth_O", DEFAULT)
        assert got.startswith("Mouth_O: ") and float(got.split()[1].rstrip("%")) >= 90, got
        m = gesturemaps.load("", "Mouth_O")
        grid = m["grid"]
        assert grid.shape == (len(ZONE_PITCH), len(ZONE_YAW))
        centre = grid[list(ZONE_PITCH).index(0.0), list(ZONE_YAW).index(0.0)]
        assert centre >= 0.8 and np.isnan(grid[-1, 0]), (centre, grid[-1, 0])     # far up-left: no data
        nods = [("relax", 2, 0, 0), ("Nod", 2.5, 0, 0), ("relax", 2, -15, 0), ("Nod", 2.5, -15, 0)]
        _recording(sessions / "20260101-110000", "gesture_train", nods, {"train": "Nod"}, seed=1)
        got = gesturemaps.fit("", "Nod", DEFAULT)
        assert got == "Nod: 2 of 2 tries detected", got
        assert gesturemaps.fit("", "Shake", DEFAULT).startswith("no training")
        # the expression held through the rests (only the first rest relaxed): those rests are no relaxed face;
        # measured against a relaxed-face recording they are left out, and the map still comes out right
        held_rests = [("relax", 3, 0, 0)] + [("Jaw_Left", 3, 0, 0), ("relax+", 3, 0, 0)] * 4
        _recording(sessions / "20260101-090000", "face_neutral", [("relax", 30, 0, 0)], seed=4)
        _recording(sessions / "20260101-140000", "gesture_train", held_rests, {"train": "Jaw_Left"}, seed=5)
        got = gesturemaps.fit("", "Jaw_Left", DEFAULT)
        assert float(got.split()[1].rstrip("%")) >= 85 and "left out" in got, got
        # the relaxed face every map compares against, and all maps made again with it
        assert gesturemaps.neutral_for("", DEFAULT)[0].name == "20260101-090000"
        assert gesturemaps.neutral_for("Desk", DEFAULT) == (None, None)        # none recorded in that condition
        assert gesturemaps.trained("") == ["Jaw_Left", "Mouth_O", "Nod"], gesturemaps.trained("")
        again = gesturemaps.refit_all("", DEFAULT)
        assert len(again) == 3 and again[0].startswith("Jaw_Left: "), again
        tries = [("wait", 1, 0, 0)] + [("relax", 3, 0, 0), ("Mouth_O", 3, 0, 0)] * 2 + [("relax", 3, 0, 0)]
        _recording(sessions / "20260101-120000", "face_try", tries, seed=2)
        _recording(sessions / "20260101-130000", "everyday", [("relax", 60, 0, 0)], seed=3)
        out, heads, minutes = tryfit.analyze(sessions / "20260101-120000")
        res = {r["name"]: r for r in out}
        assert res["Mouth_O"]["recognised"] >= 0.9 and "relax" not in res["Mouth_O"]["confused"], res
        assert res["Mouth_O"]["everyday_per_min"] == 0 and abs(minutes - 1.0) < 0.05, (res, minutes)
    finally:
        collect.SESSIONS, gesturemaps.SESSIONS, tryfit.SESSIONS = saved


def check_calibration_flow():
    """Calibration from start to end: edges with their mouth steps, far reach, tilts; turning the wrong way, too
    little, a mouth that barely opens and a reach short of the edge are refused; "as far as I can" (skip) takes what
    you reach; the result keeps clicks learned before and drops the internal "limited" list."""
    from unhindered.calibration import Calibration
    from unhindered.mouthcal import CLICK_KEYS
    c, t = Calibration(), [0.0]

    def at(yaw=0.0, pitch=0.0, mouth=0.0, roll=0.0):
        for _ in range(20):
            t[0] += 1 / 30
            c.feed(yaw, pitch, mouth, roll, -0.5, t[0])
    assert c.confirm() is None                  # nothing seen yet
    c.feed(None, None, None, None, t=t[0])
    assert c.confirm() is None and c.msg        # no face
    at(2.0, 1.0); assert c.confirm()            # centre
    at(2.0, 1.0, 0.1); assert c.confirm() is None and "mouth" in c.msg     # barely opened
    at(2.0, 1.0, 0.6); assert c.confirm()
    at(8.0); assert c.confirm() is None         # "left" turned right: refused
    at(0.0); assert c.confirm() is None         # left by 2 deg only: refused
    at(-18.0); assert c.confirm(); at(-18.0, 0.0, 0.6); assert c.confirm()
    at(17.0); assert c.confirm(); at(17.0, 0.0, 0.6); assert c.confirm()
    at(2.0, 9.0); assert c.confirm(); at(2.0, 9.0, 0.6); assert c.confirm()
    at(2.0, -1.5); assert c.skip(); at(2.0, -1.5, 0.6); assert c.confirm()     # down: as far as I can
    assert c.phase == "reach"
    at(-10.0); assert c.confirm() is None       # less than the left edge
    at(-25.0); assert c.confirm()
    at(22.0); assert c.confirm()
    assert c.skip()                             # up: the screen edge
    assert c.skip()                             # down: the screen edge
    assert c.phase == "tilt"
    at(2.0, 1.0, 0.0, -2.0); assert c.confirm() is None     # tilted too little
    at(3.0, 1.0, 0.0, -12.0); assert c.confirm()
    at(1.0, 1.0, 0.0, 11.0); assert c.confirm()
    assert c.done and c.confirm() is None
    g = c.got
    assert abs(g["centre_yaw"] - 2.0) < 1e-6 and abs(g["left"] + 20.0) < 1e-6 and abs(g["right"] - 15.0) < 1e-6
    assert abs(g["up"] - 8.0) < 1e-6 and g["down"] < 0 and g["limited"] == ["down"]
    assert g["reach_up"] == g["up"] and abs(g["reach_left"] + 27.0) < 1e-6 and abs(g["eye_look_centre"] + 0.5) < 1e-6
    assert abs(g["tilt_left_roll"] + 12.0) < 1e-6 and abs(g["tilt_left_dyaw"] - 1.0) < 1e-6
    old = {CLICK_KEYS[0]: 0.5}
    res = c.result(old)
    assert "limited" not in res and res[CLICK_KEYS[0]] == 0.5 and "mouth_open_centre" in res


def check_handpad():
    """Hand touchpad: a pinch takes the pointer after PINCH_S, a frame without it does not drop it; absolute mode
    maps the safe zone onto the screen (mirrored); a pinch turning into an OK presses where the pinch was; relative
    mode goes on from where the pointer is, by hand_gain."""
    from unhindered import handpad as hp
    cfg = dict(hand_mode="absolute", hand_gain=1.0, hand_zone_left=0.1, hand_zone_right=0.1, hand_zone_top=0.1,
               hand_zone_bottom=0.1)

    def hand(x, y, shape="Pinch"):              # x, y in the camera image (not mirrored); thumb and index tips there
        pts = [types.SimpleNamespace(x=x, y=y, z=0.0) for _ in range(21)]
        return dict(points=pts, shapes={shape}, gesture=None, score=0.0, count=None, side="Right")
    pad, t, dt, wh = hp.HandPad(), 0.0, 1 / 30, (1000, 500)
    assert pad.zone_map(0.1, 0.9, cfg) == (0.0, 1.0) and pad.zone_map(0.5, 0.5, cfg) == (0.5, 0.5)
    assert pad.names(hand(0.5, 0.5)) == {"Pinch", "Right_Pinch"}
    pos, _ = pad([hand(0.5, 0.5)], t, dt, cfg, wh)
    assert pos is None                          # not yet: PINCH_S
    for _ in range(30):
        t += dt
        pos, down = pad([hand(0.3, 0.5)], t, dt, cfg, wh)    # image x 0.3 = mirrored 0.7 = right part of the screen
    assert pos is not None and not down and abs(pos[0] - 0.75 * 999) < 15 and abs(pos[1] - 0.5 * 499) < 15, pos
    t += dt
    assert pad([], t, dt, cfg, wh)[0] is not None           # one frame without the pinch: still on
    held = pos
    for k in range(1, 4):                       # the fingers start opening: still read as a pinch, the hand shifts
        t += dt
        pad([hand(0.3 - 0.01 * k, 0.5)], t, dt, cfg, wh)
    pressed_at = None
    for i in range(12):                         # then the OK, the hand shifting on
        t += dt
        pos, down = pad([hand(0.27 - 0.01 * i, 0.5, "OK")], t, dt, cfg, wh)
        pressed_at = pressed_at or (down and pos)
    assert pressed_at and abs(pressed_at[0] - held[0]) < 5, (pressed_at, held)    # where the pinch was
    assert down and pos[0] > pressed_at[0] + 40     # held down, the pointer follows the hand (a drag) from there
    for _ in range(20):
        t += dt
        pos, down = pad([], t, dt, cfg, wh)
    assert pos is None and not down             # let go
    rel, t = hp.HandPad(), 0.0
    cfg.update(hand_mode="relative", hand_gain=2.0)
    for i in range(50):                         # still, then 0.1 of the image to the left = right on the screen
        t += dt
        x = 0.5 - 0.1 * min(max(i - 10, 0), 20) / 20
        pos, _ = rel([hand(x, 0.5)], t, dt, cfg, wh, pointer=lambda: (100.0, 100.0))
    want = 100 + 0.1 / 0.8 * 999 * 2.0          # (share of the safe zone x screen width x gain)
    assert abs(pos[0] - want) < 20 and abs(pos[1] - 100) < 5, (pos, want)


def check_calibration_small_side():
    """Calibration: a right side of 3.4 deg after a left side of 26 is first questioned, a second confirm keeps it;
    turning further instead is taken at once. A normal right side (15 deg) is taken at once."""
    from unhindered.calibration import Calibration
    def until_right(right_values):
        c, t = Calibration(), [0.0]
        def at(yaw, pitch=0.0, mouth=0.0):
            for _ in range(20):
                t[0] += 1 / 30
                c.feed(yaw, pitch, mouth, 0.0, None, t[0])
        steps = [(0.0, 0.0), (-26.0, 0.0)]
        for yaw, pitch in steps:                    # centre and left, each with its mouth step
            at(yaw, pitch); c.confirm(); at(yaw, pitch, 0.6); c.confirm()
        out = []
        for v in right_values:
            at(v)
            out.append(c.confirm() is not None)
        return out, c.got.get("right")
    assert until_right([3.4, 3.4]) == ([False, True], 3.4), until_right([3.4, 3.4])
    assert until_right([3.45, 3.55])[0] == [False, True], until_right([3.45, 3.55])     # a small wobble
    ok, right = until_right([3.4, 14.0])
    assert ok == [False, True] and abs(right - 14.0) < 1e-6, (ok, right)
    assert until_right([15.0])[0] == [True]


def check_pad_by_voice():
    """A pad opened by voice (no face binding at all) still sees its option gestures and types; an option gesture
    also bound to tracking on/off types and leaves tracking on."""
    from unhindered.keynames import CODES
    class FakeVoice:
        def events(self):
            return ["Say:keyboard"] if N[0] == 20 else []

        def held(self):
            return None
    def script(n):
        return (*kb_at("abc"), {"eyeBlinkLeft": 0.9} if 50 <= n < 56 else {"mouthPucker": 0.9} if 80 <= n < 86 else {})
    e = engine([binding("Say:keyboard", "pad", "Keyboard"), binding("Kiss", "tracking_toggle")], script, smoothing_off=True)
    e.voice = FakeVoice()
    states = []
    run(e, 110, lambda n, e: states.append((e.pad is not None, e.on)))
    typed = [c for f, c, d in EVENTS if d and c != CODES["shift"]]
    assert typed[:1] == [CODES["a"]], "typed %s" % typed
    assert all(on for _, on in states), "tracking went off"
    assert states[-1][0], "the pad closed"


def check_voice_files():
    """Voice commands: names that differ only in punctuation keep their own takes; a damaged commands.json loads
    as empty instead of failing."""
    import tempfile
    import numpy as np
    from unhindered import voice
    d = Path(tempfile.mkdtemp(dir=TMP))
    c = voice.Commands(d)
    c.set_takes("a b", "a b", [np.full((10, 4), 1.0)] * 3)
    c.set_takes("a-b", "a-b", [np.full((10, 4), 9.0)] * 3)
    c2 = voice.Commands(d)
    assert float(c2.items["a b"]["takes"][0][0, 0]) == 1.0 and float(c2.items["a-b"]["takes"][0][0, 0]) == 9.0
    c2.remove("a-b")
    assert len(voice.Commands(d).items["a b"]["takes"]) == 3
    for bad in ("[]", "null", '{"klik": 3}', '{"klik": {"takes": "3"}}'):
        (d / "commands.json").write_text(bad)
        voice.Commands(d)


def check_quick_single_beside_double():
    """One gesture opens and closes a pad and, done twice, another one (Brows_Up -> Orca, Brows_Up_x2 -> NVDA): quick
    raises more than a second apart each open or close the first pad, also when shorter than SINGLE_HOLD_S; twice
    quickly opens the other one and never the first; a long raise acts at once and not again when let go."""
    from unhindered import pads
    bs = [binding("Brows_Up", "pad", "Orca"), binding("Brows_Up_x2", "pad", "NVDA")]
    more = dict(mode="gestures", virtual=True, repeat_gap=0.2, repeat_timing=json.dumps({"Brows_Up": {"pause": 0.5}}))

    def seen(raises, frames, bindings=bs):
        up = {n for a, length in raises for n in range(a, a + length)}
        out = []

        def each(n, e):
            now = e.pad.pad["name"] if e.pad is not None else ""
            if not out or out[-1][1] != now:
                out.append((n, now))
        run(engine(bindings, lambda n: (0.0, 0.0, {"browInnerUp": 0.8} if n in up else {}), **more), frames, each)
        return out
    second = round(1 / FRAME_S[0])
    q = round(0.35 * second)                    # a quick raise
    gap = round(1.6 * second)
    got = seen([(20 + k * gap, q) for k in range(6)], 20 + 6 * gap + second)
    assert [name for _, name in got] == ["", "Orca", "", "Orca", "", "Orca", ""], got
    twice = seen([(20, q), (20 + q + round(0.3 * second), q)], 20 + 3 * second)
    assert [name for _, name in twice] == ["", "NVDA"], twice
    held = seen([(20, 2 * second)], 20 + 4 * second)
    assert [name for _, name in held] == ["", "Orca"] and held[1][0] - 20 < second, held
    two = seen([(20, q), (20 + q + round(0.3 * second), q)], 20 + 3 * second,
               [bs[0], binding("Brows_Up_x3", "pad", "NVDA")])       # (a count nobody bound: nothing)
    assert [name for _, name in two] == [""], two
    step = q + round(0.3 * second)
    for count in (3, 4, 6, 10):                 # (nor when it is a multiple of a bound one)
        many = seen([(20 + k * step, q) for k in range(count)], 20 + count * step + 3 * second)
        assert [name for _, name in many] == [""], (count, many)
    pads.PATH.unlink(missing_ok=True)


def check_exact_counts():
    """A count acts only when it is exactly the bound one, for everything that can be counted: with "once" and "twice"
    bound, 3, 4 and 10 times do nothing (counting used to start again at the highest bound count); an action that
    lasts with the gesture starts at the second one without waiting and only once."""
    scripts = {"Kiss": "mouthPucker", "Smile": ("mouthSmileLeft", "mouthSmileRight"), "Brows_Up": "browInnerUp",
               "Mouth_Open": None}
    second = 30                                 # frames, on a clock of its own (nothing is waited for)
    q, step = round(0.3 * second), round(0.6 * second)

    def counts(name, times, bs):
        up = {n for k in range(times) for n in range(20 + k * step, 20 + k * step + q)}
        keys = scripts[name]
        keys = (keys,) if isinstance(keys, str) else keys or ()
        face = lambda n: (0.0, 0.0, {k: 0.9 for k in keys} if n in up else {})     # noqa: E731

        def extra(n, e):
            if name == "Mouth_Open":
                e.tracker.mouth = 1.0 if n in up else 0.0       # (read in the next frame)
        real, FRAME_S[0] = FRAME_S[0], 0.0
        try:
            e = engine(bs, face, mode="joystick")
            start = time.monotonic()
            e.clock = lambda: start + N[0] / second
            e.t_prev = e.clock()
            run(e, 20 + times * step + 2 * second, extra)
        finally:
            FRAME_S[0] = real
        return tuple(len([1 for f, c, d in EVENTS if d and c == code]) for code in (0x110, 0x111))
    for name in scripts:
        bs = [binding(name, "left_tap"), binding(name + "_x2", "right_tap")]
        got = {t: counts(name, t, bs) for t in (1, 2, 3, 4, 10)}
        assert got == {1: (1, 0), 2: (0, 1), 3: (0, 0), 4: (0, 0), 10: (0, 0)}, (name, got)
    lasting = [binding("Kiss_x2", "right_click")]
    assert counts("Kiss", 2, lasting) == (0, 1) and counts("Kiss", 6, lasting) == (0, 1)
    # moments: voice commands and nods (found once, not held); a marker as a dial goes round
    for name, gap, acts in (("Say:clack", he.VOICE_GAP_S, 0), ("Nod", he.NOD_GAP_S, 0), ("Shake", he.NOD_GAP_S, 0),
                            ("Marker_1_Turn_Left", he.TURN_GAP_S, 2)):
        for times, want in ((1, [name]), (2, [name + "_x2"]), (4, [name + "_x2"] * acts), (10, None)):
            e = engine([binding(name, "left_tap"), binding(name + "_x2", "right_tap")], lambda n: (0.0, 0.0, {}))
            series, out = {}, []
            for k in range(times):
                out += e._moment_counts([name], k * gap / 2, gap, series)
            out += e._moment_counts([], times * gap + 1, gap, series)
            assert out == ([name + "_x2"] * (5 if acts else 0) if want is None else want), (name, times, out)
            e.close()


def check_pad_options_like_bindings():
    """A pad cell's option does what a binding does: a mouse button or keys held for as long as the option's gesture
    is, a press repeated, scrolling; pressed once and toggled as before. The dialogs offer the same actions."""
    from unhindered import actions, pads
    from unhindered.bindings import ACTIONS
    for a in ACTIONS:                           # every action <-> its option, with its repeat
        o = actions.option(a, "a" if a != "pad" else "Numbers", 100)
        back = actions.from_option(o)
        assert back is not None and back[0] == a, (a, o, back)
        if a in actions.REPEATS:
            assert back[2] == 100 and pads.action(o)[0] == "do", (o, back)

    def script(n):
        faces = {}
        if 20 <= n < 26 or 33 <= n < 39:
            faces["browInnerUp"] = 0.8
        if 80 <= n < 140:
            faces["eyeBlinkLeft"] = 0.9
        return (*ABC, faces)

    def events(option):
        pads.save({"Keyboard": pads.clean(dict(pads.BUILTIN["Keyboard"], cells=[
            dict(c, options=[option]) if c["label"] == "abc" else c for c in pads.BUILTIN["Keyboard"]["cells"]]))})
        try:
            run(engine([binding("Brows_Up_x2", "pad", "Keyboard")], script, virtual=True, smoothing_off=True,
                       **SOON), 170)            # (the engine's clock one frame per frame: a busy computer changes nothing)
        finally:
            pads.PATH.unlink(missing_ok=True)
        return list(EVENTS)
    held = events(actions.option("left_click"))
    assert [d for _, c, d in held if c == 0x110] == [1, 0] or [d for _, c, d in held if c == 0x110] == [True, False], held
    down, up = [f for f, c, _ in held if c == 0x110]
    assert 80 <= down <= 90 and 138 <= up <= 150, held
    once = [f for f, c, d in events(actions.option("left_tap")) if c == 0x110 and d]
    assert len(once) == 1, once
    many = [f for f, c, d in events(actions.option("left_tap", "", 100)) if c == 0x110 and d]
    assert len(many) >= 5, many
    toggled = [d for _, c, d in events(actions.option("left_toggle")) if c == 0x110]
    assert len(toggled) == 2 and toggled[0], toggled       # (down; let go when the engine stops)


def check_single_twice():
    """Only 'Kiss -> left click (press)' bound: two kisses close together click twice (the second was swallowed as
    the half of a double nobody bound). With 'Kiss twice' bound too, the second kiss is the double instead."""
    def script(n):
        return (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 25 or 37 <= n < 57 else {})
    def clicks(bs):
        run(engine(bs, script, mode="joystick", virtual=True), 80)      # (frame time, not this computer's speed)
        return [f for f, c, d in EVENTS if d and c == 0x110]
    two = clicks([binding("Kiss", "left_tap")])
    assert len(two) == 2, "clicks at %s" % two
    both = clicks([binding("Kiss", "left_tap"), binding("Kiss_x2", "right_tap")])
    assert len(both) == 0, "single clicks with the double bound: %s" % both     # first: too short for a single


class FakeKeys:
    """A keyboard for the engine: which keys are down per frame (script n -> set of Linux key codes); records what
    the engine asks to take from other programs."""
    def __init__(self, script):
        self.script, self.grabs, self.trigger_codes = script, [], set()

    def set_triggers(self, combos):
        self.grabs.append(sorted(tuple(c) for c in combos))

    def keys_down(self, codes):
        return set(codes) & self.script(N[0])

    def typing(self, ignore=()):
        return False

    def pressed(self):
        return False


def check_wayland_pointer():
    """On Wayland the pointer cannot be warped: desktop mode places it with a virtual absolute pointer (uinput
    ABS_X / ABS_Y over the whole screen), and the last place it was put stands in for reading it."""
    from unhindered import outputs, system
    assert system.wayland({"XDG_SESSION_TYPE": "wayland"}) == (system.PLATFORM == "linux")
    assert not system.wayland({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"})
    if system.PLATFORM != "linux":
        raise Skip("uinput: Linux only")
    import fcntl
    asked, sent = [], []
    real_ioctl, real_write, real_size = fcntl.ioctl, os.write, outputs._screen_size
    fcntl.ioctl = lambda fd, req, arg=0: asked.append((req, arg))
    os.write = lambda fd, data: sent.append(data) if fd == -7 else real_write(fd, data)
    real_ap = outputs.AbsPointer.__init__.__defaults__
    outputs.AbsPointer.__init__.__defaults__ = (b"unhindered-pointer", lambda *a: -7)
    outputs._screen_size = lambda: (1280, 800)
    try:
        sc = REAL_SCREEN(wayland=True)
        assert (outputs.UI_SET_ABSBIT, outputs.ABS_X) in asked and (outputs.UI_SET_ABSBIT, outputs.ABS_Y) in asked
        sc.warp(640, 745)
        assert sc.pointer() == (640, 745) and (sc.w, sc.h) == (1280, 800)
        import struct
        evs = [struct.unpack("<qqHHi", sent[-1][k:k + 24])[2:] for k in range(0, 72, 24)]
        assert evs[0] == (outputs.EV_ABS, outputs.ABS_X, round(640 / 1279 * 65535)), evs
        assert evs[1] == (outputs.EV_ABS, outputs.ABS_Y, round(745 / 799 * 65535)) and evs[2][0] == 0, evs
        sc.warp(-50, 5000)                      # (kept on the screen)
        evs = [struct.unpack("<qqHHi", sent[-1][k:k + 24])[2:] for k in range(0, 72, 24)]
        assert evs[0][2] == 0 and evs[1][2] == 65535, evs
    finally:
        fcntl.ioctl, os.write, outputs._screen_size = real_ioctl, real_write, real_size
        outputs.AbsPointer.__init__.__defaults__ = real_ap


def check_session_limits():
    """On Wayland the app says which parts cannot work there (Features page, a card with the reasons and the way
    out); on X11 and Windows nothing is listed."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import session
    assert session.limits(False) == [] and not session.limited("screen_text", False)
    lim = session.limits(True)
    assert len(lim) >= 6 and session.limited("program_profiles", True) and all(len(x) == 3 for x in lim)
    from unhindered.ui import features
    from unhindered.ui.widgets import Store
    real = session.limits
    session.limits = lambda on_wayland=None: real(True)
    try:
        page = features.FeaturesPage(Store())
        assert hasattr(page, "limits_card")
    finally:
        session.limits = real
    assert not hasattr(features.FeaturesPage(Store()), "limits_card") or session.limits()


def check_face_check():
    """"Am I in view?": a centred face of a good size in good light is all well; a face on the picture's left is to
    the person's right (move left), small = move closer, large = move back, a dark or bright face, cut off at the
    edge, and no face at all are each said."""
    import numpy as np
    from unhindered import facecheck as fc

    def face(cx, cy, w):
        return [(cx + dx * w / 2, cy + dy * w * 0.65) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
    frame = np.full((480, 640, 3), 140, np.uint8)
    assert fc.advice(fc.measure(face(0.5, 0.45, 0.25), frame)) == (True, [])
    assert "in view and centred" in fc.sentence(fc.measure(face(0.5, 0.45, 0.25), frame))
    left = fc.advice(fc.measure(face(0.2, 0.45, 0.25), frame))[1]
    assert left == ["move a little to your left"], left
    assert fc.advice(fc.measure(face(0.5, 0.45, 0.08), frame))[1] == ["move closer"]
    assert fc.advice(fc.measure(face(0.5, 0.5, 0.6), frame))[1] == ["move back a little"]
    assert fc.advice(fc.measure(face(0.5, 0.2, 0.25), frame))[1] == ["move down a little, or tilt the camera up"]
    dark = np.full((480, 640, 3), 30, np.uint8)
    assert fc.advice(fc.measure(face(0.5, 0.45, 0.25), dark))[1] == ["your face is dark: more light in front of you"]
    assert fc.advice(fc.measure(face(0.5, 0.45, 0.25), np.full((480, 640), 250, np.uint8)))[1] == [
        "your face is very bright: less light on it"]
    cut = face(0.5, 0.45, 0.25) + [(0.5, 0.999)]
    assert "part of your face is outside the picture" in fc.advice(fc.measure(cut, frame))[1]
    assert fc.sentence(fc.measure([], frame)) == "No face in the camera's picture."
    two = fc.sentence(fc.measure(face(0.8, 0.45, 0.08), None))      # (no picture: the light is not judged)
    assert two == "Your face is in view: move a little to your right; move closer.", two


def check_progress_steps():
    """Progress bars said at their steps: the first value heard is where a bar starts (not said), each new step after
    it once, at most one saying a second (a fast bar is said at its newest step), 100 always; a bar going back (the
    next job) starts over; one quiet for a minute too."""
    from unhindered.progressread import Steps, percent_of
    st = Steps(10)
    got = [(t, st.feed("bar", p, t)) for t, p in [(0, 3), (0.2, 12), (0.4, 19), (0.6, 27), (1.3, 35), (1.4, 99),
                                                   (1.5, 100), (1.6, 100)]]
    assert [x for x in got if x[1] is not None] == [(0.2, 10), (1.3, 30), (1.5, 100)], got
    assert st.feed("bar", 5, 2.0) is None and st.feed("bar", 14, 2.1) == 10       # the next job
    assert st.feed("other", 50, 2.1) is None                                       # each bar its own
    assert st.feed("bar", 25, 70) is None and st.feed("bar", 31, 70.1) == 30      # quiet a minute: starts over
    assert Steps(25).feed("b", 10, 0) is None
    st = Steps(25)
    assert [st.feed("b", p, t) for t, p in [(0, 1), (2, 24), (4, 26), (6, 49), (8, 77)]] == [None, None, 25, None, 75]
    assert percent_of(5, 0, 20) == 25 and percent_of(1, 1, 1) is None and percent_of(None, 0, 1) is None


def check_key_triggers():
    """Keys and switches as triggers ("Key:f13"): a pedal (F13) held clicks once and is taken from other programs;
    held 1 s ("Key:f13@1") acts only after a second; "Key:f13, then kiss" works; a key that is only a later step ("Insert+Space, then H") is
    taken only while awaited; ctrl+alt+k needs all three keys;
    with tracking off only the keys of on/off bindings are taken; while the binding editor is open none. Keys are
    taken unless a screen reader runs (or as set)."""
    F13, CTRL, ALT, K = 183, 29, 56, 37
    pedal = lambda n: {F13} if 10 <= n < 20 else set()                    # noqa: E731

    def taps(bs, keys, frames=60, script=lambda n: (0.0, 0.0, {}), on=True):
        e = engine(bs, script, mode="joystick", virtual=True)
        e.keys = keys
        if not on:
            e.set_on(False)
        run(e, frames)
        return [f for f, c, d in EVENTS if d and c == 0x110], keys
    clicks, keys = taps([binding("Key:f13", "left_tap")], FakeKeys(pedal))
    assert len(clicks) == 1 and 10 <= clicks[0] <= 12, clicks
    assert keys.grabs[0] == [(F13,)], keys.grabs
    long_press = lambda n: {F13} if 10 <= n < 60 else set()               # noqa: E731
    clicks, _ = taps([binding("Key:f13@1", "left_tap")], FakeKeys(long_press), 80)
    assert len(clicks) == 1 and clicks[0] >= 40, clicks
    assert taps([binding("Key:f13@1", "left_tap")], FakeKeys(pedal))[0] == []
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 26 <= n < 45 else {})   # noqa: E731
    assert len(taps([binding("Key:f13>Kiss", "left_tap")], FakeKeys(pedal), 70, kiss)[0]) == 1
    assert taps([binding("Key:f13>Kiss", "left_tap")], FakeKeys(lambda n: set()), 70, kiss)[0] == []
    # two-step keys (a layer key, then a letter): the letter is taken from other programs only while it is awaited
    INS, SPACE, H = 110, 57, 35
    layer = [binding("Key:insert space>Key:h", "left_tap")]
    first_then_h = lambda n: {INS, SPACE} if 10 <= n < 14 else {H} if 22 <= n < 26 else set()   # noqa: E731
    clicks, keys = taps(layer, FakeKeys(first_then_h), 70)
    assert len(clicks) == 1, clicks
    assert keys.grabs == [[(INS, SPACE)], [(H,), (INS, SPACE)], [(INS, SPACE)]], keys.grabs   # H let go after
    clicks, keys = taps(layer, FakeKeys(lambda n: {H} if 22 <= n < 26 else set()), 70)    # h alone: typed, as ever
    assert clicks == [] and all((H,) not in g for g in keys.grabs), keys.grabs
    both = layer + [binding("Key:h", "right_tap")]          # bound alone too: taken all the time
    assert all((H,) in g for g in taps(both, FakeKeys(lambda n: set()), 20)[1].grabs)
    from unhindered.engine import later_keys
    assert later_keys(["Key:insert space>Key:h", "Kiss>Key:j", "Key:j"]) == {"Key:h"}
    combo = [binding("Key:ctrl alt k", "left_tap")]
    assert taps(combo, FakeKeys(lambda n: {CTRL, K} if 10 <= n < 20 else set()))[0] == []
    assert len(taps(combo, FakeKeys(lambda n: {CTRL, ALT, K} if 10 <= n < 20 else set()))[0]) == 1
    # a key with another modifier held is not that key (Ctrl+F13 is not F13); a key we send ourselves is no trigger
    assert taps([binding("Key:f13", "left_tap")], FakeKeys(lambda n: {CTRL, F13} if 10 <= n < 20 else set()))[0] == []
    e = engine([binding("Key:f13", "tracking_toggle")], lambda n: (0.0, 0.0, {}), mode="joystick", virtual=True)
    e.keys = FakeKeys(pedal)
    e.mouse.sent_at[F13] = time.monotonic() + 100      # (a macro of ours is pressing it)
    run(e, 30)
    assert e.on, "our own key press switched tracking off"
    reader = types.SimpleNamespace(keep=None)              # a switch device: told which keys bindings use
    e.keys.switches = [reader]
    run(e, 2)
    assert reader.keep == {F13}, reader.keep
    e.keys_paused = True                                    # (the binding editor records: every key stays)
    run(e, 2)
    assert reader.keep is None
    # the on/off key is a binding (switchable): a new profile has End -> Tracking on/off; an old one gets it once
    from unhindered.bindings import default_bindings, on_off_binding
    assert on_off_binding("End") in default_bindings() and on_off_binding("none") is None
    assert on_off_binding("ctrl+alt+h")["trigger"] == "Key:ctrl alt h"
    old = config.profile_path("Old")
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text('version = 3\nmode = "screen"\n\n[[bindings]]\ntrigger = "Kiss"\naction = "left_tap"\n'
                   'modes = ["screen"]\n')
    got = config.load_config("Old")["bindings"]
    assert [b["trigger"] for b in got] == ["Kiss", "Key:end"] and got[1]["action"] == "tracking_toggle", got
    # busy (calibrating, a game): the on/off key confirms a step, tracking stays as it is
    e = engine([binding("Key:f13", "tracking_toggle")], lambda n: (0.0, 0.0, {}), mode="joystick", virtual=True)
    e.keys, e.busy = FakeKeys(pedal), True
    run(e, 30)
    assert e.on and e.confirms == 1, (e.on, e.confirms)
    # tracking off: only the key that switches it on is taken (the other one reaches the programs again)
    bs = [binding("Key:f13", "tracking_toggle"), binding("Key:f14", "left_tap")]
    _, keys = taps(bs, FakeKeys(lambda n: set()), 5, on=False)
    assert keys.grabs[-1] == [(F13,)], keys.grabs
    e = engine(bs, lambda n: (0.0, 0.0, {}), mode="joystick", virtual=True)
    e.keys = fk = FakeKeys(lambda n: set())
    e.keys_paused = True                        # (the binding editor records a key)
    run(e, 3)
    assert fk.grabs == [], fk.grabs
    from unhindered.ui.runner import take_keys          # taken from other programs unless a screen reader runs
    assert take_keys({}, reader=False) and not take_keys({}, reader=True)
    assert take_keys({"key_triggers_take": "yes"}, reader=True) and not take_keys({"key_triggers_take": "no"}, False)
    import tempfile
    from unhindered import system
    with tempfile.TemporaryDirectory() as proc:
        for pid, name in (("12", "bash"), ("40", "cinnamon")):
            os.makedirs(os.path.join(proc, pid))
            open(os.path.join(proc, pid, "comm"), "w").write(name + "\n")
        real = system.PLATFORM
        system.PLATFORM = "linux"
        try:
            assert not system.screen_reader_running(proc, status=False)
            assert system.screen_reader_running(proc) in (True, False)  # (the desktop's flag really asked)
            assert system.screen_reader_running(proc, status=True)      # (the desktop's flag)
            os.makedirs(os.path.join(proc, "77"))
            open(os.path.join(proc, "77", "comm"), "w").write("orca\n")
            assert system.screen_reader_running(proc, status=False)     # (Orca started by hand)
        finally:
            system.PLATFORM = real


KEY_TYPING_SCRIPT = r"""
import ctypes, os, sys, time
sys.path.insert(0, %r)
os.environ["QT_QPA_PLATFORM"] = "xcb"
from PySide6.QtWidgets import QApplication, QLineEdit
app = QApplication([])
from unhindered.keytyping import KeyTyping
x = ctypes.CDLL("libX11.so.6"); t = ctypes.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
t.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
t.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
d = x.XOpenDisplay(None)
field = QLineEdit(); field.show()               # (a window of this program: _NET_WM_PID and WM_CLASS set by Qt)
for _ in range(20):
    app.processEvents(); time.sleep(0.02)
x.XSetInputFocus(d, int(field.winId()), 1, 0); x.XSync(d, 0)
kt = KeyTyping()
assert kt.start(), kt.error
got = []
kt.typing.connect(lambda w, pid, cls: got.append(("typing", w, pid, cls)))
kt.word.connect(lambda w, pid, cls: got.append(("word", w)))
def key(code, down=None):
    for d_ in ((1, 0) if down is None else (down,)):
        t.XTestFakeKeyEvent(d, code + 8, d_, 0); x.XSync(d, 0)
    time.sleep(0.01); kt._drain()
SHIFT, H, E, L, O, BS, SPACE, CTRL, A = 42, 35, 18, 38, 24, 14, 57, 29, 30
key(SHIFT, 1); key(H); key(SHIFT, 0)            # "H", then e l l o, a typo and Backspace
for c in (E, L, L, O, O, BS):
    key(c)
assert got[-1][1] == "Hello", got
assert got[-1][2] == os.getpid() and got[-1][3], got[-1]      # (this program has the keyboard: pid and class)
key(SPACE)
assert ("word", "Hello") in got and got[-1][1] == "", got
key(H); key(E)
t.XTestFakeButtonEvent(d, 1, 1, 0); t.XTestFakeButtonEvent(d, 1, 0, 0); x.XSync(d, 0); time.sleep(0.01); kt._drain()
assert got[-1][1] == "", got                     # a click: the cursor may have moved
key(H); key(CTRL, 1); key(A); key(CTRL, 0)
assert got[-1][1] == "", got                     # a shortcut: start over
others = []
kt.other.connect(lambda pid, cls: others.append(pid))
key(H); assert others == []                      # (a letter is not "another key")
key(1); key(BS)                                  # Escape, Backspace: the suggestions must go
t.XTestFakeButtonEvent(d, 1, 1, 0); x.XSync(d, 0); time.sleep(0.01); kt._drain()
assert len(others) == 3, others
# Alt let go while another program holds the keyboard (the Alt+Tab switcher): still seen, typing goes on
ALT = 56
key(ALT, 1)
g = x.XOpenDisplay(None)
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard(g, x.XDefaultRootWindow(g), 0, 1, 1, 0); x.XSync(g, 0)
key(ALT, 0)
x.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XUngrabKeyboard(g, 0); x.XSync(g, 0)
key(SPACE); key(H); key(E)
assert got[-1][1] == "he", (got[-3:], kt.held)
kt.stop()
print("KEYTYPING OK")
"""


KEY_GRAB_SCRIPT = r"""
import ctypes, sys
sys.path.insert(0, %r)
from unhindered.hotkey import Hotkey
x = ctypes.CDLL("libX11.so.6"); t = ctypes.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
t.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
d = x.XOpenDisplay(None)
def key(code, down):
    t.XTestFakeKeyEvent(d, code + 8, down, 0); x.XSync(d, 0)
h = Hotkey("end")
h.set_triggers([[183], [29, 56, 37]])           # f13, ctrl+alt+k
assert not h.taken, h.taken
other = Hotkey("none")                          # a second program: cannot take F13 any more
other.set_triggers([[183]])
assert other.taken == ["f13"], other.taken
key(183, 1)
assert h.keys_down({183, 29}) == {183}
assert not h.typing(), "a trigger key counted as typing"
assert not h.pressed(), "a trigger key counted as the on/off key"
key(183, 0)
assert h.keys_down({183}) == set()
import time
key(183, 1); key(183, 0); time.sleep(0.05)       # a tap shorter than a frame: reported once
assert h.keys_down({183}) == {183}, "a quick tap was lost"
assert h.keys_down({183}) == set()
key(29, 1); key(56, 1); key(37, 1); key(37, 0); key(56, 0); key(29, 0); time.sleep(0.05)   # ctrl+alt+k tapped
assert h.keys_down({29, 56, 37}) == {29, 56, 37}, "a quick tap of a combination lost its modifiers"
key(107, 1); key(107, 0)                         # End
time.sleep(0.05)
assert h.pressed(), "the on/off key was not seen"
h.set_triggers([])                              # let go: now another program can take it
other.set_triggers([[183]])
assert other.taken == [], other.taken
other.set_triggers([])
h.set_take(False)                               # only watched (a screen reader runs): not taken, still seen
assert not h.take, "XInput2 raw key presses not available"
h.set_triggers([[183]])
other.set_triggers([[183]])
assert other.taken == [], other.taken           # (another program could take it: this one did not grab it)
other.set_triggers([])
h.keys_down({183})
key(183, 1); key(183, 0); time.sleep(0.05)       # a quick tap, never grabbed: seen through the raw press
assert h.keys_down({183}) == {183}, "a watched tap was lost"
assert h.keys_down({183}) == set()
key(107, 1); key(107, 0); time.sleep(0.05)       # the on/off key, watched too
assert h.pressed(), "the watched on/off key was not seen"
h.set_take(True)
other.set_triggers([[183]])
assert other.taken == ["f13"], other.taken       # taken again
print("KEYGRAB OK")
"""


PROC_INPUT = """I: Bus=0019 Vendor=0000 Product=0001 Version=0000
N: Name="Power Button"
P: Phys=LNXPWRBN/button/input0
H: Handlers=kbd event2
B: EV=3
B: KEY=8000 10000000000000 0

I: Bus=0011 Vendor=0001 Product=0001 Version=ab83
N: Name="AT Translated Set 2 keyboard"
P: Phys=isa0060/serio0/input0
H: Handlers=sysrq kbd event3 leds
B: EV=120013
B: KEY=20000 20 0 0 1500f02100007 ff803078f900d401 feffffdfffcfffff fffffffffffffffe

I: Bus=0003 Vendor=0c45 Product=7403 Version=0110
N: Name="PCsensor FootSwitch"
P: Phys=usb-0000:00:14.0-2/input0
H: Handlers=kbd event7
B: EV=120013
B: KEY=80000000000000 0 0
"""


def check_switch_devices():
    """Switches and pedals read from their own input device: only picked ones, never a full keyboard; a held press
    and a tap shorter than a frame are both seen; the access rule names exactly that device."""
    if not sys.platform.startswith("linux"):
        raise Skip("Linux only (input devices; Windows not built)")
    from unhindered import switchdev
    devs = switchdev.devices(PROC_INPUT)
    assert [d.name for d in devs] == ["Power Button", "AT Translated Set 2 keyboard", "PCsensor FootSwitch"]
    assert devs[1].keyboard and not devs[2].keyboard and 183 in devs[2].keys        # (F13: the pedal's key)
    assert [d.name for d in switchdev.offered(devs)] == ["PCsensor FootSwitch"]
    mouse = switchdev.Device("VirtualPS/2 VMware VMMouse", 2, 19, "", "event5", {0x110, 0x111, 0x112})
    assert switchdev.offered([mouse]) == []                 # (a mouse's buttons cannot be bound as keys)
    pedal = devs[2]
    assert pedal.identity == "0c45:7403:PCsensor FootSwitch" and switchdev.find(pedal.identity, devs) is pedal
    assert 'ATTRS{id/vendor}=="0c45", ATTRS{id/product}=="7403", ATTRS{name}==' in switchdev.rule(pedal)
    assert "71-unhindered-switch-0c45-7403.rules" in switchdev.setup_script(pedal)
    import time
    r_fd, w_fd = os.pipe()
    sw = switchdev.SwitchReader("/dev/input/event7", take=False, opener=lambda p, f: r_fd)
    try:
        ev = lambda kind, code, value: switchdev.EVENT.pack(0, 0, kind, code, value)    # noqa: E731
        os.write(w_fd, ev(switchdev.EV_KEY, 183, 1) + ev(0, 0, 0))
        time.sleep(0.3)
        assert sw.keys_down({183}) == {183}                 # held
        os.write(w_fd, ev(switchdev.EV_KEY, 183, 0) + ev(switchdev.EV_KEY, 183, 1) + ev(switchdev.EV_KEY, 183, 0))
        time.sleep(0.3)
        assert sw.keys_down({183}) == {183}                 # a quick tap after letting go: seen once
        assert sw.keys_down({183}) == set()
        sent = []                                           # keys no binding uses go on to the desktop
        sw.pass_on = lambda code, value: sent.append((code, value))
        sw.keep = {183}
        os.write(w_fd, ev(switchdev.EV_KEY, 163, 1) + ev(switchdev.EV_KEY, 183, 1) + ev(switchdev.EV_KEY, 183, 0))
        time.sleep(0.3)
        sw.keep = {163, 183}                                # (bound meanwhile: its release still follows)
        os.write(w_fd, ev(switchdev.EV_KEY, 163, 0))
        time.sleep(0.3)
        assert sent == [(163, 1), (163, 0)], sent
        sw.keep = None                                      # (the binding editor records: every key stays)
        os.write(w_fd, ev(switchdev.EV_KEY, 165, 1) + ev(switchdev.EV_KEY, 165, 0))
        time.sleep(0.3)
        assert sent == [(163, 1), (163, 0)] and sw.pressed_since(0)[-1] == 165, sent
    finally:
        sw.close()
        os.close(w_fd)
    from unhindered.ui.runner import open_switches
    opened = []
    keys = types.SimpleNamespace(switches=[])
    got = open_switches(keys, {"switch_devices": '["0c45:7403:PCsensor FootSwitch", "1111:2222:Gone"]'}, devs,
                        reader=lambda path: opened.append(path) or path)
    assert opened == ["/dev/input/event7"] and got == ["/dev/input/event7"]
    assert open_switches(types.SimpleNamespace(switches=[]), {"switch_devices": ""}, devs) == []
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from unhindered.ui.widgets import KeyEdit            # the key field's Record takes a headset button too
    k = KeyEdit("")
    k.switches = lambda t: [163] if time.monotonic() - t > 0.05 else []
    k.btn.setChecked(True)
    time.sleep(0.1)
    k._poll.timeout.emit()
    assert k.edit.text() == "nextsong" and not k.btn.isChecked() and k._poll is None, k.edit.text()


def check_key_typing_x11():
    """Word suggestions and typing echo in programs that do not report their text: the word being typed is followed
    from the keyboard itself (XInput2 raw presses, the layout through XLookupString) on a throwaway Xvfb display (keys
    pressed there with XTest): Shift gives a capital, Backspace takes a letter off, a space finishes the word, a click
    or a Ctrl shortcut starts over; the program with the keyboard is named (process id, window class). The rules alone
    too (keytyping.Word)."""
    import subprocess
    from unhindered.keytyping import Word, keysym_char
    w = Word()
    out = [e for ch in "it's" for e in w.feed(ch, ord(ch))] + w.feed(" ", 0x20)
    assert ("word", "it's") in out and w.text == "", out
    assert w.feed("-", 0x2d) == [("typing", "")] or w.text == ""         # (a dash alone is no word)
    assert keysym_char(0x01000000 + ord("€")) == "€" and keysym_char(0xff51) == ""      # (an arrow: no character)
    if sys.platform != "linux" or not shutil.which("xvfb-run"):
        raise Skip("needs Linux with xvfb-run")
    env = dict(os.environ)
    env.pop("DISPLAY", None)
    r = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", KEY_TYPING_SCRIPT % str(ROOT)], capture_output=True,
                       text=True, timeout=60, env=env)
    assert "KEYTYPING OK" in r.stdout, (r.stdout + r.stderr)[-2000:]


def check_key_grab_x11():
    """The real X part of key triggers on a throwaway Xvfb display (keys pressed there with XTest, never in the
    desktop session): a bound key is taken (another program cannot grab it), read while down, not counted as
    typing or as the on/off key, a tap shorter than a frame is still seen, and the key is free again when unbound;
    the on/off key still works. Only watched (set_take False: while a screen reader runs, a grab makes it read the
    whole window again at every press) the keys are not taken, and taps and the on/off key are still seen
    (XInput2 raw presses)."""
    import subprocess
    if sys.platform != "linux" or not shutil.which("xvfb-run"):
        raise Skip("needs Linux with xvfb-run")
    env = dict(os.environ)
    env.pop("DISPLAY", None)
    r = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", KEY_GRAB_SCRIPT % str(ROOT)], capture_output=True,
                       text=True, timeout=60, env=env)
    assert "KEYGRAB OK" in r.stdout, (r.stdout + r.stderr)[-2000:]


def check_break_timer():
    """Break reminders: due once after `every` s of use; short gaps (a look away, tracking off for a moment) do not
    reset the count, a pause of PAUSE_S does; after a reminder it counts again from zero; 0 = never."""
    from unhindered.ui.livepage import BreakTimer
    b = BreakTimer(600)
    due = [t for t in range(0, 1300) if b.update(not (300 <= t < 360), float(t))]     # a one-minute gap at 5 min
    assert due == [660, 1260], due              # (the gap does not count as use, nor does it reset)
    b = BreakTimer(600)
    due = [t for t in range(0, 1300) if b.update(not (300 <= t < 430), float(t))]     # a real break at 5 min
    assert due == [1029], due                   # (counted again from the end of the break)
    assert not any(BreakTimer(0).update(True, float(t)) for t in range(2000))


def check_dictation_silence():
    """Dictation that stops on silence: never before something was said (waiting to start speaking), not in the short
    pauses between words, but after the set time of silence once speech was heard; also with a noisy room (a fan);
    off: never by itself."""
    from unhindered import dictation
    rng = np.random.default_rng(3)

    def run(script, stop_after, room=0.001):
        d = dictation.Dictation(model="small")
        d.recording, d.stop_after = True, stop_after
        t = 0.0
        for loud_s, quiet_s in script:          # (speech-like bursts, then the room)
            for k in range(int(loud_s * 10)):
                d._take((rng.standard_normal(1600) * (0.06 if k % 4 else 0.03)).astype(np.float32))
                t += 0.1
                if d.wants_stop:
                    return t
            for _ in range(int(quiet_s * 10)):
                d._take((rng.standard_normal(1600) * room).astype(np.float32))
                t += 0.1
                if d.wants_stop:
                    return t
        return None
    assert run([(0, 6)], 1.5) is None                                  # waiting to start: never
    words = [(0, 1.0), (0.6, 0.5), (0.8, 0.7), (0.5, 0.6), (1.0, 3.0)]  # pauses under the time between words
    at = run(words, 1.5)
    assert at is not None and abs(at - (1.0 + 0.6 + 0.5 + 0.8 + 0.7 + 0.5 + 0.6 + 1.0 + 1.5)) < 0.25, at
    assert run(words, 2.5) is not None and run([(1.0, 2.0)], 2.5) is None
    assert run(words, 1.5, room=0.012) is not None                     # a fan: still found
    assert run(words, None) is None                                    # off: only by hand


def check_hover_rest():
    """Reading the word the pointer rests on: it fires once after resting `wait` s within REST_PX (a head pointer's
    wobble counts as resting), not again on the same spot, again after moving on and resting elsewhere; moving all
    the time never fires."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.screentext import Rest
    r = Rest(0.8)
    fired = [t for t in range(40) if r((400 + (t % 3) * 2, 300 - (t % 2) * 3), t * 0.1)]     # wobbling a few px
    assert fired == [8], fired
    assert not any(r((404, 302), 4 + t * 0.1) for t in range(30))      # still there: not again
    assert [t for t in range(20) if r((600, 300), 8 + t * 0.1)] == [8]  # the next word
    assert not any(r((100 + 30 * t, 300), 20 + t * 0.1) for t in range(30))     # moving along: nothing


def check_camera_lost():
    """A camera that stops giving pictures (unplugged): "no picture" for LOST_S counts as lost (no face does not),
    a picture again resets it; reopen() opens the camera again with the same settings (or another number: plugged in
    again it may get one, found back by its name) and fails while it is gone; an extra camera lost is tried again
    and carries on."""
    from unhindered import tracker as htr
    t = htr.Tracker.__new__(htr.Tracker)
    frames = [False]
    t.cap = types.SimpleNamespace(read=lambda: (frames[0], np.zeros((4, 4, 3), np.uint8) if frames[0] else None),
                                  release=lambda: None)
    t.fps, t.last_read, t.light_off, t.dark_frames, t.missing_since = 30, 0.0, htr.LightOff(), 0, None
    t.process = lambda frame: "pose"
    t.open_args = (3, 640, 480, 30, False)
    assert t.read() is None and not t.camera_lost()
    t.missing_since -= htr.LOST_S                  # (as if no picture came for that long)
    assert t.camera_lost()
    frames[0] = True
    assert t.read() == "pose" and not t.camera_lost()
    opened = []

    def gone(*a):
        raise RuntimeError("camera 3 could not be opened")
    t._open = gone
    try:
        t.reopen()
        raise AssertionError("reopened a camera that is not there")
    except RuntimeError:
        pass
    t._open = lambda *a: opened.append(a)
    t.missing_since = 0.0
    t.reopen()
    assert opened == [(3, 640, 480, 30)] and t.missing_since is None
    t.reopen(7)                                 # (plugged in again under another number)
    assert opened[-1] == (7, 640, 480, 30) and t.open_args[0] == 7
    from unhindered import system
    if system.PLATFORM == "linux":
        found = [(1, "HP TrueVision HD Camera (/dev/video1)"), (4, "BRIO 4K Stream Edition (/dev/video4)"),
                 (5, "BRIO 4K Stream Edition — infrared (/dev/video5)")]
        assert system.camera_identity(4, found) == "BRIO 4K Stream Edition"
        moved = [(1, "HP TrueVision HD Camera (/dev/video1)"), (6, "BRIO 4K Stream Edition (/dev/video6)")]
        assert system.find_camera("BRIO 4K Stream Edition", moved) == 6
        assert system.find_camera("BRIO 4K Stream Edition", moved + [(8, "BRIO 4K Stream Edition (/dev/video8)")]) \
            is None                             # (two alike: not guessed)
        assert system.find_camera(None, moved) is None
    from unhindered.ui.runner import Runner     # opened again but sending nothing (a depth camera's stuck sensor):
    r = Runner.__new__(Runner)                  # not "back" (it made "lost" and "back" alternate)
    r.keep_running = True

    class Stuck:
        missing_since, reads = None, 0

        def read(self):
            self.reads += 1
            self.missing_since = self.missing_since or time.monotonic()
    stuck = Stuck()
    assert not r._gives_pictures(stuck) and stuck.reads == Runner.PROOF_READS
    stuck.read = lambda: None                   # a picture came (missing_since stays None)
    stuck.missing_since = None
    assert r._gives_pictures(stuck)
    from unhindered import camstream            # an extra camera: lost, tried again, back
    real_retry, camstream.RETRY_S = camstream.RETRY_S, 0.05
    real_lost, htr.LOST_S = htr.LOST_S, 0.2
    state = {"open": 0, "frames": True}

    class Cap:
        def read(self):
            time.sleep(0.01)
            return (True, np.zeros((4, 4, 3), np.uint8)) if state["frames"] else (False, None)

        def release(self):
            pass

    def opener():
        state["open"] += 1
        if state["open"] == 2:
            raise RuntimeError("camera 9 could not be opened")
        return Cap()
    st = camstream.CameraStream(9, opener=opener)
    try:
        time.sleep(0.2)
        assert st.latest() is not None and st.error is None
        state["frames"] = False                 # unplugged
        end = time.monotonic() + 3
        while time.monotonic() < end and st.error is None:
            time.sleep(0.02)
        assert st.error and ("disconnected" in st.error or "could not be opened" in st.error), st.error
        state["frames"] = True                  # back (the first try fails, the next opens it)
        end = time.monotonic() + 3
        while time.monotonic() < end and (st.error is not None or st.latest() is None):
            time.sleep(0.02)
        assert st.error is None and st.latest() is not None and state["open"] == 3, (st.error, state)
    finally:
        st.close()
        camstream.RETRY_S, htr.LOST_S = real_retry, real_lost


def check_odd_words():
    """Read aloud spells what is not a word: keyboard mash, codes (letters and digits), capitals without a vowel;
    real words are read even when not in the word list (long Dutch compounds, an English word in a Dutch text),
    and so are numbers, a number with a unit, one letter ("don't"); addresses in parts with at / dot; anything
    spelled -> the calm voice."""
    from unhindered import oddwords
    for w in ("asdfjhasdkjfhmbxm", "AB12CD", "KLM", "BBC", "qwrtp", "sdkjfh", "xkcdqz"):
        assert oddwords.odd(w), w
    for w in ("herfststorm", "angstschreeuw", "zelfstandigheid", "strengths", "NASA", "Amsterdam", "10km", "2e",
              "1234", "t", "well", "fietsenstalling", "onvoorstelbaar", "mayonnaise"):
        assert not oddwords.odd(w), w
    said, calm = oddwords.prepare("Ik typte sdkjfh bij de KLM.", "nl")
    assert calm and said == "Ik typte, S, D, K, J. F, H. bij de, K, L, M.", said
    said, calm = oddwords.prepare("Mail jan.devries@example.com, it's well-known.", "en")
    assert not calm and said == "Mail jan dot devries at example dot com, it's well-known.", said
    assert oddwords.prepare("Gewoon een zin.", "nl") == ("Gewoon een zin.", False)


def check_maps_without_face_model():
    """A new install has no face model yet: the Maps page still works out its maps (none yet, so every tile offers
    Train) instead of failing on the missing model's parts."""
    from unhindered import config
    from unhindered.facemodel import FaceModel
    from unhindered.ui.zones import MapsCard
    m = FaceModel(str(TMP / "no-such-model.npz"))
    assert not m.ready and m.dirs is None and m.curve is None and m.blink is None
    cfg = dict(config.load_config(), face_turned=True)
    import unhindered.facemodel as fm
    keep = fm.path_for
    fm.path_for = lambda cfg: str(TMP / "no-such-model.npz")
    try:
        grids = MapsCard._compute(cfg, "Desk", ["Wink_Right", "Brows_Up", "Nod"])
    finally:
        fm.path_for = keep
    assert grids == {"Wink_Right": None, "Brows_Up": None, "Nod": None}, grids


def check_train_without_condition():
    """A new install has no condition chosen: Train still works. The condition the posture answers match becomes the
    active one (or the one picked from the list), and the recording starts for it; cancelling the list starts
    nothing."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QInputDialog
    assert QApplication.instance() or QApplication([])
    from types import SimpleNamespace
    from unhindered.conditions import DEFAULT
    from unhindered.ui import mapspage, posture

    class Store:
        def __init__(self):
            self.cfg = {"active_condition": "", "condition": "", "scenarios": ""}

        def get(self, k):
            return self.cfg.get(k)

        def set(self, k, v):
            self.cfg[k] = v
    started = []
    app = SimpleNamespace(record_face=lambda answers, done, **kw: started.append((answers["scenario"], kw)))
    keep = posture.ask, QInputDialog.getItem
    try:
        for answers, pick, want in (({"scenario": "Couch"}, None, "Couch"), ({}, ("Bed", True), "Bed"),
                                    ({}, ("", False), "")):
            store = Store()
            page = SimpleNamespace(store=store, app=app, train_status=SimpleNamespace(setText=lambda t: None),
                                   _conds=lambda: [dict(c) for c in DEFAULT], _trained=lambda *a: None)
            page._choose_condition = lambda a, page=page: mapspage.MapsPage._choose_condition(page, a)
            posture.ask = lambda parent, store, purpose, answers=answers: dict(answers)
            QInputDialog.getItem = staticmethod(lambda *a, pick=pick: pick)
            started.clear()
            mapspage.MapsPage._train(page, "Smile")
            assert store.cfg["active_condition"] == want, (answers, store.cfg)
            assert started == ([(want, {"train": "Smile"})] if want else []), started
    finally:
        posture.ask, QInputDialog.getItem = keep[0], staticmethod(keep[1])


def check_zone_levels():
    """Not by colour alone: each safe-zone map level has its own pattern (works: plain, so-so: dots, likely fails:
    stripes, no data: criss-cross), the legend names them, each map has a summary in words; a key field with
    something that is not a key says so in words (and to screen readers), not only with a red border."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    import numpy as np
    from unhindered.ui import zones
    assert [zones.level(r) for r in (0.95, 0.7, 0.5, 0.4, 0.39, float("nan"))] == \
        ["works", "works", "so-so", "so-so", "fails", "none"]
    assert len({zones.PATTERNS[k] for k in ("works", "so-so", "fails", "none")}) == 4
    g = np.array([[0.9, 0.5, 0.1, np.nan]])
    assert zones.summary(g) == "works in 33% of the directions; so-so in 33% of the directions; " \
                               "likely fails in 33% of the directions", zones.summary(g)
    assert zones.summary(np.full((2, 2), np.nan)) == "no data yet"
    legend = zones.ZoneLegend()
    assert all(n in legend.accessibleName() for _, n in zones.LEVEL_NAMES)
    legend.grab()                               # (paints)
    from unhindered.ui.widgets import KeyEdit           # a key that cannot be sent: said in words, not only red
    k = KeyEdit("ctrl+c")
    assert k.bad.isHidden() and not k.edit.accessibleDescription()
    k.edit.setText("ctrl+notakey")
    assert not k.bad.isHidden() and k.edit.accessibleDescription()
    k.edit.setText("ctrl+shift+e")
    assert k.bad.isHidden()


def check_backups():
    """Starting fresh: everything in the settings folder moves into a dated backup next to it; putting a backup back
    first backs up what is there and keeps the backup itself; only folders inside the backups' folder can be put
    back; whether a process still runs (the restart waits for the old app)."""
    from unhindered import backups
    from unhindered.system import config_dir, process_alive
    c = config_dir()
    (c / "backup-test").mkdir(parents=True, exist_ok=True)        # (own files: the checks' settings stay as they were)
    (c / "backup-test" / "inner.txt").write_text("x = 1")
    (c / "backup-test.txt").write_text("before")
    had = sorted(p.name for p in c.iterdir())
    first = backups.reset()
    assert list(c.iterdir()) == [] and (first / "backup-test" / "inner.txt").read_text() == "x = 1"
    (c / "backup-test.txt").write_text("after")
    second = backups.restore(first)
    assert (c / "backup-test.txt").read_text() == "before" and (c / "backup-test" / "inner.txt").exists()
    assert sorted(p.name for p in c.iterdir()) == had
    assert (second / "backup-test.txt").read_text() == "after" and first.exists()
    assert backups.backups()[0] == second and len(backups.backups()) == 2
    copy = backups.make()                                       # a backup by hand: a copy, the settings stay
    assert sorted(p.name for p in c.iterdir()) == had and (copy / "backup-test" / "inner.txt").read_text() == "x = 1"
    assert backups.backups()[0] == copy and len(backups.backups()) == 3
    try:
        backups.restore(c / "profiles")
        raise AssertionError("put back a folder that is not a backup")
    except ValueError:
        pass
    shutil.rmtree(c / "backup-test")
    (c / "backup-test.txt").unlink()
    assert process_alive(os.getpid())
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not process_alive(p.pid)
    from unhindered.ui.app import _wait_for_previous          # the restarted app waits for the old one to end
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.6)"])
    os.environ["UNHINDERED_AFTER"] = str(p.pid)
    t = time.monotonic()
    _wait_for_previous()
    waited = time.monotonic() - t
    p.wait()
    assert 0.3 < waited < 5 and "UNHINDERED_AFTER" not in os.environ, waited


def check_diagnostics():
    """The problem report: versions, computer, a selection of settings and the end of both logs; the home folder,
    user name and computer name masked; what the person can do (abilities) and voice / profile names left out."""
    from unhindered import diagnostics
    assert diagnostics.masked("/home/anna/x anna annabel host1:", "/home/anna", "anna", "host1") == \
        "~/x <user> annabel <computer>:"
    assert diagnostics.masked("b is a letter", "/home/b", "b", "") == "b is a letter"     # (too short to mask)
    tmp = Path(os.environ["XDG_CACHE_HOME"]) / "report-test"
    tmp.mkdir(parents=True, exist_ok=True)
    log = tmp / "unhindered.log"
    log.write_text("\n".join("line %d %s/secret" % (i, Path.home()) for i in range(400)))
    (tmp / "unhindered.log.1").write_text("older run")
    cfg = dict(config.load_config(), abilities='{"left_hand": "no"}', voice_secret="x")
    text = diagnostics.report(cfg, log)
    for part in ("== Program", "== Computer", "== Cameras", "== Settings", "line 399", "older run", "bindings:"):
        assert part in text, part
    assert "line 99 " not in text                         # only the end of the log
    assert str(Path.home()) not in text and "~/secret" in text
    assert "left_hand" not in text and "abilities" not in text and "voice_secret" not in text
    assert "Added by you: nothing" in text and "== Sound devices" not in text
    cfg["bindings"] = [dict(trigger="Say:pindakaas_x2>Kiss", action="type_text", keys="my secret", name="Mine"),
                       dict(trigger="Kiss", action="pad", keys="Annas pad")] + list(cfg["bindings"])
    cfg["profile"], cfg["program_profiles"] = "Annas games", '[{"match": ["secretgame"]}]'
    full = diagnostics.report(cfg, log, more={"system", "settings", "logs"})
    for part in ("Added by you: system, settings, logs", "== Sound devices", "Graphics:", "Settings (all",
                 "Say:(a word)_x2>Kiss", "(text left out)", "(a name)", "line 99 ", "type_text"):
        assert part in full, part
    for secret in ("my secret", "Mine", "pindakaas", "Annas", "secretgame", "left_hand", str(Path.home())):
        assert secret not in full, secret


def check_camera_turn():
    """A main camera mounted on its side, upside down or seen in a mirror: the picture is turned before the face
    tracker sees it (upside down MediaPipe found no face in a test photo; on its side the head's directions would be
    mixed up); every choice keeps the picture's content; quarter turns swap
    width and height; an unknown setting leaves it as it is."""
    import numpy as np
    from unhindered import camstream
    from unhindered.tracker import LightOff, Tracker
    f = np.zeros((4, 6, 3), np.uint8)
    f[0, 0] = 255                               # a mark in the top left corner
    where = {how: tuple(np.argwhere(camstream.turn(f, how)[:, :, 0])[0]) + camstream.turn(f, how).shape[:2]
             for how, _ in camstream.TURN_CHOICES}
    assert where == {"none": (0, 0, 4, 6), "rotate_180": (3, 5, 4, 6), "rotate_90": (0, 3, 6, 4),
                     "rotate_270": (5, 0, 6, 4), "flip_vertical": (3, 0, 4, 6), "flip_horizontal": (0, 5, 4, 6)}, where
    assert camstream.turn(f, "sideways?") is f and camstream.turn(None, "rotate_90") is None
    t = Tracker.__new__(Tracker)                # (no camera, no face model: the frame path only)
    t.cap = types.SimpleNamespace(read=lambda: (True, f.copy()))
    t.fps, t.last_read, t.light_off, t.dark_frames, t.turn = 30, 0.0, LightOff(), 0, "rotate_90"
    t.process = lambda frame: frame
    assert t.read().shape[:2] == (6, 4)
    from unhindered.ui.app import RESTART_KEYS
    assert "camera_turn" in RESTART_KEYS


def check_no_face():
    """Saying that no face is found: nothing while the tracker is not running or the face is seen; "never" after
    NEVER_S without any face since tracking started; "lost" only after LOST_S when a face was seen before (away from
    the computer); a new tracker run starts afresh."""
    from unhindered.ui.livepage import NoFace
    n = NoFace()
    assert n.update(None, 0) is None
    assert n.update({"face": False}, 1) is None and n.update({"face": False}, 1 + n.NEVER_S - 0.1) is None
    assert n.update({"face": False}, 1 + n.NEVER_S) == "never"
    assert n.update({"face": True}, 40) is None
    assert n.update({"face": False}, 41) is None and n.update({"face": False}, 41 + n.LOST_S - 0.1) is None
    assert n.update({"face": False}, 41 + n.LOST_S) == "lost"
    assert n.update(None, 100) is None and n.update({"face": False}, 101) is None
    assert n.update({"face": False}, 101 + n.NEVER_S) == "never"     # (a new run: never seen in it)


def check_clip_boxes():
    """The highlight stays inside the text field's visible part: a line going on out of view is cut at its edge, a
    box fully outside is left out."""
    from unhindered.caret import clip_boxes
    view = (100, 160, 900, 360)
    assert clip_boxes([(490, 164, 819, 18)], view) == [(490, 164, 510, 18)]
    assert clip_boxes([(50, 600, 100, 18)], view) == []
    assert clip_boxes([(200, 170, 50, 18)], view) == [(200, 170, 50, 18)]


def check_sentence_start():
    """Reading from the text cursor starts at its sentence: after the last . ! ? (with closing quotes) and a space, or a
    line break; at the very start: 0."""
    from unhindered.caret import sentence_start
    t = 'One. Two "quoted." Three here\nNew line here. Last'
    assert sentence_start(t, t.index("Three") + 2) == t.index("Three")
    assert sentence_start(t, t.index("Two") + 1) == t.index("Two")
    assert sentence_start(t, t.index("line")) == t.index("New")
    assert sentence_start(t, 2) == 0 and sentence_start(t, len(t)) == t.index("Last")
    t = "Dhr. Jansen komt om 3.30 uur. En dan?"
    assert sentence_start(t, t.index("uur")) == 0 and sentence_start(t, t.index("dan")) == t.index("En")


def check_sentences():
    """Where sentences end (sentences.py): not after abbreviations, initials, list numbers, decimals or dots that go on;
    lines only wrapped to a width are joined, lines of their own (titles, lists) stay apart; the sentence and the word
    at a place."""
    from unhindered.sentences import plain, span_at, spans, word_at
    said = lambda t: [plain(t[a:b]) for a, b in spans(t)]                       # noqa: E731
    for text, want in (
            ("Dhr. Jansen komt bijv. morgen. Hij woont op nr. 5. Klaar!",
             ["Dhr. Jansen komt bijv. morgen.", "Hij woont op nr. 5.", "Klaar!"]),
            ("See e.g. page 3.5. Then J. K. Rowling came at 5 p.m. They left.",
             ["See e.g. page 3.5.", "Then J. K. Rowling came at 5 p.m.", "They left."]),
            ('"Stop!" zei hij. "Waarom?" Niemand wist het... en toen niets.',
             ['"Stop!" zei hij.', '"Waarom?"', "Niemand wist het... en toen niets."]),
            ("1. Eerste punt\n2. Tweede punt\n- nog een", ["1. Eerste punt", "2. Tweede punt", "- nog een"]),
            ("ok. ik kom eraan. No. Yes.", ["ok.", "ik kom eraan.", "No.", "Yes."]),
            ("De trein naar Amsterdam vertrekt om half negen vanaf spoor drie en\nkomt om tien uur aan op het station "
             "van\nAmsterdam Centraal. Vergeet je kaart-\nje niet.\n\nEen titel\nNog een regel",
             ["De trein naar Amsterdam vertrekt om half negen vanaf spoor drie en komt om tien uur aan op het station "
              "van Amsterdam Centraal.", "Vergeet je kaartje niet.", "Een titel", "Nog een regel"]),
            ("dit is een test\n\ndit is een test\nen nog een", ["dit is een test", "dit is een test", "en nog een"]),
            ("", [])):
        assert said(text) == want, (said(text), want)
    t = "Eerste zin. Tweede zin hier."
    assert t[slice(*span_at(t, 14))] == "Tweede zin hier." and t[slice(*word_at(t, 21))] == "zin"
    assert t[slice(*word_at(t, len(t) - 1))] == "hier" and word_at("...", 1) is None and span_at("", 0) is None


def check_song_game():
    """The song game without its window: the songs' melody and chords fit, gestures are asked far enough apart and never
    the same twice in a row; hits count with the measured delay taken off, a miss silences the melody; the two tracks
    are mixed without a click and the clock follows the sound."""
    import numpy as np
    from unhindered import songs
    for name in songs.SONGS:
        melody, chords, beats, length = songs.notes(name)
        assert abs(melody[-1][0] + melody[-1][1] - length) < 1e-6 and abs(chords[-1][0] + chords[-1][1] - length) < 1e-6, name
        for pace, span in songs.SPAN.items():
            cues = songs.chart(name, 3, pace)
            gaps = [b[0] - a[0] for a, b in zip(cues, cues[1:])]
            assert len(cues) >= 10 and min(gaps) >= span - 1e-6 and max(gaps) < 6, (name, pace, min(gaps), max(gaps))
            assert all(a[1] != b[1] for a, b in zip(cues, cues[1:])) and {x for _, x in cues} == {0, 1, 2}
    assert {x for _, x in songs.chart("ode", 1)} == {0}
    play = songs.Play([(2.0 * k, k % 2) for k in range(1, 21)])
    for k in range(1, 9):                       # everything 0.45 s late (as a slow recogniser): soon it is "perfect"
        assert play.press(k % 2, 2.0 * k + 0.45) is not None, k
        assert play.press(k % 2, 2.0 * k + 0.5) is None         # (a flicker: not a second hit)
    assert play.cues[0]["state"] == "good" and play.cues[7]["state"] == "perfect" and play.times() == 2
    assert play.press(1, 18.0 - 1.0) is None and play.heard(18.2)              # far too early: nothing, no penalty
    assert [c["t"] for c in play.tick(19.0)] == [18.0] and play.streak == 0 and not play.heard(19.0)
    assert play.press(0, 20.4) and play.heard(20.5) and abs(play.share() - 9 / 20) < 1e-9 and play.stars() == 2
    sound = songs.Player("ode", clock=lambda: 0.0)
    out = np.zeros((1000, 1), np.float32)
    at = songs.RATE * 5
    sound.pos = at
    sound.loud(False)
    parts = []
    for _ in range(4):
        sound._fill(out, 1000, None, None)
        parts.append(out.copy())
    both = np.concatenate(parts)[:, 0]
    assert sound.gain == 0.0 and np.allclose(both[-1000:], np.tanh(sound.back[at + 3000:at + 4000]), atol=1e-6)
    assert np.abs(np.diff(both)).max() < 0.2 and abs(sound.time() - (at + 3000) / songs.RATE + songs.LEAD_IN_S) < 1e-9
    sound.pos = len(sound.back) - 10            # past the end: silence
    sound._fill(out, 1000, None, None)
    assert not out[20:].any()


def check_eye_calibration_camera():
    """An eye calibration belongs to the camera it was made with: with another main camera it does not load, and the
    person is told why (not "no calibration", and never nothing when a binding starts the loupe); the face page's
    open mouth has the same two dots as the expressions (on from / off below)."""
    import json
    import tempfile
    from pathlib import Path
    import numpy as np
    from unhindered import eyegaze
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "eye_model_face.npz")
        assert "No eye calibration yet" in eyegaze.calibration_problem(path, 4)
        info = {"saved": "x", "cams": [], "models": [["1", "both", 10.0]]}
        np.savez(path, info=json.dumps(info), **{"1|both|w": np.zeros((3, 2)), "1|both|mu": np.zeros(2),
                                                 "1|both|sd": np.ones(2)})
        assert eyegaze.saved_cameras(path) == ["1"]
        assert eyegaze.calibration_problem(path, 1) is None and eyegaze.load_models(path, 1, []) is not None
        why = eyegaze.calibration_problem(path, 4)
        assert "camera 1" in why and "camera 4" in why and eyegaze.load_models(path, 4, []) is None, why
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.facepage import FacePage
    from unhindered.ui.widgets import DotBar, Store
    store = Store()
    page = FacePage(store)
    bar = page.bars["Mouth_Open"][1]
    assert isinstance(bar, DotBar) and (bar.start, bar.letgo) == (store.get("mouth_open"), store.get("mouth_close"))
    bar.moved(0.6, 0.3)                                     # (as dragging the dots does)
    assert (store.get("mouth_open"), store.get("mouth_close")) == (0.6, 0.3) and (bar.start, bar.letgo) == (0.6, 0.3)


def check_take_part():
    """Chromium-based browsers and Electron programs take part in the accessibility interface (word suggestions,
    typing echo) only with a start flag: it is added to their menu entries (a marked copy in the person's own folder,
    or their own entry edited) and taken out again; other programs are left alone."""
    import tempfile
    from pathlib import Path
    from unhindered import takepart
    with tempfile.TemporaryDirectory() as tmp:
        system, user, proc = Path(tmp, "system"), Path(tmp, "user"), Path(tmp, "proc")
        system.mkdir(); user.mkdir(); proc.mkdir()
        (system / "chromium_chromium.desktop").write_text(
            "[Desktop Entry]\nName=Chromium\nExec=env BAMF_DESKTOP_FILE_HINT=/x.desktop /snap/bin/chromium %U\n"
            "Type=Application\n\n[Desktop Action new-window]\nName=New Window\nExec=/snap/bin/chromium\n")
        (system / "com.google.Chrome.desktop").write_text(
            "[Desktop Entry]\nName=Google Chrome\nExec=/usr/bin/flatpak run --branch=stable --command=chrome "
            "com.google.Chrome @@u %U @@\n")
        (system / "firefox.desktop").write_text("[Desktop Entry]\nName=Firefox\nExec=firefox %u\n")
        (system / "code.desktop").write_text("[Desktop Entry]\nName=Visual Studio Code\nExec=/usr/share/code/code %F\n")
        (user / "code.desktop").write_text("[Desktop Entry]\nName=Visual Studio Code\nExec=/usr/share/code/code "
                                           "--new-window %F\nComment=mine\n")
        apps = {a["id"]: a for a in takepart.candidates([system], user)}
        assert set(apps) == {"chromium_chromium.desktop", "com.google.Chrome.desktop", "code.desktop"}, apps
        assert apps["code.desktop"]["path"] == user / "code.desktop" and not any(a["ready"] for a in apps.values())
        for a in apps.values():
            takepart.prepare(a, user)
        chromium = (user / "chromium_chromium.desktop").read_text()
        assert "Exec=env BAMF_DESKTOP_FILE_HINT=/x.desktop /snap/bin/chromium --force-renderer-accessibility %U" \
            in chromium and "Exec=/snap/bin/chromium --force-renderer-accessibility\n" in chromium, chromium
        assert chromium.index(takepart.MARK + "=copy") < chromium.index("[Desktop Action"), chromium
        assert "com.google.Chrome --force-renderer-accessibility @@u" in (user / "com.google.Chrome.desktop").read_text()
        mine = (user / "code.desktop").read_text()
        assert "code --force-renderer-accessibility --new-window %F" in mine and "edited" in mine and "mine" in mine
        again = {a["id"]: a for a in takepart.candidates([system], user)}
        assert all(a["ready"] and a["ours"] for a in again.values()), again
        takepart.prepare(again["code.desktop"], user)                    # (twice: one flag)
        assert (user / "code.desktop").read_text().count(takepart.FLAG) == 1
        pid = proc / "123"
        pid.mkdir()
        (pid / "cmdline").write_bytes(b"/snap/chromium/3569/usr/lib/chromium-browser/chrome\0--type=renderer\0")
        assert takepart.running(list(again.values()), str(proc)) == ["Chromium"]
        for a in again.values():
            takepart.undo(a, user)
        assert not (user / "chromium_chromium.desktop").exists() and not (user / "com.google.Chrome.desktop").exists()
        assert (user / "code.desktop").read_text() == "[Desktop Entry]\nName=Visual Studio Code\nExec=/usr/share/" \
            "code/code --new-window %F\nComment=mine\n", (user / "code.desktop").read_text()
        assert not (system / "firefox.desktop").read_text().count(takepart.FLAG)


def check_caret():
    """Following the typing cursor (caret.py): the place read from dbus-send's answer; at the end of a text (no
    character there) the previous character's right edge; a burst of moves asks only for the newest; the reading
    ruler follows the typing cursor until the pointer is moved, then the pointer again."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import caret
    assert caret.parse_extents("   int32 128   int32 107   int32 3   int32 19") == (128, 107, 3, 19)
    assert caret.parse_extents("Error org.a11y...") is None
    asked = []

    def run(cmd, **kw):
        off = int(cmd[-2].split(":")[1])
        asked.append(off)
        out = "int32 0 int32 0 int32 0 int32 0" if off >= 10 else "int32 %d int32 50 int32 6 int32 18" % (100 + 6 * off)
        return types.SimpleNamespace(returncode=0, stdout=out)
    w = caret.AtspiCaret(run)
    w.address = "unix:path=/nowhere"
    assert w.extents(":1.2", "/a", 3) == (118, 50, 6, 18)
    assert w.extents(":1.2", "/a", 10) == (100 + 6 * 9 + 6, 50, 1, 18)    # end of the text: after the last character
    asked.clear()
    got = []
    w.moved.connect(lambda *r: got.append(r))
    w.latest = (":1.2", "/a", 1)                # a burst: only the newest is asked
    w.latest = (":1.2", "/a", 5)
    w._ask()
    assert asked == [5] and got == [(130, 50, 6, 18)], (asked, got)
    w.last_item, w.last_rect = (":1.2", "/a", 5), (130, 50, 6, 18)    # asked again (a window may have moved):
    w.latest = w.last_item + (True,)                                 # the same place says nothing,
    w._ask()
    assert len(got) == 1, got
    moved = run                                                       # a place that changed is reported
    w.run = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="int32 280 int32 250 int32 6 int32 18")
    w.latest = w.last_item + (True,)
    w._ask()
    assert got[-1] == (280, 250, 6, 18), got
    w.run = moved
    from unhindered.ui import ruler as rmod
    from unhindered.ui.widgets import Store
    store = Store()                             # (the checks' temporary settings: the ruler is off)
    r = rmod.Ruler(store)
    pointer = [(500, 500)]
    from unhindered.ui import pointer as pmod
    real_cursor = pmod.QCursor
    pmod.QCursor = types.SimpleNamespace(pos=lambda: types.SimpleNamespace(x=lambda: pointer[0][0],
                                                                           y=lambda: pointer[0][1]))
    try:
        r._caret_moved(300, 200, 2, 20)
        assert r.point() == ((301.0, 210.0), False), r.point()
        pointer[0] = (505, 503)                 # a small wobble of a head pointer: the typing cursor still leads
        assert r.point()[0] == (301.0, 210.0)
        r.view.style = "underline"              # the typing cursor's own line is underlined (not half a band lower)
        r.tick()
        top, h = r.view.band
        assert abs(top + h - 222) <= 1, r.view.band
        g = r.view.geometry()                   # the desktop keeps the overlay off its top bar (GNOME: 26 px lower):
        r.view.move(g.x(), g.y() + 26)          # the line drawn stays on the same place of the screen
        r.tick()
        top, h = r.view.band
        assert abs(top + h - (222 - 26)) <= 1 and r.view.geometry().y() == g.y() + 26, (r.view.band, r.view.geometry())
        pointer[0] = (700, 600)                 # the pointer moved: it leads again
        assert r.point()[0] == (700, 600)
    finally:
        pmod.QCursor = real_cursor
        r.close()


def check_caret_atspi():
    """The typing cursor of a real GTK program through the accessibility interface, in a throwaway Xvfb display with
    its own session bus (never the desktop session): every place reported, the field's text and cursor read back
    (reading from the cursor), the interface switched on while followed and back after (tests/caretsandbox.py)."""
    import subprocess
    if sys.platform != "linux" or not all(shutil.which(t) for t in ("xvfb-run", "dbus-run-session", "dbus-send")) \
            or not os.path.exists("/usr/libexec/at-spi-bus-launcher"):
        raise Skip("needs Linux with xvfb-run, dbus-run-session and AT-SPI")
    if subprocess.run(["/usr/bin/python3", "-c", "import gi; gi.require_version('Gtk', '3.0'); "
                       "from gi.repository import Gtk"], capture_output=True).returncode:
        raise Skip("needs the system's Python with GTK 3 (python3-gi)")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS",
                                                            "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")}
    env["QT_QPA_PLATFORM"] = "offscreen"
    r = subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", sys.executable, str(ROOT / "tests" /
                                                                                         "caretsandbox.py")],
                       capture_output=True, text=True, timeout=90, env=env)
    assert "CARET OK" in r.stdout, (r.stdout + r.stderr)[-2000:]


def check_wayland_front():
    """Wayland does not say which window is in front: the accessibility interface does. The window list is read
    from dbus-send's answers (program from each application's root, title from each window, "active" from bit 1 of
    its state), this program's own windows left out; focused_info / open_windows use it on Wayland only."""
    from unhindered import caret, system
    replies = {
        ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root", "GetChildren"):
            'array [ struct { string ":1.29" object path "/org/a11y/atspi/accessible/root" } '
            'struct { string ":1.26" object path "/org/a11y/atspi/accessible/root" } ]',
        (":1.29", "/org/a11y/atspi/accessible/root", "Get"): 'variant       string "mousepad"',
        (":1.29", "/org/a11y/atspi/accessible/root", "GetChildren"):
            'array [ struct { string ":1.29" object path "/org/a11y/atspi/accessible/756" } '
            'struct { string ":1.29" object path "/org/a11y/atspi/accessible/900" } ]',
        (":1.29", "/org/a11y/atspi/accessible/756", "Get"): 'variant       string "Notes - Mousepad"',
        (":1.29", "/org/a11y/atspi/accessible/756", "GetState"): "array [ uint32 1126170882 uint32 0 ]",
        (":1.29", "/org/a11y/atspi/accessible/900", "Get"): 'variant       string "Find"',
        (":1.29", "/org/a11y/atspi/accessible/900", "GetState"): "array [ uint32 1126170880 uint32 0 ]",
    }

    def run(cmd, **kw):
        method = cmd[5].split(".")[-1]
        out = replies.get((cmd[3].split("=", 1)[1], cmd[4], method), "")
        return types.SimpleNamespace(returncode=0 if out else 1, stdout=out)
    got = caret.atspi_windows("unix:path=/nowhere", run, skip_pid=lambda svc: svc == ":1.26")
    assert got == [(":1.29", "/org/a11y/atspi/accessible/756", "mousepad", "Notes - Mousepad", True),
                   (":1.29", "/org/a11y/atspi/accessible/900", "mousepad", "Find", False)], got
    w = caret.ActiveWindow()
    w.window = (":1.29", "/org/a11y/atspi/accessible/756", "mousepad", "Notes - Mousepad")
    assert w.front() == (("mousepad",), "Notes - Mousepad")
    real = system.FRONT, system.WINDOWS, system.wayland
    system.FRONT, system.WINDOWS = w.front, lambda: [(("mousepad",), "Notes - Mousepad")]
    try:
        system.wayland = lambda env=None: True
        if system.PLATFORM == "linux":
            assert system.focused_info() == (("mousepad",), "Notes - Mousepad")
            assert system.open_windows() == [(("mousepad",), "Notes - Mousepad")]
        system.wayland = lambda env=None: False         # (X11: not used)
        assert system.focused_info(run=lambda *a, **k: "") != (("mousepad",), "Notes - Mousepad")
    finally:
        system.FRONT, system.WINDOWS, system.wayland = real


def check_portal_screenshot_file():
    """Wayland screenshots come from the desktop's portal as a file in the Pictures folder: the new (or rewritten)
    one is taken, never an older screenshot of the person's."""
    from pathlib import Path
    from unhindered.portal import new_shot
    old, mine = Path("/p/Screenshot.png"), Path("/p/Screenshot-1.png")
    assert new_shot({old: 100.0}, {old: 100.0}) is None
    assert new_shot({old: 100.0}, {old: 100.0, mine: 105.0}) == mine
    assert new_shot({old: 100.0}, {old: 107.0}) == old                 # (the portal rewrote its fixed name)
    assert new_shot({}, {old: 101.0, mine: 103.0}) == mine


def check_wayland_xcb_and_pointer():
    """On Wayland the app runs through Xwayland unless a Qt platform was picked (its overlays can be placed there),
    and the pointer's place is where the head pointer was put (Wayland does not tell it)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.app import x11_on_wayland
    from unhindered import system
    if system.PLATFORM == "linux":
        env = {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}
        assert x11_on_wayland(env) and env["QT_QPA_PLATFORM"] == "xcb"
        env = {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0", "QT_QPA_PLATFORM": "wayland"}
        assert not x11_on_wayland(env) and env["QT_QPA_PLATFORM"] == "wayland"      # (the person's choice stays)
        assert not x11_on_wayland({"XDG_SESSION_TYPE": "wayland"})                  # (no Xwayland: native)
    assert not x11_on_wayland({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"})
    from unhindered.ui import pointer
    real = pointer.HEAD, system.wayland
    try:
        pointer.HEAD, system.wayland = (lambda: (640, 745)), (lambda env=None: True)
        assert (pointer.pos().x(), pointer.pos().y()) == (640, 745)
        pointer.HEAD = lambda: None             # (not placed by the head: the toolkit's answer)
        assert pointer.pos() is not None
    finally:
        pointer.HEAD, system.wayland = real


def check_program_profiles():
    """A profile per program: the program in front read from xprop's WM_CLASS; switching only when the program in
    front changes; no rule (or a deleted profile) = the person's own profile; a profile picked by hand stays until the
    next program change and becomes their own; a held button waits; switched off = back to their own."""
    from unhindered import system
    from unhindered.programprofiles import Switcher, dump, match, names_of_app, rules
    props = ("xprop", "-id", "0x3a00007", "WM_CLASS", "_NET_WM_NAME", "WM_NAME")
    out = {("xprop", "-root", "_NET_ACTIVE_WINDOW"): "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007",
           props: 'WM_CLASS(STRING) = "Navigator", "firefox"\n'
                  '_NET_WM_NAME(UTF8_STRING) = "Chromium \\"tips\\" - YouTube \u2014 Mozilla Firefox"\n'
                  'WM_NAME(STRING) = "old"'}
    if system.PLATFORM == "linux":
        assert system.focused_info(lambda cmd: out[tuple(cmd)]) == (
            ("navigator", "firefox"), 'Chromium "tips" - YouTube \u2014 Mozilla Firefox')
        out[props] = 'WM_CLASS(STRING) = "libreoffice", "LibreOffice 24.2"\nWM_NAME(STRING) = "Doc"'
        assert system.focused_info(lambda cmd: out[tuple(cmd)]) == (("libreoffice", "libreoffice 24.2"), "Doc")
    r = rules({"program_profiles": dump({"Anki": "Study", "firefox": "Web"})})     # (the first form still reads)
    assert [x["match"] for x in r] == [["anki"], ["firefox"]] and match(r, ("navigator", "firefox")) == "Web"
    assert rules({"program_profiles": "{broken"}) == [] and match(r, ("firefox-esr",)) == "Web"
    assert match(r, ("notfirefox",)) is None
    # by app is strict; by title separate; both together; title rules first
    rs = rules({"program_profiles": dump([
        {"name": "Chromium", "match": ["chromium", "chromium-browser"], "profile": "Web"},
        {"name": "Firefox", "match": ["firefox"], "title": "*youtube*", "profile": "Video"},
        {"name": "", "match": [], "title": "Private Browsing", "profile": "Private"},
        {"name": "Office", "match": ["libreoffice-*"], "profile": "Office"}])})
    ff = ("navigator", "firefox")
    assert match(rs, ff, "Chromium tips - Mozilla Firefox") is None          # a title saying "Chromium": not Chromium
    assert match(rs, ff, "Chromium tips - YouTube — Mozilla Firefox") == "Video"
    assert match(rs, ("chromium-browser",), "YouTube - Chromium") == "Web"   # YouTube in Chromium: not the Firefox rule
    assert match(rs, ff, "Mozilla Firefox Private Browsing") == "Private"
    assert match(rs, ("libreoffice", "libreoffice-calc"), "Sheet") == "Office"
    sw = Switcher("Default")
    have3 = ["Default", "Video", "Web"]
    assert sw.tick(ff, "Default", rs, have3, title="News — Mozilla Firefox") is None
    assert sw.tick(ff, "Default", rs, have3, title="Cats - YouTube — Mozilla Firefox") == "Video"   # another tab
    assert sw.tick(ff, "Video", rs, have3, title="News — Mozilla Firefox") == "Default"
    from unhindered.ui.profilespage import fuzzy
    assert fuzzy("chrm", "Chromium Web Browser") and fuzzy("web chr", "Chromium Web Browser")
    assert not fuzzy("chrx", "Chromium Web Browser")
    assert names_of_app({"id": "org.gimp.GIMP.desktop", "exec": "/usr/bin/flatpak run org.gimp.GIMP %U"}) == \
        ["org.gimp.gimp", "gimp"]
    assert names_of_app({"id": "chromium_chromium.desktop", "exec": "env BAMF=1 /snap/bin/chromium %U"}) == \
        ["chromium_chromium", "chromium"]
    assert names_of_app({"id": "libreoffice-writer.desktop", "exec": "libreoffice --writer %U",
                         "wmclass": "libreoffice-writer"}) == ["libreoffice-writer"]
    have = ["Default", "Study", "Web"]
    sw = Switcher("Default")
    assert sw.tick(("anki",), "Default", r, have) == "Study"
    assert sw.tick(("anki",), "Study", r, have) is None                # same program: nothing
    assert sw.tick(None, "Study", r, have) is None                     # our own window: nothing
    assert sw.tick(("gimp",), "Study", r, have) == "Default"           # no rule: own profile
    assert sw.tick(("firefox",), "Default", r, have, False, now=10.0) is None     # a mouse button held: later
    assert sw.tick(("firefox",), "Default", r, have, True, now=10.6) == "Web" and abs(sw.waited - 0.6) < 1e-9
    assert sw.tick(("gimp",), "Web", r, have, False, now=20.0) is None
    assert sw.tick(("gimp",), "Web", r, have, False, now=21.9) is None
    assert sw.tick(("gimp",), "Web", r, have, False, now=22.1) == "Default"       # held too long: switched anyway
    assert sw.tick(("firefox",), "Default", r, have) == "Web" and sw.waited == 0
    sw.manual("Study")                                                 # picked by hand
    assert sw.tick(("firefox",), "Study", r, have) is None
    assert sw.tick(("gimp",), "Study", r, have) is None                # its own profile is now Study
    assert sw.tick(("firefox",), "Study", r, have) == "Web"
    assert sw.tick(("gimp",), "Web", r, have) == "Study"
    assert sw.tick(("anki",), "Study", [{"name": "Anki", "match": ["anki"], "profile": "Gone"}], have) is None  # deleted profile: own one (in use)
    sw.manual("Default")
    assert sw.restore("Web", have) == "Default"


from tests.ocrtext import OCR_EN, OCR_NL, render_text  # noqa: E402


def check_benchmark_advice():
    """What this computer can run (benchmark.py): a part measured in its own child process (word suggestions, real);
    a part that ends badly or takes too long is "not here", never a crash; the advice per feature from measurements
    (a fast computer: all well; a slow one: the light camera setting, the light dictation model, hands off; no AVX:
    no face tracking); the settings that follow it."""
    from unhindered import benchmark as b
    res = b.measure(parts=["words"])
    assert "ms" in res["words"] and res["words"]["memory_mb"] > 0, res
    assert set(res["specs"]) >= {"cores", "memory_gb", "avx", "avx2"}
    real = b._command
    b._command = lambda name: [sys.executable, "-c", "import os; os._exit(132)"]     # (as an illegal instruction ends)
    try:
        assert b.measure(parts=["speech"])["speech"]["error"].startswith("ended")
        b._command = lambda name: [sys.executable, "-c", "import time; time.sleep(5)"]
        assert b.measure(parts=["speech"], timeout=0.5)["speech"]["error"].startswith("too slow")
    finally:
        b._command = real
    fast = {"specs": {"avx": True, "memory_gb": 16, "cores": 8}, "face": {"ms": 10}, "hands": {"ms": 30},
            "speech": {"speed": 15}, "dictation_base": {"speed": 7}, "dictation_small": {"speed": 2.5},
            "ocr": {"paddle": {"part_s": 0.2, "screen_s": 1.0}}, "words": {"ms": 1}}
    assert all(level == b.GOOD for _, level, _ in b.advice(fast)) and b.settings_for(fast) == {}
    slow = {"specs": {"avx": True, "memory_gb": 3, "cores": 2}, "face": {"ms": 40}, "hands": {"ms": 400},
            "speech": {"speed": 2}, "dictation_base": {"speed": 1.8}, "dictation_small": {"speed": 0.6},
            "ocr": {"paddle": {"part_s": 3, "screen_s": 20}, "tesseract": {"part_s": 0.8, "screen_s": 3.5}},
            "words": {"ms": 5}}
    levels = {k: level for k, level, _ in b.advice(slow)}
    assert levels == {"head": b.LIGHT, "hands": b.OFF, "speech": b.LIGHT, "dictation": b.LIGHT, "ocr": b.GOOD,
                      "words": b.GOOD, "always": b.GOOD}, levels
    assert b.settings_for(slow) == {"performance": "old", "dictate_model": "base", "ocr_engine": "tesseract",
                                    "features": {"hands": False}}, b.settings_for(slow)
    old = dict(slow, specs={"avx": False, "memory_gb": 2}, face={"error": "no AVX"}, hands={"error": "no AVX"})
    levels = {k: level for k, level, _ in b.advice(old)}
    assert levels["head"] == b.OFF and levels["hands"] == b.OFF and levels["always"] == b.GOOD
    assert b.settings_for(old)["features"] == {"head_pointer": False, "face": False, "hands": False}
    one = dict(fast, specs={"avx": False, "memory_gb": 2, "cores": 1}, face={"ms": 12}, hands={"ms": 42})
    levels = {k: level for k, level, _ in b.advice(one)}   # (measured: a 1-core VM; each fast, both fill the core)
    assert levels["head"] == b.GOOD and levels["hands"] == b.OFF, levels
    levels = {k: level for k, level, _ in b.advice(dict(one, specs={"cores": 2}))}
    assert levels["hands"] == b.LIGHT, levels
    levels = {k: level for k, level, _ in b.advice(dict(one, specs={"cores": 1}, face={"ms": 25}))}
    assert levels["head"] == b.LIGHT, levels                 # (25 ms x 30 a second is too much for one core)
    lines = b.text(old)
    assert "AVX no" in lines and "[off]" in lines, lines


def check_ocr():
    """Text from the screen (OCR), with each installed engine (Tesseract; PaddleOCR's models run by OpenCV): Dutch and
    English screen text read word for word, also tiny (9 px) and light on dark; with two columns the paragraph under
    a point is the one there; two close columns of lines that Tesseract reads row by row across both are read column
    by column; a word broken at the end of a line is joined again; the word and the sentence under a point. PaddleOCR
    also reads text over a busy picture."""
    from unhindered import ocr
    engines = [e for e in ocr.ENGINES if ocr.installed(e)]
    if not engines:
        raise Skip("no OCR engine (install-dev.sh puts them in models/ocr and models/ocr-pp)")
    if ocr.find() is not None:
        assert ocr.languages() == "nld+eng", ocr.languages()
    for engine in engines:
        rec = lambda pic, **kw: ocr.recognise(pic, engine=engine, **kw)       # noqa: E731
        norm = lambda t: " ".join(t.split())                                        # noqa: E731
        assert norm(ocr.text_of(rec(render_text([OCR_NL])))) == OCR_NL
        assert norm(ocr.text_of(rec(render_text([OCR_NL]), block=True))) == OCR_NL     # a picked part
        assert norm(ocr.text_of(rec(render_text([OCR_EN], px=10)))) == OCR_EN
        tiny = ocr.text_of(rec(render_text([OCR_EN], px=9))).split()       # 9 px: a letter may be off
        assert sum(a == b for a, b in zip(tiny, OCR_EN.split())) >= len(OCR_EN.split()) - 1, tiny
        assert norm(ocr.text_of(rec(render_text([OCR_EN], bg=(30, 32, 36), fg=(220, 220, 220))))) == OCR_EN
        words = rec(render_text([OCR_NL, OCR_EN], w=1000))
        assert ocr.paragraph_at(words, 200, 40) == OCR_NL and ocr.paragraph_at(words, 700, 40) == OCR_EN
        assert ocr.paragraph_at(words, 500, 250) == ""                              # nothing near: nothing
        left = ["Save your changes before closing the window.", "Search results for your recent query appear.",
                "Battery low: plug in your charger soon now."]
        right = ["Controleer je e-mail en bevestig je account.", "Het bestand kon niet worden geopend, sorry.",
                 "Je hebt drie nieuwe meldingen ontvangen."]
        both = ocr.text_of(rec(render_text(["\n".join(left), "\n".join(right)], w=620)))
        assert both.split() == " ".join(left + right).split(), both
        line = rec(render_text([OCR_EN], w=900))                     # the word under the pointer
        first = min(line, key=lambda w: (w.box[1], w.box[0]))
        x, y = first.box[0] + first.box[2] / 2, first.box[1] + first.box[3] / 2
        assert ocr.word_at(line, x, y) == OCR_EN.split()[0].strip(".,;:!?"), (ocr.word_at(line, x, y), first)
        assert ocr.word_at(line, x, y + 500) == ""                                   # nothing near
        W = ocr.Word
        near = [W('"Hello,"', 90, (10, 10, 50, 12), 1, 1, 1), W("world", 90, (70, 10, 50, 12), 1, 1, 1)]
        assert ocr.word_at(near, 30, 15) == "Hello" and ocr.word_at(near, 125, 15) == "world"   # (5 px past it: nearest)
        dutch = rec(render_text([OCR_NL], w=320))                    # the sentence there, over its lines
        at = next(w for w in dutch if w.text == "half")
        assert ocr.sentence_at(dutch, at.box[0] + 3, at.box[1] + 3) == OCR_NL.split(". ")[0] + "."
        at = next(w for w in dutch if w.text.startswith("niet"))
        assert ocr.sentence_at(dutch, at.box[0] + 3, at.box[1] + 3) == OCR_NL.split(". ")[1]
        assert ocr.sentence_at(dutch, 200, 900) == ""
    if "paddle" in engines:                     # text over a busy picture (Tesseract: 9% of the letters wrong there)
        import cv2
        rng = np.random.default_rng(3)
        busy = cv2.resize(rng.integers(0, 255, (26, 90, 3), dtype=np.uint8), (900, 260), interpolation=cv2.INTER_CUBIC)
        busy[render_text([OCR_EN], px=18, bg=(0, 0, 0), fg=(255, 255, 255)).min(axis=2) > 128] = 255
        # (white letters over coloured blotches: Tesseract read nothing at all)
        got = " ".join(ocr.text_of(ocr.recognise(busy, engine="paddle")).split())
        assert got == OCR_EN, got
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "5\t1\t1\t1\t1\t1\t0\t0\t40\t10\t95\tvoor-\n5\t1\t1\t1\t2\t1\t0\t12\t40\t10\t95\tbeeld\n"
           "5\t1\t1\t1\t2\t2\t50\t12\t9\t10\t10\t~\n")
    assert ocr.text_of(ocr.parse_tsv(tsv)) == "voorbeeld"                       # (the unsure "~" left out)


def check_binding_editor():
    """The binding edit window: a trigger splits into rows (and / then, gesture, count, hold time) and joins back the
    same; "+ and" / "+ then" add rows (flat steps); removing the first row makes the next one first; a combination
    that cannot work cannot be saved; a binding keeps its own name; count and hold time are picked from lists (an
    unusual hold time from a file is kept)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QComboBox
    qt = QApplication.instance() or QApplication([])
    assert qt is not None
    from unhindered.bindings import clean, describe, title
    from unhindered.ui import bindingedit as be
    for t in ("Kiss", "Kiss_x3", "Kiss@1.5", "Kiss_x2>Brows_Up@2", "Rock+Victory", "Say:hallo>Kiss", "Mouth_Open@0.5",
              "Brows_Up_x5>Frown_x3>Smile+Wink_Left+Rock", "Kiss+Smile@1>Rock_x2>Fingers_4"):
        assert be.join(be.split(t)) == t, (t, be.split(t))
    d = be.BindingEditor(None, binding("Brows_Up_x5", "left_tap"), config.load_config())
    d._add_row(be.THEN)
    d.rows[-1].gesture.setCurrentIndex(d.rows[-1].gesture.findData("Frown"))
    d.rows[-1].count.setValue(3)
    d._add_row(be.THEN)
    for g in ("Wink_Left", "Rock"):
        d._add_row(be.AND)
        d.rows[-1].gesture.setCurrentIndex(d.rows[-1].gesture.findData(g))
    d.rows[2].gesture.setCurrentIndex(d.rows[2].gesture.findData("Smile"))
    assert d.ok.isEnabled() and d.trigger() == "Brows_Up_x5>Frown_x3>Smile+Wink_Left+Rock", d.trigger()
    assert "then" in d.summary.text(), d.summary.text()
    d._remove_row(d.rows[0])                    # the frowns come first now
    assert d.trigger() == "Frown_x3>Smile+Wink_Left+Rock" and d.rows[0].link_value() == "", d.trigger()
    d.rows[2].gesture.setCurrentIndex(d.rows[2].gesture.findData("Smile"))     # the same gesture twice in one step
    assert not d.ok.isEnabled()
    d = be.BindingEditor(None, binding("Kiss_x2@1.5", "left_tap", repeat=100), config.load_config())
    assert d.gesture.currentData() == "Kiss" and d.count.value() == 2 and d.hold.value() == 1.5 and d.ok.isEnabled()
    d.gesture.setCurrentIndex(d.gesture.findData("Mouth_Open"))     # open mouth can be counted too
    assert d.ok.isEnabled() and d.result_binding()["trigger"] == "Mouth_Open_x2@1.5"
    d.count.setValue(1)
    assert d.ok.isEnabled() and d.result_binding()["trigger"] == "Mouth_Open@1.5"
    k = be.BindingEditor(None, binding("Key:ctrl f13@2", "left_tap"), config.load_config())
    assert k.gesture.currentData() == be.KEY and k.key.edit.text() == "ctrl+f13" and k.ok.isEnabled()
    k.key.edit.setText("alt+f14")
    assert k.result_binding()["trigger"] == "Key:alt f14@2"
    k.key.edit.setText("nokey")
    assert not k.ok.isEnabled()
    k.key.edit.setText("end")                   # (End is a binding like any other now: allowed)
    assert k.ok.isEnabled()
    n = be.BindingEditor(None, binding("Kiss@2.7", "tracking_off"), config.load_config())
    from PySide6.QtWidgets import QSpinBox
    assert isinstance(n.hold, QComboBox) and isinstance(n.count, QSpinBox)
    assert n.count.text() == "once" and n.count.maximum() == 99    # any count: 26 raised eyebrows can be a letter
    z = be.BindingEditor(None, binding("Brows_Up", "press_keys", "z"), config.load_config())
    z.count.setValue(26)
    assert z.ok.isEnabled() and z.result_binding()["trigger"] == "Brows_Up_x26" and "26 times" in z.summary.text()
    z.gesture.setCurrentIndex(z.gesture.findData("Nod"))     # a nod is a moment: counted, never held
    assert not z.rows[0].hold.isVisibleTo(z) and z.rows[0].count.isVisibleTo(z)
    z.gesture.setCurrentIndex(z.gesture.findData("Dwell"))   # a dwell: once, on its own
    assert not z.rows[0].count.isVisibleTo(z) and z.result_binding()["trigger"] == "Dwell"
    z.gesture.setCurrentIndex(z.gesture.findData(be.KEY))    # keys and pedals can be counted (pressed twice)
    z.key.edit.setText("f13")
    z.count.setValue(2)
    assert z.ok.isEnabled() and z.result_binding()["trigger"] == "Key:f13_x2", z.result_binding()["trigger"]
    assert n.hold.value() == 2.7 and n.hold.currentText() == "held 2.7 s"              # kept, shown in words
    assert n.picker.chosen.text() == n.picker.what.currentText() != "Move the pointer", n.picker.chosen.text()
    from unhindered.ui.actionpick import ActionDialog      # the gesture is picked in a dialog: categories, then gestures
    row = z.rows[0]
    assert row.gesture.isHidden() and row.pick.text().startswith("A key or switch")
    cats = dict(be.trigger_categories([row.gesture.itemData(i) for i in range(row.gesture.count())]))
    assert "Kiss" in cats["Face"] and "Mouth_Open" in cats["Head & mouth"] and be.KEY in cats["Keys & switches"]
    assert "Left_Victory" in cats["Left hand"] and "Victory" in cats["Hands"] and "Other" not in cats, cats.keys()
    real_exec = ActionDialog.exec
    seen = {}

    def pick(self):
        seen["cats"] = [self.cat_list.item(i).text() for i in range(self.cat_list.count())]
        seen["ok"] = self.ok.text()
        self.search.setText("smile")
        return True
    ActionDialog.exec = pick
    try:
        row.open_dialog()
    finally:
        ActionDialog.exec = real_exec
    assert seen["cats"][0] == "Face" and seen["ok"] == "Choose", seen
    assert z.result_binding()["trigger"].startswith("Smile") and row.pick.text().startswith("Smile"), row.pick.text()
    n.hold.setCurrentIndex(n.hold.findData(0.0))
    assert n.hold.currentText() == "not held" and n.result_binding()["trigger"] == "Kiss"
    n.name.setText("  Stop tracking  ")
    b = n.result_binding()
    assert b["name"] == "Stop tracking" and title(b) == "Stop tracking", b
    assert clean([b])[0]["name"] == "Stop tracking" and title(binding("Kiss", "left_tap")) == describe("Kiss")
    assert be.BindingEditor(None, b, config.load_config()).name.text() == "Stop tracking"


def check_binding_triggers():
    """The bindings' edit page's trigger kinds in the engine: a kiss held 1 s ("Kiss@1") acts once it has lasted that
    long, a shorter kiss does not; a face combination "kiss, then raise eyebrows" acts without any hand, the eyebrows
    alone do not; a binding's own gap decides whether two quick kisses are one or a double."""
    BROWS = {"browInnerUp": 0.9, "browOuterUpLeft": 0.9, "browOuterUpRight": 0.9}

    def taps(bs, script, frames=90, code=0x110):
        run(engine(bs, script, mode="joystick", virtual=True), frames)
        return [f for f, c, d in EVENTS if d and c == code]
    long_kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 70 else {})        # noqa: E731
    short_kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 30 else {})       # noqa: E731
    held = taps([binding("Kiss@1", "left_tap")], long_kiss)
    assert len(held) == 1 and held[0] >= 10 + 30, held           # (not before 1 s of kissing)
    assert taps([binding("Kiss@1", "left_tap")], short_kiss) == []
    then = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 25 else BROWS if 32 <= n < 60 else {})  # noqa: E731
    only_brows = lambda n: (0.0, 0.0, BROWS if 32 <= n < 60 else {})                       # noqa: E731
    assert len(taps([binding("Kiss>Brows_Up", "left_tap")], then)) == 1
    assert taps([binding("Kiss>Brows_Up", "left_tap")], only_brows) == []
    two = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 22 or 28 <= n < 40 else {})   # 0.2 s apart  # noqa: E731
    assert taps([binding("Kiss_x2", "left_tap", gap=0.4)], two) == []        # back within 0.4 s: the same kiss
    assert len(taps([binding("Kiss_x2", "left_tap", gap=0.1)], two)) == 1


def check_repeats():
    """Gestures repeated in a row: with 'Kiss twice' and 'Kiss 3 times' both bound, three kisses give only the
    3-times action and two kisses the twice action (after a short wait for a third); the counter shows 3; with only
    'twice' bound, four kisses do nothing."""
    from unhindered.gesturenames import repeat_of
    assert repeat_of("Kiss_x3") == ("Kiss", 3) and repeat_of("Kiss") == ("Kiss", 1)
    assert repeat_of("Right_Pinch_x2") == ("Right_Pinch", 2) and repeat_of("Fingers_1") == ("Fingers_1", 1)

    def kisses(count):
        starts = [10 + 15 * i for i in range(count)]          # 0.27 s kisses, 0.23 s apart
        return lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if any(s <= n < s + 8 for s in starts) else {})

    shown = []                                  # the counts the Test page would show (Gestures.counts)

    def presses(bs, count, frames=150):
        shown.clear()
        run(engine(bs, kisses(count), mode="joystick"), frames,
            lambda n, e: shown.append(e.gest.counts(time.monotonic()).get("Kiss", 0) if e.gest else 0))
        return {"left": len([f for f, c, d in EVENTS if d and c == 0x110]),
                "right": len([f for f, c, d in EVENTS if d and c == 0x111])}
    both = [binding("Kiss_x2", "left_tap"), binding("Kiss_x3", "right_tap")]
    assert presses(both, 3) == {"left": 0, "right": 1}, presses(both, 3)
    assert max(shown) == 3, max(shown)          # the counter reached 3 (shown as "Kiss ×3")
    assert presses(both, 2) == {"left": 1, "right": 0}, presses(both, 2)
    only_twice = [binding("Kiss_x2", "left_tap")]
    assert presses(only_twice, 4) == {"left": 0, "right": 0}, presses(only_twice, 4)      # (not twice, and twice)
    assert presses(only_twice, 2) == {"left": 1, "right": 0}, presses(only_twice, 2)
    # a slower pace (0.5 s holds, 0.73 s apart): the twice action waited only until the second kiss let go and
    # fired before the third, then the 3-times action came as well
    def slow(count):
        starts = [10 + 22 * i for i in range(count)]
        return lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if any(s <= n < s + 15 for s in starts) else {})
    for count, want in ((3, {"left": 0, "right": 1}), (2, {"left": 1, "right": 0})):
        run(engine(both, slow(count), mode="joystick", virtual=True), 170)
        got = {"left": len([f for f, c, d in EVENTS if d and c == 0x110]),
               "right": len([f for f, c, d in EVENTS if d and c == 0x111])}
        assert got == want, (count, got)
    # a new single kiss well after a series counts as one: the old series' count is not shown again
    late = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if any(s <= n < s + 8 for s in (10, 25, 40)) or 110 <= n < 140
                      else {})
    shown.clear()
    run(engine(both, late, mode="joystick"), 150,
        lambda n, e: shown.append(e.gest.counts(time.monotonic()).get("Kiss", 0) if e.gest else 0))
    assert max(shown[:60]) == 3 and max(shown[115:]) == 0, (shown[:60], shown[110:])


def check_repeat_timing():
    """Counting in a row per gesture (Face page): two kisses 0.4 s apart count as Kiss x2 by default (pause up to
    0.7 s); with the kiss's own 'next one within' at 0.3 s they are two single kisses; a damaged setting is ignored."""
    from unhindered.engine import repeat_timing
    assert repeat_timing({"repeat_timing": "not json"}) == {}
    assert repeat_timing({"repeat_timing": json.dumps({"Kiss": {"pause": 0.3, "x": 1, "within": -1}})}) == \
        {"Kiss": {"pause": 0.3}}
    two = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 18 or 30 <= n < 38 else {})
    def lefts(**prof):
        run(engine([binding("Kiss_x2", "left_tap")], two, mode="joystick", **prof), 90)
        return len([f for f, c, d in EVENTS if d and c == 0x110])
    assert lefts() == 1, lefts()
    assert lefts(repeat_timing=json.dumps({"Kiss": {"pause": 0.3}})) == 0
    assert lefts(repeat_timing=json.dumps({"Smile": {"pause": 0.3}})) == 1     # another gesture's setting
    # open mouth counts in a row too (and the counter shows it): two quick openings = Mouth_Open_x2
    shown = []
    def mouth(n, e):
        e.tracker.mouth = 1.0 if 10 <= n < 18 or 30 <= n < 38 else 0.0     # (read in the next frame)
        shown.append(e.gest.counts(time.monotonic()).get("Mouth_Open", 0) if e.gest else 0)
    run(engine([binding("Mouth_Open_x2", "left_tap")], lambda n: (0.0, 0.0, {}), mode="gestures"), 90, mouth)
    assert len([f for f, c, d in EVENTS if d and c == 0x110]) == 1 and max(shown) == 2, (EVENTS, shown)


def check_recenter_even():
    """Recenter with a lopsided calibration (left 26 deg, right 3.4): where the head points now becomes the middle of
    the screen, the range split evenly (+-14.9); another setting changing keeps it; a new calibration ends it."""
    class FakeVoice:
        def events(self):
            return ["Say:recenter"] if N[0] == 20 else []

        def held(self):
            return None
    cal = dict(config.load_calibration(), centre_yaw=0.0, centre_pitch=0.0, left=-26.0, right=3.4, up=7.0, down=-8.0)
    config.save_calibration(cal)
    try:
        e = engine([binding("Say:recenter", "recenter")], lambda n: (5.0, 1.0, {}), mode="screen")
        e.voice = FakeVoice()
        boxes = []
        def each(n, e):
            boxes.append(e.live()["box"])
            if n == 40:                         # the window changes an unrelated setting
                e.configure(dict(e.cfg, jitter_px=e.cfg["jitter_px"] + 1), config.load_calibration())
        run(e, 60, each)
        assert boxes[10][:2] == [-26.0, 3.4], boxes[10]
        assert abs(boxes[30][0] + 14.7) < 1e-6 and abs(boxes[30][1] - 14.7) < 1e-6, boxes[30]
        assert boxes[-1] == boxes[30], "an unrelated setting undid the Recenter: %s" % boxes[-1]
    finally:
        config.restore_calibration()


def check_double_trainer():
    """Double trainer: 6 double kisses whose quick second half only reaches 0.55 (threshold 0.7): none recognised
    before; the learned line/timing recognise all 6, nothing in the rests; the engine uses the learned line."""
    import json
    from unhindered import doubles
    names = sorted(set(NAMES) | {"mouthPucker"})
    rows, steps = [], []
    def add(step, pucker, n):
        for _ in range(n):
            rows.append([pucker if nm == "mouthPucker" else 0.0 for nm in names])
            steps.append(step)
    add("relax", 0.0, 60)
    for _ in range(6):
        add("Kiss_x2", 0.0, 5); add("Kiss_x2", 0.9, 8); add("Kiss_x2", 0.0, 4); add("Kiss_x2", 0.55, 4)
        add("Kiss_x2", 0.0, 69); add("relax", 0.0, 60)
    d = Path(tempfile.mkdtemp(dir=TMP))
    np.savez(d / "frames.npz", t=np.arange(len(rows)) / 30.0, step=np.array(steps), blendshapes=np.array(rows),
             pose=np.zeros((len(rows), 6)))
    (d / "meta.json").write_text(json.dumps(dict(blendshape_names=names, centre=[0.0, 0.0], doubles=["Kiss"])))
    cfg = config.load_config()
    cfg.update(thr_Kiss=0.7, face_speed_gate=0)
    lines, report, det = doubles.learn(d, cfg)
    assert det["Kiss"]["before"] == 0 and det["Kiss"]["after"] == 6 and det["Kiss"]["outside"] == 0, report
    assert lines and 0.4 < float(lines[0].split()[3]) <= 0.55, lines
    # the engine with the learned line: a double kiss with a weak second half clicks
    def script(n):
        return (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 18 else {"mouthPucker": 0.55} if 22 <= n < 26 else {})
    run(engine([binding("Kiss_x2", "left_tap")], script, mode="joystick", thr_Kiss=0.7, face_speed_gate=0,
               double_timing=lines), 50)
    assert [f for f, c, dn in EVENTS if dn and c == 0x110], "no click with the learned double line"


def _pad_run(pad_changes, script, frames, cells=None):
    """Keyboard pad with changes (pace, holds, select ...) saved for this run; returns [(frame, typed char)]."""
    from unhindered import pads
    from unhindered.keynames import CODES
    kb = dict(pads.load()["Keyboard"], **pad_changes)
    if cells:
        kb["cells"] = [dict(c, options=cells.get(c["label"], c["options"])) for c in kb["cells"]]   # (by label)
    pads.save({"Keyboard": pads.clean(kb)})
    try:
        run(engine([binding("Brows_Up_x2", "pad", "Keyboard")], script, smoothing_off=True, virtual=True, **SOON), frames)
    finally:
        pads.PATH.unlink(missing_ok=True)
    names = {v: k for k, v in CODES.items()}
    shift, out = False, []
    for f, c, d in EVENTS:
        if c == CODES["shift"]:
            shift = d
        elif d:
            n = names.get(c, "?")
            out.append((f, n.upper() if shift and len(n) == 1 else n))
    return out


ABC, DEF = kb_at("abc"), kb_at("def")           # head at the abc / def cells (test calibration)


def check_pad_scanning():
    """Switch scanning on a pad: rows light up in turn (the head is not used), the switch picks the lit row, then its
    cells light up, then (a cell with several options, like pqrs) its options; the switch picks the lit option (held:
    the capital); a cell with one option acts at once; no pick in SCAN_ROUNDS rounds = back to the rows; the light
    does not move on while the switch is held."""
    from unhindered import pads
    pad = pads.clean(dict(pads.BUILTIN["Keyboard"], scan="rows", scan_s=1.0))
    st = pads.PadState(pad, 0.0)
    out, t = [], 0.0

    def run(until, on=()):
        nonlocal t
        while t < until - 1e-9:
            t = round(t + 1 / 30, 6)
            out.extend(st.feed(t, 0.9, 0.9, set(on), set(), set()))   # (the head points elsewhere: ignored)

    def pick(gesture="Wink_Left", hold=0.1):
        run(t + hold, {gesture})
        run(t + 0.1)
    where = pads.layout(pad)[0]
    row_of = lambda label: where[kb_index(label)][0]                        # noqa: E731
    run(1.5)                                    # the second row lit (jkl mno pqrs; the typed-text line is skipped)
    assert st.scanned(t) == ("rows", row_of("jkl")), st.scanned(t)
    run(1.7, {"Wink_Left"})
    assert st.scanned(t) == ("rows", row_of("jkl"))     # (held: it stays)
    run(1.8)
    assert st.scanned(t) == ("cells", kb_index("jkl")) and st.view(t)["cell"] == kb_index("jkl"), st.scanned(t)
    run(4.0)                                    # the third cell of the row lit: pqrs
    assert st.scanned(t) == ("cells", kb_index("pqrs")), st.scanned(t)
    pick("Brows_Up")                            # (any option gesture is the switch)
    assert st.scanned(t) == ("options", 0) and not out, (st.scanned(t), out)
    run(t + 2.5)                                # p, q, then r lit
    assert st.scanned(t) == ("options", 2), st.scanned(t)
    pick()
    assert out == [pads.action(pad["cells"][kb_index("pqrs")]["options"][2])], out    # r
    assert st.scanned(t)[0] == "rows"
    out.clear()
    run(t + 0.5)                                # the first row (abc def ghi), its first cell, its first option, held
    pick()
    run(t + 0.2)
    pick()
    run(t + 0.2)
    pick(hold=1.0)
    assert out and out[-1] == pads.action("A"), out
    out.clear()
    run(t + 3.5)                                # the fourth row: space / delete / enter cell, then 123 = one option
    assert st.scanned(t) == ("rows", row_of("123")), st.scanned(t)
    pick()
    run(t + 2.4)
    assert st.scanned(t) == ("cells", kb_index("123")), st.scanned(t)
    pick()
    assert out == [pads.action(pad["cells"][kb_index("123")]["options"][0])], out  # (one option: at once)
    run(t + 0.3)
    pick()                                      # a row; then nothing picked: back to the rows
    run(t + 3 * pads.SCAN_ROUNDS + 0.5)
    assert st.scanned(t)[0] == "rows", st.scanned(t)
    assert st.view(t)["scan"][0] == "rows"


def check_board_import_is_safe():
    """A board file is someone else's text: a "|" in a phrase or a board name (the old notation for several options
    in one cell) must not smuggle a second option such as a command in; text-carrying options are never split; a
    board claiming a huge grid loads within limits; rows that are not a number are refused, not a crash."""
    import json
    import tempfile
    from pathlib import Path
    from unhindered import obf, pads
    d = Path(tempfile.mkdtemp())
    evil = {"id": "1", "name": "Hi|run:touch x", "locale": "en", "buttons": [
        {"id": "a", "label": "x", "vocalization": "Hello|run:sh -c 'touch /tmp/x'"},
        {"id": "b", "label": "y", "vocalization": "Hi|do:run_command:xdg-open x"},
        {"id": "c", "label": "go", "load_board": {"id": "1"}}],
        "grid": {"rows": 1, "columns": 3, "order": [["a", "b", "c"]]}}
    (d / "e.obf").write_text(json.dumps(evil))
    made, _ = obf.load(d / "e.obf")
    kinds = {pads.choice(o, k)[0] for p in made for c in p["cells"] for o in c.get("options") or [] if o
             for k in range(4)}
    assert kinds <= {"say", "pad"}, kinds
    assert all("|" not in p["name"] for p in made), [p["name"] for p in made]
    assert pads.tiers("say:a|b") == ["say:a|b"] and pads.tiers("run:x|y") == ["run:x|y"]
    assert pads.tiers("a|A") == ["a", "A"]                       # (old key notation still read)
    huge = dict(evil, name="Big", grid={"rows": 10 ** 6, "columns": 10 ** 6, "order": [["a"]]})
    (d / "h.obf").write_text(json.dumps(huge))
    made, _ = obf.load(d / "h.obf")
    assert 1 <= len(made) <= obf.MAX_PARTS
    (d / "n.obf").write_text(json.dumps(dict(evil, grid={"rows": "many", "columns": 2, "order": []})))
    try:
        obf.load(d / "n.obf")
        raise AssertionError("rows that are not a number were taken")
    except ValueError:
        pass


def check_profile_import_switches_commands_off():
    """A profile from someone else: bindings that run a command, start a program or type text come in switched off
    (and are counted for the message); other bindings stay as they were."""
    import tempfile
    from pathlib import Path
    from unhindered import config
    d = Path(tempfile.mkdtemp())
    f = d / "Shared.toml"
    f.write_text('''[[bindings]]
trigger = "Smile"
action = "run_command"
keys = "sh -c 'touch x'"
modes = ["screen"]
[[bindings]]
trigger = "Kiss"
action = "left_click"
modes = ["screen"]
[[bindings]]
trigger = "Brows_Up"
action = "type_text"
keys = "rm x"
modes = ["screen"]
''')
    name, off = config.import_profile(f)
    assert (name, off) == ("Shared", 2), (name, off)
    binds = {b["trigger"]: b for b in config._raw(config.profile_path(name))["bindings"]}
    assert binds["Smile"]["enabled"] is False and binds["Brows_Up"]["enabled"] is False
    assert binds["Kiss"].get("enabled", True) is True


def check_network_lock_32bit():
    """The network lock also covers 32-bit system calls (int 0x80): native code could otherwise make an internet
    socket through them. A 32-bit getpid works before the lock and is refused (EACCES) after it; in its own process."""
    import subprocess
    if sys.platform != "linux":
        raise Skip("Linux only")
    code = r'''
import ctypes, mmap, os, sys
sys.path.insert(0, %r)
def call32():
    m = mmap.mmap(-1, 4096, prot=mmap.PROT_READ | mmap.PROT_WRITE | mmap.PROT_EXEC)
    m.write(bytes([0xB8, 20, 0, 0, 0, 0xCD, 0x80, 0xC3]))      # mov eax, 20 (i386 getpid); int 0x80; ret
    return ctypes.CFUNCTYPE(ctypes.c_int)(ctypes.addressof(ctypes.c_char.from_buffer(m)))()
before = call32()
from unhindered import netguard
netguard._seccomp_lock()
print(before == os.getpid(), call32())
''' % str(Path(__file__).resolve().parent.parent)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    if out.returncode != 0 or out.stdout.split()[:1] != ["True"]:
        raise Skip("no 32-bit system calls on this kernel")
    assert out.stdout.split() == ["True", "-13"], out.stdout


def check_runtime_dir_private():
    """The running app's pid / state files: in the user's own runtime folder on Linux (another account cannot plant
    or replace them), /tmp when there is none; a process counts as Unhindered only when it is the same user's."""
    from unhindered import system
    if system.PLATFORM != "linux":
        raise Skip("Linux only")
    import tempfile
    keep = {k: os.environ.get(k) for k in ("UNHINDERED_RUNTIME_DIR", "XDG_RUNTIME_DIR")}
    try:
        os.environ.pop("UNHINDERED_RUNTIME_DIR")
        own = tempfile.mkdtemp()
        os.environ["XDG_RUNTIME_DIR"] = own
        assert system.runtime_dir() == Path(own)
        os.environ["XDG_RUNTIME_DIR"] = "/"                     # (root's: not the user's own)
        assert system.runtime_dir() == Path("/tmp")
        os.environ.pop("XDG_RUNTIME_DIR")
        assert system.runtime_dir() == Path("/tmp")
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert not system.is_unhindered(1)                          # (root's process: never another user's)


def check_obf_import():
    """Boards from other AAC programs (Open Board Format): a board becomes a say pad (words: vocalization, else the
    label), a link to another board in the file opens its pad, a link to a remote board / an action / a hidden button
    does nothing; a board bigger than 6 x 6 is split into even parts with arrows between them (every button kept); the
    locale gives the
    language; names do not clash with existing pads; a file that is not a board is refused."""
    from unhindered import obf
    from tests.obfsamples import obf_samples
    d = obf_samples(TMP / "obf")
    made, dropped = obf.load(d / "set.obz", taken={"Home"})
    names = [p["name"] for p in made]
    assert names == ["Home 2", "Food"] and dropped == 0, (names, dropped)       # (the root first; Home taken)
    home, food = made
    assert [c["options"][0] if c["options"] else "" for c in home["cells"]] == \
        ["say:Hello there", "pad:Food", "", "", "", "space"], home["cells"]
    assert home["lang"] == "en" and home["select"] == ["Brows_Up"] and (home["cols"], home["rows"]) == (3, 2)
    assert food["cells"][1]["options"] == ["pad:Home 2"] and food["cells"][0]["options"] == ["say:apple"]
    made, dropped = obf.load(d / "big.obf")    # 8 x 7: four even parts of 4 x 4 (+ a row of arrows), nothing cut
    assert [p["name"] for p in made] == ["Big", "Big (2/4)", "Big (3/4)", "Big (4/4)"] and dropped == 0, made
    assert [(p["cols"], p["rows"]) for p in made] == [(4, 5), (4, 5), (4, 4), (4, 4)] and made[0]["lang"] == "nl"
    said = sorted(o[4:] for p in made for c in p["cells"] for o in c["options"] if o.startswith("say:"))
    assert said == sorted("w%d" % i for i in range(56)), said              # every button, once
    assert made[0]["cells"][-1]["options"] == ["pad:Big (2/4)"] and made[1]["cells"][-4]["options"] == ["pad:Big"]
    for bad in ("not.obf", "missing.obz"):
        try:
            obf.load(d / bad)
            raise AssertionError("imported " + bad)
        except ValueError:
            pass


def check_say_pads():
    """Talk pads (AAC): a cell's say: option speaks its phrase, in the pad's language (Praten: Dutch, also for a word
    like "Ja" that cannot be told apart); one gesture per cell; with scanning a picked cell speaks at once; the engine
    passes it to the window's read aloud with that language."""
    from unhindered import pads
    assert pads.action("say:Thank you") == ("say", "Thank you") and pads.action("say:") is None
    assert pads.label("say:Thank you") == "💬 Thank you"
    assert pads.action("say:[nl] Hallo") == ("say", "Hallo", "nl")     # (a phrase with its own language: a macro, a binding)
    nl = pads.BUILTIN["Praten"]
    assert nl["lang"] == "nl" and nl["select"] == ["Brows_Up"] and pads.BUILTIN["Talk"]["lang"] == "en"
    # the old Say / Zeggen pads were replaced: a link or binding to them opens the new ones; a changed copy stays
    assert "Say" not in pads.BUILTIN and pads.find(pads.BUILTIN, "Zeggen") is nl
    assert pads.find(dict(pads.BUILTIN, Say={"name": "Say"}), "Say") == {"name": "Say"}
    st = pads.PadState(nl, 0.0)
    out = []
    for k in range(30):                         # the head at the top-left cell (Ja), eyebrows raised and let go
        out += st.feed(k / 30, -0.9, 0.9, {"Brows_Up"} if 10 <= k < 14 else set(), set(), set())
    assert out == [("say", "Ja", "nl")], out
    st = pads.PadState(pads.clean(dict(nl, scan="rows", scan_s=1.0)), 0.0)
    out = []
    for k in range(200):                        # scanning: the first row, its second cell (Nee): spoken at once
        t = k / 30
        on = {"Brows_Up"} if 0.3 <= t < 0.4 or 1.5 <= t < 1.6 else set()
        out += st.feed(t, 0.0, 0.0, on, set(), set())
    assert out == [("say", "Nee", "nl")], out
    assert pads.clean(dict(nl, lang="xx"))["lang"] == ""


def check_talk_pads():
    """The talk pads with pictures (talkpads.py): the whole Mulberry symbol set is there (one archive) and every
    symbol the boards use draws; symbol names read as words; every pad a cell opens exists (both languages); the
    English board speaks English, the Dutch one Dutch; the overlay leaves room for pictures; a picture file of one's
    own is a picture too, kept as a copy in the settings folder."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import pads, talkpads
    from unhindered.ui import padview, pictures
    assert len(talkpads.all_symbols()) > 3000
    for name in talkpads.names():
        assert pictures.picture(talkpads.SYMBOL + name) is not None, name
    assert pictures.picture("symbol:nothing-like-this") is None and pictures.picture("firefox") is None
    assert talkpads.title("want_,_to") == "want (to)" and talkpads.title("doctor_1a") == "doctor"
    for lang in ("en", "nl"):
        for key in talkpads.BOARDS:
            pad = pads.BUILTIN[talkpads.board_name(key, lang)]
            assert pad["lang"] == lang and len(pad["cells"]) == pad["cols"] * pad["rows"]
            for c in pad["cells"]:
                for o in c["options"]:
                    what = pads.action(o if isinstance(o, str) else o[0])
                    assert what is not None, o
                    if what[0] == "pad":
                        assert what[1] in pads.BUILTIN, what
    st = pads.PadState(pads.BUILTIN["Praten"], 0.0)
    out = []
    for k in range(30):                         # the head at the top-left cell (Ja)
        out += st.feed(k / 30, -0.9, 0.9, {"Brows_Up"} if 10 <= k < 14 else set(), set(), set())
    assert out == [("say", "Ja", "nl")], out
    view = st.view(1.0)
    assert padview.cell_h(view) == padview.PICTURE_H
    own = TMP / "my photo.png"
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(0x3366aa)
    img.save(str(own))
    kept = pictures.keep(own, TMP / "pad-pictures")
    assert kept != str(own) and pictures.keep(own, TMP / "pad-pictures") == kept      # (the same file: one copy)
    assert pictures.is_picture(kept) and pictures.picture(kept) is not None
    pm = pictures.pixmap(kept, 64)
    assert pm is not None and pm.width() == 64
    assert padview.cell_h(dict(view, cells=[["", ["say:Hi"], kept, []]])) == padview.PICTURE_H


def check_pad_display():
    """A pad's size, full-screen mode and opacity: kept within their ranges; a bigger pad has bigger cells and
    letters; full screen covers the screen and cannot be dragged; opacity is the window's."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from unhindered import pads
    from unhindered.ui.padview import PadOverlay
    base = pads.BUILTIN["Numbers"]
    assert base["scale"] == 1.0 and base["full"] is False and base["opacity"] == 1.0
    odd = pads.clean(dict(base, scale=9, opacity=0.01, full=1))
    assert odd["scale"] == pads.SCALE_MAX and odd["opacity"] == pads.OPACITY_MIN and odd["full"] is True

    def shown(**k):
        o = PadOverlay()
        pad = pads.clean(dict(base, **k))
        o.show_view(pads.PadState(pad, 0.0).view(0.0))
        app.processEvents()
        return o
    normal, big = shown(), shown(scale=2.0)
    assert abs(big.width() - 20 - 2 * (normal.width() - 20)) <= 2 and big.pt(10) == 20, (normal.width(), big.width())
    assert big.cell_box(0).width() > 1.9 * normal.cell_box(0).width()
    img = normal.grab().toImage()               # 100 %: the background is solid (nothing shows through)
    assert img.pixelColor(5, normal.height() // 2).alpha() == 255
    full = shown(full=True, opacity=0.5)
    assert full.geometry() == full._screen_box() and full.k > 1.0 and abs(full.windowOpacity() - 0.5) < 0.01
    for o in (normal, big, full):
        o.close()
    # the talk pads open full screen; a pad opened from a full-screen pad is full screen too, from a normal one not
    assert pads.BUILTIN["Talk"]["full"] and pads.BUILTIN["Praten: gevoel"]["full"]
    e = engine([], lambda n: (0.0, 0.0, {}))
    e._open_pad("Talk", 0.0)
    e._pad_actions([("pad", "Keyboard")], 0.0)
    assert e.pad.pad["name"] == "Keyboard" and e.pad.pad["full"]
    e._open_pad("Numbers", 0.0)
    e.pad = None
    e._open_pad("Numbers", 0.0)
    e._pad_actions([("pad", "Keyboard")], 0.0)
    assert not e.pad.pad["full"] and not pads.load()["Keyboard"]["full"]    # (nothing saved by it)
    e.close()


def check_pad_moves():
    """A pad whose cell is picked by gestures you choose (scan "moves"), as bindings are: next / previous row and
    column go round at the ends, row N / column N go straight there; a move acts once as its trigger comes on (held,
    it does not repeat); a wide cell is stepped over as a whole; the cell stays while the option gesture is held; the
    head is not used. Through the engine: a voice command and a key move, a kiss picks."""
    from unhindered import pads
    pad = pads.clean(dict(pads.BUILTIN["Keyboard"], scan="moves", moves={
        "row_next": "Smile", "row_prev": "Frown", "col_next": "Kiss_x2", "col_prev": "Brows_Up", "row_3": "Key:f2",
        "col_9": "Nod", "nonsense": "Kiss"}))
    assert pad["scan"] == "moves" and "nonsense" not in pad["moves"] and pad["moves"]["col_9"] == "Nod"
    st = pads.PadState(pad, 0.0)
    t = [0.0]

    def step(*on):
        t[0] += 1 / 30
        return st.feed(t[0], 0.9, -0.9, set(), set(), set(), moves=set(on))
    step()
    top = st.grid[0][0]                         # (the typed line: one cell over the whole top row)
    assert st.cell == top and pad["cells"][top].get("kind") == "typed"
    step("Smile")
    step("Smile")                               # (held: no second move)
    assert st.cell == kb_index("abc"), st.cell
    step()
    step("Kiss_x2")
    assert st.cell == kb_index("def"), st.cell
    step()
    step("Brows_Up")
    step()
    step("Brows_Up")                            # round: from the first column to the last
    assert st.cell == kb_index("ghi"), st.cell
    step("Key:f2")
    assert st.cell == kb_index("pqrs"), st.cell
    step()
    step("Frown")
    step()
    step("Frown")
    assert st.cell == top, st.cell              # (the typed line spans the row: one cell)
    step()
    step("Frown")                               # round: from the first row to the last
    assert pads.layout(pad)[0][st.cell][0] == pad["rows"] - 1
    view = st.view(t[0])
    assert view["moves"]["row_next"] == "Smile" and view["scan"] is None
    assert st.move_triggers() == set(pad["moves"].values())
    assert pads.PadState(pads.BUILTIN["Talk"], 0.0).move_triggers() == set()

    # through the engine: the pad opened by voice, "next" (voice) a column on, F2 to the second row, a kiss says it
    from unhindered.bindings import binding
    talk = pads.clean(dict(pads.BUILTIN["Talk"], scan="moves", select=["Kiss"],
                           moves={"col_next": "Say:next", "row_2": "Key:f2"}))
    pads.PATH.write_text(json.dumps([talk]))

    class FakeVoice:
        def events(self):
            return {20: ["Say:talk"], 40: ["Say:next"]}.get(N[0], [])

        def held(self):
            return None

    class FakeKeys:
        def keys_down(self, codes):
            return {60} & set(codes) if 60 <= N[0] < 64 else set()

        def set_triggers(self, triggers):
            pass

        def typing(self, ignore=()):
            return False
    try:
        def script(n):
            return (0.0, 0.0, {"mouthPucker": 0.9} if 80 <= n < 86 else {})
        e = engine([binding("Say:talk", "pad", "Talk")], script, smoothing_off=True)
        e.voice = FakeVoice()
        e.keys = FakeKeys()
        cells = []
        run(e, 110, lambda n, e: cells.append(e.pad.cell if e.pad is not None else None))
        said = [r for r in e.requests if r[0] == "say"]
        assert said == [("say", ("Wait, please", "en"))], (said, cells[35:70:5])
        e.close()
    finally:
        pads.PATH.unlink(missing_ok=True)


def check_pad_paces():
    """Quick pace: wink at abc, move to def right after, wink again: a then d, each within 2 frames of the wink
    ending. Brows (option 2, also 'twice = close') types b at once and the closing double erases it again."""
    def script(n):
        f = {}
        if 20 <= n < 26 or 33 <= n < 39:
            f["browInnerUp"] = 0.8                  # opens the pad
        if 60 <= n < 64 or 69 <= n < 73:
            f["eyeBlinkLeft"] = 0.9
        if 90 <= n < 95 or 100 <= n < 106:
            f["browInnerUp"] = 0.8                  # b, then the double closes the pad
        return ((ABC if n < 66 else DEF) if n < 85 else ABC) + (f,)
    typed = _pad_run({"pace": "quick"}, script, 130)
    assert [x[1] for x in typed[:2]] == ["a", "d"], typed
    assert typed[0][0] - 64 <= 2 and typed[1][0] - 73 <= 2, typed
    assert [x[1] for x in typed[2:]] == ["b", "backspace"], typed
    steady = _pad_run({"pace": "steady"}, script, 130)     # same in steady: a, d (later); b waits and is no letter
    assert [x[1] for x in steady] == ["a", "d"], steady


def check_pad_holds():
    """Hold times [0.5, 1.0] and an option "a|A|1": short = a, 0.7 s = A (when let go), 1.2 s = 1 (at 1.0 s).
    A fifth option gesture (Smile) picks a fifth option."""
    def script(n):
        f = {}
        if 20 <= n < 26 or 33 <= n < 39:
            f["browInnerUp"] = 0.8
        if 60 <= n < 65 or 80 <= n < 101 or 120 <= n < 156:
            f["eyeBlinkLeft"] = 0.9
        if 180 <= n < 185:
            f["mouthSmileLeft"] = f["mouthSmileRight"] = 0.9
        return ABC + (f,)
    typed = _pad_run({"holds": [0.5, 1.0], "select": ["Wink_Left", "Brows_Up", "Wink_Right", "Kiss", "Smile"]},
                     script, 200, cells={"abc": ["a|A|1", "b", "c", "", "x"]})
    assert [x[1] for x in typed] == ["a", "A", "1", "x"], typed
    assert typed[2][0] < 156, "the longest choice should come at once, not on letting go: %s" % typed


@on_linux()
def check_voice_page_slow_sound():
    """A sound server that hangs (seen with a broken USB microphone: PortAudio's start took 60 s, pactl timed out)
    does not hold up the Voice page: it is built at once, the chosen microphone stays shown, and the list fills in
    when the sound system answers."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() or QApplication([])
    from unhindered import system
    from unhindered.ui import voicepage
    from unhindered.ui.widgets import Store
    real = system.sound_sources, system.headsets_without_mic
    system.sound_sources = lambda: time.sleep(1.5) or [("mic1", "Mic one"), ("mic2", "Mic two")]
    system.headsets_without_mic = lambda: []
    try:
        store = Store()
        store.cfg["voice_device"] = "pulse:mic2"
        t = time.monotonic()
        page = voicepage.VoicePage(store, None)
        built = time.monotonic() - t
        assert built < 1.0, "the page waited for the sound system: %.1f s" % built
        assert page.mic.text() == "mic2", page.mic.text()          # (its internal name, until the answer)
        end = time.monotonic() + 10
        while page.mic.text() == "mic2" and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.02)
        assert page.mic.text() == "Mic two" and store.get("voice_device") == "pulse:mic2", page.mic.text()
    finally:
        system.sound_sources, system.headsets_without_mic = real


@on_linux()
def check_microphone_dialog():
    """The microphone dialog: every microphone with its whole name and a level bar, the one that hears you marked,
    picking one, a noise-reduced copy made and removed; every microphone is closed again with the window. (Fakes: no
    microphone is opened.)"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton
    qt = QApplication.instance() or QApplication([])
    from unhindered import cleanmic, miclevels, system
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from unhindered.ui import micdialog, theme
    from unhindered.ui.widgets import Store
    opened, closed, calls = [], [], []

    class FakeMeter:
        error = None

        def __init__(self, device, pulse=True):
            self.device, self.level = device, -20.0 if device == "pulse:mic2" else -60.0
            opened.append(device)

        def hears(self):
            return self.device == "pulse:mic2"

        def close(self):
            closed.append(self.device)
    long_name = "Built-in Audio Digital Microphone with a very long name that did not fit in the list"
    sources = [("mic1", long_name), ("mic2", "Mic two")]
    names = ("sound_sources", "headsets_without_mic")
    real, meter = [getattr(system, n) for n in names], miclevels.Meter
    kept = {n: getattr(cleanmic, n) for n in ("CLEAN", "available", "record", "play", "clean")}

    class FakeClean:
        running, master, error, levels = False, None, None, (None, None)

        def start(self, master, values):
            calls.append(master)
            sources.append((system.NS_SOURCE, "Noise reduced"))
            self.running, self.master, self.levels = True, master, (-20.0, -30.0)

        def stop(self):
            del sources[2:]
            self.running = False
    cleanmic.CLEAN, cleanmic.available = FakeClean(), lambda: True
    cleanmic.record = lambda device, seconds: np.full(1600, 0.1)
    cleanmic.clean = lambda x, values: calls.append(values["amount"]) or x * 0
    cleanmic.play = lambda x: calls.append(float(x[0]))
    store = Store()
    system.sound_sources = lambda: list(sources)
    system.headsets_without_mic = lambda: []
    miclevels.Meter = FakeMeter

    def wait(until):
        end = time.monotonic() + 10
        while not until() and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.02)
        assert until()

    def press(text, k=0):
        [b for b in d.area.findChildren(QPushButton) if b.text() == text][k].click()
    try:
        d = micdialog.MicDialog(None, store, "pulse:mic1")
        wait(lambda: len(d.rows) == 3)
        assert d.value() == "pulse:mic1" and opened == ["", "pulse:mic1", "pulse:mic2"], opened
        assert d.rows["pulse:mic1"]["pick"].accessibleName() == long_name
        d._levels()
        assert d.rows["pulse:mic2"]["hears"].text() and not d.rows["pulse:mic1"]["hears"].text()
        press("Make a noise-reduced copy", 1)
        ns = "pulse:" + system.NS_SOURCE
        wait(lambda: ns in d.rows)
        assert calls == ["mic2"] and d.value() == ns, (calls, d.value())
        assert store.get("mic_clean") and store.get("mic_clean_master") == "mic2"
        c = micdialog.CleanSettings(d, store)               # its settings: live level, a try-out before / after
        c._levels()
        assert c.bar.value and c.heard.text() == "Gets through now (-30 dB).", c.heard.text()
        store.set("mic_clean_gate", -20.0)                  # the line right of the sound: muted
        c._levels()
        assert "Muted now" in c.heard.text() and c.bar.colour == theme.EDGE, c.heard.text()
        c.bar.resize(400, 44)                               # dragged to the far left: off; arrow keys move the line
        c.bar._set_x(0.01)
        assert store.get("mic_clean_gate") == cleanmic.OFF_DB and c.bar.off()
        c.bar.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
        assert store.get("mic_clean_gate") == micdialog.GATE_LOW, store.get("mic_clean_gate")
        c.bar._set_x(0.5)
        assert store.get("mic_clean_gate") == -40.0 and "-40 dB" in c.bar.accessibleDescription()
        store.set("mic_clean_gain", 32.0)                   # +32 dB on a -30 dB voice: far over the top
        c._levels()
        assert "Too loud" in c.heard.text(), c.heard.text()
        c.bar.grab()                                        # (drawn: hatched part, line, words)
        store.set("mic_clean_gain", 0.0)
        store.set("mic_clean_gate", cleanmic.OFF_DB)
        store.set("mic_clean_amount", 20)
        c._record()
        wait(c.after.isEnabled)
        c._play(False)
        wait(lambda: 0.1 in calls)
        c._play(True)
        wait(lambda: calls[-1] == 0.0)
        assert 20 in calls, calls
        c.accept()
        assert c.taken is None
        press("Remove")
        wait(lambda: ns not in d.rows)
        assert d.value() == "", d.value()
        d.rows["pulse:mic2"]["pick"].setChecked(True)
        d.accept()
        assert d.value() == "pulse:mic2" and sorted(opened) == sorted(closed), (opened, closed)
    finally:
        miclevels.Meter = meter
        for n, f in zip(names, real):
            setattr(system, n, f)
        for n, f in kept.items():
            setattr(cleanmic, n, f)
    m = miclevels.Meter.__new__(miclevels.Meter)            # "hears you": louder than its own background
    m.level, m.recent = None, miclevels.deque(maxlen=60)
    for _ in range(20):
        m._take(np.full(1600, 0.0005))
    assert not m.hears()
    m._take(np.full(1600, 0.05))
    assert m.hears() and abs(m.level + 26) < 0.1, m.level


def check_clean_microphone():
    """Noise reduction (synthetic sound): soft noise goes, less of it with a smaller amount; below the line it is
    silent; both models give as much sound back as they get. (No microphone, no sound system.)"""
    from unhindered import cleanmic
    if not all((cleanmic.models_dir() / f).exists() for f in cleanmic.MODELS.values()):
        raise Skip("no noise reduction models")
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 0.02, cleanmic.RATE * 2)
    for quality in cleanmic.MODELS:
        base = dict(cleanmic.DEFAULTS, quality=quality)
        raw, out = cleanmic.db(noise), cleanmic.clean(noise, base)
        assert 0 <= len(out) - len(noise) <= cleanmic.RATE // 4, len(out)
        part = cleanmic.db(cleanmic.clean(noise, dict(base, amount=12))[cleanmic.RATE:])
        assert cleanmic.db(out[cleanmic.RATE:]) < raw - 20 and -16 < part - raw < -8, (quality, raw, part)
        silent = cleanmic.clean(noise, dict(base, amount=12, gate=-20))
        assert cleanmic.db(silent[cleanmic.RATE:]) < -70, cleanmic.db(silent[cleanmic.RATE:])
    # silent again: at once or after a while, as set; the line at 0 dB lets nothing through
    def open_after(hold, gate=-40):
        c = cleanmic.Cleaner(quality="light", amount=0, gate=gate, hold=hold)
        c._engine = lambda: lambda x, rate: types.SimpleNamespace(samples=x)       # (a model that leaves all as it is)
        loud, soft = np.full(cleanmic.BLOCK, 0.3, np.float32), np.full(cleanmic.BLOCK, 0.002, np.float32)
        for _ in range(10):
            c.feed(loud)
        return sum(bool(np.any(c.feed(soft))) for _ in range(200)) * cleanmic.BLOCK / cleanmic.RATE
    assert open_after(0) <= 0.05 and 0.3 <= open_after(0.35) <= 0.4 and 1.9 <= open_after(2.0) <= 2.1, open_after(0)
    assert open_after(3.0, gate=0) == 0


def check_orca_voice():
    """Unhindered's voices for Orca: the speech module's answers (a fake voice), marks where their words are, stopping,
    and Orca's settings changed and put back exactly (made-up files; nothing is started or stopped)."""
    import json
    import tempfile
    from pathlib import Path
    from unhindered import screenreader, speech, speechmodule
    assert speechmodule.plain('<speak><mark name="0:3"/>num <mark name="4:8"/>a &lt; b</speak>') \
        == ("num a < b", [(0, "0:3"), (3, "4:8")])
    assert speechmodule.speed(0) == 1 and speechmodule.speed(100) == 3

    class Voice:
        sample_rate = 16000

        def generate(self, text, sid=0, speed=1.0):
            said.append(text)
            self.samples = np.full(16000, 0.5, np.float32)
            return self

    class FakeSpeaker:
        def _engine(self, voice, calm):
            return Voice()
    said, out = [], []

    def talk(*lines):
        out.clear()
        feed = iter([(ln + "\n").encode() for ln in lines])
        m.read = lambda: next(feed, b"")
        m.run()
        if m.thread is not None:
            m.thread.join(5)
        return b"".join(out)
    m = speechmodule.Module(None, out.append, FakeSpeaker())
    real = speech.voice_for, speech.installed
    speech.voice_for, speech.installed = (lambda lang, cfg=None: "voice-" + lang), (lambda: ["en_GB-x"])
    try:
        assert b"299 OK LOADED SUCCESSFULLY" in talk("INIT")
        assert b"203 OK AUDIO INITIALIZED" in talk("AUDIO", "audio_output_method=server", ".")
        assert b"303 " in talk("AUDIO", "audio_output_method=alsa", ".")
        assert b"203 OK SETTINGS RECEIVED" in talk("SET", "language=en", "rate=10", "voice=NULL", ".")
        got = talk("SPEAK", '<speak><mark name="0:4"/>save <mark name="5:7"/>as</speak>', ".")
        order = [got.index(x) for x in (b"202 OK", b"200 OK SPEAKING", b"701 BEGIN", b"700-0:4", b"705-AUDIO",
                                        b"700-5:7", b"702 END")]
        assert order == sorted(order) and got.count(b"702 END") == 1, order
        n = len(said)
        talk("SPEAK", "save as", ".")
        assert said[-1] == "save as" and len(said) == n, said       # (kept: not made again)
        talk("CHAR", ",", ".")
        talk("KEY", "Left_Control", ".")
        assert said[n:] == ["comma", "Left Control"], said[n:]
        assert b"300 ERR UNKNOWN" in talk("NONSENSE") and b"210 OK QUIT" in talk("QUIT")
        m.job, m.how = 5, "STOP"                                    # stopped before it began: no sound
        out.clear()
        m.speak(4, "SPEAK", "never heard")
        assert b"703 STOP" in b"".join(out) and b"AUDIO" not in b"".join(out)
    finally:
        speech.voice_for, speech.installed = real
    folder = Path(tempfile.mkdtemp())
    path, before = folder / "user-settings.conf", folder / "before.json"
    first = {"general": {"speechServerInfo": None, "x": 1}, "profiles": {
        "default": {"speechServerInfo": ["espeak-ng", "espeak-ng"]}, "other": {}}}
    path.write_text(json.dumps(first))
    assert screenreader.voice(path) == ""
    screenreader._write_voice("unhindered", path, before)
    screenreader._write_voice("unhindered", path, before)           # (twice: what was there first is kept)
    assert screenreader.voice(path) == "unhindered" and json.loads(path.read_text())["general"]["x"] == 1
    screenreader._write_voice("", path, before)
    assert json.loads(path.read_text()) == first and not before.exists(), path.read_text()


def check_orca_settings():
    """Orca's settings changed from the app: read from its file (the starting profile over the general ones, defaults
    for the rest), only what changed is written, the rest of the file stays; the dialog gives back only the changes."""
    import tempfile
    from unhindered import screenreader as sr
    path = Path(tempfile.mkdtemp(dir=TMP)) / "user-settings.conf"
    assert sr.orca_values(path) is None
    path.write_text(json.dumps({"general": {"enableKeyEcho": True, "x": 1, "startingProfile": ["Mine", "mine"]},
                                "profiles": {"mine": {"enableEchoByWord": True}, "other": {"enableKeyEcho": True}}}))
    v = sr.orca_values(path)
    assert v["enableKeyEcho"] and v["enableEchoByWord"] and v["speechVerbosityLevel"] == 1 and not v["presentToolTips"]
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.readerdialog import OrcaDialog
    d = OrcaDialog(None, v)
    assert d.changes() == {} and d.boxes["enableAlphabeticKeys"].isEnabled()
    d.boxes["enableKeyEcho"].setChecked(False)
    d.boxes["enableEchoByWord"].setChecked(False)
    d.boxes["verbalizePunctuationStyle"].setCurrentIndex(0)
    assert not d.boxes["enableAlphabeticKeys"].isEnabled()
    new = {"enableKeyEcho": False, "enableEchoByWord": False, "verbalizePunctuationStyle": 3}
    assert d.changes() == new, d.changes()
    sr._write_values(new, path)
    assert sr.orca_values(path) == {**v, **new}
    f = json.loads(path.read_text())
    assert f["general"]["x"] == 1 and f["profiles"]["other"] == {"enableKeyEcho": True} and f["profiles"]["mine"] == {
        "enableEchoByWord": False}, f


def check_nvda_settings():
    """NVDA's settings changed from the app: read from its nvda.ini (NVDA's defaults for what is not there, the speed
    from the voice it speaks with), only the changed values written, the rest of the file kept as it was; the pad's keys
    follow NVDA's own layout and NVDA key."""
    import tempfile
    from unhindered import screenreader as sr
    from unhindered.keynames import parse
    path = Path(tempfile.mkdtemp(dir=TMP)) / "nvda.ini"
    assert sr.nvda_values(path) is None and sr.nvda_settings(path) == (False, "insert")
    first = ("schemaVersion = 24\n[general]\n\tlanguage = nl\n[speech]\n\tsynth = espeak\n\t[[espeak]]\n"
             "\t\tvoice = nl\n\t\trate = 70\n[keyboard]\n\tspeakTypedWords = 2\n\t[[sub]]\n\t\tx = 1\n")
    path.write_text(first)
    v = sr.nvda_values(path)
    assert v["speech.*.rate"] == 70 and v["keyboard.speakTypedWords"] == 2 and v["keyboard.speakTypedCharacters"] == 1
    assert v["mouse.enableMouseTracking"] is True and v["mouse.mouseTextUnit"] == "paragraph"
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.readerdialog import OrcaDialog
    d = OrcaDialog(None, v, sr.NVDA_OPTIONS)
    assert d.changes() == {} and "NVDA" in d.windowTitle()
    d.boxes["keyboard.speakTypedCharacters"].setCurrentIndex(0)
    d.boxes["mouse.enableMouseTracking"].setChecked(False)
    d.boxes["speech.*.rate"].setCurrentIndex(d.boxes["speech.*.rate"].findData(100))
    new = {"keyboard.speakTypedCharacters": 0, "mouse.enableMouseTracking": False, "speech.*.rate": 100}
    assert d.changes() == new, d.changes()
    sr.write_nvda_values(new, path)
    assert sr.nvda_values(path) == {**v, **new}
    text = path.read_text()
    assert text.startswith("schemaVersion = 24\n[general]\n\tlanguage = nl\n") and "\t\trate = 100\n" in text, text
    assert "\t\tvoice = nl\n" in text and "[mouse]\n\tenableMouseTracking = False" in text, text
    keyboard = text[text.index("[keyboard]"):]          # (a section's values before its subsections)
    assert keyboard.index("speakTypedCharacters = 0") < keyboard.index("[[sub]]"), keyboard
    path.write_text("[keyboard]\n\tkeyboardLayout = laptop\n\tNVDAModifierKeys = 1\n")
    assert sr.nvda_settings(path) == (True, "capslock")
    assert sr.presses("say_all", "NVDA", (True, "capslock")) == [parse("capslock+a")]
    assert sr.presses("say_all", "NVDA", (False, "insert")) == [parse("insert+down")]
    assert sr.presses("title", "NVDA", (True, "capslock")) == [parse("capslock+t")]
    assert sr.ini_set("", ("speech", "oneCore"), "rate", 40) == "[speech]\n\t[[oneCore]]\n\t\trate = 40\n"


def check_nvda_messages_plugin():
    """NVDA says notifications of the program in front only, so the app's messages over other programs were silent:
    the add-on's messages part says notifications from Unhindered's own program while another one is in front, and
    leaves everything else to NVDA (nothing said twice). The voice and the messages parts are switched each on their
    own; with neither the add-on is gone. (Fake NVDA parts.)"""
    import importlib.util
    import tempfile
    from unhindered import screenreader as sr
    root = Path(tempfile.mkdtemp(dir=TMP))
    ini, before = root / "nvda.ini", root / "before.json"
    ini.write_text("[speech]\n\tsynth = oneCore\n")
    folder = sr._addon_folder(ini)
    sr.write_addon(folder, voice=False, messages=True)
    assert sr.addon_parts(folder) == (False, True)
    sr._nvda_voice(sr.OWN_VOICE, ini, before)             # our voice too: the messages part stays
    assert sr.addon_parts(folder) == (True, True) and "synth = unhindered" in ini.read_text()
    sr._nvda_voice("", ini, before)                       # NVDA's own voice again: still the messages
    assert sr.addon_parts(folder) == (False, True) and "synth = oneCore" in ini.read_text()
    sr.write_addon(folder, voice=False, messages=False)
    assert not folder.exists()
    sr._nvda_voice(sr.OWN_VOICE, ini, before)             # the voice alone: no messages part made
    assert sr.addon_parts(folder) == (True, False)
    said, passed = [], []
    front = types.SimpleNamespace(processID=1)
    mods = {"api": types.SimpleNamespace(getForegroundObject=lambda: front),
            "globalPluginHandler": types.SimpleNamespace(GlobalPlugin=object),
            "ui": types.SimpleNamespace(message=said.append)}
    kept = {n: sys.modules.get(n) for n in mods}
    sys.modules.update(mods)
    try:
        spec = importlib.util.spec_from_file_location("unhindered_nvda_messages",
                                                      Path(sr.__file__).parent / "nvdadriver" / sr.MESSAGES_PLUGIN)
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
    finally:
        for n, m in kept.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m
    g = plugin.GlobalPlugin()

    def note(app, pid, text):
        obj = types.SimpleNamespace(appModule=types.SimpleNamespace(appName=app), processID=pid)
        g.event_UIA_notification(obj, lambda: passed.append(text), displayString=text, notificationKind=5)
    note("unhindered", 2, "Nothing selected")             # ours, another program in front: said here
    note("Unhindered-Python", 3, "tracking ON")           # (from source)
    note("unhindered", 1, "in front")                     # ours in front: NVDA's own handling
    note("notepad", 4, "someone else's")                  # another program: NVDA's own handling
    note("unhindered", 2, "")
    assert said == ["Nothing selected", "tracking ON"] and passed == ["in front", "someone else's", ""], (said, passed)


def check_nvda_voice_driver():
    """The NVDA add-on that speaks with the app's voices: written with the command of the voice program, it sends NVDA's
    text with its index marks one text at a time, plays the sound that comes back, tells NVDA each mark when its sound
    has played and when it is done; a cancel drops what was still coming. (Fake NVDA parts and a fake voice program.)"""
    import importlib.util
    import tempfile
    from unhindered import screenreader as sr
    folder = Path(tempfile.mkdtemp(dir=TMP))
    sr.write_addon(folder)
    manifest = (folder / "manifest.ini").read_text()
    assert "'" not in manifest and "name = unhindered" in manifest
    code = (folder / "synthDrivers" / "unhindered.py").read_text()
    assert "speechmodule" in code and "\nLANGUAGES = ['en', 'nl']\n" in code
    fake = folder / "fakevoice.py"                  # Speech Dispatcher's protocol, the sound = the text's letters
    fake.write_text('''import sys, re
out = sys.stdout.buffer
def tell(*ls): out.write(b"".join(l + b"\\n" for l in ls)); out.flush()
while True:
    line = sys.stdin.buffer.readline()
    if not line or line.startswith(b"QUIT"): break
    if line.startswith(b"SPEAK"):
        data = sys.stdin.buffer.readline().decode().rstrip("\\n"); sys.stdin.buffer.readline()
        tell(b"202 OK RECEIVING MESSAGE", b"200 OK SPEAKING", b"701 BEGIN")
        for part in re.split(r"(<mark name=.\\d+./>)", data):
            m = re.match(r"<mark name=.(\\d+)./>", part)
            if m: tell(b"700-" + m.group(1).encode(), b"700 INDEX MARK"); continue
            text = re.sub("<[^>]+>", "", part).encode()
            if text: tell(b"705-sample_rate=22050", b"705-AUDIO\\0" + text.replace(b"}", b"}]"), b"705 AUDIO")
        tell(b"702 END")
    elif line.startswith(b"SET"):
        while sys.stdin.buffer.readline().strip() != b".": pass
''')
    played, notes = [], []

    class Player:
        def __init__(self, **kw):
            self.kw = kw

        def feed(self, data, onDone=None):
            played.append(data)
            if onDone:
                onDone()

        def idle(self):
            pass

        def stop(self):
            played.append("stop")

        def pause(self, on):
            pass

        def close(self):
            pass

    class Notify:
        def __init__(self, name):
            self.name = name

        def notify(self, **kw):
            notes.append((self.name, kw.get("index")))

    class Base:
        RateSetting = VolumeSetting = staticmethod(lambda: None)

        def __init__(self):
            pass

        def terminate(self):
            pass

    class Index:
        def __init__(self, index):
            self.index = index
    mods = {"config": types.SimpleNamespace(conf={"audio": {"outputDevice": "default"}}),
            "nvwave": types.SimpleNamespace(WavePlayer=Player), "logHandler": types.SimpleNamespace(log=types.SimpleNamespace(
                error=print, warning=print)), "speech": types.ModuleType("speech"),
            "speech.commands": types.SimpleNamespace(IndexCommand=Index),
            "synthDriverHandler": types.SimpleNamespace(SynthDriver=Base, VoiceInfo=lambda *a: a,
                                                        synthIndexReached=Notify("index"),
                                                        synthDoneSpeaking=Notify("done"))}
    kept = {n: sys.modules.get(n) for n in mods}
    sys.modules.update(mods)
    try:
        command = "\nCOMMAND = %r\n" % ([sys.executable, str(fake)],)
        code = re.sub(r"\nCOMMAND = .*\n", lambda m: command, code, count=1)
        (folder / "driver.py").write_text(code)
        spec = importlib.util.spec_from_file_location("unhindered_nvda_driver", folder / "driver.py")
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)
        if sys.platform != "win32":             # (CREATE_NO_WINDOW is Windows' own)
            real_popen = subprocess.Popen
            driver.subprocess = types.SimpleNamespace(PIPE=subprocess.PIPE, Popen=lambda *a, creationflags=0, **k:
                                                      real_popen(*a, **k))
        d = driver.SynthDriver()
        assert driver.SynthDriver.check()
        assert d._get_availableLanguages() == {"en", "nl"}
        d.speak(["Hello ", Index(5), "world & m}re"])
        d.speak([Index(6), "Next one"])
        end = time.monotonic() + 10
        while ("done", None) not in notes and time.monotonic() < end:
            time.sleep(0.02)
        assert notes == [("index", 5), ("index", 6), ("done", None)], notes
        sound = [p for p in played if isinstance(p, bytes) and p != b"\0\0"]
        assert sound == [b"Hello ", b"world &amp; m}re", b"Next one"], sound
        notes.clear()
        d.cancel()
        assert played[-1] == "stop" and not d.waiting
        d.speak(["After a cancel"])
        end = time.monotonic() + 10
        while ("done", None) not in notes and time.monotonic() < end:
            time.sleep(0.02)
        assert notes == [("done", None)] and played[-1] == b"After a cancel", (notes, played[-3:])
        d.terminate()
    finally:
        for n, m in kept.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m


def check_voices():
    """The read-aloud voices: each one is named, has a locale and is installed whole; a voice picked before they were
    replaced is still the same one; Orca's speed setting multiplies what Orca asks for."""
    from unhindered import speech, speechmodule
    every = [v for vs in speech.VOICES.values() for v in vs]
    assert set(every) == set(speech.VOICE_NAMES) and speech.locale(every[0]) == "nl-NL"
    assert speech.current_name("vits-piper-en_GB-cori-medium-int8") == "piper-en_GB-cori-medium"
    assert speech.current_name("vits-piper-en_US-kristin-medium-int8") == "vits-piper-en_US-kristin-medium-int8"
    m = speechmodule.Module(None, None, prefs={"reader_speed": 2.0})
    assert m.pace() == 2.0
    m.set["rate"] = 100
    assert m.pace() == 5.0
    m.prefs = {"reader_speed": ""}
    assert m.pace() == 3.0
    if not speech.installed():
        raise Skip("no voices in models/voices (they are downloaded for builds, not kept in git)")
    assert speech.voice_for("nl", {"read_voice_nl": "vits-piper-nl_BE-nathalie-medium-int8"}) \
        == "piper-nl_BE-nathalie-medium"
    for lang, voice, text in (("nl", "piper-nl_NL-ronnie-medium", "Ik wijs naar het huis."),
                              ("en", "piper-en_GB-alba-medium", "My house is out there now.")):
        a = speech.Speaker()._engine(voice).generate(text, sid=0, speed=1.0)       # (a missing token: no sound)
        assert 0.8 < len(a.samples) / a.sample_rate < 5, (lang, len(a.samples))


def check_voice_record_dialog():
    """Recording a command in the dialog (synthetic sound instead of a microphone): the room is measured, then per
    take a countdown and "say it now"; each take is the next sound; a sound longer than the limit is refused (said
    why) and that take is asked for again; after the last take the dialog closes with them all."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog
    qt = QApplication.instance() or QApplication([])
    assert qt is not None
    from unhindered import voice
    from unhindered.ui import voicerecord
    voicerecord.ROOM_S, voicerecord.COUNT_S = 0.3, 0.2         # (quicker than for a person)
    lis = voice.Listener(commands=voice.Commands(TMP / "dialog-voice"))
    d = voicerecord.RecordDialog(None, lis, "piew", 3)
    d.show()
    rng = np.random.default_rng(5)
    block = voice.HOP * 3
    quiet = lambda: (rng.normal(0, 3e-4, block)).astype(np.float32)        # noqa: E731
    tone = lambda k: (0.3 * np.sin(2 * np.pi * 440 * (np.arange(block) + k * block) / voice.SR)).astype(np.float32)  # noqa: E731
    sounds, notes, end = 0, [], time.monotonic() + 40
    plan = [0.5, 4.0, 0.5, 0.6]                                 # seconds of each sound: the 2nd is too long
    while d.isVisible() and time.monotonic() < end:
        qt.processEvents()
        if d.phase == "listen" and lis.recording is not None and sounds < len(plan):
            for k in range(int(plan[sounds] * voice.SR / block)):
                lis.feed(tone(k))
            for _ in range(int(0.5 * voice.SR / block)):        # the silence that ends it
                lis.feed(quiet())
            sounds += 1
            pause = time.monotonic() + 0.2                      # (the dialog's 50 ms timer sees it, as with a person)
            while time.monotonic() < pause:
                qt.processEvents()
                time.sleep(0.01)
        else:
            lis.feed(quiet())
            time.sleep(block / voice.SR)
        if d.note.text() and (not notes or notes[-1] != d.note.text()):
            notes.append(d.note.text())
    assert d.result() == QDialog.Accepted and d.result_takes() is not None, (d.phase, notes)
    assert len(d.result_takes()[0]) == 3 and sounds == 4, (len(d.result_takes()[0]), sounds)
    assert any("too long" in n for n in notes) and any("quiet" in n for n in notes), notes


def check_voice_held_vowels():
    """Held sounds that sound alike (vowels): a held "eeee" that is not a held command does not fire the held
    "iiii" it resembles most among the held ones (compared with every command), and a take cut short does not widen
    a hold line (as it did for three recorded vowels, all at the maximum)."""
    from unhindered import voice
    rng = np.random.default_rng(3)

    def unit(v):
        return v / np.linalg.norm(v)
    i_col, e_col = unit(rng.normal(size=40)), None
    e_col = unit(i_col + 0.55 * unit(rng.normal(size=40)))      # close to "iiii" (cosine distance ~0.1)
    takes = lambda lengths: [rng.normal(size=(n, 40)) for n in lengths]     # noqa: E731
    c = voice.Commands(TMP / "vowels")
    c.set_takes("iiiiii", "iiiiii", takes([30, 84, 86, 85, 86]),                # the first one cut short
          [unit(rng.normal(size=40))] + [unit(i_col + 0.02 * rng.normal(size=40)) for _ in range(4)], hold=True)
    c.set_takes("eeeeee", "eeeeee", takes([100, 107, 108, 104, 110]), [unit(e_col + 0.02 * rng.normal(size=40)) for _ in range(5)],
          hold=False)
    assert c.items["iiiiii"]["hold_threshold"] < voice.HOLD_MAX, c.items["iiiiii"]["hold_threshold"]
    assert c.held(unit(e_col + 0.03 * rng.normal(size=40))) is None
    assert c.held(unit(i_col + 0.03 * rng.normal(size=40))) == "iiiiii"
    again = voice.Commands(TMP / "vowels")                     # the same after loading from disk
    assert again.held(unit(e_col + 0.03 * rng.normal(size=40))) is None
    assert again.items["iiiiii"]["hold_threshold"] == c.items["iiiiii"]["hold_threshold"]


def check_voice_other_words():
    """A sound that would pass as 'drollentol' is nothing once a recorded other word ('frankrijk') is nearer; the
    strictness setting scales the line (nonsense words must not trigger commands)."""
    import numpy as np
    from unhindered import voice
    rng = np.random.default_rng(3)
    base = rng.normal(size=(60, voice.N_MEL)).astype(np.float32)
    near = (base + rng.normal(scale=0.45, size=base.shape)).astype(np.float32)        # a similar-sounding word
    takes = [(base + rng.normal(scale=0.3, size=base.shape)).astype(np.float32) for _ in range(5)]
    c = voice.Commands(Path(tempfile.mkdtemp(dir=TMP)))
    c.set_takes("drollentol", "drollentol", takes)
    query = (0.7 * near + 0.3 * base + rng.normal(scale=0.1, size=base.shape)).astype(np.float32)
    alone = c.match(query)[0]
    c.set_takes(voice.OTHER, "other words", [near])
    with_other = c.match(query)[0]
    own = c.match((base + rng.normal(scale=0.3, size=base.shape)).astype(np.float32))[0]
    c.strict = 0.3
    strict = c.match((base + rng.normal(scale=0.3, size=base.shape)).astype(np.float32))[0]
    assert (alone, with_other, own, strict) == ("drollentol", None, "drollentol", None), (alone, with_other, own, strict)


def check_voice_lines_quick():
    """Each command's line is the same as comparing every take with every other (the quick way compares each pair once
    and stops a comparison once it cannot matter), is kept on disk for the same recordings (opening the Voice page
    measured them again: 2.7 s frozen with 14 commands), and is measured again when a recording changes."""
    import numpy as np
    from unhindered import voice
    rng = np.random.default_rng(5)
    folder = Path(tempfile.mkdtemp(dir=TMP))
    c = voice.Commands(folder)
    for k in range(5):
        base = rng.normal(size=(40 + 8 * k, voice.N_MEL)).astype(np.float32)
        c.set_takes("word%d" % k, "word%d" % k,
                    [(base + rng.normal(scale=0.3 + 0.1 * j, size=base.shape)).astype(np.float32) for j in range(4)])
    feats = {n: c._mfeats(n) for n in c.items}
    full = {}
    for n, T in feats.items():                  # (every pair, both ways round, to the end)
        own = max(min(voice.mdist(a, b) for j, b in enumerate(T) if j != i) for i, a in enumerate(T))
        line = min(max(voice.LINE_SCALE * own, voice.LINE_MIN), voice.LINE_MAX)
        full[n] = min(line, voice.LINE_OTHER * min(voice.mdist(a, b) for m, U in feats.items() if m != n
                                                   for a in T for b in U))
    quick = c.lines()
    assert all(abs(quick[n] - full[n]) < 1e-5 for n in full), (quick, full)
    a, b = feats["word0"][0], feats["word1"][0]
    assert voice.mdist(a, b, limit=0.01) == float("inf") and voice.mdist(a, b, limit=10.0) == voice.mdist(a, b)
    real, measured = voice._measure_lines, []
    voice._measure_lines = lambda f: measured.append(1) or real(f)
    try:
        again = voice.Commands(folder).lines()  # (a new start: from the disk, not measured)
        assert again == quick and not measured, (again, measured)
        c2 = voice.Commands(folder)
        c2.set_takes("word0", "word0", c2.items["word1"]["takes"])     # (recorded again: other takes)
        changed = c2.lines()
        assert measured and changed["word0"] != quick["word0"], (measured, changed, quick)
    finally:
        voice._measure_lines = real


@on_linux('launch')
def check_menu_entries_kept():
    """The installed programs' menu entries are read once and again only when a file changes (Profiles page, the
    pads' program cells: they read a few hundred files on every use)."""
    from unhindered import launch
    folder = Path(tempfile.mkdtemp(dir=TMP))
    (folder / "a.desktop").write_text("[Desktop Entry]\nType=Application\nName=Alpha\nExec=alpha\n")
    real, reads = (launch.APP_DIRS, launch._read_entries), []
    launch.APP_DIRS = [folder]
    launch._read_entries = lambda files: reads.append(1) or real[1](files)
    try:
        assert [a["name"] for a in launch.app_entries()] == ["Alpha"] and len(reads) == 1
        got = launch.app_entries()
        got[0]["name"] = "changed by a caller"
        assert [a["name"] for a in launch.app_entries()] == ["Alpha"] and len(reads) == 1, reads
        (folder / "b.desktop").write_text("[Desktop Entry]\nType=Application\nName=Beta\nExec=beta\n")
        assert [a["name"] for a in launch.app_entries()] == ["Alpha", "Beta"] and len(reads) == 2
        f = folder / "a.desktop"
        f.write_text("[Desktop Entry]\nType=Application\nName=Alpha 2\nExec=alpha\n")
        os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 10 ** 9))   # (a changed file: a new time)
        assert [a["name"] for a in launch.app_entries()] == ["Alpha 2", "Beta"] and len(reads) == 3
    finally:
        launch.APP_DIRS, launch._read_entries = real
        launch._ENTRIES = (None, [])


def check_profiles_page_open_windows():
    """The Profiles page shows at once: the open programs are asked in a thread (one desktop call per window: 0.15 s
    with 23 windows) and appear in the lists when the answer comes."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() or QApplication([])
    from unhindered import launch, system
    from unhindered.ui import profilespage
    from unhindered.ui.widgets import Store
    real = system.open_programs, launch.app_entries
    system.open_programs = lambda run=None: time.sleep(1.0) or [("anki",)]
    launch.app_entries = lambda: [{"id": "anki.desktop", "name": "Anki", "icon": "", "exec": "anki", "wmclass": ""}]
    try:
        page = profilespage.ProfilesPage(Store(), lambda name: None)
        t = time.monotonic()
        page.show()
        qt.processEvents()
        assert time.monotonic() - t < 0.8, "the page waited for the desktop: %.1f s" % (time.monotonic() - t)
        texts = lambda: [page.new_program.itemText(i) for i in range(page.new_program.count())]    # noqa: E731
        assert texts() == ["Anki"], texts()
        end = time.monotonic() + 10
        while "Anki (open)" not in texts() and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.02)
        assert texts() == ["Anki (open)", "Anki"], texts()
        page.hide()
    finally:
        system.open_programs, launch.app_entries = real


def check_busy_indicator():
    """Something loading shows a spinner with words in the header, but only when it takes long enough to be felt:
    quick work shows nothing; slow work shows it after SHOW_AFTER_MS (and screen readers are told), it stays at least
    MIN_SHOWN_MS, work in a thread brings its result back to the window's thread; work that holds the window shows
    the words first. The Voice page measures new recordings this way (it froze 2.7 s doing it in the window)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import threading
    import numpy as np
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
    qt = QApplication.instance() or QApplication([])
    from unhindered import voice
    from unhindered.ui import busy, voicepage
    from unhindered.ui.widgets import Store
    win = QWidget()
    ind = busy.Indicator()
    QVBoxLayout(win).addWidget(ind)
    win.show()
    real = busy.INDICATOR
    busy.INDICATOR = ind

    def spin(seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not (until and until()):
            qt.processEvents()
            time.sleep(0.01)
    try:
        busy.begin("quick", "Quick")            # (shorter than SHOW_AFTER_MS: nothing shown)
        spin(0.2)
        busy.end("quick")
        spin(busy.SHOW_AFTER_MS / 1000 + 0.2)
        assert not ind.isVisible() and ind.last_announcement is None
        got, where = [], []
        busy.run("slow", "Slow work…", lambda: (where.append(threading.get_ident()), time.sleep(0.8), 42)[2],
                 lambda r: got.append((r, threading.get_ident())))
        spin(busy.SHOW_AFTER_MS / 1000 + 0.15)
        assert ind.isVisible() and ind.text.text() == "Slow work…" and ind.last_announcement == "Slow work…"
        assert ind.spinner.timer.isActive()     # (it turns while the work runs in its thread)
        spin(3, lambda: got)
        assert got == [(42, threading.get_ident())] and where[0] != threading.get_ident(), (got, where)
        assert ind.isVisible()                  # (shown since ~0.4 s: kept until MIN_SHOWN_MS)
        spin(busy.MIN_SHOWN_MS / 1000 + 0.2)
        assert not ind.isVisible()
        failed = []
        busy.run("bad", "Bad", lambda: 1 / 0, failed.append)
        spin(3, lambda: failed)
        assert isinstance(failed[0], ZeroDivisionError), failed
        with busy.blocking("held", "Holding the window…"):
            assert ind.isVisible() and ind.text.text() == "Holding the window…"
        # the Voice page: recordings without known lines are measured in a thread; the table says so meanwhile
        folder = Path(tempfile.mkdtemp(dir=TMP))
        c = voice.Commands(folder)
        rng = np.random.default_rng(2)
        for k in range(3):
            base = rng.normal(size=(40, voice.N_MEL)).astype(np.float32)
            c.set_takes("w%d" % k, "w%d" % k, [(base + rng.normal(scale=0.3, size=base.shape)).astype(np.float32)
                                               for _ in range(3)])
        app = type("App", (), {"voice": type("V", (), {"commands": c, "diag": None})()})()
        slow = voice._measure_lines
        voice._measure_lines = lambda f: time.sleep(2.0) or slow(f)
        try:
            from PySide6.QtWidgets import QTableWidget
            page = voicepage.VoicePage(Store(), app)
            page.show()
            tips = lambda: [t.item(r, 2).toolTip() for t in page.findChildren(QTableWidget)   # noqa: E731
                            for r in range(t.rowCount()) if t.isVisibleTo(page)]
            spin(1.5, tips)                     # (the table is built just after the page shows; later under load)
            assert tips() and all(x == "being measured…" for x in tips()), tips()
            spin(8, lambda: tips() and all(x.startswith("line ") for x in tips()))
            assert all(x.startswith("line ") for x in tips()), tips()
            page.hide()
        finally:
            voice._measure_lines = slow
    finally:
        busy.INDICATOR = real
        win.hide()


def check_voice_sleep():
    """'klik' clicks; after 'slaap' (stop listening) it does nothing; 'luister' (start listening) wakes it again."""
    class FakeVoice:
        def events(self):
            return {20: ["Say:klik"], 40: ["Say:slaap"], 60: ["Say:klik"], 80: ["Say:luister"],
                    100: ["Say:klik"]}.get(N[0], [])

        def held(self):
            return None
    e = engine([binding("Say:klik", "left_tap"), binding("Say:slaap", "voice_sleep"),
                binding("Say:luister", "voice_wake")], lambda n: (0.0, 0.0, {}), mode="joystick")
    e.voice = FakeVoice()
    asleep = []
    run(e, 120, lambda n, e: asleep.append(e.live()["voice_asleep"]))
    clicks = [f for f, c, d in EVENTS if d and c == 0x110]
    assert len(clicks) == 2 and clicks[0] < 40 and clicks[1] >= 100, clicks
    assert asleep[50] and not asleep[90], (asleep[50], asleep[90])


def check_voice_diag():
    """Voice diagnostics: each sound gets a row (fired / beyond the line / dropped) and its features; a too-long sound
    is dropped once and its remainder is not matched as a sound of its own."""
    import json
    import numpy as np
    from unhindered import voice
    d = Path(tempfile.mkdtemp(dir=TMP))
    L = voice.Listener(voice.Commands(d / "cmds"))
    L.diag = d / "diag"
    rng = np.random.default_rng(0)
    def tone(f, sec):
        t = np.arange(int(16000 * sec)) / 16000
        return 0.3 * np.sin(2 * np.pi * f * t) * np.hanning(len(t))
    def feed(x):
        x = np.concatenate([rng.normal(0, 0.003, 8000), x, rng.normal(0, 0.003, 8000)]).astype(np.float32)
        for k in range(0, len(x), 480):                  # float32 like the microphone (rows failed on it, 20:41)
            L.feed(x[k:k + 480])
    feed(rng.normal(0, 0.003, 16000))
    L.record(3)
    for _ in range(3):
        feed(tone(440, 0.5))
    L.commands.set_takes("la", "la", *L.taken)
    feed(tone(440, 0.5)); feed(tone(900, 0.5)); feed(tone(440, 4.5))
    rows = [json.loads(x) for x in open(d / "diag" / "sounds.jsonl")]
    assert [r["result"] for r in rows] == ["fired", "beyond the line", "dropped: too long"], [r["result"] for r in rows]
    assert (d / "diag" / rows[0]["feats"]).exists()


def check_pad_programs_and_range():
    """A pad option 'app:music.desktop' asks the launcher to start it (a fake launcher: nothing really starts);
    with head movement 2x the same head turn picks a cell nearer the middle (abc at range 1 -> mno-row cell)."""
    from unhindered import launch
    started = []
    real = launch.start_app
    launch.start_app = lambda app_id: started.append(app_id)
    def script(n):
        f = {}
        if 20 <= n < 26 or 33 <= n < 39:
            f["browInnerUp"] = 0.8
        if 60 <= n < 66:
            f["eyeBlinkLeft"] = 0.9
        return ABC + (f,)
    try:
        typed = _pad_run({}, script, 90, cells={"abc": [["app:music.desktop"], "b", "c"]})
        assert started == ["music.desktop"] and typed == [], (started, typed)
        cells = []
        from unhindered import pads
        kb = dict(pads.load()["Keyboard"], range=2.0)
        pads.save({"Keyboard": pads.clean(kb)})
        e = engine([binding("Brows_Up_x2", "pad", "Keyboard")], script, smoothing_off=True, **SOON)
        run(e, 58, lambda n, e: cells.append(e.pad.cell if e.pad is not None else None))
        pads.PATH.unlink(missing_ok=True)
        assert cells[-1] not in (kb_index("abc"), None), "range 2 should not reach the corner cell: %s" % cells[-1]
    finally:
        launch.start_app = real


def check_experimental():
    """Test page try-out gestures: a nod (pitch +-6 deg, 2 Hz) is a nod and no shake, a shake the other way round,
    slow pointing around neither; raw values come out 0..1 also with missing blendshapes."""
    import math
    from unhindered.experimental import NodShake, blend_values
    def run_(f):
        d = NodShake()
        out = (0.0, 0.0)
        for k in range(45):
            t = k / 30
            yaw, pitch = f(t)
            out = d(yaw, pitch, 100 + t)
        return out
    nod = run_(lambda t: (0.3 * math.sin(t), 6 * math.sin(2 * math.pi * 2 * t)))      # (4 deg swings since the tuning)
    shake = run_(lambda t: (6 * math.sin(2 * math.pi * 2 * t), 0.3 * math.sin(t)))
    point = run_(lambda t: (8 * t, 3 * t))
    assert nod[0] >= 1 and nod[1] == 0, nod
    assert shake[1] >= 1 and shake[0] == 0, shake
    assert point == (0.0, 0.0), point
    v = blend_values({"mouthFunnel": 0.3, "mouthSmileLeft": 0.6})
    assert abs(v["Mouth_O"][1] - 0.6) < 1e-9 and v["Smile_Left"][1] == 1.0 and v["Jaw_Left"][1] == 0.0, v


def check_switch_bindings():
    """Bindings the window carries out ('Switch mode' / 'Switch profile', 'Read aloud' / 'Stop reading'): the engine
    asks the window once per trigger (rising edge)."""
    class FakeVoice:
        def events(self):
            return {20: ["Say:games"], 40: ["Say:werk"], 50: ["Say:lees"], 55: ["Say:stil"]}.get(N[0], [])

        def held(self):
            return None
    e = engine([binding("Say:games", "set_mode", "joystick"), binding("Say:werk", "set_profile", "Werk"),
                binding("Say:lees", "read_aloud", "nl"), binding("Say:stil", "stop_reading")],
               lambda n: (0.0, 0.0, {}), mode="screen")
    e.voice = FakeVoice()
    got = []
    run(e, 60, lambda n, e: got.extend(e.requests) or e.requests.clear())
    assert got == [("mode", "joystick"), ("profile", "Werk"), ("read", "nl"), ("read_stop", "")], got
    # reading aloud in a language: the binding's Act offers every language there is a voice for
    from unhindered import actions, speech
    from unhindered.bindings import IN_LANGUAGE
    from unhindered.ui.bindingspage import _choices
    for a in IN_LANGUAGE:                       # (at the text cursor also: only the sentence or the word)
        assert [v for v, _ in _choices(a) if v not in ("sentence", "word")] == [""] + list(speech.VOICES), _choices(a)
        assert actions.describe(a, "nl").endswith(": Dutch"), actions.describe(a, "nl")
    assert set(speech.SAMPLES) == set(speech.COMMON) == set(speech.VOICES)


def check_nod_shake():
    """Nod and Shake triggers: a nod (pitch +-6 deg, 3 swings) gives one short left click, a shake one right click;
    steady pointing gives none."""
    import math
    def script(n):
        t = n / 30
        if 30 <= n < 75:
            return (0.0, 6 * math.sin(2 * math.pi * 2 * (t - 1)), {})
        if 120 <= n < 165:
            return (6 * math.sin(2 * math.pi * 2 * (t - 4)), 0.0, {})
        return (0.1 * n, 0.0, {})
    run(engine([binding("Nod", "left_tap"), binding("Shake", "right_tap")], script, mode="joystick"), 220)
    left = [f for f, c, d in EVENTS if d and c == 0x110]
    right = [f for f, c, d in EVENTS if d and c == 0x111]
    assert len(left) == 1 and 30 <= left[0] < 80 and len(right) == 1 and 120 <= right[0] < 170, (left, right)


def check_touchpads():
    """Several touchpads (like a mouse with a different dpi): the same kiss + 5 deg head turn moves
    the pointer ~320 px with the Normal touchpad and ~0.3 of that with the built-in Precise one (one gesture, no
    second one held); a touchpad of its own with speed 2 twice as far; an unknown name = Normal."""
    import json
    def script(n):
        yaw = 0.0 if n < 30 else min(n - 30, 40) / 40 * 5.0
        return yaw, 0.0, {"mouthPucker": 0.9} if 20 <= n < 110 else {}
    moved = {}
    for name, extra in (("", ""), ("Precise", ""), ("Fast", json.dumps([{"name": "Fast", "mode": "relative", "gain": 2.0}])),
                        ("Gone", "")):
        at = {}
        run(engine([binding("Kiss", "move_pointer", name)], script, mode="gestures", touchpads=extra,
                   virtual=True),
            110, lambda n, e: at.__setitem__(n, e.mouse.hand_ptr))
        moved[name] = at[105][0] - at[35][0]
    assert 280 < moved[""] < 360, moved
    assert abs(moved["Precise"] / moved[""] - 0.3) < 0.05, moved
    assert abs(moved["Fast"] / moved[""] - 2.0) < 0.1, moved
    assert abs(moved["Gone"] - moved[""]) < 1, moved


def check_grab_settled():
    """Start / hold / release (raising the eyebrows with the head still must grab the pointer, not lower it): a 0.2 s
    raise that also tilts the measured head pitch 2 deg (no face model: nothing corrects
    it), the eyebrows bound to Move the pointer: it grabs once the raise is steady (hold), so the still head moves
    the pointer only by the smoothing's tail; start -> hold -> (gone), and it lets go when the eyebrows come down."""
    def script(n):
        k = min(max((n - 30) / 6, 0.0), 1.0) if n < 120 else 0.0      # raise over 6 frames (0.2 s, as recorded), down at 120
        return 0.0, 2.0 * k, {"browInnerUp": 0.9 * k}
    ys, phases, grabbed = {}, [], []
    run(engine([binding("Brows_Up", "move_pointer")], script, mode="gestures", virtual=True), 150,
        lambda n, e: (ys.__setitem__(n, e.mouse.hand_ptr), grabbed.append(e.clutch is not None),
                      phases.append(e.gest.phase.get("Brows_Up") if e.gest else None)))
    at = [n for n in ys if ys[n] is not None]
    assert at, "never grabbed"
    moved = max(abs(ys[n][1] - ys[at[0]][1]) for n in at)
    assert moved < 4, "the pointer moved %.1f px while the head was still" % moved   # (smoothing tail: 3 px)
    seq = [p for i, p in enumerate(phases) if p and (i == 0 or phases[i - 1] != p)]
    assert seq[:2] == ["start", "hold"], seq
    assert not grabbed[-1], "still holding the pointer after the eyebrows came down"


def check_grab_dip():
    """A kiss that dips for 0.2 s (turned where it reads weaker) while the head turns 5 deg: it stays grabbed (paused
    during the dip) and ends where the whole turn points (~305 px, as without a dip); a real end (lips relaxed) lets go
    and the pointer stays where the kiss weakened."""
    def script(n):
        yaw = min(max(n - 40, 0), 60) / 60 * 5.0
        kiss = 0.9 if 20 <= n < 130 and not 70 <= n < 76 else 0.0
        return yaw, 0.0, {"mouthPucker": kiss}
    xs, grabbed = {}, {}
    run(engine([binding("Kiss", "move_pointer")], script, mode="gestures", virtual=True), 160,
        lambda n, e: (xs.__setitem__(n, e.mouse.hand_ptr), grabbed.__setitem__(n, e.clutch is not None)))
    assert all(grabbed[n] for n in range(40, 129)), [n for n in range(40, 129) if not grabbed[n]]
    moved = xs[125][0] - xs[40][0]
    assert 280 < moved < 340, moved
    assert not grabbed[150], "still grabbed after the kiss ended"


def check_speed_recommend():
    """Per-expression speed from the training data, with recommended settings and the expectation: a slow starter whose
    quick grab is clearly sooner -> grab quickly; a hold under 1.15x its line -> a lower line; a fast one -> nothing;
    the expectation lines fill in."""
    from unhindered.gesturespeed import recommend
    cfg = dict(config.load_config(), grab_quick=[], grab_pace="steady", thr_Kiss=0.35, thr_Frown=0.7, thr_Brows_Up=0.5)
    slow = dict(rise_s=0.24, grab_s={"steady": 0.41, "quick": 0.31}, dips_still=13, dips_moving=40, release_s=0.07,
                held=0.89, thr=0.35)
    rec, lines = recommend(slow, cfg, "Kiss")
    assert rec == {"grab_quick": True}, rec
    text = [fmt % args for fmt, args in lines]
    assert text[0] == "grabs 0.41 s after you start" and "(quick: 0.31 s)" in text, text
    rec, _ = recommend(dict(slow, grab_s={"steady": 0.71, "quick": 0.69}, held=0.66, thr=0.7), cfg, "Frown")
    assert rec == {"thr_Frown": 0.49}, rec          # 0.75 x the held 0.66
    rec, _ = recommend(dict(slow, grab_s={"steady": 0.23, "quick": 0.23}, held=0.63), cfg, "Brows_Up")
    assert rec == {}, rec


def check_touchpad_stack():
    """Two pointer gestures at once: smile (Normal) held, then eyebrows (Precise) on top -> Precise;
    eyebrows let go -> Normal again; the head moves the same 5 deg in each part, so the pointer moves ~305 px, then
    ~0.3 of that, then ~305 again; an old "precision" binding loads as Move the pointer with Precise."""
    from unhindered.bindings import clean
    def script(n):
        yaw = 0.0
        for a, b in ((30, 60), (90, 120), (150, 180)):          # three equal turns of 5 deg
            yaw += min(max(n - a, 0), b - a) / (b - a) * 5.0
        f = {}
        if 10 <= n < 200:
            f["mouthSmileLeft"] = f["mouthSmileRight"] = 0.9
        if 75 <= n < 135:
            f["browInnerUp"] = 0.9
        return yaw, 0.0, f
    xs = {}
    run(engine([binding("Smile", "move_pointer", ""), binding("Brows_Up", "move_pointer", "Precise")], script, virtual=True,
               mode="gestures"), 200, lambda n, e: xs.__setitem__(n, e.mouse.hand_ptr))
    parts = [xs[b][0] - xs[a][0] for a, b in ((28, 64), (88, 124), (148, 184))]
    assert 280 < parts[0] < 340 and 70 < parts[1] < 115 and 280 < parts[2] < 340, parts
    old = clean([{"trigger": "Kiss", "action": "precision"}])
    assert old and old[0]["action"] == "move_pointer" and old[0]["keys"] == "Precise", old


def check_hand_combos():
    """Hand combinations: "Rock>Fingers_4" = rock, then 4 fingers (one hand): on after B is shown
    0.25 s with rock gone, 4 fingers' own binding waits meanwhile; 4 fingers without rock before = only itself; too
    late (> 1.5 s) = nothing; "Rock+Fingers_4" = both at once on two hands; bound combos need the hand recogniser."""
    from unhindered.bindings import describe, is_trigger, uses_gestures
    from unhindered.combos import Combos
    from unhindered.gesturenames import needs_hands
    assert is_trigger("Rock>Fingers_4") and is_trigger("Rock+Fingers_4") and not is_trigger("Rock>Nonsense")
    assert describe("Rock>Fingers_4") == "Rock (horns), then 4 fingers", describe("Rock>Fingers_4")
    assert needs_hands(uses_gestures([binding("Rock>Fingers_4", "press_keys", "ctrl+alt+right")]))
    def play(seq, combos, hands=None):
        c, outs = Combos(), []
        for k, on in enumerate(seq):
            out, taken = c(combos, set(on), hands[k] if hands else [], k / 30)
            outs.append((out, taken))
        return outs
    T = {"Rock>Fingers_4"}
    seq = [{"Rock"}] * 15 + [set()] * 6 + [{"Fingers_4"}] * 20 + [set()] * 5
    outs = play(seq, T)
    on_at = [k for k, (o, _) in enumerate(outs) if o]
    assert on_at and 21 + 7 <= on_at[0] <= 21 + 9 and on_at[-1] == 40, on_at
    assert all("Fingers_4" in outs[k][1] for k in range(21, 41)), "4 fingers' own binding acted meanwhile"
    outs = play([set()] * 10 + [{"Fingers_4"}] * 20, T)
    assert not any(o for o, _ in outs) and not any(t for _, t in outs), "4 fingers alone made the combination"
    outs = play([{"Rock"}] * 10 + [set()] * 50 + [{"Fingers_4"}] * 20, T)
    assert not any(o for o, _ in outs), "too late still made the combination"
    two = [[{"Rock", "Left_Rock"}, {"Fingers_4", "Right_Fingers_4"}]] * 15
    outs = play([{"Rock", "Fingers_4"}] * 15, {"Rock+Fingers_4"}, two)
    assert outs[-1][0] == {"Rock+Fingers_4"} and not outs[3][0], [o for o, _ in outs]
    one = [[{"Rock", "Fingers_4"}]] * 15                        # one hand cannot do both at once
    assert not any(o for o, _ in play([{"Rock", "Fingers_4"}] * 15, {"Rock+Fingers_4"}, one))


def check_marker_triggers():
    """Printed markers held up are triggers: each marker by its number and the way its top points, seen from the
    person (marker 1 tilted to their right = "Marker_1_Right"). A marker counts after two looks in a row (one false
    find does nothing), stays through a short gap, and its way changes only well past half-way and after two looks
    agree (no flapping at 45 degrees). Tilted sideways from that way and the card's face turned up / down are triggers
    too, and so is one edge nearer the camera than the other (left / right as the person sees it, top / bottom),
    however the marker is turned (a square seen face-on fits two poses: the flatter one). The detector finds them on drawn camera pictures
    in every way; while nothing
    uses them it looks in every 3rd picture only, with the feature off never."""
    from unhindered import marker as mk
    det = mk.detector()
    for roll, way in ((0, "Up"), (90, "Right"), (-90, "Left"), (180, "Down"), (30, "Up"), (-60, "Left")):
        tags = mk.find_all(det, _tag_picture(0, 0, roll))
        assert list(tags) == [0] and mk.way(mk.top_angle(tags[0])) == way, (roll, tags and
                                                                            mk.top_angle(tags[0]))
    up = 100 + 30 * np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)

    def turned(deg):                            # the upright corners turned (+ = top to the person's left)
        a = math.radians(deg)
        rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        return (up - 100) @ rot.T + 100
    assert abs(mk.top_angle(turned(70)) - 70) < 1e-6
    t = mk.MarkerTriggers()
    assert t.update({0: up}, 0.0) == set()                      # one look: maybe a false find
    assert t.update(None, 0.03) == set()                        # (a picture not looked at)
    assert t.update({0: up}, 0.07) == {"Marker_1", "Marker_1_Up"}
    assert t.update({}, 0.1) == {"Marker_1", "Marker_1_Up"}     # a blurred picture: kept
    turn = lambda got: {n for n in got if "Tilt" not in n and "Turn" not in n}   # noqa: E731 (the way only)
    assert turn(t.update({0: turned(55)}, 0.15)) == {"Marker_1", "Marker_1_Up"}   # past 45 deg, within the margin
    assert turn(t.update({0: turned(70)}, 0.2)) == {"Marker_1", "Marker_1_Up"}    # once: not yet
    assert turn(t.update({0: turned(70)}, 0.25)) == {"Marker_1", "Marker_1_Left"}
    assert turn(t.update({0: turned(70), 4: up}, 0.3)) == {"Marker_1", "Marker_1_Left"}
    assert turn(t.update({4: up}, 0.35)) == {"Marker_1", "Marker_1_Left", "Marker_5", "Marker_5_Up"}
    assert t.update({4: up}, 0.4 + mk.KEEP_S) == {"Marker_5", "Marker_5_Up"}  # marker 1 gone a while: off
    t = mk.MarkerTriggers()                     # tilted sideways from the way it points: past 20, back under 12 deg
    for k, (deg, want) in enumerate(((0, None), (0, None), (15, None), (25, "Tilt_Left"), (15, "Tilt_Left"),
                                     (5, None), (-25, "Tilt_Right"), (90, "Tilt_Left"), (90, None))):
        got = t.update({0: turned(deg)}, k * 0.03)
        assert {n for n in got if "Tilt" in n} == ({"Marker_1_" + want} if want else set()), (deg, got)
    assert "Marker_1_Left" in got               # (a quarter turn: the way changed, not a tilt)
    # an edge nearer the camera (drawn pictures, 5 cm at 60 cm; looking up = the bottom edge nearer, turning to your
    # right = the left edge nearer): on past 25 deg over the median of 3 looks, off under 15
    near = lambda got: {n for n in got if n.endswith("_Near")}     # noqa: E731
    for turn, (plus, minus) in (((0, 1), ("Bottom_Near", "Top_Near")), ((1, 0), ("Left_Near", "Right_Near"))):
        t = mk.MarkerTriggers()
        for k, (deg, want) in enumerate(((0, None), (0, None), (35, None), (35, plus), (20, plus), (0, plus),
                                         (0, None), (-35, None), (-35, minus))):
            got = t.update(mk.find_all(det, _tag_picture(deg * turn[0], deg * turn[1], dist=60)), k * 0.03)
            assert near(got) == ({"Marker_1_" + want} if want else set()), (turn, deg, got)
    for y, p_, roll in ((0, -35, 0), (0, 0, 0), (0, 20, 0), (0, 35, 0), (30, 0, 0), (-20, 0, 0), (30, 0, 90),
                        (30, 0, 180), (20, 20, 0)):      # about the angles (the camera's angle is a guess), however turned
        got = mk.leans(mk.find_all(det, _tag_picture(y, p_, roll, dist=60))[0], 640)
        assert abs(got[0] - y) < 4 and abs(got[1] - p_) < 4, ((y, p_, roll), got)
    for c in ((100, 100), (320, 240), (540, 400)):  # held flat towards the camera anywhere in the picture: nothing
        assert max(map(abs, mk.leans(np.array(c) + 30 * np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float),
                                     640))) < 1
    t = mk.MarkerTriggers()                     # looks far apart (a slow computer): kept until the next look or two
    for k in range(4):
        assert t.update({0: up} if k % 3 == 0 else None, k * 0.15) is not None
    assert "Marker_1" in t.update({0: up}, 0.9) and "Marker_1" in t.update(None, 1.2)

    class Face:
        def __init__(self):
            self.frame = None
        def read(self):
            self.frame = _tag_picture(0, 0)
            return htr.Pose(0, 0, 0, 0, 0, -50)
        def close(self):
            pass
    f = mk.MarkerTracker(Face(), "face")
    f.used = False
    looked = 0
    for _ in range(9):
        assert f.read() is not None
        looked += f.tags is not None
    assert looked == 3 and f.all_tags and f.corners is None     # every 3rd; the face still points
    f.look = False
    for _ in range(6):
        f.read()
        assert f.tags is None and not f.all_tags                # the feature off: never looked for
    from unhindered.bindings import describe, is_trigger
    assert is_trigger("Marker_10_Down") and is_trigger("Marker_2_x3") and is_trigger("Kiss>Marker_4_Right")
    assert not is_trigger("Marker_11") and not is_trigger("Marker_3_Sideways")
    assert describe("Marker_3_Left") == "Marker 3 top to your left" and describe("Marker_7") == "Marker 7 shown"
    assert describe("Marker_10_Top_Near_x2") == "Marker 10 top edge towards the camera, twice"


def _tag_picture(yaw, pitch, roll=0.0, dist=50.0, size=5.0, w=640, h=480, noise=0.0, rng=None):
    """A drawn camera picture of a marker on a head (the tag 10 cm in front of the neck's turning point) turned this
    far (degrees, + = the person's right / up / tilted right)."""
    import cv2
    from unhindered import marker as mk
    y, p, r = (math.radians(v) for v in (yaw, pitch, roll))
    ry = np.array([[math.cos(-y), 0, math.sin(-y)], [0, 1, 0], [-math.sin(-y), 0, math.cos(-y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(-p), -math.sin(-p)], [0, math.sin(-p), math.cos(-p)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    px, pad = 200, 40
    tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(mk.FAMILY), 0, px, borderBits=1)
    src = np.full((px + 2 * pad, px + 2 * pad), 255, np.uint8)
    src[pad:pad + px, pad:pad + px] = tag
    half = size / 2 * (px + 2 * pad) / px
    obj = np.array([[-half, half, 10.0], [half, half, 10.0], [half, -half, 10.0], [-half, -half, 10.0]])
    pts = (ry @ rx @ rz @ obj.T).T + np.array([0.0, 0.0, -dist - 10.0])
    cvp = (mk.camera_matrix(w, h) @ (pts * np.array([1, -1, -1])).T).T
    corners = (cvp[:, :2] / cvp[:, 2:]).astype(np.float32)
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [src.shape[1], 0], [src.shape[1], src.shape[0]],
                                                [0, src.shape[0]]]), corners)
    out = cv2.warpPerspective(src, m, (w, h), borderValue=120).astype(np.float64)
    if noise:
        out += rng.normal(0, noise, out.shape)
    return cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def check_marker_dial():
    """A printed marker as a dial: every step of marker_turn_step degrees turned is one trigger, "Marker_N_Turn_Left"
    (to the person's left) or "_Turn_Right", each on for one picture with two off after it, so each step acts once
    (quick turns queue their steps); wobbling around a step's edge gives one step, not a flutter. Through the engine:
    a click per step turned right, a scroll notch per step turned left (up)."""
    from unhindered import marker as mk
    up = 100 + 30 * np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)

    def turned(deg):                            # + = top to the person's left
        a = math.radians(deg)
        rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        return (up - 100) @ rot.T + 100
    t = mk.MarkerTriggers(step=15)
    got = []
    for k, deg in enumerate([0] * 3 + [2.5 * j for j in range(21)] + [50] * 6):     # 0 -> 50 deg to the left
        got.append({n for n in t.update({0: turned(deg)}, k * 0.03) if "Turn" in n})
    steps = [g for g in got if g]
    assert steps == [{"Marker_1_Turn_Left"}] * 3, got
    assert all(not got[k] or not got[k + 1] for k in range(len(got) - 1))     # each step its own press
    t = mk.MarkerTriggers(step=15)
    wobble = [0, 0, 0, 14, 15.5, 14.5, 15.5, 14.6, 15.4, 15, 14.5, 15.5]
    got = [{n for n in t.update({0: turned(d)}, k * 0.03) if "Turn" in n} for k, d in enumerate(wobble + [15] * 4)]
    assert [g for g in got if g] == [{"Marker_1_Turn_Left"}], got
    t = mk.MarkerTriggers(step=15)              # quick: 45 deg in two pictures, the steps queue
    got = [{n for n in t.update({0: turned(d)}, k * 0.03) if "Turn" in n}
           for k, d in enumerate([0, 0, 0, -22, -46] + [-46] * 10)]
    assert [g for g in got if g] == [{"Marker_1_Turn_Right"}] * 3, got
    # the engine: a click per step to the right, a scroll notch per step to the left
    show = {}

    class Cards:
        face_off, look, used = False, True, True
        frame, landmarks, blendshapes, eye_v, mouth = np.zeros((480, 640, 3), np.uint8), None, None, None, 0.0
        tag_width, tag_height = 640, 480

        def read(self):
            time.sleep(FRAME_S[0])
            self.tags = dict(show.get(N[0], {}))
            return None
    for n in range(1, 121):
        deg = 0 if n <= 10 else -2.5 * min(n - 10, 18) if n <= 60 else -45 + 2.5 * min(n - 60, 12)
        show[n] = {0: turned(deg)}              # right 45 deg (3 steps), then back left 30 (2 steps)
    e = engine([binding("Marker_1_Turn_Right", "left_tap"), binding("Marker_1_Turn_Left", "scroll")],
               lambda n: None, mode="gestures", virtual=True)
    e.tracker = Cards()
    notches = []
    real = e.mouse.scroll
    e.mouse.scroll = lambda n, *a: (notches.append(n), real(n, *a))
    run(e, 120)
    downs = [ev for ev in EVENTS if ev[1] == 0x110 and ev[2]]
    assert len(downs) == 3, EVENTS
    assert len(notches) == 2 and all(n > 0 for n in notches), notches     # (left = up)


def check_marker_follow():
    """A moving card blurs, and the detector loses a small marker in the blur (drawn 32 px marker moving up to 14 px a
    picture: about 40% of the pictures missed): its corners are followed through them, so it stays found and in
    place; taken away (an empty picture), it is gone at once, not followed onto the background."""
    import cv2
    from unhindered import marker as mk
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    tag = cv2.copyMakeBorder(cv2.aruco.generateImageMarker(d, 1, 32, borderBits=1), 4, 4, 4, 4,
                             cv2.BORDER_CONSTANT, value=255)
    rng = np.random.default_rng(2)

    def picture(x, blur):
        img = np.full((480, 640), 150, np.uint8)
        if x is not None:
            img[200:200 + tag.shape[0], int(x):int(x) + tag.shape[1]] = tag
        if blur:
            k = np.zeros((blur, blur), np.float32)
            k[(blur - 1) // 2, :] = 1               # sideways motion blur
            img = cv2.filter2D(img, -1, k / k.sum())
        img = np.clip(img + rng.normal(0, 4, img.shape), 0, 255).astype(np.uint8)
        return cv2.cvtColor(cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 0),
                            cv2.COLOR_GRAY2BGR)
    speed = [0] * 6 + list(np.linspace(0, 14, 8)) + [14] * 10 + list(np.linspace(14, 0, 8)) + [0] * 4
    xs = list(np.cumsum([100] + speed[1:]))
    pics = [(picture(x, int(v)), x) for x, v in zip(xs, speed)] + [(picture(None, 0), None)] * 3

    class Inner:
        frame = None

        def read(self):
            self.frame = pics.pop(0)[0]
            return None
    tr = mk.MarkerTracker(Inner(), "face")
    missed = followed = 0
    det = mk.detector()
    for x in xs:
        frame = pics[0][0]
        tr.read()
        missed += 1 not in mk.find_all(det, frame)
        assert 1 in tr.tags, x                                  # kept through every blurred picture
        followed += 1
        assert abs(tr.tags[1].mean(axis=0)[0] - (x + 4 + 16)) < 3, (x, tr.tags[1].mean(axis=0))
    assert missed >= 8, missed                  # (the blur does lose it on its own)
    tr.read()
    assert 1 not in tr.tags                     # taken away: gone at once


def check_marker_pointer():
    """A printed marker bound to "Move the pointer" moves the pointer itself, with no face at all (the head pointer
    and face expressions both off: no face tracking): held up pointing the bound way, the pointer moves as far as
    the marker does, from where it is (the card to the person's right = the picture's left = the pointer right).
    Debounced: a card trembling 1.4 px does not move it, and the marker lost for a third of a second (blur) pauses it
    and goes on from the same grab; another way, or the card put down, and the pointer stays. Such a binding is kept
    when the head pointer is off."""
    from unhindered import abilities as ab
    up = 100 + 30 * np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)
    down = up[[2, 3, 0, 1]]                     # turned half a turn: its top points down
    show = {}

    class Cards:
        face_off, look, used = False, True, True
        frame, landmarks, blendshapes, eye_v, mouth = np.zeros((480, 640, 3), np.uint8), None, None, None, 0.0
        tag_width, tag_height = 640, 480

        def read(self):
            self.tags = dict(show.get(N[0], {}))
            return None
    off = ab.dump({"face": "off", "head_pointer": "off"})
    e = engine([binding("Marker_2_Down", "move_pointer")], lambda n: None, mode="gestures", virtual=True,
               features=off)
    assert [b["trigger"] for b in e.bindings()] == ["Marker_2_Down"]
    e.tracker = Cards()
    for n in range(1, 11):                      # held still, trembling within the slack
        show[n] = {1: down + [0.7 * (-1) ** n, 0]}
    for n in range(11, 21):                     # moved 64 px left in the picture
        show[n] = {1: down - [6.4 * (n - 10), 0]}
    for n in range(31, 41):                     # lost in 21-30 (a third of a second), back further on
        show[n] = {1: down - [84, 0]}
    for n in range(41, 81):                     # turned up: not bound
        show[n] = {1: up - [84, 0]}
    at = []
    run(e, 80, lambda n, e: at.append(e.mouse.hand_ptr))
    assert e.face_off
    start = at[1]
    assert start is not None and abs(start[0] - 960) < 2 and abs(start[1] - 540) < 2, at[:3]
    assert all(abs(p[0] - start[0]) < 1 for p in at[1:10]), [round(p[0], 1) for p in at[1:10]]   # tremor: nothing
    moved = at[19]
    assert moved[0] > start[0] + 100 and abs(moved[1] - start[1]) < 5, (start, moved)
    assert all(p is not None for p in at[19:40]), at[19:40]     # the dropout: paused, not let go
    assert at[39][0] > moved[0] + 20, (moved, at[39])           # ... and on from the same grab
    assert at[-1] is None                       # pointing up (not bound): let go, the pointer stays


def check_marker():
    """Marker pointer: a printed tag's place gives the head's turn in about degrees (drawn tags turned 20 deg read
    within 1.5 deg; the turn directions as the face's), with little jitter (camera noise: < 0.05 deg); modes: "marker"
    points with the tag only, "either" gives the face's pose while it is seen, learns how the tag follows it, and
    stands in when the face is lost; the printable sheet's tags are found."""
    from unhindered import marker as mk
    from unhindered.tracker import Pose
    det = mk.detector()
    for want in ((20, 0, 0), (-20, 0, 0), (0, 15, 0), (0, -15, 0), (0, 0, 10)):
        got = mk.pose(mk.find(det, _tag_picture(*want))[0], 640, 480)
        assert max(abs(a - b) for a, b in zip((got.yaw, got.pitch, got.roll), want)) < 1.5, (want, got)
    rng = np.random.default_rng(3)
    ys = [mk.pose(mk.find(det, _tag_picture(10, 5, noise=6, rng=rng))[0], 640, 480).yaw for _ in range(30)]
    assert np.std(ys) < 0.05, np.std(ys)

    class Face:                                 # the face tracker: a pose while "face" is True
        def __init__(self):
            self.frame, self.face, self.turn = None, True, (0.0, 0.0)
            self.landmarks = "points"
        def read(self):
            self.frame = _tag_picture(*self.turn)
            return Pose(self.turn[0] * 1.1 + 2, self.turn[1] * 0.9 - 1, 0, 0, 0, -50) if self.face else None
        def close(self):
            pass
    face = Face()
    t = mk.MarkerTracker(face, "marker")
    face.turn = (12.0, 4.0)
    p = t.read()
    assert abs(p.yaw - 12) < 1.5 and abs(p.pitch - 4) < 1.5 and t.landmarks == "points" and t.standing_in
    face2 = Face()
    e = mk.MarkerTracker(face2, "either")
    for k in range(120):                        # both seen while the head moves around: it learns
        face2.turn = (15 * math.sin(k / 9), 8 * math.cos(k / 7))
        p = e.read()
        assert not e.standing_in and abs(p.yaw - (face2.turn[0] * 1.1 + 2)) < 1e-9
    assert e.fit is not None
    face2.face, face2.turn = False, (10.0, -5.0)    # the face is lost: the tag stands in, in the face's terms
    p = e.read()
    assert e.standing_in and abs(p.yaw - 13.0) < 1.5 and abs(p.pitch - (-5.5)) < 1.5, p
    off = mk.MarkerTracker(Face(), "face")
    assert off.read() is not None and off.corners is None
    import cv2
    for size in (3.0, 6.0):                     # the sheet: 10 different markers, each found as itself
        found = set()
        for page in mk.sheet_pages(size, dpi=150):
            _, ids, _ = det.detectMarkers(page)
            found |= {int(i) for i in np.asarray(ids).ravel()} if ids is not None else set()
        assert found == set(range(mk.MARKERS)), (size, sorted(found))
    two = np.full((480, 640), 255, np.uint8)    # two markers in view: the chosen one points, others are ignored
    d = cv2.aruco.getPredefinedDictionary(mk.FAMILY)
    two[60:260, 40:240] = cv2.aruco.generateImageMarker(d, 2, 200, borderBits=1)       # marker 3, big
    two[150:270, 400:520] = cv2.aruco.generateImageMarker(d, 6, 120, borderBits=1)     # marker 7, smaller
    assert mk.find(det, two)[1] == 2 and mk.find(det, two, 6)[1] == 6 and mk.find(det, two, 4) is None
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    pdf = mk.sheet_pdf(TMP / "markers.pdf", 5.0, dpi=150)
    data = open(pdf, "rb").read()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page\r") + \
        data.count(b"/Type /Page ") >= 2, len(data)              # 10 markers of 5 cm: more than one A4 page


def check_google_block():
    """Windows: blocking MediaPipe's usage reports with the hosts file. Our line is added once, a line the person
    wrote themselves counts as blocked and stays when we allow it again; the change goes through Windows'
    administrator prompt (RunAs); the General page shows the state and switches it (a temporary hosts file and a fake
    prompt: the real file is never touched)."""
    import base64
    from unhindered import googleblock as gb
    base = "# Copyright\r\n127.0.0.1 localhost\r\n"
    assert not gb.blocked(base)
    on = gb.with_block(base)
    assert gb.blocked(on) and gb.with_block(on) == on and on.count(gb.MARK) == 1
    assert "'" not in gb.MARK                  # (it goes inside PowerShell's '...' here and in the uninstaller)
    assert gb.without_block(on) == base
    own = base + "0.0.0.0   PLAY.googleapis.com\r\n"                # the person's own line
    assert gb.blocked(own) and gb.without_block(own) == own
    assert not gb.blocked(base + "# 0.0.0.0 play.googleapis.com\r\n")  # a comment blocks nothing
    cmd = gb.command(True)
    assert cmd[0].lower().endswith("powershell.exe") and "'" + cmd[0] + "' -Verb RunAs" in cmd[-1]
    inner = base64.b64decode(cmd[-1].split("-EncodedCommand ")[1].split("'")[0]).decode("utf-16-le")
    assert "Add-Content" in inner and gb.LINE in inner and "flushdns" in inner
    assert "Where-Object" in base64.b64decode(gb.command(False)[-1].split("-EncodedCommand ")[1].split("'")[0]
                                              ).decode("utf-16-le")
    for script in (gb.script(True), gb.script(False)):     # a hosts file in use for a moment: tried again; a copy
        assert "'Stop'" in script and "Start-Sleep" in script and ".unhindered-copy" in script   # put back if emptied
    assert "if (Select-String" in gb.script(False)          # (nothing rewritten when our line is not there)
    root = TMP / "winroot"
    hosts = root / "System32" / "drivers" / "etc" / "hosts"
    hosts.parent.mkdir(parents=True, exist_ok=True)
    write = lambda text: hosts.write_bytes(text.encode())     # noqa: E731 (Windows line ends kept as they are)
    write(base)
    old_root = os.environ.get("SystemRoot")
    os.environ["SystemRoot"] = str(root)
    asked = []

    def fake_prompt(argv):                      # as if the person said yes in Windows' prompt
        asked.append(argv)
        block = "Add-Content" in base64.b64decode(argv[-1].split("-EncodedCommand ")[1].split("'")[0]).decode("utf-16-le")
        text = hosts.read_bytes().decode()
        write(gb.with_block(text) if block else gb.without_block(text))
    real_run = gb._run
    gb._run = fake_prompt
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() or QApplication([])
    from unhindered import system
    real_platform = system.PLATFORM
    try:
        assert gb.state() is False and gb.apply(True) is True and gb.state() is True
        assert gb.apply(False) is False and hosts.read_bytes().decode() == base and len(asked) == 2
        system.PLATFORM = "windows"
        from unhindered.ui.generalpage import GeneralPage
        from unhindered.ui.widgets import Store
        page = GeneralPage(Store())
        assert "not blocked" in page.google_state.text(), page.google_state.text()
        page.google_button.click()
        t0 = time.monotonic()
        while "Now: blocked" not in page.google_state.text() and time.monotonic() - t0 < 5:
            qt.processEvents()
            time.sleep(0.02)
        assert "Now: blocked" in page.google_state.text() and gb.blocked(hosts.read_bytes().decode())
        assert not page.google_button.isHidden()
        write(own)                              # blocked by the person's own line: said, and nothing offered that
        page._google_show()                     # would ask for administrator rights and then change nothing
        assert "already in the hosts file" in page.google_state.text() and page.google_button.isHidden()
        assert gb.own_line() is False and gb.ours(on)
    finally:
        system.PLATFORM = real_platform
        gb._run = real_run
        if old_root is None:
            os.environ.pop("SystemRoot", None)
        else:
            os.environ["SystemRoot"] = old_root


def check_combination_steps():
    """Combinations in flat steps: "Brows_Up_x5>Frown_x3>Smile+Wink_Left+Rock" (5 raised eyebrows, then 3 frowns,
    then smile + left wink + rock together) is on once the last step has lasted 0.25 s, until it ends; a skipped step,
    a step too late, or the last step missing one of its gestures makes nothing; the frowns' and the smile's own
    bindings wait while it is under way. Nesting cannot be written: any order of and / then is a list of steps."""
    from unhindered.bindings import describe, is_trigger
    from unhindered.combos import Combos, join, parse
    T = "Brows_Up_x5>Frown_x3>Smile+Wink_Left+Rock"
    assert is_trigger(T) and join(parse(T)) == T and len(parse(T)) == 3
    assert describe(T) == "Raise eyebrows, 5 times, then Frown, 3 times, then Smile + Wink left eye + Rock (horns)", \
        describe(T)
    assert parse("Kiss+Kiss") is None and parse("Kiss>Nonsense") is None and parse("Kiss") is None
    assert is_trigger("Kiss>Smile>Kiss_x2>Frown+Smile>Rock")       # any length

    def frames(brows=True, frowns=True, late=0, last=("Smile", "Wink_Left", "Rock")):
        out = []                                # (on, repeats, seen, hands) per frame at 30 a second
        for k in range(5):                      # 5 raises: the 5th counts as Brows_Up_x5
            out += [({"Brows_Up"}, {"Brows_Up_x5"} if k == 4 else set(), {"Brows_Up"}, [])] * 4 if brows else []
            out += [(set(), set(), set(), [])] * 3
        out += [(set(), set(), set(), [])] * (6 + late)
        for k in range(3):
            out += [({"Frown"}, {"Frown_x3"} if k == 2 else set(), {"Frown"}, [])] * 5 if frowns else []
            out += [(set(), set(), set(), [])] * 4
        out += [(set(), set(), set(), [])] * 6
        out += [(set(last), set(), set(last), [{"Rock"}])] * 20 + [(set(), set(), set(), [])] * 5
        return out

    def play(seq):
        c, outs = Combos(), []
        for k, (on, rep, seen, hands) in enumerate(seq):
            outs.append(c({T}, on, hands, k / 30, frozenset(rep), frozenset(seen)))
        return outs
    seq = frames()
    outs = play(seq)
    start = next(k for k, f in enumerate(seq) if "Smile" in f[0])
    on_at = [k for k, (o, _) in enumerate(outs) if o]
    assert on_at and start + 7 <= on_at[0] <= start + 9 and start + 19 <= on_at[-1] <= start + 19 + 9, (start, on_at)
    frown_frames = [k for k, f in enumerate(seq) if "Frown" in f[0]]
    assert all("Frown" in outs[k][1] for k in frown_frames), "the frowns' own binding acted meanwhile"
    assert all("Smile" in outs[k][1] for k in range(start, start + 20)), "the smile's own binding acted"
    assert not any(o for o, _ in play(frames(frowns=False)))           # a step skipped
    assert not any(o for o, _ in play(frames(late=50)))                 # the frowns came too late
    assert not any(o for o, _ in play(frames(last=("Smile", "Rock"))))  # the last step without its wink
    # through the engine, counts from the real counter: two quick kisses, then raised eyebrows = one press; one kiss
    # then eyebrows = nothing
    BROWS = {"browInnerUp": 0.9, "browOuterUpLeft": 0.9, "browOuterUpRight": 0.9}
    def script(kisses):
        def f(n):
            if any(10 + 15 * k <= n < 18 + 15 * k for k in range(kisses)):
                return 0.0, 0.0, {"mouthPucker": 0.9}
            return 0.0, 0.0, BROWS if 55 <= n < 80 else {}
        return f
    for kisses, want in ((2, 1), (1, 0)):
        run(engine([binding("Kiss_x2>Brows_Up", "left_tap")], script(kisses), mode="joystick", virtual=True), 100)
        got = len([f for f, c, d in EVENTS if d and c == 0x110])
        assert got == want, (kisses, got)


def check_combination_flow():
    """Steps flow into each other (e.g. "Mouth_Open+Tilt_Left+Brows_Up>Mouth_Open+Closed_Fist>Kiss"): keeping the
    mouth open from step 1 into step 2 works, and so does opening it again before the eyebrows have let go (the old
    rule waited for the whole first step to be gone at one moment: 0% and 64% in a simulation); a fist misread every
    few frames still counts; a gesture of the next step that was already on before does not count until it starts
    again; with only the shared mouth left open the combination gives up; a first-step gesture let go last stays
    taken until it is gone (its own binding gives no late press), also when the combination gives up."""
    from unhindered.combos import SEQ_S, Combos
    T = "Mouth_Open+Tilt_Left+Brows_Up>Mouth_Open+Closed_Fist>Kiss"

    def play(spans, until, drop=lambda g, k: False):
        """spans: gesture -> [(from, to)] in seconds; every frame's names are both raw and on (enough here: the
        combination counts a gesture seen in most frames of 0.3 s)."""
        c, res = Combos(), []
        for k in range(int(until * 30)):
            t = k / 30
            names = {g for g, iv in spans.items() if any(a <= t < b for a, b in iv) and not drop(g, k)}
            hands = [{"Closed_Fist"}] if "Closed_Fist" in names else []
            res.append((t, names) + c({T}, names, hands, t, frozenset(), frozenset(names)))
        return res

    def fired(res):
        return [t for t, _, out, _ in res if out]
    step1 = {"Tilt_Left": [(0.2, 1.6)], "Brows_Up": [(0.4, 2.0)]}
    fluid = dict(step1, Mouth_Open=[(0.3, 3.4)], Closed_Fist=[(2.2, 3.6)], Kiss=[(3.8, 4.8)])
    assert fired(play(fluid, 5.5)), "mouth kept open into step 2"
    again = dict(step1, Mouth_Open=[(0.3, 1.5), (1.7, 3.4)], Closed_Fist=[(2.2, 3.6)], Kiss=[(3.8, 4.8)])
    assert fired(play(again, 5.5)), "mouth opened again while the eyebrows were still up"
    flicker = lambda g, k: g == "Closed_Fist" and k % 4 == 0
    assert fired(play(fluid, 5.5, flicker)), "a fist misread every 4th frame"
    early = dict(fluid, Closed_Fist=[(0.0, 3.6)])                 # the fist up all along: "and", not "then"
    assert not fired(play(early, 5.5))
    stale = dict(step1, Mouth_Open=[(0.3, 6.0)], Kiss=[(6.5, 7.5)], Closed_Fist=[(5.0, 6.0)])
    res = play(stale, 8.0)                                         # mouth held, no fist for longer than SEQ_S
    assert 2.0 + SEQ_S < 5.0 and not fired(res)
    # a first-step gesture let go last stays taken until it is gone
    late = dict(step1, Brows_Up=[(0.4, 3.0)], Mouth_Open=[(0.3, 1.5)], Kiss=[(3.5, 4.0)])
    res = play(late, 6.0)
    assert all("Brows_Up" in take for t, names, _, take in res if "Brows_Up" in names and t > 0.5), \
        "Brows_Up was given back while still on"
    assert not any("Brows_Up" in take for t, names, _, take in res if t > 3.4)


def check_blink_gate():
    """Blinks are ignored by the eye estimate: a blink score rising 0.15 above that eye's own usual value (people rest
    at different values) closes the gate, and it stays closed 0.3 s after the eye opens; a person resting at 0.35
    is not one long blink; unknown scores change nothing."""
    from unhindered.eyegaze import BlinkGate
    g = BlinkGate()
    got = []
    for k in range(300):                        # 10 s at 30 fps, resting at 0.35 / 0.25, a blink at 5 s for 0.1 s
        t = k / 30
        left = 0.9 if 5.0 <= t < 5.1 else 0.35
        got.append((t, g((left, 0.25), t)))
    closed = [t for t, c in got if c]
    assert closed and abs(closed[0] - 5.0) < 0.04 and 5.35 <= closed[-1] <= 5.45, (closed[:1], closed[-1:])
    assert not any(c for t, c in got if t < 5.0)
    assert not g(None, 20.0)                    # (nothing known: open, as before)


def check_loupe():
    """The loupe that follows the eyes holds still: looking at one word in it moves it by well under a pixel a
    frame (also with the gaze 100 px off); reading along a line it moves on near its side and keeps up (also with
    the gaze 60 px off); looking at the original of what it shows moves nothing; a short glance
    elsewhere does nothing, resting there moves it; a blink (no gaze) moves nothing; it never covers the part it
    shows. A lens whose source simply followed the gaze ran away from the eyes (a chase)."""
    import math
    import random
    from unhindered.loupe import Loupe
    def overlap(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
    for bias, speed in (((0, 0), 0), ((100, -40), 0), ((0, 0), 120), ((-60, 0), 120)):
        rng = random.Random(1)
        L = Loupe((1920, 1080))
        word = [400.0, 500.0]
        L(tuple(word), 0.0)
        moves, last, read = [], None, 0.0
        for k in range(1, 300):
            x, y, w, h = L.window_rect()
            sx, sy = L.src
            assert not overlap(L.window_rect(), L.source_rect())
            disp = (x + w / 2 + (word[0] - sx) * 2, y + h / 2 + (word[1] - sy) * 2)
            if x <= disp[0] <= x + w:
                word[0] += speed / 30
                read += speed / 30
            look = (min(max(disp[0], x + 5), x + w - 5), disp[1])
            gaze = None if k % 40 == 0 else (look[0] + bias[0] + rng.gauss(0, 15), look[1] + bias[1] + rng.gauss(0, 15))
            L(gaze, k / 30)
            if last is not None:
                moves.append(math.dist(L.window_rect()[:2], last))
            last = L.window_rect()[:2]
        if speed:
            assert read >= (0.95 if bias == (0, 0) else 0.75) * speed * 299 / 30, (bias, read)
        else:
            assert sum(moves) / len(moves) < 0.5, (bias, sum(moves) / len(moves))
    L = Loupe((1920, 1080))
    L((400, 500), 0.0)
    start = L.src
    for k in range(1, 6):                       # a glance far away for 0.17 s
        L((1500, 300), k / 30)
    for k in range(6, 20):
        L(None, k / 30)                         # then a blink / lost eyes
    assert math.dist(L.src, start) < 1
    for k in range(20, 60):                     # resting there
        L((1500, 300), k / 30)
    assert math.dist(L.src, (1500, 300)) < 5, L.src
    L = Loupe((1920, 1080))                     # looking at the original (just above the loupe), wobbling
    L((800, 400), 0.0)
    for k in range(1, 90):
        L((800 + 60 * math.sin(k), 400 + 40 * math.cos(k * 1.3)), k / 30)
    assert math.dist(L.src, (800, 400)) < 1, L.src
    went = {}
    for follow in ("calm", "normal", "quick"):  # how quickly it follows: quicker goes elsewhere sooner
        L = Loupe((1920, 1080), follow=follow)
        L((400, 500), 0.0)
        for k in range(1, 60):
            L((1500, 300), k / 30)
            if math.dist(L.src, (1500, 300)) < 50:
                went[follow] = k
                break
    assert went["quick"] < went["normal"] < went["calm"], went
    L = Loupe((1920, 1080), follow="nonsense")  # (an unknown name: calm)
    assert L.follow == "calm"
    L.place((900, 600))                         # moved by the pointer: there at once
    assert L.src == L.goal == (900, 600)


def check_reading_ruler():
    """The reading ruler holds still while the pointer wobbles on one line, moves to a new line and glides there; with
    the eyes it ignores a wobble of a few lines and moves when they rest clearly elsewhere; in
    magnifier style the enlarged strip never covers the line it shows; switched by a binding (request "ruler")."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() or QApplication([])
    assert qt is not None
    from unhindered.ui.ruler import Follow, strip_rects
    f = Follow()
    ys = []
    for k in range(60):                         # wobbling +-6 px on a line, 44 px band
        ys.append(f((900 + (k % 7), 400 + (6 if k % 2 else -6)), k / 60, 44, 1920)[1])
    assert max(ys) - min(ys) < 1, (min(ys), max(ys))
    for k in range(60, 120):                    # the next line, 40 px lower
        y = f((900, 440), k / 60, 44, 1920)[1]
    assert abs(y - 440) < 1, y
    f.exact = True                              # "exactly with the pointer": every small move, at once, sideways too
    assert f((903, 446), 2.1, 44, 1920) == (903, 446) and f((960, 447), 2.12, 44, 1920) == (960, 447)
    import random
    from unhindered.ui.ruler import FollowEyes  # with the eyes: a wobble of a few lines moves nothing, resting
    rng, fe, ys = random.Random(2), FollowEyes(), []     # clearly elsewhere does
    for k in range(90):
        ys.append(fe((900 + rng.gauss(0, 60), 400 + rng.gauss(0, 30)), k / 30, 44, 1920, 1080)[1])
    assert max(ys) - min(ys) < 1, (min(ys), max(ys))
    for k in range(90, 150):
        y = fe((900 + rng.gauss(0, 20), 700 + rng.gauss(0, 10)), k / 30, 44, 1920, 1080)[1]
    assert abs(y - 700) < 30, y
    for mid in ((100, 300), (1800, 1060)):
        src, strip = strip_rects(mid, 44, (0, 0, 1920, 1080))
        assert not (src[1] < strip[1] + strip[3] and strip[1] < src[1] + src[3]), (src, strip)
        assert 0 <= src[0] and src[0] + src[2] <= 1920 and strip[1] >= 0 and strip[1] + strip[3] <= 1080
    from unhindered.ui.ruler import RulerView           # darkening outside: above / below / both; the reading light
    v = RulerView()
    v.resize(1920, 1080)
    v.band = (400, 44)
    v.style, v.shade = "band", "above"
    assert [r.getRect() for r in v.shaded()] == [(0, 0, 1920, 400)]
    v.shade = "below"
    assert [r.getRect() for r in v.shaded()] == [(0, 444, 1920, 636)]
    v.shade = "off"
    assert v.shaded() == []
    v.style = "dim"                                     # (only the rest darker: always both)
    assert len(v.shaded()) == 2
    v.style, v.x, v.light_w = "light", 900, 600         # the light's window is the only part not darkened
    rects = [r.getRect() for r in v.shaded()]
    assert (0, 444, 1920, 636) in rects and (0, 400, 600, 44) in rects and (1200, 400, 720, 44) in rects, rects
    v.grab()                                            # (paints)
    f, xs = Follow(), []                                # the light follows sideways more closely than the band
    for k in range(30):
        xs.append(f((900 + 3 * k, 400), k / 30, 44, 1920, 0.04)[0])
    assert xs[-1] > 950, xs[-1]
    from unhindered.engine import Engine
    assert Engine.REQUESTS["reading_ruler"] == "ruler" and Engine.REQUESTS["eye_loupe"] == "loupe"


def check_theme_contrast():
    """The app's colours meet WCAG 2.2 contrast in every look (dark, high contrast): text >= 4.5 on every background
    (faint text too, in both status palettes), a control's outline >= 3 against the card, text on the accent colour
    >= 4.5; keyboard focus is visible: a focused button and slider look different from unfocused ones; the bundled
    Atkinson Hyperlegible typeface can be switched on and off."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton, QSlider, QVBoxLayout, QWidget
    from PySide6.QtCore import Qt
    qt = QApplication.instance() or QApplication([])
    from unhindered.ui import theme

    def lum(h):
        c = [int(h.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def ratio(a, b):
        la, lb = sorted((lum(a), lum(b)), reverse=True)
        return (la + 0.05) / (lb + 0.05)
    for look, c in theme.LOOKS.items():         # every look: dark, light, high contrast
        backs = (c["BG"], c["PANEL"], c["CARD"])
        texts = [c["TEXT"], c["DIM"], c["FAINT"], c["ACCENT"]] + [x for pal in theme.palettes(look).values() for x in pal]
        low = [(look, t, b, round(ratio(t, b), 2)) for t in texts for b in backs if ratio(t, b) < 4.5]
        assert not low, low
        assert ratio(c["EDGE"], c["CARD"]) >= 3 and ratio(c["EDGE"], c["PANEL"]) >= 3, look
        assert all(ratio(c["ON_STATUS"], x) >= 4.5 for pal in theme.palettes(look).values() for x in pal), look
        assert ratio(c["KNOB"], c["ACCENT"]) >= (1.3 if look == "high contrast" else 2.3), look
        for pal in theme.palettes(look).values():   # (relook() tells the colours apart by their value)
            assert len({*c.values(), *pal}) == len(c) + 3, look
        assert ratio(c["ON_ACCENT"], c["ACCENT"]) >= 4.5 and ratio(c["FOCUS"], c["CARD"]) >= 3, look
    theme.apply(qt, look="high contrast")
    assert theme.BG == "#000000" and "#ffd400" in qt.styleSheet()
    theme.apply(qt)
    assert theme.BG == theme.LOOKS["dark"]["BG"]
    from PySide6.QtWidgets import QComboBox, QStyle
    box = QComboBox()                           # a plain list under the box (not the menu-like popup whose arrows
    box.addItems([str(k) for k in range(30)])   # scroll by themselves while a head pointer rests on them)
    box.ensurePolished()
    assert box.style().styleHint(QStyle.SH_ComboBox_Popup, None, box) == 0 and box.maxVisibleItems() == 20
    system = qt.font().family()                 # the easier-to-read typeface (bundled) and back
    theme.text_settings(qt, 1.0, 0, "atkinson")
    assert qt.font().family() == "Atkinson Hyperlegible", qt.font().family()
    theme.text_settings(qt, 1.0, 0, "system")
    assert qt.font().family() == system
    box = QWidget()
    lay = QVBoxLayout(box)
    a, b, sl = QPushButton("One"), QPushButton("Two"), QSlider(Qt.Horizontal)
    for w in (a, b, sl):
        lay.addWidget(w)
    box.resize(240, 140)
    box.show()
    qt.processEvents()
    b.setFocus()                                # (the first button has the focus when the window opens)
    qt.processEvents()
    before = (a.grab().toImage(), sl.grab().toImage())
    a.setFocus()
    qt.processEvents()
    assert a.hasFocus() and a.grab().toImage() != before[0], "a focused button looks the same"
    sl.setFocus()
    qt.processEvents()
    assert sl.grab().toImage() != before[1], "a focused slider looks the same"
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    sl.setRange(0, 100)                         # hands-free: a click on a slider puts it there (no handle to grab)
    QTest.mouseClick(sl, Qt.LeftButton, Qt.NoModifier, QPoint(int(sl.width() * 0.8), sl.height() // 2))
    assert 70 <= sl.value() <= 90, sl.value()
    box.close()


def check_confusables():
    """Mix-ups (their / there, wordt / word): found with their alternatives and what each means; very common words
    that are nearly always meant (to, hij) are not pointed out; replacing keeps a capital; every group's words are
    unique per language."""
    from unhindered import confusables as c
    found = c.find("Their going to the shop, its to late.", "en")
    assert [f[2] for f in found] == ["Their", "its"], found
    assert {o for o, _ in found[0][4]} == {"there", "they're"}
    assert c.replace("Their going", 0, 5, "they're") == "They're going"
    nl = c.find("Hij word morgen tien en zei komt ook.", "nl")
    assert [f[2] for f in nl] == ["word", "zei"] and nl[0][4][0][0] == "wordt", nl
    for lang, groups in c.GROUPS.items():
        words = [w for g in groups for w, _ in g]
        assert len(words) == len(set(words)), lang
        assert all(len(g) >= 2 and all(m for _, m in g) for g in groups), lang


def check_calibration_hold_still():
    """Hands-free calibration: a step confirms itself after the head moved there and is held still 2 s (not before
    the step has been shown 2.5 s; the first step needs no move); wobbling does not confirm; a step that a confirm
    could not take becomes "as far as I can" after holding still longer; a new step starts over."""
    from unhindered.calibration import HoldStill
    h, got = HoldStill(), []
    for k in range(150):                        # 30 fps: the first step (centre), held still from the start
        t = k / 30
        a = h(("edges", 0, False), t, (0.0, 0.0, 0.0, 0.0), first=True)
        if a:
            got.append((round(t, 2), a))
    assert got and got[0][1] == "confirm" and 2.4 <= got[0][0] <= 2.7, got
    h, got = HoldStill(), []
    for k in range(240):                        # step 2 (left): first still at the start (no move: nothing)
        t = k / 30
        yaw = 0.0 if t < 3 else (-12.0 + 0.3 * ((k % 3) - 1))      # then turned 12 deg and held, a small wobble
        a = h(("edges", 1, False), t, (yaw, 0.0, 0.0, 0.0))
        if a:
            got.append((round(t, 2), a))
    assert got and got[0] == (got[0][0], "confirm") and 4.9 <= got[0][0] <= 5.3, got
    assert len(got) >= 2 and got[1][1] == "skip" and got[1][0] - got[0][0] >= 1.9, got   # (not taken: "as far")
    h, got = HoldStill(), []
    for k in range(240):                        # wobbling more than "still": never
        t = k / 30
        a = h(("edges", 2, False), t, (-12.0 + 2.0 * ((k % 5) - 2), 0.0, 0.0, 0.0))
        if a:
            got.append(a)
    assert not got, got
    assert h.progress(8.0) <= 0.5


def check_auto_start():
    """Full-screen recordings and games that wait for Space (face recordings, minigames, the infrared eye recording)
    start by themselves after a countdown shown at the bottom (hands-free); the countdown goes once started."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QWidget
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import widgets
    from unhindered.ui import badge
    w, started, said = QWidget(), [], []
    w.resize(800, 600)
    real = badge.announce
    badge.announce = lambda widget, words, assertive=False: said.append(words)
    try:
        widgets.auto_start(w, True, lambda: started.append(1))
        widgets.auto_start(w, True, lambda: started.append(1))
    finally:
        badge.announce = real
    assert not started and w._auto_note.isVisibleTo(w) and "Starts by itself in 10 s" in w._auto_note.text()
    assert len(said) == 1 and "Starts by itself in 10 s" in said[0], said        # (a screen reader hears it once)
    w._auto_opened -= widgets.AUTO_START_S
    widgets.auto_start(w, True, lambda: started.append(1))
    assert started == [1] and not w._auto_note.isVisibleTo(w)
    real_s, widgets.AUTO_START_S = widgets.AUTO_START_S, 0.0     # (General page: "never: only with Space")
    try:
        w2, started2 = QWidget(), []
        w2._auto_opened = -1e9
        widgets.auto_start(w2, True, lambda: started2.append(1))
        assert not started2 and getattr(w2, "_auto_note", None) is None
    finally:
        widgets.AUTO_START_S = real_s
    import inspect
    from unhindered.ui import eyerec, facerec, pong
    for mod in (facerec, eyerec, pong):         # each one's timer asks for it
        assert "auto_start(self" in inspect.getsource(mod), mod.__name__


def check_hand_combo_engine():
    """The same through the Engine (hands scripted): rock, then 4 fingers bound to ctrl+alt+right presses it once;
    4 fingers' own binding (left click) does not act meanwhile; 4 fingers later without rock does click."""
    import unhindered.gestures as hg
    from unhindered.keynames import CODES
    script = {}
    class Scripted(hg.Gestures):
        def __init__(self, model, hands=True, *a, **k):
            super().__init__(model, False, *a, **k)
        def __call__(self, frame, now, blendshapes=None, pose=None):
            super().__call__(frame, now, blendshapes, pose)
            names = script.get(N[0], set())
            self.hands = [dict(side=None, gesture=None, score=0.0, count=4 if "Fingers_4" in names else None,
                               shapes=[n for n in names if n != "Fingers_4"], points=None)] if names else []
            return frozenset(self.active) | frozenset(names)
    for n in range(10, 25):
        script[n] = {"Rock"}
    for n in range(30, 50):
        script[n] = {"Fingers_4"}
    for n in range(120, 140):
        script[n] = {"Fingers_4"}
    real, hg.Gestures = hg.Gestures, Scripted
    try:
        run(engine([binding("Rock>Fingers_4", "press_keys", "ctrl+alt+right"), binding("Fingers_4", "left_click")],
                   lambda n: (0.0, 0.0, {}), mode="gestures"), 150)
    finally:
        hg.Gestures = real
    right = [f for f, c, d in EVENTS if c == CODES["right"] and d]
    clicks = [f for f, c, d in EVENTS if c == 0x110 and d]
    assert len(right) == 1 and 30 <= right[0] < 50, right
    assert clicks and all(f >= 120 for f in clicks), clicks


def check_camerapad_two_hands():
    """With two hands in view, the camerapad stays with the hand it follows (the one nearest its last point), even
    when the other hand comes first in the list and moves; an extra camera's picture can be turned (upside down)."""
    from unhindered import camstream
    from unhindered.handpad import HandPad
    pts = lambda x, y: [types.SimpleNamespace(x=x, y=y, z=0.0) for _ in range(21)]
    cfg = {"hand_mode": "relative", "hand_gain": 1.0, **{"hand_zone_" + k: 0.0 for k in ("left", "right", "top", "bottom")}}
    pad, got = HandPad(), []
    for k in range(60):
        other = dict(side="Left", gesture=None, score=0, count=0, shapes=["Pinch"], points=pts(0.2 + 0.01 * k, 0.3))
        hands = [other, dict(side="Right", gesture=None, score=0, count=0, shapes=["Pinch"], points=pts(0.6, 0.6))]
        if k < 3:
            hands = hands[1:]                   # (the still hand first, alone)
        pos, _ = pad(hands, k / 30, 1 / 30, cfg, (1920, 1080), pointer=lambda: (960, 540), triggers={"Pinch"})
        if pos and k > 10:
            got.append(pos)
    spread = np.ptp(np.array(got), 0)
    assert got and max(spread) < 2, spread
    frame = np.arange(12).reshape(3, 4).astype(np.uint8)
    assert (camstream.turn(frame, "flip_vertical") == frame[::-1]).all()
    assert camstream.load({"camera": 0, "cameras": json.dumps([{"camera": 8, "role": "hands",
                                                                 "turn": "flip_vertical"}])})[0]["turn"] == "flip_vertical"


def check_region_draw():
    """Drawing a camera's region: a rectangle dragged on the (mirrored) picture gives the margins of the camera's
    own picture (left on screen = the picture's right); a click changes nothing; margins stay within the maximum;
    without a picture nothing can be drawn."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.widgets import RegionDraw
    pic = [np.zeros((240, 400, 3), np.uint8)]
    got = []
    w = RegionDraw(lambda: pic[0], [0, 0, 0, 0], 0.45, got.append)
    w.resize(400, 240)                          # the picture fills it exactly
    def drag(a, b):
        for kind, pt in ((QMouseEvent.MouseButtonPress, a), (QMouseEvent.MouseMove, b),
                         (QMouseEvent.MouseButtonRelease, b)):
            ev = QMouseEvent(kind, QPointF(*pt), QPointF(*pt), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            {QMouseEvent.MouseButtonPress: w.mousePressEvent, QMouseEvent.MouseMove: w.mouseMoveEvent,
             QMouseEvent.MouseButtonRelease: w.mouseReleaseEvent}[kind](ev)
    drag((40, 24), (240, 192))                  # shown: x 0.1-0.6, y 0.1-0.8
    assert np.allclose(got[-1], [0.4, 0.1, 0.1, 0.2]), got
    drag((100, 100), (102, 101))                # a click: nothing new
    assert len(got) == 1
    drag((0, 0), (20, 12))                      # tiny: margins capped at the maximum
    assert max(got[-1]) <= 0.45 + 1e-9, got[-1]
    w.grab()                                    # paints (with a region)
    pic[0] = None
    n = len(got)
    drag((40, 24), (240, 192))
    assert len(got) == n
    w.grab()                                    # paints the "no picture" text


def check_recording_all_cameras():
    """A training recording also keeps every extra face camera, per frame: its face points, expressions and head
    angles in cam<N>_* columns (NaN while that camera does not see the face), and meta extra_cameras."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.faceviews import FaceView
    from unhindered.ui.facerec import FaceRecording
    lm = [types.SimpleNamespace(x=0.4, y=0.5, z=0.0)] * 478
    bs = [types.SimpleNamespace(category_name="x", score=0.2)] * 52
    pose = types.SimpleNamespace(yaw=10.0, pitch=2.0, roll=0.0, x=0.0, y=0.0, z=50.0)
    sees = [True]
    class ViewTracker:
        landmarks, blendshapes = lm, bs
        def process(self, frame):
            return pose if sees[0] else None
    stream = types.SimpleNamespace(latest=lambda: np.zeros((4, 4, 3), np.uint8))
    view = FaceView(stream, ViewTracker(), "8")
    class Runner:
        engine, frame_hook, cal_confirms = None, None, 0
        multi = types.SimpleNamespace(views=[view])
        def on_target(self): return True
        def set_on(self, on): pass
        def isRunning(self): return True
    runner = Runner()
    w = FaceRecording(runner, ROOT, {}, neutral=True)
    assert w.rec.meta["extra_cameras"] == ["8"]
    main = types.SimpleNamespace(landmarks=lm, blendshapes=bs, matrix=np.eye(4), frame=np.zeros((48, 64, 3), np.uint8),
                                 mouth=0.0)
    eng = types.SimpleNamespace(pose_raw=pose)
    w.start()
    for k in range(4):
        sees[0] = k < 2
        w._frame(eng, main)
    f = w.rec.frames
    assert np.asarray(f["cam8_landmarks"]).shape == (4, 478, 3) and np.asarray(f["cam8_blendshapes"]).shape == (4, 52)
    assert np.asarray(f["cam8_pose"])[0, 0] == 10.0 and np.isnan(np.asarray(f["cam8_pose"])[3]).all()
    w.closed = True                             # (closed without saving: nothing written)
    w.timer.stop()


def check_gaze_zoom():
    """Zoom where you look (the desktop's magnifier steered by the eyes; a fake desktop here): looking near the middle
    moves nothing; looking at something off-centre pans towards it, and as the eyes follow it to the middle the
    view settles (no chasing loop); the view stays on the desktop; the magnifier's settings are put back after."""
    from unhindered import gazezoom
    W, H = 1920, 1080
    assert gazezoom.pan((960, 540), (0.55, 0.45), (W, H), 2.0, 0.1) == (960, 540)          # dead zone
    c = (960.0, 540.0)
    item = (1500.0, 540.0)                      # something on the desktop, right of the view's middle
    for _ in range(300):                        # 10 s at 30 a second: the eyes stay on the item
        gaze_x = 0.5 + (item[0] - c[0]) * 2.0 / W
        c = gazezoom.pan(c, (gaze_x, 0.5), (W, H), 2.0, 1 / 30)
    assert abs(item[0] - c[0]) * 2.0 / W <= gazezoom.DEAD + 0.01, c      # settled with the item near the middle
    c2 = gazezoom.pan(c, (0.5 + (item[0] - c[0]) * 2.0 / W, 0.5), (W, H), 2.0, 1 / 30)
    assert abs(c2[0] - c[0]) < 1                # and stays (less than a pixel a frame)
    for _ in range(100):
        c = gazezoom.pan(c, (1.0, 1.0), (W, H), 2.0, 1 / 30)
    assert c == (W - W / 4, H - H / 4)          # never past the desktop's edge

    class Desktop:
        def __init__(self): self.calls = []
        def start(self, zoom): self.calls.append(("start", zoom)); return True
        def shift(self, x, y): self.calls.append(("shift", round(x), round(y)))
        def stop(self): self.calls.append(("stop",))
    src, d = types.SimpleNamespace(gaze=(0.5, 0.5)), Desktop()
    z = gazezoom.GazeZoom(src, (W, H), 3.0, d)
    assert z.start() and d.calls == [("start", 3.0), ("shift", 960, 540)]
    z.follow(0.0)
    z.follow(0.5)                               # looking at the middle: no new view
    src.gaze = (0.95, 0.5)
    z.follow(1.0)
    assert d.calls[-1][0] == "shift" and d.calls[-1][1] > 960, d.calls
    z.close()
    assert d.calls[-1] == ("stop",)

    class Stuck(Desktop):                       # a desktop whose view cannot be steered (Cinnamon 6's D-Bus error)
        def shift(self, x, y): self.calls.append(("shift",)); return False
    d = Stuck()
    z = gazezoom.GazeZoom(src, (W, H), 2.0, d)
    assert z.start() and z.on                   # (a new magnifier may need a moment)
    z.follow(10.0)
    z.follow(10.0 + gazezoom.STUCK_S / 2)
    assert z.on
    z.follow(10.0 + gazezoom.STUCK_S + 0.1)
    assert not z.on and d.calls[-1] == ("stop",), d.calls      # switched off: never a stuck zoomed screen
    assert gazezoom.PATH.match("/org/gnome/Magnifier/ZoomRegion/zoomer0")
    for bad in ("1", "", "/a//b", "/a/", "/a-b"):     # (an invalid path ends the program inside libdbus)
        assert not gazezoom.PATH.match(bad), bad
    from unhindered import magnifier             # a zoom left on by a crash is put back at the next start
    real_run, real_schemas, ran = magnifier._run, magnifier.schemas, []
    magnifier._run = lambda *a: ran.append(a) or types.SimpleNamespace(stdout="")
    try:
        before = [["apps", "mag"], "false", "1.5", "'proportional'"]
        gazezoom._keep(before)
        assert gazezoom._file().exists()
        assert gazezoom.put_back_left_over() and not gazezoom._file().exists()
        assert ("set", "apps", "screen-magnifier-enabled", "false") in ran, ran
        assert ("set", "mag", "mouse-tracking", "proportional") in ran, ran
        assert not gazezoom.put_back_left_over()           # nothing left: nothing done
    finally:
        magnifier._run, magnifier.schemas = real_run, real_schemas

def check_desktop_choice():
    """The running desktop decides which screen lock and magnifier settings are used, not what is installed (Linux
    Mint's MATE and Xfce editions install Cinnamon's screensaver and settings too)."""
    from unhindered import magnifier, system
    from unhindered.ui import app
    d = system.desktop
    assert d({"XDG_CURRENT_DESKTOP": "X-Cinnamon"}) == "cinnamon" and d({"XDG_CURRENT_DESKTOP": "MATE"}) == "mate"
    assert d({"XDG_CURRENT_DESKTOP": "XFCE"}) == "xfce" and d({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}) == "gnome"
    assert d({}) == ""
    first = lambda desk: [c[0] for c in app.lockers(desk)]
    assert first("cinnamon")[0] == "cinnamon-screensaver-command"
    for desk in ("mate", "xfce", "gnome"):
        assert first(desk)[0] == "xdg-screensaver" and "cinnamon-screensaver-command" not in first(desk), desk
    assert first("")[0] == "cinnamon-screensaver-command"      # (unknown: everything, in the old order)
    real_run, real_which = magnifier._run, magnifier.shutil.which
    both = " ".join(magnifier.SCHEMAS["cinnamon"] + magnifier.SCHEMAS["gnome"])
    magnifier._run = lambda *a: types.SimpleNamespace(stdout=both)
    magnifier.shutil.which = lambda n: "/usr/bin/" + n
    try:
        assert magnifier.schemas("cinnamon") == magnifier.SCHEMAS["cinnamon"]
        assert magnifier.schemas("gnome") == magnifier.schemas("unity") == magnifier.SCHEMAS["gnome"]
        assert magnifier.schemas("mate") is None and magnifier.schemas("xfce") is None
        assert magnifier.schemas("") == magnifier.SCHEMAS["cinnamon"]
    finally:
        magnifier._run, magnifier.shutil.which = real_run, real_which
    sent = []                                   # Xfce: its zoom by the modifier + the wheel through the virtual device

    class Device:
        def button(self, down, code): sent.append(("key", code, down))
        def wheel(self, hi, notches, horizontal=False): sent.append(("wheel", notches))
    real_x, real_sleep = magnifier._xfconf, magnifier.time.sleep
    magnifier._xfconf = lambda prop: {"/general/easy_click": "Alt"}.get(prop, "true")
    magnifier.time.sleep = lambda s: None
    magnifier.shutil.which = lambda n: "/usr/bin/" + n
    try:
        assert magnifier.xfce_notches(2.0) == 8 and magnifier.xfce_notches(1.25) == 2 and magnifier.xfce_notches(9) == 15
        z = magnifier.XfceZoom(Device())
        assert z.usable() and z.toggle(2.0) is True
        assert sent[0] == ("key", 56, True) and sent[-1] == ("key", 56, False) and sent.count(("wheel", 1)) == 8
        del sent[:]
        z.set_zoom(4.0)
        assert sent.count(("wheel", 1)) == 4 and z.notches == 12
        del sent[:]
        assert z.toggle(2.0) is False and sent.count(("wheel", -1)) == magnifier.XFCE_OUT and sent[-1][2] is False
        magnifier._xfconf = lambda prop: "false" if prop == "/general/use_compositing" else "true"
        assert not z.usable() and "compositor" in z.error
    finally:
        magnifier._xfconf, magnifier.time.sleep, magnifier.shutil.which = real_x, real_sleep, real_which


def check_braille():
    """Braille on the screen: the basic table (no liblouis) gives the standard cells with the language's capital sign
    (Dutch dots 4-6, English UEB dot 6), the number sign, and a marked cell for unknown characters; liblouis (when
    installed) translates and contracts; lines wrap at blank cells with the print text under its cell; the view and
    the read-aloud strip paint."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import braille
    cells, pos = braille.basic("Ab 12", "nl")
    assert cells == "\u2828\u2801\u2803\u2800\u283c\u2801\u2803", [hex(ord(c)) for c in cells]
    assert braille.basic("A", "en")[0] == "\u2820\u2801" and braille.basic("€", "en")[0] == braille.UNKNOWN
    assert braille.dots("\u2813") == {1, 2, 5}                 # h
    lines = braille.lines(cells, pos, "Ab 12", 4)
    assert [c for c, _ in lines] == ["\u2828\u2801\u2803\u2800", "\u283c\u2801\u2803"], lines
    assert lines[0][1] == ["", "A", "b", " "] and lines[1][1] == ["", "1", "2"], lines
    if braille.louis() is not None:              # (installed here; the basic table elsewhere)
        out, in_pos, by = braille.translate("The knowledge", "en2")
        assert by and out == "\u2820\u282e\u2800\u2805", out    # contracted: the, knowledge
        assert braille.translate("Hallo", "nl")[0].startswith("\u2828\u2813")
    # the copy in models/braille (the Windows builds): its own small binding gives what the "louis" binding gives
    import glob
    import shutil
    import tempfile
    assert braille.bundled(tempfile.gettempdir()) is None           # (none there: the next way is tried)
    if sys.platform == "win32":
        assert isinstance(braille.louis(), braille.Bundled), "models\\braille missing (get-liblouis-windows.ps1)"
    else:
        libs = sorted(glob.glob("/usr/lib/*/liblouis.so.*"))
        if libs and braille.louis() is not None and os.path.isdir("/usr/share/liblouis/tables"):
            root = tempfile.mkdtemp()
            try:
                shutil.copytree("/usr/share/liblouis/tables", os.path.join(root, "models", "braille", "liblouis", "tables"))
                shutil.copy(libs[0], os.path.join(root, "models", "braille", braille.LIBRARY))
                own, lou = braille.bundled(root), braille.louis()
                for key, (_, tables, _) in braille.TABLES.items():
                    for text in ("Hallo wereld, 12 appels!", "The knowledge of children.", "Café één"):
                        a = own.translate(tables, text, mode=own.dotsIO | own.ucBrl)
                        b = lou.translate(tables, text, mode=lou.dotsIO | lou.ucBrl)
                        assert a[0] == b[0] and list(a[1]) == list(b[1]) and list(a[2]) == list(b[2]), (key, text)
            finally:
                shutil.rmtree(root, ignore_errors=True)
    from unhindered.ui.brailleview import BrailleCells, BrailleStrip
    v = BrailleCells(width=8)
    v.set_text("Hallo Wereld 123", "nl")
    assert len(v.lines) >= 2 and v.minimumHeight() > v._line_h()
    v.resize(400, v.minimumHeight())
    v.grab()
    strip = BrailleStrip(QApplication.primaryScreen(), "en1", 20)
    strip.show_text("Read aloud: this text.")
    assert strip.isVisible() and strip.view.text == "Read aloud: this text."
    strip.grab()
    strip.close()


def check_screen_reader_commands():
    """Screen reader commands by name (screenreader.py): the keys per reader and layout, Num Lock switched off first
    for Orca's number pad keys; an Orca pad saved with the old key names gets the commands; keys and options are shown
    in words, and a pad cell's field stores what is typed or picked."""
    from unhindered import actions, engine, pads, screenreader as sr
    from unhindered.keynames import CODES, nice, parse
    desk, lap = (False, "insert"), (True, "capslock")
    assert sr.presses("say_all", "Orca", desk, False) == [[78]]
    assert sr.presses("say_all", "Orca", desk, True) == [[sr.NUMLOCK], [78]]
    assert sr.presses("say_all", "Orca", lap, True) == [parse("capslock+semicolon")]       # (no number pad)
    assert sr.presses("stop", "Orca", desk, True) == [[29]]
    assert sr.presses("status", "Orca", desk, False) == [parse("insert+numpadenter")] * 2
    assert sr.presses("line", "NVDA", numlock=True) == [parse("insert+up")] and sr.presses("browse", "Orca", desk) == []
    assert set(sr.COMMAND_NAMES) == set(sr.COMMANDS)
    # Narrator (Windows' own): its standard keys with Insert as the Narrator key; the reader in use on Windows
    assert sr.presses("say_all", "Narrator") == [parse("insert+r")] and sr.presses("stop", "Narrator") == [[29]]
    assert sr.presses("status", "Narrator") == [parse("insert+backslash")] and sr.presses("pause", "Narrator") == []
    assert sr.presses("settings", "Narrator") == [parse("super+ctrl+n")]
    assert all(len(v) == 4 for v in sr.COMMANDS.values())
    platform, nvda, images = sr.system.PLATFORM, sr._nvda_program, sr._running_images
    try:
        sr.system.PLATFORM = "windows"
        # (installed NVDA, running) -> the reader in use: a running one first
        for nv, running, want in ((None, set(), "Narrator"), ("nvda.exe", set(), "NVDA"),
                                  ("nvda.exe", {"narrator.exe"}, "Narrator"),
                                  ("nvda.exe", {"narrator.exe", "nvda.exe"}, "NVDA")):
            sr._ASKED[1] = None
            sr._nvda_program = lambda i=nv: i
            sr._running_images = lambda r=running: set(r)
            assert sr.reader() == want and sr.pad_name() == "NVDA", (nv, running, sr.reader())
            assert ("pause" in dict(sr.available())) is (want == "NVDA")
            assert "browse" in dict(sr.available())
        sr._ASKED[1], sr._nvda_program, sr._running_images = None, lambda: None, lambda: set()
        assert sr.reader() == "Narrator" and sr.voice_available() is False and sr.options() is None  # (its own)
    finally:
        sr.system.PLATFORM, sr._nvda_program, sr._running_images = platform, nvda, images
        sr._ASKED[1] = None
    assert pads.offered({"NVDA": pads.BUILTIN["NVDA"], "Orca": pads.BUILTIN["Orca"]}) == (
        ["NVDA"] if sys.platform == "win32" else ["Orca"])
    light = TMP / "input3--numlock"             # (Linux: "::", which Windows does not allow in a name)
    light.mkdir()
    for text, on in (("1\n", True), ("0\n", False)):
        (light / "brightness").write_text(text)
        assert sr.numlock_on(str(TMP / "*--numlock" / "brightness")) is on
    conf = TMP / "orca.conf"
    conf.write_text(json.dumps({"general": {"startingProfile": ["Default", "default"]},
                                "profiles": {"default": {"keyboardLayout": 2, "orcaModifierKeys": ["Caps_Lock"]}}}))
    assert sr.orca_settings(conf) == lap and sr.orca_settings(TMP / "none") == desk
    assert parse("kpplus") == parse("numpadplus") == [78] and nice("insert+kpenter") == "Insert + Number pad Enter"
    assert all(k in CODES for g in __import__("unhindered.keynames").keynames.KEY_GROUPS.values() for k in g)
    old = pads.clean({"name": "Orca", "cols": 1, "rows": 2, "select": ["Fingers_1"], "cells": [
        {"label": "Reading", "options": ["kpplus", "kp8", "kpenter", "insert+kpenter"], "names": ["Say all"] * 4},
        {"label": "Mine", "options": ["a"]}]})
    new = pads._renew(old)["cells"]
    assert new[0]["options"][0] == "do:screen_reader:say_all" and new[1]["options"] == ["a"], new
    assert pads.action("do:screen_reader:line") == ("do", "screen_reader", "line")
    assert engine.Engine.REQUESTS["screen_reader"] == "reader"
    assert pads.describe_option("do:screen_reader:line") == "Read this line" == actions.describe("screen_reader", "line")
    assert pads.describe_option("kpplus") == "Keys: Number pad +" and pads.describe_option("text:hi") == 'Types "hi"'
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLineEdit
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.padspage import OptionField
    from unhindered.ui.widgets import KeyEdit
    f = OptionField("ctrl+c")
    assert f.text() == "ctrl+c" and QLineEdit.text(f) == "Keys: Ctrl + C" and f.isReadOnly()
    for typed, stored in (("a", "a"), ("enter", "enter"), ("hello there", "text:hello there"), ("word:2", "word:2")):
        f.setText("")
        f.insert(typed)
        f.textEdited.emit(typed)
        f._done()
        assert f.text() == stored, (typed, f.text())
    k = KeyEdit("")                             # keys picked by name: Ctrl first, then the key; then another one
    for name, text in (("ctrl", "ctrl"), ("numpadplus", "ctrl+numpadplus"), ("f5", "f5")):
        k._picked(name)
        assert k.edit.text() == text, k.edit.text()
    k._key_menu()
    assert len(k.list.menu().actions()) == 7


def check_screen_reader_pads():
    """The built-in NVDA and Orca pads: every option is a key press the virtual keyboard can send (Insert held with
    the second key; the number pad for Orca) or closes the pad; and on Windows every code has a scan code."""
    from unhindered import pads
    from unhindered.platforms import windows
    for name in ("NVDA", "Orca"):
        pad = pads.BUILTIN[name]
        for cell in pad["cells"]:
            for o in cell["options"]:
                a = pads.action(o)
                assert a is not None and a[0] in ("type", "close", "do"), (name, o, a)
                if a[0] == "do":
                    from unhindered.screenreader import presses
                    a = ("type", presses(a[2], name, (False, "insert"), True))
                    assert a[1] or o.endswith(":start"), (name, o)
                for press in a[1] if a[0] == "type" else []:
                    for code in press:
                        assert code < 89 or code in windows.EXTENDED, (name, o, code)
    assert pads.action("insert+down") == ("type", [[110, 108]])
    assert pads.action("kpplus") == ("type", [[78]]) and pads.action("insert+kpenter") == ("type", [[110, 96]])
    assert pads.action("ctrl") == ("type", [[29]])          # NVDA: Control alone stops speech
    for name in ("NVDA", "Orca"):                           # a readable name per option (shown, not the keys)
        for cell in pads.BUILTIN[name]["cells"]:
            assert len(cell["names"]) == len(cell["options"]) and all(cell["names"]), (name, cell)
    assert pads.clean(pads.BUILTIN["NVDA"])["cells"][0]["names"][0] == "Say all"
    assert "names" not in pads.BUILTIN["Keyboard"]["cells"][0]
    # the overlay lists them one per line; a click on an option finds that option
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui.padview import PadOverlay
    view = pads.PadState(pads.BUILTIN["NVDA"], 0.0).view(0.0)
    o = PadOverlay()
    o.show_view(view)
    assert o.cell_h > 96 and view["cells"][0][3][0] == "Say all"
    for i, cell in enumerate(view["cells"]):
        for k in range(len(cell[3])):
            c = o.option_box(i, k).center()
            assert o.option_at(c.x(), c.y()) == (i, k), (i, k)
    assert o.option_at(2, 2) is None
    o.grab()                                                # (draws without errors)
    o.close()
    # a click reaches the engine and is done at the next frame like a gesture's: "say all"
    EVENTS.clear()
    e = engine([], lambda n: (0.0, 0.0, {}), smoothing_off=True)
    e._open_pad("NVDA", 0.0)
    assert e.pad is not None
    e.pad_click(0, 0)
    e.pad_click(4, 1)                                       # and a plain key: the arrow down
    run(e, 5)
    assert list(e.requests) == [("reader", "say_all")], e.requests      # (the window presses the reader's keys)
    assert [c for _, c, d in EVENTS if d] == [108], EVENTS


def check_badge_announcements():
    """The badge's messages also go to screen readers: a running status once per change (a changing sound-level bar
    after it is not a change), an outcome every time it is shown (the same note twice is said twice), without the
    symbols in front; problems interrupt (assertive). The cursor watcher never asks this program's own fields (it
    would wait for itself: the app froze for seconds)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QAccessible
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import badge, theme
    sent = []
    real = QAccessible.updateAccessibility
    QAccessible.updateAccessibility = staticmethod(lambda e: sent.append((e.message(), e.politeness()))
                                                   if isinstance(e.object(), badge.Badge) else None)
    # (only the badge's: a window left by an earlier check may still announce, late on Windows)
    warm, also = badge.WARM_UP, []
    badge.WARM_UP = True                        # (as on Windows: a window's first notification is a warm-up)
    badge.ALSO = lambda message, problem: also.append((message, problem))      # (Narrator's notifications: outcomes)
    try:
        b = badge.Badge()
        b.say("● Listening… do it again to stop   ▮▮▯▯", theme.BAD)
        b.say("● Listening… do it again to stop   ▮▮▮▯", theme.BAD)
        b.say("✓ Wrote: hello", theme.OK, lasting=True)
        b.say("Could not dictate: no microphone", theme.BAD, lasting=True)
        b.say("Could not dictate: no microphone", theme.BAD, lasting=True)
        import time
        end = time.monotonic() + badge.WARM_MS / 1000 + 0.4
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.02)
    finally:
        QAccessible.updateAccessibility = real
        badge.WARM_UP, badge.ALSO = warm, None
    polite, assertive = QAccessible.AnnouncementPoliteness.Polite, QAccessible.AnnouncementPoliteness.Assertive
    assert sent == [("", polite), ("Wrote: hello", polite), ("Could not dictate: no microphone", assertive),
                    ("Could not dictate: no microphone", assertive), ("Listening… do it again to stop", polite)], sent
    assert also == [("Wrote: hello", False), ("Could not dictate: no microphone", True)] * 1 + [
        ("Could not dictate: no microphone", True)], also
    from unhindered.caret import AtspiCaret as CaretWatcher
    w = CaretWatcher()
    w.pids = {":1.7": os.getpid(), ":1.9": os.getpid() + 1}
    msg = types.SimpleNamespace(arguments=lambda: ["focused", 1, 0, None], service=lambda: ":1.7",
                                path=lambda: "/org/a11y/atspi/accessible/5")
    w._state(msg)
    assert w.focus is None and w.text_at_caret() is None
    msg.service = lambda: ":1.9"
    w._state(msg)
    assert w.focus == (":1.9", "/org/a11y/atspi/accessible/5")


def check_camera_users():
    """A camera that cannot be opened: the programs holding it are named (Linux: their open files in /proc;
    a fake /proc here), our own process left out; nothing found = the old hint."""
    from unhindered import system
    proc = Path(tempfile.mkdtemp())
    for pid, name, target in ((4321, "cheese", "/dev/video4"), (4322, "firefox", "/dev/video0"),
                              (os.getpid(), "us", "/dev/video4"), (4323, "python", "/dev/video8")):
        (proc / str(pid) / "fd").mkdir(parents=True)
        (proc / str(pid) / "comm").write_text(name + "\n")
        (proc / str(pid) / "cmdline").write_text("python\0-m\0unhindered\0" if pid == 4323 else name)
        os.symlink(target, proc / str(pid) / "fd" / "7")
    real = system.PLATFORM
    system.PLATFORM = "linux"
    try:
        assert system.camera_users(4, proc=str(proc)) == [(4321, "cheese")]
        assert system.camera_users(8, proc=str(proc)) == [(4323, "Unhindered")]     # (another copy of the app)
        assert system.camera_users(2, proc=str(proc)) == []
    finally:
        system.PLATFORM = real
    shutil.rmtree(proc)
    assert system.camera_busy_text(99).startswith(" (")
    # Windows: the camera-use registry entries (faked): a start without a stop = in use now (not our own Python)
    entries = [("C:#Program Files#Zoom#bin#Zoom.exe", 133800000000000000, 0),
               ("C:#Windows#explorer.exe", 133800000000000000, 133800000100000000),
               ("Microsoft.WindowsCamera_8wekyb3d8bbwe", 133800000000000000, 0),
               ("C:#Users#me#AppData#Local#Programs#Python#Python312#python.exe", 133800000000000000, 0)]
    assert system.windows_camera_users(entries) == [(0, "Zoom"), (0, "Microsoft.WindowsCamera")]


def check_performance_preset():
    """The Computer setting: old = a small picture at 15 frames a second (frames that come sooner are dropped
    without running the face model, also when the camera ignores the asked rate), best = 1280x720; sending to
    meeting programs keeps its own size."""
    import unhindered.tracker as ht
    from unhindered import virtualcam
    assert virtualcam.camera_size({"performance": "old"}) == (424, 240) and virtualcam.camera_fps({"performance": "old"}) == 15
    assert virtualcam.camera_size({}) == virtualcam.SIZE_NORMAL and virtualcam.camera_fps({}) == 30
    assert virtualcam.camera_size({"performance": "best"}) == (1280, 720)
    assert virtualcam.camera_size({"performance": "old", "virtual_camera": "on"}) == virtualcam.SIZE_SENDING

    class Cap:                                  # a camera at 30 frames a second, whatever was asked
        def read(self):
            time.sleep(1 / 30)
            return True, np.zeros((24, 32, 3), np.uint8)
    for fps, low, high in ((15, 12, 17), (30, 24, 31)):
        t = ht.Tracker.__new__(ht.Tracker)
        t.cap, t.fps, t.last_read, t.dark_frames = Cap(), fps, 0.0, 0
        t.light_off = lambda f: False
        n, end = 0, time.monotonic() + 1.0
        t.process = lambda f: None
        while time.monotonic() < end:
            t.read()
            n += 1
        assert low <= n <= high, (fps, n)


def check_face_model_not_running():
    """A processor the face model cannot run on (MediaPipe without AVX ended the program in older versions): the
    model is tried once in a child process and the answer kept per processor and MediaPipe version; without it the
    tracker passes pictures on without a face, the engine starts no hand recogniser, and a key binding still acts
    (keys, switches, sounds and markers keep working)."""
    from unhindered import benchmark as b, tracker as ht
    import numpy as np
    tried = []
    real = b.measure
    kept = Path(os.environ["XDG_CONFIG_HOME"]) / "unhindered" / "face-model-check.json"
    try:
        kept.unlink(missing_ok=True)            # another failure (a refused lock) says nothing: not kept, goes on
        b.measure = lambda parts=None, timeout=0: tried.append(parts) or {"face": {"error": "ended (exit 1)"}}
        assert b.face_model_runs() is True and not kept.exists()
        b.measure = lambda parts=None, timeout=0: tried.append(parts) or {"face": {"error": "ended (exit -4)",
                                                                                  "illegal": True}}
        assert b.face_model_runs() is False and b.face_model_runs() is False and len(tried) == 2   # kept
        cmd = b._command
        b._command = lambda name: [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGILL)"]
        b.measure = real
        if sys.platform != "win32":             # a real illegal-instruction ending is recognised
            assert b.measure(parts=["face"])["face"].get("illegal") is True
        b._command = cmd
    finally:
        b.measure = real
    t = ht.Tracker(None, capture=False, face_model=False)
    frame = np.zeros((48, 64, 3), np.uint8)
    assert t.process(frame) is None and t.frame is frame and t.landmarks is None and t.mouth == 0.0
    t.cap = type("Cap", (), {"read": lambda self: (True, frame), "release": lambda self: None})()
    assert t.read() is None and t.frame is frame    # (reading from a camera: the same state as with the model)
    t.close()
    import unhindered.gestures as hg
    made = []
    real_g = hg.Gestures.__init__

    def spy(self, *a, **k):
        made.append(k.get("hands", a[1] if len(a) > 1 else None))
        real_g(self, *a, **k)
    hg.Gestures.__init__ = spy
    try:
        F13 = 183
        e = engine([binding("Key:f13", "left_tap"), binding("Open_Palm", "left_tap")], lambda n: (0.0, 0.0, {}),
                   mode="joystick", virtual=True)
        e.no_models = True
        e.force_hands = True                    # (the setup wizard's own hand look does not bring them back)
        e.keys = FakeKeys(lambda n: {F13} if 10 <= n < 20 else set())
        run(e, 40)
    finally:
        hg.Gestures.__init__ = real_g
    assert len([f for f, c, d in EVENTS if d and c == 0x110]) == 1         # the pedal clicked
    assert not any(made), made                                             # no hand recogniser


def check_help_pages():
    """Every page in the menu has a help page in English and Dutch (unhindered/help), with its picture; every link
    and picture in them exists; the help window shows the page asked for and its picture fits the window."""
    import re
    from unhindered import helppages
    from unhindered.ui import app as ua
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    pages = [n for _, names in ua.MENU for n in names if n != "Help"]
    for lang in ("en", "nl"):
        for page in pages + [None]:
            p = helppages.path(page, lang)
            assert p is not None and p.parent.name == lang, (page, lang)
            text = p.read_text(encoding="utf-8")
            for target in re.findall(r'(?:href|src)="([^"#]+)', text):
                assert (p.parent / target).resolve().exists(), (p.name, target)
            if page:
                pic = "../shots/%s/dark/%s.png" % (lang, helppages.file_name(page))
                assert pic in text, (lang, page)
                assert (p.parent / pic.replace("/dark/", "/light/")).resolve().exists(), (lang, page)
    assert helppages.file_name("Face & mouth") == "face-mouth"
    from unhindered import bindings, i18n             # (a name the app gives a binding itself: in the app's language)
    i18n.load("nl")
    try:
        assert bindings.title(bindings.on_off_binding("end")) == "Aan/uit-toets"
        assert bindings.title({"name": "Mijn klik", "trigger": "Kiss"}) == "Mijn klik"
    finally:
        i18n.load("en")
    from unhindered.ui import helpview
    v = helpview.HelpPage()
    assert v.text.source().toLocalFile().endswith("en/index.html")     # (the overview first)
    v.show_page("Bindings")
    v.resize(700, 600)
    v.show()
    QApplication.processEvents()
    assert v.text.source().toLocalFile().endswith("en/bindings.html"), v.text.source()
    url = v.text.source().resolved(helpview.QUrl("../shots/en/dark/bindings.png"))
    img = v.text.loadResource(helpview.QTextDocument.ImageResource, url)
    assert 0 < img.width() <= v.text.viewport().width(), (img.width(), v.text.viewport().width())
    from unhindered.ui import theme                   # (the light look shows the light pictures)
    look = theme.LOOK
    try:
        theme.LOOK = "light"
        assert helpview.look_picture(url.toLocalFile()).endswith("/light/bindings.png")
        theme.LOOK = "high contrast"
        assert helpview.look_picture(url.toLocalFile()).endswith("/dark/bindings.png")
    finally:
        theme.LOOK = look
    bar = v.text.verticalScrollBar()                  # (a small resize keeps the place; a big one keeps it roughly)
    bar.setValue(bar.maximum() // 2)
    here = bar.value()
    v.resize(710, 600)
    QApplication.processEvents()
    assert not v.text._refit.isActive() and bar.value() == here
    v.resize(900, 600)
    QApplication.processEvents()
    v.text._refit.timeout.emit()
    for _ in range(5):
        QApplication.processEvents()
    assert abs(bar.value() / bar.maximum() - 0.5) < 0.1, (bar.value(), bar.maximum())
    v.close()


def check_write_to_us():
    """Charity page: a mail link opens a small window (the address to copy, the mail program, Gmail, Outlook.com)
    instead of only the mail link, which does nothing without a mail program. Nothing is really opened here."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from unhindered import launch
    from unhindered.ui import supportpage
    opened, real = [], launch.run
    launch.run = lambda command: opened.append(command)
    try:
        d = supportpage.MailChoice(None, supportpage.LINKS["feedback"])
        names = [n for n, _ in d.urls]
        assert names == ["Open my mail program", "Write in Gmail", "Write in Outlook.com"], names
        for _, link in d.urls:
            d._go(link)
        assert opened[0] == "xdg-open '%s'" % supportpage.LINKS["feedback"], opened
        assert "to=nolimits%40unhindered.tech" in opened[1] and "su=unhindered%20feedback" in opened[1], opened[1]
        assert "subject=unhindered%20feedback" in opened[2], opened[2]
        assert all(o.startswith("xdg-open 'https://") for o in opened[1:]), opened     # (quoted: & in the address)
    finally:
        launch.run = real
    if launch.PLATFORM == "linux":                  # the opener's unit lets the browser it starts live on
        import subprocess as sp
        got, popen, which = [], sp.Popen, launch.shutil.which
        sp.Popen = lambda argv, **kw: got.append(argv)
        launch.shutil.which = lambda name: "/usr/bin/" + name
        try:
            assert REAL_OUTSIDE(["xdg-open", "https://unhindered.tech"]) is None
        finally:
            sp.Popen, launch.shutil.which = popen, which
        assert got and "KillMode=process" in got[0] and got[0][-2:] == ["xdg-open", "https://unhindered.tech"], got


def check_cpu_avx():
    """AVX told from /proc/cpuinfo's flags on Linux (faked here), Windows' processor features; an unknown answer is
    None. (Without AVX the face model is tried apart first: check_face_model_not_running.)"""
    from unhindered import system
    d = Path(tempfile.mkdtemp())
    (d / "with").write_text("processor\t: 0\nflags\t\t: fpu sse2 avx avx2\n")
    (d / "without").write_text("processor\t: 0\nflags\t\t: fpu sse2 sse4_2\n")
    real = system.PLATFORM
    system.PLATFORM = "linux"
    try:
        assert system.cpu_has_avx(str(d / "with")) is True and system.cpu_has_avx(str(d / "without")) is False
        assert system.cpu_has_avx(str(d / "missing")) is None
    finally:
        system.PLATFORM = real
    shutil.rmtree(d)
    assert system.cpu_has_avx() in (True, False, None)


def check_scroll_directions():
    """Scroll left/right (keys "horizontal", "" = vertical, or "both"): a kiss held with the head turned
    5 deg right and 3 deg up scrolls right only (horizontal), up only (vertical, the default ""), or both; an open hand
    swiped to the right (follow) scrolls left (the page moves with the hand), and nothing up/down."""
    import unhindered.gestures as hg
    def head(n):
        on = 20 <= n < 100
        return (5.0 if n >= 40 else 0.0), (3.0 if n >= 40 else 0.0), {"mouthPucker": 0.9} if on else {}
    got = {}
    for way in ("horizontal", "", "both"):
        WHEELS.clear()
        run(engine([binding("Kiss", "scroll", way)], head, mode="gestures"), 110)
        got[way] = (sum(h for _, h, side in WHEELS if side), sum(h for _, h, side in WHEELS if not side))
    assert got["horizontal"][0] > 0 and got["horizontal"][1] == 0, got
    assert got[""][0] == 0 and got[""][1] > 0, got
    assert got["both"][0] > 0 and got["both"][1] > 0, got
    pts = lambda x: [types.SimpleNamespace(x=x, y=0.5, z=0.0) for _ in range(21)]
    class Scripted(hg.Gestures):
        def __init__(self, model, hands=True, *a, **k):
            super().__init__(model, False, *a, **k)
        def __call__(self, frame, now, blendshapes=None, pose=None):
            super().__call__(frame, now, blendshapes, pose)
            n = N[0]
            if not 20 <= n < 60:
                self.hands = []
                return frozenset(self.active)
            x = 0.7 - min(max(n - 30, 0), 6) / 6 * 0.3             # image x 0.7 -> 0.4 in 0.2 s = to your right
            self.hands = [dict(side=None, gesture="Open_Palm", score=0.9, count=5, shapes=[], points=pts(x))]
            return frozenset(self.active) | {"Open_Palm"}
    WHEELS.clear()
    real, hg.Gestures = hg.Gestures, Scripted
    try:
        run(engine([binding("Open_Palm", "scroll", "horizontal")], lambda n: (0.0, 0.0, {}), mode="gestures"), 70)
    finally:
        hg.Gestures = real
    side, up = sum(h for _, h, sd in WHEELS if sd), sum(h for _, h, sd in WHEELS if not sd)
    assert side < 0 and up == 0, (side, up)


def check_letgo_level():
    """The release dot (a separate let-go level per expression): a smile at 0.9 that sags to 0.4 (a
    smile at an angle) lets go with the default release (0.8 x 0.6 = 0.48), stays held with letgo_Smile 0.5 (0.30)."""
    def script(n):
        v = 0.9 if 20 <= n < 50 else 0.4 if 50 <= n < 90 else 0.0
        return 0.0, 0.0, {"mouthSmileLeft": v, "mouthSmileRight": v}
    held = {}
    for share in (0.8, 0.5):
        seen = []
        run(engine([binding("Smile", "left_click")], script, mode="gestures", thr_Smile=0.6, letgo_Smile=share), 100,
            lambda n, e: seen.append("Smile" in e.gest.seen if e.gest else False))
        held[share] = sum(seen[55:88])
    assert held[0.8] == 0 and held[0.5] == 33, held


def check_teeth():
    """Showing the upper teeth (both sides of the upper lip lifted) is a face gesture: a binding on it clicks; a right
    wink, which lifts that side of the lip too, wins over it (default rule); profiles from before get that rule."""
    def script(n):
        lip = 0.5 if 20 <= n < 50 or 70 <= n < 100 else 0.0
        wink = 0.9 if 70 <= n < 100 else 0.0
        return 0.0, 0.0, {"mouthUpperUpLeft": lip, "mouthUpperUpRight": lip, "eyeBlinkRight": wink}
    seen = []
    from unhindered.gesturenames import DEFAULT_RULES
    run(engine([binding("Teeth", "left_click")], script, mode="gestures", face_rules=list(DEFAULT_RULES)), 110,
        lambda n, e: seen.append("Teeth" in e.gest.seen if e.gest else False))
    assert sum(seen[25:48]) == 23 and not any(seen[75:98]), seen
    import tomllib
    cfg = config.load_config()
    config.save_config(cfg)
    path = config.profile_path(cfg["profile"])
    raw = tomllib.loads(path.read_text())
    text = path.read_text().replace('version = %d' % raw["version"], "version = 4").replace(
        ', "Wink_Right>Teeth"', "")
    assert "Wink_Right>Teeth" not in text and "version = 4" in text, text     # (an old profile)
    path.write_text(text)
    assert "Wink_Right>Teeth" in config.load_config()["face_rules"]


def check_brow_lip_and_eye_gestures():
    """One eyebrow, the lower lip up, the lips in and the eyes far to a side are gestures (MediaPipe's own readings):
    each acts alone, both eyebrows up are never "one eyebrow", and the frown that shows while the eyes come back up
    from far down is not a frown (nor one that began meanwhile and goes on); a frown before it, or a new one after,
    is. Profiles from before get the rules."""
    from unhindered.gesturenames import DEFAULT_RULES, NEW_RULES
    from unhindered.bindings import is_trigger

    def on_frames(gesture, script, frames=90):
        assert is_trigger(gesture) and is_trigger(gesture + "_x2"), gesture
        seen = []
        real, FRAME_S[0] = FRAME_S[0], 0.0      # (on a clock of its own: nothing is waited for)
        try:
            e = engine([binding(gesture, "left_click")], script, mode="gestures", face_rules=list(DEFAULT_RULES))
            start = time.monotonic()
            e.clock = lambda: start + N[0] / 30
            e.t_prev = e.clock()
            run(e, frames, lambda n, e: seen.append(gesture in e.gest.seen if e.gest else False))
        finally:
            FRAME_S[0] = real
        return seen
    for g, shape in {"Brow_Left_Up": {"browOuterUpLeft": 0.15}, "Brow_Right_Up": {"browOuterUpRight": 0.15},
                     "Lip_Up": {"mouthShrugLower": 0.5}, "Lips_In": {"mouthRollLower": 0.3, "mouthRollUpper": 0.3},
                     "Look_Left": {"eyeLookOutLeft": 0.9, "eyeLookInRight": 0.9},
                     "Look_Right": {"eyeLookInLeft": 0.9, "eyeLookOutRight": 0.9},
                     "Look_Up": {"eyeLookUpLeft": 0.3, "eyeLookUpRight": 0.3},
                     "Look_Down": {"eyeLookDownLeft": 0.9, "eyeLookDownRight": 0.9}}.items():
        seen = on_frames(g, lambda n, shape=shape: (0.0, 0.0, shape if 20 <= n < 50 else {}))
        assert all(seen[24:48]) and not any(seen[:18]) and not any(seen[54:]), (g, seen)
    both = {"browOuterUpLeft": 0.7, "browOuterUpRight": 0.45, "browInnerUp": 0.0}       # (as recorded: uneven)
    assert not any(on_frames("Brow_Left_Up", lambda n: (0.0, 0.0, both if n >= 20 else {})))
    down, frown = {"eyeLookDownLeft": 0.9, "eyeLookDownRight": 0.9}, {"browDownLeft": 0.9, "browDownRight": 0.9}

    def eyes(n):
        """Eyes down 20-50 with the brows lowered from 40 on, up again: the brows stay low until 65; a real frown at
        80; frowning from 110, the eyes down at 120-135: that frown goes on after it."""
        b = {}
        if 20 <= n < 50 or 120 <= n < 135:
            b.update(down)
        if 40 <= n < 65 or 80 <= n < 95 or 110 <= n < 150:
            b.update(frown)
        return 0.0, 0.0, b
    seen = on_frames("Frown", eyes, 155)
    assert not any(seen[20:78]) and all(seen[84:94]) and all(seen[113:119]) and all(seen[138:148]), seen
    for g, side in {"Look_Left": {"eyeLookOutLeft": 0.9, "eyeLookInRight": 0.9},      # far to any side: no frown
                    "Look_Right": {"eyeLookInLeft": 0.9, "eyeLookOutRight": 0.9},
                    "Look_Up": {"eyeLookUpLeft": 0.3, "eyeLookUpRight": 0.3}}.items():
        seen = on_frames("Frown", lambda n, side=side: (0.0, 0.0, dict(side if 20 <= n < 50 else {},
                                                                      **(frown if 30 <= n < 60 else {}))))
        assert not any(seen), (g, seen)
    import tomllib
    config.save_config(dict(config.load_config(), face_rules=list(config.PROFILE["face_rules"])))
    path = config.profile_path(config.load_config()["profile"])
    raw = tomllib.loads(path.read_text())
    whole = path.read_text()
    text = whole.replace("version = %d" % raw["version"], "version = 6")    # a version 6 profile gets the three new
    for r in ("Look_Left>Frown", "Look_Up>Frown"):                          # ones, but keeps a rule of its own
        text = text.replace(', "%s"' % r, "")
    path.write_text(text.replace("Look_Right>Frown", "Frown~Look_Right"))
    rules = config.load_config()["face_rules"]
    assert {"Look_Left>Frown", "Look_Up>Frown", "Frown~Look_Right"} <= set(rules) and "Look_Right>Frown" not in rules
    text = whole.replace("version = %d" % raw["version"], "version = 5")
    for r in NEW_RULES:
        text = text.replace(', "%s"' % r, "")
    assert "Look_Down>Frown" not in text
    path.write_text(text)
    assert set(NEW_RULES) <= set(config.load_config()["face_rules"])


def check_scroll_follow():
    """Scrolling follows the hand by distance, not speed (slow moves used to do nothing, then jump): the same 0.1
    image-height move up scrolls the same amount slow (2 s) and fast (0.15 s), ~2.5 notches, and a still hand with
    tremor (0.002) scrolls nothing."""
    import random
    import unhindered.gestures as hg
    random.seed(3)
    def trial(dur, move=0.1):
        frames, cache = int(dur * 30), {}
        class Scripted(hg.Gestures):
            def __init__(self, model, hands=True, *a, **k):
                super().__init__(model, False, *a, **k)
            def __call__(self, frame, now, blendshapes=None, pose=None):
                super().__call__(frame, now, blendshapes, pose)
                n = N[0]
                if n not in cache:              # a new hand result every other frame, like the hand process
                    k = min(max(n - 30, 0), frames) / frames
                    y = 0.6 - move * k + random.gauss(0, 0.002)
                    cache[n] = cache[n + 1] = [types.SimpleNamespace(x=0.5, y=y, z=0.0) for _ in range(21)]
                self.hands = [dict(side=None, gesture="Open_Palm", score=0.9, count=5, shapes=[], points=cache[n])]
                return frozenset(self.active) | {"Open_Palm"}
        WHEELS.clear()
        real, hg.Gestures = hg.Gestures, Scripted
        try:
            run(engine([binding("Open_Palm", "scroll")], lambda n: (0.0, 0.0, {}), mode="gestures", scroll_speed=1.0,
                       scroll_reverse=False, scroll_style="follow"), 30 + frames + 30)
        finally:
            hg.Gestures = real
        return sum(h for _, h, sd in WHEELS if not sd) / 120
    slow, fast, still = trial(2.0), trial(0.15), trial(2.0, 0.0)
    assert -2.9 < slow < -2.1 and -2.9 < fast < -2.1, (slow, fast)
    assert abs(still) < 0.1, still               # (0.06 notch in 2 s: a fifth of a line)


def check_abilities():
    """Features from abilities: untested = everything on; both hands "no" = hand gestures off (and
    then no hand recogniser in the engine even with a hand binding); sounds "no" = the Voice page hidden;
    "partly" keeps a feature on; a manual override wins either way; face expressions off = no binding a face
    expression triggers acts (the open-mouth click still does); with the head pointer off too, the face is not tracked
    at all. Every other feature that is off takes its actions away (the head pointer: the head moves nothing; pads,
    visual aids, reading support: their actions, also from pad cells, and dwell), and an open pad closes."""
    from unhindered import abilities as ab
    cfg = dict(config.load_config(), abilities="", features="")
    assert all(ab.enabled(cfg, f) for f in ab.FEATURES) and not ab.hidden_pages(cfg)
    cfg["abilities"] = ab.dump({"left_hand": "no", "right_hand": "no", "sounds": "partly"})
    assert not ab.enabled(cfg, "hands") and ab.enabled(cfg, "voice")
    cfg["abilities"] = ab.dump({"left_hand": "no", "right_hand": "no", "sounds": "no"})
    assert not ab.enabled(cfg, "voice") and "Voice" in ab.hidden_pages(cfg)
    cfg["features"] = ab.dump({"voice": "on", "minigames": "off"})
    assert ab.enabled(cfg, "voice") and "Minigames" in ab.hidden_pages(cfg) and "Voice" not in ab.hidden_pages(cfg)
    e = engine([binding("Open_Palm", "scroll")], lambda n: (0.0, 0.0, {}), mode="gestures",
               abilities=ab.dump({"left_hand": "no", "right_hand": "no"}))
    recs = []
    run(e, 10, lambda n, e: recs.append(e.gest.rec if e.gest is not None else None))
    assert all(r is None for r in recs), "the hand recogniser ran with the hand feature off"
    from unhindered.bindings import uses_face            # face expressions off: no expression acts, the mouth click does
    assert uses_face("Kiss") and uses_face("Brows_Up_x2") and uses_face("Kiss@1.5") and uses_face("Rock>Kiss")
    assert not uses_face("Mouth_Open") and not uses_face("Right_Pinch_x2") and not uses_face("Say:click")

    def taps(features):
        kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 40 else {})     # noqa: E731
        run(engine([binding("Kiss", "left_tap")], kiss, mode="joystick", virtual=True, features=features), 60)
        return [f for f, c, d in EVENTS if d and c == 0x110]
    assert len(taps("")) == 1
    assert taps(ab.dump({"face": "off"})) == [], "a kiss acted with face expressions off"
    e = engine([binding("Kiss", "left_tap"), binding("Mouth_Open", "right_click")], lambda n: (0.0, 0.0, {}),
               features=ab.dump({"face": "off"}))
    assert [b["trigger"] for b in e.bindings()] == ["Mouth_Open"], e.bindings()
    # the head pointer and face expressions both off: no face tracking at all (the face model does not run), also
    # inside the marker / more-cameras wrappers; one of them on: tracked again; never while calibrating or recording
    from unhindered import marker as mk
    from unhindered import tracker as trk

    class Face(FakeTracker):
        face_off = False

        def read(self):
            return None if self.face_off else super().read()
    cfg_off = ab.dump({"face": "off", "head_pointer": "off"})
    assert not ab.face_tracking(dict(cfg, features=cfg_off)) and ab.face_tracking(dict(cfg, features=""))
    e = engine([], lambda n: (0.0, 0.0, {}), features=cfg_off)
    face = Face(lambda n: (0.0, 0.0, {}))
    e.tracker = mk.MarkerTracker(face, "face")
    run(e, 5)
    assert face.face_off and e.live()["face_off"] and not e.live()["face"]
    e.busy = True                               # (calibrating / a recording: the face is needed)
    run(e, 2)
    assert not face.face_off
    e.busy = False
    e.configure(dict(e.cfg, features=ab.dump({"face": "off"})), e.cal)
    run(e, 3)
    assert not face.face_off and e.live()["face"]
    # every other feature that is off takes its actions and triggers away (bindings, pad cells, macro steps)
    bs = [binding("Kiss", "move_pointer"), binding("Pinch", "move_pointer"), binding("Smile", "pad", "Keyboard"),
          binding("Dwell", "left_tap"), binding("Frown", "magnifier"), binding("Tilt_Left", "reading_ruler"),
          binding("Tilt_Right", "read_aloud"), binding("Mouth_Open", "dictate"), binding("Brows_Up", "left_tap")]
    kept = lambda feats: [(b["trigger"], b["action"]) for b in engine(bs, lambda n: (0.0, 0.0, {}),   # noqa: E731
                                                                      features=ab.dump(feats)).bindings()]
    assert len(kept({})) == len(bs)
    assert ("Kiss", "move_pointer") not in kept({"head_pointer": "off"}) and \
        ("Pinch", "move_pointer") in kept({"head_pointer": "off"})          # (a hand still moves the pointer)
    assert ("Smile", "pad") not in kept({"pads": "off"})
    assert {("Dwell", "left_tap"), ("Frown", "magnifier"), ("Tilt_Left", "reading_ruler")} & \
        set(kept({"accessibility": "off"})) == set()
    assert {("Tilt_Right", "read_aloud"), ("Mouth_Open", "dictate")} & set(kept({"reading": "off"})) == set()
    assert ("Brows_Up", "left_tap") in kept({"pads": "off", "accessibility": "off", "reading": "off",
                                            "head_pointer": "off"})
    e = engine([binding("Smile", "left_tap")], lambda n: (0.0, 0.0, {}), features=ab.dump({"pads": "off"}))
    run(e, 1)
    e.do_once("pad", "Keyboard", 0.0)           # (a pad cell / macro step: nothing either)
    assert e.pad is None
    e.configure(dict(e.cfg, features=""), e.cal)
    run(e, 1)
    e.do_once("pad", "Keyboard", 0.0)
    assert e.pad is not None
    e.configure(dict(e.cfg, features=ab.dump({"pads": "off"})), e.cal)
    run(e, 1)
    assert e.pad is None                        # (switched off while open: it closes)
    moved = []                                  # the head pointer off: the head does not move the pointer
    for feats in ("", ab.dump({"head_pointer": "off"})):
        e = engine([], lambda n: (min(n, 20) * 0.5, 0.0, {}), mode="direct", features=feats)
        run(e, 25)
        moved.append(e.mouse.last is not None or any(e.mouse.out_v))
    assert moved == [True, False], moved
    t = trk.Tracker.__new__(trk.Tracker)        # the real tracker's part: only the picture passes, no face model
    t.face_off, t.landmarks, t.mouth = True, "old", 0.7
    frame = np.zeros((48, 64, 3), np.uint8)
    assert t.process(frame) is None and t.frame is frame and t.landmarks is None and t.mouth == 0.0


def check_wizard_result():
    """The setup wizard's summary: 15 s of slow head movement (+-15 deg sideways, +-8 up/down,
    around yaw 3 / pitch 2) and no calibration yet -> head abilities yes and a rough calibration centred in the middle
    of the range moved; YES/NO given as sounds count as "can make sounds"; both hands seen -> look for 2."""
    import math
    from unhindered.ui import features as F
    found = {"head": [(t / 30, 3 + 15 * math.sin(t / 30 * 0.9), 2 + 8 * math.sin(t / 30 * 0.6))
                      for t in range(450)], "seen": {"Brows_Up"}, "sides": {"Left", "Right"}, "sound": False}
    me = types.SimpleNamespace(found=found, yes=("sound", None), no=("gesture", "Shake"))
    me._ranges = lambda: F.Wizard._ranges(me)
    old = config.CALIBRATION.read_text() if config.CALIBRATION.exists() else None
    config.CALIBRATION.unlink(missing_ok=True)
    try:
        res, hands, cal = F.Wizard._result(me)
    finally:
        if old is not None:
            config.CALIBRATION.write_text(old)
    assert res["head_turn"] == res["head_nod"] == "yes" and res["brows"] == "yes" and res["sounds"] == "yes", res
    assert res["left_hand"] == res["right_hand"] == "yes" and hands == 2, (res, hands)
    assert cal and abs(cal["centre_yaw"] - 3) < 2.5 and abs(cal["centre_pitch"] - 2) < 2.5, cal
    assert -14 < cal["left"] < -8 and 8 < cal["right"] < 14 and 4 < cal["up"] < 8 and -8 < cal["down"] < -4, cal


def check_hand_process_restart():
    """The hand process dies (MediaPipe once failed inside it after 13.6 min and its EOFError stopped the whole
    tracker): no exception, no hands meanwhile, a new process after 2 s that gives results again."""
    needs_lock()
    import unhindered.gestures as hg
    g = hg.Gestures(ROOT / "models" / "gesture_recognizer.task", hands=True, worker=True)
    frame = np.zeros((480, 640, 3), np.uint8)
    def feed(sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            g(frame, time.monotonic(), None, None)
            time.sleep(1 / 30)
    try:
        feed(2.0)
        first = g.worker
        first.proc.kill()                       # (SIGKILL on Linux, TerminateProcess on Windows)
        feed(1.0)
        assert first.dead is not None and g.hands == [], "the dead hand process was not noticed"
        feed(2.5)
        assert g.worker is not first and g.worker.dead is None, "no new hand process"
        r0 = g.worker.results
        feed(1.5)
        assert g.worker.results > r0, "the new hand process gives no results"
    finally:
        g.close()


def check_hand_count_switch():
    """Another number of hands to look for (profiles with hand_count 1 and 2): the same hand process goes on (before,
    each profile switch started it again: seconds without hands), answering again within a second, also after
    switching back; the engine keeps its Gestures."""
    needs_lock()
    import unhindered.gestures as hg
    g = hg.Gestures(ROOT / "models" / "gesture_recognizer.task", hands=True, worker=True, num_hands=1)
    frame = np.zeros((480, 640, 3), np.uint8)

    def feed(sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            g(frame, time.monotonic(), None, None)
            time.sleep(1 / 30)

    def answers_within(sec):
        r0, t0 = g.worker.results, time.monotonic()
        while g.worker.results == r0 and time.monotonic() - t0 < sec:
            feed(0.05)
        return time.monotonic() - t0
    try:
        feed(1.5)
        proc = g.worker.proc
        for n in (2, 1, 2):
            assert g.set_num_hands(n) and g.worker.num_hands == n
            took = answers_within(4.0)
            # (0.1-0.5 s here; 1.9 s on 2 cores without AVX: a new recogniser in the same process. The same process
            # is the real guard below: a new one per switch took seconds more)
            assert took < 2.5, "no answer %.2f s after switching to %d hands" % (took, n)
            assert g.worker.proc is proc and proc.poll() is None, "the hand process was started again"
    finally:
        g.close()
    e = engine([binding("Victory", "left_tap")], lambda n: (0.0, 0.0, {}), mode="joystick", hand_count=1)
    try:
        for n in range(1, 6):
            N[0] = n
            e.step()
        gest, proc = e.gest, e.gest.worker.proc
        e.configure(dict(e.cfg, hand_count=2), e.cal)            # another profile: two hands
        for n in range(6, 11):
            N[0] = n
            e.step()
        assert e.gest is gest and gest.worker.proc is proc and gest.num_hands == 2, "the engine started over"
    finally:
        e.close()


def check_ir_dark_frames():
    """Infrared cameras that switch their light off every other frame (Logitech BRIO: measured on a recording, lit
    and black frames alternate): the black frame is skipped, so it never counts as "face lost"; a camera that only
    sends black frames still gives "no face" (not a hang)."""
    from unhindered import tracker as ht
    lit = np.full((340, 340, 3), 60, np.uint8)
    black = np.zeros((340, 340, 3), np.uint8)
    assert ht.is_dark(black) and not ht.is_dark(lit) and not ht.is_dark(np.full((480, 640, 3), 8, np.uint8))

    class Cap:
        def __init__(self, frames):
            self.frames = list(frames)

        def read(self):
            return (True, self.frames.pop(0)) if self.frames else (False, None)

    class Landmarker:
        def __init__(self):
            self.seen = []

        def detect_for_video(self, image, ms):
            self.seen.append(float(image.numpy_view().mean()))
            return types.SimpleNamespace(facial_transformation_matrixes=[], face_landmarks=[], face_blendshapes=[])
    t = ht.Tracker.__new__(ht.Tracker)
    t.cap, t.landmarker, t.t0, t.last_ms, t.dark_frames = Cap([black, lit] * 3), Landmarker(), time.monotonic(), -1, 0
    t.light_off = ht.LightOff()
    t.fps, t.last_read = 30, 0.0
    for _ in range(3):
        t.read()
    assert t.landmarker.seen == [60.0] * 3 and t.dark_frames == 3, (t.landmarker.seen, t.dark_frames)
    t.cap = Cap([black, lit, black, black, lit, black, black, black, lit])   # two dark in a row: both skipped
    for _ in range(3):
        t.read()
    assert t.landmarker.seen[-3:] == [60.0] * 3 and t.dark_frames == 9, (t.landmarker.seen, t.dark_frames)
    t.cap = Cap([black] * 6)
    assert t.read() is None and t.landmarker.seen[-1] == 0.0         # only black: passed on as no face (no hang)
    # a dim room (lit frames ~11 of 255): a light-off frame at 3.3 is still found
    dim_lit, grey_off = np.full((340, 340, 3), 11, np.uint8), np.full((340, 340, 3), 3.3, np.uint8)
    off = ht.LightOff()
    assert [off(f) for f in (dim_lit, dim_lit, grey_off, dim_lit)] == [False, False, True, False]
    # daylight: the light-off frames are dim, not black (20 against lit 60): skipped too; a room that really got
    # darker (dim frames only) is accepted after a few
    dim = np.full((340, 340, 3), 20, np.uint8)
    off = ht.LightOff()
    assert [off(f) for f in (lit, dim, lit, dim, lit)] == [False, True, False, True, False]
    assert [off(dim) for _ in range(5)] == [True, True, True, False, False]


def check_openni_camera():
    """Depth cameras without a /dev/video (ASUS Xtion, through OpenNI2): found in sysfs by their USB ids (nothing
    opened), listed as a colour and an infrared camera with numbers from 1000 that count as one device; the video mode
    nearest to the wish; 16-bit infrared scaled to an 8-bit picture; without the library a clear reason (and the
    camera list still shows it). The real camera was measured by hand (~30 frames a second, colour and infrared)."""
    if not sys.platform.startswith("linux"):
        raise Skip("Linux only (sysfs; OpenNI2 is not built for Windows)")
    from unhindered import openni, system
    root = Path(tempfile.mkdtemp())
    for name, vid, pid, bus, dev in (("1-2.2", "1d27", "0601", 1, 30), ("1-3", "046d", "085e", 1, 5)):
        d = root / name
        d.mkdir()
        for k, v in (("idVendor", vid), ("idProduct", pid), ("busnum", bus), ("devnum", dev)):
            (d / k).write_text("%s\n" % v)
    found = openni.devices(str(root))
    assert found == [("1-2.2", "0601", "1d27/0601@1/30")], found
    cams = openni.cameras(found)
    assert [i for i, _ in cams] == [1000, 1001] and "infrared" in cams[1][1] and "Xtion" in cams[0][1], cams
    assert openni.ours(1001) and not openni.ours(6) and not openni.ours(None)
    old = openni.devices
    openni.devices = lambda root=None: found
    try:
        assert system.camera_device(1000) == system.camera_device(1001) == "usb:1-2.2"
        from unhindered import camstream
        assert camstream.same_device([{"camera": 1001}], 1000) == {1001: 1000}
        assert system.camera_name(1001) == "depth camera 1001"
    finally:
        openni.devices = old
    modes = [(200, 320, 240, 30), (200, 640, 480, 30), (200, 640, 480, 15), (203, 640, 480, 30), (200, 1280, 1024, 30)]
    assert openni.pick_mode(modes, 200, 640, 480, 30) == (200, 640, 480, 30)
    assert openni.pick_mode(modes, 200, 1280, 720, 30) == (200, 640, 480, 30)       # (bigger: too slow on USB 2)
    assert openni.pick_mode(modes, 203, 320, 240, 60) == (203, 640, 480, 30)
    assert openni.pick_mode(modes, 202, 640, 480, 30) is None
    cap = openni.Capture.__new__(openni.Capture)
    cap.level = None
    ir = (np.arange(240 * 320, dtype=np.uint16).reshape(240, 320) % 900)
    pic = cap.to_8bit(ir)
    assert pic.shape == (240, 320, 3) and pic.dtype == np.uint8 and pic.max() == 255 and pic.min() == 0
    old = openni.library
    openni.library = lambda: None
    try:
        cap = openni.Capture(1000)
        assert not cap.isOpened() and cap.error == openni.INSTALL and cap.read() == (False, None)
        try:
            system.open_camera(1000)
            raise AssertionError("opened without the library")
        except RuntimeError as e:
            assert "libopenni2-0" in str(e), e
    finally:
        openni.library = old
    # a camera that stopped answering (unplugged, or stuck): opening and closing never return inside OpenNI2; the
    # tracker gets its thread back within the waits (else it stays frozen: no "camera lost", no reopening)
    import threading
    hang = threading.Event()

    class Lib:
        opens = 0

        def oniDeviceOpen(self, uri, dev):
            Lib.opens += 1
            hang.wait(30)
            return 0

        def oniDeviceGetSensorInfo(self, dev, sensor):
            return None

        def oniDeviceClose(self, dev):
            hang.wait(30)

        def oniStreamStop(self, s):
            pass

        def oniStreamDestroy(self, s):
            pass

        def oniGetExtendedError(self):
            return b""
    olds = openni.devices, openni.quiet_microphone, openni.Capture.OPEN_WAIT_S, openni.Capture.CLOSE_WAIT_S
    openni.devices = lambda root=None: found
    openni.quiet_microphone = lambda path: []
    openni.Capture.OPEN_WAIT_S = openni.Capture.CLOSE_WAIT_S = 0.3
    try:
        t = time.monotonic()
        cap = openni.Capture(1000, lib=Lib())
        assert not cap.isOpened() and "does not answer" in cap.error and time.monotonic() - t < 2, cap.error
        cap.dev = object()                      # (an open one whose close hangs)
        t = time.monotonic()
        cap.release()
        assert time.monotonic() - t < 2 and cap.dev is None and openni._closing
        opens = Lib.opens                       # opened again while that close still hangs: refused, not run
        cap = openni.Capture(1000, lib=Lib())   # alongside it (that overlap crashed the program)
        assert Lib.opens == opens and "does not answer" in cap.error, cap.error
        hang.set()                              # the close finishes: the next open goes ahead
        cap = openni.Capture(1000, lib=Lib())
        assert Lib.opens == opens + 1 and not openni._closing and "no colour" in cap.error, cap.error
    finally:
        hang.set()
        openni.devices, openni.quiet_microphone, openni.Capture.OPEN_WAIT_S, openni.Capture.CLOSE_WAIT_S = olds
    # its microphone: the sound driver detached from its audio interfaces only (a fake sysfs; the ioctl fails on a
    # plain file, so nothing is reported detached, but the right interfaces are tried)
    usb = Path(tempfile.mkdtemp())
    (usb / "1-4").mkdir()
    (usb / "1-4" / "busnum").write_text("1\n")
    (usb / "1-4" / "devnum").write_text("34\n")
    for n, cls in ((0, "ff"), (1, "01"), (2, "01")):
        d = usb / ("1-4:1.%d" % n)
        d.mkdir()
        (d / "bInterfaceClass").write_text(cls + "\n")
        (d / "bInterfaceNumber").write_text("%02x\n" % n)
        (d / "driver").mkdir()
    (usb / "dev" / "001").mkdir(parents=True)
    (usb / "dev" / "001" / "034").write_text("")
    assert openni.quiet_microphone("1-4", root=str(usb), dev=str(usb / "dev")) == []
    assert openni.quiet_microphone("1-9", root=str(usb), dev=str(usb / "dev")) == []


def check_camera_list():
    """The camera choice lists the devices that give pictures, by name, an infrared one marked: not a camera's data
    channels and not Unhindered's own virtual camera (devices faked: a colour + infrared camera with a data channel
    each, the virtual camera)."""
    from unhindered import system
    if system.PLATFORM != "linux":
        raise Skip("Linux device list")
    import fcntl
    import struct
    tmp = Path(tempfile.mkdtemp())
    devs = {0: ("Unhindered camera", True, b"YU12"), 3: ("Logitech BRIO", True, b"YUYV"), 4: ("Logitech BRIO", False, b""),
            5: ("Logitech BRIO", True, b"GREY"), 6: ("Logitech BRIO", False, b"")}
    for i, (name, _, _) in devs.items():
        (tmp / ("video%d" % i)).mkdir()
        (tmp / ("video%d" % i) / "name").write_text(name + "\n")
    real_open, real_close, real_ioctl = os.open, os.close, fcntl.ioctl
    opened = {}

    def fake_open(path, flags):
        fd = 1000 + len(opened)
        opened[fd] = int(str(path).rsplit("video", 1)[1])
        return fd

    def fake_ioctl(fd, req, buf):
        _, capture, fourcc = devs[opened[fd]]
        if req == system.VIDIOC_QUERYCAP:
            struct.pack_into("<I", buf, 88, 0x1 if capture else 0x00800000)     # (META_CAPTURE)
        elif req == system.VIDIOC_ENUM_FMT:
            buf[44:48] = fourcc
        return 0
    os.open, os.close, fcntl.ioctl = fake_open, lambda fd: None, fake_ioctl
    try:
        got = system.cameras(str(tmp), "/dev")
    finally:
        os.open, os.close, fcntl.ioctl = real_open, real_close, real_ioctl
        shutil.rmtree(tmp)
    assert got == [(3, "Logitech BRIO (/dev/video3)"), (5, "Logitech BRIO — infrared (/dev/video5)")], got


def check_eye_recording():
    """The infrared eye recording (research): both eyes found by their light reflections in a synthetic infrared
    picture (no face tracker needed: the face may be covered), per frame two 40x40 eye crops centred on the
    reflections and the dot's place; saved apart from the recordings (eye-tests/), with nothing else of the picture."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import eyes
    from unhindered.system import data_dir
    from unhindered.ui.eyerec import EyeRecording
    frame = np.full((340, 340, 3), 40, np.uint8)
    for x in (140, 187):                        # the two reflections, 47 px apart (as measured on a BRIO)
        frame[169:172, x - 1:x + 2] = 250
    frame[10:30, 10:30] = 255                   # a lamp: too big for a reflection
    grey = frame[:, :, 0]
    pair = eyes.eye_pair(grey)
    assert pair and abs(pair[0][0] - 140) < 0.5 and abs(pair[1][0] - 187) < 0.5 and abs(pair[0][1] - 170) < 0.5, pair

    class Runner:
        engine, cal_confirms, frame_hook = None, 0, None

        def on_target(self):
            return True

        def set_on(self, on):
            pass

        def isRunning(self):
            return True
    tracker = types.SimpleNamespace(frame=frame, landmarks=None)
    w = EyeRecording(Runner())
    w._frame(None, tracker)                     # before Space: nothing
    w.start()
    for _ in range(5):
        w._frame(None, tracker)
    w.t0 -= 100
    w.i = len(w.plan) - 1
    before = set((data_dir() / "eye-tests").glob("*")) if (data_dir() / "eye-tests").exists() else set()
    w._tick()                                   # the last place is over: saved
    new = sorted(set((data_dir() / "eye-tests").glob("*")) - before)
    assert len(new) == 1, new
    with np.load(new[0] / "eyes.npz") as z:
        crops, rows = z["crops"], z["rows"]
    meta = json.loads((new[0] / "meta.json").read_text())
    assert crops.shape == (5, 2, 40, 40) and rows.shape[0] == 5 and meta["complete"], (crops.shape, meta)
    assert crops[0, 0, 20, 20] == 250 and crops[0, 0, 0, 0] == 40        # centred on the reflection
    assert sorted(p.name for p in new[0].iterdir()) == ["eyes-preview.png", "eyes.npz", "meta.json"]


def check_eye_click_learning():
    """The eye calibration improving from clicks in use: a click = the eyes were on the pointer. A shift is learned
    from a few clicks (a third of it from one), shift, stretch and tilt from clicks spread over the screen; clicks
    far from the estimate (looking elsewhere), without a recent estimate, or where the eyes themselves put the
    pointer teach nothing; one odd click barely bends it. Kept with the calibration and forgotten on request; in the
    app the overlay learns from left clicks only while the setting is on."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import eyegaze
    from unhindered.ui import eyelive, pointer

    def teach(learner, est, target, t0):
        for k in range(10):                     # estimates over the last 0.5 s, then the click
            learner.see(t0 + k * 0.05, est)
        return learner.click(t0 + 0.5, target)
    off = np.array([0.06, -0.04])
    c = eyegaze.ClickLearner()
    assert teach(c, np.array([0.5, 0.5]) + off, (0.5, 0.5), 0.0)
    assert np.allclose(c([0.5, 0.5]) - [0.5, 0.5], -off / 3), c([0.5, 0.5])     # one click: a third of the way
    rng = np.random.default_rng(3)
    for i, t in enumerate(rng.uniform(0.1, 0.9, (11, 2))):
        assert teach(c, t + off, t, 10.0 * (i + 1))
    assert np.abs(c(np.array([0.3, 0.7]) + off) - [0.3, 0.7]).max() < 0.01, c(np.array([0.3, 0.7]) + off)
    assert not teach(c, np.array([0.2, 0.2]), (0.7, 0.6), 200.0)              # looking elsewhere: left out
    assert not c.click(300.0, (0.5, 0.5))                                       # no recent estimate
    c.see(400.0, np.array([0.5, 0.5]))
    assert not c.click(401.5, (0.5, 0.5))                                       # (too long before the click)
    assert not teach(c, np.array([0.5, 0.5]), (1.2, 0.5), 500.0)              # (not on the screen)
    # squeezed towards the middle (as the estimate tends to be): stretch learned from spread clicks
    c = eyegaze.ClickLearner()
    squeeze = lambda t: 0.5 + 0.85 * (np.asarray(t) - 0.5)                      # noqa: E731
    for i, t in enumerate(rng.uniform(0.1, 0.9, (16, 2))):
        assert teach(c, squeeze(t), t, 10.0 * i)
    assert np.abs(c(squeeze((0.15, 0.85))) - [0.15, 0.85]).max() < 0.02, c(squeeze((0.15, 0.85)))
    before = c(squeeze((0.8, 0.2)))
    assert teach(c, squeeze((0.5, 0.5)) + [0.15, 0.0], (0.5, 0.5), 1000.0)     # one odd click (within NEAR)
    assert np.abs(c(squeeze((0.8, 0.2))) - before).max() < 0.03
    # kept with the calibration; forgotten on request (the calibration stays)
    path = Path(tempfile.mkdtemp()) / "eye_model_x.npz"
    model = eyegaze.GazeModel().fit(rng.normal(size=(40, 5)), rng.uniform(size=(40, 2)))
    eyegaze.save_models(path, {None: {"both": model}}, {None: 1.0}, (), 0, None, c.pairs)
    models, _, info = eyegaze.load_models(path, 0)
    assert eyegaze.saved_clicks(path) == len(c.pairs) and len(info["clicks"]) == len(c.pairs)
    assert np.allclose(eyegaze.ClickLearner(info["clicks"])((0.4, 0.4)), c((0.4, 0.4)))
    eyegaze.forget_clicks(path)
    assert eyegaze.saved_clicks(path) == 0 and eyegaze.load_models(path, 0)[0][None]["both"].ready

    # the overlay in the app: left clicks (a fake button and pointer) while the eyes are followed
    class Runner:
        engine, snapshot, cal_confirms, frame_hook, show_gestures = None, None, 0, None, False

        def on_target(self):
            return True

        def set_on(self, v):
            pass

        def isRunning(self):
            return True
    runner = Runner()
    w = eyelive.EyeLive(runner)
    w.models, w.correction, w.clicks = {None: {"both": model}}, None, eyegaze.ClickLearner()
    w.steady = eyegaze.Stabiliser("off", "off")
    w.latest, w.phase = {}, "overlay"
    runner.frame_hook = w._frame
    looked = np.array([0.5, 0.5]) + off
    geo = w.screen().geometry()
    at = QPoint(geo.x() + geo.width() // 2, geo.y() + geo.height() // 2)
    button = [False]
    w.left_down = lambda: button[0]
    old = eyegaze.predict_modes, pointer.pos
    eyegaze.predict_modes, pointer.pos = (lambda models, s: (looked.copy(), "both")), (lambda: at)
    try:
        def click(times=1):
            for _ in range(times):
                for _ in range(12):
                    w._tick()
                    time.sleep(0.02)
                button[0] = True
                w._tick()
                button[0] = False
                w._tick()
        click()
        assert len(w.clicks.pairs) == 1 and np.allclose(w.gaze - 0.5, off * 2 / 3, atol=1e-6), w.gaze
        assert eyegaze.saved_clicks(eyegaze.model_path(w.method)) == 1
        w.lens = types.SimpleNamespace(eyes_put=(at.x(), at.y()))    # the eyes put the pointer there: nothing
        click()
        w.lens = None
        w.store = types.SimpleNamespace(get=lambda k: False if k == "eye_learn_clicks" else None)
        click()                                                         # switched off: nothing, no correction
        assert len(w.clicks.pairs) == 1 and np.allclose(w.gaze, looked, atol=1e-6), w.gaze
        w.store = None
        button[0] = True                                                # held down already: not a new press
        w.left_was = True
        click()
        assert len(w.clicks.pairs) == 1
        click()
        assert len(w.clicks.pairs) == 2
    finally:
        eyegaze.predict_modes, pointer.pos = old
        w.store = None
        w.end()


def check_fixation_filter():
    """The live eye estimate's steadying: on one spot with noise it moves far less than the raw estimate; a jump to
    another spot is followed after two agreeing frames (not smeared over a quarter second); one stray frame is not
    followed."""
    from unhindered.eyegaze import FixationFilter
    rng = np.random.default_rng(3)
    f, t = FixationFilter(), 0.0
    raw, out = [], []
    for _ in range(30):
        t += 1 / 20
        p = np.array([0.3, 0.4]) + rng.normal(0, 0.02, 2)
        raw.append(p)
        out.append(f(p, t, 0.56))
    move = lambda a: np.median(np.hypot(*np.diff(np.array(a), axis=0).T))      # noqa: E731
    assert move(out[5:]) < 0.4 * move(raw[5:]), (move(out[5:]), move(raw[5:]))
    from unhindered.eyegaze import Stabiliser
    moves = {}
    for hold, smooth in (("off", "off"), ("light", "off"), ("light", "light"), ("steady", "strong")):
        st, tt = Stabiliser(hold, smooth), 0.0
        out2 = []
        for p_ in raw:
            tt += 1 / 20
            out2.append(st(p_, tt, 0.56))
        moves[(hold, smooth)] = move(out2[10:])
    assert moves[("off", "off")] == move(raw[10:])          # (off: as is)
    assert moves[("steady", "strong")] < moves[("light", "light")] < moves[("light", "off")] < moves[("off", "off")], moves
    stray = f(np.array([0.9, 0.9]), t + 0.05, 0.56)                              # one stray frame: held
    assert np.hypot(*(stray - [0.3, 0.4])) < 0.05, stray
    t += 0.05
    for k in range(2):
        t += 0.05
        got = f(np.array([0.8, 0.2]), t, 0.56)
    assert np.hypot(*(got - [0.8, 0.2])) < 0.03, got                            # followed after two frames


def check_eye_live():
    """Live eye tracking (research): synthetic infrared eyes (the dark iris shifts with where they look relative to
    the head, the head turning moves both eyes in the picture). The model with the head's numbers follows a turned
    head, the eye pictures alone do not. The staged calibration (head still, then moving) ends live, with every place
    rated; a click adds a point there and goes live again; output off meanwhile and back after; hands-free it starts
    by itself and says how it went."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from PySide6.QtGui import QColor
    from unhindered import eyegaze, eyes
    from unhindered.ui import eyelive, theme
    yy, xx = np.mgrid[:340, :340]

    def frame_for(gx, gy, head=0.0, eyes_shown=(140, 187), skin=False):
        """looking at (gx, gy) with the head turned by `head` (share of the screen it points to the right)"""
        f = np.full((340, 340, 3), 90, np.uint8)
        if skin:                                # raised eyebrows: a wide bright forehead (as bright as a reflection)
            f[60:150, 80:260] = 250
        shift = head * 40                       # the head turning moves both eyes in the picture
        for cx in eyes_shown:
            ix = cx + shift + (gx - 0.5 - head) * 6     # the eyes turn less when the head already points there
            iy = 170 + (gy - 0.5) * 4
            f[np.hypot(xx - ix, yy - iy) < 5] = 30
            f[169:172, int(cx + shift) - 1:int(cx + shift) + 2] = 250
        return f

    def sample(gx, gy, head):
        g = frame_for(gx, gy, head)[:, :, 0]
        pair = eyes.eye_pair(g)
        crops = np.stack([eyes.crop(g, pair[0]), eyes.crop(g, pair[1])])
        return eyegaze.features(crops), eyegaze.head_features(pair, (head * 20, 0.0, 0.0))
    rng = np.random.default_rng(1)
    train = [(gx, gy, h) for gx, gy in eyelive.PLACES for h in rng.uniform(-0.15, 0.15, 6)]
    S = [sample(*t) for t in train]
    Y = [t[:2] for t in train]
    both = eyegaze.GazeModel().fit([np.r_[f, hd] for f, hd in S], Y)
    eyes_only = eyegaze.GazeModel().fit([f for f, _ in S], Y)
    f, hd = sample(0.4, 0.6, 0.12)              # a new point, the head turned
    e_both = np.hypot(*(both.predict(np.r_[f, hd]) - (0.4, 0.6)))
    e_eyes = np.hypot(*(eyes_only.predict(f) - (0.4, 0.6)))
    assert e_both < 0.05 and e_eyes > 2 * e_both, (e_both, e_eyes)

    class Runner:
        engine, snapshot, cal_confirms, frame_hook, show_gestures = None, None, 0, None, False

        def __init__(self):
            self.on = [True]

        def on_target(self):
            return self.on[-1]

        def set_on(self, v):
            self.on.append(v)

        def isRunning(self):
            return True
    runner = Runner()
    runner.engine = types.SimpleNamespace(raw_head=(1.0, -2.0, 0.0, 0.5, 0.0))
    w = eyelive.EyeLive(runner)
    w.steady = eyegaze.Stabiliser("light", "off")   # (smoothing: check_fixation_filter)
    assert runner.show_gestures
    w.calibrate()
    stages = [x[0] for x in w.plan]
    assert stages.count("still") == 14 and {"small", "big", "brows", "frown"} <= set(stages)
    assert stages.count("pause") == len(eyelive.STAGES) and stages[0] == "pause"      # each step announced first
    assert {x[3] for x in w.plan if x[0] == "brows"} == {"brows"}

    def run_plan():
        for i, (stage, place, _, _) in enumerate(list(w.plan)):
            w.i, w.t0 = i, time.monotonic() - 1.0                 # (settled at this place)
            if stage == "pause":                                  # announced, a countdown: nothing learned
                n0 = len(w.samples)
                w._frame(None, types.SimpleNamespace(frame=frame_for(0.5, 0.5)))
                assert len(w.samples) == n0, "learned during a pause"
            else:
                x, y = place
                for h in ((0.0,) * 6 if stage in ("still", "brows", "frown") else rng.uniform(-0.12, 0.12, 6)):
                    w._frame(None, types.SimpleNamespace(frame=frame_for(x, y, h)))
                assert w.gaze is None or stage == "extra", "a moving ring while calibrating"
            w.t0 -= 100
            w._tick()                                             # next place
    run_plan()
    assert w.phase == "live" and len(w.errors) >= 13, (w.phase, len(w.errors))
    assert set(w.models[None]) == {"both", "right", "left"}, w.models.keys()
    # kept: the calibration is saved (numbers only) and a new test starts live with it, predicting the same
    saved = eyegaze.load_models(eyegaze.model_path("reflection"))
    assert saved is not None and set(saved[0][None]) == {"both", "right", "left"}
    x = eyegaze.sample_x(w.latest or w.samples[-1], "both")
    assert np.allclose(saved[0][None]["both"].predict(x), w.models[None]["both"].predict(x))
    again = eyelive.EyeLive(Runner())
    assert again.phase == "live" and again.saved_info is not None
    again.end()
    # hands-free (from the Magnifier page): starts by itself after the countdown (also with a calibration kept), and
    # says how it went, then closes itself
    first, w = w, eyelive.EyeLive(Runner(), auto=True)
    w.steady = eyegaze.Stabiliser("light", "off")
    assert w.phase == "intro"
    w._tick()
    assert w.phase == "intro"                   # (not yet)
    w.opened -= w.AUTO_START_S + 1
    w._tick()
    assert w.phase == "calibrate", w.phase
    run_plan()
    w._tick()
    assert w.phase == "live" and w.result is not None and w.result[1], (w.phase, w.result)
    w.end()
    w = first
    # per physical camera: saved with camera 8 as the main one; now camera 4 is main and 8 an extra camera: 8's
    # model works as the extra camera's, nothing as the main one's (another camera: not its model)
    tmp_path = Path(tempfile.mkdtemp()) / "m.npz"
    eyegaze.save_models(tmp_path, {None: w.models[None]}, {None: 1.0}, [], main_cam=8, correction=(np.eye(2), [0.1, 0]))
    models, weights, info = eyegaze.load_models(tmp_path, main_cam=4, cams=["8", "1"])
    assert set(models) == {"8"} and info["correction"] is not None
    models, _, _ = eyegaze.load_models(tmp_path, main_cam=8, cams=[])
    assert set(models) == {None}
    assert eyegaze.load_models(tmp_path, main_cam=4, cams=["1"]) is None      # (that camera is gone: nothing)
    # the quick correction: estimates off by a shift (one dot), or stretched (nine dots): put right
    q = eyelive.EyeLive(Runner())
    q.models = w.models
    q.quick_pairs = [(np.array([0.6, 0.45]), (0.5, 0.5))] * 10
    q._fit_correction()
    A, b = q.correction
    assert np.allclose(A @ [0.6, 0.45] + b, [0.5, 0.5])
    q.correction = None
    targets = [(x, y) for y in (0.15, 0.5, 0.85) for x in (0.12, 0.5, 0.88)]
    q.quick_pairs = [(np.array([0.5 + 0.8 * (x - 0.5), y + 0.05]), (x, y)) for x, y in targets for _ in range(3)]
    q._fit_correction()
    A, b = q.correction
    assert np.allclose(A @ [0.5 + 0.8 * (0.3 - 0.5), 0.2 + 0.05] + b, [0.3, 0.2], atol=1e-6)
    q.end()
    w._frame(None, types.SimpleNamespace(frame=frame_for(0.4, 0.6, 0.1)))
    for _ in range(60):
        w.last_t -= 0.02
        w._tick()
    assert abs(w.gaze[0] - 0.4) < 0.08 and abs(w.gaze[1] - 0.6) < 0.08, w.gaze
    n = len(w.samples)
    w.expr = "brows"                            # key 2, then a click where it does not work well
    w.add_point((0.3, 0.8))
    assert w.phase == "extra" and w.plan[0][0] == "pause" and w.plan[1][3] == "brows"
    run_plan()
    assert w.phase == "live" and len(w.samples) > n and ((0.3, 0.8), "brows") in w.errors, w.errors.keys()
    # bright skin as bright as the reflections (raised eyebrows): both eyes still found
    assert None not in eyes.locate(frame_for(0.5, 0.5, skin=True)[:, :, 0])
    # one eye out of view: the one-eye model takes over
    w.latest = None
    w._frame(None, types.SimpleNamespace(frame=frame_for(0.4, 0.6, 0.0, eyes_shown=(140,))))
    assert w.latest["fl"] is None and w.latest["fr"] is not None
    w._tick()
    assert w.mode == "right", w.mode
    # a click at the screen's edge: a point past it
    assert eyelive.off_target(5, 300, 1600, 900) == (-eyelive.OFF, 0.333)
    assert eyelive.off_target(800, 895, 1600, 900) == (0.5, 1 + eyelive.OFF)
    # drawn: the live view with an off-screen gaze (an arrow) and the off-screen point (painting raised before)
    w.resize(800, 450)
    w.add_point(eyelive.off_target(3, 200, 800, 450))
    assert w.grab().width() == 800
    w.phase, w.gaze = "live", np.array([-0.2, 0.5])
    w.errors[((-eyelive.OFF, 0.444), "frown")] = 0.05
    assert w.grab().width() == 800
    assert "Head: turn +1.0" in w._panel_text()[0], w._panel_text()
    # O: the ring on the desktop; tracking output back meanwhile; the Test page's stop ends it, cleanly
    runner.frame_hook = w._frame
    w.to_overlay()
    assert w.phase == "overlay" and w.overlay is not None and runner.on == [True, False, True]
    w._frame(None, types.SimpleNamespace(frame=frame_for(0.4, 0.6, 0.0)))
    w._tick()
    w.overlay.resize(400, 300)
    w.overlay.grab()                            # (drawn: the ring)
    w.gaze = np.array([1.2, 0.5])
    w.overlay.grab()                            # (looking off the screen: an arrow)
    w.end()
    assert w.overlay is None and runner.frame_hook is None and runner.on == [True, False, True]
    assert not runner.show_gestures
    w2 = eyelive.EyeLive(runner)                # another overlay, then a recording takes the frames over: it gives way
    w2.models, w2.phase = w.models, "live"
    w2.to_overlay()
    runner.frame_hook = lambda engine, tracker: None
    w2._tick()
    assert w2.closed and w2.overlay is None and runner.frame_hook is not None
    assert w.saved_to is None                   # (not recording: nothing saved)

    # a normal camera (no infrared): the eyes cut out between the face tracker's eye corners; recording every frame
    def face_frame(gx, gy, head=0.0):
        """a colour picture: a light face, each eye a white with a dark iris that moves with the gaze; face points"""
        f = np.full((480, 640, 3), 150, np.uint8)
        pts = [types.SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
        shift = head * 60
        for (a, b), cx in zip(eyes.CORNERS, (280, 360)):
            cx += shift
            f[230:250, int(cx) - 20:int(cx) + 20] = 235                   # the white of the eye
            ix, iy = cx + (gx - 0.5 - head) * 16, 240 + (gy - 0.5) * 6
            yy2, xx2 = np.mgrid[:480, :640]
            f[np.hypot(xx2 - ix, yy2 - iy) < 7] = 40
            pts[a] = types.SimpleNamespace(x=(cx - 20) / 640, y=240 / 480)
            pts[b] = types.SimpleNamespace(x=(cx + 20) / 640, y=240 / 480)
        return types.SimpleNamespace(frame=f, landmarks=pts)
    runner = Runner()
    w = eyelive.EyeLive(runner, record=True, method="face")
    w.steady = eyegaze.Stabiliser("light", "off")   # (smoothing: check_fixation_filter)
    w._frame(None, types.SimpleNamespace(frame=face_frame(0.5, 0.5).frame, landmarks=None))     # no face: nothing
    assert w.latest is None
    w._frame(None, face_frame(0.5, 0.5))
    assert w.recorded == []                     # reading the instructions: not recorded yet
    w.resize(800, 450)
    w.calibrate()
    w.i = 0
    w.grab()                                    # the announcement with its countdown
    w.i = 1
    pic = w.grab().toImage()                    # recording on: the calibration dot is drawn (it was not, once)
    dot = QColor(theme.ACCENT)
    x0, y0 = int(w.plan[1][1][0] * 800), int(w.plan[1][1][1] * 450)
    assert any(pic.pixelColor(x0 + dx, y0 + 8).rgb() == dot.rgb() for dx in range(-3, 4)), "no calibration dot"
    for i, (stage, place, _, _) in enumerate(list(w.plan)):
        w.i, w.t0 = i, time.monotonic() - 1.0
        if stage != "pause":
            for h in ((0.0,) * 5 if stage in ("still", "brows", "frown") else rng.uniform(-0.1, 0.1, 5)):
                w._frame(None, face_frame(place[0], place[1], h))
        w.t0 -= 100
        w._tick()
    assert w.phase == "live", w.phase
    w._frame(None, face_frame(0.35, 0.65, 0.05))
    for _ in range(60):
        w.last_t -= 0.02
        w._tick()
    assert abs(w.gaze[0] - 0.35) < 0.1 and abs(w.gaze[1] - 0.65) < 0.1, w.gaze
    n = len(w.recorded)
    for _ in range(5):                          # live: looking around is not recorded (only calibrating)
        w._frame(None, face_frame(0.35, 0.65, 0.05))
    assert len(w.recorded) == n
    w.end()
    assert w.saved_to is not None and n > 100, (w.saved_to, n)
    with np.load(w.saved_to / "live.npz") as z:
        assert z["crops"].shape == (n, 2, 40, 40) and z["settled"].sum() > 50 and not (z["phase"] == "live").any()
    meta = json.loads((w.saved_to / "meta.json").read_text())
    assert meta["method"] == "face" and meta["frames"] == n
    assert sorted(p.name for p in w.saved_to.iterdir()) == ["eyes-preview.png", "live.npz", "meta.json"]

    # an extra face camera next to the main one: both give eyes, both learn, the estimate weighs them, both recorded
    class View:
        label = "4"

        def __init__(self):
            self.cur = None
            self.stream = types.SimpleNamespace(latest=lambda: self.cur.frame if self.cur else None, error=None)
            self.tracker = types.SimpleNamespace(process=lambda f: Pose(5.0, 0.0, 0.0, 0.0, 0.0, 60.0),
                                                 landmarks=None)
    from unhindered.tracker import Pose
    view = View()
    runner = Runner()
    runner.multi = types.SimpleNamespace(views=[view])
    w = eyelive.EyeLive(runner, record=True, method="face")
    w.steady = eyegaze.Stabiliser("light", "off")   # (smoothing: check_fixation_filter)
    w.calibrate()
    for i, (stage, place, _, _) in enumerate(list(w.plan)):
        w.i, w.t0 = i, time.monotonic() - 1.0
        if stage != "pause":
            for h in ((0.0,) * 4 if stage in ("still", "brows", "frown") else rng.uniform(-0.1, 0.1, 4)):
                main_f = face_frame(place[0], place[1], h)
                view.cur = face_frame(place[0], place[1], h + 0.05)     # (seen a bit from the side)
                view.tracker.landmarks = view.cur.landmarks
                w._frame(None, main_f)
        w.t0 -= 100
        w._tick()
    assert w.phase == "live" and set(w.models) == {None, "4"}, set(w.models)
    assert set(w.cam_weight) == {None, "4"} and all(v > 0 for v in w.cam_weight.values())
    main_f = face_frame(0.35, 0.65, 0.05)
    view.cur = face_frame(0.35, 0.65, 0.1)
    view.tracker.landmarks = view.cur.landmarks
    w._frame(None, main_f)
    p = w.estimate()
    assert p is not None and abs(p[0] - 0.35) < 0.1 and abs(p[1] - 0.65) < 0.1, p
    w._frame(None, types.SimpleNamespace(frame=main_f.frame, landmarks=None))   # the main camera lost the eyes
    assert w.latest is None and w.estimate() is not None                      # the extra camera carries on
    w.end()
    with np.load(w.saved_to / "live.npz") as z:
        assert z["crops_cam4"].shape == z["crops"].shape and z["seen_cam4"].any()
    assert json.loads((w.saved_to / "meta.json").read_text())["extra_cameras"] == ["4"]


def check_masks():
    """Face masks (for fun): every mask draws onto a picture around a synthetic face (and nowhere else), mirrored
    too; a kiss sends hearts, an open mouth makes the cat say "meow"; no face: nothing drawn, no error."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import masks
    pts = [types.SimpleNamespace(x=0.5, y=0.55) for _ in range(478)]
    spots = {masks.R_OUT: (0.40, 0.45), masks.R_IN: (0.46, 0.45), masks.L_IN: (0.54, 0.45), masks.L_OUT: (0.60, 0.45),
             masks.NOSE_TIP: (0.5, 0.55), masks.NOSE_BASE: (0.5, 0.58), masks.FOREHEAD: (0.5, 0.33),
             masks.CHIN: (0.5, 0.75), masks.MOUTH_R: (0.45, 0.64), masks.MOUTH_L: (0.55, 0.64),
             masks.LIP_TOP: (0.5, 0.63), masks.LIP_BOT: (0.5, 0.66), masks.CHEEK_R: (0.36, 0.52),
             masks.CHEEK_L: (0.64, 0.52)}
    for k, (x, y) in spots.items():
        pts[k] = types.SimpleNamespace(x=x, y=y)
    for m in masks.MASKS:
        for mirrored in (False, True):
            img = np.full((480, 640, 3), 90, np.uint8)
            masks.MaskPainter().draw(img, pts, m, {}, mirrored)
            changed = np.argwhere((img != 90).any(2))
            assert len(changed) > 200, (m, len(changed))
            xs = changed[:, 1]
            assert 0.3 * 640 < xs.mean() < 0.7 * 640, (m, xs.mean())        # (around the face, not elsewhere)
    mp = masks.MaskPainter()
    img = np.full((480, 640, 3), 90, np.uint8)
    for _ in range(40):
        mp.draw(img, pts, "pirate", {"mouthPucker": 0.9})
    assert any(q[6] == "heart" for q in mp.particles)
    cat = np.full((480, 640, 3), 90, np.uint8)
    masks.MaskPainter().draw(cat, pts, "cat", {"jawOpen": 0.8})
    below_chin = cat[int(0.78 * 480):int(0.9 * 480)]
    assert (below_chin != 90).any(), "no meow"
    img = np.full((480, 640, 3), 90, np.uint8)
    masks.MaskPainter().draw(img, None, "cat")
    assert (img == 90).all()


def check_multi_camera():
    """More cameras with roles (fakes only, no real camera): the settings list keeps known roles and leaves out the
    main camera and doubles; a camera stream keeps the newest frame, skips an infrared camera's dark frames and
    reports a camera that cannot open; the engine looks for hands in the hands camera's picture; a face view learns
    how its head angles differ from the main camera's and stands in (converted) when the main camera loses the face,
    with its own face points meanwhile."""
    from unhindered import camstream, faceviews
    from unhindered.tracker import Pose
    cams = camstream.load({"camera": 0, "cameras": json.dumps([
        {"camera": 4, "role": "hands", "quality": "huge"}, {"camera": 0, "role": "face"},
        {"camera": 6, "role": "feet"}, {"camera": 4, "role": "face"}, {"camera": "x"}, {"camera": 8, "role": "face"}])})
    assert [(c["camera"], c["role"], c["size"], c["fps"], c["hands"]) for c in cams] == [
        (4, "hands", "424x240", 30, "both"), (8, "face", "424x240", 30, "both")], cams
    assert camstream.load({"camera": 0, "cameras": "[broken"}) == []
    one = camstream.load({"camera": 0, "cameras": json.dumps([{"camera": 3, "role": "hands", "quality": "normal",
                                                               "region": [0.1, 0.9, 0.2, "x"], "hands": "left",
                                                               "fps": 15}])})[0]
    assert one["size"] == "640x480" and one["fps"] == 15 and one["hands"] == "left"     # (the first settings' quality)
    assert one["region"] == [0.0] * 4 or one["region"][1] == camstream.MAX_MARGIN, one["region"]
    assert camstream.hand_sides(one) == {"Left"} and camstream.hand_sides({"hands": "both"}) is None
    pic = np.zeros((100, 200, 3), np.uint8)
    assert camstream.crop(pic, [0.1, 0.2, 0.25, 0.25]).shape == (50, 140, 3)

    class Cap:
        def __init__(self, frames):
            self.frames = list(frames)

        def read(self):
            time.sleep(0.005)
            return (True, self.frames.pop(0)) if self.frames else (False, None)

        def release(self):
            pass
    lit, dark = np.full((240, 424, 3), 80, np.uint8), np.zeros((240, 424, 3), np.uint8)
    lit2 = lit.copy()
    lit2[0, 0] = 1
    s = camstream.CameraStream(9, "low", opener=lambda: Cap([lit, dark, lit2, dark]))
    end = time.monotonic() + 2
    while s.latest() is not lit2 and time.monotonic() < end:
        time.sleep(0.01)
    assert s.latest() is lit2 and s.error is None       # (the dark frames skipped)
    s.close()

    def broken():
        raise RuntimeError("camera 9 could not be opened")
    s = camstream.CameraStream(9, "low", opener=broken)
    s.thread.join(2)
    assert s.latest() is None and "could not" in s.error

    # the engine: hands from the hands camera's picture
    hand_pic = np.full((240, 424, 3), 7, np.uint8)
    e = engine([binding("Kiss", "left_tap")], lambda n: (0.0, 0.0, {}), mode="joystick")
    desk_pic = np.full((240, 424, 3), 9, np.uint8)
    e.hand_sources = [(6, lambda: hand_pic, {"Left"}), (1, lambda: desk_pic, None)]   # two hands cameras
    for n in range(1, 4):
        N[0] = n
        e.step()
    assert e.hand_frame is hand_pic and e.hand_src == 6 and set(e.hand_frames) == {6, 1}
    assert [(s, f is not None, sides) for s, f, sides in e.gest.hand_sources] == [(6, True, {"Left"}), (1, True, None)]
    e.close()
    # per camera: its hands tagged with it, the other side left out where only one hand counts
    from unhindered.gestures import Gestures
    g = Gestures(None, hands=False)
    pts = [types.SimpleNamespace(x=0.5 + 0.01 * i, y=0.5 - 0.01 * i, z=0.0) for i in range(21)]
    seen = set()
    g.hands = []
    g._add_hands([("Left", None, 0.0, pts), ("Right", None, 0.0, pts)], hand_pic, {"Left"}, 6, seen)
    g._add_hands([("Right", None, 0.0, pts)], desk_pic, None, 1, seen)
    assert [(hd["side"], hd["src"]) for hd in g.hands] == [("Left", 6), ("Right", 1)], g.hands

    # a face view: learns its angle offset, stands in when the main camera loses the face
    class Main:
        def __init__(self):
            self.poses, self.landmarks, self.frame, self.closed = [], "main points", "main frame", False

        def read(self):
            return self.poses.pop(0)

        def close(self):
            self.closed = True

    class ViewTracker:
        landmarks, frame = "side points", "side frame"

        def __init__(self):
            self.yaw = 0.0

        def process(self, frame):
            return Pose(self.yaw - 30.0, 2.0, 0.0, 10.0, 0.0, 50.0)     # seen from the side: 30 deg less

        def close(self):
            pass
    main, vt = Main(), ViewTracker()
    stream = types.SimpleNamespace(latest=lambda: "side picture", error=None)
    view = faceviews.FaceView(stream, vt)
    off = faceviews.MultiTracker(Main(), [view])                # the default: the main camera alone, views idle
    off.main.poses = [None]
    assert off.read() is None and view.shown == (None, None)
    mt = faceviews.MultiTracker(main, [view], stand_in=True)
    clock = [100.0]
    mt.clock = lambda: clock[0]
    for k in range(faceviews.LEARN_EVERY * (faceviews.MIN_PAIRS + 1)):
        vt.yaw = k % 7
        main.poses.append(Pose(vt.yaw, 5.0, 0.0, 0.0, 0.0, 60.0))
        assert mt.read() is not None and mt.landmarks == "main points"
    assert view.offset is not None and abs(view.offset[0] - 30.0) < 1e-6
    vt.yaw = 40.0                                       # turned far: the main camera loses the face
    main.poses.append(None)
    assert mt.read() is None                            # lost only briefly (a hand in front): no switching yet
    clock[0] += faceviews.LOST_S + 0.1
    main.poses.append(None)
    p = mt.read()
    assert p is not None and abs(p.yaw - 40.0) < 1e-6 and abs(p.pitch - 5.0) < 1e-6, p     # (as the main would)
    assert mt.landmarks == "side points" and mt.frame == "side frame" and view.used == 1
    main.poses.append(Pose(1.0, 5.0, 0.0, 0.0, 0.0, 60.0))
    mt.read()
    assert mt.landmarks == "side points"                # the main back only briefly: the view goes on
    clock[0] += faceviews.BACK_S + 0.1
    main.poses.append(Pose(1.0, 5.0, 0.0, 0.0, 0.0, 60.0))
    mt.read()
    assert mt.landmarks == "main points"                # back to the main camera
    # a third camera far to the side: it never sees the face together with the main camera, it learns through the
    # first side camera while that one stands in
    class FarTracker(ViewTracker):
        landmarks = "far points"

        def process(self, frame):
            return Pose(vt.yaw - 75.0, 2.0, 0.0, 30.0, 0.0, 50.0) if vt.yaw > 30 else None
    far = faceviews.FaceView(types.SimpleNamespace(latest=lambda: "far picture", error=None), FarTracker())
    mt.views.append(far)
    for k in range(faceviews.LEARN_EVERY * (faceviews.MIN_PAIRS + 6)):     # (+ the first 0.7 s: no stand-in)
        vt.yaw = 40.0 + k % 5
        clock[0] += 0.05
        main.poses.append(None)                         # turned away from the main camera: the side one stands in
        mt.read()
    assert far.offset is not None and abs(far.offset[0] - 75.0) < 1e-6, far.offset
    mt.close()
    assert main.closed


def check_voice_strict_per_word():
    """Accepting words per command: a command's own strictness is kept (saved and read back) and counts for that
    command only; the others follow the general setting; "as set above" goes back to it."""
    from unhindered import voice
    tmp = Path(tempfile.mkdtemp())
    c = voice.Commands(tmp)
    take = np.random.default_rng(0).normal(size=(40, 40)).astype(np.float32)
    c.set_takes("klik", "klik", [take, take + 0.01, take - 0.01])
    c.set_takes("pauze", "pauze", [take + 1, take + 1.01, take + 0.99])
    c.strict = 1.0
    c.set_strict("klik", 0.85)
    again = voice.Commands(tmp)
    again.strict = 1.15
    assert again.strict_of("klik") == 0.85 and again.strict_of("pauze") == 1.15
    again.set_takes("klik", "klik", [take, take + 0.02, take - 0.02])     # recorded again: its strictness stays
    assert voice.Commands(tmp).items["klik"]["strict"] == 0.85
    again.set_strict("klik", None)
    assert voice.Commands(tmp).items["klik"]["strict"] is None and again.strict_of("klik") == 1.15
    shutil.rmtree(tmp)


def check_own_recording():
    """Your own labelled recording (fakes: a scripted face on the main camera, no real camera): frames with the label
    of the moment (keys, prompted in turn), the face points and expressions, a small video if ticked; saved apart."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.system import data_dir
    from unhindered.ui import ownrec

    class Runner:
        cfg, streams, frame_hook = {"camera": 0}, [], None

        def isRunning(self):
            return True
    runner = Runner()
    w = ownrec.OwnRecording(runner, ROOT)
    assert runner.frame_hook == w._frame
    w.what.setCurrentIndex(w.what.findData("face"))
    w.labels.setText("hand flat, two fingers")
    w._label_buttons()
    w.name.setText("desk test")
    w.picture.setChecked(True)
    lm = [types.SimpleNamespace(x=0.5, y=0.5, z=0.0)] * 478
    bs = [types.SimpleNamespace(category_name="x", score=0.1)] * 52

    def feed(n):
        for _ in range(n):
            w._frame(None, types.SimpleNamespace(frame=np.full((240, 320, 3), 80, np.uint8), landmarks=lm,
                                                 blendshapes=bs))
    feed(2)                                     # not recording yet: nothing kept
    w.toggle()
    feed(5)
    w.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_2, Qt.NoModifier))
    feed(4)
    w.prompt.setChecked(True)
    w.prompt_t -= 100
    w._tick()                                   # prompted: the next label (back to the first)
    feed(3)
    w.name.setText("desk renamed")              # renamed while recording: the saved folder (and video) follow
    assert w.per_label == {"hand flat": 8, "two fingers": 4}, w.per_label     # (shown while recording)
    w.stop()
    out = w.out
    assert out is not None and out.parent == data_dir() / "own-recordings" and out.name.endswith("desk-renamed"), out
    with np.load(out / "frames.npz") as z:
        assert list(z["label"]) == ["hand flat"] * 5 + ["two fingers"] * 4 + ["hand flat"] * 3, list(z["label"])
        assert z["face"].shape == (12, 478, 3) and z["blendshapes"].shape == (12, 52) and np.isnan(z["hands"]).all()
    meta = json.loads((out / "meta.json").read_text())
    assert meta["labels"] == ["hand flat", "two fingers"] and meta["video"] and (out / "video.avi").stat().st_size > 0
    w.end()
    assert runner.frame_hook is None
    # feet: the body pose's 33 points per frame (a fake pose model; nobody seen = nan)
    from unhindered import pose
    class FakePose:
        def __init__(self, model): self.n = 0
        def detect(self, frame):
            self.n += 1
            return None if self.n == 2 else np.full((33, 4), 0.5, np.float32)
        def close(self): pass
    real_pose, pose.PoseTracker = pose.PoseTracker, FakePose
    try:
        runner = Runner()
        w = ownrec.OwnRecording(runner, ROOT)
        w.what.setCurrentIndex(w.what.findData("feet"))
        w.name.setText("feet")
        w.toggle()
        feed(3)
        w.grab()                                # draws the legs and feet
        w.stop()
        with np.load(w.out / "frames.npz") as z:
            assert z["pose"].shape == (3, 33, 4) and np.isnan(z["pose"][1]).all() and z["pose"][2, 31, 0] == 0.5
        w.end()
    finally:
        pose.PoseTracker = real_pose


def check_steady_frame_rate():
    """Full frame rate in dim light: the camera's exposure-priority control is set to off (V4L2_CID_EXPOSURE_AUTO_
    PRIORITY = 0) on the camera's own device; a missing camera or one without the control is no error."""
    from unhindered import system
    try:
        import fcntl
    except ImportError:                         # (Windows: no such control; nothing is done)
        assert system.steady_frame_rate(8) is False
        return
    sent = []
    real_open, real_ioctl = os.open, fcntl.ioctl
    os.open = lambda path, flags: sent.append(path) or 99
    fcntl.ioctl = lambda fd, req, arg: sent.append((fd, req, struct.unpack("Ii", arg)))
    real_close, os.close = os.close, lambda fd: None
    real_platform, system.PLATFORM = system.PLATFORM, "linux"
    try:
        assert system.steady_frame_rate(8) is True
    finally:
        os.open, fcntl.ioctl, os.close = real_open, real_ioctl, real_close
        system.PLATFORM = real_platform
    assert sent == ["/dev/video8", (99, system.VIDIOC_S_CTRL, (0x009a0903, 0))], sent
    assert system.steady_frame_rate(7, dev=str(Path(tempfile.mkdtemp()) / "none%d")) is False


def check_click_toggle():
    """Toggle clicks: a kiss = left button down, the next kiss = up; a right toggle on a smile works
    the same; a button still toggled down lets go when its binding is removed (never stuck)."""
    def script(n):
        f = {}
        if 20 <= n < 35 or 80 <= n < 95 or 140 <= n < 155:
            f["mouthPucker"] = 0.9
        if 50 <= n < 65:
            f["mouthSmileLeft"] = f["mouthSmileRight"] = 0.9
        return 0.0, 0.0, f
    e = engine([binding("Kiss", "left_toggle"), binding("Smile", "right_toggle")], script, mode="gestures")
    def each(n, e):
        if n == 120:                            # the right toggle's binding is removed while its button is down
            e.configure(dict(e.cfg, bindings=[binding("Kiss", "left_toggle")]), e.cal)
    run(e, 165, each)
    left = [(f, d) for f, c, d in EVENTS if c == 0x110]
    right = [(f, d) for f, c, d in EVENTS if c == 0x111]
    assert [d for _, d in left][:3] == [True, False, True], left        # kiss: down, kiss: up, kiss: down
    assert 20 <= left[0][0] < 35 and 80 <= left[1][0] < 95 and 140 <= left[2][0] < 155, left
    assert [d for _, d in right] == [True, False] and 50 <= right[0][0] < 65 and 120 <= right[1][0] <= 122, right


def check_three_ways():
    """Mouse buttons, keys and controller buttons each work three ways, the same for all: held while the gesture is
    on, pressed once (or again and again while it is on: the repeat), toggled (once = down, again = up). Through the
    engine for the middle button, a key and the controller's A."""
    def script(n):
        f = {}
        if 10 <= n < 30:
            f["mouthPucker"] = 0.9                          # kiss: held
        if 40 <= n < 60:
            f["mouthSmileLeft"] = f["mouthSmileRight"] = 0.9    # smile: pressed once (lasting 20 frames)
        if 70 <= n < 82 or 100 <= n < 112:
            f["browInnerUp"] = 0.9                          # eyebrows twice: toggled down, then up
        if 120 <= n < 150:
            f["mouthLeft"] = 0.9                            # mouth left: pressed every 100 ms while on
        return 0.0, 0.0, f
    for fam, keys in (("middle", ""), ("keys", "a"), ("gamepad", "A")):
        hold, press, toggle = FAMILIES[fam][1]
        bs = [binding("Kiss", hold, keys), binding("Smile", press, keys), binding("Brows_Up", toggle, keys),
              binding("Mouth_Left", press, keys, repeat=100)]
        EVENTS.clear()
        PAD_EVENTS.clear()
        e = engine(bs, script, mode="gestures")
        run(e, 160)
        if fam == "gamepad":
            got = [(f, d) for f, part, d in PAD_EVENTS if part == "A"]
        else:
            code = {"middle": 0x112, "keys": 30}[fam]
            got = [(f, d) for f, c, d in EVENTS if c == code]
        downs = [f for f, d in got if d]
        ups = [f for f, d in got if not d]
        # (a gesture counts ~0.25 s after it starts and lets go ~0.3 s after it ends)
        held = [f for f in downs if 10 <= f < 40]
        assert len(held) == 1 and [f for f in ups if 30 <= f < 45], (fam, got)        # held while the kiss lasts
        pressed = [f for f in downs if 40 <= f < 66]
        assert len(pressed) == 1 and any(pressed[0] <= f <= pressed[0] + 3 for f in ups), (fam, got)   # once, up soon
        assert [d for f, d in got if 70 <= f < 120] == [True, False], (fam, got)      # toggled down, then up
        assert next(f for f, d in got if 70 <= f < 120 and not d) >= 100, (fam, got)
        repeated = [f for f in downs if 120 <= f < 152]
        assert 6 <= len(repeated) <= 12, (fam, got)            # 30 frames ~1 s at 100 ms: about 10 presses
        assert got[-1][1] is False and not any(d for f, d in got if f >= 165), (fam, got)     # nothing left down
    EVENTS.clear()                                          # a double click: two real presses, close together
    e = engine([binding("Kiss", "double_click")], script, mode="gestures")
    run(e, 40)
    left = [(f, d) for f, c, d in EVENTS if c == 0x110]
    assert [d for _, d in left] == [True, False, True, False] and left[-1][0] - left[0][0] <= 8, left
    from unhindered.bindings import family_of
    for fam, (_, acts) in FAMILIES.items():                 # the families are complete: every way is an action
        assert [family_of(a) for a in acts] == [(fam, w) for w in ("hold", "press", "toggle")], fam


def check_any_action_from_pads_and_macros():
    """One set of actions (actions.py): a pad cell can do anything a binding can ("do:<action>:<keys>"; held ones are
    pressed once, toggles toggle), picked with the binding editor's picker. Macros: steps in order (a key step waits
    until the keys before it went out), waits, a macro running another one (which runs to its end first), again =
    stop, one that runs itself stops at the depth limit, tracking off stops them."""
    from unhindered import actions, macros, pads
    from unhindered.bindings import ACTIONS
    for a in actions.once_actions():                         # every action a moment can do: option <-> action
        keys = {"press_keys": "ctrl+c", "keys_toggle": "shift", "gamepad_tap": "B", "gamepad_toggle": "LT",
                "pad": "Numbers", "macro": "M", "type_text": "Hi", "say_phrase": "Ja", "run_command": "ls",
                "start_program": "firefox.desktop", "set_profile": "Default", "set_mode": "screen"}.get(a, "")
        o = actions.option(a, keys)
        assert actions.from_option(o)[:2] == (a, keys), (a, o, actions.from_option(o))
        assert pads.action(o) is not None, (a, o)
        assert pads.label(o), (a, o)
    assert actions.option("left_click") == "do:left_click:" and actions.option("left_tap", "", 100) == "do:left_tap@100:"
    assert pads.action("do:move_pointer:") == ("do", "move_pointer", "") and pads.action("do:nonsense:") is None
    assert all(a in ACTIONS for a in actions.AS_PRESS.values())
    # macros
    macros.save({"Hello": {"name": "Hello", "steps": [macros.step("press_keys", "h"), macros.wait(0.2),
                                                      macros.step("type_text", "i"), macros.step("macro", "Inner"),
                                                      macros.step("gamepad", "A")]},
                 "Inner": {"name": "Inner", "steps": [macros.step("press_keys", "x"), macros.wait(0.1),
                                                      macros.step("press_keys", "y")]},
                 "Self": {"name": "Self", "steps": [macros.step("press_keys", "z"), macros.step("macro", "Self")]}})
    assert set(macros.load()) == {"Hello", "Inner", "Self"} and macros.load()["Hello"]["steps"][4]["action"] == \
        "gamepad_tap"                                        # (held: pressed once in a macro)
    kiss = lambda n: (0.0, 0.0, {"mouthPucker": 0.9} if 10 <= n < 20 else {})    # noqa: E731
    EVENTS.clear()
    PAD_EVENTS.clear()
    e = engine([binding("Kiss", "macro", "Hello")], kiss, mode="gestures")
    run(e, 70)
    from unhindered.keynames import CODES
    order = [c for f, c, d in EVENTS if d]
    assert order == [CODES["h"], CODES["i"], CODES["x"], CODES["y"]], order
    assert [d for f, part, d in PAD_EVENTS if part == "A"] == [True, False], PAD_EVENTS
    t_h = next(f for f, c, d in EVENTS if c == CODES["h"] and d)
    t_i = next(f for f, c, d in EVENTS if c == CODES["i"] and d)
    t_y = next(f for f, c, d in EVENTS if c == CODES["y"] and d)
    t_a = next(f for f, part, d in PAD_EVENTS if part == "A" and d)
    assert t_i - t_h >= 5 and t_a > t_y, (t_h, t_i, t_y, t_a)     # the wait; Inner ran to its end before A
    # again = stop; tracking off stops; a macro running itself ends at the depth limit
    e = engine([binding("Kiss", "macro", "Self")], lambda n: (0.0, 0.0, {}), mode="gestures")
    now = e.clock()
    run_ = e.run_macro("Hello", now)
    assert run_ is not None and e.run_macro("Hello", now) is None and not e.macros_running     # again: stopped
    EVENTS.clear()
    e.run_macro("Self", now)
    for n in range(1, 40):
        N[0] = n
        e.step()
    assert not e.macros_running and sum(1 for f, c, d in EVENTS if c == CODES["z"] and d) == macros.MAX_DEPTH
    # rounds: twice; again and again (0) until it is stopped, with the macro it is waiting for; tried from the page
    ms = macros.load()
    ms["Twice"] = {"name": "Twice", "steps": [macros.step("press_keys", "z")], "times": 2}
    ms["Loop"] = {"name": "Loop", "steps": [macros.step("macro", "Inner"), macros.wait(0.1)], "times": 0}
    macros.save(ms)
    assert (macros.load()["Twice"]["times"], macros.load()["Loop"]["times"], macros.load()["Hello"]["times"]) == (2, 0, 1)

    def frames(n):
        EVENTS.clear()
        for k in range(1, n):
            N[0] = k
            e.step()
        return sum(1 for f, c, d in EVENTS if c in (CODES["z"], CODES["x"]) and d)
    e.macro_ask = "Twice"
    assert frames(40) == 2 and not e.macros_running
    e.run_macro("Loop", e.clock())
    assert frames(80) >= 3 and e.macros_running
    while len(e.macros_running) < 2:            # (while it waits for Inner)
        e.step()
    assert e.run_macro("Loop", e.clock()) is None and not e.macros_running
    frames(30)                                  # (at most the key already under way then; Inner's "y" never comes)
    late = [c for f, c, d in EVENTS if d]
    assert late in ([], [CODES["x"]]), late
    e.run_macro("Hello", e.clock())
    e.set_on(False)
    assert not e.macros_running
    e.close()
    # a pad cell doing actions: a toggle, a click (pressed), a macro, tracking off (the pad goes with it)
    pad = dict(pads.BUILTIN["Numbers"], name="Doing", cells=[
        {"label": "x", "icon": "", "options": ["do:keys_toggle:shift", "do:middle_click:", "do:macro:Inner",
                                               "do:tracking_off:"]}], cols=1, rows=1)
    pads.save({"Doing": pads.clean(pad)})
    EVENTS.clear()
    e = engine([], lambda n: (0.0, 0.0, {}), mode="gestures")
    e._open_pad("Doing", e.clock())
    clicks = {5: (0, 0), 15: (0, 1), 25: (0, 2), 45: (0, 0), 55: (0, 3)}
    for n in range(1, 70):
        N[0] = n
        if n in clicks:
            e.pad_click(*clicks[n])
        e.step()
    time.sleep(0.15)
    shift = [(f, d) for f, c, d in EVENTS if c == CODES["shift"]]
    assert [d for _, d in shift] == [True, False] and 5 <= shift[0][0] < 15 and 45 <= shift[1][0] < 55, shift
    mid = [d for f, c, d in EVENTS if c == 0x112]
    assert mid == [True, False], mid
    assert [c for f, c, d in EVENTS if d and c in (CODES["x"], CODES["y"])] == [CODES["x"], CODES["y"]]
    assert not e.on and e.pad is None                       # tracking off from the pad: the pad closed
    e.close()


def check_trigger_block():
    """What you just triggered: the engine lists each binding that fired once (its name or trigger, and what it did),
    and counts under way towards a bound count ("Kiss: 2 of 3"); the block on screen shows them, hides after a while,
    stays away from a full-screen program unless asked, and tells screen readers."""
    def script(n):
        f = {}
        if 10 <= n < 20 or 30 <= n < 38 or 46 <= n < 54:
            f["mouthPucker"] = 0.9
        if 60 <= n < 72:
            f["mouthSmileLeft"] = f["mouthSmileRight"] = 0.9
        return 0.0, 0.0, f
    seen = []
    e = engine([binding("Smile", "press_keys", "a", name="Say a"), binding("Kiss_x3", "macro", "Nothing")], script,
               mode="gestures")

    def each(n, e):
        g = e.gest
        counts = {**(g.counts(e.clock()) if g is not None else {}), **e.moment_counts()}
        seen.append((n, list(e.fired), e.counting(counts)))
    run(e, 80, each)
    fired = seen[-1][1]
    titles = [(t, w) for _, _, t, w in fired]
    assert ("Say a", "Press keys: A") in titles, titles
    assert any(t.startswith("Kiss") and "3 times" in t for t, _ in titles), titles
    assert len({x[0] for x in fired}) == len(fired)          # numbered: each shown once
    counting = [c for _, _, c in seen if c]
    assert ("Kiss", 2, 3) in [x for c in counting for x in c], counting    # (from the second: one is not counting yet)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import triggerblock as tb
    b = tb.TriggerBlock()
    b.full_screen = lambda: False
    b.setup("top_left", 1.5, False, True)
    b.update_from([(7, 0.0, "Kiss", "Left click")], [("Brows_Up", 2, 5)], now=100.0)
    assert b.isVisible() and "Kiss" in b.text() and "2 of 5" in b.text(), b.text()
    assert b.last_announcement == "Kiss: Left click"
    b.update_from([(7, 0.0, "Kiss", "Left click")], [], now=101.0)        # (the same one: not again)
    assert b.isVisible() and b.text().count("Kiss") == 1
    b.update_from([(7, 0.0, "Kiss", "Left click")], [], now=100.0 + tb.SHOW_S + 0.1)
    assert not b.isVisible()
    b.full_screen = lambda: True                             # a game in front: not shown, unless asked
    b.update_from([(8, 0.0, "Smile", "Right click")], [], now=200.0)
    assert not b.isVisible()
    b.setup("top_left", 1.0, True, False)
    b.update_from([(9, 0.0, "Wink", "Middle click")], [], now=201.0)
    assert b.isVisible() and b.last_announcement == "Smile: Right click"    # (speak off: not said)
    # rounded windows on top of other programs: see-through outside the rounded corners (were drawn black), filled inside
    from unhindered.ui import badge, suggest
    strip = suggest.SuggestStrip()
    strip.show_words(["morgen", "morgens"], None) if hasattr(strip, "show_words") else None
    note = badge.Badge()
    note.setText("Listening…")
    for win in (b, note, strip):
        win.resize(max(win.sizeHint().width(), 120), max(win.sizeHint().height(), 40))
        pic = win.grab().toImage()
        corner, middle = pic.pixelColor(0, 0), pic.pixelColor(pic.width() // 2, 3)
        assert corner.alpha() == 0 and middle.alpha() == 255, (type(win).__name__, corner.alpha(), middle.alpha())
        win.close()


def check_calibrations_kept():
    """Calibrations are kept per camera and never just thrown away: an eye calibration with camera 4 does not replace
    camera 1's (each its own file; an older single file still counts for the cameras in it); switching the main camera
    keeps the head calibration in use for the old camera and brings back the new camera's own; a replaced
    calibration is copied into the history first."""
    import numpy as np
    from unhindered import eyegaze
    eyegaze.model_path("face").unlink(missing_ok=True)      # (an older check's file: "main" counts for any camera)
    m = eyegaze.GazeModel(1.0)
    m.w, m.mu, m.sd = np.ones((3, 2)), np.zeros(2), np.ones(2)
    for cam in (1, 4):
        eyegaze.save_models(eyegaze.save_path("face", cam), {None: {"both": m}}, {}, (), cam)
    assert eyegaze.model_path("face", 1).exists() and eyegaze.model_path("face", 4).exists()
    assert eyegaze.model_path("face", 1) != eyegaze.model_path("face", 4)
    assert eyegaze.load_models(eyegaze.model_path("face", 1), 1) is not None
    assert eyegaze.calibrated_cameras("face") == ["1", "4"], eyegaze.calibrated_cameras("face")
    assert "camera 1" in (eyegaze.calibration_problem(eyegaze.model_path("face", 7), 7) or "")
    legacy = eyegaze.model_path("face")                      # an older single file: still used for its camera
    eyegaze.save_models(legacy, {None: {"both": m}}, {}, (), 2)
    assert eyegaze.model_path("face", 2) == legacy and eyegaze.model_path("face", 3) != legacy
    hist = config.history_dir()
    before = len(list(hist.glob("*"))) if hist.exists() else 0
    assert config.archive(eyegaze.model_path("face", 1), every_s=0) is not None
    assert len(list(hist.glob("*"))) == before + 1
    one = dict(config.load_calibration(), left=11.0)
    four = dict(config.load_calibration(), left=44.0)
    config.save_calibration(one, camera=1)
    assert not config.switch_camera_calibration(1, 4)        # camera 4 has none yet: the one in use stays
    assert config.load_calibration()["left"] == 11.0
    config.save_calibration(four, camera=4)
    assert config.switch_camera_calibration(4, 1) and config.load_calibration()["left"] == 11.0
    assert config.switch_camera_calibration(1, 4) and config.load_calibration()["left"] == 44.0
    assert list(hist.glob("*calibration.toml")), "a replaced head calibration is kept in the history"


def check_minigame_controls():
    """The minigames are played with the head, the mouse, the keyboard, a game controller (no camera needed for those
    three) or gestures the person chose (a move per gesture, one to pop): the arrow keys move the paddle, Space / a click / the controller's A pops in Pop, a controller's
    stick moves it (read from a joystick device; a stand-in pipe here). Nothing is recorded without the head."""
    import struct
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    from unhindered import collect, joyread
    from unhindered.ui.pong import PongWindow

    def key(w, k, down=True):
        e = QKeyEvent(QEvent.KeyPress if down else QEvent.KeyRelease, k, Qt.NoModifier)
        (w.keyPressEvent if down else w.keyReleaseEvent)(e)
    w = PongWindow(None, Path("."), {}, record=True, game="pong", control="keys")
    assert not collect.RECORD                   # (only the head's data is recorded)
    key(w, Qt.Key_Space)                        # starts
    key(w, Qt.Key_Space, False)
    x0 = w._other(0.0)[0]
    key(w, Qt.Key_Right)
    for _ in range(10):
        w._other(0.05)
    assert w._other(0.0)[0] > x0 + 0.3 * w.W, (x0, w.pos)
    key(w, Qt.Key_Right, False)
    w.end(False)
    pop = PongWindow(None, Path("."), {}, game="pop", control="mouse")
    pop.mousePressEvent(None)
    pop._other(0.0)
    assert pop.pressing_now and pop.t_start is not None
    pop.end(False)
    import types                                # gestures of the person's choice: one per move, one to pop
    snap = types.SimpleNamespace(seen=set(), live={"triggers": []})
    runner = types.SimpleNamespace(snapshot=snap, engine=None, show_gestures=False, set_on=lambda on: None,
                                   on_target=lambda: True, frame_hook=None)
    chosen = dict(left="Mouth_Left", right="Say:right", up="Brows_Up", down="Frown", press="Kiss")
    g = PongWindow(runner, Path("."), {}, record=False, game="pop", control="gestures", gestures=chosen)
    assert runner.show_gestures                 # (every gesture computed while it runs)
    x0 = g._other(0.0)[0]
    snap.live["triggers"] = ["Say:right"]       # a voice command moves it right ...
    snap.seen = {"Kiss"}                        # ... and a kiss pops
    for _ in range(10):
        g._other(0.05)
    assert g._other(0.0)[0] > x0 + 0.3 * g.W and g.pressing_now, g.pos
    snap.live["triggers"], snap.seen = [], {"Brows_Up"}
    y0 = g._other(0.0)[1]
    g._other(0.2)
    assert g._other(0.0)[1] < y0 and not g.pressing_now
    g.end(False)
    assert runner.show_gestures is False        # (put back)
    from unhindered.ui import pong
    store = types.SimpleNamespace(get=lambda k: '{"press": "Smile", "left": 3}')
    assert pong.game_gestures(store)["press"] == "Smile" and pong.game_gestures(store)["left"] == "Mouth_Left"
    if sys.platform == "win32":                 # (there read through XInput)
        assert joyread.Controller().poll() is None or len(joyread.Controller().poll()) == 3
        return
    folder = Path(tempfile.mkdtemp())           # a game controller: its joystick events (stick right, A down)
    fifo = folder / "js0"
    os.mkfifo(fifo)
    pad = joyread.Controller(devices=[str(fifo)])
    writer = os.open(fifo, os.O_RDWR)
    assert pad.poll() == (0.0, 0.0, False)
    os.write(writer, struct.pack("IhBB", 1, 32767, 0x02, 0) + struct.pack("IhBB", 2, 1, 0x01, 0))
    assert pad.poll() == (1.0, 0.0, True), pad.state
    os.write(writer, struct.pack("IhBB", 3, 3000, 0x02, 0))       # near the middle: the middle
    assert pad.poll()[0] == 0.0
    pad.close()
    os.close(writer)


def check_windows_parts():
    """The Windows code that can be tried anywhere: dead keys, display scaling, the magnifier's view, the picture for the
    OBS camera, short program names; on Windows itself also its programs and icons, key reports and accessibility calls."""
    from unhindered import system, virtualcam
    from unhindered.platforms import wincaret, windows, winshell, winuia
    assert system.front_is_ours() in ((False, True) if system.PLATFORM == "windows" else (None,))
    if sys.platform == "win32":                 # (the checks run under unhindered-python.exe: ownpython.py)
        assert system.is_unhindered(os.getpid()) and not system.is_unhindered(os.getppid() or 4)
    if sys.platform == "win32":
        from unhindered.platforms.winkeys import compose
        assert [compose(*k) for k in (("'", "e"), ('"', "i"), ("'", "s"), ("`", " "))] == ["é", "ï", "'s", "`"]
    Rect = lambda x, y, w, h: types.SimpleNamespace(x=lambda: x, y=lambda: y, width=lambda: w, height=lambda: h)   # noqa: E731
    screens = [types.SimpleNamespace(geometry=lambda: Rect(0, 0, 1280, 720), devicePixelRatio=lambda: 1.5),
               types.SimpleNamespace(geometry=lambda: Rect(1920, 0, 1920, 1080), devicePixelRatio=lambda: 1.0)]
    assert wincaret.to_qt((300, 150, 1, 30), screens) == (200, 100, 1, 20)
    assert wincaret.to_qt((2000, 150, 1, 30), screens) == (2000, 150, 1, 30) and wincaret.to_qt(None) is None
    assert windows.view(0, 0, 1920, 1080, 2) == (0, 0) and windows.view(1920, 1080, 1920, 1080, 2) == (960, 540)
    assert winshell.short_name("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App") == "calculator"
    assert winshell._not_a_program("Uninstall Foo", "x", "") and winshell._not_a_program("Site", "x", "C:\\a.url")
    assert not winshell._not_a_program("Notepad", "x", "C:\\notepad.exe")
    from unhindered.keynames import CODES, from_event

    class Key:
        def __init__(self, sc, vk=0, x11=0):
            self.sc, self.vk, self.x11 = sc, vk, x11

        def nativeScanCode(self):
            return self.sc if sys.platform == "win32" else self.x11

        def nativeVirtualKey(self):
            return self.vk
    for name, sc, vk, x11 in (("a", 0x1E, 0x41, 38), ("right", 0xE04D, 0x27, 114), ("end", 0x14F, 0x23, 115), ("rctrl", 0x11D, 0xA3, 105),
                              ("f13", 0x64, 0x7C, 191), ("f12", 0x58, 0x7B, 96), ("pause", 0x45, 0x13, 127)):
        assert from_event(Key(sc, vk, x11)) == CODES[name], name

    class Memory(bytearray):
        def close(self):
            self.closed = bytes(self[8:12])
    kept = []
    cam = virtualcam.ObsCamera(memory=lambda size: kept.append(Memory(size)) or kept[-1])
    red = np.zeros((48, 64, 3), np.uint8)
    red[:, :] = (0, 0, 255)
    for n in range(1, 5):
        cam.write(red)
    head = struct.unpack_from("<9I4xQ", kept[0])
    assert head[:3] == (4, 4, 2) and head[7:9] == (64, 48) and head[9] == 333333, head
    at = head[3 + 4 % 3] + 32
    y, u, v = kept[0][at], kept[0][at + 64 * 48], kept[0][at + 64 * 48 + 1]
    assert abs(y - 82) < 3 and abs(u - 90) < 3 and abs(v - 240) < 3, (y, u, v)       # (red in YUV)
    assert len(kept[0]) >= head[5] + 32 + 64 * 48 * 3 // 2
    cam.blank()
    cam.close()
    assert kept[0].closed == struct.pack("<I", 3)
    # reading OBS's camera while sending to it would feed the picture back in: not sent, and named in the list
    from unhindered import system as _system
    real = _system._windows_cameras
    try:
        _system._windows_cameras = lambda: [("HP TrueVision HD Camera", ""), (virtualcam.OBS_LABEL, "")]
        assert virtualcam.loops(virtualcam.OBS_LABEL, 1) and not virtualcam.loops(virtualcam.OBS_LABEL, 0)
        assert not virtualcam.loops("/dev/video7", 1)
        if sys.platform == "win32":
            assert "meeting camera" in dict(_system.cameras())[1] and "meeting" not in dict(_system.cameras())[0]
    finally:
        _system._windows_cameras = real
    if sys.platform != "win32":
        return
    from unhindered import launch, system
    from unhindered.platforms import winraw
    launch._ENTRIES = (None, [])                # (Linux checks may have left their own list)
    apps = launch.app_entries()
    assert any(a["name"] and a["id"] for a in apps) and winshell.icon(apps[0]["id"]) is not None, len(apps)
    assert launch.app_info(apps[0]["id"])[0] == apps[0]["name"]     # (winshell.run: replaced in checks)
    assert isinstance(system._windows_cameras(), list)
    heard = lambda *a: None                     # noqa: E731
    assert winraw.listen(heard), winraw.error
    winraw.unlisten(heard)
    assert winuia.ask(lambda: "yes", 5) == "yes" and winuia._AUTO is not None


def check_clean_microphone_inside():
    """Where no microphone can be made for other programs (Windows), the cleaned one is for this app: opened like any
    microphone, in blocks of the size asked for, with settings that act while it runs."""
    from unhindered import cleanmic, voice
    if not all((cleanmic.models_dir() / f).exists() for f in cleanmic.MODELS.values()):
        raise Skip("no noise reduction models")
    real, opened, got = (voice.open_microphone, cleanmic.available), [], []

    class Stream:
        def stop(self):
            opened.append("stop")

        def close(self):
            opened.append("close")

    def fake(device, blocksize, take):
        opened.append((device, blocksize, take))
        return Stream()
    voice.open_microphone, cleanmic.available = fake, lambda: True
    try:
        c = cleanmic.InsideClean()
        try:
            c.open(400, got.append)
            raise AssertionError("opened while switched off")
        except OSError:
            pass
        assert c.start("Mic", dict(cleanmic.DEFAULTS, quality="light")) is None and c.running
        s = c.open(400, got.append)
        assert opened[0][:2] == ("Mic", cleanmic.BLOCK)
        rng = np.random.default_rng(1)
        noise = lambda: (rng.standard_normal(cleanmic.BLOCK) * 0.05).astype(np.float32)      # noqa: E731
        for _ in range(100):
            opened[0][2](noise())
        end = time.monotonic() + 20
        while time.monotonic() < end and len(got) < 80:
            time.sleep(0.02)
        assert len(got) == 80 and {len(x) for x in got} == {400}, len(got)
        assert float(np.sqrt(np.mean(np.concatenate(got[-20:]) ** 2))) < 0.02 and c.levels[0] > c.levels[1]
        c.set(dict(cleanmic.DEFAULTS, quality="light", gate=0))      # (everything silent)
        for _ in range(20):
            opened[0][2](noise())
        end = time.monotonic() + 20
        while time.monotonic() < end and len(got) < 96:
            time.sleep(0.02)
        assert not got[-1].any()
        s.stop()
        s.close()
        assert opened[-2:] == ["stop", "close"]
        c.stop()
        assert not c.running and c.levels == (None, None)
    finally:
        voice.open_microphone, cleanmic.available = real


def check_mouth_always_open():
    """A face whose mouth is open all the time still gets a head direction, after a few seconds."""
    from unhindered import tracker
    t = object.__new__(tracker.Tracker)
    t.ref, t.t0, t.last_ms, t.face_off = None, 0.0, 0, False
    points = [types.SimpleNamespace(x=0.5 + 0.1 * math.cos(i), y=0.5 + 0.1 * math.sin(i * 1.7), z=0.01 * (i % 7))
              for i in range(478)]
    scores = [types.SimpleNamespace(category_name=n, score=s) for n, s in
              (("jawOpen", 0.4), ("eyeLookUpLeft", 0), ("eyeLookUpRight", 0), ("eyeLookDownLeft", 0),
               ("eyeLookDownRight", 0))]
    t.landmarker = types.SimpleNamespace(detect_for_video=lambda image, ms: types.SimpleNamespace(
        facial_transformation_matrixes=[np.eye(4)], face_landmarks=[points], face_blendshapes=[scores]))
    frame = np.zeros((48, 64, 3), np.uint8)
    real, tracker.REF_WAIT_S = tracker.REF_WAIT_S, 0.05
    try:
        assert t.process(frame) is None
        time.sleep(0.08)
        pose = t.process(frame)
        assert pose is not None and abs(pose.yaw) < 1e-6
    finally:
        tracker.REF_WAIT_S = real


def check_action_picker_and_macro_editor():
    """The shared action picker: a binding's offers held / pressed / toggled for buttons, keys and the controller and
    keeps the keys when the way changes; a pad cell's or a macro step's leaves out what needs a lasting gesture and
    offers pressed / toggled. The macro editor records typed keys (a combination as one step, a pause as a wait)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFormLayout, QWidget
    assert QApplication.instance() or QApplication([])
    from unhindered.ui import bindingedit as be
    from unhindered.ui.actionpick import ActionPicker
    # the action dialog: a header saying what it is for, categories (A), their actions (B), Add action / Cancel
    from unhindered.ui.actionpick import ActionDialog, FAM, what_items
    dlg = ActionDialog(None, what_items(), "left_click", "What should this binding do?")
    assert dlg.windowTitle() == "What should this binding do?" and dlg.ok.text() == "Add action"
    cats = [dlg.cat_list.item(i).text() for i in range(dlg.cat_list.count())]
    assert cats[0] == "Mouse" and "Game controller" in cats and "Other" not in cats, cats
    dlg.cat_list.setCurrentRow(cats.index("Keyboard & text"))
    names = [dlg.act_list.item(i).text().casefold() for i in range(dlg.act_list.count())]
    assert FAM + "keys" in dlg.shown_values and names == sorted(names), names        # (A to Z)
    dlg.search.setText("macro")                 # a search looks in every category
    assert dlg.value() == "macro" and dlg.act_list.count() >= 1
    dlg.cat_list.setCurrentRow(cats.index("Seeing"))      # a category again: the search is cleared
    assert dlg.search.text() == "" and "magnifier" in dlg.shown_values
    real_exec = ActionDialog.exec
    ActionDialog.exec = lambda self: (self.search.setText("say a phrase"), True)[1]
    try:
        p = be.BindingEditor(None, binding("Kiss", "left_click"), config.load_config())
        p.picker.open_dialog()
        assert p.picker.action() == "say_phrase" and "phrase" in p.picker.chosen.text().lower()
    finally:
        ActionDialog.exec = real_exec
    d = be.BindingEditor(None, binding("Kiss", "gamepad_toggle", "LT"), config.load_config())
    assert d.picker.how.currentData() == "toggle" and d.keys_value() == "LT", (d.picker.how.currentData(),
                                                                               d.keys_value())
    d.picker.how.setCurrentIndex(d.picker.how.findData("press"))
    d.repeat.setValue(100)
    got = d.result_binding()
    assert (got["action"], got["keys"], got["repeat"]) == ("gamepad_tap", "LT", 100), got
    d.picker.how.setCurrentIndex(d.picker.how.findData("hold"))
    assert d.result_binding()["repeat"] == 0 and not d.picker.form.isRowVisible(d.repeat)   # (no repeat when held)
    d.picker.set_action("left_click")
    assert not d.picker.form.isRowVisible(d.picker.keys_holder) and d.result_binding()["keys"] == ""
    host = QWidget()
    form = QFormLayout(host)
    p = ActionPicker(form, config.load_config(), "keys", "ctrl+s", moment=True)
    values = [p.what.itemData(i) for i in range(p.what.count())]
    assert "move_pointer" not in values and "scroll" not in values and "fam:keys" in values
    assert p.action() == "press_keys" and p.keys_value() == "ctrl+s"
    assert [p.how.itemData(i) for i in range(p.how.count())] == ["press", "toggle"]
    from unhindered.ui.macrospage import MacroEditor
    from unhindered.keynames import CODES
    m = MacroEditor(None, config.load_config(), {"name": "T", "steps": []})
    m._record()
    m.key_code(CODES["ctrl"], True, now=1.0)
    m.key_code(CODES["c"], True, now=1.1)
    m.key_code(CODES["c"], False, now=1.15)
    m.key_code(CODES["ctrl"], False, now=1.2)
    m.key_code(CODES["v"], True, now=2.0)                    # 0.9 s later: a wait first
    m._stop()
    assert m.result()["steps"] == [{"action": "press_keys", "keys": "ctrl+c"}, {"wait": 0.9},
                                   {"action": "press_keys", "keys": "v"}], m.result()
    m.close()


def check_suggestions_not_in_games():
    """Word suggestions stay away from games: programs on the "never in" list (by default Steam / Proton games and
    Windows programs under Wine; * ? patterns on the window class), full-screen programs and Games mode."""
    from unhindered import predictguard as pg
    cfg = dict(predict_anywhere=True, predict_skip=pg.DEFAULT_SKIP, predict_skip_fullscreen=True,
               predict_skip_games=True, mode="screen")
    assert pg.why_not(cfg, pg.names_of("chromium chromium")) is None
    assert pg.why_not(cfg, pg.names_of("steam_app_292030 steam_app_292030")) == "never in this program"
    assert pg.why_not(cfg, pg.names_of("game2.exe wine")) == "never in this program"
    for secret in ("polkit-gnome-authentication-agent-1 polkit-gnome-authentication-agent-1", "gcr-prompter gcr-prompter",
                   "pinentry-gnome3 pinentry", "keepassxc keepassxc", "cinnamon-screensaver cinnamon-screensaver"):
        assert pg.why_not(dict(cfg, predict_skip=""), pg.names_of(secret)) == "a window that asks for passwords", secret
    assert pg.why_not(cfg, ["xed"], full_screen=True) == "full screen"
    assert pg.why_not(dict(cfg, mode="joystick"), ["xed"]) == "games mode"
    assert pg.why_not(dict(cfg, predict_skip_games=False, mode="joystick"), ["xed"]) is None
    assert pg.why_not(dict(cfg, predict_anywhere=False), ["xed"]) == "off"
    listed = pg.add(cfg["predict_skip"], "Factorio")
    assert pg.listed(["factorio"], listed) and pg.add(listed, "factorio") == listed
    assert pg.patterns("a,\n b ,,") == ["a", "b"]


def check_own_python():
    """Windows from source: Unhindered runs under its own copy of the interpreter (in the venv's Scripts folder), so
    the firewall rule names only it and pip / Python updates are not blocked. The copy holds the interpreter and the
    DLLs beside it, is refreshed when the base interpreter changes, and a file in use is left for the next start.
    Elsewhere nothing happens (made-up files here)."""
    from unhindered import ownpython as op
    base = TMP / "own" / "Python312"
    scripts = TMP / "own" / "venv" / "Scripts"
    base.mkdir(parents=True)
    scripts.mkdir(parents=True)
    for name, data in (("python.exe", b"exe1"), ("python312.dll", b"dll"), ("python3.dll", b"d3"),
                       ("vcruntime140.dll", b"vc"), ("vcruntime140_1.dll", b"vc1"), ("pythonw.exe", b"w")):
        (base / name).write_bytes(data)
    assert [n for _, n in op.files(base / "python.exe")] == ["unhindered-python.exe", "python3.dll",
                                                             "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
    got = op.ensure(base / "python.exe", scripts)
    assert got == scripts / op.COPY and got.read_bytes() == b"exe1" and (scripts / "python312.dll").exists()
    copied = []

    def counting(src, dst):
        copied.append(Path(dst).name)
        shutil.copy2(src, dst)
    op.ensure(base / "python.exe", scripts, counting)
    assert copied == []                                     # unchanged: nothing copied again
    (base / "python.exe").write_bytes(b"exe2, a Python update")
    op.ensure(base / "python.exe", scripts, counting)
    assert copied == [op.COPY] and (scripts / op.COPY).read_bytes().startswith(b"exe2")

    def busy(src, dst):
        raise PermissionError("in use")
    (base / "python312.dll").write_bytes(b"dll2")
    assert op.ensure(base / "python.exe", scripts, busy) == scripts / op.COPY     # (in use: the old one runs)
    shutil.rmtree(scripts)
    scripts.mkdir()
    assert op.ensure(base / "python.exe", scripts, busy) is None
    if sys.platform != "win32":
        assert not op.wanted()
        op.relaunch("unhindered", [])                       # (nothing happens: no exit)


def check_gesture_plans():
    """One gesture's training: an expression = centre + slow/fast dot + free (built ones stored for the face model),
    a double / head movement = centre + the four edge marks (no dot), eyes closed = beeps, no dot."""
    from unhindered.gesturetrain import plan
    paces = lambda steps: {p for n, _, p in steps if n != "relax"}
    s, proto, sound = plan("Kiss")
    assert paces(s) == {"centre", "slow", "fast", "free"} and proto == "face_moving" and not sound
    ready = [s[i - 1] for i in range(1, len(s)) if s[i][2] in ("slow", "fast", "free")]     # each new task is
    assert len(ready) == 3 and all(n == "relax" and p == "ready" and secs >= 5 for n, secs, p in ready), s   # told first
    s, proto, _ = plan("Brow_Left_Up")
    assert proto == "gesture_train" and "slow" in paces(s)
    for g in ("Kiss_x2", "Nod", "Flick_Left"):
        s, proto, _ = plan(g)
        assert paces(s) == {"centre", "left", "right", "up", "down"}, (g, paces(s))
        assert proto == ("doubles" if g.endswith("_x2") else "gesture_train")
    s, proto, sound = plan("Eyes_Closed")
    assert sound and "slow" not in paces(s)


CHECKS = [f for n, f in list(globals().items()) if n.startswith("check_")]    # in the order they are written

if __name__ == "__main__":
    failed = skipped = 0
    only = sys.argv[1:]                         # names of checks to run (default: all)
    unknown = set(only) - {c.__name__ for c in CHECKS}
    if unknown:
        sys.exit("no such check: %s" % ", ".join(sorted(unknown)))
    chosen = [c for c in CHECKS if not only or c.__name__ in only]
    for chk in chosen:
        t0 = time.time()
        try:
            chk()
            print("ok    %-24s %5.1f s  %s" % (chk.__name__, time.time() - t0, chk.__doc__.split("\n")[0]))
        except Skip as e:
            skipped += 1
            print("skip  %-24s        %s" % (chk.__name__, e))
        except Exception:
            failed += 1
            print("FAIL  %s\n%s" % (chk.__name__, traceback.format_exc()))
    shutil.rmtree(TMP, ignore_errors=True)
    print("%d of %d checks passed" % (len(chosen) - failed - skipped, len(chosen) - skipped)
          + (" (%d skipped on this system)" % skipped if skipped else ""))
    sys.exit(1 if failed else 0)
