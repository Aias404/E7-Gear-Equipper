"""The in-app updater: small (code) updates from the code-latest release, big ones (new exe) from releases."""

import hashlib
import io
import json
import sys
import time
import urllib.error
import zipfile
from pathlib import Path

import pytest

from e7ge import boot, update

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import code_pack  # noqa: E402

EXE = {"build": 100, "version": "1.0.0", "runtime": 1, "repo": "me/app"}


def make_package(folder: Path, build: int, runtime: int = 1, extra: str = "") -> Path:
    pkg = folder / "e7ge"
    (pkg / "web").mkdir(parents=True)
    (pkg / "__init__.py").write_text(f'__version__ = "1.0.0"\nRUNTIME = {runtime}\n')
    (pkg / "app.py").write_text("import json\nfrom e7ge import __version__\n" + extra)
    (pkg / "web" / "index.html").write_text("<!DOCTYPE html>")
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "app.cpython-315.pyc").write_bytes(b"x")
    (pkg / "_build.json").write_text(json.dumps({"build": build, "commit": "abc1234def", "version": "1.0.0",
                                                 "runtime": runtime, "repo": "me/app"}))
    return pkg


def packed(tmp_path, build=105, runtime=1, extra=""):
    pkg = make_package(tmp_path / f"src{build}", build, runtime, extra)
    manifest = code_pack.pack(tmp_path / f"out{build}", pkg, notes="Fix the ring slot")
    return manifest, (tmp_path / f"out{build}" / manifest["zip"]).read_bytes()


def data_dir(tmp_path) -> Path:
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    return d


# --- what to offer ---
def test_plan_offers_a_newer_exe_first():
    release = {"version": "v1.1.0", "url": "https://x/E7GearEquipper.exe", "size": 10}
    manifest = {"build": 120, "runtime": 1}
    assert update.plan(EXE, EXE, manifest, release)["kind"] == "exe"
    assert update.plan(EXE, EXE, manifest, {**release, "version": "v1.0.0"})["kind"] == "code"
    assert update.plan(EXE, EXE, manifest, {**release, "url": None})["kind"] == "code"


def test_plan_code_needs_a_newer_build_and_a_runtime_the_exe_has():
    assert update.plan(EXE, EXE, {"build": 100}, None)["kind"] is None
    assert update.plan(EXE, {**EXE, "build": 120}, {"build": 110}, None)["kind"] is None  # already running newer
    assert update.plan(EXE, EXE, {"build": 101, "runtime": 2}, None)["kind"] == "later"
    assert update.plan(EXE, EXE, {"build": 101}, None, bad={101})["kind"] is None
    offer = update.plan(EXE, EXE, {"build": 101, "notes": "x", "commit": "c"}, None)
    assert offer == {"kind": "code", "build": 101, "commit": "c", "notes": "x", "version": None}


def test_version_tuple():
    assert update.version_tuple("v1.10.0") > update.version_tuple("1.9.9")
    assert update.version_tuple(None) == (0,)


# --- packing and installing code ---
def test_pack_leaves_out_compiled_files(tmp_path):
    manifest, blob = packed(tmp_path)
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert "e7ge/__init__.py" in names and "e7ge/web/index.html" in names and "e7ge/_build.json" in names
    assert not any("__pycache__" in n for n in names)
    assert manifest["build"] == 105 and manifest["sha256"] == hashlib.sha256(blob).hexdigest()
    assert manifest["notes"] == "Fix the ring slot"


def test_install_code_then_boot_picks_it(tmp_path):
    data = data_dir(tmp_path)
    manifest, blob = packed(tmp_path)
    folder = update.install_code(data, manifest, blob, find=lambda n: True)
    assert (folder / "e7ge" / "app.py").is_file()
    assert update.installed_build(data) == 105
    assert boot.choose(data, 100) == (105, folder)
    assert boot.choose(data, 105) == (None, None)  # the exe has this code already (or newer)


def test_a_start_that_never_got_going_marks_the_build_bad(tmp_path):
    data = data_dir(tmp_path)
    manifest, blob = packed(tmp_path)
    update.install_code(data, manifest, blob, find=lambda n: True)
    boot._write(data / "code" / "starting.json", {"build": 105})  # crashed before boot.started()
    assert boot.choose(data, 100) == (None, None)
    assert boot.bad_builds(data) == {105}
    assert update.plan(EXE, EXE, manifest, None, boot.bad_builds(data))["kind"] is None
    boot.started(data)  # nothing to remove: no error


def test_install_code_refuses_a_damaged_or_odd_zip(tmp_path):
    data = data_dir(tmp_path)
    manifest, blob = packed(tmp_path)
    with pytest.raises(update.UpdateError, match="damaged"):
        update.install_code(data, {**manifest, "sha256": "0"}, blob, find=lambda n: True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("e7ge/__init__.py", "")
        z.writestr("../evil.py", "")
    bad = buf.getvalue()
    with pytest.raises(update.UpdateError, match="Unexpected"):
        update.install_code(data, {**manifest, "sha256": hashlib.sha256(bad).hexdigest()}, bad, find=lambda n: True)
    assert update.installed_build(data) is None
    assert not (data / "code" / "105").exists() and not (data / "code" / "105.part").exists()


def test_install_code_waits_when_the_exe_lacks_a_module(tmp_path):
    data = data_dir(tmp_path)
    manifest, blob = packed(tmp_path, extra="import brandnewpkg.sub\n")
    with pytest.raises(update.UpdateError, match="brandnewpkg.sub"):
        update.install_code(data, manifest, blob, find=lambda n: not n.startswith("brandnewpkg"))
    assert update.installed_build(data) is None


def test_missing_modules_skips_optional_imports(tmp_path):
    pkg = tmp_path / "e7ge"
    pkg.mkdir()
    (pkg / "a.py").write_text("import os\ntry:\n    import nothere\nexcept ImportError:\n    nothere = None\n"
                              "def f():\n    from gone.mod import x\n    from . import b\n    from e7ge import c\n")
    assert update.missing_modules(pkg) == ["gone.mod"]


def test_install_keeps_only_the_running_and_newest_builds(tmp_path):
    data = data_dir(tmp_path)
    for build in (101, 102, 103):
        m, blob = packed(tmp_path, build)
        update.install_code(data, m, blob, find=lambda n: True, keep=(101,))
    assert sorted(d.name for d in (data / "code").iterdir() if d.is_dir()) == ["101", "103"]


# --- the exe ---
def test_swap_exe_moves_the_old_one_aside(tmp_path):
    exe = tmp_path / "E7GearEquipper.exe"
    exe.write_bytes(b"old")
    new = tmp_path / "E7GearEquipper.new.exe"
    new.write_bytes(b"new")
    update.swap_exe(exe, new)
    assert exe.read_bytes() == b"new" and (tmp_path / "E7GearEquipper.old.exe").read_bytes() == b"old"
    update.cleanup_exe(exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["E7GearEquipper.exe"]


# --- the Updater ---
class FakeGitHub:
    def __init__(self, manifest=None, blob=None, release=None):
        self.manifest, self.blob, self.release, self.urls = manifest, blob, release, []

    def get(self, url, timeout=20):
        self.urls.append(url)
        if url.endswith("/update.json"):
            if self.manifest is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            return json.dumps(self.manifest).encode()
        if url.endswith(".zip"):
            return self.blob
        if url.endswith("/releases/latest"):
            if self.release is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            return json.dumps(self.release).encode()
        raise AssertionError(url)


@pytest.fixture
def running(monkeypatch):
    monkeypatch.setattr(update, "exe_info", lambda: dict(EXE))
    monkeypatch.setattr(update, "code_info", lambda: dict(EXE))
    monkeypatch.setattr(update, "repo", lambda: "me/app")


def test_updater_downloads_code_and_restarts_into_it(tmp_path, running):
    data = data_dir(tmp_path)
    manifest, blob = packed(tmp_path)
    gh = FakeGitHub(manifest, blob)
    started, quit = [], []
    u = update.Updater(data, enabled=True, get=gh.get, find=lambda n: True, popen=lambda *a, **k: started.append(a))
    u.quit = lambda: quit.append(1)
    st = u.check()
    assert st["state"] == "ready" and st["offer"]["build"] == 105 and "Restart" in st["message"]
    assert gh.urls[0] == "https://github.com/me/app/releases/download/code-latest/update.json"
    assert update.installed_build(data) == 105
    u.check()  # already downloaded: not again
    assert sum(url.endswith(".zip") for url in gh.urls) == 1
    u.busy = lambda: True
    with pytest.raises(RuntimeError, match="equipping"):
        u.apply()
    u.busy = lambda: False
    assert u.apply()["state"] == "restarting"
    assert started and quit == [1]


def test_updater_installs_a_new_exe(tmp_path, running):
    exe = tmp_path / "app" / "E7GearEquipper.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"old exe")
    release = {"tag_name": "v1.1.0", "html_url": "https://x", "body": "New things",
               "assets": [{"name": "E7GearEquipper.exe", "browser_download_url": "https://x/E7GearEquipper.exe", "size": 7}]}
    gh = FakeGitHub(None, None, release)

    def download(url, path, progress=None):
        path.write_bytes(b"new exe")
        progress(7, 7)

    quit = []
    u = update.Updater(data_dir(tmp_path), enabled=True, get=gh.get, download=download, exe=exe,
                       popen=lambda *a, **k: None)
    u.quit = lambda: quit.append(1)
    st = u.check()
    assert st["state"] == "available" and st["offer"]["version"] == "v1.1.0" and "url" not in st["offer"]
    u.apply()
    for _ in range(100):
        if quit:
            break
        time.sleep(0.02)
    assert quit == [1] and exe.read_bytes() == b"new exe"


def test_updater_reports_problems(tmp_path, running):
    def offline(url, timeout=20):
        raise OSError("no network")
    u = update.Updater(data_dir(tmp_path), enabled=True, get=offline)
    assert u.check()["state"] == "error"
    u = update.Updater(data_dir(tmp_path), enabled=True, get=FakeGitHub().get)
    assert "No updates" in u.check()["message"]
    with pytest.raises(RuntimeError):
        u.apply()


def test_from_source_the_updater_stays_off(tmp_path):
    u = update.Updater(data_dir(tmp_path), enabled=False)
    assert u.check()["enabled"] is False
    assert "git pull" in u.status()["message"]


def test_server_update_api(tmp_path):
    import threading
    import urllib.request

    from e7ge.server import make_server

    u = update.Updater(data_dir(tmp_path), enabled=False)
    server = make_server(None, port=0, updater=u)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert json.loads(urllib.request.urlopen(base + "/api/update/status").read())["enabled"] is False
        ov = json.loads(urllib.request.urlopen(base + "/api/overview").read())
        assert ov["update"]["enabled"] is False
        req = urllib.request.Request(base + "/api/update/auto", data=b'{"on": false}', method="POST",
                                     headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req).read())["auto"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_boot_start_runs_the_downloaded_code(tmp_path):
    """In a fresh Python: the package from the exe is dropped and loaded again from the downloaded folder."""
    import subprocess

    data = data_dir(tmp_path)
    # Newer than the source tree's own build: CI stamps src/e7ge/_build.json with the commit count, so a fixed
    # number stops being "newer" once main has that many commits (it broke at 105).
    build = (boot.bundled_info().get("build") or 0) + 1
    manifest, blob = packed(tmp_path, build=build)
    folder = update.install_code(data, manifest, blob, find=lambda n: True)
    script = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from e7ge import boot; "
              "used = boot.start(Path(sys.argv[2])); import e7ge.app, e7ge; print(used['build'], e7ge.__file__)")
    out = subprocess.run([sys.executable, "-c", script, str(ROOT / "src"), str(data)], capture_output=True,
                         text=True)
    assert out.returncode == 0, out.stderr
    out = out.stdout.split()
    assert out[0] == str(build) and Path(out[1]).parent == folder / "e7ge"
    assert (data / "code" / "starting.json").is_file()  # until the app calls boot.started()


def test_a_second_start_keeps_the_update(monkeypatch):
    """The app is already open: this start only brings it forward, and the code it ran is fine."""
    import argparse

    from e7ge import appdata, cli, desktop

    data = appdata.data_dir()
    boot._write(data / "code" / "starting.json", {"build": 105})
    monkeypatch.setattr(cli, "_start_server", lambda *a: (_ for _ in ()).throw(OSError("port taken")))
    monkeypatch.setattr(desktop, "bring_forward", lambda: True)
    assert cli.cmd_serve(argparse.Namespace(save=None, port=0)) == 0
    assert not (data / "code" / "starting.json").exists()
