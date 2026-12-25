"""Pads page: make and change gesture pads (pads.py): macro pads, any number, each with its own settings; the keyboard
is one of the built-in ones. Pads are the same for all profiles (~/.config/unhindered/pads.json); a binding "Open/close
a pad" opens one by name."""
import copy
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from .. import pads
from ..bindings import binding, describe
from ..gesturenames import FACE, GESTURES
from ..i18n import tr
from .choices import CELL_LANGUAGES, PAD_LANGUAGES, SPEECH_LANGUAGES, fill
from .widgets import FlowLayout, Page, combo, label, named, show_items, sure


_APP_ICONS = {}


def _app_icon(app_id):
    """A Windows program's icon, asked for when it is first drawn (a list of a hundred programs shows at once)."""
    import sys
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap
    if sys.platform != "win32":
        return QIcon()

    class Later(QIconEngine):
        def paint(self, p, rect, mode, state):
            if app_id not in _APP_ICONS:
                from ..platforms import winshell
                img = winshell.icon(app_id)
                _APP_ICONS[app_id] = QPixmap.fromImage(img) if img is not None else QPixmap()
            pm = _APP_ICONS[app_id]
            if not pm.isNull():
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(rect, pm)

        def pixmap(self, size, mode, state):
            pm = QPixmap(size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            self.paint(p, QRect(QPoint(0, 0), size), mode, state)
            p.end()
            return pm

        def clone(self):
            return Later()
    return QIcon(Later())


def _icon(name):
    """An icon by theme name or picture file (empty icon if neither)."""
    from pathlib import Path
    from PySide6.QtGui import QIcon
    if not name:
        return QIcon()
    if name.startswith("app:"):                 # (a program of the Windows Start menu)
        return _app_icon(name[4:])
    from .pictures import is_picture, pixmap
    if is_picture(name):                        # (a symbol, a picture of the person's own)
        pm = pixmap(name, 96)
        return QIcon(pm) if pm is not None else QIcon()
    return QIcon(name) if Path(name).is_file() else QIcon.fromTheme(name)


PACE_CHOICES = (("steady", "careful: fewer letters by accident"), ("quick", "fast: for typing quickly"))
HEAD_HELP = {"steady": "smooths a shaky head: the outlined cell follows your head over about this time, so a tremor "
                       "does not make it flicker between two cells (0 = at once; try 0.2-0.3 s)",
             "sticky": "how far past a cell's border you must go before the next cell is outlined, as a share of a "
                       "cell (0.25 = a quarter cell): higher holds the cell while you make the gesture, lower "
                       "switches sooner"}
OPTION_HELP = ("An option is: one character (a; held: A), or anything a binding can do, picked with Do (a mouse button, "
               "keys, text, words to say aloud, another pad, a program ...). Empty = nothing.")


class OptionField(QLineEdit):
    """One option of a pad cell. A letter is typed as it is; anything else is shown in words ("Keys: Ctrl + C", "Read
    this line") and changed with the buttons beside it (Backspace or Delete empties it). text() and setText() are the
    option as stored."""

    def __init__(self, option=""):
        super().__init__()
        self.option = ""
        self.textEdited.connect(lambda t: setattr(self, "option", t))
        self.editingFinished.connect(self._done)
        self.setText(option)

    def text(self):
        return self.option

    def setText(self, option):
        self.option = option
        words = option if len(option) <= 1 else pads.describe_option(option)
        super().setText(words)
        self.setCursorPosition(0)
        self.setReadOnly(len(option) > 1)
        self.setToolTip("%s\n%s" % (words, tr("change it with Do and Act, or press Backspace to empty it"))
                        if len(option) > 1 else "")

    def _done(self):
        """Typed more than a letter: a key's name or an option as it is stored ("enter", "ctrl+c", "text:hi"), else
        text to type."""
        o = self.option.strip()
        if not self.isReadOnly() and len(o) > 1 and "|" not in o:
            self.setText(o if pads.action(o) is not None or o.startswith("word:") else "text:" + o)

    def keyPressEvent(self, e):
        if self.isReadOnly() and e.key() in (Qt.Key_Backspace, Qt.Key_Delete):
            self.setText("")
            return
        super().keyPressEvent(e)


class PadsPage(Page):
    def __init__(self, store):
        super().__init__("Pads", "Gesture pads: a grid on the screen. Your head picks a cell, gestures pick its "
                                 "options (held: the capital / alternate). The built-in Keyboard and Numbers can "
                                 "be changed and reset; add your own for anything (text snippets, key combinations, "
                                 "other pads). Open one with a binding 'Open/close a pad'.")
        self.store = store
        self.pads = pads.load()
        c = self.card("Pad")
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.pick = named(QComboBox(), tr("Pad"))
        self.pick.currentIndexChanged.connect(lambda _: self._show())
        h.addWidget(self.pick)
        self.btn_preview = QPushButton(tr("Preview"))
        self.btn_preview.setCheckable(True)
        self.btn_preview.toggled.connect(self._preview)
        h.addWidget(self.btn_preview)
        self.preview = None                     # the pad on the screen while previewed
        for text, fn in (("New", self._new), ("Copy", self._copy), ("Delete", self._delete),
                         ("Reset to built-in", self._reset), ("Bind: eyebrows twice opens it", self._bind),
                         ("Import a board…", self._import)):
            b = QPushButton(tr(text))
            b.clicked.connect(fn)
            h.addWidget(b)
            setattr(self, "btn_" + text.split()[0].lower(), b)
        from .widgets import lab
        lab(store, self.btn_import)             # (tried on sample boards only)
        c.wide(row)
        c = self.card("On the screen", "For every pad. Drag an open pad by the ⠿ line at its top to put it anywhere.")
        combo(store, c, "pad_place", "Show pads", [("bottom", tr("at the bottom of the screen")),
                                                   ("top", tr("at the top of the screen")),
                                                   ("mine", tr("where I dragged them"))])
        c = self.settings_card = self.card("Settings")
        self.cols, self.rows = QSpinBox(), QSpinBox()
        for sb in (self.cols, self.rows):
            sb.setRange(1, pads.MAX_SIDE)
            sb.valueChanged.connect(lambda _: self._resize())
        c.add(tr("Columns"), self.cols)
        c.add(tr("Rows"), self.rows)
        self.pace = QComboBox()
        for v, text in PACE_CHOICES:
            self.pace.addItem(tr(text), v)
        self.pace.currentIndexChanged.connect(lambda _: self._set("pace", self.pace.currentData()))
        c.add(tr("Pace"), self.pace, None, tr("careful: a gesture must be seen for a moment (3 camera frames) before "
                                             "it types, and when the same gesture twice does something else, a "
                                             "single one waits 0.7 s for a second. Fast: it types after 2 frames, at "
                                             "once, and undoes the letter if a second one follows"))
        self.predict = QComboBox()
        fill(self.predict, PAD_LANGUAGES)
        self.predict.currentIndexChanged.connect(lambda _: self._set("predict", self.predict.currentData()))
        c.add(tr("Language of word:1 .. word:8"), self.predict, None,
              tr("only for cells made before word suggestion cells existed (options word:1 .. word:8). A cell "
                 "can now show word suggestions itself, with its own language: click it and choose Shows"))
        self.lang = QComboBox()
        fill(self.lang, SPEECH_LANGUAGES)
        self.lang.currentIndexChanged.connect(lambda _: self._set("lang", self.lang.currentData()))
        c.add(tr("Says phrases in"), self.lang, None, tr("the voice for its say: options (a short word like Ja or "
                                                          "Hallo cannot be told apart by itself)"))
        self.scan = QComboBox()
        self.scan.addItem(tr("your head points at it"), "")
        self.scan.addItem(tr("scanning: rows, then cells light up in turn (experimental)"), "rows")
        self.scan.addItem(tr("gestures you choose: next / previous row and column, or straight to one"), "moves")
        self.scan.currentIndexChanged.connect(lambda _: self._set("scan", self.scan.currentData()))
        c.add(tr("A cell is picked by"), self.scan, None, tr("scanning: for one reliable movement. Your option "
                                                              "gesture (any of them) picks the lit row, then the lit "
                                                              "cell, then (a cell with several options, like abc) the "
                                                              "lit option; held longer it does the held choice (a "
                                                              "capital)"))
        self.moves = QWidget()                  # scan "moves": a button per move (its trigger), made in _show
        self.moves_lay = FlowLayout(self.moves)
        self.moves_lay.setContentsMargins(0, 0, 0, 0)
        c.add(tr("Moving between cells"), self.moves, None, tr("any gesture, key or sound, picked as for a binding. "
                                                                 "Next and previous go round at the ends; a row or "
                                                                 "column of its own goes straight there"))
        self.scan_s = QDoubleSpinBox()
        self.scan_s.setRange(pads.SCAN_MIN_S, pads.SCAN_MAX_S)
        self.scan_s.setSingleStep(0.1)
        self.scan_s.setSuffix(" s")
        self.scan_s.valueChanged.connect(lambda v: self._set("scan_s", round(v, 2)))
        c.add(tr("Scan speed"), self.scan_s, None, tr("how long each row or cell stays lit"))
        self.full = QCheckBox(tr("Fill the whole screen"))
        self.full.setToolTip(tr("the cells as big as the screen allows: big targets for eyes, a shaky head or a "
                                "pointer; it covers everything while open"))
        self.full.toggled.connect(lambda on: self._set("full", bool(on)))
        c.wide(self.full)
        self.scale = QDoubleSpinBox()
        self.scale.setRange(pads.SCALE_MIN, pads.SCALE_MAX)
        self.scale.setSingleStep(0.1)
        self.scale.setDecimals(1)
        self.scale.setSuffix(" ×")
        self.scale.valueChanged.connect(lambda v: self._set("scale", round(v, 1)))
        c.add(tr("Size"), self.scale, None, tr("the cells and their letters, as a share of the normal size (1.5 = "
                                               "half as big again)"))
        self.opacity = QSpinBox()
        self.opacity.setRange(round(pads.OPACITY_MIN * 100), 100)
        self.opacity.setSingleStep(10)
        self.opacity.setSuffix(" %")
        self.opacity.valueChanged.connect(lambda v: self._set("opacity", v / 100))
        c.add(tr("Opacity"), self.opacity, None, tr("lower: what is under the pad shows through (the text you type "
                                                    "in, when the pad is over it)"))
        self.holds = QLineEdit()
        self.holds.setPlaceholderText("0.8")
        self.holds.editingFinished.connect(self._set_holds)
        c.add(tr("Hold times"), self.holds, None, tr("seconds, e.g. 0.8 (held = the alternate) or 0.5, 1, 1.5 (a "
                                                     "different thing per hold time; write them in a cell as a|A|…)"))
        self.auto = QCheckBox(tr("Held = capital letter (for options without |)"))
        self.auto.toggled.connect(lambda on: self._set("auto_capital", bool(on)))
        c.wide(self.auto)
        self.speak = QCheckBox(tr("Say each typed word aloud"))
        self.speak.setToolTip(tr("speech feedback: hearing the word helps to notice a wrong one (read aloud voices)"))
        self.speak.toggled.connect(lambda on: self._set("speak_words", bool(on)))
        c.wide(self.speak)
        self.head = {}
        for key, name, lo, hi, step, suffix, help_text in (
                ("range", "Head movement", 0.2, 3.0, 0.1, "×",
                 "how far you turn your head to cross the whole pad: 1 = your calibrated range (like the screen); "
                 "more = bigger movements, easier to aim; less = small movements"),
                ("steady", "Steadiness", 0.0, 1.0, 0.05, " s", HEAD_HELP["steady"]),
                ("sticky", "Stay on a cell", 0.0, 0.5, 0.05, "", HEAD_HELP["sticky"])):
            sb = QDoubleSpinBox()
            sb.setRange(lo, hi)
            sb.setSingleStep(step)
            sb.setSuffix(suffix)
            sb.valueChanged.connect(lambda v, key=key: self._set(key, round(v, 2)))
            c.add(tr(name), sb, None, tr(help_text))
            self.head[key] = sb
        self.count = QSpinBox()
        self.count.setRange(1, pads.MAX_OPTIONS)
        self.count.valueChanged.connect(self._set_count)
        c.add(tr("Options per cell"), self.count, None, tr("one option gesture each"))
        self.select = []
        for k in range(pads.MAX_OPTIONS):
            b = named(QPushButton(), tr("Option %d gesture") % (k + 1))
            b.setStyleSheet("text-align: left; padding-left: 10px;")
            b.clicked.connect(lambda _=False, k=k: self._pick_gesture(k))
            c.add(tr("Option %d") % (k + 1), b)
            self.select.append(b)
        c = self.card("Cells", tr("Click a cell to change it: what it does, how wide and tall it is (a long row of "
                                  "word suggestions), or a line showing what you typed. ") + tr(OPTION_HELP))
        grow = QWidget()
        gh = FlowLayout(grow)
        gh.setContentsMargins(0, 0, 0, 0)
        for text, fn in ((tr("+ Row at the top"), lambda: self._insert("row", 0)),
                         (tr("+ Row at the bottom"), lambda: self._insert("row", None)),
                         (tr("+ Column at the left"), lambda: self._insert("col", 0)),
                         (tr("+ Column at the right"), lambda: self._insert("col", None))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            gh.addWidget(b)
        c.wide(grow)
        self.table = QTableWidget()
        self.table.verticalHeader().setMinimumWidth(28)     # (its corner button too: big enough to point at)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellClicked.connect(self._edit)
        self.table.cellActivated.connect(self._edit)        # (Enter on a cell: the keyboard's way in)
        self.table.setMinimumHeight(260)
        self.table.setAccessibleName(tr("Cells of the pad"))
        self.table.setAccessibleDescription(tr("Arrow keys pick a cell, Enter opens it"))
        c.wide(self.table)
        edit = QPushButton(tr("Change the cell…"))
        edit.clicked.connect(lambda: self.table.currentRow() >= 0 and self._edit(self.table.currentRow(),
                                                                                 max(self.table.currentColumn(), 0)))
        c.wide(edit)
        self.note = c.wide(label("", "faint", wrap=True))
        self._fill()

    # --- preview -------------------------------------------------------------------------------------------
    def _preview(self, on, name=None, full=False):
        """The chosen pad on the screen as it will show (where pads show), nothing typed or said: a cell that opens
        another pad shows that one, a closing cell or the button again ends it."""
        import time
        if not on:
            if self.preview is not None:
                self.preview.show_view(None)
            return
        pad = self.pads.get(name) if name else self._pad()
        if pad is None:
            self.btn_preview.setChecked(False)
            return
        if full and not pad.get("full"):
            pad = dict(pad, full=True)          # (from a full-screen pad to another: it stays full screen, as in use)
        if self.preview is None:
            from .padview import PadOverlay
            self.preview = PadOverlay()
            self.preview.clicked.connect(self._preview_click)
        self.preview_pad = pad
        self.preview.setup(self.store.get("pad_place"), self.store.get("pad_pos"))
        self.preview.show_view(pads.PadState(pad, time.monotonic()).view(time.monotonic()))

    def _preview_click(self, cell, k):
        cells = self.preview_pad["cells"]
        options = cells[cell]["options"] if 0 <= cell < len(cells) else []
        o = options[k] if 0 <= k < len(options) else None
        o = o[0] if isinstance(o, list) and o else o            # (an option per hold time: the first)
        what = pads.action(o) if isinstance(o, str) else None
        if what and what[0] == "close":
            self.btn_preview.setChecked(False)
        elif what and what[0] == "pad" and pads.find(self.pads, what[1]):
            full = self.preview_pad.get("full")
            self._preview(True, pads.find(self.pads, what[1])["name"], full=full)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.btn_preview.setChecked(False)      # (leaving the page ends the preview)

    # --- data ------------------------------------------------------------------------------------------
    def _pad(self):
        return self.pads.get(self.pick.currentData())

    def _save(self):
        pads.save(self.pads)

    def _fill(self, select=None):
        cur = select or self.pick.currentData() or "Keyboard"
        self.pick.blockSignals(True)
        self.pick.clear()
        for name in pads.offered(self.pads, cur):
            self.pick.addItem(name + ("" if name not in pads.BUILTIN else tr("  (built-in)")), name)
        self.pick.setCurrentIndex(max(self.pick.findData(cur), 0))
        self.pick.blockSignals(False)
        self._show()

    def _show(self):
        p = self._pad()
        if p is None:
            return
        for w, v in ((self.cols, p["cols"]), (self.rows, p["rows"]), (self.count, len(p["select"]))):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        for w, setter, v in ((self.pace, None, p.get("pace", "steady")), (self.predict, None, p.get("predict", "")),
                             (self.scan, None, p.get("scan", "")),
                             (self.lang, None, p.get("lang", "")),
                             (self.auto, "setChecked", p.get("auto_capital", True)),
                             (self.full, "setChecked", p.get("full", False)),
                             (self.speak, "setChecked", p.get("speak_words", False))):
            w.blockSignals(True)
            w.setCurrentIndex(max(w.findData(v), 0)) if setter is None else w.setChecked(bool(v))
            w.blockSignals(False)
        self.holds.setText(", ".join("%g" % h for h in p.get("holds") or [p["hold_s"]]))
        card, scanning = self.settings_card, p.get("scan") == "rows"     # only the rows that apply
        card.set_row_visible(self.scan_s, scanning)
        card.set_row_visible(self.moves, p.get("scan") == "moves")
        if p.get("scan") == "moves":
            self._move_buttons(p)
        for sb in self.head.values():
            card.set_row_visible(sb, not p.get("scan"))   # (scanning or moves: the head is not used)
        old_words = any(o.startswith("word:") for c_ in p["cells"] for opt in c_["options"] for o in pads.tiers(opt))
        card.set_row_visible(self.predict, old_words)
        for sb, v in ((self.scan_s, p.get("scan_s", pads.SCAN_S)), (self.scale, p.get("scale", 1.0)),
                      (self.opacity, round(p.get("opacity", 1.0) * 100))):
            sb.blockSignals(True)
            sb.setValue(v)
            sb.blockSignals(False)
        card.set_row_visible(self.scale, not p.get("full"))   # (full screen: as big as fits)
        from ..pads import PACES
        for key, sb in self.head.items():
            v = p.get(key, 1.0 if key == "range" else 0.0)
            if key == "sticky" and v < 0:       # not set: the pace's own
                v = PACES.get(p.get("pace", "steady"), PACES["steady"])["sticky"]
            sb.blockSignals(True)
            sb.setValue(v)
            sb.blockSignals(False)
        for k, cb in enumerate(self.select):
            visible = k < len(p["select"])
            cb.setVisible(visible)
            for w in self._row_widgets(cb):
                w.setVisible(visible)
            if visible:
                cb.setText(describe(p["select"][k]) + "  ▾")
                cb.setAccessibleName(tr("Option %d gesture") % (k + 1) + ": " + describe(p["select"][k]))
        builtin = p["name"] in pads.BUILTIN
        self.btn_delete.setEnabled(not builtin)
        self.btn_reset.setEnabled(builtin and pads.BUILTIN[p["name"]] != p)
        t = self.table
        t.clearSpans()
        t.clear()
        t.setRowCount(p["rows"])
        t.setColumnCount(p["cols"])
        t.setHorizontalHeaderLabels([chr(65 + c) for c in range(p["cols"])])   # (cells named like B4)
        t.setVerticalHeaderLabels([str(r + 1) for r in range(p["rows"])])
        for (r, c, rs, cs, cell) in pads.placed(p):
            names = pads.shown_names(cell)
            if cell.get("kind") == "typed":
                text = tr("(what you type shows here)")
            elif cell.get("kind") == "words":
                n, first = cell.get("words", 4), cell.get("from", 1)
                text = "%s\n%s" % (cell["label"], tr("word suggestions %d-%d") % (first, first + n - 1))
            else:
                text = "%s\n%s" % (cell["label"], "   ".join(
                    "/".join(pads.label(t) for t in pads.tiers(o) if t) if not names[k:k + 1] else names[k]
                    for k, o in enumerate(cell["options"][:len(p["select"])])))
            item = QTableWidgetItem(text)
            item.setIcon(_icon(cell.get("icon", "")))
            item.setTextAlignment(Qt.AlignCenter)
            t.setItem(r, c, item)
            if (rs, cs) != (1, 1):
                t.setSpan(r, c, rs, cs)
        from .pictures import is_picture
        row_h = 104 if any(is_picture(c.get("icon", "")) for c in p["cells"]) else 64     # (room for pictures)
        t.setIconSize(QSize(row_h - 24, row_h - 24) if row_h > 64 else QSize(24, 24))
        for r in range(p["rows"]):
            t.setRowHeight(r, row_h)
        t.setFixedHeight(row_h * p["rows"] + t.horizontalHeader().sizeHint().height() + 4)   # (the whole pad, no
                                                                                               # scroll bar of its own)
        for c in range(p["cols"]):
            t.setColumnWidth(c, 170)
        bad = [o for cell in p["cells"] for opt in cell["options"] for o in pads.tiers(opt) if o and (
            pads.action(o) is None or (o.startswith("pad:") and not pads.find(self.pads, o[4:].strip())))]   # (a missing pad
                                                                                                # closed it silently)
        self.note.setText((tr("These options do nothing (check them): %s") % ", ".join(bad)) if bad else "")

    def _set(self, key, value):
        p = self._pad()
        if p is not None and p.get(key) != value:
            p[key] = value
            self._save()
            self._show()
            if self.btn_preview.isChecked() and getattr(self, "preview_pad", {}).get("name") == p["name"]:
                self._preview(True, p["name"])      # (the preview shows the change)

    def _row_widgets(self, w):
        """The label (and help) next to a widget in its card grid, to show/hide the whole row."""
        grid = self.settings_card.grid
        out = []
        idx = grid.indexOf(w)
        if idx >= 0 and hasattr(grid, "getItemPosition"):
            row = grid.getItemPosition(idx)[0]
            for col in range(grid.columnCount()):
                item = grid.itemAtPosition(row, col)
                if item is not None and item.widget() is not None:
                    out.append(item.widget())
        return out

    def _set_holds(self):
        try:
            holds = [float(x) for x in self.holds.text().replace(";", ",").split(",") if x.strip()]
        except ValueError:
            holds = []
        if holds:
            p = self._pad()
            clean = pads.clean(dict(p, holds=holds))
            self._set("holds", clean["holds"])
            self._set("hold_s", clean["hold_s"])
        self._show()

    def _set_count(self, n):
        p = self._pad()
        if p is None or n == len(p["select"]):
            return
        sel, spare = p["select"], p.get("select_spare", [])
        if n < len(sel):                        # removed gestures are kept aside and come back first
            p["select"], p["select_spare"] = sel[:n], sel[n:] + spare
        else:
            pool = [g for g in spare if g not in sel] + [g for g in list(FACE) + list(GESTURES)
                                                        if g not in sel and g not in spare]
            add = pool[:n - len(sel)]
            p["select"], p["select_spare"] = sel + add, [g for g in spare if g not in add]
        # (the cells keep options past n too: unused, back when n grows)
        self._save()
        self._show()

    MOVE_NAMES = {"row_next": "Next row", "row_prev": "Previous row", "col_next": "Next column",
                  "col_prev": "Previous column"}

    def _move_buttons(self, p):
        """A button per move: what it is and its trigger; rows and columns of their own for this pad's size."""
        from ..bindings import describe as said
        while self.moves_lay.count():
            w = self.moves_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        keys = list(pads.MOVE_STEPS) + ["row_%d" % n for n in range(1, min(p["rows"], 10) + 1)] + [
            "col_%d" % n for n in range(1, min(p["cols"], 10) + 1)]
        for key in keys:
            name = (tr(self.MOVE_NAMES[key]) if key in self.MOVE_NAMES else
                    (tr("Row %d") if key.startswith("row_") else tr("Column %s")) % (
                        int(key[4:]) if key.startswith("row_") else chr(64 + int(key[4:]))))
            trig = p.get("moves", {}).get(key, "")
            b = named(QPushButton("%s: %s  ▾" % (name, said(trig) if trig else tr("not set"))), name)
            b.clicked.connect(lambda _=False, key=key, name=name: self._pick_move(key, name))
            self.moves_lay.addWidget(b)

    def _pick_move(self, key, name):
        """The gesture dialog (as for a binding, keys too) for one move; a pick already used by an option is
        refused (it cannot do both)."""
        from .bindingedit import pick_any_trigger
        p = self._pad()
        if p is None:
            return
        now = p.get("moves", {}).get(key, "")
        got = pick_any_trigger(self, pads.option_gestures(), now, tr("Which gesture moves to: %s?") % name)
        if got is None:
            return
        if got in p["select"]:
            QMessageBox.information(self, name, tr("That gesture picks an option already: choose another one."))
            return
        moves = dict(p.get("moves", {}))
        moves = {k: v for k, v in moves.items() if v != got}    # (one trigger, one move)
        if got:
            moves[key] = got
        self._set("moves", moves)

    def _pick_gesture(self, k):
        """The gesture dialog of the binding editor for option k's gesture."""
        from .bindingedit import pick_trigger
        p = self._pad()
        if p is None or k >= len(p["select"]):
            return
        got = pick_trigger(self, pads.option_gestures(), p["select"][k], "Which gesture picks this option?")
        if got:
            self._select(k, got)

    def _select(self, k, gesture):
        p = self._pad()
        if p is not None and p["select"][k] != gesture:
            p["select"][k] = gesture
            self._save()
            self._show()

    def _resize(self):
        p = self._pad()
        if p is None:
            return
        cols, rows = self.cols.value(), self.rows.value()
        if (cols, rows) == (p["cols"], p["rows"]):
            return
        pads.resize(p, cols, rows)              # (cells stay where they were)
        self._save()
        self._show()

    def _insert(self, what, at):
        """A new empty row / column: at the top / left (0) or the bottom / right (None)."""
        p = self._pad()
        if p is None:
            return
        if what == "row":
            pads.insert_row(p, p["rows"] if at is None else at)
        else:
            pads.insert_col(p, p["cols"] if at is None else at)
        self._save()
        self._show()

    # --- cells -----------------------------------------------------------------------------------------
    def _edit(self, r, c):
        """One cell: label, icon, and per option one field per hold time (short, held, held longer ...), each with
        the Bindings page's Do and Act (separate fields instead of the old
        "a|A" notation; icons, so a pad can also work as a start menu for programs)."""
        p = self._pad()
        i = pads.layout(p)[1][r][c]
        if i is None:
            return
        cell = p["cells"][i]
        where = pads.layout(p)[0][i]
        holds = p.get("holds") or [p["hold_s"]]
        from ..actions import from_option
        from .actionpick import has_act
        d = QDialog(self)
        d.setWindowTitle(tr("Cell %s%d") % (chr(65 + where[1]), where[0] + 1))
        lay = QVBoxLayout(d)
        top = QFormLayout()
        lab = QLineEdit(cell["label"])
        top.addRow(tr("Label"), lab)
        icon_row = QWidget()
        ih = QHBoxLayout(icon_row)
        ih.setContentsMargins(0, 0, 0, 0)
        icon = QLineEdit(cell.get("icon", ""))
        icon.setPlaceholderText(tr("a symbol, a picture file or an icon name (optional)"))
        ih.addWidget(icon, 1)
        lay.addLayout(top)
        grid = QGridLayout()
        heads = [tr("short")] + [tr("held %g s") % h for h in holds]
        for col, h in enumerate(heads):
            grid.addWidget(label(h, "faint"), 0, col + 1)
        fields = []
        for k in range(len(p["select"])):
            grid.addWidget(QLabel("%d  %s" % (k + 1, describe(p["select"][k]))), k + 1, 0)
            have = pads.tiers(cell["options"][k]) if k < len(cell["options"]) else [""]
            row = []
            for t in range(len(heads)):
                w = QWidget()
                wh = QHBoxLayout(w)
                wh.setContentsMargins(0, 0, 0, 0)
                wh.setSpacing(2)
                e = OptionField(have[t] if t < len(have) else "")
                e.setAccessibleName("%s, %s" % (describe(p["select"][k]), heads[t]))
                e.setPlaceholderText(tr("capital / same") if t > 0 else tr("empty"))
                do = named(QToolButton(), "%s: %s" % (e.accessibleName(), tr("choose what it does")))
                do.setText(tr("Do…"))
                do.setToolTip(tr("choose what it does"))
                do.clicked.connect(lambda _=False, e=e: self._choose(e))
                act = named(QToolButton(), "%s: %s" % (e.accessibleName(), tr("how, and with which keys, pad or text")))
                act.setText(tr("Act…"))
                act.setToolTip(tr("how, and with which keys, pad or text"))
                act.clicked.connect(lambda _=False, e=e: self._choose(e, act=True))

                def can(_="", e=e, act=act):
                    got = from_option(e.text())
                    act.setEnabled(got is not None and has_act(got[0]))
                e.textChanged.connect(can)
                can()
                wh.addWidget(e, 1)
                wh.addWidget(do)
                wh.addWidget(act)
                grid.addWidget(w, k + 1, t + 1)
                row.append(e)
            fields.append(row)
        sym = QPushButton(tr("Symbol…"))
        sym.setToolTip(tr("a picture from the symbol set (Mulberry, %d symbols)") % 3436)

        def symbol_picked():
            got = self._pick_symbol(icon.text())
            if got:
                icon.setText(got)
        sym.clicked.connect(symbol_picked)
        ih.addWidget(sym)
        own = QPushButton(tr("Picture file…"))
        own.setToolTip(tr("a picture of your own (a photo, a drawing): a copy is kept with your settings"))

        def file_picked():
            from PySide6.QtWidgets import QFileDialog
            from ..config import config_dir
            from .pictures import FILES, keep
            path, _ = QFileDialog.getOpenFileName(d, tr("Picture file…"), str(Path.home()),
                                                  tr("Pictures") + " (%s)" % " ".join("*" + e for e in FILES))
            if path:
                try:
                    icon.setText(keep(path, config_dir() / "pad-pictures"))
                except OSError as err:
                    QMessageBox.warning(d, tr("Picture file…"), str(err))
        own.clicked.connect(file_picked)
        ih.addWidget(own)
        pick = QPushButton(tr("Pick a program…"))
        pick.setToolTip(tr("sets the icon and the label, and option 1 (short) starts the program"))

        def picked():
            got = self._pick_app()
            if got:
                app_id, name, ic = got
                icon.setText(ic)
                if not lab.text().strip():
                    lab.setText(name)
                fields[0][0].setText("app:" + app_id)
        pick.clicked.connect(picked)
        ih.addWidget(pick)
        top.addRow(tr("Icon"), icon_row)
        kind = QComboBox()
        kind.addItem(tr("its options (letters, keys, words …)"), "")
        kind.addItem(tr("what you typed on this pad (a preview line)"), "typed")
        kind.addItem(tr("word suggestions (for what you type on this pad)"), "words")
        kind.setCurrentIndex(max(kind.findData(cell.get("kind", "")), 0))
        top.addRow(tr("Shows"), kind)
        n_words, first, w_size = QSpinBox(), QSpinBox(), QSpinBox()
        n_words.setRange(1, pads.WORDS_MAX)
        n_words.setValue(cell.get("words", 4))
        first.setRange(1, pads.WORDS_MAX)
        first.setValue(cell.get("from", 1))
        first.setToolTip(tr("2 cells can share the list: e.g. words 1-3 in one, 4-5 in another"))
        w_size.setRange(0, 40)
        w_size.setSpecialValueText(tr("automatic"))
        w_size.setSuffix(" pt")
        w_size.setValue(cell.get("size", 0))
        w_lang = QComboBox()
        fill(w_lang, CELL_LANGUAGES, cell.get("lang", ""))
        word_rows = [(tr("How many words"), n_words), (tr("Starting with word"), first), (tr("Language"), w_lang),
                     (tr("Text size"), w_size)]
        for name, w_ in word_rows:
            w_.setAccessibleName(name)
            top.addRow(name, w_)
        size = QWidget()
        sh = QHBoxLayout(size)
        sh.setContentsMargins(0, 0, 0, 0)
        wide_, tall = QSpinBox(), QSpinBox()
        wide_.setRange(1, p["cols"] - where[1])
        tall.setRange(1, p["rows"] - where[0])
        wide_.setValue(where[3])
        tall.setValue(where[2])
        def suffixes():                 # (1 column wide, 2 columns wide)
            wide_.setSuffix(tr(" column wide") if wide_.value() == 1 else tr(" columns wide"))
            tall.setSuffix(tr(" row tall") if tall.value() == 1 else tr(" rows tall"))
        suffixes()
        wide_.valueChanged.connect(suffixes)
        tall.valueChanged.connect(suffixes)
        wide_.setAccessibleName(tr("Columns wide"))
        tall.setAccessibleName(tr("Rows tall"))
        sh.addWidget(wide_)
        sh.addWidget(tall)
        sh.addStretch(1)
        top.addRow(tr("Size"), size)
        blocked = label("", "faint", wrap=True)
        top.addRow("", blocked)
        good = [where[3], where[2]]

        def sized(_=None):
            """It grows only over empty cells: stop at the first one in the way, and say which."""
            way = pads.in_the_way(p, i, wide_.value(), tall.value())
            if way:
                rr, cc = pads.layout(p)[0][way[0]][:2]
                blocked.setText(tr("The cell in column %s, row %d (%s) is in the way: empty it first, or make this "
                                   "one smaller.") % (chr(65 + cc), rr + 1, p["cells"][way[0]]["label"] or "…"))
                for sb, v in ((wide_, good[0]), (tall, good[1])):
                    sb.blockSignals(True)
                    sb.setValue(v)
                    sb.blockSignals(False)
            else:
                blocked.setText("")
                good[:] = [wide_.value(), tall.value()]
        wide_.valueChanged.connect(sized)
        tall.valueChanged.connect(sized)
        options_box = QWidget()
        ob_lay = QVBoxLayout(options_box)
        ob_lay.setContentsMargins(0, 0, 0, 0)
        ob_lay.addLayout(grid)
        ob_lay.addWidget(label(tr("Held: when 'Held = capital letter' is on, an empty held field types the capital of "
                                  "a single letter. Do and Act work as on the Bindings page: what is held, repeated or "
                                  "lasts (a mouse button, scrolling, moving the pointer) goes on while you keep the "
                                  "option's gesture; with something in a held field too, only the longest one does."), "faint", wrap=True))
        lay.addWidget(options_box)
        words_note = label(tr("Point your head at a word, then do any of the pad's gestures: the rest of the word and a "
                              "space are typed."), "faint", wrap=True)
        lay.addWidget(words_note)

        def shows(_=None):
            """Only what the chosen kind uses: options, or the word settings."""
            k = kind.currentData()
            options_box.setVisible(k == "")
            words_note.setVisible(k == "words")
            for name, w_ in word_rows:
                w_.setVisible(k == "words")
                top.labelForField(w_).setVisible(k == "words")
        kind.currentIndexChanged.connect(shows)
        shows()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        if d.exec() == QDialog.Accepted:
            for row in fields:
                for e in row:
                    e._done()                   # (OK pressed with Enter right after typing)
            options = [pads._option([e.text().strip() for e in row]) for row in fields] + cell["options"][len(fields):]
            while options and not options[-1]:
                options.pop()
            p["cells"][i] = {"label": lab.text(), "icon": icon.text().strip(), "options": options}
            if cell.get("names") and options == cell["options"]:     # (names describe these options: kept)
                p["cells"][i]["names"] = list(cell["names"])
            if kind.currentData():
                p["cells"][i]["kind"] = kind.currentData()
            if kind.currentData() == "words":
                p["cells"][i].update(words=n_words.value(), **{"from": first.value()}, lang=w_lang.currentData(),
                                     size=w_size.value())
            if cell.get("span"):
                p["cells"][i]["span"] = list(cell["span"])
            if (wide_.value(), tall.value()) != (where[3], where[2]):    # wider / taller: the cells it covers go
                pads.set_span(p, i, wide_.value(), tall.value())
            self._save()
            self._show()

    def _choose(self, field, act=False):
        """What an option does: the dialogs of the Bindings page (Do: the action; Act: how, which keys, pad, text ...),
        with two entries of a pad's own. act: only the Act dialog, for the action it has."""
        from ..actions import from_option, option
        from .actionpick import pick_act, pick_do
        now = field.text()
        action, keys, repeat = from_option(now) or (now if now == "close" else "", "", 0)
        if act:
            got = pick_act(self, self.store.cfg, action, keys, repeat)
        else:
            own = [("This pad", [("close", tr("Close the pad")), ("", tr("Nothing (an empty option)"))])]
            got = pick_do(self, self.store.cfg, action, keys, repeat, "What should this cell option do?", own)
        if got is None:
            return
        new = got[0] if got[0] in ("", "close") else option(*got)
        if new or got[0] == "":
            field.setText(new)

    def _pick_symbol(self, now=""):
        """The symbol browser: every symbol as a picture with its name, searchable; -> "symbol:<name>" or None."""
        from .pictures import pixmap
        from ..talkpads import SYMBOL, all_symbols, title
        d = QDialog(self)
        d.setWindowTitle(tr("Pick a symbol"))
        lay = QVBoxLayout(d)
        search = QLineEdit()
        search.setPlaceholderText(tr("search (English words: drink, happy, toilet …)"))
        search.setAccessibleName(tr("Search the symbols"))
        lst = QListWidget()
        lst.setViewMode(QListWidget.IconMode)
        lst.setResizeMode(QListWidget.Adjust)
        lst.setMovement(QListWidget.Static)
        lst.setUniformItemSizes(True)
        lst.setIconSize(QSize(88, 88))
        lst.setGridSize(QSize(124, 128))
        lst.setWordWrap(True)
        lst.setAccessibleName(tr("Symbols"))
        rows = []
        for name in all_symbols():
            it = QListWidgetItem(title(name))
            it.setData(Qt.UserRole, name)
            it.setToolTip(title(name))
            lst.addItem(it)
            rows.append(it)
            if SYMBOL + name == now:
                lst.setCurrentItem(it)
        drawn = set()

        def draw_seen():
            """Pictures only for the symbols in view (drawing all 3436 at once takes seconds)."""
            view = lst.viewport().rect()
            for it in (lst.item(r) for r in range(lst.count())):   # (only what the search left in)
                if id(it) in drawn:
                    continue
                if lst.visualItemRect(it).intersects(view):
                    pm = pixmap(SYMBOL + it.data(Qt.UserRole), 88)
                    if pm is not None:
                        it.setIcon(QIcon(pm))
                    drawn.add(id(it))
        lst.verticalScrollBar().valueChanged.connect(lambda _: draw_seen())

        def find(text):
            words = text.lower().split()
            show_items(lst, rows, lambda it: all(w in it.text().lower() or w in it.data(Qt.UserRole) for w in words))
            QTimer.singleShot(0, draw_seen)
        search.textChanged.connect(find)
        lst.itemDoubleClicked.connect(lambda _: d.accept())
        lay.addWidget(search)
        lay.addWidget(lst, 1)
        lay.addWidget(label(tr("Mulberry Symbols, © Steve Lee, CC BY-SA 4.0"), "faint"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.resize(760, 620)
        QTimer.singleShot(0, draw_seen)
        if lst.currentItem() is not None:
            QTimer.singleShot(0, lambda: lst.scrollToItem(lst.currentItem()))
        d.draw_seen = draw_seen                 # (for checks)
        self.symbol_dialog = d
        if d.exec() == QDialog.Accepted and lst.currentItem() is not None:
            return SYMBOL + lst.currentItem().data(Qt.UserRole)
        return None

    def _pick_app(self):
        """A searchable list of installed programs (with icons) -> (desktop id, name, icon) or None."""
        from ..launch import apps
        d = QDialog(self)
        d.setWindowTitle(tr("Pick a program"))
        lay = QVBoxLayout(d)
        search = QLineEdit()
        search.setPlaceholderText(tr("search…"))
        lst = QListWidget()
        items = apps()
        for app_id, name, ic in items:
            it = QListWidgetItem(_icon(ic), name)
            it.setData(Qt.UserRole, (app_id, name, ic))
            lst.addItem(it)
        rows = [lst.item(k) for k in range(lst.count())]
        search.textChanged.connect(lambda t: show_items(lst, rows, lambda it: t.lower() in it.text().lower()))
        lst.itemDoubleClicked.connect(lambda _: d.accept())
        lay.addWidget(search)
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.resize(420, 520)
        if d.exec() == QDialog.Accepted and lst.currentItem() is not None:
            return tuple(lst.currentItem().data(Qt.UserRole))
        return None

    # --- pads ------------------------------------------------------------------------------------------
    def _name(self, title, start=""):
        name, ok = QInputDialog.getText(self, tr(title), tr("Name of the pad:"), text=start)
        name = name.strip()
        if not ok or not name:
            return None
        if name in self.pads:
            QMessageBox.information(self, tr(title), tr("A pad '%s' exists already.") % name)
            return None
        return name

    def _new(self):
        name = self._name("New pad")
        if name:
            self.pads[name] = pads.clean({"name": name, "cols": 3, "rows": 2, "select": list(pads.SELECT),
                                          "hold_s": pads.HOLD_S, "cells": [pads._cell("") for _ in range(6)]})
            self._save()
            self._fill(name)

    def _copy(self):
        p = self._pad()
        name = self._name("Copy pad", tr("%s copy") % p["name"]) if p else None
        if name:
            self.pads[name] = dict(copy.deepcopy(p), name=name)
            self._save()
            self._fill(name)

    def _import(self, path=None):
        """Boards from another AAC program (Open Board Format .obf / .obz: Asterics Grid, Cboard ...) as say pads."""
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        from .. import obf
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("Import a board"), str(Path.home()),
                                                  tr("Open Board Format (*.obf *.obz)"))
            if not path:
                return
        try:
            made, dropped = obf.load(path, taken=self.pads.keys())
        except ValueError as e:
            QMessageBox.warning(self, tr("Import a board"), tr("Could not import it: %s") % e)
            return
        for p in made:
            self.pads[p["name"]] = p
        self._save()
        self._fill(made[0]["name"] if made else None)
        self.note.setText(tr("Imported %d boards as pads (their words; pictures are left out).") % len(made)
                          + ((" " + tr("%d buttons did not fit (a very big board).") % dropped) if dropped else ""))

    def _delete(self):
        p = self._pad()
        if p and p["name"] not in pads.BUILTIN and sure(self, tr("Delete the pad '%s'?") % p["name"]):
            del self.pads[p["name"]]
            self._save()
            self._fill("Keyboard")

    def _reset(self):
        p = self._pad()
        if p and p["name"] in pads.BUILTIN:
            self.pads[p["name"]] = copy.deepcopy(pads.BUILTIN[p["name"]])
            self._save()
            self._show()

    def _bind(self):
        """A binding in the active profile: raise eyebrows twice opens/closes this pad."""
        p = self._pad()
        if p is None:
            return
        have = [b for b in self.store.get("bindings") if b["action"] == "pad" and b["keys"] == p["name"]]
        if not have:
            self.store.set("bindings", self.store.get("bindings") + [binding("Brows_Up_x2", "pad", p["name"])])
        self.note.setText(tr("Raise your eyebrows twice to open '%s' (change it on the Bindings page).") % p["name"])
