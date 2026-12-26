"""The phone page (remote.py): what a request through Tailscale may reach, and turning it on."""
import json
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

from e7ge import appdata, desktop, plan as plans, remote, screen
from e7ge.server import make_server

HOST, LOGIN = "pc.tail1.ts.net:8765", "me@example.com"
PHONE = {"Host": HOST, "Tailscale-User-Login": LOGIN}


@pytest.fixture
def server(save_file):
    srv = make_server(save_file, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv.state
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def allowed_phone():
    appdata.save_settings({**appdata.load_settings(), "remote": {"host": HOST, "login": LOGIN}})


def ask(base, path, headers=(), body=None):
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=dict(headers))) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_the_phone_gets_its_page_and_the_shop_status(server, allowed_phone):
    base, _ = server
    status, page = ask(base, "/", PHONE)
    assert status == 200 and b"Open game and refresh" in page and b"app.js" not in page
    assert b"app.js" in ask(base, "/")[1]  # on the PC: the app itself
    assert json.loads(ask(base, "/api/shop/status", PHONE)[1])["running"] is False
    for path in ("/remote.webmanifest", "/icon-192.png", "/icon-512.png", "/shared.js"):
        assert ask(base, path, PHONE)[0] == 200
    assert ask(base, "/icons/hero/no-such-hero.png", PHONE)[0] == 404  # let in, and only heroes the app knows


def test_the_phone_reaches_nothing_else(server, allowed_phone):
    base, _ = server
    for path in ("/api/overview", "/api/equip/status", "/api/fleet/frame.jpg", "/app.js", "/index.html",
                 "/api/shop/frame.jpg", "/screens/x.png", "/icons/rig/c1019.png", "/icons/hero/../../app.js",
                 "/icons/set/speed.png/x"):
        assert ask(base, path, PHONE)[0] == 403, path
    for path in ("/api/plan/import", "/api/gear", "/api/settings", "/api/remote", "/api/startup",
                 "/api/equip/start", "/api/shop/status", "/api/fleet/heroes", "/api/auto/reload",
                 "/api/optimize/heroes", "/api/enhance", "/icons/set/speed.png"):
        assert ask(base, path, PHONE, {})[0] == 403, path


def test_only_the_owner_through_tailscale(server, allowed_phone):
    base, _ = server
    for headers in ({"Host": HOST}, {**PHONE, "Tailscale-User-Login": "friend@example.com"},
                    {**PHONE, "Host": "other.tail1.ts.net:8765"}, {**PHONE, "Host": "pc.tail1.ts.net"}):
        assert ask(base, "/", headers)[0] == 403
        assert ask(base, "/api/shop/start", headers, {"want": ["covenant"], "budget": 3})[0] == 403


def test_nothing_from_outside_until_it_is_turned_on(server):
    assert ask(server[0], "/", PHONE)[0] == 403


def test_start_and_stop_from_the_phone(server, allowed_phone, monkeypatch):
    base, state = server
    started = []
    monkeypatch.setattr(state, "shop_start", lambda want, budget, check=False: started.append((want, budget, check)) or {"running": True})
    monkeypatch.setattr(state, "shop_stop", lambda: {"running": False})
    order = {"want": ["covenant"], "budget": 9}
    assert ask(base, "/api/shop/start", {**PHONE, "Origin": "https://evil.example"}, order)[0] == 403
    assert ask(base, "/api/shop/start", {**PHONE, "Origin": f"http://{HOST}"}, order)[0] == 403
    assert started == []
    assert ask(base, "/api/shop/start", {**PHONE, "Origin": f"https://{HOST}"}, order)[0] == 200
    assert started == [(["covenant"], 9, False)]
    assert ask(base, "/api/shop/start", {**PHONE, "Origin": f"https://{HOST}"}, {"check": True})[0] == 200
    assert started[1:] == [([], 0, True)]
    assert ask(base, "/api/shop/stop", {**PHONE, "Origin": f"https://{HOST}"}, {})[0] == 200


def test_equipping_from_the_phone(server, allowed_phone, monkeypatch):
    base, state = server
    slots = [{"status": "in_inventory"}, {"status": "on_other_hero"}, {"status": "equipped"}]
    monkeypatch.setattr(state, "overview", lambda: {
        "dataDir": "C:\\private", "scan": {"itemCount": 1}, "toChange": ["u:1"],
        "heroes": [{"key": "u:1", "displayName": "Aki #1", "slots": slots}, {"key": "u:2", "displayName": "Ran", "slots": []}]})
    assert json.loads(ask(base, "/api/fleet/heroes", PHONE)[1]) == {
        "loaded": True, "heroes": [{"key": "u:1", "name": "Aki #1", "toEquip": 2}]}
    assert json.loads(ask(base, "/api/fleet/status", PHONE)[1])["running"] is False
    asked = []
    monkeypatch.setattr(state, "fleet_start", lambda keys, open_game: asked.append((keys, open_game)) or {"running": True})
    monkeypatch.setattr(state, "fleet_resume", lambda open_game: asked.append(open_game) or {"running": True})
    assert ask(base, "/api/fleet/start", PHONE, {"heroKeys": ["u:1"], "openGame": True})[0] == 200
    assert ask(base, "/api/fleet/start", body={"heroKeys": ["u:1"]})[0] == 200  # the PC's page
    assert ask(base, "/api/fleet/resume", PHONE, {"openGame": True})[0] == 200
    assert ask(base, "/api/fleet/resume", body={})[0] == 200
    assert asked == [(["u:1"], True), (["u:1"], False), True, False]
    assert ask(base, "/api/fleet/stop", PHONE, {})[0] == 200


def test_no_run_starts_from_the_phone_on_a_locked_pc(server, allowed_phone, monkeypatch):
    base, state = server
    started = []
    for run in ("shop_start", "shop_resume", "fleet_start", "fleet_resume"):
        monkeypatch.setattr(state, run, lambda *a, **k: started.append(a) or {"running": True})
    orders = {"/api/shop/start": {"check": True}, "/api/shop/resume": {}, "/api/fleet/start": {"heroKeys": ["u:1"], "openGame": True},
              "/api/fleet/resume": {"openGame": True}}
    monkeypatch.setattr(screen, "locked", lambda: True)
    for path, order in orders.items():
        status, said = ask(base, path, PHONE, order)
        assert status == 409 and "locked" in json.loads(said)["error"], path
    assert started == []
    for run in ("shop", "fleet"):
        assert json.loads(ask(base, f"/api/{run}/status", PHONE)[1])["locked"] is True
        assert "locked" not in json.loads(ask(base, f"/api/{run}/status")[1])  # the PC's own page
        assert ask(base, f"/api/{run}/stop", PHONE, {})[0] == 200
    monkeypatch.setattr(screen, "locked", lambda: False)
    assert json.loads(ask(base, "/api/fleet/status", PHONE)[1])["locked"] is False
    assert all(ask(base, path, PHONE, order)[0] == 200 for path, order in orders.items())


def test_when_windows_counts_as_locked():
    assert not screen.session_locked(0, 1) and not screen.session_locked(0, -1)  # in use; Windows doesn't know
    assert screen.session_locked(0, 0) and screen.session_locked(4, 1)  # locked; another user's session is on the screen
    assert screen.locked() in (True, False)  # the real call, on Windows


def test_finding_a_build_from_the_phone(server, allowed_phone, monkeypatch):
    base, state = server
    hero = {"key": "u:1", "heroId": "a", "unitId": "1", "name": "Aki", "displayName": "Aki #1", "rank": 1, "element": "fire",
            "iconCode": "c1", "skills": ["s1"], "setup": None, "searched": True, "wearing": 1, "removed": False, "stats": {"atk": 1}}
    monkeypatch.setattr(state, "overview", lambda: {"dataDir": "C:\\private", "scan": {"itemCount": 1}, "undoPlan": "Aki added", "planError": None, "heroes": [
        {**hero, "slots": [{"current": {"ingameId": "7", "name": "x"}}, {"current": None}]}]})
    assert json.loads(ask(base, "/api/optimize/heroes", PHONE)[1]) == {
        "loaded": True, "undoPlan": "Aki added", "planAt": None, "planError": None, "heroes": [{k: v for k, v in hero.items() if k != "stats"} | {"worn": ["7"]}]}
    monkeypatch.setattr(state, "optimize", lambda hero_id, form, search, search_id: {"heroId": hero_id, "form": form})
    assert json.loads(ask(base, "/api/optimize", PHONE, {"heroId": "a", "form": None})[1]) == {"heroId": "a", "form": None}


def test_errors_on_the_phone_show_no_path(server, allowed_phone, monkeypatch):
    base, state = server

    def locked(path):
        raise PermissionError(13, "Permission denied", str(path))
    monkeypatch.setattr(plans, "load_save", locked)  # no plan yet, and the Fribbels save it's made of can't be read
    for path, body in (("/api/optimize", {"heroId": "a"}), ("/api/optimize/use", {"heroId": "a", "gear": {"Ring": "1"}})):
        status, answer = ask(base, path, PHONE, body)
        assert status == 422 and state.save_path.name in json.loads(answer)["error"] and state.save_path.parent.name not in json.loads(answer)["error"]
    assert state.save_path.parent.name in json.loads(ask(base, "/api/optimize", body={"heroId": "a"})[1])["error"]  # only the folder: Windows doubles the backslashes


def test_a_plan_that_cannot_be_written_shows_no_path(server, allowed_phone, monkeypatch):
    base, state = server
    item = next(i for i in state.plan().items if i.ingame_id)
    hero = next(h.id for h in state.plan().heroes if h.id != item.equipped_by_id)

    def full(name, data):
        raise OSError(28, "No space left on device", str(appdata.data_dir() / name))
    monkeypatch.setattr(appdata, "write_bytes", full)
    status, answer = ask(base, "/api/optimize/use", PHONE, {"heroId": hero, "gear": {item.gear: item.ingame_id}})
    error = json.loads(answer)["error"]
    assert status == 409 and "No space left" in error and appdata.data_dir().name not in error and "plan" not in error


def test_using_a_build_changes_only_the_plan(server, allowed_phone):
    base, state = server
    item = next(i for i in state.plan().items if i.ingame_id)
    hero = next(h.id for h in state.plan().heroes if h.id != item.equipped_by_id)
    before, order = appdata.load_settings(), [h.id for h in state.plan().heroes]
    more = {"chibi": {"on": True}, "gameScreen": {"width": 1024, "height": 576}, "rank": {"heroId": hero, "rank": 1}}
    status, answer = ask(base, "/api/optimize/use", PHONE, {"heroId": hero, "gear": {item.gear: item.ingame_id}, **more})
    after = state.plan()
    assert (status, json.loads(answer)) == (200, {})  # not the overview: it holds paths
    assert after.gear_of(hero)[item.gear].ingame_id == item.ingame_id
    assert appdata.load_settings() == before and [h.id for h in after.heroes] == order
    for wrong in ({}, {"heroId": hero, "gear": None}, {"heroId": hero, "gear": {}}, {"heroId": hero, "gear": {item.gear: "gone"}},
                  {"heroId": hero, "gear": [1]}, {"heroId": hero, "gear": {item.gear: item.ingame_id}, "mods": [1]}):
        assert ask(base, "/api/optimize/use", PHONE, wrong)[0] == 422, wrong
    assert state.plan() is after


def test_changing_the_plan_from_the_phone(server, allowed_phone):
    base, state = server

    def change(**body):
        status, answer = ask(base, "/api/optimize/plan", PHONE, body)
        assert status == 200 or json.loads(answer)["error"]
        assert status == 422 or json.loads(answer) == {}  # not the overview: it holds paths
        return status

    before, order = appdata.load_settings(), [h.id for h in state.plan().heroes]
    first, last = order[0], order[-1]
    assert change(rank={"heroId": last, "rank": 1}, chibi={"on": True}, gameScreen={"width": 1024, "height": 576},
                  nickname={"unitId": "1", "name": "x"}, link={"heroId": first, "unitId": "1"}) == 200
    assert [h.id for h in state.plan().heroes] == [last, *order[:-1]]
    assert appdata.load_settings() == before and "1" not in state.plan().links.values()
    shown = json.loads(ask(base, "/api/optimize/heroes", PHONE)[1])["undoPlan"]
    assert change(removeHero={"heroId": first}) == 200 and first not in [h.id for h in state.plan().heroes]
    assert json.loads(ask(base, "/api/optimize/heroes", PHONE)[1])["planAt"] == state.plan().last["at"]
    assert change(undoPlan=shown) == 422  # the phone was behind: that would bring the hero back instead
    assert change(undoPlan=json.loads(ask(base, "/api/optimize/heroes", PHONE)[1])["undoPlan"]) == 200
    assert change(undoPlan=shown) == 200 and [h.id for h in state.plan().heroes] == order
    change(rank={"heroId": last, "rank": 1})
    shown = json.loads(ask(base, "/api/optimize/heroes", PHONE)[1])
    shown = {k: shown[k] for k in ("undoPlan", "planAt")}
    with state.edit() as plan:
        plan.rank(last, 2)
        plan.last["what"] = shown["undoPlan"]  # the same words, another change
    assert change(**shown) == 422
    assert state.undo_plan() is None and change(**shown) == 200 and [h.id for h in state.plan().heroes] == order
    now = state.plan()
    for wrong in ({}, {"chibi": {"on": True}}, {"rank": {"heroId": last}}, {"rank": {"heroId": last, "rank": "1"}}, {"rank": 1},
                  {"undoPlan": "Something else"}, {"keep": {"heroId": last, "gear": {}}}, {"move": {"fromHeroId": "gone"}}):
        assert change(**wrong) == 422, wrong
    assert state.plan() is now
    assert ask(base, "/api/hero-setup", PHONE, {"heroId": first})[0] == 200
    assert ask(base, "/api/gamedata/heroes", PHONE)[0] == 200


def test_undoing_an_unreadable_plan_from_the_phone(server, allowed_phone):
    base, state = server
    order = [h.id for h in state.plan().heroes]
    with state.edit() as plan:
        plan.rank(order[-1], 1)
    appdata.write_bytes(plans.PLAN_FILE, b"{")
    state._plan = None  # as after a restart
    shown = json.loads(ask(base, "/api/optimize/heroes", PHONE)[1])
    assert "can't be read" in shown["planError"] and shown["heroes"] == []
    assert ask(base, "/api/optimize/plan", PHONE, {"undoPlan": shown["undoPlan"]})[0] == 200
    assert [h.id for h in state.plan().heroes] == order


def test_a_missing_file_shows_no_path(server, allowed_phone, monkeypatch):
    base, state = server

    def gone(*_):
        raise FileNotFoundError(2, "No such file or directory", "C:\\Users\\me\\x.json.gz")
    monkeypatch.setattr(state, "undo_plan", gone)
    status, answer = ask(base, "/api/optimize/plan", PHONE, {"undoPlan": "x"})
    assert status == 404 and "Users" not in answer.decode()


class Tailscale:
    """Stands in for subprocess.run: answers `tailscale …` and keeps what was asked."""

    def __init__(self, monkeypatch, serve=(0, b""), **status):
        self.calls, self.serve = [], serve
        self.status = {"BackendState": "Running", "User": {"7": {"LoginName": LOGIN}},
                       "Self": {"UserID": 7, "DNSName": "PC.tail1.ts.net."}, **status}
        monkeypatch.setattr(remote.subprocess, "run", self.run)

    def run(self, cmd, **kw):
        self.calls.append(cmd[1:])
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.status).encode())
        if isinstance(self.serve, Exception):
            raise self.serve
        return subprocess.CompletedProcess(cmd, *self.serve)


def test_turning_it_on_and_off(server, monkeypatch):
    base, _ = server
    ts, port = Tailscale(monkeypatch), base.rsplit(":", 1)[1]
    ov = json.loads(ask(base, "/api/remote", body={"on": True})[1])
    host = f"pc.tail1.ts.net:{port}"
    assert ov["remote"]["url"] == f"https://{host}/"
    assert ts.calls[-1] == ["serve", "--bg", f"--https={port}", f"http://127.0.0.1:{port}"]
    phone = {**PHONE, "Host": host}
    assert ask(base, "/", phone)[0] == 200
    ts.serve = (1, b"no such handler")  # off here even when Tailscale couldn't do its part
    assert ask(base, "/api/remote", body={"on": False})[0] == 409
    assert ts.calls[-1] == ["serve", f"--https={port}", "off"]
    assert ask(base, "/", phone)[0] == 403


def test_tailscale_problems_are_said_plainly(monkeypatch):
    waits = subprocess.TimeoutExpired("tailscale", 20, output=b"Serve is not enabled on your tailnet.\nTo enable, visit:\n\n"
                                      b"         https://login.tailscale.com/f/serve?node=abc\n")
    Tailscale(monkeypatch, serve=waits)
    with pytest.raises(RuntimeError, match=r"open https://login\.tailscale\.com/f/serve\?node=abc and allow"):
        remote.turn_on(8765)
    Tailscale(monkeypatch, BackendState="NeedsLogin")
    with pytest.raises(RuntimeError, match="isn't connected"):
        remote.turn_on(8765)
    Tailscale(monkeypatch, Self={"UserID": 7, "DNSName": "pc.tail1.ts.net.", "Tags": ["tag:server"]})
    with pytest.raises(RuntimeError, match="no owner"):
        remote.turn_on(8765)

    def missing(*a, **kw):
        raise FileNotFoundError
    monkeypatch.setattr(remote.subprocess, "run", missing)
    with pytest.raises(RuntimeError, match="isn't installed"):
        remote.turn_on(8765)


def test_starting_with_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    made = []

    def powershell(cmd, env, **kw):
        made.append(env["E7GE_ARGS"])
        open(env["E7GE_LNK"], "w").close()
    monkeypatch.setattr(desktop.subprocess, "run", powershell)
    (tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs").mkdir(parents=True)
    assert desktop.starts_with_windows() is False
    desktop.start_with_windows(True)
    assert desktop.starts_with_windows() is True and made[0].endswith("serve --minimized")
    desktop.start_with_windows(False)
    assert desktop.starts_with_windows() is False
