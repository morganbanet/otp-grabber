# OTP Grabber

Watches your inboxes (and, optionally, the texts on your Android phone) and, when a login
verification code arrives, copies it to the clipboard and pops up a small card. Then you just
paste (Ctrl+V) on the login page. A companion Android app does the same on your phone, on its own
or linked to the PC.

<p>
  <img src="docs/screenshots/pc-codes.png" alt="The Codes tab: the latest code in large type and a list of recent codes" width="300">
  <img src="docs/screenshots/pc-settings.png" alt="The Settings tab: linked inboxes and the phone pairing QR code" width="300">
</p>
<p>
  <img src="docs/screenshots/pc-toast.png" alt="The popup card that appears when a code arrives" width="340">
</p>

- Reads mail over IMAP in **read-only** mode: it never marks anything as read, moves or deletes mail.
- Only looks at emails from the last 10 minutes that read like login/verification emails,
  so newsletters and promo codes are ignored.
- App passwords are stored in Windows Credential Manager (on Linux: your keyring; on the phone: encrypted
  with a key in the phone's secure hardware), never in a file.
- Everything runs on your own devices. There is no server or account; the phone and PC talk directly
  over your Wi-Fi.

Windows 10/11 or Ubuntu Linux for the PC app (plus Python 3.11+ if you build it yourself on Windows);
Android 8+ for the phone app.

## Download

Get the apps from the [latest release](https://github.com/morganbanet/otp-grabber/releases/latest):

- **OTP-Grabber-Windows-*.zip**: unzip it anywhere you like to keep it, for example your Documents
  folder, and run `OTP Grabber.exe` inside. No Python needed. The app isn't code-signed, so Windows
  SmartScreen may warn you the first time: click **More info → Run anyway**. Turn on **Start with
  Windows** in its settings to have it open quietly in the tray when you sign in.
- **otp-grabber_*_all.deb**: the Linux app, for Ubuntu 24.04 and newer. Install it with
  `sudo apt install ./otp-grabber_*_all.deb` in the folder you downloaded it to (see
  [Linux](#linux-ubuntu)).
- **OTP-Grabber-Android-*.apk**: open it on your phone to install it, allowing your browser or files
  app to install apps if Android asks. You can also skip this download and install it from the PC
  app instead (see [Codes from your phone's texts](#codes-from-your-phones-texts-android)).

The downloads play the built-in chime. To use your own sound, build it yourself (below).

## Build it yourself

```powershell
git clone https://github.com/morganbanet/otp-grabber.git
cd otp-grabber
.\install.ps1
```

This builds `dist\OTP Grabber\OTP Grabber.exe` (a normal windowed app, no console), adds
**OTP Grabber** to the Start Menu and opens it. Add `-Desktop` for a Desktop shortcut too.
Run it again after changing the code to rebuild. It also builds the Android phone app
(`assets\otp-grabber-phone.apk`) if the Android SDK and a JDK are installed; see below.

## Linux (Ubuntu)

The same app, made for Ubuntu 24.04 and newer (tested on 24.04, GNOME on Wayland or X11).
Download `otp-grabber_*_all.deb` from the [latest release](https://github.com/morganbanet/otp-grabber/releases/latest)
and install it:

```bash
sudo apt install ./otp-grabber_2.3_all.deb
```

`apt` pulls in what it needs from Ubuntu (Tk, Pillow, keyring, the top-bar icon library and a clipboard
tool). Then open **OTP Grabber** from your app menu, or run `otp-grabber`. To update, install the newer
`.deb` the same way; to remove it, `sudo apt remove otp-grabber`.

**Build it yourself:** `linux/build_deb.sh` builds the `.deb` into `dist/` (it includes the phone app if
`assets/otp-grabber-phone.apk` exists). Or skip the package: `./install.sh` in a clone installs the app
for just your user in `~/.local/share/otp-grabber`, with its own Python environment (`./install.sh
--uninstall` removes it).

Differences from Windows:

- The icon sits in the top bar (Ubuntu shows it by default; on plain GNOME, install the
  *AppIndicator and KStatusNotifierItem Support* extension). Click it for the menu.
- App passwords go into your keyring (GNOME Keyring; see them in **Passwords and Keys**).
- **Start at login** replaces Start with Windows.
- The popup, sound, clipboard and phone pairing work the same. If you've turned on a firewall
  (`ufw`), allow the phone port: `sudo ufw allow 8765/tcp`.
- The phone app is included, so you can install it on your phone from the pairing page as usual.

## First run

The app opens a "Connect your email" form the first time. It fills in the IMAP server from
your address and links to the page where you create an **app password**
(a separate password just for this app, which you can revoke any time):

| Provider | Where to make an app password |
|---|---|
| Gmail | https://myaccount.google.com/apppasswords (2-Step Verification must be on) |
| Yahoo / AOL | Account settings → Account security → App passwords |
| iCloud | https://account.apple.com → Sign-In and Security → App-Specific Passwords |
| Fastmail | Settings → Privacy & Security → App passwords |
| Outlook / Hotmail | Not supported: Microsoft turned off password-based IMAP. Forward verification emails to another account and watch that one. |

## The app

Open it from the Start Menu. Only one copy runs: opening it again brings the window back.

**Codes** tab:

- **Latest code** in large type, with **Copy code**. It greys out once it's older than 10 minutes,
  because it has probably expired.
- **Recent**: the last 50 codes this session (kept in memory only). Double-click a row to copy it.
- **Pause / Start watching** stops or resumes everything (email and phone).
- The badge at the top right shows the state; click it when it says something needs attention.

**Settings** tab:

- **Email accounts**: link as many inboxes as you like (**+ Add inbox**), **Edit** or **Remove** them.
  All are watched at once; a code that reaches two inboxes only pops up once.
- **Phone**: get codes from your Android phone's texts (see below).
- **Notifications**: the popup on/off, which screen corner it appears in, how long it stays (2–30 s),
  and the sound with its volume.
- **Behaviour**: copy automatically, keep the window on top, start with Windows.
- **Appearance**: the Default dark theme or Cafe (light, creamy beige with espresso-brown text and a caramel accent), and rounded or square corners.

Closing the window keeps it running in the **system tray**. Click the tray icon to bring the window
back; right-click it to copy the latest code, pause, turn **Start with Windows** on or off, or quit.

Without building the .exe you can run the same app with `pythonw gui.py`.

**Your own sound:** both apps play a short built-in chime (`assets/chime.wav`). To use a different
sound, save it as `assets/notification.mp3` and run `.\install.ps1` again; the PC app and the phone app
both pick it up. That file is ignored by git, so a sound you downloaded stays on your PC.

## Codes from your phone's texts (Android)

<p>
  <img src="docs/screenshots/phone-main.png" alt="Phone app: status, latest code and linked inboxes (personal details blurred)" width="250">
  <img src="docs/screenshots/phone-setup.png" alt="Phone app: pairing with the PC, background and WhatsApp steps" width="250">
  <img src="docs/screenshots/phone-settings.png" alt="Phone app: copy, popup, sound and appearance settings" width="250">
</p>

1. In **Settings → Phone**, turn on **Codes from my phone's texts**. If Windows asks whether
   OTP Grabber may use the network, click **Allow**. Your home Wi-Fi should be set to **Private**
   (Settings → Network & internet → Wi-Fi → your network → Private network); on a Public network
   Windows blocks phones from reaching the PC.
2. Make sure the phone is on the same Wi-Fi, then scan the QR code with the phone's camera.
   It opens a page served by the PC app.
3. Tap **Download the app**, open the file and install it (allow your browser to install apps if asked;
   if Play Protect warns, choose **More details → Install anyway**).
4. Back on that page tap **Pair this phone**. The app opens already linked to the PC.
5. In the app, allow it to read texts. If Android blocks it ("restricted setting" or "app was denied
   access"), the app shows how to unblock it: App info → ⋮ → **Allow restricted settings**, then
   Permissions → SMS → Allow. Also allow it to run unrestricted in the background so it works when
   the screen is off.
6. Tap **Send a test code**. A popup should appear on the PC.

**The phone works on its own too, even with the PC off.** Under **Email accounts** in the phone app tap
**Add your email**, enter the address and an app password (the same kind the PC uses; you can reuse the
same one), and tap **Test & save**. The phone then watches that inbox itself with IMAP IDLE: the mail
server tells the phone the moment a message arrives, so it doesn't check every few seconds and drain the
battery. It finds the code the same way the PC does, copies it to the phone's clipboard, plays the same
chime and shows it in a notification with a **Copy** button. Texts and WhatsApp codes are handled on the
phone too, whether or not a PC is paired. The inbox is opened read-only, so nothing gets marked as read.
App passwords are encrypted with a key held in the phone's secure hardware and never leave the phone.
Outlook/Hotmail addresses don't work for the same reason as on the PC.

Pairing with the PC is optional. When paired, the phone also gets every code the PC finds (**Get codes
from your PC**) and sends its texts and WhatsApp codes to the PC. If the PC and phone watch the same inbox,
you get each code once. While the app is watching anything, Android requires a small permanent "Watching
your inbox" notification. The phone app has the same settings as the PC where they make sense: copy
automatically, popup on/off and how long it stays, sound and volume, the theme, and rounded corners. (Where the
popup appears is up to Android.) The phone app needs Android 8 or newer.

**WhatsApp codes (optional):** step 4 in the phone app turns on notification access for OTP Grabber.
It then reads WhatsApp and WhatsApp Business notifications and passes on messages that look like codes.
Other apps' notifications are ignored, and WhatsApp chats that don't look like codes stay on the phone
(whatever the "only send texts that look like codes" switch says). WhatsApp has to be allowed to show
notifications, and a chat you've muted won't produce any.

**Android 15 and newer hide codes in notifications** from apps that read notifications, unless you allow
it. Without this, WhatsApp codes don't arrive; step 4 in the phone app warns you when it's needed. To allow it, connect the
phone to your PC with USB or wireless debugging and run:

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" shell cmd appops set com.otpgrabber.phone RECEIVE_SENSITIVE_NOTIFICATIONS allow
```

This lets OTP Grabber see codes in any app's notifications (it only reads WhatsApp's). Run the same command
with `default` instead of `allow` to undo it; uninstalling the app undoes it too. If codes still don't arrive,
restart the phone.

The phone app only looks at new texts as they arrive, and by default only passes on ones that look like
verification codes. They go straight to your PC over your Wi-Fi with a secret key; nothing goes through
the internet (except the phone's own connection to your mail server, when you've added an inbox). **New key** in Settings unpairs the phone. If your PC's local address changes, scan the QR
code again.

**If your phone has no "Allow restricted settings" option**, install the app over USB instead, which
Android doesn't restrict: uninstall it from the phone, turn on USB debugging (Settings → About phone →
tap Build number 7 times, then Settings → System → Developer options → USB debugging), plug the phone in,
accept the prompt on the phone, and run:

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install -g "assets\otp-grabber-phone.apk"
```

`-g` grants the SMS permission during install. Then scan the QR code again and tap **Pair this phone**.

Building the phone app needs the Android SDK (`build-tools` and a platform; Android Studio installs them)
and a JDK 17 or newer. `python android\build_apk.py` builds it on its own. Its signing key is kept in
`%APPDATA%\OTP Grabber\android`; keep that folder, or Android won't install updates over the old app.

## Console version

Everything email-related also works without the panel:

- `python otp_grabber.py setup`: connect an inbox in the console (run again to add another)
- `python otp_grabber.py`: watch every linked inbox and print codes as they arrive
- `python otp_grabber.py run --no-notify`: no notifications, just copy and print
- `python otp_grabber.py check message.eml`: test detection on a saved email
- `python otp_grabber.py forget [email]`: unlink one inbox (or all) and delete the saved passwords

Settings are in `%APPDATA%\OTP Grabber\config.json` (Linux: `~/.config/OTP Grabber/config.json`). A few are only set there: `poll_seconds`
(how often to check, default 3), `max_age_minutes` (ignore older mail, default 10), each account's
`folder` (default `INBOX`; for Gmail you can use `[Gmail]/All Mail` if filters skip the inbox), and
`phone_port` (default 8765).

## Uninstall

1. Right-click the tray icon, untick **Start with Windows**, then **Quit**.
2. Remove the saved passwords: run `python otp_grabber.py forget`, or open **Credential Manager →
   Windows Credentials** and remove the entries that mention `otp-grabber`.
3. Delete the `%APPDATA%\OTP Grabber` folder, then the app itself: the folder you unzipped it to, or
   if you built it, this project's `dist` folder and the Start Menu shortcut
   (`Win+R` → `%APPDATA%\Microsoft\Windows\Start Menu\Programs`).
4. Uninstall OTP Grabber from the phone if you installed it.

On Linux, run `sudo apt remove otp-grabber` (or `./install.sh --uninstall` if you used that), then delete `~/.config/OTP Grabber` and the `otp-grabber`
entries in **Passwords and Keys** if you want those gone too.

## Tests

```powershell
python -m unittest -v
```

If it misses a code (or grabs the wrong number) from some site, save that email as `.eml`
and run `check` on it. That's the quickest way to tune `extract.py`.
