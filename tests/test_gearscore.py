"""The game's Equipment Score and the enhance advice (gearscore.py)."""

import http.client
import json
import threading

import pytest

from e7ge import gearscore, scanner, server
from e7ge.overview import item_summary
from e7ge.save import Item

SHORT = {"atk%": "AttackPercent", "hp%": "HealthPercent", "def%": "DefensePercent", "eff": "EffectivenessPercent",
         "res": "EffectResistancePercent", "spd": "Speed", "cc": "CriticalHitChancePercent",
         "cd": "CriticalHitDamagePercent", "atk": "Attack", "hp": "Health", "def": "Defense"}


def piece(main, subs, gear="Boots", enhance=15, level=85, rank="Epic", rolls=()):
    kind, value = main
    return Item.from_json({
        "id": "x", "ingameId": 1, "gear": gear, "rank": rank, "set": "SpeedSet", "level": level, "enhance": enhance,
        "main": {"type": SHORT[kind], "value": value},
        "substats": [{"type": SHORT[k], "value": v, "rolls": rolls[n] if rolls else 1}
                     for n, (k, v) in enumerate(subs.items())]})


# (main stat, substats, the Equipment Score on the game's screen), from public guides and test_reader.py
SCREENS = [
    (("cd", 11), {"hp%": 7, "atk%": 7, "spd": 4, "cc": 4}, 32),
    (("cd", 20), {"hp%": 11, "atk%": 7, "spd": 4, "cc": 4}, 39),
    (("cd", 24), {"hp%": 11, "atk%": 7, "spd": 7, "cc": 4}, 47),
    (("cd", 31), {"hp%": 11, "atk%": 13, "spd": 7, "cc": 4}, 55),
    (("def", 300), {"spd": 3, "def%": 33, "res": 12, "eff": 8}, 84),
    (("def", 310), {"spd": 3, "def%": 40, "res": 15, "eff": 9}, 96),
    (("def", 310), {"hp": 216, "cd": 11, "spd": 20, "atk%": 8}, 91),
    (("def", 310), {"eff": 9, "spd": 21, "cc": 11, "hp": 234}, 99),
    (("hp", 2765), {"atk%": 8, "cd": 26, "cc": 10, "spd": 9}, 97),
    (("hp", 2835), {"hp%": 14, "spd": 16, "def%": 9, "res": 18}, 99),
    (("atk", 515), {"atk%": 14, "cd": 15, "cc": 16, "spd": 8}, 98),
    (("atk", 515), {"atk%": 37, "spd": 4, "cc": 5, "eff": 14}, 92),
    (("atk", 525), {"hp%": 32, "eff": 18, "res": 18, "spd": 4}, 102),
    (("hp%", 65), {"hp": 675, "atk": 97, "cc": 5, "atk%": 14}, 70),
    (("cd", 70), {"cc": 6, "spd": 13, "def%": 14, "atk%": 13}, 88),
    (("atk%", 12), {"cd": 7, "hp%": 7, "eff": 5, "def%": 7}, 31),
]


@pytest.mark.parametrize("main, subs, shown", SCREENS)
def test_score_is_the_games(main, subs, shown):
    assert gearscore.score(piece(main, subs)) == shown


def test_score_of_numbers_stored_as_text():
    assert item_summary(piece(("atk", "500"), {"spd": "4"}))["score"] == 32


def test_reforged_score():
    # The same armor before and after its reforge, both on screens above.
    item = piece(("def", 300), {"spd": 3, "def%": 33, "res": 12, "eff": 8}, "Armor", rolls=(1, 5, 2, 1))
    assert (item_summary(item)["score"], item_summary(item)["reforgedScore"]) == (84, 96)
    item.enhance = 12
    assert "reforgedScore" not in item_summary(item)


@pytest.mark.parametrize("kind, level, rank, published", [
    ("Speed", 88, "Epic", {3: 49.751, 4: 49.751, 5: .498}),
    ("Speed", 88, "Heroic", {2: 8.333, 3: 52.083, 4: 39.583}),
    ("Speed", 88, "Rare", {2: 17.033, 3: 54.945, 4: 28.022}),
    ("Speed", 85, "Epic", {2: 33.223, 3: 33.223, 4: 33.223, 5: .332}),
    ("Speed", 85, "Heroic", {1: 3.833, 2: 34.843, 3: 34.843, 4: 26.481}),
    ("Speed", 85, "Rare", {1: 7.721, 2: 36.765, 3: 36.765, 4: 18.750}),
    ("AttackPercent", 85, "Epic", dict.fromkeys(range(4, 9), 20)),
    ("AttackPercent", 85, "Rare", {4: 20, 5: 40, 6: 20, 7: 20}),
    ("CriticalHitChancePercent", 88, "Rare", {3: 25, 4: 25, 5: 50}),
    ("CriticalHitDamagePercent", 85, "Rare", {4: 25, 5: 50, 6: 25}),
    ("CriticalHitDamagePercent", 88, "Rare", {4: 20, 5: 40, 6: 20, 7: 20}),
])
def test_rolls_match_the_published_chances(kind, level, rank, published):
    np = pytest.importorskip("numpy")
    low, high = gearscore.ROLLS[kind][level > 85]
    values = gearscore.rolled(np.linspace(low, high, 100_001)[:-1], kind.endswith("Percent"), gearscore.QUALITY[rank])
    ours = {int(v): float((values == v).mean() * 100) for v in np.unique(values)}
    assert ours.keys() == published.keys()
    assert all(abs(ours[v] - published[v]) < .7 for v in published)


DAMAGE = {"atk%": 8, "cc": 5, "cd": 7, "spd": 4}


def test_forecast():
    pytest.importorskip("numpy")
    good = gearscore.forecast(piece(("atk", 100), DAMAGE, "Weapon", 0), 80, True)
    assert good == gearscore.forecast(piece(("atk", 100), DAMAGE, "Weapon", 0), 80, True)
    assert good["damage"]["chance"] > .9 > good["support"]["chance"]
    assert good["damage"]["hits"] == {3: 0, 6: 0, 9: 0, 12: 0}  # every roll counts for a damage dealer
    # One roll left, one in four goes into speed; nothing else counts for a support hero.
    last = gearscore.forecast(piece(("atk", 400), {"spd": 12, "atk%": 8, "cc": 5, "cd": 7}, "Weapon", 12), 0, False)
    assert last["support"]["chance"] == 1 and last["support"]["hits"] == {}
    assert last["support"]["expected"] in (49, 50)  # 24.8 for the main stat + 24 for speed + 1/4 of a roll
    # A goal nothing can reach: stop at every step.
    never = gearscore.forecast(piece(("atk", 100), DAMAGE, "Weapon", 0), 150, True)["damage"]
    assert never["chance"] == 0 and set(never["hits"].values()) == {None}


def test_heroic_gear_gets_its_fourth_substat_last():
    pytest.importorskip("numpy")
    three = {"eff": 5, "res": 5, "hp%": 5}
    at_12 = gearscore.forecast(piece(("atk", 400), three, "Weapon", 9, rank="Heroic"), 0, False)["damage"]
    at_9 = gearscore.forecast(piece(("atk", 400), three, "Weapon", 6, rank="Heroic"), 0, False)["damage"]
    assert at_9["hits"] == {9: 0, 12: 0}
    # A weapon can't get defense: of the five substats left (health, attack %, both crits, speed) four are useful.
    assert at_12["expected"] > 24 + .7 * 4


@pytest.mark.parametrize("change", [{"enhance": 15}, {"level": 71}, {"rank": "Good"}])
def test_gear_without_a_forecast(change):
    assert gearscore.can_forecast(piece(("atk", 100), DAMAGE, "Weapon", 0))
    assert not gearscore.can_forecast(piece(("atk", 100), DAMAGE, "Weapon", **{"enhance": 0, **change}))


def test_enhance_page():
    pytest.importorskip("numpy")
    gear = [piece(("atk", 100), DAMAGE, "Weapon", 0), piece(("atk", 500), DAMAGE, "Weapon"),
            piece(("atk", 50), DAMAGE, "Weapon", 0, level=58)]
    scanner.save_scan({"items": [i.raw for i in gear], "heroes": []}, "test")
    srv = server.make_server(None, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(goal):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        conn.request("POST", "/api/enhance", json.dumps({"goal": goal}))
        answer = conn.getresponse()
        return answer.status, json.loads(answer.read())
    try:
        status, answer = post(80)
        assert status == 200 and answer["leftOut"] == 1
        assert [i["roles"]["damage"]["chance"] > .9 for i in answer["items"]] == [True]
        assert [post(goal)[0] for goal in ("80", True, 500, None)] == [422] * 4
    finally:
        srv.shutdown()
        srv.server_close()
