"""What differs per operating system, in one place (groundwork for Windows 11 and macOS support). Step 1: folders. On
Linux the folders are exactly the ones used before (XDG, ~/.config, ~/.cache, ~/.local/share); Windows and macOS get
their usual places. The input/output parts (virtual mouse, keys, hotkey, magnifier, screen lock, network lock) are
built per system (platforms/).
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# OpenCV's wait for a Linux camera that sends nothing (default 10 s): a stuck camera (e.g. two pictures of one
# Logitech BRIO opened at once) then lets go within seconds when the tracker stops (the name is in this OpenCV build;
# its effect on a stuck camera is not measured). Set before any camera is opened; a value already set is kept.
os.environ.setdefault("OPENCV_VIDEOIO_V4L_SELECT_TIMEOUT", "3")

if os.environ.get("UNHINDERED_PLATFORM"):       # tests: check the wiring of another system on this machine
    PLATFORM = os.environ["UNHINDERED_PLATFORM"]
elif sys.platform.startswith("win"):
    PLATFORM = "windows"
elif sys.platform == "darwin":
    PLATFORM = "mac"
else:
    PLATFORM = "linux"
APP = "unhindered"
FROZEN = bool(getattr(sys, "frozen", False))     # a packaged app (PyInstaller): one program file, no "python -m"


def app_dir():
    """Where the app's own files are (models/, the unhindered package): the project folder from source, the
    unpacked bundle when packaged."""
    return Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent


def process_alive(pid):
    """Whether a process with this id still runs (Windows: os.kill(pid, 0) would send Ctrl+C there)."""
    if PLATFORM == "windows":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, int(pid))         # SYNCHRONIZE
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102         # WAIT_TIMEOUT: not ended yet
        finally:
            k.CloseHandle(h)
    try:
        os.kill(int(pid), 0)                    # (signal 0: only asks)
    except ProcessLookupError:
        return False
    except PermissionError:                     # (another user's process with that id)
        return True
    try:                                        # ended but not yet collected by its parent (a zombie): ended
        stat = Path("/proc/%d/stat" % int(pid)).read_text()
        return stat.rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def self_command(*args):
    """The command that starts this app again with these arguments (full-screen recordings, autostart)."""
    return [sys.executable, *args] if FROZEN else [sys.executable, "-m", "unhindered", *args]


def _env(name, default):
    v = os.environ.get(name)
    return Path(v) if v else default


def config_dir():
    """Settings, profiles, calibration, face model, voice commands, pads."""
    if PLATFORM == "windows":
        return _env("APPDATA", Path.home() / "AppData" / "Roaming") / APP
    if PLATFORM == "mac":
        return Path.home() / "Library" / "Application Support" / APP
    return _env("XDG_CONFIG_HOME", Path.home() / ".config") / APP


def cache_dir():
    """The log (unhindered.log). On Linux ~/.cache itself."""
    if PLATFORM == "windows":
        return _env("LOCALAPPDATA", Path.home() / "AppData" / "Local") / APP
    if PLATFORM == "mac":
        return Path.home() / "Library" / "Logs" / APP
    return _env("XDG_CACHE_HOME", Path.home() / ".cache")


OLD_APP = "headtracker"                  # the app's former name: its folders are taken over once (migrate)


def migrate():
    """First start under the new name: the former app's folders are taken over. Settings (small) are copied, so the
    old ones stay as a backup; data (recordings, models: can be gigabytes) is moved. Nothing happens when the new
    folders already exist. Returns what was done (lines for the log)."""
    import shutil
    done = []
    old_name = lambda p: p.with_name(OLD_APP)              # noqa: E731
    cfg, data = config_dir(), data_dir()
    if not cfg.exists() and old_name(cfg).is_dir():
        shutil.copytree(old_name(cfg), cfg)
        done.append("settings copied from %s" % old_name(cfg))
    if data != cfg and not data.exists() and old_name(data).is_dir():
        old_name(data).rename(data)
        done.append("data moved from %s" % old_name(data))
    return done


def data_dir():
    """Recordings (sessions), gaze tests, the click log, downloaded models."""
    if PLATFORM == "windows":
        return _env("LOCALAPPDATA", Path.home() / "AppData" / "Local") / APP
    if PLATFORM == "mac":
        return Path.home() / "Library" / "Application Support" / APP
    return _env("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP


def autostart_file():
    """Where "start with the computer" puts its entry (Linux: an XDG autostart .desktop file); None = not a file on
    this system (Windows: a value under RUN_KEY)."""
    if PLATFORM == "linux":
        return _env("XDG_CONFIG_HOME", Path.home() / ".config") / "autostart" / "unhindered.desktop"
    return None


RUN_NAME = "Unhindered"
# Windows: the person's own login programs (checks point it elsewhere, as they do the folders)
RUN_KEY = os.environ.get("UNHINDERED_RUN_KEY") or r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_supported():
    return PLATFORM in ("linux", "windows")


def autostart_command(here):
    """The command that starts the app hidden in the panel at login. From source on Windows a login entry has no
    working folder, so the project folder goes into the command."""
    if PLATFORM == "windows" and not FROZEN:
        from .ownpython import path
        code = ("import sys, runpy; sys.path.insert(0, r'%s'); runpy.run_module('unhindered', run_name='__main__', "
                "alter_sys=True)" % here)
        own = path()                            # (the copy the firewall rule names: no second start under it)
        return [str(own) if own.exists() else sys.executable, "-c", code, "--tray"]
    return self_command("--tray")


def set_autostart(on, here, key=None):
    """Start (hidden in the panel) at login, or not. key: another registry key (checks; Windows)."""
    command = autostart_command(here)
    if PLATFORM == "windows":
        import subprocess
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key or RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return
    path = autostart_file()
    if path is None:
        return
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Desktop Entry]\nType=Application\nName=Unhindered\nComment=Head and hand tracking "
                        "(local only), started hidden in the panel\nExec=%s\nPath=%s\n"
                        "Icon=unhindered\nTerminal=false\nX-GNOME-Autostart-enabled=true\n"
                        % (" ".join('"%s"' % a for a in command), here))
    else:
        path.unlink(missing_ok=True)


def runtime_dir():
    """Small files the tracker and the app share while running (pid, state, live values). Linux: the user's own
    runtime folder ($XDG_RUNTIME_DIR, only theirs: another account cannot put files there or replace these), else
    /tmp; elsewhere the user's temp folder. UNHINDERED_RUNTIME_DIR: another folder (checks)."""
    if os.environ.get("UNHINDERED_RUNTIME_DIR"):
        return Path(os.environ["UNHINDERED_RUNTIME_DIR"])
    if PLATFORM == "linux":
        own = os.environ.get("XDG_RUNTIME_DIR")
        try:
            if own and Path(own).is_dir() and Path(own).stat().st_uid == os.getuid():
                return Path(own)
        except OSError:
            pass
        return Path("/tmp")
    return Path(tempfile.gettempdir())


def user_id():
    """A number per user, for the one-app-per-user socket name."""
    if hasattr(os, "getuid"):
        return os.getuid()
    import getpass
    import zlib
    return zlib.crc32(getpass.getuser().encode()) & 0xFFFF


def is_unhindered(pid):
    """Is process pid an Unhindered (pid files can be stale)? Linux: its command line; Windows: its program
    (unhindered.exe, or from source the interpreter copy unhindered-python.exe it runs under); elsewhere: False."""
    if PLATFORM == "windows" and sys.platform == "win32":
        import ctypes
        names = _windows_process(ctypes.windll.kernel32, pid) or ()
        return bool({"unhindered", "unhindered-python"} & set(names))
    try:
        proc = Path("/proc/%d" % pid)
        return proc.stat().st_uid == os.getuid() and "unhindered" in (proc / "cmdline").read_text()
    except OSError:                             # (gone; and never another user's process)
        return False


def camera_apis(platform=None):
    """OpenCV camera backends to try, in order (names of cv2 constants): Linux V4L2; Windows DirectShow (works with
    old webcams too), then Media Foundation; macOS AVFoundation. Both Windows ones gave ~30 fps in a Windows 11 VM."""
    return {"linux": ("CAP_V4L2",), "windows": ("CAP_DSHOW", "CAP_MSMF"),
            "mac": ("CAP_AVFOUNDATION",)}.get(platform or PLATFORM, ("CAP_ANY",))


def open_camera(index):
    """An opened camera (cv2.VideoCapture, or openni.Capture for a depth camera's number); RuntimeError when it
    cannot be opened, saying why."""
    from . import openni
    if openni.ours(index):
        cap = openni.Capture(index)
        if cap.isOpened():
            return cap
        cap.release()
        raise RuntimeError("camera %s could not be opened: %s" % (index, cap.error))
    import cv2
    for api in camera_apis():
        cap = cv2.VideoCapture(index, getattr(cv2, api))
        if cap.isOpened():
            return cap
    raise RuntimeError("camera %s could not be opened%s" % (index, camera_busy_text(index)))


def camera_name(i):
    from . import openni
    if openni.ours(i):
        return "depth camera %d" % i
    if PLATFORM == "windows":
        return dict(cameras()).get(i, "camera %d" % i)
    return "/dev/video%d" % i if PLATFORM == "linux" else "camera %d" % i


def _windows_cameras():
    """[(name, device path)] in the order of the camera numbers; [] when Windows does not say."""
    if sys.platform != "win32":
        return []
    from .platforms import winshell
    try:
        return winshell.cameras()
    except (OSError, AttributeError):
        return []


V4L2_CID_EXPOSURE_AUTO_PRIORITY = 0x009a0903
VIDIOC_S_CTRL = 0xC008561C


def steady_frame_rate(index, dev="/dev/video%d"):
    """Keep a camera at its full frame rate in dim light: switches off its "exposure priority" (with it on, webcams
    such as the Logitech C920 and BRIO lengthen the exposure in dim light and halve the frame rate, 30 -> 15). The
    picture gets darker/grainier instead. True when set; False when the camera has no such control or not Linux."""
    if PLATFORM != "linux":
        return False
    import fcntl
    import os
    import struct
    try:
        fd = os.open(dev % int(index), os.O_RDWR | os.O_NONBLOCK)
    except (OSError, ValueError, TypeError):
        return False
    try:
        fcntl.ioctl(fd, VIDIOC_S_CTRL, struct.pack("Ii", V4L2_CID_EXPOSURE_AUTO_PRIORITY, 0))
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


MODELS_OFF = False      # set when MediaPipe's models cannot run on this processor: nothing in this process makes one
FACE_MODEL_FAILS = ("the face tracker (MediaPipe) cannot run on this computer's processor: head and face tracking "
                    "and hand gestures are off; keys, switches, sounds and printed markers still work")


def cpu_has_avx(cpuinfo="/proc/cpuinfo"):
    """Does the processor have AVX? True / False, or None when it cannot be told. MediaPipe 1.5 runs without it
    (measured: a VM with AVX taken away), older versions ended the program; without it the face model is first
    tried in a separate process (benchmark.face_model_runs)."""
    if PLATFORM == "linux":
        try:
            for line in Path(cpuinfo).read_text(errors="replace").splitlines():
                if line.startswith("flags"):
                    return "avx" in line.split(":", 1)[1].split()
        except OSError:
            return None
        return None
    if PLATFORM == "windows":
        try:
            import ctypes
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(39))     # PF_AVX_INSTRUCTIONS_AVAILABLE
        except (AttributeError, OSError):
            return None
    return None


WEBCAM_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"


def windows_camera_users(entries=None):
    """Windows: the programs using a camera now ([(0, name)]; Windows does not say which camera). Windows keeps per
    program when it last started and stopped using the camera (Settings, Privacy, Camera reads the same): a start
    without a stop yet = in use now. entries: [(key path, start, stop)] (read from the registry when None)."""
    if entries is None:
        entries = _webcam_entries()
    out = []
    for path, start, stop in entries:
        if start and not stop:
            name = path.replace("#", "\\").rsplit("\\", 1)[-1]   # (programs outside the Store: their path, \ as #)
            name = name[:-4] if name.lower().endswith(".exe") else name.split("_")[0]
            if name and name.lower() not in ("python", "pythonw", "unhindered"):
                out.append((0, name))
    return out


def _webcam_entries():
    try:
        import winreg
    except ImportError:
        return []
    out = []

    def walk(path):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if sub == "NonPackaged":
                    walk(path + "\\" + sub)
                    continue
                try:
                    with winreg.OpenKey(k, sub) as s:
                        start = winreg.QueryValueEx(s, "LastUsedTimeStart")[0]
                        stop = winreg.QueryValueEx(s, "LastUsedTimeStop")[0]
                    out.append((sub, start, stop))
                except OSError:
                    continue
    walk(WEBCAM_KEY)
    return out


def wayland(env=None):
    """Whether this desktop session is Wayland (Ubuntu's default): programs may not move the pointer, read where it
    is, look at the screen or see other programs' windows there; what still works goes other ways."""
    env = os.environ if env is None else env
    return PLATFORM == "linux" and (env.get("XDG_SESSION_TYPE") == "wayland" or bool(env.get("WAYLAND_DISPLAY")))


def desktop(env=None):
    """The Linux desktop running now, lower case: "cinnamon", "mate", "xfce", "gnome", "kde" ... ("" = unknown).
    From XDG_CURRENT_DESKTOP ("X-Cinnamon", "ubuntu:GNOME"). Programs of other desktops are often installed as well
    (Linux Mint installs Cinnamon's screensaver and settings in its MATE and Xfce editions): ask this, not what is
    installed."""
    env = os.environ if env is None else env
    names = [n.lower().removeprefix("x-") for n in (env.get("XDG_CURRENT_DESKTOP") or "").split(":")]
    for n in names:
        for known in ("cinnamon", "mate", "xfce", "gnome", "kde", "lxqt", "budgie", "unity"):
            if n.startswith(known):
                return known
    return names[0] if names and names[0] else ""


SCREEN_READERS = ("orca",)       # Linux screen reader programs (their process name)


def screen_reader_running(proc="/proc", status=None):
    """Whether a screen reader runs: Windows asks the system (SPI_GETSCREENREADER, set by NVDA, Narrator);
    Linux the desktop's flag (org.a11y.Status ScreenReaderEnabled) or a screen reader's process (Orca started by
    hand leaves the flag off)."""
    if PLATFORM == "windows":
        import ctypes
        on = ctypes.c_int(0)
        ctypes.windll.user32.SystemParametersInfoW(0x0046, 0, ctypes.byref(on), 0)
        return bool(on.value)
    if PLATFORM != "linux":
        return False
    if status is None:
        try:
            out = subprocess.run(["dbus-send", "--session", "--print-reply=literal", "--dest=org.a11y.Bus",
                                  "/org/a11y/bus", "org.freedesktop.DBus.Properties.Get", "string:org.a11y.Status",
                                  "string:ScreenReaderEnabled"], capture_output=True, text=True, timeout=1).stdout
            status = "true" in out
        except (OSError, subprocess.SubprocessError):
            status = False
    if status:
        return True
    try:
        names = os.listdir(proc)
    except OSError:
        return False
    for pid in names:
        if pid.isdigit():
            try:
                with open(os.path.join(proc, pid, "comm")) as f:
                    if f.read().strip() in SCREEN_READERS:
                        return True
            except OSError:
                continue
    return False


def camera_users(index, proc="/proc", dev="/dev/video%d"):
    """The other programs that have a camera open now: [(pid, name)] (Linux: their open files in /proc; only the
    person's own programs can be seen, which is where a meeting or camera app runs). Windows: the programs using
    any camera now (pid 0: not known). Empty elsewhere."""
    if PLATFORM == "windows":
        return windows_camera_users()
    if PLATFORM != "linux":
        return []
    import os
    try:
        target = dev % int(index)
    except (TypeError, ValueError):
        return []
    out = []
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit() and int(p) != os.getpid()]
    except OSError:
        return []
    for pid in pids:
        try:
            fds = os.listdir("%s/%s/fd" % (proc, pid))
        except OSError:
            continue                            # (someone else's program, or gone)
        for fd in fds:
            try:
                if os.readlink("%s/%s/fd/%s" % (proc, pid, fd)) == target:
                    name = Path("%s/%s/comm" % (proc, pid)).read_text().strip()
                    try:                        # (a Python program: say which one, e.g. another Unhindered)
                        if "unhindered" in Path("%s/%s/cmdline" % (proc, pid)).read_text():
                            name = "Unhindered"
                    except OSError:
                        pass
                    out.append((int(pid), name))
                    break
            except OSError:
                continue
    return out


def camera_busy_text(index):
    """" (in use by cheese)" for an error message, or " (covered or in use?)" when no program is seen."""
    users = camera_users(index)
    if users:
        return " (in use by %s)" % ", ".join(("%s, process %d" % (name, pid)) if pid else name for pid, name in users)
    return " (covered or in use?)"


def camera_identity(index, found=None):
    """What a camera is, apart from its number: its listed name without the "(/dev/videoN)" (None when unknown).
    A camera plugged in again may get another number; this finds it back (find_camera)."""
    for i, name in (found if found is not None else cameras()):
        if i == index:
            if PLATFORM == "windows":
                return re.sub(r"\s*\(\d+\)$", "", name) if not name.startswith("camera ") else None
            return re.sub(r"\s*\(/dev/video\d+\)$", "", name) if PLATFORM == "linux" else None
    return None


def find_camera(identity, found=None, skip=()):
    """The number of the camera with this identity (camera_identity), or None (also when unknown or ambiguous)."""
    if not identity:
        return None
    hits = [i for i, _ in (found if found is not None else cameras())
            if i not in skip and camera_identity(i, found if found is not None else None) == identity]
    return hits[0] if len(hits) == 1 else None


def camera_device(index, root="/sys/class/video4linux"):
    """The physical device a camera belongs to (Linux: its USB device), or None when unknown. Two cameras of one
    device (e.g. the Logitech BRIO's colour and infrared cameras) cannot always give pictures at the same time: the
    BRIO streams only one of them (measured)."""
    if PLATFORM == "windows":
        them = _windows_cameras()
        path = them[index][1] if isinstance(index, int) and 0 <= index < len(them) else ""
        return re.sub(r"&mi_[0-9a-f]+#[^#]*", "", path.lower()) or None      # (two parts of one device: "&mi_00", "&mi_02")
    if PLATFORM != "linux":
        return None
    from . import openni
    if openni.ours(index):
        return openni.device_of(index)
    try:
        path = Path(root, "video%d" % int(index), "device").resolve()
    except (OSError, ValueError, TypeError):
        return None
    if not path.exists():
        return None
    return str(path.parent) if ":" in path.name else str(path)     # (an interface "2-2:1.0" -> its device "2-2")


VIDIOC_QUERYCAP = (2 << 30) | (104 << 16) | (ord("V") << 8) | 0
VIDIOC_ENUM_FMT = (3 << 30) | (64 << 16) | (ord("V") << 8) | 2
CAP_VIDEO_CAPTURE = 0x1
GREY = int.from_bytes(b"GREY", "little")


def cameras(root="/sys/class/video4linux", dev="/dev"):
    """[(index, shown name)] of the cameras to pick from. Linux: the devices that give pictures, by their name, an
    infrared camera (greyscale only) marked as such; left out: a camera's extra data channels (e.g. the Logitech BRIO
    has four devices: colour, infrared and a data channel for each) and Unhindered's own virtual camera. Only asks the
    devices what they are (no picture is taken). Other systems: cameras 0-5 by number."""
    from .i18n import tr
    if PLATFORM == "windows":
        them = _windows_cameras()
        if them:
            from .virtualcam import OBS_LABEL   # (where Unhindered sends its picture to meetings: not a webcam)
            return [(i, "%s%s (%d)" % (name, tr(" — Unhindered's meeting camera") if name == OBS_LABEL else "", i))
                    for i, (name, _) in enumerate(them)]
        return [(i, "camera %d" % i) for i in range(6)]
    if PLATFORM != "linux":
        return [(i, camera_name(i)) for i in range(6)]
    import fcntl
    import struct
    from .virtualcam import LABEL
    out = []
    for d in sorted(Path(root).glob("video*"), key=lambda p: int(p.name[5:]) if p.name[5:].isdigit() else 999):
        if not d.name[5:].isdigit():
            continue
        try:
            name = (d / "name").read_text().strip()
        except OSError:
            continue
        if name == LABEL:
            continue
        try:
            fd = os.open("%s/%s" % (dev, d.name), os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            cap = bytearray(104)
            fcntl.ioctl(fd, VIDIOC_QUERYCAP, cap)
            device_caps = struct.unpack_from("<I", cap, 88)[0]
            if not device_caps & CAP_VIDEO_CAPTURE:
                continue                        # (a data channel: no pictures)
            fmt = bytearray(struct.pack("<II", 0, 1).ljust(64, b"\0"))
            infrared = False
            try:
                fcntl.ioctl(fd, VIDIOC_ENUM_FMT, fmt)
                infrared = struct.unpack_from("<I", fmt, 44)[0] == GREY
            except OSError:
                pass
        except OSError:
            continue
        finally:
            os.close(fd)
        short = name.split(":")[0].strip()      # ("HP TrueVision HD Camera: HP Tru" -> the part before ":")
        out.append((int(d.name[5:]), "%s%s (%s)" % (short, tr(" — infrared") if infrared else "", "/dev/" + d.name)))
    if root == "/sys/class/video4linux":       # (depth cameras without a /dev/video: ASUS Xtion ...)
        from . import openni
        out += openni.cameras()
    return out


def backend():
    """The input/output parts of this system (virtual mouse and keys, pointer/screen, hotkey and typing, magnifier,
    screen lock): None on Linux (the modules' own Linux code is used), else platforms.windows / platforms.mac."""
    if PLATFORM == "linux":
        return None
    from . import platforms
    return platforms.load(PLATFORM)


def _pactl_json(what):
    import json
    import subprocess
    try:
        r = subprocess.run(["pactl", "-f", "json", "list", what], capture_output=True, text=True, timeout=3)
        return json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def sound_sources():
    """Microphones of the sound system (PipeWire/PulseAudio on Linux), [(name, readable name)]; monitors left out.
    Opened through PortAudio's "pulse" device with PULSE_SOURCE=name (voice.Listener)."""
    if PLATFORM != "linux":
        return []
    return [(s["name"], "Microphone noise reduced (unhindered)" if s["name"] == NS_SOURCE else
             (s.get("description") or s["name"])) for s in _pactl_json("sources")
            if s.get("monitor_of_sink") in (None, "n/a") and not s["name"].endswith(".monitor")]


def headsets_without_mic():
    """Bluetooth headsets connected in a music-only mode (A2DP: no microphone) whose headset mode (HFP) has one:
    [(card name, readable name, headset profile)]. (Example: a Fairbuds XL headset could not be picked as
    a microphone: connected as A2DP, which has no microphone.)"""
    if PLATFORM != "linux":
        return []
    out = []
    for card in _pactl_json("cards"):
        if not card.get("name", "").startswith("bluez_card."):
            continue
        profiles = card.get("profiles") or {}
        active = profiles.get(card.get("active_profile"), {})
        if active.get("sources", 0) == 0 and any(p.get("sources", 0) > 0 for p in profiles.values()):
            props = card.get("properties") or {}
            best = max((n for n, p in profiles.items() if p.get("sources", 0) > 0 and p.get("available", "yes") != "no"),
                       key=lambda n: profiles[n].get("priority", 0), default=None)
            if best:
                out.append((card["name"], props.get("device.description") or props.get("device.alias") or card["name"], best))
    return out


def use_headset_mic(card, profile):
    """Switch a Bluetooth headset to its headset mode (microphone on, music in lower quality). True if it worked."""
    import subprocess
    try:
        return subprocess.run(["pactl", "set-card-profile", card, profile], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


NS_SOURCE = "unhindered_noise_reduced"


def noise_mic_modules():
    """The sound system's module numbers of our noise-reduced microphone (cleanmic.py; also of the echo-cancel
    module that earlier versions made), the last one made first."""
    import subprocess
    if PLATFORM != "linux":
        return []
    try:
        out = subprocess.run(["pactl", "list", "short", "modules"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.split()[0] for line in out.splitlines() if NS_SOURCE in line][::-1]


def noise_mic_remove():
    """-> None, or what went wrong."""
    import subprocess
    err = None
    for m in noise_mic_modules():
        try:
            r = subprocess.run(["pactl", "unload-module", m], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            return str(e)
        if r.returncode != 0:
            err = r.stderr.strip() or "pactl failed"
    return err


TERMINALS = ("kitty", "alacritty", "tilix", "konsole", "guake", "tilda", "yakuake", "wezterm", "foot", "kgx",
             "ptyxis", "st", "st-256color", "urxvt", "rxvt", "terminology", "hyper", "blackbox", "terminator",
             "cmd", "conhost", "openconsole", "powershell", "pwsh", "mintty", "wsl", "bash", "putty")   # (Windows)


def _run_text(cmd):
    import subprocess
    return subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout


def focused_window(run=None):
    """The window that has the keyboard: an X window id ("0x...") on Linux, a window handle on Windows; None when
    unknown."""
    import subprocess
    if PLATFORM == "windows":
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow() or None
    if PLATFORM != "linux":
        return None
    try:
        out = (run or _run_text)(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
        win = out.split("#", 1)[1].split(",")[0].strip()    # (Xfce adds a second value: "# 0x3600012, 0x0")
        return win if win.startswith("0x") and int(win, 16) != 0 else None
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


def activate_window(win, run=None):
    """Give a window (from focused_window) the keyboard again. -> True when asked (whether the desktop allows it
    is up to the desktop)."""
    import shutil
    import subprocess
    if win is None:
        return False
    if PLATFORM == "windows":
        import ctypes
        return bool(ctypes.windll.user32.SetForegroundWindow(win))
    if PLATFORM != "linux" or (run is None and not shutil.which("wmctrl")):
        return False
    try:
        (run or _run_text)(["wmctrl", "-i", "-a", str(win)])     # (EWMH: the window manager raises and focuses it)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def front_full_screen(run=None):
    """Whether the window that has the keyboard fills the screen (a game, a video, a presentation): X11's
    _NET_WM_STATE_FULLSCREEN; Windows: the window covers its whole monitor. False when unknown (Wayland)."""
    import subprocess
    if PLATFORM == "windows":
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        win = user32.GetForegroundWindow()
        if not win or win in (user32.GetDesktopWindow(), user32.GetShellWindow()):
            return False

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]
        rect, info = wintypes.RECT(), MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetWindowRect(win, ctypes.byref(rect)) or not user32.GetMonitorInfoW(
                user32.MonitorFromWindow(win, 2), ctypes.byref(info)):
            return False
        m = info.rcMonitor
        return (rect.left, rect.top, rect.right, rect.bottom) == (m.left, m.top, m.right, m.bottom)
    if PLATFORM != "linux":
        return False
    run = run or _run_text
    try:
        win = focused_window(run)
        return win is not None and "_NET_WM_STATE_FULLSCREEN" in run(["xprop", "-id", win, "_NET_WM_STATE"])
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def focused_window_class(run=None):
    """WM_CLASS of the window that has the keyboard (Linux X11, read with xprop), lower case; None when unknown."""
    import subprocess
    run = run or _run_text
    if PLATFORM != "linux":
        return None
    try:
        win = focused_window(run)
        if win is None:
            return None
        out = run(["xprop", "-id", win, "WM_CLASS"])
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None
    if "=" not in out:
        return None
    return " ".join(p.strip().strip('"') for p in out.split("=", 1)[1].split(",")).lower()


def _xprop_value(line):
    """The text of an xprop string line ('NAME(UTF8_STRING) = "a \\"b\\""' -> 'a "b"')."""
    v = line.split("=", 1)[1].strip()
    if v.startswith('"') and v.endswith('"'):
        v = v[1:-1]
    return v.replace('\\"', '"').replace("\\\\", "\\")


def _window(run, win):
    """(names, title) of an X window: WM_CLASS lower case (instance, class) and its title; (None, "") if unknown."""
    import subprocess
    try:
        out = run(["xprop", "-id", win, "WM_CLASS", "_NET_WM_NAME", "WM_NAME"])
    except (OSError, subprocess.SubprocessError):
        return None, ""
    names, title = None, ""
    for line in out.splitlines():
        if line.startswith("WM_CLASS") and "=" in line:
            names = tuple(n for n in (p.strip().strip('"').lower() for p in line.split("=", 1)[1].split('",')) if n)
        elif line.startswith("_NET_WM_NAME") and "=" in line:
            title = _xprop_value(line)
        elif line.startswith("WM_NAME") and "=" in line and not title:
            title = _xprop_value(line)
    return names or None, title


FRONT = None   # Wayland: a callable giving the window in front ((names,), title), set by the app (caret.ActiveWindow)
WINDOWS = None  # Wayland: a callable giving the open windows [((names,), title)] (caret.ActiveWindow.windows)


def focused_info(run=None):
    """(program names, window title) of the window that has the keyboard; (None, "") when unknown. Names as
    focused_program(); the title only in memory (it can say what someone is reading or writing). On Wayland from
    the accessibility interface (FRONT), since the desktop does not tell it."""
    import subprocess
    if PLATFORM == "windows":
        return _windows_info()
    if PLATFORM != "linux":
        return None, ""
    if FRONT is not None and wayland():
        return FRONT()
    run = run or _run_text
    try:
        win = focused_window(run)
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None, ""
    return _window(run, win) if win is not None else (None, "")


def focused_program(run=None):
    """The program that has the keyboard, as lower-case names to match on: Linux X11 its WM_CLASS (instance and
    class, e.g. ("navigator", "firefox")), Windows its program file name without .exe (("anki",)). The last name is
    the one to show. None when unknown (Wayland, no xprop, the desktop itself)."""
    return focused_info(run)[0]


def open_windows(run=None):
    """The windows open now: [(program names, title)] in window order; [] when unknown (Linux X11: xprop; Windows:
    the visible top-level windows)."""
    import subprocess
    if PLATFORM == "windows":
        return _windows_open()
    if PLATFORM != "linux":
        return []
    if WINDOWS is not None and wayland():
        return WINDOWS()
    run = run or _run_text
    try:
        ids = run(["xprop", "-root", "_NET_CLIENT_LIST"]).split("#", 1)[1].replace(",", " ").split()
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return []
    out = []
    for win in ids:
        names, title = _window(run, win)
        if names:
            out.append((names, title))
    return out


def open_programs(run=None):
    """The programs with a window open now (each once, in window order)."""
    out = []
    for names, _ in open_windows(run):
        if names not in out:
            out.append(names)
    return out


def _windows_title(hwnd):
    import ctypes
    u = ctypes.windll.user32
    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _windows_info():
    import ctypes
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    return (_windows_program(hwnd), _windows_title(hwnd)) if hwnd else (None, "")


def _windows_open():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(
        lambda hwnd, _: (u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd) and found.append(hwnd)) or True)
    u.EnumWindows(proc, 0)
    return [(names, _windows_title(h)) for h in found if (names := _windows_program(h))]


def front_is_ours():
    """Windows: whether the window in front belongs to this process. (Qt keeps reporting one of its windows as active
    while another program is in front there.) None elsewhere: ask Qt."""
    if PLATFORM != "windows" or sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def _windows_program(hwnd=None):
    """The names of the program of a window, by default the foreground one: its file name (without .exe, lower case)
    and, for a Store app, the short name of the app when that differs (("calculatorapp", "calculator"))."""
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = hwnd or u.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    names = _windows_process(k, pid.value)
    if names == ("applicationframehost",):      # (the frame Windows puts around some Store apps: the app inside it)
        inside = []

        def one(child, _):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(child, ctypes.byref(p))
            if p.value != pid.value:
                inside.append(p.value)
            return not inside
        u.EnumChildWindows.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        u.EnumChildWindows(hwnd, ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p)(one), None)
        names = (_windows_process(k, inside[0]) if inside else None) or names
    return names


def _windows_process(k, pid):
    import ctypes
    from ctypes import wintypes
    h = k.OpenProcess(0x1000, False, pid)                   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None
        name = Path(buf.value).stem.lower()
        size = wintypes.DWORD(1024)
        if name and k.GetApplicationUserModelId(h, ctypes.byref(size), buf) == 0:      # (a Store app)
            from .platforms.winshell import short_name
            short = short_name(buf.value)
            if short and short != name:
                return name, short
        return (name,) if name else None
    finally:
        k.CloseHandle(h)


def is_terminal(cls):
    """Is this window class a terminal (where Ctrl+C stops the running program instead of copying)?"""
    return any("term" in w or w in TERMINALS for w in (cls or "").split())


def clipboard_keys(kind, names=None, platform=None):
    """The key names that copy ("copy") or paste ("paste") in the program in front (names: focused_program()).
    Terminals differ: there Ctrl+C stops the running program and Ctrl+V types a control character. Windows terminals
    copy with Ctrl+Insert and paste with Shift+Insert (Windows Terminal, the console, mintty); Linux terminals paste
    with Ctrl+Shift+V (copying is not needed there: the selection is read directly)."""
    term = is_terminal(" ".join(names or ()))
    windows = (platform or PLATFORM) == "windows"
    if kind == "copy":
        return ("ctrl", "insert") if term and windows else ("ctrl", "c")
    if term:
        return ("shift", "insert") if windows else ("ctrl", "shift", "v")
    return ("ctrl", "v")
