import json

import pytest

from e7ge import moves
from e7ge.overview import build_overview
from e7ge.save import parse_save


def _hero(ov, name):
    return next(h for h in ov["heroes"] if h["name"] == name)


def _planned(ov, name):
    return {s["slot"]: s["item"]["id"] for s in _hero(ov, name)["slots"] if s["item"]}


def test_move_build_to_another_hero(save_dict):
    next(h for h in save_dict["heroes"] if h["name"] == "Kise").update(atk=900, hp=9000)
    save = parse_save(save_dict)
    before = build_overview(save)
    ruele_build = _planned(before, "Ruele of Light")
    kise_old = _planned(before, "Kise")
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    assert m[0]["sourceName"] == "Ruele of Light" and m[0]["targetName"] == "Kise"
    ov = build_overview(save, None, {"moves": m})
    assert _planned(ov, "Kise") == ruele_build  # Kise has every Ruele piece; Kise's own pieces are off the plan
    assert _planned(ov, "Ruele of Light") == {}
    assert _hero(before, "Kise")["stats"] and _hero(ov, "Kise")["stats"] == {}  # Fribbels' stats were for the old build
    assert _hero(ov, "Kise")["movedFrom"] == "Ruele of Light"
    assert _hero(ov, "Ruele of Light")["movedTo"] == "Kise"
    assert not set(kise_old.values()) & set(_planned(ov, "Kise").values())
    # Ruele's armor is still worn by Tamarinne in game, so Kise has to take it from her.
    armor = next(s for s in _hero(ov, "Kise")["slots"] if s["slot"] == "Armor")
    assert armor["status"] == "on_other_hero" and armor["currentOwner"] == "Tamarinne"


def test_moving_again_chains_and_moving_home_undoes(save_dict):
    save = parse_save(save_dict)
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    m = moves.make_move(save, m, "hero-kise", "hero-tama")  # move the build Kise shows now
    assert len(m) == 1 and m[0]["sourceHeroId"] == "hero-ruele" and m[0]["targetHeroId"] == "hero-tama"
    ov = build_overview(save, None, {"moves": m})
    assert len(_planned(ov, "Kise")) == 6  # Kise got her own build back
    assert moves.make_move(save, m, "hero-tama", "hero-ruele") == []
    assert moves.undo_move(m, "hero-tama") == []


def test_cannot_move_to_hero_missing_from_fribbels_or_without_build(save_dict):
    save = parse_save(save_dict)
    with pytest.raises(ValueError, match="Heroes tab"):
        moves.make_move(save, [], "hero-ruele", "hero-moro")
    with pytest.raises(ValueError, match="no optimizer build"):
        moves.make_move(save, [], "hero-empty", "hero-kise")


def test_export_is_a_fribbels_save_with_the_move_and_prunes_itself(save_dict):
    save = parse_save(save_dict)
    m = moves.make_move(save, [], "hero-ruele", "hero-kise")
    out = json.loads(json.dumps(moves.export_fribbels_save(save, m)))
    assert set(out) == {"heroes", "items"} and len(out["items"]) == len(save_dict["items"])
    ruele_items = [i for i in save_dict["items"] if i.get("equippedById") == "hero-ruele"]
    by_id = {i["id"]: i for i in out["items"]}
    assert all(by_id[i["id"]]["equippedById"] == "hero-kise" and by_id[i["id"]]["equippedByName"] == "Kise"
               for i in ruele_items)
    heroes = {h["id"]: h for h in out["heroes"]}
    assert heroes["hero-ruele"]["equipment"] == {}
    assert heroes["hero-kise"]["equipment"]["Helmet"]["id"] == "uuid-2"
    assert heroes["hero-ruele"]["atk"] == 1200  # everything else kept as it was
    # Once Fribbels has loaded the export, the move is done and drops out.
    assert moves.valid_moves(parse_save(out), m) == []
    assert moves.valid_moves(save, m) == m


def test_created_hero_adopts_only_a_copy_added_after_it(save_dict):
    from e7ge.save import Hero
    save = parse_save(save_dict)
    info = {"rarity": 5, "attribute": "fire", "role": "warrior"}
    # Fribbels already had one Aki (another game unit) when this one was created: still a new hero.
    first = Hero.from_json({"id": "aki-old", "name": "Aki"})
    save.heroes.append(first)
    c = moves.new_hero("Aki", info, "2002", known_ids=["aki-old"])
    m = moves.make_move(moves.add_created(save, [c]), [], "hero-ruele", c["id"])
    created, mv, links = moves.adopt_fribbels_copies(save, [c], m, {c["id"]: "2002", "aki-old": "2001"})
    assert created == [c] and mv == m

    # A second Aki shows up in Fribbels: that one is ours.
    save.heroes.append(Hero.from_json({"id": "aki-new", "name": "Aki"}))
    created, mv, links = moves.adopt_fribbels_copies(save, [c], m, {c["id"]: "2002", "aki-old": "2001"})
    assert created == [] and mv[0]["targetHeroId"] == "aki-new" and mv[0]["targetName"] == "Aki"
    assert links == {"aki-new": "2002", "aki-old": "2001"}
    assert m[0]["targetHeroId"] == c["id"]  # inputs untouched
    # The two copies had swapped builds: ours goes to the copy it is linked to now.
    assert moves.adopt_fribbels_copies(save, [c], m, {c["id"]: "2001", "aki-old": "2002"})[2] == {"aki-new": "2001", "aki-old": "2002"}


def test_export_takes_current_stats_from_the_scan(save_dict):
    """A reforge or substat change made in game after Fribbels' last import goes into the export."""
    save = parse_save(save_dict)
    helmet = next(i for i in save_dict["items"] if i.get("ingameId") == "500")
    old_main = dict(helmet["main"])
    scanned = json.loads(json.dumps(helmet))
    scanned["main"]["value"] = 3000  # reforged
    scanned["substats"] = [{"type": "Speed", "value": 22, "rolls": 1},
                           {"type": "AttackPercent", "value": 9, "rolls": 0, "modified": True}]  # substat changed
    scanned["level"] = 90
    scanned["ingameEquippedId"] = "1003"  # the wearer in game is not a stat: the plan stays
    scanned.pop("equippedById", None)
    out = moves.export_fribbels_save(save, [], {"items": [scanned], "heroes": []})
    got = next(i for i in out["items"] if i["id"] == helmet["id"])
    assert got["main"]["value"] == 3000 and got["level"] == 90
    assert got["substats"][1] == {"type": "AttackPercent", "value": 9, "rolls": 0, "modified": True}
    assert got["equippedById"] == helmet["equippedById"] and got["ingameEquippedId"] == helmet["ingameEquippedId"]
    # Heroes wearing it in the plan point at the same, updated item.
    ruele = next(h for h in out["heroes"] if h["id"] == "hero-ruele")
    if "Helmet" in (ruele.get("equipment") or {}):
        assert ruele["equipment"]["Helmet"]["main"]["value"] == 3000
    # Without a scan nothing changes, and the save itself is never touched.
    plain = moves.export_fribbels_save(save, [])
    assert next(i for i in plain["items"] if i["id"] == helmet["id"])["main"] == old_main
    assert save_dict["items"][[i["id"] for i in save_dict["items"]].index(helmet["id"])]["main"] == old_main
