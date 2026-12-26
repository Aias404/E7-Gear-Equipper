"""The Secret Shop refresh loop (reader/shoprun.py), against a small model of the shop: no OCR, no game."""

import json

import pytest

from e7ge.reader import shop, shoprun

COV, MYS, FP = ("Covenant Bookmarks", 184_000), ("Mystic Medals", 280_000), ("Friendship Points", 18_000)
JUNK = [("Peridot Dragon", 29_000), ("Spider Lord's Helm", 750_000), ("Ironblood Swordsman", 29_000),
        ("Warrior's Carapace Necklace", 240_000), ("Blood-Skull Warrior", 29_000), ("Demon's Cursed Heavy Armor", 540_000)]
BUY_DIALOG_AT, CONFIRM_AT = [967, 594], [896, 536]


class Game:
    """The shop at 1493 × 840: 6 rows, 4 whole ones on screen, at the top (offset 0) or the bottom."""

    def __init__(self, rounds, gold=10_000_000, skystones=300):
        self.rounds, self.round = list(rounds), 0
        self.items = list(self.rounds[0])
        self.sold = [False] * 6
        self.bottom = False
        self.dialog = None
        self.gold, self.skystones = gold, skystones
        self.bought, self.refreshes = [], 0
        self.swallow = 0  # clicks lost (a Steam notification over the corner)
        self.scroll_works = True

    def rows(self):
        first = 2 if self.bottom else 0
        out = []
        for i in range(first, first + 4):
            y = 127 + 169 * i - (254 if self.bottom else 0)
            name, price = self.items[i]
            row = {"y": y, "name": name, "price": price, "sold": self.sold[i], "buy": [1390, y + 64], "category": "x"}
            row["wanted"] = shop.wanted(row)
            out.append((i, row))
        return out

    def read(self, img=None):
        r = {"width": 1493, "height": 840, "isShop": True, "gold": self.gold, "skystones": self.skystones,
             "refresh": [254, 769], "rows": [], "dialog": None}
        if self.dialog:
            r["isShop"] = False
            r["dialog"] = dict(self.dialog)
            return r
        r["rows"] = [row for _, row in self.rows()]
        return r

    def click(self, x, y):
        if self.swallow:
            self.swallow -= 1
            return
        if self.dialog and self.dialog["kind"] == "buy" and [x, y] == BUY_DIALOG_AT:
            i = self.dialog["row"]
            self.sold[i], self.dialog = True, None
            self.gold -= self.items[i][1]
            self.bought.append(self.items[i][0])
        elif self.dialog and self.dialog["kind"] == "refresh" and [x, y] == CONFIRM_AT:
            self.dialog = None
            self.skystones -= 3
            self.refreshes += 1
            self.round += 1
            self.items = list(self.rounds[self.round % len(self.rounds)])
            self.sold, self.bottom = [False] * 6, False
        elif self.dialog:
            raise AssertionError(f"click {x, y} on a dialog, not its button")
        elif [x, y] == [254, 769]:
            self.dialog = {"kind": "refresh", "confirm": CONFIRM_AT, "cancel": [621, 536]}
        else:
            for i, row in self.rows():
                if row["buy"] == [x, y] and not row["sold"]:
                    name, price = self.items[i]
                    self.dialog = {"kind": "buy", "row": i, "name": name, "price": price, "category": "x",
                                   "buy": BUY_DIALOG_AT, "cancel": [560, 594]}
                    return
            raise AssertionError(f"click {x, y} on nothing")

    def scroll(self, notches):
        if self.scroll_works:
            self.bottom = notches > 0


class FakeInput:
    def __init__(self, game):
        self.game, self.stopped, self.clicks, self.kinds = game, None, 0, []

    def check(self):
        if self.stopped:
            raise self.stopped

    def begin(self):
        self.stopped = None

    def reset(self):
        self.stopped = None

    def forget_front(self):
        if self.stopped and self.stopped.reason != "not_in_front":
            raise self.stopped
        self.stopped = None

    def stop(self, reason):
        from e7ge.inputs import Stopped
        self.stopped = Stopped(reason)

    def click(self, x, y, kind="click"):
        self.clicks += 1
        self.kinds.append(kind)
        self.game.click(x, y)

    def scroll(self, x, y, notches):
        self.game.scroll(notches)


def run(game, want=("covenant", "mystic"), budget=30, tmp_path=None):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")  # the loop's "is the picture still" check
    inp = FakeInput(game)
    t = [0.0]

    def sleep(s):
        t[0] += s
    r = shoprun.ShopRun(want, budget, inp, grab=lambda: (32, 18, bytes(32 * 18 * 4)), read=game.read,
                        clock=lambda: t[0], sleep=sleep, history=tmp_path / "h.jsonl" if tmp_path else None,
                        save_dir=tmp_path / "frames" if tmp_path else None)
    r.run()
    return r, inp


def junk(*swap):
    rows = list(JUNK)
    for i, item in swap:
        rows[i] = item
    return rows


def test_buys_what_shows_up_and_stops_at_the_budget(tmp_path):
    game = Game([junk((1, COV)), junk(), junk((5, MYS), (3, FP))])
    r, inp = run(game, budget=9, tmp_path=tmp_path)
    s = r.status()
    assert s["state"] == "finished" and "Budget used" in s["message"]
    assert game.refreshes == 3 and s["spent"] == 9 and s["refreshes"] == 3
    assert game.bought == ["Covenant Bookmarks", "Mystic Medals", "Covenant Bookmarks"]  # FP not ticked
    assert s["bought"] == {"covenant": 2, "mystic": 1} and s["goldSpent"] == 2 * 184_000 + 280_000
    assert "item" in inp.kinds and "go" in inp.kinds and "dialog" in inp.kinds
    totals = shoprun.history_totals(tmp_path / "h.jsonl")
    assert totals["refreshes"] == 3 and totals["bought"] == {"covenant": 2, "mystic": 1}
    last = json.loads((tmp_path / "frames" / "log.jsonl").read_text().splitlines()[-1])
    assert last["end"]["state"] == "finished" and "Budget used" in last["end"]["message"]


def test_a_check_only_reads_the_skystones(tmp_path):
    game = Game([junk((0, COV))], skystones=1288)
    r, inp = run(game, want=(), budget=0, tmp_path=tmp_path)
    s = r.status()
    assert s["state"] == "finished" and s["message"] == "You have 1,288 skystones." and s["skystones"] == 1288
    assert inp.clicks == 0 and not game.bottom and not game.bought
    totals = shoprun.history_totals(tmp_path / "h.jsonl")
    assert totals["have"] == 1288 and totals["haveAt"] and totals["runs"] == 0
    run(game, budget=3, tmp_path=tmp_path)
    totals = shoprun.history_totals(tmp_path / "h.jsonl")
    assert totals["have"] == 1285 and totals["runs"] == 1  # the count after the last refresh


def test_a_check_that_cannot_read_stops():
    game = Game([junk()], skystones=None)
    r, inp = run(game, want=(), budget=0)
    assert r.status()["stoppedBy"] == "check" and inp.clicks == 0


def test_a_stopped_check_is_not_resumable():
    game = Game([junk()])
    r, _ = run(game, want=(), budget=0)
    r._update(state="stopped", stoppedBy="user")
    assert not r.resumable and not r.status()["canResume"]


def test_friendship_points_when_ticked(tmp_path):
    game = Game([junk((3, FP))])
    run(game, want=("covenant", "friendship"), budget=3)
    assert game.bought == ["Friendship Points", "Friendship Points"]  # before and after the one refresh


def test_stops_below_three_skystones_and_without_gold():
    game = Game([junk()], skystones=5)
    r, _ = run(game, budget=300)
    assert game.refreshes == 1 and r.status()["state"] == "finished" and "2 skystones" in r.status()["message"]
    game = Game([junk((0, MYS))], gold=100_000)
    r, _ = run(game, want=("mystic", "covenant"), budget=300)
    assert game.bought == [] and game.refreshes == 0 and "gold left" in r.status()["message"]


def test_unreadable_skystones_never_refresh():
    game = Game([junk()])
    game.read_ = game.read
    game.read = lambda img=None: {**game.read_(img), "skystones": None}
    r, _ = run(game)
    assert game.refreshes == 0 and r.status()["state"] == "stopped" and r.status()["stoppedBy"] == "check"


def test_a_lost_click_is_pressed_again_once():
    game = Game([junk((0, COV))])
    game.swallow = 1
    r, _ = run(game, budget=3)
    assert game.bought.count("Covenant Bookmarks") == 2 and r.status()["state"] == "finished"


def test_a_dialog_for_something_else_is_never_confirmed():
    game = Game([junk((0, COV))])
    real = game.click

    def click(x, y):
        real(x, y)
        if game.dialog and game.dialog["kind"] == "buy":
            game.dialog["name"] = "Spider Lord's Helm"  # the dialog doesn't name what was clicked
    game.click = click
    r, _ = run(game)
    assert game.bought == [] and r.status()["state"] == "stopped" and r.status()["stoppedBy"] == "check"


def test_an_unknown_dialog_or_screen_stops():
    st = shoprun.ShopState({"covenant"}, 30)
    r = Game([junk()]).read()
    r["dialog"] = {"kind": "unknown"}
    assert shoprun.shop_step(r, st).kind == "stop"
    r = {"width": 1493, "height": 840, "isShop": False, "dialog": None}
    steps = [shoprun.shop_step(r, st).kind for _ in range(shoprun.UNKNOWN_LOOKS)]
    assert steps[:-1] == ["wait"] * (shoprun.UNKNOWN_LOOKS - 1) and steps[-1] == "stop"


def test_a_refresh_that_changes_nothing_three_times_stops():
    game = Game([junk()])
    real = game.click

    def click(x, y):
        if game.dialog and game.dialog["kind"] == "refresh" and [x, y] == CONFIRM_AT:
            game.dialog = None  # confirmed, but nothing happened
            return
        real(x, y)
    game.click = click
    r, _ = run(game, budget=300)
    assert r.status()["state"] == "stopped" and "changed nothing" in r.status()["message"]


def test_scrolling_that_does_nothing_stops():
    game = Game([junk()])
    game.scroll_works = False
    r, _ = run(game)
    assert r.status()["state"] == "stopped" and "Scrolling" in r.status()["message"]


def test_resume_after_a_user_stop(tmp_path):
    game = Game([junk((4, COV))])
    inp_holder = {}
    real = game.click

    def click(x, y):
        real(x, y)
        if game.refreshes == 1 and "stopped" not in inp_holder:
            from e7ge.inputs import Stopped
            inp_holder["stopped"] = True
            raise Stopped("mouse_moved")
    game.click = click
    r, _ = run(game, budget=6, tmp_path=tmp_path)
    assert r.status()["canResume"] and r.status()["stoppedBy"] == "user"
    r.resume()
    r._thread.join(20)
    s = r.status()
    assert s["state"] == "finished" and s["refreshes"] == 2 and s["bought"] == {"covenant": 3}
    lines = (tmp_path / "h.jsonl").read_text().splitlines()
    assert len(lines) == 2 and sum(json.loads(x)["refreshes"] for x in lines) == 2


def test_resume_never_writes_down_an_old_count(tmp_path):
    game = Game([junk()])
    r, inp = run(game, budget=3, tmp_path=tmp_path)
    r._update(state="stopped", stoppedBy="user")
    begin = inp.begin

    def moved():
        begin()
        inp.stop("mouse_moved")
        inp.check()
    inp.begin = moved
    r.resume()
    r._thread.join(20)
    assert r.status()["stoppedBy"] == "user" and r.status()["skystones"] is None
    assert len((tmp_path / "h.jsonl").read_text().splitlines()) == 1


def test_the_count_is_there_as_soon_as_a_run_says_it_ended(save_file):
    from types import SimpleNamespace
    from e7ge import appdata
    from e7ge.server import AppState
    state = AppState(save_file)
    appdata.data_dir().mkdir(parents=True, exist_ok=True)
    (appdata.data_dir() / shoprun.HISTORY).write_text('{"at": "2026-12-26 11:48:13", "have": 300}\n')
    # the thread is still closing the chibi
    state.shop = SimpleNamespace(running=True, helper=None, status=lambda: {"running": False, "seq": 6})
    assert state.shop_status()["totals"]["have"] == 300


def test_server_start_checks_and_one_run_at_a_time(save_file):
    pytest.importorskip("cv2")
    from e7ge.server import AppState
    state = AppState(save_file)
    state.make_helper = lambda: None
    game = Game([junk((0, COV))])
    grab = lambda: (32, 18, bytes(32 * 18 * 4))
    with pytest.raises(ValueError):
        state.shop_start([], 30, grab=grab, read=game.read, inp=FakeInput(game))
    with pytest.raises(ValueError):
        state.shop_start(["covenant", "gems"], 30, grab=grab, read=game.read, inp=FakeInput(game))
    with pytest.raises(ValueError):
        state.shop_start(["covenant"], 2, grab=grab, read=game.read, inp=FakeInput(game))
    state.shop_start([], 0, grab=grab, read=game.read, inp=FakeInput(game), check=True)
    state.shop._thread.join(20)
    st = state.shop_status()
    assert st["state"] == "finished" and st["totals"]["have"] == 300 and not game.bought
    st = state.shop_start(["covenant"], 3, grab=grab, read=game.read, inp=FakeInput(game))
    assert st["budget"] == 3 and "totals" in st
    assert st["running"]  # already in the start's answer, or the page never polls (live 2026-12-21)
    state.shop._thread.join(20)
    st = state.shop_status()
    assert st["state"] == "finished" and st["totals"]["refreshes"] == 1 and game.bought == [COV[0], COV[0]]


def test_skystones_unreadable_after_a_refresh_stop_it():
    """Never refresh on an older count (the review: 3 skystones, then unreadable, refreshed on and on)."""
    game = Game([junk()], skystones=3)
    game.read_ = game.read
    game.read = lambda img=None: {**game.read_(img), "skystones": 3 if game.refreshes == 0 else None}
    r, _ = run(game, budget=300)
    assert game.refreshes == 1 and r.status()["stoppedBy"] == "check"


def test_skystones_gone_count_towards_the_budget():
    st = shoprun.ShopState({"covenant"}, 8)
    g = Game([junk()], skystones=100)
    g.bottom = True
    st.topped = True
    assert shoprun.shop_step(g.read(), st).what == "refresh"  # 100 read first
    st.pending = None
    g.skystones = 94  # two refreshes the run didn't count
    step = shoprun.shop_step(g.read(), st)
    assert step.kind == "finish" and "6 of 8" in step.why


def test_rows_all_grey_after_a_buy_are_not_taken_for_bought():
    st = shoprun.ShopState({"covenant"}, 30)
    g = Game([junk((0, COV))])
    st.topped = True
    assert shoprun.shop_step(g.read(), st).what == "buy"
    st.pending["what"] = "confirm-buy"
    g.sold = [True] * 6  # something dims the whole shop
    kinds = [shoprun.shop_step(g.read(), st).kind for _ in range(shoprun.LOOKS)]
    assert kinds[-1] == "stop" and st.bought == {}


def test_a_refresh_without_its_dialog_counts():
    st = shoprun.ShopState({"covenant"}, 30)
    g = Game([junk(), junk((0, COV))])
    g.bottom, st.topped = True, True
    assert shoprun.shop_step(g.read(), st).what == "refresh"
    g.round, g.items, g.bottom, g.skystones = 1, junk((0, COV)), False, g.skystones - 3
    step = shoprun.shop_step(g.read(), st)
    assert st.refreshes == 1 and step.what == "buy"


def test_a_shop_that_stays_grey_stops():
    st = shoprun.ShopState({"covenant"}, 30)
    g = Game([junk()])
    g.sold = [True] * 6
    kinds = [shoprun.shop_step(g.read(), st).kind for _ in range(shoprun.UNKNOWN_LOOKS)]
    assert kinds[-1] == "stop" and set(kinds[:-1]) == {"wait"}


def test_buy_frames_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(shoprun, "KEEP_FRAMES", 2)
    game = Game([junk((0, COV))])
    run(game, budget=6, tmp_path=tmp_path)
    lines = [json.loads(x) for x in (tmp_path / "frames" / "log.jsonl").read_text().splitlines()]
    buys = [x["frame"] for x in lines if x.get("step", {}).get("what", "").endswith("buy")]
    kept = sorted(p.name for p in (tmp_path / "frames").glob("frame-*.png"))
    assert len(buys) == 6 and set(buys) <= set(kept) and len(kept) == len(buys) + 2


# --- from any screen to the shop (phase 4) ---

TITLE_AT, CHECKIN_AT, CLOSE_AT, SHOP_AT = [746, 695], [1251, 773], [760, 812], [63, 423]


class World:
    """The game from closed to the shop, as on Henwei's PC (2026-12-24): title ("Tap to Start") → a STOVE
    ad window on top → the check-in reward (Confirm) → a popup with "Tap to close" → a popup the app
    doesn't know (Esc closes it) → lobby → (Secret Shop) → shop. Esc on the title, the lobby or a stuck
    screen brings up the quit question, whose Cancel goes back."""

    def __init__(self, shop_game, open_=False, lobby_button=True):
        self.shop = shop_game
        self.screen = "title" if open_ else None
        self.quit = False
        self.lobby_button = lobby_button
        self.started = 0
        self.keys = []
        self.stove, self.closed = 0, []  # STOVE windows open over the game, how they were closed

    # screen.GameProcess
    def running(self):
        return self.screen is not None

    def to_front(self):
        return True

    def start(self):
        self.started += 1
        self.screen = "title"

    def close_stove(self, how="", only=None):
        n = [self.stove] if self.stove else []
        if how:
            self.stove = 0
            self.closed.append(how)
        return n

    def read(self, img=None):
        if self.screen == "shop":
            return self.shop.read()
        r = {"width": 1493, "height": 840, "isShop": False, "title": "", "dialog": None, "rows": []}
        if self.quit:
            r["dialog"] = {"kind": "unknown", "cancel": [621, 536], "confirm": [896, 536],
                           "text": "are you sure you want to quit the game?"}
        return r

    def way(self, img, reading):
        out = {"lobby": False, "shopAt": None, "tap": None, "what": None, "why": "x"}
        taps = {"title": (TITLE_AT, "title"), "checkin": (CHECKIN_AT, "check-in"), "buff": (CLOSE_AT, "close-popup")}
        if self.screen in taps:
            out["tap"], out["what"] = taps[self.screen]
        out["lobby"] = self.screen == "lobby"
        out["shopAt"] = SHOP_AT if out["lobby"] and self.lobby_button else None
        out["quiet"] = self.screen == "quiet"
        return out

    def click(self, x, y):
        assert not self.stove, "never click with a STOVE window over the game"
        if self.screen == "shop":
            return self.shop.click(x, y)
        if self.quit:
            assert [x, y] == [621, 536], "only Cancel on the quit question"
            self.quit = False
        elif self.screen == "title" and [x, y] == TITLE_AT:
            self.screen, self.stove = "checkin", 1
        elif self.screen == "checkin" and [x, y] == CHECKIN_AT:
            self.screen = "buff"
        elif self.screen == "buff" and [x, y] == CLOSE_AT:
            self.screen = "popup"
        elif self.screen == "lobby" and [x, y] == SHOP_AT:
            self.screen = "shop"
        elif self.screen == "quiet" and [x, y] == [746, 420]:
            self.screen = "lobby"
        else:
            raise AssertionError(f"click {x, y} on the {self.screen}")

    def scroll(self, notches):
        self.shop.scroll(notches)

    def key(self, name):
        assert not self.stove
        self.keys.append(name)
        if self.screen == "popup":
            self.screen = "lobby"
        elif self.screen in ("title", "lobby", "stuck", "quiet"):
            self.quit = True


class WorldInput(FakeInput):
    """A STOVE window takes the front from the game as it opens; the stop stays until begin() or reset()."""

    def check(self):
        from e7ge.inputs import Stopped
        if self.stopped is None and self.game.stove:
            self.stopped = Stopped("not_in_front")
        super().check()

    def key(self, name):
        self.check()
        self.game.key(name)

    def click(self, x, y, kind="click"):
        self.check()
        super().click(x, y, kind)


def run_world(world, budget=3):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    inp = WorldInput(world)
    t = [0.0]

    def sleep(s):
        t[0] += s
    r = shoprun.ShopRun(["covenant"], budget, inp, grab=lambda: (32, 18, bytes(32 * 18 * 4)), read=world.read,
                        clock=lambda: t[0], sleep=sleep, game=world, start_game=world.start, fit=lambda: {},
                        read_way=world.way, close_popups=world.close_stove)
    r.run()
    return r, inp


def test_from_a_closed_game_to_the_shop():
    world = World(Game([junk((0, COV))]))
    r, inp = run_world(world)
    s = r.status()
    assert world.started == 1 and s["state"] == "finished", s["message"]
    assert s["bought"] == {"covenant": 2} and s["refreshes"] == 1
    assert world.keys == ["esc"]  # only the popup the app doesn't know
    assert inp.kinds[:5] == ["tap", "button", "tap", "menu", "item"]  # title, check-in, Tap to close, Secret Shop


def test_a_check_from_a_closed_game():
    world = World(Game([junk((0, COV))]))
    r, inp = run_world(world, budget=0)
    s = r.status()
    assert world.started == 1 and s["state"] == "finished" and s["skystones"] == 300
    assert inp.kinds == ["tap", "button", "tap", "menu"]  # nothing clicked once the shop is open


def test_an_open_shop_is_never_left():
    world = World(Game([junk((0, COV))]))
    world.screen = "shop"
    r, _ = run_world(world)
    assert world.started == 0 and world.keys == [] and r.status()["state"] == "finished"


def open_game(world, loading=None, stop=None):
    """An equip run from the phone: only up to a screen the several-heroes run knows."""
    from types import SimpleNamespace
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    inp, t = WorldInput(world), [0.0]
    kinds = {"hero": "hero", "gear": "gear_list", "lobby": "lobby"}
    r = shoprun.OpenGame(inp, loading=loading and (lambda: loading(t[0])), stop=stop,
                         read_nav=lambda img: SimpleNamespace(kind=kinds.get(world.screen, "unknown")),
                         grab=lambda: (32, 18, bytes(32 * 18 * 4)), read=world.read, clock=lambda: t[0],
                         sleep=lambda s: t.__setitem__(0, t[0] + s), game=world, start_game=world.start,
                         fit=lambda: {}, read_way=world.way, close_popups=world.close_stove)
    r.run()
    return r.status(), inp, t[0]


def test_an_equip_run_opens_the_game_up_to_the_lobby():
    world = World(Game([junk()]))
    st, inp, _ = open_game(world)
    assert st["state"] == "finished" and world.started == 1 and world.screen == "lobby"
    assert inp.kinds == ["tap", "button", "tap"] and world.closed == ["x"]  # title, check-in, popup: never the shop


def test_an_equip_run_waits_for_the_gear_load_but_not_forever():
    st, _, t = open_game(World(Game([junk()])), loading=lambda now: "capturing" if now < 40 else False)
    assert st["state"] == "finished" and 40 <= t < 50
    st, _, t = open_game(World(Game([junk()])), loading=lambda now: "capturing")
    assert st["state"] == "finished" and shoprun.GEAR_WAIT <= t < 2 * shoprun.GEAR_WAIT
    # a load on its way is waited for: it would overwrite the equips recorded meanwhile
    st, _, t = open_game(World(Game([junk()])), loading=lambda now: "decoding" if now < 150 else False)
    assert st["state"] == "finished" and 150 <= t < 160

    class Hides(World):  # a lobby left alone hides its buttons after 10 s
        def way(self, img, reading):
            self.looks = getattr(self, "looks", 0) + 1
            if self.screen == "lobby" and self.looks % 20 == 0:
                self.screen = "quiet"
            return super().way(img, reading)
    st, inp, t = open_game(Hides(Game([junk()])), loading=lambda now: "decoding" if now < 200 else False)
    assert st["state"] == "finished", st["message"]
    assert inp.kinds.count("dialog") > shoprun.MAX_CANCELS


def test_an_equip_run_starts_on_a_known_screen_and_leaves_the_shop():
    for screen in ("hero", "gear"):
        world = World(Game([junk()]), open_=True)
        world.screen = screen
        st, inp, _ = open_game(world)
        assert st["state"] == "finished" and inp.kinds == [] and world.keys == []

    class Shop(World):
        def click(self, x, y):
            assert (x, y) == (43, 40), "only the back arrow"
            self.screen = "lobby"
    world = Shop(Game([junk()]), open_=True)
    world.screen = "shop"
    st, inp, _ = open_game(world)
    assert st["state"] == "finished" and inp.kinds == ["back"]


def test_a_lobby_without_a_shop_button_and_an_unknown_dialog_stop():
    world = World(Game([junk()]), open_=True, lobby_button=False)
    world.screen = "lobby"
    r, inp = run_world(world)
    assert r.status()["state"] == "stopped" and "no Secret Shop button" in r.status()["message"]
    assert world.keys[0] == "esc" and set(inp.kinds) == {"dialog"}  # Esc and Cancel, never a tap
    way = shoprun.Way()
    d = {"width": 1493, "height": 840, "dialog": {"kind": "unknown", "cancel": [621, 536], "text": "download 2 gb?"}}
    assert shoprun.way_step(d, way, 0.0).kind == "stop"


def test_a_screen_that_never_gets_anywhere_times_out():
    way = shoprun.Way()
    r = {"width": 1493, "height": 840, "dialog": None, "way": {"lobby": False}}
    kinds = [shoprun.way_step(r, way, t).kind for t in range(0, 400, 1)]
    assert kinds[0] == "wait" and "key" in kinds and kinds[-1] == "stop"


def test_a_lobby_that_hides_its_buttons_is_tapped():
    world = World(Game([junk()]), open_=True)
    world.screen = "quiet"
    r, inp = run_world(world)
    assert r.status()["state"] == "finished" and inp.kinds[:3] == ["dialog", "tap", "menu"]


def test_a_screen_the_app_cannot_read_is_never_tapped():
    """It could be a pack offer with a real-money price in its middle."""
    world = World(Game([junk()]), open_=True)
    world.screen = "stuck"
    r, inp = run_world(world)
    assert set(inp.kinds) == {"dialog"}  # only the quit question's Cancel
    assert r.status()["state"] == "stopped" and "quit question" in r.status()["message"]
    assert world.keys.count("esc") == shoprun.MAX_CANCELS + 1


def test_the_lobby_settles_and_the_shop_gets_time_to_open():
    """Live 2026-12-24: three clicks within 6 s of the lobby appearing did nothing, and the run gave up."""
    way = shoprun.Way()
    r = {"width": 1493, "height": 840, "dialog": None, "way": {"lobby": True, "shopAt": SHOP_AT}}
    clicks = [t for t in range(20) if shoprun.way_step(r, way, float(t)).kind == "click"]
    assert clicks == [3, 8, 13, 18]
    # it keeps trying for 2 minutes (the lobby ignored clicks for 30 s and more), a label missed now and then included
    way, miss = shoprun.Way(), {**r, "way": {"lobby": True, "shopAt": None}}
    steps = [shoprun.way_step(miss if t % 7 == 0 else r, way, float(t)) for t in range(140)]
    assert {s.kind for s in steps[:120]} == {"wait", "click"} and "stop" in {s.kind for s in steps[120:]}
    other = {**r, "way": {"lobby": False}}
    way = shoprun.Way()
    kinds = [shoprun.way_step(other if t < 3 else r, way, float(t)).kind for t in range(9)]
    assert kinds.index("click") == 6  # a popup in between: it settles again
    # a quit question from before a screen with text never leads to a tap on a textless moment later
    way, quit_ = shoprun.Way(), {"kind": "unknown", "cancel": [621, 536], "text": "quit the game?"}
    text, blank = {"lobby": False, "quiet": False}, {"lobby": False, "quiet": True}
    steps = [shoprun.way_step({**r, "dialog": d, "way": w}, way, float(t)).what
             for t, (d, w) in enumerate([(None, text), (quit_, {}), (None, text), (None, blank)])]
    assert "wake" not in steps
    way, lobby = shoprun.Way(), {"lobby": True, "shopAt": SHOP_AT}
    steps = [shoprun.way_step({**r, "dialog": d, "way": w}, way, float(t)).what
             for t, (d, w) in enumerate([(quit_, {}), (None, lobby), (None, blank)])]
    assert "wake" not in steps  # nor one from before the lobby


def test_taps_on_known_screens_are_counted():
    way = shoprun.Way()
    r = {"width": 1493, "height": 840, "dialog": None, "way": {"tap": CLOSE_AT, "what": "close-popup", "why": "x"}}
    kinds = [shoprun.way_step(r, way, float(t)).kind for t in range(shoprun.MAX_TAPS + 1)]
    assert kinds[:-1] == ["click"] * shoprun.MAX_TAPS and kinds[-1] == "stop"


def test_no_picture_or_no_game_window_stops():
    from e7ge import screen
    pytest.importorskip("cv2")
    world = World(Game([junk()]), open_=True)
    t = [0.0]

    def grab():
        raise screen.ScreenError("black picture")
    r = shoprun.ShopRun(["covenant"], 3, WorldInput(world), grab=grab, read=world.read, clock=lambda: t[0],
                        sleep=lambda s: t.__setitem__(0, t[0] + s), game=world, read_way=world.way)
    r.run()
    assert r.status()["state"] == "stopped" and "no picture" in r.status()["message"]
    world = World(Game([junk()]))
    r = shoprun.ShopRun(["covenant"], 3, WorldInput(world), grab=grab, read=world.read, clock=lambda: t[0],
                        sleep=lambda s: t.__setitem__(0, t[0] + s), game=world, start_game=lambda: None)
    r.run()
    assert r.status()["state"] == "stopped" and "didn't open" in r.status()["message"]


def test_server_passes_the_game_so_a_closed_one_is_started(save_file):
    pytest.importorskip("cv2")
    from e7ge.server import AppState
    state = AppState(save_file)
    state.make_helper = lambda: None
    world = World(Game([junk((0, COV))]))
    world.screen = "shop"
    st = state.shop_start(["covenant"], 3, grab=lambda: (32, 18, bytes(32 * 18 * 4)), read=world.read,
                          inp=WorldInput(world), game=world)
    state.shop._thread.join(20)
    assert state.shop._way is not None and state.shop_status()["state"] == "finished"


def test_read_way_finds_the_known_screens(monkeypatch):
    np = pytest.importorskip("numpy")
    from e7ge.reader import ocr
    img = np.full((840, 1493, 3), 60, dtype="uint8")
    said = []
    monkeypatch.setattr(ocr, "read_level", lambda im, scales=(): [
        ocr.Line(t, tuple(ocr.Word(part, x, y, 80, 20) for part in t.split())) for t, x, y in said])
    said[:] = [("Repair Resources", 1250, 40), ("Tap to Start", 700, 685)]
    assert shoprun.read_way(img, {})["what"] == "title"
    said[:] = [("Burning Passion Pack 2", 500, 590), ("€3,49", 520, 640), ("X Tap to close", 700, 802)]
    w = shoprun.read_way(img, {})
    assert w["what"] == "close-popup" and w["tap"] == [740, 812] and not w["quiet"]
    said[:] = [("Burning Passion Pack 2", 500, 590), ("€3,49", 520, 640), ("X Tap to dose", 700, 802)]
    assert shoprun.read_way(img, {})["tap"] == [740, 812]  # misread
    said[:] = [("Burning Passion Pack 2", 500, 590), ("€3,49", 520, 640)]
    w = shoprun.read_way(img, {})
    assert w["tap"] is None and not w["quiet"]
    # a line that runs on into a price: the tap stays on its own words
    words = [ocr.Word(t, x, 802, 40, 20) for t, x in (("€3,49", 100), ("Tap", 700), ("to", 750), ("close", 800))]
    with monkeypatch.context() as m:
        m.setattr(ocr, "read_level", lambda im, scales=(): [ocr.Line("€3,49 Tap to close", tuple(words))])
        assert shoprun.read_way(img, {})["tap"] == [770, 812]
        m.setattr(ocr, "read_level", lambda im, scales=(): [])
        assert shoprun.read_way(img, {})["quiet"]
        m.setattr(ocr, "read_level", lambda im, scales=(): None)  # tilted: not the same as no text
        assert not shoprun.read_way(img, {})["quiet"]
    said[:] = [("Meruin's Check-In Reward", 200, 60), ("Confirm purchase", 1210, 763)]
    assert shoprun.read_way(img, {})["tap"] is None
    said[1:] = [("Confirm 3,49", 1210, 763)]
    assert shoprun.read_way(img, {})["tap"] is None
    said[:] = [("Repair Resources", 1250, 40), ("Tap to", 700, 685)]
    assert shoprun.read_way(img, {})["loading"]
    said[:] = [("Verifying patch version", 600, 700)]
    assert shoprun.read_way(img, {})["loading"]
    said[:] = [("Meruin's Check-In Reward", 200, 60), ("Confirm", 1210, 763)]
    assert shoprun.read_way(img, {})["what"] == "check-in"
    said[:] = [("Secret Shop", 20, 413), ("Shop", 1380, 600)]
    w = shoprun.read_way(img, {})
    assert w["tap"] is None and not w["lobby"]  # no menu button in the picture: not the lobby
    from e7ge.reader import navigate
    monkeypatch.setattr(navigate, "menu_icon", lambda im, sc: "menu")
    for text in ("Secret Shop,", "Sécrgt Shop", "Sécret Shop"):  # as Windows read it live, 2026-12-24
        said[:] = [("Shop", 1380, 600), ("Sanctuary", 20, 234), (text, 20, 413)]
        assert shoprun.read_way(img, {})["shopAt"] == [60, 423]
    said[:] = [("Shop", 20, 413), ("Secret Shop", 1380, 600)]
    assert shoprun.read_way(img, {})["shopAt"] is None
    # a black picture is the game loading: never Esc, never a tap, however long
    black = {"width": 1493, "height": 840, "dialog": None, "way": shoprun.read_way(img * 0, {})}
    way = shoprun.Way()
    assert {shoprun.way_step(black, way, float(t)).kind for t in range(60)} == {"wait"}


def test_ocr_reading_taken_as_tilted_is_never_used(monkeypatch):
    from e7ge.reader import ocr
    angles = {1.0: -15.4, 1.5: 24.4, 2.0: 0.0}

    async def recognize(img, scale):
        return [ocr.Line(f"at {scale}", (ocr.Word("x", 0, 0, 1, 1),))], angles[scale]
    monkeypatch.setattr(ocr, "_recognize", recognize)
    assert [x.text for x in ocr.read_level(None, scales=(1.5, 1.0, 2.0))] == ["at 2.0"]
    angles[2.0] = 3.0
    assert ocr.read_level(None, scales=(1.5, 1.0, 2.0)) is None


def test_stove_windows_opening_at_any_moment_never_stop_or_get_clicked():
    """Live 2026-12-24: one opened between the look and the click in the lobby and stopped the run."""
    for when in range(1, 60, 3):
        world = World(Game([junk((0, COV))]))
        count, real = [0], world.read

        def read(img=None):
            count[0] += 1
            if count[0] in (when, when + 4):
                world.stove = 1
            return real(img)
        world.read = read
        r, _ = run_world(world)
        s = r.status()
        assert s["state"] == "finished", (when, s["message"], s["error"])
        assert s["bought"] == {"covenant": 2} and s["refreshes"] == 1, when


def test_a_stove_window_that_never_closes_stops():
    world = World(Game([junk()]), open_=True)
    world.close_stove = lambda how="", only=None: [1]
    r, inp = run_world(world)
    assert r.status()["state"] == "stopped" and "STOVE" in r.status()["message"] and inp.clicks == 0


def test_another_window_in_front_still_stops():
    from e7ge.inputs import Stopped
    world = World(Game([junk()]), open_=True)
    world.click = lambda x, y: (_ for _ in ()).throw(Stopped("not_in_front"))
    r, _ = run_world(world)
    assert r.status()["stoppedBy"] == "game" and r.status()["canResume"]


def test_stove_windows_before_every_click_are_no_failed_clicks():
    way_clicks = shoprun.MAX_SAME + 2
    world = World(Game([junk()]), open_=True)
    world.screen, left = "lobby", [way_clicks]
    real = world.way

    def way(img, reading):  # one opens right after each look: the click is skipped
        if left[0]:
            left[0], world.stove = left[0] - 1, 1
        return real(img, reading)
    world.way = way
    r, _ = run_world(world)
    assert r.status()["state"] == "finished", r.status()["message"]


@pytest.mark.parametrize("who", ["f12", "mouse"])
def test_a_user_stop_while_a_stove_window_closes_stands(who, monkeypatch):
    """With the real input layer: a short F12 or a mouse move while the ad has the front and closes."""
    import time

    from e7ge.inputs import FakeBackend, Input
    pytest.importorskip("cv2")
    monkeypatch.setattr(shoprun, "STOVE_OPEN", 0.2)
    monkeypatch.setattr(shoprun, "HANDS_OFF", 0.2)
    fake, world = FakeBackend(cursor=(500, 300)), World(Game([junk()]), open_=True)
    world.screen, closed = "shop", []
    inp = Input(fake, dry_run=False)

    def close(how="", only=None):
        if not inp._running or closed:
            return []
        if fake.front:  # it opens and takes the front, seen on the next look
            fake.front = False
            return []
        if how:
            closed.append(1)
        return [1]

    def sleep(s):
        if closed and not fake.front:
            if who == "f12":
                fake.stop_down = True
            else:
                fake.cursor_pos = (800, 300)
            time.sleep(0.1)
            fake.stop_down, fake.front = False, True
            return
        time.sleep(min(s, 0.005))
    r = shoprun.ShopRun(["covenant"], 3, inp, grab=lambda: (32, 18, bytes(32 * 18 * 4)), read=world.read,
                        sleep=sleep, game=world, read_way=world.way, close_popups=close)
    r.run()
    inp.end()
    assert closed and r.status()["stoppedBy"] == "user", r.status()["message"]
    assert not [e for e in fake.events if e[0] in ("down", "key")]


def test_a_new_ad_is_not_closed_as_the_last_one_that_stayed():
    pytest.importorskip("cv2")
    world, t, open_, calls = World(Game([junk()]), open_=True), [0.0], [[1]], []
    world.screen = "lobby"

    def ads(how="", only=None):
        now = open_[0]
        if how:
            calls.append((how, now[:]))
            open_[0] = [2] if now == [1] else []  # the second opens as the first goes
        return now
    r = shoprun.ShopRun(["covenant"], 3, WorldInput(world), grab=lambda: (32, 18, bytes(32 * 18 * 4)),
                        read=world.read, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s), game=world,
                        read_way=world.way, close_popups=ads)
    r.run()
    assert calls == [("x", [1]), ("x", [2])] and r.status()["state"] == "finished"


@pytest.mark.parametrize("x_works", [True, False])
def test_an_ad_is_closed_with_its_own_x(x_works):
    """Live 2026-12-24: closed with WM_CLOSE the lobby ignored every click after, with the ✕ it didn't."""
    pytest.importorskip("cv2")
    world, t, seen = World(Game([junk()]), open_=True), [0.0], []

    def ads(how="", only=None):
        if world.stove and how:
            seen.append((how, t[0]))
        return World.close_stove(world, "" if how == "x" and not x_works else how)
    world.screen, world.stove = "lobby", 1
    r = shoprun.ShopRun(["covenant"], 3, WorldInput(world), grab=lambda: (32, 18, bytes(32 * 18 * 4)),
                        read=world.read, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s), game=world,
                        read_way=world.way, close_popups=ads)
    r.run()
    assert r.status()["state"] == "finished", r.status()["message"]
    assert [how for how, _ in seen] == ["x"] + ["close"] * (not x_works) and seen[0][1] >= shoprun.STOVE_OPEN


def test_close_stove_presses_the_x_or_closes_only_visible_ads(monkeypatch):
    import ctypes
    import sys
    from ctypes import wintypes
    from types import SimpleNamespace

    from e7ge import screen
    windows = {1: ("StovePanelMain", True), 2: ("StovePanelMain", False), 3: ("StovePanelMain", True),
               4: ("StovePanelClose", True), 5: ("StovePanelClose", False)}
    posted = []

    def find(parent, after, cls, title):
        if parent:
            return {4: 40}[parent] if cls == "Button" else None
        assert title == {"StovePanelMain": "STOVE", "StovePanelClose": None}[cls]
        return next((h for h, (c, _) in windows.items() if h > (after or 0) and c == cls), None)
    user32 = SimpleNamespace(FindWindowExW=find, IsWindowVisible=lambda h: windows[h][1],
                             PostMessageW=lambda *a: posted.append(a))
    monkeypatch.setattr(screen, "_win32", lambda: (ctypes, wintypes, user32, None))
    monkeypatch.setattr(sys, "platform", "win32")
    assert screen.close_stove() == [1, 3] and not posted
    assert screen.close_stove("x") == [1, 3]
    assert posted == [(40, 0x00F5, 0, 0)]  # only the button in the ✕'s window, never one in the ad
    posted.clear()
    assert screen.close_stove("close", {3, 9}) == [1, 3] and posted == [(3, 0x0010, 0, 0)]


def test_a_run_brings_the_game_forward_itself():
    """Started from the phone nobody is at the PC to click on the game."""
    from e7ge.inputs import Stopped
    world = World(None)
    inp, fronted = FakeInput(world), []
    inp.stopped = Stopped("not_in_front")
    inp.forget_front = lambda: None

    def to_front():
        fronted.append(1)
        inp.stopped = None
        return True
    world.to_front = to_front
    t = [0.0]
    r = shoprun.ShopRun(["covenant"], 3, inp, grab=lambda: None, read=lambda img: None, game=world, clock=lambda: t[0],
                        sleep=lambda s: t.__setitem__(0, t[0] + s))
    r._wait_for_game()
    assert fronted == [1] and r.status()["message"].startswith("Hands off")


def test_the_window_is_fitted_once_it_shows():
    """The game's window can exist before it can be seen: the fit is asked again until it takes."""
    t, asked = [0.0], []

    class Game:
        def running(self): return bool(t[0])
        def to_front(self): return True

    def fit():
        asked.append(t[0])
        return {} if len(asked) == 3 else None
    run = shoprun.ShopRun([], 3, None, clock=lambda: t[0],
                          sleep=lambda s: t.__setitem__(0, t[0] + s), game=Game(),
                          start_game=lambda: None, fit=fit)
    run._open_game()
    assert len(asked) == 3
