"""Chibi rig: moves a character's parts through the fourteen animations and writes a chibi pack.

    py -3.15 tools/chibi/rig.py build tools/chibi/placeholder --out src/e7ge/chibi/placeholder --preview build/chibi

A character is a folder with rig.json (bones, pivots, points; see tools/chibi/README.md) and one PNG per part,
each the size of the whole frame with the part where it sits in the rest pose. The animations are in
animations.py, the effects and props in fx/. The pack is pack.json plus one PNG strip per animation.

Development only: needs Pillow (`py -3.15 -m pip install pillow`). The app itself never imports this.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from animations import ANIMATIONS, Anim  # noqa: E402

FX_DIR = HERE / "fx"
STANDARD_BONES = ("root", "torso", "head", "arm_f", "arm_b", "leg_f", "leg_b")
JOINT_BONES = ("forearm_f", "forearm_b", "shin_f", "shin_b")  # elbows and knees: optional, all four or none
STANDARD_POINTS = ("tip", "hand_f", "head_top", "head_side", "back", "front", "feet", "foot_f", "foot_b")
DEFAULTS = {"rot": 0.0, "x": 0.0, "y": 0.0, "sx": 1.0, "sy": 1.0}
PACK_FORMAT = 1
DASH_AT = 1 / 3  # trips longer than this share of the game's width are dashed (a setting can override it)


class RigError(ValueError):
    pass


# ---- 2D affine maths: (a, b, c, d, e, f) is the matrix [[a, b, c], [d, e, f], [0, 0, 1]] ---------------------

IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def mul(m, n):
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return (a * g + b * j, a * h + b * k, a * i + b * l + c, d * g + e * j, d * h + e * k, d * i + e * l + f)


def translate(x, y):
    return (1.0, 0.0, x, 0.0, 1.0, y)


def rotate(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (c, -s, 0.0, s, c, 0.0)


def scale(sx, sy):
    return (sx, 0.0, 0.0, 0.0, sy, 0.0)


def invert(m):
    a, b, c, d, e, f = m
    det = a * e - b * d
    if abs(det) < 1e-12:
        raise RigError("a part was scaled to nothing")
    ia, ib, id_, ie = e / det, -b / det, -d / det, a / det
    return (ia, ib, -(ia * c + ib * f), id_, ie, -(id_ * c + ie * f))


def apply(m, p):
    a, b, c, d, e, f = m
    return (a * p[0] + b * p[1] + c, d * p[0] + e * p[1] + f)


def local(pivot, ch):
    """Turn and scale around the pivot, then move by (x, y)."""
    px, py = pivot
    m = translate(px + ch["x"], py + ch["y"])
    m = mul(m, rotate(ch["rot"]))
    m = mul(m, scale(ch["sx"], ch["sy"]))
    return mul(m, translate(-px, -py))


# ---- keyframes -------------------------------------------------------------------------------------------------

def sample(track, frame: float, default: float) -> float:
    """A track's value on a frame: a constant, or keys eased between."""
    if track is None:
        return default
    if isinstance(track, (int, float)):
        return float(track)
    ks = sorted(track)
    if frame <= ks[0][0]:
        return float(ks[0][1])
    for (t0, v0), (t1, v1) in zip(ks, ks[1:]):
        if t0 <= frame <= t1:
            u = 0.0 if t1 == t0 else (frame - t0) / (t1 - t0)
            u = (1 - math.cos(math.pi * u)) / 2
            return v0 + (v1 - v0) * u
    return float(ks[-1][1])


def channels(tracks: dict, frame: float, alpha: float) -> dict:
    out = {k: sample(tracks.get(k), frame, v) for k, v in DEFAULTS.items()}
    out["a"] = sample(tracks.get("a"), frame, alpha)
    return out


def face_on(anim: Anim, frame: int) -> str:
    face = "base"
    for f in sorted(anim.faces):
        if f <= frame:
            face = anim.faces[f]
    return face


# ---- characters --------------------------------------------------------------------------------------------------

def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RigError(f"can't read {path}: {e}") from e


def load_character(folder: Path) -> dict:
    """rig.json of a character, checked: standard bones and points, parents before children, images found."""
    folder = Path(folder)
    rig = load_json(folder / "rig.json")
    bones = rig.get("bones") or {}
    missing = [b for b in STANDARD_BONES if b not in bones]
    if missing:
        raise RigError(f"rig.json lacks the bones {', '.join(missing)}")
    for name, bone in bones.items():
        if name != "root" and bone.get("parent") not in bones:
            raise RigError(f"bone {name}: parent {bone.get('parent')!r} is not a bone")
        if len(bone.get("pivot") or ()) != 2:
            raise RigError(f"bone {name}: pivot must be [x, y]")
        for img in [bone.get("image"), *(bone.get("faces") or {}).values()]:
            if img and not (folder / img).is_file():
                raise RigError(f"bone {name}: {img} not found")
    points = rig.get("points") or {}
    missing = [p for p in STANDARD_POINTS if p not in points]
    if missing:
        raise RigError(f"rig.json lacks the points {', '.join(missing)}")
    for name, pt in points.items():
        if pt.get("bone") not in bones or len(pt.get("at") or ()) != 2:
            raise RigError(f"point {name}: needs a bone and at: [x, y]")
    joints = [b for b in JOINT_BONES if b in bones]
    if joints and len(joints) != len(JOINT_BONES):
        raise RigError(f"rig.json has some joint bones but not {', '.join(b for b in JOINT_BONES if b not in bones)}")
    for lower, upper in (("forearm_f", "arm_f"), ("forearm_b", "arm_b"), ("shin_f", "leg_f"), ("shin_b", "leg_b")):
        if joints and bones[lower].get("parent") != upper:
            raise RigError(f"bone {lower}: its parent must be {upper}")
    rig["jointed"] = bool(joints)
    plant = rig.get("plant") or {}
    if not isinstance(plant, dict):
        raise RigError('plant must be {"bone": "point", ...}')
    for name, pt in plant.items():
        if not isinstance(pt, str):
            raise RigError(f"plant: {name} needs a point's name")
        if name not in bones or name == "root":
            raise RigError(f"plant: {name} is not a bone")
        if points.get(pt, {}).get("bone") != name:
            raise RigError(f"plant: {name} needs a point on that bone, not {pt!r}")
    rig["plant"] = plant
    outline = rig.get("outline")
    if outline is not None:
        width, colour = outline.get("width"), outline.get("colour")
        if not isinstance(width, (int, float)) or not 0 < width <= 4:
            raise RigError("outline: width must be a number of pixels, over 0 and up to 4")
        if not isinstance(colour, list) or len(colour) not in (3, 4) or not all(type(c) is int and 0 <= c <= 255 for c in colour):
            raise RigError("outline: colour must be [r, g, b] or [r, g, b, a], 0 to 255")
    rig["order"] = _parents_first(bones)
    rig["folder"] = folder
    rig.setdefault("size", 128)
    rig.setdefault("scale", 4)
    return rig


def _parents_first(bones: dict) -> list[str]:
    order, seen = [], set()

    def visit(name, path=()):
        if name in seen:
            return
        if name in path:
            raise RigError(f"bone {name} is its own ancestor")
        parent = bones[name].get("parent")
        if parent:
            visit(parent, (*path, name))
        seen.add(name)
        order.append(name)

    for name in bones:
        visit(name)
    return order


def load_fx() -> dict:
    fx = load_json(FX_DIR / "fx.json")
    fx["folder"] = FX_DIR
    return fx


# ---- posing ------------------------------------------------------------------------------------------------------

def pose(rig: dict, fx: dict, anim: Anim, frame: int) -> dict:
    """World matrices (in frame pixels) of every bone and effect on this frame, plus each one's opacity."""
    bones = rig["bones"]
    jointed = rig.get("jointed", False)
    world, alpha = {}, {}
    for name in rig["order"]:
        ch = channels(anim.track(name, jointed), frame, 1.0)
        parent = bones[name].get("parent")
        m = local(bones[name]["pivot"], ch)
        world[name] = mul(world[parent], m) if parent else m
        if name in rig.get("plant", {}):
            world[name] = _planted(rig, name, world[parent], ch)
        alpha[name] = ch["a"] * (alpha[parent] if parent else 1.0)
    fx_world = {}
    for name, spec in anim.fx.items():
        part = fx["parts"].get(name)
        if not part:
            raise RigError(f"{anim.name}: no effect called {name}")
        ch = channels(spec, frame, 0.0)
        at = point(rig, fx, world, fx_world, spec["at"])
        ox, oy = part["origin"]
        own = mul(translate(ch["x"], ch["y"]), mul(rotate(ch["rot"]), scale(ch["sx"], ch["sy"])))
        if part.get("follow") == "bone":
            bone_m = world[rig["points"][spec["at"]]["bone"]]
            lx, ly = rig["points"][spec["at"]]["at"]
            m = mul(bone_m, mul(translate(lx, ly), own))
        else:
            m = mul(translate(*at), own)
        fx_world[name] = (mul(m, translate(-ox, -oy)), ch["a"])
    return {"bones": world, "alpha": alpha, "fx": fx_world}


def _planted(rig: dict, name: str, parent_m, ch: dict):
    """The bone's world matrix, bent back at its joint (a knee) just enough that its point (the foot) doesn't go
    below the ground: the rest pose's feet line. A crouch or a bounce then bends the knees instead of pushing
    the feet through the floor. Feet above the ground (a jump, a stride) are left alone."""
    pivot = rig["bones"][name]["pivot"]
    at = rig["points"][rig["plant"][name]]["at"]
    ground = rig["bones"]["root"]["pivot"][1] + 1e-6

    def bent(extra: float):
        m = mul(parent_m, local(pivot, {**ch, "rot": ch["rot"] + extra}))
        return m, apply(m, at)[1]

    m, y = bent(0.0)
    if y <= ground:
        return m
    best, before = (y, 0.0), 0.0
    for step in range(1, 81):  # up to 160 degrees, 2 at a time, then halved down to the exact bend
        extra = 2.0 * step
        m, y = bent(extra)
        if y <= ground:
            lo, hi = before, extra
            for _ in range(24):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if bent(mid)[1] <= ground else (mid, hi)
            return bent(hi)[0]
        if y < best[0]:
            best = (y, extra)
        before = extra
    return bent(best[1])[0]  # can't reach the ground (the thigh itself is below it): as high as it goes


def point(rig: dict, fx: dict, world: dict, fx_world: dict, name: str):
    """Where a named point is on this frame: a character point, or "<effect>.<point>" of a prop placed earlier."""
    if "." in name:
        part_name, pt = name.split(".", 1)
        if part_name not in fx_world:
            raise RigError(f"{name}: the effect {part_name} isn't placed (list it before what uses it)")
        try:
            local_pt = fx["parts"][part_name]["points"][pt]
        except KeyError:
            raise RigError(f"{name}: no such point") from None
        return apply(fx_world[part_name][0], local_pt)
    spec = rig["points"].get(name)
    if not spec:
        raise RigError(f"no point called {name}")
    return apply(world[spec["bone"]], spec["at"])


def hotspot(rig: dict, fx: dict, anim: Anim, frame: int) -> tuple[float, float]:
    p = pose(rig, fx, anim, frame)
    return point(rig, fx, p["bones"], p["fx"], anim.hotspot)


# ---- drawing (Pillow) --------------------------------------------------------------------------------------------

class Images:
    """Part pictures, loaded once and kept premultiplied (RGBa) so turned edges don't get dark fringes."""

    def __init__(self):
        from PIL import Image
        self.Image = Image
        self._cache = {}

    def get(self, path: Path):
        if path not in self._cache:
            im = self.Image.open(path)
            im.load()
            self._cache[path] = im.convert("RGBA").convert("RGBa")
        return self._cache[path]


def render_frame(rig: dict, fx: dict, anim: Anim, frame: int, images: Images):
    """One frame at the rig's size (128 px), drawn at `scale` times that size and shrunk for smooth edges."""
    Image = images.Image
    size, ss = rig["size"], rig["scale"]
    p = pose(rig, fx, anim, frame)
    layers = []
    face = face_on(anim, frame)
    for name in rig["order"]:
        bone = rig["bones"][name]
        img = bone.get("image")
        if face != "base" and (bone.get("faces") or {}).get(face):
            img = bone["faces"][face]
        if img:
            layers.append((bone.get("z", 0), rig["folder"] / img, p["bones"][name], p["alpha"][name], True))
    for name, (m, a) in p["fx"].items():
        part = fx["parts"][name]
        layers.append((part.get("z", 0), fx["folder"] / part["image"], m, a, False))

    canvas = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    body = None  # the figure's own coverage (effects left out), for the outline
    for _, path, m, a, is_body in sorted(layers, key=lambda layer: layer[0]):
        if a <= 0.001:
            continue
        src = images.get(path)
        src_ss = src.width / size  # parts may come at another scale than the canvas
        # canvas pixel -> frame pixel -> part's frame pixel -> part pixel
        to_part = mul(scale(src_ss, src_ss), mul(invert(m), scale(1 / ss, 1 / ss)))
        part = src.transform(canvas.size, Image.Transform.AFFINE, to_part, resample=Image.Resampling.BICUBIC)
        part = part.convert("RGBA")
        if a < 0.999:
            part.putalpha(part.getchannel("A").point(lambda v: round(v * a)))
        if is_body and rig.get("outline"):
            from PIL import ImageChops
            cover = part.getchannel("A")
            body = cover if body is None else ImageChops.lighter(body, cover)
        canvas.alpha_composite(part)
    if body is not None:
        canvas = _outlined(canvas, body, rig["outline"], ss)
    return canvas.convert("RGBa").resize((size, size), Image.Resampling.LANCZOS).convert("RGBA")


def _outlined(canvas, body, outline: dict, ss: int):
    """A thin rim of `colour` around the figure, drawn behind it, so a dark figure still shows on the game's
    dark screens. Round: the coverage blurred and cut at a low level, which widens it evenly in every direction."""
    from PIL import Image, ImageFilter
    r = outline["width"] * ss
    grown = body.filter(ImageFilter.GaussianBlur(r * 0.55)).point(lambda v: min(255, v * 9))
    colour = list(outline["colour"])
    opacity = colour[3] / 255 if len(colour) == 4 else 1.0
    rim = Image.new("RGBA", canvas.size, (*colour[:3], 255))
    rim.putalpha(grown.point(lambda v: round(v * opacity)))
    rim.alpha_composite(canvas)
    return rim


# ---- the pack ----------------------------------------------------------------------------------------------------

def foot_travel(rig: dict, fx: dict, anim: Anim) -> float:
    """How far the figure must move in one loop so the planted foot doesn't slide: the front foot's swing, twice."""
    xs = [point(rig, fx, pose(rig, fx, anim, f)["bones"], {}, "foot_f")[0] for f in range(anim.frames)]
    return round(2 * (max(xs) - min(xs)), 1)


def pack_info(rig: dict, fx: dict, animations=ANIMATIONS) -> dict:
    """pack.json for a character (pure maths, no images)."""
    anims = {}
    for anim in animations:
        entry = {"file": f"{anim.name}.png", "frames": anim.frames, "fps": anim.fps, "play": anim.play,
                 "group": anim.group, "usedFor": anim.used_for,
                 "hotspots": [[round(v, 1) for v in hotspot(rig, fx, anim, f)] for f in range(anim.frames)]}
        if anim.act is not None:
            entry["act"] = anim.act
        if anim.name == "pull":
            entry["reverseFor"] = "up"
        if anim.name in ("walk", "dash"):
            travel = foot_travel(rig, fx, anim)
            entry["travel"] = travel
            entry["speed"] = round(travel * anim.fps / anim.frames, 1)
        anims[anim.name] = entry
    idle = ANIMATIONS[0]
    return {
        "format": PACK_FORMAT,
        "name": rig.get("name", rig["folder"].name),
        "author": rig.get("author", ""),
        "license": rig.get("license", ""),
        "frameSize": [rig["size"], rig["size"]],
        "facing": "right",
        "hotspot": [round(v, 1) for v in hotspot(rig, fx, idle, 0)],
        "feet": [round(v, 1) for v in point(rig, fx, pose(rig, fx, idle, 0)["bones"], {}, "feet")],
        "dashAt": round(DASH_AT, 3),
        "animations": anims,
    }


def dumps(info: dict) -> str:
    """pack.json text: indented, but lists of numbers kept on one line."""
    text = json.dumps(info, indent=1)
    return re.sub(r"\[[\d\s.,\-\[\]]*\]", lambda m: re.sub(r"\s+", "", m.group(0)).replace(",", ", "), text) + "\n"


def build(character: Path, out: Path, animations=ANIMATIONS) -> dict:
    """Writes pack.json and one strip per animation into `out`; returns pack.json's content."""
    rig, fx = load_character(character), load_fx()
    info = pack_info(rig, fx, animations)
    images = Images()
    out.mkdir(parents=True, exist_ok=True)
    size = rig["size"]
    for anim in animations:
        strip = images.Image.new("RGBA", (size * anim.frames, size), (0, 0, 0, 0))
        for f in range(anim.frames):
            strip.alpha_composite(render_frame(rig, fx, anim, f, images), (f * size, 0))
        strip.save(out / f"{anim.name}.png", optimize=True)
    (out / "pack.json").write_text(dumps(info), encoding="utf-8")
    return info


# ---- previews ----------------------------------------------------------------------------------------------------

BG = (15, 19, 32)
PANEL = (23, 28, 44)
GROUND = (44, 52, 77)
TEXT = (232, 233, 241)
MUTED = (152, 160, 184)
CLICK = (228, 72, 77)


def _font(Image, size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def preview(pack_dir: Path, out: Path, zoom: int = 2, columns: int = 5, tick_fps: int = 24, seconds: float = 3.0):
    """preview.gif (all animations playing in a grid, the click point flashing on the act frame) and
    sheet.png (every frame of every animation, one row each) for checking the moves."""
    from PIL import Image, ImageDraw
    info = load_json(pack_dir / "pack.json")
    size = info["frameSize"][0]
    names = list(info["animations"])
    strips = {n: Image.open(pack_dir / info["animations"][n]["file"]).convert("RGBA") for n in names}
    cell, label_h, pad = size * zoom, 22, 8
    rows = math.ceil(len(names) / columns)
    width, height = columns * (cell + pad) + pad, rows * (cell + label_h + pad) + pad
    font = _font(Image, 14)
    out.mkdir(parents=True, exist_ok=True)

    def frame_of(entry, t):
        n = entry["frames"]
        f = int(t * entry["fps"])
        if entry["play"] == "loop":
            return f % n
        # once / hold: play, rest on the last frame for a moment, start over
        cycle = n + max(4, entry["fps"] // 2)
        return min(f % cycle, n - 1)

    frames, palette = [], None
    for tick in range(int(seconds * tick_fps)):
        t = tick / tick_fps
        im = Image.new("RGB", (width, height), BG)
        d = ImageDraw.Draw(im)
        for i, name in enumerate(names):
            entry = info["animations"][name]
            x0 = pad + (i % columns) * (cell + pad)
            y0 = pad + (i // columns) * (cell + label_h + pad)
            d.rounded_rectangle((x0, y0, x0 + cell, y0 + cell + label_h), 6, fill=PANEL)
            ground = y0 + round(info["feet"][1] * zoom)
            d.line((x0 + 6, ground, x0 + cell - 6, ground), fill=GROUND, width=2)
            f = frame_of(entry, t)
            sprite = strips[name].crop((f * size, 0, (f + 1) * size, size)).resize((cell, cell), Image.Resampling.NEAREST)
            im.paste(sprite, (x0, y0), sprite)
            if entry.get("act") == f:
                hx, hy = entry["hotspots"][f]
                cx, cy = x0 + hx * zoom, y0 + hy * zoom
                d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), outline=CLICK, width=2)
                d.line((cx - 8, cy, cx + 8, cy), fill=CLICK)
                d.line((cx, cy - 8, cx, cy + 8), fill=CLICK)
            d.text((x0 + 8, y0 + cell + 3), name.capitalize(), fill=TEXT, font=font)
            d.text((x0 + cell - 8, y0 + cell + 3), entry["play"], fill=MUTED, font=font, anchor="ra")
        if palette is None:
            palette = im.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
        frames.append(im.quantize(palette=palette, dither=Image.Dither.NONE))
    frames[0].save(out / "preview.gif", save_all=True, append_images=frames[1:], duration=round(1000 / tick_fps),
                   loop=0, optimize=True)

    longest = max(info["animations"][n]["frames"] for n in names)
    lw = 90
    sheet = Image.new("RGB", (lw + longest * cell, len(names) * cell), BG)
    d = ImageDraw.Draw(sheet)
    for r, name in enumerate(names):
        entry = info["animations"][name]
        d.text((8, r * cell + cell // 2), name, fill=TEXT, font=font, anchor="lm")
        for f in range(entry["frames"]):
            x0, y0 = lw + f * cell, r * cell
            d.rectangle((x0, y0, x0 + cell - 1, y0 + cell - 1), fill=PANEL if f % 2 == 0 else BG)
            sprite = strips[name].crop((f * size, 0, (f + 1) * size, size)).resize((cell, cell), Image.Resampling.NEAREST)
            sheet.paste(sprite, (x0, y0), sprite)
            hx, hy = entry["hotspots"][f]
            colour = CLICK if entry.get("act") == f else MUTED
            cx, cy = x0 + hx * zoom, y0 + hy * zoom
            d.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), outline=colour, width=2)
    sheet.save(out / "sheet.png", optimize=True)
    return out / "preview.gif", out / "sheet.png"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="turn a character's parts into a chibi pack")
    b.add_argument("character", type=Path, help="folder with rig.json and the parts")
    b.add_argument("--out", type=Path, required=True, help="folder for pack.json and the strips")
    b.add_argument("--preview", type=Path, help="also write preview.gif and sheet.png here")
    p = sub.add_parser("preview", help="preview.gif and sheet.png of an existing pack")
    p.add_argument("pack", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            info = build(args.character, args.out)
            print(f"{info['name']}: {len(info['animations'])} animations -> {args.out}")
            if args.preview:
                for f in preview(args.out, args.preview):
                    print(f)
        else:
            for f in preview(args.pack, args.out):
                print(f)
    except RigError as e:
        sys.exit(f"rig: {e}")


if __name__ == "__main__":
    main()
