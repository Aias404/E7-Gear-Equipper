"""Clicks, wheel scrolls, drags and a few keys for the Epic Seven window (roadmap step 7).

Positions are game-picture pixels: the game window's client area, the same space as a capture
(`screen.capture`). They are turned into screen pixels with ClientToScreen when each action
runs, so a moved window, a second monitor to the left (negative screen x) and Windows' display
scaling all work.

Safety, checked before every step and every few milliseconds in between (a watcher thread):
- F12 (the stop key) stops everything.
- Live: the user moving the mouse more than `MOUSE_SLACK` px from where this layer last put
  it stops everything. A smaller nudge doesn't; a click puts the cursor back on its spot first.
- Live: the game must be the window in front. This layer never brings it forward.
- A position outside the game picture is refused.
Once stopped, every further call raises `Stopped` until `begin()` is called again.

Dry run (the default) sends nothing: every step is only written to `log`.

A presenter (optional, e.g. `overlay.Overlay` or the chibi's `chibi.helper.RunHelper`) is shown each
spot first: `presenter.go(x, y, kind)` gets game-picture pixels and the step's kind before the cursor
moves there, in dry runs too, and returns how many seconds to wait (waited with `wait()`, so F12
and the mouse still stop the run meanwhile). The kind says what the step is for, so the chibi can play
the matching animation: "move", "click", "drag", "scroll_down"/"scroll_up", "type", and what the caller
names for a click: the kind of button (`chibi.impact.BODY`: "item", "change", "dialog", "tab", "sort", "card",
"menu", "back", "go", "button"; the older "pick", "press", "confirm", "tap" still work). A click
or scroll is sent `pause` s after the wait, so the wait is that much shorter: the button goes down on the
animation's click frame. Live, `presenter.active(on, at)` (if it has one) is told when this layer takes
the mouse (`begin`, with where the cursor is in game pixels) and when it lets go (`end`, `hand_over`,
`reset`, and any stop, right away), which is when the chibi hides and restores the real arrow.
It only draws; a presenter that fails is ignored.

Windows only for real input (ctypes, standard library). Tests use `FakeBackend`.
"""

from __future__ import annotations

import re
import threading
import time

# px the cursor may drift from where we put it before we count it as the user's. 4 was too strict: a run stopped
# without anyone touching the mouse (live 2026-12-26). Taking the mouse passes 40 px in a moment.
MOUSE_SLACK = 40
WATCH_PERIOD = 0.015  # s between the watcher thread's looks at F12 and the mouse
STEP = 0.01  # s: waits are cut into steps this long, with a check after each
PAUSE = 0.06  # s between the parts of a click (move, press, release)
WHEEL_DELTA = 120

VK = {"esc": 0x1B, "enter": 0x0D, "backspace": 0x08, "f12": 0x7B}
KEYS = ("esc", "enter", "backspace")  # the only keys `key()` may send
TEXT = re.compile(r"[A-Za-z0-9 .,'&()\-]{1,40}")  # what `type_text()` may type: hero names for the search box


class InputError(RuntimeError):
    """An action was refused; the message says why, for the user."""


class Stopped(InputError):
    """The run was stopped: by the stop key, the user's mouse, or the game window."""

    MESSAGES = {
        "stop_key": "Stopped: you pressed F12.",
        "mouse_moved": "Stopped: the mouse moved.",
        "not_in_front": "Stopped: Epic Seven isn't the window in front.",
        "window_gone": "Stopped: the Epic Seven window is gone or minimised.",
        "page": "Stopped from the page.",
    }

    def __init__(self, reason: str, moved: int = 0):
        self.reason, self.moved = reason, moved  # moved: px, for mouse_moved
        super().__init__(f"Stopped: the mouse moved {moved} px." if moved
                         else self.MESSAGES.get(reason, f"Stopped: {reason}."))


# --- backends: where the input actually goes ---

class FakeBackend:
    """A pretend game window and mouse, for tests. Records what would have been sent."""

    def __init__(self, client=(1493, 840), origin=(100, 50), cursor=(0, 0)):
        self.client, self.origin = tuple(client), tuple(origin)
        self.cursor_pos = tuple(cursor)
        self.front, self.gone, self.stop_down = True, False, False
        self.events = []  # ("move", x, y) / ("down",) / ("up",) / ("wheel", delta) / ("key", vk)

    def client_rect(self):
        if self.gone:
            raise Stopped("window_gone")
        return (*self.origin, *self.client)

    def in_front(self) -> bool:
        return self.front and not self.gone

    def cursor(self):
        return self.cursor_pos

    def key_down(self, vk: int) -> bool:
        return self.stop_down

    def move(self, x, y):
        self.cursor_pos = (x, y)
        self.events.append(("move", x, y))

    def button(self, down: bool):
        self.events.append(("down",) if down else ("up",))

    def wheel(self, delta: int):
        self.events.append(("wheel", delta))

    def key(self, vk: int):
        self.events.append(("key", vk))

    def char(self, ch: str):
        self.events.append(("char", ch))


class Win32Backend:
    """SendInput into the window titled "Epic Seven". All positions are physical screen pixels."""

    def __init__(self):
        from e7ge import screen
        self._screen = screen
        ctypes, wintypes, user32, _ = screen._win32()
        self.ctypes, self.wintypes, self.user32 = ctypes, wintypes, user32
        for name, args, res in (
            ("GetForegroundWindow", [], wintypes.HWND),
            ("GetCursorPos", [ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
            ("SetCursorPos", [ctypes.c_int, ctypes.c_int], wintypes.BOOL),
            ("GetAsyncKeyState", [ctypes.c_int], ctypes.c_short),
            ("GetSystemMetrics", [ctypes.c_int], ctypes.c_int),
            ("MapVirtualKeyW", [wintypes.UINT, wintypes.UINT], wintypes.UINT),
            ("GetAncestor", [wintypes.HWND, wintypes.UINT], wintypes.HWND),
        ):
            getattr(user32, name).argtypes, getattr(user32, name).restype = args, res
        self._types()

    def _types(self):
        ctypes, w = self.ctypes, self.wintypes
        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                        ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", _U)]

        self.INPUT, self.MOUSEINPUT, self.KEYBDINPUT = INPUT, MOUSEINPUT, KEYBDINPUT
        self.user32.SendInput.argtypes = [w.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = w.UINT

    def _dpi(self):
        return self._screen._DpiAware(self.ctypes, self.user32)

    def _hwnd(self):
        try:
            return self._screen._find(self.user32)
        except self._screen.ScreenError:
            raise Stopped("window_gone") from None

    def client_rect(self):
        with self._dpi():
            hwnd = self._hwnd()
            rect, origin = self.wintypes.RECT(), self.wintypes.POINT(0, 0)
            self.user32.GetClientRect(hwnd, self.ctypes.byref(rect))
            self.user32.ClientToScreen(hwnd, self.ctypes.byref(origin))
            return origin.x, origin.y, rect.right, rect.bottom

    def in_front(self) -> bool:
        hwnd = self._hwnd()
        fg = self.user32.GetForegroundWindow()
        return bool(fg) and (fg == hwnd or self.user32.GetAncestor(fg, 2) == hwnd)  # GA_ROOT

    def cursor(self):
        """Screen pixels, or None when Windows won't say (it refuses while a secure screen is up)."""
        with self._dpi():
            p = self.wintypes.POINT()
            return (p.x, p.y) if self.user32.GetCursorPos(self.ctypes.byref(p)) else None

    def key_down(self, vk: int) -> bool:
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def _send(self, *inputs):
        arr = (self.INPUT * len(inputs))(*inputs)
        if self.user32.SendInput(len(inputs), arr, self.ctypes.sizeof(self.INPUT)) != len(inputs):
            raise InputError("Windows refused the input (is the game running as administrator?).")

    def _mouse(self, flags, dx=0, dy=0, data=0):
        return self.INPUT(0, self.INPUT._fields_[1][1](mi=self.MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)))

    def move(self, x, y):
        MOVE, ABSOLUTE, VIRTUALDESK = 0x0001, 0x8000, 0x4000
        with self._dpi():
            g = self.user32.GetSystemMetrics
            vx, vy, vw, vh = g(76), g(77), g(78), g(79)  # the whole virtual desktop
            nx = round((x - vx) * 65535 / max(1, vw - 1))
            ny = round((y - vy) * 65535 / max(1, vh - 1))
            self._send(self._mouse(MOVE | ABSOLUTE | VIRTUALDESK, nx, ny))
            if self.cursor() != (x, y):  # rounding on odd desktop sizes: put it exactly
                self.user32.SetCursorPos(x, y)

    def button(self, down: bool):
        self._send(self._mouse(0x0002 if down else 0x0004))  # LEFTDOWN / LEFTUP

    def wheel(self, delta: int):
        self._send(self._mouse(0x0800, data=delta))  # WHEEL

    def key(self, vk: int):
        SCANCODE, KEYUP = 0x0008, 0x0002
        scan = self.user32.MapVirtualKeyW(vk, 0)
        U = self.INPUT._fields_[1][1]
        down = self.INPUT(1, U(ki=self.KEYBDINPUT(0, scan, SCANCODE, 0, 0)))
        up = self.INPUT(1, U(ki=self.KEYBDINPUT(0, scan, SCANCODE | KEYUP, 0, 0)))
        self._send(down, up)

    def char(self, ch: str):
        """One typed character (KEYEVENTF_UNICODE: the game gets it as text, whatever the keyboard layout)."""
        UNICODE, KEYUP = 0x0004, 0x0002
        U = self.INPUT._fields_[1][1]
        code = ord(ch)
        self._send(self.INPUT(1, U(ki=self.KEYBDINPUT(0, code, UNICODE, 0, 0))),
                   self.INPUT(1, U(ki=self.KEYBDINPUT(0, code, UNICODE | KEYUP, 0, 0))))


# --- the layer ---

class Input:
    """Safe input for the game. Use as `with Input(dry_run=False) as inp: inp.click(x, y)`.

    dry_run (default True) sends nothing and only logs. `log` holds one dict per step."""

    def __init__(self, backend=None, dry_run: bool = True, stop_key: str = "f12",
                 sleep=time.sleep, clock=time.monotonic, pause: float = PAUSE, watch: bool = True,
                 presenter=None):
        self.backend = backend if backend is not None else Win32Backend()
        self.presenter = presenter
        self.dry_run, self.stop_vk = dry_run, VK[stop_key.lower()]
        self.sleep, self.clock, self.pause, self.watch = sleep, clock, pause, watch
        self.log: list = []
        self.stopped: Stopped | None = None
        self._expected = None  # where we last left the cursor (screen px)
        self._lock = threading.RLock()
        self._running = False
        self._paused = False
        self._thread = None

    # -- starting and stopping --

    def begin(self) -> "Input":
        if self.stopped is not None and self._thread is not None:
            self._running = False
            self._thread.join(timeout=1)  # the old watcher ends, a new one starts below
        self.stopped, self._paused = None, False
        self._expected = self.backend.cursor()
        self._running = True
        if not self.dry_run:  # before the watcher: a stop it sees right away must find the arrow taken
            self._active(True, self._game_point(self._expected))
        # A several-heroes run begins again for each hero: one watcher is enough (a stopped one has ended)
        if self.watch and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._watch, name="e7ge-input-watch", daemon=True)
            self._thread.start()
        self._note("begin")
        return self

    def _active(self, on: bool, at=None) -> None:
        """Tell the presenter whether this layer has the mouse (the chibi hides the arrow meanwhile)."""
        fn = getattr(self.presenter, "active", None)
        if fn is None:
            return
        try:
            fn(on, at)
        except Exception:  # noqa: BLE001  the picture must never stop the input
            pass

    def _game_point(self, screen_xy):
        """A screen point in game-picture pixels, or None when it isn't over the game (or isn't known)."""
        if screen_xy is None:
            return None
        try:
            ox, oy, w, h = self.backend.client_rect()
        except Exception:  # noqa: BLE001
            return None
        x, y = screen_xy[0] - ox, screen_xy[1] - oy
        return (x, y) if 0 <= x < w and 0 <= y < h else None

    def hand_over(self) -> None:
        """Hand the mouse to the user (e.g. to press Change themselves): until begin(), moving the
        mouse or another window in front doesn't stop anything. F12 still stops in check()."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        self._expected, self.stopped, self._paused = None, None, True
        self._active(False)
        self._note("hand_over")

    def reset(self) -> None:
        """Forget a stop, to resume a stopped run: like before the first begin() (the watcher is off,
        check() can wait for the game to come to the front again)."""
        self.end()
        self._expected, self.stopped, self._paused = None, None, False
        self._note("reset")

    def end(self) -> None:
        self._running = False
        self._active(False)
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        self._note("end", stopped=self.stopped.reason if self.stopped else None)

    def __enter__(self):
        return self.begin()

    def __exit__(self, *exc):
        self.end()

    def stop(self, reason: str, moved: int = 0) -> None:
        """Stop from outside (e.g. a Stop button on the page)."""
        with self._lock:
            # the game losing the front can be a popup of its own (forget_front): a later F12 or mouse move wins
            if self.stopped is not None and (self.stopped.reason != "not_in_front" or reason == "not_in_front"):
                return
            self.stopped = Stopped(reason, moved)
        self._active(False)  # the arrow back right away, before the run has even noticed

    def forget_front(self) -> None:
        """Go on after another window took the front. Only that stop is forgotten: F12 or the mouse since
        then is raised, and both stay watched (unlike reset())."""
        with self._lock:
            if self.stopped is not None and self.stopped.reason != "not_in_front":
                raise self.stopped
            self.stopped = None

    def _watch(self):
        while self._running and (self.stopped is None or self.stopped.reason == "not_in_front"):
            try:
                self._look()
            except Stopped as e:
                self.stop(e.reason, e.moved)
            except Exception:  # noqa: BLE001  a failed look must not kill the stop key
                pass
            time.sleep(WATCH_PERIOD)

    def _look(self):
        """F12 and the mouse; holds the lock so it never looks halfway through our own move."""
        if self.backend.key_down(self.stop_vk):
            raise Stopped("stop_key")
        if self.dry_run:
            return
        with self._lock:
            if (moved := self._drift()) > MOUSE_SLACK:
                raise Stopped("mouse_moved", moved)

    def _drift(self) -> int:
        """px between the cursor and where we left it (the larger of across and down); 0 when either isn't known."""
        at = self.backend.cursor()
        if self._expected is None or at is None:
            return 0
        return max(abs(at[0] - self._expected[0]), abs(at[1] - self._expected[1]))

    def check(self) -> None:
        """Raise Stopped if anything says stop. Call it between reads; every action calls it too.
        Before begin() it can be used to wait for the game to come to the front (begin() clears it)."""
        if self.stopped is None:
            try:
                self._look()
                if not self.dry_run and not self._paused and not self.backend.in_front():
                    raise Stopped("not_in_front")
            except Stopped as e:
                self.stop(e.reason, e.moved)
        if self.stopped is not None:
            raise self.stopped

    def wait(self, seconds: float) -> None:
        """Sleep, checking every few milliseconds so F12 works while waiting."""
        end = self.clock() + seconds
        self.check()
        while (left := end - self.clock()) > 0:
            self.sleep(min(STEP, left))
            self.check()

    # -- positions --

    def to_screen(self, x, y) -> tuple:
        """Game-picture pixels → screen pixels. Refuses a point outside the game."""
        ox, oy, w, h = self.backend.client_rect()
        if not (0 <= x < w and 0 <= y < h):
            raise InputError(f"({x}, {y}) is outside the game picture ({w} × {h}).")
        return ox + int(round(x)), oy + int(round(y))

    # -- actions --

    def _note(self, action, **info):
        self.log.append({"action": action, "dryRun": self.dry_run, "t": round(self.clock(), 3), **info})

    def _started(self):
        if not self._running:
            raise InputError("Input isn't started: use `with Input(...)` or call begin().")

    def _move_to(self, sx, sy):
        self._started()
        self.check()
        if self.dry_run:
            return
        with self._lock:
            self.backend.move(sx, sy)
            self._expected = (sx, sy)
            if self._drift() > 1:
                self.stop("cursor_misplaced")
                raise InputError(f"The cursor went to {self.backend.cursor()}, not {(sx, sy)}: that spot is off "
                                 "the screen (move the whole game window onto it), or display scaling is off.")

    def _present(self, x, y, kind: str, lead: float = 0.0) -> None:
        """Show the presenter the spot (game pixels) and wait as long as it asks, less `lead`: the time
        the step itself takes before it sends anything (so a click lands on the animation's click frame)."""
        if self.presenter is None:
            return
        self._started()
        try:
            delay = float(self.presenter.go(x, y, kind) or 0)
        except Exception:  # noqa: BLE001  the picture must never stop the input
            delay = 0.0
        delay = min(delay, 5.0) - lead
        if delay > 0:
            self.wait(delay)

    def _release(self):
        if not self.dry_run:
            with self._lock:
                self.backend.button(False)

    def move(self, x, y) -> None:
        sx, sy = self.to_screen(x, y)
        self._note("move", x=x, y=y, screenX=sx, screenY=sy)
        self._present(x, y, "move")
        self._move_to(sx, sy)

    def click(self, x, y, kind: str = "click") -> None:
        """Left click. `kind` is only for the presenter: pick, press, confirm, tap (see the module docstring)."""
        sx, sy = self.to_screen(x, y)
        self._note("click", x=x, y=y, screenX=sx, screenY=sy, kind=kind)
        self._present(x, y, kind, lead=self.pause)
        self._move_to(sx, sy)
        self.wait(self.pause)
        if self.dry_run:
            return
        with self._lock:
            if self._drift():  # nudged since the move: never press beside the button
                self._move_to(sx, sy)
            self.backend.button(True)
        try:
            self.wait(self.pause)
        finally:
            self._release()  # never leave the button held down, even when stopped

    def scroll(self, x, y, notches: int) -> None:
        """Mouse wheel over a point. Positive notches scroll the list down (wheel towards you)."""
        sx, sy = self.to_screen(x, y)
        self._note("scroll", x=x, y=y, screenX=sx, screenY=sy, notches=notches)
        self._present(x, y, "scroll_down" if notches > 0 else "scroll_up", lead=self.pause)
        self._move_to(sx, sy)
        step = -WHEEL_DELTA if notches > 0 else WHEEL_DELTA
        for _ in range(abs(int(notches))):
            self.wait(self.pause)
            if not self.dry_run:
                with self._lock:
                    self.backend.wheel(step)

    def drag(self, x0, y0, x1, y1, duration: float = 0.4) -> None:
        """Press at one point, move in small steps to another, release."""
        a, b = self.to_screen(x0, y0), self.to_screen(x1, y1)
        self._note("drag", x=x0, y=y0, toX=x1, toY=y1, screenX=a[0], screenY=a[1], duration=duration)
        self._present(x0, y0, "drag", lead=self.pause)
        self._move_to(*a)
        self.wait(self.pause)
        if self.dry_run:
            return
        with self._lock:
            self.backend.button(True)
        try:
            steps = max(2, int(duration / 0.02))
            for i in range(1, steps + 1):
                self.wait(duration / steps)
                self._move_to(round(a[0] + (b[0] - a[0]) * i / steps), round(a[1] + (b[1] - a[1]) * i / steps))
            self.wait(self.pause)
        finally:
            self._release()

    def type_text(self, text: str, at=None) -> None:
        """Type a hero name into the game's search box (letters, digits and a few marks only).
        `at`: where the box is (game pixels), for the presenter only; the box must have the focus already."""
        if not TEXT.fullmatch(text or ""):
            raise InputError(f"Won't type {text!r}: only hero names can be typed.")
        self._started()
        self._note("type", text=text)
        if at is not None:
            self._present(at[0], at[1], "type")
        for ch in text:
            self.check()
            if not self.dry_run:
                with self._lock:
                    self.backend.char(ch)
            self.wait(0.03)
        self.wait(self.pause)

    def key(self, name: str) -> None:
        name = name.lower()
        if name not in KEYS:
            raise InputError(f"The key {name!r} isn't allowed.")
        self._started()
        self._note("key", key=name)
        self.check()
        if not self.dry_run:
            with self._lock:
                self.backend.key(VK[name])
        self.wait(self.pause)


# --- the first live test: hover over the slot tabs and the Change button, click the tabs ---

def test_points(width: int, height: int) -> list:
    """(label, x, y) in game-picture pixels for the Manage Equipment screen at this size."""
    from e7ge.reader import gearlist
    s = width / gearlist.REF_W
    ty = (gearlist.TAB_Y[0] + gearlist.TAB_Y[1]) / 2
    pts = [(slot, x * s, ty * s) for slot, x in zip(gearlist.SLOTS, gearlist.TAB_X)]
    x0, y0, x1, y1 = gearlist.CHANGE_BUTTON
    pts.append(("Change", (x0 + x1) / 2 * s, (y0 + y1) / 2 * s))
    return [(label, round(x), round(y)) for label, x, y in pts]


def run_test(inp: Input, width: int, height: int, click_tabs: bool = True, dwell: float = 0.6) -> list:
    """Hover over each tab and the Change button, then click each slot tab (never Change).
    Leaves the Weapon tab open. Returns the log."""
    points = test_points(width, height)
    with inp:
        for label, x, y in points:
            inp.move(x, y)
            inp.log[-1]["label"] = label
            inp.wait(dwell)
        if click_tabs:
            for label, x, y in points:
                if label == "Change":
                    continue  # never
                inp.click(x, y)
                inp.log[-1]["label"] = label
                inp.wait(dwell)
            inp.click(*points[0][1:])
            inp.log[-1]["label"] = points[0][0]
    return inp.log
