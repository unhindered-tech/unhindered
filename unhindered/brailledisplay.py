"""A real braille display, through BRLTTY (Linux: the brltty package; Windows: BRLTTY for Windows) and its
interface for programs, BrlAPI. What is shown is the same braille as the strip on the screen (braille.py: liblouis
with the chosen table, contracted if chosen), written as dots; the display's own keys move through a text longer
than the display (forward / back, line up / down, home).

BrlAPI's protocol (version 8, as defined in BRLTTY's Programs/brlapi_protocol.h and brlapi_client.c) is spoken here
directly, over BRLTTY's local connection: a Unix socket on Linux (in $XDG_RUNTIME_DIR/brltty, /run/BrlAPI or the
older /var/lib/BrlAPI), the named pipe \\\\.\\pipe\\BrlAPI<n> on Windows. So no client library is loaded: BRLTTY
for Windows ships only 32-bit libraries, which a 64-bit program cannot load. Never the network (BrlAPI's TCP form is
not used). Nothing is stored or logged."""
import os
import struct
import sys
import threading
import time

KEY_TYPE_MASK, KEY_TYPE_CMD = 0xE0000000, 0x20000000
KEY_CMD_BLK_MASK, KEY_CMD_ARG_MASK = 0x1FFF0000, 0xFFFF
FWINLT, FWINRT, LNUP, LNDN, HOME, TOP, BOT = 0x17, 0x18, 0x01, 0x02, 0x1D, 0x09, 0x0A
ROUTE = 0x10000
VERSION = 8
P_VERSION, P_AUTH, P_SIZE, P_TTY, P_LEAVE, P_KEY, P_WRITE = (ord(c) for c in "vastLkw")
P_ACK, P_ERROR, P_EXCEPTION = ord("A"), ord("e"), ord("E")
AUTH_NONE, AUTH_KEY = ord("N"), ord("K")
WF_AND, WF_OR = 0x08, 0x10
SOCKET_DIRS = ("/run/BrlAPI", "/var/lib/BrlAPI")         # (BRLTTY 6.7+ / older; a session's own BRLTTY first)
KEY_FILES = ("/etc/brlapi.key",)
WAIT_S = 3.0                                    # an answer from BRLTTY takes at most this long
ERRORS = {1: "not enough memory", 2: "the display is already taken", 3: "invalid parameter",
          4: "invalid instruction", 6: "unknown instruction", 10: "BRLTTY has no braille display",
          11: "the braille display was disconnected", 15: "not allowed (authorization)", 16: "BRLTTY's version is too old"}


class Unavailable(Exception):
    pass


class _Link:
    """BRLTTY's local connection: send(bytes), and recv(n, timeout) -> bytes ("" = nothing yet; Unavailable when
    closed). Windows' pipe is opened without overlapped I/O, so reading only what is there (PeekNamedPipe) keeps a
    read from blocking a write."""

    def __init__(self, name):
        self.name = name
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateFileW.restype = wintypes.HANDLE
            k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            for f in (k.ReadFile, k.WriteFile):
                f.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                              ctypes.c_void_p]
            k.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            self.k, self.ct, self.wt = k, ctypes, wintypes
            h = k.CreateFileW("\\\\.\\pipe\\BrlAPI" + name, 0xC0000000, 3, None, 3, 0, None)
            if h in (None, wintypes.HANDLE(-1).value):
                raise Unavailable("BRLTTY is not running")
            self.h, self.sock = h, None
        else:
            import socket
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            dirs = ((runtime + "/brltty",) if runtime else ()) + SOCKET_DIRS
            for d in dirs:
                try:
                    self.sock.connect(os.path.join(d, name))
                    return
                except OSError:
                    continue
            self.sock.close()
            raise Unavailable("BRLTTY is not running")

    def send(self, data):
        if self.sock is not None:
            try:
                self.sock.sendall(data)
            except OSError as e:
                raise Unavailable(str(e))
            return
        done = self.wt.DWORD()
        if not self.k.WriteFile(self.h, data, len(data), self.ct.byref(done), None):
            raise Unavailable("BRLTTY closed the connection")

    def recv(self, n, timeout):
        if self.sock is not None:
            import select
            if not select.select([self.sock], [], [], timeout)[0]:
                return b""
            try:
                data = self.sock.recv(n)
            except OSError as e:
                raise Unavailable(str(e))
            if not data:
                raise Unavailable("BRLTTY closed the connection")
            return data
        end = time.monotonic() + timeout
        avail = self.wt.DWORD()
        while True:
            if not self.k.PeekNamedPipe(self.h, None, 0, None, self.ct.byref(avail), None):
                raise Unavailable("BRLTTY closed the connection")
            if avail.value:
                break
            if time.monotonic() >= end:
                return b""
            time.sleep(0.02)
        buf = self.ct.create_string_buffer(min(n, avail.value))
        got = self.wt.DWORD()
        if not self.k.ReadFile(self.h, buf, len(buf), self.ct.byref(got), None):
            raise Unavailable("BRLTTY closed the connection")
        return buf.raw[:got.value]

    def close(self):
        if self.sock is not None:
            self.sock.close()
        else:
            self.k.CloseHandle(self.h)


class Connection:
    """BrlAPI's packets: a header (size, type: big-endian 32-bit numbers), then the content."""

    def __init__(self, host=None, auth=None):
        name = (host or ":0").rpartition(":")
        if name[0] not in ("", "localhost") and name[1]:
            raise Unavailable("only BRLTTY on this computer is used")
        self.link = _Link(name[2] or "0")
        self._buf = b""
        self._send_lock = threading.Lock()
        try:
            self._handshake(auth)
        except Exception:
            self.link.close()
            raise

    def send(self, kind, data=b""):
        with self._send_lock:
            self.link.send(struct.pack(">II", len(data), kind) + data)

    def packet(self, timeout):
        """The next packet -> (type, content), or None when none came within timeout."""
        end = time.monotonic() + timeout
        while True:
            if len(self._buf) >= 8:
                size, kind = struct.unpack(">II", self._buf[:8])
                if len(self._buf) >= 8 + size:
                    data, self._buf = self._buf[8:8 + size], self._buf[8 + size:]
                    return kind, data
            left = end - time.monotonic()
            if left <= 0:
                return None
            self._buf += self.link.recv(65536, left)

    def wait(self, want, timeout=WAIT_S):
        """The answer of type want (keys arriving meanwhile are kept for later); a BRLTTY error -> Unavailable."""
        end = time.monotonic() + timeout
        while True:
            got = self.packet(max(0.0, end - time.monotonic()))
            if got is None:
                raise Unavailable("BRLTTY did not answer")
            kind, data = got
            if kind == want:
                return data
            if kind in (P_ERROR, P_EXCEPTION):
                code = struct.unpack(">I", data[:4])[0] if len(data) >= 4 else 0
                raise Unavailable(ERRORS.get(code, "BRLTTY refused (error %d)" % code))

    def _handshake(self, auth):
        server = struct.unpack(">I", self.wait(P_VERSION)[:4])[0]
        if server < VERSION:
            raise Unavailable(ERRORS[16])
        self.send(P_VERSION, struct.pack(">I", VERSION))
        offered = self.wait(P_AUTH)
        kinds = [struct.unpack(">I", offered[i:i + 4])[0] for i in range(0, len(offered) - 3, 4)]
        for kind in kinds:
            if kind == AUTH_NONE:
                return
            if kind == AUTH_KEY:
                key = _key(auth)
                if key is None:
                    continue
                self.send(P_AUTH, struct.pack(">I", AUTH_KEY) + key)
                try:
                    self.wait(P_ACK)
                    return
                except Unavailable:
                    continue
        raise Unavailable(ERRORS[15] + ": BRLTTY's key file (brlapi.key) could not be read")


def _key(auth):
    """The BrlAPI key from a key file ("keyfile:<path>", else BRLTTY's usual places), or None."""
    paths = [auth[len("keyfile:"):]] if auth and auth.startswith("keyfile:") else []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            if base:
                paths += [os.path.join(base, d, "etc", "brlapi.key") for d in ("BRLTTY", "brltty")]
    paths += list(KEY_FILES)
    for p in paths:
        try:
            with open(p, "rb") as f:
                return f.read(1024)
        except OSError:
            continue
    return None


def installed():
    """Whether BRLTTY is installed (Linux: the brltty program; Windows: BRLTTY for Windows in Program Files)."""
    if sys.platform != "win32":
        import shutil
        return shutil.which("brltty") is not None or os.path.exists("/usr/bin/brltty")
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and any(os.path.isdir(os.path.join(base, d)) for d in ("BRLTTY", "brltty")):
            return True
    return False


class Display:
    """One connection to BRLTTY. show(cells) writes a line of braille (Unicode braille cells) and keeps the rest for
    panning with the display's keys; routed(i) is called when a cursor-routing key above cell i is pressed."""

    def __init__(self, host=None, auth=None, lib=None):
        self.host, self.auth = host, auth
        self.width = self.height = 0
        self.cells, self.offset = "", 0
        self.error = None
        self.routed = None
        self.routed_at = None
        self._lock = threading.Lock()
        self._open = False
        self._keys = None
        self._conn = None

    def open(self):
        """Connect and take the display (as a program on the current screen). -> True, else False and self.error."""
        try:
            conn = Connection(self.host, self.auth)
        except Unavailable as e:
            self.error = str(e)
            return False
        try:
            conn.send(P_SIZE)
            w, h = struct.unpack(">II", conn.wait(P_SIZE)[:8])
            if not w:
                raise Unavailable(ERRORS[10])
            # take the display for the screen in use (as libbrlapi does from WINDOWPATH / XDG_VTNR), no driver keys
            ttys = [int(t) for t in (os.environ.get("WINDOWPATH") or os.environ.get("XDG_VTNR") or "").split(":")
                    if t.isdigit()]
            conn.send(P_TTY, struct.pack(">I%dI" % len(ttys), len(ttys), *ttys) + b"\0")
            conn.wait(P_ACK)
        except Unavailable as e:
            self.error = str(e)
            conn.link.close()
            return False
        self._conn = conn
        self.error = None
        self.width, self.height = w, max(1, h)
        self._open = True
        self._keys = threading.Thread(target=self._read_keys, name="braille keys", daemon=True)
        self._keys.start()
        return True

    def close(self):
        with self._lock:
            if not self._open:
                return
            self._open = False
            try:
                self._conn.send(P_LEAVE)
            except Unavailable:
                pass
            finally:
                self._conn.link.close()         # (ends the key reader)

    def show(self, cells, at=None):
        """cells: Unicode braille (U+2800..U+28FF; other characters: blank). From the start, or from the part that
        holds cell at (a cursor)."""
        self.cells = cells
        self.offset = (at // self.width) * self.width if at and self.width else 0
        self._write()

    def _write(self):
        with self._lock:
            if not self._open:
                return
            size = self.width * self.height
            part = self.cells[self.offset:self.offset + size].ljust(size, "\u2800")
            dots = bytes((ord(c) - 0x2800) & 0xFF if "\u2800" <= c <= "\u28ff" else 0 for c in part)
            try:                                # (no text: dots only; AND 0 then OR the dots = exactly these dots)
                self._conn.send(P_WRITE, struct.pack(">I", WF_AND | WF_OR) + bytes(size) + dots)
            except Unavailable as e:
                self.error = str(e)

    def pan(self, way):
        """Move through a text longer than the display: +1 forward, -1 back, 0 to the start. -> whether it moved."""
        if way == 0:
            new = 0
        elif way < 0:
            if self.offset <= 0:
                return False
            new = max(0, self.offset - self.width)
        else:
            new = self.offset + way * self.width
            if way > 0 and self.width:          # (forward: start after the last blank cell shown, a word not cut)
                shown = self.cells[self.offset:self.offset + self.width]
                cut = shown.rfind("\u2800")
                if 0 < cut < self.width - 1 and self.offset + self.width < len(self.cells):
                    new = self.offset + cut + 1
        if new < 0 or new >= max(len(self.cells), 1):
            return False
        self.offset = new
        self._write()
        return True

    def _read_keys(self):
        conn = self._conn
        while self._open:
            try:
                got = conn.packet(0.5)
            except Unavailable as e:
                if self._open:
                    self.error = str(e)
                    self._open = False
                return
            if got and got[0] == P_KEY and len(got[1]) >= 8:
                hi, lo = struct.unpack(">II", got[1][:8])
                self.key(hi << 32 | lo)

    def key(self, code):
        """A key of the display (BrlAPI key code): panning, routing."""
        if code & KEY_TYPE_MASK != KEY_TYPE_CMD:
            return
        block, arg = code & KEY_CMD_BLK_MASK, code & KEY_CMD_ARG_MASK
        if block == ROUTE:
            if self.routed is not None:
                self.routed(self.offset + arg)
            return
        command = code & 0xFFFF if not block else None
        if command in (FWINRT, LNDN):
            self.pan(1)
        elif command in (FWINLT, LNUP):
            self.pan(-1)
        elif command in (HOME, TOP):
            self.pan(0)


def host_default():
    """BRLTTY's own address (None = its default); UNHINDERED_BRLAPI_HOST for a separate BRLTTY (checks)."""
    return os.environ.get("UNHINDERED_BRLAPI_HOST") or None
