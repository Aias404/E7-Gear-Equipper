import json
import threading
import urllib.error
import urllib.request

import pytest

from e7ge.server import make_server


@pytest.fixture
def server(save_file):
    srv = make_server(save_file, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", save_file
    srv.shutdown()
    srv.server_close()


def _get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read()


def test_serves_page_and_overview(server):
    base, _ = server
    status, body = _get(base + "/")
    assert status == 200 and b"E7 Gear Equipper" in body
    status, body = _get(base + "/api/overview")
    data = json.loads(body)
    assert data["heroCount"] == 4


def test_reloads_when_file_changes(server):
    base, path = server
    data = json.loads(path.read_text())
    data["heroes"] = data["heroes"][:1]
    path.write_text(json.dumps(data))
    import os
    os.utime(path, (1, 1))
    assert json.loads(_get(base + "/api/overview")[1])["heroCount"] == 1


def _post(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_missing_file_is_refused(server, tmp_path):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/save-path", {"path": str(tmp_path / "nope.json")})
    assert e.value.code == 404


def test_overview_works_without_any_save(tmp_path):
    srv = make_server(tmp_path / "nope.json", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        data = json.loads(_get(f"http://127.0.0.1:{srv.server_address[1]}/api/overview")[1])
        assert data["heroes"] == [] and "not found" in data["saveError"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_import_gear_txt_nickname_and_link(server, save_dict):
    base, _ = server
    items = [i for i in save_dict["items"] if i.get("ingameId")]
    heroes = [{"id": "1001", "name": "Ruele of Light"}, {"id": "2001", "name": "Aki"}, {"id": "2002", "name": "Aki"}]
    ov = _post(base, "/api/scan/import", {"items": items, "heroes": heroes})
    assert {h["displayName"] for h in ov["heroes"]} >= {"Aki #1", "Aki #2", "Ruele of Light"}
    ov = _post(base, "/api/settings", {"nickname": {"unitId": "2002", "name": "Aki (crit)"}})
    assert any(h["displayName"] == "Aki (crit)" for h in ov["heroes"])
    # Link the scanned Ruele to nothing, then back to the optimizer's Ruele.
    ov = _post(base, "/api/settings", {"link": {"unitId": "1001", "heroId": None, "previousHeroId": "hero-ruele"}})
    assert next(h for h in ov["heroes"] if h["unitId"] == "1001")["heroId"] is None
    ov = _post(base, "/api/settings", {"link": {"unitId": "1001", "heroId": "hero-ruele"}})
    assert next(h for h in ov["heroes"] if h["unitId"] == "1001")["heroId"] == "hero-ruele"


def test_two_copies_swap_their_builds(server, save_dict):
    """Move build, from one copy of a hero to another that has a build too."""
    base, save_file = server
    save = save_dict | {"heroes": save_dict["heroes"] + [{"id": i, "name": "Aki", "equipment": {}} for i in ("a", "b")]}
    save_file.write_text(json.dumps(save), encoding="utf-8")
    _post(base, "/api/scan/import", {"items": [i for i in save_dict["items"] if i.get("ingameId")],
                                     "heroes": [{"id": "2001", "name": "Aki"}, {"id": "2002", "name": "Aki"}]})
    link = lambda **kw: {h["unitId"]: h["heroId"] for h in _post(base, "/api/settings", {"link": kw})["heroes"] if h["name"] == "Aki"}
    link(unitId="2001", heroId="a")
    assert link(unitId="2002", heroId="b") == {"2001": "a", "2002": "b"}
    assert link(unitId="2002", heroId="a", previousHeroId="b", previousUnitId="2001") == {"2001": "b", "2002": "a"}


def test_scan_start_without_scapy_explains(server, monkeypatch):
    base, _ = server
    from e7ge.scanner import capture

    def no_scapy():
        raise capture.CaptureError("The scanner needs the Python package scapy.")
    monkeypatch.setattr(capture, "_import_scapy", no_scapy)
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/scan/start", {})
    assert e.value.code == 503 and b"scapy" in e.value.read()
    status = json.loads(_get(base + "/api/scan/status")[1])
    assert status["state"] == "error"


def test_icons_are_downloaded_once_and_cached(server, monkeypatch):
    base, _ = server
    from e7ge import gamedata
    calls = []

    def fake_download(url, timeout=20):
        calls.append(url)
        return b"\x89PNG fake"
    monkeypatch.setattr(gamedata, "_download", fake_download)
    assert _get(base + "/icons/set/speed.png")[1] == b"\x89PNG fake"
    assert _get(base + "/icons/set/speed.png")[1] == b"\x89PNG fake"
    assert calls == ["https://raw.githubusercontent.com/fribbels/Fribbels-Epic-7-Optimizer/main/app/assets/setspeed.png"]
    assert _get(base + "/icons/hero/c2002.png")[0] == 200
    for bad in ("/icons/hero/c9999.png", "/icons/set/..%2Fx.png", "/icons/element/wind.png"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + bad)


def test_upload_and_cross_origin_refused(server, save_dict):
    base, _ = server
    body = json.dumps(save_dict).encode()
    req = urllib.request.Request(base + "/api/upload", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-File-Name": "x.json"})
    assert json.loads(urllib.request.urlopen(req).read())["savePath"] == "x.json (uploaded)"
    bad = urllib.request.Request(base + "/api/upload", data=body, method="POST",
                                 headers={"Origin": "http://evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(bad)
    assert e.value.code == 403


def test_other_host_refused(server):
    # DNS rebinding: a site pointing its own name at 127.0.0.1 sends its own Host and Origin.
    base, _ = server
    port = base.rsplit(":", 1)[1]
    assert _get(base.replace("127.0.0.1", "localhost") + "/api/overview")[0] == 200
    for req in (urllib.request.Request(base + "/api/overview", headers={"Host": f"evil.example:{port}"}),
                urllib.request.Request(base + "/api/save-path", data=b"{}", method="POST",
                                       headers={"Host": f"evil.example:{port}",
                                                "Origin": f"http://evil.example:{port}"})):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403


def test_no_path_traversal(server):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/../server.py")
    assert e.value.code == 404


def test_move_export_and_open_fribbels(server, tmp_path, monkeypatch):
    base, save_path = server
    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toHeroId": "hero-kise"}})
    assert ov["moveCount"] == 1
    assert next(h for h in ov["heroes"] if h["name"] == "Kise")["movedFrom"] == "Ruele of Light"
    assert {o["name"] for o in ov["optimizerHeroes"]} >= {"Kise", "Ruele of Light"}
    res = _post(base, "/api/export/fribbels-save", {})
    exported = json.loads(open(res["path"], encoding="utf-8").read())
    assert _post(base, "/api/export/fribbels-save", {})["path"] == res["path"]  # replaced, not a new file
    assert res["path"].endswith("e7ge-export.json")
    assert res["moves"] == 1 and str(save_path.parent) in res["path"]
    assert any(i.get("equippedById") == "hero-kise" and i["id"] == "uuid-2" for i in exported["items"])
    ov = _post(base, "/api/settings", {"undoMove": {"heroId": "hero-kise"}})
    assert ov["moveCount"] == 0
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toHeroId": "nobody"}})
    assert e.value.code == 422

    from e7ge import appdata, fribbels
    started = []
    monkeypatch.setattr(fribbels, "launch", lambda exe: started.append(exe))
    monkeypatch.setattr(fribbels, "default_locations", lambda: [tmp_path / "nowhere" / fribbels.EXE_NAME])
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/fribbels/open", {})
    assert e.value.code == 404 and json.loads(e.value.read())["needsPath"] is True
    exe = tmp_path / "Fribbels" / fribbels.EXE_NAME
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    with pytest.raises(urllib.error.HTTPError):
        _post(base, "/api/fribbels/open", {"path": str(tmp_path / "Fribbels" / "notes.txt")})
    assert _post(base, "/api/fribbels/open", {"path": f'"{exe}"'})["started"] == str(exe)  # quotes from 'Copy as path'
    assert appdata.load_settings()["fribbelsExe"] == str(exe)
    assert _post(base, "/api/fribbels/open", {})["started"] == str(exe)  # remembered
    assert _post(base, "/api/fribbels/path", {"path": ""})["fribbelsExe"] is None  # empty: the default folder again
    assert len(started) == 2


def test_move_to_hero_missing_from_fribbels_creates_it(server, save_dict):
    base, save_path = server
    items = [i for i in save_dict["items"] if i.get("ingameId")]
    _post(base, "/api/scan/import", {"items": items, "heroes": [
        {"id": "1001", "name": "Ruele of Light"}, {"id": "2001", "name": "Aki"}, {"id": "2002", "name": "Aki"}]})
    names = [h["name"] for h in json.loads(_get(base + "/api/gamedata/heroes")[1])]
    assert "Aki" in names and names == sorted(names, key=str.lower)

    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toUnitId": "2001"}})
    aki1 = next(h for h in ov["heroes"] if h["unitId"] == "2001")
    assert aki1["createdHere"] and aki1["movedFrom"] == "Ruele of Light" and aki1["assigned"] == 5
    assert next(h for h in ov["heroes"] if h["unitId"] == "2002")["heroId"] is None  # the other Aki untouched
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/settings", {"move": {"fromHeroId": "hero-kise", "toNewHeroName": "Not A Hero"}})
    assert e.value.code == 422

    exported = json.loads(open(_post(base, "/api/export/fribbels-save", {})["path"], encoding="utf-8").read())
    new = next(h for h in exported["heroes"] if h["id"] == aki1["heroId"])
    assert new["name"] == "Aki" and new["stars"] == 6 and new["rarity"] == 5 and new["builds"] == []
    assert new["equipment"]["Helmet"]["id"] == "uuid-2"

    # Fribbels loads the export and autosaves: the created hero and the move are done.
    save_path.write_text(json.dumps(exported))
    import os
    os.utime(save_path, (5, 5))
    ov = json.loads(_get(base + "/api/overview")[1])
    assert ov["moveCount"] == 0
    aki1 = next(h for h in ov["heroes"] if h["unitId"] == "2001")
    assert not aki1["createdHere"] and aki1["assigned"] == 5


def test_undo_removes_hero_created_for_the_move(server):
    base, _ = server
    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toNewHeroName": "Aki"}})
    created = next(o for o in ov["optimizerHeroes"] if o["created"])
    assert created["name"] == "Aki"
    ov = _post(base, "/api/settings", {"undoMove": {"heroId": created["heroId"]}})
    assert not any(o["created"] for o in ov["optimizerHeroes"]) and ov["moveCount"] == 0


def _write_save(save_path, data, when):
    import os
    save_path.write_text(json.dumps(data))
    os.utime(save_path, (when, when))


def test_hero_added_in_fribbels_before_export_is_used_not_copied(server, save_dict):
    base, save_path = server
    items = [i for i in save_dict["items"] if i.get("ingameId")]
    _post(base, "/api/scan/import", {"items": items, "heroes": [
        {"id": "1001", "name": "Ruele of Light"}, {"id": "2001", "name": "Aki"}]})
    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toUnitId": "2001"}})
    assert next(h for h in ov["heroes"] if h["unitId"] == "2001")["createdHere"]

    # The user adds Aki in Fribbels by hand before exporting; Fribbels gives it its own ID.
    data = json.loads(save_path.read_text())
    data["heroes"].append({"id": "fribbels-aki", "name": "Aki", "rarity": 5, "stars": 6, "artifactName": "Kept"})
    _write_save(save_path, data, 5)
    ov = json.loads(_get(base + "/api/overview")[1])
    aki = next(h for h in ov["heroes"] if h["unitId"] == "2001")
    assert aki["heroId"] == "fribbels-aki" and not aki["createdHere"]
    assert aki["movedFrom"] == "Ruele of Light" and aki["assigned"] == 5 and ov["moveCount"] == 1

    exported = json.loads(open(_post(base, "/api/export/fribbels-save", {})["path"], encoding="utf-8").read())
    akis = [h for h in exported["heroes"] if h["name"] == "Aki"]
    assert len(akis) == 1 and akis[0]["id"] == "fribbels-aki" and akis[0]["artifactName"] == "Kept"
    assert akis[0]["equipment"]["Helmet"]["id"] == "uuid-2"

    _write_save(save_path, exported, 10)
    assert json.loads(_get(base + "/api/overview")[1])["moveCount"] == 0


class _FakeRun:
    """Stands in for an Equipper: running from start() until stop(), or `stopping` for a while."""

    def __init__(self, *args, **kwargs):
        self.started = self.stopped = 0
        self._running = False
        self.stopping = False

    @property
    def running(self):
        return self._running or self.stopping

    def start(self):
        self.started += 1
        self._running = True

    def stop(self):
        self.stopped += 1
        self._running = False

    def status(self):
        return {"running": self.running, "seq": 0, "state": "running" if self.running else "stopped"}


@pytest.fixture
def slow_state(save_file, monkeypatch, tmp_path):
    """An AppState whose equip start takes until `go` is set (like the real ~9 s of preparing)."""
    from e7ge.reader import equip
    from e7ge.server import AppState
    state = AppState(save_file)
    gate, go = threading.Event(), threading.Event()

    def parts(key, undo=False):
        gate.set()
        assert go.wait(5)
        return None, None, None

    monkeypatch.setattr(equip, "Equipper", _FakeRun)
    monkeypatch.setattr(state, "_equip_parts", parts)
    monkeypatch.setattr(state, "_run_dir", lambda kind: tmp_path / kind)
    return state, gate, go


def _start_in_thread(state):
    out = {}

    def run():
        try:
            out["status"] = state.equip_start("h1", "guide", read=lambda img: None)
        except Exception as e:  # noqa: BLE001
            out["error"] = e
    t = threading.Thread(target=run)
    t.start()
    return t, out


def test_a_second_start_while_the_first_is_being_prepared_is_refused(slow_state):
    """Live 2026-12-07: Start pressed twice started two runs side by side."""
    state, gate, go = slow_state
    t, out = _start_in_thread(state)
    assert gate.wait(5)
    with pytest.raises(RuntimeError, match="already starting"):
        state.equip_start("h1", "live", read=lambda img: None, inp=object())
    with pytest.raises(RuntimeError, match="already starting"):
        state.fleet_start(["h1"], read=lambda img: None, inp=object())
    with pytest.raises(RuntimeError, match="already starting"):
        state.watch_start("h1")
    go.set()
    t.join(5)
    assert "error" not in out and state.equipper.started == 1 and state.equipper.running
    # once it runs, a new start is refused too, and the run keeps going
    first = state.equipper
    with pytest.raises(RuntimeError, match="already running"):
        state.equip_start("h1", "guide", read=lambda img: None)
    with pytest.raises(RuntimeError, match="already running"):
        state.fleet_start(["h1"], read=lambda img: None, inp=object())
    assert state.equipper is first and first.running and first.stopped == 0
    # the page's Stop reaches it; while it is still winding down a start waits
    first.stopping = True
    state.equip_stop()
    with pytest.raises(RuntimeError, match="still stopping"):
        state.equip_start("h1", "guide", read=lambda img: None)
    first.stopping = False
    go.clear()
    t, out = _start_in_thread(state)
    go.set()
    t.join(5)
    assert "error" not in out and state.equipper is not first and state.equipper.running


def test_stop_while_a_start_is_being_prepared_cancels_it(slow_state):
    state, gate, go = slow_state
    t, out = _start_in_thread(state)
    assert gate.wait(5)
    state.fleet_stop()  # F12 / the page's Stop
    go.set()
    t.join(5)
    assert "Stopped before" in str(out.get("error")) and state.equipper is None
    # the next start goes ahead
    t, out = _start_in_thread(state)
    t.join(5)
    assert "error" not in out and state.equipper.running


def test_a_refused_start_answers_409(server, monkeypatch):
    from e7ge.server import AppState
    monkeypatch.setattr(AppState, "_busy", lambda self: "Equip several heroes is already running. Stop it first.")
    base, _ = server
    req = urllib.request.Request(base + "/api/fleet/start", data=b'{"heroKeys": ["h1"]}',
                                 headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 409 and b"already running" in e.value.read()


def test_keep_worn_gear_and_export(server, save_dict):
    from e7ge import scanner
    from e7ge.scanner.convert import convert_response
    from sample_scan import response_for
    base, _ = server
    scanner.save_scan(convert_response(response_for(save_dict, {"400": "1001"})), "test")
    ov = _post(base, "/api/settings", {"keep": {"heroId": "hero-ruele", "unitId": "1001", "slots": ["Helmet"]}})
    ruele = next(h for h in ov["heroes"] if h["name"] == "Ruele of Light")
    assert ruele["kept"] == ["Helmet"] and ov["keepCount"] == 1
    res = _post(base, "/api/export/fribbels-save", {})
    assert res["kept"] == 1
    exported = json.loads(open(res["path"], encoding="utf-8").read())
    assert next(i for i in exported["items"] if i.get("ingameId") == "400")["equippedById"] == "hero-ruele"
    ov = _post(base, "/api/settings", {"undoKeep": {"heroId": "hero-ruele"}})
    assert ov["keepCount"] == 0
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/settings", {"keep": {"heroId": "hero-ruele", "unitId": "1001", "slots": ["Ring"]}})
    assert e.value.code == 422


def test_runs_resize_the_game_first_and_refuse_a_game_too_small_to_read(slow_state, monkeypatch):
    """Henwei 2026-12-21: his game window was 988 × 556, too small to read."""
    from e7ge import appdata, screen
    state, gate, go = slow_state
    go.set()
    asked = []
    got = {"width": 1493, "height": 840, "changed": True, "fullScreen": False}
    monkeypatch.setattr(screen, "fit_window", lambda w, h: asked.append((w, h)) or got)
    settings = appdata.load_settings()
    screen.set_game_size(settings, 1600, 900)
    appdata.save_settings(settings)
    state.equip_start("h1", "guide", read=lambda img: None)
    assert asked == [(1600, 900)] and state.equipper.running
    state.equip_stop()
    # a test's own pictures (grab) never touch the real window
    state.equip_start("h1", "guide", grab=lambda: (1493, 840, b""), read=lambda img: None)
    assert len(asked) == 1
    state.equip_stop()
    # the game kept a size the app can't read: no run
    got.update(width=988, height=556, changed=False)
    with pytest.raises(RuntimeError, match="couldn't make it bigger"):
        state.equip_start("h1", "guide", read=lambda img: None)
    got["fullScreen"] = True
    with pytest.raises(RuntimeError, match="full screen"):
        state.fit_game()
    # small but readable (a small monitor or setting): the run goes on, as before
    got.update(width=1100, height=619, fullScreen=False)
    assert state.fit_game()["width"] == 1100
    # the game can't be seen: the run starts and says so itself
    def unseen(w, h):
        raise screen.ScreenError("Epic Seven isn't running.")
    monkeypatch.setattr(screen, "fit_window", unseen)
    assert state.fit_game() is None


def test_resize_button_is_refused_while_a_run_goes(server, monkeypatch):
    from e7ge import screen
    from e7ge.server import AppState
    monkeypatch.setattr(screen, "fit_window", lambda w, h: {"width": w, "height": h, "changed": True,
                                                            "fullScreen": False})
    base, _ = server
    assert _post(base, "/api/screen/fit", {})["width"] == 1493
    monkeypatch.setattr(AppState, "_busy", lambda self: "Equipping a hero is already running. Stop it first.")
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/screen/fit", {})
    assert e.value.code == 409
