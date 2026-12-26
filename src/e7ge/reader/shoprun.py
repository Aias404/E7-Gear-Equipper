"""Refreshes the Secret Shop and buys what's wanted: phase 3 of the shop refresh (plan
https://claude.ai/artifact/VZhNsEA295SYfv6FLt4PuG). The same loop as equipping: read the screen
(`shop.read_shop`) → decide one step (`shop_step`, which only updates the run's `ShopState`) → act → read again.

A round: the list at the top (scrolled up if it isn't), buy each wanted row on screen, scroll down to the
bottom (6 rows, about 4 on screen), buy again, then Refresh. Safety (every buy and refresh spends something):
- only the shop's own dialogs are confirmed: a Buy dialog naming the item and price that was clicked, or the
  Refresh dialog with "refresh" in its text. Any other dialog or screen = stop;
- Refresh only with 3+ skystones read in the header and the budget not used up (never real money);
- Buy only on a row whose name and exact price are a ticked item (`shop.wanted`), at most once per item and
  refresh, and only with enough gold read;
- a refresh counts when the skystones went down or the rows changed; 3 that didn't = stop.
A click on Buy or Refresh only opens a dialog, so a click lost (a Steam notification over the corner) is
pressed again once; a confirm is pressed again only while its dialog is still up after a few looks.
A run with budget 0 only checks the skystones: in the shop it reads the header and ends, without a click there.
"""

from __future__ import annotations

import difflib
import json
import threading
import time
from dataclasses import dataclass, field

from e7ge.reader import gearlist, shop

REFRESH_COST = 3  # skystones
SCROLL_AT = (1000, 450)  # over the rows' text
SCROLL_NOTCHES = 6  # the list is ~1.5 rows longer than the screen: overshoot, the list stops at its end
TOP_Y = 167  # first whole row's coin above this (reference px): the list is at the top (seen at 127)
BOTTOM_Y = 679  # last whole row's coin below this: at the bottom (seen at 719; at the top it's 635)
MAX_SCROLLS = 4  # per round, to reach the top or the bottom
LOOKS = 4  # looks for a click's answer before pressing again
PRESSES = 2  # presses of one button before stopping
MAX_FAILED = 3  # refreshes that changed nothing
UNKNOWN_LOOKS = 8  # looks at something that isn't the shop before stopping
SETTLE = 0.15
SETTLE_TIMEOUT = 3.0
HANDS_OFF = 1.5
START_TIMEOUT = 30.0
ASK_AFTER = 2.0  # seconds the game gets to come to the front by itself before the user is asked
KEEP_FRAMES = 60  # the latest pictures of a run are kept, and every buy's (every decision is in log.jsonl)
RESUMABLE = ("user", "game")
HISTORY = "shop-history.jsonl"  # one line per run (and per resume): what it spent and bought
# Roughly one Covenant per 25 refreshes and one Mystic per 98 (Asgarrrr/e7-shop-refresher, MIT)
EXPECTED = {"covenant": 1 / 25, "mystic": 1 / 98}


@dataclass
class Step:
    kind: str  # click / scroll / key / wait / stop (a check failed) / finish (budget, gold or skystones used up)
    why: str
    what: str = ""  # buy / confirm-buy / refresh / confirm-refresh / shop-button / wake / cancel-quit / title /
    # close-popup / check-in / back (click),
    # up / down (scroll), esc (key)
    x: int | None = None
    y: int | None = None
    notches: int = 0

    def as_dict(self) -> dict:
        return {"kind": self.kind, "why": self.why, "what": self.what, "x": self.x, "y": self.y}


@dataclass
class ShopState:
    want: set  # keys of shop.WANTED to buy
    budget: int  # skystones to spend; 0: only read how many there are
    spent: int = 0
    refreshes: int = 0
    gold_spent: int = 0
    bought: dict = field(default_factory=dict)  # key -> count
    gold: int | None = None
    skystones: int | None = None
    start_skystones: int | None = None  # the first count read
    # this round
    topped: bool = False  # the list was seen at the top
    scrolls: int = 0
    done: set = field(default_factory=set)  # items bought (or tried) since the last refresh
    # what was clicked and not yet answered: {"what", "key", "y", "name", "price", "presses", "looks", ...}
    pending: dict | None = None
    failed: int = 0
    unknown: int = 0
    dim: int = 0  # readings in a row with every row grey

    def summary(self) -> dict:
        return {"budget": self.budget, "spent": self.spent, "refreshes": self.refreshes,
                "goldSpent": self.gold_spent, "bought": dict(self.bought), "gold": self.gold,
                "skystones": self.skystones, "want": sorted(self.want)}


def _name(key: str) -> str:
    return shop.WANTED[key][0]


def _ref(sc, y: float) -> float:
    return y / sc.s


def _names(rows) -> list:
    return sorted(shop._letters(r.get("name")) for r in rows)


def shop_step(r: dict, st: ShopState) -> Step:
    """The next step for one reading `r` of `shop.read_shop`; updates `st` (counts, what's pending)."""
    sc = gearlist._Scale(r["width"], r["height"])
    p = st.pending
    d = r.get("dialog")
    if d:
        st.unknown = 0
        if d["kind"] == "buy" and p and p["what"] in ("buy", "confirm-buy"):
            if shop.wanted(d) != p["key"]:
                return Step("stop", f"The Buy dialog reads “{d.get('name')}” for {d.get('price')} gold, "
                                    f"not {_name(p['key'])} at {p['price']:,}: not buying.")
            return _press(st, "confirm-buy", d["buy"], f"Buy {_name(p['key'])} for {p['price']:,} gold.")
        if d["kind"] == "refresh" and p and p["what"] in ("refresh", "confirm-refresh"):
            return _press(st, "confirm-refresh", d["confirm"], "Confirm the refresh (3 skystones).")
        return Step("stop", "A dialog the run didn't open, or can't read, is on screen: stopped without touching it.")
    if not r.get("isShop"):
        st.unknown += 1
        if st.unknown >= UNKNOWN_LOOKS:
            return Step("stop", "The game isn't showing the Secret Shop. Open it, then start again.")
        return Step("wait", "Waiting for the Secret Shop…")
    if not st.budget:
        if r.get("skystones") is None:
            st.unknown += 1
            if st.unknown >= UNKNOWN_LOOKS:
                return Step("stop", "Can't read the skystones at the top.")
            return Step("wait", "Reading your skystones…")
        st.skystones = r["skystones"]
        return Step("finish", f"You have {st.skystones:,} skystones.")
    st.unknown = 0
    if r.get("gold") is not None:
        st.gold = r["gold"]
    rows = r.get("rows") or []

    if r.get("skystones") is not None:
        st.skystones = r["skystones"]
        if st.start_skystones is None:
            st.start_skystones = r["skystones"]
    dim = len(rows) > 1 and all(x["sold"] for x in rows)  # every row grey: something may lie over the shop
    if not dim:
        st.dim = 0

    if p and p["what"] in ("buy", "confirm-buy"):
        row = next((x for x in rows if abs(x["y"] - p["y"]) <= sc(20)), None)
        if p["what"] == "confirm-buy" and row is not None and row["sold"] and not dim:
            st.pending = None
            st.bought[p["key"]] = st.bought.get(p["key"], 0) + 1
            st.gold_spent += p["price"]
            return shop_step(r, st)  # bought: go on from this same reading
        if p["what"] == "buy":
            return _again(st, "buy", p["at"], f"Buy {_name(p['key'])}: waiting for its dialog.")
        return _waited(st, "The Buy dialog closed but the row isn't sold. Stopped to look.")
    if p and p["what"] in ("refresh", "confirm-refresh"):
        sky = r.get("skystones")
        dropped = sky is not None and p["skystones"] is not None and sky <= p["skystones"] - REFRESH_COST
        if dropped or (rows and _names(rows) != p["names"]):  # (a refresh without its dialog counts too)
            st.pending = None
            st.refreshes += 1
            st.spent += REFRESH_COST
            st.failed, st.topped, st.scrolls, st.done = 0, False, 0, set()
            return shop_step(r, st)
        if p["what"] == "refresh":
            return _again(st, "refresh", r["refresh"], "Refresh: waiting for its dialog.")
        p["looks"] += 1
        if p["looks"] < LOOKS:
            return Step("wait", "Waiting for the new items…")
        st.failed += 1
        st.pending = None
        if st.failed >= MAX_FAILED:
            return Step("stop", f"{MAX_FAILED} refreshes in a row changed nothing. Stopped.")
        return shop_step(r, st)

    if dim:
        st.dim += 1
        if st.dim >= UNKNOWN_LOOKS:
            return Step("stop", "Every row on screen looks sold or dimmed. Stopped to look.")
        return Step("wait", "Every row looks sold: waiting in case something lies over the shop…")
    first, last = (_ref(sc, rows[0]["y"]), _ref(sc, rows[-1]["y"])) if rows else (None, None)
    if not st.topped:
        if rows and first < TOP_Y:
            st.topped = True
        else:
            return _scroll(st, -SCROLL_NOTCHES, "up", "Scroll the list to the top.")
    for row in rows:
        key = row.get("wanted")
        if row["sold"] or key not in st.want or key in st.done:
            continue
        if st.gold is not None and st.gold < row["price"]:
            st.done.add(key)  # not this refresh
            continue
        st.done.add(key)  # once per refresh, whatever happens
        st.pending = {"what": "buy", "key": key, "y": row["y"], "at": row["buy"], "price": row["price"],
                      "presses": 0, "looks": 0}
        return _press(st, "buy", row["buy"], f"Buy {_name(key)} ({row['price']:,} gold).", keep=True)
    if not rows or last < BOTTOM_Y:
        return _scroll(st, SCROLL_NOTCHES, "down", "Scroll down to the rest of the items.")
    # the whole list was seen: refresh, if it may
    cheapest = min(shop.WANTED[k][1] for k in st.want)
    if st.gold is not None and st.gold < cheapest:
        return Step("finish", f"Only {st.gold:,} gold left: not enough for anything ticked.")
    sky = r.get("skystones")  # this reading's, never an older one
    if sky is None:
        return Step("stop", "Can't read the skystones at the top, so it won't refresh. Stopped.")
    # also by the skystones gone since the start, in case a refresh went uncounted
    used = max(st.spent, (st.start_skystones or sky) - sky)
    if used + REFRESH_COST > st.budget:
        return Step("finish", f"Budget used: {used} of {st.budget} skystones spent.")
    if sky < REFRESH_COST:
        return Step("finish", f"Only {sky} skystones left.")
    st.pending = {"what": "refresh", "skystones": sky, "names": _names(rows), "presses": 0, "looks": 0}
    return _press(st, "refresh", r["refresh"], f"Refresh ({st.spent + REFRESH_COST} of {st.budget} skystones).",
                  keep=True)


def _press(st: ShopState, what: str, at, why: str, keep: bool = False) -> Step:
    """Click `at` for `what`. Pressing the same button again (its answer didn't come) counts towards PRESSES."""
    p = st.pending
    if not keep:
        if p["what"] == what:
            return _again(st, what, at, why)
        p.update(what=what, presses=0, looks=0)
    p["presses"] += 1
    p["looks"] = 0
    return Step("click", why, what, round(at[0]), round(at[1]))


def _again(st: ShopState, what: str, at, why: str) -> Step:
    """No answer yet to a click: wait LOOKS looks, then press again, up to PRESSES presses."""
    p = st.pending
    p["looks"] += 1
    if p["looks"] < LOOKS:
        return Step("wait", why)
    if p["presses"] >= PRESSES:
        return Step("stop", f"Pressed {what.replace('-', ' ')} {p['presses']} times without an answer. Stopped.")
    p["presses"] += 1
    p["looks"] = 0
    return Step("click", why + " Pressing again.", what, round(at[0]), round(at[1]))


def _waited(st: ShopState, why: str) -> Step:
    p = st.pending
    p["looks"] += 1
    return Step("wait", "Waiting for the shop…") if p["looks"] < LOOKS else Step("stop", why)


def _scroll(st: ShopState, notches: int, what: str, why: str) -> Step:
    st.scrolls += 1
    if st.scrolls > MAX_SCROLLS:
        return Step("stop", "Scrolling doesn't move the shop's list. Stopped.")
    return Step("scroll", why, what, notches=notches)


# --- getting to the shop from any screen, the game closed included (phase 4) ---
# Screens known from Henwei's captures (2026-12-24, Steam client): the title screen ("Tap to Start"), the
# daily check-in reward (its blue "Confirm"), login popups with "✕ Tap to close" under them (buffs, pack
# offers: their middle can hold a real-money price, so only that line is tapped), and the lobby (menu
# button top right; "Secret Shop" in its left column). STOVE's own ad windows on top are closed by the
# run (`close_popups`), never clicked. Anything else: Esc, the game's back button (closes popups, goes
# back towards the lobby); on the lobby and the title screen Esc brings up the quit question, which is
# cancelled. Only a screen without any text after that is tapped in the middle (a lobby that hides its
# buttons). Unknown dialogs stop the run.
LOBBY_LEFT_X = 300  # the lobby's left column of buttons (Sanctuary, Milestone, Secret Shop, …) lies left of this
WAKE_AT = (746, 420)  # the middle (navigate.WAKE_AT: tapping a quiet lobby there is fine, the user)
OPEN_TIMEOUT = 300.0  # seconds from the start (or the game's window) to the Secret Shop
GAME_START_TIMEOUT = 120.0  # seconds for the game's window after starting it
ESC_AFTER = 4.0  # seconds an unknown screen stays before Esc (loading screens pass by themselves)
WAY_PAUSE = 0.5
BLACK = 5  # mean brightness: a black picture is the game loading
MAX_CANCELS = 6  # quit questions cancelled before giving up
MAX_SAME = 3  # looks at a lobby without a readable Secret Shop button
STOVE_OPEN = 2.0  # seconds an ad stays before its ✕ is pressed (by hand 1 s was fine)
MAX_STOVE = 10  # times STOVE windows are closed in one run before giving up (one that won't close)
MAX_TAPS = 15  # taps on known screens (title, check-in, popups) before giving up
LOBBY_SETTLE = 3.0  # seconds a lobby is on screen before the first click: STOVE's ad opens ~1 s after it
SHOP_CLICKS = 24  # clicks (SHOP_WAIT apart, 2 minutes): the lobby can ignore them for a while (live 2026-12-24)
SHOP_WAIT = 5.0  # seconds the shop gets to open before the button is clicked again (2.5 s live)
GEAR_WAIT = 60.0  # seconds an equip run waits for the gear load after the login (it comes ~20 s after the lobby)
TAPS = (("taptostart", "title", "Tap to Start."), ("taptoclose", "close-popup", "Close the popup (Tap to close)."))


@dataclass
class Way:
    started: float | None = None
    since: float | None = None  # the last click, key or known screen: unknown screens wait ESC_AFTER from it
    arrived: bool = False
    quit_seen: bool = False  # the last Esc brought only the quit question: nothing lies over the screen
    cancels: int = 0
    shop_clicks: int = 0
    lobby: float | None = None  # the lobby is clicked from this moment on
    unread: int = 0  # looks at a lobby without a readable Secret Shop button
    taps: int = 0


def _phrase(lines, key: str, alike: float = 0.8, left: float = 0, right: float = float("inf")):
    """The middle of the words that read most like `key` (letters only; OCR misreads some), or None. Only
    those words' own boxes: a line can run on into other text."""
    best, at = alike, None
    for line in lines:
        read = [w for w in line.words if shop._letters(w.text)]  # a price or an icon next to it doesn't count
        for i in range(len(read)):
            for j in range(i + 1, len(read) + 1):
                words = read[i:j]
                x0, x1 = min(w.x for w in words), max(w.x + w.w for w in words)
                like = difflib.SequenceMatcher(None, shop._letters("".join(w.text for w in words)), key).ratio()
                if like >= best and (at is None or like > best) and left <= (x0 + x1) / 2 < right:
                    best, at = like, [round((x0 + x1) / 2), round(sum(w.y + w.h / 2 for w in words) / len(words))]
    return at


def read_way(img, reading: dict) -> dict:
    """One OCR of the whole picture: a known screen's spot to tap (`tap`, `what`, `why`), the lobby (its
    menu button, never with a "<" title or a slot tab) and its Secret Shop button, or a picture without
    any text (`quiet`)."""
    from e7ge.reader import navigate, ocr
    h, w = img.shape[:2]
    sc = gearlist._Scale(w, h)
    if img.mean() < BLACK:
        return {"lobby": False, "shopAt": None, "tap": None, "loading": True}
    lines = ocr.read_level(img, scales=(max(1.0, 1.5 / sc.s), 1.0, 2.0))  # a tap goes where it read
    out = {"lobby": False, "shopAt": None, "tap": None, "what": None, "why": None, "quiet": lines == []}
    lines = lines or []
    if _phrase(lines, "verifyingpatchversion"):  # before the title's "Tap to Start" (live 2026-12-24)
        return {**out, "loading": True}
    for key, what, why in TAPS:
        if at := _phrase(lines, key):
            return {**out, "tap": at, "what": what, "why": why}
    if _phrase(lines, "repairresources"):  # the title screen, its "Tap to Start" not read this time: look again
        return {**out, "loading": True}
    # never "Confirm purchase" or a price next to it
    confirm = [line for line in lines if "".join(c for c in line.text.lower() if c.isalnum()) == "confirm"]
    if _phrase(lines, "checkinreward") and (at := _phrase(confirm, "confirm", left=w / 2)):
        return {**out, "tap": at, "what": "check-in", "why": "Confirm the check-in reward."}
    # OCR reads the label as "Sécrgt Shop" too (live 2026-12-24)
    out["lobby"] = (navigate.menu_icon(img, sc) == "menu" and not (reading.get("title") or "").lstrip().startswith("<")
                    and gearlist._active_tab(img, sc) is None)
    if out["lobby"]:
        out["shopAt"] = _phrase(lines, "secretshop", 0.7, right=sc(LOBBY_LEFT_X))
    return out


def way_step(r: dict, way: Way, now: float) -> Step | None:
    """The next step towards the Secret Shop, or None once it's on screen (then `shop_step` goes on)."""
    if r.get("isShop") and not r.get("dialog"):
        way.arrived = True
        return None
    if way.started is None:
        way.started = way.since = now
    if now - way.started > OPEN_TIMEOUT:
        return Step("stop", f"Couldn't find the way within {OPEN_TIMEOUT / 60:.0f} minutes. Open the game's lobby, "
                            "then start again.")
    sc = gearlist._Scale(r["width"], r["height"])
    d = r.get("dialog")
    if d:
        way.since = now
        if d["kind"] != "buy" and "quit" in (d.get("text") or ""):
            way.cancels += 1
            if way.cancels > MAX_CANCELS:
                return Step("stop", "The app doesn't know this screen, and Esc only brings up the game's quit "
                                    "question. Stopped.")
            way.quit_seen = True
            return Step("click", "Cancel the game's quit question.", "cancel-quit", round(d["cancel"][0]),
                        round(d["cancel"][1]))
        return Step("stop", "A dialog the app doesn't know is on screen: stopped without touching it.")
    w = r.get("way") or {}
    if not w.get("lobby"):
        way.lobby = None  # it settles again when it comes back
    way.quit_seen = way.quit_seen and bool(w.get("quiet")) and not w.get("lobby")
    if w.get("loading"):
        way.since = now
        return Step("wait", "The game is loading…")
    if w.get("tap"):
        way.since = now
        way.taps += 1
        if way.taps > MAX_TAPS:
            return Step("stop", f"Tapped through {MAX_TAPS} title, check-in and popup screens without reaching the "
                                "lobby. Stopped.")
        return Step("click", w["why"], w["what"], *w["tap"])
    if w.get("lobby"):
        way.since = now
        if way.lobby is None:
            way.lobby = now + LOBBY_SETTLE
        if now < way.lobby:
            return Step("wait", "In the lobby…")
        if w.get("shopAt"):
            way.lobby, way.unread = now + SHOP_WAIT, 0
            way.shop_clicks += 1
            if way.shop_clicks > SHOP_CLICKS:
                return Step("stop", f"Clicked the lobby's Secret Shop button {SHOP_CLICKS} times, but the shop "
                                    "didn't open. If the game ignores your clicks too, restart it.")
            return Step("click", "Open the Secret Shop.", "shop-button", *w["shopAt"])
        way.unread += 1
        if way.unread > MAX_SAME:
            return Step("stop", "The lobby shows no Secret Shop button the app can read. Stopped.")
        if way.unread == 1:  # OCR misses the label now and then (live 2026-12-24)
            return Step("wait", "In the lobby. Looking for the Secret Shop button…")
        # a popup may cover the button: Esc, never a tap that could land on it
        return Step("key", "Press Esc: something may cover the lobby's Secret Shop button.", "esc")
    # Nothing to read and Esc found nothing over it: a lobby that hides its buttons. A popup always has text,
    # and a tap in its middle could land on a real-money price, so any text means no tap.
    if way.quit_seen and w.get("quiet"):
        way.quit_seen, way.since = False, now
        return Step("click", "Tap the lobby so it shows its buttons.", "wake", sc(WAKE_AT[0]), sc(WAKE_AT[1]))
    if now - way.since < ESC_AFTER:
        return Step("wait", "Finding the way…")
    way.since = now
    return Step("key", "Press Esc to close what's on screen.", "esc")


def click_kind(step: Step) -> str:
    """The chibi's move: a row's Buy is picked, Refresh pressed, a dialog's button slammed (chibi.impact.BODY)."""
    return {"buy": "item", "refresh": "go", "shop-button": "menu", "wake": "tap", "title": "tap",
            "close-popup": "tap", "check-in": "button", "back": "back"}.get(step.what, "dialog")


class Stop(Exception):
    """The run ends here; the message says why."""


class ShopRun:
    """Runs the shop loop in a thread (live only: it always clicks). Stop/resume like `equip.Equipper`."""

    def __init__(self, want, budget: int, inp, grab=None, read=None, save_dir=None, helper=None,
                 clock=time.monotonic, sleep=time.sleep, history=None, game=None, start_game=None, fit=None,
                 read_way=read_way, close_popups=None, stop=None):
        from e7ge import screen
        self.st = ShopState(set(want), int(budget))
        # From any screen (phase 4): `game` (screen.GameProcess) is started with `start_game()` when it's
        # closed, then `fit()` sizes its window; None: the shop must already be open (phase 3).
        self._game, self._start_game, self._fit, self._read_way = game, start_game, fit, read_way
        self._way = Way() if game is not None else None
        self._stove = 0  # times STOVE windows were closed
        self._close_popups = close_popups  # ("" / "x" / "close", handles) -> the open STOVE ads (screen.close_stove)
        self._inp, self.helper = inp, helper
        self._grab, self._read = grab or screen.capture, read or shop.read_shop
        self._save_dir, self._saved, self._rolling = save_dir, 0, []
        self._clock, self._sleep = clock, sleep
        self._history = history  # path of shop-history.jsonl (None: not kept)
        self._logged = ShopState(set(), 0)  # what the history already holds of this run
        self._lock = threading.Lock()
        self._stop = stop or threading.Event()
        self._thread = None
        self._frame = None
        self._seen_size = (gearlist.REF_W, gearlist.REF_H)
        self._state = {"running": False, "state": "starting", "message": None, "log": [], "seq": 0,
                       "error": None, "stoppedBy": None}

    # --- thread and status ---
    def start(self) -> None:
        self._stop.clear()
        self._update(running=True)  # before the thread opens the chibi: the page stops polling on running False
        self._thread = threading.Thread(target=self.run, name="e7ge-shop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        stop = getattr(self._inp, "stop", None)
        if stop is not None:
            stop("page")

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def stopping(self) -> bool:
        return self.running and self._stop.is_set()

    @property
    def resumable(self) -> bool:
        with self._lock:
            st = dict(self._state)
        return bool(self.st.budget) and not self.running and st["state"] == "stopped" and st["stoppedBy"] in RESUMABLE

    def resume(self) -> None:
        if self.running:
            raise ValueError("The run is still going.")
        if not self.resumable:
            raise ValueError("This run can't be resumed: it finished, or a check stopped it. Start it again.")
        self._inp.reset()
        if self.st.pending:
            self.st.pending.update(looks=0, presses=0)
        self.st.unknown = 0
        self.st.skystones = None  # may have changed since: read again before it's shown or written down
        if self._way is not None:
            self._way = Way(arrived=self._way.arrived)
        self._stove = 0
        self._update(state="starting", message="Resuming…", stoppedBy=None, error=None)
        self.start()

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state)
            out["log"] = list(out["log"][-40:])
            out.update(self.st.summary())
            out["canResume"] = (bool(self.st.budget) and out["state"] == "stopped" and out["stoppedBy"] in RESUMABLE
                                and not self.running)
            return out

    def frame(self) -> bytes | None:
        with self._lock:
            return self._frame

    def _update(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)
            self._state["seq"] += 1

    # --- the loop ---
    def _mood(self, name: str) -> None:
        if self.helper is not None:
            self.helper.mood(name)

    def run(self) -> None:
        if self.helper is None:
            return self._run()
        with self.helper.session():
            self._run()

    def _run(self) -> None:
        self._update(running=True, state="running")
        try:
            self._open_game()
            self._wait_for_game()
            self._inp.begin()
            while True:
                try:
                    if self._clear_stove():
                        continue
                    step = self._look()
                    if step.kind not in ("finish", "stop"):
                        if self._clear_stove():
                            continue  # it opened since that look: look again before acting
                        self._act(step)
                        continue
                except Exception as e:  # noqa: BLE001
                    if getattr(e, "reason", "") == "not_in_front" and self._clear_stove(tries=10):
                        continue
                    raise
                if step.kind == "finish":
                    self._update(state="finished", message=step.why)
                    self._mood("cheer")
                    return
                raise Stop(step.why)
        except Stop as e:
            by = "user" if self._stop.is_set() else "check"
            self._update(state="stopped", message=str(e), stoppedBy=by)
            if by == "check":
                self._mood("confused")
        except Exception as e:  # noqa: BLE001  the input layer's Stopped (F12, mouse, game not in front) too
            name = type(e).__name__
            by = "error"
            if name == "Stopped":
                by = "game" if getattr(e, "reason", "") in ("not_in_front", "window_gone") else "user"
            self._update(state="stopped", message=str(e) if name == "Stopped" else "Stopped by an error.",
                         error=None if name == "Stopped" else f"{name}: {e}", stoppedBy=by)
            if by == "error":
                self._mood("confused")
        finally:
            self._write_history()
            self._log_line({"t": round(self._clock(), 2), "end": {
                k: self._state[k] for k in ("state", "stoppedBy", "message", "error")}})
            self._update(running=False)

    def _open_game(self) -> None:
        if self._game is None or self._game.running():
            return
        if self._start_game is None:
            raise Stop("Epic Seven isn't open.")
        self._update(state="running", message="Starting Epic Seven…")
        # a resumed run whose game closed starts over from the title screen, with nothing pending
        self._way = Way()
        self.st.pending, self.st.topped, self.st.scrolls, self.st.unknown = None, False, 0, 0
        self._start_game()
        started = self._clock()
        while not self._game.running():
            self._check_page()
            if self._clock() - started > GAME_START_TIMEOUT:
                raise Stop(f"Epic Seven didn't open within {GAME_START_TIMEOUT:.0f} seconds.")
            self._sleep(0.5)
        self._sleep(2)  # the window settles before it's moved
        self._game.to_front()
        if self._fit is not None:
            started = self._clock()
            while self._fit() is None and self._clock() - started < START_TIMEOUT:  # not visible yet
                self._check_page()
                self._sleep(0.5)

    def _clear_stove(self, tries: int = 1) -> bool:
        """Close STOVE's ad windows over the game (never clicked), then take the game and the mouse back.
        False: none was open. They take the front as they open, so losing the front to one isn't a stop."""
        for k in range(tries):
            if k:
                self._check_page()
                self._sleep(0.2)
            if self._close_ads():
                break
        else:
            return False
        self._wait_for_game()
        self._inp.begin()
        if self.st.pending:  # the click it waits for may have been lost: like a resume
            self.st.pending.update(looks=0, presses=0)
        if self._way is not None:  # so may the last tap: its counts start again (MAX_STOVE bounds that)
            self._way = Way(self._way.started, self._clock(), self._way.arrived)
        return True

    def _close_ads(self) -> bool:
        """Let an open STOVE ad finish opening, close it and bring the game to the front. False: none is open."""
        if self._close_popups is None or not self._close_popups(""):
            return False
        self._stove += 1
        if self._stove > MAX_STOVE:
            raise Stop("A STOVE window over the game doesn't close. Close it yourself, then start again.")
        self._update(message="Closing a STOVE window over the game…")
        self._wait_for_ad(STOVE_OPEN)
        pressed = self._close_popups("x")
        self._wait_for_ad(1.0)
        if left := set(pressed) & set(self._close_popups("")):  # a new ad meanwhile gets its own turn
            self._close_popups("close", left)
            with self._lock:  # for the log: the lobby may ignore clicks after this
                self._state["log"].append({"kind": "stove", "why": "The ad's ✕ did nothing: closed its window.",
                                           "t": round(self._clock(), 2)})
            self._wait_for_ad(1.0)
        if self._game is not None:
            self._game.to_front()
        self._inp.forget_front()
        return True

    def _wait_for_ad(self, seconds: float) -> None:
        end = self._clock() + seconds
        while self._clock() < end:
            self._check_page()
            self._inp.forget_front()  # the ad has the front; F12 and the mouse still stop (no reset() here)
            self._sleep(0.1)

    def _wait_for_game(self) -> None:
        started, asked = self._clock(), False
        while True:
            self._check_page()
            try:
                self._inp.check()
                self._update(state="running", message="Hands off the mouse: starting…")
                self._wait(HANDS_OFF)
                return
            except Exception as e:
                if type(e).__name__ != "Stopped" or getattr(e, "reason", "") != "not_in_front":
                    raise
                self._inp.forget_front()  # latched: look again
                if self._close_ads():  # a STOVE window (another one) had the front
                    started, asked = self._clock(), False
            if self._clock() - started > START_TIMEOUT:
                raise Stop(f"The game window wasn't brought to the front within {START_TIMEOUT:.0f} seconds.")
            if not asked and self._game is not None:
                self._game.to_front()  # nobody may be at the PC to click on it (the phone page)
            if not asked and self._clock() - started > ASK_AFTER:
                asked = True
                self._inp.reset()  # the user's turn: their mouse mustn't stop the run
                self._update(state="your turn", message="Click on the game window to start.")
            self._sleep(0.2)

    def _check_page(self) -> None:
        if self._stop.is_set():
            raise Stop("Stopped from the page.")

    def _wait(self, seconds: float) -> None:
        end = self._clock() + seconds
        while True:
            self._check_page()
            self._inp.check()
            left = end - self._clock()
            if left <= 0:
                return
            self._sleep(min(0.05, left))

    def _look(self) -> Step:
        """Capture once the picture holds still, read it, decide."""
        from e7ge.reader import assist, watch
        self._mood("idle")
        last, started = None, self._clock()
        while True:
            self._check_page()
            self._inp.check()
            try:
                w, h, pixels = self._grab()
            except Exception as e:  # noqa: BLE001  the window may show nothing yet while the game starts
                if self._way is None or self._way.arrived or type(e).__name__ != "ScreenError":
                    raise
                if self._way.started is None:
                    self._way.started = self._way.since = self._clock()
                if self._clock() - self._way.started > OPEN_TIMEOUT:
                    raise Stop(f"The game showed no picture for {OPEN_TIMEOUT / 60:.0f} minutes: {e}") from e
                self._wait(WAY_PAUSE)
                continue
            img = assist.to_bgr(w, h, pixels)
            sig = watch.signature(img, (0, 0, gearlist.REF_W, gearlist.REF_H), gearlist._Scale(w, h))
            if watch.same(sig, last) or self._clock() - started > SETTLE_TIMEOUT:
                break
            last = sig
            self._wait(0.1)
        still = getattr(self.helper, "still", None)
        if still is not None:
            still()
        self._seen_size = (w, h)
        reading = self._read(img)
        step = self._decide(img, reading)
        self._update(message=step.why)
        with self._lock:
            if step.kind != "wait" or not self._state["log"] or self._state["log"][-1]["why"] != step.why:
                self._state["log"].append({**step.as_dict(), "t": round(self._clock(), 2)})
        self._show(img, step)
        self._keep(img, reading, step)
        return step

    def _decide(self, img, reading: dict) -> Step:
        step = None
        if self._way is not None and not self._way.arrived:
            if not reading.get("isShop") and not reading.get("dialog"):
                reading["way"] = self._read_way(img, reading)
            step = way_step(reading, self._way, self._clock())
        return step or shop_step(reading, self.st)

    def _act(self, step: Step) -> None:
        if step.kind == "click":
            self._inp.click(step.x, step.y, click_kind(step))
        elif step.kind == "scroll":
            sc = gearlist._Scale(*self._seen_size)
            self._inp.scroll(sc(SCROLL_AT[0]), sc(SCROLL_AT[1]), step.notches)
        elif step.kind == "key":
            self._inp.key(step.what)
        self._wait(SETTLE if self._way is None or self._way.arrived else WAY_PAUSE)

    def _keep(self, img, reading: dict, step: Step) -> None:
        """The picture (the latest KEEP_FRAMES kept) and the decision (every one, in log.jsonl)."""
        if self._save_dir is None:
            return
        try:
            import cv2
            self._save_dir.mkdir(parents=True, exist_ok=True)
            self._saved += 1
            name = f"frame-{self._saved:04d}.png"
            cv2.imwrite(str(self._save_dir / name), img)
            if not step.what.endswith("buy"):
                self._rolling.append(name)
                if len(self._rolling) > KEEP_FRAMES:
                    (self._save_dir / self._rolling.pop(0)).unlink(missing_ok=True)
            read = {k: reading.get(k) for k in ("isShop", "title", "gold", "skystones", "dialog", "way")}
            read["rows"] = [{k: r.get(k) for k in ("y", "name", "price", "sold", "wanted")} for r in reading.get("rows") or []]
            line = {"frame": name, "t": round(self._clock(), 2), "step": step.as_dict(), "read": read}
            self._log_line(line)
        except Exception:  # noqa: BLE001  saving must never stop a run
            pass

    def _log_line(self, line: dict) -> None:
        if self._save_dir is None:
            return
        try:
            self._save_dir.mkdir(parents=True, exist_ok=True)
            with open(self._save_dir / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        except OSError:
            pass

    def _show(self, img, step: Step) -> None:
        try:
            import cv2

            from e7ge.reader import watch
            out = img.copy()
            if step.x is not None:
                r = max(8, round(img.shape[1] / 60))
                cv2.circle(out, (step.x, step.y), r, (0, 160, 255), max(2, r // 4))
            frame = watch._jpeg(out)
        except ImportError:
            frame = None
        with self._lock:
            self._frame = frame

    def _write_history(self) -> None:
        """Append what this run spent and bought since the last line (a resumed run adds its own line), and the
        skystones left ("have")."""
        if self._history is None:
            return
        st, old = self.st, self._logged
        line = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "refreshes": st.refreshes - old.refreshes,
                "skystones": st.spent - old.spent, "gold": st.gold_spent - old.gold_spent,
                "bought": {k: n - old.bought.get(k, 0) for k, n in st.bought.items() if n - old.bought.get(k, 0)},
                "have": st.skystones}
        if not (line["refreshes"] or line["gold"] or st.skystones is not None):
            return
        try:
            with open(self._history, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
            self._logged = ShopState(set(), 0, spent=st.spent, refreshes=st.refreshes, gold_spent=st.gold_spent,
                                     bought=dict(st.bought))
        except OSError:
            pass


class OpenGame(ShopRun):
    """The same way in for an equip run started from the phone: starts a closed game and gets past the title,
    popups and STOVE's ads, up to a screen `navigate.Fleet` finds its way from (the settled lobby, its menu, the
    hero screen or Manage Equipment). `Fleet` runs it in its own thread (`stop`: the fleet's own event).
    `loading()`: "capturing" / "decoding" while the app still reads the gear the game sent at login; the run waits
    for it, because that load would overwrite the equips already recorded in the scan."""

    def __init__(self, inp, loading=None, read_nav=None, **kw):
        super().__init__((), 0, inp, **kw)
        from e7ge.reader import navigate
        self._loading, self._loading_since = loading, None
        # Manage Equipment itself is read by the fleet
        self._read_nav = read_nav or (lambda img: navigate.read_nav(img, lambda _: None))
        self._backs, self._back_at = 0, None

    def _mood(self, name: str) -> None:
        if name != "cheer":  # nothing is equipped yet
            super()._mood(name)

    def _decide(self, img, reading: dict) -> Step:
        from e7ge.reader.navigate import BACK_AT
        now, kind = self._clock(), self._read_nav(img).kind
        if kind == "gear_list":  # a dialog on it is the fleet's to judge
            return self._ready(now)
        if not reading.get("dialog"):
            if reading.get("isShop"):  # where a shop run leaves the game
                if self._back_at is not None and now - self._back_at < SHOP_WAIT:
                    return Step("wait", "Leaving the Secret Shop…")
                self._backs, self._back_at = self._backs + 1, now
                if self._backs > MAX_SAME:
                    return Step("stop", "The Secret Shop doesn't close. Open the lobby, then start again.")
                sc = gearlist._Scale(reading["width"], reading["height"])
                return Step("click", "Leave the Secret Shop.", "back", sc(BACK_AT[0]), sc(BACK_AT[1]))
            w = reading["way"] = self._read_way(img, reading)
            if kind in ("hero", "menu") and not w.get("tap") and not w.get("loading"):
                return self._ready(now)
        step = way_step(reading, self._way, now)
        if step.what != "shop-button":
            return step
        self._way = Way(now, now, lobby=now)  # settled, nothing over it: far enough, and a gear wait uses up no limits
        return self._ready(now)

    def _ready(self, now: float) -> Step:
        if self._loading is not None and (state := self._loading()):
            if self._loading_since is None or state == "decoding":  # it's on its way (the decoder has its own timeout)
                self._loading_since = now
            if now - self._loading_since < GEAR_WAIT:
                return Step("wait", "Reading your gear from the game…")
        return Step("finish", "The game is ready.")


def history_totals(path) -> dict:
    """All shop runs added up, with what the drop rates would give for that many refreshes, and the skystones
    last seen (`have`, at `haveAt`)."""
    out = {"runs": 0, "refreshes": 0, "skystones": 0, "gold": 0, "bought": {}, "have": None, "haveAt": None}
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for text in lines:
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if line.get("have") is not None:
            out["have"], out["haveAt"] = line["have"], line.get("at")
        out["runs"] += bool(line.get("refreshes") or line.get("gold"))  # a check of the skystones isn't one
        for k in ("refreshes", "skystones", "gold"):
            out[k] += int(line.get(k) or 0)
        for k, n in (line.get("bought") or {}).items():
            out["bought"][k] = out["bought"].get(k, 0) + int(n)
    out["expected"] = {k: round(out["refreshes"] * rate, 1) for k, rate in EXPECTED.items()}
    return out
