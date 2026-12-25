"""Choosing a microphone: every microphone with its whole name and a bar that moves when it hears you, and the
noise-reduced copy of one (make, remove). The microphones are open only while this window is; nothing is kept."""
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QPushButton,
                               QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from .. import miclevels
from ..i18n import tr
from . import busy, theme
from .widgets import Bar, label, named, recording

LOW_DB, HIGH_DB = -70.0, -15.0          # the bar's ends
GATE_LOW, GATE_HIGH = -80.0, 0.0        # the mute line's bar: its ends (left of GATE_LOW: the line is off)
GATE_OFF_AT = 0.03                      # dragged into the bar's first 3%: off (nothing muted)
TOO_LOUD_DB = -3.0                      # the voice after "Louder" above this: rounded off at the top, sounds rough


class GateMeter(Bar):
    """How loud the cleaned sound is now, with the mute line on it: sounds left of the line are left out. The line is
    dragged (or moved with the arrow keys); dragged to the far left it is off. Shown quiet (left) .. loud (right) with
    words under it, so nobody needs to know that 0 dB is the loudest and -30 dB is quieter than -20 dB."""

    def __init__(self, store, key, off_db):
        super().__init__(44)
        self.store, self.key, self.off_db, self.db = store, key, off_db, None
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tr("Mute sounds quieter than the line"))
        self.setToolTip(tr("drag the line: sounds left of it (quieter) are muted. All the way left: nothing is muted"))
        store.changed.connect(lambda k: (self._describe(), self.update()) if k in (key, "*") else None)
        self._describe()

    @staticmethod
    def _x(db):
        return min(max((db - GATE_LOW) / (GATE_HIGH - GATE_LOW), 0.0), 1.0)

    def gate(self):
        return float(self.store.get(self.key))

    def off(self):
        return self.gate() < GATE_LOW

    def show_level(self, db, gets_through):
        self.db = db
        self.set(None if db is None else self._x(db), (), theme.OK if gets_through else theme.EDGE)
        self._describe()

    def _describe(self):
        line = tr("off: nothing is muted") if self.off() else tr("the line at %d dB") % round(self.gate())
        now = "" if self.db is None else tr("now %d dB") % round(self.db) + ". "
        self.setAccessibleDescription(now + line + ". " + tr("Left and right arrows move the line"))

    def _set_x(self, x):
        v = self.off_db if x < GATE_OFF_AT else round(GATE_LOW + x * (GATE_HIGH - GATE_LOW))
        self.store.set(self.key, float(v))

    def mousePressEvent(self, e):
        self._set_x(e.position().x() / max(self.width(), 1))

    def mouseMoveEvent(self, e):
        self._set_x(min(max(e.position().x() / max(self.width(), 1), 0.0), 1.0))

    def keyPressEvent(self, e):
        step = 5 if e.modifiers() & Qt.ShiftModifier else 1
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            if self.off():                      # (from off: the right arrow puts the line at the bar's start)
                g = GATE_LOW if e.key() == Qt.Key_Right else self.off_db
            else:
                g = self.gate() + (step if e.key() == Qt.Key_Right else -step)
            self.store.set(self.key, float(self.off_db if g < GATE_LOW else min(g, GATE_HIGH)))
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bar = h - 18                            # (under it: the words)
        p.fillRect(0, 0, w, bar, QColor(theme.PANEL))
        gx = 0 if self.off() else int(w * self._x(self.gate()))
        if gx:                                  # the muted part: hatched
            p.fillRect(0, 0, gx, bar, QColor(theme.EDGE).darker(160) if theme.LOOK != "light" else QColor("#d8dce0"))
            p.setPen(QPen(QColor(theme.EDGE), 1))
            for x in range(-bar, gx, 8):
                p.drawLine(max(x, 0), bar - max(0, -x) if x < 0 else bar, min(x + bar, gx), max(0, bar - (gx - x)) if
                           x + bar > gx else 0)
        if self.value is not None:
            p.fillRect(0, 5, int(w * self.value), bar - 10, QColor(self.colour))
        p.setPen(QColor(theme.EDGE))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, w - 1, bar - 1)
        if gx:                                  # the line itself, with a handle
            col = QColor(theme.FOCUS if self.hasFocus() else theme.WARN)
            p.fillRect(gx - 1, 0, 3, bar, col)
            p.setPen(QPen(QColor(theme.BG), 1.5))
            p.setBrush(col)
            p.drawEllipse(QPointF(gx, bar / 2), 6, 6)
        elif self.hasFocus():
            p.fillRect(0, 0, 3, bar, QColor(theme.FOCUS))
        p.setPen(QColor(theme.FAINT))
        f = p.font()
        f.setPointSizeF(max(f.pointSizeF() * 0.85, 7))
        p.setFont(f)
        for db, words in ((-60, tr("quiet room")), (-32, tr("talking")), (-12, tr("loud"))):
            x = int(w * self._x(db))
            p.drawText(x - 60, bar + 2, 120, 16, Qt.AlignHCenter | Qt.AlignTop, words)


def ask_system():
    """The microphones, the headsets connected without theirs and the noise-reduced one, from the sound system (can
    take long: call it in a thread)."""
    from ..cleanmic import CLEAN, inside
    from ..system import NS_SOURCE, headsets_without_mic, sound_sources
    if inside():
        mine = [("pulse:" + NS_SOURCE, tr("Microphone, noise reduced (only in Unhindered)"))] if CLEAN.running else []
        return {"pulse": False, "sources": _inputs() + mine, "headsets": [],
                "master": (CLEAN.master or tr("The system's default microphone")) if CLEAN.running else None}
    sources = [("pulse:" + n, d) for n, d in sound_sources()]
    return {"pulse": bool(sources), "sources": sources or _inputs(), "headsets": headsets_without_mic(),
            "master": CLEAN.master if CLEAN.running else None}


def _inputs():
    """PortAudio's microphones by name (where there is no sound system to ask; nothing is opened)."""
    try:
        import sounddevice as sd
        names, api = [], next((i for i, a in enumerate(sd.query_hostapis()) if "WASAPI" in a["name"]), None)
        for d in sd.query_devices():            # (Windows: each once, from the interface that knows the whole name)
            if d["max_input_channels"] > 0 and api in (None, d["hostapi"]) and d["name"] not in names:
                names.append(d["name"])
        return [(n, n) for n in names]
    except Exception:                           # no PortAudio: only the default
        return []


class MicDialog(QDialog):
    """value(): the microphone picked (voice_device). got: the sound system's answer when already known."""

    def __init__(self, parent, store, current="", got=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("Choose a microphone"))
        self.setMinimumSize(760, 460)
        self.current, self.meters, self.rows, self.got = current, {}, {}, None
        self.over = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(label("Choose a microphone", "title"))
        lay.addWidget(label("Say something: the bars of the microphones that hear you move. They are open only while "
                            "this window is, and nothing is recorded.", "help", wrap=True))
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QScrollArea.NoFrame)
        lay.addWidget(self.area, 1)
        self.note = label("", "faint", wrap=True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Use this microphone"), QDialogButtonBox.AcceptRole)
        self.ok.setObjectName("primary")
        again = bb.addButton(tr("Look again"), QDialogButtonBox.ActionRole)
        again.setToolTip(tr("look again (after connecting a headset)"))
        again.setAutoDefault(False)
        again.clicked.connect(self.ask)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.finished.connect(lambda _: self._end())
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._levels)
        self.timer.start()
        if got is not None:
            self._fill(got)
        else:
            self.ask()

    def value(self):
        return next((v for v, r in self.rows.items() if r["pick"].isChecked()), self.current)

    def ask(self):
        self.note.setText(tr("Asking the sound system for the microphones…"))
        busy.run("microphones", tr("Asking the sound system for the microphones…"), ask_system, self._answer)

    def _answer(self, got):
        if self.over:
            return
        if isinstance(got, Exception):
            self.note.setText(str(got))
            return
        self.note.setText("")
        if self.rows:
            self.current = self.value()
        self._fill(got)

    def _fill(self, got):
        from .. import cleanmic
        from ..system import NS_SOURCE
        alone = cleanmic.inside()               # (a cleaned microphone for this app only)
        can = (got["pulse"] or alone) and cleanmic.available()
        self.got = got
        self._stop_meters()
        ns_name = "pulse:" + NS_SOURCE
        choices = [("", tr("The system's default microphone"))] + got["sources"]
        if self.current not in [v for v, _ in choices]:
            choices.append((self.current, tr("%s (not connected)") % self.current.removeprefix("pulse:")))
        names = dict(choices)
        box = QWidget()
        grid = QGridLayout(box)
        grid.setColumnStretch(0, 1)
        grid.setVerticalSpacing(4)
        self.rows, r = {}, 0
        self.group = QButtonGroup(box)          # (each button sits in a row of its own: one pick over all rows)
        for value, name in choices:
            pick = QRadioButton()
            pick.setAccessibleName(name)
            self.group.addButton(pick)
            pick.setChecked(value == self.current)
            words = label(name, None, wrap=True)        # (the whole name, on more lines when it is long)
            words.mousePressEvent = lambda e, p=pick: p.setChecked(True)
            head = QWidget()
            h = QHBoxLayout(head)
            h.setContentsMargins(0, 6, 0, 0)
            h.addWidget(pick)
            h.addWidget(words, 1)
            grid.addWidget(head, r, 0)
            bar = Bar(16)
            bar.setAccessibleName(tr("How loud: %s") % name)
            grid.addWidget(bar, r, 1)
            hears = label("", "faint")
            hears.setMinimumWidth(110)
            grid.addWidget(hears, r, 2)
            if can and value and value in dict(got["sources"]):
                mine = value == ns_name
                if mine:
                    tune = named(QPushButton(tr("Settings…")), "%s: %s" % (name, tr("Settings…")))
                    tune.setAutoDefault(False)
                    tune.clicked.connect(self._settings)
                    grid.addWidget(tune, r, 3)
                    r += 1
                b = QPushButton(tr("Remove") if mine else tr("Take the noise out") if alone
                                else tr("Make a noise-reduced copy"))
                named(b, "%s: %s" % (name, b.text()))
                b.setAutoDefault(False)
                b.setToolTip(tr("Takes the noise out of this microphone's sound for Unhindered itself (voice commands, "
                                "dictation). Other programs keep hearing the microphone as it is: a microphone they "
                                "can pick too needs a driver on Windows.") if alone else
                             tr("Takes the noise out of this microphone's sound, on this computer. The copy is a "
                                "microphone of its own that other programs (Teams ...) can pick too, while Unhindered "
                                "runs."))
                b.clicked.connect(self._remove_ns if mine else lambda _=False, v=value: self._make_ns(v))
                grid.addWidget(b, r, 3)
                if mine:
                    b.setObjectName("danger")
                    b.setToolTip("")
                    if got.get("master"):
                        grid.addWidget(label(tr("made from: %s") % names.get("pulse:" + got["master"], got["master"]),
                                             "faint", wrap=True), r, 0, 1, 3)
            self.rows[value] = {"pick": pick, "bar": bar, "hears": hears}
            r += 1
        for card, name, profile in got["headsets"]:
            grid.addWidget(label(tr("%s is connected for music only: in that mode it has no microphone. Its headset "
                                    "mode has one (music then sounds worse until you switch back in the sound "
                                    "settings).") % name, "faint", wrap=True), r, 0, 1, 3)
            b = named(QPushButton(tr("Use its microphone")), "%s: %s" % (name, tr("Use its microphone")))
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, c=card, n=name, p=profile: self._headset(c, n, p))
            grid.addWidget(b, r, 3)
            r += 1
        grid.setRowStretch(r, 1)
        self.area.setWidget(box)
        known = {""} | {v for v, _ in got["sources"]}
        self.meters = {v: miclevels.Meter(v, got["pulse"]) for v in self.rows if v in known}

    def _levels(self):
        for value, m in self.meters.items():
            row = self.rows[value]
            if m.error:
                row["hears"].setText(tr("no sound"))
                row["hears"].setToolTip(m.error)
                row["bar"].set(None)
                continue
            hears = m.hears()
            if m.level is not None:
                row["bar"].set((m.level - LOW_DB) / (HIGH_DB - LOW_DB), colour=theme.OK if hears else theme.ACCENT)
            row["hears"].setText("● " + tr("hears you") if hears else "")

    # -- the noise-reduced copy, headsets --------------------------------------------------------------------------
    def _work(self, words, work, failed, wait_ms, done=None):
        """A change to the sound system in a thread, then the list again once it had time to appear."""
        self.note.setText(words)

        def then(err):
            if self.over:
                return
            if err:
                self.note.setText(failed % err)
                return
            if done is not None:
                done()
            QTimer.singleShot(wait_ms, lambda: None if self.over else self.ask())
        busy.run("microphone change", words, work, then)

    def _make_ns(self, value):
        from .. import cleanmic
        from ..system import NS_SOURCE
        master = value.removeprefix("pulse:")
        values = cleanmic.settings(self.store.cfg)

        def done():
            self.current = "pulse:" + NS_SOURCE         # (made to be used: picked when it is in the list)
            self.group.setExclusive(False)
            for r in self.rows.values():
                r["pick"].setChecked(False)
            self.store.set("mic_clean_master", master)  # (made again at the next start)
            self.store.set("mic_clean", True)
        self._work(tr("Making a noise-reduced copy…"), lambda: cleanmic.CLEAN.start(master, values),
                   tr("Could not make it: %s"), 1000, done)

    def _remove_ns(self):
        from .. import cleanmic
        from ..system import NS_SOURCE

        def done():
            self.store.set("mic_clean", False)
            if self.value() == "pulse:" + NS_SOURCE:
                self.rows[""]["pick"].setChecked(True)
        self._work(tr("Removing it…"), cleanmic.CLEAN.stop, tr("Could not remove it: %s"), 1000, done)

    def _settings(self):
        d = CleanSettings(self, self.store)
        d.exec()
        d.deleteLater()

    def _headset(self, card, name, profile):
        from ..system import use_headset_mic
        self._work(tr("Switching the headset…"), lambda: None if use_headset_mic(card, profile) else name,
                   tr("Could not switch %s to headset mode."), 1500)      # (the new microphone takes a moment)

    def _stop_meters(self):
        for m in self.meters.values():
            m.close()
        self.meters = {}

    def _end(self):
        self.over = True
        self.timer.stop()
        self._stop_meters()


class CleanSettings(QDialog):
    """The noise-reduced microphone's settings, heard at once by whatever uses it; with a try-out: a few seconds
    recorded in memory, played as they were and cleaned with the settings as they are now."""
    TRY_S = 5

    def __init__(self, parent, store):
        super().__init__(parent)
        from ..cleanmic import ALL, CLEAN, OFF_DB, RANGE_DB
        from .widgets import Card, combo, slider
        self.setWindowTitle(tr("Noise reduction"))
        self.setMinimumSize(700, 420)
        self.resize(940, 640)
        self.store, self.taken, self.player, self.over = store, None, None, False
        whole = QVBoxLayout(self)
        whole.setContentsMargins(20, 18, 20, 16)
        whole.setSpacing(12)
        area = QScrollArea()                    # (a small screen or big letters: scrolled, not squeezed)
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(12)
        area.setWidget(inner)
        whole.addWidget(area, 1)
        c = Card("Noise reduction", "Changes act at once, also in a call that is going on.")
        combo(store, c, "mic_clean_quality", "Method", [("strong", "strong: keeps your voice whole in more noise"),
                                                        ("light", "light: less work for an old computer")])
        slider(store, c, "mic_clean_amount", "Take away noise", 0, ALL, 1, " dB",
               "all the way right: all it recognises as noise. Less: some of the room stays, your voice sounds more "
               "natural. From about 60 on you will hardly hear a difference: for what still comes through, such as "
               "other voices, use Mute sounds quieter than.")
        self.bar = GateMeter(store, "mic_clean_gate", OFF_DB)
        self.heard = label("", wrap=True)
        both = QWidget()                        # (the bar with what it means now under it)
        v = QVBoxLayout(both)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        v.addWidget(self.bar)
        v.addWidget(self.heard)
        c.add(tr("Mute sounds quieter than"), both, None,
              tr("the bar is how loud the sound is now; sounds left of the line (quieter: far voices, a television) "
                 "are muted. Speak softly and put the line a little left of where the bar then comes. All the way "
                 "left: nothing is muted."))
        self.bar.setAccessibleName(tr("Mute sounds quieter than the line"))
        slider(store, c, "mic_clean_hold", "Silent again after", 0, 3, 0.05, " s",
               "how long it stays open after you stop. Shorter: less comes through behind your words, but the ends "
               "of words can be cut off.")
        slider(store, c, "mic_clean_gain", "Louder", 0, RANGE_DB, 1, " dB", "when others hear you too softly")
        lay.addWidget(c)
        t = Card("Hear the difference", "Record a few seconds with the noise around you, then listen before and after. "
                 "It stays in memory and is gone when this window closes.")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.rec = QPushButton(tr("Record %d seconds") % self.TRY_S)
        self.before, self.after = QPushButton(tr("Play the original")), QPushButton(tr("Play it cleaned"))
        for b, fn in ((self.rec, self._record), (self.before, lambda: self._play(False)),
                      (self.after, lambda: self._play(True))):
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            h.addWidget(b)
        recording(self.rec)
        h.addStretch(1)
        self.before.setEnabled(False)
        self.after.setEnabled(False)
        t.wide(row)
        self.note = label("", "faint", wrap=True)
        t.wide(self.note)
        lay.addWidget(t)
        lay.addStretch(1)
        bb = QDialogButtonBox()
        close = bb.addButton(tr("Close"), QDialogButtonBox.AcceptRole)
        close.setObjectName("primary")
        bb.accepted.connect(self.accept)
        whole.addWidget(bb)
        self.clean = CLEAN
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._levels)
        self.timer.start()
        self.finished.connect(lambda _: self._end())

    def _levels(self):
        from ..cleanmic import OFF_DB
        gate = self.store.get("mic_clean_gate")
        level = self.clean.levels[1]
        through = level is not None and (gate <= OFF_DB or level > gate)
        self.bar.show_level(level, through)
        if level is None:
            words, colour = (tr("No sound from the microphone.") if self.clean.error else ""), theme.FAINT
        elif level + self.store.get("mic_clean_gain") > TOO_LOUD_DB:
            words, colour = tr("Too loud with \"Louder\" at %d dB: the top is rounded off and sounds rough. Turn "
                               "Louder down.") % round(self.store.get("mic_clean_gain")), theme.BAD
        elif through:
            words, colour = tr("Gets through now (%d dB).") % round(level), theme.OK
        else:
            words, colour = tr("Muted now: quieter than the line (%d dB).") % round(level), theme.FAINT
        if self.heard.text() != words:
            self.heard.setText(words)
            self.heard.setStyleSheet("color: %s" % colour)

    def _record(self):
        from .. import cleanmic
        self._stop_playing()
        for b in (self.rec, self.before, self.after):
            b.setEnabled(False)
        self.note.setText(tr("Recording: say something…"))
        master = self.clean.master

        def then(got):
            if self.over:
                return
            self.rec.setEnabled(True)
            if isinstance(got, Exception) or not len(got):
                self.note.setText(tr("the microphone gives no sound"))
                return
            self.taken = got
            self.note.setText(tr("Recorded. Change the settings and play it cleaned again to compare."))
            self.before.setEnabled(True)
            self.after.setEnabled(True)
        busy.run("try-out recording", tr("Recording: say something…"), lambda: cleanmic.record(master, self.TRY_S), then)

    def _play(self, cleaned):
        from .. import cleanmic
        self._stop_playing()
        taken, values = self.taken, cleanmic.settings(self.store.cfg)

        def then(x):
            if self.over:
                return
            if isinstance(x, Exception):
                self.note.setText(str(x))
                return
            self._stop_playing()
            self.player = cleanmic.play(x)
        busy.run("try-out", tr("Cleaning the recording…"),
                 lambda: cleanmic.clean(taken, values) if cleaned else taken, then)

    def _stop_playing(self):
        p, self.player = self.player, None
        if p is not None and p.poll() is None:
            p.terminate()

    def _end(self):
        self.over, self.taken = True, None
        self.timer.stop()
        self._stop_playing()
