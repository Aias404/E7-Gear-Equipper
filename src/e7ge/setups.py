"""Hero setup (artifact, imprint, exclusive equipment, extra stats) and saved builds, edited on the
Optimize page.

Like moves and keeps, they are stored in this app's settings and laid over the Fribbels save wherever the
app reads it (`apply`); the export writes them into Fribbels, and once his save has them they drop out
(`valid`). His save file is never changed.

- `setups`: hero ID -> the fields of the hero in the save that a setup decides.
- `builds`: hero ID -> {the six in-game item IDs in slot order, joined by commas: name, or None = removed}.
- `heroOrder`: hero IDs, the best rank first (Fribbels' rank is a hero's place in the save).
"""

from __future__ import annotations

import copy
import math
from collections import Counter
from dataclasses import replace

from e7ge.moves import new_item_id
from e7ge.save import Save
from e7ge.stats import GEAR_SLOTS, OP_STAT_TO_TYPE, format_stat, stat_label

ARTIFACT_MAX = 30
# The game's stat names (hero data) -> the end of the field's name in the save. Dual attack has no field.
_FIELD = {"att": "Atk", "def": "Def", "max_hp": "Hp", "att_rate": "AtkPercent", "def_rate": "DefPercent",
          "max_hp_rate": "HpPercent", "speed": "Speed", "cri": "Cr", "cri_dmg": "Cd", "acc": "Eff", "res": "Res"}
EXTRAS = {**{f"bonus{f}": stat_label(OP_STAT_TO_TYPE[k]) for k, f in _FIELD.items()},
          **{f"final{n}Multiplier": f"Final {label} %" for n, label in (("Atk", "attack"), ("Def", "defense"), ("Hp", "health"))}}
CHOICES = ("artifactName", "artifactLevel", "imprintNumber", "eeNumber")  # text in the save
WHOLE = {"bonusAtk", "bonusDef", "bonusHp", "bonusSpeed"}  # Fribbels can't load a save with a fraction in these


def _text(v) -> str | None:
    """Fribbels writes "None" for nothing chosen."""
    return None if v in (None, "", "None") else str(v)


def _number(v) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return int(n) if n.is_integer() else n if math.isfinite(n) else None


def _shown(stat: dict | None) -> tuple[str | None, float]:
    """(label, what to multiply the hero data's values by) of an imprint's or exclusive equipment's stat."""
    kind = OP_STAT_TO_TYPE.get((stat or {}).get("type"))
    return (stat_label(kind), 100 if kind.endswith("Percent") else 1) if kind else (None, 1)


def summary(raw: dict, info: dict) -> dict:
    """The hero's setup, for the page. `info`: gamedata.lookup of the hero."""
    return {
        "artifact": _text(raw.get("artifactName")), "level": _number(raw.get("artifactLevel")),
        "imprint": _number(raw.get("imprintNumber")), "imprintStat": _shown(info.get("imprint"))[0],
        "ee": _number(raw.get("eeNumber")), "eeStat": _shown(info.get("ee"))[0],
        "extra": {k: v for k in EXTRAS if (v := _number(raw.get(k)))},
    }


def describe(raw: dict, info: dict, artifacts: dict) -> dict:
    """`summary` and what can be chosen."""
    out, imprint, ee = summary(raw, info), info.get("imprint"), info.get("ee")
    name, imprint_unit, (ee_stat, ee_unit) = out["artifact"], _shown(imprint)[1], _shown(ee)
    low = round((ee or {}).get("value", 0) * ee_unit)
    grades = sorted(((round(v * imprint_unit, 1), g) for g, v in ((imprint or {}).get("grades") or {}).items()))
    return {
        **out,
        "artifacts": sorted({n for n, a in artifacts.items() if a.get("role") in (None, "", info.get("role"))} | ({name} - {None})),
        "imprints": [[_number(v), g] for v, g in grades],
        "ees": list(range(low, 2 * low + 1)) if ee_stat else [],
        "extras": EXTRAS,
    }


def make_setup(raw: dict, info: dict, artifacts: dict, form: dict) -> dict:
    """The save's fields for the setup chosen on the page. ValueError when it can't be."""
    can = describe(raw, info, artifacts)
    name, level = _text(form.get("artifact")), form.get("level")
    given = {}
    if name:
        stats = (artifacts.get(name) or {}).get("stats")
        if not stats:
            raise ValueError(f"No stats for the artifact {name!r}: the artifact data couldn't be downloaded, or doesn't have it yet.")
        if type(level) is not int or not 0 <= level <= ARTIFACT_MAX:
            raise ValueError(f"The artifact's level must be 0 to {ARTIFACT_MAX}.")
        for stat, field in (("attack", "Atk"), ("health", "Hp"), ("defense", "Def")):
            given[field] = round((stats.get(stat) or 0) * (1 + 12 * level / ARTIFACT_MAX), 1)  # 13 times as much at +30
    for key, what, allowed in (("imprint", "imprint", [v for v, _ in can["imprints"]]), ("ee", "exclusive equipment", can["ees"])):
        value = form.get(key)
        if value is None:
            continue
        if value not in allowed and value != can[key]:
            raise ValueError(f"This hero can't have {value} as its {what}.")
        field = _FIELD.get((info.get(key) or {}).get("type"))
        if field:
            given[field] = round(given.get(field, 0) + value, 1)
    extra = {}
    for key, value in (form.get("extra") or {}).items():
        if key not in EXTRAS or isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1e6:
            raise ValueError("Extra stats must be numbers from 0 up.")
        if key in WHOLE and value != int(value):
            raise ValueError(f"{EXTRAS[key]} must be a whole number.")
        extra[key] = int(value) if value == int(value) else value

    def text(v):
        return "None" if v is None else f"{v:g}"
    return {
        "artifactName": name or "None", "artifactLevel": text(level if name else None),
        "imprintNumber": text(form.get("imprint")), "eeNumber": text(form.get("ee")),
        **{f"aei{f}": int(v) if (v := given.get(f, 0)) == int(v) else v for f in _FIELD.values()},
        **{k: extra.get(k, 0) for k in EXTRAS},
    }


def _same(field: str, a, b) -> bool:
    """Is it the same value in the save? His numbers are 32-bit, and an empty one is 0."""
    if field in CHOICES:
        return _text(a) == _text(b)
    return math.isclose(_number(a) or 0, _number(b) or 0, rel_tol=1e-5, abs_tol=1e-5)


# --- saved builds ---

def build_key(gear: dict) -> str | None:
    """`gear`: slot -> in-game item ID. None without all six."""
    ids = [gear.get(s) for s in GEAR_SLOTS]
    return ",".join(ids) if all(ids) else None


def builds_of(raw: dict) -> list:
    """The builds saved on a hero in the save."""
    return [b for b in raw.get("builds") or [] if isinstance(b, dict)]


def modded(build: dict) -> bool:
    """Saved in Fribbels with substat modifications: the app doesn't count those, so it leaves the build alone."""
    return any(build.get("mods") or [])


def mods_of(build: dict) -> dict:
    """The substat modifications a build of Fribbels counts on, like the ones our search gives: item ID -> {from, to, text}."""
    return {i: {"from": m.get("originalType"), "to": m["type"], "text": format_stat(m["type"], m.get("value"))}
            for i, m in zip(build.get("items") or [], build.get("mods") or []) if isinstance(m, dict) and m.get("type")}


def stats_of(build: dict, items: list, unit) -> dict | None:
    """The stats Fribbels saved with a build, for one the app can't work out: its modifications are in them."""
    from e7ge import optimizer as opt
    stats = {k: build.get(k) for k in opt.STATS}
    if not stats["hp"] or None in stats.values():
        return None
    return {**(opt.ratings(stats, Counter(i.set for i in items), unit.skills) if len(items) == 6 else {}), **stats}


def keys(save: Save, raw: dict) -> list:
    """The key of each of `builds_of(raw)`. None = not one the app can change: modded, or a piece is gone from
    the save or was entered by hand."""
    by_id = {i.id: i for i in save.items}
    return [None if modded(b) else build_key({i.gear: i.ingame_id for n in b.get("items") or [] if (i := by_id.get(n))})
            for b in builds_of(raw)]


def item_ids(save: Save, key: str) -> list:
    """The save's IDs of a build's gear; gear only the scan has gets the ID the export adds it with."""
    by_ingame = {i.ingame_id: i.id for i in save.items if i.ingame_id}
    return [by_ingame.get(g) or new_item_id(g) for g in key.split(",")]


def _with_builds(save: Save, raw: dict, changes: dict) -> list:
    out, have = [], keys(save, raw)
    for build, key in zip(builds_of(raw), have):
        if key not in changes:
            out.append(build)
        elif changes[key] is not None:
            out.append({**build, "name": changes[key]})
    return out + [{"name": name, "items": item_ids(save, key)}
                  for key, name in changes.items() if name is not None and key not in have]


# --- over the save ---

def valid(save: Save, settings: dict) -> tuple[dict, dict]:
    """The setups and builds Fribbels' save (plus created heroes) doesn't have yet."""
    heroes = {h.id: h.raw for h in save.heroes}
    setups = {h: fields for h, fields in (settings.get("setups") or {}).items()
              if h in heroes and any(not _same(k, heroes[h].get(k), v) for k, v in fields.items())}
    builds = {}
    for h, changes in (settings.get("builds") or {}).items():
        if h not in heroes:
            continue
        have = {}
        for key, build in zip(keys(save, heroes[h]), builds_of(heroes[h])):
            have.setdefault(key, set()).add(build.get("name"))
        left = {k: name for k, name in changes.items() if have.get(k, set()) != ({name} if name is not None else set())}
        if left:
            builds[h] = left
    return setups, builds


def ranked(heroes: list, order: list) -> list:
    """The heroes in the order set in this app. Heroes it doesn't have (added since) go last."""
    place = {h: n for n, h in enumerate(order)}
    return sorted(heroes, key=lambda h: place.get(h.id, len(place)))


def apply(save: Save, settings: dict) -> Save:
    """`save` with the ranks, setups and builds of this app on its heroes. A hero with a setup loses
    Fribbels' stats, which were for the old one."""
    save = replace(save, heroes=ranked(save.heroes, settings.get("heroOrder") or []))
    setups, builds = settings.get("setups") or {}, settings.get("builds") or {}
    if not setups and not builds:
        return save
    heroes = []
    for hero in save.heroes:
        if hero.id in setups:
            hero = replace(hero, raw={**hero.raw, **setups[hero.id]}, stats={})
        if hero.id in builds:
            hero = replace(hero, raw={**hero.raw, "builds": _with_builds(save, hero.raw, builds[hero.id])})
        heroes.append(hero)
    return Save(path=save.path, heroes=heroes, items=save.items)


def missing_items(heroes: list, items: list, scan: dict | None) -> list:
    """For the export: gear a saved build uses that only the scan has, as nobody's planned gear."""
    have = {i.get("id") for i in items}
    used = {n for h in heroes for b in builds_of(h) for n in b.get("items") or []} - have
    return [{**copy.deepcopy(d), "id": i, "locked": bool(d.get("locked")), "equippedById": None, "equippedByName": None}
            for d in (scan or {}).get("items") or [] if isinstance(d, dict) and d.get("ingameId")
            and (i := new_item_id(str(d["ingameId"]))) in used]
