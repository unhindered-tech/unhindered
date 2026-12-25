"""The face from more angles: extra cameras with the role "face" (e.g. one left and one right of the screen) take over
when the main camera loses the face (the head turned far to one side), so the head can turn much further.

No setup: while the main camera and a side camera both see the face, the difference between their head angles (and
position) is learned (the median of recent pairs); a side camera's pose is turned into the main camera's terms with
it. A camera that never sees the face together with the main camera learns it from a side camera that already knows
its own (while that one stands in): left - centre - right in a chain. To save CPU a side camera's face tracker runs only every LEARN_EVERY frames while the main camera sees the face,
and every frame while it does not."""
import collections

import numpy as np

LEARN_EVERY = 5                 # main camera has the face: a side view is looked at every 5th frame (learning)
LOST_S = 0.7                    # standing in starts only after the main camera has lost the face this long
BACK_S = 0.4                    # ... and ends only after it has seen it again this long (no flicking back and forth)
MIN_PAIRS = 20                  # frames where both saw the face, before a side view may take over
KEEP = 90                       # the differences remembered (the newest; a camera that is moved is relearned)


class FaceView:
    """One extra face camera: its stream (camstream.CameraStream), its own face tracker, what it learned."""

    def __init__(self, stream, tracker, label=""):
        self.stream, self.tracker, self.label = stream, tracker, label
        self.diffs = collections.deque(maxlen=KEEP)
        self.offset = None              # main pose - this view's pose (6 numbers), once learned
        self.used = 0                   # frames it stood in for the main camera
        self.shown = (None, None)       # the last frame looked at and its face points

    def look(self):
        """This view's head pose now (its newest frame), or None. The frame and its face points are kept together
        (shown on the Test page: points of an older frame on a newer picture trail behind)."""
        frame = self.stream.latest()
        pose = self.tracker.process(frame) if frame is not None else None
        self.shown = (frame, self.tracker.landmarks if pose is not None else None)
        return pose

    def sample(self):
        """This view now, for recordings: (478x3 face points, 52 expression scores, 6 pose numbers), NaN where its
        camera does not see the face (numbers only, no picture)."""
        pose = self.look()
        lm, bs = self.tracker.landmarks, self.tracker.blendshapes
        seen = pose is not None and lm is not None
        return (np.array([(p.x, p.y, p.z) for p in lm], np.float32) if seen else np.full((478, 3), np.nan, np.float32),
                np.array([b.score for b in bs], np.float32) if seen and bs else np.full(52, np.nan, np.float32),
                np.array(_values(pose), np.float32) if seen else np.full(6, np.nan, np.float32))

    def learn(self, main_pose, pose):
        self.diffs.append(np.array(_values(main_pose)) - np.array(_values(pose)))
        if len(self.diffs) >= MIN_PAIRS:
            self.offset = np.median(np.array(self.diffs), 0)


def _values(pose):
    return (pose.yaw, pose.pitch, pose.roll, pose.x, pose.y, pose.z)


class MultiTracker:
    """The main tracker (tracker.Tracker) with face views beside it; used by the engine like a Tracker. While a view
    stands in, the frame, face points and expressions are that view's (the Live page shows that camera)."""

    def __init__(self, main, views, stand_in=False):
        """stand_in False (the default): the views only give their pictures (and eyes, in the eye test); nothing is
        looked at here, the main camera alone gives the head."""
        self.main, self.views, self.stand_in = main, list(views), stand_in
        self.using = None               # the view standing in now, or None (the main camera)
        self.n = 0
        self.lost_since = self.seen_since = None
        import time
        self.clock = time.monotonic             # (checks give their own)

    def read(self):
        from dataclasses import replace
        pose = self.main.read()
        if not self.stand_in:
            return pose
        self.n += 1
        now = self.clock()
        if pose is None:
            self.seen_since = None
            self.lost_since = self.lost_since or now
        else:
            self.lost_since = None
            self.seen_since = self.seen_since or now
        if self.using is not None and pose is not None and now - self.seen_since < BACK_S:
            pose = None                 # (the main camera back only briefly: the view goes on standing in)
        if pose is not None:
            self.using = None
            if self.n % LEARN_EVERY == 0:
                for v in self.views:
                    vp = v.look()
                    if vp is not None:
                        v.learn(pose, vp)
            return pose
        if self.using is None and self.lost_since is not None and now - self.lost_since < LOST_S:
            return None                 # (lost only briefly, e.g. a hand in front: no switching yet)
        for v in self.views:            # the main camera lost the face: the first view that has it
            if v.offset is None:
                continue
            vp = v.look()
            if vp is not None:
                self.using = v
                v.used += 1
                values = np.array(_values(vp)) + v.offset
                stand_in = replace(vp, yaw=values[0], pitch=values[1], roll=values[2], x=values[3], y=values[4],
                                   z=values[5])
                if self.n % LEARN_EVERY == 0:
                    # a view that has not learned its angle yet learns it from the one standing in (in the main
                    # camera's terms): a camera far to the side that never sees the face together with the main
                    # camera learns through a camera in between
                    for other in self.views:
                        if other is not v and other.offset is None:
                            op = other.look()
                            if op is not None:
                                other.learn(stand_in, op)
                return stand_in
        self.using = None
        return None

    def __getattr__(self, name):
        # (only for what MultiTracker itself does not have: the frame, face points, expressions ... of the camera in
        # use, everything else from the main tracker)
        if name in ("main", "views", "using", "n", "stand_in", "lost_since", "seen_since", "clock"):
            raise AttributeError(name)
        using = self.__dict__.get("using")
        if using is not None and name in ("frame", "landmarks", "blendshapes", "mouth", "eye_v", "matrix"):
            return getattr(using.tracker, name)
        return getattr(self.__dict__["main"], name)

    def close(self):
        self.main.close()
        for v in self.views:
            v.tracker.close()
