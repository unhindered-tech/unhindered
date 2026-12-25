"""Bindings page: what you do (trigger) -> what happens (action), any combination, per mode."""
import html

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QVBoxLayout, QWidget)

from ..bindings import (CHOICE_ACTIONS, FAMILIES, IN_LANGUAGE, MODES, TEXT_ACTIONS, TRIGGERS, action_name, binding, describe,
                        family_of, title)
from . import theme
from .actionpick import has_act
from .choices import LANGUAGE_NAMES, SPEECH_LANGUAGES, az, shown
from ..i18n import tr
from .widgets import FlowLayout, Page, Switch, matches, named, search_field, sure

from ..bindings import KEY_ACTIONS  # noqa: E402  (hold / press / toggle keys)
TEXT_HINTS = {"type_text": "the text to type", "say_phrase": "the words to say aloud",
              "run_command": "a command line, e.g. xdg-open ~/Documents",
              "run_command@windows": "a command line, e.g. notepad, or a folder or web address to open"}
EMPTY_LIST = "Nothing yet: add one below."
MODE_NAMES = {"screen": "Desktop", "joystick": "Games", "direct": "Mouse-like", "gestures": "Gestures only"}
SHORT_MODE = {"screen": "Desk", "joystick": "Games", "direct": "Mouse", "gestures": "Gestures"}


def searchable_combo(items, current):
    """A dropdown you can type in: the list filters to the entries containing what you type, so long
    trigger/action lists stay usable. items: [(value, text)]. Typing something that is not
    an entry falls back to the chosen one."""
    from PySide6.QtWidgets import QCompleter
    c = QComboBox()
    c.setEditable(True)
    c.setInsertPolicy(QComboBox.NoInsert)
    c.setMaxVisibleItems(20)
    for value, text in items:
        c.addItem(text, value)
    comp = c.completer()
    comp.setFilterMode(Qt.MatchContains)
    comp.setCaseSensitivity(Qt.CaseInsensitive)
    comp.setCompletionMode(QCompleter.PopupCompletion)
    c.setCurrentIndex(max(c.findData(current), 0))
    c.lineEdit().setPlaceholderText(tr("type to search…"))
    c.lineEdit().setCursorPosition(0)          # show the start of the name, not its end
    c.setMinimumWidth(200)
    c.currentIndexChanged.connect(lambda _: c.lineEdit().setCursorPosition(0))

    def done():
        i = c.findText(c.currentText(), Qt.MatchFixedString)
        if i < 0:                               # not an entry: back to what was chosen
            c.setEditText(c.itemText(c.currentIndex()))
        elif i != c.currentIndex():
            c.setCurrentIndex(i)
    c.lineEdit().editingFinished.connect(done)
    return c


def new_binding(parent, store, template, record=True):
    """The window for a new binding, filled in with what this place is about (template); record: it listens for the
    gesture, word or key at once. -> the binding added, or None."""
    from .bindingedit import BindingEditor
    d = BindingEditor(parent, template, store.cfg, getattr(parent.window(), "runner", None), True)
    if record:
        QTimer.singleShot(0, d._detect)
    if d.exec() != QDialog.Accepted:
        return None
    b = d.result_binding()
    store.set("bindings", [dict(x) for x in store.get("bindings")] + [b])
    return b


def add_button(store, template, record=True):
    """The one button with which bindings are added, the same everywhere."""
    b = named(QPushButton(tr("Add a binding")), "%s: %s" % (tr("Add a binding"), action_name(template["action"])))
    b.setToolTip(tr("do a gesture, say a word or press a key, and choose what it does"))
    b.clicked.connect(lambda: new_binding(b, store, dict(template, modes=list(template["modes"])), record))
    return b


def binding_rows(card, store, keep, template, record=True, empty=None):
    """What a card shows of the bindings: the ones it is about (each with on/off, Edit and remove), and the button to
    add one. -> (the list, the button)"""
    rows = card.wide(BindingList(store, keep, empty or EMPTY_LIST))
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    add = add_button(store, template, record)
    h.addWidget(add)
    h.addStretch(1)
    card.wide(box)
    return rows, add


def copy_help():
    return tr("a new binding that starts out the same: change what differs")


def copy_binding(parent, store, i):
    """The edit window with a copy of binding i; OK adds it right after that one. -> whether it was added."""
    from .bindingedit import BindingEditor
    rows = [dict(b) for b in store.get("bindings")]
    d = BindingEditor(parent, dict(rows[i], modes=list(rows[i]["modes"])), store.cfg,
                      getattr(parent.window(), "runner", None), True)
    if d.exec() != QDialog.Accepted:
        return False
    rows.insert(i + 1, d.result_binding())
    store.set("bindings", rows)
    return True


def ask_remove(parent, b):
    """Whether this binding may go (asked: a removed binding does not come back)."""
    return sure(parent, tr("Remove this binding?\n\n%s  →  %s") % (title(b), action_name(b["action"])))


def _padded(widget, h=8, v=4):
    """A control in a table cell with room around it (the cells' controls touched the grid lines)."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(h, v, h, v)
    lay.addWidget(widget)
    return box


class _CutButton(QPushButton):
    """A button whose words end in "…" when there is no room for them all (a plain button cut letters off
    mid-word: "Linkermuisknc"); the whole words in its tooltip. text() gives the whole words."""
    PAD = 22                                    # (px for the button's own padding and border)

    def __init__(self, text):
        super().__init__(text)
        self.whole = text
        self.setToolTip(text)

    def text(self):
        return self.whole

    def setText(self, text):
        self.whole = text
        self.setToolTip(text)
        self._fit()

    def _fit(self):
        QPushButton.setText(self, self.fontMetrics().elidedText(self.whole, Qt.ElideRight,
                                                                max(self.width() - self.PAD, 10)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


def cell_button(text, name):
    """A button in a table cell: its words from the left, ending in "…" when there is no room (screen readers and
    the tooltip get it all). The Do and Act cells of the bindings and of a macro's steps."""
    b = named(_CutButton(text), "%s: %s" % (name, text))
    b.setStyleSheet("text-align: left;")
    b.setMinimumWidth(40)
    return b


def do_text(b):
    """What a Do cell shows: the action ("Left mouse button", "Read aloud ...")."""
    fam, _ = family_of(b["action"])
    return tr(FAMILIES[fam][0]) if fam else action_name(b["action"]).split(" (")[0]


def act_text(b, cfg):
    """What an Act cell shows: how and with what (the keys, the pad / mode / profile / macro, the text); "–" when the
    action has nothing to set."""
    from ..keynames import nice
    from .actionpick import WAY_SHORT
    a, k = b["action"], b.get("keys", "")
    fam, way = family_of(a)
    what = ""
    if a in CHOICE_ACTIONS:
        what = dict(_choices(a, cfg)).get(k, k) or "–"
    elif a in KEY_ACTIONS:
        what = nice(k) if k else tr("no keys yet")
    elif a in TEXT_ACTIONS:
        what = k or "–"
    return " · ".join(x for x in (what, tr(WAY_SHORT[way]) if way else "") if x) or "–"


class BindingsPage(Page):
    COLS = ("On", "When you…", "Do", "Act")     # then a narrow column per mode, then the buttons
    TOOLS = 4 + len(MODES)                      # the column with Edit, Copy and remove
    SORTS = (("do", "what they do"), ("when", "what you do"), ("", "the order you added them"))
    wants_gestures = True                       # for the lights and Detect

    def __init__(self, store):
        super().__init__("Bindings", "What you do → what happens. Any combination: several things can do the "
                                     "same action, one thing can do several. Each binding works in the modes ticked. "
                                     "'Hold still': the pointer pauses while it forms, so a click lands where you "
                                     "pointed. Try gestures on the Test page first.")
        self.store = store
        bar = QWidget()
        h = FlowLayout(bar)                     # (wraps with big text or long words)
        h.setContentsMargins(0, 0, 0, 0)
        add = QPushButton(tr("Add a binding"))
        add.setObjectName("primary")
        add.clicked.connect(self._new)
        h.addWidget(add)
        h.addWidget(QLabel(tr("Sorted by")))
        self.sort_box = named(QComboBox(), tr("Sorted by"))
        for v, text in self.SORTS:
            self.sort_box.addItem(tr(text), v)
        self.sort_box.setCurrentIndex(max(self.sort_box.findData(store.get("bindings_sort")), 0))
        self.sort_box.currentIndexChanged.connect(lambda _: (store.set("bindings_sort", self.sort_box.currentData()),
                                                             self._sort()))
        h.addWidget(self.sort_box)
        self.search = ""
        self.search_box = search_field(self._filter, "Search bindings…")
        h.addWidget(self.search_box)
        self.widget_(bar)
        self.table = QTableWidget(0, self.TOOLS + 1)
        self.table.setHorizontalHeaderLabels([tr(c) for c in self.COLS] + [tr(SHORT_MODE[m]) for m in MODES] + [""])
        for i, m in enumerate(MODES):
            self.table.horizontalHeaderItem(4 + i).setToolTip(tr("works in the mode %s") % tr(MODE_NAMES[m]))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.table.horizontalHeader()
        # widths: the trigger, do and act share the room the switch, modes and buttons leave
        for i, mode in enumerate([QHeaderView.Fixed] + [QHeaderView.Stretch] * 3
                                 + [QHeaderView.ResizeToContents] * (len(MODES) + 1)):
            hh.setSectionResizeMode(i, mode)
        self.table.setColumnWidth(0, 84)
        hh.setMinimumSectionSize(40)
        self.table.setMinimumHeight(300)
        from PySide6.QtWidgets import QScrollArea
        self.warn = QLabel("")
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: %s" % theme.WARN)
        self.warn.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.warn_box = QScrollArea()          # at most ~4 lines: the table keeps its room
        self.warn_box.setWidgetResizable(True)
        self.warn_box.setWidget(self.warn)
        self.warn_box.setMaximumHeight(84)
        self.warn_box.setFrameShape(QScrollArea.NoFrame)
        self.widget_(self.warn_box)
        self.widget_(self.table)
        # the table takes all the room the window has
        self.box.takeAt(self.box.count() - 1)  # the page's closing stretch
        self.box.setStretchFactor(self.table, 1)
        self.lights = []
        self._editing = False
        store.changed.connect(lambda k: self.rebuild() if k in ("bindings", "macros", "*") and not self._editing else None)
        self.rebuild()

    # bindings live in store.cfg["bindings"]; every edit writes the whole list back
    def _commit(self):
        self._editing = True
        self.store.set("bindings", [dict(b) for b in self.rows])
        self._editing = False

    def _add(self, b):
        self.rows.append(dict(b, modes=list(b["modes"])))
        self._commit()
        self.rebuild()

    def _warnings(self):
        """Overlapping triggers that do different things (bindings.overlaps), per mode."""
        from ..bindings import overlaps
        lines = []
        for m in MODES:
            for w in overlaps(self.store.get("bindings"), m):
                lines.append("⚠ %s: %s" % (tr(MODE_NAMES[m]), w))
        merged = []
        for line in lines:                      # the same overlap in several modes: one line
            text = line.split(": ", 1)[1]
            if text not in [x[1] for x in merged]:
                merged.append(([line.split(": ", 1)[0][2:]], text))
            else:
                modes = next(x for x in merged if x[1] == text)[0]
                if line.split(": ", 1)[0][2:] not in modes:
                    modes.append(line.split(": ", 1)[0][2:])
        out = ["⚠ %s (%s)" % (text, ", ".join(modes)) for modes, text in merged]
        from ..abilities import enabled
        from ..bindings import uses_face
        off = [b for b in self.store.get("bindings") if b.get("enabled", True) and uses_face(b["trigger"])]
        if off and not enabled(self.store.cfg, "face"):
            out.insert(0, "⚠ " + tr("Face expressions are switched off (Features page): %d bindings with a face "
                                    "expression do nothing.") % len(off))
        self.warn.setText("\n".join(out))
        self.warn_box.setVisible(bool(out))

    def showEvent(self, e):
        """Voice commands recorded meanwhile (Voice page) appear in the trigger lists."""
        super().showEvent(e)
        self._warnings()                        # (the Features page may have changed meanwhile)
        from ..voice import command_names
        if getattr(self, "voice_names", None) is not None and command_names() != self.voice_names:
            self.rebuild()

    def show_row(self, r):
        """Bring one binding (a new one) into view with the keyboard on its Edit button. Without it the keyboard went to
        the first binding of the table, and that is the one a screen reader named."""
        self.search_box.clear()                       # (a search could hide it)
        cell = self.table.cellWidget(r, self.TOOLS)
        if cell is not None:
            edit = cell.findChildren(QPushButton)[0]
            self.ensureWidgetVisible(edit)
            edit.setFocus(Qt.OtherFocusReason)

    def _filter(self, text):
        """Show only the bindings whose name, gesture, action or keys match the search (every word)."""
        self.search = text
        for r, b in enumerate(getattr(self, "rows", [])):
            self.table.setRowHidden(r, bool(text) and not matches(
                text, b.get("name", ""), describe(b["trigger"]), b["trigger"], action_name(b["action"]), b["keys"],
                do_text(b), act_text(b, self.store.cfg)))

    def rebuild(self):
        self._warnings()
        self.rows = [dict(b, modes=list(b["modes"])) for b in self.store.get("bindings")]
        from ..voice import command_names
        self.voice_names = command_names()     # (to notice new voice commands: showEvent)
        t = self.table
        for r in range(t.rowCount()):           # the old rows' controls go now (deleteLater only acts later: a
            for c in range(t.columnCount()):    # removed macro was still listed in them meanwhile)
                w = t.cellWidget(r, c)
                if w is not None:
                    w.hide()
                    t.removeCellWidget(r, c)
        t.setRowCount(len(self.rows))
        self.lights = []
        for r, b in enumerate(self.rows):
            light = QLabel("●")
            light.setAlignment(Qt.AlignCenter)
            light.setStyleSheet("color: %s" % theme.FAINT)
            what = title(b)                     # (screen readers: each control named with its binding)
            on = named(Switch(), tr("%s: on") % what)
            on.setChecked(b.get("enabled", True))
            on.setToolTip(tr("on/off: off keeps the binding but it does nothing"))
            on.toggled.connect(lambda v, r=r: self._set(r, "enabled", v))
            cell = QWidget()
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(10, 4, 8, 4)
            ch.addWidget(on)
            ch.addWidget(light)
            t.setCellWidget(r, 0, cell)
            self.lights.append((light, b["trigger"]))
            extras = [tr("repeat every %d ms") % b["repeat"] if b.get("repeat") else "",
                      tr("holds still") if b.get("hold_still") else "",
                      tr("own gap %.2f s") % b["gap"] if b.get("gap") else ""]
            extras = ", ".join(x for x in extras if x)
            shown = (("<b>%s</b>  " % html.escape(title(b)) + '<span style="color:%s">%s</span>'
                      % (theme.DIM, html.escape(describe(b["trigger"])))) if b.get("name") else
                     html.escape(describe(b["trigger"])))
            trig = QLabel(shown + ('  <span style="color:%s">(%s)</span>' % (theme.DIM, extras) if extras else ""))
            trig.setTextFormat(Qt.RichText)
            trig.setWordWrap(True)
            trig.setToolTip(describe(b["trigger"]))
            trig.setContentsMargins(6, 0, 6, 0)
            t.setCellWidget(r, 1, trig)
            do = cell_button(do_text(b), tr("%s: do") % what)
            do.setToolTip("%s (%s)" % (do.text(), tr("choose another action")))
            do.clicked.connect(lambda _=False, r=r: self._pick_do(r))
            t.setCellWidget(r, 2, _padded(do))
            act = cell_button(act_text(b, self.store.cfg), tr("%s: act") % what)
            act.setToolTip("%s (%s)" % (act.text(), tr("held, pressed or toggled; which keys, pad, text …")))
            act.setEnabled(has_act(b["action"]))      # (nothing to set for e.g. Recenter)
            act.clicked.connect(lambda _=False, r=r: self._pick_act(r))
            t.setCellWidget(r, 3, _padded(act))
            ticks = []
            for i, m in enumerate(MODES):
                c = named(QCheckBox(), "%s: %s" % (what, tr(MODE_NAMES[m])))
                c.setToolTip(tr("works in the mode %s") % tr(MODE_NAMES[m]))
                c.setChecked(m in b["modes"])
                c.toggled.connect(lambda on, r=r, m=m: self._mode(r, m, on))
                box = QWidget()
                mh = QHBoxLayout(box)
                mh.setContentsMargins(4, 4, 4, 4)
                mh.addWidget(c, 0, Qt.AlignCenter)
                t.setCellWidget(r, 4 + i, box)
                ticks.append(c)
            tools = QWidget()
            th = QHBoxLayout(tools)
            th.setContentsMargins(10, 4, 10, 4)
            th.setSpacing(8)
            edit = named(QPushButton(tr("Edit")), tr("Edit: %s") % what)
            edit.setToolTip(tr("everything about this binding: how many times, combined, held, repeat, hold still"))
            edit.clicked.connect(lambda _=False, r=r: self._edit(r))
            copy = named(QPushButton(tr("Copy")), tr("Copy: %s") % what)
            copy.setToolTip(copy_help())
            copy.clicked.connect(lambda _=False, r=r: self._copy(r))
            rm = named(QPushButton("✕"), tr("Remove: %s") % what)
            rm.setObjectName("danger")
            rm.setToolTip(tr("remove this binding"))
            rm.clicked.connect(lambda _=False, r=r: self._remove(r))
            th.addWidget(edit)
            th.addWidget(copy)
            th.addWidget(rm)
            t.setCellWidget(r, self.TOOLS, tools)
            t.setRowHeight(r, 48)
            # Tab: on/off, Edit, Copy and remove per row (about 10 stops a row was too many to get through); do, act and
            # modes are changed with the mouse here, or in the edit window (Edit) with the keyboard
            inline = [do, act, *ticks]
            for w_ in inline:
                w_.setFocusPolicy(Qt.ClickFocus)
        self._filter(self.search)               # (rows made again: the search still applies)
        self._sort()

    def _sort(self):
        """The rows shown A to Z by what they do or what you do (or as added). Only their places on the screen move:
        the bindings themselves keep their order."""
        by, cfg = self.store.get("bindings_sort"), self.store.cfg
        order = list(range(len(self.rows)))
        if by:
            keys = [(az(do_text(b)), az(act_text(b, cfg))) for b in self.rows], [az(title(b)) for b in self.rows]
            first, then = keys if by == "do" else keys[::-1]
            order.sort(key=lambda r: (first[r], then[r]))
        head = self.table.verticalHeader()
        for place, r in enumerate(order):
            if head.visualIndex(r) != place:
                head.moveSection(head.visualIndex(r), place)

    def _editor(self, b, new):
        from .bindingedit import BindingEditor
        window = self.window()
        d = BindingEditor(self, b, self.store.cfg, getattr(window, "runner", None), new)
        return d, d.exec() == QDialog.Accepted

    def _new(self):
        d, ok = self._editor(binding("Mouth_Open", "left_click", modes=MODES), True)
        if ok:
            self._add(d.result_binding())
            self.show_row(len(self.rows) - 1)

    def _copy(self, r):
        """The edit window with a copy of this binding; OK adds it, right after the original."""
        if r >= len(self.rows):
            return
        if copy_binding(self, self.store, r):
            self.show_row(r + 1)

    def _edit(self, r):
        if r >= len(self.rows):
            return
        d, ok = self._editor(self.rows[r], False)
        if not ok or r >= len(self.rows):
            return
        if d.removed:
            self._remove(r)
            return
        self.rows[r] = dict(d.result_binding())
        self._commit()
        self.rebuild()

    @staticmethod
    def triggers(current=None, names=None):
        """All triggers to choose from: the fixed ones, then your voice commands (voice.py) as 'Say "..."'.
        names: the voice command names, when already read."""
        from ..voice import SAY, command_names
        said = [SAY + n for n in (command_names() if names is None else names)]
        from ..combos import is_combo
        extra = [current] if current and (current.startswith(SAY) or is_combo(current)) and current not in said else []
        return list(TRIGGERS) + said + extra

    def _pick_do(self, r):
        """The Do cell: the action dialog. An action that needs keys, a pad, a text ... asks for that next."""
        from .actionpick import pick_do
        if r >= len(self.rows):
            return
        b = self.rows[r]
        got = pick_do(self, self.store.cfg, b["action"], b.get("keys", ""), b.get("repeat", 0),
                      "What should this binding do?")
        if got is not None and r < len(self.rows):
            self._put(r, dict(b, action=got[0], keys=got[1], repeat=got[2]))

    def _pick_act(self, r):
        if r >= len(self.rows):
            return
        row = self._ask_act(self.rows[r])
        if row is not None:
            self._put(r, row)

    def _ask_act(self, row):
        """The Act dialog for this binding. -> the binding with what was set, or None."""
        from .actionpick import pick_act
        got = pick_act(self, self.store.cfg, row["action"], row.get("keys", ""), row.get("repeat", 0))
        return dict(row, action=got[0], keys=got[1], repeat=got[2]) if got is not None else None

    def _put(self, r, row):
        if r < len(self.rows) and row != self.rows[r]:
            self.rows[r] = row
            self._commit()
            self.rebuild()

    def _set(self, r, key, value):
        if r < len(self.rows) and self.rows[r].get(key) != value:
            self.rows[r][key] = value
            if key == "trigger":                # the light follows the new trigger
                self.lights[r] = (self.lights[r][0], value)
            self._commit()
            self._warnings()

    def _mode(self, r, m, on):
        if r >= len(self.rows):                 # (a row of a table rebuilt meanwhile: another profile)
            return
        modes = [x for x in MODES if (x in self.rows[r]["modes"] or (on and x == m)) and not (not on and x == m)]
        self._set(r, "modes", modes)

    def _remove(self, r):
        if r >= len(self.rows) or not ask_remove(self, self.rows[r]):
            return
        del self.rows[r]
        self._commit()
        self.rebuild()

    def show_live(self, triggers, events_log=()):
        """Light the bindings whose trigger is on now."""
        for light, trig in self.lights:
            on = trig in triggers
            if light.property("on") != on:
                light.setProperty("on", on)
                light.setStyleSheet("color: %s" % (theme.OK if on else theme.FAINT))


class _ClickLabel(QLabel):
    """A switch's words beside it (wrapping); a click on them flips the switch too (a bigger target to point at)."""

    def __init__(self, text, switch):
        super().__init__(text)
        self.switch = switch
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)
        self.setMinimumWidth(120)

    def mousePressEvent(self, e):
        self.switch.toggle()


class BindingList(QWidget):
    """The bindings one feature uses (touchpad, magnifier, dwell), each with an on/off switch and a
    remove button: the same bindings as on the Bindings page, shown where the feature is, so
    features such as dwell click can be configured and switched off on their own page."""

    def __init__(self, store, keep, empty=EMPTY_LIST):
        super().__init__()
        self.store, self.keep, self.empty = store, keep, empty
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(4)
        store.changed.connect(lambda k: self.rebuild() if k in ("bindings", "macros", "*") else None)
        self.rebuild()

    def rebuild(self):
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.hide()                        # gone now (deleteLater only acts in the next event loop turn)
                w.deleteLater()
        rows = [(i, b) for i, b in enumerate(self.store.get("bindings")) if self.keep(b)]
        if not rows:
            self.box.addWidget(QLabel(tr(self.empty)))
        for i, b in rows:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            what = tr("%s  →  %s%s") % (title(b), action_name(b["action"]),
                                        "  " + b["keys"] if b["action"] in KEY_ACTIONS else
                                        "  (%s)" % (b["keys"] or tr("Normal")) if b["action"] == "move_pointer" else
                                        "  (%s)" % tr({"horizontal": "left / right", "both": "both ways"}.get(
                                            b["keys"], "up / down")) if b["action"] == "scroll" else "")
            on = Switch("")                     # (its words in a label beside it that wraps: a long one in the
            on.setAccessibleName(what)          # switch's own text made pages scroll sideways with big letters)
            on.setChecked(b.get("enabled", True))
            on.toggled.connect(lambda v, i=i: self._set(i, v))
            modes = ", ".join(tr(MODE_NAMES[m]) for m in b["modes"]) or tr("no mode ticked")
            text = _ClickLabel("%s<br><span style='color:%s'>%s</span>" % (html.escape(what), theme.FAINT,
                                                                          html.escape(modes)), on)
            rm = named(QPushButton("✕"), tr("Remove: %s") % title(b))
            rm.setObjectName("danger")
            rm.setToolTip(tr("remove this binding"))
            rm.clicked.connect(lambda _=False, i=i: self._remove(i))
            edit = named(QPushButton(tr("Edit")), tr("Edit: %s") % title(b))
            edit.setToolTip(tr("everything about this binding: how many times, combined, held, repeat, hold still"))
            edit.clicked.connect(lambda _=False, i=i: self._edit(i))
            copy = named(QPushButton(tr("Copy")), tr("Copy: %s") % title(b))
            copy.setToolTip(copy_help())
            copy.clicked.connect(lambda _=False, i=i: copy_binding(self, self.store, i))
            h.addWidget(on, 0, Qt.AlignTop)
            h.addWidget(text, 1)
            h.addWidget(edit, 0, Qt.AlignTop)
            h.addWidget(copy, 0, Qt.AlignTop)
            h.addWidget(rm, 0, Qt.AlignTop)
            self.box.addWidget(row)

    def _edit(self, i):
        from .bindingedit import BindingEditor
        bl = [dict(b) for b in self.store.get("bindings")]
        d = BindingEditor(self, bl[i], self.store.cfg, getattr(self.window(), "runner", None), False)
        if d.exec() != QDialog.Accepted:
            return
        if d.removed:
            self._remove(i)
            return
        bl[i] = d.result_binding()
        self.store.set("bindings", bl)

    def _set(self, i, enabled):
        bl = [dict(b) for b in self.store.get("bindings")]
        bl[i]["enabled"] = enabled
        self.store.set("bindings", bl)

    def _remove(self, i):
        bl = [dict(b) for b in self.store.get("bindings")]
        if not ask_remove(self, bl[i]):
            return
        del bl[i]
        self.store.set("bindings", bl)


UNIT_NAMES = {"character": "character", "word": "word", "line": "line", "sentence": "sentence",
              "paragraph": "paragraph"}
EXPLORE_NAMES = {"next": "next thing in the window", "previous": "previous thing in the window",
                 "child": "into it: the first thing inside", "parent": "out of it: what it is in",
                 "first": "the window's first thing", "here": "back to where the keyboard is",
                 "read on": "read on from here (the page or window)",
                 "activate": "press, tick or open it", "focus": "give it the keyboard",
                 "pointer": "put the mouse pointer on it",
                 "next heading": "next heading", "previous heading": "previous heading", "next link": "next link",
                 "previous link": "previous link", "next field": "next form field",
                 "previous field": "previous form field", "next button": "next button",
                 "previous button": "previous button", "next list": "next list", "previous list": "previous list",
                 "next table": "next table", "previous table": "previous table",
                 "list heading": "list of headings", "list link": "list of links", "list field": "list of form fields",
                 "list button": "list of buttons", "list list": "list of lists", "list table": "list of tables",
                 "cell right": "table: cell to the right", "cell left": "table: cell to the left",
                 "cell below": "table: cell below", "cell above": "table: cell above"}
WAY_UNIT = {"this": "at the text cursor: %s", "next": "next: %s", "previous": "previous: %s"}   # (no article: Dutch has two)


def _choices(action, cfg=None):
    """[(value, shown)] for the keys cell of a choice action: pad names, modes, profiles or touchpads."""
    if action == "scroll":
        return [("", tr("scroll: up / down")), ("horizontal", tr("scroll: left / right")), ("both", tr("scroll: both ways"))]
    if action == "start_program":
        from ..launch import apps
        return [(i, n) for i, n, _ in apps()] or [("", tr("no programs found"))]
    if action == "screen_reader":
        from ..screenreader import available
        return [(c, tr(text)) for c, text in available()]
    if action == "read_from_cursor":            # from there to the end, in a language, or only what is at the cursor
        return [("", tr("from there on, the language guessed"))] + [
            (v, tr("from there on, in %s") % tr(n)) for v, n in LANGUAGE_NAMES] + [
            ("sentence", tr("only the sentence at the text cursor")), ("word", tr("only the word at the text cursor"))]
    if action == "explore":                    # (explore.WAYS)
        return [(w, tr(EXPLORE_NAMES[w])) for w in EXPLORE_NAMES]
    if action == "read_unit":                  # (sentences.UNITS; next / previous move the text cursor first)
        return [("%s %s" % (way, unit), tr(WAY_UNIT[way]) % tr(UNIT_NAMES[unit]))
                for unit in UNIT_NAMES for way in ("this", "next", "previous")]
    if action in IN_LANGUAGE:
        return shown(SPEECH_LANGUAGES)
    if action == "macro":
        from ..macros import load as load_macros
        return [(n, n) for n in sorted(load_macros(), key=az)] or [("", tr("no macros yet (Macros page)"))]
    if action in ("gamepad", "gamepad_tap", "gamepad_toggle"):
        from ..gamepad import PARTS, part_name
        return [(p, tr("controller: %s") % part_name(p)) for p in PARTS]
    if action == "pick_suggestion":
        return [(str(k), tr("suggestion %d") % k) for k in range(1, 6)] + [
            ("lit", tr("the lit suggestion (chosen with the head)"))]
    if action in ("read_screen", "copy_screen"):
        return [("", tr("the paragraph under the pointer")), ("sentence", tr("the sentence under the pointer")), ("word", tr("the word under the pointer")),
                ("region", tr("a part you pick")), ("screen", tr("the whole screen"))]
    if action == "move_pointer":
        from ..touchpads import NORMAL, load as load_touchpads
        return [("" if n == NORMAL else n, tr("camera mouse: %s") % tr(n) if n == NORMAL else tr("camera mouse: %s") % n)
                for n in (load_touchpads(cfg) if cfg is not None else {NORMAL: None})]
    if action == "pad":
        from ..pads import load as load_pads, offered
        return [(n, n) for n in sorted(offered(load_pads()), key=az)] or [("Keyboard", "Keyboard")]
    if action == "set_mode":
        from .headpage import MODE_CHOICES
        return [(v, tr(t).split(":")[0]) for v, t in MODE_CHOICES]
    from ..config import profiles
    return [(n, n) for n in sorted(profiles(), key=az)] or [("Default", "Default")]
