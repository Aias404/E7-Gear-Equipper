"""The app's own files: the last scan, settings (nicknames, hero links) and the icon cache."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

_lock = threading.Lock()


def data_dir() -> Path:
    override = os.environ.get("E7GE_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "E7GearEquipper"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "e7-gear-equipper"
    base.mkdir(parents=True, exist_ok=True)
    return base


def clean_path(text: str) -> Path:
    """Accept what Windows' 'Copy as path' gives: quotes around it."""
    return Path(str(text).strip().strip('"').strip("'")).expanduser()


def read_json(name: str, default=None):
    path = data_dir() / name
    try:
        with _lock, path.open(encoding="utf-8") as f:  # an open file blocks os.replace on Windows
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        return default


def write_json(name: str, data) -> Path:
    return write_bytes(name, json.dumps(data).encode("utf-8"))


def write_bytes(name: str, data: bytes) -> Path:
    """Write atomically, so a crash mid-write never leaves a half file behind."""
    path = data_dir() / name
    with _lock:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            _replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return path


def _replace(tmp: str, path: Path, tries: int = 20, pause: float = 0.05) -> None:
    """os.replace, retried: on Windows it fails with "Access is denied" while another program (a virus
    scanner, an editor, Windows' search indexer) has the file open for a moment (seen on scan.json)."""
    for n in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(pause)


SCAN_FILE = "scan.json"
SETTINGS_FILE = "settings.json"


def load_settings() -> dict:
    s = read_json(SETTINGS_FILE, {}) or {}
    s.setdefault("nicknames", {})  # in-game unit ID -> nickname
    return s


def save_settings(settings: dict) -> None:
    write_json(SETTINGS_FILE, settings)
