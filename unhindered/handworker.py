"""Hand recognition in a separate process. The gesture recogniser costs 40-75 ms per frame on
a laptop with an i5-1235U (measured), and MediaPipe runs all its work one call at a time inside a
process, so in the tracker it cut everything to 9-15 fps (games stuttered). In its own process it runs on
other cores: the head keeps the camera's frame rate, hand results arrive alongside (a frame or two later).

The frame goes through shared memory; only numbers come back (21 points per hand, side, gesture). A frame
is sent only when the worker is free (otherwise skipped), so it never falls behind. The worker process
has the same network lock as the tracker (inherited kernel lock + netguard.install_child).
"""
import os
import pickle
import queue
import struct
import subprocess
import sys
import threading
import time
import types
from multiprocessing import shared_memory

import numpy as np

MAX_BYTES = 1920 * 1080 * 3
# no hand for IDLE_AFTER s: look only every IDLE_GAP s (the palm search costs ~46 ms per frame even with
# no hand in view: 85% of a CPU core at 30 fps; with a 0.1 s gap 66%, with 0.2 s 20%, measured: at 10 Hz
# the recogniser's threads apparently never rest); back to every frame when a hand shows up (a new hand
# was seen after ~0.1 s, worst case ~0.25 s)
IDLE_AFTER, IDLE_GAP = 0.5, 0.2


def _worker(conn, shm_name, model, num_hands):
    """The worker process (`python -m unhindered.handworker`, or the packaged app with --hand-worker): its own program, so nothing of the app
    is imported again (multiprocessing's "spawn" re-ran the starting script, which could start a
    second app)."""
    from . import netguard
    netguard.install_child()                    # before MediaPipe is imported
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision
    def make(n):
        return vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
            base_options=BaseOptions(model_asset_path=str(model)), running_mode=vision.RunningMode.VIDEO,
            num_hands=n))
    # one recogniser per number of hands looked for (fixed when a recogniser is made): a profile switch between
    # 1 and 2 hands only picks the other one (before: the whole process was started again, seconds without hands)
    recs = {num_hands: make(num_hands)}
    failures = 0
    shm = shared_memory.SharedMemory(name=shm_name)
    try:                                        # the app owns (and removes) it; Python 3.12 has no track=False
        from multiprocessing import resource_tracker
        resource_tracker.unregister(shm._name, "shared_memory")
    except Exception:
        pass
    last = -1
    try:
        while True:
            msg = conn.recv()
            if msg is None:
                break
            h, w, ms = msg[:3]
            n = msg[3] if len(msg) > 3 else num_hands
            if n not in recs:
                recs[n] = make(n)
            rec = recs[n]
            ms = max(ms, last + 1)              # VIDEO mode needs increasing timestamps
            last = ms
            frame = np.ndarray((h, w, 3), np.uint8, buffer=shm.buf)
            try:
                res = rec.recognize_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
                                                       data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), ms)
            except Exception as e:
                # MediaPipe failed inside (seen once after 13.6 min with two hands: "CalculatorGraph::Run()
                # failed: ... Packet isn't the sole owner of the holder"); its graph is unusable after that: a new
                # recogniser, no hands for this frame, and go on (before: this process died and stopped the tracker)
                failures += 1
                print("unhindered: hand recogniser failed (%d): %s; starting it again" % (failures, str(e)[:200]),
                      file=sys.stderr, flush=True)
                try:
                    rec.close()
                except Exception:
                    pass
                recs[n] = make(n)
                conn.send([])
                continue
            hands = []
            for i, pts in enumerate(res.hand_landmarks):
                side = res.handedness[i][0].category_name if i < len(res.handedness) and res.handedness[i] else None
                g = res.gestures[i][0] if i < len(res.gestures) and res.gestures[i] else None
                hands.append((side, g.category_name if g else None, g.score if g else 0.0,
                              [(p.x, p.y, p.z) for p in pts]))
            conn.send(hands)
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        shm.close()


def _send(f, obj):
    """One message on a pipe: its length, then the pickled object (both ends are our own processes)."""
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    f.write(struct.pack("<I", len(data)) + data)
    f.flush()


def _recv(f):
    """The next message from a pipe (EOFError when the other end is gone)."""
    head = f.read(4)
    if len(head) < 4:
        raise EOFError
    n = struct.unpack("<I", head)[0]
    data = f.read(n)
    if len(data) < n:
        raise EOFError
    return pickle.loads(data)


class HandWorker:
    """The app's side: starts the worker with its stdin/stdout as the two pipes (works the same on Linux and
    Windows: no file descriptors or handles to pass), a thread reads its results so poll() never waits."""

    def __init__(self, model, num_hands=1):
        self.shm = shared_memory.SharedMemory(create=True, size=MAX_BYTES)
        from .system import FROZEN, app_dir
        cmd = [sys.executable, "--hand-worker"] if FROZEN else [sys.executable, "-m", "unhindered.handworker"]
        self.proc = subprocess.Popen(cmd + [self.shm.name, str(model), str(num_hands)], cwd=app_dir(),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._results = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.busy = False
        self.latest = []                        # hands of the newest result: (side, gesture, score, points)
        self.last_hand = self.last_sent = 0.0
        self.results = 0
        self.dead = None                        # time the worker was found gone (Gestures starts a new one)
        self.num_hands = num_hands              # hands to look for: sent with every frame, can change any time

    def _gone(self):
        """The worker process ended (or its pipe broke): no hands from it; never an error for the tracker."""
        if self.dead is None:
            self.dead = time.monotonic()
            print("unhindered: the hand process ended (exit %s); hands are off until it is started again"
                  % self.proc.poll(), file=sys.stderr, flush=True)
        self.busy, self.latest = False, []

    def submit(self, frame, ms):
        """Hand a frame to the worker if it is free (else skip it). Then take a result if one is ready."""
        self.poll()
        if self.dead is not None or self.proc.poll() is not None:
            self._gone()
            return
        if self.busy or frame is None or frame.nbytes > MAX_BYTES:
            return
        now = time.monotonic()
        if now - self.last_hand > IDLE_AFTER and now - self.last_sent < IDLE_GAP:
            return                              # no hand lately: look less often
        self.last_sent = now
        h, w = frame.shape[:2]
        np.ndarray((h, w, 3), np.uint8, buffer=self.shm.buf)[:] = frame
        try:
            _send(self.proc.stdin, (h, w, ms, self.num_hands))
        except (OSError, ValueError):
            self._gone()
            return
        self.busy = True

    def _read(self):
        """Thread: results from the worker into a queue; None when it ends."""
        try:
            while True:
                self._results.put(_recv(self.proc.stdout))
        except (EOFError, OSError, ValueError, pickle.UnpicklingError):
            self._results.put(None)

    def poll(self):
        while self.busy and self.dead is None:
            try:
                got = self._results.get_nowait()
            except queue.Empty:
                break
            if got is None:                     # the worker died (before: EOFError stopped the whole tracker)
                self._gone()
                return
            self.latest = [(side, g, score, [types.SimpleNamespace(x=x, y=y, z=z) for x, y, z in pts])
                           for side, g, score, pts in got]
            self.busy = False
            self.results += 1
            if self.latest:
                self.last_hand = time.monotonic()

    def close(self):
        try:
            _send(self.proc.stdin, None)
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(1.0)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        self.shm.close()
        self.shm.unlink()


class _Pipes:
    """The worker's side: messages in on stdin, out on its original stdout. Anything else printing to stdout
    (a library) goes to stderr instead, so it cannot break a message."""

    def __init__(self):
        self.r = os.fdopen(os.dup(0), "rb")
        self.w = os.fdopen(os.dup(1), "wb")
        try:
            os.dup2(2, 1)
        except OSError:                         # no error output (a Windows app without a console): discard
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        sys.stdout = sys.stderr if sys.stderr is not None else open(os.devnull, "w")

    def recv(self):
        return _recv(self.r)

    def send(self, obj):
        _send(self.w, obj)


def main(argv):
    """The worker program: argv = shared memory name, model path, number of hands."""
    shm_name, model, num_hands = argv[:3]
    _worker(_Pipes(), shm_name, model, int(num_hands))


if __name__ == "__main__":
    main(sys.argv[1:])
