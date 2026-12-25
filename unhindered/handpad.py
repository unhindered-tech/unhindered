"""Gesture touchpad, the hand part: while you show a hand gesture that has the
binding "Move the pointer" (default: Pinch), the pointer follows your hand; clicks are bindings too
(e.g. OK -> left click). Face/head triggers with "Move the pointer" are handled in engine.py (the head
moves the pointer while they are on). Two modes (config hand_mode):
- "absolute": 1:1 camera -> screen; pinch in the top left of the view = pointer in the top left.
  Only a safe zone of the image maps to the whole screen: at the image edges, and low down, the
  camera cannot see the whole hand, and the shape rules need the whole hand. Zone margins: config
  hand_zone_left/right/top/bottom (share of the image on that side, as seen mirrored).
- "relative": like a touchpad; the pointer moves as far as the hand does (hand_gain 1 = across the
  safe zone's width = across the screen) from where it is; let go, move back, pinch again to go on.
The camera image is mirrored (your right = right on the screen).

Uses the raw per-frame hand shapes from gestures.py (not the 0.25 s confirmed ones): the pointer
starts after PINCH_S, stays PINCH_LOST_S after the pinch was last seen (a misread frame does not drop
it), the button goes down after OK_S of OK and up after OK_LOST_S without it. Extending the fingers
shifts the hand, so the press goes to where the pinch was AIM_BACK_S before the OK was first seen;
while the button is down the pointer follows the hand with that shift taken off (no jump = no
accidental drag), and after the release it holds still for RELEASE_HOLD_S while the fingers close.
"""
from .filters import OneEuro
from .gesturenames import GESTURES

PINCH_S, PINCH_LOST_S = 0.07, 0.25
OK_S, OK_LOST_S = 0.1, 0.15
AIM_BACK_S = 0.15
RELEASE_HOLD_S = 0.25
MODES = ("absolute", "relative")


class HandPad:
    def __init__(self):
        self.fx = OneEuro(1.0, 0.004)          # in screen pixels: beta x speed (px/s) raises the cutoff
        self.fy = OneEuro(1.0, 0.004)
        self.active = False                     # the hand has the pointer
        self.down = False                       # OK: button down
        self.pos = None                         # smoothed screen position (px)
        self.raw = None                         # (x, y) 0..1 in the mirrored image: the pinch point
        self._pinch_since = self._pinch_seen = None
        self._ok_since = self._ok_seen = None
        self._hist = []                         # (time, pos) of the last half second
        self._offset = (0.0, 0.0)               # added to where the hand says (press shift, relative anchor)
        self._hold_until = 0.0                  # after a release: hold still until then
        self._anchor = False                    # relative: set the offset from the next hand position

    @staticmethod
    def zone_map(mx, my, cfg, clamp=True):
        """Mirrored image point (0..1) -> screen share (0..1 inside the safe zone)."""
        l, r, t, b = (cfg["hand_zone_" + k] for k in ("left", "right", "top", "bottom"))
        fx = (mx - l) / max(1 - l - r, 0.05)
        fy = (my - t) / max(1 - t - b, 0.05)
        if clamp:
            fx, fy = min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0)
        return fx, fy

    def _lost(self):
        self.pos, self.down, self._hist, self._offset, self._anchor = None, False, [], (0.0, 0.0), False
        self.fx.reset()
        self.fy.reset()
        return None, False

    @staticmethod
    def names(hd):
        """The trigger names this hand shows now (as gestures.py reports them, with Left_/Right_)."""
        n = set(hd.get("shapes", ()))
        if hd.get("count") is not None:
            n.add("Fingers_%d" % hd["count"])
        if hd.get("gesture") in GESTURES and hd.get("score", 0.0) >= 0.5:   # not MediaPipe's "None"
            n.add(hd["gesture"])
        if hd.get("side"):
            n |= {"%s_%s" % (hd["side"], x) for x in list(n)}
        return n

    @staticmethod
    def point(hd):
        """Where on the hand the pointer goes (mirrored image 0..1): between thumb and index for a
        pinch/OK, the index tip when pointing, else the middle of the palm."""
        p = hd["points"]
        if "Pinch" in hd["shapes"] or "OK" in hd["shapes"]:
            return 1 - (p[4].x + p[8].x) / 2, (p[4].y + p[8].y) / 2
        if hd.get("gesture") == "Pointing_Up" or any(s.startswith("Point_") or s == "Gun" for s in hd["shapes"]):
            return 1 - p[8].x, p[8].y
        return 1 - p[9].x, p[9].y

    def __call__(self, hands, now, dt, cfg, screen_wh, pointer=None, triggers=frozenset({"Pinch"})):
        """hands: Gestures.hands of this frame; triggers: hand gestures that move the pointer (bindings
        with "Move the pointer"); pointer(): where the pointer is now (relative mode starts there).
        Returns (pointer position or None, ok). ok: a pinch turned into an OK (only when Pinch moves
        the pointer and OK does not): the pointer pauses while it forms and the click lands where the
        pinch was."""
        pinch = ok = None
        found = []
        for hd in hands:
            names = self.names(hd)
            cont = "Pinch" in triggers and "OK" in hd["shapes"] and "OK" not in triggers   # OK continues a pinch
            if names & triggers or cont:
                found.append((self.point(hd), cont))
        if found:                               # two hands: stay with the one followed so far (nearest its point)
            last = self.raw
            pinch, ok = min(found, key=lambda f: (f[0][0] - last[0]) ** 2 + (f[0][1] - last[1]) ** 2) if last \
                else found[0]
        self.raw = pinch
        if pinch is not None:
            self._pinch_seen = now
            if self._pinch_since is None:
                self._pinch_since = now
            if ok:
                self._ok_seen = now
                if self._ok_since is None:
                    self._ok_since = now
        elif self._pinch_seen is not None and now - self._pinch_seen >= PINCH_LOST_S:
            self._pinch_since = self._pinch_seen = self._ok_since = None
        if self._ok_since is not None and not ok and now - self._ok_seen >= OK_LOST_S:
            self._ok_since = None
        if self._pinch_since is None or now - self._pinch_since < PINCH_S:
            self.active = False
            return self._lost()
        relative = cfg["hand_mode"] == "relative"
        if not self.active:                     # just picked up
            self.active = True
            self._anchor = relative
        w, h = screen_wh
        target = None
        if pinch is not None:
            sx, sy = self.zone_map(*pinch, cfg, clamp=not relative)
            g = cfg["hand_gain"] if relative else 1.0
            target = (sx * (w - 1) * g, sy * (h - 1) * g)
        forming = self._ok_since is not None and not self.down
        # (a hand that arrives already in the OK shape still gets a position first)
        if target is not None and (not forming or self.pos is None) and now >= self._hold_until:
            if self._anchor:                    # relative: go on from where the pointer is
                at = self.pos or (pointer() if pointer else (w / 2, h / 2))
                self._offset, self._anchor = (at[0] - target[0], at[1] - target[1]), False
                self.fx.reset()
                self.fy.reset()
            # follow the pinch (not while an OK is forming: the hand shifts as the fingers open)
            x = min(max(target[0] + self._offset[0], 0.0), w - 1.0)
            y = min(max(target[1] + self._offset[1], 0.0), h - 1.0)
            self.pos = (self.fx(x, dt), self.fy(y, dt))
            self._hist = [(t, p) for t, p in self._hist if now - t <= 0.5] + [(now, self.pos)]
        want_down = self._ok_since is not None and now - self._ok_since >= OK_S and self.pos is not None
        if want_down and not self.down and self._hist:
            # press where the pinch was just before the fingers started to open
            before = [p for t, p in self._hist if t <= self._ok_since - AIM_BACK_S]
            self.pos = before[-1] if before else self._hist[0][1]
            self.fx.x, self.fy.x = self.pos
            if target is not None:
                self._offset = (self.pos[0] - target[0], self.pos[1] - target[1])
        elif self.down and not want_down:
            # fingers closing shift the hand back: hold, then absolute = 1:1 again, relative = go on
            self._hold_until = now + RELEASE_HOLD_S
            if relative:
                self._anchor = True
            else:
                self._offset = (0.0, 0.0)
        self.down = want_down
        return self.pos, self.down
