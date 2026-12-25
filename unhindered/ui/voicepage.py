"""Voice page: voice commands and sound gestures (voice.py). The microphone is only open while "Voice commands on" is
ticked (app setting voice_on). You add a command (a word in any language, or a sound) and say it TAKES times; the
app keeps only sound features of those takes. A recognised command is the trigger 'Say "..."' for the bindings."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget

from ..bindings import binding
from ..voice import SAY, TAKES
from ..i18n import current, tr
from . import theme
from .bindingspage import add_button
from .choices import az
from .widgets import Bar, FlowLayout, Page, Switch, check, combo, label, named, recording, sure


class VoicePage(Page):
    found = Signal(object)                      # what the sound system answered (asked in a thread)

    def __init__(self, store, app):
        super().__init__("Voice", "Say a word, or make a sound, to trigger an action: any language, any word. You "
                                  "record each command a few times; only sound features of those takes are kept "
                                  "(numbers, no audio). Everything stays on this computer.")
        self.store, self.app = store, app
        c = self.card("On / off")
        check(store, c, "voice_on", "Voice commands on",
              "uses the microphone while ticked (and only then); off = the microphone is not opened")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.mic = label("", None, wrap=True)   # (its whole name)
        h.addWidget(self.mic, 1)
        self.mic_btn = named(QPushButton(tr("Choose…")), tr("Choose a microphone"))
        self.mic_btn.setToolTip(tr("all microphones, with a bar for each that moves when it hears you; also a "
                                   "noise-reduced copy of one"))
        self.mic_btn.clicked.connect(self._choose_mic)
        h.addWidget(self.mic_btn)
        c.add(tr("Microphone"), row, None, tr("changing it restarts listening"))
        self.mic_names = {}
        store.changed.connect(lambda k: self._mic_shown() if k in ("voice_device", "*") else None)
        self._mics()
        # named choices, not a slider: a bare number ("1.30") was easily read as strict while it is the loosest
        choices = [(0.85, "strict: fewer wrong words, you repeat more often"), (1.0, "normal"),
                   (1.15, "loose: you repeat less, more wrong words")]
        cur = float(store.get("voice_strict"))
        if all(abs(cur - v) > 1e-6 for v, _ in choices):
            choices.append((cur, tr("custom: %.2f× (%s)") % (cur, tr("looser") if cur > 1 else tr("stricter"))))
        combo(store, c, "voice_strict", "Accepting words", [(v, t) for v, t in choices],
              "how close a word must be to your recordings. Changes at once.", float)
        check(store, c, "voice_diag", "Collect diagnostics",
              "while ticked, every sound the microphone picks up is written to a folder on this computer with what "
              "the app decided (fired or not, and why): the sound's features (numbers, no audio file; a rough sound "
              "could in theory be rebuilt from them), its length and loudness. For finding out why a word did or "
              "did not fire. Untick when done.")
        drow = QWidget()
        dh = QHBoxLayout(drow)
        dh.setContentsMargins(0, 0, 0, 0)
        self.diag_text = label("", "faint", wrap=True)
        dh.addWidget(self.diag_text, 1)
        forget = QPushButton(tr("Delete collected diagnostics"))
        forget.clicked.connect(self._forget_diag)
        dh.addWidget(forget)
        c.wide(drow)
        self.level = c.wide(Bar(12, tr("How loud the microphone hears it")))
        self.heard = c.wide(label("", "faint", wrap=True))
        c = self.card("Your commands", tr("Record: say it %d times, with a short pause in between, as you will say it "
                                          "later. Quiet room helps. In bindings they appear as 'Say \"...\"'.") % TAKES)
        self.list = QWidget()
        from PySide6.QtWidgets import QVBoxLayout
        self.rows = QVBoxLayout(self.list)
        self.rows.setContentsMargins(0, 0, 0, 0)
        c.wide(self.list)
        add = QWidget()
        h = QHBoxLayout(add)
        h.setContentsMargins(0, 0, 0, 0)
        self.word = named(QLineEdit(), tr("New command: what you say"))
        self.word.setPlaceholderText(tr("a word, or a name for a sound (e.g. 'tongue click')"))
        go = recording(QPushButton(tr("Add and record")))
        go.setObjectName("primary")
        go.clicked.connect(lambda: self._add(self.word.text().strip()))
        h.addWidget(self.word, 1)
        h.addWidget(go)
        c.wide(add)
        # words: typed, heard by a speech recogniser (no recording); wordcommands.py
        from ..wordcommands import installed, unavailable
        from .choices import LANGUAGE_NAMES, fill
        add = QWidget()
        h = QHBoxLayout(add)
        h.setContentsMargins(0, 0, 0, 0)
        self.phrase = named(QLineEdit(), tr("New command: words to say"))
        self.phrase.setPlaceholderText(tr("or words, without recording (e.g. 'open keyboard')"))
        have = installed()
        self.phrase_lang = fill(named(QComboBox(), tr("Language of the words")),
                                [(v, name) for v, name in LANGUAGE_NAMES if v in have], current())
        go = QPushButton(tr("Add words"))
        go.setToolTip(tr("a speech recogniser listens for exactly these words (on this computer); no recording "
                         "needed. Recorded sounds stay for anything that is not a word (a clack, a hum)."))
        go.clicked.connect(self._add_words)
        why = unavailable()
        for w in (self.phrase, self.phrase_lang, go):
            w.setEnabled(why is None)
        if why:
            self.phrase.setPlaceholderText(tr("words: not available (%s)") % why)
        h.addWidget(self.phrase, 1)
        h.addWidget(self.phrase_lang)
        h.addWidget(go)
        c.wide(add)
        self.status = c.wide(label("", None, wrap=True))
        store.changed.connect(lambda k: self._show_when_seen() if k in ("voice_on", "bindings", "*") else None)
        self._show_when_seen()

    def _mics(self):
        """Ask the sound system for the microphones' names in a thread (a sound server that hangs, for example on a
        broken USB sound device, must not freeze the window: its answers can take a minute)."""
        self.found.connect(self._fill)
        self._mic_shown()                       # (until the answer: the chosen one by its internal name)

        def ask():
            from .micdialog import ask_system
            try:
                got = ask_system()
            except Exception as e:              # (never a crash for a list)
                got = {"pulse": False, "sources": [], "headsets": [], "ns": False, "error": str(e)}
            try:
                self.found.emit(got)
            except RuntimeError:                # (the page is gone: the app quit meanwhile)
                pass
        import threading
        threading.Thread(target=ask, name="microphones", daemon=True).start()
        from . import busy
        busy.begin("microphones", tr("Asking the sound system for the microphones…"))

    def _fill(self, got):
        from . import busy
        busy.end("microphones")
        self.mic_names = dict(got["sources"])
        self._mic_shown(True)

    def _mic_shown(self, answered=None):
        """The chosen microphone's name on the page."""
        self._answered = answered or getattr(self, "_answered", False)
        cur = self.store.get("voice_device") or ""
        name = cur.removeprefix("pulse:")
        self.mic.setText(tr("The system's default microphone") if not cur else self.mic_names.get(cur) or (
            tr("%s (not connected)") % name if self._answered else name))

    def _choose_mic(self):
        from .micdialog import MicDialog
        d = MicDialog(self, self.store, self.store.get("voice_device") or "")
        ok = d.exec() == QDialog.Accepted
        if d.got is not None:
            self._fill(d.got)
        if ok:
            self.store.set("voice_device", d.value())
        elif d.got is not None and self.store.get("voice_device") not in ("", *self.mic_names) \
                and self.store.get("voice_device").endswith("unhindered_noise_reduced"):
            self.store.set("voice_device", "")  # (the noise-reduced one was removed: back to the default)
        d.deleteLater()

    def _forget_diag(self):
        import shutil
        from ..system import data_dir
        shutil.rmtree(data_dir() / "voice-diag", ignore_errors=True)
        v = self.app.voice if self.app is not None else None
        if v is not None and v.diag is not None:
            v.diag_n = 0                        # (a new folder is made when the next sound comes in)
        self.diag_text.setText(tr("Deleted."))

    def _commands(self):
        v = self.app.voice if self.app is not None else None
        if v is not None:
            return v.commands
        from ..voice import Commands
        return Commands()

    def _remove(self, name):
        """A command and its recordings, after asking."""
        if sure(self, tr("Remove the command \"%s\" and its recordings?") % name):
            self._commands().remove(name)
            self._show()

    def _show_when_seen(self):
        """The command rows now when the page is shown, else when it is next opened (each command's line is
        measured over all its takes: seconds with many recorded commands)."""
        self._stale = not self.isVisible()
        if not self._stale:
            self._show()

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_stale", False):      # (made just after the page appears: the switch itself stays quick)
            self._stale = False
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._show)

    def _show(self):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        from ..voice import OTHER
        cmds = self._commands()
        items = {n: c for n, c in cmds.items.items() if n != OTHER}
        lines = (cmds.known_lines() if items else {}) or {}
        if any(c["takes"] for c in items.values()) and not lines:   # (new or changed recordings: measured in a
                                                                    # thread, then shown)
            self._measure_lines(cmds)
        if not items:
            self.rows.addWidget(label(tr("No commands yet: add one below."), "faint"))
        other = cmds.items.get(OTHER)
        self.rows.addWidget(label(tr("Other words (never a command): %d takes. Record words that wrongly trigger a "
                                     "command, or a few everyday words: a sound closest to one of them does nothing.")
                                  % (len(other["takes"]) if other else 0), "faint", wrap=True))
        row = QWidget()
        h = FlowLayout(row)                     # (buttons wrap with large text)
        h.setContentsMargins(0, 0, 0, 0)
        more = recording(QPushButton(tr("Record 5 other words")))
        more.clicked.connect(lambda: self._record(OTHER))
        h.addWidget(more)
        if other:
            clear = QPushButton(tr("Forget them"))
            clear.clicked.connect(lambda: (self._commands().remove(OTHER), self._show()))
            h.addWidget(clear)
        self.rows.addWidget(row)
        if not items:
            return
        self.rows.addWidget(self._table(cmds, items, lines))

    def _measure_lines(self, cmds):
        """Each command's line compares every take with every other (about a second with many commands)."""
        if getattr(self, "_measuring", False):
            return
        self._measuring = True
        from . import busy

        def done(result):
            self._measuring = False
            if isinstance(result, Exception):   # (damaged recordings: the rows stay without their lines)
                print("unhindered: measuring the voice commands failed: %r" % result, flush=True)
                return
            self._show_when_seen()
        busy.run("voice lines", tr("Measuring your voice commands…"), cmds.lines, done)

    COLS = ("Command", "Does", "Recorded", "Accepting", "Held", "")

    def _does(self, name):
        """What saying it does: the actions of the bindings that use it (switched-off ones marked)."""
        from ..bindings import action_name, gestures_of
        from ..gesturenames import repeat_of
        from .bindingedit import count_text
        out = []
        for b in self.store.get("bindings"):
            times = [repeat_of(g)[1] for g in gestures_of(b["trigger"]) if repeat_of(g)[0] == SAY + name]
            if times and b["action"] in _actions():
                text = action_name(b["action"]) + (" (%s)" % b["keys"] if b.get("keys") else "")
                if times[0] > 1:                # ("clack" said twice in a row)
                    text = "%s: %s" % (count_text(times[0]), text)
                out.append(text if b.get("enabled", True) else tr("%s (off)") % text)
        return ", ".join(out) or tr("nothing yet")

    def _table(self, cmds, items, lines):
        """The commands as a table like the Bindings page's: one row per word, a column per setting."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem
        t = QTableWidget(len(items), len(self.COLS))
        t.setHorizontalHeaderLabels([tr(c) if c else "" for c in self.COLS])
        t.verticalHeader().setVisible(False)
        t.setSelectionMode(QTableWidget.NoSelection)
        t.setFocusPolicy(Qt.NoFocus)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setWordWrap(True)
        t.setAccessibleName(tr("Your commands"))
        hh = t.horizontalHeader()
        for i, mode in enumerate((QHeaderView.ResizeToContents, QHeaderView.Stretch, QHeaderView.ResizeToContents,
                                  QHeaderView.Interactive, QHeaderView.ResizeToContents,
                                  QHeaderView.ResizeToContents)):
            hh.setSectionResizeMode(i, mode)
        t.setColumnWidth(3, 150)
        hh.setMinimumSectionSize(40)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)     # (the page scrolls; the table shows every row)

        def cell(r, col, text, faint=False, tip=""):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemIsEnabled)
            if faint:
                from PySide6.QtGui import QColor
                item.setForeground(QColor(theme.FAINT))
            if tip:
                item.setToolTip(tip)
            t.setItem(r, col, item)
        for r, (name, c) in enumerate(sorted(items.items(), key=lambda x: az(x[0]))):
            cell(r, 0, '"%s"' % c["label"])
            does = self._does(name)
            cell(r, 1, does, tip=does)
            bind = add_button(self.store, binding(SAY + name, "recenter"), record=False)
            bind.setAccessibleName(tr("Add a binding: say \"%s\"") % c["label"])
            from ..wordcommands import LANGS
            got = [tr("%d takes") % len(c["takes"])] if c["takes"] else []
            if c.get("words"):
                got.append(tr('words: "%s" (%s)') % (c["words"], tr(LANGS.get(c.get("lang"), c.get("lang", "")))))
                from ..wordcommands import prepare
                unknown = prepare(c.get("lang") or "en", c["words"])[1]
                if unknown:
                    got.append(tr("⚠ not known: %s") % ", ".join(unknown))
            cell(r, 2, " · ".join(got), faint=True,
                 tip=(tr("line %.2f: how far a sound may be from your takes") % (lines[name] * cmds.strict_of(name))
                      if name in lines else tr("being measured…")) if c["takes"] else
                 tr("heard as words by the speech recogniser (no recording)"))
            if not c["takes"]:                  # (words only: no recording to be strict about, nothing to hold)
                rec = recording(QPushButton(tr("Record too")))
                rec.setToolTip(tr("record it as a sound as well: then either fires"))
                rec.setAccessibleName(tr("Record \"%s\" too") % c["label"])
                rec.clicked.connect(lambda _=False, n=name: self._record(n))
                rm = QPushButton("✕")
                rm.setAccessibleName(tr("Remove \"%s\"") % c["label"])
                rm.setToolTip(tr("remove this command"))
                rm.setObjectName("danger")
                rm.clicked.connect(lambda _=False, n=name: self._remove(n))
                t.setCellWidget(r, 5, _centred(bind, rec, rm))
                continue
            own = named(QComboBox(), tr("%s: accepting") % c["label"])     # this word's own strictness
            own.addItem(tr("as set above"), None)
            for v, txt in ((0.85, "strict"), (1.0, "normal"), (1.15, "loose")):
                own.addItem(tr(txt), v)
            if c.get("strict") is not None and own.findData(c["strict"]) < 0:
                own.addItem(tr("%.2f×") % c["strict"], c["strict"])
            own.setCurrentIndex(max(own.findData(c.get("strict")), 0))
            own.setToolTip(tr("how close to your recordings this word must be: strict if it fires on other sounds, "
                              "loose if you have to repeat it"))
            own.activated.connect(lambda _, n=name, b=own: (self._commands().set_strict(n, b.currentData()),
                                                            self._show()))
            t.setCellWidget(r, 3, _centred(own))
            hold = Switch()
            hold.setAccessibleName(tr("%s: can be held") % c["label"])
            hold.setToolTip(tr("for a steady sound (hum, hiss, whistle): on for as long as you keep making it, like "
                               "holding a button (e.g. drag, scroll). Needs a recording made with this version."))
            hold.setChecked(bool(c.get("hold")))
            hold.setEnabled(bool(c.get("shapes")))
            hold.toggled.connect(lambda on, n=name: self._commands().set_hold(n, on))
            t.setCellWidget(r, 4, _centred(hold))
            rec = recording(QPushButton(tr("Record again")))
            rec.setAccessibleName(tr("Record \"%s\" again") % c["label"])
            rec.clicked.connect(lambda _=False, n=name: self._record(n))
            rm = QPushButton("✕")
            rm.setAccessibleName(tr("Remove \"%s\"") % c["label"])
            rm.setToolTip(tr("remove this command (its recordings)"))
            rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, n=name: self._remove(n))
            t.setCellWidget(r, 5, _centred(bind, rec, rm))
        for r in range(t.rowCount()):
            t.setRowHeight(r, ROW_H)
        t.setFixedHeight(hh.sizeHint().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 4)
        return t

    def _add_words(self):
        from ..wordcommands import clean
        phrase = clean(self.phrase.text())
        if not phrase:
            return
        self.phrase.clear()
        lang = self.phrase_lang.currentData() or "en"
        self._commands().set_words(phrase, phrase, lang)
        from ..wordcommands import prepare
        unknown = prepare(lang, phrase)[1]
        self.status.setText(tr("Added the words \"%s\": say them to try (Last heard, above).") % phrase if not unknown
                            else tr("Added \"%s\", but the recogniser does not know %s: it will not hear that. Record it "
                                    "as a sound too (Record too), or use other words.") % (
                                        phrase, ", ".join('"%s"' % w for w in unknown)))
        self._show()

    def _add(self, word):
        if not word:
            return
        self.word.clear()
        self._record(word)

    def _record(self, name):
        v = self.app.voice if self.app is not None else None
        if v is None:
            self.status.setText(tr("Switch voice commands on first (the microphone is needed to record)."))
            return
        from ..voice import OTHER, TAKES
        from .voicerecord import RecordDialog
        d = RecordDialog(self, v, tr("a word that is not a command (a different one each time)") if name == OTHER
                         else name, TAKES)
        if d.exec() != QDialog.Accepted or d.result_takes() is None:
            self.status.setText(tr("Recording cancelled: nothing changed."))
            return
        self._store(name, *d.result_takes())

    def _store(self, name, takes, shapes):
        """Keep the recorded takes (other words add up)."""
        v = self.app.voice
        from ..voice import OTHER, odd_takes
        odd = 0
        if name == OTHER:                       # other words add up (any number of takes)
            old = v.commands.items.get(OTHER, {})
            v.commands.set_takes(OTHER, "other words", list(old.get("takes", [])) + list(takes),
                                 list(old.get("shapes", [])) + list(shapes), False)
        else:
            odd = len(odd_takes(takes))
            v.commands.set_takes(name, name, takes, shapes)
        text = tr("Recorded \"%s\".") % name
        if name != OTHER and odd:
            text += " " + tr("%d of the takes were much shorter or longer than the others (cut off, or two "
                             "sounds in one) and are left out. Record again if that keeps happening.") % odd
        self.status.setText(text)
        self._show()

    def live(self, snap):
        v = self.app.voice if self.app is not None else None
        if v is not None and v.diag is not None:
            self.diag_text.setText(tr("Collecting: %d sounds so far, in %s") % (v.diag_n, v.diag))
            self.diag_shown = True
        elif getattr(self, "diag_shown", False):
            self.diag_text.setText("")
            self.diag_shown = False
        if v is None:
            self.level.set(None)
            self.heard.setText(tr("Voice commands are off.") if not self.store.get("voice_on") else
                               tr("Microphone not available: %s") % getattr(self.app, "voice_error", ""))
            return
        self.level.set(min(max(v.seg.level / 40.0, 0.0), 1.0), [(12 / 40.0, theme.FAINT)],
                       theme.OK if v.seg.active else theme.ACCENT)
        asleep = bool(snap and snap.live and snap.live.get("voice_asleep"))
        if asleep:
            wake = [b["trigger"][4:] for b in self.store.get("bindings")
                    if b["action"] in ("voice_wake", "voice_toggle") and b["trigger"].startswith("Say:")]
            self.heard.setText(tr("Not listening to commands now (asleep): only %s wakes it.")
                               % (", ".join('"%s"' % w for w in wake) or tr("a wake binding")))
            return
        if v.error:
            self.heard.setText(tr("Error: %s") % v.error)
        elif v.last is not None:
            t, name, d = v.last[:3]
            item = v.commands.items.get(name) if name else None     # (it may have been removed since)
            dist = v.last[3] if len(v.last) > 3 else {}
            from ..voice import OTHER
            near = min((n for n in dist if n != OTHER), key=dist.get, default=None)
            lines = v.commands.known_lines() or {}     # (the listener measured them for this sound)
            label_ = item["label"] if item else name
            if name and d == float("inf"):      # (a word command: heard by the recogniser, no recording)
                text = tr("Last heard: \"%s\" (as words)") % label_
            elif name:
                text = tr("Last heard: \"%s\" (distance %.2f, line %.2f)") % (
                    label_, d, lines.get(name, 0.0) * v.commands.strict)
            elif near is not None and dist.get(OTHER, 9) < dist[near]:
                text = tr("Last sound: nearest an other word")
            elif near:
                text = tr("Last sound: not a command (nearest \"%s\" %.2f, its line %.2f)") % (
                    near, dist[near], lines.get(near, 0.0) * v.commands.strict)
            else:
                text = tr("Last sound: not one of your commands (closest distance %.2f)") % d
            self.heard.setText(text + self._words_line(v))


    @staticmethod
    def _words_line(v):
        """What the word recogniser heard in the last sound, and how sure it was (a word command that does not fire
        can be read off here: not heard as itself, or heard but not sure enough)."""
        got = getattr(v, "last_words", None)
        if not got or not v.last or abs(got[0] - v.last[0]) > 1.0:
            return ""
        from ..wordcommands import LANGS, MIN_CONF
        parts = []
        for lang, raw, conf, ok in got[1]:
            if not raw:
                continue
            parts.append(tr('"%s" (%s, sure %.2f, needs %.2f)') % (raw.replace("[unk]", "?"), tr(LANGS.get(lang, lang)),
                                                                min(conf) if conf else 0.0, MIN_CONF))
        return "\n" + tr("Words heard: %s") % "; ".join(parts) if parts else ""


ROW_H = 44     # a table row: the controls' height and some room


def _centred(*widgets):
    """Controls side by side in a table cell, at their own height in the middle of the row."""
    from PySide6.QtCore import Qt
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(6, 0, 6, 0)
    for w in widgets:
        h.addWidget(w, 0, Qt.AlignVCenter)
    return box


def _actions():
    from ..bindings import ACTIONS
    return ACTIONS
