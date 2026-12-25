"""Hero data (element, class, rarity, icon) and icons, downloaded from Fribbels' optimizer
repository on GitHub the first time they're needed and cached in the app's data folder.

Fribbels' repository has no license, so nothing from it is copied into this one.
"""

from __future__ import annotations

import http.client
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
ARTIFACTS_URL = RAW_BASE + "data/cache/artifactdata.json"
HERODATA_MAX_AGE = 24 * 3600  # a hero just released can be added to the plan the next day
MAX_BYTES = 20_000_000  # a picture or list is never bigger
MISSING_RETRY = 3600  # a hero not in the data: download it again at most this often
ELEMENT_FILE = {"fire": "fire", "ice": "ice", "wind": "earth", "earth": "earth", "light": "light", "dark": "dark",
                "aether": "aether"}
AETHER_ICON = "https://raw.githubusercontent.com/CeciliaBot/E7Assets-Temp/main/assets/img/cm_icon_proaether.png"  # Fribbels has none
ROLES = {"warrior", "knight", "assassin", "ranger", "mage", "manauser"}
GEARS = {"weapon", "helmet", "armor", "necklace", "ring", "boots"}
_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_lock = threading.Lock()
_heroes: dict | None = None
_heroes_loaded_at = 0.0
_last_forced = 0.0
_artifacts: dict | None = None
_artifacts_loaded_at = 0.0


def _download(url: str, timeout: float = 20, limit: float = 120) -> bytes:
    """`timeout` is for each read, `limit` for the whole download. An answer that breaks off is a URLError too."""
    req = urllib.request.Request(url, headers={"User-Agent": "E7GearEquipper"})
    end, data = time.monotonic() + limit, bytearray()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            while part := r.read1(65536):
                data += part
                if time.monotonic() > end or len(data) > MAX_BYTES:
                    raise urllib.error.URLError("too slow or too big")
            if r.length:
                raise urllib.error.URLError("the answer broke off")
    except http.client.HTTPException as e:
        raise urllib.error.URLError(e) from e
    return bytes(data)


def _cache_dir() -> Path:
    d = appdata.data_dir() / "cache"
    d.mkdir(exist_ok=True)
    return d


def _cached_json(url: str, force: bool = False) -> dict:
    """The file at `url`, downloaded again once a day or with `force`. {} when offline with no copy."""
    path = _cache_dir() / url.rsplit("/", 1)[1]
    if force or not path.is_file() or time.time() - path.stat().st_mtime >= HERODATA_MAX_AGE:
        try:
            raw = _download(url)
            json.loads(raw)
            path.write_bytes(raw)
        except (urllib.error.URLError, OSError, ValueError):
            pass  # keep using an older copy if there is one
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def artifact_data() -> dict:
    """name -> {role ("" = any class), stats: {attack, health, defense} at level 0}."""
    global _artifacts, _artifacts_loaded_at
    with _lock:
        if _artifacts is None or time.time() - _artifacts_loaded_at >= 3600:
            _artifacts = {n: v for n, v in _cached_json(ARTIFACTS_URL).items() if isinstance(v, dict)}
            _artifacts_loaded_at = time.time()
        return _artifacts


def hero_data(force: bool = False) -> dict:
    """name -> {code, element, role, rarity, icon, status}. Empty when offline with no cache.

    Downloaded again once a day, or right away (`force`) when a hero isn't in it: a newly
    released hero shows up as soon as Fribbels' repository has it."""
    global _heroes, _heroes_loaded_at
    with _lock:
        if not force and _heroes is not None and time.time() - _heroes_loaded_at < 3600:
            return _heroes
        data = _cached_json(HERODATA_URL, force)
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
        # For the optimizer: base stats, and what the damage of each skill that deals any is made of (s1, s2, s3).
        "status": {**v["calculatedStatus"], "skills": {
            n.lower(): s for n, s in (v.get("skills") or {}).items() if n in ("S1", "S2", "S3") and s.get("pow")
            and any(s.get(k) for k in ("rate", "selfHpScaling", "selfDefScaling"))}} if v.get("calculatedStatus") else None,
        "imprint": v.get("self_devotion"),  # {type, grades: {grade: value}}
        "ee": (next(iter(v.get("ex_equip") or []), None) or {}).get("stat"),  # exclusive equipment: {type, lowest value}
    }


def _find(data: dict, name: str, code: str | None) -> dict | None:
    if name in data:
        return data[name]
    if code:
        for v in data.values():
            if v.get("code") == code:
                return v
    return None


def _refresh_for_missing() -> dict | None:
    """Download the hero data again for a hero it lacks, at most once per MISSING_RETRY."""
    global _last_forced
    with _lock:
        if _heroes_loaded_at > time.time() + 10 ** 8:  # set_hero_data (tests)
            return None
        if time.time() - _last_forced < MISSING_RETRY:
            return None
        _last_forced = time.time()
    return hero_data(force=True)


def lookup(name: str, code: str | None = None) -> dict:
    found = _find(hero_data(), name, code)
    if found is None and name:
        data = _refresh_for_missing()
        found = _find(data, name, code) if data else None
    return found or {}


def icon_url(kind: str, key: str) -> str | None:
    """Only builds URLs inside Fribbels' repository (and one fixed one), never from arbitrary input."""
    if not _SAFE.match(key or ""):
        return None
    if kind == "set":
        return RAW_BASE + f"app/assets/set{key.lower()}.png"
    if kind == "gear" and key.lower() in GEARS:
        return RAW_BASE + f"app/assets/gear{key.lower()}.png"
    if (kind, key) == ("element", "aether"):
        return AETHER_ICON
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
