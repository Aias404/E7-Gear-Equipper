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


def _post(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_overview_works_without_any_save(tmp_path):
    srv = make_server(tmp_path / "nope.json", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        data = json.loads(_get(f"http://127.0.0.1:{srv.server_address[1]}/api/overview")[1])
        assert data["heroes"] == [] and data["planError"] is None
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


def test_importing_a_fribbels_save_and_cross_origin_refused(server, save_dict):
    base, _ = server
    _post(base, "/api/settings", {"rank": {"heroId": "hero-kise", "rank": 1}})
    save = save_dict | {"heroes": save_dict["heroes"][:2]}
    ov = _post(base, "/api/plan/import", save)
    assert [h["heroId"] for h in ov["heroes"]] == ["hero-ruele", "hero-tama"] and "imported" in ov["undoPlan"]
    assert _post(base, "/api/settings", {"undoPlan": True})["heroCount"] == 4
    for data, headers, code in (({"items": [], "heroes": []}, {}, 422), ({"x": 1}, {}, 422), (save, {"Origin": "http://evil.example"}, 403)):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/api/plan/import", json.dumps(data).encode(), headers, method="POST"))
        assert e.value.code == code


def test_other_host_refused(server):
    # DNS rebinding: a site pointing its own name at 127.0.0.1 sends its own Host and Origin.
    base, _ = server
    port = base.rsplit(":", 1)[1]
    assert _get(base.replace("127.0.0.1", "localhost") + "/api/overview")[0] == 200
    for req in (urllib.request.Request(base + "/api/overview", headers={"Host": f"evil.example:{port}"}),
                urllib.request.Request(base + "/api/plan/import", data=b"{}", method="POST",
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


def test_moving_a_build(server, save_dict):
    base, _ = server
    planned = lambda ov, name: [s["item"]["id"] for h in ov["heroes"] if h["name"] == name for s in h["slots"] if s["item"]]  # noqa: E731
    before = json.loads(_get(base + "/api/overview")[1])
    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toHeroId": "hero-kise"}})
    assert ov["targetHeroId"] == "hero-kise" and planned(ov, "Kise") == planned(before, "Ruele of Light") and planned(ov, "Ruele of Light") == []
    armor = next(s for h in ov["heroes"] if h["name"] == "Kise" for s in h["slots"] if s["slot"] == "Armor")
    assert armor["status"] == "on_other_hero" and armor["currentOwner"] == "Tamarinne"  # who wears it in the game still
    for wrong in ({"fromHeroId": "hero-kise", "toHeroId": "nobody"}, {"fromHeroId": "hero-empty", "toHeroId": "hero-tama"},
                  {"fromHeroId": "hero-kise", "toHeroId": "hero-kise"}, {"fromHeroId": "hero-kise", "toNewHeroName": "Not A Hero"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            _post(base, "/api/settings", {"move": wrong})
        assert e.value.code == 422
    ov = _post(base, "/api/settings", {"undoPlan": True})
    assert planned(ov, "Kise") == planned(before, "Kise") and ov["undoPlan"] is None

    # To a hero that isn't in the plan yet: one of two copies in the game.
    _post(base, "/api/scan/import", {"items": [i for i in save_dict["items"] if i.get("ingameId")], "heroes": [
        {"id": "1001", "name": "Ruele of Light"}, {"id": "2001", "name": "Aki"}, {"id": "2002", "name": "Aki"}]})
    names = [h["name"] for h in json.loads(_get(base + "/api/gamedata/heroes")[1])]
    assert "Aki" in names and names == sorted(names, key=str.lower)
    ov = _post(base, "/api/settings", {"move": {"fromHeroId": "hero-ruele", "toUnitId": "2001"}})
    copies = {h["unitId"]: h for h in ov["heroes"] if h["name"] == "Aki"}
    assert copies["2001"]["heroId"] == ov["targetHeroId"] and copies["2001"]["assigned"] == 5 and copies["2002"]["heroId"] is None
    ov = _post(base, "/api/settings", {"undoPlan": True})  # the hero goes with its build
    assert not any(h["heroId"] for h in ov["heroes"] if h["name"] == "Aki")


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


def test_keep_worn_gear(server, save_dict):
    from e7ge import scanner
    from e7ge.scanner.convert import convert_response
    from sample_scan import raw_item, response_for
    base, _ = server
    boots = raw_item({"ingameId": "9999", "gear": "Boots", "op": [["speed", 45], ["speed", 12]], "name": "New boots"}, owner=1001)
    tama_weapon = next(i["ingameId"] for i in save_dict["items"] if i["gear"] == "Weapon" and i.get("equippedById") == "hero-tama")
    scanner.save_scan(convert_response(response_for(save_dict, {"400": "1001", tama_weapon: "1001"}, [boots])), "test")
    slots = lambda ov, hero: {s["slot"]: s["item"]["ingameId"] for h in ov["heroes"] if h["heroId"] == hero for s in h["slots"] if s["item"]}  # noqa: E731
    keep = lambda *what: _post(base, "/api/settings", {"keep": {"heroId": "hero-ruele", "unitId": "1001", "slots": list(what) or None}})  # noqa: E731
    ov = keep("Helmet")
    assert slots(ov, "hero-ruele")["Helmet"] == "400" and slots(ov, "hero-ruele")["Armor"] == "600"  # only that slot
    ov = keep()  # everything it wears: also Tamarinne's weapon, and boots that Fribbels never had
    ruele = slots(ov, "hero-ruele")
    assert (ruele["Weapon"], ruele["Boots"], ruele["Armor"]) == (tama_weapon, "9999", "600") and "Weapon" not in slots(ov, "hero-tama")
    for wrong in (["Ring"], ["Helmet"]):  # wears nothing there; is its planned gear
        with pytest.raises(urllib.error.HTTPError) as e:
            keep(*wrong)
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
