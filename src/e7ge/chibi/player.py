"""The chibi's animation player: which animation plays when, where the figure stands, and which frame shows.

Plain Python with an injected clock, so every timing is tested in the cloud. The overlay asks for the
picture of "now" up to 60 times a second (`ChibiScene.picture`); the input layer tells it where it's about
to act (`go`) and waits the seconds it returns, so the real click lands on the click animation's act frame
with the fingertip (the pack's hotspot) exactly on the spot.

A run is a timeline of segments, each one animation over a time span, moving the figure from one place to
another or standing still. `go` adds a trip (a walk for short ones, a dash then a skid for long ones) and
the click; moods (`mood`) play where the figure stands. One-off animations (a click, a cheer) always finish
before the next trip starts; loops (idle, think, type) are cut off right away.

Scrolling keeps the figure pulling until the next step that isn't a scroll (Henwei, 2026-12-11: "keep it in
scroll animation until it has found the gear"): Pull loops instead of going back to idle, the idle asked for
while the loop reads the screen doesn't stop it, and the next scroll at the same spot and the same way goes
on with the pull already playing (no restart), timed to its next act frame. Each pull started finishes
before the figure walks off, like any click. Once the list has stopped moving (`pause_scroll`, called when
the loop's look finds the picture still) the pull stands still on the frame it was at while the app reads
and works out the next step, and the next scroll goes on from that frame (Henwei, 2026-12-11: "pause the
animation when we are calculating, only scroll when the screen is indeed scrolling").

Clicks have impact (Henwei, 2026-12-12: "some extra animation where it feels like more impactful when you
press a button", "a different animation for each kind of button"): with `impact` on, a click kind that names
its button (`impact.BODY`: tab, sort, item, card, menu, back, go, change, dialog, button) starts that
button's effect on the click point on the act frame (`burst`, drawn by `ChibiScene.effect`), and the figure
holds the act frame a moment while shaking a little (the hit-stop, `impact.HITS`), so the rest of the click
animation, and the next trip, start that much later. The click itself still goes on the act frame.

Positions are game-picture pixels; the figure's place is the top-left corner of its frame.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, replace

from . import impact as impacts
from .pack import Pack

BASE_WIDTH = 1493  # the game width the packs are drawn for (frames at 128 px)
WALK_MAX = 0.45  # s: the longest a walk takes at speed 1; a longer trip walks faster
DASH_MAX = 0.6  # s: the same for a dash
MAX_STRIDE = 3.0  # legs move at most this much faster than the pack's fps when a trip is sped up
EDGE = 0.3  # the figure turns round rather than stand less than this share of a frame from the game's edge

# what the input layer's kinds play: click animations, scrolling, and the rest
KINDS = {"click": "tap", "tap": "tap", "pick": "pick", "press": "press", "confirm": "confirm",
         "scroll": "pull", "scroll_down": "pull", "scroll_up": "pull", "pull": "pull", "drag": "pull",
         "type": "type", "point": "point", "move": "idle", **impacts.BODY}
MOODS = ("idle", "think", "cheer", "confused")
SCROLLS = ("scroll", "scroll_down", "scroll_up")


@dataclass
class Segment:
    anim: str
    t0: float
    t1: float | None  # None: until the next segment
    p0: tuple[float, float]
    p1: tuple[float, float]
    flip: bool
    rate: float | None = None  # times the animation's own fps (None: the player's speed)
    reverse: bool = False
    loop: bool = False  # a one-off animation played over and over (`repeat`, scrolling)
    until: float | None = None  # an open loop isn't cut before this (the pull of the last scroll ends)
    frozen: int | None = None  # a paused pull: this frame (before `reverse`) stands still
    hold_at: int | None = None  # the hit-stop: this frame is held `hold` s (at the segment's rate)...
    hold: float = 0.0
    shake: float = 0.0  # ...while the figure shakes this many game pixels...
    shake_y: bool = False  # ...up and down instead of side to side (a slam)


@dataclass(frozen=True)
class Burst:
    """A click's effect: `style` (impact.STYLES) centred on (x, y), from t0 on; `flip`: the figure faced left;
    `anim`, `until`: the click animation it came with and when that click ends (a following effect sits on the
    fingertip until then, never on the next click's)."""
    style: str
    t0: float
    x: float
    y: float
    flip: bool = False
    anim: str = ""
    until: float = math.inf


@dataclass(frozen=True)
class Pose:
    anim: str
    index: int
    flip: bool
    left: float
    top: float


class Player:
    """The chibi of one pack over a game picture `width` × `height`.

    size: times the pack's size at the default game width; speed: times as fast (trips and animations);
    dash_at: trips longer than this share of the game's width are dashed (None: the pack's dashAt);
    impact: clicks get their button's effect and a hit-stop (`effects`: an `impact.Impacts`, default the app's)."""

    def __init__(self, pack: Pack, clock=time.monotonic, width: int = BASE_WIDTH, height: int = 840,
                 size: float = 1.0, speed: float = 1.0, dash_at: float | None = None, impact: bool = False,
                 effects=None):
        self.pack, self.clock = pack, clock
        self.width, self.height = int(width), int(height)
        self.size = max(0.25, float(size))
        self.speed = min(4.0, max(0.25, float(speed)))
        self.dash_at = float(dash_at) if dash_at is not None else pack.dash_at
        self.impact = bool(impact)
        self.impacts = effects if effects is not None else (impacts.shared() if impact else None)
        self._segments: list[Segment] = []
        self._bursts: list[Burst] = []
        self._lock = threading.Lock()

    # -- size --
    @property
    def scale(self) -> float:
        return self.width / BASE_WIDTH * self.size

    def retime(self, speed: float, dash_at: float | None, impact: bool | None = None) -> None:
        """New speed, walk/dash cut-off and impact on/off (settings changed mid-run): from the next step."""
        with self._lock:
            self.speed = min(4.0, max(0.25, float(speed)))
            self.dash_at = float(dash_at) if dash_at is not None else self.pack.dash_at
            if impact is not None:
                self.impact = bool(impact)
                if self.impact and self.impacts is None:
                    self.impacts = impacts.shared()

    def set_view(self, width: int, height: int) -> None:
        with self._lock:  # never in the middle of planning a trip
            self.width, self.height = int(width), int(height)

    def _seconds(self, anim: str, frames: float, rate: float | None = None) -> float:
        a = self.pack.animation(anim)
        return frames / (a.fps * (self.speed if rate is None else rate))

    # -- where it stands --
    def _origin_for(self, x: float, y: float, anim: str, index: int, flip: bool) -> tuple[float, float]:
        """The frame's top-left so that this frame's hotspot lands on (x, y)."""
        hx, hy = self.pack.hotspot(anim, index, self.scale, flip)
        return x - hx, y - hy

    def _ref_frame(self, anim: str) -> int:
        """The frame that has to be on the spot: the act frame of a click, the held frame of Point."""
        a = self.pack.animation(anim)
        if a.act is not None:
            return a.act
        if a.play == "hold":
            return a.frames - 1
        return 0

    def _facing(self, x: float, y: float, anim: str, index: int, prefer: bool) -> bool:
        """Face the way it was going, unless that leaves the figure too close to the game's edge."""
        w, _ = self.pack.size_at(self.scale)
        margin = w * EDGE

        def off(flip: bool) -> float:
            left = self._origin_for(x, y, anim, index, flip)[0]
            feet = left + self.pack.feet_x(self.scale, flip)
            return max(0.0, margin - feet) + max(0.0, feet - (self.width - margin))

        return prefer if off(prefer) <= off(not prefer) else not prefer

    # -- the timeline (callers hold the lock) --
    def _cut(self, now: float) -> tuple[float, tuple[float, float] | None, bool]:
        """Free the timeline from the moment the figure is free: (when, where, facing). One-off segments
        still playing are kept; the open segment at the end is cut there."""
        if not self._segments:
            return now, None, False
        while len(self._segments) > 1 and self._segments[1].t0 <= now:
            self._segments.pop(0)  # long gone
        last = self._segments[-1]
        free = max(now, last.t0 if last.t1 is None else last.t1)
        if last.t1 is None and last.until is not None:
            free = max(free, last.until)
        if last.t1 is None:
            if free <= last.t0:
                self._segments.pop()
            else:
                last.t1 = free
        return free, last.p1, last.flip

    def _add(self, seg: Segment) -> Segment:
        if seg.rate is None:
            seg.rate = self.speed  # every animation plays at the speed its timing was planned with
        self._segments.append(seg)
        return seg

    @staticmethod
    def _scrolling(seg: Segment | None) -> bool:
        """The open Pull loop that scrolling leaves playing, or that pull paused."""
        return (seg is not None and seg.anim == "pull" and seg.t1 is None
                and (seg.loop or seg.frozen is not None))

    def _keep_scrolling(self, x: float, y: float, reverse: bool, ref: int, now: float) -> float | None:
        """Another scroll at the spot the figure is already pulling at, the same way: go on with that pull and
        return the seconds until its next act frame (None: not the case, plan it afresh)."""
        last = self._segments[-1] if self._segments else None
        if not self._scrolling(last) or last.reverse != reverse:
            return None
        if math.dist(self._origin_for(x, y, "pull", ref, last.flip), last.p1) >= 1:
            return None
        a = self.pack.animation("pull")
        per_frame = 1 / (a.fps * last.rate)
        act = ref if not reverse else a.frames - 1 - ref
        if last.frozen is not None:  # paused: the pull goes on from the frame it stands on
            last.t1 = now
            last = self._add(Segment("pull", now - last.frozen * per_frame, None, last.p1, last.p1, last.flip,
                                     last.rate, reverse, loop=True))
        n = max(0, math.ceil(((now - last.t0) / per_frame - act) / a.frames - 1e-9))
        at = last.t0 + (act + n * a.frames) * per_frame
        last.until = max(last.until or 0.0, last.t0 + (n + 1) * a.frames * per_frame)  # this pull finishes
        return max(0.0, at - now)

    def _then_idle(self, t: float, at: tuple[float, float], flip: bool) -> None:
        """After a one-off animation: idle on the spot, lined up so the figure doesn't jump."""
        self._add(Segment("idle", t, None, at, at, flip))

    def go(self, x: float, y: float, kind: str = "click") -> float:
        """The input layer is about to act at (x, y). Plans the trip and the animation; returns the seconds
        until the click should be sent (the act frame), or until the figure is there for moves, typing and
        pointing."""
        anim = KINDS.get(kind, "tap")
        reverse = kind == "scroll_up" and self.pack.animation("pull").reverse_for == "up"
        ref = self._ref_frame(anim)
        with self._lock:
            now = self.clock()
            if kind in SCROLLS:
                more = self._keep_scrolling(x, y, reverse, ref, now)
                if more is not None:
                    return more
            free, here, flip_now = self._cut(now)
            if here is None:  # the first spot: it appears there
                flip = self._facing(x, y, anim, ref, False)
                start = end = self._origin_for(x, y, anim, ref, flip)
            else:
                w, _ = self.pack.size_at(self.scale)
                centre = here[0] + w / 2
                prefer = flip_now if abs(x - centre) < w * 0.1 else x < centre
                flip = self._facing(x, y, anim, ref, prefer)
                start, end = here, self._origin_for(x, y, anim, ref, flip)
            t = free
            distance = math.dist(start, end)
            if distance >= 1:
                dash = distance > self.dash_at * self.width
                mover = self.pack.animation("dash" if dash else "walk")
                natural = distance / (mover.speed * self.pack.drawn_scale(self.scale) * self.speed)
                took = min(natural, (DASH_MAX if dash else WALK_MAX) / self.speed)
                rate = self.speed * min(MAX_STRIDE, natural / took)
                self._add(Segment("dash" if dash else "walk", t, t + took, start, end, end[0] < start[0], rate))
                t += took
                if dash and self.pack.animation("arrive") is not None:
                    a = self.pack.animation("arrive")
                    self._add(Segment("arrive", t, t + self._seconds("arrive", a.frames), end, end, flip))
                    t += self._seconds("arrive", a.frames)
            a = self.pack.animation(anim)
            if anim in ("type", "idle") or a.play == "loop":
                self._add(Segment(anim, t, None, end, end, flip))
                return max(0.0, t - now)
            if a.play == "hold":
                self._add(Segment(anim, t, None, end, end, flip))
                return max(0.0, t + self._seconds(anim, a.frames - 1) - now)
            done = t + self._seconds(anim, a.frames)
            act = ref if not reverse else a.frames - 1 - ref
            at = t + self._seconds(anim, act)
            if kind in SCROLLS:  # pulls on until the next step that isn't a scroll
                self._add(Segment(anim, t, None, end, end, flip, reverse=reverse, loop=True, until=done))
            else:
                style = impacts.style_for(kind) if self.impact and self.impacts is not None else None
                held, shake, axis = impacts.hit(style)
                held /= self.speed
                hold_at = act if held > 0 and a.act is not None else None
                if hold_at is None:
                    held = 0.0
                done += held
                self._add(Segment(anim, t, done, end, end, flip, reverse=reverse, hold_at=hold_at, hold=held,
                                  shake=shake * self.scale, shake_y=axis == "y"))
                self._then_idle(done, end, flip)
                if self.impacts is not None and self.impacts.style(style) is not None:
                    self._bursts = [b for b in self._bursts if b.t0 + 2.0 > now][-7:]
                    self._bursts.append(Burst(style, at, float(x), float(y), flip, anim, done))
            return max(0.0, at - now)

    def pause_scroll(self) -> None:
        """The list has stopped moving: a pull playing stands still on its frame of the moment, until the
        next step (a scroll goes on from there; anything else starts as after any loop)."""
        with self._lock:
            now = self.clock()
            last = self._segments[-1] if self._segments else None
            if last is None or not last.loop or not self._scrolling(last) or last.t0 > now:
                return
            a = self.pack.animation("pull")
            raw = math.floor((now - last.t0) * a.fps * last.rate + 1e-6) % a.frames
            last.t1 = now
            self._add(Segment("pull", now, None, last.p1, last.p1, last.flip, last.rate, last.reverse, frozen=raw))

    def mood(self, name: str) -> None:
        """Play a mood where the figure stands: idle, think (loops), cheer or confused (once, then idle)."""
        if name not in MOODS:
            raise ValueError(f"unknown mood {name!r}")
        with self._lock:
            now = self.clock()
            a = self.pack.animation(name)
            loops = a.play != "once" or name == "idle"
            last = self._segments[-1] if self._segments else None
            if loops and last is not None and last.anim == name and last.t1 is None:
                return  # already playing or planned (the loops are asked for on every look): don't restart it
            if name == "idle" and self._scrolling(last):
                return  # the look between two scrolls: keep pulling until the gear is found
            free, here, flip = self._cut(now)
            if here is None:
                return  # nowhere to stand yet
            if loops:  # loops, and a held last frame, last until the next step
                self._add(Segment(name, free, None, here, here, flip))
            else:
                done = free + self._seconds(name, a.frames)
                self._add(Segment(name, free, done, here, here, flip))
                self._then_idle(done, here, flip)

    def repeat(self, name: str) -> None:
        """Play `name` over and over where the figure stands, once what's playing now has finished
        (after a finished run, the cheer goes on until the user takes the mouse)."""
        with self._lock:
            now = self.clock()
            last = self._segments[-1] if self._segments else None
            if last is not None and last.anim == name and last.t1 is None and last.loop:
                return
            free, here, flip = self._cut(now)
            if here is None:
                return
            self._add(Segment(name, free, None, here, here, flip, loop=True))

    def place(self, x: float, y: float) -> None:
        """Stand idle with the fingertip at (x, y), right now (forgets any plan)."""
        with self._lock:
            flip = self._facing(x, y, "idle", 0, False)
            at = self._origin_for(x, y, "idle", 0, flip)
            self._segments = []
            self._bursts = []
            self._add(Segment("idle", self.clock(), None, at, at, flip))

    def clear(self) -> None:
        with self._lock:
            self._segments = []
            self._bursts = []

    def burst(self, now: float | None = None) -> tuple[Burst, int] | None:
        """The click effect showing at that moment and its frame (the newest one when two overlap)."""
        now = self.clock() if now is None else now
        if self.impacts is None:
            return None
        with self._lock:
            bursts = list(self._bursts)
        for b in reversed(bursts):
            st = self.impacts.style(b.style)
            if st is None or now < b.t0:
                continue
            i = math.floor((now - b.t0) * st.fps + 1e-6)
            if i < st.frames:
                return b, i
        return None

    @property
    def busy_until(self) -> float | None:
        """When the last one-off animation planned ends (None: nothing planned)."""
        with self._lock:
            ends = [e for s in self._segments for e in (s.t1, s.until) if e is not None]
            return max(ends) if ends else None

    # -- what to draw --
    def pose(self, now: float | None = None) -> Pose | None:
        now = self.clock() if now is None else now
        with self._lock:
            if not self._segments:
                return None
            seg = self._segments[0]
            for s in self._segments:
                if s.t0 <= now:
                    seg = s
                else:
                    break
            seg = replace(seg)
        a = self.pack.animation(seg.anim)
        elapsed = max(0.0, now - seg.t0)
        nudge = 0.0  # the hit-stop's shake
        if seg.hold_at is not None and seg.hold > 0:  # the hit-stop: the act frame stays a moment, shaking
            at = seg.hold_at / (a.fps * seg.rate)
            if elapsed >= at:
                if elapsed < at + seg.hold:
                    nudge = impacts.shake(elapsed - at, seg.hold, seg.shake)
                    elapsed = at
                else:
                    elapsed -= seg.hold
        i = math.floor(elapsed * a.fps * seg.rate + 1e-6) if seg.frozen is None else seg.frozen
        if a.play == "loop" or seg.loop:
            i %= a.frames
        else:
            i = min(i, a.frames - 1)
        if seg.reverse:
            i = a.frames - 1 - i
        if seg.t1 is not None and seg.t1 > seg.t0 and seg.p0 != seg.p1:
            f = min(1.0, max(0.0, (now - seg.t0) / (seg.t1 - seg.t0)))
            left, top = seg.p0[0] + (seg.p1[0] - seg.p0[0]) * f, seg.p0[1] + (seg.p1[1] - seg.p0[1]) * f
        else:
            left, top = seg.p1
        if seg.shake_y:
            return Pose(seg.anim, i, seg.flip, left, top + nudge)
        return Pose(seg.anim, i, seg.flip, left + nudge, top)

    def tip(self, now: float | None = None) -> tuple[float, float] | None:
        """Where the fingertip (hotspot) is drawn at that moment, in game pixels."""
        p = self.pose(now)
        if p is None:
            return None
        hx, hy = self.pack.hotspot(p.anim, p.index, self.scale, p.flip)
        return round(p.left) + hx, round(p.top) + hy


class ChibiScene:
    """What the overlay draws: the player's frame of the moment, cut to the game picture.

    `picture(width, height, now)` returns None (nothing to show) or
    (key, left, top, w, h, premultiplied BGRA): key changes whenever the picture does."""

    def __init__(self, player: Player):
        self.player = player
        self._warm = threading.Event()
        self._followed: dict = {}  # a following effect's last spot, by burst

    def go(self, x, y, kind: str = "move") -> float:
        return self.player.go(float(x), float(y), kind)

    def mood(self, name: str) -> None:
        self.player.mood(name)

    def pause_scroll(self) -> None:
        self.player.pause_scroll()

    def clear(self) -> None:
        self.player.clear()

    def use(self, player: Player, stop: threading.Event | None = None) -> None:
        """Draw another player from now on (another pack or size, picked mid-run), its frames made ahead of
        time on a thread of its own."""
        self.player = player
        threading.Thread(target=self.warm, args=(stop,), name="e7ge-chibi-warm", daemon=True).start()

    def warm(self, stop: threading.Event | None = None) -> None:
        """Make every frame at the current size ahead of time (call on a background thread). Stops when
        `stop` is set or another player takes over."""
        player = self.player

        class _Until:
            @staticmethod
            def is_set() -> bool:
                return (stop is not None and stop.is_set()) or self.player is not player

        player.pack.warm(player.scale, _Until())
        if player.impact and player.impacts is not None:
            player.impacts.warm(player.scale, _Until())

    def picture(self, width: int, height: int, now: float):
        p = self.player
        if (width, height) != (p.width, p.height):
            p.set_view(width, height)
        pose = p.pose(now)
        if pose is None:
            return None
        frame = p.pack.frame(pose.anim, pose.index, p.scale, pose.flip)
        left, top = round(pose.left), round(pose.top)
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(width, left + frame.width), min(height, top + frame.height)
        if x0 >= x1 or y0 >= y1:
            return None
        pixels = frame.pixels
        if (x0, y0, x1, y1) != (left, top, left + frame.width, top + frame.height):
            from .pack import crop

            pixels = crop(pixels, frame.width, x0 - left, y0 - top, x1 - x0, y1 - y0)
        key = (id(p), pose.anim, pose.index, pose.flip, round(p.scale, 4), x0, y0, x1, y1)  # id: a figure swapped mid-run
        return key, x0, y0, x1 - x0, y1 - y0, pixels

    def effect(self, width: int, height: int, now: float):
        """The click effect of the moment, like `picture` (None: none showing)."""
        p = self.player
        if not p.impact:
            return None
        got = p.burst(now)
        if got is None:
            return None
        b, i = got
        x, y = self.spot(b, now)
        frame = p.impacts.frame(b.style, i, p.scale, b.flip)
        left, top = round(x - frame.hotspot[0]), round(y - frame.hotspot[1])
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(width, left + frame.width), min(height, top + frame.height)
        if x0 >= x1 or y0 >= y1:
            return None
        pixels = frame.pixels
        if (x0, y0, x1, y1) != (left, top, left + frame.width, top + frame.height):
            from .pack import crop

            pixels = crop(pixels, frame.width, x0 - left, y0 - top, x1 - x0, y1 - y0)
        return (id(b), i, b.flip, round(p.scale, 4), x0, y0, x1, y1), x0, y0, x1 - x0, y1 - y0, pixels

    def spot(self, b: Burst, now: float) -> tuple[float, float]:
        """Where a burst is drawn at that moment: its click point, or for a following style the fingertip
        while its own click plays (the item is lifted), then where the hand left it."""
        p = self.player
        st = p.impacts.style(b.style) if p.impacts is not None else None
        if st is None or not st.follow:
            return b.x, b.y
        pose = p.pose(now)
        if pose is not None and pose.anim == b.anim and b.t0 <= now < b.until:
            hx, hy = p.pack.hotspot(pose.anim, pose.index, p.scale, pose.flip)
            spot = round(pose.left) + hx, round(pose.top) + hy
            if len(self._followed) >= 8 and b not in self._followed:
                self._followed.clear()
            self._followed[b] = spot
            return spot
        return self._followed.get(b, (b.x, b.y))

    def status(self) -> dict:
        pose = self.player.pose()
        return {"pack": self.player.pack.id, "anim": pose.anim if pose else None,
                "tip": self.player.tip()}
