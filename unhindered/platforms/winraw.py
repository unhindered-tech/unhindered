"""Key presses as Windows reports them to programs that ask for raw input, also while another program has the keyboard
(nothing is taken from that program). One listener for the whole app: Windows sends raw input to one window per
process. Everyone who listens gets each press and release as it happens and keeps what it needs; nothing is stored
here."""
import ctypes
import threading
from ctypes import wintypes

KEYBOARD, INPUTSINK, DEVNOTIFY = 6, 0x100, 0x2000
WM_INPUT, WM_QUIT = 0x00FF, 0x0012
BREAK, E0 = 1, 2                                # RAWKEYBOARD flags: let go; an extended key


class _DEVICE(ctypes.Structure):
    _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD),
                ("target", ctypes.c_void_p)]


class _HEADER(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", ctypes.c_void_p),
                ("param", ctypes.c_void_p)]


class _KEYBOARD(ctypes.Structure):
    _fields_ = [("header", _HEADER), ("scan", wintypes.USHORT), ("flags", wintypes.USHORT),
                ("reserved", wintypes.USHORT), ("vk", wintypes.USHORT), ("message", wintypes.UINT),
                ("extra", wintypes.ULONG), ("room", ctypes.c_byte * 32)]


class _CLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("proc", ctypes.c_void_p), ("a", ctypes.c_int), ("b", ctypes.c_int),
                ("instance", ctypes.c_void_p), ("icon", ctypes.c_void_p), ("cursor", ctypes.c_void_p),
                ("brush", ctypes.c_void_p), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


_LOCK, _LISTENERS, _THREAD = threading.Lock(), [], None
error = None


def listen(call):
    """call(vk, scan, extended, down, device) for every key press and release from now on, on the listener's thread
    (quick work only). -> whether Windows reports them."""
    global _THREAD
    with _LOCK:
        _LISTENERS.append(call)
        if _THREAD is None:
            ready = threading.Event()
            _THREAD = threading.Thread(target=_run, args=(ready,), name="raw keys", daemon=True)
            _THREAD.start()
            ready.wait(3)
    return error is None


def unlisten(call):
    with _LOCK:
        if call in _LISTENERS:
            _LISTENERS.remove(call)


def _run(ready):
    global error
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    LRESULT = ctypes.c_ssize_t
    PROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    u.DefWindowProcW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    u.DefWindowProcW.restype = LRESULT
    u.GetRawInputData.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    u.CreateWindowExW.restype = ctypes.c_void_p
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] \
        + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4
    k.GetModuleHandleW.restype, k.GetModuleHandleW.argtypes = ctypes.c_void_p, [wintypes.LPCWSTR]
    head = ctypes.sizeof(_HEADER)

    def proc(hwnd, msg, w, param):
        if msg == WM_INPUT:
            raw, size = _KEYBOARD(), wintypes.UINT(ctypes.sizeof(_KEYBOARD))
            got = u.GetRawInputData(param, 0x10000003, ctypes.byref(raw), ctypes.byref(size), head)      # RID_INPUT
            if 0 < got < 0xFFFF and raw.header.type == 1 and raw.vk not in (0, 255):
                for call in list(_LISTENERS):
                    try:
                        call(raw.vk, raw.scan, bool(raw.flags & E0), not raw.flags & BREAK, raw.header.device or 0)
                    except Exception as e:      # (one listener's mistake must not end the others)
                        print("unhindered: raw keys: %s" % e, flush=True)
        return u.DefWindowProcW(hwnd, msg, w, param)
    keep = PROC(proc)
    here = k.GetModuleHandleW(None)
    cls = _CLASS(proc=ctypes.cast(keep, ctypes.c_void_p).value, instance=here, name="UnhinderedRawKeys")
    u.RegisterClassW(ctypes.byref(cls))
    hwnd = u.CreateWindowExW(0, cls.name, None, 0, 0, 0, 0, 0, ctypes.c_void_p(-3), None, here, None)    # message only
    dev = _DEVICE(1, KEYBOARD, INPUTSINK, hwnd)
    if not hwnd or not u.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(_DEVICE)):
        error = "Windows does not report key presses (%d)" % k.GetLastError()
    ready.set()
    msg = (ctypes.c_byte * 64)()
    while error is None and u.GetMessageW(msg, None, 0, 0) > 0:
        u.DispatchMessageW(msg)
