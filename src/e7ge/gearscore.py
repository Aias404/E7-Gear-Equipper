"""The game's Equipment Score of a piece, and what to expect from enhancing it to +15.

`score` gives the number the game shows under "Equipment Score". The formula was worked out from game screens (tests/test_gearscore.py has them).

`forecast` plays the rest of the enhancing many times over, with the chances the game's makers published
(https://page.onstove.com/epicseven/global/view/7902683): every +3 raises one substat, each as likely as the
others; gear with fewer than four gets the missing ones last, at +12 (Heroic) or +9 and +12 (Rare).
"""

from __future__ import annotations

import functools
import math

from e7ge.save import Item
from e7ge.stats import NEVER_ON, REFORGE_GAIN, REFORGED_MAIN, SUBSTAT_TYPES

# Points per 1 of a substat. Flat attack and health fit the screens seen to within a point; flat defense is a
# GUESS (no screen with one yet).
WEIGHT = {
    "AttackPercent": 1, "HealthPercent": 1, "DefensePercent": 1, "EffectivenessPercent": 1, "EffectResistancePercent": 1,
    "Speed": 2, "CriticalHitChancePercent": 1.6, "CriticalHitDamagePercent": 8 / 7,
    "Attack": .0775, "Health": .0217, "Defense": .16,
}
MAIN_POINTS = 26  # a reforged main stat; less in proportion

# What one enhancement adds to a substat on Epic gear, from up to (not including), all equally likely, rounded
# down: level 72 to 85, then above. Heroic gets 95% of it, Rare 90% (whole percents: rounded to the nearest).
ROLLS = {
    "Attack": ((33.17, 46.77), (37.91, 53.45)), "Health": ((157.49, 202.51), (178.49, 229.51)),
    "Defense": ((28, 35.01), (32, 40.01)), "Speed": ((2, 5.01), (3, 5.01)),
    "CriticalHitChancePercent": ((3, 6), (3, 7)), "CriticalHitDamagePercent": ((4, 8), (4, 9)),
    **{f"{s}Percent": ((4, 9), (5, 10)) for s in ("Attack", "Health", "Defense", "Effectiveness", "EffectResistance")},
}
QUALITY = {"Epic": 1, "Heroic": .95, "Rare": .9}
LOWEST_LEVEL = 72  # the published chances for weaker gear are lower still: not worth enhancing

# What each kind of hero gets out of a piece: its useful stats. Flat attack, health and defense count for nobody.
ROLES = {
    "damage": ("AttackPercent", "CriticalHitChancePercent", "CriticalHitDamagePercent", "Speed"),
    "bruiser": ("HealthPercent", "DefensePercent", "CriticalHitChancePercent", "CriticalHitDamagePercent", "Speed"),
    "support": ("HealthPercent", "DefensePercent", "EffectResistancePercent", "Speed"),
    "debuffer": ("EffectivenessPercent", "HealthPercent", "DefensePercent", "Speed"),
}

RUNS = 4000  # per piece: a chance is right to about 1 in 100
WORTH = .1  # below this chance of reaching the goal it's better to stop


def score(item: Item, reforged: bool = False) -> int:
    """The piece's Equipment Score as the game shows it; `reforged`: once level 85 gear at +15 is reforged."""
    return math.floor(sum(points(item, reforged).values()) + 1e-6)


def points(item: Item, reforged: bool = False) -> dict:
    """Gear stat -> its share of the Equipment Score, before the game rounds the sum down."""
    out = {item.main.get("type"): MAIN_POINTS if reforged else _main_points(item)}
    for s in item.substats:
        kind, value = s.get("type"), float(s.get("value") or 0)
        if kind in WEIGHT:
            if reforged:
                value += REFORGE_GAIN[kind][_rolls(s)]
            out[kind] = out.get(kind, 0) + WEIGHT[kind] * value
    return out


def _main_points(item: Item) -> float:
    return MAIN_POINTS * float(item.main.get("value") or 0) / REFORGED_MAIN.get(item.main.get("type"), math.inf)


def _rolls(substat: dict) -> int:
    return min(max(int(substat.get("rolls") or 1), 1), 6)


def can_forecast(item: Item) -> bool:
    return (item.enhance < 15 and item.level >= LOWEST_LEVEL and item.rank in QUALITY and len(item.substats) <= 4
            and item.main.get("type") in REFORGED_MAIN and all(s.get("type") in WEIGHT for s in item.substats))


def forecast(item: Item, goal: float, reforge: bool) -> dict:
    """What enhancing to +15 (and then reforging, with `reforge`) brings, per role: `expected`, the average score
    counting only the stats that role uses; `chance` of at least `goal`; and `hits`: at each stop on the way
    there, how many of the new rolls must have gone into those stats to go on (0: go on anyway, None: stop)."""
    return _forecast(item.gear, item.rank, item.level, item.enhance // 3, item.main["type"],
                     tuple((s["type"], float(s.get("value") or 0), _rolls(s)) for s in item.substats), goal, reforge)


def rolled(roll, percent, quality):
    """What the game adds for these rolls (numpy)."""
    import numpy as np

    return np.where(percent, np.floor(np.floor(roll) * quality + .5), np.floor(roll * quality)).astype(int)


@functools.lru_cache(maxsize=8192)
def _forecast(gear, rank, level, step, main_type, substats, goal, reforge):
    import numpy as np

    rng = np.random.default_rng(1)  # the same piece always gets the same advice
    index = {k: n for n, k in enumerate(SUBSTAT_TYPES)}
    percent = np.array([k.endswith("Percent") for k in SUBSTAT_TYPES])
    low, high = np.array([ROLLS[k][level > 85] for k in SUBSTAT_TYPES]).T
    useful = np.array([[k in stats for k in SUBSTAT_TYPES] for stats in ROLES.values()])
    runs = np.arange(RUNS)
    kinds, values, rolls = (np.zeros((RUNS, 4), int) for _ in range(3))
    for n, (kind, value, count) in enumerate(substats):
        kinds[:, n], values[:, n], rolls[:, n] = index[kind], round(value), count
    count = len(substats)
    hits, stops = np.zeros((len(ROLES), RUNS), int), {}
    for step in range(step + 1, 6):
        if count < 4 and step > count:  # just enough steps left for the missing substats
            free = np.ones((RUNS, len(SUBSTAT_TYPES)), bool)
            free[:, [index[k] for k in (main_type, *NEVER_ON.get(gear, ())) if k in index]] = False
            for n in range(count):
                free[runs, kinds[:, n]] = False
            kinds[:, count] = np.argmax(rng.random(free.shape) * free, 1)
            at = count
            count += 1
        else:
            at = rng.integers(count, size=RUNS)
        kind = kinds[runs, at]
        roll = low[kind] + rng.random(RUNS) * (high - low)[kind]
        values[runs, at] += rolled(roll, percent[kind], QUALITY[rank])
        rolls[runs, at] += 1
        hits = hits + useful[:, kind]
        if step < 5:
            stops[step * 3] = hits
    if reforge:
        values += np.array([REFORGE_GAIN[k] for k in SUBSTAT_TYPES])[kinds, np.minimum(rolls, 6)]
    points = np.array([WEIGHT[k] for k in SUBSTAT_TYPES])[kinds] * values
    # shortcut: a main stat at +15 is up to a point off for the few level 72 to 84 pieces
    main = MAIN_POINTS * (1 if reforge else 515 / 525 if level > 85 else 500 / 525)

    out = {}
    for n, (role, stats) in enumerate(ROLES.items()):
        fits = main_type in stats or gear in ("Weapon", "Helmet", "Armor")  # those three can't have another main stat
        final = np.floor((points * useful[n][kinds]).sum(1) + main * fits + 1e-6)
        good = final >= goal
        out[role] = {"expected": round(float(final.mean())), "chance": float(good.mean()),
                     "hits": {enhance: _needed(had[n], good) for enhance, had in stops.items()}}
    return out


def _needed(hits, good) -> int | None:
    """The fewest hits with which reaching the goal is still worth a try. 0 = going on is always right."""
    for h in range(int(hits.min()), 6):
        now = hits == h
        if now.sum() >= 20 and good[now].mean() >= WORTH:  # fewer runs say nothing
            return h if h > hits.min() else 0
    return None
