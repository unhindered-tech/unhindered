"""What the person can do, and which unhindered features follow from it. Two sides: the person's abilities
(left hand, right hand, head, face, eyes, sounds ...) and the unhindered features. At the first start a wizard tests
the abilities and enables the features that make sense; each can be overridden by hand. For example, without hands
there is no point in running hand recognition or showing hand gestures in test and train.
Abilities are about the person: app settings (not per profile). "abilities": {key: "yes" / "partly" / "no"} (missing
= not tested); "features": {key: "on" / "off"} (missing = automatic). Automatic: a feature is on unless every ability it
needs is "no" (so an untested person keeps everything, as before).
"""
import json

ANSWERS = ("yes", "partly", "no")
# key -> (shown, how the wizard tests it)
ABILITIES = {              # (the wizard's order: head and face first, then hands, then asked ones)
    "head_turn": ("Head: turn left and right", "Turn your head left and right, as far as is comfortable."),
    "head_nod": ("Head: look up and down", "Look up and down with your head, as far as is comfortable."),
    "brows": ("Eyebrows: raise them", "Raise your eyebrows."),
    "mouth": ("Mouth: smile, kiss, move it sideways", "Smile, or make a kiss."),
    "eyes": ("Eyes: wink one eye", "Wink one eye (left or right)."),
    "left_hand": ("Left hand: show it to the camera and make shapes", "Show your LEFT hand to the camera, open."),
    "right_hand": ("Right hand: show it to the camera and make shapes", "Show your RIGHT hand to the camera, open."),
    "sounds": ("Make sounds (words, a tongue click, a hum…)", "Make a sound."),   # "partly" is the same as "yes" here
}
# key -> (shown, abilities of which at least one must not be "no", pages it shows)
FEATURES = {
    "head_pointer": ("Head moves the pointer", ("head_turn", "head_nod"), ("Head",)),
    "face": ("Face expressions", ("brows", "mouth", "eyes"), ("Face & mouth",)),
    "hands": ("Hand gestures (camera mouse, scrolling, combinations)", ("left_hand", "right_hand"), ()),
    "voice": ("Sound detection (words and noises)", ("sounds",), ("Voice",)),
    "pads": ("Keyboards & phrases (pads)", (), ("Pads",)),
    "markers": ("Printed markers (held up as triggers, or pointing)", (), ("Markers",)),
    "accessibility": ("Visual aids, dwell click", (), ("Mouse", "Magnifier")),
    "reading": ("Reading support (read aloud)", (), ("Reading",)),
    "minigames": ("Minigames", (), ("Minigames",)),
    "training": ("Training recordings", (), ("Training",)),
}


def _load(text):
    try:
        v = json.loads(text or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def abilities(cfg):
    return {k: v for k, v in _load(cfg.get("abilities")).items() if k in ABILITIES and v in ANSWERS}


def overrides(cfg):
    return {k: v for k, v in _load(cfg.get("features")).items() if k in FEATURES and v in ("on", "off")}


def automatic(cfg, feature):
    """On unless every ability the feature needs is "no" (features that need nothing in particular: on)."""
    needs = FEATURES[feature][1]
    have = abilities(cfg)
    return not needs or any(have.get(a) != "no" for a in needs)


def enabled(cfg, feature):
    o = overrides(cfg).get(feature)
    return automatic(cfg, feature) if o is None else o == "on"


# what a feature that is off takes away besides its pages: the actions bindings can no longer do (and the triggers)
ACTIONS_OF = {
    "pads": ("pad",),
    "accessibility": ("magnifier", "colour_filter", "reading_ruler", "eye_loupe", "face_check"),
    "reading": ("read_aloud", "stop_reading", "spell_selection", "hover_read", "read_from_cursor", "read_unit", "explore", "pick_suggestion",
                "word_suggestions", "read_screen", "copy_screen", "dictate", "screen_reader"),
}
TRIGGERS_OF = {"accessibility": ("Dwell",)}


def off_actions(cfg):
    """(actions, triggers) that do nothing because their feature is off."""
    acts, trigs = set(), set()
    for f, a in ACTIONS_OF.items():
        if not enabled(cfg, f):
            acts |= set(a)
    for f, t in TRIGGERS_OF.items():
        if not enabled(cfg, f):
            trigs |= set(t)
    return acts, trigs


def face_tracking(cfg):
    """Whether the face is tracked at all: the head pointer or the face expressions need it. Both off: the face model
    does not run (its time per picture is saved; open mouth, tilts, nods and the eyes then do nothing either)."""
    return enabled(cfg, "head_pointer") or enabled(cfg, "face")


def hidden_pages(cfg):
    """Pages of the features that are off."""
    return {p for f, (_, _, pages) in FEATURES.items() if not enabled(cfg, f) for p in pages}


def dump(d):
    return json.dumps(d, sort_keys=True)
