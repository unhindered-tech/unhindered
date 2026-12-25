"""A list of the headings, links, form fields, buttons, lists or tables of the page (or window) being explored, as
screen readers offer them: search, pick one, and the explorer goes there (the page element gets the keyboard, so the
browser shows it)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout

from ..i18n import tr
from .widgets import label, matches, search_field, show_items

LIST_TITLES = {"heading": "Headings", "link": "Links", "field": "Form fields", "button": "Buttons", "list": "Lists",
          "table": "Tables"}        # (shown translated)


class ExploreList(QDialog):
    """found: [(words, element)]. picked: the element chosen (after accept)."""

    def __init__(self, kind, found, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr(LIST_TITLES.get(kind, kind)))
        self.found, self.picked = found, None
        lay = QVBoxLayout(self)
        lay.addWidget(label(tr("%d found. Pick one: the explorer goes there.") % len(found), "faint", wrap=True))
        self.search = search_field(self._filter, "Search…")
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName(tr(LIST_TITLES.get(kind, kind)))
        self.items = []
        for i, (words, _) in enumerate(found):
            item = QListWidgetItem(words)
            item.setData(Qt.UserRole, i)
            self.items.append(item)
            self.list.addItem(item)
        if found:
            self.list.setCurrentRow(0)
        self.list.itemActivated.connect(lambda _: self.accept())
        lay.addWidget(self.list, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Go there"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(520, 520)
        self.list.setFocus()

    def _filter(self, text):
        """Items that do not match are taken out (not hidden: screen readers would name the wrong item)."""
        show_items(self.list, self.items, lambda item: matches(text, item.text()))
        if self.list.count() and self.list.currentItem() is None:
            self.list.setCurrentRow(0)

    def accept(self):
        item = self.list.currentItem()
        if item is not None:
            self.picked = self.found[item.data(Qt.UserRole)][1]
        super().accept()
