"""Recording while watching: catch what the game shows around pressing Change.

The confirm dialog after Change has never been captured, and `gearlist.is_covered` was tuned
without one. So while watch mode runs, this keeps the last few seconds of full-size frames in
memory, and when something notable happens it saves them, plus the next few seconds, as PNGs:

- the screen starts or stops looking covered (a dialog);
- the title changes (another screen, or the dialog hides the title);
- the Change button turns green or grey;
- the selected item, or who it's worn by, changes;
- the hero's own squares change (shown while no item is selected);
- an equip is recorded in the scan.

Every read also goes into `log.jsonl`, with the numbers the dialog check uses, so the check can
be tuned from real captures. Everything lands in `screens/watch-<time>/`; the last few sessions
are kept. PNGs are written by a background thread so watching stays at 5 reads a second.

Only reads the screen; it never clicks.
"""

from __future__ import annotations

import json
import queue
import shutil
import threading
import time
from collections import deque
from pathlib import Path

from e7ge.reader import gearlist

BEFORE = 3.0  # seconds of frames kept in memory, saved when something happens
AFTER = 2.0  # seconds of frames saved after it
MAX_FRAMES = 400  # per session, so a long watch can't fill the disk
KEEP_SESSIONS = 5  # watch-* folders kept in the screens folder


def facts(img, shown, result: dict) -> dict:
    """What a read saw that matters around pressing Change, small enough to log every tick."""
    sc = gearlist._Scale(img.shape[1], img.shape[0])
    sel = (result or {}).get("selected") or {}
    d = shown.details or {}
    main = d.get("main") or {}
    return {
        "gearList": shown.is_gear_list,
        "title": shown.title,
        "covered": shown.covered,
        "dialog": shown.dialog,
        "spots": gearlist.bright_levels(img, sc),
        "change": gearlist.change_enabled(img, sc),
        "slot": shown.slot,
        "selected": " ".join(str(v) for v in (d.get("set"), d.get("gear"), main.get("value")) if v) or None,
        "equipped": d.get("equipped"),
        "wornBy": d.get("wornBy"),
        "isPlanned": sel.get("isPlanned"),
        "differences": (sel.get("comparison") or {}).get("differences") or None,
        "heroGear": _hero_gear(shown.hero_panel),
        "recorded": (result or {}).get("recorded"),
    }


def _hero_gear(panel) -> str | None:
    """The hero's own six squares in short (rank and set per slot), when no item is selected."""
    worn = (panel or {}).get("worn") or {}
    if not worn:
        return None
    return " ".join(f"{slot}:{(v or {}).get('rank') or '-'}/{((v or {}).get('set') or '-').removesuffix('Set')}"
                    for slot, v in worn.items())


# A change in any of these saves the frames around it.
EVENT_KEYS = ("gearList", "title", "covered", "change", "selected", "equipped", "wornBy", "heroGear", "recorded")


def _event(prev: dict | None, now: dict) -> list:
    if prev is None:
        return []
    out = [k for k in EVENT_KEYS if k != "recorded" and prev.get(k) != now.get(k)]
    if now.get("recorded"):
        out.append("recorded")
    return out


class Recorder:
    def __init__(self, root: Path, clock=time.monotonic, before: float = BEFORE, after: float = AFTER,
                 max_frames: int = MAX_FRAMES, background: bool = True):
        self.root, self._clock = Path(root), clock
        self._before, self._after, self._max = before, after, max_frames
        self.folder: Path | None = None
        self._buffer = deque()  # (time, frame number, img) not yet saved
        self._prev = None
        self._until = None  # save every frame until this time
        self._n = 0  # frames seen
        self.saved = 0
        self.events = 0
        self._queue = queue.Queue() if background else None
        self._thread = None
        self._started = time.time()

    def _open(self) -> Path:
        if self.folder is None:
            self.root.mkdir(parents=True, exist_ok=True)
            name = time.strftime("watch-%Y-%m-%d-%H%M%S", time.localtime(self._started))
            folder, n = self.root / name, 1
            while folder.exists():
                n += 1
                folder = self.root / f"{name}-{n}"
            folder.mkdir()
            self.folder = folder
            for old in sorted(p for p in self.root.glob("watch-*") if p.is_dir())[:-KEEP_SESSIONS]:
                shutil.rmtree(old, ignore_errors=True)
        return self.folder

    def add(self, img, shown, result: dict) -> list:
        """One read. Returns the reasons it saved frames (empty most of the time)."""
        now = self._clock()
        self._n += 1
        f = facts(img, shown, result)
        reasons = _event(self._prev, f)
        self._prev = f
        folder = self._open()
        line = {"frame": self._n, "t": round(now, 3), "at": time.strftime("%H:%M:%S"), **f}
        if reasons:
            line["event"] = reasons
        with open(folder / "log.jsonl", "a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")
        self._buffer.append((now, self._n, img))
        if reasons:
            self.events += 1
            self._until = now + self._after
        if self._until is not None and now <= self._until:
            while self._buffer:
                self._save(*self._buffer.popleft())
        else:
            self._until = None
            while self._buffer and self._buffer[0][0] < now - self._before:
                self._buffer.popleft()
        return reasons

    def _save(self, t, n, img) -> None:
        if self.saved >= self._max:
            return
        self.saved += 1
        path = self.folder / f"frame-{n:05d}.png"
        if self._queue is None:
            _write_png(path, img)
            return
        self._queue.put((path, img))
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._drain, name="e7ge-record", daemon=True)
            self._thread.start()

    def _drain(self) -> None:
        while True:
            try:
                path, img = self._queue.get(timeout=5)
            except queue.Empty:
                return
            try:
                _write_png(path, img)
            except Exception:  # a frame that can't be written is skipped; watching goes on
                pass
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 10) -> None:
        """Wait until the queued frames are written (tests, and when watching stops)."""
        end = time.monotonic() + timeout
        while self._queue is not None and self._queue.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.02)

    def status(self) -> dict:
        return {"folder": str(self.folder) if self.folder else None,
                "name": self.folder.name if self.folder else None,
                "frames": self.saved, "events": self.events}


def _write_png(path: Path, img) -> None:
    import cv2
    ok, data = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if ok:
        path.write_bytes(data.tobytes())
