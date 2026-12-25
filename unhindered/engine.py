"""The tracker engine: one camera frame at a time, head pose -> corrections -> pointer, bindings,
hand touchpad. Used by the headless loop (cli.py) and by the app (app.py, in a thread).

Per frame (step()):
1. gestures (gestures.py), when a binding or the touchpad needs them; they do not need the face
   (a hand may cover it), and are read first so a face gesture that is forming can hold the pointer;
2. hand touchpad (handpad.py): while you pinch, the hand has the pointer;
3. head pose: eye correction, mouth model (openness per head position, undo the head movement the
   mouth causes), click log, tilt correction, smoothing, relative to the centre;
4. triggers (bindings.py): Mouth_Open (hysteresis), Tilt_Left/Right, gestures, doubles; hold still
   (bindings with hold_still, and the drag release), typing pause; pointer; bindings -> actions.
"""
import collections
import dataclasses
import itertools
import math
import time

from .bindings import (COUNTED_HEAD, KEY, MARKER, MOMENTS, POINTER, SCROLL, TRACKING, VOICE_SLEEP, active, binding,
                       describe, gestures_of, held_of, key_codes, pointer_pads, pointer_triggers, protect, uses_gestures)
from .abilities import face_tracking
from .combos import is_combo
from .config import EYE_LOOK_CENTRE, smoothing
from .filters import OneEuro
from .gesturenames import FACE, HAND, LOOKS, needs_hands, repeat_of
from .i18n import tr
from .facemodel import FaceModel
from .mouthcal import ClickModel, MouthModel, TiltModel

HEAD_HOLD_S = 0.15      # a nod / shake counts as on this long (a short press)
LATE_S = 0.1            # a quick single that waited for a possible second one is on for this long
SINGLE_HOLD_S = 0.6     # a gesture also bound as a double counts alone only after this unbroken hold
VOICE_GAP_S = 1.0       # a voice command heard again this soon counts on ("Say:clack_x2"; a word + its end
                        # pause takes ~0.6-0.8 s, a clack ~0.2)
NOD_GAP_S = 3.0         # a nod / shake found again this soon counts on ("Nod_x2"): each is found after its third
                        # swing; two nods with a pause of 1-1.5 s between them were found 2-3 s apart (closer ones
                        # are one long nod to the detector)
NOD_AGAIN_S = 0.8       # a nod / shake found again sooner is the same one (a long nod was found 3x in 0.6 s)
MODIFIER_KEYS = (29, 97, 42, 54, 56, 100, 125, 126)    # ctrl, shift, alt, super (left and right)
LASTING = ("move_pointer", "scroll", "pause_pointer")
MOUSE_ACTIONS = ("left_click", "right_click", "middle_click", "keys", "gamepad", "left_tap", "right_tap", "middle_tap",
                 "press_keys", "gamepad_tap", "left_toggle", "right_toggle", "middle_toggle", "keys_toggle",
                 "gamepad_toggle", "double_click", "magnifier")     # done by MouseOutput.apply
_FIRED_N = itertools.count(1)   # numbers what fired, across tracker restarts (the window shows each once)
FIRED_KEEP = 8          # the last bindings that fired, kept for the trigger block
# scrolling (bindings "Scroll"), at scroll_speed 1. Not tuned live yet.
def stack_order(stack, held, keep=frozenset()):
    """Pointer gestures held at once, oldest first: those still held (or in keep: dipped for a moment) stay in their
    place, new ones go on top. The top one decides the touchpad."""
    return [t for t in stack if t in held or t in keep] + sorted(t for t in held if t not in stack)


MARKER_SLACK = 0.0025   # share of the picture's width: a marker moving the pointer ignores tremor within this (1.6 px
                        # at 640; the pointer moves ~4 screen px per picture px at gain 1)
TURN_GAP_S = 1.0        # a marker turned another step within this counts on ("turned 3 steps": Marker_1_Turn_Left_x3)
MARKER_PAUSE_S = 0.5    # its trigger off for up to this long: the pointer pauses and goes on from the same grab


def touchpad_of(bindings, trigger):
    """The touchpad named by the first "Move the pointer" binding of this trigger ("" = Normal)."""
    return next((n for t, n in pointer_pads(bindings) if t == trigger), "")


SCROLL_FOLLOW = 25.0    # follow: notches per camera-image height the hand moves (any speed; x scroll_speed)
SCROLL_SLACK = 0.006    # follow: the hand's play (image heights) before the page moves: tremor scrolls nothing
SCROLL_HOLD = 60.0      # hold, hand: notches per second per image height away from the start
SCROLL_HOLD_DEAD = 0.04  # hold, hand: image heights around the start that do nothing
SCROLL_HEAD = 4.0       # head: notches per second per degree up/down from the start
SCROLL_HEAD_DEAD = 1.0  # head: degrees around the start that do nothing


def parse_timing(lines):
    """Profile double_timing ["Kiss 1.50 0.90 0.25", ...] -> {gesture: (longest first half, longest pause, line)}."""
    out = {}
    for line in lines:
        try:
            g, a, b, c = str(line).split()
            out[g] = (float(a), float(b), float(c))
        except ValueError:
            pass
    return out


def repeat_timing(cfg):
    """Profile repeat_timing (JSON) -> {gesture: {"within": s, "pause": s}}; damaged or missing = {}."""
    import json
    try:
        raw = json.loads(cfg.get("repeat_timing") or "{}")
    except ValueError:
        return {}
    out = {}
    for g, t in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(t, dict):
            out[str(g)] = {k: float(v) for k, v in t.items() if k in ("within", "pause")
                           and isinstance(v, (int, float)) and v > 0}
    return out


def even_split(cal):
    """The calibration with each side getting half of your range (left/right, up/down, far reach): for Recenter,
    where the head points now is then the middle of the screen."""
    c = dict(cal)
    for lo, hi in (("left", "right"), ("down", "up"), ("reach_left", "reach_right"), ("reach_down", "reach_up")):
        if c.get(lo) is not None and c.get(hi) is not None:
            half = (c[hi] - c[lo]) / 2
            c[lo], c[hi] = -half, half
    return c


def _trackers(tracker):
    """The face trackers (tracker.Tracker) inside the wrappers (marker.MarkerTracker, faceviews.MultiTracker)."""
    seen = 0
    while tracker is not None and seen < 5:
        if "face_off" in type(tracker).__dict__ or "face_off" in vars(tracker):
            yield tracker
            return
        tracker = vars(tracker).get("inner") or vars(tracker).get("main")
        seen += 1


def later_keys(triggers):
    """Key triggers that the given triggers use only as a later step of a combination ("Key:insert space>Key:h"),
    never alone or in a first step: such a key keeps its own use (typing an h) until the step before it was done."""
    from .combos import parse
    early, later = set(), set()
    for t in triggers:
        steps = parse(held_of(t)[0]) if is_combo(held_of(t)[0]) else None
        if steps is None:
            early |= {repeat_of(g)[0] for g in gestures_of(t)}
            continue
        early |= {repeat_of(g)[0] for g, _ in steps[0]}
        for st in steps[1:]:
            later |= {repeat_of(g)[0] for g, _ in st}
    return {g for g in later - early if g.startswith(KEY)}


class Engine:
    def __init__(self, cfg, cal, tracker, mouse=None, udp=None, models=None, keys=None, trace=None,
                 log_click=None):
        """tracker: Tracker; mouse: MouseOutput or None; udp: UdpOutput or None; models: folder with
        gesture_recognizer.task; keys: Hotkey (typing detection) or None; trace: open CSV file or None;
        log_click(record, mode, cal): click log writer or None."""
        self.tracker, self.mouse, self.udp, self.models, self.keys = tracker, mouse, udp, models, keys
        self.trace, self.log_click = trace, log_click
        self.filt = {k: OneEuro(*smoothing(cfg)) for k in ("yaw", "pitch", "roll", "x", "y", "z")}
        self.on = True
        self.centre = None
        self.raw_head = None                    # (yaw, pitch, mouth, roll, eye_v) of the last frame (step)
        self.cfg = self.cal = None
        self.gest = None
        self.configure(cfg, cal)
        if cfg["mode"] == "screen" and self.cal["centre_yaw"] is not None:
            self.centre = [self.cal["centre_yaw"], self.cal["centre_pitch"], None, None, None, None]
        self.gesture, self.handpad = frozenset(), None
        self.clutch = None                      # gesture touchpad, head part: (pointer, yaw, pitch) at the start
        self.marker_grab = None                 # a marker moving the pointer: (trigger, id, pointer, marker middle)
        self.consumed = set()                   # singles ignored until let go (their double just fired)
        self.pointer_hand, self.pointer_head = set(), set()
        self.series_wait = {}                   # gesture -> its count so far, not final yet (_series)
        self.series_done = {}                   # gesture -> the count that acted and is still held
        self.combos = None                      # combos.Combos, while a combination is bound
        self.on_since = {}                      # trigger -> since when it is on (held triggers "Kiss@1.5")
        self.key_grabs = frozenset()            # key triggers ("Key:f13") taken from other programs now
        self.keys_paused = False                # True: no key triggers (the binding editor records a key)
        self.suggesting = False                 # word suggestions show (app): their pick bindings act, keys taken
        self.suggest_count = 0                  # how many (app); choosing with the head lights one: suggest_lit
        self.suggest_lit = self.suggest_anchor = None
        self.pick_in, self.pick_quick = None, set()     # word-suggestion picks on the raw gesture (as pads do)
        self.face_comp = [0.0, 0.0]             # head movement of the current face gesture (smoothed)
        self.mouth = 0.0                        # 0 = closed .. 1 = your calibrated wide open
        self.mouth_on = False                   # trigger Mouth_Open (on at mouth_open, off below mouth_close)
        self.triggers, self.frozen, self.typing = frozenset(), False, False
        self.pose = self.rel = self.raw = None
        self.clock = time.monotonic             # the frame clock (checks put a virtual one here)
        self.t_prev = self.clock()
        self.dt = 1 / 30
        self.drag_anchor, self.dragging = None, False
        self.eye_v_held = None                  # eye correction: eye_v from before the mouth opened
        self.recent_pre, self.click_rec = [], None   # click log: poses of the last frames, current opening
        self.typing_until = 0.0
        self.show_gestures = False              # app test pages: run gestures (with hands) anyway
        self.marker_triggers = None             # marker.MarkerTriggers (printed markers held up), made at first use
        self.face_off = False                   # no face tracking: the head pointer and face expressions both off
        self.force_hands = False                # the setup wizard: look for hands even with the hand feature off
        self.no_models = False                  # MediaPipe cannot run on this processor: no hand recogniser either
        self.hand_worker = True                 # hands in a separate process (handworker.py)
        self.hand_sources = []                  # "hands" cameras (camstream.py): [(index, callable -> newest frame, sides)]
        self.hand_frames = {}                   # index -> the frame its hands were looked for in (this step)
        self.hand_frame = self.hand_src = None  # the first hands camera's frame and index (None: the main camera)
        self.dwell_anchor, self.dwell_t, self.dwell_armed = None, 0.0, False
        self.dwell = 0.0                        # 0..1 how far the current dwell is (live view)
        self.scrolling = None                   # bindings "Scroll": dict(kind, start, last, t, pts) while on
        self.voice = None                       # voice.Listener while voice commands are on (the app sets it)
        self.voice_until = {}                   # "Say:<name>" -> until when it counts as on
        self.voice_series = {}                  # "Say:<name>" -> [times heard in a row, when last] (_moment_counts)
        self.head_series = {}                   # the same for Nod / Shake
        self.turn_series = {}                   # ... and for a printed marker turned a step ("Marker_1_Turn_Left")
        self.recenter_was = {}                  # Recenter bindings on last frame (acts on the rising edge)
        self.recenter_next = False              # Recenter asked: the next frame's head becomes the centre
        self.even_next = False                  # ... and the screen is split evenly around it (Recenter only)
        self.recentered_from = None             # the calibration before a Recenter split it evenly
        self.busy = False                       # calibrating / recording / a game in the app (runner sets it)
        self.voice_asleep = False               # voice commands ignored except the wake word(s)
        from .experimental import NodShake
        self.nodshake, self.nodshake_was, self.head_until = NodShake(), {}, {}
        self.nodshake_at = {}                   # Nod / Shake -> when last found (NOD_AGAIN_S)
        self.requests = collections.deque()     # ("mode" | "profile", name) for the window (bindings that switch)
        self.switch_was = {}
        self.option_was = {}                    # bindings doing what a pad cell can: on last frame (rising edge)
        self.voice_sleep_was = {}
        self.tracking_was = {}                  # tracking on/off bindings on last frame
        self.confirms = 0                       # presses of an on/off key while busy (the runner: confirm a step)
        self.pad = None                         # pads.PadState while a pad (keyboard, macro pad) is open
        self.pad_clicks = collections.deque()   # (cell, option) clicked on the pad's window, for the next frame
        self.pad_hold = None                    # the binding an option of the open pad stands for while it is held
        self.single_wait, self.single_done, self.late_until = set(), set(), {}      # _late_singles
        self.pad_bstate = {}                    # pad bindings that were on last frame (open/close on the rising edge)
        self.macros_running = []                # macros under way: dict(name, steps, i, at, depth, child, times)
        self.macro_ask = None                   # a macro's name: run (or stopped) at the next frame
        # what fired (the trigger block, ui/triggerblock.py): (number, time, binding title, what it did), newest last
        self.fired = collections.deque(maxlen=FIRED_KEEP)
        self.fired_was = {}                     # bindings on last frame (a binding fires on its rising edge)

    def configure(self, cfg, cal):
        """New settings / calibration (settings window, profile switch). The pointer uses the calibration as the
        profile wants its centre (config.effective_cal: centre_mode "range" = the middle of your range of motion);
        the mouth and tilt models use it as measured (raw_cal)."""
        from .config import effective_cal
        raw, cal = cal, effective_cal(cal, cfg)
        old = self.cfg
        if (getattr(self, "recentered_from", None) is not None and cal == self.recentered_from and old is not None
                and cfg["mode"] == old["mode"] and cfg["profile"] == old["profile"]):
            cal = self.cal                      # another setting changed: keep the Recenter (its even split)
        else:
            self.recentered_from = None
        if old is not None and (cal != self.cal or cfg["mode"] != old["mode"] or cfg["profile"] != old["profile"]):
            # desktop mode points from the calibrated centre; the others centre on the head now
            # (before: a mode switch kept the old centre)
            if cfg["mode"] == "screen" and cal["centre_yaw"] is not None:
                self.centre = [cal["centre_yaw"], cal["centre_pitch"], None, None, None, None]
            elif cfg["mode"] != old["mode"]:
                self.centre = None
        self.cfg, self.cal, self.raw_cal = cfg, cal, raw
        self.mm, self.tm, self.cm = MouthModel(raw), TiltModel(raw), ClickModel(raw)
        from .facemodel import path_for
        mp = path_for(cfg)                      # the condition's own face model, else the shared one (conditions.py)
        stamp = (str(mp), mp.stat().st_mtime if mp.exists() else None)
        if getattr(self, "face_stamp", -1) != stamp:   # new face model (learned) or another condition: load it
            self.face_stamp = stamp
            self.face_model = FaceModel(mp)     # fitted to you from a face recording (or not ready)
            if getattr(self, "gest", None) is not None:
                self.gest.close()
            self.gest = None
        for f in self.filt.values():
            f.min_cutoff, f.beta = smoothing(cfg)
        if self.mouse:
            self.mouse.configure(cfg, cal)

    def set_on(self, on):
        """Tracking on/off (End key, button). Turning on re-centres (not desktop mode with calibration). Off stops
        the macros under way."""
        self.on = on
        if not on:
            self.macros_running = []
        if self.cfg["mode"] != "screen" or self.cal["centre_yaw"] is None:
            self.recenter_next = True       # at the next frame: a voice/gesture on/off acts mid-frame (crashed like
                                            # Recenter did, tests check_every_action)
        if self.mouse:
            self.mouse.reset()
            self.mouse.release_all()

    def bindings(self):
        """Bindings of the current mode, without what a feature that is off (Features page) takes away: face
        expressions as triggers, the head moving the pointer (a "Move the pointer" binding on anything but a hand or a
        printed marker),
        and the actions / triggers of pads, visual aids and reading support (abilities.ACTIONS_OF)."""
        bs = active(self.cfg["bindings"], self.cfg["mode"])
        if self.pad_hold is not None:           # an open pad's held option has its gesture to itself
            bs = [b for b in bs if b["trigger"] != self.pad_hold["trigger"]] + [self.pad_hold]
        key = (self.cfg.get("features"), self.cfg.get("abilities"))
        if getattr(self, "_face_key", None) != key:             # (asked many times a frame: the JSON read once)
            from .abilities import enabled, off_actions
            self._face_key, self._face_on = key, enabled(self.cfg, "face")
            self._head_on = enabled(self.cfg, "head_pointer")
            self._off_acts, self._off_trigs = off_actions(self.cfg)
        if not self._face_on:
            from .bindings import uses_face
            bs = [b for b in bs if not uses_face(b["trigger"])]
        if not self._head_on:
            bs = [b for b in bs if b["action"] != POINTER or gestures_of(b["trigger"]) <= set(HAND) | set(MARKER)]
        if self._off_acts or self._off_trigs:
            bs = [b for b in bs if b["action"] not in self._off_acts
                  and not gestures_of(b["trigger"]) & self._off_trigs]
        return bs

    def step(self):
        """Read and handle one camera frame: gestures, hand touchpad, head pose, triggers, then the actions."""
        tracker = self.tracker
        self.face_off = not self.busy and not face_tracking(self.cfg)
        for t in _trackers(tracker):            # (the face tracker inside the wrappers: markers, more cameras)
            if t.face_off != self.face_off:
                t.face_off = self.face_off
        if hasattr(tracker, "look"):            # printed markers (marker.MarkerTracker): looked for while the feature
            self._marker_wants(tracker)         # is on, in every picture when something uses them
        pose = tracker.read()
        now = self.clock()
        dt, self.t_prev = max(now - self.t_prev, 1e-3), now
        self.dt, self.pose = dt, pose
        # the head as measured, before any correction (calibration in the app uses these)
        self.raw_head = (pose.yaw, pose.pitch, tracker.mouth, pose.roll, tracker.eye_v) if pose is not None else None
        self.pose_raw = dataclasses.replace(pose) if pose is not None else None   # recordings store this
        gest, touchpad = self._gestures(pose, now)
        self._hand_touchpad(touchpad, gest, now, dt)
        rel, comp, forming = self._head(pose, gest, now, dt)
        on, events = self._triggers(rel, gest, forming, now)
        self._fired(on, events, now)
        on, events = self._pad_and_switches(on, events, rel, now)
        ask, self.macro_ask = self.macro_ask, None
        if ask and self.on:                     # tried from the Macros page
            self.run_macro(ask, now)
        if self.macros_running:
            self._macro_step(now)
        if rel is not None:
            self._pointer(on, rel, forming, pose, comp, now, dt)
        if rel is None and self.clutch is not None:     # face lost: the clutch lets go
            self._clutch(set(), None)
        self._marker_pointer(on)
        self._scroll(on, rel, gest, now, dt)
        self.pad_state = self._pad_state(touchpad, gest)
        if self.mouse:
            self.mouse.apply(on if self.on else set(), events if self.on else frozenset(), now, extra=self.pad_hold)

    def _marker_wants(self, tracker):
        from .abilities import enabled
        tracker.look = enabled(self.cfg, "markers")
        tracker.used = self.show_gestures or any(g in MARKER for b in self.bindings()
                                                 for g in (repeat_of(t)[0] for t in gestures_of(b["trigger"])))
        if self.pad is not None and any(t in MARKER for t in self.pad.pad["select"]):
            tracker.used = True

    def _markers(self, now):
        """Printed markers held up: "Marker_3", "Marker_3_Left" ... (marker.MarkerTriggers)."""
        tags = getattr(self.tracker, "tags", None)
        if not getattr(self.tracker, "look", True):     # the feature switched off: nothing stays on
            self.marker_triggers = None
            return set()
        if self.marker_triggers is None:
            if tags is None:
                return set()
            from .marker import MarkerTriggers
            self.marker_triggers = MarkerTriggers()
        self.marker_triggers.step = max(float(self.cfg.get("marker_turn_step", 15.0)), 0.1)
        return self.marker_triggers.update(tags, now, getattr(self.tracker, "tag_width", 640))

    def _gestures(self, pose, now):
        """1. Gestures, when a binding of this mode or the touchpad needs them. -> (Gestures or None, touchpad on)"""
        cfg, mouse, tracker = self.cfg, self.mouse, self.tracker
        # only while they can act (output on) or a page shows them: the hand recogniser costs 40-75 ms
        # per frame on an i5-1235U laptop (measured) and made games stutter at 9-15 fps
        pad_on = bool(mouse) and self.on and cfg["touchpad"] and cfg["mode"] != "joystick"
        active = [b for b in self.bindings() if pad_on or b["action"] != POINTER]
        want = uses_gestures(active) if mouse and self.on else set()
        from .abilities import enabled
        hands_on = enabled(cfg, "hands") and not self.no_models   # the hand feature off: no hand recognition at all
        if mouse and not self.on:               # tracking off: only what can switch it on again is watched
            want = uses_gestures([b for b in self.bindings() if b["action"] in self._while_off()])
        if self.pad is not None and mouse and self.on:
            # an open pad needs its option gestures, also when nothing else does (opened by voice or a head tilt:
            # otherwise such a pad never sees a wink)
            want = want | uses_gestures([{"trigger": t} for t in self.pad.pad["select"]]
                                        + [{"trigger": t} for t in self.pad.move_triggers()])
        if not hands_on:
            want = {t for t in want if not needs_hands([t])}
        # gesture touchpad: "Move the pointer" bindings; hand triggers -> the hand, others -> head clutch
        self.pointer_hand, self.pointer_head = pointer_triggers(self.bindings()) if pad_on else (set(), set())
        self.pointer_head -= set(MARKER)       # a marker moves the pointer itself (_marker_pointer), not the head
        if not hands_on:
            self.pointer_hand = set()
        touchpad = bool(self.pointer_hand)
        if want or touchpad or self.show_gestures:
            from .gestures import Gestures
            hands = (touchpad or self.show_gestures or needs_hands(want)) and (hands_on or self.force_hands) \
                and not self.no_models
            count = cfg["hand_count"]
            # only upgrade to hands (rebuilding drops the gestures held so far, e.g. a key binding)
            if (self.gest is not None and self.gest.rec is not None and self.gest.num_hands != count
                    and self.gest.set_num_hands(count)):
                pass                            # (another hand count: the hand process switches, no new start)
            if self.gest is None or (hands and self.gest.rec is None) or (self.gest.rec is not None and self.gest.num_hands != count):
                self._drop_gestures()
                self.gest = Gestures(self.models / "gesture_recognizer.task", hands, self.face_model, count,
                                     worker=self.hand_worker)
                self.gest.t0 = self.clock()      # (its times on the engine's clock, which checks replace: made
                # later on the real clock, a virtual clock behind it would make every frame look too early)
            self.gest.thr = {g: cfg["thr_" + g] for g in FACE}     # where each expression counts (set per profile)
            self.gest.rules = cfg["face_rules"]                     # which may be on together
            self.gest.turned = cfg["face_turned"]
            self.gest.speed_gate = cfg["face_speed_gate"]
            self.gest.grab_pace = cfg["grab_pace"]
            self.gest.grab_quick = set(cfg["grab_quick"])
            self.gest.letgo = {g: cfg["letgo_" + g] for g in FACE}
            self.gest.repeat_gap = cfg["repeat_gap"]                # back within this = the same, not one more
            timing = repeat_timing(cfg)
            self.gest.repeat_pause = {g: t["pause"] for g, t in timing.items() if t.get("pause")}
            self.gest.repeat_gaps = {g: t["within"] for g, t in timing.items() if t.get("within")}
            self.gest.repeat_gaps.update({g: b["gap"] for b in self.bindings() if b.get("gap")    # (a binding's own)
                                          for g in (repeat_of(x)[0] for x in gestures_of(b["trigger"]))})
            self.gest.quick_repeat = {repeat_of(b["trigger"])[0] for b in self.bindings() if repeat_of(b["trigger"])[1] > 1}
            self.gest.zone_only = set(cfg["zone_only"])
            self.gest.double_timing = parse_timing(cfg["double_timing"])   # learned double timing (double trainer)
            if self.gest.face_model is not None:
                self.gest.face_model.use_blink = cfg["face_blink_gate"]  # both eyes closed is no wink
            # head direction from the calibrated centre, as measured (the face model's relaxed face depends on it)
            rc = self.raw_cal                   # where you look at the screen centre (as measured)
            head = ((pose.yaw - rc["centre_yaw"], pose.pitch - rc["centre_pitch"])
                    if pose is not None and rc["centre_yaw"] is not None else None)
            self.head_dir = head                 # (the Face page draws it on the safe-zone maps)
            # hands from the "hands" cameras when there are any (their newest frames), else from the main camera
            sources = [(src, latest(), sides) for src, latest, sides in self.hand_sources]
            self.hand_frames = {src: f for src, f, _ in sources if f is not None}
            self.hand_src = sources[0][0] if sources else None
            self.hand_frame = sources[0][1] if sources else None
            self.gest.hand_sources = sources
            self.gest.face_points = tracker.landmarks if pose is not None else None    # (ghost hands in the face)
            self.gesture = self.gest(tracker.frame, now, tracker.blendshapes if pose is not None else None, head)
        else:
            self._drop_gestures()
            self.gesture = frozenset()
        gest = self.gest
        return gest, touchpad

    def _hand_touchpad(self, touchpad, gest, now, dt):
        """2. The hand touchpad: a hand gesture bound to "Move the pointer" moves it with the hand."""
        cfg, mouse = self.cfg, self.mouse
        if touchpad and self.on and (self.pad is None or self.pad_hold is not None):   # an open pad overrules the
            # touchpad (unless one of its options, being held, moves the pointer)
            if self.handpad is None:
                from .handpad import HandPad
                self.handpad = HandPad()
            from . import touchpads
            from .handpad import HandPad
            # which touchpad: the most recently started hand gesture that is still shown (stack_order)
            shown = {t for t in self.pointer_hand if any(t in HandPad.names(hd) for hd in gest.hands)}
            self.hand_stack = stack_order(getattr(self, "hand_stack", []), shown)
            if self.hand_stack:
                self.tp_hand = touchpad_of(self.bindings(), self.hand_stack[-1])
            tp = touchpads.get(cfg, getattr(self, "tp_hand", ""))
            key = (getattr(self, "tp_hand", ""), tp["steady"])
            if key != getattr(self.handpad, "tp_key", None):    # another touchpad: go on from here (no jump)
                self.handpad.tp_key = key
                self.handpad._anchor = tp["mode"] == "relative"
                self.handpad.fx.min_cutoff = self.handpad.fy.min_cutoff = tp["steady"] or 1.0
            hcfg = touchpads.as_cfg(cfg, tp)
            follow = {self.hand_stack[-1]} if self.hand_stack else self.pointer_hand     # that gesture's hand
            pos, _ = self.handpad(gest.hands, now, dt, hcfg, (mouse.screen.w, mouse.screen.h), mouse.pointer_now,
                                   follow)
            if pos is not None or self.clutch is None:
                mouse.hand(pos)
        elif self.handpad is not None:
            self.handpad = None
            mouse.hand(None)

    def _head(self, pose, gest, now, dt):
        """3. The head pose with its corrections (eyes, face expressions, mouth, tilt), smoothed, relative to the
        centre. -> (relative pose or None, mouth correction applied, expressions forming that hold the pointer)"""
        cfg, cal, mouse, tracker = self.cfg, self.cal, self.mouse, self.tracker
        rel, comp, forming = None, (0.0, 0.0), set()
        if pose is not None:
            mouth = tracker.mouth
            mm = self.mm
            if cfg["eye_compensate"] and tracker.eye_v is not None:
                # opening the mouth also moves eye_v (~-0.2 with the gaze fixed, in 3 sessions):
                # while it is open, keep the value from before it opened
                opened = mm.openness(tracker.mouth, pose.yaw, pose.pitch) if mm.ready else tracker.mouth
                # ... and while a face expression is on, the value from before it started forming
                # (raised eyebrows moved eye_v by -0.57 -> -1.7 deg on top of the face model's own correction of that
                # raise: corrected twice). Not for half-formed ones: a relaxed face is "half a frown" in 24% of
                # everyday frames (looking down), an expression is on in 2.1%
                self.eye_hist = [h for h in getattr(self, "eye_hist", []) if now - h[0] <= 1.0] + [(now, tracker.eye_v)]
                expr_on = (gest.face_class - {"Mouth_Open", *LOOKS}) if gest is not None else set()
                if expr_on and not getattr(self, "eye_frozen", False):
                    t0 = min(gest._phase_t.get(n, now) for n in expr_on)
                    before = [v for t, v in self.eye_hist if t < t0]
                    if before:
                        self.eye_v_held = before[-1]
                    self.eye_frozen = True
                elif not expr_on:
                    self.eye_frozen = False
                if (opened < cfg["mouth_freeze"] and not expr_on) or self.eye_v_held is None:
                    self.eye_v_held = tracker.eye_v
                centre_v = cal["eye_look_centre"] if cal["eye_look_centre"] is not None else EYE_LOOK_CENTRE
                pose.pitch += cfg["eye_pitch_gain"] * (self.eye_v_held - centre_v)
            pre = (pose.yaw, pose.pitch)
            face_comp = cfg["face_compensate"] and self.face_model.ready and gest is not None and gest.face_model is not None
            self.face_comp_want = None
            if face_comp:
                # face gestures move the head too (measured per gesture in the face recording, e.g.
                # mouth to the left -6.7 deg yaw); undo it, eased in/out over ~0.15 s. Also the open
                # mouth: replaying a face recording, the pointer moved 41 px with the mouth open
                # this way vs 278 px with the calibration-based mouth correction
                want = self.face_model.shift_of(gest.face_class)   # several at once: their shifts add up
                self.face_comp_want = want
                k = min(1.0, dt / 0.15)
                self.face_comp = [c + (w - c) * k for c, w in zip(self.face_comp, want)]
                pose.yaw, pose.pitch = pose.yaw - self.face_comp[0], pose.pitch - self.face_comp[1]
            if mm.ready:
                # undo what the head pose does to the mouth reading, and what the mouth does to
                # the head pose (both measured per head position during calibration)
                mouth = mm.openness(tracker.mouth, pose.yaw, pose.pitch)
                if cfg["mouth_compensate"] and not face_comp:
                    dyaw, dpitch = (self.cm if self.cm.ready else mm).shift(pose.yaw, pose.pitch)
                    amount = min(mouth, 1.0)
                    pose.yaw, pose.pitch = pose.yaw - amount * dyaw, pose.pitch - amount * dpitch
                    comp = (amount * dyaw, amount * dpitch)
            if cfg["click_log"] and mouse and self.on and mm.ready and self.log_click:
                self._click_log(mouth, pre, now)
            if self.tm.ready and cfg["tilt_compensate"]:
                dyaw, dpitch = self.tm.shift(pose.roll)
                pose.yaw, pose.pitch = pose.yaw - dyaw, pose.pitch - dpitch
            self.raw = (pose.yaw, pose.pitch)
            if not cfg["smoothing_off"]:
                for k, f in self.filt.items():
                    setattr(pose, k, f(getattr(pose, k), dt))
            vals = [getattr(pose, k) for k in self.filt]
            if self.recenter_next:              # Recenter (button, voice, gesture): this frame's head is the centre
                self.recenter_next = False
                self.centre = None
                if self.even_next:
                    # ... of the SCREEN: your range is split evenly around it (otherwise recentering
                    # moved the head's centre but not the screen's: with a 26/3.4 deg calibration the head then
                    # pointed at the right edge, not the middle)
                    self.even_next = False
                    if self.recentered_from is None:
                        self.recentered_from = self.cal
                    self.cal = even_split(self.cal)
                    if mouse:
                        mouse.configure(cfg, self.cal)
                    cal = self.cal
                if mouse:
                    mouse.reset()
            if self.centre is None:
                self.centre = list(vals)
            self.centre = [v if c is None else c for c, v in zip(self.centre, vals)]
            rel = type(pose)(*(v - c for v, c in zip(vals, self.centre)))
            self.mouth = mouth
            if not self.mouth_on and mouth >= cfg["mouth_open"]:
                self.mouth_on = True
            elif self.mouth_on and mouth <= cfg["mouth_close"]:
                self.mouth_on = False
            if mouth >= cfg["mouth_freeze"]:
                forming.add("Mouth_Open")
        else:
            self.click_rec, self.recent_pre = None, []   # face lost: forget a half-seen click
            self.mouth_on = False
            if mouse:
                mouse.reset()                   # face lost: hold still, re-anchor later
        self.rel = rel
        return rel, comp, forming

    def _triggers(self, rel, gest, forming, now):
        """4. Which triggers are on this frame (gestures, mouth, tilt, nod/shake, voice, combinations, dwell) and which
        one-shot events happened. -> (on, events); also kept in self.triggers"""
        cfg, mouse = self.cfg, self.mouse
        held, repeats = self._series(gest, now)
        on = set(self.gesture) | held
        if self.mouth_on:
            on.add("Mouth_Open")
        if rel is not None and abs(rel.roll) > cfg["roll_deadzone"]:
            on.add("Tilt_Right" if rel.roll > 0 else "Tilt_Left")
        # nod (yes) / shake (no): 3 swings of 4 deg within 1.5 s on one axis (try-out:
        # all cued ones found, by themselves 0 outside games); on for a short
        # press like a voice command
        raw = self.pose_raw
        nod, shake = self.nodshake(raw.yaw if raw is not None else None, raw.pitch if raw is not None else None, now)
        found = []
        for name, v in (("Nod", nod), ("Shake", shake)):
            if v >= 1 and not self.nodshake_was.get(name) and now - self.nodshake_at.get(name, -1e9) >= NOD_AGAIN_S:
                found.append(name)
                self.nodshake_at[name] = now
            self.nodshake_was[name] = v >= 1
        for name in self._moment_counts(found, now, NOD_GAP_S, self.head_series):    # (also counted: "Nod_x2")
            self.head_until[name] = now + HEAD_HOLD_S
        self.head_until = {n: t_ for n, t_ in self.head_until.items() if t_ > now}
        on |= set(self.head_until)
        on |= self._keys_on()                   # keys and switches ("Key:f13"): on while held
        shown = self._markers(now)              # printed markers held up
        steps = {n for n in shown if n in MOMENTS}      # ... turned a step (a dial): moments, counted like a nod
        on |= (shown - steps) | set(self._moment_counts(sorted(steps), now, TURN_GAP_S, self.turn_series))
        if gest is not None:                    # counted in a row like the gestures (from the next frame); a nod /
            gest.extra_seen = ({n for n in COUNTED_HEAD if n in on and n not in ("Nod", "Shake")}   # shake: above
                               | {n for n in on if n.startswith(KEY) or n in MARKER and n not in MOMENTS})
        if gest is not None:
            forming |= {b["trigger"] for b in self.bindings() if b["hold_still"]
                        and repeat_of(b["trigger"])[0] in FACE and gest.forming([b["trigger"]])}
        events = repeats
        voice = self.voice                      # one read: the window may switch it off meanwhile
        if voice is not None:                   # voice commands heard since the last frame (voice.py)
            from .voice import HOLD_S
            for name in self._moment_counts(voice.events(), now, VOICE_GAP_S, self.voice_series):
                self.voice_until[name] = now + HOLD_S
            held = voice.held() if hasattr(voice, "held") else None
            if held:                            # a held sound (hum ...): on for as long as it goes on
                self.voice_until[held] = now + HOLD_S
        self.voice_until = {n: t for n, t in self.voice_until.items() if t > now}
        voice_on = set(self.voice_until)
        # voice asleep (a "stop listening" binding): only what wakes it counts, e.g. in a video call
        self._voice_sleep(set(on) | voice_on, events)
        if self.voice_asleep:
            wake = {b["trigger"] for b in self.bindings() if b["action"] in ("voice_wake", "voice_toggle")}
            voice_on &= wake
        on = self._single_or_double(on, events, gest, now)
        late = self._late_singles(on, events, gest, now)
        bound = {b["trigger"] for b in self.bindings()}
        combos = {held_of(t)[0] for t in bound}
        combos = {t for t in combos if is_combo(t)}
        if combos:                              # combinations: steps ("then") of gestures together ("and"), combos.py
            from .handpad import HandPad
            if self.combos is None:
                from .combos import Combos
                self.combos = Combos()
            hands = [HandPad.names(hd) for hd in gest.hands] if gest is not None else []
            raw = (gest.held_doubles | gest.events) if gest is not None else frozenset()   # counts as counted
            # (a count of moments under way, e.g. the first of two nods: still coming, not given up)
            counting = set(self.head_series) | set(self.voice_series)
            c_on, taken = self.combos(combos, on | voice_on, hands, now, raw,
                                      (gest.dseen if gest is not None else frozenset()) | counting)
            on, voice_on = (on - taken) | c_on, voice_on - taken
            if taken:                           # (their counts too: "Frown_x2" while a combination counts frowns)
                events -= {e for e in events if e in taken or repeat_of(e)[0] in taken}
                late -= taken
                self.series_wait = {n: k for n, k in self.series_wait.items() if n not in taken}
        on |= late
        if "Pinch" in self.pointer_hand:        # an OK continues a pinch on the touchpad: it is in use
            bound.add("OK")
        on = protect(on, bound)                 # overlapping shapes: the specific one acts
        on |= voice_on                          # a heard command is "on" for a moment (a short press)
        on |= self._held(on, bound, now)        # "Kiss@1.5": held that long
        if self.handpad is not None and self.handpad.active:   # a hand steers: its finger count means nothing
            on = {t for t in on if not t.removeprefix("Left_").removeprefix("Right_").startswith("Fingers_")}
        if mouse and self.on and any(b["trigger"] == "Dwell" for b in self.bindings()) and self._dwell(now):
            events.add("Dwell")
        self.triggers = frozenset(on | set(events))
        return on, events

    def _moment_counts(self, heard, now, gap, series):
        """Moments (voice commands, nods / shakes: found once, not held) counted in a row ("Say:clack_x2": clack
        twice). Found again within gap counts on; when the series ends its count acts, if exactly that count is bound
        (otherwise nothing does). Without a bound count it acts as soon as it is found. A printed marker turned as a
        dial goes round instead: "3 steps" bound acts at every 3rd step, however far it is turned.
        series: this kind's {name: (count, when last)}. -> triggers to switch on."""
        counts = {}                             # name -> the counts bound for it
        for b in self.bindings():
            for g in gestures_of(b["trigger"]):
                base, k = repeat_of(g)
                counts.setdefault(base, set()).add(k)
        name_of = lambda base, k: base if k == 1 else "%s_x%d" % (base, k)     # noqa: E731
        out = []
        for base in heard:
            want = counts.get(base, {1})
            if max(want) == 1:                  # (only the plain command: no waiting)
                out.append(base)
                continue
            n, last = series.get(base, (0, -1e9))
            n = n + 1 if now - last <= gap else 1
            if n >= max(want) and base.startswith("Marker_"):
                out.append(name_of(base, max(want)))
                series.pop(base, None)
            else:
                series[base] = (n, now)
        for base, (n, last) in list(series.items()):
            if now - last > gap:                # the series ended
                del series[base]
                if n in counts.get(base, ()):
                    out.append(name_of(base, n))
        return out

    def moment_counts(self):
        """Moments counting in a row now (a voice command heard twice, a nod): {name: count} for the live views."""
        return {base: n for series in (self.voice_series, self.head_series, getattr(self, "turn_series", {}))
                for base, (n, _) in series.items()
                if n >= 1}

    def _keys_on(self):
        """Key triggers that are on: all their keys down. The bound keys are taken from other programs (a pedal must
        not also type); while tracking is off only the keys of bindings that switch it on again."""
        keys = self.keys
        if keys is None or not hasattr(keys, "keys_down"):
            return set()
        bs = self.bindings() if self.on else [b for b in self.bindings() if b["action"] in self._while_off()]
        if self.pad is not None:                # (a key or switch as an open pad's option gesture)
            bs = bs + [{"trigger": t, "action": ""} for t in self.pad.pad["select"]] + [
                {"trigger": t, "action": ""} for t in self.pad.move_triggers()]     # (and the keys that move in it)
        if not self.suggesting:                 # (a key that picks a suggestion keeps its own use at other times)
            bs = [b for b in bs if b["action"] != "pick_suggestion"]
        want = {} if self.keys_paused else {
            g: key_codes(g) for b in bs for g in (repeat_of(x)[0] for x in gestures_of(b["trigger"])) if key_codes(g)}
        late = later_keys([b["trigger"] for b in bs]) & set(want)
        if late:                                # a key only ever a later step ("Insert+Space, then H"): taken only
            waited = self.combos.expected() if self.combos is not None else set()   # while that step is awaited
            want = {g: c for g, c in want.items() if g not in late or g in waited}
        grabs = frozenset(want)
        if grabs != self.key_grabs:
            self.key_grabs = grabs
            keys.set_triggers([want[t] for t in sorted(grabs)])
        readers = getattr(keys, "switches", None)
        if isinstance(readers, list):           # switch devices: the keys bindings use stay, the rest go on
            keep = None if self.keys_paused else {c for codes in want.values() for c in codes}
            for sw in readers:
                sw.keep = keep
        if not want:
            return set()
        down = keys.keys_down({c for codes in want.values() for c in codes} | set(MODIFIER_KEYS))
        mouse = self.mouse
        out = set()
        for t, codes in want.items():
            if not set(codes) <= down:
                continue
            if mouse is not None and hasattr(mouse, "sent_recently") and mouse.sent_recently(codes):
                continue                        # (our own key presses: a macro's ctrl+end is not the End binding)
            if (down & set(MODIFIER_KEYS)) - set(codes):
                continue                        # (End is not Ctrl+End: another modifier is held)
            out.add(t)
        return out

    def _while_off(self):
        """Actions whose bindings act while tracking is off: switching it on again, waking voice, and picking a word
        suggestion while suggestions show (typing with tracking off)."""
        return TRACKING + VOICE_SLEEP + ("word_suggestions",) + (("pick_suggestion",) if self.suggesting else ())

    def _held(self, on, bound, now):
        """Triggers with a hold time ("Kiss@1.5") that are on: their gesture on without a break for that long."""
        held = [held_of(t) + (t,) for t in bound if held_of(t)[1]]
        if not held:
            self.on_since = {}
            return set()
        for t in list(self.on_since):
            if t not in on:
                del self.on_since[t]
        out = set()
        for base, seconds, t in held:
            if base in on and now - self.on_since.setdefault(base, now) >= seconds:
                out.add(t)
        return out

    def _pad_and_switches(self, on, events, rel, now):
        """5. Tracking on/off, recenter, mode/profile switches and pads. An open pad owns its option gestures and
        overrules every other binding. -> (on, events) left for the other actions"""
        mouse = self.mouse
        # an open pad owns its option gestures (and their doubles): they do not also switch tracking, recenter or
        # slow the pointer (e.g. a Kiss that is both option 4 and tracking on/off types, tracking stays on)
        own_on, own_ev = on, events
        if self.pad is not None:
            sel = set(self.pad.pad["select"]) | {repeat_of(t)[0] for t in self.pad.move_triggers()}
            own_on = {t for t in on if repeat_of(t)[0] not in sel}
            own_ev = {t for t in events if repeat_of(t)[0] not in sel}
        if mouse:
            self._tracking(own_on, own_ev)
        self.pick_quick = self._quick_picks()
        self.bindings()                         # (the features' answer up to date)
        if self.pad is not None and "pad" in self._off_acts:
            self.pad = None                     # pads switched off (Features page): an open one closes
        if mouse and self.on:
            self._recenter(own_on, own_ev)
            self._switches(own_on, own_ev)
            self._options(own_on, own_ev, now)
            self._pad_toggles(on, events, now)
        elif self.pad is not None:
            self.pad = None                     # tracking off: the pad closes
        if mouse and not self.on:               # (while tracking is off: word suggestions on/off, and picking one)
            self._switches(own_on, own_ev, only=("word_suggestions",) + (("pick_suggestion",) if self.suggesting
                                                                          else ()))
        self._suggest_head(rel)
        if self.pad is not None:
            # an open pad overrules all other bindings and mouse features: the head picks a cell, gestures pick
            # options; no other binding acts, the pointer holds
            self._pad_step(rel, now, events, on)
            on, events = set(), set()
        self._pad_holding(on)
        return on, events

    def _quick_picks(self):
        """While word suggestions show, a "Pick a word suggestion" binding on a plain gesture acts as soon as the
        gesture is seen in pads.ON_FRAMES frames in a row (as a pad's options do), not after the usual confirmation
        (~0.25 s unbroken): picking felt slow. Counted gestures, voice, keys and combinations keep their own way, and
        so does a gesture that is also bound to a count (it waits to see whether more follow)."""
        from .bindings import single
        g = self.gest
        if not self.suggesting or g is None:
            self.pick_in = None
            return set()
        counted = {repeat_of(x)[0] for b in self.bindings() for x in gestures_of(b["trigger"])
                   if repeat_of(x)[1] > 1}      # (a gesture also bound to a count, e.g. raised 10 times: the quick
        plain = {b["trigger"] for b in self.bindings() if b["action"] == "pick_suggestion"   # pick would fire on its
                 and single(b["trigger"]) and repeat_of(b["trigger"])[1] == 1              # first one; it waits
                 and not b["trigger"].startswith("Say:") and key_codes(b["trigger"]) is None   # as usual)
                 and b["trigger"] not in counted}
        if not plain:
            return set()
        if self.pick_in is None:
            from .pads import Debounce
            self.pick_in = Debounce()
        return self.pick_in(set(g.seen)) & plain

    def choosing(self):
        """Word suggestions are chosen with the head now (the pointer holds still meanwhile)."""
        return (self.on and self.suggesting and self.suggest_count > 0 and self.pad is None
                and bool(self.cfg.get("suggest_head")))

    def _suggest_head(self, rel):
        """Choose a word suggestion with the head: turning right lights the next one, left the one before, one per
        suggest_head_deg degrees from where the head was when they appeared; turning on past an end moves that end
        along (back the other way starts moving the light at once). Picked by a binding (keys "lit")."""
        if not self.choosing() or rel is None:
            self.suggest_lit = self.suggest_anchor = None
            return
        step = max(float(self.cfg.get("suggest_head_deg", 4.0)), 0.1)
        n = self.suggest_count
        if self.suggest_anchor is None:
            self.suggest_anchor = rel.yaw
        off = (rel.yaw - self.suggest_anchor) / step
        if off < -0.5:                          # (past the first: the first stays lit, the edge follows the head)
            self.suggest_anchor = rel.yaw - 0.5 * step
        elif off > n - 0.5:
            self.suggest_anchor = rel.yaw - (n - 0.5) * step
        off = (rel.yaw - self.suggest_anchor) / step
        self.suggest_lit = max(0, min(n - 1, int(round(off))))

    def _pointer(self, on, rel, forming, pose, comp, now, dt):
        """6. Hold still / drag / typing pause, the head clutch, then the pointer (or OpenTrack) from the head."""
        cfg, cal, mouse, tracker = self.cfg, self.cal, self.mouse, self.tracker
        frozen = bool(mouse) and mouse.holds_still(on, forming)
        # typing: only whether some key is down is used (modifiers, the on/off key and the keys
        # our bindings hold don't count); nothing about the keys is kept
        if mouse and self.keys and cfg["type_pause_" + cfg["mode"]] and self.keys.typing(tuple(mouse.held_keys())):
            self.typing_until = now + cfg["type_pause_time"]
        self.typing = now < self.typing_until
        # dragging: while holding still, a deliberate head movement beyond drag_release degrees
        # ends the hold-still until the trigger lets go
        if frozen:
            if self.drag_anchor is None:
                self.drag_anchor = (rel.yaw, rel.pitch)
            elif self.dragging or abs(rel.yaw - self.drag_anchor[0]) + abs(rel.pitch - self.drag_anchor[1]) > cfg["drag_release"] > 0:
                self.dragging, frozen = True, False
                mouse.unfreeze()
        else:
            self.drag_anchor, self.dragging = None, False
        self.frozen = frozen = frozen or self.typing or self.pad is not None or self.choosing()
        self._clutch(on, rel)
        if self.on and mouse:
            # mouse-like mode: where the head points on the screen, to keep the pointer near it
            aim = None
            if cal["centre_yaw"] is not None:
                aim = (pose.yaw - cal["centre_yaw"], pose.pitch - cal["centre_pitch"])
            mouse(rel.yaw, rel.pitch, dt, now, frozen, aim)
        if self.on and self.udp:
            self.udp(rel)
        if self.trace:
            da = self.drag_anchor
            dd = (abs(rel.yaw - da[0]) + abs(rel.pitch - da[1])) if da else 0.0
            ptr = mouse.pointer if mouse and mouse.pointer else ("", "")
            self.trace.write(",".join(str(round(float(v), 3)) if v != "" else "" for v in (
                now, self.pose_raw.yaw, self.pose_raw.pitch, tracker.mouth, self.mouth, *comp, rel.yaw, rel.pitch,
                frozen, self.dragging, dd, *ptr, tracker.eye_v if tracker.eye_v is not None else "")) + "\n")

    def _voice_sleep(self, on, events):
        """Bindings "Voice: stop / start listening / on-off": on the rising edge, also while tracking is off."""
        state = {}
        for b in self.bindings():
            if b["action"] not in VOICE_SLEEP:
                continue
            key = (b["trigger"], b["action"])
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.voice_sleep_was.get(key):
                self.voice_asleep = {"voice_sleep": True, "voice_wake": False}.get(b["action"], not self.voice_asleep)
            state[key] = act
        self.voice_sleep_was = state

    def _tracking(self, on, events):
        """Bindings "Tracking on/off / on / off": on the rising edge, also while tracking is off (e.g. say "start")."""
        state = {}
        for b in self.bindings():
            if b["action"] not in TRACKING:
                continue
            key = (b["trigger"], b["action"])
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.tracking_was.get(key) and self.busy:
                if key_codes(b["trigger"]):     # (calibrating, a recording or a game: the on/off key confirms a step)
                    self.confirms += 1
            elif act and not self.tracking_was.get(key) and not self.busy:
                # (busy: calibrating, recording or a game keeps tracking output off; before, saying "start" there
                # turned the pointer on mid-calibration)
                want = {"tracking_on": True, "tracking_off": False}.get(b["action"], not self.on)
                if want != self.on:
                    self.set_on(want)
            state[key] = act
        self.tracking_was = state

    def _recenter(self, on, events):
        """Bindings "Recenter": on the rising edge, where the head points now becomes the centre (games mode: the
        dead zone is around it; desktop: the screen middle; until calibration, a profile change or the next
        Recenter). Also the way to call it by voice later (backlog: speech)."""
        state = {}
        for b in self.bindings():
            if b["action"] != "recenter":
                continue
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.recenter_was.get(b["trigger"]):
                self.recenter_now()
            state[b["trigger"]] = act
        self.recenter_was = state

    REQUESTS = {"set_mode": "mode", "set_profile": "profile", "read_aloud": "read", "stop_reading": "read_stop",
                "spell_selection": "spell", "dictate": "dictate", "colour_filter": "colour",
                "read_screen": "screen_read", "copy_screen": "screen_copy", "reading_ruler": "ruler",
                "eye_loupe": "loupe", "hover_read": "hover", "face_check": "face_check",
                "read_from_cursor": "read_cursor", "read_unit": "read_unit", "explore": "explore", "pick_suggestion": "pick", "word_suggestions": "suggest",
                "screen_reader": "reader"}

    def _options(self, on, events, now):
        """Bindings that do what a pad cell can (bindings.OPTION_ACTIONS: type text, say a phrase, start a program,
        run a command) and "Run a macro": on the rising edge, through do_once (the same code as a pad cell's)."""
        from .bindings import OPTION_ACTIONS
        state = {}
        for b in self.bindings():
            if (b["action"] not in OPTION_ACTIONS and b["action"] != "macro") or not b["keys"]:
                continue
            key = (b["trigger"], b["action"], b["keys"])
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.option_was.get(key) and self.mouse is not None:
                self.do_once(b["action"], b["keys"], now)
            state[key] = act
        self.option_was = state

    def do_once(self, action, keys, now, depth=0):
        """Any binding action done once, for a moment (a pad cell, a macro step, a binding's rising edge): what a
        binding does when its trigger comes on. Held actions are pressed once instead (actions.AS_PRESS: a click,
        the keys, a controller button), toggles toggle. Actions that need a lasting trigger (moving the pointer,
        scrolling, holding still) do nothing here. -> the macro started (for "macro"), else None."""
        from .actions import AS_PRESS, NOT_ONCE
        from .bindings import OPTION_ACTIONS
        action = AS_PRESS.get(action, action)
        keys = keys or ""
        if action in NOT_ONCE:
            return None
        if action in OPTION_ACTIONS:
            from .pads import action as pad_action
            a = pad_action(OPTION_ACTIONS[action] + keys.strip())
            if a is not None and self.mouse is not None:
                self._pad_actions([a], now)
        elif action in getattr(self, "_off_acts", ()):
            return None                         # (its feature is off: a pad cell or macro step does nothing either)
        elif action == "macro":
            return self.run_macro(keys, now, depth)
        elif action == "pad":
            name = keys.strip() or "Keyboard"
            if self.pad is not None and self.pad.pad["name"] == name:
                self.pad = None
            else:
                self._open_pad(name, now)
        elif action == "recenter":
            self.recenter_now()
        elif action in TRACKING:
            if not self.busy:
                want = {"tracking_on": True, "tracking_off": False}.get(action, not self.on)
                if want != self.on:
                    self.set_on(want)
        elif action in VOICE_SLEEP:
            self.voice_asleep = {"voice_sleep": True, "voice_wake": False}.get(action, not self.voice_asleep)
        elif action in self.REQUESTS:
            kind = self.REQUESTS[action]
            if kind not in ("mode", "profile") or keys:
                self.requests.append((kind, keys))
        elif self.mouse is not None:
            self.mouse.do(action, keys, now)    # presses, toggles, double click, magnifier
        return None

    def run_macro(self, name, now, depth=0):
        """Start a macro (macros.py). Started by a binding or a pad cell while it runs: stopped instead. From another
        macro (depth > 0): run in turn, the calling one waits for it. -> its run, or None."""
        from .macros import MAX_DEPTH, load
        mine = [m for m in self.macros_running if m["name"] == name]
        if mine and depth == 0:
            gone = []
            for m in mine:                      # (with the macro each of them is waiting for)
                while m is not None:
                    gone.append(id(m))
                    m = m["child"]
            self.macros_running = [m for m in self.macros_running if id(m) not in gone]
            return None
        m = load().get(name)
        if m is None or depth >= MAX_DEPTH or not m["steps"]:
            return None
        run = dict(name=name, steps=m["steps"], i=0, at=now, depth=depth, child=None,
                   times=m.get("times", 1) if depth == 0 else max(m.get("times", 1), 1))
        self.macros_running.append(run)
        return run

    def _macro_step(self, now):
        """The macros under way, each frame: their next steps whose time has come. A step waits until the keys typed
        before it have gone out and a macro it started is done."""
        from .macros import ROUND_S
        mouse = self.mouse
        for m in list(self.macros_running):
            while m in self.macros_running and m["i"] < len(m["steps"]) and now >= m["at"]:
                if m["child"] is not None and m["child"] in self.macros_running:
                    break
                if mouse is not None and (mouse.typeq or mouse.typing_at):
                    break
                s = m["steps"][m["i"]]
                m["i"] += 1
                if "wait" in s:
                    m["at"] = now + s["wait"]
                else:
                    m["child"] = self.do_once(s["action"], s.get("keys", ""), now, m["depth"] + 1)
            if m in self.macros_running and m["i"] >= len(m["steps"]) and not (
                    m["child"] is not None and m["child"] in self.macros_running):
                if m["times"] == 1:
                    self.macros_running.remove(m)
                else:                           # another round (0: until it is stopped)
                    m.update(i=0, child=None, at=max(m["at"], now) + ROUND_S, times=max(m["times"] - 1, 0))

    def _fired(self, on, events, now):
        """Bindings that came on this frame (the trigger block shows them): those that act now (tracking on; while it
        is off only the ones that work then), with what they do."""
        from .actions import short as describe_action
        from .bindings import title
        allowed = None if self.on else set(self._while_off())
        sel = (set(self.pad.pad["select"]) | {repeat_of(t)[0] for t in self.pad.move_triggers()}
               if self.pad is not None else set())
        state = {}
        for b in self.bindings():
            if allowed is not None and b["action"] not in allowed:
                continue
            if self.pad is not None and (b["action"] in LASTING or b["action"] in MOUSE_ACTIONS
                                         or {repeat_of(g)[0] for g in gestures_of(b["trigger"])} & sel):
                continue                        # (an open pad owns its gestures; other bindings' mouse parts wait)
            key = (b["trigger"], b["action"], b["keys"])
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.fired_was.get(key) and not state.get(key):
                self.fired.append((next(_FIRED_N), now, title(b), describe_action(b["action"], b["keys"])))
            state[key] = state.get(key, False) or act
        self.fired_was = state

    def counting(self, counts):
        """Counts under way towards a bound count, for the trigger block: [(gesture, now, bound count)]: the gesture
        done 2 times while "3 times" is bound -> ("Kiss", 2, 3). counts: {gesture: times so far} (gestures.counts and
        the voice / nod counts)."""
        want = {}
        for b in self.bindings():
            for g in gestures_of(b["trigger"]):
                base, k = repeat_of(g)
                if k > 1:
                    want.setdefault(base, set()).add(k)
        out = []
        for g, n in (counts or {}).items():
            base, k = repeat_of(g)
            n = max(int(n or 0), k if k > 1 else 0)
            ahead = sorted(x for x in want.get(base, ()) if x > n)
            if n >= 1 and ahead:
                out.append((base, n, ahead[-1]))
        return out

    def _switches(self, on, events, only=None):
        """Bindings the window carries out (it owns the settings, the clipboard and the speech): switch mode / profile
        (keys = which), read aloud / stop. On the rising edge a request; app.py applies it between frames. only: just
        that action (tracking off)."""
        state = {}
        for b in self.bindings():
            if only is not None and b["action"] not in ((only,) if isinstance(only, str) else only):
                continue
            kind = self.REQUESTS.get(b["action"])
            if kind is None or (kind in ("mode", "profile") and not b["keys"]):
                continue
            key = (b["trigger"], b["action"], b["keys"])
            act = b["trigger"] in on or b["trigger"] in events or (kind == "pick" and b["trigger"] in self.pick_quick)
            if act and not self.switch_was.get(key):
                self.requests.append((kind, b["keys"]))
            state[key] = act
        self.switch_was = state

    def recenter_now(self):
        """The head as it is now = the centre, from the next frame on. Only marked here: setting the centre to None
        in the middle of a frame (a voice command or gesture is handled after the head pose) crashed the live view
        of that frame (a voice/gesture recenter crashed the app; the button worked: it acts between frames)."""
        self.recenter_next = True
        self.even_next = True                   # and the screen is split evenly around it

    def _pad_toggles(self, on, events, now):
        """Bindings "Open/close a pad" (keys = the pad's name; empty = Keyboard): on the rising edge the pad opens,
        or closes if it is the open one; another pad's binding switches to it."""
        state = {}
        for b in self.bindings():
            if b["action"] != "pad":
                continue
            key = (b["trigger"], b["keys"])
            act = b["trigger"] in on or b["trigger"] in events
            if act and not self.pad_bstate.get(key) and not state.get(key):
                name = b["keys"].strip() or "Keyboard"
                if self.pad is not None and self.pad.pad["name"] == name:
                    for a in self.pad.undo(events, now):   # quick pace: the double's first half typed: erase it
                        self.mouse.type_keys(a[1])
                    self.pad = None
                else:
                    self._open_pad(name, now)
            state[key] = state.get(key, False) or act
        self.pad_bstate = state

    def _open_pad(self, name, now):
        from .pads import Debounce, PadState, find, load
        pad = find(load(), name)
        if pad and self.pad is not None and self.pad.pad.get("full") and not pad.get("full"):
            pad = dict(pad, full=True)          # (from a full-screen pad to another: it stays full screen)
        # gestures already on (e.g. the eyebrows that opened it) are no option press until let go
        seen = set(self.gest.seen) if self.gest is not None else set()
        self.pad = PadState(pad, now, set(self.gesture) | seen) if pad else None
        self.pad_in = Debounce(self.pad.pace["on"], self.pad.pace["off"]) if pad else None
        self.pad_xy = None                      # the smoothed head position on the pad (pad setting "steady")

    def _pad_holding(self, on):
        """An option of the open pad that holds something (a mouse button, keys), repeats its press, or lasts (moving
        the pointer, scrolling) works like a binding on its gesture for as long as that is held: added to the
        bindings (self.pad_hold), its gesture to what is on."""
        h = self.pad.holding if self.pad is not None else None
        if h is None:
            self.pad_hold = None
            return
        gesture, action, keys, repeat = h
        self.pad_hold = binding(gesture, action, keys, repeat=repeat)
        if any(b is self.pad_hold for b in self.bindings()):    # (not when its feature is switched off)
            on.add(gesture)

    def _pad_step(self, rel, now, events, triggers=()):
        """The open pad: head -> cell (through the calibration, like desktop mode), gestures -> options."""
        cfg, cal = self.cfg, self.cal
        fx = fy = None
        if rel is not None:
            yaw = rel.yaw * (-1 if cfg["invert_x"] else 1)
            pitch = rel.pitch * (-1 if cfg["invert_y"] else 1)
            pad = self.pad.pad
            rng = pad.get("range", 1.0)         # x your calibrated range = the whole pad (bigger: more movement)
            fx = yaw / (cal["right"] if yaw > 0 else -cal["left"]) / rng
            fy = pitch / (cal["up"] if pitch > 0 else -cal["down"]) / rng
            tau = pad.get("steady", 0.0)        # steadier: smoothed over about this many seconds
            if tau > 0 and self.pad_xy is not None:
                k = min(1.0, self.dt / tau)
                fx, fy = self.pad_xy[0] + k * (fx - self.pad_xy[0]), self.pad_xy[1] + k * (fy - self.pad_xy[1])
            self.pad_xy = (fx, fy)
            fx, fy = min(max(fx, -1.0), 1.0), min(max(fy, -1.0), 1.0)
        doubled = {repeat_of(b["trigger"])[0] for b in self.bindings() if repeat_of(b["trigger"])[1] > 1}
        g = self.gest
        seen = set(g.seen) if g is not None else set(self.gesture)
        if g is not None and not self.pad.pace["wait_double"]:
            # quick pace: a face expression is let go at its threshold itself (no let-go margin: with it,
            # typing felt stuck in the previous letter while the eye was already opening)
            from .gesturenames import apply_rules
            over = {n for n in FACE if g.face.get(n, 0.0) >= g.threshold(n)}
            seen = (seen - set(FACE)) | apply_rules(over, g.face, g.rules)[0]
        # option gestures that are not face or hand shapes (open mouth, a tilt, a voice command, a key, a marker)
        seen |= {t for t in triggers if t in self.pad.pad["select"] and t not in FACE and t not in HAND}
        on = self.pad_in(seen)
        while self.pad_clicks:                  # options clicked with a mouse on the pad's window
            cell, k = self.pad_clicks.popleft()
            if self._pad_actions(self.pad._do((cell, k), 0, now), now):
                return
        # (a second one under way: no option press, whatever its final count turns out to be)
        counting = {e for e in g.events if repeat_of(e)[0] in doubled} if g is not None else set()
        moving = self.pad.move_triggers()       # (the moves between cells: any trigger, counted ones as events)
        moves = {t for t in moving if t in triggers or t in events or t in self.gesture
                 or (g is not None and t in g.seen)}
        self._pad_actions(self.pad.feed(now, fx, fy, on, set(events) | counting, doubled, moves=moves), now)

    def pad_click(self, cell, k):
        """An option of the open pad clicked with a mouse (any thread): done at the next frame like a gesture's."""
        self.pad_clicks.append((cell, k))

    def _pad_actions(self, actions, now):
        """Carry out what the pad gives back. -> True when the pad closed or was replaced."""
        for a in actions:
            if a[0] == "type":
                self.mouse.type_keys(a[1])
            elif a[0] == "say":                 # a finished word or a say: phrase, said by the window's read aloud
                self.requests.append(("say", a[1] if len(a) < 3 else (a[1], a[2])))    # (with the pad's language)
            elif a[0] == "close":
                self.pad = None
                return True
            elif a[0] == "pad":
                self._open_pad(a[1], now)
                return True
            elif a[0] == "do":                  # any other binding action (actions.py)
                before = self.pad
                self.do_once(a[1], a[2], now)       # (a held one here: clicked or scanned, so pressed once)
                if self.pad is not before:      # (it opened another pad, closed this one, or switched tracking off)
                    return True
            elif a[0] in ("app", "run"):        # start a program (outside our network lock: launch.py)
                from . import launch
                err = launch.start_app(a[1]) if a[0] == "app" else launch.run(a[1])
                if err:
                    print("unhindered: pad: could not start %s: %s" % (a[1], err))
        return False

    def _series(self, gest, now):
        """Gestures repeated in a row ("Kiss_x2", "Kiss_x3" ..) -> (repeats held now, repeat events). For a gesture
        with bound counts the count is exact: it acts once it is final (no next one in time, or the last one held too
        long to be counted on), and only when that very count is bound: 3 or 10 raises with only "twice" bound do
        nothing. One exception: an action that lasts as long as the gesture (a held button, moving the pointer)
        starts at once at the highest bound count, or a short last one would be missed. Other gestures' repeats pass
        as they are."""
        if gest is None:
            self.series_wait, self.series_done = {}, {}
            return set(), set()
        from .actions import NOT_ONCE
        from .outputs import HOLDS
        bound, lasts = {}, set()                # gesture -> its bound counts; counts whose action lasts
        for b in self.bindings():
            plain, hold = held_of(b["trigger"])
            base, k = repeat_of(plain)
            if k > 1:
                bound.setdefault(base, set()).add(k)
                if hold or b.get("repeat") or b["action"] in HOLDS + NOT_ONCE:
                    lasts.add((base, k))
        events = set()
        for e in gest.events:
            base, k = repeat_of(e)
            if base in bound:
                self.series_wait[base] = k
                self.series_done.pop(base, None)
            elif k > 1:
                events.add(e)
        for base, k in list(self.series_wait.items()):
            if base in bound and gest.series_open(base, now) and not gest.too_long(base, now) \
                    and not (k == max(bound[base]) and (base, k) in lasts):
                continue                        # (the next one may still come)
            del self.series_wait[base]
            if k in bound.get(base, ()):
                self.series_done[base] = k
                events.add("%s_x%d" % (base, k))
        self.series_done = {n: k for n, k in self.series_done.items() if "%s_x%d" % (n, k) in gest.held_doubles}
        held = {h for h in gest.held_doubles
                if repeat_of(h)[0] not in bound or self.series_done.get(repeat_of(h)[0]) == repeat_of(h)[1]}
        return held, events

    def _single_or_double(self, on, events, gest, now):
        """A gesture bound both alone and twice (e.g. Brows_Up -> move the pointer, Brows_Up_x2 ->
        magnifier, which would otherwise overlap): the single counts only
        when it has been held without a break for SINGLE_HOLD_S (a quick raise is the start of a double),
        and after the double it is ignored until you let go."""
        doubled = {repeat_of(b["trigger"])[0] for b in self.bindings() if repeat_of(b["trigger"])[1] > 1}
        # only a BOUND double takes the single's place (before: any double did, so with just "Kiss -> left click"
        # a second kiss within 0.7 s clicked nothing; found in a replay of a game profile)
        self.consumed |= {repeat_of(e)[0] for e in events if repeat_of(e)[1] > 1 and repeat_of(e)[0] in doubled}
        raw = set(gest.seen) if gest is not None else set()
        self.consumed = {t for t in self.consumed if t in on or t in raw}
        out = set()
        for t in on:
            if t in self.consumed:
                continue
            if t in doubled and gest is not None and t not in ("Nod", "Shake"):   # (counted as moments)
                if gest.count_now(t, now) > 1:      # (the 2nd, 3rd ... in a row: never the single)
                    continue
                start = gest._since.get(t)          # start of the current unbroken (raw) run
                if start is None and t in gest._dsince:
                    start = gest._dsince[t][0]      # (open mouth, tilts, nod / shake: their run in the counter)
                if start is None or now - start < SINGLE_HOLD_S:
                    continue
            out.add(t)
        return out

    def _late_singles(self, on, events, gest, now):
        """A gesture bound both alone and counted, done once and quickly (shorter than SINGLE_HOLD_S): it acts as the
        single once no next one can follow any more (series_open), so a quick raise of the eyebrows is never lost.
        Done again in time it is no single any more, whether that count is bound or not. -> the triggers on now because of this, for LATE_S (a short press)."""
        if gest is None:
            self.single_wait, self.single_done, self.late_until = set(), set(), {}
            return set()
        from .actions import NOT_ONCE           # (moving the pointer or scrolling needs the gesture held)
        bound = {b["trigger"] for b in self.bindings()}
        alone = {b["trigger"] for b in self.bindings() if b["action"] not in NOT_ONCE}
        both = {repeat_of(t)[0] for t in bound if repeat_of(t)[1] > 1} & alone - {"Nod", "Shake"}
        counted = {t for t in both if gest.count_now(t, now) > 1}
        self.single_done = {t for t in self.single_done if t in gest.active or t in gest.dseen} | (both & on)
        self.single_wait = (self.single_wait | {t for t in both if t in gest.active or t in self.mouth_and_head(now)}
                            ) & both - self.single_done - counted
        for t in counted & both:                # (until it is let go, the rest of the counted one is no single)
            self.single_done.add(t)
        for t in list(self.single_wait):
            if not gest.series_open(t, now):
                self.single_wait.discard(t)
                self.late_until[t] = now + LATE_S
        self.late_until = {t: u for t, u in self.late_until.items() if u > now}
        return set(self.late_until)

    def mouth_and_head(self, now):
        """The head's own gestures (open mouth, tilts, a key, a marker: gest.extra_seen) that have been on long enough to
        be counted (they need no confirming: alone they act as soon as they are on)."""
        from .gestures import PULSE_S
        since = self.gest._dsince
        return {t for t in self.gest.extra_seen if t in since and now - since[t][0] >= PULSE_S}

    def _marker_pointer(self, on):
        """A printed marker bound to "Move the pointer" (e.g. "Marker_2_Down"): while that trigger is on, the pointer
        moves as far as the marker does, from where it is (relative, like the hand touchpad: the binding's touchpad
        gives the speed and steadiness; gain 1 = across the touchpad's zone = across the screen). Moving the card to
        your right moves the pointer right. Let go: the pointer stays. Needs no face: works with face tracking off.
        Debounced: the card's tremor is taken by a slack of MARKER_SLACK (the anchor follows only when pulled), and
        the trigger dropping out for up to MARKER_PAUSE_S (blur, a wobble of the way it points) pauses the pointer
        and goes on from the same grab instead of letting go."""
        mouse, cfg = self.mouse, self.cfg
        now = self.clock()
        held = [] if not (mouse and self.on and self.pad is None) else [
            t for t, _ in pointer_pads(self.bindings()) if t in MARKER and t in on]
        grab = self.marker_grab
        if grab is not None and grab["trig"] not in held:
            if mouse and self.on and self.pad is None and now - grab["seen"] <= MARKER_PAUSE_S:
                return                          # a short dropout: paused, still grabbed
            self.marker_grab = None
            mouse.hand(None)
            grab = None
        if not held:
            return
        tags = getattr(self.tracker, "tags", None)
        trig = grab["trig"] if grab is not None else held[-1]
        if grab is not None:
            grab["seen"] = now
        tag = int(trig.split("_")[1]) - 1
        corners = tags.get(tag) if tags else None
        if corners is None:                     # not looked at in this picture, or missed: the pointer waits
            return
        w = max(getattr(self.tracker, "tag_width", 640), 1)
        h = max(getattr(self.tracker, "tag_height", w * 3 / 4), 1)
        mx, my = float(sum(c[0] for c in corners)) / 4 / w, float(sum(c[1] for c in corners)) / 4 / h
        from . import touchpads
        tp = touchpads.get(cfg, touchpad_of(self.bindings(), trig))
        if grab is None:
            cut = tp["steady"] or 1.0
            grab = self.marker_grab = dict(trig=trig, seen=now, at=mouse.hand_ptr or mouse.pointer_now(),
                                           start=(mx, my), pulled=[mx, my],
                                           filt=(OneEuro(cut, 0.002), OneEuro(cut, 0.002)))
        # the slack: the point used follows the marker only when the marker pulls it (tremor moves nothing)
        slack = (MARKER_SLACK, MARKER_SLACK * w / h)
        for k, m in enumerate((mx, my)):
            grab["pulled"][k] = min(max(grab["pulled"][k], m - slack[k]), m + slack[k])
        (x0, y0), (sx0, sy0), (px, py), filt = grab["at"], grab["start"], grab["pulled"], grab["filt"]
        sw, sh = mouse.screen.w, mouse.screen.h
        zw = max(1.0 - tp["zone_left"] - tp["zone_right"], 0.1)
        zh = max(1.0 - tp["zone_top"] - tp["zone_bottom"], 0.1)
        ix = -1.0 if cfg["invert_x"] else 1.0
        iy = -1.0 if cfg["invert_y"] else 1.0
        # the camera's picture is not mirrored: the card moving to the person's right moves left in the picture
        x = x0 - ix * (px - sx0) / zw * tp["gain"] * (sw - 1)
        y = y0 + iy * (py - sy0) / zh * tp["gain"] * (sh - 1)
        x, y = filt[0](x, self.dt), filt[1](y, self.dt)
        mouse.hand((min(max(x, 0.0), sw - 1.0), min(max(y, 0.0), sh - 1.0)))

    def _clutch(self, on, rel):
        """Gesture touchpad, face/head part: while a trigger with "Move the pointer" is on (e.g. a kiss),
        the head moves the pointer from where it is, like a touchpad (relative; hand_gain x your
        calibrated range = the screen). Let go: the pointer stays (in desktop mode the head points
        again). The hand touchpad wins while a hand moves the pointer."""
        mouse, cfg, cal = self.mouse, self.cfg, self.cal
        hand_busy = self.handpad is not None and self.handpad.active
        # let go as soon as the gesture is really gone (raw), not after the release delay: relaxing a
        # kiss moves the head back, and the clutch followed that for 0.3 s (sim: ~50 px back)
        raw = set(self.gest.seen) if self.gest is not None else set()
        phase = self.gest.phase if self.gest is not None else {}
        # a face expression grabs the pointer only once it is settled (hold), and lets go as soon as it is released
        # (raising the eyebrows with the head still lowered the pointer: the grab took the head
        # reading while the raise and its corrections were still moving it); others as soon as they are on
        # (a face expression in its hold phase counts without the 0.25 s confirmation: the hold already needs it
        # seen and steady for SETTLE_S)
        held = ({t for t in self.pointer_head & on if t not in FACE}
                | {t for t in self.pointer_head & set(FACE) if t in raw and phase.get(t) == "hold"})
        # a held face expression that dipped (weaker for a moment, or turned where it reads weaker): the pointer pauses
        # but stays grabbed; back = it goes on from the same grab (the head's movement meanwhile counts), gone = it
        # lets go where it paused (relaxing the lips does not move it)
        now_ = self.clock()
        dipped = {t for t in self.pointer_head & set(FACE) if self.gest is not None and self.gest.paused(t, now_)}
        # several held at once: the most recently started one decides the touchpad, letting it go falls back to the
        # one still held (1 held -> 2 held: the 2nd's touchpad; 2nd released -> the 1st's again); a dip
        # keeps its place in the order
        self.head_stack = stack_order(getattr(self, "head_stack", []), held, dipped)
        paused = self.clutch is not None and bool(self.head_stack) and self.head_stack[-1] not in held
        if paused and rel is not None and not hand_busy:
            return
        if rel is None or hand_busy or not held:
            if self.clutch is not None:
                self.clutch = None
                if not hand_busy:
                    mouse.hand(None)
            return
        # the head as the clutch sees it: with the expressions' head-shift correction applied in full at once, not
        # eased in (waiting for the eased one made every grab ~0.6 s late; grabbing
        # before it arrived made the pointer drift as it came in: the eyebrow grab "lowers the cursor")
        want = getattr(self, "face_comp_want", None)
        dyaw, dpitch = (want[0] - self.face_comp[0], want[1] - self.face_comp[1]) if want is not None else (0.0, 0.0)
        cyaw, cpitch = rel.yaw - dyaw, rel.pitch - dpitch
        from . import touchpads
        name = touchpad_of(self.bindings(), self.head_stack[-1]) if self.head_stack else ""
        tp = touchpads.get(cfg, name)
        f = 1.0
        if self.clutch is None or self.clutch[3] != (f, name, tp["gain"], tp["steady"]):
            # start, or another touchpad: go on from here (no jump)
            at = mouse.hand_ptr if self.clutch is not None and mouse.hand_ptr is not None else mouse.pointer_now()
            if self.clutch is None and self.raw is not None and self.centre is not None:
                # a new grab: the head smoothing jumps to the reading now, so its catching up (after the expression's
                # own head shift) does not move the grabbed pointer (check_grab_settled: 19 px -> 0)
                for k, v, c in (("yaw", self.raw[0], self.centre[0]), ("pitch", self.raw[1], self.centre[1])):
                    self.filt[k].x, self.filt[k].dx = v, 0.0
                cyaw, cpitch = self.raw[0] - self.centre[0] - dyaw, self.raw[1] - self.centre[1] - dpitch
            self.clutch = (at, cyaw, cpitch, (f, name, tp["gain"], tp["steady"]))
            # a touchpad with its own steadiness: its own filter (slower and also more stable)
            cut = tp["steady"]
            self.fine_filter = (OneEuro(cut, 0.002), OneEuro(cut, 0.002)) if cut else None
        (x0, y0), yaw0, pitch0, _ = self.clutch
        w, h = mouse.screen.w, mouse.screen.h
        g = tp["gain"] * f
        kx = (w - 1) / max(cal["right"] - cal["left"], 1.0) * g * (-1 if cfg["invert_x"] else 1)
        ky = (h - 1) / max(cal["up"] - cal["down"], 1.0) * g * (-1 if cfg["invert_y"] else 1)
        x = min(max(x0 + (cyaw - yaw0) * kx, 0.0), w - 1.0)
        y = min(max(y0 - (cpitch - pitch0) * ky, 0.0), h - 1.0)
        if getattr(self, "fine_filter", None) is not None:
            x, y = self.fine_filter[0](x, self.dt), self.fine_filter[1](y, self.dt)
        mouse.hand((x, y))

    def _scroll(self, on, rel, gest, now, dt):
        """Bindings "Scroll" (e.g. open hand, swiping up or down in the air): while the
        trigger is on, a hand trigger scrolls with that hand's up/down movement (middle of the palm), a
        face/head trigger with the head's up/down turn. scroll_style "follow": the page follows the hand
        like a touchscreen (hand up = page up = further down); speed counts, so a quick swipe goes far
        and the slow way back barely moves it. "hold" (and always for the head): away from where it
        started keeps scrolling, faster the further (up = up). The pointer holds still meanwhile
        (MouseOutput.holds_still): the wheel goes to the window under it."""
        mouse, cfg = self.mouse, self.cfg
        trig = {b["trigger"] for b in self.bindings() if b["action"] == SCROLL} & on if mouse and self.on else set()
        if not trig:
            self.scrolling = None
            return
        # which way (the binding's keys: "" / "vertical", "horizontal", "both")
        way = next((b["keys"] for b in self.bindings() if b["action"] == SCROLL and b["trigger"] in trig), "")
        axes = {"horizontal": (True,), "both": (False, True)}.get(way, (False,))
        sign = -1.0 if cfg["scroll_reverse"] else 1.0
        speed = cfg["scroll_speed"]
        dial = {t for t in trig if repeat_of(t)[0] in MOMENTS and t.startswith("Marker_")}
        if dial:                                # a printed marker as a dial: each step one notch (on for one picture);
            for t in dial:                      # clockwise as you see it (to your right) = down / right
                cw = "_Turn_Right" in t
                for h in axes:
                    n = (1.0 if cw else -1.0) * (1.0 if h else -1.0)
                    mouse.scroll(sign * speed * n, h) if h else mouse.scroll(sign * speed * n)
            trig -= dial
            if not trig:
                return
        hand = {t for t in trig if t in HAND}
        if hand:
            if gest is None:
                return
            from .handpad import HandPad
            hd = next((h for h in gest.hands if HandPad.names(h) & hand), None)
            if hd is None:                      # not seen in this frame (flicker): wait, keep the start
                return
            # palm middle: up/down (image, down = +) and left/right as you see it (mirrored, right = +)
            at = {False: hd["points"][9].y, True: 1.0 - hd["points"][9].x}
            s = self.scrolling
            if s is None or s["kind"] != "hand":
                self.scrolling = dict(kind="hand", start=dict(at), anchor=dict(at), pts=hd["points"])
                return
            if cfg["scroll_style"] != "hold" and hd["points"] is s["pts"]:
                return                          # no new hand result yet (the hand process skips frames)
            for h in axes:
                # + = up / right. follow: the page moves with the hand (hand up = further down, hand right = further
                # left, like a touchscreen); hold: away from the start keeps scrolling that way (up = up, right = right)
                flip = 1.0 if h else -1.0
                if cfg["scroll_style"] == "hold":
                    off = at[h] - s["start"][h]
                    n = flip * math.copysign(max(abs(off) - SCROLL_HOLD_DEAD, 0.0), off) * SCROLL_HOLD * dt
                else:
                    # the page moves as far as the hand, at any speed (a slow move used to do nothing, then
                    # jump 15% of a page; the old speed-dependent gain scrolled 0 notches for a
                    # slow 0.1-image move and 1.3 for a fast one). Tremor: a slack of SCROLL_SLACK around the hand
                    # (the anchor follows only when the hand pulls it), so jitter scrolls nothing and no back-and-forth
                    a = s["anchor"][h]
                    a2 = min(max(a, at[h] - SCROLL_SLACK), at[h] + SCROLL_SLACK)
                    s["anchor"][h] = a2
                    n = -flip * (a2 - a) * SCROLL_FOLLOW
                if n:
                    mouse.scroll(sign * speed * n, h) if h else mouse.scroll(sign * speed * n)
            if cfg["scroll_style"] != "hold":
                s["pts"] = hd["points"]
            return
        if rel is None:                         # face lost: wait
            return
        s = self.scrolling
        if s is None or s["kind"] != "head":
            self.scrolling = dict(kind="head", start={False: rel.pitch, True: rel.yaw})
            return
        for h in axes:                          # head up = up, head right = right
            off = (rel.yaw if h else rel.pitch) - s["start"][h]
            n = math.copysign(max(abs(off) - SCROLL_HEAD_DEAD, 0.0), off) * SCROLL_HEAD * dt
            if n:
                mouse.scroll(sign * speed * n, h) if h else mouse.scroll(sign * speed * n)

    def _drop_gestures(self):
        """Forget the gesture recogniser (ends the hand process)."""
        if self.gest is not None:
            self.gest.close()
        self.gest = None

    def _pad_state(self, touchpad, gest):
        """What the gesture touchpad does now, and why not (shown on the Touchpad and Live pages, so the
        reason is visible instead of guessed)."""
        cfg = self.cfg
        if not self.mouse:
            return tr("off: output is not the mouse (General page)")
        if not cfg["touchpad"]:
            return tr("off: switched off (Camera mouse page)")
        if cfg["mode"] == "joystick":
            return tr("off in Games mode")
        if not self.on:
            return tr("paused: tracking is OFF (End / On-Off button; the Test page also pauses it)")
        if not (self.pointer_hand or self.pointer_head):
            return tr("nothing moves the pointer: add a binding with 'Move the pointer' (this mode)")
        pad = self.handpad
        if pad is not None and pad.active and pad.pos is not None:
            return tr("ON (hand): pointer at %d, %d%s") % (pad.pos[0], pad.pos[1], tr("   OK forming/held") if pad.down else "")
        if self.clutch is not None:
            return tr("ON (head, while %s)") % ", ".join(describe(t) for t in sorted(self.pointer_head & self.triggers))
        waiting = ", ".join(describe(t) for t in sorted(self.pointer_hand | self.pointer_head))
        hands = gest.hands if gest is not None else []
        seen = tr("; hand seen as %s") % ", ".join("%s %s" % (hd.get("gesture") or "-", " ".join(hd.get("shapes", ())) or tr("(no shape)"))
                                              for hd in hands) if hands else (tr("; no hand seen") if self.pointer_hand else "")
        return tr("waiting for: %s%s") % (waiting, seen)

    def _dwell(self, now):
        """Trigger Dwell: the POINTER kept within dwell_px pixels for dwell_time seconds. Fires once;
        moving out of the circle arms it again (so it does not click over and over while you rest).
        The pointer, not the head: in Gestures only mode the head does not move the
        pointer, so measuring the head made a still head click again and again."""
        cfg = self.cfg
        try:
            here = self.mouse.pointer_now()
        except Exception:                       # no X pointer (should not happen): no dwell
            return False
        if self.dwell_anchor is None or math.dist(here, self.dwell_anchor) > cfg["dwell_px"]:
            # armed by a real movement only (not at the start: sitting still then must not click)
            self.dwell_armed = self.dwell_anchor is not None
            self.dwell_anchor, self.dwell_t = here, now
            self.dwell = 0.0
            return False
        if self.typing or not self.dwell_armed:
            self.dwell = 0.0
            return False
        self.dwell = min((now - self.dwell_t) / max(cfg["dwell_time"], 0.1), 1.0)
        if self.dwell >= 1.0:
            self.dwell_armed, self.dwell = False, 0.0
            return True
        return False

    def _click_log(self, mouth, pre, now):
        cfg = self.cfg
        if self.click_rec is None and mouth >= cfg["mouth_freeze"] and self.recent_pre:
            self.click_rec = dict(t0=now, before=self.recent_pre[0], peak=-1.0, clicked=0)
        c = self.click_rec
        if c is not None:
            if mouth > c["peak"]:
                c.update(peak=mouth, at_peak=pre)
            c["clicked"] |= bool(self.mouse.button)
            if mouth < cfg["mouth_freeze"]:
                c["t_end"] = now
                try:
                    self.log_click(c, cfg["mode"], self.cal)
                except OSError:
                    pass
                self.click_rec = None
        self.recent_pre = (self.recent_pre + [pre])[-3:]   # [0] = 2 frames before this one

    def live(self):
        """Live values for the settings window / app."""
        mouse, rel = self.mouse, self.rel
        live = {"t": time.time(), "on": self.on, "mode": self.cfg["mode"], "profile": self.cfg["profile"],
                "face": rel is not None, "face_off": self.face_off, "mouth": self.mouth, "mouth_raw": self.tracker.mouth,
                "mouth_cal": self.mm.ready, "click": bool(mouse and mouse.button), "fps": round(1 / self.dt),
                "right_click": bool(mouse and mouse.rbutton), "triggers": sorted(self.triggers),
                "keys": bool(mouse and mouse.held_keys()),
                "magnifier": bool(mouse and mouse.magnifier and mouse.magnifier.on),
                "hand": bool(mouse and mouse.hand_ptr is not None), "dwell": self.dwell,
                "touchpad": getattr(self, "pad_state", ""), "voice_asleep": self.voice_asleep,
                "pad": self.pad.view(self.clock()) if self.pad is not None else None,
                "head_dir": list(self.head_dir) if getattr(self, "head_dir", None) is not None else None,
                "box": [self.cal[k] for k in ("left", "right", "up", "down")] if self.cal and self.cal.get("left") is not None else None}
        if rel is not None:
            live.update(yaw=rel.yaw, pitch=rel.pitch, roll=rel.roll, x=rel.x, y=rel.y, z=rel.z,
                        frozen=self.frozen, typing=self.typing,
                        **({} if self.centre is None or self.raw is None else
                           dict(raw_yaw=self.raw[0] - (self.centre[0] or 0.0), raw_pitch=self.raw[1] - (self.centre[1] or 0.0))))
            if mouse and self.cfg["mode"] == "joystick":
                # stick deflection -1..1 (x right, y up): what is sent while on (smoothed, with the
                # "turning back" holds); while off what your head would give, to tune paused
                if self.on:
                    vx, vy = mouse.out_v
                    top_speed = max(self.cfg["joy_max_speed"], 1.0)
                    live.update(joy=[vx / top_speed, -vy / top_speed], joy_back=list(mouse.returning))
                else:
                    live.update(joy=list(mouse.preview(rel.yaw, rel.pitch)), joy_preview=True)
        return live

    def close(self):
        self._drop_gestures()
        if self.mouse:
            if self.mouse.magnifier is not None:
                self.mouse.magnifier.off_if_ours()
            self.mouse.stop()
