"""The input layer, with a pretend game window (no real input is ever sent)."""

import threading
import time

import pytest

from e7ge import inputs
from e7ge.inputs import FakeBackend, Input, InputError, Stopped


class Clock:
    """Fake time: sleep moves the clock and can run something at a given moment."""

    def __init__(self):
        self.now, self.at = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s
        for when, fn in list(self.at):
            if self.now >= when:
                self.at.remove((when, fn))
                fn()


def _input(dry_run=False, **kw):
    clock = Clock()
    fake = FakeBackend(**kw)
    return Input(fake, dry_run=dry_run, sleep=clock.sleep, clock=clock, watch=False), fake, clock


def test_click_converts_to_screen_and_releases():
    inp, fake, _ = _input(origin=(-1920 + 300, 200))  # game on a monitor left of the main one
    with inp:
        inp.click(10, 20)
    assert fake.events == [("move", -1610, 220), ("down",), ("up",)]
    step = [e for e in inp.log if e["action"] == "click"][0]
    assert (step["x"], step["y"], step["screenX"], step["screenY"], step["dryRun"]) == (10, 20, -1610, 220, False)


def test_dry_run_sends_nothing_but_logs_every_step():
    inp, fake, _ = _input(dry_run=True)
    fake.front = False  # the browser is in front while you watch a dry run: fine
    with inp:
        inp.click(1, 2)
        inp.scroll(3, 4, 2)
        inp.drag(5, 6, 7, 8)
        inp.key("esc")
        fake.cursor_pos = (999, 999)  # your mouse doesn't matter in a dry run
        inp.move(9, 9)
    assert fake.events == []
    assert [e["action"] for e in inp.log] == ["begin", "click", "scroll", "drag", "key", "move", "end"]
    assert all(e["dryRun"] for e in inp.log)


def test_scroll_sends_one_notch_at_a_time():
    inp, fake, _ = _input()
    with inp:
        inp.scroll(0, 0, 2)
        inp.scroll(0, 0, -1)
    wheels = [e[1] for e in fake.events if e[0] == "wheel"]
    assert wheels == [-120, -120, 120]


def test_drag_moves_in_steps_and_releases():
    inp, fake, _ = _input(origin=(0, 0))
    with inp:
        inp.drag(100, 500, 100, 300, duration=0.1)
    assert fake.events[0] == ("move", 100, 500) and fake.events[1] == ("down",)
    moves = [e for e in fake.events if e[0] == "move"]
    assert moves[-1] == ("move", 100, 300) and len(moves) >= 3
    assert all(m[1] == 100 and 300 <= m[2] <= 500 for m in moves)
    assert fake.events[-1] == ("up",)


def test_outside_the_game_is_refused():
    inp, fake, _ = _input()
    with inp:
        for x, y in ((-1, 5), (1493, 5), (5, 840)):
            with pytest.raises(InputError) as e:
                inp.click(x, y)
            assert not isinstance(e.value, Stopped)
    assert fake.events == []


def test_only_allowed_keys():
    inp, fake, _ = _input()
    with inp:
        inp.key("Esc")
        with pytest.raises(InputError):
            inp.key("f4")
    assert fake.events == [("key", 0x1B)]


def test_stop_key_stops_and_stays_stopped():
    inp, fake, _ = _input()
    with inp:
        inp.click(1, 1)
        fake.stop_down = True
        with pytest.raises(Stopped) as e:
            inp.click(2, 2)
        assert e.value.reason == "stop_key"
        fake.stop_down = False
        with pytest.raises(Stopped):  # latched
            inp.check()
    assert inp.log[-1] == {**inp.log[-1], "action": "end", "stopped": "stop_key"}
    inp.begin()  # a new run starts clean
    inp.check()
    inp.end()


def test_moving_the_mouse_stops_a_live_run():
    inp, fake, _ = _input()
    with inp:
        inp.click(10, 10)
        fake.cursor_pos = (fake.cursor_pos[0] + inputs.MOUSE_SLACK, fake.cursor_pos[1])  # a jitter: fine
        inp.check()
        fake.cursor_pos = (fake.cursor_pos[0] + 20, fake.cursor_pos[1])
        with pytest.raises(Stopped) as e:
            inp.click(20, 20)
    assert e.value.reason == "mouse_moved" and "60 px" in str(e.value)
    assert fake.events.count(("down",)) == 1
    # resuming: reset() forgets the stop, and the mouse where the user left it doesn't count
    inp.reset()
    assert inp.stopped is None
    inp.check()
    inp.begin()
    inp.click(30, 30)
    inp.end()


def test_a_nudged_mouse_is_put_back_before_the_press():
    """Live 2026-12-26: a shop run stopped on a mouse nobody had touched."""
    inp, fake, clock = _input()
    with inp:
        clock.at.append((clock.now + inp.pause / 2, lambda: setattr(fake, "cursor_pos", (125, 60))))
        inp.click(5, 5)
    assert fake.events == [("move", 105, 55), ("move", 105, 55), ("down",), ("up",)]


def test_a_cursor_windows_wont_tell_is_not_a_moved_mouse():
    inp, fake, _ = _input()
    with inp:
        inp.click(10, 10)
        fake.cursor_pos = None
        inp.check()
        inp.click(20, 20)
    assert fake.events.count(("down",)) == 2


def test_stopped_while_the_button_is_down_still_releases_it():
    inp, fake, clock = _input()
    with inp:
        clock.at.append((clock.now + inp.pause * 1.5, lambda: setattr(fake, "stop_down", True)))
        with pytest.raises(Stopped):
            inp.click(5, 5)
    assert fake.events == [("move", 105, 55), ("down",), ("up",)]


def test_stopped_mid_drag_releases_the_button():
    inp, fake, clock = _input()
    with inp:
        clock.at.append((clock.now + inp.pause + 0.05, lambda: setattr(fake, "cursor_pos", (0, 0))))
        with pytest.raises(Stopped):
            inp.drag(100, 500, 100, 300, duration=0.2)
    assert fake.events[-1] == ("up",) and fake.events.count(("down",)) == 1


def test_game_must_be_in_front_and_present():
    inp, fake, _ = _input()
    with inp:
        fake.front = False
        with pytest.raises(Stopped) as e:
            inp.click(1, 1)
        assert e.value.reason == "not_in_front"
    inp, fake, _ = _input()
    with inp:
        fake.gone = True
        with pytest.raises(Stopped) as e:
            inp.click(1, 1)
        assert e.value.reason == "window_gone"
    assert fake.events == []


def test_calls_outside_a_run_are_refused():
    inp, fake, _ = _input()
    with pytest.raises(InputError):
        inp.click(1, 1)
    assert fake.events == []


def test_waiting_for_the_game_before_begin():
    inp, fake, _ = _input()
    fake.front = False
    with pytest.raises(Stopped) as e:
        inp.check()  # usable before begin() to wait for the user to click the game
    assert e.value.reason == "not_in_front"
    fake.front = True
    with inp:  # begin() clears the earlier stop
        inp.check()
        inp.click(1, 1)
    assert ("down",) in fake.events


def test_stop_button_from_outside():
    inp, fake, _ = _input()
    with inp:
        inp.stop("user_stop")
        with pytest.raises(Stopped) as e:
            inp.wait(0.1)
    assert e.value.reason == "user_stop"


def test_watcher_thread_catches_a_quick_f12_tap_between_calls():
    fake = FakeBackend()
    inp = Input(fake, dry_run=False)
    with inp:
        fake.stop_down = True
        time.sleep(inputs.WATCH_PERIOD * 4)
        fake.stop_down = False  # released before the next call
        with pytest.raises(Stopped) as e:
            inp.check()
    assert e.value.reason == "stop_key"


def test_watcher_catches_the_mouse_but_not_our_own_moves():
    fake = FakeBackend()
    inp = Input(fake, dry_run=False, pause=0.001)
    with inp:
        for i in range(30):
            inp.move(i * 40, i * 20)  # our moves never count as the user's
        inp.check()
        fake.cursor_pos = (fake.cursor_pos[0] + 50, fake.cursor_pos[1])
        time.sleep(inputs.WATCH_PERIOD * 4)
        fake.cursor_pos = (fake.cursor_pos[0] - 50, fake.cursor_pos[1])  # moved back: still caught
        with pytest.raises(Stopped):
            inp.check()


def test_test_points_hit_the_tabs_and_change_button_at_any_size():
    pts = inputs.test_points(1493, 840)
    assert [p[0] for p in pts] == ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots", "Change"]
    assert pts[0] == ("Weapon", 893, 125) and pts[-1] == ("Change", 1220, 782)
    half = inputs.test_points(1493 // 2, 420)
    assert half[0] == ("Weapon", 446, 62)


def test_run_test_hovers_then_clicks_tabs_but_never_change():
    clock = Clock()
    fake = FakeBackend(origin=(0, 0))
    inp = Input(fake, dry_run=False, sleep=clock.sleep, clock=clock, watch=False)
    log = inputs.run_test(inp, 1493, 840)
    change = [p for p in inputs.test_points(1493, 840) if p[0] == "Change"][0]
    clicks = [e for e in log if e["action"] == "click"]
    assert [c["label"] for c in clicks] == ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots", "Weapon"]
    hovers = [e["label"] for e in log if e["action"] == "move"]
    assert hovers[-1] == "Change"
    # the button never goes down over Change
    pos = None
    for e in fake.events:
        if e[0] == "move":
            pos = e[1:]
        elif e[0] == "down":
            assert pos != change[1:]


def test_types_only_hero_names():
    inp, fake, _ = _input()
    with inp:
        inp.type_text("Sea Phantom Politis")
        for bad in ("", "x" * 41, "name\n", "a{b}", "😀"):
            with pytest.raises(InputError):
                inp.type_text(bad)
    assert "".join(e[1] for e in fake.events if e[0] == "char") == "Sea Phantom Politis"
    assert [e["action"] for e in inp.log].count("type") == 1


def test_typing_stops_on_f12_between_characters():
    inp, fake, clock = _input()
    with inp:
        clock.at.append((clock.now + 0.05, lambda: setattr(fake, "stop_down", True)))
        with pytest.raises(Stopped):
            inp.type_text("Ran Ran Ran")
    assert 0 < sum(e[0] == "char" for e in fake.events) < 11


def test_beginning_again_keeps_one_watcher():
    from e7ge.inputs import FakeBackend, Input
    inp = Input(FakeBackend(), dry_run=True)
    try:
        inp.begin()
        first = inp._thread
        inp.begin()  # a several-heroes run begins again for each hero
        assert inp._thread is first and first.is_alive()
        inp.stop("page")
        inp.begin()  # after a stop: the old watcher ended, a new one watches
        assert inp._thread is not first and inp._thread.is_alive() and not first.is_alive()
    finally:
        inp.end()
