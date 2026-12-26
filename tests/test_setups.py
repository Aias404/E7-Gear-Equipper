"""Hero setup and saved builds, edited on the Optimizer pages."""

import json

import pytest

pytest.importorskip("numpy")

from e7ge import appdata, gamedata, plan as plans, setups  # noqa: E402
from e7ge import optimizer as opt  # noqa: E402
from e7ge.save import parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS  # noqa: E402
from test_optimize_page import account, app, bring, hero, undo  # noqa: E402, F401
from test_optimizer import STATUS, gear  # noqa: E402

INFO = {"role": "warrior", "status": STATUS, "imprint": {"type": "att_rate", "grades": {"SSS": .21, "B": .072}},
        "ee": {"type": "speed", "value": 5}}
ARTIFACTS = {"Sword": {"role": "warrior", "stats": {"attack": 21, "health": 32, "defense": 0}},
             "Bow": {"role": "ranger", "stats": {"attack": 9, "health": 9, "defense": 0}},
             "Ring": {"role": "", "stats": {"attack": 0, "health": 76, "defense": 5}}}
FORM = {"heroId": "kise", "artifact": "Sword", "level": 30, "imprint": 21, "ee": 9, "extra": {"bonusAtk": 100, "bonusCr": 2.5}}


@pytest.fixture
def kise(app, monkeypatch):  # noqa: F811
    gamedata.set_hero_data({n: {**INFO, "code": n[:4]} for n in ("Tamarinne", "Kise", "Aki")})
    monkeypatch.setattr(gamedata, "artifact_data", lambda: ARTIFACTS)
    app.optimize = lambda: app("/api/optimize", {"heroId": "kise", "form": None})[1]
    app.setup = lambda: app("/api/hero-setup", {"heroId": "kise"})[1]
    app.saved = lambda: plans.load().hero("kise").raw
    return app


def gone(result):
    return [(b["name"], b["key"]) for b in result["savedGone"]]


def gear_of(result, items):
    return {result["items"][i]["gear"]: result["items"][i]["ingameId"] for i in items}


def test_the_choices_for_a_hero():
    got = setups.describe({"artifactName": "Bow", "artifactLevel": "15", "imprintNumber": "7.2", "eeNumber": "None", "bonusHp": 0}, INFO, ARTIFACTS)
    assert got["artifacts"] == ["Bow", "Ring", "Sword"]  # its class, any class, and the one it has
    assert (got["artifact"], got["level"], got["imprint"], got["ee"], got["extra"]) == ("Bow", 15, 7.2, None, {})
    assert got["imprintStat"] == "Attack %" and got["imprints"] == [[7.2, "B"], [21, "SSS"]]
    assert got["eeStat"] == "Speed" and got["ees"] == [5, 6, 7, 8, 9, 10]
    nothing = setups.describe({}, {}, {})
    assert nothing["artifacts"] == nothing["imprints"] == nothing["ees"] == [] and nothing["artifact"] is None


def test_a_setup_changes_the_stats(kise):
    before = kise.optimize()
    assert kise.setup()["artifact"] is None
    code, ov = kise("/api/settings", {"setup": FORM})
    assert code == 200
    after = kise.optimize()
    base, mult = (getattr(opt.Unit(STATUS, {}), k) for k in ("base", "mult"))
    was, now = before["current"]["stats"], after["current"]["stats"]
    assert abs(now["atk"] - was["atk"] - (21 * 13 + base[opt.ATK] * .21 + 100) * mult[opt.ATK]) <= 1  # artifact at +30 = 13 times level 0
    assert abs(now["hp"] - was["hp"] - 32 * 13 * mult[opt.HP]) <= 1 and now["spd"] == was["spd"] + 9
    assert kise.setup()["extra"] == {"bonusAtk": 100, "bonusCr": 2.5}
    assert hero(ov, "kise")["setup"].items() <= kise.setup().items() and hero(ov, "kise")["setup"]["artifact"] == "Sword"
    assert hero(ov, "kise")["stats"]["spd"] == now["spd"]  # the hero page too
    rated = hero(ov, "kise")["ratings"]  # the columns under Rank and setup, from the whole stats: a crit chance of 17.5 counts as 17
    assert set(rated) == set(now) - set(opt.SUMS) - {k for k in opt.SKILLS if k not in opt.Unit(STATUS, {}).skills}
    assert all(0 <= now[k] - v <= 1 + now[k] * .01 for k, v in rated.items()), (rated, now)

    raw = kise.saved()
    assert (raw["artifactName"], raw["artifactLevel"], raw["imprintNumber"], raw["eeNumber"]) == ("Sword", "30", "21", "9")
    assert (raw["aeiAtk"], raw["aeiHp"], raw["aeiAtkPercent"], raw["aeiSpeed"], raw["bonusCr"]) == (273, 416, 21, 9, 2.5)


def test_undoing_a_setup(kise):
    """The page saves every field by itself: one step for undo, until another hero's setup or something else."""
    kise("/api/settings", {"setup": FORM})
    kise("/api/settings", {"setup": {**FORM, "ee": 6}})
    kise("/api/settings", {"setup": {**FORM, "heroId": "aki"}})
    assert undo(kise)["undoPlan"] == "Kise's setup" and kise.setup()["ee"] == 6
    assert undo(kise)["undoPlan"] is None and kise.setup()["artifact"] is None
    assert kise("/api/hero-setup", {"heroId": "gone"})[0] == 422


@pytest.mark.parametrize("change, message", [
    ({"artifact": "New"}, "No stats"), ({"level": 31}, "0 to 30"), ({"level": None}, "0 to 30"), ({"level": True}, "0 to 30"), ({"imprint": 99}, "can't have 99"),
    ({"ee": 4}, "exclusive"), ({"extra": {"bonusAtk": 1.5}}, "whole number"), ({"extra": {"bonusCr": -1}}, "from 0 up"),
    ({"extra": {"id": 1}}, "Extra stats"), ({"extra": [1]}, "Reload"), ({"heroId": "nobody"}, "isn't in")])
def test_a_setup_that_cannot_be(kise, change, message):
    code, got = kise("/api/settings", {"setup": {**FORM, **change}})
    assert code == 422 and message in got["error"] and not plans.can_undo()


def test_save_rename_use_and_remove_a_build(kise):
    first = kise.optimize()
    best, now = (gear_of(first, b["items"]) for b in (first["builds"][0], first["current"]))
    assert first["saved"] == []
    assert kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": best, "name": " Fast "}})[0] == 200
    code, ov = kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": now, "name": ""}})
    assert code == 200
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Fast", "Kise"]  # no name: the hero's, like Fribbels
    assert got["saved"][0]["stats"] == got["builds"][0]["stats"] and gear_of(got, got["saved"][0]["items"]) == best

    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": best, "name": "Faster"}})
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": now, "name": None}})
    assert [b["name"] for b in kise.optimize()["saved"]] == ["Faster"] and [b["name"] for b in kise.saved()["builds"]] == ["Faster"]


def test_only_a_whole_build_can_be_saved(kise):
    got = kise.optimize()
    build = gear_of(got, got["current"]["items"])
    for wrong, message in (({**build, "Ring": "999999"}, "Search again"), ({"Ring": build["Ring"]}, "six pieces"), (None, "six pieces")):
        code, answer = kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": wrong, "name": "x"}})
        assert code == 422 and message in answer["error"]


def test_a_saved_build_with_new_gear_keeps_the_gear(kise):
    data = account()
    ring = gear(0, "Ring", "HealthSet", ("HealthPercent", 65), [("HealthPercent", 40, 5)], ingameId="555")
    appdata.write_json(appdata.SCAN_FILE, {"items": [*({**i, "id": i["ingameId"]} for i in data["items"]), ring], "heroes": []})
    got = kise.optimize()
    build = {**gear_of(got, got["current"]["items"]), "Ring": "555"}
    assert kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "New ring"}})[0] == 200
    assert gear_of(got := kise.optimize(), got["saved"][0]["items"])["Ring"] == "555"
    added = [i for i in plans.load().items if i.ingame_id == "555"]
    assert len(added) == 1 and added[0].equipped_by_id is None and added[0].id in kise.saved()["builds"][0]["items"]
    assert len(plans.load().items) == 19  # with a gear load the plan only keeps the pieces it's about


def test_a_saved_build_with_gear_that_is_gone_is_named_not_lost(kise):
    data = account()
    five = [i["id"] for i in data["items"] if i["equippedById"] == "kise"][1:]
    data["heroes"][1]["builds"] = [{"name": "Old", "items": ["gone", *five]}]
    bring(kise, data)
    got = kise.optimize()
    assert got["saved"] == [] and [name for name, _ in gone(got)] == ["Old"]
    assert got["savedGone"][0]["items"] == five and got["savedGone"][0]["stats"] is None  # no stats without the sixth
    build = gear_of(got, got["current"]["items"])
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "New"}})
    assert [b["name"] for b in kise.saved()["builds"]] == ["Old", "New"]
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "key": gone(got)[0][1], "name": None}})
    assert [b["name"] for b in kise.saved()["builds"]] == ["New"]


def test_a_build_with_modifications_is_left_alone(kise):
    """Fribbels keeps it apart from a plain build of the same six pieces."""
    data = account()
    mine = [i["id"] for i in data["items"] if i["equippedById"] == "kise"]
    modded = {"name": "Modded", "items": mine, "mods": [None, {"index": 1}, None, None, None, None]}
    data["heroes"][1]["builds"] = [{"name": "Plain", "items": mine, "mods": [None] * 6}, modded]
    bring(kise, data)
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Plain"] and [name for name, _ in gone(got)] == ["Modded"]
    build = gear_of(got, got["current"]["items"])
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "Mine"}})
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Mine"] and [name for name, _ in gone(got)] == ["Modded"]
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": None}})
    assert kise.saved()["builds"] == [modded]
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "key": gone(got)[0][1], "name": None}})
    assert kise.saved()["builds"] == []


def test_the_saved_builds_page_shows_every_build_with_its_gear_and_stats(kise):
    """Also one with sold gear, which Fribbels still has, and one that counts on substat modifications."""
    data = account()
    mine = [i for i in data["items"] if i["equippedById"] == "kise"]
    ids = [i["id"] for i in mine]
    mod = {"originalType": "HealthPercent", "type": "AttackPercent", "originalValue": 4, "value": 9, "index": 0}
    data["heroes"][1]["builds"] = [{"name": None, "items": ids, "mods": [None] * 6}, {"name": "MOD", "items": ids, "mods": [None, mod, *[None] * 4]}]

    def saved(**setup):
        bring(kise, data)
        if setup:
            kise("/api/settings", {"setup": {"heroId": "kise", "artifact": None, "level": None, "imprint": None, "ee": None, "extra": setup}})
        got = kise.optimize()
        return got, got["saved"][0], got["savedGone"][0]

    plain, normal, modded = saved()
    base = STATUS["lv60SixStarFullyAwakened"]["atk"]
    assert normal["stats"] == plain["current"]["stats"] and not any(i["gone"] for i in plain["items"].values())
    assert modded["items"] == ids and modded["mods"] == {ids[1]: {"from": "HealthPercent", "to": "AttackPercent", "value": 9, "text": "Attack 9%", "was": 4}}
    assert modded["stats"]["atk"] - normal["stats"]["atk"] == pytest.approx(base * .09, abs=1) and modded["stats"]["hp"] < normal["stats"]["hp"]
    _, other, changed = saved(bonusAtk=1000)  # a setup changed since counts for both
    assert changed["stats"]["atk"] - modded["stats"]["atk"] == other["stats"]["atk"] - normal["stats"]["atk"] == 1000
    mine[1]["level"] = 85  # his 9% is the value after the reforge
    _, _, before = saved(bonusAtk=1000)
    assert before["mods"][ids[1]]["text"] == "Attack 8%" and before["stats"]["atk"] == changed["stats"]["atk"]
    mine[1]["substats"][0] = {"type": "AttackPercent", "value": 8, "rolls": 1, "modified": True}  # done in game
    _, normal, modded = saved(bonusAtk=1000)
    assert modded["mods"] == {} and modded["stats"] == normal["stats"]
    mine[1]["substats"][0] = {"type": "Defense", "value": 30, "rolls": 1, "modified": True}  # or changed into something else
    _, normal, modded = saved(bonusAtk=1000)
    assert modded["mods"] == {} and modded["stats"] == normal["stats"]
    mine[1]["substats"] = [{"type": "HealthPercent", "value": 4, "rolls": 1}, {"type": "Speed", "value": 4, "rolls": 1, "modified": True}]  # or another one was
    _, normal, modded = saved(bonusAtk=1000)
    assert modded["mods"] == {} and modded["stats"] == normal["stats"]

    scan = {"items": [{**i, "id": i["ingameId"]} for i in data["items"] if i["id"] != ids[4]], "heroes": []}  # its ring was sold
    appdata.write_json(appdata.SCAN_FILE, scan)
    got = kise.optimize()
    assert got["saved"] == [] and got["savedGone"][0]["stats"] == normal["stats"]
    assert [i for i in ids if got["items"][i]["gone"]] == [ids[4]] and got["savedGone"][0]["items"] == ids


def test_a_saved_build_whose_new_gear_was_sold_can_be_removed(kise):
    data = account()
    ring = gear(0, "Ring", "HealthSet", ingameId="555")
    scan = {"items": [*({**i, "id": i["ingameId"]} for i in data["items"]), ring], "heroes": []}
    appdata.write_json(appdata.SCAN_FILE, scan)
    got = kise.optimize()
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": {**gear_of(got, got["current"]["items"]), "Ring": "555"}, "name": "Sold"}})
    appdata.write_json(appdata.SCAN_FILE, {**scan, "items": scan["items"][:-1]})
    gone = kise.optimize()["savedGone"]
    assert [b["name"] for b in gone] == ["Sold"]
    assert kise("/api/settings", {"saveBuild": {"heroId": "kise", "key": gone[0]["key"], "name": None}})[0] == 200
    assert kise.optimize()["savedGone"] == []


@pytest.mark.parametrize("body", [{"setup": []}, {"setup": None}, {"saveBuild": []}, {"saveBuild": {"heroId": "kise", "gear": [1]}}])
def test_a_badly_shaped_change_gets_an_answer(kise, body):
    code, got = kise("/api/settings", body)
    assert code == 422 and "Reload" in got["error"]


def test_what_the_planned_gear_changes():
    """The stats with the gear worn now, next to the planned build's: both with the gear as it is, not reforged."""
    from e7ge.overview import build_overview
    gamedata.set_hero_data({"Kise": {**INFO, "code": "Kise"}})
    ids = {s: str(100 + n) for n, s in enumerate(GEAR_SLOTS)}
    subs = [("Speed", 3, 1)]
    planned = [gear(n, s, subs=subs, level=85, main={"Weapon": ("Attack", 500), "Boots": ("Speed", 40)}.get(s),
                    ingameId=ids[s], ingameEquippedId="" if s == "Boots" else "1", equippedById="k") for n, s in enumerate(GEAR_SLOTS)]
    old_boots = gear(9, "Boots", subs=[("Speed", 5, 1)], main=("Speed", 35), level=85, ingameId="200", ingameEquippedId="1")
    items = [*planned, old_boots]
    scan = {"heroes": [{"unitId": "1", "name": "Kise", "stars": 6, "awaken": 6}], "items": items}

    def shown(on=False):
        now = {**scan, "items": [{**i, "ingameEquippedId": ("" if i is old_boots else "1") if on else i["ingameEquippedId"]} for i in items]}
        save = parse_save({"heroes": [{"id": "k", "name": "Kise"}], "items": items})
        return hero(build_overview(save, now), "k")
    got, six = shown(), parse_save({"heroes": [], "items": planned}).items
    assert got["stats"]["spd"] == opt.build_stats(opt.Unit(STATUS, {}), six, False)["spd"]
    assert {k: v - got["wornStats"][k] for k, v in got["stats"].items()} == {**dict.fromkeys(opt.STATS, 0), "spd": 3}
    assert shown(on=True)["wornStats"] == {}  # everything is on: nothing changes
