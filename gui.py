"""OTP Grabber desktop panel.

    pythonw gui.py               open the panel
    pythonw gui.py --minimized   start hidden in the tray (for running at login)

Built into "OTP Grabber.exe" by install.ps1.
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import weakref
import webbrowser
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import otp_grabber as core
import phone

try:
    import qrcode
except ImportError:
    qrcode = None

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = ImageDraw = None
try:
    from PIL import ImageTk  # Linux: missing from the system's Pillow unless python3-pil.imagetk is installed
except ImportError:
    ImageTk = None
try:
    import pystray
except ImportError:  # the panel still works, just without a tray icon
    pystray = None
if Image is None:
    pystray = None  # the tray icon is drawn with Pillow

# ------------------------------------------------------------------ look ---

# Every colour the panel uses, per theme. Within a theme each colour is unique, so switching themes
# can recolour the open windows by swapping one theme's value for the other's (see Panel.set_theme).
THEMES = {
    "default": {
        "bg": "#14161b", "card": "#1d2027", "card_hi": "#252932", "border": "#2c313b",
        "raised": "#2a2e37", "raised_hi": "#353a45", "rule": "#23262e",
        "track": "#3a3f4a", "track_hi": "#4a505c",
        "fg": "#e9ebef", "muted": "#8a909b", "dim": "#5a606b", "icon_off": "#6b717c",
        "knob_on": "#ffffff", "knob_off": "#c9ccd3",
        "accent": "#3ddc97", "accent_hover": "#62e8ae", "accent_ink": "#0f2a20",
        "accent_off": "#1f3a2e", "accent_off_text": "#4f7d68", "accent_soft": "#173a2b",
        "amber": "#f5b942", "amber_soft": "#3a3017", "stopped_soft": "#262a32",
        "red": "#f26d6d", "red_soft": "#3d1f22", "red_hover": "#4d2529", "red_off": "#2a1c1e",
        "red_off_text": "#7a4448",
    },
    # Light and creamy: beige and milk-foam backgrounds, espresso-brown text and a caramel accent.
    "cafe": {
        "bg": "#f3e9da", "card": "#fbf5ec", "card_hi": "#efe2cf", "border": "#dccab2",
        "raised": "#eadbc6", "raised_hi": "#e0cdb4", "rule": "#e6d7c2",
        "track": "#d2bfa6", "track_hi": "#bfa88b",
        "fg": "#3b2a1f", "muted": "#7a6350", "dim": "#a08a75", "icon_off": "#a89480",
        "knob_on": "#fffdf8", "knob_off": "#f7f0e5",
        "accent": "#9c5f2a", "accent_hover": "#b06f35", "accent_ink": "#fffaf2",
        "accent_off": "#e3cdb3", "accent_off_text": "#b39577", "accent_soft": "#f0dcc3",
        "amber": "#b07d12", "amber_soft": "#f3e3bd", "stopped_soft": "#ece0cf",
        "red": "#b4483a", "red_soft": "#f3d9d2", "red_hover": "#ecc8bf", "red_off": "#f2e4de",
        "red_off_text": "#cf9a90",
    },
}
THEME_NAMES = {"default": "Default", "cafe": "Cafe"}
LIGHT_THEMES = {"cafe"}  # dark text on a light background: the title bar buttons follow it
THEME = {"name": "default"}

# The current theme's colours, as module globals (set by use_theme).
BG = CARD = CARD_HI = BORDER = RAISED = RAISED_HI = RULE = TRACK = TRACK_HI = ""
FG = MUTED = DIM = ICON_OFF = KNOB_ON = KNOB_OFF = ""
ACCENT = ACCENT_HOVER = ACCENT_INK = ACCENT_OFF = ACCENT_OFF_TEXT = ACCENT_SOFT = ""
AMBER = AMBER_SOFT = STOPPED_SOFT = RED = RED_SOFT = RED_HOVER = RED_OFF = RED_OFF_TEXT = ""
STATUS_COLORS: dict[str, str] = {}


def use_theme(name: str) -> None:
    """Point the colour globals at a theme. Anything drawn after this uses it."""
    name = name if name in THEMES else "default"
    THEME["name"] = name
    globals().update({key.upper(): value for key, value in THEMES[name].items()})
    STATUS_COLORS.clear()
    STATUS_COLORS.update(watching=ACCENT, connecting=AMBER, retrying=AMBER, stopped=DIM, error=RED)


use_theme("default")
STATUS_TEXT = {"watching": "Watching", "connecting": "Connecting…", "retrying": "Reconnecting…",
               "stopped": "Paused", "error": "Needs attention"}

UI_FONTS = ("Segoe UI", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans")
UI_FONT = UI_FONTS[0]  # replaced in main() by the first one this computer has
CODE_FONTS = ("Cascadia Mono", "Consolas", "Ubuntu Mono", "DejaVu Sans Mono", "Courier New")
STARTUP_LABEL = "Start with Windows" if sys.platform == "win32" else "Start at login"

CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
CORNER_NAMES = {"top-left": "Top left", "top-right": "Top right",
                "bottom-left": "Bottom left", "bottom-right": "Bottom right"}

# Rounded corners can be switched off in Settings; every custom widget redraws itself.
STYLE = {"rounded": True}
_themed_widgets: "weakref.WeakSet" = weakref.WeakSet()
_themed_windows: "weakref.WeakSet" = weakref.WeakSet()
_title_bar_windows: "weakref.WeakSet" = weakref.WeakSet()

# Colour options a plain tk widget can have; a theme change swaps each one it finds.
_COLOR_OPTIONS = ("background", "foreground", "activebackground", "activeforeground", "highlightbackground",
                  "highlightcolor", "insertbackground", "selectbackground", "selectforeground",
                  "disabledforeground", "disabledbackground", "readonlybackground")


def recolor(widget: tk.Misc, swap: dict[str, str]) -> None:
    """Swap old theme colours for new ones on `widget`, its canvas drawings and everything inside it."""
    for option in _COLOR_OPTIONS:
        try:
            new = swap.get(str(widget.cget(option)).lower())
            if new:
                widget.configure({option: new})
        except tk.TclError:
            pass  # this kind of widget has no such option
    if isinstance(widget, tk.Canvas):
        for item in widget.find_all():
            for option in ("fill", "outline"):
                try:
                    new = swap.get(str(widget.itemcget(item, option)).lower())
                    if new:
                        widget.itemconfigure(item, {option: new})
                except tk.TclError:
                    pass
    for child in widget.winfo_children():
        recolor(child, swap)


def radius(r: float) -> float:
    return r if STYLE["rounded"] else 0


def set_rounded(rounded: bool) -> None:
    STYLE["rounded"] = rounded
    for widget in list(_themed_widgets):
        try:
            widget.redraw()
        except tk.TclError:
            pass
    for window in list(_themed_windows):
        try:
            set_window_corners(window)
        except tk.TclError:
            pass


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
    """A filled rectangle with rounded corners (square when r is 0)."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    if r < 1:
        return canvas.create_rectangle(x1, y1, x2, y2, **kw)
    points = (x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1)
    return canvas.create_polygon(points, smooth=True, **kw)


# ------------------------------------------------------- windows plumbing ---

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MUTEX_NAME = "Local\\OTPGrabber.Instance"
SHOW_EVENT_NAME = "Local\\OTPGrabber.Show"


def launch_command() -> str:
    """The command run at sign-in: the .exe, or pythonw (python on Linux) + this script."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    launcher = os.environ.get("OTP_GRABBER_LAUNCHER")  # set by the Linux package's otp-grabber command
    if launcher and os.path.exists(launcher):
        return f'"{launcher}" --minimized'
    python = sys.executable
    if sys.platform == "win32":
        python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{python}" "{os.path.abspath(__file__)}" --minimized'


def _autostart_file() -> str:
    """Linux: the desktop's list of apps to start at login (freedesktop.org autostart)."""
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(config, "autostart", "otp-grabber.desktop")


def startup_enabled() -> bool:
    if sys.platform != "win32":
        return os.path.exists(_autostart_file())
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, core.APP_NAME)
            return True
    except OSError:
        return False


def set_startup(enabled: bool) -> None:
    if sys.platform != "win32":
        path = _autostart_file()
        if enabled:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("[Desktop Entry]\nType=Application\nName=OTP Grabber\n"
                        f"Exec={launch_command()}\nIcon=otp-grabber\nX-GNOME-Autostart-enabled=true\n")
        elif os.path.exists(path):
            os.remove(path)
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, core.APP_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, core.APP_NAME)
            except FileNotFoundError:
                pass


def _kernel32():
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    k32.CreateEventW.restype = wintypes.HANDLE
    k32.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    k32.OpenEventW.restype = wintypes.HANDLE
    k32.SetEvent.argtypes = (wintypes.HANDLE,)
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return k32


_instance_mutex = None
_instance_socket = None


def _instance_address() -> str:
    """Linux: a private local socket name (abstract, so it vanishes with the app)."""
    return f"\0otp-grabber-{os.getuid()}"


def claim_single_instance() -> bool:
    """True if we're the only copy. Otherwise ask the running copy to show itself."""
    global _instance_mutex, _instance_socket
    if sys.platform.startswith("linux"):
        import socket
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(_instance_address())
        except OSError:  # taken: another copy is running
            server.close()
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(_instance_address())
                    client.sendall(b"show")
                return False
            except OSError:
                return True  # couldn't reach it; run anyway
        server.listen(4)
        _instance_socket = server
        return True
    if sys.platform != "win32":
        return True
    k32 = _kernel32()
    _instance_mutex = k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return True
    event = k32.OpenEventW(0x0002, False, SHOW_EVENT_NAME)  # EVENT_MODIFY_STATE
    if event:
        k32.SetEvent(event)
        k32.CloseHandle(event)
    return False


def listen_for_show_requests(callback) -> None:
    """Call `callback` whenever another launch of the app asks us to show the window."""
    if _instance_socket is not None:
        def accept_loop():
            while True:
                try:
                    conn, _ = _instance_socket.accept()
                except OSError:
                    return
                conn.close()
                callback()

        threading.Thread(target=accept_loop, daemon=True).start()
        return
    if sys.platform != "win32":
        return
    k32 = _kernel32()
    event = k32.CreateEventW(None, False, False, SHOW_EVENT_NAME)

    def loop():
        while k32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
            callback()

    threading.Thread(target=loop, daemon=True).start()


def window_handle(window: tk.Misc):
    from ctypes import wintypes
    window.update_idletasks()
    u32 = ctypes.WinDLL("user32")
    u32.GetParent.argtypes = (wintypes.HWND,)
    u32.GetParent.restype = wintypes.HWND
    return u32.GetParent(window.winfo_id()) or window.winfo_id()


def _dwm_set(hwnd, attribute: int, value: int) -> None:
    from ctypes import wintypes
    dwm = ctypes.WinDLL("dwmapi")
    dwm.DwmSetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD)
    v = ctypes.c_int(value)
    dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v))


def set_window_corners(window: tk.Misc) -> None:
    """Round or square window corners on Windows 11, following the Rounded corners setting."""
    if sys.platform != "win32":
        return
    try:
        _dwm_set(window_handle(window), 33, 2 if STYLE["rounded"] else 1)  # DWMWA_WINDOW_CORNER_PREFERENCE
    except Exception:
        pass


def dark_title_bar(window: tk.Misc) -> None:
    """Colour a window's title bar (and its buttons) to match the app, and follow the corners setting."""
    _themed_windows.add(window)
    _title_bar_windows.add(window)
    if sys.platform != "win32":
        return
    try:
        hwnd = window_handle(window)

        def colorref(hex_color: str) -> int:  # "#rrggbb" -> 0x00bbggrr
            r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
            return b << 16 | g << 8 | r

        _dwm_set(hwnd, 20, 0 if THEME["name"] in LIGHT_THEMES else 1)  # DWMWA_USE_IMMERSIVE_DARK_MODE
        _dwm_set(hwnd, 35, colorref(BG))       # DWMWA_CAPTION_COLOR (Windows 11)
        _dwm_set(hwnd, 36, colorref(FG))       # DWMWA_TEXT_COLOR (Windows 11)
        _dwm_set(hwnd, 34, colorref(BG))       # DWMWA_BORDER_COLOR (Windows 11)
    except Exception:
        pass
    set_window_corners(window)


def linux_work_area() -> tuple[int, int, int, int] | None:
    """Linux (X11/XWayland): the screen area not covered by panels, from the desktop's _NET_WORKAREA."""
    import shutil
    import subprocess
    if not shutil.which("xprop"):
        return None
    try:
        out = subprocess.run(["xprop", "-root", "-notype", "_NET_WORKAREA"], capture_output=True, text=True,
                             timeout=2).stdout
        x, y, w, h = (int(n) for n in out.split("=", 1)[1].replace(",", " ").split()[:4])
        return x, y, x + w, y + h
    except Exception:
        return None


# --------------------------------------------------------------- helpers ---

def pick_font(root: tk.Tk, names: tuple[str, ...]) -> str:
    from tkinter import font
    available = set(font.families(root))
    return next((n for n in names if n in available), names[-1])


def make_icon_image(size: int = 64, active: bool = True):
    """A rounded square with three 'code digit' dots. Green when watching, grey when paused."""
    big = size * 4  # draw large and scale down for smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fill = ACCENT if active else ICON_OFF
    d.rounded_rectangle((4, 4, big - 5, big - 5), radius=big // 4, fill=fill)
    r = big // 10
    cy = big // 2
    for i in (-1, 0, 1):
        cx = big // 2 + i * (big // 4)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BG)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def ago(ts: float) -> str:
    s = int(time.time() - ts)
    if s < 60:
        return "just now" if s < 10 else f"{s}s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def group_code(code: str) -> str:
    """Show 6- and 8-digit codes in two halves ("774 201") so they're easier to read."""
    if code.isdigit() and len(code) in (6, 8):
        half = len(code) // 2
        return f"{code[:half]} {code[half:]}"
    return code


def asset_path(name: str) -> str:
    """Files in assets/, both when run as a script and inside the built .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


# --------------------------------------------------------------- widgets ---

class FlatButton(tk.Canvas):
    """A flat, hoverable button drawn on a canvas (tk.Button can't be styled on Windows)."""

    @staticmethod
    def styles() -> dict:
        return {
            "primary": {"fill": ACCENT, "hover": ACCENT_HOVER, "text": ACCENT_INK, "off_fill": ACCENT_OFF,
                        "off_text": ACCENT_OFF_TEXT, "bold": True},
            "secondary": {"fill": RAISED, "hover": RAISED_HI, "text": FG, "off_fill": RULE,
                          "off_text": DIM, "bold": False},
            "danger": {"fill": RED_SOFT, "hover": RED_HOVER, "text": RED, "off_fill": RED_OFF,
                       "off_text": RED_OFF_TEXT, "bold": True},
        }

    def __init__(self, parent, text, command, primary=False, small=False):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.command, self.text, self.small = command, text, small
        self.enabled, self.hover = True, False
        self.variant = "primary" if primary else "secondary"
        _themed_widgets.add(self)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda e: self.enabled and self.hover and self.command())
        self.redraw()

    def redraw(self):
        from tkinter import font
        s = self.styles()[self.variant]
        f = font.Font(family=UI_FONT, size=9 if self.small else 10, weight="bold" if s["bold"] else "normal")
        h = 28 if self.small else 36
        w = f.measure(self.text) + (24 if self.small else 36)
        self.config(width=w, height=h)
        self.delete("all")
        fill = (s["hover"] if self.hover else s["fill"]) if self.enabled else s["off_fill"]
        round_rect(self, 0, 0, w - 1, h - 1, radius(8), fill=fill, outline="")
        self.create_text(w / 2, h / 2, text=self.text, font=f, fill=s["text"] if self.enabled else s["off_text"])

    def _set_hover(self, on: bool):
        self.hover = on
        self.redraw()

    def set_text(self, text: str) -> None:
        self.text = text
        self.redraw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.config(cursor="hand2" if enabled else "arrow")
        self.redraw()

    def set_primary(self, primary: bool) -> None:
        self.set_variant("primary" if primary else "secondary")

    def set_variant(self, variant: str) -> None:
        self.variant = variant
        self.redraw()


class Card(tk.Canvas):
    """A panel with rounded corners. Put widgets in `.inner`. With fill_height it stretches."""

    def __init__(self, parent, padx=18, pady=14, r=12, fill_height=False):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0, height=40)
        self.padx, self.pady, self.r, self.fill_height = padx, pady, r, fill_height
        self.size = None
        self.inner = tk.Frame(self, bg=CARD)
        self.window = self.create_window(padx, pady, window=self.inner, anchor="nw")
        _themed_widgets.add(self)
        self.bind("<Configure>", self._layout)
        if not fill_height:
            self.inner.bind("<Configure>", self._fit, add="+")

    def _fit(self, event=None):
        h = self.inner.winfo_reqheight() + 2 * self.pady
        if int(float(self.cget("height"))) != h:
            self.config(height=h)

    def _layout(self, event):
        self.size = (event.width, event.height)
        self.itemconfig(self.window, width=max(1, event.width - 2 * self.padx))
        if self.fill_height:
            self.itemconfig(self.window, height=max(1, event.height - 2 * self.pady))
        self.redraw()

    def redraw(self):
        if not self.size:
            return
        w, h = self.size
        self.delete("bg")
        round_rect(self, 0, 0, w - 1, h - 1, radius(self.r), fill=CARD, outline="", tags="bg")
        self.tag_lower("bg")


class Toggle(tk.Frame):
    """A settings row: label (and hint) on the left, an on/off switch on the right."""

    def __init__(self, parent, text, variable: tk.BooleanVar, command=None, hint=None):
        bg = parent.cget("bg")
        super().__init__(parent, bg=bg, cursor="hand2")
        self.var, self.command = variable, command
        text_box = tk.Frame(self, bg=bg, cursor="hand2")
        text_box.pack(side="left", fill="x", expand=True)
        widgets = [self, text_box]
        label = tk.Label(text_box, text=text, bg=bg, fg=FG, font=(UI_FONT, 10), anchor="w", cursor="hand2")
        label.pack(fill="x")
        widgets.append(label)
        if hint:
            h = tk.Label(text_box, text=hint, bg=bg, fg=DIM, font=(UI_FONT, 8), anchor="w", cursor="hand2")
            h.pack(fill="x")
            widgets.append(h)
        self.switch = tk.Canvas(self, width=38, height=22, bg=bg, highlightthickness=0, cursor="hand2")
        self.switch.pack(side="right", padx=(12, 0))
        widgets.append(self.switch)
        for w in widgets:
            w.bind("<Button-1>", self._flip)
        _themed_widgets.add(self)
        variable.trace_add("write", lambda *a: self.redraw())
        self.redraw()

    def redraw(self):
        on = self.var.get()
        s = self.switch
        s.delete("all")
        round_rect(s, 1, 2, 37, 20, radius(9), fill=ACCENT if on else TRACK, outline="")
        x = 28 if on else 10
        knob = KNOB_ON if on else KNOB_OFF
        if STYLE["rounded"]:
            s.create_oval(x - 7, 4, x + 7, 18, fill=knob, outline="")
        else:
            s.create_rectangle(x - 6, 5, x + 6, 17, fill=knob, outline="")

    def _flip(self, event=None):
        self.var.set(not self.var.get())
        if self.command:
            self.command()


class StatusPill(tk.Canvas):
    """A small badge: ● Watching. Clicking it runs `on_click`."""

    @staticmethod
    def styles() -> dict:
        return {"watching": (ACCENT_SOFT, ACCENT), "connecting": (AMBER_SOFT, AMBER), "retrying": (AMBER_SOFT, AMBER),
                "stopped": (STOPPED_SOFT, MUTED), "error": (RED_SOFT, RED)}

    def __init__(self, parent, on_click=None):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0, height=26, width=90,
                         cursor="hand2" if on_click else "")
        self.state = ("stopped", "Paused")
        _themed_widgets.add(self)
        if on_click:
            self.bind("<Button-1>", lambda e: on_click())

    def set(self, kind: str, text: str):
        self.state = (kind, text if len(text) <= 40 else text[:39] + "…")
        self.redraw()

    def redraw(self):
        from tkinter import font
        kind, text = self.state
        styles = self.styles()
        fill, color = styles.get(kind, styles["stopped"])
        f = font.Font(family=UI_FONT, size=9, weight="bold")
        w = f.measure(text) + 36
        self.config(width=w)
        self.delete("all")
        round_rect(self, 0, 0, w - 1, 25, radius(12), fill=fill, outline="")
        if STYLE["rounded"]:
            self.create_oval(11, 9, 19, 17, fill=color, outline="")
        else:
            self.create_rectangle(11, 9, 19, 17, fill=color, outline="")
        self.create_text(25, 13, text=text, font=f, fill=color, anchor="w")


class Slider(tk.Canvas):
    """A flat slider from `lo` to `hi`: click or drag to set. The mouse wheel scrolls the page instead."""

    PAD = 9

    def __init__(self, parent, value: int, on_change, on_release, width=170, lo=0, hi=100):
        bg = parent.cget("bg")
        super().__init__(parent, width=width, height=24, bg=bg, highlightthickness=0, cursor="hand2")
        self.lo, self.hi = lo, hi
        self.value = max(lo, min(hi, int(value)))
        self.on_change, self.on_release = on_change, on_release
        self.enabled = True
        _themed_widgets.add(self)
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda e: self.enabled and self.on_release(self.value))

    def redraw(self):
        self.delete("all")
        w, y = self.winfo_width(), 12
        x = self.PAD + (w - 2 * self.PAD) * (self.value - self.lo) / (self.hi - self.lo)
        fill = ACCENT if self.enabled else DIM
        cap = "round" if STYLE["rounded"] else "butt"
        self.create_line(self.PAD, y, w - self.PAD, y, fill=RAISED_HI, width=4, capstyle=cap)
        self.create_line(self.PAD, y, x, y, fill=fill, width=4, capstyle=cap)
        knob = FG if self.enabled else MUTED
        if STYLE["rounded"]:
            self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=knob, outline="")
        else:
            self.create_rectangle(x - 5, y - 8, x + 5, y + 8, fill=knob, outline="")

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        self.config(cursor="hand2" if enabled else "arrow")
        self.redraw()

    def _set(self, value: float):
        value = max(self.lo, min(self.hi, int(round(value))))
        if value != self.value:
            self.value = value
            self.redraw()
            self.on_change(value)

    def _drag(self, event):
        if self.enabled:
            fraction = (event.x - self.PAD) / max(1, self.winfo_width() - 2 * self.PAD)
            self._set(self.lo + fraction * (self.hi - self.lo))


class ScrollBar(tk.Canvas):
    """A thin scrollbar that only shows when there's something to scroll."""

    def __init__(self, parent, target: tk.Canvas):
        super().__init__(parent, width=8, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.target = target
        self.first, self.last = 0.0, 1.0
        self.hover, self.grab = False, None
        _themed_widgets.add(self)
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "grab", None))

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self.redraw()

    def redraw(self):
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        h = self.winfo_height()
        y1, y2 = self.first * h, max(self.first * h + 24, self.last * h)
        color = TRACK_HI if self.hover or self.grab is not None else TRACK
        round_rect(self, 1, y1, 7, y2, radius(3), fill=color, outline="")

    def _set_hover(self, on):
        self.hover = on
        self.redraw()

    def _press(self, event):
        h = max(1, self.winfo_height())
        if self.first * h <= event.y <= self.last * h:
            self.grab = event.y - self.first * h
        else:  # jump so the thumb centres on the click
            self.target.yview_moveto(event.y / h - (self.last - self.first) / 2)
            self.grab = (self.last - self.first) * h / 2

    def _drag(self, event):
        if self.grab is not None:
            self.target.yview_moveto((event.y - self.grab) / max(1, self.winfo_height()))


class ScrollArea(tk.Frame):
    """A vertically scrolling page. Put widgets in `.inner`."""

    def __init__(self, parent):
        super().__init__(parent, bg=parent.cget("bg"))
        self.canvas = tk.Canvas(self, bg=self.cget("bg"), highlightthickness=0, bd=0, yscrollincrement=20)
        self.canvas.pack(fill="both", expand=True)
        self.bar = ScrollBar(self, self.canvas)
        self.bar.place(relx=1.0, x=-6, y=2, anchor="ne", relheight=1.0, height=-4)
        self.inner = tk.Frame(self.canvas, bg=self.cget("bg"))
        self.window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", self._resized)

    def _resized(self, event):
        self.canvas.itemconfig(self.window, width=event.width)
        self._update()

    def _update(self):
        self.canvas.configure(scrollregion=(0, 0, self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()))
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            self.canvas.yview_moveto(0)

    def scroll(self, delta: int):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-3 if delta > 0 else 3, "units")

    def contains(self, widget) -> bool:
        while widget is not None:
            if widget is self:
                return True
            widget = getattr(widget, "master", None)
        return False


class CornerPicker(tk.Canvas):
    """A little screen with four corner slots; click one to choose where popups appear."""

    W, H = 96, 62

    def __init__(self, parent, value: str, command):
        super().__init__(parent, width=self.W, height=self.H, bg=parent.cget("bg"), highlightthickness=0,
                         cursor="hand2")
        self.value, self.command = value, command
        self.hover_corner = None
        _themed_widgets.add(self)
        self.bind("<Button-1>", lambda e: self._pick(self._corner_at(e.x, e.y)))
        self.bind("<Motion>", lambda e: self._set_hover(self._corner_at(e.x, e.y)))
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.redraw()

    def _corner_at(self, x, y) -> str:
        return ("top" if y < (self.H - 8) / 2 else "bottom") + "-" + ("left" if x < self.W / 2 else "right")

    def _set_hover(self, corner):
        if corner != self.hover_corner:
            self.hover_corner = corner
            self.redraw()

    def _pick(self, corner: str):
        self.value = corner
        self.redraw()
        self.command(corner)

    def redraw(self):
        self.delete("all")
        sw, sh = self.W - 2, self.H - 10
        round_rect(self, 1, 1, sw, sh, radius(6), fill=RAISED, outline="")       # screen
        self.create_rectangle(self.W / 2 - 12, sh + 3, self.W / 2 + 12, sh + 6, fill=RAISED, outline="")
        bw, bh, inset = 30, 11, 7
        for corner in CORNERS:
            x = inset if corner.endswith("left") else sw - inset - bw
            y = inset if corner.startswith("top") else sh - inset - bh
            if corner == self.value:
                fill = ACCENT
            elif corner == self.hover_corner:
                fill = TRACK_HI
            else:
                fill = TRACK
            round_rect(self, x, y, x + bw, y + bh, radius(3), fill=fill, outline="")


# ----------------------------------------------------------------- sound ---

class Sound:
    """Plays the sound: through Windows' built-in MCI player, or on Linux through PipeWire/PulseAudio."""

    ALIAS = "otpgrabbersound"
    LINUX_PLAYERS = ("pw-play", "paplay", "ffplay", "aplay")

    def __init__(self, path: str):
        self.ready = False
        if not os.path.exists(path):
            return
        if sys.platform != "win32":
            import shutil
            self.path, self.percent = path, 100
            players = [p for p in self.LINUX_PLAYERS if shutil.which(p)]
            if path.lower().endswith(".mp3"):
                players = [p for p in players if p != "aplay"]  # aplay only plays WAV
            self.player = players[0] if players else None
            self.ready = self.player is not None
            return
        try:
            from ctypes import wintypes
            self.winmm = ctypes.WinDLL("winmm")
            self.winmm.mciSendStringW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.HANDLE)
            self.winmm.mciSendStringW.restype = wintypes.DWORD
            self.ready = self._mci(f'open "{path}" type mpegvideo alias {self.ALIAS}') == 0
        except Exception:
            self.ready = False

    def _mci(self, command: str) -> int:
        return self.winmm.mciSendStringW(command, None, 0, None)

    def _linux_command(self) -> list[str]:
        v = max(0, min(100, self.percent))
        return {
            "pw-play": ["pw-play", f"--volume={v / 100:.2f}", self.path],
            "paplay": ["paplay", f"--volume={round(65536 * v / 100)}", self.path],
            "ffplay": ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(v), self.path],
            "aplay": ["aplay", "-q", self.path],
        }[self.player]

    def play(self) -> bool:
        if sys.platform != "win32":
            if not self.ready or self.percent <= 0:
                return self.ready
            import subprocess
            try:
                subprocess.Popen(self._linux_command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return True
            except OSError:
                return False
        return self.ready and self._mci(f"play {self.ALIAS} from 0") == 0

    def set_volume(self, percent: int) -> bool:
        if sys.platform != "win32":
            self.percent = int(percent)
            return self.ready
        level = max(0, min(1000, int(percent) * 10))  # MCI volume runs 0-1000
        return self.ready and self._mci(f"setaudio {self.ALIAS} volume to {level}") == 0

    def close(self) -> None:
        if sys.platform != "win32":
            self.ready = False
            return
        if self.ready:
            self._mci(f"close {self.ALIAS}")
            self.ready = False


# ----------------------------------------------------------------- toast ---

class Toast:
    """A toast card that slides in at a corner of the screen and fades away.

    It never takes keyboard focus, so you can paste straight into the page you're on.
    Hovering pauses the timer; clicking copies the code again and dismisses it.
    """

    WIDTH = 340
    MARGIN = 16
    DURATION_MS = 5000
    BAR_HEIGHT = 3

    def __init__(self, root: tk.Tk, code_font: str, corner: str = "top-left"):
        self.root = root
        self.corner = corner if corner in CORNERS else "top-left"
        self.job = None
        self.code_text: str | None = None
        self.height = 100
        self.paused = False
        self.u32 = None
        self.duration_ms = self.DURATION_MS

        top = self.top = tk.Toplevel(root)
        top.overrideredirect(True)
        top.configure(bg=BORDER)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.0)
        top.geometry(f"{self.WIDTH}x{self.height}+-4000+-4000")  # parked off-screen until needed

        card = tk.Frame(top, bg=CARD)
        card.pack(fill="both", expand=True, padx=1, pady=1)
        self.bar = tk.Canvas(card, height=self.BAR_HEIGHT, bg=CARD, highlightthickness=0, bd=0)
        self.bar.pack(side="bottom", fill="x")
        self.bar_id = self.bar.create_rectangle(0, 0, self.WIDTH, self.BAR_HEIGHT, fill=ACCENT, width=0)
        tk.Frame(card, bg=ACCENT, width=4).pack(side="left", fill="y")
        body = tk.Frame(card, bg=CARD, padx=14, pady=10)
        body.pack(side="left", fill="both", expand=True)

        self.head = tk.Frame(body, bg=CARD)
        self.head.pack(fill="x")
        self.title = tk.Label(self.head, bg=CARD, fg=ACCENT, font=(UI_FONT, 9, "bold"), anchor="w")
        self.title.pack(side="left")
        tk.Label(self.head, text="OTP Grabber", bg=CARD, fg=DIM, font=(UI_FONT, 8)).pack(side="right")
        self.code = tk.Label(body, bg=CARD, fg=FG, font=(code_font, 24, "bold"), anchor="w")
        self.detail = tk.Label(body, bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", justify="left",
                               wraplength=self.WIDTH - 50)
        self.detail.pack(fill="x")

        top.bind("<Button-1>", lambda e: self._clicked())
        top.bind("<Enter>", lambda e: self._set_paused(True))
        top.bind("<Leave>", lambda e: self._set_paused(self._pointer_inside()))

        self.hwnd = self._make_unfocusable()
        _themed_windows.add(top)
        set_window_corners(top)

    # ---- windows plumbing ----

    def _make_unfocusable(self):
        if sys.platform != "win32":
            return None
        try:
            from ctypes import wintypes
            u32 = ctypes.WinDLL("user32")
            u32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
            u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
            u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
            u32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int, wintypes.UINT)
            u32.SystemParametersInfoW.argtypes = (wintypes.UINT, wintypes.UINT, wintypes.LPVOID, wintypes.UINT)
            self.u32 = u32
            hwnd = window_handle(self.top)
            GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
            u32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                                  u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            return hwnd
        except Exception:
            return None

    def _work_area(self) -> tuple[int, int, int, int]:
        """The desktop area not covered by the taskbar: (left, top, right, bottom)."""
        if self.u32:
            from ctypes import wintypes
            rect = wintypes.RECT()
            if self.u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
                return rect.left, rect.top, rect.right, rect.bottom
        if sys.platform.startswith("linux"):
            area = linux_work_area()
            if area:
                return area
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _bring_to_front(self):
        if self.hwnd:
            HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
            self.u32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
        else:
            self.top.lift()

    # ---- showing / hiding ----

    def show(self, title: str, code: str | None, detail: str, duration_ms: int | None = None):
        self._cancel()
        self.code_text = code.replace(" ", "") if code else None
        self.title.config(text=title)
        if code:
            self.code.config(text=code)
            self.code.pack(fill="x", pady=(2, 0), after=self.head)
        else:
            self.code.pack_forget()
        self.detail.config(text=detail if len(detail) <= 90 else detail[:87] + "…")
        self.bar.coords(self.bar_id, 0, 0, self.WIDTH, self.BAR_HEIGHT)

        self.top.update_idletasks()
        self.height = self.top.winfo_reqheight()
        left, top, right, bottom = self._work_area()
        self.x = left + self.MARGIN if self.corner.endswith("left") else right - self.MARGIN - self.WIDTH
        self.y = top + self.MARGIN if self.corner.startswith("top") else bottom - self.MARGIN - self.height
        self.slide = -1 if self.corner.endswith("left") else 1   # slide in from the nearest edge
        self.duration = self.remaining = float(duration_ms or self.duration_ms)
        self.paused = False
        self._bring_to_front()
        self._animate(0, entering=True)

    def dismiss(self):
        self._cancel()
        self._animate(0, entering=False)

    def _cancel(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None

    def _animate(self, frame: int, entering: bool, frames: int = 12):
        t = frame / frames
        if entering:
            ease = 1 - (1 - t) ** 3
            x = int(self.x + self.slide * 36 * (1 - ease))
            alpha = 0.97 * ease
        else:
            x = self.x
            alpha = 0.97 * (1 - t)
        self.top.geometry(f"{self.WIDTH}x{self.height}+{x}+{self.y}")
        self.top.attributes("-alpha", alpha)
        if frame < frames:
            self.job = self.root.after(15, self._animate, frame + 1, entering, frames)
        elif entering:
            self._last_tick = time.monotonic()
            self.job = self.root.after(40, self._countdown)
        else:
            self.top.geometry(f"{self.WIDTH}x{self.height}+-4000+-4000")
            self.job = None

    def _countdown(self):
        now = time.monotonic()
        if not self.paused:
            self.remaining -= (now - self._last_tick) * 1000
        self._last_tick = now
        if self.remaining <= 0:
            self.job = None
            self._animate(0, entering=False, frames=10)
            return
        self.bar.coords(self.bar_id, 0, 0, self.WIDTH * self.remaining / self.duration, self.BAR_HEIGHT)
        self.job = self.root.after(40, self._countdown)

    def _set_paused(self, paused: bool):
        self.paused = paused

    def _pointer_inside(self) -> bool:
        px, py = self.top.winfo_pointerxy()
        x, y = self.top.winfo_rootx(), self.top.winfo_rooty()
        return x <= px < x + self.top.winfo_width() and y <= py < y + self.top.winfo_height()

    def _clicked(self):
        if self.code_text:
            core.copy_to_clipboard(self.code_text)
        self.dismiss()


# ------------------------------------------------------------- the panel ---

class Panel:
    def __init__(self, root: tk.Tk, start_minimized: bool = False):
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.cfg = core.read_config() or dict(core.DEFAULTS)
        self.history: list[dict] = []          # newest first: {code, sender, subject, account, ts}
        self.recent_codes = core.RecentCodes()  # tells a resent code apart from a duplicate copy
        self.workers: dict[str, dict] = {}     # email -> {"token", "stop"}
        self.token_email: dict[int, str] = {}  # which account a running watcher belongs to
        self.account_status: dict[str, tuple[str, str]] = {}
        self._next_token = 0
        self.running = False
        self.tray = None
        self.code_font = pick_font(root, CODE_FONTS)

        cfg = self.cfg
        STYLE["rounded"] = bool(cfg.get("rounded", True))
        use_theme(cfg.get("theme", "default"))
        self.auto_copy = tk.BooleanVar(value=cfg.get("auto_copy", True))
        self.notify = tk.BooleanVar(value=cfg.get("notify", True))
        self.on_top = tk.BooleanVar(value=cfg.get("always_on_top", False))
        self.sound_on = tk.BooleanVar(value=cfg.get("sound", True))
        self.rounded = tk.BooleanVar(value=STYLE["rounded"])
        self.startup_var = tk.BooleanVar(value=startup_enabled())
        self.volume = int(cfg.get("volume", 100))
        self.phone_on = tk.BooleanVar(value=bool(cfg.get("phone_enabled", False)))
        self.phone_listener: phone.PhoneListener | None = None
        self.phone_error = ""
        self.phone_device = ""
        self.phone_seen = 0.0
        self.phone_last_text = 0.0

        self._build_window()
        self.toast = Toast(root, self.code_font, cfg.get("toast_corner", "top-left"))
        self.toast_seconds = max(2, min(30, int(cfg.get("toast_seconds", 5))))
        self.toast.duration_ms = self.toast_seconds * 1000
        # Your own assets/notification.mp3 if you added one, else the built-in chime.
        custom = asset_path("notification.mp3")
        self.sound = Sound(custom if os.path.exists(custom) else asset_path("chime.wav"))
        self.sound.set_volume(self.volume)
        self._style_tree()
        self._build_tabs()
        self._build_footer()   # packed to the bottom first so the pages can't squeeze it out
        self.pages = {"codes": tk.Frame(self.root, bg=BG), "settings": ScrollArea(self.root)}
        self._build_code_card(self.pages["codes"])
        self._build_history(self.pages["codes"])
        self._build_settings(self.pages["settings"].inner)
        self.show_page("codes")
        self._setup_tray()
        listen_for_show_requests(lambda: self.events.put(("tray", 0, "show")))
        if startup_enabled():
            set_startup(True)  # keep the sign-in entry pointing at wherever the app lives now

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        if sys.platform != "win32":  # X11 sends the wheel as buttons 4 (up) and 5 (down)
            self.root.bind_all("<Button-4>", lambda e: self._on_wheel(e, 120))
            self.root.bind_all("<Button-5>", lambda e: self._on_wheel(e, -120))
        self.root.after(150, self._drain_events)
        self.root.after(1000, self._tick)
        self.root.attributes("-topmost", self.on_top.get())

        if start_minimized:
            self.hide() if self.tray else self.root.iconify()

        if self.phone_on.get():
            self._phone_start()

        if self.accounts:
            self.start()
        else:
            self._status_changed()
            self.root.after(200, self.open_account)

    @property
    def accounts(self) -> list[dict]:
        return self.cfg.get("accounts", [])

    # ---- layout ----

    def _build_window(self):
        r = self.root
        r.title("OTP Grabber")
        r.configure(bg=BG)
        r.geometry("460x700")
        r.minsize(420, 520)
        if ImageTk:
            self._icon_photo = ImageTk.PhotoImage(make_icon_image(64))
            r.iconphoto(True, self._icon_photo)
        r.bind("<Control-c>", lambda e: self.copy_latest())
        r.bind("<Escape>", lambda e: self.on_close())
        dark_title_bar(r)

    def _style_tree(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("Codes.Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                    rowheight=30, borderwidth=0, relief="flat", font=(UI_FONT, 10))
        s.configure("Codes.Treeview.Heading", background=CARD, foreground=DIM, relief="flat",
                    borderwidth=0, font=(UI_FONT, 8, "bold"), padding=(8, 6))
        s.map("Codes.Treeview", background=[("selected", CARD_HI)], foreground=[("selected", FG)])
        s.map("Codes.Treeview.Heading", background=[("active", CARD)])
        s.layout("Codes.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    def _build_tabs(self):
        # The window title bar already shows the app's name and icon, so the top row is
        # just the tabs, with the status badge on the right.
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", padx=22, pady=(14, 0))
        self.pill = StatusPill(bar, on_click=lambda: self.show_page("settings"))
        self.pill.pack(side="right", anchor="n", pady=(0, 6))
        self.tabs = {}
        for key, text in (("codes", "Codes"), ("settings", "Settings")):
            tab = tk.Frame(bar, bg=BG, cursor="hand2")
            tab.pack(side="left", padx=(0, 22))
            label = tk.Label(tab, text=text, bg=BG, fg=MUTED, font=(UI_FONT, 10), cursor="hand2")
            label.pack(pady=(0, 7))
            line = tk.Frame(tab, bg=BG, height=2)
            line.pack(fill="x")
            for widget in (tab, label):
                widget.bind("<Button-1>", lambda e, k=key: self.show_page(k))
            label.bind("<Enter>", lambda e, k=key: self.current_page != k and self.tabs[k][0].config(fg=FG))
            label.bind("<Leave>", lambda e, k=key: self.current_page != k and self.tabs[k][0].config(fg=MUTED))
            self.tabs[key] = (label, line)
        tk.Frame(self.root, bg=RULE, height=1).pack(fill="x", padx=22, pady=(0, 14))
        self.current_page = None

    def show_page(self, key: str):
        if key == "settings" and hasattr(self, "phone_body"):
            self._render_phone()
        if key == self.current_page:
            return
        for page in self.pages.values():
            page.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for k, (label, line) in self.tabs.items():
            active = k == key
            label.config(fg=FG if active else MUTED, font=(UI_FONT, 10, "bold" if active else "normal"))
            line.config(bg=ACCENT if active else BG)
        self.current_page = key

    def _build_code_card(self, parent):
        card = Card(parent, padx=22, pady=18)
        card.pack(fill="x", padx=22)
        box = card.inner

        head = tk.Frame(box, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="LATEST CODE", bg=CARD, fg=DIM, font=(UI_FONT, 8, "bold")).pack(side="left")
        self.age_label = tk.Label(head, text="", bg=CARD, fg=DIM, font=(UI_FONT, 8))
        self.age_label.pack(side="right")

        self.code_label = tk.Label(box, text="––– –––", bg=CARD, fg=TRACK, cursor="hand2",
                                   font=(self.code_font, 36, "bold"), pady=4)
        self.code_label.pack(anchor="w")
        self.code_label.bind("<Button-1>", lambda e: self.copy_latest())

        self.meta_label = tk.Label(box, text="Waiting for a verification email…", bg=CARD, fg=MUTED,
                                   font=(UI_FONT, 9), anchor="w", justify="left", wraplength=360)
        self.meta_label.pack(fill="x")

        actions = tk.Frame(box, bg=CARD)
        actions.pack(fill="x", pady=(14, 0))
        self.copy_button = FlatButton(actions, "Copy code", self.copy_latest, primary=True)
        self.copy_button.pack(side="left")
        self.copy_button.set_enabled(False)
        self.flash_label = tk.Label(actions, text="", bg=CARD, fg=ACCENT, font=(UI_FONT, 9, "bold"))
        self.flash_label.pack(side="left", padx=14)

    def _build_history(self, parent):
        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x", padx=24, pady=(20, 8))
        tk.Label(head, text="Recent", bg=BG, fg=FG, font=(UI_FONT, 10, "bold")).pack(side="left")
        tk.Label(head, text="double-click to copy", bg=BG, fg=DIM, font=(UI_FONT, 8)).pack(side="right")

        card = Card(parent, padx=10, pady=8, fill_height=True)
        card.pack(fill="both", expand=True, padx=22)
        box = card.inner

        self.tree = ttk.Treeview(box, columns=("code", "from", "when"), show="headings",
                                 style="Codes.Treeview", selectmode="browse")
        for col, title, width, anchor, stretch in (("code", "CODE", 110, "w", False),
                                                   ("from", "FROM", 160, "w", True),
                                                   ("when", "WHEN", 80, "e", False)):
            self.tree.heading(col, text=title, anchor=anchor)
            self.tree.column(col, width=width, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("old", foreground=DIM)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self._copy_selected)
        self.tree.bind("<Return>", self._copy_selected)

        self.empty_label = tk.Label(box, text="Codes you receive will show up here.",
                                    bg=CARD, fg=DIM, font=(UI_FONT, 9))
        self.empty_label.place(relx=0.5, rely=0.55, anchor="center")

    def _build_footer(self):
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(side="bottom", fill="x", padx=22, pady=(14, 16))
        self.toggle_button = FlatButton(bar, "Start watching", self.toggle)
        self.toggle_button.pack(side="left")
        self.account_label = tk.Label(bar, text="", bg=BG, fg=DIM, font=(UI_FONT, 9))
        self.account_label.pack(side="right")

    def _build_settings(self, parent):
        def section(title, top_pad=0):
            tk.Label(parent, text=title, bg=BG, fg=DIM, font=(UI_FONT, 8, "bold")).pack(
                anchor="w", padx=24, pady=(top_pad, 6))
            card = Card(parent, padx=18, pady=6)
            card.pack(fill="x", padx=22, pady=(0, 14))
            return card.inner

        def divider(box):
            tk.Frame(box, bg=RAISED, height=1).pack(fill="x")

        def toggle(box, text, var, command, hint):
            Toggle(box, text, var, command, hint).pack(fill="x", pady=6)

        # Accounts
        self.accounts_box = section("EMAIL ACCOUNTS")

        # Phone
        box = section("PHONE")
        toggle(box, "Codes from my phone's texts", self.phone_on, self._phone_toggled,
               "Your Android phone sends codes from texts and WhatsApp")
        self.phone_body = tk.Frame(box, bg=CARD)
        self._build_phone(self.phone_body)

        # Notifications
        box = section("NOTIFICATIONS")
        toggle(box, "Popup", self.notify, self._popup_toggled, "Show a card on screen when a code arrives")
        divider(box)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=8)
        text_box = tk.Frame(row, bg=CARD)
        text_box.pack(side="left", fill="x", expand=True)
        tk.Label(text_box, text="Popup position", bg=CARD, fg=FG, font=(UI_FONT, 10), anchor="w").pack(fill="x")
        self.corner_hint = tk.Label(text_box, text=CORNER_NAMES[self.toast.corner], bg=CARD, fg=DIM,
                                    font=(UI_FONT, 8), anchor="w")
        self.corner_hint.pack(fill="x")
        CornerPicker(row, self.toast.corner, self._corner_picked).pack(side="right")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(0, 10))
        self.duration_name = tk.Label(row, text="Show for", bg=CARD, fg=MUTED, font=(UI_FONT, 9))
        self.duration_name.pack(side="left", padx=(0, 6))
        self.duration_slider = Slider(row, self.toast_seconds, self._duration_changed, self._duration_released,
                                      lo=2, hi=30)
        self.duration_slider.pack(side="left", fill="x", expand=True)
        self.duration_label = tk.Label(row, text=f"{self.toast_seconds} sec", bg=CARD, fg=FG, font=(UI_FONT, 9),
                                       width=6, anchor="e")
        self.duration_label.pack(side="left")
        self.preview_button = FlatButton(row, "Preview", self._preview_popup, small=True)
        self.preview_button.pack(side="left", padx=(10, 0))
        divider(box)
        toggle(box, "Sound", self.sound_on, self._sound_toggled, "Play a chime with each new code")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="Volume", bg=CARD, fg=MUTED, font=(UI_FONT, 9)).pack(side="left", padx=(0, 6))
        self.volume_slider = Slider(row, self.volume, self._volume_changed, self._volume_released)
        self.volume_slider.pack(side="left", fill="x", expand=True)
        self.volume_label = tk.Label(row, text=f"{self.volume}%", bg=CARD, fg=FG, font=(UI_FONT, 9),
                                     width=5, anchor="e")
        self.volume_label.pack(side="left")
        self.test_sound_button = FlatButton(row, "Test", self.sound.play, small=True)
        self.test_sound_button.pack(side="left", padx=(10, 0))
        self._refresh_sound_controls()
        self._refresh_popup_controls()

        # Behaviour
        box = section("BEHAVIOUR")
        toggle(box, "Copy automatically", self.auto_copy, self._save_prefs,
               "Put new codes straight on the clipboard")
        divider(box)
        toggle(box, "Keep window on top", self.on_top, self._apply_on_top,
               "Stay above other windows while it's open")
        divider(box)
        toggle(box, STARTUP_LABEL, self.startup_var, self._startup_toggled,
               "Open quietly in the tray when you sign in")

        # Appearance
        box = section("APPEARANCE")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=8)
        text_box = tk.Frame(row, bg=CARD)
        text_box.pack(side="left", fill="x", expand=True)
        tk.Label(text_box, text="Theme", bg=CARD, fg=FG, font=(UI_FONT, 10), anchor="w").pack(fill="x")
        tk.Label(text_box, text="Colours for this window and the popups", bg=CARD, fg=DIM,
                 font=(UI_FONT, 8), anchor="w").pack(fill="x")
        self.theme_buttons = {}
        for key in reversed(list(THEMES)):  # packed from the right
            button = FlatButton(row, THEME_NAMES[key], lambda k=key: self.set_theme(k), small=True,
                                primary=key == THEME["name"])
            button.pack(side="right", padx=(6, 0))
            self.theme_buttons[key] = button
        divider(box)
        toggle(box, "Rounded corners", self.rounded, self._rounded_toggled,
               "Turn off for square corners everywhere")

        tk.Frame(parent, bg=BG, height=6).pack()
        self._render_accounts()
        self._render_phone()

    def _build_phone(self, body):
        tk.Frame(body, bg=RAISED, height=1).pack(fill="x")
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=(12, 6))
        # Dark-on-white so every phone camera can read it.
        self.qr_label = tk.Label(row, bg="white", bd=0)
        self.qr_label.pack(side="left", anchor="n")
        info = tk.Frame(row, bg=CARD)
        info.pack(side="left", fill="both", expand=True, padx=(14, 0))
        tk.Label(info, text="Scan with your phone's camera", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(info, text="It opens a page where you install the app and pair it. "
                            "The phone has to be on the same Wi-Fi as this PC.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 8), anchor="w", justify="left",
                 wraplength=200).pack(fill="x", pady=(3, 8))
        self.phone_status = tk.Label(info, text="", bg=CARD, fg=DIM, font=(UI_FONT, 8), anchor="w",
                                     justify="left", wraplength=200)
        self.phone_status.pack(fill="x")
        buttons = tk.Frame(body, bg=CARD)
        buttons.pack(fill="x", pady=(4, 12))
        self.phone_copy_button = FlatButton(buttons, "Copy address", self._copy_phone_address, small=True)
        self.phone_copy_button.pack(side="left")
        self.phone_key_button = FlatButton(buttons, "New key", lambda: None, small=True)
        self.phone_key_button.command = lambda: self._ask_new_key(self.phone_key_button)
        self.phone_key_button.pack(side="left", padx=(6, 0))
        tk.Label(buttons, text="A new key unpairs your phone", bg=CARD, fg=DIM,
                 font=(UI_FONT, 8)).pack(side="left", padx=10)

    def _render_phone(self):
        if not self.phone_on.get():
            self.phone_body.pack_forget()
            return
        self.phone_body.pack(fill="x")
        ip, port, key = phone.lan_ip(), self.phone_port, self.phone_key
        url = phone.setup_url(ip, port, key)
        if url != getattr(self, "_qr_url", None):
            self._qr_url = url
            self._qr_image = self._make_qr(url)
            self.qr_label.config(image=self._qr_image or "", text="" if self._qr_image else url,
                                 width=0 if self._qr_image else 24)
        if self.phone_error:
            text, color = self.phone_error, RED
        elif self.phone_last_text:
            text, color = f"Paired with {self.phone_device or 'your phone'}  ·  last code {ago(self.phone_last_text)}", ACCENT
        elif self.phone_seen:
            text, color = f"Paired with {self.phone_device or 'your phone'}  ·  no codes yet", ACCENT
        else:
            if sys.platform == "win32":
                hint = "If Windows asks about network access for OTP Grabber, click Allow."
            else:
                hint = f"If a firewall is on, allow port {port} (sudo ufw allow {port}/tcp)."
            text, color = f"Waiting for your phone on {ip}:{port}. {hint}", AMBER
        self.phone_status.config(text=text, fg=color)

    def _make_qr(self, url: str):
        if not (qrcode and ImageTk):
            return None
        qr = qrcode.QRCode(box_size=1, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(url)
        qr.make(fit=True)
        ink = FG if THEME["name"] in LIGHT_THEMES else BG  # always the theme's darkest colour
        img = qr.make_image(fill_color=ink, back_color="white").get_image().convert("RGB")
        scale = max(2, 140 // img.width)
        return ImageTk.PhotoImage(img.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST))

    @property
    def phone_port(self) -> int:
        return int(self.cfg.get("phone_port") or phone.DEFAULT_PORT)

    @property
    def phone_key(self) -> str:
        if not self.cfg.get("phone_key"):
            self.cfg["phone_key"] = phone.new_key()
            self._save_prefs()
        return self.cfg["phone_key"]

    def _phone_start(self):
        self._phone_stop()
        put = self.events.put
        listener = phone.PhoneListener(
            self.phone_port, self.phone_key,
            on_text=lambda code, sender, text, source: put(("phone_text", 0, (code, sender, text, source))),
            on_ping=lambda device: put(("phone_ping", 0, device)),
            apk_path=asset_path(phone.APK_NAME))
        try:
            listener.start()
        except OSError:
            self.phone_error = (f"Port {self.phone_port} is being used by another program, so your phone "
                                "can't connect. Close that program and turn this off and on again.")
        else:
            self.phone_error = ""
            self.phone_listener = listener

    def _phone_stop(self):
        if self.phone_listener:
            self.phone_listener.stop()
            self.phone_listener = None

    def _phone_toggled(self):
        if self.phone_on.get():
            self._phone_start()
        else:
            self._phone_stop()
            self.phone_error = ""
        self._save_prefs()
        self._render_phone()

    def _copy_phone_address(self):
        url = phone.setup_url(phone.lan_ip(), self.phone_port, self.phone_key)
        if core.copy_to_clipboard(url):
            self.phone_copy_button.set_text("Copied")
            self.root.after(1800, lambda: self.phone_copy_button.set_text("Copy address"))

    def _ask_new_key(self, button: FlatButton):
        if getattr(button, "armed", False):
            button.armed = False
            button.set_text("New key")
            button.set_variant("secondary")
            self.cfg["phone_key"] = phone.new_key()
            self.phone_device, self.phone_seen, self.phone_last_text = "", 0.0, 0.0
            self._save_prefs()
            if self.phone_on.get():
                self._phone_start()
            self._render_phone()
            return
        button.armed = True
        button.set_text("Confirm new key")
        button.set_variant("danger")

        def disarm():
            try:
                if button.armed:
                    button.armed = False
                    button.set_text("New key")
                    button.set_variant("secondary")
            except tk.TclError:
                pass

        self.root.after(3500, disarm)

    def _render_accounts(self):
        box = self.accounts_box
        for child in box.winfo_children():
            child.destroy()

        if not self.accounts:
            tk.Label(box, text="No inbox linked yet.", bg=CARD, fg=MUTED, font=(UI_FONT, 10),
                     anchor="w").pack(fill="x", pady=(10, 2))
        for i, account in enumerate(self.accounts):
            if i:
                tk.Frame(box, bg=RAISED, height=1).pack(fill="x")
            email = account["email"]
            kind, message = self._account_state(email)
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=8)
            dot = tk.Canvas(row, width=10, height=10, bg=CARD, highlightthickness=0)
            if STYLE["rounded"]:
                dot.create_oval(1, 1, 9, 9, fill=STATUS_COLORS.get(kind, DIM), outline="")
            else:
                dot.create_rectangle(1, 1, 9, 9, fill=STATUS_COLORS.get(kind, DIM), outline="")
            dot.pack(side="left", padx=(0, 10), pady=(4, 0), anchor="n")
            info = tk.Frame(row, bg=CARD)
            info.pack(side="left", fill="x", expand=True)
            tk.Label(info, text=email, bg=CARD, fg=FG, font=(UI_FONT, 10), anchor="w").pack(fill="x")
            if kind == "error":
                sub, color = message, RED
            elif kind in ("connecting", "retrying"):
                sub, color = STATUS_TEXT[kind], AMBER
            else:
                sub, color = f"{account['host']}  ·  {account['folder']}", DIM
            tk.Label(info, text=sub, bg=CARD, fg=color, font=(UI_FONT, 8), anchor="w", justify="left",
                     wraplength=200).pack(fill="x")
            remove = FlatButton(row, "Remove", lambda: None, small=True)
            remove.command = lambda b=remove, e=email: self._ask_remove(b, e)
            remove.pack(side="right")
            FlatButton(row, "Edit", lambda a=account: self.open_account(a), small=True).pack(side="right", padx=(0, 6))

        tk.Frame(box, bg=RAISED, height=1).pack(fill="x", pady=(2, 0))
        add = tk.Frame(box, bg=CARD)
        add.pack(fill="x", pady=10)
        FlatButton(add, "+  Add inbox" if self.accounts else "+  Link an inbox", lambda: self.open_account(),
                   small=True, primary=not self.accounts).pack(side="left")
        tk.Label(add, text="Codes from every inbox show up here", bg=CARD, fg=DIM,
                 font=(UI_FONT, 8)).pack(side="left", padx=10)

    def _ask_remove(self, button: FlatButton, email: str):
        if getattr(button, "armed", False):
            self.remove_account(email)
            return
        button.armed = True
        button.set_text("Confirm remove")
        button.set_variant("danger")

        def disarm():
            try:
                button.armed = False
                button.set_text("Remove")
                button.set_variant("secondary")
            except tk.TclError:
                pass

        self.root.after(3500, disarm)

    # ---- settings actions ----

    def _volume_changed(self, value: int):
        self.volume = value
        self.volume_label.config(text=f"{value}%")
        self.sound.set_volume(value)

    def _volume_released(self, value: int):
        self.sound.play()  # a preview at the new volume
        self._save_prefs()

    def _refresh_sound_controls(self):
        on = self.sound_on.get()
        self.volume_slider.set_enabled(on)
        self.volume_label.config(fg=FG if on else DIM)
        self.test_sound_button.set_enabled(on)

    def _sound_toggled(self):
        if self.sound_on.get():
            self.sound.play()  # a preview, so you know what it sounds like
        self._refresh_sound_controls()
        self._save_prefs()

    def _duration_changed(self, seconds: int):
        self.toast_seconds = seconds
        self.toast.duration_ms = seconds * 1000
        self.duration_label.config(text=f"{seconds} sec")

    def _duration_released(self, seconds: int):
        self._save_prefs()
        self._preview_popup()

    def _preview_popup(self):
        s = self.toast_seconds
        self.toast.show("Preview", group_code("123456"), f"This popup stays up for {s} second{'s' * (s != 1)}.")

    def _popup_toggled(self):
        self._refresh_popup_controls()
        self._save_prefs()

    def _refresh_popup_controls(self):
        on = self.notify.get()
        self.duration_slider.set_enabled(on)
        self.duration_label.config(fg=FG if on else DIM)
        self.preview_button.set_enabled(on)

    def _corner_picked(self, corner: str):
        self.toast.corner = corner
        self.corner_hint.config(text=CORNER_NAMES[corner])
        self._save_prefs()
        self.toast.show("Popup position", None, f"New codes will pop up here ({CORNER_NAMES[corner].lower()}).",
                        duration_ms=2500)

    def _rounded_toggled(self):
        set_rounded(self.rounded.get())
        self._render_accounts()
        self._save_prefs()

    def set_theme(self, name: str):
        """Switch themes on the spot: recolour every open window and redraw the custom widgets."""
        if name not in THEMES or name == THEME["name"]:
            return
        old, new = THEMES[THEME["name"]], THEMES[name]
        swap = {old[key].lower(): new[key] for key in old}
        use_theme(name)
        recolor(self.root, swap)               # the panel, the popup and any open dialog
        for widget in list(_themed_widgets):   # canvases that draw themselves from the colour globals
            try:
                widget.redraw()
            except tk.TclError:
                pass
        for window in list(_title_bar_windows):
            try:
                dark_title_bar(window)
            except tk.TclError:
                pass
        self._style_tree()
        self.tree.tag_configure("old", foreground=DIM)
        if ImageTk:
            self._icon_photo = ImageTk.PhotoImage(make_icon_image(64))
            self.root.iconphoto(True, self._icon_photo)
        self._qr_url = None                    # the QR code is drawn in the background colour
        for key, button in self.theme_buttons.items():
            button.set_primary(key == name)
        self._status_changed()                 # tray icon, status badge and account rows
        self._render_phone()
        self._save_prefs()

    def _startup_toggled(self):
        try:
            set_startup(self.startup_var.get())
        except OSError:
            self.startup_var.set(startup_enabled())
        if self.tray:
            self.tray.update_menu()

    def _apply_on_top(self):
        self.root.attributes("-topmost", self.on_top.get())
        self._save_prefs()

    def _save_prefs(self):
        self.cfg.update(auto_copy=self.auto_copy.get(), notify=self.notify.get(),
                        always_on_top=self.on_top.get(), sound=self.sound_on.get(), volume=self.volume,
                        rounded=self.rounded.get(), toast_corner=self.toast.corner,
                        toast_seconds=self.toast_seconds, phone_enabled=self.phone_on.get(),
                        theme=THEME["name"])
        try:
            core.save_config(self.cfg)
        except OSError:
            pass

    # ---- watchers ----

    def start(self):
        """Start watching every linked inbox."""
        self.cfg = core.read_config() or self.cfg
        if not self.accounts:
            self.open_account()
            return
        self.running = True
        for account in self.accounts:
            self._start_worker(account)
        self._status_changed()

    def stop(self):
        for email in list(self.workers):
            self._stop_worker(email)
        self.running = False
        self._status_changed()

    def toggle(self):
        self.stop() if self.running else self.start()

    def _start_worker(self, account: dict):
        email = account["email"]
        self._stop_worker(email)
        password = core.find_password(email)
        if not password:
            self.account_status[email] = ("error", "No saved password. Click Edit to add it.")
            return
        self._next_token += 1
        token = self._next_token
        stop_event = threading.Event()
        self.workers[email] = {"token": token, "stop": stop_event}
        self.token_email[token] = email
        self.account_status[email] = ("connecting", STATUS_TEXT["connecting"])
        threading.Thread(target=self._worker, args=(core.watch_config(self.cfg, account), password,
                                                    stop_event, token), daemon=True).start()

    def _stop_worker(self, email: str):
        worker = self.workers.pop(email, None)
        if worker:
            worker["stop"].set()
            self.token_email.pop(worker["token"], None)

    def _worker(self, cfg, password, stop_event, token):
        put = self.events.put
        try:
            core.watch(cfg, password,
                       on_code=lambda c, s, subj: put(("code", token, (c, s, subj))),
                       on_status=lambda kind, msg: put(("status", token, (kind, msg))),
                       stop=stop_event)
        except core.LoginFailed:
            put(("status", token, ("error", "Login failed: the app password was turned down. "
                                            "Make a new one, then Edit.")))
            put(("halted", token, None))
        except Exception as exc:
            message = f"Stopped: {exc}"
            put(("status", token, ("error", message)))
            put(("halted", token, None))

    def _drain_events(self):
        changed = False
        try:
            while True:
                kind, token, payload = self.events.get_nowait()
                if kind == "tray":
                    self._tray_action(payload)
                    continue
                if kind == "setup":
                    payload()
                    continue
                if kind == "phone_ping":
                    self.phone_seen = time.time()
                    self.phone_device = payload or self.phone_device
                    self._render_phone()
                    continue
                if kind == "phone_text":
                    self._on_phone_text(*payload)
                    continue
                email = self.token_email.get(token)
                if email is None:
                    continue  # from a watcher we already stopped
                if kind == "code":
                    self._on_code(*payload, account=email)
                elif kind == "status" and payload[0] != "stopped":
                    self.account_status[email] = payload
                    changed = True
                elif kind == "halted":
                    self.workers.pop(email, None)
                    self.token_email.pop(token, None)
                    changed = True
                    self._warn_inbox_stopped(email)
        except queue.Empty:
            pass
        if changed:
            self._status_changed()
        self.root.after(150, self._drain_events)

    def _warn_inbox_stopped(self, email: str):
        """An inbox stopped being watched by itself (a rejected password, ...): say so, loudly enough to see.

        The window may be hidden in the tray, where the status line alone goes unnoticed until a code is missed.
        """
        state = self.account_status.get(email)
        if not state or state[0] != "error":
            return
        message = state[1]
        detail = message if len(self.accounts) == 1 else f"{email}: {message}"
        self.toast.show("Stopped checking email", None, detail, duration_ms=20000)
        threading.Thread(target=core.notify, args=(f"OTP Grabber stopped checking {email}", message),
                         daemon=True).start()

    def _on_phone_text(self, code, sender, text, source="sms"):
        self.phone_seen = time.time()
        if code and (self.running or not self.accounts):  # Pause pauses the phone too
            self.phone_last_text = time.time()
            kind = "WhatsApp message" if source == "whatsapp" else "Text message"
            self._on_code(code, sender or kind, kind, account=self.phone_device or "your phone",
                          source=f"phone:{source}")
        self._render_phone()

    def _on_code(self, code, sender, subject, account="", source=None):
        if not self.recent_codes.is_new(code, source or account):
            return  # another copy of a code already shown (e.g. one email reaching two linked inboxes)
        now = time.time()
        entry = {"code": code, "sender": sender, "subject": subject, "account": account, "ts": now}
        self.history.insert(0, entry)
        del self.history[50:]
        self.tree.insert("", 0, iid=str(entry["ts"]), values=(code, sender, "just now"))
        for iid in self.tree.get_children()[50:]:
            self.tree.delete(iid)
        self.empty_label.place_forget()
        self._show_latest()

        if self.phone_listener:
            is_email = account and "@" in account
            self.phone_listener.publish(code, sender, subject, account if is_email else "")

        copied = self.auto_copy.get() and core.copy_to_clipboard(code)
        if copied:
            self._flash("Copied to clipboard")
        if self.notify.get():
            detail = f"{sender}  ·  {subject}" if subject else sender
            if len(self.accounts) > 1:
                detail = f"{sender}  →  {account}"
            self.toast.show("Copied to clipboard" if copied else "Verification code", group_code(code), detail)
        if self.sound_on.get():
            self.sound.play()

    # ---- display ----

    def _account_state(self, email: str) -> tuple[str, str]:
        state = self.account_status.get(email)
        if state and state[0] == "error":
            return state
        if not self.running:
            return "stopped", STATUS_TEXT["stopped"]
        return state or ("connecting", STATUS_TEXT["connecting"])

    def _overall_state(self) -> tuple[str, str]:
        n = len(self.accounts)
        if not n:
            return "stopped", "No inbox linked"
        states = [self._account_state(a["email"])[0] for a in self.accounts]
        if "error" in states:
            bad = states.count("error")
            return "error", STATUS_TEXT["error"] if n == 1 else f"{bad} of {n} need attention"
        if not self.running:
            return "stopped", "Paused"
        if "retrying" in states:
            return "retrying", STATUS_TEXT["retrying"]
        if "connecting" in states:
            return "connecting", STATUS_TEXT["connecting"]
        return "watching", "Watching" if n == 1 else f"Watching {n} inboxes"

    def _status_changed(self):
        kind, text = self._overall_state()
        self.pill.set(kind, text)
        self.toggle_button.set_text("Pause" if self.running else "Start watching")
        self.toggle_button.set_primary(not self.running and bool(self.accounts))
        self.toggle_button.set_enabled(bool(self.accounts))
        n = len(self.accounts)
        self.account_label.config(text="" if not n else self.accounts[0]["email"] if n == 1 else f"{n} inboxes")
        self._render_accounts()
        if self.tray:
            self.tray.icon = make_icon_image(64, active=kind == "watching")
            self.tray.title = f"OTP Grabber: {text}"
            self.tray.update_menu()

    def _show_latest(self):
        if not self.history:
            return
        e = self.history[0]
        fresh = time.time() - e["ts"] < self.cfg.get("max_age_minutes", 10) * 60
        self.code_label.config(text=group_code(e["code"]), fg=FG if fresh else DIM)
        subject = e["subject"] if len(e["subject"]) < 60 else e["subject"][:57] + "…"
        meta = f"{e['sender']}  ·  {subject}"
        if len(self.accounts) > 1 and e.get("account"):
            meta += f"\nto {e['account']}"
        self.meta_label.config(text=meta)
        self.age_label.config(text=ago(e["ts"]) if fresh else f"{ago(e['ts'])} · probably expired")
        self.copy_button.set_enabled(True)

    def _tick(self):
        if self.history:
            self._show_latest()
            limit = self.cfg.get("max_age_minutes", 10) * 60
            for e in self.history:
                iid = str(e["ts"])
                if self.tree.exists(iid):
                    self.tree.set(iid, "when", ago(e["ts"]))
                    self.tree.item(iid, tags=("old",) if time.time() - e["ts"] > limit else ())
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self.current_page == "settings" and self.phone_on.get() and self._ticks % 5 == 0:
            self._render_phone()  # keeps "last code 2 min ago" current and follows Wi-Fi address changes
        self.root.after(1000, self._tick)

    def _flash(self, text):
        self.flash_label.config(text=text)
        if getattr(self, "_flash_job", None):
            self.root.after_cancel(self._flash_job)
        self._flash_job = self.root.after(2500, lambda: self.flash_label.config(text=""))

    def _on_wheel(self, event, delta=None):
        try:
            widget = self.root.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return
        area = self.pages["settings"]
        if self.current_page == "settings" and area.contains(widget):
            area.scroll(delta if delta is not None else event.delta)

    # ---- actions ----

    def copy_latest(self):
        if self.history and core.copy_to_clipboard(self.history[0]["code"]):
            self._flash("Copied to clipboard")

    def _copy_selected(self, event=None):
        sel = self.tree.selection()
        if sel and core.copy_to_clipboard(self.tree.set(sel[0], "code")):
            self._flash(f"Copied {self.tree.set(sel[0], 'code')}")

    def open_account(self, account: dict | None = None):
        AccountDialog(self, account)

    def account_saved(self, cfg: dict, old_email: str | None, new_email: str):
        first = not self.accounts
        self.cfg = cfg
        self._save_prefs()
        if old_email and old_email.lower() != new_email.lower():
            self._stop_worker(old_email)
            self.account_status.pop(old_email, None)
        self.account_status.pop(new_email, None)
        account = next(a for a in self.accounts if a["email"].lower() == new_email.lower())
        if self.running or first:
            self.running = True
            self._start_worker(account)
        self._status_changed()

    def remove_account(self, email: str):
        self._stop_worker(email)
        self.account_status.pop(email, None)
        self.cfg = core.remove_account(email)
        self._save_prefs()
        if not self.accounts:
            self.running = False
        self._status_changed()

    # ---- window / tray ----

    def on_close(self):
        if self.tray:
            self.hide()
            if not getattr(self, "_told_about_tray", False):
                self._told_about_tray = True
                self.toast.show("Still running in the tray", None,
                                "OTP Grabber keeps watching for codes. Right-click the tray icon to quit.")
        else:
            self.quit()

    def hide(self):
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def quit(self):
        for email in list(self.workers):
            self._stop_worker(email)
        self._phone_stop()
        self.sound.close()
        if self.tray:
            self.tray.stop()
        self.root.destroy()

    def _setup_tray(self):
        if not pystray:
            return
        post = lambda action: (lambda icon, item: self.events.put(("tray", 0, action)))
        menu = pystray.Menu(
            pystray.MenuItem("Show panel", post("show"), default=True),
            pystray.MenuItem("Copy latest code", post("copy"), enabled=lambda item: bool(self.history)),
            pystray.MenuItem(lambda item: "Pause" if self.running else "Start", post("toggle")),
            pystray.MenuItem(STARTUP_LABEL, post("startup"), checked=lambda item: startup_enabled()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", post("quit")),
        )
        self.tray = pystray.Icon("otp-grabber", make_icon_image(64, active=False), "OTP Grabber", menu)
        self.tray.run_detached()

    def _tray_action(self, action):
        if action == "startup":
            set_startup(not startup_enabled())
            self.startup_var.set(startup_enabled())
            if self.tray:
                self.tray.update_menu()
            return
        {"show": self.show, "copy": self.copy_latest, "toggle": self.toggle, "quit": self.quit}[action]()


# -------------------------------------------------------- account dialog ---

class AccountDialog:
    """Add a new inbox, or edit one that's already linked."""

    def __init__(self, panel: Panel, account: dict | None = None):
        self.panel = panel
        self.account = account
        account = account or {}
        self.has_saved_password = bool(account.get("email") and core.find_password(account["email"]))
        self.host_edited = bool(account.get("host"))
        self.first_account = not panel.accounts
        title = "Edit inbox" if self.account else "Connect your email" if self.first_account else "Add an inbox"

        top = self.top = tk.Toplevel(panel.root)
        top.title(title)
        top.configure(bg=BG)
        top.resizable(False, False)
        top.transient(panel.root)
        top.attributes("-topmost", panel.on_top.get())
        if ImageTk:
            top.iconphoto(False, panel._icon_photo)
        dark_title_bar(top)
        panel.show()

        body = tk.Frame(top, bg=BG, padx=24, pady=20)
        body.pack(fill="both")
        tk.Label(body, text=title, bg=BG, fg=FG, font=(UI_FONT, 13, "bold")).pack(anchor="w")
        tk.Label(body, text="OTP Grabber reads the inbox (read-only) to find login codes.",
                 bg=BG, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w", pady=(2, 14))

        self.email = self._field(body, "Email address", account.get("email", ""))
        self.host = self._field(body, "IMAP server", account.get("host", ""))
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x")
        self.port = self._field(row, "Port", str(account.get("port", 993)), side="left", width=8)
        self.folder = self._field(row, "Folder", account.get("folder", "INBOX"), side="left", padx=(12, 0))
        self.password = self._field(
            body, "App password" + ("  (leave blank to keep the saved one)" if self.has_saved_password else ""),
            "", show="•")

        self.help = tk.Label(body, text="", bg=BG, fg=MUTED, font=(UI_FONT, 9), justify="left",
                             wraplength=330, anchor="w")
        self.help.pack(fill="x", pady=(2, 0))
        self.link = tk.Label(body, text="", bg=BG, fg=ACCENT, font=(UI_FONT, 9, "underline"),
                             cursor="hand2", anchor="w")
        self.link.pack(fill="x")
        self.link.bind("<Button-1>", lambda e: self.link_url and webbrowser.open(self.link_url))
        self.link_url = None

        self.startup = tk.BooleanVar(value=startup_enabled() or self.first_account)
        if self.first_account:
            Toggle(body, STARTUP_LABEL, self.startup,
                   hint="Open quietly in the tray when you sign in").pack(fill="x", pady=(14, 0))

        self.result = tk.Label(body, text="", bg=BG, fg=MUTED, font=(UI_FONT, 9), justify="left",
                               wraplength=330, anchor="w")
        self.result.pack(fill="x", pady=(10, 0))

        buttons = tk.Frame(body, bg=BG)
        buttons.pack(fill="x", pady=(14, 0))
        self.save_button = FlatButton(buttons, "Test & save", self.save, primary=True)
        self.save_button.pack(side="right")
        FlatButton(buttons, "Cancel", top.destroy).pack(side="right", padx=(0, 8))

        self.email.bind("<KeyRelease>", lambda e: self._email_changed())
        self.host.bind("<KeyRelease>", lambda e: setattr(self, "host_edited", True))
        top.bind("<Return>", lambda e: self.save())
        top.bind("<Escape>", lambda e: top.destroy())
        self._email_changed()

        top.update_idletasks()
        x = panel.root.winfo_rootx() + (panel.root.winfo_width() - top.winfo_width()) // 2
        y = panel.root.winfo_rooty() + 40
        top.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        top.after(50, self._grab)
        (self.password if account.get("email") else self.email).focus_set()

    def _grab(self):
        try:
            self.top.grab_set()  # modal
        except tk.TclError:
            if self.top.winfo_exists():
                self.top.after(100, self._grab)

    def _field(self, parent, label, value, show=None, side=None, width=None, padx=0):
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(side=side or "top", fill="x", expand=bool(side and not width), padx=padx, pady=(0, 10))
        tk.Label(wrap, text=label, bg=BG, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w", pady=(0, 3))
        box = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
        box.pack(fill="x")
        entry = tk.Entry(box, bg=CARD, fg=FG, insertbackground=FG, relief="flat", font=(UI_FONT, 10),
                         bd=0, highlightthickness=0, show=show or "", width=width or 36)
        entry.pack(fill="x", padx=8, ipady=6)
        entry.bind("<FocusIn>", lambda e: box.config(highlightbackground=ACCENT))
        entry.bind("<FocusOut>", lambda e: box.config(highlightbackground=BORDER))
        entry.insert(0, value)
        return entry

    def _email_changed(self):
        address = self.email.get().strip()
        domain = core.domain_of(address)
        if not self.host_edited and domain:
            self.host.delete(0, "end")
            self.host.insert(0, core.guess_host(address))

        self.link_url = None
        if domain in core.MICROSOFT_DOMAINS:
            self.help.config(text=core.MICROSOFT_HELP, fg=AMBER)
            self.save_button.set_enabled(False)
        else:
            self.save_button.set_enabled(True)
            text, url = core.APP_PASSWORD_HELP.get(
                domain, ("Use an app password if your provider offers one, rather than your main password.", None))
            self.help.config(text=text, fg=MUTED)
            self.link_url = url
        self.link.config(text=("Create an app password ↗" if self.link_url else ""))

    def save(self):
        if not self.save_button.enabled:
            return
        address = self.email.get().strip()
        host = self.host.get().strip()
        folder = self.folder.get().strip() or "INBOX"
        password = self.password.get().replace(" ", "")
        old_email = self.account["email"] if self.account else None
        try:
            port = int(self.port.get().strip() or 993)
        except ValueError:
            return self._show_result("Port must be a number.", RED)
        if "@" not in address or not host:
            return self._show_result("Enter the email address and IMAP server.", RED)
        taken = {a["email"].lower() for a in self.panel.accounts} - {(old_email or "").lower()}
        if address.lower() in taken:
            return self._show_result("That inbox is already linked. Use Edit on it instead.", RED)
        if not password:
            password = core.find_password(address) if old_email and old_email.lower() == address.lower() else None
            if not password:
                return self._show_result("Enter the app password.", RED)

        self.save_button.set_enabled(False)
        self._show_result("Connecting…", MUTED)
        events = self.panel.events

        def work():
            try:
                cfg = core.test_and_save(address, host, port, folder, password, replace=old_email)
                events.put(("setup", 0, lambda: self._done(cfg, old_email, address)))
            except core.LoginFailed as exc:
                message = f"Login failed: {exc}"
                events.put(("setup", 0, lambda: self._failed(message)))
            except Exception as exc:
                message = f"Couldn't connect to {host}:{port}: {exc}"
                events.put(("setup", 0, lambda: self._failed(message)))

        threading.Thread(target=work, daemon=True).start()

    def _show_result(self, text, color):
        self.result.config(text=text, fg=color)

    def _failed(self, message):
        if self.top.winfo_exists():
            self._show_result(message, RED)
            self.save_button.set_enabled(True)

    def _done(self, cfg, old_email, new_email):
        if self.first_account:
            try:
                set_startup(self.startup.get())
            except OSError:
                pass
            self.panel.startup_var.set(startup_enabled())
        if self.top.winfo_exists():
            self.top.destroy()
        self.panel.account_saved(cfg, old_email, new_email)


# ------------------------------------------------------------------ main ---

def main():
    if not claim_single_instance():
        return  # already running: the running copy brings its window forward
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI screens
        except Exception:
            pass
        if not getattr(sys, "frozen", False):  # running as a script: don't show up as "Python"
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OTPGrabber.Panel")
            except Exception:
                pass

    root = tk.Tk(className="otp-grabber")  # Linux desktops match this to otp-grabber.desktop
    global UI_FONT
    UI_FONT = pick_font(root, UI_FONTS)
    Panel(root, start_minimized="--minimized" in sys.argv)
    root.mainloop()


if __name__ == "__main__":
    main()
