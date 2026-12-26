"""The gear-list reader: matching, the details panel parser, messages and the API.

Image reading itself is checked on real captures by hand; these tests cover everything around it
and run without numpy, OpenCV or the winrt packages (the few that need them are skipped).
"""

import hashlib
import json
import urllib.error
import urllib.request

import pytest

import sample_save
from e7ge import reader
from e7ge.reader import assist, gearlist, match, rec
from e7ge.save import Item

SETS = ["SpeedSet", "HitSet", "CriticalSet", "DestructionSet", "ImmunitySet"]


def _weapons(n=12):
    """n weapons, speed n..1 (first one fastest), alternating sets, ranks and wearers."""
    out = []
    for k in range(n):
        d = sample_save.item("Weapon", [("speed", n - k), ("cri", 0.04 + 0.01 * (k % 3))], ingame_id=7000 + k,
                             worn_by_unit=1001 if k % 2 == 0 else None, set_name=SETS[k % len(SETS)])
        d["rank"] = "Epic" if k % 3 else "Heroic"
        out.append(Item.from_json(d))
    return out


def _cells(items, rows=2, first_row=0, top=300):
    """The squares the game would show for these items, 5 per row."""
    cells = []
    for r in range(rows):
        for c in range(5):
            i = r * 5 + c
            box = [862 + 118 * c, top + 158 * r, 965 + 118 * c, top + 132 + 158 * r]
            if i < len(items):
                it = items[i]
                cells.append({"row": first_row + r, "col": c, "box": box, "rank": it.rank,
                              "worn": bool(it.ingame_equipped_id), "set": it.set, "main": match.main_text(it),
                              "empty": False})
            else:
                cells.append({"row": first_row + r, "col": c, "box": box, "rank": None, "worn": None,
                              "set": None, "main": None, "empty": True})
    return cells


# --- match.py ---

def test_orders_filter_by_substat_and_put_newest_first_on_ties():
    items = _weapons(4)
    tie = Item.from_json(sample_save.item("Weapon", [("speed", 4)], ingame_id=9999))
    no_speed = Item.from_json(sample_save.item("Weapon", [("cri", 0.05)], ingame_id=9998))
    o = match.orders(items + [tie, no_speed], "Weapon")
    assert [i.ingame_id for i in o[("Speed", True)]][:2] == ["9999", "7000"]  # same speed: newest first
    assert "9998" not in [i.ingame_id for i in o[("Speed", True)]]  # hidden by the Substat 1 filter
    assert [i.ingame_id for i in o[("Speed", False)]][0] == "7003"
    assert o[(match.NEWEST, True)][0].ingame_id == "9999"


def test_find_order_works_out_sort_and_scroll_position():
    items = _weapons(15)
    ordered = match.orders(items, "Weapon")[("Speed", True)]
    cells = _cells(ordered[5:15], rows=2)  # scrolled down one row
    f = match.find_order(cells, items, "Weapon", sorted_by_stat=True)
    assert f["found"] and f["stat"] == "Speed" and f["descending"] and f["start"] == 5 and f["score"] == 1.0

    target = ordered[13]
    p = match.place(cells, f, target)
    assert p["onScreen"] and p["looksRight"] and (p["row"], p["col"]) == (3, 4)
    assert p["box"] == cells[8]["box"]

    far = match.place(cells, f, ordered[0])
    assert far == {"inList": True, "index": 0, "row": 1, "col": 1, "onScreen": False, "scrollRows": -1}


def test_find_order_reports_no_match_for_unrelated_squares():
    cells = [{"row": 0, "col": c, "box": [0, 0, 1, 1], "rank": "Heroic", "worn": False, "set": "RageSet",
              "main": "999", "empty": False} for c in range(5)]
    assert not match.find_order(cells, _weapons(10), "Weapon")["found"]


def _details_of(item, **over):
    d = {"rank": item.rank, "gear": item.gear, "name": item.name,
         "main": {"type": item.main["type"], "value": float(item.main["value"])},
         "substats": [{"type": s["type"], "value": float(s["value"])} for s in item.substats],
         "set": item.set, "wornBy": "Ruele of Light", "equipped": True}
    d.update(over)
    return d


def test_compare_details_and_identify():
    items = _weapons(6)
    target = items[2]
    same = match.compare_details(_details_of(target), target, "Ruele of Light")
    assert same == {"same": True, "differences": [], "complete": True, "wornNote": None}

    other = match.compare_details(_details_of(items[1]), target, "Ruele of Light")
    assert not other["same"] and any("Speed is" in d for d in other["differences"])

    moved = match.compare_details(_details_of(target, wornBy="Kise"), target, "Ruele of Light")
    assert moved["same"] and moved["wornNote"] == "Worn by Kise; the scan had it on Ruele of Light."

    assert match.identify(_details_of(target), items).ingame_id == target.ingame_id
    assert match.identify(_details_of(target, substats=[]), items) is None


# --- gearlist.parse_details (the OCR lines of a real details panel) ---

PANEL = [  # (text, x, center y, right) as Windows' OCR returned them for a 1493 x 840 capture
    ("Epic", 145, 30, 185), ("Weapon", 145, 55, 215), ("Ancient Drake", 145, 85, 280), ("Bonesword", 145, 105, 260),
    ("V Attack", 30, 183, 140), ("525", 290, 183, 345),
    ("Speed", 30, 240, 90), ("22", 315, 240, 345), ("Effect Resistance", 30, 270, 205), ("70/0", 305, 270, 345),
    ("Health", 30, 300, 100), ("15%", 300, 300, 345), ("Effectiveness", 30, 330, 165), ("8%", 315, 330, 345),
    ("Equipment Score", 30, 371, 200), ("80", 315, 371, 345),
    ("Speed Set (2/4)", 75, 430, 260), ("Increases Speed by 25%.", 25, 470, 290),
    ("Lv. Max", 130, 585, 230), ("Aube", 130, 620, 190),
]


def test_parse_details_reads_a_panel():
    fixed = {270: "7%"}  # what the recognizer reads where Windows' OCR saw "70/0"
    d = gearlist.parse_details(PANEL, 1.0, value_at=lambda y: fixed.get(round(y)) or
                               next(t for t, x, cy, r in PANEL if x >= 200 and cy == y))
    assert d == {"rank": "Epic", "gear": "Weapon", "name": "Ancient Drake Bonesword",
                 "main": {"type": "Attack", "value": 525.0},
                 "substats": [{"type": "Speed", "value": 22.0}, {"type": "EffectResistancePercent", "value": 7.0},
                              {"type": "HealthPercent", "value": 15.0},
                              {"type": "EffectivenessPercent", "value": 8.0}],
                 "set": "SpeedSet", "wornBy": "Aube", "equipped": True}


def test_parse_details_tolerates_a_stray_mark_and_needs_a_rank_or_slot():
    lines = [("a Heroic", 130, 30, 185)] + PANEL[1:]
    assert gearlist.parse_details(lines)["rank"] == "Heroic"
    assert gearlist.parse_details(PANEL[1:])["rank"] is None  # the rank missed: the slot line will do
    assert gearlist.parse_details(PANEL[2:]) is None  # neither: not a details panel


ONE_LINE_PANEL = [  # rank and slot on one line, an item nobody wears (frame of a real capture, positions guessed)
    ("Epic Armor", 145, 45, 285), ("Ancient Drake", 145, 72, 280), ("Leather Tunic", 145, 97, 280),
    ("V Defense", 30, 183, 140), ("310", 290, 183, 345),
    ("Effectiveness", 30, 240, 165), ("9%", 315, 240, 345), ("Speed", 30, 270, 90), ("21", 315, 270, 345),
    ("Critical Hit Chance", 30, 300, 215), ("11%", 300, 300, 345), ("Health", 30, 330, 100), ("234", 300, 330, 345),
    ("Equipment Score", 30, 371, 200), ("99", 315, 371, 345),
    ("Hit Set (2/2)", 75, 430, 210), ("Effectiveness increases by 20%.", 25, 470, 290),
    ("This item is not equipped.", 70, 622, 300),
]


def test_parse_details_reads_rank_and_slot_on_one_line():
    d = gearlist.parse_details(ONE_LINE_PANEL)
    assert d["rank"] == "Epic" and d["gear"] == "Armor" and d["name"] == "Ancient Drake Leather Tunic"
    assert d["main"] == {"type": "Defense", "value": 310.0} and d["set"] == "HitSet"
    assert d["equipped"] is False and d["wornBy"] is None and len(d["substats"]) == 4


def test_parse_details_reads_a_modified_substat():
    # Young Senya's helmet: "Health ⟳ 14%", the ⟳ marking a modified substat read as a stray letter
    lines = [("Epic Helmet", 145, 45, 285), ("Origin Spider", 145, 72, 280), ("Queen's Helm", 145, 97, 280),
             ("Health", 30, 160, 110), ("2,835", 290, 160, 345),
             ("Health O", 30, 217, 130), ("14%", 300, 217, 345), ("Speed", 30, 247, 90), ("16", 315, 247, 345),
             ("Defense", 30, 277, 100), ("9%", 315, 277, 345), ("Effect Resistance", 30, 307, 205),
             ("18%", 300, 307, 345), ("Equipment Score", 30, 348, 200), ("99", 315, 348, 345),
             ("Immunity Set (1/2)", 75, 405, 260), ("This item is not equipped.", 70, 622, 300)]
    d = gearlist.parse_details(lines)
    assert d["main"] == {"type": "Health", "value": 2835.0} and d["set"] == "ImmunitySet"
    assert d["substats"] == [{"type": "HealthPercent", "value": 14.0}, {"type": "Speed", "value": 16.0},
                             {"type": "DefensePercent", "value": 9.0}, {"type": "EffectResistancePercent", "value": 18.0}]
    assert gearlist._stat_label("effect resistance") == "EffectResistance"
    assert gearlist._stat_label("healthg") == "Health" and gearlist._stat_label("health something long") is None


# --- assist.py: the messages ---

def _screen(cells, **kw):
    s = gearlist.GearListScreen(1493, 840, True, slot="Weapon", sorted_by_stat=True, hero="Ruele of Light ★")
    s.cells = [gearlist.Cell(c["row"], c["col"], tuple(c["box"]), c["rank"], c["worn"], c["set"], c["main"],
                             c["empty"]) for c in cells]
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_explain_points_at_the_planned_item_and_checks_the_selection():
    items = _weapons(15)
    ordered = match.orders(items, "Weapon")[("Speed", True)]
    target = ordered[13]
    shown = _screen(_cells(ordered[5:15]))
    r = assist.explain(shown, items, target, "Ruele of Light", "Speed", "Ruele of Light")
    assert r["order"]["stat"] == "Speed" and r["order"]["firstRow"] == 2
    assert r["target"]["onScreen"] and not r["ok"]
    assert any("on screen (row 3, column 4" in m for m in r["messages"])
    assert r["messages"][-1] == "No item is selected yet."

    shown.details = _details_of(target)
    r = assist.explain(shown, items, target, "Ruele of Light", "Speed", "Ruele of Light")
    assert r["ok"] and r["selected"]["isPlanned"] and "✓ The selected item is the planned one." in r["messages"]

    shown.details = _details_of(ordered[12])
    r = assist.explain(shown, items, target, "Ruele of Light", "Speed", "Ruele of Light")
    assert not r["ok"] and any(m.startswith("✗") for m in r["messages"])


def test_explain_warns_about_wrong_screen_tab_hero_and_size():
    items = _weapons(10)
    ordered = match.orders(items, "Weapon")[("Speed", True)]
    assert "isn't the Manage Equipment screen" in assist.explain(
        gearlist.GearListScreen(1493, 840, False), items, ordered[0])["messages"][0]

    helmet = Item.from_json(sample_save.item("Helmet", [("speed", 5)]))
    assert "Open the Helmet tab" in assist.explain(_screen(_cells(ordered)), items, helmet)["messages"][0]

    r = assist.explain(_screen(_cells(ordered), hero="Aki ✦✦"), items, ordered[0], hero_name="Ruele of Light")
    assert r["wrongHero"] and "equipment of Aki, not Ruele of Light" in r["messages"][0]

    small = assist.explain(_screen(_cells(ordered), width=960, height=540), items, ordered[0])
    assert "The game window is small (960 × 540)" in small["messages"][0]

    r = assist.explain(_screen(_cells(ordered)), items, ordered[9], suggested="Speed")
    assert any("scroll down" in m for m in r["messages"]) is False  # row 2 is on screen
    hidden = Item.from_json(sample_save.item("Weapon", [("cri", 0.05)], ingame_id=8888))
    r = assist.explain(_screen(_cells(ordered)), items + [hidden], hidden, suggested="CriticalHitChancePercent")
    assert any("Substat 1 filter hides it" in m for m in r["messages"])


def test_same_hero_allows_stray_characters():
    assert assist.same_hero("Aki f\"", "Aki")
    assert assist.same_hero("Bunny Girl Great Detectiv Moro", "Bunny Girl Great Detective Moro")
    assert not assist.same_hero("Aki", "Ruele of Light")
    assert assist.same_hero("", "Aki")  # nothing read: no warning
    assert assist.same_hero("NII", "Nil")  # l read as I (live 2026-12-18)
    assert not assist.same_hero("Aki", "Nil")


# --- reader/__init__.py and rec.py ---

def test_missing_packages_are_named_with_the_install_command(monkeypatch):
    monkeypatch.setattr(reader, "REQUIREMENTS", {"surely-not-installed-pkg": "surely_not_installed_pkg", "json": "json"})
    assert reader.missing() == ["surely-not-installed-pkg"]
    with pytest.raises(reader.ReaderUnavailable, match="py -3.15 -m pip install surely-not-installed-pkg json"):
        reader.require()


def _pb(num, payload: bytes) -> bytes:
    return bytes([num << 3 | 2, len(payload)]) + payload


def test_onnx_metadata_reads_the_character_list():
    entry = _pb(1, b"character") + _pb(2, "0\n1\n%".encode())
    model = bytes([1 << 3 | 0, 8]) + _pb(14, entry) + _pb(7, b"graph")
    assert rec.onnx_metadata(model) == {"character": "0\n1\n%"}


def test_decode_merges_repeats_and_drops_blanks():
    np = pytest.importorskip("numpy")
    chars = ["<blank>", "5", "2", "%"]
    steps = [1, 1, 0, 2, 0, 1, 3, 3]
    scores = np.zeros((len(steps), 4))
    scores[np.arange(len(steps)), steps] = 0.9
    assert rec.decode(scores, chars) == ("525%", pytest.approx(0.9))


def test_model_is_checked_before_use(monkeypatch):
    monkeypatch.setattr(rec, "MODEL_SHA256", hashlib.sha256(b"model").hexdigest())
    with pytest.raises(reader.ReaderUnavailable, match="isn't the expected file"):
        rec.ensure_model(download=lambda: b"tampered")
    assert not rec.model_path().exists()

    def offline():
        raise urllib.error.URLError("offline")
    with pytest.raises(reader.ReaderUnavailable, match="Couldn't download"):
        rec.ensure_model(download=offline)

    path = rec.ensure_model(download=lambda: b"model")
    assert path.read_bytes() == b"model"
    assert rec.ensure_model(download=offline) == path  # cached: no second download


# --- the API ---

def _post(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def server(save_file):
    import threading
    from e7ge.server import make_server
    srv = make_server(save_file, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_api_explains_missing_packages(server, monkeypatch):
    monkeypatch.setattr(reader, "missing", lambda: ["numpy"])
    status, body = _post(server, "/api/reader/gear-list", {"heroKey": "h:hero-ruele"})
    assert status == 409 and "py -3.15 -m pip install" in body["error"]


def test_read_gear_list_end_to_end(save_file):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from e7ge import screen
    from e7ge.server import AppState
    state = AppState(save_file)
    hero = next(h for h in state.overview()["heroes"] if h["name"] == "Ruele of Light")
    helmet = next(s for s in hero["slots"] if s["slot"] == "Helmet")
    items = list(state.plan().items)
    ordered = match.orders(items, "Helmet")[("Speed", True)]
    shown = _screen(_cells(ordered, rows=1), slot="Helmet")
    pixels = bytes(1493 * 840 * 4)
    r = state.read_gear_list(hero["key"], grab=lambda: (1493, 840, pixels), read=lambda img: shown)
    assert r["planned"]["ingameId"] == helmet["item"]["ingameId"] == "500"
    assert r["target"]["onScreen"]
    assert (screen.screens_dir() / r["image"]).is_file() and r["image"].startswith("read-")
    with pytest.raises(ValueError, match="Pick a hero"):
        state.read_gear_list("nobody", grab=lambda: (1493, 840, pixels), read=lambda img: shown)


# --- the Substat 1 list, dialogs, the hero's gear and stats ---

def _blank_game(np):
    img = np.zeros((840, 1493, 3), np.uint8)
    img[:] = (120, 70, 30)  # the list's blue background
    img[760:805, 1180:1260] = (49, 76, 45)  # the green Change button
    for (x0, y0, x1, y1), _ in gearlist.BRIGHT_SPOTS:
        img[y0 + 10:y0 + 20, x0 + 10:x0 + 40] = 250  # white text and icons
    return img


def test_sort_list_is_read_with_its_direction():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    sc = gearlist._Scale(1493, 840)
    img = _blank_game(np)
    assert gearlist.read_sort_popup(img, sc) is None  # closed
    img[285:625, 735:1447] = 5  # the open list is black
    x0, y0, x1, y1 = gearlist.sort_option_box("Speed")
    img[y0:y1, x0:x1] = 240  # the picked option is white
    img[y0 + 6:y1 - 6, x1 - 82:x1 - 6] = 0  # its ▲▼ toggle ...
    img[y0 + 9:y1 - 9, x1 - 40:x1 - 10] = 255  # ... with the white circle on ▼
    assert gearlist.read_sort_popup(img, sc) == {"stat": "Speed", "picked": True, "descending": True}
    img[y0 + 6:y1 - 6, x1 - 82:x1 - 6] = 0
    img[y0 + 9:y1 - 9, x1 - 75:x1 - 45] = 255  # circle on ▲
    assert gearlist.read_sort_popup(img, sc)["descending"] is False
    assert gearlist.sort_option_box(None) == (743, 290, 1083, 338)
    assert gearlist.sort_option_box("EffectResistancePercent") == (1100, 570, 1440, 618)


def test_a_dialog_on_top_is_noticed_and_change_state_read():
    np = pytest.importorskip("numpy")
    sc = gearlist._Scale(1493, 840)
    img = _blank_game(np)
    assert not gearlist.is_covered(img, sc)
    assert gearlist.is_covered((img * 0.4).astype(np.uint8), sc)
    assert gearlist.change_enabled(img, sc)
    img[760:805, 1180:1260] = (40, 45, 42)  # grey: no item selected
    assert not gearlist.change_enabled(img, sc) and not gearlist.is_covered(img, sc)


def test_compare_stats_and_squares():
    rows = match.compare_stats({"atk": 5930, "spd": 278, "cr": 40.0, "dac": 3}, {"atk": 5727, "spd": 278, "cr": 40.3})
    assert [(r["key"], r["same"]) for r in rows] == [("atk", False), ("spd", True), ("cr", True)]
    planned = {"rank": "Epic", "setKey": "speed"}
    assert match.square_matches({"rank": "Epic", "set": "SpeedSet"}, planned) is True
    assert match.square_matches({"rank": "Epic", "set": None}, planned) is True  # set unreadable: no objection
    assert match.square_matches({"rank": "Heroic", "set": "SpeedSet"}, planned) is False
    assert match.square_matches({"rank": None, "set": None}, planned) is None
    assert match.square_matches({"rank": "Epic"}, None) is None


def test_explain_sort_list_dialog_and_final_check():
    items = _weapons(10)
    ordered = match.orders(items, "Weapon")[("Speed", True)]
    target = ordered[3]

    shown = _screen([], sort_popup={"stat": "Attack", "picked": True, "descending": True})
    r = assist.explain(shown, items, target, suggested="Speed")
    assert r["messages"] == ["The Substat 1 list is open. Pick Speed (marked in green), highest first."]
    assert r["popupBox"] == list(gearlist.sort_option_box("Speed"))
    shown.sort_popup = {"stat": "Speed", "picked": True, "descending": False}
    assert "lowest first" in assist.explain(shown, items, target, suggested="Speed")["messages"][0]
    shown.sort_popup = {"stat": "Speed", "picked": True, "descending": True}
    r = assist.explain(shown, items, target, suggested="Speed")
    assert "Close it" in r["messages"][0] and r["popupBox"] is None

    r = assist.explain(_screen([], covered=True), items, target)
    assert r["covered"] and len(r["messages"]) == 1

    plan = [{"slot": "Weapon", "item": {"rank": "Epic", "setKey": "speed"}}, {"slot": "Helmet", "item": None}]
    worn = {"Weapon": {"rank": "Epic", "set": "SpeedSet"}, "Helmet": {"rank": "Heroic", "set": "HitSet"}}
    panel = {"worn": worn, "stats": {"spd": 278, "atk": 5930}}
    r = assist.explain(_screen(_cells(ordered), hero_panel=panel), items, target, hero_slots=plan,
                       hero_stats={"spd": 278, "atk": 5930}, already_worn=True)
    assert r["allDone"] and r["messages"][-1].startswith("✓ Every planned item looks equipped")
    assert r["target"] is None and "No item is selected yet." not in r["messages"]
    worn["Weapon"]["set"] = "HitSet"
    r = assist.explain(_screen(_cells(ordered), hero_panel=panel), items, target, hero_slots=plan, hero_stats={})
    assert "Not equipped yet (the hero's square has a different rank or set): Weapon." in r["messages"]


def test_parse_details_reads_a_main_stat_whose_icon_reads_as_o():
    """Seen on Ran's necklace (2026-12-05): the icon, label and value come as one OCR line."""
    lines = [("Epic", 145, 33.5, 186), ("Necklace", 145, 55, 235), ("Corselium", 145, 83.5, 247),
             ("O Critical Hit Damage 70%", 32, 183.6, 336), ("Critical Hit Chance", 30, 240.2, 211),
             ("Speed", 30, 272.5, 91), ("Defense", 31, 300.5, 112), ("Attack", 30, 331, 94),
             ("Equipment Score", 33, 373, 201), ("6%", 299, 238, 336), ("13", 309, 269, 336),
             ("14%", 285, 299, 336), ("13%", 285, 329, 336), ("88", 311, 371.5, 337),
             ("Speed Set (4/4)", 72, 430.5, 239), ("This item is not equipped.", 71, 622.1, 296)]
    d = gearlist.parse_details(lines)
    assert d["main"] == {"type": "CriticalHitDamagePercent", "value": 70.0}
    assert [x["type"] for x in d["substats"]] == ["CriticalHitChancePercent", "Speed", "DefensePercent",
                                                    "AttackPercent"]
    assert d["gear"] == "Necklace" and d["set"] == "SpeedSet" and d["equipped"] is False


def test_rank_votes_the_corner_twice():
    """Elvira's Heroic helmet (2026-12-05): red art covered two of the three spots; the magenta
    bottom-left corner, rarely covered by art, now decides."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    red = np.full((10, 6, 3), (30, 30, 200), np.uint8)
    magenta = np.full((10, 6, 3), (200, 30, 200), np.uint8)
    assert gearlist._rank([red, magenta, red]) == "Epic"
    assert gearlist._rank([red, magenta, red, magenta], (1, 1, 1, 2)) == "Heroic"
    assert gearlist._rank([red, magenta, red, magenta]) is None  # a tie


def test_parse_details_when_the_rank_word_is_missed():
    """Yufine's weapon (live 2026-12-05): OCR missed the red "Epic" over the red art; the run clicked
    the right item four times without seeing its details."""
    lines = [("Weapon", 144, 58, 224), ("Twilight Essence", 144, 85, 318), ("V Attack", 33, 183, 140),
             ("Health", 31, 240, 93), ("Effectiveness", 31, 270.5, 166), ("Effect Resistance", 31, 301, 205),
             ("Speedo", 30, 333.5, 113), ("Equipment Score", 33, 373, 201), ("525", 290, 182.5, 336),
             ("32%", 284, 238, 336), ("18%", 285, 269, 336), ("18%", 285, 299, 336), ("4", 321, 329.5, 337),
             ("102", 298, 371.5, 337), ("Counter Set (1/4)", 73, 429.8, 258),
             ("This item is not equipped.", 71, 622.1, 296)]
    d = gearlist.parse_details(lines)
    assert d["rank"] is None and d["gear"] == "Weapon" and d["set"] == "CounterSet"
    assert d["main"] == {"type": "Attack", "value": 525.0}
    assert [s["type"] for s in d["substats"]] == ["HealthPercent", "EffectivenessPercent",
                                                  "EffectResistancePercent", "Speed"]
    assert gearlist.parse_details([ln for ln in lines if ln[0] != "Weapon"]) is None


def test_a_slot_word_elsewhere_is_not_a_details_panel():
    lines = [("Weapon", 30, 400, 100), ("Equipment Score", 33, 373, 201)]  # not beside the item's picture
    assert gearlist.parse_details(lines) is None


def test_parse_details_with_nothing_but_the_score_when_a_square_is_selected():
    """Aubade Ludwig's Epic weapon (live 2026-12-06): red "Epic" and "Weapon" over red art, both missed.
    With a grid square showing the selection frame, "Equipment Score" marks the panel; stats still read."""
    lines = [ln for ln in PANEL if ln[0] not in ("Epic", "Weapon")]
    assert gearlist.parse_details(lines) is None  # without the frame: not enough to call it a panel
    d = gearlist.parse_details(lines, selected=True)
    assert d["rank"] is None and d["gear"] is None and d["name"] is None
    assert d["main"] == {"type": "Attack", "value": 525.0} and len(d["substats"]) == 4
    assert gearlist.parse_details([("Attack", 30, 183, 140), ("525", 290, 183, 345)], selected=True) is None
    # "+15" and the rank run together on one OCR line
    assert gearlist.parse_details([("+15Epic", 110, 30, 185)] + PANEL[1:])["rank"] == "Epic"


def test_selected_square_is_seen_by_its_frame():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    img = np.full((840, 1493, 3), (60, 30, 20), np.uint8)
    sc = gearlist._Scale(1493, 840)
    cell = gearlist.Cell(0, 2, (1098, 499, 1201, 631))
    assert not gearlist._selected(img, sc, cell)
    img[495:635, 1092:1094] = (168, 218, 217)  # pale yellow frame, left and right
    assert not gearlist._selected(img, sc, cell)  # one side isn't enough
    img[495:635, 1204:1206] = (168, 218, 217)
    assert gearlist._selected(img, sc, cell)
    assert gearlist.Cell(0, 2, (1098, 499, 1201, 631), selected=True).as_dict()["selected"] is True


def test_row_bottoms_ignore_the_list_border_under_the_last_row():
    """Live 2026-12-07 (Eternal Wanderer Ludwig): with the last row just above the list's bottom border,
    that border was taken for the row's frame (13 px too low), so the row's numbers were read from the
    wrong place and the list "didn't match the scan". All rows move together, so they share one shift."""
    np = pytest.importorskip("numpy")
    img = np.full((840, 1493, 3), (130, 70, 30), np.uint8)  # the list's blue background (BGR)
    bottoms = [402, 561, 720]  # the first row is cut by the list's top
    for yb in bottoms:
        for x0, x1 in gearlist._columns(gearlist._Scale(1493, 840)):
            img[max(0, yb - gearlist.CELL_H - 14):yb, x0:x1] = (40, 30, 120)  # a dark red square, badges above
            img[yb - 4:yb, x0:x1] = (60, 35, 25)  # its frame, between the square and the background
    img[728:734, 850:1450] = (220, 200, 190)  # the bright border under the list
    found = gearlist.row_bottoms(img)
    assert len(found) == 3
    assert all(abs(f - b) <= 2 for f, b in zip(found, bottoms)), found
