"""The fourteen chibi animations, as keyframes for the rig (`rig.py`).

Every animation moves the same standard bones, so it works for any character whose rig.json has them:
root (the whole figure, turning and squashing at the feet), torso (at the waist), head (at the neck),
arm_f / arm_b (front and back arm, at the shoulder) and leg_f / leg_b (at the hip). Extra bones a character
adds (a weapon, a cape) simply follow their parent.

Channels, all optional: rot (degrees), x and y (pixels of the 128 px frame), sx and sy (scale) and a (opacity).
The chibi faces right. A positive rot leans the torso and head forward; a negative rot swings an arm or a leg
forward (an arm hanging down at 0, pointing straight ahead at -90, straight up at -180).

A track is a number (the same on every frame) or keys [(frame, value), ...]: values between keys ease in and
out, and a looping animation repeats its frame 0 key at frame `frames` so the loop is smooth.

`fx` adds the rig's effects and props (fx/fx.json): "at" names the character point they sit on.
`faces` swaps the head picture from a frame on ({frame: face}); a character without that face keeps its own.
`act` is the frame on which the app sends the click (or the wheel step for pull). `hotspot` names the point
that must land on the click: a character point, or "<fx>.<point>" for a prop.
"""

from __future__ import annotations

from dataclasses import dataclass, field

REST = {"arm_f": {"rot": -4}, "arm_b": {"rot": 5}}
# characters with elbows and knees (forearm_f/b, shin_f/b): elbows a little bent at rest
JOINTED_REST = {"forearm_f": {"rot": -10}, "forearm_b": {"rot": -8}}


@dataclass
class Anim:
    name: str
    group: str
    frames: int
    play: str                 # "loop", "once" or "hold" (once, then stays on the last frame)
    fps: int = 12
    act: int | None = None
    hotspot: str = "tip"
    tracks: dict = field(default_factory=dict)
    fx: dict = field(default_factory=dict)
    faces: dict = field(default_factory=dict)
    used_for: str = ""
    joints: dict = field(default_factory=dict)  # tracks for jointed characters only (see below)

    def track(self, bone: str, jointed: bool = False) -> dict:
        """The bone's channels, the rest pose filling what the animation leaves out. A character with elbows
        and knees also gets `joints`: the bends of forearm_f/b and shin_f/b (a negative rot bends an elbow so
        the hand comes forward and up, a positive one bends a knee so the foot goes back), and, where a
        straight-limbed pose looks wrong with joints, other bones posed again."""
        if not jointed:
            return {**REST.get(bone, {}), **self.tracks.get(bone, {})}
        return {**REST.get(bone, {}), **JOINTED_REST.get(bone, {}), **self.tracks.get(bone, {}),
                **self.joints.get(bone, {})}


def keys(*pairs) -> list[tuple[float, float]]:
    """keys(0, 10, 4, -10, 8, 10) -> [(0, 10), (4, -10), (8, 10)]"""
    return [(pairs[i], pairs[i + 1]) for i in range(0, len(pairs), 2)]


ANIMATIONS: list[Anim] = [
    # ---- moving ------------------------------------------------------------------------------------------
    Anim("idle", "moving", 6, "loop", fps=8, used_for="waiting, between steps (taps its foot)", tracks={
        "root": {"sx": keys(0, 1, 3, 1.02, 6, 1), "sy": keys(0, 1, 3, 0.975, 6, 1)},
        "head": {"rot": keys(0, 0, 3, -3, 6, 0)},
        "arm_f": {"rot": keys(0, -4, 3, -8, 6, -4)},
        "arm_b": {"rot": keys(0, 5, 3, 9, 6, 5)},
        "leg_f": {"rot": keys(0, 0, 1, -10, 2, 0, 6, 0)},
    }, faces={0: "base", 4: "blink", 5: "base"}, joints={
        "forearm_f": {"rot": keys(0, -10, 3, -16, 6, -10)},
        "forearm_b": {"rot": keys(0, -8, 3, -13, 6, -8)},
        "shin_f": {"rot": keys(0, 0, 1, 14, 2, 0, 6, 0)},
    }),

    Anim("walk", "moving", 8, "loop", fps=12, used_for="a short trip (flipped for walking left)", tracks={
        "root": {"y": keys(0, 2.2, 2, 0, 4, 2.2, 6, 0, 8, 2.2)},
        "torso": {"rot": 5},
        "head": {"rot": keys(0, -2, 2, 1, 4, -2, 6, 1, 8, -2)},
        "leg_f": {"rot": keys(0, -26, 4, 26, 8, -26)},
        "leg_b": {"rot": keys(0, 26, 4, -26, 8, 26)},
        "arm_f": {"rot": keys(0, 20, 4, -24, 8, 20)},
        "arm_b": {"rot": keys(0, -24, 4, 20, 8, -24)},
    }, joints={
        "shin_f": {"rot": keys(0, 4, 2, 8, 4, 14, 5, 38, 6, 56, 7, 26, 8, 4)},
        "shin_b": {"rot": keys(0, 14, 1, 38, 2, 56, 3, 26, 4, 4, 6, 8, 8, 14)},
        "forearm_f": {"rot": keys(0, -14, 4, -48, 8, -14)},
        "forearm_b": {"rot": keys(0, -48, 4, -14, 8, -48)},
    }),

    Anim("dash", "moving", 6, "loop", fps=16, used_for="a long trip: a fast run with speed lines", tracks={
        "root": {"y": keys(0, 4, 1.5, -1.5, 3, 4, 4.5, -1.5, 6, 4)},
        "torso": {"rot": 18},
        "head": {"rot": -12},
        "leg_f": {"rot": keys(0, -44, 3, 40, 6, -44)},
        "leg_b": {"rot": keys(0, 40, 3, -44, 6, 40)},
        "arm_f": {"rot": keys(0, 45, 3, -60, 6, 45)},
        "arm_b": {"rot": keys(0, -60, 3, 45, 6, -60)},
    }, fx={
        "speedlines": {"at": "back", "a": 0.9, "x": -2, "sx": keys(0, 1, 1.5, 1.35, 3, 0.9, 4.5, 1.3, 6, 1)},
    }, faces={0: "effort"}, joints={
        "shin_f": {"rot": keys(0, 14, 1.5, 22, 3, 30, 4, 95, 5, 70, 6, 14)},
        "shin_b": {"rot": keys(0, 30, 1, 95, 2, 70, 3, 14, 4.5, 22, 6, 30)},
        "forearm_f": {"rot": keys(0, -70, 3, -105, 6, -70)},
        "forearm_b": {"rot": keys(0, -105, 3, -70, 6, -105)},
    }),

    Anim("arrive", "moving", 4, "once", fps=12, used_for="skids to a stop after a dash", tracks={
        "root": {"x": keys(0, -4, 1, 0, 3, 0), "y": keys(0, 1, 1, 3, 2, 1, 3, 0)},
        "torso": {"rot": keys(0, 14, 1, -12, 2, -3, 3, 0)},
        "head": {"rot": keys(0, -8, 1, 6, 2, -2, 3, 0)},
        "leg_f": {"rot": keys(0, -30, 1, -38, 2, -10, 3, 0)},
        "leg_b": {"rot": keys(0, 30, 1, 22, 2, 6, 3, 0)},
        "arm_f": {"rot": keys(0, 30, 1, 40, 2, 10, 3, -4)},
        "arm_b": {"rot": keys(0, -30, 1, 50, 2, 15, 3, 5)},
    }, fx={
        "dust": {"at": "foot_f", "a": keys(0, 0, 1, 1, 2, 0.8, 3, 0), "sx": keys(0, 0.5, 1, 0.9, 3, 1.4),
                 "sy": keys(0, 0.5, 1, 0.9, 3, 1.3), "x": keys(1, 0, 3, 5)},
    }, faces={0: "effort", 2: "base"}, joints={
        "shin_b": {"rot": keys(0, 24, 1, 30, 2, 10, 3, 0)},
        "forearm_f": {"rot": keys(0, -50, 1, -60, 2, -24, 3, -10)},
        "forearm_b": {"rot": keys(0, -60, 1, -40, 2, -20, 3, -8)},
    }),

    # ---- clicking ----------------------------------------------------------------------------------------
    Anim("pick", "clicking", 6, "once", act=3, used_for="picking a gear item: crouches and grabs it", tracks={
        "root": {"y": keys(0, 0, 1, 3, 2, 7, 3, 7, 4, 4, 5, 0)},
        "torso": {"rot": keys(0, 0, 1, 12, 2, 28, 3, 30, 4, 14, 5, 0)},
        "head": {"rot": keys(0, 0, 1, -4, 2, -12, 3, -12, 4, -6, 5, 0)},
        "leg_f": {"rot": keys(0, 0, 1, -16, 2, -32, 3, -32, 4, -16, 5, 0)},
        "leg_b": {"rot": keys(0, 0, 1, 14, 2, 26, 3, 26, 4, 12, 5, 0)},
        "arm_f": {"rot": keys(0, -4, 1, -30, 2, -62, 3, -48, 4, -120, 5, -10)},
        "arm_b": {"rot": keys(0, 5, 1, 15, 2, 30, 3, 30, 4, 10, 5, 5)},
    }, fx={
        "sparkles": {"at": "tip", "a": keys(3, 0, 4, 1, 5, 0), "sx": 0.5, "sy": 0.5, "y": -6},
    }, faces={0: "base", 2: "effort", 4: "happy"}, joints={
        # a squat: the front thigh forward with its shin upright, the back knee low
        "leg_f": {"rot": keys(0, 0, 1, -24, 2, -50, 3, -50, 4, -24, 5, 0)},
        "leg_b": {"rot": keys(0, 0, 1, 8, 2, 16, 3, 16, 4, 8, 5, 0)},
        "shin_f": {"rot": keys(0, 0, 1, 24, 2, 50, 3, 50, 4, 24, 5, 0)},
        "forearm_f": {"rot": keys(0, -10, 1, -24, 2, -14, 3, -4, 4, -34, 5, -12)},
        "forearm_b": {"rot": keys(0, -8, 2, -30, 3, -30, 5, -8)},
    }),

    Anim("press", "clicking", 6, "once", act=3, used_for="pressing Change: pushes with both hands", tracks={
        "root": {"x": keys(0, 0, 1, -2, 2, 2, 3, 4, 4, 3, 5, 0),
                 "sx": keys(2, 1, 3, 1.04, 4, 1.01, 5, 1), "sy": keys(2, 1, 3, 0.96, 4, 0.99, 5, 1)},
        "torso": {"rot": keys(0, 0, 1, -6, 2, 14, 3, 20, 4, 16, 5, 0)},
        "head": {"rot": keys(0, 0, 1, -4, 2, -6, 3, -8, 5, 0)},
        "leg_f": {"rot": keys(0, 0, 1, 4, 2, -14, 3, -18, 4, -14, 5, 0)},
        "leg_b": {"rot": keys(0, 0, 1, 10, 2, 22, 3, 28, 4, 22, 5, 0)},
        "arm_f": {"rot": keys(0, -4, 1, -60, 2, -86, 3, -94, 4, -90, 5, -10)},
        "arm_b": {"rot": keys(0, 5, 1, -54, 2, -82, 3, -90, 4, -86, 5, 0)},
    }, fx={
        "impact": {"at": "tip", "a": keys(2, 0, 3, 1, 4, 0.7, 5, 0), "sx": keys(3, 0.6, 4, 0.9), "sy": keys(3, 0.6, 4, 0.9)},
    }, faces={0: "base", 1: "effort", 5: "base"}, joints={
        # elbows drawn back, then the arms shoot out straight on the push
        "forearm_f": {"rot": keys(0, -10, 1, -80, 2, -40, 3, -3, 4, -8, 5, -10)},
        "forearm_b": {"rot": keys(0, -8, 1, -84, 2, -46, 3, -6, 4, -10, 5, -8)},
    }),

    Anim("confirm", "clicking", 6, "once", act=4, hotspot="stamp.face",
         used_for="the Change button in the confirm dialog: stamps it", tracks={
        "root": {"y": keys(0, 0, 1, -2, 2, -3, 3, 0, 4, 3, 5, 1), "sy": keys(0, 1, 2, 1.04, 3, 1, 4, 0.95, 5, 1)},
        "torso": {"rot": keys(0, 0, 1, -8, 2, -12, 3, 8, 4, 18, 5, 10)},
        "head": {"rot": keys(0, 0, 1, -8, 2, -10, 3, 0, 4, -8, 5, -4)},
        "arm_f": {"rot": keys(0, -40, 1, -110, 2, -128, 3, -92, 4, -56, 5, -58)},
        "arm_b": {"rot": keys(0, 5, 1, 30, 2, 40, 3, 10, 4, -10, 5, 0)},
        "leg_b": {"rot": keys(0, 0, 2, 8, 4, 12, 5, 6)},
    }, fx={
        # the stamp turns against the arm and the body, so it stays upright and comes down flat
        "stamp": {"at": "hand_f", "a": 1, "rot": keys(0, 40, 1, 118, 2, 140, 3, 84, 4, 38, 5, 48)},
        "impact": {"at": "stamp.face", "a": keys(3, 0, 4, 1, 5, 0.6), "sx": keys(4, 0.8, 5, 1.1), "sy": keys(4, 0.8, 5, 1.1)},
    }, faces={0: "base", 1: "effort", 5: "happy"}, joints={
        "forearm_f": {"rot": 0},  # a straight arm, so the stamp's own turn keeps it upright
        "forearm_b": {"rot": keys(0, -8, 2, -40, 4, -20, 5, -10)},
    }),

    Anim("tap", "clicking", 4, "once", act=2,
         used_for="tabs, the Substat 1 list, hero cards, Search, menus, back", tracks={
        "root": {"x": keys(0, 0, 2, 1, 3, 0)},
        "torso": {"rot": keys(0, 0, 1, 6, 2, 10, 3, 2)},
        "head": {"rot": keys(0, 0, 2, -6, 3, -2)},
        "arm_f": {"rot": keys(0, -30, 1, -64, 2, -96, 3, -40)},
    }, fx={
        "impact": {"at": "tip", "a": keys(1, 0, 2, 1, 3, 0.3), "sx": keys(2, 0.45, 3, 0.65), "sy": keys(2, 0.45, 3, 0.65)},
    }, joints={
        "forearm_f": {"rot": keys(0, -34, 1, -56, 2, -3, 3, -26)},  # a jab: bent, then straight on the tap
    }),

    # ---- scrolling ---------------------------------------------------------------------------------------
    Anim("pull", "scrolling", 6, "once", act=3,
         used_for="scrolling a list: lifts it with both hands (played backwards to scroll up)", tracks={
        "root": {"y": keys(0, 1, 1, 4, 2, 2, 3, -1, 4, 0, 5, 0)},
        "torso": {"rot": keys(0, 8, 1, 12, 2, 4, 3, -6, 4, -10, 5, -2)},
        "head": {"rot": keys(0, 4, 1, 6, 2, 0, 3, -8, 4, -10, 5, -2)},
        "leg_f": {"rot": keys(0, -4, 1, -12, 2, -6, 3, 0, 5, 0)},
        "leg_b": {"rot": keys(0, 4, 1, 12, 2, 6, 3, 0, 5, 0)},
        "arm_f": {"rot": keys(0, -36, 1, -30, 2, -64, 3, -100, 4, -122, 5, -60)},
        "arm_b": {"rot": keys(0, -30, 1, -24, 2, -58, 3, -94, 4, -116, 5, -50)},
    }, faces={0: "base", 1: "effort", 5: "base"}, joints={
        "leg_f": {"rot": keys(0, -14, 1, -28, 2, -16, 3, 0, 5, 0)},  # knees forward when it dips
        "leg_b": {"rot": keys(0, -8, 1, -20, 2, -10, 3, 0, 5, 0)},
        "shin_f": {"rot": keys(0, 14, 1, 28, 2, 16, 3, 0, 5, 0)},
        "shin_b": {"rot": keys(0, 8, 1, 20, 2, 10, 3, 0, 5, 0)},
        "forearm_f": {"rot": keys(0, -44, 1, -56, 2, -30, 3, -10, 4, -6, 5, -34)},
        "forearm_b": {"rot": keys(0, -44, 1, -58, 2, -34, 3, -12, 4, -8, 5, -34)},
    }),

    # ---- typing ------------------------------------------------------------------------------------------
    Anim("type", "typing", 6, "loop", fps=12, used_for="typing a hero name in the search box", tracks={
        "torso": {"rot": 6},
        "head": {"rot": keys(0, 10, 3, 8, 6, 10)},
        "arm_f": {"rot": keys(0, -50, 1, -40, 2, -50, 3, -46, 4, -50, 5, -40, 6, -50)},
        "arm_b": {"rot": keys(0, -58, 1, -64, 2, -54, 3, -64, 4, -56, 5, -64, 6, -58)},
    }, fx={
        "keyboard": {"at": "front", "a": 1},
    }, faces={0: "think"}, joints={
        # upper arms down, forearms out to the keyboard (straight arms would point at the floor)
        "arm_f": {"rot": keys(0, -20, 1, -16, 2, -20, 3, -18, 4, -20, 5, -16, 6, -20)},
        "forearm_f": {"rot": keys(0, -52, 1, -42, 2, -52, 3, -46, 4, -52, 5, -42, 6, -52)},
        "arm_b": {"rot": keys(0, -27, 1, -31, 2, -25, 3, -31, 4, -27, 5, -31, 6, -27)},
        "forearm_b": {"rot": keys(0, -46, 1, -54, 2, -44, 3, -54, 4, -46, 5, -54, 6, -46)},
    }),

    # ---- moods -------------------------------------------------------------------------------------------
    Anim("think", "moods", 6, "loop", fps=6, used_for="the same reading had to be looked at again", tracks={
        "torso": {"rot": -3},
        "head": {"rot": keys(0, -6, 3, -9, 6, -6)},
        "arm_f": {"rot": keys(0, -126, 3, -131, 6, -126)},
        "arm_b": {"rot": 12},
    }, fx={
        "question": {"at": "head_side", "a": 1, "x": 4, "y": keys(0, -2, 3, -4.5, 6, -2), "rot": keys(0, -8, 3, 8, 6, -8)},
    }, faces={0: "think"}, joints={
        # hand on the chin: the upper arm down and forward, the forearm folded up
        "arm_f": {"rot": keys(0, -34, 3, -38, 6, -34)},
        "forearm_f": {"rot": keys(0, -134, 3, -130, 6, -134)},
        "forearm_b": {"rot": -14},
    }),

    Anim("point", "moods", 4, "hold", fps=12, used_for="Guide me: shows you where to click", tracks={
        "torso": {"rot": keys(0, 0, 2, -4, 3, -3)},
        "head": {"rot": keys(0, 0, 2, -8, 3, -7)},
        "arm_f": {"rot": keys(0, -4, 1, -70, 2, -114, 3, -110)},
        "arm_b": {"rot": keys(0, 5, 2, 18, 3, 16)},
    }, fx={
        "sparkles": {"at": "tip", "a": keys(2, 0, 3, 0.9), "sx": 0.4, "sy": 0.4, "x": 4, "y": -4},
    }, faces={0: "base", 2: "happy"}, joints={
        "forearm_f": {"rot": keys(0, -10, 1, -40, 2, -6, 3, -3)},
        "forearm_b": {"rot": keys(0, -8, 2, -20, 3, -18)},
    }),

    Anim("cheer", "moods", 8, "once", fps=12, used_for="a hero is done, or the whole run", tracks={
        "root": {"y": keys(0, 4, 1, -8, 2, -12, 3, -9, 4, -2, 5, 3, 6, 0, 7, 0),
                 "sx": keys(0, 1.05, 1, 0.96, 2, 1, 4, 1, 5, 1.05, 6, 1),
                 "sy": keys(0, 0.92, 1, 1.06, 2, 1, 4, 1, 5, 0.93, 6, 1)},
        "head": {"rot": keys(0, 4, 2, -8, 5, 2, 7, 0)},
        "leg_f": {"rot": keys(0, 0, 1, -24, 3, -20, 5, 0)},
        "leg_b": {"rot": keys(0, 0, 1, 18, 3, 16, 5, 0)},
        "arm_f": {"rot": keys(0, 10, 1, -112, 2, -124, 4, -118, 5, -110, 6, -126, 7, -112)},
        "arm_b": {"rot": keys(0, 0, 1, 128, 2, 142, 4, 136, 5, 126, 6, 144, 7, 130)},
    }, fx={
        "sparkles": {"at": "head_side", "a": keys(0, 0, 1, 1, 6, 1, 7, 0.3), "sx": keys(1, 0.7, 4, 0.95, 7, 1),
                     "sy": keys(1, 0.7, 4, 0.95, 7, 1), "rot": keys(1, -10, 7, 15), "x": -2, "y": -7},
    }, faces={0: "base", 1: "happy"}, joints={
        # crouch (thighs forward, shins upright), leap, land in a crouch, stand
        "leg_f": {"rot": keys(0, -36, 1, -24, 3, -20, 4, -10, 5, -32, 6, 0)},
        "leg_b": {"rot": keys(0, -30, 1, 18, 3, 16, 4, 4, 5, -26, 6, 0)},
        "shin_f": {"rot": keys(0, 36, 1, 10, 3, 8, 4, 0, 5, 32, 6, 0)},
        "shin_b": {"rot": keys(0, 30, 1, 40, 3, 34, 4, 0, 5, 26, 6, 0)},
        "forearm_f": {"rot": keys(0, -10, 1, -24, 2, -10, 4, -30, 5, -12, 6, -28, 7, -16)},
        "forearm_b": {"rot": keys(0, -8, 1, 22, 2, 10, 4, 28, 5, 12, 6, 26, 7, 16)},
    }),

    Anim("confused", "moods", 6, "once", fps=10, used_for="a check stopped the run", tracks={
        "torso": {"rot": keys(0, 0, 1, -4, 5, -4)},
        "head": {"rot": keys(0, 0, 1, -12, 3, -16, 5, -14)},
        "arm_f": {"rot": keys(0, -4, 1, -38, 3, -44, 5, -40)},
        "arm_b": {"rot": keys(0, 5, 1, 118, 2, 128, 3, 120, 4, 130, 5, 122)},
    }, fx={
        "sweat": {"at": "head_side", "a": keys(0, 0, 1, 1, 5, 1), "y": keys(1, -2, 5, 3)},
        "swirl": {"at": "head_top", "a": keys(1, 0, 2, 1, 5, 1), "rot": keys(1, 0, 5, -120), "sx": 0.8, "sy": 0.8},
    }, faces={0: "base", 1: "confused"}, joints={
        "forearm_f": {"rot": keys(0, -10, 1, -30, 5, -26)},
        "forearm_b": {"rot": keys(0, -8, 1, 70, 2, 84, 3, 72, 4, 86, 5, 76)},  # scratching the back of the head
    }),
]

BY_NAME = {a.name: a for a in ANIMATIONS}
