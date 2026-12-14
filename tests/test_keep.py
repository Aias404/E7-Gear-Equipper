"""Keeping gear changed in game as the hero's build (Henwei 2026-12-14), and the export of it."""

import json

import pytest

from e7ge import moves
from e7ge.overview import build_overview
from e7ge.save import parse_save
from e7ge.scanner.convert import convert_response
from sample_scan import raw_item, response_for

RUELE, TAMA = "hero-ruele", "hero-tama"


def _scan(save_dict, moved=None, extra=()):
    return convert_response(response_for(save_dict, moved, extra))


def _ingame(save_dict, gear, hero_id):
    return next(i["ingameId"] for i in save_dict["items"] if i["gear"] == gear and i.get("equippedById") == hero_id)


def _worn(scan, unit):
    return {d["gear"]: d for d in scan["items"] if d["ingameEquippedId"] == unit}


def _hero(ov, name):
    return next(h for h in ov["heroes"] if h["name"] == name)


def _slot(ov, name, slot):
    return next(s for s in _hero(ov, name)["slots"] if s["slot"] == slot)


def test_keeping_a_piece_from_the_inventory_replaces_the_planned_one(save_dict):
    save = parse_save(save_dict)
    scan = _scan(save_dict, {"400": "1001"})  # Ruele wears helmet 400 in game, not the planned 500
    before = build_overview(save, scan)
    assert _slot(before, "Ruele of Light", "Helmet")["status"] == "in_inventory"
    keeps = moves.make_keep(save, [], RUELE, _worn(scan, "1001"), ["Helmet"])
    ov = build_overview(save, scan, {"keeps": keeps})
    helmet = _slot(ov, "Ruele of Light", "Helmet")
    assert helmet["item"]["ingameId"] == "400" and helmet["status"] == "equipped" and helmet["kept"]
    assert _hero(ov, "Ruele of Light")["kept"] == ["Helmet"]
    assert _hero(ov, "Ruele of Light")["stats"] == {}  # Fribbels' stats were for the old build
    assert _slot(ov, "Ruele of Light", "Armor")["item"]["ingameId"] == "600"  # other slots untouched

    out = json.loads(json.dumps(moves.export_fribbels_save(save, [], scan, keeps)))
    by_ingame = {i.get("ingameId"): i for i in out["items"]}
    assert by_ingame["400"]["equippedById"] == RUELE
    assert by_ingame["500"]["equippedById"] is None
    ruele = next(h for h in out["heroes"] if h["id"] == RUELE)
    assert ruele["equipment"]["Helmet"]["ingameId"] == "400"
    # Once Fribbels loaded the export, the keep is done and drops out.
    assert moves.valid_keeps(parse_save(out), keeps) == []
    assert moves.valid_keeps(save, keeps) == keeps


def test_keeping_another_heros_planned_piece_takes_it_off_their_plan(save_dict):
    save = parse_save(save_dict)
    tama_weapon = _ingame(save_dict, "Weapon", TAMA)
    scan = _scan(save_dict, {tama_weapon: "1001"})
    keeps = moves.make_keep(save, [], RUELE, _worn(scan, "1001"), ["Weapon"])
    assert keeps[0]["from"] == {"Weapon": "Tamarinne"}
    ov = build_overview(save, scan, {"keeps": keeps})
    weapon = _slot(ov, "Ruele of Light", "Weapon")
    assert weapon["item"]["ingameId"] == tama_weapon and weapon["keptFrom"] == "Tamarinne"
    assert _slot(ov, "Tamarinne", "Weapon")["item"] is None
    out = moves.export_fribbels_save(save, [], scan, keeps)
    tama = next(h for h in out["heroes"] if h["id"] == TAMA)
    assert "Weapon" not in tama["equipment"] and len(tama["equipment"]) == 3
    old_weapon = _ingame(save_dict, "Weapon", RUELE)
    assert next(i for i in out["items"] if i.get("ingameId") == old_weapon)["equippedById"] is None
    assert moves.valid_keeps(parse_save(out), keeps) == []


def test_a_piece_fribbels_doesnt_have_is_added_by_the_export(save_dict):
    save = parse_save(save_dict)
    new_boots = raw_item({"ingameId": "9999", "gear": "Boots", "op": [["speed", 45], ["speed", 12]], "name": "New boots"},
                         owner=1001)
    scan = _scan(save_dict, extra=[new_boots])
    keeps = moves.make_keep(save, [], RUELE, _worn(scan, "1001"))  # every worn slot
    # The weapon was the plan already: nothing to keep there.
    assert set(keeps[0]["slots"]) == {"Boots"} and "9999" in keeps[0]["items"]
    ov = build_overview(save, scan, {"keeps": keeps})
    assert _hero(ov, "Ruele of Light")["kept"] == ["Boots"]
    assert _slot(ov, "Ruele of Light", "Boots")["status"] == "equipped"
    out = json.loads(json.dumps(moves.export_fribbels_save(save, [], scan, keeps)))
    added = [i for i in out["items"] if i.get("ingameId") == "9999"]
    assert len(added) == 1 and added[0]["equippedById"] == RUELE and added[0]["id"] == moves.new_item_id("9999")
    assert added[0]["substats"][0]["type"] == "Speed"
    assert len(out["items"]) == len(save_dict["items"]) + 1
    assert next(h for h in out["heroes"] if h["id"] == RUELE)["equipment"]["Boots"]["ingameId"] == "9999"
    assert moves.valid_keeps(parse_save(out), keeps) == []


def test_latest_keep_wins_and_undo(save_dict):
    save = parse_save(save_dict)
    scan = _scan(save_dict, {"400": "1001"})
    keeps = moves.make_keep(save, [], RUELE, _worn(scan, "1001"), ["Helmet"])
    # Later the helmet went to Kise in game and is kept there: Ruele's keep of it goes.
    scan2 = _scan(save_dict, {"400": "1003"})
    keeps = moves.make_keep(save, keeps, "hero-kise", _worn(scan2, "1003"), ["Helmet"])
    assert [k["heroId"] for k in keeps] == ["hero-kise"]
    assert moves.undo_keep(keeps, "hero-kise", "Helmet") == []
    keeps = moves.make_keep(save, [], RUELE, _worn(_scan(save_dict, {"400": "1001", "700": "1001"}), "1001"))
    assert moves.undo_keep(keeps, RUELE) == []


def test_keep_needs_worn_gear(save_dict):
    save = parse_save(save_dict)
    with pytest.raises(ValueError, match="wears nothing"):
        moves.make_keep(save, [], RUELE, {}, ["Ring"])


def test_keep_on_top_of_a_move(save_dict):
    save = parse_save(save_dict)
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    scan = _scan(save_dict, {"400": "1003"})
    shown = moves.apply_moves(save, m)
    keeps = moves.make_keep(shown, [], "hero-kise", _worn(scan, "1003"), ["Helmet"])
    ov = build_overview(save, scan, {"moves": m, "keeps": keeps})
    assert _slot(ov, "Kise", "Helmet")["item"]["ingameId"] == "400"
    assert _slot(ov, "Kise", "Armor")["item"]["ingameId"] == "600"  # the moved build stays for the rest
    out = moves.export_fribbels_save(save, m, scan, keeps)
    assert next(i for i in out["items"] if i.get("ingameId") == "500")["equippedById"] is None
    assert next(i for i in out["items"] if i.get("ingameId") == "400")["equippedById"] == "hero-kise"
    # Once Fribbels has loaded the export, the move and the keep are both done, and Kise plans one helmet.
    settings = {"moves": m, "keeps": keeps}
    loaded = parse_save(json.loads(json.dumps(out)))
    assert moves.reconcile(loaded, settings) and settings["moves"] == [] and settings["keeps"] == []
    after = build_overview(loaded, scan, settings)
    assert _slot(after, "Kise", "Helmet")["item"]["ingameId"] == "400"
    assert sum(i.equipped_by_id == "hero-kise" and i.gear == "Helmet" for i in loaded.items) == 1


def test_keeping_a_move_targets_old_piece(save_dict):
    """After moving Ruele's build to Kise, Kise still wears her own old weapon: keep that."""
    save = parse_save(save_dict)
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    scan = _scan(save_dict)
    kise_weapon = _ingame(save_dict, "Weapon", "hero-kise")
    keeps = moves.make_keep(moves.apply_moves(save, m), [], "hero-kise", _worn(scan, "1003"), ["Weapon"])
    settings = {"moves": m, "keeps": keeps}
    assert not moves.reconcile(save, settings) and settings["keeps"] == keeps  # not taken for done
    ov = build_overview(save, scan, settings)
    assert _slot(ov, "Kise", "Weapon")["item"]["ingameId"] == kise_weapon and _slot(ov, "Kise", "Weapon")["kept"]
    assert _slot(ov, "Kise", "Helmet")["item"]["ingameId"] == "500"
    out = json.loads(json.dumps(moves.export_fribbels_save(save, m, scan, keeps)))
    loaded = parse_save(out)
    assert moves.reconcile(loaded, settings) and settings["moves"] == [] and settings["keeps"] == []
    kise = {i.gear: i.ingame_id for i in loaded.items if i.equipped_by_id == "hero-kise"}
    assert kise["Weapon"] == kise_weapon and kise["Helmet"] == "500" and len(kise) == 5


def test_keeping_fribbels_piece_again_drops_the_keep(save_dict):
    save = parse_save(save_dict)
    keeps = moves.make_keep(save, [], RUELE, _worn(_scan(save_dict, {"400": "1001"}), "1001"), ["Helmet"])
    back = _worn(_scan(save_dict, {"500": "1001"}), "1001")  # the planned helmet is on again
    assert moves.make_keep(save, keeps, RUELE, back, ["Helmet"]) == []
    with pytest.raises(ValueError, match="already its planned"):
        moves.make_keep(save, [], RUELE, back, ["Helmet"])


def test_reconcile_drops_keeps_fribbels_has(save_dict):
    save = parse_save(save_dict)
    scan = _scan(save_dict, {"400": "1001"})
    keeps = moves.make_keep(save, [], RUELE, _worn(scan, "1001"), ["Helmet"])
    settings = {"keeps": keeps}
    assert not moves.reconcile(save, settings)
    out = moves.export_fribbels_save(save, [], scan, keeps)
    assert moves.reconcile(parse_save(out), settings) and settings["keeps"] == []


def test_keeping_every_worn_slot_of_a_move_target_keeps_the_move(save_dict):
    """Move Ruele's build to Kise, then keep all Kise wears: the move still takes the build off Ruele."""
    save = parse_save(save_dict)
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    scan = _scan(save_dict)
    keeps = moves.make_keep(moves.apply_moves(save, m), [], "hero-kise", _worn(scan, "1003"))
    settings = {"moves": m, "keeps": keeps}
    assert not moves.reconcile(save, settings) and settings["moves"] == m and settings["keeps"] == keeps
    ov = build_overview(save, scan, settings)
    assert all(s["item"] is None for s in _hero(ov, "Ruele of Light")["slots"])
    assert _hero(ov, "Kise")["kept"] == ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"]
    loaded = parse_save(json.loads(json.dumps(moves.export_fribbels_save(save, m, scan, keeps))))
    assert moves.reconcile(loaded, settings) and settings["moves"] == [] and settings["keeps"] == []
    assert not [i for i in loaded.items if i.equipped_by_id == RUELE]
    kise = [i for i in loaded.items if i.equipped_by_id == "hero-kise"]
    assert len(kise) == 6 and all(i.ingame_equipped_id == "1003" for i in kise)
