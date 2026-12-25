"""Where the pointer is. On Wayland a program cannot read it (the app runs through Xwayland there, which knows it only
over its own windows), but in desktop mode the head pointer is put in place by the app itself: that place is used
(HEAD, set by the app). A real mouse moving the pointer on Wayland is not seen."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QCursor

HEAD = None             # a callable: (x, y) where the app put the pointer last, or None


def pos():
    from ..system import wayland
    if HEAD is not None and wayland():
        p = HEAD()
        if p is not None:
            return QPoint(int(p[0]), int(p[1]))
    return QCursor.pos()


_X = None               # (libX11, display, root) for left_down, opened once; False = not available


def left_down():
    """Whether the left mouse button is down now (any mouse, also the app's own virtual one), or None when that
    cannot be known (Wayland: only over the app's own windows; no X display)."""
    import sys
    if sys.platform == "win32":
        import ctypes
        return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
    from ..system import wayland
    if wayland():
        return None
    global _X
    if _X is None:
        import ctypes
        try:
            x = ctypes.CDLL("libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
            d = x.XOpenDisplay(None)
            _X = (x, d, x.XDefaultRootWindow(d)) if d else False
        except OSError:
            _X = False
    if not _X:
        return None
    import ctypes
    x, d, root = _X
    win, i, m = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_uint()
    x.XQueryPointer(d, root, ctypes.byref(win), ctypes.byref(win), ctypes.byref(i), ctypes.byref(i),
                    ctypes.byref(i), ctypes.byref(i), ctypes.byref(m))
    return bool(m.value & (1 << 8))     # Button1Mask
