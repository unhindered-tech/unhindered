"""Privacy guard: nothing in this process may reach the network.

Two layers, installed before anything else is imported:
1. The operating system: Linux: seccomp, no new internet sockets (IPv4, IPv6, raw packets, io_uring) at all, also
   not from native code. Windows: a Windows Firewall rule that blocks this program's outgoing traffic (made by the
   installer), proven at every start: a connection to 192.0.2.1 (a documentation address, never routed) must be
   refused by Windows at once, or the app does not start. Needed because MediaPipe's native library has Google
   usage logging built in (Clearcut, play.googleapis.com) that otherwise connects by itself; verify-privacy.sh
   caught it. On Linux the one UDP socket for OpenTrack output is made before the lock and only sends to 127.0.0.1.
2. Python: connect/sendto/getaddrinfo refuse anything but loopback, with a clear error.
Unix sockets (X11, PipeWire) stay allowed; they do not leave the machine.
"""
import ctypes
import errno
import ipaddress
import platform
import socket
import struct
import sys

udp_socket = None       # the only internet socket this process can have (OpenTrack output)

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_sendto = socket.socket.sendto
_real_getaddrinfo = socket.getaddrinfo


class NetworkBlocked(OSError):
    pass


def _local(host):
    if host in ("localhost", "", None):
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False                       # a host name: would need DNS, so not local


def _check(sock, address):
    if sock.family == getattr(socket, "AF_UNIX", None):   # (Windows Python has no AF_UNIX)
        return
    host = address[0] if isinstance(address, tuple) else address
    if not _local(host):
        raise NetworkBlocked("unhindered: network access to %r blocked (local only)" % (host,))


def _connect(self, address):
    _check(self, address)
    return _real_connect(self, address)


def _connect_ex(self, address):
    _check(self, address)
    return _real_connect_ex(self, address)


def _sendto(self, data, *args):
    _check(self, args[-1])
    return _real_sendto(self, data, *args)


def _getaddrinfo(host, *args, **kwargs):
    if not _local(host if isinstance(host, str) else None):
        raise NetworkBlocked("unhindered: name lookup of %r blocked (local only)" % (host,))
    return _real_getaddrinfo(host, *args, **kwargs)


def _seccomp_lock():
    """No new AF_INET/AF_INET6/AF_PACKET sockets and no io_uring for this process and all threads
    started after this (MediaPipe's threads included). Returns EACCES instead."""
    if platform.machine() != "x86_64":
        raise RuntimeError("seccomp filter is written for x86_64 only")
    LD, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06
    ALLOW, DENY = 0x7FFF0000, 0x00050000 | 13          # SECCOMP_RET_ALLOW, SECCOMP_RET_ERRNO|EACCES
    prog = [
        (LD, 0, 0, 4),                                  # 0  arch
        (JEQ, 0, 9, 0xC000003E),                        # 1  not x86_64 (32-bit calls through int 0x80) -> deny
        (LD, 0, 0, 0),                                  # 2  syscall number
        (JGE, 7, 0, 0x40000000),                        # 3  x32 ABI -> deny
        (JEQ, 6, 0, 425),                               # 4  io_uring_setup -> deny
        (JEQ, 0, 4, 41),                                # 5  socket(): check domain, else allow
        (LD, 0, 0, 16),                                 # 6  args[0] = domain
        (JEQ, 3, 0, 2),                                 # 7  AF_INET -> deny
        (JEQ, 2, 0, 10),                                # 8  AF_INET6 -> deny
        (JEQ, 1, 0, 17),                                # 9  AF_PACKET -> deny
        (RET, 0, 0, ALLOW),                             # 10
        (RET, 0, 0, DENY),                              # 11
    ]
    buf = ctypes.create_string_buffer(b"".join(struct.pack("<HBBI", *i) for i in prog))
    fprog = struct.pack("<HxxxxxxQ", len(prog), ctypes.addressof(buf))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_ulong]
    if libc.prctl(38, 1, None, 0, 0) != 0:              # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS failed")
    if libc.prctl(22, 2, fprog, 0, 0) != 0:             # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise OSError(ctypes.get_errno(), "seccomp filter failed")


def install_child():
    """In a helper process started by unhindered (hand worker): the kernel lock is inherited from the
    parent (seccomp survives fork/exec), so only the Python-level checks are added; locking again is
    harmless and covers a child started some other way. Windows: the same program, so the same firewall rule; it is
    checked again. Refuses like install() where there is no lock."""
    _refuse_without_lock()
    if _platform() == "windows":
        _windows_lock()
    else:
        try:
            _seccomp_lock()
        except OSError:
            pass
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.socket.sendto = _sendto
    socket.getaddrinfo = _getaddrinfo


class NoLock(RuntimeError):
    """This operating system has no network lock yet: unhindered does not start without it (privacy first)."""


def _platform():
    from .system import PLATFORM
    return PLATFORM


def available():
    """Whether this system has a network lock (Linux: seccomp; Windows: the firewall rule; not macOS yet)."""
    return _platform() in ("linux", "windows")


def _refuse_without_lock():
    # MediaPipe's native code phones home (see the top of this file); macOS needs its own lock first (an app
    # sandbox), proven like verify-privacy.sh
    if not available():
        raise NoLock("unhindered: the network lock that keeps MediaPipe from phoning home does not exist on %s yet; "
                     "unhindered does not start without it." % _platform())


RULE = "Unhindered: no internet"       # the Windows Firewall rule's name (the installer makes it)
RULE_SOURCE = "Unhindered (from source): no internet"     # running from source (ownpython.py: its own interpreter)
PROBE = ("192.0.2.1", 9)                # TEST-NET-1 (RFC 5737): reserved for documentation, never routed


def program_path():
    """The program file of this process (the firewall rule names it). From source on Windows that is the Python
    interpreter itself (a venv's python.exe only starts it)."""
    if sys.platform.startswith("win"):
        buf = ctypes.create_unicode_buffer(32768)
        ctypes.WinDLL("kernel32").GetModuleFileNameW(None, buf, len(buf))
        return buf.value
    return sys.executable


def _windows_lock():
    """Prove that Windows blocks this program's internet traffic: a connection to a never-routed address must be
    refused at once with "access forbidden" (WSAEACCES, what a firewall block rule gives). Otherwise: NoLock."""
    if not sys.platform.startswith("win"):
        raise NoLock("unhindered: the Windows network lock needs Windows")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    try:
        _real_connect(s, PROBE)
        why = "a test connection was not blocked"
    except OSError as e:
        if getattr(e, "winerror", None) == 10013 or e.errno == errno.EACCES:
            return
        why = "a test connection was not blocked (%s)" % (e.strerror or e)
    finally:
        s.close()
    raise NoLock('unhindered: Windows does not block this program\'s internet access (%s), so it does not start '
                 '(privacy first: MediaPipe would try to contact Google). The installer sets this up; or, as '
                 'administrator:\n  netsh advfirewall firewall add rule name="%s" dir=out action=block enable=yes '
                 'program="%s"\n(and the Windows Firewall must be on).' % (
                     why, RULE if getattr(sys, "frozen", False) else RULE_SOURCE, program_path()))


def install():
    global udp_socket
    _refuse_without_lock()
    udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if _platform() == "windows":
        _windows_lock()
    else:
        _seccomp_lock()
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.socket.sendto = _sendto
    socket.getaddrinfo = _getaddrinfo
