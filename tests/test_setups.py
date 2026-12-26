"""Hero setup and saved builds, edited on the Optimize page and written into Fribbels by the export."""

import json

import pytest

pytest.importorskip("numpy")

from e7ge import appdata, gamedata, moves, setups  # noqa: E402
from e7ge import optimizer as opt  # noqa: E402
from e7ge.save import parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS  # noqa: E402
from test_optimize_page import account, app, hero  # noqa: E402, F401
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
    app.export = lambda: json.loads(open(app("/api/export/fribbels-save", {})[1]["path"], encoding="utf-8").read())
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


def test_a_setup_changes_the_stats_and_goes_into_fribbels(kise):
    before = kise.optimize()
    assert kise.setup()["artifact"] is None and not kise.setup()["own"]
    code, ov = kise("/api/settings", {"setup": FORM})
    assert code == 200 and ov["setupCount"] == 1
    after = kise.optimize()
    base, mult = (getattr(opt.Unit(STATUS, {}), k) for k in ("base", "mult"))
    was, now = before["current"]["stats"], after["current"]["stats"]
    assert abs(now["atk"] - was["atk"] - (21 * 13 + base[opt.ATK] * .21 + 100) * mult[opt.ATK]) <= 1  # artifact at +30 = 13 times level 0
    assert abs(now["hp"] - was["hp"] - 32 * 13 * mult[opt.HP]) <= 1 and now["spd"] == was["spd"] + 9
    assert kise.setup()["own"] and kise.setup()["extra"] == {"bonusAtk": 100, "bonusCr": 2.5}
    assert hero(ov, "kise")["setup"].items() <= kise.setup().items() and hero(ov, "kise")["setup"]["artifact"] == "Sword"
    assert hero(ov, "kise")["ownStats"] and hero(ov, "kise")["stats"]["spd"] == now["spd"]  # the hero page too
    rated = hero(ov, "kise")["ratings"]  # the columns under Rank and setup, from the whole stats: a crit chance of 17.5 counts as 17
    assert set(rated) == set(now) - set(opt.SUMS) - {k for k in opt.SKILLS if k not in opt.Unit(STATUS, {}).skills}
    assert all(0 <= now[k] - v <= 1 + now[k] * .01 for k, v in rated.items()), (rated, now)

    out = kise.export()
    raw = next(h for h in out["heroes"] if h["id"] == "kise")
    assert (raw["artifactName"], raw["artifactLevel"], raw["imprintNumber"], raw["eeNumber"]) == ("Sword", "30", "21", "9")
    assert (raw["aeiAtk"], raw["aeiHp"], raw["aeiAtkPercent"], raw["aeiSpeed"], raw["bonusCr"]) == (273, 416, 21, 9, 2.5)
    settings = appdata.load_settings()
    assert not moves.reconcile(parse_save(json.loads(kise.path.read_text())), dict(settings))  # still ours
    assert moves.reconcile(parse_save(out), settings) and settings["setups"] == {}  # Fribbels has it: done


def test_fribbels_setup_again(kise):
    kise("/api/settings", {"setup": FORM})
    code, ov = kise("/api/settings", {"setup": {"heroId": "kise", "reset": True}})
    assert code == 200 and ov["setupCount"] == 0 and kise.setup()["artifact"] is None
    assert kise("/api/hero-setup", {"heroId": "gone"})[0] == 422


@pytest.mark.parametrize("change, message", [
    ({"artifact": "New"}, "No stats"), ({"level": 31}, "0 to 30"), ({"level": None}, "0 to 30"), ({"level": True}, "0 to 30"), ({"imprint": 99}, "can't have 99"),
    ({"ee": 4}, "exclusive"), ({"extra": {"bonusAtk": 1.5}}, "whole number"), ({"extra": {"bonusCr": -1}}, "from 0 up"),
    ({"extra": {"id": 1}}, "Extra stats"), ({"extra": [1]}, "Reload"), ({"heroId": "nobody"}, "isn't in")])
def test_a_setup_that_cannot_be(kise, change, message):
    code, got = kise("/api/settings", {"setup": {**FORM, **change}})
    assert code == 422 and message in got["error"] and not appdata.load_settings().get("setups")


def test_removing_an_artifact_set_in_fribbels():
    raw = {"artifactName": "Sword", "artifactLevel": "0", "aeiAtk": 21.000001, "aeiHp": 32, "imprintNumber": "None"}
    save = parse_save({"heroes": [{"id": "a", "name": "Aki", **raw}], "items": []})
    same = setups.make_setup(raw, INFO, ARTIFACTS, {"artifact": "Sword", "level": 0})
    assert setups.valid(save, {"setups": {"a": same}})[0] == {}  # what Fribbels has already
    none = setups.make_setup(raw, INFO, ARTIFACTS, {})
    assert setups.valid(save, {"setups": {"a": none}})[0] == {"a": none} and none["aeiAtk"] == 0


def test_save_rename_use_and_remove_a_build(kise):
    first = kise.optimize()
    best, now = (gear_of(first, b["items"]) for b in (first["builds"][0], first["current"]))
    assert first["saved"] == []
    assert kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": best, "name": " Fast "}})[0] == 200
    code, ov = kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": now, "name": ""}})
    assert code == 200 and ov["buildCount"] == 2
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Fast", "Kise"]  # no name: the hero's, like Fribbels
    assert got["saved"][0]["stats"] == got["builds"][0]["stats"] and gear_of(got, got["saved"][0]["items"]) == best

    out = kise.export()
    kise.path.write_text(json.dumps(out), encoding="utf-8")  # Fribbels loaded it and saved
    kise.state.set_save_path(kise.path)
    assert kise("/api/settings", {})[1]["buildCount"] == 0
    assert [b["name"] for b in kise.optimize()["saved"]] == ["Fast", "Kise"]

    # Builds saved in Fribbels can be renamed and removed here too.
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": best, "name": "Faster"}})
    ov = kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": now, "name": None}})[1]
    assert [b["name"] for b in kise.optimize()["saved"]] == ["Faster"] and ov["buildCount"] == 2
    raw = next(h for h in kise.export()["heroes"] if h["id"] == "kise")
    assert [b["name"] for b in raw["builds"]] == ["Faster"]


def test_only_a_whole_build_can_be_saved(kise):
    got = kise.optimize()
    build = gear_of(got, got["current"]["items"])
    for wrong, message in (({**build, "Ring": "999999"}, "Search again"), ({"Ring": build["Ring"]}, "six pieces"), (None, "six pieces")):
        code, answer = kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": wrong, "name": "x"}})
        assert code == 422 and message in answer["error"]


def test_a_saved_build_with_new_gear_brings_the_gear_into_fribbels(kise):
    data = account()
    ring = gear(0, "Ring", "HealthSet", ("HealthPercent", 65), [("HealthPercent", 40, 5)], ingameId="555")
    appdata.write_json(appdata.SCAN_FILE, {"items": [*({**i, "id": i["ingameId"]} for i in data["items"]), ring], "heroes": []})
    got = kise.optimize()
    build = {**gear_of(got, got["current"]["items"]), "Ring": "555"}
    assert kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "New ring"}})[0] == 200
    assert gear_of(got := kise.optimize(), got["saved"][0]["items"])["Ring"] == "555"
    out = kise.export()
    added = [i for i in out["items"] if i.get("ingameId") == "555"]
    raw = next(h for h in out["heroes"] if h["id"] == "kise")
    assert len(added) == 1 and added[0]["equippedById"] is None and added[0]["id"] in raw["builds"][0]["items"]


def test_a_saved_build_with_gear_that_is_gone_is_named_not_lost(kise):
    data = account()
    five = [i["id"] for i in data["items"] if i["equippedById"] == "kise"][1:]
    data["heroes"][1]["builds"] = [{"name": "Old", "items": ["gone", *five]}]
    kise.path.write_text(json.dumps(data), encoding="utf-8")
    kise.state.set_save_path(kise.path)
    got = kise.optimize()
    assert got["saved"] == [] and gone(got) == [("Old", None)]
    assert got["savedGone"][0]["items"] == five and got["savedGone"][0]["stats"] is None  # no stats without the sixth
    build = gear_of(got, got["current"]["items"])
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "New"}})
    assert [b["name"] for b in next(h for h in kise.export()["heroes"] if h["id"] == "kise")["builds"]] == ["Old", "New"]


def test_what_was_set_on_a_created_hero_follows_it_into_fribbels():
    """The user adds the hero in Fribbels by hand instead of loading the export: it keeps everything set here."""
    data = account()
    c = moves.new_hero("Kise", {}, None, known_ids=["kise"])
    build = {s: str(119 + n) for n, s in enumerate(GEAR_SLOTS)}
    key = setups.build_key(build)
    save = parse_save(data)
    keeps = moves.make_keep(moves.add_created(save, [c]), [], c["id"], {s: {"ingameId": i} for s, i in build.items()})
    settings = {"createdHeroes": [c], "keeps": keeps, "setups": {c["id"]: {"bonusAtk": 5}}, "builds": {c["id"]: {key: "Mine"}}}
    data["heroes"].append({"id": "kise-2", "name": "Kise", "stars": 6})
    assert moves.reconcile(parse_save(data), settings)
    assert settings["createdHeroes"] == [] and settings["keeps"][0]["heroId"] == "kise-2"
    assert settings["setups"] == {"kise-2": {"bonusAtk": 5}} and settings["builds"] == {"kise-2": {key: "Mine"}}


def test_a_build_with_modifications_is_left_alone(kise):
    """Fribbels keeps it apart from a plain build of the same six pieces."""
    data = account()
    mine = [i["id"] for i in data["items"] if i["equippedById"] == "kise"]
    modded = {"name": "Modded", "items": mine, "mods": [None, {"index": 1}, None, None, None, None]}
    data["heroes"][1]["builds"] = [{"name": "Plain", "items": mine, "mods": [None] * 6}, modded]
    kise.path.write_text(json.dumps(data), encoding="utf-8")
    kise.state.set_save_path(kise.path)
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Plain"] and gone(got) == [("Modded", None)]
    build = gear_of(got, got["current"]["items"])
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": "Mine"}})
    got = kise.optimize()
    assert [b["name"] for b in got["saved"]] == ["Mine"] and gone(got) == [("Modded", None)]
    kise("/api/settings", {"saveBuild": {"heroId": "kise", "gear": build, "name": None}})
    assert next(h for h in kise.export()["heroes"] if h["id"] == "kise")["builds"] == [modded]


def test_the_saved_builds_page_shows_every_build_with_its_gear_and_stats(kise):
    """Also one with sold gear, which Fribbels still has, and one that counts on substat modifications."""
    data = account()
    mine = [i for i in data["items"] if i["equippedById"] == "kise"]
    ids = [i["id"] for i in mine]
    mod = {"originalType": "HealthPercent", "type": "AttackPercent", "originalValue": 4, "value": 9, "index": 0}
    data["heroes"][1]["builds"] = [{"name": None, "items": ids, "mods": [None] * 6}, {"name": "MOD", "items": ids, "mods": [None, mod, *[None] * 4]}]

    def saved(**setup):
        kise.path.write_text(json.dumps(data), encoding="utf-8")
        kise.state.set_save_path(kise.path)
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
    _, _, before = saved()
    assert before["mods"][ids[1]]["text"] == "Attack 8%" and before["stats"]["atk"] == changed["stats"]["atk"]
    mine[1]["substats"][0] = {"type": "AttackPercent", "value": 8, "rolls": 1, "modified": True}  # done in game
    _, normal, modded = saved()
    assert modded["mods"] == {} and modded["stats"] == normal["stats"]
    mine[1]["substats"][0] = {"type": "Defense", "value": 30, "rolls": 1, "modified": True}  # or changed into something else
    _, normal, modded = saved()
    assert modded["mods"] == {} and modded["stats"] == normal["stats"]
    mine[1]["substats"] = [{"type": "HealthPercent", "value": 4, "rolls": 1}, {"type": "Speed", "value": 4, "rolls": 1, "modified": True}]  # or another one was
    _, normal, modded = saved()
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
    code, ov = kise("/api/settings", {"saveBuild": {"heroId": "kise", "key": gone[0]["key"], "name": None}})
    assert code == 200 and ov["buildCount"] == 0 and kise.optimize()["savedGone"] == []


def test_undoing_a_move_keeps_a_created_hero_that_has_a_setup(kise):
    new = {"id": "new", "name": "Aki", "unitId": None, "at": 1, "knownIds": ["aki"], "raw": {"id": None, "name": "Aki", "stars": 6, "equipment": {}}}
    appdata.save_settings({**appdata.load_settings(), "createdHeroes": [new]})
    kise("/api/settings", {"setup": {**FORM, "heroId": "new"}})
    code, ov = kise("/api/settings", {"undoMove": {"heroId": "tama"}})
    assert code == 200 and ov["setupCount"] == 1 and hero(ov, "new")


@pytest.mark.parametrize("body", [{"setup": []}, {"setup": None}, {"saveBuild": []}, {"saveBuild": {"heroId": "kise", "gear": [1]}}])
def test_a_badly_shaped_change_gets_an_answer(kise, body):
    code, got = kise("/api/settings", body)
    assert code == 422 and "Reload" in got["error"]


def test_what_the_planned_gear_changes():
    """The stats with the gear worn now, next to the planned build's; both count reforges, or neither does."""
    from e7ge.overview import build_overview
    gamedata.set_hero_data({"Kise": {**INFO, "code": "Kise"}})
    ids = {s: str(100 + n) for n, s in enumerate(GEAR_SLOTS)}
    subs = [("Speed", 3, 1)]
    planned = [gear(n, s, subs=subs, level=85, main={"Weapon": ("Attack", 500), "Boots": ("Speed", 40)}.get(s),
                    ingameId=ids[s], ingameEquippedId="" if s == "Boots" else "1", equippedById="k") for n, s in enumerate(GEAR_SLOTS)]
    old_boots = gear(9, "Boots", subs=[("Speed", 5, 1)], main=("Speed", 35), level=85, ingameId="200", ingameEquippedId="1")
    items = [*planned, old_boots]
    scan = {"heroes": [{"unitId": "1", "name": "Kise", "stars": 6, "awaken": 6}], "items": items}

    def shown(stats, on=False):
        now = {**scan, "items": [{**i, "ingameEquippedId": ("" if i is old_boots else "1") if on else i["ingameEquippedId"]} for i in items]}
        save = parse_save({"heroes": [{"id": "k", "name": "Kise", **stats}], "items": items})
        return hero(build_overview(save, now), "k")
    unit, six = opt.Unit(STATUS, {}), parse_save({"heroes": [], "items": planned}).items
    for reforged in (False, True):  # as Fribbels worked them out
        got = shown({k: v for k, v in opt.build_stats(unit, six, reforged).items() if k in opt.STATS})
        assert {k: v - got["wornStats"][k] for k, v in got["stats"].items()} == {**dict.fromkeys(opt.STATS, 0), "spd": 3 if not reforged else -2}
    assert shown(dict.fromkeys(opt.STATS, 0))["stats"]["spd"] == opt.build_stats(unit, six, False)["spd"]  # Fribbels has none
    assert shown({}, on=True)["wornStats"] == {}  # everything is on: nothing changes
