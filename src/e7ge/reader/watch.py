"""Watch mode: read the game over and over (every 0.2 s) and keep the instructions up to date.

A full read takes about 0.35 s, too slow for that. So each tick does only the quick parts
(capture, title, tab, the Substat 1 list, and the grid's rank/portrait/set: about 0.1 s) and
the slow parts (the numbers under the squares, the details panel, the hero's stats) are read
once their part of the picture holds still, then reused until it changes. While you scroll, the
position updates live; when you stop, the numbers fill in.

Only reads the screen; it never clicks.
"""

from __future__ import annotations

import threading
import time

from e7ge.reader import gearlist, ocr

PERIOD = 0.2  # seconds between reads
IDLE_STOP = 15  # stop when nobody asked for the result for this many seconds (page closed)
FRAME_WIDTH = 960  # width of the picture sent to the page
STILL = 2.0  # mean difference (0-255) of a shrunk region below which it counts as unchanged

GRID = (850, 285, 1450, 745)
LEFT = (55, 90, 440, 815)  # the details panel or the hero's gear and stats


def signature(img, box, sc):
    """A small grey copy of a region, to see cheaply whether it changed."""
    import cv2
    part = gearlist._crop(img, sc.box(box))
    if part.size == 0:
        return None
    grey = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
    return cv2.resize(grey, (max(1, grey.shape[1] // 8), max(1, grey.shape[0] // 8)),
                      interpolation=cv2.INTER_AREA).astype("int16")


def same(a, b) -> bool:
    return a is not None and b is not None and a.shape == b.shape and float(abs(a - b).mean()) < STILL


class LiveReader:
    """Reads a stream of captures, redoing only what changed (see the module's docstring)."""

    def __init__(self):
        self._last = {}  # region -> signature on the previous tick
        self._cache = {}  # region -> (signature it was read at, what was read)

    def _region(self, name, img, box, sc, read, wait_still: bool):
        """What's in a region: reused while it looks the same as when it was read. With wait_still,
        a changed region is only read once it looks the same on two ticks in a row.
        Returns (value, read_now, pending)."""
        sig = signature(img, box, sc)
        prev, self._last[name] = self._last.get(name), sig
        cached = self._cache.get(name)
        if cached and same(cached[0], sig):
            return cached[1], False, False
        if wait_still and not same(prev, sig):
            return None, False, True
        value = read()
        self._cache[name] = (sig, value)
        return value, True, False

    def _text(self, name, img, box, sc) -> str:
        value, _, _ = self._region(name, img, box, sc, lambda: " ".join(
            line.text for line in ocr.read(gearlist._crop(img, sc.box(box)), scale=max(1.0, 1.5 / sc.s))), False)
        return value

    def read(self, img) -> tuple:
        """(GearListScreen, waiting): waiting is True while a slow part waits for its region to hold still."""
        import re
        h, w = img.shape[:2]
        sc = gearlist._Scale(w, h)
        title = self._text("title", img, gearlist.TITLE, sc)
        screen = gearlist.GearListScreen(w, h, "manage equipment" in title.lower(), title=title)
        if not screen.is_gear_list:
            return screen, False
        if gearlist.is_covered(img, sc):
            screen.covered = True
            screen.dialog, _, _ = self._region("dialog", img, gearlist.DIALOG_AREA, sc,
                                               lambda: gearlist.read_change_dialog(img, sc), False)
            return screen, False
        waiting = False
        screen.hero, _, _ = self._region("hero", img, gearlist.HERO, sc, lambda: gearlist.read_hero_name(img, sc), False)
        screen.slot = gearlist._active_tab(img, sc)
        sub = self._text("substat", img, gearlist.SUBSTAT1, sc)
        screen.sorted_by_stat = not re.search(r"\bA[l1I|]{2}\b", sub)
        screen.sort_popup = gearlist.read_sort_popup(img, sc)
        if screen.sort_popup is None:
            cells, _, grid_pending = self._region("grid", img, GRID, sc, lambda: gearlist.read_cells(img, sc), True)
            if grid_pending:  # moving: the quick read only, without the numbers under the squares
                cells = gearlist.read_cells(img, sc, values=False)
                waiting = True
            screen.cells = cells

        def left():
            details = gearlist.read_details(img, sc, selected=any(c.selected for c in screen.cells))
            return details, (gearlist.read_hero_panel(img, sc) if details is None else None)

        value, _, pending = self._region("left", img, LEFT, sc, left, True)
        if pending:
            screen.pending = waiting = True
        elif value:
            screen.details, screen.hero_panel = value
        return screen, waiting


class Watcher:
    """Runs the live reader in a thread. `explain(screen)` turns a reading into the page's result."""

    def __init__(self, explain, grab=None, period: float = PERIOD, idle_stop: float = IDLE_STOP,
                 clock=time.monotonic, sleep=time.sleep, recorder=None):
        from e7ge import screen
        self._explain, self._grab = explain, grab or screen.capture
        self._recorder = recorder  # record.Recorder: saves the frames around pressing Change
        self._record_error = None
        self._period, self._idle_stop, self._clock, self._sleep = period, idle_stop, clock, sleep
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._seq = 0
        self._result = None
        self._frame = None
        self._error = None
        self._read_ms = None
        self._last_poll = clock()

    def start(self) -> None:
        self._stop.clear()
        self._last_poll = self._clock()
        self._thread = threading.Thread(target=self._run, name="e7ge-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def status(self) -> dict:
        with self._lock:
            self._last_poll = self._clock()
            out = {"running": self.running, "seq": self._seq, "result": self._result, "error": self._error,
                   "readMs": self._read_ms}
            if self._recorder is not None:
                out["recording"] = {**self._recorder.status(), "error": self._record_error}
            return out

    def frame(self) -> bytes | None:
        with self._lock:
            return self._frame

    def tick(self, live: LiveReader, last_frame, waiting: bool) -> tuple:
        """One read. Returns (shrunk frame, waiting), to skip the next tick's work if nothing moved."""
        from e7ge import screen as screen_mod
        from e7ge.reader import assist
        started = self._clock()
        try:
            w, h, pixels = self._grab()
        except screen_mod.ScreenError as e:  # the game is minimised or closed: keep trying
            with self._lock:
                self._error, self._seq = str(e), self._seq + 1
            return None, False
        img = assist.to_bgr(w, h, pixels)
        whole = signature(img, (0, 0, gearlist.REF_W, gearlist.REF_H), gearlist._Scale(w, h))
        if same(whole, last_frame) and self._result is not None and not waiting:
            return whole, False  # nothing moved and nothing left to read
        shown, waiting = live.read(img)
        result = self._explain(shown)
        if self._recorder is not None and self._record_error is None:
            try:
                self._recorder.add(img, shown, result)
            except Exception as e:  # recording is a helper: watching goes on without it
                self._record_error = f"Recording stopped: {e}"
        frame = _jpeg(assist.mark(img, result))
        with self._lock:
            self._result, self._frame, self._error = result, frame, None
            self._read_ms = round((self._clock() - started) * 1000)
            self._seq += 1
        return whole, waiting

    def _run(self) -> None:
        live, last, waiting = LiveReader(), None, False
        try:
            while not self._stop.is_set():
                started = self._clock()
                if started - self._last_poll > self._idle_stop:
                    break
                last, waiting = self.tick(live, last, waiting)
                self._sleep(max(0.0, self._period - (self._clock() - started)))
        except Exception as e:  # anything unexpected stops watching, with the reason on the page
            with self._lock:
                self._error, self._seq = f"Watching stopped: {e}", self._seq + 1
        finally:
            self._stop.set()


def _jpeg(img) -> bytes:
    import cv2
    h, w = img.shape[:2]
    if w > FRAME_WIDTH:
        img = cv2.resize(img, (FRAME_WIDTH, round(h * FRAME_WIDTH / w)), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return data.tobytes() if ok else b""
