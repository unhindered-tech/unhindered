"""Song game (a minigame): notes come down in a lane per gesture; make the gesture when one reaches the line and the
melody plays on, miss it and the melody falls silent until the next. The gestures are picked on the Minigames page (up
to 5: face, head, hands, printed markers, voice commands); before the song starts each lane lights up when its gesture
is seen, so it can be tried. Keys 1-5 play the lanes too. Tracking output is off meanwhile; nothing is recorded."""
import json
import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QWidget

from .. import songs
from ..bindings import describe
from ..gesturenames import FACE
from ..i18n import tr
from . import theme
from .widgets import FlowLayout, auto_start, button, named

LANES = 5                                       # at most
DEFAULT = ("Brows_Up", "Smile", "Kiss")
COLOURS = ("#4cc38a", "#e5484d", "#f5d90a", "#52a9ff", "#ff9b3d")     # (the lanes also have numbers and shapes)
FALL_S = 2.6                                    # a note is seen this long before it reaches the line
AGAIN_AFTER_S, CLOSE_AFTER_S = 2.5, 40.0        # the result: gestures count after ..., closes by itself after ...
TOO_SLOW = ("Dwell", "Nod", "Shake")            # take a second or more to make: not for a song


def picked(store):
    """The gestures of the lanes, in order."""
    try:
        got = [g for g in json.loads(store.get("song_gestures") or "[]") if isinstance(g, str) and g]
    except ValueError:
        got = []
    return list(dict.fromkeys(got))[:LANES] or list(DEFAULT)


def best_of(store):
    try:
        got = json.loads(store.get("song_best") or "{}")
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


class SongChoice(QWidget):
    """On the Minigames page: a button per lane (its gesture; change or take out), one to add, the song and the speed."""

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.lay = FlowLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.song = named(QComboBox(), tr("Song"))
        for v, name in sorted(songs.SONG_NAMES.items(), key=lambda x: tr(x[1])):
            self.song.addItem(tr(name), v)
        self.pace = named(QComboBox(), tr("Speed of the song game"))
        for v, name in songs.PACE_NAMES.items():
            self.pace.addItem(tr(name), v)
        for box, key in ((self.song, "song"), (self.pace, "song_pace")):
            box.setCurrentIndex(max(box.findData(store.get(key)), 0))
            box.currentIndexChanged.connect(lambda _, b=box, k=key: store.set(k, b.currentData()))
            box.setMinimumContentsLength(24)
            self.lay.addWidget(box)
        self.lanes = []
        self.refresh()

    def refresh(self):
        for b in self.lanes:
            b.hide()
            self.lay.removeWidget(b)
            b.deleteLater()
        self.lanes = []
        gestures = picked(self.store)
        for i, g in enumerate(gestures):
            b = button("%d  %s" % (i + 1, describe(g)))
            named(b, tr("%s: a lane, change its gesture") % ("%d %s" % (i + 1, describe(g))))
            b.clicked.connect(lambda _=False, i=i: self._pick(i))
            self.lanes.append(b)
            if len(gestures) > 1:
                x = named(button("✕"), tr("Remove: %s") % describe(g))
                x.setProperty("searchless", True)
                x.clicked.connect(lambda _=False, i=i: self._set([v for k, v in enumerate(gestures) if k != i]))
                self.lanes.append(x)
        if len(gestures) < LANES:
            add = button("+ " + tr("Add a gesture"))
            add.clicked.connect(lambda: self._pick(len(gestures)))
            self.lanes.append(add)
        for b in self.lanes:
            self.lay.addWidget(b)
            b.show()

    def _pick(self, i):
        from .bindingedit import KEY, pick_trigger, singles
        mine = picked(self.store)
        free = [t for t in singles() if t not in TOO_SLOW and t != KEY and (t not in mine or mine[i:i + 1] == [t])]
        got = pick_trigger(self, free, mine[i] if i < len(mine) else None, tr("Which gesture plays this lane?"))
        if got:
            self._set(mine[:i] + [got] + mine[i + 1:])

    def _set(self, gestures):
        self.store.set("song_gestures", json.dumps(gestures, ensure_ascii=False))
        self.refresh()


class SongGame(QWidget):
    finished = Signal()

    def __init__(self, runner, store):
        super().__init__()
        self.setWindowTitle(tr("unhindered song game"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.runner, self.store = runner, store
        self.gestures = picked(store)
        self.song = store.get("song") if store.get("song") in songs.SONGS else "ode"
        self.pace = store.get("song_pace") if store.get("song_pace") in songs.SPAN else "normal"
        self.stage, self.since, self.rounds = "ready", time.monotonic(), 0      # "ready", "play", "result"
        self.play, self.player, self.record = None, None, False
        self.on = [False] * len(self.gestures)
        self.flash = [(-9.0, "")] * len(self.gestures)      # per lane: when and what was last hit or missed
        self.closed = False
        self.was_on, self.was_gestures = runner.on_target(), runner.show_gestures
        if runner.engine:
            runner.set_on(False)
        runner.show_gestures = True
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # --- playing ------------------------------------------------------------------------------------------
    def _seen(self, snap):
        """Per lane whether its gesture is on: face and hand gestures as soon as they are seen (confirming takes longer),
        the head, markers and voice as they trigger."""
        if snap is None:
            return [False] * len(self.gestures)
        seen, trig = snap.seen or (), (snap.live or {}).get("triggers", ())
        return [g in seen if g in FACE else g in seen or g in trig for g in self.gestures]

    def begin(self):
        if self.stage == "play":
            return
        self.play = songs.Play(songs.chart(self.song, len(self.gestures), self.pace, self.rounds))
        self.player = songs.Player(self.song)
        self.rounds += 1
        self.stage, self.record = "play", False
        self.player.start()

    def _now(self, t=None):
        """The song's time, at a moment t of the clock (a camera picture is a little old when it arrives)."""
        late = min(max(time.monotonic() - t, 0.0), 0.5) if t is not None else 0.0
        return self.player.time() - late

    def press(self, lane, t=None):
        if self.stage == "play":
            cue = self.play.press(lane, self._now(t))
            if cue is not None:
                self.flash[lane] = (time.monotonic(), cue["state"])
        elif self.stage == "result" and time.monotonic() - self.since > AGAIN_AFTER_S:
            if lane == 0:
                self.begin()
            elif lane == len(self.gestures) - 1:    # (the last lane, not the second: a smile there would close it)
                self.end()

    def _tick(self):
        if not self.runner.isRunning():
            self.end()
            return
        snap = self.runner.snapshot
        on = self._seen(snap)
        for i, (a, b) in enumerate(zip(on, self.on)):
            if a and not b:
                self.press(i, snap.t)
                if self.closed:
                    return
        self.on = on
        if self.stage == "play":
            now = self._now()
            for cue in self.play.tick(now):
                self.flash[cue["lane"]] = (time.monotonic(), "missed")
            self.player.loud(self.play.heard(now))
            if self.player.over():
                self._result()
        elif self.stage == "result" and time.monotonic() - self.since > CLOSE_AFTER_S:
            self.end()
            return
        auto_start(self, self.stage == "ready", self.begin)
        self.update()

    def _result(self):
        self.player.stop()
        self.stage, self.since = "result", time.monotonic()
        best, key = best_of(self.store), "%s %s %d" % (self.song, self.pace, len(self.gestures))
        self.record = self.play.score > int(best.get(key, 0))
        if self.record:
            best[key] = self.play.score
            self.store.set("song_best", json.dumps(best))

    def keyPressEvent(self, e):
        k = e.key() - Qt.Key_1
        if e.key() == Qt.Key_Escape:
            self.end()
        elif e.key() == Qt.Key_Space:
            self.begin()
        elif 0 <= k < len(self.gestures) and not e.isAutoRepeat():
            self.press(k)

    def end(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        if self.player is not None:
            self.player.stop()
        self.runner.show_gestures = self.was_gestures
        if self.runner.engine:
            self.runner.set_on(self.was_on)
        self.close()
        self.finished.emit()

    def closeEvent(self, e):
        if not self.closed:
            self.end()
        e.accept()

    # --- drawing ------------------------------------------------------------------------------------------
    def _text(self, p, box, text, size, colour, bold=False, flags=Qt.AlignCenter):
        f = QFont(self.font())
        f.setPointSizeF(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(colour))
        p.drawText(box, flags, text)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.NIGHT
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(c.BG))
        n = len(self.gestures)
        lane_w = min(w * 0.62 / n, 210.0)
        left, line = (w - lane_w * n) / 2, h * 0.76
        r = min(lane_w * 0.3, 44.0)
        now = self._now() if self.stage == "play" else 0.0
        for i, g in enumerate(self.gestures):
            x, colour = left + i * lane_w, QColor(COLOURS[i])
            back = QColor(colour)
            back.setAlpha(46 if self.on[i] else 16)
            p.fillRect(QRectF(x + 3, 0, lane_w - 6, line + r + 8), back)
            mid = QPointF(x + lane_w / 2, line)
            p.setPen(QPen(colour, 6 if self.on[i] else 3))
            fill = QColor(colour)
            fill.setAlpha(150 if self.on[i] else 0)
            p.setBrush(fill)
            p.drawEllipse(mid, r, r)
            self._text(p, QRectF(x + 6, line + r + 14, lane_w - 12, 64), "%d  %s" % (i + 1, describe(g)), 13,
                       c.TEXT, self.on[i], Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap)
            at, what = self.flash[i]
            age = time.monotonic() - at
            if age < 0.7 and self.stage == "play":
                word = {"perfect": tr("Perfect!"), "good": tr("Good"), "missed": tr("Missed")}.get(what, "")
                self._text(p, QRectF(x, line - r - 46 - 26 * age, lane_w, 30), word, 15,
                           {"perfect": c.OK, "good": c.TEXT}.get(what, c.BAD), True)
                if what != "missed":
                    p.setBrush(Qt.NoBrush)
                    ring = QColor(colour)
                    ring.setAlpha(int(255 * (1 - age / 0.7)))
                    p.setPen(QPen(ring, 5))
                    p.drawEllipse(mid, r * (1 + 1.2 * age), r * (1 + 1.2 * age))
        if self.stage == "play":
            for cue in self.play.cues:
                left_s = cue["t"] - now
                if left_s > FALL_S or left_s < -0.5 or cue["state"] in ("perfect", "good"):
                    continue
                y = line - left_s / FALL_S * (line + r)
                self._note(p, QPointF(left + (cue["lane"] + 0.5) * lane_w, y), r * 0.8, cue["lane"],
                           cue["state"] == "missed")
        self._mirror(p, w, h)
        self._words(p, w, h)

    def _note(self, p, at, r, lane, missed):
        """A note: each lane its own shape and number, not only its colour."""
        colour = QColor(COLOURS[lane])
        if missed:
            colour.setAlpha(60)
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        if lane == 0:
            p.drawEllipse(at, r, r)
        else:                                   # a square, a triangle, a diamond, a hexagon
            sides, turn = ((4, 45), (3, -90), (4, 0), (6, 0))[lane - 1]
            size = r * (1.3 if sides < 6 else 1.05)
            p.drawPolygon([QPointF(at.x() + size * math.cos(math.radians(turn + 360 * k / sides)),
                                   at.y() + size * math.sin(math.radians(turn + 360 * k / sides)))
                           for k in range(sides)])
        self._text(p, QRectF(at.x() - r, at.y() - r, 2 * r, 2 * r), str(lane + 1), 15, "#101010", True)

    def _mirror(self, p, w, h):
        """The camera picture small in the corner, as a mirror: whether the face is in view."""
        snap = self.runner.snapshot
        if snap is None or snap.frame is None:
            return
        img = np.ascontiguousarray(snap.frame[:, ::-1])
        ih, iw = img.shape[:2]
        mw = min(w * 0.17, 300.0)
        p.drawImage(QRectF(w - mw - 20, 20, mw, mw * ih / iw),
                    QImage(img.data, iw, ih, img.strides[0], QImage.Format_BGR888))

    def _words(self, p, w, h):
        c, side = theme.NIGHT, w * 0.18
        name = tr(songs.SONG_NAMES[self.song])
        wrap = Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap
        self._text(p, QRectF(20, 20, side, 90), name, 14, c.TEXT, True, wrap)
        self._text(p, QRectF(0, h - 34, w, 26), tr("Esc = stop, keys 1 to %d play the lanes too") % len(self.gestures),
                   10, c.DIM)
        if self.stage == "play":
            self._text(p, QRectF(20, 120, side, 60), "%d" % self.play.score, 32, c.TEXT, True, wrap)
            self._text(p, QRectF(20, 185, side, 90), tr("%d in a row (counts x%d)") % (self.play.streak, self.play.times()),
                       13, c.OK if self.play.times() > 1 else c.DIM, False, wrap)
            if self.player.error:
                self._text(p, QRectF(20, 280, side, 90), tr("No sound: the sound device could not be opened."), 11,
                           c.WARN, False, wrap)
            return
        box = QRectF(w * 0.2, h * 0.14, w * 0.6, h * 0.46)
        shade = QColor(c.BG)
        shade.setAlpha(225)
        p.setPen(QPen(QColor(c.EDGE), 1))
        p.setBrush(shade)
        p.drawRoundedRect(box, 14, 14)
        inside = box.adjusted(30, 24, -30, -24)
        if self.stage == "ready":
            text = tr("Make the gesture when its note reaches the circle: the melody plays on. Miss one and it falls "
                      "silent until the next.\n\nTry them now: a circle lights up when its gesture is seen. Relax your "
                      "face in between: a gesture that is held on does not count again.")
            self._text(p, inside, text, 16, c.TEXT, False, Qt.AlignCenter | Qt.TextWordWrap)
            return
        stars = self.play.stars()
        hits = sum(x["state"] in ("perfect", "good") for x in self.play.cues)
        lines = [tr("%d points") % self.play.score + ("  " + tr("(your best so far)") if self.record else ""),
                 tr("%d of %d gestures, %d perfect, %d in a row at most") % (
                     hits, len(self.play.cues), sum(x["state"] == "perfect" for x in self.play.cues), self.play.best),
                 "", tr("Again: %s, or Space") % describe(self.gestures[0])]
        lines.append(tr("Stop: %s, or Esc") % describe(self.gestures[-1]) if len(self.gestures) > 1 else tr("Stop: Esc"))
        self._text(p, QRectF(inside.x(), inside.y(), inside.width(), 70), "★" * stars + "☆" * (5 - stars), 40, "#f5d90a")
        self._text(p, inside.adjusted(0, 80, 0, 0), "\n".join(lines), 16, c.TEXT, False, Qt.AlignCenter | Qt.TextWordWrap)
