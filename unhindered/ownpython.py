"""Windows, running from source: Unhindered runs under its own copy of the Python interpreter, so that the firewall
rule of the network lock (netguard.py: "block this program's internet") names only Unhindered.

A venv's python.exe only starts the base interpreter (its process is the base python.exe), so a rule for the
running program blocked every Python program on the computer, pip and Python's own installer included. Instead the
base interpreter and the DLLs next to it are copied into the venv's Scripts folder as unhindered-python.exe; started
there, it finds the venv's pyvenv.cfg one folder up and runs as the venv (its packages, its .pth files), while
Windows sees a program file of its own. The copy is refreshed when the base interpreter changes (a Python update).

The packaged app (PyInstaller) is a program of its own already (Unhindered.exe and the installer's rule): nothing
happens there, nor on other systems, nor outside a venv (then the rule has to name the base interpreter).
"""
import os
import subprocess
import sys
from pathlib import Path

COPY = "unhindered-python.exe"
OFF = "UNHINDERED_OWN_PYTHON_OFF"       # set: run as started (checks of this module, debugging)


def wanted():
    return (sys.platform == "win32" and not getattr(sys, "frozen", False) and not os.environ.get(OFF)
            and sys.prefix != sys.base_prefix)


def path():
    """Where the copy lives: the venv's Scripts folder."""
    return Path(sys.prefix) / "Scripts" / COPY


def _base():
    return Path(getattr(sys, "_base_executable", None) or sys.executable)


def files(base_exe):
    """(source, name in Scripts) of what the copy needs: the interpreter and the DLLs it loads from its own folder."""
    folder = base_exe.parent
    out = [(base_exe, COPY)]
    for pattern in ("python3*.dll", "vcruntime140*.dll"):
        out += [(f, f.name) for f in sorted(folder.glob(pattern))]
    return out


def _same(a, b):
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    return sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)


def ensure(base_exe=None, scripts=None, copy=None):
    """Copy (or refresh) the interpreter into Scripts. -> its path, or None when it cannot be made. A file still in
    use by a running copy is left as it is (the next start refreshes it)."""
    import shutil
    base_exe = Path(base_exe) if base_exe is not None else _base()
    scripts = Path(scripts) if scripts is not None else path().parent
    copy = copy or shutil.copy2
    for src, name in files(base_exe):
        dst = scripts / name
        if not _same(src, dst):
            try:
                copy(src, dst)
            except OSError:
                if not dst.exists():
                    return None
    target = scripts / COPY
    return target if target.exists() else None


def running_it():
    """Whether this process is the copy."""
    from .netguard import program_path
    try:
        return os.path.samefile(program_path(), path())
    except OSError:
        return False


def relaunch(module, args):
    """Windows from source: start `module` again under the copy and end with its exit code (this process only waits).
    Elsewhere, or already the copy: nothing."""
    if not wanted() or running_it():
        return
    target = ensure()
    if target is None:
        print("unhindered: could not make %s; running as started (the firewall rule must then name %s)"
              % (path(), _base()), flush=True)
        return
    env = dict(os.environ)                      # (started from another folder, e.g. at login: the project on the path)
    project = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(p for p in (project, env.get("PYTHONPATH", "")) if p)
    try:
        code = subprocess.call([str(target), "-m", module, *args], env=env)
    except KeyboardInterrupt:
        code = 130
    sys.exit(code)
