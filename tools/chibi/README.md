# Chibi rig

Development tools for the chibi helper: they turn a character's parts into a **chibi pack** that the app plays
over the game during runs. The app never imports these; it only reads the packs.

```
tools/chibi/
  rig.py               parts + rig.json -> pack (pack.json + one PNG strip per animation), previews
  animations.py        the fourteen animations, as keyframes
  render_parts.mjs     SVG parts sheet -> one PNG per part (only for the placeholder and the effects)
  readme_gifs.py       the README's GIFs of the stickman (docs/images/equip-animated.gif, stickman-moves.gif)
  impact.py            the click impacts the app adds over any figure, one per kind of button (Pillow)
  stickman/            the figure the app ships: draw.py (draws parts/), rig.json, with elbows and knees
  placeholder/         the hooded stand-in the app shipped before: parts.svg, rendered parts/, rig.json
  fx/                  effects and props any chibi gets: fx.svg, rendered parts/, fx.json
src/e7ge/chibi/stickman/   the stickman pack the app ships (built by rig.py, committed)
```

The app plays the stickman whenever no pack is chosen, or the chosen pack can't be used. The placeholder is
no longer in the app; build it like any character to try it as an imported pack.

## Building a pack

```bash
py -3.15 -m pip install pillow
py -3.15 tools/chibi/rig.py build tools/chibi/stickman --out src/e7ge/chibi/stickman --preview build/chibi
```

`--preview` also writes `preview.gif` (every animation playing, the click point flashing) and `sheet.png`
(every frame). `rig.py preview <pack> --out <folder>` previews a pack that already exists.

After changing `stickman/draw.py`, draw the parts again with `py -3.15 tools/chibi/stickman/draw.py` (keep its
numbers and rig.json's pivots and points the same). After changing `parts.svg` or `fx.svg`, render the parts
again (Node and Playwright with Chromium):

```bash
node tools/chibi/render_parts.mjs tools/chibi/placeholder/parts.svg tools/chibi/placeholder/parts 4
node tools/chibi/render_parts.mjs tools/chibi/fx/fx.svg tools/chibi/fx/parts 4
```

Then rebuild the stickman pack. `tests/test_chibi_rig.py` checks that the committed `pack.json` is what the
rig makes, so a change to the animations or the rig without a rebuild fails the tests.

## The README's GIFs

```bash
py -3.15 tools/chibi/readme_gifs.py            # writes docs/images/equip-animated.gif and stickman-moves.gif
```

`equip-animated.gif` plays an Equip run with the app's own player (`e7ge.chibi.player`, a made-up clock), so
trips, timing and click spots are a real run's (the pull stands still between scrolls while the app reads, as
`pause_scroll` does in a run); the Manage Equipment screen behind it is a sketch drawn with
plain shapes at the reader's measured positions (`reader/gearlist.py`). No game picture or hero art: the repo is
public. Run it again after changing the stickman or the player.

## A character (rig.json)

A folder with `rig.json` and one PNG per part. Every part PNG is the **whole frame** (128 × 128 times
`scale`, so 512 × 512 at the default 4) with the part where it sits in the rest pose, facing right. That is
what an image editor gives when each layer is exported at canvas size, so a hero picture cut into layers in
Krita needs no positioning by hand. Coordinates in `rig.json` are pixels of the 128 px frame.

```json
{
  "name": "Placeholder", "author": "...", "license": "...",
  "size": 128, "scale": 4,
  "bones": {
    "root":  {"pivot": [54, 118]},
    "torso": {"parent": "root",  "pivot": [54, 96], "image": "parts/torso.png", "z": 40},
    "head":  {"parent": "torso", "pivot": [55, 64.5], "image": "parts/head.png", "z": 50,
              "faces": {"happy": "parts/head_happy.png"}},
    ...
  },
  "points": {"tip": {"bone": "arm_f", "at": [59, 94.6]}, ...}
}
```

- **Bones** it must have: `root` (no picture; the figure's feet), `torso` (turns at the waist), `head` (at the
  neck), `arm_f` and `arm_b` (front and back arm, at the shoulder), `leg_f` and `leg_b` (at the hip). `pivot`
  is where the part turns, `z` the drawing order (higher is in front). Extra bones are allowed (a weapon, a
  cape): they have no animation of their own and move with their parent.
- **Elbows and knees** (optional, all four or none): `forearm_f` and `forearm_b` (parent: the arm, pivot at the
  elbow) and `shin_f` and `shin_b` (parent: the leg, pivot at the knee). A rig with them is *jointed*: the
  animations' `joints` tracks bend them (and re-pose a bone where a straight-limbed pose looks wrong with
  joints, like typing), and `tip`, `hand_f` and the feet points then sit on these bones.
- **plant** (optional): `{"shin_f": "foot_f", "shin_b": "foot_b"}`. On every frame each named bone is bent
  back at its joint just enough that its point doesn't go below the floor (the rest pose's feet line), so a
  crouch or a bounce bends the knees instead of pushing the feet through the floor.
- **outline** (optional): `{"width": 1.3, "colour": [246, 246, 250]}`: a rim around the figure (effects left
  out), drawn behind it, so a dark figure still shows on the game's dark screens.
- **Faces** (optional): other head pictures the animations switch to: `blink`, `happy`, `think`,
  `confused`, `effort`. A missing face keeps the normal head.
- **Points** it must have: `tip` (the fingertip of the front hand: what lands on a click), `hand_f` (the
  front palm, where the stamp is held), `head_top` and `head_side` (for "?", sweat and sparkles), `back`
  (speed lines), `front` (the keyboard, in reach of both hands), `feet`, `foot_f` and `foot_b` (soles).

## The pack (pack.json)

```json
{
  "format": 1, "name": "Placeholder", "author": "...", "license": "MIT",
  "frameSize": [128, 128], "facing": "right",
  "hotspot": [60.8, 94.5],
  "feet": [54.0, 118.0],
  "dashAt": 0.333,
  "animations": {
    "tap": {"file": "tap.png", "frames": 4, "fps": 12, "play": "once", "group": "clicking",
            "usedFor": "...", "hotspots": [[x, y], ...], "act": 2},
    ...
  }
}
```

- Each animation is one PNG strip, frames side by side, `frameSize` each, transparent background.
- `play`: `loop`, `once`, or `hold` (once, then stays on the last frame).
- `hotspots`: where the click point is on every frame, in frame pixels. `hotspot` is the one at rest
  (idle, first frame). The app lines the hotspot up with the click; facing left, the frame is mirrored, so
  x becomes `frameSize - x`.
- `act`: on click animations (pick, press, confirm, tap) and pull, the frame on which the app sends the
  click or wheel step.
- `pull` has `"reverseFor": "up"`: played forwards for scrolling a list down (positive notches), backwards
  for up.
- `walk` and `dash` have `travel` (pixels the figure moves per loop so the planted foot doesn't slide) and
  `speed` (the same per second at the pack's fps).
- `dashAt`: trips longer than this share of the game's width are dashed, shorter ones walked (a setting can
  override it).
- `feet`: the ground point, for lining the figure up with a floor in previews.

| Group | Animation | Used when | Frames | Plays |
|---|---|---|---|---|
| Moving | idle | waiting, between steps | 6 | loop |
| Moving | walk | a short trip (mirrored for walking left) | 8 | loop |
| Moving | dash | a long trip, with speed lines | 6 | loop |
| Moving | arrive | skids to a stop after a dash | 4 | once |
| Clicking | pick | picking a gear item | 6 | once |
| Clicking | press | pressing Change | 6 | once |
| Clicking | confirm | the confirm dialog's Change (a stamp) | 6 | once |
| Clicking | tap | tabs, Substat 1, cards, Search, menus, back | 4 | once |
| Scrolling | pull | one wheel step of a list | 6 | once |
| Typing | type | typing a hero name | 6 | loop |
| Moods | think | a reading had to be looked at again (idle while reading) | 6 | loop |
| Moods | point | Guide me | 4 | hold |
| Moods | cheer | a hero or the run is done | 8 | once |
| Moods | confused | a check stopped the run | 6 | once |

## In the app

`src/e7ge/chibi/` plays packs (standard library only): `pack.py` checks and loads them (frames 16 to 256 px,
up to 2 MB a picture and 8 MB in all; idle, walk and tap are required, a missing animation plays a stand-in), `player.py` times the animations so the hotspot is on the
spot on the `act` frame. Install a pack in the app with **Settings → Chibi packs**: drop the pack's folder or a .zip on the box (the
pack may sit deeper inside, e.g. your whole work folder; folders named `_…` are skipped and only pack.json and
the strips it names are copied). To see a pack over the game without clicking anything:

```bash
py -3.15 -m e7ge chibi-demo                 # the stickman
py -3.15 -m e7ge chibi-demo --chibi <id>    # an imported pack (its folder name in <data>/chibi/)
```

## Click impacts

The app adds an effect where each click lands, one per kind of button (tab, Substat 1, gear item, hero card,
menu, back, Manage Equipment/Search, Change, the confirm dialog, anything else), and on the bigger buttons
holds the click frame a moment with a little shake (`src/e7ge/chibi/impact.py`). A pack doesn't draw its own
impact, and needs nothing for this. The strips are drawn by `impact.py`:

```bash
py -3.15 tools/chibi/impact.py                     # writes src/e7ge/chibi/impact/ (strips + impact.json)
py -3.15 tools/chibi/impact.py --preview build/fx  # also sheet.png and preview.gif, on dark and light
```

## Art and licensing

Only art we drew ourselves goes in this repo (the stickman, the placeholder, the effects and the click impacts, MIT). A pack of an Epic Seven
hero stays on the user's PC, in the app's data folder, and is never committed.
