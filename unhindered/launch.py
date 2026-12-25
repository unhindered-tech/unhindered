"""Starting programs from a pad (pad cells with program icons work as a sort of start menu). The app runs inside its
network lock (netguard: no internet sockets), and a program started as its child would inherit that lock (checked: a
child got EACCES on AF_INET). So programs are started by the user's service manager instead (systemd-run --user: a
transient unit, not our child; checked: it can open internet sockets), and the app itself stays locked. Windows: the
lock is a firewall rule for this program alone, so programs are started as usual (platforms/winshell.py).
"""
import configparser
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .system import PLATFORM

APP_DIRS = [Path.home() / ".local/share/applications", Path("/usr/local/share/applications"),
            Path("/usr/share/applications"), Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local/share/flatpak/exports/share/applications", Path("/var/lib/snapd/desktop/applications")]
KEEP = ("-p", "KillMode=process")    # (an opener such as xdg-open / gio / gtk-launch ends right after starting the
#                                      program; by default systemd then ends the unit's other processes too: the
#                                      browser never got the address)
PASS_ENV = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
            "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "LANG", "LANGUAGE", "PATH")


def apps():
    """Installed programs with a menu entry: [(desktop id, name, icon name or path)], sorted by name."""
    return [(a["id"], a["name"], a["icon"]) for a in app_entries()]


KEEP_S = 60                 # Windows: how long the list of programs is kept
_ENTRIES = (None, [])      # (the menu entry files' names and times, the list read from them)


def app_entries():
    """Installed programs with a menu entry: [{id, name, icon, exec, wmclass}], sorted by name. Reading the entries
    takes about 0.1 s (a few hundred files), so the list is kept until a file in those folders is added, removed or
    changed (checking that is a few ms). Callers get their own copy of the list."""
    global _ENTRIES
    if PLATFORM == "windows":
        if _ENTRIES[0] is None or time.monotonic() - _ENTRIES[0] > KEEP_S:
            from .platforms import winshell
            _ENTRIES = (time.monotonic(), winshell.apps())
        return [dict(a) for a in _ENTRIES[1]]
    files = []
    for d in APP_DIRS:
        for f in sorted(d.glob("*.desktop")) if d.is_dir() else []:
            try:
                files.append((f, f.stat().st_mtime_ns))
            except OSError:                     # (a broken link)
                pass
    stamp = tuple((str(f), t) for f, t in files)
    if _ENTRIES[0] != stamp:
        _ENTRIES = (stamp, _read_entries([f for f, _ in files]))
    return [dict(a) for a in _ENTRIES[1]]


def _read_entries(files):
    seen, out = set(), []
    for f in files:
        if f.name in seen:                      # the first directory wins (user entries over system ones)
            continue
        seen.add(f.name)
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        try:
            cp.read(f, encoding="utf-8")
            e = cp["Desktop Entry"]
        except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
            continue
        if e.get("Type", "Application") != "Application" or e.get("NoDisplay", "false").lower() == "true" \
                or e.get("Hidden", "false").lower() == "true":
            continue
        out.append({"id": f.name, "name": e.get("Name", f.stem), "icon": e.get("Icon", ""),
                    "exec": e.get("Exec", ""), "wmclass": e.get("StartupWMClass", "")})
    return sorted(out, key=lambda a: a["name"].lower())


def app_info(desktop_id):
    """(name, icon) of one program, or (desktop id, "") if not found."""
    for i, n, ic in apps():
        if i == desktop_id:
            return n, ic
    return desktop_id, ""


def _outside(argv):
    """Run argv outside our network lock: started by the user's systemd (a transient unit), with the session's
    display/D-Bus settings passed on. Returns None or an error text."""
    if PLATFORM != "linux":
        return "starting programs is not built for this system yet"
    if shutil.which("systemd-run") is None:
        return "systemd-run is missing: programs cannot be started from a pad on this computer"
    env = []
    for k in PASS_ENV:
        if os.environ.get(k):
            env += ["--setenv=%s=%s" % (k, os.environ[k])]
    try:
        subprocess.Popen(["systemd-run", "--user", "--collect", "--quiet", *KEEP, *env, "--", *argv],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return str(e)
    return None


def start_app(desktop_id):
    """Start an installed program by its menu entry (e.g. "org.gnome.Calculator.desktop"; Windows: its id in the Start menu)."""
    if PLATFORM == "windows":
        from .platforms import winshell
        return winshell.start_app(desktop_id)
    return _outside(["gtk-launch", desktop_id[:-8] if desktop_id.endswith(".desktop") else desktop_id])


def run(command):
    """Run a command line (no shell: "xdg-open https://...", "notify-send hello")."""
    if PLATFORM == "windows":
        from .platforms import winshell
        return winshell.run(command)
    try:
        argv = shlex.split(command)
    except ValueError as e:
        return str(e)
    return _outside(argv) if argv else "empty command"
