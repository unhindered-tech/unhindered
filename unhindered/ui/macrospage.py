"""Macros page: named lists of steps (any action a pad cell can do, or a wait), run by a binding or a pad cell
(macros.py). A macro's steps are a table like the Bindings page's: Do and Act, changed with the same dialogs; keys can
also be recorded by typing them."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..keynames import from_event
from .. import macros
from ..bindings import MODES, binding
from ..i18n import tr
from . import theme
from .bindingspage import _padded, act_text, cell_button, do_text, new_binding
from .actionpick import has_act
from .choices import az
from .widgets import Page, Switch, label, named, recording, sure

ROW_H = 48              # (as the Bindings page's rows)
TRY_S = 3               # a macro tried from the page starts after this long: time to go to the program it is for
RECORD_PAUSE_S = 0.3    # recording keys: a pause at least this long between them becomes a wait step
RECORD_IDLE_S = 6.0     # ... and recording stops by itself after this long without a key


def _row_buttons(*buttons):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(4, 2, 4, 2)
    h.setSpacing(4)
    for b in buttons:
        h.addWidget(b)
    return w


def wait_dialog(parent, seconds=0.5):
    d = QDialog(parent)
    d.setWindowTitle(tr("Wait"))
    form = QFormLayout(d)
    box = QDoubleSpinBox()
    box.setRange(macros.MIN_WAIT_S, macros.MAX_WAIT_S)
    box.setDecimals(2)
    box.setSingleStep(0.1)
    box.setSuffix(" s")
    box.setValue(seconds)
    box.setAccessibleName(tr("Wait"))
    form.addRow(tr("Wait"), box)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    form.addRow(bb)
    d.box = box
    return macros.wait(box.value()) if d.exec() == QDialog.Accepted else None


class MacroEditor(QDialog):
    """One macro: its name and its steps (add an action, a wait, or record keys by typing them; move, edit, remove)."""

    def __init__(self, parent, cfg, macro, taken=()):
        super().__init__(parent)
        self.setWindowTitle(tr("Macro"))
        self.setMinimumWidth(820)
        self.cfg, self.taken = cfg, set(taken)
        self.steps = [dict(s) for s in macro["steps"]]
        lay = QVBoxLayout(self)
        top = QFormLayout()
        self.name = QLineEdit(macro["name"])
        self.name.setMaxLength(macros.NAME_MAX)
        self.name.setAccessibleName(tr("Name"))
        self.name.textChanged.connect(lambda _: self._check())
        top.addRow(tr("Name"), self.name)
        lay.addLayout(top)
        self.times = QSpinBox()                 # how often the steps are done
        self.times.setRange(0, macros.MAX_TIMES)
        self.times.setSpecialValueText(tr("until you stop it"))
        self.times.setSuffix(" ×")
        self.times.setValue(int(macro.get("times", 1)))
        self.times.setAccessibleName(tr("All steps"))
        self.times.setToolTip(tr("how often all steps are done, one round after another. 0 = until you stop it: with the "
                                 "gesture that started it, or by switching tracking off"))
        top.addRow(tr("All steps"), self.times)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", tr("Do"), tr("Act"), ""])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.table.horizontalHeader()
        for col, mode in enumerate((QHeaderView.ResizeToContents, QHeaderView.Stretch, QHeaderView.Stretch,
                                    QHeaderView.ResizeToContents)):
            hh.setSectionResizeMode(col, mode)
        self.table.setMinimumHeight(300)
        self.table.setAccessibleName(tr("Steps"))
        lay.addWidget(self.table, 1)
        adds = QHBoxLayout()
        self.add_step = QPushButton(tr("Add a step"))
        self.add_step.setObjectName("primary")
        self.add_step.setToolTip(tr("an action, or a wait"))
        self.add_step.clicked.connect(self._add_step)
        self.record = recording(QPushButton(tr("Record keys")))
        self.record.setToolTip(tr("type the keys (and combinations) the macro should press; pauses become waits. "
                                  "Stops by itself after a few seconds without a key, or click Stop"))
        self.record.clicked.connect(self._record)
        for b in (self.add_step, self.record):
            adds.addWidget(b)
        adds.addStretch(1)
        lay.addLayout(adds)
        self.note = label("", "faint", wrap=True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = bb.button(QDialogButtonBox.Ok)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.recording = None                   # while recording keys: dict(down, mods, last)
        self._idle = QTimer(self, interval=250)
        self._idle.timeout.connect(self._idle_tick)
        self._fill()

    def result(self):
        return {"name": self.name.text().strip(), "steps": self.steps, "times": self.times.value()}

    def _check(self):
        name = self.name.text().strip()
        why = "" if name else tr("Give it a name.")
        if name in self.taken:
            why = tr("There is already a macro with this name.")
        if not why and not self.steps:
            why = tr("No steps yet: add one, or record keys.")
        self.ok.setEnabled(bool(name) and name not in self.taken)
        if self.recording is None:
            self.note.setText(why)

    def _fill(self):
        t = self.table
        for r in range(t.rowCount()):           # (old row widgets go at once)
            for c in range(1, t.columnCount()):
                w = t.cellWidget(r, c)
                if w is not None:
                    w.hide()
                    t.removeCellWidget(r, c)
        t.setRowCount(len(self.steps))
        for r, s in enumerate(self.steps):
            nr = QLabel(str(r + 1))
            nr.setContentsMargins(10, 0, 10, 0)
            t.setCellWidget(r, 0, nr)
            wait = "wait" in s
            name = tr("Step %d") % (r + 1)
            do = cell_button(tr("Wait") if wait else do_text(s), "%s, %s" % (name, tr("Do")))
            do.setToolTip("%s (%s)" % (do.text(), tr("choose another action")))
            do.clicked.connect(lambda _=False, r=r: self._pick_do(r))
            t.setCellWidget(r, 1, _padded(do))
            act = cell_button("%g s" % s["wait"] if wait else act_text(s, self.cfg), "%s, %s" % (name, tr("Act")))
            act.setToolTip(act.text())
            act.setEnabled(wait or has_act(s["action"]))
            act.clicked.connect(lambda _=False, r=r: self._pick_act(r))
            t.setCellWidget(r, 2, _padded(act))
            up = named(QPushButton("↑"), tr("Step %d: move up") % (r + 1))
            up.setEnabled(r > 0)
            up.clicked.connect(lambda _=False, r=r: self._move(r, -1))
            down = named(QPushButton("↓"), tr("Step %d: move down") % (r + 1))
            down.setEnabled(r < len(self.steps) - 1)
            down.clicked.connect(lambda _=False, r=r: self._move(r, 1))
            copy = named(QPushButton(tr("Copy")), tr("Step %d: copy") % (r + 1))
            copy.setToolTip(tr("the same step once more, below this one"))
            copy.clicked.connect(lambda _=False, r=r: self._copy(r))
            remove = named(QPushButton("✕"), tr("Step %d: remove") % (r + 1))
            remove.setObjectName("danger")
            remove.clicked.connect(lambda _=False, r=r: self._remove(r))
            t.setCellWidget(r, 3, _row_buttons(up, down, copy, remove))
            t.setRowHeight(r, ROW_H)
        self._check()

    def _add(self, step):
        if step is not None and len(self.steps) < macros.MAX_STEPS:
            self.steps.append(step)
            self._fill()

    def _ask(self, step, purpose):
        """The action dialog (a wait is in it too), then what the action needs. -> a step, or None."""
        from .actionpick import pick_do
        extra = [("Waiting", [("wait", tr("Wait (a pause before the next step)"))])]
        got = pick_do(self, self.cfg, step.get("action", ""), step.get("keys", ""), 0, purpose, extra, moment=True)
        if got is None:
            return None
        if got[0] == "wait":
            return wait_dialog(self)
        return macros.clean_step(macros.step(got[0], got[1]))

    def _add_step(self):
        self._add(self._ask({}, "Add a step to the macro"))

    def _put(self, r, step):
        if step is not None and r < len(self.steps):
            self.steps[r] = step
            self._fill()

    def _pick_do(self, r):
        s = self.steps[r]
        self._put(r, self._ask({"action": "wait"} if "wait" in s else s, "What should this step do?"))

    def _pick_act(self, r):
        from .actionpick import pick_act
        s = self.steps[r]
        if "wait" in s:
            self._put(r, wait_dialog(self, s["wait"]))
            return
        got = pick_act(self, self.cfg, s["action"], s.get("keys", ""), moment=True)
        if got is not None:
            self._put(r, macros.clean_step(macros.step(got[0], got[1])))

    def _copy(self, r):
        if len(self.steps) < macros.MAX_STEPS:
            self.steps.insert(r + 1, dict(self.steps[r]))
            self._fill()

    def _move(self, r, by):
        j = r + by
        if 0 <= j < len(self.steps):
            self.steps[r], self.steps[j] = self.steps[j], self.steps[r]
            self._fill()

    def _remove(self, r):
        del self.steps[r]
        self._fill()

    # -- recording keys -----------------------------------------------------------------------------------------
    def _record(self):
        if self.recording is not None:
            return self._stop()
        self.recording = dict(down=set(), last=time.monotonic(), start=len(self.steps))
        self.record.setText(tr("Stop"))
        self.note.setText(tr("Recording: type the keys now (Esc too is recorded). Pauses become waits. It stops after "
                             "%d seconds without a key, or with Stop.") % RECORD_IDLE_S)
        self.grabKeyboard()
        self._idle.start()

    def _stop(self):
        if self.recording is None:
            return
        self.recording = None
        self.releaseKeyboard()
        self._idle.stop()
        self.record.setText(tr("Record keys"))
        recording(self.record)
        self._fill()

    def _idle_tick(self):
        if self.recording is not None and time.monotonic() - self.recording["last"] > RECORD_IDLE_S:
            self._stop()

    def key_code(self, code, down, now=None):
        """A key from the keyboard while recording (Linux key code): a key pressed with the modifiers held then is one
        step ("ctrl+c"); a pause before it of RECORD_PAUSE_S or more is a wait."""
        rec = self.recording
        if rec is None or code <= 0:
            return
        now = time.monotonic() if now is None else now
        from ..keynames import MODIFIERS, text
        if not down:
            rec["down"].discard(code)
            return
        if code in rec["down"]:
            return                              # (held: the keyboard's own repeat)
        rec["down"].add(code)
        if code in MODIFIERS:
            return
        gap = now - rec["last"]
        rec["last"] = now
        if gap >= RECORD_PAUSE_S and len(self.steps) > rec["start"]:
            self.steps.append(macros.wait(round(min(gap, macros.MAX_WAIT_S), 1)))
        codes = [c for c in rec["down"] if c in MODIFIERS] + [code]
        try:
            keys = text(codes)
        except (KeyError, ValueError):
            return
        if len(self.steps) < macros.MAX_STEPS:
            self.steps.append(macros.step("press_keys", keys))
        self._fill()
        self.note.setText(tr("Recording: type the keys now (Esc too is recorded). Pauses become waits. It stops after "
                             "%d seconds without a key, or with Stop.") % RECORD_IDLE_S)

    def keyPressEvent(self, e):
        if self.recording is None:
            return super().keyPressEvent(e)
        if not e.isAutoRepeat():
            self.key_code(from_event(e), True)

    def keyReleaseEvent(self, e):
        if self.recording is None:
            return super().keyReleaseEvent(e)
        if not e.isAutoRepeat():
            self.key_code(from_event(e), False)

    def done(self, r):
        self._stop()
        super().done(r)


class MacrosPage(Page):
    COLS = ("On", "Macro", "Steps", "Run by", "")

    def __init__(self, store, app=None):
        super().__init__("Macros", "A macro does several things in a row: keys, text, clicks, a controller button, "
                                   "waits, reading aloud, another macro … Run it with a binding or from a pad cell; "
                                   "doing that again while it runs stops it. Things that are held (a mouse button, "
                                   "keys) are pressed once in a macro: use their toggle to keep them down.")
        self.store, self.app = store, app
        c = self.card("Your macros")
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        new = QPushButton(tr("Add a macro"))
        new.setObjectName("primary")
        new.clicked.connect(self._new)
        h.addWidget(new)
        h.addStretch(1)
        c.wide(bar)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(x) for x in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        hh = self.table.horizontalHeader()
        for col, mode in enumerate((QHeaderView.ResizeToContents, QHeaderView.ResizeToContents, QHeaderView.Stretch,
                                    QHeaderView.ResizeToContents, QHeaderView.ResizeToContents)):
            hh.setSectionResizeMode(col, mode)
        c.wide(self.table)
        self.empty = c.wide(label(tr("No macros yet."), "faint"))
        store.changed.connect(lambda k: self.refresh() if k in ("bindings", "*") else None)
        self.refresh()

    def _macros(self):
        return macros.load()

    def _runners(self, name):
        """Where a macro is run from: bindings (their names) and pads."""
        from ..bindings import title
        out = [title(b) for b in self.store.get("bindings") if b["action"] == "macro" and b["keys"] == name]
        from .. import pads
        for pad in pads.load().values():
            if any(any(t == "do:macro:" + name for t in pads.tiers(o)) for cell in pad["cells"] for o in cell["options"]):
                out.append(tr("pad %s") % pad["name"])
        return out

    def refresh(self):
        ms = self._macros()
        t = self.table
        for r in range(t.rowCount()):
            for col in (0, 4):
                w = t.cellWidget(r, col)
                if w is not None:
                    w.hide()
        t.setRowCount(len(ms))
        self.switches = {}
        for r, (name, m) in enumerate(sorted(ms.items(), key=lambda x: az(x[0]))):
            mine = [b for b in self.store.get("bindings") if b["action"] == "macro" and b["keys"] == name]
            on = named(Switch(), tr("%s: its bindings on") % name)
            on.setChecked(any(b.get("enabled", True) for b in mine))
            on.setEnabled(bool(mine))
            on.setToolTip(tr("its bindings on or off (a pad cell that runs it still does)") if mine else
                          tr("no binding runs it yet: Add a binding first"))
            on.toggled.connect(lambda v, n=name: self._switch(n, v))
            t.setCellWidget(r, 0, _row_buttons(on))
            self.switches[name] = on
            t.setItem(r, 1, QTableWidgetItem(name))
            steps = QTableWidgetItem(macros.summary(m))
            steps.setToolTip("\n".join(macros.step_text(s) for s in m["steps"]))
            t.setItem(r, 2, steps)
            runs = self._runners(name)
            t.setItem(r, 3, QTableWidgetItem(", ".join(runs) if runs else tr("nothing yet")))
            bind = named(QPushButton(tr("Add a binding")), tr("%s: run it with a gesture") % name)
            bind.clicked.connect(lambda _=False, n=name: self._bind(n))
            try_ = named(QPushButton(tr("Try")), tr("%s: try it") % name)
            try_.setToolTip(tr("runs it after %d seconds: go to the program it is for") % TRY_S)
            try_.setEnabled(bool(m["steps"]))
            try_.clicked.connect(lambda _=False, n=name: self._try(n))
            copy = named(QPushButton(tr("Copy")), tr("%s: copy") % name)
            copy.setToolTip(tr("a new macro with the same steps"))
            copy.clicked.connect(lambda _=False, n=name: self._copy(n))
            edit = named(QPushButton(tr("Edit")), tr("%s: edit") % name)
            edit.clicked.connect(lambda _=False, n=name: self._edit(n))
            remove = named(QPushButton("✕"), tr("%s: remove") % name)
            remove.setObjectName("danger")
            remove.clicked.connect(lambda _=False, n=name: self._remove(n))
            t.setCellWidget(r, 4, _row_buttons(bind, try_, edit, copy, remove))
            t.setRowHeight(r, ROW_H)
        t.setFixedHeight(t.horizontalHeader().height() + ROW_H * len(ms) + 4)
        t.setVisible(bool(ms))
        self.empty.setVisible(not ms)

    def _switch(self, name, on):
        """The macro's bindings on or off (kept: off = they do nothing until switched on again)."""
        bs = [dict(b, enabled=bool(on)) if b["action"] == "macro" and b["keys"] == name else b
              for b in self.store.get("bindings")]
        if bs != self.store.get("bindings"):
            self.store.set("bindings", bs)

    def _editor(self, macro, taken):
        d = MacroEditor(self, self.store.cfg, macro, taken)
        return d, d.exec() == QDialog.Accepted

    def _new(self):
        ms = self._macros()
        n = 1
        while tr("Macro %d") % n in ms:
            n += 1
        d, ok = self._editor({"name": tr("Macro %d") % n, "steps": []}, set(ms))
        if ok:
            m = macros.clean(d.result())
            if m is not None:
                ms[m["name"]] = m
                macros.save(ms)
                self.store.changed.emit("macros")   # (the Bindings page shows the macros' names)
                self.refresh()

    def _copy(self, name):
        ms = self._macros()
        if name not in ms:
            return
        new = macros.copy_name(name, ms)
        ms[new] = dict(ms[name], name=new)
        macros.save(ms)
        self.store.changed.emit("macros")
        self.refresh()

    def _try(self, name):
        """Run it once from here, a few seconds later (its keys go to the program in front by then)."""
        note = getattr(self.app, "note", lambda *a: None)
        engine = lambda: getattr(getattr(self.app, "runner", None), "engine", None)     # noqa: E731
        if engine() is None or not engine().on:
            note(tr("Switch tracking on first: macros run while it is on"), theme.WARN)
            return
        note(tr("%s runs in %d seconds: go to the program it is for") % (name, TRY_S), theme.ACCENT)

        def go():
            if engine() is not None:
                engine().macro_ask = name
        QTimer.singleShot(int(TRY_S * 1000), go)

    def _edit(self, name):
        ms = self._macros()
        if name not in ms:
            return
        d, ok = self._editor(ms[name], set(ms) - {name})
        if not ok:
            return
        m = macros.clean(d.result())
        if m is None:
            return
        out = {(m["name"] if k == name else k): (m if k == name else v) for k, v in ms.items()}
        macros.save(out)
        self.store.changed.emit("macros")
        if m["name"] != name:                   # renamed: what runs it follows (bindings of every profile, pad cells)
            self._bindings(lambda bs: [dict(b, keys=m["name"]) if b["action"] == "macro" and b["keys"] == name
                                       else b for b in bs])
            from .. import pads
            old, new = "do:macro:" + name, "do:macro:" + m["name"]
            all_pads, changed = pads.load(), False
            for pad in all_pads.values():
                for cell in pad["cells"]:
                    for k, o in enumerate(cell["options"]):
                        got = [new if t == old else t for t in pads.tiers(o)]
                        if got != pads.tiers(o):
                            cell["options"][k] = got if len(got) > 1 else got[0]
                            changed = True
            if changed:
                pads.save(all_pads)
        self.refresh()

    def _bindings(self, fn):
        """Change the bindings of every profile (macros are shared by all of them): the one in use through the
        store, the others in their files."""
        from .. import config
        bs = fn(list(self.store.get("bindings")))
        if bs != self.store.get("bindings"):
            self.store.set("bindings", bs)
        config.change_bindings(fn, skip=self.store.get("profile"))

    def _remove(self, name):
        """The macro, and the bindings that ran it (in every profile: they would do nothing any more)."""
        if not sure(self, tr("Remove the macro \"%s\", and the bindings that run it?") % name):
            return
        ms = self._macros()
        ms.pop(name, None)
        macros.save(ms)
        self.store.changed.emit("macros")
        self._bindings(lambda bs: [b for b in bs if not (b["action"] == "macro" and b["keys"] == name)])
        self.refresh()

    def _bind(self, name):
        """A new binding that runs this macro (the binding editor, with Record started)."""
        new_binding(self, self.store, binding("Brows_Up_x2", "macro", name, modes=list(MODES)))
