#!/usr/bin/env bash
# Builds the Linux package: dist/otp-grabber_<version>_all.deb (Ubuntu 24.04 and newer).
#
#   linux/build_deb.sh
#
# Run it on Linux (needs dpkg-deb, python3, python3-tk and python3-pil, all standard on Ubuntu).
# The phone app goes in too if assets/otp-grabber-phone.apk exists (python android/build_apk.py makes it).
# Install the result with:  sudo apt install ./dist/otp-grabber_<version>_all.deb
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(tr -d '\r' < "$ROOT/android/build_apk.py" | sed -n 's/^VERSION_CODE, VERSION_NAME = [0-9]*, "\(.*\)"$/\1/p')"
[[ -n "$VERSION" ]] || { echo "build_deb: couldn't read the version from android/build_apk.py" >&2; exit 1; }
OUT="$ROOT/dist/otp-grabber_${VERSION}_all.deb"
command -v dpkg-deb >/dev/null || { echo "build_deb: needs dpkg-deb (run this on Ubuntu/Debian)" >&2; exit 1; }
python3 -c "import tkinter, PIL.Image" 2>/dev/null \
    || { echo "build_deb: needs python3-tk and python3-pil (sudo apt install python3-tk python3-pil)" >&2; exit 1; }
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
LIB="$STAGE/usr/lib/otp-grabber"

# ---- the app ----
mkdir -p "$LIB/assets" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/share/doc/otp-grabber"
for f in gui.py otp_grabber.py phone.py extract.py; do
    tr -d '\r' < "$ROOT/$f" > "$LIB/$f"
done
cp "$ROOT/assets/chime.wav" "$LIB/assets/"
if [[ -f "$ROOT/assets/otp-grabber-phone.apk" ]]; then
    cp "$ROOT/assets/otp-grabber-phone.apk" "$LIB/assets/"
else
    echo "build_deb: no assets/otp-grabber-phone.apk, so the package won't include the phone app" >&2
fi
# A sound of your own (assets/notification.mp3) is deliberately left out: it's for your own builds only.

cat > "$STAGE/usr/bin/otp-grabber" <<'EOF'
#!/bin/sh
# OTP Grabber: copies login verification codes from your email and phone texts.
OTP_GRABBER_LAUNCHER=/usr/bin/otp-grabber exec /usr/bin/python3 /usr/lib/otp-grabber/gui.py "$@"
EOF
chmod 755 "$STAGE/usr/bin/otp-grabber"

cat > "$STAGE/usr/share/applications/otp-grabber.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=OTP Grabber
Comment=Copies login verification codes from your email and phone texts
Exec=otp-grabber
Icon=otp-grabber
Terminal=false
Categories=Utility;Security;
StartupWMClass=otp-grabber
EOF

for size in 48 64 128 256; do
    mkdir -p "$STAGE/usr/share/icons/hicolor/${size}x${size}/apps"
done
(cd "$LIB" && python3 -c "
import sys, gui
for size in (48, 64, 128, 256):
    gui.make_icon_image(size).save(f'{sys.argv[1]}/usr/share/icons/hicolor/{size}x{size}/apps/otp-grabber.png')
" "$STAGE")
rm -rf "$LIB/__pycache__"

cat > "$STAGE/usr/share/doc/otp-grabber/copyright" <<'EOF'
OTP Grabber
Source: https://github.com/morganbanet/otp-grabber
EOF

# ---- package information ----
mkdir -p "$STAGE/DEBIAN"
SIZE="$(du -sk "$STAGE/usr" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<EOF
Package: otp-grabber
Version: $VERSION
Architecture: all
Maintainer: morganbanet <137121096+morganbanet@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-tk, python3-pil, python3-pil.imagetk, python3-keyring, python3-qrcode,
 python3-pystray, python3-gi, gir1.2-ayatanaappindicator3-0.1, wl-clipboard | xclip | xsel
Recommends: xclip, wl-clipboard, x11-utils, python3-pyperclip, gnome-keyring, pipewire-bin | pulseaudio-utils
Section: utils
Priority: optional
Homepage: https://github.com/morganbanet/otp-grabber
Description: copies login verification codes from your email and phone texts
 Watches your inboxes over IMAP (read-only) and, when a login verification
 code arrives, copies it to the clipboard and pops up a small card, so you
 can paste it straight into the login page. Pairs with the companion Android
 app to get codes from your phone's texts and WhatsApp too.
EOF

mkdir -p "$(dirname "$OUT")"
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE/usr" -type f ! -path "*/usr/bin/*" -exec chmod 644 {} +
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$OUT" >/dev/null
echo "Built $OUT"
