"""Profiles page: switch, save as, rename, delete, export and import profiles."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QTableWidget, QVBoxLayout, QWidget)

from ..config import delete_profile, profiles
from ..i18n import tr
from .widgets import FlowLayout, Page, label, named, show_items, sure


def fuzzy(query, text):
    """Search: every word of the query in the text, each either as is or with its letters in order ("chrm" finds
    "Chromium")."""
    t = text.lower()
    for word in query.lower().split():
        if word in t:
            continue
        pos = 0
        for ch in word:
            pos = t.find(ch, pos) + 1
            if pos == 0:
                return False
    return True


class ProfilesPage(Page):
    open_found = Signal(object)                 # the programs with a window open (asked in a thread)

    def __init__(self, store, on_switch, app=None):
        super().__init__("Profiles", "A profile holds all settings and bindings (not the camera, output and "
                                     "calibration). E.g. one for the desktop, one per game. Changes are saved "
                                     "to the active profile at once.")
        self.store, self.on_switch, self.app = store, on_switch, app
        self._open, self._asking, self._installed = [], False, (None, [])
        self.open_found.connect(self._got_open)
        c = self.card(None)
        self.list = QListWidget()
        self.list.setMinimumHeight(200)
        c.wide(self.list)
        bar = QWidget()
        h = FlowLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        for text, fn, name in (("Use this profile", self._use, "primary"), ("New profile…", self._new, None),
                               ("Save current as new…", self._save_as, None),
                               ("Export…", self._export, None), ("Import…", self._import, None),
                               ("Delete", self._delete, "danger")):
            b = QPushButton(tr(text))
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch(1)
        c.wide(bar)
        self._programs_card()
        store.changed.connect(lambda k: self.refresh() if k in ("profile", "*") else None)
        store.changed.connect(lambda k: self.refresh_programs() if k in ("program_profiles", "program_switch", "*")
                              else None)
        self.refresh()
        self.refresh_programs()

    # -- a profile per program --------------------------------------------------------------------------------
    def _programs_card(self):
        c = self.card("Per program", "When a program comes to the front, its profile is used (e.g. Anki: kiss = "
                                     "show the answer); a program without one gets your own profile back. A profile "
                                     "you pick yourself stays until you switch programs.")
        self.switch = QCheckBox(tr("Switch profile by the program in front"))
        self.switch.toggled.connect(lambda v: self.store.set("program_switch", bool(v)))
        c.wide(self.switch)
        self.rules = QTableWidget(0, 4)
        self.rules.setHorizontalHeaderLabels([tr("Program"), tr("Window title"), tr("Profile"), ""])
        self.rules.verticalHeader().setVisible(False)
        self.rules.setSelectionMode(QTableWidget.NoSelection)
        self.rules.setFocusPolicy(Qt.NoFocus)
        hh = self.rules.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)     # (wide enough for its button: set per row)
        self.rules.setMinimumHeight(150)
        c.wide(self.rules)
        bar = QWidget()
        h = FlowLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        pick = QPushButton(tr("Pick…"))
        pick.setToolTip(tr("search the open windows and the installed programs"))
        pick.clicked.connect(self._pick)
        self.new_program = named(self._program_box(None), tr("New rule: program"))
        self.new_program.lineEdit().setPlaceholderText(tr("program (any)"))
        self.new_title = named(self._title_field(""), tr("New rule: window title"))
        self.new_profile = named(QComboBox(), tr("New rule: profile"))
        add = QPushButton(tr("+ Add"))
        add.setObjectName("primary")
        add.clicked.connect(self._add_rule)
        h.addWidget(pick)
        h.addWidget(self.new_program)
        h.addWidget(self.new_title)
        h.addWidget(QLabel("→"))
        h.addWidget(self.new_profile)
        h.addWidget(add)
        c.wide(bar)
        hint = label("Program: matched by its own name, never by a window title (wildcards: libreoffice-*). Window "
                     "title: the title contains this text, or fits a pattern with * and ? (\"* - YouTube*\"); with a "
                     "program too, both must fit (Firefox showing YouTube). Rules with a title go first.",
                     "faint", wrap=True)
        c.wide(hint)

    def _rules(self):
        from ..programprofiles import rules
        return rules(self.store.cfg)

    def _set_rules(self, r):
        from ..programprofiles import dump
        self.store.set("program_profiles", dump(r) if r else "")

    def _choices(self):
        """[(shown, icon, rule part {"name", "match"})]: the open programs ("(open)", as last asked: _ask_open),
        then the installed ones (with their icons: kept while the menu entries stay the same)."""
        from ..launch import app_entries
        from ..programprofiles import match, names_of_app
        from .padspage import _icon
        entries = app_entries()
        if self._installed[0] != entries:
            self._installed = (entries, [(a, names_of_app(a), _icon(a["icon"])) for a in entries])
        installed = [(a, m) for a, m, _ in self._installed[1]]
        icons = {a["id"]: i for a, _, i in self._installed[1]}
        out = []
        for names in self._open:
            if "unhindered" in names:
                continue
            app = next((a for a, m in installed if match([{"match": m, "profile": "x"}], names)), None)
            shown = app["name"] if app else names[-1]
            part = {"name": shown, "match": names_of_app(app) if app else [names[-1]]}
            if any(p["match"] == part["match"] for _, _, p in out):
                continue                        # (a program with several kinds of window: once)
            out.append((tr("%s (open)") % shown, icons[app["id"]] if app else None, part))
        for a, m in installed:
            if m:
                out.append((a["name"], icons[a["id"]], {"name": a["name"], "match": m}))
        return out

    def _ask_open(self):
        """Ask the desktop for the open programs in a thread (one call per window: 0.15 s with 23 windows, more on
        Wayland); the lists follow when the answer comes (_got_open)."""
        if self._asking:
            return
        self._asking = True

        def ask():
            from ..system import open_programs
            try:
                got = open_programs()
            except Exception:                   # (never a crash for a list)
                got = []
            try:
                self.open_found.emit(got)
            except RuntimeError:                # (the page is gone: the app quit meanwhile)
                pass
        import threading
        threading.Thread(target=ask, name="open programs", daemon=True).start()
        from . import busy
        busy.begin("open programs", tr("Looking at the open windows…"))

    def _got_open(self, got):
        self._asking = False
        from . import busy
        busy.end("open programs")
        if got != self._open:
            self._open = got
            self.refresh_programs()

    def _program_box(self, rule):
        """An editable, searchable program list; rule: the rule shown (kept as the first entry)."""
        from PySide6.QtWidgets import QCompleter
        box = QComboBox()
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.NoInsert)
        box.setMaxVisibleItems(20)
        box.setMinimumWidth(220)
        if rule is not None:
            box.addItem(rule["name"], {"name": rule["name"], "match": rule["match"]})
        for shown, icon, part in getattr(self, "_program_list", []):
            if rule is not None and part["match"] == rule["match"]:
                continue
            box.addItem(shown, part)
            if icon is not None:
                box.setItemIcon(box.count() - 1, icon)
        comp = box.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        box.setCurrentIndex(0 if rule is not None else -1)
        return box

    @staticmethod
    def _title_field(text):
        f = QLineEdit(text)
        f.setPlaceholderText(tr("window title (any)"))
        f.setToolTip(tr("the title contains this text, or fits a pattern with * and ?"))
        return f

    def _pick(self):
        """A searchable list (letters in order are enough: "chrm" finds Chromium) of the open windows (program and
        title) and the installed programs; the choice fills in the new rule's program (and title)."""
        from .padspage import _icon
        from ..launch import app_entries
        from ..programprofiles import match, names_of_app
        from ..system import open_windows
        if getattr(self, "app", None) is not None and hasattr(self.app, "_front_watch"):
            self.app._front_watch()             # (Wayland: the open windows come from the accessibility interface)
        installed = [(a, names_of_app(a)) for a in app_entries()]
        items = []
        for names, title in open_windows():
            if "unhindered" in names:
                continue
            app = next((a for a, m in installed if match([{"match": m, "profile": "x"}], names)), None)
            shown = app["name"] if app else names[-1]
            items.append(("%s — %s" % (shown, title) if title else shown, _icon(app["icon"]) if app else None,
                          {"name": shown, "match": names_of_app(app) if app else [names[-1]]}, title))
        for a, m in installed:
            if m:
                items.append((a["name"], _icon(a["icon"]), {"name": a["name"], "match": m}, ""))
        d = QDialog(self)
        d.setWindowTitle(tr("Pick a program or window"))
        lay = QVBoxLayout(d)
        search = QLineEdit()
        search.setPlaceholderText(tr("search… (letters in order are enough)"))
        lst = QListWidget()
        for shown, icon, part, title in items:
            it = QListWidgetItem(shown)
            if icon is not None:
                it.setIcon(icon)
            it.setData(Qt.UserRole, (part, title))
            lst.addItem(it)
        rows = [lst.item(k) for k in range(lst.count())]
        search.textChanged.connect(lambda t: show_items(lst, rows, lambda it: fuzzy(t, it.text())))
        lst.itemDoubleClicked.connect(lambda _: d.accept())
        lay.addWidget(search)
        lay.addWidget(lst)
        lay.addWidget(label("Open windows come first, with their titles: pick one to fill in the title too, then "
                            "shorten it (e.g. to the site's name).", "faint", wrap=True))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.resize(560, 560)
        if d.exec() == QDialog.Accepted and lst.currentItem() is not None:
            part, title = lst.currentItem().data(Qt.UserRole)
            i = self.new_program.findText(part["name"])
            if i < 0:
                self.new_program.addItem(part["name"], part)
                i = self.new_program.count() - 1
            self.new_program.setItemData(i, part)
            self.new_program.setCurrentIndex(i)
            self.new_title.setText(title)

    @staticmethod
    def _picked(box):
        """The rule part {"name", "match"} chosen or typed in a program box (None when empty)."""
        text = box.currentText().strip()
        i = box.findText(text, Qt.MatchFixedString)
        if i >= 0 and box.itemData(i):
            return dict(box.itemData(i))
        return {"name": text, "match": [text.lower()]} if text else None

    def refresh_programs(self):
        names = profiles() or [self.store.get("profile")]
        self._program_list = self._choices() if self.isVisible() else getattr(self, "_program_list", [])
        self.switch.blockSignals(True)
        self.switch.setChecked(bool(self.store.get("program_switch")))
        self.switch.blockSignals(False)
        r = self._rules()
        self.rules.setRowCount(len(r))
        for i, rule in enumerate(r):
            prog = named(self._program_box(rule if rule["match"] else None), tr("Rule %d: program") % (i + 1))
            prog.lineEdit().setPlaceholderText(tr("program (any)"))
            prog.activated.connect(lambda _, i=i, b=prog: self._edit_rule(i, program=self._picked(b) or {}))
            prog.lineEdit().editingFinished.connect(
                lambda i=i, b=prog: self._edit_rule(i, program=self._picked(b) or {}))
            self.rules.setCellWidget(i, 0, prog)
            title = named(self._title_field(rule.get("title", "")), tr("Rule %d: window title") % (i + 1))
            title.editingFinished.connect(lambda i=i, f=title: self._edit_rule(i, title=f.text().strip()))
            self.rules.setCellWidget(i, 1, title)
            box = named(QComboBox(), tr("Rule %d: profile") % (i + 1))
            for n in names:
                box.addItem(n, n)
            if rule["profile"] not in names:    # (deleted meanwhile: shown, not used)
                box.addItem(tr("%s (missing)") % rule["profile"], rule["profile"])
            box.setCurrentIndex(max(box.findData(rule["profile"]), 0))
            box.activated.connect(lambda _, i=i, b=box: self._edit_rule(i, profile=b.currentData()))
            self.rules.setCellWidget(i, 2, box)
            rm = named(QPushButton(tr("Remove")), tr("Rule %d: remove") % (i + 1))
            rm.setObjectName("danger")
            rm.setToolTip(tr("remove this program's profile"))
            rm.clicked.connect(lambda _=False, i=i: self._edit_rule(i, remove=True))
            rm.setMinimumWidth(rm.sizeHint().width())
            self.rules.setColumnWidth(3, max(self.rules.columnWidth(3), rm.sizeHint().width() + 12))
            self.rules.setCellWidget(i, 3, rm)
            self.rules.setRowHeight(i, 40)
        current = self.new_profile.currentData()
        self.new_profile.clear()
        for n in names:
            self.new_profile.addItem(n, n)
        self.new_profile.setCurrentIndex(max(self.new_profile.findData(current), 0))
        text = self.new_program.currentText()
        self.new_program.clear()
        for shown, icon, part in self._program_list:
            self.new_program.addItem(shown, part)
            if icon is not None:
                self.new_program.setItemIcon(self.new_program.count() - 1, icon)
        self.new_program.setCurrentIndex(-1)
        self.new_program.setEditText(text)

    def _edit_rule(self, i, program=None, profile=None, remove=False, title=None):
        """program {} = any program; a rule keeps at least a program or a title."""
        r = self._rules()
        if i >= len(r):
            return
        if remove:
            del r[i]
        elif program is not None:
            match = program.get("match", [])
            if match == r[i]["match"] or not (match or r[i]["title"]):
                return
            r[i].update(name=program.get("name", ""), match=match)
        elif title is not None:
            if title == r[i]["title"] or not (title or r[i]["match"]):
                return
            r[i]["title"] = title
        elif profile is not None:
            if profile == r[i]["profile"]:
                return
            r[i]["profile"] = profile
        else:
            return
        self._set_rules(r)

    def _add_rule(self):
        program, profile = self._picked(self.new_program) or {"name": "", "match": []}, self.new_profile.currentData()
        title = self.new_title.text().strip()
        if not ((program["match"] or title) and profile):
            return
        r = [x for x in self._rules() if (x["match"], x["title"]) != (program["match"], title)]
        self._set_rules(r + [dict(program, title=title, profile=profile)])
        self.new_program.setEditText("")
        self.new_title.clear()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_programs()                 # (the open programs as last known, then as they are now)
        if getattr(self, "app", None) is not None and hasattr(self.app, "_front_watch"):
            self.app._front_watch()             # (Wayland: the open windows come from the accessibility interface)
        self._ask_open()

    def refresh(self):
        self.list.clear()
        for name in profiles() or [self.store.get("profile")]:
            own = self.store.base_profile       # (set while a program's own profile is in use)
            self.list.addItem(name + (tr("   (active)") if name == self.store.get("profile") else "")
                              + (tr("   (your own)") if own and name == own else ""))
            self.list.item(self.list.count() - 1).setData(Qt.UserRole, name)   # the name itself (the text is translated)

    def _selected(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None     # (not the shown text: "(active)" is translated)

    def _use(self):
        name = self._selected()
        if name:
            self.on_switch(name)

    def _new(self):
        """A fresh profile with the default settings (Save current as new… copies the current ones instead)."""
        name, ok = QInputDialog.getText(self, tr("New profile"), tr("Name of the new profile (default settings):"))
        if not (ok and name.strip()):
            return
        from ..config import new_profile, safe_name
        if safe_name(name) in profiles():
            QMessageBox.information(self, tr("Profiles"), tr("A profile '%s' exists already: pick another name.")
                                    % safe_name(name))
            return
        self.store.save()
        self.on_switch(new_profile(name))

    def _save_as(self):
        name, ok = QInputDialog.getText(self, tr("Save profile"), tr("Name of the new profile:"))
        if not (ok and name.strip()):
            return
        from ..config import safe_name, save_profile_as
        name = safe_name(name)                  # the file name; also what is shown and stored
        if name in profiles() and QMessageBox.question(
                self, tr("Profiles"), tr("A profile '%s' exists. Replace it with the current settings?") % name) != QMessageBox.Yes:
            return
        self.store.save()
        save_profile_as(self.store.cfg, name)
        self.on_switch(name)

    def _export(self):
        """Copy the selected profile to a file (backup, or to give to someone)."""
        from PySide6.QtWidgets import QFileDialog
        from ..config import profile_path
        name = self._selected()
        if not name:
            return
        self.store.save()
        path, _ = QFileDialog.getSaveFileName(self, tr("Export profile"), str(Path.home() / (name + ".toml")),
                                              "Profiles (*.toml)")
        if path:
            Path(path).write_text(profile_path(name).read_text())

    def _import(self):
        from PySide6.QtWidgets import QFileDialog
        from ..config import import_profile, safe_name
        path, _ = QFileDialog.getOpenFileName(self, tr("Import profile"), str(Path.home()), "Profiles (*.toml)")
        if not path:
            return
        if safe_name(Path(path).stem) in profiles() and QMessageBox.question(
                self, tr("Profiles"), tr("A profile '%s' exists. Replace it?") % safe_name(Path(path).stem)) != QMessageBox.Yes:
            return
        try:
            name, off = import_profile(path)
        except ValueError as e:
            QMessageBox.warning(self, tr("Profiles"), str(e))
            return
        self.refresh()
        text = tr("Imported as '%s'. Select it and press 'Use this profile'.") % name
        if off:
            text += "\n\n" + tr("%d bindings that run a command, start a program or type text are switched off: look "
                                "at them on the Bindings page and switch on the ones you trust.") % off
        QMessageBox.information(self, tr("Profiles"), text)

    def _delete(self):
        name = self._selected()
        if not name:
            return
        own = getattr(getattr(self.app, "programs", None), "base", None)
        if name in (self.store.get("profile"), own):
            QMessageBox.information(self, tr("Profiles"), tr("This profile is in use; switch to another one first."))
            return
        if sure(self, tr("Delete the profile '%s'?") % name):
            delete_profile(name)
            self.refresh()

    def live(self, snap):
        pass
