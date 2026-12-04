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


def to_bgr(width: int, height: int, bgra: bytes):
    import numpy as np
    return np.frombuffer(bgra, np.uint8).reshape(height, width, 4)[:, :, :3].copy()


def _sort_text(stat: str, descending: bool) -> str:
    if stat == match.NEWEST:
        return "newest first (Substat 1 on All)"
    return f"{stat_label(stat)}, {'highest' if descending else 'lowest'} first"


def same_hero(read: str, name: str) -> bool:
    """Whether the name read at the top of the screen is this hero's (stray characters after it are fine)."""
    want, got = match._norm(name), match._norm(read)
    if not want or not got:
        return True  # nothing to compare: don't warn
    return got.startswith(want) or SequenceMatcher(None, got[:len(want)], want).ratio() >= 0.8


def explain(screen: gearlist.GearListScreen, items: list, target, wearer: str | None = None,
            suggested: str | None = None, hero_name: str | None = None) -> dict:
    """Everything the page shows, from what was read. `target` is the planned item (scan copy)."""
    out = {"screen": {"isGearList": screen.is_gear_list, "slot": screen.slot, "hero": screen.hero,
                      "sortedByStat": screen.sorted_by_stat, "width": screen.width, "height": screen.height},
           "messages": [], "order": None, "target": None, "selected": None, "ok": False}
    say = out["messages"].append
    if not screen.is_gear_list:
        say("This isn't the Manage Equipment screen. Open it in the game, then read again.")
        return out
    if screen.width < MIN_WIDTH:
        say(f"The game window is small ({screen.width} × {screen.height}); below {MIN_WIDTH} × {MIN_WIDTH * 9 // 16} "
            "the selected item's stats may be misread. Make the window bigger if the check below looks wrong.")
    if hero_name and not same_hero(screen.hero, hero_name):
        say(f"The game shows the equipment of {screen.hero.split(' ')[0] or 'another hero'}, not {hero_name}. "
            f"Open {hero_name}'s Manage Equipment screen, then read again.")
        out["wrongHero"] = True
    gear = target.gear if target else screen.slot
    if target and screen.slot and screen.slot != target.gear:
        say(f"The game shows the {screen.slot} tab; the planned item is a {target.gear.lower()}. "
            f"Open the {target.gear} tab, then read again.")
        return out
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

    if target is not None and fitted.get("found"):
        where = match.place(cells, fitted, target)
        out["target"] = where
        if not where.get("inList"):
            say(f"The planned item isn't in this list: it has no {stat_label(fitted['stat'])} substat, so the "
                "Substat 1 filter hides it."
                + (f" Sort by {stat_label(suggested)} instead." if suggested else ""))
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

    if screen.details:
        d = screen.details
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
    elif target is not None:
        say("No item is selected yet.")
    return out


def mark(img, where: dict | None):
    """A copy of the capture with the planned item's square outlined."""
    import cv2
    out = img.copy()
    if where and where.get("onScreen"):
        x0, y0, x1, y1 = where["box"]
        colour = (60, 200, 60) if where.get("looksRight") else (0, 160, 255)
        t = max(2, round(img.shape[1] / 500))
        cv2.rectangle(out, (x0 - t, max(0, y0) - t), (x1 + t, y1 + t), colour, t)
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
