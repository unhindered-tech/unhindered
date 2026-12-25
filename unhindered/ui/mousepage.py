"""Mouse page (output): how the pointer moves (the mode, part of the profile, and its settings, with a live strip that
shows their effect), reversing it, pausing it while typing, and dwell click. What moves the pointer is input: the
head (Head & eyes), a camera mouse (a hand or face gesture), the eyes."""
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ..bindings import binding
from ..i18n import tr
from ..outputs import CURVES
from . import theme
from .bindingspage import binding_rows
from .headpage import MODE_CHOICES
from .widgets import Bar, CurveView, HeadView, Page, StickView, check, combo, label, slider


class MousePage(Page):
    def __init__(self, store, app=None):
        super().__init__("Mouse", "How the pointer moves. The mode is part of the profile; only its settings are "
                                  "shown. What moves the pointer is set on the input pages (Head & eyes, Camera "
                                  "mouse).")
        self.store, self.app = store, app
        s = store
        # live strip: see what a slider does while moving it (the old window always showed this)
        strip = QWidget()
        sh = QHBoxLayout(strip)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(12)
        self.head = HeadView()
        self.head.setFixedSize(280, 150)
        self.stick, self.curve = StickView(), CurveView()
        self.readout = label("", None)
        self.readout.setStyleSheet("font-family: monospace")
        for wdg in (self.head, self.stick, self.curve, self.readout):
            sh.addWidget(wdg)
        sh.addStretch(1)
        self.widget_(strip)
        c = self.card("Mode")
        combo(s, c, "mode", "Mode", MODE_CHOICES, "Gestures only: the head does not move the pointer; a camera "
              "mouse or your own mouse does. Your bindings work in every mode.")
        c = self.desktop = self.card("Desktop mode", "Your head points at a spot on the screen. Calibrate first: "
                                                      "your comfortable head range then covers the whole screen.")
        combo(s, c, "centre_mode", "Screen centre", [("look", "where I looked during calibration"),
                                                      ("range", "the middle of my range of motion")],
              "the middle of your range: for a head that turns further one way than the other (each side then "
              "gets half of your range)")
        slider(s, c, "jitter_px", "Steady zone", 0, 40, 1, " px", "the pointer only moves once the target moved this far")
        slider(s, c, "smooth_screen", "Steadiness", 0.05, 2, 0.05, "", "lower = steadier when holding still, a bit more lag")
        slider(s, c, "beta_screen", "Fast response", 0, 2, 0.01, "", "higher = less lag when moving")
        check(s, c, "type_pause_screen", "Pause while typing", "no movement while you press keys")
        c = self.joystick = self.card("Games mode", "Look away from the centre to keep turning, faster the further "
                                                    "you look. End turns tracking on and re-centres: look straight ahead.")
        slider(s, c, "joy_deadzone_x", "Dead zone left/right", 0, 20, 0.5, "°", "no turning this close to the centre")
        slider(s, c, "joy_deadzone_y", "Dead zone up/down", 0, 20, 0.5, "°", "an ellipse: diagonals stay diagonal")
        slider(s, c, "joy_range", "Full speed at", 0, 45, 1, "°", "0 = your calibrated far reach (else the screen edges)")
        slider(s, c, "joy_max_speed", "Top speed", 100, 5000, 50, "", "mouse pixels per second at full speed")
        combo(s, c, "joy_curve", "Curve", [(n, n) for n in CURVES],
              "power: gentle start; s-curve: gentle start and top; exponential: slow longer, then fast")
        slider(s, c, "joy_expo", "Curve strength", 1, 4, 0.1, "", "1 = straight line; higher = more curved")
        slider(s, c, "joy_speed_smooth", "Speed smoothing", 0, 0.6, 0.01, " s", "evens out the turning speed")
        check(s, c, "joy_return_stop", "Stop when turning back", "moving your head back towards the centre stops turning at once (the stick goes back to the middle, even when you move back only a little); untick: it slows down as you come back")
        slider(s, c, "joy_return_speed", "Counts as turning back", 2, 40, 1, "°/s", "lower = reacts to slower movements back")
        slider(s, c, "smooth_joystick", "Steadiness", 0.05, 2, 0.05, "", "lower = steadier, a bit more lag")
        slider(s, c, "beta_joystick", "Fast response", 0, 2, 0.01, "", "higher = less lag when moving")
        check(s, c, "type_pause_joystick", "Pause while typing", "")
        c = self.direct = self.card("Mouse-like mode", "Head movement = mouse movement. Turn slowly for fine control, "
                                                       "quickly to go far. To reach further, 'lift the mouse' (a binding "
                                                       "with 'Pointer holds still', e.g. open mouth), move back, let go.")
        slider(s, c, "direct_gain", "Speed", 0.3, 3, 0.05, "×", "1 = your calibrated head range crosses the whole screen")
        slider(s, c, "direct_accel", "Acceleration", 0, 1.5, 0.05, "", "higher = slow turns finer, fast turns further")
        slider(s, c, "direct_anchor", "Stay near aim", 0, 1, 0.05, "", "pulls the pointer towards where your head points")
        slider(s, c, "deadband", "Ignore below", 0, 0.5, 0.01, "°", "tremor smaller than this is ignored")
        slider(s, c, "smooth_direct", "Steadiness", 0.05, 2, 0.05, "", "lower = steadier, a bit more lag")
        slider(s, c, "beta_direct", "Fast response", 0, 2, 0.01, "", "higher = less lag when moving")
        check(s, c, "type_pause_direct", "Pause while typing", "")
        c = self.card("Pointer")
        check(s, c, "invert_x", "Reverse left/right", "")
        check(s, c, "invert_y", "Reverse up/down", "")
        slider(s, c, "type_pause_time", "Typing pause", 0, 3, 0.1, " s", "the pointer stays still this long after the last key (0 = only while a key is down; switch it off per mode)")
        c = self.card("Dwell click", "Keep the pointer still for a moment instead of opening your mouth or making a "
                                     "gesture. It happens once; move the pointer to make it possible again.")
        from .widgets import lab as _lab
        _lab(self.store, c)
        slider(s, c, "dwell_time", "Hold still for", 0.4, 3, 0.1, " s", "")
        slider(s, c, "dwell_px", "Still means within", 3, 60, 1, " px", "pointer movement smaller than this counts as still")
        self.dwell_bar = c.wide(Bar(12, tr("Dwell: how far until it clicks")))
        c.wide(label("Dwell does:", "faint"))
        binding_rows(c, store, lambda b: b["trigger"] == "Dwell",
                     binding("Dwell", "left_tap", modes=("screen", "direct", "gestures")), record=False,
                     empty=tr("Nothing yet (dwell is off)."))
        store.changed.connect(lambda k: self._mode() if k in ("mode", "*") else None)
        self._mode()

    def _mode(self):
        m = self.store.get("mode")
        self.desktop.setVisible(m == "screen")
        self.joystick.setVisible(m == "joystick")
        self.direct.setVisible(m == "direct")
        self.stick.setVisible(m == "joystick")
        self.curve.setVisible(m == "joystick")

    def live(self, snap):
        cfg, cal = self.store.cfg, self.store.cal
        live = snap.live if snap else None
        self.head.update_from(live, cfg, cal)
        if cfg["mode"] == "joystick":
            self.stick.update_from(live)
            self.curve.update_from(live, cfg, cal)
        if live and live.get("face"):
            self.readout.setText(tr("yaw   %+6.1f°\npitch %+6.1f°\nroll  %+6.1f°\n%s%s") % (
                live["yaw"], live["pitch"], live["roll"], tr("ON") if live["on"] else tr("OFF (preview)"),
                "  holding still" if live.get("frozen") else ""))
        else:
            self.readout.setText(tr("no face") if live else tr("tracker not running"))
        self.dwell_bar.set(live.get("dwell", 0.0) if live else None, [], theme.OK)
