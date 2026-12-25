"""Training (data collection) and Minigames pages. Both ask for your posture first, then pause the
tracker (they need the camera), run the full-screen recording or game, and start the tracker again.
Recordings store the posture, the active profile and all settings (collect.Recording), so the data can
be matched to the settings later. The face recording and all four games run in the app (facerec.py,
pong.py); the other recordings are still the Tk programs (--collect), with the tracker paused."""
import json

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from ..i18n import tr
from ..system import data_dir

SET_ASIDE = data_dir() / "sessions-set-aside"     # recordings kept but not used for learning (Training overview)
from . import posture
from .widgets import Page, check, lab, label, named

TRAINING = [
    ("face", "Face gestures (2.5 min)", "Make each face gesture on cue (in this window, no restart). Afterwards "
                                        "the app fits the face gestures to you and learns how much each one moves "
                                        "your head, so it can undo that."),
    ("face_angles", "Face gestures, head turned (3 min)", "The same gestures while your head points at the left, "
                    "right, top and bottom edge. Afterwards the app learns how each one looks per head direction "
                    "(e.g. a kiss looking right is not read as mouth-to-the-right). Do 'Face gestures' first."),
    ("face_neutral", "Relaxed face, head moving (80 s)", "Keep your face relaxed and follow a dot with your head, "
                     "slowly, then fast, then freely. Afterwards moving your head no longer triggers face gestures "
                     "(in a test on older recordings: 3x fewer false ones)."),
    ("face_moving", "Expression while moving (40 s each)", "Hold one expression while your head follows a dot (slow, "
                    "fast) and then moves freely. One test per expression: the app learns how it looks at every head "
                    "direction (for 'Correct each expression for a turned head' on the Face page)."),
    ("doubles", "Double gestures (30 s each)", "Do one expression TWICE, quickly, 6 times, looking at the screen "
                "centre. Afterwards the app learns your own double: how long your first one lasts, how long you "
                "pause, and how strong a quick second one gets, so your doubles are recognised."),
    ("face_try", "Try new expressions (3.5 min)", "Every candidate expression twice, looking at the screen centre: "
                 "one eyebrow, an O mouth, jaw left/right, half smiles, squint, nod, shake and more (also ones that "
                 "did not work before, like puffed cheeks). Afterwards it is measured which ones your face shows "
                 "clearly, and which rarely happen by themselves."),
    ("own", "Your own recording (labelled by you)", "Any running camera (the main one or an extra one, e.g. aimed "
            "down at your desk), its hands, face or both, labelled by you: keys 1-9, or the app prompts the labels "
            "in turn. Numbers only (a small video if you tick it); kept apart, the app does not learn from it."),
    ("eyes_ir", "Eyes with the infrared camera (research, 1 min)", "Keep your head still and look at a dot that "
                "jumps between 13 places. Saves small pictures of your eyes (asked first): for measuring whether an "
                "infrared camera with its own light (e.g. Logitech BRIO) can tell where you look. Choose the infrared "
                "camera on the General page first."),
    ("dots", "Look at dots (1.5 min)", "Look at 17 dots on a black screen, head free. For eye tracking."),
    ("chain", "Head + eyes chain (2.5 min)", "Move a circle into a ring with your head, then look at a red dot."),
    ("guided", "Guided (5 min)", "Instructions per step: eyes only, head only, mouth open. Space = in position."),
    ("follow", "Follow (3 min)", "Your eyes follow a circle your head moves, then a grid."),
    ("split", "Split (3 min)", "Head and eyes on different targets."),
]
RESEARCH = ("face_try", "own", "eyes_ir", "dots", "chain", "guided", "follow", "split")   # experimental recordings
GAMES = [
    ("song", "Song game", "Play a song with your face: pick the gestures, and make each one when its note reaches the "
             "line. In time, the melody plays on; missed, it falls silent. The measured delay of each gesture is taken "
             "off while you play. Nothing is recorded; keys 1 to 5 work too."),
    ("pong", "Pong", "Head moves the paddle at the bottom (through your calibration). 2 minutes, in this window."),
    ("pong-side", "Pong (side)", "Paddle on the side, head up/down. 2 minutes, in this window."),
    ("bricks", "Bricks", "Pong with a brick wall. 3 minutes, in this window."),
    ("pop", "Pop", "Pop targets by pointing with your head and opening your mouth. 1.5 minutes, in this window."),
    ("masks", "Face masks", "A mirror with a mask that follows your face: sunglasses, cat, clown, pirate, party hat, "
              "neon. Raise your eyebrows for the next one; kiss, smile or open your mouth. Nothing is recorded; M puts "
              "the mask on your meeting webcam too."),
]


class SessionsPage(Page):
    def __init__(self, store, app, games=False):
        self.games = games
        if games:
            super().__init__("Minigames", "Small games played with your head. While playing they can record data "
                                          "(no images) that helps improve the tracker.")
        else:
            super().__init__("Training", "Recordings that help improve the tracker: face points and numbers only, "
                                         "no images, saved on this computer (~/.local/share/unhindered/sessions).")
        self.store, self.app = store, app
        if games:
            note = self.widget_(label("⚠ Please note: the minigames were made purely for development and testing "
                                      "(to try the tracking and to record data that improves it). They are in no "
                                      "way meant to be good games.", wrap=True))
            note.setStyleSheet("font-weight: 600;")     # (the page's own words: readable, not only a colour)
            c = self.card(None)
            from .widgets import combo
            combo(store, c, "game_control", "Play with", [
                ("head", "your head (and your mouth to pop)"), ("mouse", "the mouse (or any pointer device)"),
                ("keys", "the keyboard: arrow keys, Space to pop"),
                ("controller", "a game controller: left stick, A to pop"),
                ("gestures", "gestures you choose (below)")],
                "Pong, Pong (side), Bricks and Pop; everyone can play, with or without the camera")
            from .pong import GameGestureChoice
            self.game_gestures = GameGestureChoice(store)
            c.add(tr("Gestures"), self.game_gestures)
            shown = lambda: c.set_row_visible(self.game_gestures, store.get("game_control") == "gestures")  # noqa: E731
            store.changed.connect(lambda k: shown() if k in ("game_control", "*") else None)
            shown()
            check(store, c, "record_games", "Record data while playing", "off: just play (only with your head: "
                  "what is recorded helps improve the head tracking)")
        else:
            c = self.card("What you have recorded", "Per scenario (how you sat: chosen in the question before each "
                          "recording; older recordings by their answers): the latest date and how many. — = not yet.")
            from PySide6.QtWidgets import QTableWidget
            self.overview = QTableWidget()
            self.overview.verticalHeader().setVisible(False)
            self.overview.setEditTriggers(QTableWidget.NoEditTriggers)
            self.overview.setSelectionMode(QTableWidget.NoSelection)
            self.overview.setMinimumHeight(420)
            c.wide(self.overview)
            self.refresh_overview()
        for key, title, text in (GAMES if games else TRAINING):
            c = self.card(title, text)
            if not games and key in RESEARCH:
                lab(store, c)
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            pick = None
            if key == "doubles":                # which double to train
                from ..collect_face import FACES
                pick = named(QComboBox(), tr("Which double"))
                pick.addItem(tr("the doubles in my bindings"), "bound")
                for g, what in FACES.items():
                    if not g.endswith("_x2") and g != "Mouth_Open":
                        pick.addItem(tr(what), g)
                h.addWidget(pick)
            if key == "face_try":               # the results of the latest try-out (tryfit.py)
                again = QPushButton(tr("Analyse the latest again"))
                again.clicked.connect(lambda: self._try_analyse(None))
                h.addWidget(again)
                from PySide6.QtWidgets import QTableWidget
                self.try_table = QTableWidget()
                self.try_table.verticalHeader().setVisible(False)
                self.try_table.setEditTriggers(QTableWidget.NoEditTriggers)
                self.try_table.setSelectionMode(QTableWidget.NoSelection)
                self.try_table.setMinimumHeight(330)
                self.try_table.hide()
                self.try_note = label("", "faint", wrap=True)
                c.wide(self.try_note)
                c.wide(self.try_table)
            if key == "face_moving":            # one test per expression
                from ..collect_face import FACES
                pick = self.moving_pick = named(QComboBox(), tr("Which expression"))
                for g, what in FACES.items():
                    if not g.endswith("_x2") and g != "Mouth_Open":
                        pick.addItem(tr(what), g)
                self._mark_moving()
                h.addWidget(pick)
            if games and key == "song":
                from .songgame import SongChoice
                self.song = SongChoice(store)
                c.wide(self.song)
            b = QPushButton(tr("Play") if games else tr("Start"))
            if not games:                       # (a training recording)
                from .widgets import recording
                recording(b)
            b.setObjectName("primary")
            b.clicked.connect(lambda _=False, k=key, pk=pick: self.start(k + (":" + pk.currentData() if pk else "")))
            h.addWidget(b)
            h.addStretch(1)
            c.wide(row)
        self.status = self.widget_(label("", "help", wrap=True))

    def start(self, key):
        if self.games and key == "masks":       # (nothing recorded: no posture question)
            self.app.play_masks()
            return
        if self.games and key == "song":
            self.app.play_song()
            return
        if not self.games and key == "own":     # (your own labels: no posture question)
            self.app.record_own(lambda out: self.status.setText(tr("Saved: %s") % out if out else ""))
            return
        what = "this game" if self.games else "this recording"
        from .pong import GAMES as IN_APP
        if self.games and key in IN_APP and self.store.get("game_control") != "head":
            answers = {}                        # (nothing is recorded: no question how you sit)
        else:
            answers = posture.ask(self, self.store, what)
        if answers is None:
            return
        args = (["--game", key] + ([] if self.store.get("record_games") else ["--no-record"]) if self.games
                else ["--collect", key])
        from .pong import GAMES as IN_APP
        if key in IN_APP and self.games:        # played in the app itself, from the running tracker
            self.status.setText(tr("Playing full screen…"))
            self.app.play_pong(answers, self.store.get("record_games"), lambda r: self.status.setText(
                tr("%s: %d hits, %d misses.%s") % (key, r[0], r[1], " Recorded (%s)." % r[2].name if r[2] else "")), key)
            return
        base, _, expression = key.partition(":")
        if base == "doubles" and not self.games:
            from ..gesturenames import FACE
            which = ([expression] if expression != "bound" else sorted(
                {b["trigger"][:-3] for b in self.store.get("bindings") if b["trigger"].endswith("_x2")
                 and b["trigger"][:-3] in FACE}))
            if not which:
                self.status.setText(tr("No face double in your bindings yet: pick one expression to train."))
                return
            self.status.setText(tr("Recording full screen…"))
            self.app.record_face(answers, self.doubles_done, doubles=which)
            return
        if base == "eyes_ir" and not self.games:
            from PySide6.QtWidgets import QMessageBox
            from ..system import data_dir
            from .eyerec import consent_text
            if QMessageBox.question(self, tr("Eye recording"), consent_text() % (data_dir() / "eye-tests")) \
                    != QMessageBox.Yes:
                return
            self.status.setText(tr("Recording full screen…"))
            self.app.record_eyes(answers, lambda out: self.status.setText(
                tr("Saved: %s") % out if out else tr("Nothing saved.")))
            return
        if base == "face_try" and not self.games:
            self.status.setText(tr("Recording full screen…"))
            self.app.record_face(answers, self.face_try_done, try_out=True)
            return
        if base in ("face", "face_angles", "face_neutral", "face_moving") and not self.games:    # recorded in the app
            self.status.setText(tr("Recording full screen…"))
            self.app.record_face(answers, self.face_done, angles=base == "face_angles", neutral=base == "face_neutral",
                                 expression=expression or None)
            return
        args += ["--posture", json.dumps(answers)]
        self.status.setText(tr("Running full screen… the tracker is paused until it ends."))
        self.app.run_exclusive(args, lambda code: self.finished(key, code))

    def refresh_overview(self):
        """The table: kinds of recording x scenarios: what has been recorded, in which position, and what is still
        missing."""
        t = getattr(self, "overview", None)
        if t is None:
            return
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QTableWidgetItem
        from ..collect import SESSIONS
        from ..collect_face import FACES
        from . import theme
        scens = posture.scenarios(self.store)
        cols = [sc["name"] for sc in scens] + ["other"]
        rows = [("face", None, tr("Face gestures")), ("face_angles", None, tr("Face gestures, head turned")),
                ("face_neutral", None, tr("Relaxed face, head moving"))]
        expr = [g for g in FACES if not g.endswith("_x2") and g != "Mouth_Open"]
        rows += [("face_moving", g, tr("Expression while moving: %s") % tr(FACES[g])) for g in expr]
        rows += [("doubles", g, tr("Double gesture: %s") % tr(FACES[g])) for g in expr]
        rows += [("face_try", None, tr("New expressions (try-out)")), ("dots", None, tr("Look at dots")),
                 ("chain", None, tr("Head + eyes chain")), ("game", None, tr("Games"))]
        found = {}                              # (row index, column) -> [session names], complete ones
        aside = {}                              # the same for recordings set aside (not used for learning)
        self._rows, self._cols = rows, cols
        for d in sorted(list(SESSIONS.glob("*")) + list(SET_ASIDE.glob("*"))):
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                continue
            from ..collect import finished
            if not finished(meta):
                continue                        # stopped early (or not known to be finished): not counted
            into = aside if d.parent == SET_ASIDE else found
            sc = posture.scenario_of(meta.get("posture") or {}, scens)
            col = sc if sc in cols else "other"
            for i, (proto, sub, _) in enumerate(rows):
                if meta.get("protocol") != proto:
                    continue
                if proto == "face_moving" and meta.get("expression") != sub:
                    continue
                if proto == "doubles" and sub not in (meta.get("doubles") or []):
                    continue
                into.setdefault((i, col), []).append(d)
        t.setColumnCount(len(cols) + 1)
        t.setRowCount(len(rows))
        t.setHorizontalHeaderLabels([tr("Recording")] + [tr(c) if c == "other" else c for c in cols])
        for i, (_, _, name) in enumerate(rows):
            t.setItem(i, 0, QTableWidgetItem(name))
            for j, col in enumerate(cols):
                got = [d.name for d in found.get((i, col), [])]
                n_aside = len(aside.get((i, col), []))
                if got:
                    last = got[-1]
                    it = QTableWidgetItem("%s-%s %s:%s  (%d×)" % (last[6:8], last[4:6], last[9:11], last[11:13], len(got))
                                          + (tr("  +%d set aside") % n_aside if n_aside else ""))
                    it.setForeground(QColor(theme.OK))
                    it.setToolTip("\n".join(got) + "\n" + tr("click to set recordings aside or delete them"))
                else:
                    it = QTableWidgetItem("—" + (tr("  (%d set aside)") % n_aside if n_aside else ""))
                    it.setForeground(QColor(theme.FAINT))
                t.setItem(i, j + 1, it)
        t.resizeColumnsToContents()
        self._found = {k: found.get(k, []) + aside.get(k, []) for k in set(found) | set(aside)}
        if not getattr(self, "_click_hooked", False):
            t.cellClicked.connect(self._manage)
            self._click_hooked = True

    def _manage(self, row, col):
        """The recordings of one overview cell: set aside (kept, not used for learning, e.g. a failed recording),
        use again, or delete for good."""
        if col == 0:
            return
        recs = sorted(self._found.get((row, self._cols[col - 1]), []), key=lambda d: d.name)
        if not recs:
            return
        from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
        d = QDialog(self)
        d.setWindowTitle(tr("Recordings: %s") % self._rows[row][2])
        lay = QVBoxLayout(d)
        lay.addWidget(label(tr("Set aside = kept, but not used for learning (use it again any time). Delete = gone "
                               "for good."), "faint", wrap=True))
        for rec in recs:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            used = rec.parent != SET_ASIDE
            h.addWidget(QLabel("%s-%s-%s %s:%s  %s" % (rec.name[6:8], rec.name[4:6], rec.name[:4], rec.name[9:11],
                                                        rec.name[11:13], tr("used") if used else tr("set aside"))), 1)
            toggle = QPushButton(tr("Set aside") if used else tr("Use again"))
            toggle.clicked.connect(lambda _=False, rec=rec, used=used: (self._move(rec, used), d.accept()))
            h.addWidget(toggle)
            rm = QPushButton(tr("Delete…"))
            rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, rec=rec: self._delete(rec) and d.accept())
            h.addWidget(rm)
            lay.addWidget(w)
        d.exec()
        self.refresh_overview()

    def _move(self, rec, aside):
        target = (SET_ASIDE if aside else SET_ASIDE.parent / "sessions") / rec.name
        target.parent.mkdir(parents=True, exist_ok=True)
        rec.rename(target)
        self.status.setText((tr("%s set aside: not used for learning. Fit again (Face page) to apply it.") if aside else
                             tr("%s used again. Fit again (Face page) to apply it.")) % rec.name)

    def _delete(self, rec):
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, tr("Delete recording"), tr("Delete the recording %s for good? This cannot be "
                                                                 "undone.") % rec.name) != QMessageBox.Yes:
            return False
        import shutil
        shutil.rmtree(rec, ignore_errors=True)
        self.status.setText(tr("Deleted %s.") % rec.name)
        return True

    def _mark_moving(self):
        """Each expression in the list with when its latest complete test was recorded (the fit uses that one)."""
        pick = getattr(self, "moving_pick", None)
        if pick is None:
            return
        import json
        from ..collect_face import FACES
        from ..facemodel import latest_moving
        when = {}
        for d in latest_moving():
            try:
                when[json.loads((d / "meta.json").read_text()).get("expression")] = d.name
            except (OSError, ValueError):
                pass
        for i in range(pick.count()):
            g = pick.itemData(i)
            name = when.get(g)
            pick.setItemText(i, tr(FACES[g]) + "   " + (tr("(recorded %s)") % ("%s-%s %s:%s" % (
                name[6:8], name[4:6], name[9:11], name[11:13])) if name else tr("(not yet)")))

    def doubles_done(self, out):
        """After the double trainer: learn the timing (doubles.py), store it in the profile, say what changed."""
        self.refresh_overview()
        if out is None:
            self.status.setText(tr("Stopped before it began: nothing recorded."))
            return
        import json
        meta = json.loads((out / "meta.json").read_text())
        if meta.get("completed_steps", 0) < len(meta.get("plan", ())):
            self.status.setText(tr("Recorded %s, but stopped early: nothing learned from it.") % out.name)
            return
        started_in = (meta.get("config") or {}).get("profile")
        if started_in and started_in != self.store.get("profile"):     # (not into the new profile)
            self.status.setText(tr("The profile changed during the recording (%s, now %s): nothing stored. Record "
                                   "again in the profile you want it in.") % (started_in, self.store.get("profile")))
            return
        from ..doubles import learn
        from . import busy
        cfg = dict(self.store.cfg)

        def done(got):
            if isinstance(got, Exception):
                self.status.setText(tr("Could not learn from it: %s") % got)
                return
            lines, report, _ = got
            learned = {l.split()[0] for l in lines}
            keep = [l for l in self.store.get("double_timing") if l.split()[0] not in learned]
            if lines:
                self.store.set("double_timing", keep + lines)
            self.status.setText(tr("Recorded (%s).") % out.name + "\n" + report)
        busy.run("learning", tr("Learning from your recording…"), lambda: learn(out, cfg), done)

    def face_try_done(self, out):
        self.refresh_overview()
        if out is None:
            self.status.setText(tr("Stopped before it began: nothing recorded."))
            return
        self.status.setText(tr("Recorded (%s).") % out.name)
        self._try_analyse(out)

    def _try_analyse(self, session):
        """Fit and test a detector per candidate in the background (tryfit.py) and show the table."""
        import threading
        from PySide6.QtCore import QTimer
        from ..collect import SESSIONS, finished
        if session is None:
            for d in sorted(SESSIONS.glob("*"), reverse=True):
                try:
                    meta = json.loads((d / "meta.json").read_text())
                    if meta.get("protocol") == "face_try" and finished(meta):
                        session = d
                        break
                except (OSError, ValueError):
                    continue
        if session is None:
            self.try_note.setText(tr("No try-out recording yet."))
            return
        self.try_note.setText(tr("Analysing %s… (about 10 s)") % session.name)
        box = {}

        def work():
            from .. import tryfit
            try:
                box["result"] = tryfit.analyze(session)
            except Exception as e:             # shown, not raised in the thread
                box["error"] = repr(e)
        th = threading.Thread(target=work, daemon=True)
        th.start()
        from . import busy
        busy.begin("try-out analysis", tr("Analysing the try-out recording…"))
        timer = QTimer(self, interval=300)

        def poll():
            if th.is_alive():
                return
            timer.stop()
            busy.end("try-out analysis")
            if "error" in box:
                self.try_note.setText(tr("Analysis failed: %s") % box["error"])
            else:
                self._try_show(session, *box["result"])
        timer.timeout.connect(poll)
        timer.start()

    def _try_show(self, session, rows, heads, minutes):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QTableWidgetItem
        from . import theme
        from .facerec import TRY
        t = self.try_table
        t.setColumnCount(5)
        t.setHorizontalHeaderLabels([tr("Expression"), tr("Recognised"), tr("By itself"), tr("Mixed up with"),
                                     tr("Verdict")])
        rows = sorted(rows, key=lambda r: -(r["recognised"] or 0))
        t.setRowCount(len(rows) + len(heads))
        for i, r in enumerate(rows):
            rec, pm = r["recognised"], r["everyday_per_min"]
            good = rec is not None and rec >= 0.85 and (pm or 0) <= 0.2 and not r["confused"]
            maybe = rec is not None and rec >= 0.5 and (pm or 0) <= 0.6
            verdict, colour = ((tr("works"), theme.OK) if good else (tr("maybe"), theme.WARN) if maybe
                               else (tr("no"), theme.FAINT))
            cells = [tr(TRY.get(r["name"], r["name"])), "—" if rec is None else "%.0f%%" % (100 * rec),
                     "—" if pm is None else tr("%.2f per minute") % pm,
                     ", ".join("%s %.0f%%" % (tr(TRY.get(k, k)), 100 * v) for k, v in r["confused"].items()) or "—",
                     verdict]
            for j, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if j == 4:
                    it.setForeground(QColor(colour))
                t.setItem(i, j, it)
        for k, (name, h_) in enumerate(heads.items()):
            i = len(rows) + k
            hits, pm = h_["hits"], h_.get("per_min")
            good = all(hits) and pm is not None and pm <= 0.2
            mixed = ", ".join("%s ×%d" % (tr(TRY.get(k, k)), v) for k, v in h_.get("confused", {}).items()) or "—"
            for j, text in enumerate([tr(TRY.get(name, name)), "%d / %d" % (sum(hits), len(hits)),
                                      "—" if pm is None else tr("%.2f per minute") % pm, mixed,
                                      tr("works") if good else tr("too often by itself") if all(hits) else tr("no")]):
                t.setItem(i, j, QTableWidgetItem(text))
        t.resizeColumnsToContents()
        t.show()
        self.try_note.setText(tr("Try-out %s: learned from the first round, tested on the second. 'By itself' = how "
                                 "often it would start in your everyday recordings (%.0f min). Works = recognised 85%% "
                                 "or more, at most 0.2 per minute by itself, not mixed up.") % (session.name, minutes))

    def face_done(self, out):
        self._mark_moving()
        self.refresh_overview()
        if out is None:
            self.status.setText(tr("Stopped before it began: nothing recorded."))
            return
        import json
        meta = json.loads((out / "meta.json").read_text())
        if meta.get("completed_steps", 0) < len(meta.get("plan", ())):
            self.status.setText(tr("Recorded %s, but stopped early: the face gestures were not fitted from it "
                                "(the fit you have stays).") % out.name)
            return
        from .. import conditions
        from ..facemodel import learn
        conds = conditions.load(self.store.get("scenarios"))
        cond = conditions.of(meta.get("posture") or {}, conds)       # fitted for the condition it was recorded in
        cond = cond if cond not in ("other", "unknown") else ""
        from . import busy

        def done(report):
            self.status.setText(tr("Recorded (%s). %s") % (out.name, report) if not isinstance(report, Exception)
                                else tr("Could not learn from it: %s") % report)
            self.store.reload()
        busy.run("learning", tr("Learning from your recording…"), lambda: learn(out, condition=cond, conditions=conds),
                 done)

    def finished(self, key, code):
        self.refresh_overview()
        if code != 0:
            self.status.setText(tr("Ended with an error (code %s); see the terminal/log.") % code)
            return
        text = tr("Finished.")
        if key == "face" and not self.games:    # fit the face gestures to this recording
            from ..facemodel import learn
            from . import busy

            def done(report):
                self.status.setText(text + " " + (report if not isinstance(report, Exception)
                                                  else tr("Could not learn from it: %s") % report))
                self.store.reload()
            busy.run("learning", tr("Learning from your recording…"), learn, done)
        self.status.setText(text)

    def live(self, snap):
        pass
