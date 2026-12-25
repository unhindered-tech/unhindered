"""What takes over the camera or the screen for a while (the app window's part): calibration, recordings, minigames, the eye test and the eye overlay, the loupe and the ruler following the eyes."""
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QMessageBox
from ..i18n import tr
from . import theme
from ..system import self_command


class SessionTools:
    """Methods of the app window (ui/app.py Window)."""

    def run_exclusive(self, args, done=None):
        """Run a full-screen program (calibration, recording, game) that needs the camera: pause the
        tracker, run it, start the tracker again."""
        if self.proc:
            return
        was = self.runner is not None
        self.stop()
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(self.here))
        self.proc.setProcessChannelMode(QProcess.ForwardedChannels)

        def finished(code, _status):
            self.proc = None
            self.store.reload()                 # calibration may have changed
            if was:
                self.start()
            if done:
                done(code)
        self.proc.finished.connect(finished)
        self.pill.setText(tr("paused (full screen)"))
        self._shown = None
        for r in self.stopping:                 # the camera must be free first
            r.wait(10000)
        cmd = self_command(*args)
        self.proc.start(cmd[0], cmd[1:])

    def record_face(self, posture, done, tries=0, angles=False, neutral=False, expression=None, doubles=None,
                    try_out=False, train=None):
        """The face gesture recording in a full-screen window of the app (facerec.py); angles: with the head
        turned to each edge."""
        if getattr(self, "rec_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.record_face(posture, done, tries + 1, angles, neutral, expression,
                                                                   doubles, try_out, train)):
            return
        from .facerec import FaceRecording
        w = self.rec_window = FaceRecording(self.runner, self.here, posture, angles, neutral, expression, doubles,
                                            try_out, train)

        def finished(out):
            self.rec_window = None
            self._show_window()
            done(out)
        w.finished.connect(finished)
        w.setGeometry(self.screen().geometry())
        w.showFullScreen()
        w.activateWindow()

    def record_eyes(self, posture, done, tries=0):
        """The infrared eye recording (research, eyerec.py) in a full-screen window."""
        if getattr(self, "rec_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.record_eyes(posture, done, tries + 1)):
            return
        from .eyerec import EyeRecording
        w = self.rec_window = EyeRecording(self.runner, posture)

        def finished(out):
            self.rec_window = None
            self._show_window()
            done(out)
        w.finished.connect(finished)
        w.setGeometry(self.screen().geometry())
        w.showFullScreen()
        w.activateWindow()

    def eye_live(self, tries=0, method="reflection", overlay=False, quick=0, quiet=False, auto=False, ring=True,
                 once=False):
        """Live eye tracking (research, eyelive.py) in a full-screen window: method "reflection" (an infrared camera
        with its own light) or "face" (any camera). once: started in the background (the reading ruler), so a missing
        calibration is said once a run, not at every start."""
        if getattr(self, "rec_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.eye_live(tries + 1, method, overlay, quick, quiet, auto, ring, once)):
            return
        from .eyelive import EyeLive
        w = self.rec_window = EyeLive(self.runner, self.store, record=bool(self.store.get("eye_live_record")),
                                      method=method, auto=auto)
        w.lens_failed.connect(lambda m: self.note(m, theme.BAD))    # (a loupe that cannot start says why)
        if not quiet:                           # (started by a binding: the window stays where it is)
            w.overlaid.connect(lambda: (self._show_window(), self.open_page("Test")))   # (where the stop button is)
        if quick and w.models:                  # a quick correction (1 or 9 dots) of the last calibration
            w.quick(quick)
        if overlay:                             # straight to the ring on the desktop with the last calibration
            if not w.models:                    # (said even when started by a binding: never nothing at all)
                w.record = False                # (ended properly: it had taken the frames and switched output off)
                w.end()
                self.rec_window = None
                from ..eyegaze import calibration_problem, model_path
                text = calibration_problem(model_path(method, self.store.get("camera")), self.store.get("camera")) or tr(
                    "The eye calibration does not fit the cameras in use: calibrate your eyes again (Head & eyes page).")
                told = self.__dict__.setdefault("told_in_background", set())
                if not (once and text in told):
                    self.note(text, theme.WARN)
                if once:
                    told.add(text)
                return
            w.finished.connect(lambda: setattr(self, "rec_window", None))
            w.ring = w.lens_wanted = ring       # (ring off: following the eyes for the reading ruler only)
            w.to_overlay()
            return

        def finished():
            self.rec_window = None
            self._show_window()
            if w.saved_to is not None:
                self.note(tr("Eye test recorded: %s") % w.saved_to, theme.OK)
            if w.result is not None:            # (hands-free: how the calibration went)
                self.note(w.result[0], theme.OK if w.result[1] else theme.BAD)
            page = self.page("Magnifier")
            if page is not None and hasattr(page, "eye_status"):
                page.eye_status()
        w.finished.connect(finished)
        w.setGeometry(self.screen().geometry())
        w.showFullScreen()
        w.activateWindow()

    def record_own(self, done, tries=0):
        """Your own labelled recording (ownrec.py) in a window of its own (not full screen: label keys, buttons)."""
        if getattr(self, "rec_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.record_own(done, tries + 1)):
            return
        from .ownrec import OwnRecording
        w = self.rec_window = OwnRecording(self.runner, self.here)

        def finished(out):
            self.rec_window = None
            done(out)
        w.finished.connect(finished)
        w.show()
        w.activateWindow()

    def play_masks(self, tries=0):
        """The Face masks minigame (maskgame.py) in a full-screen window."""
        if getattr(self, "game_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.play_masks(tries + 1)):
            return
        from .maskgame import MaskGame
        self._game(MaskGame(self.runner, self.store))

    def play_song(self, tries=0):
        """The song game (songgame.py) in a full-screen window."""
        if getattr(self, "game_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.play_song(tries + 1)):
            return
        from .songgame import SongGame
        self._game(SongGame(self.runner, self.store))

    def _game(self, w):
        self.game_window = w

        def finished():
            self.game_window = None
            self._show_window()
        w.finished.connect(finished)
        w.setGeometry(self.screen().geometry())
        w.showFullScreen()
        w.activateWindow()

    def play_pong(self, posture, record, done, game="pong", tries=0):
        """Pong / Pong (side) / Bricks in a full-screen window of the app (pong.py)."""
        if getattr(self, "game_window", None) is not None or self.proc:
            return
        control = self.store.get("game_control")
        if control in ("head", "gestures") and not self._tracker_ready(
                tries, lambda: self.play_pong(posture, record, done, game, tries + 1)):
            return                              # (the mouse, keys or a controller: no camera needed)
        from .pong import PongWindow, game_gestures
        w = self.game_window = PongWindow(self.runner, self.here, posture, record, game, control=control,
                                          gestures=game_gestures(self.store))

        def finished(result):
            self.game_window = None
            self._show_window()
            done(result)
        w.finished.connect(finished)
        w.setGeometry(self.screen().geometry())
        w.showFullScreen()
        w.activateWindow()

    def calibrate(self, tries=0):
        """Calibration in a full-screen window of the app, over the running tracker (calibrate.py)."""
        if getattr(self, "cal_window", None) is not None or self.proc:
            return
        if not self._tracker_ready(tries, lambda: self.calibrate(tries + 1)):
            return
        from .calibrate import CalibrationWindow
        w = self.cal_window = CalibrationWindow(self.runner)

        def done(saved):
            self.cal_window = None
            if saved:
                self.store.reload()             # the engine gets the new calibration
                self._ask_centre()
                if self.runner and getattr(self.runner, "uncal_off", False):
                    self.runner.uncal_off = False
                    self.runner.set_on(True)    # first calibration done: tracking on
            self._show_window()
        w.finished.connect(done)
        w.setGeometry(self.screen().geometry())     # also without a window manager
        w.showFullScreen()
        w.activateWindow()

    def _ask_centre(self):
        """After calibration: a head that turns much further one way (or "as far as I can" was used) -> offer the
        middle of the range as the screen centre. Changeable later on the Head page."""
        from ..config import load_calibration, uneven
        text = uneven(load_calibration())
        if not text:
            return
        yes = QMessageBox.question(
            self, tr("Screen centre"), tr("Your head turns further one way than the other (%s, degrees from where you "
            "looked at the centre).\n\nPut the screen centre in the middle of your range of motion? Then each side "
            "gets half of it, so both screen edges are as easy to reach.\n(You can change this on the Head page.)")
            % text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes
        self.store.set("centre_mode", "range" if yes else "look")

    def eye_overlay_on(self):
        return getattr(getattr(self, "rec_window", None), "phase", None) == "overlay"

    def stop_eye_overlay(self):
        if self.eye_overlay_on():
            self.rec_window.end()

    def _ruler_gaze(self):
        """For the reading ruler: (eyes followed now, where they look in desktop px or None while blinking / lost)."""
        if not self.eye_overlay_on():
            return False, None
        w = self.rec_window
        if w.gaze is None or w.blinking:
            return True, None
        g = w.screen().geometry()
        return True, (g.x() + float(w.gaze[0]) * g.width(), g.y() + float(w.gaze[1]) * g.height())

    def toggle_eye_loupe(self):
        """The loupe that follows the eyes on (the eye overlay with the last eye calibration; a loupe zoom when the
        magnify setting is not a loupe) or off. Eye tracking that the reading ruler uses goes on without it."""
        if self.eye_overlay_on():
            live = self.rec_window
            if not getattr(self, "_ruler_overlay", False):
                self.stop_eye_overlay()
            else:                               # (the ruler follows the eyes too: only the loupe goes or comes)
                live.lens_wanted = live.lens is None
                if live.lens_wanted and not str(self.store.get("eye_lens")).startswith("loupe"):
                    self.store.set("eye_lens", "loupe2")
                live._lens()
            return
        if not str(self.store.get("eye_lens")).startswith("loupe"):
            self.store.set("eye_lens", "loupe2")
        self.eye_live(method=self.eye_method(), overlay=True, quiet=True)

    def _ruler_eyes(self):
        """The reading ruler following the eyes: eye tracking runs for it (no ring on the desktop, no loupe), and
        stops when the ruler no longer needs it (unless the loupe still runs)."""
        want = bool(self.store.get("ruler_on")) and self.store.get("ruler_follow") == "eyes"
        if want and not self.eye_overlay_on() and getattr(self, "rec_window", None) is None and self.runner:
            self._ruler_overlay = True
            self.eye_live(method=self.eye_method(), overlay=True, quiet=True, ring=False, once=True)
        elif not want and getattr(self, "_ruler_overlay", False):
            self._ruler_overlay = False
            live = getattr(self, "rec_window", None)
            if self.eye_overlay_on() and getattr(live, "lens", None) is None:
                self.stop_eye_overlay()

    def eye_method(self):
        """How the eyes are found with the camera in use: "reflection" (an infrared camera with its own light) or
        "face" (any camera). Without a running tracker: the method that has a calibration (infrared first)."""
        engine = self.runner.engine if self.runner is not None else None
        tracker = getattr(engine, "tracker", None) if engine is not None else None
        if tracker is not None:
            return "reflection" if getattr(tracker, "infrared", False) else "face"
        from ..eyegaze import calibrated_cameras
        return "reflection" if calibrated_cameras("reflection") and not calibrated_cameras("face") else "face"
