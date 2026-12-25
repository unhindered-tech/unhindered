"""unhindered: webcam head tracking -> mouse or OpenTrack UDP, all on this machine.

Modes: screen (desktop: head points at a spot on the screen), joystick (games: head off-centre keeps
turning), direct (head turn = mouse movement). Bindings (per profile) turn mouth, tilt, face and hand
gestures into clicks, keys and more; the default: mouth open = left mouse button.
End: on/off (joystick/direct: turning on re-centres). Face lost: no movement.
Calibrate once with --calibrate. Settings: ~/.config/unhindered/ (config.toml + profiles/); options here win.
"""
from . import netguard

import argparse             # noqa: E402
import os                   # noqa: E402
import sys                  # noqa: E402
import time                 # noqa: E402

from .config import (CALIBRATION, CONFIG, DEFAULTS, active_profile_path, load_calibration,  # noqa: E402
                     load_config, save_calibration)
from .system import app_dir, cache_dir, data_dir, is_unhindered, runtime_dir

HERE = app_dir()
PIDFILE = runtime_dir() / "unhindered.pid"
STATEFILE = runtime_dir() / "unhindered.state"      # "on"/"off", shown in the settings window
LIVEFILE = runtime_dir() / "unhindered.live.json"   # live head values for the settings window
CLICKLOG = data_dir() / "clicks.csv"   # see log_click()
LOG = cache_dir() / "unhindered.log"
_toggle = []                                    # SIGUSR1 (settings window On/Off button)


def settings(argv):
    cfg = load_config()
    p = argparse.ArgumentParser(prog="unhindered", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int)
    p.add_argument("--output", choices=["mouse", "udp", "both"])
    p.add_argument("--mode", choices=["screen", "joystick", "direct"])
    p.add_argument("--calibrate", action="store_true", help="look at centre/left/right/top/bottom, press End each time")
    p.add_argument("--direct-gain", dest="direct_gain", type=float, help="mouse-like mode speed")
    p.add_argument("--port", type=int)
    p.add_argument("--preview", action="store_true", help="show the camera image with the tracked face")
    p.add_argument("--show", action="store_true", help="print the head angles")
    p.add_argument("--trace", metavar="FILE", help="write per-frame values (pose, mouth, compensation, "
                   "freeze/drag) to a CSV file, for debugging")
    p.add_argument("--collect", nargs="?", const="guided", choices=["guided", "follow", "split", "chain", "dots", "face"],
                   help="guided recording of face data (no images) to improve the app, saved under "
                   "~/.local/share/unhindered/sessions; follow: your eyes follow a circle your head moves; split: head and eyes on different targets")
    p.add_argument("--gesture-test", dest="gesture_test", action="store_true",
                   help="try-out: shows which hand gesture is recognised (no keys sent)")
    p.add_argument("--gaze-test", dest="gaze_test", action="store_true", help="try-out: eye + head "
                   "tracking shown as dots on a full-screen window (the mouse is not touched)")
    p.add_argument("--game", choices=["pong", "pong-side", "bricks", "pop"], help="small head-controlled games, "
                   "recorded as training data like --collect (the mouse is not touched)")
    p.add_argument("--learn-clicks", dest="learn_clicks", action="store_true", help="learn how your head "
                   "moves when you click (mouth) from the recordings (pop, --collect); no camera needed")
    p.add_argument("--learn-face", dest="learn_face", nargs="?", const="latest", metavar="SESSION",
                   help="fit the face gestures to you from a face recording (default: the latest); no camera needed")
    p.add_argument("--note", help="--collect: how you sit, light etc. (stored with the recording)")
    p.add_argument("--stop", action="store_true", help="stop the running unhindered and exit")
    p.add_argument("--benchmark", nargs="?", const="-", metavar="FILE", help="measure what this computer can run "
                   "and print advice (FILE: also write it there, with the measurements as JSON beside it)")
    p.add_argument("--settings", action="store_true", help="open the app (also the default without options)")
    p.add_argument("--headless", action="store_true", help="track without the app window (End = on/off)")
    p.add_argument("--test-mode", dest="test_mode", action=argparse.BooleanOptionalAction, default=True,
                   help="app: show the Test page (default on)")
    p.add_argument("--training-mode", dest="training_mode", action=argparse.BooleanOptionalAction, default=True,
                   help="app: show the Training page (data collection; default on)")
    p.add_argument("--include-minigames", "--minigames", dest="include_minigames", action=argparse.BooleanOptionalAction,
                   default=None, help="app: show the Minigames page (games that can collect data; default on, "
                   "unless hidden in General)")
    p.add_argument("--tray", action="store_true", default=None,      # (None when absent: "tray" is also a setting,
                   help="app: start hidden (icon in the panel), e.g. at login")   # False would count as given)
    p.add_argument("--posture", help="--collect/--game: how you sit (JSON from the app's posture prompt), stored with the recording")
    p.add_argument("--no-record", dest="record", action="store_false", help="--game: play without saving data")
    args = p.parse_args(argv)
    cfg.update({k: v for k, v in vars(args).items() if v is not None and k in DEFAULTS})
    overrides = {k: v for k, v in vars(args).items() if v is not None and k in DEFAULTS}
    return cfg, args, overrides


def replace_running(stop_only=False):
    """Starting again (e.g. after changing settings) replaces an instance that is still running."""
    try:
        old = int(PIDFILE.read_text())
        if is_unhindered(old):
            os.kill(old, 15)
            time.sleep(1.0)
    except (OSError, ValueError):
        pass
    if stop_only:
        PIDFILE.unlink(missing_ok=True)
        return
    PIDFILE.write_text(str(os.getpid()))


WINDOW = "unhindered (local only)"
_window_made = False


def draw_preview(tracker, pose, lines, colour=(0, 255, 0)):
    import cv2
    if tracker.frame is None:
        return
    img = tracker.frame.copy()
    h, w = img.shape[:2]
    for lm in tracker.landmarks or []:
        cv2.circle(img, (int(lm.x * w), int(lm.y * h)), 1, (0, 255, 0), -1)
    img = cv2.flip(img, 1)                          # mirror, like looking in a mirror
    if pose is None:
        lines = ["no face"] + list(lines)
    for i, text in enumerate(lines):
        cv2.putText(img, text, (10, 25 + 24 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
        cv2.putText(img, text, (10, 25 + 24 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
    global _window_made
    if not _window_made:                            # Qt: asking about a window that is not there fails
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE | cv2.WINDOW_GUI_NORMAL)   # no toolbar
        _window_made = True
    cv2.imshow(WINDOW, img)
    cv2.waitKey(1)


def calibrate(tracker, keys):
    """Full-screen calibration (Tk), End = confirm each step; the steps and checks are in
    calibration.py (the app has its own window for the same steps)."""
    from .calibration import Calibration
    from .overlay import Overlay
    c = Calibration()
    print("Calibration: point your head at each mark and press End; details on the screen.", flush=True)
    overlay = Overlay()
    shown = None
    while not c.done:
        pose = tracker.read()
        c.feed(*((pose.yaw, pose.pitch, tracker.mouth, pose.roll) if pose is not None else (None,) * 4), tracker.eye_v)
        where, title, lines = c.screen()
        overlay.show(where, title, lines + ["", "mouth %.2f" % c.mouth_now()],
                     c.msg if c.face else "no face: is the camera uncovered?")
        if title != shown:
            print(" " + title, flush=True)
            shown = title
        if keys.pressed():
            line = c.confirm()
            print("   " + (line or c.msg), flush=True)
    overlay.close()
    got = c.result(load_calibration())
    save_calibration(got)
    print("Saved %s: left %+.1f, right %+.1f, up %+.1f, down %+.1f degrees" % (
        CALIBRATION, got["left"], got["right"], got["up"], got["down"]), flush=True)


def log_click(c, mode, cal):
    """One mouth opening in real use -> a line in CLICKLOG, for --learn-clicks. Numbers only:
    head pose (before mouth/tilt correction, after eye correction) just before the mouth opened and
    at its widest, the openness there, and the calibrated centre at the time."""
    new = not CLICKLOG.exists()
    CLICKLOG.parent.mkdir(parents=True, exist_ok=True)
    with open(CLICKLOG, "a") as f:
        if new:
            f.write("time,mode,yaw0,pitch0,open_peak,yaw_peak,pitch_peak,seconds,clicked,centre_yaw,centre_pitch\n")
        f.write("%.1f,%s,%.3f,%.3f,%.3f,%.3f,%.3f,%.2f,%d,%s,%s\n" % (
            time.time(), mode, *c["before"], c["peak"], *c["at_peak"], c["t_end"] - c["t0"], c["clicked"],
            cal["centre_yaw"], cal["centre_pitch"]))

def _need_face_model():
    """Stop with a clear message when the face model cannot run on this processor (tried apart first, only on a
    processor without AVX: older MediaPipe ended the program there with "illegal instruction")."""
    from .system import FACE_MODEL_FAILS, cpu_has_avx
    if cpu_has_avx() is False:
        from .benchmark import face_model_runs
        if not face_model_runs():
            raise SystemExit("unhindered: " + FACE_MODEL_FAILS)


def _lock(netguard):
    """The network lock, or a clear refusal on systems that do not have it yet (privacy first)."""
    try:
        netguard.install()
    except netguard.NoLock as e:
        raise SystemExit(str(e))        # (printed, exit code 1; the packaged Windows app shows it in a message box)


APP_OPTIONS = ("tray",)         # options of the app itself: given, they still mean the app (not the headless loop)


def opens_app(args, overrides):
    """Whether this start opens the app (else the headless loop or a tool). A setting given on the command line
    (--mode, --camera ...) means headless; --tray is the app's own (start hidden: "Start with the computer"), which
    had started the headless loop at login instead: no window, no panel icon."""
    given = {k for k in overrides if k not in APP_OPTIONS}
    return bool(args.settings) or not (
        args.headless or given or args.stop or args.calibrate or args.collect or args.gaze_test or args.game
        or args.gesture_test or args.learn_clicks or args.learn_face or args.show or args.preview or args.trace
        or args.benchmark)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    from .ownpython import relaunch
    relaunch("unhindered", argv)            # Windows from source: under its own interpreter (the firewall rule's)
    from .system import migrate
    for line in migrate():                  # the former name's folders, once (before any setting is read)
        print("unhindered:", line)
    cfg, args, overrides = settings(argv)
    if opens_app(args, overrides):
        _lock(netguard)     # the app runs the tracker itself
        from .ui.app import run
        run(args, HERE)
        return
    _lock(netguard)         # before MediaPipe/OpenCV are imported: no network except this machine
    if args.stop:
        from PySide6.QtCore import QCoreApplication
        from .ui.app import _already_running
        QCoreApplication.instance() or QCoreApplication([])
        if _already_running(b"quit"):          # the app (also when its tracker is stopped)
            print("unhindered: asked the app to quit")
        replace_running(stop_only=True)
        print("unhindered: stopped")
        return
    if args.benchmark:
        from . import benchmark
        res = benchmark.measure(progress=lambda name: print("unhindered: measuring", name, flush=True))
        words = benchmark.text(res)
        print(words)
        if args.benchmark != "-":
            import json
            from pathlib import Path
            Path(args.benchmark).write_text(words + "\n", encoding="utf-8")
            Path(args.benchmark + ".json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        return
    if args.learn_clicks:
        from .clicklearn import run
        run()
        return
    if args.learn_face:
        from .facemodel import learn
        print(learn(None if args.learn_face == "latest" else args.learn_face))
        return
    if args.collect or args.gaze_test or args.game or args.gesture_test:
        try:
            pid = int(PIDFILE.read_text())
            if pid != os.getpid() and is_unhindered(pid):
                print("unhindered: the tracker is running and uses the camera; stop it first"
                      " (menu: Unhindered stop), then try again")
                return
        except (OSError, ValueError):
            pass
        from . import collect
        if args.posture:
            import json
            collect.POSTURE = json.loads(args.posture)
        collect.RECORD = args.record
        _need_face_model()
        from .tracker import Tracker
        tracker = Tracker(HERE / "models" / "face_landmarker.task", camera=cfg["camera"])
        try:
            if args.gesture_test:
                from .gestures import run_test
                run_test(tracker, HERE / "models" / "gesture_recognizer.task")
            elif args.game:
                from .games import run
                run(tracker, args.game, args.note or "", HERE)
            elif args.collect == "follow":
                from .collect_follow import run
                run(tracker, args.note or "", HERE)
            elif args.collect == "face":
                from .collect_face import run
                run(tracker, args.note or "", HERE)
            elif args.collect == "dots":
                from .collect_dots import run
                run(tracker, args.note or "", HERE)
            elif args.collect == "chain":
                from .collect_chain import run
                run(tracker, args.note or "", HERE)
            elif args.collect == "split":
                from .collect_split import run
                run(tracker, args.note or "", HERE)
            elif args.collect:
                from .collect import run
                run(tracker, args.note or "", HERE)
            else:
                from .gazetest import run
                run(tracker)
        finally:
            tracker.close()
        return
    replace_running()
    from .engine import Engine
    from .hotkey import Hotkey
    from .outputs import MouseOutput, UdpOutput
    _need_face_model()
    from .tracker import Tracker

    tracker = Tracker(HERE / "models" / "face_landmarker.task", camera=cfg["camera"])
    keys = Hotkey(cfg["hotkey"])
    if args.calibrate:
        try:
            calibrate(tracker, keys)
        finally:
            tracker.close()
        return
    if hasattr(keys, "close"):
        keys.close()
    keys = Hotkey("none")                       # (from here the on/off key is a binding: Key:end -> Tracking on/off)
    cal = load_calibration()
    mouse = MouseOutput(cfg, cal) if cfg["output"] in ("mouse", "both") else None
    udp = UdpOutput(cfg["port"]) if cfg["output"] in ("udp", "both") else None
    trace = None
    if args.trace:
        trace = open(args.trace, "w", buffering=1)
        trace.write("t,pose_yaw,pose_pitch,mouth_raw,mouth,comp_yaw,comp_pitch,rel_yaw,rel_pitch,"
                    "frozen,dragging,drag_dist,pointer_x,pointer_y,eye_v\n")
    engine = Engine(cfg, cal, tracker, mouse, udp, HERE / "models", keys, trace, log_click)
    import json
    import signal
    if hasattr(signal, "SIGUSR1"):             # (not on Windows)
        signal.signal(signal.SIGUSR1, lambda *a: _toggle.append(1))
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))      # Stop: still release keys/button below
    STATEFILE.write_text("on")
    stamp, next_check, next_live = None, 0.0, 0.0
    print("unhindered: camera %d -> %s%s, profile %s. %s = on/off.%s" % (
        cfg["camera"], cfg["output"], " (%s)" % cfg["mode"] if mouse else "", cfg["profile"], cfg["hotkey"],
        "" if CALIBRATION.exists() else " Not calibrated yet: run unhindered --calibrate."), flush=True)
    try:
        while True:
            now = time.monotonic()
            if now >= next_check:                   # settings window changed something?
                next_check = now + 0.5
                s = tuple(f.stat().st_mtime if f.exists() else 0 for f in (CONFIG, active_profile_path(), CALIBRATION))
                if stamp is not None and s != stamp:
                    engine.configure({**load_config(), **overrides}, load_calibration())
                    print("\nunhindered: settings reloaded (profile %s)" % engine.cfg["profile"], flush=True)
                stamp = s
            key = keys.pressed()
            if key or _toggle:
                _toggle.clear()
                engine.set_on(not engine.on)
                STATEFILE.write_text("on" if engine.on else "off")
                print("unhindered:", "on" if engine.on else "off", "(key)" if key else "(button)", flush=True)
            engine.step()
            rel = engine.rel
            if args.show and rel is not None:
                print("\ryaw %+6.1f  pitch %+6.1f  roll %+6.1f  mouth %.2f " % (
                    rel.yaw, rel.pitch, rel.roll, engine.mouth), end="", flush=True)
            if now >= next_live:                    # live values for the settings window, 10x/s
                next_live = now + 0.1
                tmp = LIVEFILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(engine.live(), default=float))   # MediaPipe gives numpy float32
                tmp.replace(LIVEFILE)
            if args.preview:
                lines = ["%s  %s" % (engine.cfg["mode"], "ON" if engine.on else "OFF (End)")]
                if rel is not None:
                    lines.append("yaw %+5.1f  pitch %+5.1f" % (rel.yaw, rel.pitch))
                    lines.append("roll %+5.1f  mouth %.2f  %s" % (rel.roll, engine.mouth, " ".join(sorted(engine.triggers))))
                draw_preview(tracker, engine.pose, lines, (0, 255, 0) if engine.on else (0, 0, 255))
    except KeyboardInterrupt:
        pass
    finally:
        engine.close()
        tracker.close()
        STATEFILE.unlink(missing_ok=True)
        LIVEFILE.unlink(missing_ok=True)
