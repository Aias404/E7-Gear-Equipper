"""Hero data (element, class, rarity, icon) and icons, downloaded from Fribbels' optimizer
repository on GitHub the first time they're needed and cached in the app's data folder.

Fribbels' repository has no license, so nothing from it is copied into this one.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from e7ge import appdata

RAW_BASE = "https://raw.githubusercontent.com/fribbels/Fribbels-Epic-7-Optimizer/main/"
HERODATA_URL = RAW_BASE + "data/cache/herodata.json"
HERODATA_MAX_AGE = 7 * 24 * 3600
ELEMENT_FILE = {"fire": "fire", "ice": "ice", "wind": "earth", "earth": "earth", "light": "light", "dark": "dark"}
ROLES = {"warrior", "knight", "assassin", "ranger", "mage", "manauser"}
GEARS = {"weapon", "helmet", "armor", "necklace", "ring", "boots"}
_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_lock = threading.Lock()
_heroes: dict | None = None
_heroes_loaded_at = 0.0


def _download(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "E7GearEquipper"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _cache_dir() -> Path:
    d = appdata.data_dir() / "cache"
    d.mkdir(exist_ok=True)
    return d


def hero_data() -> dict:
    """name -> {code, element, role, rarity, icon}. Empty when offline with no cache."""
    global _heroes, _heroes_loaded_at
    with _lock:
        if _heroes is not None and time.time() - _heroes_loaded_at < 3600:
            return _heroes
        path = _cache_dir() / "herodata.json"
        fresh = path.is_file() and time.time() - path.stat().st_mtime < HERODATA_MAX_AGE
        if not fresh:
            try:
                raw = _download(HERODATA_URL)
                json.loads(raw)
                path.write_bytes(raw)
            except (urllib.error.URLError, OSError, ValueError):
                pass  # keep using an older copy if there is one
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        _heroes = {name: _summary(v) for name, v in data.items() if isinstance(v, dict)}
        _heroes_loaded_at = time.time()
        return _heroes


def set_hero_data(data: dict) -> None:
    """For tests: use this hero data instead of downloading."""
    global _heroes, _heroes_loaded_at
    with _lock:
        _heroes = data
        _heroes_loaded_at = time.time() + 10 ** 9


def _summary(v: dict) -> dict:
    icon = ((v.get("assets") or {}).get("icon")) or ""
    return {
        "code": v.get("code"),
        "attribute": v.get("attribute"),
        "element": ELEMENT_FILE.get(v.get("attribute") or "", None),
        "role": v.get("role") if v.get("role") in ROLES else None,
        "rarity": v.get("rarity"),
        "icon": icon if icon.startswith(RAW_BASE) else None,
    }


def lookup(name: str, code: str | None = None) -> dict:
    data = hero_data()
    if name in data:
        return data[name]
    if code:
        for v in data.values():
            if v.get("code") == code:
                return v
    return {}


def icon_url(kind: str, key: str) -> str | None:
    """Only builds URLs inside Fribbels' repository, never from arbitrary input."""
    if not _SAFE.match(key or ""):
        return None
    if kind == "set":
        return RAW_BASE + f"app/assets/set{key.lower()}.png"
    if kind == "gear" and key.lower() in GEARS:
        return RAW_BASE + f"app/assets/gear{key.lower()}.png"
    if kind == "element" and key in set(ELEMENT_FILE.values()):
        return RAW_BASE + f"app/assets/element{key}.png"
    if kind == "class" and key in ROLES:
        return RAW_BASE + f"app/assets/class{key}.png"
    if kind == "hero":
        for v in hero_data().values():
            if v.get("code") == key and v.get("icon"):
                return v["icon"]
    return None


def icon_bytes(kind: str, key: str) -> bytes | None:
    url = icon_url(kind, key)
    if url is None:
        return None
    path = _cache_dir() / "icons" / kind / f"{key}.png"
    if path.is_file():
        return path.read_bytes()
    try:
        data = _download(url)
    except (urllib.error.URLError, OSError):
        return None
    if not data.startswith(b"\x89PNG"):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def all_heroes() -> list:
    """Every hero in the game, for creating a hero in the optimizer."""
    return sorted(({"name": n, "code": v.get("code"), "element": v.get("element"), "role": v.get("role"),
                    "rarity": v.get("rarity"), "hasIcon": bool(v.get("icon"))}
                   for n, v in hero_data().items()), key=lambda h: h["name"].lower())
