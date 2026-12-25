"""Reads the Circuit Playground test program's lines (tools/circuitplayground/code.py) from its USB serial port and
shows them, or with --seconds N reads for N seconds and prints a summary (lines a second, ranges). Only reads: it
never sends anything to the board. Linux: /dev/ttyACM*; Windows: COMx (pass it as the port).

    .venv/bin/python tools/circuitplayground/read.py [--port /dev/ttyACM0] [--seconds 5]
"""
import argparse
import glob
import os
import sys
import time


def parse(line):
    """'U t=1.2 ax=0.1 ...' -> {"t": 1.2, "ax": 0.1, ..., "tc": "0000100"}; None for other lines."""
    if not line.startswith("U t="):
        return None
    out = {}
    for part in line[2:].split():
        key, _, value = part.partition("=")
        try:
            out[key] = value if key == "tc" else float(value)
        except ValueError:
            return None
    return out


def lines(port):
    """The board's lines, as they come (raw mode: no echo, no line editing)."""
    import termios
    fd = os.open(port, os.O_RDONLY | os.O_NOCTTY)
    attrs = termios.tcgetattr(fd)
    attrs[3] &= ~(termios.ICANON | termios.ECHO)
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    buf = b""
    try:
        while True:
            buf += os.read(fd, 512)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                yield line.decode(errors="replace").strip()
    finally:
        os.close(fd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=(sorted(glob.glob("/dev/ttyACM*")) or [""])[0])
    ap.add_argument("--seconds", type=float, default=0)
    a = ap.parse_args()
    if not a.port:
        sys.exit("no serial port found (is the board plugged in?)")
    got, start = [], time.monotonic()
    for line in lines(a.port):
        v = parse(line)
        if v is None:
            continue
        if not a.seconds:
            print(line)
            continue
        got.append(v)
        if time.monotonic() - start >= a.seconds:
            break
    if got:
        span = got[-1]["t"] - got[0]["t"]
        print("%d lines in %.1f s of the board's time (%.1f a second)" % (len(got), span, (len(got) - 1) / max(span, 1e-9)))
        for key in ("ax", "ay", "az", "light", "temp", "snd"):
            vals = [g[key] for g in got]
            print("  %-5s %8.2f .. %8.2f" % (key, min(vals), max(vals)))
        print("  taps %d, button a %d, button b %d, switch %s, touch pads seen %s" % (
            sum(g["tap"] for g in got), sum(g["a"] for g in got), sum(g["b"] for g in got),
            sorted({int(g["sw"]) for g in got}), "".join(
                "1" if any(g["tc"][i] == "1" for g in got) else "0" for i in range(7))))


if __name__ == "__main__":
    main()
