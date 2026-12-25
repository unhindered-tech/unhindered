"""Touchpad page: gesture touchpads, pointer and scroll bindings, hand combinations and hand settings."""
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QPushButton, QWidget

from ..bindings import binding
from .bindingspage import binding_rows
from . import theme
from ..i18n import tr
from .widgets import FlowLayout, CameraView, Page, check, combo, label, named, slider


TOUCH_MODES = ("screen", "direct", "gestures")


class TouchpadPage(Page):
    """Gesture touchpad: any gesture (pinch, OK, kiss ...) can be set to move the pointer, configured like
    every other binding. What moves the pointer and what clicks are bindings; this page
    shows the ones that belong to the touchpad, its switch and settings."""
    wants_gestures = True
    wants_pad = True

    def __init__(self, store, app=None):
        super().__init__("Camera mouse", "Move the pointer with a gesture: a hand gesture (e.g. pinch) moves it "
                         "with your hand; a face gesture (e.g. a kiss) lets your head move it while you hold it, "
                         "like a touchpad. It works through bindings: one that moves the pointer switches it on. Clicks "
                         "are gestures too. Works in Desktop, Mouse-like and Gestures only mode. Combinations of "
                         "gestures: the binding editor (\"+ and…\", \"+ then…\").")
        self.store, self.app = store, app
        self.hands_off = self.card(None, "Hand gestures are switched off (Features page): face gestures and your "
                                   "head still move the pointer here; the hand parts are hidden.")
        self._card_pointer()
        self._card_clicking()
        self._card_scrolling()
        self._card_touchpads()
        self._card_settings()
        self._tp_fill()
        store.changed.connect(lambda k: self._hands_shown() if k in ("features", "abilities", "*") else None)
        self._hands_shown()

    def _hands_shown(self):
        """The hand-only parts (combinations, the hands' safe zone) only while hand gestures are on
        (Features page)."""
        from ..abilities import enabled
        on = enabled(self.store.cfg, "hands")
        self.hands_off.setVisible(not on)
        self.zone_card.setVisible(on)

    def _card_pointer(self):
        s = self.store
        c = self.card("What moves the pointer, what clicks", "These are bindings (action 'Move the pointer' and the "
                      "clicks); change them here or on the Bindings page.")
        from ..bindings import CLICKS, HAND, POINTER
        binding_rows(c, s, lambda b: b["action"] == POINTER or (
            b["action"] in CLICKS and b["trigger"].removesuffix("_x2") in HAND),
            binding("Pinch", POINTER, modes=TOUCH_MODES))

    def _card_clicking(self):
        s = self.store
        c = self.card("Clicking where you point", "For every click, whatever gesture or sound does it (moved here "
                      "from the mouth settings: any gesture can click).")
        slider(s, c, "click_freeze", "Pause on click", 0, 1, 0.05, " s", "the pointer holds still when any click starts")
        slider(s, c, "drag_release", "Drag after", 0, 15, 0.5, "°",
               "a binding with 'hold still' pauses the pointer while its gesture forms; turning your head this far "
               "moves it again (drag). 0 = never")

    def _card_scrolling(self):
        s = self.store
        c = self.card("Scrolling", "Move a page up and down with your hand, as you would drag it on a phone's "
                      "touchscreen. Hold up the gesture of a scroll binding (an open hand, unless you chose another) "
                      "and move that hand up or down: the page follows it. Lower the hand or change the gesture to "
                      "stop. A face gesture scrolls by turning your head instead. The mouse pointer stays where it "
                      "is meanwhile. Sideways scrolling is set per binding (its Act column on the Bindings page). "
                      "This works with the camera mouse switched off too.")
        from ..bindings import SCROLL
        binding_rows(c, s, lambda b: b["action"] == SCROLL, binding("Open_Palm", SCROLL, modes=TOUCH_MODES))
        combo(s, c, "scroll_style", "How the page moves", [("follow", "with the hand, like dragging a touchscreen"),
                                                           ("hold", "keeps scrolling while the hand is held away")],
              "With the hand: the page moves as far as your hand does, slow or fast. Keeps "
              "scrolling: move the hand up or down from where it started and hold it there; the further away, "
              "the faster")
        slider(s, c, "scroll_speed", "Scroll speed", 0.2, 4, 0.1, "×", "how far the page moves for the same hand movement")
        check(s, c, "scroll_reverse", "Reverse the direction", "the page moves the other way from your hand")

    def _card_touchpads(self):
        c = self.card("Camera mice", "Like a mouse with different speeds (DPI): each camera mouse has its own speed, "
                      "steadiness and safe zone. A 'Move the pointer' binding picks one (Bindings page, its Keys "
                      "column), e.g. pinch = Normal and kiss = Precise: slow and steady with one gesture.")
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.tp_pick = named(QComboBox(), tr("Camerapad"))
        self.tp_pick.currentIndexChanged.connect(lambda _: self._tp_show())
        h.addWidget(self.tp_pick)
        for text, fn in ((tr("New…"), self._tp_new), (tr("Rename…"), self._tp_rename), (tr("Remove"), self._tp_remove)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
            if fn == self._tp_remove:
                self.tp_remove = b
            elif fn == self._tp_rename:
                self.tp_rename_b = b
        c.add(tr("Camerapad"), row)
        self.tp_mode = QComboBox()
        for m, text in (("absolute", "absolute: camera view = screen"), ("relative", "relative: like a touchpad")):
            self.tp_mode.addItem(tr(text), m)
        self.tp_mode.currentIndexChanged.connect(lambda _: self._tp_set("mode", self.tp_mode.currentData()))
        c.add(tr("Hand: mode"), self.tp_mode, help_text=tr(
            "absolute: hand top left = pointer top left. relative: moves as far as your hand; let go and do it again "
            "to go further. Face gestures always move it relative (with your head)"))
        self.tp_fields = {}
        for f, name, lo, hi, step, unit, help_ in (
                ("gain", "Speed (relative)", 0.05, 4, 0.05, "×",
                 "1 = hand across the zone / head across your calibrated range = pointer across the screen; lower = "
                 "like a lower mouse DPI"),
                ("steady", "Steadiness", 0, 3, 0.05, " Hz",
                 "extra smoothing: lower = steadier, a little more lag. 0 = the normal smoothing"),
                ("zone_left", "Margin left", 0, 0.45, 0.01, "", "share of the camera view left out (hands)"),
                ("zone_right", "Margin right", 0, 0.45, 0.01, "", "share of the camera view left out (hands)"),
                ("zone_top", "Margin top", 0, 0.45, 0.01, "", "share of the camera view left out (hands)"),
                ("zone_bottom", "Margin bottom", 0, 0.45, 0.01, "", "share of the camera view left out (hands)")):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(step)
            sp.setDecimals(2)
            sp.setSuffix(unit)
            if f == "steady":
                sp.setSpecialValueText(tr("normal"))
            sp.valueChanged.connect(lambda v, f=f: self._tp_set(f, round(v, 2)))
            c.add(tr(name), sp, help_text=tr(help_))
            self.tp_fields[f] = sp

    def _card_settings(self):
        s = self.store
        c = self.card("Settings")
        combo(s, c, "grab_pace", "Grab with a face gesture", [("steady", "steady (fewer accidental grabs)"),
                                                              ("quick", "quick (a bit sooner)")],
              "a face gesture (eyebrows, kiss…) takes the pointer once it is steady: steady waits up to 0.4 s, quick up "
              "to 0.3 s. Quick also grabs more often during the quick raises of a double")
        c2 = self.zone_card = self.card("Safe zone (hands)", "Only the middle of the camera view is used: at the edges and low down "
                                            "the camera cannot see your whole hand. The dashed box below (of the "
                                            "camera mouse chosen above); the circle is where the pointer would go.")
        self.cam = CameraView(480, 360, source="auto")     # (a hands camera when there is one)
        c2.wide(self.cam)
        self.info = c2.wide(label("", None, wrap=True))

    # touchpads (touchpads.py): Normal = the profile's hand_* keys, the others in the profile key "touchpads"
    def _tp_fill(self, select=None):
        from ..touchpads import NORMAL, load
        cur = select or self.tp_pick.currentData() or NORMAL
        self.tp_pick.blockSignals(True)
        self.tp_pick.clear()
        for n in load(self.store.cfg):
            self.tp_pick.addItem(tr(n) if n == NORMAL else n, n)
        self.tp_pick.setCurrentIndex(max(self.tp_pick.findData(cur), 0))
        self.tp_pick.blockSignals(False)
        self._tp_show()

    def _tp_show(self):
        from ..touchpads import NORMAL, get
        name = self.tp_pick.currentData() or NORMAL
        tp = get(self.store.cfg, name)
        self._tp_busy = True
        self.tp_mode.setCurrentIndex(max(self.tp_mode.findData(tp["mode"]), 0))
        for f, sp in self.tp_fields.items():
            sp.setValue(float(tp[f]))
        self._tp_busy = False
        self.tp_remove.setEnabled(name != NORMAL)
        self.tp_rename_b.setEnabled(name != NORMAL)

    def _tp_set(self, field, value):
        from ..touchpads import NORMAL, NORMAL_KEYS, dump, extra
        if getattr(self, "_tp_busy", False):
            return
        name = self.tp_pick.currentData() or NORMAL
        if name == NORMAL:
            self.store.set(NORMAL_KEYS[field], value)
            return
        ex = extra(self.store.cfg)
        for t in ex:
            if t["name"] == name:
                t[field] = value
        self.store.set("touchpads", dump(ex))

    def _tp_names(self):
        from ..touchpads import load
        return set(load(self.store.cfg))

    def _tp_new(self):
        from PySide6.QtWidgets import QInputDialog
        from ..touchpads import NORMAL, dump, extra, get
        name, ok = QInputDialog.getText(self, tr("New camera mouse"), tr("Name:"))
        name = name.strip()
        if not ok or not name or name in self._tp_names() or name == NORMAL:
            return
        base = dict(get(self.store.cfg, self.tp_pick.currentData() or NORMAL), name=name)   # a copy of the shown one
        self.store.set("touchpads", dump(extra(self.store.cfg) + [base]))
        self._tp_fill(name)

    def _tp_rename(self):
        from PySide6.QtWidgets import QInputDialog
        from ..touchpads import NORMAL, dump, extra
        old = self.tp_pick.currentData()
        if not old or old == NORMAL:
            return
        name, ok = QInputDialog.getText(self, tr("Rename camera mouse"), tr("Name:"), text=old)
        name = name.strip()
        if not ok or not name or name == old or name in self._tp_names() or name == NORMAL:
            return
        ex = extra(self.store.cfg)
        for t in ex:
            if t["name"] == old:
                t["name"] = name
        self.store.set("touchpads", dump(ex))
        # bindings that use it follow the new name
        self.store.set("bindings", [dict(b, keys=name) if b["action"] == "move_pointer" and b["keys"] == old else b
                                    for b in self.store.get("bindings")])
        self._tp_fill(name)

    def _tp_remove(self):
        from ..touchpads import NORMAL, dump, extra
        name = self.tp_pick.currentData()
        if not name or name == NORMAL:
            return
        self.store.set("touchpads", dump([t for t in extra(self.store.cfg) if t["name"] != name]))
        # its bindings go back to Normal
        self.store.set("bindings", [dict(b, keys="") if b["action"] == "move_pointer" and b["keys"] == name else b
                                    for b in self.store.get("bindings")])
        self._tp_fill(NORMAL)

    def _add(self, add):
        have = {(b["trigger"], b["action"]) for b in self.store.get("bindings")}
        new = [b for b in add if (b["trigger"], b["action"]) not in have]
        if new:
            self.store.set("bindings", self.store.get("bindings") + new)

    def live(self, snap):
        pad = snap.pad if snap else None
        from ..touchpads import NORMAL, as_cfg, get
        tp = get(self.store.cfg, self.tp_pick.currentData() or NORMAL)
        self.cam.update_from(snap, as_cfg(self.store.cfg, tp), zone=True, pinch=pad[2] if pad else None)
        if not snap:
            self.info.setText("")
            return
        hands = ["%s hand: %s, %d fingers %s" % (hd["side"] or "?", hd["gesture"] or "-", hd["count"],
                                                 " ".join(hd["shapes"])) for hd in snap.hands] or [tr("no hand")]
        tp = snap.live.get("touchpad", "")
        self.info.setText(tr("Camera mouse now: %s\n\n") % tp + "\n".join(hands))
        on = tp.startswith(tr("ON"))
        if self.info.property("on") != on:
            self.info.setProperty("on", on)
            self.info.setStyleSheet("color: %s" % (theme.OK if on else theme.TEXT))
