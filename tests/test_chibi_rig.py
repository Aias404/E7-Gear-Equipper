"""The chibi rig (tools/chibi): the fourteen animations, the pack.json it writes, and the placeholder pack."""

import json
import shutil
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "chibi"))

import animations  # noqa: E402
import rig  # noqa: E402

PLACEHOLDER = ROOT / "tools" / "chibi" / "placeholder"
PACK = ROOT / "src" / "e7ge" / "chibi" / "placeholder"

# the plan's table: name -> (frames, how it plays)
PLAN = {
    "idle": (6, "loop"), "walk": (8, "loop"), "dash": (6, "loop"), "arrive": (4, "once"),
    "pick": (6, "once"), "press": (6, "once"), "confirm": (6, "once"), "tap": (4, "once"),
    "pull": (6, "once"), "type": (6, "loop"),
    "think": (6, "loop"), "point": (4, "hold"), "cheer": (8, "once"), "confused": (6, "once"),
}


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", head[16:24])


def test_the_fourteen_animations_follow_the_plan():
    assert {a.name: (a.frames, a.play) for a in animations.ANIMATIONS} == PLAN
    for a in animations.ANIMATIONS:
        if a.group in ("clicking", "scrolling"):
            assert a.act is not None and 0 <= a.act < a.frames, a.name
        else:
            assert a.act is None, a.name


def test_keys_ease_between_and_hold_outside():
    track = animations.keys(0, 0, 4, 10)
    assert rig.sample(track, -1, 5) == 0
    assert rig.sample(track, 2, 5) == pytest.approx(5)
    assert 0 < rig.sample(track, 1, 5) < 2.5  # eased: slow out of a key
    assert rig.sample(track, 9, 5) == 10
    assert rig.sample(None, 3, 7) == 7
    assert rig.sample(3, 3, 7) == 3


def test_matrices_turn_around_the_pivot():
    m = rig.local((10, 10), {"rot": 90, "x": 0, "y": 0, "sx": 1, "sy": 1})
    assert rig.apply(m, (10, 10)) == pytest.approx((10, 10))
    assert rig.apply(m, (10, 20)) == pytest.approx((0, 10))  # an arm hanging down swings back at +90
    back = rig.mul(rig.invert(m), m)
    assert back == pytest.approx(rig.IDENTITY)


def test_committed_pack_matches_the_rig():
    """pack.json in the app is what the rig makes from the placeholder (rebuild after changing either)."""
    made = rig.pack_info(rig.load_character(PLACEHOLDER), rig.load_fx())
    assert json.loads((PACK / "pack.json").read_text(encoding="utf-8")) == json.loads(rig.dumps(made))


def test_committed_strips_have_every_frame():
    info = json.loads((PACK / "pack.json").read_text(encoding="utf-8"))
    size = info["frameSize"][0]
    assert set(info["animations"]) == set(PLAN)
    for name, entry in info["animations"].items():
        assert png_size(PACK / entry["file"]) == (size * entry["frames"], size), name


def test_hotspots_stay_in_the_frame_and_the_click_frames_reach_out():
    info = rig.pack_info(rig.load_character(PLACEHOLDER), rig.load_fx())
    size = info["frameSize"][0]
    for name, entry in info["animations"].items():
        assert len(entry["hotspots"]) == entry["frames"]
        for x, y in entry["hotspots"]:
            assert 0 <= x < size and 0 <= y < size, name
    rest_x = info["hotspot"][0]
    for name in ("press", "tap"):
        entry = info["animations"][name]
        assert entry["hotspots"][entry["act"]][0] > rest_x + 15, name  # the hand is stretched forward
    assert info["animations"]["pull"]["reverseFor"] == "up"
    assert info["animations"]["walk"]["speed"] > 0
    assert info["animations"]["dash"]["speed"] > info["animations"]["walk"]["speed"]


def test_the_stamp_comes_down_upright_on_the_confirm_click():
    character, fx = rig.load_character(PLACEHOLDER), rig.load_fx()
    anim = animations.BY_NAME["confirm"]
    p = rig.pose(character, fx, anim, anim.act)
    m, alpha = p["fx"]["stamp"]
    assert alpha == 1
    angle = rig.math.degrees(rig.math.atan2(m[3], m[0]))
    assert abs(angle) < 1
    assert rig.hotspot(character, fx, anim, anim.act) == pytest.approx(rig.point(character, fx, p["bones"], p["fx"], "stamp.face"))


def _copy_placeholder(tmp_path) -> Path:
    folder = tmp_path / "hero"
    shutil.copytree(PLACEHOLDER, folder, ignore=shutil.ignore_patterns("*.svg"))
    return folder


def _edit_rig(folder: Path, change):
    data = json.loads((folder / "rig.json").read_text(encoding="utf-8"))
    change(data)
    (folder / "rig.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("change, message", [
    (lambda d: d["bones"].pop("arm_b"), "lacks the bones arm_b"),
    (lambda d: d["points"].pop("tip"), "lacks the points tip"),
    (lambda d: d["bones"]["head"].update(image="parts/nope.png"), "parts/nope.png not found"),
    (lambda d: d["bones"]["torso"].update(parent="head"), "its own ancestor"),
    (lambda d: d["bones"]["head"].update(parent="hat"), "'hat' is not a bone"),
])
def test_a_broken_rig_is_explained(tmp_path, change, message):
    folder = _copy_placeholder(tmp_path)
    _edit_rig(folder, change)
    with pytest.raises(rig.RigError, match=message):
        rig.load_character(folder)


def test_an_extra_bone_follows_its_parent(tmp_path):
    """A hero's weapon or cape is an extra bone; the animations don't name it, so it moves with its parent."""
    folder = _copy_placeholder(tmp_path)
    _edit_rig(folder, lambda d: d["bones"].update(sword={"parent": "arm_b", "pivot": [49, 90]}))
    character, fx = rig.load_character(folder), rig.load_fx()
    p = rig.pose(character, fx, animations.BY_NAME["walk"], 2)
    assert p["bones"]["sword"] == pytest.approx(p["bones"]["arm_b"])


def test_build_draws_strips_with_the_hand_on_the_hotspot(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    chosen = [animations.BY_NAME["tap"], animations.BY_NAME["confirm"]]
    info = rig.build(PLACEHOLDER, tmp_path / "pack", chosen)
    assert set(info["animations"]) == {"tap", "confirm"}
    for name, entry in info["animations"].items():
        strip = Image.open(tmp_path / "pack" / entry["file"])
        assert strip.size == (128 * entry["frames"], 128) and strip.mode == "RGBA"
        f = entry["act"]
        hx, hy = entry["hotspots"][f]
        near = strip.crop((f * 128 + round(hx) - 3, round(hy) - 3, f * 128 + round(hx) + 4, round(hy) + 4))
        assert near.getchannel("A").getextrema()[1] > 100, name  # the fingertip / stamp is drawn there
    gif, sheet = rig.preview(tmp_path / "pack", tmp_path / "preview", seconds=0.5)
    assert gif.is_file() and sheet.is_file()
