"""What this computer can run: each heavy feature measured on the computer itself, then advice per feature (runs
well / runs with a lighter setting / better switched off), shown at the first start and on the General page, and
printed by `unhindered --benchmark`.

Each part runs in a child process with a time limit: on an old processor a missing instruction ends a process at
once ("illegal instruction"), and a part that ends that way, or takes too long, simply means "not on this computer".
Nothing is recorded or sent: the camera and microphone are not used (a bundled picture of a face and speech made by
the app's own voice are the test input), and the children run inside the network lock as the app does."""
import json
import os
import platform
import subprocess
import sys
import time

PART_TIMEOUT_S = 90             # a part that takes longer than this: "too slow here"
FRAMES = 30                     # pictures timed per camera model (after WARM)
WARM = 5


# ---- the computer ---------------------------------------------------------------------------------------------------

def specs():
    """{cpu, cores, memory_gb, avx, avx2, system}: what the advice starts from (None where it cannot be told)."""
    from .system import PLATFORM, cpu_has_avx
    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()  # (may be limited)
    out = {"system": "%s %s" % (platform.system(), platform.release()), "cores": cores,
           "avx": cpu_has_avx(), "avx2": cpu_has_avx2(), "memory_gb": memory_gb(), "cpu": cpu_name()}
    out["platform"] = PLATFORM
    return out


def cpu_has_avx2(cpuinfo="/proc/cpuinfo"):
    from .system import PLATFORM
    if PLATFORM == "linux":
        try:
            for line in open(cpuinfo, errors="replace"):
                if line.startswith("flags"):
                    return "avx2" in line.split(":", 1)[1].split()
        except OSError:
            return None
        return None
    if PLATFORM == "windows":
        try:
            import ctypes
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))     # PF_AVX2_INSTRUCTIONS_AVAILABLE
        except (AttributeError, OSError):
            return None
    return None


def memory_gb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024 ** 2, 1)
    except OSError:
        pass
    if sys.platform == "win32":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("rest", ctypes.c_ulonglong * 6)]
        m = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return round(m.ullTotalPhys / 1024 ** 3, 1)
    return None


def cpu_name():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return platform.processor() or None


def peak_memory_mb():
    """This process's peak memory use (MB)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("rest", ctypes.c_size_t * 6)]
        c = COUNTERS(cb=ctypes.sizeof(COUNTERS))
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        info = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        info.argtypes = (wintypes.HANDLE, ctypes.POINTER(COUNTERS), wintypes.DWORD)
        info(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return round(c.PeakWorkingSetSize / 1024 ** 2)
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


# ---- the parts (each in its own child process) ----------------------------------------------------------------------

def _frame():
    """A 640 x 480 camera-like picture with the bundled face (NASA's public-domain portrait) in it."""
    import cv2
    import numpy as np
    from pathlib import Path
    face = cv2.imread(str(Path(__file__).parent / "benchdata" / "face.jpg"))
    frame = np.full((480, 640, 3), 120, np.uint8)
    frame[90:390, 170:470] = face
    return frame


def _sustained(fn, n=FRAMES * 3, warm=WARM):
    """ms per call over a run of calls back to back (total / n): what a camera's steady stream costs, including a
    computer that slows down after a moment (a shared or throttled processor), unlike the time of one call."""
    for _ in range(warm):
        fn()
    t = time.perf_counter()
    for _ in range(n):
        fn()
    return round((time.perf_counter() - t) * 1000 / n, 1)


def _times(fn, n=FRAMES, warm=WARM):
    for _ in range(warm):
        fn()
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    out.sort()
    return round(out[len(out) // 2], 1)


def part_face():
    """The face tracker (head pointer, expressions): ms per camera picture."""
    from .system import app_dir
    from .tracker import Tracker
    t = Tracker(app_dir() / "models" / "face_landmarker.task", capture=False)
    frame = _frame()
    found = t.process(frame) is not None or t.landmarks is not None
    return {"ms": _sustained(lambda: t.process(frame)), "found": bool(found)}


def part_hands():
    """The hand recogniser (hand gestures, camera mouse): ms per picture (it runs in its own process in the app)."""
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision
    from .system import app_dir
    rec = vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(app_dir() / "models" / "gesture_recognizer.task")),
        running_mode=vision.RunningMode.VIDEO, num_hands=1))
    import cv2
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(_frame(), cv2.COLOR_BGR2RGB))
    ms = [0]

    def once():
        ms[0] += 34
        rec.recognize_for_video(image, ms[0])
    return {"ms": _sustained(once)}


SPEECH_TEXT = {"en": "This is how reading aloud sounds on this computer. A second sentence follows the first one.",
               "nl": "Zo klinkt voorlezen op deze computer. Een tweede zin volgt op de eerste."}


def _voice():
    from . import speech
    have = speech.installed()
    for lang in ("en", "nl"):
        for v in speech.VOICES[lang]:
            if v in have:
                return lang, v
    return None, None


def part_speech():
    """Read aloud: how much faster than speaking the voice is made (x real time), and the first sentence's wait."""
    from . import speech
    lang, voice = _voice()
    if voice is None:
        return {"missing": True}
    sp = speech.Speaker(voice)
    sp._engine(voice)
    first = speech.sentences(SPEECH_TEXT[lang])[0]
    sp._make("Warm up.", voice, False, 1.0)
    t = time.perf_counter()
    sp._make(first, voice, False, 1.0)
    first_s = time.perf_counter() - t
    made = 0.0
    t = time.perf_counter()
    for s in speech.sentences(SPEECH_TEXT[lang]):
        x, rate = sp._make(s, voice, False, 1.0)
        made += len(x) / rate
    return {"speed": round(made / (time.perf_counter() - t), 1), "first_s": round(first_s, 2)}


def _speech_16k():
    """About 5 s of the app's own voice saying a sentence, at 16 kHz (dictation's input)."""
    import numpy as np
    from . import speech
    lang, voice = _voice()
    sp = speech.Speaker(voice)
    x, rate = [], 22050
    for s in speech.sentences(SPEECH_TEXT[lang]):
        y, rate = sp._make(s, voice, False, 1.0)
        x.append(y)
    x = np.concatenate(x)
    return np.interp(np.arange(0, len(x), rate / 16000), np.arange(len(x)), x).astype(np.float32), lang


def _part_dictation(model):
    from . import dictation
    if model not in dictation.installed() or _voice()[1] is None:
        return {"missing": True}
    samples, lang = _speech_16k()
    dictation.transcribe(samples[:16000], model, lang)              # (loads the model)
    t = time.perf_counter()
    dictation.transcribe(samples, model, lang)
    return {"speed": round(len(samples) / 16000 / (time.perf_counter() - t), 2)}


def part_dictation_base():
    """Dictation with Whisper base (the light model): x real time."""
    return _part_dictation("base")


def part_dictation_small():
    """Dictation with Whisper small (the better model): x real time."""
    return _part_dictation("small")


def _text_picture(w, h):
    import cv2
    import numpy as np
    pic = np.full((h, w, 3), 245, np.uint8)
    lines = ["Save your changes before closing the window.", "Het bestand kon niet worden geopend.",
             "Battery low: plug in your charger soon.", "Zoek een woord of zin in dit document."]
    y = 40
    while y < h - 20:
        for x in range(20, w - 400, 480):
            cv2.putText(pic, lines[(y // 30 + x) % len(lines)], (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (30, 30, 30), 1,
                        cv2.LINE_AA)
        y += 30
    return pic


def part_ocr():
    """Text from the screen: seconds for a picked part and for a whole screen, per installed engine."""
    from . import ocr
    out = {}
    part, whole = _text_picture(600, 160), _text_picture(1920, 1080)
    for engine in ocr.ENGINES:
        if not ocr.installed(engine):
            continue
        ocr.recognise(part, block=True, engine=engine)             # (loads the models)
        t = time.perf_counter()
        ocr.recognise(part, block=True, engine=engine)
        p = time.perf_counter() - t
        t = time.perf_counter()
        ocr.recognise(whole, engine=engine)
        out[engine] = {"part_s": round(p, 2), "screen_s": round(time.perf_counter() - t, 2)}
    return out


def part_words():
    """Word suggestions: ms per typed letter (after the word lists are loaded)."""
    from . import wordpredict
    t = time.perf_counter()
    wordpredict.warm()
    load = time.perf_counter() - t
    typed = ["v", "va", "van", "vanda", "th", "the", "ther", "beca", "becau", "morg"]
    k = [0]

    def once():
        wordpredict.suggestions(typed[k[0] % len(typed)], ctx=None)
        k[0] += 1
    return {"ms": _times(once, 40, 3), "load_s": round(load, 1)}


ILLEGAL_INSTRUCTION = (-4, 132, 0xC000001D, -0x3FFFFFE3)  # (Linux SIGILL as a signal / a shell's code; Windows)


def face_model_runs(timeout=60):
    """Does the face model run on this processor? Tried in a child process (a missing instruction ends only that),
    once per processor and MediaPipe version. Only an illegal instruction counts as "no": any other failure of the
    trial (a refused network lock, a missing file) says nothing about the processor, so the app goes on as usual.
    Definite answers are kept in face-model-check.json."""
    from .system import config_dir
    try:
        from importlib.metadata import version
        mp_version = version("mediapipe")
    except Exception:
        mp_version = "?"
    key = {"cpu": cpu_name(), "mediapipe": mp_version}
    path = config_dir() / "face-model-check.json"
    try:
        kept = json.loads(path.read_text())
        if {k: kept.get(k) for k in key} == key:
            return bool(kept.get("runs"))
    except (OSError, ValueError, AttributeError):
        pass
    got = measure(parts=["face"], timeout=timeout)["face"]
    runs = not got.get("illegal")
    if "ms" not in got and runs:
        return True                             # (not definite: not kept)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(key, runs=runs)))
    except OSError:
        pass
    return runs


PARTS = {"face": part_face, "hands": part_hands, "speech": part_speech, "dictation_base": part_dictation_base,
         "dictation_small": part_dictation_small, "ocr": part_ocr, "words": part_words}


def run_part(name):
    """In the child: one part -> its result as JSON on stdout (+ its peak memory)."""
    from . import netguard
    if netguard.available():
        netguard.install_child()
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    try:
        out = PARTS[name]()
    except Exception as e:                      # (a missing file, a model that does not load here)
        out = {"error": "%s: %s" % (type(e).__name__, e)}
    out["memory_mb"] = peak_memory_mb()
    print("BENCH " + json.dumps(out), flush=True)


def _command(name):
    from .system import FROZEN
    return [sys.executable, "--benchmark-part", name] if FROZEN else [sys.executable, "-m", "unhindered.benchmark",
                                                                         name]


def measure(progress=None, parts=None, timeout=PART_TIMEOUT_S):
    """Every part in its own process -> {"specs": ..., part: result}. progress(name) before each part."""
    from .system import app_dir
    out = {"specs": specs()}
    for name in parts or PARTS:
        if progress:
            progress(name)
        t = time.perf_counter()
        try:
            r = subprocess.run(_command(name), capture_output=True, text=True, timeout=timeout, cwd=str(app_dir()),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            line = next((x for x in r.stdout.splitlines() if x.startswith("BENCH ")), None)
            out[name] = json.loads(line[6:]) if line else {"error": "ended (exit %s)" % r.returncode,
                                                           "illegal": r.returncode in ILLEGAL_INSTRUCTION}
        except subprocess.TimeoutExpired:
            out[name] = {"error": "too slow (over %d s)" % timeout}
        out[name]["took_s"] = round(time.perf_counter() - t, 1)
    return out


# ---- advice ---------------------------------------------------------------------------------------------------------

GOOD, LIGHT, OFF = "good", "lighter", "off"
# Sustained ms per picture. 30 pictures a second give 33 ms each, shared with the hand process, the window and the
# voice: "good" leaves half of that free; "lighter" is the light camera setting at 15 a second with room left.
# Measured on this laptop under cgroup limits (2026-12-23): all cores 7-12 ms; 2 cores at half speed 17;
# 1 core at a quarter 36 (hands 39 / 91).
FACE_GOOD_MS, FACE_LIGHT_MS = 16, 40
HANDS_GOOD_MS, HANDS_LIGHT_MS = 40, 100     # the hand recogniser (its own process: it skips pictures while busy)
HAND_RATE = 15                              # hand pictures a second the hand process gets through (it skips others)
FACE_SHARE, BOTH_SHARE = 0.6, 0.8           # of all cores' time: the face alone / face and hands together
SPEECH_GOOD, SPEECH_LIGHT = 3.0, 1.2        # x real time: reading never waits / waits now and then
DICTATE_OK = 1.5                            # x real time: the text comes soon after speaking
OCR_PART_S, OCR_SCREEN_S = 1.5, 4.0
WORDS_GOOD_MS, WORDS_LIGHT_MS = 60, 250
MEMORY_SMALL_GB = 4.0                       # less than this: the large dictation model is left out


def advice(res):
    """Measurements -> [(feature, level, words)] in a fixed order; levels GOOD / LIGHT / OFF. The words name what to
    choose for LIGHT and OFF (applied by settings_for)."""
    from .i18n import tr
    s = res.get("specs", {})
    out = []
    face = res.get("face", {})
    budget = 1000.0 * max(1, s.get("cores") or 1)          # ms of processor time a second
    ms = face.get("ms")
    # a level by the time per picture, and no higher than the cores can carry (30 a second, the light 15)
    level = None if ms is None else GOOD if ms <= FACE_GOOD_MS and ms * 30 <= FACE_SHARE * budget else \
        LIGHT if ms <= FACE_LIGHT_MS and ms * 15 <= FACE_SHARE * budget else OFF
    if level is None:
        out.append(("head", OFF, tr("The face tracker cannot run on this processor (%s). Keys, switches, sounds and "
                                 "printed markers still work.") % face.get("error", "unknown")))
    elif level == GOOD:
        out.append(("head", GOOD, tr("Head and face tracking: %.0f ms per picture.") % ms))
    elif level == LIGHT:
        out.append(("head", LIGHT, tr("Head and face tracking: %.0f ms per picture: choose the light setting (smaller "
                                   "picture, 15 a second).") % ms))
    else:
        out.append(("head", OFF, tr("Head and face tracking: %.0f ms per picture: too slow to follow your head "
                                 "smoothly.") % ms))
    hands = res.get("hands", {})
    face_load = (ms or 0) * (30 if level == GOOD else 15)
    if "ms" not in hands or out[0][1] == OFF:
        out.append(("hands", OFF, tr("Hand gestures: not on this computer.")))
    elif face_load + hands["ms"] * HAND_RATE > BOTH_SHARE * budget:    # (together they would fill the processor)
        out.append(("hands", OFF, tr("Hand gestures: %.0f ms per picture: together with the face tracker more than "
                                     "this computer's processor can do; switch them off.") % hands["ms"]))
    elif hands["ms"] <= HANDS_GOOD_MS:
        out.append(("hands", GOOD, tr("Hand gestures: %.0f ms per picture.") % hands["ms"]))
    elif hands["ms"] <= HANDS_LIGHT_MS:
        out.append(("hands", LIGHT, tr("Hand gestures: %.0f ms per picture: look for one hand only.") % hands["ms"]))
    else:
        out.append(("hands", OFF, tr("Hand gestures: %.0f ms per picture: too slow; switch them off.") % hands["ms"]))
    sp = res.get("speech", {})
    if "speed" not in sp:
        out.append(("speech", OFF, tr("Read aloud: no voice could be used here.")))
    elif sp["speed"] >= SPEECH_GOOD:
        out.append(("speech", GOOD, tr("Read aloud: %.1fx faster than speaking.") % sp["speed"]))
    elif sp["speed"] >= SPEECH_LIGHT:
        out.append(("speech", LIGHT, tr("Read aloud: %.1fx faster than speaking: long texts may pause between "
                                     "sentences.") % sp["speed"]))
    else:
        out.append(("speech", OFF, tr("Read aloud: slower than speaking (%.1fx).") % sp["speed"]))
    small = res.get("dictation_small", {}).get("speed", 0)
    base = res.get("dictation_base", {}).get("speed", 0)
    if small >= DICTATE_OK and (s.get("memory_gb") or 99) >= MEMORY_SMALL_GB:
        out.append(("dictation", GOOD, tr("Dictation: the better model, %.1fx faster than speaking.") % small))
    elif base >= DICTATE_OK:
        out.append(("dictation", LIGHT, tr("Dictation: use the light model (%.1fx faster than speaking; the better one "
                                        "%s).") % (base, "%.1fx" % small if small else tr("does not run"))))
    else:
        out.append(("dictation", OFF, tr("Dictation: too slow here (%.1fx).") % max(base, small)))
    ocr = res.get("ocr", {})
    if not isinstance(ocr, dict) or not any(isinstance(v, dict) and "part_s" in v for v in ocr.values()):
        out.append(("ocr", OFF, tr("Text from the screen: no OCR engine could run here.")))
    else:
        engines = [(e, v) for e, v in ocr.items() if isinstance(v, dict) and "part_s" in v]
        good = [(e, v) for e, v in engines if v["part_s"] <= OCR_PART_S and v["screen_s"] <= OCR_SCREEN_S]
        best = good[0] if good else min(engines, key=lambda ev: ev[1]["part_s"])
        e, v = best
        level = GOOD if good else LIGHT if v["part_s"] <= OCR_PART_S * 2 else OFF
        out.append(("ocr", level, tr("Text from the screen (%s): %.1f s for a part, %.1f s for a whole screen.")
                    % ("PaddleOCR" if e == "paddle" else "Tesseract", v["part_s"], v["screen_s"])))
    words = res.get("words", {})
    if "ms" not in words:
        out.append(("words", OFF, tr("Word suggestions: could not run here.")))
    else:
        level = GOOD if words["ms"] <= WORDS_GOOD_MS else LIGHT if words["ms"] <= WORDS_LIGHT_MS else OFF
        out.append(("words", level, tr("Word suggestions: %.0f ms per letter.") % words["ms"]))
    out.append(("always", GOOD, tr("Always: the magnifier, the reading ruler, the colour filter, keyboards and "
                                "phrases by keys or switches, braille.")))
    return out


def settings_for(res, adv=None):
    """The app settings that follow the advice: {key: value} (only what needs changing from the defaults)."""
    adv = {k: lvl for k, lvl, _ in (adv or advice(res))}
    out, features = {}, {}
    if adv.get("head") == LIGHT:
        out["performance"] = "old"
    if adv.get("head") == OFF:
        features.update(head_pointer=False, face=False)
    if adv.get("hands") == OFF:
        features["hands"] = False
    if adv.get("hands") == LIGHT:
        out["hand_count"] = 1
    if adv.get("dictation") == LIGHT:
        out["dictate_model"] = "base"
    ocr = res.get("ocr", {})
    good = [e for e, v in ocr.items() if isinstance(v, dict) and v.get("part_s", 99) <= OCR_PART_S
            and v.get("screen_s", 99) <= OCR_SCREEN_S]
    if good and good[0] != "paddle":
        out["ocr_engine"] = good[0]
    if features:
        out["features"] = features
    return out


def text(res):
    """The whole result as plain lines (the command line, the problem report)."""
    s = res.get("specs", {})
    lines = ["Computer: %s, %s cores, %s GB memory, AVX %s, AVX2 %s, %s" % (
        s.get("cpu"), s.get("cores"), s.get("memory_gb"), _yn(s.get("avx")), _yn(s.get("avx2")), s.get("system"))]
    for name in PARTS:
        if name in res:
            lines.append("  %-16s %s" % (name, json.dumps(res[name])))
    lines.append("Advice:")
    for feature, level, words in advice(res):
        lines.append("  [%s] %s" % (level, words))
    return "\n".join(lines)


def _yn(v):
    return "unknown" if v is None else "yes" if v else "no"


if __name__ == "__main__":
    run_part(sys.argv[1])
