"""Game controller page (output): a virtual Xbox One controller for games. A picture of the controller: click a button,
trigger, d-pad direction or stick direction to bind a gesture to it (the binding edit window opens with it filled
in); the same as a list for the keyboard and screen readers. The head can drive a stick in Games mode."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QPushButton, QSizePolicy, QTableWidget,
                               QTableWidgetItem, QWidget)

from ..bindings import GAMEPAD_ACTIONS, MODES, binding, describe
from ..gamepad import PARTS, part_name
from ..i18n import tr
from . import theme
from .voicepage import ROW_H, _centred
from .widgets import Page, combo, label, named, recording

W, H = 560.0, 360.0                     # the drawing's own units (scaled to the widget)
STICK_R, CLICK_R = 36.0, 14.0           # a stick's ring, and its middle (the stick click)
STICK_AT = {"LS": QPointF(150, 150), "RS": QPointF(345, 228)}
DPAD_AT = QPointF(215, 228)
FACE_AT = {"Y": QPointF(410, 116), "X": QPointF(376, 150), "B": QPointF(444, 150), "A": QPointF(410, 184)}
ROUND = {"View": (QPointF(246, 140), 11), "Menu": (QPointF(314, 140), 11), "Xbox": (QPointF(280, 98), 17)}
RECTS = {"LT": QRectF(95, 8, 90, 34), "RT": QRectF(375, 8, 90, 34), "LB": QRectF(80, 50, 130, 24),
         "RB": QRectF(350, 50, 130, 24),
         "Up": QRectF(202, 190, 26, 26), "Down": QRectF(202, 240, 26, 26), "Left": QRectF(176, 215, 26, 26),
         "Right": QRectF(228, 215, 26, 26)}
FACE_COLOURS = {"A": "#5cb85c", "B": "#d9534f", "X": "#3b82f6", "Y": "#e0b030"}    # (the letters say it too)
ARROWS = {"Up": "▲", "Down": "▼", "Left": "◀", "Right": "▶"}


def part_at(x, y):
    """The part at a point of the drawing (W x H units), or None."""
    p = QPointF(x, y)
    for name, r in RECTS.items():
        if r.contains(p):
            return name
    for name, c in FACE_AT.items():
        if math.hypot(x - c.x(), y - c.y()) <= 16:
            return name
    for name, (c, r) in ROUND.items():
        if math.hypot(x - c.x(), y - c.y()) <= r + 3:
            return name
    for stick, c in STICK_AT.items():
        dx, dy = x - c.x(), y - c.y()
        d = math.hypot(dx, dy)
        if d <= CLICK_R:
            return stick
        if d <= STICK_R + 6:                    # the ring: the direction pushed
            if abs(dx) > abs(dy):
                return "%s_%s" % (stick, "Right" if dx > 0 else "Left")
            return "%s_%s" % (stick, "Down" if dy > 0 else "Up")
    return None


def way_note(b):
    """How a bound button is done, when not simply held: " (pressed)", " (pressed every 100 ms)", " (toggle)"."""
    if b["action"] == "gamepad_toggle":
        return tr(" (toggle)")
    if b["action"] == "gamepad_tap":
        return tr(" (pressed every %d ms)") % b["repeat"] if b.get("repeat") else tr(" (pressed)")
    return ""


class ControllerView(QWidget):
    """The controller drawn; bound parts in the accent colour, held ones bright; a click picks a part."""
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.bound, self.held, self.hover = set(), set(), None
        self.setMouseTracking(True)
        self.setMinimumSize(420, 270)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(330)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(tr("Game controller: click a part to bind a gesture to it (the list below does the same)"))

    def _scale(self):
        k = min(self.width() / W, self.height() / H)
        return k, (self.width() - W * k) / 2, (self.height() - H * k) / 2

    def _part(self, pos):
        k, ox, oy = self._scale()
        return part_at((pos.x() - ox) / k, (pos.y() - oy) / k)

    def mouseMoveEvent(self, e):
        part = self._part(e.position())
        if part != self.hover:
            self.hover = part
            self.setToolTip(part_name(part) if part else "")
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        part = self._part(e.position())
        if part is not None and e.button() == Qt.LeftButton:
            self.picked.emit(part)

    def show_state(self, bound, held):
        if (set(bound), set(held)) != (self.bound, self.held):
            self.bound, self.held = set(bound), set(held)
            self.update()

    def _fill(self, part, base=None):
        if part in self.held:
            return QColor(theme.OK)
        if part == self.hover:
            return QColor(theme.ACCENT).lighter(130)
        if part in self.bound:
            return QColor(theme.ACCENT)
        return QColor(base or theme.PANEL)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k, ox, oy = self._scale()
        p.translate(ox, oy)
        p.scale(k, k)
        edge = QPen(QColor(theme.EDGE), 2)
        body = QPainterPath()                   # the body and its two grips, as one outline
        body.addRoundedRect(QRectF(62, 72, 436, 196), 90, 90)
        for x in (128, 432):
            grip = QPainterPath()
            grip.addEllipse(QPointF(x, 262), 64, 86)
            body = body.united(grip)
        p.setPen(edge)
        p.setBrush(QColor(theme.CARD))
        p.drawPath(body)
        font = QFont(p.font())
        font.setPointSizeF(11)
        font.setBold(True)
        p.setFont(font)

        def text(r, words, colour=None):
            p.setPen(QColor(colour or theme.TEXT))
            p.drawText(r, Qt.AlignCenter, words)
        for name, r in RECTS.items():
            p.setPen(edge)
            p.setBrush(self._fill(name))
            p.drawRoundedRect(r, 6, 6)
            text(r, ARROWS.get(name, name), theme.ON_ACCENT if name in self.bound | self.held else None)
        for name, c in FACE_AT.items():
            own = QColor(FACE_COLOURS[name]).darker(165 if theme.LOOK == "light" else 100).name()
            p.setPen(QPen(QColor(own), 3))
            p.setBrush(self._fill(name))
            p.drawEllipse(c, 16, 16)
            text(QRectF(c.x() - 16, c.y() - 16, 32, 32), name,
                 theme.ON_ACCENT if name in self.bound | self.held else own)
        for name, (c, r) in ROUND.items():
            p.setPen(edge)
            p.setBrush(self._fill(name))
            p.drawEllipse(c, r, r)
            text(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), {"View": "⧉", "Menu": "≡", "Xbox": "X"}[name])
        for stick, c in STICK_AT.items():       # four wedges (directions) and the middle (the click)
            for i, (d, start) in enumerate((("Right", -45), ("Up", 45), ("Left", 135), ("Down", 225))):
                part = "%s_%s" % (stick, d)
                path = QPainterPath(c)
                path.arcTo(QRectF(c.x() - STICK_R, c.y() - STICK_R, 2 * STICK_R, 2 * STICK_R), start, 90)
                path.closeSubpath()
                p.setPen(edge)
                p.setBrush(self._fill(part))
                p.drawPath(path)
            p.setBrush(self._fill(stick, theme.CARD))
            p.drawEllipse(c, CLICK_R, CLICK_R)
            text(QRectF(c.x() - CLICK_R, c.y() - CLICK_R, 2 * CLICK_R, 2 * CLICK_R), stick[0])
        p.end()


class ControllerPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Game controller", "A virtual Xbox One controller: games see a real game controller. Click a part "
                                       "of the controller (or pick it in the list) to bind a gesture, sound or key to "
                                       "it. In Games mode your head can move a stick.")
        self.store, self.app = store, app
        c = self.card("Your head")
        combo(store, c, "joy_output", "In Games mode the head moves",
              [("mouse", "the mouse"), ("left_stick", "the left stick (walk, move)"),
               ("right_stick", "the right stick (look, camera)")],
              "the stick the head moves works like the mouse in Games mode: the dead zone, curve and speed settings "
              "of the Mouse page apply (full deflection = top speed)")
        self.mode_note = c.wide(label("", "faint", wrap=True))
        self.use_games = QPushButton(tr("Use Games mode"))
        self.use_games.clicked.connect(lambda: self.store.set("mode", "joystick"))
        c.wide(self.use_games)
        c = self.card("Buttons", "Bound parts are coloured; a part lights up while it is held.")
        self.view = ControllerView()
        self.view.picked.connect(lambda part: self.menu(part, QCursor.pos()))
        c.wide(self.view)
        self.state = c.wide(label("", "faint", wrap=True))
        from ..system import PLATFORM
        if PLATFORM == "windows":             # the driver VIIPER needs is installed by the person
            from .. import gamepad
            self.get_driver = QPushButton(tr("Get usbip-win2 (the driver it needs)…"))
            self.get_driver.clicked.connect(self._get_driver)
            self.get_driver.setVisible(not gamepad.driver_installed())
            c.wide(self.get_driver)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        c.wide(self.table)
        store.changed.connect(lambda k: self.refresh() if k in ("bindings", "mode", "joy_output", "*") else None)
        self.refresh()

    def _bound(self):
        """{part: [binding index, ...]} of the gamepad bindings."""
        out = {}
        for i, b in enumerate(self.store.get("bindings")):
            if b["action"] in GAMEPAD_ACTIONS and b.get("keys") in PARTS:
                out.setdefault(b["keys"], []).append(i)
        return out

    def refresh(self):
        games = self.store.get("mode") == "joystick"
        head = self.store.get("joy_output")
        self.mode_note.setText("" if games else tr("Not in Games mode now: the head moves the pointer as the mode "
                                                   "says; buttons bound here work in every mode they are ticked for."))
        self.use_games.setVisible(not games and head != "mouse")
        bound = self._bound()
        bs = self.store.get("bindings")
        t = self.table
        for r in range(t.rowCount()):           # (old row widgets go at once: deleteLater left them for a moment)
            for col in range(t.columnCount()):
                w = t.cellWidget(r, col)
                if w is not None:
                    w.hide()
        t.setRowCount(len(PARTS))
        for r, part in enumerate(PARTS):
            name = part_name(part)
            item = QTableWidgetItem(name)
            t.setItem(r, 0, item)
            does = ", ".join(describe(bs[i]["trigger"]) + way_note(bs[i])
                             + ("" if bs[i].get("enabled", True) else tr(" (off)")) for i in bound.get(part, ()))
            cell = QTableWidgetItem(does or tr("not bound"))
            cell.setToolTip(does)
            if not does:
                cell.setForeground(QColor(theme.FAINT))
            t.setItem(r, 1, cell)
            record = recording(named(QPushButton(tr("Record")), tr("Record %s: do the gesture for it now") % name))
            record.setToolTip(tr("do the gesture (or say the word, press the key) and it is filled in"))
            record.clicked.connect(lambda _=False, part=part: self._new(part, record=True))
            setup = named(QPushButton(tr("Set up…")), tr("Set up %s: its binding by hand") % name)
            setup.clicked.connect(lambda _=False, part=part: self._new(part))
            buttons = [record, setup]
            if part in bound:
                edit = named(QPushButton(tr("Edit…")), tr("Edit %s: its binding") % name)
                edit.clicked.connect(lambda _=False, i=bound[part][0]: self._edit(i))
                remove = named(QPushButton("✕"), tr("%s: remove its binding") % name)
                remove.setObjectName("danger")
                remove.setToolTip(tr("remove what is bound to it"))
                remove.clicked.connect(lambda _=False, part=part: self._remove(part))
                buttons += [edit, remove]
            t.setCellWidget(r, 2, _centred(*buttons))
            t.setRowHeight(r, ROW_H)
        t.setFixedHeight(t.horizontalHeader().height() + ROW_H * len(PARTS) + 4)   # (no scroll bar of its own)
        self.view.show_state(bound, self.view.held)
        self.view.setFocusPolicy(Qt.NoFocus)    # (the table carries the keyboard: the picture is for pointing)

    COLS = ("Part", "Gesture", "")

    def menu(self, part, at):
        """A part clicked in the picture: record a gesture for it, set it up by hand, or (when bound) edit or
        remove its binding."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.setTitle(part_name(part))
        m.addSection(part_name(part))
        recording(m.addAction(tr("Record: do the gesture now"), lambda: self._new(part, record=True)))
        m.addAction(tr("Set it up by hand…"), lambda: self._new(part))
        bound = self._bound().get(part)
        if bound:
            m.addSeparator()
            trig = describe(self.store.get("bindings")[bound[0]]["trigger"])
            m.addAction(tr("Edit: %s…") % trig, lambda: self._edit(bound[0]))
            m.addAction(tr("Remove: %s") % trig, lambda: self._remove(part))
        self._menu = m                          # (kept: checks look at it)
        m.popup(at)

    def _editor(self, b, new, record=False):
        from PySide6.QtCore import QTimer
        from .bindingedit import BindingEditor
        d = BindingEditor(self, b, self.store.cfg, getattr(self.app, "runner", None), new)
        if record:                              # Detect at once: the gesture done next is filled in
            QTimer.singleShot(0, d._detect)
        return d, d.exec() == QDialog.Accepted

    def _new(self, part, record=False):
        d, ok = self._editor(binding("Mouth_Open", "gamepad", part, modes=list(MODES)), True, record)
        if ok:
            self.store.set("bindings", list(self.store.get("bindings")) + [d.result_binding()])

    def _remove(self, part):
        from .bindingspage import ask_remove
        bound = self._bound().get(part)
        if bound:
            bs = list(self.store.get("bindings"))
            if not ask_remove(self, bs[bound[0]]):
                return
            del bs[bound[0]]
            self.store.set("bindings", bs)

    def _edit(self, i):
        from .bindingspage import ask_remove
        bs = list(self.store.get("bindings"))
        if i >= len(bs):
            return
        d, ok = self._editor(bs[i], False)
        if not ok:
            return
        if d.removed:
            if not ask_remove(self, bs[i]):
                return
            del bs[i]
        else:
            bs[i] = d.result_binding()
        self.store.set("bindings", bs)

    def _get_driver(self):
        from .. import gamepad
        from ..launch import run
        run("xdg-open " + gamepad.USBIP_PAGE)     # (the browser, outside the app's network lock)

    def live(self, snap):
        engine = self.app.runner.engine if self.app is not None and self.app.runner is not None else None
        mouse = getattr(engine, "mouse", None)
        dev = getattr(mouse, "pad_dev", None)
        error = getattr(mouse, "pad_error", None)
        self.view.show_state(self.view.bound, dev.held if dev is not None else ())
        text = (tr("The virtual controller is connected (games see an Xbox controller).") if dev is not None
                else tr("No virtual controller: %s") % error if error
                else tr("The virtual controller is made when a bound part is first used, or the head moves a stick."))
        if self.state.text() != text:
            self.state.setText(text)
