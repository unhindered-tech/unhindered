"""Backups of the settings, and starting fresh without losing anything: a backup copies the settings folder into a
dated folder next to it; a factory reset moves everything in the settings folder (settings,
profiles, calibration, face and eye models, gesture maps, voice commands, pads) into a dated backup folder next to
it; a backup can be put back later (what is there then is backed up first). Recordings (the data folder) are not
touched."""
import shutil
import time
from pathlib import Path

from .system import config_dir


def root():
    """The backups' folder: next to the settings folder (…/unhindered-backups)."""
    c = config_dir()
    return c.with_name(c.name + "-backups")


def backups():
    """Backup folders, newest first."""
    r = root()
    return sorted((p for p in r.iterdir() if p.is_dir()), reverse=True) if r.exists() else []


def _new_folder():
    base = root() / time.strftime("%Y%m%d-%H%M%S")
    path, n = base, 1
    while path.exists():                        # (two in one second)
        n += 1
        path = base.with_name("%s-%d" % (base.name, n))
    path.mkdir(parents=True)
    return path


def make():
    """A copy of everything in the settings folder in a new backup folder (the settings stay). -> that folder (None:
    nothing to copy)."""
    c = config_dir()
    items = list(c.iterdir()) if c.exists() else []
    if not items:
        return None
    dest = _new_folder()
    for p in items:
        if p.is_dir():
            shutil.copytree(p, dest / p.name)
        else:
            shutil.copy2(p, dest / p.name)
    return dest


def reset():
    """Everything in the settings folder moved into a new backup folder. -> that folder (None: nothing to move)."""
    c = config_dir()
    items = list(c.iterdir()) if c.exists() else []
    if not items:
        return None
    dest = _new_folder()
    for p in items:
        shutil.move(str(p), str(dest / p.name))
    return dest


def restore(backup):
    """Put a backup back: what is in the settings folder now is backed up first; the backup itself stays.
    -> the backup made of the current settings (or None)."""
    backup = Path(backup)
    if not backup.is_dir() or backup.parent != root():
        raise ValueError("not a backup folder: %s" % backup)
    saved = reset()
    c = config_dir()
    c.mkdir(parents=True, exist_ok=True)
    for p in backup.iterdir():
        if p.is_dir():
            shutil.copytree(p, c / p.name)
        else:
            shutil.copy2(p, c / p.name)
    return saved
