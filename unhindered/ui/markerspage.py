"""Printed markers page (input): the sheet to print, what a marker held up can trigger (also as a dial), and pointing
with one. Shown while the feature "Printed markers" is on (Features page)."""
from PySide6.QtWidgets import QPushButton

from ..i18n import tr
from .widgets import Page, combo, lab, label, number


class MarkersPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Printed markers", "Square black-and-white tags printed on paper: held up to the camera, "
                                            "each one is an input of its own, apart from the face and the hands.")
        s = store
        self.app, self.store = app, store
        c = self.card("The sheet", "Print the sheet at 100 %, cut out a marker with its white edge and hold it up "
                      "flat to the camera, or fix it to a card, a cap or a mouth stick. Bigger markers are found from "
                      "further away and while they move.")
        combo(s, c, "marker_size", "Printed size", [(3.0, "3 cm"), (4.0, "4 cm"), (5.0, "5 cm"), (6.0, "6 cm")],
              "the side of the black square you cut out; the sheet is made in this size", float)
        sheet = QPushButton(tr("Make the marker sheet…"))
        sheet.setObjectName("primary")
        sheet.setToolTip(tr("a PDF with the 10 markers in the printed size above; print it at 100 %"))
        sheet.clicked.connect(self._marker_sheet)
        c.add("", sheet)
        self.marker_state = c.wide(label("", "faint", wrap=True))
        c = self.card("What a marker can trigger", "Each of the 10 markers is a trigger for bindings (Bindings page, "
                      "\"Printed markers\"): shown at all, the way its top points (upright, to your left, upside down, "
                      "to your right), tilted sideways, one edge nearer the camera, and turned like a dial: every step "
                      "you turn it is one trigger, to your left or to your right (bind a key to each, or Scroll: a "
                      "notch a step). Bound to \"Move the pointer\", a held-up marker moves the pointer as far as you "
                      "move it.")
        number(s, c, "marker_turn_step", "A dial step", 1, 2 ** 31 - 1, "°", "how far you turn a marker for one step: "
               "any number, also more than a full turn (360). With only a few degrees the wobble of a hand can already "
               "be a step")
        c = self.card("Pointing like a head mouse", "A marker on a cap, headband, glasses or a mouth stick points "
                      "instead of the face: it works whatever the face looks like (covered, a mask, a beard, or a face "
                      "the tracker loses). Face expressions still come from the face when it is seen. Fix it flat "
                      "facing the camera, then calibrate again (Head & eyes page).")
        lab(s, c)
        combo(s, c, "head_source", "The head's turn from", [
            ("face", "the face"), ("marker", "the marker"), ("either", "the face; the marker when the face is lost")],
            "the marker alone: calibrate with it; 'when the face is lost': it learns how the marker follows your face "
            "while both are seen (turn your head around a little), then stands in")
        combo(s, c, "marker_id", "Which marker", [(-1, tr("any of them (the biggest in view)"))]
              + [(k, tr("marker %d") % (k + 1)) for k in range(10)],
              "the sheet has 10 different markers: pick yours, so another one in view (someone else's, a second set-up) "
              "is ignored", int)

    def _marker_sheet(self):
        """Save the printable marker sheet (a PDF, A4) and open it."""
        import os
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        from .. import marker
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the marker sheet"),
                                              str(Path.home() / "unhindered-markers.pdf"), "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        marker.sheet_pdf(path, float(self.store.get("marker_size")))
        from ..system import PLATFORM
        if PLATFORM == "windows":
            os.startfile(path)                  # (Windows only)
        else:
            from .. import launch
            launch.run("xdg-open %s" % __import__("shlex").quote(path))

    def live(self, snap):
        cfg = self.store.cfg
        mk = getattr(snap, "marker", None) if snap else None
        src = cfg.get("head_source", "face")
        from ..abilities import enabled
        seen = sorted(mk[4]) if mk and len(mk) > 4 else []
        if src == "face":
            text = (tr("Printed markers are switched off (Features page): they are not looked for")
                    if not enabled(cfg, "markers") else
                    tr("the tracker is not running") if snap is None else
                    tr("seen now: marker %s") % ", ".join(str(i + 1) for i in seen) if seen else
                    tr("no marker seen; hold one up to the camera: it shows with its number on the Live page"))
        else:
            text = (tr("the tracker is not running") if snap is None else
                    tr("waiting for the restart…") if mk is None else
                    tr("no marker seen") if mk[0] is None else
                    tr("marker %d points") % (mk[3] + 1) if (src == "marker" or mk[1]) and len(mk) > 3
                    and mk[3] is not None else
                    tr("the marker points") if src == "marker" or mk[1] else
                    tr("marker seen; the face points (the marker stands in when the face is lost)") if mk[2] else
                    tr("marker seen; learning how it follows your face: turn your head around a little"))
        if self.marker_state.text() != text:
            self.marker_state.setText(text)
        return False
