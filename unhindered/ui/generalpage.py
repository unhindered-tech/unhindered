"""General page: camera, language, start-up, on/off key and other app-wide settings."""
import time
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget
from ..i18n import tr
from ..system import camera_name, cameras
from . import theme
from .widgets import FlowLayout, Page, check, combo, label, named, slider, wrapping


def theme_bad():
    from . import theme
    return theme.BAD


def QLabel_(text):
    """A wrapped, faint note (dialogs)."""
    from PySide6.QtWidgets import QLabel
    w = QLabel(text)
    w.setWordWrap(True)
    w.setObjectName("faint")
    return w


def google_text():
    return tr("The face and hand recognition (Google's MediaPipe) tries to send usage reports to Google: which "
              "models run, how fast, the Python version and the computer's clock (no pictures, face points or names). "
              "Unhindered's firewall rule stops the reports, but Windows still looks up Google's address for it, so "
              "the DNS server (usually your internet provider's) sees that this program runs. A line in the hosts "
              "file stops that lookup too, for every program on this computer that uses that address. Windows asks "
              "for administrator rights to change it.") + "\n\n" + tr(
        "Windows shows that question on a separate, protected screen that Unhindered cannot click or type into "
        "(no program can): answer it with a real mouse or keyboard, or with someone's help. The question names "
        "Windows PowerShell: Unhindered uses it to change that one file. Saying No changes nothing.")


def google_block(block, done):
    """Block (or allow again) in a thread: the administrator prompt waits for the person; done(state) afterwards, in
    the window's thread."""
    import threading
    from PySide6.QtCore import QTimer
    from .. import googleblock
    result = []
    threading.Thread(target=lambda: result.append(googleblock.apply(block)), daemon=True).start()
    timer = QTimer()

    def poll():
        if result:
            timer.stop()
            done(result[0])
    timer.timeout.connect(poll)
    timer.start(300)
    return timer


class GeneralPage(Page):
    def __init__(self, store, app=None):
        super().__init__("General", "App settings (the same for all profiles). Camera, output and the on/off "
                                    "key restart the tracker when changed.")
        s = self.store = store
        self.app = app
        from ..i18n import available
        c = self.card("Language")
        combo(s, c, "language", "Language", [("auto", "the system's language")] + available(),
              "takes effect after restarting the app (Quit, then start it again)")
        c = self.card("Tracker")
        found = cameras()
        if s.get("camera") not in [i for i, _ in found]:  # (the chosen one not found now: still shown)
            found.append((s.get("camera"), camera_name(s.get("camera"))))
        combo(s, c, "camera", "Camera", found, "", kind=int)
        from ..camstream import TURN_CHOICES
        combo(s, c, "camera_turn", "Picture", [(v, tr(t)) for v, t in TURN_CHOICES],
              "for a camera mounted upside down or on its side (on a bed or a wheelchair, say): upside down the face "
              "is not found at all; on its side it is, but turning your head would read as nodding. The Live page "
              "shows the result")
        combo(s, c, "output", "Output", [("mouse", "mouse (desktop and games)"), ("udp", "OpenTrack UDP (games with head look)"),
                                        ("both", "both")], "OpenTrack UDP goes to this computer only (port below)", )
        combo(s, c, "port", "UDP port", [(p, str(p)) for p in (4242, 5550, 4243)], "", kind=int)
        to_bindings = QPushButton(tr("Change it in Bindings"))
        to_bindings.clicked.connect(lambda: self.app and self.app.open_page("Bindings"))
        c.add(tr("On/off key"), to_bindings, None, tr("End switches tracking on and off: a binding (\"On/off key\"), "
                                                     "so you can switch it off, give it another key, or add a sound or "
                                                     "a gesture that does the same"))
        combo(s, c, "key_triggers_take", "Bound keys and switches", [
            ("auto", "kept from other programs, except while a screen reader runs"),
            ("yes", "kept from other programs"), ("no", "also reach other programs")],
            "a key or switch bound as a trigger (and the on/off key) is normally kept from the program in front, so "
            "it does not also type there. Keeping it makes that program lose the keyboard for a moment at each "
            "press, and a screen reader then reads its whole window again; while one runs the key is only watched")
        self._switches_card()
        self._cameras_card()
        from ..system import PLATFORM
        if PLATFORM == "windows":
            self._google_card()
        self._looks_card()
        c = self.card("What this computer can run", "Measures the heavy parts here (face tracker, hand gestures, read "
                      "aloud, dictation, text from the screen, word suggestions) and says what runs well, what needs a "
                      "lighter setting and what is better switched off. No camera or microphone is used.")
        from .computercheck import ComputerCheck
        self.computer_check = ComputerCheck(s)
        c.wide(self.computer_check)
        c = self.card("App")
        combo(s, c, "camera_view", "Camera picture in the window", [
            ("picture", "picture with the face points"), ("picture_mesh", "picture with the face mesh"),
            ("points", "face points only"), ("mesh", "face mesh only"), ("mesh_points", "face mesh with the points"),
            ("off", "off")],
            "measured: makes no real difference to the processor (the tracking itself costs the time); off = see the "
            "results without your picture")
        check(s, c, "start_tracking", "Start tracking when the app opens", "")
        check(s, c, "tray", "Closing the window keeps tracking (icon in the panel)", "quit from the icon's menu")
        check(s, c, "hide_minigames", "Hide the Minigames page", "after the next start of the app")
        from ..system import autostart_supported
        if autostart_supported():
            check(s, c, "autostart", "Start with the computer (hidden in the panel)", "adds Unhindered to your login programs; untick to remove")
        intro = QPushButton(tr("Show the introduction"))
        intro.setToolTip(tr("input and output, bindings, the modes: a short tour"))
        intro.clicked.connect(lambda: self.app and self.app.show_intro())
        c.add("", intro)
        check(s, c, "confirm_remove", "Ask before removing", "a binding, macro, voice command, pad, profile or condition: "
              "off = gone at once. Deleting recordings and starting fresh always ask")
        check(s, c, "experimental", "Show experimental features",
              "parts not yet tried enough to rely on, marked Experimental: eye tracking (the loupe that follows your "
              "eyes), the setup wizard, gestures not built yet, research recordings. They may change, or not work "
              "for you")
        c = self.card("Away lock", "Lock the screen when the camera sees no face for a while (you walked away). "
                                   "Works while the tracker runs. Covering your face with a hand counts as away too.")
        check(s, c, "away_lock", "Lock the screen when I am away", "uses the desktop's own lock (cinnamon-screensaver)")
        slider(s, c, "away_seconds", "Away for", 10, 600, 10, " s", "no face for this long locks the screen")
        c = self.card("Starting by itself", "Recordings, minigames and the eye calibration fill the screen and start "
                      "by themselves after a countdown, so they work hands-free. Space starts them sooner, Esc stops.")
        combo(s, c, "auto_start_s", "Starts after", [(0, tr("never: only with Space")), (10, tr("10 seconds")),
                                                     (30, tr("30 seconds")), (60, tr("a minute"))], kind=int)
        c = self.card("Breaks", "Pointing with your head for a long time tires the neck. A short reminder after a while "
                      "of use (tracking on and your face seen); a pause of two minutes or more starts the count again.")
        combo(s, c, "break_minutes", "Remind me", [(0, tr("never")), (20, tr("after 20 minutes")),
                                                   (30, tr("after 30 minutes")), (45, tr("after 45 minutes")),
                                                   (60, tr("after an hour"))], kind=int)

        c = self.card("Messages", "Unhindered says on screen what it did and what went wrong, also while you work in "
                      "another program. Warnings can stay in Unhindered's own window instead, so they never cover a "
                      "presentation, a video call or a game.")
        combo(s, c, "warnings_where", "Warnings", [("everywhere", tr("on top of every program")),
                                                   ("app", tr("only in Unhindered's window"))],
              "in the window they show in a line under the top bar until you close it; what you asked for yourself "
              "(listening, reading aloud, copied) is still shown where you are")
        check(s, c, "trigger_block", "Show what I just triggered", "a small block on top of every program: the "
              "binding that fired and what it did, and the count while you are counting (Kiss: 2 of 3)")
        combo(s, c, "trigger_block_place", "Where", [("bottom_right", tr("bottom right")),
                                                     ("bottom_left", tr("bottom left")),
                                                     ("bottom_middle", tr("bottom middle")),
                                                     ("top_right", tr("top right")), ("top_left", tr("top left"))])
        combo(s, c, "trigger_block_size", "Its text", [(1.0, tr("normal")), (1.25, tr("larger")), (1.5, tr("large")),
                                                       (2.0, tr("very large"))], kind=float)
        check(s, c, "trigger_block_fullscreen", "Also over full-screen programs",
              "games, videos and presentations; off: it stays away while one is in front")
        check(s, c, "trigger_block_speak", "Tell my screen reader what I triggered", "")

        self._camera_card()
        c = self.card("Problem report", "When something does not work and you want help: a text with the versions, "
                      "your computer, the cameras, a few settings and the end of the log. You read it first; nothing "
                      "is sent, you save or copy it and send it yourself. Your home folder and the computer's name "
                      "are left out, and so are your abilities, recordings and voice commands.")
        b = QPushButton(tr("Make a report…"))
        b.clicked.connect(self.problem_report)
        c.add("", b)
        c = self.card("Backups and starting fresh", "A backup keeps everything you set up: settings, profiles, "
                      "calibration, trained face and eye models, gesture maps, voice commands and pads (recordings "
                      "are kept apart and are not in it). Start fresh puts it all in a backup and starts as if newly "
                      "installed. Putting a backup back starts the app again.")
        row = QWidget()
        h = FlowLayout(row)                     # (wraps with big text or long words)
        h.setContentsMargins(0, 0, 0, 0)
        for text, fn in ((tr("Make a backup now"), self.make_backup), (tr("Put a backup back…"), self.put_back),
                         (tr("Start fresh…"), self.reset_all)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        c.add("", row)
        self.backup_note = c.wide(label("", "help", wrap=True))

    def make_backup(self):
        from ..backups import make
        if self.app is not None:
            self.app.store.save()               # (what is set now, not what was saved last)
        try:
            made = make()
        except OSError as e:
            self.backup_note.setText(tr("The backup could not be made: %s") % e)
            return
        self.backup_note.setText(tr("Backup made: %s") % made if made else tr("Nothing to back up yet."))

    def reset_all(self):
        from PySide6.QtWidgets import QMessageBox
        from ..backups import root
        if QMessageBox.question(self, tr("Start fresh"), tr(
                "Everything you set up goes into a backup (%s) and Unhindered starts again as if newly installed. "
                "Continue?") % root()) != QMessageBox.Yes:
            return
        if self.app is not None:
            self.app.start_fresh()

    def put_back(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from ..backups import backups
        found = backups()
        if not found:
            QMessageBox.information(self, tr("Put a backup back"), tr("There are no backups yet."))
            return
        shown = ["%s-%s-%s %s:%s" % (p.name[0:4], p.name[4:6], p.name[6:8], p.name[9:11], p.name[11:13])
                 + (" (%s)" % p.name[16:] if len(p.name) > 15 else "") for p in found]
        pick, ok = QInputDialog.getItem(self, tr("Put a backup back"), tr(
            "Which one? What you have now is backed up first, and the app starts again."), shown, 0, False)
        if ok and pick in shown and self.app is not None:
            self.app.start_fresh(found[shown.index(pick)])

    def problem_report(self):
        """The report (diagnostics.py) in a window to read, save or copy."""
        from PySide6.QtGui import QFontDatabase, QGuiApplication
        from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QPlainTextEdit, QVBoxLayout
        from ..diagnostics import EXTRA, report
        d = QDialog(self)
        d.setWindowTitle(tr("Problem report"))
        v = QVBoxLayout(d)
        v.addWidget(label(tr("Read it before you send it: this is all of it. Nothing is sent. You can add more "
                             "below; it shows up in the text at once."), "faint", wrap=True))
        ticks = {}
        for key, words in EXTRA:
            ticks[key] = QCheckBox(tr(words))
            v.addWidget(ticks[key])
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        view.setAccessibleName(tr("Problem report"))
        v.addWidget(view, 1)
        row = QHBoxLayout()
        text = ""

        def make():
            nonlocal text
            text = report(self.store.cfg, more={k for k, t in ticks.items() if t.isChecked()})
            view.setPlainText(text)
            note.setText("")
        for t in ticks.values():
            t.toggled.connect(make)

        def save():
            import time
            from pathlib import Path
            path, _ = QFileDialog.getSaveFileName(d, tr("Save the report"), str(
                Path.home() / ("unhindered-report-%s.txt" % time.strftime("%Y%m%d-%H%M"))), "Text (*.txt)")
            if path:
                Path(path).write_text(text, encoding="utf-8")
                note.setText(tr("Saved: %s") % path)
        for label_, fn in ((tr("Save as…"), save), (tr("Copy"), lambda: (QGuiApplication.clipboard().setText(text),
                                                                           note.setText(tr("Copied"))))):
            btn = QPushButton(label_)
            btn.clicked.connect(fn)
            row.addWidget(btn)
        note = QLabel("")
        row.addWidget(note, 1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(d.accept)
        row.addWidget(close)
        v.addLayout(row)
        make()
        d.resize(820, 640)
        self.report_dialog = d
        d.exec()

    ROLE_NAMES = {"hands": "Hands (gestures and camera mouse from this camera)",
                  "face": "The face from another angle (the eye test uses its eyes too)"}
    HANDS_NAMES = {"both": "both hands", "left": "only the left hand", "right": "only the right hand"}

    def _google_card(self):
        """Windows: MediaPipe's usage reports to Google, and blocking their address lookup with the hosts file."""
        from PySide6.QtWidgets import QPushButton
        from .widgets import label
        c = self.card("Google usage reports (MediaPipe)", google_text())
        self.google_state = c.wide(label("", None, wrap=True))
        self.google_button = QPushButton()
        self.google_button.clicked.connect(self._google_toggle)
        c.add("", self.google_button)
        self._google_show()

    def _google_show(self, state=None):
        from .. import googleblock
        state = googleblock.state() if state is None else state
        theirs = bool(state) and googleblock.own_line() is False      # (a line someone added themselves: left alone)
        self.google_state.setText(tr("Now: blocked by a line that was already in the hosts file (not Unhindered's: "
                                     "Unhindered leaves it as it is).") if theirs else
                                  tr("Now: blocked (hosts file).") if state else
                                  tr("Now: not blocked: Windows looks up the address.") if state is False else
                                  tr("Now: unknown (the hosts file cannot be read)."))
        self.google_button.setText(tr("Allow the lookup again") if state else tr("Block it with the hosts file"))
        self.google_button.setVisible(not theirs)
        self.google_button.setEnabled(True)

    def _google_toggle(self):
        from .. import googleblock
        self.google_button.setEnabled(False)
        self.google_button.setText(tr("waiting for Windows…"))
        self._google_timer = google_block(not googleblock.state(), self._google_show)

    def _looks_card(self):
        """The app's own colours and text (the screen colour filter for everything is under Visual aids)."""
        s = self.store
        c = self.card("The app's colours and text", "Bigger text and more space between letters make reading easier "
                      "for some people; the colour-blind safe colours stay apart for every common kind of colour "
                      "blindness.")
        slider(s, c, "text_scale", "Text size", 0.9, 2.0, 0.05, "×", "")
        combo(s, c, "typeface", "Letters", [("system", "the system's"),
                                            ("atkinson", "Atkinson Hyperlegible (easier to tell apart)")],
              "made for low vision: letters that are easy to mix up, such as I l 1 and O 0, look different")
        slider(s, c, "text_spacing", "Letter spacing", 0, 20, 1, " %", "word spacing grows along with it")
        combo(s, c, "look", "Look", [("dark", "dark"), ("light", "light"), ("high contrast", "high contrast (black, white, yellow)")],
              "the button at the top of the window switches between light and dark")
        combo(s, c, "palette", "Colours", [("standard", "standard (green, orange, red)"),
                                           ("colour-blind", "colour-blind safe (blue, yellow, red)")],
              "for good / warning / bad and the safe-zone maps")
        combo(s, c, "help_display", "Help texts", [("icon", "a ? beside each setting (point at it or click it)"),
                                                   ("text", "written out beside each setting"),
                                                   ("off", "hidden")],
              "screen readers still read them with each setting; the Help page (F1) explains every page")

    def _switches_card(self):
        """Switch interfaces and pedals read from their own device (switchdev.py; Linux). On Windows their keys
        already arrive like any key (a bound key is also kept from other programs there): only how to bind them."""
        from ..system import PLATFORM
        if PLATFORM == "windows":
            self.card("Switches and pedals", "A switch interface or a foot pedal works like a keyboard key here: bind "
                      "the key it sends as a trigger (Bindings, \"A key or switch…\", then Record and press it). A "
                      "bound key is kept from other programs. Windows cannot tell it from the same key on your "
                      "keyboard: set the pedal to a key you do not type, such as F13 to F24 (with the pedal's own "
                      "tool).")
            return
        if PLATFORM != "linux":
            return
        from PySide6.QtWidgets import QVBoxLayout
        c = self.card("Switches and pedals", "A switch interface or a foot pedal, read from its own device: it works "
                      "on every desktop (Wayland too). Buttons a binding uses are kept from other programs without the "
                      "window in front noticing; other buttons still reach the desktop (a headset's Next track still "
                      "skips a song). Only the devices you switch on here are read; a keyboard is never listed. "
                      "Bind its key as a trigger: Bindings, \"A key or switch…\".")
        from .widgets import lab as _lab
        _lab(self.store, c)
        self.sw_box = QWidget()
        self.sw_rows = QVBoxLayout(self.sw_box)
        self.sw_rows.setContentsMargins(0, 0, 0, 0)
        c.wide(self.sw_box)
        again = QPushButton(tr("Look again"))
        again.setToolTip(tr("after plugging a switch or pedal in"))
        again.clicked.connect(self._fill_switches)
        c.add("", again)
        self.sw_last = label("", "faint", wrap=True)     # what was last read: shows whether presses arrive at all
        self.sw_last.setAccessibleName(tr("Last press read"))
        c.wide(self.sw_last)
        from PySide6.QtCore import QTimer
        self._sw_timer = QTimer(self, interval=300)
        self._sw_timer.timeout.connect(self._last_switch_press)
        self._sw_timer.start()
        self._sw_proc = None
        self._fill_switches()
        self._last_switch_press()

    def _last_switch_press(self):
        """The newest press read from a switch device, or why nothing is read now (only while the page shows)."""
        if not self.isVisible() and self.sw_last.text():
            return
        from .. import switchdev
        from ..bindings import key_label
        engine = getattr(getattr(self.app, "runner", None), "engine", None)
        readers = getattr(getattr(engine, "keys", None), "switches", None)
        readers = [r for r in readers if hasattr(r, "presses")] if isinstance(readers, (list, tuple)) else []
        if not readers:
            words = tr("Not read now: switched-on devices are read while the camera runs (Start, at the top).")
        else:
            names = {d.path: d.name for d in switchdev.offered()}
            last = max(((r.presses[-1], r) for r in readers if r.presses), key=lambda x: x[0][0], default=None)
            if last is None:
                words = tr("Reading %s. Nothing pressed yet: press a button on it now.") % ", ".join(
                    names.get(r.path, r.path) for r in readers)
            else:
                (at, code), r = last
                from ..keynames import NAMES
                what = key_label("Key:" + NAMES[code]) if code in NAMES else tr("key %d (no name here yet)") % code
                words = tr("Last press: %s, from %s, %d s ago.") % (what, names.get(r.path, r.path),
                                                                    int(time.monotonic() - at))
        if words != self.sw_last.text():
            self.sw_last.setText(words)

    def _fill_switches(self):
        import json
        from .. import switchdev
        from ..keynames import text
        from .widgets import Switch, label
        while self.sw_rows.count():
            w = self.sw_rows.takeAt(0).widget()
            if w is not None:
                w.hide()                        # (gone at once for Tab and screen readers)
                w.deleteLater()
        try:
            wanted = json.loads(self.store.get("switch_devices") or "[]")
        except ValueError:
            wanted = []
        devs = switchdev.offered()
        if not devs:
            self.sw_rows.addWidget(label(tr("No switch or pedal is connected."), "faint", wrap=True))
            return
        for d in devs:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            on = Switch()
            on.setChecked(d.identity in wanted)
            sends = text(sorted(d.keys)[:3]).replace("+", ", ").upper() if d.keys else ""
            on.setAccessibleName(d.name)
            on.toggled.connect(lambda checked, d=d: self._use_switch(d, checked))
            h.addWidget(on)
            h.addWidget(label(d.name + ("  (" + tr("sends %s") % sends + ")" if sends else ""), wrap=True), 1)
            if d.readable():
                h.addWidget(label(tr("can be read"), "faint"))
            else:
                allow = QPushButton(tr("Allow access…"))
                allow.setToolTip(tr("lets Unhindered read this device only; asks for your password once"))
                allow.clicked.connect(lambda _=False, d=d: self._allow_switch(d))
                h.addWidget(allow)
            self.sw_rows.addWidget(row)

    def _use_switch(self, dev, on):
        import json
        try:
            wanted = json.loads(self.store.get("switch_devices") or "[]")
        except ValueError:
            wanted = []
        wanted = [w for w in wanted if w != dev.identity] + ([dev.identity] if on else [])
        self.store.set("switch_devices", json.dumps(wanted) if wanted else "")

    def _allow_switch(self, dev):
        from PySide6.QtCore import QProcess
        from .. import switchdev
        cmd = switchdev.setup_command(dev)
        self._sw_proc = QProcess(self)
        self._sw_proc.setProcessChannelMode(QProcess.MergedChannels)
        self._sw_proc.finished.connect(lambda code, _status: self._switch_allowed(dev, code))
        self._sw_proc.start(cmd[0], cmd[1:])

    def _switch_allowed(self, dev, code):
        from .. import switchdev
        out = bytes(self._sw_proc.readAll()).decode("utf-8", "replace").strip()
        if out:
            print("unhindered: switch access setup: %s" % out[-300:], flush=True)
        if code != 0 and self.app is not None:
            self.app.note(tr("Not allowed (cancelled, or it failed). By hand: %s") % switchdev.manual_command(dev),
                          theme.WARN)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(800, self._fill_switches)     # (the device's permission changes a moment after)

    def _cameras_card(self):
        """More cameras, each with a role (camstream.py): any number; changes restart the tracker."""
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        c = self.card("More cameras", "Next to the main camera (above), more cameras can each do one thing: look at "
                      "your hands (e.g. a camera aimed at a hand on the desk), or see your face from another angle, "
                      "left or right of the screen, so you can turn your head further. Each one costs computing "
                      "power; cameras on the same USB port share its bandwidth (a lower resolution or frame rate in Settings helps).")
        self.cam_rows = QWidget()
        self.cam_rows_lay = QVBoxLayout(self.cam_rows)
        self.cam_rows_lay.setContentsMargins(0, 0, 0, 0)
        c.wide(self.cam_rows)
        from PySide6.QtWidgets import QPushButton
        add = QPushButton(tr("+ Add a camera"))
        add.clicked.connect(self._add_camera)
        c.add("", add)
        combo(self.store, c, "performance", "Computer", [("old", "old or slow: a small picture, 15 frames a second"),
                                                         ("balanced", "normal"),
                                                         ("best", "fast: a big picture (1280x720)")],
              "an old or slow computer: about half the work for the main camera, tracking a little less smooth. "
              "Restarts the camera.")
        check(self.store, c, "camera_steady_fps", "Full frame rate in dim light",
              "webcams such as the Logitech C920 and BRIO halve their frame rate (30 -> 15 a second) in dim light to "
              "brighten the picture; ticked, they keep 30 and the picture gets darker. Smoother tracking, quicker "
              "gestures. Takes effect when the cameras restart.")
        stand_in = check(self.store, c, "face_views_stand_in", "A face camera takes over when the main camera loses your face",
              "only after 0.7 s without your face, back after 0.4 s with it; off: the main camera alone gives the "
              "head (a hand in front of your face then just pauses it)")
        from .widgets import lab_rows
        lab_rows(self.store, c, stand_in)
        self.cam_status = []
        self._fill_cameras()
        self.store.changed.connect(lambda k: self._fill_cameras() if k in ("cameras", "camera", "*") else None)

    def _cams(self):
        from ..camstream import load
        return load(self.store.cfg)

    def _set_cams(self, cams):
        from ..camstream import dump
        self.store.set("cameras", dump(cams))

    def _fill_cameras(self):
        from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget
        while self.cam_rows_lay.count():
            w = self.cam_rows_lay.takeAt(0).widget()
            if w:
                w.hide()                        # gone now (deleteLater only acts in the next event loop turn)
                w.deleteLater()
        found = [(i, n) for i, n in cameras() if i != self.store.get("camera")]
        self.cam_status = []
        from ..camstream import same_device
        clash = same_device(self._cams(), self.store.get("camera"))
        for k, cam in enumerate(self._cams()):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            boxes = []
            for options, current, field in (
                    (found + ([] if cam["camera"] in [i for i, _ in found] else [(cam["camera"], camera_name(cam["camera"]))]),
                     cam["camera"], "camera"),
                    ([(r, tr(self.ROLE_NAMES[r])) for r in self.ROLE_NAMES], cam["role"], "role")):
                box = named(QComboBox(), (tr("Extra camera %d: camera") if field == "camera"
                                          else tr("Extra camera %d: role")) % (k + 1))
                for value, text in options:
                    box.addItem(text, value)
                box.setCurrentIndex(max(box.findData(current), 0))
                box.activated.connect(lambda _, k=k, f=field, b=box: self._edit_camera(k, f, b.currentData()))
                h.addWidget(box, 2 if field == "role" else 1)
                boxes.append(box)
            more = named(QPushButton(tr("Settings…")), tr("Extra camera %d: settings") % (k + 1))
            more.setToolTip(self._summary(cam))
            more.clicked.connect(lambda _=False, k=k: self._camera_settings(k))
            h.addWidget(more)
            rm = named(QPushButton(tr("Remove")), tr("Extra camera %d: remove") % (k + 1))
            rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, k=k: self._edit_camera(k, None, None))
            h.addWidget(rm)
            status = QLabel("")
            status.setObjectName("faint")
            h.addWidget(status, 1)
            if cam["camera"] in clash:          # (said at once, before the tracker even tries)
                status.setText(tr("the same camera as %s: only one of its pictures runs") % camera_name(clash[cam["camera"]]))
                status.setObjectName("")
                status.setStyleSheet("color: %s" % theme_bad())
            self.cam_status.append(status)
            self.cam_rows_lay.addWidget(row)
        if not self._cams():
            note = QLabel(tr("None: only the main camera."))
            note.setObjectName("faint")
            self.cam_rows_lay.addWidget(note)

    def _summary(self, cam):
        parts = [cam["size"], tr("%d frames/s") % cam["fps"]]
        if any(cam["region"]):
            parts.append(tr("part of the picture"))
        if cam.get("turn", "none") != "none":
            parts.append(tr("turned"))
        if cam["role"] == "hands":
            parts.append(tr(self.HANDS_NAMES[cam["hands"]]))
        return " · ".join(parts)

    def _camera_settings(self, k):
        """One extra camera's settings: resolution, frame rate, the part of the picture to use, which hands."""
        from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QSpinBox, QWidget
        from ..camstream import MAX_MARGIN, SIZES
        cams = self._cams()
        if k >= len(cams):
            return
        cam = cams[k]
        d = QDialog(self)
        d.setWindowTitle(tr("Camera settings"))
        f = QFormLayout(d)
        size = QComboBox()
        for v in SIZES:
            size.addItem(v, v)
        size.setCurrentIndex(max(size.findData(cam["size"]), 0))
        f.addRow(tr("Resolution"), size)
        fps = QComboBox()
        for v in (30, 15):
            fps.addItem(tr("%d frames/s") % v, v)
        fps.setCurrentIndex(max(fps.findData(cam["fps"]), 0))
        f.addRow(tr("Frame rate"), fps)
        margins = []
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        # the boxes name the sides as the picture is shown (mirrored, like every camera view): the shown left is the
        # camera's own right; margins keeps the stored order [left, right, top, bottom] of the camera's picture
        boxes = {}
        for name, k in (("left", 1), ("right", 0), ("top", 2), ("bottom", 3)):
            sb = QSpinBox()
            sb.setRange(0, int(MAX_MARGIN * 100))
            sb.setSuffix(" %")
            sb.setValue(int(round(cam["region"][k] * 100)))
            sb.setPrefix(tr(name) + " ")
            sb.setAccessibleName(tr("Leave out at the edges") + ": " + tr(name))
            boxes[k] = sb
            h.addWidget(sb)
        margins.extend(boxes[k] for k in range(4))
        turn = QComboBox()
        from ..camstream import TURN_CHOICES
        for v, text in TURN_CHOICES:
            turn.addItem(tr(text), v)
        turn.setCurrentIndex(max(turn.findData(cam.get("turn", "none")), 0))
        turn.setToolTip(tr("a camera looking back at your hand on the desk sees 'forward' as down: upside down "
                           "makes pushing your hand away move the pointer up, like a mouse"))
        f.addRow(tr("Picture"), turn)
        f.addRow(tr("Leave out at the edges"), row)
        from .widgets import RegionDraw
        runner = getattr(self.app, "runner", None)
        stream = next((st for c, st in getattr(runner, "streams", []) if c["camera"] == cam["camera"]), None)
        draw = RegionDraw(lambda: getattr(stream, "whole", None), cam["region"], MAX_MARGIN,
                          lambda m: [sb.setValue(int(round(v * 100))) for sb, v in zip(margins, m)])
        for sb in margins:
            sb.valueChanged.connect(lambda _: draw.set_margins([b.value() / 100 for b in margins]))
        f.addRow(QLabel_(tr("Drag a rectangle on the picture around the part to use (e.g. the desk where your hand "
                            "is): the hand gets bigger for the recogniser. The picture as the camera runs now.")))
        f.addRow(draw)
        hands = None
        if cam["role"] == "hands":
            hands = QComboBox()
            for v, text in self.HANDS_NAMES.items():
                hands.addItem(tr(text), v)
            hands.setCurrentIndex(max(hands.findData(cam["hands"]), 0))
            f.addRow(tr("Which hands"), hands)
        f.addRow(QLabel_(tr("Smaller pictures, fewer frames and a smaller part use less USB bandwidth and computing "
                            "power; a part of the picture also makes a hand there bigger for the recogniser.")))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.Accepted:
            return
        cam.update(size=size.currentData(), fps=fps.currentData(), region=[sb.value() / 100 for sb in margins],
                   turn=turn.currentData())
        if hands is not None:
            cam["hands"] = hands.currentData()
        self._set_cams(cams)

    def _edit_camera(self, k, field, value):
        cams = self._cams()
        if k >= len(cams):
            return
        if field is None:
            del cams[k]
        else:
            cams[k][field] = value
        self._set_cams(cams)

    def _add_camera(self):
        cams = self._cams()
        used = {self.store.get("camera")} | {c["camera"] for c in cams}
        free = [i for i, _ in cameras() if i not in used]
        if not free:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, tr("More cameras"), tr("No other camera found: connect one first."))
            return
        self._set_cams(cams + [{"camera": free[0], "role": "hands", "size": "424x240"}])

    def _camera_status(self):
        """Per extra camera: frames a second, or its error; a face view: what it learned."""
        runner = getattr(self.app, "runner", None)
        streams = getattr(runner, "streams", []) if runner is not None else []
        multi = getattr(runner, "multi", None) if runner is not None else None
        views = {v.stream: v for v in multi.views} if multi is not None else {}
        for k, status in enumerate(self.cam_status):
            if k >= len(streams):
                text = tr("starts with the tracker") if runner is None else ""
            else:
                cam, stream = streams[k]
                if stream.error:
                    text = tr("not working: %s") % stream.error
                else:
                    text = tr("%.0f frames/s") % stream.fps
                    v = views.get(stream)
                    if v is not None:
                        from ..faceviews import MIN_PAIRS
                        text += " · " + (tr("learning its angle (%d/%d)") % (len(v.diffs), MIN_PAIRS)
                                         if v.offset is None else tr("ready (stood in %d frames)") % v.used)
            if status.text() != text:
                status.setText(text)

    def _camera_card(self):
        """The camera picture as a webcam for meeting programs (virtualcam.py)."""
        from PySide6.QtWidgets import QPushButton
        from .widgets import label
        s = self.store
        c = self.card("Webcam for meetings", "While Unhindered uses the camera, Zoom, Teams, Meet and other programs "
                      "cannot. Unhindered can pass its picture on as a webcam of its own, \"Unhindered camera\": "
                      "pick that camera in the meeting program.")
        from PySide6.QtWidgets import QButtonGroup, QCheckBox, QRadioButton, QVBoxLayout, QWidget
        on = QCheckBox(tr("Pass the camera on to meeting programs"))
        on.setChecked(s.get("virtual_camera") != "off")
        on.toggled.connect(lambda v: s.set("virtual_camera", "on" if v else "off"))
        c.add(None, on, None, tr("your own view in the meeting program is mirrored by that program, as with a real "
                                 "camera; others see you the right way round"))
        group, box = QButtonGroup(self), QWidget()
        vb = QVBoxLayout(box)
        vb.setContentsMargins(0, 0, 0, 0)
        for value, text in (("picture", "the camera picture (a normal webcam)"),
                            ("black", "a black background: only what is drawn below")):
            r = QRadioButton(tr(text))
            r.setChecked(s.get("vcam_background") == value)
            r.toggled.connect(lambda v, value=value: v and s.set("vcam_background", value))
            group.addButton(r)
            vb.addWidget(wrapping(r))           # (long words wrap)
        c.add(tr("Picture"), box)
        self.vcam_group = group
        c.wide(label("Demo: show what the app sees (all off: a normal webcam)", "cardtitle", wrap=True))
        check(s, c, "vcam_mesh", "The face mesh", "the points of your face, connected")
        check(s, c, "vcam_hands", "Hands", "each hand's points, connected (the hand recogniser runs while this is on)")
        check(s, c, "virtual_camera_captions", "Subtitles: what is recognised",
              "the gestures, hand shapes and counts that are on now, along the bottom (as on the Test page)")
        from .. import masks
        combo(s, c, "vcam_mask", "Face mask (for fun)", [("", "none")] + [(m, masks.NAMES[m]) for m in masks.MASKS],
              "follows your face; a kiss sends hearts, a smile sparkles. Try them all: Minigames > Face masks")
        self.vcam_state = c.wide(label("", "faint", wrap=True))
        self.vcam_setup = QPushButton(tr("Set up the virtual camera"))
        from ..system import PLATFORM
        if PLATFORM == "windows":
            self.vcam_setup.setText(tr("Get OBS Studio…"))
            self.vcam_setup.setToolTip(tr("opens its website in your browser"))
        else:
            self.vcam_setup.setToolTip(tr("loads it now and at every start; asks for your password once"))
        self.vcam_setup.clicked.connect(self._setup_virtual_camera)
        c.add("", self.vcam_setup)
        from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QWidget
        from .. import virtualcam
        self.vcam_manual = QWidget()            # when the password prompt cannot be shown: the command for a terminal
        h = QHBoxLayout(self.vcam_manual)
        h.setContentsMargins(0, 0, 0, 0)
        line = QLineEdit(virtualcam.manual_command())
        line.setAccessibleName(tr("Command to set it up by hand"))
        line.setReadOnly(True)
        h.addWidget(line, 1)
        copy = QPushButton(tr("Copy"))
        copy.clicked.connect(lambda: (line.selectAll(), line.copy()))
        h.addWidget(copy)
        c.wide(self.vcam_manual)
        self.vcam_manual.hide()
        self._vcam_proc, self._vcam_said = None, 0.0     # (the setup's outcome stays readable for a while)

    def _setup_virtual_camera(self):
        from PySide6.QtCore import QProcess
        from .. import virtualcam
        from ..system import PLATFORM
        if PLATFORM == "windows":               # (its own installer brings the camera)
            from ..launch import run
            run(virtualcam.OBS_PAGE)
            return
        cmd = virtualcam.setup_command()
        self._vcam_proc = QProcess(self)
        self._vcam_proc.setProcessChannelMode(QProcess.MergedChannels)
        self._vcam_proc.finished.connect(lambda code, _status: self._setup_done(code))
        self._vcam_proc.start(cmd[0], cmd[1:])
        self.vcam_state.setText(tr("Asking for your password…"))

    def _setup_done(self, code):
        import time
        self._vcam_said = time.monotonic() + (0 if code == 0 else 54)    # (a failure stays readable for a minute)
        out = bytes(self._vcam_proc.readAll()).decode("utf-8", "replace").strip()
        if out:
            print("unhindered: virtual camera setup: %s" % out[-300:], flush=True)
        self.vcam_manual.setVisible(code != 0)
        self.vcam_state.setText(tr("Set up.") if code == 0 else tr(
            "Not set up (cancelled, or it failed: code %d). You can also paste this into a terminal:") % code)

    def live(self, snap):
        import time
        from .. import virtualcam
        self._camera_status()
        if self._vcam_proc is not None and self._vcam_proc.state() != self._vcam_proc.ProcessState.NotRunning:
            return
        if time.monotonic() - self._vcam_said < 6:
            return
        runner = getattr(self.app, "runner", None)
        state = getattr(runner, "vcam_state", "") if runner is not None else ""
        device = virtualcam.find_device()
        from ..system import PLATFORM
        if not virtualcam.available():
            text = tr("Not possible on this system yet (it needs the v4l2loopback module).")
        elif device is None and PLATFORM == "windows":
            text = tr("Windows takes a webcam only from an installed program: install OBS Studio (free) and its \"OBS "
                      "Virtual Camera\" shows Unhindered's picture. OBS itself does not have to run.")
        elif device is None:
            text = tr("No virtual camera yet: press Set up (once).")
        elif self.store.get("virtual_camera") == "off":
            text = tr("Ready (%s); switched off.") % device
        elif state == "sending":
            text = tr("Sending to %s: pick \"%s\" in the meeting program.") % (
                device, virtualcam.OBS_LABEL if device == virtualcam.OBS_LABEL else virtualcam.LABEL)
        elif state.startswith("error: "):
            text = tr("Could not send: %s") % state[7:]
        elif state == "loop":
            text = tr("Not sent: Unhindered itself reads \"%s\" (its own picture would come back in). Choose your "
                      "webcam as the camera above.") % device
        else:
            text = tr("Ready (%s); starts with the tracker.") % device
        self.vcam_setup.setVisible(virtualcam.available() and device is None)
        if self.vcam_state.text() != text:
            self.vcam_state.setText(text)
