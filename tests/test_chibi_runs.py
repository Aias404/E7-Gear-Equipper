"""The chibi helper in runs (phase 4): click kinds, moods, Guide me's pointing, the overlay's life in a run,
the real arrow hidden while the app has the mouse and always given back, and the settings."""

import json
import shutil
import zipfile
from contextlib import contextmanager

import pytest

from e7ge import appdata, cursor
from e7ge.chibi import helper, impact, pack
from e7ge.chibi.helper import RunHelper
from e7ge.chibi.pack import PackError
from e7ge.chibi.player import Player
from e7ge.desktop import RunGuard
from e7ge.inputs import FakeBackend, Input
from e7ge.reader import equip, gearlist, navigate
from test_chibi_engine import Clock, _copy_placeholder, _edit, _zip
from test_desktop import FakeApi
from test_equip import FakeGame, _equipper, setup  # noqa: F401  (fixture)
from test_navigate import SIG, NavGame, _fleet, _sig
from test_one_change import PickGame, plan  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch):
    monkeypatch.setattr(equip, "HANDS_OFF", 0.0)


@pytest.fixture(autouse=True)
def fake_cursor():
    fake = FakeCursors()
    cursor.use(fake)
    yield fake
    cursor.use(None)


class FakeCursors:
    def __init__(self):
        self.calls, self.fail = [], False

    def hide(self):
        self.calls.append("hide")
        if self.fail:
            raise OSError("refused")

    def restore(self):
        self.calls.append("restore")


def _moods(h):
    """The moods asked for, without the "the screen holds still" calls."""
    return [m for m in h.moods if m != "still"]


class FakeHelper:
    """What the loops talk to; records it all."""

    def __init__(self):
        self.moods, self.points, self.depth, self.opened = [], [], 0, 0
        self.stills = 0

    @contextmanager
    def session(self):
        self.depth += 1
        self.opened += self.depth == 1
        try:
            yield self
        finally:
            self.depth -= 1

    def mood(self, name):
        self.moods.append(name)

    def point(self, x, y):
        self.points.append((x, y))

    def still(self):
        self.stills += 1
        self.moods.append("still")  # in order with the moods

    def status(self):
        return {"on": True}


# --- the equip loop ---

def test_each_click_of_a_hero_run_says_what_it_is_for(plan):
    items, targets, ctx = plan
    game = PickGame(items, targets)
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    e.helper = h = FakeHelper()
    e.run()
    assert e.status()["state"] == "finished"
    kinds = set(inp.kinds)
    assert {"tab", "item", "change", "dialog"} <= kinds and kinds <= {"tab", "sort", "item", "change", "dialog", "button"}
    clicks = [c for c in inp.log if c[0] == "click"]
    assert inp.kinds.count("item") == 2  # the weapon and the helmet
    assert inp.kinds[clicks.index(("click", *equip.CHANGE_AT))] == "change"
    assert "think" not in _moods(h) and "idle" in _moods(h) and _moods(h)[-1] == "cheer"  # idle while it reads
    assert h.opened == 1 and h.depth == 0
    # every look tells the chibi once the picture holds still (a scroll's pull pauses then), after its idle
    assert h.stills >= 3 and h.moods.index("idle") < h.moods.index("still")


def test_the_chibi_thinks_only_when_a_reading_has_to_be_looked_at_again(setup, monkeypatch):  # noqa: F811
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    real, calls = equip.next_step, []

    def next_step(*args, **kw):  # the tab can't be read twice, then all goes well
        calls.append(1)
        if len(calls) <= 2:
            return equip.Step("wait", "Couldn't tell which tab is open.", "read-tab")
        return real(*args, **kw)

    monkeypatch.setattr(equip, "next_step", next_step)
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    e, inp = _equipper(game, ctx)
    e.helper = h = FakeHelper()
    e.run()
    # look (idle), wait once (idle), look (idle), the same wait again (think), look (think), then idle again
    assert _moods(h)[:6] == ["idle", "idle", "idle", "think", "think", "idle"]
    assert _moods(h).count("think") == 2


def test_click_kind_follows_the_step():
    S = equip.Step
    assert equip.click_kind(S("click", "", "item:123")) == "item"
    assert equip.click_kind(S("change", "", "change")) == "change"
    assert equip.click_kind(S("confirm", "", "confirm")) == "dialog"
    assert equip.click_kind(S("click", "", "tab:Weapon")) == "tab"
    assert equip.click_kind(S("click", "", "sort:open")) == "sort"
    assert equip.click_kind(S("click", "", "sort:Speed")) == "sort"
    assert equip.click_kind(S("click", "", "something")) == "button"
    for kind in ("item", "change", "dialog", "tab", "sort", "button"):  # every one is a click the chibi knows
        assert kind in impact.BODY


def test_a_check_stop_looks_confused_and_a_user_stop_doesnt(setup):  # noqa: F811
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    game.click = lambda x, y, kind="click": None  # the game ignores clicks: stops after 3 tries
    e, inp = _equipper(game, ctx)
    e.helper = h = FakeHelper()
    e.run()
    assert e.status()["stoppedBy"] == "check" and _moods(h)[-1] == "confused"
    e, inp = _equipper(FakeGame(items, target), ctx)
    e.helper = h = FakeHelper()
    e.stop()
    e.run()
    assert "confused" not in _moods(h) and h.depth == 0


def test_guide_me_points_at_each_step(setup, monkeypatch):  # noqa: F811
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    e, _ = _equipper(game, ctx, mode="guide")
    e.helper = h = FakeHelper()
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    e.run()
    step = e.status()["log"][-1]
    assert h.points == [(step["x"], step["y"])] and step["what"] == "tab:Weapon"
    assert "think" not in _moods(h)  # pointing isn't cut off by thinking while it waits


# --- several heroes ---

def test_a_several_heroes_run_taps_types_and_shares_one_session():
    heroes = [("Aki", "a1", SIG)] + [(f"Filler {n}", f"f{n}", SIG) for n in range(5)] + [
        ("Ran", "r1", SIG), ("Zio", "z1", _sig(Weapon=("Epic", "speed")))]
    game = NavGame(heroes, at=0)  # the heroes are off the first screen: the app searches for them
    fleet, inp = _fleet(game, ["u:r1", "u:z1"])
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished"
    typed = [k for k in inp.kinds if isinstance(k, tuple)]
    assert typed and all(at is not None for _, at in typed)  # the chibi types at the search box
    assert {k for k in inp.kinds if not isinstance(k, tuple)} <= {"button", "go", "back", "card", "menu", "tab", "sort",
                                                                  "item", "change", "dialog"}
    assert {"button", "go", "back"} <= set(inp.kinds)
    assert "think" not in _moods(h) and "idle" in _moods(h) and h.opened == 1 and h.depth == 0
    assert _moods(h)[-1] == "cheer"  # the run's own end
    assert h.stills >= 3  # the way to each hero's looks too


def test_the_way_to_a_hero_gives_each_kind_of_button_its_own_click():
    heroes = [("Aki", "a1", SIG)] + [(f"Filler {n}", f"f{n}", SIG) for n in range(5)] + [("Ran", "r1", SIG)]
    game = NavGame(heroes, at=0)
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.helper = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished"
    kind = {c[1:]: k for c, k in zip([c for c in inp.log if c[0] in ("click", "type")], inp.kinds) if c[0] == "click"}
    assert kind[navigate.MANAGE_AT] == "go" and kind[navigate.GO_AT] == "go" and kind[navigate.BACK_AT] == "back"
    for at in (navigate.SEARCH_AT, navigate.CLEAR_AT, navigate.INPUT_AT):
        assert kind[at] == "button"


def test_nav_click_kinds():
    step = navigate.Step
    want = {"manage": "go", "search:go": "go", "back": "back", "card:0": "card", "card-walk:1": "card",
            "lobby:menu": "menu", "menu:hero": "menu", "page:gear": "menu"}
    for what in ("lobby:wake", "search:open", "search:cancel", "search:clear", "search:type", "filter:open",
                 "filter:Element", "filter:close"):
        want[what] = "button"
    for what, kind in want.items():
        assert navigate.click_kind(step("click", "", what)) == kind, what
        assert kind in impact.BODY


def test_a_several_heroes_run_cheers_at_its_end_when_any_hero_got_its_gear():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG)]
    game = NavGame(heroes, at=0)
    fleet, inp = _fleet(game, ["u:r1", "u:z1"], failing={"u:z1"})  # the last hero fails, the first is done
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished" and _moods(h)[-1] == "cheer"


def test_a_several_heroes_run_where_no_hero_got_its_gear_ends_confused():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG)]
    game = NavGame(heroes, at=0)
    fleet, inp = _fleet(game, ["u:r1"], failing={"u:r1"})
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished" and _moods(h)[-1] == "confused"


def test_a_several_heroes_run_thinks_when_a_reading_fails_twice(monkeypatch):
    heroes = [("Aki", "a1", SIG)] + [(f"Filler {n}", f"f{n}", SIG) for n in range(5)] + [("Ran", "r1", SIG)]
    game = NavGame(heroes, at=0)
    real, calls = navigate.nav_step, []

    def nav_step(shown, goal):  # the hero's name can't be read twice, then all goes well
        calls.append(1)
        if len(calls) <= 2:
            return navigate.Step("wait", "Couldn't read the hero's name yet.", "read-name")
        return real(shown, goal)

    monkeypatch.setattr(navigate, "nav_step", nav_step)
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished"
    assert _moods(h)[:6] == ["idle", "idle", "idle", "think", "think", "idle"]
    assert _moods(h).count("think") == 2


def test_a_several_heroes_run_thinks_from_the_second_look_at_an_unknown_screen(monkeypatch):
    heroes = [("Aki", "a1", SIG)] + [(f"Filler {n}", f"f{n}", SIG) for n in range(5)] + [("Ran", "r1", SIG)]
    game = NavGame(heroes, at=0)
    real, calls = navigate.nav_step, []

    def nav_step(shown, goal):  # a screen in between for two looks, then all goes well
        calls.append(1)
        if len(calls) <= 2:
            return navigate.Step("stop", "Not a screen I know.", "unknown")
        return real(shown, goal)

    monkeypatch.setattr(navigate, "nav_step", nav_step)
    monkeypatch.setattr(navigate, "UNKNOWN_PAUSE", 0.0)
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["state"] == "finished"
    assert _moods(h)[:6] == ["idle", "idle", "idle", "think", "think", "idle"]
    assert _moods(h).count("think") == 2


def test_three_failed_heroes_look_confused():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG), ("Kise", "k1", SIG)]
    game = NavGame(heroes, at=0)
    keys = ["u:r1", "u:z1", "u:k1"]
    fleet, inp = _fleet(game, keys, failing=set(keys))
    fleet.helper = h = FakeHelper()
    fleet.run()
    assert fleet.status()["stoppedBy"] == "check" and _moods(h)[-1] == "confused"


# --- the helper itself ---

class FakeScene:
    def __init__(self, busy=None):
        self.player = self
        self.busy_until, self.placed, self.moods, self.planned = busy, [], [], False
        self.width, self.height = 1000, 500

    def pose(self):
        return object() if self.planned else None

    def place(self, x, y):
        self.placed.append((x, y))
        self.planned = True

    def mood(self, name):
        self.moods.append(name)


class FakeOverlay:
    def __init__(self, scene=None):
        self.scene = scene or FakeScene()
        self.spots, self.closed, self.error, self.frames = [], False, None, 3

    def go(self, x, y, kind):
        self.spots.append((x, y, kind))
        return 0.25

    def close(self):
        self.closed = True

    def status(self):
        return {"frames": 3, "focusTaken": 0, "error": None, "excluded": True}


def _helper(overlay=None, fail=False, clock=None):
    made, later = [], []

    def make():
        if fail:
            raise RuntimeError("no window here")
        ov = overlay or FakeOverlay()
        made.append(ov)
        return ov

    h = RunHelper(make, clock=clock or (lambda: 10.0), later=lambda s, fn: later.append((s, fn)))
    return h, made, later


def test_the_overlay_opens_once_per_run_and_closes_at_its_end(fake_cursor):
    h, made, later = _helper()
    with h.session():
        with h.session():  # a hero inside a several-heroes run
            assert h.go(5, 6, "pick") == 0.25
        assert not made[0].closed
    assert made[0].closed and h.overlay is None and later == []
    with h.session():  # a resume opens a new one
        pass
    assert len(made) == 2


def test_the_arrow_is_hidden_only_while_the_app_has_the_mouse_and_the_chibi_is_there(fake_cursor):
    h, made, _ = _helper()
    h.active(True)
    assert fake_cursor.calls == []  # no overlay yet: keep the arrow
    with h.session():
        h.active(True, at=(40, 50))
        h.active(True, at=(1, 1))
        assert fake_cursor.calls == ["hide"] and cursor.hidden()
        assert made[0].scene.placed == [(40, 50)]  # it appears where the arrow was, once
        h.active(False)
        assert fake_cursor.calls == ["hide", "restore"] and not cursor.hidden()
        h.active(True)
    assert fake_cursor.calls == ["hide", "restore", "hide", "restore"]  # the end of the run gives it back


def test_the_arrow_stays_until_the_chibi_is_really_on_screen(fake_cursor):
    ov = FakeOverlay()
    ov.frames = 0
    h, _, _ = _helper(ov)
    with h.session():
        h.active(True)  # the arrow wasn't over the game: the chibi starts in the middle
        assert ov.scene.placed == [(500, 300)] and fake_cursor.calls == []
        ov.frames = 1
        h.go(10, 10, "tap")  # looked at again on every step
        assert fake_cursor.calls == ["hide"]
        ov.error = "drawing broke"
        h.mood("think")
        assert fake_cursor.calls == ["hide", "restore"] and not cursor.hidden()


def test_a_resume_while_the_last_chibi_lingers_never_shows_two():
    first = FakeOverlay(FakeScene(busy=11.0))
    h, made, later = _helper(first, clock=lambda: 10.0)
    with h.session():
        h.mood("cheer")
    assert not first.closed and later
    with h.session():  # Resume pressed right away
        assert first.closed
    later[0][1]()  # the old timer firing later does no harm
    assert first.closed


def test_the_pages_stop_gives_the_arrow_back_at_once_and_no_click_follows(setup, fake_cursor):  # noqa: F811
    items, ordered, target, ctx = setup
    h, _, _ = _helper()
    inp = Input(FakeBackend(cursor=(300, 300)), dry_run=False, watch=False, presenter=h, sleep=lambda t: None)
    e = equip.Equipper(lambda: ctx, mode="live", inp=inp)
    with h.session():
        inp.begin()
        assert cursor.hidden()
        e.stop()  # the page's Stop, while the run thread may be reading the screen
        assert not cursor.hidden()
        with pytest.raises(Exception, match="Stopped from the page"):
            inp.click(10, 10)


def test_a_run_goes_on_without_the_chibi_when_its_window_cant_be_made(fake_cursor):
    h, _, _ = _helper(fail=True)
    with h.session():
        assert h.go(1, 2, "tap") == 0.0
        h.active(True)
        h.mood("think")
        h.point(3, 4)
    assert fake_cursor.calls == [] and "no window" in h.status()["error"]


def test_a_last_cheer_plays_out_before_the_window_closes():
    ov = FakeOverlay(FakeScene(busy=11.0))  # the cheer ends a second from now
    h, _, later = _helper(ov, clock=lambda: 10.0)
    with h.session():
        h.mood("cheer")
    assert ov.scene.moods == ["cheer"] and not ov.closed
    assert later and abs(later[0][0] - 1.3) < 1e-9
    later[0][1]()
    assert ov.closed
    ov2 = FakeOverlay(FakeScene(busy=99.0))
    h, _, later = _helper(ov2, clock=lambda: 10.0)
    with h.session():
        pass
    assert later[0][0] == helper.LINGER  # never longer than that


def test_the_status_says_what_the_chibi_is_doing():
    h, _, _ = _helper()
    with h.session():
        st = h.status()
    assert st["shown"] and st["frames"] == 3 and st["focusTaken"] == 0 and not st["arrowHidden"]


# --- the arrow: hidden, and always given back ---

def test_hiding_leaves_a_marker_that_the_next_start_clears(fake_cursor):
    assert cursor.hide() and cursor.hidden()
    assert (appdata.data_dir() / cursor.MARKER).is_file()
    assert cursor.hide() and fake_cursor.calls == ["hide"]  # once
    assert cursor.restore() and not (appdata.data_dir() / cursor.MARKER).exists()
    assert not cursor.restore() and fake_cursor.calls == ["hide", "restore"]
    # a crash with the arrow hidden: the marker is still there at the next start
    appdata.write_json(cursor.MARKER, {"hidden": True})
    cursor.use(fake_cursor)  # a new process: it doesn't know it hid the arrow
    assert cursor.restore_leftover() and fake_cursor.calls[-1] == "restore"
    assert not (appdata.data_dir() / cursor.MARKER).exists() and not cursor.restore_leftover()


def test_a_refused_hide_puts_every_shape_back(fake_cursor):
    fake_cursor.fail = True
    assert not cursor.hide() and not cursor.hidden()
    assert fake_cursor.calls == ["hide", "restore"]


def test_the_input_layer_gives_the_arrow_back_on_a_stop(fake_cursor):
    h, _, _ = _helper()
    backend = FakeBackend(cursor=(300, 300))
    inp = Input(backend, dry_run=False, watch=False, presenter=h, sleep=lambda t: None)
    with h.session():
        inp.begin()
        assert cursor.hidden()
        inp.stop("stop_key")  # F12
        assert not cursor.hidden()
        inp.reset()
        inp.begin()
        assert cursor.hidden()
        inp.hand_over()  # the user's turn
        assert not cursor.hidden()
        inp.begin()
    assert not cursor.hidden() and fake_cursor.calls[-1] == "restore"


def test_the_window_guard_gives_the_arrow_back_while_no_run_goes():
    calls, status = [], {"running": True}
    guard = RunGuard(lambda: status, lambda: None, api=FakeApi(), idle=lambda: calls.append(1))
    guard.tick()
    assert calls == []
    status["running"] = False
    guard.tick()
    guard.tick()
    assert calls == [1, 1]


# --- settings ---

def test_chibi_settings_are_checked():
    assert helper.settings_of({}) == helper.DEFAULTS
    got = helper.settings_of({"chibi": {"on": True, "pack": "lone-wolf", "size": 9, "speed": 2, "dashAt": 0.5}})
    assert got == {"on": True, "pack": "lone-wolf", "size": 1.0, "speed": 2.0, "dashAt": 0.5, "impact": True}
    assert helper.settings_of({"chibi": {"on": "yes"}})["on"] is False
    settings = {"chibi": {"on": True, "speed": 2}}
    helper.update_settings(settings, {"size": 1.5, "bogus": 1})
    assert settings["chibi"]["on"] and settings["chibi"]["speed"] == 2.0 and settings["chibi"]["size"] == 1.5
    with pytest.raises(ValueError):
        helper.update_settings(settings, "on")
    assert helper.from_settings({}) is None
    assert isinstance(helper.from_settings({"chibi": {"on": True}}), RunHelper)


def test_server_keeps_the_chibi_settings_and_gives_runs_the_helper(save_file, monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time

    from e7ge.reader.equip import Equipper
    from e7ge.server import AppState
    from test_reader import _screen
    state = AppState(save_file)
    assert state.overview()["chibi"]["on"] is False
    settings = appdata.load_settings()
    helper.update_settings(settings, {"on": True, "speed": 1.5})
    appdata.save_settings(settings)
    assert state.overview()["chibi"] == {**helper.DEFAULTS, "on": True, "speed": 1.5}
    made = []
    state.make_helper = lambda: made.append(FakeHelper()) or made[-1]
    hero = next(h for h in state.overview()["heroes"] if h["name"] == "Ruele of Light")
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    pixels = bytes(1493 * 840 * 4)
    state.equip_start(hero["key"], "guide", grab=lambda: (1493, 840, pixels), read=lambda img: _screen([], slot="Ring"))
    for _ in range(100):
        if not state.equipper.running:
            break
        time.sleep(0.05)
    assert isinstance(state.equipper, Equipper) and state.equipper.helper is made[0]
    assert made[0].opened == 1 and made[0].points  # Guide me pointed at the tab to open
    assert state.equip_status()["chibi"] == {"on": True}


# --- phase 3 leftovers ---

def test_a_huge_size_is_rounded_down_to_the_limit():
    p = pack.load(None)[0]
    for scale in (2.4, 2.5, 2.52, 3.0):
        w, h = p.size_at(scale)
        assert max(w, h) <= pack.MAX_DRAWN
    assert p.drawn_scale(1.0) == 1.0


def test_walk_speed_follows_the_size_drawn_not_the_size_asked():
    p = pack.load(None)[0]
    clock = Clock()
    asked = Player(p, clock=clock, size=3.0)  # drawn at 2.5 (the limit)
    drawn = Player(p, clock=clock, size=p.drawn_scale(3.0))
    for pl in (asked, drawn):
        pl.place(100, 400)
    assert asked.go(900, 400, "tap") == pytest.approx(drawn.go(900, 400, "tap"))


def test_thinking_on_every_look_doesnt_restart_the_loop():
    p = pack.load(None)[0]
    clock = Clock()
    pl = Player(p, clock=clock)
    pl.place(300, 300)
    pl.mood("think")
    clock.t += 0.25
    frame = pl.pose().index
    pl.mood("think")
    assert pl.pose().index == frame and pl.pose().anim == "think"
    pl.mood("idle")
    pl.mood("idle")
    assert pl.pose().anim == "idle" and len(pl._segments) == 2


def test_a_new_import_keeps_the_old_pack_if_it_cant_go_in(tmp_path, monkeypatch):
    folder = _copy_placeholder(tmp_path / "src")
    _edit(folder, lambda i: i.update(name="Wolf"))
    packs = tmp_path / "packs"
    pack.install(_zip(tmp_path, folder), packs)
    import pathlib
    real = pathlib.Path.rename

    def rename(self, target):
        if self.name == ".importing":
            raise OSError("in use")
        return real(self, target)

    monkeypatch.setattr(pathlib.Path, "rename", rename)
    with pytest.raises(PackError, match="couldn't be put in place"):
        pack.install(_zip(tmp_path, folder, name="again.zip"), packs)
    monkeypatch.undo()
    assert pack.load("wolf", packs)[1] is None  # the old one is still there and works
    assert sorted(p.name for p in packs.iterdir()) == ["wolf"]
    pack.install(_zip(tmp_path, folder, name="third.zip"), packs)
    assert sorted(p.name for p in packs.iterdir()) == ["wolf"]  # nothing left aside


def test_a_damaged_lzma_zip_is_refused(tmp_path):
    folder = _copy_placeholder(tmp_path / "src")
    path = tmp_path / "lzma.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_LZMA) as z:
        for f in folder.iterdir():
            z.write(f, f.name)
    data = bytearray(path.read_bytes())
    start = data.index(b"idle.png") + 60
    data[start:start + 300] = bytes(range(256)) + bytes(44)
    path.write_bytes(bytes(data))
    with pytest.raises(PackError):
        pack.install(path, tmp_path / "packs")


# --- after a finished run: cheer on until the mouse moves (Henwei, 2026-12-09) ---

class Mouse:
    def __init__(self, pos=(500, 400)):
        self.pos, self.f12 = pos, False


def _holding_helper(mouse, steps):
    """A helper whose cheer-watcher runs right away; `steps(n)` changes the mouse on the n-th look."""
    n = [0]

    def sleep(t):
        n[0] += 1
        steps(n[0], mouse)

    made = []

    def make():
        ov = FakeOverlay(RepeatScene())
        made.append(ov)
        return ov

    h = RunHelper(make, clock=lambda: 10.0, later=lambda s, fn: fn(), mouse=lambda: mouse.pos,
                  f12=lambda: mouse.f12, spawn=lambda fn: fn(), sleep=sleep)
    return h, made, n


class RepeatScene(FakeScene):
    def __init__(self):
        super().__init__()
        self.repeated = []

    def repeat(self, name):
        self.repeated.append(name)


def _finished_run(h):
    with h.session():
        h.active(True, at=(40, 50))
        assert cursor.hidden()
        h.go(100, 100, "press")
        h.mood("cheer")


def test_a_finished_run_cheers_on_until_the_mouse_moves(fake_cursor):
    mouse = Mouse()
    seen = []

    def steps(n, m):
        seen.append((cursor.hidden(), bool(cursor._kept)))
        if n == 5:
            m.pos = (505, 400)  # the user takes the mouse
    h, made, n = _holding_helper(mouse, steps)
    _finished_run(h)
    assert made[0].scene.repeated == ["cheer"]
    assert seen[:4] == [(True, True)] * 4  # hidden and kept while it cheers (the guard leaves it alone)
    assert n[0] == 5 and not cursor.hidden() and not cursor._kept and made[0].closed and not h.holding


def test_f12_ends_the_cheer_too(fake_cursor):
    mouse = Mouse()
    h, made, n = _holding_helper(mouse, lambda k, m: setattr(m, "f12", k == 3))
    _finished_run(h)
    assert n[0] == 3 and not cursor.hidden() and made[0].closed


def test_only_a_finished_live_run_cheers_on(fake_cursor):
    mouse = Mouse()
    h, made, n = _holding_helper(mouse, lambda k, m: None)
    with h.session():  # a check stopped it: confused, then gone
        h.active(True, at=(40, 50))
        h.mood("cheer")
        h.go(1, 1, "tap")
        h.mood("confused")
    assert n[0] == 0 and not cursor.hidden() and made[0].scene.repeated == []
    with h.session():  # Guide me: the arrow was never hidden, so nothing to hold
        h.mood("cheer")
    assert n[0] == 0 and made[1].scene.repeated == []


def test_the_guard_leaves_a_cheering_chibis_arrow_alone(fake_cursor):
    cursor.hide("run")
    cursor.keep(True)
    assert not cursor.restore_unless_kept() and cursor.hidden()
    cursor.keep(False)
    assert cursor.restore_unless_kept() and not cursor.hidden()


def test_a_new_run_while_the_last_one_cheers_keeps_the_arrow_hidden(fake_cursor):
    first, second = object(), object()
    cursor.hide(first)  # still cheering
    cursor.hide(second)  # the next run took the mouse
    assert not cursor.restore_leftover()  # hidden by this app now: not a leftover
    assert not cursor.restore(first) and cursor.hidden()  # the cheer ends: the run still has it
    assert cursor.restore(second) and not cursor.hidden()
    cursor.hide(first)
    cursor.hide(second)
    assert cursor.restore() and not cursor.hidden()  # no owner: everything (exit, guard)


def test_repeat_plays_a_one_off_over_and_over_after_what_plays_now():
    p = pack.load(None)[0]
    clock = Clock()
    pl = Player(p, clock=clock)
    pl.place(300, 300)
    pl.mood("cheer")
    ends = pl.busy_until
    pl.repeat("cheer")
    pl.repeat("cheer")  # asked twice: still one
    cheer = p.animation("cheer")
    clock.t = ends + 0.01
    assert pl.pose().anim == "cheer" and pl.pose().index == 0
    clock.t = ends + 1.5 * cheer.frames / cheer.fps  # half way through its second time round
    assert pl.pose().anim == "cheer" and 0 < pl.pose().index < cheer.frames - 1
    assert len([s for s in pl._segments if s.loop]) == 1


def test_a_new_run_by_another_helper_ends_the_cheer():
    mouse = Mouse()
    later_run = []

    def steps(n, m):
        if n == 3:  # the next run starts (keyboard on the page: the mouse never moved)
            nxt = RunHelper(lambda: FakeOverlay(), later=lambda s, fn: fn())
            nxt.open()
            later_run.append(nxt)
    h, made, n = _holding_helper(mouse, steps)
    _finished_run(h)
    assert n[0] == 3 and made[0].closed and not h.holding and not cursor._kept
    later_run[0].close()
    assert not cursor.hidden()


def test_the_cheer_ends_when_the_chibi_is_no_longer_on_screen(fake_cursor):
    from e7ge.chibi import helper as helper_mod

    for broken in ("shown", "error"):
        mouse = Mouse()

        def steps(n, m, broken=broken):
            if n == 2:
                if broken == "shown":
                    made[-1].shown = False  # the game went behind another window: the overlay hides
                else:
                    made[-1].error = "drawing broke"
        h, made, n = _holding_helper(mouse, steps)
        _finished_run(h)
        assert n[0] == 1 + helper_mod.HOLD_UNSEEN and not cursor.hidden() and made[0].closed, broken


def test_the_arrow_comes_back_when_the_cheer_watch_breaks(fake_cursor):
    def bad_mouse(n, m):
        if n == 2:
            m.pos = "garbage"  # a look that raises
    h, made, n = _holding_helper(Mouse(), bad_mouse)
    _finished_run(h)
    assert not cursor.hidden() and not cursor._kept and made[0].closed

    h, made, n = _holding_helper(Mouse(), lambda k, m: None)
    h._spawn = lambda fn: (_ for _ in ()).throw(RuntimeError("no threads"))
    _finished_run(h)
    assert n[0] == 0 and not cursor.hidden() and not cursor._kept and made[0].closed

    mouse = Mouse()
    h, made, n = _holding_helper(mouse, lambda k, m: None)
    mouse.pos = None  # where the mouse is can't be told: no cheering on
    _finished_run(h)
    assert n[0] == 0 and not cursor.hidden() and not cursor._kept and made[0].closed


def test_keep_is_per_owner_and_hide_without_a_backend_keeps_no_owner(fake_cursor):
    a, b = object(), object()
    cursor.hide(a)
    cursor.keep(True, a)
    cursor.keep(True, b)
    cursor.keep(False, a)  # one cheer ended: the other still keeps it
    assert not cursor.restore_unless_kept() and cursor.hidden()
    cursor.keep(False, b)
    assert cursor.restore_unless_kept() and not cursor.hidden()
    cursor.use(None)
    import sys
    if sys.platform != "win32":
        assert not cursor.hide(a) and not cursor._owners


def test_a_cheer_asked_twice_in_a_row_plays_once():
    ov = FakeOverlay()
    h, _, _ = _helper(ov)
    with h.session():
        h.mood("cheer")  # the last hero's Equipper
        h.mood("cheer")  # then the several-heroes run's own end
        assert ov.scene.moods == ["cheer"]
        h.go(5, 5, "tap")
        h.mood("cheer")  # after a click it plays again
        assert ov.scene.moods == ["cheer", "cheer"]


# --- the app's other click in the game: Confirm when Reload closes the game ---

def test_reloads_confirm_click_shows_the_chibi(fake_cursor):
    pytest.importorskip("numpy")
    from e7ge.scanner import auto
    from test_auto import Game, _quit_dialog_picture

    class G(Game):
        def to_front(self):
            self.front = True

    ov, made = FakeOverlay(), []
    h, opened, later = _helper(ov)

    def make_input():
        made.append(Input(backend=FakeBackend(), dry_run=True, watch=False))
        return made[0]

    assert auto.confirm_quit(G(running=True), grab=_quit_dialog_picture, make_input=make_input,
                             make_helper=lambda: h) is True
    assert made[0].presenter is h and opened == [ov]
    assert ov.spots == [(896, ov.spots[0][1], "dialog")]
    assert h._depth == 0 and (ov.closed or later)  # the session ended with the click


def test_reloads_confirm_click_without_the_chibi_is_a_plain_click():
    pytest.importorskip("numpy")
    from e7ge.scanner import auto
    from test_auto import Game, _quit_dialog_picture

    class G(Game):
        def to_front(self):
            self.front = True

    made = []

    def make_input():
        made.append(Input(backend=FakeBackend(), dry_run=True, watch=False))
        return made[0]

    assert auto.confirm_quit(G(running=True), grab=_quit_dialog_picture, make_input=make_input,
                             make_helper=lambda: None) is True
    assert made[0].presenter is None
    assert [e["kind"] for e in made[0].log if e["action"] == "click"] == ["dialog"]
