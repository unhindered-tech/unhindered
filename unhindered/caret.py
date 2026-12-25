"""Where the typing cursor (the caret) is, in any program: for the reading ruler, which can follow it.

Linux: the desktop's accessibility interface (AT-SPI, the one screen readers use) sends an event each time a text
caret moves (object:text-caret-moved: which object, the character offset; no text). Its place on the screen is then
asked with org.a11y.atspi.Text.GetCharacterExtents(offset, screen coordinates). That method takes an unsigned number,
which PySide's D-Bus cannot send, so the question goes through the system's dbus-send (2-6 ms), one at a time and
only for the newest move. Programs such as browsers and Qt programs only take part while the accessibility interface
is switched on (org.a11y.Status IsEnabled, as a screen reader does): it is switched on while the caret is followed
and put back as it was after; a browser started before may need a restart to take part.
Windows: the focused window's caret (GetGUIThreadInfo), asked a few times a second (programs that draw their own
caret, such as many browsers, do not report it there).

Only positions are used; nothing is logged or stored. Everything goes over local Unix sockets (no network)."""
import os
import re
import subprocess
import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .system import PLATFORM

EVENT = "object:text-caret-moved"
FOCUS = "object:state-changed:focused"     # (a field got the keyboard focus: Alt+Tab back, a click where the cursor was)
POLL_MS = 150           # Windows: how often the caret is asked


def parse_extents(text):
    """dbus-send --print-reply=literal output of GetCharacterExtents -> (x, y, w, h) or None."""
    parts = text.split()
    nums = [int(parts[i + 1]) for i in range(len(parts) - 1) if parts[i] == "int32"]
    return tuple(nums[:4]) if len(nums) >= 4 else None


class CaretWatcher(QObject):
    """moved(x, y, w, h): the caret's rectangle on the screen (desktop px), each time it moves."""
    moved = Signal(int, int, int, int)

    def __init__(self, run=subprocess.run):
        super().__init__()
        self.run = run                          # (replaceable in checks)
        self.error = None
        self.bus = self.address = None
        self.enabled_before = None              # not None: this watcher has the accessibility switch on (shared)
        self.latest = None                      # (service, path, offset): the newest move not asked yet
        self.lock = threading.Lock()
        self.worker = None
        self.timer = None
        self.last = None
        self.focus = None                       # (service, path) of the text field the cursor moved in last
        self.focused = None                     # (service, path) of what has the keyboard (any kind)
        self.last_item = self.last_rect = None  # the newest move and its rectangle (refresh asks it again)
        self.pids = {}                          # bus name -> process: this program's own fields are never asked

    # -- Linux: AT-SPI --------------------------------------------------------------------------------------------
    def start(self):
        """Start following; False (and self.error) when the caret cannot be followed on this system."""
        if PLATFORM == "windows":
            self.timer = QTimer(self, interval=POLL_MS)
            self.timer.timeout.connect(self._poll_windows)
            self.timer.start()
            return True
        if PLATFORM != "linux":
            self.error = "not on this system"
            return False
        from PySide6.QtDBus import QDBusConnection, QDBusMessage
        session = QDBusConnection.sessionBus()
        reply = session.call(QDBusMessage.createMethodCall("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus",
                                                           "GetAddress"), timeout=2000)
        if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
            self.error = "the desktop's accessibility interface (AT-SPI) is not running"
            return False
        self.address = str(reply.arguments()[0])
        self.bus = QDBusConnection.connectToBus(self.address, "unhindered-caret")   # (one, kept for the run: see stop)
        if not self.bus.isConnected():
            self.error = "could not connect to the accessibility interface"
            return False
        self._switch_accessibility(True)
        for event in (EVENT, FOCUS):
            msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                "org.a11y.atspi.Registry", "RegisterEvent")
            msg.setArguments([event])
            self.bus.call(msg, timeout=2000)
        from PySide6.QtCore import SLOT
        self.bus.connect("", "", "org.a11y.atspi.Event.Object", "StateChanged", self, SLOT("_state(QDBusMessage)"))
        if not self.bus.connect("", "", "org.a11y.atspi.Event.Object", "TextCaretMoved", self,
                                SLOT("_event(QDBusMessage)")):
            self.error = "could not listen to the accessibility interface"
            self.stop()
            return False
        return True

    def _switch_accessibility(self, on):
        """org.a11y.Status IsEnabled on the session bus: on while any watcher follows (remembering what it was), back
        when the last one stops (the reading ruler and reading from the cursor may each have one)."""
        global _users, _enabled_before
        if on:
            if self.enabled_before is not None:
                return
            self.enabled_before = True                  # (this watcher counts as a user)
            _users += 1
            if _users > 1:
                return
            was = _status()
            if was is False:
                _enabled_before = False
                _set_status(True)
            else:
                _enabled_before = None
        else:
            if self.enabled_before is None:
                return
            self.enabled_before = None
            _users = max(_users - 1, 0)
            if _users == 0 and _enabled_before is not None:
                _set_status(_enabled_before)
                _enabled_before = None

    def range_boxes(self, start, end):
        """The screen rectangles (x, y, w, h) of text[start:end] in the field the cursor moved in last, line by line
        like a selection: its first line from where it starts, its last line up to where it ends, full lines in
        between. [] when unknown. (The positions need an unsigned argument: dbus-send, as for the cursor.)"""
        if self.bus is None or self.focus is None or end <= start:
            return []
        service, path = self.focus

        def ask(method, *args):
            name = method if "." in method else "org.a11y.atspi.Text." + method
            try:
                r = self.run(["dbus-send", "--bus=" + self.address, "--print-reply=literal", "--dest=" + service,
                              path, name] + list(args), capture_output=True, text=True, timeout=1)
            except (OSError, subprocess.SubprocessError):
                return None
            return parse_extents(r.stdout) if r.returncode == 0 else None
        box = ask("GetRangeExtents", "int32:%d" % start, "int32:%d" % end, "uint32:0")
        first = ask("GetCharacterExtents", "int32:%d" % start, "uint32:0")
        last = ask("GetCharacterExtents", "int32:%d" % (end - 1), "uint32:0")
        if not box or not first or not last or box[2] <= 0 or box[3] <= 0:
            return []
        bx, by, bw, bh = box
        if abs(first[1] - last[1]) < max(first[3], 1) / 2:       # one line
            out = [(first[0], first[1], last[0] + last[2] - first[0], max(first[3], last[3]))]
        else:
            out = [(first[0], first[1], bx + bw - first[0], first[3])]      # the first line, to the right edge
            mid_top, mid_bottom = first[1] + first[3], last[1]
            if mid_bottom - mid_top > 1:
                out.append((bx, mid_top, bw, mid_bottom - mid_top))        # full lines between
            out.append((bx, last[1], last[0] + last[2] - bx, last[3]))      # the last line, from the left edge
        view = ask("org.a11y.atspi.Component.GetExtents", "uint32:0")      # the field's own visible part: a line
        return clip_boxes(out, view) if view else out                     # going on out of view stays inside it

    def caret_offset(self):
        """Where the text cursor is now in the field typed in (None: not known)."""
        from PySide6.QtDBus import QDBusMessage
        if self.bus is None or self.focus is None:
            return None
        msg = QDBusMessage.createMethodCall(*self.focus, "org.freedesktop.DBus.Properties", "Get")
        msg.setArguments(["org.a11y.atspi.Text", "CaretOffset"])
        reply = self.bus.call(msg, timeout=500)
        got = reply.arguments()[0] if reply.type() == QDBusMessage.ReplyMessage and reply.arguments() else None
        got = got.variant() if hasattr(got, "variant") else got
        return got if isinstance(got, int) else None

    def text_at_caret(self):
        """(the text of the field the cursor moved in last, the cursor's place in it), or None (no cursor seen yet,
        or the program no longer answers). Only plain integers go back and forth: Qt's D-Bus can call these."""
        if self.bus is None or self.focus is None:
            return None
        from PySide6.QtDBus import QDBusMessage
        service, path = self.focus

        def call(interface, name, *args):
            msg = QDBusMessage.createMethodCall(service, path, interface, name)
            if args:
                msg.setArguments(list(args))
            reply = self.bus.call(msg, timeout=2000)
            if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
                return None
            got = reply.arguments()[0]
            return got.variant() if hasattr(got, "variant") else got
        caret = call("org.freedesktop.DBus.Properties", "Get", "org.a11y.atspi.Text", "CaretOffset")   # (a property)
        text = call("org.a11y.atspi.Text", "GetText", 0, -1)
        if not isinstance(caret, int) or not isinstance(text, str):
            return None
        return text, max(0, min(caret, len(text)))

    @Slot("QDBusMessage")
    def _state(self, m):
        """Something got the keyboard focus: from now on the field to read from (a cursor that was already in place
        sends no move). Something that is not a text field makes text_at_caret answer None, as it should."""
        args = m.arguments()
        if len(args) >= 2 and str(args[0]) == "focused" and int(args[1]) == 1:
            self.focus = None if self.own(m.service()) else (m.service(), m.path())
            self.focused = self.focus           # (the object that has the keyboard, kept apart from focus)

    def own(self, service):
        """Whether a bus name is this program (its own window has the focus): asking it over D-Bus from the
        window's thread would wait for itself until the time-out (seconds with the whole app frozen)."""
        return self.pid_of(service) == os.getpid()

    def pid_of(self, service):
        """The process id behind a bus name (None: unknown); asked once per name."""
        if service not in self.pids:
            from PySide6.QtDBus import QDBusMessage
            msg = QDBusMessage.createMethodCall("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                                "GetConnectionUnixProcessID")
            msg.setArguments([service])
            reply = self.bus.call(msg, timeout=1000) if self.bus is not None else None
            got = reply.arguments() if reply is not None and reply.type() == QDBusMessage.ReplyMessage else []
            self.pids[service] = int(got[0]) if got else None
        return self.pids[service]

    @Slot("QDBusMessage")
    def _event(self, m):
        args = m.arguments()
        if len(args) < 2:
            return
        if self.own(m.service()):               # (a field of this program: the reading ruler follows the pointer)
            self.focus = None
            return
        self.focus = (m.service(), m.path())    # (the field to read from: read_from_cursor)
        self.last_item = (m.service(), m.path(), int(args[1]))
        self._queue(self.last_item + (False,))

    def refresh(self):
        """Ask the last cursor's place again (its window may have moved or scrolled without the cursor moving);
        moved is sent only when the place changed."""
        if self.last_item is not None and self.address is not None:
            self._queue(self.last_item + (True,))

    def _queue(self, item):
        with self.lock:
            self.latest = item
            if self.worker is not None and self.worker.is_alive():
                return                          # (the running worker takes the newest next)
            self.worker = threading.Thread(target=self._ask, daemon=True)
            self.worker.start()

    def _ask(self):
        while True:
            with self.lock:
                item, self.latest = self.latest, None
            if item is None:
                return
            where, quiet = item[:3], len(item) > 3 and item[3]       # (service, path, offset[, asked again])
            rect = self.extents(*where)
            if rect is not None and not (quiet and rect == self.last_rect):
                self.last_rect = rect
                self.moved.emit(*rect)

    def extents(self, service, path, offset):
        """The caret's rectangle (screen px) at offset, or None. At the end of a text there is no character: the
        previous one's right edge is taken then."""
        for off, after in ((offset, False), (offset - 1, True)):
            if off < 0:
                continue
            try:
                r = self.run(["dbus-send", "--bus=" + self.address, "--print-reply=literal", "--dest=" + service,
                              path, "org.a11y.atspi.Text.GetCharacterExtents", "int32:%d" % off, "uint32:0"],
                             capture_output=True, text=True, timeout=1)
            except (OSError, subprocess.SubprocessError):
                return None
            rect = parse_extents(r.stdout) if r.returncode == 0 else None
            if rect is not None and (rect[2] > 0 or rect[3] > 0) and not (rect[0] <= 0 and rect[1] <= 0):
                x, y, w, h = rect
                return (x + w, y, 1, h) if after else (x, y, max(w, 1), h)
        return None

    # -- Windows -------------------------------------------------------------------------------------------------
    def _poll_windows(self):
        rect = windows_caret()
        if rect is not None and rect != self.last:
            self.last = rect
            self.moved.emit(*rect)

    def stop(self):
        if self.timer is not None:
            self.timer.stop()
            self.timer = None
        if self.bus is not None:
            from PySide6.QtDBus import QDBusMessage
            for event in (EVENT, FOCUS):
                msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                    "org.a11y.atspi.Registry", "DeregisterEvent")
                msg.setArguments([event])
                self.bus.call(msg, timeout=1000)
            from PySide6.QtCore import SLOT
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Object", "TextCaretMoved", self,
                                SLOT("_event(QDBusMessage)"))
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Object", "StateChanged", self,
                                SLOT("_state(QDBusMessage)"))
            self.bus = None             # (the connection stays: disconnectFromBus hung the next session bus call)
        self._switch_accessibility(False)


INSERT = "object:text-changed:insert"
WORD_END = re.compile(r"[\w'\u2019-]+$")
BEFORE = 100                # characters asked for before the cursor (the word being typed and the one before it)
MASKED = set("\u2022\u25cf*\u00b7\u2219")        # what a password field shows instead of the letters
ROLE_PASSWORD_TEXT = 40     # AT-SPI's role of a password field
ROLE_KEEP_S = 10            # a field's role is asked again after this long


class TypingEcho(CaretWatcher):
    """What is typed in any program, said back (Linux, the accessibility interface): word(w) when a word was finished
    (a space, punctuation or a new line typed after it), letter(c) for each letter or digit typed. Pastes (more than a
    few characters at once) are not said. Nothing is stored: each word is asked for once, said, and dropped."""
    word = Signal(str)
    letter = Signal(str)
    typing = Signal(str, int)                   # the word being typed so far and the cursor after it ("": none now)
    reports = Signal(object)                    # a program (its bus name) reported typing, password fields included
    typed = None                                # typed(ch): was it typed on the keyboard just now (keytyping); None:
                                                # cannot tell (no keyboard source), every reported insert counts
    keyboard_word = None                        # keyboard_word(): the word being typed as the keyboard saw it ("": not
                                                # known); right where the program's text shifts while it is read
    before = None                               # the text before the word being typed (None: not known)
    word_before = None                          # the text before the word last finished
    word_end = word_sep = None                  # ... the offset right after it, and the character that ended it

    def start(self):
        if PLATFORM != "linux":
            self.error = "not on this system yet"
            return False
        if not super().start():
            return False
        from PySide6.QtCore import SLOT
        from PySide6.QtDBus import QDBusMessage
        msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                            "org.a11y.atspi.Registry", "RegisterEvent")
        msg.setArguments([INSERT])
        self.bus.call(msg, timeout=2000)
        if not self.bus.connect("", "", "org.a11y.atspi.Event.Object", "TextChanged", self,
                                SLOT("_changed(QDBusMessage)")):
            self.error = "could not listen to the accessibility interface"
            self.stop()
            return False
        return True

    @Slot("QDBusMessage")
    def _changed(self, m):
        args = m.arguments()
        if len(args) < 4 or not str(args[0]).startswith("insert"):
            return
        data = args[3].variant() if hasattr(args[3], "variant") else args[3]
        if not isinstance(data, str) or not data or len(data) > 3:
            return                              # (a paste or a whole text set at once: not typing)
        if self.own(m.service()):
            return                              # (typed in this program's own fields: asking it would wait for itself)
        if self._elsewhere(m):
            return
        self.reports.emit(m.service())          # (it reports its typing: followed this way, which knows password fields)
        if self._secret(m, data):
            self.typing.emit("", -1)            # (a password field: nothing said, suggested or learned there)
            return
        if self.typed is not None and not all(self.typed(ch) for ch in data):
            return                              # (new text on a page, not typed: a chat answer streaming in)
        self.focus = (m.service(), m.path())
        offset = int(args[1])
        for k, ch in enumerate(data):
            if ch.isalnum():
                self.letter.emit(ch)
                continue
            if ch in "'\u2019-" and offset + k > 0:      # inside a word ("can't", "z'n", "e-mail"): part of it
                continue
            end = offset + k                    # a separator: the word before it is finished
            before = self._text(max(0, end - BEFORE), end)
            found = WORD_END.search(before or "")
            if found and any(c.isalpha() for c in found.group()):
                self.word_before = before[:found.start()]
                self.word_end, self.word_sep = end, ch      # (where it ends and what ended it: autocorrect)
                self.word.emit(found.group())
        end = offset + len(data)
        self.typed_at = (m.service(), m.path(), end)    # (a cursor report at this place is the typing's own)
        text = self._text(max(0, end - BEFORE), end)
        self.before = None if text is None else text
        if data[-1].isalnum() or data[-1] in "'\u2019":  # in a word: the word so far (word prediction)
            found = WORD_END.search(text or "")
            word = found.group() if found else ""
            if found:
                self.before = text[:found.start()]
            keys = self.keyboard_word() if self.keyboard_word is not None else ""
            if keys and not word.endswith(keys):
                # (a terminal where a program prints meanwhile: the place reported holds other text by the time it is
                # read, or a letter's report never came)
                if not (word and keys.startswith(word)):
                    self.before = None
                word = keys
            self.typing.emit(word, end)
        else:
            self.typing.emit("", end)           # (between words: what may come next)

    @Slot("QDBusMessage")
    def _event(self, m):
        """A cursor move elsewhere (clicked, arrow keys, another field) ends the word being typed. A report of the
        cursor where the typing left it is not a move, however late it comes: programs report it again (a pause in
        typing then emptied the suggestions before one could be picked, when only reports within 0.5 s counted)."""
        args = m.arguments()
        typed = getattr(self, "typed_at", None)
        if self._elsewhere(m):
            return
        if typed is not None and self.typed is not None and m.service() != typed[0]:
            return                              # (another program's cursor: a busy page in the background)
        if typed is not None and self.typed is not None:
            super()._event(m)                   # (with the keyboard followed, a real move comes with a key or a click:
            return                              # KeyTyping.other. A program printing in the same terminal moves the
                                                # reported cursor all the time: that must not end the word)
        if len(args) >= 2 and not (typed is not None and typed[0] == m.service() and abs(typed[2] - int(args[1])) <= 1):
            # (one character off is the same place: browsers report the cursor one further than the insert ended; the
            # object may differ: Chrome reports each key and cursor move of one field under a new object. A click or
            # Tab into another field hides the suggestions anyway: KeyTyping.other)
            if typed is not None:               # (why suggestions went away: places only, never text)
                print("unhindered: word suggestions ended: text cursor reported %s (typing at %s %s %d, report %s %s "
                      "%d)" % ("in another program" if typed[0] != m.service() else "at another place" + (
                               " in another object" if typed[1] != m.path() else ""), typed[0], typed[1][-12:], typed[2], m.service(),
                               m.path()[-12:], int(args[1])), flush=True)
                self.typed_at = None
            self.typing.emit("", -1)
        super()._event(m)

    def _secret(self, m, data):
        """A password field (its role, or letters shown masked): its typing is never followed."""
        if data and all(ch in MASKED for ch in data):
            return True
        if self.bus is None:
            return False
        import time as _time
        key, now = (m.service(), m.path()), _time.monotonic()
        roles = self.__dict__.setdefault("_roles", {})
        if key not in roles or now - roles[key][1] > ROLE_KEEP_S:
            from PySide6.QtDBus import QDBusMessage
            msg = QDBusMessage.createMethodCall(m.service(), m.path(), "org.a11y.atspi.Accessible", "GetRole")
            reply = self.bus.call(msg, timeout=500)
            got = reply.arguments()[0] if reply.type() == QDBusMessage.ReplyMessage and reply.arguments() else None
            if len(roles) > 256:
                roles.clear()
            roles[key] = (got, now)
        return roles[key][0] == ROLE_PASSWORD_TEXT

    def _elsewhere(self, m):
        """A report from another object of the program that has the keyboard: some programs show the same text twice
        (Xed's minimap) and report every key and cursor move for both; only the focused one says where its cursor is
        on the screen, and following both made the suggestions jump and vanish."""
        f = getattr(self, "focused", None)
        return f is not None and f[0] == m.service() and f[1] != m.path()

    def _text(self, start, end):
        from PySide6.QtDBus import QDBusMessage
        service, path = self.focus
        msg = QDBusMessage.createMethodCall(service, path, "org.a11y.atspi.Text", "GetText")
        msg.setArguments([start, end])
        reply = self.bus.call(msg, timeout=1000)
        got = reply.arguments()[0] if reply.type() == QDBusMessage.ReplyMessage and reply.arguments() else None
        return got if isinstance(got, str) else None

    def stop(self):
        if self.bus is not None:
            from PySide6.QtCore import SLOT
            from PySide6.QtDBus import QDBusMessage
            msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                "org.a11y.atspi.Registry", "DeregisterEvent")
            msg.setArguments([INSERT])
            self.bus.call(msg, timeout=1000)
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Object", "TextChanged", self,
                                SLOT("_changed(QDBusMessage)"))
        super().stop()


_users, _enabled_before = 0, None          # watchers that need the accessibility switch; its value before


def _props(name):
    from PySide6.QtDBus import QDBusMessage
    return QDBusMessage.createMethodCall("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", name)


def _status():
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    get = _props("Get")
    get.setArguments(["org.a11y.Status", "IsEnabled"])
    reply = QDBusConnection.sessionBus().call(get, timeout=2000)
    if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
        return None
    was = reply.arguments()[0]
    return bool(was.variant()) if hasattr(was, "variant") else bool(was)


def _set_status(value):
    from PySide6.QtDBus import QDBusConnection, QDBusVariant
    put = _props("Set")
    put.setArguments(["org.a11y.Status", "IsEnabled", QDBusVariant(value)])
    QDBusConnection.sessionBus().call(put, timeout=2000)


def sentence_start(text, at):
    """Where the sentence with position `at` begins (sentences.py); 0 when there is none."""
    from .sentences import span_at
    got = span_at(text, at)
    return got[0] if got else 0


def clip_boxes(boxes, view):
    """Boxes (x, y, w, h) cut to the visible area view (x, y, w, h); boxes fully outside it left out (the sandbox's
    editor: a long line scrolled sideways put the highlight over the window behind it)."""
    vx, vy, vw, vh = view
    out = []
    for x, y, w, h in boxes:
        x0, y0 = max(x, vx), max(y, vy)
        x1, y1 = min(x + w, vx + vw), min(y + h, vy + vh)
        if x1 > x0 and y1 > y0:
            out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def sentence_spans(text, start=0, longest=300):
    """[(start, end)] of the sentences of text from `start` on, as read aloud splits them (sentences.py; a very long one
    at a comma), so each can be followed on the screen while it is read."""
    from .sentences import spans
    out = []
    for a, b in spans(text):
        if b <= start:
            continue
        a = max(a, start)
        while b - a > longest:                  # (a very long sentence: at a comma near the middle, as speech.sentences)
            cut = max(text.rfind(c, a, a + longest) for c in ",;:")
            if cut <= a + 50:
                cut = text.rfind(" ", a, a + longest)
            cut = cut + 1 if cut > a + 50 else a + longest
            out.append((a, cut))
            a = cut
            while a < b and text[a].isspace():
                a += 1
        if text[a:b].strip():
            out.append((a, b))
    return out


def windows_caret():
    """The focused window's caret on the screen (x, y, w, h), or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                    ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    user32 = ctypes.windll.user32
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndCaret:
        return None
    r = info.rcCaret
    pt = wintypes.POINT(r.left, r.top)
    user32.ClientToScreen(info.hwndCaret, ctypes.byref(pt))
    return (pt.x, pt.y, max(r.right - r.left, 1), r.bottom - r.top)


WINDOW_EVENTS = ("window:activate", "window:deactivate")


class ActiveWindow(CaretWatcher):
    """The window in front, through the accessibility interface (for a profile per program where the desktop does
    not tell it otherwise: Wayland). front() = ((program name,), window title) or (None, "") while unknown. The title
    stays in memory only. Programs started before the accessibility interface was switched on may not take part."""

    def start(self):
        if PLATFORM != "linux":
            self.error = "not on this system"
            return False
        if not super().start():
            return False
        from PySide6.QtCore import SLOT
        from PySide6.QtDBus import QDBusMessage
        for event in WINDOW_EVENTS:
            msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                "org.a11y.atspi.Registry", "RegisterEvent")
            msg.setArguments([event])
            self.bus.call(msg, timeout=2000)
        self.bus.connect("", "", "org.a11y.atspi.Event.Window", "Activate", self, SLOT("_activated(QDBusMessage)"))
        self.bus.connect("", "", "org.a11y.atspi.Event.Window", "Deactivate", self,
                         SLOT("_deactivated(QDBusMessage)"))
        self.window = None                      # (service, path, program name, title)
        threading.Thread(target=self._seed, daemon=True).start()     # (the window already in front when started)
        return True

    def _seed(self):
        for service, path, program, title, active in atspi_windows(self.address, self.run, self._own_pid):
            if active and self.window is None:
                self.window = (service, path, program, title)

    def _own_pid(self, service):
        return self.pids.get(service) == os.getpid() if service in self.pids else False

    def windows(self):
        """The open windows as [((program,), title)], for picking one (Profiles page)."""
        return [((p,), t) for _, _, p, t, _ in atspi_windows(self.address, self.run, self._own_pid) if p]

    def _name(self, service, path):
        from PySide6.QtDBus import QDBusMessage
        msg = QDBusMessage.createMethodCall(service, path, "org.freedesktop.DBus.Properties", "Get")
        msg.setArguments(["org.a11y.atspi.Accessible", "Name"])
        reply = self.bus.call(msg, timeout=1000)
        if reply.type() != QDBusMessage.ReplyMessage or not reply.arguments():
            return ""
        got = reply.arguments()[0]
        got = got.variant() if hasattr(got, "variant") else got
        return got if isinstance(got, str) else ""

    @Slot("QDBusMessage")
    def _activated(self, m):
        service, path = m.service(), m.path()
        if self.own(service):
            self.window = None                  # (this program's own window: not one to switch for)
            return
        program = self._name(service, "/org/a11y/atspi/accessible/root").strip().lower()
        self.window = (service, path, program, self._name(service, path))

    @Slot("QDBusMessage")
    def _deactivated(self, m):
        if self.window is not None and self.window[:2] == (m.service(), m.path()):
            self.window = None

    def front(self):
        w = getattr(self, "window", None)
        return ((w[2],), w[3]) if w is not None and w[2] else (None, "")

    def stop(self):
        if self.bus is not None:
            from PySide6.QtCore import SLOT
            from PySide6.QtDBus import QDBusMessage
            for event in WINDOW_EVENTS:
                msg = QDBusMessage.createMethodCall("org.a11y.atspi.Registry", "/org/a11y/atspi/registry",
                                                    "org.a11y.atspi.Registry", "DeregisterEvent")
                msg.setArguments([event])
                self.bus.call(msg, timeout=1000)
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Window", "Activate", self,
                                SLOT("_activated(QDBusMessage)"))
            self.bus.disconnect("", "", "org.a11y.atspi.Event.Window", "Deactivate", self,
                                SLOT("_deactivated(QDBusMessage)"))
        super().stop()


ACTIVE_BIT = 1          # AT-SPI state "active" (bit 1 of the first state word): the window that has the keyboard


def atspi_windows(address, run=subprocess.run, skip_pid=None):
    """Every top-level window known to the accessibility interface: [(service, path, program, title, active)].
    Asked with dbus-send (PySide cannot read the structured answers); a few calls per program, so only now and then
    (when the watcher starts, the Profiles page's list)."""
    def call(dest, path, *method):
        try:
            r = run(["dbus-send", "--bus=" + address, "--print-reply", "--dest=" + dest, path] + list(method),
                    capture_output=True, text=True, timeout=1)
        except (OSError, subprocess.SubprocessError):
            return ""
        return r.stdout if r.returncode == 0 else ""

    def name(dest, path):
        got = re.search(r'variant\s+string\s+"(.*)"', call(dest, path, "org.freedesktop.DBus.Properties.Get",
                                                           "string:org.a11y.atspi.Accessible", "string:Name"))
        return got.group(1) if got else ""
    children = lambda dest, path: re.findall(           # noqa: E731
        r'string\s+"([^"]+)"\s+object path\s+"([^"]+)"', call(dest, path, "org.a11y.atspi.Accessible.GetChildren"))
    out = []
    for service, _ in children("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root"):
        if skip_pid is not None and skip_pid(service):
            continue
        program = name(service, "/org/a11y/atspi/accessible/root").strip().lower()
        for svc, path in children(service, "/org/a11y/atspi/accessible/root"):
            words = [int(x) for x in re.findall(r"uint32\s+(\d+)", call(svc, path, "org.a11y.atspi.Accessible.GetState"))]
            active = bool(words and words[0] >> ACTIVE_BIT & 1)
            out.append((svc, path, program, name(svc, path), active))
    return out


AtspiCaret, AtspiTyping = CaretWatcher, TypingEcho
if PLATFORM == "windows" and sys.platform == "win32":
    from .platforms.wincaret import CaretWatcher, TypingEcho    # noqa: E402, F401, F811
