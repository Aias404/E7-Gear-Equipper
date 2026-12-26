"""The gear plan: the heroes (best rank first) with their setups and saved builds, and which piece is planned for whom.

It's the app's own, in `plan.json` in the data folder. Fribbels' optimizer save is only read to bring a plan over
(`carry_over`): once, the first time there's no plan here, and when the user imports a save on the Sync page.
`Plan`'s methods change it and say what they did (`last`); `commit` keeps the plan from before, for `undo`.
"""

from __future__ import annotations

import copy
import gzip
import json
import time
import uuid
import zlib
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path

from e7ge import appdata, setups
from e7ge.overview import _link_heroes, _vote_units
from e7ge.save import Hero, Item, Save, load_save
from e7ge.scanner import edits
from e7ge.stats import GEAR_SLOTS

PLAN_FILE = "plan.json"
UNDO_DIR = "plan-undo"  # the plans before the latest changes, gzipped, newest last
UNDO_STEPS = 20
SAVE_COPY = "fribbels-save.json"  # versions before the app had its own plan kept a copy of Fribbels' save here
# What Fribbels works out and stores on a hero; the app works it out itself.
_WORKED_OUT = {"equipment", "atk", "hp", "def", "spd", "cr", "cd", "eff", "res"}
# What the game can change on a piece the plan knows already.
SCANNED_FIELDS = ("main", "substats", "rank", "set", "gear", "level", "enhance", "name", "op")


def new_item_id(ingame_id: str) -> str:
    """The plan's ID for a piece that only the gear load has: always the same one."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"e7ge-item:{ingame_id}"))


@dataclass
class Plan(Save):
    path: Path | None = None
    heroes: list[Hero] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    links: dict = field(default_factory=dict)  # hero ID -> in-game unit ID ("" = unlinked on purpose)
    mods: dict = field(default_factory=dict)  # planned substat modifications, see `valid_mods`
    hidden: list = field(default_factory=list)  # in-game units taken off the plan: off the Heroes tab too
    removed: list = field(default_factory=list)  # heroes taken off, as they are saved, for when one is added again
    votes: dict = field(default_factory=dict)  # hero ID -> {in-game unit: pieces of the hero's it wore} in Fribbels' save
    last: dict | None = None  # the change that made this plan: {"what": text, "at": time, "group": see `commit`}

    def copy(self) -> "Plan":
        return replace(self, heroes=[replace(h, raw=dict(h.raw)) for h in self.heroes], items=[replace(i) for i in self.items],
                       links=dict(self.links), mods={g: dict(m) for g, m in self.mods.items()}, hidden=list(self.hidden),
                       removed=list(self.removed))

    def _did(self, what: str, group: str | None = None) -> None:
        self.last = {"what": what, "at": time.time(), "group": group}

    def hero(self, hero_id: str) -> Hero:
        hero = next((h for h in self.heroes if h.id == hero_id), None)
        if hero is None:
            raise ValueError("That hero isn't in your plan.")
        return hero

    def gear_of(self, hero_id: str) -> dict[str, Item]:
        return {i.gear: i for i in self.items if i.equipped_by_id == hero_id}

    def _item(self, d: dict) -> Item:
        """The plan's own entry of a piece as the gear load (or the plan) has it; added when it's new."""
        gid = str(d["ingameId"])
        item = next((i for i in self.items if i.ingame_id == gid), None)
        if item is None:
            item = Item.from_json({**copy.deepcopy(d), "id": new_item_id(gid), "equippedById": None, "equippedByName": None})
            self.items.append(item)
        return item

    def _assign(self, hero: Hero, item: Item) -> None:
        for other in self.items:
            if other.equipped_by_id == hero.id and other.gear == item.gear:
                other.equipped_by_id = other.equipped_by_name = None
        item.equipped_by_id, item.equipped_by_name = hero.id, hero.name

    # --- changes ---
    def put(self, hero_id: str, gear: dict) -> bool:
        """Plan these pieces (slot -> item as the gear load has it) for the hero. A piece planned for another hero
        leaves that one; other slots stay as they are. False when it all was its planned gear already."""
        hero = self.hero(hero_id)
        have = {i.ingame_id for i in self.gear_of(hero_id).values()}
        new = [d for d in gear.values() if str(d["ingameId"]) not in have]
        for d in new:
            self._assign(hero, self._item(d))
        if new:
            self._did(f"New gear for {hero.name}")
        return bool(new)

    def move(self, source_id: str, target_id: str) -> None:
        """Give a hero's build to another one, whose own planned gear is free then."""
        source, target = self.hero(source_id), self.hero(target_id)
        gear = self.gear_of(source_id)
        if not gear:
            raise ValueError("This hero has no build to move.")
        if source is target:
            raise ValueError("That's the hero that has this build.")
        for item in self.gear_of(target_id).values():
            item.equipped_by_id = item.equipped_by_name = None
        for item in gear.values():
            self._assign(target, item)
        for mod in self.mods.values():  # the substat modifications the build counts on go with it
            if mod["heroId"] == source_id:
                mod["heroId"] = target_id
        self._did(f"{source.name}'s build moved to {target.name}")

    def add(self, name: str, info: dict, unit_id: str | None = None) -> str:
        """A hero of the game (`info`: gamedata.lookup), lowest rank, for this hero of the gear load if there is one.
        One that was removed has its setup and saved builds again."""
        named = [d for d in reversed(self.removed) if d["name"] == name]
        if unit_id:  # this copy's own, else one kept without its unit, never another copy's
            named = [d for of in (unit_id, None) for d in named if d.get("unitId") == of]
        before = named[0] if named else None
        self.removed = [d for d in self.removed if d is not before]
        hero = Hero.from_json(dict(before) if before else {"id": str(uuid.uuid4()), "name": name, "rarity": info.get("rarity"), "attribute": info.get("attribute"),
                               "role": info.get("role"), "stars": 6, "builds": []})
        self.heroes.append(hero)
        if unit_id:
            self.link(hero.id, unit_id)
            self.hidden = [u for u in self.hidden if u != unit_id]
        self._did(f"{name} added")
        return hero.id

    def remove(self, hero_id: str, unit_id: str | None) -> None:
        """Take a hero off the plan. Its gear is free for the others."""
        hero = self.hero(hero_id)
        self._put_away(hero, unit_id)
        self.heroes.remove(hero)
        self.links.pop(hero_id, None)
        if unit_id and unit_id not in self.hidden:
            self.hidden.append(unit_id)
        self._did(f"{hero.name} removed")

    def _put_away(self, hero: Hero, unit_id: str | None = None) -> None:
        """What a hero taken off had is kept, its planned gear as a saved build. `unit_id`: which copy of the hero it was."""
        gear = self.gear_of(hero.id)
        ids, builds = [gear[s].id for s in GEAR_SLOTS if s in gear], setups.builds_of(hero.raw)
        if len(ids) == 6 and not any(setups.same_gear(b, ids) for b in builds):
            builds = [*builds, {"name": hero.name, "items": ids}]
        self.removed.append({**hero.raw, "id": hero.id, "name": hero.name, "unitId": unit_id, "builds": builds})
        for item in gear.values():
            item.equipped_by_id = item.equipped_by_name = None

    def rank(self, hero_id: str, place: int) -> None:
        """Move a hero to `place` (1 = top) and shift the others."""
        hero = self.hero(hero_id)
        self.heroes.remove(hero)
        self.heroes.insert(max(place, 1) - 1, hero)
        self._did(f"{hero.name} to rank {self.heroes.index(hero) + 1}")

    def set_up(self, hero_id: str, fields: dict) -> None:
        """`fields`: setups.make_setup."""
        hero = self.hero(hero_id)
        hero.raw.update(fields)
        self._did(f"{hero.name}'s setup", group=f"setup {hero_id}")  # the page saves every field by itself

    def save_build(self, hero_id: str, gear: dict, name: str | None) -> None:
        """Save six pieces (slot -> item) on a hero, or rename (`name`) or remove (None) that saved build."""
        hero = self.hero(hero_id)
        if set(gear) != set(GEAR_SLOTS):
            raise ValueError("Only a build with six pieces can be saved.")
        ids = [self._item(gear[s]).id for s in GEAR_SLOTS]
        builds = setups.builds_of(hero.raw)
        same = [b for b in builds if setups.same_gear(b, ids)]
        if name is None:
            hero.raw["builds"] = [b for b in builds if b not in same]
        elif same:
            hero.raw["builds"] = [{**b, "name": name} if b in same else b for b in builds]
        else:
            hero.raw["builds"] = [*builds, {"name": name, "items": ids}]
        self._did(f"{hero.name}'s saved builds")

    def remove_build(self, hero_id: str, key: str) -> None:
        """`key`: setups.build_key."""
        hero = self.hero(hero_id)
        hero.raw["builds"] = [b for b in setups.builds_of(hero.raw) if setups.build_key(b) != key]
        self._did(f"{hero.name}'s saved builds")

    def link(self, hero_id: str | None, unit_id: str) -> None:
        """This hero of the plan is that one in the game (None: nobody in the plan is)."""
        for h, u in self.links.items():
            if u == unit_id:
                self.links[h] = ""
        if hero_id:
            self.links[self.hero(hero_id).id] = unit_id
        self._did("Which hero in the game a build is for")


# --- the file ---

def _path() -> Path:
    return appdata.data_dir() / PLAN_FILE


def _dump(plan: Plan, scan: dict | None) -> bytes:
    """With a gear load, only the pieces the plan is about are kept: the gear load knows the others."""
    heroes = [{**h.raw, "id": h.id, "name": h.name} for h in plan.heroes]
    used = {n for h in heroes + plan.removed for b in setups.builds_of(h) for n in b.get("items") or []}
    heroes, removed = ([{k: v for k, v in h.items() if k not in _WORKED_OUT} for h in some] for some in (heroes, plan.removed))
    items = [i for i in plan.items if not scan or i.equipped_by_id or i.id in used]
    return json.dumps({
        "heroes": heroes, "removed": removed,
        "items": [{**i.raw, "equippedById": i.equipped_by_id, "equippedByName": i.equipped_by_name} for i in items],
        "links": plan.links, "mods": plan.mods, "hiddenUnits": plan.hidden, "votes": plan.votes, "last": plan.last}).encode("utf-8")


def _parse(raw: bytes) -> Plan:
    d = json.loads(raw)
    return Plan(heroes=[Hero.from_json(h) for h in d["heroes"]], items=[Item.from_json(i) for i in d["items"]],
                links=d["links"], mods=d["mods"], hidden=d["hiddenUnits"], removed=d["removed"], votes=d["votes"], last=d["last"])


def load() -> Plan | None:
    """None when there's no plan yet. ValueError when it can't be read: never start another one over it."""
    try:
        return _parse(_path().read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"Your plan can't be read ({type(e).__name__}). It's {PLAN_FILE} in the app's data folder; close programs "
                         f"that have it open. The plans from before your last changes are in {UNDO_DIR} next to it.") from e


def write(plan: Plan, scan: dict | None) -> None:
    appdata.write_bytes(PLAN_FILE, _dump(plan, scan))


def _steps() -> list[Path]:
    return sorted((appdata.data_dir() / UNDO_DIR).glob("*.json.gz"))


def can_undo() -> bool:
    return bool(_steps())


def commit(old: Plan, new: Plan, scan: dict | None) -> None:
    """Write `new`, and keep the plan from before for `undo`. Changes with the same `group` right after each other
    are one step. The step before the very first plan is empty: `undo` then takes the plan away."""
    group, step = (new.last or {}).get("group"), None
    if not (group and group == (old.last or {}).get("group") and can_undo()):
        raw = _path().read_bytes() if _path().is_file() else b""
        (appdata.data_dir() / UNDO_DIR).mkdir(exist_ok=True)
        last = _steps()[-1:]
        stamp = max(time.time_ns(), *(int(p.name.split(".")[0]) + 1 for p in last), 0)  # a clock set back mustn't mix them up
        step = f"{UNDO_DIR}/{stamp}.json.gz"
        appdata.write_bytes(step, gzip.compress(raw, 5))
    try:
        write(new, scan)
    except OSError:  # nothing changed, so nothing to undo
        if step:
            (appdata.data_dir() / step).unlink(missing_ok=True)
        raise
    for old_step in _steps()[:-UNDO_STEPS]:
        with suppress(OSError):  # Windows keeps a file that's open somewhere: gone with a later change
            old_step.unlink()


def undo() -> Plan | None:
    """The plan from before the latest change is the plan again. None: there was no plan yet."""
    steps = _steps()
    if not steps:
        raise ValueError("There's nothing left to undo.")
    packed = steps[-1].read_bytes()
    try:
        if not packed:  # reads as an empty step, which means there was no plan
            raise EOFError
        raw = gzip.decompress(packed)
        plan = _parse(raw) if raw else None
    except (OSError, EOFError, zlib.error, ValueError, KeyError, TypeError, AttributeError):
        steps[-1].unlink()
        raise ValueError("What was kept of the plan before this change is damaged, so it can't be undone. Undo goes one change further back now.") from None
    steps[-1].unlink()  # first: a step Windows won't let go of would come up again and again
    try:
        if raw:
            appdata.write_bytes(PLAN_FILE, raw)
        else:
            _path().unlink(missing_ok=True)
    except OSError:
        appdata.write_bytes(f"{UNDO_DIR}/{steps[-1].name}", packed)
        raise
    return plan


# --- from Fribbels ---

def first(save_path: Path | None, settings: dict, scan: dict | None) -> Plan:
    """The first plan: Fribbels' save, if there is one on this PC, with what was changed in this app before it had a
    plan of its own (it kept that in the settings and laid it over his save every time)."""
    save = None
    if save_path is not None and save_path.is_file():
        for again in (True, False):
            try:
                save = load_save(save_path)
                break
            except (OSError, ValueError) as e:
                if not again:
                    raise ValueError(f"Your Fribbels save can't be read, so your plan can't be brought over yet: {e}. The app tries "
                                     "again by itself. You can also import another save on the Sync page.") from e
                time.sleep(.3)  # Fribbels is just writing it
    if save is None or not save.heroes and not save.items:
        try:
            save = load_save(appdata.data_dir() / SAVE_COPY)
        except (OSError, ValueError):
            save = save or Save(None, [], [])
    return carry_over(save, settings, scan)


def carry_over(save: Save, settings: dict, scan: dict | None) -> Plan:
    """Fribbels' save as a plan, with the changes an older version kept in `settings`."""
    removed = set(settings.get("removedHeroes") or [])
    heroes = [replace(h, raw=dict(h.raw)) for h in save.heroes if h.id not in removed]
    have = {h.id for h in save.heroes}
    heroes += [Hero.from_json({**c["raw"], "id": c["id"]}) for c in settings.get("createdHeroes") or [] if c["id"] not in have]
    order = {h: n for n, h in enumerate(settings.get("heroOrder") or [])}
    heroes.sort(key=lambda h: order.get(h.id, len(order)))
    by_id = {h.id: h for h in heroes}
    items = [replace(i) for i in save.items]
    listed, filled = {i.id for i in items}, {(i.equipped_by_id, i.gear) for i in items}
    for h in heroes:  # gear that is only written on the hero
        for slot, d in h.equipment.items():
            if str(d.get("id") or "") not in listed and (h.id, slot) not in filled:
                items.append(replace(Item.from_json(d), equipped_by_id=h.id, equipped_by_name=h.name))
    plan = Plan(heroes=heroes, items=items, mods=dict(settings.get("mods") or {}), hidden=list(settings.get("hiddenUnits") or []))
    for h in save.heroes:
        if h.id in removed:
            plan._put_away(h)
    for i in items:
        if i.equipped_by_id not in by_id:
            i.equipped_by_id = i.equipped_by_name = None
    plan.links = {h: u for h, u in (settings.get("links") or {}).items() if h in by_id}
    plan.votes = _vote_units(plan)
    if scan:  # which copy of a hero a build is for: by the plan as Fribbels has it, before gear changed hands here
        units = [u for u in scan.get("heroes") or [] if isinstance(u, dict) and u.get("unitId")]
        plan.links |= _link_heroes(units, plan, plan.links, plan.votes)
    for h, fields in (settings.get("setups") or {}).items():
        if h in by_id:
            by_id[h].raw.update(fields)
    _old_gear(plan, settings)
    _old_builds(plan, settings, scan)
    adopt_locks(save)
    plan.last = None
    return plan


def _old_gear(plan: Plan, settings: dict) -> None:
    """The builds moved (`moves`) and the pieces chosen (`keeps`) in the app before."""
    heroes, items = {h.id: h for h in plan.heroes}, {i.id: i for i in plan.items}
    moves = [m for m in settings.get("moves") or [] if m.get("sourceHeroId") in heroes and m.get("targetHeroId") in heroes]
    for m in moves:
        for n in m.get("replacedIds") or []:
            if n in items and items[n].equipped_by_id == m["targetHeroId"]:
                items[n].equipped_by_id = items[n].equipped_by_name = None
    for m in moves:
        for n in m.get("itemIds") or []:
            if n in items:
                plan._assign(heroes[m["targetHeroId"]], items[n])
    known = {i.ingame_id: i.raw for i in plan.items if i.ingame_id}
    for k in sorted(settings.get("keeps") or [], key=lambda k: k.get("at") or 0):  # the latest one wins
        gear = {slot: d for slot, g in (k.get("slots") or {}).items() if (d := known.get(g) or (k.get("items") or {}).get(g))}
        if k.get("heroId") in heroes:
            plan.put(k["heroId"], gear)


def _old_builds(plan: Plan, settings: dict, scan: dict | None) -> None:
    """The builds saved, renamed and removed in the app before: {six in-game IDs in slot order: name, None = removed}."""
    known = {str(d["ingameId"]): d for d in (scan or {}).get("items") or [] if isinstance(d, dict) and d.get("ingameId")}
    known |= {i.ingame_id: i.raw for i in plan.items if i.ingame_id}
    for hero_id, changes in (settings.get("builds") or {}).items():
        for key, name in changes.items():
            ids = key.split(",")
            if any(h.id == hero_id for h in plan.heroes) and all(g in known for g in ids):
                plan.save_build(hero_id, dict(zip(GEAR_SLOTS, (known[g] for g in ids))), name)


def adopt_locks(save: Save) -> None:
    """Gear locked in Fribbels is locked in this app too, which has its own list."""
    edits.lock([i.ingame_id for i in save.items if i.locked and i.ingame_id])


# --- the gear ---

def current_gear(plan: Save, scan: dict | None) -> tuple[Save, int]:
    """The gear Equip can put on, for the optimizer: the plan's with every item's stats from the scan, plus the
    gear only the scan has. Also how many items were left out: not in the scan any more, or without an
    in-game ID."""
    scanned = {str(d["ingameId"]): d for d in (scan or {}).get("items") or []
               if isinstance(d, dict) and d.get("ingameId")}
    items = []
    for item in plan.items:
        fresh = scanned.pop(item.ingame_id, None)
        if item.ingame_id is None or (scan and fresh is None):
            continue
        if fresh:
            raw = {**item.raw, "storage": fresh.get("storage"), "locked": fresh.get("locked")}
            raw |= {k: fresh[k] for k in SCANNED_FIELDS if fresh.get(k) not in (None, "", 0)}  # level 0: the scan doesn't know it
            item = replace(Item.from_json(raw), equipped_by_id=item.equipped_by_id, equipped_by_name=item.equipped_by_name)
        items.append(item)
    left_out = len(plan.items) - len(items)
    items += [Item.from_json(dict(d, id=new_item_id(gid))) for gid, d in scanned.items()]
    return Save(path=None, heroes=plan.heroes, items=items), left_out


def valid_mods(plan: Plan, scan: dict | None) -> dict:
    """The planned substat modifications (in-game item ID -> {heroId, from, to}) that still apply: the piece is planned
    for that hero, and the gear load doesn't show the substat changed yet. `from` = `to` is a substat rolled again for a
    higher value than `was`."""
    mods = plan.mods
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
