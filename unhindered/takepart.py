"""Programs that only show their text to the accessibility interface when started with a flag (Linux).

Word suggestions, typing echo, reading from the text cursor and the ruler that follows the typing cursor learn about
typing through the desktop's accessibility interface (AT-SPI). Chromium-based browsers (Chromium, Chrome, Edge, Brave,
Vivaldi, Opera) and programs built on Electron (VS Code, Discord, Slack ...) join it only when a screen reader was
already on when they started (org.a11y.Status ScreenReaderEnabled), or when started with --force-renderer-accessibility.
Switching the screen reader flag on is not an option: the desktop then starts its own screen reader (Orca talks).
So the flag is added to the program's menu entry instead: a copy of its .desktop file in the person's own
applications folder (which the menu, the panel and the dock use over the system's), with the flag after the program
on every Exec line and a mark (MARK) so it can be undone. When the person's own entry already existed, it is edited
in place and undo only takes the flag out again. The program takes part from its next start.
"""
import configparser
import re
import shlex
from pathlib import Path

FLAG = "--force-renderer-accessibility"
MARK = "X-Unhindered-Accessibility"          # copy = our copy (undo deletes it); edited = the person's own entry
USER_DIR = Path.home() / ".local/share/applications"

PROGRAMS = {"chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "google-chrome-beta",
            "brave", "brave-browser", "brave-browser-stable", "microsoft-edge", "microsoft-edge-stable",
            "vivaldi", "vivaldi-stable", "opera", "code", "code-insiders", "codium", "vscodium", "cursor",
            "discord", "slack", "signal-desktop", "obsidian", "teams-for-linux", "element-desktop", "chrome"}
FLATPAKS = {"org.chromium.Chromium", "com.google.Chrome", "com.brave.Browser", "com.microsoft.Edge",
            "com.vivaldi.Vivaldi", "com.opera.Opera", "com.visualstudio.code", "com.vscodium.codium",
            "com.discordapp.Discord", "com.slack.Slack", "org.signal.Signal", "md.obsidian.Obsidian",
            "im.riot.Riot"}


def _program_at(argv):
    """The index in an Exec line's words of the word after which the flag goes, or None for other programs:
    the program itself (after "env VAR=..." words), or a known Flatpak id after "flatpak run"."""
    i = 0
    if i < len(argv) and Path(argv[i]).name == "env":
        i += 1
        while i < len(argv) and ("=" in argv[i] or argv[i].startswith("-")):
            i += 1
    if i >= len(argv):
        return None
    name = Path(argv[i]).name
    if name == "flatpak":
        for j in range(i + 1, len(argv)):
            if argv[j] in FLATPAKS:
                return j
        return None
    return i if name in PROGRAMS else None


def _words(value):
    try:
        return shlex.split(value)
    except ValueError:
        return []


def with_flag(line):
    """An "Exec=..." line with the flag after its program (unchanged when it has it or is another program)."""
    key, _, value = line.partition("=")
    argv = _words(value)
    at = _program_at(argv)
    if at is None or FLAG in argv:
        return line
    words = value.split(" ")
    # the same word count as shlex's when nothing is quoted (desktop files rarely quote the program part)
    if len(words) != len(argv):
        return line
    words.insert(at + 1, FLAG)
    return key + "=" + " ".join(words)


def without_flag(line):
    key, _, value = line.partition("=")
    return key + "=" + " ".join(w for w in value.split(" ") if w != FLAG)


def _entry(path):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read(path, encoding="utf-8")
        return cp["Desktop Entry"]
    except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
        return None


def candidates(dirs=None, user_dir=None):
    """Installed programs this concerns: [{id, name, path (the entry in use), ready (flag on its main Exec line),
    ours (we added it)}], by name."""
    from .launch import APP_DIRS
    user_dir = Path(user_dir or USER_DIR)
    dirs = [user_dir] + [Path(d) for d in (dirs if dirs is not None else APP_DIRS) if Path(d) != user_dir]
    seen, out = set(), []
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.desktop")):
            if f.name in seen:
                continue
            seen.add(f.name)
            e = _entry(f)
            if e is None or e.get("NoDisplay", "false").lower() == "true":
                continue
            argv = _words(e.get("Exec", ""))
            if _program_at(argv) is None:
                continue
            out.append({"id": f.name, "name": e.get("Name", f.stem), "path": f, "ready": FLAG in argv,
                        "ours": e.get(MARK, "") in ("copy", "edited")})
    return sorted(out, key=lambda a: a["name"].lower())


def _rewrite(text, change, mark=None):
    """The entry's text with `change` applied to every Exec line, and the mark line set (None: removed)."""
    lines, out, section = text.splitlines(), [], None
    for line in lines:
        s = line.strip()
        if s.startswith("["):
            if section == "[Desktop Entry]" and mark is not None:
                out.append("%s=%s" % (MARK, mark))
                mark = None
            section = s
        if s.startswith(MARK + "="):
            continue
        out.append(change(line) if s.startswith("Exec=") else line)
    if mark is not None and section == "[Desktop Entry]":
        out.append("%s=%s" % (MARK, mark))
    return "\n".join(out) + "\n"


def prepare(app, user_dir=None):
    """Add the flag to one program (an item of candidates()). Returns the file written."""
    user_dir = Path(user_dir or USER_DIR)
    src = Path(app["path"])
    text = src.read_text(encoding="utf-8")
    own = src.parent == user_dir
    mark = (_entry(src) or {}).get(MARK) or ("edited" if own else "copy")
    user_dir.mkdir(parents=True, exist_ok=True)
    dest = user_dir / app["id"]
    tmp = dest.with_suffix(".unhindered-tmp")
    tmp.write_text(_rewrite(text, with_flag, mark), encoding="utf-8")
    tmp.replace(dest)
    return dest


def undo(app, user_dir=None):
    """Take the flag out again: our copy is removed, the person's own entry gets its old Exec lines back."""
    user_dir = Path(user_dir or USER_DIR)
    path = user_dir / app["id"]
    e = _entry(path) if path.exists() else None
    if e is None:
        return
    if e.get(MARK) == "copy":
        path.unlink()
    elif e.get(MARK) == "edited":
        path.write_text(_rewrite(path.read_text(encoding="utf-8"), without_flag), encoding="utf-8")


def running(apps, proc="/proc"):
    """Names of those programs that run now (they take part from their next start)."""
    import os
    progs = {}
    for a in apps:
        e = _entry(a["path"])
        argv = _words(e.get("Exec", "")) if e is not None else []
        at = _program_at(argv)
        if at is not None and Path(argv[at]).name != "flatpak":
            progs[Path(argv[at]).name] = a["name"]
    names = set()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return []
    for pid in pids:
        try:
            with open(os.path.join(proc, pid, "cmdline"), "rb") as f:
                first = f.read().split(b"\0")[0].decode(errors="replace")
        except OSError:
            continue
        stem = re.sub(r"\.(bin|real)$", "", Path(first).name)
        for prog, name in progs.items():
            if stem == prog or (prog.startswith("chromium") and stem == "chrome" and "chromium" in first):
                names.add(name)
    return sorted(names)
