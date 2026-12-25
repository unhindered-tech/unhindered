"""Zoom where you look: the desktop's own full-screen magnifier (Cinnamon / GNOME), steered by the eyes.

The whole screen is enlarged; the zoomed view pans towards where you look. Looking near the middle of the screen
moves nothing (DEAD); further out it pans that way, faster the further out (up to EDGE_SPEED screen widths a second
at the edge). The thing looked at so comes towards the middle, the eyes follow it there, and the view settles: no
chasing loop. The pointer does not steer the view meanwhile (the magnifier's mouse tracking is off, put back after).

Desktop part: gsettings (the magnifier on, its zoom, mouse tracking) and D-Bus org.gnome.Magnifier's zoom region
(shiftContentsTo: the point at the middle of the view). Both over Unix sockets (no network). Some desktops answer the
zoom-region question with an error (Cinnamon 6 here: its own description is broken); then nothing is switched on, and
a view that cannot be steered is switched off again at once: a zoomed screen that cannot move is unusable. The
settings from before are also kept in a file until they are put back, so a crash leaves nothing behind for long:
put_back_left_over() at the next start."""
import json
import re

from .i18n import tr

DEAD = 0.18             # looking within this share of the screen from the middle: the view stays
EDGE_SPEED = 0.9        # at the screen edge: the view pans this many (zoomed) screen widths a second
STUCK_S = 2.0           # a view that cannot be steered this long is switched off again


def pan(centre, gaze, screen, zoom, dt):
    """The view's middle (desktop pixels) after dt seconds of looking at gaze (0-1 of the screen, as seen)."""
    out = []
    for c, g, size in zip(centre, gaze, screen):
        off = min(max(g, 0.0), 1.0) - 0.5
        push = max(abs(off) - DEAD, 0.0) / (0.5 - DEAD)          # 0 in the dead zone .. 1 at the edge
        c += (1 if off > 0 else -1) * push * EDGE_SPEED * size / zoom * dt
        half = size / zoom / 2                  # (the view stays on the desktop)
        out.append(min(max(c, half), size - half))
    return tuple(out)


class DesktopZoom:
    """The desktop's magnifier: on with a zoom and without mouse tracking, the view's middle set, all put back."""

    def __init__(self):
        self.before, self.region = None, None
        self.error = None

    def start(self, zoom):
        from . import magnifier
        sch = magnifier.schemas()
        if not sch:
            self.error = tr("no desktop magnifier found (Cinnamon or GNOME)")
            return False
        if region_paths() is None:              # asked before anything is switched on
            self.error = tr("the desktop magnifier cannot be steered on this desktop")
            return False
        apps, mag = sch
        get = lambda s, k: magnifier._run("get", s, k).stdout.strip()                 # noqa: E731
        self.before = (sch, get(apps, "screen-magnifier-enabled"), get(mag, "mag-factor"), get(mag, "mouse-tracking"))
        _keep(self.before)
        magnifier._run("set", mag, "mouse-tracking", "none")
        magnifier._run("set", mag, "mag-factor", "%.2f" % zoom)
        magnifier._run("set", apps, "screen-magnifier-enabled", "true")
        return True

    def _region(self):
        if self.region is None:
            from PySide6.QtDBus import QDBusConnection, QDBusInterface
            paths = region_paths()
            if paths:
                self.region = QDBusInterface("org.gnome.Magnifier", paths[0], "org.gnome.Magnifier.ZoomRegion",
                                             QDBusConnection.sessionBus())
        return self.region

    def shift(self, x, y):
        """Move the view's middle; False when the view cannot be steered."""
        region = self._region()
        if region is None:
            return False
        from PySide6.QtDBus import QDBusMessage
        return region.call("shiftContentsTo", int(x), int(y)).type() != QDBusMessage.ErrorMessage

    def stop(self):
        if self.before is None:
            return
        _put_back(self.before)
        self.before, self.region = None, None


class WindowsZoom:
    """The whole screen enlarged by Windows' Magnification API. It ends with this program, so nothing is left behind."""

    def __init__(self):
        self.api, self.zoom, self.error = None, 1.0, None

    def start(self, zoom):
        import ctypes
        api = ctypes.WinDLL("magnification")
        api.MagSetFullscreenTransform.argtypes = [ctypes.c_float, ctypes.c_int, ctypes.c_int]
        if not api.MagInitialize():
            self.error = tr("Windows' magnifier cannot be used")
            return False
        self.api, self.zoom = api, float(zoom)
        return True

    def shift(self, x, y):
        import ctypes
        from PySide6.QtGui import QGuiApplication
        w, h = (ctypes.windll.user32.GetSystemMetrics(i) for i in (0, 1))      # (real pixels; x, y: Qt's, scaled)
        scale = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.instance() else 1.0
        x, y = x * scale, y * scale
        left = min(max(x - w / self.zoom / 2, 0), w - w / self.zoom)
        top = min(max(y - h / self.zoom / 2, 0), h - h / self.zoom)
        return bool(self.api.MagSetFullscreenTransform(self.zoom, int(left), int(top)))

    def stop(self):
        if self.api is not None:
            self.api.MagSetFullscreenTransform(1.0, 0, 0)
            self.api.MagUninitialize()
            self.api = None


PATH = re.compile(r"^/([A-Za-z0-9_]+(/[A-Za-z0-9_]+)*)?$")   # a valid D-Bus object path (an invalid one ends the program
                                                            # inside the D-Bus library, no exception)


def region_paths():
    """The magnifier's zoom-region object paths ([] when it has none yet), or None when it answers with an error."""
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    msg = QDBusMessage.createMethodCall("org.gnome.Magnifier", "/org/gnome/Magnifier", "org.gnome.Magnifier",
                                        "getZoomRegions")
    reply = QDBusConnection.sessionBus().call(msg, timeout=2000)
    if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
        return None
    found = reply.arguments()[0]
    if isinstance(found, str):                  # (a list was expected)
        return None
    paths = [p.path() if hasattr(p, "path") else str(p) for p in found]
    return [p for p in paths if PATH.match(p)]


def _file():
    from .system import config_dir
    return config_dir() / "desktop-zoom-before.json"


def _keep(before):
    try:
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(before))
    except OSError:
        pass


def _put_back(before):
    from . import magnifier
    (apps, mag), enabled, factor, tracking = before
    magnifier._run("set", apps, "screen-magnifier-enabled", enabled or "false")
    if factor:
        magnifier._run("set", mag, "mag-factor", factor)
    magnifier._run("set", mag, "mouse-tracking", (tracking or "'proportional'").strip("'"))
    try:
        _file().unlink()
    except OSError:
        pass


def put_back_left_over():
    """At start: a zoom that was not switched off (the program crashed meanwhile) is put back as it was before."""
    try:
        before = json.loads(_file().read_text())
    except (OSError, ValueError):
        return False
    try:
        _put_back(before)
    except Exception:                           # (no gsettings any more: forget it)
        _file().unlink(missing_ok=True)
    return True


class GazeZoom:
    """Feed it the gaze every update (follow()); start() / stop() switch the desktop's magnifier."""

    def __init__(self, source, screen_size, zoom=2.0, desktop=None):
        self.source, self.size, self.zoom = source, screen_size, zoom
        from .system import PLATFORM
        self.desktop = desktop or (WindowsZoom() if PLATFORM == "windows" else DesktopZoom())
        self.centre = (screen_size[0] / 2, screen_size[1] / 2)
        self.on, self.t = False, None
        self.stuck, self.stuck_since = False, None     # the view could not be steered (since: follow's clock)

    def start(self):
        self.on = self.desktop.start(self.zoom)
        if self.on:
            self._shift(None)
        return self.on

    def _shift(self, now):
        """Move the view to self.centre. A view that cannot be steered for STUCK_S is switched off (a zoomed
        screen that does not move is unusable); a new magnifier may need a moment to make its view."""
        if self.desktop.shift(*self.centre) is not False:
            self.stuck, self.stuck_since = False, None
            return
        self.stuck = True
        if now is None:
            return
        if self.stuck_since is None:
            self.stuck_since = now
        elif now - self.stuck_since >= STUCK_S:
            self.desktop.error = tr("the desktop magnifier cannot be steered on this desktop")
            self.close()
            print("unhindered: zoom where you look: switched off, " + self.desktop.error, flush=True)

    def follow(self, now):
        g = self.source.gaze
        dt = 0.0 if self.t is None else min(now - self.t, 0.2)
        self.t = now
        if not self.on:
            return
        if self.stuck:
            self._shift(now)                    # keeps trying until it works or STUCK_S has passed
            if not self.on:
                return
        if g is None:
            return
        new = pan(self.centre, (float(g[0]), float(g[1])), self.size, self.zoom, dt)
        if abs(new[0] - self.centre[0]) >= 1 or abs(new[1] - self.centre[1]) >= 1:
            self.centre = new
            self._shift(now)

    def close(self):
        if self.on:
            self.desktop.stop()
            self.on = False
