"""The confirm dialog after Change, and seeing that an equip went through it.

What the game does (captured 2026-12-05 on Sea Phantom Politis): Change → a dialog with the CP
before and after and Cancel / Change buttons → after confirming, the game goes back to the Weapon
tab with nothing selected, and the hero's square for the slot shows the new item.
"""

import pytest

from e7ge.reader import assist, equip, gearlist
from test_equip import FakeGame, _equipper, setup  # noqa: F401  (setup is a fixture)
from test_reader import _details_of, _screen

DIALOG = {"kind": "change", "change": [896, 616], "cancel": [621, 616], "cpBefore": 95673, "cpAfter": 130305}


def _paint(np, img, box, bgr):
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = bgr


def test_reads_the_dialog_buttons_by_colour():
    np = pytest.importorskip("numpy")
    sc = gearlist._Scale(1493, 840)
    img = np.full((840, 1493, 3), 30, np.uint8)
    assert gearlist.read_change_dialog(img, sc, numbers=False) is None
    _paint(np, img, gearlist.DIALOG_CHANGE, (46, 78, 45))  # the averages measured on the real capture
    assert gearlist.read_change_dialog(img, sc, numbers=False) is None  # Cancel missing
    _paint(np, img, gearlist.DIALOG_CANCEL, (47, 63, 78))
    d = gearlist.read_change_dialog(img, sc, numbers=False)
    assert d == {"kind": "change", "change": [896, 616], "cancel": [621, 616], "cpBefore": None, "cpAfter": None}
    _paint(np, img, gearlist.DIALOG_CANCEL, (53, 36, 24))  # the same spot without the dialog
    assert gearlist.read_change_dialog(img, sc, numbers=False) is None
    big = np.zeros((1080, 1920, 3), np.uint8)  # scaled with the window
    s2 = gearlist._Scale(1920, 1080)
    _paint(np, big, s2.box(gearlist.DIALOG_CHANGE), (46, 78, 45))
    _paint(np, big, s2.box(gearlist.DIALOG_CANCEL), (47, 63, 78))
    assert gearlist.read_change_dialog(big, s2, numbers=False)["change"] == [1152, 793]


def test_explains_the_dialog():
    out = assist.explain(_screen([], covered=True, dialog=DIALOG), [], None)
    assert out["dialog"] == DIALOG and "CP 95,673 → 130,305" in out["messages"][0]
    assert "Something lies over" in assist.explain(_screen([], covered=True), [], None)["messages"][0]


def _panel(rank, set_=None):
    return {"worn": {"Weapon": {"rank": rank, "set": set_}}, "stats": {}}


def test_tracker_sees_an_equip_through_the_dialog(setup):
    items, ordered, target, ctx = setup
    now = [0.0]
    t = assist.ChangeTracker(clock=lambda: now[0])
    feed = lambda s: t.feed(s, ctx)  # noqa: E731
    assert feed(_screen([], details=_details_of(target, wornBy="Kise"))) is None  # selected: armed
    assert t.armed == "Weapon"
    assert feed(_screen([], covered=True, dialog=DIALOG)) is None
    now[0] += 0.3
    assert feed(_screen([], details=_details_of(target, wornBy="Kise"))) is None  # not refreshed yet
    assert feed(_screen([], pending=True)) is None  # the left side still moving
    done = feed(_screen([], hero_panel=_panel(target.rank)))
    assert done["slot"] == "Weapon" and done["ok"] and done["dialog"] == DIALOG
    assert feed(_screen([], hero_panel=_panel(target.rank))) is None  # once only


def test_tracker_cancel_and_wrong_square(setup):
    items, ordered, target, ctx = setup
    now = [0.0]
    t = assist.ChangeTracker(clock=lambda: now[0])
    selected = _screen([], details=_details_of(target, wornBy="Kise"))
    t.feed(selected, ctx)
    t.feed(_screen([], covered=True, dialog=DIALOG), ctx)
    for _ in range(12):  # still selected well after the dialog closed: Cancel
        now[0] += 0.2
        assert t.feed(selected, ctx) is None
    assert t.pending is None and t.armed == "Weapon"
    other = "Heroic" if target.rank != "Heroic" else "Rare"
    t.feed(_screen([], covered=True, dialog=DIALOG), ctx)
    done = t.feed(_screen([], hero_panel=_panel(other)), ctx)
    assert done["slot"] == "Weapon" and not done["ok"]
    t2 = assist.ChangeTracker(clock=lambda: now[0])  # a dialog without the planned item selected first
    t2.feed(_screen([], details=_details_of(ordered[0])), ctx)
    t2.feed(_screen([], covered=True, dialog=DIALOG), ctx)
    assert t2.feed(_screen([], hero_panel=_panel(target.rank)), ctx) is None


def test_next_step_asks_to_confirm_the_dialog(setup):
    items, ordered, target, ctx = setup
    step = equip.next_step(_screen([], covered=True, dialog=DIALOG), ctx, "Weapon")
    assert (step.kind, step.x, step.y) == ("confirm", 896, 616) and "95,673 → 130,305" in step.why


class DialogGame(FakeGame):
    """The real behaviour: Change opens the dialog; confirming resets to the Weapon tab, nothing selected."""

    def __init__(self, items, target):
        super().__init__(items, target)
        self.dialog, self.worn_rank = False, None

    def screen(self, img=None):
        if self.dialog:
            return _screen([], covered=True, dialog=DIALOG)
        s = super().screen(img)
        if self.selected is None and self.worn_rank:
            s.hero_panel = _panel(self.worn_rank)
        return s

    def press_change(self):
        self.dialog = True

    def confirm(self):
        self.dialog, self.selected, self.tab, self.worn_rank = False, None, "Weapon", self.target.rank


def test_run_finishes_a_slot_after_the_dialog(setup):
    items, ordered, target, ctx = setup
    game = DialogGame(items, target)
    e, inp = _equipper(game, ctx)
    recorded = []
    e._on_equipped = recorded.append
    turns = []
    real_look = e._look

    def look(slot, clicked):  # the user presses Change, then Change in the dialog
        st = e.status()
        if st["state"] == "your turn":
            turns.append(st["step"]["kind"])
            if turns.count("change") == 2:
                game.press_change()
            if turns.count("confirm") == 2:
                game.confirm()
        return real_look(slot, clicked)

    e._look = look
    e.run()
    st = e.status()
    assert "confirm" in turns and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert st["state"] == "finished"
    assert not any(x == ("click", 896, 616) for x in inp.log)  # the app never pressed the dialog's Change


class ClickableDialogGame(DialogGame):
    """Also follows the app's own clicks on Change and on the dialog's buttons.
    `show_dialog=False`: the dialog comes and goes between two reads (the loop never sees it)."""

    def __init__(self, items, target, show_dialog=True):
        super().__init__(items, target)
        self.show_dialog = show_dialog

    def click(self, x, y):
        if self.dialog:
            if (x, y) == tuple(DIALOG["change"]):
                return self.confirm()
            raise AssertionError(f"click on the dialog at {x}, {y}")
        if (x, y) == equip.CHANGE_AT and self.selected is not None:
            return self.confirm() if not self.show_dialog else self.press_change()
        return super().click(x, y)


@pytest.mark.parametrize("show_dialog", [True, False])
def test_the_app_presses_change_and_confirms(setup, show_dialog):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target, show_dialog)
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert ("click", *equip.CHANGE_AT) in inp.log
    assert (("click", *DIALOG["change"]) in inp.log) == show_dialog


def test_a_wrong_square_after_change_stops_the_run(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target, show_dialog=False)
    game.confirm = lambda: setattr(game, "selected", None) or setattr(game, "worn_rank", "Rare")
    e, inp = _equipper(game, ctx, allow_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "stopped" and "doesn't look like" in st["message"]


def test_unequip_on_the_button_means_the_hero_wears_it(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.button = "Unequip"
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["slots"]["Weapon"] == "done" and recorded == [target]
    assert ("click", *equip.CHANGE_AT) not in inp.log


def test_another_button_text_stops_before_pressing(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.button = "Enhance"
    e, inp = _equipper(game, ctx, allow_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "stopped" and "Enhance" in st["message"] and ("click", *equip.CHANGE_AT) not in inp.log


def test_change_doing_nothing_means_the_hero_wears_it(setup):
    """The game ignores Change on an item the hero already wears: no dialog, still selected."""
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.press_change = lambda: None
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["slots"]["Weapon"] == "done" and recorded == [target] and st["state"] == "finished"
    assert inp.log.count(("click", *equip.CHANGE_AT)) == 1


def test_an_unreadable_square_after_change_checks_the_item_again(setup):
    """Elvira's Heroic helmet, 2026-12-05: the art hid the square's rank after the dialog. Not a ✗:
    the app selects the item again, and Change doing nothing shows the hero wears it."""
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    real_confirm, real_screen = game.confirm, game.screen
    worn = []

    def confirm():
        real_confirm()
        game.worn_rank = None
        worn.append(True)
        game.press_change = lambda: None  # the game ignores Change on an item the hero wears

    def screen(img=None):
        s = real_screen(img)
        if worn and game.selected is None and not game.dialog:
            s.hero_panel = _panel(None)
        return s

    game.confirm, game.screen = confirm, screen
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert inp.log.count(("click", *DIALOG["change"])) == 1


def test_tracker_leaves_an_unreadable_square_open(setup):
    items, ordered, target, ctx = setup
    t = assist.ChangeTracker(clock=lambda: 0.0)
    t.feed(_screen([], details=_details_of(target, wornBy="Kise")), ctx)
    t.feed(_screen([], covered=True, dialog=DIALOG), ctx)
    done = t.feed(_screen([], hero_panel=_panel(None)), ctx)
    assert done["slot"] == "Weapon" and done["ok"] is None
