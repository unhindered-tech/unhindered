"""Mouth and tilt calibration. Mouth: how far your mouth opens, and how much your head moves when it opens,
measured at the centre and at the four screen edges.

Head down (chin to chest) squeezes the jaw, so MediaPipe sees less jawOpen there; opening the
mouth also tips the head up a little. Both are measured during --calibrate and undone here,
interpolated between the five measured head positions.
"""

POINTS = ("centre", "left", "right", "up", "down")
FIELDS = ("closed", "open", "dyaw", "dpitch")


def keys():
    """calibration.toml keys, e.g. mouth_open_down."""
    return ["mouth_%s_%s" % (f, p) for p in POINTS for f in FIELDS]


class MouthModel:
    def __init__(self, cal):
        self.cal = cal
        self.ready = cal.get("centre_yaw") is not None and all(cal.get(k) is not None for k in keys())

    def _at(self, field, yaw, pitch):
        """field interpolated at an absolute head pose: centre value plus the left/right change
        (by how far towards that edge you look) plus the up/down change. Clamped at the edges."""
        c = self.cal
        get = lambda p: c["mouth_%s_%s" % (field, p)]
        v = get("centre")
        y, p = yaw - c["centre_yaw"], pitch - c["centre_pitch"]
        side = "left" if y < 0 else "right"
        v += min(y / c[side], 1.0) * (get(side) - get("centre"))
        side = "down" if p < 0 else "up"
        v += min(p / c[side], 1.0) * (get(side) - get("centre"))
        return v

    def openness(self, raw, yaw, pitch):
        """jawOpen rescaled so 0 = your closed mouth and 1 = your wide-open mouth at this head pose."""
        closed = self._at("closed", yaw, pitch)
        span = max(self._at("open", yaw, pitch) - closed, 0.05)
        return min(max((raw - closed) / span, 0.0), 1.2)

    def shift(self, yaw, pitch):
        """(yaw, pitch) degrees the head moves when the mouth is fully open at this head pose."""
        return self._at("dyaw", yaw, pitch), self._at("dpitch", yaw, pitch)


TILT_KEYS = ["centre_roll"] + ["tilt_%s_%s" % (s, f) for s in ("left", "right") for f in ("roll", "dyaw", "dpitch")]


class TiltModel:
    """Tilting your head (ear to shoulder) also turns it a bit, and the camera sees your face
    from below, so a tilt shows up as some yaw/pitch too. --calibrate measures that per side,
    looking at the centre; shift() gives the part of yaw/pitch that comes from the tilt."""

    def __init__(self, cal):
        self.cal = cal
        self.ready = all(cal.get(k) is not None for k in TILT_KEYS)

    def shift(self, roll):
        c = self.cal
        r = roll - c["centre_roll"]
        side = "left" if r < 0 else "right"
        f = min(max(r / c["tilt_%s_roll" % side], 0.0), 1.5)
        return f * c["tilt_%s_dyaw" % side], f * c["tilt_%s_dpitch" % side]


CLICK_KEYS = ["click_%s_%s" % (d, t) for d in ("dyaw", "dpitch") for t in ("base", "yaw", "pitch")]


class ClickModel:
    """How much the head moves when you open your mouth to click, learned from real clicks
    (--learn-clicks) instead of the held wide-open mouth of --calibrate. Per unit of openness:
    base + a * yaw + b * pitch, yaw/pitch relative to the calibrated centre. On 86 recorded clicks
    it left 0.89 degrees of movement (head down 0.75) vs 1.24 for the calibrated shift."""

    def __init__(self, cal):
        self.cal = cal
        self.ready = cal.get("centre_yaw") is not None and all(cal.get(k) is not None for k in CLICK_KEYS)

    def shift(self, yaw, pitch):
        """(yaw, pitch) degrees the head moves at openness 1 at this head pose."""
        c = self.cal
        y, p = yaw - c["centre_yaw"], pitch - c["centre_pitch"]
        return tuple(c["click_%s_base" % d] + c["click_%s_yaw" % d] * y + c["click_%s_pitch" % d] * p
                     for d in ("dyaw", "dpitch"))
