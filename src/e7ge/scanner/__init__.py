"""Gear scanner: capture game traffic, decode it, keep the result as the current scan."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

from e7ge import appdata
from e7ge.save import default_save_dir
from e7ge.scanner import edits
from e7ge.scanner.capture import Capture, CaptureError
from e7ge.scanner.convert import convert_fribbels_export, convert_response
from e7ge.scanner.decode import DecodeError, FribbelsDecoder

IDLE, CAPTURING, DECODING, DONE, ERROR = "idle", "capturing", "decoding", "done", "error"


GEAR_TXT = "gear.txt"
scan_lock = threading.Lock()  # held to change the saved scan: an equip and the late gear load can come together


def gear_txt_path() -> Path:
    """Where Fribbels' Importer looks first when merging: his save folder."""
    return default_save_dir() / GEAR_TXT


def fribbels_gear(scan: dict) -> dict:
    """The scan as a Fribbels importer gear.txt ({items, heroes}), for Importer → Merge.
    Items already have his fields; heroes need only id, name, stars and awaken."""
    heroes = [{"id": u["unitId"], "name": u.get("name"), "code": u.get("code"),
               "stars": u.get("stars"), "awaken": u.get("awaken")}
              for u in scan.get("heroes") or [] if isinstance(u, dict) and u.get("unitId")]
    return {"items": [d for d in scan.get("items") or [] if isinstance(d, dict)], "heroes": heroes}


def write_gear_txt(scan: dict, path: Path | None = None) -> Path | None:
    """Keep a gear.txt for Fribbels next to his saves. Only when that folder exists; never fails."""
    path = path or gear_txt_path()
    if not path.parent.is_dir():
        return None
    try:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(fribbels_gear(scan), f)
        appdata._replace(tmp, path)
        return path
    except OSError:
        try:
            os.unlink(tmp)
        except (OSError, UnboundLocalError):
            pass
        return None


def _store(scan: dict) -> None:
    if scan.get("source") != "Fribbels gear.txt":  # that file came from Fribbels already
        written = write_gear_txt(edits.lay_over(scan))
        scan["gearTxt"] = str(written) if written else None
    appdata.write_json(appdata.SCAN_FILE, scan)


def save_scan(result: dict, source: str) -> dict:
    scan = {"scannedAt": time.time(), "source": source,
            "heroes": result["heroes"], "items": result["items"]}
    _store(scan)
    return scan


def _load_raw():
    """The scan as the game has it, without the corrections made by hand."""
    scan = appdata.read_json(appdata.SCAN_FILE)
    if isinstance(scan, dict) and isinstance(scan.get("items"), list):
        return scan
    return None


def load_scan():
    scan = _load_raw()
    return edits.lay_over(scan) if scan else None


def edit_gear(ingame_id: str, values: dict | None) -> None:
    """Correct a piece of the latest gear load by hand (None: back to the game's values)."""
    with scan_lock:
        scan = _load_raw()
        if not scan:
            raise ValueError("Load your gear from the game first.")
        edits.put(scan, ingame_id, values)
        _store(scan)  # gear.txt gets the correction too


def record_equip(ingame_id: str, unit_id: str) -> bool:
    """Write into the scan that a unit now wears an item (seen in the game after pressing Change).
    The unit's previous item of that slot goes back to the inventory. False if the scan lacks either."""
    with scan_lock:
        scan = _load_raw()
        if not scan:
            return False
        target = next((d for d in scan["items"] if isinstance(d, dict) and str(d.get("ingameId")) == str(ingame_id)), None)
        if target is None or not any(isinstance(u, dict) and str(u.get("unitId")) == str(unit_id)
                                     for u in scan.get("heroes") or []):
            return False
        for d in scan["items"]:
            if isinstance(d, dict) and d is not target and d.get("gear") == target.get("gear") \
                    and str(d.get("ingameEquippedId")) == str(unit_id):
                d["ingameEquippedId"] = ""
        target["ingameEquippedId"] = str(unit_id)
        scan["equipsSeen"] = int(scan.get("equipsSeen") or 0) + 1
        _store(scan)
        return True


def import_fribbels_export(data: dict) -> dict:
    result = convert_fribbels_export(data)
    if not result["items"]:
        raise ValueError("No scanned gear found in that file (items need an in-game ID).")
    with scan_lock:
        return save_scan(result, "Fribbels gear.txt")


class ScanSession:
    """One scan at a time: start() -> the player loads into the lobby -> stop()."""

    def __init__(self, decoder=None, capture_factory=Capture, on_done=None):
        self.decoder = decoder or FribbelsDecoder()
        self.capture_factory = capture_factory
        self.on_done = on_done
        self._lock = threading.Lock()
        self._capture = None
        self.state = IDLE
        self.message = ""
        self.started_at = None

    def status(self) -> dict:
        with self._lock:
            packets = self._capture.packets if self._capture is not None else 0
            failure = self._capture.error() if self._capture is not None and self.state == CAPTURING else None
            if failure is not None:
                self._capture.stop_quietly()
                self.state, self.message = ERROR, f"Capturing stopped with an error: {failure}"
            return {"state": self.state, "message": self.message, "packets": packets,
                    "startedAt": self.started_at}

    def start(self) -> None:
        with self._lock:
            if self.state in (CAPTURING, DECODING):
                raise RuntimeError("A scan is already running.")
            capture = self.capture_factory()
            try:
                capture.start()
            except CaptureError as e:
                self.state, self.message = ERROR, str(e)
                raise
            self._capture, self.state, self.message = capture, CAPTURING, ""
            self.started_at = time.time()

    def stop(self, wait: bool = False) -> None:
        with self._lock:
            if self.state != CAPTURING:
                raise RuntimeError("No scan is running.")
            try:
                payloads = self._capture.stop()
            except CaptureError as e:
                self.state, self.message = ERROR, str(e)
                return
            self.state, self.message = DECODING, "Reading your gear, this can take up to 30 seconds…"
        worker = threading.Thread(target=self._decode, args=(payloads,), daemon=True)
        worker.start()
        if wait:
            worker.join()

    def cancel(self) -> None:
        with self._lock:
            if self._capture is not None and self.state == CAPTURING:
                self._capture.stop()
            self.state, self.message = IDLE, ""

    def _finish(self, state: str, message: str) -> None:
        with self._lock:
            self.state, self.message = state, message

    def _decode(self, payloads: list) -> None:
        if not payloads:
            self._finish(ERROR, "No game traffic was captured. Start the scan with Epic Seven closed, "
                                "then open it and load into the lobby before stopping. A VPN or Hyper-V can also block it.")
            return
        try:
            result = convert_response(self.decoder.decode(payloads))
        except (DecodeError, ValueError) as e:
            self._finish(ERROR, str(e))
            return
        if not result["items"]:
            self._finish(ERROR, "Traffic was captured but no gear was found. Try again: close Epic Seven, "
                                "start the scan, then open the game and load into the lobby.")
            return
        with scan_lock:
            save_scan(result, "scanner")
        self._finish(DONE, f"Found {len(result['items'])} items and {len(result['heroes'])} heroes.")
        if self.on_done:
            self.on_done()
