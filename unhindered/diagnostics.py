"""A problem report for asking for help: versions, the system, cameras, a few settings and the end of the log, as
plain text the person reads first and then saves or copies. Nothing is sent: the app never does that.

Left out on purpose: what the person can and cannot do (abilities), profile and voice command names, window titles,
recordings. The home folder, the user name and the computer's name are replaced in the text.

More can be added by the person (EXTRA, each a tick box in the report window, off until ticked; the text shown is what
would be saved): the computer in more detail, all settings (texts typed into bindings left out) and longer logs."""
import getpass
import os
import platform
import re
import socket
import time
from pathlib import Path

LOG_LINES = 300         # the end of each log (the current run's and the previous one's)
SETTINGS = ("camera", "camera_turn", "cameras", "output", "mode", "performance", "language", "look", "typeface",
            "text_scale", "head_source", "touchpad", "hand_count", "voice_on", "virtual_camera", "features",
            "colour_filter", "eye_lens", "ruler_on", "ruler_follow", "start_tracking", "tray")
LONG_LOG_LINES = 3000   # with "longer logs" ticked
EXTRA = (("system", "More about this computer (graphics, screens, sound devices, free disk space, the computer "
                    "check's result)"),
         ("settings", "All settings (texts you typed into bindings and the programs per profile left out)"),
         ("logs", "Longer logs (the last 3000 lines of each)"))
PRIVATE = ("abilities", "program_profiles", "predict_skip", "scenarios", "pad_pos", "suggest_pos", "profile",
           "condition", "active_condition", "song_gestures")      # never in it (the person's own names and places)
NAMED = ("pad", "set_profile", "macro")    # actions whose keys are a name the person gave
PACKAGES = ("PySide6", "PySide6-Essentials", "mediapipe", "opencv-contrib-python", "opencv-python", "numpy", "sounddevice", "sherpa-onnx")


def masked(text, home=None, user=None, host=None):
    """text with the home folder as ~, the user name as <user> and the computer's name as <computer>."""
    home = str(home if home is not None else Path.home())
    user = user if user is not None else _safe(getpass.getuser)
    host = host if host is not None else _safe(socket.gethostname)
    if home and home not in ("/", ""):
        text = text.replace(home, "~")
    for word, mark in ((user, "<user>"), (host, "<computer>")):
        if word and len(word) >= 2:
            text = re.sub(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(word), mark, text)
    return text


def _safe(fn, default=""):
    try:
        return fn()
    except Exception:
        return default


def _version(name):
    from importlib import metadata
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _os_name():
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
    except OSError:
        pass
    return platform.platform()


def _cpu():
    name = platform.processor() or ""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                name = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    return name or "unknown"


def _memory_gb():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return "%.1f GB" % (int(line.split()[1]) / 1024 ** 2)
    except OSError:
        pass
    if platform.system() == "Windows":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("rest", ctypes.c_ulonglong * 6)]
        m = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return "%.1f GB" % (m.ullTotalPhys / 1024 ** 3)
    return "unknown"


def _tail(path, n=LOG_LINES):
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return None
    return lines[-n:]


def _run(cmd, timeout=3):
    import subprocess
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def graphics():
    """The graphics adapters' names (Linux: lspci, else the kernel's driver names; Windows: the display class's
    driver descriptions in the registry)."""
    import sys
    if sys.platform.startswith("win"):
        import winreg
        out = []
        key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for i in range(8):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "%s\\%04d" % (key, i)) as k:
                    out.append(winreg.QueryValueEx(k, "DriverDesc")[0])
            except OSError:
                continue
        return out
    found = [line.split(": ", 1)[-1] for line in _run(["lspci"]).splitlines()
             if any(w in line for w in ("VGA compatible", "3D controller", "Display controller"))]
    if not found:
        for d in sorted(Path("/sys/class/drm").glob("card[0-9]")):
            drv = d / "device" / "driver"
            if drv.exists():
                found.append("%s (driver %s)" % (d.name, drv.resolve().name))
    return found


def screens():
    """[text] per screen: size, scaling and refresh rate (from Qt, when the window is running)."""
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.instance() is None:
            return []
        return ["%s: %dx%d, scaled %.2fx, %.0f Hz%s" % (sc.name() or "screen", sc.size().width() * sc.devicePixelRatio(),
                                                        sc.size().height() * sc.devicePixelRatio(), sc.devicePixelRatio(),
                                                        sc.refreshRate(), " (main)" if sc == QGuiApplication.primaryScreen()
                                                        else "") for sc in QGuiApplication.screens()]
    except Exception:
        return []


def sound_devices():
    """[text] per sound device PortAudio sees: name, inputs / outputs, its system (ALSA, WASAPI ...)."""
    try:
        import sounddevice as sd
        apis = [a["name"] for a in sd.query_hostapis()]
        return ["%s (in %d, out %d, %s)" % (d["name"], d["max_input_channels"], d["max_output_channels"],
                                           apis[d["hostapi"]] if d["hostapi"] < len(apis) else "?")
                for d in sd.query_devices()]
    except Exception:
        return []


def clean_settings(cfg):
    """All settings, without what can hold the person's own words: typed texts, commands and names in bindings (shown
    as "(text left out)", "(a name)", "Say:(a word)"), the programs per profile and the other PRIVATE keys."""
    from .bindings import OPTION_ACTIONS
    out = {}
    for k, v in sorted(cfg.items()):
        if k in PRIVATE:
            continue
        if k == "bindings":
            v = [dict(b, trigger=re.sub(r"Say:[^>+@]+?(?=_x\d|[>+@]|$)", "Say:(a word)", b.get("trigger") or ""),
                      keys="(text left out)" if b.get("action") in OPTION_ACTIONS or b.get("action") in NAMED
                      else b.get("keys", ""), name="(a name)" if b.get("name") else "") for b in (v or [])]
        out[k] = v
    return out


def report(cfg, log=None, extra=None, more=()):
    """The report as text. cfg: the settings (app + profile); log: the log file (default: the app's); more: the
    EXTRA parts the person ticked."""
    from . import __version__, system
    from .config import CALIBRATION
    log = Path(log) if log is not None else system.cache_dir() / "unhindered.log"
    out = ["Unhindered problem report, %s" % time.strftime("%Y-%m-%d %H:%M"),
           "Read it before you send it. Nothing was sent: you choose what to do with it.",
           "Added by you: %s" % (", ".join(k for k, _ in EXTRA if k in more) or "nothing"), ""]
    add = lambda k, v: out.append("%-22s %s" % (k + ":", v))      # noqa: E731
    out.append("== Program")
    add("Version", __version__ + (" (installed)" if system.FROZEN else " (from source)"))
    add("Python", platform.python_version())
    for name in PACKAGES:
        v = _version(name)
        if v:
            add(name, v)
    out += ["", "== Computer"]
    add("System", _os_name())
    add("Kernel / build", platform.release())
    add("Desktop", "%s, %s" % (os.environ.get("XDG_CURRENT_DESKTOP") or "-", os.environ.get("XDG_SESSION_TYPE") or "-"))
    add("Processor", _cpu())
    add("Cores", os.cpu_count())
    add("AVX (needed)", "yes" if _safe(system.cpu_has_avx, None) else "no or unknown")
    add("Memory", _memory_gb())
    if "system" in more:
        from . import benchmark
        add("AVX2", {True: "yes", False: "no"}.get(_safe(benchmark.cpu_has_avx2, None), "unknown"))
        add("Python program", "%s (%s)" % (platform.python_implementation(), platform.architecture()[0]))
        add("Qt platform", os.environ.get("QT_QPA_PLATFORM") or "default")
        for g in _safe(graphics, []) or ["unknown"]:
            add("Graphics", g)
        for sc in screens():
            add("Screen", sc)
        try:
            import shutil
            free = shutil.disk_usage(system.config_dir().parent if system.config_dir().parent.exists() else Path.home())
            add("Free disk space", "%.1f of %.1f GB" % (free.free / 1024 ** 3, free.total / 1024 ** 3))
        except OSError:
            pass
        bench = cfg.get("benchmark") or ""
        add("Computer check", bench if bench else "not run (General page: What this computer can run)")
        out += ["", "== Sound devices"]
        out += ["  " + d for d in sound_devices()] or ["  none found"]
    out += ["", "== Cameras"]
    cams = _safe(system.cameras, None) if system.PLATFORM in ("linux", "windows") else None   # (elsewhere numbered guesses)
    if cams:
        for i, name in cams:
            out.append("  %s: %s" % (i, name))
    else:
        out.append("  (the list is only available on Linux)" if cams is None else "  none found")
    if "settings" in more:
        import json
        out += ["", "== Settings (all; texts you typed left out)"]
        for k, v in clean_settings(cfg).items():
            add(k, json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
    else:
        out += ["", "== Settings (a selection)"]
        for k in SETTINGS:
            if k in cfg:
                add(k, cfg[k])
        add("bindings", len(cfg.get("bindings") or []))
    add("calibrated", "yes" if CALIBRATION.exists() else "no")
    for k, v in (extra or {}).items():
        add(k, v)
    crash = _tail(log.with_name("unhindered-crash.log"), 80)
    if crash:                                   # (a packaged app that could not start writes it)
        out += ["", "== The last failed start"] + crash
    n = LONG_LOG_LINES if "logs" in more else LOG_LINES
    for title, path in (("This run's log", log), ("The previous run's log", log.with_name(log.name + ".1"))):
        lines = _tail(path, n)
        out += ["", "== %s (the last %d lines)" % (title, n)]
        out += lines if lines is not None else ["  (none)"]
    return masked("\n".join(str(x) for x in out)) + "\n"
