"""Chibi packs: loading, checking, importing, and the frames ready to draw.

A pack is a folder with `pack.json` and one PNG strip per animation (format in tools/chibi/README.md). The
app ships one, a plain black stickman (`chibi/stickman`, MIT), used whenever no other pack is chosen or the
chosen one can't be used. Hero packs are imported by the user into
`<data>/chibi/<id>/` and are never part of the repo.

Everything is checked when a pack loads, so a broken pack is refused with a reason (and the app falls back
to the stickman) instead of failing in the middle of a run. Imported .zip files may hold only .png and
.json files, a few megabytes in all, with frames up to 256 px.

Frames come out as premultiplied BGRA bytes (what the overlay window draws), scaled to the game size and
mirrored when the chibi faces left, made once and cached.
"""

from __future__ import annotations

import array
import json
import lzma
import math
import re
import shutil
import threading
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import png

FORMAT = 1
BUILTIN = Path(__file__).resolve().parent / "stickman"
BUILTIN_ID = "stickman"
OLD_BUILTIN_IDS = ("placeholder",)  # the hooded figure the app shipped before the stickman: means the built-in

ANIMATIONS = ("idle", "walk", "dash", "arrive", "pick", "press", "confirm", "tap", "pull", "type", "think",
              "point", "cheer", "confused")
REQUIRED = ("idle", "walk", "tap")
# what plays instead when a pack leaves an animation out (None: skipped)
STAND_IN = {"dash": "walk", "arrive": None, "pick": "tap", "press": "tap", "confirm": "tap", "pull": "tap",
            "type": "idle", "think": "idle", "point": "tap", "cheer": "idle", "confused": "idle"}
CLICKS = ("pick", "press", "confirm", "tap", "pull")  # animations that send something on their act frame
PLAYS = ("loop", "once", "hold")

MIN_FRAME, MAX_FRAME = 16, 256  # px, each side
MAX_FRAMES = 32  # per animation
MAX_TOTAL_FRAMES = 160  # in the whole pack (the stickman has 82)
MAX_DRAWN = 320  # px: a frame is never drawn bigger than this, whatever the size setting
MAX_FPS = 60
MAX_FILE = 2 * 1024 * 1024  # one PNG strip
MAX_PACK = 8 * 1024 * 1024  # the whole pack, unpacked
MAX_FILES = 40
MIN_SCALE, MAX_SCALE = 0.25, 3.0
SCALE_STEP = 0.05  # scales are rounded to this, so a window a pixel smaller reuses the frames


class PackError(ValueError):
    """The pack can't be used; the message says why, for the user."""


@dataclass(frozen=True)
class Frame:
    """One frame ready to draw: premultiplied BGRA, top row first, and where the click point is on it."""
    width: int
    height: int
    pixels: bytes
    hotspot: tuple[float, float]


@dataclass(frozen=True)
class Animation:
    name: str
    frames: int
    fps: float
    play: str
    hotspots: tuple[tuple[float, float], ...]
    act: int | None = None
    reverse_for: str | None = None
    speed: float | None = None  # walk and dash: px per second (frame pixels) at the pack's fps
    stand_in: bool = False  # another animation playing in place of a missing one


def round_scale(scale: float) -> float:
    """The scale frames are made at: rounded to SCALE_STEP, within MIN_SCALE..MAX_SCALE."""
    s = min(MAX_SCALE, max(MIN_SCALE, float(scale)))
    return round(round(s / SCALE_STEP) * SCALE_STEP, 4)


# --- pixels ---

def premultiply_bgra(rgba: bytes | bytearray) -> bytes:
    """Straight RGBA to premultiplied BGRA (what UpdateLayeredWindow wants)."""
    out = bytearray(len(rgba))
    out[0::4], out[1::4], out[2::4], out[3::4] = rgba[2::4], rgba[1::4], rgba[0::4], rgba[3::4]
    for i in range(3, len(out), 4):
        a = out[i]
        if a == 255:
            continue
        if a == 0:
            out[i - 3:i] = b"\0\0\0"
        else:
            out[i - 3] = (out[i - 3] * a + 127) // 255
            out[i - 2] = (out[i - 2] * a + 127) // 255
            out[i - 1] = (out[i - 1] * a + 127) // 255
    return bytes(out)


def crop(pixels: bytes, width: int, x: int, y: int, w: int, h: int) -> bytes:
    """A w × h box at (x, y) of a 4-byte-per-pixel picture `width` wide."""
    stride, row = width * 4, w * 4
    return b"".join(pixels[(y + r) * stride + x * 4:(y + r) * stride + x * 4 + row] for r in range(h))


def mirror(pixels: bytes, width: int, height: int) -> bytes:
    """Left and right swapped (whole pixels)."""
    px = array.array("I")
    px.frombytes(pixels)
    out = array.array("I")
    for y in range(height):
        row = px[y * width:(y + 1) * width]
        row.reverse()
        out.extend(row)
    return out.tobytes()


def _weights(n_in: int, n_out: int) -> list[list[tuple[int, float]]]:
    """For each output pixel: (input pixel, weight) pairs of a triangle filter, as wide as the scale needs."""
    scale = n_out / n_in
    support = max(1.0, 1.0 / scale)
    table = []
    for o in range(n_out):
        centre = (o + 0.5) / scale - 0.5
        taps = [(i, 1.0 - abs(i - centre) / support)
                for i in range(max(0, math.floor(centre - support)), min(n_in, math.ceil(centre + support) + 1))]
        taps = [(i, w) for i, w in taps if w > 0] or [(min(n_in - 1, max(0, round(centre))), 1.0)]
        total = sum(w for _, w in taps)
        table.append([(i, w / total) for i, w in taps])
    return table


def resize(pixels: bytes, width: int, height: int, new_width: int, new_height: int) -> bytes:
    """Smooth resize of premultiplied pixels (so see-through edges don't turn dark)."""
    if (width, height) == (new_width, new_height):
        return bytes(pixels)
    wx, wy = _weights(width, new_width), _weights(height, new_height)
    mid = [0.0] * (new_width * height * 4)
    for y in range(height):
        row = pixels[y * width * 4:(y + 1) * width * 4]
        base = y * new_width * 4
        for x, taps in enumerate(wx):
            b = g = r = a = 0.0
            for i, w in taps:
                j = i * 4
                b += row[j] * w
                g += row[j + 1] * w
                r += row[j + 2] * w
                a += row[j + 3] * w
            k = base + x * 4
            mid[k], mid[k + 1], mid[k + 2], mid[k + 3] = b, g, r, a
    out = bytearray(new_width * new_height * 4)
    stride = new_width * 4
    for y, taps in enumerate(wy):
        acc = [0.0] * stride
        for i, w in taps:
            acc = [p + q * w for p, q in zip(acc, mid[i * stride:(i + 1) * stride])]
        out[y * stride:(y + 1) * stride] = bytes(min(255, int(v + 0.5)) for v in acc)
    # premultiplied colour can't be above its alpha: rounding could push it there
    for i in range(3, len(out), 4):
        a = out[i]
        if a < 255:
            for j in (i - 3, i - 2, i - 1):
                out[j] = min(out[j], a)
    return bytes(out)


# --- the pack ---

def _number(value, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PackError(f"{what} must be a number")
    if not low <= value <= high:
        raise PackError(f"{what} must be between {low:g} and {high:g}")
    return float(value)


def _point(value, what: str, size: tuple[int, int]) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise PackError(f"{what} must be [x, y]")
    return (_number(value[0], f"{what} x", 0, size[0]), _number(value[1], f"{what} y", 0, size[1]))


class Pack:
    """A loaded, checked pack. `frame(name, index, scale, flip)` gives a Frame; animations a pack leaves
    out are played by a stand-in (`STAND_IN`)."""

    def __init__(self, folder: Path, info: dict, strips: dict[str, tuple[int, int, bytes]], ident: str):
        self.folder, self.info, self.id = folder, info, ident
        self.name = str(info.get("name") or ident)
        self.author = str(info.get("author") or "")
        self.license = str(info.get("license") or "")
        self.frame_size: tuple[int, int] = tuple(info["frameSize"])
        self.dash_at = float(info.get("dashAt", 1 / 3))
        self._strips = strips  # name -> (width, height, premultiplied BGRA)
        self.animations: dict[str, Animation] = {}
        for name in ANIMATIONS:
            entry = info["animations"].get(name)
            if entry is not None:
                self.animations[name] = _animation(name, entry)
        for name in ANIMATIONS:
            if name not in self.animations and STAND_IN.get(name):
                stand = self.animations[STAND_IN[name]]
                self.animations[name] = Animation(**{**stand.__dict__, "stand_in": True, "name": stand.name})
        self._cache: dict = {}
        self._cached_scale = None
        self._lock = threading.Lock()

    # -- reading --
    @classmethod
    def load(cls, folder: Path, ident: str | None = None) -> Pack:
        folder = Path(folder)
        info = _read_info(folder)
        strips, total = {}, 0
        for name, entry in info["animations"].items():
            path = folder / entry["file"]
            try:
                data = path.read_bytes()
            except OSError:
                raise PackError(f"{entry['file']} is missing") from None
            if len(data) > MAX_FILE:
                raise PackError(f"{entry['file']} is over {MAX_FILE // (1024 * 1024)} MB")
            total += len(data)
            fw, fh = info["frameSize"]
            want = (fw * entry["frames"], fh)
            try:
                if png.size(data) != want:
                    w, h = png.size(data)
                    raise PackError(f"{entry['file']} is {w} × {h}; {entry['frames']} frames of {fw} × {fh} "
                                    f"need {want[0]} × {want[1]}")
                w, h, rgba = png.read(data, max_pixels=want[0] * want[1])
            except png.PngError as e:
                raise PackError(f"{entry['file']}: {e}") from None
            strips[name] = (w, h, premultiply_bgra(rgba))
        if total > MAX_PACK:
            raise PackError(f"the pack is over {MAX_PACK // (1024 * 1024)} MB")
        return cls(folder, info, strips, ident or folder.name)

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "author": self.author, "license": self.license,
                "builtin": self.id == BUILTIN_ID, "frameSize": list(self.frame_size),
                "missing": [n for n in ANIMATIONS if n not in self.info["animations"]]}

    # -- frames --
    def animation(self, name: str) -> Animation | None:
        return self.animations.get(name)

    def drawn_scale(self, scale: float) -> float:
        """The scale frames are really made at: rounded, and never over MAX_DRAWN px (rounded down there)."""
        s = round_scale(scale)
        if s * max(self.frame_size) > MAX_DRAWN:
            steps = math.floor(MAX_DRAWN / max(self.frame_size) / SCALE_STEP + 1e-9)
            s = max(MIN_SCALE, round(steps * SCALE_STEP, 4))
        return s

    _scale = drawn_scale

    def size_at(self, scale: float) -> tuple[int, int]:
        """A frame's size in game pixels at this scale."""
        scale = self._scale(scale)
        return max(1, round(self.frame_size[0] * scale)), max(1, round(self.frame_size[1] * scale))

    def hotspot(self, name: str, index: int, scale: float = 1.0, flip: bool = False) -> tuple[float, float]:
        """Where the click point is on that frame (game pixels from its top-left), without making the frame."""
        anim = self.animations[name]
        index = max(0, min(anim.frames - 1, int(index)))
        w, h = self.size_at(scale)
        fw, fh = self.frame_size
        hx, hy = anim.hotspots[index]
        hx, hy = hx * w / fw, hy * h / fh
        return (w - hx if flip else hx), hy

    def feet_x(self, scale: float = 1.0, flip: bool = False) -> float:
        """Where the figure stands across the frame (game pixels from its left edge)."""
        feet = self.info.get("feet")
        fx = float(feet[0]) if isinstance(feet, list) and len(feet) == 2 and isinstance(feet[0], (int, float)) \
            else self.frame_size[0] / 2
        w, _ = self.size_at(scale)
        fx = fx * w / self.frame_size[0]
        return w - fx if flip else fx

    def frame(self, name: str, index: int, scale: float = 1.0, flip: bool = False) -> Frame:
        """Frame `index` of animation `name` (a stand-in's when the pack has no such animation)."""
        anim = self.animations[name]
        index = max(0, min(anim.frames - 1, int(index)))
        scale = self._scale(scale)
        key = (anim.name, index, scale, bool(flip))
        got = self._cache.get(key)
        if got is not None:
            return got
        if flip:  # the frame facing right, mirrored
            right = self.frame(name, index, scale, False)
            made = Frame(right.width, right.height, mirror(right.pixels, right.width, right.height),
                         (right.width - right.hotspot[0], right.hotspot[1]))
        else:
            fw, fh = self.frame_size
            sw, _, pixels = self._strips[anim.name]
            pixels = crop(pixels, sw, index * fw, 0, fw, fh)
            w, h = max(1, round(fw * scale)), max(1, round(fh * scale))
            hx, hy = anim.hotspots[index]
            made = Frame(w, h, resize(pixels, fw, fh, w, h), (hx * w / fw, hy * h / fh))
        with self._lock:
            if scale != self._cached_scale:  # the game window changed size: only one size is kept
                self._cache.clear()
                self._cached_scale = scale
            self._cache[key] = made
        return made

    def warm(self, scale: float = 1.0, stop: threading.Event | None = None) -> None:
        """Make every frame at this scale, both ways, ahead of time (call on a background thread)."""
        for name, anim in self.animations.items():
            for i in range(anim.frames):
                for flip in (False, True):
                    if stop is not None and stop.is_set():
                        return
                    self.frame(name, i, scale, flip)


def _animation(name: str, entry: dict) -> Animation:
    return Animation(name=name, frames=entry["frames"], fps=float(entry["fps"]), play=entry["play"],
                     hotspots=tuple(tuple(p) for p in entry["hotspots"]), act=entry.get("act"),
                     reverse_for=entry.get("reverseFor"), speed=entry.get("speed"))


def _read_info(folder: Path) -> dict:
    """pack.json, checked. Raises PackError with the first problem found."""
    try:
        raw = (folder / "pack.json").read_bytes()
    except OSError:
        raise PackError("pack.json is missing") from None
    if len(raw) > 256 * 1024:
        raise PackError("pack.json is too big")
    try:
        info = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PackError(f"pack.json can't be read ({e})") from None
    if not isinstance(info, dict):
        raise PackError("pack.json must hold an object")
    if info.get("format", FORMAT) != FORMAT:
        raise PackError(f"pack.json is format {info.get('format')}; this app reads format {FORMAT}")
    for key in ("name", "author", "license"):
        if key in info and not isinstance(info[key], str):
            raise PackError(f"{key} must be text")
    size = info.get("frameSize")
    if not isinstance(size, list) or len(size) != 2 or not all(isinstance(v, int) and not isinstance(v, bool)
                                                                 for v in size):
        raise PackError("frameSize must be [width, height] in whole pixels")
    if not all(MIN_FRAME <= v <= MAX_FRAME for v in size):
        raise PackError(f"frames must be {MIN_FRAME} to {MAX_FRAME} px on each side")
    size = tuple(size)
    if "dashAt" in info:
        _number(info["dashAt"], "dashAt", 0.05, 1.0)
    if info.get("facing", "right") != "right":
        raise PackError("the chibi must face right in the pictures (the app mirrors it for left)")
    anims = info.get("animations")
    if not isinstance(anims, dict):
        raise PackError("animations is missing")
    unknown = sorted(set(anims) - set(ANIMATIONS))
    if unknown:
        raise PackError(f"unknown animation: {', '.join(unknown)}")
    missing = [n for n in REQUIRED if n not in anims]
    if missing:
        raise PackError(f"the pack needs at least {', '.join(REQUIRED)} (missing: {', '.join(missing)})")
    files, total = set(), 0
    for name, entry in anims.items():
        what = f"animation {name}"
        if not isinstance(entry, dict):
            raise PackError(f"{what} must be an object")
        file = entry.get("file")
        if not isinstance(file, str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}\.png", file) or file.startswith(".") \
                or _reserved(file):
            raise PackError(f"{what}: file must be a plain .png name in the pack's folder")
        if file in files:
            raise PackError(f"{what}: {file} is used twice")
        files.add(file)
        frames = entry.get("frames")
        if not isinstance(frames, int) or isinstance(frames, bool) or not 1 <= frames <= MAX_FRAMES:
            raise PackError(f"{what}: frames must be 1 to {MAX_FRAMES}")
        if size[0] * frames > png.MAX_PIXELS // size[1]:
            raise PackError(f"{what}: the strip is too big")
        total += frames
        if total > MAX_TOTAL_FRAMES:
            raise PackError(f"the pack has over {MAX_TOTAL_FRAMES} frames in all")
        _number(entry.get("fps"), f"{what}: fps", 1, MAX_FPS)
        if entry.get("play") not in PLAYS:
            raise PackError(f"{what}: play must be loop, once or hold")
        if name in CLICKS and entry["play"] != "once":
            raise PackError(f"{what}: a click animation must play once")
        spots = entry.get("hotspots")
        if not isinstance(spots, list) or len(spots) != frames:
            raise PackError(f"{what}: hotspots needs one [x, y] per frame")
        entry["hotspots"] = [list(_point(p, f"{what}: hotspot {i}", size)) for i, p in enumerate(spots)]
        if "act" in entry:
            act = entry["act"]
            if not isinstance(act, int) or isinstance(act, bool) or not 0 <= act < frames:
                raise PackError(f"{what}: act must be a frame number from 0 to {frames - 1}")
        elif name in CLICKS:
            raise PackError(f"{what}: needs act, the frame the click is sent on")
        if entry.get("reverseFor") not in (None, "up"):
            raise PackError(f"{what}: reverseFor can only be \"up\"")
        if "speed" in entry:
            _number(entry["speed"], f"{what}: speed", 1, 10000)
        elif name in ("walk", "dash"):
            raise PackError(f"{what}: needs speed (frame pixels a second)")
    if "hotspot" in info:
        _point(info["hotspot"], "hotspot", size)
    if "feet" in info:
        _point(info["feet"], "feet", size)
    return info


_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}


def _reserved(name: str) -> bool:
    """A name Windows keeps for a device (CON, NUL, COM1, ...), whatever comes after its first dot."""
    return name.split(".")[0].strip().lower() in _DEVICES


# --- the packs on this PC ---

def packs_dir() -> Path:
    from e7ge import appdata

    return appdata.data_dir() / "chibi"


def _ident(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return slug or "pack"


def available(folder: Path | None = None) -> list[dict]:
    """The stickman, then every imported pack (by name), each with `error` if it can't be used."""
    folder = packs_dir() if folder is None else Path(folder)
    found = [{"id": BUILTIN_ID, "name": "Stickman", "builtin": True, "error": None}]
    if folder.is_dir():
        for sub in sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")):
            if is_builtin(sub.name):
                continue
            try:
                info = _read_info(sub)
                found.append({"id": sub.name, "name": str(info.get("name") or sub.name),
                              "author": str(info.get("author") or ""), "builtin": False, "error": None})
            except PackError as e:
                found.append({"id": sub.name, "name": sub.name, "builtin": False, "error": str(e)})
    return found


def is_builtin(ident: str | None) -> bool:
    """No pack chosen, or the built-in stickman (also by the old placeholder's id)."""
    return not ident or ident == BUILTIN_ID or ident in OLD_BUILTIN_IDS


def load(ident: str | None, folder: Path | None = None) -> tuple[Pack, str | None]:
    """(pack, problem): the chosen pack, or the stickman with the reason the chosen one can't be used."""
    if not is_builtin(ident):
        folder = packs_dir() if folder is None else Path(folder)
        if not re.fullmatch(r"[a-z0-9-]{1,40}", ident) or not (folder / ident).is_dir():
            problem = f"The chibi pack \"{ident}\" isn't installed."
        else:
            try:
                return Pack.load(folder / ident, ident), None
            except PackError as e:
                problem = f"The chibi pack \"{ident}\" can't be used: {e}."
        return Pack.load(BUILTIN, BUILTIN_ID), problem
    return Pack.load(BUILTIN, BUILTIN_ID), None


def install(zip_path: Path, folder: Path | None = None) -> Pack:
    """Import a pack from a .zip into the packs folder (replacing one with the same name). Checks it first:
    only .png and .json files, at most one folder deep, MAX_PACK in all, and every frame readable."""
    folder = packs_dir() if folder is None else Path(folder)
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as e:
        raise PackError(f"not a .zip file ({e})") from None
    with zf:
        names = []
        for item in zf.infolist():
            name = item.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if item.is_dir() or not parts or parts[0] == "__MACOSX" or parts[-1].startswith("."):
                continue
            if any(p in ("..", ".") for p in parts) or name.startswith("/") or ":" in name:
                raise PackError(f"{item.filename}: not a plain file name")
            if any(_reserved(p) for p in parts):
                raise PackError(f"{item.filename}: not a plain file name")
            if not parts[-1].lower().endswith((".png", ".json")):
                raise PackError(f"{item.filename}: a pack may only hold .png and .json files")
            names.append((item, parts))
        if not names:
            raise PackError("the .zip is empty")
        if len(names) > MAX_FILES:
            raise PackError(f"the pack has over {MAX_FILES} files")
        tops = {tuple(p[:-1]) for _, p in names}
        if len(tops) != 1 or len(next(iter(tops))) > 1:
            raise PackError("put pack.json and the pictures together, at the top of the .zip or in one folder")
        if sum(i.file_size for i, _ in names) > MAX_PACK:
            raise PackError(f"the pack is over {MAX_PACK // (1024 * 1024)} MB")
        folder.mkdir(parents=True, exist_ok=True)
        staging = folder / ".importing"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        try:
            total = 0
            for item, parts in names:
                try:
                    with zf.open(item) as src:
                        data = src.read(MAX_FILE + 1)
                except (RuntimeError, NotImplementedError, zipfile.BadZipFile, EOFError, zlib.error, lzma.LZMAError,
                        OSError) as e:
                    raise PackError(f"{parts[-1]} can't be unpacked ({e})") from None
                if len(data) > MAX_FILE:
                    raise PackError(f"{parts[-1]} is over {MAX_FILE // (1024 * 1024)} MB")
                total += len(data)
                if total > MAX_PACK:
                    raise PackError(f"the pack is over {MAX_PACK // (1024 * 1024)} MB")
                (staging / parts[-1]).write_bytes(data)
            info = _read_info(staging)
            ident = _ident(str(info.get("name") or Path(zip_path).stem))
            if is_builtin(ident):
                ident = f"{ident}-copy"
            Pack.load(staging, ident)  # every frame read once: a broken picture is refused now, not in a run
            target = folder / ident
            old = folder / f".old-{ident}"
            shutil.rmtree(old, ignore_errors=True)
            try:
                if target.exists():
                    target.rename(old)  # moved aside, not deleted: it comes back if the new one can't go in
                staging.rename(target)
            except OSError as e:
                if old.exists() and not target.exists():
                    try:
                        old.rename(target)
                    except OSError:
                        pass
                raise PackError(f"the pack couldn't be put in place ({e}); is a file of the old one open?") from None
            shutil.rmtree(old, ignore_errors=True)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return Pack.load(target, ident)


def remove(ident: str, folder: Path | None = None) -> bool:
    """Delete an imported pack (never the stickman). True if there was one."""
    folder = packs_dir() if folder is None else Path(folder)
    if is_builtin(ident) or not re.fullmatch(r"[a-z0-9-]{1,40}", ident or ""):
        return False
    target = folder / ident
    if not target.is_dir():
        return False
    shutil.rmtree(target)
    return True
