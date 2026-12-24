"""Loading gear each time the game starts (scanner/auto.py), Reload, and the gear.txt for Fribbels."""

import json

import sample_scan

from e7ge import appdata, scanner
from e7ge.scanner import auto
from e7ge.scanner.auto import AutoScanner, start_game, steam_app_id
from e7ge.scanner.convert import convert_fribbels_export


class Capture:
    made = []

    def __init__(self):
        self.packets, self.stopped, self.released = 0, False, False
        Capture.made.append(self)

    def start(self):
        pass

    def snapshot(self):
        return ["ab"] * self.packets

    def stop_quietly(self):
        self.stopped = True

    def release(self):
        self.released = True

    def error(self):
        return None


class Game:
    def __init__(self, running=False):
        self.is_running, self.closed = running, 0

    def running(self):
        return self.is_running

    def remember(self, _appdata):
        pass

    def close(self):
        self.closed += 1
        self.is_running = False


class Decoder:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def decode(self, payloads):
        self.calls += 1
        return self.responses.pop(0) if self.responses else self.last

    @property
    def last(self):
        return {"status": "SUCCESS", "data": [], "units": []}


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def _scanner(decoder, game, clock):
    Capture.made = []
    a = AutoScanner(decoder=decoder, capture_factory=Capture, game=game, clock=clock, quiet=20, late=180)
    assert a._new_capture()
    return a


def _run(a, clock, seconds, packets_per_tick=0):
    for _ in range(seconds):
        clock.t += 1
        a._capture.packets += packets_per_tick
        a.tick()


def test_game_start_is_loaded_after_the_traffic_goes_quiet(save_dict):
    clock, game = Clock(), Game()
    response = sample_scan.response_for(save_dict)
    a = _scanner(Decoder([{"status": "SUCCESS", "data": [], "units": []}, response]), game, clock)
    a.tick()
    assert a.state == auto.WAITING
    game.is_running = True
    _run(a, clock, 5, packets_per_tick=10)  # title screen traffic
    assert a.state == auto.CAPTURING
    _run(a, clock, 21)  # quiet: decoded, but no gear yet (still on the title screen)
    assert a.state == auto.CAPTURING and a.decoder.calls == 1
    _run(a, clock, 21)  # no new traffic: no second request
    assert a.decoder.calls == 1
    _run(a, clock, 5, packets_per_tick=100)  # login
    _run(a, clock, 21)
    assert a.state == auto.LOADED and a.decoder.calls == 2
    scan = scanner.load_scan()
    assert scan["source"] == "game start" and len(scan["heroes"]) == 5
    _run(a, clock, 60, packets_per_tick=1)  # playing: no requests while playing
    assert a.decoder.calls == 2


def test_late_decode_adds_storage_once(save_dict):
    clock, game = Clock(), Game()
    first = sample_scan.response_for(save_dict)
    more = json.loads(json.dumps(first))
    extra = dict(more["data"][0], id=999999)
    more["data"].append(extra)
    a = _scanner(Decoder([first, more]), game, clock)
    a.tick()
    game.is_running = True
    _run(a, clock, 5, packets_per_tick=100)
    _run(a, clock, 21)
    n = len(scanner.load_scan()["items"])
    _run(a, clock, 10, packets_per_tick=5)  # storage opened
    assert not Capture.made[0].released  # still recording for the late decode
    _run(a, clock, 200, packets_per_tick=1)
    assert a.decoder.calls == 2 and len(scanner.load_scan()["items"]) == n + 1
    assert Capture.made[0].released  # nothing left to decode: the traffic is freed
    _run(a, clock, 400, packets_per_tick=1)
    assert a.decoder.calls == 2
    game.is_running = False  # the next game start is recorded again
    a.tick()
    assert len(Capture.made) == 2 and Capture.made[0].stopped and not Capture.made[1].released


def test_late_decode_keeps_the_equips_made_since_the_login(save_dict):
    """A run started from the phone equips right after the login; the late decode reads that login's traffic."""
    clock, game = Clock(), Game()
    first = sample_scan.response_for(save_dict)
    more = json.loads(json.dumps(first))
    more["data"].append(dict(more["data"][0], id=999999))
    a = _scanner(Decoder([first, more]), game, clock)
    a.tick()
    game.is_running = True
    _run(a, clock, 5, packets_per_tick=100)
    _run(a, clock, 21)
    scan = scanner.load_scan()
    item = next(d for d in scan["items"] if d.get("ingameEquippedId"))
    unit = next(u["unitId"] for u in scan["heroes"] if u["unitId"] != str(item["ingameEquippedId"]))
    assert scanner.record_equip(item["ingameId"], unit)
    _run(a, clock, 200, packets_per_tick=1)
    late = scanner.load_scan()
    assert len(late["items"]) == len(scan["items"]) + 1
    assert next(d for d in late["items"] if d["ingameId"] == item["ingameId"])["ingameEquippedId"] == unit


def test_capture_stops_once_the_decodes_are_used_up():
    clock, game = Clock(), Game()
    a = _scanner(Decoder([]), game, clock)  # every decode finds no gear
    a.tick()
    game.is_running = True
    for _ in range(auto.MAX_DECODES - 1):
        _run(a, clock, 5, packets_per_tick=10)
        assert not a._capture.released
        _run(a, clock, 21)
    assert a.decoder.calls == auto.MAX_DECODES - 1 and a._capture.released


def test_release_frees_the_captured_traffic():
    from e7ge.scanner.capture import Capture as RealCapture

    class Sniffer:
        stopped = False

        def stop(self):
            Sniffer.stopped = True

    c = RealCapture()
    c._sniffer = Sniffer()
    c._by_ack, c._seen, c.packets = {1: [(0, b"ab")]}, {b"ab"}, 1
    c.release()
    assert Sniffer.stopped and c._sniffer is None and c.snapshot() == [] and not c._seen and c.packets == 1
    c.release()  # twice is fine


def test_game_open_before_the_app_is_missed_until_it_restarts(save_dict):
    clock, game = Clock(), Game(running=True)
    a = _scanner(Decoder([sample_scan.response_for(save_dict)]), game, clock)
    _run(a, clock, 40, packets_per_tick=10)
    assert a.state == auto.MISSED and a.decoder.calls == 0 and Capture.made[0].released
    game.is_running = False
    a.tick()
    assert a.state == auto.WAITING and len(Capture.made) == 2 and Capture.made[0].stopped
    game.is_running = True
    _run(a, clock, 5, packets_per_tick=100)
    _run(a, clock, 21)
    assert a.state == auto.LOADED


def test_reload_closes_and_starts_the_game(save_dict, monkeypatch):
    monkeypatch.setattr(auto.time, "sleep", lambda s: None)
    clock, game = Clock(), Game(running=True)
    started = []

    def starter(settings):
        started.append(True)
        game.is_running = True
        return "steam"

    a = _scanner(Decoder([sample_scan.response_for(save_dict)]), game, clock)
    a.starter = starter
    a.tick()
    assert a.state == auto.MISSED
    a.state = auto.WAITING  # what the loop sets once it sees the game closed
    a._reload()
    assert game.closed == 1 and started and a.reload_state == "starting"
    a._running_before = False
    _run(a, clock, 5, packets_per_tick=100)
    _run(a, clock, 21)
    assert a.state == auto.LOADED and a.reload_state == "done"


def test_steam_app_id_from_the_library(tmp_path):
    lib = tmp_path / "SteamLibrary" / "steamapps"
    (lib / "common" / "Epic Seven").mkdir(parents=True)
    (lib / "appmanifest_111.acf").write_text('"AppState"\n{\n\t"appid"\t\t"111"\n\t"installdir"\t\t"Other"\n}')
    (lib / "appmanifest_2257330.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"2257330"\n\t"name"\t\t"Epic Seven"\n\t"installdir"\t\t"Epic Seven"\n}')
    exe = lib / "common" / "Epic Seven" / "epicseven_steam.exe"
    assert steam_app_id(exe) == "2257330"
    assert steam_app_id(tmp_path / "elsewhere" / "game.exe") is None
    opened = []
    assert start_game({"gameExe": str(exe)}, opener=opened.append) == "steam"
    assert opened == ["steam://rungameid/2257330"]


def test_start_game_without_a_known_exe_says_so():
    try:
        start_game({}, opener=lambda u: None)
    except RuntimeError as e:
        assert "Start the game once" in str(e)
    else:
        raise AssertionError("expected an error")


def test_gear_txt_for_fribbels_is_written_and_round_trips(save_dict, tmp_path):
    folder = tmp_path / "home" / "Documents" / "FribbelsOptimizerSaves"
    from e7ge.scanner.convert import convert_response
    result = convert_response(sample_scan.response_for(save_dict))
    scanner.save_scan(result, "scanner")  # no Fribbels folder yet: nothing written
    assert not folder.exists() and scanner.load_scan()["gearTxt"] is None
    folder.mkdir(parents=True)
    scan = scanner.save_scan(result, "game start")
    path = folder / "gear.txt"
    assert scan["gearTxt"] == str(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["items"]) == len(result["items"])
    assert {"id", "name", "stars", "awaken"} <= set(data["heroes"][0])
    back = convert_fribbels_export(data)  # what Fribbels' importer would read, read back by this app
    assert {h["unitId"] for h in back["heroes"]} == {h["unitId"] for h in result["heroes"]}
    # An equip seen in the game updates the file too.
    item = next(i for i in result["items"] if i["gear"] == "Weapon")
    unit = next(h for h in result["heroes"] if h["unitId"] != item["ingameEquippedId"])
    assert scanner.record_equip(item["ingameId"], unit["unitId"])
    data = json.loads(path.read_text(encoding="utf-8"))
    assert next(i for i in data["items"] if i["ingameId"] == item["ingameId"])["ingameEquippedId"] == unit["unitId"]


def test_server_auto_endpoints(save_file):
    from e7ge.server import AppState
    state = AppState(save_file)
    st = state.auto_status()
    assert st["state"] == "unavailable" and st["enabled"] is True
    assert state.overview()["autoScan"]["state"] == "unavailable"

    class Auto:
        state = "waiting"
        started = stopped = reloaded = 0

        def status(self):
            return {"state": self.state, "message": "", "packets": 0, "reload": "", "reloadMessage": ""}

        def start(self):
            Auto.started += 1

        def stop(self):
            Auto.stopped += 1

        def reload(self):
            Auto.reloaded += 1

    state.auto = Auto()
    assert state.auto_enable(False)["enabled"] is False and Auto.stopped == 1
    assert appdata.load_settings()["autoScan"] is False
    state.auto_reload()
    assert Auto.reloaded == 1


def _quit_dialog_picture(w=1493, h=840, dialog=True):
    import numpy as np
    img = np.full((h, w, 4), 20, np.uint8)
    if dialog:
        img[503:570, 507:735, :3] = (47, 63, 90)  # brown Cancel (BGR)
        img[503:570, 757:1035, :3] = (95, 55, 30)  # dark blue Confirm
    return w, h, img.tobytes()


def test_quit_dialog_is_confirmed():
    import pytest
    pytest.importorskip("numpy")
    from e7ge.inputs import FakeBackend, Input

    class G(Game):
        def to_front(self):
            self.front = True

    game, made = G(running=True), []

    def make_input():
        made.append(Input(backend=FakeBackend(), dry_run=True))
        return made[0]

    assert auto.confirm_quit(game, grab=lambda: _quit_dialog_picture(dialog=False), make_input=make_input) is False
    assert not made
    assert auto.confirm_quit(game, grab=_quit_dialog_picture, make_input=make_input) is True
    assert game.front and [e for e in made[0].log if e["action"] == "click"][0]["x"] == 896


def test_reload_confirms_the_quit_question(save_dict, monkeypatch):
    monkeypatch.setattr(auto.time, "sleep", lambda s: None)
    clock, confirmed = Clock(), []

    class Stubborn(Game):
        def close(self):
            self.closed += 1  # the game only asks; it closes once Confirm is clicked

    game = Stubborn(running=True)

    def confirm(g):
        confirmed.append(True)
        g.is_running = False
        return True

    a = _scanner(Decoder([]), game, clock)
    a.confirm = confirm
    a.starter = lambda settings: "steam"
    a.state = auto.WAITING
    ticks = iter(range(0, 10000, 1))
    monkeypatch.setattr(auto.time, "monotonic", lambda: next(ticks))
    a._reload()  # the game never comes back here, so it ends saying so
    assert game.closed == 1 and confirmed
    assert a.reload_state == "error" and "didn't start" in a.reload_message


def test_reload_force_quits_first(save_dict, monkeypatch):
    monkeypatch.setattr(auto.time, "sleep", lambda s: None)
    clock = Clock()

    class Killable(Game):
        killed = 0

        def kill(self):
            self.killed += 1
            self.is_running = False
            return True

    game = Killable(running=True)
    a = _scanner(Decoder([]), game, clock)
    a.confirm = lambda g: (_ for _ in ()).throw(AssertionError("no quit question after a force quit"))

    def starter(settings):
        game.is_running = True
        return "steam"

    a.starter, a.state = starter, auto.WAITING
    a._reload()
    assert game.killed == 1 and game.closed == 0 and a.reload_state == "starting"


def test_finds_the_game_in_a_second_steam_library_on_a_new_pc(tmp_path):
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    lib = tmp_path / "D" / "SteamLibrary"
    (lib / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}'
        % (str(steam).replace("\\", "\\\\"), str(lib).replace("\\", "\\\\")))
    (lib / "steamapps" / "appmanifest_2257330.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"2257330"\n\t"name"\t\t"Epic Seven"\n\t"installdir"\t\t"Epic Seven"\n}')
    found = auto.find_in_steam([steam])
    assert found == {"appId": "2257330", "folder": str(lib / "steamapps" / "common" / "Epic Seven")}
    assert auto.game_launch({}, finder=lambda: found)["how"] == "steam"
    opened = []
    assert start_game({}, opener=opened.append, finder=lambda: found) == "steam"
    assert opened == ["steam://rungameid/2257330"]
    assert auto.find_in_steam([tmp_path / "nowhere"]) is None


def test_settings_page_shows_how_the_game_starts(tmp_path):
    from e7ge import appdata
    from e7ge.server import make_server
    import json, threading, urllib.request

    server = make_server(tmp_path / "missing.json", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        ov = json.load(urllib.request.urlopen(base + "/api/overview"))
        assert ov["game"]["how"] is None
        exe = tmp_path / "epicseven_steam.exe"
        exe.write_bytes(b"MZ")
        req = urllib.request.Request(base + "/api/game/path", data=json.dumps({"path": f'"{exe}"'}).encode(),
                                     headers={"Content-Type": "application/json"})
        ov = json.load(urllib.request.urlopen(req))
        assert ov["game"] == {"how": "exe", "appId": None, "exe": str(exe)}
        assert appdata.load_settings()["gameExe"] == str(exe)
        req = urllib.request.Request(base + "/api/game/path", data=b'{"path": ""}',
                                     headers={"Content-Type": "application/json"})
        assert json.load(urllib.request.urlopen(req))["game"]["how"] is None
    finally:
        server.shutdown()
        server.server_close()
