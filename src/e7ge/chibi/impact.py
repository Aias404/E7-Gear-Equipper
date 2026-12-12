"""Click impacts: a short effect where the chibi clicks, different for each kind of button, plus a hit-stop.

Henwei (2026-12-12): "I want the animation to have some impact … when you press a button", "try have a
different animation for each kind of button". The app plays these itself, over any figure (the stickman or
an imported hero pack), so a pack needs nothing new:

- an effect centred on the click point, starting on the frame the click is sent (`impact/<style>.png`,
  drawn by `tools/chibi/impact.py`), one style per kind of button (`STYLES`);
- a hit-stop: the figure holds its click frame for a moment, shaking a little, the bigger the button the
  longer (`HITS`), as games do to make a hit feel solid.

Each effect fits what the figure does on that click (Henwei, 2026-12-12: "it should make sense what happens to
the button based on what she does"; checked against the stickman and Peira's pack): a gear item is picked up
and lifted, so its glint follows the fingertip while the pick plays (`follow`); Change is pushed with the palm,
so the button gives in and the push carries on ahead of the hand, mirrored when the figure faces left
(`directional`, also the green buttons that lead on); the confirm dialog is slammed from above (Peira's wrench,
the stickman's stamp), so it hits like a surface: flat shock rings, cracks, debris thrown up, dust, and the
figure shakes up and down rather than sideways.

The click kinds the loops pass (`inputs.Input.click(x, y, kind)`) name the button; `BODY` says which of the
pack's own click animations the figure plays for it. The four older kinds (pick, press, confirm, tap) still
work and get the matching style.

Standard library only; the strips are read with `png.py` and scaled like a pack's frames.
"""

from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path

from . import png
from .pack import MIN_SCALE, SCALE_STEP, Frame, crop, mirror, premultiply_bgra, resize, round_scale

FOLDER = Path(__file__).resolve().parent / "impact"
MAX_DRAWN = 400  # px: an effect is never drawn bigger than this

# the button kinds the loops pass, and the pack's animation the figure plays for each
BODY = {"tab": "tap", "sort": "tap", "item": "pick", "card": "tap", "menu": "tap", "back": "tap",
        "go": "press", "change": "press", "dialog": "confirm", "button": "tap"}
# the older kinds (animation names) and the effect they get
OLD = {"tap": "tap", "click": "tap", "pick": "item", "press": "change", "confirm": "dialog", "button": "tap"}
# hit-stop: (seconds the click frame is held at speed 1, px the figure shakes meanwhile at scale 1, which way:
# x side to side, y up and down)
HITS = {"item": (0.05, 1.0, "x"), "card": (0.03, 0.0, "x"), "go": (0.06, 1.5, "x"), "change": (0.09, 2.5, "x"),
        "dialog": (0.14, 4.0, "y")}
SHAKE_HZ = 30  # the shake changes side this often a second


def style_for(kind: str) -> str | None:
    """The effect for a click kind (None: no effect, e.g. a scroll or a move)."""
    if kind in BODY:
        return "tap" if kind == "button" else kind
    return OLD.get(kind)


def hit(style: str | None) -> tuple[float, float, str]:
    return HITS.get(style or "", (0.0, 0.0, "x"))


def shake(elapsed: float, held: float, amount: float) -> float:
    """The figure's sideways offset `elapsed` s into a hit-stop of `held` s: none on the click itself (so the
    fingertip is on the spot when the click goes), then side to side, dying away."""
    if amount <= 0 or held <= 0 or elapsed <= 0 or elapsed >= held:
        return 0.0
    n = math.floor(elapsed * SHAKE_HZ)
    if n == 0:
        return 0.0
    return amount * (1 - elapsed / held) * (1 if n % 2 else -1)


@dataclass(frozen=True)
class Style:
    name: str
    frames: int
    fps: float
    size: tuple[int, int]
    directional: bool = False  # drawn facing right: mirrored for a figure facing left
    follow: bool = False  # drawn at the fingertip while the click animation plays

    @property
    def seconds(self) -> float:
        return self.frames / self.fps


class Impacts:
    """The effects' strips, loaded once; `frame(style, index, scale)` gives a Frame centred on its middle."""

    def __init__(self, styles: dict[str, Style], strips: dict[str, bytes]):
        self.styles, self._strips = styles, strips
        self._cache: dict = {}
        self._cached_scale = None
        self._lock = threading.Lock()

    @classmethod
    def load(cls, folder: Path = FOLDER) -> Impacts:
        info = json.loads((folder / "impact.json").read_text(encoding="utf-8"))
        styles, strips = {}, {}
        for name, entry in info["styles"].items():
            w, h = (int(v) for v in entry["frameSize"])
            st = Style(name, int(entry["frames"]), float(entry["fps"]), (w, h), bool(entry.get("directional")),
                       bool(entry.get("follow")))
            sw, sh, rgba = png.read((folder / entry["file"]).read_bytes(), max_pixels=w * st.frames * h)
            if (sw, sh) != (w * st.frames, h):
                raise ValueError(f"{entry['file']} is {sw} × {sh}, not {w * st.frames} × {h}")
            styles[name], strips[name] = st, premultiply_bgra(rgba)
        return cls(styles, strips)

    def style(self, name: str | None) -> Style | None:
        return self.styles.get(name or "")

    def scale_of(self, name: str, scale: float) -> float:
        st = self.styles[name]
        cap = math.floor(MAX_DRAWN / max(st.size) / SCALE_STEP + 1e-9) * SCALE_STEP  # rounded down
        return round(max(MIN_SCALE, min(round_scale(scale), cap)), 4)

    def frame(self, name: str, index: int, scale: float = 1.0, flip: bool = False) -> Frame:
        """Frame `index` of a style, centred on the click; `flip`: mirrored (directional styles only)."""
        st = self.styles[name]
        index = max(0, min(st.frames - 1, int(index)))
        scale = round_scale(scale)
        flip = bool(flip) and st.directional
        key = (name, index, scale, flip)
        got = self._cache.get(key)
        if got is not None:
            return got
        if flip:
            right = self.frame(name, index, scale, False)
            made = Frame(right.width, right.height, mirror(right.pixels, right.width, right.height),
                         (right.width / 2, right.height / 2))
            with self._lock:
                if scale == self._cached_scale:
                    self._cache[key] = made
            return made
        s = self.scale_of(name, scale)
        fw, fh = st.size
        pixels = crop(self._strips[name], fw * st.frames, index * fw, 0, fw, fh)
        w, h = max(1, round(fw * s)), max(1, round(fh * s))
        made = Frame(w, h, resize(pixels, fw, fh, w, h), (w / 2, h / 2))  # hotspot: the click point
        with self._lock:
            if scale != self._cached_scale:  # one size at a time, like the packs
                self._cache.clear()
                self._cached_scale = scale
            self._cache[key] = made
        return made

    def warm(self, scale: float = 1.0, stop=None) -> None:
        for name, st in self.styles.items():
            for i in range(st.frames):
                for flip in ((False, True) if st.directional else (False,)):
                    if stop is not None and stop.is_set():
                        return
                    self.frame(name, i, scale, flip)


_shared: Impacts | None = None
_shared_lock = threading.Lock()


def shared() -> Impacts | None:
    """The app's effects, loaded on first use (None if they can't be read: the chibi plays on without)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            try:
                _shared = Impacts.load()
            except (OSError, ValueError, KeyError, TypeError, png.PngError):
                return None
        return _shared
