"""What this desktop session lets the app do. On Wayland (Ubuntu's default desktop) programs may not look at the
screen, see where the pointer is, see which program is in front or place their windows; some features then cannot
work, and the app says so (Features page) instead of failing silently. X11 and Windows: nothing is limited.

Each limit: (key, what does not work, why, what to do). Texts are English (translated where shown)."""
from .system import wayland

LIMITS = (
    ("screen_text", "Reading the word under a mouse or touchpad pointer, and where it rests",
     "Wayland does not tell programs where the pointer is; the head pointer in desktop mode is known (Unhindered "
     "puts it there). Reading a part of the screen or the whole screen works: the desktop asks once whether "
     "screenshots are allowed."),
    ("loupe", "The loupe and the reading ruler's magnifier style",
     "Wayland does not let programs look at the screen."),
    ("pointer_follow", "The reading ruler following a mouse or touchpad pointer",
     "Wayland does not tell programs where the pointer is; the head pointer in desktop mode is followed."),
    ("caret_place", "Following the typing cursor on the screen (the reading ruler, the highlighted sentence, word "
                    "suggestions under the cursor)",
     "Wayland gives the typing cursor's place inside its window only, not on the screen. Reading from the cursor "
     "and the typing echo still work."),
    ("program_profiles", "A profile per program, for browsers and Qt programs started before Unhindered",
     "Wayland does not tell which program is in front; the accessibility interface does, but these programs join "
     "it only when they start after it was switched on (Unhindered switches it on). Start them again."),
    ("key_triggers", "Keyboard keys as triggers, and the on/off key",
     "Wayland gives keys only to the program in front: keyboard keys are seen only while an Unhindered window "
     "has the keyboard. A switch interface or a pedal works everywhere when read from its own device (General "
     "page, Switches and pedals); a gesture or a sound can switch tracking on and off too."),
    ("colour_filter", "The colour filter for the whole screen",
     "It is set through X11 (xrandr), which Wayland does not use."),
    ("mouse_like", "Mouse-like mode: an even pointer speed",
     "The desktop's own pointer acceleration applies (it cannot be switched off for one device on Wayland). "
     "Desktop mode is not affected."),
)


def limits(on_wayland=None):
    """[(key, what, why)] that do not work in this session ([] on X11 and Windows)."""
    if not (wayland() if on_wayland is None else on_wayland):
        return []
    return [tuple(x) for x in LIMITS]


def limited(key, on_wayland=None):
    return any(k == key for k, _, _ in limits(on_wayland))
