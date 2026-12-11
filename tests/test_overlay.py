"""The chibi helper's overlay (phase 1: a dot), with a pretend window: nothing is drawn on screen."""

import threading

import pytest

from e7ge import cli, inputs, overlay
from e7ge.inputs import FakeBackend, Input
from e7ge.overlay import Canvas, GameView, Overlay, magenta_count


def _px(canvas, x, y):
    i = (y * canvas.width + x) * 4
    return tuple(canvas.pixels[i:i + 4])


def test_dot_is_premultiplied_magenta_with_a_white_ring_and_a_black_centre():
    c = Canvas(60, 40)
    c.dot(30, 20, radius=9)
    a = overlay.FILL_ALPHA
    assert _px(c, 30, 20) == (0, 0, 0, 255)  # the exact click point
    assert _px(c, 33, 20) == (a, 0, a, a)  # B, G, R, A premultiplied
    assert _px(c, 39, 20) == (255, 255, 255, 255)  # ring
    assert _px(c, 40, 20) == (0, 0, 0, 0)  # outside: fully see-through
    assert _px(c, 37, 27) == (0, 0, 0, 0)  # the box's corner isn't drawn: it's round


def test_dot_is_clipped_at_the_edges_and_off_screen_draws_nothing():
    c = Canvas(20, 20)
    c.dot(0, 19, radius=5)
    assert _px(c, 0, 19) == (0, 0, 0, 255)
    c.clear()
    c.dot(-50, 300)
    assert not any(c.pixels)


def test_clear_wipes_only_what_was_drawn():
    c = Canvas(50, 50)
    c.dot(10, 10, radius=4)
    c.dot(40, 40, radius=4)
    assert any(c.pixels)
    c.clear()
    assert not any(c.pixels)


def test_magenta_count_finds_the_dot_in_a_capture():
    c = Canvas(40, 40)
    c.dot(20, 20, radius=9)
    # a capture would show the dot over a black game: premultiplied over black = the same bytes
    n = magenta_count(bytes(c.pixels), 40, 40, (0, 0, 40, 40))
    assert n == 148  # the fill (r ≤ 7) without its black centre
    assert magenta_count(bytes(c.pixels), 40, 40, (0, 0, 5, 5)) == 0
    assert magenta_count(bytes(40 * 40 * 4), 40, 40, (-5, -5, 99, 99)) == 0  # box clipped, no dot


class FakeWindow:
    def __init__(self):
        self.view = GameView(100, 50, 1493, 840, True)
        self.shows, self.hides, self.pumps = [], 0, 0
        self.visible = False
        self.focus = False
        self.excluded = True
        self.destroyed = False

    def game(self):
        return self.view

    def show(self, view, canvas):
        self.shows.append((view.key(), canvas))
        self.visible = True

    def hide(self):
        self.hides += 1
        self.visible = False

    def foreground_is_me(self):
        return self.focus

    def pump(self):
        self.pumps += 1

    def destroy(self):
        self.destroyed = True


def _overlay():
    o = Overlay(window=FakeWindow)
    o.window = FakeWindow()
    return o, o.window


def test_nothing_shows_before_the_first_spot():
    o, win = _overlay()
    o.tick()
    assert win.shows == [] and not o.shown


def test_the_dot_is_drawn_over_the_game_where_the_input_goes():
    o, win = _overlay()
    assert o.go(700, 300, "click") == 0.0
    o.tick()
    (key, canvas), = win.shows
    assert key == (100, 50, 1493, 840)  # exactly over the game picture
    assert (canvas.width, canvas.height) == (1493, 840)
    assert _px(canvas, 700, 300) == (0, 0, 0, 255)
    o.tick()  # nothing changed: nothing sent again
    assert len(win.shows) == 1


def test_the_dot_follows_each_spot_and_the_old_one_goes():
    o, win = _overlay()
    o.go(100, 100)
    o.tick()
    o.go(500, 400)
    o.tick()
    canvas = win.shows[-1][1]
    assert _px(canvas, 100, 100) == (0, 0, 0, 0)
    assert _px(canvas, 500, 400) == (0, 0, 0, 255)


def test_the_overlay_follows_a_moved_or_resized_game_window():
    o, win = _overlay()
    o.go(10, 10)
    o.tick()
    win.view = GameView(-1820, 120, 1493, 840, True)  # dragged to the left monitor
    o.tick()
    assert win.shows[-1][0] == (-1820, 120, 1493, 840)
    win.view = GameView(-1820, 120, 1280, 720, True)
    o.tick()
    canvas = win.shows[-1][1]
    assert (canvas.width, canvas.height) == (1280, 720)
    assert _px(canvas, 10, 10) == (0, 0, 0, 255)


def test_hidden_while_the_game_isnt_in_front_or_is_gone():
    o, win = _overlay()
    o.go(10, 10)
    o.tick()
    win.view = GameView(100, 50, 1493, 840, False)
    o.tick()
    assert win.hides == 1 and not o.shown
    o.tick()
    assert win.hides == 1  # hidden once
    win.view = GameView(100, 50, 1493, 840, True)
    o.tick()
    assert o.shown and _px(win.shows[-1][1], 10, 10) == (0, 0, 0, 255)  # drawn again
    win.view = None
    o.tick()
    assert not o.shown
    o.clear()
    win.view = GameView(100, 50, 1493, 840, True)
    o.tick()
    assert not o.shown  # nothing to draw


def test_taking_the_focus_is_counted():
    o, win = _overlay()
    o.go(10, 10)
    o.tick()
    assert o.status()["focusTaken"] == 0
    win.focus = True
    o.tick()
    assert o.status()["focusTaken"] == 1


def test_the_thread_draws_and_closes_the_window():
    made = []

    def make():
        made.append(FakeWindow())
        return made[-1]

    o = Overlay(window=make, fps=200)
    with o:
        o.go(5, 5)
        for _ in range(200):
            if o.shown:
                break
            threading.Event().wait(0.01)
        assert o.shown and o.status()["excluded"]
    assert made[0].destroyed and made[0].pumps > 0


def test_a_window_that_cant_be_made_is_reported():
    def make():
        raise overlay.OverlayError("no window for you")

    with pytest.raises(overlay.OverlayError, match="no window for you"):
        Overlay(window=make).start()


def test_a_bad_frame_never_ends_the_overlay():
    class Broken(FakeWindow):
        def game(self):
            raise OSError("hiccup")

    o = Overlay(window=Broken, fps=200)
    with o:
        for _ in range(100):
            if o.error:
                break
            threading.Event().wait(0.01)
        assert "hiccup" in o.error
        assert o._thread.is_alive()


# --- the input layer shows the presenter each spot ---

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Recorder:
    def __init__(self, delay=0.0, fail=False):
        self.spots, self.delay, self.fail = [], delay, fail

    def go(self, x, y, kind):
        self.spots.append((x, y, kind))
        if self.fail:
            raise RuntimeError("drawing broke")
        return self.delay


def _input(presenter, dry_run=False):
    clock = Clock()
    fake = FakeBackend()
    return Input(fake, dry_run=dry_run, sleep=clock.sleep, clock=clock, watch=False, presenter=presenter), fake, clock


def test_every_spot_is_shown_before_the_cursor_goes_there():
    rec = Recorder()
    inp, fake, _ = _input(rec)
    with inp:
        inp.move(1, 2)
        inp.click(3, 4)
        inp.scroll(5, 6, 1)
        inp.drag(7, 8, 9, 10)
    assert rec.spots == [(1, 2, "move"), (3, 4, "click"), (5, 6, "scroll_down"), (7, 8, "drag")]
    assert fake.events[0] == ("move", 101, 52)


def test_each_step_says_what_it_is_for():
    rec = Recorder()
    inp, _, _ = _input(rec)
    with inp:
        inp.click(3, 4, "pick")
        inp.click(3, 4, "press")
        inp.scroll(5, 6, -2)
        inp.type_text("Ran", at=(8, 9))
        inp.type_text("Ran")  # no spot given: nothing to show
    assert [k for _, _, k in rec.spots] == ["pick", "press", "scroll_up", "type"]
    assert rec.spots[-1][:2] == (8, 9)


def test_the_click_goes_down_on_the_animations_click_frame():
    """The presenter's wait is cut by the pause before the button goes down, so the press lands on time."""
    rec = Recorder(delay=0.5)
    inp, fake, clock = _input(rec)
    downs = []
    real = fake.button
    fake.button = lambda down: (downs.append(clock.now) if down else None, real(down))
    with inp:
        start = clock.now
        inp.click(3, 4)
    assert abs((downs[0] - start) - 0.5) < 0.02


class Active(Recorder):
    def __init__(self):
        super().__init__()
        self.calls = []

    def active(self, on, at=None):
        self.calls.append((on, at))


def test_the_presenter_hears_when_the_layer_has_the_mouse_and_when_it_lets_go():
    rec = Active()
    inp, fake, _ = _input(rec)
    fake.cursor_pos = (150, 80)  # over the game (its picture starts at 100, 50)
    inp.begin()
    assert rec.calls == [(True, (50, 30))]
    inp.hand_over()
    assert rec.calls[-1] == (False, None)
    inp.begin()
    inp.stop("mouse_moved")  # a stop gives the arrow back right away
    assert rec.calls[-1] == (False, None)
    inp.end()
    assert rec.calls[-1] == (False, None)


def test_a_cursor_off_the_game_isnt_a_place_to_appear():
    rec = Active()
    inp, fake, _ = _input(rec)
    fake.cursor_pos = (5, 5)
    inp.begin()
    assert rec.calls == [(True, None)]


def test_dry_runs_never_take_the_arrow():
    rec = Active()
    inp, _, _ = _input(rec, dry_run=True)
    with inp:
        inp.click(3, 4)
    assert (True, None) not in rec.calls and all(not on for on, _ in rec.calls)


def test_dry_runs_show_the_spots_too():
    rec = Recorder()
    inp, fake, _ = _input(rec, dry_run=True)
    with inp:
        inp.click(3, 4)
    assert rec.spots == [(3, 4, "click")] and fake.events == []


def test_the_input_layer_waits_as_long_as_the_presenter_asks_and_f12_still_stops():
    rec = Recorder(delay=0.5)
    inp, fake, clock = _input(rec)
    with inp:
        inp.move(1, 2)
        assert clock.now >= 0.5
        fake.stop_down = True
        with pytest.raises(inputs.Stopped):
            inp.move(3, 4)  # the wait checks F12
    assert fake.events == [("move", 101, 52)]


def test_a_failing_presenter_never_stops_the_input():
    inp, fake, _ = _input(Recorder(fail=True))
    with inp:
        inp.click(3, 4)
    assert fake.events == [("move", 103, 54), ("down",), ("up",)]


def test_a_spot_outside_the_game_isnt_shown():
    rec = Recorder()
    inp, _, _ = _input(rec)
    with inp, pytest.raises(inputs.InputError):
        inp.click(5000, 5)
    assert rec.spots == []


def test_input_test_with_the_overlay_passes_every_hover_to_it():
    o, win = _overlay()
    inp, _, _ = _input(o, dry_run=True)
    inputs.run_test(inp, 1493, 840, click_tabs=False, dwell=0)
    points = inputs.test_points(1493, 840)
    assert o.dot == tuple(float(v) for v in points[-1][1:])  # the last hover: Change


# --- the report after `input-test --overlay` ---

class _Helper:
    def __init__(self, **st):
        self.st = {"excluded": True, "shown": True, "frames": 7, "focusTaken": 0, "error": None, "dot": (700, 300),
                   **st}
        self.shown = self.st["shown"]

    def status(self):
        return self.st


class _Inp:
    def __init__(self, front=True):
        self.backend = type("B", (), {"in_front": lambda s: front})()


def test_report_passes_when_the_dot_is_left_out_and_the_game_kept_the_focus(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(overlay, "check_captures", lambda dot, save_to=None: {
        "dot": [700, 300], "printWindow": 0, "screenCopy": 1, "leftOut": True, "screen-copy": "x.png"})
    monkeypatch.setattr("e7ge.screen.screens_dir", lambda: tmp_path)
    assert cli._overlay_report(_Helper(), _Inp()) == 0
    out = capsys.readouterr().out
    assert "took the focus: no (good)" in out and "left out of captures: yes (good)" in out


def test_report_fails_when_the_dot_shows_in_a_capture_or_focus_was_taken(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(overlay, "check_captures", lambda dot, save_to=None: {
        "dot": [700, 300], "printWindow": 0, "screenCopy": 180, "leftOut": False})
    monkeypatch.setattr("e7ge.screen.screens_dir", lambda: tmp_path)
    assert cli._overlay_report(_Helper(), _Inp()) == 1
    assert "the reader would see it" in capsys.readouterr().out
    assert cli._overlay_report(_Helper(focusTaken=3), _Inp()) == 1
    assert cli._overlay_report(_Helper(), _Inp(front=False)) == 1


def test_report_fails_when_the_dot_never_showed(capsys):
    assert cli._overlay_report(_Helper(shown=False), _Inp()) == 1
    assert "capture check skipped" in capsys.readouterr().out


# --- the real window (Windows only: on the PC and in the release build's tests) ---

@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows only")
@pytest.mark.skipif(bool(__import__("os").environ.get("CI")), reason="needs a desktop session: run on the PC")
def test_the_real_window_is_click_through_never_activated_and_left_out_of_captures():
    import ctypes
    from ctypes import wintypes

    win = overlay.Win32Window(title="E7 Gear Equipper - helper test")
    try:
        u = ctypes.WinDLL("user32")
        u.GetWindowLongPtrW.argtypes, u.GetWindowLongPtrW.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t
        ex = u.GetWindowLongPtrW(win.hwnd, -20)
        for flag in (win.WS_EX_LAYERED, win.WS_EX_TRANSPARENT, win.WS_EX_NOACTIVATE, win.WS_EX_TOOLWINDOW,
                     win.WS_EX_TOPMOST):
            assert ex & flag
        affinity = wintypes.DWORD()
        u.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        assert u.GetWindowDisplayAffinity(win.hwnd, ctypes.byref(affinity))
        assert win.excluded and affinity.value == win.WDA_EXCLUDEFROMCAPTURE
        before = u.GetForegroundWindow()
        c = Canvas(200, 100)
        c.dot(50, 50)
        win.show(GameView(10, 10, 200, 100, True), c)
        win.pump()
        assert win.rect() == (10, 10, 200, 100)
        assert not win.foreground_is_me() and u.GetForegroundWindow() == before
        win.hide()
    finally:
        win.destroy()


def test_report_handles_a_game_closed_during_the_test(capsys):
    class Gone:
        backend = type("B", (), {"in_front": lambda s: (_ for _ in ()).throw(inputs.Stopped("window_gone"))})()

    assert cli._overlay_report(_Helper(shown=False), Gone()) == 1
    assert "game still in front: NO" in capsys.readouterr().out


def test_a_refused_draw_is_an_error_not_a_shown_dot():
    class Refuses(FakeWindow):
        def show(self, view, canvas):
            raise overlay.OverlayError("Windows refused to draw the overlay (error 5).")

    o = Overlay(window=Refuses, fps=200)
    with o:
        o.go(5, 5)
        for _ in range(100):
            if o.error:
                break
            threading.Event().wait(0.01)
    assert "refused to draw" in o.error and not o.shown
