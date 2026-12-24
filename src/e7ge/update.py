"""Updates the app from GitHub by itself, like Fribbels' optimizer does (asked on 2026-12-05).

Two kinds of update:

- **Small (code only)**: every push to main that passes the tests is packed by `.github/workflows/app-update.yml`
  into `e7ge-code-<build>.zip` plus `update.json` on the GitHub release `code-latest`. The app downloads it by
  itself into `<data>/code/<build>/` and runs it from the next start (`e7ge.boot`), without a new exe.
- **Big (new exe)**: a new GitHub release `v*` (the exe has to change: new package, new Python, `RUNTIME` raised).
  **Update** downloads the new exe, swaps it for the running one (Windows lets a running exe be renamed) and
  restarts the app.

Code whose `RUNTIME` is higher than the exe's, or that imports a module the exe doesn't contain, is not installed:
it waits for the next big update. Only the release exe updates itself; from source, `git pull` does it.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from e7ge import RUNTIME, __version__, appdata, boot

RELEASE_TAG = "code-latest"  # the rolling GitHub release holding the latest code update
MANIFEST = "update.json"
EXE_NAME = "E7GearEquipper.exe"
FIRST_CHECK_AFTER = 10  # seconds after the app starts
CHECK_EVERY = 6 * 3600
API = "https://api.github.com"


class UpdateError(Exception):
    pass


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def exe_info() -> dict:
    """Build info of the running exe's own code (the downloaded code can be newer)."""
    used = getattr(sys, "_e7ge_boot", None)
    return dict((used or {}).get("exe") or boot.bundled_info())


def code_info() -> dict:
    """Build info of the code running now: {build, commit, version, repo, runtime}; {} from source."""
    return boot._read(Path(__file__).with_name(boot.BUILD_FILE), {}) or {}


def repo() -> str | None:
    return code_info().get("repo") or exe_info().get("repo")


def version_tuple(text) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", str(text or ""))[:3]) or (0,)


def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"E7GearEquipper/{__version__}",
                                               "Accept": "application/octet-stream, application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _download(url: str, path: Path, progress=None, timeout: float = 60) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": f"E7GearEquipper/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as r, path.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)


def fetch_manifest(repo_name: str, get=_get) -> dict | None:
    try:
        return json.loads(get(f"https://github.com/{repo_name}/releases/download/{RELEASE_TAG}/{MANIFEST}"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def latest_release(repo_name: str, get=_get) -> dict | None:
    """The newest full release (not the code-latest pre-release) that has the exe attached."""
    try:
        rel = json.loads(get(f"{API}/repos/{repo_name}/releases/latest"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == EXE_NAME), None)
    return {"version": rel.get("tag_name") or "", "url": asset and asset.get("browser_download_url"),
            "size": asset and asset.get("size"), "page": rel.get("html_url"), "notes": (rel.get("body") or "")[:3000]}


def plan(exe: dict, code: dict, manifest: dict | None, release: dict | None, bad=frozenset()) -> dict:
    """What to offer: {"kind": "exe" | "code" | "later" | None, ...}."""
    if release and release.get("url") and version_tuple(release["version"]) > version_tuple(exe.get("version")):
        return {"kind": "exe", **release}
    if manifest:
        build = int(manifest.get("build") or 0)
        if build > int(code.get("build") or 0) and build not in bad:
            info = {"build": build, "commit": manifest.get("commit"), "notes": manifest.get("notes") or "",
                    "version": manifest.get("version")}
            if int(manifest.get("runtime") or 1) > int(exe.get("runtime") or 1):
                return {"kind": "later", **info}
            return {"kind": "code", **info}
    return {"kind": None}


def missing_modules(package: Path, find=None) -> list:
    """Modules the code in `package` imports that this exe can't load (it only contains what its own code used).
    Imports inside a try block are optional and skipped."""
    find = find or _can_import
    names = set()
    for py in package.rglob("*.py"):
        try:
            tree = ast.parse(py.read_bytes())
        except SyntaxError as e:
            raise UpdateError(f"{py.name} doesn't load in this app: {e}") from e
        guarded = {id(n) for t in ast.walk(tree) if isinstance(t, ast.Try) for s in t.body for n in ast.walk(s)}
        for node in ast.walk(tree):
            if id(node) in guarded:
                continue
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names.add(node.module)
    names = {n for n in names if n.split(".")[0] not in ("e7ge", "__future__")}
    return sorted(n for n in names if not find(n))


def _can_import(name: str) -> bool:
    if name in sys.modules or name in sys.builtin_module_names:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001 - a parent package that fails to load counts as missing
        return False


def install_code(data: Path, manifest: dict, blob: bytes, find=None, keep=()) -> Path:
    """Unpack a code update into <data>/code/<build>/ and make it the one the next start uses."""
    if hashlib.sha256(blob).hexdigest() != manifest.get("sha256"):
        raise UpdateError("The download is damaged (checksum doesn't match).")
    build = int(manifest["build"])
    code = data / boot.CODE
    part = code / f"{build}.part"
    shutil.rmtree(part, ignore_errors=True)
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for name in z.namelist():
                p = PurePosixPath(name)
                if p.is_absolute() or ".." in p.parts or not p.parts or p.parts[0] != "e7ge":
                    raise UpdateError(f"Unexpected file in the update: {name}")
            z.extractall(part)
        if not (part / "e7ge" / "__init__.py").is_file():
            raise UpdateError("The update has no app code in it.")
        missing = missing_modules(part / "e7ge", find)
        if missing:
            raise UpdateError(f"This update needs a new app version (it uses {', '.join(missing)}).")
        final = code / str(build)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(part, final)
    finally:
        shutil.rmtree(part, ignore_errors=True)
    boot._write(code / boot.CURRENT, {"build": build, "commit": manifest.get("commit"), "at": time.time()})
    prune(code, {build, *keep})
    return final


def prune(code: Path, keep) -> None:
    """Remove downloaded builds other than `keep` (the one running and the newest)."""
    if not code.is_dir():
        return
    for d in code.iterdir():
        if d.is_dir() and d.name.isdigit() and int(d.name) not in keep:
            shutil.rmtree(d, ignore_errors=True)


def installed_build(data: Path) -> int | None:
    b = (boot._read(data / boot.CODE / boot.CURRENT, {}) or {}).get("build")
    return b if isinstance(b, int) and (data / boot.CODE / str(b) / "e7ge" / "__init__.py").is_file() else None


def swap_exe(exe: Path, new: Path) -> None:
    """Put `new` in place of the running `exe`. Windows refuses to overwrite or delete a running exe but lets it
    be renamed, so the old one moves aside to <name>.old.exe and is deleted on a later start."""
    old = exe.with_name(exe.stem + ".old.exe")
    try:
        old.unlink()
    except FileNotFoundError:
        pass
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)
        raise


def cleanup_exe(exe: Path) -> None:
    for name in (exe.stem + ".old.exe", exe.stem + ".new.exe"):
        try:
            (exe.with_name(name)).unlink()
        except OSError:  # not there, or the old app is still closing: next time
            pass


def relaunch(popen=subprocess.Popen) -> None:
    """Start the app again (it waits for this one to free its port)."""
    env = {**os.environ, "E7GE_RESTART": "1",
           "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # a new, independent copy, not a child of this exe's unpacked files
    args = [a for a in sys.argv[1:] if a != "--minimized"]  # started with Windows; this time the user asked for it
    cmd = [sys.executable, *args] if frozen() else [sys.executable, "-m", "e7ge", *args]
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    popen(cmd, env=env, creationflags=flags, close_fds=True)


class Updater:
    """Checks GitHub when the app starts and every 6 hours (setting `autoUpdate`, default on), downloads code
    updates by itself, and applies an update when asked (restart)."""

    def __init__(self, data: Path | None = None, enabled: bool | None = None, get=_get, download=_download,
                 find=None, exe: Path | None = None, popen=subprocess.Popen):
        self.data = data or appdata.data_dir()
        self.enabled = frozen() if enabled is None else enabled
        self._get, self._download, self._find, self._popen = get, download, find, popen
        self.exe = exe or (Path(sys.executable) if frozen() else None)
        self.quit = None  # set by the app: closes it (for a restart)
        self.busy = lambda: False  # set by the app: True while an equip run goes
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.state, self.message, self.progress = "idle", "", None
        self.offer = {"kind": None}
        self.checked_at = None

    # --- background checks ---
    def start(self) -> None:
        if not self.enabled or self._thread:
            return
        if self.exe:
            cleanup_exe(self.exe)
        self._thread = threading.Thread(target=self._run, name="updater", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if self._stop.wait(FIRST_CHECK_AFTER):
            return
        while True:
            if appdata.load_settings().get("autoUpdate", True):
                self.check()
            if self._stop.wait(CHECK_EVERY):
                return

    # --- checking and downloading ---
    def check(self) -> dict:
        if not self.enabled:
            return self.status()
        with self._lock:
            if self.state in ("checking", "downloading", "restarting"):
                return self.status()
            self.state, self.message, self.progress = "checking", "Checking GitHub for updates…", None
        try:
            name = repo()
            if not name:
                raise UpdateError("This copy of the app doesn't know where its updates are.")
            manifest = fetch_manifest(name, self._get)
            release = latest_release(name, self._get)
            offer = plan(exe_info(), code_info(), manifest, release, boot.bad_builds(self.data))
            self.offer = offer
            self.checked_at = time.time()
            if offer["kind"] == "code":
                if installed_build(self.data) != offer["build"]:
                    self._set("downloading", f"Downloading the update (build {offer['build']})…")
                    zip_name = manifest.get("zip") or f"e7ge-code-{offer['build']}.zip"
                    blob = self._get(f"https://github.com/{name}/releases/download/{RELEASE_TAG}/{zip_name}", 60)
                    running = code_info().get("build")
                    install_code(self.data, manifest, blob, self._find, keep=(running,) if running else ())
                self._set("ready", f"Update ready (build {offer['build']}). Restart the app to use it.")
            elif offer["kind"] == "exe":
                size = f" ({offer['size'] / 1e6:.0f} MB)" if offer.get("size") else ""
                self._set("available", f"Version {offer['version']} is out. Update downloads it{size} and restarts the app.")
            elif offer["kind"] == "later":
                self._set("uptodate", "Up to date. Newer code needs the next app version; it comes with that.")
            elif manifest is None and release is None:
                self._set("uptodate", "No updates published on GitHub yet.")
            else:
                self._set("uptodate", "Up to date.")
        except UpdateError as e:
            self._set("error", str(e))
        except (OSError, ValueError, KeyError) as e:  # offline, GitHub down, a bad file
            self._set("error", f"Couldn't check for updates: {e}")
        return self.status()

    def _set(self, state: str, message: str, progress=None) -> None:
        with self._lock:
            self.state, self.message, self.progress = state, message, progress

    # --- applying ---
    def apply(self) -> dict:
        """Restart into a downloaded code update, or download the new exe, swap it in and restart."""
        if not self.enabled:
            raise RuntimeError("Only the app from the GitHub release updates itself.")
        if self.busy():
            raise RuntimeError("Wait until the equipping is over, then update.")
        if self.state == "ready":
            self._restart()
        elif self.state == "available" and self.offer.get("kind") == "exe":
            self._set("downloading", f"Downloading version {self.offer['version']}…", 0)
            threading.Thread(target=self._install_exe, name="update-exe", daemon=True).start()
        else:
            raise RuntimeError("There is no update to install.")
        return self.status()

    def _install_exe(self) -> None:
        offer, exe = self.offer, self.exe
        new = exe.with_name(exe.stem + ".new.exe")
        try:
            def progress(done, total):
                self._set("downloading", f"Downloading version {offer['version']}…",
                          round(done / total, 3) if total else None)
            self._download(offer["url"], new, progress)
            if offer.get("size") and new.stat().st_size != offer["size"]:
                raise UpdateError("The download is incomplete. Try again.")
            swap_exe(exe, new)
        except PermissionError:
            self._set("error", f"Windows didn't let the app replace {exe}. Download version {offer['version']} "
                               "from GitHub and put it there yourself.")
            return
        except (OSError, UpdateError) as e:
            cleanup_exe(exe)
            self._set("error", f"The update failed: {e}")
            return
        self._restart()

    def _restart(self) -> None:
        if self.quit is None:
            self._set("ready", "Close the app and start it again to use the update.")
            return
        self._set("restarting", "Restarting…")
        relaunch(self._popen)
        self.quit()

    def status(self) -> dict:
        code, exe = code_info(), exe_info()
        with self._lock:
            st = {"enabled": self.enabled, "state": self.state, "message": self.message, "progress": self.progress,
                  "auto": appdata.load_settings().get("autoUpdate", True), "checkedAt": self.checked_at,
                  "version": exe.get("version") or __version__, "build": code.get("build"),
                  "commit": (code.get("commit") or "")[:7] or None, "runtime": RUNTIME, "repo": repo(),
                  "offer": {k: v for k, v in self.offer.items() if k != "url"}}
        if not self.enabled:
            st["message"] = "Running from source: update with git pull."
        return st
