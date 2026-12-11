"""Draws the stickman's parts (the app's built-in chibi): one full-frame PNG per part, in the rest pose.

    py -3.15 tools/chibi/stickman/draw.py

A plain black stick figure with a round head and jointed limbs (shoulder, elbow, hip, knee), facing right in
the rig's 128 px frame. Every line ends in a round cap centred on its joint, so the pieces meet without a
seam however far a joint bends. The numbers below are the ones in rig.json (pivots and points); change both
together, then rebuild the pack (tools/chibi/README.md).

Development only: needs Pillow. Ours, MIT.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZE, SCALE, SUPER = 128, 4, 3  # frame px, the parts' scale (as rig.json), drawn SUPER times bigger then shrunk

INK = (22, 22, 26, 255)      # the figure
INK_BACK = (58, 58, 66, 255)  # the far arm and leg, a touch lighter so crossed limbs still read
EYE = (250, 250, 252, 255)

LIMB = 4.6   # line widths in frame px
BODY = 5.0

X = 60
HIP, KNEE, FOOT = 79.0, 98.5, 118.0
SHOULDER, ELBOW, HAND = 52.5, 68.5, 84.5
NECK = 48.0
HEAD_C, HEAD_R = (61.0, 33.0), 13.2


def canvas():
    n = SIZE * SCALE * SUPER
    return Image.new("RGBA", (n, n), (0, 0, 0, 0))


def px(v: float) -> float:
    return v * SCALE * SUPER


def line(d: ImageDraw.ImageDraw, a, b, width, colour):
    """A line with round caps (Pillow's own joints are flat)."""
    w = px(width)
    d.line([(px(a[0]), px(a[1])), (px(b[0]), px(b[1]))], fill=colour, width=round(w))
    for x, y in (a, b):
        r = w / 2
        d.ellipse((px(x) - r, px(y) - r, px(x) + r, px(y) + r), fill=colour)


def save(im: Image.Image, name: str):
    n = SIZE * SCALE
    out = HERE / "parts" / f"{name}.png"
    out.parent.mkdir(exist_ok=True)
    im.resize((n, n), Image.Resampling.LANCZOS).save(out, optimize=True)


def limb(name, a, b, colour):
    im = canvas()
    line(ImageDraw.Draw(im), a, b, LIMB, colour)
    save(im, name)


def ellipse(d, cx, cy, rx, ry, colour):
    d.ellipse((px(cx - rx), px(cy - ry), px(cx + rx), px(cy + ry)), fill=colour)


def arc_line(d, points, width, colour):
    for a, b in zip(points, points[1:]):
        line(d, a, b, width, colour)


# the eyes sit on the right of the head (the side it faces), a little above the middle
EYE_L, EYE_R, EYE_Y = 64.4, 70.8, 31.4


def head(face: str):
    im = canvas()
    d = ImageDraw.Draw(im)
    line(d, (X, NECK), (X + 0.4, HEAD_C[1] + HEAD_R - 2), BODY, INK)  # the neck, hidden under the head
    cx, cy = HEAD_C
    d.ellipse((px(cx - HEAD_R), px(cy - HEAD_R), px(cx + HEAD_R), px(cy + HEAD_R)), fill=INK)
    w = 1.3
    if face == "base":
        for ex in (EYE_L, EYE_R):
            ellipse(d, ex, EYE_Y, 1.45, 2.2, EYE)
    elif face == "blink":
        for ex in (EYE_L, EYE_R):
            line(d, (ex - 1.3, EYE_Y + 0.6), (ex + 1.3, EYE_Y + 0.6), w, EYE)
    elif face == "happy":  # ^ ^
        for ex in (EYE_L, EYE_R):
            arc_line(d, [(ex - 1.6, EYE_Y + 1), (ex, EYE_Y - 0.9), (ex + 1.6, EYE_Y + 1)], w, EYE)
    elif face == "effort":  # > <
        arc_line(d, [(EYE_L - 1.4, EYE_Y - 1.5), (EYE_L + 1.2, EYE_Y), (EYE_L - 1.4, EYE_Y + 1.5)], w, EYE)
        arc_line(d, [(EYE_R + 1.4, EYE_Y - 1.5), (EYE_R - 1.2, EYE_Y), (EYE_R + 1.4, EYE_Y + 1.5)], w, EYE)
    elif face == "think":  # looking up
        for ex in (EYE_L, EYE_R):
            ellipse(d, ex + 0.6, EYE_Y - 1.6, 1.35, 2.0, EYE)
    elif face == "confused":  # one eye wide, one squinting
        ellipse(d, EYE_L, EYE_Y - 0.3, 1.9, 2.5, EYE)
        line(d, (EYE_R - 1.3, EYE_Y + 0.4), (EYE_R + 1.3, EYE_Y - 0.4), w, EYE)
    else:
        raise ValueError(face)
    save(im, "head" if face == "base" else f"head_{face}")


def main():
    im = canvas()
    line(ImageDraw.Draw(im), (X, HIP), (X, NECK), BODY, INK)
    save(im, "torso")
    for face in ("base", "blink", "happy", "effort", "think", "confused"):
        head(face)
    limb("arm_f", (X, SHOULDER), (X, ELBOW), INK)
    limb("forearm_f", (X, ELBOW), (X, HAND), INK)
    limb("arm_b", (X, SHOULDER), (X, ELBOW), INK_BACK)
    limb("forearm_b", (X, ELBOW), (X, HAND), INK_BACK)
    limb("leg_f", (X, HIP), (X, KNEE), INK)
    limb("shin_f", (X, KNEE), (X, FOOT - LIMB / 2), INK)
    limb("leg_b", (X, HIP), (X, KNEE), INK_BACK)
    limb("shin_b", (X, KNEE), (X, FOOT - LIMB / 2), INK_BACK)
    print("parts ->", HERE / "parts")


if __name__ == "__main__":
    main()
