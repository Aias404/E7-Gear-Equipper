"""Builds a small save in the same shape Fribbels' optimizer writes (autosave.json)."""

from __future__ import annotations

import json
from pathlib import Path

PCT = {"att_rate": "AttackPercent", "max_hp_rate": "HealthPercent", "def_rate": "DefensePercent",
       "res": "EffectResistancePercent", "cri": "CriticalHitChancePercent", "cri_dmg": "CriticalHitDamagePercent",
       "acc": "EffectivenessPercent"}
FLAT = {"att": "Attack", "max_hp": "Health", "def": "Defense", "speed": "Speed"}
MAIN_BY_GEAR = {"Weapon": ("att", 515), "Helmet": ("max_hp", 2700), "Armor": ("def", 300),
                "Necklace": ("cri_dmg", 0.65), "Ring": ("max_hp_rate", 0.65), "Boots": ("speed", 45)}

_counter = [0]


def item(gear, subs, *, ingame_id=None, worn_by_unit=None, assigned_to=None, set_name="SpeedSet",
         storage=False, scanned=True):
    """subs: list of (op_key, raw_value); percent stats as fractions like the game sends them."""
    _counter[0] += 1
    key, value = MAIN_BY_GEAR[gear]
    op = [[key, value]] + [[k, v] for k, v in subs]
    substats, augmented = [], {t: 0 for t in list(PCT.values()) + list(FLAT.values())}
    for k, v in subs:
        t = PCT.get(k) or FLAT[k]
        shown = round(v * 100) if k in PCT else v
        substats.append({"type": t, "value": shown, "rolls": 1})
        augmented[t] += shown
    main_type = PCT.get(key) or FLAT[key]
    d = {
        "id": f"uuid-{_counter[0]}",
        "gear": gear, "rank": "Epic", "set": set_name, "enhance": 15, "level": 85,
        "main": {"type": main_type, "value": round(value * 100) if key in PCT else value},
        "substats": substats, "augmentedStats": augmented, "locked": False, "name": f"{gear} {_counter[0]}",
    }
    if scanned:
        d["ingameId"] = str(ingame_id if ingame_id is not None else 900000 + _counter[0])
        d["ingameEquippedId"] = str(worn_by_unit) if worn_by_unit is not None else "0"
        d["op"] = op
    if storage:
        d["storage"] = True
    if assigned_to:
        d["equippedById"], d["equippedByName"] = assigned_to
    return d


RUELE = ("hero-ruele", "Ruele of Light")
TAMA = ("hero-tama", "Tamarinne")
KISE = ("hero-kise", "Kise")
UNIT = {RUELE: 1001, TAMA: 1002, KISE: 1003}


def build() -> dict:
    _counter[0] = 0
    items = []
    # Ruele: weapon already on; helmet from the inventory; armor taken from Tamarinne;
    # necklace in storage; ring entered by hand (no in-game ID); boots: nothing assigned.
    items.append(item("Weapon", [("speed", 10), ("cri", 0.08)], worn_by_unit=1001, assigned_to=RUELE))
    items.append(item("Helmet", [("speed", 18), ("max_hp_rate", 0.10)], ingame_id=500, assigned_to=RUELE))
    items.append(item("Armor", [("def_rate", 0.20), ("speed", 4)], ingame_id=600, worn_by_unit=1002, assigned_to=RUELE))
    items.append(item("Necklace", [("speed", 8)], storage=True, assigned_to=RUELE))
    items.append(item("Ring", [("speed", 9)], scanned=False, assigned_to=RUELE))
    # Tamarinne still wears four of her pieces, so unit 1002 maps to her by vote.
    for gear in ("Weapon", "Helmet", "Necklace", "Ring"):
        items.append(item(gear, [("acc", 0.12), ("max_hp", 300)], worn_by_unit=1002, assigned_to=TAMA))
    # Kise: everything already on.
    for gear in ("Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"):
        items.append(item(gear, [("att_rate", 0.15), ("cri_dmg", 0.12)], worn_by_unit=1003, assigned_to=KISE))
    # Unassigned helmets that sit around Ruele's helmet (ingame 500) in the list.
    items.append(item("Helmet", [("speed", 20)], ingame_id=400))  # more speed -> above it
    items.append(item("Helmet", [("speed", 18)], ingame_id=700))  # same speed, newer id -> above it
    items.append(item("Helmet", [("speed", 18)], ingame_id=300))  # same speed, older id -> below it
    items.append(item("Helmet", [("max_hp_rate", 0.30)], ingame_id=800))  # more hp% -> above it on hp% sort
    items.append(item("Helmet", [("speed", 25)], ingame_id=450, storage=True))  # storage: not in the list
    heroes = [
        {"id": RUELE[0], "name": RUELE[1], "stars": 6, "attribute": "light", "role": "manauser",
         "atk": 1200, "hp": 20000, "def": 2800, "spd": 250, "cr": 15, "cd": 150, "eff": 0, "res": 30,
         "equipment": {}},
        {"id": TAMA[0], "name": TAMA[1], "stars": 6, "equipment": {}},
        {"id": KISE[0], "name": KISE[1], "stars": 6, "equipment": {}},
        {"id": "hero-empty", "name": "Bellona", "stars": 5, "equipment": {}},
    ]
    return {"heroes": heroes, "items": items}


if __name__ == "__main__":
    out = Path(__file__).with_name("fixtures") / "sample_save.json"
    out.write_text(json.dumps(build(), indent=1))
    print(out)
