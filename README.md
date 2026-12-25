# Unhindered (beta)

> **Beta** (version 0.9.0b1): the first public release, still being tested. Features may change and things may
> break; feedback is welcome.

Use your computer the way your body allows. Unhindered (formerly Headtracker) turns an ordinary webcam and
microphone into a mouse, keyboard and game controller: head movement points, face expressions and hand gestures
click and press keys, and sounds or spoken words trigger actions. It also helps with reading and writing: text read
aloud, word prediction and spelling help on its on-screen keyboard, and dictation into any program.

For people in full control of their body it makes gaming more fun; for people with a disability it can be a
digital wheelchair. It runs entirely on your own computer: no pictures, sound or text leave it, and the app is
locked out of the network (see Privacy). Free, open source (GPL v3), no ads, for Linux and Windows. What is new and what is known not to work yet:
[RELEASE-NOTES.md](RELEASE-NOTES.md).
Website: https://unhindered.tech

## Install

Step by step, with what Windows asks along the way and how to check the download: [INSTALL.md](INSTALL.md).

- **Linux** (Linux Mint 22 / Ubuntu 24.04 and newer, x86_64): `sudo apt install ./unhindered-linux-amd64.deb`.
  It installs to /opt/unhindered with menu entries, and gives the logged-in user the virtual mouse and keyboard
  (a udev rule for /dev/uinput) and the webcam for meetings (v4l2loopback). Cinnamon, MATE and Xfce (X11) are
  tested; on Wayland some parts cannot work, and the app says which (Features page).
- **Windows** 10 and 11 (64-bit): `unhindered-windows-setup.exe`. It adds a Windows Firewall rule that keeps
  Unhindered off the internet.
- **From source** (Linux): `./install-dev.sh` once (a .venv with uv, the models, a launcher and menu entries), then
  `unhindered`.

A processor with AVX is needed (most PCs since about 2011), and a webcam.

## Use

    unhindered                   # the app (menu: Unhindered)
    unhindered --tray            # the app, hidden in the panel (what "Start with the computer" uses)
    unhindered --headless        # tracking without a window
    unhindered --stop            # (menu: Unhindered stop)

The first start shows a short tour. The app is a window with a menu of pages; closing it keeps Unhindered running
in the panel. The settings search (Ctrl+F) finds any setting.

- **Live**: the camera picture, what is recognised now, and the first steps (calibrate, record your face once).
- **Bindings**: anything you do can do any action. Triggers: head movement, face expressions (kiss, smile, raised
  eyebrows, winks ...), open mouth, hand gestures, voice commands and sounds, keys, switches and pedals, printed
  markers, dwell; counted ("raise twice"), held, and in combinations ("A and B", "A then B"). Actions: clicks, keys,
  scrolling, moving the pointer, pads, macros, reading aloud, dictation, profiles, modes and more. The on/off key
  (End) is a binding too.
- **Input**: Head & eyes (calibration, head movement), Face & mouth (each expression's level and rules), Camera
  mouse (the hands), Printed markers, Voice (record your own commands, in any language).
- **Output**: Mouse (desktop, games, mouse-like or gestures only), Game controller, Keyboards & phrases (on-screen
  pads: a keyboard with word suggestions, phrases to say aloud), Macros, Visual aids (magnifier, reading ruler,
  colour filter, screen reader commands), Reading & writing (read aloud, dictation, word suggestions in any
  program, spelling help).
- **Test & train**: try gestures without acting, maps of where each works for you, training recordings that fit
  the expressions to your face.
- **Profiles** (also one per program, switched automatically), **Features** (switch off what you cannot or do not
  want to use), **General** (camera, language, looks, text size, start with the computer, backups).

Languages: English and Dutch (General page). Settings live in `~/.config/unhindered/` (Windows:
`%APPDATA%\unhindered`): `config.toml`, `profiles/<name>.toml` with each profile's bindings, the calibrations.

## Privacy

- Camera frames only live in memory for one detection. Nothing is saved, nothing is sent.
- **Network is locked at kernel level** (seccomp, `unhindered/netguard.py`): the process cannot
  open any IPv4/IPv6 socket, also not from native library code. The single UDP socket for the
  OpenTrack output is created before the lock and only sends to `127.0.0.1`.
- Why the kernel lock is needed: **MediaPipe's native library contains Google usage logging** (1.1.0 and 1.5.0)
  (`mediapipe/util/analytics`, Clearcut). Without the lock it resolved `play.googleapis.com` and sent
  ~2 KB over TLS on startup (found with `verify-privacy.sh`, 2026-10-12). With the lock those
  attempts are refused and tracking works normally.
- **Windows**: the lock is a Windows Firewall rule for Unhindered's program (made by the installer), proven at every
  start: without it Unhindered refuses to run. One thing it cannot stop: MediaPipe asks Windows' own name service for
  `play.googleapis.com`, so your DNS server learns that name (no connection follows from Unhindered). At the first
  start the app offers to block that name in the hosts file (Windows asks for permission); General page, "Google
  usage reports", to change it later. What it would send (seen once in a test): the platform, the Python
  version, which models, start-up time and frame timing; no pictures, face points or names.
- `./verify-privacy.sh [seconds]` runs unhindered (headless, then the app) under `strace` and lists
  every address the process tried to use, including native code. Expected: only `127.0.0.1`, plus a few refused
  attempts by MediaPipe.
- **Microphone** (voice commands): only open while "Voice commands on" is ticked; sound is processed in
  memory and never written. Recorded commands are stored as sound features (numbers, no audio) in
  `~/.config/unhindered/voice/`. The app run in `verify-privacy.sh` has voice switched on.
- **The virtual mouse and keyboard**: the Linux package lets the logged-in user's programs use /dev/uinput (that is
  how Unhindered clicks and types without running as root). Any program you run can then send keys and clicks too,
  as on most systems where Steam is installed (its rules do the same).
- Network is only used by `install-dev.sh` (packages from PyPI, model from Google storage, checked
  against a pinned SHA-256).

## Layout

    unhindered/cli.py        command line, headless loop
    unhindered/ui/           the app (Qt / PySide6): window, pages, the engine thread
    unhindered/engine.py     one camera frame: pose, corrections, gestures, bindings, pointer
    unhindered/tracker.py    webcam -> MediaPipe Face Landmarker -> head pose
    unhindered/gestures.py   face and hand gestures, counts, holds
    unhindered/bindings.py   triggers -> actions; combos.py: combinations
    unhindered/outputs.py    virtual mouse, keyboard and OpenTrack output; platforms/: Windows and macOS parts
    unhindered/voice.py      voice commands and sounds; wordcommands.py: spoken words (Vosk)
    unhindered/speech.py     reading aloud (Piper voices); dictation.py (Whisper); wordpredict.py
    unhindered/pads.py       on-screen pads; macros.py
    unhindered/netguard.py   network lock
    tests/                   checks: `python -m tests.run_all` (fakes only: no camera, microphone or real input)

## Support and contact

For gamers this app makes playing more fun; for disabled people it can be a digital wheelchair. Software that is the only way someone can use a computer should not cost 150 euros or more, so this app is free, forever, for everyone, with no ads. If you are a gamer in full control of your body, please consider a donation: it makes the app better for disabled people. Code, reviews, testing, training recordings and translations are just as welcome. I am not great at writing back: I will try, but don't expect an answer within a week. Feedback, suggestions and offers of old hardware (webcams, laptops:
securely wiped, used for testing, then repurposed or donated): nolimits@unhindered.tech. Donations go into hardware to
develop and test with: https://ko-fi.com/unhinderedtech or Bitcoin (bc1q64vl24emg8h86lqgffxuuug0syd5655w0jsphj). Code reviews and testing on other computers and cameras are
very welcome too: https://github.com/unhindered-tech/unhindered. The app's Charity page has the same links.

## License

Free software under the [GNU General Public License v3](LICENSE) (or any later version). Anyone may use it for
free, for any purpose: people at home or at work, schools, charities, care organisations, suppliers, governments.
Anyone may share and change it; whoever passes on a changed version must publish those changes under the same
license, so it stays free and nobody can turn it into a closed, paid product.

Copyright (C) 2026 Unhindered (https://unhindered.tech). Third-party parts (MediaPipe, Qt/PySide6, OpenCV, NumPy, the models) keep
their own licenses: see [NOTICE](NOTICE).
