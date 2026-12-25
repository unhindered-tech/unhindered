"""Posture prompt: asked before every test, recording and minigame, before it starts. The answers go
into the recording (meta "posture"), next to the active profile and all settings, so data can be
matched to how you sat. Last answers are prefilled (app setting "posture")."""
import json
import time

from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ..i18n import tr
from .widgets import label

QUESTIONS = [
    ("where", "Where do you sit?", ["desk chair", "couch", "bed", "standing", "other"]),
    ("screen", "Where is the screen?", ["laptop on a table", "laptop on your lap", "monitor", "other"]),
    ("distance", "Distance to the camera", ["close (< 50 cm)", "normal (50-80 cm)", "far (> 80 cm)"]),
    ("light", "Light", ["bright", "normal", "dim", "light behind you"]),
    ("glasses", "Glasses", ["no", "yes"]),
]


# scenarios = conditions (conditions.py): named sets of answers; a recording belongs to the one its answers match
from ..conditions import DEFAULT as DEFAULT_SCENARIOS, load as _load_conditions, of as scenario_of  # noqa: E402


def scenarios(store):
    return _load_conditions(store.get("scenarios"))


class PostureDialog(QDialog):
    def __init__(self, parent, last="", purpose="this", scens=None):
        super().__init__(parent)
        self.scens = scens or [dict(x) for x in DEFAULT_SCENARIOS]
        self.setWindowTitle(tr("Your posture"))
        self.setMinimumWidth(560)
        try:
            prev = json.loads(last) if last else {}
        except ValueError:
            prev = {}
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.addWidget(label("How are you sitting right now?", "cardtitle"))
        lay.addWidget(label("Stored with %s, so data from different postures can be told apart. "
                            "Answer for how you sit now, not usually." % purpose, "help", wrap=True))
        srow = QWidget()
        sh = QHBoxLayout(srow)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.addWidget(QLabel(tr("Scenario:")))
        for sc in self.scens:
            b = QPushButton(sc["name"])
            b.clicked.connect(lambda _=False, sc=sc: self._fill(sc))
            sh.addWidget(b)
        sh.addStretch(1)
        lay.addWidget(srow)
        grid = QGridLayout()
        grid.setVerticalSpacing(10)
        self.groups = {}
        for row, (key, question, options) in enumerate(QUESTIONS):
            grid.addWidget(QLabel(question), row, 0)
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            group = QButtonGroup(self)
            for opt in options:
                b = QPushButton(opt)
                b.setCheckable(True)
                b.setChecked(prev.get(key) == opt)
                group.addButton(b)
                h.addWidget(b)
            h.addStretch(1)
            group.buttonClicked.connect(self._check)
            self.groups[key] = group
            grid.addWidget(box, row, 1)
        grid.addWidget(QLabel(tr("Anything else")), len(QUESTIONS), 0)
        self.note = QLineEdit(prev.get("note", ""))
        self.note.setPlaceholderText(tr("e.g. leaning back, headphones, kids around"))
        grid.addWidget(self.note, len(QUESTIONS), 1)
        lay.addLayout(grid)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("Continue"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._check()

    def _fill(self, sc):
        """A scenario button: its answers checked (glasses too)."""
        for key, group in self.groups.items():
            for b in group.buttons():
                b.setChecked(b.text() == sc.get(key))
        self._check()

    def _check(self, *_):
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(
            all(g.checkedButton() is not None for g in self.groups.values()))

    def answers(self):
        a = {k: g.checkedButton().text() for k, g in self.groups.items()}
        a["note"] = self.note.text().strip()
        a["asked"] = time.strftime("%Y-%m-%d %H:%M:%S")
        sc = scenario_of(a, self.scens)
        if sc not in ("other", "unknown"):
            a["scenario"] = sc
        return a


def ask(parent, store, purpose="this"):
    """Posture answers (dict), or None if cancelled. Remembers them for next time."""
    d = PostureDialog(parent, store.get("posture"), purpose, scenarios(store))
    if d.exec() != QDialog.Accepted:
        return None
    a = d.answers()
    store.set("posture", json.dumps({k: v for k, v in a.items() if k != "asked"}))
    return a
