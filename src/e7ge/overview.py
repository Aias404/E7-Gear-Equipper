"""Builds the per-hero view: what each hero should wear, and where to find each piece."""

from __future__ import annotations

from collections import Counter, defaultdict

from e7ge.locator import Locator
from e7ge.save import Hero, Item, Save
from e7ge.stats import GEAR_SLOTS, format_stat, set_label, stat_label

# Status of one slot, from the game's point of view (as of the last scan).
EQUIPPED = "equipped"  # the hero already wears it in game
ON_OTHER_HERO = "on_other_hero"  # another hero wears it in game
IN_INVENTORY = "in_inventory"  # nobody wears it in game
IN_STORAGE = "in_storage"
NOT_SCANNED = "not_scanned"  # no in-game ID: entered by hand / OCR, or scanned without gear
EMPTY = "empty"  # the optimizer assigned nothing to this slot


def build_unit_names(save: Save) -> dict[str, str]:
    """Map in-game unit IDs to hero names.

    The save doesn't store a hero's in-game ID. Right after an import every item's in-game
    wearer and optimizer hero agree, so a vote over the items still in that state recovers
    the mapping even after some gear was moved around in the optimizer.
    """
    votes: dict[str, Counter] = defaultdict(Counter)
    for item in save.items:
        if item.ingame_equipped_id and item.equipped_by_name:
            votes[item.ingame_equipped_id][item.equipped_by_name] += 1
    return {unit: c.most_common(1)[0][0] for unit, c in votes.items()}


def item_summary(item: Item) -> dict:
    main = item.main or {}
    return {
        "id": item.id,
        "ingameId": item.ingame_id,
        "gear": item.gear,
        "set": set_label(item.set),
        "setKey": item.set,
        "rank": item.rank,
        "level": item.level,
        "enhance": item.enhance,
        "name": item.name,
        "main": format_stat(main.get("type", ""), main.get("value")) if main.get("type") else "",
        "substats": [{"type": s["type"], "text": format_stat(s["type"], s.get("value"))}
                     for s in item.substats if s.get("type")],
        "locked": item.locked,
    }


def _slot_entry(slot: str, hero: Hero, item: Item | None, locator: Locator, unit_names: dict[str, str],
                hero_unit_id: str | None) -> dict:
    entry = {"slot": slot, "item": None, "status": EMPTY, "currentOwner": None, "location": None}
    if item is None:
        return entry
    entry["item"] = item_summary(item)

    if not item.ingame_id:
        entry["status"] = NOT_SCANNED
    elif item.storage:
        entry["status"] = IN_STORAGE
    elif item.ingame_equipped_id is None:
        entry["status"] = IN_INVENTORY
    elif hero_unit_id is not None and item.ingame_equipped_id == hero_unit_id:
        entry["status"] = EQUIPPED
    elif hero_unit_id is None and unit_names.get(item.ingame_equipped_id) == hero.name:
        entry["status"] = EQUIPPED
    else:
        entry["status"] = ON_OTHER_HERO
        entry["currentOwner"] = unit_names.get(item.ingame_equipped_id) or f"unit #{item.ingame_equipped_id}"

    location = locator.locate(item)
    if location is not None:
        entry["location"] = {
            "sortBy": location.substat,
            "sortByLabel": stat_label(location.substat),
            "index": location.index,
            "total": location.total,
        }
    return entry


def build_overview(save: Save) -> dict:
    locator = Locator(save.items)
    unit_names = build_unit_names(save)
    name_to_unit = {}
    for unit, name in unit_names.items():
        name_to_unit.setdefault(name, unit)

    by_hero: dict[str, dict[str, Item]] = defaultdict(dict)
    items_by_id = {i.id: i for i in save.items if i.id}
    for item in save.items:
        if item.equipped_by_id and item.gear in GEAR_SLOTS:
            by_hero[item.equipped_by_id][item.gear] = item

    heroes = []
    for hero in save.heroes:
        assigned = dict(by_hero.get(hero.id, {}))
        # Fall back to the copy stored on the hero for slots the item list doesn't cover.
        for slot, stored in hero.equipment.items():
            if slot not in assigned:
                if str(stored.get("id") or "") not in items_by_id:
                    assigned[slot] = Item.from_json(stored)
        unit_id = name_to_unit.get(hero.name)
        slots = [_slot_entry(s, hero, assigned.get(s), locator, unit_names, unit_id) for s in GEAR_SLOTS]
        counts = Counter(s["status"] for s in slots)
        heroes.append({
            "id": hero.id,
            "name": hero.name,
            "stars": hero.stars,
            "rarity": hero.rarity,
            "attribute": hero.attribute,
            "role": hero.role,
            "stats": hero.stats,
            "slots": slots,
            "toEquip": sum(counts[s] for s in (ON_OTHER_HERO, IN_INVENTORY, IN_STORAGE, NOT_SCANNED)),
            "equipped": counts[EQUIPPED],
            "assigned": sum(1 for s in slots if s["status"] != EMPTY),
        })

    scanned = sum(1 for i in save.items if i.ingame_id)
    return {
        "savePath": str(save.path) if save.path else None,
        "heroCount": len(heroes),
        "itemCount": len(save.items),
        "scannedItemCount": scanned,
        "heroes": heroes,
    }
