from e7ge.locator import Locator
from e7ge.overview import build_overview
from e7ge.save import load_save, parse_save


def _hero(overview, name):
    return next(h for h in overview["heroes"] if h["name"] == name)


def _slot(hero, slot):
    return next(s for s in hero["slots"] if s["slot"] == slot)


def test_load_save_reads_items_and_heroes(save_file):
    save = load_save(save_file)
    assert len(save.heroes) == 4
    helmet = next(i for i in save.items if i.ingame_id == "500")
    assert helmet.ingame_equipped_id is None  # "0" means nobody wears it
    assert helmet.equipped_by_name == "Ruele of Light"


def test_without_scan_heroes_link_to_units_by_vote(save_dict):
    ov = build_overview(parse_save(save_dict))
    assert {h["name"]: h["unitId"] for h in ov["heroes"]} == {
        "Ruele of Light": "1001", "Tamarinne": "1002", "Kise": "1003", "Bellona": None}


def test_slot_statuses(save_dict):
    ruele = _hero(build_overview(parse_save(save_dict)), "Ruele of Light")
    assert _slot(ruele, "Weapon")["status"] == "equipped"
    assert _slot(ruele, "Helmet")["status"] == "in_inventory"
    armor = _slot(ruele, "Armor")
    assert armor["status"] == "on_other_hero"
    assert armor["currentOwner"] == "Tamarinne"
    assert _slot(ruele, "Necklace")["status"] == "in_storage"
    assert _slot(ruele, "Necklace")["location"] is None
    assert _slot(ruele, "Ring")["status"] == "not_scanned"
    assert _slot(ruele, "Boots")["status"] == "empty"
    assert ruele["toEquip"] == 4
    assert ruele["equipped"] == 1


def test_finished_and_empty_heroes(save_dict):
    ov = build_overview(parse_save(save_dict))
    assert _hero(ov, "Kise")["toEquip"] == 0
    assert _hero(ov, "Kise")["equipped"] == 6
    assert _hero(ov, "Bellona")["assigned"] == 0


def test_locator_picks_the_sort_that_puts_the_item_highest(save_dict):
    # Speed sort for helmets (storage excluded): 400 (20), 700 (18, newer), 500 (18), 300 (18), ...
    # HP% sort: 800 (30%), then 500 (10%), so HP% puts it at index 1 and wins over speed (index 2).
    ruele = _hero(build_overview(parse_save(save_dict)), "Ruele of Light")
    loc = _slot(ruele, "Helmet")["location"]
    assert loc["sortBy"] == "HealthPercent"
    assert loc["index"] == 1
    assert loc["total"] == 7  # 2 Tamarinne/Kise helmets + Ruele's + 4 loose ones outside storage


def test_locator_ties_break_on_newest_id(save_dict):
    save = parse_save(save_dict)
    loc = Locator(save.items)
    helmet_300 = next(i for i in save.items if i.ingame_id == "300")
    helmet_700 = next(i for i in save.items if i.ingame_id == "700")
    assert loc.locate(helmet_700).index < loc.locate(helmet_300).index


def test_row_and_column():
    from e7ge.locator import Location
    assert Location("Speed", 0, 10).row_col(5) == (1, 1)
    assert Location("Speed", 7, 10).row_col(5) == (2, 3)
    assert Location("Speed", 7, 10).row_col(4) == (2, 4)


def test_old_saves_without_ingame_data_still_load():
    save = parse_save({"heroes": [{"id": "h", "name": "A", "equipment": {}}],
                       "items": [{"id": "x", "gear": "Boots", "main": {"type": "Speed", "value": 45},
                                  "substats": [], "equippedById": "h", "equippedByName": "A"}]})
    hero = build_overview(save)["heroes"][0]
    boots = next(s for s in hero["slots"] if s["slot"] == "Boots")
    assert boots["status"] == "not_scanned"


def test_write_json_retries_a_file_that_is_briefly_locked(monkeypatch):
    from e7ge import appdata
    real, calls = appdata.os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(appdata.os, "replace", flaky)
    monkeypatch.setattr(appdata.time, "sleep", lambda t: None)
    appdata.write_json("x.json", {"a": 1})
    assert appdata.read_json("x.json") == {"a": 1} and len(calls) == 3


def test_gear_to_reforge_follows_fribbels_rules(save_dict):
    """Level 85 gear needs a reforge (Gaveleet's never); below +15 it needs enhancing too."""
    ruele_id = next(h["id"] for h in save_dict["heroes"] if h["name"] == "Ruele of Light")
    planned = {i["gear"]: i for i in save_dict["items"] if i.get("equippedById") == ruele_id}
    planned["Weapon"]["level"] = 90  # reforged already
    planned["Helmet"]["enhance"] = 12  # enhance to +15, then reforge
    planned["Armor"]["name"] = "Gaveleet's Armor"  # can't be reforged
    ruele = _hero(build_overview(parse_save(save_dict)), "Ruele of Light")
    needs = {s["slot"]: s["item"]["needs"] for s in ruele["slots"] if s["item"]}
    assert needs["Weapon"] == []
    assert needs["Helmet"] == ["enhance", "reforge"]
    assert needs["Armor"] == []
    assert needs["Necklace"] == ["reforge"]
    assert ruele["toReforge"] == len(needs) - 3  # the +12 helmet can't be reforged yet
    assert ruele["toEnhance"] == 1
    assert ruele["upgrades"] == len(needs) - 2  # Fribbels' "Upg": reforge or enhance


def test_upgrades_on_its_own():
    from e7ge.overview import upgrades
    from e7ge.save import Item
    base = {"gear": "Ring", "level": 85, "enhance": 15, "name": "Ring"}
    assert upgrades(Item.from_json(base)) == ["reforge"]
    assert upgrades(Item.from_json({**base, "level": 88})) == []
    assert upgrades(Item.from_json({**base, "level": 72, "enhance": 9})) == ["enhance"]


def test_rank_is_the_place_in_fribbels_hero_list(save_dict):
    ov = build_overview(parse_save(save_dict))
    order = [h["name"] for h in save_dict["heroes"]]
    assert {h["name"]: h["rank"] for h in ov["heroes"]} == {n: i for i, n in enumerate(order, 1)}


def test_the_substat_changed_in_game_is_marked(save_dict):
    """Like Fribbels, the one substat changed in game (a Modification) is marked on the item."""
    ruele_id = next(h["id"] for h in save_dict["heroes"] if h["name"] == "Ruele of Light")
    weapon = next(i for i in save_dict["items"] if i.get("equippedById") == ruele_id and i["gear"] == "Weapon")
    weapon["substats"][1]["modified"] = True
    ruele = _hero(build_overview(parse_save(save_dict)), "Ruele of Light")
    subs = _slot(ruele, "Weapon")["item"]["substats"]
    assert [s.get("modified", False) for s in subs] == [i == 1 for i in range(len(subs))]
