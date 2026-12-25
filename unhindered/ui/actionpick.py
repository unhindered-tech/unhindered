"""The action picker shared by the binding editor, the pad cell editor and the macro editor: what happens, how
(for mouse buttons, keys and controller buttons: held, pressed or toggled), which keys / which one, and the repeat.

For a binding and a pad cell the gesture lasts, so all three ways are offered; for a macro step (a moment, moment=True)
there is nothing to hold: pressed once or toggled, and the actions that need a lasting gesture are left out
(actions.NOT_ONCE)."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit

from ..actions import AS_PRESS, NOT_ONCE
from ..bindings import ACTIONS, CHOICE_ACTIONS, FAMILIES, REPEATS, TEXT_ACTIONS, WAY_NAMES, WAYS, family_of
from ..i18n import tr
from .choices import az
from .widgets import KeyEdit

REPEAT_MS = (0, 50, 100, 150, 200, 300, 500, 1000)      # pressed again every ... while held (0 = once)
WAY_SHORT = {"hold": "held", "press": "pressed", "toggle": "toggled"}      # (in a list: beside the keys)
MOMENT_WAYS = {"press": "Pressed once", "toggle": "Toggled: first time down, next time up"}
FAM = "fam:"


# the action dialog's categories (in this order); an action not listed here shows under "Other"
CATEGORIES = (
    ("Mouse", ("move_pointer", FAM + "left", FAM + "right", FAM + "middle", "double_click", "scroll",
               "pause_pointer")),
    ("Keyboard & text", (FAM + "keys", "type_text", "dictate", "pick_suggestion", "word_suggestions")),
    ("Game controller", (FAM + "gamepad",)),
    ("Tracking & modes", ("tracking_toggle", "tracking_on", "tracking_off", "recenter", "set_mode", "set_profile")),
    ("Voice commands", ("voice_toggle", "voice_sleep", "voice_wake")),
    ("Reading aloud", ("read_aloud", "stop_reading", "spell_selection", "say_phrase", "read_from_cursor", "read_unit",
                       "explore", "hover_read", "read_screen", "copy_screen", "screen_reader")),
    ("Seeing", ("magnifier", "reading_ruler", "colour_filter", "eye_loupe", "face_check")),
    ("Pads, macros & programs", ("pad", "macro", "start_program", "run_command")),
)
CATEGORY_NAMES = ("Mouse", "Keyboard & text", "Game controller", "Tracking & modes", "Voice commands", "Reading aloud",
                  "Seeing", "Pads, macros & programs", "This pad", "Screen reader", "Waiting", "Other")     # (shown translated; the same as CATEGORIES)
PURPOSES = ("Choose an action", "What should this binding do?", "Add a step to the macro", "What should this step do?",
            "What should this cell option do?", "When should this binding act?",
            "Which gesture picks this option?")     # the dialog's header per use (shown translated)
CATEGORY_HELP = {"Mouse": "Clicks, moving the pointer, scrolling", "Keyboard & text": "Keys, typing, dictation",
                 "Game controller": "A virtual Xbox controller's buttons, sticks and triggers",
                 "Tracking & modes": "Tracking on/off, recenter, the mode, the profile",
                 "Voice commands": "Listening for your sounds and words on or off",
                 "Reading aloud": "Reading the selection, the screen or a phrase aloud",
                 "Seeing": "Magnifier, reading ruler, colour filter",
                 "Pads, macros & programs": "Keyboards and phrase pads, macros, starting programs", "Other": ""}


DIALOG_WORDS = {"intro": "Pick a category on the left, then the action on the right.", "search": "Search actions…",
                "column": "Action", "ok": "Add action",
                "how": "Then choose how: held while the gesture lasts, pressed once, or toggled."}    # the action dialog's own words (shown translated)


EXPERIMENTAL = ("face_check", "eye_loupe", "read_from_cursor", "read_unit", "explore", "hover_read", "colour_filter", "read_screen", "copy_screen")
# (offered only while the experimental features are shown)


def what_items(moment=False, experimental=True, keep=None):
    """[(value, shown)] for the "Does" list: each action once, a family (mouse button, keys, controller button) as one
    entry whose way is picked beside it. experimental=False leaves the experimental actions out (but not `keep`, the
    action already chosen)."""
    out, done = [], set()
    for a, (text, _) in ACTIONS.items():
        if moment and a in NOT_ONCE:
            continue
        if not experimental and a in EXPERIMENTAL and a != keep:
            continue
        fam, _ = family_of(a)
        if fam is not None:
            if fam not in done:
                done.add(fam)
                out.append((FAM + fam, tr(FAMILIES[fam][0])))
            continue
        out.append((a, tr(text)))
    return out


def has_act(action):
    """Whether an action has something to set (how, which keys, pad, text ...)."""
    return bool(family_of(action)[0]) or action in CHOICE_ACTIONS or action in TEXT_ACTIONS


def pick_action(parent, cfg, current, purpose="Choose an action", extra=(), moment=False):
    """The action dialog for a binding's or a pad cell's action. extra: more entries for this place, [(category,
    [(value, shown), ...])], first in the list. -> the action picked (a mouse button, keys or a controller button: in
    the way it had, else held; moment, a macro step: pressed), or None."""
    fam, way = family_of(current)
    items = [i for _, more in extra for i in more] + what_items(moment, bool(cfg.get("experimental")), current)
    d = ActionDialog(parent, items, FAM + fam if fam else current, tr(purpose),
                     [(name, [v for v, _ in more]) for name, more in extra] + list(CATEGORIES))
    if not d.exec() or d.value() is None:
        return None
    v = d.value()
    return FAMILIES[v[len(FAM):]][1][WAYS.index(way or ("press" if moment else "hold"))] if v.startswith(FAM) else v


def pick_act(parent, cfg, action, keys="", repeat=0, moment=False):
    """The Act dialog: how, which keys / pad / text, the repeat. -> (action, keys, repeat), or None."""
    d = ActDialog(parent, cfg, action, keys, repeat, moment)
    if d.exec() != QDialog.Accepted:
        return None
    return d.picker.action(), d.picker.keys_value(), d.picker.repeat_value()


def pick_do(parent, cfg, action, keys="", repeat=0, purpose="Choose an action", extra=(), moment=False):
    """What a binding or a pad cell does: the action dialog, then (when the action has something to set, except a
    mouse button, which works as it is) the Act dialog. -> (action, keys, repeat), or None (cancelled)."""
    new = pick_action(parent, cfg, action, purpose, extra, moment)
    if new is None or new == action:
        return None
    old_family, family = family_of(action)[0], family_of(new)[0]
    if family is None or family != old_family:      # (keys of another kind mean nothing here)
        from .bindingspage import _choices
        keys = _choices(new, cfg)[0][0] if new in CHOICE_ACTIONS else ""
    repeat = repeat if new in REPEATS else 0
    if has_act(new) and family not in ("left", "right", "middle"):
        return pick_act(parent, cfg, new, keys, repeat, moment)
    return new, keys, repeat


class ActDialog(QDialog):
    """How an action acts: held, pressed or toggled, which keys / pad / text, the repeat (the binding editor's own
    rows, for one action already chosen)."""

    def __init__(self, parent, cfg, action, keys="", repeat=0, moment=False):
        super().__init__(parent)
        from PySide6.QtWidgets import QDialogButtonBox, QFormLayout, QVBoxLayout
        from .widgets import label
        self.setWindowTitle(tr("Act"))
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        form = QFormLayout()
        self.picker = ActionPicker(form, cfg, action, keys, repeat, moment=moment)
        lay.addWidget(label(self.picker.what.currentText(), "title", wrap=True))
        lay.addLayout(form)
        form.setRowVisible(self.picker.what_row, False)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def uses_keys(action):
    return family_of(action)[0] in ("keys", "gamepad") or action in CHOICE_ACTIONS or action in TEXT_ACTIONS


class ActionPicker(QObject):
    """Rows added to a QFormLayout: Does, How, Keys / which, Repeat (repeat=None: no repeat row)."""
    changed = Signal()

    def __init__(self, form, cfg, action="left_click", keys="", repeat=0, moment=False, ask_repeat=True,
                 purpose="Choose an action"):
        super().__init__(form.parentWidget())
        self.form, self.cfg, self.moment, self.purpose = form, cfg, moment, purpose
        if moment:
            action = AS_PRESS.get(action, action)
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget
        row = QWidget()                         # the action chosen, and a button to the action dialog
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        self.chosen = QLabel()
        self.chosen.setStyleSheet("font-weight: 600;")
        self.chosen.setWordWrap(True)
        self.choose = QPushButton(tr("Choose…"))
        self.choose.setAccessibleName(tr("Choose the action"))
        self.choose.clicked.connect(self.open_dialog)
        rh.addWidget(self.chosen, 1)
        rh.addWidget(self.choose)
        self.what = QComboBox(row)              # (the list behind it: the dialog picks in it)
        self.what.setAccessibleName(tr("Action"))
        self.what.hide()
        for value, text in what_items(moment, bool(cfg.get("experimental")), action):
            self.what.addItem(text, value)
        form.addRow(tr("Action"), row)
        self.what_row = row
        self.what.currentIndexChanged.connect(lambda _: self.chosen.setText(self.what.currentText()))
        self.how = QComboBox()
        self.how.setAccessibleName(tr("How"))
        form.addRow(tr("How"), self.how)
        from PySide6.QtWidgets import QHBoxLayout, QWidget
        self.keys_holder = QWidget()
        self.keys_lay = QHBoxLayout(self.keys_holder)
        self.keys_lay.setContentsMargins(0, 0, 0, 0)
        form.addRow(tr("Act"), self.keys_holder)
        self.repeat = None
        if ask_repeat and not moment:
            from .bindingedit import ValueBox
            self.repeat = ValueBox(REPEAT_MS, lambda v: tr("once") if not v else tr("every %d ms (%g a second)")
                                   % (v, round(1000 / v, 1)))
            self.repeat.setValue(int(repeat or 0))
            self.repeat.setToolTip(tr("presses: again every this many ms while you hold the gesture (once = one "
                                      "press)"))
            form.addRow(tr("Repeat"), self.repeat)
        self.keys = None
        self.chosen.setText(self.what.currentText())
        self.say_lang = None                    # say_phrase: its language
        self._keys_action, self._start = None, (action, keys or "")
        self.set_action(action, keys)
        self.what.currentIndexChanged.connect(lambda _: self._what_changed())
        self.how.currentIndexChanged.connect(lambda _: self._update())

    def open_dialog(self):
        """The action dialog (categories, then actions): the one picked becomes this picker's action."""
        items = [(self.what.itemData(i), self.what.itemText(i)) for i in range(self.what.count())]
        d = ActionDialog(self.form.parentWidget(), items, self.what.currentData(), tr(self.purpose))
        if d.exec() and d.value() is not None:
            self.what.setCurrentIndex(max(self.what.findData(d.value()), 0))
            self.chosen.setText(self.what.currentText())

    # -- reading and setting ------------------------------------------------------------------------------------
    def action(self):
        v = self.what.currentData() or ""
        if not v.startswith(FAM):
            return v
        acts = FAMILIES[v[len(FAM):]][1]
        way = self.how.currentData() or ("press" if self.moment else "hold")
        return acts[WAYS.index(way)]

    def set_action(self, action, keys=None):
        """Show this action (and its keys, when given)."""
        fam, way = family_of(action)
        i = self.what.findData(FAM + fam if fam else action)
        self.what.blockSignals(True)
        self.what.setCurrentIndex(max(i, 0))
        self.what.blockSignals(False)
        self.chosen.setText(self.what.currentText())    # (signals were blocked: the shown name follows here)
        self._fill_how(way)
        if keys is not None:
            self._start = (self.action(), keys)
        self._update()

    def keys_value(self):
        w, action = self.keys, self.action()
        if w is None or not uses_keys(action):
            return ""
        if isinstance(w, QComboBox):
            return w.currentData() or ""
        if isinstance(w, QLineEdit):
            lang = self.say_lang.currentData() if action == "say_phrase" and self.say_lang is not None else ""
            return ("[%s] " % lang if lang and w.text().strip() else "") + w.text().strip()
        return w.edit.text().strip().lower()

    def repeat_value(self):
        return self.repeat.value() if self.repeat is not None and self.action() in REPEATS else 0

    # -- inside -------------------------------------------------------------------------------------------------
    def _fill_how(self, way=None):
        v = self.what.currentData() or ""
        self.how.blockSignals(True)
        self.how.clear()
        if v.startswith(FAM):
            names = MOMENT_WAYS if self.moment else WAY_NAMES
            for w in WAYS:
                if w in names:
                    self.how.addItem(tr(names[w]), w)
            self.how.setCurrentIndex(max(self.how.findData(way), 0))
        self.how.blockSignals(False)
        self.form.setRowVisible(self.how, v.startswith(FAM))

    def _what_changed(self):
        keep = self.how.currentData()
        self._fill_how(keep)
        self._update()

    def _update(self):
        action = self.action()
        family = family_of(action)[0]
        kind = family if family in ("keys", "gamepad") else action
        if kind != self._keys_action:           # another kind of keys field (another way of the same family keeps
            start_action, start = self._start   # what was typed: it is the same kind)
            start_family = family_of(start_action)[0]
            start_kind = start_family if start_family in ("keys", "gamepad") else start_action
            self._keys_for(action, start if start_kind == kind else "")
            self._keys_action = kind
        self.form.setRowVisible(self.keys_holder, uses_keys(action))
        if self.repeat is not None:
            self.form.setRowVisible(self.repeat, action in REPEATS)
        self.changed.emit()

    def _keys_for(self, action, keys):
        self.say_lang = None
        while self.keys_lay.count():
            w = self.keys_lay.takeAt(0).widget()
            if w:
                w.hide()                        # gone now (deleteLater only acts in the next event loop turn)
                w.deleteLater()
        from .bindingspage import TEXT_HINTS, _choices, searchable_combo
        family = family_of(action)[0]
        if action == "start_program":           # (a few hundred: searchable)
            w = searchable_combo(_choices(action, self.cfg), keys)
            w.setAccessibleName(tr("Program"))
        elif action in CHOICE_ACTIONS:
            w = QComboBox()
            w.setAccessibleName(tr("Keys"))
            for value, text in _choices(action, self.cfg):
                w.addItem(text, value)
            w.setCurrentIndex(max(w.findData(keys), 0))
            w.currentIndexChanged.connect(lambda _: self.changed.emit())
        elif action in TEXT_ACTIONS:            # the text to type / say, or the command line
            from ..pads import say_lang
            words, lang = say_lang(keys) if action == "say_phrase" else (keys, None)
            w = QLineEdit(words)
            from ..system import PLATFORM
            hint = tr(TEXT_HINTS.get(action + "@" + PLATFORM, TEXT_HINTS[action]))
            w.setPlaceholderText(hint)
            w.setAccessibleName(hint)
            w.textChanged.connect(lambda _: self.changed.emit())
            if action == "say_phrase":          # its language: a short phrase cannot be told apart by itself
                from .choices import SPEECH_LANGUAGES, fill
                self.say_lang = fill(QComboBox(), SPEECH_LANGUAGES, lang or "")
                self.say_lang.setAccessibleName(tr("Language"))
                self.say_lang.currentIndexChanged.connect(lambda _: self.changed.emit())
                self.keys_lay.addWidget(self.say_lang)
        else:
            w = KeyEdit(keys)
            w.setEnabled(family == "keys")
        self.keys = w
        self.keys_lay.addWidget(w)


class ActionDialog(QDialog):
    """Choosing an action like a step in a flow builder: a header saying what it is for (and a search), categories
    on the left, that category's actions on the right, Cancel / Add action at the bottom. items: [(value, shown)].
    The trigger side uses it too: other categories (categories, about) and words (intro, search, column, ok)."""

    def __init__(self, parent, items, current=None, purpose="", categories=CATEGORIES, about=None, words=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QDialogButtonBox, QHBoxLayout, QListWidget, QVBoxLayout
        from .widgets import label, search_field
        self.setWindowTitle(purpose or tr("Choose an action"))
        self.setMinimumSize(720, 480)
        self.items = list(items)
        self.help = CATEGORY_HELP if about is None else about
        words = {**DIALOG_WORDS, **(words or {})}
        self.how = words["how"]
        shown = dict(self.items)
        self.cats = []
        listed = set()
        for name, values in categories:
            vals = sorted((v for v in values if v in shown), key=lambda v: az(shown[v]))     # (A to Z)
            listed |= set(vals)
            if vals:
                self.cats.append((name, vals))
        rest = sorted((v for v, _ in self.items if v not in listed), key=lambda v: az(shown[v]))
        if rest:
            self.cats.append(("Other", rest))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        head = label(purpose or "Choose an action", "title", wrap=True)          # header: what this is for
        lay.addWidget(head)
        lay.addWidget(label(words["intro"], "help",
                            wrap=True))
        self.search = search_field(self._search, words["search"])
        lay.addWidget(self.search)
        cols = QHBoxLayout()
        cols.setSpacing(14)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(label("Category", "faint"))
        right.addWidget(label(words["column"], "faint"))
        self.cat_list = QListWidget()
        self.cat_list.setAccessibleName(tr("Category"))
        for name, _ in self.cats:
            self.cat_list.addItem(tr(name))
        self.act_list = QListWidget()
        self.act_list.setAccessibleName(tr(words["column"]))
        self.act_list.setWordWrap(True)
        self.about = label("", "help", wrap=True)
        left.addWidget(self.cat_list, 1)
        right.addWidget(self.act_list, 1)
        right.addWidget(self.about)
        cols.addLayout(left, 2)
        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)
        buttons = QDialogButtonBox()             # footer: Cancel and Add action, as expected
        self.ok = buttons.addButton(tr(words["ok"]), QDialogButtonBox.AcceptRole)
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.cat_list.currentRowChanged.connect(self._category)
        self.act_list.currentRowChanged.connect(self._picked)
        self.act_list.itemDoubleClicked.connect(lambda _: self.accept())
        self.shown_values = []
        start = next((i for i, (_, vals) in enumerate(self.cats) if current in vals), 0)
        self.cat_list.setCurrentRow(start)
        if current in self.shown_values:
            self.act_list.setCurrentRow(self.shown_values.index(current))
        self.cat_list.setFocus()

    def _fill(self, row, values=None):
        """The actions of a category (or the search results) in column B."""
        shown = dict(self.items)
        name = ""
        if values is None:                      # (a category; else search results)
            name = self.cats[row][0] if 0 <= row < len(self.cats) else ""
            values = self.cats[row][1] if name else []
        self.shown_values = list(values)
        self.act_list.clear()
        for v in values:
            self.act_list.addItem(shown[v])
        self.about.setText(tr(self.help.get(name, "")) if name and self.help.get(name) else "")
        if values:
            self.act_list.setCurrentRow(0)
        self._picked(self.act_list.currentRow())

    def _category(self, row):
        if self.search.text():
            self.search.blockSignals(True)      # (a category picked: the search is over)
            self.search.clear()
            self.search.blockSignals(False)
        self._fill(row)

    def _picked(self, row):
        self.ok.setEnabled(0 <= row < len(self.shown_values))
        if 0 <= row < len(self.shown_values):
            v = self.shown_values[row]
            if v.startswith(FAM):
                self.about.setText(tr(self.how))

    def _search(self, text):
        """Every word must match: across all categories (the category list stays, the actions show the matches)."""
        from .widgets import matches
        if not text.strip():
            self._fill(self.cat_list.currentRow())
            return
        found = sorted(((v, t) for v, t in self.items if matches(text, t, v)),     # (names starting with it first)
                       key=lambda x: (not x[1].casefold().startswith(text.strip().casefold()), az(x[1])))
        found = [v for v, _ in found]
        self._fill(-1, found)
        self.about.setText(tr("%d found") % len(found) if found else tr("Nothing found"))

    def value(self):
        row = self.act_list.currentRow()
        return self.shown_values[row] if 0 <= row < len(self.shown_values) else None
