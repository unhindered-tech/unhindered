"""Head & eyes page (input): calibration, which head movements count, the eyes (printed markers: markerspage.py). The pointer's
behaviour (mode, speed, steadiness) is on the Mouse page (mousepage.py)."""
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from ..i18n import tr
from . import theme
from .widgets import HeadView, Page, check, combo, lab, label, slider


MODE_CHOICES = [("screen", "Desktop: head points at the screen"), ("joystick", "Games: head = joystick"),
                ("direct", "Mouse-like: head moves like a mouse"),
                ("gestures", "Gestures only: the head does not move the pointer")]


class HeadPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Head & eyes", "What the camera reads from your head and eyes: calibration, which movements "
                                        "count, the eyes. How the pointer moves is on the Mouse page.")
        s = store
        self.app, self.store = app, store
        c = self.card("Calibration", "How far you can turn and nod comfortably: that range then covers the "
                      "screen. Each new calibration keeps the one before it; restoring swaps them back.")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        calibrate = QPushButton(tr("Calibrate head movement…"))
        calibrate.setObjectName("primary")
        calibrate.clicked.connect(lambda: app and app.calibrate())
        restore = QPushButton(tr("Restore the previous calibration"))
        restore.clicked.connect(self._restore)
        h.addWidget(calibrate)
        h.addWidget(restore)
        h.addStretch(1)
        c.wide(row)
        self.restored = c.wide(label("", "faint"))
        self.head = HeadView()
        self.head.setFixedSize(280, 150)
        c.wide(self.head)
        c = self.card("Head movement", "What the camera reads from your head. How the pointer then moves (the mode, "
                      "speed, steadiness, reversing) is on the Mouse page.")
        check(s, c, "use_yaw", "Turn left/right (yaw)", "")
        check(s, c, "use_pitch", "Look up/down (pitch)", "")
        slider(s, c, "roll_deadzone", "Tilt needed", 3, 30, 1, "°", "how far to tilt for the triggers 'Tilt head left/right'")
        check(s, c, "tilt_compensate", "Tilt does not move the pointer", "tilting turns the head a little too; calibration measures it")
        check(s, c, "eye_compensate", "Eyes up/down do not move the pointer",
              "looking up/down with only your eyes shifts the measured head pitch; this removes it")
        slider(s, c, "eye_pitch_gain", "Eye correction", 0, 6, 0.1, "°", "how much; measured 2.2-3.6 for you")
        check(s, c, "smoothing_off", "Smoothing off (diagnosis)", "raw head movement straight to the pointer: shaky")
        self._eyes_card()
        self.store = store

    def _eyes_card(self):
        """The eyes: their calibration (for the loupe and the reading ruler that follow them) and how steady the
        estimate is."""
        s, app = self.store, self.app
        c = self.card("Eyes", "Where you look, from the camera: used by the loupe and the reading ruler that follow "
                      "your eyes (Visual aids). Calibrate once; it is kept. Within a few lines, not to a word: the "
                      "head pointer is more precise.")
        lab(s, c)
        self.eye_state = c.wide(label("", "help", wrap=True))
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        calibrate = QPushButton(tr("Calibrate my eyes…"))
        calibrate.setToolTip(tr("a few minutes: look at dots, then move your head a little; it is kept"))
        calibrate.clicked.connect(lambda: app and app.eye_live(method=app.eye_method(), auto=True))
        correct = QPushButton(tr("Correct with one dot"))
        correct.setToolTip(tr("after you or the camera moved: look at the middle dot, the calibration is shifted"))
        correct.clicked.connect(lambda: app and app.eye_live(method=app.eye_method(), quick=1, auto=True))
        self.eye_buttons = (calibrate, correct)
        h.addWidget(calibrate)
        h.addWidget(correct)
        h.addStretch(1)
        c.wide(row)
        from ..eyegaze import HOLD, SMOOTH
        combo(s, c, "eye_stabilise", "Holding still", [(k, tr(k)) for k in HOLD],
              "how firmly the eye estimate holds still while you look at one spot")
        combo(s, c, "eye_smooth", "Smoothing", [(k, tr(k)) for k in SMOOTH],
              "how softly the eye estimate glides to a new spot (stronger: later)")
        check(s, c, "eye_learn_clicks", "Better with every click",
              "while the eyes are followed (loupe, reading ruler), each left click is taken as a calibration point: "
              "you look where you click. Clicks far from where the eyes seemed to look are left out")
        forget = QPushButton(tr("Forget what clicks taught"))
        forget.setToolTip(tr("back to the calibration as it was made (and corrected with dots)"))
        forget.clicked.connect(self._forget_clicks)
        self.eye_buttons = self.eye_buttons + (forget,)
        c.add("", forget)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.eye_status()

    def eye_status(self):
        """Whether the eyes are calibrated, and when."""
        from .accesspage import eye_state
        text, ok = eye_state(self.app)
        self.eye_state.setText(text)
        self.eye_state.setStyleSheet("color: %s" % (theme.OK if ok else theme.WARN))
        self.eye_buttons[1].setEnabled(ok)
        from ..eyegaze import saved_clicks
        live = getattr(self.app, "rec_window", None) if self.app is not None else None
        n = len(live.clicks.pairs) if getattr(live, "clicks", None) is not None else \
            saved_clicks(self._eye_file())
        self.eye_buttons[2].setEnabled(ok and n > 0)
        if ok and n:
            self.eye_state.setText(self.eye_state.text() + " " + tr("Improved by %d clicks.") % n)

    def _eye_file(self):
        from ..eyegaze import model_path
        return model_path(self.app.eye_method() if self.app is not None else "face", self.store.get("camera"))

    def _forget_clicks(self):
        from ..eyegaze import ClickLearner, forget_clicks
        live = getattr(self.app, "rec_window", None) if self.app is not None else None
        if getattr(live, "clicks", None) is not None:
            live.clicks = ClickLearner()        # (the eyes being followed now: at once)
        forget_clicks(self._eye_file())
        self.eye_status()

    def _restore(self):
        from ..config import restore_calibration
        if restore_calibration():
            self.store.reload()                 # the tracker gets it at once
            self.restored.setText(tr("Restored the previous calibration (press again to undo)."))
        else:
            self.restored.setText(tr("There is no previous calibration yet."))

    def live(self, snap):
        cfg, cal = self.store.cfg, self.store.cal
        live = snap.live if snap else None
        self.head.update_from(live, cfg, cal)
