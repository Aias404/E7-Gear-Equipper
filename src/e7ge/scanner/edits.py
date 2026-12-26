"""Gear values corrected by hand on the Gear page, laid over every gear load.

A correction holds what the game said when it was made (`was`). Once a gear load says something else (the piece was
enhanced, reforged or modified, or the decoder knows it now), the correction no longer applies.
"""

from __future__ import annotations

import threading

from e7ge import appdata
from e7ge.scanner.convert import RANK_BY_GRADE
from e7ge.stats import SET_NAMES, SUBSTAT_TYPES

EDITS_FILE = "gear-edits.json"
LOCKS_FILE = "locked.json"  # in-game IDs of the pieces no other hero's build may take
_locking = threading.Lock()  # two pieces locked at the same time: neither is lost
FIELDS = ("set", "rank", "level", "enhance", "main", "substats")


def _values(item: dict) -> dict:
    return {k: item.get(k) for k in FIELDS}


def load() -> dict:
    """In-game item ID -> {values, was}."""
    edits = appdata.read_json(EDITS_FILE, {})
    return edits if isinstance(edits, dict) else {}


def locked() -> set:
    locks = appdata.read_json(LOCKS_FILE, [])
    return set(locks) if isinstance(locks, list) else set()


def lock(ingame_ids: list, on: bool = True) -> None:
    with _locking:
        before = locked()
        if (after := before | set(ingame_ids) if on else before - set(ingame_ids)) != before:
            appdata.write_json(LOCKS_FILE, sorted(after))


def lay_over(scan: dict) -> dict:
    """The scan with the locks and the corrections that still apply; `edited` has the in-game IDs of corrected pieces."""
    edits, locks = load(), locked()
    if not edits and not locks:
        return scan
    items, edited = [], []
    for item in scan["items"]:
        edit = edits.get(str(item.get("ingameId"))) if isinstance(item, dict) else None
        if edit and edit["was"] == _values(item):
            edited.append(str(item["ingameId"]))
            item = {**item, **edit["values"]}
        if isinstance(item, dict) and str(item.get("ingameId")) in locks:
            item = {**item, "locked": True}
        items.append(item)
    return {**scan, "items": items, "edited": edited}


def put(scan: dict, ingame_id: str, values: dict | None) -> None:
    """Keep a correction for a piece of `scan` (as the game has it), or with None go back to the game's values."""
    known = {str(d.get("ingameId")): d for d in scan["items"] if isinstance(d, dict)}
    if ingame_id not in known:
        raise ValueError("That piece isn't in your latest gear load.")
    edits = {g: e for g, e in load().items() if g not in known or e["was"] == _values(known[g])}
    edits.pop(ingame_id, None)
    if values is not None:
        values, was = check(values, known[ingame_id].get("gear")), _values(known[ingame_id])
        if values != was:
            edits[ingame_id] = {"values": values, "was": was}
    appdata.write_json(EDITS_FILE, edits)


def _number(value, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{what} must be a whole number from {low} to {high}.")
    return value


def check(values: dict, gear: str) -> dict:
    """The page's values, refused when a piece can't be like that."""
    main, substats = values.get("main"), values.get("substats")
    if values.get("set") not in SET_NAMES:
        raise ValueError("Choose the set.")
    if values.get("rank") not in RANK_BY_GRADE[1:]:
        raise ValueError("Choose the rank.")
    if not isinstance(main, dict) or main.get("type") not in SUBSTAT_TYPES:
        raise ValueError("Choose the main stat.")
    fixed = {"Weapon": "Attack", "Helmet": "Health", "Armor": "Defense"}.get(gear)
    if fixed and main["type"] != fixed:
        raise ValueError(f"The main stat of this slot is always {fixed}.")
    if not isinstance(substats, list) or len(substats) > 4 or not all(isinstance(s, dict) for s in substats):
        raise ValueError("A piece has four substats at most.")
    kinds = [s.get("type") for s in substats]
    if not all(k in SUBSTAT_TYPES for k in kinds):
        raise ValueError("Choose which stat each substat is.")
    if len({main["type"], *kinds}) <= len(kinds):
        raise ValueError("Every stat can be on a piece only once.")
    if sum(s.get("modified") is True for s in substats) > 1:
        raise ValueError("Only one substat of a piece can be modified.")
    enhance = _number(values.get("enhance"), 0, 15, "Enhance")
    if enhance == 15 and len(substats) < 4:
        raise ValueError("A piece at +15 has four substats.")
    return {
        "set": values["set"], "rank": values["rank"], "enhance": enhance,
        "level": _number(values.get("level"), 1, 100, "Level"),
        "main": {"type": main["type"], "value": _number(main.get("value"), 1, 9999, "The main stat's value")},
        "substats": [{"type": s["type"], "value": _number(s.get("value"), 1, 9999, "A substat's value"),
                      "rolls": _number(s.get("rolls"), 1, 6, "Rolls"),
                      **({"modified": True} if s.get("modified") is True else {})} for s in substats],
    }


def needs_a_look(item: dict) -> bool:
    """Something the game's data didn't tell: it can only be filled in by hand."""
    main = item.get("main") or {}
    return (not item.get("level") or not item.get("set") or item.get("rank") not in RANK_BY_GRADE[1:]
            or not main.get("type") or not main.get("value")
            or (item.get("enhance") == 15 and len(item.get("substats") or []) < 4))
