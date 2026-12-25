"""Pong, Pong (side) and Bricks in the app (were only `--game ...`, Tk programs that restarted the
camera): the same ball and bricks (games.Pong / games.Bricks), the paddle = your head through your
calibration (left/right; up/down for pong-side), like the pointer in desktop mode, no separate head
setup; round length as before (ROUND_S). Recorded from the running tracker like --game
(protocol "game", game "pong", per frame object [x, y, r], cursor, mouth_open, event 1 hit / 2 miss;
meta app=True: the cursor comes from the calibration, not a game head setup), unless "Record data
while playing" is off. Tracking output is off meanwhile. Esc stops."""
import math
import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from .. import collect
from ..games import ROUND_S, ROW_COLOURS, Bricks, Pong, Pop
from . import theme
from .widgets import auto_start
from ..i18n import tr

GAMES = ("pong", "pong-side", "bricks", "pop")
CONTROLS = ("head", "mouse", "keys", "controller", "gestures")     # what plays (app key game_control): anyone can play
# "gestures": a gesture of the person's choice per move and one to pop (app key game_gestures, JSON part -> trigger)
GAME_PARTS = {"left": "Move left", "right": "Move right", "up": "Move up", "down": "Move down", "press": "Pop"}
GAME_GESTURES = {"left": "Mouth_Left", "right": "Mouth_Right", "up": "Brows_Up", "down": "Frown", "press": "Kiss"}
PARTS_FOR = {"pong": ("left", "right"), "bricks": ("left", "right"), "pong-side": ("up", "down"),
             "pop": ("left", "right", "up", "down", "press")}


def game_gestures(store):
    """The gesture for each part (GAME_PARTS), the defaults where none was chosen."""
    import json
    try:
        got = json.loads(store.get("game_gestures") or "{}")
    except ValueError:
        got = {}
    got = got if isinstance(got, dict) else {}
    return {k: got.get(k) if isinstance(got.get(k), str) and got.get(k) else v for k, v in GAME_GESTURES.items()}


def gesture_on(g, snap):
    """Is the gesture on in this snapshot: face and hand gestures as soon as seen, the head, markers and voice as
    they trigger (as the song game)."""
    from ..gesturenames import FACE
    if snap is None:
        return False
    seen, trig = snap.seen or (), (snap.live or {}).get("triggers", ())
    return g in seen if g in FACE else g in seen or g in trig
KEY_SPEED = 0.9         # keyboard: the paddle / cursor moves this many screen widths a second
STICK_SPEED = 1.3       # a game controller's stick pushed fully: screen widths a second
HELP_CONTROL = {"head": "With your head: it follows your head; open your mouth to pop.",
                "mouse": "With the mouse: move it; click to pop.",
                "keys": "With the keyboard: the arrow keys; Space pops.",
                "controller": "With a game controller: the left stick; A pops.",
                "gestures": "With the gestures you chose on the Minigames page: hold one to move, the pop gesture "
                            "pops."}
INTERP_S = 1 / 30       # draw this far behind the newest head position (one camera frame) to interpolate
HELP = {"pong": "Keep the ball in play with the paddle.",
        "pong-side": "Keep the ball in play with the paddle on the side.",
        "bricks": "Break the bricks: keep the ball in play with the paddle.",
        "pop": "Aim at the targets and pop them."}


class PongWindow(QWidget):
    finished = Signal(object)                   # (hits, misses, session folder or None)

    def __init__(self, runner, here, posture, record=True, game="pong", control="head", gestures=None):
        super().__init__()
        self.control = control if control in CONTROLS else "head"
        self.gestures = gestures or dict(GAME_GESTURES)        # (control "gestures": part -> trigger)
        self.was_gestures = None
        if self.control == "gestures" and runner is not None:  # (every gesture computed, as on the Test page)
            self.was_gestures, runner.show_gestures = runner.show_gestures, True
        self.keys_down, self.pressing = set(), False            # (keyboard / mouse play)
        self.pos = None                                         # keyboard / controller: where the paddle is
        self.pad = None
        if self.control == "controller":
            from ..joyread import Controller
            self.pad = Controller()
        self.setWindowTitle(tr("unhindered pong"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setCursor(Qt.BlankCursor)          # (the paddle or the cross shows where; also with the mouse)
        self.runner = runner
        size = self.screen().size()
        self.W, self.H = size.width(), size.height()
        self.name = game
        self.side = game == "pong-side"
        if game == "pop":                       # the mouth thresholds of your profile, like the tracker
            from ..config import load_config
            self.game = Pop(self.W, self.H, runner.engine.cfg if runner is not None and runner.engine is not None
                            else load_config())
        else:
            self.game = Bricks(self.W, self.H) if game == "bricks" else Pong(self.W, self.H, side=self.side)
        self.cursor = None
        self.samples = []                       # (time, position) of the last head frames (see _smooth)
        self.event = 0                          # carried to the next recorded row (like games.py)
        self.t_start = None                     # Space starts the round
        self.closed = False
        collect.POSTURE, collect.RECORD = posture, record and self.control == "head"   # (head data only: the
                                                                                        # recordings teach the tracker)
        self.rec = collect.Recording(here, "", (self.W, self.H), protocol="game", game=game,
                                     round_s=ROUND_S[game], rounds=[], app=True, control=self.control)
        self.lock = threading.Lock()
        self.was_on = runner.on_target() if runner is not None else None    # (no tracker: mouse / keys / controller)
        if runner is not None:
            runner.set_on(False)
            runner.frame_hook = self._frame
        self.last = time.monotonic()
        self.timer = QTimer(self, interval=16)  # drawn at ~60 Hz, recorded per camera frame
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _paddle(self):
        """Head -> paddle position, through the calibrated range (as desktop mode): x from left/right,
        or y from up/down for pong-side."""
        e = self.runner.engine
        rel = e.rel if e is not None else None  # read once: the tracker thread sets it to None when the face is lost
        if rel is None:
            return None
        cal, cfg = e.cal, e.cfg
        pitch = rel.pitch * (-1 if cfg["invert_y"] else 1)
        fy = pitch / (cal["up"] if pitch > 0 else -cal["down"])
        y = (1 - min(max(fy, -1.0), 1.0)) / 2 * (self.H - 1)
        yaw = rel.yaw * (-1 if cfg["invert_x"] else 1)
        fx = yaw / (cal["right"] if yaw > 0 else -cal["left"])
        x = (min(max(fx, -1.0), 1.0) + 1) / 2 * (self.W - 1)
        if self.name == "pop":
            return (x, y)
        return (52, y) if self.side else (x, self.H - 52)

    def _other(self, dt):
        """The paddle / cursor from the mouse, the keyboard or a game controller (screen pixels), and whether the
        pop button is held."""
        if self.control == "mouse":
            from PySide6.QtGui import QCursor
            at = self.mapFromGlobal(QCursor.pos())
            x = at.x() / max(self.width(), 1) * self.W
            y = at.y() / max(self.height(), 1) * self.H
            pressed = self.pressing
        else:
            if self.pos is None:
                self.pos = [self.W / 2, self.H / 2]
            if self.control == "keys":
                k = self.keys_down
                vx = (Qt.Key_Right in k) - (Qt.Key_Left in k)
                vy = (Qt.Key_Down in k) - (Qt.Key_Up in k)
                speed, pressed = KEY_SPEED, Qt.Key_Space in k
            elif self.control == "gestures":
                snap = self.runner.snapshot if self.runner is not None else None
                on = {part: gesture_on(self.gestures[part], snap) for part in PARTS_FOR[self.name]}
                vx = on.get("right", False) - on.get("left", False)
                vy = on.get("down", False) - on.get("up", False)
                speed, pressed = KEY_SPEED, on.get("press", False)
            else:
                got = self.pad.poll() if self.pad is not None else None
                vx, vy, pressed = got if got is not None else (0.0, 0.0, False)
                speed = STICK_SPEED
            self.pos[0] = min(max(self.pos[0] + vx * speed * self.W * dt, 0), self.W - 1)
            self.pos[1] = min(max(self.pos[1] + vy * speed * self.W * dt, 0), self.H - 1)
            x, y = self.pos
        self.pressing_now = pressed
        if self.name == "pop":
            return (x, y)
        return (52, y) if self.side else (x, self.H - 52)

    def _smooth(self, now):
        if self.control != "head":
            dt, self.other_at = min(now - getattr(self, "other_at", now), 0.05), now
            return self._other(dt)
        e = self.runner.engine
        target = self._paddle()
        if target is None:
            self.samples = []
            return None
        t = getattr(e, "t_prev", now)           # when the engine took this head position
        if not self.samples or t > self.samples[-1][0]:
            self.samples = (self.samples + [(t, target)])[-3:]
        show = now - INTERP_S
        for (t0, a), (t1, b) in zip(self.samples, self.samples[1:]):
            if t0 <= show <= t1 and t1 > t0:
                f = (show - t0) / (t1 - t0)
                return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        return self.samples[-1][1] if show > self.samples[-1][0] else self.samples[0][1]

    def _frame(self, engine, tracker):
        now = time.monotonic()
        with self.lock:
            if self.closed:
                return
            ev, self.event = self.event, 0
            step = "play" if self.t_start else "wait"
            self.rec.add(tracker, engine.pose_raw, now, step, object=self.game.obj() if self.t_start else [math.nan] * 3,
                         cursor=list(self.cursor) if self.cursor else [math.nan] * 2,
                         mouth_open=float(engine.mouth), event=ev)

    def _tick(self):
        auto_start(self, self.t_start is None, self.start)       # (hands-free: starts by itself)
        now = time.monotonic()
        dt, self.last = min(now - self.last, 0.05), now
        # the head comes 30x per second, the game is drawn 60x: draw one head frame behind and interpolate
        # between the last two head positions by their time (even steps; jumping showed as stutter)
        self.cursor = self._smooth(now)
        if self.runner is not None and self.runner.cal_confirms:     # End starts it too
            self.runner.cal_confirms = 0
            self.start()
        if self.t_start:
            if self.name == "pop":
                if self.control == "head":
                    e = self.runner.engine
                    mouth = e.mouth if e else 0.0
                else:                           # (the button: as a mouth opened wide)
                    mouth = 1.0 if getattr(self, "pressing_now", False) else 0.0
                ev = self.game.step(dt, self.cursor, mouth)
            else:
                ev = self.game.step(dt, self.cursor)
            if ev:
                self.event = ev
            if now - self.t_start >= ROUND_S[self.name]:
                self.end(True)
                return
        if self.runner is not None and not self.runner.isRunning() and self.control == "head":
            self.end(False)
            return
        self.update()

    def start(self):
        if self.t_start is None:
            self.t_start = time.monotonic()

    def end(self, complete):
        if self.closed:
            return
        with self.lock:
            self.closed = True
        self.timer.stop()
        if self.pad is not None:
            self.pad.close()
        if self.runner is not None:
            self.runner.frame_hook = None
            if self.was_gestures is not None:
                self.runner.show_gestures = self.was_gestures
        out = None
        if self.t_start:
            self.rec.meta["rounds"].append({"hits": self.hits(), "misses": self.game.misses, "complete": complete,
                                            "score": self.game.score()})
            self.rec.save()
            out = self.rec.out if collect.RECORD else None
        if self.runner is not None:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit((self.hits(), self.game.misses, out))

    def hits(self):
        return getattr(self.game, "hits", getattr(self.game, "pops", 0))

    def keyPressEvent(self, e):
        if not e.isAutoRepeat():
            self.keys_down.add(e.key())
        if e.key() == Qt.Key_Escape:
            self.end(False)
        elif e.key() in (Qt.Key_Space, Qt.Key_End):
            self.start()

    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat():
            self.keys_down.discard(e.key())

    def mousePressEvent(self, e):
        self.pressing = True
        self.start()

    def mouseReleaseEvent(self, e):
        self.pressing = False

    def closeEvent(self, e):
        if not self.closed:
            self.end(False)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.NIGHT.BG))
        sx, sy = w / self.W, h / self.H         # the game is in screen pixels
        g = self.game
        f = QFont()
        if self.name == "pop":
            if self.t_start and g.wait <= 0:
                from PySide6.QtGui import QPen
                r = g.radius()
                p.setPen(QPen(QColor("#ffb000"), 4))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(g.x * sx, g.y * sy), r * sx, r * sx)
            if self.cursor:
                from PySide6.QtGui import QPen
                p.setPen(QPen(QColor(theme.NIGHT.OK if g.down else theme.NIGHT.ACCENT), 3))
                cx, cy = self.cursor[0] * sx, self.cursor[1] * sy
                p.drawLine(QPointF(cx - 16, cy), QPointF(cx + 16, cy))
                p.drawLine(QPointF(cx, cy - 16), QPointF(cx, cy + 16))
        for r, q in getattr(g, "bricks", ()):
            x0, y0, x1, y1 = g.rect(r, q)
            p.fillRect(QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy), QColor(ROW_COLOURS[r % len(ROW_COLOURS)]))
        if self.cursor and self.name != "pop":
            if self.side:
                p.fillRect(QRectF(44 * sx, (self.cursor[1] - g.size / 2) * sy, 16 * sx, g.size * sy), QColor(theme.NIGHT.ACCENT))
            else:
                p.fillRect(QRectF((self.cursor[0] - g.size / 2) * sx, (self.H - 60) * sy, g.size * sx, 16 * sy),
                           QColor(theme.NIGHT.ACCENT))
        if self.t_start and g.wait <= 0 and self.name != "pop":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(g.x * sx, g.y * sy), g.r * sx, g.r * sx)
        f.setPointSize(16)
        p.setFont(f)
        p.setPen(QColor(theme.NIGHT.DIM))
        left = ROUND_S[self.name] - (time.monotonic() - self.t_start) if self.t_start else ROUND_S[self.name]
        p.drawText(QRectF(0, 12, w, 30), Qt.AlignCenter, tr("%s   %d s") % (g.score(), max(left, 0)))
        if not self.t_start:
            f.setPointSize(22)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.NIGHT.TEXT))
            p.drawText(QRectF(0, h / 2 - 60, w, 50), Qt.AlignCenter,
                       tr(HELP[self.name]) + "   " + tr(HELP_CONTROL[self.control]))
            f.setPointSize(15)
            f.setBold(False)
            p.setFont(f)
            p.setPen(QColor(theme.NIGHT.DIM))
            p.drawText(QRectF(0, h / 2, w, 40), Qt.AlignCenter, tr("Space or End = start, Esc = stop. %d minutes.") % round(ROUND_S[self.name] / 60))
        if self.cursor is None and self.control == "head":
            p.setPen(QColor(theme.NIGHT.BAD))
            p.drawText(QRectF(0, h - 110, w, 40), Qt.AlignCenter, tr("no face: is the camera uncovered?"))


class GameGestureChoice(QWidget):
    """On the Minigames page: a button per part of the games (move left / right / up / down, pop) showing its gesture;
    a click picks another (the binding editor's gesture dialog, like the song game's lanes)."""

    def __init__(self, store):
        from .widgets import FlowLayout
        super().__init__()
        self.store = store
        self.lay = FlowLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        for part in GAME_PARTS:
            from .widgets import button
            b = button("")
            b.clicked.connect(lambda _=False, part=part: self._pick(part))
            self.buttons[part] = b
            self.lay.addWidget(b)
        self.refresh()

    def refresh(self):
        from ..bindings import describe
        from .widgets import named
        now = game_gestures(self.store)
        for part, b in self.buttons.items():
            b.setText("%s: %s" % (tr(GAME_PARTS[part]), describe(now[part])))
            named(b, tr("%s: change its gesture") % b.text())

    def _pick(self, part):
        import json
        from .bindingedit import KEY, pick_trigger, singles
        from .songgame import TOO_SLOW
        now = game_gestures(self.store)
        free = [t for t in singles() if t not in TOO_SLOW and t != KEY]
        got = pick_trigger(self, free, now[part], tr("Which gesture does this in the games?"))
        if got:
            now[part] = got
            self.store.set("game_gestures", json.dumps(now, ensure_ascii=False))
            self.refresh()
