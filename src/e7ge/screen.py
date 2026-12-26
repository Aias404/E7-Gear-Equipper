"""Screenshots of the Epic Seven window, for reading the game's screens later (roadmap step 5).

This only looks: it never sends input to the game (GameProcess.close, used by Reload, asks the
window to close). Windows only; standard library only
(ctypes for the Windows calls, zlib for the PNG).

The game's size in pixels (without the window border) is a setting, `gameScreen`, because
where things sit on the screen depends on it. It defaults to the user's game window.
"""

from __future__ import annotations

import struct
import sys
import time
import zlib
from pathlib import Path

GAME_TITLE = "Epic Seven"
DEFAULT_SIZE = (1493, 840)  # the user's game window
MIN_SIZE, MAX_SIZE = 320, 7680


class ScreenError(RuntimeError):
    """The game window can't be seen or captured; the message says why, for the user."""


# --- the setting ---

def game_size(settings: dict) -> tuple:
    s = settings.get("gameScreen") or {}
    try:
        return int(s["width"]), int(s["height"])
    except (KeyError, TypeError, ValueError):
        return DEFAULT_SIZE


def set_game_size(settings: dict, width, height) -> None:
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        raise ValueError("The game screen size must be two whole numbers.") from None
    if not (MIN_SIZE <= w <= MAX_SIZE and MIN_SIZE // 2 <= h <= MAX_SIZE):
        raise ValueError(f"{w} × {h} isn't a sensible game screen size.")
    settings["gameScreen"] = {"width": w, "height": h}


# --- PNG (no Pillow needed) ---

def png_bytes(width: int, height: int, bgra: bytes) -> bytes:
    """A PNG from top-down 32-bit BGRA pixels, as Windows hands them over."""
    rgb = bytearray(width * height * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    stride = width * 3
    raw = b"".join(b"\x00" + bytes(rgb[y * stride:(y + 1) * stride]) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def is_blank(bgra: bytes) -> bool:
    """All black: what a capture of a hidden or minimised DirectX window gives."""
    pixels = bytearray(bgra)
    pixels[3::4] = bytes(len(pixels) // 4)  # ignore alpha
    return pixels.count(0) == len(pixels)


# --- Windows ---

def _win32():
    if sys.platform != "win32":
        raise ScreenError("Capturing the game screen only works on Windows.")
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32")
    H = wintypes.HANDLE
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    for name, args, res in (
        ("IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
        ("IsIconic", [wintypes.HWND], wintypes.BOOL),
        ("GetClientRect", [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
        ("ClientToScreen", [wintypes.HWND, ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
        ("GetDC", [wintypes.HWND], H),
        ("ReleaseDC", [wintypes.HWND, H], ctypes.c_int),
        ("PrintWindow", [wintypes.HWND, H, wintypes.UINT], wintypes.BOOL),
    ):
        getattr(user32, name).argtypes, getattr(user32, name).restype = args, res
    for name, args, res in (
        ("CreateCompatibleDC", [H], H),
        ("CreateCompatibleBitmap", [H, ctypes.c_int, ctypes.c_int], H),
        ("SelectObject", [H, H], H),
        ("BitBlt", [H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, ctypes.c_int, ctypes.c_int,
                    wintypes.DWORD], wintypes.BOOL),
        ("GetDIBits", [H, H, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT],
         ctypes.c_int),
        ("DeleteObject", [H], wintypes.BOOL),
        ("DeleteDC", [H], wintypes.BOOL),
    ):
        getattr(gdi32, name).argtypes, getattr(gdi32, name).restype = args, res
    return ctypes, wintypes, user32, gdi32


class _DpiAware:
    """Real pixels, not scaled ones, while capturing (only for this thread)."""

    def __init__(self, ctypes, user32):
        self.fn = getattr(user32, "SetThreadDpiAwarenessContext", None)
        if self.fn is not None:
            self.fn.argtypes, self.fn.restype = [ctypes.c_void_p], ctypes.c_void_p
        self.ctypes, self.old = ctypes, None

    def __enter__(self):
        if self.fn is not None:
            self.old = self.fn(self.ctypes.c_void_p(-4))  # per-monitor aware v2
        return self

    def __exit__(self, *exc):
        if self.fn is not None and self.old:
            self.fn(self.old)


def _find(user32):
    hwnd = user32.FindWindowW(None, GAME_TITLE)
    if not hwnd or not user32.IsWindowVisible(hwnd):
        raise ScreenError("Epic Seven isn't running. Start the game first.")
    if user32.IsIconic(hwnd):
        raise ScreenError("Epic Seven is minimised. Bring the game window up, then try again.")
    return hwnd


def window_size() -> tuple:
    """The game's size in pixels, without the window border."""
    ctypes, wintypes, user32, _ = _win32()
    with _DpiAware(ctypes, user32):
        hwnd = _find(user32)
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        return rect.right, rect.bottom


def window_place(target: tuple, border: tuple, at: tuple, work: tuple) -> tuple:
    """(x, y, width, height) of the game's picture for SetWindowPos: `target` (client width, height),
    shrunk with the same shape when the monitor's work area (left, top, right, bottom) can't hold it
    with the window's `border` (extra width, height), and moved from `at` (the window's top left)
    only as far as needed to keep the whole window on that work area."""
    (tw, th), (bw, bh), (left, top, right, bottom) = target, border, work
    scale = min(1.0, (right - left - bw) / tw, (bottom - top - bh) / th)
    cw, ch = int(tw * scale), int(th * scale)
    x = max(min(at[0], right - cw - bw), left)
    y = max(min(at[1], bottom - ch - bh), top)
    return x, y, cw, ch


def _near(size: tuple, want: tuple) -> bool:
    """Within 2 px: the game can round its size (1492 × 839 for 1493 × 840, seen 2026-12-08)."""
    return abs(size[0] - want[0]) <= 2 and abs(size[1] - want[1]) <= 2


def fit_window(width: int, height: int, wait: float = 1.5) -> dict:
    """Make the game's picture (the window without its border) width × height, with the whole window on
    its monitor: a spot below the screen's edge can't be clicked (live 2026-12-24). Only called before a
    run starts, never during one. A maximised window is restored first; a window without a title bar
    (full screen) is left alone. Returns the size the game has afterwards, since it can refuse:
    {width, height, changed, fullScreen}."""
    ctypes, wintypes, user32, _ = _win32()
    R = ctypes.POINTER(wintypes.RECT)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    for name, args, res in (
        ("GetWindowRect", [wintypes.HWND, R], wintypes.BOOL),
        ("GetWindowLongW", [wintypes.HWND, ctypes.c_int], wintypes.LONG),
        ("IsZoomed", [wintypes.HWND], wintypes.BOOL),
        ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
        ("MonitorFromWindow", [wintypes.HWND, wintypes.DWORD], wintypes.HANDLE),
        ("GetMonitorInfoW", [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)], wintypes.BOOL),
        ("SetWindowPos", [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          wintypes.UINT], wintypes.BOOL),
    ):
        getattr(user32, name).argtypes, getattr(user32, name).restype = args, res
    GWL_STYLE, WS_CAPTION, SW_RESTORE, MONITOR_DEFAULTTONEAREST = -16, 0x00C00000, 9, 2
    SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010

    with _DpiAware(ctypes, user32):  # real pixels for every size and place below
        hwnd = _find(user32)
        client, win = wintypes.RECT(), wintypes.RECT()

        def size():
            user32.GetClientRect(hwnd, ctypes.byref(client))
            user32.GetWindowRect(hwnd, ctypes.byref(win))
            return client.right, client.bottom

        before = size()
        was = (win.left, win.top, *before)
        done = {"width": before[0], "height": before[1], "changed": False, "fullScreen": False}
        fits, zoomed = _near(before, (width, height)), user32.IsZoomed(hwnd)
        if not user32.GetWindowLongW(hwnd, GWL_STYLE) & WS_CAPTION:
            return {**done, "fullScreen": not fits}
        if fits:
            if zoomed:
                return done
            width, height = before  # only its place can be wrong
        if zoomed:
            user32.ShowWindow(hwnd, SW_RESTORE)
            size()
        # The border is measured, not computed: it is right for this window at any DPI.
        border = (win.right - win.left - client.right, win.bottom - win.top - client.bottom)
        info = MONITORINFO(ctypes.sizeof(MONITORINFO))
        if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), ctypes.byref(info)):
            return done  # no monitor to fit it on: leave it alone
        work = info.rcWork
        x, y, cw, ch = window_place((width, height), border, (win.left, win.top),
                                    (work.left, work.top, work.right, work.bottom))
        if not zoomed and (x, y, cw, ch) == (win.left, win.top, client.right, client.bottom):
            return done
        user32.SetWindowPos(hwnd, None, x, y, cw + border[0], ch + border[1], SWP_NOZORDER | SWP_NOACTIVATE)
        end = time.monotonic() + wait
        while not _near(size(), (cw, ch)) and time.monotonic() < end:
            time.sleep(0.05)
        after = size()
        changed = (win.left, win.top, *after) != was
        if changed:
            time.sleep(0.3)  # let the game draw itself at the new size before the first look
        return {**done, "width": after[0], "height": after[1], "changed": changed}


def capture() -> tuple:
    """(width, height, top-down BGRA bytes) of the game, without the window border."""
    ctypes, wintypes, user32, gdi32 = _win32()
    with _DpiAware(ctypes, user32):
        hwnd = _find(user32)
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        w, h = rect.right, rect.bottom
        if w <= 0 or h <= 0:
            raise ScreenError("The game window has no size. Bring it up, then try again.")
        # First ask the window to draw itself (works even when it's covered), else copy the screen.
        pixels = _grab(ctypes, wintypes, user32, gdi32, hwnd, w, h, from_screen=False)
        if is_blank(pixels):
            pixels = _grab(ctypes, wintypes, user32, gdi32, hwnd, w, h, from_screen=True)
        if is_blank(pixels):
            raise ScreenError("The capture came out black. Put the game window in front, then try again.")
        return w, h, pixels


def _grab(ctypes, wintypes, user32, gdi32, hwnd, w, h, from_screen: bool) -> bytes:
    PW_CLIENTONLY, PW_RENDERFULLCONTENT, SRCCOPY = 1, 2, 0x00CC0020

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, w, h)
    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        if from_screen:
            origin = wintypes.POINT(0, 0)
            user32.ClientToScreen(hwnd, ctypes.byref(origin))
            gdi32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, origin.x, origin.y, SRCCOPY)
        else:
            user32.PrintWindow(hwnd, mem_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.SelectObject(mem_dc, old)
        if gdi32.GetDIBits(mem_dc, bitmap, 0, h, buf, ctypes.byref(info), 0) != h:
            raise ScreenError("Windows wouldn't hand over the game's picture.")
        return buf.raw
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)


# --- saving ---

def screens_dir() -> Path:
    from e7ge import appdata
    d = appdata.data_dir() / "screens"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_capture(settings: dict, grab=None) -> dict:
    """Capture the game, save it as a PNG in the screens folder, and compare with the setting."""
    w, h, pixels = (grab or capture)()
    out = screens_dir() / time.strftime("%Y-%m-%d-%H%M%S.png")
    n = 1
    while out.exists():
        n += 1
        out = out.with_name(time.strftime("%Y-%m-%d-%H%M%S") + f"-{n}.png")
    out.write_bytes(png_bytes(w, h, pixels))
    expected = game_size(settings)
    return {"path": str(out), "name": out.name, "width": w, "height": h,
            "expected": list(expected), "matches": (w, h) == tuple(expected)}


# --- STOVE popups (Henwei 2026-12-24): at login the Steam client also opens ad windows titled "STOVE"
# over the game, not in its capture; their banners link to the Smilegate shop, so only the ✕'s button is
# pressed, nothing in the ad itself.
STOVE_TITLE, STOVE_CLASS = "STOVE", "StovePanelMain"  # live 2026-12-24
STOVE_X = "StovePanelClose"  # the ad's outer ✕, 40×40 px, a window of its own holding one Button


def close_stove(how: str = "", only=None) -> list:
    """STOVE's ad windows over the game (not the STOVE launcher): the visible ones' handles.
    how="x" presses their ✕ (its own window, never the ad's banner), as the user does. how="close" sends
    WM_CLOSE: the ad goes, but the game's lobby then ignored every click (live 2026-12-24), so only when
    the ✕ did nothing, and only to the handles in `only`."""
    if sys.platform != "win32":
        return []
    ctypes, wintypes, user32, _ = _win32()
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    def visible(cls, title):
        found, hwnd = [], None
        for _ in range(20):  # a few popups at most
            hwnd = user32.FindWindowExW(None, hwnd, cls, title)
            if not hwnd:
                break
            if user32.IsWindowVisible(hwnd):
                found.append(hwnd)
        return found
    ads = visible(STOVE_CLASS, STOVE_TITLE)
    if how == "close":
        for hwnd in set(ads) & set(only or ()):
            user32.PostMessageW(hwnd, GameProcess.WM_CLOSE, 0, 0)
    elif how == "x" and ads:
        for hwnd in visible(STOVE_X, None):
            button = user32.FindWindowExW(hwnd, None, "Button", None)
            if button:
                user32.PostMessageW(button, 0x00F5, 0, 0)  # BM_CLICK
    return ads


# --- can a run use the screen at all? ---
LOCKED = "The PC is locked, or nobody is signed in. Unlock it first, then start again."


def session_locked(state: int, flags: int) -> bool:
    """From Windows' WTSINFOEX_LEVEL1: `state` 0 = this session is the one on the screen, `flags` 0 = locked, 1 = not
    (-1: Windows doesn't know)."""
    return state != 0 or flags == 0


def locked() -> bool:
    """Windows is locked, or shows another user's session: no window can come to the front and no click arrives.
    False when Windows doesn't tell, so a run is never refused for nothing."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    wts = ctypes.WinDLL("wtsapi32")
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    data, size = ctypes.c_void_p(), wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, ctypes.byref(data), ctypes.byref(size)):  # this session, WTSSessionInfoEx
        return False
    try:
        if size.value < 20:
            return False
        level, _, _, state, flags = (ctypes.c_int32 * 5).from_address(data.value)  # 2nd: padding, 3rd: session ID
        return level == 1 and session_locked(state, flags)
    finally:
        wts.WTSFreeMemory(data)


# --- the game process (for loading gear when the game starts, scanner/auto.py) ---

class GameProcess:
    """Is Epic Seven open, where is its exe, and closing it (Reload). Not Windows: never open."""

    WM_CLOSE = 0x0010
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    def __init__(self):
        self._remembered = None

    def _hwnd(self):
        if sys.platform != "win32":
            return None, None
        ctypes, wintypes, user32, _ = _win32()
        hwnd = user32.FindWindowW(None, GAME_TITLE)
        if not hwnd:
            return None, None
        exe = self._exe(ctypes, wintypes, user32, hwnd)
        if exe and "epicseven" not in Path(exe).name.lower().replace(" ", ""):
            return None, None  # some other window with that title
        return hwnd, exe

    @staticmethod
    def _exe(ctypes, wintypes, user32, hwnd):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                         ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(GameProcess.PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value
            return None
        finally:
            kernel32.CloseHandle(handle)

    def running(self) -> bool:
        hwnd, exe = self._hwnd()
        if hwnd and exe:
            self._last_exe = exe
        return bool(hwnd)

    def remember(self, appdata) -> None:
        """Keep the game's exe in the settings (gameExe), so Reload can start it again."""
        exe = getattr(self, "_last_exe", None)
        if not exe or exe == self._remembered:
            return
        settings = appdata.load_settings()
        if settings.get("gameExe") != exe:
            settings["gameExe"] = exe
            settings.pop("gameSteamAppId", None)
            appdata.save_settings(settings)
        self._remembered = exe

    def to_front(self) -> bool:
        hwnd, _ = self._hwnd()
        if not hwnd:
            return False
        ctypes, wintypes, user32, _ = _win32()
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetForegroundWindow.restype = wintypes.HWND
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        if user32.GetForegroundWindow() != hwnd:
            # Windows only lets the program with the latest input change the front window, and in a run started
            # from the phone nobody clicked here: an empty mouse move makes that this app (as PowerToys does).
            user32.mouse_event(0x0001, 0, 0, 0, 0)
            user32.SetForegroundWindow(hwnd)
        return user32.GetForegroundWindow() == hwnd

    def kill(self) -> bool:
        """Force quit (Task Manager's End task): no quit question. Asked for by the user, 2026-12-05.
        False if the game isn't running or Windows refused."""
        hwnd, _ = self._hwnd()
        if not hwnd:
            return False
        ctypes, wintypes, user32, _ = _win32()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x0001, False, pid.value)  # PROCESS_TERMINATE
        if not handle:
            return False
        try:
            return bool(kernel32.TerminateProcess(handle, 0))
        finally:
            kernel32.CloseHandle(handle)

    def close(self) -> None:
        """Ask the game window to close, like its own close button (the game decides)."""
        hwnd, _ = self._hwnd()
        if hwnd:
            ctypes, wintypes, user32, _ = _win32()
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostMessageW(hwnd, self.WM_CLOSE, 0, 0)
