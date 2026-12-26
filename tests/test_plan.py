"""The app's own plan (plan.py): brought over from Fribbels once, changed here, undone step by step."""

import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from e7ge import appdata, gamedata, plan as plans, scanner  # noqa: E402
from e7ge.save import default_save_path, parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS  # noqa: E402
from test_optimizer import STATUS  # noqa: E402
from test_optimize_page import account, app, bring, chosen, hero, running, undo  # noqa: E402, F401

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
    assert ov["planError"] is None and not any(h["heroId"] for h in ov["heroes"]) and len(ov["heroes"]) == 3
    code, ov = bare("/api/settings", {"addHero": {"unitId": "2"}})
    kise = unit(ov, "2")
    assert code == 200 and kise["heroId"] == ov["targetHeroId"] and kise["rank"] == 1
    assert kise["equipped"] == 6 and kise["toEquip"] == 0 and kise["stats"]["hp"]  # planned: what it wears
    again = bare("/api/settings", {"addHero": {"unitId": "2"}})[1]  # pressed twice
    assert again["targetHeroId"] == kise["heroId"] and len(plans.load().heroes) == 1 and len(plans._steps()) == 1

    ov = bare("/api/settings", {"addHero": {"all": True}})[1]
    assert [unit(ov, u)["equipped"] for u in "123"] == [6, 6, 6] and len(plans.load().heroes) == 3 and ov["undoPlan"].startswith("Every hero")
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

    # A build made here can be given to another hero.
    ov = bare("/api/settings", {"move": {"fromHeroId": kise["heroId"], "toHeroId": unit(ov, "1")["heroId"]}})[1]
    assert worn(unit(ov, "1")) == chosen(got) and not worn(unit(ov, "2"))


def test_removing_a_hero(app):  # noqa: F811
    load_gear()
    before = app.state.overview()
    code, ov = app("/api/settings", {"removeHero": {"heroId": "kise"}})
    kise = unit(ov, "2")
    assert code == 200 and kise["heroId"] is None and kise["removed"] and not worn(kise) and ranks(ov) == ["tama", "aki"]
    for srv in running(app.path):  # Fribbels still has it, the plan doesn't
        assert ranks(srv.state.overview()) == ["tama", "aki"]
    assert app("/api/settings", {"removeHero": {"heroId": "kise"}})[0] == 422  # pressed twice
    assert ranks(app("/api/settings", {"addHero": {"all": True}})[1]) == ["tama", "aki"]  # only when asked for by name
    form = {**app("/api/optimize", {"heroId": "aki", "form": None})[1]["form"], "sort": "hp"}
    assert "kise" not in {i["ownerId"] for i in app("/api/optimize", {"heroId": "aki", "form": form})[1]["items"].values()}  # its gear is free
    ov = undo(app)
    assert ov["heroes"] == before["heroes"]
    # Added again: with what it wears now, its setup, and the build it had planned as a saved one.
    app("/api/settings", {"setup": {"heroId": "kise", "artifact": None, "level": None, "imprint": None, "ee": None, "extra": {"bonusAtk": 7}}})
    app("/api/settings", {"removeHero": {"heroId": "kise"}})
    ov = app("/api/settings", {"addHero": {"unitId": "2"}})[1]
    assert unit(ov, "2")["heroId"] == ov["targetHeroId"] and not unit(ov, "2")["removed"] and unit(ov, "2")["equipped"] == 6 and unit(ov, "2")["rank"] == 3
    assert ov["targetHeroId"] == "kise" and plans.load().removed == [] and app("/api/hero-setup", {"heroId": "kise"})[1]["extra"]["bonusAtk"] == 7
    assert [b["name"] for b in app("/api/optimize", {"heroId": "kise", "form": None, "search": False})[1]["saved"]] == ["Kise"]


def test_each_copy_of_a_removed_hero_gets_its_own_back(app):  # noqa: F811
    load_gear()
    scan = scanner.load_scan()
    aki = next(u for u in scan["heroes"] if u["unitId"] == "3")
    scanner.save_scan({**scan, "heroes": [*scan["heroes"], {**aki, "unitId": "4"}]}, "scanner")
    app("/api/settings", {"link": {"unitId": "3", "heroId": "aki"}})
    app("/api/settings", {"removeHero": {"heroId": "aki"}})  # the other copy added now doesn't get what this one had
    second = app("/api/settings", {"addHero": {"unitId": "4"}})[1]["targetHeroId"]
    assert second != "aki" and app("/api/settings", {"addHero": {"unitId": "3"}})[1]["targetHeroId"] == "aki"
    for h in ("aki", second):
        app("/api/settings", {"removeHero": {"heroId": h}})
    assert [app("/api/settings", {"addHero": {"unitId": u}})[1]["targetHeroId"] for u in ("3", "4")] == ["aki", second]


def test_a_refused_nickname_leaves_the_plan_alone(app):  # noqa: F811
    load_gear()
    before = ranks(app.state.overview())
    assert app("/api/settings", {"removeHero": {"heroId": "kise"}, "nickname": {"unitId": "", "name": "x"}})[0] == 422
    assert ranks(app.state.overview()) == before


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
    ruele = hero(ov, ov["targetHeroId"])
    assert code == 200 and ruele["name"] == "Ruele of Light" and ruele["notScanned"]
    assert ruele["rank"] == 4 and not worn(ruele)
    assert app("/api/settings", {"addHero": {"name": "Ruele of Light"}})[1]["targetHeroId"] == ruele["heroId"]  # pressed twice
    assert app("/api/settings", {"addHero": {"name": "Nobody"}})[0] == 422
    assert len(plans.load().heroes) == 4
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
    assert unit(ov, "2")["heroId"] == ov["targetHeroId"] and unit(ov, "2")["equipped"] == 6


def test_adding_a_hero_takes_nothing_from_the_plan(app):  # noqa: F811
    load_gear()
    app("/api/settings", {"keep": {"heroId": "aki", "gear": {"Ring": "111"}}})  # Kise wears it
    app("/api/settings", {"removeHero": {"heroId": "kise"}})
    ov = app("/api/settings", {"addHero": {"unitId": "2"}})[1]
    assert len(worn(unit(ov, "2"))) == 5 and worn(hero(ov, "aki"))["Ring"] == "111"


def test_ranks(app):  # noqa: F811
    code, ov = app("/api/settings", {"rank": {"heroId": "aki", "rank": 1}})
    assert code == 200 and ranks(ov) == ["aki", "tama", "kise"] and ov["undoPlan"] == "Aki to rank 1"
    # The search follows them: Aki may take Tama's gear now, and Kise no longer Aki's.
    owners = lambda got: {got["items"][i]["ownerId"] for i in got["builds"][0]["items"]}  # noqa: E731
    form = app("/api/optimize", {"heroId": "kise", "form": None})[1]["form"]
    assert owners(app("/api/optimize", {"heroId": "aki", "form": form})[1]) == {"tama"}
    assert owners(app("/api/optimize", {"heroId": "kise", "form": form})[1]) == {None}
    assert ranks(app("/api/settings", {"rank": {"heroId": "aki", "rank": 99}})[1]) == ["tama", "kise", "aki"]  # clamped
    assert ranks(app("/api/settings", {"rank": {"heroId": "kise", "rank": -3}})[1]) == ["kise", "tama", "aki"]
    for bad in ({"heroId": "nobody", "rank": 1}, {"heroId": "aki", "rank": "1"}, {"heroId": "aki", "rank": True}, {"heroId": "aki"}):
        assert app("/api/settings", {"rank": bad})[0] == 422
    assert ranks(undo(app)) == ["tama", "kise", "aki"]


def test_a_moved_build_leaves_its_old_hero_empty_until_undone(app):  # noqa: F811
    own = worn(hero(app.state.overview(), "kise"))
    ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": {"Weapon": "119"}}})[1]
    shown = worn(hero(ov, "kise"))
    assert shown == {**own, "Weapon": "119"}
    ov = app("/api/settings", {"move": {"fromHeroId": "kise", "toHeroId": "aki"}})[1]
    assert worn(hero(ov, "aki")) == shown and not worn(hero(ov, "kise"))
    assert worn(hero(undo(app), "kise")) == shown and worn(hero(undo(app), "kise")) == own
    assert app("/api/settings", {"undoPlan": True})[0] == 422  # nothing left


def test_two_builds_of_one_hero_keep_their_copies(app):  # noqa: F811
    """Fribbels has two builds called Aki; the game has the copies 3 and 4."""
    load_gear()
    scanner.save_scan({"heroes": [*UNITS, {**UNITS[2], "unitId": "4"}], "items": scanner.load_scan()["items"]}, "scanner")
    data = account()
    for i in data["items"]:
        i["ingameEquippedId"] = "3" if i["equippedById"] == "aki" else ""  # Fribbels' last import
    data["heroes"].append({"id": "aki-2", "name": "Aki", "stars": 6})
    bring(app, data)
    copies = lambda ov: (unit(ov, "3")["heroId"], unit(ov, "4")["heroId"])  # noqa: E731
    app("/api/settings", {"link": {"heroId": "aki-2", "unitId": "4"}})
    ov = app("/api/settings", {"rank": {"heroId": "aki-2", "rank": 1}})[1]  # another order changes nothing
    assert copies(ov) == ("aki", "aki-2") and ranks(ov)[0] == "aki-2"
    app("/api/settings", {"keep": {"heroId": "aki-2", "gear": worn(hero(ov, "aki"))}})  # nor does the other one's gear
    assert copies(app.state.overview()) == ("aki", "aki-2")
    ov = app("/api/settings", {"removeHero": {"heroId": "aki"}})[1]
    assert copies(ov) == (None, "aki-2")


# --- brought over from Fribbels ---

def old_settings():
    """What the versions before kept in the settings, laid over Fribbels' save every time."""
    ring = {**account()["items"][22], "ingameId": "555"}  # farmed after Fribbels' last import
    return {"nicknames": {}, "links": {"aki": "3"}, "hiddenUnits": ["9"],
            "createdHeroes": [{"id": "new", "name": "Aki", "at": 1, "raw": {"id": None, "name": "Aki", "stars": 6, "equipment": {}}}],
            "removedHeroes": ["gone"], "heroOrder": ["aki", "tama", "gone", "kise"], "setups": {"kise": {"artifactName": "Sword"}},
            "moves": [{"sourceHeroId": "tama", "targetHeroId": "kise", "itemIds": [f"{n}" for n in range(1, 7)],
                       "replacedIds": [f"{n}" for n in range(7, 13)], "at": 1}],
            "keeps": [{"heroId": "kise", "slots": {"Weapon": "113"}, "items": {}, "at": 3},
                      {"heroId": "new", "slots": {"Weapon": "113", "Ring": "555", "Boots": "888"}, "items": {"555": ring}, "at": 2}],
            "builds": {"kise": {",".join(str(n) for n in range(107, 113)): "Mine", ",".join(str(n) for n in range(113, 119)): None}},
            "mods": {"113": {"heroId": "kise", "from": "Speed", "to": "Health"}}}


def test_the_first_plan_is_fribbels_save_with_what_the_app_had_changed(app):  # noqa: F811
    data = account()
    by_ingame = {i["ingameId"]: i for i in data["items"]}
    data["heroes"].append({"id": "gone", "name": "Kise", "stars": 6, "artifactName": "Axe", "builds": [{"name": "PvP", "items": ["1", "2"]}]})
    by_ingame["124"]["equippedById"] = "gone"
    data["heroes"][1]["builds"] = [{"name": "Old", "items": [by_ingame[str(n)]["id"] for n in range(113, 119)]}, {"name": "Stays", "items": ["x"]}]
    data["heroes"][2]["equipment"] = {"Ring": by_ingame["117"], "Boots": {**by_ingame["118"], "id": "only-here", "ingameId": "777"}}
    del by_ingame["118"]["equippedById"]  # Aki's boots are only written on Aki
    for n, i in enumerate(data["items"], 1):
        i["id"] = str(n)
    data["heroes"][1]["builds"][0]["items"] = [str(n) for n in range(13, 19)]
    app.path.write_text(json.dumps(data), encoding="utf-8")
    old = old_settings()
    appdata.save_settings(old)
    ov = app.state.overview()
    kise, new, aki = (hero(ov, h) for h in ("kise", "new", "aki"))
    assert ranks(ov) == ["aki", "tama", "kise", "new"] and kise["setup"]["artifact"] == "Sword"
    # Tama's build was moved to Kise, who then got Aki's weapon: the later choice wins over `new`'s.
    assert worn(kise) == {**dict(zip(GEAR_SLOTS, map(str, range(101, 107)))), "Weapon": "113"} and not worn(hero(ov, "tama"))
    assert worn(new) == {"Ring": "555"} and worn(aki) == {**dict(zip(GEAR_SLOTS[1:], map(str, range(114, 118)))), "Boots": "777"}
    plan = plans.load()
    assert [b["name"] for b in plan.hero("kise").raw["builds"]] == ["Stays", "Mine"] and plan.hidden == ["9"]
    assert [(h["id"], h["artifactName"], h["builds"][0]["name"]) for h in plan.removed] == [("gone", "Axe", "PvP")]
    assert next(i for i in plan.items if i.ingame_id == "124").equipped_by_id is None  # the removed hero's
    assert [s["swap"]["from"] for s in kise["slots"] if s.get("swap")] == ["Speed 3"]
    assert not ov["undoPlan"] and appdata.load_settings() == old  # an exe that falls back to its own old code still works

    # From now on Fribbels' save is nobody's business.
    app.path.write_text(json.dumps(account()), encoding="utf-8")
    for srv in running(app.path):
        assert srv.state.overview()["heroes"] == ov["heroes"]
    app.path.unlink()
    assert app("/api/settings", {"rank": {"heroId": "kise", "rank": 1}})[0] == 200


def test_a_first_plan_from_the_copy_or_later(tmp_path):
    path = tmp_path / "autosave.json"
    for post in running(path):
        assert post.state.overview()["heroes"] == [] and not (appdata.data_dir() / plans.PLAN_FILE).exists()
        path.write_text("{", encoding="utf-8")  # half written: no plan is started next to the one that's coming
        code, got = post("/api/settings", {"addHero": {"name": "Kise"}})
        assert code == 422 and "can't be read" in got["error"] and "can't be read" in post.state.overview()["planError"]
        assert not (appdata.data_dir() / plans.PLAN_FILE).exists()
        path.write_text('{"heroes": [], "items": []}', encoding="utf-8")  # Fribbels reset: the older version's copy has the plan
        appdata.write_json(plans.SAVE_COPY, account())
        assert ranks(post.state.overview()) == ["tama", "kise", "aki"]


def test_a_plan_that_cannot_be_read_is_never_replaced(app):  # noqa: F811
    app.state.overview()
    file = appdata.data_dir() / plans.PLAN_FILE
    file.write_text('{"heroes": [', encoding="utf-8")
    for srv in running(app.path):
        assert "can't be read" in srv.state.overview()["planError"]
        assert srv("/api/settings", {"rank": {"heroId": "aki", "rank": 1}})[0] == 422
        assert srv("/api/plan/import", account())[0] == 422
    assert file.read_text(encoding="utf-8") == '{"heroes": ['
    # Undo is the way back, when there is one.
    file.unlink()
    for srv in running(app.path):
        srv("/api/settings", {"rank": {"heroId": "aki", "rank": 1}})
    file.write_text("", encoding="utf-8")
    for srv in running(app.path):
        assert srv.state.overview()["undoPlan"] and ranks(undo(srv)) == ["tama", "kise", "aki"]


def test_undo_keeps_the_latest_steps(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plans, "UNDO_STEPS", 3)
    for place in (1, 2, 3, 1, 2):
        app("/api/settings", {"rank": {"heroId": "aki", "rank": place}})
    seen = []
    while app.state.overview()["undoPlan"]:
        seen.append(ranks(undo(app)).index("aki") + 1)
    assert seen == [1, 3, 2]


def test_undo_when_windows_keeps_a_file(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plans, "UNDO_STEPS", 1)
    unlink, stuck = Path.unlink, []
    monkeypatch.setattr(Path, "unlink", lambda self, **k: stuck[0]() if stuck and self.parent.name == plans.UNDO_DIR else unlink(self, **k))

    def refuse():
        raise PermissionError("in use")
    app("/api/settings", {"rank": {"heroId": "aki", "rank": 1}})
    stuck.append(refuse)
    assert ranks(app("/api/settings", {"rank": {"heroId": "kise", "rank": 1}})[1]) == ["kise", "aki", "tama"]  # an old step that stays is no problem
    code, got = app("/api/settings", {"undoPlan": True})
    assert code == 409 and "in use" in got["error"] and ranks(app.state.overview()) == ["kise", "aki", "tama"]
    stuck.clear()
    assert ranks(undo(app)) == ["aki", "tama", "kise"]
    # A damaged step is said once and dropped.
    plans._steps()[-1].write_bytes(b"")
    code, got = app("/api/settings", {"undoPlan": True})
    assert code == 422 and "damaged" in got["error"] and not app.state.overview()["undoPlan"] and ranks(app.state.overview()) == ["aki", "tama", "kise"]


def test_undoing_the_very_first_plan_leaves_none(tmp_path):
    """An import before Fribbels' own save could be read: after Undo that one is still brought over."""
    path = tmp_path / "autosave.json"
    path.write_text("{", encoding="utf-8")
    for post in running(path):
        assert post("/api/settings", {"nickname": {"unitId": "2", "name": "Kissy"}})[0] == 200  # not about the plan
        gear_txt = {"heroes": [{"id": "1", "name": "Kise", "stars": 6, "awaken": 6}], "items": []}
        assert "gear.txt" in post("/api/plan/import", gear_txt)[1]["error"]
        assert post("/api/plan/import", account())[0] == 200 and (appdata.data_dir() / plans.PLAN_FILE).exists()
        path.write_text(json.dumps(account()), encoding="utf-8")
        ov = undo(post)
        assert ranks(ov) == ["tama", "kise", "aki"] and not ov["undoPlan"]


def test_a_gear_load_without_a_hero_does_not_change_its_copy(app):  # noqa: F811
    load_gear()
    assert app("/api/settings", {"link": {"unitId": "3", "heroId": "aki"}})[0] == 200
    scan = scanner.load_scan()
    units = scan["heroes"]
    for now in ([u for u in units if u["unitId"] != "3"] + [{**units[0], "unitId": "8", "name": "Aki"}], units + [{**units[0], "unitId": "8", "name": "Aki"}]):
        scanner.save_scan({**scan, "heroes": now}, "scanner")
        app.state.overview()
        assert plans.load().links["aki"] == "3"
    assert hero(app.state.overview(), "aki")["unitId"] == "3"
