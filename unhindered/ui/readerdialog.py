"""The screen reader's own settings, the ones people change most, on one page (screenreader.ORCA_OPTIONS /
NVDA_OPTIONS): the reader keeps them in its settings file, which is changed in one go when the dialog is saved (the
reader is started again for that)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QScrollArea, QVBoxLayout, QWidget

from .. import screenreader
from ..i18n import tr
from .widgets import Card, Switch, label


class OrcaDialog(QDialog):
    def __init__(self, parent, values, options=None):
        super().__init__(parent)
        nvda = options is screenreader.NVDA_OPTIONS
        options = options or screenreader.ORCA_OPTIONS
        self.setWindowTitle(tr("NVDA's settings") if nvda else tr("Orca's settings"))
        self.resize(720, 640)
        self.before, self.boxes = dict(values), {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.addWidget(label(tr("What NVDA says, and when. Saving starts NVDA again: it is silent for a few seconds. NVDA's "
                               "own settings (NVDA+N, Preferences) have many more.") if nvda else
                            tr("What Orca says, and when. Saving starts Orca again: it is silent for a few seconds. Orca's "
                               "own preferences window has many more settings."), "help", wrap=True))
        inside = QWidget()
        col = QVBoxLayout(inside)
        col.setContentsMargins(0, 0, 8, 0)
        for group, items in options:
            card = Card(group)
            for name, _, text, choices, about in items:
                if choices is None:
                    box = Switch("")
                    box.setChecked(bool(values[name]))
                else:
                    box = QComboBox()
                    for v, t in choices:
                        box.addItem(tr(t), v)
                    if box.findData(values[name]) < 0:      # (a value set in the reader itself: kept as it is)
                        box.addItem(str(values[name]), values[name])
                    box.setCurrentIndex(max(box.findData(values[name]), 0))
                card.add(tr(text), box, None, tr(about) if about else "")
                self.boxes[name] = box
            col.addWidget(card)
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        lay.addWidget(scroll, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setObjectName("primary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if "enableKeyEcho" in self.boxes:
            self.boxes["enableKeyEcho"].toggled.connect(self._keys)
            self._keys()

    def _keys(self, *_):
        """Which keys only counts when keys are said."""
        on = self.boxes["enableKeyEcho"].isChecked()
        for name in ("enableAlphabeticKeys", "enableNumericKeys", "enablePunctuationKeys", "enableSpace",
                     "enableModifierKeys", "enableFunctionKeys", "enableActionKeys", "enableNavigationKeys"):
            self.boxes[name].setEnabled(on)

    def changes(self):
        """{name: new value} of what is different now."""
        now = {n: b.isChecked() if isinstance(b, Switch) else b.currentData() for n, b in self.boxes.items()}
        return {n: v for n, v in now.items() if v != self.before.get(n)}
