"""Word prediction in any program: a strip with suggestions for the word being typed (pads.word_suggestions: frequent
words that start with it, spelling corrections, mix-ups). A click on one, or a "Pick a word suggestion" binding (any
gesture, sound, word, key or switch), types the rest of the word and a space; each suggestion shows what picks it.
With "choose with the head" one suggestion is lit and turning the head moves the light (engine.py), a binding picks
the lit one. The strip never takes the keyboard from the program you type in.

Where it shows (app key suggest_place): under the text cursor when the program says where that is (else at the bottom
middle of the screen), always at the bottom / top middle, or where the person dragged it (by its handle; "mine",
suggest_pos); its text size (suggest_size) and how many suggestions (suggest_count)."""
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..i18n import tr
from . import rounded, theme

MAX_SHOWN = 8                   # at most this many suggestions
PLACES = ("cursor", "bottom", "top", "mine")
SIZES = (1.0, 1.25, 1.5, 2.0)   # text size, x the app's normal size
BASE_PT = 10
EDGE_GAP = 40                   # px between the strip and the screen's edge (docked)


class SuggestStrip(QWidget):
    picked = Signal(int)                        # index of the suggestion clicked
    moved = Signal(int, int)                    # dragged by its handle to (x, y)
    chosen = Signal(str)                        # after ✕: "hide", "never" (in this program) or "off"; ⚙: "settings"

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        rounded.see_through(self)               # (outside the rounded corners: the program behind, not black)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("suggest")
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 4, 6, 4)
        h.setSpacing(4)
        self.grip = QLabel("⠿")                 # (drag the strip by it)
        self.grip.setObjectName("grip")
        self.grip.setCursor(Qt.SizeAllCursor)
        self.grip.setAccessibleName(tr("Move the suggestions"))
        h.addWidget(self.grip)
        self._drag = None
        self.pos_mine = None                    # where the person put it (place "mine")
        self.buttons, self.hints, self.cells = [], [], []
        for k in range(MAX_SHOWN):              # each suggestion: the word, and under it what picks it (if bound)
            cell = QWidget()
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(1)
            b = QPushButton()
            b.setFocusPolicy(Qt.NoFocus)        # (a click must not take the keyboard)
            b.clicked.connect(lambda _=False, k=k: self.picked.emit(k))
            v.addWidget(b)
            hint = QLabel()
            hint.setObjectName("hint")
            hint.setAlignment(Qt.AlignHCenter)
            hint.hide()
            v.addWidget(hint)
            h.addWidget(cell)
            self.buttons.append(b)
            self.hints.append(hint)
            self.cells.append(cell)
        # ✕: the choices instead of the words: hide them now, never in this program, word suggestions off
        self.close_button = QPushButton("✕")
        self.close_button.setFocusPolicy(Qt.NoFocus)
        self.close_button.setAccessibleName(tr("Stop these suggestions"))
        self.close_button.setToolTip(tr("Hide them, never in this program, or switch word suggestions off"))
        self.close_button.clicked.connect(self._options)
        self.options = []
        for key, text in (("hide", tr("Hide")), ("never", ""), ("off", tr("Switch word suggestions off"))):
            b = QPushButton(text)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: self._chose(key))
            b.hide()
            h.addWidget(b)
            self.options.append((key, b))
        self.settings_button = QPushButton("⚙")      # (the suggestions' settings in Unhindered)
        self.settings_button.setFocusPolicy(Qt.NoFocus)
        self.settings_button.setAccessibleName(tr("Settings of the word suggestions"))
        self.settings_button.setToolTip(tr("Settings of the word suggestions (Unhindered, Reading & writing)"))
        self.settings_button.clicked.connect(lambda: self._chose("settings"))
        h.addWidget(self.settings_button)
        h.addWidget(self.close_button)
        self.program = ""                       # the program typed in (its name: "Never in …"); "" = not known
        self.choosing = False
        self.words, self.lit = [], None
        self.labels = [""] * MAX_SHOWN          # what picks each suggestion (its binding's trigger), "" = a click
        self.lit_label = ""                     # what picks the lit one (chosen with the head)
        self.place, self.size, self.count = "cursor", 1.0, 5
        self._style()

    def setup(self, place="cursor", size=1.0, count=5):
        """The person's choices: where (PLACES), text size (x normal), how many suggestions."""
        place = place if place in PLACES else "cursor"
        count = max(1, min(int(count or 5), MAX_SHOWN))
        if (place, size, count) != (self.place, self.size, self.count):
            self.place, self.size, self.count = place, float(size or 1.0), count
            self._style()

    def paintEvent(self, ev):
        rounded.paint_box(self, theme.PANEL, theme.EDGE, 1)

    def _style(self):
        pt = round(BASE_PT * self.size)
        self.setStyleSheet(
            "#suggest { background: transparent; border: none; }"
            "#suggest QPushButton { font-size: %dpt; min-height: %dpx; padding: 2px 10px; }"
            "#suggest QPushButton[lit=\"true\"] { background: %s; color: %s; border: 2px solid %s; }"
            "#suggest #grip { color: %s; font-size: %dpt; padding: 0 4px; }"
            "#suggest #hint { color: %s; font-size: %dpt; }" % (
                pt, round(28 * self.size), theme.ACCENT, theme.ON_ACCENT, theme.FOCUS,
                theme.FAINT, pt + 4, theme.FAINT, max(8, round(pt * 0.6))))

    def set_lit(self, k):
        """Light up suggestion k (chosen with the head), None = none."""
        k = k if k is not None and 0 <= k < len(self.words) else None
        if k == self.lit:
            return
        self.lit = k
        for i, b in enumerate(self.buttons):
            b.setProperty("lit", i == k)
            b.style().unpolish(b)
            b.style().polish(b)
        self._texts()
        if self.isVisible():
            self.adjustSize()

    def _texts(self):
        labs = []
        for k in range(len(self.words)):
            lab = self.labels[k] if k < len(self.labels) else ""
            labs.append(lab or (self.lit_label if k == self.lit else ""))
        for k, b in enumerate(self.buttons[:len(self.words)]):
            lab = labs[k]
            b.setText(self.words[k])            # (the word alone; what picks it in small letters under it)
            self.hints[k].setText(lab)
            self.hints[k].setVisible(any(labs))     # (all keep the room when one has a hint: the words line up)
            b.setAccessibleName(self.words[k])
            b.setAccessibleDescription(lab)

    def _options(self):
        """✕ clicked: the choices take the words' place (a click on the strip never ends the word being typed, so
        they stay until one is picked or typing goes on)."""
        self.choosing = not self.choosing
        for k, cell in enumerate(self.cells):
            cell.setVisible(not self.choosing and k < len(self.words))
        for key, b in self.options:
            if key == "never":
                b.setText(tr("Never in %s") % self.program if self.program else "")
            b.setVisible(self.choosing and (key != "never" or bool(self.program)))
        self.close_button.setText("←" if self.choosing else "✕")
        self.close_button.setAccessibleName(tr("Back to the suggestions") if self.choosing
                                            else tr("Stop these suggestions"))
        self.adjustSize()

    def _chose(self, key):
        if self.choosing:
            self._options()
        self.hide()
        self.chosen.emit(key)

    def show_words(self, words, below):
        """words: the suggestions; below: (x, y, w, h) of the text cursor on the screen, "dock" (the cursor's place is
        not known) or None (hide)."""
        if self.choosing:                       # (new words: the choices go)
            self._options()
        self.words = list(words[:self.count])
        if not self.words or below is None:
            self.hide()
            return
        for k, cell in enumerate(self.cells):
            cell.setVisible(k < len(self.words))
        if self.lit is not None and self.lit >= len(self.words):
            self.set_lit(len(self.words) - 1)
        self._texts()
        self.adjustSize()
        from PySide6.QtGui import QCursor, QGuiApplication
        from PySide6.QtCore import QPoint
        if self.place == "mine" and self.pos_mine is not None and QGuiApplication.screenAt(self.pos_mine):
            self.move(self.pos_mine)
            self.show()
            return
        if below == "dock" or self.place != "cursor":
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            g = screen.availableGeometry()
            y = g.y() + EDGE_GAP if self.place == "top" else g.bottom() - self.height() - EDGE_GAP
            self.move(g.x() + (g.width() - self.width()) // 2, y)
            self.show()
            return
        x, y, _, h = below
        screen = QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        top = y + h + 6
        if top + self.height() > g.bottom():    # (no room below: above the line)
            top = y - self.height() - 6
        self.move(min(max(x, g.x()), g.right() - self.width()), max(top, g.y()))
        self.show()

    # -- dragging (by the handle, or the strip's edge) -----------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.pos_mine = QPoint(self.pos())
            self.moved.emit(self.x(), self.y())
