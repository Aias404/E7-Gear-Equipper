"""`e7ge chibi-demo`: the chibi plays every animation over the game, at the spots a run uses, without
sending anything to the game (no clicks, no mouse moves). For checking the look and the timing live."""

from __future__ import annotations


def steps(width: int, height: int) -> list[tuple[str, str, float, float]]:
    """(label, kind or "mood", x, y) in game pixels for the Manage Equipment screen at this size."""
    from e7ge import inputs
    from e7ge.reader import gearlist, navigate

    s = width / gearlist.REF_W
    pts = {label: (x, y) for label, x, y in inputs.test_points(width, height)}
    item = ((gearlist.GRID_X0 + gearlist.COL_PITCH * 2 + gearlist.CELL_W / 2) * s,
            (gearlist.GRID_TOP + gearlist.CELL_H / 2 + 20) * s)  # the middle square of the first row
    grid = ((gearlist.GRID_X0 + gearlist.COL_PITCH * 3) * s, (gearlist.GRID_TOP + gearlist.GRID_BOTTOM) / 2 * s)
    dialog = ((gearlist.DIALOG_CHANGE[0] + gearlist.DIALOG_CHANGE[2]) / 2 * s,
              (gearlist.DIALOG_CHANGE[1] + gearlist.DIALOG_CHANGE[3]) / 2 * s)
    search = navigate.INPUT_AT[0] * s, navigate.INPUT_AT[1] * s
    out = [
        ("Weapon tab", "tap", *pts["Weapon"]),
        ("Necklace tab", "tap", *pts["Necklace"]),
        ("a gear item", "pick", *item),
        ("scroll the list down", "scroll_down", *grid),
        ("scroll the list up", "scroll_up", *grid),
        ("Change", "press", *pts["Change"]),
        ("the dialog's Change", "confirm", *dialog),
        ("reading the screen", "think", 0, 0),
        ("far left (a dash)", "move", width * 0.08, height * 0.8),
        ("the search box: typing a hero name", "type", *search),
        ("Guide me: pointing at the Boots tab", "point", *pts["Boots"]),
        ("a hero is done", "cheer", 0, 0),
        ("a check stopped the run", "confused", 0, 0),
        ("waiting", "idle", 0, 0),
    ]
    return out


def run(presenter, mood, wait, width: int, height: int, dwell: float = 1.0, say=print) -> None:
    """Play the demo: `presenter.go(x, y, kind)` for spots, `mood(name)` for moods, `wait(seconds)` between."""
    from .player import MOODS

    for label, kind, x, y in steps(width, height):
        say(f"  {label}")
        if kind in MOODS:
            mood(kind)
            wait(dwell * (2.0 if kind != "idle" else 1.0))
        else:
            wait(max(0.0, float(presenter.go(x, y, kind) or 0)))
            wait(dwell)
