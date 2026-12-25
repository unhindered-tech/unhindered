"""The whole app with fakes, page by page: started by tests.run_all (check_app_pages) in its own process.

The real window, tray, runner thread and engine run; the camera is replaced by a scripted face (head moving,
a kiss now and then), the virtual mouse and screen by fakes, the on/off key by a fake (no X server is used:
Qt runs offscreen), and every file goes to the temporary folders run_all set up. Each page is opened in turn
and gets live values for PAGE_S; then the editing pages are used (act). Prints "PAGES <n>" and "FRAMES <n>" at the end; any exception in the window
or the tracker thread lands in the log (checked by the caller).
"""
import json
import math
import os
import sys
import time
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PAGE_S = 0.8
START_S = 3.0

from unhindered import hotkey, outputs, system  # noqa: E402
import unhindered.tracker as htr  # noqa: E402

TMP = Path(os.environ["XDG_CACHE_HOME"]).parent
system.runtime_dir = lambda: TMP                # own pid/state files: never a running app's
from unhindered import caret  # noqa: E402
CARETS = []


class FakeCaret(caret.CaretWatcher):
    """Never the desktop's accessibility interface (the real one would switch it on in the person's session)."""
    def start(self):
        CARETS.append(self)
        self.on = True
        return True

    def stop(self):
        self.on = False

    def range_boxes(self, start, end):          # (its sentences on the screen: one box per sentence here)
        return [(100 + start * 7, 200, (end - start) * 7, 18)]

    def text_at_caret(self):                    # (a made-up text field: the cursor in its second sentence)
        text = "First sentence. Second one here, with more. Third."
        return text, text.index("one")


caret.CaretWatcher = FakeCaret


class FakeEcho(FakeCaret):
    """Never the desktop's accessibility interface (typing echo, word prediction)."""
    from PySide6.QtCore import Signal as _Signal
    word = _Signal(str)
    letter = _Signal(str)
    typing = _Signal(str, int)
    reports = _Signal(object)

    def start(self):
        self.focus = (":1.9", "/a/field")      # (a text field in some program)
        return FakeCaret.start(self)

    def pid_of(self, service):                  # (the program behind it)
        return 777

    TEXT = "Ik fie vandaach"                    # (the text before the cursor in that program)

    def _text(self, start, end):
        return FakeEcho.TEXT

    def extents(self, service, path, offset):  # (the text cursor somewhere on the screen)
        return (300 + offset * 8, 400, 8, 18)


caret.TypingEcho = FakeEcho


from unhindered import keytyping  # noqa: E402


class FakeKeyTyping(keytyping.KeyTyping):
    """Never the real keyboard: the step emits what 'was typed'."""
    FRONT = (0, "")                             # (the program with the keyboard: unknown)

    def start(self):
        return True

    def front(self):
        return FakeKeyTyping.FRONT

    def stop(self):
        pass


keytyping.KeyTyping = FakeKeyTyping

from unhindered import brailledisplay  # noqa: E402
DISPLAYS = []


class FakeDisplay(brailledisplay.Display):
    """Never the person's own BRLTTY (the checks switch every setting on and off)."""
    def open(self):
        DISPLAYS.append(self)
        self.width, self.shown = 40, []
        return True

    def show(self, cells, at=None):
        self.shown.append(cells)

    def close(self):
        self.closed = True


brailledisplay.Display = FakeDisplay

from unhindered import progressread  # noqa: E402


class FakeProgress(FakeCaret):
    """Never the desktop's accessibility interface (progress bars said)."""
    from PySide6.QtCore import Signal as _Signal
    said = _Signal(int)

    def __init__(self, step=10, **kw):
        super().__init__()
        self.steps = progressread.Steps(step)


progressread.ProgressWatcher = FakeProgress
from unhindered.ui import focusreader  # noqa: E402
focusreader._AtspiFocus = lambda reader: FakeCaret()     # (saying the focus: never the desktop's interface)
focusreader.FocusReader._poll_windows = lambda self: None  # (nor, on Windows, the other programs' focus)

FRAMES = [0]
NAMES = ("_neutral browDownLeft browDownRight browInnerUp browOuterUpLeft browOuterUpRight cheekPuff cheekSquintLeft "
         "cheekSquintRight eyeBlinkLeft eyeBlinkRight eyeLookDownLeft eyeLookDownRight eyeLookInLeft eyeLookInRight "
         "eyeLookOutLeft eyeLookOutRight eyeLookUpLeft eyeLookUpRight eyeSquintLeft eyeSquintRight eyeWideLeft "
         "eyeWideRight jawForward jawLeft jawOpen jawRight mouthClose mouthDimpleLeft mouthDimpleRight mouthFrownLeft "
         "mouthFrownRight mouthFunnel mouthLeft mouthLowerDownLeft mouthLowerDownRight mouthPressLeft mouthPressRight "
         "mouthPucker mouthRight mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper mouthSmileLeft "
         "mouthSmileRight mouthStretchLeft mouthStretchRight mouthUpperUpLeft mouthUpperUpRight noseSneerLeft "
         "noseSneerRight").split()             # MediaPipe's 52 face blendshapes


SHOTS = os.environ.get("HELP_SHOTS")            # a folder: only a picture of every page, for the help pages
FACE = []                                       # (help pictures: the portrait and its real face points, made once)


def _portrait():
    """The public-domain portrait the computer check uses, with its face points from the real face model (run
    here, inside the app's network lock, once the tracker thread asks for it)."""
    if not FACE:
        from unhindered import benchmark
        frame = benchmark._frame()
        t = REAL_TRACKER(ROOT / "models" / "face_landmarker.task", capture=False)
        t.process(frame)
        FACE.append((frame, t.landmarks, t.blendshapes))
        t.close()
    return FACE[0]


class FakeTracker:
    """A face that turns slowly and kisses every few seconds."""
    eye_v = None
    matrix = np.eye(4)
    tag = None                                      # a picture with a printed marker (a new frame each read)

    def __init__(self, *a, **k):
        FakeTracker.last = self                     # (the camera now: its frame is what a plain webcam passes on)
        self.frame = np.zeros((480, 640, 3), np.uint8)
        self.landmarks = [types.SimpleNamespace(x=0.5, y=0.5, z=0.0)] * 478

    def read(self):
        time.sleep(1 / 30)
        FRAMES[0] += 1
        t = FRAMES[0] / 30
        kiss = 0.9 if t % 4 > 3 else 0.0
        if FakeTracker.tag is not None:
            self.frame = FakeTracker.tag.copy()
        if SHOTS:                               # (help pictures: a real face, still, relaxed)
            self.frame, self.landmarks, self.blendshapes = _portrait()
            self.mouth = 0.0
            return htr.Pose(3.0, 1.5, 0.0, 0.0, 0.0, 50.0)
        self.mouth = 0.0
        self.blendshapes = [types.SimpleNamespace(category_name=n, score=kiss if n == "mouthPucker" else 0.0)
                            for n in NAMES]
        return htr.Pose(8 * math.sin(t / 2), 4 * math.sin(t / 3), 0.0, 0.0, 0.0, 50.0)

    lost, reopen_fails, reopened = False, 0, 0   # (a camera that is unplugged and comes back)
    open_args = (0, 640, 480, 30, False)

    def camera_lost(self):
        return FakeTracker.lost

    def reopen(self, camera=None):
        if FakeTracker.reopen_fails > 0 and camera is None:
            FakeTracker.reopen_fails -= 1
            raise RuntimeError("camera 0 could not be opened")
        if camera is not None:
            FakeTracker.open_args = (camera,) + FakeTracker.open_args[1:]
        FakeTracker.lost = False
        FakeTracker.reopened += 1

    def close(self):
        pass


class FakeMouse:
    """Takes the place of the virtual mouse/keyboard; Ctrl+C acts like a program copying its selected text."""
    held = set()
    selected = "Selected text in another program."      # what the program has selected ("": nothing)

    def __init__(self, *a): pass
    def move(self, *a): pass

    def button(self, down, code=0x110):
        (FakeMouse.held.add if down else FakeMouse.held.discard)(code)
        if down and code == 46 and 29 in FakeMouse.held and FakeMouse.selected:    # ctrl+c (nothing selected: no copy)
            app.clipboard().setText(FakeMouse.selected)
        if down and code == 47 and 29 in FakeMouse.held:        # ctrl+v
            pasted.append(app.clipboard().text())
    def wheel(self, *a): pass
    def close(self): pass


class FakeScreen:
    w, h = 1920, 1080
    def pointer(self): return (960, 540)
    def warp(self, *a): pass


class FakeHotkey:
    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return lambda *a, **k: None
    def keys_down(self, codes, drain=True): return set()       # (no key is ever down)


REAL_TRACKER = htr.Tracker
htr.Tracker = FakeTracker
from unhindered import speech  # noqa: E402
said = []                                       # (text, voice) of each read-aloud request: nothing is played
pasted = []                                     # what Ctrl+V pasted into "the other program"
speech.Speaker.say = lambda self, text, voice=None, speed=None, calm=False, parts=None: said.append(
    (" ".join(p[0] for p in parts) if parts else text, (parts[0][1] if parts else voice) or ""))
outputs.VirtualMouse, outputs.Screen = FakeMouse, FakeScreen
hotkey.Hotkey = FakeHotkey
from unhindered import gamepad  # noqa: E402


class FakeGamepad:
    """Never a real virtual game controller (the churn step tries every setting, also the head on a stick)."""
    def __init__(self, *a, **k):
        self.held = set()
    def set(self, part, down): (self.held.add if down else self.held.discard)(part)
    def stick(self, *a): pass
    def release(self): self.held.clear()
    def close(self): pass


gamepad.VirtualGamepad = FakeGamepad
from unhindered import launch  # noqa: E402
launch._outside = lambda argv: None              # never a real program started (the churn tries every action)
if sys.platform == "win32":
    from unhindered.platforms import winshell
    winshell.start_app = winshell.run = lambda what: None

from unhindered import colourfilter, voice  # noqa: E402


class FakeStream:
    def stop(self): pass
    def close(self): pass


voice.open_microphone = lambda *a, **k: FakeStream()     # never the real microphone (the voice switch is flipped)
from unhindered import miclevels, screenreader  # noqa: E402
screenreader.start = screenreader.stop = lambda: "not in a check"     # (never a real screen reader)


class NoMeter:
    """In place of a microphone's level in the microphone dialog: nothing is opened."""
    level, error = None, None
    def __init__(self, *a): pass
    def hears(self): return False
    def close(self): pass


miclevels.Meter = NoMeter
from unhindered import virtualcam  # noqa: E402
virtualcam.find_device = lambda *a: None                 # never a real virtual camera (one step fakes one)
colourfilter.apply = lambda *a, **k: None                # never the real screen colours (Windows: its own filters)

import unhindered.ui.app as ua  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QInputDialog, QLabel, QMessageBox, QPushButton  # noqa: E402

ua._listen = lambda w: None                     # no single-instance socket (a running app keeps its own)
ua.Window._away = lambda self, live: None       # never the screen lock, whatever the away settings become
ua._already_running = lambda *a: False
system.front_full_screen = lambda *a: False     # (the trigger block never asks the real desktop what is in front)
from unhindered.ui import widgets  # noqa: E402
widgets.ask_box = lambda parent, question: (False, False)               # (removals: "No")
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)     # no modal questions (wizard offer ...)
QMessageBox.warning = QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)


def _error_box(parent, title, text, *a, **k):
    """An error box (the app's own error dialog) would wait for a click forever offscreen: fail at once instead."""
    sys.stderr.write("ERROR BOX: %s\n%s\n" % (title, text))
    sys.stderr.flush()
    os._exit(3)


QMessageBox.critical = staticmethod(_error_box)
app = QApplication([])


def click(page, text):
    """Press the button with this (English) text on a page, as a person would."""
    b = next((b for b in page.findChildren(QPushButton) if b.text() == text), None)
    assert b is not None, "no button %r" % text
    b.click()


def answer(text):
    """The next text dialog gets this answer."""
    QInputDialog.getText = staticmethod(lambda *a, **k: (text, True))


def settle(seconds):
    """Let the window's timers run for this long."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        app.processEvents()
        time.sleep(0.01)


def add_here(w, page, action, trigger=None, change=None):
    """Press the page's "Add a binding" button that is about this action, do the gesture (trigger) and press Add; change:
    more to set in the window first. -> the binding made."""
    from PySide6.QtWidgets import QDialog
    from unhindered.bindings import action_name
    from unhindered.ui import bindingedit
    b = next(b for b in page.findChildren(QPushButton)
             if b.text() == "Add a binding" and b.accessibleName().endswith(": " + action_name(action)))
    real = bindingedit.BindingEditor.exec

    def fill(d):
        d._timer.stop()                         # (Record was started: not needed here)
        if trigger:
            name, n = (trigger.rsplit("_x", 1) + [1])[:2]
            d.gesture.setCurrentIndex(d.gesture.findData(name))
            d.count.setValue(int(n))
        if change:
            change(d)
        assert d.ok.isEnabled()
        return QDialog.Accepted
    bindingedit.BindingEditor.exec = fill
    try:
        b.click()
    finally:
        bindingedit.BindingEditor.exec = real
    app.processEvents()
    return w.store.get("bindings")[-1]


def act(w):
    """Use the editing pages: each step prints ACT <name> ok, or FAIL with what went wrong."""
    from unhindered import config, pads, touchpads
    s = w.store

    def tp_names():
        return {t["name"] for t in touchpads.extra(s.cfg)}
    steps = []

    def step(name):
        steps.append(name)
        return lambda fn: steps.__setitem__(-1, (name, fn))

    @step("introduction at the first start: input and output, bindings, modes; its buttons open those pages")
    def _():
        until = time.monotonic() + 5
        while getattr(w, "intro", None) is None and time.monotonic() < until:    # (offered 1.5 s after the start)
            app.processEvents()
        if getattr(w, "intro", None) is None:    # (started with --tray: not offered; the General page's button)
            click(w.page("General"), "Show the introduction")
        intro = w.intro
        assert intro is not None and intro.isVisible() and not s.get("intro_done")
        from unhindered.ui.choices import LANGUAGE_NAMES
        from unhindered.ui.intro import CHOICES, COMPUTER, MODES_PAGE, PAGES
        seen = []
        for k in range(len(PAGES)):
            seen.append(intro.title.text())
            assert intro.choices.isVisible() == (PAGES[k][1] == CHOICES)
            assert intro.check.isVisible() == (PAGES[k][1] == COMPUTER)
            assert intro.modes.isVisible() == (PAGES[k][1] == MODES_PAGE)
            if PAGES[k][1] == MODES_PAGE:      # the mode to start in: Gestures only advised and picked at first
                assert s.get("mode") == "gestures" and intro.modes.buttons["gestures"].isChecked()
                assert "(advised)" in intro.modes.buttons["gestures"].text()
                intro.modes.buttons["screen"].click()
                assert s.get("mode") == "screen"
                intro.modes.buttons["gestures"].click()
                assert s.get("mode") == "gestures"
            if PAGES[k][1] == COMPUTER:         # what this computer can run: measured (a stand-in result), advice used
                from unhindered import benchmark
                real_measure = benchmark.measure
                benchmark.measure = lambda progress=None, **kw: (progress and progress("face"), {
                    "specs": {"avx": True, "memory_gb": 8, "cores": 4}, "face": {"ms": 40}, "hands": {"ms": 500},
                    "speech": {"speed": 9}, "dictation_base": {"speed": 4}, "dictation_small": {"speed": 1},
                    "ocr": {"paddle": {"part_s": 0.3, "screen_s": 2}}, "words": {"ms": 2}})[1]
                try:
                    assert not intro.check.use_button.isEnabled()
                    intro.check.run_button.click()
                    end = time.monotonic() + 10
                    while not intro.check.use_button.isEnabled() and time.monotonic() < end:
                        app.processEvents()
                        time.sleep(0.01)
                    shown = intro.check.lines.text()
                    assert "◐" in shown and "✗" in shown and "✓" in shown, shown
                    assert '"res"' in s.get("benchmark")
                    before = (s.get("performance"), s.get("features"), s.get("dictate_model"))
                    intro.check.use_button.click()
                    assert s.get("performance") == "old" and '"hands": "off"' in s.get("features")
                    assert s.get("dictate_model") == "base"
                    s.set("performance", before[0])
                    s.set("features", before[1])
                    s.set("dictate_model", before[2])
                finally:
                    benchmark.measure = real_measure
            if PAGES[k][1] == CHOICES:          # a voice per language, heard with Listen; the OCR engine
                boxes = intro.choices.findChildren(QComboBox)
                listen = [b for b in intro.choices.findChildren(QPushButton) if b.text() == "Listen"]
                if listen:
                    boxes[0].setCurrentIndex(boxes[0].count() - 1)
                    picked = boxes[0].currentData()
                    assert s.get("read_voice_" + LANGUAGE_NAMES[0][0]) == picked
                    n = len(said)
                    listen[0].click()
                    end = time.monotonic() + 5
                    while len(said) == n and time.monotonic() < end:
                        app.processEvents()
                        time.sleep(0.01)
                    assert len(said) > n and picked in str(said[-1]), said[-1:]
                for b in boxes:
                    assert b.accessibleName(), "a choice without a name"
            if PAGES[k][0] not in (None, "Calibrate"):
                intro.go_to.click()
                app.processEvents()
                assert w.stack.currentWidget() is w.page(PAGES[k][0]), PAGES[k][0]
            intro.next.click()
            app.processEvents()
        assert seen == [t for _, t, _, _ in PAGES] and not intro.isVisible() and w.intro is None, seen
        assert s.get("intro_done")
        w.open_page("Live")

    @step("the menu: Bindings at the top level under Live, both bold; Features above General; the search above it")
    def _():
        games = w.page("Minigames")                             # the minigames say they are for testing
        assert any("in no way meant to be good games" in lbl.text() for lbl in games.findChildren(QLabel)), "disclaimer"
        rows = [w.nav.item(r) for r in range(w.nav.count())]
        texts = [it.data(Qt.UserRole + 1) or it.text().strip() for it in rows]
        i = texts.index("Bindings")
        assert texts[i - 1] == "Live" and not rows[i].text().startswith("    "), texts[:6]
        assert rows[i].font().bold() and rows[i - 1].font().bold() and not rows[i + 2].font().bold()
        assert texts.index("Features") == texts.index("General") - 1, texts
        from unhindered.ui.app import MENU, SHOWN           # within a section: A to Z, as shown
        for section, names in MENU:
            got = [t.strip() for t in texts if t.strip() in {SHOWN.get(n, n) for n in names}]
            assert not section or len(got) > 1 and got == sorted(got, key=str.casefold), (section, got, texts)
        assert w.search.parentWidget().parentWidget() is w.nav.parentWidget(), "the search is in the sidebar"
        assert w.search.mapTo(w, w.search.rect().topLeft()).y() < w.nav.mapTo(w, w.nav.rect().topLeft()).y()

    @step("switches and pedals: the card says what was last read from a switch device (or why nothing is read)")
    def _():
        if not sys.platform.startswith("linux"):
            return
        import time as _t
        import types
        w.open_page("General")
        gen = w.page("General")
        fake = types.SimpleNamespace(path="/dev/input/event99", presses=[(_t.monotonic() - 2, 200)])
        real_app = gen.app
        gen.app = types.SimpleNamespace(runner=types.SimpleNamespace(engine=types.SimpleNamespace(
            keys=types.SimpleNamespace(switches=[fake]))))
        try:
            gen._last_switch_press()
            assert "Play (media)" in gen.sw_last.text() and "event99" in gen.sw_last.text(), gen.sw_last.text()
            fake.presses = [(_t.monotonic(), 250)]
            gen._last_switch_press()
            assert "key 250" in gen.sw_last.text(), gen.sw_last.text()
        finally:
            gen.app = real_app
        gen._last_switch_press()
        assert "Not read now" in gen.sw_last.text() or "Nothing pressed" in gen.sw_last.text(), gen.sw_last.text()

    @step("experimental features: hidden until General > Show experimental features, then shown with a tag")
    def _():
        from PySide6.QtWidgets import QMessageBox
        from unhindered.ui.actionpick import what_items
        from unhindered.ui.widgets import Card

        def card(page, title):
            return next(c for c in w.page(page).findChildren(Card) if c.title == title)
        labs = [card("Head", "Eyes"), card("Magnifier", "Loupe that follows your eyes"),
                card("Test", "Eye tracking (research)"), card("Test", "Not built yet (try-out)"),
                card("Training", "Try new expressions (3.5 min)"), card("Magnifier", "Screen colour filter"),
                card("Reading", "Braille on the screen"), card("Reading", "Text from the screen"),
                card("Mouse", "Dwell click"), card("Markers", "Pointing like a head mouse")]
        if sys.platform.startswith("linux"):
            labs.append(card("General", "Switches and pedals"))
        wizard = next(b for b in w.page("Features").findChildren(QPushButton) if b.text() == "Run the setup wizard")
        assert not s.get("experimental")
        assert not any(c.isVisibleTo(c.parentWidget()) for c in labs)
        assert not wizard.isVisibleTo(w.page("Features"))
        assert "eye_loupe" not in dict(what_items(experimental=False))
        assert "eye_loupe" in dict(what_items(experimental=False, keep="eye_loupe"))     # (a binding that has it)
        asked, real_q, done = [], QMessageBox.question, s.get("wizard_done")
        QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a) or QMessageBox.No)
        try:
            s.set("wizard_done", False)
            w._offer_wizard()                           # (not offered: experimental)
            assert asked == [] and not s.get("wizard_done")
        finally:
            QMessageBox.question = real_q
            s.set("wizard_done", done)
        assert card("General", "App").isVisibleTo(w.page("General"))
        s.set("experimental", True)
        app.processEvents()
        assert all(c.isVisibleTo(c.parentWidget()) for c in labs)
        assert wizard.isVisibleTo(w.page("Features"))
        from PySide6.QtWidgets import QLabel
        assert all(any(t.text() == "Experimental" for t in c.findChildren(QLabel)) for c in labs)

    @step("add binding in the edit window, edit it, remove it")
    def _():
        from PySide6.QtWidgets import QDialog
        from unhindered.ui import bindingedit
        n = len(s.get("bindings"))

        def fill(d):                            # as a person would: kiss twice, then raise eyebrows, held 1.5 s
            d.gesture.setCurrentIndex(d.gesture.findData("Kiss"))
            assert not d.form.isRowVisible(d.gap)       # (only for counting)
            d.count.setValue(2)
            assert d.form.isRowVisible(d.gap)
            click(d, "+ then…")                 # a second row: then raise eyebrows, held 1.5 s
            d.rows[1].gesture.setCurrentIndex(d.rows[1].gesture.findData("Brows_Up"))
            d.rows[1].hold.setValue(1.5)
            d.gap.setValue(0.3)
            d.picker.set_action("right_tap")
            d.repeat.setValue(200)
            d.name.setText("Kiss-kiss brows")
            assert d.ok.isEnabled() and "then" in d.summary.text(), d.summary.text()
            return QDialog.Accepted
        real = bindingedit.BindingEditor.exec
        bindingedit.BindingEditor.exec = fill
        try:
            click(w.page("Bindings"), "Add a binding")
            new = s.get("bindings")[-1]
            assert len(s.get("bindings")) == n + 1 and new["trigger"] == "Kiss_x2>Brows_Up@1.5", new
            assert new["action"] == "right_tap" and new["repeat"] == 200 and new["gap"] == 0.3, new
            assert new["name"] == "Kiss-kiss brows", new
            page = w.page("Bindings")
            cell = page.table.cellWidget(n, 1)
            assert "Kiss-kiss brows" in cell.text() and "then" in cell.text(), cell.text()   # the name, then the trigger

            def remove(d):
                assert d.count.value() == 2 and d.rows[1].hold.value() == 1.5  # the rows read back from the trigger
                d._remove()
                return QDialog.Accepted
            bindingedit.BindingEditor.exec = remove
            w.page("Bindings")._edit(n)         # (asked first: "No" keeps it)
            assert len(s.get("bindings")) == n + 1
            real_q, widgets.ask_box = widgets.ask_box, lambda *a: (True, True)      # (and "don't ask again")
            try:
                w.page("Bindings")._edit(n)
                assert not s.get("confirm_remove")
                widgets.ask_box = None              # (not asked any more)
                assert widgets.sure(w.page("Bindings"), "?")
            finally:
                widgets.ask_box = real_q
                s.set("confirm_remove", True)
            assert len(s.get("bindings")) == n, s.get("bindings")[n:]
        finally:
            bindingedit.BindingEditor.exec = real

    @step("bindings table: Do opens the action dialog, Act how and with what; cancelled = nothing changes")
    def _():
        from PySide6.QtWidgets import QDialog
        from unhindered.ui import actionpick
        page, n = w.page("Bindings"), len(s.get("bindings"))
        page._add({"trigger": "Smile", "action": "left_click", "keys": "", "modes": ["screen"], "hold_still": False,
                   "enabled": True, "repeat": 0, "gap": 0.0, "name": ""})
        cell = lambda c: page.table.cellWidget(n, c).findChild(QPushButton)      # noqa: E731
        assert [page.table.horizontalHeaderItem(c).text() for c in (2, 3)] == ["Do", "Act"]
        assert (cell(2).text(), cell(3).text()) == ("Left mouse button", "held"), (cell(2).text(), cell(3).text())
        real, real_act = actionpick.ActionDialog.exec, actionpick.ActDialog.exec
        real_value, answer = actionpick.ActionDialog.value, {}
        actionpick.ActionDialog.exec = lambda d: QDialog.Accepted
        actionpick.ActionDialog.value = lambda d: answer["do"]

        def act(d):
            assert not d.picker.what_row.isVisibleTo(d)         # (the action itself is chosen under Do)
            if answer["act"] is None:
                return QDialog.Rejected
            d.picker.keys.edit.setText(answer["act"])
            d.picker.how.setCurrentIndex(d.picker.how.findData("press"))
            return QDialog.Accepted
        actionpick.ActDialog.exec = act
        try:
            answer.update(do="fam:keys", act=None)
            cell(2).click()
            assert s.get("bindings")[n]["action"] == "left_click"
            answer["act"] = "ctrl+c"
            cell(2).click()
            got = s.get("bindings")[n]
            assert (got["action"], got["keys"]) == ("press_keys", "ctrl+c"), got
            assert (cell(2).text(), cell(3).text()) == ("Keys", "Ctrl + C · pressed"), cell(3).text()
            answer["act"] = "numpadplus"
            cell(3).click()
            assert cell(3).text() == "Number pad + · pressed", cell(3).text()
            answer["do"] = "recenter"
            cell(2).click()
            got = s.get("bindings")[n]
            assert (got["action"], got["keys"]) == ("recenter", "") and not cell(3).isEnabled(), got
        finally:
            actionpick.ActionDialog.exec, actionpick.ActDialog.exec = real, real_act
            actionpick.ActionDialog.value = real_value
        page._remove(n)                         # (the checks' answer to every question is No)
        assert len(s.get("bindings")) == n + 1
        s.set("bindings", [dict(b) for b in s.get("bindings")][:n])

    @step("a marker's dial step: any number of degrees")
    def _():
        from PySide6.QtWidgets import QSpinBox
        box = w.page("Markers").findChild(QSpinBox)
        box.setValue(1080)                      # (three full turns: no upper limit)
        assert s.get("marker_turn_step") == 1080.0
        box.setValue(37)
        assert s.get("marker_turn_step") == 37.0 and box.maximum() > 10 ** 6, s.get("marker_turn_step")
        s.set("marker_turn_step", 15.0)
        assert box.value() == 15

    @step("screen reader commands: keys sent while it runs, else said that it does not")
    def _():
        real = screenreader.running, screenreader.installed, screenreader.presses, w._press_keys, w.note
        sent, notes = [], []
        w._press_keys, w.note = sent.append, lambda text, colour: notes.append(text)
        screenreader.installed = lambda: True
        screenreader.presses = lambda c: [[screenreader.NUMLOCK], [78]]
        try:
            for on in (False, True):
                screenreader.running = lambda on=on: on
                w.screen_reader("say_all")
                end = time.monotonic() + 5
                while len(notes) < (2 if on else 1) and time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.01)
                assert bool(sent) == on and len(notes) == (2 if on else 1), (on, sent, notes)
            assert "is not running" in notes[0] and "Num Lock" in notes[1] and sent == [[[69], [78]]], (notes, sent)
        finally:
            screenreader.running, screenreader.installed, screenreader.presses, w._press_keys, w.note = real

    @step("camerapad new, rename, remove")
    def _():
        tp = w.page("Camerapad")
        answer("Slow"); click(tp, "New…")
        assert "Slow" in tp_names(), tp_names()
        answer("Slower"); click(tp, "Rename…")
        assert "Slower" in tp_names() and "Slow" not in tp_names(), tp_names()
        click(tp, "Remove")
        assert "Slower" not in tp_names(), tp_names()

    @step("profile save as")
    def _():
        answer("Second"); click(w.page("Profiles"), "Save current as new…")
        assert "Second" in config.profiles(), config.profiles()

    @step("new profile with the default settings, made active")
    def _():
        s.set("thr_Kiss", 0.77)                 # (a setting the current profile has, the new one must not)
        answer("Fresh"); click(w.page("Profiles"), "New profile…")
        assert "Fresh" in config.profiles() and s.get("profile") == "Fresh", (config.profiles(), s.get("profile"))
        assert s.get("thr_Kiss") == config.PROFILE["thr_Kiss"], s.get("thr_Kiss")
        w.switch_profile("Second")

    @step("a profile per program")
    def _():
        from unhindered import launch, programprofiles, system
        own = s.get("profile")
        other = next(p for p in config.profiles() if p != own)
        real_lists = system.open_programs, launch.app_entries
        system.open_programs = lambda run=None: [("navigator", "firefox"), ("unhindered", "unhindered")]
        launch.app_entries = lambda: [
            {"id": "firefox.desktop", "name": "Firefox", "icon": "", "exec": "firefox %u", "wmclass": ""},
            {"id": "chromium-browser.desktop", "name": "Chromium", "icon": "", "exec": "chromium %U",
             "wmclass": "chromium"}]
        try:
            w.open_page("Profiles")             # (shown: the open and installed programs are listed)
            pp = w.page("Profiles")
            items = lambda: [pp.new_program.itemText(i) for i in range(pp.new_program.count())]   # noqa: E731
            until = time.monotonic() + 10
            while "Firefox (open)" not in items() and time.monotonic() < until:   # (asked in a thread)
                app.processEvents()
                time.sleep(0.02)
            shown = items()
            assert shown == ["Firefox (open)", "Firefox", "Chromium"], shown        # (not Unhindered itself)
            pp.new_program.setEditText("Anki")  # a name typed in
            pp.new_profile.setCurrentIndex(pp.new_profile.findData(other))
            click(pp, "+ Add")
            pp.new_program.setCurrentIndex(2)   # Chromium, picked from the list
            pp.new_program.setEditText("Chromium")
            click(pp, "+ Add")
            r = programprofiles.rules(s.cfg)
            assert [x["match"] for x in r] == [["anki"], ["chromium", "chromium-browser"]], r
            assert programprofiles.match(r, ("crx_abc", "chromium-browser")) == other    # (the snap's windows)
            row = pp.rules.cellWidget(1, 0)     # the second rule's program changed in place: Firefox
            row.setCurrentIndex(row.findText("Firefox"))
            row.activated.emit(row.currentIndex())
            assert programprofiles.rules(s.cfg)[1]["match"] == ["firefox"], programprofiles.rules(s.cfg)
            title = pp.rules.cellWidget(1, 1)  # a window title added to it
            title.setText("*YouTube*")
            title.editingFinished.emit()
            assert programprofiles.rules(s.cfg)[1]["title"] == "*YouTube*", programprofiles.rules(s.cfg)
            assert pp.rules.cellWidget(1, 3).text() == "Remove"
            pp.rules.cellWidget(1, 3).click()
            assert [x["name"] for x in programprofiles.rules(s.cfg)] == ["Anki"], programprofiles.rules(s.cfg)
        finally:
            system.open_programs, launch.app_entries = real_lists
        front = [("anki",)]
        real = system.focused_info, w._ours_in_front
        system.focused_info = lambda run=None: (front[0], "a title")
        w._ours_in_front = lambda: False
        try:
            w._program_tick()
            assert s.get("profile") == other, s.get("profile")
            s.save(force=True)
            assert config.load_config()["profile"] == own       # a restart starts with the person's own profile
            front[0] = ("navigator", "firefox")                 # no rule: back to their own
            w._program_tick()
            assert s.get("profile") == own, s.get("profile")
            front[0] = ("anki",)
            w._program_tick()
            w.switch_profile(own)                               # picked by hand: stays while Anki stays in front
            w._program_tick()
            assert s.get("profile") == own, s.get("profile")
            pp.switch.setChecked(False)                         # switched off: nothing happens any more
            front[0] = ("firefox",)
            w._program_tick()
            front[0] = ("anki",)
            w._program_tick()
            assert s.get("profile") == own
            pp.switch.setChecked(True)
            pp.rules.cellWidget(0, 3).click()                   # remove the rule
            assert not s.get("program_profiles")
        finally:
            system.focused_info, w._ours_in_front = real

    @step("More cameras: add one, change its role, remove it (fake cameras: no real one opened)")
    def _():
        from unhindered import camstream
        from unhindered.ui import generalpage
        real = generalpage.cameras, camstream.CameraStream._open_camera

        def no_camera(self):
            raise RuntimeError("camera %s: not opened in the checks" % self.index)
        generalpage.cameras = lambda: [(0, "Main"), (3, "Desk camera"), (5, "Left camera")]
        camstream.CameraStream._open_camera = no_camera
        try:
            gp = w.page("General")
            click(gp, "+ Add a camera")
            assert [(c["camera"], c["role"], c["size"]) for c in camstream.load(s.cfg)] == [(3, "hands", "424x240")], \
                s.get("cameras")
            click(gp, "+ Add a camera")
            gp._edit_camera(1, "role", "face")
            assert [c["role"] for c in camstream.load(s.cfg)] == ["hands", "face"]
            from PySide6.QtWidgets import QComboBox, QDialog, QSpinBox

            def fill(d):                        # the settings window, as a person would fill it in
                for box in d.findChildren(QComboBox):   # (each box by what it offers)
                    for value in ("320x240", 15, "right", "flip_vertical"):
                        if box.findData(value) >= 0:
                            box.setCurrentIndex(box.findData(value))
                d.findChildren(QSpinBox)[0].setValue(30)
                return QDialog.Accepted
            real_exec = QDialog.exec
            QDialog.exec = fill
            try:
                gp._camera_settings(0)
            finally:
                QDialog.exec = real_exec
            first = camstream.load(s.cfg)[0]
            # (the first box is the left as shown, mirrored: the camera's own right margin)
            assert (first["size"], first["fps"], first["hands"], first["region"][1], first["turn"]) == (
                "320x240", 15, "right", 0.3, "flip_vertical"), first
            end = time.monotonic() + 5              # the tracker restarted with them: their status is shown
            while time.monotonic() < end and not (gp.cam_status and "not working" in gp.cam_status[0].text()):
                app.processEvents()
                gp.live(w.runner.snapshot if w.runner else None)
                time.sleep(0.05)
            assert gp.cam_status and "not working" in gp.cam_status[0].text(), [x.text() for x in gp.cam_status]
            gp._edit_camera(1, None, None)
            gp._edit_camera(0, None, None)
            assert not s.get("cameras")
            end = time.monotonic() + 10             # (the tracker restarts: wait until it runs again)
            while time.monotonic() < end and not (w.runner is not None and w.runner.engine is not None):
                app.processEvents()
                time.sleep(0.05)
            assert w.runner is not None and w.runner.engine is not None
        finally:
            generalpage.cameras, camstream.CameraStream._open_camera = real

    @step("marker pointer: the head from a printed marker (the tracker restarts with it), shown on the Markers page")
    def _():
        import cv2
        from unhindered import marker
        tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(marker.FAMILY), 0, 120, borderBits=1)
        pic = np.full((480, 640, 3), 255, np.uint8)
        pic[200:320, 300:420] = tag[:, :, None]
        FakeTracker.tag = pic
        hp = w.page("Markers")
        try:
            s.set("head_source", "marker")

            def shows(text):
                end = time.monotonic() + 10
                while time.monotonic() < end and text not in hp.marker_state.text():
                    app.processEvents()
                    hp.live(w.runner.snapshot if w.runner else None)
                    time.sleep(0.05)
                assert text in hp.marker_state.text(), (text, hp.marker_state.text())
            shows("marker 1 points")
            assert hasattr(w.runner.engine.tracker, "det") and w.runner.snapshot.marker[0] is not None
            s.set("marker_id", 4)               # only marker 5: marker 1 in view is ignored
            shows("no marker seen")
            from PySide6.QtWidgets import QFileDialog
            real = QFileDialog.getSaveFileName
            sheet = str(TMP / "markers")
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (sheet, ""))
            try:
                click(hp, "Make the marker sheet…")
            finally:
                QFileDialog.getSaveFileName = real
            assert open(sheet + ".pdf", "rb").read(4) == b"%PDF"
            s.set("marker_id", -1)
            s.set("head_source", "face")        # the face points; a marker held up is still seen (a trigger)
            shows("seen now: marker 1")
            end = time.monotonic() + 5          # (a trigger after two looks in a row)
            while time.monotonic() < end and "Marker_1_Up" not in w.runner.engine.triggers:
                app.processEvents()
                time.sleep(0.05)
            assert w.runner.snapshot.marker[0] is None and "Marker_1_Up" in w.runner.engine.triggers, \
                sorted(w.runner.engine.triggers)
            s.set("features", '{"markers": "off"}')     # the feature off: not looked for at all
            shows("switched off")
            end = time.monotonic() + 3
            while time.monotonic() < end and w.runner.snapshot.marker[4]:
                app.processEvents()
                time.sleep(0.05)
            time.sleep(0.2)
            assert not w.runner.snapshot.marker[4] and "Marker_1" not in w.runner.engine.triggers, \
                sorted(w.runner.engine.triggers)
        finally:
            FakeTracker.tag = None
            s.set("marker_id", -1)
            s.set("head_source", "face")
            s.set("features", "")

    @step("eye overlay: the window comes back on the Test page, the panel menu stops it")
    def _():
        from unhindered.eyegaze import GazeModel
        from unhindered import eyegaze
        if eyegaze.model_path("face").exists():
            eyegaze.model_path("face").unlink()
        w.eye_live(method="face", overlay=True)         # no calibration yet: a hint, no empty overlay
        app.processEvents()
        assert w.rec_window is None
        w.open_page("General")
        w.eye_live(method="face")
        end = time.monotonic() + 3
        while w.rec_window is None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        live = w.rec_window
        assert live is not None
        rng = np.random.default_rng(0)                  # (a trained model, as after a calibration)
        live.models = {None: {"both": GazeModel().fit(rng.random((20, 147)), rng.random((20, 2)))}}
        live.phase = "live"
        w.hide()
        live.to_overlay()
        app.processEvents()
        assert w.isVisible() and w.stack.currentWidget() is w.page("Test"), "the stop button is out of reach"
        s.set("eye_smooth", "strong")                   # the Test page's steadiness: applied to the running overlay
        assert live.steady.smooth == "strong", live.steady.smooth
        s.set("eye_smooth", "light")
        from unhindered import gazezoom             # (a fake desktop magnifier: never the real one)
        zoomed = []

        class FakeDesktop:
            def start(self, zoom): zoomed.append(("on", zoom)); return True
            def shift(self, x, y): zoomed.append(("at", x, y))
            def stop(self): zoomed.append(("off",))
        real_desktop = gazezoom.DesktopZoom, gazezoom.WindowsZoom
        gazezoom.DesktopZoom = gazezoom.WindowsZoom = FakeDesktop
        s.set("eye_lens", "2x")                         # zoom where you look: on with the setting, the ring hidden
        assert live.lens is not None and live.lens.zoom == 2.0 and not live.overlay.isVisible()
        live.gaze = (0.95, 0.5)                         # (the zoom follows the gaze it is given)
        live.lens.follow(100.0)
        live.lens.follow(100.2)
        assert zoomed[0] == ("on", 2.0) and zoomed[-1][0] == "at" and zoomed[-1][1] > zoomed[1][1], zoomed
        s.set("eye_lens", "off")
        assert live.lens is None and zoomed[-1] == ("off",) and live.overlay.isVisible()
        from unhindered.ui.loupeview import LoupeView
        s.set("eye_lens", "loupe2")                     # the loupe: a window under the part looked at, enlarged
        assert isinstance(live.lens, LoupeView), live.lens
        live.gaze = (0.4, 0.3)
        for k in range(3):
            live.lens.follow(200.0 + k / 30)
        app.processEvents()
        lx, ly, lw, lh = live.lens.geometry().getRect()
        sx, sy, sw, sh = live.lens.loupe.source_rect()
        assert live.lens.isVisible() and live.lens.picture is not None and ly >= sy + sh, (lx, ly, sx, sy, sh)
        s.set("loupe_size", "large")                    # a bigger loupe: made again in its size
        assert isinstance(live.lens, LoupeView) and live.lens.loupe.size == (760, 290), live.lens
        live.gaze = (0.4, 0.3)
        live.lens.follow(300.0)
        s.set("loupe_size", "medium")
        s.set("loupe_pointer", True)                    # the pointer in its middle (a fake pointer: never the real one)
        lens = live.lens
        assert lens.pointer, lens
        pointer = [(300.0, 300.0)]
        lens.pointer_pos = lambda: pointer[0]
        lens.move_pointer = lambda x, y: pointer.__setitem__(0, (x, y))
        live.gaze = None
        lens.follow(400.0)                              # someone moved the pointer: the loupe shows the part around it
        assert lens.loupe.src == (300.0, 300.0), lens.loupe.src
        live.gaze = (0.8, 0.7)                          # the eyes rest elsewhere: the loupe and the pointer go there
        for k in range(1, 40):
            lens.follow(400.0 + k / 30)
        assert pointer[0][0] > 300 and pointer[0] == lens.loupe.src, (pointer, lens.loupe.src)
        lens.repaint()                                  # (the pointer drawn in it)
        s.set("loupe_follow", "quick")                  # how quickly it follows: made again with it
        assert live.lens is not lens and live.lens.loupe.follow == "quick", live.lens
        s.set("loupe_follow", "normal")
        s.set("loupe_pointer", False)
        real_blink = live.blink                         # (the tracker thread sets .blinking every frame from this)
        live.blink = lambda scores, now: True
        live.blinking = True                            # a blink: no gaze, the loupe stays
        end = time.monotonic() + 2                      # (a frame already past the old blink may still write False:
        while live.blinking is not True and time.monotonic() < end:     # the next ones write True)
            app.processEvents()
            time.sleep(0.02)
        assert live.lens.gaze_px() is None
        s.set("ruler_follow", "eyes")                   # the reading ruler goes with the eyes too (not while blinking)
        end = time.monotonic() + 2
        while w._ruler_gaze() != (True, None) and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        assert w._ruler_gaze() == (True, None), w._ruler_gaze()
        live.blink = lambda scores, now: False
        live.blinking = False
        live.gaze = (0.4, 0.3)                          # (the overlay's own timer sets it from its model meanwhile)
        running, at = w._ruler_gaze()
        live.blink = real_blink
        g = live.screen().geometry()
        assert running and at is not None and abs(at[1] - (g.y() + 0.3 * g.height())) < 1, at
        s.set("ruler_follow", "pointer")
        s.set("eye_lens", "3x")
        assert w.eye_overlay_on()
        if hasattr(w, "overlay_action"):
            w.overlay_action.trigger()          # the panel icon's menu
        else:
            w.stop_eye_overlay()
        app.processEvents()
        assert not w.eye_overlay_on() and w.rec_window is None and live.lens is None and zoomed[-1] == ("off",)
        s.set("eye_lens", "off")
        gazezoom.DesktopZoom, gazezoom.WindowsZoom = real_desktop
        # the loupe by a binding, again and again (on, off, on ...), also after its binding was switched off and on:
        # each request flips it (it "stopped working" once in real use)
        eyegaze.save_models(eyegaze.model_path("face"), {None: live.models[None]}, {None: 1.0})
        method, w.eye_method = w.eye_method, lambda: "face"
        s.set("bindings", list(s.get("bindings")) + [{"trigger": "Frown_x3", "action": "eye_loupe", "keys": "",
                                                       "modes": ["screen", "joystick", "direct", "gestures"]}])
        try:
            def flip(want):
                w.runner.engine.requests.append(("loupe", ""))
                end = time.monotonic() + 4
                while w.eye_overlay_on() != want and time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.02)
                assert w.eye_overlay_on() == want, ("loupe on" if want else "loupe off", w.rec_window)
            for round_ in range(2):
                flip(True)
                flip(False)
                bs = [dict(b, enabled=bool(round_)) if b["action"] == "eye_loupe" else b for b in s.get("bindings")]
                s.set("bindings", bs)                   # (switched off, then on again on the Bindings page)
                app.processEvents()
            flip(True)
            flip(False)
            # the reading ruler following the eyes starts eye tracking itself (no ring, no loupe); the loupe binding
            # then switches only the loupe; the ruler done with the eyes stops it
            s.set("ruler_on", True)
            s.set("ruler_follow", "eyes")
            end = time.monotonic() + 4
            while not w.eye_overlay_on() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert w.eye_overlay_on() and not w.rec_window.overlay.isVisible() and w.rec_window.lens is None
            w.toggle_eye_loupe()
            app.processEvents()
            assert w.eye_overlay_on() and w.rec_window.lens is not None, "the loupe did not come"
            w.toggle_eye_loupe()
            app.processEvents()
            assert w.eye_overlay_on() and w.rec_window.lens is None, "the loupe stayed, or eye tracking stopped"
            s.set("ruler_follow", "pointer")
            end = time.monotonic() + 2
            while w.eye_overlay_on() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert not w.eye_overlay_on(), "eye tracking went on after the ruler stopped following the eyes"
            s.set("ruler_on", False)
        finally:
            w.eye_method = method
            s.set("bindings", [b for b in s.get("bindings") if b["action"] != "eye_loupe"])
            eyegaze.model_path("face").unlink()
            s.set("eye_lens", "off")

    @step("Face masks minigame: next mask by key and by raised eyebrows, M to the webcam, output back after")
    def _():
        from unhindered import masks
        was_on = w.runner.on_target()
        w.play_masks()
        end = time.monotonic() + 3
        while w.game_window is None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        g = w.game_window
        assert g is not None and w.runner.show_gestures
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent, Qt
        g.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
        assert g.name() == masks.MASKS[1]
        g.switched = 0
        g.brows_was = False
        w.runner.snapshot.active = frozenset({"Brows_Up"}) if w.runner.snapshot else None
        g._tick()
        assert g.name() == masks.MASKS[2] or w.runner.snapshot is None, g.name()
        g.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_M, Qt.NoModifier))
        assert s.get("vcam_mask") == g.name()
        g.grab()                                # (drawn: the mirror with its mask)
        g.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        app.processEvents()
        assert w.game_window is None and w.runner.on_target() == was_on
        s.set("vcam_mask", "")

    @step("Song game: gestures picked on the page, the sound's melody follows the hits, hands-free again / stop")
    def _():
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from unhindered import songs
        from unhindered.ui import bindingedit, songgame
        w.open_page("Minigames")
        choice = w.page("Minigames").song
        real_pick, asked = bindingedit.pick_trigger, []

        def pick(parent, values, current, purpose="", key=""):
            asked.append(values)
            return "Mouth_Open"
        bindingedit.pick_trigger = pick
        try:
            next(b for b in choice.lanes if b.text() == "+ Add a gesture").click()
        finally:
            bindingedit.pick_trigger = real_pick
        assert songgame.picked(s) == ["Brows_Up", "Smile", "Kiss", "Mouth_Open"], s.get("song_gestures")
        assert "Kiss" not in asked[0] and "Nod" not in asked[0] and "Tilt_Left" in asked[0], asked[0][:9]
        choice.lanes[-2].click()                # (its remove button)
        assert songgame.picked(s) == ["Brows_Up", "Smile", "Kiss"], s.get("song_gestures")
        real_open = songs.open_stream

        def none(callback):
            raise OSError("no sound in checks")
        songs.open_stream = none
        was_on = w.runner.on_target()
        try:
            w.play_song()
            end = time.monotonic() + 3
            while w.game_window is None and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            g = w.game_window
            g.timer.stop()                      # (ticks by hand)
            g.grab()
            g.begin()
            clock = [100.0]
            g.player.clock = lambda: clock[0]
            g.player.mark = (100.0, 0)
            face = [frozenset()]
            g._seen = lambda snap: [n in face[0] for n in g.gestures]
            g._now = lambda t=None: g.player.time()     # (how old the camera's picture is varies with the load)
            assert g.play.cues and g.player.error and g.player.time() == -songs.LEAD_IN_S
            for k, cue in enumerate(g.play.cues):
                clock[0] = 100 + songs.LEAD_IN_S + cue["t"] + 0.15
                if k != 2:                      # (the third is missed)
                    face[0] = frozenset({g.gestures[cue["lane"]]})
                g._tick()
                if k in (1, 3):
                    g.grab()
                face[0] = frozenset()
                clock[0] += 0.45
                g._tick()
                assert g.player.want == (0.0 if k == 2 else 1.0), k
            assert [c["state"] for c in g.play.cues].count("missed") == 1, g.play.cues
            clock[0] += 60
            g._tick()
            assert g.stage == "result" and g.play.stars() == 4 and g.record and s.get("song_best"), g.play.stars()
            g.grab()
            g.since -= 10
            face[0] = frozenset({"Brows_Up"})   # the first gesture: again
            g._tick()
            assert g.stage == "play"
            g.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
            app.processEvents()
            assert w.game_window is None and w.runner.on_target() == was_on
        finally:
            songs.open_stream = real_open

    @step("bindings table: a column per mode, Copy opens the edit window with a copy, sorted without moving the bindings")
    def _():
        from PySide6.QtWidgets import QDialog
        from PySide6.QtWidgets import QCheckBox
        from unhindered.ui import bindingedit
        page, before = w.page("Bindings"), [dict(b) for b in s.get("bindings")]
        w.open_page("Bindings")
        assert [page.table.horizontalHeaderItem(c).text() for c in range(4, 8)] == ["Desk", "Games", "Mouse", "Gestures"]
        box = page.table.cellWidget(0, 5).findChild(QCheckBox)
        from unhindered.ui.bindingspage import MODE_NAMES
        assert box.text() == "" and box.accessibleName().endswith(": " + MODE_NAMES["joystick"]), box.accessibleName()
        had = box.isChecked()
        box.setChecked(not had)
        assert ("joystick" in s.get("bindings")[0]["modes"]) == (not had)
        real, seen = bindingedit.BindingEditor.exec, []

        def change(d):
            seen.append(d.trigger())
            d.name.setText("The copy")
            return QDialog.Accepted
        try:
            bindingedit.BindingEditor.exec = lambda d: QDialog.Rejected
            page._copy(0)
            assert len(s.get("bindings")) == len(before)
            bindingedit.BindingEditor.exec = change
            next(b for b in page.table.cellWidget(0, page.TOOLS).findChildren(QPushButton) if b.text() == "Copy").click()
        finally:
            bindingedit.BindingEditor.exec = real
        got = s.get("bindings")
        assert len(got) == len(before) + 1 and got[1]["name"] == "The copy", got[:2]
        assert seen == [got[0]["trigger"]] and got[1]["action"] == got[0]["action"], seen
        for by in ("do", "when"):
            page.sort_box.setCurrentIndex(page.sort_box.findData(by))
            head = page.table.verticalHeader()
            order = [head.logicalIndex(k) for k in range(page.table.rowCount())]
            from unhindered.ui.bindingspage import do_text
            from unhindered.bindings import title
            words = [(do_text if by == "do" else title)(page.rows[r]).casefold() for r in order]
            assert words == sorted(words), words
            assert s.get("bindings") == got
        page.sort_box.setCurrentIndex(page.sort_box.findData(""))
        assert [page.table.verticalHeader().logicalIndex(k) for k in range(3)] == [0, 1, 2]
        page.sort_box.setCurrentIndex(page.sort_box.findData("do"))
        s.set("bindings", before)

    @step("text from the screen (OCR), each engine: read aloud, a picked part copied, the word under the pointer")
    def _():
        from unhindered import ocr
        from unhindered.ui import screentext
        if ocr.engine_for("paddle") is None:
            return                              # (no OCR engine on this system: check_ocr says so)
        from PySide6.QtCore import QPoint, QRect
        sys.path.insert(0, str(Path(__file__).parent))
        from ocrtext import OCR_EN, OCR_NL, render_text
        pic = render_text([OCR_NL, OCR_EN], w=1000)
        real = screentext.grab
        screentext.grab = lambda screen=None: (pic, app.primaryScreen(), QPoint(0, 0), 1.0)

        def wait(cond):
            end = time.monotonic() + 15
            while not cond() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            return cond()
        try:
            for engine in [e for e in ocr.ENGINES if ocr.installed(e)]:     # (the one the window uses follows the setting)
                s.set("ocr_engine", engine)
                n = len(said)
                w.screen_text_start("read", "screen")
                assert wait(lambda: len(said) > n), "nothing read"
                assert "Amsterdam" in said[-1][0] and "document" in said[-1][0], said[-1]
                app.clipboard().setText("")
                w.screen_text_start("copy", "region")
                assert wait(lambda: w.screen_text.picker is not None)
                w.screen_text.picker._finish(QRect(500, 0, 500, 260))       # the right column picked
                assert wait(lambda: app.clipboard().text() != ""), "nothing copied"
                assert " ".join(app.clipboard().text().split()) == OCR_EN, app.clipboard().text()
                target = next(x for x in ocr.recognise(pic, engine=engine) if x.box[0] > 500)    # the word under the pointer
                at = QPoint(int(target.box[0] + target.box[2] / 2), int(target.box[1] + target.box[3] / 2))
                real_cursor, screentext.pointer_pos = screentext.pointer_pos, (lambda: at)
                try:
                    n = len(said)
                    w.screen_text_start("read", "word")
                    assert wait(lambda: len(said) > n), "nothing read"
                    assert said[-1][0] == target.text.strip(".,;:!?"), (said[-1], target.text)
                    notes = []                              # the word rested on: read, quietly
                    real_note, w.note = w.note, lambda text, colour: notes.append(text)
                    clock = [0.0]
                    w.hover.clock = lambda: clock[0]
                    s.set("read_hover", True)
                    assert w.hover.timer.isActive()
                    n = len(said)
                    for k in range(12):                     # resting 1.2 s
                        clock[0] = k * 0.1
                        w.hover.tick()
                    assert wait(lambda: len(said) > n), "the rested-on word was not read"
                    assert said[-1][0] == target.text.strip(".,;:!?") and not notes, (said[-1], notes)
                    line = next(x for x in ocr.recognise(pic, engine=engine) if x.text.startswith("Vergeet"))     # its whole sentence
                    at = QPoint(int(line.box[0] + 5), int(line.box[1] + 5))
                    s.set("read_hover_what", "sentence")
                    n = len(said)
                    for k in range(20, 32):
                        clock[0] = k * 0.1
                        w.hover.tick()
                    assert wait(lambda: len(said) > n), "the sentence was not read"
                    assert said[-1][0] == "Vergeet je kaartje niet.", said[-1]
                    s.set("read_hover_what", "word")
                    stopped = []                            # switched off: the hover reading stops too, a late
                    real_stop = speech.Speaker.stop         # result is not said, other readings are left alone
                    speech.Speaker.stop = lambda self: stopped.append(1)
                    try:
                        s.set("read_hover", False)
                        assert not w.hover.timer.isActive()
                        assert stopped, "switching hover reading off did not stop what it was saying"
                        n = len(said)
                        w._screen_text("hover", "laat")
                        assert len(said) == n, said[-1]
                        stopped.clear()
                        s.set("read_hover", True)
                        w.read_aloud("Een gewone zin.")
                        s.set("read_hover", False)
                        assert not stopped, "switching hover reading off stopped another reading"
                    finally:
                        speech.Speaker.stop = real_stop
                    w.note = real_note
                    w.hover.clock = None
                finally:
                    screentext.pointer_pos = real_cursor
        finally:
            screentext.grab = real

    @step("read aloud: the Reading page and the selection")
    def _():
        rp = w.page("Reading")
        rp.text.setPlainText("Dit is een korte tekst om voor te lezen.")
        click(rp, "Read")
        voices = bool(speech.installed())        # (without voices only the text is checked)
        # "Read it with": a language, or one voice; nothing typed = an example sentence in that language
        box = rp.with_box
        for i in range(1, box.count()):
            lang, voice = box.itemData(i)
            box.setCurrentIndex(i)
            click(rp, "Read")                   # (a Dutch text, also with the English voices)
            assert said[-1] == ("Dit is een korte tekst om voor te lezen.", voice or speech.voice_for(lang, s.cfg)), said[-1]
        assert not voices or box.count() == 1 + len(speech.VOICES) + len(speech.installed()), box.count()
        rp.text.setPlainText("")
        click(rp, "Read")
        assert said[-1][0] == speech.SAMPLES[box.currentData()[0] or "en"], said[-1]
        box.setCurrentIndex(0)
        rp.text.setPlainText("Dit is een korte tekst om voor te lezen.")
        click(rp, "Read")
        assert said[-1][0].startswith("Dit is") and ("nl_" in said[-1][1] or not voices), said
        assert rp.braille.text.startswith("Dit is")             # the braille card follows the field
        s.set("braille_show", True)                             # ... and what is read aloud shows in a strip
        click(rp, "Read")
        assert w.braille_strip.isVisible() and w.braille_strip.view.text.startswith("Dit is")
        s.set("braille_show", False)
        w.braille_strip.close()
        app.clipboard().setText("Dit stond al op het klembord.")
        w.read_selection()                      # offscreen has no selection buffer: copy (Ctrl+C), read, restore
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            app.processEvents()
        assert said[-1][0] == "Selected text in another program." and ("en_" in said[-1][1] or not voices), said
        w.read_selection(lang="nl")             # a binding that always reads in Dutch
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            app.processEvents()
        assert said[-1][0] == "Selected text in another program." and ("nl_" in said[-1][1] or not voices), said[-1]
        assert app.clipboard().text() == "Dit stond al op het klembord.", app.clipboard().text()
        w.read_selection(spell=True)            # the same selection, letter by letter
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            app.processEvents()
        assert said[-1][0].startswith("capital S, E, L, E. C, T, E, D."), said[-1]
        # nothing selected: nothing is read (never the clipboard's old text), and the clipboard comes back whole
        from PySide6.QtCore import QMimeData
        rich = QMimeData()
        rich.setText("old plain")
        rich.setHtml("<b>old bold</b>")
        app.clipboard().setMimeData(rich)
        n, FakeMouse.selected = len(said), ""
        try:
            w.read_selection()
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                app.processEvents()
        finally:
            FakeMouse.selected = "Selected text in another program."
        assert len(said) == n, said[n:]
        assert w.badge is not None and "Nothing selected" in w.badge.text(), w.badge and w.badge.text()
        md = app.clipboard().mimeData()
        assert md.text() == "old plain" and "old bold" in md.html(), (md.text(), md.html())

    @step("colour filter switched by a binding")
    def _():
        applied = []
        colourfilter.apply = lambda kind, strength=1.0: applied.append(kind)
        s.set("colour_filter", "protan")
        s.set("colour_filter", "off")
        for want in ("protan", "off"):      # what a binding asks for: on with the kind last chosen, then off
            w.runner.engine.requests.append(("colour", ""))
            end = time.monotonic() + 0.5
            while time.monotonic() < end and s.get("colour_filter") != want:
                app.processEvents()
            assert s.get("colour_filter") == want, (want, s.get("colour_filter"))
        assert applied[-2:] == ["protan", "off"], applied
        add_here(w, w.page("Magnifier"), "colour_filter", "Smile_x3")
        assert any(b["action"] == "colour_filter" for b in s.get("bindings"))

    @step("reading ruler: the Visual aids page switch, its styles, a binding; the eye loupe by a binding")
    def _():
        w.open_page("Magnifier")                        # (the Test page before it pauses output while shown)
        page = w.page("Magnifier")
        page.ruler_on.setChecked(True)
        app.processEvents()
        assert s.get("ruler_on") and w.ruler.timer.isActive() and w.ruler.view.isVisible()
        assert w.ruler.view.band is not None and w.ruler.view.band[1] == s.get("ruler_height"), w.ruler.view.band
        s.set("ruler_style", "dim")
        assert w.ruler.view.style == "dim"
        w.ruler.view.grab()                             # (paints)
        s.set("ruler_style", "magnifier")
        app.processEvents()
        assert w.ruler.strip.isVisible() and not w.ruler.view.isVisible()
        s.set("ruler_style", "band")
        s.set("ruler_follow", "caret")                  # the typing cursor too (a fake watcher)
        assert w.ruler.caret is not None and w.ruler.caret.on
        w.ruler.caret.moved.emit(400, 300, 2, 20)
        assert w.ruler.point()[0] == (401.0, 310.0), w.ruler.point()
        watcher = w.ruler.caret
        s.set("ruler_follow", "pointer")
        assert w.ruler.caret is None and not watcher.on
        for want in (False, True, False):               # a binding switches it (request "ruler")
            w.runner.engine.requests.append(("ruler", ""))
            end = time.monotonic() + 0.5
            while time.monotonic() < end and bool(s.get("ruler_on")) != want:
                app.processEvents()
            assert bool(s.get("ruler_on")) == want and page.ruler_on.isChecked() == want
        app.processEvents()
        assert not w.ruler.view.isVisible() and not w.ruler.timer.isActive()
        if hasattr(w, "ruler_action"):                   # the panel icon's menu (when the desktop has a panel)
            w.ruler_action.trigger()
            assert s.get("ruler_on")
            w.ruler_action.trigger()
            assert not s.get("ruler_on")
        rows = page.ruler_rows                          # only the settings that apply to the style are shown
        s.set("ruler_style", "band")
        s.set("ruler_shade", "off")
        page.show()
        app.processEvents()
        assert rows["opacity"].isVisibleTo(page) and not rows["width"].isVisibleTo(page), "band: band strength"
        assert rows["shade"].isVisibleTo(page) and not rows["dim"].isVisibleTo(page), "band, no darkening"
        s.set("ruler_style", "light")
        assert rows["width"].isVisibleTo(page) and not rows["opacity"].isVisibleTo(page)
        assert not rows["shade"].isVisibleTo(page) and rows["dim"].isVisibleTo(page), "the light darkens always"
        s.set("ruler_style", "band")
        was = w.stack.currentWidget()
        add_here(w, page, "reading_ruler", "Frown_x2")            # (added here: the page stays, the list shows it)
        assert any(b["action"] == "reading_ruler" and b["trigger"] == "Frown_x2" for b in s.get("bindings"))
        assert w.stack.currentWidget() is was
        s.set("ruler_place", "above")                   # the band under the pointer: it covers no word read
        app.processEvents()
        s.set("ruler_place", "on")
        notes = []
        real_note, w.note = w.note, lambda text, colour: notes.append(text)
        try:                                            # the eye loupe by a binding: without a calibration a hint
            from unhindered import eyegaze
            if eyegaze.model_path("face").exists():
                eyegaze.model_path("face").unlink()
            w.runner.engine.requests.append(("loupe", ""))
            end = time.monotonic() + 3                  # (taken by the app's timer: slower on a busy computer)
            while time.monotonic() < end and not notes:
                app.processEvents()
            assert notes and "calibration" in notes[-1] and w.rec_window is None, notes
            assert s.get("eye_lens") == "loupe2"
            app.processEvents()                         # bindings work on: frames and output given back
            assert w.runner.frame_hook is None and w.runner.on_target(), (w.runner.frame_hook is None, w.runner.on_target())
            notes.clear()
            s.set("ruler_follow", "eyes")               # the reading ruler following the eyes: the same
            s.set("ruler_on", True)
            end = time.monotonic() + 3
            while time.monotonic() < end and not notes:
                app.processEvents()
            assert notes and w.rec_window is None and w.runner.frame_hook is None and w.runner.on_target(), notes
            s.set("ruler_on", False)                    # switched on again: the same warning is not said again
            s.set("ruler_on", True)
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                app.processEvents()
            assert len(notes) == 1, notes
            s.set("ruler_on", False)
            s.set("ruler_follow", "pointer")
        finally:
            w.note = real_note
        from unhindered.ui import theme
        from unhindered.ui.badge import Badge
        w.badge = w.badge or Badge()
        shown, real_say = [], w.badge.say
        try:                                            # warnings kept in the window: nothing on top of other programs
            s.set("warnings_where", "app")
            w.badge.say = lambda *a, **k: shown.append(a)
            w.note("A test warning", theme.WARN)
            assert w.message_bar.isVisibleTo(w) and "A test warning" in w.message_text.text() and not shown, shown
            w.note("Copied: 3 words", theme.OK)        # (what the person asked for still shows where they are)
            assert w.message_text.text() == "A test warning" and shown and shown[-1][0] == "Copied: 3 words"
            click(w.message_bar, "✕")
            assert not w.message_bar.isVisibleTo(w)
            s.set("warnings_where", "everywhere")
            w.note("Another warning", theme.WARN)
            assert not w.message_bar.isVisibleTo(w)
            assert shown[-1][0] == "Another warning", shown
        finally:
            w.badge.say = real_say
            w.note = real_note
            s.set("eye_lens", "off")
        add_here(w, w.page("Magnifier"), "eye_loupe", "Frown_x3")
        assert any(b["action"] == "eye_loupe" for b in s.get("bindings"))
        mag = w.page("Magnifier")                       # without a calibration: says so, only Calibrate works
        w.open_page("Magnifier")
        app.processEvents()
        assert "Not calibrated" in mag.eye_state.text() and not mag.eye_buttons[2].isEnabled()
        from unhindered import eyegaze
        path = eyegaze.model_path(w.eye_method())
        import json
        import numpy as np

        def calibrated_with(camera):                    # (a calibration's own camera list, and its time, are shown)
            np.savez(path, info=json.dumps({"saved": "x", "cams": [], "models": [[str(camera), "both", 10.0]]}),
                     **{"%s|both|w" % camera: np.zeros((3, 2)), "%s|both|mu" % camera: np.zeros(2),
                        "%s|both|sd" % camera: np.ones(2)})
        try:
            calibrated_with(s.get("camera") + 1)        # made with another camera: says so, not "calibrated"
            mag.eye_status()
            assert "camera %d" % (s.get("camera") + 1) in mag.eye_state.text() and not mag.eye_buttons[2].isEnabled()
            calibrated_with(s.get("camera"))
            mag.eye_status()
            assert "calibrated (" in mag.eye_state.text() and mag.eye_buttons[2].isEnabled()
        finally:
            path.unlink()

    @step("save a text as audio (a sound file; a made-up voice engine)")
    def _():
        import types
        import wave
        from unhindered import speech
        fake = types.SimpleNamespace(generate=lambda text, sid=0, speed=1.0: types.SimpleNamespace(
            samples=[0.1] * 1600, sample_rate=16000))
        real_engine, speech.Speaker._engine = speech.Speaker._engine, lambda self, voice, calm=False: fake
        real_installed, speech.installed = speech.installed, lambda: ["fake-voice"]
        notes = []
        real_note, w.note = w.note, lambda text, colour: notes.append(text)
        out = Path(os.environ["XDG_DATA_HOME"]) / "saved.wav"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            w.save_audio("Eerste zin. Tweede zin.", str(out)).join(5)
            end = time.monotonic() + 1
            while time.monotonic() < end and not any("Saved as audio" in n for n in notes):
                app.processEvents()
            assert any("Saved as audio" in n for n in notes), notes
            with wave.open(str(out)) as f:          # two sentences of 0.1 s, each with a 0.25 s pause after
                assert f.getframerate() == 16000 and f.getnframes() == 2 * (1600 + 4000), f.getnframes()
            w.save_audio("   ", str(out))
            assert "Type or paste a text first." in notes
        finally:
            speech.Speaker._engine, speech.installed, w.note = real_engine, real_installed, real_note

    @step("mix-ups on the Reading page: found, and a click puts the other word in")
    def _():
        page = w.page("Reading")
        page.text.setPlainText("Their going home.")
        page.check_mixups()
        b = next(b for b in page.mixups.findChildren(QPushButton) if b.text().startswith("they're"))
        b.click()
        assert page.text.toPlainText() == "They're going home.", page.text.toPlainText()
        page.text.setPlainText("")

    @step("head calibration hands-free: holding still confirms a step (the ring fills), Esc saves nothing")
    def _():
        from unhindered import calibration
        from unhindered.ui import calibrate as calui
        real = (calibration.HoldStill.HOLD_S, calibration.HoldStill.MIN_STEP_S, calibration.HoldStill.STILL_DEG)
        calibration.HoldStill.HOLD_S, calibration.HoldStill.MIN_STEP_S = 0.3, 0.3
        calibration.HoldStill.STILL_DEG = 90.0                  # (the scripted face moves; here: always "still")
        before = (Path(os.environ["XDG_CONFIG_HOME"]) / "unhindered" / "calibration.toml")
        before = before.read_bytes() if before.exists() else None
        from unhindered.ui import badge
        real_say, said = badge.announce, []
        badge.announce = lambda widget, words, assertive=False: (said.append(words), real_say(widget, words, assertive))
        try:
            w.calibrate()
            end = time.monotonic() + 5
            while w.cal_window is None and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            cw = w.cal_window
            assert isinstance(cw, calui.CalibrationWindow), cw
            end = time.monotonic() + 5
            while cw.cal.i == 0 and time.monotonic() < end:       # the first step (the middle) confirms by itself
                app.processEvents()
                time.sleep(0.02)
            assert cw.cal.i >= 1 or cw.cal.mouth_step, (cw.cal.phase, cw.cal.i, cw.cal.msg)
            steps = [x for x in said if x.startswith("Calibration ")]   # (each step's instructions said once)
            assert len(steps) >= 2 and steps[0].startswith("Calibration 1/7") and len(set(steps)) == len(steps), said
            cw.grab()                                               # (paints, with the hold ring)
            from PySide6.QtGui import QKeyEvent
            from PySide6.QtCore import QEvent, Qt
            cw.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
            app.processEvents()
            assert w.cal_window is None
            after = (Path(os.environ["XDG_CONFIG_HOME"]) / "unhindered" / "calibration.toml")
            assert (after.read_bytes() if after.exists() else None) == before, "Esc saved a calibration"
        finally:
            badge.announce = real_say
            (calibration.HoldStill.HOLD_S, calibration.HoldStill.MIN_STEP_S,
             calibration.HoldStill.STILL_DEG) = real

    @step("search on the Bindings page: by name, gesture or action")
    def _():
        page = w.page("Bindings")
        w.open_page("Bindings")
        from unhindered.bindings import action_name
        want = page.rows[0]["action"]
        page.search_box.setText(action_name(want).lower())
        shown = [r for r in range(page.table.rowCount()) if not page.table.isRowHidden(r)]
        assert 0 in shown, shown                        # (the row whose action was searched for)
        assert len(shown) < page.table.rowCount() or all(b["action"] == want for b in page.rows)
        page.search_box.setText("zzz nothing")
        assert all(page.table.isRowHidden(r) for r in range(page.table.rowCount()))
        page.search_box.setText("")
        assert not any(page.table.isRowHidden(r) for r in range(page.table.rowCount()))
        for _ in range(3):
            app.processEvents()                         # (the rows laid out again)

    @step("search for any setting from the header (every page, every word)")
    def _():
        w.open_page("Live")
        box = w.search
        box.setFocus()
        t = time.perf_counter()
        box.setText("reverse left")
        box.textEdited.emit("reverse left")
        took = time.perf_counter() - t
        assert box.found and box.found[0][1] == "Mouse", [f[0] for f in box.found]
        print("SEARCH index + search %.0f ms, %d settings" % (took * 1000, len(box.entries)))
        names = [e[0] for e in box.entries]     # settings only: no binding row, controller part or search field
        assert not [n for n in names if n.startswith(("Edit: ", "Remove: ")) or "do the gesture for it now" in n
                    or n.startswith("Search ") or n.startswith("Clear the search")], [n for n in names if "Edit:" in n]
        assert any(n.startswith("Add a binding") for n in names)
        assert not [n for n in names if " take part — " in n], [n for n in names if " take part — " in n]
        if os.environ.get("DUMP_INDEX"):
            open(os.environ["DUMP_INDEX"], "w").write("\n".join(names))
        assert took < 1.5, took
        box._go(box.found[0])
        for _ in range(5):
            app.processEvents()
        assert w.stack.currentWidget() is w.page("Mouse") and box.last_found.hasFocus()
        box.setText("zzqq nothing")
        box.textEdited.emit("zzqq nothing")
        assert box.found == [] and box.model.stringList() == ["No setting found"]
        # the marker sheet is found with the head pointer and face expressions off (it was on the Head page, which
        # leaves the menu with the head pointer)
        was = s.get("features")
        s.set("features", '{"head_pointer": "off", "face": "off"}')
        try:
            box.setFocus()
            box.setText("marker sheet")
            box.textEdited.emit("marker sheet")
            assert box.found and box.found[0][1] == "Markers", box.found
        finally:
            s.set("features", was)

    @step("search on the Test and Maps pages")
    def _():
        from PySide6.QtWidgets import QLineEdit
        w.open_page("Test")
        test = w.page("Test")
        box = [f for f in test.findChildren(QLineEdit) if f.placeholderText().startswith("Search")][0]
        box.setText("wink")
        app.processEvents()
        shown = [n for box, n, _ in test.face_boxes if box.isVisibleTo(test)]
        assert shown == ["Wink_Left", "Wink_Right"], shown
        box.setText("puff")                                   # the ones not built yet too (experimental: on)
        app.processEvents()
        assert test.exp_card.isVisibleTo(test) and any(box.isVisibleTo(test) for box, _, _ in test.exp_boxes)
        box.setText("")
        w.open_page("Maps")
        maps = w.page("Maps")
        until = time.monotonic() + 10
        while (maps.zones.building or maps.zones.stale) and time.monotonic() < until:   # (tiles are made in steps)
            app.processEvents()
        field = [f for f in maps.findChildren(QLineEdit) if f.placeholderText().startswith("Search")][0]
        field.setText("smile")
        app.processEvents()
        names = [g for cell, (g, _) in zip(maps.zones.cells, maps.zones.names) if cell.isVisibleTo(maps)]
        assert names and all("Smile" in g for g in names), names
        field.setText("")

    @step("a new voice command appears in the bindings' trigger lists")
    def _():
        from unhindered import voice
        folder = voice.PATH
        folder.mkdir(parents=True, exist_ok=True)
        meta = folder / "commands.json"
        old = meta.read_text() if meta.exists() else None
        known = json.loads(old) if old else {}
        known["piewpiew"] = {"label": "piewpiew", "takes": 0, "file": "piewpiew"}
        meta.write_text(json.dumps(known))
        try:
            w.open_page("Voice")
            app.processEvents()
            w.open_page("Bindings")
            app.processEvents()
            assert "piewpiew" in w.page("Bindings").voice_names, w.page("Bindings").voice_names
        finally:
            meta.write_text(old) if old is not None else meta.unlink()

    @step("the camera picture goes to the virtual camera")
    def _():
        sent, blanks = [], []

        class FakeCam:
            def __init__(self, device): self.device = device
            def write(self, frame): sent.append((frame.shape, int(frame[-20:].max()), frame is FakeTracker.last.frame))
            def blank(self): blanks.append(1)
            def close(self): pass
        real = virtualcam.find_device, virtualcam.VirtualCamera
        virtualcam.find_device, virtualcam.VirtualCamera = (lambda *a: "/dev/fake"), FakeCam
        try:
            s.set("vcam_mesh", True)
            s.set("virtual_camera_captions", True)
            s.set("virtual_camera", "on")
            end = time.monotonic() + 3.0
            while time.monotonic() < end and len(sent) < 5:
                app.processEvents()
                time.sleep(0.02)
            assert len(sent) >= 5 and w.runner.vcam_state == "sending", (len(sent), w.runner.vcam_state)
            end = time.monotonic() + 6.0            # the scripted face kisses every 4 s: its name as subtitles
            while time.monotonic() < end and not any(bright > 200 for _, bright, _ in sent):
                app.processEvents()
                time.sleep(0.02)
            assert any(bright > 200 for _, bright, _ in sent), "no subtitles in the sent picture"
            # every demo part off: a normal webcam, the camera picture passed on as it is
            for key in ("vcam_mesh", "vcam_hands", "virtual_camera_captions"):
                s.set(key, False)
            sent.clear()
            end = time.monotonic() + 2.0
            while time.monotonic() < end and len(sent) < 5:
                app.processEvents()
                time.sleep(0.02)
            assert sent and all(same for _, _, same in sent[1:]), "the plain webcam picture was changed"
            s.set("vcam_mask", "cat")           # a face mask: drawn on a copy, never on the camera's own picture
            sent.clear()
            end = time.monotonic() + 3.0
            while time.monotonic() < end and not (len(sent) > 3 and not any(same for _, _, same in sent[-3:])):
                app.processEvents()
                time.sleep(0.02)
            assert len(sent) > 3 and not any(same for _, _, same in sent[-3:]), "the mask did not reach the webcam"
            assert FakeTracker.last.frame.max() == 0, "the mask was drawn on the camera's own picture"
            s.set("vcam_mask", "")
            s.set("virtual_camera", "off")
            end = time.monotonic() + 1.0
            while time.monotonic() < end and not blanks:
                app.processEvents()
                time.sleep(0.02)
            assert blanks, "no dark frame when switched off"
        finally:
            virtualcam.find_device, virtualcam.VirtualCamera = real

    @step("beta shown while the version is a beta")
    def _():
        from PySide6.QtWidgets import QLabel
        from unhindered import BETA
        has = any(l.text() == "BETA" for l in w.findChildren(QLabel))
        assert BETA == ("beta" in w.windowTitle()) == has, (BETA, w.windowTitle(), has)

    @step("dictation writes into the other program")
    def _():
        from unhindered import dictation

        class FakeDictation:
            def __init__(self, device=None, model=None, language="", listener=None, default_language="nl"):
                self.recording = self.working = False
                self.model, self.language, self.device, self.error, self.text = "base", "", None, None, None
                self.listener, self.result, self.level, self.last_text = listener, None, 0.01, ""
                self.stop_after, self.wants_stop = None, False

            def toggle(self):
                self.recording = not self.recording
                if not self.recording:
                    self.text, self.result = "Dit is gedicteerd.", "text"
                    self.last_text = self.text

            def done(self):
                t, self.text = self.text, None
                return t
        dictation.Dictation = FakeDictation
        from unhindered import system
        focus, raised = ["window A"], []                # dictation starts in A; then the focus moves to B
        real_focus, real_raise = system.focused_window, system.activate_window
        system.focused_window = lambda run=None: focus[0]
        system.activate_window = lambda win, run=None: raised.append(win) or True
        app.clipboard().setText("al op het klembord")
        click(w.page("Reading"), "Dictate")
        focus[0] = "window B"
        for _ in range(3):
            app.processEvents()
            time.sleep(0.05)
        assert w.badge is not None and w.badge.isVisible() and "Listening" in w.badge.text() \
            and "▮" in w.badge.text(), "no badge with the sound level: %r" % (w.badge and w.badge.text())
        click(w.page("Reading"), "Dictate")
        end = time.monotonic() + 8              # (refocus, paste, clipboard back: ~0.75 s, longer on a slow computer)
        while time.monotonic() < end and not (pasted and app.clipboard().text() == "al op het klembord"):
            app.processEvents()
            time.sleep(0.01)
        system.focused_window, system.activate_window = real_focus, real_raise
        assert raised == ["window A"], raised          # the window it started in got the keyboard back first
        assert pasted and pasted[-1] == "Dit is gedicteerd. ", pasted
        assert app.clipboard().text() == "al op het klembord", app.clipboard().text()
        assert w.badge.isVisible() and "Dit is gedicteerd." in w.badge.text(), w.badge.text()   # what it wrote
        s.set("dictate_stop_silence", 1.5)             # stops on silence: the setting reaches it, the window stops it
        n = len(pasted)
        system.focused_window, system.activate_window = (lambda run=None: "window A"), (lambda win, run=None: True)
        try:
            click(w.page("Reading"), "Dictate")
            assert w.dictation.recording and w.dictation.stop_after == 1.5, w.dictation.stop_after
            w.dictation.wants_stop = True               # (what the sound thread sets after 1.5 s of silence)
            end = time.monotonic() + 1.5
            while time.monotonic() < end and len(pasted) == n:
                app.processEvents()
            assert not w.dictation.recording and len(pasted) > n, pasted
        finally:
            system.focused_window, system.activate_window = real_focus, real_raise
            s.set("dictate_stop_silence", 0.0)

    @step("every card about bindings has one button to add one; its list switches, changes and removes them")
    def _():
        before = list(s.get("bindings"))
        s.set("bindings", [b for b in before if b["action"] not in ("read_aloud", "dictate", "spell_selection")])
        reading, aids = w.page("Reading"), w.page("Magnifier")
        add_here(w, reading, "read_aloud", "Kiss_x2")
        add_here(w, reading, "read_aloud", "Kiss_x3", lambda d: d.picker.set_action("spell_selection", ""))
        add_here(w, reading, "dictate", "Smile_x2")
        for name in ("Reading", "Magnifier", "Mouse", "Camerapad", "Voice", "Bindings"):      # (no suggestions)
            left = [b.text() for b in w.page(name).findChildren(QPushButton) if b.text().startswith("+ ")
                    and b.window() is w]         # (the edit window has its own: "+ and…")
            assert not left, (name, left)
        from unhindered.screenreader import pad_name
        from unhindered import pads
        other = "Orca" if pad_name() == "NVDA" else "NVDA"      # (only this system's pad is offered; on Windows the
        #                                                          NVDA pad also drives Narrator)
        assert not [b for b in w.page("Magnifier").findChildren(QPushButton) if other in b.text()]
        offered = pads.offered(pads.load())
        assert pad_name() in offered and other not in offered and other in pads.offered(pads.load(), other), offered
        w.open_page("Magnifier")
        add_here(w, aids, "pad", "Brows_Up_x3")
        from PySide6.QtWidgets import QDialog
        from unhindered.ui import bindingedit as be
        real, be.BindingEditor.exec = be.BindingEditor.exec, lambda d: (d.count.setValue(4), QDialog.Accepted)[1]
        try:                                    # changed in the list on that same page
            edit = [b for b in aids.findChildren(QPushButton) if b.accessibleName().startswith("Edit: ")
                    and b.isVisibleTo(aids) and "3" in b.accessibleName()][-1]
            edit.click()
            app.processEvents()
            assert s.get("bindings")[-1]["trigger"] == "Brows_Up_x4", s.get("bindings")[-1]
            be.BindingEditor.exec = lambda d: (d.count.setValue(3), QDialog.Accepted)[1]
            [b for b in aids.findChildren(QPushButton) if b.accessibleName().startswith("Edit: ")
             and b.isVisibleTo(aids) and "4" in b.accessibleName()][-1].click()
        finally:
            be.BindingEditor.exec = real
        pads_bound = [b for b in s.get("bindings") if b["action"] == "pad" and b["keys"] == pad_name()]
        assert len(pads_bound) == 1 and pads_bound[0]["trigger"] == "Brows_Up_x3", pads_bound
        made = {(b["trigger"], b["action"]) for b in s.get("bindings")}
        assert {("Kiss_x2", "read_aloud"), ("Kiss_x3", "spell_selection"), ("Smile_x2", "dictate")} <= made, made
        assert all(isinstance(b["trigger"], str) for b in s.get("bindings"))
        s.set("bindings", before + [dict(before[0], trigger=False)] if before else [])
        assert all(isinstance(b["trigger"], str) for b in s.get("bindings"))   # an invalid one never gets in
        s.set("bindings", before)

    @step("light and dark: the button at the top changes every window at once, and back")
    def _():
        from unhindered.ui import theme
        from PySide6.QtWidgets import QLabel

        def baked(colours):                     # colours widgets were given: their own style sheets and words
            return [(type(x).__name__, x.objectName(), c) for x in app.allWidgets() for c in colours
                    if c in x.styleSheet() or isinstance(x, QLabel) and c in x.text()]
        assert s.get("look") == "dark" and w.look_btn.text() == "Light mode"
        before = sorted(baked(theme._in_use().values()))
        assert len(before) > 20, len(before)
        dark = theme._in_use()
        w.look_btn.click()
        assert s.get("look") == "light" and w.look_btn.text() == "Dark mode" and theme.LOOK == "light"
        assert "#eef1f4" in app.styleSheet() and app.palette().window().color().name() == "#eef1f4"
        assert not baked(set(dark.values()) - set(theme._in_use().values())), "still dark"
        w.nav.setFocus()
        app.processEvents()
        side = w.nav.grab().toImage()           # (with the keyboard focus only the item changes, not the whole menu)
        assert side.pixelColor(side.width() // 2, 3).name() == theme.PANEL, side.pixelColor(side.width() // 2, 3).name()
        w.look_btn.click()
        after = sorted(baked(theme._in_use().values()))
        assert after == before, (set(after) ^ set(before), len(before), len(after))
        s.set("palette", "colour-blind")
        assert theme.OK == theme.PALETTES["colour-blind"][0] and not baked([dark["OK"], dark["WARN"], dark["BAD"]])
        s.set("palette", "standard")
        assert theme._in_use() == dark

    @step("text size and letter spacing; pages fit a 1280 x 860 window at 1x, 1.5x and 2x text")
    def _():
        def text_now():                         # (applied once the settings settle: now, for the check)
            assert w._text_later.isActive()
            w._text_later.stop()
            w._apply_text()
        s.set("text_scale", 1.4)
        s.set("text_spacing", 10)
        assert "font-size: 10.0pt" in app.styleSheet()         # (not yet: a dragged slider applies once, settled)
        text_now()
        assert "font-size: 14.0pt" in app.styleSheet(), app.styleSheet()[:200]     # 10 pt text x 1.4
        from unhindered.i18n import tr
        assert w.busy.last_announcement == tr("Changing the text size…"), w.busy.last_announcement
        assert not w.busy.tasks                 # (done: it hides itself after its minimum time)
        assert abs(app.font().letterSpacing() - 110.0) < 0.01, app.font().letterSpacing()
        # pages in a 1280 x 860 window (a real one: the check's screen is 1920 x 1080): at normal, 1.5x and 2x text
        # nothing may scroll sideways
        s.set("text_spacing", 0)
        text_now()
        w.resize(1280, 860)
        wide = []
        for scale, name, page in [(sc, n, p) for sc in (1.0, 1.5, 2.0) for n, p in w.pages]:
            s.set("text_scale", scale)
            if w._text_later.isActive():
                text_now()
            w.open_page(name)
            for _ in range(4):
                app.processEvents()
            over = page.horizontalScrollBar().maximum() if hasattr(page, "horizontalScrollBar") else 0
            if over > 0:
                from PySide6.QtWidgets import QWidget
                inner = page.widget()
                culprits = sorted(((c.minimumSizeHint().width(), type(c).__name__,
                                    (getattr(c, "text", lambda: "")() or c.accessibleName())[:50])
                                   for c in inner.findChildren(QWidget) if c.isVisibleTo(inner)
                                   and c.minimumSizeHint().width() > page.viewport().width() * 0.6), reverse=True)[:3]
                wide.append("%s@%gx" % (name, scale))
                print("WIDE %s at %gx: %d px too wide; %s" % (name, scale, over, culprits))
        assert not wide, "pages scroll sideways: %s (see WIDE)" % wide
        s.set("text_scale", 1.0)
        s.set("text_spacing", 0)
        text_now()

    @step("camera in use: try again, or choose another camera")
    def _():
        from PySide6.QtCore import Qt

        def press(text):                        # (a person pressing a button of the box that is showing)
            box = w.camera_box
            assert box.isVisible() and box.windowModality() == Qt.WindowModal, box.windowModality()
            next(b for b in box.buttons() if b.text() == text).click()
            app.processEvents()
        started = []
        real_start = w.start
        try:
            w.open_page("Live")
            w._status("error: camera 3 could not be opened (in use by cheese, process 4321)")
            press("Choose another camera")
            assert w.stack.currentWidget() is w.page("General")
            w.start = lambda: started.append(1)
            running, w.runner = w.runner, None
            w._status("error: camera 3 could not be opened (covered or in use?)")
            press("Try again")
            end = time.monotonic() + 1
            while not started and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert started == [1], started
            was = s.get("camera")                # another camera chosen after a failed start: it starts again
            w._status("error: camera 3 could not be opened (covered or in use?)")
            w.camera_box.close()
            s.set("camera", 2)
            end = time.monotonic() + 1.5
            while len(started) < 2 and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert started == [1, 1], started
            w.runner = running                   # running, the error shown while the tracker ends, then it has
            w._show_state("running")             # ended: the button offers Start
            w._show_state("error: camera 3 could not be opened")
            w.runner = None
            w._show_state("error: camera 3 could not be opened")
            assert w.start_btn.text() == "Start", w.start_btn.text()
            s.set("camera", was)
            w.runner = running
            w.camera_box = None                 # while the setup wizard is open: it says so itself, no box over it
            from unhindered.ui.features import Wizard
            w.wizard = Wizard(w, s)
            try:
                w._status("error: camera 0 could not be opened (covered or in use?)")
                assert w.camera_box is None and w.wizard.no_camera and w.wizard.step != "head", w.wizard.step
                assert "camera does not work" in w.wizard.camera_note.text() and "))" not in w.wizard.camera_note.text()
            finally:
                w.wizard.done(0)
                w.wizard = None
        finally:
            w.start = real_start

    @step("a slow computer gets the hint to use the old-or-slow setting, once")
    def _():
        import collections
        tracker = w.runner.engine.tracker
        tracker = getattr(tracker, "main", tracker)
        notes = []
        real_note = w.note
        w.note = lambda text, colour: notes.append(text)
        try:
            s.set("perf_hint_done", False)
            tracker.work_ms = collections.deque([14.0] * 300, maxlen=300)     # (this laptop: 11-18 ms)
            w._slow_hint()
            assert notes == [] and not s.get("perf_hint_done")
            tracker.work_ms = collections.deque([45.0] * 300, maxlen=300)     # an old computer
            w._slow_hint()
            w._slow_hint()
            assert len(notes) == 1 and "45 ms" in notes[0] and s.get("perf_hint_done"), notes
        finally:
            w.note = real_note
            tracker.work_ms = collections.deque(maxlen=300)

    @step("exporting recordings to share leaves the settings, note and git info out")
    def _():
        import zipfile
        from unhindered import collect
        from unhindered.ui import supportpage
        d = collect.SESSIONS / "20261022-120000"
        d.mkdir(parents=True, exist_ok=True)
        (d / "meta.json").write_text(json.dumps({"protocol": "face", "posture": {"where": "desk"},
                                                 "config": {"pads": "secret pad commands"}, "note": "my note",
                                                 "git": "abc123", "screen": [1920, 1080]}))
        np.savez_compressed(d / "frames.npz", t=np.arange(3.0))
        (d / "video.avi").write_bytes(b"not exported")
        page = next(p for _, p in w.pages if isinstance(p, supportpage.SupportPage))
        page._fill()
        page.recs.selectAll()
        out = Path(os.environ["XDG_DATA_HOME"]) / "export-test.zip"
        real = (supportpage.consent, supportpage.QFileDialog.getSaveFileName)
        supportpage.consent = lambda parent: True
        supportpage.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), ""))
        try:
            page._export()
        finally:
            supportpage.consent, supportpage.QFileDialog.getSaveFileName = real
        with zipfile.ZipFile(out) as z:
            names = set(z.namelist())
            meta = json.loads(z.read("20261022-120000/meta.json"))
        assert "20261022-120000/frames.npz" in names and not any(n.endswith(".avi") for n in names), names
        assert not {"config", "note", "git"} & set(meta) and meta["posture"] == {"where": "desk"}, meta

    @step("tracking on and off is told to screen readers")
    def _():
        w.last_announcement = None
        was = w.runner.on_target()
        w.runner.set_on(not was)
        end = time.monotonic() + 2
        while w.last_announcement is None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        assert w.last_announcement in ("tracking ON", "tracking OFF"), w.last_announcement
        w.runner.set_on(was)

    @step("no two things share a place in a card (nothing drawn over a row's name)")
    def _():
        from PySide6.QtWidgets import QGridLayout
        clashes = []
        for name, page in w.pages:
            for grid in page.findChildren(QGridLayout):
                taken = {}
                for i in range(grid.count()):
                    item = grid.itemAt(i)
                    if item.widget() is None or item.widget().isHidden():
                        continue
                    r, c, rs, cs = grid.getItemPosition(i)
                    for rr in range(r, r + rs):
                        for cc in range(c, c + cs):
                            if (rr, cc) in taken:
                                clashes.append("%s: %s over %s" % (name, type(item.widget()).__name__,
                                                                   taken[(rr, cc)]))
                            taken[(rr, cc)] = type(item.widget()).__name__
        assert not clashes, clashes[:20]

    @step("every control has a name a screen reader can say")
    def _():
        from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit,
                                       QPlainTextEdit, QWidget)
        from PySide6.QtGui import QAccessible
        kinds = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit)

        def said(c):                            # the name Qt gives a screen reader (also from a buddy label)
            a = QAccessible.queryAccessibleInterface(c)
            return (a.text(QAccessible.Name) if a is not None else "") or c.accessibleName()
        from PySide6.QtWidgets import QLabel
        buddies = {id(lb.buddy()) for lb in w.findChildren(QLabel) if lb.buddy() is not None}
        heads = [lb for lb in w.page("General").findChildren(QLabel) if lb.objectName() in ("title", "cardtitle")]
        assert len(heads) > 3 and all(QAccessible.queryAccessibleInterface(lb).role() == QAccessible.Role.Heading
                                      and QAccessible.queryAccessibleInterface(lb).text(QAccessible.Name) == lb.text()
                                      for lb in heads), "page and card titles are headings"
        plain = w.page("General").findChildren(QLabel)[-1]
        assert plain.objectName() not in ("title", "cardtitle")
        assert QAccessible.queryAccessibleInterface(plain).role() != QAccessible.Role.Heading
        missing = []
        for name, page in list(w.pages) + [("header", w.header)]:
            for c in page.findChildren(QWidget):
                if isinstance(c, QComboBox) and not c.isEditable() and not c.accessibleName().strip() \
                        and id(c) not in buddies:   # (unnamed, Qt gives the shown choice as the name: "Default")
                    missing.append("%s: QComboBox without a name, read as %r" % (name, c.currentText()[:30]))
                    continue
                if not isinstance(c, kinds) or said(c).strip():
                    continue
                if isinstance(c, QLineEdit) and isinstance(c.parent(), QComboBox):
                    continue                    # (an editable dropdown's text field: the dropdown has the name)
                if isinstance(c, QAbstractButton) and c.text().strip():
                    continue                    # (a button with text: that is its name)
                if type(c).__name__ in ("QScrollBar",) or c.objectName().startswith("qt_"):
                    continue                    # (Qt's own parts, e.g. a spin box's text field)
                hint = getattr(c, "placeholderText", lambda: "")() or c.toolTip() or c.objectName() or ""
                missing.append("%s: %s in %s %s" % (name, type(c).__name__, type(c.parent()).__name__, hint[:40]))
        import re as _re
        for name, page in list(w.pages) + [("header", w.header)]:     # label in name (WCAG 2.5.3): the words a
            for c in page.findChildren(QAbstractButton):               # button shows are in what is said for it, so
                shown = " ".join(_re.sub(r"[…&]|^[^\w]+|[^\w)]+$", "", c.text()).split())   # "click Record" by voice
                if shown and any(ch.isalpha() for ch in shown) and shown.lower() not in " ".join(said(c).lower().split()):
                    missing.append("%s: %s shows %r but is called %r" % (name, type(c).__name__, shown[:40],
                                                                        said(c)[:60]))
        for m in missing:
            print("A11Y", m)
        w.open_page("Reading")                  # the page area is named after the page shown (not "layered pane")
        app.processEvents()
        from unhindered.i18n import tr
        if w.stack.accessibleName() != tr("Reading & writing"):
            missing.append("the page area is named %r" % w.stack.accessibleName())
            print("A11Y", missing[-1])
        print("A11Y_MISSING", len(missing))

    @step("keyboard: Tab goes through each page's controls in reading order")
    def _():
        from PySide6.QtCore import QPoint, Qt
        for name, page in w.pages:
            w.open_page(name)
            end = time.monotonic() + 0.3               # (the order is set shortly after a page shows)
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            seen, order, c = set(), [], page.nextInFocusChain()
            while c is not None and c is not page and id(c) not in seen:
                seen.add(id(c))
                if page.isAncestorOf(c) and c.isVisibleTo(page) and c.isEnabled() and c.focusPolicy() & Qt.TabFocus:
                    order.append(c)
                c = c.nextInFocusChain()
            pos = [(c.mapTo(page, QPoint(0, 0)), c) for c in order]
            back = [(a[1], b[1]) for a, b in zip(pos, pos[1:]) if b[0].y() < a[0].y() - 12]
            for a, b in back:
                print("TABORDER %s: %s %s (%d,%d) -> %s %s (%d,%d)" % (
                    name, type(a).__name__, (a.accessibleName() or getattr(a, "text", lambda: "")())[:30],
                    a.mapTo(page, QPoint(0, 0)).x(), a.mapTo(page, QPoint(0, 0)).y(), type(b).__name__,
                    (b.accessibleName() or getattr(b, "text", lambda: "")())[:30], b.mapTo(page, QPoint(0, 0)).x(),
                    b.mapTo(page, QPoint(0, 0)).y()))
            assert not back, "%s: Tab jumps back up the page (see TABORDER)" % name

    @step("keyboard: F6 between the menu and the page, Ctrl+Page Down / Up through the pages; the Bindings table "
          "has three Tab stops a row")
    def _():
        from PySide6.QtWidgets import QCheckBox, QWidget
        from PySide6.QtCore import Qt
        w.open_page("Reading")
        w.nav.setFocus()
        app.processEvents()
        w.focus_switch()
        app.processEvents()
        page = w.page("Reading")
        assert page.isAncestorOf(w.focusWidget()), w.focusWidget()
        w.focus_switch()
        assert w.focusWidget() is w.nav
        w.page_step(1)
        assert w.stack.currentWidget() is not page
        w.page_step(-1)
        assert w.stack.currentWidget() is page
        w.open_page("Bindings")
        table = w.page("Bindings").table
        cells = [table.cellWidget(0, c) for c in range(table.columnCount())]
        tab = [x for cell in cells if cell is not None for x in [cell, *cell.findChildren(QWidget)]
               if x.focusPolicy() & Qt.TabFocus and x.isEnabled() and x.window() is w]   # (not a popup)
        assert len(tab) == 4, [type(x).__name__ for x in tab]          # on/off, Edit, Copy, remove
        assert all(cells[c].findChild(QPushButton).focusPolicy() == Qt.ClickFocus for c in (2, 3))    # do and act:
        #                                                                         the mouse here, the keyboard in Edit
        assert all(c.focusPolicy() == Qt.ClickFocus for cell in cells[4:8] for c in cell.findChildren(QCheckBox))

    @step("hands-free: every control is at least 24 x 24 px to point at (WCAG 2.2 target size)")
    def _():
        from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit,
                                       QWidget)
        kinds = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit)
        small = {}
        for name, page in w.pages:
            w.open_page(name)
            app.processEvents()
            for c in page.findChildren(QWidget):
                if not isinstance(c, kinds) or not c.isVisibleTo(page) or c.window() is not w:
                    continue
                if isinstance(c, QLineEdit) and isinstance(c.parent(), (QComboBox, QAbstractSpinBox)):
                    continue
                if type(c).__name__ == "QScrollBar":
                    continue
                if c.width() < 24 or c.height() < 24:
                    key = (name, type(c).__name__, c.width(), c.height())
                    small.setdefault(key, (c.accessibleName() or getattr(c, "text", lambda: "")())[:30])
        for (name, kind, wd, ht), label in sorted(small.items()):
            print("SMALL %s: %s %dx%d %s" % (name, kind, wd, ht, label))
        assert not small, "controls smaller than 24 px (see SMALL)"

    @step("no face found: the Live page card with the alternatives; said once when none was ever seen")
    def _():
        notes = []
        real_note, w.note = w.note, lambda text, colour: notes.append(text)
        try:
            w._no_face(None)                            # (a fresh tracker run)
            w._no_face({"face": False})
            w.no_face.since -= w.no_face.NEVER_S + 1    # no face since the start, for longer than NEVER_S
            w._no_face({"face": False})
            page = w.page("Live")
            assert not page.no_face.isHidden() and "has not seen a face" in page.no_face_text.text()
            assert len(notes) == 1 and notes[0].endswith("?"), notes
            w._no_face({"face": False})
            assert len(notes) == 1, notes               # said once per run
            w.open_page("Live")
            click(page, "Hand gestures")                # the alternatives are a click away
            assert w.stack.currentWidget() is w.page("Camerapad"), w.nav.currentItem().text()
            w._no_face({"face": True})                  # the face is back: the card goes
            assert page.no_face.isHidden()
            w._no_face({"face": False})
            w.no_face.since -= w.no_face.LOST_S + 1     # seen before, then gone: the card, no note (away)
            w._no_face({"face": False})
            assert not page.no_face.isHidden() and "away" in page.no_face_text.text() and len(notes) == 1
            s.set("head_source", "marker")              # the marker as the pointer: no face needed, nothing said
            w._no_face({"face": False})
            assert page.no_face.isHidden()
            s.set("head_source", "face")
            w._no_face({"face": True})
        finally:
            w.note = real_note

    @step("the menu holds no hidden rows (a screen reader names the wrong page then); an open pad survives the Test page")
    def _():
        from unhindered import abilities, pads
        nav, old = w.nav, s.get("features")
        names = lambda: [nav.item(r).data(Qt.AccessibleTextRole) for r in range(nav.count())]      # noqa: E731
        every = names()
        w.open_page("Mouse")
        try:
            s.set("features", json.dumps({"head_pointer": "off", "voice": "off", "markers": "off", "hands": "off"}))
            assert not any(nav.item(r).isHidden() for r in range(nav.count()))
            gone = [n for n in every if n is not None and n not in names()]
            assert {"Voice", "Printed markers"} <= set(gone), gone
            assert nav.currentItem().data(Qt.AccessibleTextRole) == "Mouse", nav.currentItem().text()
            assert w.stack.currentWidget() is w.page("Mouse")
            assert len([n for n in names() if n is None]) == 3, names()         # (the section titles)
            hide = abilities.hidden_pages(s.cfg)
            assert [n for n, _ in w.visible_pages()] == [n for n, _ in w.pages if n not in hide]
            for r in range(nav.count()):        # every row opens its own page
                if nav.item(r).data(Qt.UserRole) is not None:
                    nav.setCurrentRow(r)
                    assert w.stack.accessibleName() == names()[r], (w.stack.accessibleName(), names()[r])
        finally:
            s.set("features", old)
        assert names() == every
        w.open_page("Live")
        if w.runner is None:                    # (an earlier step stopped the tracker)
            w.start()
        end = time.monotonic() + 15
        while time.monotonic() < end and (w.runner is None or w.runner.engine is None):
            settle(0.05)
        eng, was = w.runner.engine, w.runner.on_target()
        w.runner.set_on(True)
        settle(0.2)
        eng.pad_in = pads.Debounce()
        eng.pad = pads.PadState(dict(pads.BUILTIN["Numbers"], select=["Wink_Left"]), eng.clock())   # (not the kiss: the face here does it)
        w.open_page("Test")                     # (passed on the way through the menu, steering with that pad)
        settle(0.4)
        assert eng.pad is not None and eng.on and w.page("Test").dry.isChecked()
        eng.pad = None                          # closed: now nothing is clicked or moved here
        settle(0.4)
        assert not eng.on
        w.open_page("Live")
        settle(0.2)
        assert eng.on
        w.runner.set_on(was)

    @step("features switched off: the Bindings page says which bindings do nothing; hand-only parts hide")
    def _():
        from unhindered import abilities
        from unhindered.bindings import binding
        before_b, before_f = s.get("bindings"), s.get("features")
        try:
            s.set("bindings", list(before_b) + [binding("Kiss", "left_tap")])
            s.set("features", abilities.dump({"face": "off"}))
            w.open_page("Bindings")
            app.processEvents()
            text = w.page("Bindings").warn.text()
            assert "Face expressions are switched off" in text and not w.page("Bindings").warn_box.isHidden(), text
        finally:
            s.set("features", before_f)
            s.set("bindings", before_b)
        w.open_page("Live")
        w.open_page("Bindings")
        assert "Face expressions are switched off" not in w.page("Bindings").warn.text()
        pad = w.page("Camerapad")                       # hand gestures off: the hand-only parts hide, a note says so
        feats = w.page("Features")                      # (how many hands: on the Features page, under hand gestures)
        assert pad.hands_off.isHidden() and feats.hand_count.isEnabled()
        s.set("features", abilities.dump({"hands": "off"}))
        assert pad.zone_card.isHidden() and not pad.hands_off.isHidden()
        assert not feats.hand_count.isEnabled()
        s.set("features", before_f)
        assert pad.hands_off.isHidden()
        # reading support off: nothing watches the typing; visual aids off: the ruler and the colour filter go
        before_p, before_r = s.get("predict_anywhere"), s.get("ruler_on")
        try:
            s.set("predict_anywhere", True)
            s.set("ruler_on", True)
            assert w.predict_watch is not None and w.ruler.timer.isActive()
            s.set("features", abilities.dump({"reading": "off", "accessibility": "off"}))
            assert w.predict_watch is None and getattr(w, "key_typing", None) is None, "typing still watched"
            assert not w.ruler.timer.isActive() and w.ruler.view.isHidden()
            s.set("features", before_f)
            assert w.predict_watch is not None and w.ruler.timer.isActive()
        finally:
            s.set("features", before_f)
            s.set("predict_anywhere", before_p)
            s.set("ruler_on", before_r)

    @step("exploring a window: steps said and framed, pressed, the pointer put on it; one step at a time")
    def _():
        from unhindered import explore
        heard, acted = [], []

        class Tree:                             # (a made-up window: never the desktop's)
            kids = {"W": ["OK", "Cancel"]}
            root = lambda self, focus: ("W", "OK")                                  # noqa: E731
            parent = lambda self, e: "W" if e != "W" else None                      # noqa: E731
            first = lambda self, e: (self.kids.get(e) or [None])[0]                 # noqa: E731
            last = lambda self, e: (self.kids.get(e) or [None])[-1]                 # noqa: E731
            next = lambda self, e: "Cancel" if e == "OK" else None                  # noqa: E731
            prev = lambda self, e: "OK" if e == "Cancel" else None                  # noqa: E731
            same = lambda self, a, b: a == b                                        # noqa: E731
            info = lambda self, e: {"name": e, "role": "button"}                    # noqa: E731
            act = lambda self, e: acted.append(e) or "pressed"                      # noqa: E731
            focus = lambda self, e: True                                            # noqa: E731
            rect = lambda self, e: (400, 300, 80, 30) if e == "Cancel" else (300, 300, 80, 30)   # noqa: E731
        real = w.read_aloud
        w.read_aloud = lambda text, **k: heard.append(text)
        watch = w.cursor_watch
        try:
            w.cursor_watch = types.SimpleNamespace(focused=(":1.9", "/a/ok"), address="x")
            w.walk = explore.Walk(Tree())
            for way in ("here", "next", "next", "activate", "pointer"):
                w.explore(way)
                end = time.monotonic() + 3
                while w._exploring and time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.01)
            assert heard == ["OK, button", "Cancel, button", "end of the window. Cancel, button", "pressed",
                             "Cancel, button"], heard
            assert acted == ["Cancel"] and w.explore_light.isVisible() and w.explore_light.boxes_at
            from unhindered.ui import explorelist
            Tree.kind = lambda self, e: "button" if e != "W" else None             # noqa: E731
            seen = []

            def pick(d):                        # (the list window: the second entry picked)
                seen.append([d.list.item(r).text() for r in range(d.list.count())])
                d.search.setText("canc")        # (the search takes the others out)
                seen.append(d.list.count())
                d.accept()
                return True
            explorelist.ExploreList.exec = pick
            w.walk.here = "OK"
            heard.clear()
            w.explore("list button")
            end = time.monotonic() + 3
            while (w._exploring or not heard or heard[-1] != "Cancel, button" or w.walk.here != "Cancel") \
                    and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            assert seen == [["OK, button", "Cancel, button"], 1] and w.walk.here == "Cancel", (seen, heard)
        finally:
            w.read_aloud, w.cursor_watch, w.walk = real, watch, None
            if w.explore_light is not None:
                w.explore_light.show_boxes([])

    @step("reading by unit where you type: this word / sentence read, next word = Ctrl+Right first, edges said")
    def _():
        from unhindered import keynames
        heard, pressed = [], []

        def wait(cond, secs):
            end = time.monotonic() + secs
            while not cond() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            assert cond(), heard
        real = (w.read_aloud, w._press_keys, FakeCaret.text_at_caret)
        w.read_aloud = lambda text, **k: heard.append(text)
        w._press_keys = lambda presses: pressed.extend(presses)
        s = w.store
        before = s.get("bindings")
        try:
            s.set("bindings", before + [{"trigger": "Kiss_x3", "action": "read_unit", "keys": "next word", "modes":
                                         ["screen"], "enabled": True}])
            app.processEvents()
            assert w.cursor_watch is not None   # (a watcher for the text cursor runs while a binding needs it)
            # (FakeCaret's field: "First sentence. Second one here, with more. Third.", the cursor at "one")
            w.read_unit("this word")
            w.read_unit("this sentence")
            assert heard[-2:] == ["one", "Second one here, with more."], heard
            text = "First sentence. Second one here, with more. Third."
            places = [text.index("one"), text.index("here")]
            FakeCaret.text_at_caret = lambda self: (text, places[0] if not pressed else places[1])
            w.read_unit("next word")
            assert pressed == [keynames.parse("ctrl+right")], pressed
            wait(lambda: heard[-1] == "here", 2)
            FakeCaret.text_at_caret = lambda self: (text, len(text))
            pressed.clear()
            w.read_unit("next character")      # (the cursor did not move: the text ends there)
            wait(lambda: heard[-1] == "end of the text", 2)
            FakeCaret.text_at_caret = lambda self: (text, text.index("one"))
            pressed.clear()
            w.read_unit("next sentence")       # (from "one": "Third." starts further on, reached with Right presses)
            assert len(pressed) == text.index("Third") - text.index("one"), len(pressed)
            wait(lambda: heard[-1] != "end of the text", 5)     # (its reading comes after the presses: waited for,
        finally:                                                # or it would be said in a later step)
            w.read_aloud, w._press_keys, FakeCaret.text_at_caret = real
            s.set("bindings", before)

    @step("braille display: what is said shown on it (the chosen table), closed when switched off")
    def _():
        from unhindered import braille
        s = w.store
        s.set("braille_display", True)
        app.processEvents()
        w._braille_display("Save, button")
        d = w.display
        assert isinstance(d, FakeDisplay) and d.shown[-1] == braille.translate("Save, button", s.get("braille_table"))[0]
        asked, real = [], w.explore
        w.explore = lambda way, element=None: asked.append(way)
        try:
            d.routed(3)                         # (a routing key, while the display does not show the explorer's)
            app.processEvents()
            time.sleep(0.15)
            app.processEvents()
            assert asked == [] and d.routed_at is None
            w.display_explored = True           # (now it shows what the explorer is on: the key presses it)
            d.routed(3)
            end = time.monotonic() + 2
            while not asked and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert asked == ["activate"], asked
        finally:
            w.explore = real
        # the line being typed in: the cursor's cell marked with dots 7 and 8; a routing key moves the cursor
        text, at = FakeCaret.text_at_caret(None)
        pressed, real_press = [], w._press_keys
        w._press_keys = lambda keys: pressed.append(keys)
        try:
            s.set("braille_caret", True)
            end = time.monotonic() + 3
            while not any(ord(c) & 0xC0 == 0xC0 for c in d.shown[-1]) and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            cells, pos, _ = braille.translate(text, s.get("braille_table"))
            marked = [i for i, c in enumerate(d.shown[-1]) if ord(c) & 0xC0 == 0xC0]
            assert len(marked) == 1 and pos[marked[0]] == at, (marked, at)
            assert "".join(chr(ord(c) & ~0xC0) if i in marked else c for i, c in enumerate(d.shown[-1])) == cells
            n = len(d.shown)
            time.sleep(0.4)
            app.processEvents()
            assert len(d.shown) == n            # (nothing new while the cursor stays)
            for _ in range(4):                  # (a reading of an earlier step that ends late takes the display:
                end = time.monotonic() + 2      # the line is shown again, then routed again)
                while w.display_line is None and time.monotonic() < end:
                    w.caret_shown = None
                    app.processEvents()
                    time.sleep(0.05)
                d.routed(0)                     # (the first letter: the cursor goes left to it)
                end = time.monotonic() + 2
                while not pressed and w.display_line is not None and time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.02)
                if pressed:
                    break
            assert len(pressed) == 1 and len(pressed[0]) == at, pressed
        finally:
            w._press_keys = real_press
            s.set("braille_caret", False)
        s.set("braille_display", False)
        app.processEvents()
        assert w.display is None and d.closed
        w._braille_display("Not shown")
        assert d.shown[-1] != braille.translate("Not shown", s.get("braille_table"))[0]

    @step("say what gets the focus: a control of the app said when the keyboard moves to it; off = nothing")
    def _():
        from PySide6.QtWidgets import QPushButton
        real, heard = w.read_aloud, []
        w.read_aloud = lambda text, **k: heard.append(text)
        s = w.store
        try:
            s.set("focus_speak", True)
            app.processEvents()
            assert w.focus_reader is not None and w.focus_reader.running
            page = w.page("General")
            w.open_page("General")
            b = next(x for x in page.findChildren(QPushButton) if x.isVisible() and x.text()
                     and x.objectName() != "helpicon")      # (help icons never take the focus)
            w.focus_reader._own_focus(None, b)  # (offscreen: the window may not be active, so focus signals are unsure)
            app.processEvents()
            assert heard and b.text().replace("…", "") in heard[-1] and "button" in heard[-1], heard
            s.set("focus_speak", False)
            app.processEvents()
            assert w.focus_reader is None
            n = len(heard)
            b.setFocus()
            app.processEvents()
            assert len(heard) == n
        finally:
            w.read_aloud = real
            s.set("focus_speak", False)

    @step("problem report: shown to read first, saved to a file the person picks")
    def _():
        from PySide6.QtWidgets import QDialog, QFileDialog, QPlainTextEdit
        page = w.page("General")
        target = TMP / "report.txt"
        real_exec, real_save = QDialog.exec, QFileDialog.getSaveFileName
        seen = []

        def look(d):                                    # (instead of waiting for a person: read it, press Save as…)
            seen.append(d.findChild(QPlainTextEdit).toPlainText())
            next(b for b in d.findChildren(QPushButton) if b.text() == "Save as…").click()
            return QDialog.Accepted
        QDialog.exec = look
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(target), ""))
        try:
            click(page, "Make a report…")
        finally:
            QDialog.exec, QFileDialog.getSaveFileName = real_exec, real_save
        assert seen and "== Program" in seen[0] and target.read_text(encoding="utf-8") == seen[0]

    @step("camera unplugged: held buttons let go, the header says so, tracking carries on once it is back")
    def _():
        from unhindered.ui import runner as rmod
        real_retry, rmod.RETRY_S = rmod.RETRY_S, 0.2
        if w.runner is None:                            # (an earlier step stopped the tracker)
            w.start()
        end = time.monotonic() + 15        # (generous: a busy VM is slow)
        while time.monotonic() < end and (w.runner is None or w.runner.engine is None):
            app.processEvents()
            time.sleep(0.02)
        states, first = [], w.runner
        first.status.connect(states.append)
        from unhindered import system                  # (the person's real cameras are never looked for here)
        real_find, system.find_camera = system.find_camera, lambda identity, *a, **k: None
        try:
            FakeTracker.reopen_fails, FakeTracker.lost = 2, True        # gone; the first two tries fail
            end = time.monotonic() + 10
            while time.monotonic() < end and w.pill.text() != "camera disconnected":
                app.processEvents()
                time.sleep(0.02)
            assert w.pill.text() == "camera disconnected", w.pill.text()
            for _ in range(10):                         # (the window's timer must not say "running" meanwhile)
                app.processEvents()
                time.sleep(0.03)
                if FakeTracker.reopened == 0:           # (still gone; once back the header may change)
                    assert w.pill.text() == "camera disconnected", w.pill.text()
            end = time.monotonic() + 10
            while time.monotonic() < end and FakeTracker.reopened == 0:
                app.processEvents()
                time.sleep(0.02)
            end = time.monotonic() + 5
            while time.monotonic() < end and w.pill.text() == "camera disconnected":
                app.processEvents()
                time.sleep(0.02)
            assert FakeTracker.reopened == 1 and "camera lost" in states and states[-1] == "running", states
            assert w.pill.text() != "camera disconnected", w.pill.text()
            system.find_camera = lambda identity, *a, **k: 7     # back under another number: found by name, kept
            try:
                FakeTracker.reopen_fails, FakeTracker.lost = 1000, True     # its old number stays gone
                end = time.monotonic() + 10
                while time.monotonic() < end and s.get("camera") != 7:
                    app.processEvents()
                    time.sleep(0.02)
                assert s.get("camera") == 7, s.get("camera")
            finally:
                FakeTracker.lost, FakeTracker.reopen_fails = False, 0
                FakeTracker.open_args = (0, 640, 480, 30, False)
                s.set("camera", 0)
        finally:
            system.find_camera = real_find
            FakeTracker.lost, FakeTracker.reopen_fails = False, 0
            rmod.RETRY_S = real_retry
            try:
                first.status.disconnect(states.append)
            except (RuntimeError, TypeError):           # (that runner is gone: the camera change restarted it)
                pass

    @step("break reminder: off by default; on, a note after the set time of use")
    def _():
        notes = []
        real_note, w.note = w.note, lambda text, colour: notes.append(text)
        try:
            assert s.get("break_minutes") == 0
            w._break({"on": True, "face": True})
            assert getattr(w, "break_timer", None) is None and not notes
            s.set("break_minutes", 20)
            w._break({"on": True, "face": True})
            w.break_timer.used = 20 * 60                   # (as if used for 20 minutes)
            w._break({"on": True, "face": True})
            assert notes and "break" in notes[-1], notes
        finally:
            w.note = real_note
            s.set("break_minutes", 0)

    @step("pads on the screen: dragged by the top line, kept on the screen, bottom or top")
    def _():
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        from unhindered import pads
        from unhindered.ui.padview import PadOverlay
        o = PadOverlay()
        o.moved.connect(w._pad_moved)
        view = pads.PadState(pads.BUILTIN["Numbers"], 0.0).view(0.0)

        def show():
            o.setup(s.get("pad_place"), s.get("pad_pos"))
            o.show_view(view)
        show()
        g = o.screen().availableGeometry()
        assert abs(g.bottom() - o.geometry().bottom()) <= 21, (g, o.geometry())
        start = o.pos()

        def mouse(kind, x, y, button=Qt.LeftButton):
            p = QPointF(x, y)
            app.sendEvent(o, QMouseEvent(kind, p, QPointF(o.mapToGlobal(p.toPoint())), button, Qt.LeftButton,
                                         Qt.NoModifier))
        mouse(QEvent.MouseButtonPress, 40, 12)
        mouse(QEvent.MouseMove, 40 - 100, 12 - 200)
        mouse(QEvent.MouseButtonRelease, 40, 12)
        assert s.get("pad_place") == "mine" and o.x() == start.x() - 100 and o.y() == start.y() - 200, o.pos()
        at = o.pos()
        show()
        assert o.pos() == at
        o.show_view(pads.PadState(pads.BUILTIN["Keyboard"], 0.0).view(0.0))     # (a bigger pad: whole on the screen)
        assert g.contains(o.geometry()), (g, o.geometry())
        s.set("pad_place", "top")
        show()
        assert o.y() < g.y() + 40
        s.set("pad_place", "bottom")
        o.close()

    @step("say pads: a phrase is spoken in the pad's language (Ja with the Dutch voice in an English app)")
    def _():
        from unhindered import speech
        if w.runner is None:                            # (an earlier step stopped the tracker)
            w.start()
        end = time.monotonic() + 15
        while time.monotonic() < end and (w.runner is None or w.runner.engine is None):
            app.processEvents()
            time.sleep(0.02)
        n = len(said)
        w.runner.engine.requests.append(("say", ("Ja", "nl")))
        end = time.monotonic() + 3
        while time.monotonic() < end and len(said) == n:
            app.processEvents()
            time.sleep(0.02)
        assert len(said) > n and said[-1][0] == "Ja", said[n:]
        assert said[-1][1] == (speech.voice_for("nl", s.cfg) or ""), said[-1]

    @step("import boards from another AAC program (Open Board Format) as say pads")
    def _():
        sys.path.insert(0, str(Path(__file__).parent))
        from obfsamples import obf_samples
        page = w.page("Pads")
        page._import(str(obf_samples(TMP / "obf") / "set.obz"))
        assert "Home" in page.pads and "Food" in page.pads, list(page.pads)
        assert "Imported 2 boards" in page.note.text(), page.note.text()
        assert "Home" in pads.load()

    @step("the auto-start countdown's length is a setting (General page); 0 = only with Space")
    def _():
        from unhindered.ui import widgets
        assert widgets.AUTO_START_S == 10 and s.get("auto_start_s") == 10
        box = next(c for c in w.page("General").findChildren(QComboBox) if c.accessibleName() == "Starts after")
        box.setCurrentIndex(box.findData(60))
        assert s.get("auto_start_s") == 60 and widgets.AUTO_START_S == 60
        s.set("auto_start_s", 0)
        assert widgets.AUTO_START_S == 0
        s.set("auto_start_s", 10)
        assert widgets.AUTO_START_S == 10

    @step("keyboard only: a pad cell opens with Enter (or the button); the face page's let-go level moves by arrows")
    def _():
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        from unhindered.ui.widgets import DotBar
        page = w.page("Pads")
        opened = []
        real = page._edit
        page._edit = lambda r, c: opened.append((r, c))
        try:
            page.table.cellActivated.disconnect()
            page.table.cellActivated.connect(page._edit)
            page.table.setCurrentCell(0, 1)
            page.table.cellActivated.emit(0, 1)             # (what Enter on a cell does)
            click(page, "Change the cell…")
        finally:
            page._edit = real
            page.table.cellActivated.disconnect()
            page.table.cellActivated.connect(page._edit)
        assert opened == [(0, 1), (0, 1)], opened
        face = w.page("Face & mouth")
        bar = next(b for b in face.findChildren(DotBar) if b.accessibleName())
        moved = []
        bar.moved = lambda start, letgo: moved.append((start, letgo))
        bar.set_levels(0.6, 0.48)
        for key in (Qt.Key_Left, Qt.Key_Left, Qt.Key_Space, Qt.Key_Right):
            QApplication.sendEvent(bar, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
        assert moved == [(0.6, 0.47), (0.6, 0.46), (0.61, 0.46)], moved
        assert "lets go below 0.46" in bar.accessibleDescription() and bar.focusPolicy() == Qt.StrongFocus

    @step("pads: Preview shows the chosen pad (talk pads with pictures); a cell opening a pad shows that one, "
          "close ends it, leaving the page too")
    def _():
        w.open_page("Pads")
        page = w.page("Pads")
        page.pick.setCurrentIndex(page.pick.findData("Talk"))
        page.btn_preview.setChecked(True)
        app.processEvents()
        view = page.preview
        assert view.isVisible() and view.view["name"] == "Talk" and view.cell_h > 100, view.view["name"]
        img = view.grab()
        assert not img.isNull()
        cells = page.preview_pad["cells"]
        link = next(i for i, c in enumerate(cells) if c["options"] == ["pad:Talk: feelings"])
        page._preview_click(link, 0)
        assert view.isVisible() and view.view["name"] == "Talk: feelings"
        close = next(i for i, c in enumerate(page.preview_pad["cells"]) if c["options"] == ["close"])
        page._preview_click(close, 0)
        assert not view.isVisible() and not page.btn_preview.isChecked()
        page.btn_preview.setChecked(True)
        w.open_page("Live")
        app.processEvents()
        assert not view.isVisible() and not page.btn_preview.isChecked()
        assert page.scan.findData("moves") >= 0
        assert page.table.rowHeight(0) > 64 and not page.table.item(0, 0).icon().isNull()   # (pictures in the grid)
        from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget
        real_exec = QDialog.exec

        def browse(dlg):
            if dlg.windowTitle() != "Pick a symbol":
                return real_exec(dlg)
            dlg.findChild(QLineEdit).setText("toilet")
            dlg.draw_seen()
            lst = dlg.findChild(QListWidget)
            assert 0 < lst.count() < 40 and not lst.item(0).icon().isNull(), lst.count()
            assert all("toilet" in lst.item(r).data(Qt.UserRole) for r in range(lst.count()))
            lst.setCurrentRow(0)
            return QDialog.Accepted
        QDialog.exec = browse
        try:
            got = page._pick_symbol("symbol:drink")
        finally:
            QDialog.exec = real_exec
        assert got and got.startswith("symbol:") and "toilet" in got, got
        page.scan.setCurrentIndex(page.scan.findData("moves"))       # gestures you choose: a button per move
        app.processEvents()
        moving = [b.text() for b in page.moves.findChildren(QPushButton) if b.isVisibleTo(page)]
        assert len(moving) == 4 + 4 + 4 and moving[0].startswith("Next row"), moving
        assert page.moves.isVisibleTo(page)
        page.scan.setCurrentIndex(0)
        page.btn_preview.setChecked(True)       # size, full screen and opacity: the preview follows them
        assert page.full.isChecked() and page.preview.view["full"]     # (the talk pads: full screen by default)
        page.full.setChecked(False)
        page.scale.setValue(1.5)
        app.processEvents()
        assert abs(page.preview.k - 1.5) < 0.01 and page.pads["Talk"]["scale"] == 1.5
        page.full.setChecked(True)
        app.processEvents()
        assert page.preview.view["full"] and page.preview.geometry() == page.preview._screen_box()
        assert not page.scale.isVisibleTo(page)
        page.opacity.setValue(60)
        app.processEvents()
        assert abs(page.preview.windowOpacity() - 0.6) < 0.01
        click(page, "Reset to built-in")
        page.btn_preview.setChecked(False)

    @step("read from the text cursor: from the start of its sentence; the watcher runs only with a binding")
    def _():
        from unhindered.bindings import binding
        before = s.get("bindings")
        try:
            assert w.cursor_watch is None or not any(b["action"] == "read_from_cursor" for b in before)
            s.set("bindings", list(before) + [binding("Mouth_Left_x2", "read_from_cursor")])
            assert w.cursor_watch is not None and w.cursor_watch.on
            n = len(said)
            w.read_from_cursor()
            assert len(said) > n and said[-1][0] == "Second one here, with more. Third.", said[n:]
            text = "First sentence. Second one here, with more. Third."
            at = text.index("Second")                   # the sentence being heard: highlighted where it is
            w.speaker.speaking, w.speaker.playing = True, (at, text.index(" Third"))
            w._read_light()
            assert w.read_light is not None and w.read_light.isVisible() and w.read_light.boxes, w.read_light
            assert w.read_light.geometry().x() <= 100 + at * 7
            w.speaker.speaking, w.speaker.playing = False, None     # reading ended: gone
            w._read_light()
            assert not w.read_light.isVisible()
        finally:
            s.set("bindings", before)
        assert w.cursor_watch is None

    @step("am I in view: the scripted face is described in words, said and shown")
    def _():
        n = len(said)
        b = [x for x in w.page("Magnifier").findChildren(QPushButton) if x.accessibleName() == "Am I in view? Check now"]
        assert len(b) == 1, b
        b[0].click()
        app.processEvents()
        assert len(said) == n + 1 and ("in view" in said[-1][0] or "No face" in said[-1][0]), said[n:]

    @step("progress bars: said at their steps while switched on; a new step size makes a new watcher; off stops it")
    def _():
        s.set("progress_say", "10")
        pw = w.progress_watch
        assert isinstance(pw, FakeProgress) and pw.on and pw.steps.step == 10
        n = len(said)
        pw.said.emit(40)
        assert len(said) == n + 1 and said[-1][0] == "40 percent", said[n:]
        s.set("progress_say", "25")
        assert w.progress_watch is not pw and not pw.on and w.progress_watch.steps.step == 25
        pw = w.progress_watch
        s.set("progress_say", "off")
        assert w.progress_watch is None and not pw.on

    @step("typing echo: a typed word is said back in its language; off stops listening")
    def _():
        s.set("echo_typing", "words")
        assert isinstance(w.echo, FakeEcho) and w.echo.on
        n = len(said)
        w.echo.word.emit("fiets")                       # (a Dutch word, in an English app: the Dutch voice)
        from unhindered import speech
        assert len(said) > n and said[-1] == ("fiets", speech.voice_for("nl", s.cfg) or ""), said[n:]
        w.echo.letter.emit("x")                         # letters only in that mode
        assert len(said) == n + 1
        s.set("echo_typing", "letters")
        w.echo.letter.emit("x")
        assert said[-1][0] == "x"
        s.set("echo_typing", "chars")                   # letters only: no words
        n = len(said)
        w.echo.word.emit("fiets")
        w.echo.letter.emit("y")
        assert [t for t, _ in said[n:]] == ["y"], said[n:]
        kt = getattr(w, "key_typing", None)             # the raw keyboard never echoes (it cannot tell a password
        if kt is not None:                              # field): only what a program reports is said
            n = len(said)
            kt.letter.emit("p", 4242, "chromium chromium")
            kt.word.emit("geheim", 4242, "chromium chromium")
            assert len(said) == n, said[n:]
        w.echo.reports.emit(":1.77")                    # a program that reports its typing (into a password field
        assert w.echo.pid_of(":1.77") in w.reported_pids    # too) is followed that way from then on
        echo = w.echo
        s.set("echo_typing", "off")
        assert w.echo is None and not echo.on

    @step("word prediction: the next word after a space; my own words learned only when switched on, only from "
          "programs that report their text")
    def _():
        from unhindered.keynames import CODES
        from unhindered.pads import char_codes
        s.set("predict_anywhere_lang", "nl")
        s.set("predict_anywhere", True)
        watch = w.predict_watch
        watch.before = "ik "                            # "ik " typed: what usually comes next
        watch.typing.emit("", 12)
        strip = w.suggest_strip
        assert strip is not None and strip.isVisible() and strip.words[:2] == ["heb", "ben"], strip and strip.words
        pressed = []
        real_keys, w._press_keys = w._press_keys, lambda presses: pressed.extend(presses)
        try:
            w.pick_suggestion(0)
        finally:
            w._press_keys = real_keys
        assert pressed == [char_codes(c) for c in "heb"] + [[CODES["space"]]], pressed   # (nothing to replace)
        s.set("predict_next", False)
        watch.typing.emit("", 12)
        assert not strip.isVisible()
        s.set("predict_next", True)
        watch.typing.emit("", -1)                       # (the cursor moved: nothing)
        assert not strip.isVisible()
        # learning: off by default; on, a word finished in a reporting program counts, the keyboard alone never
        watch.word_before = "met "
        watch.word.emit("Wouterina")
        assert getattr(w, "my_words", None) is None
        s.set("predict_learn", True)
        for _k in range(2):
            watch.word.emit("Wouterina")
        kt = w.key_typing
        for _k in range(3):
            kt.word.emit("Geheimwoord", 4242, "chromium chromium")
        mine = w._mine()
        assert [x for x, _ in mine.listing()] == ["wouterina"], mine.listing()
        watch.before = None
        watch.typing.emit("Wout", 12)
        assert "Wouterina" in strip.words[:3], strip.words
        watch.typing.emit("", -1)
        w._save_my_words()
        from unhindered.system import config_dir
        assert (config_dir() / "my-words.json").exists()
        from unhindered.ui.mywords import MyWords
        d = MyWords(mine, w)
        d.list.item(0).setSelected(True)
        d._remove()
        assert mine.listing() == [] and d.list.count() == 1 and not d.list.item(0).flags(), d.list.count()
        d.deleteLater()
        s.set("predict_learn", False)
        s.set("predict_anywhere", False)

    @step("autocorrect (opt in): a clear misspelling is replaced when finished; Backspace right after puts it back "
          "and it is left alone after; off by default")
    def _():
        from unhindered.keynames import CODES
        from unhindered.pads import char_codes
        s.set("predict_anywhere_lang", "en")
        s.set("predict_anywhere", True)
        watch, kt = w.predict_watch, w.key_typing
        pressed = []
        real_keys, real_text = w._press_keys, FakeEcho.TEXT
        w._press_keys = lambda presses: pressed.extend(presses)

        def wait(ms):
            until = time.monotonic() + ms / 1000
            while time.monotonic() < until:
                app.processEvents()
                time.sleep(0.01)

        def finish(word, text):                 # "I think <word> " typed: the program reports the word finished
            FakeEcho.TEXT = text
            watch.typed_at = (":1.9", "/a/field", 8 + len(word) + 1)
            watch.word_end, watch.word_sep, watch.word_before = 8 + len(word), " ", "I think "
            watch.word.emit(word)
            app.processEvents()
        try:
            finish("teh", "teh ")
            assert pressed == [], pressed                           # (off by default)
            s.set("predict_autocorrect", True)
            finish("moped", "moped ")
            assert pressed == [], pressed                           # (a real word: never)
            finish("teh", "teh ")
            assert pressed == [[CODES["backspace"]]] * 4 + [char_codes(c) for c in "the "], pressed
            pressed.clear()
            kt.backspace.emit()                                     # (the correction's own Backspaces: no undo)
            wait(200)
            assert pressed == [] and w._fixed is not None
            w._fixed["quiet"] = 0.0                                 # (its keys are out now)
            FakeEcho.TEXT = "the"                                   # the person's Backspace took the space away
            kt.backspace.emit()
            wait(300)
            assert pressed == [[CODES["backspace"]]] * 3 + [char_codes(c) for c in "teh"], pressed
            pressed.clear()
            finish("teh", "teh ")                                   # put back: left alone from now on
            assert pressed == [], pressed
            finish("dont", "something else ")                       # (the text is not as thought: nothing)
            assert pressed == [], pressed
        finally:
            w._press_keys, FakeEcho.TEXT = real_keys, real_text
            s.set("predict_autocorrect", False)
            s.set("predict_anywhere", False)
            s.set("predict_anywhere_lang", "nl")

    @step("word prediction in any program: suggestions under the cursor, a click types the rest and a space")
    def _():
        from unhindered.keynames import CODES
        from unhindered.pads import char_codes
        from unhindered.bindings import binding
        s.set("predict_anywhere_lang", "nl")
        s.set("predict_anywhere", True)
        assert isinstance(w.predict_watch, FakeEcho) and w.predict_watch.on
        w.predict_watch.typing.emit("fie", 12)          # typed "fie" in some program
        strip = w.suggest_strip
        assert strip is not None and strip.isVisible() and "fiets" in strip.words, strip and strip.words
        assert strip.y() >= 400 + 18                    # (under the cursor)
        pressed = []
        real_keys, w._press_keys = w._press_keys, lambda presses: pressed.extend(presses)
        try:
            strip.buttons[strip.words.index("fiets")].click()
            w.pick_suggestion(1)                        # a second pick at the same moment: nothing more typed
        finally:
            w._press_keys = real_keys
        assert pressed == [char_codes("t"), char_codes("s"), [CODES["space"]]], pressed    # the rest + a space
        assert not strip.isVisible()
        w.predict_watch.typing.emit("vandaach", 20)     # a spelling mistake: the correction replaces the word
        assert "vandaag" in strip.words, strip.words
        pressed.clear()
        w._press_keys = lambda presses: pressed.extend(presses)
        try:
            w.pick_suggestion(strip.words.index("vandaag"))
        finally:
            w._press_keys = real_keys
        assert pressed[:8] == [[CODES["backspace"]]] * 8 and pressed[8:] == [char_codes(c) for c in "vandaag "], pressed
        # picking is a binding: the strip shows what picks each suggestion; the engine knows suggestions show (it
        # takes a bound key only then)
        bs_before = list(s.get("bindings"))
        s.set("bindings", bs_before + [binding("Key:f1", "pick_suggestion", "2")])
        w.predict_watch.typing.emit("fie", 12)
        assert "F1" in strip.hints[1].text() and strip.hints[1].isVisible() and not strip.hints[0].text(), [
            h.text() for h in strip.hints]
        assert strip.buttons[1].text() == strip.words[1], strip.buttons[1].text()    # (the word alone on it)
        s.set("suggest_hints", False)                   # hints switched off: the words alone, no room kept
        w.predict_watch.typing.emit("fiet", 12)
        assert not any(h.isVisible() or h.text() for h in strip.hints), [h.text() for h in strip.hints]
        s.set("suggest_hints", True)
        w.predict_watch.typing.emit("fie", 12)
        eng = w.runner.engine if w.runner is not None else None
        assert eng is None or eng.suggesting
        reading = w.page("Reading")
        reading._pick_fill()
        assert "F1" in reading.pick_buttons[1][1].text() and "F1" not in reading.pick_buttons[0][1].text()
        w.predict_watch.typing.emit("", -1)
        assert eng is None or not eng.suggesting
        s.set("bindings", bs_before)
        # a program that does not say where its text cursor is (GTK 4): the strip docked at the bottom middle
        real_ext, w.predict_watch.extents = w.predict_watch.extents, lambda *a: None
        try:
            w.predict_watch.typing.emit("fie", 12)
            g = strip.screen().availableGeometry()
            assert strip.isVisible() and strip.y() > g.bottom() - 200, (strip.isVisible(), strip.geometry(), g)
        finally:
            w.predict_watch.extents = real_ext
        w.predict_watch.typing.emit("", -1)             # moved elsewhere: no strip
        assert not strip.isVisible()
        # a program that does not report its text (a browser started normally): followed from the keyboard,
        # suggestions docked; a program that does report (the field above) and a terminal are left alone
        kt = w.key_typing
        assert isinstance(kt, FakeKeyTyping)
        kt.typing.emit("fie", 4242, "chromium chromium")
        assert strip.isVisible() and "fiets" in strip.words and strip.y() > strip.screen().availableGeometry(
            ).bottom() - 200, (strip.isVisible(), strip.words)
        kt.typing.emit("", 4242, "chromium chromium")
        assert not strip.isVisible()
        # never in games: a Steam game (by its window class), a program filling the screen, Games mode
        kt.typing.emit("was", 4300, "steam_app_292030 steam_app_292030")
        assert not strip.isVisible(), strip.words
        real_full = system.front_full_screen
        system.front_full_screen = lambda *a: True
        w._full_at = -1e9
        try:
            kt.typing.emit("fie", 4242, "chromium chromium")
            assert not strip.isVisible()
        finally:
            system.front_full_screen = real_full
            w._full_at = -1e9
        mode = s.get("mode")
        s.set("mode", "joystick")
        kt.typing.emit("fie", 4242, "chromium chromium")
        assert not strip.isVisible()
        s.set("mode", mode)
        # the ✕: never in this program (added to the list), or switched off; the panel icon's menu switches it too
        kt.typing.emit("fie", 4242, "chromium chromium")
        assert strip.isVisible() and strip.program == "chromium", strip.program
        strip.close_button.click()
        never = dict(strip.options)["never"]
        assert never.isVisible() and "chromium" in never.text() and not strip.buttons[0].isVisible()
        never.click()
        assert not strip.isVisible() and "chromium" in s.get("predict_skip"), s.get("predict_skip")
        kt.typing.emit("fie", 4242, "chromium chromium")
        assert not strip.isVisible()
        s.set("predict_skip", "steam_app_*, *.exe")
        kt.typing.emit("fie", 4242, "chromium chromium")
        strip.close_button.click()
        dict(strip.options)["off"].click()
        assert not s.get("predict_anywhere") and not strip.isVisible()
        if getattr(w, "suggest_action", None) is not None:       # (no panel area offscreen: no menu)
            w.suggest_action.trigger()
            assert s.get("predict_anywhere")
        else:
            w.toggle_suggestions()
            assert s.get("predict_anywhere")
        # where, how big, how many; the lit one (chosen with the head) shows what picks it
        s.set("suggest_place", "top")
        s.set("suggest_size", 2.0)
        s.set("suggest_count", 3)
        s.set("bindings", bs_before + [binding("Key:f2", "pick_suggestion", "lit")])   # (no scripted kiss)
        kt.typing.emit("fie", 4242, "chromium chromium")
        g = strip.screen().availableGeometry()
        assert strip.isVisible() and len(strip.words) == 3 and strip.y() < g.y() + 200, (strip.words, strip.geometry())
        assert strip.buttons[0].fontInfo().pointSize() >= 18, strip.buttons[0].fontInfo().pointSize()
        eng = w.runner.engine if w.runner is not None else None
        if eng is not None:
            eng.suggest_lit = 1
            w._tick()
            assert strip.lit == 1 and "F2" in strip.hints[1].text(), strip.hints[1].text()
            eng.suggest_lit = None
        kt.typing.emit("", 4242, "chromium chromium")
        # dragged by its handle: from then on it shows where it was put
        strip.moved.emit(321, 234)
        assert s.get("suggest_place") == "mine" and s.get("suggest_pos") == "321,234"
        strip.pos_mine = None
        kt.typing.emit("fie", 4242, "chromium chromium")
        assert (strip.x(), strip.y()) == (321, 234), strip.pos()
        kt.typing.emit("", 4242, "chromium chromium")
        # automatic language: from the last words typed (only words of the lists are kept)
        s.set("predict_anywhere_lang", "auto")
        for word in ("the", "weather", "is", "really", "nice", "xq7z"):
            kt.word.emit(word, 4242, "chromium chromium")
        from unhindered.wordpredict import language_odds
        assert "xq7z" not in w.recent_words and language_odds(w.recent_words) > 2, w.recent_words
        kt.typing.emit("wi", 4242, "chromium chromium")         # English words now: "with" (Dutch would give "wil")
        assert strip.words[0] == "with", strip.words
        for word in ("het", "weer", "is", "echt", "mooi", "vandaag", "maar", "koud"):
            kt.word.emit(word, 4242, "chromium chromium")
        assert language_odds(w.recent_words) < -2, w.recent_words
        kt.typing.emit("cant", 4242, "chromium chromium")       # an English word in Dutch text still gets its form
        assert "can't" in strip.words, strip.words              # with the apostrophe
        kt.typing.emit("", 4242, "chromium chromium")
        w.recent_words = []
        s.set("predict_anywhere_lang", "nl")
        for k in ("suggest_place", "suggest_size", "suggest_count", "suggest_pos"):
            s.set(k, __import__("unhindered.config", fromlist=["APP"]).APP[k])
        s.set("bindings", bs_before)
        # safety: a click or a non-letter key anywhere hides them (a click outside the text field sends no cursor
        # report: a pick then typed into the page, where Backspace went back a page); so does a while without
        # typing; and a pick types nothing when another program has the keyboard or the text changed
        w.predict_watch.typing.emit("fie", 12)
        assert strip.isVisible()
        kt.other.emit(777, "firefox firefox")
        assert not strip.isVisible()
        w.predict_watch.typing.emit("fie", 12)
        w.suggest_time -= 60
        w._tick()
        assert not strip.isVisible()
        pressed.clear()
        w._press_keys = lambda presses: pressed.extend(presses)
        try:
            w.predict_watch.typing.emit("fie", 12)
            FakeKeyTyping.FRONT = (999, "other other")
            w.pick_suggestion(0)
            assert not pressed and not strip.isVisible(), pressed
            FakeKeyTyping.FRONT = (0, "")
            w.predict_watch.typing.emit("fie", 12)      # Chrome: the same field reported under a new object after
            field = w.predict_watch.focus               # the typing: the pick still types
            w.predict_watch.focus = (field[0], field[1] + "/2")
            w.pick_suggestion(0)
            w.predict_watch.focus = field
            assert pressed, "a pick refused after the field's object changed"
            pressed.clear()
            w.predict_watch.typing.emit("fie", 12)
            FakeEcho.TEXT = "something else"
            w.pick_suggestion(0)
            assert not pressed, pressed
            # a terminal where a program keeps printing: the text around the reported cursor is something else by now,
            # but exactly this word was typed since the last other key or click: the pick types its rest
            keys = w.key_typing
            FakeKeyTyping.FRONT = (777, "gnome-terminal-server gnome-terminal")
            w.predict_watch.typing.emit("fie", 4991)
            keys.state.text = "fie"
            w.pick_suggestion(0)
            assert pressed, "a pick refused while the terminal prints"
            # a letter the terminal did not report (drawn together with other output): the keyboard's word is used
            w.predict_watch.typing.emit("fie", 4991)
            keys.state.text = "fiet"
            keys.typing.emit("fiet", 777, "gnome-terminal-server gnome-terminal")
            settle(0.5)
            assert w.suggest_for[0] == "fiet" and strip.isVisible(), w.suggest_for
            # nothing shown before (a password typed there is not reported): never from the keyboard
            w.predict_watch.typing.emit("", -1)
            keys.state.text = "gehe"
            keys.typing.emit("gehe", 777, "gnome-terminal-server gnome-terminal")
            settle(0.5)
            assert not strip.isVisible() and w.suggest_for[0] == "", w.suggest_for
        finally:
            w.key_typing.state.text = ""
            w._press_keys, FakeEcho.TEXT, FakeKeyTyping.FRONT = real_keys, "Ik fie vandaach", (0, "")
        reported = next(iter(w.reported_pids), None)
        assert reported is not None, w.reported_pids
        kt.typing.emit("fie", reported, "mousepad mousepad")
        kt.typing.emit("fie", 4343, "gnome-terminal-server gnome-terminal")
        assert not strip.isVisible()
        assert w._click_on_strip() is False
        # no tracker running: a spare keyboard is made, and EVERY key waits until the desktop has added it (only the
        # first one waited, and the space after a picked word went out on a keyboard the desktop did not know yet)
        sent, real_button = [], FakeMouse.button
        FakeMouse.button = lambda self, down, code=0x110: sent.append((round(time.monotonic(), 2), down, code))
        runner, keys, w.runner, w._keys = w.runner, w._keys, None, None
        w.start = lambda: None                          # (no tracker is started meanwhile: it would be lost below)
        try:
            start = time.monotonic()
            w._press_keys([char_codes("g"), [CODES["space"]]])
            assert not sent, sent                       # (nothing yet: the keyboard is new)
            end = time.monotonic() + 3
            while time.monotonic() < end and len(sent) < 4:
                app.processEvents()
                time.sleep(0.01)
            assert [c for _, d, c in sent if d] == [char_codes("g")[0], CODES["space"]], sent
            assert min(t for t, _, _ in sent) - start >= 0.4, sent
        finally:
            FakeMouse.button, w.runner, w._keys = real_button, runner, keys
            del w.start
        s.set("predict_anywhere", False)
        assert w.predict_watch is None
        s.set("predict_anywhere_lang", "")

    @step("macros: a new one, bound to a gesture, renamed (its binding follows), removed; a pad cell picks any action")
    def _():
        from PySide6.QtWidgets import QDialog, QLineEdit
        from unhindered import macros
        from unhindered.ui import bindingedit, macrospage

        def fill(d):                            # as a person would: a key, a wait, a name
            d._add(macros.step("press_keys", "ctrl+s"))
            d._copy(0)
            d._put(1, macros.wait(0.5))         # (what the Do / Act dialogs give back)
            d.times.setValue(2)
            shown = [d.table.cellWidget(r, c).findChild(QPushButton).text() for r in range(2) for c in (1, 2)]
            assert "ey" in shown[0] and shown[1].startswith("Ctrl + S") and shown[2:] == ["Wait", "0.5 s"], shown
            d.name.setText("Save it")
            assert d.ok.isEnabled()
            return QDialog.Accepted
        real_m, real_b = macrospage.MacroEditor.exec, bindingedit.BindingEditor.exec
        macrospage.MacroEditor.exec = fill
        try:
            page = w.page("Macros")
            click(page, "Add a macro")
            assert macros.load()["Save it"]["steps"] == [{"action": "press_keys", "keys": "ctrl+s"}, {"wait": 0.5}]
            assert page.table.rowCount() == 1 and "Ctrl + S" in page.table.item(0, 2).text()
            assert macros.load()["Save it"]["times"] == 2 and "2 times" in page.table.item(0, 2).text()
            tools = lambda r, text: next(b for b in page.table.cellWidget(r, 4).findChildren(QPushButton)    # noqa: E731
                                         if b.text() == text)
            tools(0, "Copy").click()
            assert list(macros.load()) == ["Save it", "Save it (copy)"]
            real_q, widgets.ask_box = widgets.ask_box, lambda *a: (True, False)
            try:
                tools(1, "✕").click()
            finally:
                widgets.ask_box = real_q
            assert list(macros.load()) == ["Save it"]
            macrospage.TRY_S, real_s = 0.01, macrospage.TRY_S
            w.runner.engine.on, was_on = False, w.runner.engine.on
            page._try("Save it")                # (tracking off: said, nothing runs)
            settle(0.1)
            assert w.runner.engine.macro_ask is None
            w.runner.engine.on = was_on
            macrospage.TRY_S = real_s

            def bind(d):
                d._timer.stop()                 # (Record was started: not needed here)
                d.gesture.setCurrentIndex(d.gesture.findData("Smile"))
                d.count.setValue(1)
                assert d.picker.action() == "macro" and d.keys_value() == "Save it", (d.picker.action(),
                                                                                     d.keys_value())
                return QDialog.Accepted
            bindingedit.BindingEditor.exec = bind
            assert not page.switches["Save it"].isEnabled()          # (not bound yet: nothing to switch)
            next(b for b in page.table.cellWidget(0, 4).findChildren(QPushButton) if b.text() == "Add a binding").click()
            bound = [b for b in s.get("bindings") if b["action"] == "macro"]
            assert bound and bound[-1]["keys"] == "Save it" and bound[-1]["trigger"] == "Smile", bound
            assert "Smile" in page.table.item(0, 3).text() or bound[-1]["name"] in page.table.item(0, 3).text()
            sw = page.switches["Save it"]                           # its bindings off and on from the page
            assert sw.isEnabled() and sw.isChecked()
            sw.click()
            assert not [b for b in s.get("bindings") if b["action"] == "macro"][-1]["enabled"]
            assert not page.switches["Save it"].isChecked()
            page.switches["Save it"].click()
            assert [b for b in s.get("bindings") if b["action"] == "macro"][-1]["enabled"]

            def rename(d):
                d.name.setText("Save")
                return QDialog.Accepted
            macrospage.MacroEditor.exec = rename
            other = config.new_profile("Macro other")           # another profile runs it too (macros are shared)
            oc = config.load_config("Macro other")
            config._write(config.profile_path(other), {**{k: oc[k] for k in config.PROFILE},
                          "bindings": oc["bindings"] + [bound[-1]], "pads": None}, config.PROFILE_HEADER)
            row = lambda text: next(b for b in page.table.cellWidget(0, 4).findChildren(QPushButton)    # noqa: E731
                                    if b.text() == text)    # (the current row's: a rebuilt row's old ones linger)
            row("Edit").click()
            assert "Save" in macros.load() and "Save it" not in macros.load()
            assert [b["keys"] for b in s.get("bindings") if b["action"] == "macro"][-1] == "Save"
            assert [b["keys"] for b in config.load_config(other)["bindings"] if b["action"] == "macro"] == ["Save"]
            row("✕").click()                    # (asked first: "No" keeps it)
            assert "Save" in macros.load()
            real_q, widgets.ask_box = widgets.ask_box, lambda *a: (True, False)
            try:
                row("✕").click()                # removed: the bindings that ran it go too
            finally:
                widgets.ask_box = real_q
            assert not macros.load() and page.table.isHidden()
            assert not [b for b in s.get("bindings") if b["action"] == "macro"]
            assert not [b for b in config.load_config(other)["bindings"] if b["action"] == "macro"]
            app.processEvents()                                     # the Bindings page lists it nowhere any more
            from PySide6.QtWidgets import QComboBox
            bpage = w.page("Bindings")
            left = [(c.accessibleName(), [c.itemText(i) for i in range(c.count())][:6])
                    for c in bpage.findChildren(QComboBox) if c.isVisibleTo(bpage)
                    and any(c.itemText(i) == "Save" for i in range(c.count()))]
            assert not left, left
            config.delete_profile(other)
        finally:
            macrospage.MacroEditor.exec, bindingedit.BindingEditor.exec = real_m, real_b
        field = QLineEdit()                     # a pad cell's option: the action dialog

        from unhindered.ui import actionpick
        search, then = "", None

        def pick(d):
            if hasattr(d, "picker"):            # the details: keys, which pad, the text ...
                if d.picker.action() == "keys":
                    d.picker.how.setCurrentIndex(d.picker.how.findData("press"))
                then(d.picker)
            else:
                d.search.setText(search)
                assert d.shown_values, search
            return QDialog.Accepted
        dialogs = actionpick.ActionDialog, actionpick.ActDialog
        had = [d.exec for d in dialogs]
        for d in dialogs:
            d.exec = pick
        got = []
        try:
            for search, then in (("controller", lambda p: (p.how.setCurrentIndex(p.how.findData("toggle")),
                                                            p.keys.setCurrentIndex(p.keys.findData("B")))),
                                 ("type text", lambda p: p.keys.setText("hello")),
                                 ("fam:keys", lambda p: p.keys.edit.setText("ctrl+c")),
                                 ("open pad", lambda p: p.keys.setCurrentIndex(p.keys.findData("Numbers"))),
                                 ("close the pad", None), ("empty option", None)):
                w.page("Pads")._choose(field)
                got.append(field.text())
            search, then = "left mouse", None   # a mouse button: held while the gesture lasts, as in a binding
            w.page("Pads")._choose(field)
            got.append(field.text())
            then = lambda p: (p.how.setCurrentIndex(p.how.findData("press")), p.repeat.setValue(100))    # noqa: E731
            w.page("Pads")._choose(field, act=True)
            got.append(field.text())
        finally:
            for d, f in zip(dialogs, had):
                d.exec = f
        assert got == ["do:gamepad_toggle:B", "text:hello", "ctrl+c", "pad:Numbers", "close", "", "do:left_click:",
                       "do:left_tap@100:"], got

    @step("the noise-reduced microphone: made and removed with its setting, settings passed on at once")
    def _():
        from unhindered import cleanmic
        calls, real = [], cleanmic.CLEAN

        class FakeClean:
            running, master = False, None

            def start(self, master, values):
                self.running, self.master = True, master
                calls.append(("start", master, values["quality"]))

            def set(self, values):
                calls.append(("set", values["amount"]))

            def stop(self):
                self.running = False
                calls.append("stop")

        def wait(until):
            end = time.monotonic() + 5
            while not until() and time.monotonic() < end:
                app.processEvents()
            assert until(), calls
        cleanmic.CLEAN = FakeClean()
        try:
            s.set("mic_clean_master", "mic2")
            s.set("mic_clean", True)
            wait(lambda: ("start", "mic2", "strong") in calls)
            s.set("mic_clean_amount", 20)
            assert calls[-1] == ("set", 20), calls
            s.set("mic_clean", False)
            wait(lambda: calls[-1] == "stop")
        finally:
            cleanmic.CLEAN = real

    @step("what you just triggered: a block on top of every program, said to screen readers; off: none")
    def _():
        import itertools
        from unhindered import engine as he
        s.set("trigger_block", True)
        n = next(he._FIRED_N)
        he._FIRED_N = itertools.count(n + 1)
        w.runner.engine.fired.append((n, time.monotonic(), "Raise eyebrows, 3 times", "Loupe on/off"))
        end = time.monotonic() + 2.0
        while time.monotonic() < end and not (w.trigger_block is not None and w.trigger_block.isVisible()):
            app.processEvents()
        b = w.trigger_block
        assert b is not None and b.isVisible() and "Raise eyebrows, 3 times" in b.text(), b and b.text()
        assert b.last_announcement == "Raise eyebrows, 3 times: Loupe on/off"
        s.set("trigger_block", False)
        end = time.monotonic() + 1.0
        while time.monotonic() < end and b.isVisible():
            app.processEvents()
        assert not b.isVisible()
        s.set("trigger_block", True)

    @step("new pad")
    def _():
        answer("MyPad"); click(w.page("Pads"), "New")
        assert "MyPad" in pads.load(), list(pads.load())

    from PySide6.QtCore import QEvent
    only = os.environ.get("APP_STEPS")          # (while working on one: only the steps with this text in their name;
    for name, fn in steps:                      # several texts separated by "|")
        if only and not any(o in name for o in only.split("|")):
            continue
        # (discarded widgets go now, as the app's own event loop does: processEvents() in a step leaves them, and every
        # restyling in the check then took them along: 10 s instead of 2)
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        try:
            fn()
            print("ACT", name, "ok")
        except Exception as e:
            import traceback                            # where in the step (a bare assert says nothing else)
            here = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__]
            at = " at line %d: %s" % (here[-1].lineno, here[-1].line) if here else ""
            print("ACT", name, "FAIL", repr(e) + at)


def churn(w):
    """Change every setting on every page while frames run, as a person moving the controls would: each slider to its
    minimum, maximum and back, each checkbox off and on, each dropdown through all its choices. Prints CHURN with the
    number of changes, the frames meanwhile and the slowest single change (ms)."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QSlider
    QDialog.exec = lambda self: QDialog.Rejected        # a choice that opens a dialog: closed at once
    QFileDialog.getOpenFileName = QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
    changes, slowest, start, timings = 0, (0.0, ""), FRAMES[0], []

    def trace(*what):
        if os.environ.get("CHURN_TRACE"):
            print("TRY", *what, flush=True)

    def usable(widget):
        """Still on the page and usable (a rebuilt table discards its old rows; nobody can click those)."""
        try:
            return widget.isVisibleTo(page) and widget.isEnabled()
        except RuntimeError:                    # (already deleted)
            return False

    def settle(what):
        nonlocal changes, slowest
        t = time.perf_counter()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)    # discarded rows go now (they cannot be clicked)
        ms = (time.perf_counter() - t) * 1000
        changes += 1
        timings.append((ms, what))
        if ms > slowest[0]:
            slowest = (ms, what)
        if changes % 25 == 0:                   # let the tracker take over the settings between frames
            end = time.monotonic() + 0.05
            while time.monotonic() < end:
                app.processEvents()
    for name, _ in w.pages:
        if name in ("Profiles",):               # (switching profiles there is what the act steps test)
            continue
        w.open_page(name)
        page = w.page(name)
        app.processEvents()
        print("CHURN page", name, changes, "%.1f" % time.monotonic(), flush=True)
        for sl in page.findChildren(QSlider):
            if not usable(sl):
                continue
            v = sl.value()
            for x in (sl.minimum(), sl.maximum(), v):
                trace(name, "slider", x)
                sl.setValue(x)
                settle("%s slider %s" % (name, x))
        for cb in page.findChildren(QCheckBox):
            for _ in range(2):
                if not usable(cb):
                    break
                trace(name, "check", cb.text())
                cb.click()
                settle("%s check %s" % (name, cb.text()[:30]))
        for co in page.findChildren(QComboBox):
            if not usable(co):
                continue
            v = co.currentIndex()
            for i in list(range(min(co.count(), 12))) + [v]:
                if not usable(co):
                    break
                trace(name, "combo", co.itemText(i))
                co.setCurrentIndex(i)
                settle("%s combo %s" % (name, co.itemText(i)[:30]))
    print("CHURN slowest:", "; ".join("%.0f ms %s" % t for t in sorted(timings, reverse=True)[:8]))
    print("CHURN %d changes, %d frames, slowest %.0f ms (%s)" % (changes, FRAMES[0] - start, *slowest))


def fresh(w):
    """Start fresh (General page): everything in the settings folder goes into a backup, nothing is written back on
    the way out, the app restarts (not here: the restart is replaced); then putting that backup back."""
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    from unhindered import backups
    from unhindered.system import config_dir
    name = "backups: one made by hand; start fresh into a backup, nothing written back, the backup put back"
    restarts = []
    try:
        w.restart = lambda: restarts.append(1)
        before = sorted(p.name for p in config_dir().iterdir())
        assert "config.toml" in before, before
        click(w.page("General"), "Make a backup now")   # (a copy: the settings stay)
        assert len(backups.backups()) == 1 and sorted(p.name for p in backups.backups()[0].iterdir()) == before
        assert sorted(p.name for p in config_dir().iterdir()) == before and "Backup made" in w.page(
            "General").backup_note.text()
        real_q = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        try:
            click(w.page("General"), "Start fresh…")
        finally:
            QMessageBox.question = real_q
        assert restarts == [1] and list(config_dir().iterdir()) == [], list(config_dir().iterdir())
        made = backups.backups()
        assert made and sorted(p.name for p in made[0].iterdir()) == before
        w.store.set("text_scale", 1.3)
        w.store.save()                                  # (the old settings are not written back)
        assert list(config_dir().iterdir()) == []
        real_item = QInputDialog.getItem
        QInputDialog.getItem = staticmethod(lambda parent, title, text, items, *a, **k: (items[0], True))
        try:
            click(w.page("General"), "Put a backup back…")
        finally:
            QInputDialog.getItem = real_item
        assert restarts == [1, 1] and sorted(p.name for p in config_dir().iterdir()) == before
        print("ACT", name, "ok")
    except Exception as e:
        print("ACT", name, "FAIL", repr(e))


SHOT_WINDOW = (1100, 760)


def page_settings(page):
    """What a page holds, for its help page: per card (in the page's order) its title, its text and every named
    setting with its help, as the settings search sees them (rows of lists and hidden settings left out)."""
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QWidget
    from unhindered.ui import settingsearch
    from unhindered.ui.widgets import Card
    inner = page.widget() if hasattr(page, "widget") and callable(page.widget) else page
    cards = []
    for card in inner.findChildren(Card):
        if not card.isVisibleTo(inner) or not card.title:
            continue
        items, seen = [], set()
        for c in card.findChildren(QWidget):
            if not isinstance(c, settingsearch.CONTROLS) or not c.isVisibleTo(inner):
                continue
            if isinstance(c.parentWidget(), (QComboBox, QAbstractSpinBox)) or type(c).__name__ == "QScrollBar":
                continue
            if settingsearch.in_list(c, inner) or c.property("searchless"):
                continue
            p = c.parentWidget()
            while p is not None and not isinstance(p, Card):
                p = p.parentWidget()
            if p is not card:                       # (a card inside this card lists its own)
                continue
            what = c.accessibleName() or (c.text() if isinstance(c, QAbstractButton) else "")
            what = " ".join(what.replace("&", "").split())
            if not what or what in seen:
                continue
            seen.add(what)
            items.append([what, " ".join(c.accessibleDescription().split())])
        if items or card.about:
            cards.append({"card": card.title, "about": " ".join(card.about.split()), "items": items, "widget": card})
    return cards


MAP_W, MAP_H = 380, 900                         # the page map's largest size (the cards themselves come at 1:1)


def page_pictures(page, out, stem):
    """The help pictures of one page: <stem>-<n>.png = card n as it shows (1:1), <stem>.png = a small map of the
    whole page with each card's number on it. Returns the cards (page_settings) with their numbers."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
    from unhindered.ui import theme
    inner = page.widget() if hasattr(page, "widget") and callable(page.widget) else page
    cards = page_settings(page)
    whole = inner.grab().toImage()
    scale = min(MAP_W / max(whole.width(), 1), MAP_H / max(whole.height(), 1), 1.0)
    small = whole.scaled(round(whole.width() * scale), round(whole.height() * scale), Qt.KeepAspectRatio,
                         Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
    p = QPainter(small)
    p.setRenderHint(QPainter.Antialiasing)
    font = QFont(p.font())
    font.setPixelSize(13)
    font.setBold(True)
    p.setFont(font)
    for n, card in enumerate(cards, 1):
        w = card.pop("widget")
        top = w.mapTo(inner, w.rect().topLeft())
        box = QRectF(top.x() * scale, top.y() * scale, w.width() * scale, w.height() * scale)
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 4, 4)
        badge = QRectF(box.left() + 4, box.top() + 4, 22, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(badge)
        p.setPen(QColor(theme.ON_ACCENT))
        p.drawText(badge, Qt.AlignCenter, str(n))
        w.grab().save(str(out / ("%s-%d.png" % (stem, n))))
        card["shot"] = n
    p.end()
    small.save(str(out / (stem + ".png")))
    return cards


def shots(w, names):
    """The help pictures of every page as it shows after a moment (page_pictures), in the folder SHOTS."""
    from PySide6.QtWidgets import QApplication
    from unhindered import helppages
    out = Path(SHOTS)
    out.mkdir(parents=True, exist_ok=True)
    w.resize(*SHOT_WINDOW)                      # (about the help's own width: shown 1:1, the text stays sharp)
    settle(0.5)
    for name in [n for n in names if n != "Help"]:     # (the Help page shows these pages)
        w.open_page(name)
        settle(2.5)
        stem = helppages.file_name(name)
        cards = page_pictures(w.page(name), out, stem)
        (out / (stem + ".json")).write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
        QApplication.processEvents()
    print("SHOTS", len(names))
    w.quit()


def go():
    w = next(w for w in app.topLevelWidgets() if type(w).__name__ == "Window")
    names = [n for n, _ in w.pages]
    if SHOTS:
        shots(w, names)
        return

    def step(i):
        if i == len(names):
            print("PAGES", len(names))
            act(w)
            if os.environ.get("APP_STEPS"):
                w.quit()
                return
            churn(w)
            fresh(w)                            # (last: it stops the tracker and moves the settings away)
            w.quit()
            return
        w.open_page(names[i])
        QTimer.singleShot(int(PAGE_S * 1000), lambda: step(i + 1))
    step(0)


QTimer.singleShot(int(START_S * 1000), go)
import unhindered.cli as cli  # noqa: E402
cli.main(["--settings"])
print("FRAMES", FRAMES[0])
