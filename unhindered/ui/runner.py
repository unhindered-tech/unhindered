"""The tracker engine in a thread of the app: camera, virtual mouse/UDP, End key, engine.step() per
frame. The window reads the latest Snapshot (no copying of settings back and forth: the store hands
new settings over with configure(), taken over between two frames)."""
import os
import threading
import time
import traceback

from PySide6.QtCore import QThread, Signal

from ..gesturenames import FACE
from ..system import is_unhindered, runtime_dir

PIDFILE = runtime_dir() / "unhindered.pid"          # same as cli.py: one tracker uses the camera at a time


FAILED_FRAMES = 60      # frames failing in a row (~2 s) before the tracker stops with the error
RETRY_S = 2.0           # a lost camera: tried again this often
TAKE_CHECK_S = 5.0      # how often it is checked whether bound keys should be taken (a screen reader may start)


def open_switches(keys, cfg, devs=None, reader=None):
    """The switch / pedal devices the person picked (app key switch_devices: a JSON list of identities), read
    directly when allowed (switchdev.py); a device that is not there or not allowed is left out with a log line."""
    import json
    from .. import switchdev
    try:
        wanted = json.loads(cfg.get("switch_devices") or "[]")
    except ValueError:
        wanted = []
    if not wanted or not hasattr(keys, "switches"):
        return []
    devs = switchdev.devices() if devs is None else devs
    for ident in wanted:
        dev = switchdev.find(ident, devs)
        if dev is None:
            print("unhindered: switch %s is not connected" % ident.split(":", 2)[-1], flush=True)
            continue
        try:
            keys.switches.append((reader or switchdev.SwitchReader)(dev.path))
        except OSError as e:
            print("unhindered: switch %s cannot be read: %s" % (dev.name, e.strerror or e), flush=True)
    return keys.switches


def take_keys(cfg, reader=None):
    """Whether bound keys are taken from other programs (app key key_triggers_take): "yes", "no", or "auto" = taken
    unless a screen reader runs (a key grab makes the program in front lose the keyboard for a moment at every
    press, and the reader then reads its whole window again)."""
    want = cfg.get("key_triggers_take", "auto")
    if want in ("yes", "no"):
        return want == "yes"
    if reader is None:
        from ..system import screen_reader_running
        reader = screen_reader_running()
    return not reader


class Snapshot:
    """What the window shows of one frame (references, not copies: each frame makes new objects)."""
    __slots__ = ("frame", "landmarks", "hands", "face", "thr", "blocked", "active", "seen", "events", "doubles", "live",
                 "pad", "t", "blend", "counts", "hand_frame", "hand_src", "cams", "marker", "fired", "counting")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class Runner(QThread):
    status = Signal(str)                        # "starting" / "running" / "stopped" / "error: ..." / "camera lost" /
                                                # "camera moved: <number>"
    camera_identity = None

    def __init__(self, here, cfg, cal):
        super().__init__()
        self.here = here
        self.cfg, self.cal = cfg, cal
        self.lock = threading.Lock()
        self.pending = None                     # (cfg, cal) to take over before the next frame
        self.toggle_wanted = False
        self.recenter_wanted = False
        self.on_wanted = None
        self.keep_running = True
        self.snapshot = None
        self.engine = None
        self.show_gestures = False              # test pages want gestures (and hands) computed
        self.force_hands = False                # the setup wizard tests hands even with the hand feature off
        self.test_pad = None                    # a dry hand touchpad for the test page, or None
        self.events_log = []                    # (time, name) of recent doubles (test page)
        self.mask_painter = None                # the meeting webcam's face mask (masks.py), made at first use
        self.streams = []                       # (settings, camstream.CameraStream) of the extra cameras
        self.multi = None                       # faceviews.MultiTracker when there are face views
        self.cal_samples = None                 # calibrating: list the window empties (raw head per frame)
        self.cal_confirms = 0                   # calibrating: End presses (confirm a step, not on/off)
        self.frame_hook = None                  # recording in the app: called with (engine, tracker) per frame
        self.uncal_off = False                  # start with tracking output off (not calibrated yet)
        self.vcam, self._vcam_look = None, 0.0  # the virtual camera writer, when one is on; when last looked for one
        self.vcam_state = ""                    # "", "missing", "loop", "sending" or "error: ..." (the General page)

    def configure(self, cfg, cal):
        with self.lock:
            self.pending = (cfg, cal)

    def toggle(self):
        self.toggle_wanted = True

    def recenter(self):
        """Where the head points now becomes the centre (also a binding action)."""
        self.recenter_wanted = True

    def set_on(self, on):
        """Tracking output on/off, done by the tracker thread between two frames (not from the window
        thread: letting go of keys there could cross the tracker's own)."""
        self.on_wanted = on

    def on_target(self):
        """Tracking output on, counting a request not applied yet."""
        want, engine = self.on_wanted, self.engine          # one read each: the tracker thread changes them
        if want is not None:
            return want
        return engine.on if engine else True

    def stop(self, wait=True):
        self.keep_running = False
        if wait:
            self.wait(5000)

    @staticmethod
    def other_instance():
        """PID of another running tracker (headless or app), or None."""
        try:
            pid = int(PIDFILE.read_text())
            if pid != os.getpid() and is_unhindered(pid):
                return pid
        except (OSError, ValueError):
            pass
        return None

    PROOF_READS = 3

    def _gives_pictures(self, tracker):
        """After opening it again: whether the camera really gives pictures (a depth camera's stuck sensor opens
        fine and then sends nothing, which made "lost" and "back" alternate)."""
        for _ in range(self.PROOF_READS):
            if not self.keep_running:
                return False
            tracker.read()
            if getattr(tracker, "missing_since", None) is None:
                return True
        return False

    def _wait_for_camera(self, engine, tracker):
        """The camera gives no pictures (unplugged, a loose cable): let go of every held key and button, say so
        (status "camera lost"), and open it again every RETRY_S until it is back or the tracker is stopped."""
        if engine.mouse is not None:
            engine.mouse.release_all()
        print("unhindered: camera lost: waiting for it", flush=True)
        self.status.emit("camera lost")
        while self.keep_running:
            end = time.monotonic() + RETRY_S
            while self.keep_running and time.monotonic() < end:
                time.sleep(0.1)
            if not self.keep_running:
                return
            try:
                tracker.reopen()
            except Exception:                   # (not there yet: OpenCV raises or the open fails)
                from ..system import find_camera
                moved = find_camera(self.camera_identity)       # (plugged in again under another number?)
                if moved is None or moved == getattr(tracker, "open_args", (None,))[0]:
                    continue
                try:
                    tracker.reopen(moved)
                except Exception:
                    continue
                if not self._gives_pictures(tracker):
                    continue
                print("unhindered: camera back as camera %d" % moved, flush=True)
                self.status.emit("camera moved: %d" % moved)    # (the app keeps the new number)
            else:
                if not self._gives_pictures(tracker):
                    continue
                print("unhindered: camera back", flush=True)
            self.status.emit("running")
            return

    def run(self):
        self.status.emit("starting")
        tracker = engine = keys = None
        try:
            other = self.other_instance()
            if other:                           # starting replaces a tracker that still runs
                os.kill(other, 15)
                time.sleep(1.0)
            PIDFILE.write_text(str(os.getpid()))
            from ..system import FACE_MODEL_FAILS, cpu_has_avx
            face_model = True
            if cpu_has_avx() is False:          # (older MediaPipe ended the whole program here: tried once, apart)
                from ..benchmark import face_model_runs
                face_model = face_model_runs()
                if not face_model:
                    from .. import system
                    system.MODELS_OFF = True
                    print("unhindered: " + FACE_MODEL_FAILS, flush=True)
                    self.status.emit("note: face model")
            from ..cli import log_click
            from ..engine import Engine
            from ..hotkey import Hotkey
            from ..outputs import MouseOutput, UdpOutput
            from ..tracker import Tracker
            cfg, cal = self.cfg, self.cal
            from .. import virtualcam
            w, h = virtualcam.camera_size(cfg)  # (sharper while meeting programs get the picture)
            tracker = Tracker(self.here / "models" / "face_landmarker.task", camera=cfg["camera"], width=w, height=h,
                              fps=virtualcam.camera_fps(cfg),
                              steady_fps=cfg.get("camera_steady_fps", True), face_model=face_model)
            from ..camstream import TURNS
            tracker.turn = cfg.get("camera_turn") if cfg.get("camera_turn") in TURNS else "none"
            from ..system import camera_identity
            self.camera_identity = camera_identity(cfg["camera"])   # (to find it back under another number)
            keys = Hotkey("none")               # (the on/off key is a binding now: Key:end -> Tracking on/off)
            open_switches(keys, cfg)
            mouse = MouseOutput(cfg, cal) if cfg["output"] in ("mouse", "both") else None
            dev = getattr(mouse, "mouse", None)
            readers = getattr(keys, "switches", None)
            if dev is not None and hasattr(dev, "button") and isinstance(readers, list):
                for sw in readers:        # (keys of a switch device no binding uses reach the desktop)
                    sw.pass_on = lambda code, value, dev=dev: dev.button(value, code)
            udp = UdpOutput(cfg["port"]) if cfg["output"] in ("udp", "both") else None
            engine = Engine(cfg, cal, tracker, mouse, udp, self.here / "models", keys, None, log_click)
            engine.no_models = not face_model
            from .. import camstream            # more cameras, each with a role (General page)
            from ..system import camera_name
            extra = camstream.load(cfg)
            clash = camstream.same_device(extra, cfg["camera"])      # (one device's pictures cannot all run)
            self.streams = []
            for c in extra:
                if c["camera"] in clash:
                    self.streams.append((c, camstream.Unavailable(
                        "the same camera as %s: it gives only one of its pictures at a time" % camera_name(clash[c["camera"]]))))
                else:
                    self.streams.append((c, camstream.CameraStream(c["camera"], c["size"], fps=c["fps"],
                                                                   region=c["region"],
                                                                   steady_fps=cfg.get("camera_steady_fps", True),
                                                                   turn=c["turn"])))
            engine.hand_sources = [(c["camera"], s.latest, camstream.hand_sides(c))
                                   for c, s in self.streams if c["role"] == "hands"]
            faces = [(c, s) for c, s in self.streams if c["role"] == "face"] if face_model else []
            if faces:                           # the face from more angles: they stand in when the main loses it
                from ..faceviews import FaceView, MultiTracker
                model = self.here / "models" / "face_landmarker.task"
                tracker = MultiTracker(tracker, [FaceView(s, Tracker(model, capture=False), str(c["camera"]))
                                                 for c, s in faces], stand_in=bool(cfg.get("face_views_stand_in")))
                engine.tracker = tracker
            self.multi = tracker if faces else None
            # printed markers: triggers, and they may give the head (marker.py; looked for while the feature is on)
            from ..marker import MarkerTracker
            tracker = MarkerTracker(tracker, cfg.get("head_source", "face"), float(cfg.get("marker_size", 5.0)),
                                    int(cfg.get("marker_id", -1)))
            engine.tracker = tracker
            if self.uncal_off:
                engine.set_on(False)
            self.engine = engine
            self.status.emit("running")
            failed = 0                          # frames failing in a row
            take_check = 0.0
            while self.keep_running:
                with self.lock:
                    pending, self.pending = self.pending, None
                if pending:
                    engine.configure(*pending)
                if hasattr(keys, "set_take") and time.monotonic() >= take_check:
                    take_check = time.monotonic() + TAKE_CHECK_S        # (a screen reader may start later)
                    keys.set_take(take_keys(engine.cfg))
                pressed = bool(keys.pressed())     # (a key object that answers None counts as not pressed)
                busy = self.cal_samples is not None or self.frame_hook is not None
                engine.busy = busy                  # voice/gesture tracking on/off waits too
                if busy:                            # calibrating/recording: End confirms, on/off waits
                    self.cal_confirms += pressed + engine.confirms
                    engine.confirms = 0
                    self.toggle_wanted = False
                elif pressed or self.toggle_wanted:
                    self.toggle_wanted = False
                    engine.set_on(not engine.on)
                    self.status.emit("running")
                if self.recenter_wanted:          # the Recenter button / tray item (between two frames)
                    self.recenter_wanted = False
                    engine.recenter_now()
                if self.on_wanted is not None:
                    want, self.on_wanted = self.on_wanted, None
                    if want != engine.on:
                        engine.set_on(want)
                        self.status.emit("running")
                # (subtitles in the meeting picture show everything recognised, as the Test page does)
                demo = engine.cfg.get("virtual_camera", "off") != "off" and (
                    engine.cfg.get("virtual_camera_captions") or engine.cfg.get("vcam_hands"))
                engine.show_gestures = self.show_gestures or demo
                engine.force_hands = self.force_hands
                try:
                    engine.step()
                    samples = self.cal_samples
                    if samples is not None:
                        samples.append(engine.raw_head)
                    hook = self.frame_hook
                    if hook is not None:
                        hook(engine, tracker)
                    self._snap(engine, tracker)
                    self._virtual(engine, tracker)
                    failed = 0
                    if getattr(tracker, "camera_lost", lambda: False)():
                        self._wait_for_camera(engine, tracker)
                except Exception:
                    # one bad frame must not stop the tracker (a dying hand process once ended tracking with an
                    # EOFError); only many in a row stop it
                    failed += 1
                    if failed == 1 or failed % 100 == 0:
                        traceback.print_exc()
                    if failed >= FAILED_FRAMES:
                        raise
                    time.sleep(0.01)
        except Exception as e:                  # shown in the window; the app keeps running
            traceback.print_exc()
            self.status.emit("error: %s" % e)
        finally:
            if self.vcam is not None:           # meeting programs: a dark picture, not the last one frozen
                try:
                    self.vcam.blank()
                except OSError:
                    pass
                self.vcam.close()
                self.vcam = None
            if engine:
                engine.close()
            if tracker:
                tracker.close()
            if keys is not None:
                keys.close()                    # the on/off key is free for the next start
            for _, stream in getattr(self, "streams", []):
                stream.close()
            self.streams = []
            try:
                if int(PIDFILE.read_text()) == os.getpid():
                    PIDFILE.unlink()
            except (OSError, ValueError):
                pass
            self.engine = None
            self.snapshot = None
            if self.keep_running:               # ended by an error: stay "error", else "stopped"
                return
            self.status.emit("stopped")

    def _cams(self, engine):
        """Every extra camera for the Test page's strip: (index, role, its newest frame, face points (a face view's
        last ones) or None, status)."""
        multi = self.multi
        views = {v.stream: v for v in multi.views} if multi is not None else {}
        out = []
        for c, s in self.streams:
            v = views.get(s)
            frame, lm = engine.hand_frames.get(c["camera"]) if c["role"] == "hands" else s.latest(), None
            if v is not None and v.shown[0] is not None and v.shown[0] is frame:
                lm = v.shown[1]                 # (face points only on the picture they belong to)
            state = s.error or ("stands in" if multi is not None and multi.using is v and v is not None else
                                "learning" if v is not None and v.offset is None and multi.stand_in else "")
            out.append((c["camera"], c["role"], frame, lm, state))
        return out

    def _virtual(self, engine, tracker):
        """The camera picture to the virtual camera (meeting programs), not mirrored (meeting programs mirror your own
        view themselves): as it is (a normal webcam), or as a demo with the face mesh, hands and subtitles drawn on
        it, on the picture or on black."""
        from .. import virtualcam
        what = engine.cfg.get("virtual_camera", "off")
        frame = tracker.frame
        if what == "off" or frame is None:
            if self.vcam is not None:
                self.vcam.blank()
                self.vcam.close()
                self.vcam, self.vcam_state = None, ""
            return
        if self.vcam is None:
            now = time.monotonic()
            if now - self._vcam_look < 2.0:     # (looked for the device less than 2 s ago)
                return
            self._vcam_look = now
            device = virtualcam.find_device()
            if device is None:
                self.vcam_state = "missing"
                return
            if virtualcam.loops(device, engine.cfg.get("camera", 0)):
                self.vcam_state = "loop"        # (its own picture back in: not sent)
                return
            self.vcam = virtualcam.camera(device)
        cfg = engine.cfg
        mesh, hands, captions = cfg.get("vcam_mesh"), cfg.get("vcam_hands"), cfg.get("virtual_camera_captions")
        black = cfg.get("vcam_background") == "black"
        mask = cfg.get("vcam_mask") or ""
        if mesh or hands or captions or black or mask:  # (none: the camera picture as it is, a normal webcam)
            import cv2
            import numpy as np
            out = np.zeros_like(frame) if black else frame.copy()
            h, w = frame.shape[:2]
            lm = tracker.landmarks if mesh else None
            if lm:
                from ..facequality import regions
                xy = np.array([(p.x * w, p.y * h) for p in lm], np.int32)
                lines = np.array(regions()[1])
                lines = lines[(lines < len(xy)).all(axis=1)]
                cv2.polylines(out, xy[lines], False, (122, 194, 63), 1, cv2.LINE_AA)
            gest = engine.gest                  # the hands, when the hand recogniser runs (on this camera's picture)
            for hand in (list(gest.hands) if gest is not None and hands else []):
                if hand.get("src") is not None:
                    continue                    # (found on another camera: not on this picture)
                virtualcam.draw_hand(out, hand["points"])
            if mask:                            # a face mask for fun (masks.py)
                from .. import masks
                if self.mask_painter is None:
                    self.mask_painter = masks.MaskPainter()
                self.mask_painter.draw(out, tracker.landmarks, mask, masks.blend_of(tracker))
            snap = self.snapshot
            if captions and snap is not None:   # what is recognised now, as subtitles (as on the Test page)
                from .widgets import gesture_text
                text = gesture_text(set(snap.active) | set(snap.counts or ()), snap.counts, 10)
                virtualcam.caption(out, "" if text == "–" else text)
            frame = out
        try:
            self.vcam.write(frame)
            self.vcam_state = "sending"
        except OSError as e:                    # (the device went away: look again later)
            self.vcam_state = "error: %s" % e
            self.vcam.close()
            self.vcam = None

    def _snap(self, engine, tracker):
        g = engine.gest
        now = time.monotonic()
        hands = list(g.hands) if g is not None else []
        pad, test_pad = None, self.test_pad     # one read: the window may set it to None meanwhile
        if test_pad is not None and g is not None:
            pos, down = test_pad(hands, now, engine.dt, engine.cfg, (1000, 1000), None,
                                 engine.pointer_hand or {"Pinch"})
            pad = (pos, down, test_pad.raw)
        if g is not None and g.events:
            self.events_log = (self.events_log + [(now, n) for n in g.events])[-6:]
        counts = {**(g.counts(now) if g is not None else {}), **engine.moment_counts()}
        self.snapshot = Snapshot(frame=tracker.frame, landmarks=tracker.landmarks, hands=hands,
                                 face=dict(g.face) if g is not None else {}, blocked=dict(g.blocked) if g is not None else {},
                                 thr={n: g.threshold(n) for n in g.face if n in FACE} if g is not None else {},
                                 active=engine.gesture, events=g.events if g is not None else frozenset(),
                                 seen=frozenset(g.seen) if g is not None else frozenset(),
                                 doubles=tuple(self.events_log),    # recent (time, name): a double is 1 frame only
                                 blend={c.category_name: c.score for c in (getattr(tracker, "blendshapes", None) or ())},
                                 live=engine.live(), pad=pad, t=now, hand_frame=engine.hand_frame,
                                 hand_src=engine.hand_src, cams=self._cams(engine),
                                 counts=counts, fired=tuple(engine.fired), counting=engine.counting(counts),
                                 marker=(getattr(tracker, "corners", None), getattr(tracker, "standing_in", False),
                                         getattr(tracker, "fit", None) is not None, getattr(tracker, "seen_id", None),
                                         dict(getattr(tracker, "all_tags", None) or {}))
                                 if hasattr(tracker, "det") else None)
