"""Reading ruler: a band across the screen at the line being read, following the pointer (or the eyes, while the eye
overlay runs). Styles: a coloured band, a line under it, only the rest darkened, a reading light (a window around the
pointer, the rest darkened), or the band's line enlarged in a strip just below it (a magnifying reading ruler). The
screen above and / or below can be darkened with the band or the line, in a chosen colour and strength, and the band's own colour is as see-through as set. Over every program, never taking clicks or keys.

It holds still: it moves only when the pointer (or gaze) leaves the band's middle part, then glides to the new line;
the small wobble of a head pointer or of the eyes on one line moves nothing. Lost eyes or a blink move nothing."""
import math
import time

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .pointer import pos as pointer_pos    # (the head pointer's place on Wayland)

STYLES = ("band", "underline", "dim", "light", "magnifier")    # dim: only the rest darkened; light: reading light
COLOURS = {"yellow": "#ffe066", "blue": "#6cb4ff", "green": "#7be0a0", "pink": "#ff9ad5", "grey": "#c8c8c8"}
SHADES = ("off", "both", "above", "below")                      # darkening outside the band (app key ruler_shade)
SHADE_COLOURS = {"black": "#000000", "blue": "#0b1a3a", "brown": "#2b1a0e", "grey": "#3a3a3a"}
STAY_X_LIGHT = 0.04     # reading light: sideways it follows within this share of the screen width
REFRESH_S = 0.3         # while the typing cursor leads: its place asked again this often
POINTER_GAP = 6        # ruler_place above / below: px between the pointer and the band's edge
STAY = 0.35             # the band stays while the pointer is within this share of its height from its middle
GLIDE_S = 0.08          # moving to a new line glides (time constant)
STAY_X = 0.2            # magnifier style: sideways, the enlarged part stays within this share of the screen width
ZOOM = 1.6              # magnifier style: enlargement
TICK_MS = 16
POINTER_TAKES = 20      # following the pointer and the typing cursor: the pointer takes over once it moved this far


class Follow:
    """Where the band is (desktop px): its middle y, and for the magnifier the middle x of the enlarged part."""

    def __init__(self):
        self.y = self.x = None
        self.goal = None
        self.last = None
        self.exact = False              # moves with every bit of the pointer's movement (no holding still, no glide)

    def __call__(self, point, now, height, width, stay_x=STAY_X):
        """point: (x, y) desktop px or None. -> (x, y) of the band, or None before the first point."""
        dt = 0.0 if self.last is None else min(now - self.last, 0.1)
        self.last = now
        if point is not None and self.exact:
            self.goal = list(point)
            self.x, self.y = point
        elif point is not None:
            if self.goal is None:
                self.goal = list(point)
                self.x, self.y = point
            if abs(point[1] - self.goal[1]) > STAY * height:
                self.goal[1] = point[1]
            if abs(point[0] - self.goal[0]) > stay_x * width:
                self.goal[0] = point[0]
        if self.goal is None:
            return None
        k = 1.0 if dt <= 0 else 1 - math.exp(-dt / GLIDE_S)
        self.x += k * (self.goal[0] - self.x)
        self.y += k * (self.goal[1] - self.y)
        return self.x, self.y


class FollowEyes(Follow):
    """The band with the eyes: the estimate is off by 2-4 lines and wobbles, so it moves only when the eyes rest
    clearly elsewhere: the median of the last EYE_WAIT s further than JUMP (share of the screen height, at least two
    band heights) from the band, with the gaze staying within SPREAD of it; then it glides there. On two eye recordings
    (eyes resting on dots, the app's steadied estimate): still 85% of the time (the pointer's
    way: 14-27%); after a big jump it ends near the new place 65% of the time (the estimate's own error)."""
    EYE_WAIT = 0.4
    JUMP = 0.08
    SPREAD = 0.04

    def __init__(self):
        super().__init__()
        self.recent = []                        # (time, (x, y))

    def __call__(self, point, now, height, width, screen_h=None, stay_x=STAY_X):
        screen_h = screen_h or width * 9 / 16
        if point is not None:
            self.recent = [r for r in self.recent if now - r[0] <= self.EYE_WAIT] + [(now, point)]
            if self.goal is None:
                return super().__call__(point, now, height, width, stay_x)
            if now - self.recent[0][0] >= self.EYE_WAIT * 0.8:
                ys = sorted(p[1] for _, p in self.recent)
                mid = ys[len(ys) // 2]
                far = abs(mid - self.goal[1]) > max(self.JUMP * screen_h, 2 * height)
                steady = ys[-1] - ys[0] <= 2 * self.SPREAD * screen_h
                if far and steady:
                    xs = sorted(p[0] for _, p in self.recent)
                    self.goal = [xs[len(xs) // 2], mid]
                    self.recent = []
        return super().__call__(None, now, height, width, stay_x)


class RulerView(QWidget):
    """The whole screen, see-through: the band (or the dimming around it)."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.band = None                # (y top, height) in this window's px
        self.x = None                   # reading light: the middle of its window (this window's px)
        self.style, self.colour, self.dim = "band", COLOURS["yellow"], 0.55
        self.shade, self.shade_colour, self.opacity, self.light_w = "off", SHADE_COLOURS["black"], 0.37, 600

    def shaded(self):
        """The parts darkened, as QRectF list (this window's px)."""
        top, h = self.band
        w, total = self.width(), self.height()
        shade = "both" if self.style in ("dim", "light") else self.shade
        out = []
        if shade in ("both", "above"):
            out.append(QRectF(0, 0, w, top))
        if shade in ("both", "below"):
            out.append(QRectF(0, top + h, w, total - top - h))
        if self.style == "light" and self.x is not None:            # the line beside the light's window
            left = max(self.x - self.light_w / 2, 0)
            right = min(self.x + self.light_w / 2, w)
            out += [QRectF(0, top, left, h), QRectF(right, top, w - right, h)]
        return out

    def paintEvent(self, _):
        if self.band is None:
            return
        top, h = self.band
        w = self.width()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        shade = QColor(self.shade_colour)
        shade.setAlpha(round(255 * self.dim))
        for r in self.shaded():
            if r.width() > 0 and r.height() > 0:
                p.fillRect(r, shade)
        if self.style == "underline":
            p.setPen(QPen(QColor(self.colour), 3))
            p.drawLine(0, round(top + h), w, round(top + h))
        elif self.style == "band":
            c = QColor(self.colour)
            c.setAlpha(round(255 * self.opacity))
            p.fillRect(QRectF(0, top, w, h), c)
            edge = QColor(self.colour)
            edge.setAlpha(160)
            p.setPen(QPen(edge, 1.5))
            p.drawLine(0, round(top), w, round(top))
            p.drawLine(0, round(top + h), w, round(top + h))
        elif self.style == "light" and self.x is not None:          # a thin frame around the light's window
            edge = QColor(self.colour)
            edge.setAlpha(200)
            p.setPen(QPen(edge, 2))
            p.drawRoundedRect(QRectF(self.x - self.light_w / 2, top, self.light_w, h), 6, 6)


def whole(g):
    """The size of a see-through window over a whole screen. Windows takes a window that covers all of it for a
    full-screen program and puts the taskbar behind the other windows: there one row less."""
    from ..system import PLATFORM
    return g.adjusted(0, 0, 0, -1) if PLATFORM == "windows" else g


class MagnifierStrip(QWidget):
    """The band's line enlarged, in a strip just below it (above it at the bottom of the screen)."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.picture, self.colour = None, COLOURS["yellow"]

    def paintEvent(self, _):
        if self.picture is None or self.picture.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        p.drawPixmap(r, self.picture, QRectF(self.picture.rect()))
        p.setPen(QPen(QColor(self.colour), 3))
        p.drawRect(r.adjusted(1.5, 1.5, -1.5, -1.5))


def strip_rects(band_mid, height, screen, zoom=ZOOM):
    """Magnifier style: (source rect, strip rect) as (x, y, w, h) desktop px; band_mid = (x, y) of the band's middle
    (x = the middle of the enlarged part); screen = (x, y, w, h)."""
    sx, sy, sw, sh = screen
    src_w = sw / zoom
    x = min(max(band_mid[0] - src_w / 2, sx), sx + sw - src_w)
    src = (x, band_mid[1] - height / 2, src_w, height)
    below = band_mid[1] + height / 2 + 4
    strip_h = height * zoom
    y = below if below + strip_h <= sy + sh else band_mid[1] - height / 2 - 4 - strip_h
    return src, (sx, max(y, sy), sw, strip_h)


class Ruler(QObject):
    """Shows the ruler while the app key ruler_on is set. gaze() -> (running, point): whether the eyes are followed
    now (the eye overlay), and where they look (desktop px; None while blinking or lost). With ruler_follow "eyes"
    and the eyes followed it goes with them, else with the pointer."""

    def __init__(self, store, gaze=lambda: (False, None)):
        super().__init__()
        self.store, self.gaze = store, gaze
        self.view, self.strip = RulerView(), MagnifierStrip()
        self.follow, self.follow_eyes = Follow(), FollowEyes()    # (the pointer's / the eyes' way of following)
        self.timer = QTimer(self, interval=TICK_MS)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.clock = None               # (replaceable in checks)
        self.caret = None               # caret.CaretWatcher while the typing cursor is followed
        self.caret_at = None            # the caret's middle (desktop px), while it leads
        self.pointer_seen = None        # the pointer when the caret last moved
        self.caret_error = None
        store.changed.connect(lambda key: self.sync() if key.startswith("ruler_")
                              or key in ("*", "experimental", "features", "abilities") else None)
        self.sync()

    def sync(self):
        from ..abilities import enabled
        on = bool(self.store.get("ruler_on")) and enabled(self.store.cfg, "accessibility")  # (Features page)
        if on and not self.timer.isActive():
            self.follow, self.follow_eyes = Follow(), FollowEyes()
            self.timer.start()
        elif not on:
            self.timer.stop()
            self.view.hide()
            self.strip.hide()
        self.view.style = self.store.get("ruler_style") if self.store.get("ruler_style") in STYLES else "band"
        self.view.colour = self.strip.colour = COLOURS.get(self.store.get("ruler_colour"), COLOURS["yellow"])
        self.view.dim = min(max(float(self.store.get("ruler_dim")), 0.1), 0.9)
        shade = self.store.get("ruler_shade")
        self.view.shade = shade if shade in SHADES else "off"
        self.view.shade_colour = SHADE_COLOURS.get(self.store.get("ruler_shade_colour"), SHADE_COLOURS["black"])
        self.view.opacity = min(max(float(self.store.get("ruler_opacity")), 0.1), 0.9)
        self.view.light_w = max(100, int(self.store.get("ruler_width")))
        self._caret(on and self.store.get("ruler_follow") == "caret")
        self.follow.exact = self.store.get("ruler_moves") == "exact" or not self.store.get("experimental")
        self.view.update()
        if on:
            self.tick()

    def _caret(self, want):
        """Follow the typing cursor too (caret.CaretWatcher) while wanted; its reason when it cannot."""
        if want and self.caret is None:
            from ..caret import CaretWatcher
            self.caret = CaretWatcher()
            self.caret.moved.connect(self._caret_moved)
            self.caret_error = None if self.caret.start() else self.caret.error
            if self.caret_error:
                print("unhindered: reading ruler: the typing cursor cannot be followed: %s" % self.caret_error,
                      flush=True)
                self.caret = None
        elif not want and self.caret is not None:
            self.caret.stop()
            self.caret, self.caret_at = None, None

    def _caret_moved(self, x, y, w, h):
        self.caret_at = (x + w / 2, y + h / 2)
        self.caret_h = h                        # (the line's own height: an underline goes right under it)
        p = pointer_pos()
        self.pointer_seen = (p.x(), p.y())

    def point(self):
        """(where to follow, whether it is the eyes)."""
        if self.store.get("ruler_follow") == "eyes":
            running, g = self.gaze()
            if running:
                return g, True                  # (None: a blink, the eyes lost: the band stays)
        p = pointer_pos()
        self.on_caret = False
        if self.caret_at is not None:           # the typing cursor leads until the pointer is moved
            if math.dist((p.x(), p.y()), self.pointer_seen) < POINTER_TAKES:
                self.on_caret = True
                return self.caret_at, False
            self.caret_at = None
        return (p.x(), p.y()), False

    def tick(self):
        now = self.clock() if self.clock is not None else time.monotonic()
        if self.caret is not None and self.caret_at is not None and now - getattr(self, "asked", 0) >= REFRESH_S:
            self.asked = now                    # (a window moved or scrolled without the cursor moving: follow it)
            self.caret.refresh()
        point, eyes = self.point()
        height = max(16, int(self.store.get("ruler_height")))
        place = self.store.get("ruler_place")
        if point is not None and not eyes and not self.on_caret and place in ("above", "below"):
            shift = height / 2 + POINTER_GAP      # (the pointer just outside the band: it covers no word read)
            point = (point[0], point[1] + (shift if place == "above" else -shift))
        at = pointer_pos() if point is None else QPoint(round(point[0]), round(point[1]))
        screen = QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        stay_x = STAY_X_LIGHT if self.view.style == "light" else STAY_X
        if eyes:
            mid = self.follow_eyes(point, now, height, g.width(), g.height(), stay_x)
            self.follow.goal = None             # (the pointer starts afresh when the eyes stop)
        else:
            mid = self.follow(point, now, height, g.width(), stay_x)
        if mid is None:
            return
        magnifier = self.view.style == "magnifier"
        if magnifier:
            self.view.hide()
            src, strip = strip_rects(mid, height, (g.x(), g.y(), g.width(), g.height()))
            self.strip.picture = screen.grabWindow(0, round(src[0] - g.x()), round(src[1] - g.y()), round(src[2]),
                                                   round(src[3]))
            rect = tuple(round(v) for v in strip)
            if self.strip.geometry().getRect() != rect:
                self.strip.setGeometry(*rect)
            self.strip.show()
            self.strip.update()
            return
        self.strip.hide()
        if getattr(self, "asked_geometry", None) != g:  # (asked once: a desktop may keep it off its top bar,
            self.asked_geometry = g                     # and comparing with the real size would ask every tick)
            self.view.setGeometry(whole(g))
        if self.view.style == "underline" and getattr(self, "on_caret", False) and getattr(self, "caret_h", 0) > 0:
            height = self.caret_h + 4           # the typing cursor's line is known: underline that line itself
        if not self.view.isVisible():
            self.view.show()
        top = self.view.mapToGlobal(QPoint(0, 0))       # where the desktop really put the window
        band = (round(mid[1] - top.y() - height / 2, 1), height)
        x = round(mid[0] - top.x(), 1) if self.view.style == "light" else None
        if band != self.view.band or x != self.view.x:      # (a whole-screen repaint only when it moved)
            self.view.band, self.view.x = band, x
            self.view.update()

    def close(self):
        self.timer.stop()
        self._caret(False)
        self.view.close()
        self.strip.close()
