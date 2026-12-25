"""The unhindered app window. The tracker runs inside it (ui/runner.py); closing the window keeps
tracking with an icon in the panel (app setting "tray"), quit from its menu.

Flags (cli.py): --test-mode (Test page, default on), --training-mode (Training page, default on),
Minigames page (shown unless hidden in General or started with --no-minigames). Calibration, recordings and games still run as their full-screen
programs: the app pauses the tracker (camera) for them and starts it again afterwards.
"""
import os
import signal
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from ..config import CALIBRATION, profiles
from ..i18n import tr
from . import theme
from .bindingspage import BindingsPage
from .accesspage import MagnifierPage
from .mousepage import MousePage
from .readingpage import ReadingPage
from .facepage import FacePage
from .generalpage import GeneralPage
from .headpage import HeadPage, MODE_CHOICES
from .markerspage import MarkersPage
from .livepage import LivePage
from .mapspage import MapsPage
from .profilespage import ProfilesPage
from .testpage import TestPage
from .touchpadpage import TouchpadPage
from .runner import Runner
from .sessions import SessionsPage
from .widgets import Store, show_items
from ..system import cache_dir, self_command, user_id
from .typingtools import TypingTools
from .readingtools import ReadingTools
from .sessiontools import SessionTools
from .appshared import _ON_CLIPBOARD

RESTART_KEYS = ("camera", "camera_turn", "output", "port", "hotkey", "cameras", "face_views_stand_in",
                "camera_steady_fps", "performance", "head_source", "marker_size", "marker_id", "switch_devices")   # the tracker restarts on these


CARET_BRAILLE_S = 0.3         # (the typed line on a braille display: asked this often)

MENU = (("", ("Live", "Bindings")),                 # (bindings join input and output: neither section)
        ("Input", ("Head", "Face & mouth", "Camerapad", "Markers", "Voice")),
        ("Output", ("Macros", "Pads", "Mouse", "Controller", "Magnifier", "Reading")),
        ("Test & train", ("Test", "Maps", "Training")),
        ("", ("Profiles", "Minigames", "Features", "General", "Charity", "Help")))
BOLD = ("Live", "Bindings")                         # menu items in bold: where most visits start
NAV_MAX = 240                                       # the menu's widest (px): wider items wrap
MY_WORDS_SAVE_S = 30                    # ... written at most this often (and at quit)
SUGGEST_STALE_S = 15                    # word suggestions without typing for this long go away

SHOWN = {"Reading": "Reading & writing", "Head": "Head & eyes", "Camerapad": "Camera mouse",   # menu text where it
         "Magnifier": "Visual aids", "Pads": "Keyboards & phrases", "Controller": "Game controller",
         "Markers": "Printed markers"}     # differs from the page's (internal) name


SLOW_MS = 30            # the face model's median time per picture above which 30 a second cannot be kept up


TEXT_SETTLE_MS = 400      # text settings are applied this long after the last change (a dragged slider: once)


# Typing echo modes (app key echo_typing) -> what is said: "letters" = each letter and each word, as before.

class Window(TypingTools, ReadingTools, SessionTools, QMainWindow):
    front_found = Signal(object)                # (program names, title) of the window in front (asked in a thread)

    def __init__(self, args, here):
        super().__init__()
        self.here, self.args = here, args
        self._text_later = QTimer(self, singleShot=True, interval=TEXT_SETTLE_MS)
        self._text_later.timeout.connect(self._apply_text)
        from .. import BETA
        self.setWindowTitle(tr("Unhindered (beta)") if BETA else tr("Unhindered"))
        self.setWindowIcon(_icon())
        self.store = Store()
        from .widgets import set_help_mode      # (before any page is built: cards show their help texts as set)
        set_help_mode(self.store.get("help_display"))
        self.store.changed.connect(lambda k: set_help_mode(self.store.get("help_display"))
                                   if k in ("help_display", "*") else None)
        self.store.listeners.append(lambda cfg, cal: self.runner and self.runner.configure(cfg, cal))
        self.store.changed.connect(self._changed)
        self._auto_start()
        self.store.changed.connect(lambda k: self._auto_start() if k in ("auto_start_s", "*") else None)
        QTimer.singleShot(0, self.clean_mic)    # the noise-reduced microphone, if it was made
        QTimer.singleShot(0, self._voice)       # voice commands, if switched on
        self.runner = None
        self.away_since, self.away_done = None, False
        self.dry_want, self.dry_was = False, None   # Test page "try freely" (see _dry)
        self.stopping = []                      # trackers that are still shutting down
        self.proc = None
        self.quitting = False
        self.camera_box = None                      # the "camera could not be opened" box while it shows
        self.told_tray = False

        root = QWidget()
        root.setObjectName("root")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._header())
        outer.addWidget(self._message_bar())
        body = QHBoxLayout()
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(190)
        self.nav.setAccessibleName(tr("Pages"))
        self.nav.setAccessibleDescription(tr("F6: between the menu and the page. Ctrl+Page Down / Page Up: the next / "
                                             "previous page."))
        self.nav.setToolTip(tr("F6: between the menu and the page. Ctrl+Page Down / Page Up: the next / previous "
                               "page."))
        self.stack = QStackedWidget()
        side = QWidget()                        # the sidebar: the settings search above the menu
        side.setObjectName("side")
        self.side = QVBoxLayout(side)
        self.side.setContentsMargins(0, 0, 0, 0)
        self.side.setSpacing(0)
        from .settingsearch import SettingSearch
        self.search = SettingSearch(self)       # (any setting on any page: Ctrl+F)
        self.search.setMinimumWidth(0)          # (as wide as the menu, never wider)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(10, 10, 10, 4)
        hl.addWidget(self.search)
        self.side.addWidget(holder)
        self.side.addWidget(self.nav, 1)
        body.addWidget(side)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)

        s = self.store
        from .controllerpage import ControllerPage
        from .macrospage import MacrosPage
        from .padspage import PadsPage
        from .voicepage import VoicePage
        self._camera_was = s.get("camera")          # (another main camera: its own head calibration)
        self.voice, self.voice_error = None, ""     # voice.Listener while voice commands are on
        self.speaker = None                         # speech.Speaker, made when first used (read aloud)
        self.colour_filter_error = None
        if s.get("colour_filter") != "off":         # the screen colour filter, as last set
            QTimer.singleShot(0, self._colour_filter)
        self.dictation = None                       # dictation.Dictation, made when first used
        self.badge, self._dict_state = None, None   # the dictation badge on screen and the state it shows
        self.trigger_block = None               # what you just triggered (ui/triggerblock.py), made at first use
        self.screen_text = None                     # text from the screen (OCR), made at first use
        self._keys = None                           # a virtual keyboard for Ctrl+C / Ctrl+V while no tracker runs
        self.pages = [("Live", LivePage(s, self)), ("Head", HeadPage(s, self)), ("Face & mouth", FacePage(s)),
                      ("Camerapad", TouchpadPage(s, self)), ("Markers", MarkersPage(s, self)), ("Bindings", BindingsPage(s)), ("Mouse", MousePage(s, self)),
                      ("Magnifier", MagnifierPage(s, self)), ("Controller", ControllerPage(s, self)),
                      ("Macros", MacrosPage(s, self)),
                      ("Voice", VoicePage(s, self)), ("Pads", PadsPage(s)), ("Reading", ReadingPage(s, self)),
                      ("Profiles", ProfilesPage(s, self.switch_profile, self))]
        if args.test_mode:
            self.pages.append(("Test", TestPage(s, self)))
            self.pages.append(("Maps", MapsPage(s, self)))
        if args.training_mode:
            self.pages.append(("Training", SessionsPage(s, self)))
        if args.include_minigames is True or (args.include_minigames is None and not s.get("hide_minigames")):
            self.pages.append(("Minigames", SessionsPage(s, self, games=True)))
        self.pages.append(("General", GeneralPage(s, self)))
        from .supportpage import SupportPage
        self.pages.append(("Charity", SupportPage(s, self)))
        from .features import FeaturesPage
        self.pages.append(("Features", FeaturesPage(s, self)))
        from .helpview import HelpPage
        self.help = HelpPage(s, self)
        self.pages.append(("Help", self.help))
        self.wizard = None
        # the menu in sections (input, output, test and train; the others at the main level); the stack follows the
        # menu order
        have = dict(self.pages)
        from .choices import az
        menu = [(section, sorted(names, key=lambda n: az(tr(SHOWN.get(n, n)))) if section else names)
                for section, names in MENU]     # (within a section: A to Z as shown, in the app's language)
        self.pages = [(n, have[n]) for _, names in menu for n in names if n in have]
        for name, page in self.pages:
            self.stack.addWidget(page)
        index = {n: i for i, (n, _) in enumerate(self.pages)}
        for section, names in menu:
            names = [n for n in names if n in have]
            if section and names:
                head = QListWidgetItem(tr(section).upper())
                head.setFlags(Qt.NoItemFlags)   # a title, not a page
                f = head.font()
                f.setPointSizeF(8.5)
                f.setBold(True)
                f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
                head.setFont(f)
                head.setForeground(QColor(theme.FAINT))
                self.nav.addItem(head)
            for n in names:
                item = QListWidgetItem(("    " if section else "") + tr(SHOWN.get(n, n)))
                item.setData(Qt.UserRole, index[n])     # (the name stays the same for open_page)
                item.setData(Qt.UserRole + 2, n in BOLD)
                item.setData(Qt.AccessibleTextRole, tr(SHOWN.get(n, n)))     # (without the indent and line breaks)
                self.nav.addItem(item)
        self.nav_items = [self.nav.item(r) for r in range(self.nav.count())]    # all of them; the menu holds the
        self.nav.currentRowChanged.connect(self._page)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)            # ones of features that are on
        self._fit_nav()
        self.open_page("Live")
        self._menu_visible()
        if not getattr(args, "tray", False):
            QTimer.singleShot(1500, self._offer_intro)
            QTimer.singleShot(2500, self._ask_google_block)
        QTimer.singleShot(3500, self._wayland_note)

        self._tray()
        from ..programprofiles import POLL_MS, Switcher
        self.programs = Switcher(self.store.get("profile"))     # a profile per program (Profiles page)
        self.program_timer = QTimer(interval=POLL_MS)
        self.program_timer.timeout.connect(self._program_poll)
        self.front_found.connect(self._front_answer)
        self._front_asking = False
        self.program_timer.start()
        self.timer = QTimer(interval=33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        from .. import gazezoom
        if gazezoom.put_back_left_over():      # a zoom left on by a crash: the desktop's magnifier as it was
            print("unhindered: desktop magnifier put back as it was before the last zoom", flush=True)
        from .screentext import HoverReader     # the word the pointer rests on, read aloud (Reading page)
        self.cursor_watch = None                # reading from the text cursor (caret.py), while a binding wants it
        from . import pointer                   # (Wayland: where the head pointer was put is the pointer's place)
        pointer.HEAD = self._head_pointer
        self.read_light = None                  # its sentence highlighted on the screen (readlight.py)
        self.predict_watch = self.suggest_strip = None     # word prediction in any program, while on
        self._kept_words = set()                # words put back after an autocorrection (this run: not again)
        self.reported_pids = set()              # programs that report their typing themselves (accessibility)
        self.suggest_for = ("", -1)
        self.store.changed.connect(lambda k: self._features_sync() if k in ("features", "abilities") else None)
        self.store.changed.connect(lambda k: self._predict_sync() if k in ("predict_anywhere", "*") else None)
        self._predict_sync()
        self.echo = None                        # typing echo in any program (caret.TypingEcho), while set
        self.store.changed.connect(lambda k: self._echo_sync() if k in ("echo_typing", "*") else None)
        self._echo_sync()
        self.store.changed.connect(lambda k: self._cursor_sync() if k in ("bindings", "*") else None)
        self.store.changed.connect(lambda k: QTimer.singleShot(0, self._ruler_eyes)
                                   if k in ("ruler_on", "ruler_follow", "*") else None)
        self._cursor_sync()
        self.hover = HoverReader(lambda: self.screen_text_start("hover", self.store.get("read_hover_what")))
        self.store.changed.connect(lambda k: self._hover_sync() if k in ("read_hover", "read_hover_s", "*") else None)
        self._hover_sync()
        self.focus_reader = None                # (focusreader.FocusReader while "say what gets the focus" is on)
        self.walk = self.explore_light = None   # (exploring a window: explore.Walk, the frame around its element)
        self.display, self.display_failed = None, None      # (a braille display: brailledisplay.Display, why not)
        self.display_explored = False           # (it shows what the explorer is on: a routing key presses that)
        self.display_line = None                # (it shows the typed line: (start, cell positions, length, cursor))
        self.caret_shown, self.caret_braille_at = None, 0.0
        self.store.changed.connect(self._braille_display_sync)
        self.store.changed.connect(lambda k: self._focus_sync() if k in ("focus_speak", "*") else None)
        self._focus_sync()
        self.progress_watch = None              # (progressread.ProgressWatcher while progress bars are said)
        self.store.changed.connect(lambda k: self._progress_sync() if k in ("progress_say", "*") else None)
        self._progress_sync()
        from .ruler import Ruler
        self.ruler = Ruler(self.store, self._ruler_gaze)    # reading ruler (Reading & writing page, a binding)
        avail = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        self.resize(min(1280, avail.width()), min(860, avail.height()))   # (never bigger than the screen)
        if s.get("start_tracking"):
            QTimer.singleShot(200, self.start)
        test = self.page("Test")
        if test:
            test.dry.toggled.connect(lambda on: self._dry(on and self.stack.currentWidget() is test))
        self._show_state("stopped")

    # --- header -----------------------------------------------------------------------------------
    def _header(self):
        bar = self.header = QFrame()
        bar.setObjectName("header")
        from .widgets import FlowLayout
        flow = FlowLayout(bar, spacing=10)      # (wraps onto a second row on a narrow screen: a 1366 x 768 laptop
        flow.setContentsMargins(18, 10, 18, 10)  # or big text; one row it forced a window wider than the screen)

        def group():
            g = QWidget()
            lay = QHBoxLayout(g)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            flow.addWidget(g)
            return lay
        h = group()
        h.addWidget(_logo(28))
        title = QLabel(tr("Unhindered"))
        title.setObjectName("title")
        h.addWidget(title)
        from .. import BETA, __version__
        if BETA:                                # still being tested: features may change, things may break
            beta = QLabel(tr("BETA"))
            beta.setStyleSheet("color: %s; border: 1px solid %s; border-radius: 6px; padding: 1px 6px; "
                               "font-weight: 700;" % (theme.WARN, theme.WARN))
            beta.setToolTip(tr("Version %s, a beta: still being tested, features may change and things may break. "
                               "Feedback is welcome (Charity page).") % __version__)
            h.addWidget(beta)
        self.pill = QLabel()
        self.pill.setObjectName("pill")
        h.addWidget(self.pill)
        from . import busy
        self.busy = busy.INDICATOR = busy.Indicator()  # (something loading: only shown for waits that are felt)
        h.addWidget(self.busy)
        h = group()
        self.start_btn = QPushButton(tr("Start"))
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(lambda: self.stop() if self.runner else self.start())
        self.onoff = QPushButton(tr("On/Off (End)"))
        self.onoff.clicked.connect(lambda: self.runner and self.runner.toggle())
        cal = QPushButton(tr("Calibrate…"))
        cal.clicked.connect(self.calibrate)
        rec = QPushButton(tr("Recenter"))
        rec.setToolTip(tr("where your head points now becomes the centre (look straight at the screen first)"))
        rec.clicked.connect(lambda: self.runner and self.runner.recenter())
        for b in (self.start_btn, self.onoff, rec, cal):
            h.addWidget(b)
        h = group()
        named = QLabel(tr("Profile"))                # (linked: a screen reader says "Profile", not only the choice shown)
        h.addWidget(named)
        self.profile = QComboBox()
        named.setBuddy(self.profile)
        self.profile.setAccessibleName(tr("Profile"))
        self.profile.setMinimumWidth(140)
        self.profile.setToolTip(tr("a profile holds your bindings and settings, one per use (the desktop, a game). "
                                   "Changes are saved in the one shown at once"))
        self.profile.activated.connect(lambda i: self.switch_profile(self.profile.itemText(i)))
        h.addWidget(self.profile)
        h = group()
        named = QLabel(tr("Condition"))                # (linked: a screen reader says "Condition", not only the choice shown)
        h.addWidget(named)
        self.condition = QComboBox()
        named.setBuddy(self.condition)
        self.condition.setAccessibleName(tr("Condition"))            # whose training is used (conditions.py); a profile may name its own
        self.condition.setMinimumWidth(110)
        self.condition.setToolTip(tr("where and how you sit (desk, couch, bed: the light, the distance, the camera's angle). Each "
                                     "condition has its own face training, so your gestures are read as they look there"))
        self.condition.activated.connect(lambda i: self.store.set(
            "condition" if self.store.get("condition") else "active_condition", self.condition.itemData(i)))
        h.addWidget(self.condition)
        h = group()
        save_as = QPushButton(tr("Save as…"))
        save_as.setToolTip(tr("store the current settings as a new profile (changes are saved to the active one at once)"))
        save_as.clicked.connect(lambda: self.page("Profiles")._save_as())
        h.addWidget(save_as)
        self.saved_note = QLabel("")
        self.saved_note.setObjectName("faint")
        self.saved_note.setMinimumWidth(60)
        h.addWidget(self.saved_note)
        self.store.saved.connect(self._saved)
        h = group()
        self.look_btn = QPushButton()           # light / dark (more on the General page: high contrast)
        self.look_btn.setToolTip(tr("switch the window between light and dark"))
        self.look_btn.clicked.connect(lambda: self.store.set(
            "look", "dark" if self.store.get("look") == "light" else "light"))
        self._look_words()
        h.addWidget(self.look_btn)
        hide = QPushButton(tr("Hide"))
        hide.setToolTip(tr("hide the window; tracking goes on (icon in the panel)"))
        hide.clicked.connect(self.close)
        quit_btn = QPushButton(tr("Quit"))
        quit_btn.setObjectName("danger")
        quit_btn.setToolTip(tr("stop tracking and close Unhindered (Ctrl+Q)"))
        quit_btn.clicked.connect(self.quit)
        h.addWidget(hide)
        h.addWidget(quit_btn)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.quit)
        # keyboard and switch users: F6 between the menu and the page; Ctrl+Page Down / Up the next / previous page
        QShortcut(QKeySequence("F6"), self, activated=self.focus_switch)
        QShortcut(QKeySequence("F1"), self, activated=self.show_help)
        QShortcut(QKeySequence("Ctrl+PgDown"), self, activated=lambda: self.page_step(1))
        QShortcut(QKeySequence("Ctrl+PgUp"), self, activated=lambda: self.page_step(-1))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search.setFocus(Qt.ShortcutFocusReason),
                                                                   self.search.selectAll()))
        self._fill_header()
        return bar

    def _message_bar(self):
        """Warnings kept in the window (setting warnings_where "app"): a line under the header until closed."""
        bar = self.message_bar = QFrame()
        bar.setObjectName("card")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 6, 8, 6)
        self.message_text = QLabel("")
        self.message_text.setWordWrap(True)
        self.message_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        h.addWidget(self.message_text, 1)
        close = QPushButton("✕")
        close.setAccessibleName(tr("Close the message"))
        close.setToolTip(tr("Close the message"))
        close.clicked.connect(bar.hide)
        h.addWidget(close)
        bar.hide()
        return bar

    def _saved(self):
        self.saved_note.setText(tr("saved ✓"))
        QTimer.singleShot(1500, lambda: self.saved_note.setText(""))

    def _fill_header(self):
        self.profile.blockSignals(True)
        self.profile.clear()
        names = profiles() or [self.store.get("profile")]
        self.profile.addItems(names)
        self.profile.setCurrentText(self.store.get("profile"))
        self.profile.blockSignals(False)
        from ..conditions import load
        self.condition.blockSignals(True)
        self.condition.clear()
        self.condition.addItem(tr("(shared)"), "")
        for c in load(self.store.get("scenarios")):
            self.condition.addItem(c["name"], c["name"])
        own = self.store.get("condition")       # the profile's own condition wins: changing it here changes the
        if own:                                 # profile's (it was locked here, which looked broken)
            i = self.condition.findData(own)
            if i >= 0:
                self.condition.setItemText(i, tr("%s (this profile)") % own)
        self.condition.setCurrentIndex(max(self.condition.findData(own or self.store.get("active_condition")), 0))
        self.condition.setToolTip(tr("this profile uses '%s': picking another changes the profile's choice") % own
                                  if own else tr("where and how you sit (desk, couch, bed: the light, the distance, "
                                                 "the camera's angle). Each condition has its own face training, so "
                                                 "your gestures are read as they look there"))
        self.condition.blockSignals(False)

    def _show_state(self, state):
        snap = self.runner.snapshot if self.runner else None
        on = snap.live["on"] if snap else None
        PILL = ("error", "starting…", "stopped", "tracking ON", "tracking OFF", "running",
                "camera disconnected")          # shown through tr()
        if state.startswith("error"):
            text, colour = "error", theme.BAD
            self.pill.setToolTip(state)
        elif state == "starting":
            text, colour = "starting…", theme.FAINT
        elif state == "camera lost":            # (unplugged: it is opened again as soon as it is back)
            text, colour = "camera disconnected", theme.BAD
            self.pill.setToolTip(tr("No pictures from the camera: plug it in again (or check the cable). Tracking "
                                    "carries on by itself once it is back."))
        elif self.runner is None or state == "stopped":
            text, colour = "stopped", theme.FAINT
        else:
            text, colour = ("tracking ON" if on else "tracking OFF") if on is not None else "running", (
                theme.OK if on else theme.WARN)
        want = tr("Stop") if self.runner else tr("Start")
        if self.start_btn.text() != want:       # (also when the state text stays: a start that ended in an error)
            self.start_btn.setText(want)
            self.onoff.setEnabled(self.runner is not None)
        if (text, colour) == getattr(self, "_shown", None):
            return                              # called 30x per second: only restyle on a change
        from . import busy
        if text == "starting…":                 # (camera and face model: a second or two)
            busy.begin("tracker", tr("Starting the camera…"))
        else:
            busy.end("tracker")
        if getattr(self, "_shown", None) is not None and text != "starting…":    # (screen readers: say the change)
            from .badge import announce
            announce(self.pill, tr(text))
            self.last_announcement = tr(text)
        self._shown = (text, colour)
        self.pill.setText(tr(text))
        self.pill.setStyleSheet("background: %s; color: %s" % (colour, theme.ON_STATUS))
        if hasattr(self, "tray_icon"):
            from .. import BETA
            self.tray_icon.setToolTip((tr("Unhindered (beta): ") if BETA else tr("Unhindered: ")) + text)

    # --- tracker ------------------------------------------------------------------------------------
    def start(self):
        if self.runner or self.proc or self.quitting:     # (a restart scheduled just before quitting must not start
            return                                         # a tracker nobody stops: Qt aborts at exit)
        self.stopping = [r for r in self.stopping if r.isRunning()]
        if self.stopping:                       # the old one still has the camera: try again shortly
            QTimer.singleShot(200, self.start)
            return
        if not CALIBRATION.exists():
            self.pill.setToolTip(tr("not calibrated yet: press Calibrate…"))
        self.dry_was = None                     # a new tracker starts with output on
        self.runner = Runner(self.here, dict(self.store.cfg), self.store.cal)
        # first start: output off from the first frame until calibrated (the Live page says why)
        self.runner.uncal_off = not CALIBRATION.exists()
        self.runner.status.connect(self._status)
        self.runner.finished.connect(self._runner_done)
        self._page(self.nav.currentRow())
        self.runner.start()

    def _wake_by_voice(self):
        """The tracker is stopped (camera off): only the microphone listens, for the words bound to "Tracking on" or
        "Tracking on/off", so the app can be started by voice with only the sensor that binding needs kept active.
        Other words do nothing."""
        from ..bindings import active
        wake = {b["trigger"] for b in active(self.store.get("bindings"), self.store.get("mode"))
                if b["action"] in ("tracking_on", "tracking_toggle") and b["trigger"].startswith("Say:")}
        heard = set(self.voice.events())
        if wake & heard:
            self.start()

    def stop(self):
        if self.runner:
            r, self.runner = self.runner, None
            r.stop(wait=False)                  # keep a reference until it has really ended
            self.stopping.append(r)
            r.finished.connect(lambda r=r: self.stopping.remove(r) if r in self.stopping else None)
            self._show_state("stopped")

    def _status(self, state):
        if state.startswith("camera moved: "):  # the camera came back under another number: keep that one
            self.store.set("camera", int(state.split(": ")[1]))
            return
        if state == "note: face model":         # MediaPipe cannot run on this processor: said once a run
            self.note(tr("The face tracker cannot run on this computer's processor: head and face tracking and hand "
                         "gestures are off. Keys, switches, sounds and printed markers still work."), theme.WARN)
            return
        self.last_state = state
        if state == "running":
            self._apply_dry()
        self._show_state(state)
        PILL = ("error", "starting…", "stopped", "tracking ON", "tracking OFF", "running",
                "camera disconnected")          # shown through tr()
        if state.startswith("error") and "could not be opened" in state:
            self._camera_failed(state[7:])
        elif state.startswith("error"):
            QMessageBox.warning(self, tr("Unhindered"), tr("The tracker stopped: %s\n\n(details: %s)") % (state[7:], LOG))

    def _camera_failed(self, why):
        """The camera could not be opened (another program has it, or it is unplugged): try again, or pick another
        camera on the General page. While the setup wizard is open it says so itself (no box over it)."""
        if self.wizard is not None:
            self.wizard.camera_failed(why)
            return
        box = QMessageBox(QMessageBox.Warning, tr("Unhindered"), tr("The camera could not be opened: %s") % why,
                          QMessageBox.NoButton, self)
        again = box.addButton(tr("Try again"), QMessageBox.AcceptRole)
        other = box.addButton(tr("Choose another camera"), QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)

        def done(_):
            if box.clickedButton() is again:
                QTimer.singleShot(300, lambda: self.runner is None and self.start())     # (after the old one ended)
            elif box.clickedButton() is other:
                self.open_page("General")
        # only over the main window, without waiting here: the app's other windows (word suggestions under the text
        # cursor, the ruler, the loupe) stay usable while it is open
        box.setWindowModality(Qt.WindowModal)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.finished.connect(done)
        box.open()
        self.camera_box = box

    def _runner_done(self):
        if self.runner is not None and not self.runner.isRunning():
            self.runner = None
            self._show_state(getattr(self, "last_state", "stopped"))

    def clean_mic(self):
        """The noise-reduced copy of a microphone made or removed as set (mic_clean), in a thread; the voice commands
        open it again once it is there."""
        from .. import cleanmic
        from ..system import NS_SOURCE
        from . import busy
        want, master = bool(self.store.get("mic_clean")), self.store.get("mic_clean_master") or ""
        if want == cleanmic.CLEAN.running and (not want or master in ("", cleanmic.CLEAN.master)):
            return
        values = cleanmic.settings(self.store.cfg)

        def then(err):
            if err:
                print("unhindered: noise-reduced microphone: %s" % err)
                if want:
                    self.note(tr("Noise-reduced microphone: %s") % err, theme.BAD)
            if want and self.voice is not None and self.store.get("voice_device") == "pulse:" + NS_SOURCE:
                self.voice.stop()
                self.voice = None
                self._voice()
        busy.run("noise-reduced microphone", tr("Making a noise-reduced copy…") if want else tr("Removing it…"),
                 lambda: cleanmic.CLEAN.start(master, values) if want else cleanmic.CLEAN.stop(), then)

    def _voice(self):
        """Microphone listener on/off with the setting voice_on (only open while on)."""
        from ..abilities import enabled
        # (the voice feature off on the Features page: the microphone stays closed whatever voice_on says)
        want = bool(self.store.get("voice_on")) and enabled(self.store.cfg, "voice")
        if want and self.voice is None:
            try:
                from ..voice import Listener
                v = Listener(device=self.store.get("voice_device") or None)
                v.commands.strict = float(self.store.get("voice_strict"))
                self._voice_diag(v)
                v.start()
                self.voice, self.voice_error = v, ""
            except Exception as e:              # no microphone, PortAudio missing, ...: say so on the Voice page
                self.voice, self.voice_error = None, str(e)
                print("unhindered: voice:", e)
        elif not want and self.voice is not None:
            self.voice.stop()
            self.voice = None

    def _voice_diag(self, v):
        """Voice diagnostics on: each heard sound's features and decision into a new folder (Voice page)."""
        if self.store.get("voice_diag"):
            if v.diag is None:
                import time as _t
                from ..system import data_dir
                v.diag, v.diag_n = data_dir() / "voice-diag" / _t.strftime("%Y%m%d-%H%M%S"), 0
        else:
            v.diag = None

    def _feature(self, name):
        """Whether a feature is on (Features page)."""
        from ..abilities import enabled
        return enabled(self.store.cfg, name)

    def _features_sync(self):
        """A feature switched on or off (Features page): what runs in the background for it follows."""
        self._predict_sync()
        self._echo_sync()
        self._hover_sync()
        self._cursor_sync()
        self._progress_sync()
        self._focus_sync()
        if self.store.get("colour_filter") != "off":
            self._colour_filter()
        if not self._feature("accessibility"):
            self.stop_eye_overlay()             # (the loupe that follows the eyes)

    def _colour_filter(self):
        """The screen colour filter as set (Colours: Visual aids page; off with that feature off); a reason is shown
        when it cannot be."""
        from .. import colourfilter
        kind = self.store.get("colour_filter") if self._feature("accessibility") else "off"
        err = colourfilter.apply(kind, self.store.get("colour_filter_strength"))
        self.colour_filter_error = err if self.store.get("colour_filter") != "off" else None
        if err:
            print("unhindered: colour filter: %s" % err, flush=True)

    def _changed(self, key):
        if key in ("colour_filter", "colour_filter_strength"):
            if self.store.get("colour_filter") != "off":
                self.store.set("colour_filter_last", self.store.get("colour_filter"))
            self._colour_filter()
        if key in ("text_scale", "text_spacing", "typeface"):
            self._text_later.start()            # (a dragged slider: applied once, when it settles)
        if key in ("look", "palette", "*"):
            self._apply_look()
        if key == "voice_device" and self.voice is not None:    # another microphone: listen again
            self.voice.stop()
            self.voice = None
        if key == "mic_clean":
            self.clean_mic()
        elif key.startswith("mic_clean_"):
            from .. import cleanmic
            cleanmic.CLEAN.set(cleanmic.settings(self.store.cfg))
        if key in ("voice_on", "voice_device", "*", "abilities", "features"):
            self._voice()
        if key in ("abilities", "features", "*"):
            self._menu_visible()
        if key in ("voice_strict", "*") and self.voice is not None:
            self.voice.commands.strict = float(self.store.get("voice_strict"))
        if key in ("voice_diag", "*") and self.voice is not None:
            self._voice_diag(self.voice)
        if key == "autostart":
            self._autostart(self.store.get("autostart"))
        if key in ("mode", "profile", "*", "scenarios", "active_condition", "condition"):
            self._fill_header()
        if key == "camera" and self.store.get("camera") != self._camera_was:     # each camera its own calibration
            from ..config import switch_camera_calibration
            old, self._camera_was = self._camera_was, self.store.get("camera")
            if switch_camera_calibration(old, self._camera_was):
                self.note(tr("Camera %s's own head calibration is used (camera %s's is kept).") % (self._camera_was, old),
                          theme.OK)
            else:
                self.note(tr("Camera %s has no head calibration of its own yet: the one of camera %s is used until you "
                             "calibrate (both are kept).") % (self._camera_was, old), theme.WARN)
            from ..config import load_calibration
            self.store.cal = load_calibration()     # (the tracker restarts with it below)
        sending = self.store.get("virtual_camera") != "off"     # (the camera opens bigger while sending)
        restart = key in RESTART_KEYS or (key in ("virtual_camera", "*") and sending != getattr(self, "_sending", sending))
        self._sending = sending
        failed = self.runner is None and getattr(self, "last_state", "").startswith("error")
        if restart and (self.runner or failed):  # (also after a failed start: e.g. another camera chosen)
            self.stop()
            QTimer.singleShot(300, self.start)

    def switch_profile(self, name):
        """The person picks a profile (header, Profiles page, a binding): it is their own profile now."""
        from ..config import safe_name
        name = safe_name(name)
        self.programs.manual(name)
        self.store.base_profile = None
        self.store.reload(name)
        self.store.save()                       # config.toml: this profile is the active one now
        self._fill_header()

    def _program_poll(self):
        """The timer's look at the program in front: asking the desktop takes two xprop calls (6-11 ms; on Wayland
        the accessibility interface), so with rules it is asked in a thread and _program_tick gets the answer."""
        from ..programprofiles import rules
        if not (rules(self.store.cfg) if self.store.cfg.get("program_switch", True) else {}) or self._ours_in_front():
            self._program_tick()                # (nothing to ask: no rules, or our own window in front)
            return
        if self._front_asking:
            return
        self._front_watch()                     # (Wayland: started here, in the window's thread)
        self._front_asking = True

        def ask():
            from ..system import focused_info
            try:
                got = focused_info()
            except Exception:                   # (never a crash for a look)
                got = (None, "")
            try:
                self.front_found.emit(got)
            except RuntimeError:                # (the window is gone: the app quit meanwhile)
                pass
        import threading
        threading.Thread(target=ask, name="program in front", daemon=True).start()

    def _front_answer(self, got):
        self._front_asking = False
        self._program_tick(front=got)

    def _program_tick(self, front=None):
        """A profile per program: look which program is in front and switch when it changed (programprofiles.py).
        Looked at only while there are rules. front: (program names, title) already asked (_program_poll), else
        asked now."""
        from ..config import profiles
        from ..programprofiles import rules
        cfg, sw = self.store.cfg, self.programs
        r = rules(cfg) if cfg.get("program_switch", True) else {}
        if not r:
            back = sw.restore(cfg["profile"], profiles()) if self.store.base_profile else None
            if back:
                self._switch_for_program(back)
            return
        if self._ours_in_front():
            return
        if front is None:
            self._front_watch()
            from ..system import focused_info
            front = focused_info()
        program, title = front                  # (the title stays in memory: never logged)
        engine = self.runner.engine if self.runner is not None else None
        held = False
        mouse = engine.mouse if engine is not None else None
        if mouse is not None:                   # (a drag: switching now would let go of it; held keys do not wait,
            from ..outputs import BUTTON_CODES  # a profile may hold keys on any face gesture, e.g. a game's)
            with mouse.hold_lock:
                held = any(who for code, who in mouse.holders.items() if code in BUTTON_CODES.values())
        if (engine is not None and engine.busy) or self.proc is not None:
            return                              # calibrating, recording, full screen: after that
        can = not held
        name = sw.tick(program, cfg["profile"], r, profiles(), can, title=title)
        if name:
            self._switch_for_program(name)

    def _head_pointer(self):
        """Where the running tracker put the pointer last (desktop mode on Wayland), else None."""
        engine = self.runner.engine if self.runner is not None else None
        screen = getattr(getattr(engine, "mouse", None), "screen", None)
        return screen.at if getattr(screen, "abs", None) is not None else None

    def _front_watch(self):
        """Wayland does not say which window is in front: the accessibility interface does (caret.ActiveWindow),
        started the first time a profile per program is looked for."""
        from .. import system
        if getattr(self, "front_watch", None) is not None or not system.wayland():
            return
        from ..caret import ActiveWindow
        w = ActiveWindow()
        if w.start():
            self.front_watch = w
            system.FRONT, system.WINDOWS = w.front, w.windows
        else:
            self.front_watch = False            # (tried: not again)
            print("unhindered: the window in front cannot be followed: %s" % w.error, flush=True)

    @staticmethod
    def _ours_in_front():
        """Our own window (or one of its dialogs) has the keyboard: not a program to switch for."""
        from PySide6.QtWidgets import QApplication
        from ..system import front_is_ours
        ours = front_is_ours()
        return QApplication.activeWindow() is not None if ours is None else ours

    def _switch_for_program(self, name):
        """Use a profile because of the program in front (not the person's choice: config.toml keeps theirs)."""
        own = self.programs.base
        self.store.base_profile = own if name != own else None
        self.store.reload(name)
        self.store.save()
        self._fill_header()
        waited = self.programs.waited
        print("unhindered: profile %s (program in front%s)" % (
            name, "; waited %.1f s for a held button" % waited if waited else ""), flush=True)


    # --- start at login, away lock ----------------------------------------------------------------------
    def _autostart(self, on):
        """Start hidden in the panel at login (only while ticked): Linux ~/.config/autostart/unhindered.desktop,
        Windows the person's login programs (Run key)."""
        from ..system import set_autostart
        try:
            set_autostart(on, self.here)
        except OSError as e:
            self.note(tr("Could not change the login programs: %s") % e, theme.BAD)

    def _break(self, live):
        """A break reminder (General page) after break_minutes of tracking with the face seen; a pause resets it."""
        minutes = float(self.store.get("break_minutes") or 0)
        if minutes <= 0:
            self.break_timer = None
            return
        from .livepage import BreakTimer
        if getattr(self, "break_timer", None) is None or self.break_timer.every != minutes * 60:
            self.break_timer = BreakTimer(minutes * 60)
        active = bool(live and live.get("on") and live.get("face"))
        if self.break_timer.update(active, time.monotonic()):
            print("unhindered: break reminder", flush=True)
            self.note(tr("Time for a short break: let your head and neck rest, look into the distance, roll your "
                         "shoulders."), theme.ACCENT)

    def _no_face(self, live):
        """Say when no face is found (livepage.NoFace): the Live page card; once per tracker run, when the camera
        has not seen a face at all since it started, also a note (read out by a screen reader). Not with the marker
        as the only pointer (no face needed)."""
        from .livepage import NO_FACE, NoFace
        if not hasattr(self, "no_face"):
            self.no_face, self.no_face_said = NoFace(), False
        if self.store.get("head_source") == "marker":
            live = None
        state = self.no_face.update(live, time.monotonic())
        if live is None:
            self.no_face_said = False
        page = self.page("Live")
        if page is not None:
            page.show_no_face(state)
        if state == "never" and not self.no_face_said:
            self.no_face_said = True
            print("unhindered: no face seen since tracking started", flush=True)
            self.note(tr(NO_FACE["never"]).split("?")[0] + "?", theme.WARN)

    def _away(self, live):
        """Lock the screen when no face has been seen for away_seconds (an away-from-computer lock).
        Once per absence; seeing a face again re-arms it."""
        now = time.monotonic()
        if not self.store.get("away_lock") or live is None or live.get("face"):
            self.away_since, self.away_done = None, False
            return
        if self.away_since is None:
            self.away_since = now
        if not self.away_done and now - self.away_since >= self.store.get("away_seconds"):
            self.away_done = True
            print("unhindered: no face for %d s: locking the screen" % self.store.get("away_seconds"), flush=True)
            lock_screen()

    def _tracker_ready(self, tries, again):
        """Calibration and recording need the running tracker: start it once and wait (up to 10 s);
        False = not yet (again() is called later) or it failed (then nothing more: the error was
        shown once; otherwise every retry would start it again, with an error box each)."""
        if self.runner is not None and self.runner.engine is not None:
            return True
        if tries == 0 and self.runner is None:
            self.start()
        if self.runner is None and tries > 0 and not self.stopping:
            return False                        # it started and ended (error): give up
        if tries < 100:
            QTimer.singleShot(100, again)
        return False


    # --- pages ----------------------------------------------------------------------------------------
    def _dry(self, want):
        """Test page: tracking output off while it is shown, back to how it was when leaving. Also
        applied when the tracker (re)starts while the page is open."""
        self.dry_want = want
        self._apply_dry()

    def _apply_dry(self):
        r = self.runner
        if r is None or r.engine is None:
            return
        if self.dry_want and self.dry_was is None:
            if r.engine.pad is not None and self.wizard is None:
                return                          # an open pad stays (tracking off would close it, also under someone who
                #                                 goes through the menu with it): it has the gestures and the pointer
                #                                 to itself; the output goes off once it closes (_tick)
            self.dry_was = r.on_target()
            r.set_on(False)
        elif not self.dry_want and self.dry_was is not None:
            if self.dry_was:
                r.set_on(True)
            self.dry_was = None

    def page(self, name):
        return next((p for n, p in self.pages if n == name), None)

    def visible_pages(self):
        """[(name, page)] of the pages in the menu now (not those of features switched off)."""
        shown = {self.nav.item(r).data(Qt.UserRole) for r in range(self.nav.count())
                 if self.nav.item(r).data(Qt.UserRole) is not None}
        return [(n, p) for i, (n, p) in enumerate(self.pages) if i in shown]

    def shown_names(self):
        """Page name -> its name in the menu (translated)."""
        return {n: tr(SHOWN.get(n, n)) for n, _ in self.pages}

    def wizard_open(self):
        """The setup wizard (features.Wizard): the tracker runs (camera), its output stays off, hands are looked for."""
        if self.wizard is not None:
            self.wizard.raise_()
            return
        from .features import Wizard
        if self.runner is None:
            self.start()
        self.wizard = Wizard(self, self.store)
        self._dry(True)
        self.wizard.finished.connect(self._wizard_closed)
        self.wizard.show()

    def _wizard_closed(self, *_):
        self.wizard = None
        if self.runner:
            self.runner.force_hands = False
        self._page(self.nav.currentRow())       # back to how the current page wants it (output, gestures)

    def _offer_intro(self):
        """First start: the introduction (ui/intro.py) once; then the setup wizard when that is offered."""
        if self.store.get("intro_done"):
            self._offer_wizard()
            return
        self.show_intro(then=self._offer_wizard)

    def show_intro(self, then=None):
        from .intro import Intro
        if getattr(self, "intro", None) is not None:
            self.intro.raise_()
            return
        self.intro = Intro(self, self.store)
        self.intro.go.connect(self._intro_go)

        def closed(_):
            self.intro = None
            if then is not None:
                then()
        self.intro.finished.connect(closed)
        self.intro.open()

    def _intro_go(self, page):
        if page == "Calibrate":
            QTimer.singleShot(0, self.calibrate)
        else:
            self.open_page(page)

    def _offer_wizard(self):
        """First start: offer the setup wizard once (later: the Features page). Experimental: only offered while the
        experimental features are shown."""
        if self.store.get("wizard_done") or not self.store.get("experimental"):
            return
        self.store.set("wizard_done", True)
        if QMessageBox.question(self, tr("Setup"), tr("Shall we check what you can do (head, face, hands, voice), so only "
                                                      "what makes sense for you is switched on? It takes about a minute. "
                                                      "You can also do it later on the Features page.")) \
                == QMessageBox.Yes:
            self.wizard_open()

    def _ask_google_block(self):
        """Windows, once: block MediaPipe's usage reports with the hosts file? (later: General page)"""
        from ..system import PLATFORM
        if PLATFORM != "windows" or self.store.get("google_block_asked"):
            return
        from .. import googleblock
        self.store.set("google_block_asked", True)
        if googleblock.state() is not False:    # already blocked (or the file cannot be read): nothing to ask
            return
        from .generalpage import google_block, google_text
        if QMessageBox.question(self, tr("Google usage reports"), google_text() + "\n\n" + tr(
                "Block the lookup with the hosts file now? (You can change it later on the General page.)")) \
                == QMessageBox.Yes:
            self._google_timer = google_block(True, lambda state: self.note(
                tr("Google's address is blocked in the hosts file.") if state else
                tr("The hosts file was not changed."), theme.OK if state else theme.WARN))

    def _look_words(self):
        self.look_btn.setText(tr("Dark mode") if self.store.get("look") == "light" else tr("Light mode"))

    def _apply_look(self):
        """The look and the status colours, at once in every window that is there (about a second)."""
        from PySide6.QtWidgets import QApplication
        from . import busy
        look, palette = self.store.get("look"), self.store.get("palette")
        self._look_words()
        if (look, palette) == (theme.LOOK, theme.PALETTE):
            return
        with busy.blocking("look", tr("Changing the colours…")):
            theme.relook(QApplication.instance(), look, palette, self.store.get("text_scale"))
        self._shown = None                      # (the state's new colour is not a change to announce)

    def _apply_text(self):
        """Text size, spacing and typeface for the whole app. A new size restyles every widget (about a second with
        all the pages): the indicator says so first; spacing and typeface alone are only a new font (instant)."""
        from PySide6.QtWidgets import QApplication
        from . import busy
        app = QApplication.instance()
        args = (app, self.store.get("text_scale"), self.store.get("text_spacing"), self.store.get("typeface"))
        if theme.text_restyles(*args):
            with busy.blocking("text", tr("Changing the text size…")):
                theme.text_settings(*args)
                self._fit_nav()                 # (bigger letters: a wider menu)
        else:
            theme.text_settings(*args)
            self._fit_nav()

    def _fit_nav(self):
        """The menu as wide as its widest item, with room for its scroll bar (a low window needs one; with a fixed
        width that bar covered the item ends and a sideways bar appeared: "Reading & writin"), at most NAV_MAX; an
        item that is still too wide (big text) is broken over two lines by the menu itself (the list view's own word
        wrap left "Face & …" under the theme's styling)."""
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QFontMetrics
        nav = self.nav
        nav.ensurePolished()                    # (the theme's font size is the menu's only once it is styled)
        for r in range(nav.count()):            # (the items' own text first, to measure)
            it = nav.item(r)
            if it.data(Qt.UserRole + 1) is None:
                it.setData(Qt.UserRole + 1, it.text())
            it.setText(it.data(Qt.UserRole + 1))
            it.setSizeHint(QSize())
            if it.data(Qt.UserRole + 2):        # (bold in the menu's styled size, again after a text size change)
                f = QFont(nav.font())
                f.setBold(True)
                it.setFont(f)
        nav.doItemsLayout()
        bar = nav.style().pixelMetric(nav.style().PixelMetric.PM_ScrollBarExtent)
        extra = bar + 2 * nav.frameWidth() + 16 + 24    # (+ the item's own padding)
        longest = max((QFontMetrics(it.font() if it.data(Qt.UserRole + 2) else nav.font()).horizontalAdvance(
                           t[:len(t) - len(t.lstrip())] + w) for it, t in
                       ((it, it.data(Qt.UserRole + 1)) for it in map(nav.item, range(nav.count()))) for w in t.split()),
                      default=0)
        width = max(min(max(190, nav.sizeHintForColumn(0) + extra), NAV_MAX), longest + extra)   # (a single word
        #                                                                     such as "Magnifier" cannot wrap)
        nav.setFixedWidth(width)
        if nav.parentWidget() is not None:
            nav.parentWidget().setFixedWidth(width)     # (the sidebar: the search above it never makes it wider)
        room = width - extra
        for r in range(nav.count()):
            it = nav.item(r)
            text = it.data(Qt.UserRole + 1)
            fm = QFontMetrics(nav.font() if it.font() == QFont() else it.font())
            if fm.horizontalAdvance(text) <= room or " " not in text.strip():
                continue
            indent = text[:len(text) - len(text.lstrip())]
            words, lines = text.split(), [""]
            for word in words:                  # (greedy, on whole words)
                trial = (lines[-1] + " " + word).strip()
                if lines[-1] and fm.horizontalAdvance(indent + trial) > room:
                    lines.append(word)
                else:
                    lines[-1] = trial
            it.setText("\n".join(indent + line for line in lines))
            it.setSizeHint(QSize(room, fm.lineSpacing() * len(lines) + 18 + 4))    # (+ the theme's 9 px padding)

    def _menu_visible(self):
        """Pages of features that are off (Features page) leave the menu; a section without pages too."""
        from ..abilities import hidden_pages
        hide = hidden_pages(self.store.cfg)
        names = [n for n, _ in self.pages]
        head, keep = None, []                   # (head: a section title, shown once one of its pages is)
        for item in self.nav_items:
            idx = item.data(Qt.UserRole)
            if idx is None:
                head = item
                continue
            if names[idx] in hide:
                continue
            if item.text().startswith("    ") and head is not None:
                keep.append(head)
                head = None
            keep.append(item)
        if show_items(self.nav, self.nav_items, lambda item: any(item is k for k in keep)):
            self._fit_nav()
        current = self.stack.currentIndex()
        if 0 <= current < len(names) and names[current] in hide:
            self.nav.setCurrentRow(-1)
            self.open_page("Live")

    def open_page(self, name):
        """Show a page by name; False if it is not there (e.g. Training hidden by --no-training-mode)."""
        for i, (n, _) in enumerate(self.pages):
            if n == name:
                for row in range(self.nav.count()):
                    if self.nav.item(row).data(Qt.UserRole) == i:
                        self.nav.setCurrentRow(row)
                        return True
        return False

    def show_help(self):
        """F1: the Help page, at the help for the page that was open."""
        i = self.stack.currentIndex()
        name = self.pages[i][0] if 0 <= i < len(self.pages) else None
        self.help.show_page(None if name == "Help" else name)
        self.open_page("Help")
        self.help.text.setFocus()
        return self.help

    def page_step(self, step):
        """The next (1) or previous (-1) page in the menu, past section titles."""
        row = self.nav.currentRow()
        for _ in range(self.nav.count()):
            row = (row + step) % self.nav.count()
            item = self.nav.item(row)
            if item.data(Qt.UserRole) is not None:
                self.nav.setCurrentRow(row)
                return

    def focus_switch(self):
        """F6: from the menu to the page's first control, from the page back to the menu."""
        if self.nav.hasFocus() or self.focusWidget() is self.nav:
            from .widgets import reading_order
            page = self.stack.currentWidget()
            inner = page.widget() if hasattr(page, "widget") and callable(page.widget) else page
            order = reading_order(inner) if inner is not None else []
            (order[0] if order else page).setFocus(Qt.TabFocusReason)
        else:
            self.nav.setFocus(Qt.TabFocusReason)

    def _page(self, row):
        item = self.nav.item(row)
        if item is None or item.data(Qt.UserRole) is None:     # a section title
            return
        self.stack.setCurrentIndex(item.data(Qt.UserRole))
        shown = item.data(Qt.UserRole + 1) or item.text()
        self.stack.setAccessibleName(" ".join(shown.split()))     # (a screen reader says which page it entered)
        page = self.stack.currentWidget()
        self._dry(isinstance(page, TestPage) and page.dry.isChecked())
        if self.runner:
            self.runner.show_gestures = bool(getattr(page, "wants_gestures", False))
            if getattr(page, "wants_pad", False):
                if self.runner.test_pad is None:
                    from ..handpad import HandPad
                    self.runner.test_pad = HandPad()
            else:
                self.runner.test_pad = None


    def note(self, text, colour):
        """A short message on screen for a few seconds (the badge: also while you work in another program). A
        warning or problem stays in the window instead when the person chose that (warnings_where "app"): nothing
        on top of a presentation or a game."""
        if colour in (theme.WARN, theme.BAD) and self.store.get("warnings_where") == "app":
            self.message_text.setText(text)
            self.message_text.setStyleSheet("color: %s" % colour)
            self.message_bar.setAccessibleName(text)
            self.message_bar.show()
            return
        if self.badge is None:
            from .badge import Badge
            self.badge = Badge()
        self.badge.say(text, colour, lasting=True)


    def _wayland_note(self):
        """Once, on a Wayland desktop: some parts cannot work here (the Features page lists them and the way out)."""
        from .. import session
        if self.store.get("wayland_note_done") or not session.limits():
            return
        self.store.set("wayland_note_done", True)
        self.note(tr("On this desktop (Wayland) some parts cannot work: the Features page lists them."), theme.WARN)

    def _slow_hint(self):
        """Once: the face model takes too long for 30 frames a second on this computer -> suggest the "old or slow"
        setting (General page, Computer)."""
        if self.store.get("perf_hint_done") or self.store.get("performance") != "balanced" or self.runner is None:
            return
        tracker = getattr(getattr(self.runner, "engine", None), "tracker", None)
        tracker = getattr(tracker, "main", tracker)     # (with face views: the main camera's tracker)
        work = list(getattr(tracker, "work_ms", []))
        if len(work) < 300:                     # (about 10 s of frames first)
            return
        ms = sorted(work)[len(work) // 2]
        if ms > SLOW_MS:
            self.store.set("perf_hint_done", True)
            self.note(tr("This computer is slow for the camera (%d ms per picture). General page, Computer: "
                         "\"old or slow\" makes tracking smoother.") % ms, theme.WARN)

    def _trigger_block(self, snap):
        """What you just triggered, on screen in any program (General page, Messages)."""
        g = self.store.get
        if not g("trigger_block") or snap is None or snap.fired is None:
            if self.trigger_block is not None and self.trigger_block.isVisible():
                self.trigger_block.hide()
            return
        if self.trigger_block is None:
            if not snap.fired and not snap.counting:
                return
            from .triggerblock import TriggerBlock
            from ..system import front_full_screen
            self.trigger_block = TriggerBlock()
            self.trigger_block.full_screen = front_full_screen
            self.trigger_block.seen_n = snap.fired[-1][0] - 1 if snap.fired else 0
        want = (g("trigger_block_place"), g("trigger_block_size"), g("trigger_block_fullscreen"),
                g("trigger_block_speak"))
        if getattr(self, "_block_setup", None) != want:
            self._block_setup = want
            self.trigger_block.setup(*want)
        self.trigger_block.update_from(snap.fired, snap.counting)

    def _tick(self):
        self._slow_hint()
        if self.dry_want and self.dry_was is None:
            self._apply_dry()                   # (the Test page waited for an open pad to close)
        if time.monotonic() - getattr(self, "_my_words_saved", 0.0) > MY_WORDS_SAVE_S:
            self._my_words_saved = time.monotonic()
            self._save_my_words()
        snap = self.runner.snapshot if self.runner else None
        if self.suggest_strip is not None and self.suggest_strip.isVisible():     # (the one lit by the head)
            eng = self.runner.engine if self.runner is not None else None
            self.suggest_strip.set_lit(eng.suggest_lit if eng is not None else None)
            if time.monotonic() - getattr(self, "suggest_time", 0.0) > SUGGEST_STALE_S:
                self._suggest("", lambda: None)     # (no typing for a while: not left lying around)
        d = self.dictation
        if d is not None and d.recording and getattr(d, "wants_stop", False):  # silence (Reading page): a 2nd gesture
            print("unhindered: dictation stopped on silence", flush=True)
            self.dictate()
        text = self.dictation.done() if self.dictation is not None else None
        if text:
            self.write_text(text + " ")
        self._dictation_state()
        if self.badge is not None and self._dict_state not in ("listening", "writing"):
            self.badge.say(None, theme.OK)      # (an outcome hides itself after a few seconds)
        self._trigger_block(snap)
        engine = self.runner.engine if self.runner is not None else None     # one read: it can stop meanwhile
        if engine is not None and engine.voice is not self.voice:
            engine.voice = self.voice           # voice commands reach the engine (its frame thread reads them)
        if self.runner is None and self.voice is not None and not self.proc:
            self._wake_by_voice()
        saved = getattr(self, "audio_saved", None)
        if saved is not None:                   # a text saved as audio (save_audio): say how it went
            self.audio_saved = None
            p, error = saved
            self.note(tr("Saved as audio: %s") % p if error is None else tr("Could not save the audio: %s") % error,
                      theme.OK if error is None else theme.BAD)
        while engine is not None and engine.requests:      # bindings the window carries out (mode, profile, reading)
            kind, name = engine.requests.popleft()
            if kind in ("read", "spell"):
                speaking = self.speaker is not None and self.speaker.speaking
                self.stop_reading() if speaking else self.read_selection(kind == "spell", name or None)
            elif kind == "read_stop":
                self.stop_reading()
            elif kind in ("screen_read", "screen_copy"):   # text from the screen (OCR); reading: again = stop
                speaking = self.speaker is not None and self.speaker.speaking
                if kind == "screen_read" and speaking:
                    self.stop_reading()
                else:
                    self.screen_text_start(kind[7:], name)
            elif kind == "say":                 # a pad says a word just typed, or a say: phrase (in the pad's language)
                text, lang = name if isinstance(name, tuple) else (name, None)
                self.read_aloud(text, lang=lang)
            elif kind == "colour":              # the screen colour filter on/off (on: the kind last chosen)
                now = self.store.get("colour_filter")
                new = "off" if now != "off" else self.store.get("colour_filter_last")
                self.store.set("colour_filter", new)
                kinds = {"deutan": tr("green weak"), "protan": tr("red weak"), "tritan": tr("blue weak")}
                self.note(tr("Screen colour filter: %s") % kinds.get(new, tr("off")), theme.ACCENT)
            elif kind == "dictate":
                self.dictate()
            elif kind == "ruler":
                self.store.set("ruler_on", not self.store.get("ruler_on"))
            elif kind == "suggest":
                self.toggle_suggestions()
            elif kind == "reader":
                self.screen_reader(name)
            elif kind == "read_cursor":
                self.read_from_cursor(name or None)
            elif kind == "explore":
                self.explore(name or "next")
            elif kind == "read_unit":
                self.read_unit(name or "this sentence")
            elif kind == "pick":                # a word suggestion picked by a gesture (keys: 1-5, or the lit one)
                if name == "lit":
                    eng = self.runner.engine if self.runner is not None else None
                    lit = eng.suggest_lit if eng is not None else None
                    if lit is not None:
                        self.pick_suggestion(lit)
                else:
                    self.pick_suggestion(int(name) - 1 if str(name).isdigit() else 0)
            elif kind == "hover":
                self.store.set("read_hover", not self.store.get("read_hover"))
                self.note(tr("Reading what the pointer rests on: %s") % (tr("on") if self.store.get("read_hover")
                                                                    else tr("off")), theme.ACCENT)
            elif kind == "loupe":
                self.toggle_eye_loupe()
            elif kind == "face_check":
                self.face_check()
            elif kind == "mode" and name in dict(MODE_CHOICES) and name != self.store.get("mode"):
                self.store.set("mode", name)
            elif kind == "profile" and name != self.store.get("profile"):
                from ..config import profiles
                if name in profiles():
                    self.switch_profile(name)
        page = self.stack.currentWidget()
        if isinstance(page, TestPage):
            page.live(snap, self.runner.events_log if self.runner else ())
        elif hasattr(page, "live"):
            page.live(snap)
        if isinstance(page, BindingsPage):
            page.show_live(set(snap.live["triggers"]) if snap else set(), self.runner.events_log if self.runner else ())
        if self.wizard is not None:
            if self.runner:                     # (also when the tracker started after the wizard opened)
                self.runner.show_gestures = self.runner.force_hands = True
                if not self.dry_want:
                    self._dry(True)             # output off while testing, also after a page switch
            self.wizard.live(snap)
        self._read_light()
        self._explore_follow()
        if self.display is not None and self.display.routed_at is not None:
            routed, self.display.routed_at = self.display.routed_at, None
            if self.display_explored:           # (a routing key: what the explorer is on is pressed, when it is shown;
                self.explore("activate")        # over a typed line the cursor goes to that letter)
            elif self.display_line is not None:
                self._braille_route_caret(routed)
        now = time.monotonic()
        if self.store.get("braille_caret") and now - self.caret_braille_at >= CARET_BRAILLE_S:
            self.caret_braille_at = now
            self._braille_caret()
        lost = getattr(self, "last_state", "") == "camera lost"     # (no pictures: neither "running" nor "no face")
        if self.runner and snap and not lost:
            self._show_state("running")
        self._away(snap.live if snap and not lost else None)
        self._no_face(snap.live if snap and not lost else None)
        self._break(snap.live if snap and not lost else None)
        view = snap.live.get("pad") if snap else None
        if view is not None or getattr(self, "pad_view", None) is not None:     # an open pad (pads.py) on screen
            if getattr(self, "pad_view", None) is None:
                from .padview import PadOverlay
                self.pad_view = PadOverlay()
                self.pad_view.clicked.connect(self._pad_clicked)
                self.pad_view.moved.connect(self._pad_moved)
            self.pad_view.setup(self.store.get("pad_place"), self.store.get("pad_pos"))
            self.pad_view.show_view(view)

    def _pad_moved(self, x, y):
        """A pad was dragged: from now on pads show there."""
        self.store.set("pad_pos", "%d,%d" % (x, y))
        self.store.set("pad_place", "mine")

    def _pad_clicked(self, cell, k):
        """An option of the open pad clicked with a mouse: done by the engine like a gesture's."""
        engine = self.runner.engine if self.runner is not None else None
        if engine is not None and engine.pad is not None:
            engine.pad_click(cell, k)

    # --- tray and closing -----------------------------------------------------------------------------
    def _reader_toast(self, message, problem):
        """Narrator says notifications of the program in front only, but it reads Windows' own notifications wherever
        the person is (tried: a tray notification behind Notepad was read). Optional (app key reader_toasts): they also
        show on the screen and stay in the notification centre."""
        from .. import screenreader, system
        if not self.store.get("reader_toasts") or getattr(self, "tray_icon", None) is None:
            return
        if system.front_is_ours() or not screenreader.running() or screenreader.reader() != "Narrator":
            return
        self.tray_icon.showMessage("Unhindered", message, QSystemTrayIcon.Warning if problem else
                                   QSystemTrayIcon.Information, 4000)

    def _tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if sys.platform == "win32":
            from . import badge
            badge.ALSO = self._reader_toast
        from .loupeview import LoupeView
        self.tray_icon = QSystemTrayIcon(_icon(), self)
        menu = QMenu()
        TRAY = (("Show", self._show_window), ("Tracking on/off", lambda: self.runner and self.runner.toggle()),
                ("Recenter", lambda: self.runner and self.runner.recenter()),
                ("Stop the eye overlay", self.stop_eye_overlay), ("Quit", self.quit))
        for text, fn in TRAY:
            a = QAction(tr(text), menu)
            a.triggered.connect(fn)
            menu.addAction(a)
            if text == "Stop the eye overlay":
                self.overlay_action = a
        menu.insertSeparator(self.overlay_action)
        self.ruler_action = QAction(tr("Reading ruler"), menu, checkable=True)     # (switched without the window)
        self.ruler_action.triggered.connect(lambda on: self.store.set("ruler_on", bool(on)))
        self.loupe_action = QAction(tr("Loupe that follows your eyes"), menu, checkable=True)
        self.loupe_action.triggered.connect(lambda _: self.toggle_eye_loupe())
        self.suggest_action = QAction(tr("Word suggestions"), menu, checkable=True)
        self.suggest_action.triggered.connect(lambda on: self.store.set("predict_anywhere", bool(on)))
        menu.insertAction(self.overlay_action, self.suggest_action)
        menu.insertAction(self.overlay_action, self.ruler_action)
        menu.insertAction(self.overlay_action, self.loupe_action)

        def showing():                          # (the stop item only while the eye overlay is on; ticks as they are)
            self.overlay_action.setVisible(self.eye_overlay_on())
            self.ruler_action.setChecked(bool(self.store.get("ruler_on")))
            self.suggest_action.setChecked(bool(self.store.get("predict_anywhere")))
            self.loupe_action.setChecked(self.eye_overlay_on() and isinstance(self.rec_window.lens, LoupeView))
            self.loupe_action.setVisible(bool(self.store.get("experimental")) or self.loupe_action.isChecked())
        menu.aboutToShow.connect(showing)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(lambda reason: self._show_window() if reason == QSystemTrayIcon.Trigger else None)
        self.tray_icon.show()


    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if not self.quitting and self.store.get("tray") and hasattr(self, "tray_icon"):
            e.ignore()                          # to the panel (also with tracking stopped: Quit quits)
            self.hide()
            if not self.told_tray:
                self.told_tray = True
                self.tray_icon.showMessage(tr("Unhindered"), tr("Still running here. Click the icon to open it, "
                                           "Quit in its menu or in the window."), QSystemTrayIcon.Information, 4000)
            return
        self.quit()
        e.accept()

    def start_fresh(self, backup=None):
        """Factory reset (backup None) or putting a backup back (backups.py): the settings folder is changed only
        after the tracker stopped, nothing is saved on the way out (that would write the old settings back), and the
        app starts again (it waits for this one to end). -> the folder the current settings went to."""
        from .. import backups
        self.stop()
        for r in self.stopping:
            r.wait(10000)
        self.store._timer.stop()
        self.store.save = lambda: None          # (quit saves; the old settings must not come back)
        saved = backups.reset() if backup is None else backups.restore(backup)
        print("unhindered: %s; the settings before are in %s" % (
            "factory reset" if backup is None else "backup put back", saved), flush=True)
        self.restart()
        return saved

    def restart(self):
        """Start the app again and quit this one (the new one waits until this process has ended)."""
        import subprocess
        env = dict(os.environ, UNHINDERED_AFTER=str(os.getpid()))
        subprocess.Popen(self_command(), cwd=str(self.here), env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.quit()

    def _auto_start(self):
        from . import widgets
        widgets.AUTO_START_S = max(0.0, float(self.store.get("auto_start_s")))

    def quit(self):
        self.quitting = True
        if _ON_CLIPBOARD:                       # Qt lets go of the clipboard object we made before Python does
            cb = QApplication.clipboard()
            cb.setText(cb.text())               # (its text stays on the clipboard)
            _ON_CLIPBOARD.clear()
        self.store.save()
        self._save_my_words()
        from .. import cleanmic
        if cleanmic.CLEAN.running:
            cleanmic.CLEAN.stop()
        if getattr(self, "ruler", None) is not None:
            self.ruler.close()
        if getattr(self, "cursor_watch", None) is not None:
            self.cursor_watch.stop()
        if getattr(self, "read_light", None) is not None:
            self.read_light.close()
        if getattr(self, "echo", None) is not None:
            self.echo.stop()
        if getattr(self, "predict_watch", None) is not None:
            self.predict_watch.stop()
        if getattr(self, "key_typing", None) is not None:
            self.key_typing.stop()
        if getattr(self, "front_watch", None):
            self.front_watch.stop()
        if getattr(self, "focus_reader", None) is not None:
            self.focus_reader.stop()
        if getattr(self, "progress_watch", None) is not None:
            self.progress_watch.stop()
        if getattr(self, "display", None) is not None:
            self.display.close()
        if getattr(self, "suggest_strip", None) is not None:
            self.suggest_strip.close()
        if self.trigger_block is not None:
            self.trigger_block.close()
        if self.store.get("colour_filter") != "off":   # the screen as it was without the app (on again at its start)
            from .. import colourfilter
            colourfilter.apply("off")
        if self.voice is not None:
            self.voice.stop()
        self.stop()
        for r in self.stopping:
            r.wait(10000)
        if self.proc:
            self.proc.kill()
        for d in QApplication.topLevelWidgets():   # (open dialogs closed first: an open window-modal one can cancel
            if d is not self and isinstance(d, QDialog) and d.isVisible():     # quitting, seen on macOS, where it
                d.reject()                      # is a sheet: the camera's message kept the app running after Quit)
        QApplication.quit()


LOG = cache_dir() / "unhindered.log"


class _Tee:
    """Print to the terminal (if any) and to the log file: errors stay readable after a menu start."""

    def __init__(self, stream, log):
        self.stream, self.log = stream, log

    def write(self, text):
        for s in (self.stream, self.log):
            try:
                s.write(text)
                s.flush()
            except (OSError, ValueError, AttributeError):
                pass

    def flush(self):
        pass

    def isatty(self):
        return False

    def fileno(self):
        return self.log.fileno()

    @property
    def encoding(self):
        return "utf-8"


def _log_to_file():
    """The log of this run; the previous run's is kept as .log.1 (to report a crash after restarting).
    Without a terminal (menu start) also the native output (MediaPipe, Qt, crashes) goes to it."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if LOG.exists():
        LOG.replace(LOG.with_name(LOG.name + ".1"))
    log = open(LOG, "w", buffering=1)
    if not sys.__stderr__ or not sys.__stderr__.isatty():
        os.dup2(log.fileno(), 2)
        os.dup2(log.fileno(), 1)
        sys.stdout = sys.stderr = log
        log.write("unhindered app started %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        return
    log.write("unhindered app started %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    sys.stdout, sys.stderr = _Tee(sys.__stdout__, log), _Tee(sys.__stderr__, log)


def _excepthook(window):
    """Unexpected errors in the window code: logged, and shown once (the app keeps running)."""
    shown = []

    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        sys.stderr.write(text)
        if not shown:
            shown.append(1)
            QMessageBox.critical(window, tr("Unhindered: error"), tr("Something went wrong (details are also in %s):\n\n%s")
                                 % (LOG, text[-1500:]))
    return hook


LOCKERS = (["cinnamon-screensaver-command", "--lock"], ["xdg-screensaver", "lock"], ["loginctl", "lock-session"])
LOCK_BY_DESKTOP = {"cinnamon": "cinnamon-screensaver-command"}  # else xdg-screensaver first: it knows MATE, Xfce, GNOME,
# KDE ... (on MATE, Cinnamon's command is installed too, but starts a second, foreign screensaver; loginctl locks
# nothing there: measured on Linux Mint 22.3)


def lockers(desktop):
    """The lock commands to try, the running desktop's own first."""
    own = LOCK_BY_DESKTOP.get(desktop)
    first = [c for c in LOCKERS if c[0] == own]
    rest = [c for c in LOCKERS if c[0] != own and not (c[0] == "cinnamon-screensaver-command" and desktop)]
    return first + rest


def lock_screen():
    """The desktop's own screen lock (the first that exists; other systems: platforms/)."""
    from ..system import backend
    if backend() is not None:
        return backend().lock_screen()
    import shutil
    import subprocess
    from ..system import desktop
    for cmd in lockers(desktop()):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return cmd[0]
    print("unhindered: no screen locker found", flush=True)
    return None


SOCKET = "unhindered-app-%d" % user_id()     # a Unix socket (local only), one app per user


def _already_running(message=b"show"):
    """Another app is running: ask it to show its window (or to quit). True if it answered."""
    from PySide6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(SOCKET)
    if not s.waitForConnected(500):
        return False
    s.write(message + b"\n")
    s.waitForBytesWritten(500)
    s.disconnectFromServer()
    return True


def _listen(window):
    """Later starts (menu click while in the tray) show this window instead of a second app."""
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(SOCKET)           # a stale socket of a crashed app
    server = QLocalServer(window)
    def got():
        conn = server.nextPendingConnection()
        conn.waitForReadyRead(300)
        msg = bytes(conn.readAll()).strip()
        conn.disconnectFromServer()
        conn.deleteLater()
        window.quit() if msg == b"quit" else window._show_window()
    server.newConnection.connect(got)
    server.listen(SOCKET)
    return server


ICONS = Path(__file__).resolve().parents[1] / "icons"     # the logo (unhindered.tech): five dots on yellow
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def _logo(size):
    """The logo as a picture beside the name (decoration: screen readers get the name from the words next to it)."""
    logo = QLabel()
    logo.setPixmap(_icon().pixmap(size, size))
    logo.setFixedSize(size, size)
    logo.setAccessibleName("")
    return logo


def _icon():
    """The Unhindered logo, in every size it is drawn at (window, panel, task bar)."""
    icon = QIcon()
    for n in ICON_SIZES:
        icon.addFile(str(ICONS / ("unhindered-%d.png" % n)))
    return icon


def _wait_for_previous(limit_s=20):
    """Started again by the app itself (restart): wait until the previous one has ended (UNHINDERED_AFTER = its
    process id), so this one does not just show the old window."""
    pid = os.environ.pop("UNHINDERED_AFTER", "")
    if not pid.isdigit():
        return
    from ..system import process_alive
    end = time.monotonic() + limit_s
    while time.monotonic() < end and process_alive(int(pid)):
        time.sleep(0.1)


def x11_on_wayland(env=None):
    """On Wayland the app runs through Xwayland (Qt's X11 platform) when the person did not pick one: there its
    overlays (reading ruler, messages, word suggestions, the highlighted sentence) go where they should and stay on
    top, which a Wayland window cannot ask for. Seen on Ubuntu 24.04's GNOME. -> whether it was chosen."""
    from ..system import wayland
    env = os.environ if env is None else env
    if wayland(env) and env.get("DISPLAY") and not env.get("QT_QPA_PLATFORM"):
        env["QT_QPA_PLATFORM"] = "xcb"
        return True
    return False


def run(args, here):
    _wait_for_previous()
    xwayland = x11_on_wayland()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if _already_running():                      # before the log: that belongs to the running app
        extra = [a for a in sys.argv[1:] if a not in ("--settings",)]
        print("unhindered: the app is already running; showed its window" + (
            " (options %s not used: quit it first)" % " ".join(extra) if extra else ""))
        return
    _log_to_file()
    if xwayland:
        print("unhindered: Wayland desktop: the app runs through Xwayland (its overlays can be placed there)",
              flush=True)
    app.setApplicationName("Unhindered")
    app.setDesktopFileName("unhindered")
    app.setQuitOnLastWindowClosed(False)
    from .. import i18n
    from ..config import load_config
    cfg = load_config()
    theme.apply(app, cfg["text_scale"], cfg["text_spacing"], cfg["palette"], cfg["look"], cfg["typeface"])
    i18n.load(cfg.get("language", "auto"))   # before any window: texts are translated when built
    from PySide6.QtCore import QLocale        # the app's language for Qt too: screen readers read it with the right
    QLocale.setDefault(QLocale(i18n.current()))     # voice, and numbers look as in that language
    splash = None if getattr(args, "tray", False) else _starting()
    w = Window(args, here)
    w.server = _listen(w)
    sys.excepthook = _excepthook(w)
    signal.signal(signal.SIGTERM, lambda *a: w.quit())     # unhindered --stop / another start
    signal.signal(signal.SIGINT, lambda *a: w.quit())
    if getattr(args, "tray", False) and hasattr(w, "tray_icon"):
        w.told_tray = True                      # started at login: just the icon
    else:
        w.show()
    if splash is not None:
        splash.close()
    app.exec()


def _starting():
    """A small window saying the app is starting, while the window and its pages are made (a few seconds on an older
    computer, before anything else could show). It takes no keyboard focus and no clicks."""
    from PySide6.QtCore import QEventLoop
    splash = QFrame(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    splash.setAttribute(Qt.WA_ShowWithoutActivating)
    splash.setObjectName("header")
    lay = QVBoxLayout(splash)
    lay.setContentsMargins(28, 22, 28, 22)
    title = QLabel(tr("Unhindered"))
    title.setObjectName("title")
    words = QLabel(tr("Starting…"))
    words.setObjectName("faint")
    top = QHBoxLayout()
    top.setSpacing(12)
    top.addWidget(_logo(40))
    top.addWidget(title)
    top.addStretch(1)
    lay.addLayout(top)
    lay.addWidget(words)
    splash.setAccessibleName(tr("Unhindered is starting"))
    splash.setWindowTitle(tr("Unhindered is starting"))
    splash.adjustSize()
    screen = QApplication.primaryScreen()
    if screen is not None:                      # (the middle of the screen)
        splash.move(screen.availableGeometry().center() - splash.rect().center())
    splash.show()
    QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
    return splash
