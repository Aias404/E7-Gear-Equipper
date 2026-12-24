import json
import struct
import urllib.error
import zlib

import pytest

from e7ge import screen
from test_server import _get, _post, server  # noqa: F401  (the server fixture)

FIT_WINDOW = screen.fit_window  # the real one: conftest stubs it for every test


def _read_png(data: bytes):
    """(width, height, RGB rows) from a PNG this module wrote."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(data):
        (n,) = struct.unpack(">I", data[pos:pos + 4])
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(kind + body) & 0xFFFFFFFF
        chunks[kind] = chunks.get(kind, b"") + body
        pos += 12 + n
    w, h, depth, colour = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, colour) == (8, 2) and b"IEND" in chunks
    raw = zlib.decompress(chunks[b"IDAT"])
    rows = [raw[y * (w * 3 + 1):(y + 1) * (w * 3 + 1)] for y in range(h)]
    assert all(r[0] == 0 for r in rows)
    return w, h, [r[1:] for r in rows]


def _bgra(pixels):
    return b"".join(bytes((b, g, r, 255)) for r, g, b in pixels)


def test_png_has_the_right_colours():
    pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (10, 20, 30), (40, 50, 60), (70, 80, 90)]
    w, h, rows = _read_png(screen.png_bytes(3, 2, _bgra(pixels)))
    assert (w, h) == (3, 2)
    assert rows[0] == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    assert rows[1] == bytes([10, 20, 30, 40, 50, 60, 70, 80, 90])


def test_black_picture_is_blank_whatever_the_alpha():
    assert screen.is_blank(_bgra([(0, 0, 0)] * 4))
    assert not screen.is_blank(_bgra([(0, 0, 0)] * 3 + [(0, 0, 1)]))


def test_game_size_setting():
    assert screen.game_size({}) == (1493, 840)
    settings = {}
    screen.set_game_size(settings, "1920", 1080)
    assert screen.game_size(settings) == (1920, 1080)
    for bad in ((10, 10), ("wide", 1080), (None, 1080), (99999, 1080)):
        with pytest.raises(ValueError):
            screen.set_game_size(settings, *bad)
    assert settings["gameScreen"] == {"width": 1920, "height": 1080}


def test_save_capture_writes_a_png_and_compares_the_size():
    fake = lambda: (2, 1, _bgra([(1, 2, 3), (4, 5, 6)]))  # noqa: E731
    first = screen.save_capture({}, fake)
    assert first["width"] == 2 and first["expected"] == [1493, 840] and not first["matches"]
    assert _read_png(open(first["path"], "rb").read())[2] == [bytes([1, 2, 3, 4, 5, 6])]
    second = screen.save_capture({"gameScreen": {"width": 2, "height": 1}}, fake)
    assert second["matches"] and second["path"] != first["path"]  # same second: a new name


def test_capture_and_size_through_the_app(server, monkeypatch):  # noqa: F811
    base, _ = server
    assert json.loads(_get(base + "/api/overview")[1])["gameScreen"] == {"width": 1493, "height": 840}
    ov = _post(base, "/api/settings", {"gameScreen": {"width": 1920, "height": 1080}})
    assert ov["gameScreen"] == {"width": 1920, "height": 1080}
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base, "/api/settings", {"gameScreen": {"width": 5, "height": 5}})
    assert e.value.code == 422

    def no_game():
        raise screen.ScreenError("Epic Seven isn't running. Start the game first.")
    monkeypatch.setattr(screen, "capture", no_game)
    monkeypatch.setattr(screen, "window_size", no_game)
    for call in (lambda: _post(base, "/api/screen/capture", {}), lambda: _get(base + "/api/screen/size")):
        with pytest.raises(urllib.error.HTTPError) as e:
            call()
        assert e.value.code == 409 and "isn't running" in json.loads(e.value.read())["error"]

    monkeypatch.setattr(screen, "capture", lambda: (1920, 1080, _bgra([(9, 9, 9)]) * (1920 * 1080)))
    monkeypatch.setattr(screen, "window_size", lambda: (1920, 1080))
    assert json.loads(_get(base + "/api/screen/size")[1]) == {"width": 1920, "height": 1080}
    r = _post(base, "/api/screen/capture", {})
    assert r["matches"] and (r["width"], r["height"]) == (1920, 1080)
    status, body = _get(base + "/screens/" + r["name"])
    assert status == 200 and _read_png(body)[:2] == (1920, 1080)
    for bad in ("../settings.json", "nope.png", "..%2Fsettings.json"):
        with pytest.raises(urllib.error.HTTPError) as e:
            _get(base + "/screens/" + bad)
        assert e.value.code == 404



def test_window_place_keeps_the_window_on_its_monitor():
    work = (0, 0, 1920, 1040)  # 1080p less the taskbar
    # fits where it is: only the size changes
    assert screen.window_place((1493, 840), (16, 39), (100, 50), work) == (100, 50, 1493, 840)
    # would run off the right and bottom: moved back just enough
    assert screen.window_place((1493, 840), (16, 39), (900, 600), work) == (411, 161, 1493, 840)
    # a second monitor on the left (negative x) works the same
    assert screen.window_place((1493, 840), (16, 39), (-1900, 0), (-1920, 0, 0, 1040)) == (-1900, 0, 1493, 840)
    # monitor too small: shrunk with the same shape
    x, y, w, h = screen.window_place((1493, 840), (16, 39), (0, 0), (0, 0, 1366, 728))
    assert (x, y) == (0, 0) and w + 16 <= 1366 and h + 39 <= 728 and abs(w / h - 1493 / 840) < 0.01


class _FakeUser32:
    """One game window with an 8/31/8/8 border on a 1920 × 1040 work area."""

    def __init__(self, x, y, w, h, caption=True, restored=None):
        self.at, self.client, self.moves = (x, y), (w, h), []

        def client_rect(hwnd, ref):
            ref._obj.right, ref._obj.bottom = self.client

        def window_rect(hwnd, ref):
            r = ref._obj
            r.left, r.top = self.at
            r.right, r.bottom = self.at[0] + self.client[0] + 16, self.at[1] + self.client[1] + 39

        def monitor_info(monitor, ref):
            ref._obj.rcWork.right, ref._obj.rcWork.bottom = 1920, 1040
            return 1

        def set_pos(hwnd, after, x, y, w, h, flags):
            self.at, self.client = (x, y), (w - 16, h - 39)
            self.moves.append((x, y, w - 16, h - 39))

        self.GetClientRect, self.GetWindowRect, self.SetWindowPos = client_rect, window_rect, set_pos
        self.GetMonitorInfoW, self.MonitorFromWindow = monitor_info, lambda hwnd, flag: 1
        self.GetWindowLongW = lambda hwnd, index: 0x00C00000 if caption else 0
        self.IsZoomed = lambda hwnd: restored is not None

        def show(hwnd, how):  # restores a maximised window
            self.at, self.client = restored[:2], restored[2:]
        self.ShowWindow = show


@pytest.mark.parametrize("window, moves", [
    (dict(x=700, y=294, w=1492, h=839), [(412, 162, 1492, 839)]),  # right size, off the bottom (live 2026-12-24)
    (dict(x=346, y=138, w=1492, h=839), []),  # right size, all on the screen: left alone
    (dict(x=346, y=138, w=988, h=556), [(346, 138, 1493, 840)]),
    (dict(x=0, y=300, w=1493, h=840, caption=False), []),  # full screen and maximised keep their place
    (dict(x=0, y=300, w=1493, h=840, restored=(0, 0, 988, 556)), []),
    (dict(x=-8, y=-8, w=1920, h=1009, restored=(100, 50, 1493, 840)), [(100, 50, 1493, 840)]),  # maximised: put back
])
def test_fit_window_puts_the_whole_window_on_the_screen(monkeypatch, window, moves):
    import ctypes
    from ctypes import wintypes
    user32 = _FakeUser32(**window)
    before = (user32.at, user32.client)
    monkeypatch.setattr(screen, "_win32", lambda: (ctypes, wintypes, user32, None))
    monkeypatch.setattr(screen, "_find", lambda u: 1)
    monkeypatch.setattr(screen.time, "sleep", lambda s: None)
    got = FIT_WINDOW(1493, 840)
    assert user32.moves == moves
    assert (got["width"], got["height"]) == user32.client and not got["fullScreen"]
    assert got["changed"] == ((user32.at, user32.client) != before)
