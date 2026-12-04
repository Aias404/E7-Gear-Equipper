"""Finding and starting Fribbels' Epic 7 Optimizer."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

EXE_NAME = "FribbelsE7Optimizer.exe"


def default_locations() -> list:
    """Where the Fribbels installer puts the app by default (per-machine), plus per-user installs."""
    out = []
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(var)
        if base:
            out.append(Path(base) / "FribbelsE7Optimizer" / EXE_NAME)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(Path(local) / "Programs" / "FribbelsE7Optimizer" / EXE_NAME)
        out.append(Path(local) / "Programs" / "fribbels-e7-optimizer" / EXE_NAME)
    return out


def clean_path(text: str) -> Path:
    """Accept what Windows' 'Copy as path' gives: quotes around it."""
    return Path(str(text).strip().strip('"').strip("'")).expanduser()


def validate_exe(path: Path) -> Path:
    if path.is_dir():
        path = path / EXE_NAME
    if not path.is_file():
        raise FileNotFoundError(f"No file at {path}")
    if path.suffix.lower() != ".exe":
        raise ValueError("Pick the optimizer's .exe file.")
    return path


def find_exe(configured: str | None):
    if configured:
        p = Path(configured)
        if p.is_file():
            return p
    for p in default_locations():
        if p.is_file():
            return p
    return None


def launch(exe: Path) -> None:
    kwargs = {"cwd": str(exe.parent)}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([str(exe)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
