"""unhindered --game pong|pong-side|pop: small games played with your head; every game is
recorded as training data, like --collect (numbers only, no images; the mouse is not touched).

pong       the paddle at the bottom follows your head left/right; your eyes follow the ball.
pong-side  the paddle on the left follows your head up/down.
bricks     pong with a wall of bricks to break (paddle at the bottom, head left/right).
pop        targets appear and shrink: aim with your head, pop them with a mouth click.

Each game starts with the 5-dot head setup (tap Space at each). Space starts a round (2 minutes for
pong, 90 s for pop); after a round Space plays again, Esc quits.

Per frame, besides the face data: "object" [x, y, r] (ball or target, NaN when none), "cursor"
(paddle centre or aim point), "mouth_open" (calibrated openness) and "event" (1 hit/pop, 2 miss,
3 mouth click, 0 nothing).
"""
import math
import random
import time

import numpy as np

from .collect import Recording, window
from .config import EYE_LOOK_CENTRE, load_calibration, load_config
from .filters import OneEuro
from .mouthcal import MouthModel

FG, DIM, HEAD, OK, MARK, BAD = "#e8e8e8", "#4a5560", "#4a90ff", "#40d070", "#ffb000", "#ff6060"
NAN3 = [math.nan] * 3
ROUND_S = {"pong": 120.0, "pong-side": 120.0, "bricks": 180.0, "pop": 90.0}
ROW_COLOURS = ["#e05050", "#e09040", "#d8c040", "#50b860", "#4a90ff", "#a070e0"]
REPEAT_GAP = 0.35
DRAW_HZ = 60


class HeadCursor:
    """5-dot head setup (tap Space at each), then head pose -> screen position (linear fit),
    with the same eye up/down correction as the tracker when that is switched on."""

    def __init__(self, w, h, cfg, cal):
        m = 0.06
        self.points = [(fx * w, fy * h) for fx, fy in ((0.5, 0.5), (m, 0.5), (1 - m, 0.5), (0.5, m), (0.5, 1 - m))]
        self.w, self.h = w, h
        self.cal, self.fit, self.sampling, self.buf = [], None, None, []
        self.filt = [OneEuro(0.6, 0.01), OneEuro(0.6, 0.01)]
        self.eye_gain = cfg["eye_pitch_gain"] if cfg["eye_compensate"] else 0.0
        self.freeze, self.eye_held = cfg["mouth_freeze"], None
        self.eye_centre = cal["eye_look_centre"] if cal.get("eye_look_centre") is not None else EYE_LOOK_CENTRE

    def angles(self, pose, tracker, mouth=0.0):
        pitch = pose.pitch
        if self.eye_gain and tracker.eye_v is not None:
            # the mouth also moves eye_v: while it is open, keep the value from before (as the tracker)
            if mouth < self.freeze or self.eye_held is None:
                self.eye_held = tracker.eye_v
            pitch += self.eye_gain * (self.eye_held - self.eye_centre)
        return pose.yaw, pitch

    def setup(self, pose, tracker, now, tap):
        """During setup; returns True once all 5 points are done."""
        if tap and self.sampling is None and pose is not None:
            self.sampling, self.buf = now, []
        if self.sampling is not None:
            if pose is not None:
                self.buf.append(self.angles(pose, tracker))
            if now - self.sampling >= 0.5 and self.buf:
                self.cal.append((*np.mean(self.buf, 0), *self.points[len(self.cal)]))
                self.sampling = None
                if len(self.cal) == len(self.points):
                    a = np.array(self.cal)
                    self.fit = np.linalg.lstsq(np.c_[a[:, :2], np.ones(len(a))], a[:, 2:], rcond=None)[0]
                    return True
        return False

    def draw_setup(self, c):
        x, y = self.points[len(self.cal)]
        col = OK if self.sampling is not None else MARK
        c.create_oval(x - 18, y - 18, x + 18, y + 18, outline=col, width=3)
        c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline="")
        c.create_text(self.w / 2, self.h * 0.30, text="HEAD SETUP %d/5" % (len(self.cal) + 1), fill=FG,
                      font=("TkDefaultFont", 20, "bold"))
        c.create_text(self.w / 2, self.h * 0.30 + 30, fill=FG, font=("TkDefaultFont", 13),
                      text="Point your head (and eyes) at the dot and tap Space. Keep still for a moment.")

    def __call__(self, pose, tracker, dt, mouth=0.0):
        if pose is None or self.fit is None:
            return None
        p = np.array([*self.angles(pose, tracker, mouth), 1.0]) @ self.fit
        return (min(max(self.filt[0](p[0], dt), 0), self.w - 1), min(max(self.filt[1](p[1], dt), 0), self.h - 1))


class Pong:
    def __init__(self, w, h, side):
        self.w, self.h, self.side = w, h, side
        self.size = 0.24 * (h if side else w)       # paddle length
        self.r = 14
        self.hits = self.misses = 0
        self.serve(1.0)

    def serve(self, delay):
        self.wait = delay
        self.speed = 520.0
        a = random.uniform(-0.6, 0.6)
        if self.side:                               # from the right, towards the left paddle
            self.x, self.y = self.w * 0.8, random.uniform(0.2, 0.8) * self.h
            self.vx, self.vy = -math.cos(a), math.sin(a)
        else:                                       # from the top, towards the bottom paddle
            self.x, self.y = random.uniform(0.2, 0.8) * self.w, self.h * 0.15
            self.vx, self.vy = math.sin(a), math.cos(a)

    def step(self, dt, cur):
        """Move the ball; returns 1 on a hit, 2 on a miss, 0 otherwise."""
        if self.wait > 0:
            self.wait -= dt
            return 0
        w, h, r = self.w, self.h, self.r
        self.x += self.vx * self.speed * dt
        self.y += self.vy * self.speed * dt
        if self.side:
            if self.x > w - r:
                self.x, self.vx = w - r, -abs(self.vx)
            if self.y < r or self.y > h - r:
                self.y, self.vy = min(max(self.y, r), h - r), -self.vy
            line, along, pad = 60 + r, self.y, (cur[1] if cur else None)
            if self.x < line:
                return self._paddle(along, pad)
        else:
            if self.y < r:
                self.y, self.vy = r, abs(self.vy)
            if self.x < r or self.x > w - r:
                self.x, self.vx = min(max(self.x, r), w - r), -self.vx
            line, along, pad = h - 60 - r, self.x, (cur[0] if cur else None)
            if self.y > line:
                return self._paddle(along, pad)
        return 0

    def _paddle(self, along, pad):
        if pad is not None and abs(along - pad) <= self.size / 2 + self.r:
            off = (along - pad) / (self.size / 2)    # -1..1: where on the paddle it hit
            a = off * 1.0
            if self.side:
                self.x, self.vx, self.vy = 60 + 2 * self.r, math.cos(a), math.sin(a)
            else:
                self.y, self.vx, self.vy = self.h - 60 - 2 * self.r, math.sin(a), -math.cos(a)
            self.speed = min(self.speed * 1.06, 1400.0)
            self.hits += 1
            return 1
        self.misses += 1
        self.serve(1.0)
        return 2

    def obj(self):
        return [self.x, self.y, self.r] if self.wait <= 0 else NAN3

    def draw(self, c, cur):
        h = self.h
        if cur:
            if self.side:
                c.create_rectangle(44, cur[1] - self.size / 2, 60, cur[1] + self.size / 2, fill=HEAD, outline="")
            else:
                c.create_rectangle(cur[0] - self.size / 2, h - 60, cur[0] + self.size / 2, h - 44, fill=HEAD, outline="")
        if self.wait <= 0:
            c.create_oval(self.x - self.r, self.y - self.r, self.x + self.r, self.y + self.r, fill=FG, outline="")

    def score(self):
        return "hits %d   misses %d" % (self.hits, self.misses)


class Bricks(Pong):
    """Pong at the bottom with a wall of bricks at the top: the ball breaks a brick when it hits one.
    A cleared wall is rebuilt."""
    COLS, ROWS = 12, 6

    def __init__(self, w, h):
        self.broken = 0
        self.wall()
        super().__init__(w, h, False)

    def wall(self):
        self.bricks = {(r, q) for r in range(self.ROWS) for q in range(self.COLS)}

    def rect(self, r, q):
        bw, bh, top = self.w / self.COLS, self.h * 0.04, self.h * 0.08
        return q * bw + 3, top + r * bh + 3, (q + 1) * bw - 3, top + (r + 1) * bh - 3

    def serve(self, delay):
        super().serve(delay)
        self.y = self.h * 0.5                       # below the wall, heading down to the paddle

    def step(self, dt, cur):
        ev = super().step(dt, cur)
        if self.wait > 0:
            return ev
        for r, q in sorted(self.bricks):
            x0, y0, x1, y1 = self.rect(r, q)
            if x0 - self.r < self.x < x1 + self.r and y0 - self.r < self.y < y1 + self.r:
                self.bricks.discard((r, q))
                self.broken += 1
                # bounce off the side it went in the least
                px = min(self.x - (x0 - self.r), (x1 + self.r) - self.x)
                py = min(self.y - (y0 - self.r), (y1 + self.r) - self.y)
                if px < py:
                    self.vx = -self.vx
                else:
                    self.vy = -self.vy
                if not self.bricks:
                    self.wall()
                break
        return ev

    def draw(self, c, cur):
        for r, q in self.bricks:
            c.create_rectangle(*self.rect(r, q), fill=ROW_COLOURS[r % len(ROW_COLOURS)], outline="")
        super().draw(c, cur)

    def score(self):
        return "bricks %d   misses %d" % (self.broken, self.misses)


class Pop:
    LIFE = 4.0

    def __init__(self, w, h, cfg):
        self.w, self.h, self.cfg = w, h, cfg
        self.pops = self.misses = 0
        self.down, self.aim = False, None
        self.new(0.6)

    def new(self, delay):
        self.wait, self.age = delay, 0.0
        self.x, self.y = random.uniform(0.08, 0.92) * self.w, random.uniform(0.1, 0.92) * self.h

    def radius(self):
        return max(60 * (1 - self.age / self.LIFE), 0.0) + 12

    def step(self, dt, cur, mouth):
        """Returns 1 popped, 2 missed (shrank away), 3 a click that missed, 0 otherwise."""
        c = self.cfg
        ev = 0
        # like the tracker: the aim is where the pointer was when the mouth started to open
        if mouth >= c["mouth_freeze"] and self.aim is None:
            self.aim = cur
        elif mouth < c["mouth_freeze"]:
            self.aim = None
        if not self.down and mouth >= c["mouth_open"]:
            self.down = True
            ev = 3
            at = self.aim or cur
            if self.wait <= 0 and at and math.dist(at, (self.x, self.y)) <= self.radius():
                self.pops += 1
                self.new(0.4)
                return 1
        elif self.down and mouth <= c["mouth_close"]:
            self.down = False
        if self.wait > 0:
            self.wait -= dt
            return ev
        self.age += dt
        if self.age >= self.LIFE:
            self.misses += 1
            self.new(0.4)
            return 2
        return ev

    def obj(self):
        return [self.x, self.y, self.radius()] if self.wait <= 0 else NAN3

    def draw(self, c, cur):
        if self.wait <= 0:
            r = self.radius()
            c.create_oval(self.x - r, self.y - r, self.x + r, self.y + r, outline=MARK, width=4)
            c.create_oval(self.x - 4, self.y - 4, self.x + 4, self.y + 4, fill=MARK, outline="")
        if cur:
            col = OK if self.down else HEAD
            c.create_line(cur[0] - 16, cur[1], cur[0] + 16, cur[1], fill=col, width=3)
            c.create_line(cur[0], cur[1] - 16, cur[0], cur[1] + 16, fill=col, width=3)

    def score(self):
        return "popped %d   missed %d" % (self.pops, self.misses)


HELP = {"pong": "Keep the ball in play: the paddle follows your head left/right.",
        "bricks": "Break the bricks: the paddle follows your head left/right.",
        "pong-side": "Keep the ball in play: the paddle follows your head up/down.",
        "pop": "Aim at the targets with your head and pop them by opening your mouth."}


class Snapshot:
    """The tracker values of one camera frame, copied so the camera thread can go on to the next."""

    def __init__(self, tracker):
        self.landmarks, self.blendshapes, self.matrix = tracker.landmarks, tracker.blendshapes, tracker.matrix
        self.mouth, self.eye_v, self.frame = tracker.mouth, tracker.eye_v, tracker.frame


def camera(tracker, out, stop):
    """Background thread: read the camera (~30 frames per second) so drawing does not wait for it."""
    while not stop.is_set():
        pose = tracker.read()
        out.put((time.monotonic(), pose, Snapshot(tracker)))


def run(tracker, game, note, here):
    import queue
    import threading
    cfg, cal = load_config(), load_calibration()
    mm = MouthModel(cal)
    ov, keys, focus = window("unhindered game: " + game, ("space", "Escape"))
    w, h, c = ov.w, ov.h, ov.c
    rec = Recording(here, note, (w, h), protocol="game", game=game, round_s=ROUND_S[game], rounds=[],
                    eye_compensate=cfg["eye_compensate"], eye_pitch_gain=cfg["eye_pitch_gain"], draw_hz=DRAW_HZ)
    meta = rec.meta
    head = HeadCursor(w, h, cfg, cal)
    stage, g, t_round, last_tap, last = "setup", None, 0.0, 0.0, None
    frames, stop = queue.Queue(), threading.Event()
    cam = threading.Thread(target=camera, args=(tracker, frames, stop), daemon=True)
    cam.start()
    # the camera gives ~30 frames per second; the game is moved and drawn at DRAW_HZ (a ball drawn
    # only 30 times a second jumps ~50 px at top speed and looks doubled on a 60 Hz screen).
    # The recording stays one row per camera frame.
    pose, cur, mouth, face = None, None, 0.0, False
    t_cam = t_draw = time.monotonic()
    tap_pending, ev_pending = False, 0
    try:
        while True:
            now = time.monotonic()
            dt, t_draw = min(max(now - t_draw, 1e-3), 0.1), now
            tap = False
            while keys:
                k = keys.pop(0)
                if k == "Escape":
                    raise KeyboardInterrupt
                if k == "space":
                    tap = tap or now - last_tap > REPEAT_GAP
                    last_tap = now
            tap_pending = tap_pending or tap
            # new camera frames: head cursor, mouth, setup, recording
            while not frames.empty():
                t, pose, snap = frames.get()
                cdt, t_cam = min(max(t - t_cam, 1e-3), 0.1), t
                face = pose is not None
                mouth = 0.0
                if pose is not None:
                    mouth = mm.openness(snap.mouth, pose.yaw, pose.pitch) if mm.ready else snap.mouth
                cur = head(pose, snap, cdt, mouth)
                if stage == "setup":
                    if head.setup(pose, snap, t, tap_pending):
                        meta["head_fit"] = head.fit.tolist()
                        stage = "ready"
                    tap_pending = False
                rec.add(snap, pose, t, stage, object=g.obj() if stage == "play" else NAN3,
                        cursor=list(cur) if cur else [math.nan] * 2, mouth_open=mouth, event=ev_pending)
                ev_pending = 0
            # the game itself, at the drawing rate
            if stage in ("ready", "over") and tap_pending:
                tap_pending = False
                g = (Bricks(w, h) if game == "bricks" else Pop(w, h, cfg) if game == "pop"
                     else Pong(w, h, game == "pong-side"))
                stage, t_round = "play", 0.0
                meta["rounds"].append(dict(t_start=now))
            elif stage == "play":
                tap_pending = False
                t_round += dt
                ev = g.step(dt, cur, mouth) if game == "pop" else g.step(dt, cur)
                ev_pending = ev_pending or ev           # goes into the next recorded camera frame
                if t_round >= ROUND_S[game]:
                    stage, last = "over", g.score()
                    meta["rounds"][-1].update(t_end=now, score=last)

            c.delete("all")
            if stage == "setup":
                head.draw_setup(c)
            else:
                if stage == "play":
                    g.draw(c, cur)
                    c.create_text(w / 2, 20, text="%s   %.0f s left" % (g.score(), ROUND_S[game] - t_round),
                                  fill=DIM, font=("TkDefaultFont", 14))
                else:
                    if cur:
                        c.create_oval(cur[0] - 10, cur[1] - 10, cur[0] + 10, cur[1] + 10, fill=HEAD, outline="")
                    title = game.upper() if stage == "ready" else "Round over: " + last
                    c.create_text(w / 2, h * 0.4, text=title, fill=FG, font=("TkDefaultFont", 26, "bold"))
                    c.create_text(w / 2, h * 0.4 + 44, text=HELP[game] + "  Space = %s, Esc = quit." % (
                        "start" if stage == "ready" else "play again"), fill=FG, font=("TkDefaultFont", 14))
            msgs = []
            if not face:
                msgs.append("no face: is the camera uncovered?")
            if not focus[0]:
                msgs.append("PAUSED: this window lost the keyboard; click it")
            for j, s in enumerate(msgs):
                c.create_text(w / 2, h - 90 - 30 * j, text=s, fill=BAD, font=("TkDefaultFont", 15, "bold"))
            ov.root.update()
            time.sleep(max(0.0, t_draw + 1 / DRAW_HZ - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        cam.join(timeout=2)
        ov.close()
        if meta["rounds"] and "t_end" not in meta["rounds"][-1] and g is not None:
            meta["rounds"][-1].update(t_end=time.monotonic(), score=g.score(), unfinished=True)
        rec.save()
    print("unhindered: %s, %d round(s), %d frames -> %s" % (game, len(meta["rounds"]), len(rec.frames["t"]), rec.out))
    return rec.out
