"""My words: what word suggestions learned from the person's typing (wordpredict.Personal), to look at and remove."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QVBoxLayout)

from ..i18n import tr
from .widgets import named, search_field


class MyWords(QDialog):
    def __init__(self, mine, parent=None):
        super().__init__(parent)
        self.mine = mine
        self.setWindowTitle(tr("My words"))
        self.resize(420, 520)
        v = QVBoxLayout(self)
        intro = QLabel(tr("Words learned from your typing, most used first, with how often you typed them. A word is "
                          "suggested once typed twice. Kept only on this computer."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.filter = ""
        v.addWidget(search_field(self._search, "Search words…"))
        self.list = named(QListWidget(), tr("My words"))
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.remove = QPushButton(tr("Remove selected"))
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.remove)
        forget = QPushButton(tr("Forget all"))
        forget.clicked.connect(self._forget_all)
        row.addWidget(forget)
        row.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        self._fill()

    def _fill(self):
        from .widgets import matches
        self.list.clear()
        words = self.mine.listing()
        for w, n in words:
            if not self.filter or matches(self.filter, w):
                it = QListWidgetItem("%s   (%d×)" % (w, n))
                it.setData(Qt.UserRole, w)
                self.list.addItem(it)
        if not words:
            self.list.addItem(QListWidgetItem(tr("Nothing learned yet")))
            self.list.item(0).setFlags(Qt.NoItemFlags)

    def _search(self, text):
        self.filter = text
        self._fill()

    def _remove(self):
        for it in self.list.selectedItems():
            w = it.data(Qt.UserRole)
            if w:
                self.mine.forget(w)
        self.mine.save()
        self._fill()

    def _forget_all(self):
        if QMessageBox.question(self, tr("Forget all"), tr("Forget every word learned from your typing?")) \
                == QMessageBox.Yes:
            self.mine.clear()
            self.mine.save()
            self._fill()
