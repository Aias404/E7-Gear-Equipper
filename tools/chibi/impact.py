"""Draws the click impacts the app plays where the chibi clicks: one short effect per kind of button.

Henwei (2026-12-12): "I want the animation to have some impact", "try have a different animation for each
kind of button". The app draws these itself, over any pack (the stickman or an imported hero), on the
frame the click is sent, so every figure gets them. This script (Pillow, development only) writes one PNG
strip per style and `impact.json` into `src/e7ge/chibi/impact/` (committed, like the stickman):

    py -3.15 tools/chibi/impact.py                      # the strips the app ships
    py -3.15 tools/chibi/impact.py --preview build/fx   # also preview.gif and sheet.png (dark and light)

Each frame is drawn 4 times bigger and scaled down (smooth edges), with a soft glow behind it and a thin
dark rim, so it shows on the game's dark screens and its bright buttons alike. All shapes are drawn here
(MIT); nothing comes from the game.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "src" / "e7ge" / "chibi" / "impact"
SS = 4  # drawn this many times bigger, then scaled down

WHITE = (255, 255, 255)
GOLD = (255, 205, 80)
AMBER = (255, 150, 40)
GREEN = (110, 235, 120)
CYAN = (150, 225, 255)
BLUE = (90, 165, 255)
RIM = (14, 20, 38)  # the dark rim: the app's ink navy
DUST = (226, 220, 205)


def ease_out(t: float) -> float:
    return 1 - (1 - min(1.0, max(0.0, t))) ** 3


def fade(t: float, start: float = 0.35) -> float:
    """1 until `start`, then down to 0 at t = 1."""
    return 1.0 if t <= start else max(0.0, 1 - (t - start) / (1 - start))


class Frame:
    """One frame being drawn, SS times bigger: colour shapes on `img`, the glow colour on `glow`."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.cx, self.cy = w * SS / 2, h * SS / 2
        self.img = Image.new("RGBA", (w * SS, h * SS))
        self.glow = Image.new("RGBA", (w * SS, h * SS))
        self.d, self.g = ImageDraw.Draw(self.img), ImageDraw.Draw(self.glow)

    @staticmethod
    def _c(colour, alpha: float):
        return (*colour, max(0, min(255, round(255 * alpha))))

    def ring(self, r: float, width: float, colour, alpha: float, glow=True, cx=None, cy=None) -> None:
        if r <= 0 or alpha <= 0 or width <= 0:
            return
        cx, cy, r, width = (self.cx if cx is None else cx), (self.cy if cy is None else cy), r * SS, max(1, width * SS)
        box = (cx - r, cy - r, cx + r, cy + r)
        self.d.ellipse(box, outline=self._c(colour, alpha), width=round(width))
        if glow:
            self.g.ellipse(box, outline=self._c(colour, alpha * 0.8), width=round(width * 2.2))

    def disc(self, r: float, colour, alpha: float, cx=None, cy=None, glow=True) -> None:
        if r <= 0 or alpha <= 0:
            return
        cx, cy, r = (self.cx if cx is None else cx), (self.cy if cy is None else cy), r * SS
        self.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self._c(colour, alpha))
        if glow:
            g = r * 1.7
            self.g.ellipse((cx - g, cy - g, cx + g, cy + g), fill=self._c(colour, alpha * 0.7))

    def poly(self, points, colour, alpha: float, glow=True) -> None:
        if alpha <= 0:
            return
        pts = [(self.cx + x * SS, self.cy + y * SS) for x, y in points]
        self.d.polygon(pts, fill=self._c(colour, alpha))
        if glow:
            self.g.polygon(pts, fill=self._c(colour, alpha * 0.8))

    def streak(self, angle: float, r0: float, r1: float, width: float, colour, alpha: float) -> None:
        """A wedge pointing out from the centre: wide at r0, sharp at r1."""
        if r1 <= r0:
            return
        a, n = math.radians(angle), math.radians(angle + 90)
        ux, uy, nx, ny = math.cos(a), math.sin(a), math.cos(n) * width / 2, math.sin(n) * width / 2
        self.poly([(ux * r0 + nx, uy * r0 + ny), (ux * r1, uy * r1), (ux * r0 - nx, uy * r0 - ny),
                   (ux * (r0 - width * 0.6), uy * (r0 - width * 0.6))], colour, alpha)

    def lines(self, n: int, t: float, r0: float, r1: float, length: float, width: float, colours, seed: int,
              jitter: float = 8, offset: float = 0, spread: float = 360) -> None:
        """Speed lines shooting out: each head flies from r0 to r1, its tail catches up, gone by t ~ 0.6. `spread`
        degrees from `offset` (all round by default; less for a cone)."""
        rnd = random.Random(seed)
        for i in range(n):
            step = spread / n if spread >= 360 else spread / max(1, n - 1)
            ang = offset + i * step + rnd.uniform(-jitter, jitter)
            reach = rnd.uniform(0.8, 1.1)
            head = r0 + (r1 - r0) * reach * ease_out(t * 1.6)
            tail = head - length * reach * max(0.0, 1 - t * 1.7)
            if head - tail < 1:
                continue
            self.streak(ang, max(r0 * 0.5, tail), head, width * (1 - t * 0.8), colours[i % len(colours)],
                        fade(t, 0.15))

    def flash(self, t: float, r: float, until: float = 0.22, colour=WHITE) -> None:
        """The hit: a bright disc on the very first frames."""
        if t < until:  # a soft bloom (no dark rim, which turned it grey) round a small bright core
            u = t / until
            g = r * (1 + 0.3 * u) * SS
            self.g.ellipse((self.cx - g, self.cy - g, self.cx + g, self.cy + g), fill=self._c(colour, 1 - u * u))
            self.disc(r * 0.45 * (1 - u), colour, 1 - u, glow=False)

    def star(self, x: float, y: float, r: float, points: int, inner: float, rot: float, colour, alpha: float,
             glow=True) -> None:
        pts = []
        for i in range(points * 2):
            rr = r if i % 2 == 0 else r * inner
            a = math.radians(rot + i * 180 / points)
            pts.append((x + math.cos(a) * rr, y + math.sin(a) * rr))
        self.poly(pts, colour, alpha, glow)

    def chevron(self, x: float, y: float, size: float, thick: float, colour, alpha: float, left: bool) -> None:
        s = -1 if left else 1
        self.poly([(x - s * size / 2, y - size), (x - s * size / 2 + s * thick, y - size), (x + s * size / 2 + s * thick, y),
                   (x - s * size / 2 + s * thick, y + size), (x - s * size / 2, y + size), (x + s * size / 2, y)],
                  colour, alpha)

    def oval(self, rx: float, ry: float, width: float, colour, alpha: float, dy: float = 0) -> None:
        """A flat ring, as a shockwave seen running along a surface."""
        if rx <= 0 or ry <= 0 or alpha <= 0:
            return
        box = (self.cx - rx * SS, self.cy + (dy - ry) * SS, self.cx + rx * SS, self.cy + (dy + ry) * SS)
        self.d.ellipse(box, outline=self._c(colour, alpha), width=max(1, round(width * SS)))
        self.g.ellipse(box, outline=self._c(colour, alpha * 0.8), width=max(1, round(width * SS * 2.2)))

    def crack(self, points, width: float, colour, alpha: float) -> None:
        if alpha <= 0 or len(points) < 2:
            return
        pts = [(self.cx + x * SS, self.cy + y * SS) for x, y in points]
        self.d.line(pts, fill=self._c(colour, alpha), width=max(1, round(width * SS)), joint="curve")

    def rounded(self, w: float, h: float, r: float, width: float, colour, alpha: float) -> None:
        if alpha <= 0:
            return
        box = (self.cx - w / 2 * SS, self.cy - h / 2 * SS, self.cx + w / 2 * SS, self.cy + h / 2 * SS)
        self.d.rounded_rectangle(box, r * SS, outline=self._c(colour, alpha), width=max(1, round(width * SS)))
        self.g.rounded_rectangle(box, r * SS, outline=self._c(colour, alpha * 0.8), width=max(1, round(width * SS * 2.2)))

    def finish(self) -> Image.Image:
        """Glow behind, a dark rim round the shapes, then down to the real size."""
        glow = self.glow.filter(ImageFilter.GaussianBlur(3 * SS))
        alpha = self.img.getchannel("A")
        rim_a = alpha.filter(ImageFilter.MaxFilter(2 * SS + 1)).point(lambda v: v * 0.42)
        rim = Image.new("RGBA", self.img.size, (*RIM, 0))
        rim.putalpha(rim_a)
        out = Image.alpha_composite(glow, rim)
        out = Image.alpha_composite(out, self.img)
        return out.resize((self.w, self.h), Image.LANCZOS)


# --- the styles: (t from 0 to 1, the frame) -> draws on the frame -----------------------------------------

def tap(t, f):  # anything else: a quick ring and a few sparks
    e = ease_out(t)
    f.flash(t, 6, 0.3)
    f.ring(5 + 20 * e, 3.2 * (1 - e) + 0.8, WHITE, fade(t, 0.25))
    f.lines(6, t, 6, 30, 9, 3, (GOLD, WHITE), 1, jitter=0, offset=30)


def tab(t, f):  # a slot tab: brackets snapping out to the sides, a flash between them
    e = ease_out(t)
    f.flash(t, 9, 0.35)
    for s in (-1, 1):
        x = s * (6 + 22 * e)
        a = fade(t, 0.35)
        f.poly([(x, -13 + 4 * e), (x + s * 3.4, -11 + 4 * e), (x + s * 5.5, 0), (x + s * 3.4, 11 - 4 * e),
                (x, 13 - 4 * e), (x + s * 2.4, 0)], WHITE, a)
    f.poly([(-26 * e, 15), (26 * e, 15), (22 * e, 17.4), (-22 * e, 17.4)], GOLD, fade(t, 0.3))


def sort(t, f):  # Substat 1 and its options: ripples, like a drop in water
    for k, lag in enumerate((0.0, 0.2, 0.4)):
        u = (t - lag) / (1 - lag)
        if u <= 0:
            continue
        e = ease_out(u)
        f.ring(3 + 30 * e, 2.0 - k * 0.4, CYAN if k else WHITE, fade(u, 0.15) * (1 - k * 0.2))
    f.disc(4 * (1 - t * 2.5), WHITE, 1 - t * 2.5)


def item(t, f):  # a gear item: picked up and lifted, so it glints in the hand (the effect follows the fingertip)
    e = ease_out(t)
    f.flash(t, 12, 0.18, GOLD)
    size = 26 * math.sin(min(1.0, t * 1.4) * math.pi) + 4
    f.star(0, 0, size, 4, 0.16, 45 * e, WHITE, fade(t, 0.5))
    f.star(0, 0, size * 0.6, 4, 0.25, 45 * e + 45, GOLD, fade(t, 0.45))
    if t < 0.4:
        f.ring(6 + 16 * t / 0.4, 2.2 * (1 - t / 0.4) + 0.5, GOLD, 1 - t / 0.4)
    rnd = random.Random(7)
    for i in range(9):  # sparkles shaken loose: out a little, then drifting up
        a = math.radians(i * 40 + rnd.uniform(-15, 15))
        r = (8 + 20 * e) * rnd.uniform(0.7, 1.2)
        x, y = math.cos(a) * r, math.sin(a) * r * 0.6 - 26 * t * rnd.uniform(0.6, 1.2)
        s = 4 * (1 - t) * rnd.uniform(0.7, 1.2)
        f.star(x, y, s, 4, 0.3, 0, WHITE if i % 2 else GOLD, fade(t, 0.3))


def card(t, f):  # a hero card: its frame lights up and grows
    e = ease_out(t)
    a = fade(t, 0.3)
    if t < 0.25:
        f.rounded(30 + 20 * t, 40 + 20 * t, 6, 6, WHITE, 1 - t * 4)
    f.rounded(34 + 50 * e, 44 + 40 * e, 6, 2.6 * (1 - e) + 0.7, WHITE, a)
    f.rounded(26 + 30 * e, 34 + 26 * e, 5, 1.4, BLUE, a * 0.8)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = sx * (17 + 27 * e), sy * (22 + 22 * e)
            f.star(x, y, 4.5 * (1 - t), 4, 0.3, 0, WHITE, a)


def menu(t, f):  # the lobby's menu, Hero, the page icons: four squares flying apart
    e = ease_out(t)
    a = fade(t, 0.35)
    f.flash(t, 8, 0.25, BLUE)
    f.ring(5 + 26 * e, 2.4 * (1 - e) + 0.6, BLUE, a)
    for i in range(4):
        ang = math.radians(45 + 90 * i)
        r = 5 + 24 * e
        x, y, s = math.cos(ang) * r, math.sin(ang) * r, 5.5 * (1 - t * 0.7)
        rot = math.radians(90 * e)
        pts = [(x + math.cos(rot + math.pi / 2 * k + math.pi / 4) * s, y + math.sin(rot + math.pi / 2 * k + math.pi / 4) * s)
               for k in range(4)]
        f.poly(pts, WHITE if i % 2 else BLUE, a)


def back(t, f):  # "<": chevrons sweeping left
    for k in range(3):
        u = t * 1.3 - k * 0.15
        if u <= 0 or u >= 1:
            continue
        x = 14 - 46 * ease_out(u)
        f.chevron(x, 0, 11 - k * 1.5, 5.5 - k, WHITE if k == 0 else CYAN, fade(u, 0.3) * (1 - k * 0.2), left=True)
    f.ring(4 + 14 * ease_out(t), 1.6, WHITE, fade(t, 0.2))


def go(t, f):  # buttons that lead on (Manage Equipment, the green Search): a green burst and chevrons ahead
    e = ease_out(t)
    f.flash(t, 12)
    f.ring(8 + 30 * e, 4 * (1 - e) + 0.8, GREEN, fade(t, 0.25))
    f.lines(8, t, 10, 46, 16, 5, (GREEN, WHITE), 5)
    for k in range(2):
        u = t * 1.2 - k * 0.18
        if 0 < u < 1:
            f.chevron(10 + 40 * ease_out(u), 0, 11 - k * 2, 5.5 - k, WHITE if k == 0 else GREEN, fade(u, 0.3),
                      left=False)


def change(t, f):  # Change, pushed with the palm (facing right; mirrored when the figure faces left): the button
    # gives in (a ring closing on the spot), then the push goes on through it as a shockwave and a cone of
    # speed lines ahead of the hand
    e = ease_out(t)
    if t < 0.2:
        u = t / 0.2
        f.ring(22 - 13 * u, 3 + 2 * u, WHITE, 1 - u * 0.5)
        f.disc(14 * u, WHITE, 0.9)
    f.flash(t, 18, 0.3)
    if t >= 0.1:
        u = (t - 0.1) / 0.9
        w = ease_out(u)
        ahead = f.cx + 14 * w * SS  # the shockwave is carried on by the push
        f.ring(10 + 50 * w, 8 * (1 - w) + 1, GREEN, fade(u, 0.25), cx=ahead)
        f.ring(6 + 34 * ease_out(u * 1.3), 2.4, WHITE, fade(u, 0.15), cx=ahead)
        f.lines(9, u, 12, 78, 38, 8, (WHITE, GREEN, GOLD), 3, jitter=6, offset=-48, spread=96)
        f.lines(4, u, 10, 34, 12, 4, (GREEN,), 9, jitter=10, offset=150, spread=60)  # a little kicked back


def dialog(t, f):  # the confirm dialog's Change: slammed from above (Peira's wrench, the stickman's stamp): a heavy
    # hit on a surface: a flat starburst, shock rings running along the surface, cracks, debris thrown up that
    # falls back, and dust puffing out to the sides
    e = ease_out(t)
    f.flash(t, 30, 0.2)
    if t < 0.5:
        s = 1 + 0.3 * math.sin(t * math.pi * 2)
        burst = fade(t, 0.15)
        for r, inner, rot, colour in ((46, 0.5, 7, AMBER), (34, 0.5, 22, GOLD), (20, 0.6, 7, WHITE)):
            pts = []
            for i in range(24):
                rr = r * s * (1 if i % 2 == 0 else inner)
                a = math.radians(rot + i * 15)
                pts.append((math.cos(a) * rr * 1.25, math.sin(a) * rr * 0.8))
            f.poly(pts, colour, burst)
    for k, lag in enumerate((0.0, 0.15)):  # shock rings along the surface
        u = (t - lag) / (1 - lag)
        if u > 0:
            w = ease_out(u)
            f.oval(16 + 80 * w, 5 + 22 * w, 7 * (1 - w) + 1, GOLD if k == 0 else WHITE, fade(u, 0.3), dy=6)
    rnd = random.Random(5)
    for i in range(7):  # cracks: jagged, out along the surface and a little down
        side = -1 if i % 2 else 1
        ang = math.radians(rnd.uniform(-25, 35))
        length = (30 + rnd.uniform(0, 30)) * ease_out(t * 3)
        pts, x, y = [(0, 4)], 0.0, 4.0
        for _ in range(4):
            step = length / 4
            x += side * math.cos(ang) * step + rnd.uniform(-3, 3)
            y += math.sin(ang) * step * 0.5 + rnd.uniform(-2, 2)
            pts.append((x, y))
        f.crack(pts, 2.2, RIM, fade(t, 0.45) * 0.9)
        f.crack(pts, 1.0, GOLD, fade(t, 0.35) * 0.8)
    f.lines(10, t, 24, 88, 32, 8, (WHITE, AMBER, GOLD), 11, jitter=8, offset=-170, spread=160)  # upwards
    for i in range(12):  # debris: thrown up, then falling
        ang = math.radians(rnd.uniform(-160, -20))
        v = rnd.uniform(46, 80)
        x = math.cos(ang) * v * e
        y = math.sin(ang) * v * e + 70 * t * t
        f.star(x, y, 4.2 * (1 - t * 0.6), 4, 0.45, rnd.uniform(0, 90) + 200 * t, GOLD if i % 3 else WHITE,
               fade(t, 0.5))
    for side in (-1, 1):  # dust puffing out low to the sides
        for k in range(3):
            u = t * 1.2 - k * 0.12
            if 0 < u < 1:
                w = ease_out(u)
                f.disc(7 + 8 * w, DUST, 0.55 * fade(u, 0.3), cx=f.cx + side * (14 + 52 * w + k * 9) * SS,
                       cy=f.cy + (10 - 6 * w - k * 3) * SS, glow=False)


# name: (draw, frames, fps, (w, h)); the centre is the middle of the frame: the click point
STYLES = {
    "tap": (tap, 6, 30, (64, 64)),
    "tab": (tab, 6, 30, (72, 48)),
    "sort": (sort, 9, 30, (80, 80)),
    "item": (item, 9, 30, (96, 96)),
    "card": (card, 8, 30, (112, 112)),
    "menu": (menu, 7, 30, (80, 80)),
    "back": (back, 8, 30, (96, 48)),
    "go": (go, 8, 30, (112, 96)),
    "change": (change, 10, 30, (160, 144)),
    "dialog": (dialog, 12, 30, (224, 192)),
}
# drawn for a figure facing right: mirrored when it faces left (the push goes the way the figure faces)
DIRECTIONAL = ("change", "go")
# drawn where the fingertip is while the click animation plays (the item is picked up and lifted)
FOLLOW = ("item",)
USED_FOR = {
    "tap": "any other click (Search, Cancel, ✖, filters, closing a list)",
    "tab": "the six slot tabs on Manage Equipment",
    "sort": "Substat 1, its options and ▼",
    "item": "picking a gear item",
    "card": "a hero card in the hero list",
    "menu": "the lobby's menu, Hero in it, the hero screen's page icons",
    "back": "the \"<\" back button",
    "go": "Manage Equipment and the green Search",
    "change": "Change",
    "dialog": "the confirm dialog's Change, and Confirm on the quit question",
}


def render(name: str) -> list[Image.Image]:
    draw, frames, _, (w, h) = STYLES[name]
    out = []
    for i in range(frames):
        f = Frame(w, h)
        draw(i / frames, f)
        out.append(f.finish())
    return out


def build(out: Path = OUT) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    info = {"format": 1, "author": "E7 Gear Equipper", "license": "MIT", "styles": {}}
    for name, (_, frames, fps, (w, h)) in STYLES.items():
        strip = Image.new("RGBA", (w * frames, h))
        for i, im in enumerate(render(name)):
            strip.paste(im, (i * w, 0))
        # 256 colours with see-through (png.py reads palette + tRNS): a fifth of the size, looks the same
        strip.quantize(256, method=Image.Quantize.FASTOCTREE).save(out / f"{name}.png", optimize=True)
        info["styles"][name] = {"file": f"{name}.png", "frames": frames, "fps": fps, "frameSize": [w, h],
                                "directional": name in DIRECTIONAL, "follow": name in FOLLOW,
                                "usedFor": USED_FOR[name]}
    (out / "impact.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return info


def preview(folder: Path) -> None:
    """sheet.png (every frame, on dark and light) and preview.gif (each style playing, dark and light)."""
    folder.mkdir(parents=True, exist_ok=True)
    cell = 200
    names = list(STYLES)
    rendered = {n: render(n) for n in names}
    most = max(len(v) for v in rendered.values())
    sheet = Image.new("RGBA", (cell * most, cell * len(names) * 2), (0, 0, 0, 255))
    for row, n in enumerate(names):
        for bg_i, bg in enumerate(((24, 30, 48), (226, 222, 210))):
            y = (row * 2 + bg_i) * cell
            ImageDraw.Draw(sheet).rectangle((0, y, cell * most, y + cell), fill=(*bg, 255))
            for i, im in enumerate(rendered[n]):
                sheet.alpha_composite(im, (i * cell + (cell - im.width) // 2, y + (cell - im.height) // 2))
    sheet.save(folder / "sheet.png")
    cols = 5
    w, h = cell * cols, cell * 2 * math.ceil(len(names) / cols)
    gif = []
    for step in range(30):  # 1 s at 30 fps, each style played once then empty
        canvas = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(canvas)
        for k, n in enumerate(names):
            x, y = (k % cols) * cell, (k // cols) * cell * 2
            d.rectangle((x, y, x + cell, y + cell), fill=(24, 30, 48, 255))
            d.rectangle((x, y + cell, x + cell, y + 2 * cell), fill=(226, 222, 210, 255))
            d.text((x + 6, y + 4), n, fill=(255, 255, 255, 255))
            frames = rendered[n]
            if step < len(frames):
                im = frames[step]
                for dy in (0, cell):
                    canvas.alpha_composite(im, (x + (cell - im.width) // 2, y + dy + (cell - im.height) // 2))
        gif.append(canvas.convert("RGB"))
    gif[0].save(folder / "preview.gif", save_all=True, append_images=gif[1:], duration=33, loop=0)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--preview", type=Path)
    args = ap.parse_args()
    build(args.out)
    if args.preview:
        preview(args.preview)


if __name__ == "__main__":
    main()
