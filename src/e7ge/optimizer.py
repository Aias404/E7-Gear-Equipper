"""The gear optimizer: finds the best builds for one hero in all your gear.

Own code, written from the game's formulas (Fribbels' repository has no license). Needs numpy, like the
screen reader. The Optimize page uses it (`AppState.optimize` in server.py).

How the search works (`search`): weapon + helmet + armor are added up into left halves, necklace + ring +
boots into right halves, both grouped by which sets they hold, so every pair of groups has fixed set
bonuses. What each piece can still reach is known, so combinations that can't meet the limits or beat the
builds already found are dropped together, without looking at them. `optimizer.c` does that when it is
compiled (packaging/native.py), about 10 times faster than the numpy way below it (`descend`, a tree per
group). Both are exact: the same best scores as trying every combination.
"""

from __future__ import annotations

import ctypes
import itertools
import math
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from e7ge import gearscore
from e7ge.overview import reforgeable
from e7ge.save import Item, Save
from e7ge.stats import GEAR_SLOTS, NEVER_ON, REFORGE_GAIN, REFORGED_MAIN, SET_NAMES, SUBSTAT_TYPES

STATS = ("atk", "hp", "def", "spd", "cr", "cd", "eff", "res")
ATK, HP, DEF, SPD, CR, CD, EFF, RES = range(8)
SUMS = (*STATS, "bs")  # what the search adds up per piece: the stats, and the build score (see `Unit`)
BS, WIDTH = 8, 9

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
DAMAGE_SETS = {"RageSet", "PenetrationSet", "TorrentSet", "FervorSet"}
TARGET_DEFENSE = 1500  # of the target that skill damage and the Penetration set are worked out on

# A Greater Modification Gem swaps one substat of a +15 item for another one. The new value lies in a range that
# depends on how often the old substat was rolled (1 to 5 times here; at 6 a swap only loses). An Epic gem always gives
# the highest. The values are from players' tables (arca.live/b/epic7/22399789, the same in later guides); their table
# for reforged gear is this one plus REFORGE_GAIN.
_PERCENT_GEM = ((4, 8), (7, 11), (10, 14), (13, 17), (15, 18))
GEM = {
    "Attack": ((33, 47), (50, 77), (68, 101), (79, 109), (94, 129)),
    "Health": ((158, 203), (235, 336), (322, 422), (378, 461), (435, 578)),
    "Defense": ((28, 35), (32, 61), (51, 76), (60, 80), (73, 97)),
    "Speed": ((2, 4), (3, 5), (4, 6), (5, 8), (6, 9)),
    "CriticalHitChancePercent": ((2, 4), (3, 6), (5, 8), (7, 10), (9, 11)),
    "CriticalHitDamagePercent": ((4, 7), (6, 9), (8, 12), (11, 15), (13, 16)),
    "AttackPercent": _PERCENT_GEM, "HealthPercent": _PERCENT_GEM, "DefensePercent": _PERCENT_GEM,
    "EffectivenessPercent": _PERCENT_GEM, "EffectResistancePercent": _PERCENT_GEM,
}
GEM_ROLLS = {"low": min, "mid": lambda r: sum(r) // 2, "high": max}  # what to count on from the gem

SKILLS = ("s1", "s2", "s3")
RATINGS = ("ehp", "hpps", "ehpps", "dmg", "dmgps", "mcdmg", "mcdmgps", "dmgh", "dmgd", *SKILLS, "cp")


@dataclass(frozen=True)
class Product:
    """A rating as a product of terms, each (constant, weight per hero stat)."""
    terms: tuple
    crit: float | None = None  # also times 1 + crit chance * (crit damage + this)
    sets: bool = False  # the damage sets multiply it too
    through: float = 1  # share of the target's defense that a skill's own penetration leaves


def _term(constant: float = 0, **weights) -> tuple:
    return constant, np.array([weights.get(s, 0) for s in SUMS], float)


_HP, _ATK, _DEF, _CD, _SPD = _term(hp=1), _term(atk=1), _term(1, **{"def": 1 / 300}), _term(cd=1 / 100), _term(spd=1 / 1000)
_PRODUCT = {
    "ehp": Product((_HP, _DEF)), "hpps": Product((_HP, _SPD)), "ehpps": Product((_HP, _DEF, _SPD)),
    "mcdmg": Product((_ATK, _CD), sets=True), "mcdmgps": Product((_ATK, _CD, _SPD), sets=True),
    "dmg": Product((_ATK,), crit=-1, sets=True), "dmgps": Product((_ATK, _SPD), crit=-1, sets=True),
    "dmgh": Product((_term(hp=1 / 10), _CD), sets=True), "dmgd": Product((_term(**{"def": 1}), _CD), sets=True),
}
# Combat power is the sum of these two (the game adds a share per skill level, artifact and exclusive equipment, the
# same for every build of a hero): https://crest14059.github.io
_CP_RATE = _term(1, eff=1 / 400, res=1 / 400)
_CP = (Product((_term(atk=1.6), _term(.1, spd=.02), _CP_RATE), crit=0), Product((_term(hp=1, **{"def": 9.3}), _CP_RATE)))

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
    priority: dict[str, float] = field(default_factory=dict)  # stat -> weight, ranks the gear for `top` and makes the build score
    top: float = 100  # keep this % of each slot's gear, best by `priority`
    exclude_sets: list[str] = field(default_factory=list)
    exclude_heroes: list[str] = field(default_factory=list)  # never take these heroes' gear
    min_enhance: int = 0
    reforge: bool = True  # count level 85 gear at +15 as reforged
    locked: bool = False  # may take locked gear
    equipped: bool = True  # may take gear planned for other heroes
    lower_ranked_only: bool = True  # but only from heroes with a lower rank
    forced: dict[str, float | None] = field(default_factory=dict)  # gear stat -> least value (None = any): every piece...
    forced_count: int = 1  # ...must have at least this many of them, main stat included
    keep_current: bool = False  # keep the pieces the hero has planned, search the other slots
    sort: str = "spd"  # the stat or rating to maximize
    then: list[str] = field(default_factory=list)  # the same for builds with an equal `sort`, then an equal `then[0]`, ...
    mods: int = 0  # how many pieces may get a substat modification
    gem: str = "mid"  # the roll to count on, see GEM_ROLLS
    mod_rolls: int = 2  # only swap substats rolled at most this often: the more rolls, the more a swap loses
    mod_to: list[str] = field(default_factory=list)  # gear stats to swap to, empty = any
    mod_keep: list[str] = field(default_factory=list)  # gear stats that never make way for another one
    mod_from: list[str] = field(default_factory=list)  # gear stats that may, empty = any not in `mod_keep`

    @classmethod
    def from_fribbels(cls, q: dict, sort: str = "spd") -> "Request":
        """A search saved on a hero in Fribbels (`optimizationRequest`). Not read: his filters on gear score,
        modifications, forced substats, CP, skill damage (S1 to S3), upgrades, conversions, score, BS and priority."""
        q = {k: v for k, v in q.items() if not isinstance(v, str)}  # no filter is text: a save from elsewhere can hold anything
        limits = {}
        for name, (low, high) in FRIBBELS_LIMITS.items():
            lo, hi = q.get(low) or None, q.get(high) or None  # 0 = left empty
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

    @classmethod
    def last_in_fribbels(cls, raw: dict) -> "Request | None":
        """The last search of a hero in the save, for its highest priority. None = it was never searched there."""
        if not raw.get("optimizationRequest"):
            return None
        req = cls.from_fribbels(raw["optimizationRequest"])
        if req.priority and max(req.priority.values()) > 0:
            req.sort = max(req.priority, key=req.priority.get)
        return req

    @classmethod
    def from_page(cls, d: dict) -> "Request":
        """The Optimize page's form: a Request as JSON (`dataclasses.asdict`). ValueError when it makes no sense."""
        def number(v):
            if v is None or isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                return v
            raise ValueError("Limits and priorities must be numbers.")

        def known(names, allowed, what):
            for n in names:
                if n not in allowed:
                    raise ValueError(f"The optimizer doesn't know the {what} {n!r}.")
            return list(names)

        try:
            req = cls(
                sets=[known(g, SET_NAMES, "set") for g in d["sets"] if g],
                mains={known([s], GEAR_SLOTS, "slot")[0]: known(m, STAT_OF, "main stat") for s, m in d["mains"].items() if m},
                limits={known([n], SUMS + RATINGS, "stat")[0]: (number(lo), number(hi))
                        for n, (lo, hi) in d["limits"].items() if (lo, hi) != (None, None)},
                priority={known([s], STATS, "stat")[0]: number(w) for s, w in d["priority"].items() if w},
                top=number(d["top"]), exclude_sets=known(d["exclude_sets"], SET_NAMES, "set"),
                exclude_heroes=[str(h) for h in d["exclude_heroes"]], min_enhance=number(d["min_enhance"]) or 0,
                forced={known([s], STAT_OF, "substat")[0]: number(v) for s, v in (d.get("forced") or {}).items()},
                forced_count=number(d.get("forced_count")) or 1,  # not in searches the page stored before
                **{k: bool(d[k]) for k in ("reforge", "locked", "equipped", "lower_ranked_only", "keep_current")},
                sort=known([d["sort"]], SUMS + RATINGS, "stat")[0],
                # Not in forms the page stored before there were these.
                then=known(d.get("then") or [], SUMS + RATINGS, "stat"),
                mods=number(d.get("mods")) or 0, gem=known([d.get("gem", "mid")], GEM_ROLLS, "gem roll")[0],
                mod_rolls=number(d.get("mod_rolls", 2)), mod_to=known(d.get("mod_to", []), GEM, "substat"),
                mod_keep=known(d.get("mod_keep", []), GEM, "substat"), mod_from=known(d.get("mod_from", []), GEM, "substat"))
        except (KeyError, TypeError, AttributeError, OverflowError) as e:
            raise ValueError("The search form didn't arrive whole. Reload the page.") from e
        if req.top is None or not 0 < req.top <= 100:
            raise ValueError("Top % must be between 1 and 100.")
        if req.mods not in range(7) or req.mod_rolls not in range(1, 6):
            raise ValueError("Modifications: 0 to 6 pieces, and substats with 1 to 5 rolls.")
        return req


# --- Stats -----------------------------------------------------------------------------------------------

def _reforged(item: Item, reforge: bool) -> bool:
    """Below +15 the game can't reforge it, and its next rolls aren't known."""
    return reforge and reforgeable(item) and item.enhance >= 15


def item_stats(item: Item, reforge: bool = True) -> dict:
    """Gear stat -> value of the item, main stat included; level 85 gear at +15 as it will be once reforged."""
    after = _reforged(item, reforge)
    main, value = item.main.get("type"), item.main.get("value") or 0
    out = Counter({main: REFORGED_MAIN.get(main, value) if after else value})
    for s in item.substats:
        kind, value = s.get("type"), s.get("value") or 0
        if after and kind in REFORGE_GAIN:
            value += REFORGE_GAIN[kind][_rolls(s)]
        out[kind] += value
    return dict(out)


def stat_points(item: Item, reforge: bool = True) -> np.ndarray:
    """What each hero stat gets of the item's Equipment Score (gearscore.py)."""
    out = np.zeros(len(STATS))
    for kind, points in gearscore.points(item, _reforged(item, reforge)).items():
        if kind in STAT_OF:
            out[STAT_OF[kind][0]] += points
    return out


@dataclass(frozen=True)
class Skill:
    """One skill's damage on a target with `TARGET_DEFENSE`, fully enhanced, without buffs, element or soulburn."""
    weights: np.ndarray  # damage per point of each hero stat
    speed: float  # times 1 + speed * this
    crits: bool  # one that can crit is taken to crit always
    more_crit: float  # crit damage of its own
    through: float  # share of the target's defense its penetration leaves

    @classmethod
    def read(cls, d: dict) -> "Skill":
        """A skill in the hero data. Formula: https://epic7x.com/skill-multipliers/"""
        # shortcut: a follow-up hit (`extraSelf...`, 2 heroes) isn't counted, add it once somebody needs those heroes
        through = 1 - _num(d, "penetration")
        weights = np.array([_num(d, k) if k else 0 for k in ("rate", "selfHpScaling", "selfDefScaling", *[None] * (WIDTH - 3))])
        weights *= _num(d, "pow") * 1.871 / (TARGET_DEFENSE * through / 300 + 1)
        return cls(weights, _num(d, "selfSpdScaling"), "crit" in (d.get("hitTypes") or []), _num(d, "cdmgIncrease"), through)

    @property
    def product(self) -> Product:
        terms = [(0, self.weights), _term(1, spd=self.speed)]
        if self.crits:
            terms.append(_term(self.more_crit, cd=1 / 100))
        return Product(tuple(terms), sets=True, through=self.through)


def _rolls(substat: dict) -> int:
    return min(max(int(substat.get("rolls") or 1), 1), 6)


# --- Substat modifications ---------------------------------------------------------------------------------

def gem_value(item: Item, kind: str, rolls: int, pick):
    """What a Greater gem gives for a substat rolled so often, on the item as it is now. `pick`: min, max, …"""
    return pick(GEM[kind][rolls - 1]) + (REFORGE_GAIN[kind][rolls] if item.level == 90 else 0)


def swaps(item: Item, req: Request) -> list[tuple]:
    """Every modification the item can get: (which substat, the new stat, its value on the item as it is now). The new
    stat can be the old one, for a higher value: then the substat doesn't go, so `mod_keep` and `mod_from` don't stop
    it. None that leaves too few forced substats."""
    if item.enhance < 15:
        return []
    have = {item.main.get("type"), *(s.get("type") for s in item.substats)}
    new = [k for k in req.mod_to or SUBSTAT_TYPES if k not in have and k not in NEVER_ON.get(item.gear, ())]
    changed = [s for s in item.substats if s.get("modified")]  # the game only lets the same substat be changed again
    out = []
    for n, s in enumerate(item.substats):
        old, rolls = s.get("type"), _rolls(s)
        if old not in GEM or rolls > req.mod_rolls or (changed and s not in changed):
            continue
        goes = old not in req.mod_keep and (not req.mod_from or old in req.mod_from)
        for k in [*(new if goes else ()), *([old] if not req.mod_to or old in req.mod_to else ())]:
            value = gem_value(item, k, rolls, GEM_ROLLS[req.gem])
            if k != old or value > (s.get("value") or 0):
                out.append((n, k, value))
    return [w for w in out if has_forced(swapped(item, w), req)] if req.forced else out


def swaps_to_do(build: dict, items: list[Item]) -> dict:
    """The modifications a build saved in Fribbels still counts on: item ID -> one of `swaps`. One already done in game,
    or whose substat has since become another, is out."""
    his = {i: m for i, m in zip(build.get("items") or [], build.get("mods") or []) if isinstance(m, dict)}
    out = {}
    for item in items:
        m = his.get(item.id, {})
        old, new, value = m.get("originalType"), m.get("type"), m.get("value")
        have = [s.get("type") for s in item.substats]
        if old not in have or new not in GEM or not isinstance(value, (int, float)) or (new != old and new in (*have, item.main.get("type"))):
            continue
        n = have.index(old)
        if not item.substats[n].get("modified") and any(s.get("modified") for s in item.substats):
            continue  # another substat was changed since: the game only lets that one be changed again
        if reforgeable(item):  # his value is the one after the reforge
            value -= REFORGE_GAIN[new][_rolls(item.substats[n])]
        if new != old or value > (item.substats[n].get("value") or 0):
            out[item.id] = (n, new, value)
    return out


def swapped(item: Item, swap: tuple) -> Item:
    """The item once it's modified."""
    n, kind, value = swap
    subs = list(item.substats)
    subs[n] = {"type": kind, "value": value, "rolls": _rolls(subs[n]), "modified": True}
    return replace(item, substats=subs)


def worth_modifying(unit: "Unit", items: list[Item], req: Request, least: float = 0, leave=()) -> dict:
    """The modification that helps a build most, for each of its pieces that has one: item ID -> (one of `swaps`, the
    build score it adds). Crit chance over 100% counts for nothing, and none takes the build (further) outside the
    limits. The best one is picked first and the others with that one done, so all of them together make sense too: that's
    why ones that add less than `least` are left out here. `leave`: IDs of items not to change."""
    sets = Counter(i.set for i in items)
    factor = np.array(damage_factor(sets))
    total = unit.start + sum(unit.gear(i, req.reforge) for i in items)
    total = total + sum(n // pieces(s) * unit.set_bonus(s) for s, n in sets.items() if s)
    crit = max(unit.weights[CR], 0) * gearscore.WEIGHT["CriticalHitChancePercent"]

    def score(stats):
        return stats[BS] - crit * max(stats[CR] - 100, 0)

    def fits(then):
        for name, (low, high) in req.limits.items():
            now, new = (measure(name, t.__getitem__, factor, unit.skills) for t in (total, then))
            if low is not None and new < min(low, now) or high is not None and new > max(high, now):
                return False
        return True

    left = [(i.id, swap, unit.gear(swapped(i, swap), req.reforge) - unit.gear(i, req.reforge)) for i in items if i.id not in leave for swap in swaps(i, req)]
    out = {}
    while True:
        ranked = sorted(((score(total + change) - score(total), item, swap, change) for item, swap, change in left), key=lambda c: -c[0])
        best = next((c for c in ranked if c[0] > 1e-6 and c[0] >= least and fits(total + c[3])), None)
        if best is None:
            return out
        gain, item, swap, change = best
        out[item] = swap, gain
        total = total + change
        left = [c for c in left if c[0] != item]


class Unit:
    """One hero's stats without gear: `status` is the hero's `calculatedStatus` in the hero data with its `skills`
    (gamedata.py), `raw` the hero in the save (its artifact, imprint and other bonuses; artifact and exclusive equipment = "aei").

    `priority` (stat -> weight) makes the build score: the Equipment Scores of the gear added up, but of each stat only
    its priority's share of the highest one, taken off when the priority is below 0. All priorities the same = the six
    Equipment Scores added up (the whole points, not each one rounded down first)."""

    def __init__(self, status: dict, raw: dict, priority: dict | None = None):
        b = status["lv50FiveStarFullyAwakened" if raw.get("stars") == 5 else "lv60SixStarFullyAwakened"]
        self.base = np.array([b["atk"], b["hp"], b["def"], b["spd"], *(round(b[k] * 100) for k in ("chc", "chd", "eff", "efr")), 0],
                             float)
        weights = np.array([(priority or {}).get(s, 0) for s in STATS], float)
        self.weights = weights / (abs(weights).max() or 1)
        bonus = np.zeros(WIDTH)
        self.mult = np.ones(WIDTH)  # on the total, gear included
        for i, n in enumerate(("Atk", "Hp", "Def")):
            for source in ("bonus", "aei"):
                bonus[i] += self.base[i] * _num(raw, f"{source}{n}Percent") / 100 + _num(raw, source + n)
            self.mult[i] += (_num(b, f"bonusMax{n}Percent") + _num(raw, f"final{n}Multiplier")) / 100
        for i, n in ((SPD, "Speed"), (CR, "Cr"), (CD, "Cd"), (EFF, "Eff"), (RES, "Res")):
            bonus[i] += _num(raw, f"bonus{n}") + _num(raw, f"aei{n}")
        self.start = (self.base + bonus) * self.mult
        self.skills = {n: Skill.read(d) for n, d in (status.get("skills") or {}).items()}

    def gear(self, item: Item, reforge: bool = True) -> np.ndarray:
        """What the item adds to the hero's stats and the build score."""
        out = np.zeros(WIDTH)
        out[BS] = stat_points(item, reforge) @ self.weights
        for kind, value in item_stats(item, reforge).items():
            if kind in STAT_OF:
                i, percent = STAT_OF[kind]
                out[i] += value / 100 * self.base[i] if percent else value
        return out * self.mult

    def set_bonus(self, name: str) -> np.ndarray:
        """What one full set adds."""
        out = np.zeros(WIDTH)
        if name in SET_BONUS:
            i, amount, share = SET_BONUS[name]
            out[i] = amount * self.base[i] * self.mult[i] if share else amount
        return out


def _num(d: dict, key: str) -> float:
    return float(d.get(key) or 0)


def pieces(set_name: str) -> int:
    return 4 if set_name in FOUR_PIECE else 2


def damage_factor(sets) -> tuple[float, int]:
    """What the damage sets do (`sets`: set name -> pieces): times this much damage, and is Penetration on."""
    # Fervor's 20% (one set only) matches Fribbels alone; that it adds up with Rage and Torrent is a guess.
    return (1 + (.3 if sets.get("RageSet", 0) > 3 else 0) + sets.get("TorrentSet", 0) // 2 * .1
            + (.2 if sets.get("FervorSet", 0) > 1 else 0), int(sets.get("PenetrationSet", 0) > 1))


def penetration(through: float = 1) -> float:
    """What the Penetration set multiplies damage by: 15% less of the defense that a skill leaves."""
    left = TARGET_DEFENSE * through / 300
    return (left + 1) / (.85 * left + 1)


def measure(name: str, stat, factor, skills: dict):
    """A stat or rating the way Fribbels shows it, in whole numbers. `stat(i)` gives the unrounded hero stat
    (number or array), `factor` holds `damage_factor` in its last axis, `skills` is the unit's. Every one of them only
    grows with the stats, which the search relies on."""
    def whole(x):
        return np.floor(x + 1e-3)

    def damage(through=1):
        return factor[..., 0] * (1 + factor[..., 1] * (penetration(through) - 1))

    if name in SUMS:
        return whole(stat(SUMS.index(name)))
    chance, crit = np.minimum(stat(CR), 100) / 100, np.minimum(whole(stat(CD)), 350) / 100
    if name in SKILLS:
        if not (skill := skills.get(name)):
            return stat(ATK) * 0
        value = sum(w * stat(i) for i, w in enumerate(skill.weights) if w) * (1 + skill.speed * stat(SPD))
        return whole(value * (crit + skill.more_crit if skill.crits else 1) * damage(skill.through))
    if name == "cp":
        attack = stat(ATK) * 1.6 * (1 + chance * crit) * (1 + (stat(SPD) - 45) * .02)
        return whole((attack + stat(HP) + stat(DEF) * 9.3) * (1 + (stat(EFF) + stat(RES)) / 400))
    if name in ("ehp", "hpps", "ehpps"):
        value = stat(HP) if name == "hpps" else whole(stat(HP) * (stat(DEF) / 300 + 1))
    elif name.startswith("mcdmg"):
        value = stat(ATK) * crit * damage()
    elif name == "dmgh":
        value = stat(HP) / 10 * crit * damage()
    elif name == "dmgd":
        value = stat(DEF) * crit * damage()
    else:
        value = stat(ATK) * (1 + chance * (crit - 1)) * damage()
    if name.endswith("ps"):
        return whole((value if name == "hpps" else whole(value)) * whole(stat(SPD)) / 1000)
    return whole(value)


def build_stats(unit: Unit, items: list[Item], reforge: bool = True) -> dict:
    """The hero's stats and ratings with these items on."""
    sets = Counter(i.set for i in items)
    total = unit.start + sum(unit.gear(i, reforge) for i in items)
    total = total + sum(n // pieces(s) * unit.set_bonus(s) for s, n in sets.items() if s)
    factor = np.array(damage_factor(sets))
    return {n: int(measure(n, total.__getitem__, factor, unit.skills)) for n in SUMS + RATINGS}


def ratings(stats: dict, sets, skills: dict) -> dict:
    """The ratings of finished stats (Fribbels' or ours). Those are whole numbers, so big ones like EHP can end up a
    little below `build_stats`."""
    factor = np.array(damage_factor(sets))
    return {n: int(measure(n, lambda i: stats[STATS[i]], factor, skills)) for n in RATINGS if n not in SKILLS or n in skills}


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
              and (not req.forced or has_forced(i, req))
              and (i.equipped_by_id == hero_id
                   or (slot not in fixed and i.equipped_by_id not in blocked and (req.locked or not i.locked)
                       and (req.equipped or not i.equipped_by_id)))]
        if req.top < 100:
            ok.sort(key=lambda i: -priority_score(unit, i, req))
            ok = ok[:math.ceil(req.top / 100 * len(gear))]
        out[slot] = ok
    return out


def has_forced(item: Item, req: Request) -> bool:
    """Does the item have enough of the forced substats? Its main stat counts too: no boots have Speed twice."""
    has = item_stats(item, req.reforge)
    return sum(s in has and has[s] >= (least or 0) for s, least in req.forced.items()) >= min(req.forced_count, len(req.forced))


# One good roll of each stat (% of base for attack, health and defense): makes the stats comparable.
_ROLL = np.array([8, 8, 8, 4, 5, 7, 8, 8], float)


def priority_score(unit: Unit, item: Item, req: Request) -> float:
    rolls = (unit.gear(item, req.reforge) / unit.mult)[:BS] / _ROLL
    rolls[:3] *= 100 / unit.base[:3]
    return float(sum(rolls[STATS.index(s)] * w for s, w in req.priority.items()))


# --- Search ----------------------------------------------------------------------------------------------

LEAF = 32  # halves per tree leaf
CHUNK = 8192  # node pairs looked at in one go
SEEDS = (6, 20)  # quick searches on the best few items per slot and set come first, to know what to beat
BANDS = 8  # a search for combat power is split into so many
_ALL = (-1e6, 1e6)  # the band with every build
_NONE = -1e9  # fills up a half-empty leaf: never good enough


@dataclass
class Result:
    builds: list[dict]  # best first: {"items": [Item per slot], "stats": {stat or rating: value}, "mods": {item ID: swap}}
    complete: bool  # False = out of time or stopped, there may be better builds
    candidates: dict[str, int]  # slot -> items searched


def search(save: Save, hero_id: str, status: dict, req: Request, keep: int = 100,
           seconds: float | None = None, stop: threading.Event | None = None) -> Result:
    """The `keep` best builds by `req.sort` (equal ones by `req.then`) for one hero. `status`: see `Unit`. With
    modifications, every six items are in it once, with the swaps that make them best (`mods`, see `swaps`; `stats`
    count them). Out of time or `stop` set: the best builds found so far."""
    hero = next(h for h in save.heroes if h.id == hero_id)
    unit = Unit(status, hero.raw, req.priority)
    if not unit.weights.any():
        if req.sort == "bs":
            raise ValueError("Build score counts the stats with a priority: set at least one above or below 0.")
        req = replace(req, then=[n for n in req.then if n != "bs"])  # 0 for every build
    for name in SKILLS:
        if name not in unit.skills and (name in (req.sort, *req.then) or req.limits.get(name, (None,))[0] is not None):
            raise ValueError(f"{hero.name}'s {name.upper()} deals no damage, so no build can be picked by it.")
    pool = candidates(save, hero_id, unit, req)
    found = _Search(unit, pool, req, keep)
    deadline = None if seconds is None else time.monotonic() + seconds
    best, complete = found.run(deadline, stop)
    builds = []
    for row in best:
        items = [pool[s][base[k]] for s, base, k in zip(GEAR_SLOTS, found.base, row)]
        mods = {i.id: swap for i, all_swaps, k in zip(items, found.swaps, row) if (swap := all_swaps[k])}
        builds.append(_described(unit, items, mods, req))
    if req.then and complete and len(best) == keep:
        # More builds can be as good as the last one than there was room for: search those by the next stat.
        last = int(found.scores[-1])
        equal = replace(req, sort=req.then[0], then=req.then[1:], limits={**req.limits, req.sort: (last, last)})
        rest = search(save, hero_id, status, equal, keep, None if deadline is None else deadline - time.monotonic(), stop)

        def order(b):
            return *(-b["stats"][n] for n in (req.sort, *req.then)), len(b["mods"])
        once = {}  # both searches can find the same six items
        for b in sorted(builds + rest.builds, key=order):
            once.setdefault(tuple(i.id for i in b["items"]), b)
        builds, complete = list(once.values())[:keep], rest.complete
    return Result(builds, complete, {s: len(p) for s, p in pool.items()})


def _described(unit: Unit, items: list[Item], mods: dict, req: Request) -> dict:
    """One found build. Swaps it doesn't need are left out: the search takes any of several equally good ones."""
    def stats(mods):
        return build_stats(unit, [swapped(i, mods[i.id]) if i.id in mods else i for i in items], req.reforge)
    now = stats(mods)
    for n in list(mods):
        fewer = stats({k: v for k, v in mods.items() if k != n})
        if all(fewer[k] >= now[k] for k in (req.sort, *req.then)) and all(
                (lo is None or fewer[k] >= lo) and (hi is None or fewer[k] <= hi) for k, (lo, hi) in req.limits.items()):
            del mods[n]
            now = fewer
    return {"items": items, "stats": now, "mods": mods}


class _Search:
    def __init__(self, unit: Unit, pool: dict, req: Request, keep: int):
        self.unit, self.req, self.keep = unit, req, keep
        self.sizes = [len(pool[s]) for s in GEAR_SLOTS]
        self.gear = [np.array([unit.gear(i, req.reforge) for i in pool[s]]).reshape(-1, WIDTH) for s in GEAR_SLOTS]
        self.base = [np.arange(n) for n in self.sizes]  # row -> item: an item has a row for every swap worth trying
        self.swaps = [[None] * n for n in self.sizes]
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
        self.band, self.other = _ALL, None  # see `bands`
        self.best = np.zeros((0, 6), int)
        self.scores = np.zeros(0)
        self.floor = -np.inf if req.sort == "bs" else -1  # only a build score can be below 0
        self.ties = np.zeros((0, len(req.then)))  # the stats of `req.then`
        if req.mods:
            for n, s in enumerate(GEAR_SLOTS):
                self.add_swaps(n, pool[s])
        self.changes = [np.array([w is not None for w in rows], int) for rows in self.swaps]

    def add_swaps(self, slot: int, items: list[Item]):
        """A row for every swap of every item, except those another row of the same item makes pointless: one that is
        at least as good in every stat the search looks at, without a swap where this one needs one."""
        used, capped = np.zeros(WIDTH, bool), np.zeros(WIDTH, bool)
        wanted = (self.req.sort, *self.req.then, *(n for n, _ in self.lows))
        for names, stats in (wanted, used), ([n for n, _ in self.highs], capped):
            for n in names:
                stats |= self.uses(n)
        used |= capped
        rows, base, all_swaps = [self.gear[slot]], [self.base[slot]], list(self.swaps[slot])
        for n, item in enumerate(items):
            found = swaps(item, self.req)
            if not capped.any() and not used[BS]:  # the build score can also gain from what goes
                found = [w for w in found if used[STAT_OF[w[1]][0]]]
            if not found:
                continue
            gear = np.array([self.gear[slot][n], *(self.unit.gear(swapped(item, w), self.req.reforge) for w in found)])
            # Of equal ones the first stays, so: no swap first, then what is worth most by the priorities.
            worth = [priority_score(self.unit, swapped(item, w), self.req) for w in found]
            order = np.append(0, 1 + np.argsort(-np.array(worth), kind="stable"))
            seen = gear[order][:, used]
            same = capped[used]
            beats = ((seen[:, None] >= seen[None]) & (~same | (seen[:, None] == seen[None]))).all(-1)  # [a, b]: a beats b
            equal = beats & beats.T
            beats &= ~equal | (np.arange(len(seen))[:, None] < np.arange(len(seen)))
            left = order[~beats.any(0)]
            left = left[left > 0]
            rows.append(gear[left])
            base.append(np.full(len(left), n))
            all_swaps += [found[k - 1] for k in left]
        self.gear[slot], self.base[slot], self.swaps[slot] = np.concatenate(rows), np.concatenate(base), all_swaps
        self.kinds[slot] = self.kinds[slot][self.base[slot]]

    def uses(self, name: str) -> np.ndarray:
        """Which of `SUMS` a stat or rating counts."""
        if name in SUMS:
            return np.arange(WIDTH) == SUMS.index(name)
        products = _CP if name == "cp" else [p] if (p := self.product(name)) else []
        return sum((self.line(p, np.full(WIDTH, 100.))[0][:WIDTH] for p in products), np.zeros(WIDTH)) != 0

    def product(self, name: str) -> Product | None:
        """A rating other than combat power as a product. None = a skill that deals no damage."""
        if name in SKILLS:
            return self.unit.skills[name].product if name in self.unit.skills else None
        return _PRODUCT[name]

    # What a build must beat: whole numbers, so more than the worst one kept, or than `floor`.
    @property
    def bar(self) -> float:
        return self.scores[-1] if len(self.scores) >= self.keep else self.floor

    def run(self, deadline: float | None, stop: threading.Event | None = None):
        self.deadline, self.stop = deadline, stop
        if min(self.sizes):
            self.pairs()
            if not len(self.left):  # the gear can't make the asked sets
                return self.best, True
            centre = self.start + sum(g.mean(0) for g in self.gear)
            for m in (*SEEDS, None):
                bands = self.bands(centre)
                while bands:
                    self.band = bands[-1]
                    self.columns(centre)
                    if self.late() or not self.search_pass(m):
                        return self.best, False
                    if not self.restart():
                        bands.pop()
                    if len(self.best):
                        centre = self.start + sum(g[i] for g, i in zip(self.gear, self.best[0]))
        return self.best, True

    def restart(self) -> bool:
        """The first builds to beat came in, or much better ones: the same pass goes much faster with sums that
        aim at them."""
        return self.bar > (self.floor if self.goal is None else 1.1 * self.aim if self.req.sort in RATINGS else np.inf)

    def late(self) -> bool:
        return (self.deadline is not None and time.monotonic() > self.deadline) or (self.stop is not None and self.stop.is_set())

    # -- sets --

    def pairs(self):
        """Groups of halves by the sets they hold, and which left and right groups go together."""
        one = np.eye(len(self.sets) + 1, dtype=int)
        self.orders, self.first, counts = [], [], []  # per side: the ways to order kinds over the slots, by group
        for kinds in (self.kinds[:3], self.kinds[3:]):
            orders = np.array(list(itertools.product(*(np.unique(k).tolist() for k in kinds))))
            held, group = np.unique(np.sort(orders, axis=1), axis=0, return_inverse=True)
            group = group.reshape(-1)
            self.orders.append(orders[np.argsort(group, kind="stable")])
            self.first.append(np.append(0, np.cumsum(np.bincount(group))))
            counts.append(one[held].sum(1))
        both = counts[0][:, None] + counts[1][None]
        ok = np.zeros(both.shape[:2], bool)
        for p in self.patterns:
            ok |= np.logical_and.reduce([both[..., self.sets.index(s) + 1] >= k for s, k in p.items()]
                                        or [np.ones_like(ok)])
        self.left, self.right = np.nonzero(ok)
        full = both[ok][:, 1:] // np.array([pieces(s) for s in self.sets], int).reshape(1, -1)
        # Few different mixes of full sets exist: number them (0 to 3 of each), so each is worked out once.
        _, first, which = np.unique(full @ 4 ** np.arange(len(self.sets)), return_index=True, return_inverse=True)
        mixes = full[first]
        bonus = self.start + mixes @ np.array([self.unit.set_bonus(s) for s in self.sets]).reshape(-1, WIDTH)
        factor = np.array([damage_factor({s: k * pieces(s) for s, k in zip(self.sets, m)}) for m in mixes.tolist()]).reshape(-1, 2)
        # `SUMS` without gear, log of what the damage sets multiply by, is Penetration on, pieces with a swap (counted down).
        self.mixes = np.column_stack([bonus, np.log(factor[:, 0]), factor[:, 1], np.zeros(len(mixes))])
        self.mix, self.factor = which, factor[which]

    # -- bounds --

    @staticmethod
    def line(product: Product, centre: np.ndarray):
        """(row, constant): the logarithm of the product is never more than row @ sums + constant. A product never lies
        above its tangent in logarithms, drawn at `centre`. Sums: the stats and the columns of `mixes` after them."""
        row, constant = np.zeros(WIDTH + 3), 0.0
        for a, weights in product.terms:
            at = max(a + weights @ centre, 1e-9)
            row[:WIDTH] += weights / at
            constant += math.log(at) - weights @ centre / at
        if product.crit is not None:
            # Times 1 + chance * extra crit damage. chance * extra <= t * t / 4 with t = chance * k + extra / k, and
            # log(1 + t * t / 4) lies below its tangent in t from 3.961 on (there it goes through 0).
            chance, extra = min(max(centre[CR], 1), 100) / 100, max(centre[CD] / 100 + product.crit, .01)
            k = math.sqrt(extra / chance)
            t = max(2 * math.sqrt(extra * chance), 3.961)
            slope = t / 2 / (1 + t * t / 4)
            row[CR] += slope * k / 100
            row[CD] += slope / k / 100
            constant += math.log(1 + t * t / 4) - slope * t + product.crit * slope / k
        if product.sets:
            row[WIDTH:WIDTH + 2] = 1, math.log(penetration(product.through))
        return row, constant

    def tangent(self, name: str, value: float, centre: np.ndarray, least: float | None = None):
        """(row, need): every build with `name` >= value has row @ sums (see `line`) >= need. The row stays the same for
        higher values with the same `least`."""
        if name in SUMS:
            return np.eye(WIDTH + 3)[SUMS.index(name)], value - .002
        if name != "cp":
            row, constant = self.line(self.product(name), centre)
            return row, math.log(max(value - .002, 1e-9)) - constant
        # A sum of two products, at most e^x + e^y with x and y from `line`. In a band of y, a wanted build lies beyond
        # the straight line through the two ends of the curve e^x + e^y = value (the area below the curve is convex).
        (row, constant), (other, more) = self.line(_CP[0], centre), self.other or self.line(_CP[1], centre)
        (x_low, x_high), (y_low, y_high) = self.reach(row, constant), self.reach(other, more)
        y_low, y_high = max(y_low, self.band[0]), min(y_high, self.band[1])

        def rest(total, have):  # log of what's missing to `total` with e^have
            return math.log(max(total - .002 - math.exp(have), 1e-9))

        def ends(total):
            return max(y_low, rest(total, x_high)), min(y_high, rest(total, x_low))
        first = value if least is None else least
        low, high = ends(first)
        slope = (rest(first, low) - rest(first, high)) / (high - low) if high - low > 1e-6 else 1
        low, high = ends(value)
        if low > y_high:  # nothing in this band reaches it
            need = 1e6
        elif high < y_low:  # everything does
            need = -1e6
        else:
            need = min(rest(value, low) + slope * low, rest(value, high) + slope * high)
        return row + slope * other, need - constant - slope * more

    def reach(self, row: np.ndarray, constant: float) -> tuple[float, float]:
        """The least and the most that row @ sums + constant can be with this gear."""
        return tuple(sum(pick(g @ row[:WIDTH]) for g in self.gear) + pick(self.mixes @ row) + constant for pick in (np.min, np.max))

    def bands(self, centre: np.ndarray) -> list[tuple[float, float]]:
        """Split all builds by the second product of combat power, for a limit or goal on it: the narrower the band, the
        fewer builds seem good enough (see `tangent`). The band with `centre` comes last: it is searched first."""
        if self.req.sort != "cp" and "cp" not in dict(self.lows):
            return [_ALL]
        self.other = self.line(_CP[1], centre)
        edges = np.linspace(*self.reach(*self.other), BANDS + 1).tolist()
        bands = list(itertools.pairwise([_ALL[0], *edges[1:-1], _ALL[1]]))
        at = self.other[0][:WIDTH] @ centre + self.other[1]
        return sorted(bands, key=lambda b: -abs(edges[bands.index(b)] + edges[1] / 2 - edges[0] / 2 - at))

    def columns(self, centre: np.ndarray):
        """The sums the search follows, each a row of `W` over the sums (see `line`), and what a
        build has to reach in them (`need`): `SUMS`, then the limits as weighted sums, and last one sum
        that weighs the goal against all limits at once (the strongest: it sees that no gear has it all)."""
        one = np.eye(WIDTH + 3)
        rows, need = list(one[:WIDTH]), [-np.inf] * WIDTH
        for n, lo in self.lows:
            if n in SUMS:
                need[SUMS.index(n)] = lo - .002
            else:
                row, least = self.tangent(n, lo, centre)
                rows.append(row), need.append(least)
        if self.other:  # only the builds in this band
            row, constant = self.other
            rows += [row, -row]
            need += [self.band[0] - constant, constant - self.band[1]]
        for n, hi in self.highs:
            if n in SUMS:
                rows.append(-one[SUMS.index(n)]), need.append(-(hi + 1.0))
        if 0 < self.req.mods < 6:
            rows.append(one[-1]), need.append(-self.req.mods - .002)
        rows, need = np.array(rows), np.array(need)
        limits = need > -np.inf
        A, b = rows[limits], need[limits]
        gear = [np.column_stack([g, np.zeros((len(g), 2)), -c]) for g, c in zip(self.gear, self.changes)]
        spread = np.sqrt(sum((g @ A.T).var(0) for g in gear))
        spread[spread < 1e-9] = 1  # the same for all gear: it can't tell builds apart
        goal = self.tangent(self.req.sort, self.bar + 1, centre) if self.bar > self.floor else None
        self.aim = self.bar
        self.goal = goal and goal[0]
        weights = 1 / spread
        if goal:
            weights = self.multipliers(gear, self.mixes, goal, A / spread[:, None], b / spread) / spread
        self.centre, self.weights_need = centre, float(weights @ b)
        last = weights @ A + (goal[0] if goal else 0)
        self.W = np.vstack([rows, last])
        self.need = np.append(need, self.weights_need + (goal[1] if goal else 0))
        self.items = [g @ self.W.T for g in gear]
        self.extra = (self.mixes @ self.W.T)[self.mix]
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
            self.need[-1] = self.weights_need + self.tangent(self.req.sort, self.bar + 1, self.centre, self.aim + 1)[1]

    def good(self, most: np.ndarray, factor) -> np.ndarray:
        """Can something that reaches at most `most` in each column still be a wanted build?"""
        ok = (most >= self.need - self.slack).all(-1)
        stat = lambda i: most[..., i] + self.slack[i]  # noqa: E731
        for n, lo in self.lows:
            if n not in SUMS:
                ok &= measure(n, stat, factor, self.unit.skills) >= lo
        return ok & (measure(self.req.sort, stat, factor, self.unit.skills) > self.bar)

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
            use = [u[self.good(p[u] + rest - t, self.factor.max(0))] for p, u, t in zip(self.items, use, tops)]
            if not min(map(len, use)):
                return True
        by_kind = [{k: u[kinds[u] == k] for k in np.unique(kinds[u]).tolist()} for u, kinds in zip(use, self.kinds)]
        # The most each order of kinds can reach, and each group.
        peak = [np.array([p[kinds[k]].max(0) if k in kinds else np.full(p.shape[1], _NONE)
                          for k in range(len(self.sets) + 1)]) for p, kinds in zip(self.items, by_kind)]
        most = [sum(peak[side + n][k] for n, k in enumerate(orders.T)) for side, orders in zip((0, 3), self.orders)]
        tops = [np.maximum.reduceat(m, first[:-1]) for m, first in zip(most, self.first)]
        alive = np.nonzero(self.good(tops[0][self.left] + tops[1][self.right] + self.extra, self.factor))[0]
        if not len(alive):
            return True
        if library := native():
            return self.native_pass(library, by_kind, most, tops, alive)
        trees = []
        for side, mine, other, top in ((0, self.left, self.right, tops[1]), (3, self.right, self.left, tops[0])):
            tree = _Forest(self.W.shape[0])
            for g in np.unique(mine[alive]).tolist():
                at = alive[mine[alive] == g]
                cap, factor = (top[other[at]] + self.extra[at]).max(0), self.factor[at].max(0)
                found = self.halves(side, g, by_kind, cap, factor)
                if found is None:
                    return False
                tree.add(g, *found, self.need > -np.inf)
            if not tree.parts:
                return True
            tree.close(len(tops[side // 3]))
            trees.append(tree)
        return self.descend(alive, *trees)

    # -- with the compiled inner loop --

    def native_pass(self, library, by_kind, most, tops, alive) -> bool:
        """Search the pairs of groups in `alive` with optimizer.c, on every core, the most promising first."""
        width = len(self.need)
        numbers = [np.concatenate(list(kinds.values())) for kinds in by_kind]
        items = [np.ascontiguousarray(p[n], np.float32) for p, n in zip(self.items, numbers)]
        rows = np.array([[len(kinds.get(k, ())) for k in range(len(self.sets) + 1)] for kinds in by_kind])
        start = np.array([[sum(len(u) for j, u in kinds.items() if j < k) for k in range(rows.shape[1])]
                          for kinds in by_kind])
        extra = np.ascontiguousarray(self.extra, np.float32)
        reach = (tops[0][self.left[alive]] + tops[1][self.right[alive]] + extra[alive])[:, -1]
        alive = alive[np.argsort(-reach, kind="stable")]
        need, stop, lock, failed = np.empty(width, np.float32), ctypes.c_int(0), threading.Lock(), []

        def share():
            need[:] = self.need - self.slack

        def work(part, parts, jobs, pair):
            try:
                picks, picked = np.empty((ROOM, 6), np.int32), np.empty(ROOM, np.int32)

                def found(count, *_):
                    try:
                        with lock:
                            self.offer(picked[:count].astype(int),
                                       np.column_stack([n[i] for n, i in zip(numbers, picks[:count].T)]))
                            share()
                            stop.value |= int(self.restart())
                    except Exception as e:  # noqa: BLE001 - ctypes would only print it
                        failed.append(e)
                        stop.value = 1
                library.search((_FLOATS * 6)(*(_pointer(i, _FLOATS) for i in items)), width, len(jobs),
                               _pointer(jobs, _INTS), _pointer(pair, _INTS), _pointer(extra, _FLOATS),
                               _pointer(need, _FLOATS), ctypes.byref(stop), part, parts,
                               _pointer(picks, _INTS), _pointer(picked, _INTS), ROOM, _FOUND(found))
            except Exception as e:  # noqa: BLE001 - raised again once every thread is done
                failed.append(e)
                stop.value = 1

        share()
        cores = os.cpu_count() or 1
        for s in range(0, len(alive), 2000):
            pair, orders, reach = self.jobs(alive[s:s + 2000], most)
            ok = np.nonzero(self.good(reach, self.factor[pair]))[0]
            if not len(ok):
                continue
            ok = ok[np.argsort(-reach[ok, -1], kind="stable")]
            pair, orders = pair[ok].astype(np.int32), orders[ok]
            jobs = np.stack([start[range(6), orders], rows[range(6), orders]], axis=2).astype(np.int32)
            threads = [threading.Thread(target=work, args=(n, cores, jobs, pair), daemon=True) for n in range(cores)]
            for t in threads:
                t.start()
            for t in threads:
                while t.is_alive() and not self.late():
                    t.join(0.05)
            late = self.late()
            if late:
                stop.value = 1
                for t in threads:
                    t.join()
            if failed:
                raise failed[0]
            if late:
                return False
            if stop.value:  # restart
                return True
        return True

    def jobs(self, pairs, most):
        """Every order of kinds over the six slots in these pairs of groups: (pair, kinds, the most it reaches)."""
        (a, b), size = (self.left[pairs], self.right[pairs]), [np.diff(first) for first in self.first]
        count = size[0][a] * size[1][b]
        at = np.repeat(np.arange(len(pairs)), count)
        n = np.arange(len(at)) - np.repeat(np.cumsum(count) - count, count)
        x, y = self.first[0][a][at] + n // size[1][b][at], self.first[1][b][at] + n % size[1][b][at]
        return pairs[at], np.hstack([self.orders[0][x], self.orders[1][y]]), most[0][x] + most[1][y] + self.extra[pairs[at]]

    # -- without it --

    def halves(self, side, group, by_kind, cap, factor):
        """All (columns, item numbers) of one group that can still be part of a wanted build."""
        sums, ids = [np.zeros((0, len(self.need)), np.float32)], [np.zeros((0, 3), np.int32)]
        first = self.first[side // 3]
        for combo in self.orders[side // 3][first[group]:first[group + 1]].tolist():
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
        total = self.mixes[self.mix[pair], :WIDTH] + sum(g[k] for g, k in zip(self.gear, ids.T))
        factor, stat = self.factor[pair], total.T.__getitem__
        score = measure(self.req.sort, stat, factor, self.unit.skills)
        ok = score > self.bar
        if self.req.mods:
            ok &= sum(c[k] for c, k in zip(self.changes, ids.T)) <= self.req.mods
        for n, lo in self.lows:
            ok &= measure(n, stat, factor, self.unit.skills) >= lo
        for n, hi in self.highs:
            ok &= measure(n, stat, factor, self.unit.skills) <= hi
        if not ok.any():
            return
        ties = np.array([measure(n, stat, factor, self.unit.skills)[ok] for n in self.req.then]).reshape(-1, ok.sum()).T
        ids, score = np.concatenate([self.best, ids[ok]]), np.concatenate([self.scores, score[ok]])
        ties = np.concatenate([self.ties, ties])
        swaps = sum(c[k] for c, k in zip(self.changes, ids.T))
        order = np.lexsort((*ids.T[::-1], swaps, *-ties.T[::-1], -score))
        # Every six items once, with their best swaps.
        first = np.unique(np.column_stack([b[k] for b, k in zip(self.base, ids[order].T)]), axis=0, return_index=True)[1]
        order = order[np.sort(first)[:self.keep]]
        self.best, self.scores, self.ties = ids[order], score[order], ties[order]
        self.update_need()


NATIVE = Path(__file__).with_name("_optimizer.dll" if os.name == "nt" else "_optimizer.so")
ROOM = 1024  # builds optimizer.c collects before it hands them over
_FLOATS, _INTS = ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_int)
_FOUND = ctypes.CFUNCTYPE(None, ctypes.c_int, _INTS, _INTS)
_library = None


def native():
    """optimizer.c, compiled (packaging/native.py), or None: then numpy does the work."""
    global _library
    if _library is None:
        try:
            _library = ctypes.CDLL(str(NATIVE))
            _library.search.restype = None
            _library.search.argtypes = [
                ctypes.POINTER(_FLOATS), ctypes.c_int, ctypes.c_int, _INTS, _INTS, _FLOATS, _FLOATS, _INTS,
                ctypes.c_int, ctypes.c_int, _INTS, _INTS, ctypes.c_int, _FOUND]
        except OSError:
            _library = False
    return _library or None


def _pointer(array, kind):
    return array.ctypes.data_as(kind)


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
