"""The input/output parts per operating system (Linux first; the wiring for Windows and macOS is in place, to be
filled in and tested on those systems). Linux uses the code in outputs.py, hotkey.py, magnifier.py,
ui/app.py and netguard.py itself; on other systems those modules take their parts from here (system.backend()).
Each part has the same interface as the Linux one; the stubs say which system API to use and raise
NotSupported until built and tested on that system.
"""
import importlib


class NotSupported(RuntimeError):
    pass


def load(platform):
    return importlib.import_module("%s.%s" % (__name__, platform))
