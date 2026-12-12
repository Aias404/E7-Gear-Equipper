"""Click impacts (Henwei, 2026-12-12): an effect per kind of button where the chibi clicks, and a hit-stop."""

import json
import math
import sys
from pathlib import Path

import pytest

from e7ge import overlay
from e7ge.chibi import helper, impact, pack
from e7ge.chibi.player import KINDS, ChibiScene, Player
from test_chibi_engine import Clock

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def stickman():
    return pack.load(None)[0]


@pytest.fixture(scope="module")
def effects():
    return impact.Impacts.load()


def _player(stickman, effects, **kw):
    clock = Clock()
    return Player(stickman, clock=clock, impact=True, effects=effects, **kw), clock


# --- the effects themselves ---

def test_every_kind_of_button_has_its_own_effect_and_a_click_animation(effects, stickman):
    styles = {impact.style_for(k) for k in impact.BODY}
    assert styles == set(effects.styles) and len(styles) == len(impact.BODY)  # "button" gets the plain tap
    for kind, body in impact.BODY.items():
        assert KINDS[kind] == body and stickman.animation(body).act is not None
    for old, style in impact.OLD.items():  # the older kinds still click, with the matching effect
        assert impact.style_for(old) == style and style in effects.styles
    for none in ("move", "scroll_down", "type", "point"):
        assert impact.style_for(none) is None


def test_the_shipped_strips_are_what_the_drawing_script_says():
    info = json.loads((impact.FOLDER / "impact.json").read_text(encoding="utf-8"))
    pytest.importorskip("PIL")
    sys.path.insert(0, str(ROOT / "tools" / "chibi"))
    try:
        import impact as drawing  # tools/chibi/impact.py
    finally:
        sys.path.pop(0)
    assert set(info["styles"]) == set(drawing.STYLES)
    for name, (_, frames, fps, size) in drawing.STYLES.items():
        entry = info["styles"][name]
        assert (entry["frames"], entry["fps"], tuple(entry["frameSize"])) == (frames, fps, size)


def test_an_effect_frame_is_centred_on_the_click_and_scales(effects):
    f = effects.frame("change", 0, 1.0)
    assert (f.width, f.height) == effects.styles["change"].size and f.hotspot == (f.width / 2, f.height / 2)
    assert any(f.pixels[3::4])  # something is drawn
    half = effects.frame("change", 0, 0.5)
    assert (half.width, half.height) == (80, 72)
    big = effects.frame("dialog", 0, 3.0)
    assert max(big.width, big.height) <= impact.MAX_DRAWN


# --- the player: the burst and the hit-stop ---

def test_a_click_starts_its_buttons_effect_on_the_act_frame(stickman, effects):
    pl, clock = _player(stickman, effects)
    delay = pl.go(700, 300, "change")
    assert pl.burst(clock.t + delay - 0.01) is None  # not before the click
    b, i = pl.burst(clock.t + delay)
    assert (b.style, i, b.x, b.y) == ("change", 0, 700, 300)
    st = effects.styles["change"]
    assert pl.burst(clock.t + delay + st.seconds + 0.01) is None  # over


def test_the_hit_stop_holds_the_click_frame_and_shakes_but_the_click_lands_exactly(stickman, effects):
    plain = Player(stickman, clock=Clock())
    pl, clock = _player(stickman, effects)
    delay = pl.go(700, 300, "dialog")
    assert delay == pytest.approx(plain.go(700, 300, "dialog"))  # the click goes at the same moment
    act = stickman.animation("confirm").act
    held, shake, axis = impact.HITS["dialog"]
    assert axis == "y"  # a slam from above: the figure shakes up and down
    at = clock.t + delay
    tip = pl.tip(at)
    assert math.dist(tip, (700, 300)) <= 0.5 + 1e-9 and pl.pose(at).index == act
    seen = {pl.pose(at + k * 0.01).index for k in range(int(held * 100))}
    assert seen == {act}  # held
    offsets = [pl.pose(at + k * 0.005).top - pl.pose(at).top for k in range(int(held * 200))]
    assert max(offsets) > 0.5 and min(offsets) < -0.5 and max(map(abs, offsets)) <= shake + 1e-9
    assert {pl.pose(at + k * 0.005).left for k in range(int(held * 200))} == {pl.pose(at).left}
    assert pl.pose(at + held + 0.001).top == pl.pose(at).top  # still again after it
    assert pl.busy_until == pytest.approx(plain.busy_until + held)  # the rest comes that much later


def test_small_buttons_have_no_hit_stop_and_speed_shortens_it(stickman, effects):
    plain = Player(stickman, clock=Clock())
    pl, clock = _player(stickman, effects)
    pl.go(700, 300, "tab")
    plain.go(700, 300, "tab")
    assert pl.busy_until == pytest.approx(plain.busy_until) and pl.burst(pl.busy_until - 0.1) is not None
    fast, _ = _player(stickman, effects, speed=2)
    fast_plain = Player(stickman, clock=Clock(), speed=2)
    fast.go(700, 300, "change")
    fast_plain.go(700, 300, "change")
    assert fast.busy_until - fast_plain.busy_until == pytest.approx(impact.HITS["change"][0] / 2)


def test_scrolls_moves_and_moods_have_no_effect(stickman, effects):
    pl, clock = _player(stickman, effects)
    for kind in ("scroll_down", "move", "type", "point"):
        pl.go(500, 400, kind)
    pl.mood("cheer")
    assert all(pl.burst(clock.t + k * 0.05) is None for k in range(60))


def test_impacts_off_is_the_plain_click_and_can_be_switched_mid_run(stickman, effects):
    pl, clock = _player(stickman, effects)
    pl.retime(1.0, None, impact=False)
    plain = Player(stickman, clock=Clock())
    d = pl.go(700, 300, "change")
    plain.go(700, 300, "change")
    assert pl.burst(clock.t + d) is None and pl.busy_until == pytest.approx(plain.busy_until)
    assert ChibiScene(pl).effect(1493, 840, clock.t + d) is None
    pl.retime(1.0, None, impact=True)
    clock.t = pl.busy_until + 1
    d = pl.go(300, 300, "item")
    assert pl.burst(clock.t + d)[0].style == "item"


def test_the_older_click_kinds_still_get_effects(stickman, effects):
    pl, clock = _player(stickman, effects)
    d = pl.go(700, 300, "press")
    assert pl.burst(clock.t + d)[0].style == "change"


def test_the_newest_effect_shows_when_two_overlap_and_clear_forgets_them(stickman, effects):
    pl, clock = _player(stickman, effects)
    d1 = pl.go(700, 300, "tab")
    clock.t += d1
    d2 = pl.go(720, 300, "tab")  # right next to it
    b, _ = pl.burst(clock.t + d2)
    assert b.x == 720
    pl.clear()
    assert pl.burst(clock.t + d2) is None


# --- the scene and the overlay's second window ---

def test_the_scene_gives_the_effect_over_the_click_point_cut_at_the_edge(stickman, effects):
    pl, clock = _player(stickman, effects)
    scene = ChibiScene(pl)
    d = pl.go(700, 300, "change")
    key, left, top, w, h, px = scene.effect(1493, 840, clock.t + d)
    assert (left + w / 2, top + h / 2) == (700, 300) and len(px) == w * h * 4
    assert scene.effect(1493, 840, clock.t + d)[0] == key
    clock.t = pl.busy_until + 1
    d = pl.go(5, 5, "dialog")  # in the corner: cut to the game picture
    _, left, top, w, h, px = scene.effect(1493, 840, clock.t + d)
    assert (left, top) == (0, 0) and w < 192 and h < 192 and len(px) == w * h * 4


class FakeWindow:
    made = []

    def __init__(self):
        self.view = overlay.GameView(100, 50, 1493, 840, True)
        self.shows, self.hides, self.destroyed = [], 0, False
        FakeWindow.made.append(self)

    def game(self):
        return self.view

    def show(self, view, canvas):
        self.shows.append((view.key(), canvas.width, canvas.height))

    def hide(self):
        self.hides += 1

    def foreground_is_me(self):
        return False

    def pump(self):
        pass

    def destroy(self):
        self.destroyed = True


def test_the_overlay_draws_effects_in_a_second_window_kept_above_the_chibi(stickman, effects):
    FakeWindow.made = []
    pl, clock = _player(stickman, effects)
    o = overlay.Overlay(window=FakeWindow, scene=ChibiScene(pl), clock=clock)
    o.window = FakeWindow()
    d = o.go(700, 300, "change")
    o.tick()
    assert o.fx_window is None  # no effect yet: no second window
    clock.t += d
    o.tick()
    fx = o.fx_window
    assert fx is not None and fx is not o.window and len(fx.shows) == 1
    (x, y, w, h), _, _ = fx.shows[-1]
    assert (x + w / 2, y + h / 2) == (100 + 700, 50 + 300)
    chibi_shows = len(o.window.shows)
    clock.t += 0.004  # the chibi shakes (drawn again): the effect is shown again after it, so it stays on top
    o.tick()
    if len(o.window.shows) > chibi_shows:
        assert len(fx.shows) == 2
    clock.t += effects.styles["change"].seconds + 0.5
    o.tick()
    assert fx.hides == 1
    o.window.view = overlay.GameView(100, 50, 1493, 840, False)
    o.tick()


def test_an_effect_window_that_cant_be_made_leaves_the_chibi_playing(stickman, effects):
    pl, clock = _player(stickman, effects)
    made = []

    def make():
        if made:
            raise overlay.OverlayError("no second window")
        made.append(FakeWindow())
        return made[-1]

    o = overlay.Overlay(window=make, scene=ChibiScene(pl), clock=clock)
    o.window = make()
    d = o.go(700, 300, "dialog")
    clock.t += d
    o.tick()
    clock.t += 0.03
    o.tick()
    assert o.fx_window is None and o.shown and "no second window" in o.fx_error and len(made) == 1
    assert o.error is None  # the chibi still counts as on screen: the helper keeps the arrow hidden


def test_an_effect_that_cant_be_drawn_never_stops_the_chibi(stickman, effects):
    FakeWindow.made = []
    pl, clock = _player(stickman, effects)
    o = overlay.Overlay(window=FakeWindow, scene=ChibiScene(pl), clock=clock)
    o.window = FakeWindow()
    d = o.go(700, 300, "change")
    clock.t += d
    o.tick()
    fx = o.fx_window

    def broken(*a):
        raise overlay.OverlayError("can't draw")

    fx.show = broken
    clock.t += 1 / 30 + 0.001  # the next effect frame: drawing it fails
    o.tick()  # doesn't raise: the chibi's own drawing and the focus check go on
    assert o.error is None and "can't draw" in o.fx_error and o.shown


def test_the_overlay_thread_closes_both_windows(stickman, effects):
    FakeWindow.made = []
    pl, clock = _player(stickman, effects)
    o = overlay.Overlay(window=FakeWindow, scene=ChibiScene(pl), fps=200)
    with o:
        pl.clock = __import__("time").monotonic
        o.go(700, 300, "change")
        for _ in range(300):
            if o.fx_window is not None:
                break
            __import__("time").sleep(0.01)
        assert o.fx_window is not None
    assert len(FakeWindow.made) == 2 and all(w.destroyed for w in FakeWindow.made)


# --- settings ---

def test_impacts_are_on_by_default_and_saved_off():
    assert helper.settings_of({})["impact"] is True
    assert helper.settings_of({"chibi": {"impact": False}})["impact"] is False
    assert helper.settings_of({"chibi": {"impact": "no"}})["impact"] is True
    settings = {}
    assert helper.update_settings(settings, {"impact": False})["impact"] is False
    cfg = helper.settings_of(settings)
    assert helper.make_player(pack.load(None)[0], cfg, 1493, 840).impact is False
    assert helper.make_player(pack.load(None)[0], helper.settings_of({}), 1493, 840).impact is True


def test_the_demo_shows_every_kind_of_button():
    from e7ge.chibi import demo

    kinds = {kind for _, kind, _, _ in demo.steps(1493, 840)}
    assert set(impact.BODY) <= kinds


# --- fitted to what the figure does (Henwei, 2026-12-12: "it should make sense what happens to the button based
# on what she does") ---

def test_a_push_goes_the_way_the_figure_faces(stickman, effects):
    right = effects.frame("change", 4, 1.0)
    left = effects.frame("change", 4, 1.0, flip=True)
    assert left.pixels != right.pixels and left.pixels == pack.mirror(right.pixels, right.width, right.height)
    assert effects.frame("tab", 2, 1.0, flip=True).pixels == effects.frame("tab", 2, 1.0).pixels  # not a push
    pl, clock = _player(stickman, effects)
    pl.place(1000, 400)
    d = pl.go(700, 400, "change")  # walks left to it: faces left
    b, _ = pl.burst(clock.t + d)
    assert b.flip and pl.pose(clock.t + d).flip
    key, *_ = ChibiScene(pl).effect(1493, 840, clock.t + d)
    assert True in key  # drawn mirrored


def test_a_picked_item_glints_in_the_hand_as_it_is_lifted(stickman, effects):
    pl, clock = _player(stickman, effects)
    scene = ChibiScene(pl)
    d = pl.go(700, 400, "item")
    at = clock.t + d
    _, left, top, w, h, _ = scene.effect(1493, 840, at)
    assert (left + w / 2, top + h / 2) == pytest.approx((700, 400), abs=1)  # on the item when it's taken
    pick = stickman.animation("pick")
    held = impact.HITS["item"][0]
    later = at + held + 1 / pick.fps + 0.001  # the next frame: the hand comes up with it
    tip = pl.tip(later)
    assert tip[1] < 400 - 20
    _, left, top, w, h, _ = scene.effect(1493, 840, later)
    assert (left + w / 2, top + h / 2) == pytest.approx(tip, abs=1)
    end = at + effects.styles["item"].seconds - 0.01
    if pl.pose(end).anim != "pick":  # the pick is over: it stays where the hand left it
        _, left2, top2, w2, h2, _ = scene.effect(1493, 840, end)
        assert top2 + h2 / 2 < 400 - 20


def test_the_slam_is_wider_than_tall_like_a_hit_on_a_surface(effects):
    w, h = effects.styles["dialog"].size
    assert w > h


def test_a_glint_never_jumps_onto_the_next_picks_hand(stickman, effects):
    pl, clock = _player(stickman, effects, speed=3)  # fast: the next pick starts while the glint still shows
    scene = ChibiScene(pl)
    pl.place(700, 400)
    first = clock.t + pl.go(700, 400, "item")
    b1, _ = pl.burst(first)
    second = clock.t + pl.go(700, 400, "item")
    t, seen = first, []
    while t < second:
        got = pl.burst(t)
        if got is not None and got[0] == b1:
            seen.append((t, scene.spot(b1, t)))
        t += 0.005
    assert any(t >= b1.until for t, _ in seen)  # it still shows once the next pick began
    left_at = scene.spot(b1, b1.until - 1e-6)
    assert all(spot == left_at for t, spot in seen if t >= b1.until)  # where the hand left it
