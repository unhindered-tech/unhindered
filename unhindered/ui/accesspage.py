"""Output pages for helpers that bindings switch: Mouse (dwell click) and Visual aids (the system's magnifier, the loupe
that follows the eyes, the reading ruler, the screen colour filter, the screen reader pads)."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from ..bindings import binding
from . import theme
from ..i18n import tr
from .bindingspage import binding_rows
from .widgets import Page, Switch, button, check, combo, lab, label, slider


class _HelperPage(Page):
    """A page of helpers that bindings switch (shown here with on/off, Edit and "Add a binding")."""

    def __init__(self, title, store, app):
        super().__init__(title, "What switches it is a binding: add, change or switch it off here, or on the Bindings "
                                "page.")
        self.store, self.app = store, app


class MagnifierPage(_HelperPage):
    """Visual aids (the page's internal name stays "Magnifier"): the system's magnifier, the loupe that follows the
    eyes, the reading ruler, the screen colour filter and the screen reader pads."""

    def __init__(self, store, app=None):
        super().__init__("Visual aids", store, app)
        s = store
        from ..system import PLATFORM
        on_windows = PLATFORM == "windows"
        c = self.card("The system's magnifier",
                      "The whole screen enlarged. It follows the pointer: move it with your head, or with a camera mouse "
                      "(e.g. a kiss) in Gestures only mode. Switched off again when the app quits." if on_windows else
                      "The desktop's own zoom (Cinnamon, GNOME, Xfce; MATE has none). It follows the pointer: move it with your head, or "
                      "with a camera mouse (e.g. a kiss) in Gestures only mode. Switched off again when the app quits.")
        slider(s, c, "magnifier_zoom", "Zoom", 1.25, 6, 0.25, "×", "used when the magnifier opens")
        c.wide(label("Opened / closed by:", "faint"))
        binding_rows(c, store, lambda b: b["action"] == "magnifier", binding("Brows_Up_x2", "magnifier"),
                     empty=tr("No binding opens it yet."))
        e = self.card("Loupe that follows your eyes", "The part of the screen you look at, enlarged just below it. "
                      "It holds still while you read in it, moves on when you read near its sides, and goes to "
                      "another place when your eyes rest there for a moment. Blinks are ignored. It needs your eyes "
                      "calibrated once (below). Changes apply while it runs.")
        lab(store, e)
        combo(s, e, "eye_lens", "Enlarge", [("loupe2", tr("loupe 2x")), ("loupe3", tr("loupe 3x")),
                                            ("2x", tr("whole screen 2x")), ("3x", tr("whole screen 3x")),
                                            ("off", tr("off"))])
        combo(s, e, "loupe_size", "Size", [("small", tr("small")), ("medium", tr("medium")), ("large", tr("large"))])
        combo(s, e, "loupe_follow", "Follows your eyes", [("calm", tr("calm")), ("normal", tr("normal")),
                                                            ("quick", tr("quick"))],
              "calm: holds stillest, moves on later; quick: moves on sooner, wobbles more")
        check(s, e, "loupe_pointer", "The pointer in its middle",
              "Like the desktop's magnifier: it shows the part around the pointer and the pointer goes along when "
              "your eyes move it; the head, a hand or a mouse moves it precisely")
        e.wide(label("How steady the eye estimate is: Head & eyes page, Eyes.", "faint", wrap=True))
        self.eye_state = e.wide(label("", "help", wrap=True))
        steps = QWidget()
        sh = QHBoxLayout(steps)
        sh.setContentsMargins(0, 0, 0, 0)
        calibrate = QPushButton(tr("Calibrate my eyes…"))
        calibrate.setToolTip(tr("a few minutes: look at dots, then move your head a little; it is kept"))
        calibrate.clicked.connect(lambda: app and app.eye_live(method=app.eye_method(), auto=True))
        correct = QPushButton(tr("Correct with one dot"))
        correct.setToolTip(tr("after you or the camera moved: look at the middle dot, the calibration is shifted"))
        correct.clicked.connect(lambda: app and app.eye_live(method=app.eye_method(), quick=1, auto=True))
        start = QPushButton(tr("Start / stop"))
        start.setObjectName("primary")
        start.clicked.connect(lambda: app and app.toggle_eye_loupe())
        self.eye_buttons = (calibrate, correct, start)
        for b in self.eye_buttons:
            sh.addWidget(b)
        sh.addStretch(1)
        e.wide(steps)
        e.wide(label("Started / stopped by:", "faint"))
        binding_rows(e, store, lambda b: b["action"] == "eye_loupe", binding("Frown_x3", "eye_loupe"),
                     empty=tr("No binding starts it yet."))
        self._more_cards(s, app)

    def _more_cards(self, s, app):
        """The reading ruler, the screen colour filter and the screen reader."""
        self._card_ruler()
        self._filter_card(s, app)
        self._card_reader()
        self._card_own_reader()
        self._card_face_check()

    def _card_face_check(self):
        """Before or during a video call: how you are in the camera's picture, said."""
        c = self.card("Am I in view?", "Before or during a video call: Unhindered says how you are in the camera's "
                      "picture: in view or not, which way to move, closer or further, and whether your face is too "
                      "dark or too bright. From the face tracking it does anyway; nothing is kept.")
        lab(self.store, c)
        b = button(tr("Check now"))
        b.clicked.connect(lambda: self.app.face_check() if self.app is not None else None)
        b.setAccessibleName(tr("Am I in view? Check now"))
        c.wide(b)
        binding_rows(c, self.store, lambda b: b["action"] == "face_check", binding("Mouth_Open_x2", "face_check"),
                     empty=tr("No binding checks it yet."))

    def _filter_card(self, s, app):
        c = self.card("Screen colour filter", "For the whole screen: colours you cannot tell apart are shifted into "
                      "ones you can. Linux: the display's own colour matrix; Windows: its built-in colour filters. "
                      "A binding switches it on and off (the kind chosen here).")
        from .widgets import lab as _lab
        _lab(self.store, c)
        combo(s, c, "colour_filter", "Filter", [
            ("off", "off"), ("deutan", "green weak (deuteranopia, the most common)"),
            ("protan", "red weak (protanopia)"), ("tritan", "blue weak (tritanopia)")], "")
        slider(s, c, "colour_filter_strength", "Filter strength", 0.2, 1.0, 0.05, "×", "Linux; Windows uses its own")
        c.wide(label("Switched on / off by:", "faint"))
        binding_rows(c, s, lambda b: b["action"] == "colour_filter", binding("Smile_x3", "colour_filter"),
                     empty=tr("No binding switches it yet."))
        self.filter_state = c.wide(label("", "faint", wrap=True))
        s.changed.connect(lambda key: QTimer.singleShot(50, self._filter_state)
                          if key in ("colour_filter", "colour_filter_strength", "*") else None)
        self._filter_state()


    def _card_ruler(self):
        """Reading ruler (ruler.py): a band at the line you read, following the pointer or your eyes."""
        s = self.store
        c = self.card("Reading ruler", "A band across the screen at the line you read, over every program. It holds "
                      "still while you read along a line and moves to a new line once you point (or look) outside "
                      "it. Some readers find it easier to keep their place; others do not: try it. Tip: darken "
                      "only above, so the lines already read fade and the ones to come stay readable.")
        self.ruler_on = Switch(tr("Show the reading ruler"))
        self.ruler_on.setChecked(bool(s.get("ruler_on")))
        self.ruler_on.toggled.connect(lambda v: s.set("ruler_on", v))
        s.changed.connect(lambda key: self.ruler_on.setChecked(bool(s.get("ruler_on")))
                          if key in ("ruler_on", "*") else None)
        c.add("", self.ruler_on)
        combo(s, c, "ruler_style", "Style", [("band", tr("a coloured band")), ("underline", tr("a line under it")),
                                             ("dim", tr("only the rest darker")),
                                             ("light", tr("a reading light (a window around the pointer)")),
                                             ("magnifier", tr("the line enlarged below it"))])
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen().geometry() if QGuiApplication.primaryScreen() else None
        tall, wide = (screen.height(), screen.width()) if screen is not None else (1080, 1920)
        rows = {}                               # the rows that apply only to some styles
        rows["colour"] = combo(s, c, "ruler_colour", "Colour", [
            ("yellow", tr("yellow")), ("blue", tr("blue")), ("green", tr("green")), ("pink", tr("pink")),
            ("grey", tr("grey"))])
        rows["opacity"] = slider(s, c, "ruler_opacity", "Band strength", 0.1, 0.8, 0.05, "",
                                 "how strongly the band's colour covers the text (lower: more see-through)")
        slider(s, c, "ruler_height", "Height", 20, max(140, tall), 2, " px",
               "about one or two lines of the text you read")
        rows["width"] = slider(s, c, "ruler_width", "Light width", 100, max(1400, wide), 20, " px",
                               "the reading light's window")
        rows["shade"] = combo(s, c, "ruler_shade", "Darken outside", [
            ("off", tr("no")), ("both", tr("above and below")), ("above", tr("only above")),
            ("below", tr("only below"))])
        rows["shade_colour"] = combo(s, c, "ruler_shade_colour", "Darken with", [
            ("black", tr("black")), ("grey", tr("grey")), ("blue", tr("dark blue")), ("brown", tr("dark brown"))])
        rows["dim"] = slider(s, c, "ruler_dim", "Darker by", 0.2, 0.85, 0.05, "", "how dark the darkened part is")
        self.ruler_rows, self.ruler_card = rows, c

        def fit_rows(*_):
            """Only the settings that do something with the chosen style."""
            style, shade = s.get("ruler_style"), s.get("ruler_shade")
            darkens = style in ("dim", "light") or (style in ("band", "underline") and shade != "off")
            show = {"colour": style != "dim", "opacity": style == "band", "width": style == "light",
                    "shade": style in ("band", "underline"), "shade_colour": darkens, "dim": darkens}
            for key, widget in rows.items():
                c.set_row_visible(widget, show[key])
        s.changed.connect(lambda key: fit_rows() if key in ("ruler_style", "ruler_shade", "*") else None)
        fit_rows()
        combo(s, c, "ruler_follow", "Follows", [("pointer", tr("the pointer")),
                                                ("caret", tr("the pointer and the typing cursor")),
                                                ("eyes", tr("your eyes (experimental)"))],
              "the typing cursor: it follows whichever moved last; for this the desktop's accessibility interface is "
              "switched on (as a screen reader does; a browser opened before may need a restart). With the eyes "
              "(needs an eye calibration: Visual aids page) it moves only when they rest clearly elsewhere, and it lands "
              "within a few lines: the head pointer is more precise")
        combo(s, c, "ruler_place", "The pointer", [("on", tr("on the line it marks")),
                                                   ("above", tr("above the line (the band under the pointer)")),
                                                   ("below", tr("below the line (the band over the pointer)"))],
              "so the pointer does not cover the words you read")
        moves = combo(s, c, "ruler_moves", "Moves", [("exact", tr("exactly with the pointer")),
                                                     ("steady", tr("in steps: it holds still on a line"))],
                      "in steps, the wobble of a head pointer on one line moves nothing; exactly, it goes wherever "
                      "the pointer goes, also sideways (the eyes always move it in steps)")
        s.changed.connect(lambda key: c.set_row_visible(moves, bool(s.get("experimental")))    # (in steps:
                          if key in ("experimental", "*") else None)                             # experimental)
        c.set_row_visible(moves, bool(s.get("experimental")))
        c.wide(label("Switched on / off by:", "faint"))
        binding_rows(c, s, lambda b: b["action"] == "reading_ruler", binding("Frown_x2", "reading_ruler"),
                     empty=tr("No binding switches it yet."))

    def _card_own_reader(self):
        """Unhindered itself as a screen reader, first part: saying what gets the keyboard focus."""
        c = self.card("Unhindered reads what you do", "A first part of a screen reader of its own: when the keyboard "
                      "moves to a button, a field, a menu item or a list item, in any program, Unhindered says what it "
                      "is (\"Save, button\"; \"Bold, check box, checked\"), and the title of a window that comes in "
                      "front. Password fields: never what is in them.")
        lab(self.store, c)
        check(self.store, c, "focus_speak", "Say what gets the focus",
              "with the voices picked under Reading & writing. Switch it off while another screen reader runs, or "
              "both speak.")
        combo(self.store, c, "progress_say", "Say progress bars",
              [("off", tr("off")), ("10", tr("every 10 percent")), ("25", tr("every 25 percent"))],
              "a progress bar in the program in front (copying, installing, downloading) is said as it fills: "
              "\"40 percent\", and when it is done")
        c.wide(label(tr("Exploring a window and reading where you type, without a keyboard: the Explore pad "
                        "(next, previous, into, out of, press; line, word, letter, sentence). A gesture opens it:"),
                     "faint", wrap=True))
        binding_rows(c, self.store, lambda b: b["action"] == "pad" and b.get("keys") == "Explore",
                     binding("Kiss_x3", "pad", "Explore"), empty=tr("No gesture opens the Explore pad yet."))

    def _card_reader(self):
        """Screen readers (NVDA or Narrator on Windows, Orca on Linux) driven by gestures: their own commands on a
        pad."""
        c = self.card("Screen reader", "Use NVDA, Narrator or Orca without a keyboard: a pad with their main commands (read "
                      "everything, stop, the current line, the window title, next heading / link / field, browse or "
                      "focus mode ...). Unhindered's own messages are also said by your screen reader (NVDA: see \"Messages "
                      "in other programs\").")
        lab(self.store, c)                      # (not yet confirmed with a real reader in daily use)
        from .. import screenreader
        start = QPushButton(tr("Start / stop %s") % screenreader.reader())
        start.setToolTip(tr("the pad's commands only work while it runs"))
        start.clicked.connect(lambda: self.window().screen_reader("start"))
        c.add("", start)
        if screenreader.voice_available():
            nvda = screenreader.reader() == "NVDA"
            self.orca_voice = QComboBox()
            for value, text in (("", tr("NVDA's own (its Windows voice)") if nvda else
                                 tr("Orca's own (eSpeak: robotic, but the quickest)")),
                                (screenreader.OWN_VOICE, tr("Unhindered's voices (more natural, a moment later)"))):
                self.orca_voice.addItem(text, value)
            self._orca_voice_shown()
            self.orca_voice.currentIndexChanged.connect(lambda _: self._set_orca_voice())
            c.add(tr("%s speaks with") % screenreader.reader(), self.orca_voice, None,
                  tr("the voices picked under Reading & writing. %s restarts when you change this.") %
                  screenreader.reader())
            self.reader_card = c
            self.reader_speed = slider(self.store, c, "reader_speed", "How fast it speaks", 0.5, 3.0, 0.1, "×",
                                       "1 = normal; from the next thing it says")
            c.set_row_visible(self.reader_speed, screenreader.voice() == screenreader.OWN_VOICE)
        if screenreader.reader() == "NVDA":     # (NVDA says notifications of the program in front only)
            from .widgets import Switch
            self.nvda_messages = Switch()
            self.nvda_messages.setAccessibleName(tr("Unhindered's messages while you work in another program"))
            self._nvda_messages_shown()
            self.nvda_messages.toggled.connect(self._set_nvda_messages)
            c.add(tr("Messages in other programs"), self.nvda_messages, None,
                  tr("NVDA says Unhindered's messages (what a gesture did, a problem) also while another program is in "
                     "front. Adds a small part to Unhindered's NVDA add-on; NVDA restarts when you change this."))
        if screenreader.reader() == "Narrator":  # (it says notifications of the program in front only)
            check(self.store, c, "reader_toasts", "Messages in other programs: as Windows notifications",
                  "Narrator reads Windows' own notifications wherever you are, so Unhindered's messages (what a "
                  "gesture did, a problem) are also shown as one while another program is in front. They show on "
                  "the screen too and stay in the notification centre.")
        more = button({"NVDA": tr("NVDA's settings…"), "Narrator": tr("Narrator's settings…")}.get(
            screenreader.reader(), tr("Orca's settings…")))
        more.clicked.connect(lambda _=False: self._orca_settings())
        c.add(tr("What it says"), more, None,
              tr("whether it says the keys and words you type, punctuation, how much detail, tooltips ..."))
        reader = screenreader.pad_name()        # (NVDA's pad on Windows: it drives Narrator too)
        c.wide(label(tr("The %s pad is opened by:") % reader, "faint"))
        binding_rows(c, self.store, lambda b: b["action"] == "screen_reader" or (
            b["action"] == "pad" and b.get("keys") == reader), binding("Brows_Up_x3", "pad", reader),
            empty=tr("No binding opens it yet."))

    def _orca_voice_shown(self):
        from .. import screenreader
        self.orca_voice.blockSignals(True)
        self.orca_voice.setCurrentIndex(max(self.orca_voice.findData(screenreader.voice()), 0))
        self.orca_voice.blockSignals(False)
        if getattr(self, "reader_speed", None) is not None:
            self.reader_card.set_row_visible(self.reader_speed, self.orca_voice.currentData() == screenreader.OWN_VOICE)

    def _nvda_messages_shown(self):
        from .. import screenreader
        self.nvda_messages.blockSignals(True)
        self.nvda_messages.setChecked(bool(screenreader.messages_said()))
        self.nvda_messages.blockSignals(False)

    def _set_nvda_messages(self, on):
        from .. import screenreader
        from . import busy
        self.nvda_messages.setEnabled(False)

        def then(err):
            self.nvda_messages.setEnabled(True)
            if isinstance(err, Exception) or err:
                self.window().note("NVDA: %s" % err, theme.BAD)
            self._nvda_messages_shown()
        busy.run("reader messages", tr("Changing what NVDA says…"), lambda: screenreader.set_messages(on), then)

    def _orca_settings(self):
        from .. import screenreader
        from . import busy
        from .readerdialog import OrcaDialog
        name = screenreader.reader()
        if screenreader.options() is None:      # (Narrator: Windows' own settings page)
            from ..platforms import winshell
            winshell.run("ms-settings:easeofaccess-narrator")
            return
        options, values, change = screenreader.options()
        if values is None:
            self.window().note(tr("%s has no settings yet: start it once first") % name, theme.WARN)
            return
        d = OrcaDialog(self, values, options)
        if not d.exec() or not d.changes():
            return
        busy.run("reader settings", tr("Changing %s's settings…") % name, lambda: change(d.changes()),
                 lambda err: self.window().note("%s: %s" % (name, err), theme.BAD) if err else
                 self.window().note(tr("%s's settings are changed") % name, theme.OK))

    def _set_orca_voice(self):
        from .. import screenreader
        from . import busy
        which = self.orca_voice.currentData()
        self.orca_voice.setEnabled(False)

        def then(err):
            self.orca_voice.setEnabled(True)
            if isinstance(err, Exception) or err:
                self.window().note("%s: %s" % (screenreader.reader(), err), theme.BAD)
            self._orca_voice_shown()
        busy.run("reader voice", tr("Changing %s's voice…") % screenreader.reader(), lambda: screenreader.set_voice(which),
                 then)

    def _filter_state(self):
        """On / off as set, or why it cannot be shown on this screen."""
        err = getattr(self.app, "colour_filter_error", None) if self.app is not None else None
        kind = self.store.get("colour_filter")
        if err:
            self.filter_state.setText(tr("Not shown: %s") % err)
            self.filter_state.setStyleSheet("color: %s" % theme.BAD)
        else:
            self.filter_state.setText(tr("Off.") if kind == "off" else tr("On for the whole screen."))
            self.filter_state.setStyleSheet("")

    def showEvent(self, ev):
        super().showEvent(ev)
        self.eye_status()
        if getattr(self, "nvda_messages", None) is not None and self.nvda_messages.isEnabled():
            self._nvda_messages_shown()         # (the add-on may have been changed meanwhile)

    def eye_status(self):
        """Whether the eyes are calibrated (needed for the loupe), and when."""
        text, ok = eye_state(self.app)
        self.eye_state.setText(text)
        self.eye_state.setStyleSheet("color: %s" % (theme.OK if ok else theme.WARN))
        self.eye_buttons[1].setEnabled(ok)
        self.eye_buttons[2].setEnabled(ok)


def eye_state(app):
    """(text, calibrated) about the eye calibration of the camera in use (Head & eyes, the loupe)."""
    import time
    from ..eyegaze import calibrated_cameras, calibration_problem, model_path
    camera = app.store.get("camera") if app is not None else 0
    method = app.eye_method() if app is not None else "face"
    path = model_path(method, camera)
    problem = calibration_problem(path, camera) if path.exists() or calibrated_cameras(method) else None
    if problem:                                 # (made with another camera: it does not load for this one)
        return problem, False
    if path.exists():
        when = time.strftime("%d %b %H:%M", time.localtime(path.stat().st_mtime))
        return tr("Your eyes are calibrated (%s). After moving, correct with one dot.") % when, True
    return tr("Not calibrated yet: calibrate your eyes first (once; it is kept)."), False
