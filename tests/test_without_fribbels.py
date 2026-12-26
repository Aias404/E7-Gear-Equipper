"""The plan in the app itself: no Fribbels save needed, heroes added here, and their ranks."""

import json

import pytest

pytest.importorskip("numpy")

from e7ge import appdata, gamedata, moves, scanner, setups  # noqa: E402
from e7ge.save import default_save_path, parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS  # noqa: E402
from test_optimizer import STATUS  # noqa: E402
from test_optimize_page import account, app, chosen, hero, running  # noqa: E402, F401

UNITS = [{"unitId": u, "name": n, "code": n[:4], "stars": 6, "awaken": 6} for u, n in (("1", "Tamarinne"), ("2", "Kise"), ("3", "Aki"))]


def load_gear():
    """The game as `account` plans it: Tama, Kise and Aki wear their six pieces, six are free."""
    unit = {"tama": "1", "kise": "2", "aki": "3"}
    items = [{**{k: v for k, v in i.items() if k != "equippedById"}, "id": i["ingameId"], "ingameEquippedId": unit.get(i["equippedById"], "")}
             for i in account()["items"]]
    scanner.save_scan({"heroes": UNITS, "items": items}, "scanner")


@pytest.fixture
def bare():
    """The app on a PC without Fribbels, with gear from the game."""
    load_gear()
    yield from running(default_save_path())


def unit(overview, unit_id):
    return next(h for h in overview["heroes"] if h["unitId"] == unit_id)


def ranks(overview):
    return [h["heroId"] for h in sorted((h for h in overview["heroes"] if h["heroId"]), key=lambda h: h["rank"])]


def worn(h):
    return {s["slot"]: s["item"]["ingameId"] for s in h["slots"] if s["item"]}


def test_plan_and_optimize_without_fribbels(bare):
    ov = bare.state.overview()
    assert ov["saveError"] is None and ov["savePath"] is None and not any(h["heroId"] for h in ov["heroes"]) and len(ov["heroes"]) == 3
    code, ov = bare("/api/settings", {"addHero": {"unitId": "2"}})
    kise = unit(ov, "2")
    assert code == 200 and kise["heroId"] == ov["moveTargetHeroId"] and kise["createdHere"] and kise["rank"] == 1
    assert kise["equipped"] == 6 and kise["toEquip"] == 0 and kise["stats"]["hp"]  # planned: what it wears
    again = bare("/api/settings", {"addHero": {"unitId": "2"}})[1]  # pressed twice
    assert again["moveTargetHeroId"] == kise["heroId"] and len(appdata.load_settings()["createdHeroes"]) == 1

    ov = bare("/api/settings", {"addHero": {"all": True}})[1]
    assert [unit(ov, u)["equipped"] for u in "123"] == [6, 6, 6] and len(appdata.load_settings()["createdHeroes"]) == 3
    assert bare("/api/settings", {"addHero": {"unitId": "9"}})[0] == 422

    # Kise ranks highest, so it may take Tama's gear, the best there is; Tama is left without.
    got = bare("/api/optimize", {"heroId": kise["heroId"], "form": None})[1]
    assert not got["fromFribbels"] and got["itemCount"] == 24 == sum(got["slotItems"].values())
    assert all(got["candidates"][s] <= n for s, n in got["slotItems"].items())
    got = bare("/api/optimize", {"heroId": kise["heroId"], "form": {**got["form"], "sort": "hp"}})[1]
    assert {got["items"][i]["ownerId"] for i in got["builds"][0]["items"]} == {unit(ov, "1")["heroId"]}
    ov = bare("/api/settings", {"keep": {"heroId": kise["heroId"], "gear": chosen(got)}})[1]
    assert worn(unit(ov, "2")) == chosen(got) and unit(ov, "2")["toEquip"] == 6 and not worn(unit(ov, "1"))
    assert "u:2" in ov["toChange"]  # ready for Equip several heroes
    assert ov["keepCount"] == 0 and not ov["rankChanged"]  # no Fribbels, so nothing waits for an export
    assert bare("/api/export/fribbels-save", {})[0] == 409

    # A build made here can be given to another hero.
    ov = bare("/api/settings", {"move": {"fromHeroId": kise["heroId"], "toHeroId": unit(ov, "1")["heroId"]}})[1]
    assert worn(unit(ov, "1")) == chosen(got) and not worn(unit(ov, "2"))


def test_a_hero_added_here_can_be_removed_but_not_by_undoing_a_move(app):  # noqa: F811
    load_gear()
    new = {"unitId": "4", "name": "Kise", "code": "Kise", "stars": 6, "awaken": 6}
    scan = scanner.load_scan()
    scan["items"][-1]["ingameEquippedId"] = "4"
    scanner.save_scan({"heroes": [*UNITS, new], "items": scan["items"]}, "scanner")
    ov = app("/api/settings", {"addHero": {"unitId": "4"}})[1]
    added = ov["moveTargetHeroId"]
    assert unit(ov, "4")["heroId"] == added and unit(ov, "2")["heroId"] == "kise" and list(worn(unit(ov, "4"))) == ["Boots"]
    tama = worn(hero(ov, "tama"))
    ov = app("/api/settings", {"move": {"fromHeroId": "tama", "toHeroId": added}})[1]
    assert worn(unit(ov, "4")) == tama and not worn(hero(ov, "tama"))  # over the boots it joined with
    ov = app("/api/settings", {"undoMove": {"heroId": added}})[1]
    assert unit(ov, "4")["heroId"] == added and worn(hero(ov, "tama")) == tama
    app("/api/settings", {"saveBuild": {"heroId": added, "gear": worn(hero(ov, "aki")), "name": "Mine"}})
    code, ov = app("/api/settings", {"removeHero": {"heroId": added}})
    s = appdata.load_settings()
    assert code == 200 and unit(ov, "4")["heroId"] is None and not (s["createdHeroes"] or s["keeps"] or s["builds"] or s["moves"])
    assert unit(ov, "4")["removed"] and not ov["removedHeroes"]
    assert app("/api/settings", {"removeHero": {"heroId": added}})[0] == 422  # pressed twice


@pytest.mark.parametrize("back", [{"heroId": "kise"}, {"unitId": "2"}, {"name": "Kise"}])
def test_a_hero_of_fribbels_can_be_removed_and_brought_back(app, back):  # noqa: F811
    load_gear()
    before = worn(hero(app.state.overview(), "kise"))
    code, ov = app("/api/settings", {"removeHero": {"heroId": "kise"}})
    kise = unit(ov, "2")
    assert code == 200 and kise["heroId"] is None and kise["removed"] and not worn(kise) and ranks(ov) == ["tama", "aki"]
    assert ov["removedHeroes"] == [{"heroId": "kise", "name": "Kise", "unitId": "2"}]
    app.state._save = None  # Fribbels' save read again
    assert ranks(app.state.overview()) == ["tama", "aki"]
    assert app("/api/settings", {"removeHero": {"heroId": "kise"}})[0] == 422 == app("/api/settings", {"removeHero": {"heroId": "x"}})[0]
    assert app("/api/settings", {"addHero": {"all": True}})[1]["removedHeroes"]  # only when asked for by name
    # Its gear is free, for the search too, and the export leaves the hero out.
    form = {**app("/api/optimize", {"heroId": "aki", "form": None})[1]["form"], "sort": "hp"}
    got = app("/api/optimize", {"heroId": "aki", "form": form})[1]
    assert "kise" not in {i["ownerId"] for i in got["items"].values()}
    out = json.loads(open(app("/api/export/fribbels-save", {})[1]["path"], encoding="utf-8").read())
    assert [h["id"] for h in out["heroes"]] == ["tama", "aki"] and len(out["items"]) == 24
    assert not any(i.get("equippedById") == "kise" for i in out["items"])

    ov = app("/api/settings", {"addHero": back})[1]
    assert ov["moveTargetHeroId"] == "kise" == unit(ov, "2")["heroId"] and not unit(ov, "2")["removed"]
    assert worn(hero(ov, "kise")) == before and ranks(ov) == ["tama", "kise", "aki"] and not ov["removedHeroes"]
    assert not appdata.load_settings().get("createdHeroes")

    app("/api/settings", {"removeHero": {"heroId": "kise"}})
    settings = appdata.load_settings()
    assert moves.reconcile(parse_save(out), settings) and settings["removedHeroes"] == []  # gone in Fribbels too


def test_a_build_moved_away_stays_when_its_old_hero_is_removed(app):  # noqa: F811
    load_gear()
    tama = worn(hero(app.state.overview(), "tama"))
    app("/api/settings", {"move": {"fromHeroId": "tama", "toHeroId": "aki"}})
    ov = app("/api/settings", {"removeHero": {"heroId": "tama"}})[1]
    assert worn(hero(ov, "aki")) == tama and not appdata.load_settings()["moves"]
    ov = app("/api/settings", {"addHero": {"heroId": "tama"}})[1]  # what it gave away stays there
    assert worn(hero(ov, "aki")) == tama and not worn(hero(ov, "tama"))


def test_heroes_you_do_not_own_are_marked(app):  # noqa: F811
    assert all(h["owned"] for h in app.state.overview()["heroes"])  # nothing loaded yet, so nobody knows
    load_gear()
    gamedata.set_hero_data({**gamedata.hero_data(), "Ruele of Light": {"code": "c2002", "status": STATUS}})
    ov = app("/api/settings", {"addHero": {"name": "Ruele of Light"}})[1]
    assert [h["name"] for h in ov["heroes"] if not h["owned"]] == ["Ruele of Light"]


def test_add_a_hero_you_do_not_own(app):  # noqa: F811
    load_gear()
    gamedata.set_hero_data({**gamedata.hero_data(), "Ruele of Light": {"code": "c2002", "status": STATUS}})
    code, ov = app("/api/settings", {"addHero": {"name": "Ruele of Light"}})
    ruele = hero(ov, ov["moveTargetHeroId"])
    assert code == 200 and ruele["name"] == "Ruele of Light" and ruele["createdHere"] and ruele["notScanned"]
    assert ruele["rank"] == 4 and not worn(ruele)
    assert app("/api/settings", {"addHero": {"name": "Ruele of Light"}})[1]["moveTargetHeroId"] == ruele["heroId"]  # pressed twice
    assert app("/api/settings", {"addHero": {"name": "Nobody"}})[0] == 422
    assert len(appdata.load_settings()["createdHeroes"]) == 1
    # It can get a build, and a later gear load that has the hero links it.
    got = app("/api/optimize", {"heroId": ruele["heroId"], "form": None})[1]
    got = app("/api/optimize", {"heroId": ruele["heroId"], "form": {**got["form"], "sort": "hp"}})[1]
    app("/api/settings", {"keep": {"heroId": ruele["heroId"], "gear": chosen(got)}})
    scan = scanner.load_scan()
    scanner.save_scan({"heroes": [*UNITS, {"unitId": "5", "name": "Ruele of Light", "code": "c2002", "stars": 5, "awaken": 0}], "items": scan["items"]}, "scanner")
    ov = app.state.overview()
    assert unit(ov, "5")["heroId"] == ruele["heroId"] and worn(unit(ov, "5")) == chosen(got) and "u:5" in ov["toChange"]
    # A second copy later on doesn't take the build, or leave it with nobody.
    scan = scanner.load_scan()
    scanner.save_scan({"heroes": [*({**u, "awaken": 6, "stars": 6} for u in scan["heroes"]), {**scan["heroes"][-1], "unitId": "6", "awaken": 6, "stars": 6}],
                       "items": scan["items"]}, "scanner")
    ov = app.state.overview()
    assert unit(ov, "5")["heroId"] == ruele["heroId"] and unit(ov, "6")["heroId"] is None


def test_add_by_name_a_hero_of_the_gear_load(bare):
    ov = bare("/api/settings", {"addHero": {"name": "Kise"}})[1]
    assert unit(ov, "2")["heroId"] == ov["moveTargetHeroId"] and unit(ov, "2")["equipped"] == 6


def test_adding_a_hero_takes_nothing_from_the_plan():
    items = account()["items"]
    plan = parse_save(account())
    free, planned = items[-1], items[0]
    keep = moves.keep_worn(plan, {"id": "new", "name": "New"}, [planned, {**free, "ingameId": "999"}])
    assert keep["slots"] == {"Boots": "999"} and list(keep["items"]) == ["999"]
    assert moves.keep_worn(plan, {"id": "new", "name": "New"}, [planned]) is None


def test_ranks(app):  # noqa: F811
    code, ov = app("/api/settings", {"rank": {"heroId": "aki", "rank": 1}})
    assert code == 200 and ranks(ov) == ["aki", "tama", "kise"] and ov["rankChanged"]
    # The search follows them: Aki may take Tama's gear now, and Kise no longer Aki's.
    owners = lambda got: {got["items"][i]["ownerId"] for i in got["builds"][0]["items"]}  # noqa: E731
    form = app("/api/optimize", {"heroId": "kise", "form": None})[1]["form"]
    assert owners(app("/api/optimize", {"heroId": "aki", "form": form})[1]) == {"tama"}
    assert owners(app("/api/optimize", {"heroId": "kise", "form": form})[1]) == {None}
    assert ranks(app("/api/settings", {"rank": {"heroId": "aki", "rank": 99}})[1]) == ["tama", "kise", "aki"]  # clamped
    assert not app.state.overview()["rankChanged"]  # Fribbels' order again
    assert ranks(app("/api/settings", {"rank": {"heroId": "kise", "rank": -3}})[1]) == ["kise", "tama", "aki"]

    # A hero added in Fribbels goes last; the export has our order, and once Fribbels has it, it is done.
    data = account()
    data["heroes"].insert(0, {"id": "new", "name": "Ruele of Light", "stars": 6})
    app.path.write_text(json.dumps(data), encoding="utf-8")
    app.state._save = None  # as if saved a second later
    assert ranks(app.state.overview()) == ["kise", "tama", "aki", "new"]
    out = json.loads(open(app("/api/export/fribbels-save", {})[1]["path"], encoding="utf-8").read())
    assert [h["id"] for h in out["heroes"]] == ["kise", "tama", "aki", "new"]
    settings = appdata.load_settings()
    assert moves.reconcile(parse_save(out), settings) and settings["heroOrder"] == []

    ov = app("/api/settings", {"rank": {"reset": True}})[1]
    assert ranks(ov) == ["new", "tama", "kise", "aki"] and not ov["rankChanged"]
    for bad in ({"heroId": "nobody", "rank": 1}, {"heroId": "aki", "rank": "1"}, {"heroId": "aki", "rank": True}, {"heroId": "aki"}):
        assert app("/api/settings", {"rank": bad})[0] == 422


def test_a_build_chosen_here_moves_as_shown(app):  # noqa: F811
    ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": {"Weapon": "119"}}})[1]
    shown = worn(hero(ov, "kise"))
    ov = app("/api/settings", {"move": {"fromHeroId": "kise", "toHeroId": "aki"}})[1]
    assert shown["Weapon"] == "119" and worn(hero(ov, "aki")) == shown and list(worn(hero(ov, "kise"))) == ["Weapon"]


@pytest.mark.parametrize("target", ["tama", "aki"])
def test_a_moved_build_with_a_chosen_piece_moves_on(app, target):  # noqa: F811
    own = worn(hero(app.state.overview(), "kise"))
    app("/api/settings", {"move": {"fromHeroId": "tama", "toHeroId": "kise"}})
    shown = worn(hero(app("/api/settings", {"keep": {"heroId": "kise", "gear": {"Weapon": "119"}}})[1], "kise"))
    ov = app("/api/settings", {"move": {"fromHeroId": "kise", "toHeroId": target}})[1]
    assert worn(hero(ov, target)) == shown and worn(hero(ov, "kise")) == own  # Kise has its own build again


def test_a_rank_does_not_change_which_build_a_hero_in_game_has(app):  # noqa: F811
    load_gear()
    data = account()
    data["heroes"].append({"id": "kise-2", "name": "Kise", "stars": 6})
    app.path.write_text(json.dumps(data), encoding="utf-8")
    app.state._save = None
    assert unit(app.state.overview(), "2")["heroId"] == "kise"
    ov = app("/api/settings", {"rank": {"heroId": "kise-2", "rank": 1}})[1]
    assert ranks(ov)[0] == "kise-2" and unit(ov, "2")["heroId"] == "kise"


def test_a_rank_moves_to_fribbels_copy_of_a_hero():
    save = parse_save(account())
    created = {"id": "mine", "name": "Aki", "unitId": None, "knownIds": [], "raw": {"id": None, "name": "Aki"}}
    settings = {"createdHeroes": [created], "links": {}, "heroOrder": ["mine", "tama", "kise"]}
    assert moves.reconcile(save, settings) and settings["heroOrder"] == ["aki", "tama", "kise"]
    assert [h.id for h in setups.apply(save, settings).heroes] == ["aki", "tama", "kise"]


def test_the_plan_stays_when_fribbels_save_is_gone_or_half_written(app):  # noqa: F811
    app("/api/settings", {"keep": {"heroId": "kise", "gear": dict(zip(GEAR_SLOTS, map(str, range(113, 119))))}})
    before = [worn(h) for h in app.state.overview()["heroes"]]
    keeps = appdata.load_settings()["keeps"]
    app.path.write_text('{"heroes": [', encoding="utf-8")
    app.state._save_mtime = 0  # as if saved a second later
    ov = app("/api/settings", {"rank": {"heroId": "aki", "rank": 2}})[1]
    assert "Could not read" in ov["saveError"] and sorted(map(str, (worn(h) for h in ov["heroes"]))) == sorted(map(str, before))
    app.path.write_text('{"heroes": [], "items": []}', encoding="utf-8")  # a fresh Fribbels
    app.state._save_mtime = 0
    ov = app.state.overview()
    assert "empty" in ov["saveError"] and [worn(h) for h in ov["heroes"]] != [] and appdata.load_settings()["keeps"] == keeps
    app.path.unlink()  # Fribbels uninstalled, folder and all
    ov = app("/api/settings", {"rank": {"reset": True}})[1]
    assert [worn(h) for h in ov["heroes"]] == before and appdata.load_settings()["keeps"] == keeps
    for srv in running(default_save_path()):  # and after a restart
        ov = srv.state.overview()
        assert [worn(h) for h in ov["heroes"]] == before and ov["saveError"] is None and hero(ov, "kise")["rank"] == 2


def test_no_plan_is_started_next_to_one_that_cannot_be_read(tmp_path):
    path = tmp_path / "autosave.json"
    path.write_text("{", encoding="utf-8")
    load_gear()
    for post in running(path):
        code, got = post("/api/settings", {"addHero": {"unitId": "2"}})
        assert code == 422 and "Could not read" in got["error"]


def two_akis(app):
    """Fribbels has two builds called Aki; the game has the copies 3 and 4."""
    load_gear()
    data = account()
    data["heroes"].append({"id": "aki-2", "name": "Aki", "stars": 6})
    app.path.write_text(json.dumps(data), encoding="utf-8")
    app.state._save = None
    scan = scanner.load_scan()
    scanner.save_scan({"heroes": [*UNITS, {**UNITS[2], "unitId": "4"}], "items": scan["items"]}, "scanner")


def test_removing_a_copy_leaves_the_other_one_alone(app):  # noqa: F811
    two_akis(app)
    app("/api/settings", {"link": {"heroId": "aki", "unitId": "3"}})
    assert unit(app.state.overview(), "4")["heroId"] == "aki-2"
    ov = app("/api/settings", {"removeHero": {"heroId": "aki"}})[1]
    assert unit(ov, "4")["heroId"] == "aki-2" and unit(ov, "3")["heroId"] is None
    ov = app("/api/settings", {"addHero": {"heroId": "aki"}})[1]
    assert (unit(ov, "3")["heroId"], unit(ov, "4")["heroId"]) == ("aki", "aki-2") and not appdata.load_settings()["hiddenUnits"]


def test_adding_all_leaves_a_removed_build_out(app):  # noqa: F811
    two_akis(app)
    scan = scanner.load_scan()
    scanner.save_scan({"heroes": UNITS, "items": scan["items"]}, "scanner")  # one Aki: the first build has it
    app("/api/settings", {"link": {"heroId": "aki", "unitId": "3"}})
    ov = app("/api/settings", {"removeHero": {"heroId": "aki"}})[1]
    assert unit(ov, "3")["heroId"] == "aki-2"
    ov = app("/api/settings", {"addHero": {"all": True}})[1]
    assert unit(ov, "3")["heroId"] == "aki-2" and [h["heroId"] for h in ov["removedHeroes"]] == ["aki"]


def test_removing_without_a_gear_load_ties_no_hero_in_game(app):  # noqa: F811
    data = account()
    for i in data["items"]:
        i["ingameEquippedId"] = "3" if i.get("equippedById") == "kise" else ""  # Aki wore Kise's gear
    app.path.write_text(json.dumps(data), encoding="utf-8")
    app.state._save = None
    app("/api/settings", {"removeHero": {"heroId": "kise"}})
    load_gear()
    ov = app("/api/settings", {"addHero": {"heroId": "kise"}})[1]
    assert unit(ov, "2")["heroId"] == "kise" and unit(ov, "3")["heroId"] == "aki"


def test_a_build_moved_to_a_removed_hero_brings_it_back(app):  # noqa: F811
    load_gear()
    app("/api/settings", {"removeHero": {"heroId": "kise"}})
    ov = app("/api/settings", {"move": {"fromHeroId": "aki", "toUnitId": "2"}})[1]
    assert unit(ov, "2")["heroId"] == "kise" and not ov["removedHeroes"]
    ov = app("/api/settings", {"undoMove": {"heroId": "kise"}})[1]
    assert unit(ov, "2")["heroId"] == "kise" and worn(unit(ov, "2"))
