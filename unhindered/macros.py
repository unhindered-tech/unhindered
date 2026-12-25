"""Macros: a named list of steps, each an action (anything a pad cell can do: keys, text, clicks, a controller button,
reading aloud, switching a profile, another macro …) or a wait. Run by a binding ("Run a macro", keys = its name) or
a pad cell; again while it runs = stop. Stored for all profiles in ~/.config/unhindered/macros.json, like the pads.

Steps run one after another (Engine.do_once): a step waits until the keys of the step before have gone out, so
"ctrl+a, then type text" keeps its order; a wait is as exact as the camera's frames (about 1/30 s). A macro can run
another one (it waits until that one is done), at most MAX_DEPTH deep (so one that runs itself stops there). "times":
how often all steps are done (0 = again and again until it is stopped; once when another macro runs it).
"""
import json

from .config import DIR

PATH = DIR / "macros.json"
MAX_STEPS = 200
MAX_WAIT_S = 60.0
MIN_WAIT_S = 0.01
MAX_DEPTH = 4
NAME_MAX = 60
MAX_TIMES = 999
ROUND_S = 0.05          # between two rounds at least this long (a macro without waits must not take over)


def step(action, keys=""):
    return {"action": action, "keys": str(keys)}


def wait(seconds):
    return {"wait": round(max(MIN_WAIT_S, min(float(seconds), MAX_WAIT_S)), 2)}


def clean_step(s):
    """A step as read from the file -> a valid one, or None."""
    from .actions import AS_PRESS, NOT_ONCE
    from .bindings import ACTIONS
    if not isinstance(s, dict):
        return None
    if "wait" in s:
        try:
            return wait(s["wait"])
        except (TypeError, ValueError):
            return None
    a = AS_PRESS.get(s.get("action"), s.get("action"))
    if a not in ACTIONS or a in NOT_ONCE:
        return None
    return step(a, s.get("keys", "") or "")


def clean(m):
    """A macro as read from the file -> {"name", "steps"}, or None."""
    try:
        name = str(m["name"]).strip()[:NAME_MAX]
        steps = [x for x in (clean_step(s) for s in m.get("steps", [])[:MAX_STEPS]) if x is not None]
    except (KeyError, TypeError, AttributeError):
        return None
    try:
        times = max(0, min(int(m.get("times", 1)), MAX_TIMES))
    except (TypeError, ValueError):
        times = 1
    return {"name": name, "steps": steps, "times": times} if name else None


def load(path=None):
    """{name: macro}; a missing or damaged file = none."""
    out = {}
    try:
        raw = json.loads((path or PATH).read_text())
    except (OSError, ValueError):
        return out
    for m in raw if isinstance(raw, list) else []:
        m = clean(m)
        if m is not None:
            out[m["name"]] = m
    return out


def save(macros, path=None):
    path = path or PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(macros.values()), indent=1, ensure_ascii=False))
    tmp.replace(path)


def step_text(s):
    """A step in words."""
    from .actions import short
    from .i18n import tr
    if "wait" in s:
        return tr("Wait %g s") % s["wait"]
    return short(s["action"], s.get("keys", ""))


def times_text(n):
    from .i18n import tr
    return tr("until you stop it") if n == 0 else tr("once") if n == 1 else tr("%d times") % n


def copy_name(name, taken):
    """A free name for a copy."""
    from .i18n import tr
    n, new = 2, tr("%s (copy)") % name[:NAME_MAX - 12]
    while new in taken:
        new, n = tr("%s (copy %d)") % (name[:NAME_MAX - 12], n), n + 1
    return new


def summary(m, most=4):
    """The first steps of a macro in words, joined (for lists), and how often when not once."""
    from .i18n import tr
    parts = [step_text(s) for s in m["steps"][:most]]
    more = len(m["steps"]) - most
    return " → ".join(parts) + (tr(" … (%d more)") % more if more > 0 else "") + (
        "  (%s)" % times_text(m.get("times", 1)) if m.get("times", 1) != 1 else "") if parts else tr("no steps yet")
