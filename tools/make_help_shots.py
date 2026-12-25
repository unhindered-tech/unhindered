"""Pictures of every page for the help pages: the whole app started offscreen with its test fakes (tests/app_pages.py,
HELP_SHOTS), fresh settings in a temporary folder, the public-domain portrait of the computer check as the camera
picture, in each language and in the dark and the light look. Writes unhindered/help/shots/<language>/<look>/<page>.png,
at the size the window had (WINDOW in tests/app_pages.py: the help shows them 1:1 where they fit, so text stays sharp).

    .venv/bin/python -m tools.make_help_shots [language ...]
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOKS = ("dark", "light")


def make(language, look):
    out = ROOT / "unhindered" / "help" / "shots" / language / look
    with tempfile.TemporaryDirectory(prefix="unhindered-shots-") as tmp:
        home = Path(tmp)
        raw = home / "raw"
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "APP_STEPS")}
        env.update(QT_QPA_PLATFORM="offscreen:configfile=tests/offscreen-screen.json", LANGUAGE=language,
                   LANG="C.UTF-8", XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"),
                   XDG_CACHE_HOME=str(home / "cache"), APPDATA=str(home / "config"),
                   LOCALAPPDATA=str(home / "data"), HELP_SHOTS=str(raw), UNHINDERED_RUNTIME_DIR=str(home / "run"))
        (home / "config" / "unhindered").mkdir(parents=True)
        (home / "config" / "unhindered" / "config.toml").write_text(  # (past the first start's introduction)
            'intro_done = true\nwizard_done = true\nhelp_display = "off"\nlook = "%s"\n' % look, encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "tests" / "app_pages.py")], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=600)
        if not list(raw.glob("*.png")):
            logs = "".join(f.read_text(errors="replace") for f in home.rglob("unhindered.log"))
            sys.exit("no pictures (%s), exit %s:\n%s" % (language, r.returncode, (logs + r.stdout + r.stderr)[-4000:]))
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        for f in sorted(raw.glob("*.png")):
            shutil.copy(f, out / f.name)
        if look == LOOKS[0]:                    # what each page holds (the same in every look): the help lists it
            listed = ROOT / "unhindered" / "help" / "settings" / language
            if listed.exists():
                shutil.rmtree(listed)
            listed.mkdir(parents=True)
            for f in sorted(raw.glob("*.json")):
                shutil.copy(f, listed / f.name)
        print(language, look, len(list(out.glob("*.png"))), "pictures")


if __name__ == "__main__":
    for lang in sys.argv[1:] or ["en", "nl"]:
        for look in LOOKS:
            make(lang, look)
