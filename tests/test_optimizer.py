"""The gear optimizer against made-up gear: stats worked out by hand, and the search against trying every build."""

import itertools
import random
import threading
from collections import Counter
from dataclasses import replace

import pytest

np = pytest.importorskip("numpy")

from e7ge import gearscore  # noqa: E402
from e7ge import optimizer as opt  # noqa: E402
from e7ge.save import Item, parse_save  # noqa: E402
from e7ge.stats import GEAR_SLOTS, SET_NAMES  # noqa: E402

STATUS = {"lv60SixStarFullyAwakened": {"atk": 1000, "hp": 6000, "def": 600, "spd": 110, "chc": .15, "chd": 1.5,
                                       "eff": 0, "efr": .3, "bonusMaxHpPercent": 10},
          "lv50FiveStarFullyAwakened": {"atk": 800, "hp": 5000, "def": 500, "spd": 105, "chc": .15, "chd": 1.5,
                                        "eff": 0, "efr": .18},
          "skills": {"s1": {"hitTypes": ["crit", "normal"], "pow": .95, "rate": .9, "selfHpScaling": .08},
                     "s3": {"hitTypes": ["normal"], "pow": 1, "rate": .5, "selfDefScaling": .7, "selfSpdScaling": .0015,
                            "penetration": .5}}}
MAINS = {"Weapon": ["Attack"], "Helmet": ["Health"], "Armor": ["Defense"],
         "Necklace": ["CriticalHitDamagePercent", "CriticalHitChancePercent", "HealthPercent"],
         "Ring": ["HealthPercent", "AttackPercent", "EffectivenessPercent"], "Boots": ["Speed", "HealthPercent"]}
ROLL = {"AttackPercent": (4, 8), "HealthPercent": (4, 8), "DefensePercent": (4, 8), "EffectivenessPercent": (4, 8),
        "EffectResistancePercent": (4, 8), "Attack": (33, 46), "Health": (157, 202), "Defense": (28, 35),
        "Speed": (2, 4), "CriticalHitChancePercent": (3, 5), "CriticalHitDamagePercent": (4, 7)}


def gear(n, slot, set_name="SpeedSet", main=None, subs=(), level=90, **more):
    main = main or (MAINS[slot][0], opt.REFORGED_MAIN[MAINS[slot][0]])
    return {"id": f"i{n}", "gear": slot, "set": set_name, "rank": "Epic", "level": level, "enhance": 15,
            "main": {"type": main[0], "value": main[1]}, "name": "Made up",
            "substats": [{"type": t, "value": v, "rolls": r} for t, v, r in subs], **more}


def account(per_slot, seed, sets=SET_NAMES):
    r = random.Random(seed)
    items = []
    for slot in GEAR_SLOTS:
        for _ in range(per_slot):
            main = r.choice(MAINS[slot])
            kinds = r.sample([t for t in ROLL if t != main], 4)
            rolls = Counter(kinds + r.choices(kinds, k=5))
            items.append(gear(len(items), slot, r.choice(sets), (main, opt.REFORGED_MAIN[main]),
                              [(t, sum(r.randint(*ROLL[t]) for _ in range(c)), c) for t, c in rolls.items()],
                              r.choice([85, 90])))
    return parse_save({"heroes": [{"id": "h", "name": "Aki", "stars": 6, "bonusAtkPercent": 12, "aeiHp": 400}],
                       "items": items})


def every_build(save, req):
    """The scores of every build that fits, best first, worked out without the search's code for sets and sums. With
    modifications: the best score of every six items. A score is one number, or [sort, *then] when there is a `then`."""
    unit = opt.Unit(STATUS, save.heroes[0].raw, req.priority)
    pool = opt.candidates(save, "h", unit, req)
    six = {s: [i.id for i in pool[s]] for s in GEAR_SLOTS}
    if req.mods:
        pool = {s: [*p, *(opt.swapped(i, w) for i in p for w in opt.swaps(i, req))] for s, p in pool.items()}
    index = np.array(list(itertools.product(*(range(len(pool[s])) for s in GEAR_SLOTS))))
    total = unit.start + sum(np.array([unit.gear(i, req.reforge) for i in pool[s]])[k]
                             for s, k in zip(GEAR_SLOTS, index.T))
    names = np.column_stack([np.array([i.set for i in pool[s]])[k] for s, k in zip(GEAR_SLOTS, index.T)])
    held = {s: (names == s).sum(1) for s in SET_NAMES}
    for s, n in held.items():
        total = total + (n // opt.pieces(s))[:, None] * unit.set_bonus(s)
    factor = np.column_stack([1 + .3 * (held["RageSet"] >= 4) + .1 * (held["TorrentSet"] // 2) + .2 * (held["FervorSet"] >= 2),
                              held["PenetrationSet"] >= 2])
    asked = [g for g in req.sets if g]
    ok = np.zeros(len(index), bool)
    for choice in itertools.product(*asked):
        need = Counter()
        for s in choice:
            need[s] += opt.pieces(s)
        ok |= np.logical_and.reduce([held[s] >= n for s, n in need.items()] or [np.ones(len(index), bool)])
    for name, (lo, hi) in req.limits.items():
        value = opt.measure(name, total.T.__getitem__, factor, unit.skills)
        ok &= (value >= (-1e12 if lo is None else lo)) & (value <= (hi or 1e12))
    score = opt.measure(req.sort, total.T.__getitem__, factor, unit.skills)
    if req.then:
        score = np.column_stack([score, *(opt.measure(n, total.T.__getitem__, factor, unit.skills) for n in req.then)])
    if req.mods:
        ok &= sum((k >= len(six[s])).astype(int) for s, k in zip(GEAR_SLOTS, index.T)) <= req.mods
        same = sum(np.array([six[s].index(i.id) for i in pool[s]])[k] * 10 ** n
                   for n, (s, k) in enumerate(zip(GEAR_SLOTS, index.T)))
        best = {}
        for build, points in zip(same[ok].tolist(), score[ok].tolist()):
            best[build] = max(points, best.get(build, points))
        return np.array(sorted(best.values(), reverse=True))
    return np.array(sorted(score[ok].tolist(), reverse=True))


TWO = [s for s in SET_NAMES if s not in opt.FOUR_PIECE]
FOUR = sorted(opt.FOUR_PIECE)
SORTS = opt.SUMS + opt.RATINGS
PRIORITY = {"spd": 2, "hp": .5, "atk": -1, "res": -2}  # build scores on both sides of 0


def random_request(r):
    sets = r.choice([
        lambda: [], lambda: [[r.choice(FOUR)]], lambda: [r.sample(FOUR, 3), r.sample(TWO, 3)],
        lambda: [r.sample(TWO, 2)], lambda: [r.sample(TWO, 3), r.sample(TWO, 3)], lambda: [["HealthSet"], ["HealthSet"]],
        lambda: [r.sample(TWO, 4), r.sample(TWO, 4), r.sample(TWO, 4)]])()
    limits = {n: v for n, v in {
        "spd": (r.randint(120, 190), r.choice([None, None, 200])), "cr": (r.randint(20, 60), r.choice([None, 100])),
        "ehp": (r.randint(30, 60) * 1000, None), "mcdmg": (r.randint(2, 6) * 1000, r.choice([None, 9000])),
        "hp": (r.randint(8, 14) * 1000, None), "dmg": (2500, None), "eff": (None, 40),
        "ehpps": (6000, None), "cp": (r.randint(40, 70) * 1000, r.choice([None, 90000])), "s1": (1500, None),
        "s3": (r.randint(5, 10) * 100, r.choice([None, 1500])),
        "bs": (r.randint(-50, 150), r.choice([None, 170]))}.items() if r.random() < .3}
    return opt.Request(sets=sets, limits=limits, sort=r.choice([s for s in SORTS if s != "s2"]), priority=PRIORITY)


@pytest.fixture(params=["C", "numpy"])
def engine(request, monkeypatch):
    if request.param == "numpy":
        monkeypatch.setattr(opt, "native", lambda: None)
    elif not opt.native():
        pytest.skip("optimizer.c isn't compiled (python packaging/native.py)")


@pytest.mark.parametrize("seed", range(40))
def test_the_search_finds_the_same_builds_as_trying_all(seed, engine, monkeypatch):
    monkeypatch.setattr(opt, "LEAF", 2)  # deep trees, also with little gear
    monkeypatch.setattr(opt, "SEEDS", (2,))
    r = random.Random(seed)
    req = random_request(r)
    wanted = sorted({s for g in req.sets for s in g} | {"HealthSet", "SpeedSet", "PenetrationSet", "TorrentSet"})
    save = account(7, seed, wanted)
    everything = every_build(save, req)
    found = opt.search(save, "h", STATUS, req, keep=25)
    assert found.complete
    assert [b["stats"][req.sort] for b in found.builds] == everything[:25].tolist()
    assert len({tuple(i.id for i in b["items"]) for b in found.builds}) == len(found.builds)


@pytest.mark.parametrize("seed", range(30))
def test_with_modifications_too(seed, engine, monkeypatch):
    monkeypatch.setattr(opt, "SEEDS", (2,))
    r = random.Random(seed)
    limits = {n: v for n, v in {"spd": (r.randint(120, 160), r.choice([None, 175])), "cr": (r.randint(15, 45), r.choice([None, 60])),
                                "ehp": (25000, None), "eff": (None, 30), "mcdmg": (None, 6000), "s3": (300, r.choice([None, 900])),
                                "cp": (30000, r.choice([None, 60000])), "s2": (None, 100), "bs": (r.randint(-50, 100), r.choice([None, 120]))}.items() if r.random() < .3}
    req = opt.Request(limits=limits, sort=r.choice([s for s in SORTS if s != "s2"]), mods=r.randint(1, 6), gem=r.choice(list(opt.GEM_ROLLS)),
                      mod_rolls=r.randint(1, 2), mod_to=r.sample(list(opt.GEM), 2), mod_keep=r.sample(list(opt.GEM), 3), mod_from=r.choice([[], r.sample(list(opt.GEM), 6)]),
                      priority=PRIORITY, reforge=r.random() < .5,
                      forced=r.choice([{}, {"Speed": None, "Health": None, "AttackPercent": None}]))
    save = account(2, seed, ["HealthSet", "SpeedSet", "PenetrationSet"])
    found = opt.search(save, "h", STATUS, req, keep=25)
    assert found.complete
    assert [b["stats"][req.sort] for b in found.builds] == every_build(save, req)[:25].tolist()
    assert all(len(b["mods"]) <= req.mods for b in found.builds)
    unit = opt.Unit(STATUS, save.heroes[0].raw, PRIORITY)
    for b in found.builds:  # the stats are those of the build with its swaps, and it needs every one of them
        def stats(mods):
            return opt.build_stats(unit, [opt.swapped(i, mods[i.id]) if i.id in mods else i for i in b["items"]], req.reforge)
        assert stats(b["mods"]) == b["stats"]
        for n in b["mods"]:
            less = stats({k: v for k, v in b["mods"].items() if k != n})
            assert less[req.sort] < b["stats"][req.sort] or any(
                less[k] < (-1e12 if lo is None else lo) or less[k] > (hi or 1e12) for k, (lo, hi) in limits.items())


@pytest.mark.parametrize("mods", [0, 2])
@pytest.mark.parametrize("seed", range(20))
def test_equal_builds_are_picked_by_the_earlier_sorts(seed, mods, engine, monkeypatch):
    """Also which of the equal ones are in the list at all, when there is no room for each of them."""
    monkeypatch.setattr(opt, "SEEDS", (2,))
    r = random.Random(seed)
    sort, *then = r.choice([["spd", "eff", "cr"], ["eff", "spd"], ["res", "cd", "ehp"], ["cr", "spd", "s1"], ["spd", "cp"], ["bs", "spd"], ["cr", "bs"]])
    req = opt.Request(sort=sort, then=then, mods=mods, priority=PRIORITY, gem="high", mod_to=["EffectivenessPercent", "Speed"],
                      limits=r.choice([{}, {"hp": (9000, None)}, {sort: (None, 130)}]))
    save = account(2 if mods else 6, seed, ["HealthSet", "SpeedSet", "PenetrationSet"])
    everything = every_build(save, req)
    room = min(25, len(everything))
    found = opt.search(save, "h", STATUS, req, keep=25)
    assert found.complete
    assert [[b["stats"][k] for k in (sort, *then)] for b in found.builds] == everything[:room].tolist()
    assert len({tuple(i.id for i in b["items"]) for b in found.builds}) == room


def test_which_modifications_an_item_can_get():
    def item(slot="Weapon", **more):
        subs = [("Health", 200, 1), ("Speed", 8, 3), ("CriticalHitChancePercent", 4, 1), ("AttackPercent", 12, 2)]
        return Item.from_json(gear(1, slot, main=("Attack", 100), subs=subs, **more))
    req = opt.Request(mods=1, gem="high", mod_keep=["AttackPercent"])
    got = opt.swaps(item(level=85), req)
    assert {n for n, *_ in got} == {0, 2}  # Speed was rolled too often, Attack % is to be kept
    # No main stat, nothing it has, and no Defense on a weapon; on a helmet that's fine.
    assert {k for n, k, _ in got if n == 2} == {"HealthPercent", "CriticalHitDamagePercent", "EffectivenessPercent", "EffectResistancePercent"}
    assert "Defense" in {k for _, k, _ in opt.swaps(item("Helmet"), req)}
    # The gem's best value for one roll; on reforged gear it includes the reforge.
    assert (0, "HealthPercent", 8) in got and (0, "HealthPercent", 9) in opt.swaps(item(level=90), req)
    assert (0, "HealthPercent", 4) in opt.swaps(item(level=85), replace(req, gem="low"))
    assert (3, "HealthPercent", 9) in opt.swaps(item(level=85), replace(req, gem="mid", mod_keep=["Speed"]))
    # Counted as reforged, the new substat gains by the old one's rolls.
    after = opt.swapped(item(level=85), (3, "HealthPercent", 11))
    assert opt.item_stats(after)["HealthPercent"] == 14 and "AttackPercent" not in opt.item_stats(after)
    assert not opt.swaps(item(level=85, enhance=12), req)
    # Enough forced substats must stay.
    assert {n for n, k, _ in opt.swaps(item(level=85), replace(req, forced={"Health": None})) if k != "Health"} == {2}
    # Without a choice any substat may go, also one with a priority; `mod_from` names the ones that may.
    assert {n for n, *_ in opt.swaps(item(level=85), opt.Request(mods=1, priority={"atk": 2, "spd": 1}, mod_rolls=3))} == {0, 1, 2, 3}
    assert {n for n, k, _ in opt.swaps(item(level=85), replace(req, mod_from=["CriticalHitChancePercent", "AttackPercent"]))
            if k == "EffectivenessPercent"} == {2}


def test_the_same_substat_again_for_a_higher_value():
    boots = Item.from_json(gear(1, "Boots", level=85, subs=[("Attack", 40, 1), ("AttackPercent", 8, 1), ("CriticalHitChancePercent", 6, 2)]))

    def again(**more):
        return [(boots.substats[n]["type"], v) for n, k, v in opt.swaps(boots, opt.Request(**{"mods": 1, "gem": "high", **more}))
                if k == boots.substats[n]["type"]]
    assert again() == [("Attack", 47)]  # the others are at the gem's best already
    assert again(mod_keep=["Attack"], mod_from=["Speed"]) == [("Attack", 47)]  # it doesn't go, so it may
    assert not again(mod_to=["Speed"]) and not again(gem="mid")
    assert again(mod_to=["Attack"]) == [("Attack", 47)]
    boots.substats[1]["modified"] = True
    assert not again()


def test_a_modified_item_can_only_change_that_substat_again():
    weapon = Item.from_json(gear(1, "Weapon", subs=[("Health", 200, 1), ("Speed", 3, 1)]))
    weapon.substats[1]["modified"] = True
    assert {n for n, *_ in opt.swaps(weapon, opt.Request(mods=1))} == {1}


def test_two_two_piece_sets_with_two_free_slots_count_what_the_free_slots_complete(engine):
    """The trial version missed these: the two free pieces can complete a third set, or double one."""
    save = account(7, 3, ["HealthSet", "ImmunitySet", "CriticalSet"])
    req = opt.Request(sets=[["HealthSet"], ["ImmunitySet"]], sort="hp")
    found = opt.search(save, "h", STATUS, req, keep=500)
    assert [b["stats"]["hp"] for b in found.builds] == every_build(save, req)[:500].tolist()
    held = [Counter(i.set for i in b["items"]) for b in found.builds]
    assert any(h["HealthSet"] == 4 for h in held) and all(h["HealthSet"] >= 2 <= h["ImmunitySet"] for h in held)


@pytest.mark.parametrize("keep_current", [False, True])
def test_a_maximum_on_a_stat_that_no_gear_changes(engine, keep_current):
    """optimizer.c found nothing here: the weight of a stat without any spread was a billion."""
    items = [gear(n, slot, "HealthSet", subs=[("HealthPercent", 4 + n % 7, 1)], equippedById="h" if n < 6 else None)
             for n, slot in enumerate(GEAR_SLOTS * 4)]
    save = parse_save({"heroes": [{"id": "h", "name": "Aki"}], "items": items})
    req = opt.Request(limits={"spd": (None, 300)}, sort="hp", keep_current=keep_current)
    found = opt.search(save, "h", STATUS, req, keep=5)
    assert found.complete and len(found.builds) == (1 if keep_current else 5)
    assert [b["stats"]["hp"] for b in found.builds] == every_build(save, req)[:5].tolist()


def test_the_time_limit_stops_the_search(engine):
    found = opt.search(account(7, 1), "h", STATUS, opt.Request(), seconds=0)
    assert not found.complete


def test_a_stopped_search_gives_the_builds_found_so_far(engine, monkeypatch):
    stop, offer = threading.Event(), opt._Search.offer

    def first(self, *args):
        offer(self, *args)
        stop.set()
    monkeypatch.setattr(opt._Search, "offer", first)
    found = opt.search(account(30, 1), "h", STATUS, opt.Request(sort="cp"), stop=stop)
    assert not found.complete and found.builds


def test_sets_the_gear_cannot_make_give_no_builds():
    save = account(5, 1, ["SpeedSet"])
    found = opt.search(save, "h", STATUS, opt.Request(sets=[["HealthSet"]]))
    assert found.complete and not found.builds
    with pytest.raises(ValueError):
        opt.set_patterns(opt.Request(sets=[["SpeedSet"], ["AttackSet"]]))


def test_stats_of_a_build():
    items = [Item.from_json(d) for d in (
        gear(1, "Weapon", subs=[("Speed", 10, 3), ("CriticalHitChancePercent", 5, 1)]), gear(2, "Helmet"),
        gear(3, "Armor"), gear(4, "Necklace", "HealthSet", ("CriticalHitDamagePercent", 70)),
        gear(5, "Ring", "HealthSet", ("HealthPercent", 65)), gear(6, "Boots", main=("Speed", 45)))]
    hero = {"stars": 6, "bonusAtkPercent": 12, "aeiAtk": 100, "aeiSpeed": 5, "finalHpMultiplier": 10}
    got = opt.build_stats(opt.Unit(STATUS, hero), items)
    assert got["atk"] == 1000 + 120 + 100 + 525
    assert got["hp"] == round((6000 + 2835 + 3900 + 1200) * 1.2)  # 10% of the hero + 10% set by hand, on the total
    assert got["def"] == 600 + 310
    assert got["spd"] == int(110 + 5 + 10 + 45 + 110 * .25)
    assert (got["cr"], got["cd"], got["eff"], got["res"]) == (20, 220, 0, 30)
    assert got["ehp"] == int(16722 * (910 / 300 + 1))
    assert got["mcdmg"] == int(1745 * 2.2)
    assert got["dmg"] == int(1745 * (1 + .2 * 1.2))
    assert got["cp"] == int((1745 * 1.6 * (1 + .2 * 2.2) * (1 + 152.5 * .02) + 16722 + 910 * 9.3) * (1 + .3 / 4))
    assert got["s1"] == int((1745 * .9 + 16722 * .08) * .95 * 1.871 * 2.2 / 6)  # 1500 defense divides damage by 6
    assert got["s2"] == 0  # not in the data: it deals no damage
    assert got["s3"] == int((1745 * .5 + 910 * .7) * (1 + 197.5 * .0015) * 1.871 / 3.5)  # half the defense, never crits
    assert opt.Unit(STATUS, {"stars": 5}).start.tolist() == [800, 5000, 500, 105, 15, 150, 0, 18, 0]

    def build_score(**priority):
        return opt.build_stats(opt.Unit(STATUS, hero, priority), items)["bs"]
    # Points: speed 2 x 10 + the boots' main stat (26), health two main stats, attack one, crit chance 5 x 1.6.
    assert build_score(spd=2, hp=1, atk=-1) == 46 + 52 / 2 - 26 / 2  # each next to the highest priority
    assert build_score(spd=.2, hp=.1, atk=-.1) == 59
    assert build_score(atk=-3) == -26 and build_score() == build_score(eff=1) == 0
    everything = dict.fromkeys(opt.STATS, 1)
    assert build_score(**everything) == sum(gearscore.score(i) for i in items)


@pytest.mark.parametrize("priority", [PRIORITY, {"spd": 1}, {"atk": -1, "cr": -.5}])
def test_the_best_build_score(priority, engine):
    save = account(6, 3)
    req = opt.Request(sort="bs", priority=priority)
    found = opt.search(save, "h", STATUS, req, keep=60)
    assert found.complete and [b["stats"]["bs"] for b in found.builds] == every_build(save, req)[:60].tolist()


def test_a_build_score_needs_priorities():
    save = account(2, 1)
    with pytest.raises(ValueError, match="stats with a priority"):
        opt.search(save, "h", STATUS, opt.Request(sort="bs"))
    # Sorted by it before the priorities went: no reason to stop.
    assert opt.search(save, "h", STATUS, opt.Request(sort="spd", then=["bs", "hp"]), keep=2).builds


def test_skill_damage_is_what_another_calculator_gives(monkeypatch):
    """Ras with 3250 attack, 13000 health and 250% crit damage on 1000 defense:
    https://www.hideoutgacha.com/games/epic-seven/tools/damage-calculator shows 4280, 5262 and 4841 (rounded)."""
    monkeypatch.setattr(opt, "TARGET_DEFENSE", 1000)
    crits = {"hitTypes": ["crit", "crushing", "normal", "miss"], "pow": 1}
    status = {**STATUS, "skills": {"s1": {**crits, "rate": .9, "selfHpScaling": .08}, "s2": {**crits, "rate": 1.5},
                                   "s3": {**crits, "rate": .9, "selfHpScaling": .12}}}
    skills = opt.Unit(status, {}).skills
    total = np.array([3250, 13000, 1000, 100, 100, 250, 0, 0], float)
    got = [opt.measure(n, total.__getitem__, np.array([1, 0]), skills) for n in opt.SKILLS]
    assert got == pytest.approx([4280, 5262, 4841], abs=1)


def test_the_penetration_set_does_less_for_a_skill_that_ignores_defense():
    assert opt.penetration() == pytest.approx(6 / 5.25) and opt.penetration(.5) == pytest.approx(3.5 / 3.125)
    assert opt.penetration(0) == 1


def test_a_skill_without_damage_cannot_pick_a_build():
    save = account(2, 1)
    for req in (opt.Request(sort="s2"), opt.Request(limits={"s2": (100, None)}), opt.Request(limits={"s2": (0, None)})):
        with pytest.raises(ValueError, match="S2 deals no damage"):
            opt.search(save, "h", STATUS, req)
    assert opt.search(save, "h", STATUS, opt.Request(limits={"s2": (None, 100)})).builds


def test_level_85_gear_counts_as_reforged():
    subs = [("Speed", 9, 3), ("Attack", 80, 2), ("CriticalHitDamagePercent", 24, 5), ("HealthPercent", 6, 1)]
    raw = gear(1, "Boots", main=("Speed", 40), subs=subs, level=85)
    item = Item.from_json(raw)
    assert opt.item_stats(item) == {"Speed": 45 + 11, "Attack": 102, "CriticalHitDamagePercent": 30, "HealthPercent": 7}
    assert opt.item_stats(item, reforge=False) == {"Speed": 49, "Attack": 80, "CriticalHitDamagePercent": 24, "HealthPercent": 6}
    for other in ({"level": 88}, {"name": "Gaveleet's Boots"}, {"enhance": 12}):  # can't be reforged
        assert opt.item_stats(Item.from_json({**raw, **other}))["Attack"] == 80


def test_which_gear_may_be_used():
    items = [gear(1, "Boots"), gear(2, "Boots", equippedById="above"), gear(3, "Boots", equippedById="below"),
             gear(4, "Boots", locked=True), gear(5, "Boots", equippedById="h", locked=True),
             gear(6, "Boots", main=("HealthPercent", 65)), gear(7, "Boots", "RageSet"),
             gear(8, "Boots", subs=[("Speed", 20, 5)], enhance=12), gear(9, "Ring")]
    save = parse_save({"heroes": [{"id": i, "name": "Aki"} for i in ("above", "h", "below")], "items": items})
    unit = opt.Unit(STATUS, {})

    def ids(**options):
        return [int(i.id[1:]) for i in opt.candidates(save, "h", unit, opt.Request(**options))["Boots"]]
    assert ids() == [1, 3, 5, 6, 7, 8]
    assert ids(lower_ranked_only=False, locked=True) == [1, 2, 3, 4, 5, 6, 7, 8]
    assert ids(equipped=False, mains={"Boots": ["Speed"]}, exclude_sets=["RageSet"], min_enhance=15) == [1, 5]
    assert ids(exclude_heroes=["below", "h"]) == [1, 5, 6, 7, 8]  # never the hero's own
    assert ids(keep_current=True) == [5]
    assert ids(priority={"spd": 1}, top=25) == [8, 1]  # 25% of all 8 boots
    assert ids(priority={"spd": 1, "hp": 1.9}, top=1) == [8] and ids(priority={"spd": 1, "hp": 2.1}, top=1) == [6]  # weights in between count
    assert ids(forced={"Speed": None}) == [1, 3, 5, 7, 8]  # as the main stat or a substat
    assert ids(forced={"Speed": 50}) == [8] and ids(forced={"Speed": None, "HealthPercent": 60}) == [1, 3, 5, 6, 7, 8]
    assert ids(forced={"Speed": None, "HealthPercent": None}, forced_count=2) == []
    assert ids(sets=[["SpeedSet"], ["HealthSet"]]) == [1, 3, 5, 6, 8]  # no free slots: only those sets
    assert 7 in ids(sets=[["SpeedSet"]])


def test_a_search_saved_in_fribbels():
    req = opt.Request.from_fribbels({
        "inputSetsOne": ["SpeedSet"], "inputSetsTwo": ["ImmunitySet", "HealthSet"], "inputSetsThree": [],
        "inputBootsStat": ["Speed"], "inputRingStat": [], "inputSpdMinLimit": 250, "inputSpdMaxLimit": opt.NO_MAX,
        "inputCrMinLimit": 0, "inputCrMaxLimit": 105, "inputMinEhpLimit": 100000, "inputMinDmgHLimit": 6000,
        "inputFilterPriority": 35, "inputSpdPriority": 3, "inputAtkPriority": -1, "inputHpPriority": 0,
        "inputPredictReforges": True, "inputAllowEquippedItems": True, "inputOrderedHeroPriority": True}, sort="ehp")
    assert req == opt.Request(
        sets=[["SpeedSet"], ["ImmunitySet", "HealthSet"]], mains={"Boots": ["Speed"]},
        limits={"spd": (250, None), "cr": (None, 105), "ehp": (100000, None), "dmgh": (6000, None)},
        priority={"atk": -1, "spd": 3}, top=35, sort="ehp")


def test_the_modifications_worth_most_for_a_build():
    subs = [("CriticalHitChancePercent", 5, 1), ("EffectivenessPercent", 8, 1)]
    items = [Item.from_json(gear(n, s, "HealthSet", subs=subs)) for n, s in enumerate(GEAR_SLOTS)]
    req = opt.Request(priority={"cr": 1, "atk": .1})

    def found(crit, **more):
        r = replace(req, **more)
        return opt.worth_modifying(opt.Unit(STATUS, {"stars": 6, "bonusCr": crit}, r.priority), items, r)
    over = found(200)  # crit chance far over 100% already: more of it is worth nothing
    assert over and all(k != "CriticalHitChancePercent" for (_, k, _), _ in over.values())
    assert {n for (n, *_), _ in found(0, gem="high").values()} == {1}  # crit stays, effectiveness goes
    unit = opt.Unit(STATUS, {"stars": 6}, req.priority)
    best = opt.worth_modifying(unit, items, replace(req, gem="high"))
    after = opt.build_stats(unit, [opt.swapped(i, best[i.id][0]) if i.id in best else i for i in items])
    before = opt.build_stats(unit, items)
    assert abs(after["bs"] - before["bs"] - sum(gain for _, gain in best.values())) <= 1
    low = before["eff"]
    kept = opt.worth_modifying(unit, items, replace(req, gem="high", limits={"eff": (low - 10, None)}))  # room for one
    assert sum(n == 1 for (n, *_), _ in kept.values()) == 1


def test_a_change_that_needs_a_smaller_one_goes_with_it():
    items = [Item.from_json(gear(0, "Weapon", subs=[("Speed", 3, 1), ("Attack", 90, 6)])),
             Item.from_json(gear(1, "Helmet", subs=[("EffectivenessPercent", 8, 1), ("Attack", 90, 6)]))]
    req = opt.Request(priority={"hp": 1, "spd": .1}, gem="high", mod_to=["Speed", "HealthPercent"], mod_keep=["Attack"])
    unit = opt.Unit(STATUS, {"stars": 6}, req.priority)
    req.limits = {"spd": (opt.build_stats(unit, items)["spd"], None)}
    for least in (0, 1, 5, 8):  # whatever is left out, the rest together stays within the limits
        found = opt.worth_modifying(unit, items, req, least)
        after = opt.build_stats(unit, [opt.swapped(i, found[i.id][0]) if i.id in found else i for i in items])
        assert after["spd"] >= req.limits["spd"][0] and all(gain >= least for _, gain in found.values())
