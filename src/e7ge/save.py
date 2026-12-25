"""Reads a Fribbels optimizer save (autosave.json or an export) into simple objects."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from e7ge.stats import GEAR_SLOTS

# What the importer writes into ingameEquippedId for gear nobody wears ("" + undefined, etc.).
_NOT_EQUIPPED = {"", "0", "-1", "undefined", "null", "none"}


@dataclass
class Item:
    id: str
    gear: str
    set: str | None
    rank: str | None
    level: int
    enhance: int
    main: dict
    substats: list[dict]
    name: str | None
    ingame_id: str | None
    ingame_equipped_id: str | None  # in-game unit wearing it at the last scan
    equipped_by_id: str | None  # optimizer hero it is assigned to
    equipped_by_name: str | None
    storage: bool
    locked: bool
    op: list | None
    augmented: dict
    raw: dict = field(repr=False, default_factory=dict)

    @classmethod
    def from_json(cls, d: dict) -> "Item":
        ingame_equipped = d.get("ingameEquippedId")
        if ingame_equipped is not None and str(ingame_equipped).strip().lower() in _NOT_EQUIPPED:
            ingame_equipped = None
        ingame_id = d.get("ingameId")
        return cls(
            id=str(d.get("id") or ""),
            gear=d.get("gear") or "Unknown",
            set=d.get("set"),
            rank=d.get("rank"),
            level=int(d.get("level") or 0),
            enhance=int(d.get("enhance") or 0),
            main=d.get("main") or {},
            substats=d.get("substats") or [],
            name=d.get("name"),
            ingame_id=str(ingame_id) if ingame_id not in (None, "") else None,
            ingame_equipped_id=str(ingame_equipped) if ingame_equipped is not None else None,
            equipped_by_id=d.get("equippedById") or None,
            equipped_by_name=d.get("equippedByName") or None,
            storage=bool(d.get("storage")),
            locked=bool(d.get("locked")),
            op=d.get("op") or None,
            augmented=d.get("augmentedStats") or {},
            raw=d,
        )


@dataclass
class Hero:
    id: str
    name: str
    stars: int | None
    rarity: int | None
    attribute: str | None
    role: str | None
    stats: dict
    equipment: dict[str, dict]  # slot -> item json, as the optimizer stored it on the hero
    raw: dict = field(repr=False, default_factory=dict)

    @classmethod
    def from_json(cls, d: dict) -> "Hero":
        stats = {k: d.get(k) for k in ("atk", "hp", "def", "spd", "cr", "cd", "eff", "res")}
        if not stats["hp"]:  # Fribbels saves zeros for a hero without six pieces
            stats = {}
        return cls(
            id=str(d.get("id") or ""),
            name=d.get("name") or "Unknown hero",
            stars=d.get("stars"),
            rarity=d.get("rarity"),
            attribute=d.get("attribute"),
            role=d.get("role"),
            stats=stats,
            equipment={k: v for k, v in (d.get("equipment") or {}).items() if k in GEAR_SLOTS and v},
            raw=d,
        )


@dataclass
class Save:
    path: Path | None
    heroes: list[Hero]
    items: list[Item]


def documents_dir() -> Path:
    """The user's Documents folder. On Windows it can be moved (OneDrive, another drive), so ask
    Windows, like Fribbels' optimizer does; else ~/Documents."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            guid = (ctypes.c_byte * 16).from_buffer_copy(UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le)
            out = ctypes.c_wchar_p()
            shell32 = ctypes.windll.shell32
            shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE,
                                                     ctypes.POINTER(ctypes.c_wchar_p)]
            if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
                try:
                    return Path(out.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(out)
        except (AttributeError, OSError, ValueError):
            pass
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Documents"


def default_save_dir() -> Path:
    """Fribbels' default save folder: Documents/FribbelsOptimizerSaves."""
    return documents_dir() / "FribbelsOptimizerSaves"


def default_save_path() -> Path:
    return default_save_dir() / "autosave.json"


def parse_save(data: dict, path: Path | None = None) -> Save:
    if not isinstance(data, dict) or "items" not in data:
        raise ValueError("This doesn't look like a Fribbels optimizer save: no 'items' list found.")
    heroes = [Hero.from_json(h) for h in data.get("heroes") or [] if isinstance(h, dict)]
    items = [Item.from_json(i) for i in data.get("items") or [] if isinstance(i, dict)]
    return Save(path=path, heroes=heroes, items=items)


def load_save(path: str | os.PathLike) -> Save:
    p = Path(path)
    with p.open(encoding="utf-8-sig") as f:
        data = json.load(f)
    return parse_save(data, p)
