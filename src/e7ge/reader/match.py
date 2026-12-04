"""Matches what was read from the gear list to the scan and the plan. Pure Python.

1. Which order is the list in? Every possible order (each substat, high-to-low and low-to-high,
   plus newest first) is tried at every scroll position, and the one whose items look most
   like the squares on screen wins. So the sort is worked out, not assumed.
2. Where is the planned item in that order? On screen (row and column on screen), or how many
   rows to scroll.
3. Is the selected item the planned one? The details panel is compared with the item, stat by
   stat. The position hints come from the scan and can be off (gear changed since the scan, or
   the game orders ties differently), so this check is what makes sure the right item is equipped.
"""

from __future__ import annotations

from e7ge.locator import _id_key, substat_value
from e7ge.save import Item
from e7ge.stats import SUBSTAT_TYPES, stat_label

PER_ROW = 5
NEWEST = "newest"  # Substat 1 on "All": the list is in acquisition order


def orders(items: list, gear: str) -> dict:
    """(stat or NEWEST, descending) -> items of this slot in that order, as the game lists them."""
    slot = [i for i in items if i.gear == gear and i.ingame_id and not i.storage]
    out = {(NEWEST, True): sorted(slot, key=lambda i: -_id_key(i))}
    for stat in SUBSTAT_TYPES:
        having = [i for i in slot if substat_value(i, stat) > 0]  # the filter hides items without it
        down = sorted(having, key=lambda i: (-substat_value(i, stat), -_id_key(i)))
        out[(stat, True)] = down
        out[(stat, False)] = sorted(having, key=lambda i: (substat_value(i, stat), -_id_key(i)))
    return out


def main_text(item: Item) -> str | None:
    main = item.main or {}
    value = main.get("value")
    if value is None:
        return None
    number = str(int(round(float(value))))
    return number + "%" if str(main.get("type", "")).endswith("Percent") else number


def cell_score(cell: dict, item: Item | None) -> tuple:
    """(points, possible points) for how well a square fits an item (None: past the list's end)."""
    if cell.get("empty"):
        return (2.0, 2.0) if item is None else (-2.0, 2.0)
    if item is None:
        return -2.0, 2.0
    points = possible = 0.0
    for key, weight, expected in (
        ("set", 1.5, item.set),
        ("worn", 1.0, bool(item.ingame_equipped_id)),
        ("rank", 1.0, item.rank),
        ("main", 1.0, main_text(item)),
    ):
        seen = cell.get(key)
        if seen is None or expected is None:
            continue
        possible += weight
        points += weight if seen == expected else -weight
    return points, possible


def fit(cells: list, ordered: list) -> tuple:
    """Best (score 0-1, start index) of the first square on screen within an ordered list."""
    if not cells:
        return 0.0, 0
    first_row = min(c["row"] for c in cells)
    best = (-1.0, 0)
    for start in range(0, max(1, len(ordered)), PER_ROW):
        points = possible = 0.0
        for c in cells:
            i = start + (c["row"] - first_row) * PER_ROW + c["col"]
            p, q = cell_score(c, ordered[i] if i < len(ordered) else None)
            points += p
            possible += q
        if possible:
            score = points / possible
            if score > best[0]:
                best = (score, start)
    return best


def find_order(cells: list, items: list, gear: str, sorted_by_stat: bool | None = None) -> dict:
    """Which order and scroll position fit the squares best, and how sure that is."""
    candidates = []
    for key, ordered in orders(items, gear).items():
        if sorted_by_stat is True and key[0] == NEWEST:
            continue
        if sorted_by_stat is False and key[0] != NEWEST:
            continue
        score, start = fit(cells, ordered)
        candidates.append((score, key, start, ordered))
    candidates.sort(key=lambda c: -c[0])
    if not candidates:
        return {"found": False}
    score, (stat, descending), start, ordered = candidates[0]
    # Orders that fit (almost) as well are a different stat giving the same squares: not a doubt.
    rivals = [c for c in candidates[1:] if c[0] > score - 0.15 and
              [i.ingame_id for i in c[3][c[2]:c[2] + len(cells)]] != [i.ingame_id for i in ordered[start:start + len(cells)]]]
    return {"found": score >= 0.5, "score": round(score, 3), "sure": score >= 0.5 and not rivals,
            "stat": stat, "descending": descending, "start": start, "ordered": ordered,
            "rivals": [{"stat": c[1][0], "descending": c[1][1], "score": round(c[0], 3)} for c in rivals[:3]]}


def place(cells: list, fitted: dict, target: Item) -> dict:
    """Where the target is relative to the screen: the square it's on, or rows to scroll."""
    ordered = fitted.get("ordered") or []
    index = next((n for n, i in enumerate(ordered) if i.ingame_id == target.ingame_id), None)
    if index is None:
        return {"inList": False}
    first_row = min(c["row"] for c in cells)
    rows_on_screen = sorted({c["row"] for c in cells})
    start_row = fitted["start"] // PER_ROW
    row = index // PER_ROW
    screen_row = row - start_row + first_row
    out = {"inList": True, "index": index, "row": row + 1, "col": index % PER_ROW + 1}
    if screen_row in rows_on_screen:
        cell = next(c for c in cells if c["row"] == screen_row and c["col"] == index % PER_ROW)
        p, q = cell_score(cell, target)
        out.update(onScreen=True, box=cell["box"], looksRight=(q == 0 or p / q >= 0.5))
    else:
        out.update(onScreen=False, scrollRows=screen_row - (rows_on_screen[0] if screen_row < rows_on_screen[0]
                                                            else rows_on_screen[-1]))
    return out


def _close(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) < 0.51


def compare_details(details: dict, item: Item, wearer_name: str | None = None) -> dict:
    """Is the selected item (read from its details panel) this item? Lists every difference."""
    diffs = []
    if details.get("gear") and details["gear"] != item.gear:
        diffs.append(f"It's a {details['gear'].lower()}, the plan is a {item.gear.lower()}.")
    if details.get("rank") and item.rank and details["rank"] != item.rank:
        diffs.append(f"Rank is {details['rank']}, the plan's is {item.rank}.")
    if details.get("set") and item.set and details["set"] != item.set:
        diffs.append(f"Set is {details['set'][:-3]}, the plan's is {item.set[:-3]}.")
    main, want = details.get("main"), item.main or {}
    if main and want.get("type") and (main["type"] != want["type"] or not _close(main["value"], want.get("value", 0))):
        diffs.append(f"Main stat is {stat_label(main['type'])} {main['value']:g}, the plan's is "
                     f"{stat_label(want['type'])} {float(want.get('value') or 0):g}.")
    seen = {s["type"]: s["value"] for s in details.get("substats") or []}
    planned = {s.get("type"): s.get("value") for s in item.substats if s.get("type")}
    for stat, value in planned.items():
        if stat not in seen:
            diffs.append(f"No {stat_label(stat)} substat; the plan's item has {stat_label(stat)} {float(value or 0):g}.")
        elif not _close(seen[stat], value or 0):
            diffs.append(f"{stat_label(stat)} is {seen[stat]:g}, the plan's item has {float(value or 0):g}.")
    for stat, value in seen.items():
        if stat not in planned:
            diffs.append(f"Has {stat_label(stat)} {value:g}, which the plan's item doesn't.")
    read_all = len(seen) >= len(planned) and main is not None
    worn_note = None
    if wearer_name is not None and details.get("wornBy") is not None and \
            _norm(details["wornBy"]) != _norm(wearer_name):
        worn_note = f"Worn by {details['wornBy']}; the scan had it on {wearer_name}."
    elif wearer_name is not None and details.get("equipped") is False:
        worn_note = f"Nobody wears it; the scan had it on {wearer_name}."
    return {"same": not diffs and read_all, "differences": diffs, "complete": read_all, "wornNote": worn_note}


HERO_STAT_LABELS = {"atk": "Attack", "def": "Defense", "hp": "Health", "spd": "Speed", "cr": "Crit Chance",
                    "cd": "Crit Damage", "eff": "Effectiveness", "res": "Effect Resistance"}
PERCENT_STATS = {"cr", "cd", "eff", "res"}


def compare_stats(game: dict, plan: dict) -> list:
    """The hero's stats in game next to the optimizer's for the build (rounding allowed)."""
    out = []
    for key, label in HERO_STAT_LABELS.items():
        seen, want = game.get(key), plan.get(key)
        if seen is None or want is None:
            continue
        same = abs(float(seen) - float(want)) <= (0.5 if key in PERCENT_STATS else 1)
        out.append({"key": key, "label": label, "game": seen, "plan": want, "same": same,
                    "percent": key in PERCENT_STATS})
    return out


def square_matches(square: dict, planned: dict | None) -> bool | None:
    """Could the hero's square for a slot (rank and set read at the top left) be the planned item?
    False is certain (a different rank or set); True only means nothing contradicts it."""
    if not planned:
        return None
    checks = []
    if square.get("rank") and planned.get("rank"):
        checks.append(square["rank"] == planned["rank"])
    if square.get("set") and planned.get("setKey"):
        checks.append(square["set"][:-3].lower() == planned["setKey"])
    return all(checks) if checks else None


def _norm(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def identify(details: dict, items: list) -> Item | None:
    """The scanned item the details panel shows (same slot, main stat and substats), if exactly one."""
    seen = {s["type"]: s["value"] for s in details.get("substats") or []}
    if not seen:
        return None
    found = []
    for item in items:
        if details.get("gear") and item.gear != details["gear"]:
            continue
        planned = {s.get("type"): s.get("value") for s in item.substats if s.get("type")}
        if set(planned) == set(seen) and all(_close(seen[k], planned[k] or 0) for k in seen):
            found.append(item)
    return found[0] if len(found) == 1 else None
