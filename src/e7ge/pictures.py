"""Epic Seven's own pictures for the page: hero art, artifacts, places, emotes, items and stats.

They come from E7 Codex (an archive of the game's files), CeciliaBot and Fribbels' repository, are downloaded the
first time a page shows them and are cached in the app's data folder. The art is the game's (Smilegate and Super
Creative), so none of it is in this repository. Every picture is decoration: the page works without them.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
from urllib.parse import urlsplit

from e7ge import appdata, gamedata

CODEX = "https://e7codex.com/"
CECILIA = "https://raw.githubusercontent.com/CeciliaBot/E7Assets-Temp/main/assets/item/"
_SCENES = CODEX + "assets/_wallpapers/story/"
_EMOTES = CODEX + "assets/_emotes/"
FIXED = {
    "scene": {"several": _SCENES + "battle_bg.png", "shop": _SCENES + "backstreet_bg.png",
              "reforge": _SCENES + "smithidle_blacksmith_storybg.webp", "sync": _SCENES + "chiefsoffice.png",
              "settings": _SCENES + "zerolab_bg.webp"},
    "emote": {"done": _EMOTES + "c1001_goodjob_001.png", "stopped": _EMOTES + "c1005_panic_001.png"},
    "item": {"covenant": CECILIA + "token_ticket_rare.png", "mystic": CECILIA + "token_ticket_special.png",
             "friendship": CECILIA + "token_friendpoint.png", "skystone": CECILIA + "token_crystal.png",
             "gold": CECILIA + "token_gold.png"},
    "stat": {k: f"{gamedata.RAW_BASE}app/assets/stat{k}_dt.png" for k in ("atk", "hp", "def", "spd", "cr", "cd", "eff", "res")},
}
KINDS = {*FIXED, "art", "artifact"}
TIMEOUT, LIMIT = 8, 15  # seconds for an answer and for a whole picture: a slow site mustn't keep the page's few connections busy
LIST_WAIT = 3  # seconds a picture waits while another one is downloading the list
RETRY = 300  # seconds a site that didn't answer is left alone
_PATHS = {"art": re.compile(r"assets/\w+/pose\.webp", re.ASCII), "artifact": re.compile(r"assets/_artifacts/\w+\.(jpg|png)", re.ASCII)}
_TYPES = ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))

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
    """E7 Codex's list `name` ("units", "artifacts"), downloaded again once a week. [] when there is none."""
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
    """The picture's address: from the fixed list above, or a checked path out of E7 Codex's lists."""
    if kind in FIXED:
        return FIXED[kind].get(key)
    if kind == "art":  # key: the hero's code
        name = next((n for n, v in gamedata.hero_data().items() if v.get("code") == key), None)
        if name is None or not gamedata._SAFE.match(key):
            return None
        rows, field = _codex("units"), "pose_webp"
        fits = (lambda r: r.get("id") == key, lambda r: r.get("id") == f"{key}_1", lambda r: _plain(r.get("name")) == _plain(name))
    elif kind == "artifact" and _plain(key):  # key: its name
        rows, field = _codex("artifacts"), "art_lobby"
        fits = (lambda r: _plain(r.get("name")) == _plain(key),)
    else:
        return None
    paths = (r.get(field) for fit in fits for r in rows if fit(r))
    return next((CODEX + p for p in paths if isinstance(p, str) and _PATHS[kind].fullmatch(p)), None)


def get(kind: str, key: str) -> tuple[bytes, str, bool] | None:
    """The picture, its content type and whether it's final, or None when it can't be had."""
    url = url_of(kind, key)
    if url is None:
        return None
    file = f"{kind}-{key}.webp" if kind == "art" else f"{kind}-{url.rsplit('/', 1)[1]}"
    folder = appdata.data_dir() / "cache" / "icons" / kind
    try:
        data = (folder / file).read_bytes()
    except OSError:
        data = b""
    if not _type(data):  # not there yet, or a broken file
        data = _download(url)
        if not data or not _type(data):
            return None
        if kind == "art":
            portrait = gamedata.icon_bytes("hero", key)
            if not portrait:
                return data, _type(data), False  # whole for now: not kept, so it's cut once the portrait can be had
            data = _framed(data, portrait) or data
        folder.mkdir(parents=True, exist_ok=True)
        appdata.write_bytes(f"cache/icons/{kind}/{file}", data)
    return data, _type(data), True


# ---- hero art: the same head-and-shoulders cut for every hero ----
# The art is a whole figure, and where the head is differs a lot (a raised scythe, a halo, a tiny figure). The round
# portrait is a tilted, sometimes mirrored cut of the same drawing, so matching details of the two finds the face.
FACES = 6  # matching details needed; wrong places had 4 at most (160 heroes, 156 found)
CUT = (4.6, 2.2, 0.62)  # width, height, and how far down the face's middle is, in portrait sizes


def _framed(art: bytes, portrait: bytes) -> bytes | None:
    """The part of `art` around the face, or None (then the page shows the top of the whole picture)."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None

    def details(img, scale):
        alpha = img[..., 3:].astype(np.float32) / 255
        grey = cv2.cvtColor((img[..., :3] * alpha + 128 * (1 - alpha)).astype(np.uint8), cv2.COLOR_BGR2GRAY)
        size = (round(img.shape[1] * scale), round(img.shape[0] * scale))
        inside = cv2.resize((img[..., 3] > 128).astype(np.uint8) * 255, size, interpolation=cv2.INTER_NEAREST)
        grey = cv2.resize(grey, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        points, about = cv2.SIFT_create(contrastThreshold=0.02).detectAndCompute(grey, inside)
        return np.float32([p.pt for p in points]).reshape(-1, 2) / scale, about

    try:
        whole, face = (cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_UNCHANGED) for b in (art, portrait))
        if any(i is None or i.ndim != 3 or i.shape[2] != 4 for i in (whole, face)):
            return None
        if any(i.shape[0] < least or i.shape[1] > 3 * i.shape[0] for i, least in ((whole, 200), (face, 40))):
            return None  # scaled up by height below: a flat strip would take gigabytes
        at, about = details(whole, 800 / whole.shape[0])
        size, best, found = face.shape[0], FACES - 1, None
        for look in (face, face[:, ::-1].copy()):
            face_at, face_about = details(look, 2)
            if about is None or face_about is None or len(about) < 2:
                return None
            pairs = [p for p in cv2.BFMatcher().knnMatch(face_about, about, k=2) if len(p) == 2]
            same = [a for a, b in pairs if a.distance < 0.8 * b.distance]
            if len(same) < FACES:
                continue
            m, kept = cv2.estimateAffinePartial2D(face_at[[s.queryIdx for s in same]], at[[s.trainIdx for s in same]],
                                                  ransacReprojThreshold=8)
            if m is None or kept.sum() <= best:
                continue
            unit = size * float(np.hypot(m[0, 0], m[1, 0]))
            if 0.05 < unit / whole.shape[0] < 0.45:  # a face, not the whole figure or a button
                best, found = int(kept.sum()), (*(m @ np.array([size / 2, size / 2, 1])), unit)
        if found is None:
            return None
        x, y, unit = found
        w, h = round(CUT[0] * unit), round(CUT[1] * unit)
        shift = np.float32([[1, 0, w / 2 - x], [0, 1, CUT[2] * unit - y]])
        cut = cv2.warpAffine(whole, shift, (w, h), borderValue=(0, 0, 0, 0))
        if w > 920:
            cut = cv2.resize(cut, (920, round(h * 920 / w)), interpolation=cv2.INTER_AREA)
        ok, out = cv2.imencode(".webp", cut, [cv2.IMWRITE_WEBP_QUALITY, 88])
        return out.tobytes() if ok else None
    except cv2.error:
        return None
