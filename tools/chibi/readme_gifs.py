"""The README's animated pictures of the stickman (docs/images/): `equip-animated.gif`, the figure doing an
Equip for me run on a drawn sketch of Manage Equipment, and `stickman-moves.gif`, its moves side by side.

The run is played by the app's own animation player (`e7ge.chibi.player.Player`) with a made-up clock, so
the trips, the timing and where the fingertip lands are the ones a real run has. The screen is drawn here
with plain shapes in the app's colours: no game picture, no hero art (the repo is public).

    py -3.15 -m pip install pillow
    py -3.15 tools/chibi/readme_gifs.py            # writes both into docs/images/
    py -3.15 tools/chibi/readme_gifs.py --out build/gifs
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from e7ge.chibi import impact  # noqa: E402
from e7ge.chibi.pack import Pack  # noqa: E402
from e7ge.chibi.player import ChibiScene, Player  # noqa: E402
from e7ge.reader import gearlist  # noqa: E402

PACK = ROOT / "src" / "e7ge" / "chibi" / "stickman"
OUT = ROOT / "docs" / "images"

# the app's colours (web/style.css)
BG, PANEL, PANEL_2, BORDER = "#0f1320", "#171c2c", "#20263a", "#2c344d"
TEXT, MUTED, ACCENT, OK = "#e8e9f1", "#98a0b8", "#deb055", "#4fbf7f"
RANK = {"epic": "#e5484d", "heroic": "#a970ff", "rare": "#4c9aff"}
SELECTED = "#f4ecb0"  # the game's pale yellow frame round the selected square

W, H = 960, 540  # the run's picture (the game's 1493 × 840, smaller)
FLOOR = 46  # room under the game picture, so a figure clicking Change isn't cut at the bottom
S = W / gearlist.REF_W
FPS = 25
SIZE = 1.6  # the figure a little bigger than at the default size, so it reads at README width


def font(size: int, bold: bool = False):
    from PIL import ImageFont
    names = (["Inter-SemiBold.otf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["Inter-Regular.otf", "segoeui.ttf", "DejaVuSans.ttf"])
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def sc(*v):
    return tuple(round(x * S) for x in v)


class Sprites:
    """The pack's frames as Pillow pictures, scaled and mirrored as the player asks."""

    def __init__(self, pack: Pack):
        from PIL import Image
        self.pack, self._cache = pack, {}
        fw, _ = pack.frame_size
        self.strips = {name: Image.open(pack.folder / entry["file"]).convert("RGBA")
                       for name, entry in pack.info["animations"].items()}
        self.fw = fw

    def get(self, anim: str, index: int, scale: float, flip: bool):
        from PIL import Image, ImageOps
        name = self.pack.animation(anim).name  # a stand-in plays another animation's strip
        key = (name, index, round(scale, 4), flip)
        if key not in self._cache:
            fw, fh = self.pack.frame_size
            img = self.strips[name].crop((index * fw, 0, (index + 1) * fw, fh))
            w, h = self.pack.size_at(scale)
            img = img.resize((w, h), Image.Resampling.LANCZOS)
            self._cache[key] = ImageOps.mirror(img) if flip else img
        return self._cache[key]


class Effects:
    """The click impacts (`e7ge.chibi.impact`) as Pillow pictures, scaled as the player's figure."""

    def __init__(self):
        from PIL import Image
        self.app = impact.Impacts.load()
        self.strips = {n: Image.open(impact.FOLDER / f"{n}.png").convert("RGBA") for n in self.app.styles}
        self._cache = {}

    def get(self, style: str, index: int, scale: float, flip: bool = False):
        from PIL import Image
        st = self.app.styles[style]
        flip = bool(flip) and st.directional  # as Impacts.frame: only a push is mirrored
        key = (style, index, round(scale, 4), flip)
        if key not in self._cache:
            fw, fh = st.size
            img = self.strips[style].crop((index * fw, 0, (index + 1) * fw, fh))
            s = self.app.scale_of(style, scale)
            img = img.resize((max(1, round(fw * s)), max(1, round(fh * s))), Image.Resampling.LANCZOS)
            self._cache[key] = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else img
        return self._cache[key]


# -- the run -------------------------------------------------------------------------------------------------

TAB_Y = (gearlist.TAB_Y[0] + gearlist.TAB_Y[1]) / 2
CHANGE = (1120, 750, 1300, 815)  # the whole Change button (gearlist.CHANGE_BUTTON is a patch of it)
DIALOG_CHANGE = gearlist.DIALOG_CHANGE

# each tab's list: one rank per square, row by row; the planned square (row, col) after `scrolls` rows
LISTS = {
    "Weapon": ("eheerhrerrhhreerrehrhherh", (0, 2), 0),
    "Necklace": ("hrererhhereerrhherehrherh", (3, 1), 2),
    "Boots": ("reehrhrrehehrerhehrrehreh", (1, 3), 0),
}
WORN_ALREADY = ("Helmet", "Armor", "Ring")  # the hero wears these planned pieces already: skipped
PLANNED = {"Weapon": ("Epic Weapon", "Attack", "515", ("Crit Chance 19%", "Crit Damage 28%", "Speed 9",
                                                       "Attack 14%")),
           "Necklace": ("Epic Necklace", "Crit Damage", "65%", ("Speed 18", "Crit Chance 11%", "Attack 8%",
                                                                "Health 189")),
           "Boots": ("Heroic Boots", "Speed", "45", ("Crit Chance 14%", "Crit Damage 21%", "Attack 11%",
                                                     "Effectiveness 6%"))}


class Run:
    """What the sketch shows at each moment: changed by events at the times the player gives."""

    def __init__(self):
        self.tab = "Weapon"
        self.offset = 0.0  # rows scrolled (fractions while sliding)
        self.slide = None  # (t0, from, to)
        self.selected = None  # (row, col) in the list
        self.details = None  # the planned item's name, main stat, value, substats
        self.picked: list[str] = []
        self.done: list[str] = list(WORN_ALREADY)
        self.dialog = False
        self.finished = False
        self.caption = ""

    def rows_at(self, t: float) -> float:
        if self.slide is None:
            return self.offset
        t0, a, b = self.slide
        f = min(1.0, max(0.0, (t - t0) / 0.18))
        return a + (b - a) * (1 - (1 - f) ** 2)


def cell_box(row: int, col: int, rows_scrolled: float):
    x0 = gearlist.GRID_X0 + gearlist.COL_PITCH * col
    y0 = gearlist.GRID_TOP + 14 + gearlist.ROW_PITCH * (row - rows_scrolled)
    return x0, y0, x0 + gearlist.CELL_W, y0 + gearlist.CELL_H


def plan_run(player: Player, clock: list, events: list):
    """The run, step by step, as the app's loop does it: a generator that tells the player where to go and
    yields the time it wants to go on at (the player forgets what's past, so the steps are taken as the
    picture's time comes). Changes to the sketch go into `events` as (time, change), kept in time order."""

    def at(t, fn):
        events.append((t, fn))
        events.sort(key=lambda e: e[0])

    def say(text):
        at(clock[0], lambda r, t: setattr(r, "caption", text))

    def go(x, y, kind, then=None, dwell=0.45):
        """The input layer: the figure goes there, the click lands on its act frame, the app reads again.
        Returns when to take the next step (`yield from go(...)`)."""
        acted = clock[0] + player.go(x * S, y * S, kind)
        if then is not None:
            at(acted, then)
        yield max(acted, player.busy_until or acted) + dwell

    def tab_x(slot):
        return gearlist.TAB_X[gearlist.SLOTS.index(slot)]

    def open_tab(slot):
        def fn(r, t):
            r.tab, r.offset, r.slide, r.selected, r.details = slot, 0.0, None, None, None
        return fn

    def scroll(r, t):
        a = r.offset
        r.offset, r.slide = a + 1, (t, a, a + 1)

    def pick(slot, cell):
        def fn(r, t):
            r.selected, r.details = cell, PLANNED[slot]
            r.picked.append(slot)
        return fn

    player.place(250 * S, 640 * S)
    yield clock[0] + 0.6
    for slot in LISTS:
        _, (row, col), scrolls = LISTS[slot]
        say(f"{slot}: the planned piece")
        yield from go(tab_x(slot), TAB_Y, "tab", open_tab(slot))
        if scrolls:
            say(f"{slot}: scrolling to the planned piece")
        for _ in range(scrolls):
            # as the app's loop: the wheel step lands on the pull's act frame, the list moves, the next look
            # finds it still and the pull stands still (`pause_scroll`) while the app reads and decides
            mid = gearlist.GRID_X0 + gearlist.COL_PITCH * 2.5
            acted = clock[0] + player.go(mid * S, (gearlist.GRID_TOP + gearlist.GRID_BOTTOM) / 2 * S, "scroll_down")
            at(acted, scroll)
            yield acted + 0.3
            player.pause_scroll()
            yield clock[0] + 0.5
        x0, y0, x1, y1 = cell_box(row, col, scrolls)
        say(f"{slot}: picks it, checks its stats")
        yield from go((x0 + x1) / 2, (y0 + y1) / 2 + 10, "item", pick(slot, (row, col)), dwell=0.7)
    say("One Change for all three")
    yield from go((CHANGE[0] + CHANGE[2]) / 2, (CHANGE[1] + CHANGE[3]) / 2, "change",
       lambda r, t: setattr(r, "dialog", True), dwell=0.6)
    say("Confirms the change")

    def confirmed(r, t):
        r.dialog, r.selected, r.details = False, None, None
        r.done += r.picked
        r.picked, r.tab, r.offset, r.slide = [], "Weapon", 0.0, None
        r.finished = True
        r.caption = "Finished: 6 of 6"
    yield from go((DIALOG_CHANGE[0] + DIALOG_CHANGE[2]) / 2, (DIALOG_CHANGE[1] + DIALOG_CHANGE[3]) / 2,
                  "dialog", confirmed, dwell=0.2)
    player.repeat("cheer")
    yield clock[0] + 2.6


def draw_run(img, r: Run, t: float):
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    big, mid, small = font(22, True), font(15), font(13)
    # the hero's six squares (the middle preview): done = green tick, picked = bright, rest dim
    for n, slot in enumerate(gearlist.SLOTS):
        x0, (y0, y1) = gearlist.PICK_X0[n % 3], gearlist.PICK_Y[n // 3]
        box = sc(x0, y0, x0 + gearlist.PICK_W, y1)
        if slot in r.done:
            d.rounded_rectangle(box, 6, fill=PANEL_2, outline=OK, width=2)
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2 - 6
            d.line((cx - 10, cy, cx - 3, cy + 8, cx + 11, cy - 8), fill=OK, width=4, joint="curve")
        elif slot in r.picked:
            d.rounded_rectangle(box, 6, fill="#2b3350", outline=TEXT, width=2)
            d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2 - 6), "+15", fill="#ffffff", font=mid,
                   anchor="mm")
        else:
            d.rounded_rectangle(box, 6, fill=PANEL, outline=BORDER, width=2)
        d.text(((box[0] + box[2]) / 2, box[3] - 5), slot, fill=MUTED, font=font(11), anchor="md")
    # the details panel
    x0, y0, x1, y1 = sc(60, 400, 430, 810)
    d.rounded_rectangle((x0, y0, x1, y1), 8, fill=PANEL, outline=BORDER)
    if r.details:
        name, stat, value, subs = r.details
        colour = RANK["epic"] if name.startswith("Epic") else RANK["heroic"]
        d.text((x0 + 14, y0 + 12), name, fill=colour, font=mid)
        d.text((x0 + 14, y0 + 38), f"{stat}  {value}", fill=TEXT, font=font(17, True))
        for k, line in enumerate(subs):
            d.text((x0 + 14, y0 + 72 + 22 * k), line, fill=TEXT, font=small)
        d.text((x0 + 14, y1 - 26), "✓ matches the plan", fill=OK, font=small)
    else:
        d.text(((x0 + x1) / 2, (y0 + y1) / 2), "No item selected", fill=MUTED, font=small, anchor="mm")
    # slot tabs
    for slot, tx in zip(gearlist.SLOTS, gearlist.TAB_X):
        box = sc(tx - 28, gearlist.TAB_Y[0], tx + 28, gearlist.TAB_Y[1])
        on = slot == r.tab
        d.rounded_rectangle(box, 6, fill=PANEL_2 if on else PANEL, outline=ACCENT if on else BORDER, width=2)
        d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), slot[:2], fill=TEXT if on else MUTED,
               font=mid, anchor="mm")
    # the gear list
    ranks, _, _ = LISTS.get(r.tab, LISTS["Weapon"])
    top, bottom = sc(0, gearlist.GRID_TOP, 0, gearlist.GRID_BOTTOM)[1::2]
    lst = img.crop((0, top, W, bottom))
    ld = ImageDraw.Draw(lst)
    rows = r.rows_at(t)
    for i, rank in enumerate(ranks):
        row, col = divmod(i, gearlist.COLS)
        bx0, by0, bx1, by1 = cell_box(row, col, rows)
        box = (round(bx0 * S), round(by0 * S) - top, round(bx1 * S), round(by1 * S) - top)
        if box[3] < 0 or box[1] > bottom - top:
            continue
        colour = RANK[{"e": "epic", "h": "heroic", "r": "rare"}[rank]]
        ld.rounded_rectangle(box, 6, fill=PANEL_2, outline=colour, width=3)
        ld.text((box[0] + 6, box[1] + 5), "+15", fill=TEXT, font=small)
        ld.rectangle((box[0] + 14, box[1] + 26, box[2] - 14, box[3] - 22), fill=PANEL)
        if r.selected == (row, col):
            ld.rounded_rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), 8, outline=SELECTED, width=3)
    img.paste(lst, (0, top))
    # Change
    box = sc(*CHANGE)
    on = r.selected is not None or bool(r.picked)
    d.rounded_rectangle(box, 8, fill="#2f8f5a" if on else "#3a4157")
    d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), "Change", fill=TEXT if on else MUTED, font=mid,
           anchor="mm")
    if r.dialog:
        shade = img.copy()
        from PIL import Image
        img.paste(Image.blend(shade, Image.new("RGB", img.size, "#000000"), 0.55))
        d = ImageDraw.Draw(img)
        x0, y0, x1, y1 = sc(480, 300, 1050, 670)
        d.rounded_rectangle((x0, y0, x1, y1), 10, fill=PANEL, outline=BORDER, width=2)
        d.text(((x0 + x1) / 2, y0 + 16), "Change", fill=TEXT, font=font(17, True), anchor="ma")
        d.text(((x0 + x1) / 2, y0 + 48), "Equipment will change as follows:", fill=MUTED, font=small, anchor="ma")
        d.text(((x0 + x1) / 2, y0 + 92), "CP 98,120  >  104,455", fill=TEXT, font=mid, anchor="ma")
        cancel, change = sc(*gearlist.DIALOG_CANCEL), sc(*DIALOG_CHANGE)
        d.rounded_rectangle(cancel, 8, fill="#7a5233")
        d.rounded_rectangle(change, 8, fill="#2f8f5a")
        d.text(((cancel[0] + cancel[2]) / 2, (cancel[1] + cancel[3]) / 2), "Cancel", fill=TEXT, font=mid,
               anchor="mm")
        d.text(((change[0] + change[2]) / 2, (change[1] + change[3]) / 2), "Change", fill=TEXT, font=mid,
               anchor="mm")
    # top: what the run is doing (over the dialog's shade too)
    d.text((18, 14), "Equip for me", fill=TEXT, font=big)
    d.text((18, 46), r.caption, fill=OK if r.finished else ACCENT, font=mid)


def run_gif(out: Path) -> Path:
    from PIL import Image
    pack = Pack.load(PACK, "stickman")
    clock, events = [0.0], []
    effects = Effects()
    player = Player(pack, clock=lambda: clock[0], width=W, height=H + FLOOR, size=SIZE, impact=True,
                    effects=effects.app)
    scene = ChibiScene(player)  # where the app draws each effect (an item's glint follows the hand)
    steps = plan_run(player, clock, events)
    wake = next(steps)
    sprites, state, frames = Sprites(pack), Run(), []
    for tick in range(10_000):
        t = clock[0] = tick / FPS
        if t >= wake:
            try:
                wake = steps.send(None)
            except StopIteration:
                break
        while events and events[0][0] <= t:
            events.pop(0)[1](state, t)
        img = Image.new("RGB", (W, H + FLOOR), BG)
        draw_run(img, state, t)
        pose = player.pose(t)
        if pose is not None:
            sprite = sprites.get(pose.anim, pose.index, player.scale, pose.flip)
            img.paste(sprite, (round(pose.left), round(pose.top)), sprite)
        hit = player.burst(t)
        if hit is not None:  # the click's impact, over the figure as in the app (followed, mirrored)
            b, i = hit
            fx = effects.get(b.style, i, player.scale, b.flip)
            x, y = scene.spot(b, t)
            img.paste(fx, (round(x - fx.width / 2), round(y - fx.height / 2)), fx)
        frames.append(img)
    return save_gif(frames, out / "equip-animated.gif")


# -- the moves -----------------------------------------------------------------------------------------------

MOVES = (("walk", "Walk", "short trips"), ("dash", "Dash", "long trips"), ("pick", "Pick", "a gear item"),
         ("press", "Press", "Change"), ("confirm", "Confirm", "the dialog's Change"),
         ("pull", "Pull", "scrolling"), ("type", "Type", "hero search"), ("think", "Think", "waiting"),
         ("cheer", "Cheer", "a hero is done"), ("confused", "Confused", "a run stopped"))
MOVES_SECONDS = 3.0


def moves_gif(out: Path) -> Path:
    from PIL import Image, ImageDraw
    pack = Pack.load(PACK, "stickman")
    sprites, effects = Sprites(pack), Effects()
    info = pack.info["animations"]
    styles = {"pick": "item", "press": "change", "confirm": "dialog"}  # the app's impact for each click
    cols, cell, label_h, pad = 5, 128, 40, 8
    rows = math.ceil(len(MOVES) / cols)
    width, height = cols * (cell + pad) + pad, rows * (cell + label_h + pad) + pad
    name_font, use_font = font(14, True), font(12)

    def frame_of(name, t):
        entry = info[name]
        n, fps = entry["frames"], entry["fps"]
        if entry["play"] == "loop":
            return name, int(t * fps) % n
        rest = 0.5  # once: play it, idle a moment, again
        cycle = n / fps + rest
        f = int((t % cycle) * fps)
        if f >= n:
            return "idle", int(t * info["idle"]["fps"]) % info["idle"]["frames"]
        return name, f

    frames = []
    for tick in range(int(MOVES_SECONDS * FPS)):
        t = tick / FPS
        img = Image.new("RGB", (width, height), BG)
        d = ImageDraw.Draw(img)
        for i, (name, title, use) in enumerate(MOVES):
            x0 = pad + (i % cols) * (cell + pad)
            y0 = pad + (i // cols) * (cell + label_h + pad)
            d.rounded_rectangle((x0, y0, x0 + cell, y0 + cell + label_h), 8, fill=PANEL)
            ground = y0 + round(pack.info["feet"][1])
            d.line((x0 + 8, ground, x0 + cell - 8, ground), fill=BORDER, width=2)
            anim, f = frame_of(name, t)
            sprite = sprites.get(anim, f, 1.0, False)
            img.paste(sprite, (x0, y0), sprite)
            if anim == name and info[name].get("act") == f and name not in styles:  # the frame the click is sent on
                hx, hy = info[name]["hotspots"][f]
                d.ellipse((x0 + hx - 6, y0 + hy - 6, x0 + hx + 6, y0 + hy + 6), outline=ACCENT, width=2)
            if name in styles:  # the impact the app adds from the act frame on, cut to the cell
                entry = info[name]
                since = (t % (entry["frames"] / entry["fps"] + 0.5)) - entry["act"] / entry["fps"]
                st = effects.app.styles[styles[name]]
                k = math.floor(since * st.fps) if since >= 0 else -1
                if 0 <= k < st.frames:
                    fx = effects.get(styles[name], k, 0.55)
                    hx, hy = entry["hotspots"][entry["act"]]
                    left, top = round(x0 + hx - fx.width / 2), round(y0 + hy - fx.height / 2)
                    box = (max(left, x0), max(top, y0), min(left + fx.width, x0 + cell), min(top + fx.height, y0 + cell))
                    part = fx.crop((box[0] - left, box[1] - top, box[2] - left, box[3] - top))
                    img.paste(part, box[:2], part)
            d.text((x0 + cell / 2, y0 + cell + 2), title, fill=TEXT, font=name_font, anchor="ma")
            d.text((x0 + cell / 2, y0 + cell + 20), use, fill=MUTED, font=use_font, anchor="ma")
        frames.append(img)
    return save_gif(frames, out / "stickman-moves.gif")


def save_gif(frames, path: Path) -> Path:
    """One palette for every frame (no flicker); Pillow stores only what changed from frame to frame."""
    from PIL import Image
    picks = [frames[round(k * (len(frames) - 1) / 11)] for k in range(12)]  # the impacts' colours too
    probe = Image.new("RGB", (frames[0].width, frames[0].height * len(picks)))
    for k, f in enumerate(picks):
        probe.paste(f, (0, frames[0].height * k))
    palette = probe.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
    quantized = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    path.parent.mkdir(parents=True, exist_ok=True)
    quantized[0].save(path, save_all=True, append_images=quantized[1:], duration=round(1000 / FPS), loop=0,
                      optimize=True, disposal=1)
    return path


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args(argv)
    for made in (run_gif(args.out), moves_gif(args.out)):
        print(f"{made}  ({made.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
