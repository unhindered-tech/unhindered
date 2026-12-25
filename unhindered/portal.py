"""The desktop's portals (xdg-desktop-portal): the way programs on Wayland ask for what the desktop does not simply
allow. Here: a screenshot for reading text from the screen. GNOME asks the person once ("Allow Applications to
Take Screenshots?"; the answer can be changed in its privacy settings) and then writes the picture to a file in the
Pictures folder: it is read into memory and deleted at once (a picture of the screen must not stay behind).

The portal's answer (the file's address) cannot be unpacked by PySide, so the new file is found instead: a
Screenshot*.png in the Pictures folder that was not there, or changed, since the request."""
import os
import subprocess
import time
from pathlib import Path

WAIT_S = 10.0           # the first time the person is asked: room to answer


def pictures_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return Path(out) if out else Path.home() / "Pictures"


def _shots(folder):
    try:
        return {p: p.stat().st_mtime for p in folder.glob("Screenshot*.png")}
    except OSError:
        return {}


def new_shot(before, after):
    """The file the portal wrote: new, or changed since the request (the newest if several)."""
    fresh = [p for p, t in after.items() if p not in before or t > before[p]]
    return max(fresh, key=lambda p: after[p]) if fresh else None


def screenshot(wait=WAIT_S):
    """(QImage of the whole desktop, None) or (None, reason). Blocks up to wait seconds (Qt events keep running)."""
    from PySide6.QtCore import QEventLoop, QObject, QTimer, Slot, SLOT
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    from PySide6.QtGui import QImage
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return None, "no session bus"
    folder = pictures_dir()
    before = _shots(folder)
    token = "unhindered%d_%d" % (os.getpid(), int(time.monotonic() * 1000))
    sender = bus.baseService().lstrip(":").replace(".", "_")
    path = "/org/freedesktop/portal/desktop/request/%s/%s" % (sender, token)
    loop = QEventLoop()
    answer = []

    class Waiter(QObject):
        @Slot("QDBusMessage")
        def response(self, m):
            args = m.arguments()
            answer.append(int(args[0]) if args else 2)
            loop.quit()
    waiter = Waiter()
    bus.connect("org.freedesktop.portal.Desktop", path, "org.freedesktop.portal.Request", "Response", waiter,
                SLOT("response(QDBusMessage)"))
    try:
        msg = QDBusMessage.createMethodCall("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                                            "org.freedesktop.portal.Screenshot", "Screenshot")
        msg.setArguments(["", {"handle_token": token, "interactive": False}])
        reply = bus.call(msg, timeout=3000)
        if reply.type() != QDBusMessage.ReplyMessage:
            return None, "the desktop has no screenshot portal (%s)" % (reply.errorMessage() or "no answer")
        QTimer.singleShot(int(wait * 1000), loop.quit)
        if not answer:
            loop.exec()
    finally:
        bus.disconnect("org.freedesktop.portal.Desktop", path, "org.freedesktop.portal.Request", "Response", waiter,
                       SLOT("response(QDBusMessage)"))
    if not answer:
        return None, "no answer from the desktop"
    if answer[0] != 0:
        return None, "not allowed (the desktop's privacy settings: screenshots)"
    for _ in range(20):                     # (the file may land a moment after the answer)
        shot = new_shot(before, _shots(folder))
        if shot is not None:
            break
        time.sleep(0.05)
    else:
        return None, "the screenshot file was not found"
    img = QImage(str(shot))
    try:
        shot.unlink()                       # (never left behind)
    except OSError:
        pass
    return (img, None) if not img.isNull() else (None, "the screenshot could not be read")
