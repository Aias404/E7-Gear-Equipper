"""Recording while watching: frames around a change are saved, every read is logged."""

import json

import pytest

from e7ge.reader import gearlist


def _img(np, level=80):
    return np.full((840, 1493, 3), level, np.uint8)


def _shown(**kw):
    return gearlist.GearListScreen(1493, 840, True, title="Manage Equipment", **kw)


def _recorder(tmp_path, now, **kw):
    from e7ge.reader import record
    return record.Recorder(tmp_path, clock=lambda: now[0], background=False, **kw)


def test_saves_the_frames_before_and_after_a_change(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    now = [0.0]
    rec = _recorder(tmp_path, now, before=1.0, after=0.5)
    for _ in range(10):  # 2 s of nothing happening: only the last second stays in memory
        assert rec.add(_img(np), _shown(), {}) == []
        now[0] += 0.2
    assert rec.saved == 0
    assert rec.add(_img(np, 20), _shown(covered=True), {}) == ["covered"]  # frame 11
    assert rec.saved == 7  # frames 5..11: the second before (kept from the last prune), and the change
    for _ in range(5):  # 0.5 s after it is saved too, then saving stops
        now[0] += 0.2
        rec.add(_img(np, 20), _shown(covered=True), {})
    names = sorted(p.name for p in rec.folder.glob("frame-*.png"))
    assert names[0] == "frame-00005.png" and names[-1] == "frame-00013.png" and len(names) == 9
    lines = [json.loads(line) for line in (rec.folder / "log.jsonl").read_text().splitlines()]
    assert len(lines) == 16 and lines[10]["event"] == ["covered"] and "event" not in lines[11]
    assert lines[0]["spots"] == [80.0, 80.0, 80.0] and lines[0]["change"] is False
    assert rec.status() == {"folder": str(rec.folder), "name": rec.folder.name, "frames": 9, "events": 1}


def test_an_equip_and_a_new_wearer_are_events(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    now = [0.0]
    rec = _recorder(tmp_path, now)
    details = {"set": "SpeedSet", "gear": "Ring", "main": {"value": "60"}, "equipped": True, "wornBy": "Kise"}
    rec.add(_img(np), _shown(details=details), {})
    assert rec.add(_img(np), _shown(details={**details, "wornBy": "Aki"}), {"recorded": "Ring"}) == ["wornBy", "recorded"]
    last = json.loads((rec.folder / "log.jsonl").read_text().splitlines()[-1])
    assert last["selected"] == "SpeedSet Ring 60" and last["recorded"] == "Ring"


def test_frames_per_session_are_capped_and_old_sessions_removed(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import record
    for n in range(record.KEEP_SESSIONS + 2):
        (tmp_path / f"watch-2000-01-0{n}-000000").mkdir()
    now = [0.0]
    rec = _recorder(tmp_path, now, max_frames=3)
    for k in range(6):
        rec.add(_img(np, 80 if k % 2 else 20), _shown(covered=bool(k % 2)), {})
        now[0] += 0.2
    assert rec.saved == 3 and len(list(rec.folder.glob("*.png"))) == 3
    assert len([p for p in tmp_path.glob("watch-*")]) == record.KEEP_SESSIONS


def test_background_writer_saves_the_frames(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import record
    now = [0.0]
    rec = record.Recorder(tmp_path, clock=lambda: now[0])
    rec.add(_img(np), _shown(), {})
    rec.add(_img(np), _shown(covered=True), {})
    rec.flush()
    assert len(list(rec.folder.glob("*.png"))) == 2


def test_watcher_reports_recording_and_survives_a_broken_recorder(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge.reader import watch

    class Live:
        def read(self, img):
            return _shown(), False

    class Broken:
        def add(self, *a):
            raise OSError("disk full")

        def status(self):
            return {"folder": None, "name": None, "frames": 0, "events": 0}

    pixels = np.full((840, 1493, 4), 80, np.uint8).tobytes()
    w = watch.Watcher(lambda s: {"messages": []}, grab=lambda: (1493, 840, pixels), recorder=Broken())
    w.tick(Live(), None, False)
    st = w.status()
    assert st["result"] == {"messages": []} and st["recording"]["error"] == "Recording stopped: disk full"
