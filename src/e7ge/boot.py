"""Starts the newest app code: the code inside the exe, or a newer copy the updater downloaded (`e7ge.update`).

Runs from the exe before anything else of the app is imported, so it only uses the standard library and is
kept small: this file itself is only ever updated by a new exe ("big update").

The data folder holds `code/<build>/e7ge/` (downloaded code) and `code/current.json` ({"build": n}). A start of
downloaded code writes `code/starting.json` first and `started()` removes it once the app is up; finding it on
the next start means that code crashed while starting, so it is marked bad and the exe's own code is used.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CODE = "code"
CURRENT = "current.json"
STARTING = "starting.json"
BAD = "bad.json"
BUILD_FILE = "_build.json"  # written by packaging/code_pack.py stamp: build number, commit, version, repo

used: dict = {}  # what start() picked: {"exe": exe's build info, "build": downloaded build or None, "folder": ...}


def data_dir() -> Path:
    """The same folder as `appdata.data_dir()` (not imported here: that would load the exe's copy of e7ge)."""
    override = os.environ.get("E7GE_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "E7GearEquipper"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "e7-gear-equipper"


def _read(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def bundled_info() -> dict:
    """Build info of the code inside the exe (or next to this file when run from source)."""
    base = Path(getattr(sys, "_MEIPASS", "")) / "e7ge" if getattr(sys, "frozen", False) else Path(__file__).parent
    return _read(base / BUILD_FILE, {}) or {}


def bad_builds(data: Path) -> set:
    return set(_read(data / CODE / BAD, []) or [])


def mark_bad(data: Path, build: int) -> None:
    _write(data / CODE / BAD, sorted(bad_builds(data) | {build}))
    try:
        (data / CODE / STARTING).unlink()
    except OSError:
        pass


def choose(data: Path, exe_build: int) -> tuple:
    """(build, folder) of downloaded code newer than the exe's, or (None, None) to use the exe's own code."""
    code = data / CODE
    current = _read(code / CURRENT, {}) or {}
    build = current.get("build")
    if not isinstance(build, int) or build <= exe_build or build in bad_builds(data):
        return None, None
    folder = code / str(build)
    if not (folder / "e7ge" / "__init__.py").is_file():
        return None, None
    starting = _read(code / STARTING, {}) or {}
    if starting.get("build") == build:  # the last start of this code never got going
        mark_bad(data, build)
        return None, None
    return build, folder


def start(data: Path | None = None) -> dict:
    """Use downloaded code if there is newer code that works: call before importing anything else from e7ge."""
    exe = bundled_info()
    used.update(exe=exe, build=None, folder=None)
    if not getattr(sys, "frozen", False) and data is None:
        return used  # from source: git pull updates it
    data = data or data_dir()
    try:
        build, folder = choose(data, int(exe.get("build") or 0))
        if build is None:
            return used
        _write(data / CODE / STARTING, {"build": build})
    except OSError:
        return used
    for name in list(sys.modules):  # this package was loaded from the exe: load it again from the new folder
        if name == "e7ge" or name.startswith("e7ge."):
            del sys.modules[name]
    sys.path.insert(0, str(folder))
    used.update(build=build, folder=str(folder))
    sys._e7ge_boot = dict(used)  # e7ge.update reads it: the new copy of this module doesn't know
    return used


def started(data: Path | None = None) -> None:
    """The app is up: the downloaded code it runs works."""
    try:
        ((data or data_dir()) / CODE / STARTING).unlink()
    except OSError:
        pass


def failed_to_start() -> bool:
    """Starting the downloaded code raised: mark it bad. True = start again with the exe's own code."""
    build = used.get("build")
    data = data_dir()
    if build is None or not (data / CODE / STARTING).is_file():  # no update, or it got going: a later problem
        return False
    try:
        mark_bad(data, build)
    except OSError:
        return False
    return True
