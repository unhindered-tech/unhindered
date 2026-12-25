#!/bin/bash
# Build build/unhindered-linux-amd64.deb (one name for every version: the website links to the newest release's
# file by name; the version is inside the package) from the packaged app (runs build-linux.sh first unless --no-build).
# Installs to /opt/unhindered, the command /usr/bin/unhindered, menu entries, and a udev rule that gives the
# logged-in user access to /dev/uinput (the virtual mouse and keyboard) without extra groups.
set -e
umask 022                                       # files 644, folders 755 in the package
root="$(cd "$(dirname "$0")/.." && pwd)"
build="$root/build"
cd "$root"
# options: --no-build (use build/dist as it is), --release (the plain version; else a test build named by date and commit)
no_build= release=
for a in "$@"; do
  case "$a" in --no-build) no_build=1 ;; --release) release=1 ;; *) echo "unknown option $a" >&2; exit 2 ;; esac
done
[ -n "$no_build" ] || ./packaging/build-linux.sh
base=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | sed 's/b\([0-9]*\)$/~beta\1/')   # 0.1.0b1 -> 0.1.0~beta1 (sorts before 0.1.0)
if [ -n "$release" ]; then
  [ -z "$(git status --porcelain)" ] || { echo "--release needs a clean working tree (commit first)" >&2; exit 1; }
  version="$base"
else
  version="$base~test.$(date +%Y%m%d).$(git rev-parse --short HEAD)"
fi
pkg="$build/deb/unhindered"
rm -rf "$build/deb"
mkdir -p "$pkg/DEBIAN" "$pkg/opt" "$pkg/usr/bin" "$pkg/usr/share/applications" "$pkg/usr/lib/udev/rules.d" \
         "$pkg/usr/lib/modules-load.d" "$pkg/usr/share/doc/unhindered"
cp -a "$build/dist/unhindered" "$pkg/opt/unhindered"
chmod -R go-w "$pkg/opt/unhindered"           # (built with the user's umask)
ln -s /opt/unhindered/unhindered "$pkg/usr/bin/unhindered"
cp unhindered.desktop unhindered-stop.desktop "$pkg/usr/share/applications/"
for n in 16 24 32 48 64 128 256 512; do               # the logo for the menu entry (Icon=unhindered)
  install -Dm644 "unhindered/icons/unhindered-$n.png" "$pkg/usr/share/icons/hicolor/${n}x${n}/apps/unhindered.png"
done
install -Dm644 unhindered/icons/unhindered.svg "$pkg/usr/share/icons/hicolor/scalable/apps/unhindered.svg"
cp LICENSE NOTICE README.md RELEASE-NOTES.md "$pkg/usr/share/doc/unhindered/"
cat > "$pkg/usr/lib/udev/rules.d/70-unhindered-uinput.rules" <<'R'
# unhindered: the logged-in user may create the virtual mouse/keyboard (uinput)
KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"
R
echo uinput > "$pkg/usr/lib/modules-load.d/unhindered-uinput.conf"
# the virtual camera for meeting programs (unhindered/virtualcam.py): v4l2loopback with the name the app looks for
mkdir -p "$pkg/usr/lib/modprobe.d"
echo 'options v4l2loopback devices=1 exclusive_caps=1 card_label="Unhindered camera"' \
    > "$pkg/usr/lib/modprobe.d/unhindered-camera.conf"
echo v4l2loopback > "$pkg/usr/lib/modules-load.d/unhindered-camera.conf"
chmod 644 "$pkg"/usr/lib/udev/rules.d/*.rules "$pkg"/usr/lib/modules-load.d/*.conf "$pkg"/usr/lib/modprobe.d/*.conf \
    "$pkg"/usr/share/applications/*.desktop
cat > "$pkg/DEBIAN/postinst" <<'S'
#!/bin/sh
set -e
umask 022                                       # files 644, folders 755 in the package
modprobe uinput 2>/dev/null || true
modprobe v4l2loopback 2>/dev/null || true      # (kernels without it: the v4l2loopback-dkms package)
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --sysname-match=uinput 2>/dev/null || true
update-desktop-database -q 2>/dev/null || true
gtk-update-icon-cache -q /usr/share/icons/hicolor 2>/dev/null || true
S
chmod 755 "$pkg/DEBIAN/postinst"
size=$(du -sk "$pkg" | cut -f1)
cat > "$pkg/DEBIAN/control" <<C
Package: unhindered
Version: $version
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: $size
Depends: libc6 (>= 2.39), libx11-6, libgl1, libegl1, libfontconfig1, libdbus-1-3, libportaudio2, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, xinput
Recommends: xinput, systemd, python3-louis
Suggests: v4l2loopback-dkms, libopenni2-0
Maintainer: Unhindered <nolimits@unhindered.tech>
Homepage: https://unhindered.tech
Description: hands-free computer control with a webcam, offline
 Head movement, face expressions, hand gestures and sounds as mouse, keyboard
 and game controller. Everything runs on this computer: no pictures or sound
 are stored or sent, and the app is locked out of the network.
C
dpkg-deb --root-owner-group --build "$pkg" "$build/unhindered-linux-amd64.deb" >/dev/null
echo "Built: $build/unhindered-linux-amd64.deb"
