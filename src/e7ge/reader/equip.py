"""Equips one hero's planned gear in the game, one step at a time: read → decide → act → read again.

`next_step` is pure: from one reading of the Manage Equipment screen it decides the single next
step for a slot (open its tab, sort by the locator's stat, scroll, click the item, press Change),
or that the slot is finished, or that it must stop. `Equipper` runs the loop in a thread.

One Change for all six (user, 2026-12-05): picks made on different tabs add up, the preview in
the middle shows them, and one Change (and its confirm dialog) equips them all. So the loop first
picks the planned item slot by slot (`next_step` up to its "change" step), then `change_step`
presses Change once. If that Change does nothing (twice: a Steam notification can swallow a
press), the slots go one at a time as before.

Two modes:
- "guide": nothing is clicked. Each step is shown (marked on the picture) and the loop waits
  until the user has done it in the game. This checks the decisions without any risk.
- "live": steps are done with the input layer (`e7ge.inputs`, F12 and moving the mouse stop it),
  except Change: until a supervised test, the loop stops before Change and waits for the user
  to press it.

Anything unexpected (another screen, a dialog, a ✗ check, the same step tried too often) stops a
live run. It never retries blindly.

Chibi helper (optional `helper`, `e7ge.chibi.helper.RunHelper`): each click says what it is for
(`click_kind`: the kind of button, e.g. item, change, dialog, tab, sort), so the chibi plays the
matching move; it thinks while the screen is read (live), idles while waiting, points at each step in
Guide me, cheers when the hero is finished and looks confused when a check stops the run. While it reads
the screen it stands idle; it thinks only when the same reading has to be looked at again.

Positions marked GUESS are not yet checked in the game.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass

from e7ge.reader import assist, gearlist, match
from e7ge.stats import stat_label

SUBSTAT1_AT = ((gearlist.SUBSTAT1[0] + gearlist.SUBSTAT1[2]) // 2, (gearlist.SUBSTAT1[1] + gearlist.SUBSTAT1[3]) // 2)
TAB_AT_Y = sum(gearlist.TAB_Y) // 2
CHANGE_AT = ((gearlist.CHANGE_BUTTON[0] + gearlist.CHANGE_BUTTON[2]) // 2,
             (gearlist.CHANGE_BUTTON[1] + gearlist.CHANGE_BUTTON[3]) // 2)
CHANGE_LABEL = (1150, 755, 1460, 812)  # the text on the Change button (reads "Unequip"? GUESS for a worn item)
CLOSE_POPUP_AT = (700, 40)  # GUESS: an empty spot on the top bar; clicking outside the Substat 1 list closes it
SCROLL_AT = (1150, 515)  # the middle of the gear list
DOWN_ARROW_DX = 25  # GUESS: the ▼ half of an option's ▲▼ toggle, from the option's right edge
CLICK_MARGIN = 30  # a square's centre must be this far inside the visible list to be clicked (reference px)
NOTCHES_PER_ROW = 1.0  # GUESS: mouse wheel notches per row of the list; learned after the first scroll
MAX_NOTCHES = 5  # per scroll step, so a wrong guess can't fly far past the item
MAX_SAVED = 400  # pictures kept per run
KEEP_RUNS = 5  # equip-* folders kept in the screens folder
MAX_SAME = 3  # the same click this many times for one slot means it isn't working: stop
MAX_SCROLLS = 40
SETTLE = 0.15  # seconds to let the game react before looking
SETTLE_TIMEOUT = 3.0
HANDS_OFF = 1.5  # seconds between the game coming to the front and the first step
START_TIMEOUT = 30.0  # waiting this long for the user to bring the game to the front stops the run
USER_TIMEOUT = 180.0  # waiting this long for the user to do a step stops the run
AFTER_CHANGE_LOOKS = 10  # readings after Change without the dialog or a result: Change did nothing
CHANGE_PRESSES = 2  # Change pressed this often without an answer before it counts as "did nothing"
# A Steam notification ("<friend> is playing …") pops up over the bottom-right corner, where Change is,
# for a few seconds, and swallows a click there (Faithless Lidica, live 2026-12-06). So a button that
# doesn't read Change is looked at again every COVERED_WAIT seconds, COVERED_LOOKS times, before stopping.
COVERED_WAIT = 1.5
COVERED_LOOKS = 6
THINK_AFTER = 2  # the same "look again" this many times: the chibi thinks (else it stands idle while reading)
RESUMABLE = ("user", "game")  # who stopped a run that may go on from where it stopped
SORT_UNKNOWN = "?"  # sort_now: the Substat 1 choice isn't known (None is "All")


@dataclass
class Step:
    kind: str  # click / scroll / change / confirm (the dialog after Change) / wait / next_slot / stop
    # (change_step also: repick, a pick the preview doesn't show; all_done, the one Change went through)
    why: str
    what: str = ""  # what is clicked, e.g. "tab:Weapon" (for the log and to spot repeats)
    x: int | None = None  # capture pixels
    y: int | None = None
    notches: int = 0  # scroll: positive = down
    done: bool = False  # next_slot: the hero wears the planned item (False: skipped)
    equipped_now: bool = False  # next_slot: just seen equipped in the game (record it in the scan)
    start: int | None = None  # index of the first item on screen in the planned order, when known

    @property
    def key(self) -> tuple:
        return self.kind, self.what, self.notches

    def as_dict(self) -> dict:
        return {"kind": self.kind, "why": self.why, "what": self.what, "x": self.x, "y": self.y,
                "notches": self.notches, "done": self.done}


def click_kind(step: Step) -> str:
    """The kind of button a click step presses, for the chibi (`chibi.impact.BODY`: its click animation and
    impact; Henwei, 2026-12-12: "a different animation for each kind of button"): item (a gear item), change
    (Change), dialog (the confirm dialog's Change), tab (a slot tab), sort (Substat 1, its options, ▼) or
    button (anything else)."""
    if step.kind == "change":
        return "change"
    if step.kind == "confirm":
        return "dialog"
    head = step.what.split(":", 1)[0]
    return head if head in ("item", "tab", "sort") else "button"


def _click(sc, at, what, why, **kw) -> Step:
    return Step("click", why, what, sc(at[0]), sc(at[1]), **kw)


def next_step(shown: gearlist.GearListScreen, ctx: assist.HeroContext, slot: str,
              notches_per_row: float = NOTCHES_PER_ROW, clicked_item: bool = False,
              sort_now: str | None = SORT_UNKNOWN) -> Step:
    """The one next step for `slot`, from one reading of the screen.
    `clicked_item`: the planned item's square was clicked already (so a different item in the
    details panel is a ✗, not just the previous selection).
    `sort_now`: the Substat 1 choice last seen or picked (`sort_seen`); it stays on when the tab
    changes, and it hides items without that stat, so another slot's choice can empty the list."""
    sc = gearlist._Scale(shown.width, shown.height)
    hero = ctx.hero
    if not shown.is_gear_list:
        return Step("stop", "This isn't the Manage Equipment screen.")
    if shown.covered:
        if shown.dialog:
            d = shown.dialog
            cp = f" (CP {d['cpBefore']:,} → {d['cpAfter']:,})" if d.get("cpBefore") and d.get("cpAfter") else ""
            return Step("confirm", f"Press Change in the game's confirm dialog{cp}.", "confirm",
                        d["change"][0], d["change"][1])
        return Step("stop", "Something lies over the game screen (a dialog or a popup?).")
    # With an item selected, its details panel covers the lower half of a long hero name ("Bunny Girl
    # Great Detective Moro" read as "tootivo h/nrn", live 2026-12-05): only check the name when it's
    # all in view. The hero can't change on this screen without leaving it.
    if shown.details is None and not assist.same_hero(shown.hero, hero["name"]):
        return Step("stop", f"The game shows another hero's equipment, not {hero['displayName']}'s.")
    entry = ctx.slot_entry(slot) or {}
    planned = entry.get("item")
    noun = slot.lower()
    if not planned:
        return Step("next_slot", f"No planned {noun}.")
    if entry.get("status") == "equipped":
        return Step("next_slot", f"Already wears the planned {noun}.", done=True)
    target = ctx.target(slot)
    if target is None:
        return Step("next_slot", f"The planned {noun} isn't in the latest scan, so it can't be found. Scan again.")

    if shown.slot is None:  # no tab clearly highlighted: a click on a tab resets the list, so look again first
        return Step("wait", "Couldn't tell which tab is open.", "read-tab")
    if shown.slot != slot:
        x = gearlist.TAB_X[gearlist.SLOTS.index(slot)]
        return _click(sc, (x, TAB_AT_Y), f"tab:{slot}", f"Open the {slot} tab.")

    want = (entry.get("location") or {}).get("sortBy")  # None: Substat 1 on All (newest first)
    label = stat_label(want) if want else "All"
    popup = shown.sort_popup
    if popup is not None:
        k = gearlist.SORT_OPTIONS.index(want)
        right = gearlist.SORT_COL_RIGHT[k // 6]
        y = gearlist.SORT_ROW_Y + gearlist.SORT_ROW_PITCH * (k % 6)
        if not popup.get("picked") or popup.get("stat") != want:
            return _click(sc, (right - 200, y), f"sort:{want or 'All'}", f"Pick {label} in the Substat 1 list.")
        if want is not None and popup.get("descending") is False:
            return _click(sc, (right - DOWN_ARROW_DX, y), "sort:down", f"Turn {label} to highest first (▼).")
        return _click(sc, CLOSE_POPUP_AT, "sort:close", "Close the Substat 1 list.")

    wearer = ctx.unit_names.get(target.ingame_equipped_id) if target.ingame_equipped_id else None
    d = shown.details
    if d:
        cmp = match.compare_details(d, target)
        if cmp["same"]:
            if d.get("equipped") and d.get("wornBy") and assist.same_hero(d["wornBy"], hero["name"]) and \
                    not (wearer and match._norm(wearer) == match._norm(hero["name"])):
                return Step("next_slot", f"✓ {hero['displayName']} now wears the planned {noun}.", done=True,
                            equipped_now=True)
            why = "✓ The selected item is the planned one. Press Change."
            if d.get("equipped") and d.get("wornBy"):
                why += f" (It's on {d['wornBy']} now; the game may ask to confirm.)"
            return Step("change", why, "change", sc(CHANGE_AT[0]), sc(CHANGE_AT[1]))
        if clicked_item:
            if not cmp["complete"]:
                return Step("wait", "Couldn't read all of the selected item's stats yet.", "read-details")
            return Step("stop", "✗ The item clicked isn't the planned one: " + " ".join(cmp["differences"][:3])
                        + " The scan may be out of date: scan again.")

    if want is not None and shown.sorted_by_stat is False:
        return _click(sc, SUBSTAT1_AT, "sort:open", f"Open Substat 1 to sort by {label}.")
    # Substat 1 on a stat, but maybe not this slot's one (Death Dealer Ray, live 2026-12-06: Attack
    # left from the helmet emptied the armor list, "No Equipment matching these conditions").
    sort_unsure = shown.sorted_by_stat is True and sort_now != want
    if sort_unsure and sort_now != SORT_UNKNOWN:
        return _click(sc, SUBSTAT1_AT, "sort:open", f"Substat 1 is still on {stat_label(sort_now) if sort_now else 'All'}"
                                                    f" from before: open it to sort by {label}.")
    cells = [c.as_dict() for c in shown.cells]
    if not cells:
        if sort_unsure:  # an empty list: maybe a stat the planned item doesn't have
            return _click(sc, SUBSTAT1_AT, "sort:open", f"The gear list looks empty: open Substat 1 to sort by {label}.")
        return Step("wait", "No squares read in the gear list yet.", "read-grid")
    ordered = match.orders(ctx.items, slot)[(want or match.NEWEST, True)]
    score, start = match.fit(cells, ordered)
    best = match.find_order(cells, ctx.items, slot, shown.sorted_by_stat)
    if score < 0.5 or (best.get("found") and best["score"] > score + 0.1):
        if best.get("found") or (want is None) != (shown.sorted_by_stat is False) or sort_unsure:
            return _click(sc, SUBSTAT1_AT, "sort:open", f"The list isn't sorted by {label}, highest first: "
                                                        "open Substat 1.")
        return Step("stop", "The squares on screen don't match the scan, so the list can't be followed. "
                            "If gear changed since the last scan, scan again.")
    where = match.place(cells, {"ordered": ordered, "start": start}, target)
    if not where.get("inList"):
        return Step("stop", f"The planned {noun} isn't in the list sorted by {label}. Scan again.")
    if where.get("onScreen"):
        x0, y0, x1, y1 = where["box"]
        cy = (max(y0, sc(gearlist.GRID_TOP)) + y1) / 2
        if sc(gearlist.GRID_TOP + CLICK_MARGIN) <= cy <= sc(gearlist.GRID_BOTTOM - CLICK_MARGIN):
            cx = (x0 + x1) / 2
            square = next((c for c in shown.cells if c.box[0] <= cx <= c.box[2] and c.box[1] <= cy <= c.box[3]), None)
            if clicked_item and d is None and square is not None and square.selected:
                # Another click would unselect it (Aubade Ludwig's Epic weapon, live 2026-12-06): look
                # again, and stop after a few looks; Change is never pressed without the stats check.
                return Step("wait", f"The planned {noun} is selected, but its details panel can't be read, "
                                    "so its stats can't be checked before Change. Select it yourself and try "
                                    "again, or equip it by hand.", "read-selected")
            return Step("click", f"Click the planned {noun} (row {where['row']}, column {where['col']}).",
                        f"item:{target.ingame_id}", round((x0 + x1) / 2), round(cy), start=start)
        rows = 1 if cy > sc(gearlist.GRID_BOTTOM - CLICK_MARGIN) else -1
    else:
        rows = where["scrollRows"]
    notches = max(1, min(MAX_NOTCHES, round(abs(rows) * notches_per_row))) * (1 if rows > 0 else -1)
    return Step("scroll", f"Scroll {'down' if rows > 0 else 'up'} {abs(rows)} row{'s' if abs(rows) != 1 else ''} "
                          f"to the planned {noun} (row {where['row']}).", "scroll",
                sc(SCROLL_AT[0]), sc(SCROLL_AT[1]), notches=notches, start=start)


def sort_seen(shown: gearlist.GearListScreen, before: str | None) -> str | None:
    """The Substat 1 choice after this reading, from the one known `before` (SORT_UNKNOWN if not
    known): the open list shows it; "All" on the button means None; a stat on the button when
    "All" was known means someone else changed it."""
    popup = shown.sort_popup
    if popup is not None:
        return popup.get("stat") if popup.get("picked") else before
    if not shown.is_gear_list or shown.covered or shown.sorted_by_stat is None:
        return before
    if shown.sorted_by_stat is False:
        return None
    return SORT_UNKNOWN if before is None else before


def change_step(shown: gearlist.GearListScreen, ctx: assist.HeroContext, picked: list,
                pressed: bool = False) -> Step:
    """The next step once the planned items of `picked` slots are picked: press Change once,
    confirm the dialog, and see that it went through (nothing selected any more)."""
    hero = ctx.hero
    names = _names(picked)
    if not shown.is_gear_list:
        return Step("stop", "This isn't the Manage Equipment screen.")
    if shown.covered:
        if shown.dialog:
            d = shown.dialog
            cp = f" (CP {d['cpBefore']:,} → {d['cpAfter']:,})" if d.get("cpBefore") and d.get("cpAfter") else ""
            return Step("confirm", f"Press Change in the game's confirm dialog{cp}.", "confirm",
                        d["change"][0], d["change"][1])
        return Step("wait", "Something lies over the game screen.", "covered")
    if shown.details is None and not assist.same_hero(shown.hero, hero["name"]):
        return Step("stop", f"The game shows another hero's equipment, not {hero['displayName']}'s.")
    if pressed:
        if shown.details is None:  # confirmed: the game went back to the Weapon tab, nothing selected
            return Step("all_done", f"✓ {hero['displayName']} now wears the planned {names}.", done=True,
                        equipped_now=True)
        return Step("wait", "Waiting for the game after Change.", "after-change")
    picks = shown.picks or {}
    if any(picks.values()):
        lost = [s for s in picked if not picks.get(s)]
        if lost:
            return Step("repick", f"The preview doesn't show the {lost[0].lower()} as picked: pick it again.", lost[0])
    elif shown.details is None:  # no pick to be seen anywhere: make sure the last one is there
        return Step("repick", f"No pick shows on the screen: pick the {picked[-1].lower()} again.", picked[-1])
    sc = gearlist._Scale(shown.width, shown.height)
    return Step("change", f"✓ Picked the planned {names}. Press Change once for all of them.", "change",
                sc(CHANGE_AT[0]), sc(CHANGE_AT[1]))


def _names(slots) -> str:
    slots = [s.lower() for s in slots]
    return slots[0] if len(slots) == 1 else ", ".join(slots[:-1]) + " and " + slots[-1]


def worn_now(ctx: assist.HeroContext) -> dict:
    """{slot: in-game ID of what the hero wears now (by the scan), or None}: kept before a run, for Undo."""
    unit = ctx.hero.get("unitId")
    worn = {slot: None for slot in gearlist.SLOTS}
    for item in ctx.items:
        if unit and item.ingame_equipped_id == unit and item.gear in worn:
            worn[item.gear] = item.ingame_id
    return worn


def restore_context(ctx: assist.HeroContext, before: dict) -> assist.HeroContext:
    """The same hero with the gear it wore before (`worn_now` of an earlier moment) as the plan.
    A slot that was empty before is left alone (there's no Unequip step)."""
    from e7ge.locator import Locator
    locator = Locator(ctx.items)
    unit = ctx.hero.get("unitId")
    slots = []
    for slot in gearlist.SLOTS:
        item = ctx.by_ingame.get(before.get(slot)) if before.get(slot) else None
        entry = {"slot": slot, "item": None, "status": "empty", "location": None}
        if item is not None:
            loc = locator.locate(item)
            entry.update(item={"ingameId": item.ingame_id, "rank": item.rank, "setKey": (item.set or "")[:-3].lower()},
                         status="equipped" if unit and item.ingame_equipped_id == unit else "in_inventory",
                         location={"sortBy": loc.substat} if loc else None)
        slots.append(entry)
    hero = {**ctx.hero, "slots": slots, "stats": {}, "movedFrom": None}
    return assist.HeroContext(hero, ctx.items, ctx.unit_names, ctx.has_scan)


def read_button_label(img) -> str:
    """The text on the Change button (Windows OCR)."""
    from e7ge.reader import ocr
    h, w = img.shape[:2]
    sc = gearlist._Scale(w, h)
    return " ".join(line.text for line in ocr.read(gearlist._crop(img, sc.box(CHANGE_LABEL)),
                                                    scale=max(1.0, 1.5 / sc.s)))


class Stop(Exception):
    """The run ends here; the message says why."""


class Equipper:
    """Runs one hero's equip loop in a thread (see the module docstring).

    `context()` returns a fresh HeroContext (called again after an equip is recorded);
    `inp` is an `e7ge.inputs.Input` for live mode (None in guide mode); `on_equipped(item)`
    records an equip seen in the game.
    """

    def __init__(self, context, mode: str = "guide", inp=None, grab=None, read=None, on_equipped=None,
                 allow_change: bool = True, label=None, save_dir=None, on_finished=None, clock=time.monotonic, sleep=time.sleep,
                 one_change: bool = True, helper=None):
        from e7ge import screen
        if mode not in ("guide", "live"):
            raise ValueError("mode must be guide or live")
        if mode == "live" and inp is None:
            raise ValueError("live mode needs the input layer")
        self._context, self.mode, self._inp = context, mode, inp
        self.helper = helper  # the chibi (None: off); a several-heroes run passes its own
        self._puzzled = False  # the same reading had to be looked at again: the chibi thinks on the next look
        self._grab, self._read = grab or screen.capture, read or gearlist.read_screen
        self._on_equipped, self._allow_change = on_equipped, allow_change
        self._one_change = one_change  # pick all slots first, then one Change (see the module docstring)
        self._label = label or read_button_label  # what the Change button says, read before pressing it
        self._img = None
        self._on_finished = on_finished  # called with the status when every slot was gone through
        self._save_dir, self._saved = save_dir, 0  # every reading's picture and decision, to see what went wrong
        self._clock, self._sleep = clock, sleep
        self._tracker = assist.ChangeTracker(clock=clock)  # an equip seen through the Change dialog
        self._equipped_slot = None  # the slot it was seen for, until the loop takes it
        self._changed = None  # slot whose Change was just pressed (by the app or the user)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.notches_per_row = NOTCHES_PER_ROW
        self._learned = False
        self._unmoved = 0
        self._sort_now = SORT_UNKNOWN  # the Substat 1 choice: it stays on from tab to tab (`sort_seen`)
        self._paused = False  # live mode: the mouse is the user's (their turn) until the next click
        self._state = {"running": False, "mode": mode, "state": "starting", "slot": None, "step": None,
                       "message": None, "slots": {}, "log": [], "seq": 0, "error": None,
                       "stoppedBy": None}  # user (F12, mouse, page) / game (not in front, gone) / check / error
        self._frame = None

    # --- thread and status ---
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, name="e7ge-equip", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        # The input layer too: a click waiting for the chibi to walk there is never sent, and the arrow
        # comes back now, not once the loop notices (it may be reading the screen).
        stop = getattr(self._inp, "stop", None) if self.mode == "live" else None
        if stop is not None:
            stop("page")

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def stopping(self) -> bool:
        """Told to stop, but its thread hasn't ended yet."""
        return self.running and self._stop.is_set()

    @property
    def resumable(self) -> bool:
        """Stopped by the user (F12, the mouse, the page) or the game (not in front, window gone),
        not by a failed check or an error: going on from where it stopped is safe."""
        with self._lock:
            st = dict(self._state)
        return not self.running and st["state"] == "stopped" and st["stoppedBy"] in RESUMABLE

    def resume(self) -> None:
        """Go on after a stop (see `resumable`): the slots already done are left alone, the screen is
        read again first, so whatever the user did in the game meanwhile is taken into account."""
        if self.running:
            raise ValueError("The run is still going.")
        if not self.resumable:
            raise ValueError("This run can't be resumed: it finished, or a check stopped it. Start it again.")
        if self._inp is not None:
            self._inp.reset()
        self._paused = False
        self._sort_now = SORT_UNKNOWN  # the user may have changed it meanwhile
        with self._lock:
            self._state["resumes"] = self._state.get("resumes", 0) + 1
            self._state["log"].append({"kind": "resume", "why": "Resumed.", "slot": self._state.get("slot"),
                                       "by": "you", "t": round(self._clock(), 2)})
        self._update(state="starting", message="Resuming…", stoppedBy=None, error=None)
        self.start()

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state)
            out["slots"] = dict(out["slots"])
            out["log"] = list(out["log"][-40:])
            out["notchesPerRow"] = self.notches_per_row if self._learned else None
            out["canResume"] = (out["state"] == "stopped" and out["stoppedBy"] in RESUMABLE
                                and not self.running)
            return out

    def frame(self) -> bytes | None:
        with self._lock:
            return self._frame

    def _update(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)
            self._state["seq"] += 1

    def _log(self, slot: str, step: Step, done_by: str) -> None:
        with self._lock:
            self._state["log"].append({**step.as_dict(), "slot": slot, "by": done_by,
                                       "t": round(self._clock(), 2)})
            self._state["seq"] += 1

    # --- the loop ---
    def _mood(self, name: str) -> None:
        if self.helper is not None:
            self.helper.mood(name)

    def _still(self) -> None:
        still = getattr(self.helper, "still", None)
        if still is not None:
            still()

    def run(self) -> None:
        if self.helper is None:
            return self._run()
        with self.helper.session():
            self._run()

    def _run(self) -> None:
        self._update(running=True, state="running")
        self._puzzled = False
        try:
            if self._inp is not None:
                self._wait_for_game()
                self._inp.begin()
            if self._one_change:
                for slot in gearlist.SLOTS:
                    if self._state["slots"].get(slot) not in ("done", "skipped", "picked"):
                        self._slot(slot, pick=True)
                picked = [s for s in gearlist.SLOTS if self._state["slots"].get(s) == "picked"]
                if picked:
                    self._change_all(picked)
            for slot in gearlist.SLOTS:
                if self._state["slots"].get(slot) in ("done", "skipped"):  # a resumed run: decided before
                    continue
                self._slot(slot)
            done = [s for s, v in self._state["slots"].items() if v == "done"]
            self._update(state="finished", step=None,
                         message=f"Finished: {len(done)} of 6 slots wear the planned gear.")
            self._mood("cheer")
            if self._on_finished is not None:
                self._on_finished(self.status())
        except Stop as e:
            self._update(state="stopped", message=str(e), stoppedBy="user" if self._stop.is_set() else "check")
            if not self._stop.is_set():
                self._mood("confused")
        except Exception as e:  # the input layer's Stopped (F12, mouse moved, game not in front) lands here too
            name = type(e).__name__
            by = None
            if name == "Stopped":
                by = "game" if getattr(e, "reason", "") in ("not_in_front", "window_gone") else "user"
            self._update(state="stopped", message=(str(e) if str(e).startswith("Stopped") else f"Stopped: {e}") if name == "Stopped" else None,
                         error=None if name == "Stopped" else f"{name}: {e}", stoppedBy=by or "error")
            if by is None:
                self._mood("confused")
        finally:
            self._update(running=False)

    def _wait_for_game(self) -> None:
        """The input layer refuses to act while the game isn't the front window, and the user starts
        the run from the browser. So wait (up to START_TIMEOUT) for them to click the game window."""
        started = self._clock()
        while True:
            if self._stop.is_set():
                raise Stop("Stopped from the page.")
            try:
                self._inp.check()
                # begin() takes the cursor's place as the start: let the hand that clicked the game rest
                self._update(state="running", message="Hands off the mouse: starting…")
                self._wait(HANDS_OFF)
                return
            except Exception as e:
                if type(e).__name__ != "Stopped" or getattr(e, "reason", str(e)) != "not_in_front":
                    raise
                if hasattr(self._inp, "stopped"):
                    self._inp.stopped = None  # the layer latches a stop until begin(): look again next time
            if self._clock() - started > START_TIMEOUT:
                raise Stop(f"The game window wasn't brought to the front within {START_TIMEOUT:.0f} seconds.")
            self._update(state="your turn", message="Click on the game window to start. (The app only clicks "
                                                     "while the game is the window in front.)")
            self._sleep(0.2)

    def _check(self) -> None:
        if self._stop.is_set():
            raise Stop("Stopped from the page.")
        if self._inp is not None:
            self._inp.check()

    def _wait(self, seconds: float) -> None:
        end = self._clock() + seconds
        while True:
            self._check()
            left = end - self._clock()
            if left <= 0:
                return
            self._sleep(min(0.05, left))

    def _look(self, slot: str | None, clicked_item: bool, decide=None):
        """Capture once the picture holds still, read it, and decide (`next_step` for `slot`, or
        `decide(reading)`). Returns (reading, step)."""
        from e7ge.reader import watch
        if self.mode == "live":  # (Guide me keeps pointing at the step while it looks)
            # Idle while it reads; the thinking pose only when a reading failed more than once (Henwei,
            # 2026-12-09: thinking on every look was too often).
            self._mood("think" if self._puzzled else "idle")
        last, img, started = None, None, self._clock()
        while True:
            self._check()
            w, h, pixels = self._grab()
            img = assist.to_bgr(w, h, pixels)
            sig = watch.signature(img, (0, 0, gearlist.REF_W, gearlist.REF_H), gearlist._Scale(w, h))
            if watch.same(sig, last) or self._clock() - started > SETTLE_TIMEOUT:
                break
            last = sig
            self._wait(0.1)
        self._still()  # the list has stopped scrolling: the chibi's pull pauses while this reading is worked out
        self._img = img
        shown = self._read(img)
        self._sort_now = sort_seen(shown, self._sort_now)
        if decide is not None:
            step = decide(shown)
            if step.kind != "wait":
                self._puzzled = False
            self._show(img, step)
            self._keep(img, shown, step, slot or "all")
            return shown, step
        step = next_step(shown, self._context_now, slot, self.notches_per_row, clicked_item, self._sort_now)
        done = self._tracker.feed(shown, self._context_now)
        if done is not None and done["slot"] == slot:
            self._equipped_slot = slot
        if self._changed == slot and self._equipped_slot != slot and not shown.covered and \
                shown.details is None and shown.hero_panel:
            # The dialog can come and go between two reads, so the tracker may miss it. Change was
            # pressed on the stat-checked item and nothing is selected now: the game took it. The
            # hero's square isn't checked: many items look alike (user, 2026-12-05).
            self._equipped_slot = slot
        if self._equipped_slot == slot:  # the game went back to the Weapon tab: don't reopen this slot's tab
            step = Step("next_slot", f"✓ {self._context_now.hero['displayName']} now wears the planned "
                                     f"{slot.lower()} (seen after the Change dialog).", done=True, equipped_now=True)
        if step.kind != "wait":
            self._puzzled = False
        self._show(img, step)
        self._keep(img, shown, step, slot)
        return shown, step

    def _keep(self, img, shown, step: Step, slot: str) -> None:
        """Save the picture and what was decided (frame-NNN.png + log.jsonl), at most MAX_SAVED."""
        if self._save_dir is None or self._saved >= MAX_SAVED:
            return
        try:
            import json

            import cv2
            self._save_dir.mkdir(parents=True, exist_ok=True)
            self._saved += 1
            name = f"frame-{self._saved:03d}.png"
            cv2.imwrite(str(self._save_dir / name), img)
            line = {"frame": name, "t": round(self._clock(), 2), "slot": slot, "step": step.as_dict(),
                    "read": {"tab": shown.slot, "sortedByStat": shown.sorted_by_stat, "covered": shown.covered,
                             "dialog": bool(getattr(shown, "dialog", None)), "popup": shown.sort_popup,
                             "details": bool(shown.details), "heroPanel": bool(shown.hero_panel),
                             "cells": len(shown.cells), "hero": shown.hero,
                             "picks": getattr(shown, "picks", None)}}
            with open(self._save_dir / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        except Exception:  # noqa: BLE001  saving must never stop a run
            pass

    def _show(self, img, step: Step) -> None:
        try:
            import cv2
            from e7ge.reader import watch
            out = img.copy()
            if step.x is not None:
                r = max(8, round(img.shape[1] / 60))
                colour = (0, 160, 255) if step.kind in ("change", "confirm") else (60, 200, 60)
                cv2.circle(out, (step.x, step.y), r, colour, max(2, r // 4))
            frame = watch._jpeg(out)
        except ImportError:  # tests without OpenCV
            frame = None
        with self._lock:
            self._frame = frame

    def _slot(self, slot: str, pick: bool = False) -> None:
        """Equip one slot; with `pick`, only pick its planned item (it's "picked" then) and leave
        Change for `_change_all`."""
        self._context_now = self._context()
        self._equipped_slot = self._changed = None
        self._update(slot=slot)
        tries: Counter = Counter()
        clicked_item = False
        prev_scroll = None
        last_kind = None  # the app's last action in this slot
        presses = covered = 0  # Change pressed by the app; looks at a button that didn't read Change
        while True:
            shown, step = self._look(slot, clicked_item)
            if prev_scroll is not None:
                self._learn(prev_scroll, step)
                prev_scroll = None
            self._update(step=step.as_dict(), message=step.why)
            if step.kind == "next_slot":
                if step.equipped_now and self._on_equipped is not None:
                    self._record(slot)
                with self._lock:
                    self._state["slots"][slot] = "done" if step.done else "skipped"
                self._log(slot, step, "app")
                return
            if pick and step.kind == "change":  # the planned item is selected and checked: keep it picked
                with self._lock:
                    self._state["slots"][slot] = "picked"
                self._log(slot, Step("picked", f"Picked the planned {slot.lower()}.", f"pick:{slot}"), "app")
                return
            if pick and step.kind == "confirm":
                step = Step("stop", "The Change dialog came up before all the pieces were picked.")
            if step.kind == "stop":
                if self.mode == "live":
                    raise Stop(step.why)
                self._await_user(slot, step, clicked_item)  # guide: show it and wait for the user
                continue
            if step.kind == "wait":
                tries[step.key] += 1
                if tries[step.key] > MAX_SAME:
                    raise Stop(step.why)
                self._puzzled = self.mode == "live" and tries[step.key] >= THINK_AFTER
                self._mood("think" if self._puzzled else "idle")
                self._wait(0.3)
                continue
            if self.mode == "guide" or (step.kind in ("change", "confirm") and not self._allow_change):
                if step.kind in ("change", "confirm"):
                    self._update(state="your turn", message=step.why + " You do this click yourself (and confirm if the "
                                 "game asks) until we've tested it together.")
                self._log(slot, step, "you")
                if self._inp is not None and not self._paused:
                    self._inp.hand_over()  # the user's turn: their mouse mustn't stop the run
                    self._paused = True
                self._await_user(slot, step, clicked_item)
                self._sort_picked(step)
                if step.kind in ("change", "confirm"):
                    self._changed = slot
                self._update(state="running")
                if step.what.startswith("item:"):
                    clicked_item = True
                continue
            if step.kind == "change":  # never press a button that isn't Change (e.g. Unequip on a worn item)
                label = (self._label(self._img) or "").strip()
                if not any(w in label.lower() for w in ("change", "unequip", "remove")):
                    covered += 1
                    self._button_covered(label, covered)
                    last_kind = None  # a press before this may have landed on what covers it: press again
                    continue
            tries[step.key if step.kind != "scroll" else ("scroll",)] += 1
            limit = MAX_SCROLLS if step.kind == "scroll" else MAX_SAME
            if tries[step.key if step.kind != "scroll" else ("scroll",)] > limit:
                raise Stop(f"Tried this {limit} times without the expected result: {step.why}")
            if step.kind == "change":
                # The game ignores Change on an item the hero already wears (seen 2026-12-05): no dialog,
                # the item stays selected. So Change pressed and still asked for means it's worn already;
                # but a press can also be swallowed (a Steam notification), so that takes CHANGE_PRESSES.
                worn = last_kind == "change" and presses >= CHANGE_PRESSES
                if worn or "unequip" in label.lower() or "remove" in label.lower():
                    why = "Change did nothing, so it's on this hero already" if worn else f"the button says {label}"
                    step = Step("next_slot", f"✓ {self._context_now.hero['displayName']} already wears the planned "
                                             f"{slot.lower()} ({why}).", done=True, equipped_now=True)
                    if self._on_equipped is not None:
                        self._record(slot)
                    with self._lock:
                        self._state["slots"][slot] = "done"
                    self._log(slot, step, "app")
                    return
                presses += 1
            if self._paused:  # take the mouse back from the user before the next click
                self._paused = False
                self._update(message="Hands off the mouse: the app goes on…")
                self._wait(HANDS_OFF)  # still paused: the user's last moves don't count
                self._inp.begin()
                self._wait_for_game()
                continue  # read again: the screen may have changed meanwhile
            self._act(step)
            self._sort_picked(step)
            last_kind = step.kind
            self._log(slot, step, "app")
            if step.kind in ("change", "confirm"):
                self._changed = slot
            if step.kind == "scroll":
                prev_scroll = step
            if step.what.startswith("item:"):
                clicked_item = True
            self._wait(SETTLE)

    def _change_all(self, picked: list) -> None:
        """Press Change once for every picked slot and confirm the dialog. If Change does nothing,
        the picked slots are left undecided, so the run does them one at a time."""
        self._context_now = self._context()
        self._update(slot=None)
        pressed = dialog_seen = False
        waits, presses, covered, repicked, tries = 0, 0, 0, set(), Counter()

        def decide(shown):
            return change_step(shown, self._context_now, picked, pressed)

        while True:
            shown, step = self._look(None, False, decide)
            self._update(step=step.as_dict(), message=step.why)
            if step.kind == "all_done":
                with self._lock:
                    for slot in picked:
                        self._state["slots"][slot] = "done"
                for slot in picked:
                    if self._on_equipped is not None:
                        self._record(slot)
                self._log("all", step, "app")
                return
            if step.kind == "stop":
                if self.mode == "live":
                    raise Stop(step.why)
                self._await_user(None, step, False, decide)
                continue
            if step.kind == "repick":
                if step.what in repicked:
                    raise Stop(f"The {step.what.lower()} wouldn't stay picked.")
                repicked.add(step.what)
                self._log(step.what, step, "app")
                with self._lock:
                    self._state["slots"].pop(step.what, None)
                self._slot(step.what, pick=True)
                self._context_now = self._context()
                self._update(slot=None)
                continue
            if step.kind == "wait":
                waits += 1
                if pressed and waits > AFTER_CHANGE_LOOKS:
                    if dialog_seen:
                        raise Stop("The pieces are still picked after the Change dialog: was it cancelled?")
                    if presses < CHANGE_PRESSES:  # the press may have been swallowed (a Steam notification)
                        self._log("all", Step("wait", "No answer to Change: pressing it again."), "app")
                        pressed, waits = False, 0
                        continue
                    # Change did nothing (the game ignores it on an item the hero wears already):
                    # go through the slots one at a time, which tells those cases apart.
                    with self._lock:
                        for slot in picked:
                            self._state["slots"].pop(slot, None)
                    self._log("all", Step("wait", "Change did nothing: going on one slot at a time."), "app")
                    return
                if not pressed and waits > MAX_SAME:
                    raise Stop(step.why)
                self._wait(0.3)
                continue
            if step.kind == "confirm":
                dialog_seen = pressed = True
            if step.kind == "change" and self.mode == "live" and self._allow_change:
                label = (self._label(self._img) or "").strip()
                if "change" not in label.lower():  # never press a button that isn't Change
                    covered += 1
                    self._button_covered(label, covered)
                    continue
            tries[step.key] += 1
            if tries[step.key] > MAX_SAME:
                raise Stop(f"Tried this {MAX_SAME} times without the expected result: {step.why}")
            if self.mode == "guide" or not self._allow_change:
                self._update(state="your turn")
                self._log("all", step, "you")
                if self._inp is not None and not self._paused:
                    self._inp.hand_over()
                    self._paused = True
                self._await_user(None, step, False, decide)
                pressed, waits = True, 0
                self._update(state="running")
                continue
            if self._paused:  # take the mouse back from the user before the next click
                self._paused = False
                self._update(message="Hands off the mouse: the app goes on…")
                self._wait(HANDS_OFF)
                self._inp.begin()
                self._wait_for_game()
                continue
            self._act(step)
            self._log("all", step, "app")
            pressed, waits = True, 0
            if step.kind == "change":
                presses += 1
            self._wait(SETTLE)

    def _button_covered(self, label: str, n: int) -> None:
        """The Change button doesn't read Change (`n`th look): something may lie over it, like a Steam
        notification, which goes away by itself. Wait and look again; stop after COVERED_LOOKS."""
        if n > COVERED_LOOKS:
            raise Stop(f"The button where Change should be reads \"{label or 'nothing'}\" (looked {n} times; "
                       f"something over it, like a Steam notification?), so it wasn't pressed.")
        self._update(message=f"The Change button reads \"{label or 'nothing'}\": something may lie over it "
                             f"(a Steam notification?). Waiting for it to go…")
        self._mood("idle")
        self._wait(COVERED_WAIT)

    def _record(self, slot: str) -> None:
        """Save the equip in the scan. A failure there is noted, not a reason to stop equipping."""
        try:
            self._on_equipped(self._context_now.target(slot))
        except Exception as e:  # noqa: BLE001
            with self._lock:
                self._state["error"] = f"Equipped in the game, but couldn't save it in the scan: {e}"

    def _sort_picked(self, step: Step) -> None:
        """A Substat 1 option was clicked: the list closes, so remember the choice from the step."""
        stat = step.what.removeprefix("sort:") if step.what.startswith("sort:") else "open"
        if stat not in ("open", "close", "down"):
            self._sort_now = None if stat == "All" else stat

    def _act(self, step: Step) -> None:
        if step.kind in ("click", "change", "confirm"):
            self._inp.click(step.x, step.y, click_kind(step))
        elif step.kind == "scroll":
            self._inp.scroll(step.x, step.y, step.notches)

    def _await_user(self, slot: str | None, step: Step, clicked_item: bool, decide=None) -> None:
        """Wait until the screen calls for a different step (the user did it, or did something else).
        While something lies over the screen (the dialog after Change, say), keep waiting."""
        if self.helper is not None and step.x is not None and step.y is not None:
            self.helper.point(step.x, step.y)  # Guide me: the chibi shows where to click
        started = self._clock()
        while self._clock() - started < USER_TIMEOUT:
            self._wait(0.2)
            shown, new = self._look(slot, clicked_item or step.what.startswith("item:"), decide)
            if new.kind == "stop":
                if new.why != step.why:
                    self._update(message=f"{step.why} (Now: {new.why} Waiting…)")
                continue
            if new.key != step.key:
                return
        raise Stop(f"Nothing changed for {USER_TIMEOUT:.0f} seconds while waiting for: {step.why}")

    def _learn(self, scroll: Step, after: Step) -> None:
        """How many wheel notches one row takes, from how far the last scroll moved the list."""
        if scroll.start is None or after.start is None:
            self._unmoved = 0
            return
        self._unmoved += scroll.notches  # notches since the list last moved (a notch can move it less than a row)
        rows = (after.start - scroll.start) // match.PER_ROW
        if rows and (rows > 0) == (self._unmoved > 0):
            self.notches_per_row = min(4.0, max(0.25, abs(self._unmoved) / abs(rows)))
            self._learned = True
        if rows:
            self._unmoved = 0
