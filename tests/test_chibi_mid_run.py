"""Chibi settings changed while a run goes (Henwei, 2026-12-11: a pack picked mid-run only showed once the run
was stopped): another pack or size swaps the figure where it stands, speed and dash count from the next step,
Normal mouse closes the chibi and gives the arrow back, Animated opens it."""

import json
import shutil
import threading
import urllib.request

import pytest

from e7ge import appdata, cursor
from e7ge.chibi import helper, pack
from e7ge.chibi.helper import RunHelper
from e7ge.chibi.player import ChibiScene
from e7ge.server import make_server
from test_chibi_engine import Clock


class Cursors:
    def __init__(self):
        self.calls = []

    def hide(self):
        self.calls.append("hide")

    def restore(self):
        self.calls.append("restore")


@pytest.fixture(autouse=True)
def fake_cursor():
    fake = Cursors()
    cursor.use(fake)
    yield fake
    cursor.use(None)


def _install(ident="peira-test"):
    folder = pack.packs_dir() / ident
    shutil.copytree(pack.BUILTIN, folder)
    info = json.loads((folder / "pack.json").read_text())
    info["name"] = "Peira (test)"
    (folder / "pack.json").write_text(json.dumps(info))
    return folder


class Overlay:
    """The overlay without a window: a real scene and player."""

    def __init__(self, cfg, clock):
        chosen, self.pack_problem = helper._pack(cfg["pack"])
        self.scene = ChibiScene(helper.make_player(chosen, cfg, 1493, 840, clock=clock))
        self.closed, self.error, self.frames = False, None, 1
        self._stop = threading.Event()

    def go(self, x, y, kind):
        return self.scene.go(x, y, kind)

    def close(self):
        self.closed = True
        self._stop.set()

    def status(self):
        return {"frames": self.frames}


def _helper(**cfg):
    clock = Clock()
    made = []

    def remake(c):
        def make():
            made.append(Overlay(c, clock))
            return made[-1]
        return make

    cfg = helper.settings_of({"chibi": {"on": True, **cfg}})
    h = RunHelper(remake(cfg), on=cfg["on"], cfg=cfg, remake=remake, clock=clock, worker=lambda fn: fn(),
                  later=lambda s, fn: fn(), spawn=lambda fn: None)
    return h, made, clock


def test_another_pack_picked_mid_run_takes_over_where_the_figure_stands():
    _install()
    h, made, clock = _helper()
    with h.session():
        h.go(400, 300, "tap")
        clock.t += 5
        old = made[0].scene.player
        tip = old.tip()
        assert old.pack.id == "stickman"
        h.apply({**h.cfg, "pack": "peira-test"})
        new = made[0].scene.player
        assert new is not old and new.pack.id == "peira-test" and h.pack == "peira-test"
        assert new.tip() == pytest.approx(tip, abs=1)  # no jump
        assert len(made) == 1 and not made[0].closed  # the same window
        h.go(900, 500, "pick")  # the next steps are the new figure's
        assert made[0].scene.status()["pack"] == "peira-test"
    assert h.status()["error"] is None


def test_size_swaps_the_figure_and_speed_and_dash_count_from_the_next_step():
    h, made, clock = _helper()
    with h.session():
        h.go(400, 300, "tap")
        clock.t += 5
        player = made[0].scene.player
        h.apply({**h.cfg, "speed": 2.0, "dashAt": 0.5})
        assert made[0].scene.player is player and player.speed == 2.0 and player.dash_at == 0.5
        h.apply({**h.cfg, "dashAt": None})
        assert player.dash_at == player.pack.dash_at  # back to the figure's own
        h.apply({**h.cfg, "size": 1.5})
        bigger = made[0].scene.player
        assert bigger is not player and bigger.size == 1.5 and bigger.speed == 2.0
        assert bigger.tip() == pytest.approx(player.tip(), abs=1)


def test_normal_mouse_mid_run_gives_the_arrow_back_and_animated_brings_the_chibi_back(fake_cursor):
    h, made, clock = _helper()
    with h.session():
        h.active(True, at=(100, 100))
        assert cursor.hidden()
        h.apply({**h.cfg, "on": False})
        assert made[0].closed and h.overlay is None and not cursor.hidden()
        assert h.go(10, 10, "tap") == 0.0  # the clicks go on without waiting for a figure
        assert h.status()["on"] is False
        h.apply({**h.cfg, "on": True, "size": 1.25})
        assert len(made) == 2 and h.overlay is made[1] and made[1].scene.player.size == 1.25
        h.go(200, 200, "tap")
        assert cursor.hidden()  # the app still has the mouse: hidden again once the chibi is there
    assert not cursor.hidden() and made[1].closed


def test_a_run_started_with_the_normal_mouse_can_be_switched_to_animated():
    h, made, clock = _helper(on=False)
    with h.session():
        assert h.overlay is None and made == []
        h.apply({**h.cfg, "on": True})
        assert h.overlay is made[0]
        assert h.go(300, 300, "tap") > 0
    assert made[0].closed


def test_settings_changed_between_runs_are_the_next_runs():
    h, made, clock = _helper()
    with h.session():
        pass
    h.apply({**h.cfg, "size": 2.0})  # a stopped run: nothing on screen to change
    assert len(made) == 1
    with h.session():  # Resume
        assert made[1].scene.player.size == 2.0
    h.apply({**h.cfg, "on": False})
    with h.session():
        assert h.overlay is None and len(made) == 2


def test_the_cheer_after_a_finished_run_changes_too_and_normal_ends_it(fake_cursor):
    _install()
    h, made, clock = _helper()
    h._mouse = lambda: (5, 5)
    with h.session():
        h.active(True, at=(100, 100))
        h.mood("cheer")
    assert h.holding and h._lingering is made[0] and cursor.hidden()
    h.apply({**h.cfg, "pack": "peira-test"})
    player = made[0].scene.player
    assert player.pack.id == "peira-test" and player.pose().anim == "cheer"  # still cheering
    h.apply({**h.cfg, "on": False})
    h._hold(made[0], (5, 5), helper._run_count())  # the cheer's watcher: it sees Normal and stops
    assert not h.holding and made[0].closed and not cursor.hidden()


def test_quick_changes_end_on_the_last_one():
    queued = []
    h, made, clock = _helper()
    h._worker = queued.append  # the thread starts later
    with h.session():
        h.apply({**h.cfg, "size": 1.5})
        h.apply({**h.cfg, "size": 2.0})
        assert len(queued) == 1  # one thread, the latest settings
        queued[0]()
        assert made[0].scene.player.size == 2.0
        h.apply({**h.cfg, "speed": 3.0})
        assert len(queued) == 2


def test_a_broken_pack_picked_mid_run_falls_back_and_says_why():
    folder = _install()
    (folder / "pack.json").write_text("{")
    h, made, clock = _helper()
    with h.session():
        h.go(400, 300, "tap")
        h.apply({**h.cfg, "pack": "peira-test"})
        assert made[0].scene.player.pack.id == "stickman" and h.status()["error"]


def test_the_settings_page_reaches_the_running_runs_chibi(save_file):
    srv = make_server(save_file, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        got = []

        class Run:
            helper = type("H", (), {"apply": lambda self, cfg: got.append(cfg), "on": True,
                                    "status": lambda self: {"on": True}})()

        srv.state.equipper = Run()
        srv.state.fleet = Run()
        srv.state.fleet.helper = srv.state.equipper.helper  # a several-heroes run shares it: told once
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        req = urllib.request.Request(base + "/api/settings", data=json.dumps({"chibi": {"pack": "peira", "on": True}}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            r.read()
        assert len(got) == 1 and got[0]["pack"] == "peira" and got[0]["on"] is True
        assert appdata.load_settings()["chibi"]["pack"] == "peira"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_run_gets_a_helper_even_with_the_normal_mouse():
    h = helper.for_run({})
    assert isinstance(h, RunHelper) and h.on is False
    assert helper.from_settings({}) is None  # the app's one-off clicks: none


def test_a_figure_swapped_mid_trip_goes_on_to_the_same_spot():
    _install()
    h, made, clock = _helper()
    with h.session():
        h.go(100, 300, "tap")
        clock.t += 5
        h.go(1200, 300, "pick")  # a long trip, just started
        clock.t += 0.05
        old = made[0].scene.player
        h.apply({**h.cfg, "pack": "peira-test"})
        new = made[0].scene.player
        clock.t += 5
        assert new.pack.id == "peira-test" and new.tip() == pytest.approx(old.tip(), abs=1)  # where the old one ends
        assert abs(new.tip()[0] - 1200) < 100


def test_speed_on_a_pack_that_fell_back_doesnt_swap_the_figure():
    folder = _install()
    (folder / "pack.json").write_text("{")
    h, made, clock = _helper(pack="peira-test")
    with h.session():
        h.go(400, 300, "tap")
        player = made[0].scene.player
        h.apply({**h.cfg, "speed": 2.0})
        assert made[0].scene.player is player and player.speed == 2.0 and h.status()["error"]


def test_a_swapped_figure_is_always_drawn_again():
    _install()
    h, made, clock = _helper()
    with h.session():
        h.go(400, 300, "tap")
        clock.t += 5
        before = made[0].scene.picture(1493, 840, clock.t)[0]
        h.apply({**h.cfg, "pack": "peira-test"})  # the same frames: only the figure differs
        assert made[0].scene.picture(1493, 840, clock.t)[0] != before


def test_a_figure_swapped_during_a_mood_plays_that_mood():
    _install()
    h, made, clock = _helper()
    with h.session():
        h.go(400, 300, "tap")
        clock.t += 5
        h.mood("confused")
        clock.t += 0.05
        h.apply({**h.cfg, "pack": "peira-test"})
        assert made[0].scene.player.pose().anim == "confused"
