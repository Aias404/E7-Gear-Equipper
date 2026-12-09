"""The equip loop: deciding the next step from a reading, and the loop against a simulated game."""

import pytest

from e7ge.reader import assist, equip, gearlist, match
from test_reader import _cells, _details_of, _screen, _weapons

HERO = "Ruele of Light"


@pytest.fixture(autouse=True)
def no_hands_off_pause(monkeypatch):
    monkeypatch.setattr(equip, "HANDS_OFF", 0.0)


def _context(items, target, status="in_inventory", sort_by="Speed"):
    slots = [{"slot": s, "item": None, "status": "empty", "location": None} for s in gearlist.SLOTS]
    slots[0] = {"slot": "Weapon", "item": {"ingameId": target.ingame_id}, "status": status,
                "location": {"sortBy": sort_by}}
    hero = {"key": "h1", "name": HERO, "displayName": HERO, "unitId": "1001", "slots": slots,
            "hasBuild": True, "stats": {}}
    return assist.HeroContext(hero, items, {"1001": HERO, "1002": "Kise"}, True)


@pytest.fixture
def setup():
    items = _weapons(15)
    ordered = match.orders(items, "Weapon")[("Speed", True)]
    target = ordered[13]
    target.ingame_equipped_id = "1002"  # on Kise now
    return items, ordered, target, _context(items, target)


def test_stops_on_another_screen_a_dialog_or_another_hero(setup):
    items, ordered, target, ctx = setup
    assert equip.next_step(gearlist.GearListScreen(1493, 840, False), ctx, "Weapon").kind == "stop"
    assert equip.next_step(_screen([], covered=True), ctx, "Weapon").kind == "stop"
    step = equip.next_step(_screen(_cells(ordered[:10]), hero="Kise ★"), ctx, "Weapon")
    assert step.kind == "stop" and "another hero" in step.why
    # an item selected: its details panel covers half of a long name (Moro, live 2026-12-05)
    covered = _screen(_cells(ordered[:10]), hero="tootivo h/nrn", details=_details_of(target, wornBy="Kise"))
    assert equip.next_step(covered, ctx, "Weapon").kind == "change"


def test_skips_slots_without_a_plan_or_already_equipped(setup):
    items, ordered, target, ctx = setup
    assert equip.next_step(_screen([], slot="Helmet"), ctx, "Helmet").kind == "next_slot"
    worn = _context(items, target, status="equipped")
    step = equip.next_step(_screen([]), worn, "Weapon")
    assert step.kind == "next_slot" and step.done


def test_opens_the_tab_then_sorts(setup):
    items, ordered, target, ctx = setup
    step = equip.next_step(_screen(_cells(ordered[:10]), slot="Ring"), ctx, "Weapon")
    assert (step.kind, step.what, step.x, step.y) == ("click", "tab:Weapon", gearlist.TAB_X[0], 125)
    step = equip.next_step(_screen(_cells(ordered[:10]), sorted_by_stat=False), ctx, "Weapon")
    assert step.what == "sort:open" and (step.x, step.y) == equip.SUBSTAT1_AT
    # sorted by another stat: the squares fit crit chance better than speed
    crit = match.orders(items, "Weapon")[("CriticalHitChancePercent", True)]
    step = equip.next_step(_screen(_cells(crit[:10])), ctx, "Weapon")
    assert step.what == "sort:open"


def test_picks_the_stat_its_direction_and_closes_the_list(setup):
    items, ordered, target, ctx = setup
    popup = {"stat": "Attack", "picked": True, "descending": True}
    step = equip.next_step(_screen([], sort_popup=popup), ctx, "Weapon")
    box = gearlist.sort_option_box("Speed")
    assert step.what == "sort:Speed" and box[0] < step.x < box[2] and box[1] < step.y < box[3]
    step = equip.next_step(_screen([], sort_popup={"stat": "Speed", "picked": True, "descending": False}), ctx, "Weapon")
    assert step.what == "sort:down" and box[0] < step.x < box[2]
    step = equip.next_step(_screen([], sort_popup={"stat": "Speed", "picked": True, "descending": True}), ctx, "Weapon")
    assert step.what == "sort:close" and (step.x, step.y) == equip.CLOSE_POPUP_AT


def test_a_substat_choice_left_from_another_slot_is_changed(setup):
    """Substat 1 stays on from tab to tab and hides items without that stat (Death Dealer Ray,
    2026-12-06: Attack from the helmet left the armor list empty)."""
    items, ordered, target, ctx = setup
    fits = _screen(_cells(ordered[:10]))
    assert equip.next_step(fits, ctx, "Weapon", sort_now="Speed").kind == "scroll"
    step = equip.next_step(fits, ctx, "Weapon", sort_now="Attack")  # known to be another stat
    assert step.what == "sort:open" and "Attack" in step.why
    # an empty list ("No Equipment matching these conditions"): no squares, or squares read into
    # the message's background (10 of them, live) that fit nothing
    ghosts = [dict(c, rank=None, worn=False, set=None, main=None) for c in _cells(ordered[:10])]
    for shown in (_screen([]), _screen(ghosts)):
        assert equip.next_step(shown, ctx, "Weapon").what == "sort:open"  # choice not known: check it
    step = equip.next_step(_screen(ghosts), ctx, "Weapon", sort_now="Speed")  # the right stat: a real mismatch
    assert step.kind == "stop"


def test_sort_seen_follows_the_substat_1_choice():
    unknown = equip.SORT_UNKNOWN
    popup = {"stat": "Attack", "picked": True, "descending": True}
    assert equip.sort_seen(_screen([], sort_popup=popup), unknown) == "Attack"
    assert equip.sort_seen(_screen([], sort_popup={"stat": None, "picked": True}), "Speed") is None
    assert equip.sort_seen(_screen([], sorted_by_stat=False), "Speed") is None
    assert equip.sort_seen(_screen([]), "Speed") == "Speed"  # a stat on the button: still that one
    assert equip.sort_seen(_screen([]), None) == unknown  # was All, now a stat: changed by someone
    assert equip.sort_seen(_screen([], covered=True), "Speed") == "Speed"


def test_scrolls_to_the_item_then_clicks_it(setup):
    items, ordered, target, ctx = setup
    step = equip.next_step(_screen(_cells(ordered[:10])), ctx, "Weapon")  # target in row 3, rows 1-2 shown
    assert step.kind == "scroll" and step.notches == 1 and step.start == 0
    assert equip.next_step(_screen(_cells(ordered[:10])), ctx, "Weapon", notches_per_row=3.0).notches == 3
    step = equip.next_step(_screen(_cells(ordered[5:15])), ctx, "Weapon")
    assert step.kind == "click" and step.what == f"item:{target.ingame_id}"
    assert (step.x, step.y) == (round((862 + 118 * 3 + 965 + 118 * 3) / 2), round((300 + 158 + 432 + 158) / 2))


def test_checks_the_selected_item_before_change(setup):
    items, ordered, target, ctx = setup
    shown = _screen(_cells(ordered[5:15]), details=_details_of(target, wornBy="Kise"))
    step = equip.next_step(shown, ctx, "Weapon")
    assert step.kind == "change" and "Kise" in step.why and (step.x, step.y) == equip.CHANGE_AT
    shown.details = _details_of(ordered[12])
    assert equip.next_step(shown, ctx, "Weapon").kind == "click"  # another item was selected before: click ours
    step = equip.next_step(shown, ctx, "Weapon", clicked_item=True)
    assert step.kind == "stop" and step.why.startswith("✗")
    shown.details = _details_of(target, wornBy=HERO)
    step = equip.next_step(shown, ctx, "Weapon")
    assert step.kind == "next_slot" and step.done and step.equipped_now


# --- the loop, against a simulated game ---

class FakeGame:
    """Just enough of Manage Equipment to follow the loop's clicks."""

    def __init__(self, items, target, rows_per_notch=0.5):
        self.items, self.target = items, target
        self.tab, self.sort, self.popup, self.picked, self.top = "Ring", None, False, None, 0
        self.selected, self.equipped, self.rows_per_notch, self._scrolled = None, False, rows_per_notch, 0.0

    def ordered(self):
        return match.orders(self.items, self.tab)[(self.sort or match.NEWEST, True)]

    def screen(self, img=None):
        s = _screen(_cells(self.ordered()[self.top * 5:self.top * 5 + 10], first_row=0), slot=self.tab,
                    sorted_by_stat=self.sort is not None)
        if self.popup:
            s.sort_popup, s.cells = {"stat": self.picked, "picked": True, "descending": True}, []
        if self.selected is not None:
            who = HERO if self.equipped and self.selected is self.target else "Kise"
            s.details = _details_of(self.selected, wornBy=who)
        return s

    def click(self, x, y, kind="click"):
        if self.popup:
            for stat in gearlist.SORT_OPTIONS:
                x0, y0, x1, y1 = gearlist.sort_option_box(stat)
                if x0 <= x <= x1 and y0 <= y <= y1:
                    self.picked = stat
                    return
            self.sort, self.popup, self.top = self.picked, False, 0
            return
        if gearlist.TAB_Y[0] <= y <= gearlist.TAB_Y[1]:
            for slot, tx in zip(gearlist.SLOTS, gearlist.TAB_X):
                if abs(x - tx) < 30:
                    self.tab, self.selected = slot, None
            return
        if (x, y) == equip.SUBSTAT1_AT:
            self.popup, self.picked = True, self.sort
            return
        for c in _cells(self.ordered()[self.top * 5:self.top * 5 + 10]):
            x0, y0, x1, y1 = c["box"]
            if x0 <= x <= x1 and y0 <= y <= y1 and not c["empty"]:
                self.selected = self.ordered()[self.top * 5 + c["row"] * 5 + c["col"]]
                return
        raise AssertionError(f"click on nothing at {x}, {y}")

    def scroll(self, notches):
        self._scrolled += notches * self.rows_per_notch
        rows = int(self._scrolled)
        self._scrolled -= rows
        self.top = max(0, self.top + rows)


class FakeInput:
    def __init__(self, game):
        self.game, self.log, self.began = game, [], False

    def begin(self):
        self.began = True

    def hand_over(self):
        self.log.append(("hand_over",))

    def check(self):
        pass

    def click(self, x, y, kind="click"):
        self.log.append(("click", x, y))
        self.__dict__.setdefault("kinds", []).append(kind)  # what the chibi was told the click is for
        self.game.click(x, y)

    def scroll(self, x, y, notches):
        self.log.append(("scroll", notches))
        self.game.scroll(notches)


def _equipper(game, ctx, mode="live", allow_change=False, one_change=False):
    """one_change=False: the slot-by-slot loop (the fallback when one Change does nothing)."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    pixels = np.full((840, 1493, 4), 80, np.uint8).tobytes()
    inp = FakeInput(game) if mode == "live" else None
    return equip.Equipper(lambda: ctx, mode=mode, inp=inp, grab=lambda: (1493, 840, pixels),
                          read=game.screen, sleep=lambda t: None, allow_change=allow_change,
                          label=lambda img: getattr(game, "button", "Change"), one_change=one_change), inp


def test_live_run_does_every_step_and_stops_before_change(setup, monkeypatch):
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    e, inp = _equipper(game, ctx)
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)  # nobody presses Change in the test
    e.run()
    st = e.status()
    assert inp.began and game.tab == "Weapon" and game.sort == "Speed" and game.selected is target
    assert ("click", equip.CHANGE_AT[0], equip.CHANGE_AT[1]) not in inp.log  # never pressed Change
    assert st["state"] == "stopped" and "Press Change" in st["log"][-1]["why"] and st["log"][-1]["by"] == "you"
    assert st["notchesPerRow"] == 2.0  # learned: this game scrolls half a row per notch


def test_live_run_changes_a_substat_choice_that_empties_the_list(setup, monkeypatch):
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    game.tab, game.sort = "Weapon", "Attack"  # left on by another slot: no weapon has Attack
    ghosts = [dict(c, rank=None, worn=False, set=None, main=None) for c in _cells(ordered[:10])]
    screen = game.screen

    def read(img=None):  # the empty list's message read as squares that fit nothing (live)
        s = screen(img)
        if not game.ordered() and not game.popup:
            s.cells = _screen(ghosts).cells
        return s

    e, inp = _equipper(game, ctx)
    e._read = read
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    e.run()
    assert game.sort == "Speed" and game.selected is target and e._sort_now == "Speed"
    assert e.status()["log"][-1]["kind"] == "change"


def test_live_run_finishes_when_the_user_presses_change(setup):
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    e, inp = _equipper(game, ctx)
    recorded = []
    e._on_equipped = recorded.append
    looks = []
    real_look = e._look

    def look(slot, clicked, *rest):  # the user presses Change while the app waits
        if e.status()["state"] == "your turn":
            looks.append(1)
            if len(looks) == 2:
                game.equipped = True
        return real_look(slot, clicked, *rest)

    e._look = look
    e.run()
    st = e.status()
    assert st["state"] == "finished" and st["slots"]["Weapon"] == "done" and recorded == [target]
    assert all(st["slots"][s] == "skipped" for s in gearlist.SLOTS[1:])


def test_live_run_stops_when_a_click_has_no_effect(setup):
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    game.click = lambda x, y: None  # the game ignores clicks
    e, inp = _equipper(game, ctx)
    e.run()
    st = e.status()
    assert st["state"] == "stopped" and "3 times" in st["message"] and len(inp.log) == 3


def test_stopping_from_the_page_and_input_layer_stops(setup):
    items, ordered, target, ctx = setup
    e, inp = _equipper(FakeGame(items, target), ctx)
    e.stop()
    e.run()
    assert e.status()["message"] == "Stopped from the page." and inp.log == []

    class Stopped(Exception):
        pass

    e, inp = _equipper(FakeGame(items, target), ctx)

    def check():
        raise Stopped("F12 pressed")

    inp.check = check
    e.run()
    assert e.status()["message"] == "Stopped: F12 pressed" and e.status()["error"] is None


def test_guide_mode_clicks_nothing_and_waits_for_the_user(setup, monkeypatch):
    items, ordered, target, ctx = setup
    game = FakeGame(items, target)
    e, _ = _equipper(game, ctx, mode="guide")
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    e.run()
    st = e.status()
    assert game.tab == "Ring" and st["state"] == "stopped" and st["log"][-1]["what"] == "tab:Weapon"
    assert st["log"][-1]["by"] == "you"



# --- the server ---

def test_server_runs_the_guide(save_file, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time
    from e7ge.server import AppState
    state = AppState(save_file)
    hero = next(h for h in state.overview()["heroes"] if h["name"] == "Ruele of Light")
    shown = _screen([], slot="Ring")
    pixels = bytes(1493 * 840 * 4)
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    st = state.equip_start(hero["key"], "guide", grab=lambda: (1493, 840, pixels), read=lambda img: shown)
    assert st["heroKey"] == hero["key"] and st["mode"] == "guide"
    for _ in range(100):
        if not state.equipper.running:
            break
        time.sleep(0.05)
    st = state.equip_status()
    assert st["state"] == "stopped" and st["log"][-1]["what"].startswith("tab:") and st["log"][-1]["by"] == "you"
    assert not st["canResume"]  # the guide gave up waiting: a check, not the user


def test_server_resumes_a_run_stopped_from_the_page(save_file, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time
    from e7ge.server import AppState
    state = AppState(save_file)
    hero = next(h for h in state.overview()["heroes"] if h["name"] == "Ruele of Light")
    shown = _screen([], slot="Ring")
    pixels = bytes(1493 * 840 * 4)
    with pytest.raises(ValueError):
        state.equip_resume()  # nothing ran yet

    def wait():
        for _ in range(100):
            if not state.equipper.running:
                return
            time.sleep(0.05)

    state.equip_start(hero["key"], "guide", grab=lambda: (1493, 840, pixels), read=lambda img: shown)
    state.equip_stop()
    wait()
    st = state.equip_status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "user" and st["canResume"]
    first = state.equipper
    st = state.equip_resume()
    assert state.equipper is first and st["heroKey"] == hero["key"]
    state.equip_stop()
    wait()
    assert state.equip_status()["resumes"] == 1


def test_live_run_waits_for_the_game_to_come_to_the_front(setup, monkeypatch):
    items, ordered, target, ctx = setup

    class Stopped(Exception):
        def __init__(self, reason):
            super().__init__(reason)
            self.reason = reason

    e, inp = _equipper(FakeGame(items, target), ctx)
    calls = []

    def check():
        calls.append(1)
        if len(calls) < 3:
            raise Stopped("not_in_front")

    inp.check = check
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    e.run()
    assert inp.began and inp.log  # started once the game was in front

    e, inp = _equipper(FakeGame(items, target), ctx)
    inp.check = lambda: (_ for _ in ()).throw(Stopped("not_in_front"))
    now = [0.0]
    e._clock = lambda: now[0]
    e._sleep = lambda t: now.__setitem__(0, now[0] + 5)
    e.run()
    assert "front" in e.status()["message"] and not inp.began


def test_waiting_for_the_game_works_with_the_real_input_layer(setup):
    from e7ge import inputs
    items, ordered, target, ctx = setup
    backend = inputs.FakeBackend()
    backend.front = False
    inp = inputs.Input(backend=backend, dry_run=False, watch=False)
    e, _ = _equipper(FakeGame(items, target), ctx)
    e._inp = inp
    looks = []

    def sleep(t):
        looks.append(1)
        if len(looks) == 3:
            backend.front = True  # the user clicks the game window

    e._sleep = sleep
    e._wait_for_game()
    assert len(looks) >= 3 and inp.stopped is None


def test_the_users_turn_hands_over_the_mouse():
    from e7ge import inputs
    backend = inputs.FakeBackend()
    inp = inputs.Input(backend=backend, dry_run=False, watch=False, sleep=lambda t: None).begin()
    inp.hand_over()
    backend.cursor_pos, backend.front = (500, 500), False  # the user clicks Change, the page comes to the front
    inp.check()  # neither stops the run
    backend.stop_down = True
    with pytest.raises(inputs.Stopped):
        inp.check()  # F12 still does
    backend.stop_down, backend.front = False, True
    inp.begin()
    backend.cursor_pos = (510, 500)
    with pytest.raises(inputs.Stopped, match="moved the mouse"):
        inp.check()


def test_an_unclear_tab_is_read_again_not_clicked(setup):
    items, ordered, target, ctx = setup
    step = equip.next_step(_screen(_cells(ordered[:10]), slot=None), ctx, "Weapon")
    assert step.kind == "wait" and step.x is None


# --- undo: the gear worn before a run becomes the plan ---

def test_restore_context_plans_the_gear_worn_before(setup):
    items, ordered, target, ctx = setup
    worn = {i.ingame_id for i in items if i.ingame_equipped_id == "1001"}
    before = equip.worn_now(ctx)
    assert before["Weapon"] in worn and before["Helmet"] is None
    undo = equip.restore_context(ctx, {**before, "Weapon": ordered[13].ingame_id})
    entry = undo.slot_entry("Weapon")
    assert entry["item"]["ingameId"] == ordered[13].ingame_id and entry["status"] == "in_inventory"
    assert entry["location"]["sortBy"] and undo.target("Weapon") is ordered[13]
    assert undo.slot_entry("Helmet")["item"] is None  # empty before: left alone
    assert equip.restore_context(ctx, before).slot_entry("Weapon")["status"] == "equipped"


def test_server_keeps_the_first_before_and_undoes_it(save_file, setup, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    import time
    from e7ge import appdata
    from e7ge.server import UNDO_FILE, AppState
    items, ordered, target, ctx = setup
    state = AppState(save_file)
    monkeypatch.setattr(state, "hero_context", lambda key: ctx)
    monkeypatch.setattr(equip, "USER_TIMEOUT", 0.0)
    pixels = bytes(1493 * 840 * 4)
    shown = _screen([], slot="Ring")

    def run(**kw):
        state.equip_start("h1", "guide", grab=lambda: (1493, 840, pixels), read=lambda img: shown, **kw)
        for _ in range(100):
            if not state.equipper.running:
                break
            time.sleep(0.05)
        return state.equip_status()

    with pytest.raises(ValueError, match="nothing to undo"):
        run(undo=True)
    run()
    before = appdata.read_json(UNDO_FILE)["h1"]["slots"]
    assert before == equip.worn_now(ctx)
    old = ctx.by_ingame[before["Weapon"]]
    old.ingame_equipped_id = ""  # the run took the weapon off; a later run doesn't replace the first "before"
    run()
    assert appdata.read_json(UNDO_FILE)["h1"]["slots"] == before
    assert "h1" in state.overview()["undoHeroes"]
    st = run(undo=True)
    assert st["undo"] and st["log"][-1]["what"] == "tab:Weapon"  # starts putting the old weapon back
    assert "h1" in state.overview()["undoHeroes"]  # not finished: still there
    old.ingame_equipped_id = "1001"
    for i in ctx.items:
        if i.gear == "Weapon" and i is not old and i.ingame_equipped_id == "1001":
            i.ingame_equipped_id = ""
    st = run(undo=True)
    assert st["state"] == "finished" and "h1" not in state.overview()["undoHeroes"]


def test_a_selected_square_without_readable_details_is_not_clicked_again(setup):
    """Aubade Ludwig (live 2026-12-06): each click on the selected weapon unselected it again."""
    items, ordered, target, ctx = setup
    shown = _screen(_cells(ordered[5:15]))
    click = equip.next_step(shown, ctx, "Weapon")
    assert click.kind == "click"
    square = next(c for c in shown.cells if c.box[0] <= click.x <= c.box[2] and c.box[1] <= click.y <= c.box[3])
    square.selected = True
    assert equip.next_step(shown, ctx, "Weapon").kind == "click"  # not clicked by the app yet: maybe an old pick
    step = equip.next_step(shown, ctx, "Weapon", clicked_item=True)
    assert step.kind == "wait" and step.what == "read-selected" and "can't be checked" in step.why
    square.selected = False
    assert equip.next_step(shown, ctx, "Weapon", clicked_item=True).kind == "click"


def test_loop_stops_when_the_selected_item_cant_be_read(setup):
    """The loop looks again a few times, then stops with the reason; it never presses Change."""
    items, ordered, target, ctx = setup
    clicks = []

    class Inp:
        def check(self): pass
        def begin(self): pass
        def click(self, x, y, kind="click"): clicks.append((x, y))

    def read(_img):
        s = _screen(_cells(ordered[5:15]))
        if clicks:
            for c in s.cells:
                c.selected = c.box[0] <= clicks[0][0] <= c.box[2] and c.box[1] <= clicks[0][1] <= c.box[3]
        return s

    eq = equip.Equipper(lambda: ctx, mode="live", inp=Inp(), grab=lambda: (1493, 840, bytes(1493 * 840 * 4)),
                        read=read, sleep=lambda s: None, one_change=False)
    eq.run()
    st = eq.status()
    assert st["state"] == "stopped" and st["stoppedBy"] == "check" and "details panel can't be read" in st["message"]
    assert len(clicks) == 1
