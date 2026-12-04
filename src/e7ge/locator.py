"""Where an item sits in the in-game gear list.

Port of Fribbels' app/js/lib/locator.js: among all items of the same slot that are not in
storage, sort by one substat (highest first, newest item first on ties) and take the
substat that puts the item closest to the top. The row and column follow from how many
items fit in one row of the in-game list (Fribbels' "locator width" setting, default 5).

Ranks are computed once per (slot, substat) so a whole save is located in one pass.
"""

from __future__ import annotations

from dataclasses import dataclass

from e7ge.save import Item
from e7ge.stats import OP_STAT_TO_TYPE, SUBSTAT_TYPES


@dataclass(frozen=True)
class Location:
    substat: str  # the stat to sort the in-game list by
    index: int  # 0-based position in that sorted list
    total: int  # items in that list

    def row_col(self, width: int) -> tuple[int, int]:
        width = max(1, int(width))
        return self.index // width + 1, self.index % width + 1


def substat_value(item: Item, stat_type: str) -> float:
    """The substat's value, from the raw in-game numbers when the scan kept them."""
    if item.op:
        total = 0.0
        for entry in item.op[1:]:
            if isinstance(entry, (list, tuple)) and len(entry) >= 2 and OP_STAT_TO_TYPE.get(entry[0]) == stat_type:
                try:
                    total += float(entry[1])
                except (TypeError, ValueError):
                    pass
        return total
    value = item.augmented.get(stat_type)
    if value is None:
        value = sum(s.get("value") or 0 for s in item.substats if s.get("type") == stat_type)
    return float(value or 0)


def _id_key(item: Item) -> int:
    try:
        return int(item.ingame_id)
    except (TypeError, ValueError):
        return -1


class Locator:
    def __init__(self, items: list[Item]):
        self._ranks: dict[tuple[str, str], dict[str, int]] = {}
        self._totals: dict[str, int] = {}
        by_slot: dict[str, list[Item]] = {}
        for item in items:
            if item.ingame_id and not item.storage:
                by_slot.setdefault(item.gear, []).append(item)
        for gear, slot_items in by_slot.items():
            self._totals[gear] = len(slot_items)
            for stat in SUBSTAT_TYPES:
                ordered = sorted(slot_items, key=lambda i: (-substat_value(i, stat), -_id_key(i)))
                self._ranks[(gear, stat)] = {i.ingame_id: n for n, i in enumerate(ordered)}

    def locate(self, item: Item) -> Location | None:
        """Best sort for this item, or None if it can't be located (not scanned, or in storage)."""
        if not item.ingame_id or item.storage:
            return None
        best: Location | None = None
        for sub in item.substats:
            stat = sub.get("type")
            ranks = self._ranks.get((item.gear, stat))
            if not ranks or item.ingame_id not in ranks:
                continue
            index = ranks[item.ingame_id]
            if best is None or index < best.index:
                best = Location(substat=stat, index=index, total=self._totals[item.gear])
        return best
