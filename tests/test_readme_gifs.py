"""tools/chibi/readme_gifs.py: the README's run plays to the end with the app's own player (no Pillow needed
for the plan), and with Pillow both GIFs are written."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "chibi"))

import readme_gifs  # noqa: E402
from e7ge.chibi.pack import Pack  # noqa: E402
from e7ge.chibi.player import Player  # noqa: E402


def test_the_run_picks_three_pieces_changes_once_and_cheers():
    pack = Pack.load(readme_gifs.PACK, "stickman")
    clock, events = [0.0], []
    player = Player(pack, clock=lambda: clock[0], width=readme_gifs.W, height=readme_gifs.H + readme_gifs.FLOOR,
                    size=readme_gifs.SIZE)
    state, last = readme_gifs.Run(), 0.0
    dialog_seen = False
    for wake in readme_gifs.plan_run(player, clock, events):
        assert wake >= last
        last = clock[0] = wake
        while events and events[0][0] <= wake:
            events.pop(0)[1](state, wake)
            dialog_seen |= state.dialog
        assert player.pose(wake) is not None
    assert dialog_seen and not state.dialog
    assert state.finished and state.caption == "Finished: 6 of 6"
    assert sorted(state.done) == sorted(readme_gifs.gearlist.SLOTS)
    assert player.pose(last).anim == "cheer"
    assert 8 < last < 30  # a GIF short enough for the README


def test_both_gifs_are_written(tmp_path):
    pytest.importorskip("PIL")
    readme_gifs.main(["--out", str(tmp_path)])
    for name in ("equip-animated.gif", "stickman-moves.gif"):
        data = (tmp_path / name).read_bytes()
        assert data[:6] == b"GIF89a" and len(data) < 2_000_000
