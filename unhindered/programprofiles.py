"""A profile per program: when another program comes to the front, its profile is used (e.g. Anki: kiss = show the
answer), and the person's own profile again when a program without one comes to the front.

A rule targets a program (by its own names: strict, so a Firefox window titled "Chromium - ..." is never Chromium;
wildcards allowed, "libreoffice-*"), a window title (contains the text, or a wildcard pattern: "* - YouTube*"), or
both (Firefox showing YouTube). Rules with a title come first (they are the more specific ones). Rules live in the app
setting "program_profiles" (JSON list). Only a CHANGE of the program in
front switches: a profile the person picks themselves stays until the next program change, and becomes their own
profile (the one to go back to). Unhindered's own window does not count as a program."""
import json

POLL_MS = 300                   # how often the program in front is looked at (while there are rules)
MAX_WAIT_S = 2.0                # a held mouse button (a drag) delays a switch at most this long


LAUNCHERS = {"env", "flatpak", "run", "snap", "sh", "bash", "python", "python3", "java", "mono", "wine", "gtk-launch"}


def rules(cfg):
    """The rules from the settings: [{"name": shown, "match": [program names], "profile": name}] (broken or missing:
    none; the first form, {program: profile}, still reads)."""
    try:
        r = json.loads(cfg.get("program_profiles") or "[]")
    except (TypeError, ValueError):
        return []
    if isinstance(r, dict):
        r = [{"name": k, "match": [k], "profile": v} for k, v in r.items()]
    out = []
    for x in r if isinstance(r, list) else []:
        if not (isinstance(x, dict) and x.get("profile")):
            continue
        match = [str(m).strip().lower() for m in x.get("match") or [] if str(m).strip()]
        title = str(x.get("title") or "").strip()
        if match or title:
            out.append({"name": str(x.get("name") or (match[0] if match else "")), "match": match, "title": title,
                        "profile": str(x["profile"])})
    return out


def _wild(p):
    return any(c in p for c in "*?[")


def name_ok(name, m):
    """A program name against a rule's name: equal, "<m>-..." (a program's other windows), or a wildcard pattern."""
    from fnmatch import fnmatchcase
    return fnmatchcase(name, m) if _wild(m) else name == m or name.startswith(m + "-")


def title_ok(title, pattern):
    """A window title against a rule's title: contains it, or matches a wildcard pattern (* and ?); any case."""
    from fnmatch import fnmatchcase
    t, p = (title or "").lower(), pattern.lower()
    return fnmatchcase(t, p) if _wild(p) else p in t


def dump(r):
    return json.dumps(r, ensure_ascii=False)


def names_of_app(entry):
    """The names an installed program's windows may have (focused_program names), from its menu entry: the entry's
    window class, its file name (snap "chromium_chromium" and flatpak "org.gimp.GIMP" give their last part) and, when it
    names no window class, the program it runs. Matching also takes "<name>-..." (the Chromium snap's windows are "chromium-browser")."""
    out = []

    def add(n):
        n = (n or "").strip().lower()
        if n and n not in out and n not in LAUNCHERS:
            out.append(n)
    add(entry.get("wmclass"))
    stem = entry.get("id", "")[:-8] if entry.get("id", "").endswith(".desktop") else entry.get("id", "")
    add(stem)
    add(stem.rsplit("_", 1)[-1])
    add(stem.rsplit(".", 1)[-1])
    import os
    import shlex
    try:
        argv = shlex.split(entry.get("exec", ""))
    except ValueError:
        argv = entry.get("exec", "").split()
    if entry.get("wmclass"):                    # (it names its windows: the program it runs may serve others too,
        return out                              # e.g. "libreoffice" for Writer and Calc)
    for arg in argv[:3]:                        # (after "env VAR=x" or "flatpak run": the program itself)
        if "=" in arg or arg.startswith("-") or arg.startswith("%"):
            continue
        add(os.path.basename(arg))
        if os.path.basename(arg) not in LAUNCHERS:
            break
    return out


def match(r, program, title=""):
    """The profile for this program (its names, focused_program()) and window title, or None. Rules with a title
    first; a rule's program part (if any) and title part (if any) must both fit."""
    for rule in sorted(r, key=lambda x: not x.get("title")):
        if rule["match"] and not any(name_ok(n, m) for m in rule["match"] for n in program or ()):
            continue
        if rule.get("title") and not title_ok(title, rule["title"]):
            continue
        return rule["profile"]
    return None


class Switcher:
    """Decides which profile to use as programs come to the front. base = the person's own profile."""

    def __init__(self, base):
        self.base, self.last = base, None
        self.waiting_since = None               # a program change seen but not acted on yet (button held)
        self.waited = 0.0                       # how long the last switch waited

    def manual(self, name):
        """The person picked a profile: it is theirs now (also while a program's profile was in use)."""
        self.base = name

    def tick(self, program, current, r, existing, can_switch=True, now=None, title=""):
        """-> the profile to switch to now, or None. program None = unknown or our own window (nothing changes);
        can_switch False (a mouse button held): try again at the next tick, at most MAX_WAIT_S. With title rules a
        new window title counts as a change too (another tab or site)."""
        import time
        now = time.monotonic() if now is None else now
        key = (program, title) if any(x.get("title") for x in r) else program
        if program is None or key == self.last:
            self.waiting_since = None
            return None
        if not can_switch:
            if self.waiting_since is None:
                self.waiting_since = now
            if now - self.waiting_since < MAX_WAIT_S:
                return None
        self.waited = now - self.waiting_since if self.waiting_since is not None else 0.0
        self.waiting_since = None
        self.last = key
        want = match(r, program, title)
        if want not in existing:                # no rule (or its profile was deleted): the person's own profile
            want = self.base
        return want if want != current and want in existing else None

    def restore(self, current, existing):
        """Switching per program turned off (or no rules left): back to the person's own profile."""
        self.last = None
        return self.base if self.base != current and self.base in existing else None
