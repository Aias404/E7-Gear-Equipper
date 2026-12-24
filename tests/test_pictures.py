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
UNITS = [{"id": "c1155_1", "name": "Aki", "pose_webp": "assets/c1155_1/pose.webp"},
         {"id": "npc1382", "name": "ruele of light", "pose_webp": "assets/npc1382/pose.webp"},
         {"id": "c1047", "name": "Kise", "pose_webp": "../../evil.webp"}, "not a hero"]
ARTIFACTS = [{"id": "art0001", "name": "Rosa Hargana's Cup", "art_lobby": "assets/_artifacts/art0001_l.jpg"}]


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
    for kind, key in (("art", "c1047"), ("art", "c9999"), ("art", "../x"), ("artifact", ""), ("artifact", "'"),
                      ("scene", "../shop"), ("item", ""), ("set", "speed")):
        assert pictures.url_of(kind, key) is None


def test_pictures_are_downloaded_once_and_keep_their_own_type(site):
    url = pictures.FIXED["scene"]["shop"]
    site.answers |= {url: PNG, pictures.CODEX + "assets/_artifacts/art0001_l.jpg": JPG, pictures.CODEX + "assets/c1155_1/pose.webp": WEBP}
    assert pictures.get("scene", "shop") == (PNG, "image/png", True) == pictures.get("scene", "shop")
    assert site.asked == [url]
    assert pictures.get("art", "c1155") == (WEBP, "image/webp", False)  # no portrait to find the face with: the whole picture
    n = len(site.asked)
    assert pictures.get("art", "c1155") and len(site.asked) > n  # and not kept
    site.answers[pictures.FIXED["item"]["gold"]] = b"<html>moved</html>"
    assert pictures.get("item", "gold") is None
    broken = appdata.data_dir() / "cache" / "icons" / "scene" / "scene-backstreet_bg.png"
    assert broken.is_file()
    broken.write_bytes(b"")
    assert pictures.get("scene", "shop") == (PNG, "image/png", True)  # a broken file is downloaded again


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
    shop, gold = pictures.FIXED["scene"]["shop"], pictures.FIXED["item"]["gold"]
    assert pictures.get("scene", "sync") is None  # not there: the site itself is fine
    site.answers |= {shop: urllib.error.URLError("no route"), gold: PNG}
    assert pictures.get("scene", "shop") is None and site.asked[-1] == shop
    n = len(site.asked)
    assert pictures.get("scene", "shop") is None and pictures.get("art", "c1155") is None and len(site.asked) == n
    assert pictures.get("item", "gold")  # another site
    site.answers[shop] = PNG
    monkeypatch.setattr(pictures, "RETRY", 0)
    assert pictures.get("scene", "shop") == (PNG, "image/png", True)


def test_hero_art_is_cut_around_the_face():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(1)
    art = np.full((1600, 900, 4), 255, np.uint8)
    art[..., :3] = cv2.resize(rng.integers(0, 255, (100, 56, 3), np.uint8), (900, 1600), interpolation=cv2.INTER_CUBIC)
    x, y, size = 600, 500, 240  # the face: tilted and mirrored in the portrait, like the game's
    turn = cv2.getRotationMatrix2D((x, y), 12, 112 / size) + np.float32([[0, 0, 56 - x], [0, 0, 56 - y]])
    portrait = cv2.warpAffine(art, turn, (112, 112), flags=cv2.INTER_AREA)[:, ::-1]
    data = [cv2.imencode(".png", i)[1].tobytes() for i in (art, portrait)]
    cut = cv2.imdecode(np.frombuffer(pictures._framed(*data), np.uint8), cv2.IMREAD_UNCHANGED)
    w, h = pictures.CUT[0] * size, pictures.CUT[1] * size
    scale = cut.shape[1] / w
    assert cut.shape[1] == 920 and abs(cut.shape[0] - h * scale) < 8
    spot = art[y - 60:y + 60, x - 60:x + 60, :3]
    want = cv2.resize(spot, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, _, _, at = cv2.minMaxLoc(cv2.matchTemplate(cut[..., :3].copy(), want, cv2.TM_CCOEFF_NORMED))
    assert abs(at[0] + want.shape[1] / 2 - 460) < 8 and abs(at[1] + want.shape[0] / 2 - pictures.CUT[2] * size * scale) < 8
    assert cut[cut.shape[0] // 2, -5, 3] == 0  # past the picture's edge: see-through
    noise = np.full((112, 112, 4), 255, np.uint8)
    noise[..., :3] = rng.integers(0, 255, (112, 112, 3), np.uint8)
    assert pictures._framed(data[0], cv2.imencode(".png", noise)[1].tobytes()) is None  # another drawing
    assert pictures._framed(b"broken", data[1]) is None
    strip = cv2.imencode(".png", np.full((3, 300, 4), 255, np.uint8))[1].tobytes()
    assert pictures._framed(strip, data[1]) is None and pictures._framed(data[0], strip) is None  # would take gigabytes
