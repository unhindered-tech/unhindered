"""Bindings: trigger -> action rules. Any trigger (hand, face, head, voice) can drive any action, in any
combination (e.g. drag with a pinch, click with a kiss, or the other way round).

A binding is a dict: trigger (what you do), action (what happens), keys (for action "keys"), modes
(output modes it works in: screen / joystick / direct) and hold_still (the pointer pauses while the
trigger forms and is on, so a click lands where you pointed). Any number of bindings, also several
for one trigger or one action. Stored per profile as [[bindings]] tables (config.py).

Triggers: Mouth_Open (calibrated openness, on at mouth_open, off below mouth_close), Tilt_Left /
Tilt_Right (head roll past roll_deadzone), Dwell (the pointer kept within dwell_px pixels for dwell_time
seconds: one-shot, again only after moving; for clicking without mouth or gestures), face gestures (blendshapes), hand gestures (one hand:
Name, a given hand: Left_Name / Right_Name) and doubles (Name_x2, one-shot). See gesturenames.py.
The hand touchpad (handpad.py) is not a binding: it is a pointer of its own, with its own buttons.
"""
from .gesturenames import FACE, GESTURES, HAND, HAND_EXTRA, repeat_of, repeats
from .i18n import tr

# output modes; "gestures" (gestures without any head-pointer mode) = the head does not move the pointer, only
# bindings and the hand touchpad act
MODES = ("screen", "joystick", "direct", "gestures")
OLD_MODES = ("screen", "joystick", "direct")      # the modes of configs before "gestures"
HEAD = ("Mouth_Open", "Tilt_Left", "Tilt_Right", "Dwell", "Nod", "Shake")   # nod / shake: experimental.NodShake
COUNTED_HEAD = ("Mouth_Open", "Tilt_Left", "Tilt_Right", "Nod", "Shake")     # head triggers that count in a row
# moments rather than things held (a nod is found after its swings, a dwell after resting): they cannot be held for a
# time; a dwell is a click of its own (not counted, not part of a combination)
MOMENTS = ("Nod", "Shake", "Dwell") + tuple("Marker_%d_%s" % (k, w) for k in range(1, 11)
                                            for w in ("Turn_Left", "Turn_Right"))   # (a marker turned a step: a dial)
# printed markers held up to the camera (marker.py): "Marker_3", the way its top points "Marker_3_Left", tilted
# sideways "Marker_3_Tilt_Left", an edge nearer the camera "Marker_3_Left_Near" ...
MARKER = tuple(n for k in range(1, 11) for n in ["Marker_%d" % k] + ["Marker_%d_%s" % (k, w) for w in (
    "Up", "Left", "Down", "Right", "Tilt_Left", "Tilt_Right", "Left_Near", "Right_Near", "Top_Near", "Bottom_Near",
    "Turn_Left", "Turn_Right")])
MAX_COUNT = 99                  # "times in a row" goes up to this (raising the eyebrows 26 times can be a binding)
TRIGGERS = (HEAD + MARKER + tuple(FACE) + repeats(FACE) + GESTURES + HAND_EXTRA + repeats(GESTURES + HAND_EXTRA)
            + HAND[len(GESTURES + HAND_EXTRA):] + repeats(COUNTED_HEAD) + repeats(HAND[len(GESTURES + HAND_EXTRA):]))
# action -> (label, kind): hold = while the trigger is on; once = when it comes on
ACTIONS = {
    "move_pointer": ("Move the pointer", "hold"),
    "left_click": ("Left click (hold = drag)", "hold"),
    "left_tap": ("Left click (press / repeat)", "once"),
    "right_click": ("Right click (hold)", "hold"),
    "right_tap": ("Right click (press / repeat)", "once"),
    "middle_click": ("Middle click (hold)", "hold"),
    "middle_tap": ("Middle click (press / repeat)", "once"),
    "left_toggle": ("Left button: hold / let go (toggle)", "once"),     # toggles: once = down,
    "right_toggle": ("Right button: hold / let go (toggle)", "once"),   # again = up (drag without holding
    "middle_toggle": ("Middle button: hold / let go (toggle)", "once"), # a gesture)
    "double_click": ("Double click", "once"),
    "keys": ("Hold keys", "hold"),
    "press_keys": ("Press keys (once / repeat)", "once"),
    "keys_toggle": ("Keys: hold / let go (toggle)", "once"),
    "magnifier": ("Magnifier on/off", "once"),
    "pause_pointer": ("Pointer holds still", "hold"),
    "scroll": ("Scroll (move up/down)", "hold"),
    "pad": ("Open/close a pad (keyboard…)", "once"),     # keys = the pad's name (pads.py)
    "recenter": ("Recenter (head now = centre)", "once"),
    "tracking_toggle": ("Tracking on/off", "once"),     # also while tracking is off (engine._tracking)
    "tracking_on": ("Tracking on", "once"),
    "tracking_off": ("Tracking off", "once"),   # e.g. to recenter the dead zone in games
    "voice_sleep": ("Voice: stop listening (until woken)", "once"),   # stop/start listening,
    "voice_wake": ("Voice: start listening again", "once"),          # e.g. during a call, so speech does not
    "voice_toggle": ("Voice: listening on/off", "once"),             # trigger commands
    "set_mode": ("Switch mode (desktop, games…)", "once"),   # keys = the mode (picked like a pad)
    "set_profile": ("Switch profile", "once"),               # keys = the profile
    "read_aloud": ("Read aloud: the selected text (again = stop)", "once"),   # speech.py, via the window
    "stop_reading": ("Stop reading aloud", "once"),
    "spell_selection": ("Spell aloud: the selected text, letter by letter (again = stop)", "once"),
    "colour_filter": ("Screen colour filter on/off", "once"),
    "reading_ruler": ("Reading ruler on/off", "once"),             # ui/ruler.py, via the window
    "hover_read": ("Read aloud: what the mouse pointer rests on, on/off", "once"),     # ui/screentext.py
    "read_from_cursor": ("Read aloud: where you type, at the text cursor (again = stop)", "once"),  # caret.py, via the window
    # keys = "<this | next | previous> <character | word | line | sentence | paragraph>" (sentences.UNITS)
    # keys = explore.WAYS: step through the window in front element by element and act on the current one
    "explore": ("Explore the window: next, previous, inside, around, press", "once"),
    "read_unit": ("Read aloud where you type: a character, word, line, sentence or paragraph", "once"),
    "pick_suggestion": ("Pick a word suggestion (word prediction in any program)", "once"),   # ui/suggest.py
    "word_suggestions": ("Word suggestions in any program on/off", "once"),     # also while tracking is off
    "eye_loupe": ("Loupe that follows your eyes on/off", "once"),
    "face_check": ("Say how you are in the camera's picture (video calls)", "once"),   # facecheck.py, via the window  # ui/loupeview.py, via the window
    # text from the screen (ocr.py, via the window); keys = what: "" the paragraph under the pointer, "sentence" / "word" the one there, "region" a part
    # you pick, "screen" the whole screen
    "read_screen": ("Read aloud: what the mouse points at, or part of the screen (again = stop)", "once"),
    "copy_screen": ("Copy text: what the mouse points at, or part of the screen", "once"),
    "dictate": ("Dictate: start listening (again = write it down)", "once"),
    "gamepad": ("Game controller: hold a button", "hold"),    # keys = the part (gamepad.PARTS); a virtual Xbox pad
    "gamepad_tap": ("Game controller: press a button (once / repeat)", "once"),
    "gamepad_toggle": ("Game controller: hold / let go a button (toggle)", "once"),
    # what a pad cell can do (pads.py options), also as a binding: keys = the text / words / program / command line
    "type_text": ("Type text", "once"),
    "say_phrase": ("Say a phrase aloud", "once"),
    "start_program": ("Start a program", "once"),
    "run_command": ("Run a command", "once"),     # dictation.py, via the window
    "screen_reader": ("Screen reader command (NVDA / Orca)", "once"),   # keys = screenreader.COMMANDS
    "macro": ("Run a macro (again = stop)", "once"),   # keys = the macro's name (macros.py)
}
SCROLL = "scroll"           # e.g. open hand, swiping up or down in the air: while the trigger is
                            # on, a hand trigger scrolls with the hand's up/down movement, others with the head
TRACKING = ("tracking_toggle", "tracking_on", "tracking_off")   # act even while tracking is off
CHOICE_ACTIONS = ("pad", "set_mode", "set_profile", "move_pointer", "scroll", "read_screen", "copy_screen",
                  "pick_suggestion", "gamepad", "gamepad_tap", "gamepad_toggle", "start_program", "macro", "screen_reader",
                  "read_aloud", "spell_selection", "read_from_cursor", "read_unit", "explore")
IN_LANGUAGE = ("read_aloud", "spell_selection", "read_from_cursor")     # keys = the language to read in ("" = guessed)
TEXT_ACTIONS = ("type_text", "say_phrase", "run_command")      # keys = free text, kept as typed (not a key name)
# binding action -> the pad option it is (pads.action runs both): one way of doing each
OPTION_ACTIONS = {"type_text": "text:", "say_phrase": "say:", "start_program": "app:", "run_command": "run:"}   # keys = a pad / mode / profile /
                                                                              # touchpad name / scroll direction
VOICE_SLEEP = ("voice_sleep", "voice_wake", "voice_toggle")      # act even while tracking is off, and while asleep
CLICKS = ("left_click", "left_tap", "right_click", "right_tap", "middle_click", "middle_tap", "double_click",
          "left_toggle", "right_toggle", "middle_toggle")
POINTER = "move_pointer"    # gesture touchpad (any gesture can take the pointer: pinch, OK, kiss
                            # ...): a hand trigger -> the pointer follows the hand;
                            # a face/head trigger -> a clutch: while it is on, the head moves the pointer


REPEATS = ("left_tap", "right_tap", "middle_tap", "press_keys", "gamepad_tap")   # actions with a repeat interval
                    # (ms): press and release, repeated at that interval while the trigger is held
# Mouse buttons, keys and controller buttons can each be done three ways: held while the trigger is on, pressed (once,
# or again and again while it is on: the repeat), or toggled (once = down, again = up). family -> (shown, (hold,
# press, toggle))
WAYS = ("hold", "press", "toggle")
FAMILIES = {
    "left": ("Left mouse button", ("left_click", "left_tap", "left_toggle")),
    "right": ("Right mouse button", ("right_click", "right_tap", "right_toggle")),
    "middle": ("Middle mouse button", ("middle_click", "middle_tap", "middle_toggle")),
    "keys": ("Keys", ("keys", "press_keys", "keys_toggle")),
    "gamepad": ("Game controller button", ("gamepad", "gamepad_tap", "gamepad_toggle")),
}
WAY_NAMES = {"hold": "Held while the gesture is on", "press": "Pressed (once, or repeated while it is on)",
             "toggle": "Toggled: first time down, next time up"}
GAMEPAD_ACTIONS = FAMILIES["gamepad"][1]
KEY_ACTIONS = FAMILIES["keys"][1]


def family_of(action):
    """An action -> (family, way), or (None, None) for actions that are done one way only."""
    for fam, (_, acts) in FAMILIES.items():
        if action in acts:
            return fam, WAYS[acts.index(action)]
    return None, None


NAME_MAX = 60


def binding(trigger, action, keys="", modes=MODES, hold_still=False, enabled=True, repeat=0, gap=0.0, name=""):
    """enabled: off = kept but does nothing (e.g. to switch dwell click off). repeat: for presses, ms between
    presses while the trigger is held (0 = once). gap: counting in a row, the trigger's gesture back within this many
    seconds is the same one (0 = the profile's repeat_gap). name: the person's own name for it ("" = none: the
    trigger is shown)."""
    return {"trigger": trigger, "action": action, "keys": keys, "modes": list(modes), "hold_still": hold_still,
            "enabled": enabled, "repeat": int(repeat), "gap": float(gap), "name": str(name)[:NAME_MAX].strip()}


BUILT_IN_NAMES = ("On/off key",)        # names the app gives bindings itself: shown in the app's language


def title(b):
    """What a binding is called on screen: its name, else its trigger described. A name the app gave it itself is
    shown translated (it is stored in English: the profile may be made before the language is chosen)."""
    name = b.get("name")
    if name in BUILT_IN_NAMES:
        from .i18n import tr
        return tr(name)
    return name or describe(b["trigger"])


HELD = "@"                              # "Kiss@1.5": the trigger once Kiss has been on for 1.5 s without a break
HOLD_MIN_S, HOLD_MAX_S = 0.1, 30.0


def held_of(trigger):
    """'Kiss@1.5' -> ('Kiss', 1.5); without a hold time -> (trigger, 0.0)."""
    base, sep, s = (trigger or "").rpartition(HELD) if isinstance(trigger, str) else ("", "", "")
    if not sep:
        return trigger, 0.0
    try:
        return base, float(s)
    except ValueError:
        return trigger, 0.0


def with_hold(trigger, seconds):
    """A trigger with a hold time ('Kiss', 1.5 -> 'Kiss@1.5'; 0 -> the trigger itself)."""
    return trigger if not seconds else "%s%s%g" % (trigger, HELD, round(float(seconds), 2))


def gestures_of(trigger):
    """The single gestures a trigger is made of ('Kiss@1.5' -> {Kiss}; 'Rock>Kiss' -> {Rock, Kiss})."""
    from .combos import parts
    base = held_of(trigger)[0]
    return parts(base) or {base}


def uses_face(trigger):
    """Whether a trigger needs a face expression (eyebrows, smile, kiss, winks ...), also counted, held or as a part
    of a combination. Not the open mouth (the mouth click belongs to the head pointer)."""
    from .gesturenames import FACE, repeat_of
    return any(repeat_of(g)[0] in FACE for g in gestures_of(trigger))


def active(bindings, mode):
    """The bindings that act in this mode (switched on, mode ticked)."""
    return [b for b in bindings if b.get("enabled", True) and mode in b["modes"]]


def on_off_binding(key="End"):
    """The on/off key as a binding (Key:end -> Tracking on/off, every mode): it can be switched off or changed like
    any other. None for no key."""
    key = (key or "").strip().lower()
    if not key or key == "none":
        return None
    return binding(KEY + key.replace("+", " "), "tracking_toggle", name=BUILT_IN_NAMES[0])


def default_bindings():
    """A new profile: open mouth = left click where you point (desktop, mouse-like, gestures only); the End key
    switches tracking on and off."""
    return [binding("Mouth_Open", "left_click", modes=("screen", "direct", "gestures"), hold_still=True),
            on_off_binding()]


def add_gestures_mode(bindings):
    """Profiles from before the "gestures" mode: what worked on the desktop works there too."""
    return [dict(b, modes=b["modes"] + ["gestures"]) if "screen" in b["modes"] and "gestures" not in b["modes"]
            else b for b in bindings]


KEY = "Key:"            # key triggers: "Key:f13", "Key:ctrl alt k" (keys joined by spaces: "+" joins combinations)


def key_codes(t):
    """A key trigger -> its Linux key codes ("Key:ctrl f13" -> [29, 183]); None for anything else or unknown keys."""
    if not isinstance(t, str) or not t.startswith(KEY):
        return None
    from .keynames import parse
    try:
        codes = parse(t[len(KEY):].replace(" ", "+"))
    except ValueError:
        return None
    return codes or None


def key_trigger(keys):
    """Keys as typed ("ctrl+f13") -> the key trigger ("Key:ctrl f13"); "" when there are no keys. Raises ValueError
    on an unknown key name."""
    from .keynames import parse, text
    codes = parse(keys)
    return KEY + text(codes).replace("+", " ") if codes else ""


def key_label(t):
    """"Key:ctrl f13" -> "Ctrl+F13"."""
    from .keynames import SHOWN
    return "+".join(SHOWN.get(p) or (p.upper() if len(p) == 1 or p[0] == "f" and p[1:].isdigit() else p.capitalize())
                    for p in t[len(KEY):].split())


def single(g):
    """One gesture, possibly counted ("Kiss_x26"): a known face / hand / head trigger, a voice command "Say:<name>"
    (voice.py, recorded by the user) or a key "Key:<keys>"; any count from 1 to MAX_COUNT, except a dwell (once)."""
    if not isinstance(g, str):
        return False
    base, k = repeat_of(g)
    if k > MAX_COUNT:
        return False
    if base.startswith("Say:"):
        return len(base) > 4
    if key_codes(base) is not None:
        return True
    return base in TRIGGERS and repeat_of(base)[1] == 1 and (k == 1 or base != "Dwell")


def holdable(g):
    """Can this single gesture be held for a time? Not the moments (a nod, a dwell)."""
    return repeat_of(g)[0] not in MOMENTS


def is_trigger(t):
    """A trigger that can fire: one gesture (single()), or a combination of them (combos.py), optionally held for a
    while ("@1.5": not the moments)."""
    from .combos import is_combo, parse
    base, s = held_of(t)
    if s:                                       # held for a while: the base must be a trigger, the time sensible
        if not (HOLD_MIN_S <= s <= HOLD_MAX_S and HELD not in base and is_trigger(base)):
            return False
        steps = parse(base)                     # (a combination's hold is its last step's)
        return all(holdable(g) for g, _ in steps[-1]) if steps else holdable(base)
    return single(t) or is_combo(t)


def clean(raw):
    """Bindings as read from a file -> valid ones only (unknown triggers/actions dropped)."""
    out = []
    for b in raw if isinstance(raw, list) else []:
        if isinstance(b, dict) and b.get("action") == "precision":
            # "Slower pointer (precision)" is gone (obsolete with several touchpads): the same gesture
            # now moves the pointer with the slow, steady Precise touchpad
            b = dict(b, action="move_pointer", keys="Precise")
        if not isinstance(b, dict) or not is_trigger(b.get("trigger")) or b.get("action") not in ACTIONS:
            continue
        modes = [m for m in b.get("modes", MODES) if m in MODES]
        try:
            repeat = max(0, min(int(b.get("repeat", 0)), 60000))
        except (TypeError, ValueError):
            repeat = 0
        try:
            gap = max(0.0, min(float(b.get("gap", 0.0)), 2.0))
        except (TypeError, ValueError):
            gap = 0.0
        out.append(binding(b["trigger"], b["action"], str(b.get("keys", "")), modes, bool(b.get("hold_still", False)),
                           bool(b.get("enabled", True)), repeat, gap, str(b.get("name", "") or "")))
    return out


def pointer_triggers(bindings):
    """(hand triggers, other triggers) of the "Move the pointer" bindings."""
    trig = {repeat_of(b["trigger"])[0] for b in bindings if b["action"] == POINTER}
    hand = {t for t in trig if t in HAND}
    return hand, trig - hand


def pointer_pads(bindings):
    """[(trigger without its count, touchpad name)] of the "Move the pointer" bindings, in order ("" = Normal)."""
    return [(repeat_of(b["trigger"])[0], b["keys"]) for b in bindings if b["action"] == POINTER]


def uses_gestures(bindings):
    """Trigger names that need gestures.py (not the head ones, not voice commands)."""
    out = set()
    for b in bindings:
        for t in gestures_of(b["trigger"]):     # (a combination needs its two gestures, a held one its gesture)
            if t not in HEAD and repeat_of(t)[0] not in MARKER and not t.startswith(("Say:", KEY)):
                out.add(t)
            elif (t.startswith(KEY) or repeat_of(t)[0] in MARKER) and repeat_of(t)[1] > 1:
                out.add(t)                      # (keys and markers are counted in a row by gestures.py)
    return out


def from_old(raw):
    """Old flat settings (before profiles) -> bindings, so nothing the user set is lost:
    click_/freeze_<mode> (mouth click / hold still per mode), act_* (Gestures tab), gesture_<G>_keys +
    gestures_joystick (games mode keys), roll_strafe + strafe_*_code (tilt = strafe keys)."""
    from .keynames import text
    get = lambda k, d=None: raw.get(k, d)
    out = []
    # what clicked: act_left_click etc. (default: the mouth), in the modes with click_<mode> on
    click_modes = [m for m in OLD_MODES if get("click_" + m, m != "joystick")]
    freeze_modes = [m for m in OLD_MODES if get("freeze_" + m, m != "joystick")]
    sources = {a: get("act_" + a, "Mouth_Open" if a == "left_click" else "none")
               for a in ("left_click", "double_click", "right_click")}
    for action, src in sources.items():
        if src in ("none", "", None) or src not in TRIGGERS or not click_modes:
            continue
        # hold still where it was on; modes differing in it get their own binding
        for hold in (True, False):
            modes = [m for m in click_modes if (m in freeze_modes) == hold]
            if modes:
                out.append(binding(src, action, modes=modes, hold_still=hold))
    # the mouth also held the pointer still where clicking with it was off (mouse-like "lifting")
    mouth_clicks = [m for m in click_modes if "Mouth_Open" in sources.values()]
    lift = [m for m in freeze_modes if m not in mouth_clicks]
    if lift:
        out.append(binding("Mouth_Open", "pause_pointer", modes=lift))
    mag = get("act_magnifier", "none")
    if mag in TRIGGERS:
        out.append(binding(mag, "magnifier"))
    if get("gestures_joystick", False):
        for g in GESTURES:
            keys = get("gesture_%s_keys" % g, "")
            if not keys and get("gesture_%s_code" % g):
                keys = text([get("gesture_%s_code" % g)])
            if keys:
                out.append(binding(g, "keys", keys, modes=("joystick",)))
    if get("roll_strafe", False):
        for side, default in (("left", 30), ("right", 32)):
            out.append(binding("Tilt_" + side.capitalize(), "keys", text([get("strafe_%s_code" % side, default)]),
                               modes=("joystick",)))
    return out


NAMES = {
    "Mouth_Open": "Open mouth", "Tilt_Left": "Tilt head left", "Tilt_Right": "Tilt head right",
    "Dwell": "Keep the pointer still (dwell)", "Nod": "Nod (yes)", "Shake": "Shake your head (no)",
    "Brows_Up": "Raise eyebrows", "Frown": "Frown", "Kiss": "Kiss (lips forward)", "Smile": "Smile",
    "Wink_Left": "Wink left eye", "Wink_Right": "Wink right eye",
    "Mouth_Left": "Mouth to the left", "Mouth_Right": "Mouth to the right", "Teeth": "Show your upper teeth",
    "Brow_Left_Up": "One eyebrow up: left", "Brow_Right_Up": "One eyebrow up: right",
    "Lip_Up": "Lower lip up (pout)", "Lips_In": "Lips in", "Look_Left": "Eyes far left",
    "Look_Right": "Eyes far right", "Look_Up": "Eyes far up", "Look_Down": "Eyes far down",
    "Open_Palm": "Open hand", "Closed_Fist": "Fist", "Pointing_Up": "Finger up", "Thumb_Up": "Thumb up",
    "Thumb_Down": "Thumb down", "Victory": "Victory (V)", "ILoveYou": "I-love-you", "Point_Left": "Point left",
    "Point_Right": "Point right", "Point_Down": "Point down", "OK": "OK sign", "Pinch": "Pinch",
    "Rock": "Rock (horns)", "Call_Me": "Call me", "Gun": "Gun (L shape)",
    **{"Fingers_%d" % n: "%d finger%s" % (n, "" if n == 1 else "s") for n in range(6)},
}


def describe(trigger):
    """'Right_Thumb_Up_x2' -> 'Thumb up, twice (right hand)'; 'Kiss_x3' -> 'Kiss, 3 times'; 'Say:centreren' ->
    'Say "centreren"'."""
    base, held = held_of(trigger)
    if held:
        return tr("%s, held %s s") % (describe(base), "%g" % held)
    from .combos import describe as describe_combo, is_combo
    if is_combo(trigger):                       # (before voice commands: "Say:hi>Kiss" is a combination)
        return describe_combo(trigger, describe)
    t, count = repeat_of(trigger)
    times = tr(", twice") if count == 2 else (tr(", %d times") % count if count > 2 else "")
    if t.startswith("Say:"):
        return tr('Say "%s"') % t[4:] + times
    if t.startswith(KEY):
        return tr("Key %s") % key_label(t) + times
    if t in MARKER:
        k, _, w = t[len("Marker_"):].partition("_")
        name = tr("Marker %s shown") % k if not w else tr(MARKER_WAYS[w]) % k
        return name + times
    twice = count > 1
    hand = ""
    for side in ("Left", "Right"):
        if t.startswith(side + "_") and t[len(side) + 1:] in NAMES and t not in NAMES:
            t, hand = t[len(side) + 1:], " (%s hand)" % side.lower()    # " (left hand)" / " (right hand)"
    shaky = twice and t not in FACE and t not in HEAD   # hand repeats: recognition flicker makes false ones
    if t.startswith("Fingers_") and t[8:].isdigit():
        name = (tr("%d finger") if t[8:] == "1" else tr("%d fingers")) % int(t[8:])
    else:
        name = tr(NAMES.get(t, t))
    return (name + times + (tr(hand) if hand else "")
            + (tr(" (may misfire)") if shaky else ""))


MARKER_WAYS = {"Up": "Marker %s upright", "Left": "Marker %s top to your left",
               "Down": "Marker %s upside down", "Right": "Marker %s top to your right",
               "Tilt_Left": "Marker %s tilted to your left", "Tilt_Right": "Marker %s tilted to your right",
               "Left_Near": "Marker %s left edge towards the camera",
               "Right_Near": "Marker %s right edge towards the camera",
               "Top_Near": "Marker %s top edge towards the camera",
               "Bottom_Near": "Marker %s bottom edge towards the camera",
               "Turn_Left": "Marker %s turned a step to your left", "Turn_Right": "Marker %s turned a step to your right"}


def action_name(action):
    """The shown name of an action, in the current language."""
    return tr(ACTIONS[action][0])


# hand gestures that show up together on one hand: by definition (Open_Palm = 5 fingers ...) and measured
# on the sample video (share of the rarer name): Pinch+Fingers_1 86%,
# Gun/Point_Down/Rock/Call_Me+Fingers_2 100%, Point_Down+Gun 100%, Point_Right+Gun 41%, OK+Fingers_5 89%,
# Thumb_Up+Fingers_5 100% (5 of 5), Call_Me+Pinch 57%, Point_Left/Right+Fingers_1
TOGETHER = [("Open_Palm", "Fingers_5"), ("Closed_Fist", "Fingers_0"), ("Victory", "Fingers_2"),
            ("Pointing_Up", "Fingers_1"), ("ILoveYou", "Fingers_3"), ("Pinch", "Fingers_1"), ("Gun", "Fingers_2"),
            ("Point_Down", "Fingers_2"), ("Rock", "Fingers_2"), ("Call_Me", "Fingers_2"), ("Gun", "Point_Down"),
            ("Gun", "Point_Right"), ("Gun", "Point_Left"), ("OK", "Fingers_5"), ("Thumb_Up", "Fingers_5"),
            ("Call_Me", "Pinch"), ("Point_Left", "Fingers_1"), ("Point_Right", "Fingers_1"),
            ("Thumb_Up", "Fingers_1"), ("Thumb_Down", "Fingers_1")]
# overlap protection: in each pair the first is the more
# specific shape and wins; a hand-specific trigger (Right_X) wins over X


def protect(on, bound):
    """Triggers that are on now -> the ones that may act: a general one is dropped while a more specific
    overlapping one is on AND bound (e.g. Pinch bound and seen: Fingers_1 is ignored). Unbound specific
    shapes do not block anything, so binding only Fingers_1 still works with a pinch."""
    out = set(on)
    for t in on:
        base, side, twice = _base(t)
        if twice:
            continue
        blockers = set()
        if side is None:
            blockers |= {"Left_" + base, "Right_" + base}
        for spec, gen in TOGETHER:
            if base == gen:
                blockers |= {spec} if side is None else {spec, "%s_%s" % (side, spec)}
                if side is None:
                    blockers |= {"Left_" + spec, "Right_" + spec}
        if any(x in on and x in bound for x in blockers):
            out.discard(t)
    return out


def _base(t):
    """'Right_Pinch_x2' -> ('Pinch', 'Right', True) (True: repeated, twice or more)."""
    t, count = repeat_of(t)
    twice = count > 1
    for side in ("Left", "Right"):
        if t.startswith(side + "_") and t[len(side) + 1:] in HAND and t not in NAMES:
            return t[len(side) + 1:], side, twice
    return t, None, twice


def overlaps(bindings, mode):
    """Warnings for switched-on bindings of this mode whose triggers can happen at the same time but
    do different things. Text lines."""
    act = active(bindings, mode)
    together = {frozenset(p) for p in TOGETHER}
    out, seen = [], set()
    for k, a in enumerate(act):                 # the very same binding twice: one is enough
        if any((a["trigger"], a["action"], a["keys"]) == (b["trigger"], b["action"], b["keys"]) for b in act[:k]):
            line = tr("%s (%s) is there twice: remove one") % (describe(a["trigger"]), action_name(a["action"]))
            if line not in out:
                out.append(line)
    singles = {x["trigger"] for x in act}
    for b in bindings:                          # a double that is not on here while its single is
        base, count = repeat_of(b["trigger"])
        if b.get("enabled", True) and mode not in b["modes"] and count > 1 and base in singles:
            line = tr("%s (%s) is not ticked for this mode: here doing it twice just does %s") % (
                describe(b["trigger"]), action_name(b["action"]), describe(base))
            if line not in out:
                out.append(line)
    for a in act:
        for b in act:
            if a is b or (a["action"], a["keys"]) == (b["action"], b["keys"]):
                continue
            key = frozenset((id(a), id(b)))
            if key in seen:
                continue
            seen.add(key)
            (na, sa, da), (nb, sb, db) = _base(a["trigger"]), _base(b["trigger"])
            why = None
            if na == nb and da != db:
                if a["action"] == POINTER or b["action"] == POINTER:
                    why = tr("the single counts only after 0.6 s held, so the double can come first")
                else:
                    continue                    # handled: the single waits 0.6 s (engine)
            elif na == nb and da == db and (sa is None) != (sb is None):
                spec, gen = (a, b) if sa else (b, a)
                why = tr("protected: %s wins, %s is ignored while that hand does it") % (
                    describe(spec["trigger"]), describe(gen["trigger"]))
            elif da == db and frozenset((na, nb)) in together and (sa == sb or sa is None or sb is None):
                first = next(p[0] for p in TOGETHER if frozenset(p) == frozenset((na, nb)))
                spec, gen = (a, b) if na == first else (b, a)
                why = tr("often seen together; protected: %s wins, %s is ignored meanwhile") % (
                    describe(spec["trigger"]), describe(gen["trigger"]))
            if why:
                out.append(tr("%s (%s) and %s (%s): %s") % (describe(a["trigger"]), action_name(a["action"]),
                                                            describe(b["trigger"]), action_name(b["action"]), why))
    return out
