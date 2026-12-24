"""Going from hero to hero (reader/navigate.py): reading the hero screen, the next step, and a run
over several heroes against a simulated game."""

from types import SimpleNamespace

import pytest

from e7ge.reader import assist, equip, gearlist, navigate
from e7ge.reader.equip import Step
from e7ge.reader.navigate import Goal, NavScreen, name_is, name_starts, nav_step


@pytest.fixture(autouse=True)
def no_hands_off_pause(monkeypatch):
    monkeypatch.setattr(equip, "HANDS_OFF", 0.0)


def test_name_is_exact_but_allows_stray_icons_and_cut_names():
    assert name_is("Ran", "Ran") and name_is("< Ran", "Ran") and name_is("@ Ran", "Ran")
    assert not name_is("Taranor Guard", "Ran") and not name_is("Kiran", "Ran") and not name_is("Ran Ran2", "Ran")
    assert not name_is("", "Ran") and not name_is("Taranor Royal Guard", "Taranor Guard")
    assert name_is("Sea Phantom Polit", "Sea Phantom Politis")  # the card's portrait covers the end
    assert not name_is("Sea Phantom", "Sea Phantom Politis")
    assert name_is("Aki frrtr", "Aki", more_after=True) and not name_is("Akira x", "Aki", more_after=True)


def _hero(title="Aki", page=1, filtered=False, cards=(), popup=False, text=None):
    return NavScreen(1493, 840, "hero", f"< {title}", page=page, filtered=filtered, popup=popup, text=text,
                     cards=[(c, 1300, 310 + 70 * k) for k, c in enumerate(cards)])


def _gear(hero, panel=None, covered=False):
    g = gearlist.GearListScreen(1493, 840, True, hero=f"{hero} ★★★★★★", covered=covered, hero_panel=panel)
    return NavScreen(1493, 840, "gear_list", "Manage Equipment", gear=g)


def test_search_box_reading_allows_ocr_slips_once_the_app_typed_the_name():
    assert navigate.search_holds("Ran", "Ran") and not navigate.search_holds("", "Ran")
    assert not navigate.search_holds("crieren", "Frieren")  # maybe left over: only the exact name
    assert navigate.search_holds("crieren", "Frieren", typed=True)  # seen live 2026-12-06
    assert navigate.search_holds("i Notos", "Notos", typed=True) and navigate.search_holds("Notos|", "Notos", True)
    assert not navigate.search_holds("BelianBelian", "Belian", typed=True)
    assert not navigate.search_holds("BelianConqueror Lilias", "Conqueror Lilias", typed=True)
    assert not navigate.search_holds("Zio", "Ran", typed=True)


def test_a_typed_name_is_never_typed_again_on_top():
    goal = Goal("Frieren", typed=True)
    assert nav_step(_hero(popup=True, text="crieren"), goal).what == "search:go"
    assert nav_step(_hero(popup=True, text="crieren"), Goal("Frieren")).what == "search:clear"
    # the box reads empty right after typing (Belian, 2026-12-06): look again, then press Search anyway
    step = nav_step(_hero(popup=True, text=""), goal)
    assert (step.kind, step.what) == ("wait", "search:reread")
    goal.rereads = navigate.REREADS
    assert nav_step(_hero(popup=True, text=""), goal).what == "search:go"


def test_from_manage_equipment_back_to_the_hero_screen_or_arrived():
    assert nav_step(_gear("Aki"), Goal("Ran")).what == "back"
    assert nav_step(_gear("Ran"), Goal("Ran")).kind == "arrived"
    assert nav_step(_gear("Ran"), Goal("Ran", pick=1)).what == "back"  # another card of that name was wanted
    assert nav_step(_gear("Ran"), Goal("Ran", pick=1, card_clicked=True)).kind == "arrived"
    assert nav_step(_gear("Ran", covered=True), Goal("Ran")).kind == "stop"
    step = nav_step(NavScreen(1493, 840, "unknown", "Connection lost"), Goal("Ran"))
    assert step.kind == "stop" and step.what == "unknown"


def test_searches_for_the_hero():
    assert nav_step(_hero(cards=["Aki", "Benimaru"]), Goal("Ran")).what == "search:open"
    assert nav_step(_hero(filtered=True, cards=["Zio", "Zio"]), Goal("Ran")).what == "search:cancel"
    step = nav_step(_hero(popup=True, text=""), Goal("Ran"))
    assert step.kind == "type" and (step.x, step.y) == navigate.INPUT_AT
    assert nav_step(_hero(popup=True, text="Zio"), Goal("Ran")).what == "search:clear"
    assert nav_step(_hero(popup=True, text="Ran"), Goal("Ran")).what == "search:go"
    # the search found it (and longer names containing it): click the right card
    step = nav_step(_hero(filtered=True, cards=["Ran", "Taranor Guard", "Angelic Montmorancy"]), Goal("Ran", searched=True))
    assert (step.kind, step.what, step.y) == ("click", "card:0", 310)
    step = nav_step(_hero(filtered=True, cards=["Zio", "Zio"]), Goal("Zio", pick=1, searched=True))
    assert (step.what, step.y) == ("card:1", 380)
    # searched, not in sight: look further down; too few of that name: stop
    assert nav_step(_hero(filtered=True, cards=["Taranor Guard"]), Goal("Ran", searched=True)).kind == "scroll"
    assert nav_step(_hero(filtered=True, cards=["Zio"]), Goal("Zio", pick=1, searched=True)).kind == "stop"


def test_duplicates_always_click_a_card():
    shown = _hero("Zio", filtered=True, cards=["Zio", "Zio"])
    assert nav_step(shown, Goal("Zio", searched=True, twins=2)).what == "card:0"
    assert nav_step(shown, Goal("Zio", searched=True, twins=2, card_clicked=True)).what == "manage"


def test_duplicates_in_a_filtered_list_count_by_card_not_by_name():
    """Boss Arunka live 2026-12-06: the second card lies half under the first and its name reads as
    garbage. In a list filtered by a name no other hero has, every card is one of them."""
    shown = NavScreen(1493, 840, "hero", "< Boss Arunka", page=1, filtered=True,
                      cards=[("Boss Arunka", 1272, 305), ("ouso hijunr,a", 1290, 380), ("Maxo", 1230, 417)])
    goal = Goal("Boss Arunka", pick=1, searched=True, twins=2, alone=True)
    step = nav_step(shown, goal)
    assert (step.what, step.x, step.y) == ("card:1", 1290, 380 + navigate.CARD_DY)
    assert nav_step(shown, Goal("Boss Arunka", pick=1, searched=True, twins=2)).kind == "stop"  # others hold it
    shown.cards = [("Boss Arunka", 1272, 305), ("Maxo", 1230, 349)]  # the second name not read at all
    step = nav_step(shown, goal)
    assert (step.what, step.y) == ("card:1", 305 + navigate.CARD_PITCH + navigate.CARD_DY)
    assert len(navigate.card_rows(shown, 5)) == 5 and navigate.card_rows(shown, 1) == shown.cards[:1]


def test_duplicates_found_by_their_level_lines_when_no_name_is_read():
    """Zio live 2026-12-07: of the two Zio cards OCR read only the level lines ("Maxus", "Max@sit"), and
    the run said the search found no card. The rerun read the second card's name as "Liu" and took it
    for the first card. A level line shows its card; a searched list starts at the top."""
    goal = Goal("Zio", pick=0, searched=True, twins=2, alone=True, names=("Zio",), holders=2)
    shown = NavScreen(1493, 840, "hero", "< Eternal Wanderer Ludwig", page=1, filtered=True,
                      cards=[("Maxus\"\"'", 1215, 349), ("Max@sit'\"", 1240, 417)])
    rows = navigate.card_rows(shown, 2)
    assert [r[2] for r in rows] == [349 - navigate.LEVEL_DY, 417 - navigate.LEVEL_DY]
    step = nav_step(shown, goal)
    assert (step.what, step.y) == ("card:0", 349 - navigate.LEVEL_DY + navigate.CARD_DY)
    goal.pick = 1
    assert (nav_step(shown, goal).what, nav_step(shown, goal).y) == ("card:1", 377 + navigate.CARD_DY)
    # only the half-hidden second name read: the first card is above it
    shown.cards = [("Liu", 1247, 381)]
    rows = navigate.card_rows(shown, 2)
    assert [r[2] for r in rows] == [381 - navigate.CARD_PITCH, 381]
    goal.pick = 0
    assert nav_step(shown, goal).y == 381 - navigate.CARD_PITCH + navigate.CARD_DY
    # a name read where the first card is: nothing added above it, the level line is the same card
    shown.cards = [("Zio", 1220, 306), (". Maxe", 1215, 349)]
    assert [r[2] for r in navigate.card_rows(shown, 2)] == [306, 306 + navigate.CARD_PITCH]


def test_a_searched_list_with_nothing_read_is_looked_at_again():
    shown = NavScreen(1493, 840, "hero", "< Eternal Wanderer Ludwig", page=1, filtered=True, cards=[])
    goal = Goal("Zio", searched=True, twins=2, alone=True, names=("Zio",), holders=2)
    assert (nav_step(shown, goal).kind, nav_step(shown, goal).what) == ("wait", "read-cards")
    goal = Goal("Vildred", searched=True, names=("Arbiter Vildred", "Vildred"), holders=3)
    assert nav_step(shown, goal).what == "read-cards"


def test_after_the_card_the_gearing_page_then_manage_equipment():
    goal = Goal("Ran", searched=True, card_clicked=True)
    step = nav_step(_hero("Ran", page=2), goal)
    assert step.what == "page:gear" and step.y == navigate.PAGE_ICON_Y[1]
    assert nav_step(_hero("Ran", page=1), goal).what == "manage"
    assert nav_step(_hero("Taranor Guard", page=1, filtered=True, cards=["Ran"]), Goal("Ran", searched=True)).what == "card:0"


def _image(page=1, popup=False, filtered=False):
    np = pytest.importorskip("numpy")
    img = np.full((840, 1493, 3), (60, 45, 40), np.uint8)
    if page is not None:
        y = navigate.PAGE_ICON_Y[page]
        img[y - 35:y + 35, 15:99] = (220, 150, 70)  # the lit icon's blue
    if popup:
        x0, y0, x1, y1 = navigate.INPUT
        img[y0:y1, x0:x1] = 240
        x0, y0, x1, y1 = navigate.GO
        img[y0:y1, x0:x1] = (60, 150, 50)
    if filtered:
        x0, y0, x1, y1 = navigate.SEARCH_BUTTON
        img[y0:y1, x0:x1] = 230
    return img


def test_reads_the_hero_screen_by_its_colours(monkeypatch):
    from e7ge.reader import ocr
    texts = {}
    monkeypatch.setattr(ocr, "read", lambda img, scale=1.0: [ocr.Line(t, (ocr.Word(t, 10, 10, 50, 20),))
                                                             for t in texts.get(img.shape[:2], [])])
    sc = gearlist._Scale(1493, 840)
    assert navigate.lit_page(_image(1), sc) == 1 and navigate.lit_page(_image(2), sc) == 2
    assert navigate.lit_page(_image(None), sc) is None
    shown = navigate.read_nav(_image(1))
    assert (shown.kind, shown.page, shown.popup, shown.filtered) == ("hero", 1, False, False)
    shown = navigate.read_nav(_image(1, filtered=True))
    assert shown.filtered and not shown.popup
    shown = navigate.read_nav(_image(1, popup=True))
    assert shown.popup and shown.text == ""
    x0, y0, x1, y1 = navigate.INPUT
    texts[(y1 - y0, x1 - x0)] = ["Ran"]
    assert navigate.read_nav(_image(1, popup=True)).text == "Ran"
    assert navigate.read_nav(_image(None)).kind == "unknown"


# --- duplicates ---

def _item(gear, rank, set_, unit):
    return SimpleNamespace(gear=gear, rank=rank, set=set_, ingame_equipped_id=unit, ingame_id=f"{unit}-{gear}")


def _panel(sig):
    return {"worn": {slot: ({"rank": v[0], "set": v[1].title() + "Set"} if v else {"rank": None, "set": None})
                     for slot, v in sig.items()}}


def test_tells_duplicates_apart_by_their_gear():
    items = [_item("Weapon", "Epic", "SpeedSet", "z1"), _item("Helmet", "Epic", "SpeedSet", "z1"),
             _item("Weapon", "Heroic", "CriticalSet", "z2")]
    twins = {u: navigate.unit_signature(items, u) for u in ("z1", "z2")}
    assert twins["z1"]["Weapon"] == ("Epic", "speed") and twins["z2"]["Helmet"] is None
    assert navigate.which_twin(_panel(twins["z1"]), twins) == "z1"
    assert navigate.which_twin(_panel(twins["z2"]), twins) == "z2"
    unread = {"worn": {s: {"rank": None, "set": None} for s in gearlist.SLOTS}}
    unread["worn"]["Weapon"] = {"rank": None, "set": None}
    same = {"a": twins["z1"], "b": dict(twins["z1"])}
    assert navigate.which_twin(_panel(twins["z1"]), same) is None


# --- a run over several heroes ---

class NavGame:
    """The hero screen, its search and Manage Equipment, for a few heroes."""

    def __init__(self, heroes, at=0):
        self.heroes = heroes  # [(name, unitId, signature)]
        self.where, self.current, self.page = "gear", at, 1
        self.filter, self.popup, self.text, self.focused = None, False, "", False
        self.equipped = []
        self.lost = False
        self.card_text, self.title_text = {}, {}  # how OCR reads a name on a card / in the title, if not right

    def cards(self):
        return [k for k, h in enumerate(self.heroes) if self.filter is None or self.filter.lower() in h[0].lower()]

    def read(self, img=None):
        if self.lost:
            return NavScreen(1493, 840, "unknown", "")
        name = self.heroes[self.current][0]
        if self.where == "gear":
            return _gear(name, _panel(self.heroes[self.current][2]))
        return NavScreen(1493, 840, "hero", f"< {self.title_text.get(name, name)}", page=self.page,
                         filtered=self.filter is not None, popup=self.popup, text=self.text if self.popup else None,
                         cards=[] if self.popup else [(self.card_text.get(self.heroes[k][0], self.heroes[k][0]),
                                                       1300, 310 + 70 * n)
                                                      for n, k in enumerate(self.cards()[:6])])

    def click(self, x, y, kind="click"):
        if self.lost:
            return
        if self.where == "gear":
            assert (x, y) == navigate.BACK_AT
            self.where = "hero"
            return
        if self.popup:
            if (x, y) == navigate.INPUT_AT:
                self.focused = True
            elif (x, y) == navigate.CLEAR_AT:
                self.text = ""
            elif (x, y) == navigate.GO_AT:
                self.filter, self.popup, self.focused = self.text, False, False
                self.current = self.cards()[0]  # the game shows the first card found
            else:
                raise AssertionError(f"click on nothing at {x}, {y}")
            return
        if (x, y) == navigate.SEARCH_AT:
            if self.filter is not None:
                self.filter = None
            else:
                self.popup = True
            return
        if (x, y) == navigate.MANAGE_AT:
            assert self.page == 1
            self.where = "gear"
            return
        if x < 99:
            self.page = navigate.PAGE_ICON_Y.index(y)
            return
        for n, k in enumerate(self.cards()[:6]):
            if x == 1300 and y in (310 + 70 * n, 310 + 70 * n + navigate.CARD_DY):  # duplicates: lower
                self.current = k
                return
        raise AssertionError(f"click on nothing at {x}, {y}")


class NavInput:
    def __init__(self, game):
        self.game, self.log = game, []

    def begin(self):
        pass

    def reset(self):
        self.log.append(("reset",))

    def check(self):
        pass

    def click(self, x, y, kind="click"):
        self.log.append(("click", x, y))
        self.__dict__.setdefault("kinds", []).append(kind)  # what the chibi was told the click is for
        self.game.click(x, y)

    def scroll(self, x, y, notches):
        self.log.append(("scroll", notches))

    def type_text(self, text, at=None):
        assert self.game.popup and self.game.focused
        self.log.append(("type", text))
        self.__dict__.setdefault("kinds", []).append(("type", at))
        self.game.text += text  # the game adds to what the box holds


class FakeEquipper:
    def __init__(self, game, key, ok=True):
        self.game, self.key, self.ok, self.running = game, key, ok, False

    def run(self):
        g = self.game
        assert g.where == "gear"
        g.equipped.append((self.key, g.heroes[g.current][1]))

    def status(self):
        if self.ok:
            return {"state": "finished", "slots": {"Weapon": "done"}, "message": "Finished: 6 of 6"}
        return {"state": "stopped", "slots": {}, "message": "✗ The item clicked isn't the planned one.",
                "stoppedBy": "check"}

    def stop(self):
        pass

    def frame(self):
        return None


def _fleet(game, keys, failing=()):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    by_key = {f"u:{u}": (name, u) for name, u, _ in game.heroes}
    names = {u: name for name, u, _ in game.heroes}
    items = [_item(slot, v[0], v[1].title() + "Set", u) for name, u, sig in game.heroes
             for slot, v in sig.items() if v]

    def context(key):
        name, unit = by_key[key]
        slots = [{"slot": "Weapon", "item": {"ingameId": "x"}, "status": "in_inventory"}]
        return assist.HeroContext({"key": key, "name": name, "displayName": name, "unitId": unit, "slots": slots},
                                  items, names, True)

    pixels = np.full((840, 1493, 4), 80, np.uint8).tobytes()
    inp = NavInput(game)
    now = [0.0]

    def sleep(t):
        now[0] += t

    fleet = navigate.Fleet(keys, context, lambda key, d: FakeEquipper(game, key, key not in failing), inp,
                           grab=lambda: (1493, 840, pixels), read=game.read, clock=lambda: now[0], sleep=sleep)
    return fleet, inp


SIG = {s: None for s in gearlist.SLOTS}


def _sig(**kw):
    return {**SIG, **{k: v for k, v in kw.items()}}


def test_goes_from_hero_to_hero_and_picks_the_right_duplicate():
    heroes = [("Aki", "a1", _sig(Weapon=("Epic", "speed")))] + [(f"Filler {n}", f"f{n}", SIG) for n in range(5)] + [
              ("Ran", "r1", SIG),
              ("Taranor Guard", "t1", SIG), ("Zio", "z1", _sig(Weapon=("Epic", "speed"))),
              ("Zio", "z2", _sig(Weapon=("Heroic", "critical")))]
    game = NavGame(heroes, at=0)
    fleet, inp = _fleet(game, ["u:r1", "u:z2", "u:z1"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:r1", "r1"), ("u:z2", "z2"), ("u:z1", "z1")]
    assert [h["state"] for h in st["heroes"]] == ["done", "done", "done"]
    assert ("type", "Ran") in inp.log and ("type", "Zio") in inp.log
    assert inp.log.count(("type", "Zio")) == 1  # the second Zio was still in the filtered list


def test_a_duplicate_whose_card_name_reads_as_garbage_is_found():
    heroes = [("Aki", "a1", SIG), ("Boss Arunka", "b1", _sig(Weapon=("Epic", "speed"))),
              ("Boss Arunka", "b2", _sig(Weapon=("Heroic", "critical"))), ("Arunka", "c1", SIG)]
    game = NavGame(heroes, at=0)
    plain = game.read

    def read(img=None):
        shown = plain(img)
        shown.cards = [(t if n == 0 else "ouso hijunr,a", x, y) for n, (t, x, y) in enumerate(shown.cards)]
        return shown

    game.read = read
    fleet, inp = _fleet(game, ["u:b2", "u:b1"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:b2", "b2"), ("u:b1", "b1")]


def test_an_unlevelled_copy_is_not_equipped():
    heroes = [("Aki", "a1", SIG), ("Zio", "z1", SIG)]
    game = NavGame(heroes)
    fleet, inp = _fleet(game, ["u:z1"])
    real = fleet._context
    fleet._context = lambda key: (lambda c: (c.hero.update(spare=True), c)[1])(real(key))
    fleet.run()
    assert fleet.status()["heroes"][0]["state"] == "failed" and not game.equipped and not inp.log


def test_an_unknown_screen_stops_the_run_and_a_failed_hero_doesnt():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG)]
    game = NavGame(heroes)
    fleet, inp = _fleet(game, ["u:r1", "u:z1"], failing={"u:r1"})
    fleet.run()
    st = fleet.status()
    assert [h["state"] for h in st["heroes"]] == ["failed", "done"]
    # a moment between two screens (unknown for a read or two) is waited out
    game = NavGame(heroes)
    reads = [0]
    plain = game.read

    def flaky(img=None):
        reads[0] += 1
        return NavScreen(1493, 840, "unknown", "< Aki") if reads[0] in (2, 3) else plain(img)

    fleet, inp = _fleet(game, ["u:r1"])
    fleet._read = flaky
    fleet.run()
    assert fleet.status()["heroes"][0]["state"] == "done"
    game = NavGame(heroes)
    game.lost = True
    fleet, inp = _fleet(game, ["u:r1", "u:z1"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "stopped" and "doesn't know" in st["message"] and "saved" in st["message"]
    assert [h["state"] for h in st["heroes"]] == ["stopped", "queued"]
    assert inp.log == [("click", *navigate.WAKE_AT)]  # the one tap, in case it's a quiet lobby
    assert st["stoppedBy"] == "game" and st["canResume"]


def test_a_stopped_run_resumes_with_the_heroes_left():
    """The user (2026-12-05): resume after the mouse stopped the run. The finished and failed heroes
    are left alone; the stopped one is gone to again (from whatever screen the game shows)."""
    from e7ge.inputs import Stopped
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG), ("Kise", "k1", SIG)]
    game = NavGame(heroes)
    fleet, inp = _fleet(game, ["u:r1", "u:z1", "u:k1"], failing={"u:r1"})
    real = game.click

    def click(x, y, kind="click"):  # the user moves the mouse while the app goes to Kise
        if game.heroes[game.current][0] == "Zio" and game.where == "gear" and ("u:z1", "z1") in game.equipped \
                and not getattr(game, "moved", False):
            game.moved = True
            raise Stopped("mouse_moved")
        real(x, y)

    game.click = click
    fleet.run()
    st = fleet.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "user" and st["canResume"], st
    assert [h["state"] for h in st["heroes"]] == ["failed", "done", "stopped"]
    fleet.resume()
    fleet._thread.join(5)
    st = fleet.status()
    assert st["state"] == "finished", st
    assert [h["state"] for h in st["heroes"]] == ["failed", "done", "done"] and not st["canResume"]
    assert game.equipped == [("u:r1", "r1"), ("u:z1", "z1"), ("u:k1", "k1")]  # nobody twice
    assert ("reset",) in inp.log
    with pytest.raises(ValueError):
        fleet.resume()


class Opener:
    """Stands in for shoprun.OpenGame; `ends`: the status of each one made."""

    def __init__(self, *ends):
        self.ends, self.made = list(ends), 0

    def __call__(self, inp, helper, stop):
        self.made += 1
        self.st = {"seq": 3, "error": None, "message": "Starting Epic Seven…", **self.ends.pop(0)}
        self.run = getattr(self, "during", lambda: None)
        return self

    def status(self):
        return self.st


def test_a_run_from_the_phone_opens_the_game_first():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)])
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.opener = Opener({"state": "stopped", "stoppedBy": "game", "message": "The game went away."},
                          {"state": "finished", "stoppedBy": None})
    seen = []
    fleet.opener.during = lambda: seen.append(fleet.status()["message"])
    fleet.run()
    st = fleet.status()
    assert seen == ["The game went away."]  # while it opens, its message is the run's
    assert st["state"] == "stopped" and st["stoppedBy"] == "game" and st["canResume"] and game.equipped == []
    assert st["message"].startswith("The game went away.") and inp.log == []
    fleet.resume()  # opens it again (it may have closed), then goes on
    fleet._thread.join(20)
    assert fleet.status()["state"] == "finished" and game.equipped == [("u:r1", "r1")] and fleet.opener.made == 2


def test_a_mouse_move_while_the_game_opens_stops_a_phone_run():
    """Input.begin() forgets a stop the watcher latched during the opener's last reading."""
    from e7ge.inputs import Stopped
    fleet, inp = _fleet(NavGame([("Aki", "a1", SIG)]), ["u:a1"])
    fleet.opener = Opener({"state": "finished", "stoppedBy": None})
    moved = []

    def check():
        if moved:
            raise moved[0]
    inp.check, inp.begin = check, moved.clear
    fleet.opener.during = lambda: moved.append(Stopped("mouse_moved"))
    fleet.run()
    st = fleet.status()
    assert st["stoppedBy"] == "user" and st["canResume"] and inp.log == []


def test_a_hero_gone_from_a_new_gear_load_is_skipped():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)])
    fleet, _ = _fleet(game, ["u:a1", "u:r1"])
    context = fleet._context

    def gone(key):
        if key == "u:a1":
            raise ValueError("Pick a hero first.")
        return context(key)
    fleet._context = gone
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished" and [h["state"] for h in st["heroes"]] == ["failed", "done"]


def test_after_a_login_the_middle_of_an_unknown_screen_is_never_tapped():
    """It could be a pack offer with a real-money price."""
    game = NavGame([("Aki", "a1", SIG)])
    game.lost = True
    fleet, inp = _fleet(game, ["u:a1"])
    fleet.opener = Opener({"state": "finished", "stoppedBy": None})
    fleet.run()
    assert fleet.status()["stoppedBy"] == "game" and inp.log == []


def test_a_page_stop_while_going_to_a_hero_ends_the_run():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG)]
    game = NavGame(heroes)
    fleet, inp = _fleet(game, ["u:r1", "u:z1"])
    real = game.click
    game.click = lambda x, y: (fleet.stop(), real(x, y))
    fleet.run()
    st = fleet.status()
    assert [h["state"] for h in st["heroes"]] == ["stopped", "queued"] and st["stoppedBy"] == "user", st


def test_heroes_to_change():
    six = lambda *st: [{"status": x} for x in st] + [{"status": "equipped"}] * (6 - len(st))
    heroes = [{"key": "a", "unitId": "1", "slots": six("equipped", "in_inventory")},
              {"key": "b", "unitId": "2", "slots": six("equipped", "in_storage")},
              {"key": "c", "unitId": None, "slots": six("on_other_hero")},
              {"key": "d", "unitId": "4", "slots": six("on_other_hero")},
              {"key": "e", "unitId": "5", "slots": six("on_other_hero", "empty")},  # 5 pieces: skipped
              {"key": "f", "unitId": "6", "slots": [{"status": "in_inventory"}]}]
    assert [h["key"] for h in navigate.heroes_to_change(heroes)] == ["a", "d"]
    assert [h["key"] for h in navigate.incomplete_to_change(heroes)] == ["e", "f"]


def test_server_runs_a_fleet_and_keeps_the_undo(save_file, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time

    from e7ge import appdata
    from e7ge.server import UNDO_FILE, AppState
    state = AppState(save_file)
    with pytest.raises(ValueError):
        state.fleet_start([], read=lambda img: None, inp=object())
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG)]
    game = NavGame(heroes)
    fleet, inp = _fleet(game, ["u:r1"])
    ctx = fleet._context("u:r1")
    monkeypatch.setattr(state, "hero_context", lambda key: ctx)
    monkeypatch.setattr(equip.Equipper, "run", lambda self: game.equipped.append("ran"))
    monkeypatch.setattr(equip.Equipper, "status", lambda self: {"state": "finished", "slots": {"Weapon": "done"}})
    pixels = bytes(1493 * 840 * 4)
    state.fleet_start(["u:r1"], grab=lambda: (1493, 840, pixels), read=game.read, inp=inp)
    for _ in range(200):
        if not state.fleet.running:
            break
        time.sleep(0.05)
    st = state.fleet_status()
    assert st["state"] == "finished", st
    assert game.equipped == ["ran"] and "u:r1" in appdata.read_json(UNDO_FILE)


def test_server_starts_and_resumes_a_phone_run_with_the_game_opened(save_file, monkeypatch):
    pytest.importorskip("cv2")
    import threading

    from e7ge.reader import shoprun
    from e7ge.scanner import auto
    from e7ge.server import AppState
    game = SimpleNamespace(running=lambda: True, fronts=0)
    game.to_front = lambda: setattr(game, "fronts", game.fronts + 1)
    state = AppState(save_file, auto=SimpleNamespace(game=game, state=auto.CAPTURING))
    state.make_helper = lambda: None
    fleet, inp = _fleet(NavGame([("Ran", "r1", SIG)]), ["u:r1"])
    monkeypatch.setattr(state, "hero_context", fleet._context)
    monkeypatch.setattr(navigate.Fleet, "start", lambda self: None)
    monkeypatch.setattr(navigate.Fleet, "resume", lambda self: None)
    args = {"grab": lambda: None, "read": lambda img: None, "inp": inp}
    state.fleet_start(["u:r1"], **args)
    assert state.fleet.opener is None and game.fronts == 0  # the PC's page: as before
    state.fleet_start(["u:r1"], open_game=True, **args)
    stop = threading.Event()
    run = state.fleet.opener(inp, None, stop)
    assert isinstance(run, shoprun.OpenGame) and run._stop is stop and run._loading() and game.fronts == 1
    state.auto.state = auto.LOADED
    assert not run._loading()
    state.fleet_resume()
    assert state.fleet.opener is None
    state.fleet_resume(open_game=True)
    assert state.fleet.opener is not None


def test_long_names_cut_on_cards_and_the_title_after_a_search():
    assert navigate.name_starts("Dragon King", "Dragon King Sharun")
    assert navigate.name_starts("Dragon Ki", "Dragon King Sharun") and navigate.name_starts("Apocalypse", "Apocalypse Ravi")
    assert not navigate.name_starts("Max", "Dragon King Sharun") and not navigate.name_starts("Dragon Queen", "Dragon King Sharun")
    assert not navigate.name_starts("Taranor Guard", "Ran")
    searched = Goal("Dragon King Sharun", searched=True)
    step = nav_step(_hero("Aki (2)", filtered=True, cards=["Dragon King", "Maxo"]), searched)
    assert step.what == "card:0"
    # the search already shows the hero (title), with nothing readable on the card: straight on
    assert nav_step(_hero("Apocalypse Ravi (E)", filtered=True, cards=["Maxe"]), Goal("Apocalypse Ravi", searched=True)).what == "manage"
    assert nav_step(_hero("Apocalypse Ravi (E)", page=2, filtered=True), Goal("Apocalypse Ravi", searched=True)).what == "page:gear"


def test_hero_panel_set_badges_need_a_near_certain_match():
    assert gearlist.HERO_SET_MIN >= 0.4


def test_a_filter_is_set_back_to_all(monkeypatch):
    shown = _hero("Straze", filtered=True, cards=["There are no Heroes", "to display."])
    shown.no_heroes, shown.filter_on = True, True
    assert nav_step(shown, Goal("Last Rider Krau", searched=True)).what == "filter:open"
    window = _hero("Straze")
    window.filter_window = [("Element", 550, 234), ("Class", 550, 345)]
    step = nav_step(window, Goal("Last Rider Krau"))
    assert (step.what, step.x, step.y) == ("filter:Element", 550, 234)
    window.filter_window = []
    assert nav_step(window, Goal("Last Rider Krau")).what == "filter:close"
    # gone through once: a white icon (another sort, say) doesn't send it back
    assert nav_step(shown, Goal("Last Rider Krau", searched=True, filters_ok=True)).kind == "stop"
    shown.filter_on = False
    step = nav_step(shown, Goal("Last Rider Krau", searched=True))
    assert step.kind == "stop" and "no hero called" in step.why


def test_reads_the_filter_window(monkeypatch):
    from e7ge.reader import ocr
    img = _image(None)  # the window dims the screen, the lit page icon too
    for what, box, at in navigate.FILTER_ALL:
        if what != "Class":  # Class is on Ranger
            x0, y0, x1, y1 = box
            img[y0:y1, x0:x1] = 228
    x0, y0, x1, y1 = navigate.FILTER_ICON
    img[y0:y1, x0:x1] = 235
    fx0, fy0, fx1, fy1 = navigate.FILTER_LABEL
    monkeypatch.setattr(ocr, "read", lambda im, scale=1.0: [ocr.Line("Element", (ocr.Word("Element", 5, 5, 60, 20),))]
                        if im.shape[:2] == (fy1 - fy0, fx1 - fx0) else [])
    shown = navigate.read_nav(img)
    assert shown.kind == "hero" and shown.filter_on and [w for w, x, y in shown.filter_window] == ["Class"]
    monkeypatch.setattr(ocr, "read", lambda im, scale=1.0: [])
    assert navigate.read_nav(img).kind == "unknown"


def test_a_run_turns_a_filter_off_and_finds_the_hero():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Zio", "z1", SIG)]
    game = NavGame(heroes)
    game.hide = {"Class"}  # a class filter hides everyone
    plain, click = game.read, game.click

    def read(img=None):
        s = plain(img)
        if s.kind == "hero":
            s.filter_on = bool(game.hide)
            if getattr(game, "window", False):
                s.filter_window = [(w, 550, 345) for w in sorted(game.hide)]
                s.cards = []
            elif game.hide and not s.popup:
                s.cards, s.no_heroes = [], True
        return s

    def clicks(x, y, kind="click"):
        if (x, y) == navigate.FILTER_AT and game.where == "hero" and not game.popup:
            game.window = not getattr(game, "window", False)
        elif getattr(game, "window", False):
            assert (x, y) == (550, 345)
            game.hide.clear()
        else:
            click(x, y)
    game.read, game.click = read, clicks
    fleet, inp = _fleet(game, ["u:r1", "u:z1"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:r1", "r1"), ("u:z1", "z1")]
    assert inp.log.count(("click", *navigate.FILTER_AT)) == 2  # opened and closed once


# --- from the lobby ---

def _lobby_icon(img, shape):
    """Draws the lobby's menu button: four blue squares, or the ✖ it turns into while the menu is open."""
    cv2 = pytest.importorskip("cv2")
    blue = (230, 132, 67)
    if shape == "menu":
        for x, y in ((1421, 18), (1441, 18), (1421, 38), (1441, 38)):
            cv2.rectangle(img, (x, y), (x + 17, y + 17), blue, -1)
    else:
        cv2.line(img, (1422, 18), (1453, 48), blue, 5)
        cv2.line(img, (1453, 18), (1422, 48), blue, 5)
    return img


def test_reads_the_lobby_and_its_menu(monkeypatch):
    from e7ge.reader import ocr
    np = pytest.importorskip("numpy")
    gx0, gy0, gx1, gy1 = navigate.MENU_GRID
    hero_label = [True]

    def read(im, scale=1.0):
        if im.shape[:2] == (gy1 - gy0, gx1 - gx0):  # the menu: "Hero" under its icon, top right
            lines = [ocr.Line("Orbis Guide", (ocr.Word("Orbis Guide", 25, 80, 120, 20),))]
            if hero_label[0]:
                lines.append(ocr.Line("Hero", (ocr.Word("Hero", 345, 80, 40, 20),)))
            return lines
        return []
    monkeypatch.setattr(ocr, "read", read)
    sc = gearlist._Scale(1493, 840)
    dark = lambda: np.full((840, 1493, 3), (60, 45, 40), np.uint8)
    assert navigate.menu_icon(_lobby_icon(dark(), "menu"), sc) == "menu"
    assert navigate.menu_icon(_lobby_icon(dark(), "close"), sc) == "close"
    assert navigate.menu_icon(dark(), sc) is None
    big = dark()
    big[0:80, 1395:1493] = (230, 132, 67)  # a blue sky there is no button
    assert navigate.menu_icon(big, sc) is None
    assert navigate.read_nav(_lobby_icon(dark(), "menu")).kind == "lobby"
    shown = navigate.read_nav(_lobby_icon(dark(), "close"))
    assert shown.kind == "menu" and shown.hero_at == (gx0 + 365, gy0 + 90 - navigate.MENU_ICON_ABOVE)
    hero_label[0] = False  # a ✖ without the menu's Hero is some other popup
    assert navigate.read_nav(_lobby_icon(dark(), "close")).kind == "unknown"


def test_the_menu_button_on_manage_equipment_is_not_the_lobby(monkeypatch):
    """Going back from Manage Equipment, the four blue squares top right light up for a moment while the
    gear list still shows, under the hero's name ("< Tidal Rift Elvira" 2026-12-06, "< Commander Pavel"
    2026-12-07): read as the lobby, the app clicked the menu. A "<" or the slot tabs mean it isn't."""
    from e7ge.reader import ocr
    np = pytest.importorskip("numpy")
    tx0, ty0, tx1, ty1 = navigate.TITLE
    title = {"text": "< Commander Pavel", "crop": ""}

    def read(im, scale=1.0):
        if im.shape[:2] == (ty1 - ty0, tx1 - tx0):
            return [ocr.Line(title["text"], ())] if title["text"] else []
        if title["crop"] and im.shape[0] < ty1 - ty0 + 40 and im.shape[1] < tx1 - tx0:  # title_crop's cut-out
            return [ocr.Line(title["crop"], ())]
        return []
    monkeypatch.setattr(ocr, "read", read)
    dark = lambda: np.full((840, 1493, 3), (60, 45, 40), np.uint8)
    assert navigate.read_nav(_lobby_icon(dark(), "menu")).kind == "unknown"  # the "<"
    title["text"] = ""
    tabs = _lobby_icon(dark(), "menu")
    x = gearlist.TAB_X[0]
    tabs[gearlist.TAB_Y[0]:gearlist.TAB_Y[1], x - 30:x + 30] = (230, 132, 67)  # the open Weapon tab
    assert navigate.read_nav(tabs).kind == "unknown"
    assert navigate.read_nav(_lobby_icon(dark(), "menu")).kind == "lobby"  # neither: the lobby
    lobby = _lobby_icon(dark(), "menu")  # white letters top left, read again by title_crop ("< " added)
    lobby[25:50, 200:300] = 255
    title["crop"] = "Aias"
    shown = navigate.read_nav(lobby)
    assert shown.title == "< Aias" and shown.kind == "lobby"


def test_from_the_lobby_the_menu_then_hero():
    step = nav_step(NavScreen(1493, 840, "lobby", ""), Goal("Ran"))
    assert (step.kind, step.what, step.x, step.y) == ("click", "lobby:menu", *navigate.MENU_AT)
    step = nav_step(NavScreen(1493, 840, "menu", "", hero_at=(1394, 162)), Goal("Ran"))
    assert (step.what, step.x, step.y) == ("menu:hero", 1394, 162)


def test_a_run_starts_in_a_quiet_lobby():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG)]
    game = NavGame(heroes)
    game.where, game.page = "lobby", 0
    game.hidden = True  # left alone: the lobby shows no buttons
    plain, click = game.read, game.click

    def read(img=None):
        if game.where == "lobby":
            return NavScreen(1493, 840, "unknown" if game.hidden else "lobby", "Aias")
        if game.where == "menu":
            return NavScreen(1493, 840, "menu", "Aias", hero_at=(1394, 162))
        return plain(img)

    def clicks(x, y, kind="click"):
        if game.where == "lobby":
            if (x, y) == navigate.WAKE_AT:
                game.hidden = False
            else:
                assert not game.hidden and (x, y) == navigate.MENU_AT
                game.where = "menu"
        elif game.where == "menu":
            assert (x, y) == (1394, 162)
            game.where = "hero"
        else:
            click(x, y)
    game.read, game.click = read, clicks
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:r1", "r1")]
    assert inp.log.count(("click", *navigate.WAKE_AT)) == 1


def test_a_lobby_that_stays_unknown_is_tapped_only_once():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)])
    game.lost = True
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.run()
    assert fleet.status()["state"] == "stopped"
    assert inp.log == [("click", *navigate.WAKE_AT)]


def test_no_tap_when_the_game_gets_lost_later_in_the_run():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG)]
    game = NavGame(heroes)
    plain = game.read
    game.read = lambda img=None: NavScreen(1493, 840, "unknown", "") if game.where == "hero" else plain(img)
    fleet, inp = _fleet(game, ["u:r1"])
    fleet.run()
    assert fleet.status()["state"] == "stopped"
    assert ("click", *navigate.WAKE_AT) not in inp.log


def test_names_with_words_run_together():
    """Seen live 2026-12-05: Manage Equipment read "Monarch oftheSword Iseria", a card
    "Monarch of the Swordlseria"; the run went back and forth between the two screens."""
    assert name_is("Monarch oftheSword Iseria", "Monarch of the Sword Iseria", more_after=True)
    assert name_is("Shepherd ofthe Dark Diene @", "Shepherd of the Dark Diene", more_after=True)
    assert name_is("Monarch of the Swordlseria", "Monarch of the Sword Iseria")
    assert name_starts("Monarch ofthe", "Monarch of the Sword Iseria")
    assert not name_is("Taranor Guard", "Ran") and not name_is("Iseria", "Monarch of the Sword Iseria")
    assert not name_is("Monarch oftheSword Iseria", "Monarch of the Sword")


FILLERS = [(f"Filler {n}", f"x{n}", SIG) for n in range(6)]  # the heroes wanted aren't on screen without a search


def test_search_box_misread_and_leftover_text():
    heroes = [("Aki", "a1", SIG)] + FILLERS + [("Belian", "b1", SIG), ("Frieren", "f1", SIG), ("Notos", "n1", SIG)]
    game = NavGame(heroes)
    game.text = "Leftover"  # an earlier hero's name the reader can't see
    plain = game.read

    def misread(img=None):
        shown = plain(img)
        if shown.popup and shown.text:
            shown.text = {"Belian": "", "Frieren": "crieren", "Notos": "i Notos"}.get(shown.text, shown.text)
        return shown

    fleet, inp = _fleet(game, ["u:b1", "u:f1", "u:n1"])
    fleet._read = misread
    fleet.run()
    st = fleet.status()
    assert [h["state"] for h in st["heroes"]] == ["done", "done", "done"], st
    assert game.equipped == [("u:b1", "b1"), ("u:f1", "f1"), ("u:n1", "n1")]
    for name in ("Belian", "Frieren", "Notos"):
        assert inp.log.count(("type", name)) == 1
    # the box is cleared before each typing
    types = [k for k, e in enumerate(inp.log) if e[0] == "type"]
    assert all(inp.log[k - 2] == ("click", *navigate.CLEAR_AT) for k in types)


def test_giving_up_on_a_hero_leaves_the_search_box_empty():
    heroes = [("Aki", "a1", SIG)] + FILLERS + [("Belian", "b1", SIG), ("Ran", "r1", SIG)]
    game = NavGame(heroes)
    plain = game.read

    def stuck(img=None):  # Belian's search never shows a result: the box is read as something else
        shown = plain(img)
        if shown.popup and "Belian" in game.text:
            shown.text = "Bxxxxxx"
        return shown

    fleet, inp = _fleet(game, ["u:b1", "u:r1"])
    fleet._read = stuck
    fleet.run()
    st = fleet.status()
    assert [h["state"] for h in st["heroes"]] == ["failed", "done"], st
    assert ("type", "Ran") in inp.log and game.equipped == [("u:r1", "r1")]
    assert any(e["what"] == "search:clear" and "next hero" in e["why"] for e in st["log"])


def _title_image(name: str):
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    img = _image(1)
    img[:80] = (40, 25, 20)  # the dark top bar
    cv2.line(img, (55, 22), (30, 40), (255, 255, 255), 6)  # the "<"
    cv2.line(img, (30, 40), (55, 58), (255, 255, 255), 6)
    cv2.putText(img, name, (81, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3)
    right = 81 + cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3)[0][0]
    cv2.circle(img, (right + 95, 40), 20, (255, 255, 255), 3)  # the ? icon
    return img, right


def test_a_short_title_is_read_again_cut_to_the_name(monkeypatch):
    from e7ge.reader import ocr
    img, right = _title_image("Lilias")
    crop = navigate.title_crop(img, gearlist._Scale(1493, 840))
    h, w = crop.shape[:2]
    assert crop[0, 0].min() > 200 and crop.min() < 60  # dark text on light
    assert (right - 81) < w < (right - 81) + 40 and h < 80  # no "<", no "?"
    seen = []

    def read(im, scale=1.0):  # Windows OCR finds nothing in the wide box, the name alone in the tight one
        seen.append((im.shape[:2], scale))
        return [ocr.Line("Lilias", (ocr.Word("Lilias", 5, 5, 60, 20),))] if im.shape[:2] == (h, w) else []
    monkeypatch.setattr(ocr, "read", read)
    shown = navigate.read_nav(img)
    assert shown.title == "< Lilias" and name_is(shown.title, "Lilias")
    assert seen[1] == ((h, w), 2.0)
    # a title read the first time isn't read again
    seen.clear()
    word = ocr.Word("< Hecate", 5, 5, 60, 20)
    monkeypatch.setattr(ocr, "read", lambda im, scale=1.0: seen.append(im.shape[:2]) or [ocr.Line("< Hecate", (word,))])
    assert navigate.read_nav(img).title == "< Hecate" and (h, w) not in seen
    assert navigate.title_crop(_image(1), gearlist._Scale(1493, 840)) is None  # nothing white


def test_exact_title_among_longer_names_and_a_clean_stop_when_it_never_reads():
    for other in ("Midnight Gala Lilias", "Conqueror Lilias", "< Midnight Gala Lilias"):
        assert not name_is(other, "Lilias")
    cards = ["Midnight Gala Lilias", "Conqueror Lilias", "Lilias"]
    goal = Goal("Lilias", searched=True)
    step = nav_step(_hero("Midnight Gala Lilias", filtered=True, cards=cards), goal)
    assert (step.what, step.y) == ("card:0", 450)  # the "Lilias" card, the third one
    goal.card_clicked = True
    step = nav_step(_hero("", filtered=True, cards=cards), goal)
    assert step.what == "card:0" and "again" in step.why and "nothing" in step.why
    assert nav_step(_hero("Lilias", page=1, filtered=True, cards=cards), goal).what == "manage"


def test_a_title_that_never_reads_stops_that_hero_after_a_few_clicks():
    from e7ge.reader.equip import Stop
    np = pytest.importorskip("numpy")
    inp = SimpleNamespace(log=[], check=lambda: None, click=lambda x, y, kind="click": inp.log.append((x, y)))
    shown = NavScreen(1493, 840, "hero", "", page=1, filtered=True, cards=[("Lilias", 1300, 310)])
    ctx = SimpleNamespace(hero={"name": "Lilias", "displayName": "Lilias", "unitId": "l1"}, unit_names={"l1": "Lilias"})
    now = [0.0]
    fleet = navigate.Fleet([], lambda k: ctx, None, inp, grab=lambda: (1493, 840, np.zeros((840, 1493, 4), np.uint8).tobytes()),
                           read=lambda img: shown, clock=lambda: now[0], sleep=lambda t: now.__setitem__(0, now[0] + t))
    with pytest.raises(Stop, match="never read Lilias"):
        fleet._go(0, ctx, {})
    assert len(inp.log) == navigate.MAX_SAME


def test_title_closest_to_the_name_in_a_searched_list():
    """Lilias live 2026-12-07: the title read "ulias". In a list filtered by the name only the heroes
    holding it can show, so the closest one wins; outside such a list only the exact name counts."""
    goal = Goal("Lilias", names=("Conqueror Lilias", "Lilias", "Midnight Gala Lilias"))
    assert navigate.title_is("< ulias", goal, searched_list=True)
    assert not navigate.title_is("< ulias", goal)
    assert not navigate.title_is("< Midnight Gala Lilias", goal, searched_list=True)
    assert not navigate.title_is("< Conqueror Lilias", goal, searched_list=True)
    vildred = Goal("Vildred", names=("Arbiter Vildred", "Vildred"))
    assert navigate.title_is("< Viidred", vildred, True) and not navigate.title_is("< Arbiter Vildred", vildred, True)
    assert not navigate.title_is("< Arbiter Vildre", vildred, True)
    assert not navigate.title_is("<", vildred, True)


def test_goes_through_the_found_cards_one_by_one_when_their_names_cant_be_read():
    """Vildred live 2026-12-07: his card lay squashed between two Arbiter Vildreds and read as garbage,
    so the app scrolled a list that couldn't scroll. Now it clicks each card and reads the title."""
    cards = [("Arbiter Vildred", 1300, 305), ("v nujeu", 1290, 376), ("Max", 1230, 412), ("Arbiter Vlidreq", 1300, 448)]
    shown = NavScreen(1493, 840, "hero", "< Arbiter Vildred", page=1, filtered=True, cards=cards)
    goal = Goal("Vildred", searched=True, names=("Arbiter Vildred", "Vildred"), holders=3)
    step = nav_step(shown, goal)
    assert (step.what, step.x, step.y) == ("card-walk:0", 1300, 305 + navigate.CARD_DY)
    goal.walk, goal.card_clicked = 1, True
    step = nav_step(shown, goal)
    assert (step.what, step.y) == ("card-walk:1", 376 + navigate.CARD_DY)
    goal.walk = 2
    shown.title = "< Vildred"
    assert nav_step(shown, goal).what == "manage"
    shown.title = "< Arbiter Vildred"
    goal.walk = 3
    assert nav_step(shown, goal).kind == "stop"
    # holders unknown (no scan): look further down as before
    assert nav_step(shown, Goal("Vildred", searched=True)).kind == "scroll"


def test_a_run_finds_heroes_whose_cards_and_title_read_badly():
    heroes = [("Aki", "a1", SIG), ("Arbiter Vildred", "v1", SIG), ("Vildred", "v2", SIG), ("Arbiter Vildred", "v3", SIG),
              ("Midnight Gala Lilias", "l1", SIG), ("Conqueror Lilias", "l2", SIG), ("Lilias", "l3", SIG)]
    game = NavGame(heroes, at=0)
    game.card_text = {"Vildred": "v nujeu", "Lilias": "IU Liiias", "Conqueror Lilias": "uunquejuj Lii go"}
    game.title_text = {"Lilias": "ulias"}
    fleet, inp = _fleet(game, ["u:v2", "u:l3"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:v2", "v2"), ("u:l3", "l3")]


def test_the_card_walk_finds_the_right_one_of_duplicates():
    """Two Lilias plus Conqueror Lilias, no card name readable: the walk opens the other copy first,
    goes back and carries on with the next card."""
    heroes = [("Aki", "a1", SIG), ("Lilias", "l1", _sig(Weapon=("Epic", "speed"))), ("Conqueror Lilias", "l2", SIG),
              ("Lilias", "l3", _sig(Weapon=("Heroic", "critical")))]
    game = NavGame(heroes, at=0)
    game.card_text = {"Lilias": "IU Liiias", "Conqueror Lilias": "uunquejuj Lii go"}
    fleet, inp = _fleet(game, ["u:l3"])
    fleet.run()
    st = fleet.status()
    assert st["state"] == "finished", st
    assert game.equipped == [("u:l3", "l3")]


def test_the_card_walk_looks_again_at_a_title_it_cant_read():
    shown = NavScreen(1493, 840, "hero", "<", page=1, filtered=True, cards=[("x y", 1300, 305), ("z w", 1300, 376)])
    goal = Goal("Vildred", searched=True, names=("Arbiter Vildred", "Vildred"), holders=2, walk=1, card_clicked=True)
    assert (nav_step(shown, goal).kind, nav_step(shown, goal).what) == ("wait", "read-title")


# --- one hero from any screen (the hero page's Equip; Henwei, 2026-12-11) ---

def _hero_run(game, key, ok=True):
    fleet, inp = _fleet(game, [key], failing=() if ok else {key})
    f = fleet
    run = navigate.HeroRun(key, f._context, f._make, inp, grab=f._grab, read=f._read, clock=f._clock, sleep=f._sleep)
    return run, inp


def test_one_hero_is_found_from_another_heroes_screen_then_equipped():
    heroes = [("Aki", "a1", SIG), ("Ran", "r1", SIG), ("Taranor Guard", "t1", SIG)]
    game = NavGame(heroes, at=0)  # the game shows Aki's Manage Equipment
    run, inp = _hero_run(game, "u:r1")
    first = run.status()
    assert first["phase"] == "finding" and first["mode"] == "live" and first["hero"] == "Ran"
    run.run()
    st = run.status()
    assert game.equipped == [("u:r1", "r1")]
    assert st["state"] == "finished" and st["phase"] == "equipping" and st["message"] == "Finished: 6 of 6", st
    assert st["slots"] == {"Weapon": "done"} and not st["canResume"] and st["seq"] > first["seq"]
    assert inp.log[0] == ("click", *navigate.BACK_AT) and inp.log[-1] == ("click", *navigate.MANAGE_AT)
    assert any(e["why"] == "Press Manage Equipment." and e["slot"] is None for e in st["log"])  # the way there


def test_one_hero_started_on_its_own_screen_needs_no_navigation():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=1)
    run, inp = _hero_run(game, "u:r1")
    run.run()
    assert run.status()["state"] == "finished" and game.equipped == [("u:r1", "r1")] and inp.log == []


def test_one_hero_that_cant_be_found_or_finished_is_a_check_stop():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    run, inp = _hero_run(game, "u:r1", ok=False)
    run.run()
    st = run.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "check" and not st["canResume"]
    assert "isn't the planned one" in st["message"]
    # not in the game's list at all (the search finds nobody)
    game = Hidden([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    run, inp = _hero_run(game, "u:r1")
    run.run()
    st = run.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "check" and "no hero called Ran" in st["message"], st
    assert not game.equipped and not st["canResume"]


class Hidden(NavGame):
    """A game whose search finds no hero."""

    def cards(self):
        return [] if self.filter is not None else [k for k in super().cards() if self.heroes[k][0] != "Ran"]

    def read(self, img=None):
        shown = super().read(img)
        if self.filter is not None and self.where == "hero" and not self.popup:
            shown.cards, shown.no_heroes = [("There are no Heroes to display.", 1300, 400)], True
        return shown

    def click(self, x, y, kind="click"):
        if self.popup and (x, y) == navigate.GO_AT:
            self.filter, self.popup, self.focused = self.text, False, False
            return
        super().click(x, y, kind)


def test_one_hero_stopped_on_the_way_resumes():
    from e7ge.inputs import Stopped
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    run, inp = _hero_run(game, "u:r1")
    real = game.click

    def click(x, y, kind="click"):
        if game.where == "hero" and not getattr(game, "moved", False):
            game.moved = True
            raise Stopped("mouse_moved")
        real(x, y)

    game.click = click
    run.run()
    st = run.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "user" and st["canResume"] and st["phase"] == "finding", st
    run.resume()
    run.fleet._thread.join(5)
    st = run.status()
    assert st["state"] == "finished" and game.equipped == [("u:r1", "r1")], st


def test_a_duplicate_with_an_item_selected_goes_back_and_comes_in_again():
    heroes = [("Aki", "a1", SIG), ("Zio", "z1", _sig(Weapon=("Epic", "speed"))),
              ("Zio", "z2", _sig(Weapon=("Heroic", "critical")))]
    game = NavGame(heroes, at=2)
    plain = game.read
    looks = [0]

    def read(img=None):
        shown = plain(img)
        looks[0] += 1
        if looks[0] == 1:  # the user left an item selected
            shown.gear.details = {"slot": "Weapon"}
        return shown

    game.read = read
    run, inp = _hero_run(game, "u:z2")
    run.fleet._read = read
    run.run()
    st = run.status()
    assert st["state"] == "finished" and game.equipped == [("u:z2", "z2")], st
    assert inp.log[0] == ("click", *navigate.BACK_AT)


def test_server_equip_live_finds_the_hero_first(save_file, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time

    from e7ge.server import AppState
    state = AppState(save_file)
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    fleet, inp = _fleet(game, ["u:r1"])
    ctx = fleet._context("u:r1")
    monkeypatch.setattr(state, "hero_context", lambda key: ctx)
    monkeypatch.setattr(equip.Equipper, "run", lambda self: game.equipped.append("ran"))
    monkeypatch.setattr(equip.Equipper, "status", lambda self: {"state": "finished", "slots": {"Weapon": "done"},
                                                                "message": "Finished: 1 of 6 slots", "seq": 3})
    pixels = bytes(1493 * 840 * 4)
    state.equip_start("u:r1", "live", grab=lambda: (1493, 840, pixels), read=lambda img: None, inp=inp,
                      nav_read=game.read)
    assert isinstance(state.equipper, navigate.HeroRun)
    for _ in range(200):
        if not state.equipper.running:
            break
        time.sleep(0.05)
    st = state.equip_status()
    assert st["state"] == "finished" and st["heroKey"] == "u:r1" and st["undo"] is False, st
    assert game.equipped == ["ran"] and inp.log[-1] == ("click", *navigate.MANAGE_AT)


def test_one_hero_status_while_equipping_is_the_equippers():
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    run, inp = _hero_run(game, "u:r1")
    seen = {}

    class Mid(FakeEquipper):
        def run(self):
            super().run()
            seen.update(run.status())

        def status(self):
            if not seen:
                return {"state": "running", "slot": "Ring", "message": "Click the ring.", "slots": {"Weapon": "done"},
                        "step": {"kind": "click"}, "seq": 7, "log": [{"why": "Click the ring.", "slot": "Ring", "t": 99}]}
            return super().status()

    run.fleet._make = lambda key, d: Mid(game, key)
    run.run()
    assert seen["phase"] == "equipping" and seen["state"] == "running" and seen["slot"] == "Ring", seen
    assert seen["message"] == "Click the ring." and seen["log"][-1]["slot"] == "Ring"
    assert run.status()["state"] == "finished"


def test_one_hero_status_changes_when_its_thread_ends():
    """The fleet's last change comes before its thread ends: the page must still see running turn False."""
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=1)
    run, inp = _hero_run(game, "u:r1")
    run.run()
    run.fleet._thread = SimpleNamespace(is_alive=lambda: True)  # winding down (closing the chibi)
    before = run.status()
    assert before["running"]
    run.fleet._thread = SimpleNamespace(is_alive=lambda: False)
    after = run.status()
    assert not after["running"] and after["seq"] != before["seq"]


def test_one_hero_run_goes_to_an_unlevelled_copy_asked_for_by_name():
    game = NavGame([("Aki", "a1", SIG), ("Zio", "z1", SIG)], at=0)
    run, inp = _hero_run(game, "u:z1")
    real = run.fleet._context
    run.fleet._context = lambda key: (lambda c: (c.hero.update(spare=True), c)[1])(real(key))
    run.run()
    assert run.status()["state"] == "finished" and game.equipped == [("u:z1", "z1")]


def test_server_equip_live_without_a_unit_id_stays_where_the_user_is(save_file, monkeypatch):
    from e7ge.server import AppState
    state = AppState(save_file)
    game = NavGame([("Aki", "a1", SIG), ("Ran", "r1", SIG)], at=0)
    fleet, inp = _fleet(game, ["u:r1"])
    ctx = fleet._context("u:r1")
    ctx.hero["unitId"] = None  # not in the scan: which copy of the name it is can't be told
    monkeypatch.setattr(state, "hero_context", lambda key: ctx)
    monkeypatch.setattr(equip.Equipper, "start", lambda self: None)
    state.equip_start("u:r1", "live", grab=lambda: (1493, 840, b""), read=lambda img: None, inp=inp)
    assert isinstance(state.equipper, equip.Equipper) and not inp.log


def test_a_short_name_on_manage_equipment_is_read_again_dark_on_light(monkeypatch):
    """Live 2026-12-24: "Rem" read as nothing on every look, so the run gave the hero up."""
    np = pytest.importorskip("numpy")
    from e7ge.reader import ocr, watch
    img, seen = np.zeros((840, 1493, 3), np.uint8), []
    img[105:131, 111:164] = 255  # the name's white letters

    def read(im, scale=1.0):  # nothing in the plain box; the name once it's dark on light with a margin
        seen.append(im.shape[:2])
        dark_on_light = im[0, 0].min() == 255 and im.min() == 0
        return [ocr.Line("Rem O", (ocr.Word("Rem O", 5, 5, 60, 20),))] if dark_on_light else []
    monkeypatch.setattr(ocr, "read", read)
    sc = gearlist._Scale(1493, 840)
    assert name_is(gearlist.read_hero_name(img, sc), "Rem", more_after=True)
    assert seen == [(50, 500), (90, 540)]
    # both readers of the screen use it
    monkeypatch.setattr(gearlist, "TITLE", (0, 0, 10, 10))
    monkeypatch.setattr(gearlist, "is_covered", lambda im, sc: False)
    plain = read

    def with_title(im, scale=1.0):
        if im.shape[:2] == (10, 10):
            return [ocr.Line("Manage Equipment", (ocr.Word("Manage Equipment", 0, 0, 9, 9),))]
        return plain(im, scale)
    monkeypatch.setattr(ocr, "read", with_title)
    for part in ("read_sort_popup", "read_details", "read_hero_panel", "read_picks"):
        monkeypatch.setattr(gearlist, part, lambda *a, **k: None)
    monkeypatch.setattr(gearlist, "read_cells", lambda *a, **k: [])
    assert gearlist.read_screen(img).hero == "Rem O"
    assert watch.LiveReader().read(img)[0].hero == "Rem O"
    # a name read the first time isn't read again
    seen.clear()
    monkeypatch.setattr(ocr, "read", lambda im, scale=1.0: seen.append(1) or [ocr.Line("Aki", (ocr.Word("Aki", 5, 5, 9, 9),))])
    assert gearlist.read_hero_name(img, sc) == "Aki" and seen == [1]
