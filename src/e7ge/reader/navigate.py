"""Going from one hero's Manage Equipment screen to the next hero's, and equipping several heroes in a row.

The way through the game (the user, 2026-12-05, and captures of the screens):
Manage Equipment → "<" (top left) → the hero screen. Its left column of icons picks the page; the
gearing page is the 2nd icon. On it: the hero list on the right, a Search button above it, and the
Manage Equipment button at the bottom. Search opens a box: type the name, press the green Search,
and the list shows only heroes whose name contains the text (the button above the list then reads
"Cancel"). Clicking a card shows that hero.

`read_nav` reads a capture into a `NavScreen`; `nav_step` is pure and gives the one next step towards
the goal hero, like `equip.next_step` does for a slot. A run can also start in the lobby (the user,
2026-12-05): the lobby looks different each time, so only its menu button top right (four blue
squares) is looked for; it opens a menu whose "Hero" icon leads to the hero screen. A lobby left alone
for a while hides that button until it's tapped once (anywhere; the run taps the middle). Two heroes of the same name (duplicates) both
show in the list; which card is which is found out on their Manage Equipment screen, from the gear
they wear (`which_twin`). `Fleet` runs it all in a thread: for each hero, go there and run `Equipper`.

Positions are measured at 1493×840 on captures of 2026-12-05. Positions marked GUESS aren't measured.
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

from e7ge.reader import assist, gearlist, match
from e7ge.reader.equip import THINK_AFTER, Step

BACK_AT = (43, 40)  # "<" at the top left, on every screen here
PAGE_ICON_Y = (113, 200, 292, 377)  # the hero screen's left column of page icons
PAGE_ICON_X = (10, 95)
GEAR_PAGE = 1  # the gearing page (2nd icon from the top)
MANAGE_AT = (670, 745)  # the Manage Equipment button (gearing page)
SEARCH_AT = (1112, 108)  # the button above the hero list: "Search", or "Cancel" while the list is filtered
SEARCH_BUTTON = (1050, 92, 1180, 124)  # it's white while it reads "Cancel"
INPUT = (745, 150, 1050, 200)  # the search box's text field (white)
INPUT_AT = (900, 176)
CLEAR_AT = (1074, 176)  # the ✖ at the end of the text field
GO = (1120, 150, 1265, 200)  # the green Search button next to it
GO_AT = (1192, 176)
CARDS = (1150, 270, 1475, 735)  # the hero list (cards with names)
FILTER_ICON = (1200, 95, 1232, 122)  # the filter icon left of "Level": white while a filter is on (0.65 vs 0.00)
FILTER_AT = (1245, 108)  # the filter/sort button ("Level"): opens the filter window
# The filter window (captured 2026-12-05). To show every hero, set the filters to "All".
FILTER_LABEL = (505, 165, 700, 197)  # "Element", the window's first heading on the right
FILTER_ALL = (  # (what, box that's white when "All" is picked, the "All" button). The user: these three do it.
    ("Element", (520, 215, 580, 255), (550, 234)),
    ("Class", (520, 325, 580, 365), (550, 345)),
    ("Grade", (520, 435, 580, 477), (550, 456)),
)
CARDS_SCROLL_AT = (1320, 560)  # GUESS: the mouse wheel scrolls the hero list here
CARD_PITCH = 69  # name to name of two cards in the hero list (captures of 2026-12-06)
LEVEL_DY = 40  # a card's level line ("Max", "Lv. 50") lies this far below its name (36-44 px seen)
FIRST_CARD_Y = 305  # the first card's name in a list that isn't scrolled (a searched list starts at the top)
CARD_DY = 20  # a duplicate's card is clicked this far below its name: a card half under the one above shows only its lower part
# The lobby (captures of 2026-12-05). The menu button is four blue squares; with the menu open it's a blue ✖.
MENU_ICON = (1395, 0, 1493, 80)  # where the button lies (the icon itself is ~39 px wide)
MENU_AT = (1440, 37)
MENU_GRID = (1030, 110, 1475, 640)  # the open menu's icons with their names under them ("Hero" top right)
MENU_ICON_ABOVE = 38  # an icon's middle lies this far above the middle of its name
WAKE_AT = (746, 420)  # a lobby left alone hides its buttons until it's tapped once: the middle is fine (user)
PLACEHOLDER = "selecttoenter"  # the empty search box says "Select to enter"
REREADS = 1  # the box reads empty right after typing (seen on Belian, 2026-12-06): look again this often, then press Search

TITLE = (0, 0, 680, 80)  # wider than gearlist.TITLE: a long hero name runs past the ? icon
TITLE_NAME_X = 70  # the hero's name starts right of the "<" (27-59), at ~81
TITLE_GAP = 25  # a wider gap of dark columns ends the name (the ? icon lies ~75 px after it)
MAX_SAME = 3
UNKNOWN_LOOKS, UNKNOWN_PAUSE = 10, 0.5  # an unknown screen for ~5 s (a transition is shorter) stops the run
WAKE_AFTER = 3  # unknown looks in a row before the one tap in the middle (a quiet lobby hides its buttons)
MAX_SCROLLS = 6
MAX_STEPS = 60  # navigating to one hero never takes this many steps
MAX_FAILED = 3  # this many heroes in a row not finished: stop the run


@dataclass
class NavScreen:
    width: int
    height: int
    kind: str  # gear_list / hero / lobby / menu / unknown
    title: str = ""  # the text top left: "Manage Equipment", or the hero's name on the hero screen
    page: int | None = None  # the hero screen's open page (index of the lit left icon)
    filtered: bool = False  # the hero list shows a search result ("Cancel" above it)
    popup: bool = False  # the search box is open
    text: str | None = None  # what the search box holds ("" when empty)
    cards: list = field(default_factory=list)  # [(name as read, x, y)] in the hero list, top to bottom
    filter_on: bool = False  # an element/class filter is on (its icon is white)
    no_heroes: bool = False  # the list says "There are no Heroes to display."
    filter_window: list | None = None  # the filter window is open: [(what, x, y)] to click to show every hero
    gear: gearlist.GearListScreen | None = None  # the reading of Manage Equipment
    hero_at: tuple | None = None  # the lobby menu's "Hero" icon (x, y)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "page": self.page, "filtered": self.filtered,
                "popup": self.popup, "text": self.text, "cards": [c[0] for c in self.cards],
                "filterOn": self.filter_on, "noHeroes": self.no_heroes, "filterWindow": self.filter_window,
                "hero": self.gear.hero if self.gear else None, "heroAt": self.hero_at}


def _frac(img, sc, box, test) -> float:
    import numpy as np
    part = gearlist._crop(img, sc.box(box)).astype(int)
    if part.size == 0:
        return 0.0
    b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
    return float(np.mean(test(b, g, r)))


def lit_page(img, sc) -> int | None:
    """The hero screen's open page: exactly one icon of the left column has the bright blue background
    (measured about 0.36 of the area against 0.00 for the others). None: not the hero screen."""
    lit = [_frac(img, sc, (PAGE_ICON_X[0], y - 30, PAGE_ICON_X[1], y + 30), lambda b, g, r: (b > 150) & (b > r + 60))
           for y in PAGE_ICON_Y]
    on = [k for k, v in enumerate(lit) if v >= 0.2]
    if len(on) != 1 or any(v > 0.05 for k, v in enumerate(lit) if k != on[0]):
        return None
    return on[0]


def menu_icon(img, sc) -> str | None:
    """The lobby's menu button top right: "menu" (four blue squares, the menu is closed), "close" (a blue
    ✖, the menu is open) or None. Told apart by the shape of the blue pixels in a 6×6 grid over them:
    the squares fill most of the grid, edges included; the ✖ is thin, with its middle filled and the
    middles of its edges empty."""
    import numpy as np
    part = gearlist._crop(img, sc.box(MENU_ICON)).astype(int)
    b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
    blue = (b > 150) & (b > r + 60)
    ys, xs = np.nonzero(blue)
    if len(xs) < 30:
        return None
    shape = blue[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = shape.shape
    if not (sc(26) <= w <= sc(50) and sc(26) <= h <= sc(50)):
        return None
    grid = np.array([[shape[i * h // 6:(i + 1) * h // 6, j * w // 6:(j + 1) * w // 6].mean() for j in range(6)]
                     for i in range(6)])
    edges = np.mean([grid[0, 2:4].mean(), grid[5, 2:4].mean(), grid[2:4, 0].mean(), grid[2:4, 5].mean()])
    middle = grid[2:4, 2:4].mean()
    corners = np.mean([grid[0, 0], grid[0, 5], grid[5, 0], grid[5, 5]])
    if shape.mean() >= 0.5 and edges >= 0.5 and middle >= 0.4:  # measured 0.66, 0.75, 0.58
        return "menu"
    if shape.mean() < 0.5 and middle >= 0.6 and edges <= 0.3 and corners >= 0.5:  # measured 0.37, 0.85, 0.11, 0.8
        return "close"
    return None


def _read_menu(img, sc, scale, title, w, h, back: bool = False) -> NavScreen:
    """The lobby, or its open menu, or (when neither) an unknown screen.

    The four blue squares also show on Manage Equipment and the hero screen (dimmed, but lit for a moment
    while the game goes from one to the other: Elvira 2026-12-06, Commander Pavel 2026-12-07, each read
    as the lobby and the menu clicked). The lobby has no "<" back arrow and no slot tabs, so a frame with
    either is never the lobby: it's unknown, which waits for the next look."""
    from e7ge.reader import ocr
    icon = menu_icon(img, sc)
    if icon == "menu":
        if back or gearlist._active_tab(img, sc) is not None:
            return NavScreen(w, h, "unknown", title)
        return NavScreen(w, h, "lobby", title)
    if icon == "close":  # a ✖ alone could be any popup's: the menu's "Hero" must show too
        x0, y0 = sc.box(MENU_GRID)[:2]
        for line in ocr.read(gearlist._crop(img, sc.box(MENU_GRID)), scale=scale):
            if _words(line.text) == ["hero"]:
                at = (round(x0 + (line.x + line.right) / 2), round(y0 + line.cy) - sc(MENU_ICON_ABOVE))
                return NavScreen(w, h, "menu", title, hero_at=at)
    return NavScreen(w, h, "unknown", title)


def _white(b, g, r):
    return (b > 190) & (g > 190) & (r > 190)


def read_nav(img, read_gear=None) -> NavScreen:
    """Read a BGR capture: which screen it is, and what navigating needs from it."""
    from e7ge.reader import ocr
    h, w = img.shape[:2]
    sc = gearlist._Scale(w, h)
    scale = max(1.0, 1.5 / sc.s)
    title = " ".join(line.text for line in ocr.read(gearlist._crop(img, sc.box(TITLE)), scale=scale))
    back = title.lstrip().startswith("<")  # the "<" back arrow, read by OCR (title_crop below skips it)
    if not any(len(w) > 1 for w in _words(title)):
        # Windows OCR often finds nothing in the wide box when the name is one short word ("Lilias", live
        # 2026-12-06): read the name alone again, cut to its white letters, dark on light and larger.
        name = title_crop(img, sc)
        for part in ([name, (name > 127).astype("uint8") * 255] if name is not None else []):  # grey, then black/white
            again = " ".join(line.text for line in ocr.read(part, scale=scale + 0.5))
            if any(len(w) > 1 for w in _words(again)):
                title = f"< {again}"
                break
    if "manage equipment" in title.lower():
        return NavScreen(w, h, "gear_list", title, gear=(read_gear or gearlist.read_screen)(img))
    page = lit_page(img, sc)
    filter_on = _frac(img, sc, FILTER_ICON, _white) >= 0.3
    if page is None:  # the filter window dims the screen behind it, the lit page icon too (seen 2026-12-05)
        label = " ".join(line.text for line in ocr.read(gearlist._crop(img, sc.box(FILTER_LABEL)), scale=scale))
        if "element" not in label.lower():
            return _read_menu(img, sc, scale, title, w, h, back=back)
        return NavScreen(w, h, "hero", title, filter_on=filter_on, filter_window=read_filter_window(img, sc))
    shown = NavScreen(w, h, "hero", title, page=page, filter_on=filter_on)
    shown.popup = _frac(img, sc, INPUT, _white) >= 0.5 and \
        _frac(img, sc, GO, lambda b, g, r: (g > r + 40) & (g > b + 40)) >= 0.1
    if shown.popup:  # it covers the button and part of the list
        text = " ".join(line.text for line in ocr.read(gearlist._crop(img, sc.box(INPUT)), scale=scale))
        shown.text = "" if match._norm(text) in ("", PLACEHOLDER) else text
        return shown
    shown.filtered = _frac(img, sc, SEARCH_BUTTON, _white) >= 0.5
    x0, y0 = sc.box(CARDS)[:2]
    for line in ocr.read(gearlist._crop(img, sc.box(CARDS)), scale=scale):
        shown.cards.append((line.text, round(x0 + (line.x + line.right) / 2), round(y0 + line.cy)))
    shown.cards.sort(key=lambda c: c[2])
    shown.no_heroes = "noheroes" in match._norm(" ".join(c[0] for c in shown.cards))
    return shown


def title_crop(img, sc):
    """The hero's name top left, cut to the extent of its white letters (padded), as dark text on a
    light background. None when nothing white lies right of the "<"."""
    import numpy as np
    x0, y0, _, _ = box = sc.box(TITLE)
    part = gearlist._crop(img, box)
    white = _white(part[:, :, 0].astype(int), part[:, :, 1].astype(int), part[:, :, 2].astype(int))
    cols = np.nonzero(white.sum(axis=0) >= 2)[0]
    cols = cols[cols >= sc(TITLE_NAME_X)]
    if not len(cols):
        return None
    left = right = int(cols[0])
    for x in cols[1:]:
        if x - right > sc(TITLE_GAP):
            break
        right = int(x)
    rows = np.nonzero(white[:, left:right + 1].any(axis=1))[0]
    pad = sc(16)  # Windows OCR wants a margin round the text
    top, bottom = max(0, int(rows[0]) - pad), int(rows[-1]) + pad + 1
    name = part[top:bottom, max(0, left - pad):right + pad + 1]
    gray = 255 - name.min(axis=2)  # white letters → dark, the dark bar → light
    return np.repeat(gray[:, :, None], 3, axis=2)


def read_filter_window(img, sc) -> list:
    """What to click in the open filter window so that it shows every hero: the "All" button of
    Element, Class and Grade where another choice is lit."""
    return [(what, sc(at[0]), sc(at[1])) for what, box, at in FILTER_ALL if _frac(img, sc, box, _white) < 0.4]


def _words(text: str) -> list:
    return re.findall(r"[a-z0-9]+", text.lower())


def _fold(word: str) -> str:
    return word.replace("l", "i")  # Windows OCR reads a capital I as l ("Swordlseria")


def _fit(got: list, want: list) -> list:
    """The words read, with OCR's slips undone where they are plainly the name's words: words run
    together ("oftheSword" on Manage Equipment, seen live 2026-12-05) and I read as l."""
    out = []
    for w in got:
        for j in range(len(want)):
            k = next((k for k in range(j + 1, len(want) + 1) if _fold("".join(want[j:k])) == _fold(w)), None)
            if k is not None:
                out += want[j:k]
                break
        else:
            out.append(w)
    return out


def name_starts(read: str, name: str) -> bool:
    """Whether text read off a card is the start of this hero's name: a long name is cut where the
    portrait covers it ("Dragon King" for "Dragon King Sharun"). At least one whole word and 4 letters."""
    want = _words(name)
    got = _fit(_words(read), want)
    while got and len(got[0]) <= 1 and (not want or got[0] != want[0]):
        got = got[1:]  # a stray letter from the class icon
    if not got or len(got) > len(want) or sum(map(len, got)) < 4:
        return False
    if got[:-1] != want[:len(got) - 1] or not want[len(got) - 1].startswith(got[-1]):
        return False
    return len(got) > 1 or got[0] == want[0]


def name_is(read: str, name: str, more_after: bool = False) -> bool:
    """Whether text read off the screen is exactly this hero's name. A stray character or two from an
    icon before it is fine; a longer name that contains it ("Taranor Guard" for "Ran") is not. The last
    word may be cut short where a card's portrait covers it, if two whole words came before.
    `more_after`: words after the name are fine (the stars after the name on Manage Equipment)."""
    want = _words(name)
    got = _fit(_words(read), want)
    if not got or not want:
        return False
    for start in range(len(got)):
        if any(len(w) > 1 for w in got[:start]):
            break
        rest = got[start:]
        if rest[:len(want)] == want and (more_after or all(len(w) <= 1 for w in rest[len(want):])):
            return True
        n = len(rest)
        if 3 <= n <= len(want) and rest[:n - 1] == want[:n - 1] and len(rest[-1]) >= 2 and \
                want[n - 1].startswith(rest[-1]):
            return True
    return False


@dataclass
class Goal:
    """The hero to reach and what was done on the way (kept by the runner, read by `nav_step`)."""
    name: str
    pick: int = 0  # which of the cards with this name to take (duplicates)
    searched: bool = False  # the green Search was pressed for this name
    card_clicked: bool = False  # the card `pick` was clicked
    twins: int = 1  # units with this name (duplicates): then a card is always clicked
    filters_ok: bool = False  # the filter window was gone through: a white filter icon no longer counts
    typed: bool = False  # the app cleared the box and typed the name (and hasn't cleared or searched since)
    rereads: int = 0  # looks at a box that read empty since the name was typed
    alone: bool = False  # no other hero owned has a name holding this one: a list filtered by it shows only these cards
    names: tuple = ()  # every owned hero's name that holds this one (this one too): all a search for it can show
    holders: int = 0  # units owned whose name holds this one: the cards a list filtered by it shows
    walk: int = 0  # the next card to click when going through the found cards one by one


def title_is(title: str, goal: Goal, searched_list: bool = False) -> bool:
    """Whether the hero screen's title names the goal hero. In a list filtered by the name (`searched_list`)
    the hero shown is one of `goal.names`, so the title only has to be clearly closest to this one:
    the big title can still lose a letter or two ("ulias" for Lilias, live 2026-12-07)."""
    if name_is(title, goal.name):
        return True
    if not searched_list or len(goal.names) < 1:
        return False
    got = _fold(match._norm(title.lstrip("< ")))
    if not got:
        return False
    want = _fold(match._norm(goal.name))
    near = _edits(got, want)
    others = [_edits(got, _fold(match._norm(n))) for n in goal.names if match._norm(n) != match._norm(goal.name)]
    return near <= max(1, len(want) // 3) and all(near < d for d in others)


def _edits(a: str, b: str) -> int:
    """Levenshtein distance."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


def search_holds(read: str, name: str, typed: bool = False) -> bool:
    """Whether the search box, as read, holds this name. Once the app typed it itself (`typed`), OCR's
    slips are allowed: a stray letter or two before or after it (the cursor: "i Notos") and a misread
    letter ("crieren" for Frieren, live 2026-12-06); the search's result is checked anyway."""
    got, want = match._norm(read), match._norm(name)
    if not got or not want:
        return False
    if got == want:
        return True
    if not typed:
        return False
    return any(_edits(got[i:len(got) - j], want) <= 1 + len(want) // 8 for i in range(3) for j in range(3)
               if len(got) - i - j > 0)


GOES = ("manage", "search:go")  # the big buttons that lead on: the chibi presses them like Change
MENUS = ("lobby:menu", "menu:hero", "page")


def click_kind(step: Step) -> str:
    """The kind of button a click on the way to a hero presses, for the chibi (`chibi.impact.BODY`; Henwei,
    2026-12-12: "a different animation for each kind of button"): go for the buttons that lead on (Manage
    Equipment, the green Search; pressed like Change), menu (the lobby's menu, Hero, the page icons), card
    (a hero card), back ("<") and button for the rest (Search/Cancel, ✖, filters; tapped. Henwei,
    2026-12-08: cards and menus are taps)."""
    what = step.what
    if what in GOES:
        return "go"
    if what == "back":
        return "back"
    if what.startswith("card"):
        return "card"
    if what in MENUS or what.startswith("page:"):
        return "menu"
    return "button"


def nav_step(shown: NavScreen, goal: Goal) -> Step:
    """The one next step towards the goal hero's Manage Equipment screen. kind "arrived" once there."""
    sc = gearlist._Scale(shown.width, shown.height)

    def click(at, what, why):
        return Step("click", why, what, sc(at[0]), sc(at[1]))

    if shown.kind == "unknown":
        return Step("stop", "The game shows a screen the app doesn't know (daily reset? connection lost?).",
                    "unknown")
    if shown.kind == "lobby":
        return click(MENU_AT, "lobby:menu", "Open the lobby's menu (top right).")
    if shown.kind == "menu":
        return Step("click", "Open the hero screen (Hero in the menu).", "menu:hero", *shown.hero_at)
    if shown.kind == "gear_list":
        gear = shown.gear
        if gear.covered:
            return Step("stop", "Something lies over the Manage Equipment screen (a dialog or a popup?).")
        if not gear.hero.strip():
            return Step("wait", "Couldn't read the hero's name yet.", "read-name")
        if name_is(gear.hero, goal.name, more_after=True):
            if goal.card_clicked or goal.pick == 0:
                return Step("arrived", f"On {goal.name}'s Manage Equipment screen.")
        return click(BACK_AT, "back", "Go back to the hero screen.")

    if shown.filter_window is not None:  # set every filter back to "All", then close the window
        if shown.filter_window:
            what, x, y = shown.filter_window[0]
            return Step("click", f"Set the {what} filter back to All.", f"filter:{what}", x, y)
        return click(FILTER_AT, "filter:close", "Close the filter window.")
    if shown.filter_on and not shown.popup and not goal.filters_ok:  # a filter hides heroes: the search can't find everyone
        return click(FILTER_AT, "filter:open", "A filter is on in the hero list: open it to set it back to All.")

    if shown.popup:
        if not shown.text:
            if goal.typed:  # just typed, yet read empty: never type on top of it
                if goal.rereads < REREADS:
                    return Step("wait", "The search box reads empty right after typing: look again.", "search:reread")
                return click(GO_AT, "search:go", f"Press Search (the box can't be read; it should say {goal.name}, "
                                                 "the result is checked).")
            st = click(INPUT_AT, "search:type", f"Type {goal.name} into the search box.")
            st.kind = "type"  # the box is cleared first (it can hold text that reads empty)
            return st
        if search_holds(shown.text, goal.name, goal.typed):
            return click(GO_AT, "search:go", "Press Search.")
        return click(CLEAR_AT, "search:clear", f"Clear the search box (it says {shown.text}).")

    # The title names the hero shown. After a search the game shows the first card found, so for a hero
    # without duplicates there's no card to click (its name on the card can be cut off or unreadable).
    searched_list = goal.searched and shown.filtered
    if title_is(shown.title, goal, searched_list) and (goal.card_clicked or goal.twins == 1):
        if shown.page != GEAR_PAGE:
            return click((sum(PAGE_ICON_X) // 2, PAGE_ICON_Y[GEAR_PAGE]), "page:gear",
                         "Open the gearing page (2nd icon on the left).")
        return click(MANAGE_AT, "manage", "Press Manage Equipment.")
    # In a list filtered by the whole name every card holds it, so the start of the name is enough there.
    cards = [c for c in shown.cards if name_is(c[0], goal.name) or
             (goal.searched and shown.filtered and name_starts(c[0], goal.name))]
    if goal.twins > 1 and goal.alone and goal.searched and shown.filtered and not shown.no_heroes:
        cards = card_rows(shown, goal.twins)  # every card is one of them, whatever OCR made of its name
    if len(cards) > goal.pick:
        _, x, y = cards[goal.pick]
        if goal.twins > 1:
            y += sc(CARD_DY)
        nth = f" (number {goal.pick + 1} of the heroes with that name)" if goal.pick or len(cards) > 1 else ""
        if goal.card_clicked:  # clicked, yet the title doesn't name the hero (or wasn't read): once more
            return Step("click", f"Click {goal.name}'s card again{nth}: the title top left doesn't read "
                                 f"{goal.name} yet (read: {shown.title.strip('< ') or 'nothing'}).",
                        f"card:{goal.pick}", x, y)
        return Step("click", f"Click {goal.name}'s card in the hero list{nth}.", f"card:{goal.pick}", x, y)
    if shown.no_heroes and (goal.searched or not shown.filtered):
        if shown.filter_on:
            return Step("stop", f"No hero shows up for {goal.name}: a filter (element or class) is on in the hero "
                                "list. Turn it off in the game and start again.", "filter")
        if goal.searched:
            return Step("stop", f"The game found no hero called {goal.name}.")
    if searched_list and goal.holders and (goal.walk or len(cards) <= goal.pick) and not shown.no_heroes:
        # The name on the cards can't be read (a card half under another, live 2026-12-07: Vildred between
        # two Arbiter Vildreds): click the found cards one by one; the title tells which hero each one is.
        rows = card_rows(shown, goal.holders)
        if goal.card_clicked and goal.walk and not any(len(w) > 1 for w in _words(shown.title)):
            return Step("wait", "The title top left can't be read yet: look again before the next card.", "read-title")
        if not rows and not goal.walk:  # nothing in the list read yet (still drawing?): never "none found"
            return Step("wait", "The cards the search found can't be read yet: look again.", "read-cards")
        if goal.walk < len(rows):
            _, x, y = rows[goal.walk]
            return Step("click", f"Try card {goal.walk + 1} of {len(rows)}: the names on the cards can't be read, "
                                 f"the title top left tells if it's {goal.name}.", f"card-walk:{goal.walk}",
                        x, y + sc(CARD_DY))
        return Step("stop", f"Clicked every card the search found ({len(rows)}), but none showed {goal.name} in the "
                            f"title top left (read: {shown.title.strip('< ') or 'nothing'}).")
    if shown.filtered:
        if goal.searched:
            if cards:
                return Step("stop", f"The hero list has only {len(cards)} {goal.name}, the app was looking for "
                                    f"number {goal.pick + 1}.")
            return Step("scroll", f"Look further down the hero list for {goal.name}.", "cards:scroll",
                        sc(CARDS_SCROLL_AT[0]), sc(CARDS_SCROLL_AT[1]), notches=2)
        return click(SEARCH_AT, "search:cancel", "Clear the earlier search (Cancel).")
    return click(SEARCH_AT, "search:open", "Open Search.")


def _level_line(text: str) -> bool:
    """A card's lower line ("Max", "Lv. 50" with icons read as letters), or a stray bit of an icon."""
    norm = match._norm(text)
    return norm.startswith(("max", "lv")) or sum(ch.isalpha() for ch in norm) < 3


def card_rows(shown: NavScreen, count: int) -> list:
    """The cards of a list filtered by a name only `count` heroes have: one per name line, read or not.
    A card half under the one above it reads as garbage (Boss Arunka live 2026-12-06: "ouso hijunr,a"),
    so names aren't needed. Lines closer than a card's height to the last are the same card; a card
    whose name wasn't read at all is found by its level line, else put a card's height below the one
    above it (or above the first one read, which would leave a gap at the list's top)."""
    sc = gearlist._Scale(shown.width, shown.height)
    near = sc(CARD_PITCH * 0.8)
    rows = []
    for c in shown.cards:
        if not _level_line(c[0]) and (not rows or c[2] - rows[-1][2] >= near):
            rows.append(c)
    # A short name can be missed altogether (both Zio cards, live 2026-12-07: only "Max..." read): the
    # level line under it still shows where its card is.
    for text, x, y in shown.cards:
        if match._norm(text).startswith(("max", "lv")):
            y -= sc(LEVEL_DY)
            if all(abs(y - r[2]) >= near for r in rows):
                rows.append(("", x, y))
    rows.sort(key=lambda r: r[2])
    # A searched list starts at the top: a first row read a card's height lower means the card above
    # it wasn't read (the good Zio run only read the second card's "Liu" and took it for the first).
    while rows and rows[0][2] - sc(CARD_PITCH) >= sc(FIRST_CARD_Y - CARD_PITCH * 0.3):
        rows.insert(0, ("", rows[0][1], rows[0][2] - sc(CARD_PITCH)))
    while rows and len(rows) < count and rows[-1][2] + sc(CARD_PITCH) < sc(CARDS[3]):
        rows.append(("", rows[-1][1], rows[-1][2] + sc(CARD_PITCH)))
    return rows[:count]


def unit_signature(items: list, unit_id: str) -> dict:
    """{slot: (rank, setKey)} of what a unit wears by the scan (None for an empty slot)."""
    worn = {slot: None for slot in gearlist.SLOTS}
    for item in items:
        if item.ingame_equipped_id == unit_id and item.gear in worn:
            worn[item.gear] = (item.rank, (item.set or "")[:-3].lower())
    return worn


def gear_score(panel: dict, worn: dict) -> int:
    """How well the hero's six squares (as read) fit a unit's gear by the scan: +1 for a fit, -1 for a
    contradiction, 0 when a square couldn't be read."""
    score = 0
    for slot in gearlist.SLOTS:
        square = (panel.get("worn") or {}).get(slot) or {}
        item = worn.get(slot)
        if item is None:
            score += 1 if square.get("rank") is None else -1
            continue
        fits = match.square_matches(square, {"rank": item[0], "setKey": item[1]})
        score += 0 if fits is None else (1 if fits else -1)
    return score


def which_twin(panel: dict, twins: dict) -> str | None:
    """Which of the units with the same name the Manage Equipment screen shows, from the gear the hero
    wears: {unitId: signature}. None when the gear doesn't tell them apart."""
    scores = {u: gear_score(panel, sig) for u, sig in twins.items()}
    best = max(scores.values())
    top = [u for u, s in scores.items() if s == best]
    return top[0] if len(top) == 1 else None


def build_complete(hero: dict) -> bool:
    """Whether the optimizer plans an item for all six slots. Builds with fewer pieces (Straze with 5,
    user 2026-12-05) are left out of a several-heroes run."""
    slots = hero.get("slots") or []
    return len(slots) == 6 and all(s.get("status") != "empty" for s in slots)


def heroes_to_change(heroes: list) -> list:
    """Overview heroes with a complete build (six planned pieces) and planned gear that can be put on
    in the game now (in the inventory or on another hero), and who are in the scan. An unlevelled
    copy of a hero owned several times (`spare`) is never equipped (the user, 2026-12-06)."""
    return [h for h in heroes if h.get("unitId") and build_complete(h) and not h.get("spare")
            and any(s.get("status") in ("on_other_hero", "in_inventory") for s in h.get("slots") or [])]


def incomplete_to_change(heroes: list) -> list:
    """The heroes `heroes_to_change` leaves out only because their build has fewer than six pieces."""
    return [h for h in heroes if h.get("unitId") and not build_complete(h) and not h.get("spare")
            and any(s.get("status") in ("on_other_hero", "in_inventory") for s in h.get("slots") or [])]


LEFT = ("queued", "stopped")  # hero states a resumed run goes through again


class Lost(Exception):
    """The game shows a screen the app doesn't know: the whole run stops."""


class Fleet:
    """Equips several heroes in a row (live only): for each, go to its Manage Equipment screen, then
    run an `Equipper` there.

    `context(key)` gives a fresh HeroContext; `make_equipper(key, save_dir)` an Equipper in live mode
    with the same input layer. A run stops on an unknown screen (daily reset, connection lost), on F12,
    a mouse move, the game leaving the front, or the page's Stop; what was equipped so far is saved in
    the scan as it happens. A hero that can't be finished is noted and the run goes on with the next.

    `helper` (optional): the chibi (`e7ge.chibi.helper.RunHelper`), shared with the heroes' Equippers, so
    it is on screen the whole way (lobby, menu, hero list, search, filters, cards, Manage Equipment): it
    presses Manage Equipment and the green Search and taps every other click, each kind of button with its
    own impact (`click_kind`), types the
    hero's name into the search box, scrolls the hero list, idles while it reads and waits, thinks when
    the same reading has to be looked at again, looks confused when a hero can't be finished, and at the
    end cheers if any hero got its gear (else looks confused).
    """

    def __init__(self, keys: list, context, make_equipper, inp, grab=None, read=None, save_dir=None,
                 clock=time.monotonic, sleep=time.sleep, helper=None):
        from e7ge import screen
        self._keys, self._context, self._make, self._inp = list(keys), context, make_equipper, inp
        self.helper = helper
        self.opener = None  # (inp, helper, stop) -> a shoprun.OpenGame: opens the game first (a run from the phone)
        self._opening = None  # that OpenGame while it runs
        self.skip_spare = True  # an unlevelled copy isn't gone to (a one-hero run asked for by name is)
        self._grab, self._read = grab or screen.capture, read or read_nav
        self._save_dir, self._saved = save_dir, 0
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._equipper = None
        self._picks = {}  # unitId -> which card of its name it was (duplicates), a first guess next time
        self._filters_ok = False  # the filter window was set to show every hero during this run
        self._woke = False  # the middle of the screen was tapped once (a lobby left alone hides its buttons)
        self._puzzled = False  # the same reading had to be looked at again: the chibi thinks on the next look
        self._img = None
        self._shown = None  # the last reading
        self._frame = None
        heroes = []
        for key in self._keys:
            ctx = context(key)
            heroes.append({"key": key, "name": ctx.hero["displayName"], "state": "queued", "message": None,
                           "slots": {}})
        self._state = {"running": False, "state": "starting", "message": None, "current": None, "heroes": heroes,
                       "step": None, "log": [], "seq": 0, "error": None,
                       "stoppedBy": None}  # user (F12, mouse, page) / game (not in front, gone, unknown screen)
        self._runs = Counter()  # hero index -> Equipper runs (a resumed hero gets a new picture folder)

    # --- thread and status ---
    def start(self) -> None:
        self._stop.clear()
        self._update(running=True)  # before the thread opens the chibi: the page would show it as not running
        self._thread = threading.Thread(target=self.run, name="e7ge-fleet", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        stop = getattr(self._inp, "stop", None)
        if stop is not None:
            stop("page")  # no click sent after this, and the arrow back right away
        eq = self._equipper
        if eq is not None:
            eq.stop()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def stopping(self) -> bool:
        """Told to stop, but its thread hasn't ended yet."""
        return self.running and self._stop.is_set()

    def _can_resume(self) -> bool:
        st = self._state
        return (not self.running and st["state"] == "stopped" and st["stoppedBy"] in ("user", "game")
                and any(h["state"] in LEFT for h in st["heroes"]))

    def resume(self) -> None:
        """Go on after a stop by the user or the game (a daily reset, say): the heroes done, partly
        done or failed are left alone; the stopped one and the queued ones are gone through again.
        The app finds its way from whatever screen the game shows (lobby, hero screen, Manage Equipment)."""
        from e7ge.reader import equip
        if self.running:
            raise ValueError("The run is still going.")
        with self._lock:
            ok = self._can_resume()
        if not ok:
            raise ValueError("This run can't be resumed: it finished, or a check stopped it. Start it again.")
        self._inp.reset()
        self._equipper = None
        self._woke = False  # it may stop on a quiet lobby again
        with self._lock:
            self._state["resumes"] = self._state.get("resumes", 0) + 1
            for h in self._state["heroes"]:
                if h["state"] == "stopped":
                    h.update(state="queued", message="Resumed.")
            self._state["log"].append({**equip.Step("resume", "Resumed.").as_dict(), "hero": self._state.get("current"),
                                       "by": "you", "t": round(self._clock(), 2)})
        self._update(state="starting", message="Resuming…", stoppedBy=None, error=None)
        self.start()

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state)
            out["heroes"] = [dict(h) for h in out["heroes"]]
            out["log"] = list(out["log"][-40:])
            out["canResume"] = self._can_resume()
        opening = self._opening
        if opening is not None:
            st = opening.status()
            out["message"], out["seq"] = st["message"], out["seq"] + st["seq"]
        eq = self._equipper
        out["equip"] = eq.status() if eq is not None else None
        return out

    def frame(self) -> bytes | None:
        eq = self._equipper
        if eq is not None and eq.running:
            return eq.frame()
        with self._lock:
            return self._frame

    def _update(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)
            self._state["seq"] += 1

    def _hero(self, n: int, **kw) -> None:
        with self._lock:
            self._state["heroes"][n].update(kw)
            self._state["seq"] += 1

    # --- the run ---
    def _mood(self, name: str) -> None:
        if self.helper is not None:
            self.helper.mood(name)

    def _still(self) -> None:
        still = getattr(self.helper, "still", None)
        if still is not None:
            still()

    def run(self) -> None:
        if self.helper is None:
            return self._run()
        with self.helper.session():  # the heroes' Equippers share it: only this one opens and closes it
            self._run()

    def _run(self) -> None:
        from e7ge.reader.equip import Stop
        self._update(running=True, state="running")
        failed_in_row = 0
        try:
            if self.opener is not None:
                self._open_game()
            else:
                self._wait_for_game()
            self._inp.begin()
            for n, key in enumerate(self._keys):
                if self._state["heroes"][n]["state"] not in LEFT:  # a resumed run: dealt with before
                    continue
                self._update(current=key)
                ok = self._one(n, key)
                failed_in_row = 0 if ok else failed_in_row + 1
                if failed_in_row >= MAX_FAILED:
                    raise Stop(f"{MAX_FAILED} heroes in a row couldn't be finished, so the run stops here.")
            done = sum(h["state"] == "done" for h in self._state["heroes"])
            self._update(state="finished", current=None, step=None,
                         message=f"Finished: {done} of {len(self._keys)} heroes wear their planned gear.")
            # the run's own last mood, whatever the last hero did: a cheer if any hero got gear
            self._mood("cheer" if any(h["state"] in ("done", "partly") for h in self._state["heroes"])
                       else "confused")
        except (Stop, Lost) as e:
            by = "game" if isinstance(e, Lost) else getattr(e, "by", None) or ("user" if self._stop.is_set() else "check")
            self._update(state="stopped", message=str(e) + " What was equipped so far is saved.", stoppedBy=by)
            if by == "check":
                self._mood("confused")
        except Exception as e:  # noqa: BLE001  the input layer's Stopped lands here too
            name = type(e).__name__
            if name == "Stopped":
                by = "game" if getattr(e, "reason", "") in ("not_in_front", "window_gone") else "user"
                self._update(state="stopped", message=str(e) + " What was equipped so far is saved.", stoppedBy=by)
            else:
                self._update(state="stopped", error=f"{name}: {e}", stoppedBy="error")
                self._mood("confused")
        finally:
            for h in self._state["heroes"]:
                if h["state"] in ("going", "equipping"):
                    self._hero(self._state["heroes"].index(h), state="stopped")
            self._update(running=False)

    def _one(self, n: int, key: str) -> bool:
        """Go to one hero and equip it. False: the hero couldn't be finished (the run goes on)."""
        from e7ge.reader.equip import Stop
        try:
            ctx = self._context(key)
        except ValueError:  # the gear loaded since the start no longer has it
            self._hero(n, state="failed", message="This hero isn't in the latest gear load.")
            return False
        name = ctx.hero["name"]
        if ctx.hero.get("spare") and self.skip_spare:
            self._hero(n, state="failed", message=f"{ctx.hero['displayName']} isn't levelled: another {name} is.")
            return False
        twins = {u: unit_signature(ctx.items, u) for u, nm in ctx.unit_names.items()
                 if nm and match._norm(nm) == match._norm(name)}
        self._hero(n, state="going", message=f"Going to {ctx.hero['displayName']}.")
        try:
            self._go(n, ctx, twins)
        except Stop as e:
            if self._stop.is_set():  # the page's Stop: the whole run ends (finally marks the hero stopped)
                raise
            self._hero(n, state="failed", message=str(e))
            self._mood("confused")
            self._tidy()
            return False
        self._hero(n, state="equipping", message=None)
        self._runs[n] += 1
        part = f"hero-{n + 1:02d}" + (f"-{self._runs[n]}" if self._runs[n] > 1 else "")
        sub = self._save_dir / part if self._save_dir is not None else None
        eq = self._make(key, sub)
        self._equipper = eq
        eq.run()  # in this thread; it catches its own stops and says why in its status
        st = eq.status()
        slots = dict(st.get("slots") or {})
        if st.get("state") == "finished":
            ok = all(slots.get(s.get("slot")) == "done" for s in ctx.hero.get("slots") or []
                     if s.get("status") in ("on_other_hero", "in_inventory"))
            self._hero(n, state="done" if ok else "partly", message=st.get("message"), slots=slots)
            return True
        if self._stop.is_set() or st.get("stoppedBy") in ("user", "game"):
            # not the hero's fault: it's gone through again if the run is resumed
            self._hero(n, state="stopped", message=st.get("message") or "Stopped.", slots=slots)
            err = Stop("Stopped from the page." if self._stop.is_set() else st.get("message") or "Stopped.")
            err.by = "user" if self._stop.is_set() else st.get("stoppedBy")
            raise err
        self._hero(n, state="failed", message=st.get("message") or st.get("error"), slots=slots)
        return False

    def _go(self, n: int, ctx, twins: dict) -> None:
        """Reach the hero's Manage Equipment screen (the right one of duplicates)."""
        from e7ge.reader.equip import Stop
        goal = Goal(ctx.hero["name"], twins=max(1, len(twins)), filters_ok=self._filters_ok)
        # The game's search finds names holding the text: with no other such hero, every card found is one of these.
        want = match._norm(goal.name)
        holding = {match._norm(nm) for nm in ctx.unit_names.values() if nm and want in match._norm(nm)}
        goal.alone = holding <= {want}
        goal.names = tuple(sorted({nm for nm in ctx.unit_names.values() if nm and want in match._norm(nm)}))
        goal.holders = sum(1 for nm in ctx.unit_names.values() if nm and want in match._norm(nm))
        if len(twins) > 1:  # start with the card this unit had last time, else one not known to be another's
            known = {u: p for u, p in self._picks.items() if u in twins}
            goal.pick = known.get(ctx.hero.get("unitId"), min(set(range(len(twins))) - set(known.values()) or {0}))
        tries: Counter = Counter()
        self._puzzled = False
        tried = set()  # cards of this name found to be another unit
        unit = ctx.hero.get("unitId")
        for _ in range(MAX_STEPS):
            shown, step = self._look(goal)
            self._update(step=step.as_dict(), message=step.why)
            if step.kind == "arrived":
                if len(twins) > 1:
                    gear = shown.gear
                    if gear.details is not None:  # (a run that starts here, on a screen the user left so)
                        sc = gearlist._Scale(shown.width, shown.height)
                        step = Step("click", "An item is selected, so the hero's gear can't be compared: go back "
                                             "and come in again.", "back", sc(BACK_AT[0]), sc(BACK_AT[1]))
                        self._update(step=step.as_dict(), message=step.why)
                    elif not gear.hero_panel:
                        step = Step("wait", "The hero's gear can't be read yet.", "twin")
                        self._update(step=step.as_dict(), message=step.why)
                    else:
                        seen = which_twin(gear.hero_panel, twins)
                        if seen is None:
                            raise Stop(f"Can't tell the {ctx.hero['name']}s apart by the gear they wear.")
                        if seen != unit:
                            if goal.walk:  # going through the cards: the walk goes on with the next card
                                if goal.walk >= goal.holders:
                                    raise Stop(f"None of the {ctx.hero['name']} cards was {ctx.hero['displayName']}.")
                                goal.card_clicked = False
                                self._log(step, "app", note=f"another {ctx.hero['name']}: try the next card")
                            else:
                                if goal.card_clicked:  # (not when the run started on this screen)
                                    tried.add(goal.pick)
                                    self._picks[seen] = goal.pick
                                others = {p for u, p in self._picks.items() if u in twins and u != unit}
                                left = [p for p in range(len(twins)) if p not in tried and p not in others]
                                if not left:
                                    raise Stop(f"None of the {ctx.hero['name']} cards was {ctx.hero['displayName']}.")
                                goal.pick, goal.card_clicked = left[0], False
                                self._log(step, "app", note=f"another {ctx.hero['name']}: try card {goal.pick + 1}")
                            sc = gearlist._Scale(shown.width, shown.height)
                            step = Step("click", "That's the other hero of the same name: go back.", "back",
                                        sc(BACK_AT[0]), sc(BACK_AT[1]))
                        else:
                            if not goal.walk:  # (a walked card's number isn't `pick`)
                                self._picks[unit] = goal.pick
                            self._log(step, "app")
                            return
                else:
                    self._log(step, "app")
                    return
            if step.kind == "stop" and step.what == "unknown":
                # Between two screens the game can show a mix (seen 2026-12-05: the hero's name already in
                # the title over Manage Equipment's layout), so look again for a while before giving up.
                tries["unknown"] += 1
                if tries["unknown"] == WAKE_AFTER and not self._woke:
                    # Maybe a lobby that hides its buttons: tap it once, only when the run starts on a screen
                    # unknown for a few looks (a screen in transition, or the filter window, is never tapped).
                    self._woke = True
                    sc = gearlist._Scale(shown.width, shown.height)
                    step = Step("click", "Tap the lobby once so it shows its buttons again.", "lobby:wake",
                                sc(WAKE_AT[0]), sc(WAKE_AT[1]))
                    self._update(step=step.as_dict(), message=step.why)
                    self._act(step, goal)
                    self._log(step, "app")
                    self._wait(1.0)
                    continue
                if tries["unknown"] > UNKNOWN_LOOKS:
                    raise Lost(step.why)
                self._puzzled = tries["unknown"] >= THINK_AFTER  # a transition passes in one look or two
                self._mood("think" if self._puzzled else "idle")  # (like a wait: think from the 2nd look on)
                self._wait(UNKNOWN_PAUSE)
                continue
            tries["unknown"] = 0
            self._woke = True  # only a run that starts on an unknown screen taps it (not a daily reset later)
            if step.kind == "stop":
                raise (Lost if step.what == "filter" else Stop)(step.why)  # a filter hides every hero
            key = step.key if step.kind != "scroll" else ("scroll",)
            tries[key] += 1
            limit = MAX_SCROLLS if step.kind == "scroll" else MAX_SAME
            if tries[key] > limit:
                if step.what.startswith("card:") and goal.card_clicked:
                    raise Stop(f"Clicked {goal.name}'s card {limit} times, but the title top left never read "
                               f"{goal.name} (read: {shown.title.strip('< ') or 'nothing'}). Skipped this hero.")
                raise Stop(f"Tried this {limit} times without the expected result: {step.why}")
            if step.kind == "wait":
                if step.what == "search:reread":
                    goal.rereads += 1
                self._puzzled = tries[key] >= THINK_AFTER
                self._mood("think" if self._puzzled else "idle")
                self._wait(0.6 if step.what in ("search:reread", "read-cards") else 0.3)
                continue
            self._act(step, goal)
            self._log(step, "app")
            self._wait(0.3 if step.kind != "type" else 0.5)
        raise Stop(f"Didn't reach {ctx.hero['displayName']} in {MAX_STEPS} steps.")

    def _act(self, step: Step, goal: Goal) -> None:
        if step.kind == "click":
            self._inp.click(step.x, step.y, click_kind(step))
        elif step.kind == "scroll":
            self._inp.scroll(step.x, step.y, step.notches)
        elif step.kind == "type":
            sc = gearlist._Scale(self._img.shape[1], self._img.shape[0])  # the capture just read
            self._inp.click(sc(CLEAR_AT[0]), sc(CLEAR_AT[1]), "button")  # never type on top of text the reader missed
            self._wait(0.2)
            self._inp.click(step.x, step.y, "button")
            self._wait(0.3)
            self._inp.type_text(goal.name, at=(step.x, step.y))
            goal.typed, goal.rereads = True, 0
        if step.what in ("search:clear", "search:go"):
            goal.typed, goal.rereads = False, 0
        if step.what == "filter:close":
            goal.filters_ok = self._filters_ok = True
        if step.what == "search:go":
            goal.searched = True
            goal.card_clicked = False
        elif step.what.startswith("card:"):
            goal.card_clicked = True
        elif step.what.startswith("card-walk:"):
            goal.card_clicked = True
            goal.walk += 1

    def _look(self, goal: Goal):
        from e7ge.reader import watch
        self._mood("think" if self._puzzled else "idle")  # thinking on every look was too often (Henwei)
        last, img, started = None, None, self._clock()
        while True:
            self._check()
            w, h, pixels = self._grab()
            img = assist.to_bgr(w, h, pixels)
            sig = watch.signature(img, (0, 0, gearlist.REF_W, gearlist.REF_H), gearlist._Scale(w, h))
            if watch.same(sig, last) or self._clock() - started > 3.0:
                break
            last = sig
            self._wait(0.1)
        self._still()  # the list has stopped scrolling: the chibi's pull pauses while this reading is worked out
        self._img = img
        shown = self._shown = self._read(img)
        step = nav_step(shown, goal)
        if step.kind != "wait" and step.what != "unknown":
            self._puzzled = False
        self._show(img, step)
        self._keep(img, shown, step)
        return shown, step

    def _tidy(self) -> None:
        """After giving up on a hero: leave the search box empty for the next one."""
        shown = self._shown
        if shown is None or not shown.popup or self._img is None:
            return
        try:
            sc = gearlist._Scale(self._img.shape[1], self._img.shape[0])
            step = Step("click", "Clear the search box for the next hero.", "search:clear", sc(CLEAR_AT[0]),
                        sc(CLEAR_AT[1]))
            self._act(step, Goal(""))
            self._log(step, "app")
            self._wait(0.3)
        except Exception:  # noqa: BLE001  a user stop is latched and stops the run at the next look
            pass

    def _keep(self, img, shown: NavScreen, step: Step) -> None:
        if self._save_dir is None or self._saved >= 400:
            return
        try:
            import json

            import cv2
            self._save_dir.mkdir(parents=True, exist_ok=True)
            self._saved += 1
            name = f"nav-{self._saved:03d}.png"
            cv2.imwrite(str(self._save_dir / name), img)
            line = {"frame": name, "t": round(self._clock(), 2), "hero": self._state.get("current"),
                    "step": step.as_dict(), "read": shown.as_dict()}
            with open(self._save_dir / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        except Exception:  # noqa: BLE001  saving must never stop a run
            pass

    def _show(self, img, step: Step) -> None:
        try:
            import cv2
            from e7ge.reader import watch
            out = img.copy()
            if step.x is not None:
                r = max(8, round(img.shape[1] / 60))
                cv2.circle(out, (step.x, step.y), r, (60, 200, 60), max(2, r // 4))
            frame = watch._jpeg(out)
        except ImportError:
            frame = None
        with self._lock:
            self._frame = frame

    def _log(self, step: Step, by: str, note: str | None = None) -> None:
        with self._lock:
            entry = {**step.as_dict(), "hero": self._state.get("current"), "by": by, "t": round(self._clock(), 2)}
            if note:
                entry["note"] = note
            self._state["log"].append(entry)
            self._state["seq"] += 1

    def _check(self) -> None:
        from e7ge.reader.equip import Stop
        if self._stop.is_set():
            raise Stop("Stopped from the page.")
        self._inp.check()

    def _wait(self, seconds: float) -> None:
        end = self._clock() + seconds
        while True:
            self._check()
            left = end - self._clock()
            if left <= 0:
                return
            self._sleep(min(0.05, left))

    def _open_game(self) -> None:
        """Nobody is at the PC: open the game and get it to a screen this run knows. In this thread; like an
        `Equipper` it catches its own stops and says why in its status."""
        from e7ge.reader.equip import Stop
        run = self._opening = self.opener(self._inp, self.helper, self._stop)
        try:
            run.run()
        finally:
            self._opening = None
        st = run.status()
        if st["state"] != "finished":
            err = Stop(" ".join(filter(None, (st["message"], st["error"]))))
            err.by = st["stoppedBy"]
            raise err
        self._check()  # a mouse move or F12 during its last reading: `begin` would forget it
        self._woke = True  # the lobby is awake; after a login the middle of an unknown screen can be a pack offer

    def _wait_for_game(self) -> None:
        from e7ge.reader import equip
        from e7ge.reader.equip import Stop
        started = self._clock()
        while True:
            if self._stop.is_set():
                raise Stop("Stopped from the page.")
            try:
                self._inp.check()
                self._update(state="running", message="Hands off the mouse: starting…")
                self._wait(equip.HANDS_OFF)
                return
            except Exception as e:
                if type(e).__name__ != "Stopped" or getattr(e, "reason", str(e)) != "not_in_front":
                    raise
                if hasattr(self._inp, "stopped"):
                    self._inp.stopped = None
            if self._clock() - started > equip.START_TIMEOUT:
                raise Stop(f"The game window wasn't brought to the front within {equip.START_TIMEOUT:.0f} seconds.")
            self._update(state="your turn", message="Click on the game window to start. (The app only clicks "
                                                     "while the game is the window in front.)")
            self._sleep(0.2)


FINDING = ("queued", "going")  # the hero's states in a one-hero run before it's equipped


class HeroRun:
    """One hero, live (the hero page's Equip and Undo): find the hero from whatever screen the game shows
    (lobby, its menu, the hero screen, another hero's Manage Equipment), the way a several-heroes run does,
    then equip it there. Henwei, 2026-12-11: "It should be able to find from any screen". A run started on
    the hero's own Manage Equipment screen arrives at once.

    A `Fleet` of this one hero does the work (so the chibi is the same as in a several-heroes run: it taps
    and presses its way there, cheers or looks confused at the end); its status is shown the way a one-hero
    run's is (`Equipper.status`), with `phase` "finding" until the hero's Manage Equipment screen is reached,
    then "equipping". A hero that can't be found or finished stops the run (a check stop: no Resume).
    Only for a hero in the scan (with a unitId): one without is equipped where the user opened it."""

    mode = "live"

    def __init__(self, key: str, context, make_equipper, inp, **kw):
        self.fleet = Fleet([key], context, make_equipper, inp, **kw)
        self.fleet.skip_spare = False  # the user asked for this very hero
        self.undo = False
        self._lock = threading.Lock()
        self._seq, self._seen = 0, None

    @property
    def helper(self):
        return self.fleet.helper

    @property
    def running(self) -> bool:
        return self.fleet.running

    @property
    def stopping(self) -> bool:
        return self.fleet.stopping

    def start(self) -> None:
        self.fleet.start()

    def stop(self) -> None:
        self.fleet.stop()

    def resume(self) -> None:
        self.fleet.resume()

    def run(self) -> None:
        self.fleet.run()

    def frame(self) -> bytes | None:
        return self.fleet.frame()

    def status(self) -> dict:
        f = self.fleet.status()
        hero, eq = f["heroes"][0], f.get("equip")
        finding = hero["state"] in FINDING or eq is None  # (a stop on the way leaves the hero "stopped")
        out = {"running": self.running, "mode": "live", "phase": "finding" if finding else "equipping",
               "hero": hero["name"], "state": f["state"], "message": f["message"], "slot": None, "step": f["step"],
               "slots": dict(hero.get("slots") or {}), "error": f["error"], "stoppedBy": f["stoppedBy"],
               "canResume": f["canResume"], "notchesPerRow": None}
        if eq is not None and not finding:
            out["slots"] = dict(eq.get("slots") or {})
            out["notchesPerRow"] = eq.get("notchesPerRow")
            if hero["state"] == "equipping" and f["state"] not in ("stopped", "finished"):
                out.update({k: eq.get(k) for k in ("state", "message", "slot", "step")})
                out["error"] = out["error"] or eq.get("error")
        if f["state"] == "finished":  # the one hero's outcome is the run's
            if hero["state"] in ("done", "partly"):
                out["message"] = hero.get("message") or f["message"]
            else:  # it couldn't be found or finished: stopped by a check (or an error), like a one-hero run
                out["state"] = "stopped"
                out["message"] = hero.get("message") or f["message"]
                out["stoppedBy"] = (eq or {}).get("stoppedBy") or "check"
                out["error"] = (eq or {}).get("error")
        nav = [{**entry, "slot": None} for entry in f["log"]]
        out["log"] = sorted(nav + list((eq or {}).get("log") or []), key=lambda e: e.get("t") or 0)[-40:]
        with self._lock:  # one counter for the page, whichever part changed (a resumed run has a new Equipper)
            # (running too: the fleet's last change comes before its thread ends, and the page stops
            # polling only once it sees running False)
            seen = (f["seq"], id(self.fleet._equipper), (eq or {}).get("seq"), out["running"], out["canResume"])
            if seen != self._seen:
                self._seen, self._seq = seen, self._seq + 1
            out["seq"] = self._seq
        return out
