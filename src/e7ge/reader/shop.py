"""Reads a capture of the Secret Shop (only reads, never clicks): phase 2 of the shop refresh.

Positions were measured on Henwei's 988 × 556 captures (2026-12-21) and are stored at the gear
reader's 1493 × 840 reference, scaled to the capture's real size.

What is read:
- the title ("Secret Shop"), gold and skystones (top right);
- every shop row that is fully visible: category, name, price, sold or not, where its Buy is;
- the Refresh button's place;
- a dialog on top: "Use Skystone to refresh?" (Cancel / Confirm) or Buy (Cancel / Buy with the
  price), each told by its buttons' colours and its text.

Rows are found by the gold coin left of each price, which a sold row (greyed, "0/1") keeps too.
Items are told apart by name and price only: no game picture is kept in this repository.
"""

from __future__ import annotations

import difflib
import re

from e7ge.reader import gearlist, ocr

TITLE = (0, 0, 300, 80)
# Gold and skystones are found by their icons: the header moves left when the game adds an icon there (live
# 2026-12-27, a clock) and with longer numbers.
HEADER = (700, 12, 1420, 66)  # up to the blue menu button
ICON_H = (26, 40)  # the coin and the gem are ~32 px tall, the notification dots ~24
NUMBER_Y = (21, 57)
COIN_TO_NUMBER, GEM_TO_NUMBER = 34, 30  # from the icon's left side, past its "+"
NUMBER_GAP = 14  # a gap this wide ends the number
REFRESH_AT = (254, 769)
LIST_TOP = 83  # rows above this lie under the header
COIN_X = (1251, 1288)
COIN_H = (30, 48)  # a whole coin is ~39 px tall
ROW_PITCH = 169.25
# Relative to a row's coin centre (y), all at 1493 wide
TEXT = (801, -32, 1232, 104)  # category, name (1 or 2 lines), "Only 1 available"
PRICE = (1300, -18, 1448, 18)
BUTTON = (1247, 37, 1443, 91)  # the "1/1 Buy" button, green unless sold
BUY_AT = (1390, 64)

# The Refresh dialog has the quit dialog's buttons (gearlist.QUIT_*); this is its message.
REFRESH_TEXT = (453, 355, 1043, 400)  # "Use Skystone to refresh?"
REFRESH_NOT = ("not enough", "insufficient", "purchase", "buy", "lack")
BUY_TITLE = (665, 159, 831, 212)
BUY_ITEM = (740, 363, 1179, 426)  # category, then name
BUY_CANCEL = (453, 564, 668, 624)
BUY_BUTTON = (892, 564, 1043, 624)  # right half of the green Buy (the left half holds the price)
BUY_PRICE = (751, 579, 855, 610)

# What the shop refresh can buy: name and the exact gold price (seen 2026-12-21). Friendship Points only
# when ticked (Henwei 2026-12-21).
WANTED = {"covenant": ("Covenant Bookmarks", 184_000), "mystic": ("Mystic Medals", 280_000),
          "friendship": ("Friendship Points", 18_000)}


def _text(img, sc, box) -> list:
    """OCR lines of a box (capture pixels), top to bottom."""
    lines = ocr.read(gearlist._crop(img, box), scale=max(1.0, 1.5 / sc.s))
    return [line.text.strip() for line in sorted(lines, key=lambda l: l.y) if line.text.strip()]


def _number(img, box, ok=lambda text: True) -> int | None:
    from e7ge.reader import rec
    text, conf = rec.read_line(gearlist._crop(img, box))
    digits = re.sub(r"[^0-9]", "", text or "")
    return int(digits) if conf >= 0.8 and digits and ok(text) else None


def _icons(img, sc, mask) -> list:
    """(left, right) in capture pixels of the header's blobs in `mask` as tall as the coin or the gem."""
    import cv2
    import numpy as np
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    return sorted((sc(HEADER[0]) + int(x), sc(HEADER[0]) + int(x + w)) for x, _, w, h, _ in stats[1:]
                  if sc(ICON_H[0]) <= h <= sc(ICON_H[1]) and sc(14) <= w <= sc(ICON_H[1]))


def _whole(text: str) -> bool:
    """A number read in full: "20,170,683", not "0,68319" (half of one and the start of the next)."""
    return re.fullmatch(r"\d+|[1-9]\d{0,2}([.,]\d{3})+", text.replace(" ", "")) is not None


def read_header(img, sc) -> tuple:
    """(gold, skystones) at the top right; None for one that can't be found for sure (more than one icon looks
    like it) or read in full: no number is safer than a wrong one."""
    part = gearlist._crop(img, sc.box(HEADER)).astype(int)
    b, g, r = part[..., 0], part[..., 1], part[..., 2]
    gems = _icons(img, sc, (b > 120) & (b - r > 60))
    if len(gems) != 1:
        return None, None
    gem = gems[0]
    y0, y1 = sc(NUMBER_Y[0]), sc(NUMBER_Y[1])
    start = end = gem[0] + sc(GEM_TO_NUMBER)
    white = (img[sc(28):sc(52), start:sc(HEADER[2])].min(axis=2) > 170).any(axis=0)
    for x, on in enumerate(white, start):
        if on:
            end = x + 1
        elif x - end >= sc(NUMBER_GAP):
            break
    skystones = _number(img, (start, y0, end + sc(6), y1), _whole) if end > start else None
    coins = [c for c in _icons(img, sc, (r > 150) & (r - b > 90)) if c[1] < gem[0]]
    gold = _number(img, (coins[0][0] + sc(COIN_TO_NUMBER), y0, gem[0] - sc(4), y1), _whole) if len(coins) == 1 else None
    return gold, skystones


def _green(bgr) -> bool:
    b, g, r = bgr
    return g > b + 15 and g > r + 15 and g > 45


def _brown(bgr) -> bool:
    b, g, r = bgr
    return r > b + 15 and r > g + 5


def _mean(img, box) -> tuple | None:
    """Mean BGR of a box in capture pixels."""
    part = gearlist._crop(img, box)
    return tuple(float(v) for v in part.reshape(-1, 3).mean(axis=0)) if part.size else None


def _centre(box) -> list:
    x0, y0, x1, y1 = box
    return [round((x0 + x1) / 2), round((y0 + y1) / 2)]


def coin_rows(img, sc) -> list:
    """Centre y (capture pixels) of each row's coin that is fully below the header."""
    x0, x1 = sc(COIN_X[0]), sc(COIN_X[1])
    part = img[:, x0:x1].astype(int)
    b, g, r = part[..., 0], part[..., 1], part[..., 2]
    on = list(((r - b > 30) & (r > g + 12)).mean(axis=1) > 0.3)  # orange, also greyed (sold: ~BGR 12,38,58)
    out, start = [], None
    for y, v in enumerate(on + [False]):
        if v and start is None:
            start = y
        elif not v and start is not None:
            if start >= sc(LIST_TOP) and sc(COIN_H[0]) <= y - start <= sc(COIN_H[1]):
                out.append((start + y - 1) / 2)
            start = None
    return out


def read_row(img, sc, cy: float, text: bool = True) -> dict | None:
    """One row at coin centre cy, or None if part of it (text or button) is off screen."""
    h = img.shape[0]

    def box(rel):
        return (sc(rel[0]), round(cy + sc(rel[1])), sc(rel[2]), round(cy + sc(rel[3])))

    if round(cy + sc(TEXT[1])) < sc(LIST_TOP) or box(BUTTON)[3] > h:
        return None
    button = _mean(img, box(BUTTON))
    row = {"y": round(cy), "category": None, "name": None, "price": None, "sold": button is None or not _green(button),
           "buy": [sc(BUY_AT[0]), round(cy + sc(BUY_AT[1]))]}
    if text:
        lines = [t for t in _text(img, sc, box(TEXT)) if "available" not in t.lower()]
        if len(lines) >= 2:
            row["category"] = lines.pop(0)
        # OCR can run the faded "Only 1 available" line into the name ("… Only l.vailable", live 2026-12-21)
        row["name"] = re.sub(r"\s+only\b.*$", "", " ".join(lines), flags=re.I) or None
        row["price"] = _number(img, box(PRICE))
    return row


def read_dialog(img, sc, text: bool = True) -> dict | None:
    """The Buy or Refresh dialog when one is on top, else None. kind "unknown": the buttons are
    there but the text doesn't say which dialog (never confirm that one)."""
    cancel, buy = _mean(img, sc.box(BUY_CANCEL)), _mean(img, sc.box(BUY_BUTTON))
    if cancel and buy and _brown(cancel) and _green(buy):
        out = {"kind": "buy", "cancel": _centre(sc.box(BUY_CANCEL)), "buy": _centre(sc.box(BUY_BUTTON)),
               "category": None, "name": None, "price": None}
        if text:
            if "buy" not in " ".join(_text(img, sc, sc.box(BUY_TITLE))).lower():
                out["kind"] = "unknown"
            lines = _text(img, sc, sc.box(BUY_ITEM))
            if len(lines) >= 2:
                out["category"] = lines.pop(0)
            out["name"] = " ".join(lines) or None
            out["price"] = _number(img, sc.box(BUY_PRICE))
        return out
    confirm = gearlist.read_quit_dialog(img, sc)
    if confirm:
        out = {"kind": "refresh", "cancel": _centre(sc.box(gearlist.QUIT_CANCEL)), "confirm": confirm}
        said = " ".join(_text(img, sc, sc.box(REFRESH_TEXT))).lower() if text else ""
        out["text"] = said  # the game's quit question has the same buttons ("Are you sure you want to quit…")
        if text and not ("refresh" in said and "skystone" in said and not any(w in said for w in REFRESH_NOT)):
            out["kind"] = "unknown"  # the same buttons as the game's quit dialog; never "not enough skystones"
        return out
    return None


def read_shop(img) -> dict:
    """Read a BGR capture (numpy array) of the game. isShop False: not the Secret Shop (or a dialog
    hides the title); then only `dialog` may be set."""
    h, w = img.shape[:2]
    sc = gearlist._Scale(w, h)
    out = {"width": w, "height": h, "isShop": False, "title": "", "gold": None, "skystones": None,
           "rows": [], "refresh": [sc(REFRESH_AT[0]), sc(REFRESH_AT[1])], "dialog": read_dialog(img, sc)}
    if out["dialog"]:
        return out  # don't guess what's under it
    out["title"] = " ".join(_text(img, sc, sc.box(TITLE)))
    out["isShop"] = "secret shop" in out["title"].lower()
    if not out["isShop"]:
        return out
    out["gold"], out["skystones"] = read_header(img, sc)
    out["rows"] = [row for cy in coin_rows(img, sc) if (row := read_row(img, sc, cy))]
    for row in out["rows"]:
        row["wanted"] = wanted(row)
    return out


def _letters(s: str | None) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def wanted(item: dict) -> str | None:
    """"covenant" / "mystic" when a row's (or the Buy dialog's) name and exact price are that
    item's, else None. The price must match exactly: a misread name never buys something else."""
    for key, (name, price) in WANTED.items():
        if item.get("price") == price and difflib.SequenceMatcher(None, _letters(item.get("name")),
                                                                  _letters(name)).ratio() >= 0.8:
            return key
    return None
