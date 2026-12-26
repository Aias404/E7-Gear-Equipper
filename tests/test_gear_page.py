"""The Gear page: every piece, and values corrected by hand (scanner/edits.py)."""

import copy

import pytest
import sample_scan

from e7ge import appdata, plan as plans, scanner
from e7ge.save import parse_save
from e7ge.scanner import edits
from e7ge.scanner.convert import convert_response
from e7ge.server import AppState


@pytest.fixture
def gear(save_dict, tmp_path):
    """(result of a gear load, in-game ID of one piece, values as the page sends them)"""
    result = convert_response(sample_scan.response_for(save_dict))
    scanner.save_scan(copy.deepcopy(result), "scanner")
    item = next(d for d in result["items"] if d["gear"] == "Ring")
    subs = [{"type": t, "value": v, "rolls": 1} for t, v in
            (("Speed", 4), ("Attack", 40), ("CriticalHitChancePercent", 5), ("HealthPercent", 8))]
    return result, item["ingameId"], {"set": "HitSet", "rank": "Epic", "level": 88, "enhance": 15,
                                      "main": {"type": "AttackPercent", "value": 65}, "substats": subs}


def piece(gid):
    return next(d for d in scanner.load_scan()["items"] if d["ingameId"] == gid)


def edited():
    return scanner.load_scan().get("edited", [])


def test_a_correction_outlives_a_gear_load_but_not_a_change_in_the_game(gear):
    result, gid, values = gear
    scanner.edit_gear(gid, values)
    assert piece(gid)["level"] == 88 and edited() == [gid]
    scanner.save_scan(copy.deepcopy(result), "game start")
    assert piece(gid)["set"] == "HitSet"
    unit = result["heroes"][0]["unitId"]
    assert scanner.record_equip(gid, unit)  # an equip writes the scan: the game's own values must stay in it
    assert edited() == [gid] and piece(gid)["ingameEquippedId"] == unit
    assert next(d for d in scanner._load_raw()["items"] if d["ingameId"] == gid)["level"] == 85

    changed = copy.deepcopy(result)
    next(d for d in changed["items"] if d["ingameId"] == gid)["level"] = 90  # reforged in the game
    scanner.save_scan(changed, "game start")
    assert piece(gid)["level"] == 90 and edited() == []


def test_back_to_the_games_values(gear):
    _, gid, values = gear
    before = piece(gid)
    scanner.edit_gear(gid, values)
    scanner.edit_gear(gid, None)
    assert piece(gid) == before


def test_the_search_uses_the_correction(gear, save_dict):
    _, gid, values = gear
    scanner.edit_gear(gid, values)
    save, scan = parse_save(save_dict), scanner.load_scan()
    found = next(i for i in plans.current_gear(save, scan)[0].items if i.ingame_id == gid)
    assert (found.level, found.main["value"], found.set) == (88, 65, "HitSet")


def test_locked_gear(gear, save_dict):
    """Fribbels' locks come along with the plan; from then on the app has its own."""
    _, gid, _ = gear
    first, free = save_dict["items"][0], next(i for i in save_dict["items"] if not i.get("equippedById"))
    free["locked"] = True
    plan = plans.carry_over(parse_save(save_dict), {}, scanner.load_scan())
    assert {d["ingameId"] for d in scanner.load_scan()["items"] if d.get("locked")} == {free["ingameId"]}
    edits.lock([gid])
    edits.lock([free["ingameId"]], False)
    now = {i.ingame_id: i.locked for i in plans.current_gear(plan, scanner.load_scan())[0].items}
    assert now[gid] and not now[free["ingameId"]] and not now[first["ingameId"]]
    appdata.write_json(edits.LOCKS_FILE, gid)  # not a list: no locks, instead of one for each of its characters
    assert edits.locked() == set()


@pytest.mark.parametrize("change", [
    {"set": "NoSet"}, {"rank": "Unknown"}, {"level": 0}, {"level": "88"}, {"enhance": 16}, {"main": None},
    {"main": {"type": "AttackPercent", "value": 0}}, {"main": {"type": "Speed", "value": 45}}, {"substats": []},
    {"substats": [{"type": "Speed", "value": 4, "rolls": 1}] * 4}, {"substats": [{"type": ["x"]}] * 4},
])
def test_values_a_piece_cant_have_are_refused(gear, change):
    _, gid, values = gear
    with pytest.raises(ValueError):
        scanner.edit_gear(gid, {**values, **change})
    assert edited() == []


def test_gear_page_lists_every_piece_and_says_which_need_a_look(gear):
    result, gid, values = gear
    next(d for d in result["items"] if d["ingameId"] == gid)["level"] = 0
    scanner.save_scan(result, "scanner")
    state = AppState(None)
    page = state.gear()
    row = next(i for i in page["items"] if i["ingameId"] == gid)
    assert page["canEdit"] and len(page["items"]) == len(result["items"]) and row["look"]
    scanner.edit_gear(gid, values)
    row = next(i for i in state.gear()["items"] if i["ingameId"] == gid)
    assert row["edited"] and not row["look"] and row["setName"] == "HitSet"
