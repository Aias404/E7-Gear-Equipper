"""Watch mode: the live reader, the watch loop, and recording equips seen in the game."""

import pytest

import sample_save
from e7ge import appdata, scanner
from e7ge import screen as screen_mod
from e7ge.reader import assist, gearlist
from e7ge.save import Item


# --- LiveReader: slow parts wait for their region to hold still, then are reused ---

def test_region_waits_until_still_then_reuses_the_reading():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import watch
    live, sc, box = watch.LiveReader(), gearlist._Scale(1493, 840), (100, 100, 300, 300)
    reads = []

    def region(img):
        return live._region("r", img, box, sc, lambda: reads.append(1) or len(reads), True)

    a = np.full((840, 1493, 3), 50, np.uint8)
    b = a.copy()
    b[100:300, 100:300] = 200
    assert region(a) == (None, False, True)  # first look: can't tell yet whether it moves
    assert region(a) == (1, True, False)  # still: read
    assert region(a) == (1, False, False)  # unchanged: reused
    assert region(b) == (None, False, True)  # changed: wait
    assert region(b) == (2, True, False)
    c = b.copy()
    c[0:50, 0:50] = 255  # outside the region: no effect
    assert region(c) == (2, False, False)
    assert len(reads) == 2


# --- Watcher: one tick at a time with a fake capture ---

class _FakeLive:
    def __init__(self, waiting=False):
        self.reads, self.waiting = 0, waiting

    def read(self, img):
        self.reads += 1
        return gearlist.GearListScreen(img.shape[1], img.shape[0], True), self.waiting


def _watcher(grab, explain=None):
    from e7ge.reader import watch
    return watch.Watcher(explain or (lambda shown: {"messages": [f"read {shown.width}"]}), grab=grab)


def test_tick_skips_work_when_nothing_moved():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    pixels = bytearray(np.full((840, 1493, 4), 80, np.uint8).tobytes())
    w = _watcher(lambda: (1493, 840, bytes(pixels)))
    live = _FakeLive()
    last, waiting = w.tick(live, None, False)
    assert live.reads == 1 and w.status()["seq"] == 1 and w.status()["result"] == {"messages": ["read 1493"]}
    assert w.frame()[:2] == b"\xff\xd8"  # a JPEG for the page
    last, waiting = w.tick(live, last, waiting)
    assert live.reads == 1 and w.status()["seq"] == 1  # same picture: nothing redone
    pixels[:1493 * 4 * 400] = bytes(1493 * 4 * 400)  # the top half goes black
    w.tick(live, last, waiting)
    assert live.reads == 2 and w.status()["seq"] == 2


def test_tick_keeps_reading_while_a_part_waits_to_settle():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    pixels = np.full((840, 1493, 4), 80, np.uint8).tobytes()
    w = _watcher(lambda: (1493, 840, pixels))
    live = _FakeLive(waiting=True)
    last, waiting = w.tick(live, None, False)
    assert waiting
    w.tick(live, last, waiting)
    assert live.reads == 2  # the picture is the same, but the numbers weren't read yet


def test_tick_reports_a_missing_game_and_keeps_going():
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")

    def grab():
        raise screen_mod.ScreenError("Epic Seven isn't open.")

    w = _watcher(grab)
    assert w.tick(_FakeLive(), None, False) == (None, False)
    s = w.status()
    assert s["error"] == "Epic Seven isn't open." and s["seq"] == 1 and s["result"] is None


def test_run_stops_with_the_reason_on_an_unexpected_error():
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import watch

    def grab():
        raise ValueError("boom")

    w = watch.Watcher(lambda s: {}, grab=grab, sleep=lambda t: None)
    w._run()
    assert w.status()["error"] == "Watching stopped: boom" and not w.running


def test_run_stops_when_the_page_stops_asking():
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import watch
    now = [0.0]
    calls = []

    def grab():
        calls.append(1)
        now[0] += 10  # each read "takes" 10 s, and nobody polls
        raise screen_mod.ScreenError("not open")

    w = watch.Watcher(lambda s: {}, grab=grab, clock=lambda: now[0], sleep=lambda t: None, idle_stop=15)
    w._run()
    assert len(calls) == 2 and not w.running


# --- recording an equip seen in the game ---

def _write_scan(items, heroes):
    appdata.write_json(appdata.SCAN_FILE, {"scannedAt": 0, "source": "test", "items": items, "heroes": heroes})


def test_record_equip_moves_the_item_and_frees_the_old_one():
    old = sample_save.item("Ring", [("speed", 4)], ingame_id=1, worn_by_unit=55)
    new = sample_save.item("Ring", [("speed", 9)], ingame_id=2, worn_by_unit=66)
    boots = sample_save.item("Boots", [("speed", 9)], ingame_id=3, worn_by_unit=55)
    _write_scan([old, new, boots], [{"unitId": "55", "name": "Aki"}, {"unitId": "66", "name": "Kise"}])
    assert scanner.record_equip("2", "55")
    scan = scanner.load_scan()
    by_id = {str(d["ingameId"]): d for d in scan["items"]}
    assert by_id["2"]["ingameEquippedId"] == "55"
    assert by_id["1"]["ingameEquippedId"] == ""  # back to the inventory
    assert str(by_id["3"]["ingameEquippedId"]) == "55"  # another slot: untouched
    assert scan["equipsSeen"] == 1
    assert not scanner.record_equip("999", "55") and not scanner.record_equip("2", "77")


def test_record_equip_needs_a_scan():
    assert not scanner.record_equip("1", "55")


def _context(target_worn_by, unit_names, has_scan=True):
    d = sample_save.item("Ring", [("speed", 9)], ingame_id=2, worn_by_unit=target_worn_by)
    item = Item.from_json(d)
    hero = {"key": "u:55", "name": "Aki", "displayName": "Aki #1", "unitId": "55", "hasBuild": True,
            "slots": [{"slot": "Ring", "status": "on_other_hero", "item": {"ingameId": "2"}}]}
    return assist.HeroContext(hero, [item], unit_names, has_scan), item


def _seen(worn_by="Aki", equipped=True, planned=True):
    return {"selected": {"isPlanned": planned, "details": {"equipped": equipped, "wornBy": worn_by}}}


def test_confirmed_equip_only_when_the_game_shows_it_on_this_hero():
    shown = gearlist.GearListScreen(1493, 840, True, slot="Ring")
    ctx, item = _context(66, {"55": "Aki", "66": "Kise"})
    assert ctx.confirmed_equip(shown, _seen()) is item
    assert ctx.confirmed_equip(shown, _seen(worn_by="Kise")) is None  # not pressed yet
    assert ctx.confirmed_equip(shown, _seen(equipped=False)) is None
    assert ctx.confirmed_equip(shown, _seen(planned=False)) is None
    assert ctx.confirmed_equip(gearlist.GearListScreen(1493, 840, True, slot="Boots"), _seen()) is None
    ctx, _ = _context(66, {"55": "Aki", "66": "Kise"}, has_scan=False)
    assert ctx.confirmed_equip(shown, _seen()) is None  # nothing to record it in
    ctx, _ = _context(55, {"55": "Aki"})
    assert ctx.confirmed_equip(shown, _seen()) is None  # the scan knows already
    ctx, _ = _context(77, {"55": "Aki", "77": "Aki"})
    assert ctx.confirmed_equip(shown, _seen()) is None  # the other Aki: the name can't tell them apart


# --- the API ---

def test_watch_api_needs_the_packages_and_reports_status(save_file, monkeypatch):
    import json
    import threading
    import urllib.error
    import urllib.request
    from e7ge import reader
    from e7ge.server import make_server
    srv = make_server(save_file, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/api/watch/status") as r:
            assert json.loads(r.read())["running"] is False
        monkeypatch.setattr(reader, "missing", lambda: ["numpy"])
        req = urllib.request.Request(base + "/api/watch/start", data=b'{"heroKey": "h:hero-ruele"}',
                                     headers={"Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 409 and "py -3.15 -m pip install" in json.loads(e.value.read())["error"]
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/watch/frame.jpg")
        assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()
