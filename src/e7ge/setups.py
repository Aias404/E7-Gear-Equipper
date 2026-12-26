"""Hero setup (artifact, imprint, exclusive equipment, extra stats) and saved builds: fields of a hero in the plan
(plan.py), with the names they have in a Fribbels save.
"""

from __future__ import annotations

import json
import math
import zlib

from e7ge.stats import OP_STAT_TO_TYPE, stat_label

ARTIFACT_MAX = 30
# The game's stat names (hero data) -> the end of the field's name in the save. Dual attack has no field.
_FIELD = {"att": "Atk", "def": "Def", "max_hp": "Hp", "att_rate": "AtkPercent", "def_rate": "DefPercent",
          "max_hp_rate": "HpPercent", "speed": "Speed", "cri": "Cr", "cri_dmg": "Cd", "acc": "Eff", "res": "Res"}
EXTRAS = {**{f"bonus{f}": stat_label(OP_STAT_TO_TYPE[k]) for k, f in _FIELD.items()},
          **{f"final{n}Multiplier": f"Final {label} %" for n, label in (("Atk", "attack"), ("Def", "defense"), ("Hp", "health"))}}
WHOLE = {"bonusAtk", "bonusDef", "bonusHp", "bonusSpeed"}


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
    """The hero's fields for the setup chosen on the page. ValueError when it can't be."""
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


# --- saved builds ---

def builds_of(raw: dict) -> list:
    """The builds saved on a hero."""
    return [b for b in raw.get("builds") or [] if isinstance(b, dict)]


def modded(build: dict) -> bool:
    """Saved in Fribbels with substat modifications, which the app never saves itself."""
    return any(build.get("mods") or [])


def same_gear(build: dict, ids: list) -> bool:
    """Is it the build of exactly these pieces, without modifications? `ids`: the plan's item IDs."""
    return not modded(build) and set(build.get("items") or []) == set(ids)


def build_key(build: dict) -> str:
    """Names a saved build for the page, also one whose gear is gone."""
    return f"{zlib.crc32(json.dumps([build.get('items'), build.get('mods')]).encode()):08x}"
