"""Conditions: a name like "bedroom" or "kitchen table" that works like a new user with its own training data (all
gestures are trained again under those conditions; one condition is active at a time). A condition
is a named set of posture answers (where, screen, distance, light); a recording belongs to the condition its answers
match (or that was picked in the posture question). Each condition gets its own face model, fitted only from its own
recordings (facemodel.learn(condition=...)); without one yet, the shared model (face_model.npz) is used.
App settings: "scenarios" (JSON list, the conditions), "active_condition"; profile key "condition" ("" = the active one).
"""
import json
import re

DEFAULT = [
    {"name": "Desk", "where": "desk chair", "screen": "laptop on a table", "distance": "normal (50-80 cm)",
     "light": "normal", "glasses": "no"},
    {"name": "Couch", "where": "couch", "screen": "laptop on your lap", "distance": "normal (50-80 cm)", "light": "dim",
     "glasses": "no"},
    {"name": "Bed", "where": "bed", "screen": "laptop on your lap", "distance": "normal (50-80 cm)", "light": "dim",
     "glasses": "no"},
]
MATCH_KEYS = ("where", "screen", "distance", "light")      # glasses are not part of a condition's identity


def load(text):
    """The conditions from the app setting (JSON), or the defaults."""
    try:
        v = json.loads(text or "[]")
        return v if isinstance(v, list) and v and all(isinstance(x, dict) and x.get("name") for x in v) \
            else [dict(x) for x in DEFAULT]
    except ValueError:
        return [dict(x) for x in DEFAULT]


def of(posture, conds):
    """The condition a recording's posture answers belong to: its name, "other" (answered, no match) or "unknown"
    (recorded before the posture question)."""
    if not posture or not posture.get("where"):
        return "unknown"
    if posture.get("scenario") and any(c["name"] == posture["scenario"] for c in conds):
        return posture["scenario"]
    for c in conds:
        if all(posture.get(k) == c.get(k) for k in MATCH_KEYS):
            return c["name"]
    return "other"


def effective(cfg):
    """The condition this profile uses: its own ("condition"), else the active one."""
    return cfg.get("condition") or cfg.get("active_condition") or ""


def file_name(condition):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", condition).strip("_") or "condition"
