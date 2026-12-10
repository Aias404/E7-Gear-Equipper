"""Installing a chibi pack the easy way: a folder, a .zip, files dropped on the page or a path, with the pack
anywhere inside what was picked; and a whole art folder copied into the packs folder."""

import base64
import json
import shutil
import threading
import urllib.error
import urllib.request
import zipfile

import pytest

from e7ge import appdata
from e7ge.chibi import helper, pack
from e7ge.chibi.pack import PackError
from e7ge.server import make_server

from test_chibi_engine import _copy_placeholder, _edit


def _art_folder(tmp_path, name="Peira", where="anim"):
    """An artist's work folder: the pack in pack-test/, an older copy in _tests/, loose drafts elsewhere."""
    art = tmp_path / where
    (art / "idle" / "raw").mkdir(parents=True)
    (art / "idle" / "raw" / "0001.png").write_bytes(b"not a frame")
    (art / "notes.txt").write_text("hello")
    pk = _copy_placeholder(art, "pack-test")
    _edit(pk, lambda i: i.update(name=name, author="me"))
    (pk / "preview.gif").write_bytes(b"GIF89a")
    (pk / "Thumbs.db").write_bytes(b"x")
    old = _copy_placeholder(art / "_tests", "pack-before-hair")
    _edit(old, lambda i: i.update(name="Old"))
    return art


def test_finding_the_pack_takes_the_nearest_pack_json_and_skips_leftovers():
    paths = [("a", "pack.json"), ("_old", "pack.json"), ("a", "b", "pack.json"), ("x.png",)]
    assert pack.find_pack(paths) == ("a",)
    assert pack.find_pack([("Pack.JSON",), ("a", "pack.json")]) == ()
    with pytest.raises(PackError, match="no pack.json"):
        pack.find_pack([("idle.png",), ("_tests", "pack.json"), (".git", "pack.json")])
    with pytest.raises(PackError, match="found 2 packs \\(a, b\\)"):
        pack.find_pack([("a", "pack.json"), ("b", "pack.json")])
    with pytest.raises(PackError, match="no pack.json"):
        pack.find_pack([("1", "2", "3", "4", "5", "pack.json")])  # deeper than MAX_DEPTH


def test_installing_from_a_whole_art_folder_copies_only_the_pack(tmp_path):
    packs = tmp_path / "packs"
    got = pack.install(_art_folder(tmp_path), packs)
    assert got.id == "peira" and got.name == "Peira" and got.folder == packs / "peira"
    assert sorted(f.name for f in got.folder.iterdir()) == sorted(f.name for f in pack.PLACEHOLDER.iterdir())
    assert pack.load("peira", packs)[1] is None
    assert [p["id"] for p in pack.available(packs)] == ["placeholder", "peira"]


def test_installing_from_a_zip_with_the_pack_deep_inside(tmp_path):
    art = _art_folder(tmp_path)
    path = tmp_path / "art.zip"
    with zipfile.ZipFile(path, "w") as z:
        for f in art.rglob("*"):
            if f.is_file():
                z.write(f, "Peira art/" + f.relative_to(art).as_posix())
    assert pack.install(path, tmp_path / "packs").id == "peira"


def test_installing_files_sent_by_the_page(tmp_path):
    folder = _copy_placeholder(tmp_path)
    _edit(folder, lambda i: i.pop("name"))
    files = {f"my pack/{f.name.upper() if f.suffix == '.png' else f.name}": f.read_bytes() for f in folder.iterdir()}
    got = pack.install_files(files, tmp_path / "packs", hint="ignored")
    assert got.id == "my-pack"  # no name in pack.json: the folder's name
    assert (got.folder / "idle.png").is_file()  # IDLE.PNG from Windows is what pack.json calls idle.png


def test_an_install_says_what_is_wrong(tmp_path):
    packs = tmp_path / "packs"
    folder = _copy_placeholder(tmp_path)
    (folder / "walk.png").unlink()
    with pytest.raises(PackError, match="walk.png is missing"):
        pack.install(folder, packs)
    with pytest.raises(PackError, match="nothing to install"):
        pack.install_files({}, packs)
    (tmp_path / "empty").mkdir()
    with pytest.raises(PackError, match="the folder or .zip is empty"):
        pack.install(tmp_path / "empty", packs)
    (tmp_path / "empty" / "idle.png").write_bytes(b"x")
    with pytest.raises(PackError, match="no pack.json found"):
        pack.install(tmp_path / "empty", packs)
    assert not any(packs.iterdir())


def test_a_folder_copied_into_the_packs_folder_works_as_it_is(tmp_path):
    packs = tmp_path / "packs"
    packs.mkdir()
    shutil.copytree(_art_folder(tmp_path / "src"), packs / "Peira anim")
    listed = pack.available(packs)[1]
    assert listed == {"id": "Peira anim", "name": "Peira", "author": "me", "builtin": False, "error": None,
                      "inside": "pack-test"}
    chosen, problem = pack.load("Peira anim", packs)
    assert problem is None and chosen.name == "Peira" and chosen.folder == packs / "Peira anim" / "pack-test"
    (packs / "drafts").mkdir()
    assert "no pack.json" in pack.available(packs)[1]["error"]
    assert pack.remove("Peira anim", packs) and not (packs / "Peira anim").exists()


@pytest.mark.parametrize("ident, ok", [("peira", True), ("Peira anim (2)", True), ("../x", False), ("a/b", False),
                                       ("nul", False), ("x.", False), ("placeholder", False), ("", False)])
def test_pack_ids_are_safe_folder_names(ident, ok):
    assert pack.is_ident(ident) is ok


# --- through the app ---

@pytest.fixture
def server(save_file):
    srv = make_server(save_file, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _post(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_the_app_installs_from_a_path_and_uses_the_new_pack(server, tmp_path):
    got = _post(server, "/api/chibi/install", {"path": f'"{_art_folder(tmp_path)}"'})  # "Copy as path" quotes
    assert got["installed"]["name"] == "Peira" and got["chibi"]["pack"] == "peira"
    assert helper.settings_of(appdata.load_settings())["pack"] == "peira"
    ov = json.loads(urllib.request.urlopen(server + "/api/overview").read())
    assert [p["id"] for p in ov["chibiPacks"]] == ["placeholder", "peira"] and ov["chibiPacksDir"]
    # removing the pack in use goes back to the placeholder
    got = _post(server, "/api/chibi/remove", {"id": "peira"})
    assert got["chibi"]["pack"] == "" and [p["id"] for p in got["packs"]] == ["placeholder"]
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(server, "/api/chibi/remove", {"id": "peira"})
    assert e.value.code == 404


def test_the_app_installs_dropped_files_and_a_zip(server, tmp_path):
    folder = _copy_placeholder(tmp_path)
    _edit(folder, lambda i: i.update(name="Dropped"))
    files = [{"path": f"pack-test/{f.name}", "data": base64.b64encode(f.read_bytes()).decode()} for f in folder.iterdir()]
    assert _post(server, "/api/chibi/install", {"name": "anim", "files": files})["installed"]["id"] == "dropped"
    zipped = tmp_path / "z.zip"
    with zipfile.ZipFile(zipped, "w") as z:
        for f in folder.iterdir():
            z.write(f, f.name)
    one = [{"path": "Zipped pack.zip", "data": base64.b64encode(zipped.read_bytes()).decode()}]
    assert _post(server, "/api/chibi/install", {"files": one})["chibi"]["pack"] == "dropped"


@pytest.mark.parametrize("body, why", [
    ({"path": "/no/such/folder"}, "nothing at"),
    ({"files": []}, "pick a pack folder"),
    ({"files": [{"path": "pack.json", "data": "%%%"}]}, "didn't arrive whole"),
    ({"files": [{"path": "notes.txt", "data": ""}]}, "no pack.json"),
])
def test_the_app_explains_a_failed_install(server, body, why):
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(server, "/api/chibi/install", body)
    assert e.value.code == 422 and why in json.loads(e.value.read())["error"]
    assert helper.settings_of(appdata.load_settings())["pack"] == ""
