"""Face & mouth page: mouth click levels, per-expression start/let-go levels, look-alike rules and the face model."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget

from ..bindings import describe
from ..gesturenames import DEFAULT_RULES, FACE, RULE_KINDS, parse_rule
from . import theme
from ..i18n import tr
from .widgets import FlowLayout, Bar, DotBar, Page, check, label, named, slider


class FacePage(Page):
    def __init__(self, store):
        super().__init__("Face & mouth", "The mouth and the face gestures that bindings can use.")
        s = self.store = store
        c = self.card("Fitted to you", "Face gestures work much better fitted to your face: record them once "
                                        "(Training → Face gestures, 2.5 min); the app then learns them.")
        self.model_info = c.wide(label("", None, wrap=True))
        fit = QPushButton(tr("Fit to my latest face recording"))
        fit.clicked.connect(self._fit)
        c.wide(fit)
        slider(s, c, "face_speed_gate", "No new expression above", 0, 200, 5, " °/s",
               "while your head moves faster, no face gesture starts (one already on stays on); 0 = off. In your "
               "moving tests a relaxed face triggered 0.7% of the time below 15 °/s and 26% above 80 °/s")
        check(s, c, "face_turned", "Correct each expression for a turned head",
              "needs the 'head turned' / 'expression while moving' recordings. With the speed limit above, in your "
              "moving tests (halves it did not learn from): 0.8 instead of 3.0 false starts per minute, the same 62% "
              "of held expressions recognised")
        check(s, c, "face_blink_gate", "Closing both eyes is no wink",
              "learned at 'Fit' from your winks and the blinks in your other recordings; in a test on recordings it "
              "had not seen, 83-100% of both-eyes-closed moments no longer counted as a wink, while 70-94% of real "
              "wink frames still did. Needs a Fit after 15 October")
        check(s, c, "face_compensate", "Undo head movement from face gestures",
              "each gesture moves your head a little (measured in the recording); this removes it")
        self.shifts = c.wide(label("", "faint", wrap=True))
        self._model_text()
        c = self.card("Face gestures: where each counts", "Bar = how strongly you do it now (with a fitted face "
                      "model: 1 = as strong as in your face recording). Red dot = where it starts to count (also its "
                      "slider), e.g. lower for eyebrows you don't want to raise far. Orange dot = where it lets go "
                      "again once on: lower keeps a weaker reading held (a smile at an angle). Drag the dots.")
        self.bars = {}
        for name in FACE:
            c.wide(self._thr_row(name))
        # open mouth too: its openness (0 closed, 1 as wide as during calibration at that head position, so looking
        # down does not make it harder), its levels and its own settings
        c.wide(self._thr_row("Mouth_Open", "mouth_open"))
        c.wide(label("Open mouth: openness 1 = as wide as during calibration, at that head position (looking down "
                     "does not make it harder).", "faint", wrap=True))
        slider(s, c, "mouth_freeze", "Hold still from", 0.05, 0.6, 0.01, "", "bindings with 'hold still' pause the pointer from here")
        check(s, c, "mouth_compensate", "Undo head movement from the mouth", "opening the mouth tips the head; calibration measures it")
        check(s, c, "click_log", "Keep a click log (numbers only)", "head angles around each mouth opening, for unhindered --learn-clicks")
        self.note = c.wide(label("", "faint", wrap=True))
        c = self.card("Counting in a row", "Any gesture done again quickly counts on (Smile ×2, ×3 …); bindings can "
                      "use 'twice', '3 times' and so on. Also for hand gestures. The count is exact: with only "
                      "'twice' set, 3 times does nothing. So the app waits for the pause below before it acts.")
        slider(s, c, "repeat_gap", "Same gesture if back within", 0.03, 0.4, 0.01, " s",
               "a gesture that is gone shorter than this and comes back is still the same one (a smile lost for a "
               "moment stays ×1). Higher: fewer accidental ×2; lower: quicker repeats can count (a quick double kiss "
               "relaxes the lips for about 0.07 s)")
        c.wide(label(tr("Per expression (empty = as above, and for the pause: what the double trainer learned, else "
                        "0.7 s):"), "faint", wrap=True))
        self.timing = c.wide(self._timing_grid())
        s.changed.connect(lambda k: k in ("repeat_gap", "double_timing", "repeat_timing", "*") and self._timing_fill())
        self.rules = RulesCard(self, store)
        self.zones = None                       # the safe-zone maps are on the Test & train page now (all together)

    def _timing_grid(self):
        """Per face expression its own counting-in-a-row timing (profile repeat_timing): 'same if back within' (a
        shorter gap keeps it the same one) and 'next one within' (the longest pause that still counts on)."""
        from PySide6.QtWidgets import QDoubleSpinBox, QGridLayout
        box = QWidget()
        box.setProperty("searchless", True)     # (per expression: the settings search finds the card's own slider)
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(label(tr("Same if back within"), "faint"), 0, 1)
        g.addWidget(label(tr("Next one within"), "faint"), 0, 2)
        self._spins = {}
        for row, name in enumerate(tuple(FACE) + ("Mouth_Open",), 1):
            g.addWidget(label(describe(name), None, wrap=True), row, 0)
            for col, (key, lo, hi) in enumerate((("within", 0.03, 0.4), ("pause", 0.2, 2.0)), 1):
                sp = QDoubleSpinBox()
                sp.setRange(0.0, hi)            # 0 = the default (shown as text)
                sp.setSingleStep(0.01 if key == "within" else 0.05)
                sp.setDecimals(2)
                sp.setSuffix(" s")
                named(sp, "%s: %s" % (describe(name), tr("same if back within") if key == "within" else
                                       tr("next one within")))
                sp.valueChanged.connect(lambda v, n=name, k=key, lo=lo: self._timing_set(n, k, v, lo))
                g.addWidget(sp, row, col)
                self._spins[name, key] = sp
            back = QPushButton("↺")             # back to the main setting (0 = as set: not easy to find)
            back.setToolTip(tr("back to the setting above"))
            named(back, tr("%s: back to the setting above") % describe(name))
            back.setMinimumSize(32, 28)
            back.clicked.connect(lambda _=False, n=name: self._timing_reset(n))
            g.addWidget(back, row, 3)
        g.setColumnStretch(4, 1)
        self._timing_fill()
        return box

    def _timing_fill(self):
        from ..engine import parse_timing, repeat_timing
        from ..gesturenames import DOUBLE_GAP
        cfg = self.store.cfg
        own, trained = repeat_timing(cfg), parse_timing(cfg["double_timing"])
        for (name, key), sp in self._spins.items():
            default = cfg["repeat_gap"] if key == "within" else trained.get(name, (0, DOUBLE_GAP))[1]
            sp.blockSignals(True)
            sp.setSpecialValueText(tr("as set (%.2f s)") % default)
            sp.setValue(own.get(name, {}).get(key, 0.0))
            sp.blockSignals(False)

    def _timing_reset(self, name):
        for key in ("within", "pause"):
            self._spins[name, key].setValue(0.0)    # (its valueChanged stores it: 0 = as set)

    def _timing_set(self, name, key, value, lo):
        import json
        from ..engine import repeat_timing
        own = repeat_timing(self.store.cfg)
        t = own.setdefault(name, {})
        if value <= 0:
            t.pop(key, None)
        else:
            t[key] = max(value, lo)
        own = {n: v for n, v in own.items() if v}
        self.store.set("repeat_timing", json.dumps(own, sort_keys=True) if own else "")

    def _thr_row(self, name, key=None):
        """name | live bar with the threshold line | slider (thr_<name>, or key) | value."""
        s, key = self.store, key or "thr_" + name
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(describe(name))
        lab.setMinimumWidth(170)
        if name in FACE:                        # two dots: where it starts and where it lets go (letgo_<name>)
            def dragged(start, letgo, name=name):
                s.set("thr_" + name, start)
                s.set("letgo_" + name, round(letgo / start, 2) if start > 0 else 0.8)
            bar = DotBar(dragged)
            bar.setAccessibleName(tr("%s: starts and lets go") % describe(name))
        elif name == "Mouth_Open":              # the same two dots: on from (mouth_open), off below (mouth_close)
            def dragged(start, letgo):
                s.set("mouth_open", start)
                s.set("mouth_close", max(min(round(letgo, 2), start), 0.05))
            bar = DotBar(dragged)
            bar.setAccessibleName(tr("%s: starts and lets go") % describe(name))
        else:
            bar = Bar()
            bar.setAccessibleName(describe(name))
        sl = named(QSlider(Qt.Horizontal), tr("%s: counts from") % describe(name))
        sl.setRange(5, 100)                     # 0.05 .. 1.00
        sl.setFixedWidth(200)
        val = QLabel()
        val.setMinimumWidth(80)

        def from_store(k="*"):
            if k in (key, "*", "letgo_" + name, "mouth_close"):
                v = s.get(key)
                sl.blockSignals(True)
                sl.setValue(round(v * 100))
                sl.blockSignals(False)
                if name in FACE:
                    off = v * s.get("letgo_" + name)
                    bar.set_levels(v, off)
                    val.setText("%.2f / %.2f" % (v, off))
                    val.setToolTip(tr("starts at / lets go below"))
                elif name == "Mouth_Open":
                    off = min(s.get("mouth_close"), v)
                    bar.set_levels(v, off)
                    val.setText("%.2f / %.2f" % (v, off))
                    val.setToolTip(tr("starts at / lets go below"))
                else:
                    val.setText("%.2f" % v)
        sl.valueChanged.connect(lambda i: s.set(key, round(i / 100, 2)))
        s.changed.connect(from_store)
        from_store()
        for w, k in ((lab, 0), (bar, 1), (QLabel(tr("counts from")), 0), (sl, 0), (val, 0)):
            h.addWidget(w, k)
        self.bars[name] = (lab, bar)
        return row

    wants_gestures = True

    def _model_text(self):
        from ..facemodel import FaceModel, path_for
        m = FaceModel(path_for(self.store.cfg))
        if not m.ready:
            self.model_info.setText(tr("Not fitted yet: fixed thresholds (first guesses) are used."))
            self.shifts.setText("")
            return
        old = ""
        self.model_info.setText((tr("Fitted from the recording %s.") + old + tr(" Recognised: %s")) % (m.session, ", ".join(
            "%s %.0f%%" % (describe(c), 100 * a) for c, a in m.accuracy.items() if c in FACE and a == a)))
        self.shifts.setText(tr("Head movement per gesture (left/right, up/down): ") + ", ".join(
            "%s %+.1f° %+.1f°" % (describe(c), *v) for c, v in m.shift.items() if c in FACE))

    def _fit(self):
        from ..conditions import effective, load
        from ..facemodel import learn
        from . import busy
        cond = effective(self.store.cfg)        # fitted for the condition in use (conditions.py), from its recordings
        conds = load(self.store.get("scenarios"))

        def done(report):
            QMessageBox.information(self, tr("Face gestures"), report if not isinstance(report, Exception)
                                    else tr("Could not learn from it: %s") % report)
            self._model_text()
            if self.zones is not None:
                self.zones.refresh()
            self.store.reload()                 # the engine picks up the new model
        busy.run("learning", tr("Learning from your recordings…"), lambda: learn(condition=cond, conditions=conds), done)

    def live(self, snap):
        face = snap.face if snap else {}
        counts = (snap.counts or {}) if snap else {}    # in a row now (the Test and Live pages show the same)
        for name, (lab, bar) in self.bars.items():
            # bar green as soon as it counts (doubles and pads use that at once); the name green once confirmed
            # (held CONFIRM_S: what a single binding waits for). Before, only the confirmed state showed, so a quick
            # first kiss of a double never looked on (seemed slow to trigger)
            seen = snap is not None and name in (snap.seen or ())
            on = snap is not None and name in snap.active
            count = counts.get(name, 0)
            state = (on, count)
            if lab.property("state") != state:  # restyling costs; only on a change
                lab.setProperty("state", state)
                lab.setText(("● " if on or count else "○ ") + describe(name) + ("  ×%d" % count if count else ""))
                lab.setStyleSheet("color: %s; font-weight: %s" % (theme.OK if on or count else theme.TEXT,
                                                                  600 if on or count else 400))
            if name == "Mouth_Open":            # openness (calibrated), and whether the open-mouth trigger is on
                mouth_on = bool(snap and snap.live and "Mouth_Open" in snap.live.get("triggers", ()))
                bar.set(snap.live.get("mouth") if snap and snap.live else None, (),
                        theme.OK if mouth_on else theme.ACCENT)     # (its dots show the levels)
                continue
            bar.set(face.get(name), (), theme.OK if seen or on else theme.ACCENT)   # (its dots show the levels)
        if self.zones is not None:
            self.zones.live(snap)
        blocked = snap.blocked if snap else {}
        self.note.setText(tr("Ignored now by a rule: ") + ", ".join("%s (%s)" % (describe(n), rule_text(r))
                                                               for n, r in blocked.items()) if blocked else "")


def rule_text(rule):
    """'Wink_Left>Frown' -> 'Wink left eye wins over Frown'."""
    p = parse_rule(rule)
    if not p:
        return str(rule)
    a, k, b = describe(p[0]), p[1], describe(p[2])
    return {">": tr("%s wins over %s") % (a, b), "~": tr("%s or %s: the stronger one") % (a, b),
            "|": tr("%s or %s: the clearly stronger one, neither when about equal") % (a, b)}[k]


class RulesCard:
    """Face expression rules (profile face_rules: one expression wins over another, e.g. wink over
    frown, or two may overlap; customisable). A list with remove buttons, a line to
    add one, and the defaults back."""

    def __init__(self, page, store):
        self.store = store
        c = page.card("Which expressions may be on together", "Without a rule two expressions can be on at the "
                      "same time (e.g. eyebrows + open mouth). Add a rule where one looks like the other: "
                      "'wins over' ignores the second while the first is on; 'or (the stronger one)' keeps only "
                      "the stronger; 'or (neither when about equal)' also drops both when they are about equal (a "
                      "blink closes both eyes: no wink).")
        self.box = QWidget()
        self.lines = QVBoxLayout(self.box)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(4)
        c.wide(self.box)
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.a, self.kind, self.b = (named(QComboBox(), tr("New rule: first expression")),
                                     named(QComboBox(), tr("New rule: how")),
                                     named(QComboBox(), tr("New rule: second expression")))
        for cb in (self.a, self.b):
            for n in FACE:
                cb.addItem(describe(n), n)
        self.b.setCurrentIndex(1)
        for k, text in RULE_KINDS.items():
            self.kind.addItem(tr(text), k)
        add = QPushButton(tr("Add rule"))
        add.clicked.connect(self._add)
        reset = QPushButton(tr("Defaults"))
        reset.clicked.connect(lambda: store.set("face_rules", list(DEFAULT_RULES)))
        for w in (self.a, self.kind, self.b, add):
            h.addWidget(w)
        h.addStretch(1)
        h.addWidget(reset)
        c.wide(row)
        store.changed.connect(lambda k: self._show() if k in ("face_rules", "*") else None)
        self._show()

    def _add(self):
        a, k, b = self.a.currentData(), self.kind.currentData(), self.b.currentData()
        if a == b:
            return
        pair = {a, b}
        # one rule per pair: a new one replaces the old
        rules = [r for r in self.store.get("face_rules") if not (parse_rule(r) and {parse_rule(r)[0], parse_rule(r)[2]} == pair)]
        self.store.set("face_rules", rules + [a + k + b])

    def _show(self):
        while self.lines.count():
            w = self.lines.takeAt(0).widget()
            if w:
                w.hide()                        # gone now (deleteLater only acts in the next event loop turn)
                w.deleteLater()
        rules = [r for r in self.store.get("face_rules") if parse_rule(r)]
        if not rules:
            self.lines.addWidget(label("No rules: any two expressions can be on together.", "faint"))
        for r in rules:
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            words = QLabel(rule_text(r))
            words.setWordWrap(True)             # (a long rule wraps: big letters made the page scroll sideways)
            h.addWidget(words, 1)
            rm = QPushButton(tr("Remove"))
            rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, r=r: self.store.set(
                "face_rules", [x for x in self.store.get("face_rules") if x != r]))
            h.addWidget(rm)
            self.lines.addWidget(line)
