"""Maps page: for the condition in use (place, light, posture), where each gesture works (a map per gesture over
your head directions) and a Train button for each gesture: a short test that trains just that gesture."""
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from ..i18n import tr
from .widgets import FlowLayout, Page, label, named, sure


class MapsPage(Page):
    wants_gestures = True                   # (the head direction for the live dot on the maps)

    def __init__(self, store, app=None):
        super().__init__("Maps", "Where each gesture works for you, per head direction, in the condition you are in "
                                 "(place, light, posture): each condition has its own training. Train a gesture with "
                                 "its button.")
        self.store, self.app = store, app
        self._train_part()

    # --- train: the condition in use, a Train button per gesture (a test that trains just that gesture), the maps
    # together ---------------------------------------------------------------------------------------------------------
    def _train_part(self):
        from PySide6.QtWidgets import QComboBox
        store = self.store
        c = self.card("Condition", "Where and how you sit (place, light, distance): each condition has its own training "
                      "and face model. Recordings belong to the condition you pick in the question before them.")
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel(tr("Active condition")))
        self.cond_active = named(QComboBox(), tr("Active condition"))
        self.cond_active.activated.connect(lambda i: store.set("active_condition", self.cond_active.itemData(i)))
        h.addWidget(self.cond_active)
        h.addWidget(QLabel(tr("This profile uses")))
        self.cond_profile = named(QComboBox(), tr("This profile uses"))
        self.cond_profile.activated.connect(lambda i: store.set("condition", self.cond_profile.itemData(i)))
        h.addWidget(self.cond_profile)
        manage = QPushButton(tr("Conditions…"))
        manage.clicked.connect(self._manage_conditions)
        h.addWidget(manage)
        h.addStretch(1)
        c.wide(row)
        self.cond_info = c.wide(label("", "faint", wrap=True))
        self.train_status = c.wide(label("", "faint", wrap=True))
        c = self.card("Relaxed face", "What every map is compared against: your face relaxed while your head moves "
                      "everywhere (80 s, following a dot). A map tells a gesture apart from this; without it, a map "
                      "can only use the short rests of its own training. Record it once per condition, again when "
                      "the light or how you sit changes; every map of the condition is made again with it.")
        from .facemesh import FaceMeshView
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QComboBox, QVBoxLayout
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.show_box = named(QComboBox(), tr("Show on the face"))
        self.show_box.setToolTip(tr("your face now, or how a gesture changes it (from your recordings)"))
        self.show_box.currentIndexChanged.connect(lambda _: self._show_gesture())
        lv.addWidget(self.show_box)
        self.mesh_view = FaceMeshView()
        lv.addWidget(self.mesh_view)
        self.legend = label("", None, wrap=True)       # what the colours mean (changes with the Show list)
        self.legend.setTextFormat(Qt.RichText)
        self.legend.setMaximumWidth(300)
        lv.addWidget(self.legend)
        h.addWidget(left)
        self.quality = label("", None, wrap=True)
        self.quality.setTextFormat(Qt.RichText)
        h.addWidget(self.quality, 1)
        c.wide(row)
        self._quality_key = None
        self._analysis, self._region_text, self._shapes = None, "", {}
        from PySide6.QtCore import QTimer
        self._jobs = []                         # [(thread, result box, what to do with it)] working in the background
        self._job_poll = QTimer(self, interval=100)
        self._job_poll.timeout.connect(self._jobs_done)
        self.neutral_info = c.wide(label("", None, wrap=True))
        self.neutral_b = QPushButton(tr("Record the relaxed face"))
        from .widgets import recording
        recording(self.neutral_b)
        self.neutral_b.setObjectName("primary")
        self.neutral_b.clicked.connect(self._record_neutral)
        c.add("", self.neutral_b)
        from .zones import MapsCard
        self.zones = MapsCard(self, store, self._train)     # all gestures' maps, with Train where not trained yet
        store.changed.connect(lambda k: self.zones.request_refresh() if k == "bindings" else   # (only which tiles)
                              self._train_refresh() if k in ("*", "scenarios", "active_condition", "condition",
                                                             "experimental") else None)
        self._train_refresh()

    def _conds(self):
        from ..conditions import load
        return load(self.store.get("scenarios"))

    def _train_refresh(self):
        from ..conditions import effective
        conds = self._conds()
        for combo_, value, first in ((self.cond_active, self.store.get("active_condition"), tr("(shared)")),
                                     (self.cond_profile, self.store.get("condition"), tr("the active condition"))):
            combo_.blockSignals(True)
            combo_.clear()
            combo_.addItem(first, "")
            for cnd in conds:
                combo_.addItem(cnd["name"], cnd["name"])
            combo_.setCurrentIndex(max(combo_.findData(value), 0))
            combo_.blockSignals(False)
        cond = effective(self.store.cfg)
        self.cond_info.setText(tr("Training shown and used now: %s.") % cond if cond else
                               tr("No condition chosen: the shared training is used. Pick one to train for a place."))
        from .. import gesturemaps
        folder, _ = gesturemaps.neutral_for(cond, conds)
        self._show_quality(folder, cond, conds)
        if folder is not None:
            n = folder.name                     # yyyymmdd-hhmmss
            when = "%s-%s-%s %s:%s" % (n[:4], n[4:6], n[6:8], n[9:11], n[11:13])
            self.neutral_info.setText(tr("Recorded %s.") % when)
            self.neutral_b.setText(tr("Record it again"))
        else:
            self.neutral_info.setText(tr("Not recorded in this condition yet: the maps have nothing relaxed to compare "
                                         "with but their own rests.") if cond else tr("Not recorded yet."))
            self.neutral_b.setText(tr("Record the relaxed face"))
        if self.zones is not None:
            self.zones.request_refresh()

    def _choose_condition(self, answers):
        """No condition chosen yet (a new install): the one the posture answers match, else the person picks one.
        It becomes the active condition, as if picked at the top of the page."""
        from PySide6.QtWidgets import QInputDialog
        names = [c["name"] for c in self._conds()]
        cond = answers.get("scenario")
        if cond not in names:
            if not names:
                return ""
            cond, ok = QInputDialog.getItem(self, tr("Condition"), tr("Where are you using Unhindered now? The "
                                                                      "training is kept for that place."),
                                            names, 0, False)
            if not ok or not cond:
                return ""
        answers["scenario"] = cond                 # (picked: no "answers do not match" question after it)
        self.store.set("active_condition", cond)
        return cond

    def _train(self, gesture):
        """One gesture's training in the condition in use; the condition's face model is fitted again afterwards."""
        from ..conditions import effective
        from . import posture
        cond = effective(self.store.cfg)
        app = self.app
        if app is None:
            return
        answers = posture.ask(self, self.store, tr("this training"))
        if answers is None:
            return
        if not cond:
            cond = self._choose_condition(answers)
            if not cond:
                return
        if answers.get("scenario") != cond:
            if QMessageBox.question(self, tr("Condition"), tr("Your answers do not match '%s'. Record it for '%s' "
                                                              "anyway?") % (cond, cond)) != QMessageBox.Yes:
                return
            answers["scenario"] = cond
        app.record_face(answers, lambda out: self._trained(out, cond, gesture), train=gesture)
        self.train_status.setText(tr("Recording full screen…"))

    def _background(self, work, then):
        """work() in a thread (reading recordings takes up to a second: the window and the camera picture keep
        going meanwhile); then(result) in the window's thread afterwards, or then(exception)."""
        import threading
        box = {}

        def run():
            try:
                box["result"] = work()
            except Exception as e:              # (a damaged recording: shown, never a crash)
                box["result"] = e
        t = threading.Thread(target=run, daemon=True)
        t.start()
        self._jobs.append((t, box, then))
        self._job_poll.start()
        from . import busy
        busy.begin("maps page", tr("Reading your recordings…"))

    def _jobs_done(self):
        for job in list(self._jobs):
            t, box, then = job
            if not t.is_alive():
                self._jobs.remove(job)
                then(box.get("result"))
        if not self._jobs:
            self._job_poll.stop()
            from . import busy
            busy.end("maps page")

    def _show_quality(self, folder, cond, conds):
        """Your face as a mesh coloured per region, with what was measured (facequality.py)."""
        from .. import facequality as fq
        from .. import gesturemaps
        key = (folder and folder.name, cond, tuple((g, gesturemaps.path(cond, g).stat().st_mtime)
                                                  for g in gesturemaps.trained(cond)))
        if key == self._quality_key:
            return
        self._quality_key = key
        self._analysis, self._shapes = None, {}
        self.show_box.blockSignals(True)
        self.show_box.clear()
        self.show_box.addItem(tr("Show: your face now"), "")
        self.show_box.blockSignals(False)
        if folder is None:
            self.mesh_view.set_face(None, None, {})
            self.quality.setText("")
            return
        self.quality.setText(tr("Reading the recording…"))
        self._background(lambda: (fq.analyse(folder, cond, conds), fq.shape_sources(cond, conds)),
                         lambda res, key=key: self._quality_ready(res, key))

    def _quality_ready(self, res, key):
        from .. import facequality as fq
        from . import theme
        if key != self._quality_key:            # (settings changed meanwhile: a newer one is on its way)
            return
        if isinstance(res, Exception):
            self.quality.setText(tr("Could not read the recording: %s") % res)
            return
        a, self._sources = res
        self._analysis = a
        from ..bindings import describe
        for g in sorted(self._sources, key=describe):
            self.show_box.addItem(tr("Show: %s") % describe(g), g)
        levels = {k: a["regions"][r]["level"] for k, r in enumerate(fq.REGIONS)}
        self.mesh_view.set_face(a["mesh"], a["points"], levels)
        words = {0: tr("good"), 1: tr("so-so"), 2: tr("poor"), None: tr("not measured yet")}
        colours = {0: theme.OK, 1: theme.WARN, 2: theme.BAD, None: theme.FAINT}
        rows = []
        for r in fq.REGIONS:
            q = a["regions"][r]
            bits = [tr(x) for x in q["reasons"]]
            if q["brightness"] is not None:
                bits.append(tr("light %.0f%%, detail %.0f%%, %d px tall") % (100 * q["brightness"], 100 * q["contrast"],
                                                                              q["px"]))
            bits += ['<span style="color:%s">%s %.0f%%</span>' % (
                theme.BAD if v < fq.POOR_SHARE else theme.WARN if v < fq.OK_SHARE else theme.DIM, describe(g), 100 * v)
                for g, v in q["results"].items()]
            rows.append('<span style="color:%s">●</span> <b>%s</b>: %s<br><span style="color:%s">%s</span>' % (
                colours[q["level"]], tr(fq.NAMES[r]), words[q["level"]], theme.DIM, ", ".join(bits)))
        if a["face_width"]:
            rows.append('<span style="color:%s">%s</span>' % (theme.DIM, tr(
                "Your face is %.0f%% of the picture's width; closer to the camera gives the eyes and mouth more "
                "pixels.") % (100 * a["face_width"])))
        if not a["measured_light"]:
            rows.append('<span style="color:%s">%s</span>' % (theme.DIM, tr(
                "Light and detail per region are measured from the next relaxed-face recording.")))
        self._region_text = "<br>".join(rows)
        self.quality.setText(self._region_text)
        self.legend.setText(self._legend(bool(self.show_box.currentData())))

    def _show_gesture(self):
        """The Show list: your face now (and how well each region is seen), or a gesture played on your face with
        how clearly the camera sees it move."""
        from .. import facequality as fq
        from ..bindings import describe
        from . import theme
        g, a = self.show_box.currentData(), self._analysis
        self.legend.setText(self._legend(bool(g)))
        if not g or a is None or a["mesh"] is None:
            self.mesh_view.show_gesture(None, None, None, None, 0, 0, 0)
            self.quality.setText(self._region_text)
            return
        if g not in self._shapes:
            self.quality.setText(tr("Reading your recordings of %s…") % describe(g))
            sources = self._sources[g]
            self._background(lambda: fq.gesture_shape(g, sources, a["mesh"], a["relaxed_frames"]),
                             lambda s, g=g: self._shape_ready(g, s))
            return
        s = self._shapes[g]
        if s is None:
            self.mesh_view.show_gesture(None, None, None, None, 0, 0, 0)
            self.quality.setText(tr("Too few frames of %s in your recordings to show it.") % describe(g))
            return
        self.mesh_view.show_gesture(s["relaxed"], s["held"], s["move"], s["clarity"], fq.MOVES, fq.CLEAR, fq.SOME)
        regions, level, best = fq.gesture_summary(s)
        verdict = {0: tr("clear for the camera"), 1: tr("so-so for the camera"), 2: tr("hard for the camera to see")}
        colour = {0: theme.OK, 1: theme.WARN, 2: theme.BAD}[level]
        names = [tr(fq.NAMES[r]) for r, _ in sorted(regions.items(), key=lambda kv: -kv[1][0])[:3]]
        self.quality.setText(
            '<b>%s</b>: <span style="color:%s">%s</span><br>' % (describe(g), colour, verdict[level])
            + tr("Its main points move %.1f times as far as they shake when your face is relaxed.") % best + "<br>"
            + tr("Moves most: %s.") % ", ".join(names) + "<br>"
            + '<span style="color:%s">%s</span>' % (theme.DIM, tr(
                "Green lines move clearly, orange a little, red hardly more than they shake; grey ones do not move. "
                "From %d frames of your recordings in this condition.") % s["frames"]))

    @staticmethod
    def _legend(gesture):
        from . import theme
        dot = lambda colour, text: '<span style="color:%s">●</span> %s' % (colour, text)       # noqa: E731
        if gesture:
            items = [dot(theme.OK, tr("moves clearly")), dot(theme.WARN, tr("a little")),
                     dot(theme.BAD, tr("hardly more than it shakes")), dot(theme.FAINT, tr("does not move"))]
            note = ""
        else:
            items = [dot(theme.OK, tr("good")), dot(theme.WARN, tr("so-so")), dot(theme.BAD, tr("poor")),
                     dot(theme.FAINT, tr("not measured yet"))]
            note = tr("Lighter lines are further back; the rest of the face is drawn thinner and fainter than the eyes, "
                      "eyebrows and mouth. Same colour = same verdict.")
        return "&nbsp; ".join(items) + ('<br><span style="color:%s">%s</span>' % (theme.DIM, note) if note else "")

    def _shape_ready(self, g, s):
        self._shapes[g] = None if isinstance(s, Exception) else s
        if self.show_box.currentData() == g:
            self._show_gesture()

    def _record_neutral(self):
        """The relaxed face of the condition in use; afterwards its face model and every map are made again."""
        from ..conditions import effective
        from . import posture
        cond = effective(self.store.cfg)
        if self.app is None:
            return
        answers = posture.ask(self, self.store, tr("this recording"))
        if answers is None:
            return
        if not cond:
            cond = self._choose_condition(answers)
            if not cond:
                return
        answers["scenario"] = cond
        self.app.record_face(answers, lambda out: self._neutral_done(out, cond), neutral=True)
        self.train_status.setText(tr("Recording full screen…"))

    def _neutral_done(self, out, cond):
        if out is None or json.loads((out / "meta.json").read_text()).get("completed_steps", 0) < len(
                json.loads((out / "meta.json").read_text()).get("plan") or ()):
            self.train_status.setText(tr("Stopped before the end: nothing learned from it."))
            return
        from .. import gesturemaps
        from ..facemodel import learn
        from . import busy
        conds = self._conds()

        def done(reports):
            if isinstance(reports, Exception):
                self.train_status.setText(tr("Could not learn from it: %s") % reports)
                return
            self.train_status.setText(tr("Relaxed face recorded; made again with it: ") + " / ".join(reports))
            self.store.reload()
            self._train_refresh()
        busy.run("learning", tr("Learning from your recording…"),
                 lambda: [learn(condition=cond, conditions=conds)] + gesturemaps.refit_all(cond, conds), done)

    def _trained(self, out, cond, gesture):
        """After a gesture's training: the face model (built expressions), the double's timing, or its own map."""
        if out is None:
            self.train_status.setText(tr("Stopped before it began: nothing recorded."))
            return
        meta = json.loads((out / "meta.json").read_text())
        if meta.get("completed_steps", 0) < len(meta.get("plan") or ()):
            self.train_status.setText(tr("Recorded %s, but stopped early: nothing learned from it.") % out.name)
            return
        from ..facemodel import GESTURES, learn
        from . import busy
        cfg, conds = dict(self.store.cfg), self._conds()

        def work():                             # -> (double timing lines or None, report)
            if gesture.endswith("_x2"):
                from ..doubles import learn as learn_double
                lines, report, _ = learn_double(out, cfg)
                return lines, report
            if gesture in GESTURES:
                return None, learn(condition=cond, conditions=conds)
            from .. import gesturemaps
            return None, gesturemaps.fit(cond, gesture, conds)

        def done(got):
            if isinstance(got, Exception):
                self.train_status.setText(tr("Could not learn from it: %s") % got)
                return
            lines, report = got
            if lines:
                keep = [x for x in self.store.get("double_timing") if x.split()[0] not in {l.split()[0] for l in lines}]
                self.store.set("double_timing", keep + lines)
            self.train_status.setText(tr("Recorded (%s). %s") % (out.name, report))
            self.store.reload()                 # the tracker picks up the condition's new model
            self._train_refresh()
        busy.run("learning", tr("Learning from your recording…"), work, done)

    def _manage_conditions(self):
        """Add (from posture answers), rename or remove conditions."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QInputDialog, QVBoxLayout
        from . import posture
        conds = self._conds()
        d = QDialog(self)
        d.setWindowTitle(tr("Conditions"))
        lay = QVBoxLayout(d)
        lay.addWidget(label(tr("A condition = a name for how you sit (place, screen, distance, light). Recordings "
                               "made in it train its own face model."), "faint", wrap=True))
        for cnd in conds:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QLabel("%s  —  %s" % (cnd["name"], ", ".join(cnd.get(k, "") for k in ("where", "screen",
                                                                                                 "distance", "light")))), 1)
            rn = QPushButton(tr("Rename"))
            rn.clicked.connect(lambda _=False, cnd=cnd: self._rename_condition(cnd, d))
            rm = QPushButton(tr("Remove"))
            rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, cnd=cnd: self._remove_condition(cnd, d))
            h.addWidget(rn)
            h.addWidget(rm)
            lay.addWidget(w)
        add = QPushButton(tr("Add a condition…"))

        def adding():
            name, ok = QInputDialog.getText(self, tr("Add a condition"), tr("Name (e.g. bedroom, kitchen table):"))
            name = name.strip()
            if not ok or not name or any(c_["name"] == name for c_ in conds):
                return
            dlg = posture.PostureDialog(self, self.store.get("posture"), tr("this condition"), conds)
            if dlg.exec() != QDialog.Accepted:
                return
            a = dlg.answers()
            new = {"name": name, **{k: a.get(k) for k in ("where", "screen", "distance", "light", "glasses")}}
            self.store.set("scenarios", json.dumps(conds + [new]))
            d.accept()
        add.clicked.connect(adding)
        lay.addWidget(add)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def _rename_condition(self, cnd, dialog):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, tr("Rename"), tr("New name:"), text=cnd["name"])
        name = name.strip()
        conds = self._conds()
        if not ok or not name or name == cnd["name"] or any(c_["name"] == name for c_ in conds):
            return
        old = cnd["name"]
        for c_ in conds:
            if c_["name"] == old:
                c_["name"] = name
        from ..facemodel import model_path
        if model_path(old).exists():            # its face model goes along
            model_path(old).rename(model_path(name))
        self.store.set("scenarios", json.dumps(conds))
        for key in ("active_condition", "condition"):
            if self.store.get(key) == old:
                self.store.set(key, name)
        dialog.accept()

    def _remove_condition(self, cnd, dialog):
        if not sure(self, tr("Remove the condition '%s'? Its recordings stay (they count as 'other'); its face model is "
                             "removed.") % cnd["name"]):
            return
        from ..facemodel import model_path
        from ..config import archive
        archive(model_path(cnd["name"]), every_s=0)  # (kept in the history: a fitted model is never just thrown away)
        model_path(cnd["name"]).unlink(missing_ok=True)
        self.store.set("scenarios", json.dumps([c_ for c_ in self._conds() if c_["name"] != cnd["name"]]))
        for key in ("active_condition", "condition"):
            if self.store.get(key) == cnd["name"]:
                self.store.set(key, "")
        dialog.accept()

    def live(self, snap):
        if self.zones is not None:
            self.zones.live(snap)
        self.mesh_view.head(snap.live.get("head_dir") if snap is not None and snap.live else None)
        frame = snap.frame if snap is not None else None
        self.mesh_view.face_now(snap.landmarks if snap is not None else None,
                                frame.shape[1::-1] if frame is not None else None)
