"""One Change for all slots: pick the planned item on each tab, then press Change once.

What the game does (user screenshots, 2026-12-05, Bunny Girl Maid Cecilia): picks made on
different tabs add up; the preview in the middle shows picked slots in full colour, the others
darkened; going back to a tab shows its pick in the grid but not in the details panel. One Change
equips all of them, with the same confirm dialog as for one piece.
"""

import pytest

import sample_save
from e7ge.save import Item
from e7ge.reader import assist, equip, gearlist, match
from test_dialog import DIALOG
from test_equip import HERO, FakeGame, _equipper
from test_reader import _cells, _details_of, _screen, _weapons


@pytest.fixture(autouse=True)
def no_hands_off_pause(monkeypatch):
    monkeypatch.setattr(equip, "HANDS_OFF", 0.0)


def _helmets(n=10):
    out = []
    for k in range(n):
        d = sample_save.item("Helmet", [("speed", n - k), ("cri", 0.05)], ingame_id=8000 + k, worn_by_unit=1002)
        d["rank"] = "Epic"
        out.append(Item.from_json(d))
    return out


@pytest.fixture
def plan():
    items = _weapons(15) + _helmets(10)
    weapon = match.orders(items, "Weapon")[("Speed", True)][13]
    helmet = match.orders(items, "Helmet")[("Speed", True)][2]
    weapon.ingame_equipped_id = "1002"
    slots = [{"slot": s, "item": None, "status": "empty", "location": None} for s in gearlist.SLOTS]
    for n, it in ((0, weapon), (1, helmet)):
        slots[n] = {"slot": gearlist.SLOTS[n], "item": {"ingameId": it.ingame_id}, "status": "on_other_hero",
                    "location": {"sortBy": "Speed"}}
    hero = {"key": "h1", "name": HERO, "displayName": HERO, "unitId": "1001", "slots": slots,
            "hasBuild": True, "stats": {}}
    return items, {"Weapon": weapon, "Helmet": helmet}, assist.HeroContext(hero, items, {"1001": HERO, "1002": "Kise"}, True)


class PickGame(FakeGame):
    """Picks stay per tab; Change equips them all (dialog first); confirming resets everything."""

    def __init__(self, items, targets, dialog=True):
        super().__init__(items, targets["Weapon"])
        self.targets, self.picks, self.with_dialog = targets, {}, dialog
        self.dialog, self.equipped_all, self.changes = False, [], 0

    def screen(self, img=None):
        if self.dialog:
            return _screen([], covered=True, dialog=DIALOG)
        s = super().screen(img)
        s.picks = {slot: slot in self.picks for slot in gearlist.SLOTS}
        if s.details is None:  # the left panel shows the hero's gear instead
            s.hero_panel = {"worn": {}, "stats": {}}
        return s

    def click(self, x, y, kind="click"):
        if self.dialog:
            assert (x, y) == tuple(DIALOG["change"])
            return self._confirm()
        if (x, y) == equip.CHANGE_AT:
            assert self.picks, "Change pressed with nothing picked"
            self.changes += 1
            if self.with_dialog:
                self.dialog = True
                return None
            return self._confirm()  # the dialog came and went between two reads
        super().click(x, y)
        if gearlist.TAB_Y[0] <= y <= gearlist.TAB_Y[1]:
            return None
        if self.selected is not None:
            self.picks[self.tab] = self.selected

    def _confirm(self):
        self.equipped_all = sorted(self.picks)
        self.dialog, self.picks, self.selected, self.tab = False, {}, None, "Weapon"


def test_change_step_presses_change_once_everything_is_picked(plan):
    items, targets, ctx = plan
    shown = _screen([], slot="Helmet", details=_details_of(targets["Helmet"], wornBy="Kise"),
                    picks={"Weapon": True, "Helmet": True})
    step = equip.change_step(shown, ctx, ["Weapon", "Helmet"])
    assert step.kind == "change" and (step.x, step.y) == equip.CHANGE_AT and "weapon and helmet" in step.why
    shown.picks = {"Weapon": False, "Helmet": True}  # the preview lost the weapon
    assert (equip.change_step(shown, ctx, ["Weapon", "Helmet"]).kind,
            equip.change_step(shown, ctx, ["Weapon", "Helmet"]).what) == ("repick", "Weapon")
    shown.picks = {s: False for s in gearlist.SLOTS}  # preview unreadable: the selected item will do
    assert equip.change_step(shown, ctx, ["Weapon", "Helmet"]).kind == "change"
    shown.details = None  # nothing to be seen at all: pick the last one again
    assert equip.change_step(shown, ctx, ["Weapon", "Helmet"]).what == "Helmet"
    assert equip.change_step(_screen([], covered=True, dialog=DIALOG), ctx, ["Weapon"]).kind == "confirm"
    after = _screen([], slot="Weapon")
    assert equip.change_step(after, ctx, ["Weapon", "Helmet"], pressed=True).kind == "all_done"
    after.details = _details_of(targets["Weapon"])
    assert equip.change_step(after, ctx, ["Weapon", "Helmet"], pressed=True).kind == "wait"


def test_read_picks_tells_full_colour_from_darkened():
    np = pytest.importorskip("numpy")
    img = np.full((840, 1493, 3), 60, np.uint8)
    sc = gearlist._Scale(1493, 840)
    for n in (0, 1, 2):  # Weapon, Helmet, Armor picked: white "+15" text on them
        x0 = gearlist.PICK_X0[n]
        img[180:190, x0 + 20:x0 + 40] = 255
    for n in (0, 1, 2):  # the rest darkened: nothing brighter than ~150
        x0 = gearlist.PICK_X0[n]
        img[290:300, x0 + 20:x0 + 40] = 150
    assert gearlist.read_picks(img, sc) == {"Weapon": True, "Helmet": True, "Armor": True,
                                            "Necklace": False, "Ring": False, "Boots": False}


@pytest.mark.parametrize("with_dialog", [True, False])
def test_picks_every_slot_then_presses_change_once(plan, with_dialog):
    items, targets, ctx = plan
    game = PickGame(items, targets, with_dialog)
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    recorded = []
    e._on_equipped = recorded.append
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert game.changes == 1 and game.equipped_all == ["Helmet", "Weapon"]
    assert st["slots"]["Weapon"] == st["slots"]["Helmet"] == "done"
    assert sorted(i.ingame_id for i in recorded) == sorted(t.ingame_id for t in targets.values())
    assert inp.log.count(("click", *equip.CHANGE_AT)) == 1
    picks = [x["what"] for x in st["log"] if x["kind"] == "picked"]
    assert picks == ["pick:Weapon", "pick:Helmet"]


def test_a_lost_pick_is_picked_again(plan):
    items, targets, ctx = plan
    game = PickGame(items, targets)
    real_click = game.click

    def click(x, y, kind="click"):  # the weapon pick drops when the helmet is picked (once)
        real_click(x, y)
        if game.picks.get("Helmet") and not getattr(game, "dropped", False):
            game.dropped = True
            game.picks.pop("Weapon")

    game.click = click
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert game.equipped_all == ["Helmet", "Weapon"] and game.changes == 1
    assert any(x["kind"] == "repick" for x in st["log"])


def test_change_that_does_nothing_goes_slot_by_slot(plan, monkeypatch):
    items, targets, ctx = plan
    game = PickGame(items, targets)
    real_click = game.click
    state = {"ignored": 0}

    def click(x, y, kind="click"):  # Change is ignored by the game (as for an item the hero wears already), every press
        if (x, y) == equip.CHANGE_AT and state["ignored"] < equip.CHANGE_PRESSES:
            state["ignored"] += 1
            return None
        return real_click(x, y)

    game.click = click
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert any("one slot at a time" in x["why"] for x in st["log"])
    assert st["slots"]["Weapon"] == "done"


def test_a_swallowed_change_is_pressed_again(plan):
    """Faithless Lidica (live 2026-12-06): a Steam notification over Change took the press. No
    dialog, the picks still there: press Change again rather than give up on the one Change."""
    items, targets, ctx = plan
    game = PickGame(items, targets)
    real_click = game.click
    state = {"swallowed": False}

    def click(x, y, kind="click"):
        if (x, y) == equip.CHANGE_AT and not state["swallowed"]:
            state["swallowed"] = True
            return None
        return real_click(x, y)

    game.click = click
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert game.changes == 1 and game.equipped_all == ["Helmet", "Weapon"]
    assert inp.log.count(("click", *equip.CHANGE_AT)) == 2
    assert not any("one slot at a time" in x["why"] for x in st["log"])
    assert any(x["kind"] == "all_done" for x in st["log"])


def test_one_change_waits_while_the_button_is_covered(plan):
    items, targets, ctx = plan
    game = PickGame(items, targets)
    e, inp = _equipper(game, ctx, allow_change=True, one_change=True)
    reads = []
    e._label = lambda img: (reads.append(1), "Knek is playing" if len(reads) <= 2 else "Change")[1]
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert game.changes == 1 and inp.log.count(("click", *equip.CHANGE_AT)) == 1


def test_guide_mode_asks_for_one_change(plan, monkeypatch):
    items, targets, ctx = plan
    game = PickGame(items, targets)
    e, _ = _equipper(game, ctx, mode="guide", one_change=True)
    real_look = e._look

    def look(slot, clicked, *rest):  # the user does every step shown
        shown, step = real_look(slot, clicked, *rest)
        if step.kind == "change" and slot is not None:
            pass  # picking: the app moves on to the next tab, Change comes once at the end
        elif step.x is not None and step.kind in ("click", "change", "confirm"):
            game.click(step.x, step.y)
        elif step.kind == "scroll":
            game.scroll(step.notches)
        return shown, step

    e._look = look
    e.run()
    st = e.status()
    assert st["state"] == "finished", st["message"]
    assert game.changes == 1 and game.equipped_all == ["Helmet", "Weapon"]
    assert [x["kind"] for x in st["log"] if x["by"] == "you"].count("change") == 1
