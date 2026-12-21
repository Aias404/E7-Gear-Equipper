"""Reads the gear list for one planned item and says, in plain words, what to do next.

Takes a capture of the game, reads it (gearlist.py), works out the order and scroll position
(match.py), finds the planned item in it, and checks the selected item against the plan.
Saves a copy of the capture with the planned item's square marked.
"""

from __future__ import annotations

import time
from difflib import SequenceMatcher

from e7ge.reader import gearlist, match
from e7ge.stats import stat_label

KEEP_IMAGES = 10  # marked captures kept in the screens folder
# Tested by shrinking captures: everything reads right down to 1024 × 576, the selected item's
# panel starts failing at 960 × 540. Warn below 1152 to keep a margin.
MIN_WIDTH = 1152
READ_MIN = 1024  # below this a run can't read the game: runs refuse to start (server.fit_game)


def to_bgr(width: int, height: int, bgra: bytes):
    import numpy as np
    return np.frombuffer(bgra, np.uint8).reshape(height, width, 4)[:, :, :3].copy()


def _sort_text(stat: str, descending: bool) -> str:
    if stat == match.NEWEST:
        return "newest first (Substat 1 on All)"
    return f"{stat_label(stat)}, {'highest' if descending else 'lowest'} first"


def same_hero(read: str, name: str) -> bool:
    """Whether the name read at the top of the screen is this hero's (stray characters after it are fine)."""
    # Windows OCR reads l as I ("Nil" as "NII", live 2026-12-18), so fold them as navigate's name check does.
    want, got = (match._norm(t).replace("l", "i") for t in (name, read))
    if not want or not got:
        return True  # nothing to compare: don't warn
    return got.startswith(want) or SequenceMatcher(None, got[:len(want)], want).ratio() >= 0.8


def explain(screen: gearlist.GearListScreen, items: list, target, wearer: str | None = None,
            suggested: str | None = None, hero_name: str | None = None, hero_slots: list | None = None,
            hero_stats: dict | None = None, already_worn: bool = False) -> dict:
    """Everything the page shows, from what was read. `target` is the planned item (scan copy);
    `hero_slots` and `hero_stats` are the hero's plan from the overview (for the final check).
    `already_worn`: the scan has the planned item on this hero, so there's nothing to find."""
    out = {"screen": {"isGearList": screen.is_gear_list, "slot": screen.slot, "hero": screen.hero,
                      "sortedByStat": screen.sorted_by_stat, "width": screen.width, "height": screen.height},
           "messages": [], "order": None, "target": None, "selected": None, "ok": False,
           "sortPopup": screen.sort_popup, "popupBox": None, "heroPanel": None}
    say = out["messages"].append
    if not screen.is_gear_list:
        say("This isn't the Manage Equipment screen. Open it in the game, then read again.")
        return out
    if screen.covered:
        out["covered"] = True
        if screen.dialog:
            out["dialog"] = screen.dialog
            d = screen.dialog
            cp = f" CP {d['cpBefore']:,} → {d['cpAfter']:,}." if d.get("cpBefore") and d.get("cpAfter") else ""
            say(f"The game asks you to confirm the change.{cp} Press Change in the dialog to equip it, or Cancel.")
        else:
            say("Something lies over the game screen (a dialog or a popup?), so nothing else was read. "
                "Finish or close it, then read again.")
        return out
    if screen.width < MIN_WIDTH:
        say(f"The game window is small ({screen.width} × {screen.height}); below {MIN_WIDTH} × {MIN_WIDTH * 9 // 16} "
            "the selected item's stats may be misread. Make the window bigger if the check below looks wrong.")
    # an item's details panel covers the lower half of a long name (Moro, live 2026-12-05)
    if hero_name and screen.details is None and not same_hero(screen.hero, hero_name):
        say(f"The game shows the equipment of {screen.hero.split(' ')[0] or 'another hero'}, not {hero_name}. "
            f"Open {hero_name}'s Manage Equipment screen, then read again.")
        out["wrongHero"] = True
    gear = target.gear if target else screen.slot
    if target and screen.slot and screen.slot != target.gear:
        say(f"The game shows the {screen.slot} tab; the planned item is a {target.gear.lower()}. "
            f"Open the {target.gear} tab, then read again.")
        return out

    if screen.sort_popup is not None:
        _explain_popup(screen, suggested, out, say)
    else:
        _explain_list(screen, items, None if already_worn else target, gear, suggested, out, say)

    if screen.details:
        _explain_selected(screen.details, items, target, wearer, out, say)
    elif screen.pending:
        say("Reading the left side once it stops moving…")
    elif target is not None and screen.sort_popup is None and not already_worn:
        say("No item is selected yet.")
    if screen.hero_panel:
        _explain_hero_panel(screen.hero_panel, hero_slots, hero_stats, out, say)
    return out


def _explain_popup(screen, suggested, out, say) -> None:
    p = screen.sort_popup
    if not suggested:
        say("The Substat 1 list is open. Close it (click outside it), then read again.")
        return
    label = stat_label(suggested)
    if p["stat"] == suggested and p["descending"]:
        say(f"The Substat 1 list is open with {label}, highest first, picked. Close it (click outside it), "
            "then read again.")
    elif p["stat"] == suggested:
        say(f"The Substat 1 list is open with {label} picked, but lowest first. Click the arrow next to it so "
            "▼ is white (highest first).")
        out["popupBox"] = list(gearlist.sort_option_box(suggested, gearlist._Scale(screen.width, screen.height)))
    else:
        say(f"The Substat 1 list is open. Pick {label} (marked in green), highest first.")
        out["popupBox"] = list(gearlist.sort_option_box(suggested, gearlist._Scale(screen.width, screen.height)))


def _explain_list(screen, items, target, gear, suggested, out, say) -> None:
    cells = [c.as_dict() for c in screen.cells]
    fitted = match.find_order(cells, items, gear, screen.sorted_by_stat)
    if fitted.get("found"):
        out["order"] = {"stat": fitted["stat"], "statLabel": stat_label(fitted["stat"]),
                        "descending": fitted["descending"], "sure": fitted["sure"], "score": fitted["score"],
                        "firstRow": fitted["start"] // match.PER_ROW + 1, "text": _sort_text(fitted["stat"], fitted["descending"])}
        say(f"The list is sorted by {_sort_text(fitted['stat'], fitted['descending'])}; "
            f"the top row on screen is row {fitted['start'] // match.PER_ROW + 1}."
            + ("" if fitted["sure"] else " (Not fully sure: another sort looks almost the same.)"))
        if suggested and (fitted["stat"] != suggested or not fitted["descending"]):
            say(f"Tip: sorting by {stat_label(suggested)} (highest first) puts this item nearest the top.")
    else:
        say("Couldn't tell how the list is sorted: the squares don't match the scan. If you changed gear "
            "since the last scan, scan again.")
        if suggested:
            say(f"Try sorting by {stat_label(suggested)} (Substat 1, highest first).")
        return
    if target is None:
        return
    where = match.place(cells, fitted, target)
    out["target"] = where
    if not where.get("inList"):
        say(f"The planned item isn't in this list: it has no {stat_label(fitted['stat'])} substat, so the "
            "Substat 1 filter hides it." + (f" Sort by {stat_label(suggested)} instead." if suggested else ""))
    elif where.get("onScreen"):
        say(f"The planned item is on screen (row {where['row']}, column {where['col']} of the list), "
            "marked in green. Click it, then read again to check it.")
        if not where.get("looksRight"):
            say("That square doesn't quite look like the planned item, so the scan may be out of date. "
                "Click it and read again: the check below compares the stats.")
    else:
        n = where["scrollRows"]
        say(f"The planned item is in row {where['row']}, column {where['col']}: scroll "
            f"{'down' if n > 0 else 'up'} {abs(n)} row{'s' if abs(n) != 1 else ''}.")


def _explain_selected(d, items, target, wearer, out, say) -> None:
    found = match.identify(d, items)
    sel = {"details": d, "ingameId": found.ingame_id if found else None, "isPlanned": None, "comparison": None}
    if target is not None:
        cmp = match.compare_details(d, target, wearer)
        sel["comparison"] = cmp
        sel["isPlanned"] = cmp["same"] or (found is not None and found.ingame_id == target.ingame_id)
        if sel["isPlanned"]:
            say("✓ The selected item is the planned one.")
            if cmp["wornNote"]:
                say(cmp["wornNote"])
            out["ok"] = True
        elif not cmp["complete"]:
            say("Couldn't read all of the selected item's stats; read again.")
        else:
            say("✗ The selected item isn't the planned one: " + " ".join(cmp["differences"][:3]))
    out["selected"] = sel


def _explain_hero_panel(panel, hero_slots, hero_stats, out, say) -> None:
    """The final check: every planned slot looks right at the top left, and the stats match the plan."""
    planned = {s["slot"]: s.get("item") for s in hero_slots or []}
    slots = [{"slot": slot, "matches": match.square_matches(sq, planned.get(slot)), "rank": sq.get("rank"),
              "set": sq.get("set")} for slot, sq in panel["worn"].items()]
    stats = match.compare_stats(panel["stats"], hero_stats or {})
    out["heroPanel"] = {"slots": slots, "stats": stats}
    with_plan = [s for s in slots if planned.get(s["slot"])]
    if not with_plan:
        return
    wrong = [s["slot"] for s in with_plan if s["matches"] is False]
    if wrong:
        say("Not equipped yet (the hero's square has a different rank or set): " + ", ".join(wrong) + ".")
    elif stats:
        off = [s for s in stats if not s["same"]]
        if not off:
            say("✓ Every planned item looks equipped, and the hero's stats match the optimizer's.")
            out["allDone"] = True
        else:
            say("Every planned item looks equipped. Stats that differ from the optimizer's: "
                + ", ".join(f"{s['label']} {s['game']:g} (optimizer {s['plan']:g})" for s in off)
                + ". A small difference can come from the artifact or other bonuses; a big one means an item "
                "isn't the planned one.")


class HeroContext:
    """One hero's plan and the latest scan, ready to explain any reading of the gear list.

    `hero` is the hero's entry from the overview; `items` the scan's items (or the save's);
    `unit_names` maps in-game unit IDs to hero names (empty without a scan).
    """

    def __init__(self, hero: dict, items: list, unit_names: dict, has_scan: bool):
        self.hero, self.items, self.unit_names, self.has_scan = hero, items, unit_names, has_scan
        self.by_ingame = {i.ingame_id: i for i in items if i.ingame_id}
        stats = hero.get("stats") or {}
        # Stats of a moved build are the source hero's, so they are only compared on the hero itself.
        # All zero: Fribbels hasn't worked them out for this hero.
        self.plan_stats = None if hero.get("movedFrom") or not any(stats.values()) else stats

    def slot_entry(self, slot: str | None) -> dict | None:
        return next((s for s in self.hero["slots"] if s["slot"] == slot), None)

    def target(self, slot: str | None):
        planned = (self.slot_entry(slot) or {}).get("item") or {}
        return self.by_ingame.get(planned.get("ingameId")) if planned.get("ingameId") else None

    def explain(self, shown: gearlist.GearListScreen) -> dict:
        hero = self.hero
        entry = self.slot_entry(shown.slot)
        planned = (entry or {}).get("item") or {}
        target = self.target(shown.slot)
        suggested = ((entry or {}).get("location") or {}).get("sortBy")
        wearer = self.unit_names.get(target.ingame_equipped_id) if target and target.ingame_equipped_id else None
        result = explain(shown, self.items, target, wearer if self.has_scan else None, suggested, hero["name"],
                         hero["slots"] if hero.get("hasBuild") else None, self.plan_stats,
                         already_worn=(entry or {}).get("status") == "equipped")
        if shown.is_gear_list and not shown.covered and entry is not None:
            slot = shown.slot.lower()
            first = 1 if result.get("wrongHero") else 0  # the wrong-hero warning stays on top
            if not planned:
                result["messages"].insert(first, f"{hero['displayName']} has no planned {slot}.")
            elif target is None:
                result["messages"].insert(first, f"The planned {slot} isn't in the latest scan, so it can't be "
                                                 "found in the list.")
            elif entry["status"] == "equipped":
                result["messages"].insert(first, f"{hero['displayName']} already wears the planned {slot}.")
        result["hero"] = {"key": hero["key"], "name": hero["displayName"]}
        result["planned"] = planned or None
        result["pending"] = shown.pending
        return result

    def confirmed_equip(self, shown: gearlist.GearListScreen, result: dict):
        """The planned item, if the game now shows it worn by this hero while the scan doesn't know yet.

        Seen in the details panel after pressing Change: the selected item is the planned one and
        "worn by" names this hero. Not when its previous wearer has the same name (a duplicate hero:
        the name can't tell them apart), and not without a scan or a unit ID to record it on.
        """
        sel = result.get("selected") or {}
        details = sel.get("details") or {}
        unit = self.hero.get("unitId")
        target = self.target(shown.slot)
        if not (self.has_scan and unit and target and sel.get("isPlanned") and details.get("equipped")):
            return None
        if not details.get("wornBy") or not same_hero(details["wornBy"], self.hero["name"]):
            return None
        if target.ingame_equipped_id == unit:
            return None  # the scan knows already
        before = self.unit_names.get(target.ingame_equipped_id) if target.ingame_equipped_id else None
        if before and match._norm(before) == match._norm(self.hero["name"]):
            return None
        return target


def mark(img, result: dict):
    """A copy of the capture with the planned item's square (or the option to pick) outlined."""
    import cv2
    out = img.copy()
    t = max(2, round(img.shape[1] / 500))
    where = result.get("target")
    if where and where.get("onScreen"):
        x0, y0, x1, y1 = where["box"]
        colour = (60, 200, 60) if where.get("looksRight") else (0, 160, 255)
        cv2.rectangle(out, (x0 - t, max(0, y0) - t), (x1 + t, y1 + t), colour, t)
    if result.get("popupBox"):
        x0, y0, x1, y1 = result["popupBox"]
        cv2.rectangle(out, (x0, y0), (x1, y1), (60, 200, 60), t)
    return out


def save_marked(img, folder) -> str:
    import cv2
    ok, data = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("Couldn't save the marked capture.")
    name = time.strftime("read-%Y-%m-%d-%H%M%S.png")
    n = 1
    while (folder / name).exists():
        n += 1
        name = time.strftime("read-%Y-%m-%d-%H%M%S") + f"-{n}.png"
    (folder / name).write_bytes(data.tobytes())
    for old in sorted(folder.glob("read-*.png"))[:-KEEP_IMAGES]:
        old.unlink(missing_ok=True)
    return name


class ChangeTracker:
    """Spots an equip done through the Change dialog, from a stream of readings.

    After the dialog is confirmed, the game goes back to the Weapon tab with nothing selected (seen
    on a real capture, 2026-12-05), so the details panel never shows the new wearer. So: the planned
    item (stats checked) is selected on slot S → the Change dialog → nothing selected. The item still
    selected a while after the dialog closed means Cancel. `feed` returns {"slot", "ok", "square"} once per confirmed dialog
    ("ok" is always True: the square is only logged, items look too much alike to check by it).
    """

    CANCEL_AFTER = 2.0  # seconds after the dialog closed with the item still selected: cancelled
    GIVE_UP_AFTER = 10.0  # seconds after the dialog without a readable answer

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.armed = None  # slot whose planned item is selected
        self.pending = None  # slot whose Change dialog was seen
        self.dialog = None
        self._closed_at = None

    def feed(self, shown: gearlist.GearListScreen, ctx: HeroContext) -> dict | None:
        if not shown.is_gear_list:
            return None
        now = self._clock()
        if shown.covered:
            if shown.dialog and (self.armed or self.pending):
                self.pending = self.pending or self.armed
                self.dialog, self._closed_at = shown.dialog, None
            return None
        if self.pending:
            slot = self.pending
            if self._closed_at is None:
                self._closed_at = now
            if shown.details is None and shown.hero_panel:
                # The user (2026-12-05): many items look alike, so the square isn't a check. The item's
                # stats were checked before Change; the dialog confirmed and nothing selected = done.
                square = (shown.hero_panel.get("worn") or {}).get(slot) or {}
                self.pending = self.armed = None
                return {"slot": slot, "ok": True, "square": square, "dialog": self.dialog}
            waited = now - self._closed_at
            if (shown.details is not None and waited > self.CANCEL_AFTER) or waited > self.GIVE_UP_AFTER:
                self.pending = None  # cancelled (or never answered)
            else:
                return None
        d = shown.details
        if d and shown.slot:
            target = ctx.target(shown.slot)
            self.armed = shown.slot if target is not None and match.compare_details(d, target)["same"] else None
        elif d is None and not shown.pending:
            self.armed = None
        return None
