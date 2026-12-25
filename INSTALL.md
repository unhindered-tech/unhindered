# Installing Unhindered

Unhindered 0.9.0b1 (beta) runs on Linux and Windows. You need:

- a 64-bit PC with a processor that has AVX (most PCs made since about 2011; Unhindered tells you at the start when
  yours has none),
- a webcam (the one built into a laptop is fine), and a microphone if you want voice commands or dictation,
- about 3 GB of free disk space (the installed program is about 2 GB: voices, speech recognition and the
  recognition models are all on your computer).

Download the file for your system from the release page, together with `SHA256SUMS.txt` if you want to check the
download (see "Checking the download" below).

| System | File |
|---|---|
| Linux Mint 22, Ubuntu 24.04 or newer (and other Debian-based systems of 2024 and later) | `unhindered-linux-amd64.deb` |
| Windows 10 or 11 (64-bit) | `unhindered-windows-setup.exe` |

## Linux

### With the mouse (Linux Mint)

1. Open your **Downloads** folder and double-click `unhindered-linux-amd64.deb`.
2. The package installer opens. Click **Install Package** and type your password.
3. When it says it is installed, close it. Unhindered is in the menu (search for "Unhindered").

### With the mouse (Ubuntu)

1. Open **Files** (from the dock), go to **Downloads** and double-click `unhindered-linux-amd64.deb`.
2. The **App Center** opens and says "Potentially unsafe": it says that about every package that does not come from
   its store. Click **Install**, confirm with **Install** once more, and type your password.
3. When the button says **Installed**, close the App Center. Press the Super (Windows) key and type "Unhindered".

If double-clicking says there is no app for "Debian package" files, use the terminal way below.

### With the terminal (any system)

Open a terminal in the folder with the download and type:

    sudo apt install ./unhindered-linux-amd64.deb

(The `./` matters: it tells apt to use the file instead of looking online for it.) apt installs the few system
libraries Unhindered needs as well.

### The first start

- Start **Unhindered** from the menu. A short tour explains the window; it starts in "Gestures only" mode, so
  nothing moves the mouse until you choose to.
- If the mouse or keyboard does nothing after you set up a gesture, log out and in again once: the installer gives
  your account access to the virtual mouse and keyboard, and some systems only apply that at the next login.
- Works best on an X11 desktop: Linux Mint's Cinnamon, MATE and Xfce, or "Ubuntu on Xorg" (choose it with the gear
  icon on the login screen). On Wayland some parts cannot work; the Features page lists which.

### Removing it

    sudo apt remove unhindered

Your settings stay in `~/.config/unhindered` (delete that folder too to remove everything).

## Windows

1. Open your **Downloads** folder and double-click `unhindered-windows-setup.exe`.
2. **Windows protected your PC**: Windows shows this for programs that are not signed with a paid certificate,
   which Unhindered (free and open source) is not yet. Click **More info**, then **Run anyway**.
3. **Do you want to allow this app to make changes to your device?** Click **Yes**. The installer needs this to
   install into Program Files and to add a firewall rule that keeps Unhindered off the internet (see Privacy in the
   README).
4. Follow the steps (Next, Install, Finish). Unhindered starts at the end if you leave the box ticked, and it is in
   the Start menu.

At the first start Unhindered asks whether to block one address of Google's in your computer's hosts file: the
face and hand recognition library looks it up to send usage reports (the firewall already stops the reports
themselves). Saying yes asks Windows' permission once more.

Optional, for the virtual game controller only: the free **usbip-win2** driver; the Game controller page has a
button to get it.

### Removing it

Settings > Apps > Installed apps > Unhindered > Uninstall. This also removes the firewall rule and the hosts-file
line. Your settings stay in `%APPDATA%\unhindered` (delete that folder too to remove everything).

## Checking the download

`SHA256SUMS.txt` lists a fingerprint (SHA-256) for each file. If the fingerprint of your download is the same, the
file is exactly the one that was published.

- **Linux**: in the folder with both files, type `sha256sum -c SHA256SUMS.txt --ignore-missing`. It should say
  `OK` after the file name.
- **Windows**: in PowerShell, in the Downloads folder, type `Get-FileHash .\unhindered-windows-setup.exe` and
  compare the long number with the one in `SHA256SUMS.txt` (upper or lower case does not matter).

## Problems

- **"The camera could not be opened"**: another program (a video call, the camera app) may be using it; close it
  and choose **Try again**. With more than one camera, pick the right one on the General page.
- **Nothing is recognised**: good light on your face from the front helps most. The Live page shows what the camera
  sees.
- Anything else: the General page has **Make a report…**, which collects what helps to find the problem (you see
  everything in it, nothing is sent). Report problems on the project's GitHub page (Issues), or by mail to
  nolimits@unhindered.tech.
