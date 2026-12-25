"""Switches and pedals read directly from their own input device (Linux /dev/input/eventN): their presses reach the
app on X11 and on Wayland alike (Wayland gives keys only to the program in front), without taking the keyboard from
the window in front (a screen reader would read that window again at every press), and the device can be kept from
the desktop so a pedal does not also type.

Only devices the person picks are read, and never a full keyboard (that would be a key logger). Reading a device
needs permission once: a rule for exactly that device (its vendor and product number) gives the person at the
screen access to it (udev TAG uaccess), set up with the system's password prompt. Nothing that is read is kept or
logged: only which of its keys are down, for the bound triggers."""
import os
import re
import select
import struct
import threading
import time

EV_KEY = 1
EVIOCGRAB = 0x40044590              # keep a device's presses from everything else (the desktop: no typing)
EVENT = struct.Struct("llHHi")      # struct input_event: time (2 longs), type, code, value
KEYBOARD_KEYS = range(16, 26)       # Q .. P: a device that has them all is a keyboard (never offered)
RULES = "/etc/udev/rules.d/71-unhindered-switch-%04x-%04x.rules"


class Device:
    def __init__(self, name, vendor, product, phys, event, keys):
        self.name, self.vendor, self.product, self.phys, self.event, self.keys = name, vendor, product, phys, event, keys

    @property
    def path(self):
        return "/dev/input/" + self.event

    @property
    def keyboard(self):
        return all(k in self.keys for k in KEYBOARD_KEYS)

    @property
    def identity(self):
        """What is stored to find it again (its event number can change after a restart or replug)."""
        return "%04x:%04x:%s" % (self.vendor, self.product, self.name)

    def readable(self):
        return os.access(self.path, os.R_OK)

    def __repr__(self):
        return "Device(%r, %s, %s)" % (self.name, self.identity, self.event)


def _keys(bitmap):
    """The key codes in /proc's KEY= bitmap (words of 64 bits, the highest first)."""
    words = bitmap.split()
    out = set()
    for i, word in enumerate(reversed(words)):
        value = int(word, 16)
        for bit in range(64):
            if value >> bit & 1:
                out.add(i * 64 + bit)
    return out


def devices(text=None):
    """Input devices with keys and an event node, from /proc/bus/input/devices: [Device]."""
    if text is None:
        try:
            with open("/proc/bus/input/devices") as f:
                text = f.read()
        except OSError:
            return []
    out = []
    for block in text.strip().split("\n\n"):
        info = dict(re.findall(r"^[A-Z]: (\w+)=(.*)$", block, re.M))
        ids = dict(re.findall(r"(Vendor|Product)=([0-9a-fA-F]+)", block))
        name = re.search(r'^N: Name="(.*)"$', block, re.M)
        event = re.search(r"\bevent\d+\b", info.get("Handlers", ""))
        if not name or not event or "KEY" not in info:
            continue
        out.append(Device(name.group(1), int(ids.get("Vendor", "0"), 16), int(ids.get("Product", "0"), 16),
                          info.get("Phys", ""), event.group(), _keys(info["KEY"])))
    return out


def offered(devs=None):
    """The devices a person can pick: with keyboard-style keys (what a trigger can bind), not a full keyboard, not
    the computer's own buttons, not a mouse."""
    devs = devices() if devs is None else devs
    return [d for d in devs if not d.keyboard and d.vendor and d.name not in ("Power Button", "Sleep Button")
            and any(k < 0x100 for k in d.keys)]     # (keyboard-style keys: a mouse's buttons alone cannot be bound)


def find(identity, devs=None):
    devs = devices() if devs is None else devs
    return next((d for d in devs if d.identity == identity), None)


def rule(dev):
    """The udev rule giving the person at the screen access to exactly this device: its vendor, product AND name
    (one USB receiver often has a full keyboard beside its media keys under the same numbers: that one stays
    closed). Characters udev reads as a pattern or a quote become "?" (any one character)."""
    name = "".join("?" if ch in '*?[]"\\' or not ch.isprintable() else ch for ch in dev.name)
    return ('SUBSYSTEM=="input", KERNEL=="event*", ATTRS{id/vendor}=="%04x", ATTRS{id/product}=="%04x", '
            'ATTRS{name}=="%s", TAG+="uaccess"' % (dev.vendor, dev.product, name))


def setup_script(dev):
    import shlex
    path = RULES % (dev.vendor, dev.product)
    return ("printf '%%s\\n' %s > %s && udevadm control --reload && udevadm trigger --subsystem-match=input "
            "--action=change") % (shlex.quote(rule(dev)), path)


def setup_command(dev):
    """With the system's password prompt, through the user's service manager (the app's network lock sets
    no_new_privs: pkexec cannot run from inside it)."""
    from .launch import PASS_ENV
    env = ["--setenv=%s=%s" % (k, os.environ[k]) for k in PASS_ENV if os.environ.get(k)]
    return ["systemd-run", "--user", "--wait", "--pipe", "--quiet", "--collect", *env, "--",
            "pkexec", "/bin/sh", "-c", setup_script(dev)]


def manual_command(dev):
    import shlex
    return "sudo sh -c %s" % shlex.quote(setup_script(dev))


class SwitchReader:
    """Reads one device in its own thread: which keys are down, and presses since the last look (a quick tap of a
    switch may be shorter than a camera frame). take: the device's presses reach nothing else."""

    def __init__(self, path, take=True, opener=os.open):
        self.path = path
        self.fd = opener(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))     # (Linux; checks elsewhere)
        self.taken = False
        if take:
            try:
                import fcntl
                fcntl.ioctl(self.fd, EVIOCGRAB, 1)
                self.taken = True
            except OSError:
                pass                            # (another program has it: still read)
        self.down, self.tapped = set(), set()
        self.presses = []                       # (time, code) of the last presses (Record in the binding editor)
        self.logged = set()
        # presses of keys no binding uses are passed on to the desktop (a headset's Next track still reaches the music
        # player): pass_on(code, value) sends them (the runner's virtual keyboard); keep = the codes bindings use
        # (None = keep every key: while the binding editor records, or before the engine said)
        self.pass_on, self.keep, self.passed = None, None, set()
        self.lock = threading.Lock()
        self.running = True
        self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        size = EVENT.size
        while self.running:
            try:
                ready, _, _ = select.select([self.fd], [], [], 0.2)
                if not ready:
                    continue
                data = os.read(self.fd, size * 64)
            except (OSError, ValueError) as e:      # (unplugged)
                self.error = str(e)
                break
            if not data:
                break
            for k in range(0, len(data) - size + 1, size):
                _, _, kind, code, value = EVENT.unpack_from(data, k)
                if kind != EV_KEY:
                    continue
                self._pass(code, value)
                with self.lock:
                    if value == 1:
                        self.down.add(code)
                        self.tapped.add(code)
                        self.presses = (self.presses + [(time.monotonic(), code)])[-8:]
                        if code not in self.logged:     # (once per key: shows that the device's presses arrive)
                            self.logged.add(code)
                            print("unhindered: switch device %s: key %d pressed" % (self.path, code), flush=True)
                    elif value == 0:
                        self.down.discard(code)
        self.running = False

    def _pass(self, code, value):
        """A key no binding uses goes on to the desktop; its release (and repeats) follow it even if a binding
        took the key meanwhile."""
        send, keep = self.pass_on, self.keep
        if send is None:
            return
        if value == 1:
            if keep is None or code in keep:
                return
            self.passed.add(code)
        elif code not in self.passed:
            return
        elif value == 0:
            self.passed.discard(code)
        try:
            send(code, value)
        except OSError:
            pass

    def pressed_since(self, t):
        """Keys pressed on this device since time t (monotonic), oldest first."""
        with self.lock:
            return [c for at, c in self.presses if at >= t]

    def keys_down(self, codes):
        with self.lock:
            got = (self.down | self.tapped) & set(codes)
            self.tapped -= set(codes)
        return got

    def close(self):
        self.running = False
        self.thread.join(1.0)
        try:
            os.close(self.fd)
        except OSError:
            pass
