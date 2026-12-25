"""A colour filter for the whole screen, for colour blindness: colours a person cannot tell apart are shifted into
colours they can ("daltonize": the lost difference, from a simulation of the colour vision (Machado, Oliveira and
Fernandes 2009), is moved to the channels that still work).

Linux (X11): the display's colour transformation matrix (RandR output property "CTM", applied by the graphics chip to
everything on the screen: no cost, any desktop). Windows: its built-in colour filters (Settings > Accessibility >
Colour filters), switched on through their registry settings and their own shortcut.
Kinds: "protan" (red weak), "deutan" (green weak, the most common), "tritan" (blue weak); "off".
"""
import subprocess

import numpy as np

KINDS = ("protan", "deutan", "tritan")
# simulation of each kind at full severity (linear RGB), Machado et al. 2009
SIMULATE = {"protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
            "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
            "tritan": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}
# where the lost difference goes (Fidaner et al.): red-green loss into green and blue; blue loss into red and green
SHIFT = {"protan": [[0, 0, 0], [0.7, 1, 0], [0.7, 0, 1]], "deutan": [[0, 0, 0], [0.7, 1, 0], [0.7, 0, 1]],
         "tritan": [[1, 0, 0.7], [0, 1, 0.7], [0, 0, 0]]}


def matrix(kind, strength=1.0):
    """3x3 colour matrix for this kind: identity + strength x shift x (identity - simulation)."""
    i = np.eye(3)
    if kind not in KINDS:
        return i
    return i + strength * np.array(SHIFT[kind]) @ (i - np.array(SIMULATE[kind]))


# --- Linux: the RandR CTM property ----------------------------------------------------------------------------------
def ctm_words(m):
    """A 3x3 matrix -> the 18 numbers xrandr takes for CTM: per entry a 64-bit sign-magnitude S31.32 fixed point
    number, as its low and high 32-bit halves (row by row)."""
    out = []
    for v in np.asarray(m, float).ravel():
        mag = int(round(abs(v) * 2 ** 32))
        if v < 0:
            mag |= 1 << 63
        out += [mag & 0xFFFFFFFF, mag >> 32]
    return out


def outputs_with_ctm(props):
    """Connected outputs whose properties list CTM (from `xrandr --props`)."""
    found, current = [], None
    for line in props.splitlines():
        if line and not line[0].isspace():
            parts = line.split()
            current = parts[0] if len(parts) > 1 and parts[1] == "connected" else None
        elif current and line.strip().startswith("CTM:") and current not in found:
            found.append(current)
    return found


def _linux(m):
    props = subprocess.run(["xrandr", "--props"], capture_output=True, text=True, timeout=10).stdout
    outs = outputs_with_ctm(props)
    if not outs:
        return "this display has no colour matrix (CTM): the filter cannot be shown here"
    words = ",".join(str(w) for w in ctm_words(m))
    for o in outs:
        r = subprocess.run(["xrandr", "--output", o, "--set", "CTM", words], capture_output=True, text=True, timeout=10)
        if r.returncode:
            return "xrandr: %s" % (r.stderr.strip() or r.returncode)
    return None


# --- Windows: the built-in colour filters ---------------------------------------------------------------------------
WINDOWS_TYPES = {"protan": 4, "deutan": 3, "tritan": 5}     # FilterType of Windows' own colour filters


def _windows(kind):
    import winreg
    key = r"Software\Microsoft\ColorFiltering"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        try:
            on_before = winreg.QueryValueEx(k, "Active")[0] == 1
        except OSError:
            on_before = False
        winreg.SetValueEx(k, "HotkeyEnabled", 0, winreg.REG_DWORD, 1)
        if kind in WINDOWS_TYPES:
            winreg.SetValueEx(k, "FilterType", 0, winreg.REG_DWORD, WINDOWS_TYPES[kind])
    want = kind in WINDOWS_TYPES
    if want != on_before:                       # Windows applies it through its own shortcut: Win+Ctrl+C toggles
        from .keynames import CODES
        from .outputs import VirtualMouse
        keys = VirtualMouse()
        seq = (CODES["super"], CODES["ctrl"], CODES["c"])
        for code in seq:
            keys.button(True, code)
        for code in reversed(seq):
            keys.button(False, code)
    return None


def apply(kind, strength=1.0):
    """Show the filter (kind "off": the normal colours again). -> None, or why it could not."""
    from .system import PLATFORM
    try:
        if PLATFORM == "linux":
            return _linux(matrix(kind, strength))
        if PLATFORM == "windows":
            return _windows(kind)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return "not available on this system yet"
