"""The gear optimizer: finds the best builds for one hero in the gear of a Fribbels save.

Own code, written from the game's formulas (Fribbels' repository has no license). Needs numpy, like the
screen reader. Nothing in the app uses it yet: the Optimize page comes next.

How the search works (`search`): weapon + helmet + armor are added up into left halves, necklace + ring +
boots into right halves, both grouped by which sets they hold, so every pair of groups has fixed set
bonuses. Each group becomes a tree whose nodes know the most each stat can reach inside, and pairs of nodes
that can't meet the limits or beat the builds already found are dropped together. The result is exact:
the same best scores as trying every combination.
"""

from __future__ import annotations

import itertools
import math
import time
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from e7ge.overview import reforgeable
from e7ge.save import Item, Save
from e7ge.stats import GEAR_SLOTS, SET_NAMES

STATS = ("atk", "hp", "def", "spd", "cr", "cd", "eff", "res")
ATK, HP, DEF, SPD, CR, CD, EFF, RES = range(8)

# Gear stat -> (hero stat, is it a % of the hero's base stat)
STAT_OF = {
    "Attack": (ATK, False), "AttackPercent": (ATK, True), "Health": (HP, False), "HealthPercent": (HP, True),
    "Defense": (DEF, False), "DefensePercent": (DEF, True), "Speed": (SPD, False),
    "CriticalHitChancePercent": (CR, False), "CriticalHitDamagePercent": (CD, False),
    "EffectivenessPercent": (EFF, False), "EffectResistancePercent": (RES, False),
}

# What one full set adds: (hero stat, amount, is it a share of the hero's base stat). Other sets change no stat.
SET_BONUS = {
    "HealthSet": (HP, .20, True), "DefenseSet": (DEF, .20, True), "AttackSet": (ATK, .45, True),
    "SpeedSet": (SPD, .25, True), "RevengeSet": (SPD, .12, True), "ReversalSet": (SPD, .15, True),
    "WeakeningSet": (SPD, .15, True), "WarfareSet": (HP, .20, True), "TorrentSet": (HP, -.10, True),
    "CriticalSet": (CR, 12, False), "DestructionSet": (CD, 60, False), "HitSet": (EFF, 20, False),
    "ResistSet": (RES, 20, False),
}
FOUR_PIECE = {"AttackSet", "SpeedSet", "DestructionSet", "LifestealSet", "CounterSet", "RageSet", "RevengeSet",
              "InjurySet", "ProtectionSet", "ReversalSet", "RiposteSet", "WarfareSet", "WeakeningSet"}
DAMAGE_SETS = {"RageSet", "PenetrationSet", "TorrentSet"}
PENETRATION = (1500 / 300 + 1) / (.85 * 1500 / 300 + 1)  # 15% less defense, on a target with 1500

# Reforging level 85 gear to 90: the new main stat, and what each substat gains by its number of rolls.
REFORGED_MAIN = {
    "Attack": 525, "Health": 2835, "Defense": 310, "Speed": 45, "CriticalHitChancePercent": 60,
    "CriticalHitDamagePercent": 70, "AttackPercent": 65, "HealthPercent": 65, "DefensePercent": 65,
    "EffectivenessPercent": 65, "EffectResistancePercent": 65,
}
_PERCENT_GAIN = (0, 1, 3, 4, 5, 7, 8)
REFORGE_GAIN = {
    "Attack": (0, 11, 22, 33, 44, 55, 66), "Health": (0, 56, 112, 168, 224, 280, 336),
    "Defense": (0, 9, 18, 27, 36, 45, 54), "Speed": (0, 0, 1, 2, 3, 4, 4),
    "CriticalHitChancePercent": (0, 1, 2, 3, 4, 5, 6), "CriticalHitDamagePercent": (0, 1, 2, 3, 4, 6, 7),
    "AttackPercent": _PERCENT_GAIN, "HealthPercent": _PERCENT_GAIN, "DefensePercent": _PERCENT_GAIN,
    "EffectivenessPercent": _PERCENT_GAIN, "EffectResistancePercent": _PERCENT_GAIN,
}

RATINGS = ("ehp", "hpps", "ehpps", "dmg", "dmgps", "mcdmg", "mcdmgps", "dmgh", "dmgd")

# Ratings that are a product of (a + b * stat) terms; True = the damage sets multiply it too.
_HP, _ATK, _DEF, _CD, _SPD = (HP, 0, 1), (ATK, 0, 1), (DEF, 1, 1 / 300), (CD, 0, 1 / 100), (SPD, 0, 1 / 1000)
_PRODUCT = {
    "ehp": ((_HP, _DEF), False), "hpps": ((_HP, _SPD), False), "ehpps": ((_HP, _DEF, _SPD), False),
    "mcdmg": ((_ATK, _CD), True), "mcdmgps": ((_ATK, _CD, _SPD), True),
    "dmgh": (((HP, 0, 1 / 10), _CD), True), "dmgd": (((DEF, 0, 1), _CD), True),
}

FRIBBELS_LIMITS = {
    **{s: (f"input{s.capitalize()}MinLimit", f"input{s.capitalize()}MaxLimit") for s in STATS},
    **{r: (f"inputMin{n}Limit", f"inputMax{n}Limit") for r, n in (
        ("ehp", "Ehp"), ("hpps", "Hpps"), ("ehpps", "Ehpps"), ("dmg", "Dmg"), ("dmgps", "Dmgps"),
        ("mcdmg", "Mcdmg"), ("mcdmgps", "Mcdmgps"), ("dmgh", "DmgH"), ("dmgd", "DmgD"))},
}
NO_MAX = 2 ** 31 - 1  # what Fribbels saves for an empty maximum


@dataclass
class Request:
    """What to search for. Everything left empty doesn't limit the search."""
    sets: list[list[str]] = field(default_factory=list)  # one of the sets in each list; the same 2-piece twice = 4 pieces
    mains: dict[str, list[str]] = field(default_factory=dict)  # slot -> allowed main stats
    limits: dict[str, tuple] = field(default_factory=dict)  # stat or rating -> (min or None, max or None)
    priority: dict[str, float] = field(default_factory=dict)  # stat -> weight, ranks the gear for `top`
    top: float = 100  # keep this % of each slot's gear, best by `priority`
    exclude_sets: list[str] = field(default_factory=list)
    exclude_heroes: list[str] = field(default_factory=list)  # never take these heroes' gear
    min_enhance: int = 0
    reforge: bool = True  # count level 85 gear as reforged
    locked: bool = False  # may take locked gear
    equipped: bool = True  # may take gear planned for other heroes
    lower_ranked_only: bool = True  # but only from heroes below this one in Fribbels' list
    keep_current: bool = False  # keep the pieces the hero has planned, search the other slots
    sort: str = "spd"  # the stat or rating to maximize

    @classmethod
    def from_fribbels(cls, q: dict, sort: str = "spd") -> "Request":
        """A search saved on a hero in Fribbels (`optimizationRequest`)."""
        limits = {}
        for name, (low, high) in FRIBBELS_LIMITS.items():
            lo, hi = q.get(low) or None, q.get(high)
            hi = None if hi is None or hi >= NO_MAX else hi
            if lo is not None or hi is not None:
                limits[name] = (lo, hi)
        enhance = q.get("enhanceLimit") or [0]
        return cls(
            sets=[list(q[k]) for k in ("inputSetsOne", "inputSetsTwo", "inputSetsThree") if q.get(k)],
            mains={s: list(q[f"input{s}Stat"]) for s in ("Necklace", "Ring", "Boots") if q.get(f"input{s}Stat")},
            limits=limits,
            priority={s: q[k] for s in STATS if q.get(k := f"input{s.capitalize()}Priority")},
            top=100 if q.get("inputFilterPriority") is None else q["inputFilterPriority"],
            exclude_sets=q.get("inputExcludeSet") or [], exclude_heroes=q.get("excludeFilter") or [],
            min_enhance=int(enhance[0] if isinstance(enhance, list) else enhance),
            reforge=bool(q.get("inputPredictReforges")), locked=bool(q.get("inputAllowLockedItems")),
            equipped=bool(q.get("inputAllowEquippedItems")),
            lower_ranked_only=bool(q.get("inputOrderedHeroPriority")),
            keep_current=bool(q.get("inputKeepCurrentItems")), sort=sort)


# --- Stats -----------------------------------------------------------------------------------------------

def item_stats(item: Item, reforge: bool = True) -> dict:
    """Gear stat -> value of the item, main stat included; level 85 gear as it will be once reforged."""
    after = reforge and reforgeable(item)
    main, value = item.main.get("type"), item.main.get("value") or 0
    out = Counter({main: REFORGED_MAIN.get(main, value) if after else value})
    for s in item.substats:
        kind, value = s.get("type"), s.get("value") or 0
        if after and kind in REFORGE_GAIN:
            value += REFORGE_GAIN[kind][min(max(int(s.get("rolls") or 1), 1), 6)]
        out[kind] += value
    return dict(out)


class Unit:
    """One hero's stats without gear: `status` is the hero's `calculatedStatus` in the hero data, `raw` the
    hero in the save (its artifact, imprint and other bonuses; artifact and exclusive equipment = "aei")."""

    def __init__(self, status: dict, raw: dict):
        b = status["lv50FiveStarFullyAwakened" if raw.get("stars") == 5 else "lv60SixStarFullyAwakened"]
        self.base = np.array([b["atk"], b["hp"], b["def"], b["spd"], *(round(b[k] * 100) for k in ("chc", "chd", "eff", "efr"))],
                             float)
        bonus = np.zeros(8)
        self.mult = np.ones(8)  # on the total, gear included
        for i, n in enumerate(("Atk", "Hp", "Def")):
            for source in ("bonus", "aei"):
                bonus[i] += self.base[i] * _num(raw, f"{source}{n}Percent") / 100 + _num(raw, source + n)
            self.mult[i] += (_num(b, f"bonusMax{n}Percent") + _num(raw, f"final{n}Multiplier")) / 100
        for i, n in ((SPD, "Speed"), (CR, "Cr"), (CD, "Cd"), (EFF, "Eff"), (RES, "Res")):
            bonus[i] += _num(raw, f"bonus{n}") + _num(raw, f"aei{n}")
        self.start = (self.base + bonus) * self.mult

    def gear(self, item: Item, reforge: bool = True) -> np.ndarray:
        """What the item adds to the hero's stats."""
        out = np.zeros(8)
        for kind, value in item_stats(item, reforge).items():
            if kind in STAT_OF:
                i, percent = STAT_OF[kind]
                out[i] += value / 100 * self.base[i] if percent else value
        return out * self.mult

    def set_bonus(self, name: str) -> np.ndarray:
        """What one full set adds."""
        out = np.zeros(8)
        if name in SET_BONUS:
            i, amount, share = SET_BONUS[name]
            out[i] = amount * self.base[i] * self.mult[i] if share else amount
        return out


def _num(d: dict, key: str) -> float:
    return float(d.get(key) or 0)


def pieces(set_name: str) -> int:
    return 4 if set_name in FOUR_PIECE else 2


def damage_factor(sets) -> float:
    """What the damage sets do to the damage ratings (`sets`: set name -> pieces)."""
    pen = PENETRATION if sets.get("PenetrationSet", 0) > 1 else 1
    return pen * (1 + (.3 if sets.get("RageSet", 0) > 3 else 0) + sets.get("TorrentSet", 0) // 2 * .1)


def measure(name: str, stat, factor):
    """A stat or rating the way Fribbels shows it, in whole numbers. `stat(i)` gives the unrounded hero stat
    (number or array). Every one of them only grows with the stats, which the search relies on."""
    def whole(x):
        return np.floor(x + 1e-3)

    if name in STATS:
        return whole(stat(STATS.index(name)))
    if name in ("ehp", "hpps", "ehpps"):
        value = stat(HP) if name == "hpps" else whole(stat(HP) * (stat(DEF) / 300 + 1))
    else:
        crit = np.minimum(whole(stat(CD)), 350) / 100
        if name.startswith("mcdmg"):
            value = stat(ATK) * crit * factor
        elif name == "dmgh":
            value = stat(HP) / 10 * crit * factor
        elif name == "dmgd":
            value = stat(DEF) * crit * factor
        else:
            value = stat(ATK) * (1 + np.minimum(stat(CR), 100) / 100 * (crit - 1)) * factor
    if name.endswith("ps"):
        return whole((value if name == "hpps" else whole(value)) * whole(stat(SPD)) / 1000)
    return whole(value)


def build_stats(unit: Unit, items: list[Item], reforge: bool = True) -> dict:
    """The hero's stats and ratings with these items on."""
    sets = Counter(i.set for i in items)
    total = unit.start + sum(unit.gear(i, reforge) for i in items)
    total = total + sum(n // pieces(s) * unit.set_bonus(s) for s, n in sets.items() if s)
    return {n: int(measure(n, total.__getitem__, damage_factor(sets))) for n in STATS + RATINGS}


# --- Filters ---------------------------------------------------------------------------------------------

def set_patterns(req: Request) -> list[Counter]:
    """Every way to fill the asked sets: set name -> pieces needed."""
    out = []
    for choice in itertools.product(*(g for g in req.sets if g)):
        need = Counter()
        for s in choice:
            need[s] += pieces(s)
        if need.total() <= 6 and need not in out:
            out.append(need)
    if not out:
        raise ValueError("These sets need more than 6 pieces.")
    return out


def candidates(save: Save, hero_id: str, unit: Unit, req: Request) -> dict[str, list[Item]]:
    """The gear the search may use, per slot."""
    order = [h.id for h in save.heroes]
    above = set(order[:order.index(hero_id)]) if req.lower_ranked_only else set()
    blocked = above | set(req.exclude_heroes) - {hero_id}
    patterns = set_patterns(req)
    only = {s for p in patterns for s in p} if all(p.total() == 6 for p in patterns) else None
    fixed = {i.gear for i in save.items if i.equipped_by_id == hero_id} if req.keep_current else set()
    out = {}
    for slot in GEAR_SLOTS:
        gear = [i for i in save.items if i.gear == slot]
        mains = req.mains.get(slot)
        ok = [i for i in gear if i.enhance >= req.min_enhance and i.set not in req.exclude_sets
              and (only is None or i.set in only) and (not mains or i.main.get("type") in mains)
              and (i.equipped_by_id == hero_id
                   or (slot not in fixed and i.equipped_by_id not in blocked and (req.locked or not i.locked)
                       and (req.equipped or not i.equipped_by_id)))]
        if req.top < 100:
            ok.sort(key=lambda i: -priority_score(unit, i, req))
            ok = ok[:math.ceil(req.top / 100 * len(gear))]
        out[slot] = ok
    return out


# One good roll of each stat (% of base for attack, health and defense): makes the stats comparable.
_ROLL = np.array([8, 8, 8, 4, 5, 7, 8, 8], float)


def priority_score(unit: Unit, item: Item, req: Request) -> float:
    rolls = unit.gear(item, req.reforge) / unit.mult / _ROLL
    rolls[:3] *= 100 / unit.base[:3]
    return float(sum(rolls[STATS.index(s)] * w for s, w in req.priority.items()))


# --- Search ----------------------------------------------------------------------------------------------

LEAF = 32  # halves per tree leaf
CHUNK = 8192  # node pairs looked at in one go
SEEDS = (6, 20)  # quick searches on the best few items per slot and set come first, to know what to beat
_NONE = -1e9  # fills up a half-empty leaf: never good enough


@dataclass
class Result:
    builds: list[dict]  # best first: {"items": [Item per slot], "stats": {stat or rating: value}}
    complete: bool  # False = stopped by the time limit, there may be better builds
    candidates: dict[str, int]  # slot -> items searched


def search(save: Save, hero_id: str, status: dict, req: Request, keep: int = 100,
           seconds: float | None = None) -> Result:
    """The `keep` best builds by `req.sort` for one hero. `status`: see `Unit`."""
    hero = next(h for h in save.heroes if h.id == hero_id)
    unit = Unit(status, hero.raw)
    pool = candidates(save, hero_id, unit, req)
    best, complete = _Search(unit, pool, req, keep).run(None if seconds is None else time.monotonic() + seconds)
    builds = [[pool[s][k] for s, k in zip(GEAR_SLOTS, row)] for row in best]
    return Result([{"items": b, "stats": build_stats(unit, b, req.reforge)} for b in builds], complete,
                  {s: len(p) for s, p in pool.items()})


class _Search:
    def __init__(self, unit: Unit, pool: dict, req: Request, keep: int):
        self.unit, self.req, self.keep = unit, req, keep
        self.sizes = [len(pool[s]) for s in GEAR_SLOTS]
        self.gear = [np.array([unit.gear(i, req.reforge) for i in pool[s]]).reshape(-1, 8) for s in GEAR_SLOTS]
        # Only sets that are asked for, or that the free slots can complete, matter; the rest is class 0.
        self.patterns = set_patterns(req)
        free = 6 - min(p.total() for p in self.patterns)
        asked = {s for p in self.patterns for s in p}
        self.sets = [s for s in SET_NAMES
                     if s in asked or (pieces(s) <= free and (s in SET_BONUS or s in DAMAGE_SETS))]
        number = {s: n for n, s in enumerate(self.sets, 1)}
        self.kinds = [np.array([number.get(i.set, 0) for i in pool[s]], int) for s in GEAR_SLOTS]
        self.start = unit.start
        self.lows = [(n, lo) for n, (lo, _) in req.limits.items() if lo is not None]
        self.highs = [(n, hi) for n, (_, hi) in req.limits.items() if hi is not None]
        self.best = np.zeros((0, 6), int)
        self.scores = np.zeros(0)

    # What a build must beat: whole numbers, so more than the worst one kept.
    @property
    def bar(self) -> float:
        return self.scores[-1] if len(self.scores) >= self.keep else -1

    def run(self, deadline: float | None):
        self.deadline = deadline
        if min(self.sizes):
            self.pairs()
            if not len(self.left):  # the gear can't make the asked sets
                return self.best, True
            centre = self.start + sum(g.mean(0) for g in self.gear)
            passes = [None, *reversed(SEEDS)]
            while passes:
                self.columns(centre)
                if not self.search_pass(passes[-1]):
                    return self.best, False
                if not self.restart():
                    passes.pop()
                if len(self.best):
                    centre = self.start + sum(g[i] for g, i in zip(self.gear, self.best[0]))
        return self.best, True

    def restart(self) -> bool:
        """The first builds to beat came in: the same pass again is much faster with a goal to aim for."""
        return self.goal is None and self.bar > 0 and self.tangent(self.req.sort, 1, self.centre) is not None

    def late(self) -> bool:
        return self.deadline is not None and time.monotonic() > self.deadline

    # -- sets --

    def pairs(self):
        """Groups of halves by the sets they hold, and which left and right groups go together."""
        n = len(self.sets) + 1
        self.groups, counts = [], []
        for side in (0, 3):
            groups = {}
            for combo in itertools.product(*(np.unique(self.kinds[side + k]).tolist() for k in range(3))):
                groups.setdefault(tuple(sorted(combo)), []).append(combo)
            self.groups.append(list(groups.values()))
            counts.append(np.array([np.bincount(g, minlength=n) for g in groups]))
        both = counts[0][:, None] + counts[1][None]
        ok = np.zeros(both.shape[:2], bool)
        for p in self.patterns:
            ok |= np.logical_and.reduce([both[..., self.sets.index(s) + 1] >= k for s, k in p.items()]
                                        or [np.ones_like(ok)])
        self.left, self.right = np.nonzero(ok)
        held = both[ok][:, 1:]
        full = held // np.array([pieces(s) for s in self.sets], int).reshape(1, -1)
        self.bonus = full @ np.array([self.unit.set_bonus(s) for s in self.sets]).reshape(-1, 8)
        # Few different set mixes exist, so work the damage factor out once for each.
        mixes, which = np.unique(full, axis=0, return_inverse=True)
        self.factor = np.array([damage_factor({s: k * pieces(s) for s, k in zip(self.sets, m)})
                                for m in mixes.tolist()])[which.reshape(-1)]

    # -- bounds --

    def tangent(self, name: str, value: float, centre: np.ndarray):
        """(row, need): every build with `name` >= value has row @ (stats, log of the damage factor) >= need.
        A product (effective HP, damage) never lies above its tangent in logarithms, drawn at `centre`."""
        row = np.zeros(9)
        if name in STATS:
            row[STATS.index(name)] = 1
            return row, value - .002
        if name not in _PRODUCT:
            return None
        need = math.log(max(value - .002, 1e-9))
        for i, a, b in _PRODUCT[name][0]:
            at = max(a + b * centre[i], 1e-9)
            row[i] += b / at
            need -= math.log(at) - b * centre[i] / at
        row[8] = _PRODUCT[name][1]
        return row, need

    def columns(self, centre: np.ndarray):
        """The sums the search follows, each a row of `W` over (stats, log of the damage factor), and what a
        build has to reach in them (`need`): the 8 stats, then the limits as weighted sums, and last one sum
        that weighs the goal against all limits at once (the strongest: it sees that no gear has it all)."""
        rows, need = list(np.eye(9)[:8]), [-np.inf] * 8
        for n, lo in self.lows:
            if n in STATS:
                need[STATS.index(n)] = lo - .002
            elif t := self.tangent(n, lo, centre):
                rows.append(t[0]), need.append(t[1])
        for n, hi in self.highs:
            if n in STATS:
                rows.append(-np.eye(9)[STATS.index(n)]), need.append(-(hi + 1.0))
        rows, need = np.array(rows), np.array(need)
        limits = need > -np.inf
        A, b = rows[limits], need[limits]
        gear = [np.pad(g, ((0, 0), (0, 1))) for g in self.gear]
        bonus = np.unique(np.column_stack([self.bonus + self.start, np.log(self.factor)]), axis=0)
        spread = np.sqrt(sum((g @ A.T).var(0) for g in gear)) + 1e-9
        goal = self.tangent(self.req.sort, self.bar + 1, centre) if self.bar > 0 else None
        self.goal = goal and goal[0]
        weights = 1 / spread
        if goal:
            weights = self.multipliers(gear, bonus, goal, A / spread[:, None], b / spread) / spread
        self.centre, self.weights_need = centre, float(weights @ b)
        last = weights @ A + (goal[0] if goal else 0)
        self.W = np.vstack([rows, last])
        self.need = np.append(need, self.weights_need + (goal[1] if goal else 0))
        self.items = [g @ self.W.T for g in gear]
        self.extra = np.column_stack([self.bonus + self.start, np.log(self.factor)]) @ self.W.T
        size = sum(abs(p).max(0) for p in self.items) + abs(self.extra).max(0)
        self.slack = 2e-6 * size  # the trees add up in float32

    @staticmethod
    def multipliers(gear, bonus, goal, A, b) -> np.ndarray:
        """Weights for the limits that make goal + weights @ limits the tightest bound (subgradient steps)."""
        w, best = np.zeros(len(b)), (np.inf, np.zeros(len(b)))
        for _ in range(150):
            row = goal[0] + w @ A
            top = sum(g[np.argmax(g @ row)] for g in gear) + bonus[np.argmax(bonus @ row)]
            slope = A @ top - b
            over = row @ top - w @ b - goal[1]
            if over < best[0]:
                best = (over, w)
            norm = slope @ slope
            if over <= 0 or norm < 1e-12:
                break
            w = np.maximum(w - over / norm * slope, 0)
        return best[1]

    def update_need(self):
        """A better bar: the last sum has to reach more."""
        if self.goal is not None:
            self.need[-1] = self.weights_need + self.tangent(self.req.sort, self.bar + 1, self.centre)[1]

    def good(self, most: np.ndarray, factor) -> np.ndarray:
        """Can something that reaches at most `most` in each column still be a wanted build?"""
        ok = (most >= self.need - self.slack).all(-1)
        stat = lambda i: most[..., i] + self.slack[i]  # noqa: E731
        for n, lo in self.lows:
            if n not in STATS:
                ok &= measure(n, stat, factor) >= lo
        return ok & (measure(self.req.sort, stat, factor) > self.bar)

    # -- one pass --

    def search_pass(self, m: int | None) -> bool:
        """Search the best `m` items per slot and set (None = all). False = out of time."""
        use = []
        for p, kinds in zip(self.items, self.kinds):
            order = np.argsort(-p[:, -1], kind="stable")
            if m is not None:
                order = np.concatenate([order[kinds[order] == k][:m] for k in np.unique(kinds)])
            use.append(order)
        for _ in range(2):  # drop items that can't be in a wanted build, whatever else is worn
            tops = [p[u].max(0) for p, u in zip(self.items, use)]
            rest = sum(tops) + self.extra.max(0)
            use = [u[self.good(p[u] + rest - t, self.factor.max())] for p, u, t in zip(self.items, use, tops)]
            if not min(map(len, use)):
                return True
        by_kind = [{k: u[kinds[u] == k] for k in np.unique(kinds[u]).tolist()} for u, kinds in zip(use, self.kinds)]
        tops = [np.array([max_rows([sum(self.items[side + n][by_kind[side + n][k]].max(0) for n, k in enumerate(c))
                                    for c in combos if all(k in by_kind[side + n] for n, k in enumerate(c))],
                                   self.W.shape[0]) for combos in groups])
                for side, groups in zip((0, 3), self.groups)]
        alive = np.nonzero(self.good(tops[0][self.left] + tops[1][self.right] + self.extra, self.factor))[0]
        if not len(alive):
            return True
        trees = []
        for side, mine, other, top in ((0, self.left, self.right, tops[1]), (3, self.right, self.left, tops[0])):
            tree = _Forest(self.W.shape[0])
            for g in np.unique(mine[alive]).tolist():
                at = alive[mine[alive] == g]
                cap, factor = (top[other[at]] + self.extra[at]).max(0), self.factor[at].max()
                found = self.halves(side, g, by_kind, cap, factor)
                if found is None:
                    return False
                tree.add(g, *found, self.need > -np.inf)
            if not tree.parts:
                return True
            tree.close(len(self.groups[side // 3]))
            trees.append(tree)
        return self.descend(alive, *trees)

    def halves(self, side, group, by_kind, cap, factor):
        """All (columns, item numbers) of one group that can still be part of a wanted build."""
        sums, ids = [np.zeros((0, len(self.need)), np.float32)], [np.zeros((0, 3), np.int32)]
        for combo in self.groups[side // 3][group]:
            a, b, c = (by_kind[side + n].get(k, ()) for n, k in enumerate(combo))
            if not (len(a) and len(b) and len(c)):
                continue
            pa, pb, pc = (self.items[side + n][u] for n, u in enumerate((a, b, c)))
            ab = pa[:, None] + pb[None]
            x, y = np.nonzero(self.good(ab + pc.max(0) + cap, factor))
            step = max(1, 400_000 // len(c))
            for s in range(0, len(x), step):
                if self.late():
                    return None
                part = ab[x[s:s + step], y[s:s + step], None] + pc
                q, z = np.nonzero(self.good(part + cap, factor))
                sums.append(part[q, z].astype(np.float32))
                ids.append(np.column_stack([a[x[s + q]], b[y[s + q]], c[z]]).astype(np.int32))
        return np.concatenate(sums), np.concatenate(ids)

    def descend(self, alive, L: _Forest, R: _Forest) -> bool:
        """Walk down pairs of nodes, the most promising first, and try every build in pairs of leaves."""
        i, j = L.root[self.left[alive]], R.root[self.right[alive]]
        stack = [self.promising(alive[(i >= 0) & (j >= 0)], i[(i >= 0) & (j >= 0)], j[(i >= 0) & (j >= 0)], L, R)]
        while stack:
            if self.late():
                return False
            p, i, j = stack.pop()
            if len(p) > CHUNK:
                stack.append((p[:-CHUNK], i[:-CHUNK], j[:-CHUNK]))
                p, i, j = p[-CHUNK:], i[-CHUNK:], j[-CHUNK:]
            p, i, j = self.promising(p, i, j, L, R)  # again: the bar may be higher by now
            deep_i, deep_j = L.child[i] >= 0, R.child[j] >= 0
            leaf = ~deep_i & ~deep_j
            self.leaves(p[leaf][::-1], i[leaf][::-1], j[leaf][::-1], L, R)
            if self.restart():
                return True
            new = []
            for di, dj in itertools.product((0, 1), (0, 1)):
                ok = ~leaf & (deep_i | (di == 0)) & (deep_j | (dj == 0))
                new.append((p[ok], np.where(deep_i[ok], L.child[i[ok]] + di, i[ok]),
                            np.where(deep_j[ok], R.child[j[ok]] + dj, j[ok])))
            new = self.promising(*map(np.concatenate, zip(*new)), L, R)
            if len(new[0]):
                stack.append(new)
        return True

    def promising(self, p, i, j, L, R):
        """The pairs that can still hold a wanted build, the most promising last."""
        most = L.top[i] + R.top[j] + self.extra[p]
        ok = np.nonzero(self.good(most, self.factor[p]))[0]
        ok = ok[np.argsort(most[ok, -1], kind="stable")]
        return p[ok], i[ok], j[ok]

    def leaves(self, p, i, j, L, R):
        for s in range(0, len(p), 512):
            q, li, lj = p[s:s + 512], L.leaf[i[s:s + 512]], R.leaf[j[s:s + 512]]
            last = L.sums[li][:, :, None, -1] + R.sums[lj][:, None, :, -1]
            n, x, y = np.nonzero(last >= (self.need[-1] - self.slack[-1] - self.extra[q, -1])[:, None, None])
            q, x, y = q[n], (li[n], x), (lj[n], y)
            ok = self.good(L.sums[x] + R.sums[y] + self.extra[q], self.factor[q])
            self.offer(q[ok], np.hstack([L.ids[x][ok], R.ids[y][ok]]))
            if self.restart():
                return

    def offer(self, pair, ids):
        """Check these builds exactly and keep the best."""
        total = self.start + self.bonus[pair] + sum(g[k] for g, k in zip(self.gear, ids.T))
        factor, stat = self.factor[pair], total.T.__getitem__
        score = measure(self.req.sort, stat, factor)
        ok = score > self.bar
        for n, lo in self.lows:
            ok &= measure(n, stat, factor) >= lo
        for n, hi in self.highs:
            ok &= measure(n, stat, factor) <= hi
        if not ok.any():
            return
        ids, first = np.unique(np.concatenate([self.best, ids[ok]]), axis=0, return_index=True)
        score = np.concatenate([self.scores, score[ok]])[first]
        order = np.argsort(-score, kind="stable")[:self.keep]
        self.best, self.scores = ids[order], score[order]
        self.update_need()


def max_rows(rows: list, width: int) -> np.ndarray:
    return np.max(rows, axis=0) if rows else np.full(width, _NONE)


class _Forest:
    """One tree of halves per group. A node's `top` is the most its halves reach in each column."""

    def __init__(self, width: int):
        self.width, self.count, self.leaf_count, self.roots, self.parts = width, 0, 0, {}, []

    def add(self, group: int, sums, ids, limited):
        if not len(sums):
            return
        depth = max(0, math.ceil(math.log2(len(sums) / LEAF)))
        size = LEAF << depth
        sums = np.concatenate([sums, np.full((size - len(sums), self.width), _NONE, np.float32)])
        order = np.arange(size)
        spread = np.where(limited, sums[:len(ids)].std(0) / (abs(sums[:len(ids)]).max(0) + 1e-9), 0)
        for level in range(depth):  # halve every node by the column that varies most
            col = int(np.argmax(spread))
            spread[col] /= 2
            order = order.reshape(1 << level, -1)
            order = np.take_along_axis(order, np.argpartition(sums[order, col], order.shape[1] // 2, axis=1), 1)
        order = order.reshape(-1)
        sums, ids = sums[order], np.concatenate([ids, np.zeros((size - len(ids), 3), np.int32)])[order]
        levels = [sums.reshape(-1, LEAF, self.width).max(1)]
        while len(levels[0]) > 1:
            levels.insert(0, levels[0].reshape(-1, 2, self.width).max(1))
        inner = (1 << depth) - 1
        child = np.concatenate([self.count + 2 * np.arange(inner) + 1, np.full(1 << depth, -1)])
        leaf = np.concatenate([np.full(inner, -1), self.leaf_count + np.arange(1 << depth)])
        self.roots[group] = self.count
        self.parts.append((np.concatenate(levels), child, leaf, sums.reshape(-1, LEAF, self.width), ids.reshape(-1, LEAF, 3)))
        self.count += len(child)
        self.leaf_count += 1 << depth

    def close(self, groups: int):
        self.root = np.full(groups, -1)
        for g, at in self.roots.items():
            self.root[g] = at
        self.top, self.child, self.leaf, self.sums, self.ids = map(np.concatenate, zip(*self.parts))
