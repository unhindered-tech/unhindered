"""macOS parts (to build and test on a Mac (Apple Silicon: MediaPipe has no Intel Mac wheel); same interfaces as the Linux code).

- VirtualMouse (outputs.py): Quartz CGEventCreateMouseEvent / CGEventPost (relative moves via kCGMouseEventDeltaX/Y
  for games), CGEventCreateScrollWheelEvent2, CGEventCreateKeyboardEvent with macOS virtual key codes (a table from
  the evdev codes in keynames.py). Needs the Accessibility permission.
- Screen (outputs.py): CGEventGetLocation(CGEventCreate(None)), CGWarpMouseCursorPosition, CGDisplayBounds.
- Hotkey (hotkey.py): a CGEventTap (or NSEvent global monitor) for End and "a key is down"; needs Input Monitoring.
- Magnifier (magnifier.py): macOS Zoom (Accessibility; toggled by its keyboard shortcut if enabled).
- lock_screen (ui/app.py): the system lock (e.g. pmset displaysleepnow with "require password").
- Network lock (netguard.py): none yet. Candidate: the app sandbox without the network entitlement (or
  sandbox-exec with a deny-network profile), checked with nettop/lsof like verify-privacy.sh. Until then
  netguard.install refuses (NoLock).
"""
from . import NotSupported


def _todo(what):
    raise NotSupported("macOS: %s is not built yet (unhindered/platforms/mac.py)" % what)


class VirtualMouse:
    def __init__(self, *a, **k):
        _todo("the virtual mouse/keyboard (Quartz CGEvent)")


class Screen:
    def __init__(self, *a, **k):
        _todo("pointer position and screen size (CGWarpMouseCursorPosition)")


class Hotkey:
    def __init__(self, *a, **k):
        _todo("the on/off key and typing detection (CGEventTap)")


class Magnifier:
    def __init__(self, *a, **k):
        _todo("the magnifier (macOS Zoom)")


def lock_screen():
    _todo("the screen lock")
