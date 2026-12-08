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


def test_tracker_cancel_and_any_square(setup):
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
    other = "Heroic" if target.rank != "Heroic" else "Rare"  # many items look alike: the square isn't a check
    t.feed(_screen([], covered=True, dialog=DIALOG), ctx)
    done = t.feed(_screen([], hero_panel=_panel(other)), ctx)
    assert done["slot"] == "Weapon" and done["ok"]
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

    def look(slot, clicked, *rest):  # the user presses Change, then Change in the dialog
        st = e.status()
        if st["state"] == "your turn":
            turns.append(st["step"]["kind"])
            if turns.count("change") == 2:
                game.press_change()
            if turns.count("confirm") == 2:
                game.confirm()
        return real_look(slot, clicked, *rest)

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

    def click(self, x, y, kind="click"):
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


@pytest.mark.parametrize("rank", ["Rare", None])
def test_the_square_after_change_is_not_a_check(setup, rank):
    """The user (2026-12-05): many items look alike, so the item's stats (checked before Change) and
    a confirmed Change are what count. Elvira's Heroic helmet read as no rank and stopped the run."""
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    real_confirm = game.confirm
    game.confirm = lambda: (real_confirm(), setattr(game, "worn_rank", rank))
    real_screen = game.screen

    def screen(img=None):
        s = real_screen(img)
        if game.selected is None and not game.dialog and s.hero_panel is None and game.tab == "Weapon":
            s.hero_panel = _panel(rank)
        return s

    game.screen = screen
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]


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
    """The game ignores Change on an item the hero already wears: no dialog, still selected.
    A press can also be swallowed (a Steam notification over Change), so it takes CHANGE_PRESSES."""
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.press_change = lambda: None
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["slots"]["Weapon"] == "done" and recorded == [target] and st["state"] == "finished"
    assert inp.log.count(("click", *equip.CHANGE_AT)) == equip.CHANGE_PRESSES


# --- a Steam notification over Change (Faithless Lidica, live 2026-12-06) ---

TOAST = "Knek is playing R.E.P.O."


def test_a_swallowed_change_is_pressed_again_not_taken_as_worn(setup):
    """The first press lands on a notification: nothing happens. That is no proof the hero wears it."""
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    real_press = game.press_change
    swallowed = []
    game.press_change = lambda: swallowed.append(1) if not swallowed else real_press()
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert inp.log.count(("click", *equip.CHANGE_AT)) == 2 and ("click", *DIALOG["change"]) in inp.log
    assert not any("already wears" in x["why"] for x in st["log"])


def test_waits_while_something_covers_the_change_button(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    reads = []
    e, inp = _equipper(game, ctx, allow_change=True)
    e._label = lambda img: (reads.append(1), TOAST if len(reads) <= 2 else "Change")[1]
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert inp.log.count(("click", *equip.CHANGE_AT)) == 1 and len(reads) == 3


def test_a_change_button_covered_for_good_stops_without_pressing(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.button = TOAST
    e, inp = _equipper(game, ctx, allow_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "check" and "Steam notification" in st["message"]
    assert ("click", *equip.CHANGE_AT) not in inp.log


# --- resuming after a stop (user 2026-12-05: "in case the equipping gets stopped cuz of moving the mouse") ---

def _stop_once(inp, when):
    """The input layer stops (the user moved the mouse) the first time `when(x, y)` is clicked."""
    from e7ge.inputs import Stopped
    real, fired = inp.click, []
    inp.reset = lambda: inp.log.append(("reset",))

    def click(x, y, kind="click"):
        if not fired and when(x, y):
            fired.append(1)
            raise Stopped("mouse_moved")
        real(x, y)

    inp.click = click


@pytest.mark.parametrize("at", ["item", "dialog"])
def test_a_run_stopped_by_the_mouse_resumes_where_it_was(setup, at):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    e, inp = _equipper(game, ctx, allow_change=True)
    recorded = []
    e._on_equipped = recorded.append
    if at == "item":  # stopped just before pressing Change: the item is selected
        _stop_once(inp, lambda x, y: (x, y) == equip.CHANGE_AT)
    else:  # stopped after the app pressed Change, with the game's confirm dialog open
        _stop_once(inp, lambda x, y: (x, y) == tuple(DIALOG["change"]))
    e.run()
    st = e.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "user" and st["canResume"]
    assert "moved the mouse" in st["message"] and recorded == []
    e.resume()
    e._thread.join(5)
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target], st
    assert ("reset",) in inp.log and not st["canResume"] and st["resumes"] == 1
    assert any(entry["kind"] == "resume" for entry in st["log"])
    with pytest.raises(ValueError):
        e.resume()  # finished: nothing to go on with


def test_a_run_stopped_by_a_check_cant_be_resumed(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    game.button = "Sell"
    e, inp = _equipper(game, ctx, allow_change=True)
    e.run()
    st = e.status()
    assert st["stoppedBy"] == "check" and not st["canResume"]
    with pytest.raises(ValueError):
        e.resume()


def test_resume_skips_the_slots_already_done(setup):
    items, ordered, target, ctx = setup
    game = ClickableDialogGame(items, target)
    e, inp = _equipper(game, ctx, allow_change=True)
    e._state.update(state="stopped", stoppedBy="game", slots={"Weapon": "done"})
    inp.reset = lambda: None
    seen = []
    real_slot = e._slot
    e._slot = lambda slot: (seen.append(slot), real_slot(slot))
    e.resume()
    e._thread.join(5)
    assert "Weapon" not in seen and e.status()["state"] == "finished" and inp.log == []
