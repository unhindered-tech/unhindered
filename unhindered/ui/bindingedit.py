"""One binding, all its settings: what triggers it (a gesture with how many times in a row and how long it is held;
more gestures added with "and" (at the same time) and "then" (the next step), as a flat list of rows: steps of
gestures, never steps inside steps; its own "same gesture if back within" time), what it does (action, keys, repeat,
hold still) and in which modes. Opened from the Bindings page (Add, or Edit on a row)."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..keynames import from_event
from ..bindings import (HOLD_MIN_S, KEY, MAX_COUNT, MODES, NAME_MAX, TRIGGERS,
                        binding, describe, held_of, holdable, is_trigger, key_codes, key_trigger, with_hold)
from ..combos import join as join_steps, parse as parse_combo
from ..gesturenames import repeat_of
from ..i18n import tr
from . import theme
from .widgets import KeyEdit, Switch

DETECT_S = 10.0         # Detect gives up after this
HOLDS = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0)      # the hold times to pick from (another one read from a file stays)
GAPS = (0.0, 0.08, 0.12, 0.2, 0.3, 0.5, 0.8)            # "same gesture if back within" (0 = the profile's)
MODE_NAMES = {"screen": "Desktop", "joystick": "Games", "direct": "Mouse-like", "gestures": "Gestures only"}


def _countable(base):
    """Repeats Record may take: not the hand shapes' (recognition flicker makes false ones: 49-131 a minute on the
    sample video, so Record would grab one before your gesture)."""
    from ..gesturenames import HAND
    return base not in HAND and not (base.startswith(("Left_", "Right_")) and base.split("_", 1)[1] in HAND)


def singles():
    """The gestures a trigger can be built from: every trigger that is one gesture once (no count, no combination),
    then the recorded voice commands."""
    from ..voice import SAY, command_names
    return [t for t in TRIGGERS if repeat_of(t)[1] == 1] + [SAY + n for n in command_names()]


AND, THEN = "and", "then"


def split(trigger):
    """A trigger -> its rows: [(link, gesture, count, hold seconds)]; link "" for the first, else "and" (at the same
    time as the row before) or "then" (a new step)."""
    steps = parse_combo(trigger)
    if steps is None:
        base, hold = held_of(trigger)
        return [("", *repeat_of(base), hold)]
    rows = []
    for i, step in enumerate(steps):
        for j, (g, hold) in enumerate(step):
            rows.append(("" if not rows else THEN if j == 0 else AND, *repeat_of(g), hold))
    return rows


def join(rows):
    """The inverse of split(): rows -> the trigger name."""
    named = [("%s_x%d" % (g, n) if n > 1 else g, hold) for _, g, n, hold in rows]
    if len(rows) == 1:
        return with_hold(*named[0])
    steps = []
    for (link, *_), item in zip(rows, named):
        if not steps or link == THEN:
            steps.append([])
        steps[-1].append(item)
    return join_steps(steps)


def gesture_box(items, current):
    """A searchable gesture list; the entry KEY stands for "a key or switch" (the key is set in its own field)."""
    from .bindingspage import searchable_combo
    return searchable_combo([(t, tr("A key or switch…") if t == KEY else describe(t)) for t in items], current)


# the gesture dialog's categories (shown translated); a gesture in none of them shows under "Other"
TRIGGER_CATEGORY_NAMES = ("Face", "Head & mouth", "Hands", "Left hand", "Right hand", "Voice commands",
                          "Keys & switches", "Printed markers", "Other")
TRIGGER_HELP = {"Face": "Expressions: eyebrows, smile, kiss, winks, the mouth to one side",
                "Head & mouth": "Opening the mouth, tilting or nodding the head, holding still (dwell)",
                "Hands": "Hand shapes, with either hand", "Left hand": "Hand shapes with your left hand only",
                "Right hand": "Hand shapes with your right hand only",
                "Voice commands": "Sounds and words you recorded or typed on the Voice page",
                "Keys & switches": "A key, a pedal, a switch or a headset button",
                "Printed markers": "One of the 10 printed markers held up to the camera: the way its top points, "
                                   "tilted sideways, one edge nearer the camera, or turned a step like a dial (make "
                                   "the sheet on the Printed markers page)", "Other": ""}


def _marker_pick(on):
    """The printed-marker trigger Record takes from what is on now: a step turned (a dial), else an edge nearer the
    camera, else a tilt, else a turned way, else the marker itself (upright); the lowest number when several are held
    up. None without one."""
    from ..bindings import MARKER
    names = [n for n in on if n in MARKER]
    if not names:
        return None
    k = min(int(n.split("_")[1]) for n in names)
    mine = [n[len("Marker_%d" % k):].lstrip("_") for n in names if n.split("_")[1] == str(k)]
    dial = sorted(m for m in mine if m.startswith("Turn_"))
    near = sorted(m for m in mine if m.endswith("_Near"))
    tilt = sorted(m for m in mine if m.startswith("Tilt_"))
    turned = [m for m in mine if m in ("Left", "Down", "Right")]
    pick = (dial or near or tilt or turned or [""])[0]
    return "Marker_%d" % k + ("_" + pick if pick else "")


def trigger_categories(values):
    """[(category, [gesture, ...])] for the gesture dialog, in TRIGGER_CATEGORY_NAMES order."""
    from ..bindings import HEAD, MARKER
    from ..gesturenames import FACE, GESTURES, HAND_EXTRA
    from ..voice import SAY

    def kind(v):
        if v == KEY:
            return "Keys & switches"
        if v.startswith(SAY):
            return "Voice commands"
        if v in FACE:
            return "Face"
        if v in HEAD:
            return "Head & mouth"
        if v in MARKER:
            return "Printed markers"
        if v in GESTURES + HAND_EXTRA:
            return "Hands"
        for side in ("Left", "Right"):
            if v.startswith(side + "_") and v.split("_", 1)[1] in GESTURES + HAND_EXTRA:
                return side + " hand"
        return "Other"
    out = {n: [] for n in TRIGGER_CATEGORY_NAMES}
    for v in values:
        out[kind(v)].append(v)
    return [(n, vals) for n, vals in out.items() if vals]


def pick_trigger(parent, values, current, purpose="When should this binding act?", key=""):
    """The gesture dialog (categories, then gestures). -> the one picked, or None. key: how the "a key or switch"
    entry is shown now."""
    from .actionpick import ActionDialog
    items = [(t, tr("A key or switch…") if t == KEY else describe(t)) for t in values]
    d = ActionDialog(parent, items, current, tr(purpose), trigger_categories([v for v, _ in items]), TRIGGER_HELP,
                     {"intro": tr("Pick a category on the left, then the gesture, sound or key on the right."),
                      "search": tr("Search gestures…"), "column": tr("Gesture"), "ok": tr("Choose")})
    return d.value() if d.exec() else None


def pick_any_trigger(parent, values, current, purpose):
    """The gesture dialog with "a key or switch" too: picking that asks for the key (typed, recorded or from the list).
    -> the trigger ("Key:f13" for a key), "" to clear it, or None (cancelled)."""
    from PySide6.QtWidgets import QDialogButtonBox
    from ..bindings import key_trigger
    from .widgets import KeyEdit
    got = pick_trigger(parent, [KEY] + [v for v in values if v != KEY], current if current else None, purpose)
    if got != KEY:
        return got
    d = QDialog(parent)
    d.setWindowTitle(tr("A key or switch…"))
    lay = QVBoxLayout(d)
    keys = KeyEdit(current[len(KEY):].replace(" ", "+") if str(current or "").startswith(KEY) else "")
    lay.addWidget(keys)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)
    if not d.exec():
        return None
    try:
        return key_trigger(keys.edit.text().strip().lower()) or None
    except ValueError:
        return None


class ValueBox(QComboBox):
    """A short list of values to pick from (no typing): value() / setValue() like a spin box; a value not in the list
    (from a file) is added so it is kept."""

    def __init__(self, values, text):
        super().__init__()
        self._text = text
        for v in values:
            self.addItem(text(v), v)

    def value(self):
        return self.currentData()

    def setValue(self, v):
        i = self.findData(v)
        if i < 0:
            self.addItem(self._text(v), v)
            i = self.count() - 1
        self.setCurrentIndex(i)


def hold_text(s):
    return tr("not held") if not s else tr("held %g s") % s


def count_text(n):
    return tr("once") if n == 1 else tr("%d times") % n


class StepRow(QWidget):
    """One gesture of the trigger: how it links to the row before (and / then), the gesture (or a key), how many
    times in a row, held how long, remove."""

    def __init__(self, editor, items, link, gesture, count, hold):
        super().__init__()
        self.editor = editor
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        key = ""
        if key_codes(gesture):                  # a key trigger: "a key or switch" with the key in its own field
            gesture, key = KEY, gesture[len(KEY):].replace(" ", "+")
        if gesture and gesture != KEY and gesture not in items:
            items = items + [gesture]           # (a gesture no longer in the lists: keep it choosable)
        if link:
            self.link = QComboBox()
            self.link.addItem(tr("and"), AND)
            self.link.addItem(tr("then"), THEN)
            self.link.setCurrentIndex(self.link.findData(link))
            self.link.setToolTip(tr("and: at the same time as the row above; then: after it (a new step)"))
            self.link.currentIndexChanged.connect(lambda _: editor._changed())
        else:
            self.link = QLabel(tr("When you"))
        self.link.setFixedWidth(82)
        h.addWidget(self.link)
        self.gesture = gesture_box([KEY] + items, gesture)      # (the list behind the button: the dialog picks in it)
        self.gesture.hide()
        h.addWidget(self.gesture)
        self.pick = QPushButton()               # the chosen gesture; a click opens the gesture dialog
        self.pick.setToolTip(tr("choose the gesture, sound or key"))
        self.pick.clicked.connect(self.open_dialog)
        self.pick.setMinimumWidth(200)
        self.pick.setStyleSheet("text-align: left; padding-left: 10px;")
        h.addWidget(self.pick, 1)
        self.gesture.currentIndexChanged.connect(lambda _: self._show_pick())
        self._n = 1
        self._show_pick()
        self.key = KeyEdit(key)
        self.key.switches = editor._switch_presses      # (its Record also takes a switch device's button)
        self.key.setToolTip(tr("type it (f13, ctrl+alt+k) or press Record, then the key, pedal or switch"))
        h.addWidget(self.key, 1)
        self.count = QSpinBox()                 # (any number: raising the eyebrows 26 times can be a letter)
        self.count.setRange(1, MAX_COUNT)
        self.count.setSpecialValueText(tr("once"))
        self.count.setSuffix(tr(" times"))
        self.count.setMinimumWidth(110)
        self.count.setValue(int(count))
        self.count.setToolTip(tr("how many times in a row (1 to %d)") % MAX_COUNT)
        h.addWidget(self.count)
        self.hold = ValueBox(HOLDS, hold_text)
        self.hold.setValue(round(float(hold), 2))
        self.hold.setToolTip(tr("on without a break for this long (not held = at once)"))
        h.addWidget(self.hold)
        self.remove = QToolButton()
        self.remove.setText("✕")
        self.remove.setToolTip(tr("remove this gesture"))
        self.remove.clicked.connect(lambda: editor._remove_row(self))
        h.addWidget(self.remove)
        self.gesture.currentIndexChanged.connect(lambda _: editor._changed())
        self.count.valueChanged.connect(lambda _: editor._changed())
        self.hold.currentIndexChanged.connect(lambda _: editor._changed())
        self.key.edit.textChanged.connect(lambda _: editor._changed())

    def _show_pick(self):
        self.pick.setText(self.gesture.currentText() + "  ▾")
        self.pick.setAccessibleName(tr("Gesture %d") % self._n + ": " + self.gesture.currentText())

    def open_dialog(self):
        """The gesture dialog (categories, then gestures): the one picked becomes this row's gesture."""
        got = pick_trigger(self, [self.gesture.itemData(i) for i in range(self.gesture.count())],
                           self.gesture.currentData())
        if got is not None:
            self.gesture.setCurrentIndex(max(self.gesture.findData(got), 0))
            if got == KEY:
                self.key.edit.setFocus()

    def name(self, n):
        """Screen readers: each control named with its row number."""
        self._n = n
        self._show_pick()
        for w, text in ((self.gesture, tr("Gesture %d")), (self.count, tr("Gesture %d: times in a row")),
                        (self.hold, tr("Gesture %d: held")), (self.remove, tr("Remove gesture %d")),
                        (self.link, tr("Gesture %d: and / then"))):
            w.setAccessibleName(text % n)

    def link_value(self):
        return self.link.currentData() if isinstance(self.link, QComboBox) else ""

    def is_key(self):
        return self.gesture.currentData() == KEY

    def gesture_value(self):
        """The gesture's name; for "a key or switch" the key trigger ("" while no valid key is set)."""
        g = self.gesture.currentData() or ""
        if g == KEY:
            try:
                return key_trigger(self.key.edit.text().strip().lower())
            except ValueError:
                return ""
        return g

    def value(self):
        hold = self.hold.value()
        return (self.link_value(), self.gesture_value(), self.count.value(), hold if hold >= HOLD_MIN_S else 0.0)

    def update_view(self, only, held_voice=()):
        """Only what can be used for this gesture: a dwell is not counted; a nod, shake or dwell (moments) and a
        voice command not marked "can be held" are not held for a time."""
        g = self.gesture_value()
        self.key.setVisible(self.is_key())
        self.count.setVisible(g != "Dwell")
        if g == "Dwell":
            self.count.setValue(1)
        can_hold = holdable(g) and (not g.startswith("Say:") or g[4:] in held_voice)
        self.hold.setVisible(can_hold)
        if not can_hold:
            self.hold.setValue(0.0)
        self.remove.setVisible(not only)


class BindingEditor(QDialog):
    def __init__(self, parent, b, cfg, runner=None, new=False):
        super().__init__(parent)
        self.setWindowTitle(tr("New binding") if new else tr("Edit binding"))
        self.setMinimumWidth(720)
        self.cfg, self.runner, self.removed = cfg, runner, False
        self.b = dict(b)
        self.items = singles()
        lay = QVBoxLayout(self)

        top = QFormLayout()
        self.name = QLineEdit(b.get("name", ""))
        self.name.setMaxLength(NAME_MAX)
        self.name.setPlaceholderText(tr("optional, e.g. Stop tracking"))
        self.name.setAccessibleName(tr("Name"))
        self.name.textChanged.connect(lambda _: self._changed())
        top.addRow(tr("Name"), self.name)
        lay.addLayout(top)

        when = QGroupBox(tr("When you…"))
        f = QFormLayout(when)
        self.rows_box = QWidget()
        self.rows_lay = QVBoxLayout(self.rows_box)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows = []
        f.addRow(self.rows_box)
        adds = QWidget()
        ah = QHBoxLayout(adds)
        ah.setContentsMargins(0, 0, 0, 0)
        self.add_and = QPushButton(tr("+ and…"))
        self.add_and.setToolTip(tr("another gesture at the same time"))
        self.add_and.clicked.connect(lambda: self._add_row(AND))
        self.add_then = QPushButton(tr("+ then…"))
        self.add_then.setToolTip(tr("a next step: gestures after these"))
        self.add_then.clicked.connect(lambda: self._add_row(THEN))
        self.detect = QPushButton(tr("Record"))
        from .widgets import recording
        recording(self.detect)
        self.detect.setToolTip(tr("press, then do the gesture (twice quickly for twice): it is filled in on the last "
                                  "row"))
        self.detect.clicked.connect(self._detect)
        for w in (self.add_and, self.add_then):
            ah.addWidget(w)
        ah.addStretch(1)
        ah.addWidget(self.detect)
        f.addRow(adds)
        self.form = f
        self.gap = ValueBox(GAPS, lambda v: tr("the profile's (Face & mouth page)") if not v else tr("%g s") % v)
        self.gap.setValue(round(float(b.get("gap", 0.0)), 2))
        self.gap.setToolTip(tr("when counting (twice, 3 times …): letting go for a moment shorter than this is "
                               "not counted as one more, so a shaky gesture is not counted twice"))
        f.addRow(tr("Ignore let-gos shorter than"), self.gap)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(44)               # (two lines: a long combination wraps)
        f.addRow("", self.summary)
        lay.addWidget(when)
        self._building = True
        for link, g, n, hold in split(b["trigger"]):
            self._add_row(link, g, n, hold)
        self._building = False

        does = QGroupBox(tr("Does"))
        g = QFormLayout(does)
        from .actionpick import ActionPicker
        # what happens: the same picker as a pad cell's and a macro step's (ui/actionpick.py)
        self.picker = ActionPicker(g, cfg, b["action"], b.get("keys", ""), b.get("repeat", 0),
                                   purpose="What should this binding do?")
        self.repeat = self.picker.repeat
        self.hold_still = QCheckBox(tr("the pointer holds still while it forms"))
        self.hold_still.setToolTip(tr("the pointer holds still while the gesture forms (a click lands where you "
                                      "pointed)"))
        self.hold_still.setChecked(bool(b.get("hold_still")))
        g.addRow(tr("Hold still"), self.hold_still)
        lay.addWidget(does)

        where = QGroupBox(tr("In modes"))
        wh = QHBoxLayout(where)
        self.modes = {}
        for m in MODES:
            c = QCheckBox(tr(MODE_NAMES[m]))
            c.setChecked(m in b["modes"])
            self.modes[m] = c
            wh.addWidget(c)
        self.enabled = Switch(tr("On"))
        self.enabled.setChecked(bool(b.get("enabled", True)))
        wh.addStretch(1)
        wh.addWidget(self.enabled)
        lay.addWidget(where)

        buttons = QHBoxLayout()
        if not new:
            remove = QPushButton(tr("Remove"))
            remove.setObjectName("danger")
            remove.clicked.connect(self._remove)
            buttons.addWidget(remove)
        buttons.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton(tr("Add") if new else tr("Save"))
        self.ok.setObjectName("primary")
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        lay.addLayout(buttons)

        self.picker.changed.connect(self._changed)
        # while this window is open no key trigger is taken from other programs, so Record can see the key
        self._engine = getattr(runner, "engine", None) if runner is not None else None
        if self._engine is not None:
            self._engine.keys_paused = True
        self.detecting = None
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._detect_tick)
        self._changed()

    # -- the rows -----------------------------------------------------------------------------------------------
    def _add_row(self, link, gesture=None, count=1, hold=0.0):
        """A row for one more gesture: "and" (at the same time as the row before) or "then" (a next step); by
        default the gesture of the row before."""
        if gesture is None:
            gesture = self.rows[-1].gesture.currentData() if self.rows else "Brows_Up"
        row = StepRow(self, self.items, link if self.rows else "", gesture, count, hold)
        self.rows.append(row)
        self.rows_lay.addWidget(row)
        if not self._building:
            self._changed()
            row.gesture.setFocus()

    def _remove_row(self, row):
        if len(self.rows) <= 1:
            return
        i = self.rows.index(row)
        self.rows.pop(i)
        row.setParent(None)
        row.deleteLater()
        if i == 0:                              # the next row becomes the first: "When you"
            first = self.rows[0]
            link, g, n, hold = first.value()
            self.rows[0] = StepRow(self, self.items, "", first.gesture.currentData(), n, hold)
            self.rows[0].key.edit.setText(first.key.edit.text())
            self.rows_lay.replaceWidget(first, self.rows[0])
            first.setParent(None)
            first.deleteLater()
        self._changed()

    # the first row's parts (one gesture: most bindings)
    gesture = property(lambda self: self.rows[0].gesture)
    count = property(lambda self: self.rows[0].count)
    hold = property(lambda self: self.rows[0].hold)
    key = property(lambda self: self.rows[0].key)

    def first(self):
        return self.rows[0].gesture_value()

    def trigger(self):
        return join([r.value() for r in self.rows])

    keys = property(lambda self: self.picker.keys)          # the keys / which field

    def keys_value(self):
        return self.picker.keys_value()

    def _changed(self):
        if getattr(self, "_building", False) or not hasattr(self, "ok"):
            return
        from ..voice import held_names
        held_voice = held_names()
        for n, r in enumerate(self.rows, 1):
            r.update_view(len(self.rows) == 1, held_voice)
            r.name(n)
            r.layout().setContentsMargins(0, 10 if r.link_value() == THEN else 0, 0, 0)   # (steps stand apart)
        keys = [r for r in self.rows if r.is_key()]
        # (only for counting: a gesture done twice, 3 times ... in a row)
        self.form.setRowVisible(self.gap, any(r.count.value() > 1 for r in self.rows))
        t = self.trigger()
        ok = is_trigger(t)
        note = ""
        codes = [key_codes(r.gesture_value()) for r in keys]
        if keys and not all(codes):
            ok, why = False, tr("Set the key: type it, or press Record and then the key, pedal or switch.")
        else:
            why = tr("This combination cannot be used (not every gesture can be counted or combined: pick another).")
        if ok and codes:
            from ..keynames import MODIFIERS
            note = (tr("Modifier keys are only read: they still reach the other programs.")
                    if all(set(c) <= MODIFIERS for c in codes) else
                    tr("While tracking is on, other programs do not get this key."))
        self.ok.setEnabled(ok)
        self.ok.setAccessibleDescription("" if ok else why)
        if not ok and why != getattr(self, "_why_said", None):     # (a screen reader hears why OK went grey, once
            from .badge import announce                             # per reason)
            announce(self, why)
        self._why_said = None if ok else why
        self.summary.setText(("<b>%s</b>" % describe(t) + ("<br>%s" % note if note else "")) if ok else
                             '<span style="color:%s">%s</span>' % (theme.BAD, why))
        self.summary.setTextFormat(Qt.RichText)

    def result_binding(self):
        """The binding as set here."""
        return binding(self.trigger(), self.picker.action(), self.keys_value(),
                       [m for m, c in self.modes.items() if c.isChecked()], self.hold_still.isChecked(),
                       self.enabled.isChecked(), self.picker.repeat_value(), self.gap.value(), self.name.text().strip())

    def _remove(self):
        self.removed = True
        self.accept()

    # -- Detect: do the gesture, it is filled in ------------------------------------------------------------------
    def _now_on(self):
        snap = self.runner.snapshot if self.runner is not None else None
        if snap is None:
            return set(), ()
        # the gesture tracker's (expressions, hands) and the engine's own: head tilts, open mouth, nod, shake, voice
        # commands and keys are worked out after it (Record missed a head tilt)
        live = snap.live or {}
        return set(snap.active) | set(snap.seen or ()) | set(live.get("triggers", ())), tuple(self.runner.events_log)

    def _detect(self):
        on, log = self._now_on()
        if self.runner is None or self.runner.snapshot is None:
            self.summary.setText(tr("Start the camera first (Start, at the top of the window)."))
            return
        self.detecting = {"before": on, "log": log, "t0": time.monotonic(), "found": None, "keys": [], "down": set()}
        self.detect.setText(tr("do it now…"))
        self.grabKeyboard()                     # (a key or pedal pressed now is recorded too: keyPressEvent)
        self._timer.start()

    def _detect_tick(self):
        d = self.detecting
        if d is None:
            return
        now = time.monotonic()
        on, log = self._now_on()
        # face repeats only: hand ones fire by themselves from recognition flicker (49-131 false ones a minute on
        # the sample video), so Detect would grab one before your gesture
        new_repeats = [n for t, n in log if (t, n) not in d["log"] and t >= d["t0"] and _countable(repeat_of(n)[0])]
        new_repeats += sorted(n for n in on - d["before"] if repeat_of(n)[1] > 1 and _countable(repeat_of(n)[0]))
        pressed = self._switch_presses(d["t0"])
        if pressed and d["found"] is None:      # a switch or pedal read from its own device (never reaches this window)
            from ..bindings import key_trigger
            from ..keynames import text
            try:
                d["found"], d["found_t"] = key_trigger(text([pressed[0]])), now - 1.0
            except ValueError:                  # (a key without a name: said, not guessed)
                self.summary.setText(tr("That button sends key %d, which has no name here yet.") % pressed[0])
        marked = _marker_pick(on)
        if marked is not None and not new_repeats and not (d["found"] or "").startswith(KEY):
            # a printed marker held up is meant (a face does something all the time): it wins, also when it was in
            # view before Record; the most specific form (tilted, turned, or just shown), once it holds for 1 s
            if d["found"] != marked:
                d["found"], d["found_t"] = marked, now
        elif new_repeats:                       # twice (or more) quickly: that one
            d["found"] = new_repeats[-1]
        elif d["found"] is None:
            fresh = sorted(on - d["before"])
            if fresh:
                d["found"], d["found_t"] = fresh[0], now
        if d["found"] is not None and (new_repeats or now - d.get("found_t", now) >= 1.0) or now - d["t0"] > DETECT_S:
            self._timer.stop()
            self.releaseKeyboard()
            self.detect.setText(tr("Record"))
            found, self.detecting = d["found"], None
            if found:
                gesture, count = repeat_of(found)
                row = self.rows[-1]
                if key_codes(gesture):          # a key or pedal: "a key or switch" with the key in its field
                    row.gesture.setCurrentIndex(row.gesture.findData(KEY))
                    row.key.edit.setText(gesture[len(KEY):].replace(" ", "+"))
                    row.count.setValue(count)
                else:
                    i = row.gesture.findData(gesture)
                    if i < 0:                   # (not in the list, e.g. a voice command recorded meanwhile: added)
                        row.gesture.addItem(describe(gesture), gesture)
                        i = row.gesture.count() - 1
                    row.gesture.setCurrentIndex(i)
                    row.count.setValue(count)
            self._changed()

    def _switch_presses(self, t):
        """Key codes pressed since t on the switches and pedals read from their own device (General page)."""
        engine = getattr(self.runner, "engine", None) if self.runner is not None else None
        keys = getattr(engine, "keys", None)
        out = []
        readers = getattr(keys, "switches", None)
        for sw in readers if isinstance(readers, (list, tuple)) else ():
            if hasattr(sw, "pressed_since"):
                out += sw.pressed_since(t)
        return out

    def keyPressEvent(self, e):
        """While recording: a key, a combination or a pedal (a pedal is a keyboard to the computer) is the gesture.
        (Key triggers are paused while this window is open, so the key arrives here.) Esc stops recording."""
        d = self.detecting
        if d is None or e.isAutoRepeat():
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Escape:
            d["t0"] -= DETECT_S                 # (ends at the next tick, nothing found)
            d["found"] = None
            return
        code = from_event(e)
        if code > 0 and code not in d["keys"]:
            d["keys"].append(code)
        d["down"].add(code)

    def keyReleaseEvent(self, e):
        d = self.detecting
        if d is None or e.isAutoRepeat() or not d["keys"]:
            return super().keyReleaseEvent(e)
        d["down"].discard(from_event(e))
        if not d["down"]:                       # all let go: that combination
            from ..keynames import text as keys_text
            try:
                d["found"], d["found_t"] = key_trigger(keys_text(d["keys"])), time.monotonic() - 2.0
            except ValueError:
                d["keys"] = []
            self._detect_tick()

    def done(self, r):
        self._timer.stop()
        if self.detecting is not None:
            self.releaseKeyboard()
        if self._engine is not None:
            self._engine.keys_paused = False
        super().done(r)
