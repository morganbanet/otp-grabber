#!/usr/bin/env python3
"""OTP Grabber: watches your inbox and copies verification codes to the clipboard.

    pythonw gui.py                      the desktop panel
    python otp_grabber.py setup         connect your mailbox from the console
    python otp_grabber.py               watch from the console
    python otp_grabber.py check FILE    test code detection on a saved .eml file
    python otp_grabber.py forget        remove the saved password
"""

from __future__ import annotations

import argparse
import email
import email.policy
import getpass
import imaplib
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Callable

from extract import find_code_in_message

APP = "otp-grabber"
APP_NAME = "OTP Grabber"
if sys.platform == "win32":
    DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
else:  # Linux: ~/.config/OTP Grabber
    DATA_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_NAME
CONFIG_PATH = DATA_DIR / "config.json"
OLD_CONFIG_PATH = Path(__file__).resolve().with_name("config.json")  # used by earlier versions
PASSWORD_ENV = "OTP_GRABBER_PASSWORD"
MAX_MESSAGE_BYTES = 2_000_000

KNOWN_HOSTS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "yahoo.com": "imap.mail.yahoo.com",
    "ymail.com": "imap.mail.yahoo.com",
    "icloud.com": "imap.mail.me.com",
    "me.com": "imap.mail.me.com",
    "mac.com": "imap.mail.me.com",
    "aol.com": "imap.aol.com",
    "fastmail.com": "imap.fastmail.com",
    "zoho.com": "imap.zoho.com",
    "gmx.com": "imap.gmx.com",
    "gmx.net": "imap.gmx.net",
    "proton.me": "127.0.0.1",
    "protonmail.com": "127.0.0.1",
}
MICROSOFT_DOMAINS = {"outlook.com", "hotmail.com", "live.com", "msn.com"}

APP_PASSWORD_HELP = {
    "gmail.com": ("Gmail needs an app password (2-Step Verification must be on).",
                  "https://myaccount.google.com/apppasswords"),
    "yahoo.com": ("Create an app password under Account security.",
                  "https://login.yahoo.com/account/security"),
    "aol.com": ("Create an app password under Account security.",
                "https://login.aol.com/account/security"),
    "icloud.com": ("Create an app-specific password under Sign-In and Security.",
                   "https://account.apple.com"),
    "fastmail.com": ("Create an app password under Settings → Privacy & Security.", None),
    "proton.me": ("Proton Mail needs Proton Mail Bridge running; use the password it shows.", None),
}
for _alias, _main in (("googlemail.com", "gmail.com"), ("ymail.com", "yahoo.com"), ("me.com", "icloud.com"),
                      ("mac.com", "icloud.com"), ("protonmail.com", "proton.me")):
    APP_PASSWORD_HELP[_alias] = APP_PASSWORD_HELP[_main]

MICROSOFT_HELP = ("Outlook.com / Hotmail no longer allow IMAP sign-in with a password. Forward "
                  "verification emails to a Gmail, Yahoo or iCloud account and watch that one instead.")

ACCOUNT_DEFAULTS = {"port": 993, "folder": "INBOX"}
ACCOUNT_KEYS = ("email", "host", "port", "folder")

DEFAULTS = {
    "accounts": [],            # [{"email", "host", "port", "folder"}, ...]
    "poll_seconds": 3,
    "max_age_minutes": 10,
    "startup_lookback_minutes": 2,
    "notify": True,
    "sound": True,
    "volume": 100,
    "auto_copy": True,
    "always_on_top": False,
    "rounded": True,
    "theme": "default",        # "default" or "cafe"
    "toast_corner": "top-left",
    "toast_seconds": 5,
    "phone_enabled": False,
    "phone_port": 8765,
    "phone_key": "",   # top-left, top-right, bottom-left, bottom-right
}

OnCode = Callable[[str, str, str], None]          # code, sender, subject
OnStatus = Callable[[str, str], None]              # kind, message


class LoginFailed(Exception):
    pass


# ---------------------------------------------------------------- output ---

def log(message: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def copy_to_clipboard(text: str) -> bool:
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass
    import shutil
    import subprocess
    if sys.platform == "win32":
        commands = [["clip"]]
    else:  # Linux: Wayland, then X11 clipboard tools
        commands = [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    for command in commands:
        if not shutil.which(command[0]):
            continue
        try:
            subprocess.run(command, input=text.encode("ascii", "ignore"), check=True, timeout=5)
            return True
        except Exception:
            continue
    return False


def notify(title: str, message: str) -> None:
    try:
        from winotify import Notification, audio
        toast = Notification(app_id="OTP Grabber", title=title, msg=message, duration="short")
        toast.set_audio(audio.Default, loop=False)
        toast.show()
        return
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import winsound
            winsound.MessageBeep()
        except Exception:
            pass
        return
    import shutil
    import subprocess
    if shutil.which("notify-send"):  # Linux desktops
        try:
            subprocess.run(["notify-send", "--app-name", APP_NAME, title, message], timeout=5)
        except Exception:
            pass


# ---------------------------------------------------------------- config ---

def read_config() -> dict | None:
    path = CONFIG_PATH if CONFIG_PATH.exists() else OLD_CONFIG_PATH
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    cfg = dict(DEFAULTS)
    cfg.update(data)
    # Older versions stored a single account at the top level.
    if "accounts" not in data and data.get("email"):
        cfg["accounts"] = [{k: data[k] for k in ACCOUNT_KEYS if k in data}]
    for key in ACCOUNT_KEYS:
        cfg.pop(key, None)
    cfg["accounts"] = [dict(ACCOUNT_DEFAULTS, **a) for a in cfg.get("accounts") or [] if a.get("email")]
    return cfg


def watch_config(cfg: dict, account: dict) -> dict:
    """Settings for watching one account: the shared settings plus that account's details."""
    return dict(cfg, **account)


def load_config() -> dict:
    cfg = read_config()
    if cfg is None:
        sys.exit("No config yet. Run:  python otp_grabber.py setup   (or open the panel: pythonw gui.py)")
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def find_password(address: str) -> str | None:
    password = os.environ.get(PASSWORD_ENV)
    if password:
        return password
    try:
        import keyring
        return keyring.get_password(APP, address)
    except Exception:
        return None


def get_password(address: str) -> str:
    password = find_password(address)
    if not password:
        sys.exit("No saved password. Run:  python otp_grabber.py setup")
    return password


def delete_password(address: str) -> None:
    try:
        import keyring
        keyring.delete_password(APP, address)
    except Exception:
        pass


def save_password(address: str, password: str) -> bool:
    try:
        import keyring
        keyring.set_password(APP, address, password)
        return True
    except Exception:
        return False


def domain_of(address: str) -> str:
    return address.rsplit("@", 1)[-1].strip().lower() if "@" in address else ""


def guess_host(address: str) -> str:
    domain = domain_of(address)
    return KNOWN_HOSTS.get(domain, f"imap.{domain}" if domain else "")


def test_and_save(address: str, host: str, port: int, folder: str, password: str,
                  replace: str | None = None) -> dict:
    """Check the login works, then add the account (or update the one named `replace`).

    Saves the password in Windows Credential Manager. Returns the new config. Raises on failure.
    """
    account = {"email": address, "host": host, "port": port, "folder": folder}
    conn, _, _ = connect(dict(DEFAULTS, **account), password)
    try:
        conn.logout()
    except Exception:
        pass
    if not save_password(address, password):
        store = "Windows Credential Manager" if sys.platform == "win32" else "your keyring (GNOME Keyring or KWallet)"
        raise RuntimeError(f"Connected, but the password could not be saved in {store}. "
                           f"Set the {PASSWORD_ENV} environment variable instead.")

    cfg = read_config() or dict(DEFAULTS)
    old = {address.lower(), (replace or "").lower()}
    accounts = list(cfg["accounts"])
    index = next((i for i, a in enumerate(accounts) if a["email"].lower() in old), len(accounts))
    accounts = [a for a in accounts if a["email"].lower() not in old]
    accounts.insert(min(index, len(accounts)), account)
    cfg["accounts"] = accounts
    save_config(cfg)
    if replace and replace.lower() != address.lower():
        delete_password(replace)
    return cfg


def remove_account(address: str) -> dict:
    """Unlink an account and delete its saved password. Returns the new config."""
    cfg = read_config() or dict(DEFAULTS)
    cfg["accounts"] = [a for a in cfg["accounts"] if a["email"].lower() != address.lower()]
    save_config(cfg)
    delete_password(address)
    return cfg


# ------------------------------------------------------------------ imap ---

def connect(cfg: dict, password: str) -> tuple[imaplib.IMAP4_SSL, int, int]:
    """Log in and select the folder. Returns (connection, uidvalidity, uidnext)."""
    conn = imaplib.IMAP4_SSL(cfg["host"], int(cfg["port"]), timeout=30)
    try:
        conn.login(cfg["email"], password)
    except imaplib.IMAP4.error as exc:
        raise LoginFailed(str(exc)) from exc

    folder = cfg["folder"]
    quoted = '"' + folder.replace('"', '\\"') + '"'
    typ, data = conn.status(quoted, "(UIDNEXT UIDVALIDITY)")
    if typ != "OK":
        raise imaplib.IMAP4.error(f"Folder {folder!r} not found")
    status = data[0].decode() if isinstance(data[0], bytes) else str(data[0])
    uidnext = int(re.search(r"UIDNEXT (\d+)", status).group(1))
    uidvalidity = int(re.search(r"UIDVALIDITY (\d+)", status).group(1))

    typ, _ = conn.select(quoted, readonly=True)  # read-only: never marks mail as read
    if typ != "OK":
        raise imaplib.IMAP4.error(f"Could not open folder {folder!r}")
    return conn, uidvalidity, uidnext


def _meta_bytes(data) -> bytes:
    parts = []
    for item in data or []:
        if isinstance(item, tuple):
            parts.append(item[0])
        elif isinstance(item, bytes):
            parts.append(item)
    return b" ".join(parts)


def message_age_seconds(conn: imaplib.IMAP4_SSL, uid: int) -> tuple[float | None, int]:
    typ, data = conn.uid("fetch", str(uid), "(INTERNALDATE RFC822.SIZE)")
    meta = _meta_bytes(data)
    size_match = re.search(rb"RFC822\.SIZE (\d+)", meta)
    size = int(size_match.group(1)) if size_match else 0
    when = imaplib.Internaldate2tuple(meta) if meta else None
    age = time.time() - time.mktime(when) if when else None
    return age, size


def fetch_message(conn: imaplib.IMAP4_SSL, uid: int) -> email.message.Message | None:
    typ, data = conn.uid("fetch", str(uid), "(BODY.PEEK[])")
    for item in data or []:
        if isinstance(item, tuple) and len(item) > 1:
            return email.message_from_bytes(item[1], policy=email.policy.default)
    return None


def describe_sender(msg) -> str:
    name, address = parseaddr(str(msg.get("From", "")))
    return name or address or "unknown sender"


def check_message(conn, uid: int, max_age: float) -> tuple[str, str, str] | None:
    """Return (code, sender, subject) if message `uid` is a fresh verification email."""
    age, size = message_age_seconds(conn, uid)
    if age is not None and age > max_age:
        return None
    if size > MAX_MESSAGE_BYTES:
        return None
    msg = fetch_message(conn, uid)
    if msg is None:
        return None

    if age is None:  # fall back to the Date header
        try:
            sent = parsedate_to_datetime(str(msg["Date"]))
            if time.time() - sent.timestamp() > max_age:
                return None
        except Exception:
            pass

    code = find_code_in_message(msg)
    if not code:
        return None
    return code, describe_sender(msg), str(msg.get("Subject", "") or "")


class RecentCodes:
    """Decides whether a code that just turned up is a new one, or another copy of one already shown.

    Codes are remembered per source (an inbox, the phone's texts, ...). Each source reports each message
    once, so the same code from the same source a while later is a real repeat: the site sent the code
    again, and it is shown again. Copies are told apart two ways:
      * the same source repeating itself within a few seconds (a retried upload), and
      * a source catching up with another that already had it (one email reaching two linked inboxes,
        or a site sending the same code by email and by text).
    """

    ECHO_SECONDS = 10
    MEMORY_SECONDS = 10 * 60

    def __init__(self):
        self.items: list[tuple[float, str, str]] = []  # (time, code, source)
        self.lock = threading.Lock()

    def is_new(self, code: str, source: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self.lock:
            self.items = [i for i in self.items if 0 <= now - i[0] < self.MEMORY_SECONDS]
            same = [(t, s) for t, c, s in self.items if c == code]
            if any(s == source and now - t < self.ECHO_SECONDS for t, s in same):
                return False
            counts: dict[str, int] = {}
            for _, s in same:
                counts[s] = counts.get(s, 0) + 1
            mine = counts.pop(source, 0)
            self.items.append((now, code, source))
            return max(counts.values(), default=0) <= mine


def _console_on_code(cfg: dict) -> OnCode:
    def on_code(code: str, sender: str, subject: str) -> None:
        copied = copy_to_clipboard(code)
        log(f"{code}  from {sender}  -  {subject}" + ("  (copied)" if copied else "  (clipboard failed)"))
        if cfg.get("notify", True):
            notify(f"{code} copied" if copied else f"Code: {code}", f"{sender}\n{subject}")
    return on_code


def watch(cfg: dict, password: str, on_code: OnCode | None = None,
          on_status: OnStatus | None = None, stop: threading.Event | None = None) -> None:
    """Watch the mailbox until `stop` is set (or Ctrl+C). Raises LoginFailed on bad credentials."""
    on_code = on_code or _console_on_code(cfg)
    on_status = on_status or (lambda kind, message: log(message))

    def wait(seconds: float) -> bool:
        """Sleep; return True if we were asked to stop."""
        if stop is None:
            time.sleep(seconds)
            return False
        return stop.wait(seconds)

    last_uid: int | None = None
    validity: int | None = None
    backoff = 2

    try:
        while not (stop and stop.is_set()):
            conn = None
            try:
                on_status("connecting", f"Connecting to {cfg['host']}…")
                conn, uidvalidity, uidnext = connect(cfg, password)
                backoff = 2
                if last_uid is None or uidvalidity != validity:
                    # First start: look a few messages back in case the code arrived just before.
                    last_uid = max(0, uidnext - 6)
                    max_age = cfg["startup_lookback_minutes"] * 60
                else:
                    max_age = cfg["max_age_minutes"] * 60
                validity = uidvalidity
                on_status("watching", f"Watching {cfg['email']} / {cfg['folder']}")

                while True:
                    conn.noop()
                    typ, data = conn.uid("search", None, f"UID {last_uid + 1}:*")
                    uids = sorted(int(u) for u in (data[0].split() if data and data[0] else []))
                    for uid in uids:
                        if uid <= last_uid:
                            continue  # "N:*" always returns the newest message
                        try:
                            found = check_message(conn, uid, max_age)
                        except (imaplib.IMAP4.abort, OSError):
                            raise
                        except Exception:
                            found = None
                        last_uid = uid
                        if found:  # each message once (by UID), even if a site resends the same code
                            on_code(*found)
                    max_age = cfg["max_age_minutes"] * 60
                    if wait(cfg["poll_seconds"]):
                        return

            except (imaplib.IMAP4.abort, imaplib.IMAP4.error, OSError) as exc:
                on_status("retrying", f"Connection lost ({exc}); retrying in {backoff}s")
                if wait(backoff):
                    return
                backoff = min(backoff * 2, 120)
            finally:
                if conn is not None:
                    try:
                        conn.logout()
                    except Exception:
                        pass
    except KeyboardInterrupt:
        pass
    finally:
        on_status("stopped", "Stopped.")


# -------------------------------------------------------------- commands ---

def cmd_setup(args) -> None:
    address = input("Email address: ").strip()
    domain = domain_of(address)
    if domain in MICROSOFT_DOMAINS:
        print("\n" + MICROSOFT_HELP)
        return

    guess = guess_host(address)
    host = input(f"IMAP server [{guess}]: ").strip() or guess
    port_text = input(f"IMAP port [{ACCOUNT_DEFAULTS['port']}]: ").strip()
    port = int(port_text) if port_text else ACCOUNT_DEFAULTS["port"]
    folder = input(f"Folder to watch [{ACCOUNT_DEFAULTS['folder']}]: ").strip() or ACCOUNT_DEFAULTS["folder"]

    help_text = APP_PASSWORD_HELP.get(domain)
    if help_text:
        print("\n" + help_text[0] + (f"\n  {help_text[1]}" if help_text[1] else ""))
    password = getpass.getpass("App password (input hidden): ").replace(" ", "")

    print("Testing connection...")
    try:
        test_and_save(address, host, port, folder, password)
    except LoginFailed as exc:
        sys.exit(f"Login failed: {exc}")
    except Exception as exc:
        sys.exit(f"Could not finish setup: {exc}")
    print(f"Connected and added. Settings saved to {CONFIG_PATH}; password saved in Windows Credential Manager.")
    print("Run setup again to link another inbox.")
    print("Start watching with:  python otp_grabber.py   (or open the panel: pythonw gui.py)")


def cmd_check(args) -> None:
    raw = Path(args.file).read_bytes()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    code = find_code_in_message(msg)
    print(code if code else "No code found.")


def cmd_forget(args) -> None:
    cfg = load_config()
    targets = [args.email] if args.email else [a["email"] for a in cfg["accounts"]]
    for address in targets:
        remove_account(address)
        print(f"Unlinked {address} and removed its saved password.")


def cmd_run(args) -> None:
    cfg = load_config()
    if not cfg["accounts"]:
        sys.exit("No inbox linked yet. Run:  python otp_grabber.py setup")
    if getattr(args, "no_notify", False):
        cfg["notify"] = False
    stop = threading.Event()

    def run_one(account: dict, password: str) -> None:
        prefix = f"[{account['email']}] " if len(cfg["accounts"]) > 1 else ""
        try:
            watch(watch_config(cfg, account), password,
                  on_status=lambda kind, message: log(prefix + message), stop=stop)
        except LoginFailed as exc:
            log(f"{prefix}Login failed: {exc}. Check the app password, then run setup again.")

    threads = [threading.Thread(target=run_one, args=(a, get_password(a["email"])), daemon=True)
               for a in cfg["accounts"]]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.5)
    except KeyboardInterrupt:
        stop.set()
        log("Stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy verification codes from your email to the clipboard.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("setup", help="connect your mailbox")
    run = sub.add_parser("run", help="watch for codes (default)")
    run.add_argument("--no-notify", action="store_true", help="don't show desktop notifications")
    check = sub.add_parser("check", help="test code detection on a saved .eml file")
    check.add_argument("file")
    forget = sub.add_parser("forget", help="unlink an inbox and remove its saved password")
    forget.add_argument("email", nargs="?", help="which inbox (default: all of them)")

    args = parser.parse_args()
    {"setup": cmd_setup, "check": cmd_check, "forget": cmd_forget}.get(args.command, cmd_run)(args)


if __name__ == "__main__":
    main()
