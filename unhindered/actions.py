"""One set of actions for bindings, pad cells and macro steps: what each can do is the same list (bindings.ACTIONS),
picked with the same picker (ui/actionpick.py) and carried out by the same code (Engine.do_once for a moment,
MouseOutput.apply for a binding whose trigger lasts).

A pad cell's option does the same as a binding: one that holds something (a mouse button, keys, a controller button),
repeats its press or lasts (moving the pointer, scrolling, holding the pointer still) does so while the option's gesture
is held (lasting()). Where there is only a moment (a macro step, an option clicked with a mouse or picked by scanning) a
held action is pressed once instead (AS_PRESS), and the lasting ones do nothing (NOT_ONCE).

A pad cell stores an action as an option string. The pad's own short forms stay as they are (a letter, a key name,
text:, say:, pad:, close, app:, run:, word:N); every other action is "do:<action>:<keys>", with a repeat "do:<action>@<ms>:<keys>".
"""
from .bindings import ACTIONS, CHOICE_ACTIONS, IN_LANGUAGE, OPTION_ACTIONS, REPEATS, TEXT_ACTIONS, action_name
from .i18n import tr

NOT_ONCE = ("move_pointer", "scroll", "pause_pointer")
AS_PRESS = {"left_click": "left_tap", "right_click": "right_tap", "middle_click": "middle_tap", "keys": "press_keys",
            "gamepad": "gamepad_tap"}
DO = "do:"


def once_actions():
    """The actions a moment (a pad cell, a macro step) can do, in the bindings' order."""
    return [a for a in ACTIONS if a not in NOT_ONCE and a not in AS_PRESS]


def option(action, keys="", repeat=0):
    """An action -> the pad option that does it (the pad's own short form where there is one)."""
    keys = (keys or "").strip()
    repeat = int(repeat or 0) if action in REPEATS else 0
    if action in OPTION_ACTIONS:
        return OPTION_ACTIONS[action] + keys if keys else ""
    if action == "pad":
        return "pad:" + (keys or "Keyboard")
    if action == "press_keys" and keys and not repeat:
        return "key:" + keys if len(keys) == 1 else keys
    return "%s%s%s:%s" % (DO, action, "@%d" % repeat if repeat else "", keys)


def from_option(o):
    """A pad option -> (action, keys, repeat) when it is one action (for the dialogs), else None (a letter is typed as
    on the keyboard: shown as "Press keys")."""
    o = (o or "").strip()
    if o.startswith(DO):
        return parse_do(o)
    for action, prefix in OPTION_ACTIONS.items():
        if o.startswith(prefix):
            return action, o[len(prefix):].strip(), 0
    if o.startswith("pad:"):
        return "pad", o[4:].strip(), 0
    if o.startswith("key:"):
        return "press_keys", o[4:], 0
    if o and o != "close" and not o.startswith("word:"):
        return "press_keys", o, 0
    return None


def parse_do(o):
    """"do:<action>[@<ms>]:<keys>" -> (action, keys, repeat), or None when it is not a known action."""
    if not isinstance(o, str) or not o.startswith(DO):
        return None
    name, _, keys = o[len(DO):].partition(":")
    name, _, repeat = name.partition("@")
    if name not in ACTIONS:
        return None
    return name, keys, int(repeat) if repeat.isdigit() and name in REPEATS else 0


def lasting(o):
    """What a pad option does for as long as its gesture is held: (action, keys, repeat), or None for one that is done
    once."""
    got = parse_do(o)
    return got if got is not None and (ACTIONS[got[0]][1] == "hold" or got[2] > 0) else None


def describe(action, keys=""):
    """An action with its settings, in words ("Run a macro (again = stop): Morning")."""
    keys = (keys or "").strip()
    name = action_name(action) if action in ACTIONS else action
    if not keys:
        return name
    if action in CHOICE_ACTIONS or action in TEXT_ACTIONS:
        shown = keys
        if action in ("gamepad", "gamepad_tap", "gamepad_toggle"):
            from .gamepad import part_name
            shown = part_name(keys)
        elif action == "screen_reader":
            from .screenreader import COMMAND_NAMES
            return tr(COMMAND_NAMES[keys]) if keys in COMMAND_NAMES else name
        elif action in IN_LANGUAGE:
            from .ui.choices import LANGUAGE_NAMES
            shown = tr(dict(LANGUAGE_NAMES).get(keys, keys))
        elif action == "start_program":
            from .launch import app_info
            shown = app_info(keys)[0]
        return "%s: %s" % (name, shown)
    from .keynames import nice
    return "%s: %s" % (name, nice(keys))


def short(action, keys=""):
    """A short label for a pad cell: the action's name without its explanation in brackets, and its settings."""
    name = action_name(action).split(" (")[0] if action in ACTIONS else action
    full = describe(action, keys)
    return name + full[len(action_name(action)):] if action in ACTIONS and full.startswith(action_name(action)) \
        else full
