"""Windows: MediaPipe's usage reports to Google, and the person's choice to block them with the hosts file.

MediaPipe's native code sends usage reports ("Clearcut" logging) to play.googleapis.com. On Linux the network lock
stops it inside our own process (no internet socket can be made, so not even the name is looked up). On Windows the
firewall rule stops the connection, but the name is looked up by Windows' own DNS service, so the DNS server still
learns that this computer runs MediaPipe. A line in the hosts file pointing the name nowhere stops the lookup too.
It works for every program on the computer, so the person decides; the app never changes the file by itself.

What a report holds (seen in a Windows test computer, letting it through to Google once):
the platform, the exact Python version, which models (face, hands), start-up time, frames handled and time per frame
per 30 s, the computer's clock; and through the connection itself the public IP address. No pictures, face points,
names, device IDs or files. Google's answer only says when to send the next batch (after 15 minutes)."""
import base64
import os
import subprocess

HOST = "play.googleapis.com"
MARK = "# Unhindered: blocks MediaPipe usage reports to Google"  # (no quote: it goes into PowerShell '...')
LINE = "0.0.0.0 %s %s" % (HOST, MARK)

POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                          "powershell.exe")     # by its full path: never one found earlier on the search path


def hosts_path():
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "drivers", "etc", "hosts")


def blocked(text):
    """Does this hosts file text send the name nowhere (our line, or one the person wrote themselves)?"""
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if len(words) >= 2 and HOST in (w.lower() for w in words[1:]) and words[0] in ("0.0.0.0", "127.0.0.1", "::1",
                                                                                      "::"):
            return True
    return False


def ours(text):
    """Is our own line in this hosts file text (the only line Unhindered ever removes)?"""
    return MARK in text


def own_line():
    """ours() of the hosts file (None: it cannot be read)."""
    try:
        with open(hosts_path(), encoding="utf-8", errors="replace") as f:
            return ours(f.read())
    except OSError:
        return None


def with_block(text):
    """The text with our line added (unchanged when the name is already blocked)."""
    if blocked(text):
        return text
    return text + ("" if not text or text.endswith("\n") else "\r\n") + LINE + "\r\n"


def without_block(text):
    """The text without our line (a line the person wrote themselves stays)."""
    return "".join(line for line in text.splitlines(keepends=True) if MARK not in line)


def state():
    """True (blocked), False (not), None (the hosts file cannot be read)."""
    try:
        with open(hosts_path(), encoding="utf-8", errors="replace") as f:
            return blocked(f.read())
    except OSError:
        return None


def script(block):
    """The PowerShell lines that add or remove our line (run as administrator), then forget cached lookups. The hosts
    file can be in use for a moment (the DNS service, a virus scanner): writing it then can fail after it was
    emptied, so a copy is kept first, every step stops at its first error and is tried again, and an emptied file
    gets the copy back. Nothing is written when there is nothing to change."""
    if block:
        change = "if (-not (Select-String -LiteralPath $p -Pattern $m -SimpleMatch -Quiet)) { " \
                 "Add-Content -LiteralPath $p -Value '%s' -Encoding ASCII }" % LINE
    else:
        change = "if (Select-String -LiteralPath $p -Pattern $m -SimpleMatch -Quiet) { " \
                 "$keep = @(Get-Content -LiteralPath $p | Where-Object { $_ -notlike ('*' + $m + '*') }); " \
                 "Set-Content -LiteralPath $p -Value $keep -Encoding ASCII }"
    again = "for ($i = 0; $i -lt 20; $i++) { try { %s; break } catch { Start-Sleep -Milliseconds 300 } }"
    return "; ".join([
        "$ErrorActionPreference = 'Stop'", "$p = Join-Path $env:SystemRoot 'System32\\drivers\\etc\\hosts'",
        "$m = '%s'" % MARK, "$b = $p + '.unhindered-copy'", "$made = $false",
        # (an emptied file left by an earlier failed run gets its copy back first; a copy is made once, never of an
        # emptied file)
        again % ("if ((Test-Path -LiteralPath $b) -and (Get-Item -LiteralPath $p).Length -eq 0 -and "
                 "(Get-Item -LiteralPath $b).Length -gt 0) { Copy-Item -LiteralPath $b -Destination $p -Force }; "
                 "if (-not $made) { Copy-Item -LiteralPath $p -Destination $b -Force; $made = $true }; " + change),
        again % ("if ((Get-Item -LiteralPath $p).Length -eq 0 -and (Get-Item -LiteralPath $b).Length -gt 0) { "
                 "Copy-Item -LiteralPath $b -Destination $p -Force }; "
                 "if ((Get-Item -LiteralPath $p).Length -gt 0) { Remove-Item -LiteralPath $b -Force }"),
        "ipconfig /flushdns | Out-Null"])


def command(block):
    """The command that asks Windows for administrator rights (its own prompt) and runs script(block)."""
    encoded = base64.b64encode(script(block).encode("utf-16-le")).decode()
    inner = "-NoProfile -EncodedCommand %s" % encoded
    return [POWERSHELL, "-NoProfile", "-Command",
            "Start-Process '%s' -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '%s'" % (POWERSHELL, inner)]


def _run(argv):
    subprocess.run(argv, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def apply(block, run=None):
    """Block (or allow again) with Windows' administrator prompt (saying no there changes nothing); -> the new state
    (None: unknown)."""
    try:
        (run or _run)(command(block))
    except (OSError, subprocess.SubprocessError):
        pass
    return state()
