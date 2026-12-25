"""Live page: camera view, what is recognised now, and the first-steps (Setup) card."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..bindings import KEY_ACTIONS, action_name, describe
from . import theme
from ..i18n import tr
from .widgets import CameraView, CamStrip, CurveView, FlowLayout, HeadView, Page, StickView, gesture_text, label




SETUP_ROWS = (("cal", "1. Calibrate your head range"), ("face", "2. Fit face gestures to you"),
              ("bind", "3. What does what (Bindings)"), ("hand", "4. Camera mouse"))


SETUP_BUTTONS = ("Calibrate…", "Record (2.5 min)", "Fit from latest recording", "Open Bindings", "Open Camera mouse")


class SetupCard:
    """The first steps, each with its state and a button, so no needed switch stays hidden."""

    def __init__(self, page, store, app):
        self.store, self.app = store, app
        c = page.card("Setup", None)
        self.rows = {}
        for key, title in SETUP_ROWS:
            state = label("", None, wrap=True)
            box = QWidget()
            h = FlowLayout(box)                 # (its buttons wrap: big letters)
            buttons = []
            for text, fn in self.actions(key):
                b = QPushButton(tr(text))
                b.clicked.connect(fn)
                h.addWidget(b)
                buttons.append(b)
            h.addStretch(1)
            name = label(title, "cardtitle")    # (wraps only when the card is narrow: big letters)
            name.setWordWrap(c.narrow)
            c.names.append(name)
            c.grid.addWidget(name, c.row, 0)
            c.grid.addWidget(state, c.row, 1, 1, 2)
            c.grid.addWidget(box, c.row, 3)
            c.row += 1
            self.rows[key] = (state, buttons)
        c.grid.setColumnStretch(1, 2)           # (the state's words get the room: they ran down a narrow column)
        store.changed.connect(lambda k: self.refresh())
        self.refresh()

    def actions(self, key):
        app = self.app
        if key == "cal":
            return [(SETUP_BUTTONS[0], app.calibrate)]
        if key == "face":
            return [(SETUP_BUTTONS[1], lambda: app.open_page("Training") and app.page("Training").start("face")),
                    (SETUP_BUTTONS[2], lambda: app.page("Face & mouth")._fit())]
        if key == "bind":
            return [(SETUP_BUTTONS[3], lambda: app.open_page("Bindings"))]
        return [(SETUP_BUTTONS[4], lambda: app.open_page("Camerapad"))]

    def refresh(self):
        from ..config import CALIBRATION
        from ..facemodel import FaceModel
        ok, todo = theme.OK, theme.WARN
        s = self.store
        st = lambda key, text, good: (self.rows[key][0].setText(("✓ " if good else "• ") + text),
                                      self.rows[key][0].setStyleSheet("color: %s" % (ok if good else todo)))
        from ..config import load_calibration, lopsided
        odd = lopsided(load_calibration()) if CALIBRATION.exists() else []
        if odd:
            side, v, other = odd[0]
            prev = CALIBRATION.with_name("calibration.toml.prev").exists()
            st("cal", tr("done, but %s is only %.0f° (the other side %.0f°): probably confirmed too early. A tiny "
                         "turn that way reaches the screen edge. Calibrate again.") % (tr(side), v, other)
               + (" " + tr("(Or restore the previous one on the Head page.)") if prev else ""), False)
        else:
            st("cal", tr("done") if CALIBRATION.exists() else tr("not yet: the pointer uses rough defaults"), CALIBRATION.exists())
        from ..facemodel import path_for
        m = FaceModel(path_for(s.cfg))
        st("face", tr("fitted (recording %s)") % m.session if m.ready else tr("not yet: fixed first-guess thresholds"), m.ready)
        mode = s.get("mode")
        from ..bindings import active
        here = active(s.get("bindings"), mode)
        st("bind", "; ".join("%s → %s" % (describe(b["trigger"]), action_name(b["action"]).split(" (")[0].lower()
                                          + (" " + b["keys"] if b["action"] in KEY_ACTIONS else "")) for b in here[:4])
           + (" …" if len(here) > 4 else "") if here else tr("nothing in this mode yet"), bool(here))
        from ..bindings import POINTER
        movers = [describe(b["trigger"]) for b in active(s.get("bindings"), mode) if b["action"] == POINTER]
        st("hand", (tr("on: %s moves the pointer") % ", ".join(movers)) if s.get("touchpad") and movers else
           (tr("off") if not s.get("touchpad") else tr("nothing moves the pointer in this mode")), bool(s.get("touchpad") and movers))


class NoFace:
    """Whether to say that no face is found: "never" when the camera has not seen a face for NEVER_S since tracking
    started (something is wrong: covered, the wrong camera, too dark, or a face the tracker cannot find), "lost" when
    a face seen before has been gone for LOST_S (often just away from the computer), else None."""
    NEVER_S = 30.0
    LOST_S = 30.0

    def __init__(self):
        self.seen, self.since = False, None

    def update(self, live, now):
        if live is None:                        # the tracker is not running: start afresh next time
            self.seen, self.since = False, None
            return None
        if live.get("face") or live.get("face_off"):     # (face tracking switched off: nothing to say)
            self.seen, self.since = live.get("face", False), None
            return None
        if self.since is None:
            self.since = now
        gone = now - self.since
        if not self.seen and gone >= self.NEVER_S:
            return "never"
        if self.seen and gone >= self.LOST_S:
            return "lost"
        return None


class BreakTimer:
    """A reminder to rest the neck: after `every` seconds of active use (tracking on and the face seen), due() is
    True once; a real pause (not in use for PAUSE_S, e.g. tracking off or away) starts the count again, so a break
    just taken is not followed by a reminder. After a reminder the count starts again."""
    PAUSE_S = 120.0

    def __init__(self, every):
        self.every, self.used, self.idle, self.last = every, 0.0, 0.0, None

    def update(self, active, now):
        dt = 0.0 if self.last is None else min(now - self.last, 5.0)
        self.last = now
        if active:
            self.used, self.idle = self.used + dt, 0.0
        else:
            self.idle += dt
            if self.idle >= self.PAUSE_S:
                self.used = 0.0
        if self.every and self.used >= self.every:
            self.used = 0.0
            return True
        return False


NO_FACE = {"never": "The camera has not seen a face since tracking started. Is the camera uncovered and pointed at "
                    "you, with enough light on your face? Or is another camera chosen (General page)? Faces with "
                    "half or more covered (a breathing mask, for example) may not be found at all.",
           "lost": "No face seen for a while: away from the computer? Everything that needs your face waits until "
                   "it is back."}
NO_FACE_BUTTONS = (("General", "Choose another camera"), ("Camerapad", "Hand gestures"), ("Voice", "Voice"),
                   ("Markers", "Printed markers"))       # (page, button)


class LivePage(Page):
    def __init__(self, store, app=None):
        super().__init__("Live", "What the tracker sees and does right now. End (or the button at the top) "
                                 "turns tracking on/off.")
        self.store = store
        # first start: not calibrated yet -> tracking output starts off (app.py), say why
        self.notice = self.card("Not calibrated yet", "Tracking output is off so the pointer does not jump around "
                                "with rough default ranges. Calibrate once (about a minute): look at 5 marks with "
                                "your head, End or Space at each.")
        nb = QWidget()
        nh = QHBoxLayout(nb)
        nh.setContentsMargins(0, 0, 0, 0)
        for text, fn, name in (("Calibrate now", lambda: app and app.calibrate(), "primary"),
                               ("Turn on anyway", lambda: app and app.runner and app.runner.set_on(True), None)):
            b = QPushButton(tr(text))
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn)
            nh.addWidget(b)
        nh.addStretch(1)
        self.notice.wide(nb)
        self.no_face = self.card("No face found", None)      # (shown by the app: NoFace)
        self.no_face_text = self.no_face.wide(label("", "help", wrap=True))
        self.no_face.wide(label("Without your face you can still use: hand gestures (Camera mouse), sounds and voice "
                                "(Voice), a printed marker as a pointer (Head page).", "help", wrap=True))
        fb = QWidget()
        fh = QHBoxLayout(fb)
        fh.setContentsMargins(0, 0, 0, 0)
        for page, text in NO_FACE_BUTTONS:
            b = QPushButton(tr(text))
            b.clicked.connect(lambda _=False, pg=page: app and app.open_page(pg))
            fh.addWidget(b)
        fh.addStretch(1)
        self.no_face.wide(fb)
        self.no_face.setVisible(False)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)
        self.cam = CameraView(400, 300)
        self.cam.show_face = True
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
        self.values = label("", None)
        self.values.setStyleSheet("font-family: monospace; font-size: 10.5pt")
        v.addWidget(self.values)
        v.addWidget(label("Head (dot) and raw head (ring) against your calibrated screen:", "faint", wrap=True))
        self.head = HeadView()
        v.addWidget(self.head)
        games = QWidget()
        gh = QHBoxLayout(games)
        gh.setContentsMargins(0, 0, 0, 0)
        self.stick, self.curve = StickView(), CurveView()
        gh.addWidget(self.stick)
        gh.addWidget(self.curve)
        gh.addStretch(1)
        self.games = games
        v.addWidget(games)
        v.addWidget(label("On now:", "faint"))
        self.trig = label("–", None, wrap=True)
        self.trig.setStyleSheet("color: %s; font-weight: 600" % theme.OK)
        v.addWidget(self.trig)
        v.addStretch(1)
        right.setFixedWidth(430)                # fixed: changing text must not resize the camera view
        self.values.setFixedHeight(150)
        self.values.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.values.setWordWrap(True)
        self.trig.setFixedHeight(44)
        h.addWidget(right)
        self.widget_(row)
        self.setup = SetupCard(self, store, app) if app else None

    def show_no_face(self, state):
        """state: NoFace's answer (None hides the card)."""
        if state is None:
            if not self.no_face.isHidden():
                self.no_face.setVisible(False)
            return
        text = tr(NO_FACE[state])
        if self.no_face_text.text() != text:
            self.no_face_text.setText(text)
        if self.no_face.isHidden():
            self.no_face.setVisible(True)

    def live(self, snap):
        cfg, cal = self.store.cfg, self.store.cal
        live = snap.live if snap else None
        from ..config import CALIBRATION
        self.notice.setVisible(not CALIBRATION.exists())
        self.cam.update_from(snap, cfg)
        has_cams = snap is not None and bool(getattr(snap, "cams", None))
        if self.cam_strip.isVisible() != has_cams:
            self.cam_strip.setVisible(has_cams)
        if has_cams:
            self.cam_strip.update_from(snap)
        self.head.update_from(live, cfg, cal)
        self.games.setVisible(cfg["mode"] == "joystick")
        if cfg["mode"] == "joystick":
            self.stick.update_from(live)
            self.curve.update_from(live, cfg, cal)
        if not live:
            self.values.setText(tr("tracker not running"))
            self.trig.setText("–")
            return
        flags = [n for n in ("frozen", "typing", "click", "right_click", "keys", "magnifier", "hand") if live.get(n)]
        if live.get("dwell", 0) > 0.05:
            flags.append("dwell %d%%" % (100 * live["dwell"]))
        if cfg["touchpad"] and live.get("touchpad") and not live["touchpad"].startswith("nothing"):
            flags.append("\ncamera mouse: " + live["touchpad"])
        if live.get("face"):
            self.values.setText(tr("%s   %d fps   profile %s\nyaw   %+6.1f°\npitch %+6.1f°\nroll  %+6.1f°\nmouth  %5.2f%s\n%s") % (
                tr("ON") if live["on"] else tr("OFF"), live["fps"], live["profile"], live["yaw"], live["pitch"], live["roll"],
                live["mouth"], "" if live["mouth_cal"] else " (not calibrated)", " ".join(flags)))
        else:
            self.values.setText(tr("%s   %d fps\nno face") % (tr("ON") if live["on"] else tr("OFF"), live["fps"]))
        self.trig.setText(gesture_text(set(live["triggers"]) | set(snap.active or ()) | set(snap.counts or ()),
                                       snap.counts))
