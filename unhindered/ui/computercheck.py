"""What this computer can run (benchmark.py) in the window: a button that measures (about half a minute on a recent
laptop, longer on an old one: each part in its own process, the window keeps working), the advice per feature with
its level in words and a sign (not by colour alone), and "Use this advice". The last result is kept (app key
"benchmark") and shown again. Used by the introduction and the General page."""
import json
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..i18n import tr

SIGN = {"good": "✓", "lighter": "◐", "off": "✗"}
LEVEL_WORDS = {"good": "runs well", "lighter": "runs with a lighter setting", "off": "better switched off"}
PART_NAMES = {"face": "head and face tracking", "hands": "hand gestures", "speech": "read aloud",
              "dictation_base": "dictation (light model)", "dictation_small": "dictation (better model)",
              "ocr": "text from the screen", "words": "word suggestions"}


class _Progress(QObject):
    step = Signal(str)


def apply(store, res):
    """The advice's settings into the person's settings (features switched off are switched off; nothing is switched
    on that the person had switched off)."""
    from .. import abilities as ab
    from ..benchmark import settings_for
    for key, value in settings_for(res).items():
        if key == "features":
            over = ab.overrides(store.cfg)
            for feature, on in value.items():
                if not on:
                    over[feature] = "off"
            store.set("features", ab.dump(over))
        else:
            store.set(key, value)


class ComputerCheck(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.run_button = QPushButton(tr("Check this computer"))
        self.run_button.clicked.connect(self.start)
        self.use_button = QPushButton(tr("Use this advice"))
        self.use_button.setObjectName("primary")
        self.use_button.clicked.connect(self._use)
        row.addWidget(self.run_button)
        row.addWidget(self.use_button)
        row.addStretch(1)
        lay.addLayout(row)
        self.state = QLabel()
        self.state.setObjectName("faint")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.lines = QLabel()
        self.lines.setWordWrap(True)
        self.lines.setTextInteractionFlags(Qt.TextSelectableByKeyboard | Qt.TextSelectableByMouse)
        self.lines.setFocusPolicy(Qt.StrongFocus)
        lay.addWidget(self.lines)
        lay.addStretch(1)
        self.progress = _Progress()
        self.progress.step.connect(lambda name: self.state.setText(tr("Measuring: %s…") % tr(PART_NAMES.get(name, name))),
                                   Qt.QueuedConnection)
        self._show(self._kept())

    def _kept(self):
        try:
            kept = json.loads(self.store.get("benchmark") or "{}")
        except ValueError:
            return None
        return kept if isinstance(kept, dict) and "res" in kept else None

    def start(self):
        from .. import benchmark
        from . import busy
        self.run_button.setEnabled(False)
        self.use_button.setEnabled(False)
        self.state.setText(tr("Measuring… (each part in turn; the window keeps working)"))
        busy.run("benchmark", tr("Checking this computer…"),
                 lambda: benchmark.measure(progress=self.progress.step.emit), self._done)

    def _done(self, res):
        self.run_button.setEnabled(True)
        if isinstance(res, Exception):
            self.state.setText(tr("The check could not run: %s") % res)
            return
        kept = {"when": time.strftime("%Y-%m-%d %H:%M"), "res": res}
        self.store.set("benchmark", json.dumps(kept))
        self._show(kept)
        from .badge import announce
        announce(self, tr("The check is done.") + " " + self.lines.text().replace("\n", " "))

    def _show(self, kept):
        from ..benchmark import advice
        if not kept:
            self.res = None
            self.use_button.setEnabled(False)
            self.state.setText(tr("Not checked yet: the check measures each feature on this computer and says what "
                                  "runs well, what needs a lighter setting and what is better switched off."))
            self.lines.setText("")
            return
        self.res = kept["res"]
        s = self.res.get("specs", {})
        self.state.setText(tr("Checked %s: %s processor threads, %s GB memory.") % (
            kept.get("when", "?"), s.get("cores") or "?", s.get("memory_gb") or "?"))
        self.lines.setText("\n".join(words if feature == "always" else "%s %s (%s)" % (SIGN[level], words,
                                                                                          tr(LEVEL_WORDS[level]))
                                     for feature, level, words in advice(self.res)))
        self.use_button.setEnabled(True)

    def _use(self):
        if self.res is not None:
            apply(self.store, self.res)
            self.state.setText(self.state.text() + " " + tr("The advice is in use."))

