# Release notes

## 0.9.0b1: first public beta (25 December 2026)

The first release of Unhindered: a webcam and microphone as mouse, keyboard and game controller, with reading and
writing help, entirely on your own computer. It is a beta: it has been tested a lot by its author and in virtual
machines, but not yet by many other people. Please report what does not work (Charity page, or
nolimits@unhindered.tech).

### What it does

- **Pointing**: head movement moves the pointer (desktop, mouse-like and games modes), or a "camera mouse": a face
  expression or hand gesture grabs the pointer and moves it like a touchpad. Printed markers can point too.
- **Clicking and keys**: face expressions (kiss, smile, raised eyebrows, winks, open mouth and more), hand gestures,
  head tilts, nods, sounds, spoken words, keys, switches and foot pedals, counted ("twice", "3 times"), held, or
  combined in steps. Any of them can do any action: clicks, keys, a virtual Xbox controller, macros, starting
  programs, reading aloud.
- **On-screen keyboards and talk boards** you point at with your head: a keyboard with word prediction, and
  full-screen talk boards (English and Dutch) with a picture in every cell from the Mulberry symbol set, that speak
  what you pick. Cells can show your own pictures too. Cells are picked by pointing, by scanning with one switch, or
  by gestures, keys or words of your own for the next and previous row and column. Boards from other AAC programs
  can be imported (Open Board Format).
- **Scrolling with your hand**: with a scroll binding (Camera mouse page), hold up an open hand and move it; the page
  follows, like dragging a touchscreen.
- **Reading and writing**: read aloud with offline voices (Dutch and English), word suggestions and spelling help
  in any program, dictation (offline Whisper), text from the screen (OCR), a reading ruler, braille on screen and on
  braille displays (through BRLTTY), a screen-reader helper that reads what gets the focus and lets you explore a
  window.
- **Visual aids**: the desktop's magnifier, colour filters for colour blindness, a light, dark and high-contrast
  look, bigger text and letter spacing, the Atkinson Hyperlegible typeface.
- **Profiles** per game or program (switching by themselves when a program comes to the front), and a webcam for
  meetings that passes the camera on.
- **Help** inside the app (F1): a page for every part of the window, with pictures.
- **Languages**: English and Dutch.

### Privacy

No pictures, sound or text leave your computer, and Unhindered is locked out of the network (Linux: a kernel lock;
Windows: a firewall rule, checked at every start). MediaPipe, the face and hand recognition library, tries to send
usage reports to Google; the lock refuses them. Details, and the one exception on Windows (a name lookup), in the
README's Privacy section.

### Installing

Step by step for Linux and Windows: [INSTALL.md](INSTALL.md).

### What you need

- Linux Mint 22 or Ubuntu 24.04 and newer (x86_64), or Windows 10 / 11 (64-bit).
- A processor with AVX (most PCs since about 2011). Unhindered says so at the start when yours has none.
- A webcam; a microphone for voice commands and dictation.

### Known limitations

- **Where it was tested**: Linux Mint 22 (the author's daily use, and a fresh install in a virtual machine) and
  Windows 11 (in a virtual machine, with a real webcam). Ubuntu 24.04 was tested in a virtual machine only:
  installing by double-click through the App Center, starting it from the menu, the introduction; not with a camera
  and not yet in daily use. Reports from Ubuntu are especially welcome.
- **Windows: extra windows on the Maps page**: opening the Maps page on Windows draws a number of small extra
  windows (it looks like one per map) for a moment. Known, to be fixed in the next release.
- **Wayland** (Linux): some parts cannot work there (text from the screen under the pointer, the loupe, placing
  word suggestions at the cursor, some key triggers); the Features page lists them. X11 sessions (Cinnamon, MATE,
  Xfce, "Ubuntu on Xorg") have everything.
- **Not yet tried with real hardware**: braille displays (tested with a simulated one), BRLTTY on Windows, most
  switch interfaces and pedals.
- **Experimental** features (eye tracking, the loupe that follows your eyes, the colour filter, OCR and others) are
  hidden until you switch on "Experimental" on the General page; they have been tested less.
- **Screen readers**: Unhindered drives NVDA, Narrator and Orca and works with them, but it does not replace a
  full screen reader yet.
- Expressions and gestures are recognised from what MediaPipe sees: poor light, glasses, a beard or an unusual angle
  can make some of them unreliable. The Maps page shows where each one works.
