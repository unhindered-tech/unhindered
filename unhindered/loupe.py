"""A loupe that follows the eyes: a window showing the part of the screen you look at, enlarged, just below it (above
it near the bottom of the screen). Built to hold still.

The trouble with a lens that simply follows the gaze: looking at the enlarged copy moves the gaze, so the lens moves,
so its copy moves again (a chase). Here the lens has two states:
- Reading in it: while you look inside the loupe it stays where it is. Only when the gaze stays near a side for EDGE_WAIT does it move on, slowly and further the closer to
  the side (like reading a line to its end), which brings the next words towards the middle of the loupe, where it
  stops again: it settles by itself.
- Looking elsewhere: a short glance outside does nothing, and neither does looking at the original of what the loupe
  shows (the eye estimate wobbles around it). Only when the eyes rest on another spot, clearly away from it, for
  MOVE_S does the loupe move there, gliding.
Blinks and lost eyes give no gaze at all (eyegaze.BlinkGate): the loupe simply stays.

Tuned on two eye recordings (the app's steadied estimate, 100-200 px off, while the eyes rested on dots): still in 86-92% of the frames while reading inside the loupe and 83-96% while looking at
the original (was 21-58% with DEAD 0.4, no side wait, no "near the original" rule); reading along a line with the same
errors ~80% of full speed, with a constant 60 px error 85%; a constant error of 100 px stalls it (a wider middle
was stiller but stalled at 60 px already: the one-dot correction takes a constant error away); resting 1.5 s on a far
spot moves it there 7 times in 10.

How quickly it follows is a choice (FOLLOW): "calm" is the tuning above; "normal" and "quick" move on sooner at the
sides, go elsewhere sooner and leave a smaller area around the original alone. Measured on the same recordings,
still while resting in it / on the original / reading in it / going elsewhere:
calm 86-92% / 83-96% / 80% / 0.68 s; normal 64-78% / 65-88% / 82% / 0.53 s; quick 55-66% / 59-76% / 83% / 0.47 s.
Reading the ORIGINAL text along a line is not followed well by any of them (the word read was in the loupe 16-28% of
the time): the estimate's error is about the width of what a loupe shows. The pointer helps there: the loupe view can
keep the pointer in its middle (loupeview), so the head or a hand moves it precisely and the eyes make the big jumps.

Desktop pixels throughout; gaze in desktop pixels or None."""
import math

GAP = 12                # px between the enlarged part (the source) and the loupe window
DEAD = 0.6              # the middle of the loupe (share of its half width / height): reading there moves nothing
PAN = 1.5               # at the loupe's side: the source moves this many source widths a second
MOVE_S = 0.35           # resting on a spot outside the loupe this long moves it there
STILL = 0.06            # "resting": the gaze stays within this share of the screen width
GLIDE_S = 0.12          # a move glides there (time constant)
NEAR = 0.08             # outside the loupe but this close to what it shows (share of the screen width): stays
MARGIN = 0.0            # this close around the loupe (share of the screen width) still counts as looking in it
EDGE_WAIT = 0.25        # the gaze stays at a side this long before the loupe moves on (eyes rest at a line's end)
# how quickly it follows (app key loupe_follow); the constants above are "calm"
FOLLOW = {"calm": dict(DEAD=DEAD, EDGE_WAIT=EDGE_WAIT, PAN=PAN, MOVE_S=MOVE_S, NEAR=NEAR, STILL=STILL),
          "normal": dict(DEAD=0.5, EDGE_WAIT=0.15, PAN=2.0, MOVE_S=0.3, NEAR=0.04, STILL=0.08),
          "quick": dict(DEAD=0.45, EDGE_WAIT=0.1, PAN=2.0, MOVE_S=0.25, NEAR=0.02, STILL=0.09)}


class Loupe:
    def __init__(self, screen, size=(520, 200), zoom=2.0, origin=(0, 0), follow="calm"):
        """screen: (width, height) of the monitor; origin: its top left on the desktop; follow: a FOLLOW name."""
        self.screen, self.size, self.zoom, self.origin = screen, size, float(zoom), origin
        self.follow = follow if follow in FOLLOW else "calm"
        self.p = FOLLOW[self.follow]
        self.src = None                 # the middle of the enlarged part (desktop px), None before the first gaze
        self.goal = None                # where src glides to
        self.out = None                 # (spot, since): the gaze resting outside the loupe
        self.edge_since = None          # since when the gaze is at a side of the loupe
        self.last = None

    # -- geometry ------------------------------------------------------------------------------------------------
    def source_rect(self):
        """(x, y, w, h) of the part shown enlarged."""
        w, h = self.size[0] / self.zoom, self.size[1] / self.zoom
        return (self.src[0] - w / 2, self.src[1] - h / 2, w, h)

    def window_rect(self):
        """(x, y, w, h) of the loupe window: under the source, or over it when there is no room below."""
        (ox, oy), (sw, sh), (w, h) = self.origin, self.screen, self.size
        x = min(max(self.src[0] - w / 2, ox), ox + sw - w)
        below = self.src[1] + h / self.zoom / 2 + GAP
        y = below if below + h <= oy + sh else self.src[1] - h / self.zoom / 2 - GAP - h
        return (x, max(y, oy), w, h)

    def _clamp(self, p):
        (ox, oy), (sw, sh) = self.origin, self.screen
        hw, hh = self.size[0] / self.zoom / 2, self.size[1] / self.zoom / 2
        return (min(max(p[0], ox + hw), ox + sw - hw), min(max(p[1], oy + hh), oy + sh - hh))

    def inside(self, g):
        x, y, w, h = self.window_rect()
        m = MARGIN * self.screen[0]
        return x - m <= g[0] <= x + w + m and y - m <= g[1] <= y + h + m

    # -- following -----------------------------------------------------------------------------------------------
    def __call__(self, gaze, now):
        """One update: gaze (desktop px) or None (a blink, the eyes not found: nothing moves). -> src."""
        dt = 0.0 if self.last is None else min(now - self.last, 0.1)
        self.last = now
        if gaze is not None:
            if self.src is None:
                self.src = self.goal = self._clamp(gaze)
            elif self.inside(gaze):
                self.out = None
                self._read(gaze, dt, now)
            else:
                self._outside(gaze, now)
        if self.src is not None and self.goal is not None and self.goal != self.src:
            k = 1.0 if dt <= 0 else 1 - math.exp(-dt / GLIDE_S)
            self.src = tuple(a + k * (b - a) for a, b in zip(self.src, self.goal))
            if math.dist(self.src, self.goal) < 0.5:
                self.src = self.goal
        return self.src

    def _read(self, g, dt, now):
        """Looking inside the loupe: still in the middle, moving on near its sides once the gaze stays there."""
        x, y, w, h = self.window_rect()
        goal = list(self.goal)
        pushes = []
        for pos, mid, half in ((g[0], x + w / 2, w / 2), (g[1], y + h / 2, h / 2)):
            off = (pos - mid) / half
            dead = self.p["DEAD"]
            pushes.append((math.copysign(min(max(abs(off) - dead, 0.0) / (1 - dead), 1.0), off)))
        if not any(pushes):
            self.edge_since = None
            return
        if self.edge_since is None:
            self.edge_since = now
        if now - self.edge_since < self.p["EDGE_WAIT"]:
            return
        for i, (push, src_size) in enumerate(zip(pushes, (w / self.zoom, h / self.zoom))):
            goal[i] += push * self.p["PAN"] * src_size * dt
        self.goal = self._clamp(goal)          # (src glides there)

    def near_source(self, g):
        """Looking at (or near) the part the loupe shows, outside the loupe: nothing to move (the estimate wobbles
        around the spot looked at)."""
        x, y, w, h = self.source_rect()
        reach = self.p["NEAR"] * self.screen[0]
        return x - reach <= g[0] <= x + w + reach and y - reach <= g[1] <= y + h + reach

    def _outside(self, g, now):
        """Looking elsewhere: once the eyes rest on one spot, clearly away from what is shown, for MOVE_S, the loupe
        goes there."""
        if self.near_source(g):
            self.out = None
            return
        if self.out is None or math.dist(g, self.out[0]) > self.p["STILL"] * self.screen[0]:
            self.out = (g, now)
            return
        if now - self.out[1] >= self.p["MOVE_S"]:
            self.goal = self._clamp(self.out[0])
            self.out = None

    def place(self, p):
        """Moved by something else (the pointer): show the part around p, at once."""
        self.src = self.goal = self._clamp(p)
        self.out, self.edge_since = None, None
