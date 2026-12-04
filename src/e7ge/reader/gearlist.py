"""Reads a capture of the Manage Equipment screen (the gear list).

Positions were measured on a 1493 × 840 capture and are scaled to the capture's real size
(the game keeps its 16:9 layout at any window size).

What is read:
- the screen title, to make sure it's the gear list;
- the name of the hero whose equipment it is;
- the slot tab that's open;
- whether Substat 1 is "All" (no sort) or set to a stat (the stat itself is worked out in
  match.py from which sorted order fits the squares);
- every square of the grid that is visible enough: its rank colour, whether a hero wears it,
  its set, and the main stat value written under it;
- the selected item's details panel, if an item is selected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from e7ge.reader import ocr

REF_W, REF_H = 1493, 840
SLOTS = ("Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots")
TAB_X = (893, 962, 1031, 1100, 1169, 1238)
TAB_Y = (98, 152)
TITLE = (0, 0, 420, 80)
HERO = (100, 95, 600, 145)  # the hero whose equipment this is (name, then stars)
SUBSTAT1 = (1070, 172, 1252, 216)
DETAIL = (60, 150, 430, 810)
GRID_X0, COL_PITCH, CELL_W, COLS = 862, 118.0, 103, 5
GRID_TOP, GRID_BOTTOM = 292, 738  # the visible part of the list
ROW_PITCH, CELL_H = 158.5, 132  # CELL_H: frame top to frame bottom
ROW_GAP = 12  # background rows right under a square's frame


@dataclass
class Cell:
    row: int  # 0 = first row whose bottom is visible
    col: int  # 0..4
    box: tuple  # (x0, y0, x1, y1) in capture pixels; y0 may be above the visible list
    rank: str | None = None  # Epic / Heroic / Rare / Good / Normal
    worn: bool | None = None  # a hero's portrait is on it
    set: str | None = None  # e.g. "SpeedSet"
    main: str | None = None  # the main stat value as written, e.g. "525" or "65%"
    empty: bool = False

    def as_dict(self) -> dict:
        return {"row": self.row, "col": self.col, "box": [round(v) for v in self.box], "rank": self.rank,
                "worn": self.worn, "set": self.set, "main": self.main, "empty": self.empty}


@dataclass
class GearListScreen:
    width: int
    height: int
    is_gear_list: bool
    slot: str | None = None
    sorted_by_stat: bool | None = None  # False: Substat 1 says "All"
    cells: list = field(default_factory=list)
    details: dict | None = None  # the selected item, see parse_details()
    title: str = ""
    hero: str = ""  # the hero name as read (may have stray characters after it)

    def as_dict(self) -> dict:
        return {"width": self.width, "height": self.height, "isGearList": self.is_gear_list, "slot": self.slot,
                "sortedByStat": self.sorted_by_stat, "cells": [c.as_dict() for c in self.cells],
                "details": self.details, "title": self.title, "hero": self.hero}


class _Scale:
    def __init__(self, w: int, h: int):
        self.s = w / REF_W
        self.w, self.h = w, h

    def __call__(self, v: float) -> int:
        return int(round(v * self.s))

    def box(self, b) -> tuple:
        return tuple(self(v) for v in b)


def _crop(img, box):
    x0, y0, x1, y1 = box
    h, w = img.shape[:2]
    return img[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]


def read_screen(img) -> GearListScreen:
    """Read a BGR capture (numpy array) of the game."""
    h, w = img.shape[:2]
    sc = _Scale(w, h)
    title = " ".join(line.text for line in ocr.read(_crop(img, sc.box(TITLE)), scale=max(1.0, 1.5 / sc.s)))
    screen = GearListScreen(w, h, "manage equipment" in title.lower(), title=title)
    if not screen.is_gear_list:
        return screen
    screen.hero = " ".join(line.text for line in ocr.read(_crop(img, sc.box(HERO)), scale=max(1.0, 1.5 / sc.s)))
    screen.slot = _active_tab(img, sc)
    sub = " ".join(line.text for line in ocr.read(_crop(img, sc.box(SUBSTAT1)), scale=max(1.0, 1.5 / sc.s)))
    screen.sorted_by_stat = not re.search(r"\bA[l1I|]{2}\b", sub)
    screen.cells = read_cells(img, sc)
    screen.details = read_details(img, sc)
    return screen


def _active_tab(img, sc) -> str | None:
    """The open tab has a bright blue background."""
    import numpy as np
    scores = []
    for x in TAB_X:
        part = _crop(img, (sc(x - 30), sc(TAB_Y[0]), sc(x + 30), sc(TAB_Y[1]))).astype(int)
        b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
        scores.append(float(np.mean((b > 150) & (b > r + 60))))
    best = max(range(len(scores)), key=lambda i: scores[i])
    ordered = sorted(scores)
    if ordered[-1] < 0.15 or ordered[-1] - ordered[-2] < 0.1:
        return None
    return SLOTS[best]


# --- the grid ---

def _columns(sc) -> list:
    return [(sc(GRID_X0 + COL_PITCH * k), sc(GRID_X0 + COL_PITCH * k + CELL_W)) for k in range(COLS)]


def row_bottoms(img, sc=None) -> list:
    """The y of each visible row's frame bottom, top to bottom.

    The rows repeat every ROW_PITCH pixels, so the scroll position is found by fitting that
    pattern to the background-blue gaps between rows, then refined on the sharp edge where a
    square's dark frame meets the background.
    """
    import numpy as np
    if sc is None:
        sc = _Scale(img.shape[1], img.shape[0])
    cols = _columns(sc)
    x_lo, x_hi = cols[0][0], cols[-1][1]
    top, bottom = sc(GRID_TOP), sc(GRID_BOTTOM)
    b, g, r = (img[:, :, i].astype(int) for i in range(3))
    bg = (b >= 105) & (b <= 170) & (g >= 45) & (g <= 100) & (r >= 10) & (r <= 55)
    prof = bg[top:bottom, x_lo:x_hi].mean(axis=1)
    pitch, gap = ROW_PITCH * sc.s, max(4, sc(ROW_GAP))
    best = None
    for tenth in range(int(pitch * 10)):
        ph = tenth / 10
        idx = [int(round(ph + k * pitch + d)) for k in range(-1, 5) for d in range(gap)]
        idx = [i for i in idx if 0 <= i < len(prof)]
        score = prof[idx].mean() if idx else 0
        if best is None or score > best[0]:
            best = (score, ph)
    if best is None or best[0] - prof.mean() < 0.04:
        return []  # no row pattern: the list is empty or this isn't the grid
    inner = np.concatenate([np.arange(x0 + sc(12), x1 - sc(12)) for x0, x1 in cols])
    blue = img[:, inner, 0].astype(float).mean(axis=1)
    step = max(2, sc(4))
    edge = np.zeros_like(blue)
    edge[step:] = blue[step:] - blue[:-step]  # dark above, light below
    ys = []
    k = -2
    while True:
        guess = top + best[1] + k * pitch
        k += 1
        if guess > bottom + sc(20):
            break
        lo, hi = int(guess - sc(16)), int(guess + sc(10))
        if lo < top or hi > bottom:
            continue
        ys.append(lo + int(np.argmax(edge[lo:hi])))
    return ys


def read_cells(img, sc=None) -> list:
    if sc is None:
        sc = _Scale(img.shape[1], img.shape[0])
    cells = []
    for row, yb in enumerate(row_bottoms(img, sc)):
        for col, (x0, x1) in enumerate(_columns(sc)):
            cell = Cell(row, col, (x0, yb - sc(CELL_H), x1, yb))
            _read_cell(img, sc, cell)
            cells.append(cell)
    _read_values(img, sc, cells)
    return cells


def _read_cell(img, sc, cell: Cell) -> None:
    import numpy as np
    x0, _, x1, yb = cell.box
    strip = _crop(img, (x0 + sc(10), yb - sc(28), x1 - sc(10), yb - sc(8))).astype(int)
    if strip.size == 0 or _background(strip).mean() > 0.6:
        cell.empty = True  # past the end of the list: just the list's background
        return
    patches = [_crop(img, (x0 + sc(6), yb - sc(104), x0 + sc(13), yb - sc(80))),
               _crop(img, (x1 - sc(13), yb - sc(104), x1 - sc(6), yb - sc(80))),
               _crop(img, (x0 + sc(30), yb - sc(126), x1 - sc(40), yb - sc(118)))]
    cell.rank = _rank(patches)
    cell.worn = _has_portrait(img, sc, x0, yb)
    cell.set = _set_of(_crop(img, (x1 - sc(38), yb - sc(72), x1 + sc(4), yb - sc(30))), sc)
    del np


def _background(part):
    b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
    return (b >= 105) & (b <= 170) & (g >= 45) & (g <= 100) & (r >= 10) & (r <= 55)


def _rank(patches) -> str | None:
    """Rank from the background colour around the item art: red Epic, magenta Heroic.

    Item art can cover a sample spot, so each spot votes and spots that show something else
    (often the dark blue of the art) are ignored. Blue (Rare) and other ranks are left as None:
    they are rare in a geared account and easily confused with art.
    """
    import cv2
    import numpy as np
    votes = []
    for patch in patches:
        if patch.size == 0:
            continue
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
        sat = hsv[(hsv[:, 1] > 70) & (hsv[:, 2] > 50)]
        if len(sat) < len(hsv) * 0.4:
            continue
        hue = float(np.median(sat[:, 0]))
        if hue < 10 or hue >= 172:
            votes.append("Epic")
        elif 135 <= hue < 172:
            votes.append("Heroic")
    if not votes:
        return None
    best = max(set(votes), key=votes.count)
    return best if votes.count(best) * 2 > len(votes) else None


def _has_portrait(img, sc, x0, yb) -> bool:
    """A wearer's portrait is a round picture at the square's bottom left. It sticks out of the
    item art into the dark frame below and left of it, which is otherwise plain dark navy."""
    import numpy as np
    s = sc.s
    cx, cy, radius = x0 + 20 * s, yb - 57 * s, 21 * s
    xa, xb, ya, yb2 = max(0, int(cx - radius)), int(cx + radius) + 1, max(0, int(cy - radius)), int(cy + radius) + 1
    part = img[ya:yb2, xa:xb]
    if part.size == 0:
        return False
    yy, xx = np.mgrid[ya:ya + part.shape[0], xa:xa + part.shape[1]]
    disc = (xx - cx) ** 2 + (yy - cy) ** 2 <= radius * radius
    outside_art = (yy > yb - 38 * s) | (xx < x0 + 4 * s)
    m = disc & outside_art
    return bool(m.any()) and float((part.max(axis=2)[m] > 95).mean()) > 0.2


_SET_GLYPHS = None


def _gold(bgr):
    """Gold pixels: the set badge's border and glyph."""
    import cv2
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 0] >= 8) & (hsv[:, :, 0] <= 35) & (hsv[:, :, 1] >= 50) & (hsv[:, :, 2] >= 120))


def _glyph(mask):
    """The gold shape cut to the badge's outline, at a fixed size, without the border."""
    import cv2
    import numpy as np
    ys, xs = np.nonzero(mask)
    if len(xs) < 10:
        return None
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    m = cv2.resize(m, (40, 40), interpolation=cv2.INTER_AREA)[6:34, 6:34]
    m = m - m.mean()
    norm = float(np.sqrt((m * m).sum()))
    return m / norm if norm else None


def _set_glyphs():
    """Glyphs of the set icons (Fribbels' copies of the game's art, downloaded and cached by gamedata)."""
    global _SET_GLYPHS
    if _SET_GLYPHS is None:
        import cv2
        import numpy as np
        from e7ge import gamedata
        from e7ge.stats import SET_NAMES
        glyphs = {}
        for set_name in SET_NAMES:
            data = gamedata.icon_bytes("set", set_name[:-3].lower())
            im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) if data else None
            if im is None or im.ndim != 3 or im.shape[2] != 4:
                continue
            glyph = _glyph(_gold(im[:, :, :3]) & (im[:, :, 3] > 128))
            if glyph is not None:
                glyphs[set_name] = glyph
        _SET_GLYPHS = glyphs
    return _SET_GLYPHS


def _set_of(patch, sc) -> str | None:
    """The set, by comparing the badge's gold glyph with each set icon's glyph."""
    if patch.size == 0:
        return None
    glyph = _glyph(_gold(patch))
    if glyph is None:
        return None
    scores = sorted(((float((glyph * g).sum()), name) for name, g in _set_glyphs().items()), reverse=True)
    if not scores or scores[0][0] < 0.25 or (len(scores) > 1 and scores[0][0] - scores[1][0] < 0.015):
        return None
    return scores[0][1]


def _read_values(img, sc, cells) -> None:
    """Main stat values under the squares, with RapidOCR's recognizer (see rec.py)."""
    from e7ge.reader import rec
    for c in cells:
        if c.empty:
            continue
        x0, _, x1, yb = c.box
        piece = _crop(img, (x0 + sc(44), yb - sc(29), x1 - sc(10), yb - sc(7)))
        if piece.size == 0 or piece.shape[0] < sc(18):
            continue  # cut off at the bottom of the list
        text, conf = rec.read_line(piece)
        if conf >= 0.8:
            c.main = _clean_value(text)


def _clean_value(text: str) -> str | None:
    t = text.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1").replace(",", "")
    m = re.search(r"\d+%?", t)
    return m.group(0) if m else None


# --- the selected item's details panel ---

RANKS = ("Epic", "Heroic", "Rare", "Good", "Normal")
STAT_LABELS = {
    "attack": "Attack", "defense": "Defense", "health": "Health", "speed": "Speed",
    "critical hit chance": "CriticalHitChance", "critical hit damage": "CriticalHitDamage",
    "effectiveness": "Effectiveness", "effect resistance": "EffectResistance",
}


def read_details(img, sc=None) -> dict | None:
    """The selected item's details panel, or None when no item is selected.

    Windows' OCR finds the lines (labels, name, set, wearer); each stat value is then read again
    with the recognizer, because Windows' OCR misreads values with a % sign ("7%" as "70/0").
    """
    from e7ge.reader import rec
    if sc is None:
        sc = _Scale(img.shape[1], img.shape[0])
    panel = _crop(img, sc.box(DETAIL))
    lines = ocr.read(panel, scale=max(1.0, 1.0 / sc.s))

    def value_at(cy: float) -> str | None:
        piece = _crop(panel, (sc(235), int(cy - 13 * sc.s), sc(350), int(cy + 13 * sc.s)))
        text, conf = rec.read_line(piece)
        return text if conf >= 0.8 else None

    return parse_details([(ln.text, ln.x, ln.cy, ln.right) for ln in lines], sc.s, value_at)


def _number(text: str | None):
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(%?)", text.replace(",", "").replace("O", "0"))
    return (float(m.group(1)), bool(m.group(2))) if m else None


def parse_details(lines: list, s: float = 1.0, value_at=None) -> dict | None:
    """Parse the details panel from OCR lines [(text, x, center y, right x)] in panel pixels.

    `s` is the capture's scale against 1493 × 840. `value_at(y)` re-reads the value on the
    right at height y; without it the OCR's own value lines are used.
    """
    def clean(t):
        return re.sub(r"[^a-z ]", "", t.lower()).strip()

    # The rank on its own line; a stray mark from the item art may come before it ("a Heroic").
    rank_re = re.compile(r"(?:^|\s)(" + "|".join(RANKS) + r")$")
    rank_line = next(((m.group(1), x, y) for t, x, y, r in lines if (m := rank_re.search(t.strip()))), None)
    score_y = next((y for t, x, y, r in lines if "equipment score" in t.lower()), None)
    if rank_line is None or score_y is None:
        return None
    gear = next((g for g in SLOTS for t, *_ in lines if clean(t).endswith(g.lower())), None)
    values = [(t, y) for t, x, y, r in lines if x >= 200 * s and _number(t)]
    stats = []
    for t, x, y, r in sorted(lines, key=lambda v: v[2]):
        label = clean(t)
        if label.startswith("v "):
            label = label[2:]  # the main stat's icon reads as a "V"
        stat = STAT_LABELS.get(label)
        if stat is None or x > 150 * s or y > score_y:
            continue
        number = _number(value_at(y)) if value_at else None
        if number is None:
            near = min(values, key=lambda v: abs(v[1] - y), default=None)
            number = _number(near[0]) if near and abs(near[1] - y) <= 12 * s else None
        if number is None:
            continue
        value, pct = number
        name = stat
        if stat in ("Attack", "Defense", "Health") and pct:
            name += "Percent"
        elif stat not in ("Attack", "Defense", "Health", "Speed"):
            name += "Percent"
        stats.append({"type": name, "value": value})
    set_name = None
    for t, *_ in lines:
        m = re.search(r"([A-Za-z]+)\s*Set\s*\(", t)
        if m:
            set_name = m.group(1).capitalize() + "Set"
            break
    equipped = not any("not equipped" in t.lower() for t, *_ in lines)
    worn_by = None
    if equipped:
        lv = next(((x, y) for t, x, y, r in lines if "lv" in clean(t).split()), None)
        if lv:
            names = [t.strip() for t, x, y, r in sorted(lines, key=lambda v: v[2])
                     if y > lv[1] + 8 * s and x > lv[0] - 20 * s]
            worn_by = " ".join(names) or None
    name_lines = [t.strip() for t, x, y, r in sorted(lines, key=lambda v: v[2])
                  if rank_line[2] < y < (min((v[2] for v in lines if clean(v[0]).endswith((gear or "?").lower())),
                                             default=rank_line[2]) + 70 * s)
                  and x >= rank_line[1] - 5 * s and not clean(t).endswith((gear or "?").lower())]
    return {"rank": rank_line[0].strip(), "gear": gear, "name": " ".join(name_lines) or None,
            "main": stats[0] if stats else None, "substats": stats[1:5], "set": set_name,
            "wornBy": worn_by, "equipped": equipped}
