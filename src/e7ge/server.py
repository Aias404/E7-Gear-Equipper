"""Small local web server for the viewer. Binds to 127.0.0.1 only."""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import re
import socket
import shutil
import threading
import time
import traceback
from contextlib import contextmanager, suppress
from dataclasses import asdict, replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import unquote

from e7ge import appdata, desktop, fribbels, gamedata, gearscore, moves, pictures, remote, scanner, screen, setups
from e7ge.overview import build_overview, item_summary, reforgeable
from e7ge.save import Item, Save, default_save_dir, default_save_path, load_save, parse_save
from e7ge.scanner import edits
from e7ge.scanner.capture import CaptureError
from e7ge.stats import SUBSTAT_TYPES, format_stat

_SCREEN_NAME = re.compile(r"(read-)?[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}(-[0-9]+)?\.png")
_CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                  ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
                  ".webmanifest": "application/manifest+json"}
_MAX_UPLOAD = 200 * 1024 * 1024
SEARCH_SECONDS = 10  # the gear optimizer stops here with the best builds so far
EXPORT_NAME = "e7ge-export.json"  # Export to Fribbels: one file, replaced each time
SAVE_COPY = "fribbels-save.json"  # the latest Fribbels save read: the plan stays when his own file is gone
UNDO_FILE = "undo.json"  # heroKey -> {"slots": {slot: in-game ID or None}, "at": time}: the gear before Equip


NO_SAVE = Save(path=None, heroes=[], items=[])


def _optimizer():
    try:
        from e7ge import optimizer
    except ImportError as e:
        raise RuntimeError("The optimizer needs numpy. Install it in PowerShell with: py -3.15 -m pip install numpy") from e
    return optimizer


def _base_stats(hero) -> dict:
    status = gamedata.lookup(hero.name).get("status")
    if not status:
        raise ValueError(f"No base stats for {hero.name}: the hero data couldn't be downloaded, or doesn't have this hero yet.")
    return status


def _swaps_text(build: dict) -> dict:
    """The modifications a build found by the optimizer counts on, by item ID: gear stat `from` -> `to`, and the new
    substat as `value` and as text. `was`: the old value, see `_plan_swaps`."""
    items = {i.id: i for i in build["items"]}
    return {i: {"from": (old := items[i].substats[n])["type"], "to": to, "value": value, "text": format_stat(to, value), "was": old.get("value")}
            for i, (n, to, value) in build["mods"].items()}


def _by_owner(items: list[Item]) -> dict:
    """hero ID -> the gear planned for it."""
    out: dict = {}
    for i in items:
        if i.equipped_by_id:
            out.setdefault(i.equipped_by_id, []).append(i)
    return out


class AppState:
    """The optimizer save (file on disk, reloaded when it changes, or an uploaded copy),
    the latest scan, and the settings."""

    def __init__(self, save_path: Path | None, session: scanner.ScanSession | None = None, auto=None, updater=None):
        self._lock = threading.Lock()
        self.save_path = save_path
        self._save: Save | None = None
        self._save_mtime: float | None = None
        self._uploaded = False
        self._save_error: str | None = None
        self.session = session or scanner.ScanSession()
        self.auto = auto  # scanner.auto.AutoScanner: loads gear each time the game starts (app only)
        self.watcher = None  # reader.watch.Watcher while watch mode runs
        self.watch_key = None
        self.equipper = None  # reader.equip.Equipper while one hero is being equipped
        self.equip_key = None
        self.fleet = None  # reader.navigate.Fleet while several heroes are being equipped
        self.shop = None  # reader.shoprun.ShopRun while the Secret Shop is refreshed
        self._enhance_lock = threading.Lock()
        self._searches: dict[str, threading.Event] = {}  # the page's ID of a build search -> set to stop it
        # One start at a time (see `_starting`); `_runs_lock` guards swapping the runs and the
        # "Stop pressed while a start was being prepared" flag.
        self._start_lock = threading.Lock()
        self._runs_lock = threading.Lock()
        self._start_cancelled = False
        self.updater = updater  # update.Updater: updates the release exe from GitHub
        self.make_helper = None  # tests: () -> a chibi helper or None (default: from the settings)
        self._new_helper = None  # the helper made for the latest run start (`chibi_changed`)

    def _helper(self):
        """The chibi for a new run (chibi helper), or None while it's turned off in the settings."""
        if self.make_helper is not None:
            return self.make_helper()
        from e7ge.chibi import helper
        made = helper.for_run(appdata.load_settings())
        self._new_helper = made  # a settings change before the run is launched reaches it too
        return made

    def chibi_changed(self, settings: dict) -> None:
        """The chibi settings changed (pack, Normal/Animated, size, speed, dash): the runs' chibis follow at
        once, mid-run or cheering after one (Henwei, 2026-12-11)."""
        from e7ge.chibi import helper
        cfg = helper.settings_of(settings)
        seen = set()
        for run in (self.equipper, self.fleet, self.shop, self):
            h = getattr(run, "_new_helper" if run is self else "helper", None)
            if h is not None and id(h) not in seen and hasattr(h, "apply"):
                seen.add(id(h))
                h.apply(cfg)

    # --- optimizer save ---
    def set_save_path(self, path: Path) -> None:
        if not path.is_file():
            raise FileNotFoundError(f"Save file not found: {path}")
        load_save(path)  # fail early on a bad file
        with self._lock:
            self.save_path, self._save, self._save_mtime, self._uploaded = path, None, None, False

    def set_uploaded_save(self, data: dict, name: str) -> None:
        save = parse_save(data, Path(f"{name} (uploaded)"))
        with suppress(OSError):
            appdata.write_json(SAVE_COPY, data)
        with self._lock:
            self._save, self._uploaded, self._save_mtime = save, True, None

    def _current_save(self) -> Save | None:
        if self._uploaded:
            return self._save
        mtime = self.save_path.stat().st_mtime if self.save_path is not None and self.save_path.is_file() else None
        if self._save is not None and mtime == self._save_mtime:
            return self._save
        self._save_error = None
        copy = appdata.data_dir() / SAVE_COPY
        empty = False
        if mtime is not None:
            try:
                raw = self.save_path.read_bytes()
                save = parse_save(json.loads(raw), self.save_path)
                empty = not save.heroes and not save.items
                if empty and copy.is_file():  # Fribbels just installed, or reset: no reason to forget the plan
                    raise ValueError("it's empty, so the app goes on with the plan it had")
            except (ValueError, OSError) as e:
                self._save_error = f"Could not read the optimizer save: {e}"
                if not empty:
                    mtime = None  # locked or half written: read it again next time
            else:
                self._save, self._save_mtime = save, mtime
                if not empty:
                    with suppress(OSError):
                        appdata.write_bytes(SAVE_COPY, raw)
                return self._save
        elif self.save_path not in (None, default_save_path()):  # no save in the usual place: no Fribbels here
            self._save_error = f"Optimizer save not found: {self.save_path}"
        try:
            self._save = load_save(copy)
        except (ValueError, OSError):
            self._save = None
        self._save_mtime = mtime
        return self._save

    def save(self) -> Save | None:
        with self._lock:
            return self._current_save()

    def overview(self) -> dict:
        with self._lock:
            save = self._current_save()
            error, changed = self._save_error, self._save_mtime
        settings = self.settings(save)
        ov = build_overview(save or NO_SAVE, scanner.load_scan(), settings)
        self._keep_links(ov, settings)
        ov["saveError"] = error
        ov["saveTime"] = changed
        ov["savePathSetting"] = str(self.save_path) if self.save_path else None
        waiting = settings if save else {}  # for the export; without Fribbels nothing waits for it
        removed, links = settings.get("removedHeroes") or [], settings.get("links") or {}
        ov["removedHeroes"] = [{"heroId": h.id, "name": h.name, "unitId": links.get(h.id) or None}
                               for h in (save or NO_SAVE).heroes if h.id in removed]
        ov["createdCount"] = len(waiting.get("createdHeroes") or [])
        ov["moveCount"] = len(waiting.get("moves") or [])
        ov["keepCount"] = sum(len(k["slots"]) for k in waiting.get("keeps") or [])
        ov["setupCount"] = len(waiting.get("setups") or {})
        ov["buildCount"] = sum(map(len, (waiting.get("builds") or {}).values()))
        ov["rankChanged"] = bool(waiting.get("heroOrder"))
        ov["fribbelsExe"] = settings.get("fribbelsExe")
        from e7ge.scanner.auto import game_launch
        ov["game"] = game_launch(settings)
        ov["dataDir"] = str(appdata.data_dir())
        w, h = screen.game_size(settings)
        ov["gameScreen"] = {"width": w, "height": h}
        ov["autoScan"] = self.auto_status(settings)
        cfg = settings.get("remote")
        ov["remote"] = {"url": f"https://{cfg['host']}/" if cfg else None, "startup": desktop.starts_with_windows()}
        from e7ge.chibi import helper
        ov["chibi"] = helper.settings_of(settings)
        from e7ge.chibi import pack as chibi_pack
        ov["chibiPacksDir"] = str(chibi_pack.packs_dir())
        try:
            ov["chibiPacks"] = chibi_pack.available()  # read once: the figure comes from the same list
            ov["chibiFigure"] = helper.figure(settings, ov["chibiPacks"])
        except Exception as e:  # noqa: BLE001  a broken packs folder mustn't break the page
            ov["chibiPacks"] = [{"id": chibi_pack.BUILTIN_ID, "name": "Stickman", "builtin": True, "error": None}]
            ov["chibiPacksError"] = f"The packs folder can't be read: {e}"
            ov["chibiFigure"] = {"name": "", "builtin": True, "problem": ov["chibiPacksError"]}
        ov["update"] = self.update_status()
        ov["undoHeroes"] = sorted((appdata.read_json(UNDO_FILE, {}) or {}).keys())
        from e7ge.reader.navigate import heroes_to_change, incomplete_to_change
        ov["toChange"] = [h["key"] for h in heroes_to_change(ov["heroes"])]
        ov["incompleteBuilds"] = [h["key"] for h in incomplete_to_change(ov["heroes"])]
        return ov

    @staticmethod
    def _keep_links(ov: dict, settings: dict) -> None:
        """A hero added before the game had it was just found by its name: remember which copy it is, or a second
        copy later on would make that a guess."""
        known = settings.get("links") or {}
        found = {h["heroId"]: h["unitId"] for h in ov["heroes"] if h["createdHere"] and h["unitId"] and h["heroId"] not in known}
        if found:
            fresh = appdata.load_settings()  # what was saved meanwhile stays
            fresh["links"] = {**found, **(fresh.get("links") or {})}
            appdata.save_settings(fresh)

    # --- updating the app ---
    def update_status(self) -> dict:
        if self.updater is None:
            return {"enabled": False, "state": "idle", "message": "", "offer": {"kind": None}}
        return self.updater.status()

    def update_auto(self, on: bool) -> dict:
        settings = appdata.load_settings()
        settings["autoUpdate"] = bool(on)
        appdata.save_settings(settings)
        return self.update_status()

    # --- loading gear when the game starts ---
    def auto_status(self, settings: dict | None = None) -> dict:
        settings = settings if settings is not None else appdata.load_settings()
        st = self.auto.status() if self.auto else {"state": "unavailable", "message": "", "packets": 0,
                                                    "reload": "", "reloadMessage": ""}
        st["enabled"] = settings.get("autoScan", True)
        scan = scanner.load_scan() or {}
        st["scannedAt"], st["gearTxt"] = scan.get("scannedAt"), scan.get("gearTxt")
        return st

    def auto_enable(self, on: bool) -> dict:
        settings = appdata.load_settings()
        settings["autoScan"] = bool(on)
        appdata.save_settings(settings)
        if self.auto:
            if on:
                self.auto.start()
            else:
                self.auto.stop()
        return self.auto_status(settings)

    def auto_reload(self) -> dict:
        if not self.auto:
            raise ValueError("Reload only works while the app listens for the game.")
        if self.auto.state == "off":
            self.auto_enable(True)
        self.auto.reload()
        return self.auto_status()

    def settings(self, save: Save | None = None) -> dict:
        """Settings, with moves and created heroes brought up to date with Fribbels' save:
        drop what Fribbels has now (or what refers to heroes that are gone), and use the
        hero the user added in Fribbels instead of a second copy of it."""
        if save is None:
            save = self.save()
        settings = appdata.load_settings()
        changed = moves.reconcile(save, settings)
        mods = settings.get("mods")
        if mods and not (save is None and self._save_error):  # without the plan nobody knows
            settings["mods"] = moves.valid_mods(moves.planned(self.full_save(settings), settings), scanner.load_scan(), mods)
            changed |= settings["mods"] != mods
        if changed:
            appdata.save_settings(settings)
        return settings

    def full_save(self, settings: dict):
        """The optimizer save plus the heroes, ranks, hero setups and saved builds made in this app. Without a
        save (no Fribbels on this PC) the app's own heroes are the whole plan."""
        save = self.save()
        if save is None:
            if self._save_error:  # there is a plan, so don't start another one without it
                raise ValueError(self._save_error)
            save = NO_SAVE
        return setups.apply(moves.own_heroes(save, settings), settings)

    def hero_setup(self, hero_id: str) -> dict:
        """One optimizer hero's setup and what can be chosen, for the Rank and setup page."""
        settings = self.settings()
        hero = next((h for h in self.full_save(settings).heroes if h.id == hero_id), None)
        if hero is None:
            raise ValueError("That hero isn't in your Fribbels optimizer.")
        return {**setups.describe(hero.raw, gamedata.lookup(hero.name), gamedata.artifact_data()),
                "heroId": hero_id, "own": hero_id in (settings.get("setups") or {})}

    def enhance(self, goal: float) -> dict:
        """Every piece below +15 with what enhancing it can bring (gearscore.py), for the Enhance page. Numbers
        come from the latest gear load, else from the Fribbels save, like the overview."""
        _optimizer()  # says so when numpy is missing
        scan = scanner.load_scan()
        save = None if scan else self.save()
        gear = [Item.from_json(d) for d in scan.get("items") or [] if isinstance(d, dict)] if scan else save.items if save else []
        gear = [i for i in gear if i.enhance < 15]
        listed = [i for i in gear if gearscore.can_forecast(i)]
        with self._enhance_lock:  # several at once take far longer than one after the other
            roles = [gearscore.forecast(i, goal, reforgeable(i)) for i in listed]
        return {"goal": goal, "worth": gearscore.WORTH, "useful": gearscore.ROLES, "leftOut": len(gear) - len(listed),
                "items": [{**item_summary(i), "storage": i.storage, "roles": r} for i, r in zip(listed, roles)]}

    def gear(self) -> dict:
        """Every piece of the latest gear load, else of the Fribbels save, for the Gear page."""
        scan = scanner.load_scan()
        save = None if scan else self.save()
        gear = [d for d in scan["items"] if isinstance(d, dict)] if scan else [i.raw for i in save.items] if save else []
        out, edited = [], set(scan.get("edited", [])) if scan else set()
        for d in gear:
            item = Item.from_json(d)
            out.append({**item_summary(item), "setName": item.set, "mainStat": item.main, "stats": item.substats,
                        "wornBy": item.ingame_equipped_id, "storage": item.storage, "edited": item.ingame_id in edited,
                        "look": edits.needs_a_look(d)})
        return {"items": out, "canEdit": bool(scan)}

    # --- the gear optimizer (optimizer.py), for the Optimize page ---
    def optimize(self, hero_id: str, form: dict | None, search: bool = True, search_id: str = "") -> dict:
        """Search the best builds for one optimizer hero, in the plan as the app shows it. `form`: the page's
        filters; None = the hero's last search in Fribbels (or no filters), sent back as `form`. `search` False:
        everything but the search, so the page can show its settings first. `search_id`: for `cancel_search`."""
        stop = threading.Event()
        if search_id:
            self._searches[search_id] = stop
        try:
            return self._optimize(hero_id, form, search, stop)
        finally:
            self._searches.pop(search_id, None)

    def cancel_search(self, search_id: str) -> None:
        """That search answers with the builds it has found so far. One that already ended: nothing to do."""
        if stop := self._searches.get(search_id):
            stop.set()

    def _optimize(self, hero_id, form, search, stop) -> dict:
        opt = _optimizer()
        settings = self.settings()
        plan = moves.planned(self.full_save(settings), settings)
        gear, left_out = moves.current_gear(plan, scanner.load_scan())
        hero = next((h for h in gear.heroes if h.id == hero_id), None)
        if hero is None:
            raise ValueError("That hero isn't in your Fribbels optimizer.")
        status = _base_stats(hero)
        asked = opt.Request.last_in_fribbels(hero.raw)
        out = {"fromFribbels": asked is not None}
        if form is None:
            out["form"] = form = asdict(asked or opt.Request())
        try:
            req, wrong = opt.Request.from_page(form), ""
        except ValueError as e:
            req, wrong = None, str(e)
        unit = opt.Unit(status, hero.raw, req and req.priority)
        reforge = bool(form.get("reforge", True)) if isinstance(form, dict) else True
        by_id = {i.id: i for i in gear.items}
        planned = {i.gear: i for i in gear.items if i.equipped_by_id == hero_id}
        now = [planned[s] for s in opt.GEAR_SLOTS if s in planned]
        own = {tuple(setups.item_ids(plan, k)): k for k in (settings.get("builds") or {}).get(hero_id, {})}
        known = {i.id: i for i in plan.items}
        builds, unusable = [], []  # his builds with substat modifications, or with gear that's gone
        for b, key in zip(setups.builds_of(hero.raw), setups.keys(plan, hero.raw)):
            items = [i for n in b.get("items") or [] if (i := by_id.get(n) or known.get(n))]
            items.sort(key=lambda i: opt.GEAR_SLOTS.index(i.gear))
            if len(items) == 6 and all(i.id in by_id for i in items) and not setups.modded(b):
                builds.append((b, items))
            else:
                if not setups.modded(b):  # a modded one may share its gear with a build of ours
                    key = key or own.get(tuple(b.get("items") or []))
                unusable.append((b, key, items, opt.swaps_to_do(b, items)))
        shown = {i.id: i for i in [*now, *(i for b in builds for i in b[1]), *(i for b in unusable for i in b[2])]}

        def described(items):
            return {k: {**item_summary(i), "ownerId": i.equipped_by_id, "storage": i.storage, "gone": k not in by_id} for k, i in items.items()}
        out.update(
            saved=[{"name": b.get("name") or hero.name, "items": [i.id for i in items], "stats": opt.build_stats(unit, items, reforge)}
                   for b, items in builds],
            savedGone=[{"name": b.get("name") or hero.name, "key": key, "items": [i.id for i in items], "mods": _swaps_text({"items": items, "mods": mods}),
                        "stats": opt.build_stats(unit, [opt.swapped(i, mods[i.id]) if i.id in mods else i for i in items], reforge) if len(items) == 6 else None}
                       for b, key, items, mods in unusable], items=described(shown),
            current={"items": [i.id for i in now], "stats": opt.build_stats(unit, now, reforge)} if now else None)
        if not search:
            return out
        if wrong:  # with the form, so the page can show what to change
            return {**out, "error": wrong}
        try:
            start = time.monotonic()
            found = opt.search(gear, hero_id, status, req, seconds=SEARCH_SECONDS, stop=stop)
        except ValueError as e:
            return {**out, "error": str(e)}
        took = time.monotonic() - start
        shown.update({i.id: i for b in found.builds for i in b["items"]})
        return {**out, "seconds": round(took, 2), "complete": found.complete, "candidates": found.candidates,
                "slotItems": {s: sum(i.gear == s for i in gear.items) for s in opt.GEAR_SLOTS}, "itemCount": len(gear.items), "leftOut": left_out,
                "builds": [{"items": [i.id for i in b["items"]], "stats": b["stats"], "mods": _swaps_text(b)} for b in found.builds],
                "items": described(shown)}

    def optimize_heroes(self) -> dict:
        """What the phone page needs of the overview to find a build: who can be picked, and who wears what."""
        ov = self.overview()
        return {"loaded": bool(ov["scan"]), "heroes": [
            {**{k: h[k] for k in ("key", "heroId", "unitId", "name", "displayName", "rank", "element", "iconCode", "skills")},
             "worn": [s["current"]["ingameId"] for s in h["slots"] if s["current"]]} for h in ov["heroes"]]}

    def optimize_several(self, forms: dict):
        """Search the best build for each hero in `forms` (hero ID -> the page's filters, None = the hero's last
        search in Fribbels), the best rank in Fribbels' Heroes list first. What one hero gets, or keeps when nothing
        fits, is out of reach for the next. Yields each hero's answer when its search ends, then who else loses gear.
        Changes nothing: the page sends the builds as `keeps` once the user wants them."""
        opt = _optimizer()
        settings = self.settings()
        full = self.full_save(settings)
        plan = moves.planned(full, settings)
        gear, _ = moves.current_gear(plan, scanner.load_scan())
        heroes = [h for h in gear.heroes if h.id in forms]  # the save's order is Fribbels' rank
        if not heroes:
            raise ValueError("Tick at least one hero.")
        before = _by_owner(gear.items)
        done, chosen = [], set()
        for hero in heroes:
            out = {"heroId": hero.id}
            try:
                status, form = _base_stats(hero), forms[hero.id]
                if form is None:
                    if not (last := opt.Request.last_in_fribbels(hero.raw)):
                        raise ValueError("No filters yet. Search once on this hero's Optimize page.")
                    form = asdict(last)
                req = opt.Request.from_page(form)
                out.update(form=form)
                unit, own = opt.Unit(status, hero.raw, req.priority), _by_owner(gear.items).get(hero.id, [])
                if hero.id in before:
                    out["now"] = opt.build_stats(unit, before[hero.id], req.reforge)
                req.exclude_heroes, req.then = [*req.exclude_heroes, *done], []  # equal builds: see below, not by an earlier sort
                found = opt.search(gear, hero.id, status, req, seconds=SEARCH_SECONDS)
                # Of equally good builds the planned one, else one that takes nothing from other heroes, else the one
                # that takes the fewest pieces (of the 100 found: often many more are equally good), else the one with
                # the fewest modifications.
                kept = opt.search(Save(None, gear.heroes, own), hero.id, status, req).builds
                free = [i for p in opt.candidates(gear, hero.id, unit, req).values() for i in p if i.equipped_by_id in (None, hero.id)]
                free = opt.search(Save(None, gear.heroes, free), hero.id, status, replace(req, top=100), keep=1,
                                  seconds=SEARCH_SECONDS).builds
                pick = max(kept + free + found.builds, default=None, key=lambda b: (
                    b["stats"][req.sort], -sum(i.equipped_by_id not in (None, hero.id) for i in b["items"]), -len(b["mods"])))
                if pick is None:
                    raise ValueError(f"Nothing found within {SEARCH_SECONDS} seconds." if not found.complete else
                                     "No build fits the filters" + (" with the gear left." if done else "."))
            except ValueError as e:
                yield {**out, "error": str(e)}
                done.append(hero.id)
                continue
            items = pick["items"]
            same = pick in kept
            if not same:
                moves.add_keep(full, settings, hero.id, {i.gear: i.raw for i in items})
                owner = {i.id: i.equipped_by_id for i in moves.planned(full, settings).items}
                gear = Save(None, gear.heroes, [i if owner.get(i.id) == i.equipped_by_id else
                                                replace(i, equipped_by_id=owner.get(i.id)) for i in gear.items])
            done.append(hero.id)
            chosen.add(hero.id)
            yield {**out, "stats": pick["stats"], "complete": found.complete, "same": same, "mods": _swaps_text(pick),
                   "items": [{**item_summary(i), "storage": i.storage} for i in items]}
        after = _by_owner(gear.items)
        yield {"losers": [{"heroId": h, "left": len(after.get(h, []))} for h, items in before.items()
                          if h not in chosen and len(after.get(h, [])) < len(items)]}

    def hero_context(self, hero_key: str | None):
        """The hero's plan and the latest scan, for reading the gear list (see reader/assist.py)."""
        from e7ge.reader import assist
        hero = next((h for h in self.overview()["heroes"] if h["key"] == hero_key), None)
        if hero is None:
            raise ValueError("Pick a hero first.")
        scan = scanner.load_scan()
        if scan:
            items = [Item.from_json(d) for d in scan.get("items") or [] if isinstance(d, dict)]
            unit_names = {u.get("unitId"): u.get("name") for u in scan.get("heroes") or [] if isinstance(u, dict)}
        else:
            save = self.save()
            items, unit_names = (list(save.items) if save else []), {}
        return assist.HeroContext(hero, items, unit_names, bool(scan))

    def read_gear_list(self, hero_key: str | None, grab=None, read=None) -> dict:
        """Capture the game's gear list once and say where the hero's planned item is.
        The planned item is the one for the slot tab that's open in the game."""
        from e7ge import reader
        if read is None:
            reader.require()
        from e7ge.reader import assist, gearlist, rec
        explain = _Explainer(self, hero_key)
        if read is None:
            rec.ensure_model()
        w, h, pixels = (grab or screen.capture)()
        img = assist.to_bgr(w, h, pixels)
        result = explain((read or gearlist.read_screen)(img))
        result["image"] = assist.save_marked(assist.mark(img, result), screen.screens_dir())
        return result

    def read_shop(self, grab=None, read=None) -> dict:
        """Capture the game once and read the Secret Shop (reader/shop.py). Never clicks."""
        from e7ge import reader
        if read is None:
            reader.require()
        from e7ge.reader import assist, rec, shop
        if read is None:
            rec.ensure_model()
        w, h, pixels = (grab or screen.capture)()
        img = assist.to_bgr(w, h, pixels)
        result = (read or shop.read_shop)(img)
        result["image"] = assist.save_marked(img, screen.screens_dir())  # to check a misread against
        return result

    # --- one run at a time ---
    @contextmanager
    def _starting(self):
        """Held while a run (watch mode, one hero, several heroes) is prepared and started, or resumed.
        Preparing can take seconds (the plan of every hero) and the server answers requests side by
        side, so a second press of Start used to start a second run next to the first, which the
        page's Stop couldn't reach (live, 2026-12-07). Now a start is refused while another one is
        being prepared or while a run goes; a Stop pressed meanwhile cancels the start (`_launch`)."""
        if not self._start_lock.acquire(blocking=False):
            raise RuntimeError("A run is already starting. Wait a moment.")
        try:
            with self._runs_lock:
                self._start_cancelled = False
            busy = self._busy()
            if busy:
                raise RuntimeError(busy)
            yield
        finally:
            self._start_lock.release()

    def _busy(self) -> str | None:
        """Why a new run can't start now, or None. Watch mode only reads, so a run may replace it."""
        for run, what in ((self.fleet, "Equip several heroes"), (self.equipper, "Equipping a hero"),
                          (self.shop, "The shop refresh")):
            if run is not None and run.running:
                if getattr(run, "stopping", False):
                    return f"{what} is still stopping. Try again in a moment."
                return f"{what} is already running. Stop it first."
        return None

    @contextmanager
    def _launch(self, keep=None):
        """Inside `_starting`, right before the new run's thread starts: the other runs are stopped
        (`keep`: the one being resumed), unless Stop was pressed while this start was being prepared
        (then nothing starts)."""
        with self._runs_lock:
            if self._start_cancelled:
                raise RuntimeError("Stopped before the run began.")
            for run in (self.watcher, self.equipper, self.fleet, self.shop):
                if run is not None and run is not keep:
                    run.stop()
            yield

    def _stop_run(self, name: str) -> None:
        with self._runs_lock:
            if self._start_lock.locked():
                self._start_cancelled = True
            run = getattr(self, name)
        if run is not None:
            run.stop()

    # --- the game's size before a run ---
    def fit_game(self) -> dict | None:
        """Before a run starts (never during one): the game's picture to the gameScreen size (Henwei
        2026-12-21: his window was 988 × 556, too small to read). None when the game can't be seen;
        the run says why itself. A game still too small to read afterwards (below 1024 wide) stops the start."""
        try:
            got = screen.fit_window(*screen.game_size(appdata.load_settings()))
        except screen.ScreenError:
            return None
        from e7ge.reader import assist
        if got["width"] < assist.READ_MIN:
            raise RuntimeError(
                f"The game is {got['width']} × {got['height']}, too small for the app to read "
                f"(it needs at least {assist.READ_MIN} wide, {assist.MIN_WIDTH} to be safe), and "
                + ("it's in full screen, so the app can't resize it. Switch the game to a window"
                   if got["fullScreen"] else "the app couldn't make it bigger. Check Settings → Game → Game window "
                   "(the size runs set), or drag the game window's corner")
                + ", then start again.")
        return got

    # --- watch mode: read the game every 0.2 s (reader/watch.py) ---
    def watch_start(self, hero_key: str | None, grab=None) -> dict:
        with self._starting():
            from e7ge import reader
            reader.require()
            from e7ge.reader import rec, watch
            explain = _Explainer(self, hero_key)
            rec.ensure_model()
            from e7ge.reader import record
            watcher = watch.Watcher(explain, grab=grab, recorder=record.Recorder(screen.screens_dir()))
            with self._launch():
                self.watcher, self.watch_key = watcher, hero_key
                watcher.start()
        return self.watch_status()

    def watch_stop(self) -> dict:
        self._stop_run("watcher")
        return self.watch_status()

    def watch_status(self) -> dict:
        if self.watcher is None:
            return {"running": False, "seq": 0, "result": None, "error": None, "heroKey": None}
        return {**self.watcher.status(), "heroKey": self.watch_key}

    # --- equipping one hero (reader/equip.py) ---
    def equip_start(self, hero_key: str | None, mode: str = "guide", grab=None, read=None, inp=None,
                    undo: bool = False, nav_read=None) -> dict:
        """Guide mode shows each step for the user to do on the hero's Manage Equipment screen; live mode
        clicks (with the input layer) and first finds the hero from whatever screen the game shows
        (`navigate.HeroRun`; Henwei, 2026-12-11), if the hero is in the scan. The gear the hero wears
        before its first run is kept; `undo` equips that gear again (and forgets it once every slot is
        back). `read` reads the gear list, `nav_read` (live) any screen on the way."""
        with self._starting():
            from e7ge import reader
            if read is None:
                reader.require()
            from e7ge.reader import rec
            if read is None:
                rec.ensure_model()
            helper = self._helper()
            if mode == "live" and inp is None:
                try:
                    from e7ge import inputs
                except ImportError as e:
                    raise RuntimeError("Clicking for you needs the input layer, which isn't installed yet. "
                                       "Use Guide instead.") from e
                inp = inputs.Input(dry_run=False, presenter=helper)
            context, equipped, finished = self._equip_parts(hero_key, undo)
            if grab is None:  # resize only once the hero and its undo are known good
                self.fit_game()
            from e7ge.reader import equip
            # Live: find the hero first, when it's in the scan. Without a unit ID the app can't tell which
            # copy of a name it is (a second build of a hero owned twice), so the user opens its screen.
            if mode == "live" and self.hero_context(hero_key).hero.get("unitId"):
                from e7ge.reader import navigate

                def make(key, save_dir):
                    return equip.Equipper(context, mode="live", inp=inp, grab=grab, read=read, on_equipped=equipped,
                                          save_dir=save_dir, on_finished=finished, helper=helper)

                equipper = navigate.HeroRun(hero_key, self.hero_context, make, inp, grab=grab,
                                            read=nav_read or (lambda img: navigate.read_nav(img, read)),
                                            save_dir=self._run_dir("equip"), helper=helper)
            else:
                equipper = equip.Equipper(context, mode=mode, inp=inp, grab=grab, read=read, on_equipped=equipped,
                                          save_dir=self._run_dir("equip"), on_finished=finished, helper=helper)
            equipper.undo = undo
            with self._launch():
                self.equipper, self.equip_key = equipper, hero_key
                equipper.start()
        return self.equip_status()

    def _run_dir(self, kind: str) -> Path:
        """A new folder for one run's pictures (screens/<kind>-<time>); the oldest go."""
        from e7ge.reader import equip
        folder = screen.screens_dir()
        for old in sorted(folder.glob(f"{kind}-*"))[:-(equip.KEEP_RUNS - 1)]:
            shutil.rmtree(old, ignore_errors=True)
        return folder / time.strftime(f"{kind}-%Y-%m-%d-%H%M%S")

    def _equip_parts(self, hero_key: str | None, undo: bool = False):
        """(context, on_equipped, on_finished) for one hero's Equipper. A hero's gear before its first
        run is kept for Undo; with `undo`, that gear is the plan."""
        from e7ge.reader import equip
        ctx = self.hero_context(hero_key)  # fail now on an unknown hero
        undos = appdata.read_json(UNDO_FILE, {}) or {}
        before = None
        if undo:
            before = (undos.get(hero_key) or {}).get("slots")
            if not before:
                raise ValueError("There's nothing to undo for this hero.")
            context = lambda: equip.restore_context(self.hero_context(hero_key), before)  # noqa: E731
        else:
            if hero_key not in undos and ctx.has_scan:  # keep the first "before" until it's undone
                undos[hero_key] = {"slots": equip.worn_now(ctx), "at": time.time()}
                appdata.write_json(UNDO_FILE, undos)
            context = lambda: self.hero_context(hero_key)  # noqa: E731

        def finished(status):
            if undo and all(status["slots"].get(slot) == "done" for slot, item in before.items() if item):
                left = appdata.read_json(UNDO_FILE, {}) or {}
                left.pop(hero_key, None)
                appdata.write_json(UNDO_FILE, left)

        def equipped(item):
            ctx = self.hero_context(hero_key)
            if item is not None and ctx.hero.get("unitId"):
                scanner.record_equip(item.ingame_id, ctx.hero["unitId"])

        return context, equipped, finished

    def equip_stop(self) -> dict:
        self._stop_run("equipper")
        return self.equip_status()

    def equip_resume(self) -> dict:
        """Go on with the last one-hero run after F12, a mouse move or the game leaving the front."""
        with self._starting():
            if self.equipper is None:
                raise ValueError("There's no stopped run to resume.")
            with self._launch(keep=self.equipper):
                self.equipper.resume()
        return self.equip_status()

    def equip_status(self) -> dict:
        if self.equipper is None:
            return {"running": False, "seq": 0, "state": None, "heroKey": None}
        return {**self.equipper.status(), "heroKey": self.equip_key, "undo": getattr(self.equipper, "undo", False),
                "chibi": _helper_status(self.equipper)}

    # --- equipping several heroes in a row (reader/navigate.py) ---
    def fleet_start(self, hero_keys: list | None, grab=None, read=None, read_gear=None, inp=None,
                    open_game: bool = False) -> dict:
        """Go to each hero in turn and equip it, live. `hero_keys` None: every hero with gear to change.
        `open_game` (the phone page): nobody is at the PC, so the run opens the game and gets it ready itself."""
        with self._starting():
            return self._fleet_start(hero_keys, grab, read, read_gear, inp, open_game)

    def _game(self):
        return self.auto.game if self.auto is not None else screen.GameProcess()

    def _opener(self):
        """Makes the `shoprun.OpenGame` a run from the phone begins with."""
        from e7ge.reader import shoprun
        from e7ge.scanner import auto

        def make(inp, helper, stop):
            return shoprun.OpenGame(
                inp, helper=helper, stop=stop, game=self._game(), fit=self.fit_game, close_popups=screen.close_stove,
                start_game=lambda: auto.start_game(appdata.load_settings()), save_dir=self._run_dir("open"),
                loading=lambda: self.auto is not None and self.auto.state in (auto.WAITING, auto.CAPTURING, auto.DECODING)
                and self.auto.state)
        return make

    def fleet_heroes(self) -> dict:
        """What the phone page lists: the heroes with gear to change (as on the PC's page), and nothing else."""
        ov = self.overview()
        by_key = {h["key"]: h for h in ov["heroes"]}
        return {"loaded": bool(ov["scan"]), "heroes": [
            {"key": k, "name": by_key[k]["displayName"],
             "toEquip": sum(s["status"] in ("on_other_hero", "in_inventory") for s in by_key[k]["slots"])}
            for k in ov["toChange"]]}

    def _fleet_start(self, hero_keys, grab, read, read_gear, inp, open_game) -> dict:
        from e7ge import reader
        if read is None:
            reader.require()
        from e7ge.reader import equip, navigate, rec
        if read is None:
            rec.ensure_model()
        if hero_keys is None:
            hero_keys = [h["key"] for h in navigate.heroes_to_change(self.overview()["heroes"])]
        hero_keys = list(dict.fromkeys(hero_keys))
        if not hero_keys:
            raise ValueError("No heroes picked, or none has gear to change.")
        for key in hero_keys:
            if not self.hero_context(key).hero.get("unitId"):
                raise ValueError(f"{key} isn't in the latest scan, so the app can't find it in the game.")
        if open_game:
            self._game().to_front()  # first: a minimised game has no size to fit
        if grab is None:
            self.fit_game()
        helper = self._helper()
        if inp is None:
            try:
                from e7ge import inputs
            except ImportError as e:
                raise RuntimeError("Equipping several heroes needs the input layer, which isn't installed.") from e
            inp = inputs.Input(dry_run=False, presenter=helper)

        def make(key, save_dir):
            context, equipped, finished = self._equip_parts(key)
            return equip.Equipper(context, mode="live", inp=inp, grab=grab, read=read_gear, on_equipped=equipped,
                                  save_dir=save_dir, on_finished=finished, helper=helper)

        nav_read = read or (lambda img: navigate.read_nav(img, read_gear))
        fleet = navigate.Fleet(hero_keys, self.hero_context, make, inp, grab=grab, read=nav_read,
                               save_dir=self._run_dir("fleet"), helper=helper)
        fleet.opener = self._opener() if open_game else None
        with self._launch():
            self.fleet = fleet
            fleet.start()
        return self.fleet_status()

    def fleet_stop(self) -> dict:
        self._stop_run("fleet")
        return self.fleet_status()

    def fleet_resume(self, open_game: bool = False) -> dict:
        """Go on with the last several-heroes run, from the hero it stopped on."""
        with self._starting():
            if self.fleet is None:
                raise ValueError("There's no stopped run to resume.")
            with self._launch(keep=self.fleet):
                self.fleet.opener = self._opener() if open_game else None
                self.fleet.resume()
        return self.fleet_status()

    def fleet_status(self) -> dict:
        if self.fleet is None:
            return {"running": False, "seq": 0, "state": None, "heroes": [], "equip": None}
        return {**self.fleet.status(), "chibi": _helper_status(self.fleet)}

    # --- refreshing the Secret Shop (reader/shoprun.py) ---
    def shop_start(self, want: list, budget: int, grab=None, read=None, inp=None, game=None, check=False) -> dict:
        """Refresh the Secret Shop and buy the ticked items, until `budget` skystones are spent. From any
        screen: a closed game is started, and the run finds its way to the Secret Shop (phase 4). `check`: only read there how many skystones there are."""
        from e7ge.reader import shop, shoprun
        want = set(want or ())
        if check:
            want, budget = set(), 0
        elif not want or not want <= set(shop.WANTED):
            raise ValueError("Tick at least one item to buy.")
        elif not isinstance(budget, int) or budget < shoprun.REFRESH_COST:
            raise ValueError(f"The budget must be at least {shoprun.REFRESH_COST} skystones (one refresh).")
        with self._starting():
            from e7ge import reader
            if read is None:
                reader.require()
                from e7ge.reader import rec
                rec.ensure_model()
            if game is None and grab is None:
                game = self._game()
                game.to_front()  # first: a minimised game has no size to fit
            if grab is None:
                self.fit_game()
            helper = self._helper()
            if inp is None:
                try:
                    from e7ge import inputs
                except ImportError as e:
                    raise RuntimeError("The shop refresh needs the input layer, which isn't installed.") from e
                inp = inputs.Input(dry_run=False, presenter=helper)
            from e7ge.scanner import auto as game_start
            run = shoprun.ShopRun(want, budget, inp, grab=grab, read=read, save_dir=self._run_dir("shop"),
                                  helper=helper, history=appdata.data_dir() / shoprun.HISTORY, game=game,
                                  start_game=lambda: game_start.start_game(appdata.load_settings()),
                                  fit=None if grab is not None else self.fit_game,
                                  close_popups=None if grab is not None else screen.close_stove)
            with self._launch():
                self.shop = run
                run.start()
        return self.shop_status()

    # --- the phone page (remote.py) ---
    def remote_enable(self, on: bool, port: int) -> dict:
        cfg = remote.turn_on(port) if on else None
        settings = appdata.load_settings()
        settings.pop("remote", None)  # off: from here on no request from outside is answered
        if cfg:
            settings["remote"] = cfg
        appdata.save_settings(settings)
        if not on:
            remote.turn_off(port)
        return self.overview()

    def shop_stop(self) -> dict:
        self._stop_run("shop")
        return self.shop_status()

    def shop_resume(self) -> dict:
        with self._starting():
            if self.shop is None:
                raise ValueError("There's no stopped run to resume.")
            with self._launch(keep=self.shop):
                self.shop.resume()
        return self.shop_status()

    def shop_status(self) -> dict:
        from e7ge.reader import shoprun
        # The run's own word, not the thread's: that still closes the chibi after `running` turned False, and the
        # page asks no more once it saw that.
        st = self.shop.status() if self.shop else {"running": False, "seq": 0, "state": None}
        # the totals only between runs: the overlay strip polls this 4 times a second
        totals = None if st["running"] else shoprun.history_totals(appdata.data_dir() / shoprun.HISTORY)
        if self.shop is None:
            return {**st, "totals": totals}
        return {**st, "chibi": _helper_status(self.shop), "totals": totals}

    def export_dir(self) -> Path:
        if self.save_path is not None and self.save_path.parent.is_dir():
            return self.save_path.parent
        d = default_save_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d


def _helper_status(run) -> dict | None:
    """The chibi's state in a run's status (None: off)."""
    helper = getattr(run, "helper", None)
    return helper.status() if helper is not None and getattr(helper, "on", True) else None


class _Explainer:
    """Turns a reading into the page's result for one hero, and writes into the scan when the game
    shows that the planned item is now on this hero. Two ways to see it: the details panel shows it
    worn by this hero, or (what the game really does after Change) the Change dialog was confirmed,
    the game went back to nothing selected and the hero's square fits the planned item
    (`assist.ChangeTracker`). Then the plan is re-read, so the slot shows as equipped."""

    def __init__(self, state: AppState, hero_key: str | None, tracker=None):
        from e7ge.reader import assist
        self.state, self.key = state, hero_key
        self.ctx = state.hero_context(hero_key)
        self.tracker = tracker or assist.ChangeTracker()

    def __call__(self, shown) -> dict:
        done = self.tracker.feed(shown, self.ctx)
        result = self.ctx.explain(shown)
        if done is not None:
            target = self.ctx.target(done["slot"])
            return self._record(target, shown, result, "after the Change dialog") if target else result
        target = self.ctx.confirmed_equip(shown, result)
        return self._record(target, shown, result, "in the details panel") if target else result

    def _record(self, target, shown, result: dict, how: str) -> dict:
        unit = self.ctx.hero.get("unitId")
        if not unit or not scanner.record_equip(target.ingame_id, unit):
            return result
        self.ctx = self.state.hero_context(self.key)
        result = self.ctx.explain(shown)
        scan = scanner.load_scan() or {}
        result["messages"].insert(0, f"✓ Seen in the game ({how}): {self.ctx.hero['displayName']} now wears the "
                                     f"planned {target.gear.lower()}. Saved in the scan (item {target.ingame_id}, "
                                     f"equips seen so far: {scan.get('equipsSeen', 0)}).")
        result["recorded"] = target.gear
        result["recordedItem"] = {"gear": target.gear, "ingameId": str(target.ingame_id), "unitId": str(unit),
                                  "equipsSeen": scan.get("equipsSeen", 0), "how": how}
        return result


def _make_handler(state: AppState):
    web = resources.files("e7ge") / "web"

    class Handler(BaseHTTPRequestHandler):
        server_version = "E7GearEquipper"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _send(self, body: bytes, content_type: str, status=HTTPStatus.OK, cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Frame-Options", "DENY")  # no other site may lay its page over the buttons
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload, status=HTTPStatus.OK):
            self._send(json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", status)

        def _error(self, message, status=HTTPStatus.BAD_REQUEST):
            if self.remote and state.save_path:  # no paths to the phone; an OSError shows the path as repr does
                for path in (str(state.save_path), repr(str(state.save_path))[1:-1]):
                    message = message.replace(path, state.save_path.name)
            self._json({"error": message}, status)

        def _body_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > _MAX_UPLOAD:
                raise ValueError("File too large.")
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8-sig") or "{}")

        def _host_ok(self) -> bool:
            # A site rebinding its own name to 127.0.0.1 still sends its own Host (DNS rebinding).
            port = self.server.server_address[1]
            self.remote = False
            if self.headers.get("Host", "").lower() in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            if remote.allowed(appdata.load_settings(), self.headers, self.command, self.path.split("?", 1)[0]):
                self.remote = True  # the owner's phone, through Tailscale
                return True
            self._error("Unknown host refused.", HTTPStatus.FORBIDDEN)
            return False

        def _same_origin(self) -> bool:
            # Refuse cross-site posts: browsers send Origin on POST.
            origin = self.headers.get("Origin")
            scheme = "https" if self.remote else "http"
            return origin is None or origin == f"{scheme}://{self.headers.get('Host', '')}"

        def do_GET(self):
            if not self._host_ok():
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/overview":
                self._json(state.overview())
                return
            if path == "/api/gear":
                self._json(state.gear())
                return
            if path == "/api/gamedata/heroes":
                self._json(gamedata.all_heroes())
                return
            if path == "/api/scan/status":
                self._json(state.session.status())
                return
            if path == "/api/update/status":
                self._json(state.update_status())
                return
            if path == "/api/auto/status":
                self._json(state.auto_status())
                return
            if path == "/api/watch/status":
                self._json(state.watch_status())
                return
            if path == "/api/watch/frame.jpg":
                frame = state.watcher.frame() if state.watcher else None
                if frame:
                    self._send(frame, "image/jpeg", cache="private, max-age=60")  # the URL carries ?seq=
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return
            if path == "/api/equip/status":
                self._json(state.equip_status())
                return
            if path == "/api/equip/frame.jpg":
                frame = state.equipper.frame() if state.equipper else None
                if frame:
                    self._send(frame, "image/jpeg", cache="private, max-age=60")
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return
            if path == "/api/fleet/status":
                self._json(state.fleet_status())
                return
            if path == "/api/fleet/heroes":
                self._json(state.fleet_heroes())
                return
            if path == "/api/optimize/heroes":
                self._json(state.optimize_heroes())
                return
            if path == "/api/shop/status":
                self._json(state.shop_status())
                return
            if path in ("/api/fleet/frame.jpg", "/api/shop/frame.jpg"):
                run = state.fleet if path == "/api/fleet/frame.jpg" else state.shop
                frame = run.frame() if run else None
                if frame:
                    self._send(frame, "image/jpeg", cache="private, max-age=60")
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return
            if path == "/api/screen/size":
                try:
                    w, h = screen.window_size()
                except screen.ScreenError as e:
                    self._error(str(e), HTTPStatus.CONFLICT)
                    return
                self._json({"width": w, "height": h})
                return
            if path.startswith("/screens/"):
                name = path[len("/screens/"):]
                f = screen.screens_dir() / name
                if _SCREEN_NAME.fullmatch(name) and f.is_file():
                    self._send(f.read_bytes(), "image/png")
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if path.startswith("/icons/"):
                parts = path.split("/")
                if len(parts) == 4 and parts[2] in pictures.KINDS:
                    if found := pictures.get(parts[2], unquote(parts[3].removesuffix(".png"))):
                        self._send(*found, cache="max-age=604800")
                        return
                elif len(parts) == 4 and parts[3].endswith(".png"):
                    data = gamedata.icon_bytes(parts[2], parts[3][:-4])
                    if data:
                        self._send(data, "image/png", cache="max-age=604800")
                        return
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            home = "remote.html" if self.remote else "index.html"
            name = home if path in ("/", "") else path.lstrip("/")
            if "/" in name or name.startswith("."):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            f = web / name
            if not f.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._send(f.read_bytes(), _CONTENT_TYPES.get(Path(name).suffix, "application/octet-stream"))

        def do_POST(self):
            if not self._host_ok():
                return
            if not self._same_origin():
                self._error("Cross-origin request refused.", HTTPStatus.FORBIDDEN)
                return
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/save-path":
                    state.set_save_path(Path(self._body_json().get("path", "")).expanduser())
                    self._json(state.overview())
                elif path == "/api/upload":
                    state.set_uploaded_save(self._body_json(), self.headers.get("X-File-Name") or "save.json")
                    self._json(state.overview())
                elif path == "/api/scan/start":
                    state.session.start()
                    self._json(state.session.status())
                elif path == "/api/scan/stop":
                    state.session.stop()
                    self._json(state.session.status())
                elif path == "/api/scan/cancel":
                    state.session.cancel()
                    self._json(state.session.status())
                elif path == "/api/auto/enable":
                    self._json(state.auto_enable(bool(self._body_json().get("on"))))
                elif path == "/api/update/check":
                    if state.updater is None:
                        raise RuntimeError("Updates aren't available here.")
                    self._json(state.updater.check())
                elif path == "/api/update/apply":
                    if state.updater is None:
                        raise RuntimeError("Updates aren't available here.")
                    self._json(state.updater.apply())
                elif path == "/api/update/auto":
                    self._json(state.update_auto(bool(self._body_json().get("on"))))
                elif path == "/api/auto/reload":
                    self._json(state.auto_reload())
                elif path == "/api/scan/import":
                    scanner.import_fribbels_export(self._body_json())
                    self._json(state.overview())
                elif path == "/api/settings":
                    try:
                        target = self._update_settings(self._body_json())
                    except (AttributeError, KeyError, TypeError):
                        self._error("That change didn't arrive whole. Reload the page.", HTTPStatus.UNPROCESSABLE_ENTITY)
                        return
                    except ValueError as e:  # a move or keep that can't be done: say why, plainly
                        self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                        return
                    ov = state.overview()
                    ov["moveTargetHeroId"] = target
                    self._json(ov)
                elif path == "/api/hero-setup":
                    try:
                        self._json(state.hero_setup(str(self._body_json().get("heroId") or "")))
                    except ValueError as e:
                        self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                elif path == "/api/optimize":
                    body = self._body_json()
                    try:
                        self._json(state.optimize(str(body.get("heroId") or ""), body.get("form"),
                                                  body.get("search") is not False, str(body.get("id") or "")))
                    except ValueError as e:
                        self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                elif path == "/api/optimize/cancel":
                    state.cancel_search(str(self._body_json().get("id") or ""))
                    self._json({})
                elif path == "/api/gear":
                    body = self._body_json()
                    try:
                        values = body.get("values")
                        if values is not None and not isinstance(values, dict):
                            raise ValueError("Nothing to save.")
                        scanner.edit_gear(str(body.get("ingameId") or ""), values)
                        self._json(state.gear())
                    except ValueError as e:
                        self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                elif path == "/api/enhance":
                    goal = self._body_json().get("goal")
                    if isinstance(goal, bool) or not isinstance(goal, int) or not 0 <= goal <= 200:
                        self._error("The goal must be a whole number from 0 to 200.", HTTPStatus.UNPROCESSABLE_ENTITY)
                    else:
                        self._json(state.enhance(goal))
                elif path == "/api/optimize/use":  # the phone's way to a `keep`: nothing else of the settings
                    body = self._body_json()
                    try:
                        self._update_settings({"keep": {"heroId": body["heroId"], "gear": body["gear"], "mods": body.get("mods")}})
                    except (AttributeError, KeyError, TypeError):
                        self._error("That build didn't arrive whole. Reload the page.", HTTPStatus.UNPROCESSABLE_ENTITY)
                        return
                    except ValueError as e:
                        self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                        return
                    self._json({})
                elif path == "/api/optimize/several":
                    self._optimize_several(self._body_json())
                elif path == "/api/fribbels/path":
                    settings = appdata.load_settings()
                    text = str(self._body_json().get("path") or "").strip()
                    if text:
                        settings["fribbelsExe"] = str(fribbels.validate_exe(fribbels.clean_path(text)))
                    else:  # empty: the default install folder
                        settings.pop("fribbelsExe", None)
                    appdata.save_settings(settings)
                    self._json(state.overview())
                elif path == "/api/game/path":
                    settings = appdata.load_settings()
                    text = str(self._body_json().get("path") or "").strip()
                    if not text:  # empty: find it in Steam again
                        settings.pop("gameExe", None)
                    else:
                        exe = fribbels.clean_path(text)
                        if exe.suffix.lower() != ".exe" or not exe.is_file():
                            raise ValueError(f"{exe} isn't an exe file.")
                        settings["gameExe"] = str(exe)
                    settings.pop("gameSteamAppId", None)
                    appdata.save_settings(settings)
                    self._json(state.overview())
                elif path == "/api/export/fribbels-save":
                    self._export()
                elif path == "/api/fribbels/open":
                    self._open_fribbels(self._body_json())
                elif path == "/api/screen/fit":
                    with state._starting():  # never under a run, or one being started (409)
                        got = screen.fit_window(*screen.game_size(appdata.load_settings()))
                    self._json(got)
                elif path == "/api/screen/capture":
                    self._json(screen.save_capture(appdata.load_settings()))
                elif path == "/api/reader/gear-list":
                    self._json(state.read_gear_list(self._body_json().get("heroKey")))
                elif path == "/api/reader/shop":
                    self._json(state.read_shop())
                elif path == "/api/watch/start":
                    self._json(state.watch_start(self._body_json().get("heroKey")))
                elif path == "/api/watch/stop":
                    self._json(state.watch_stop())
                elif path == "/api/equip/start":
                    body = self._body_json()
                    mode = body.get("mode") or "guide"
                    if mode not in ("guide", "live"):
                        raise ValueError("Unknown mode.")
                    self._json(state.equip_start(body.get("heroKey"), mode, undo=bool(body.get("undo"))))
                elif path == "/api/equip/stop":
                    self._json(state.equip_stop())
                elif path == "/api/equip/resume":
                    self._json(state.equip_resume())
                elif path == "/api/fleet/start":
                    body = self._body_json()
                    keys = body.get("heroKeys")
                    if keys is not None and not (isinstance(keys, list) and all(isinstance(k, str) for k in keys)):
                        raise ValueError("heroKeys must be a list of hero keys.")
                    self._json(state.fleet_start(keys, open_game=bool(body.get("openGame"))))
                elif path == "/api/fleet/stop":
                    self._json(state.fleet_stop())
                elif path == "/api/fleet/resume":
                    self._json(state.fleet_resume(open_game=bool(self._body_json().get("openGame"))))
                elif path == "/api/shop/start":
                    body = self._body_json()
                    if body.get("check") is True:
                        self._json(state.shop_start([], 0, check=True))
                        return
                    want, budget = body.get("want"), body.get("budget")
                    if not (isinstance(want, list) and all(isinstance(k, str) for k in want)):
                        raise ValueError("want must be a list of items.")
                    if isinstance(budget, bool) or not isinstance(budget, int):
                        raise ValueError("budget must be a whole number of skystones.")
                    self._json(state.shop_start(want, budget))
                elif path == "/api/remote":
                    self._json(state.remote_enable(bool(self._body_json().get("on")), self.server.server_address[1]))
                elif path == "/api/startup":
                    desktop.start_with_windows(bool(self._body_json().get("on")))
                    self._json(state.overview())
                elif path == "/api/shop/stop":
                    self._json(state.shop_stop())
                elif path == "/api/shop/resume":
                    self._json(state.shop_resume())
                elif path.startswith("/api/chibi/"):
                    self._chibi(path[len("/api/chibi/"):], self._body_json())
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            except FileNotFoundError as e:
                self._error(str(e), HTTPStatus.NOT_FOUND)
            except CaptureError as e:
                self._error(str(e), HTTPStatus.SERVICE_UNAVAILABLE)
            except RuntimeError as e:
                self._error(str(e), HTTPStatus.CONFLICT)
            except (ValueError, UnicodeDecodeError) as e:
                self._error(f"Could not read that file: {e}", HTTPStatus.UNPROCESSABLE_ENTITY)

        def _optimize_several(self, body: dict) -> None:
            """One line of JSON per hero as its search ends. The page's Stop closes the connection, which ends it."""
            forms = body.get("forms")
            answers = state.optimize_several(forms if isinstance(forms, dict) else {})
            try:
                answer = next(answers)
            except ValueError as e:
                self._error(str(e), HTTPStatus.UNPROCESSABLE_ENTITY)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while answer:
                    self.wfile.write(json.dumps(answer).encode() + b"\n")
                    answer = next(answers, None)
            except ConnectionError:
                pass  # stopped
            except (RuntimeError, ValueError):
                traceback.print_exc()  # the page misses the last line and says so

        def _update_settings(self, body: dict):
            settings = state.settings()
            target = None
            if "nickname" in body:
                uid = str(body["nickname"].get("unitId") or "")
                name = str(body["nickname"].get("name") or "").strip()[:40]
                if not uid:
                    raise ValueError("unitId missing")
                if name:
                    settings["nicknames"][uid] = name
                else:
                    settings["nicknames"].pop(uid, None)
            if "move" in body:
                target = self._move(settings, body["move"])
                moves.follow_mods(settings, {str(body["move"].get("fromHeroId") or ""): target})
            if "addHero" in body:
                add = body["addHero"]
                target = self._bring_back(settings, str(add["heroId"])) if "heroId" in add else \
                    self._add_new(settings, str(add["name"])) if "name" in add else self._add_heroes(settings, None if add.get("all") else str(add["unitId"]))
            if "removeHero" in body:
                hero_id = str(body["removeHero"].get("heroId") or "")
                heroes = state.overview()["heroes"] if scanner.load_scan() else []  # without a gear load the units are a guess
                gone = next((h for h in heroes if h["heroId"] == hero_id), {})
                self._keep_copies(settings, heroes, {gone.get("name")})
                unit_id = gone.get("unitId")
                moves.remove_hero(state.save() or NO_SAVE, settings, hero_id, unit_id)
            if "rank" in body:
                self._rank(settings, body["rank"])
            if "undoMove" in body:
                settings["moves"] = moves.undo_move(settings.get("moves") or [], str(body["undoMove"].get("heroId") or ""))
                # A hero created only to receive a build goes again when that build goes.
                targets = {e[k] for n, k in (("moves", "targetHeroId"), ("keeps", "heroId")) for e in settings.get(n) or []}
                targets |= {*(settings.get("setups") or {}), *(settings.get("builds") or {})}
                kept = [c for c in settings.get("createdHeroes") or [] if c["id"] in targets or c.get("added")]
                gone = {c["id"] for c in settings.get("createdHeroes") or []} - {c["id"] for c in kept}
                settings["createdHeroes"] = kept
                for h in gone:
                    settings["links"].pop(h, None)
            if "keep" in body:
                self._keep(settings, body["keep"])
            if "keeps" in body:  # the builds of `optimize_several`, in its order: all of them or none
                full, scan = state.full_save(settings), scanner.load_scan() or {}
                for keep in body["keeps"]:
                    hero_id, gear = str(keep["heroId"]), self._chosen(full, scan, keep["gear"])
                    now = {i.ingame_id for i in moves.planned(full, settings).items if i.equipped_by_id == hero_id}
                    if now != {str(d["ingameId"]) for d in gear.values()}:
                        moves.add_keep(full, settings, hero_id, gear)
                    self._plan_swaps(settings, hero_id, gear, keep.get("mods"))
            if "undoMod" in body:
                (settings.get("mods") or {}).pop(str(body["undoMod"].get("ingameId") or ""), None)
            if "undoKeep" in body:
                settings["keeps"] = moves.undo_keep(settings.get("keeps") or [], str(body["undoKeep"].get("heroId") or ""),
                                                    body["undoKeep"].get("slot") or None)
            if "setup" in body:
                self._setup(settings, body["setup"])
            if "saveBuild" in body:
                self._save_build(settings, body["saveBuild"])
            if "chibi" in body:
                from e7ge.chibi import helper
                helper.update_settings(settings, body["chibi"])
            if "gameScreen" in body:
                screen.set_game_size(settings, body["gameScreen"].get("width"), body["gameScreen"].get("height"))
            if "link" in body:
                link = body["link"]
                uid = str(link.get("unitId") or "")
                hero_id = link.get("heroId")
                if not uid:
                    raise ValueError("unitId missing")
                # Unlink whatever optimizer hero pointed at this unit, then link the chosen one.
                for h, u in list(settings["links"].items()):
                    if u == uid:
                        settings["links"][h] = ""
                        if h in (settings.get("removedHeroes") or []):
                            del settings["links"][h]  # found by its name when it comes back
                if link.get("previousHeroId"):
                    settings["links"][str(link["previousHeroId"])] = str(link.get("previousUnitId") or "")  # a swap
                if hero_id:
                    settings["links"][str(hero_id)] = uid
            appdata.save_settings(settings)
            if "chibi" in body:
                state.chibi_changed(settings)
            return target

        def _create(self, settings: dict, name: str, unit_id: str | None = None) -> str:
            """Add a hero to the plan that Fribbels doesn't have, for this hero of the gear load if there is one."""
            info = gamedata.lookup(name)
            if not info:
                raise ValueError(f"No hero data for '{name}': it couldn't be downloaded, or doesn't have this hero yet.")
            ours = settings.setdefault("createdHeroes", [])
            created = moves.new_hero(name, info, unit_id, [h.id for h in (state.save() or NO_SAVE).heroes if h.name == name]
                                     + [c["id"] for c in ours if c["name"] == name])
            ours.append(created)
            self._unhide(settings, unit_id)
            if unit_id:
                for h, u in list(settings["links"].items()):
                    if u == unit_id:
                        settings["links"][h] = ""
                settings["links"][created["id"]] = unit_id
            return created["id"]

        def _bring_back(self, settings: dict, hero_id: str) -> str:
            """A hero of Fribbels' that was removed here is in the plan again, with what it has in Fribbels."""
            settings["removedHeroes"] = [h for h in settings.get("removedHeroes") or [] if h != hero_id]
            if not any(h.id == hero_id for h in state.full_save(settings).heroes):
                raise ValueError("That hero isn't in Fribbels any more. Add it again by its name.")
            self._unhide(settings, settings["links"].get(hero_id))
            return hero_id

        @staticmethod
        def _unhide(settings: dict, unit_id: str | None) -> None:
            settings["hiddenUnits"] = [u for u in settings.get("hiddenUnits") or [] if u != unit_id]

        def _add_heroes(self, settings: dict, unit_id: str | None) -> str | None:
            """Take a hero of the gear load into the plan, with the gear it wears (None: every hero that wears six
            pieces), so other heroes' builds don't take that gear for free."""
            heroes = [h for h in state.overview()["heroes"] if h["unitId"] and h["wearing" if unit_id is None else "unitId"] == (unit_id or 6)
                      and not (unit_id is None and h["removed"])]
            if not heroes:
                raise ValueError("That hero isn't in your latest scan." if unit_id is not None else "No hero wears six pieces.")
            if unit_id is not None and heroes[0]["heroId"]:
                return heroes[0]["heroId"]  # pressed twice
            worn: dict = {}
            for d in (scanner.load_scan() or {}).get("items") or []:
                if isinstance(d, dict) and d.get("ingameEquippedId"):
                    worn.setdefault(str(d["ingameEquippedId"]), []).append(d)
            if unit_id is not None and (back := self._removed_from(settings, unit_id)):
                return self._bring_back(settings, back)
            target = None
            plan = moves.planned(state.full_save(settings), settings)
            for hero in heroes:
                if hero["heroId"] or (unit_id is None and not gamedata.lookup(hero["name"])):
                    continue
                target = self._create(settings, hero["name"], hero["unitId"])
                created = settings["createdHeroes"][-1]
                created["added"] = True  # stays when a build moved to it is moved back
                if keep := moves.keep_worn(plan, created, worn.get(hero["unitId"], [])):
                    settings["keeps"] = [*(settings.get("keeps") or []), keep]
            return target

        def _add_new(self, settings: dict, name: str) -> str:
            """Take any hero of the game into the plan, also one the user doesn't own: a later gear load that has it
            links it by its name."""
            for hero in sorted((h for h in state.overview()["heroes"] if h["name"] == name), key=lambda h: not h["heroId"]):
                return hero["heroId"] or self._add_heroes(settings, hero["unitId"])  # the page was behind
            if back := self._removed_named(settings, name):
                return self._bring_back(settings, back)
            target = self._create(settings, name)
            settings["createdHeroes"][-1]["added"] = True
            return target

        @staticmethod
        def _keep_copies(settings: dict, heroes: list, names: set) -> None:
            """Write down which hero in game each build of these names has: of two builds with one name the first gets
            it, so another order or one build less would change that."""
            for h in heroes:
                if h["heroId"] and h["unitId"] and h["name"] in names:
                    settings["links"].setdefault(h["heroId"], h["unitId"])

        @staticmethod
        def _removed_from(settings: dict, unit_id: str) -> str | None:
            """The hero of Fribbels', removed here, whose build this hero in game had."""
            return next((h for h in settings.get("removedHeroes") or [] if settings["links"].get(h) == unit_id), None)

        @staticmethod
        def _removed_named(settings: dict, name: str) -> str | None:
            removed = settings.get("removedHeroes") or []
            return next((h.id for h in (state.save() or NO_SAVE).heroes if h.name == name and h.id in removed), None)

        def _rank(self, settings: dict, rank: dict) -> None:
            """Move a hero to place `rank` (1 = top) and shift the others, or `reset`: Fribbels' order again."""
            if rank.get("reset"):
                settings["heroOrder"] = []
                return
            hero_id, place = str(rank["heroId"]), rank["rank"]
            if type(place) is not int:
                raise ValueError("A rank is a whole number, 1 for the top.")
            heroes = state.full_save(settings).heroes
            order, names = [h.id for h in heroes], [h.name for h in heroes]
            if hero_id not in order:
                raise ValueError("That hero isn't in your plan.")
            self._keep_copies(settings, state.overview()["heroes"], {n for n in names if names.count(n) > 1})
            order.remove(hero_id)
            order.insert(max(place, 1) - 1, hero_id)
            settings["heroOrder"] = order

        def _move(self, settings: dict, move: dict) -> str:
            """Move a build to an optimizer hero, or to a scanned hero / game hero Fribbels doesn't have yet."""
            source = str(move.get("fromHeroId") or "")
            to_hero, unit_id = str(move.get("toHeroId") or ""), str(move.get("toUnitId") or "")
            if not to_hero and unit_id:
                unit = next((u for u in (scanner.load_scan() or {}).get("heroes") or [] if u.get("unitId") == unit_id), None)
                if unit is None:
                    raise ValueError("That hero isn't in your latest scan.")
                back = self._removed_from(settings, unit_id)
                to_hero = self._bring_back(settings, back) if back else self._create(settings, unit["name"], unit_id)
            if not to_hero:
                name = str(move.get("toNewHeroName") or "")
                back = self._removed_named(settings, name)
                to_hero = self._bring_back(settings, back) if back else self._create(settings, name)
            full = state.full_save(settings)
            if to_hero != source:  # what was chosen for the target would win over the build it gets
                settings["keeps"] = moves.undo_keep(settings.get("keeps") or [], to_hero)
            active = moves.valid_moves(full, settings.get("moves") or [], settings.get("keeps") or [])
            if any(k["heroId"] == source for k in settings.get("keeps") or []):
                # (Partly) chosen in this app: the target gets the build as shown, chosen as well.
                gear = {i.gear: i.raw for i in moves.planned(full, settings).items if i.equipped_by_id == source}
                if gear:
                    # A build that was moved here goes on with it, so the source gets its own back.
                    settings["moves"] = [m for m in settings.get("moves") or [] if m["targetHeroId"] != source]
                    moves.add_keep(full, settings, to_hero, gear)
                    return to_hero
            settings["moves"] = moves.make_move(full, active, source, to_hero)
            return to_hero

        def _keep(self, settings: dict, keep: dict) -> None:
            """Make what a hero wears in game its build, in the given slots (None = every worn slot), or
            the build chosen on the Optimize page (`gear`: slot -> in-game item ID)."""
            hero_id, unit_id = str(keep.get("heroId") or ""), str(keep.get("unitId") or "")
            scan = scanner.load_scan() or {}
            full = state.full_save(settings)
            if isinstance(keep.get("gear"), dict) and keep["gear"]:
                worn = self._chosen(full, scan, keep["gear"])
                self._plan_swaps(settings, hero_id, worn, keep.get("mods"))
                if keep.get("mods") and {str(d["ingameId"]) for d in worn.values()} <= {
                        i.ingame_id for i in moves.planned(full, settings).items if i.equipped_by_id == hero_id}:
                    return  # its planned gear, only with modifications
            elif not hero_id or not unit_id:
                raise ValueError("Pick a hero that has an optimizer build and is in your gear load.")
            else:
                worn = {d.get("gear"): d for d in scan.get("items") or []
                        if isinstance(d, dict) and str(d.get("ingameEquippedId") or "") == unit_id}
            slots = keep.get("slots")
            moves.add_keep(full, settings, hero_id, worn, list(slots) if slots else None)

        @staticmethod
        def _plan_swaps(settings: dict, hero_id: str, gear: dict, mods: dict | None) -> None:
            """Remember the substat modifications a chosen build counts on (in-game item ID -> {from, to}, the gear
            stats, and the `value` counted on), for its hero's page. What was planned for these pieces before goes; see `moves.valid_mods`."""
            ids = {str(d["ingameId"]): d for d in gear.values()}
            planned = {i: m for i, m in (settings.get("mods") or {}).items() if i not in ids}
            for i, m in (mods or {}).items():
                if i not in ids or m["from"] not in SUBSTAT_TYPES or m["to"] not in SUBSTAT_TYPES:
                    raise ValueError("Your gear changed since this search. Search again.")
                planned[i] = {"heroId": hero_id, "from": m["from"], "to": m["to"]}
                if (value := m.get("value")) is not None:  # a page still open from before there was one sends none
                    if not isinstance(value, (int, float)) or not 0 < value < 10000:
                        raise ValueError("The new substat's value isn't a number the game can give.")
                    planned[i] |= {"value": value, "level": ids[i].get("level")}  # reforged since: overview.py adds what that gives
                if m["from"] == m["to"]:
                    was = next((s.get("value") for s in ids[i].get("substats") or [] if s.get("type") == m["to"]), None)
                    planned[i]["was"] = was
                    if m.get("was", was) != was:  # rolled again in game since the search
                        del planned[i]
            settings["mods"] = planned

        @staticmethod
        def _chosen(full, scan: dict, gear: dict) -> dict:
            """Slot -> item as in the scan (or save) of a build on the Optimize page (slot -> in-game item ID)."""
            known = {str(d["ingameId"]): d for d in scan.get("items") or [i.raw for i in full.items]
                     if isinstance(d, dict) and d.get("ingameId")}
            worn = {slot: known.get(str(gid)) for slot, gid in gear.items()}
            if any(d is None or d.get("gear") != slot for slot, d in worn.items()):
                raise ValueError("Your gear changed since this search. Search again.")
            return worn

        def _setup(self, settings: dict, form: dict) -> None:
            """A hero's artifact, imprint, exclusive equipment and extra stats (`reset`: Fribbels' again)."""
            hero_id = str(form.get("heroId") or "")
            settings["setups"] = {h: s for h, s in (settings.get("setups") or {}).items() if h != hero_id}
            hero = next((h for h in state.full_save(settings).heroes if h.id == hero_id), None)
            if hero is None:
                raise ValueError("That hero isn't in your Fribbels optimizer.")
            if not form.get("reset"):
                settings["setups"][hero_id] = setups.make_setup(hero.raw, gamedata.lookup(hero.name), gamedata.artifact_data(), form)

        def _save_build(self, settings: dict, build: dict) -> None:
            """Save a build of six pieces (`gear`: slot -> in-game item ID) on a hero, rename it, or remove
            it (`name` null; `key` instead of `gear` for one whose gear is gone)."""
            hero_id, gear = str(build.get("heroId") or ""), build.get("gear")
            full = state.full_save(settings)
            hero = next((h for h in full.heroes if h.id == hero_id), None)
            if hero is None:
                raise ValueError("That hero isn't in your Fribbels optimizer.")
            key = str(build["key"]) if build.get("key") and build.get("name") is None else setups.build_key({s: str(d["ingameId"]) for s, d in self._chosen(full, scanner.load_scan() or {}, gear or {}).items()})
            if key is None:
                raise ValueError("Only a build with six pieces can be saved.")
            name = build.get("name")
            saved = settings.setdefault("builds", {})
            saved.setdefault(hero_id, {})[key] = None if name is None else str(name).strip()[:40] or hero.name

        def _export(self) -> None:
            if state.save() is None:  # loading a file without his gear would wipe Fribbels
                raise RuntimeError("There's no Fribbels save to add your builds to. Without Fribbels you don't need the export.")
            settings = state.settings()
            save = state.full_save(settings)
            active, keeps = moves.active(save, settings.get("moves") or [], settings.get("keeps") or [])
            scan = scanner.load_scan()
            data = moves.export_fribbels_save(save, active, scan, keeps)
            data["items"] += setups.missing_items(data["heroes"], data["items"], scan)
            # One file, replaced on every export (user 2026-12-05: no new file each time).
            out = state.export_dir() / EXPORT_NAME
            fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=out.name, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            appdata._replace(tmp, out)
            self._json({"path": str(out), "moves": len(active), "kept": sum(len(k["slots"]) for k in keeps),
                        "setups": len(settings.get("setups") or {}), "builds": sum(map(len, (settings.get("builds") or {}).values())),
                        "heroes": len(data["heroes"]), "items": len(data["items"])})

        def _open_fribbels(self, body: dict) -> None:
            settings = appdata.load_settings()
            if body.get("path"):
                exe = fribbels.validate_exe(fribbels.clean_path(body["path"]))
                settings["fribbelsExe"] = str(exe)
                appdata.save_settings(settings)
            else:
                exe = fribbels.find_exe(settings.get("fribbelsExe"))
                if exe is None:
                    self._json({"needsPath": True, "error": "Fribbels' optimizer wasn't found.",
                                "looked": [str(p) for p in fribbels.default_locations()]}, HTTPStatus.NOT_FOUND)
                    return
            try:
                fribbels.launch(exe)
            except OSError as e:
                self._json({"needsPath": True, "error": f"Could not start {exe}: {e}"}, HTTPStatus.NOT_FOUND)
                return
            self._json({"started": str(exe)})

        def _chibi(self, action: str, body: dict) -> None:
            """Chibi packs: install (a path to a folder or .zip, or the files of a dropped/picked folder or
            .zip, base64), remove, and opening the packs folder in Explorer."""
            try:
                self._chibi_now(action, body)
            except FileNotFoundError:
                raise  # "no such pack": a 404 like elsewhere
            except OSError as e:  # a locked or read-only file, a full disk: say so instead of dropping the request
                self._error(f"Windows refused that ({e}). Close Explorer windows showing the pack and try again.",
                            HTTPStatus.CONFLICT)

        def _chibi_now(self, action: str, body: dict) -> None:
            from e7ge.chibi import helper, pack as packs

            settings = state.settings()
            if action == "install":
                try:
                    got = _install_pack(body)
                except packs.PackError as e:
                    self._error(f"That pack can't be installed: {e}.", HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
                helper.update_settings(settings, {"pack": got.id})  # installing one means wanting to see it
                appdata.save_settings(settings)
                state.chibi_changed(settings)
                self._json({"installed": got.describe(), **self._packs(settings)})
            elif action == "remove":
                ident = str(body.get("id") or "")
                if not packs.remove(ident):
                    raise FileNotFoundError(f"There's no chibi pack \"{ident}\" to remove.")
                if helper.settings_of(settings)["pack"] == ident:
                    helper.update_settings(settings, {"pack": ""})
                    appdata.save_settings(settings)
                    state.chibi_changed(settings)
                self._json(self._packs(settings))
            elif action == "open-folder":
                folder = packs.packs_dir()
                folder.mkdir(parents=True, exist_ok=True)
                if not hasattr(os, "startfile"):
                    raise RuntimeError(f"Open {folder} yourself: this only works on Windows.")
                os.startfile(folder)  # Explorer
                self._json({"folder": str(folder)})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _packs(self, settings: dict) -> dict:
            from e7ge.chibi import helper, pack as packs

            return {"packs": packs.available(), "folder": str(packs.packs_dir()), "chibi": helper.settings_of(settings)}

    return Handler


def _install_pack(body: dict):
    """The pack from POST /api/chibi/install: `{path}` (a folder or .zip on this PC) or `{name, files: [{path,
    data}]}` (base64; one .zip file, or the files of a folder, as picked or dropped on the page)."""
    from e7ge.chibi import pack as packs

    if body.get("path"):
        source = fribbels.clean_path(body["path"])
        if not source.exists():
            raise packs.PackError(f"there's nothing at {source}")
        return packs.install(source)
    files = body.get("files")
    if not isinstance(files, list) or not files or not all(
            isinstance(f, dict) and isinstance(f.get("path"), str) and isinstance(f.get("data"), str) for f in files):
        raise packs.PackError("pick a pack folder or a .zip")
    if len(files) > packs.MAX_LOOK:
        raise packs.PackError("too many files; pick the pack's own folder")
    try:
        got = {f["path"]: base64.b64decode(f["data"], validate=True) for f in files}
    except ValueError:
        raise packs.PackError("a file didn't arrive whole; try again") from None
    if len(got) == 1 and next(iter(got)).lower().endswith(".zip"):
        name = next(iter(got))
        return packs.install(io.BytesIO(got[name]), hint=Path(name.replace("\\", "/")).stem)
    return packs.install_files(got, hint=str(body.get("name") or ""))


class _Server(ThreadingHTTPServer):
    """No address reuse: on Windows SO_REUSEADDR lets a second copy of the app take over a port
    that is in use, so the second start must fail (and then brings the open window forward)."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)  # Windows only
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def make_server(save_path: Path | None, host: str = "127.0.0.1", port: int = 8765,
                session: scanner.ScanSession | None = None, auto=None, updater=None) -> ThreadingHTTPServer:
    state = AppState(save_path, session, auto, updater)
    server = _Server((host, port), _make_handler(state))
    server.state = state  # the desktop window watches the equip run (desktop.RunGuard)
    return server
