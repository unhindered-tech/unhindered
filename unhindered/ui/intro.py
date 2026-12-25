"""The introduction (onboarding): a few short pages shown once at the first start, and again from the General page.
They explain the idea behind the app: input (anything a sensor notices) and output (what it then does) are separate,
bindings connect the two, the modes say what the head does with the pointer, and nobody needs every part. The last
page can start the calibration (other pages would open behind the tour, so they only say where to find things). Words only, read by screen readers as they change (the page's title and text are
one label each)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ..i18n import tr


def announce(widget, words):
    """Said by a screen reader (Qt 6.8+; nothing when none listens)."""
    try:
        from .badge import announce as say
        say(widget, words)
    except (ImportError, RuntimeError):
        pass

# (the page a button opens or None, title, text, that button's words)
PAGES = (
    (None, "Welcome to Unhindered",
     "Unhindered lets you use your computer and play games with your head, your face, your hands, sounds or a "
     "switch: whatever works for you. Everything stays on this computer: the camera picture and the microphone are "
     "never saved or sent.\n\nThis short tour explains how the app is built up. It takes a minute; you can open it "
     "again on the General page.", ""),
    (None, "Input and output",
     "Unhindered is built from two separate halves.\n\nInput is anything a sensor notices: the camera sees your head "
     "turning, your eyebrows going up, a kiss, a hand; the microphone hears a sound or a word; a key, pedal or switch "
     "is pressed. In the menu: Input.\n\nOutput is what then happens: the pointer moves, a click, a key press, a "
     "game controller button, text read aloud, a reading ruler. In the menu: Output.\n\nBecause they are separate, "
     "any input can do any output.", ""),
    (None, "Bindings connect them",
     "A binding says: when this input happens, do that. For example: raise your eyebrows twice = right click; say "
     "\"pizza\" = open the keyboard pad; open your mouth = left click.\n\nYou find all of them on the Bindings page, "
     "right under Live at the top of the menu: they belong to neither side, they join the two. "
     "Add one with \"Add a binding\": pick the gesture, sound or key (or press Record and just do it), then what it "
     "should do. A binding can be switched off without removing it.", ""),
    (None, "Modes: what your head does",
     "The mode says what turning your head does with the pointer. Gestures only is advised to start with: nothing "
     "takes over your mouse until you choose another. Pick the mode to start in below:\n\n• Gestures only: the head does not move the pointer; only your bindings act "
     "(a click, a key, a pad).\n• Desktop: the pointer goes where your head points, like a laser pointer: look at "
     "the left edge and it is there.\n• Mouse-like: your head is the mouse. A small, slow turn moves the pointer a "
     "little from where it is now; a quick turn moves it far. It does not jump to where you look.\n• Games: looking "
     "away from the middle keeps the game's camera turning, faster the further you look; look straight ahead to "
     "stop.\n\nChange the mode in Output > Mouse, or with a binding (for example a sound that switches to Games).",
     ""),
    (None, "You don't need everything",
     "Unhindered can do a lot, and most people use only a few parts of it. Start small: calibrate your head, try "
     "one or two bindings, and add more when you want them.\n\nOn the Features page you can switch off whole parts "
     "(hands, sounds, minigames …): they leave the menu and stop running. Parts marked \"Experimental\" are hidden "
     "until you switch them on (General page).", ""),
    (None, "This computer",
     "Unhindered can check what this computer runs well: it measures the face tracker, hand gestures, reading aloud, "
     "dictation and reading text from the screen here, on this computer (no camera or microphone is used). On an "
     "older computer some parts run better with a lighter setting, or not at all; the magnifier, the reading ruler "
     "and keyboards by keys or switches always work. The check takes about half a minute; \"Use this advice\" "
     "sets it all. You can check again on the General page.", ""),
    (None, "Your voice and reading",
     "Pick the voice that reads to you in each language: press Listen to hear it. Below that: how text in pictures "
     "and games on the screen is read. Both can be changed later on the Reading & writing page.", ""),
    ("Calibrate", "First step: calibrate",
     "Calibrating tells Unhindered how far you can turn and nod comfortably, so that range covers the whole screen. "
     "It takes about a minute: look at the marks and hold still; each step goes on by itself.\n\nTracking switches "
     "on and off with the End key: a binding too, so you can switch it off or change it.", "Calibrate now"),
)


CHOICES = "Your voice and reading"             # the page with the choices below its text
MODES_PAGE = "Modes: what your head does"       # the page with the starting mode below its text
ADVISED = "gestures"                            # the mode advised to start in (the head moves nothing by itself)


class ModeChoice(QWidget):
    """The mode to start in (the profile key "mode"), Gestures only marked as advised."""

    def __init__(self, store):
        super().__init__()
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        from .bindingspage import MODE_NAMES
        self.store = store
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for mode in (ADVISED, "screen", "direct", "joystick"):
            words = tr(MODE_NAMES[mode]) + ("  " + tr("(advised)") if mode == ADVISED else "")
            b = QRadioButton(words)
            b.setChecked(store.get("mode") == mode)
            b.toggled.connect(lambda on, m=mode: on and self.store.set("mode", m))
            self.group.addButton(b)
            self.buttons[mode] = b
            lay.addWidget(b)
COMPUTER = "This computer"                      # the page with the computer check below its text


class Choices(QWidget):
    """The first-start choices: a voice per language (with a sample to hear) and the OCR engine. The same settings as
    on the Reading & writing page (read_voice_<lang>, ocr_engine)."""

    def __init__(self, store, say=None):
        super().__init__()
        from .. import ocr, speech
        from .choices import LANGUAGE_NAMES
        from .readingpage import OCR_ENGINES
        self.store, self.say = store, say
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        have = speech.installed()
        row = 0
        for lang, name in LANGUAGE_NAMES:
            voices = [v for v in speech.VOICES[lang] if v in have]
            if not voices:
                continue
            box = QComboBox()
            for v in voices:
                box.addItem(speech.VOICE_NAMES[v], v)
            now = speech.current_name(store.get("read_voice_" + lang)) or voices[0]
            box.setCurrentIndex(max(box.findData(now), 0))
            box.currentIndexChanged.connect(lambda _, b=box, k="read_voice_" + lang: store.set(k, b.currentData()))
            words = QLabel(tr(name))
            words.setBuddy(box)
            box.setAccessibleName(tr(name))
            listen = QPushButton(tr("Listen"))
            listen.setAccessibleName(tr("Listen: %s") % tr(name))
            listen.clicked.connect(lambda _=False, b=box, lg=lang: self._listen(lg, b.currentData()))
            grid.addWidget(words, row, 0)
            grid.addWidget(box, row, 1)
            grid.addWidget(listen, row, 2)
            row += 1
        engines = [(e, n) for e, n in OCR_ENGINES if ocr.installed(e)]
        if len(engines) > 1:
            box = QComboBox()
            for e, n in engines:
                box.addItem(tr(n), e)
            box.setCurrentIndex(max(box.findData(ocr.engine_for(store.get("ocr_engine"))), 0))
            box.currentIndexChanged.connect(lambda _, b=box: store.set("ocr_engine", b.currentData()))
            words = QLabel(tr("Text on the screen"))
            words.setBuddy(box)
            box.setAccessibleName(tr("Text on the screen"))
            grid.addWidget(words, row, 0)
            grid.addWidget(box, row, 1, 1, 2)
            note = QLabel(tr("PaddleOCR reads text over pictures, in games and in columns much better, and is quicker "
                             "on a whole screen; Tesseract keeps a few more accents and special signs"))
            note.setObjectName("faint")
            note.setWordWrap(True)
            grid.addWidget(note, row + 1, 0, 1, 3)
        grid.setColumnStretch(1, 1)

    def _listen(self, lang, voice):
        from .. import speech
        if self.say is not None:
            self.say(speech.SAMPLES[lang], lang=lang, voice=voice)


class Intro(QDialog):
    """The tour: Back / Next, a button to the page a step talks about, and "Show this at the start" (app key
    intro_done)."""
    go = Signal(str)                            # a page to open ("Calibrate": start the calibration)

    def __init__(self, parent, store):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("Introduction"))
        self.setMinimumSize(620, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(14)
        self.step = QLabel()
        self.step.setObjectName("faint")
        self.title = QLabel()
        self.title.setObjectName("title")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.text.setTextInteractionFlags(Qt.TextSelectableByKeyboard | Qt.TextSelectableByMouse)
        self.text.setFocusPolicy(Qt.StrongFocus)    # (a screen reader user can go back to the text)
        lay.addWidget(self.step)
        lay.addWidget(self.title)
        lay.addWidget(self.text, 1)
        self.choices = Choices(store, getattr(parent, "read_aloud", None))
        lay.addWidget(self.choices)
        self.modes = ModeChoice(store)
        lay.addWidget(self.modes)
        from .computercheck import ComputerCheck
        self.check = ComputerCheck(store)
        lay.addWidget(self.check)
        self.lay = lay
        self.gap = lay.count()
        lay.addStretch(0)                       # (on the choices page the choices come right under the text)
        self.go_to = QPushButton()
        self.go_to.clicked.connect(self._open)
        row = QHBoxLayout()
        row.addWidget(self.go_to)
        row.addStretch(1)
        lay.addLayout(row)
        self.again = QCheckBox(tr("Show this introduction at the next start"))
        self.again.setChecked(False)
        lay.addWidget(self.again)
        nav = QHBoxLayout()
        self.back = QPushButton(tr("Back"))
        self.back.clicked.connect(lambda: self.show_page(self.i - 1))
        self.next = QPushButton(tr("Next"))
        self.next.setObjectName("primary")
        self.next.setDefault(True)
        self.next.clicked.connect(self._next)
        nav.addWidget(self.back)
        nav.addStretch(1)
        nav.addWidget(self.next)
        lay.addLayout(nav)
        self.finished.connect(lambda _: self.store.set("intro_done", not self.again.isChecked()))
        self.i = 0
        self.show_page(0)

    def show_page(self, i):
        self.i = max(0, min(i, len(PAGES) - 1))
        page, title, text, words = PAGES[self.i]
        self.step.setText(tr("Step %d of %d") % (self.i + 1, len(PAGES)))
        self.title.setText(tr(title))
        self.text.setText(tr(text))
        self.go_to.setText(tr(words) if words else "")
        self.go_to.setVisible(bool(page))
        self.choices.setVisible(title == CHOICES)
        self.modes.setVisible(title == MODES_PAGE)
        self.check.setVisible(title == COMPUTER)
        below = title in (CHOICES, COMPUTER, MODES_PAGE)
        self.lay.setStretchFactor(self.text, 0 if below else 1)
        self.lay.setStretch(self.gap, 1 if below else 0)
        self.back.setEnabled(self.i > 0)
        self.next.setText(tr("Done") if self.i == len(PAGES) - 1 else tr("Next"))
        announce(self, "%s. %s" % (tr(title), tr(text)))

    def _next(self):
        if self.i == len(PAGES) - 1:
            self.accept()
        else:
            self.show_page(self.i + 1)

    def _open(self):
        page = PAGES[self.i][0]
        if page:
            self.go.emit(page)
            if page == "Calibrate":
                self.accept()
