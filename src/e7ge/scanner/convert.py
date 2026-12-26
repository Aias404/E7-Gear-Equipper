"""Turns the decoder's raw game data into items and heroes.

Port of the conversions in Fribbels' app/js/lib/scanner.js, so items look exactly like the
ones in an optimizer save. One difference: every hero is kept by its in-game unit ID, so two
copies of the same hero stay two heroes (Fribbels merges heroes by name).
"""

from __future__ import annotations

from e7ge.stats import OP_STAT_TO_TYPE, REFORGED_MAIN

RANK_BY_GRADE = ["Unknown", "Normal", "Good", "Rare", "Heroic", "Epic"]
GEAR_BY_TYPE = {"weapon": "Weapon", "helm": "Helmet", "armor": "Armor", "neck": "Necklace", "ring": "Ring", "boot": "Boots"}
GEAR_BY_LETTER = {"w": "Weapon", "h": "Helmet", "a": "Armor", "n": "Necklace", "r": "Ring", "b": "Boots"}
SET_BY_INGAME = {
    "set_acc": "HitSet", "set_att": "AttackSet", "set_coop": "UnitySet", "set_counter": "CounterSet",
    "set_cri_dmg": "DestructionSet", "set_cri": "CriticalSet", "set_def": "DefenseSet", "set_immune": "ImmunitySet",
    "set_max_hp": "HealthSet", "set_penetrate": "PenetrationSet", "set_rage": "RageSet", "set_res": "ResistSet",
    "set_revenge": "RevengeSet", "set_scar": "InjurySet", "set_speed": "SpeedSet", "set_vampire": "LifestealSet",
    "set_shield": "ProtectionSet", "set_torrent": "TorrentSet", "set_revenant": "ReversalSet",
    "set_riposte": "RiposteSet", "set_chase": "PursuitSet", "set_opener": "WarfareSet", "set_weak": "WeakeningSet",
    "set_might": "FervorSet",
}
COUNT_BY_RANK = {"Normal": 5, "Good": 6, "Rare": 7, "Heroic": 8, "Epic": 9}
OFFSET_BY_RANK = {"Normal": 0, "Good": 1, "Rare": 2, "Heroic": 3, "Epic": 4}
FLAT_OPS = {"max_hp", "speed", "att", "def"}

# The main stat at +15 of level 88 and level 85 gear. Reforged gear (level 90) has its own table.
MAIN_AT_88 = {**REFORGED_MAIN, "Attack": 515, "Health": 2765}
MAIN_AT_85 = {"Attack": 500, "Health": 2700, "Defense": 300, "Speed": 40, "CriticalHitChancePercent": 55,
              "CriticalHitDamagePercent": 65, "AttackPercent": 60, "HealthPercent": 60, "DefensePercent": 60,
              "EffectivenessPercent": 60, "EffectResistancePercent": 60}


def _round10ths(x: float) -> float:
    return round(x * 10) / 10


def _value(op_type: str, raw) -> float:
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0
    if op_type in FLAT_OPS:
        return int(v) if v.is_integer() else v
    v = _round10ths(v * 100)
    return int(v) if float(v).is_integer() else v


def _gear(raw: dict):
    if raw.get("type"):
        return GEAR_BY_TYPE.get(raw["type"])
    code = str(raw.get("code") or "")
    base = code.split("_")[0]
    return GEAR_BY_LETTER.get(base[-1:]) if base else None


def fill_gaps(item: dict) -> dict:
    """Works out the level and main stat the decoder leaves out for gear too new for its list (Fribbels has them
    typed in by hand). The game's own data holds them: the main stat at +15 is five times its first entry, and
    only reforged gear has "u" entries. Checked on 2831 real pieces whose level and main stat are known."""
    op, main = item.get("op"), item.get("main") or {}
    kind = main.get("type")
    if (item.get("level") and main.get("value")) or kind not in REFORGED_MAIN or not op \
            or not isinstance(op[0], list) or len(op[0]) < 2:
        return item
    reforged = any(len(entry) > 2 and entry[2] == "u" for entry in op[1:] if isinstance(entry, list))
    value = main.get("value") or (REFORGED_MAIN[kind] if reforged else 5 * _value(op[0][0], op[0][1]))
    # shortcut: level 75 to 80 gear with a percent or Speed main stat counts as 85, the numbers are the same;
    # other gear below 85 keeps level 0 (it's never reforged). Upgrade when the decoder misses such a piece.
    level = (90 if reforged else 88 if value == MAIN_AT_88[kind] else 85 if value == MAIN_AT_85[kind] else 0)
    return {**item, "level": item.get("level") or level, "main": {**main, "value": value}}


def convert_item(raw: dict) -> dict | None:
    op = raw.get("op")
    if not raw.get("f") or not isinstance(op, list) or not op:
        return None
    gear = _gear(raw)
    if gear is None:
        return None
    grade = raw.get("g")
    rank = RANK_BY_GRADE[grade] if isinstance(grade, int) and 0 <= grade < len(RANK_BY_GRADE) else "Unknown"

    main_type = OP_STAT_TO_TYPE.get(op[0][0]) if isinstance(op[0], list) and op[0] else None
    main_value = _value(op[0][0], raw.get("mainStatValue")) if main_type else 0

    acc: dict[str, dict] = {}
    for entry in op[1:]:
        if not isinstance(entry, list) or len(entry) < 2:
            continue
        stat = OP_STAT_TO_TYPE.get(entry[0])
        if stat is None:
            continue
        annotation = entry[2] if len(entry) > 2 else None
        value = _value(entry[0], entry[1])
        if stat in acc:
            acc[stat]["value"] = _round10ths(acc[stat]["value"] + value)
            if annotation == "c":
                acc[stat]["modified"] = True
            elif annotation != "u":
                acc[stat]["rolls"] += 1
        else:
            acc[stat] = {"type": stat, "value": value, "rolls": 1}
    substats = []
    for s in acc.values():
        v = s["value"]
        s["value"] = int(v) if float(v).is_integer() else v
        substats.append(s)

    count = min(len(op) - 1, COUNT_BY_RANK.get(rank, 0))
    enhance = max((count - OFFSET_BY_RANK.get(rank, 0)) * 3, 0)
    ingame_id = str(raw.get("id"))
    owner = raw.get("p")
    return fill_gaps({
        "id": ingame_id,
        "ingameId": ingame_id,
        "ingameEquippedId": str(owner) if owner not in (None, "", 0, "0") else "",
        "gear": gear,
        "rank": rank,
        "set": SET_BY_INGAME.get(raw["f"]),
        "level": int(raw.get("level") or 0),
        "enhance": enhance,
        "name": raw.get("name") or "Unknown",
        "main": {"type": main_type, "value": main_value},
        "substats": substats,
        "op": op,
    })


def convert_unit(raw: dict) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("name") or raw.get("id") in (None, ""):
        return None
    return {
        "unitId": str(raw["id"]),
        "name": raw["name"],
        "code": raw.get("code"),
        "stars": raw.get("g"),
        "awaken": raw.get("z"),
    }


def convert_response(response: dict) -> dict:
    """Decoder response -> {"items": [...], "heroes": [...]}."""
    if not isinstance(response, dict) or response.get("status") != "SUCCESS":
        raise ValueError("The decoder could not read the captured data.")
    items = [c for c in (convert_item(r) for r in response.get("data") or [] if isinstance(r, dict)) if c]

    # Units can arrive in several lists. Fribbels keeps only the longest; keep every unit seen,
    # preferring the longest list's copy, so nothing (and no duplicate hero) is lost.
    lists = [u for u in response.get("units") or [] if isinstance(u, list)]
    lists.sort(key=len, reverse=True)
    heroes: dict[str, dict] = {}
    for unit_list in lists:
        for raw in unit_list:
            unit = convert_unit(raw)
            if unit and unit["unitId"] not in heroes:
                heroes[unit["unitId"]] = unit
    return {"items": items, "heroes": list(heroes.values())}


def convert_fribbels_export(data: dict) -> dict:
    """A Fribbels gear.txt (items already converted, heroes as raw merge records)."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("This doesn't look like a Fribbels gear.txt export.")
    items = []
    for item in data["items"]:
        if isinstance(item, dict) and item.get("ingameId"):
            item = dict(item)
            item["id"] = str(item["ingameId"])
            item["ingameId"] = str(item["ingameId"])
            p = item.get("ingameEquippedId")
            item["ingameEquippedId"] = "" if p in (None, "", "0", "undefined", "null") else str(p)
            items.append(fill_gaps(item))
    heroes = {}
    for raw in data.get("heroes") or []:
        if not isinstance(raw, dict) or not raw.get("name") or raw.get("id") in (None, ""):
            continue
        uid = str(raw["id"])
        heroes.setdefault(uid, {"unitId": uid, "name": raw["name"], "code": raw.get("code"),
                                "stars": raw.get("stars", raw.get("g")), "awaken": raw.get("awaken", raw.get("z"))})
    return {"items": items, "heroes": list(heroes.values())}
