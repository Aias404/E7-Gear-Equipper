"""The app's own files: the last scan, settings (nicknames, hero links) and the icon cache."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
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


def read_json(name: str, default=None):
    path = data_dir() / name
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        return default


def write_json(name: str, data) -> Path:
    """Write atomically, so a crash mid-write never leaves a half file behind."""
    path = data_dir() / name
    with _lock:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return path


SCAN_FILE = "scan.json"
SETTINGS_FILE = "settings.json"


def load_settings() -> dict:
    s = read_json(SETTINGS_FILE, {}) or {}
    s.setdefault("nicknames", {})  # in-game unit ID -> nickname
    s.setdefault("links", {})  # optimizer hero ID -> in-game unit ID
    return s


def save_settings(settings: dict) -> None:
    write_json(SETTINGS_FILE, settings)
