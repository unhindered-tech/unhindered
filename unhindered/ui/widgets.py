"""Building blocks: the settings store, pages with cards of setting rows, and live views."""

from PySide6.QtCore import QEvent, QLineF, QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu,
                               QSizePolicy, QPushButton, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from ..keynames import from_event
from ..config import load_calibration, load_config, save_config
from ..keynames import text as keys_text
from . import theme
from ..i18n import tr


class Store(QObject):
    """The settings being edited: one flat dict (app + active profile, config.py). Every change is
    saved shortly after (debounced) and handed to the running engine at once."""
    changed = Signal(str)                   # key ("*" = everything, e.g. another profile)
    saved = Signal()                        # written to the files

    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.cal = load_calibration()
        self.listeners = []                 # callables(cfg, cal): the engine
        self.dirty = False                  # unsaved changes (nothing is written without one)
        self.base_profile = None            # the person's own profile while a program's profile is in use
        self._timer = QTimer(singleShot=True, interval=300)
        self._timer.timeout.connect(self.save)

    def get(self, key):
        return self.cfg[key]

    def set(self, key, value):
        if key == "bindings":                   # only valid bindings reach the engine (as when loading a profile)
            from ..bindings import clean
            value = clean(value)
        if self.cfg.get(key) == value:
            return
        self.cfg[key] = value
        self.dirty = True
        self._push()
        self.changed.emit(key)

    def _push(self):
        self._timer.start()
        for f in self.listeners:
            f(dict(self.cfg), self.cal)

    def save(self, force=False):
        if self.dirty or force:
            save_config(self.cfg, self.base_profile)
            self.dirty = False
            self.saved.emit()

    def reload(self, profile=None):
        """Read the files again (another profile, after calibration)."""
        self._timer.stop()
        self.save()
        self.cfg = load_config(profile)
        self.dirty = profile is not None    # config.toml must name the new active profile
        self.cal = load_calibration()
        for f in self.listeners:
            f(dict(self.cfg), self.cal)
        self.changed.emit("*")


class Switch(QCheckBox):
    """An on/off toggle switch (a sliding knob in a track, with optional text beside it). A checkbox underneath:
    the same signals, Space toggles it, screen readers say on / off. At least 26 px high (something to point at)."""
    W, H = 40, 22

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        from PySide6.QtCore import QSize
        tw = self.fontMetrics().horizontalAdvance(self.text()) + 8 if self.text() else 0
        return QSize(self.W + 4 + tw, max(self.H + 6, self.fontMetrics().height() + 6))

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        y = (self.height() - self.H) / 2
        track = QRectF(2, y, self.W, self.H)
        # on: filled with the accent, the knob in the colour meant for things on the accent; off: an outlined track
        # with the knob in the edge colour (a filled off track and its knob were both white in high contrast)
        p.setPen(QPen(QColor(theme.TEXT), 2) if self.hasFocus() else QPen(QColor(theme.ACCENT if on else theme.EDGE),
                                                                          1.5))
        colour = QColor(theme.ACCENT if on else theme.PANEL)
        if not enabled:
            colour.setAlpha(110)
        p.setBrush(colour)
        p.drawRoundedRect(track, self.H / 2, self.H / 2)
        d = self.H - 6
        knob = QRectF(track.right() - d - 3 if on else track.left() + 3, y + 3, d, d)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.LINE if not enabled else theme.ON_ACCENT if on else theme.EDGE))
        p.drawEllipse(knob)
        if self.text():
            p.setPen(QColor(theme.TEXT if enabled else theme.FAINT))
            p.drawText(QRectF(track.right() + 8, 0, self.width() - track.right() - 8, self.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


def record_icon():
    """A red dot: the usual sign for recording, in front of every button that records."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    # (light look: a white ring, for the dot on a blue button)
    p.setPen(QPen(QColor(theme.KNOB), 3) if theme.LOOK == "light" else Qt.NoPen)
    p.setBrush(QColor(theme.BAD))
    p.drawEllipse(5, 5, 22, 22)
    p.end()
    return QIcon(pm)


def recording(button):
    """A button (or menu action) that records: the red dot in front of its words."""
    button.setIcon(record_icon())
    button.setProperty("records", True)     # (another look: the dot in its red, theme.relook)
    return button


def named(widget, text):
    """Give a control the name a screen reader says (already translated text); returns the control."""
    widget.setAccessibleName(text)
    return widget


HEADINGS = {"title": 1, "cardtitle": 2}         # label kinds screen readers get as headings (their level)
_HEADINGS = []


def install_headings():
    """Page and card titles are headings for screen readers (they jump from one to the next: NVDA's H, Orca's H).
    Qt gives every label the plain text role; a factory gives these the heading role."""
    from PySide6.QtGui import QAccessible
    from PySide6.QtWidgets import QAccessibleWidget
    if _HEADINGS:
        return

    class Heading(QAccessibleWidget):
        def __init__(self, widget):
            super().__init__(widget, QAccessible.Role.Heading)
            self.label = widget

        def text(self, kind):
            if kind == QAccessible.Text.Name:
                return self.label.accessibleName() or self.label.text()
            return super().text(kind)

    def factory(_key, obj):
        if isinstance(obj, QLabel) and obj.objectName() in HEADINGS:
            made = Heading(obj)
            _HEADINGS.append(made)              # (Python must keep it: Qt holds it as long as the label lives)
            obj.destroyed.connect(lambda *_: _HEADINGS.remove(made) if made in _HEADINGS else None)
            return made
        return None
    _HEADINGS.append(factory)
    QAccessible.installFactory(factory)


def label(text, name=None, wrap=False):
    w = QLabel(tr(text))
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    if wrap:
        w.setMinimumWidth(40)               # wraps to any width (bigger text must not make pages scroll sideways)
    return w


class WrapButton(QPushButton):
    """A button whose words wrap onto more lines when there is not room for them on one (a long quick-add button made
    pages scroll sideways with big letters). text() gives its words, as a plain button's would."""

    def __init__(self, text=""):
        super().__init__()
        self._text = ""
        self._label = QLabel()
        self._label.setWordWrap(True)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 5, 12, 5)
        lay.addWidget(self._label)
        pol = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)
        self.setText(text)

    def setText(self, text):
        self._text = text
        self._label.setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()

    def text(self):
        return self._text

    def sizeHint(self):
        from PySide6.QtCore import QSize
        fm = self._label.fontMetrics()
        return QSize(fm.horizontalAdvance(self._text) + 30, max(fm.height() + 14, 28))

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(min(self.sizeHint().width(), 140), self.heightForWidth(140))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(self._label.heightForWidth(max(width - 24, 20)) + 12, 28)


def button(text):
    """A button for these words: one that wraps them when they are long."""
    return WrapButton(text) if len(text) > 28 else QPushButton(text)


class FlowLayout(QLayout):
    """Lays its widgets out left to right and wraps to a new line when the width runs out (a row of buttons that would
    otherwise make the page scroll sideways with big text or a narrow window)."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self.items, self.gap = [], spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.items.append(item)

    def addStretch(self, _=1):                  # (a row's stretch at its end: nothing to do when wrapping)
        pass

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        m = self.contentsMargins()
        return self._lay(QRectF(0, 0, width - m.left() - m.right(), 0), False) + m.top() + m.bottom()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        m = self.contentsMargins()              # (the layout's own margins: they were ignored)
        self._lay(QRectF(rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())), True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        from PySide6.QtCore import QSize
        size = QSize()
        for it in self.items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _lay(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for it in self.items:
            if it.widget() is not None and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            hint = it.sizeHint()
            w, h = hint.width(), hint.height()
            if rect.width() > 0 and w > rect.width():   # (wider than the row: the row's width, and taller if it wraps)
                w = max(int(rect.width()), it.minimumSize().width())
                if it.hasHeightForWidth():
                    h = max(h if w >= hint.width() else 0, it.heightForWidth(w))
            if x + w > rect.right() and line > 0:
                x, y, line = rect.x(), y + line + self.gap, 0
            if apply:
                from PySide6.QtCore import QRect
                it.setGeometry(QRect(int(x), int(y), w, h))
            x += w + self.gap
            line = max(line, h)
        return int(y + line - rect.y())


HELP_MODES = ("text", "icon", "off")    # how help texts show (app key help_display): beside the setting, as a "?"
HELP = [HELP_MODES[1]]                       # beside it (hover or click), or not at all. Screen readers get them either way.
_CARDS = []                             # weak references to every card, to switch the help texts live


def set_help_mode(mode):
    """Show the help texts of every card as text, as "?" icons, or not at all (at once)."""
    HELP[0] = mode if mode in HELP_MODES else HELP_MODES[1]
    alive = []
    for ref in _CARDS:
        card = ref()
        if card is not None:
            alive.append(ref)
            try:
                card.show_helps()
            except RuntimeError:                # (its Qt object is gone)
                alive.pop()
    _CARDS[:] = alive


def help_icon(text):
    """A round "?" that shows the help text when hovered or clicked (no keyboard stop: the control it belongs to
    carries the same text as its description for screen readers)."""
    from PySide6.QtWidgets import QToolTip
    b = QPushButton("?")
    b.setObjectName("helpicon")
    b.setFocusPolicy(Qt.NoFocus)
    b.setToolTip(text)
    b.setProperty("searchless", True)
    b.setAccessibleName(tr("Help"))
    b.setAccessibleDescription(text)
    b.clicked.connect(lambda: QToolTip.showText(b.mapToGlobal(QPoint(0, b.height())), text, b))
    return b


class Card(QFrame):
    """A titled box of setting rows: label | control | value | help. The help texts show as text, as "?" icons
    lined up in the help column, or not at all (set_help_mode)."""

    def __init__(self, title, help_text=None):
        super().__init__()
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(8)
        self.title = tr(title) if title else ""     # (the settings search names the card a setting is in)
        self.about = tr(help_text) if help_text else ""     # (the help pages list it)
        self.head = None                        # the title's row (an "Experimental" tag can join it)
        if title:
            self.head = QHBoxLayout()
            self.head.setContentsMargins(0, 0, 0, 0)
            self.head.addWidget(label(title, "cardtitle"))
            self.head.addStretch(1)
            outer.addLayout(self.head)
        self.about_label = self.about_icon = None
        if help_text:
            self.about_label = label(help_text, "help", wrap=True)
            outer.addWidget(self.about_label)
            if self.head is not None:
                self.about_icon = help_icon(tr(help_text))
                self.head.insertWidget(1, self.about_icon)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(3, 1)
        outer.addLayout(self.grid)
        self.row = 0
        self.helps, self.narrow = [], False     # (help label, its row, row has a name); help under the control?
        self.names = []                         # the rows' name labels
        self.hidden_rows = set()                # rows hidden by set_row_visible (their help stays hidden too)
        import weakref
        _CARDS.append(weakref.ref(self))
        self.show_helps()

    NARROW_CHARS = 95       # narrower than this many average letters (big text, a small window): help under the control

    def add(self, name, widget, value=None, help_text=""):
        """A row: name | control | value | help. Without a name the control starts in the first column (a checkbox
        carries its own text; an empty name column in front of it made wide pages with bigger text). When the card is
        narrow for its text size, the help goes on its own line under the control (a column a few words wide)."""
        if name:
            lab = label(name)
            lab.setWordWrap(self.narrow)        # (names wrap only in a narrow card: at normal size they did needlessly)
            self.names.append(lab)
            self.grid.addWidget(lab, self.row, 0)
            self.grid.addWidget(widget, self.row, 1, 1, 1 if value is not None else 2)
            # screen readers: the row's name is the control's name (a label beside it is not linked by itself)
            # (a button keeps its own words as its name, or it would be called what stands beside it; the row's name
            # goes into its description)
            if isinstance(widget, QPushButton) and widget.text():
                widget.setProperty("rowname", lab.text())
                if not widget.accessibleDescription():
                    widget.setAccessibleDescription(". ".join(x for x in (lab.text(), tr(help_text) if help_text else "")
                                                              if x))
            else:
                plain = lab.text()
                lab.setText(plain.replace("&", "&&"))  # (a linked label reads "&" as a shortcut mark: "Keyboards _phrases")
                lab.setBuddy(widget)
                if not widget.accessibleName():
                    widget.setAccessibleName(plain)
        else:
            self.grid.addWidget(widget, self.row, 0, 1, 2 if value is not None else 3)
        if help_text and not widget.accessibleDescription():
            widget.setAccessibleDescription(tr(help_text))
        if value is not None:
            self.grid.addWidget(value, self.row, 2)
        if help_text:
            h = label(help_text, "help", wrap=True)
            icon = help_icon(tr(help_text))
            self.helps.append((h, self.row, bool(name), icon))
            self._place_help(h, self.row, bool(name))
            self.grid.addWidget(icon, self.row, 3, Qt.AlignLeft | Qt.AlignVCenter)
            self._show_help(h, icon, self.row)
        self.row += 2                           # (the row after: the help in narrow cards; empty otherwise)
        return widget

    def _show_help(self, h, icon, row):
        mode = HELP[0]
        h.setVisible(mode == "text" and row not in self.hidden_rows)
        icon.setVisible(mode == "icon" and row not in self.hidden_rows)

    def show_helps(self):
        """The help texts as the app's setting says (text, "?" icons, none)."""
        for h, row, _, icon in self.helps:
            self._show_help(h, icon, row)
        if self.about_label is not None:
            self.about_label.setVisible(HELP[0] == "text" or self.about_icon is None)
            if self.about_icon is not None:
                self.about_icon.setVisible(HELP[0] == "icon")
            if HELP[0] == "off" and self.about_icon is not None:
                self.about_label.setVisible(False)

    def _place_help(self, h, row, named):
        self.grid.removeWidget(h)
        if self.narrow:
            self.grid.addWidget(h, row + 1, 1 if named else 0, 1, 3 if named else 4)
        else:
            self.grid.addWidget(h, row, 3)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        narrow = self.width() < self.NARROW_CHARS * self.fontMetrics().averageCharWidth()
        if narrow != self.narrow:
            self.narrow = narrow
            for h, row, named, _ in self.helps:
                self._place_help(h, row, named)
            for lab in self.names:              # (a long name, "Hand gestures (camerapad, scrolling, ...)", wraps)
                lab.setWordWrap(narrow)

    def set_row_visible(self, widget, visible):
        """Show or hide the whole row of a control: its name, value and help too (a setting that does not apply
        to the current choice)."""
        i = self.grid.indexOf(widget)
        if i < 0:
            return
        row = self.grid.getItemPosition(i)[0]
        (self.hidden_rows.discard if visible else self.hidden_rows.add)(row)
        helps = {}
        for h, r, _, icon in self.helps:
            if r == row:
                helps = {h, icon}
                self._show_help(h, icon, r)
        for r in (row, row + 1):                # (the row after: its help in a narrow card)
            for c in range(4):
                item = self.grid.itemAtPosition(r, c)
                if item is not None and item.widget() is not None and item.widget() not in helps:
                    item.widget().setVisible(visible)

    def wide(self, widget):
        self.grid.addWidget(widget, self.row, 0, 1, 4)
        self.row += 1
        return widget


LAB_KEY = "experimental"         # app key: show the experimental parts (not yet tried enough to rely on)


def lab_tag():
    """The "Experimental" tag beside a title or a control."""
    t = label("Experimental", "lab")
    t.setToolTip(tr("Not yet tried enough to rely on: it may change, or not work for you."))
    return t


def lab(store, *widgets, show=None):
    """Experimental parts: shown only while General > "Show experimental features" is on (app key experimental).
    A card gets the tag beside its title. show (optional): the parts' own condition, for parts that also hide for
    other reasons; call the returned function when that condition changes."""
    for w in widgets:
        w.setProperty("experimental", True)
        if isinstance(w, Card) and w.head is not None:
            w.head.insertWidget(1, lab_tag())

    def apply(key="*"):
        if key not in (LAB_KEY, "*"):
            return
        on = bool(store.get(LAB_KEY)) and (show() if show else True)
        for w in widgets:
            w.setVisible(on)
    store.changed.connect(apply)
    apply()
    return apply


def lab_rows(store, card, *widgets):
    """Rows of a card (by their control) shown only while the experimental features are shown; the row's name
    gets "(experimental)"."""
    for w in widgets:
        w.setProperty("experimental", True)
        i = card.grid.indexOf(w)
        if i >= 0:
            r = card.grid.getItemPosition(i)[0]
            item = card.grid.itemAtPosition(r, 0)
            name = item.widget() if item is not None else None
            mark = "(%s)" % tr("experimental")
            if isinstance(name, QLabel) and name is not w and mark not in name.text():
                name.setText("%s %s" % (name.text(), mark))
            elif hasattr(w, "setText") and hasattr(w, "text") and w.text() and mark not in w.text():
                w.setText("%s %s" % (w.text(), mark))      # (a tick box or button carries its own words)

    def apply(key="*"):
        if key in (LAB_KEY, "*"):
            for w in widgets:
                card.set_row_visible(w, bool(store.get(LAB_KEY)))
    store.changed.connect(apply)
    apply()
    return apply


class Page(QScrollArea):
    """A scrolling page: a title, a line of help, then cards. Pages with live values have live(snap), called ~30x per
    second while the page is shown (not update(): that is QWidget's repaint)."""

    def __init__(self, title, help_text=None):
        super().__init__()
        self.setWidgetResizable(True)
        inner = QWidget()
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(28, 22, 28, 28)
        self.box.setSpacing(16)
        self.box.addWidget(label(title, "title"))
        if help_text:
            self.box.addWidget(label(help_text, "help", wrap=True))
        self.box.addStretch(1)
        self.setWidget(inner)
        self._order = None                  # the Tab order last set (reading_order)
        self._order_timer = QTimer(self, singleShot=True, interval=150)    # (at most every 0.15 s: live pages
                                                                            # change their layout often)
        self._order_timer.timeout.connect(lambda: reading_order(self.widget(), self))
        inner.installEventFilter(self)

    def eventFilter(self, obj, ev):
        # rows added or removed later (lists, tables) change the content's size: put Tab back in reading order
        if obj is self.widget() and ev.type() == QEvent.LayoutRequest and self.isVisible() \
                and not self._order_timer.isActive():
            self._order_timer.start()
        return False

    def showEvent(self, ev):
        super().showEvent(ev)
        self._order_timer.start()

    def card(self, title=None, help_text=None):
        c = Card(title, help_text)
        self.box.insertWidget(self.box.count() - 1, c)
        return c

    def widget_(self, w):
        self.box.insertWidget(self.box.count() - 1, w)
        return w


def reading_order(root, owner=None, row=10):
    """Tab goes through root's controls as they are read: rows from top to bottom (controls whose middles are within
    `row` px of each other are one row), each row from left to right. Controls made later (a list's new rows) would
    otherwise come last. owner (optional) keeps the order last set, so an unchanged page costs nothing more."""
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox
    found = []
    for w in root.findChildren(QWidget):
        if not (w.focusPolicy() & Qt.TabFocus) or not w.isEnabled() or not w.isVisibleTo(root) \
                or w.focusProxy() is not None or w.isWindow():
            continue
        p = w.parentWidget()
        while p is not None and p is not root and not isinstance(p, (QComboBox, QAbstractSpinBox)):
            p = p.parentWidget()
        if p is not None and p is not root:
            continue                        # (a dropdown's or number box's own text field)
        at = w.mapTo(root, QPoint(0, w.height() // 2))
        found.append((at.y(), at.x(), w))
    found.sort(key=lambda f: (f[0], f[1]))
    rows, order = [], []
    for y, x, w in found:
        if rows and y - rows[-1][0][0] <= row:
            rows[-1].append((y, x, w))
        else:
            rows.append([(y, x, w)])
    for r in rows:
        order += [w for _, _, w in sorted(r, key=lambda f: f[1])]
    key = tuple(id(w) for w in order)
    if owner is not None and getattr(owner, "_order", None) == key:
        return order
    for a, b in zip(order, order[1:]):
        QWidget.setTabOrder(a, b)
    if owner is not None:
        owner._order = key
    return order


AUTO_START_S = 10.0     # full-screen recordings and games start by themselves after this (hands-free; app key
                        # auto_start_s, set by the app; 0 = only with Space)


def auto_start(window, waiting, start):
    """Hands-free start for a full-screen recording or game that starts with Space: call from its timer. While
    waiting, a line at the bottom counts down; at AUTO_START_S it calls start(). Space still starts it sooner."""
    import time
    now = time.monotonic()
    opened = window.__dict__.setdefault("_auto_opened", now)
    note = window.__dict__.get("_auto_note")
    if not waiting or AUTO_START_S <= 0:
        if note is not None and note.isVisible():
            note.hide()
        return
    if note is None:
        note = window._auto_note = QLabel(window)
        note.setAlignment(Qt.AlignCenter)
        note.setStyleSheet("color: %s; font-size: 15pt; background: transparent;" % theme.ACCENT)
    left = AUTO_START_S - (now - opened)
    if left <= 0:
        note.hide()
        start()
        return
    note.setText(tr("Starts by itself in %d s (Space = now, Esc = stop)") % int(left + 0.999))
    note.setGeometry(0, window.height() - 70, window.width(), 40)
    if not note.isVisible():
        note.show()
        if not window.__dict__.get("_auto_said"):       # (said once: a screen reader user knows it will start)
            window._auto_said = True
            from .badge import announce
            announce(window, tr("Starts by itself in %d s (Space = now, Esc = stop)") % round(AUTO_START_S))


# --- setting controls bound to the store -----------------------------------------------------------
def slider(store, card, key, name, lo, hi, step, unit="", help_text=""):
    n = max(1, round((hi - lo) / step))
    s = QSlider(Qt.Horizontal)
    s.setRange(0, n)
    s.setMinimumWidth(200)
    digits = 0 if step >= 1 else (1 if step >= 0.1 else 2)
    shown = QLabel()
    shown.setMinimumWidth(64)

    def from_store(*_):
        v = store.get(key)
        s.blockSignals(True)
        s.setValue(round((min(max(v, lo), hi) - lo) / step))
        s.blockSignals(False)
        shown.setText(("%.*f" % (digits, v)) + unit)

    def moved(i):
        store.set(key, round(lo + i * step, 4))
    s.valueChanged.connect(moved)
    store.changed.connect(lambda k: from_store() if k in (key, "*") else None)
    from_store()
    return card.add(name, s, shown, help_text)


def number(store, card, key, name, lo, hi, unit="", help_text="", decimals=0):
    """A number typed in, or changed with its arrows (a whole one unless decimals)."""
    from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox
    s = QDoubleSpinBox() if decimals else QSpinBox()
    if decimals:
        s.setDecimals(decimals)
        s.setSingleStep(0.5)
    s.setRange(lo, hi)
    s.setSuffix(unit)
    s.setMinimumWidth(110)
    s.setKeyboardTracking(False)                # (typing 45 does not set 4 on the way)

    def from_store(*_):
        s.blockSignals(True)
        s.setValue(float(store.get(key)) if decimals else round(float(store.get(key))))
        s.blockSignals(False)
    s.valueChanged.connect(lambda v: store.set(key, round(v, decimals) if decimals else type(store.get(key))(v)))
    store.changed.connect(lambda k: from_store() if k in (key, "*") else None)
    from_store()
    return card.add(name, s, None, help_text)


def ask_box(parent, question):
    """The question before something is removed (No is the default), with a tick box to stop asking.
    -> (yes, "don't ask again" ticked)."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Question, tr("Remove"), question, QMessageBox.Yes | QMessageBox.No, parent)
    box.setDefaultButton(QMessageBox.No)
    never = QCheckBox(tr("Don't ask again (General page: Ask before removing)"))
    box.setCheckBox(never)
    return box.exec() == QMessageBox.Yes, never.isChecked()


def sure(parent, question):
    """Asks before something is removed, unless the person switched that off (app key confirm_remove). "Don't ask
    again" only counts together with Yes. -> True when it may go."""
    w = parent
    while w is not None and not hasattr(getattr(w, "store", None), "set"):
        w = w.parentWidget()
    store = w.store if w is not None else None
    if store is not None and not store.get("confirm_remove"):
        return True
    yes, never = ask_box(parent, question)
    if yes and never and store is not None:
        store.set("confirm_remove", False)
    return yes


class _WordsFor(QLabel):
    """A tick box's (or radio button's) words beside it, wrapping; a click on them is a click on the box too."""

    def __init__(self, text, box):
        super().__init__(text)
        self.box = box
        self.setWordWrap(True)
        self.setMinimumWidth(120)

    def mousePressEvent(self, e):
        self.box.click()                        # (a tick box toggles, a radio button is chosen)


def check(store, card, key, name, help_text=""):
    words = tr(name)
    c = QCheckBox(words)
    c.setChecked(bool(store.get(key)))
    c.toggled.connect(lambda on: store.set(key, on))
    store.changed.connect(lambda k: (c.blockSignals(True), c.setChecked(bool(store.get(key))),
                                     c.blockSignals(False)) if k in (key, "*") else None)
    if len(words) <= 45:
        return card.add(None, c, None, help_text)
    card.add(None, wrapping(c), None, help_text)
    return c


def wrapping(c):
    """A tick box with long words: the box with a label that wraps beside it (a tick box's own text never wraps and
    made pages scroll sideways with big letters). The words stay its accessible name; a click on them ticks it."""
    words = c.text()
    c.setText("")
    c.setAccessibleName(words)
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(0)                             # (the words start where a tick box's own text would: in line)
    from PySide6.QtWidgets import QStyle, QStyleOptionButton
    c.ensurePolished()
    opt = QStyleOptionButton()
    c.initStyleOption(opt)
    opt.text = "x"
    opt.rect = c.rect().adjusted(0, 0, 200, 0)
    c.setFixedWidth(max(c.style().subElementRect(QStyle.SE_CheckBoxContents, opt, c).x(), 16))
    h.addWidget(c, 0, Qt.AlignTop)
    h.addWidget(_WordsFor(words, c), 1)
    return row


def combo(store, card, key, name, choices, help_text="", kind=str):
    """choices: [(value, shown text)]."""
    c = QComboBox()
    for value, text in choices:
        c.addItem(tr(text), value)

    def from_store(*_):
        i = c.findData(store.get(key))
        c.blockSignals(True)
        c.setCurrentIndex(max(i, 0))
        c.blockSignals(False)
    c.currentIndexChanged.connect(lambda i: store.set(key, kind(c.itemData(i))))
    store.changed.connect(lambda k: from_store() if k in (key, "*") else None)
    from_store()
    return card.add(name, c, None, help_text)


class KeyEdit(QWidget):
    """A key combination as text ("ctrl+shift+e", "super"): type it, or press Record and then the keys
    (released = done; Esc = none). The keys are read as the keyboard sends them (X key codes)."""
    edited = Signal(str)

    def __init__(self, value=""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        self.edit.setPlaceholderText(tr("e.g. ctrl+c, space, super"))
        self.edit.editingFinished.connect(lambda: self.edited.emit(self.edit.text().strip().lower()))
        self.edit.textChanged.connect(self._check)
        self.btn = recording(QPushButton(tr("Record")))
        self.btn.setCheckable(True)
        self.btn.toggled.connect(self._record)
        self.list = QToolButton()               # every key by its name (for keys this keyboard does not have, or that
        self.list.setText(tr("Keys ▾"))         #   cannot be pressed)
        self.list.setToolTip(tr("pick a key from a list (with Ctrl, Shift or Alt: pick those first)"))
        self.list.setPopupMode(QToolButton.InstantPopup)
        self.list.setMinimumHeight(26)
        menu = QMenu(self.list)
        menu.aboutToShow.connect(self._key_menu)
        self.list.setMenu(menu)
        self.shown = QLabel("")                 # the keys as people write them, when their names differ
        self.shown.setObjectName("faint")
        self.bad = QLabel(tr("⚠ not a key"))      # (said in words, not only by the red border)
        self.bad.setStyleSheet("color: %s" % theme.BAD)
        self.bad.setVisible(False)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.shown)
        lay.addWidget(self.bad)
        lay.addWidget(self.list)
        lay.addWidget(self.btn)
        self._check(value)
        self.codes, self.down = [], set()
        self.switches = None                    # f(t) -> key codes pressed on switch devices since t (they never
        self._poll = None                       #   reach this window: the app reads them from their own device)
        self.edit.setAccessibleName(tr("Keys"))     # (until a row or a caller names it)

    def setAccessibleName(self, name):
        """(screen readers: the name goes to the text field and the Record button inside)"""
        super().setAccessibleName(name)
        self.edit.setAccessibleName(name)
        self.btn.setAccessibleName(tr("Record: %s") % name)
        self.list.setAccessibleName(tr("%s: pick from a list") % name)

    def _key_menu(self):
        """The keys by name, in groups (made when it is opened)."""
        from ..keynames import CODES, KEY_GROUPS, shown
        menu = self.list.menu()
        if menu.actions():
            return
        for title, names in KEY_GROUPS.items():
            sub = menu.addMenu(tr(title))
            for n in names:
                if n in CODES:
                    sub.addAction(shown(n), lambda n=n: self._picked(n))

    def _picked(self, name):
        """A key from the list: added to a combination being made (only Ctrl / Shift / Alt / Super so far), else in
        place of what was there."""
        from ..keynames import MODIFIERS, parse
        have = self.edit.text().strip().lower()
        try:
            codes = parse(have)
        except ValueError:
            codes = []
        self.edit.setText("+".join([have, name]) if codes and all(c in MODIFIERS for c in codes) else name)
        self.edited.emit(self.edit.text())

    def _check(self, text):
        """Red when the text is not a key combination we can send (it would do nothing)."""
        from ..keynames import nice, parse
        try:
            parse(text)
            pretty = nice(text.strip().lower()) if text.strip() else ""
            self.shown.setText(pretty if "numpad" in text or "kp" in text else "")
            self.edit.setStyleSheet("")
            self.edit.setToolTip("")
            self.edit.setAccessibleDescription("")
            self.bad.setVisible(False)
        except ValueError as e:
            self.shown.setText("")
            self.edit.setStyleSheet("border-color: %s" % theme.BAD)
            why = str(e) + tr(" (names: ctrl, shift, alt, super, a-z, 0-9, f1-f12, space, enter, esc, tab, up, down, "
                              "left, right, ...)")
            self.edit.setToolTip(why)
            self.edit.setAccessibleDescription(why)
            self.bad.setToolTip(why)
            self.bad.setVisible(True)

    def _record(self, on):
        if on:
            self.codes, self.down = [], set()
            self.btn.setText(tr("press keys…"))
            self.grabKeyboard()
            if self.switches is not None:
                import time
                t0 = time.monotonic()
                self._poll = QTimer(self, interval=50)
                self._poll.timeout.connect(lambda: self._switch_press(t0))
                self._poll.start()
        else:
            self.releaseKeyboard()
            self.btn.setText(tr("Record"))
            if self._poll is not None:
                self._poll.stop()
                self._poll = None

    def _switch_press(self, t0):
        """A button on a switch device (a pedal, a headset) pressed while recording: that key."""
        pressed = self.switches(t0)
        if pressed:
            self.edit.setText(keys_text(pressed[:1]))
            self.btn.setChecked(False)
            self.edited.emit(self.edit.text())

    def keyPressEvent(self, e):
        if not self.btn.isChecked():
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Escape:
            self.edit.setText("")
            self.btn.setChecked(False)
            self.edited.emit("")
            return
        code = from_event(e)
        if code > 0 and code not in self.codes:
            self.codes.append(code)
        self.down.add(code)
        self.edit.setText(keys_text(self.codes))

    def keyReleaseEvent(self, e):
        if not self.btn.isChecked() or e.isAutoRepeat():
            return super().keyReleaseEvent(e)
        self.down.discard(from_event(e))
        if not self.down and self.codes:
            self.btn.setChecked(False)
            self.edited.emit(self.edit.text())


# --- live views -------------------------------------------------------------------------------------
def frame_image(frame, w, h):
    """BGR camera frame -> QImage scaled to fit w x h, mirrored (like a mirror). Qt takes BGR as it is
    (no colour conversion per frame)."""
    import cv2
    fh, fw = frame.shape[:2]
    k = min(w / fw, h / fh)
    img = cv2.flip(cv2.resize(frame, (max(1, int(fw * k)), max(1, int(fh * k))), interpolation=cv2.INTER_LINEAR), 1)
    return QImage(img.data, img.shape[1], img.shape[0], img.strides[0], QImage.Format_BGR888).copy()


class CameraView(QWidget):
    """The camera picture (mirrored; shown only, never stored) with optional overlays: face points,
    hand points, the touchpad's safe zone and pinch point."""

    def __init__(self, min_w=320, min_h=240, source="main"):
        """source "main": the main camera (face and, without a hands camera, hands); "hands": the hands camera's
        picture with the hands; "auto": the hands camera when there is one, else the main camera."""
        super().__init__()
        self.setMinimumSize(min_w, min_h)
        self.source = source
        self.snap, self.cfg, self.zone, self.pinch, self.show_face = None, None, False, None, False
        self.message = ""

    def update_from(self, snap, cfg, zone=False, pinch=None):
        """Repaint only for a new camera frame (or a change): painting costs 4-10 ms (measured)."""
        view = (cfg or {}).get("camera_view", "picture")
        key = (id(self._frame(snap)) if snap is not None and view != "off" else None, zone, pinch, view,
               tuple(cfg["hand_zone_" + k] for k in ("left", "right", "top", "bottom")) if cfg else None)
        if key == getattr(self, "_key", None):
            return
        self._key = key
        self.snap, self.cfg, self.zone, self.pinch = snap, cfg, zone, pinch
        self.update()

    def _shows(self, snap):
        """"hands" or "main": which camera this view shows now."""
        if self.source == "auto":
            return "hands" if snap is not None and getattr(snap, "hand_frame", None) is not None else "main"
        return self.source

    def _frame(self, snap):
        if snap is None:
            return None
        return getattr(snap, "hand_frame", None) if self._shows(snap) == "hands" else snap.frame

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0d0f12"))
        snap = self.snap
        frame = self._frame(snap)
        if snap is None or frame is None:
            p.setPen(QColor(theme.NIGHT.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter, self.message or "camera not running")
            return
        view = (self.cfg or {}).get("camera_view", "picture")
        if view == "off":                       # General page: no camera picture (no repaint per frame)
            p.setPen(QColor(theme.NIGHT.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter, tr("camera picture off (General page)"))
            return
        fh, fw = frame.shape[:2]
        k = min(self.width() / fw, self.height() / fh)
        W, H = int(fw * k), int(fh * k)
        ox, oy = (self.width() - W) / 2, (self.height() - H) / 2
        if view.startswith("picture"):
            p.drawImage(QPointF(ox, oy), frame_image(frame, self.width(), self.height()))
        at = lambda x, y: QPointF(ox + (1 - x) * W, oy + y * H)     # image point -> mirrored view
        # hands are drawn on the picture they were found in (a hands camera: its own view)
        shows = self._shows(snap)
        here_src = getattr(snap, "hand_src", None) if shows == "hands" else None   # hands found on this picture
        hands_here = (shows == "hands") == (getattr(snap, "hand_frame", None) is not None)
        if self.show_face and snap.landmarks and shows == "main":
            if "mesh" in view:                  # the face mesh's lines (facequality: MediaPipe's tesselation)
                from ..facequality import regions
                lines = regions()[1]
                xs = [ox + (1 - lm.x) * W for lm in snap.landmarks]
                ys = [oy + lm.y * H for lm in snap.landmarks]
                p.setPen(QPen(QColor(63, 194, 122, 120), 1.0))
                p.drawLines([QLineF(xs[a], ys[a], xs[b], ys[b]) for a, b in lines if a < len(xs) and b < len(xs)])
            if view in ("picture", "points", "mesh_points"):
                from PySide6.QtGui import QPolygonF
                p.setPen(QPen(QColor(63, 194, 122, 170), 2.4))   # one call for all points
                p.drawPoints(QPolygonF([at(lm.x, lm.y) for lm in snap.landmarks[::3]]))
        mk = getattr(snap, "marker", None)
        if (getattr(snap, "live", None) or {}).get("face_off") and shows == "main":     # (said on the picture: why no face points)
            p.save()
            box = QRectF(ox, oy + H - 30, W, 30)
            p.fillRect(box, QColor(0, 0, 0, 160))
            p.setPen(QColor(theme.NIGHT.FAINT))
            p.drawText(box, Qt.AlignCenter, tr("Face tracking is off (Features page)"))
            p.restore()
        tags = (mk[4] if len(mk) > 4 else {}) if mk else {}
        if mk and mk[0] is not None and len(mk) > 3 and mk[3] is not None:
            tags = dict(tags, **{mk[3]: mk[0]}) if mk[3] not in tags else tags
        if tags and shows == "main":            # printed markers: outline, number and where the top points
            from PySide6.QtGui import QPolygonF
            from .. import marker
            fw_, fh_ = frame.shape[1], frame.shape[0]
            for i, c in tags.items():
                pointing = mk[0] is not None and mk[3] == i and (mk[1] or self.cfg is not None
                                                                 and self.cfg.get("head_source") == "marker")
                p.setPen(QPen(QColor(theme.NIGHT.ACCENT if pointing else theme.NIGHT.CYAN), 2.5))
                p.setBrush(Qt.NoBrush)
                pts = [at(x / fw_, y / fh_) for x, y in c]
                p.drawPolygon(QPolygonF(pts))
                arrow = {"Up": "↑", "Left": "←", "Down": "↓", "Right": "→"}[marker.way(marker.top_angle(c))]
                text = "%d %s" % (i + 1, arrow)
                p.save()
                f = p.font()
                f.setBold(True)
                f.setPointSizeF(f.pointSizeF() * 1.3)
                p.setFont(f)
                box = p.fontMetrics().boundingRect(text).adjusted(-5, -2, 5, 2)
                box.moveCenter(QPointF(sum(q.x() for q in pts) / 4, max(q.y() for q in pts) + 16).toPoint())
                p.fillRect(box, QColor(0, 0, 0, 170))
                p.drawText(box, Qt.AlignCenter, text)
                p.restore()
        for hd in snap.hands:
            if hd.get("src") != here_src:
                continue
            pts = [at(q.x, q.y) for q in hd["points"]]
            if len(pts) >= 21:                  # the hand's skeleton: its points connected
                from ..virtualcam import hand_lines
                p.setPen(QPen(QColor(theme.NIGHT.WARN), 2.0))
                p.drawLines([QLineF(pts[a], pts[b]) for a, b in hand_lines()])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.NIGHT.WARN))
            for q in pts:
                p.drawEllipse(q, 2.5, 2.5)
            p0 = hd["points"][0]
            p.setPen(QColor(theme.NIGHT.WARN))
            p.drawText(at(p0.x, p0.y) + QPointF(-14, 16), hd["side"] or "?")
        if self.zone and self.cfg and hands_here:
            c = self.cfg
            pen = QPen(QColor(theme.NIGHT.CYAN), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(ox + c["hand_zone_left"] * W, oy + c["hand_zone_top"] * H,
                              (1 - c["hand_zone_left"] - c["hand_zone_right"]) * W,
                              (1 - c["hand_zone_top"] - c["hand_zone_bottom"]) * H))
        if self.pinch is not None and hands_here:
            p.setPen(QPen(QColor(theme.NIGHT.CYAN), 2.5))
            p.drawEllipse(QPointF(ox + self.pinch[0] * W, oy + self.pinch[1] * H), 8, 8)


class CamStrip(QWidget):
    """Every extra camera (General page: More cameras) as a small view: its picture (mirrored), the face points of a
    face view, the hands found on it, and a caption (camera, role, state)."""
    TILE_H = 150

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(self.TILE_H + 22)
        self.cams, self.hands, self._key = [], [], None

    def update_from(self, snap):
        cams = list(getattr(snap, "cams", None) or []) if snap is not None else []
        key = tuple((c[0], id(c[2]), c[4]) for c in cams)
        if key == self._key:
            return
        self._key = key
        self.cams, self.hands = cams, list(snap.hands) if snap is not None else []
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = max(len(self.cams), 1)
        tw = min(self.width() / n - 8, self.TILE_H * 4 / 3)
        roles = {"hands": tr("hands"), "face": tr("face")}
        for k, (index, role, frame, lm, state) in enumerate(self.cams):
            x0 = k * (tw + 8)
            box = QRectF(x0, 0, tw, self.TILE_H)
            p.fillRect(box, QColor("#0d0f12"))
            if frame is not None:
                fh, fw = frame.shape[:2]
                s = min(tw / fw, self.TILE_H / fh)
                W, H = fw * s, fh * s
                ox, oy = x0 + (tw - W) / 2, (self.TILE_H - H) / 2
                p.drawImage(QPointF(ox, oy), frame_image(frame, int(W), int(H)))
                at = lambda x, y: QPointF(ox + (1 - x) * W, oy + y * H)      # noqa: E731
                if lm:
                    from PySide6.QtGui import QPolygonF
                    p.setPen(QPen(QColor(63, 194, 122, 170), 1.6))
                    p.drawPoints(QPolygonF([at(q.x, q.y) for q in lm[::4]]))
                for hd in self.hands:
                    if hd.get("src") != index:
                        continue
                    pts = [at(q.x, q.y) for q in hd["points"]]
                    if len(pts) >= 21:
                        from ..virtualcam import hand_lines
                        p.setPen(QPen(QColor(theme.NIGHT.WARN), 1.6))
                        p.drawLines([QLineF(pts[a], pts[b]) for a, b in hand_lines()])
            else:
                p.setPen(QColor(theme.NIGHT.FAINT))
                p.drawText(box, Qt.AlignCenter, tr("no picture"))
            p.setPen(QColor(theme.NIGHT.BAD if state and state not in ("learning", "stands in") else theme.NIGHT.DIM))
            from ..system import camera_name
            caption = "%s · %s" % (camera_name(index), roles.get(role, role))
            if state:
                caption += " · " + (tr(state) if state in ("learning", "stands in") else tr("not working"))
            p.drawText(QRectF(x0, self.TILE_H + 2, tw, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(caption, Qt.ElideRight, int(tw)))


class Bar(QWidget):
    """A 0..1 bar with threshold marks [(value, colour)]. Screen readers get its name (name=, or setAccessibleName)
    and its value in percent as the description, kept current."""

    def __init__(self, height=14, name=""):
        super().__init__()
        self.setFixedHeight(height)
        self.setMinimumWidth(160)
        self._value, self._said = None, None
        self.marks, self.colour = [], theme.ACCENT
        if name:
            self.setAccessibleName(name)

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        self._value = v
        said = None if v is None else int(round(min(max(v, 0.0), 1.0) * 100))
        if said != self._said:                  # (only when the whole percent changes: it is set many times a second)
            self._said = said
            self._value_said()

    def _value_said(self):
        self.setAccessibleDescription("" if self._said is None else tr("%d percent") % self._said)

    def set(self, value, marks=(), colour=None):
        self.value, self.marks, self.colour = value, list(marks), colour or theme.ACCENT
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor(theme.PANEL))
        p.setPen(QColor(theme.EDGE))                    # (its edge: the empty part alone was nearly invisible)
        p.drawRect(0, 0, w - 1, h - 1)
        if self.value is not None:
            p.fillRect(0, 2, int(w * min(max(self.value, 0.0), 1.0)), h - 4, QColor(self.colour))
        for v, col in self.marks:
            p.fillRect(int(w * v) - 1, 0, 2, h, QColor(col))


class DotBar(Bar):
    """A live bar with two draggable dots to adjust the trigger and the release: starts at (red) and lets go below
    (orange), 0..1. Drag the nearest dot; moved(start, letgo) is called with the new values (letgo never above
    start)."""

    def __init__(self, moved, height=22):
        super().__init__(height)
        self.moved = moved
        self.start, self.letgo, self._drag = 0.5, 0.4, None
        self.key_dot = "letgo"                  # the level the arrow keys move (Space: the other)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)     # (by keyboard too: arrows move a level; the mouse is not needed)
        self.setToolTip(tr("drag the red dot: where it starts to count; the orange dot: where it lets go again"))
        self._describe()

    def set_levels(self, start, letgo):
        if (start, letgo) != (self.start, self.letgo):
            self.start, self.letgo = start, letgo
            self._describe()
            self.update()

    def _describe(self):
        """The levels in words, for screen readers (also how to change them by keyboard), and the value now."""
        which = tr("where it lets go") if self.key_dot == "letgo" else tr("where it starts")
        now = "" if getattr(self, "_said", None) is None else tr("%d percent") % self._said + ". "
        self.setAccessibleDescription(now + tr(
            "starts at %.2f, lets go below %.2f. Left and right arrows move %s; Space switches between the two")
            % (self.start, self.letgo, which))

    def _value_said(self):
        self._describe()

    def keyPressEvent(self, e):
        step = 0.05 if e.modifiers() & Qt.ShiftModifier else 0.01
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            v = self.start if self.key_dot == "start" else self.letgo
            self._drag = self.key_dot
            self._move(min(max(v + (step if e.key() == Qt.Key_Right else -step), 0.02), 1.0))
            self._drag = None
        elif e.key() == Qt.Key_Space:
            self.key_dot = "start" if self.key_dot == "letgo" else "letgo"
            self._describe()
            self.update()
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 4, w, h - 8, QColor(theme.PANEL))
        # between the dots: once on, it stays on here (drawn under the live value: the value stays seen there)
        p.fillRect(int(w * self.letgo), 4, max(int(w * (self.start - self.letgo)), 1), h - 8,
                   QColor(theme.WARN).darker(250) if theme.LOOK != "light" else QColor("#f0d9b0"))
        for v, col, dot in ((self.letgo, theme.WARN, "letgo"), (self.start, theme.BAD, "start")):
            keyed = self.hasFocus() and dot == self.key_dot     # (the level the arrow keys move: a focus ring)
            p.setPen(QPen(QColor(theme.FOCUS if keyed else theme.BG), 2.5 if keyed else 1.5))
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(w * v, h / 2), h / 2 - 2, h / 2 - 2)
        if self.value is not None:              # the live value over everything, its tip a bright line (also at a dot)
            x = int(w * min(max(self.value, 0.0), 1.0))
            fill = QColor(self.colour)
            fill.setAlpha(200)
            p.fillRect(0, 7, x, h - 14, fill)
            p.fillRect(max(x - 1, 0), 1, 3, h - 2, QColor(theme.TEXT))

    def _pick(self, x):
        v = min(max(x / max(self.width(), 1), 0.02), 1.0)
        return v, ("start" if abs(v - self.start) <= abs(v - self.letgo) else "letgo")

    def mousePressEvent(self, e):
        v, self._drag = self._pick(e.position().x())
        self._move(v)

    def mouseMoveEvent(self, e):
        if self._drag:
            self._move(min(max(e.position().x() / max(self.width(), 1), 0.02), 1.0))

    def mouseReleaseEvent(self, e):
        self._drag = None

    def _move(self, v):
        start, letgo = self.start, self.letgo
        if self._drag == "start":
            start = max(round(v, 2), 0.05)
            letgo = min(letgo, start)
        else:
            letgo = min(round(v, 2), start)
        self.set_levels(start, letgo)
        self.moved(start, letgo)


class HeadView(QWidget):
    """Head angles against the calibrated screen box (dashed); dot = smoothed, ring = raw; games mode:
    the dead zone ellipse."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(240, 150)
        self.live, self.cfg, self.cal = None, None, None

    def update_from(self, live, cfg, cal):
        self.live, self.cfg, self.cal = live, cfg, cal
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, m = self.width(), self.height(), 10
        p.fillRect(self.rect(), QColor(theme.PANEL))
        cal, cfg, live = self.cal, self.cfg, self.live
        if cal is None:
            return
        if live and live.get("box"):            # the screen as the pointer uses it now (after a Recenter: evenly split)
            cal = dict(cal, **dict(zip(("left", "right", "up", "down"), live["box"])))
        sx = max(-cal["left"], cal["right"], 5) * 1.3
        sy = max(cal["up"], -cal["down"], 5) * 1.3
        pos = lambda yaw, pitch: QPointF(w / 2 + yaw / sx * (w / 2 - m), h / 2 - pitch / sy * (h / 2 - m))
        p.setPen(QPen(QColor(theme.LINE)))
        p.drawLine(QPointF(w / 2, m), QPointF(w / 2, h - m))
        p.drawLine(QPointF(m, h / 2), QPointF(w - m, h / 2))
        p.setPen(QPen(QColor(theme.DIM), 1, Qt.DashLine))
        p.drawRect(QRectF(pos(cal["left"], cal["up"]), pos(cal["right"], cal["down"])))
        p.setPen(QColor(theme.FAINT))
        p.drawText(QRectF(pos(cal["left"], cal["up"]), pos(cal["right"], cal["down"])).adjusted(0, 0, -3, -2),
                   Qt.AlignRight | Qt.AlignBottom, tr("screen"))
        if cfg and cfg["mode"] == "joystick":
            p.setPen(QPen(QColor(theme.OK)))
            p.setBrush(QColor(63, 194, 122, 40))
            p.drawEllipse(QRectF(pos(-cfg["joy_deadzone_x"], cfg["joy_deadzone_y"]),
                                 pos(cfg["joy_deadzone_x"], -cfg["joy_deadzone_y"])))
        if not live or not live.get("face"):
            p.setPen(QColor(theme.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter, tr("no face") if live else "")
            return
        if "raw_yaw" in live:
            p.setPen(QPen(QColor(theme.BAD), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pos(live["raw_yaw"], live["raw_pitch"]), 8, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.FAINT if live.get("frozen") else (theme.OK if live["on"] else theme.WARN)))
        p.drawEllipse(pos(live["yaw"], live["pitch"]), 6, 6)


class StickView(QWidget):
    """Games mode: the stick deflection sent (or, while off, what the head would give)."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(150, 150)
        self.live = None

    def update_from(self, live):
        self.live = live
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n, m = 150, 14
        r = (n - 2 * m) / 2
        p.fillRect(self.rect(), QColor(theme.PANEL))
        p.setPen(QColor(theme.LINE))
        p.drawEllipse(QPointF(n / 2, n / 2), r, r)
        p.drawLine(n // 2, m, n // 2, n - m)
        p.drawLine(m, n // 2, n - m, n // 2)
        live = self.live
        p.setPen(QColor(theme.FAINT))
        f = QFont()
        f.setPointSize(8)
        p.setFont(f)
        p.drawText(QRectF(0, 0, n, m), Qt.AlignCenter, tr("stick") + (tr(" (paused: preview)") if live and live.get("joy_preview") else ""))
        joy = live.get("joy") if live and live.get("face") else None
        if not joy:
            return
        jx, jy = (min(max(v, -1.0), 1.0) for v in joy)
        x, y = n / 2 + jx * r, n / 2 - jy * r
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.drawLine(QPointF(n / 2, n / 2), QPointF(x, y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.OK if live["on"] else theme.WARN))
        p.drawEllipse(QPointF(x, y), 7, 7)
        p.setPen(QColor(theme.DIM))
        back = live.get("joy_back") or [False, False]
        p.drawText(QRectF(4, n - 30, n, 30), Qt.AlignLeft | Qt.AlignBottom, "x %+4.0f%%\ny %+4.0f%%" % (100 * jx, 100 * jy))
        if back[0] or back[1]:                  # (Stop when turning back: the stick is let go while the head returns)
            p.setPen(QColor(theme.WARN))
            p.drawText(QRectF(0, m, n, 16), Qt.AlignCenter, tr("turning back: stopped"))


class CurveView(QWidget):
    """Games mode: speed per degree of head angle with the current settings; dots = your head now."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(150, 150)
        self.live, self.cfg, self.cal = None, None, None

    def update_from(self, live, cfg, cal):
        self.live, self.cfg, self.cal = live, cfg, cal
        self.update()

    def paintEvent(self, e):
        from ..outputs import curve, full_range
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n, m = 150, 14
        p.fillRect(self.rect(), QColor(theme.PANEL))
        cfg, cal, live = self.cfg, self.cal, self.live
        if not cfg or not cal:
            return
        p.setPen(QColor(theme.FAINT))
        f = QFont()
        f.setPointSize(8)
        p.setFont(f)
        p.drawText(QRectF(0, 0, n, m), Qt.AlignCenter, tr("speed per degree"))
        dzx, dzy = cfg["joy_deadzone_x"], cfg["joy_deadzone_y"]
        yaw, pitch = (live["yaw"], live["pitch"]) if live and live.get("face") else (1.0, 1.0)
        right, up = full_range(yaw or 1.0, pitch or 1.0, cfg, cal)
        top = max(right, up, dzx + 1.0, dzy + 1.0) * 1.15
        px = lambda deg: m + deg / top * (n - 2 * m)
        py = lambda frac: n - m - frac * (n - 2 * m)
        p.setPen(QColor(theme.LINE))
        p.drawLine(m, n - m, n - m, n - m)
        p.drawLine(m, m, m, n - m)

        def speed(deg, full, dz):
            full = max(full, dz + 1.0)
            return curve((deg - dz) / (full - dz), cfg)
        for full, dz, col in ((right, dzx, theme.ACCENT), (up, dzy, theme.WARN)):
            p.setPen(QPen(QColor(col), 2))
            pts = [QPointF(px(top * i / 40), py(speed(top * i / 40, full, dz))) for i in range(41)]
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
        if live and live.get("face"):
            p.setPen(Qt.NoPen)
            for ang, full, dz, col in ((live["yaw"], right, dzx, theme.ACCENT), (live["pitch"], up, dzy, theme.WARN)):
                a = min(abs(ang), top)
                p.setBrush(QColor(col))
                p.drawEllipse(QPointF(px(a), py(speed(a, full, dz))), 4, 4)
        p.setPen(QColor(theme.FAINT))
        p.drawText(QRectF(0, n - m, n - 4, m), Qt.AlignRight, "%.0f°" % top)
        for i, (text, col) in enumerate(((tr("left / right"), theme.ACCENT), (tr("up / down"), theme.WARN))):
            p.setPen(QColor(col))                 # (which line is which)
            p.drawText(QRectF(m + 4, m + 2 + 12 * i, n - 2 * m, 12), Qt.AlignLeft, text)


def chip_text(names, limit=12):
    """Shown names as one line: comma separated (names of several words stay readable), at most limit."""
    names = sorted(names)
    return ", ".join(names[:limit]) + (", …" if len(names) > limit else "") if names else "–"


def gesture_text(names, counts=None, limit=12):
    """Trigger names as one readable line: each gesture once, in words, comma separated; hand gestures grouped per
    hand ("Right hand: gun, point right"); a gesture counting in a row gets "×N" (counts: name -> count; a repeat
    event like "Kiss_x3" counts too)."""
    from ..bindings import describe
    from ..gesturenames import repeat_of
    counts, plain = dict(counts or {}), set()
    for n in names:
        base, k = repeat_of(n)
        plain.add(base)
        if k >= 2:
            counts[base] = max(counts.get(base, 0), k)
    hands = {"Left": [], "Right": []}
    sided = {n.split("_", 1)[1] for n in plain if n.split("_", 1)[0] in hands}
    other = []
    for n in sorted(plain):
        side, _, core = n.partition("_")
        if side in hands and core:
            k = counts.get(n) or counts.get(core, 0)
            hands[side].append(describe(core) + (" ×%d" % k if k >= 2 else ""))
        elif n not in sided:                    # ("Gun" when "Right_Gun" says more)
            k = counts.get(n, 0)
            other.append(describe(n) + (" ×%d" % k if k >= 2 else ""))
    parts = [chip_text(other, limit)] if other else []
    for side, label_ in (("Left", "Left hand: %s"), ("Right", "Right hand: %s")):
        if hands[side]:
            parts.append(tr(label_) % chip_text(hands[side], limit))
    return "; ".join(parts) if parts else "–"



def search_field(on_change, placeholder="Search gestures…"):
    """A search field: on_change(text) on every change, lower case and trimmed."""
    box = QLineEdit()
    box.setPlaceholderText(tr(placeholder))
    box.setAccessibleName(tr(placeholder).rstrip("…"))
    box.setClearButtonEnabled(True)
    box.setMinimumHeight(30)
    box.setProperty("searchless", True)             # (not a setting: the settings search leaves it out)
    for b in box.findChildren(QToolButton):         # (the clear button; big enough to point at with the head)
        b.setAccessibleName(tr("Clear the search"))
        b.setMinimumSize(24, 24)
        b.setProperty("searchless", True)
    box.setMaximumWidth(360)
    box.textChanged.connect(lambda t: on_change(t.strip().lower()))
    return box


def matches(text, *names):
    """Does a search text (lower case) match any of these names (as shown, or internal)? Every word must appear."""
    hay = " ".join(n.lower().replace("_", " ") for n in names if n)
    return all(w in hay for w in text.split())


class RegionDraw(QWidget):
    """A camera's whole picture (mirrored, like the other views) with the part in use marked; drag a rectangle to
    pick a new part. Margins are [left, right, top, bottom] of the camera's own (unmirrored) picture, 0..max_margin.
    picture(): the newest whole picture or None (the camera is not running)."""

    def __init__(self, picture, margins, max_margin=0.45, changed=None):
        super().__init__()
        self.picture, self.margins, self.max_margin, self.changed = picture, list(margins), max_margin, changed
        self.drag = None                        # (start point, now point) in widget pixels
        self.setMinimumSize(360, 220)
        self.setCursor(Qt.CrossCursor)
        self.timer = QTimer(self, interval=150)
        self.timer.timeout.connect(self.update)
        self.timer.start()

    def _box(self, frame):
        """Where the picture is drawn: (x, y, w, h) in widget pixels."""
        fh, fw = frame.shape[:2] if frame is not None else (3, 4)
        k = min(self.width() / fw, self.height() / fh)
        w, h = fw * k, fh * k
        return (self.width() - w) / 2, (self.height() - h) / 2, w, h

    def set_margins(self, margins):
        self.margins = list(margins)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d0f12"))
        frame = self.picture()
        x, y, w, h = self._box(frame)
        if frame is None:
            p.setPen(QColor(theme.NIGHT.FAINT))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap,
                       tr("No picture: the camera runs while the tracker runs. The numbers below still work."))
            return
        p.drawImage(int(x), int(y), frame_image(frame, int(w), int(h)))
        if self.drag:
            (ax, ay), (bx, by) = self.drag
            sel = QRectF(min(ax, bx), min(ay, by), abs(bx - ax), abs(by - ay))
        else:
            left, right, top, bottom = self.margins
            # mirrored on screen: the picture's left margin is on the right
            sel = QRectF(x + right * w, y + top * h, (1 - left - right) * w, (1 - top - bottom) * h)
        shade = QColor(0, 0, 0, 140)
        whole = QRectF(x, y, w, h)
        for r in (QRectF(whole.left(), whole.top(), whole.width(), sel.top() - whole.top()),
                  QRectF(whole.left(), sel.bottom(), whole.width(), whole.bottom() - sel.bottom()),
                  QRectF(whole.left(), sel.top(), sel.left() - whole.left(), sel.height()),
                  QRectF(sel.right(), sel.top(), whole.right() - sel.right(), sel.height())):
            if r.width() > 0 and r.height() > 0:
                p.fillRect(r, shade)
        p.setPen(QPen(QColor(theme.NIGHT.ACCENT), 2, Qt.DashLine))
        p.drawRect(sel)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.picture() is not None:
            pt = (e.position().x(), e.position().y())
            self.drag = (pt, pt)

    def mouseMoveEvent(self, e):
        if self.drag:
            self.drag = (self.drag[0], (e.position().x(), e.position().y()))
            self.update()

    def mouseReleaseEvent(self, e):
        if not self.drag:
            return
        (ax, ay), (bx, by) = self.drag
        self.drag = None
        x, y, w, h = self._box(self.picture())
        if abs(bx - ax) < 8 or abs(by - ay) < 8:        # a click, not a rectangle: nothing changes
            self.update()
            return
        fx = sorted(min(max((v - x) / w, 0.0), 1.0) for v in (ax, bx))     # shown (mirrored) shares
        fy = sorted(min(max((v - y) / h, 0.0), 1.0) for v in (ay, by))
        m = self.max_margin
        self.margins = [min(1 - fx[1], m), min(fx[0], m), min(fy[0], m), min(1 - fy[1], m)]
        self.update()
        if self.changed:
            self.changed(list(self.margins))


def show_items(lst, items, keep):
    """Show only some of a QListWidget's items (items: all of them, in order; keep(item) -> shown?): the others are
    taken out, not hidden. With hidden rows Qt gives screen readers the wrong item: its focus events leave the hidden
    rows out of the count, so every item after one is read as its neighbour. The current item stays current when it is
    still shown. -> whether anything changed"""
    want = [it for it in items if keep(it)]
    if [id(lst.item(r)) for r in range(lst.count())] == [id(it) for it in want]:
        return False
    now = lst.currentItem()
    was = lst.blockSignals(True)
    while lst.count():
        lst.takeItem(lst.count() - 1)
    for it in want:
        lst.addItem(it)
    if any(it is now for it in want):
        lst.setCurrentItem(now)
    lst.blockSignals(was)
    return True
