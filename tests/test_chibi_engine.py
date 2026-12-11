"""The chibi helper's animation engine (phase 3): the PNG reader, packs, the player and the overlay's scene."""

import json
import shutil
import struct
import zipfile
import zlib

import pytest

from e7ge import overlay, screen
from e7ge.chibi import demo, pack, player, png
from e7ge.chibi.pack import Pack, PackError
from e7ge.chibi.player import ChibiScene, Player

# --- PNG files made here, with every row filter ---

def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def _filter(kind, line, prev, bpp):
    out = bytearray(len(line))
    for i, v in enumerate(line):
        a = line[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        pred = (0, a, b, (a + b) >> 1, _paeth(a, b, c))[kind]
        out[i] = (v - pred) & 255
    return bytes(out)


def make_png(width, height, pixels, colour=6, depth=8, palette=b"", trns=b"", interlace=0, filters=(0, 1, 2, 3, 4)):
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    stride = (width * channels * depth + 7) // 8
    bpp = max(1, channels * depth // 8)
    raw, prev = bytearray(), bytes(stride)
    for y in range(height):
        line = pixels[y * stride:(y + 1) * stride]
        kind = filters[y % len(filters)]
        raw += bytes([kind]) + _filter(kind, line, prev, bpp)
        prev = line

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    out = png.SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace))
    if palette:
        out += chunk(b"PLTE", palette)
    if trns:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


def _rgba_pattern(w, h):
    return bytes((x * 37 + y * 11) % 256 if c < 3 else (255 if (x + y) % 3 else (x * 50) % 256)
                 for y in range(h) for x in range(w) for c in range(4))


def test_png_reads_rgba_with_every_row_filter():
    w, h = 13, 10
    pixels = _rgba_pattern(w, h)
    assert png.read(make_png(w, h, pixels)) == (w, h, bytearray(pixels))


def test_png_reads_what_the_app_writes_rgb():
    bgra = bytes((x, y, (x + y) % 256, 255) [c] for y in range(7) for x in range(9) for c in range(4))
    w, h, rgba = png.read(screen.png_bytes(9, 7, bgra))
    assert (w, h) == (9, 7)
    assert rgba[0:4] == bytearray((0, 0, 0, 255)) and rgba[4:8] == bytearray((1, 0, 1, 255))  # R G B A


def test_png_reads_palette_grey_and_grey_alpha():
    palette = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    # 4-bit palette, entry 2 see-through
    idx = [0, 1, 2, 1, 0]
    packed = bytes([(idx[0] << 4) | idx[1], (idx[2] << 4) | idx[3], idx[4] << 4])
    _, _, rgba = png.read(make_png(5, 1, packed, colour=3, depth=4, palette=palette, trns=bytes([255, 255, 0])))
    assert list(rgba) == [255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 0, 0, 255, 0, 255, 255, 0, 0, 255]
    _, _, rgba = png.read(make_png(2, 1, bytes([10, 200]), colour=0, trns=bytes([0, 200])))
    assert list(rgba) == [10, 10, 10, 255, 200, 200, 200, 0]
    _, _, rgba = png.read(make_png(2, 1, bytes([10, 20, 30, 40]), colour=4))
    assert list(rgba) == [10, 10, 10, 20, 30, 30, 30, 40]


@pytest.mark.parametrize("data, why", [
    (b"GIF89a", "not a PNG"),
    (make_png(2, 2, bytes(16), interlace=1), "interlaced"),
    (make_png(2, 2, bytes(32), depth=16), "16-bit"),
    (make_png(2, 2, bytes(16))[:-30], "cut short|no picture data|damaged"),
])
def test_png_refuses_what_it_cant_read(data, why):
    with pytest.raises(png.PngError, match=why):
        png.read(data)


def test_png_refuses_a_huge_picture_before_unpacking_it():
    header = make_png(1, 1, bytes(4))
    huge = header[:16] + struct.pack(">II", 60000, 60000) + header[24:]
    with pytest.raises(png.PngError, match="too big"):
        png.read(huge)


# --- packs ---

@pytest.fixture(scope="module")
def placeholder():
    return pack.load(None)[0]


def test_the_placeholder_loads_with_all_fourteen_animations(placeholder):
    assert placeholder.id == "stickman" and placeholder.frame_size == (128, 128)
    assert set(placeholder.animations) == set(pack.ANIMATIONS)
    assert not any(a.stand_in for a in placeholder.animations.values())
    assert placeholder.describe()["missing"] == [] and placeholder.describe()["builtin"]


def test_frames_are_premultiplied_bgra_and_the_hotspot_scales_and_mirrors(placeholder):
    f = placeholder.frame("tap", 2)
    assert (f.width, f.height) == (128, 128) and len(f.pixels) == 128 * 128 * 4
    assert f.hotspot == tuple(placeholder.info["animations"]["tap"]["hotspots"][2])
    assert all(f.pixels[i] <= f.pixels[i | 3] for i in range(len(f.pixels)) if i % 4 != 3)  # colour ≤ alpha
    left = placeholder.frame("tap", 2, flip=True)
    assert left.hotspot == (128 - f.hotspot[0], f.hotspot[1])
    assert left.pixels[0:4] == f.pixels[127 * 4:128 * 4]  # the first row, mirrored
    assert placeholder.frame("tap", 2) is f  # cached
    small = placeholder.frame("tap", 2, scale=0.5)
    assert (small.width, small.height) == (64, 64) and small.hotspot == (f.hotspot[0] / 2, f.hotspot[1] / 2)
    assert placeholder.hotspot("tap", 2, 0.5, True) == placeholder.frame("tap", 2, 0.5, True).hotspot


def test_resizing_keeps_see_through_and_solid_parts():
    w = h = 8
    px = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w // 2):  # left half solid red (premultiplied BGRA), right half see-through
            px[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes((0, 0, 255, 255))
    out = pack.resize(bytes(px), w, h, 4, 4)
    assert out[0:4] == bytes((0, 0, 255, 255)) and out[12:16] == bytes(4)
    assert pack.resize(bytes(px), w, h, w, h) == bytes(px)


def test_scales_are_rounded_so_a_pixel_smaller_window_reuses_the_frames():
    assert pack.round_scale(1492 / 1493) == 1.0
    assert pack.round_scale(0.83) == 0.85 and pack.round_scale(0.01) == pack.MIN_SCALE
    assert pack.round_scale(9) == pack.MAX_SCALE


def _copy_placeholder(tmp_path, name="mine"):
    folder = tmp_path / name
    shutil.copytree(pack.BUILTIN, folder)
    return folder


def _edit(folder, change):
    info = json.loads((folder / "pack.json").read_text())
    change(info)
    (folder / "pack.json").write_text(json.dumps(info))


@pytest.mark.parametrize("change, why", [
    (lambda i: i.update(format=2), "format 2"),
    (lambda i: i.update(frameSize=[512, 512]), "16 to 256"),
    (lambda i: i.update(facing="left"), "face right"),
    (lambda i: i["animations"].pop("walk"), "needs at least idle, walk, tap"),
    (lambda i: i["animations"].update(dance=i["animations"]["idle"]), "unknown animation: dance"),
    (lambda i: i["animations"]["tap"].update(file="../../secret.png"), "plain .png name"),
    (lambda i: i["animations"]["tap"].update(file=i["animations"]["idle"]["file"]), "used twice"),
    (lambda i: i["animations"]["tap"].update(fps=500), "fps must be between"),
    (lambda i: i["animations"]["tap"].update(play="bounce"), "loop, once or hold"),
    (lambda i: i["animations"]["tap"]["hotspots"].pop(), "one \\[x, y\\] per frame"),
    (lambda i: i["animations"]["tap"].update(act=9), "act must be"),
    (lambda i: i["animations"]["tap"].pop("act"), "needs act"),
    (lambda i: i["animations"]["walk"].pop("speed"), "needs speed"),
    (lambda i: i["animations"]["tap"].update(frames=5, hotspots=[[1, 1]] * 5), "tap.png is 512 × 128"),
    (lambda i: i["animations"]["press"].update(play="hold"), "must play once"),
    (lambda i: i["animations"]["tap"].update(file="CON.png"), "plain .png name"),
    (lambda i: i.update(feet=[1, float("nan")]), "feet y must be a number"),
    (lambda i: [i["animations"][n].update(frames=32, hotspots=[[1, 1]] * 32) for n in i["animations"]],
     "over 160 frames"),
])
def test_a_broken_pack_json_is_refused_with_the_reason(tmp_path, change, why):
    folder = _copy_placeholder(tmp_path)
    _edit(folder, change)
    with pytest.raises(PackError, match=why):
        Pack.load(folder)


def test_a_broken_picture_is_refused(tmp_path):
    folder = _copy_placeholder(tmp_path)
    (folder / "tap.png").write_bytes(b"not a png")
    with pytest.raises(PackError, match="tap.png: not a PNG"):
        Pack.load(folder)


def test_missing_animations_play_a_stand_in(tmp_path):
    folder = _copy_placeholder(tmp_path)
    _edit(folder, lambda i: [i["animations"].pop(n) for n in ("dash", "arrive", "pick", "cheer")])
    p = Pack.load(folder)
    assert p.animation("dash").name == "walk" and p.animation("dash").stand_in
    assert p.animation("pick").name == "tap" and p.animation("cheer").name == "idle"
    assert p.animation("arrive") is None
    assert p.frame("pick", 2).pixels == p.frame("tap", 2).pixels
    assert p.describe()["missing"] == ["dash", "arrive", "pick", "cheer"]


def _zip(tmp_path, folder, inside="", extra=None, name="pack.zip"):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        for f in folder.iterdir():
            z.write(f, f"{inside}{f.name}")
        for arc, data in (extra or {}).items():
            z.writestr(arc, data)
    return path


def test_importing_a_pack_puts_it_in_the_packs_folder(tmp_path):
    folder = _copy_placeholder(tmp_path / "src")
    _edit(folder, lambda i: i.update(name="Lone Wolf (test)", author="me"))
    packs = tmp_path / "packs"
    got = pack.install(_zip(tmp_path, folder, inside="wolf/", extra={"__MACOSX/._x": b"", "wolf/.DS_Store": b""}),
                       packs)
    assert got.id == "lone-wolf-test" and (packs / "lone-wolf-test" / "pack.json").is_file()
    assert not (packs / ".importing").exists()
    listed = pack.available(packs)
    assert [p["id"] for p in listed] == ["stickman", "lone-wolf-test"] and listed[1]["author"] == "me"
    chosen, problem = pack.load("lone-wolf-test", packs)
    assert chosen.name == "Lone Wolf (test)" and problem is None
    # importing it again replaces it
    assert pack.install(_zip(tmp_path, folder, name="again.zip"), packs).id == "lone-wolf-test"
    assert pack.remove("lone-wolf-test", packs) and not (packs / "lone-wolf-test").exists()
    assert not pack.remove("stickman", packs) and not pack.remove("placeholder", packs) and not pack.remove("../x", packs)


@pytest.mark.parametrize("extra, why", [
    ({"../evil.png": b"x"}, "not a plain file name"),
    ({"C:/evil.png": b"x"}, "not a plain file name"),
])
def test_an_import_refuses_strange_files(tmp_path, extra, why):
    folder = _copy_placeholder(tmp_path / "src")
    packs = tmp_path / "packs"
    with pytest.raises(PackError, match=why):
        pack.install(_zip(tmp_path, folder, extra=extra), packs)
    assert not packs.exists() or not any(packs.iterdir())


def test_an_import_copies_only_the_pack_and_leaves_other_files_behind(tmp_path):
    folder = _copy_placeholder(tmp_path / "src")
    extra = {"run.exe": b"MZ", "deep/er/pack.png": b"x", "nul.json": b"{}", "Thumbs.db": b"x", "preview.png": b"x"}
    got = pack.install(_zip(tmp_path, folder, extra=extra), tmp_path / "packs")
    kept = sorted(f.name for f in got.folder.iterdir())
    assert kept == sorted(f.name for f in folder.iterdir())


def test_an_import_refuses_a_pack_too_big_or_broken(tmp_path, monkeypatch):
    folder = _copy_placeholder(tmp_path / "src")
    packs = tmp_path / "packs"
    monkeypatch.setattr(pack, "MAX_PACK", 100_000)
    with pytest.raises(PackError, match="over 0 MB"):
        pack.install(_zip(tmp_path, folder), packs)
    monkeypatch.undo()
    (folder / "idle.png").write_bytes(make_png(4, 4, bytes(64)))
    with pytest.raises(PackError, match="idle.png is 4 × 4"):
        pack.install(_zip(tmp_path, folder, name="b.zip"), packs)
    assert [p.name for p in packs.iterdir()] == []
    with pytest.raises(PackError, match="not a .zip file or a folder"):
        pack.install(folder / "pack.json", packs)


def test_a_pack_that_cant_be_used_falls_back_to_the_placeholder(tmp_path):
    folder = _copy_placeholder(tmp_path, "broken")
    (folder / "walk.png").unlink()
    chosen, problem = pack.load("broken", tmp_path)
    assert chosen.id == "stickman" and "walk.png is missing" in problem
    chosen, problem = pack.load("nothere", tmp_path)
    assert chosen.id == "stickman" and "isn't installed" in problem
    assert pack.available(tmp_path)[1]["error"] is None  # pack.json itself is fine
    _edit(folder, lambda i: i.update(frameSize="big"))
    assert "frameSize" in pack.available(tmp_path)[1]["error"]


def test_an_import_reports_a_damaged_zip(tmp_path):
    folder = _copy_placeholder(tmp_path / "src")
    path = _zip(tmp_path, folder)
    data = bytearray(path.read_bytes())
    start = data.index(b"IDAT") + 40  # inside the first picture's compressed bytes
    data[start:start + 200] = bytes(200)
    path.write_bytes(bytes(data))
    with pytest.raises(PackError):
        pack.install(path, tmp_path / "packs")
    assert not (tmp_path / "packs" / ".importing").exists()


def test_frames_are_never_drawn_huge_and_only_one_size_is_kept(placeholder):
    big = placeholder.frame("idle", 0, scale=9)
    assert big.width <= pack.MAX_DRAWN + 8
    placeholder.frame("idle", 0, scale=1.0)
    assert {k[2] for k in placeholder._cache} == {1.0}


# --- the player ---

class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def chibi(placeholder):
    clock = Clock()
    return Player(placeholder, clock=clock), clock


def _act(pl, clock, x, y, kind):
    delay = pl.go(x, y, kind)
    clock.t += delay
    return delay


@pytest.mark.parametrize("speed", [0.5, 1, 2])
@pytest.mark.parametrize("kind, anim", [("click", "tap"), ("pick", "pick"), ("press", "press"),
                                        ("confirm", "confirm"), ("scroll", "pull"), ("scroll_up", "pull")])
def test_the_fingertip_is_on_the_spot_on_the_click_frame(placeholder, kind, anim, speed):
    clock = Clock()
    pl = Player(placeholder, clock=clock, speed=speed)
    _act(pl, clock, 400, 300, "click")
    clock.t += 1
    _act(pl, clock, 900, 500, kind)
    pose = pl.pose()
    a = pl.pack.animation(anim)
    assert pose.anim == anim
    assert pose.index == a.act  # played backwards for scrolling up, but the same picture lands on the spot
    tip = pl.tip()
    assert abs(tip[0] - 900) <= 0.5 and abs(tip[1] - 500) <= 0.5
    # the whole animation plays at that speed too, then it idles
    length = a.frames / (a.fps * speed)
    start = clock.t - (a.act if kind != "scroll_up" else a.frames - 1 - a.act) / (a.fps * speed)
    last = pl.pose(start + length - 0.001)
    assert last.anim == anim and last.index == (a.frames - 1 if kind != "scroll_up" else 0)
    # a click goes back to idle; scrolling pulls on until the next step that isn't a scroll
    assert pl.pose(start + length + 0.001).anim == ("pull" if kind.startswith("scroll") else "idle")


def test_scrolling_keeps_pulling_until_the_gear_is_found(chibi):
    """Henwei 2026-12-11: no idle between two scrolls; the pull goes on until the found item is picked."""
    pl, clock = chibi
    a = pl.pack.animation("pull")
    period = a.frames / a.fps
    _act(pl, clock, 700, 400, "click")
    clock.t += 1
    _act(pl, clock, 900, 500, "scroll_down")
    start = clock.t - a.act / a.fps
    for t in (0.6, 1.3, 2.9):  # the loop reads the screen meanwhile, and asks for idle on every look
        pl.mood("idle")
        assert pl.pose(start + t).anim == "pull"
    clock.t = start + 1.3  # the next scroll at the same spot: no restart, the next act frame of the pull
    delay = pl.go(900, 500, "scroll_down")
    assert delay == pytest.approx(start + 3 * period + a.act / a.fps - clock.t)
    clock.t += delay
    assert pl.pose().index == a.act
    tip = pl.tip()
    assert abs(tip[0] - 900) <= 0.5 and abs(tip[1] - 500) <= 0.5
    assert pl.pose(clock.t + 3).anim == "pull"
    # found: the pull playing finishes, then it walks to the item and picks it
    end_of_pull = start + 4 * period
    pl.go(1000, 400, "pick")
    assert pl.pose(end_of_pull - 0.01).anim == "pull"
    assert pl.pose(end_of_pull + 0.01).anim == "walk"
    assert pl.busy_until > end_of_pull


def test_scrolling_the_other_way_or_elsewhere_starts_a_new_pull(chibi):
    pl, clock = chibi
    a = pl.pack.animation("pull")
    _act(pl, clock, 900, 500, "scroll_down")
    clock.t += 1
    delay = _act(pl, clock, 900, 500, "scroll_up")  # a new pull, played backwards, starts at once
    assert delay == pytest.approx((a.frames - 1 - a.act) / a.fps)
    pose = pl.pose()
    assert pose.anim == "pull" and pose.index == a.act
    seg = pl._segments[-1]
    assert seg.reverse and seg.loop and seg.t1 is None
    clock.t += 1
    _act(pl, clock, 300, 200, "scroll_up")  # another list: walks there first
    assert pl.tip() == pytest.approx((300, 200), abs=0.5)


def test_the_pull_pauses_while_the_app_reads_and_goes_on_from_there(chibi):
    """Henwei 2026-12-11: "pause the animation when we are calculating, only scroll when the screen is
    indeed scrolling"."""
    pl, clock = chibi
    a = pl.pack.animation("pull")
    per_frame = 1 / a.fps
    _act(pl, clock, 900, 500, "scroll_down")  # at the act frame: the wheel turns, the list moves
    clock.t += 1 * per_frame + 0.001  # the list has stopped one frame later
    pl.pause_scroll()
    paused = pl.pose()
    assert paused.anim == "pull" and paused.index == a.act + 1
    pl.mood("idle")  # the next look asks for idle: still paused, not idle
    for later in (0.2, 0.7, 3.0):
        p = pl.pose(clock.t + later)
        assert (p.anim, p.index, p.left, p.top) == ("pull", a.act + 1, paused.left, paused.top)
    clock.t += 1.5
    delay = pl.go(900, 500, "scroll_down")  # goes on from the paused frame to the next act frame
    assert delay == pytest.approx((a.frames - 1) * per_frame)
    assert pl.pose(clock.t + 0.001).index == a.act + 1
    assert pl.pose(clock.t + per_frame + 0.001).index == a.act + 2
    clock.t += delay
    assert pl.pose().index == a.act
    assert pl.tip() == pytest.approx((900, 500), abs=0.5)


def test_a_paused_pull_runs_backwards_on_when_scrolling_up(chibi):
    pl, clock = chibi
    a = pl.pack.animation("pull")
    _act(pl, clock, 900, 500, "scroll_up")
    clock.t += 1 / a.fps + 0.001
    pl.pause_scroll()
    assert pl.pose(clock.t + 1).index == a.act - 1  # backwards: one frame on is one frame lower
    clock.t += 1
    delay = pl.go(900, 500, "scroll_up")
    assert delay == pytest.approx((a.frames - 1) / a.fps)  # round the pull, backwards, to the act frame
    clock.t += delay
    assert pl.pose().index == a.act and pl.tip() == pytest.approx((900, 500), abs=0.5)


def test_a_paused_pull_gives_way_to_the_next_step(chibi):
    pl, clock = chibi
    _act(pl, clock, 900, 500, "scroll_down")
    clock.t += 0.1
    pl.pause_scroll()
    clock.t += 0.5
    pl.go(1100, 420, "pick")  # found: walks there at once (the pause ended the pull)
    assert pl.pose(clock.t + 0.01).anim == "walk"
    _act(pl, clock, 900, 500, "scroll_down")
    clock.t += 0.1
    pl.pause_scroll()
    pl.mood("think")
    assert pl.pose(clock.t + 0.01).anim == "think"


def test_pausing_leaves_anything_but_a_pull_alone(chibi):
    pl, clock = chibi
    pl.pause_scroll()  # nothing on screen yet
    assert pl.pose() is None
    _act(pl, clock, 700, 400, "pick")
    pl.pause_scroll()  # a click plays on
    assert pl.pose(clock.t + 0.1).anim == "pick" and pl.pose(clock.t + 0.1).index > pl.pose().index
    clock.t += 1
    pl.pause_scroll()
    assert pl.pose(clock.t + 0.3).anim == "idle"


def test_think_and_a_stop_still_end_the_pull(chibi):
    pl, clock = chibi
    _act(pl, clock, 900, 500, "scroll_down")
    clock.t += 2
    pl.mood("think")
    assert pl.pose(clock.t + 0.01).anim == "think"
    _act(pl, clock, 900, 500, "scroll_down")
    clock.t += 2
    pl.mood("confused")
    assert pl.pose(clock.t + 0.01).anim == "confused"


def test_the_first_spot_needs_no_walk(chibi):
    pl, clock = chibi
    a = pl.pack.animation("tap")
    assert pl.go(700, 300, "click") == pytest.approx(a.act / a.fps)
    assert pl.pose(clock.t).anim == "tap"


def test_short_trips_are_walked_long_ones_dashed_with_a_skid(chibi):
    pl, clock = chibi
    _act(pl, clock, 700, 400, "click")
    clock.t += 1
    delay = pl.go(800, 420, "click")  # short: a walk
    assert pl.pose(clock.t + 0.01).anim == "walk"
    clock.t += delay + 1
    delay = pl.go(100, 800, "click")  # over a third of the width: a dash, facing left, then a skid
    walkless = pl.pose(clock.t + 0.01)
    assert walkless.anim == "dash" and walkless.flip
    assert pl.pose(clock.t + player.DASH_MAX + 0.01).anim == "arrive"
    a, arrive = pl.pack.animation("tap"), pl.pack.animation("arrive")
    assert delay == pytest.approx(player.DASH_MAX + arrive.frames / arrive.fps + a.act / a.fps)


def test_trips_are_capped_so_runs_stay_quick(chibi):
    pl, clock = chibi
    _act(pl, clock, 200, 400, "move")
    clock.t += 1
    delay = pl.go(690, 400, "move")  # 490 px: just under the dash distance, a long walk
    assert delay == pytest.approx(player.WALK_MAX)
    mid = pl.pose(clock.t + player.WALK_MAX / 2)
    assert mid.anim == "walk" and 200 < mid.left + 60 < 690


def test_the_speed_setting_makes_everything_quicker(placeholder):
    clock = Clock()
    slow, fast = Player(placeholder, clock=clock), Player(placeholder, clock=clock, speed=2)
    for pl in (slow, fast):
        pl.go(300, 300)
    clock.t += 2
    assert fast.go(500, 300, "press") == pytest.approx(slow.go(500, 300, "press") / 2)


def test_a_click_animation_finishes_before_the_next_trip(chibi):
    pl, clock = chibi
    _act(pl, clock, 700, 400, "pick")  # at the act frame, the rest of Pick is still to play
    pick = pl.pack.animation("pick")
    left = (pick.frames - pick.act) / pick.fps
    pl.go(720, 400, "click")
    assert pl.pose(clock.t + left - 0.01).anim == "pick"
    assert pl.pose(clock.t + left + 0.01).anim == "walk"


def test_a_loop_is_cut_off_at_once(chibi):
    pl, clock = chibi
    _act(pl, clock, 700, 400, "click")
    clock.t += 1
    pl.mood("think")
    clock.t += 0.3
    assert pl.pose().anim == "think"
    pl.go(760, 400, "click")
    assert pl.pose(clock.t + 0.01).anim == "walk"


def test_moods_play_where_it_stands(chibi):
    pl, clock = chibi
    pl.mood("cheer")  # nowhere to stand yet: nothing
    assert pl.pose() is None
    _act(pl, clock, 700, 400, "click")
    clock.t += 1
    where = pl.pose()
    pl.mood("cheer")
    cheer = pl.pack.animation("cheer")
    assert pl.pose(clock.t + 0.01).anim == "cheer"
    after = pl.pose(clock.t + cheer.frames / cheer.fps + 0.01)
    assert after.anim == "idle" and (after.left, after.top) == (where.left, where.top)
    with pytest.raises(ValueError):
        pl.mood("dance")


@pytest.mark.parametrize("speed", [0.5, 1, 2])
def test_point_holds_its_last_frame_on_the_spot(placeholder, speed):
    clock = Clock()
    pl = Player(placeholder, clock=clock, speed=speed)
    _act(pl, clock, 700, 400, "point")  # the wait ends when the held frame shows
    point = pl.pack.animation("point")
    pose = pl.pose()
    assert pose.anim == "point" and pose.index == point.frames - 1
    assert abs(pl.tip()[0] - 700) <= 0.5 and abs(pl.tip()[1] - 400) <= 0.5
    assert pl.pose(clock.t - 0.01).index == point.frames - 2
    clock.t += 10
    assert pl.pose().index == point.frames - 1


def test_typing_loops_until_the_next_step(chibi):
    pl, clock = chibi
    _act(pl, clock, 700, 400, "type")
    clock.t += 5
    assert pl.pose().anim == "type"


def test_it_turns_round_rather_than_stand_off_the_edge(chibi):
    pl, clock = chibi
    # the placeholder reaches out in front of its feet: by the left edge, facing right (the default for a
    # first spot) would leave it standing outside the game, so it faces left
    _act(pl, clock, 4, 400, "click")
    assert pl.pose().flip
    w = pl.pack.size_at(pl.scale)[0]
    assert pl.pose().left + pl.pack.feet_x(pl.scale, True) >= w * player.EDGE - 0.5
    clock.t += 1
    _act(pl, clock, 1490, 400, "click")
    assert not pl.pose().flip
    clock.t += 1
    _act(pl, clock, 1400, 400, "click")  # a step back to the left: turns to walk that way
    assert pl.pose().flip


def test_the_figure_scales_with_the_game_window(placeholder):
    clock = Clock()
    pl = Player(placeholder, clock=clock, width=1120, height=630)
    assert pl.scale == pytest.approx(0.75, abs=0.01)
    clock.t += pl.go(500, 300, "press")
    tip = pl.tip()
    assert abs(tip[0] - 500) <= 0.5 and abs(tip[1] - 300) <= 0.5
    scene = ChibiScene(pl)
    *_, w, h, px = scene.picture(1120, 630, clock.t)
    assert (w, h) == (96, 96) and len(px) == w * h * 4


# --- the scene the overlay draws ---

def test_the_scene_cuts_the_figure_at_the_game_edges(chibi):
    pl, clock = chibi
    scene = ChibiScene(pl)
    assert scene.picture(1493, 840, clock.t) is None  # nothing yet
    clock.t += scene.go(4, 20, "click")  # in the top-left corner: part of the frame is outside
    key, left, top, w, h, px = scene.picture(1493, 840, clock.t)
    assert left == 0 and top == 0 and (w < 128 or h < 128) and len(px) == w * h * 4
    full = pl.pack.frame(pl.pose().anim, pl.pose().index, 1.0, pl.pose().flip)
    fl, ft = round(pl.pose().left), round(pl.pose().top)
    assert px[0:4] == full.pixels[((0 - ft) * 128 + (0 - fl)) * 4:((0 - ft) * 128 + (0 - fl)) * 4 + 4]
    assert scene.picture(1493, 840, clock.t)[0] == key  # same moment: same picture
    assert scene.status()["anim"] == "tap"


class FakeWindow:
    def __init__(self):
        self.view = overlay.GameView(100, 50, 1493, 840, True)
        self.shows, self.hides = [], 0

    def game(self):
        return self.view

    def show(self, view, canvas):
        self.shows.append((view.key(), canvas.width, canvas.height, bytes(canvas.pixels)))

    def hide(self):
        self.hides += 1

    def foreground_is_me(self):
        return False


def test_the_overlay_draws_a_frame_sized_window_that_moves_with_the_chibi(chibi):
    pl, clock = chibi
    o = overlay.Overlay(window=FakeWindow, scene=ChibiScene(pl), clock=clock)
    o.window = FakeWindow()
    o.tick()
    assert o.window.shows == [] and not o.shown
    assert o.go(700, 300, "click") > 0  # the chibi's wait, passed on to the input layer
    o.tick()
    (x, y, w, h), cw, ch, _ = o.window.shows[-1]
    pose = pl.pose()
    assert (x, y) == (100 + round(pose.left), 50 + round(pose.top)) and (w, h) == (cw, ch) == (128, 128)
    o.tick()
    assert len(o.window.shows) == 1  # nothing changed: nothing sent again
    clock.t += 0.2
    o.tick()
    assert len(o.window.shows) == 2  # the next frame
    o.window.view = overlay.GameView(100, 50, 1493, 840, False)
    o.tick()
    assert o.window.hides == 1 and not o.shown
    assert o.status()["scene"]["pack"] == "stickman"


def test_the_overlay_warms_the_frames_on_its_thread(chibi):
    pl, _ = chibi
    warmed = []

    class Scene(ChibiScene):
        def warm(self, stop=None):
            warmed.append(stop)

    o = overlay.Overlay(window=FakeWindow, scene=Scene(pl), fps=200)
    with o:
        for _ in range(100):
            if warmed:
                break
            __import__("time").sleep(0.01)
    assert warmed


# --- the demo ---

def test_the_demo_plays_every_animation_and_sends_nothing(placeholder):
    clock = Clock()
    pl = Player(placeholder, clock=clock)
    scene = ChibiScene(pl)
    seen, said = set(), []

    def wait(s):
        for _ in range(int(s * 30) + 1):
            pose = pl.pose(clock.t)
            if pose:
                seen.add(pose.anim)
            clock.t += min(s, 1 / 30)

    demo.run(scene, scene.mood, wait, 1493, 840, dwell=0.5, say=said.append)
    assert seen == set(pack.ANIMATIONS)
    assert len(said) == len(demo.steps(1493, 840))
