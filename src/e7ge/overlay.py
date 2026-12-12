"""A see-through window over the game that shows where the app is about to click (chibi helper, phase 1).

It only draws: every click still goes through `inputs.Input` (SendInput), exactly as before. The window

- sits exactly over the game picture (the client area) and follows it every frame, so a moved window,
  a second monitor and Windows' display scaling all work (real pixels, like `inputs.py`);
- lets every click through (WS_EX_LAYERED | WS_EX_TRANSPARENT) and is never activated
  (WS_EX_NOACTIVATE, MA_NOACTIVATE), so the game keeps the focus and the "game not in front" stop
  doesn't trip;
- is left out of screen copies (SetWindowDisplayAffinity with WDA_EXCLUDEFROMCAPTURE, Windows 10
  version 2004 or later), so the reader never sees it, not even in its screen-copy fallback;
- shows only while the game is the window in front, and only once there is something to draw.

Phase 1 draws a plain dot (`Canvas.dot`). Given a `scene` (phase 3: `chibi.player.ChibiScene`), it draws
that instead: a window only as big as the chibi's frame, moved over the game each frame, which is much
less work for Windows than redrawing a window the size of the game 60 times a second. `Overlay` is the
"presenter" `inputs.Input` takes: `go(x, y, kind)` is called with game-picture pixels before each
move, click, scroll and drag and returns how many seconds the input layer should wait (0 for the dot,
the time until the click frame for the chibi).

A scene with `effect(width, height, now)` (the chibi's click impacts) gets a second window of the same kind,
made when the first effect shows: only as big as the effect, over the click point, and kept above the
chibi's window (drawn again after it whenever the chibi's moved), so neither is ever composited in Python.

Windows only for the window itself (ctypes, standard library). Tests use a fake window.
"""

from __future__ import annotations

import sys
import threading
import time

TITLE = "E7 Gear Equipper - helper"
FPS = 60
DOT_RADIUS = 9  # px at any game size (phase 1 only)
DOT_RING = 2  # px of white ring around the dot
FILL = (255, 0, 255)  # magenta (RGB): rare in the game, easy to look for in a capture
FILL_ALPHA = 235
CHECK_MIN = 20  # magenta pixels a screen copy may have more than the game's own picture before it "shows the dot"


class OverlayError(RuntimeError):
    """The overlay window couldn't be made; the message says why, for the user."""


# --- drawing (pure, tested anywhere) ---

class Canvas:
    """Top-down 32-bit BGRA pixels with premultiplied alpha, as UpdateLayeredWindow wants them."""

    def __init__(self, width: int, height: int):
        self.width, self.height = int(width), int(height)
        self.pixels = bytearray(self.width * self.height * 4)
        self._dirty = None  # (x0, y0, x1, y1) of what was drawn since the last clear

    def clear(self) -> None:
        if self._dirty is None:
            return
        x0, y0, x1, y1 = self._dirty
        blank = bytes((x1 - x0) * 4)
        for y in range(y0, y1):
            i = (y * self.width + x0) * 4
            self.pixels[i:i + len(blank)] = blank
        self._dirty = None

    def _put(self, x: int, y: int, bgra: tuple) -> None:
        i = (y * self.width + x) * 4
        self.pixels[i:i + 4] = bytes(bgra)

    def dot(self, x, y, radius: int = DOT_RADIUS) -> None:
        """A magenta dot with a white ring; its very centre pixel is black: the exact click point."""
        cx, cy = int(round(x)), int(round(y))
        a = FILL_ALPHA
        fill = (FILL[2] * a // 255, FILL[1] * a // 255, FILL[0] * a // 255, a)  # premultiplied BGRA
        inner = (radius - DOT_RING) ** 2
        x0, x1 = max(0, cx - radius), min(self.width, cx + radius + 1)
        y0, y1 = max(0, cy - radius), min(self.height, cy + radius + 1)
        if x0 >= x1 or y0 >= y1:
            return
        for py in range(y0, y1):
            for px in range(x0, x1):
                d2 = (px - cx) ** 2 + (py - cy) ** 2
                if d2 > radius * radius:
                    continue
                self._put(px, py, (0, 0, 0, 255) if d2 == 0 else fill if d2 <= inner else (255, 255, 255, 255))
        if self._dirty is None:
            self._dirty = (x0, y0, x1, y1)
        else:
            d = self._dirty
            self._dirty = (min(d[0], x0), min(d[1], y0), max(d[2], x1), max(d[3], y1))


def magenta_count(bgra: bytes, width: int, height: int, box: tuple) -> int:
    """Pixels in `box` (x0, y0, x1, y1) of a top-down BGRA picture that look like the dot's fill."""
    x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
    x1, y1 = min(width, int(box[2])), min(height, int(box[3]))
    n = 0
    for y in range(y0, y1):
        row = bgra[(y * width + x0) * 4:(y * width + x1) * 4]
        for i in range(0, len(row), 4):
            b, g, r = row[i], row[i + 1], row[i + 2]
            if r >= 200 and b >= 200 and g <= 70:
                n += 1
    return n


# --- the window (Windows) ---

class GameView:
    """Where the game picture is on screen right now (real pixels) and whether it's in front."""

    __slots__ = ("x", "y", "width", "height", "front")

    def __init__(self, x, y, width, height, front):
        self.x, self.y, self.width, self.height, self.front = x, y, width, height, front

    def key(self) -> tuple:
        return self.x, self.y, self.width, self.height


class Win32Window:
    """The layered window. Make it, and call every method, on one thread: a window belongs to the
    thread that made it, and that thread must pump its messages (`pump`)."""

    WS_POPUP = 0x80000000
    WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x8, 0x20, 0x80
    WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80000, 0x8000000
    WM_MOUSEACTIVATE, WM_NCHITTEST, MA_NOACTIVATE, HTTRANSPARENT = 0x21, 0x84, 3, -1
    SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
    HWND_TOPMOST = -1
    WDA_EXCLUDEFROMCAPTURE = 0x11
    ULW_ALPHA = 2
    CLASS = "E7GearEquipperHelper"
    _proc = None  # the window class's callback: one for the whole process, as the class is registered once

    def __init__(self, title: str = TITLE):
        if sys.platform != "win32":
            raise OverlayError("The helper overlay only works on Windows.")
        import ctypes
        from ctypes import wintypes as w
        from e7ge import screen

        self.ctypes, self.w, self._screen = ctypes, w, screen
        _, _, u, g = screen._win32()  # the game-window calls, with their types set
        self.user32, self.gdi32 = u, g
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        H = w.HWND
        for name, args, res in (
            ("SetThreadDpiAwarenessContext", [ctypes.c_void_p], ctypes.c_void_p),
            ("RegisterClassExW", [ctypes.c_void_p], w.ATOM),
            ("CreateWindowExW", [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, H, w.HMENU, w.HINSTANCE, w.LPVOID], H),
            ("DefWindowProcW", [H, w.UINT, w.WPARAM, w.LPARAM], LRESULT),
            ("DestroyWindow", [H], w.BOOL),
            ("ShowWindow", [H, ctypes.c_int], w.BOOL),
            ("SetWindowPos", [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT], w.BOOL),
            ("UpdateLayeredWindow", [H, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE), w.HDC,
                                     ctypes.POINTER(w.POINT), w.COLORREF, ctypes.c_void_p, w.DWORD], w.BOOL),
            ("SetWindowDisplayAffinity", [H, w.DWORD], w.BOOL),
            ("GetForegroundWindow", [], H),
            ("GetAncestor", [H, w.UINT], H),
            ("GetWindowRect", [H, ctypes.POINTER(w.RECT)], w.BOOL),
            ("PeekMessageW", [ctypes.POINTER(w.MSG), H, w.UINT, w.UINT, w.UINT], w.BOOL),
            ("TranslateMessage", [ctypes.POINTER(w.MSG)], w.BOOL),
            ("DispatchMessageW", [ctypes.POINTER(w.MSG)], LRESULT),
        ):
            fn = getattr(u, name, None)
            if fn is not None:
                fn.argtypes, fn.restype = args, res
        g.CreateDIBSection.argtypes = [w.HDC, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p), w.HANDLE,
                                       w.DWORD]
        g.CreateDIBSection.restype = w.HANDLE
        k.GetModuleHandleW.argtypes, k.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE

        self._old_dpi = None
        if getattr(u, "SetThreadDpiAwarenessContext", None) is not None:
            # per-monitor aware v2: real pixels on this thread (put back by destroy())
            self._old_dpi = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))

        if Win32Window._proc is None:
            WM_MOUSEACTIVATE, WM_NCHITTEST = self.WM_MOUSEACTIVATE, self.WM_NCHITTEST
            MA_NOACTIVATE, HTTRANSPARENT, default = self.MA_NOACTIVATE, self.HTTRANSPARENT, u.DefWindowProcW

            def proc(hwnd, msg, wp, lp):
                if msg == WM_MOUSEACTIVATE:
                    return MA_NOACTIVATE  # a click on it never activates it
                if msg == WM_NCHITTEST:
                    return HTTRANSPARENT  # and never lands on it
                return default(hwnd, msg, wp, lp)

            # kept for the life of the process: the class registered with it outlives any one window
            Win32Window._proc = self.WNDPROC(proc)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", self.WNDPROC),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE),
                        ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                        ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON)]

        hinst = k.GetModuleHandleW(None)
        cls_name = self.CLASS
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, Win32Window._proc, 0, 0, hinst, None, None, None, None,
                         cls_name, None)
        if not u.RegisterClassExW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:  # 1410: already there
            raise OverlayError(f"Windows refused the overlay's window class (error {ctypes.get_last_error()}).")
        ex = self.WS_EX_LAYERED | self.WS_EX_TRANSPARENT | self.WS_EX_NOACTIVATE | self.WS_EX_TOOLWINDOW \
            | self.WS_EX_TOPMOST
        self.hwnd = u.CreateWindowExW(ex, cls_name, title, self.WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
        if not self.hwnd:
            raise OverlayError(f"Windows refused the overlay window (error {ctypes.get_last_error()}).")
        self.excluded = bool(u.SetWindowDisplayAffinity(self.hwnd, self.WDA_EXCLUDEFROMCAPTURE))
        self.screen_dc = u.GetDC(None)
        self.mem_dc = g.CreateCompatibleDC(self.screen_dc)
        self.bitmap = self.old_bitmap = None
        self.bits, self.size = None, (0, 0)
        self.visible = False

    # -- the game --
    def game(self):
        """GameView, or None while the game is closed or minimised."""
        ctypes, w, u = self.ctypes, self.w, self.user32
        try:
            hwnd = self._screen._find(u)
        except self._screen.ScreenError:
            return None
        rect, origin = w.RECT(), w.POINT(0, 0)
        u.GetClientRect(hwnd, ctypes.byref(rect))
        u.ClientToScreen(hwnd, ctypes.byref(origin))
        fg = u.GetForegroundWindow()
        front = bool(fg) and (fg == hwnd or u.GetAncestor(fg, 2) == hwnd)  # GA_ROOT
        return GameView(origin.x, origin.y, rect.right, rect.bottom, front)

    def foreground_is_me(self) -> bool:
        fg = self.user32.GetForegroundWindow()
        return bool(fg) and fg == self.hwnd

    def rect(self) -> tuple:
        r = self.w.RECT()
        self.user32.GetWindowRect(self.hwnd, self.ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    # -- drawing --
    def _dib(self, width: int, height: int) -> None:
        if self.size == (width, height):
            return
        ctypes, w, g = self.ctypes, self.w, self.gdi32
        if self.bitmap:
            g.SelectObject(self.mem_dc, self.old_bitmap)
            g.DeleteObject(self.bitmap)
            self.bitmap = None

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                        ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                        ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                        ("biClrImportant", w.DWORD)]

        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bitmap = g.CreateDIBSection(self.mem_dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not bitmap or not bits.value:
            self.size = (0, 0)
            raise OverlayError("Windows wouldn't make the overlay's picture.")
        self.bitmap, self.bits, self.size = bitmap, bits.value, (width, height)
        self.old_bitmap = g.SelectObject(self.mem_dc, bitmap)

    def show(self, view: GameView, canvas: Canvas) -> None:
        """Draw `canvas` exactly over the game picture and make sure it's shown, on top, not activated."""
        ctypes, w, u = self.ctypes, self.w, self.user32
        self._dib(canvas.width, canvas.height)
        n = len(canvas.pixels)
        ctypes.memmove(self.bits, (ctypes.c_char * n).from_buffer(canvas.pixels), n)
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)  # AC_SRC_OVER, 0, opaque, AC_SRC_ALPHA
        pos, size, src = w.POINT(view.x, view.y), w.SIZE(canvas.width, canvas.height), w.POINT(0, 0)
        if not u.UpdateLayeredWindow(self.hwnd, self.screen_dc, ctypes.byref(pos), ctypes.byref(size), self.mem_dc,
                                     ctypes.byref(src), 0, ctypes.byref(blend), self.ULW_ALPHA):
            raise OverlayError(f"Windows refused to draw the overlay (error {ctypes.get_last_error()}).")
        if not self.visible:
            u.ShowWindow(self.hwnd, self.SW_SHOWNOACTIVATE)
            self.visible = True
        # stay above the game, even after it was clicked; never activates
        u.SetWindowPos(self.hwnd, self.HWND_TOPMOST, 0, 0, 0, 0,
                       self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW)

    def hide(self) -> None:
        if self.visible:
            self.user32.ShowWindow(self.hwnd, self.SW_HIDE)
            self.visible = False

    def pump(self) -> None:
        msg, u, byref = self.w.MSG(), self.user32, self.ctypes.byref
        while u.PeekMessageW(byref(msg), None, 0, 0, 1):  # PM_REMOVE
            u.TranslateMessage(byref(msg))
            u.DispatchMessageW(byref(msg))

    def destroy(self) -> None:
        g, u = self.gdi32, self.user32
        if self.bitmap:
            g.SelectObject(self.mem_dc, self.old_bitmap)
            g.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.mem_dc:
            g.DeleteDC(self.mem_dc)
            self.mem_dc = None
        if self.screen_dc:
            u.ReleaseDC(None, self.screen_dc)
            self.screen_dc = None
        if self.hwnd:
            u.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self._old_dpi:
            u.SetThreadDpiAwarenessContext(self._old_dpi)
            self._old_dpi = None


# --- the overlay: what to draw, when, on its own thread ---

class Overlay:
    """Shows a dot where the input layer is about to act. `start()` makes the window on its own
    thread (`fps` frames a second); `go()` is the presenter call `inputs.Input` makes; `close()` ends it.

    `window` makes the window (default `Win32Window`), called on the overlay's thread. `scene` (optional)
    draws instead of the dot: `go(x, y, kind)` and `picture(width, height, now)`, which gives None or
    (key, left, top, w, h, premultiplied BGRA) in game pixels, cut to the game picture; a picture is only
    sent to Windows again when its key (or the game window) changes."""

    def __init__(self, window=None, fps: int = FPS, radius: int = DOT_RADIUS, clock=time.monotonic, scene=None):
        self.make_window = window or Win32Window
        self.scene = scene
        self.period = 1.0 / max(1, fps)
        self.radius, self.clock = radius, clock
        self.window = None
        self.canvas = None
        self.fx_window = None  # the click effects' window (scenes with `effect`), made when first needed
        self.fx_canvas = None
        self._fx_drawn = None
        self._fx_failed = False
        self.fx_error = None  # last error of the effects' window: kept apart from `error`, which says the chibi
        # isn't drawn (the helper then gives the arrow back); without its effects the chibi plays on
        self._dot = None  # (x, y) game-picture pixels, or None
        self._drawn = None  # (dot, game view key) last put on screen, or None while hidden
        self.shown = False
        self.frames = 0  # frames put on screen
        self.focus_taken = 0  # ticks where the overlay was the window in front (must stay 0)
        self.error = None  # last error seen while drawing (drawing goes on)
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None

    # -- the presenter (inputs.Input calls this) --
    def go(self, x, y, kind: str = "move") -> float:
        """The input layer is about to act at game pixel (x, y). Returns seconds to wait first: 0 for the dot."""
        self._dot = (float(x), float(y))
        if self.scene is not None:
            return self.scene.go(x, y, kind)
        return 0.0

    def clear(self) -> None:
        self._dot = None
        if self.scene is not None:
            self.scene.clear()

    @property
    def dot(self):
        return self._dot

    # -- one frame (no thread; tests call it directly) --
    def tick(self) -> None:
        if self.scene is not None:
            return self._tick_scene()
        win = self.window
        view = win.game()
        dot = self._dot
        if view is None or not view.front or dot is None or view.width <= 0 or view.height <= 0:
            if self.shown:
                win.hide()
                self.shown, self._drawn = False, None
            return
        if self.canvas is None or (self.canvas.width, self.canvas.height) != (view.width, view.height):
            self.canvas, self._drawn = Canvas(view.width, view.height), None
        state = (dot, view.key())
        if state != self._drawn:
            if self._drawn is None or self._drawn[0] != dot:
                self.canvas.clear()
                self.canvas.dot(dot[0], dot[1], self.radius)
            win.show(view, self.canvas)
            self._drawn, self.shown = state, True
            self.frames += 1
        if win.foreground_is_me():
            self.focus_taken += 1

    def _hide(self) -> None:
        if self.shown:
            self.window.hide()
            self.shown, self._drawn = False, None
        self._hide_fx()

    def _hide_fx(self) -> None:
        if self._fx_drawn is not None:
            self.fx_window.hide()
            self._fx_drawn = None

    def _tick_scene(self) -> None:
        win = self.window
        view = win.game()
        if view is None or not view.front or view.width <= 0 or view.height <= 0:
            return self._hide()
        now = self.clock()
        pic = self.scene.picture(view.width, view.height, now)
        if pic is None:
            return self._hide()
        key, left, top, w, h, pixels = pic
        state = (key, view.key())
        moved = False
        if state != self._drawn:
            if self.canvas is None or (self.canvas.width, self.canvas.height) != (w, h):
                self.canvas = Canvas(w, h)
            self.canvas.pixels[:] = pixels
            win.show(GameView(view.x + left, view.y + top, w, h, True), self.canvas)
            self._drawn, self.shown, moved = state, True, True
            self.frames += 1
        if hasattr(self.scene, "effect"):
            try:
                self._tick_effect(view, now, moved)
            except Exception as e:  # noqa: BLE001  a bad effect frame never stops the chibi's
                self.fx_error = str(e) or repr(e)
                try:
                    self._hide_fx()
                except Exception:  # noqa: BLE001
                    self._fx_drawn = None
        if win.foreground_is_me() or (self.fx_window is not None and self.fx_window.foreground_is_me()):
            self.focus_taken += 1

    def _tick_effect(self, view: GameView, now: float, raise_it: bool) -> None:
        """The click effect: its own window over the click point, always above the chibi's."""
        pic = self.scene.effect(view.width, view.height, now)
        if pic is None:
            return self._hide_fx()
        if self.fx_window is None:
            if self._fx_failed:
                return
            try:
                self.fx_window = self.make_window()
            except Exception as e:  # noqa: BLE001  the chibi goes on without its effects
                self._fx_failed, self.fx_error = True, str(e) or repr(e)
                return
        key, left, top, w, h, pixels = pic
        state = (key, view.key())
        if state != self._fx_drawn or raise_it:  # shown again after the chibi's window: stays on top
            if self.fx_canvas is None or (self.fx_canvas.width, self.fx_canvas.height) != (w, h):
                self.fx_canvas = Canvas(w, h)
            self.fx_canvas.pixels[:] = pixels
            self.fx_window.show(GameView(view.x + left, view.y + top, w, h, True), self.fx_canvas)
            self._fx_drawn = state

    # -- the thread --
    def start(self, timeout: float = 5.0) -> "Overlay":
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="e7ge-overlay", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            self.close()
            raise OverlayError("The overlay window didn't start in time.")
        if self.window is None:
            raise OverlayError(self.error or "The overlay window couldn't be made.")
        return self

    def _run(self) -> None:
        try:
            self.window = self.make_window()
        except Exception as e:  # noqa: BLE001  reported by start()
            self.error = str(e) or repr(e)
            self._ready.set()
            return
        self._ready.set()
        if self.scene is not None and hasattr(self.scene, "warm"):
            # make the frames at this size ahead of time, so the first steps don't stutter
            threading.Thread(target=self._warm, name="e7ge-overlay-warm", daemon=True).start()
        try:
            while not self._stop.is_set():
                started = self.clock()
                try:
                    self.window.pump()
                    self.tick()
                except Exception as e:  # noqa: BLE001  a bad frame must never end a run
                    self.error = repr(e)
                self._stop.wait(max(0.0, self.period - (self.clock() - started)))
        finally:
            for win in (self.fx_window, self.window):
                if win is None:
                    continue
                try:
                    win.hide()
                    win.destroy()
                except Exception:  # noqa: BLE001
                    pass
            self.fx_window, self._fx_drawn = None, None

    def _warm(self) -> None:
        try:
            self.scene.warm(self._stop)
        except Exception as e:  # noqa: BLE001  frames are then made when first shown
            self.error = self.error or repr(e)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()

    def status(self) -> dict:
        win = self.window
        out = {"excluded": bool(getattr(win, "excluded", False)), "shown": self.shown, "frames": self.frames,
               "focusTaken": self.focus_taken, "error": self.error, "fxError": self.fx_error, "dot": self._dot}
        if self.scene is not None and hasattr(self.scene, "status"):
            out["scene"] = self.scene.status()
        return out


# --- the live check: is the dot left out of what the app captures? ---

def check_captures(dot, radius: int = DOT_RADIUS, save_to=None) -> dict:
    """Capture the game both ways the reader does (PrintWindow and the screen copy) and count dot
    pixels around `dot` (game px). The screen copy would show the overlay unless Windows leaves it out.
    `save_to`: a folder to write both captures to as PNGs."""
    from e7ge import screen

    ctypes, wintypes, user32, gdi32 = screen._win32()
    with screen._DpiAware(ctypes, user32):
        hwnd = screen._find(user32)
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        w, h = rect.right, rect.bottom
        window = screen._grab(ctypes, wintypes, user32, gdi32, hwnd, w, h, from_screen=False)
        copied = screen._grab(ctypes, wintypes, user32, gdi32, hwnd, w, h, from_screen=True)
    x, y, r = int(round(dot[0])), int(round(dot[1])), radius + 2
    box = (x - r, y - r, x + r + 1, y + r + 1)
    in_window, in_copy = magenta_count(window, w, h, box), magenta_count(copied, w, h, box)
    out = {"size": [w, h], "dot": [x, y], "printWindow": in_window, "screenCopy": in_copy,
           "leftOut": in_copy - in_window < CHECK_MIN}
    if save_to is not None:
        stamp = time.strftime("%Y-%m-%d-%H%M%S")
        for name, pixels in (("window", window), ("screen-copy", copied)):
            path = save_to / f"overlay-check-{stamp}-{name}.png"
            path.write_bytes(screen.png_bytes(w, h, pixels))
            out[name] = str(path)
    return out
