"""Raw decoder responses shaped like the ones Fribbels' importer gets back."""

from __future__ import annotations

TYPE_BY_GEAR = {"Weapon": "weapon", "Helmet": "helm", "Armor": "armor", "Necklace": "neck", "Ring": "ring", "Boots": "boot"}


def raw_item(item: dict, owner=None) -> dict:
    """Raw game item for one item of tests/sample_save.py (Epic speed set)."""
    return {"id": int(item["ingameId"]), "p": int(owner) if owner else 0, "f": "set_speed", "g": 5,
            "type": TYPE_BY_GEAR[item["gear"]], "op": item["op"], "mainStatValue": item["op"][0][1],
            "level": 85, "name": item["name"]}


UNITS = [
    {"id": 1001, "name": "Ruele of Light", "g": 6, "z": 6},
    {"id": 1002, "name": "Tamarinne", "g": 6, "z": 6},
    {"id": 1003, "name": "Kise", "g": 6, "z": 6},
    {"id": 2002, "name": "Aki", "g": 6, "z": 6},
    {"id": 2001, "name": "Aki", "g": 5, "z": 3},
]


def response_for(save: dict, moved: dict | None = None, extra_items=(), units=UNITS) -> dict:
    """Decoder response for the game state in `save`, with optional {ingameId: new owner} moves."""
    moved = moved or {}
    data = []
    for item in save["items"]:
        if not item.get("ingameId") or item.get("storage"):
            continue
        owner = moved.get(item["ingameId"], item.get("ingameEquippedId"))
        data.append(raw_item(item, owner if owner not in (None, "0") else None))
    data.extend(extra_items)
    data.append({"id": 77, "code": "artifact"})  # no set: not gear, must be skipped
    return {"status": "SUCCESS", "data": data, "units": [units, units[:1]]}
