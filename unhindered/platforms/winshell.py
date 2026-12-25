"""What the Windows shell knows: the installed programs (everything in the Start menu, Store apps too), their icons,
starting them, and the cameras by name. Through COM (ctypes; no extra package), on whichever thread asks."""
import ctypes
import os
import subprocess
import threading
from pathlib import Path

from .winuia import GUID, Com, ComError, _ole

APPS = "shell:AppsFolder"
IID_ITEM, IID_ITEM2 = "43826d1e-e718-42ee-bc55-a1e261c37bfe", "7e9fb0d3-919f-4307-ab2e-9b1860310c93"
IID_ENUM, BHID_ENUM = "70629033-e363-4a28-a567-0db78006e6d7", "94f60519-2850-4924-aa5a-d15e84868039"
IID_IMAGES = "bcc18b79-ba16-442f-80c4-8a59c30c463b"
TARGET = ("b9b4b3fc-2b51-4a42-b5d8-324146afcf25", 2)       # System.Link.TargetParsingPath
NAME, INSIDE = 0, 0x80018001                                # display name; the name inside its folder (the app's id)
ICON = 48


class Shell(Com):
    """A COM object used and let go of on the thread that made it."""

    def _let_go(self, ptr):
        table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(ptr)


_READY = threading.local()


def _com():
    """COM on this thread (the window's thread has it already: then this changes nothing)."""
    if not getattr(_READY, "on", False):
        ctypes.WinDLL("ole32").CoInitializeEx(None, 2)
        _READY.on = True


def _item(name, iid):
    _com()
    sh, ptr = ctypes.WinDLL("shell32"), ctypes.c_void_p()
    sh.SHCreateItemFromParsingName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    hr = sh.SHCreateItemFromParsingName(name, None, ctypes.byref(GUID(iid)), ctypes.byref(ptr))
    if hr < 0 or not ptr.value:
        raise ComError("0x%08x" % (hr & 0xFFFFFFFF))
    return Shell(ptr.value)


def _string(obj, n, types=(), *args):
    """A method that gives back text to free with CoTaskMemFree."""
    ptr = obj.get(n, ctypes.c_void_p, types, *args)
    if not ptr:
        return ""
    ole = ctypes.WinDLL("ole32")
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    try:
        return ctypes.wstring_at(ptr)
    finally:
        ole.CoTaskMemFree(ptr)


class _KEY(ctypes.Structure):
    _fields_ = [("id", GUID), ("pid", ctypes.c_ulong)]


def apps():
    """[{id, name, icon, exec, wmclass}] of the programs in the Start menu, as launch.app_entries() gives them. The
    icon is named "app:<id>" (icon() draws it)."""
    try:
        folder = _item(APPS, IID_ITEM)
        found = folder.obj(3, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p), None, ctypes.byref(GUID(BHID_ENUM)),
                           ctypes.byref(GUID(IID_ENUM)))
    except (ComError, OSError, AttributeError):
        return []
    key = _KEY(GUID(TARGET[0]), TARGET[1])
    out = []
    while found is not None:
        ptr, got = ctypes.c_void_p(), ctypes.c_ulong()
        try:
            found.call(3, (ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p), 1, ctypes.byref(ptr), ctypes.byref(got))
        except ComError:
            break
        if not got.value or not ptr.value:
            break
        item = Shell(ptr.value)
        try:
            name, inside = (_string(item, 5, (ctypes.c_uint,), k) for k in (NAME, INSIDE))
        except ComError:
            continue
        target = ""
        try:
            more = item.obj(0, (ctypes.c_void_p,), ctypes.byref(GUID(IID_ITEM2)))
            target = _string(more, 17, (ctypes.c_void_p,), ctypes.byref(key))
        except ComError:
            pass                                # (a Store app: no file of its own)
        if not name or not inside or _not_a_program(name, inside, target):
            continue
        stem = "" if target.startswith("::") else Path(target.replace("\\", "/")).stem.lower() if target else ""
        out.append({"id": inside, "name": name, "icon": "app:" + inside, "exec": '"%s"' % target if target else "",
                    "wmclass": stem or short_name(inside)})
    return sorted(out, key=lambda a: a["name"].lower())


def short_name(app_id):
    """The program's part of a Windows app id: "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App" -> "calculator"."""
    return app_id.split("_", 1)[0].rsplit(".", 1)[-1].lower().replace("windows", "", 1)


def _not_a_program(name, inside, target):
    """The Start menu also lists web links, help files and uninstallers."""
    end = target.lower().rsplit(".", 1)[-1] if "." in target else ""
    return inside.lower().startswith(("http:", "https:")) or end in ("url", "htm", "html", "txt", "rtf", "chm", "pdf") \
        or "uninstall" in name.lower() or "unins0" in target.lower()


def icon(app_id):
    """The program's icon as a QImage, or None."""
    from PySide6.QtGui import QImage

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]
    try:
        bmp = _item(APPS + "\\" + app_id, IID_IMAGES).get(3, ctypes.c_void_p, (SIZE, ctypes.c_int), SIZE(ICON, ICON), 0)
    except (ComError, OSError, AttributeError):
        return None
    if not bmp:
        return None
    gdi = ctypes.WinDLL("gdi32")
    gdi.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    try:
        head = (ctypes.c_byte * 104)()          # DIBSECTION: BITMAP (32 bytes), then BITMAPINFOHEADER
        if gdi.GetObjectW(bmp, 104, head) < 32:
            return None
        w, h, line = (ctypes.c_long.from_buffer(head, k).value for k in (4, 8, 12))
        bits, up = ctypes.c_void_p.from_buffer(head, 24).value, ctypes.c_long.from_buffer(head, 40).value > 0
        if not bits or line != w * 4:
            return None
        img = QImage(ctypes.string_at(bits, line * abs(h)), w, abs(h), line, QImage.Format_ARGB32_Premultiplied).copy()
        return img.mirrored(False, True) if up else img
    finally:
        gdi.DeleteObject(bmp)


def _plain_start():
    """A packaged app looks for its libraries in its own folder first; programs it starts must not."""
    import sys
    if getattr(sys, "frozen", False):
        ctypes.windll.kernel32.SetDllDirectoryW(None)


def start_app(app_id):
    """Start a program of the Start menu. -> None, or why not."""
    _plain_start()
    try:
        os.startfile(APPS + "\\" + app_id)
    except OSError as e:
        return e.strerror or str(e)
    return None


def run(command):
    """Run a command line as Windows takes it ("notepad C:\\notes.txt"), or open a file, folder or web address. The
    app's network lock is a firewall rule for its own program: programs started here are free of it."""
    command = os.path.expandvars(command.strip())
    if command.startswith("xdg-open "):         # (the same word as on Linux)
        command = command[9:].strip().strip("'\"")
        command = os.path.expanduser(command)
        opened = True
    else:
        opened = "://" in command.split(" ", 1)[0] or os.path.exists(command.strip('"'))
    if not command:
        return "empty command"
    _plain_start()
    try:
        if opened:
            os.startfile(command.strip('"'))
        else:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x00000200, cwd=os.path.expanduser("~"))   # CREATE_NEW_PROCESS_GROUP
    except OSError as e:
        return e.strerror or str(e)
    return None


# --- cameras --------------------------------------------------------------------------------------------------------
def cameras():
    """[(name, device path)] of the cameras in the order DirectShow gives them (OpenCV's camera numbers). Nothing is
    opened."""
    _com()
    ole = ctypes.WinDLL("ole32")
    ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
    ptr = ctypes.c_void_p()
    if ole.CoCreateInstance(ctypes.byref(GUID("62be5d10-60eb-11d0-bd3b-00a0c911ce86")), None, 1,
                            ctypes.byref(GUID("29840822-5b84-11d0-bd3b-00a0c911ce86")), ctypes.byref(ptr)) < 0:
        return []
    out = []
    try:
        them = Shell(ptr.value).obj_first(3, (ctypes.c_void_p,), ctypes.byref(GUID("860bb310-5d01-11d0-bd3b-00a0c911ce86")),
                                          after=((ctypes.c_ulong,), (0,)))
        while them is not None:                 # (None: no cameras)
            one, got = ctypes.c_void_p(), ctypes.c_ulong()
            them.call(3, (ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p), 1, ctypes.byref(one), ctypes.byref(got))
            if not got.value or not one.value:
                break
            bag = Shell(one.value).obj(9, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p), None, None,
                                       ctypes.byref(GUID("55272a00-42cb-11ce-8135-00aa004bb851")))
            out.append((_property(bag, "FriendlyName") or "camera %d" % len(out), _property(bag, "DevicePath")))
    except (ComError, OSError):
        pass
    return out


def _property(bag, name):
    v = (ctypes.c_byte * 24)()                  # VARIANT: its kind, then at 8 the value
    try:
        bag.call(3, (ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p), name, v, None)
    except ComError:
        return ""
    ptr = ctypes.c_void_p.from_buffer(v, 8).value
    if ctypes.c_ushort.from_buffer(v).value != 8 or not ptr:                 # VT_BSTR
        return ""
    try:
        return ctypes.wstring_at(ptr, _ole().SysStringLen(ptr))
    finally:
        _ole().SysFreeString(ptr)
