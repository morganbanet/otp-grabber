"""Receive text messages from your Android phone over Wi-Fi.

The OTP Grabber phone app (see android/) sends each incoming text that looks like a code to this PC:

    POST http://<this-pc>:8765/sms?key=<secret>
    {"from": "+44 7700 900123", "text": "Your code is 123456", "device": "Pixel 8", "source": "sms"}

`source` is "sms", "whatsapp" (read from WhatsApp notifications) or "test".

Form fields or a plain-text body work too, and so does GET /sms?key=...&text=...

The phone app also keeps a request open to

    GET /events?key=<secret>&since=<last id>

which answers as soon as the PC finds a code (in email, texts or WhatsApp), so the phone can copy it
too. since=0 just returns the newest id without replaying old codes.

Opening http://<this-pc>:8765/?key=<secret> on the phone (the QR code in Settings does this)
shows a setup page with the app download and a "Pair this phone" button.
Every request needs the secret key; anything without it gets 403.
"""

from __future__ import annotations

import hmac
import html
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, urlparse

from extract import find_code

DEFAULT_PORT = 8765
MAX_BODY = 64 * 1024
EVENT_WAIT_SECONDS = 25      # how long /events waits for a code before answering "nothing yet"
EVENT_MAX_AGE_SECONDS = 300  # older codes are never sent to the phone
APK_NAME = "otp-grabber-phone.apk"

TEXT_KEYS = ("text", "body", "message", "content", "msg", "sms")
SENDER_KEYS = ("from", "sender", "number", "phone", "address", "name")

SETUP_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>OTP Grabber setup</title>
<style>
body{{background:#14161b;color:#e9ebef;font-family:system-ui,-apple-system,sans-serif;margin:0;padding:24px 18px}}
h1{{font-size:22px;margin:0 0 4px}} .sub{{color:#8a909b;margin:0 0 18px;font-size:15px}}
.card{{background:#1d2027;border-radius:14px;padding:16px;margin:0 0 12px}}
.n{{display:inline-block;width:24px;height:24px;border-radius:12px;background:#3ddc97;color:#14161b;
font-weight:700;text-align:center;line-height:24px;margin-right:8px;font-size:14px}}
h2{{font-size:17px;margin:0 0 6px;display:flex;align-items:center}}
p{{color:#8a909b;font-size:14px;line-height:1.45;margin:6px 0 12px}}
a.btn{{display:block;text-align:center;background:#3ddc97;color:#14161b;font-weight:700;text-decoration:none;
padding:13px;border-radius:10px;font-size:16px}}
a.btn.alt{{background:#2c3039;color:#e9ebef}}
code{{display:block;background:#14161b;border:1px solid #2a2e37;border-radius:8px;padding:10px;font-size:12px;
word-break:break-all;color:#e9ebef;user-select:all}}
.ok{{color:#3ddc97}}
</style></head><body>
<h1>OTP Grabber</h1>
<p class="sub"><span class="ok">&#10003; This phone can reach your PC.</span>
Two steps to send verification codes from your texts to it.</p>
<div class="card"><h2><span class="n">1</span>Install the app</h2>
{download}</div>
<div class="card"><h2><span class="n">2</span>Pair this phone</h2>
<p>Opens the app and links it to this PC. Then allow it to read texts when it asks.</p>
<a class="btn" href="{pair_link}">Pair this phone</a>
<p>If the button does nothing, open the app and paste this address into step 2:</p>
<code>{sms_url}</code></div>
</body></html>"""

DOWNLOAD_HTML = """<p>Tap Download, open the file and tap Install. If Android asks, allow your browser to install
apps. Already installed? Skip to step 2.</p>
<a class="btn alt" href="/{apk}?key={key}" download="OTP Grabber.apk">Download the app ({size} KB)</a>"""

NO_APK_HTML = "<p>The phone app wasn't included in this build of OTP Grabber. Rebuild it with install.ps1.</p>"


def new_key() -> str:
    return secrets.token_urlsafe(9)


def lan_ip() -> str:
    """This PC's address on the local network (what the phone should connect to)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packets are sent; this just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        s.close()


def sms_url(host: str, key: str) -> str:
    return f"http://{host}/sms?key={key}"


def setup_url(ip: str, port: int, key: str) -> str:
    return f"http://{ip}:{port}/?key={key}"


def _first(data: dict, keys: tuple[str, ...]) -> str:
    lowered = {str(k).lower(): v for k, v in data.items()}
    for key in keys:
        value = lowered.get(key)
        if isinstance(value, list):
            value = value[0] if value else None
        if value not in (None, ""):
            return str(value)
    return ""


class _Events:
    """Recent codes for the phone, and a way to wait for the next one."""

    def __init__(self):
        self.items: list[dict] = []
        self.last = 0
        self.closed = False
        self.cond = threading.Condition()

    def publish(self, event: dict) -> None:
        with self.cond:
            self.last = max(int(time.time() * 1000), self.last + 1)  # ids are times, so they grow across restarts
            self.items.append(dict(event, id=self.last))
            del self.items[:-20]
            self.cond.notify_all()

    def wait(self, since: int, timeout: float) -> tuple[list[dict], int]:
        deadline = time.monotonic() + timeout
        with self.cond:
            if since <= 0:
                return [], self.last
            while True:
                cutoff = (time.time() - EVENT_MAX_AGE_SECONDS) * 1000
                fresh = [e for e in self.items if e["id"] > since and e["id"] > cutoff]
                remaining = deadline - time.monotonic()
                if fresh or remaining <= 0 or self.closed:
                    return fresh, max(self.last, since)
                self.cond.wait(remaining)

    def close(self) -> None:
        with self.cond:
            self.closed = True
            self.cond.notify_all()


class _Handler(BaseHTTPRequestHandler):
    server_version = "OTPGrabber"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep quiet
        pass

    # ---- helpers ----

    def _query(self) -> tuple[str, dict]:
        url = urlparse(self.path)
        return url.path.rstrip("/") or "/", parse_qs(url.query)

    def _authorized(self, query: dict) -> bool:
        given = (query.get("key") or [self.headers.get("X-OTP-Key", "")])[0] or ""
        return hmac.compare_digest(given.encode(), self.server.key.encode())

    def _send(self, status: int, body: str | bytes | dict, content_type: str = "application/json",
              extra_headers: dict | None = None):
        if isinstance(body, dict):
            body = json.dumps(body)
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        if content_type.startswith(("text/", "application/json")):
            content_type += "; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _host(self) -> str:
        """The address the phone used to reach us, so links on the setup page work from the phone."""
        return self.headers.get("Host") or f"{lan_ip()}:{self.server.server_address[1]}"

    def _deliver(self, sender: str, text: str, device: str, source: str = ""):
        if not text.strip():
            return self._send(400, {"ok": False, "error": "no message text"})
        code = find_code(text)
        self.server.on_ping(device)
        self.server.on_text(code, sender.strip(), text.strip(), source.strip().lower() or "sms")
        self._send(200, {"ok": True, "code": code})

    def _setup_page(self):
        key = self.server.key
        url = sms_url(self._host(), key)
        apk = self.server.apk_path
        if apk and Path(apk).exists():
            download = DOWNLOAD_HTML.format(apk=APK_NAME, key=quote(key), size=Path(apk).stat().st_size // 1024)
        else:
            download = NO_APK_HTML
        page = SETUP_PAGE.format(download=download, sms_url=html.escape(url),
                                 pair_link=html.escape("otpgrabber://pair?url=" + quote(url, safe="")))
        self._send(200, page, "text/html")

    # ---- requests ----

    def do_GET(self):
        path, query = self._query()
        if not self._authorized(query):
            return self._send(403, {"ok": False, "error": "wrong or missing key"})
        if path == "/":
            return self._setup_page()
        if path == "/ping":
            self.server.on_ping(_first(query, ("device",)))
            return self._send(200, {"ok": True})
        if path == "/events":
            self.server.on_ping(_first(query, ("device",)))
            try:
                since = int(_first(query, ("since",)) or 0)
            except ValueError:
                since = 0
            events, last = self.server.events.wait(since, EVENT_WAIT_SECONDS)
            return self._send(200, {"ok": True, "last": last, "events": events})
        if path == "/" + APK_NAME:
            apk = self.server.apk_path
            if not apk or not Path(apk).exists():
                return self._send(404, {"ok": False, "error": "the phone app isn't in this build"})
            return self._send(200, Path(apk).read_bytes(), "application/vnd.android.package-archive",
                              {"Content-Disposition": 'attachment; filename="OTP Grabber.apk"'})
        if path == "/sms":
            return self._deliver(_first(query, SENDER_KEYS), _first(query, TEXT_KEYS), _first(query, ("device",)),
                                 _first(query, ("source",)))
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path, query = self._query()
        length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
        raw = self.rfile.read(length) if length else b""
        if not self._authorized(query):
            return self._send(403, {"ok": False, "error": "wrong or missing key"})
        if path != "/sms":
            return self._send(404, {"ok": False, "error": "not found"})

        body = raw.decode("utf-8", "replace")
        content_type = (self.headers.get("Content-Type") or "").lower()
        data: dict = {}
        if "json" in content_type or body.lstrip().startswith("{"):
            try:
                parsed = json.loads(body)
                data = parsed if isinstance(parsed, dict) else {"text": str(parsed)}
            except ValueError:
                data = {"text": body}
        elif "form" in content_type:
            data = parse_qs(body)
        else:
            data = {"text": body}
        sender = _first(data, SENDER_KEYS) or _first(query, SENDER_KEYS)
        text = _first(data, TEXT_KEYS) or _first(query, TEXT_KEYS)
        device = _first(data, ("device",)) or _first(query, ("device",))
        source = _first(data, ("source",)) or _first(query, ("source",))
        self._deliver(sender, text, device, source)


class PhoneListener:
    """A tiny web server on the local network that the phone app sends texts to."""

    def __init__(self, port: int, key: str, on_text: Callable[[str | None, str, str, str], None],
                 on_ping: Callable[[str], None] = lambda device: None, apk_path: str | Path | None = None,
                 host: str = "0.0.0.0"):
        self.port, self.key, self.host, self.apk_path = port, key, host, apk_path
        self.on_text, self.on_ping = on_text, on_ping
        self.server: ThreadingHTTPServer | None = None
        self.events = _Events()

    def publish(self, code: str, sender: str, detail: str, account: str = "") -> None:
        """Tell the phone about a code the PC found."""
        self.events.publish({"code": code, "from": sender, "detail": detail, "account": account})

    def start(self) -> None:
        """Start listening. Raises OSError if the port is taken."""
        self.stop()
        server = ThreadingHTTPServer((self.host, self.port), _Handler)
        server.daemon_threads = True
        server.key = self.key
        server.apk_path = self.apk_path
        server.on_text = self.on_text
        server.on_ping = self.on_ping
        self.events = _Events()
        server.events = self.events
        self.server = server
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()

    def stop(self) -> None:
        if self.server:
            server, self.server = self.server, None
            server.events.close()  # let waiting phone requests finish
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()

    @property
    def running(self) -> bool:
        return self.server is not None
