import gzip
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

import pytest

from e7ge import appdata, gamedata, pictures

PNG, JPG, WEBP = b"\x89PNG fake", b"\xff\xd8\xff fake", b"RIFF\0\0\0\0WEBP fake"
UNITS = [{"id": "c1155_1", "name": "Aki", "pose_webp": "assets/c1155_1/pose.webp",
          "spine": [{"json": "assets/c1155_1/c1155_1.json"}]},
         {"id": "npc1382", "name": "ruele of light", "pose_webp": "assets/npc1382/pose.webp"},
         {"id": "c1047", "name": "Kise", "pose_webp": "../../evil.webp", "spine": [{"json": "../evil.json"}]}, "not a hero"]
ARTIFACTS = [{"id": "art0001", "name": "Rosa Hargana's Cup", "art_lobby": "assets/_artifacts/art0001_l.jpg",
              "art_full": "assets/_artifacts/art0001_fu.png"}]


@pytest.fixture
def site(monkeypatch):
    """E7 Codex, faked: `site.answers[url]` is what it sends (an exception is raised), `site.asked` what was asked."""
    class Site:
        answers = {pictures.CODEX + "data/units.json": json.dumps(UNITS).encode(),
                   pictures.CODEX + "data/artifacts.json": json.dumps(ARTIFACTS).encode()}
        asked = []
    it = Site()
    it.answers, it.asked = dict(Site.answers), []

    def download(url, timeout=20, limit=120):
        it.asked.append(url)
        answer = it.answers.get(url, urllib.error.HTTPError(url, 404, "no", None, None))
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(gamedata, "_download", download)
    monkeypatch.setattr(pictures, "_lists", {})
    monkeypatch.setattr(pictures, "_down", {})
    return it


def test_addresses_come_only_from_the_lists(site):
    assert pictures.url_of("art", "c1155") == pictures.CODEX + "assets/c1155_1/pose.webp"
    assert pictures.url_of("art", "c2002") == pictures.CODEX + "assets/npc1382/pose.webp"  # another code: by its name
    assert pictures.url_of("artifact", "Rosa Hargana’s cup") == pictures.CODEX + "assets/_artifacts/art0001_l.jpg"
    assert pictures.url_of("card", "Rosa Hargana's Cup") == pictures.CODEX + "assets/_artifacts/art0001_fu.png"
    assert pictures.url_of("rig", "c1155") == pictures.CODEX + "assets/c1155_1/c1155_1.json"
    assert pictures.url_of("skin", "c1155") == pictures.CODEX + "assets/c1155_1/c1155_1.png"
    assert pictures.url_of("banner", "c1155") == gamedata.RAW_BASE + "data/cachedimages/c1155_l.png"
    for kind, key in (("art", "c1047"), ("rig", "c1047"), ("rig", "c2002"), ("banner", "c9999"), ("art", "c9999"), ("art", "../x"), ("artifact", ""), ("artifact", "'"),
                      ("scene", "../shop"), ("item", ""), ("set", "speed")):
        assert pictures.url_of(kind, key) is None


def test_pictures_are_downloaded_once_and_keep_their_own_type(site):
    url = pictures.FIXED["scene"]["hero"]
    site.answers |= {url: PNG, pictures.CODEX + "assets/_artifacts/art0001_l.jpg": JPG, pictures.CODEX + "assets/c1155_1/pose.webp": WEBP}
    assert pictures.get("scene", "hero") == (PNG, "image/png") == pictures.get("scene", "hero")
    assert site.asked == [url]
    assert pictures.get("art", "c1155") == (WEBP, "image/webp") == pictures.get("art", "c1155")
    site.answers[pictures.FIXED["item"]["gold"]] = b"<html>moved</html>"
    assert pictures.get("item", "gold") is None
    broken = appdata.data_dir() / "cache" / "icons" / "scene" / "scene-chiefsoffice.png"
    assert broken.is_file()
    broken.write_bytes(b"")
    assert pictures.get("scene", "hero") == (PNG, "image/png")  # a broken file is downloaded again


def test_the_list_is_asked_for_once_and_an_old_copy_beats_none(site, monkeypatch):
    units = pictures.CODEX + "data/units.json"
    assert all(pictures.url_of("art", "c1155") for _ in range(3)) and site.asked == [units]
    for bad in (b"[]", b"{}", b"<html>", b"[" * 100_000):  # a week later the site sends rubbish
        site.answers[units] = bad
        pictures._lists.clear()
        monkeypatch.setattr(gamedata, "HERODATA_MAX_AGE", 0)
        assert pictures.url_of("art", "c1155")
    with pictures._lock:  # another picture is downloading the list
        monkeypatch.setattr(pictures, "LIST_WAIT", 0.01)
        assert pictures.url_of("art", "c1155") is None
    assert pictures.url_of("art", "c1155")


@pytest.mark.parametrize("answer", ["cut", "cut chunk", "no http", "slow", "big"])
def test_a_download_that_goes_wrong_is_an_ordinary_error(answer, monkeypatch):
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        c, _ = server.accept()
        with c:
            c.recv(4096)
            if answer == "no http":
                return c.sendall(b"hello\r\n\r\n")
            head = b"Transfer-Encoding: chunked\r\n\r\nff\r\n" if answer == "cut chunk" else b"Content-Length: 900\r\n\r\n"
            c.sendall(b"HTTP/1.1 200 OK\r\n" + head + b"x" * 100)
            for _ in range(20 if answer == "slow" else 0):
                time.sleep(0.05)
                try:
                    c.sendall(b"x")
                except OSError:
                    return
    threading.Thread(target=serve, daemon=True).start()
    if answer == "big":
        monkeypatch.setattr(gamedata, "MAX_BYTES", 50)
    monkeypatch.setattr(urllib.request, "urlopen", urllib.request.build_opener(urllib.request.ProxyHandler({})).open)
    start = time.monotonic()
    with server, pytest.raises(urllib.error.URLError):
        gamedata._download(f"http://127.0.0.1:{server.getsockname()[1]}/", timeout=2, limit=0.2)
    assert time.monotonic() - start < 0.8


def test_the_page_can_ask_for_an_artifact_by_name(site, save_file):
    from e7ge.server import make_server
    site.answers[pictures.CODEX + "assets/_artifacts/art0001_l.jpg"] = JPG
    srv = make_server(save_file, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}/icons/"
        with urllib.request.urlopen(base + "artifact/" + quote("Rosa Hargana's Cup", safe="") + ".png") as r:
            assert r.read() == JPG and r.headers["Content-Type"] == "image/jpeg"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "artifact/" + quote("../../settings", safe="") + ".png")
        assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_site_that_does_not_answer_is_left_alone_for_a_while(site, monkeypatch):
    scene, gold = pictures.FIXED["scene"]["hero"], pictures.FIXED["item"]["gold"]
    assert pictures.get("emote", "done") is None  # not there: the site itself is fine
    site.answers |= {scene: urllib.error.URLError("no route"), gold: PNG}
    assert pictures.get("scene", "hero") is None and site.asked[-1] == scene
    n = len(site.asked)
    assert pictures.get("scene", "hero") is None and pictures.get("art", "c1155") is None and len(site.asked) == n
    assert pictures.get("item", "gold")  # another site
    site.answers[scene] = PNG
    monkeypatch.setattr(pictures, "RETRY", 0)
    assert pictures.get("scene", "hero") == (PNG, "image/png")


ATLAS = b"""
c1155_1.png
size: 64,32
format: RGBA8888
filter: Linear,Linear
body
  rotate: true
  xy: 2, 4
  size: 10, 20
  orig: 12, 22
  offset: 1, 1
  index: -1
"""


def rig(**idle):
    square = {"type": "mesh", "uvs": [0, 0, 1, 0, 1, 1], "triangles": [0, 1, 2], "vertices": [0, 0, 10, 0, 10, 10]}
    weighted = {**square, "vertices": [1, 0, 5, 5, 1, 1, 0, 6, 6, 1, 1, 0, 7, 7, 1]}
    return {"skeleton": {"spine": "3.8"}, "bones": [{"name": "root"}], "slots": [{"name": "s", "bone": "root", "attachment": "body"}],
            "skins": [{"name": "default", "attachments": {"s": {"body": square, "arm": weighted}}},
                      {"name": "angry", "attachments": {"s": {"face": square}}},
                      {"name": "normal", "attachments": {"s": {"face": weighted}}}],
            "animations": {"attack": {}, "idle": idle}}


def test_a_rig_is_cut_down_to_what_the_page_plays(site):
    url = pictures.CODEX + "assets/c1155_1/c1155_1"
    site.answers |= {url + ".json": json.dumps(rig(deform={"default": {"s": {"body": [{"vertices": [1, 2]}]}}})).encode(), url + ".atlas": ATLAS}
    data, kind = pictures.get("rig", "c1155")
    got = json.loads(data)
    assert kind == "application/json" and got["size"] == [64, 32]
    assert got["regions"] == {"body": [2, 4, 10, 20, 12, 22, 1, 1, True]}
    assert set(got["shapes"]["s"]) == {"body", "arm", "face"} and len(got["shapes"]["s"]["face"]["vertices"]) == 15  # the normal face
    assert got["idle"]["deform"]["s"]["body"] == [{"vertices": [1, 2]}]
    n = len(site.asked)
    assert pictures.get("rig", "c1155") == (data, kind) and len(site.asked) == n
    kept = appdata.data_dir() / "cache" / "icons" / "rig" / "rig-c1155"
    assert gzip.decompress(kept.read_bytes()) == data
    kept.write_bytes(kept.read_bytes()[:40])
    assert pictures.get("rig", "c1155") == (data, kind)  # a broken file is downloaded again


def test_a_hero_of_several_layers(site, monkeypatch):
    units = [{**UNITS[0], "layers": ["c1155_2", "../evil"]}, {**UNITS[0], "id": "npc1", "layers": ["a", "b", "c"]}]
    site.answers[pictures.CODEX + "data/units.json"] = json.dumps(units).encode()
    over = pictures.CODEX + "assets/c1155_2/c1155_2"
    assert pictures.url_of("rig", "c1155.1") == over + ".json" and pictures.url_of("skin", "c1155.1") == over + ".png"
    for key in ("c1155.2", "c1155.3", "c1155.x", "c1155.1.1", "c9999.1"):
        assert pictures.url_of("skin", key) is None
    for url in (pictures.CODEX + "assets/c1155_1/c1155_1", over):
        assert pictures.get("rig", "c1155") is None  # not without all of them
        site.answers |= {url + ".json": json.dumps(rig()).encode(), url + ".atlas": ATLAS}
    with monkeypatch.context() as m:  # the list is there once, then busy: never a rig with layers missing
        lists = iter([units])
        m.setattr(pictures, "_codex", lambda name: next(lists, []))
        data, kind = pictures.get("rig", "c1155")
    got = json.loads(data)
    assert kind == "application/json" and [r["size"] for r in (got, *got["layers"])] == [[64, 32]] * 2
    n = len(site.asked)
    assert pictures.get("rig", "c1155") == (data, kind) and len(site.asked) == n


def test_an_old_rigs_whole_places_become_changes():
    keys = {"body": [{"time": 0}, {"time": 1, "offset": 2, "vertices": [12, 1]}], "arm": [{"vertices": [3]}]}
    got = json.loads(pictures._rig(json.dumps(rig(ffd={"default": {"s": keys}})).encode(), ATLAS))["idle"]["deform"]["s"]
    assert [k.get("vertices") for k in got["body"]] == [[], [2, 1]]
    assert got["arm"] == [{"vertices": [3]}]  # weighted: already a change


@pytest.mark.parametrize("data, atlas", [
    (b"<html>", ATLAS), (b"[]", ATLAS), (b"{}", ATLAS), (b"[" * 100_000, ATLAS), (b'{"animations": {}}', ATLAS),
    (json.dumps(rig()).encode(), b""), (json.dumps(rig()).encode(), b"size: 1,1"), (json.dumps(rig()).encode(), b"a.png\nsize: x,y"),
    (json.dumps(rig()).encode(), b"\xff\xfe"), (json.dumps(rig(ffd={"default": {"s": {"gone": [{}]}}})).encode(), ATLAS)])
def test_a_broken_rig_is_no_rig(site, data, atlas):
    url = pictures.CODEX + "assets/c1155_1/c1155_1"
    site.answers |= {url + ".json": data, url + ".atlas": atlas}
    assert pictures.get("rig", "c1155") is None
