"""Recording a voice command, take by take: the room is measured first (a warning when it is noisy), then per take
a countdown, "say it now", and the take is the next sound (it starts with the sound and ends at the silence after
it). A take that comes out too short or too long, or none at all, is simply asked for again."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import theme
from ..i18n import tr
from .widgets import Bar

ROOM_S = 1.5            # quiet at the start: the room's noise is measured
COUNT_S = 3             # 3, 2, 1
WAIT_S = 6.0            # no sound this long after "say it now": that take again
NOISY_DB = -42.0        # the room's level (dB of a 10 ms frame) above this: background noise may count as sounds


class RecordDialog(QDialog):
    def __init__(self, parent, listener, shown_name, takes):
        super().__init__(parent)
        self.setWindowTitle(tr("Record \"%s\"") % shown_name)
        self.setMinimumWidth(460)
        self.v, self.want, self.name = listener, takes, shown_name
        self.got, self.shapes, self.lengths = [], [], []
        lay = QVBoxLayout(self)
        self.big = QLabel()
        self.big.setAlignment(Qt.AlignCenter)
        self.big.setStyleSheet("font-size: 40px; font-weight: 700;")
        self.big.setMinimumHeight(70)
        lay.addWidget(self.big)
        self.what = QLabel()
        self.what.setAlignment(Qt.AlignCenter)
        self.what.setWordWrap(True)
        lay.addWidget(self.what)
        self.level = Bar(14, tr("How loud the microphone hears it"))
        lay.addWidget(self.level)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName("faint")
        lay.addWidget(self.note)
        self.done_list = QLabel()
        self.done_list.setWordWrap(True)
        lay.addWidget(self.done_list)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.phase, self.t0 = "room", time.monotonic()
        self.room_db = None
        self._dropped_seen = listener.last_dropped
        self.timer = QTimer(self, interval=50)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._tick()

    def result_takes(self):
        """(takes, shapes) when every take was recorded, else None."""
        return (self.got, self.shapes) if len(self.got) >= self.want else None

    def reject(self):
        self.v.recording = None                 # (the listener matches again)
        self.timer.stop()
        super().reject()

    def _tick(self):
        v, now = self.v, time.monotonic()
        seg = v.seg
        self.level.set(min(max(seg.level / 40.0, 0.0), 1.0), [(12 / 40.0, theme.FAINT)],
                       theme.OK if seg.active else theme.ACCENT)
        if self.phase == "room":
            self.big.setText("…")
            self.what.setText(tr("Stay quiet a moment: measuring the background noise."))
            if now - self.t0 >= ROOM_S:
                self.room_db = seg.floor
                if self.room_db is not None and self.room_db > NOISY_DB:
                    self.note.setText(tr("It is noisy here (%.0f dB): background sounds may be taken as words. A "
                                         "headset, or the noise-reduced microphone (Voice page), helps.") % self.room_db)
                elif self.room_db is not None:
                    self.note.setText(tr("Background: quiet (%.0f dB).") % self.room_db)
                self._next_take()
            return
        if self.phase == "count":
            left = COUNT_S - (now - self.t0)
            if left > 0:
                self.big.setText(str(int(left) + 1))
                self.what.setText(tr("Take %d of %d: get ready…") % (len(self.got) + 1, self.want))
                return
            self.phase, self.t0 = "listen", now
            v.record(1)
        if self.phase == "listen":
            self.big.setText(tr("Say it now"))
            self.big.setStyleSheet("font-size: 40px; font-weight: 700; color: %s;" % theme.OK)
            self.what.setText(tr("\"%s\": it records from the first sound until you stop.") % self.name)
            if v.taken is not None:
                takes, shapes = v.taken
                v.taken = None
                self.got += list(takes)
                self.shapes += list(shapes)
                self.lengths.append(len(takes[0]) / 100.0 if takes else 0.0)     # (10 ms frames)
                self.done_list.setText("  ".join(tr("✓ %.1f s") % s for s in self.lengths))
                if len(self.got) >= self.want:
                    self.timer.stop()
                    self.accept()
                    return
                self._next_take()
                return
            dropped = v.last_dropped
            if dropped is not None and dropped != self._dropped_seen and dropped[0] >= self.t0:
                self._dropped_seen = dropped
                self.note.setText(tr("That sound was %s (%.1f s): this take again.") % (tr(dropped[2]), dropped[1]))
                v.recording = None
                self._next_take()
                return
            if now - self.t0 > WAIT_S and not seg.active:
                self.note.setText(tr("Nothing was heard: this take again (louder, or nearer the microphone)."))
                v.recording = None
                self._next_take()

    def _next_take(self):
        self.phase, self.t0 = "count", time.monotonic()
        self.big.setStyleSheet("font-size: 40px; font-weight: 700;")
