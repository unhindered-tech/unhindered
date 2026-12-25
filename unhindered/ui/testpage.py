"""Test page: try gestures freely and see what is recognised and what the bindings would do (training and maps:
the Maps page, mapspage.py)."""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..bindings import KEY_ACTIONS, action_name, describe
from ..gesturenames import FACE, FACE_THR
from . import theme
from ..i18n import tr
from .widgets import Bar, CameraView, CamStrip, FlowLayout, Page, button, combo, gesture_text, label
from .widgets import lab as experimental_only


class TestPage(Page):
    """In-app gesture test (was --gesture-test): what is recognised right now; no clicks are sent by
    this page (bindings still act while tracking is on: turn it off with End to try freely)."""
    wants_gestures = True
    wants_pad = True

    def __init__(self, store, app=None):
        super().__init__("Test", "Try gestures and see what is recognised and what your bindings would do. Training "
                                 "and the maps of where each gesture works are on the Maps page.")
        self.store, self.app = store, app
        from PySide6.QtWidgets import QCheckBox
        self.dry = QCheckBox(tr("Try freely: nothing is clicked or moved while this page is open"))
        self.dry.setChecked(True)
        from .widgets import wrapping
        self.widget_(wrapping(self.dry))
        eyes = button(tr("Live eye tracking (infrared camera, research)…"))
        eyes.setToolTip(tr("a short calibration, then a dot follows where you look, with your head, gestures and "
                           "what your bindings would do"))
        eyes.clicked.connect(lambda: self.app and self.app.eye_live(method="reflection"))
        eyes2 = button(tr("… with a normal camera"))
        eyes2.setToolTip(tr("the same without infrared: the eyes are found by the face tracker (any camera)"))
        eyes2.clicked.connect(lambda: self.app and self.app.eye_live(method="face"))
        eyes3 = button(tr("Eye overlay (last calibration)"))
        eyes3.setToolTip(tr("a ring over your programs where you look, with the calibration you made last (the "
                            "camera kind chosen: infrared, else the normal camera's)"))
        eyes3.clicked.connect(lambda: self.app and self.app.eye_live(
            method="reflection" if self._infrared() else "face", overlay=True))
        fix1 = button(tr("Correct (1 dot)"))
        fix1.setToolTip(tr("after moving a camera: look at the middle dot, the last calibration is shifted to fit"))
        fix1.clicked.connect(lambda: self.app and self.app.eye_live(
            method="reflection" if self._infrared() else "face", quick=1))
        fix9 = button(tr("Correct (9 dots)"))
        fix9.setToolTip(tr("after moving a camera: nine quick dots; shift, stretch and tilt are corrected"))
        fix9.clicked.connect(lambda: self.app and self.app.eye_live(
            method="reflection" if self._infrared() else "face", quick=9))
        self.eye_record = QCheckBox(tr("Record the eye pictures while testing"))
        self.eye_record.setToolTip(tr("every frame while the live eye test is open: small pictures of both eyes, the "
                                      "head's numbers and where the estimate was; nothing else of the camera picture. "
                                      "Saved on this computer, in eye-tests"))
        self.eye_record.setChecked(bool(store.get("eye_live_record")))
        self.eye_record.toggled.connect(lambda v: store.set("eye_live_record", bool(v)))
        self.stop_overlay = QPushButton(tr("Stop the eye overlay"))
        self.stop_overlay.setObjectName("danger")
        self.stop_overlay.setVisible(False)
        self.stop_overlay.clicked.connect(self._stop_overlay)
        from ..eyegaze import HOLD, SMOOTH
        eyecard = self.card("Eye tracking (research)", "Test where you look, follow it on the desktop, and how the "
                            "estimate is steadied: holding still while you look at one spot, and smoothing so it "
                            "glides instead of jumping (more = calmer but later).")
        experimental_only(store, eyecard)

        def row(*widgets):                      # (a few buttons per row, wrapping: never wider than the window)
            r = QWidget()
            h = FlowLayout(r)
            h.setContentsMargins(0, 0, 0, 0)
            for w_ in widgets:
                h.addWidget(w_)
            h.addStretch(1)
            return r
        eyecard.add(tr("Test"), row(eyes, eyes2))
        eyecard.add(tr("Follow"), row(eyes3, self.stop_overlay))
        eyecard.add(tr("After moving a camera"), row(fix1, fix9))
        eyecard.add("", self.eye_record)
        combo(store, eyecard, "eye_stabilise", "Holding still", [(k, k) for k in HOLD],
               "off / light / steady: the estimate holds still while you look at one spot")
        combo(store, eyecard, "eye_smooth", "Smoothing", [(k, k) for k in SMOOTH],
               "off / light / medium / strong: jumps glide (later at a new spot)")
        combo(store, eyecard, "eye_lens", "Magnify where you look",
              [("off", tr("off")), ("loupe2", tr("loupe 2x")), ("loupe3", tr("loupe 3x")),
               ("2x", tr("whole screen 2x")), ("3x", tr("whole screen 3x"))],
              "with the eye overlay. Loupe: the part you look at, enlarged just below it; it holds still while you read "
              "in it, moves on near its sides, and goes to another spot when your eyes rest there; blinks are "
              "ignored. Whole screen: the desktop's own magnifier, drifting towards where you look")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)
        self.cam = CameraView(320, 240)         # (grows with the window; small enough for a narrow one)
        self.cam.show_face = True             # (were never drawn on the Test page)
        self.cam_strip = CamStrip()             # every extra camera (General page: More cameras)
        self.cam_strip.setVisible(False)
        cams = QWidget()
        cv = QVBoxLayout(cams)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.addWidget(self.cam, 3)
        cv.addWidget(self.cam_strip, 1)
        h.addWidget(cams, 3)
        right = QWidget()
        v = QVBoxLayout(right)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(label("On now", "cardtitle"))
        self.on = label("–", None, wrap=True)
        self.on.setStyleSheet("color: %s; font-size: 13pt; font-weight: 600" % theme.OK)
        v.addWidget(self.on)
        v.addWidget(label("Your bindings would do", "cardtitle"))
        self.would = label("–", None, wrap=True)
        self.would.setStyleSheet("color: %s; font-weight: 600" % theme.WARN)
        v.addWidget(self.would)
        v.addWidget(label("Repeats (twice or more, quickly)", "cardtitle"))
        self.doubles = label("–", None, wrap=True)
        v.addWidget(self.doubles)
        v.addWidget(label("Hands", "cardtitle"))
        self.hands = label("–", None, wrap=True)
        v.addWidget(self.hands)
        v.addWidget(label("Camera mouse (try-out)", "cardtitle"))
        self.pad = label("–", None, wrap=True)
        v.addWidget(self.pad)
        v.addStretch(1)
        self.fps = label("", "faint")
        v.addWidget(self.fps)
        right.setFixedWidth(300)                # fixed: changing text must not resize the camera view
        for lab in (self.on, self.would, self.doubles, self.hands, self.pad):
            lab.setFixedHeight(48)
            lab.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        h.addWidget(right)
        self.widget_(row)
        c = self.card("Face gestures", "bar = now, red line = where it counts")
        from .widgets import search_field
        self.search = ""
        c.wide(search_field(self._search))
        grid = FlowLayout(spacing=12)          # (as many per row as fit: three did not with big letters)
        self.face_grid, self.face_boxes = grid, []      # [(box, name, shown)] in order, for the search
        self.bars = {}
        for i, name in enumerate(list(FACE) + ["Mouth_Open", "Nod", "Shake"]):
            box = QWidget()
            vv = QVBoxLayout(box)
            vv.setContentsMargins(0, 0, 0, 0)
            vv.setSpacing(2)
            lab = QLabel(describe(name))
            bar = Bar()
            bar.setAccessibleName(describe(name))
            vv.addWidget(lab)
            vv.addWidget(bar)
            self.bars[name] = (lab, bar)
            grid.addWidget(box)
            self.face_boxes.append((box, name, describe(name)))
        holder = QWidget()
        holder.setLayout(grid)
        c.wide(holder)
        self.events = []
        # gestures not built yet (all that could be supported; experimental features only): raw measurements, no
        # thresholds of yours, no rules; usable in bindings later
        from ..experimental import BLEND, Flick, NodShake
        self.exp_card = self.card("Not built yet (try-out)", "Bars: raw strength 0 to 1, not fitted to you. Watch "
                                  "which ones move clearly when you make them, and which also move when you don't.")
        grid = FlowLayout(spacing=12)
        self.exp_grid, self.exp_boxes = grid, []
        self.exp_bars = {}
        names = [(n, shown) for n, (shown, _) in BLEND.items()] + [
            ("Flick_Left", "Head flick: left"), ("Flick_Right", "Head flick: right"), ("Flick_Up", "Head flick: up"),
            ("Flick_Down", "Head flick: down")]
        # (per-side puff bars removed: turning the head changed them as much as a puff)
        for i, (name, shown) in enumerate(names):
            box = QWidget()
            vv = QVBoxLayout(box)
            vv.setContentsMargins(0, 0, 0, 0)
            vv.setSpacing(2)
            vv.addWidget(QLabel(tr(shown)))
            bar = Bar()
            bar.setAccessibleName(tr(shown))
            vv.addWidget(bar)
            self.exp_bars[name] = bar
            grid.addWidget(box)
            self.exp_boxes.append((box, name, tr(shown)))
        holder = QWidget()
        holder.setLayout(grid)
        self.exp_card.wide(holder)
        self.nodshake, self.flick, self.flicked = NodShake(), Flick(), {}
        experimental_only(store, self.exp_card)

    def _search(self, text):
        """Only the gestures whose name matches, closed up (the ones not built yet too, when shown)."""
        from .widgets import matches
        self.search = text
        for grid, boxes in ((self.face_grid, self.face_boxes), (self.exp_grid, self.exp_boxes)):
            for box, name, shown in boxes:      # (hidden ones take no room in the flow: the rest close up)
                box.setVisible(not text or matches(text, shown, name))
            grid.invalidate()

    def _infrared(self):
        """Is the main camera an infrared one (its eyes found by reflections)?"""
        runner = getattr(self.app, "runner", None) if self.app is not None else None
        engine = getattr(runner, "engine", None) if runner is not None else None
        tracker = getattr(engine, "tracker", None) if engine is not None else None
        return bool(getattr(tracker, "infrared", False))

    def _overlay_window(self):
        w = getattr(self.app, "rec_window", None) if self.app is not None else None
        return w if getattr(w, "phase", None) == "overlay" else None

    def _stop_overlay(self):
        if self.app is not None:
            self.app.stop_eye_overlay()

    def live(self, snap, events_log=()):
        on = self._overlay_window() is not None
        if self.stop_overlay.isVisible() != on:
            self.stop_overlay.setVisible(on)
        pad = snap.pad if snap else None
        self.cam.update_from(snap, self.store.cfg, zone=True, pinch=pad[2] if pad else None)
        has_cams = snap is not None and bool(getattr(snap, "cams", None))
        if self.cam_strip.isVisible() != has_cams:
            self.cam_strip.setVisible(has_cams)
        if has_cams:
            self.cam_strip.update_from(snap)
        if not snap:
            self.on.setText(tr("tracker not running"))
            return
        now = time.monotonic()
        from ..bindings import MARKER
        markers = {t for t in (snap.live or {}).get("triggers", ()) if t in MARKER}     # (printed markers held up)
        self.on.setText(gesture_text(set(snap.active) | markers | set(snap.counts or ()), snap.counts, 10))
        # what the bindings of this mode would do now (also while "try freely" keeps them from acting)
        from ..bindings import active
        recent = {n for t, n in events_log if now - t < 1.5}
        on = set(snap.live["triggers"]) | recent
        mode = self.store.get("mode")
        acts = ["%s%s  ← %s" % (action_name(b["action"]).split(" (")[0], " " + b["keys"] if b["action"] in KEY_ACTIONS else "",
                                describe(b["trigger"])) for b in active(self.store.get("bindings"), mode)
                if b["trigger"] in on]
        self.would.setText("\n".join(acts) or "–")
        recent = ["%s (%.0f s ago)" % (describe(n), now - t) for t, n in reversed(events_log) if now - t < 10]
        self.doubles.setText("  ".join(recent) or "–")
        from ..abilities import enabled
        self.hands.setText("\n".join("%s: %s %.2f, %d fingers %s" % (hd["side"] or "?", hd["gesture"] or "-", hd["score"],
                                                                     hd["count"], " ".join(hd["shapes"])) for hd in snap.hands)
                           or (tr("no hand") if enabled(self.store.cfg, "hands") else
                               tr("switched off (Features page)")))
        self.pad.setText(tr("pinch to point") if not pad or pad[0] is None else tr("pointer at %d%%, %d%%%s") % (
            pad[0][0] / 10, pad[0][1] / 10, "   OK: BUTTON DOWN" if pad[1] else ""))
        if self.exp_card.isVisible():
            from ..experimental import blend_values
            for name, (_, v) in blend_values(snap.blend or {}).items():
                self.exp_bars[name].set(v if snap.blend else None, [], theme.ACCENT)
            live_ = snap.live or {}
            fl = self.flick(live_.get("yaw") if live_.get("face") else None, live_.get("pitch"), snap.t)
            if fl:
                self.flicked[fl] = snap.t
            for name in ("Flick_Left", "Flick_Right", "Flick_Up", "Flick_Down"):
                lit = snap.t - self.flicked.get(name, -9) < 0.5      # shown for half a second
                self.exp_bars[name].set(1.0 if lit else 0.0, [], theme.OK if lit else theme.ACCENT)
        head = snap.live or {}
        nods = dict(zip(("Nod", "Shake"), self.nodshake(head.get("yaw") if head.get("face") else None,
                                                        head.get("pitch"), snap.t)))
        for name, (lab, bar) in self.bars.items():
            if name in nods:                    # (how far a nod or shake is: full = it counts)
                bar.set(nods[name], [(0.99, theme.BAD)], theme.OK if nods[name] >= 1 else theme.ACCENT)
                continue
            if name == "Mouth_Open":
                live_ = snap.live or {}
                mouth_on = "Mouth_Open" in live_.get("triggers", ())
                bar.set(live_.get("mouth"), [(self.store.get("mouth_open"), theme.BAD)], theme.OK if mouth_on else theme.ACCENT)
                continue
            on = name in snap.active
            if lab.property("on") != on:        # restyling costs; only on a change
                lab.setProperty("on", on)
                if lab.property("base") is None:
                    lab.setProperty("base", lab.text().lstrip("●○ "))
                lab.setText(("● " if on else "○ ") + lab.property("base"))     # (a shape, not only a colour)
                lab.setStyleSheet("color: %s; font-weight: %s" % (theme.OK if on else theme.TEXT, 600 if on else 400))
            seen = name in (snap.seen or ())     # bar green as soon as it counts (as on the Face page)
            bar.set(snap.face.get(name), [(snap.thr.get(name, FACE_THR[name]), theme.BAD)],
                    theme.OK if on or seen else theme.ACCENT)
        live = snap.live
        self.fps.setText(tr("%d fps   tracking %s") % (live["fps"], tr("ON") if live["on"] else tr("OFF")))
