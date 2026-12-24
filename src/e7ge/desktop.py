"""The app as a Windows desktop window, and keeping that window behind the game during a run.

The window is pywebview (Edge WebView2, built into Windows 11) showing the same pages the browser
did, served by `server.py` on 127.0.0.1. While **Guide me** or **Equip for me** runs, `RunGuard`:

- puts the app's window right below Epic Seven and brings the game to the front;
- disables the app's window, so a stray click on it neither activates it nor presses anything;
- shows a small always-on-top strip next to the game with the current step (click-through and
  never activated, so it can't take the focus either);
- stops the run on F12 (guide mode has no input layer to do that), the same key as live mode.

When the run ends, the window is enabled again; the strip shows the last message for a few seconds.
While no run goes, the guard also makes sure the real arrow is back (`idle`: the chibi helper hides it
during live runs; this is one of the places that always restores it, see `e7ge.cursor`).
"""

from __future__ import annotations

import math
import os
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

TITLE = "E7 Gear Equipper"
OVERLAY_TITLE = "E7 Gear Equipper - step"
GAME_TITLE = "Epic Seven"
OVERLAY_HEIGHT = 56  # physical pixels
LINGER = 6.0  # seconds the strip stays after a run ends
VK_F12 = 0x7B


def available() -> bool:
    """pywebview is installed (`py -3.15 -m pip install pywebview`)."""
    if sys.platform != "win32":
        return False
    try:
        import webview  # noqa: F401
    except ImportError:
        return False
    return True


class WinApi:
    """The few Win32 calls the guard needs (ctypes, Windows only)."""

    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
    HWND_TOPMOST = -1
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x20, 0x80000, 0x80, 0x8000000

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wt = ctypes, wintypes
        u = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        H = wintypes.HWND
        for name, args, res in (
            ("FindWindowW", [wintypes.LPCWSTR, wintypes.LPCWSTR], H),
            ("IsWindow", [H], wintypes.BOOL),
            ("IsWindowVisible", [H], wintypes.BOOL),
            ("IsIconic", [H], wintypes.BOOL),
            ("EnableWindow", [H, wintypes.BOOL], wintypes.BOOL),
            ("SetWindowPos", [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT],
             wintypes.BOOL),
            ("SetForegroundWindow", [H], wintypes.BOOL),
            ("GetForegroundWindow", [], H),
            ("GetWindowRect", [H, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
            ("MonitorFromWindow", [H, wintypes.DWORD], wintypes.HANDLE),
            ("GetMonitorInfoW", [wintypes.HANDLE, ctypes.c_void_p], wintypes.BOOL),
            ("GetAsyncKeyState", [ctypes.c_int], ctypes.c_short),
            ("GetWindowLongPtrW", [H, ctypes.c_int], ctypes.c_ssize_t),
            ("SetWindowLongPtrW", [H, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t),
            ("ShowWindow", [H, ctypes.c_int], wintypes.BOOL),
            ("LoadImageW", [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                            wintypes.UINT], wintypes.HANDLE),
            ("SendMessageW", [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.LPARAM),
        ):
            getattr(u, name).argtypes, getattr(u, name).restype = args, res
        dpi = getattr(u, "SetThreadDpiAwarenessContext", None)
        if dpi is not None:  # real pixels for every call made from the guard's thread
            dpi.argtypes, dpi.restype = [ctypes.c_void_p], ctypes.c_void_p
            dpi(ctypes.c_void_p(-4))

    def find(self, title: str):
        hwnd = self.user32.FindWindowW(None, title)
        return hwnd or None

    def alive(self, hwnd) -> bool:
        return bool(hwnd) and bool(self.user32.IsWindow(hwnd))

    def usable(self, hwnd) -> bool:
        return self.alive(hwnd) and bool(self.user32.IsWindowVisible(hwnd)) and not self.user32.IsIconic(hwnd)

    def enable(self, hwnd, on: bool) -> None:
        self.user32.EnableWindow(hwnd, bool(on))

    def put_below(self, hwnd, above) -> None:
        """Put `hwnd` directly below `above` in the z-order, without activating it."""
        self.user32.SetWindowPos(hwnd, above, 0, 0, 0, 0, self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE)

    def to_front(self, hwnd) -> bool:
        return bool(self.user32.SetForegroundWindow(hwnd))

    def foreground(self):
        return self.user32.GetForegroundWindow() or None

    def rect(self, hwnd) -> tuple:
        r = self.wt.RECT()
        self.user32.GetWindowRect(hwnd, self.ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def work_area(self, hwnd) -> tuple:
        """Monitor work area (without the taskbar) of the monitor the window is on."""
        class MONITORINFO(self.ctypes.Structure):
            _fields_ = [("cbSize", self.wt.DWORD), ("rcMonitor", self.wt.RECT), ("rcWork", self.wt.RECT),
                        ("dwFlags", self.wt.DWORD)]
        info = MONITORINFO()
        info.cbSize = self.ctypes.sizeof(MONITORINFO)
        self.user32.GetMonitorInfoW(self.user32.MonitorFromWindow(hwnd, 2), self.ctypes.byref(info))
        w = info.rcWork
        return w.left, w.top, w.right, w.bottom

    def key_down(self, vk: int) -> bool:
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def make_strip(self, hwnd) -> None:
        """Click-through, never activated, not in the taskbar or Alt+Tab."""
        style = self.user32.GetWindowLongPtrW(hwnd, self.GWL_EXSTYLE)
        style |= self.WS_EX_TRANSPARENT | self.WS_EX_LAYERED | self.WS_EX_TOOLWINDOW | self.WS_EX_NOACTIVATE
        self.user32.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, style)

    def place_topmost(self, hwnd, x: int, y: int, w: int, h: int) -> None:
        self.user32.SetWindowPos(hwnd, self.HWND_TOPMOST, x, y, w, h, self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW)

    def hide(self, hwnd) -> None:
        self.user32.ShowWindow(hwnd, 0)

    def set_icon(self, hwnd, path) -> None:
        for which, size in ((1, 0), (0, 16)):  # ICON_BIG (default size), ICON_SMALL
            h = self.user32.LoadImageW(None, str(path), 1, size, size, 0x10 | (0x40 if not size else 0))
            if h:
                self.user32.SendMessageW(hwnd, 0x80, which, h)  # WM_SETICON


def strip_place(game: tuple, work: tuple, height: int = OVERLAY_HEIGHT) -> tuple:
    """Where the step strip goes: right under the game window if it fits on that monitor,
    otherwise right above it, otherwise over the top of the window (its title bar).
    Never over the game picture's middle, where the reader looks."""
    left, top, right, bottom = game
    w = max(right - left, 400)
    if bottom + height <= work[3]:
        return left, bottom, w, height
    if top - height >= work[1]:
        return left, top - height, w, height
    return left, top, w, height


class RunGuard:
    """Watches the equip runs (`status()` = `run_status(state)`) and locks the app's window
    behind the game while it runs. `tick()` does one check; `start()` runs it every 0.1 s."""

    def __init__(self, status, stop, api=None, app_title: str = TITLE, strip_title: str = OVERLAY_TITLE,
                 clock=time.monotonic, period: float = 0.1, icon=None, show_strip=None, hide_strip=None,
                 idle=None):
        self.status, self.stop_run = status, stop
        self.idle = idle  # called on every tick while no run goes
        self.api = api
        self.app_title, self.strip_title = app_title, strip_title
        self.clock, self.period = clock, period
        self.icon = icon
        # pywebview's own show/hide: WebView2 draws nothing in a window shown behind pywebview's back
        self.show_strip, self.hide_strip = show_strip, hide_strip
        self.strip_visible = False
        self.locked = False
        self.app = self.strip = self.game = None
        self.hide_at = None
        self.f12_was_down = False
        self._stop = threading.Event()
        self._thread = None

    # --- the parts ---
    def _windows(self) -> None:
        if not (self.app and self.api.alive(self.app)):
            self.app = self.api.find(self.app_title)
            if self.app and self.icon:
                self.api.set_icon(self.app, self.icon)
        if not (self.strip and self.api.alive(self.strip)):
            self.strip = self.api.find(self.strip_title)
            if self.strip:
                self.api.make_strip(self.strip)
        game = self.api.find(GAME_TITLE)
        self.game = game if game and self.api.usable(game) else None

    def _lock(self) -> None:
        self.locked = True
        if self.app:
            self.api.enable(self.app, False)
            if self.game:
                self.api.put_below(self.app, self.game)
        if self.game and self.api.foreground() != self.game:
            self.api.to_front(self.game)  # allowed: the user just clicked Start in the app

    def _unlock(self) -> None:
        self.locked = False
        if self.app:
            self.api.enable(self.app, True)

    def _show_strip(self) -> None:
        if self.strip and self.game:
            if not self.strip_visible and self.show_strip is not None:
                self.show_strip()
            self.strip_visible = True
            self.api.place_topmost(self.strip, *strip_place(self.api.rect(self.game), self.api.work_area(self.game)))

    def tick(self) -> None:
        st = self.status() or {}
        running = bool(st.get("running"))
        self._windows()
        if running:
            if not self.locked:
                self._lock()
            elif self.app and self.game:
                self.api.put_below(self.app, self.game)  # keep it there if something raised it
            self.hide_at = None
            self._show_strip()
            down = self.api.key_down(VK_F12)
            if down and not self.f12_was_down:
                self.stop_run()
            self.f12_was_down = down
        else:
            self.f12_was_down = False
            if self.idle is not None:
                try:
                    self.idle()
                except Exception:  # noqa: BLE001
                    pass
            if self.locked:
                self._unlock()
                self.hide_at = self.clock() + LINGER
            if self.hide_at is not None and self.clock() >= self.hide_at:
                self.hide_at = None
                self.strip_visible = False
                if self.hide_strip is not None:
                    self.hide_strip()
                elif self.strip:
                    self.api.hide(self.strip)

    def _run(self) -> None:
        if self.api is None:
            self.api = WinApi()  # in this thread: DPI awareness is per thread
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:  # never let a Win32 hiccup kill the guard
                print(f"window guard: {e!r}", file=sys.stderr)
            self._stop.wait(self.period)
        if self.locked and self.app:
            self._unlock()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="run-guard", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


# --- icon and shortcuts ---

def icon_png(size: int = 256) -> bytes:
    """The app icon: a gold gear on a dark rounded square (drawn here, no image files needed)."""
    rows = []
    c, r_box = (size - 1) / 2, size * 0.47
    for y in range(size):
        row = bytearray(b"\x00")
        for x in range(size):
            dx, dy = x - c, y - c
            # rounded square
            qx, qy = max(abs(dx) - r_box * 0.62, 0), max(abs(dy) - r_box * 0.62, 0)
            inside_box = math.hypot(qx, qy) <= r_box * 0.38
            d, a = math.hypot(dx, dy) / size, math.atan2(dy, dx)
            tooth = math.cos(a * 8) > 0.25
            gear = 0.13 <= d <= (0.36 if tooth else 0.29)
            if gear:
                row += bytes((0xE0, 0xB2, 0x4F, 255))
            elif inside_box:
                row += bytes((0x1B, 0x1E, 0x27, 255))
            else:
                row += bytes(4)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))


def icon_file(folder: Path) -> Path:
    """`e7ge.ico` in `folder` (a PNG inside an ICO, which Windows Vista and later read)."""
    path = folder / "e7ge.ico"
    if not path.is_file():
        png = icon_png()
        ico = struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22) + png
        path.write_bytes(ico)
    return path


def launcher() -> tuple:
    """(program, arguments, working folder) that start the app with no console window."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):  # the release exe starts the app by itself
        return str(exe), "", str(exe.parent)
    pythonw = exe.with_name("pythonw.exe")
    src = Path(__file__).resolve().parent.parent
    return str(pythonw if pythonw.is_file() else exe), "-m e7ge", str(src)


def _make_link(link: Path, icon: Path, extra: str = "") -> None:
    """A shortcut that starts the app (through PowerShell's WScript.Shell), with `extra` arguments."""
    target, arguments, workdir = launcher()
    env = {**os.environ, "E7GE_LNK": str(link), "E7GE_TARGET": target, "E7GE_ARGS": f"{arguments} {extra}".strip(),
           "E7GE_WORKDIR": workdir, "E7GE_ICON": str(icon)}
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:E7GE_LNK); "
              "$s.TargetPath = $env:E7GE_TARGET; $s.Arguments = $env:E7GE_ARGS; "
              "$s.WorkingDirectory = $env:E7GE_WORKDIR; $s.IconLocation = $env:E7GE_ICON; "
              "$s.Description = 'E7 Gear Equipper'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, check=True,
                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _start_menu() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def make_shortcuts(icon: Path) -> list:
    """Desktop and Start menu shortcuts "E7 Gear Equipper"."""
    made = []
    for folder in (Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop", _start_menu()):
        if folder.is_dir():
            _make_link(folder / f"{TITLE}.lnk", icon)
            made.append(folder / f"{TITLE}.lnk")
    return made


def starts_with_windows() -> bool | None:
    """The app has a shortcut in the Startup folder (None: not on Windows)."""
    return (_start_menu() / "Startup" / f"{TITLE}.lnk").is_file() if sys.platform == "win32" else None


def start_with_windows(on: bool) -> None:
    """Start the app, minimised, when the user signs in to Windows, so the phone page finds it running."""
    if sys.platform != "win32":
        raise RuntimeError("Starting with Windows only works on Windows.")
    from e7ge import appdata
    link = _start_menu() / "Startup" / f"{TITLE}.lnk"
    try:
        if on:
            link.parent.mkdir(exist_ok=True)
            _make_link(link, icon_file(appdata.data_dir()), "serve --minimized")
        else:
            link.unlink(missing_ok=True)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Windows refused that: {e}") from e


def bring_forward(title: str = TITLE) -> bool:
    """Show the app that is already running (a second start lands here)."""
    if sys.platform != "win32":
        return False
    api = WinApi()
    hwnd = api.find(title)
    if not hwnd:
        return False
    if api.user32.IsIconic(hwnd):
        api.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return api.to_front(hwnd)


def run_status(state) -> dict:
    """Running = one hero being equipped (Guide me / Equip for me), several (Equip several heroes) or the
    Secret Shop refreshed."""
    equip = state.equip_status() or {}
    fleet = state.fleet_status() if hasattr(state, "fleet_status") else {}
    shop = getattr(state, "shop", None)
    return {"running": bool(equip.get("running") or (fleet or {}).get("running") or (shop is not None and shop.running))}


def stop_runs(state) -> None:
    state.equip_stop()
    if hasattr(state, "fleet_stop"):
        state.fleet_stop()
    if hasattr(state, "shop_stop"):
        state.shop_stop()


def run(server, url: str, state, data: Path, minimized: bool = False) -> None:
    """Serve in the background and show the app window until it is closed."""
    import ctypes
    import webview

    try:  # its own taskbar button and icon, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("E7GearEquipper.App")
    except (AttributeError, OSError):
        pass

    threading.Thread(target=server.serve_forever, name="server", daemon=True).start()
    main = webview.create_window(TITLE, url, width=1360, height=900, min_size=(900, 600), text_select=True,
                                 minimized=minimized)
    strip = webview.create_window(OVERLAY_TITLE, url + "overlay.html", width=900, height=OVERLAY_HEIGHT, hidden=True,
                          frameless=True, on_top=True, focus=False, background_color="#1b1d24")
    def closed():  # the hidden strip would keep webview.start() (and the server) running
        guard.close()
        try:
            strip.destroy()
        except Exception:  # already gone
            pass

    main.events.closed += closed
    if getattr(state, "updater", None) is not None:  # Restart to update closes this window; the new app opens its own
        state.updater.quit = main.destroy
    from e7ge import cursor
    guard = RunGuard(lambda: run_status(state), lambda: stop_runs(state), icon=icon_file(data),
                     show_strip=strip.show, hide_strip=strip.hide, idle=cursor.restore_unless_kept)
    try:
        # private_mode=False keeps localStorage (the "done in game" ticks) between starts
        webview.start(guard.start, private_mode=False, storage_path=str(data / "webview"))
    finally:
        guard.close()
        stop_runs(state)
        cursor.restore()
        server.shutdown()
        server.server_close()
