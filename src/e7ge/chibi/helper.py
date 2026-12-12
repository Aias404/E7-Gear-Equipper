"""The chibi in a run (chibi helper, phase 4): one object the input layer and the equip loops talk to.

`RunHelper` is the input layer's presenter (`go`, `active`) and what the loops call for moods (`mood`) and
for Guide me's pointing (`point`). It opens the overlay when a run starts (`session`) and closes it when the
run ends, after a last cheer or confused look has played (at most `LINGER` s). A several-heroes run and the
one-hero runs inside it share one helper: only the outermost session opens and closes it.

After a finished run (the last mood was a cheer, the arrow hidden), the chibi keeps cheering, over and
over, and the arrow stays hidden until the user moves the mouse or presses F12 (Henwei, 2026-12-09: "keep
her finished animation going until the mouse moved again"); then the arrow is back and the chibi goes.

The real arrow is hidden while the input layer has the mouse (`active(True)`, from `Input.begin`) and the
chibi is on screen (the overlay has drawn a frame and no drawing error came up; looked at again on every
step), and put back on any stop, on hand over, and when the session ends (`e7ge.cursor`).

If the overlay can't be made (not Windows, an old Windows, a broken pack), the run goes on without the
chibi and with the arrow: `go` then returns 0 and nothing waits for it. Settings (`chibi` in settings.json):
`on` (off by default), `pack`, `size`, `speed`, `dashAt`, `impact` (click impacts, on by default:
`chibi.impact`).

Settings changed while a run goes reach it at once (`apply`; Henwei, 2026-12-11: a pack picked mid-run
only showed after the run was stopped): another pack or size swaps the figure where it stands, speed and
walk/dash distance count from the next step, Normal mouse closes the overlay and gives the arrow back,
Animated opens it. A run's helper is made even while the setting says Normal (`for_run`, `on` False), so
switching to Animated mid-run has a helper to turn on.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

LINGER = 3.0  # s: the longest the chibi stays after a run, to finish a confused look
HOLD_POLL = 0.03  # s between looks at the mouse while the chibi cheers after a finished run
HOLD_SLACK = 4  # px the mouse may move before it counts as the user taking it
HOLD_UNSEEN = 5  # looks in a row without the chibi on screen (game not in front, drawing error): arrow back
DEFAULT_DASH_AT = 1 / 3  # a pack without its own dashAt (pack.Pack)
DEFAULTS = {"on": False, "pack": "", "size": 1.0, "speed": 1.0, "dashAt": None, "impact": True}

_packs: dict = {}  # pack id -> Pack: frames made in one run are reused by the next
_packs_lock = threading.Lock()
_runs = 0  # runs opened so far, by any helper: a new run ends the last one's cheering (`RunHelper._hold`)
_runs_lock = threading.Lock()


def _run_count() -> int:
    return _runs


def _new_run() -> None:
    global _runs
    with _runs_lock:
        _runs += 1


def settings_of(settings: dict | None) -> dict:
    """The chibi settings, checked (bad values fall back to the defaults)."""
    raw = (settings or {}).get("chibi")
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    out["on"] = raw.get("on") is True
    out["impact"] = raw.get("impact") is not False
    if isinstance(raw.get("pack"), str):
        out["pack"] = raw["pack"][:40]
    for key, low, high in (("size", 0.25, 3.0), ("speed", 0.25, 4.0), ("dashAt", 0.05, 1.0)):
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high:
            out[key] = float(v)
    return out


def update_settings(settings: dict, body: dict) -> dict:
    """Merge `body` (from the page) into settings["chibi"]; unknown keys are ignored."""
    if not isinstance(body, dict):
        raise ValueError("chibi must be an object")
    current = settings_of(settings)
    for key in DEFAULTS:
        if key in body:
            current[key] = body[key]
    settings["chibi"] = settings_of({"chibi": current})
    return settings["chibi"]


def figure(settings: dict | None, found: list | None = None) -> dict:
    """Which figure an animated run shows, for the page: `{name, builtin, problem, dashAt}` (problem: why the
    chosen pack isn't used, the built-in figure shows instead; dashAt: the figure's own walk/dash cut-off, used
    while the setting is None). Reads only pack.json files, never the pictures; a pack whose pictures are
    broken shows as fine here and falls back when a run starts. `found`: `pack.available()`, if already read."""
    from . import pack as packs

    def own_dash_at(folder) -> float:
        try:
            return float(packs._read_info(packs.root_of(folder)).get("dashAt", DEFAULT_DASH_AT))
        except (packs.PackError, OSError, TypeError, ValueError):
            return DEFAULT_DASH_AT

    ident = settings_of(settings)["pack"]
    found = packs.available() if found is None else found
    builtin = {"name": found[0]["name"], "builtin": True, "problem": None, "dashAt": own_dash_at(packs.BUILTIN)}
    if packs.is_builtin(ident):  # also the old placeholder's id
        return builtin
    # the same test as pack.load: a folder whose name isn't a pack id is never used
    if packs.is_ident(ident):
        for p in found:
            if p["id"] == ident:
                if p["error"]:
                    return {**builtin, "problem": f"The chibi pack \"{ident}\" can't be used: {p['error']}."}
                return {"name": p["name"], "builtin": False, "problem": None,
                        "dashAt": own_dash_at(packs.packs_dir() / ident)}
    return {**builtin, "problem": f"The chibi pack \"{ident}\" isn't installed."}


def _pack(ident: str):
    """(pack, problem), loaded once per app start (a pack changed on disk is read again)."""
    from . import pack as packs

    with _packs_lock:
        folder = packs.BUILTIN if packs.is_builtin(ident) or not packs.is_ident(ident) else packs.packs_dir() / ident
        try:
            stamp = (packs.root_of(folder) / "pack.json").stat().st_mtime
        except (OSError, packs.PackError):
            stamp = None
        got = _packs.get(ident)
        if got is not None and got[0] == stamp:
            return got[1], None
        chosen, problem = packs.load(ident or None)
        if problem is None:
            _packs[ident] = (stamp, chosen)
        return chosen, problem


def make_player(chosen, cfg: dict, width: int, height: int, clock=time.monotonic):
    """The chibi's player for these settings (`settings_of`) and this pack."""
    from .player import Player

    return Player(chosen, clock=clock, width=width, height=height, size=cfg["size"], speed=cfg["speed"],
                  dash_at=cfg["dashAt"], impact=cfg.get("impact", True))


def overlay_maker(cfg: dict):
    """A function that makes and starts the chibi's overlay window for these settings (Windows only)."""

    def make():
        from e7ge import overlay, screen

        from .player import BASE_WIDTH, ChibiScene

        chosen, problem = _pack(cfg.get("pack") or "")
        try:
            w, h = screen.window_size()
        except Exception:  # noqa: BLE001  the game isn't open yet: the overlay sets the size each frame
            w, h = BASE_WIDTH, 840
        ov = overlay.Overlay(scene=ChibiScene(make_player(chosen, cfg, w, h))).start()
        ov.pack_problem = problem
        return ov

    return make


def from_settings(settings: dict | None):
    """A RunHelper when the chibi is turned on, else None (the app's own one-off clicks)."""
    cfg = settings_of(settings)
    if not cfg["on"]:
        return None
    return for_run(settings)


def for_run(settings: dict | None):
    """The helper of an equip run: made whether the chibi is on or off, so the settings page can turn it on
    or off, or change its pack, size and speed, while the run goes (`RunHelper.apply`)."""
    cfg = settings_of(settings)
    return RunHelper(overlay_maker(cfg), pack=cfg["pack"], on=cfg["on"], cfg=cfg, remake=overlay_maker)


class RunHelper:
    """The chibi for one run. `make_overlay()` returns a started overlay (with `go`, `clear`, `close`,
    `status` and a `scene` with `mood` and `player`); it is called when the outermost session opens."""

    def __init__(self, make_overlay, pack: str = "", linger: float = LINGER, clock=time.monotonic,
                 cursor=None, later=None, mouse=None, f12=None, spawn=None, sleep=time.sleep,
                 on: bool = True, cfg: dict | None = None, remake=None, load=None, worker=None):
        from e7ge import cursor as system_cursor

        self._make, self.pack = make_overlay, pack
        # the settings (`settings_of`), and changes to them while the run goes (`apply`): `remake(cfg)` gives
        # a new `make_overlay` for them, `load(pack id)` the (pack, problem); `worker(fn)` runs fn on a thread
        self.on = bool(on)
        self.cfg = settings_of({"chibi": cfg}) if cfg is not None else None
        self._remake, self._load = remake, load or _pack
        self._worker = worker or (lambda fn: threading.Thread(target=fn, name="e7ge-chibi-apply",
                                                              daemon=True).start())
        self._pending = None  # the latest settings not applied yet (the sliders send one change after another)
        self._applying = False
        self._pending_lock = threading.Lock()
        self._last_go = None  # the last spot the input layer was about to act at (a figure swapped mid-trip)
        self.linger, self.clock = linger, clock
        self._cursor = cursor or system_cursor
        # how the overlay is closed after its last mood: a timer thread (tests run it at once)
        self._later = later or (lambda seconds, fn: threading.Timer(seconds, fn).start())
        # the cheer after a finished run: where the mouse is, F12, and the thread that watches them
        self._mouse = mouse or self._cursor.position
        self._f12 = f12 or self._cursor.f12_down
        self._spawn = spawn or (lambda fn: threading.Thread(target=fn, name="e7ge-chibi-cheer", daemon=True).start())
        self._sleep = sleep
        self._last_mood = None
        self.holding = False  # cheering after a finished run, until the mouse moves
        self._lock = threading.RLock()
        self._depth = 0
        self.overlay = None
        self._lingering = None  # the last run's overlay, still finishing its last mood
        self.error = None
        self.wanted = False  # the input layer has the mouse
        self.hidden = False  # the arrow is hidden by this helper right now
        self.opened = 0  # overlays made (one per run, and per resume)

    # -- the run --
    def open(self) -> None:
        with self._lock:
            self._depth += 1
            if self._depth > 1:
                return
            _new_run()  # another helper still cheering after its run stops now: this run has the mouse
            self.error = None
            self._last_mood = None
            try:
                self._cursor.restore_leftover()
            except Exception:  # noqa: BLE001
                pass
            old, self._lingering = self._lingering, None
            if old is not None:  # a resume right after a run: never two chibis at once
                old.close()
            if not self.on:  # Normal mouse: no chibi until the settings say Animated (`apply`)
                self.overlay = None
                return
            try:
                self.overlay = self._new_overlay()
                self.opened += 1
                self.error = getattr(self.overlay, "pack_problem", None)
            except Exception as e:  # noqa: BLE001  the run goes on without the chibi
                self.overlay, self.error = None, str(e) or repr(e)

    def close(self) -> None:
        with self._lock:
            if self._depth == 0:
                return
            self._depth -= 1
            if self._depth > 0:
                return
            ov = self.overlay
            start = None
            run = _run_count()
            if ov is not None and self._last_mood == "cheer" and self.hidden and self._seen():
                try:
                    start = self._mouse()
                except Exception:  # noqa: BLE001
                    start = None
            self.wanted = False
            if start is None:
                self._sync()  # the arrow back now
            self.overlay = None
            if ov is None:
                return
            self._lingering = ov
            if start is not None:  # a finished run: cheer on, arrow hidden, until the mouse moves
                self.holding = True
                self._cursor.keep(True, self)
        if start is not None:
            try:
                ov.scene.player.repeat("cheer")
            except Exception:  # noqa: BLE001
                pass
            try:
                self._spawn(lambda: self._hold(ov, start, run))
            except Exception:  # noqa: BLE001  no thread: no cheering on
                self._end_hold(ov)
            return
        busy = None
        try:
            busy = ov.scene.player.busy_until
        except AttributeError:
            pass
        wait = 0.0 if busy is None else min(self.linger, max(0.0, busy - self.clock()) + 0.3)
        if wait > 0:
            self._later(wait, lambda: self._closed(ov))
        else:
            self._closed(ov)

    def _hold(self, ov, start, run) -> None:
        """Until the mouse moves (or F12, a new run, the chibi gone from the screen), then the arrow back."""
        unseen = 0
        try:
            while True:
                self._sleep(HOLD_POLL)
                if self._depth > 0 or self.overlay is not None or _run_count() != run:
                    break  # a new run (this helper's or another's) takes over
                if not self.on:
                    break  # set to Normal mouse meanwhile
                # never a hidden arrow without the chibi to show for it: the game no longer in front (the
                # overlay hides then), the game closed, or drawing broke
                if getattr(ov, "error", None) or not getattr(ov, "shown", True):
                    unseen += 1
                    if unseen >= HOLD_UNSEEN:
                        break
                else:
                    unseen = 0
                pos = self._mouse()
                if pos is None or abs(pos[0] - start[0]) > HOLD_SLACK or abs(pos[1] - start[1]) > HOLD_SLACK:
                    break
                if self._f12():
                    break
        except Exception:  # noqa: BLE001  never keep the arrow hidden because of an error
            pass
        finally:
            self._end_hold(ov)

    def _end_hold(self, ov) -> None:
        with self._lock:
            self.holding = False
            self._cursor.keep(False, self)
            self._sync()  # the arrow back, unless a new session of this helper has the mouse again
        self._closed(ov)

    def _closed(self, ov) -> None:
        ov.close()
        with self._lock:
            if self._lingering is ov:
                self._lingering = None

    def _new_overlay(self):
        make = self._remake(self.cfg) if self._remake is not None and self.cfg is not None else self._make
        return make()

    # -- settings changed while the run goes --
    def apply(self, cfg: dict) -> None:
        """New chibi settings (`settings_of`), from the settings page. Applied on a thread of its own (a pack
        read for the first time takes a moment), the latest one wins."""
        cfg = settings_of({"chibi": cfg})
        with self._pending_lock:
            self._pending = cfg
            if self._applying:
                return
            self._applying = True
        try:
            self._worker(self._apply_pending)
        except Exception:  # noqa: BLE001  no thread: the next run reads the settings anyway
            with self._pending_lock:
                self._applying = False

    def _apply_pending(self) -> None:
        while True:
            with self._pending_lock:
                cfg, self._pending = self._pending, None
                if cfg is None:
                    self._applying = False
                    return
            try:
                self._apply_now(cfg)
            except Exception as e:  # noqa: BLE001  never stops a run
                self.error = str(e) or repr(e)

    def _apply_now(self, cfg: dict) -> None:
        with self._lock:
            self.cfg, self.on, self.pack = cfg, cfg["on"], cfg["pack"]
            live = self._depth > 0
            # the run's chibi, or the one cheering after a finished run
            ov = self.overlay if live else (self._lingering if self.holding else None)
        if not cfg["on"]:  # Normal mouse: the chibi goes, the arrow comes back (a cheer: `_hold` ends it)
            self.error = None
            if live and ov is not None:
                with self._lock:
                    if self.overlay is ov:
                        self.overlay = None
                    self._sync()
                ov.close()
            return
        if ov is not None:
            self._restyle(ov, cfg)
            return
        if not live:
            return  # the next run reads the settings
        try:
            made = self._new_overlay()  # outside the lock: the run's steps go on meanwhile
        except Exception as e:  # noqa: BLE001  the run goes on without the chibi
            self.error = str(e) or repr(e)
            return
        with self._lock:
            if self._depth > 0 and self.overlay is None and self.on:
                self.overlay, made = made, None
                self.opened += 1
                self._last_mood = None
                self.error = getattr(self.overlay, "pack_problem", None)
                self._sync()
        if made is not None:  # the run ended, or Normal again, meanwhile
            made.close()

    def _restyle(self, ov, cfg: dict) -> None:
        """Another pack or size: a new figure where the old one stands; speed, dash distance and impacts: from the
        next step on."""
        scene = getattr(ov, "scene", None)
        old = getattr(scene, "player", None)
        if old is None or not hasattr(old, "pack") or not hasattr(scene, "use"):
            return
        chosen, problem = self._load(cfg["pack"])
        # a fallback (the built-in figure, with the reason) isn't cached, but it never changes
        same = chosen is old.pack or (problem is not None and chosen.id == old.pack.id)
        if same and abs(old.size - max(0.25, cfg["size"])) < 1e-9:
            old.retime(cfg["speed"], cfg["dashAt"], cfg.get("impact", True))
        else:
            new = make_player(chosen, cfg, old.width, old.height, clock=old.clock)
            tip = old.tip()
            if tip is not None:
                new.place(*tip)
            busy = old.busy_until
            if self.holding:
                new.repeat("cheer")
            elif self._last_go is None and self._last_mood in ("cheer", "confused", "think") and busy is not None \
                    and busy > old.clock():
                new.mood(self._last_mood)
            elif self._last_go is not None and busy is not None and busy > old.clock():
                new.go(*self._last_go)  # mid-trip or mid-click: the new figure goes on to the same spot
            scene.use(new, getattr(ov, "_stop", None))
        self.error = problem

    @contextmanager
    def session(self):
        self.open()
        try:
            yield self
        finally:
            self.close()

    # -- the presenter (inputs.Input) --
    def go(self, x, y, kind: str = "move") -> float:
        ov = self.overlay
        if ov is None:
            return 0.0
        self._last_mood = None
        self._last_go = (x, y, kind)
        delay = float(ov.go(x, y, kind) or 0.0)
        self._sync()
        return delay

    def active(self, on: bool, at=None) -> None:
        """The input layer has the mouse (on) or not. The arrow is hidden only while the chibi can be seen.
        `at`: where the arrow was (game pixels), so a chibi not on screen yet appears there and walks off
        (the middle of the game when the arrow wasn't over it)."""
        with self._lock:
            self.wanted = bool(on)
            if on and self.overlay is not None:
                try:
                    player = self.overlay.scene.player
                    if player.pose() is None:  # not on screen yet (later: it's where the last click was)
                        player.place(*(at if at is not None else (player.width / 2, player.height * 0.6)))
                except Exception:  # noqa: BLE001
                    pass
            self._sync()

    def _seen(self) -> bool:
        """The chibi is really on screen: the overlay drew a frame, and no drawing error came up."""
        ov = self.overlay
        return ov is not None and (getattr(ov, "frames", 0) or 0) > 0 and not getattr(ov, "error", None)

    def _sync(self) -> None:
        """Hide the arrow while the input layer has the mouse and the chibi can be seen; else show it."""
        with self._lock:
            want = self.wanted and self._seen()
            if want and not self.hidden:
                self.hidden = bool(self._cursor.hide(self))
            elif not want and self.hidden:
                self._cursor.restore(self)
                self.hidden = False

    # -- the loops --
    def mood(self, name: str) -> None:
        ov = self.overlay
        if ov is None:
            return
        try:
            if name in ("cheer", "confused") and self._last_mood == name:
                return  # asked again with nothing in between (a hero's end, then the run's): play it once
            self._last_mood = name
            if name != "idle":
                self._last_go = None  # a figure swapped now plays the mood, not the last click again
            ov.scene.mood(name)
            self._sync()
        except Exception:  # noqa: BLE001  never stops a run
            pass

    def still(self) -> None:
        """The screen has stopped moving (the loops' looks): a scroll's pull pauses until the next step."""
        ov = self.overlay
        if ov is None:
            return
        try:
            ov.scene.pause_scroll()
        except Exception:  # noqa: BLE001  never stops a run
            pass

    def point(self, x, y) -> None:
        """Guide me: walk to the spot and point at it (nothing is clicked)."""
        try:
            self.go(x, y, "point")
        except Exception:  # noqa: BLE001
            pass

    def status(self) -> dict:
        ov = self.overlay
        out = {"on": self.on, "shown": ov is not None, "error": self.error, "arrowHidden": self.hidden,
               "cheering": self.holding}
        if ov is not None:
            try:
                st = ov.status()
                out.update(frames=st.get("frames"), focusTaken=st.get("focusTaken"), drawError=st.get("error"),
                           excluded=st.get("excluded"))
            except Exception:  # noqa: BLE001
                pass
        return out
