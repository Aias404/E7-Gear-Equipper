"""Builds the hero list: what each hero wears now, what the optimizer wants, and where to find it.

Sources:
- scan: the app's own scan (current gear per in-game hero; every duplicate hero kept), optional.
- save: a Fribbels optimizer save (the target builds), optional.
- settings: nicknames per in-game hero and manual links optimizer hero -> in-game hero.

With a scan, every scanned hero is listed and linked to its optimizer hero (manual link, else
the only scanned hero with that name, else a vote over the optimizer's own import data).
Without a scan, the optimizer save alone is used, like before.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from e7ge import gamedata, gearscore, moves as build_moves, setups
from e7ge.locator import Locator
from e7ge.save import Hero, Item, Save
from e7ge.stats import REFORGE_GAIN, GEAR_SLOTS, format_stat, set_label, stat_label

EQUIPPED = "equipped"  # the hero already wears it in game
ON_OTHER_HERO = "on_other_hero"
IN_INVENTORY = "in_inventory"
IN_STORAGE = "in_storage"
NOT_SCANNED = "not_scanned"  # no in-game ID
MISSING = "missing"  # has an in-game ID but wasn't in the latest scan (sold, extracted, in storage)
EMPTY = "empty"  # the optimizer assigned nothing (or the hero has no optimizer build)
TODO_STATUSES = (ON_OTHER_HERO, IN_INVENTORY, IN_STORAGE, NOT_SCANNED, MISSING)


# Reforging (like Fribbels' reforge.js): level 85 gear can be reforged once it is +15; it becomes
# level 90. Gaveleet's (Specialty Change gear) can't. Fribbels' "Upg" column counts items that can
# still be reforged or enhanced.
REFORGE = "reforge"  # +15 and level 85: reforge it now
ENHANCE = "enhance"  # below +15 (level 85 gear also needs a reforge after that)


def _gaveleets(item: Item) -> bool:
    return "gaveleet" in (item.name or "").lower()


def reforgeable(item: Item) -> bool:
    """Level 85 gear that isn't reforged yet (Fribbels' isReforgeable)."""
    return item.level == 85 and not _gaveleets(item)


def reforge_now(needs: list[str]) -> bool:
    """Can be reforged right away: the game only reforges level 85 gear at +15 (user 2026-12-07)."""
    return REFORGE in needs and ENHANCE not in needs


def upgrades(item: Item) -> list[str]:
    """What the item still needs before it is finished: [] or some of "enhance", "reforge"."""
    needs = []
    if item.enhance < 15:
        needs.append(ENHANCE)
    if reforgeable(item):
        needs.append(REFORGE)
    return needs


def item_summary(item: Item) -> dict:
    main = item.main or {}
    set_key = item.set[:-3].lower() if item.set and item.set.endswith("Set") else None
    needs = upgrades(item)
    return {
        "id": item.id,
        "ingameId": item.ingame_id,
        "gear": item.gear,
        "set": set_label(item.set),
        "setKey": set_key,
        "rank": item.rank,
        "level": item.level,
        "enhance": item.enhance,
        "name": item.name,
        "main": format_stat(main.get("type", ""), main.get("value")) if main.get("type") else "",
        # "modified": the one substat changed in game with a Modification (Fribbels marks it too).
        "substats": [{"type": s["type"], "text": format_stat(s["type"], s.get("value")),
                      **({"modified": True} if s.get("modified") else {})}
                     for s in item.substats if s.get("type")],
        "locked": item.locked,
        "needs": needs,
        "score": gearscore.score(item),  # the game's Equipment Score
        **({"reforgedScore": gearscore.score(item, reforged=True)} if reforge_now(needs) else {}),
    }


def _vote_units(save: Save | None) -> dict:
    """optimizer hero ID -> in-game unit ID, from what the optimizer recorded at its last import."""
    votes: dict[str, Counter] = defaultdict(Counter)
    if save:
        for item in save.items:
            if item.ingame_equipped_id and item.equipped_by_id:
                votes[item.equipped_by_id][item.ingame_equipped_id] += 1
    return votes


def _greedy_match(votes: dict, allowed=None) -> dict:
    """Pair optimizer heroes with units, strongest evidence first, each unit used once."""
    pairs = sorted(((n, h, u) for h, c in votes.items() for u, n in c.items()
                    if allowed is None or u in allowed.get(h, ())), key=lambda p: -p[0])
    result, taken = {}, set()
    for _, h, u in pairs:
        if h not in result and u not in taken:
            result[h] = u
            taken.add(u)
    return result


def unlevelled(unit: dict) -> bool:
    """A copy never levelled (user, 2026-12-06: all stars plain and "Lv. Max/50", not 60): no awakening
    and under 6 stars. The scan has no level, so stars and awakening tell it."""
    stars = unit.get("stars")
    return isinstance(stars, int) and stars < 6 and not unit.get("awaken")


def spare_units(units: list[dict]) -> set:
    """Unlevelled copies of a hero owned several times, with a levelled copy of the same name: never
    linked to the optimizer's hero by itself and never equipped (the user, 2026-12-06)."""
    levelled = {u["name"] for u in units if not unlevelled(u)}
    by_name = Counter(u["name"] for u in units)
    return {u["unitId"] for u in units if by_name[u["name"]] > 1 and u["name"] in levelled and unlevelled(u)}


def _link_heroes(units: list[dict], save: Save | None, links: dict, votes: dict) -> dict:
    """optimizer hero ID -> unit ID."""
    if not save:
        return {}
    unit_ids = {u["unitId"] for u in units}
    spare = spare_units(units)
    by_name: dict[str, list[str]] = defaultdict(list)
    for u in units:
        if u["unitId"] not in spare:  # left out of automatic linking; a run never equips it
            by_name[u["name"]].append(u["unitId"])
    result: dict[str, str] = {}
    taken: set[str] = set()
    hero_ids = {h.id for h in save.heroes}
    for hero_id, unit_id in links.items():
        if hero_id in hero_ids and unit_id in unit_ids and unit_id not in taken:
            result[hero_id] = unit_id
            taken.add(unit_id)
    open_heroes = [h for h in save.heroes if h.id not in result and links.get(h.id) != ""]  # "" = unlinked on purpose
    candidates = {h.id: [u for u in by_name.get(h.name, []) if u not in taken] for h in open_heroes}
    # Several scanned heroes with this name: use the optimizer's own import data to tell them apart.
    ambiguous = {h: set(c) for h, c in candidates.items() if len(c) > 1}
    # Then, for heroes without a plan there, by the gear planned here.
    for source in (votes, {h: v for h, v in _vote_units(save).items() if h not in votes}):
        allowed = {h: c - taken for h, c in ambiguous.items() if h not in result}
        for h, u in _greedy_match({h: source.get(h, Counter()) for h in allowed}, allowed).items():
            result[h] = u
            taken.add(u)
    for h in open_heroes:
        if h.id in result:
            continue
        left = [u for u in candidates[h.id] if u not in taken]
        if len(left) == 1 and len(candidates[h.id]) == 1:
            result[h.id] = left[0]
            taken.add(left[0])
    return result


def _display_names(units: list[dict], nicknames: dict) -> dict:
    """unit ID -> name shown in the list: nickname, or 'Aki #2' for duplicates."""
    by_name: dict[str, list[dict]] = defaultdict(list)
    for u in units:
        by_name[u["name"]].append(u)
    names = {}
    for name, group in by_name.items():
        group.sort(key=lambda u: (len(u["unitId"]), u["unitId"]))  # numeric order for numeric IDs
        for n, u in enumerate(group, 1):
            names[u["unitId"]] = name if len(group) == 1 else f"{name} #{n}"
    for uid, nick in nicknames.items():
        if uid in names and nick:
            names[uid] = nick
    return names


def _locate(entry: dict, location) -> None:
    if location is not None:
        entry["location"] = {"sortBy": location.substat, "sortByLabel": stat_label(location.substat),
                             "index": location.index, "total": location.total}


def _new_value(item: Item, old: dict, swap: dict):
    """The value a planned modification counts on, on the piece as it is now: reforging it since raises that too.
    None: chosen before the app kept the value."""
    value = swap.get("value")
    if not value or item.level != 90 or swap.get("level") == 90:
        return value
    return value + REFORGE_GAIN[swap["to"]][min(max(int(old.get("rolls") or 1), 1), 6)]


def _planned_swap(item: Item, swap: dict | None) -> dict | None:
    """The substat modification the item's build counts on (chosen under Find a build), until the gear load shows it."""
    old = next((s for s in item.substats if swap and s.get("type") == swap["from"]), None)
    again = old is not None and swap["to"] == swap["from"]  # rolled again for a higher value
    if old is None or not again and any(s.get("type") == swap["to"] for s in item.substats):
        return None
    if value := _new_value(item, old, swap):
        to = format_stat(swap["to"], value)
    else:  # chosen before the app kept the value: what the gem can give
        to = ("higher " if again else "") + stat_label(swap["to"])
        try:
            from e7ge import optimizer as opt
            if not again:
                low, high = (opt.gem_value(item, swap["to"], min(opt._rolls(old), 5), pick) for pick in (min, max))
                to = format_stat(swap["to"], f"{low}-{high}")
        except ImportError:  # no numpy
            pass
    return {"from": format_stat(old["type"], old.get("value")), "to": to}


def _mod_gain(hero: Hero, info: dict, items: list[Item], mods: dict, reforged: bool) -> dict:
    """What the planned substat modifications still change in the build's stats (hero stat -> difference).
    `reforged`: the stats shown count the gear as reforged."""
    def done(item):
        swap = mods.get(item.ingame_id) or {}
        n = next((n for n, s in enumerate(item.substats) if s.get("type") == swap.get("from")), None)
        if n is None or not swap.get("value"):
            return item
        from e7ge import optimizer
        return optimizer.swapped(item, (n, swap["to"], _new_value(item, item.substats[n], swap)))

    if not (now := _own_stats(hero, info, items, reforged)):
        return {}
    then = _own_stats(hero, info, [done(i) for i in items], reforged)
    return {k: then[k] - v for k, v in now.items() if then[k] != v}


def _own_stats(hero: Hero, info: dict, items: list[Item], reforge: bool = False, least: int = 6) -> dict:
    """The stats of a build put together in this app, which Fribbels hasn't worked out yet. With the gear as
    it is now, so the check after Equip can compare them with the game."""
    if len(items) < least or not info.get("status"):
        return {}
    try:
        from e7ge import optimizer
    except ImportError:  # no numpy
        return {}
    stats = optimizer.build_stats(optimizer.Unit(info["status"], hero.raw), items, reforge=reforge)
    return {k: stats[k] for k in optimizer.STATS}


def _ratings(hero: Hero, info: dict, stats: dict, items: list[Item]) -> dict:
    """What the optimizer rates a build by (EHP, max crit damage, …), for the stats shown."""
    if not stats.get("hp") or None in stats.values() or not info.get("status"):
        return {}
    try:
        from e7ge import optimizer
    except ImportError:  # no numpy
        return {}
    return optimizer.ratings(stats, Counter(i.set for i in items), optimizer.Unit(info["status"], hero.raw).skills)


def _build_score(stats: dict, hero: Hero, items: list[Item]) -> dict:
    """What the page needs for the planned gear's build score (optimizer.py: `Unit`), counted as reforged: its Equipment
    Score per hero stat (`points`), and the priorities of the hero's last search in Fribbels. The page knows newer ones."""
    if not stats.get("hp") or not items:
        return {}
    try:
        from e7ge import optimizer
    except ImportError:  # no numpy
        return {}
    try:
        last = optimizer.Request.last_in_fribbels(hero.raw)
    except (TypeError, ValueError, AttributeError):  # an odd save: one hero's search mustn't stop the whole page
        last = None
    points = sum(map(optimizer.stat_points, items)).tolist()
    return {"points": dict(zip(optimizer.STATS, points)), "priority": last.priority if last else {}}


def _counts_reforged(hero: Hero, info: dict, planned: list[Item]) -> bool:
    """Whether Fribbels' stats for the build count its gear as reforged: he doesn't say so."""
    his = hero.stats
    return bool(his) and any(abs(v - (his.get(k) or 0)) > 1 for k, v in _own_stats(hero, info, planned).items()) \
        and all(abs(v - (his.get(k) or 0)) <= 1 for k, v in _own_stats(hero, info, planned, reforge=True).items())


def _worn_stats(hero: Hero, info: dict, worn: list[Item], planned: list[Item]) -> dict:
    """The stats with the gear the hero wears now, to compare with the planned build's. Fribbels' stats can count
    gear as reforged without saying so: then the worn gear counts as reforged too, or the reforging would show up
    as a difference between the two builds."""
    return _own_stats(hero, info, worn, _counts_reforged(hero, info, planned), least=1)


def build_overview(save: Save | None = None, scan: dict | None = None, settings: dict | None = None) -> dict:
    settings = settings or {}
    nicknames = settings.get("nicknames") or {}
    links = settings.get("links") or {}
    move_info = {}
    kept_info = {}
    created_ids = set()
    # The votes on which copy a hero is go by Fribbels' plan, without moves and keeps: gear taken from other heroes
    # says nothing about that.
    if save:
        created_ids = {c["id"] for c in build_moves.valid_created(save, settings.get("createdHeroes") or [])}
        save = build_moves.own_heroes(save, settings)
    votes = _vote_units(save)
    if save:
        save = setups.apply(save, settings)
        active_moves, active_keeps = build_moves.active(save, settings.get("moves") or [], settings.get("keeps") or [])
        save = build_moves.apply_moves(save, active_moves)
        save = build_moves.apply_keeps(save, active_keeps)  # pieces kept from the game win over the plan
        move_info = build_moves.describe(active_moves)
        kept_info = build_moves.describe_keeps(active_keeps)

    # Current state of the game: from the scan when there is one, else from the optimizer save.
    if scan:
        current_items = [Item.from_json(d) for d in scan.get("items") or [] if isinstance(d, dict)]
        units = [dict(u) for u in scan.get("heroes") or [] if isinstance(u, dict) and u.get("unitId")]
    else:
        current_items = list(save.items) if save else []
        units = []
    by_ingame = {i.ingame_id: i for i in current_items if i.ingame_id}
    locator = Locator(current_items)

    opt_heroes: list[Hero] = list(save.heroes) if save else []
    if scan:
        hero_to_unit = _link_heroes(units, save, links, votes)
    else:
        # No scan: units are only known through the optimizer's own import data.
        hero_to_unit = _greedy_match(votes)
    unit_to_hero = {u: h for h, u in hero_to_unit.items()}
    # Fribbels' hero "rank" is the hero's place in his Heroes list (Set rank moves it), which is
    # the order of heroes in the save. 1 = top.
    rank_of = {h.id: n for n, h in enumerate(opt_heroes, 1)}

    # Optimizer targets per optimizer hero.
    targets: dict[str, dict[str, Item]] = defaultdict(dict)
    if save:
        ids = {i.id for i in save.items if i.id}
        for item in save.items:
            if item.equipped_by_id and item.gear in GEAR_SLOTS:
                targets[item.equipped_by_id][item.gear] = item
        for h in opt_heroes:
            for slot, stored in h.equipment.items():
                if slot not in targets[h.id] and str(stored.get("id") or "") not in ids:
                    targets[h.id][slot] = Item.from_json(stored)

    # Current gear per unit.
    worn: dict[str, dict[str, Item]] = defaultdict(dict)
    for item in current_items:
        if item.ingame_equipped_id and item.gear in GEAR_SLOTS:
            worn[item.ingame_equipped_id][item.gear] = item

    # Entries: one per scanned unit, plus optimizer heroes not linked to any unit.
    entries = []
    if scan:
        names = _display_names(units, nicknames)
        for u in units:
            entries.append({"key": "u:" + u["unitId"], "unitId": u["unitId"], "name": u["name"],
                            "displayName": names[u["unitId"]], "nickname": nicknames.get(u["unitId"]),
                            "stars": u.get("stars"), "awaken": u.get("awaken"), "code": u.get("code"),
                            "heroId": unit_to_hero.get(u["unitId"])})
    else:
        names = {}
    opt_by_id = {h.id: h for h in opt_heroes}
    for h in opt_heroes:
        if scan and h.id in hero_to_unit:
            continue
        uid = hero_to_unit.get(h.id) if not scan else None
        entries.append({"key": "h:" + h.id, "unitId": uid, "name": h.name, "displayName": h.name,
                        "nickname": None, "stars": h.stars, "awaken": None, "code": None, "heroId": h.id,
                        "notScanned": bool(scan)})
    if not scan:
        names = {e["unitId"]: e["displayName"] for e in entries if e["unitId"]}

    same_name_units = defaultdict(list)
    for u in units:
        same_name_units[u["name"]].append(u["unitId"])
    # A copy the user linked to a build by hand is meant to be geared (Henwei, 2026-12-07: "High atk zio",
    # 5 plain stars, gets Fribbels' second Zio build), so it's no longer left out.
    spare = spare_units(units) - {u for h, u in links.items() if u and h in hero_to_unit and hero_to_unit[h] == u}

    heroes_out = []
    for e in entries:
        hero = opt_by_id.get(e["heroId"]) if e["heroId"] else None
        info = gamedata.lookup(e["name"], e.get("code"))
        uid = e["unitId"]
        slots = []
        for slot in GEAR_SLOTS:
            entry = {"slot": slot, "item": None, "current": None, "status": EMPTY,
                     "currentOwner": None, "location": None,
                     "kept": slot in kept_info.get(hero.id if hero else None, {}),
                     "keptFrom": kept_info.get(hero.id if hero else None, {}).get(slot)}
            now = worn.get(uid, {}).get(slot) if uid else None
            if now is not None:
                entry["current"] = item_summary(now)
            target = targets.get(hero.id, {}).get(slot) if hero else None
            if target is not None:
                fresh = by_ingame.get(target.ingame_id) if target.ingame_id else None
                shown = fresh or target
                entry["item"] = item_summary(shown)
                entry["swap"] = _planned_swap(shown, (settings.get("mods") or {}).get(shown.ingame_id))
                if not target.ingame_id:
                    entry["status"] = NOT_SCANNED
                elif fresh is None:
                    entry["status"] = MISSING
                elif fresh.storage:
                    entry["status"] = IN_STORAGE
                elif not fresh.ingame_equipped_id:
                    entry["status"] = IN_INVENTORY
                elif uid is not None and fresh.ingame_equipped_id == uid:
                    entry["status"] = EQUIPPED
                else:
                    entry["status"] = ON_OTHER_HERO
                    entry["currentOwner"] = names.get(fresh.ingame_equipped_id) or f"unit #{fresh.ingame_equipped_id}"
                if fresh is not None and entry["status"] != EQUIPPED:
                    _locate(entry, locator.locate(fresh))
            slots.append(entry)
        counts = Counter(s["status"] for s in slots)
        planned = [s["item"] for s in slots if s["item"]]
        worn_now = [s["current"] for s in slots if s["current"]]
        planned_items = [by_ingame.get(i.ingame_id, i) for i in targets[hero.id].values()] if hero else []
        stats = hero.stats or _own_stats(hero, info, planned_items) if hero else {}
        heroes_out.append({
            "key": e["key"],
            "unitId": uid,
            "heroId": e["heroId"],
            "name": e["name"],
            "displayName": e["displayName"],
            "nickname": e["nickname"],
            "duplicate": len(same_name_units.get(e["name"], [])) > 1,
            "spare": uid in spare,  # an unlevelled copy of a hero owned several times: never equipped
            "notScanned": e.get("notScanned", False),
            "owned": not scan or e["name"] in same_name_units,  # the others are left out where gear is put on
            "removed": hero is None and uid in (settings.get("hiddenUnits") or []),
            "stars": e["stars"],
            "awaken": e["awaken"],
            "element": info.get("element"),
            "role": info.get("role") or (hero.role if hero else None),
            "rarity": info.get("rarity") or (hero.rarity if hero else None),
            "iconCode": info.get("code") if info.get("icon") else None,
            "stats": stats,
            "ratings": _ratings(hero, info, stats, list(targets[hero.id].values())) if hero else {},
            "buildScore": _build_score(stats, hero, planned_items) if hero else {},
            # `stats` are with the gear as it is now; this comes on top once it's modified.
            "modGain": _mod_gain(hero, info, planned_items, settings.get("mods") or {},
                                  _counts_reforged(hero, info, list(targets[hero.id].values()))) if any(s.get("swap") for s in slots) else {},
            "ownStats": hero is not None and not hero.stats,  # worked out by the app, not Fribbels'
            # Only while something planned isn't on yet.
            "wornStats": _worn_stats(hero, info, list(worn[uid].values()), list(targets[hero.id].values()))
            if hero and uid and any(counts[s] for s in counts if s not in (EQUIPPED, EMPTY)) else {},
            "hasBuild": hero is not None,
            "searched": bool(hero and hero.raw.get("optimizationRequest")),  # Fribbels has filters for the optimizer
            "rank": rank_of.get(e["heroId"]) if e["heroId"] else None,
            "skills": sorted((info.get("status") or {}).get("skills") or {}),  # the ones that deal damage
            "setup": setups.summary(hero.raw, info) if hero else None,
            "createdHere": e["heroId"] in created_ids,
            "movedFrom": move_info.get(e["heroId"], {}).get("movedFrom"),
            "movedTo": move_info.get(e["heroId"], {}).get("movedTo"),
            "kept": sorted(kept_info.get(e["heroId"], {}), key=GEAR_SLOTS.index) if e["heroId"] else [],
            "slots": slots,
            "toEquip": sum(counts[s] for s in TODO_STATUSES),
            "equipped": counts[EQUIPPED],
            "assigned": sum(1 for s in slots if s["status"] != EMPTY),
            "wearing": sum(1 for s in slots if s["current"]),
            # Planned gear to reforge now (at +15) / to enhance; "upgrades" is Fribbels' "Upg" (either one).
            "toReforge": sum(reforge_now(i["needs"]) for i in planned),
            "toEnhance": sum(ENHANCE in i["needs"] for i in planned),
            "upgrades": sum(bool(i["needs"]) for i in planned),
            "wornToReforge": sum(reforge_now(i["needs"]) for i in worn_now),
        })

    shown_as = {h["heroId"]: h["displayName"] for h in heroes_out if h["heroId"]}
    optimizer_heroes = sorted(
        ({"heroId": h.id, "name": h.name, "label": shown_as.get(h.id, h.name), "created": h.id in created_ids}
         for h in opt_heroes),
        key=lambda o: o["label"].lower())
    return {
        "savePath": str(save.path) if save and save.path else None,
        "optimizerHeroes": optimizer_heroes,
        "scan": {"scannedAt": scan.get("scannedAt"), "source": scan.get("source"),
                 "gearTxt": scan.get("gearTxt"), "itemCount": len(current_items), "heroCount": len(units)} if scan else None,
        "heroCount": len(heroes_out),
        "itemCount": len(current_items),
        "scannedItemCount": sum(1 for i in current_items if i.ingame_id),
        "heroes": heroes_out,
    }
