"""The Secret Shop reader (reader/shop.py). OCR is faked: Windows' OCR only runs on Windows.

Henwei's real captures (988 × 556) are never committed (public repo). Point E7GE_SHOP_CAPTURES at
a folder holding them (shop-top.png, covenant-sold.png, …) to check the pixel parts on them too.
"""

import os
from pathlib import Path

import pytest

from e7ge.reader import gearlist, ocr, shop

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

ROW = ["Summon", "Covenant Bookmarks", "Only 1 available"]


def _fake(monkeypatch, row=ROW, price=("184,000", 0.95), title="Secret Shop", dialog_text=()):
    """OCR answers by the width of the box read (each box the reader reads has its own width)."""
    def read(crop, scale=1.0):
        sc = gearlist._Scale(crop_w[0], 0)
        w = crop.shape[1]
        texts = {sc.box(shop.TITLE)[2]: [title], sc(shop.TEXT[2]) - sc(shop.TEXT[0]): row}
        texts.update(dialog_text)
        return [ocr.Line(t, (ocr.Word(t, 0, i * 20, 10, 10),)) for i, t in enumerate(texts.get(w, []))]
    crop_w = [1493]
    monkeypatch.setattr(ocr, "read", read)
    from e7ge.reader import rec
    monkeypatch.setattr(rec, "read_line", lambda crop: price)
    return crop_w


def _shop_image(rows):
    """A 1493 × 840 shop: per row (coin centre y, sold) an orange coin and a green (or grey) button."""
    img = np.full((840, 1493, 3), 20, np.uint8)
    for cy, sold in rows:
        img[cy - 19:cy + 20, shop.COIN_X[0]:shop.COIN_X[1]] = (12, 38, 58) if sold else (35, 116, 181)
        x0, y0, x1, y1 = shop.BUTTON
        img[cy + y0:cy + y1, x0:x1] = (15, 27, 19) if sold else (35, 70, 37)
    return img


def test_rows_prices_and_sold(monkeypatch):
    _fake(monkeypatch)
    # first row's text under the header, last row's button below the screen: both left out
    img = _shop_image([(100, False), (269, True), (438, False), (607, False), (776, False)])
    r = shop.read_shop(img)
    assert r["isShop"] and r["dialog"] is None and r["gold"] == 184000
    assert [(row["y"], row["sold"]) for row in r["rows"]] == [(269, True), (438, False), (607, False)]
    row = r["rows"][1]
    assert row["category"] == "Summon" and row["name"] == "Covenant Bookmarks" and row["price"] == 184000
    assert row["buy"] == [shop.BUY_AT[0], 438 + shop.BUY_AT[1]] and row["wanted"] == "covenant"


def test_not_the_shop(monkeypatch):
    _fake(monkeypatch, title="Manage Equipment")
    r = shop.read_shop(_shop_image([(269, False)]))
    assert not r["isShop"] and r["rows"] == [] and r["dialog"] is None


def _buttons(img, cancel, other, colour):
    img[cancel[1]:cancel[3], cancel[0]:cancel[2]] = (47, 63, 90)  # brown
    img[other[1]:other[3], other[0]:other[2]] = colour


def test_buy_dialog(monkeypatch):
    sc = gearlist._Scale(1493, 840)
    _fake(monkeypatch, price=("280,000", 0.9), dialog_text={
        shop.BUY_TITLE[2] - shop.BUY_TITLE[0]: ["Buy"],
        shop.BUY_ITEM[2] - shop.BUY_ITEM[0]: ["Summon", "Mystic Medals"]})
    img = np.zeros((840, 1493, 3), np.uint8)
    _buttons(img, shop.BUY_CANCEL, shop.BUY_BUTTON, (40, 90, 40))
    d = shop.read_shop(img)["dialog"]
    assert d["kind"] == "buy" and d["name"] == "Mystic Medals" and d["price"] == 280000
    assert shop.wanted(d) == "mystic" and d["buy"] == shop._centre(sc.box(shop.BUY_BUTTON))


def test_refresh_dialog_is_told_from_the_quit_dialog(monkeypatch):
    img = np.zeros((840, 1493, 3), np.uint8)
    _buttons(img, gearlist.QUIT_CANCEL, gearlist.QUIT_CONFIRM, (110, 60, 30))  # dark blue Confirm
    wide = shop.REFRESH_TEXT[2] - shop.REFRESH_TEXT[0]
    _fake(monkeypatch, dialog_text={wide: ["Use Skystone to refresh?"]})
    assert shop.read_shop(img)["dialog"]["kind"] == "refresh"
    _fake(monkeypatch, dialog_text={wide: ["Are you sure you want to quit the game?"]})
    assert shop.read_shop(img)["dialog"]["kind"] == "unknown"
    _fake(monkeypatch, dialog_text={wide: ["Not enough Skystones to refresh. Purchase more?"]})
    assert shop.read_shop(img)["dialog"]["kind"] == "unknown"


def test_wanted_needs_name_and_exact_price():
    assert shop.wanted({"name": "Covenant Bookmarks", "price": 184000}) == "covenant"
    assert shop.wanted({"name": "Covenant Bookrnarks", "price": 184000}) == "covenant"  # one OCR slip
    assert shop.wanted({"name": "Mystic Medals", "price": 280000}) == "mystic"
    assert shop.wanted({"name": "Covenant Bookmarks", "price": 185000}) is None
    assert shop.wanted({"name": "Covenant Bookmarks", "price": None}) is None
    assert shop.wanted({"name": "Friendship Points", "price": 184000}) is None


CAPTURES = os.environ.get("E7GE_SHOP_CAPTURES")


@pytest.mark.skipif(not CAPTURES, reason="E7GE_SHOP_CAPTURES not set (captures aren't in the repo)")
@pytest.mark.parametrize("name, rows, dialog", [
    ("shop-top", [(84, False), (196, False), (308, False), (420, False)], None),
    ("shop-scrolled", [(140, False), (252, False), (364, False), (476, False)], None),
    ("covenant-row", [(84, False), (196, False), (308, False), (420, False)], None),
    ("covenant-sold", [(84, False), (196, True), (308, False), (420, False)], None),
    ("mystic-row", [(140, False), (252, False), (364, False), (476, False)], None),
    ("mystic-sold", [(140, False), (252, True), (364, False), (476, False)], None),
    ("refresh-dialog", [], "unknown"),  # OCR faked to nothing: never "refresh" without its text
    ("buy-dialog-covenant", [], "unknown"),
    ("buy-dialog-mystic", [], "unknown"),
])
def test_real_captures(monkeypatch, name, rows, dialog):
    import cv2
    img = cv2.imread(str(Path(CAPTURES) / f"{name}.png"))
    _fake(monkeypatch, row=[], price=("", 0.0))[0] = img.shape[1]
    r = shop.read_shop(img)
    assert [(row["y"], row["sold"]) for row in r["rows"]] == rows
    assert (r["dialog"] or {}).get("kind") == dialog
    assert r["refresh"] == [168, 509]


def test_read_shop_end_to_end(save_file):
    from e7ge import screen
    from e7ge.server import AppState
    state = AppState(save_file)
    r = state.read_shop(grab=lambda: (1493, 840, bytes(1493 * 840 * 4)), read=lambda img: {"isShop": False})
    assert (screen.screens_dir() / r["image"]).is_file()


def test_only_available_run_into_the_name(monkeypatch):
    _fake(monkeypatch, row=["Summon", "Covenant Bookmarks Only l.vailable"])
    row = shop.read_shop(_shop_image([(269, False)]))["rows"][0]
    assert row["name"] == "Covenant Bookmarks" and row["wanted"] == "covenant"
