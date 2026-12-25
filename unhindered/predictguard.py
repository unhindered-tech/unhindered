"""Where word suggestions in any program may show. Typing is followed from the keyboard in programs that do not report
their text, so without a guard a game's WASD presses looked like typing. Suggestions stay away from:

- programs on the "never in" list (app key predict_skip: names or * ? patterns, matched against the program's window
  class names, lower case); by default games started through Steam / Proton ("steam_app_*") and Windows programs run
  through Wine ("*.exe");
- a program filling the whole screen (a game, a video, a presentation; app key predict_skip_fullscreen);
- Games mode (the head drives a game; app key predict_skip_games).
"""
import fnmatch

DEFAULT_SKIP = "steam_app_*, *.exe"
SECRET = ("polkit-*", "*-polkit*", "lxpolkit", "gcr-prompter", "pinentry*", "keepassxc", "org.keepassxc.*", "keepass*",
          "*screensaver*", "*-greeter*", "lightdm*", "gnome-keyring*", "seahorse", "kwalletd*", "ksecretd",
          "bitwarden", "1password", "credentialuibroker*", "consent", "logonui")
# ... windows that ask for passwords (authentication agents, keyrings, password managers, lock screens; Windows' own
# credential and administrator prompts): never, whatever the settings


def patterns(text):
    """The "never in" list as typed (comma or line separated) -> lower-case patterns."""
    return [p.strip().lower() for p in str(text or "").replace("\n", ",").split(",") if p.strip()]


def listed(names, text):
    """Whether one of the program's names matches a pattern of the list."""
    pats = patterns(text)
    return any(fnmatch.fnmatchcase(n.lower(), p) for n in names or () for p in pats)


def names_of(cls):
    """A window class as KeyTyping gives it ("instance class", lower case) -> its names."""
    return [n for n in str(cls or "").lower().split() if n]


def add(text, name):
    """The list with one more program (kept as typed; not twice)."""
    name = name.strip().lower()
    if not name or name in patterns(text):
        return str(text or "")
    return (str(text or "").rstrip(", ") + ", " + name).lstrip(", ")


def why_not(cfg, names, full_screen=False, need_on=True):
    """None when suggestions may show for this program, else the reason (for the log). need_on=False: only where
    (saying back what is typed follows the same rules)."""
    if need_on and not cfg.get("predict_anywhere"):
        return "off"
    if any(fnmatch.fnmatchcase(n.lower(), p) for n in names or () for p in SECRET):
        return "a window that asks for passwords"
    if cfg.get("predict_skip_games", True) and cfg.get("mode") == "joystick":
        return "games mode"
    if listed(names, cfg.get("predict_skip", DEFAULT_SKIP)):
        return "never in this program"
    if cfg.get("predict_skip_fullscreen", True) and full_screen:
        return "full screen"
    return None
