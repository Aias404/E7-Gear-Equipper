"""Epic Seven's own pictures for the page: heroes (still and moving), artifacts, a place, emotes, items and stats.

They come from E7 Codex (an archive of the game's files), CeciliaBot and Fribbels' repository, are downloaded the
first time a page shows them and are cached in the app's data folder. The art is the game's (Smilegate and Super
Creative), so none of it is in this repository. Every picture is decoration: the page works without them.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
import urllib.error
import zlib
from urllib.parse import urlsplit

from e7ge import appdata, gamedata

CODEX = "https://e7codex.com/"
CECILIA = "https://raw.githubusercontent.com/CeciliaBot/E7Assets-Temp/main/assets/item/"
_EMOTES = CODEX + "assets/_emotes/"
FIXED = {
    "scene": {"hero": CODEX + "assets/_wallpapers/story/chiefsoffice.png"},
    "emote": {"done": _EMOTES + "c1001_goodjob_001.png", "stopped": _EMOTES + "c1005_panic_001.png"},
    "item": {"covenant": CECILIA + "token_ticket_rare.png", "mystic": CECILIA + "token_ticket_special.png",
             "friendship": CECILIA + "token_friendpoint.png", "skystone": CECILIA + "token_crystal.png",
             "gold": CECILIA + "token_gold.png"},
    "stat": {k: f"{gamedata.RAW_BASE}app/assets/stat{k}_dt.png" for k in ("atk", "hp", "def", "spd", "cr", "cd", "eff", "res")},
}
# Of a hero (key: its code), out of E7 Codex's list: the drawing, and the game's Spine rig of it (web/rig.js plays it).
# Of an artifact (key: its name): the wide picture and the whole card.
_FIELDS = {"art": "pose_webp", "rig": "spine", "skin": "spine", "artifact": "art_lobby", "card": "art_full"}
KINDS = {*FIXED, *_FIELDS, "banner"}
TIMEOUT, LIMIT = 8, 15  # seconds for an answer and for a whole picture: a slow site mustn't keep the page's few connections busy
LIST_WAIT = 3  # seconds a picture waits while another one is downloading the list
RETRY = 300  # seconds a site that didn't answer is left alone
_PATH = re.compile(r"assets/\w+/\w+\.(webp|jpg|png|json)", re.ASCII)
_TYPES = ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b'{"bones"', "application/json"))

_lock = threading.Lock()  # one codex list at a time
_lists: dict = {}  # file name -> (read at, list)
_down: dict = {}  # host -> when it last didn't answer


def _type(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((t for magic, t in _TYPES if data.startswith(magic)), None)


def _download(url: str) -> bytes | None:
    host = urlsplit(url).netloc
    if time.time() - _down.get(host, 0) < RETRY:
        return None
    try:
        return gamedata._download(url, timeout=TIMEOUT, limit=LIMIT)
    except urllib.error.HTTPError:
        return None  # the site is there, this picture isn't
    except (urllib.error.URLError, OSError):
        _down[host] = time.time()
        return None


def _codex(name: str) -> list:
    """E7 Codex's list `name` ("units", "artifacts"), downloaded again once a day. [] when there is none."""
    if not _lock.acquire(timeout=LIST_WAIT):
        return []
    try:
        at, rows = _lists.get(name, (0, []))
        if time.time() - at < (3600 if rows else RETRY):
            return rows
        path = appdata.data_dir() / "cache" / f"codex-{name}.json"
        old = path.is_file()
        if not old or time.time() - path.stat().st_mtime >= gamedata.HERODATA_MAX_AGE:
            raw = _download(f"{CODEX}data/{name}.json")
            try:
                if raw and (new := json.loads(raw)) and isinstance(new, list):
                    path.parent.mkdir(exist_ok=True)
                    appdata.write_bytes(f"cache/{path.name}", raw)
            except (ValueError, RecursionError):
                pass
        try:
            rows = [r for r in json.loads(path.read_text(encoding="utf-8")) if isinstance(r, dict)]
        except (OSError, ValueError):
            rows = []
        _lists[name] = (time.time(), rows)
        return rows
    finally:
        _lock.release()


def _plain(name) -> str:
    return re.sub(r"\W", "", str(name or "")).casefold()  # the lists differ in quotes and capitals


def url_of(kind: str, key: str) -> str | None:
    """The picture's address. The rig and skin of "<code>.1" are the first one drawn over the hero's own."""
    code, _, layer = key.partition(".") if kind in ("rig", "skin") else (key, "", "0")
    return dict(zip("0123456789", _urls(kind, code))).get(layer or "0")


def _urls(kind: str, key: str) -> list[str]:
    """From the fixed list above, or checked paths out of E7 Codex's lists. More than one: a hero of several rigs
    on top of each other. All out of one look at the list, which can be busy the next time."""
    if kind in FIXED:
        return [FIXED[kind][key]] if key in FIXED[kind] else []
    if kind not in KINDS or not key:
        return []
    if kind in ("artifact", "card"):
        rows, plain = _codex("artifacts"), _plain(key)
        fits = (lambda r: plain and _plain(r.get("name")) == plain,)
    else:
        name = next((n for n, v in gamedata.hero_data().items() if v.get("code") == key), None)
        if name is None or not gamedata._SAFE.match(key):
            return []
        if kind == "banner":
            return [f"{gamedata.RAW_BASE}data/cachedimages/{key}_l.png"]
        rows = _codex("units")
        fits = (lambda r: r.get("id") == key, lambda r: r.get("id") == f"{key}_1", lambda r: _plain(r.get("name")) == _plain(name))
    for row in (r for fit in fits for r in rows if fit(r)):
        path = row.get(_FIELDS[kind])
        if kind in ("rig", "skin"):
            path = path[0].get("json") if isinstance(path, list) and path and isinstance(path[0], dict) else None
        if isinstance(path, str) and _PATH.fullmatch(path):
            paths = [path]
            if kind in ("rig", "skin") and isinstance(row.get("layers"), list):
                paths += [f"assets/{over}/{over}.json" for over in row["layers"]]
            return [CODEX + (p.removesuffix(".json") + ".png" if kind == "skin" else p) for p in paths if _PATH.fullmatch(p)]
    return []


def _numbers(text: str) -> list[int]:
    return [int(n) for n in text.split(",")]


def _rig(data: bytes, atlas: bytes) -> bytes:
    """What web/rig.js needs of a Spine rig: the skeleton, the pictures of the normal look, the idle animation, and
    where each picture is in the texture. ValueError when the rig isn't like that."""
    try:
        rig, parts, name = json.loads(data), {}, None
        for line in atlas.decode("utf-8").splitlines():
            if ":" in line:
                field, value = line.split(":", 1)
                parts[name][field.strip()] = value.strip()
            elif line.strip():
                name = line.strip()
                parts[name] = {}
        page = parts.pop(next(iter(parts)))
        idle = rig["animations"].get("idle") or next(iter(rig["animations"].values()))
        skins = {s["name"]: s.get("attachments", {}) for s in rig["skins"]}  # Psyche has empty ones
        old = "ffd" in idle  # rigs converted from Spine 2.1
        shapes, bends = {}, {}
        for skin in ("default", "normal"):  # "normal": the face that isn't angry, sad, …
            for slot, pictures in skins.get(skin, {}).items():
                shapes.setdefault(slot, {}).update(pictures)
            for slot, pictures in idle.get("ffd" if old else "deform", {}).get(skin, {}).items():
                bends.setdefault(slot, {}).update(pictures)
        for slot, pictures in bends.items() if old else ():
            for name, keys in pictures.items():
                shape = shapes[slot][name]
                if len(shape["vertices"]) == len(shape["uvs"]):  # these hold whole places, not changes
                    for k in keys:
                        k["vertices"] = [a - b for a, b in zip(k.get("vertices") or [], shape["vertices"][k.get("offset", 0):])]
        return json.dumps({
            "bones": rig["bones"], "slots": rig["slots"], "transform": rig.get("transform", []), "shapes": shapes,
            "size": _numbers(page["size"]),
            "regions": {n: [*_numbers(p["xy"]), *_numbers(p["size"]), *_numbers(p["orig"]), *_numbers(p["offset"]),
                            p.get("rotate") in ("true", "90")] for n, p in parts.items()},
            "idle": {"bones": idle.get("bones", {}), "slots": idle.get("slots", {}), "deform": bends},
        }, separators=(",", ":")).encode()
    except (LookupError, TypeError, AttributeError, StopIteration, RecursionError) as e:
        raise ValueError(f"not a rig: {e!r}") from e


def _layered(urls: list[str]) -> bytes | None:
    """The rig at the first address, with the ones to draw over it in "layers". None unless all of them are there."""
    rigs = []
    for url in urls:
        if not (data := _download(url)):
            return None
        try:
            rigs.append(_rig(data, _download(url.removesuffix("json") + "atlas") or b""))
        except ValueError:
            return None
    if len(rigs) == 1:
        return rigs[0]
    return rigs[0][:-1] + b',"layers":[' + b",".join(rigs[1:]) + b"]}"


def get(kind: str, key: str) -> tuple[bytes, str] | None:
    """The picture (or rig) and its content type, or None when it can't be had."""
    urls = _urls(kind, key) if kind == "rig" else [url] if (url := url_of(kind, key)) else []
    if not urls:
        return None
    url = urls[0]
    file = f"{kind}-{url.rsplit('/', 1)[1] if kind in FIXED or kind in ('artifact', 'card') else key}"
    if len(urls) > 1:
        file += f"-{len(urls)}"  # another file than before the app knew layers
    path = appdata.data_dir() / "cache" / "icons" / kind / file
    try:
        data = path.read_bytes()
        data = gzip.decompress(data) if kind == "rig" else data
    except (OSError, EOFError, zlib.error):
        data = b""
    if not _type(data):  # not there yet, or a broken file
        data = _layered(urls) if kind == "rig" else _download(url)
        if not data or not _type(data):
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        appdata.write_bytes(f"cache/icons/{kind}/{file}", gzip.compress(data, 6) if kind == "rig" else data)
    return data, _type(data)
