"""Constants and helpers the app window and its parts (typingtools, readingtools, sessiontools) share."""


COPY_WAIT_MS = 800          # read aloud: at most this long for the program to copy (usually it is at once)


PASTE_WAIT_MS = 500         # dictation: time for the program to paste before the clipboard is put back


REFOCUS_MS = 250            # dictation: time for the window it started in to get the keyboard back


NEW_KEYBOARD_MS = 500       # a new virtual keyboard: time for the desktop to add it (keys sent sooner are lost)


UNIT_WAIT_MS, UNIT_KEY_MS, UNIT_MOST_KEYS = 150, 30, 400


CURSOR_ACTIONS = ("read_from_cursor", "read_unit", "explore")   # (need the text-cursor watcher)


EXPLORE_FRAME_MS = 4000


EXPLORE_BACK_MS = 300        # (after a list window closes: the program it was over comes back in front first)       # (exploring: how long the frame around the element stays)    # (reading by unit: after the moving keys went out)


LIGHT_REFRESH_S = 0.4      # reading from the cursor: the highlighted sentence's place asked again this often (a moved window)


FULL_CHECK_S = 1.0                      # word suggestions: whether the program in front is full screen, asked this often


FIX_KEYS_S = 0.05                       # autocorrect: about this long per key it sends (its own keys are not an undo)


FIX_SETTLE_S = 0.3                      # ... and this much more


UNDO_S = 10                             # ... Backspace this soon after a correction may put the word back


UNDO_CHECK_MS = 120                     # ... looked at this long after the Backspace (the program applies it first)


LATE_REPORT_MS = 250                    # a typed letter the program did not report by then: the keyboard's word is used


MY_WORDS = "my-words.json"              # the person's own words (opt in), in the config folder


RECENT_WORDS = 12                       # words typed kept (in memory) to tell their language


def level_bar(rms, cells=10):
    """Loudness as a bar of cells: from about -60 dB (empty) to -10 dB (full)."""
    import math
    db = 20 * math.log10(max(rms, 1e-9))
    n = max(0, min(cells, round((db + 60) / 50 * cells)))
    return "▮" * n + "▯" * (cells - n)


def save_clipboard():
    """What is on the clipboard, every format (text, formatted text, pictures, files), as {format: bytes}; None when
    empty. Kept as plain bytes: a Qt clipboard object handed back to Qt and still held here was freed twice when
    the app quit (a crash)."""
    from PySide6.QtGui import QGuiApplication
    md = QGuiApplication.clipboard().mimeData()
    if md is None or not md.formats():
        return None
    return {f: bytes(md.data(f)) for f in md.formats()}


_ON_CLIPBOARD = []


def restore_clipboard(saved):
    """Put back what save_clipboard() kept (None: the clipboard was empty)."""
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QGuiApplication
    cb = QGuiApplication.clipboard()
    if not saved:
        cb.clear()
        return
    md = QMimeData()
    for f, data in saved.items():
        md.setData(f, data)
    _ON_CLIPBOARD[:] = [md]                     # (held while on the clipboard; Window.quit empties it first)
    cb.setMimeData(md)


# Typing echo modes (app key echo_typing) -> what is said: "letters" = each letter and each word, as before.
ECHO_SAYS = {"words": ("words",), "letters": ("letters", "words"), "chars": ("letters",)}


ECHO_MODES = tuple(ECHO_SAYS)
