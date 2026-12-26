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
from collections import defaultdict
from dataclasses import replace

from e7ge.save import Hero, Item, Save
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


def adopt_fribbels_copies(save: Save | None, created: list, moves: list, links: dict, adopted: dict | None = None):
    """Created heroes that Fribbels got another way become the hero Fribbels has.

    If the user adds the hero in Fribbels before exporting, Fribbels has it under its own ID.
    Exporting ours too would make a second copy, so the moves and the link go to Fribbels'
    hero and ours is dropped. Returns (created, moves, links); `adopted` gets our ID -> Fribbels' ID.
    """
    if not save or not created:
        return created, moves, links
    created, moves, links = list(created), [dict(m) for m in moves], dict(links)
    taken = set()
    for c in list(created):
        if "knownIds" not in c or c["id"] in {h.id for h in save.heroes}:
            continue  # made before this check existed, or Fribbels already has ours
        known = set(c["knownIds"])
        unit = links.get(c["id"], c.get("unitId"))  # the link: the copies may have swapped builds since
        found = [h for h in save.heroes if h.name == c["name"] and h.id not in known and h.id not in taken
                 and not (links.get(h.id) and links[h.id] != unit)]  # not linked to another game hero
        if not found:
            continue
        hero = found[-1]  # the newest one
        taken.add(hero.id)
        created.remove(c)
        if adopted is not None:
            adopted[c["id"]] = hero.id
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
    from e7ge import setups
    ours = ("createdHeroes", "removedHeroes", "moves", "keeps", "setups", "builds", "heroOrder")
    if save is None or not any(settings.get(k) for k in ours):
        return False
    before = (settings.get("createdHeroes") or [], settings.get("moves") or [], settings.get("links") or {})
    old = (settings.get("keeps") or [], settings.get("setups") or {}, settings.get("builds") or {}, settings.get("heroOrder") or [])
    adopted: dict = {}
    created, mv, links = adopt_fribbels_copies(save, *before, adopted)
    created = valid_created(save, created)
    keeps = [{**k, "heroId": adopted.get(k.get("heroId"), k.get("heroId"))} for k in old[0]]
    by_hero = {n: {adopted.get(h, h): v for h, v in d.items()} for n, d in (("setups", old[1]), ("builds", old[2]))}
    removed = settings.get("removedHeroes") or []
    left = [h for h in removed if any(h == s.id for s in save.heroes)]  # the rest is gone in Fribbels too
    full = own_heroes(save, {"createdHeroes": created, "removedHeroes": left})
    mv, keeps = active(full, mv, keeps)
    order = [adopted.get(h, h) for h in old[3]]
    if setups.ranked(full.heroes, order) == full.heroes:
        order = []  # Fribbels has it
    new = (keeps, *setups.valid(full, by_hero), order)
    if (created, mv, links) == before and new == old and left == removed:
        return False
    settings["removedHeroes"] = left
    settings["createdHeroes"], settings["moves"], settings["links"] = created, mv, links
    settings["keeps"], settings["setups"], settings["builds"], settings["heroOrder"] = new
    follow_mods(settings, adopted)
    return True


def remove_hero(save: Save, settings: dict, hero_id: str, unit_id: str | None) -> None:
    """Take a hero off the plan, with everything planned for it in this app. One of Fribbels' (`save`) is only left
    out (`own_heroes`), so it can come back; `unit_id`: the hero in the game it is now, which it is again then."""
    created = settings.get("createdHeroes") or []
    ours, his = any(c["id"] == hero_id for c in created), _hero(save, hero_id)
    if not ours and (his is None or hero_id in (settings.get("removedHeroes") or [])):
        raise ValueError("That hero isn't in your plan.")
    plan = planned(own_heroes(save, settings), settings)
    given = [m["targetHeroId"] for m in settings.get("moves") or [] if m["sourceHeroId"] == hero_id]
    settings["createdHeroes"] = [c for c in created if c["id"] != hero_id]
    settings["moves"] = undo_move(settings.get("moves") or [], hero_id)
    settings["keeps"] = undo_keep(settings.get("keeps") or [], hero_id)
    for name in ("setups", "builds"):
        (settings.get(name) or {}).pop(hero_id, None)
    if unit_id and unit_id not in settings.setdefault("hiddenUnits", []):
        settings["hiddenUnits"].append(unit_id)  # off the Heroes tab too, until it's in the plan again
    if ours:
        (settings.get("links") or {}).pop(hero_id, None)
        return
    settings["removedHeroes"] = [*(settings.get("removedHeroes") or []), hero_id]
    if unit_id:
        settings.setdefault("links", {})[hero_id] = unit_id
    full = own_heroes(save, settings)
    for target in given:  # the hero its build was moved to keeps it
        gear = {i.gear: i.raw for i in plan.items if i.equipped_by_id == target and i.ingame_id}
        now = {i.ingame_id for i in planned(full, settings).items if i.equipped_by_id == target}
        if not {str(d["ingameId"]) for d in gear.values()} <= now:
            add_keep(full, settings, target, gear)


def own_heroes(save: Save, settings: dict) -> Save:
    """`save` with the heroes added in this app and without the ones removed here, whose gear is free."""
    created = valid_created(save, settings.get("createdHeroes") or [])
    removed = {h.id for h in save.heroes} & set(settings.get("removedHeroes") or [])
    if removed:
        free = {"equippedById": None, "equippedByName": None}
        save = Save(path=save.path, heroes=[h for h in save.heroes if h.id not in removed],
                    items=[replace(i, equipped_by_id=None, equipped_by_name=None, raw={**i.raw, **free})
                           if i.equipped_by_id in removed else i for i in save.items])
    return add_created(save, created)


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


def valid_moves(save: Save, moves: list, keeps: list = ()) -> list:
    """Moves that still apply: both heroes exist and Fribbels doesn't have it yet. Pieces a keep
    decides (kept by a hero, or in a slot the target keeps) are left out of that check, since the
    export writes the keep there instead of the move."""
    hero_ids = {h.id for h in save.heroes}
    by_id = {i.id: i for i in save.items}
    kept_ingame = {g for k in keeps for g in (k.get("slots") or {}).values()}
    kept_slots = {(k.get("heroId"), s) for k in keeps for s in (k.get("slots") or {})}

    def decided_by_keep(item, target):
        return (item.ingame_id is not None and item.ingame_id in kept_ingame) or (target, item.gear) in kept_slots
    keep = []
    for m in moves:
        if m.get("sourceHeroId") not in hero_ids or m.get("targetHeroId") not in hero_ids:
            continue
        moved = [by_id[i] for i in m.get("itemIds", []) if i in by_id]
        if not moved:
            continue
        target = m["targetHeroId"]
        # A moved piece in a slot the target keeps is done once the source no longer plans it; a piece
        # kept by some hero is the keep's to decide.
        done = all(i.equipped_by_id == target if not decided_by_keep(i, target)
                   else i.ingame_id in kept_ingame or i.equipped_by_id != m["sourceHeroId"] for i in moved) and not any(
            by_id[i].equipped_by_id == target for i in m.get("replacedIds", [])
            if i in by_id and not decided_by_keep(by_id[i], target))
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
    heroes = [replace(h, equipment={}, stats={}) if h.id in touched else h for h in save.heroes]
    return Save(path=save.path, heroes=heroes, items=items)


# --- builds kept from the game (Henwei 2026-12-14) ---
# "When I change something manually in game but it hasn't changed in Fribbels, the app wants to put
# the Fribbels build back." Keeping a slot makes the piece the hero wears in game its planned piece:
# the optimizer's piece for that slot drops off the plan, and a kept piece another optimizer hero had
# planned leaves that hero's plan (an item belongs to one hero in Fribbels). The export writes it all
# into Fribbels; once Fribbels' save has it, the keep is done and dropped, like a move.
#
# A keep: {"heroId", "heroName", "slots": {slot: in-game item ID}, "items": {in-game ID: scanned item
# (only for gear Fribbels doesn't have yet, so the export can add it)}, "from": {slot: hero name}, "at"}.

def new_item_id(ingame_id: str) -> str:
    """Fribbels' ID for a kept piece it doesn't have yet: the same one on every export."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"e7ge-item:{ingame_id}"))


def make_keep(save: Save, keeps: list, hero_id: str, worn: dict, slots=None) -> list:
    """Keep what the hero wears in game (`worn`: slot -> scanned item dict; or the build chosen on the
    Optimize page) in `slots` (None = all worn slots) as its build. `save` is the save as the app shows it (moves applied)."""
    hero = _hero(save, hero_id)
    if hero is None:
        raise ValueError("That hero isn't in your Fribbels optimizer.")
    slots = [s for s in (slots or GEAR_SLOTS) if s in GEAR_SLOTS and worn.get(s) and worn[s].get("ingameId")]
    if not slots:
        raise ValueError("This hero wears nothing in game to keep in those slots.")
    by_ingame = {i.ingame_id: i for i in save.items if i.ingame_id}
    names = {h.id: h.name for h in save.heroes}
    keeps = [_copy(k) for k in keeps]
    entry = next((k for k in keeps if k["heroId"] == hero_id), None)
    if entry is None:
        entry = {"heroId": hero_id, "heroName": hero.name, "slots": {}, "items": {}, "from": {}}
        keeps.append(entry)
    entry["at"] = time.time()
    changed = False
    for slot in slots:
        gid = str(worn[slot]["ingameId"])
        for other in keeps:  # an item is kept by one hero: the latest keep wins
            if other is not entry:
                for s, g in list(other["slots"].items()):
                    if g == gid:
                        _drop_slot(other, s)
                        changed = True
        if by_ingame.get(gid) is not None and by_ingame[gid].equipped_by_id == hero_id:
            if slot in entry["slots"]:  # Fribbels' own piece is worn again: the keep there goes
                _drop_slot(entry, slot)
                changed = True
            continue  # already its planned piece
        changed = True
        _drop_slot(entry, slot)
        entry["slots"][slot] = gid
        known = by_ingame.get(gid)
        if known is None:
            entry["items"][gid] = copy.deepcopy(worn[slot])
        elif known.equipped_by_id and known.equipped_by_id != hero_id and known.equipped_by_id in names:
            entry["from"][slot] = names[known.equipped_by_id]
    keeps = [k for k in keeps if k["slots"]]
    if not changed:
        raise ValueError("The gear this hero wears there is already its planned gear.")
    return keeps


def keep_worn(plan: Save, hero: dict, worn: list) -> dict | None:
    """The keep that plans what a hero new to the plan wears in game (`worn`: scanned items), except what `plan`
    (see `planned`) has on other heroes already. None when nothing is left."""
    taken = {i.ingame_id for i in plan.items if i.equipped_by_id}
    known = {i.ingame_id for i in plan.items}
    free = {d["gear"]: d for d in worn if str(d.get("ingameId")) not in taken and d.get("gear") in GEAR_SLOTS}
    return {"heroId": hero["id"], "heroName": hero["name"], "slots": {s: str(d["ingameId"]) for s, d in free.items()},
            "items": {g: copy.deepcopy(d) for d in free.values() if (g := str(d["ingameId"])) not in known},
            "from": {}, "at": time.time()} if free else None


def _copy(entry: dict) -> dict:
    """A keep whose slots can be changed (`_drop_slot`) without touching the original; the items are shared."""
    return {**entry, **{k: dict(entry[k]) for k in ("slots", "items", "from") if k in entry}}


def _drop_slot(entry: dict, slot: str) -> None:
    gid = entry["slots"].pop(slot, None)
    entry.get("from", {}).pop(slot, None)
    if gid is not None and gid not in entry["slots"].values():
        entry.get("items", {}).pop(gid, None)


def undo_keep(keeps: list, hero_id: str, slot: str | None = None) -> list:
    """Back to the optimizer's piece in `slot` (None = every kept slot of the hero)."""
    out = []
    for k in keeps:
        k = _copy(k)
        if k["heroId"] == hero_id:
            for s in [slot] if slot else list(k["slots"]):
                _drop_slot(k, s)
        if k["slots"]:
            out.append(k)
    return out


def active(save: Save, moves: list, keeps: list) -> tuple[list, list]:
    """The moves and keeps that still apply to `save` (Fribbels' save plus created heroes). Keeps are
    checked against the plan as the app shows it (moves applied): a keep on a move's target replaces
    the moved piece, not the piece Fribbels has there."""
    mv = valid_moves(save, moves, keeps)
    return mv, valid_keeps(apply_moves(save, mv), keeps)


def planned(full: Save, settings: dict) -> Save:
    """The plan as the app shows it: `full` (see `active`) with the settings' moves and keeps applied."""
    mv, keeps = active(full, settings.get("moves") or [], settings.get("keeps") or [])
    return apply_keeps(apply_moves(full, mv), keeps)


def add_keep(full: Save, settings: dict, hero_id: str, worn: dict, slots=None) -> None:
    """`make_keep` on the plan as it is now, written into `settings`. The moves go with it: a keep that is dropped
    because its move is done only fits without that move."""
    settings["moves"], keeps = active(full, settings.get("moves") or [], settings.get("keeps") or [])
    settings["keeps"] = make_keep(apply_moves(full, settings["moves"]), keeps, hero_id, worn, slots)


def follow_mods(settings: dict, heroes: dict) -> None:
    """The substat modifications planned for a hero's build go with it (old hero ID -> new)."""
    for m in (settings.get("mods") or {}).values():
        m["heroId"] = heroes.get(m.get("heroId"), m.get("heroId"))


def valid_mods(plan: Save, scan: dict | None, mods: dict) -> dict:
    """The planned substat modifications (in-game item ID -> {heroId, from, to}) that still apply: the piece is planned
    for that hero in `plan` (see `planned`), and the gear load doesn't show the substat changed yet. `from` = `to` is a
    substat rolled again for a higher value than `was`."""
    owner = {i.ingame_id: i.equipped_by_id for i in plan.items if i.ingame_id in mods}
    subs = {i.ingame_id: i.substats for i in plan.items if i.ingame_id in mods}
    subs |= {str(d["ingameId"]): d.get("substats") or [] for d in (scan or {}).get("items") or []
             if isinstance(d, dict) and str(d.get("ingameId")) in mods}

    def to_do(m, substats):
        have = {s.get("type"): s for s in substats}
        if m["from"] != m["to"]:
            return m["from"] in have and m["to"] not in have
        # shortcut: reforging gear that was modified before also changes the value, so its note goes too early
        return (s := have.get(m["to"])) is not None and not (s.get("modified") and s.get("value") != m.get("was"))
    return {g: m for g, m in mods.items() if m.get("heroId") and owner.get(g) == m["heroId"] and to_do(m, subs[g])}


def valid_keeps(save: Save, keeps: list) -> list:
    """Keeps that still apply: the hero exists and the plan in `save` (moves applied, see `active`)
    doesn't have the piece on it yet."""
    hero_ids = {h.id for h in save.heroes}
    by_ingame = {i.ingame_id: i for i in save.items if i.ingame_id}
    planned = defaultdict(set)  # (hero id, slot) -> item ids
    for i in save.items:
        if i.equipped_by_id:
            planned[(i.equipped_by_id, i.gear)].add(i.id)
    out = []
    for k in keeps:
        if k.get("heroId") not in hero_ids or not isinstance(k.get("slots"), dict):
            continue
        k = _copy(k)
        for slot, gid in list(k["slots"].items()):
            item = by_ingame.get(gid)
            if item is None and gid not in (k.get("items") or {}):
                _drop_slot(k, slot)  # gone from the save and nothing kept to add: nothing to do
            elif item is not None and planned[(k["heroId"], slot)] == {item.id}:
                _drop_slot(k, slot)  # Fribbels has it
        if k["slots"]:
            out.append(k)
    return out


def _keep_changes(save: Save, keeps: list) -> tuple[dict, list]:
    """(item id -> (hero id or None, hero name or None), new items as raw dicts) for the keeps,
    on top of the assignments in `save`."""
    names = {h.id: h.name for h in save.heroes}
    by_ingame = {i.ingame_id: i for i in save.items if i.ingame_id}
    owner = {i.id: i.equipped_by_id for i in save.items}
    by_plan = defaultdict(set)
    for i in save.items:
        if i.equipped_by_id:
            by_plan[(i.equipped_by_id, i.gear)].add(i.id)
    changes, new = {}, {}
    for k in sorted(keeps, key=lambda k: k.get("at") or 0):
        hid = k["heroId"]
        for slot, gid in k["slots"].items():
            item = by_ingame.get(gid)
            kid = item.id if item else new_item_id(gid)
            for iid in list(by_plan[(hid, slot)]):
                if iid != kid:
                    changes[iid] = (None, None)
                    by_plan[(hid, slot)].discard(iid)
                    owner[iid] = None
            if item is None:
                raw = (k.get("items") or {}).get(gid)
                if not raw:
                    continue
                for other in new.values():  # kept earlier by another hero: this keep wins
                    if other["ingameId"] == gid:
                        by_plan[(other["equippedById"], slot)].discard(kid)
                new[kid] = dict(copy.deepcopy(raw), id=kid, ingameId=gid, equippedById=hid, equippedByName=names.get(hid))
            else:
                if owner.get(kid) and owner[kid] != hid:
                    by_plan[(owner[kid], slot)].discard(kid)
                changes[kid] = (hid, names.get(hid))
            owner[kid] = hid
            by_plan[(hid, slot)].add(kid)
    return changes, [r for r in new.values() if r["equippedById"] and by_plan[(r["equippedById"], r.get("gear"))] >= {r["id"]}]


def _plan_heroes(save: Save, changes: dict) -> set:
    """Heroes whose plan the changes touch (old and new owners)."""
    before = {i.id: i.equipped_by_id for i in save.items}
    return {h for iid, (hid, _) in changes.items() for h in (before.get(iid), hid) if h}


def apply_keeps(save: Save, keeps: list) -> Save:
    """The save with the kept pieces planned on their heroes. Touched heroes lose Fribbels' stats,
    which were for the old build (Fribbels works them out again once the export is loaded)."""
    if not keeps:
        return save
    changes, new = _keep_changes(save, keeps)
    items = []
    for item in save.items:
        if item.id in changes:
            hid, name = changes[item.id]
            item = replace(item, equipped_by_id=hid, equipped_by_name=name)
        items.append(item)
    items += [Item.from_json(raw) for raw in new]
    touched = _plan_heroes(save, changes) | {r["equippedById"] for r in new}
    heroes = [replace(h, equipment={}, stats={}) if h.id in touched else h for h in save.heroes]
    return Save(path=save.path, heroes=heroes, items=items)


def describe_keeps(keeps: list) -> dict:
    """hero id -> {slot: name of the optimizer hero that had the piece planned, or None}, for the UI."""
    return {k["heroId"]: {s: (k.get("from") or {}).get(s) for s in k["slots"]} for k in keeps}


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
        if key in fresh and fresh[key] not in (None, "", 0):  # level 0: the scan doesn't know it, the save may
            raw[key] = copy.deepcopy(fresh[key])
    return raw


def current_gear(save: Save, scan: dict | None) -> tuple[Save, int]:
    """The gear Equip can put on, for the optimizer: `save` with every item's stats from the scan, plus the
    gear only the scan has. Also how many items were left out: not in the scan any more, or without an
    in-game ID."""
    scanned = {str(d["ingameId"]): d for d in (scan or {}).get("items") or []
               if isinstance(d, dict) and d.get("ingameId")}
    items = []
    for item in save.items:
        fresh = scanned.pop(item.ingame_id, None)
        if item.ingame_id is None or (scan and fresh is None):
            continue
        if fresh:
            raw = _fresh_stats(dict(item.raw, storage=fresh.get("storage")), fresh)
            item = replace(Item.from_json(raw), equipped_by_id=item.equipped_by_id, equipped_by_name=item.equipped_by_name)
        items.append(item)
    left_out = len(save.items) - len(items)
    items += [Item.from_json(dict(d, id=new_item_id(gid))) for gid, d in scanned.items()]
    return Save(path=save.path, heroes=save.heroes, items=items), left_out


def export_fribbels_save(save: Save, moves: list, scan: dict | None = None, keeps: list = ()) -> dict:
    """The optimizer save as Fribbels writes it, with the moves and kept builds applied, ready to Load
    in Fribbels. With a scan, every item it has (by in-game ID) gets its current stats, so reforges and
    substat changes made in game since Fribbels' last import go into Fribbels too."""
    changes = _assignments(save, moves)
    new_items = []
    if keeps:
        kept, new_items = _keep_changes(apply_moves(save, moves), keeps)
        changes.update(kept)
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
    for raw in new_items:  # kept pieces Fribbels doesn't have yet
        raw = _fresh_stats(copy.deepcopy(raw), scanned.get(str(raw["ingameId"])))
        raw.setdefault("locked", False)
        items.append(raw)
    touched = ({m["sourceHeroId"] for m in moves} | {m["targetHeroId"] for m in moves}
               | _plan_heroes(save, changes) | {r["equippedById"] for r in new_items})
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

