"""Several touchpads per profile, like a mouse with several DPI settings: one gesture per touchpad instead of holding
two gestures for a slow pointer. Each touchpad has its own speed, stability and safe zone, and a binding picks one
(the way pad bindings pick a pad). A "Move the pointer" binding names its touchpad in
its keys cell ("" = Normal). "Normal" is the profile's own hand_* settings (as before); the others are stored in the
profile key "touchpads" (JSON list of {name, mode, gain, steady, zone_left/right/top/bottom}).
- mode: "absolute" (hand: the safe zone = the screen) or "relative" (moves as far as the hand / head, x gain)
- gain: speed in relative mode (face gestures always move relative): 1 = hand across the zone / head across the
  calibrated range = across the screen. Lower = like a lower mouse DPI.
- steady: smoothing cutoff in Hz, 0 = the normal smoothing; lower = steadier (a little more lag)
"""
import json

NORMAL = "Normal"
MODES = ("absolute", "relative")
FIELDS = ("mode", "gain", "steady", "zone_left", "zone_right", "zone_top", "zone_bottom")
NORMAL_KEYS = {"mode": "hand_mode", "gain": "hand_gain", "steady": "hand_steady", "zone_left": "hand_zone_left",
               "zone_right": "hand_zone_right", "zone_top": "hand_zone_top", "zone_bottom": "hand_zone_bottom"}
DEFAULT_EXTRA = [{"name": "Precise", "mode": "relative", "gain": 0.3, "steady": 0.4}]   # zones: Normal's


def _stored(cfg):
    raw = cfg.get("touchpads", "")
    if not raw:
        return [dict(t) for t in DEFAULT_EXTRA]
    try:
        out = json.loads(raw)
    except ValueError:
        return [dict(t) for t in DEFAULT_EXTRA]
    return [t for t in out if isinstance(t, dict) and isinstance(t.get("name"), str) and t["name"].strip()
            and t["name"] != NORMAL] if isinstance(out, list) else []


def normal(cfg):
    return {f: cfg[k] for f, k in NORMAL_KEYS.items()}


def load(cfg):
    """{name: settings} with every field filled; Normal first."""
    base = normal(cfg)
    out = {NORMAL: base}
    for t in _stored(cfg):
        s = dict(base)
        for f in FIELDS:
            if f in t:
                s[f] = t[f]
        if s["mode"] not in MODES:
            s["mode"] = base["mode"]
        try:
            s["gain"], s["steady"] = float(s["gain"]), float(s["steady"])
            for f in FIELDS[3:]:
                s[f] = min(max(float(s[f]), 0.0), 0.45)
        except (TypeError, ValueError):
            continue
        out[t["name"].strip()] = s
    return out


def get(cfg, name):
    """The touchpad called name (missing / "" = Normal)."""
    tps = load(cfg)
    return tps.get(name or NORMAL, tps[NORMAL])


def as_cfg(cfg, tp):
    """cfg with the hand_* keys of touchpad tp (what HandPad and the safe-zone view read)."""
    return dict(cfg, **{k: tp[f] for f, k in NORMAL_KEYS.items()})


def dump(extra):
    """The non-Normal touchpads -> the profile value."""
    return json.dumps([{k: t[k] for k in ("name",) + FIELDS if k in t} for t in extra])


def extra(cfg):
    """The stored non-Normal touchpads (for editing)."""
    return _stored(cfg)
