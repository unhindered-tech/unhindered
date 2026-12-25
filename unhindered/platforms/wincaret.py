"""The text cursor and typing in any program on Windows (caret.CaretWatcher and caret.TypingEcho, same signals and
methods), through UI Automation (winuia.py) and, for its place, the caret Windows itself keeps.

Unlike on Linux programs send no report of each letter: the keys come from winkeys.py, and the program is then asked
for the text before its cursor. Only when that ends with what was typed does it count as typing in a program that
reports its text (so a hidden password prompt in a terminal, or a page that changes by itself, never does)."""
import os
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from . import winuia

POLL_MS = 120           # how often the cursor's place is asked while it is followed
WAIT_S, STEP_S = 0.35, 0.02     # a typed letter shows up in the program's text within this long
BEFORE = 200            # characters asked for before the cursor
MATCH = 12              # ... whose last few have to be what was typed


def to_qt(box, screens=None):
    """A rectangle in real pixels (Windows) -> in Qt's measure: with display scaling (125 %, 150 % ...) each screen
    keeps its top left corner and is counted in larger units from there."""
    if box is None:
        return None
    from PySide6.QtGui import QGuiApplication
    x, y, w, h = box
    for s in screens if screens is not None else QGuiApplication.screens():
        g, k = s.geometry(), s.devicePixelRatio()
        if k != 1 and g.x() <= x < g.x() + g.width() * k and g.y() <= y < g.y() + g.height() * k:
            return (round(g.x() + (x - g.x()) / k), round(g.y() + (y - g.y()) / k), max(1, round(w / k)), round(h / k))
    return box


class CaretWatcher(QObject):
    """moved(x, y, w, h): the caret's rectangle on the screen, each time it moves."""
    moved = Signal(int, int, int, int)
    _place = Signal(object)

    def __init__(self, run=None):
        super().__init__()
        self.error = self.timer = self.last = self.focus = self.field = None
        self.busy = False
        self._place.connect(self._placed)

    def start(self):
        self.timer = QTimer(self, interval=POLL_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        return True

    def stop(self):
        if self.timer is not None:
            self.timer.stop()
            self.timer = None

    def refresh(self):
        """Ask where the cursor is (in the background); moved is sent when that changed."""
        if self.busy:
            return
        self.busy = True
        winuia.JOBS.put((self._look, [], None)) if winuia.THREAD is not None else winuia.ask(self._look)

    def _look(self):
        rect = None
        try:
            rect = self._rect()
        finally:
            self._place.emit(rect)

    @staticmethod
    def _rect():
        from ..caret import windows_caret
        if winuia.front_pid() == os.getpid():
            return None                         # (this program's own fields: never asked)
        rect = windows_caret()
        if rect is None:
            f = winuia.focused()
            rect = f.caret_rect() if f is not None else None
        return to_qt(rect)

    @Slot(object)
    def _placed(self, rect):
        self.busy = False
        if rect is not None and rect != self.last:
            self.last = rect
            self.moved.emit(*rect)

    # --- the text field with the keyboard --------------------------------------------------------------------
    def own(self, pid):
        return pid == os.getpid()

    def pid_of(self, pid):
        return pid                              # (what names a program here is its process)

    def text_at_caret(self):
        """(the text of the field with the keyboard, the cursor's place in it), or None."""
        def work():
            f = winuia.focused()
            got = f.whole() if f is not None else None
            return (f, got, f.key(), winuia.front_pid()) if got else None
        got = winuia.ask(work, 3.0)
        if got is None:
            return None
        self.field, text, key, pid = got
        self.focus = (pid, key)
        return text

    def range_boxes(self, start, end):
        """The screen rectangles of text[start:end] in the field read from, one per line."""
        f = self.field
        got = winuia.ask(lambda: f.boxes(start, end), 1.0) if f is not None and end > start else None
        return [to_qt(b) for b in got or []]

    def caret_offset(self):
        def work():
            f = winuia.focused()
            c = f.caret() if f is not None else None
            return f.place(c) if c is not None else None
        return winuia.ask(work)

    def extents(self, *_):
        """The cursor's rectangle now."""
        return winuia.ask(self._rect)

    def _text(self, start, end):
        def work():
            f = winuia.focused()
            return f.slice(start, end) if f is not None and f.pattern is not None else None
        return winuia.ask(work)


class TypingEcho(CaretWatcher):
    word = Signal(str)
    letter = Signal(str)
    typing = Signal(str, int)
    reports = Signal(object)                    # a program (its process) reported typing through UI Automation
    _seen = Signal(object)
    typed = keyboard_word = None
    keys = None                                 # the keyboard's typing (winkeys.KeyTyping): set before start()
    before = word_before = word_end = word_sep = None
    typed_at = None

    def start(self):
        if self.keys is None:
            self.error = "the keyboard cannot be followed"
            return False
        self.pending, self.asking = [], False
        self._seen.connect(self._answer)
        self.keys.letter.connect(self._letter)
        self.keys.word.connect(self._word)
        self.keys.typing.connect(self._typing)
        return True

    def stop(self):
        if self.keys is not None:
            for sig, slot in ((self.keys.letter, self._letter), (self.keys.word, self._word),
                              (self.keys.typing, self._typing)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            self.keys = None
        super().stop()

    @Slot(str, int, str)
    def _letter(self, ch, _pid, _cls):
        self.pending.append(("letter", ch))

    @Slot(str, int, str)
    def _word(self, w, _pid, _cls):
        self.pending.append(("word", w))

    @Slot(str, int, str)
    def _typing(self, partial, pid, _cls):
        self.pending.append(("typing", partial))
        if self.keys.state.line is None:        # (the cursor moved, a shortcut: the word is over)
            self.pending = []
            if self.typed_at is not None:
                self.typed_at = None
                self.typing.emit("", -1)
            return
        if not self.asking:
            self._ask()

    def _ask(self):
        """Ask the program for the text before its cursor, until it ends with what was typed."""
        events, self.pending, self.asking = self.pending, [], True
        tail = self.keys.state.line[-MATCH:]

        def work():
            end, got = time.monotonic() + WAIT_S, None
            try:
                pid = winuia.front_pid()
                while time.monotonic() < end:
                    f = winuia.focused()
                    c = f.caret() if f is not None else None
                    if c is None:
                        break
                    text = f.before(c, BEFORE)
                    if text.endswith(tail):
                        got = (pid, f.key(), f.place(c), text)
                        break
                    time.sleep(STEP_S)
            finally:
                self._seen.emit((events, got))
        if winuia.THREAD is None:
            winuia.ask(lambda: None)
        winuia.JOBS.put((work, [], None))

    @Slot(object)
    def _answer(self, answer):
        events, got = answer
        self.asking = False
        if self.keys is None:
            return
        if self.pending:                        # (typed on meanwhile: the newest state is what counts)
            self.pending = events + self.pending
            if self.keys.state.line is None:
                self.pending = []
            else:
                self._ask()
                if got is None:
                    return
                events = []
        if got is None or not events:
            return
        pid, key, at, text = got
        self.reports.emit(pid)
        self.focus, self.typed_at = (pid, key), (pid, key, at)
        partial = next((t for kind, t in reversed(events) if kind == "typing"), "")
        for kind, what in events:
            if kind == "letter":
                self.letter.emit(what)
            elif kind == "word":
                i = text.rfind(what, 0, len(text) - len(partial))
                if i < 0:
                    continue
                self.word_before = text[:i]
                self.word_end = at - (len(text) - i - len(what))
                self.word_sep = text[i + len(what):i + len(what) + 1]
                self.word.emit(what)
        self.before = text[:len(text) - len(partial)]
        self.typing.emit(partial, at)
