"""Entry point of the packaged app (PyInstaller): the app itself, or the hand worker when started with --hand-worker
(a packaged app has one program file, so the worker is the same program with that first argument).

A packaged Windows app has no console: an error at start would vanish. So a failed start is written to
unhindered-crash.log in the log folder and, on Windows, also shown in a message box."""
import multiprocessing
import re
import sys
import traceback


def _report(text):
    try:
        from unhindered.system import cache_dir
        d = cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "unhindered-crash.log").write_text(text, encoding="utf-8")
    except Exception:
        pass
    if sys.platform.startswith("win"):
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text[-1500:], "Unhindered could not start", 0x10)
    elif sys.stderr is not None:
        sys.stderr.write(text)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    tracker = re.fullmatch(r"from multiprocessing\.resource_tracker import main;\s*main\((\d+)\)", sys.argv[2]) \
        if len(sys.argv) > 2 and sys.argv[1] == "-c" else None
    if tracker:
        # Python's shared-memory resource tracker starts "python -c <exactly this>"; packaged, that is this program.
        # Only that one command is taken (never other code given on the command line)
        from multiprocessing.resource_tracker import main as resource_tracker
        resource_tracker(int(tracker.group(1)))
    elif len(sys.argv) > 1 and sys.argv[1] == "--hand-worker":
        from unhindered.handworker import main
        main(sys.argv[2:])
    elif len(sys.argv) > 1 and sys.argv[1] == "--clean-mic":
        from unhindered.cleanmic import main
        main(sys.argv[2:])
    elif len(sys.argv) > 2 and sys.argv[1] == "--benchmark-part":
        from unhindered.benchmark import run_part
        run_part(sys.argv[2])
    elif len(sys.argv) > 1 and sys.argv[1] == "--speech-module":
        from unhindered.speechmodule import main
        main()
    else:
        try:
            from unhindered.cli import main
            code = main()
        except SystemExit as e:
            code = e.code
            if isinstance(code, str) and sys.stderr is None:      # e.g. the network lock refused: say why
                _report(code)
                code = 1
        except BaseException:
            _report(traceback.format_exc())
            code = 1
        sys.exit(code)
