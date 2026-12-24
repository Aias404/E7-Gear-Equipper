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
- the selected item's details panel, if an item is selected;
- otherwise the hero's own gear (rank and set per slot) and stats column;
- whether the Substat 1 list is open, which option is picked and the direction;
- whether a dialog covers the screen (then nothing else is read).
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
    selected: bool = False  # the pale yellow frame of the selected square

    def as_dict(self) -> dict:
        return {"row": self.row, "col": self.col, "box": [round(v) for v in self.box], "rank": self.rank,
                "worn": self.worn, "set": self.set, "main": self.main, "empty": self.empty,
                "selected": self.selected}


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
    covered: bool = False  # a dialog lies over the screen
    sort_popup: dict | None = None  # the Substat 1 list, when it's open
    hero_panel: dict | None = None  # the hero's gear and stats, when no item is selected
    dialog: dict | None = None  # the confirm dialog after Change, when it's the thing on top (read_change_dialog)
    pending: bool = False  # the left side is still moving, so it wasn't read yet (watch mode)
    picks: dict | None = None  # {slot: picked} from the preview squares in the middle (read_picks)

    def as_dict(self) -> dict:
        return {"width": self.width, "height": self.height, "isGearList": self.is_gear_list, "slot": self.slot,
                "sortedByStat": self.sorted_by_stat, "cells": [c.as_dict() for c in self.cells],
                "details": self.details, "title": self.title, "hero": self.hero, "covered": self.covered,
                "sortPopup": self.sort_popup, "heroPanel": self.hero_panel, "dialog": self.dialog}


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


def read_hero_name(img, sc) -> str:
    """The hero's name (then its stars). Windows OCR finds nothing in this wide box when the name is one
    short word ("Rem", live 2026-12-24): then it's read again as dark text on light with a margin round it."""
    import numpy as np
    part, scale = _crop(img, sc.box(HERO)), max(1.0, 1.5 / sc.s)
    text = " ".join(line.text for line in ocr.read(part, scale=scale))
    if part.size == 0 or re.search(r"\w\w", text):
        return text
    gray = np.pad(255 - part.min(axis=2), sc(20), constant_values=255)
    return " ".join(line.text for line in ocr.read(np.repeat(gray[:, :, None], 3, axis=2), scale=scale)) or text


def read_screen(img) -> GearListScreen:
    """Read a BGR capture (numpy array) of the game."""
    h, w = img.shape[:2]
    sc = _Scale(w, h)
    title = " ".join(line.text for line in ocr.read(_crop(img, sc.box(TITLE)), scale=max(1.0, 1.5 / sc.s)))
    screen = GearListScreen(w, h, "manage equipment" in title.lower(), title=title)
    if not screen.is_gear_list:
        return screen
    if is_covered(img, sc):
        screen.covered = True  # a dialog is on top: don't guess what's under it
        screen.dialog = read_change_dialog(img, sc)
        return screen
    screen.hero = read_hero_name(img, sc)
    screen.slot = _active_tab(img, sc)
    sub = " ".join(line.text for line in ocr.read(_crop(img, sc.box(SUBSTAT1)), scale=max(1.0, 1.5 / sc.s)))
    screen.sorted_by_stat = not re.search(r"\bA[l1I|]{2}\b", sub)
    screen.sort_popup = read_sort_popup(img, sc)
    if screen.sort_popup is None:  # the open list covers the top rows of the grid
        screen.cells = read_cells(img, sc)
    screen.picks = read_picks(img, sc)
    # A selected square is a sign, not read by OCR, that the left panel shows an item's details
    screen.details = read_details(img, sc, selected=any(c.selected for c in screen.cells))
    if screen.details is None:  # the details panel takes the place of the hero's gear and stats
        screen.hero_panel = read_hero_panel(img, sc)
    return screen


# --- dialogs, the Substat 1 list, the hero's own gear and stats ---

CHANGE_BUTTON = (1180, 760, 1260, 805)  # a patch of the Change button
# Always-bright places (title text, tab icons, the "Enhance" label) and the brightness they never
# drop below (measured about 255 / 254 / 198). A dialog's dark overlay brings them to about 100.
BRIGHT_SPOTS = (((60, 15, 340, 65), 200), ((860, 95, 1290, 155), 200), ((960, 765, 1090, 800), 160))


def bright_levels(img, sc) -> list:
    """How bright each of BRIGHT_SPOTS is (99th percentile of the brightest channel; 0 if off-picture)."""
    import numpy as np
    out = []
    for box, _ in BRIGHT_SPOTS:
        part = _crop(img, sc.box(box))
        out.append(0 if part.size == 0 else round(float(np.percentile(part.max(axis=2), 99)), 1))
    return out


def is_covered(img, sc) -> bool:
    """Something lies over the screen: a dialog dims everything around it.
    Measured on captures without a dialog; no real dialog has been captured yet."""
    return any(level < least for level, (_, least) in zip(bright_levels(img, sc), BRIGHT_SPOTS))


# The confirm dialog after pressing Change (first captured 2026-12-05, Steam client): the title
# "Change", "Equipment will change as follows:", the CP before > after, and a brown Cancel and a
# green Change button. It comes up both for an item another hero wears and for one nobody wears
# (seen on three heroes). Confirming sends the game back to the Weapon tab with
# nothing selected, so the details panel never shows the new wearer.
DIALOG_CANCEL = (507, 583, 735, 650)
DIALOG_CHANGE = (757, 583, 1035, 650)
DIALOG_CP = ((495, 470, 660, 530), (825, 470, 1010, 530))  # before, after
DIALOG_AREA = (480, 160, 1050, 660)


def _mean_bgr(img, sc, box) -> tuple | None:
    import numpy as np
    part = _crop(img, sc.box(box))
    if part.size == 0:
        return None
    return tuple(float(v) for v in np.asarray(part).reshape(-1, 3).mean(axis=0))


def read_change_dialog(img, sc, numbers: bool = True) -> dict | None:
    """The confirm dialog after Change: where its two buttons are and the CP before and after
    (None where unreadable). None if the green Change and brown Cancel buttons aren't both there.
    The buttons were measured as BGR (46, 78, 45) and (47, 63, 78) on average; the same places
    without the dialog are dark blue or brown-grey with blue on top."""
    change, cancel = _mean_bgr(img, sc, DIALOG_CHANGE), _mean_bgr(img, sc, DIALOG_CANCEL)
    if change is None or cancel is None:
        return None
    if not (change[1] > change[0] + 15 and change[1] > change[2] + 15):
        return None
    if not (cancel[2] > cancel[0] + 15 and cancel[2] > cancel[1] + 5):
        return None

    def centre(box):
        x0, y0, x1, y1 = sc.box(box)
        return [round((x0 + x1) / 2), round((y0 + y1) / 2)]

    out = {"kind": "change", "change": centre(DIALOG_CHANGE), "cancel": centre(DIALOG_CANCEL),
           "cpBefore": None, "cpAfter": None}
    if numbers:
        from e7ge.reader import rec
        for key, box in zip(("cpBefore", "cpAfter"), DIALOG_CP):
            text, conf = rec.read_line(_crop(img, sc.box(box)))
            digits = re.sub(r"[^0-9]", "", text or "")
            if conf >= 0.8 and digits:
                out[key] = int(digits)
    return out


# The game's own "Are you sure you want to quit the game?" dialog (closing the window, Esc; seen
# 2026-12-05 over Sea Phantom Politis's hero page): brown Cancel, dark blue Confirm, both buttons
# exactly as wide as the Change dialog's, 80 px higher. Reload confirms it (scanner/auto.py).
QUIT_CANCEL = (507, 503, 735, 570)
QUIT_CONFIRM = (757, 503, 1035, 570)


def read_quit_dialog(img, sc) -> list | None:
    """Where the quit dialog's Confirm is, or None if the brown Cancel / blue Confirm aren't there."""
    confirm, cancel = _mean_bgr(img, sc, QUIT_CONFIRM), _mean_bgr(img, sc, QUIT_CANCEL)
    if confirm is None or cancel is None:
        return None
    if not (confirm[0] > confirm[2] + 15 and confirm[0] > confirm[1]):
        return None
    if not (cancel[2] > cancel[0] + 15 and cancel[2] > cancel[1] + 5):
        return None
    x0, y0, x1, y1 = sc.box(QUIT_CONFIRM)
    return [round((x0 + x1) / 2), round((y0 + y1) / 2)]


def change_enabled(img, sc) -> bool:
    """The Change button is green only while an item is selected (grey otherwise)."""
    import numpy as np
    part = _crop(img, sc.box(CHANGE_BUTTON))
    if part.size == 0:
        return False
    b, g, r = (float(v) for v in np.asarray(part).reshape(-1, 3).mean(axis=0))
    return g > b + 15 and g > r + 15 and g > 55


# The Substat 1 list: two columns of six options, always in this order.
SORT_OPTIONS = (None, "Attack", "Defense", "Health", "AttackPercent", "DefensePercent",
                "HealthPercent", "Speed", "CriticalHitChancePercent", "CriticalHitDamagePercent",
                "EffectivenessPercent", "EffectResistancePercent")  # None: "All"
SORT_COL_RIGHT = (1083, 1440)  # right edge of each column's options
SORT_OPTION_W, SORT_ROW_Y, SORT_ROW_PITCH = 340, 314, 56
SORT_AREA = (745, 300, 1440, 620)


def sort_option_box(stat: str | None, sc=None) -> tuple:
    """Where an option of the Substat 1 list is (capture pixels)."""
    k = SORT_OPTIONS.index(stat)
    right = SORT_COL_RIGHT[k // 6]
    y = SORT_ROW_Y + SORT_ROW_PITCH * (k % 6)
    box = (right - SORT_OPTION_W, y - 24, right, y + 24)
    return sc.box(box) if sc else box


def read_sort_popup(img, sc) -> dict | None:
    """The open Substat 1 list: which option is picked and the direction. None when it's closed."""
    def bright(box):
        part = _crop(img, sc.box(box))
        return float((part.min(axis=2) > 200).mean()) if part.size else 0.0

    area = _crop(img, sc.box(SORT_AREA))
    if area.size == 0 or float((area.max(axis=2) < 40).mean()) < 0.6:
        return None
    scores = []
    for k in range(len(SORT_OPTIONS)):
        right = SORT_COL_RIGHT[k // 6]
        y = SORT_ROW_Y + SORT_ROW_PITCH * (k % 6)
        scores.append(bright((right - 330, y - 20, right - 10, y + 20)))
    k = max(range(len(scores)), key=lambda i: scores[i])
    if scores[k] < 0.4:
        return {"stat": None, "picked": False, "descending": None}
    stat = SORT_OPTIONS[k]
    descending = None
    if stat is not None:  # the white circle of the ▲▼ toggle sits on the chosen direction
        right = SORT_COL_RIGHT[k // 6]
        y = SORT_ROW_Y + SORT_ROW_PITCH * (k % 6)
        descending = bright((right - 43, y - 15, right - 8, y + 15)) > bright((right - 78, y - 15, right - 43, y + 15))
    return {"stat": stat, "picked": True, "descending": descending}


# The preview in the middle: the hero's six squares as they will be after Change. Picks made on
# different tabs add up (seen on Bunny Girl Maid Cecilia, 2026-12-05); a picked slot's square is in
# full colour (white "+15" text and highlights), the others are darkened (brightest pixel about 150).
PICK_X0, PICK_W, PICK_Y = (458, 571, 684), 92, ((168, 255), (278, 365))
PICK_WHITE = 225  # a pixel this bright (brightest channel) only shows on a picked square
PICK_MIN = 0.001  # share of such pixels a picked square has at least


def read_picks(img, sc) -> dict:
    """{slot: True if that slot has a pick waiting for Change}."""
    out = {}
    for n, slot in enumerate(SLOTS):
        x0, (y0, y1) = PICK_X0[n % 3], PICK_Y[n // 3]
        part = _crop(img, sc.box((x0 + 4, y0 + 4, x0 + PICK_W - 4, y1 - 4)))
        out[slot] = bool(part.size) and float((part.max(axis=2) >= PICK_WHITE).mean()) >= PICK_MIN
    return out


# The hero's gear (top left, Weapon/Helmet/Armor over Necklace/Ring/Boots) and stats column.
WORN_X0, WORN_W, WORN_ART_BOTTOM = (63, 177, 291), 93, (251, 360)
HERO_STATS = ("atk", "def", "hp", "spd", "cr", "cd", "eff", "res", "dac")  # Fribbels' names, in screen order
STATS_Y0, STATS_PITCH = 451, 27.3
# The hero's small set badges match poorly: on Straze (2026-12-05) Torrent read as Speed (0.27-0.31 against
# 0.31-0.35 for real Speed badges), which stopped a correct equip. Only a near-certain match counts there.
HERO_SET_MIN = 0.5


def read_hero_panel(img, sc) -> dict:
    """What the hero wears (rank and set per slot) and the hero's stats, as the game shows them."""
    from e7ge.reader import rec
    worn = {}
    for n, slot in enumerate(SLOTS):
        x0, ab = WORN_X0[n % 3], WORN_ART_BOTTOM[n // 3]
        x1 = x0 + WORN_W
        patches = [_crop(img, sc.box((x0 + 4, ab - 70, x0 + 10, ab - 45))),
                   _crop(img, sc.box((x1 - 10, ab - 75, x1 - 4, ab - 50))),
                   _crop(img, sc.box((x0 + 25, ab - 88, x1 - 35, ab - 82))),
                   _crop(img, sc.box((x0 + 3, ab - 14, x0 + 12, ab - 4)))]
        # The bottom-left corner is rarely covered by the art (red feathers on Elvira's Heroic helmet
        # outvoted its magenta, 2026-12-05), so it counts twice.
        worn[slot] = {"rank": _rank(patches, (1, 1, 1, 2)), "set": _set_of(_crop(img, sc.box((x1 - 31, ab - 32, x1 + 4, ab + 3))), sc,
                                                             HERO_SET_MIN),
                      "box": list(sc.box((x0, ab - 88, x1, ab)))}
    stats = {}
    for k, key in enumerate(HERO_STATS):
        y = STATS_Y0 + STATS_PITCH * k
        text, conf = rec.read_line(_crop(img, sc.box((285, y - 13, 382, y + 13))))
        number = _number(text) if conf >= 0.8 else None
        stats[key] = number[0] if number else None
    return {"worn": worn, "stats": stats}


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
    guesses = []
    k = -2
    while True:
        guess = top + best[1] + k * pitch
        k += 1
        if guess > bottom + sc(20):
            break
        if int(guess - sc(16)) < top or int(guess + sc(10)) > bottom:
            continue
        guesses.append(guess)
    if not guesses:
        return []
    # One shift for every row (they all move together), then a few pixels each. Each row on its own
    # once took the list's bottom border for the last row's frame (13 px off; Eternal Wanderer Ludwig,
    # live 2026-12-07), so its numbers were read from the wrong place and the list "didn't match".
    near = max(1, sc(3))
    shifts = range(-sc(16), sc(10))
    shift = max(shifts, key=lambda d: sum(edge[int(round(g + d)) - 1:int(round(g + d)) + 2].max(initial=0) for g in guesses))
    ys = []
    for g in guesses:
        lo = max(top, int(round(g + shift)) - near)
        ys.append(lo + int(np.argmax(edge[lo:min(bottom, lo + 2 * near + 1)])))
    return ys


def read_cells(img, sc=None, values: bool = True) -> list:
    """The visible squares. Without values the numbers under them aren't read (much faster)."""
    if sc is None:
        sc = _Scale(img.shape[1], img.shape[0])
    cells = []
    for row, yb in enumerate(row_bottoms(img, sc)):
        for col, (x0, x1) in enumerate(_columns(sc)):
            cell = Cell(row, col, (x0, yb - sc(CELL_H), x1, yb))
            _read_cell(img, sc, cell)
            cells.append(cell)
    if values:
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
    cell.selected = _selected(img, sc, cell)
    del np


SELECTED_MIN = 0.6  # share of rows with frame pixels, on both sides (seen: 0.8-0.96 selected, at most 0.1 not)


def _selected(img, sc, cell: Cell) -> bool:
    """The selected square has a thin pale yellow frame just outside its dark one (2-3 px, about
    BGR 170 220 215; measured on Aubade Ludwig, Death Dealer Ray and Faithless Lidica, 2026-12-06).
    Each side strip must show it on most rows."""
    x0, _, x1, yb = cell.box
    ya, yb2 = max(0, int(yb - sc(110))), int(yb - sc(20))
    for xa, xb in ((x0 - sc(9), x0 - sc(1)), (x1 + sc(1), x1 + sc(9))):
        part = img[ya:yb2, max(0, xa):max(0, xb)].astype(int)
        if part.size == 0:
            return False
        b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
        if float(((g > 150) & (r > 150) & (r > b + 20)).any(axis=1).mean()) < SELECTED_MIN:
            return False
    return True


def _background(part):
    b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
    return (b >= 105) & (b <= 170) & (g >= 45) & (g <= 100) & (r >= 10) & (r <= 55)


def _rank(patches, weights=None) -> str | None:
    """Rank from the background colour around the item art: red Epic, magenta Heroic.

    Item art can cover a sample spot, so each spot votes and spots that show something else
    (often the dark blue of the art) are ignored. Blue (Rare) and other ranks are left as None:
    they are rare in a geared account and easily confused with art.
    """
    import cv2
    import numpy as np
    votes = []
    for n, patch in enumerate(patches):
        if patch.size == 0:
            continue
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
        sat = hsv[(hsv[:, 1] > 70) & (hsv[:, 2] > 50)]
        if len(sat) < len(hsv) * 0.4:
            continue
        hue = float(np.median(sat[:, 0]))
        weight = weights[n] if weights else 1
        if hue < 10 or hue >= 172:
            votes += ["Epic"] * weight
        elif 135 <= hue < 172:
            votes += ["Heroic"] * weight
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


def _set_of(patch, sc, min_score: float = 0.25) -> str | None:
    """The set, by comparing the badge's gold glyph with each set icon's glyph."""
    if patch.size == 0:
        return None
    glyph = _glyph(_gold(patch))
    if glyph is None:
        return None
    scores = sorted(((float((glyph * g).sum()), name) for name, g in _set_glyphs().items()), reverse=True)
    if not scores or scores[0][0] < min_score or (len(scores) > 1 and scores[0][0] - scores[1][0] < 0.015):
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


def _stat_label(label: str) -> str | None:
    """A substat's label as read. A modified substat has a small ⟳ icon after its name, which the OCR
    reads as a letter or two ("Health O"; seen on a real capture, 2026-12-05), so a short tail is dropped."""
    if label in STAT_LABELS:
        return STAT_LABELS[label]
    for known in sorted(STAT_LABELS, key=len, reverse=True):
        tail = label[len(known):] if label.startswith(known) else None
        if tail and ((tail.startswith(" ") and len(tail) <= 4) or len(tail) <= 2):  # "health o", "healthg"
            return STAT_LABELS[known]
    return None


def read_details(img, sc=None, selected: bool = False) -> dict | None:
    """The selected item's details panel, or None when no item is selected.
    `selected`: a square of the grid shows the selection frame (see parse_details).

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

    return parse_details([(ln.text, ln.x, ln.cy, ln.right) for ln in lines], sc.s, value_at, selected)


def _number(text: str | None):
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(%?)", text.replace(",", "").replace("O", "0"))
    return (float(m.group(1)), bool(m.group(2))) if m else None


def parse_details(lines: list, s: float = 1.0, value_at=None, selected: bool = False) -> dict | None:
    """Parse the details panel from OCR lines [(text, x, center y, right x)] in panel pixels.

    `s` is the capture's scale against 1493 × 840. `value_at(y)` re-reads the value on the
    right at height y; without it the OCR's own value lines are used. `selected`: a grid square
    shows the selection frame, so "Equipment Score" alone marks the panel when OCR missed both
    the rank and the slot (rank, slot and name are then None; the stats are still read and checked).
    """
    def clean(t):
        return re.sub(r"[^a-z ]", "", t.lower()).strip()

    # The rank on its own line, or with the slot after it when both fit ("Epic Armor", seen on a
    # real capture); a stray mark from the item art may come before it ("a Heroic").
    rank_re = re.compile(r"(?:^|[^A-Za-z])(" + "|".join(RANKS) + r")(?:\s+(?:" + "|".join(SLOTS) + r"))?$")
    rank_line = next(((m.group(1), x, y) for t, x, y, r in lines if (m := rank_re.search(t.strip()))), None)
    if rank_line is None:  # the red rank word over the red art can be missed ("Epic" over Yufine's
        # weapon, live 2026-12-05): the slot on a line of its own marks the place, the rank stays unknown
        # (at the top right of the panel, next to the item's picture)
        rank_line = next(((None, x, y) for t, x, y, r in lines
                          if clean(t) in {g.lower() for g in SLOTS} and x >= 120 * s and y < 150 * s), None)
    score_y = next((y for t, x, y, r in lines if "equipment score" in t.lower()), None)
    if score_y is None or (rank_line is None and not selected):
        return None
    gear = next((g for g in SLOTS for t, *_ in lines if clean(t).endswith(g.lower())), None)
    values = [(t, y) for t, x, y, r in lines if x >= 200 * s and _number(t)]
    stats = []
    for t, x, y, r in sorted(lines, key=lambda v: v[2]):
        label = clean(t)
        stat = _stat_label(label)
        if stat is None and re.match(r"^[a-z]{1,2} ", label):
            stat = _stat_label(label.split(" ", 1)[1])  # the main stat's icon reads as "V" or "O"
        if stat is None or x > 150 * s or y > score_y:
            continue
        number = _number(value_at(y)) if value_at else None
        if number is None:  # the value on the same OCR line ("O Critical Hit Damage 70%")
            m = re.search(r"(\d[\d,.]*\s*%?)\s*$", t)
            number = _number(m.group(1)) if m else None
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
    name_lines = [] if rank_line is None else [
                  t.strip() for t, x, y, r in sorted(lines, key=lambda v: v[2])
                  if rank_line[2] < y < (min((v[2] for v in lines if clean(v[0]).endswith((gear or "?").lower())),
                                             default=rank_line[2]) + 70 * s)
                  and x >= rank_line[1] - 5 * s and not clean(t).endswith((gear or "?").lower())]
    return {"rank": rank_line[0].strip() if rank_line and rank_line[0] else None, "gear": gear, "name": " ".join(name_lines) or None,
            "main": stats[0] if stats else None, "substats": stats[1:5], "set": set_name,
            "wornBy": worn_by, "equipped": equipped}
