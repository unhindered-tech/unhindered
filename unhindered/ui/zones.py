"""Safe zones on the Face page: some gestures are not recognised at certain head angles, so a green-orange-red map shows
where each one works and where it will likely fail, from the person's own training data and setup/light. One map per
expression over head direction (facemodel.zone_grid: from the person's own moving/angled/relaxed recordings, scored by
the half of the model that did not learn them), recomputed for the current threshold, side correction and speed limit.
Grey = no data there (e.g. a side the person cannot turn to). A box per expression: only start inside its zone
(gestures.ZONE_OK)."""

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..bindings import describe
from . import theme
from ..i18n import tr

NODATA = QColor("#5a5f6a")
WORKS, SO_SO = 0.7, 0.4     # reliability levels: works from WORKS; so-so from SO_SO (gestures.ZONE_OK) up; below: fails
# a pattern on top of the colour, so the levels do not rest on colour alone (colour blindness, a monochrome display)
PATTERNS = {"works": None, "so-so": Qt.Dense6Pattern, "fails": Qt.BDiagPattern, "none": Qt.DiagCrossPattern}
LEVEL_NAMES = (("works", "works"), ("so-so", "so-so"), ("fails", "likely fails"), ("none", "no data"))


def level(r):
    """Reliability (nan = no data) -> "works" / "so-so" / "fails" / "none"."""
    if r is None or np.isnan(r):
        return "none"
    return "works" if r >= WORKS else "so-so" if r >= SO_SO else "fails"


def paint_cell(p, rect, r):
    """One map cell: its colour, and its level's pattern over it."""
    p.fillRect(rect, NODATA if level(r) == "none" else colour(r))
    pattern = PATTERNS[level(r)]
    if pattern is not None:
        p.fillRect(rect, QBrush(QColor(0, 0, 0, 120), pattern))


def summary(grid):
    """The map in words (for screen readers): the share of the directions with data at each level."""
    valid = grid[~np.isnan(grid)]
    if not valid.size:
        return tr("no data yet")
    parts = []
    shares = {"works": np.mean(valid >= WORKS), "so-so": np.mean((valid >= SO_SO) & (valid < WORKS)),
              "fails": np.mean(valid < SO_SO)}
    for key, name in LEVEL_NAMES[:3]:
        share = shares[key]
        if share:
            parts.append(tr("%s in %.0f%% of the directions") % (tr(name), 100 * share))
    return "; ".join(parts)


def colour(r):
    """Reliability 0..1 -> bad .. warning .. good (the status palette: red .. orange .. green, or colour-blind safe)."""
    bad, warn, good = QColor(theme.BAD), QColor(theme.WARN), QColor(theme.OK)
    a, b, t = (bad, warn, r / 0.5) if r < 0.5 else (warn, good, (r - 0.5) / 0.5)
    t = min(max(t, 0.0), 1.0)
    return QColor(*(int(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


class ZoneLegend(QWidget):
    """What the map's colours and patterns mean, in words beside each swatch."""

    def __init__(self):
        super().__init__()
        from PySide6.QtWidgets import QHBoxLayout
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        for key, name in LEVEL_NAMES:
            sw = _Swatch({"works": 0.9, "so-so": 0.55, "fails": 0.1, "none": float("nan")}[key])
            h.addWidget(sw)
            h.addWidget(QLabel(tr(name)))
            h.addSpacing(10)
        h.addStretch(1)
        self.setAccessibleName(tr("Map legend: %s") % ", ".join(tr(n) for _, n in LEVEL_NAMES))


class _Swatch(QWidget):
    def __init__(self, r):
        super().__init__()
        self.r = r
        self.setFixedSize(26, 16)

    def paintEvent(self, e):
        p = QPainter(self)
        paint_cell(p, QRectF(self.rect()), self.r)


class ZoneMap(QWidget):
    """A reliability map (rows = pitch up..down on screen top..bottom, columns = yaw left..right) + your head."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(190, 120)
        self.grid, self.head = None, None

    def paintEvent(self, e):
        from ..facemodel import ZONE_PITCH, ZONE_YAW
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.PANEL))
        g = self.grid
        if g is not None:
            cw, ch = w / g.shape[1], h / g.shape[0]
            for i in range(g.shape[0]):
                for j in range(g.shape[1]):          # top row = looking up; grey = no data there (the card says so)
                    paint_cell(p, QRectF(j * cw, (g.shape[0] - 1 - i) * ch, cw + 0.5, ch + 0.5), g[i, j])
        to_xy = lambda yaw, pitch: ((yaw - ZONE_YAW[0]) / (ZONE_YAW[-1] - ZONE_YAW[0]) * w,
                                    (1 - (pitch - ZONE_PITCH[0]) / (ZONE_PITCH[-1] - ZONE_PITCH[0])) * h)
        cx, cy = to_xy(0, 0)                    # where you look at the screen centre
        p.setPen(QPen(QColor(theme.TEXT), 1))
        p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
        p.drawLine(QPointF(cx, cy - 6), QPointF(cx, cy + 6))
        if self.head is not None:
            x, y = to_xy(*self.head)
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(QPointF(min(max(x, 4), w - 4), min(max(y, 4), h - 4)), 5, 5)


TILE_W, TILE_GAP = 190, 14            # a map tile's width and the space between tiles (px)


class _OnResize(QObject):
    """Calls back when the watched widget changes size (and on_show when it is shown)."""

    def __init__(self, callback, on_show=None):
        super().__init__()
        self.callback, self.on_show = callback, on_show

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            self.callback()
        elif ev.type() == QEvent.Show and self.on_show is not None:
            self.on_show()
        return False


REFRESH_MS = 400        # settings changes are taken over this long after the last one (a dragged slider: once)


class MapsCard:
    """All gestures' maps together on the Maps page.
    Per gesture a tile: its map for the condition in use (the 8 expressions from the face model, the others from
    gesturemaps.py; a double shows its single gesture's map), or "not trained yet" with a Train button. The gestures
    that are not built yet appear only with the Test page checkbox."""

    def __init__(self, page, store, train):
        self.store, self.train = store, train
        c = page.card("Maps: where each gesture works", "For the condition in use, from your own trainings: green and "
                      "plain = recognised and rarely by itself, orange with dots = so-so, red with stripes = likely to "
                      "fail or fire by itself, grey criss-cross = no data. Left/right = turning your head, top/bottom = looking up/down; + = the screen centre, the "
                      "dot = your head now. Not trained yet: Train records just that gesture (centred, following a "
                      "dot, moving freely; doubles and head movements their own way).")
        self.box = QWidget()
        self.box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # takes the page's width; rows follow it
        self.box.setMinimumWidth(TILE_W)
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(TILE_GAP)
        from .widgets import search_field
        self.search = ""
        c.wide(search_field(self._search))
        c.wide(ZoneLegend())
        c.wide(self.box)
        self.cells, self.lines, self.cols = [], [], 0
        self.names = []                         # per cell: (gesture, shown name), for the search
        self._resized = _OnResize(self._place, self._shown)
        self.box.installEventFilter(self._resized)
        self.stale = False                      # settings changed while the maps were not shown
        self._later = QTimer(singleShot=True, interval=REFRESH_MS)
        self._later.timeout.connect(self._settled)
        self.maps, self._grids = {}, None
        self._todo, self._run, self.building = [], 0, False     # tiles still to make (refresh, _build)
        self.speed, self._measuring = None, None     # gesturespeed results / measuring thread
        self._poll = QTimer()
        self._poll.timeout.connect(self._measure_done)
        store.changed.connect(lambda key: self._later.start() if key in ("*", "scenarios", "active_condition", "condition",
                                                                    "experimental", "face_turned", "grab_quick",
                                                                    "grab_pace",
                                                                    "face_speed_gate") or key.startswith("thr_") else None)
        self.stale = True                       # built when first shown

    def request_refresh(self):
        """Make the tiles again once changes settle, and only when shown (a change on another page waits)."""
        self._later.start()

    def _settled(self):
        """Settings stopped changing: the maps follow now if they are shown, else when they are next shown (each
        refresh rebuilds every tile and may measure the recordings again)."""
        if self.box.isVisible():
            self.refresh()
        else:
            self.stale = True

    def _shown(self):
        if self.stale:                          # (made just after the page appears: the switch itself stays quick)
            self.stale = False
            self.building = True                # (from now: the tiles are being made)
            QTimer.singleShot(0, self.refresh)

    def gestures(self):
        from ..experimental import BLEND
        from ..gesturenames import FACE
        from .facerec import TRY
        short = {n: shown for n, (shown, _) in BLEND.items()}      # short names (the cues are whole sentences)
        short.update({"Flick_Left": "Head flick: left", "Flick_Right": "Head flick: right", "Flick_Up": "Head flick: up",
                      "Flick_Down": "Head flick: down"})
        out = [(g, describe(g)) for g in FACE] + [("Mouth_Open", describe("Mouth_Open"))]
        out += [(g + "_x2", describe(g + "_x2")) for g in FACE]
        out += [(g, describe(g)) for g in ("Nod", "Shake")]
        if self.store.get("experimental"):
            out += [(g, tr(short.get(g, g)) + " " + tr("(not built yet)")) for g in TRY
                    if g not in ("Nod", "Shake") and g not in FACE]
        return out

    def _grid_of(self, gesture, cond):
        """(grid or None, caption). A double shows its single gesture's map (worked out in _compute)."""
        from ..gesturenames import repeat_of
        return (self._grids or {}).get(repeat_of(gesture)[0]), ""

    @staticmethod
    def _compute(cfg, cond, bases):
        """Every base gesture's map: {base: grid or None}. Runs in a thread (the expressions' maps are big sums over
        every recorded frame: up to a second each in the window's thread)."""
        from .. import gesturemaps
        from ..facemodel import GESTURES, FaceModel, path_for, zone_grid
        model = FaceModel(path_for(cfg))
        zone = model.m.get("zone") if model.ready else None
        turned = bool(cfg.get("face_turned") and model.dirs is not None)
        out = {}
        for base in bases:
            if base in GESTURES and zone is not None:
                out[base] = zone_grid(zone, GESTURES.index(base), cfg.get("thr_" + base), turned,
                                      cfg.get("face_speed_gate"))[0]
            else:
                got = gesturemaps.load(cond, base)
                out[base] = got["grid"] if got is not None else None
        return out

    def _speed_for(self, cond):
        """The condition's speed measurement; measured again in a thread when missing or made with other thresholds."""
        from .. import gesturespeed
        from ..gesturenames import FACE
        from ..conditions import load as load_conds
        m = gesturespeed.load(cond)
        names = [d.name for d, _ in gesturespeed._recordings(cond, load_conds(self.store.get("scenarios")))]
        stale = m is None or m.get("recordings") != names or any(abs(v.get("thr", -1) - self.store.get("thr_" + n)) > 1e-6
                                 for n, v in m.get("expressions", {}).items() if n in FACE)
        if stale and self._measuring is None:
            import threading
            cfg, conds = dict(self.store.cfg), load_conds(self.store.get("scenarios"))

            def work():
                try:
                    gesturespeed.measure(cfg, cond, conds)     # (saved; _measure_done loads it)
                except Exception as e:           # (a damaged recording: no speeds, the maps still show)
                    print("unhindered: measuring gesture speed failed: %s" % e)
            self._measuring = threading.Thread(target=work, daemon=True)
            self._measuring.start()
            from . import busy
            busy.begin("gesture speed", tr("Measuring how fast your gestures are…"))
            self._poll.start(300)
        return m if not stale else None

    def _measure_done(self):
        if self._measuring is not None and not self._measuring.is_alive():
            self._poll.stop()
            self._measuring = None
            from . import busy
            busy.end("gesture speed")
            self.refresh()

    def _speed_block(self, v, g, m):
        """Under an expression's tile: what to expect from it (measured from your recordings) and a recommendation."""
        from .. import gesturespeed
        if self._measuring is not None and m is None:
            lab = QLabel(tr("measuring how fast it is…"))
            lab.setObjectName("faint")
            v.addWidget(lab)
            return
        e = (m or {}).get("expressions", {}).get(g)
        if not e:
            return
        rec, lines = gesturespeed.recommend(e, self.store.cfg, g)
        text = "\n".join(tr(fmt) % args for fmt, args in lines)
        lab = QLabel(text)
        lab.setObjectName("faint")
        lab.setWordWrap(True)
        lab.setFixedWidth(190)
        lab.setMinimumHeight(lab.heightForWidth(190))     # (wrapped text was cut off next to a button)
        lab.setToolTip(tr("measured from your own recordings of it in this condition: dips = it reads weaker for a "
                          "moment while held (the pointer pauses, then goes on)"))
        v.addWidget(lab)
        todo = {k: val for k, val in rec.items()
                if (k == "grab_quick" and g not in self.store.get("grab_quick"))
                or (k.startswith("thr_") and abs(self.store.get(k) - val) > 1e-6)}
        if todo:
            what = []
            if "grab_quick" in todo:
                what.append(tr("grab quickly"))
            if "thr_" + g in todo:
                what.append(tr("its line at %.2f") % todo["thr_" + g])
            b = QPushButton(tr("Use recommended: %s") % ", ".join(what))
            b.setToolTip(tr("from how fast and steady your own recordings of it are"))
            b.clicked.connect(lambda _=False, g=g, todo=todo: self._apply(g, todo))
            v.addWidget(b)

    def _apply(self, g, todo):
        for k, val in todo.items():
            if k == "grab_quick":
                self.store.set("grab_quick", sorted(set(self.store.get("grab_quick")) | {g}))
            else:
                self.store.set(k, val)
        self.refresh()

    def refresh(self):
        """Work the maps out again in a thread, then make the tiles (only when something shown changed)."""
        from ..conditions import effective
        from ..gesturenames import repeat_of
        cond = effective(self.store.cfg)
        speed = self._speed_for(cond)
        todo = [(g, shown, cond, speed) for g, shown in self.gestures()]
        bases = list(dict.fromkeys(repeat_of(g)[0] for g, *_ in todo))
        self._run += 1
        run = self._run
        self.building = True
        from . import busy
        busy.run("maps", tr("Making the maps…"), lambda: self._compute(dict(self.store.cfg), cond, bases),
                 lambda got: self._computed(run, todo, got))

    def _signature(self, todo, grids):
        """What the tiles show: the same as last time = nothing to make again."""
        import json
        from ..facemodel import GESTURES
        keys = ("zone_only", "grab_quick") + tuple("thr_" + g for g in GESTURES)
        speed = todo[0][3] if todo else None
        return (tuple((g, shown, cond) for g, shown, cond, _ in todo),
                tuple((b, None if v is None else v.tobytes()) for b, v in sorted(grids.items())),
                json.dumps(speed, sort_keys=True, default=str), self._measuring is not None,
                json.dumps([self.store.get(k) for k in keys], default=str))

    def _computed(self, run, todo, got):
        from . import busy
        if run != self._run:                    # (a newer refresh started meanwhile)
            return
        if isinstance(got, Exception):
            print("unhindered: making the maps failed: %s" % got)
            got = {}
        sig = self._signature(todo, got)
        if sig == getattr(self, "_shown_sig", None) and self.cells:
            self.building = False               # (the same maps: the tiles stay as they are)
            return
        self._shown_sig = sig
        self._grids = got
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.maps, self.cells, self.lines, self.cols, self.names = {}, [], [], 0, []
        self._todo = todo
        busy.begin("maps", tr("Making the maps…"))
        self._build(run)

    BATCH = 6               # tiles made per turn of the window's event loop (all at once: half a second frozen)

    def _build(self, run):
        """Make the next few tiles, then let the window do its other work (input, the camera view) before the rest."""
        if run != self._run:                    # (a newer refresh started meanwhile)
            return
        for g, shown, cond, speed in self._todo[:self.BATCH]:
            self._tile(g, shown, cond, speed)
        del self._todo[:self.BATCH]
        self.cols = 0                           # (places again, with the new tiles)
        self._place()
        if self._todo:
            QTimer.singleShot(0, lambda: self._build(run))
        else:
            self.building = False
            from . import busy
            busy.end("maps")

    def _tile(self, g, shown, cond, speed):
        """One gesture's tile: its map with what can be done there, or "not trained yet"."""
        from ..gesturenames import FACE
        cell = QWidget()
        v = QVBoxLayout(cell)
        v.setContentsMargins(0, 0, 0, 8)
        v.setSpacing(3)
        title = QLabel(shown)
        title.setWordWrap(True)
        title.setFixedWidth(190)
        v.addWidget(title)
        grid, _ = self._grid_of(g, cond)
        if grid is not None:
            m = ZoneMap()
            m.grid = grid
            m.setAccessibleName(tr("Map of %s") % shown)
            m.setAccessibleDescription(summary(grid))
            m.setToolTip(summary(grid))
            self.maps[g] = m
            v.addWidget(m)
            valid = ~np.isnan(grid)
            cap = QLabel(tr("reliable in %.0f%% of where you moved") % (100 * np.mean(grid[valid] >= 0.7))
                         + (tr(" (the single gesture's map)") if g.endswith("_x2") else "")
                         if valid.any() else tr("no data yet"))
            cap.setObjectName("faint")
            cap.setWordWrap(True)
            cap.setFixedWidth(190)
            cap.setMinimumHeight(cap.heightForWidth(190))
            v.addWidget(cap)
            from ..facemodel import GESTURES
            if g in GESTURES:                   # the built expressions: may only start inside their zone
                only = QCheckBox(tr("only start inside its zone"))
                only.setChecked(g in self.store.get("zone_only"))
                only.toggled.connect(lambda on, g=g: self.store.set("zone_only", sorted(
                    set(self.store.get("zone_only")) - {g} | ({g} if on else set()))))
                v.addWidget(only)
            if g in FACE:
                self._speed_block(v, g, speed)
            again = QPushButton(tr("Train again"))
            from .widgets import recording
            recording(again)                        # (training records the gesture)
            again.clicked.connect(lambda _=False, g=g: self.train(g))
            v.addWidget(again)
        else:
            ph = QLabel(tr("Not trained in this condition yet") if cond else tr("Not trained yet"))
            ph.setObjectName("faint")
            ph.setWordWrap(True)
            ph.setFixedSize(190, 70)
            ph.setAlignment(Qt.AlignCenter)
            v.addWidget(ph)
            b = QPushButton(tr("Train"))
            from .widgets import recording
            recording(b)
            b.setObjectName("primary")
            b.clicked.connect(lambda _=False, g=g: self.train(g))
            v.addWidget(b)
        v.addStretch(1)
        self.cells.append(cell)
        self.names.append((g, shown))

    def _search(self, text):
        self.search = text
        self.cols = 0                           # (places again)
        self._place()

    def _place(self):
        """Tiles in rows as wide as the page allows (narrow window or big text: fewer per row), a divider between
        rows (the buttons belong to the map above them)."""
        from .widgets import matches
        width = self.box.width() or 5 * (TILE_W + TILE_GAP)
        cols = max(1, min(len(self.cells) or 1, (width + TILE_GAP) // (TILE_W + TILE_GAP)))
        if cols == self.cols:
            return
        self.cols = cols
        for w in self.cells + self.lines:
            self.grid.removeWidget(w)
        for line in self.lines:
            line.deleteLater()
        self.lines = []
        shown = []
        for cell, (g, name) in zip(self.cells, self.names):
            ok = not self.search or matches(self.search, name, g)
            cell.setVisible(ok)
            if ok:
                shown.append(cell)
        for k, cell in enumerate(shown):
            row = k // cols
            if row and k % cols == 0:
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setStyleSheet("color: %s" % theme.LINE)
                self.grid.addWidget(line, 2 * row - 1, 0, 1, cols)
                self.lines.append(line)
            self.grid.addWidget(cell, 2 * row, k % cols)

    def live(self, snap):
        head = snap.live.get("head_dir") if snap and snap.live else None
        for m in self.maps.values():
            if m.head != head:
                m.head = head
                m.update()
