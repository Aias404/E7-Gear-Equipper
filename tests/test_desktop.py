"""The desktop window's guard: the app stays behind the game, disabled, while a run goes."""

import struct

from e7ge import desktop
from e7ge.desktop import GAME_TITLE, OVERLAY_TITLE, TITLE, RunGuard, strip_place


class FakeApi:
    def __init__(self):
        self.windows = {TITLE: 1, OVERLAY_TITLE: 2, GAME_TITLE: 3}
        self.enabled = {1: True}
        self.below = []
        self.front = 1
        self.f12 = False
        self.strip_shown = None
        self.strip_styled = False
        self.icons = []

    def find(self, title):
        return self.windows.get(title)

    def alive(self, hwnd):
        return hwnd in self.windows.values()

    def usable(self, hwnd):
        return self.alive(hwnd)

    def enable(self, hwnd, on):
        self.enabled[hwnd] = on

    def put_below(self, hwnd, above):
        self.below.append((hwnd, above))

    def foreground(self):
        return self.front

    def to_front(self, hwnd):
        self.front = hwnd
        return True

    def rect(self, hwnd):
        return (100, 50, 1609, 939)

    def work_area(self, hwnd):
        return (0, 0, 2560, 1392)

    def key_down(self, vk):
        return self.f12

    def make_strip(self, hwnd):
        self.strip_styled = True

    def place_topmost(self, hwnd, *box):
        self.strip_shown = box

    def hide(self, hwnd):
        self.strip_shown = None

    def set_icon(self, hwnd, path):
        self.icons.append((hwnd, path))


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(status):
    stops = []
    clock = Clock()
    guard = RunGuard(lambda: status, lambda: stops.append(1), api=FakeApi(), clock=clock, icon="x.ico")
    return guard, stops, clock


def test_idle_does_nothing():
    guard, stops, _ = make({"running": False})
    guard.tick()
    assert guard.api.enabled[1] is True and guard.api.below == [] and guard.api.front == 1
    assert guard.api.icons == [(1, "x.ico")] and guard.api.strip_styled


def test_run_locks_app_behind_game_and_unlocks_after():
    status = {"running": True}
    guard, stops, clock = make(status)
    guard.tick()
    api = guard.api
    assert api.enabled[1] is False  # clicks on the app do nothing
    assert api.below[-1] == (1, 3)  # right under the game
    assert api.front == 3  # the game is in front
    assert api.strip_shown == (100, 939, 1509, desktop.OVERLAY_HEIGHT)
    api.front = 1  # something raised the app: it goes back under the game
    guard.tick()
    assert api.below[-1] == (1, 3) and api.enabled[1] is False
    status["running"] = False
    guard.tick()
    assert api.enabled[1] is True and api.strip_shown is not None  # the last message stays a moment
    clock.t = desktop.LINGER + 1
    guard.tick()
    assert api.strip_shown is None
    assert stops == []


def test_f12_stops_the_run_once_per_press():
    guard, stops, _ = make({"running": True})
    guard.tick()
    guard.api.f12 = True
    guard.tick()
    guard.tick()
    assert stops == [1]
    guard.api.f12 = False
    guard.tick()
    guard.api.f12 = True
    guard.tick()
    assert stops == [1, 1]


def test_no_game_window_still_disables_the_app():
    guard, _, _ = make({"running": True})
    del guard.api.windows[GAME_TITLE]
    guard.tick()
    assert guard.api.enabled[1] is False and guard.api.below == [] and guard.api.strip_shown is None


def test_strip_goes_under_then_above_then_over_the_title_bar():
    work = (0, 0, 2560, 1392)
    assert strip_place((100, 50, 1600, 900), work, 56) == (100, 900, 1500, 56)
    assert strip_place((100, 300, 1600, 1380), work, 56) == (100, 244, 1500, 56)
    assert strip_place((0, 0, 2560, 1392), work, 56) == (0, 0, 2560, 56)


def test_icon_is_a_png_inside_an_ico(tmp_path):
    ico = desktop.icon_file(tmp_path).read_bytes()
    assert struct.unpack("<HHH", ico[:6]) == (0, 1, 1)
    assert ico[22:30] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack("<I", ico[14:18])[0] == len(ico) - 22


def test_overlay_page_is_served():
    from pathlib import Path
    page = Path(desktop.__file__).parent / "web" / "overlay.html"
    assert OVERLAY_TITLE in page.read_text(encoding="utf-8")


def test_second_server_on_the_same_port_fails(tmp_path):
    import pytest
    from e7ge.server import make_server

    first = make_server(None, port=0)
    try:
        with pytest.raises(OSError):
            make_server(None, port=first.server_address[1])
    finally:
        first.server_close()


def test_several_heroes_count_as_a_run():
    class State:
        stopped = []
        def __init__(self, equip, fleet):
            self.e, self.f = equip, fleet
        def equip_status(self): return {"running": self.e}
        def fleet_status(self): return {"running": self.f}
        def equip_stop(self): self.stopped.append("equip")
        def fleet_stop(self): self.stopped.append("fleet")

    assert desktop.run_status(State(False, False)) == {"running": False}
    assert desktop.run_status(State(False, True)) == {"running": True}
    assert desktop.run_status(State(True, False)) == {"running": True}
    s = State(False, True)
    desktop.stop_runs(s)
    assert s.stopped == ["equip", "fleet"]


def test_strip_is_shown_and_hidden_through_pywebview():
    calls = []
    status = {"running": True}
    clock = Clock()
    guard = RunGuard(lambda: status, lambda: None, api=FakeApi(), clock=clock,
                     show_strip=lambda: calls.append("show"), hide_strip=lambda: calls.append("hide"))
    guard.tick()
    guard.tick()
    status["running"] = False
    guard.tick()
    clock.t = desktop.LINGER + 1
    guard.tick()
    assert calls == ["show", "hide"]


def test_launcher_of_the_release_exe_is_the_exe_itself(monkeypatch, tmp_path):
    exe = tmp_path / "E7GearEquipper.exe"
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop.sys, "executable", str(exe))
    assert desktop.launcher() == (str(exe), "", str(tmp_path))


def test_selftest_reports_missing_packages(capsys):
    from e7ge.cli import main

    code = main(["selftest"])
    out = capsys.readouterr().out
    assert "ok      web/index.html" in out
    assert code == (1 if "FAILED" in out else 0)
