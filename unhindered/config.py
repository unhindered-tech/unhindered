"""Settings and calibration, in ~/.config/unhindered/:
- config.toml: app settings (camera, output, port, hotkey) and which profile is active;
- profiles/<name>.toml: everything else (mode, speeds, smoothing, mouth, hands, ...) + its bindings
  ([[bindings]] tables, bindings.py). Several profiles can be stored; an old flat
  config.toml is turned into the profile "Default" once (backup kept);
- calibration.toml: from --calibrate (one, shared by all profiles).
load_config() gives one flat dict (app + active profile, "bindings" a list), save_config() splits it.
"""
import re
import shutil
import time
import tomllib
from pathlib import Path

from .bindings import add_gestures_mode, clean, default_bindings, from_old
from .gesturenames import DEFAULT_RULES, FACE_THR, LET_GO
from .mouthcal import CLICK_KEYS, TILT_KEYS, keys as mouth_keys
from .system import config_dir

DIR = config_dir()
CONFIG = DIR / "config.toml"
PROFILES = DIR / "profiles"
CALIBRATION = DIR / "calibration.toml"

APP = {"camera": 0, "camera_turn": "none", "output": "mouse", "port": 4242, "hotkey": "End", "key_triggers_take": "auto", "switch_devices": "", "profile": "Default",
       # the app: start tracking when it opens; closing the window keeps tracking (tray icon);
       # the last posture answers (prefilled next time); minigames record data
       "start_tracking": True, "tray": True, "posture": "", "scenarios": "", "record_games": True,
       "camera_view": "picture", "experimental": False,   # experimental features shown (General page)
       # the camera picture as a webcam for meeting programs (virtualcam.py): off / picture / picture_mesh / mesh
       "virtual_camera": "off",                  # "on": the picture also goes to meeting programs (virtualcam.py)
       "vcam_background": "picture",             # "picture" (a normal webcam) or "black" (only what is drawn on it)
       # demo: show what the app sees on that picture (all off = a normal webcam)
       "vcam_mesh": False, "vcam_hands": False, "virtual_camera_captions": False,
       "vcam_mask": "",                          # a face mask for fun (masks.py; "" = none)
       # the person's abilities and the features on/off (abilities.py; Features page, setup wizard)
       "abilities": "", "features": "", "wizard_done": False, "intro_done": False, "game_control": "head", "game_gestures": "",
       # a profile per program (programprofiles.py; Profiles page): JSON program -> profile, and on/off
       "program_profiles": "", "program_switch": True,
       "eye_live_record": False,
       "eye_stabilise": "light",                 # live eye estimate: holding fixations off / light / steady (eyegaze.py)
       "eye_smooth": "light",                    # ... and smoothing after it: off / light / medium / strong
       "eye_learn_clicks": True,                 # a click while the eyes are followed = a calibration point
       "eye_lens": "off",                        # magnify where you look: off / loupe2 / loupe3 / 2x / 3x (whole screen)
       "loupe_size": "medium",                   # ... the loupe's size: small / medium / large
       "loupe_follow": "normal",                 # ... how quickly it follows the eyes: calm / normal / quick
       "loupe_pointer": True,                    # ... the pointer in its middle, going along (like the desktop's)
       # reading ruler (ui/ruler.py): style band / dim / underline / magnifier, band height px, colour, dimming,
       # following the pointer or the eyes (with the eye overlay)
       "ruler_on": False, "ruler_style": "band", "ruler_height": 44, "ruler_colour": "yellow", "ruler_dim": 0.55,
       "ruler_follow": "pointer", "ruler_moves": "exact", "ruler_place": "on",
       # ... darkening outside it: off / both / above / below, its colour; the band's opacity; the reading light's width
       "ruler_shade": "off", "ruler_shade_colour": "black", "ruler_opacity": 0.37, "ruler_width": 600,
       "braille_table": "nl",                    # braille on the screen: nl / en1 (uncontracted) / en2 (contracted)
       "braille_cells": 40,                      # ... cells per line
       "braille_show": False,                    # ... a strip shows what is read aloud
       "braille_display": False,                 # ... and a braille display (BRLTTY) too
       "braille_caret": False,                   # ... which also shows the line being typed in
       "cameras": "",                            # more cameras with a role (camstream.py): JSON list
       "performance": "balanced",
       "benchmark": "",                          # the last "what this computer can run" result (JSON: when, res)
       "head_source": "face",                    # what gives the head's turn: face / marker / either (marker.py)
       "marker_size": 5.0,                       # cm: the printed marker's side (its distance only)
       "marker_id": -1,                          # which printed marker points: -1 any (the biggest in view), 0..9 = 1..10
       "marker_turn_step": 15.0,                 # deg: a marker turned this far is one step of a dial (marker.py)
       "google_block_asked": False,              # Windows: asked once whether to block MediaPipe's reports (hosts)
       "wayland_note_done": False,               # the "on Wayland some parts cannot work" note was shown (once)
       "perf_hint_done": False,                  # the "this computer is slow" hint was shown (once)                # old (small picture, 15 frames/s) / balanced / best (1280x720)
       "camera_steady_fps": True,                # cameras keep their full frame rate in dim light (darker picture)
       "face_views_stand_in": False,             # a face camera takes over when the main one loses the face                 # live eye test (Test page): record the eye pictures meanwhile
       # read aloud (speech.py; Reading page): a voice per language ("" = the first installed) and the speed
       "read_voice_nl": "", "read_voice_en": "", "read_speed": 1.0,
       "progress_say": "off",                    # progress bars in the program in front said: off / "10" / "25" %
       "focus_speak": False,                     # say what gets the keyboard focus, in any program (focusreader.py)
       "read_hover": False, "read_hover_s": 0.8,  # ... the word the pointer rests on read aloud; after resting this long
       "predict_anywhere": False,                # ... word suggestions under the text cursor in any program
       "predict_skip": "steam_app_*, *.exe",      # ... never in these programs (window class names, * ? patterns)
       "predict_skip_fullscreen": True,          # ... not while a program fills the screen (a game, a video)
       "predict_skip_games": True,               # ... not in Games mode
       "predict_next": True,                     # ... right after a word: the words that usually follow it
       "predict_autocorrect": False,             # ... correct a clearly misspelled word when it is finished (opt in)
       "predict_learn": False,                   # ... learn the person's own words (opt in; ui/mywords.py)
       "predict_anywhere_lang": "auto",          # ... their language: auto (from the words typed), nl, en, "" = the app's
       "suggest_place": "cursor",                # ... shown under the text cursor (when known) / bottom / top / mine
       "suggest_pos": "",                        # ... "x,y" where the person dragged them (place "mine")
       "suggest_size": 1.0,                      # ... text size (x normal)
       "suggest_hints": True,                    # ... what picks each one, in small letters under it
       "suggest_count": 5,                       # ... how many suggestions
       "suggest_head": False,                    # ... chosen with the head (one lit, the pointer holds still)
       "suggest_head_deg": 4.0,                  # ... head turn (degrees) from one suggestion to the next
       "echo_typing": "off",                     # ... typing in any program said back: off / words / letters (+ words) / chars (letters only)
       "read_highlight": True,                   # ... reading from the cursor: the sentence heard highlighted on screen
       "read_mixed": True,                       # ... a sentence clearly in the other language: that language's voice
       "read_spell_odd": True,                   # ... strings that are not words (mash, codes, KLM) spelled (oddwords.py)
       "text_scale": 1.0, "text_spacing": 0,     # the app's own text: size (x) and letter spacing (%)
       "palette": "standard",                    # status colours: "standard" or "colour-blind" (ui/theme.py)
       "look": "dark",                           # the app's look: "dark", "light" or "high contrast" (ui/theme.py)
       "help_display": "icon",                   # help texts beside settings: "text", "icon" (a "?") or "off"
       "typeface": "system",                     # the app's letters: "system" or "atkinson" (Atkinson Hyperlegible)
       # a colour filter for the whole screen (colourfilter.py): off / protan / deutan / tritan, and how strong
       "colour_filter": "off", "colour_filter_strength": 1.0,
       "colour_filter_last": "deutan",           # the kind a binding switches on again
       # dictation (dictation.py; Reading & writing page): model ("" = the best installed) and language ("" = heard)
       "dictate_model": "", "dictate_language": "",
       "dictate_stop_silence": 0.0,              # ... stops by itself after this many seconds of silence (0 = only by hand)
       "active_condition": "",                  # which condition's training is used (conditions.py); "" = shared
       "read_hover_what": "word",                # what is read when the pointer rests: "word" or "sentence"
       "ocr_engine": "paddle",                   # text from the screen read by: "paddle" (ppocr.py) or "tesseract"
       "bindings_sort": "do",                    # the Bindings table: by "do", "when" or "" (as added)
       "song_gestures": "", "song": "ode", "song_pace": "normal", "song_best": "",  # ui/songgame.py
       "hide_minigames": False,                  # the Minigames page is shown unless hidden (or --no-minigames)
       "autostart": False,                       # start with the computer, hidden in the panel (ui/app.py)
       "away_lock": False, "away_seconds": 60,   # lock the screen when no face is seen this long
       "warnings_where": "everywhere",           # warnings on top of every program, or only in Unhindered's window
       "reader_toasts": False,                   # Windows, Narrator: messages over other programs also as notifications
       # what you just triggered, in a small block on top of every program (ui/triggerblock.py): on/off, where,
       # text size, also over full-screen programs, and said to screen readers
       "trigger_block": True, "trigger_block_place": "bottom_right", "trigger_block_size": 1.0,
       "trigger_block_fullscreen": False, "trigger_block_speak": True,
       "confirm_remove": True,                   # ask before a binding, macro, pad ... is removed
       "pad_place": "bottom", "pad_pos": "",     # open pads on screen: bottom / top / mine; "x,y" = the middle of their
       #   bottom edge, where the person dragged them (place "mine")
       "reader_speed": 1.0,                      # Orca speaking with the app's voices: times their own speed
       "auto_start_s": 10,                       # full-screen recordings, games, eye calibration start by themselves
       #   after this many seconds (hands-free); 0 = only with Space
       "break_minutes": 0,                       # a reminder to rest the neck after this long in use (0 = off)
       "language": "auto",                       # interface language (i18n.py): "auto" = the system's, "en", "nl"
       "voice_on": False,                        # voice commands (voice.py): the microphone is only open while on
       "voice_device": "",                       # microphone by name ("" = the system's default)
       # a noise-reduced copy of a microphone for every program (cleanmic.py): on/off, of which one ("" = the default
       # one), the model, how much noise goes (dB, 60 = all), silent below (dB, -80 = never), louder (dB)
       "mic_clean": False, "mic_clean_master": "", "mic_clean_quality": "strong", "mic_clean_amount": 96,
       "mic_clean_gate": -96, "mic_clean_hold": 0.35, "mic_clean_gain": 0,
       "voice_strict": 1.0,                      # voice commands: multiplies every accept line (lower = stricter)
       "voice_diag": False}                      # write every heard sound's features + decision (Voice page)
PROFILE = {
    "version": 7,                      # 2: bindings know the "gestures" mode; 3: touchpad = bindings; 4: on/off key;
                                       # 5: the wink-over-teeth rule; 6: one eyebrow, lips and eye directions;
                                       # 7: every eye direction wins over a frown
    "mode": "gestures",         # new installs: the head does not take over the pointer until chosen
    "use_yaw": True, "use_pitch": True, "invert_x": False, "invert_y": False,
    # desktop (screen) mode
    "jitter_px": 6.0, "smooth_screen": 0.4, "beta_screen": 0.05, "type_pause_screen": True,
    # games (joystick) mode
    "joy_deadzone_x": 4.0, "joy_deadzone_y": 4.0, "joy_range": 0.0, "joy_max_speed": 1200.0, "joy_curve": "power",
    "joy_expo": 1.6, "joy_speed_smooth": 0.15, "joy_return_stop": True, "joy_return_speed": 8.0,
    "joy_output": "mouse",      # games mode: the head moves the mouse, or a stick of the virtual controller (gamepad.py)
    "smooth_joystick": 0.4, "beta_joystick": 0.02, "type_pause_joystick": False,
    "roll_deadzone": 12.0,             # head tilt past this = trigger Tilt_Left / Tilt_Right
    "dwell_time": 1.0, "dwell_px": 12.0,      # trigger Dwell: the pointer this still (pixels) this long
    # mouse-like (direct) mode
    "direct_gain": 1.0, "direct_accel": 0.6, "direct_anchor": 0.5, "deadband": 0.05, "smooth_direct": 1.0, "beta_direct": 0.3,
    "type_pause_direct": True,
    # gestures only: the head does not move the pointer (smoothing still used for tilt/dwell)
    "smooth_gestures": 0.6, "beta_gestures": 0.05, "type_pause_gestures": False,
    # typing: pointer pauses while keys are pressed and this long after (per mode: type_pause_*)
    "type_pause_time": 0.7,
    # mouth (trigger Mouth_Open: on at mouth_open, off below mouth_close; hold still from mouth_freeze)
    "mouth_open": 0.45, "mouth_close": 0.25, "click_freeze": 0.35, "mouth_freeze": 0.15,
    "drag_release": 3.0, "mouth_compensate": True,
    "smoothing_off": False,            # diagnosis: raw head pose straight to the pointer
    "tilt_compensate": True,           # head tilt does not move the pointer (needs --calibrate)
    # looking up/down with the eyes shifts the measured head pitch the other way (face-mesh artefact,
    # measured 2.2-3.6 degrees per unit of eye_v in two sessions); this undoes it
    "eye_compensate": False, "eye_pitch_gain": 3.0, "click_log": False,
    "magnifier_zoom": 2.0,
    "centre_mode": "look",             # screen centre: "look" = where you looked in calibration, "range" = middle of your range
    "face_speed_gate": 60.0,           # deg/s: while the head moves faster, no new face expression starts (0 = off);
                                       # recorded moving tests: relaxed false 0.7% under 15 deg/s, 25.6% above 80
    "zone_only": [],                   # expressions that may only start inside their safe zone (Face page maps)
    "condition": "",                   # this profile's condition (its own face model); "" = the active one
    "face_blink_gate": True,           # both eyes closed (blink, eyes shut) is no wink (needs a model with the gate)
    "double_timing": [],               # learned by the double trainer: "Kiss 1.50 0.90 0.25" = longest first half (s),
                                       # longest pause (s), strength line for doubles (doubles.py)
    "face_turned": True,               # face model: per-expression correction for a turned head (facemodel.pose_dirs),
                                       # only where the expression also shows without it; with face_speed_gate 60 on
                                       # recorded moving tests (held-out): false starts 3.0 -> 0.8/min, 62% recognised
    "face_compensate": True,           # undo the head movement face gestures cause (facemodel.py; needs a fitted model)
    # hand touchpad (handpad.py; desktop and mouse-like modes): pinch = the hand has the pointer;
    # hand_mode "absolute" (camera view 1:1 on the screen) or "relative" (like a touchpad, hand_gain);
    # safe zone = share of the (mirrored) camera image left out on each side; buttons: what the pinch
    # itself and turning it into an OK do ("none", "left", "right")
    "hand_count": 1,                   # hands looked for (2 costs ~70% more time per frame)
    # gesture touchpad: on/off; what moves the pointer = bindings with "Move the pointer" (bindings.py)
    "touchpad": True, "hand_mode": "absolute", "hand_gain": 1.0, "hand_zone_left": 0.15, "hand_zone_right": 0.15, "hand_zone_top": 0.1,
    "hand_zone_bottom": 0.3,
    "repeat_gap": 0.12,                # counting in a row: a gesture back within this (s) is the same one (gestures.py)
    "repeat_timing": "",               # per gesture (JSON {name: {"within": s, "pause": s}}): its own "same if back
                                       # within" and "next one within" (longest pause between two in a row); missing =
                                       # repeat_gap / the double trainer's / DOUBLE_GAP
    "grab_pace": "steady",             # a face gesture grabs the pointer once steady: "steady" or "quick" (gestures.py)
    "grab_quick": [],                  # expressions that grab quickly whatever grab_pace says (Test & train: recommended)
    "hand_steady": 0.0,                # touchpad "Normal": steadiness (smoothing cutoff Hz, 0 = normal)
    "touchpads": "",                   # more touchpads (touchpads.py, JSON); "" = the built-in Precise one
    # bindings with "Scroll" (engine._scroll): a hand trigger scrolls as the hand moves up/down, a face/head
    # trigger with the head; style "follow" (content follows the hand like a touchscreen; a fast swipe goes
    # further than a slow way back) or "hold" (move away from where you started: keeps scrolling)
    "scroll_style": "follow", "scroll_speed": 1.0, "scroll_reverse": False,
    # face expressions: where each counts (thr_<name>; strength 1 = as in your face recording) and which may be
    # on together (face_rules, "A>B" / "A~B" / "A|B"; gesturenames.py)
    **{"thr_" + g: v for g, v in FACE_THR.items()},
    # where each expression lets go again, as a share of where it starts (the Face page bar shows both levels);
    # lower = a weaker reading, e.g. a smile at an angle, keeps holding
    **{"letgo_" + g: LET_GO for g in FACE_THR},
    "face_rules": list(DEFAULT_RULES),
}
DEFAULTS = {**APP, **PROFILE, "bindings": None}     # bindings: filled in by load_config
# the touchpad settings before the gesture touchpad (version < 3) -> bindings (to_touchpad_bindings)
OLD_HAND_ACTION = {"left_click": "left_tap", "left_hold": "left_click", "right_click": "right_tap",
                   "right_hold": "right_click", "double_click": "double_click", "none": None}
OLD_HAND_BUTTON = {"left": "left_click", "right": "right_click", "none": None}
EYE_LOOK_CENTRE = -0.53                # eye_v looking at the screen centre (3 sessions), until --calibrate measures it


def smoothing(cfg):
    """(min_cutoff, beta) of the One Euro filter for the current mode."""
    return cfg["smooth_" + cfg["mode"]], cfg["beta_" + cfg["mode"]]


# used until --calibrate has been run: degrees off centre that reach the screen edges
DEFAULT_CAL = {"centre_yaw": None, "centre_pitch": None, "left": -20.0, "right": 20.0, "up": 12.0, "down": -12.0,
               "eye_look_centre": None, "reach_left": None, "reach_right": None, "reach_up": None, "reach_down": None, **dict.fromkeys(mouth_keys() + TILT_KEYS + CLICK_KEYS)}     # mouth/tilt/click: see mouthcal.py


def _read(path, base):
    data = dict(base)
    raw = _raw(path)
    data.update({k: v for k, v in raw.items() if k in base})
    return data


def _raw(path):
    if path.exists():
        try:
            with open(path, "rb") as f:
                return tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            pass                         # half-written: keep the defaults
    return {}


RENAMED = {"joy_deadzone": ("joy_deadzone_x", "joy_deadzone_y")}   # old key -> new keys


def profile_path(name):
    return PROFILES / (safe_name(name) + ".toml")


def safe_name(name):
    """A profile name usable as a file name."""
    return re.sub(r"[^\w \-]", "_", str(name)).strip() or "Default"


def profiles():
    """Names of the stored profiles."""
    return sorted(p.stem for p in PROFILES.glob("*.toml")) if PROFILES.exists() else []


def _migrate():
    """Old flat config.toml (before profiles) -> profiles/Default.toml + a config.toml with only the
    app settings. Done once; the old file is kept as config.toml.bak-before-profiles."""
    raw = _raw(CONFIG)
    if PROFILES.exists() or not (set(raw) - set(APP)):
        return
    prof = {k: raw[k] for k in PROFILE if k in raw}
    for old, new in RENAMED.items():
        if old in raw:
            for k in new:
                prof.setdefault(k, raw[old])
    prof["bindings"] = from_old(raw)
    shutil.copy2(CONFIG, CONFIG.with_name("config.toml.bak-before-profiles"))
    _write(profile_path("Default"), {**PROFILE, **prof}, PROFILE_HEADER)
    _write(CONFIG, {**APP, **{k: raw[k] for k in APP if k in raw}, "profile": "Default"}, APP_HEADER)


def touchpad_bindings(raw):
    """Old touchpad settings (hand_pointer, hand_pinch_*/hand_ok_* ) -> the bindings that do the same:
    Pinch moves the pointer, the OK / pinch do their click. Nothing if the touchpad was never set up."""
    from .bindings import binding
    if not any(k in raw for k in ("hand_pointer", "hand_ok_action", "hand_ok_button")):
        return []
    modes = ("screen", "direct", "gestures")
    out = [binding("Pinch", "move_pointer", modes=modes)]
    for part in ("pinch", "ok"):
        if "hand_%s_action" % part in raw:
            act = OLD_HAND_ACTION.get(raw["hand_%s_action" % part])
        else:                                   # the OK used to hold the left button; now it clicks
            old = raw.get("hand_%s_button" % part, "left" if part == "ok" else "none")
            act = "left_tap" if (part, old) == ("ok", "left") else OLD_HAND_BUTTON.get(old)
        if act:
            out.append(binding("Pinch" if part == "pinch" else "OK", act, modes=modes))
    return out


def load_config(profile=None):
    """App settings + the active profile (or the one named) as one dict."""
    _migrate()
    app = _read(CONFIG, APP)
    if "experimental" not in _raw(CONFIG) and _raw(CONFIG).get("test_experimental"):
        app["experimental"] = True              # (the Test page's "not built yet" switch before: now one for all)
    if profile is not None:
        app["profile"] = profile
    app["profile"] = safe_name(app["profile"])  # the name is the file name (review: "Game/1")
    raw = _raw(profile_path(app["profile"]))
    cfg = {**PROFILE, **{k: v for k, v in raw.items() if k in PROFILE}, **app}
    cfg["bindings"] = clean(raw["bindings"]) if "bindings" in raw else default_bindings()
    if raw and raw.get("version", 1) < 3:      # before the gesture touchpad: its settings become bindings
        cfg["bindings"] = cfg["bindings"] + touchpad_bindings(raw)
        if "hand_pointer" in raw:
            cfg["touchpad"] = True              # (the on/off switch is gone: bindings decide)
    if raw and raw.get("version", 1) < 2:      # before the "gestures" mode (saved as version 2 next time)
        cfg["bindings"] = add_gestures_mode(cfg["bindings"])
    if raw and raw.get("version", 1) < 4:      # the on/off key became a binding (it can be switched off)
        from .bindings import on_off_binding
        b = on_off_binding(app.get("hotkey"))
        if b is not None and not any(x["trigger"] == b["trigger"] for x in cfg["bindings"]):
            cfg["bindings"] = cfg["bindings"] + [b]
    if raw and raw.get("version", 1) < 5 and "Wink_Right>Teeth" not in cfg["face_rules"]:
        cfg["face_rules"] = list(cfg["face_rules"]) + ["Wink_Right>Teeth"]   # (a right wink lifts that lip too)
    if raw and raw.get("version", 1) < 6:      # one eyebrow, lips and eye directions became gestures: their rules
        from .gesturenames import NEW_RULES
        cfg["face_rules"] = list(cfg["face_rules"]) + [r for r in NEW_RULES if r not in cfg["face_rules"]]
    if raw and raw.get("version", 1) < 7:      # looking far to any side wins over a frown, unless the pair has a rule
        from .gesturenames import LOOKS, parse_rule
        pairs = [{r[0], r[2]} for r in map(parse_rule, cfg["face_rules"]) if r]
        cfg["face_rules"] = list(cfg["face_rules"]) + ["%s>Frown" % g for g in LOOKS if g != "Look_Down"
                                                       and {g, "Frown"} not in pairs]
    cfg["version"] = PROFILE["version"]        # converted: saved as the current version next time
    cfg["touchpad"] = True                      # (the camera mouse's on/off switch is gone: its bindings decide; an
    old = cfg.get("virtual_camera")             # old "off" would leave it off with no way to switch it on)
    if old in ("picture", "picture_mesh", "mesh"):   # one choice before: now on/off, a background and demo parts
        cfg.update(virtual_camera="on", vcam_background="black" if old == "mesh" else "picture",
                   vcam_mesh=old != "picture", vcam_hands=old != "picture")
    return cfg


def active_profile_path():
    return profile_path(_read(CONFIG, APP)["profile"])


def load_calibration():
    return _read(CALIBRATION, DEFAULT_CAL)


def effective_cal(cal, cfg):
    """The calibration the pointer uses. centre_mode "range" (for a person who cannot turn as far to one side):
    the screen centre is the
    middle of your measured range instead of where you looked during calibration, and each side gets half of it."""
    if cfg.get("centre_mode") != "range" or cal.get("centre_yaw") is None:
        return cal
    c = dict(cal)
    for centre, lo, hi in (("centre_yaw", "left", "right"), ("centre_pitch", "down", "up")):
        mid = (cal[lo] + cal[hi]) / 2
        c[centre] = cal[centre] + mid
        c[lo], c[hi] = cal[lo] - mid, cal[hi] - mid
        for side in (lo, hi):
            if cal.get("reach_" + side) is not None:
                c["reach_" + side] = cal["reach_" + side] - mid
    return c


def lopsided(cal, ratio=4.0, small=6.0):
    """[(side, its degrees, the other side's degrees)] for a side under `small` degrees that is `ratio` times smaller
    than the other: most likely confirmed too early during calibration (seen in a real
    calibration: right 3.4 deg, left 26, where an earlier one had right 18)."""
    if cal.get("centre_yaw") is None:
        return []
    out = []
    for a, b in (("left", "right"), ("down", "up")):
        x, y = abs(cal[a]), abs(cal[b])
        for side, v, other in ((a, x, y), (b, y, x)):
            if v < small and other > ratio * v:
                out.append((side, v, other))
    return out


def uneven(cal, ratio=1.5):
    """A text when the calibrated range is much larger on one side than the other (else None)."""
    if cal.get("centre_yaw") is None:
        return None
    out = []
    for lo, hi, word in (("left", "right", "left/right"), ("down", "up", "down/up")):
        a, b = abs(cal[lo]), abs(cal[hi])
        if max(a, b) > ratio * max(min(a, b), 0.1):
            out.append("%s %.0f° / %.0f°" % (word, a, b))
    return ", ".join(out) or None


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"')
    if isinstance(v, float):
        return "%g" % v if "." in "%g" % v or "e" in "%g" % v else "%g.0" % v
    if isinstance(v, (list, tuple)):
        return "[%s]" % ", ".join(_value(x) for x in v)
    return str(v)


def _write(path, data, header):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [header] + ["%s = %s\n" % (k, _value(v)) for k, v in data.items()
                        if v is not None and k not in ("bindings", "pads")]
    for key in ("bindings", "pads"):            # none on purpose (missing = the defaults); before any [[table]]
        if data.get(key) == []:
            lines.append("%s = []\n" % key)
    for b in data.get("bindings") or ():
        lines.append("\n[[bindings]]\n" + "".join("%s = %s\n" % (k, _value(v)) for k, v in b.items()))
    for pad in data.get("pads") or ():
        lines.append("\n[[pads]]\n" + "".join("%s = %s\n" % (k, _value(v)) for k, v in pad.items()))
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(lines))
    tmp.replace(path)                    # atomic: the running tracker never reads half a file


APP_HEADER = "# unhindered app settings; everything else is in profiles/<profile>.toml (settings window)\n"
PROFILE_HEADER = "# unhindered profile (settings window: unhindered --settings); [[bindings]] = trigger -> action\n"


def save_config(cfg, active=None):
    """Write the app settings to config.toml and the rest to the active profile. active: the profile config.toml
    names as active, when that is not the one in use (a program's own profile is in use: the person's own profile
    stays the one to start with)."""
    cfg = {**cfg, "profile": safe_name(cfg["profile"])}
    _write(CONFIG, {**{k: cfg[k] for k in APP}, "profile": safe_name(active or cfg["profile"])}, APP_HEADER)
    _write(profile_path(cfg["profile"]), {**{k: cfg[k] for k in PROFILE}, "bindings": cfg["bindings"],
                                          "pads": cfg.get("pads")}, PROFILE_HEADER)


def change_bindings(fn, skip=None):
    """fn(bindings) -> bindings in every stored profile except `skip` (the one in use: the window's store saves that
    one), written only where something changed. For what all profiles share (macros: removed or renamed)."""
    for name in profiles():
        if name == skip:
            continue
        cfg = load_config(name)
        new = fn(cfg["bindings"])
        if new != cfg["bindings"]:
            _write(profile_path(name), {**{k: cfg[k] for k in PROFILE}, "bindings": new, "pads": cfg.get("pads")},
                   PROFILE_HEADER)


def new_profile(name):
    """A new profile with the default settings and bindings (not made active); returns its (safe) name."""
    name = safe_name(name)
    _write(profile_path(name), {**PROFILE, "bindings": default_bindings(), "pads": None}, PROFILE_HEADER)
    return name


def save_profile_as(cfg, name):
    """Store the current settings as profile `name` and make it active; returns the new cfg."""
    cfg = {**cfg, "profile": safe_name(name)}
    save_config(cfg)
    return cfg


IMPORT_OFF = ("run_command", "start_program", "type_text")    # bindings an imported profile brings in switched off


def import_profile(path):
    """A profile file from elsewhere (an export) -> stored under its file name (not made active).
    Only known settings and valid bindings are taken. Bindings that run a command, start a program or type text
    (IMPORT_OFF) come in switched off: a file from someone else must not run anything until the person has looked
    at it and switched it on. Returns (the profile name, how many were switched off)."""
    raw = _raw(Path(path))
    if not raw:
        raise ValueError("not a unhindered profile (or unreadable): %s" % path)
    prof = {k: v for k, v in raw.items() if k in PROFILE and isinstance(v, type(PROFILE[k]))
            or (k in PROFILE and isinstance(PROFILE[k], float) and isinstance(v, int))}
    name = safe_name(Path(path).stem)
    binds = clean(raw.get("bindings", default_bindings()))
    off = 0
    for b in binds:
        if b.get("action") in IMPORT_OFF and b.get("enabled", True):
            b["enabled"] = False
            off += 1
    _write(profile_path(name), {**PROFILE, **prof, "bindings": binds}, PROFILE_HEADER)
    return name, off


def delete_profile(name):
    """Remove a stored profile (not the active one)."""
    if safe_name(name) != _read(CONFIG, APP)["profile"]:
        profile_path(name).unlink(missing_ok=True)


HISTORY_EVERY_S = 600       # a calibration replaced: its copy kept in the history at most this often per file (a
                            # calibration being refined by clicks is saved many times)
CAL_HEADER = "# written by unhindered --calibrate (degrees; edges relative to the centre; mouth_*: see mouthcal.py)\n"


def history_dir():
    return CONFIG.parent / "calibration-history"


def archive(path, every_s=HISTORY_EVERY_S):
    """Before a calibration file is replaced: a copy in config_dir/calibration-history/<date-time>-<name> (never
    removed by the app; small files). Not again within every_s of the last copy of that file."""
    path = Path(path)
    if not path.exists():
        return None
    folder = history_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tag = path.parent.name + "-" + path.name if path.parent != CONFIG.parent else path.name
    last = sorted(folder.glob("*-" + tag))
    if last:                                    # (when copied: from its name; copy2 keeps the file's own time)
        try:
            if time.time() - time.mktime(time.strptime(last[-1].name[:15], "%Y%m%d-%H%M%S")) < every_s:
                return None
        except ValueError:
            pass
    dest = folder / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), tag))
    shutil.copy2(path, dest)
    return dest


def camera_calibration(camera):
    """The head calibration kept for a main camera (calibrations/camera<N>.toml)."""
    return CONFIG.parent / "calibrations" / ("camera%s.toml" % camera)


def save_calibration(cal, camera=None):
    """Save; the calibration before it is kept (calibration.toml.prev) for "Restore the previous calibration", and in
    the history. Also kept for the main camera (camera None: the one set now), so switching cameras brings back each
    camera's own calibration."""
    if CALIBRATION.exists():
        shutil.copy2(CALIBRATION, CALIBRATION.with_name("calibration.toml.prev"))
        archive(CALIBRATION)
    _write(CALIBRATION, cal, CAL_HEADER)
    camera = _read(CONFIG, APP)["camera"] if camera is None else camera
    _write(camera_calibration(camera), cal, CAL_HEADER)


def switch_camera_calibration(old, new):
    """The main camera changed: the calibration in use is kept for the old camera, and the new camera's own one (if
    it has one) is used. -> True when the new camera had its own."""
    if CALIBRATION.exists():
        cal = load_calibration()
        _write(camera_calibration(old), cal, CAL_HEADER)
    mine = camera_calibration(new)
    if not mine.exists():
        return False
    archive(CALIBRATION)
    if CALIBRATION.exists():
        shutil.copy2(CALIBRATION, CALIBRATION.with_name("calibration.toml.prev"))
    _write(CALIBRATION, _read(mine, DEFAULT_CAL), CAL_HEADER)
    return True


def restore_calibration():
    """Swap the calibration with the previous one (so pressing it twice undoes it). False if there is none."""
    prev = CALIBRATION.with_name("calibration.toml.prev")
    if not prev.exists():
        return False
    tmp = CALIBRATION.with_name("calibration.toml.swap")
    if CALIBRATION.exists():
        CALIBRATION.replace(tmp)
    prev.replace(CALIBRATION)
    if tmp.exists():
        tmp.replace(prev)
    return True
