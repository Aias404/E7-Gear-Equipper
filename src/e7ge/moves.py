"""Moving a build from one optimizer hero to another (e.g. Peira's planned gear to Moro).

A move remembers exactly which items it moves (the source's build at the time) and which
items it pushes off the target (the target's old build). It is applied on top of the
optimizer save wherever the app reads it, and written into Fribbels by exporting a save.
Once Fribbels' own save already has the items on the target, the move is done and dropped.
"""

from __future__ import annotations

import copy
import time
import uuid
from dataclasses import replace

from e7ge.save import Hero, Save
from e7ge.stats import GEAR_SLOTS


# --- heroes created in this app, written into Fribbels by the export ---

def new_hero(name: str, info: dict, unit_id: str | None = None, known_ids=()) -> dict:
    """A hero the way Fribbels' 'Add New Hero' makes one; Fribbels fills in the rest when it loads.

    `known_ids` are the optimizer heroes with this name that exist already: a later one with
    the same name is this hero, added in Fribbels by hand (see `adopt_fribbels_copies`).
    """
    return {"id": str(uuid.uuid4()), "name": name, "unitId": unit_id, "at": time.time(),
            "knownIds": list(known_ids),
            "raw": {"id": None, "name": name, "rarity": info.get("rarity"), "attribute": info.get("attribute"),
                    "role": info.get("role"), "stars": 6, "equipment": {}, "builds": []}}


def valid_created(save: Save | None, created: list) -> list:
    """Created heroes Fribbels doesn't have yet (once its save has the ID, Fribbels has it)."""
    have = {h.id for h in save.heroes} if save else set()
    return [c for c in created if c.get("id") and c["id"] not in have]


def adopt_fribbels_copies(save: Save | None, created: list, moves: list, links: dict):
    """Created heroes that Fribbels got another way become the hero Fribbels has.

    If the user adds the hero in Fribbels before exporting, Fribbels has it under its own ID.
    Exporting ours too would make a second copy, so the moves and the link go to Fribbels'
    hero and ours is dropped. Returns (created, moves, links).
    """
    if not save or not created:
        return created, moves, links
    created, moves, links = list(created), [dict(m) for m in moves], dict(links)
    taken = set()
    for c in list(created):
        if "knownIds" not in c or c["id"] in {h.id for h in save.heroes}:
            continue  # made before this check existed, or Fribbels already has ours
        known = set(c["knownIds"])
        unit = c.get("unitId")
        found = [h for h in save.heroes if h.name == c["name"] and h.id not in known and h.id not in taken
                 and not (links.get(h.id) and links[h.id] != unit)]  # not linked to another game hero
        if not found:
            continue
        hero = found[-1]  # the newest one
        taken.add(hero.id)
        created.remove(c)
        if c["id"] in links:
            links.pop(c["id"])
        if unit:
            for h, u in list(links.items()):
                if u == unit:
                    links[h] = ""
            links[hero.id] = unit
        for m in moves:
            if m["sourceHeroId"] == c["id"]:
                m["sourceHeroId"], m["sourceName"] = hero.id, hero.name
            if m["targetHeroId"] == c["id"]:
                m["targetHeroId"], m["targetName"] = hero.id, hero.name
                m["replacedIds"] = [i for i in _assigned(save, hero.id) if i not in m["itemIds"]]
    return created, moves, links


def reconcile(save: Save | None, settings: dict) -> bool:
    """Bring the moves and created heroes up to date with Fribbels' save. True if anything changed."""
    if save is None or not (settings.get("moves") or settings.get("createdHeroes")):
        return False
    before = (settings.get("createdHeroes") or [], settings.get("moves") or [], settings.get("links") or {})
    created, mv, links = adopt_fribbels_copies(save, *before)
    created = valid_created(save, created)
    mv = valid_moves(add_created(save, created), mv)
    if (created, mv, links) == before:
        return False
    settings["createdHeroes"], settings["moves"], settings["links"] = created, mv, links
    return True


def add_created(save: Save, created: list) -> Save:
    if not created:
        return save
    extra = []
    for c in created:
        raw = dict(c["raw"], id=c["id"])
        hero = Hero.from_json(raw)
        hero.raw = raw
        extra.append(hero)
    return Save(path=save.path, heroes=list(save.heroes) + extra, items=save.items)


def _assigned(save: Save, hero_id: str) -> list:
    return [i.id for i in save.items if i.id and i.equipped_by_id == hero_id]


def _hero(save: Save, hero_id: str):
    return next((h for h in save.heroes if h.id == hero_id), None)


def make_move(save: Save, moves: list, from_hero_id: str, to_hero_id: str) -> list:
    """Move the build that `from_hero_id` shows now (after earlier moves) to `to_hero_id`."""
    if _hero(save, to_hero_id) is None:
        raise ValueError("That hero isn't in your Fribbels optimizer. Add it on Fribbels' Heroes tab first.")
    moves = [dict(m) for m in moves]
    incoming = next((m for m in moves if m["targetHeroId"] == from_hero_id), None)
    source_id = incoming["sourceHeroId"] if incoming else from_hero_id
    item_ids = incoming["itemIds"] if incoming else _assigned(save, from_hero_id)
    if not item_ids:
        raise ValueError("This hero has no optimizer build to move.")
    if any(m["sourceHeroId"] == from_hero_id for m in moves) and not incoming:
        raise ValueError("This hero's build was already moved away.")
    # Drop the old version of this move, and any other move into the new target.
    moves = [m for m in moves if m is not incoming and m["targetHeroId"] != to_hero_id]
    if to_hero_id == source_id:
        return moves  # moved back home: that is an undo
    replaced = [i for i in _assigned(save, to_hero_id) if i not in item_ids]
    moves.append({
        "sourceHeroId": source_id, "sourceName": _hero(save, source_id).name,
        "targetHeroId": to_hero_id, "targetName": _hero(save, to_hero_id).name,
        "itemIds": list(item_ids), "replacedIds": replaced, "at": time.time(),
    })
    return moves


def undo_move(moves: list, hero_id: str) -> list:
    """Undo the move that took this hero's build away or gave it this build."""
    return [m for m in moves if hero_id not in (m["sourceHeroId"], m["targetHeroId"])]


def valid_moves(save: Save, moves: list) -> list:
    """Moves that still apply: both heroes exist and Fribbels doesn't have it yet."""
    hero_ids = {h.id for h in save.heroes}
    by_id = {i.id: i for i in save.items}
    keep = []
    for m in moves:
        if m.get("sourceHeroId") not in hero_ids or m.get("targetHeroId") not in hero_ids:
            continue
        moved = [by_id[i] for i in m.get("itemIds", []) if i in by_id]
        if not moved:
            continue
        done = all(i.equipped_by_id == m["targetHeroId"] for i in moved) and not any(
            by_id[i].equipped_by_id == m["targetHeroId"] for i in m.get("replacedIds", []) if i in by_id)
        if not done:
            keep.append(m)
    return keep


def _assignments(save: Save, moves: list) -> dict:
    """item id -> (hero id or None, hero name or None) for every item a move changes."""
    names = {h.id: h.name for h in save.heroes}
    changes = {}
    current = {i.id: i.equipped_by_id for i in save.items}
    for m in moves:
        for i in m.get("replacedIds", []):
            if current.get(i) == m["targetHeroId"]:
                changes[i] = (None, None)
    for m in moves:
        for i in m.get("itemIds", []):
            changes[i] = (m["targetHeroId"], names.get(m["targetHeroId"]))
    return changes


def apply_moves(save: Save, moves: list) -> Save:
    if not moves:
        return save
    changes = _assignments(save, moves)
    items = []
    for item in save.items:
        if item.id in changes:
            hid, name = changes[item.id]
            item = replace(item, equipped_by_id=hid, equipped_by_name=name)
        items.append(item)
    touched = {m["sourceHeroId"] for m in moves} | {m["targetHeroId"] for m in moves}
    heroes = [replace(h, equipment={}) if h.id in touched else h for h in save.heroes]
    return Save(path=save.path, heroes=heroes, items=items)


# What the game can change on an existing item: reforging raises every value, a substat change
# swaps one stat for another (marked "modified"), enhancing adds rolls. Fribbels recomputes the
# rest on Load (augmentedStats, reforgedStats, allowedMods, reforgeable, upgradeable, WSS), and
# reads each hero's equipment back from the items by ID.
SCANNED_FIELDS = ("main", "substats", "rank", "set", "gear", "level", "enhance", "name", "op")


def _fresh_stats(raw: dict, fresh: dict | None) -> dict:
    """The item with the stats it has in game now (from the latest scan), where the scan has it."""
    if not fresh:
        return raw
    for key in SCANNED_FIELDS:
        if key in fresh and fresh[key] not in (None, ""):
            raw[key] = copy.deepcopy(fresh[key])
    return raw


def export_fribbels_save(save: Save, moves: list, scan: dict | None = None) -> dict:
    """The optimizer save as Fribbels writes it, with the moves applied, ready to Load in Fribbels.
    With a scan, every item it has (by in-game ID) gets its current stats, so reforges and
    substat changes made in game since Fribbels' last import go into Fribbels too."""
    changes = _assignments(save, moves)
    scanned = {str(d["ingameId"]): d for d in (scan or {}).get("items") or []
               if isinstance(d, dict) and d.get("ingameId")}
    items = []
    by_id = {}
    for item in save.items:
        raw = copy.deepcopy(item.raw) if item.raw else {}
        if item.ingame_id:
            _fresh_stats(raw, scanned.get(str(item.ingame_id)))
        if item.id in changes:
            hid, name = changes[item.id]
            raw["equippedById"], raw["equippedByName"] = hid, name
        items.append(raw)
        by_id[item.id] = raw
    touched = {m["sourceHeroId"] for m in moves} | {m["targetHeroId"] for m in moves}
    heroes = []
    for hero in save.heroes:
        raw = copy.deepcopy(hero.raw) if hero.raw else {"id": hero.id, "name": hero.name}
        if hero.id in touched:
            equipment = {}
            for item in items:
                if item.get("equippedById") == hero.id and item.get("gear") in GEAR_SLOTS:
                    equipment[item["gear"]] = item
            raw["equipment"] = equipment
        elif isinstance(raw.get("equipment"), dict):
            raw["equipment"] = {slot: by_id.get(str((it or {}).get("id")), it) if isinstance(it, dict) else it
                                for slot, it in raw["equipment"].items()}
        heroes.append(raw)
    return {"heroes": heroes, "items": items}


def describe(moves: list) -> dict:
    """hero id -> {'movedTo': name} / {'movedFrom': name} for the UI."""
    out: dict = {}
    for m in moves:
        out.setdefault(m["sourceHeroId"], {})["movedTo"] = m["targetName"]
        out.setdefault(m["targetHeroId"], {})["movedFrom"] = m["sourceName"]
    return out

