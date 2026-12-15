#!/usr/bin/env bash
# Installs OTP Grabber on Linux (made for Ubuntu 22.04 and newer; other Debian-based systems should work too).
#
#   ./install.sh               install (or update), add it to the app menu, launch
#   ./install.sh --no-launch   don't launch it afterwards
#   ./install.sh --uninstall   remove the app (your settings and saved passwords stay)
#
# The app goes to ~/.local/share/otp-grabber, with its own Python environment, so this folder can be
# deleted afterwards. Run it again after changing the code to update.
set -euo pipefail

NAME="OTP Grabber"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
HOME_DIR="$DATA/otp-grabber"
APP="$HOME_DIR/app"
VENV="$HOME_DIR/venv"
DESKTOP_FILE="$DATA/applications/otp-grabber.desktop"
ICON_FILE="$DATA/icons/hicolor/256x256/apps/otp-grabber.png"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/otp-grabber.desktop"
RELEASES_API="https://api.github.com/repos/morganbanet/otp-grabber/releases/latest"

say() { printf '%s\n' "$*"; }

stop_running_copy() {
    if pgrep -f "$APP/gui.py" >/dev/null 2>&1; then
        say "Closing the running copy..."
        pkill -f "$APP/gui.py" || true
        sleep 1
    fi
}

if [[ "${1:-}" == "--uninstall" ]]; then
    stop_running_copy
    rm -rf "${HOME_DIR:?}" "$DESKTOP_FILE" "$ICON_FILE" "$AUTOSTART"
    command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" 2>/dev/null || true
    say "Removed $NAME."
    say "Your settings are in ${XDG_CONFIG_HOME:-$HOME/.config}/$NAME and your app passwords in your keyring"
    say "(Passwords and Keys, entries named otp-grabber); delete those too if you want them gone."
    exit 0
fi
LAUNCH=1
[[ "${1:-}" == "--no-launch" ]] && LAUNCH=0

# ---- system packages ----
# python3-tk: the window; python3-gi + the appindicator library: the icon in the top bar;
# xclip / wl-clipboard: copying codes; pipewire-bin or pulseaudio-utils: the sound;
# x11-utils (xprop): placing the popup below the top bar; gnome-keyring: storing app passwords.
PACKAGES=(python3 python3-venv python3-pip python3-tk python3-gi gir1.2-ayatanaappindicator3-0.1
          xclip wl-clipboard x11-utils gnome-keyring)
if ! command -v pw-play >/dev/null && ! command -v paplay >/dev/null; then
    PACKAGES+=(pulseaudio-utils)
fi
if command -v dpkg >/dev/null; then
    MISSING=()
    for p in "${PACKAGES[@]}"; do
        dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p")
    done
    if ((${#MISSING[@]})); then
        say "Installing system packages: ${MISSING[*]}"
        say "(sudo may ask for your password)"
        sudo apt-get update -qq
        sudo apt-get install -y "${MISSING[@]}"
    fi
else
    say "Not a Debian/Ubuntu system: make sure these (or your system's equivalents) are installed:"
    say "  ${PACKAGES[*]}"
fi

# ---- the phone app (served to your phone by the PC app) ----
if [[ ! -f "$HERE/assets/otp-grabber-phone.apk" ]]; then
    say "Building the phone app..."
    if ! python3 "$HERE/android/build_apk.py" 2>/dev/null; then
        say "Can't build it here (needs the Android SDK and a JDK); downloading it from the latest release..."
        url="$( (curl -fsSL "$RELEASES_API" 2>/dev/null || wget -qO- "$RELEASES_API" 2>/dev/null) \
               | grep -o '"browser_download_url": *"[^"]*\.apk"' | head -n1 | sed 's/.*"\(http[^"]*\)"/\1/')" || true
        if [[ -n "${url:-}" ]] && (curl -fsSL -o "$HERE/assets/otp-grabber-phone.apk" "$url" 2>/dev/null \
                                   || wget -qO "$HERE/assets/otp-grabber-phone.apk" "$url" 2>/dev/null); then
            say "Downloaded the phone app."
        else
            rm -f "$HERE/assets/otp-grabber-phone.apk"
            say "Couldn't get the phone app. Everything else still works; install the APK on your phone"
            say "from the releases page instead."
        fi
    fi
fi

# ---- the app and its Python environment ----
stop_running_copy
say "Copying the app to $APP..."
mkdir -p "$APP/assets"
cp "$HERE"/gui.py "$HERE"/otp_grabber.py "$HERE"/phone.py "$HERE"/extract.py "$HERE"/requirements.txt "$APP/"
find "$APP/assets" -mindepth 1 -delete
for f in "$HERE"/assets/*; do
    [[ -f "$f" ]] && cp "$f" "$APP/assets/"
done

say "Installing Python packages..."
# --system-site-packages: use Ubuntu's python3-gi (for the top-bar icon) instead of building it.
[[ -x "$VENV/bin/python" ]] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/python" -m pip install -q --disable-pip-version-check --upgrade pip
# --ignore-installed: the app's own copies, not the system's (Ubuntu's Pillow can lack Tk support).
"$VENV/bin/python" -m pip install -q --disable-pip-version-check --ignore-installed -r "$APP/requirements.txt"

say "Adding it to the app menu..."
mkdir -p "$(dirname "$ICON_FILE")" "$(dirname "$DESKTOP_FILE")"
(cd "$APP" && "$VENV/bin/python" -c "import sys, gui; gui.make_icon_image(256).save(sys.argv[1])" "$ICON_FILE")
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=$NAME
Comment=Copies login verification codes from your email and phone texts
Exec="$VENV/bin/python" "$APP/gui.py"
Icon=otp-grabber
Terminal=false
Categories=Utility;Security;
StartupWMClass=otp-grabber
EOF
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || true

# If "Start at login" is on, point it at this install.
if [[ -f "$AUTOSTART" ]]; then
    sed -i "s|^Exec=.*|Exec=\"$VENV/bin/python\" \"$APP/gui.py\" --minimized|" "$AUTOSTART"
fi

say "Done: $NAME is in your app menu."
if ((LAUNCH)); then
    nohup "$VENV/bin/python" "$APP/gui.py" >/dev/null 2>&1 &
fi
