"""The Optimize page's server part: search in the plan and gear as the app shows them, then use a build."""

import json
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from e7ge import appdata, gamedata, plan as plans, scanner, server  # noqa: E402
from e7ge import optimizer as opt  # noqa: E402
from e7ge.save import parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS, SET_NAMES  # noqa: E402
from test_optimizer import STATUS, gear  # noqa: E402

REQUEST = {"inputSpdMinLimit": 130, "inputSpdPriority": 2, "inputHpPriority": 3, "inputPredictReforges": True,
           "inputAllowEquippedItems": True, "inputOrderedHeroPriority": True, "inputFilterPriority": 100}


def account():
    """Tama (rank 1), Kise (rank 2, searched) and Aki (rank 3) with six pieces each, and six free ones; the pieces get
    better in that order, except that Tama's are the best of all."""
    items = []
    for power, owner in ((30, "tama"), (4, "kise"), (12, "aki"), (8, None)):
        for slot in GEAR_SLOTS:
            n = len(items) + 1
            items.append(gear(n, slot, "HealthSet", subs=[("HealthPercent", power, 1), ("Speed", 3, 1)],
                              ingameId=str(100 + n), ingameEquippedId="", locked=False, equippedById=owner))
    return {"heroes": [{"id": "tama", "name": "Tamarinne", "stars": 6}, {"id": "kise", "name": "Kise", "stars": 6, "optimizationRequest": REQUEST},
                       {"id": "aki", "name": "Aki", "stars": 6}], "items": items}


@pytest.fixture
def app(tmp_path):
    path = tmp_path / "autosave.json"
    path.write_text(json.dumps(account()), encoding="utf-8")
    yield from running(path)


def running(path):
    """The app on this Fribbels save, as a function that posts to it."""
    gamedata.set_hero_data({n: {"code": n[:4], "status": STATUS} for n in ("Tamarinne", "Kise", "Aki")})
    srv = server.make_server(path, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(url, body):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{url}", json.dumps(body).encode(), method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    post.state, post.path, post.url = srv.state, path, f"http://127.0.0.1:{srv.server_address[1]}"
    yield post
    srv.shutdown()
    srv.server_close()


def bring(app, data):
    """Start over with `data` as the Fribbels save the plan is made of."""
    app.path.write_text(json.dumps(data), encoding="utf-8")
    (appdata.data_dir() / plans.PLAN_FILE).unlink(missing_ok=True)
    app.state._plan = None


def undo(app):
    return app("/api/settings", {"undoPlan": True})[1]


def chosen(result, n=0):
    items = [result["items"][i] for i in result["builds"][n]["items"]]
    return {i["gear"]: i["ingameId"] for i in items}


def hero(overview, hero_id):
    return next(h for h in overview["heroes"] if h["heroId"] == hero_id)


def test_a_build_that_counts_on_modifications(app):
    form = asdict(opt.Request(limits={"hp": (1, None)}, sort="hp", mods=2, gem="high", mod_to=["Health"], mod_keep=["HealthPercent"], keep_current=True))
    # The two pieces with the lowest worth of speed swapped: Speed (3, one roll) for the most health a gem can give.
    code, got = app("/api/optimize", {"heroId": "kise", "form": form})
    best = got["builds"][0]
    assert code == 200 and set(best["items"]) == set(got["current"]["items"]) and len(best["mods"]) == 2
    assert all(m == {"from": "Speed", "to": "Health", "value": 259, "text": "Health 259", "was": 3} for m in best["mods"].values())  # level 90
    assert best["stats"]["hp"] > got["current"]["stats"]["hp"]

    ids = {got["items"][i]["ingameId"]: m for i, m in best["mods"].items()}
    code, ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": ids}})
    assert code == 200 and hero(ov, "kise")["assigned"] == 6  # its own gear: nothing else changes
    swaps = {s["item"]["ingameId"]: s["swap"] for s in hero(ov, "kise")["slots"] if s.get("swap")}
    assert swaps == {i: {"from": "Speed 3", "to": "Health 259"} for i in ids}  # with the value the search counted on
    now = hero(ov, "kise")
    # The stats themselves are with the gear as it is; this makes them the ones the search showed.
    assert now["modGain"] == {k: best["stats"][k] - got["current"]["stats"][k] for k in ("hp", "spd")}
    code, old = app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": {i: {"from": "Speed", "to": "Health"} for i in ids}}})
    assert code == 200 and {s["swap"]["to"] for s in hero(old, "kise")["slots"] if s.get("swap")} == {"Health 214-259"}  # no value kept
    assert hero(old, "kise")["modGain"] == {} and hero(old, "kise")["stats"] == now["stats"]
    for odd in ("9", -1, 1e9):
        assert app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": {i: {**m, "value": odd} for i, m in ids.items()}}})[0] == 422
    app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": ids}})

    first, second = sorted(ids)
    ov = app("/api/settings", {"undoMod": {"ingameId": first}})[1]
    assert [s["item"]["ingameId"] for s in hero(ov, "kise")["slots"] if s.get("swap")] == [second]
    # Done in game: the note goes with the next gear load.
    items = [dict(i) for i in account()["items"]]
    for i in items:
        if i["ingameId"] == second:
            i["substats"] = [i["substats"][0], {"type": "Health", "value": 250, "rolls": 1, "modified": True}]
    scanner.save_scan({"heroes": [], "items": items}, "scanner")
    assert not any(s.get("swap") for h in app("/api/settings", {})[1]["heroes"] for s in h["slots"])

    assert app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": {"999": {"from": "Speed", "to": "Health"}}}})[0] == 422


def test_build_score_of_the_planned_gear(app):
    form = app("/api/optimize", {"heroId": "kise", "form": None, "search": False})[1]["form"]
    form.update(sort="bs", limits={})
    got = app("/api/optimize", {"heroId": "kise", "form": form})[1]
    # Health counts in full, speed for 2/3: 4 of the one and 3 (6 points) of the other on each piece, and the main stats.
    assert got["current"]["stats"]["bs"] == 6 * (4 + 4) + 26 * 2 + 26 * 2 // 3
    assert got["builds"][0]["stats"]["bs"] > got["current"]["stats"]["bs"]
    # Rank and setup works the same number out from these.
    ov = app("/api/settings", {})[1]
    score = hero(ov, "kise")["buildScore"]
    assert score["priority"] == {"hp": 3, "spd": 2}
    assert int(score["points"]["hp"] + score["points"]["spd"] * 2 / 3) == got["current"]["stats"]["bs"]
    assert hero(ov, "aki")["buildScore"]["priority"] == {}
    form["priority"] = {}
    assert "priority" in app("/api/optimize", {"heroId": "kise", "form": form})[1]["error"]
    odd = account()
    odd["heroes"][1]["optimizationRequest"] = {"inputSetsOne": 5}  # breaks that hero's search, not the page
    bring(app, odd)
    assert hero(app("/api/settings", {})[1], "kise")["buildScore"]["priority"] == {}


def test_planned_modifications_stay_with_the_build_they_were_chosen_for(app):
    def to_modify(ov):
        return {(h["heroId"], s["item"]["ingameId"]) for h in ov["heroes"] for s in h["slots"] if s.get("swap")}

    def use(gear):
        """Aki's pieces on Kise, all but one with a modification."""
        mods = {g: {"from": "Speed", "to": "Health"} for g in ids[1:]}
        ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": gear, "mods": mods}})[1]
        assert to_modify(ov) == {("kise", g) for g in ids[1:]}

    ids = [str(n) for n in range(113, 119)]
    akis, free = dict(zip(GEAR_SLOTS, ids)), {s: str(n) for n, s in enumerate(GEAR_SLOTS, 119)}
    use(akis)
    ov = undo(app)
    assert not to_modify(ov) and hero(ov, "aki")["slots"][1]["item"]["ingameId"] == ids[1]  # Aki's again, nobody chose it for Aki
    use(akis)
    assert not to_modify(app("/api/settings", {"keep": {"heroId": "kise", "gear": free}})[1])
    assert not to_modify(app("/api/settings", {"keep": {"heroId": "kise", "gear": akis}})[1])  # and they don't come back
    # A build given to another hero takes them along, also back.
    use(akis)
    assert to_modify(app("/api/settings", {"move": {"fromHeroId": "kise", "toHeroId": "tama"}})[1]) == {("tama", g) for g in ids[1:]}
    assert to_modify(app("/api/settings", {"move": {"fromHeroId": "tama", "toHeroId": "kise"}})[1]) == {("kise", g) for g in ids[1:]}

    def load(kind):
        items = [dict(i) for i in account()["items"]]
        items[13]["substats"] = [items[13]["substats"][0], {"type": kind, "value": 4, "rolls": 1, "modified": True}]
        scanner.save_scan({"heroes": [], "items": items}, "scanner")
        return to_modify(app("/api/settings", {})[1])
    assert load("Health") == {("kise", g) for g in ids[2:]}
    assert load("Speed") == {("kise", g) for g in ids[2:]}  # done once, also when the substat is changed back later


def test_a_substat_rolled_again_for_a_higher_value(app):
    form = asdict(opt.Request(sort="spd", mods=1, gem="high", mod_to=["Speed"], keep_current=True))
    got = app("/api/optimize", {"heroId": "kise", "form": form})[1]
    best = got["builds"][0]
    (item_id, m), = best["mods"].items()
    was = next(s for s in got["items"][item_id]["substats"] if s["type"] == "Speed")
    assert m["from"] == m["to"] == "Speed" and m["text"] == "Speed 4" and was["text"] == "Speed 3"
    ingame = got["items"][item_id]["ingameId"]
    ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": {ingame: m}}})[1]

    def note(ov):
        return [s["swap"] for h in ov["heroes"] for s in h["slots"] if s.get("swap")]
    todo = [{"from": "Speed 3", "to": "Speed 4"}]
    assert note(ov) == todo

    def load(value, modified):
        items = [dict(i) for i in account()["items"]]
        for i in items:
            if i["ingameId"] == ingame:
                i["substats"] = [{**s, "value": value, "modified": modified} if s["type"] == "Speed" else s for s in i["substats"]]
        scanner.save_scan({"heroes": [], "items": items}, "scanner")
        return note(app("/api/settings", {})[1])
    assert load(3, True) == todo  # modified with nothing gained: still to do
    assert load(4, True) == []
    # Chosen on a page that was still open from before that gear load: done, so nothing to do.
    again = {"keep": {"heroId": "kise", "gear": chosen(got), "mods": {ingame: m}}}
    assert note(app("/api/settings", again)[1]) == []


def test_a_piece_reforged_before_it_is_modified(app):
    data = account()
    for i in data["items"]:
        i["level"] = 85
    bring(app, data)
    form = asdict(opt.Request(sort="hp", mods=1, gem="high", mod_to=["Health"], mod_from=["Speed"], keep_current=True))

    def search():
        got = app("/api/optimize", {"heroId": "kise", "form": form})[1]
        build = next(b for b in got["builds"] if b["mods"] and set(b["items"]) == set(got["current"]["items"]))
        return got, build, {got["items"][i]["ingameId"]: m for i, m in build["mods"].items()}

    def planned():
        kise = hero(app("/api/settings", {})[1], "kise")
        return [s["swap"]["to"] for s in kise["slots"] if s.get("swap")], kise["modGain"]
    got, build, mods = search()
    app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got), "mods": mods}})
    text, gain = planned()
    assert text == ["Health 203"] and 0 < gain["hp"] < build["stats"]["hp"] - got["current"]["stats"]["hp"]  # the search counts it as reforged

    for i in data["items"]:
        i["level"] = 90
    scanner.save_scan({"heroes": [], "items": data["items"]}, "scanner")
    assert planned()[0] == ["Health 259"] and set(search()[2]) == set(mods)  # what a new search says now


def test_several_heroes_with_modifications(app):
    form = asdict(opt.Request(sort="hp", mods=1, mod_keep=["HealthPercent"], lower_ranked_only=True))
    rows, _ = several(app, {"kise": form, "aki": form})
    kise, aki = rows[0], rows[1]
    assert len(kise["mods"]) == len(aki["mods"]) == 1
    keeps = [{"heroId": r["heroId"], "gear": {i["gear"]: i["ingameId"] for i in r["items"]},
              "mods": {i["ingameId"]: r["mods"][i["id"]] for i in r["items"] if i["id"] in r["mods"]}} for r in (kise, aki)]
    ov = app("/api/settings", {"keeps": keeps})[1]
    assert [sum(bool(s.get("swap")) for s in hero(ov, h)["slots"]) for h in ("kise", "aki")] == [1, 1]


def test_a_form_from_before_there_were_modifications(app):
    form = asdict(opt.Request(sort="hp"))
    for k in ("mods", "gem", "mod_rolls", "mod_to", "mod_keep", "mod_from"):
        del form[k]
    got = app("/api/optimize", {"heroId": "kise", "form": form})[1]
    assert got["builds"] and not any(b["mods"] for b in got["builds"])
    assert "error" in app("/api/optimize", {"heroId": "kise", "form": {**form, "mods": 7}})[1]


def test_search_then_use_the_build(app):
    code, got = app("/api/optimize", {"heroId": "kise", "form": None})
    assert code == 200 and got["fromFribbels"] and got["complete"]
    assert got["form"]["limits"] == {"spd": [130, None]} and got["form"]["sort"] == "hp"  # the highest priority
    # Aki's gear is the best Kise may take: Tama ranks above.
    assert {got["items"][i]["ownerId"] for i in got["builds"][0]["items"]} == {"aki"}
    assert got["builds"][0]["stats"]["hp"] > got["current"]["stats"]["hp"] and len(got["current"]["items"]) == 6

    gear_ids = chosen(got)
    code, ov = app("/api/settings", {"keep": {"heroId": "kise", "gear": gear_ids}})
    assert code == 200
    kise, aki = hero(ov, "kise"), hero(ov, "aki")
    assert {s["slot"]: s["item"]["ingameId"] for s in kise["slots"]} == gear_ids
    assert all(s["item"] is None for s in aki["slots"])
    assert kise["stats"]["hp"] == got["builds"][0]["stats"]["hp"]  # worked out here, Fribbels hasn't yet
    # Searching again starts from the new plan: it is the build planned now.
    again = app("/api/optimize", {"heroId": "kise", "form": got["form"]})[1]
    assert set(again["current"]["items"]) == set(again["builds"][0]["items"]) and "form" not in again


def test_the_form_can_be_wrong(app):
    form = asdict(opt.Request())
    code, got = app("/api/optimize", {"heroId": "kise", "form": {**form, "sets": [["SpeedSet"], ["RageSet"]]}})
    assert code == 200 and "more than 6 pieces" in got["error"]
    assert "Top %" in app("/api/optimize", {"heroId": "kise", "form": {**form, "top": 0}})[1]["error"]
    assert "New" in app("/api/optimize", {"heroId": "kise", "form": {**form, "sets": [["NewSet"]]}})[1]["error"]
    assert "numbers" in app("/api/optimize", {"heroId": "kise", "form": {**form, "limits": {"spd": ["9", None]}}})[1]["error"]
    assert "Reload" in app("/api/optimize", {"heroId": "kise", "form": {}})[1]["error"]
    assert "substat" in app("/api/optimize", {"heroId": "kise", "form": {**form, "forced": {"Luck": None}}})[1]["error"]
    assert "Kise's S2 deals no damage" in app("/api/optimize", {"heroId": "kise", "form": {**form, "sort": "s2"}})[1]["error"]
    old = {k: v for k, v in form.items() if not k.startswith("forced")}  # a search the page stored before forced substats
    assert app("/api/optimize", {"heroId": "kise", "form": old})[1]["builds"]


def test_the_settings_come_without_a_search_and_a_search_can_be_stopped(app, monkeypatch):
    first = app("/api/optimize", {"heroId": "kise", "form": None, "search": False})[1]
    whole = app("/api/optimize", {"heroId": "kise", "form": None})[1]
    assert first["form"] == whole["form"] and "builds" not in first

    def search(*args, stop, **kwargs):  # goes on until the page gives it up
        assert app("/api/optimize/cancel", {"id": "another"})[0] == 200 and not stop.is_set()
        assert app("/api/optimize/cancel", {"id": "mine"})[0] == 200 and stop.is_set()
        return opt.Result([], False, {})
    monkeypatch.setattr(opt, "search", search)
    got = app("/api/optimize", {"heroId": "kise", "form": first["form"], "id": "mine"})[1]
    assert got["complete"] is False and not app.state._searches


def test_every_piece_has_the_forced_substats(app):
    form = asdict(opt.Request(forced={"HealthPercent": 10, "Speed": None}, forced_count=2, lower_ranked_only=False))
    got = app("/api/optimize", {"heroId": "kise", "form": form})[1]
    used = [got["items"][i] for b in got["builds"] for i in b["items"]]
    assert {i["ownerId"] for i in used if i["gear"] != "Ring"} == {"tama", "aki"}  # 30% and 12%, the others have 8% and 4%
    assert {i["ownerId"] for i in used if i["gear"] == "Ring"} == {"tama", "kise", "aki", None}  # Health % is their main stat
    skills = {h["heroId"]: h["skills"] for h in app.state.overview()["heroes"]}
    assert skills["kise"] == ["s1", "s3"]  # the page has no column for S2
    assert app("/api/optimize", {"heroId": "nobody", "form": None})[0] == 422
    gamedata.set_hero_data({"Kise": {"code": "c1047"}})
    code, got = app("/api/optimize", {"heroId": "kise", "form": None})
    assert code == 422 and "No base stats for Kise" in got["error"]


def test_a_build_with_gear_that_is_gone_is_refused(app):
    code, got = app("/api/settings", {"keep": {"heroId": "kise", "gear": {"Ring": "999999"}}})
    assert code == 422 and "Search again" in got["error"]
    assert app("/api/settings", {"keep": {"heroId": "kise", "gear": {"Ring": "101"}}})[0] == 422  # a weapon
    assert not plans.can_undo()


def test_the_page_form_and_fribbels_search_are_the_same_request():
    req = opt.Request.from_fribbels({**REQUEST, "inputSetsOne": ["SpeedSet"], "inputBootsStat": ["Speed"], "inputCrMaxLimit": 100,
                                     "excludeFilter": ["aki"], "inputExcludeSet": ["RageSet"]}, sort="ehp")
    assert opt.Request.from_page(json.loads(json.dumps(asdict(req)))) == req


def test_gear_is_searched_as_the_game_has_it_now():
    data = account()
    del data["items"][5]["ingameId"]  # entered by hand
    scan = {"items": [{k: v for k, v in i.items() if k != "equippedById"} for i in data["items"][:5]], "heroes": []}
    scan["items"][0] = {**scan["items"][0], "main": {"type": "Attack", "value": 999}}
    scan["items"].append(gear(0, "Ring", ingameId="555"))  # farmed since Fribbels' last import
    now, left_out = plans.current_gear(parse_save(data), scan)
    by_id = {i.ingame_id: i for i in now.items}
    assert set(by_id) == {"101", "102", "103", "104", "105", "555"} and left_out == len(data["items"]) - 5
    assert by_id["101"].main["value"] == 999 and by_id["101"].equipped_by_id == "tama"
    assert by_id["555"].id == plans.new_item_id("555") and by_id["555"].equipped_by_id is None
    everything, left_out = plans.current_gear(parse_save(data), None)
    assert len(everything.items) == len(data["items"]) - 1 and left_out == 1


def test_new_gear_from_the_scan_can_be_used(app):
    data = account()
    ring = gear(0, "Ring", "HealthSet", ("HealthPercent", 65), [("HealthPercent", 40, 5)], ingameId="555")
    appdata.write_json(appdata.SCAN_FILE, {"items": [*({**i, "id": i["ingameId"]} for i in data["items"]), ring], "heroes": []})
    got = app("/api/optimize", {"heroId": "kise", "form": asdict(opt.Request(sort="hp"))})[1]
    assert chosen(got)["Ring"] == "555"
    assert app("/api/settings", {"keep": {"heroId": "kise", "gear": chosen(got)}})[0] == 200
    assert next(i for i in plans.load().items if i.ingame_id == "555").equipped_by_id == "kise"


def test_the_page_can_look_up_who_wears_a_piece(app):
    """"Worn by" on Find a build matches `items` with what each hero wears in the overview, by in-game ID; the plan
    can say another hero."""
    items = [{**i, "id": i["ingameId"], "ingameEquippedId": "7" if i["equippedById"] == "aki" else ""} for i in account()["items"]]
    appdata.write_json(appdata.SCAN_FILE, {"items": items, "heroes": [{"unitId": "7", "name": "Tamarinne", "stars": 6, "awaken": 6}]})
    got = app("/api/optimize", {"heroId": "kise", "form": None})[1]
    ov = json.loads(urllib.request.urlopen(app.url + "/api/overview").read())
    wearer = {s["current"]["ingameId"]: h["displayName"] for h in ov["heroes"] for s in h["slots"] if s["current"]}
    assert {wearer.get(got["items"][i]["ingameId"]) for i in got["builds"][0]["items"]} == {"Tamarinne"}
    assert {got["items"][i]["ownerId"] for i in got["builds"][0]["items"]} == {"aki"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's own code")
def test_old_gear_of_a_hero_with_a_new_build_is_called_free():
    """The hero wears it until the next Equip, but it's in nobody's build (Mei Lin's in Hecate's search, 2026-12-25)."""
    page = (Path(server.__file__).parent / "web" / "shared.js").read_text(encoding="utf-8")
    code = "\n".join(line for line in page.splitlines() if line.startswith(("const leftBehind", "const wornText")))
    code += """
        const hecate = { heroId: "h", displayName: "Hecate" }, mei = { heroId: "m", displayName: "Mei Lin" }, spare = { heroId: null, displayName: "Ras" };
        console.log(JSON.stringify([[null, mei], ["m", mei], ["h", mei], [null, spare], [null, hecate], [null, undefined]].map(([ownerId, on]) => wornText({ ownerId }, on, hecate))));"""
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["Free, still on Mei Lin", "Worn by Mei Lin", "Worn by Mei Lin", "Worn by Ras", "Worn now", "Nobody wears it"]


def test_text_in_a_saved_search_is_ignored():
    q = {**REQUEST, "inputSpdMinLimit": '"><img src=x>', "inputAtkMaxLimit": "9", "inputFilterPriority": "x", "inputHpPriority": "3"}
    assert opt.Request.from_fribbels(q) == opt.Request.from_fribbels({"inputSpdPriority": 2, "inputPredictReforges": True,
        "inputAllowEquippedItems": True, "inputOrderedHeroPriority": True})


def test_the_page_offers_every_set():
    page = (Path(server.__file__).parent / "web" / "shared.js").read_text(encoding="utf-8")
    four, two = ({s + "Set" for s in json.loads(re.search(rf"const SETS_{n} = (\[.*\]);", page)[1])} for n in (4, 2))
    assert four == opt.FOUR_PIECE and two == set(SET_NAMES) - opt.FOUR_PIECE


# --- several heroes in rank order ---

def several(app, forms):
    req = urllib.request.Request(app.url + "/api/optimize/several", json.dumps({"forms": forms}).encode(), method="POST")
    with urllib.request.urlopen(req) as r:
        *rows, end = map(json.loads, r.read().splitlines())
    return rows, end["losers"]


def gear_of(row):
    return {i["gear"]: i["ingameId"] for i in row["items"]}


def ids(first):
    return {s: str(100 + first + n) for n, s in enumerate(GEAR_SLOTS)}


TAMA, KISE, AKI, FREE = ids(1), ids(7), ids(13), ids(19)


def test_several_heroes_in_rank_order_leave_each_others_gear_alone(app):
    # Aki's own old gear is its best, and its filters allow taking it back from Kise, who ranks above.
    greedy = asdict(opt.Request(sort="hp", lower_ranked_only=False, exclude_heroes=["tama"]))
    rows, losers = several(app, {"aki": greedy, "kise": None})
    assert [r["heroId"] for r in rows] == ["kise", "aki"]  # rank, not the order asked in
    assert gear_of(rows[0]) == AKI and rows[0]["form"]["sort"] == "hp" and not rows[0]["same"]
    assert rows[0]["stats"]["hp"] > rows[0]["now"]["hp"] and len(rows[0]["items"]) == 6
    assert gear_of(rows[1]) == FREE and not losers  # but Kise has it by now
    assert not plans.can_undo()  # only a search

    keeps = [{"heroId": r["heroId"], "gear": gear_of(r)} for r in rows]
    code, ov = app("/api/settings", {"keeps": keeps})
    assert code == 200
    for hero_id, build in (("kise", AKI), ("aki", FREE)):
        assert {s["slot"]: s["item"]["ingameId"] for s in hero(ov, hero_id)["slots"]} == build
    # Once more: nothing beats what they have, so nothing changes.
    rows, losers = several(app, {"aki": greedy, "kise": None})
    assert [r["same"] for r in rows] == [True, True] and not losers


def test_a_hero_without_a_build_keeps_its_gear_and_the_next_goes_on(app):
    nothing = asdict(opt.Request(sort="hp", limits={"spd": (9999, None)}))
    rows, losers = several(app, {"tama": nothing, "kise": asdict(opt.Request(sort="hp", lower_ranked_only=False)), "aki": None})
    assert "No build fits" in rows[0]["error"] and rows[0]["form"]["sort"] == "hp"
    assert gear_of(rows[1]) == AKI  # Tama's better gear stays Tama's
    assert "No filters yet" in rows[2]["error"]
    assert losers == [{"heroId": "aki", "left": 0}]
    with pytest.raises(urllib.error.HTTPError) as e:
        several(app, {"nobody": None})
    assert e.value.code == 422


def test_equally_good_builds_take_the_least_from_others(app):
    speed = asdict(opt.Request(sort="spd"))  # all gear has the same speed
    assert several(app, {"kise": speed})[0][0]["same"]  # the planned build stays
    data = account()
    for i in data["items"][6:12]:
        i["equippedById"] = None  # Kise has nothing: free gear before Aki's
    bring(app, data)
    rows, losers = several(app, {"kise": speed})
    assert not losers and "now" not in rows[0] and not set(gear_of(rows[0]).values()) & set(AKI.values())


def test_top_percent_counts_when_nothing_is_taken_from_others(app):
    # The free gear is the slot's third best of four: Top 50% leaves only Tama's and Aki's (and Tama ranks above).
    form = asdict(opt.Request(sort="spd", top=50, priority={"hp": 1}, limits={"hp": (1, None)}, lower_ranked_only=False))
    data = account()
    for i in data["items"][6:12]:
        i["equippedById"] = None
    for i in data["items"][18:]:
        i["substats"][1]["value"] = 9  # fast, but cut off by the filter
    bring(app, data)
    row = several(app, {"kise": form})[0][0]
    alone = app("/api/optimize", {"heroId": "kise", "form": form})[1]
    assert row["stats"]["spd"] == alone["builds"][0]["stats"]["spd"]
    assert not set(gear_of(row).values()) & set(FREE.values())


def test_a_piece_that_goes_back_with_a_dropped_keep(app):
    """Aki keeps Kise's planned ring. Kise takes it back, so Aki's own ring is planned for Aki again."""
    assert app("/api/settings", {"keep": {"heroId": "aki", "gear": {"Ring": KISE["Ring"]}}})[0] == 200
    own = asdict(opt.Request(sort="hp", equipped=False, exclude_sets=[], top=100))
    rows, _ = several(app, {"kise": {**own, "equipped": True}, "aki": own})
    code, ov = app("/api/settings", {"keeps": [{"heroId": r["heroId"], "gear": gear_of(r)} for r in rows if not r["same"]]})
    assert code == 200
    for r in rows:
        assert {s["slot"]: s["item"]["ingameId"] for s in hero(ov, r["heroId"])["slots"]} == gear_of(r)


@pytest.mark.parametrize("aki_has_gear", (True, False))
def test_a_build_that_was_moved_away_and_is_taken_back(app, aki_has_gear):
    if not aki_has_gear:
        data = account()
        for i in data["items"][12:18]:
            i["equippedById"] = None
        bring(app, data)
    assert app("/api/settings", {"move": {"fromHeroId": "tama", "toHeroId": "aki"}})[0] == 200
    form = asdict(opt.Request(sort="hp"))
    rows, _ = several(app, {"tama": form, "kise": form, "aki": form})
    assert [gear_of(r) for r in rows] == [TAMA, AKI, FREE]
    keeps = [{"heroId": r["heroId"], "gear": gear_of(r)} for r in rows]
    for _ in range(2):  # sent twice: planned already is fine
        code, ov = app("/api/settings", {"keeps": keeps})
        assert code == 200
        for r in rows:
            assert {s["slot"]: s["item"]["ingameId"] for s in hero(ov, r["heroId"])["slots"]} == gear_of(r)


def test_a_duplicate_hero_stays_the_same_copy_with_gear_from_others(app):
    data = account()
    for i in data["items"][6:18]:  # Fribbels' last import: which Kise and which Aki wore what
        i["ingameEquippedId"] = "71" if i["equippedById"] == "kise" else "81"
    bring(app, data)
    units = [{"unitId": u, "name": n, "stars": 6, "awaken": 6} for u, n in (("70", "Kise"), ("71", "Kise"), ("81", "Aki"))]
    appdata.write_json(appdata.SCAN_FILE, {"items": [{**i, "id": i["ingameId"]} for i in data["items"]], "heroes": units})
    ov = app("/api/settings", {"keeps": [{"heroId": "kise", "gear": AKI}]})[1]
    assert hero(ov, "kise")["unitId"] == "71"
    assert "u:71" in ov["toChange"]
    # Without a plan in Fribbels the copy that wears most of the build it is.
    for i in data["items"][6:12]:
        i["equippedById"] = None
    bring(app, data)
    ov = app("/api/settings", {"keeps": [{"heroId": "kise", "gear": {**KISE, "Ring": FREE["Ring"]}}]})[1]
    assert hero(ov, "kise")["unitId"] == "71"


def test_a_copy_goes_to_the_hero_that_has_it_in_fribbels(app):
    data = account()
    data["heroes"].append({"id": "kise2", "name": "Kise", "stars": 6})  # no plan in Fribbels
    for i in data["items"][6:12]:
        i["ingameEquippedId"] = "71" if i["gear"] != "Ring" else "81"
    data["items"][22]["ingameEquippedId"] = "71"  # a free ring
    bring(app, data)
    units = [{"unitId": u, "name": "Kise", "stars": 6, "awaken": 6} for u in ("70", "71")]
    appdata.write_json(appdata.SCAN_FILE, {"items": [{**i, "id": i["ingameId"]} for i in data["items"]], "heroes": units})
    ov = app("/api/settings", {"keeps": [{"heroId": "kise2", "gear": {**KISE, "Ring": FREE["Ring"]}}]})[1]
    assert hero(ov, "kise")["unitId"] == "71"  # though kise2 now has more of what copy 71 wears


def test_several_builds_are_used_all_or_none(app):
    good = {"heroId": "kise", "gear": AKI}
    assert app("/api/settings", {"keeps": [good, {"heroId": "aki", "gear": {"Ring": "999999"}}]})[0] == 422
    assert app("/api/settings", {"keeps": [good, {}]})[0] == 422
    assert not plans.can_undo()


def test_gear_worth_modifying(app):
    modify = lambda **more: app("/api/modify", {"forms": {}, "worn": False, "least": 0, **more})[1]  # noqa: E731
    got = modify()
    # Kise's search in Fribbels: health counts in full, speed for 2 thirds. Tama and Aki were never searched.
    assert set(got["heroes"]) == {"kise"} and set(got["leftOut"]) == {"tama", "aki"}
    form = asdict(opt.Request(priority={"hp": 1}, gem="high"))
    got = modify(forms={"tama": form, "kise": {**form, "limits": {"spd": [1000, None]}}, "aki": {"odd": 1}})
    tama = got["heroes"]["tama"]
    assert set(tama) == {"101", "103", "104", "105", "106"} and tama["101"] == {"from": "Speed 3", "to": "Health 259", "gain": round(259 * .0217, 1)}
    assert all(s["from"].startswith("Health") for s in got["heroes"]["kise"].values())  # too slow already: no speed may go
    assert set(got["leftOut"]) == {"aki"}
    assert modify(worn=True)["heroes"] == {}  # nobody wears anything without a gear load
    assert app("/api/modify", {"forms": None, "least": 0})[0] == app("/api/modify", {"forms": {}})[0] == 422


def test_gear_worn_in_the_game_worth_modifying(app):
    items = [{**i, "ingameEquippedId": "7" if i["equippedById"] == "aki" else ""} for i in account()["items"]]
    scanner.save_scan({"heroes": [{"unitId": "7", "name": "Kise", "stars": 6}], "items": items}, "scanner")
    got = app("/api/modify", {"forms": {}, "worn": True, "least": 0})[1]
    assert set(got["heroes"]) == {"kise"} and set(got["heroes"]["kise"]) <= {i["ingameId"] for i in items if i["ingameEquippedId"]}
    assert got["heroes"]["kise"]


def test_advice_counts_on_the_planned_modifications(app):
    speed = hero(app("/api/settings", {})[1], "kise")["stats"]["spd"]
    form = asdict(opt.Request(priority={"hp": 1}, gem="high", limits={"spd": (speed - 6, None)}))  # two pieces may lose Speed 3

    def losing():
        got = app("/api/modify", {"forms": {"kise": form}, "worn": False, "least": 0})[1]["heroes"]["kise"]
        return {i for i, s in got.items() if s["from"] == "Speed 3"}
    assert len(losing()) == 2
    gear = {s: str(n) for n, s in enumerate(GEAR_SLOTS, 107)}
    mods = {g: {"from": "Speed", "to": "Health", "value": 259} for g in ("107", "109")}
    app("/api/settings", {"keep": {"heroId": "kise", "gear": gear, "mods": mods}})
    assert not losing()


def test_an_odd_search_leaves_out_only_that_hero(app):
    odd = account()
    odd["heroes"][1]["optimizationRequest"] = {"inputSetsOne": 5}
    bring(app, odd)
    got = app("/api/modify", {"forms": {"aki": asdict(opt.Request(priority={"hp": 1}))}, "worn": False, "least": 0})[1]
    assert set(got["heroes"]) == {"aki"} and "kise" in got["leftOut"]
