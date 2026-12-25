"""Search for a setting anywhere in the app: a field in the header (Ctrl+F). Every control already has a name (for
screen readers) and often a help text; with the page and card it sits in, that is what is searched (every word typed
must match, as in the other searches). Picking a result opens the page, scrolls to the setting, gives it the focus and
outlines it for a moment. Settings only: not the rows of a list (each binding, each voice command, each program
rule or controller part: they have their own page and search) and not other search fields."""
from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox,
                               QCompleter, QLineEdit, QScrollBar, QWidget)

from ..i18n import tr
from . import theme
from .widgets import Card, matches

MAX_SHOWN = 15          # results listed at once
FLASH_MS = 1600         # how long a found setting stays outlined
CONTROLS = (QAbstractButton, QComboBox, QAbstractSlider, QAbstractSpinBox, QLineEdit)


def in_list(w, top):
    """Is the control part of a list's rows (a table, a binding list, or a box marked "searchless": per-item rows)?"""
    p = w.parentWidget()
    while p is not None and p is not top:
        if isinstance(p, QAbstractItemView) or p.property("searchless") or type(p).__name__ == "BindingList":
            return True
        p = p.parentWidget()
    return False


def index(pages, shown=None):
    """[(shown text, page name, widget, words searched)] of every named control on the pages (shown: page name ->
    the name in the menu). Hidden rows (another style's settings) and the parts inside a control are left out."""
    out, seen = [], set()
    for name, page in pages:
        inner = page.widget() if hasattr(page, "widget") and callable(page.widget) else page
        if inner is None:
            continue
        title = (shown or {}).get(name, name)
        for w in inner.findChildren(QWidget):
            if not isinstance(w, CONTROLS) or isinstance(w, QScrollBar) or not w.isVisibleTo(inner):
                continue
            if isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)):
                continue                        # (a dropdown's own text field)
            if in_list(w, inner) or w.property("searchless"):
                continue                        # (one binding, command, rule ...: not a setting of its own)
            what = w.accessibleName() or (w.text() if isinstance(w, QAbstractButton) else "")
            row = w.property("rowname")         # (a button beside its row's name: "On/off key: Change it ...")
            what = " ".join(("%s: %s" % (row, what) if row and what else what).split())
            if not what or (name, what) in seen:
                continue
            seen.add((name, what))
            card, p = "", w.parentWidget()
            while p is not None and not isinstance(p, Card):
                p = p.parentWidget()
            if p is not None:
                card = p.title
            where = " › ".join(x for x in (title, card) if x)
            out.append(("%s — %s" % (what, where), name, w, " ".join((what, w.accessibleDescription(), card, title))))
    return out


class SettingSearch(QLineEdit):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setPlaceholderText(tr("Search settings…"))
        self.setAccessibleName(tr("Search settings"))
        self.setToolTip(tr("any setting on any page (Ctrl+F)"))
        self.setClearButtonEnabled(True)
        self.setMinimumHeight(30)
        from PySide6.QtWidgets import QToolButton
        for b in self.findChildren(QToolButton):    # (the clear button: named, big enough to point at with the head)
            b.setAccessibleName(tr("Clear the search"))
            b.setMinimumSize(24, 24)
        self.entries, self.found = None, []
        self.model = QStringListModel()
        self.completer_ = QCompleter(self.model, self)
        self.completer_.setCompletionMode(QCompleter.UnfilteredPopupCompletion)   # (filtered here: every word)
        self.completer_.setMaxVisibleItems(MAX_SHOWN)
        self.completer_.setWidget(self)
        self.completer_.activated[str].connect(self._picked)
        self.textEdited.connect(self._search)
        self.returnPressed.connect(lambda: self.found and self._go(self.found[0]))

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.entries = None                     # (made again: pages and settings may have changed)

    def _search(self, text):
        text = text.strip().lower()
        if not text:
            self.completer_.popup().hide()
            self.found = []
            return
        if self.entries is None:
            shown = getattr(self.window_, "shown_names", lambda: {})()
            self.entries = index(self.window_.visible_pages(), shown)
        self.found = [e for e in self.entries if matches(text, e[3])][:MAX_SHOWN]
        self.model.setStringList([e[0] for e in self.found] or [tr("No setting found")])
        pop = self.completer_.popup()           # (as wide as its longest result: cut off, they all read alike)
        width = max([pop.fontMetrics().horizontalAdvance(e[0]) for e in self.found] + [self.width()]) + 40
        self.completer_.complete(self.rect().adjusted(0, 0, width - self.width(), 0))

    def _picked(self, text):
        hit = next((e for e in self.found if e[0] == text), None)
        if hit is not None:
            self._go(hit)

    def _go(self, hit):
        _, page_name, widget, _ = hit
        self.completer_.popup().hide()
        self.window_.open_page(page_name)
        QTimer.singleShot(0, lambda: self._show(page_name, widget))

    def _show(self, page_name, widget):
        page = self.window_.page(page_name)
        if hasattr(page, "ensureWidgetVisible"):
            page.ensureWidgetVisible(widget, 60, 120)
        widget.setFocus(Qt.OtherFocusReason)
        old = widget.styleSheet()
        widget.setStyleSheet(old + "; outline: none; border: 3px solid %s; border-radius: 6px;" % theme.FOCUS)
        self.last_found = widget                # (for checks)
        QTimer.singleShot(FLASH_MS, lambda: widget.setStyleSheet(old))
