# E7 Gear Equipper

A Windows app for **Epic Seven** (Steam client) that puts the gear [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) planned onto your heroes, so you don't have to move every piece by hand.

For every hero it shows what the hero **wears now** in game, what the **optimizer wants** it to wear, and where each piece is (who wears it, inventory or storage, which stat to sort the in-game list by, and the row and column). Then it can **equip the gear for you**: it clicks through the game's Manage Equipment screen, checks every item's stats before pressing Change, and stops the moment you move the mouse or press F12. It can also go from hero to hero for a whole list of heroes, or just **guide** you step by step while you click yourself.

> **Warning:** automating the game breaks Epic Seven's terms of service and can get your account banned. Only **Equip for me**, **↩ Undo equip** and **Equip several heroes** click in the game; everything else only reads.

## Thanks to Fribbels

This app would not exist without **[Fribbels](https://github.com/fribbels)** and his [Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer). It builds on his work in several ways:

- the builds come from his optimizer's save file, and the app can export moved builds back into it;
- loading gear from the game works like his auto importer and uses **his decoding server** to turn the game's traffic into gear and heroes;
- the "how to find it" positions are a port of his optimizer's item locator (`app/js/lib/locator.js`), and the gear conversion a port of his `scanner.js`;
- hero data, portraits and set/gear icons are downloaded from his repository (they are not copied into this one).

All credit for the optimizer, the importer and the decoding server goes to him. If you find this useful, go star [his repository](https://github.com/fribbels/Fribbels-Epic-7-Optimizer). This app is for personal use; please ask Fribbels before sharing it, since it relies on his server.

## Requirements

- Windows 11 with **Python 3.15** ([python.org](https://www.python.org/downloads/)). `run.bat` starts the app with it. 3.15 is the only Python you need: see [One Python](#one-python) to let Fribbels' auto importer use it too.
- For the app window: `py -3.15 -m pip install pywebview` (without it, the app opens in your browser instead).
- For the gear scanner:
  - [Npcap](https://npcap.com/#download) (the same driver Fribbels' auto importer uses),
  - the Python package scapy: `py -3.15 -m pip install scapy`.
- For reading the game screen (**Equip for me**, **Guide me**, **Watch the game**, **Read screen once**), a few more packages. In PowerShell:
  `py -3.15 -m pip install numpy opencv-python-headless winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams winrt-Windows.Globalization winrt-Windows.Foundation winrt-Windows.Foundation.Collections`
  The first read also downloads a text recognition model (about 21 MB).
- Fribbels' Epic 7 Optimizer for the builds.

## Quick start

1. **Install** the requirements above, then double-click **`run.bat`** in this folder. The app opens in its own window. (Run `run.bat shortcut` once to get a desktop and Start menu shortcut, see [The app window](#the-app-window).)
2. **Load your gear.** Leave the app open and start Epic Seven. When the game reaches the lobby, the app reads all your gear and heroes by itself; the **Auto-load** line at the top says what it's doing. Was the game already open? Use **☰ Menu → Reload gear (restarts the game)**. More in [Loading your gear](#loading-your-gear).
3. **Load your builds.** In Fribbels' optimizer, optimize and click **Equip** on the builds you want. The app reads `Documents\FribbelsOptimizerSaves\autosave.json` by itself and picks up changes within a few seconds.
4. **Pick a hero** on the left. Heroes with gear to put on show **"N to equip"**; sort the list by *Items to equip* to have them on top.
5. **Equip it.** In the game, open that hero's **Manage Equipment** screen. In the app, press **Equip for me** and let go of the mouse. The app does the six slots and shows *Finished: 6 of 6*. Move the mouse or press **F12** to stop at any time; **▶ Resume** goes on from there.
6. **Many heroes at once:** **☰ Menu → Equip several heroes…**, untick the ones to leave alone, press **Start**.

Not sure what a button does? **Hover over it**: every button, badge and setting has a short description.

## The app at a glance

- **Top bar:** **Gear** is when your gear was last loaded from the game, **Auto-load** says whether the app is listening for the game to start, **Builds** is the Fribbels save it reads. Hover them for more.
- **Hero list (left):** search by name, filter by element and class (click the icons; click again to turn a filter off), and sort by items to equip, name, stats or stars (the arrow button flips the order). Tags on the right: **N to equip**, **done** (already wears its whole plan), **incomplete** (the Fribbels build has fewer than 6 pieces, so it's left out of the counts and of *Equip several heroes*), **no gear**.
- **Hero page (right):** the hero's optimizer stats, the **In the game** buttons, and one card per slot with the planned item, its status (hover the coloured badge for what it means), **How to find it**, and what the hero wears now. Tick **Done in game** if you equip a piece yourself without the app watching.
- **☰ Menu:**

| Menu item | What it does |
|---|---|
| Equip several heroes… | Equip a list of heroes in one run (the app goes from hero to hero in the game). |
| Load gear from the game… | Turn auto-loading on or off, scan by hand like Fribbels' importer, or import a `gear.txt`. |
| Reload gear (restarts the game) | Force-quits Epic Seven and starts it again through Steam, so the game sends your gear again. Use it after farming, enhancing or selling. |
| Save a screenshot of the game | Saves a picture of the game window, handy for reporting a problem. |
| Export moved builds to Fribbels | Writes a save Fribbels can load, with the builds you moved in this app. |
| Open Fribbels' optimizer | Starts the optimizer. |
| Open another optimizer save… | Read builds from a different Fribbels save file. |
| Refresh the page | Re-reads the save and the gear now (the app also does this every few seconds). |
| Settings | Items per row, where Fribbels is installed, which save to read, the game's screen size. |

## Equipping heroes

The **In the game** box on a hero's page has four buttons:

| Button | Clicks in the game? | What it does |
|---|---|---|
| **Equip for me** | Yes | Puts the whole plan on the hero, slot by slot, by itself. |
| **Guide me** | No | Shows one step at a time; you do it, the app checks it and shows the next. |
| **Watch the game** | No | Keeps reading the game 5 times a second while you do everything yourself, and tells you where the planned item is and whether you picked the right one. |
| **Read screen once** | No | The same as Watch, once. |

After a run, **↩ Undo equip** appears: it puts back what the hero wore before (it clicks too).

### Equip for me and Guide me

Both work on the hero's whole plan, slot by slot: open the slot's tab, sort Substat 1 by the stat the app suggests (highest first), scroll to the planned item, select it, check it, press **Change**. Slots that already wear the planned item, or have nothing planned, are skipped. The page shows the current step, the list of steps done, and the game picture with the next click marked.

- **Equip for me** does the clicking and scrolling itself. Open the hero's **Manage Equipment** screen in the game first, press the button and let go of the mouse; the app brings the game to the front (if it doesn't, click the game once) and only clicks while the game is the window in front. For each slot it checks the selected item's stats against the plan, then presses **Change** and the **Change** button of the game's confirm dialog, and goes on with the next slot. It doesn't judge the result by the item's picture, because many items look alike.
  - **To stop:** press **F12** or move the mouse (or **■ Stop** on the page). It also stops by itself when something unexpected shows up: another screen, a popup, an item that isn't the planned one, or a click that doesn't do what it should. It never tries blindly again.
  - **▶ Resume:** stopped by accident (you moved the mouse, pressed F12, or another window came to the front)? Press **▶ Resume** on the hero's page: the app reads the screen again and goes on from there. Slots already done are left alone, and if it stopped with the game's confirm dialog open, it confirms it. Resume isn't offered when the app stopped because a check failed.
- **Guide me** never clicks. It shows one step at a time; you do it in the game, the app sees it and shows the next one. Use it to learn the steps or to check them.
- **↩ Undo equip** puts back the gear the hero wore before its first **Equip for me** (as your scan knew it then), the same way: it clicks through the six slots. Pieces that came from other heroes go to your inventory, not back to those heroes. A slot that was empty before is left as it is. Once everything is back, the button goes away until the next **Equip for me**.
- Every run keeps the pictures it read, with what it decided, in `%LOCALAPPDATA%\E7GearEquipper\screens\equip-<date and time>\` (the last 5 runs), so a problem can be looked at afterwards.
- The first scrolls measure how far one turn of the mouse wheel moves the list; the page shows the result.

### Equip several heroes

**☰ Menu → Equip several heroes…** lists every hero with planned gear that's in your inventory or on another hero. Heroes whose build in Fribbels has fewer than 6 pieces (for example only 5 planned) are left out; they're named under the list. The hero list on the left doesn't count them as "to equip" either; they show **incomplete** instead. All are ticked; untick the ones to leave alone (**Tick all** / **Untick all**). Open Epic Seven in the lobby, on the hero screen or on any hero's **Manage Equipment** screen, press **Start** and let go of the mouse (if the game doesn't come to the front, click it once).

From the lobby, the app opens the menu with the four-squares button at the top right and picks **Hero** in it. If the lobby was left alone long enough that its buttons are hidden, the app taps the middle of the lobby once first (only when a run starts on a screen it doesn't know).

For each ticked hero the app goes back to the hero screen, opens **Search**, types the hero's name, clicks the hero's card, makes sure the gearing page (2nd icon on the left) is open, presses **Manage Equipment** and then does what **Equip for me** does. Pieces planned for this hero are taken from other heroes when needed.

- Two heroes with the same name both show up in the search. The app tells them apart by the gear they wear (mainly the rank of each piece, against your scan). If it can't, it skips that hero.
- If a filter (element, class or grade) is still on in the game's hero list, the search would find nobody, so the app opens the filter window and sets Element, Class and Grade back to **All** first.
- A hero that can't be finished (an item that isn't the planned one, say) is marked ✗ and the run goes on with the next. Three in a row stop the run.
- A screen the app doesn't know for more than about 5 seconds (daily reset, lost connection) stops the run. So do **F12**, moving the mouse, and **Stop**. Every equip is saved in the scan as it happens.
- After such a stop, **▶ Resume** goes on with the same run: the hero it stopped on first, then the ones not started yet. Heroes already done, or marked ✗, are left alone. Get the game back to the lobby, the hero screen or any Manage Equipment screen, press Resume, and click the game window. **Start again** starts a new run with the ticked heroes instead (heroes that are done no longer show up).
- **↩ Undo equip** on a hero's page works for heroes done this way too.
- Pictures of the run are kept in `%LOCALAPPDATA%\E7GearEquipper\screens\fleet-<date and time>\` (the last 5 runs).

Window size: everything is read correctly down to 1024 × 576. Below that the item details start to be misread, so the app warns below 1152 × 648. The default 1493 × 840 works well.

### Watch the game and Read screen once

On a hero's page, **In the game → Read screen once** looks at the game window and tells you where the planned item is. It only reads the screen; it never clicks.

1. In the game, open that hero's **Manage Equipment** screen and the tab of the slot you want (Weapon, Helmet, ...).
2. Sort the list with **Substat 1** (the page tells you which stat is quickest), or leave it on *All*.
3. Click **Read screen once**. The app works out how the list is sorted and how far it's scrolled, then says where the planned item is: marked in green on the picture when it's on screen, or how many rows to scroll.
4. Click that item in the game and click **Read screen once** again. The app reads the item's details on the left and compares every stat with the plan: ✓ means it's the right item, ✗ lists what's different.

It also helps along the way:

- With the **Substat 1** list open, it marks the stat to pick and tells you when the direction is lowest first (click the arrow so ▼ is white).
- With no item selected, it reads the hero's own six items at the top left and the stats column. Per slot, ✗ means the hero's item has a different rank or set than the plan, ✓ means it fits and the scan says it's equipped, and ? means it fits but isn't confirmed (many items share a rank and set). The set icon of the Hit set is often not recognised there; that never causes a ✗. Next to that, a small table puts the hero's stats in game next to the optimizer's. When everything is on, it says so. A small difference (for example Attack) can come from the artifact or other bonuses the optimizer counts differently; a big one means an item isn't the planned one.
- If a dialog lies over the screen, it reads nothing else and asks you to close it first.

**Watch the game** does the same without clicking anything in the app: it reads the game five times a second and keeps the instructions and the picture up to date while you sort, scroll and click in the game. While the list moves, the position updates right away; the numbers under the items and the details on the left fill in once it stops moving. When you press **Change** in the game, the game asks you to confirm (it shows the hero's CP before and after); the app tells you so. After you confirm, the game jumps back to the Weapon tab with nothing selected. The app then writes the equip into your scan (it had checked the item's stats before you pressed Change), so the slot shows as equipped without a new scan. If you press Cancel instead, nothing is saved. Click **■ Stop watching** when you're done; it also stops by itself when you open another hero or close the page. It only reads the screen; it never clicks.

While watching, the app also records what happens in the game, so problems can be checked afterwards. Whenever something changes (a pop-up appears, the **Change** button turns green or grey, the selected item changes, or an equip is saved), it saves the game pictures from the 3 seconds before and the 2 seconds after as PNG files. It also keeps a small log of every read. They go into a `watch-<date and time>` folder inside `screens` in the app's data folder (`%LOCALAPPDATA%\E7GearEquipper\screens`); the page shows the exact folder and how many pictures it saved. The last 5 recordings are kept, and at most 400 pictures each.

The position hints come from your last scan, so they can be off if your gear changed since. The ✓ check reads the item itself, so trust it over the position. The app also warns when the game shows another hero than the page.

## Loading your gear

Leave the app open and start Epic Seven. When the game reaches the lobby, the app reads your gear and heroes by itself (the **Auto-load** line at the top says what it's doing). To include storage items, open your storage within three minutes of reaching the lobby.

- The game only sends your gear when it starts; it has no log out. To load again while playing (after farming, enhancing or selling), use **☰ Menu → Reload gear (restarts the game)**: the app force-quits the game (no quit question), starts it again through Steam, and you tap through the title screen. Gear changed with **Equip for me**, **Guide me** or **Watch the game** is updated without a reload.
- If the game was already open when you started the app, the app missed its start: use **Reload gear** once.
- Every load also writes a **`gear.txt` for Fribbels** in `Documents\FribbelsOptimizerSaves`. In Fribbels: **Importer → Merge** and pick that file, and the optimizer has the same gear.
- Turn it off, or scan by hand like Fribbels' importer (close the game, **Start scan**, open the game, **Stop scan**), in **☰ Menu → Load gear from the game…**. Already have a `gear.txt` from Fribbels' importer? Use **Import gear.txt…** in the same window.
- To read builds from another save than the autosave, use **☰ Menu → Open another optimizer save…** (or **Settings**), or start with `run.bat --save "C:\path\to\export.json"`.

## More features

### Moving a build to another hero

On a hero's page, click **Move build to another hero…**. A page opens with your heroes, with search and element/class filters; pick who gets the build (e.g. move Peira's build to Moro). The app then shows that gear as Moro's plan, with where to find each piece, and Peira's page says where her build went (**Undo** puts it back). Moro's old planned pieces are taken off the plan.

Heroes Fribbels doesn't have yet are fine: they're marked *not in Fribbels — will be added*, and the export adds them to Fribbels. If you add that hero in Fribbels yourself before exporting, the app uses the one you added instead of making a second copy. Under **Create a new hero** you can search every hero in Fribbels' hero list to create one you didn't scan.

To get the moves into Fribbels, use **☰ Menu → Export moved builds to Fribbels**. It writes your optimizer save, with the moves applied, as a new file next to your autosave (`…-e7ge-export.json`). In Fribbels: **Importer** tab → **Save / Load optimizer data** → **Load data**, and pick that file. Once Fribbels' autosave has the moved builds, the moves disappear from the app by themselves.

### Opening Fribbels

**☰ Menu → Open Fribbels' optimizer** starts the optimizer from its default install folder (`C:\Program Files\FribbelsE7Optimizer`). If it isn't there, the app asks for the path to `FribbelsE7Optimizer.exe` once (Shift + right-click the file → **Copy as path**) and remembers it. Change it later under **☰ Menu → Settings**.

### Back and forward

Every hero, the move page and the settings page have their own address, so the side buttons on your mouse (or Alt + ← / →) move between them.

### The app window

The app runs in its own window (Windows' built-in Edge WebView2, through pywebview). Closing the window stops the app. Starting it a second time brings the open window to the front.

- **A shortcut without the black console window:** run `py -3.15 -m e7ge shortcut` once (or `run.bat shortcut`). It puts **E7 Gear Equipper** on your desktop and in the Start menu. If the app won't start from the shortcut, the reason is in `%LOCALAPPDATA%\E7GearEquipper\app.log`.
- **Still want the browser?** `run.bat --browser`.
- "Done in game" ticks you made in the browser stay in the browser; the window keeps its own.

**During Guide me, Equip for me and Equip several heroes**, the app window locks itself behind Epic Seven: it moves right under the game window, the game comes to the front, and clicks on the app do nothing, so a stray click can't take the focus away from the game. A thin strip under the game window (above it, if there's no room below) shows the current step and which slots are done. You can click through the strip. **F12 stops the run** in both modes. When the run ends, the app window works again and the strip disappears after a few seconds.

### One Python

The app needs only Python 3.15. Fribbels' auto importer starts Python with a plain `py`, which picks the default version on your PC. To make that 3.15 as well:

1. Install scapy for 3.15 (already done if the gear scanner works): `py -3.15 -m pip install scapy`.
2. Make 3.15 the default for `py`: create the file `%LOCALAPPDATA%\py.ini` containing
   ```
   [defaults]
   python=3.15
   ```
   Check it with `py --version`.
3. Try Fribbels' auto importer once. If it works, uninstall the older Python under **Settings → Apps → Installed apps**.

### How scanned heroes are matched to optimizer heroes

By name. When you own a hero twice, the app uses the optimizer's own import data to work out which copy the optimizer build belongs to. If it guesses wrong, or can't tell, choose the build in the hero's **Optimizer build** list. Your choice and nicknames are kept.

### Items per row

Row and column depend on how many items fit in one row of the in-game gear list. Set **Items per row** under **☰ Menu → Settings** to match your game window (default 5).

### Game screen captures

**☰ Menu → Save a screenshot of the game** takes a picture of the Epic Seven window and saves it as a PNG in `%LOCALAPPDATA%\E7GearEquipper\screens`. It works even when other windows cover the game, but not when the game is minimised. Nothing is sent to the game. These pictures are the start of screen reading (roadmap step 5).

**Game screen size** under **☰ Menu → Settings** is the size of the game's picture without the window border (1493 × 840 by default, in a window). Captures are checked against it; **Read screen once** measures the window itself and works at other sizes too. Click **Use the game's current size** to read it from the running game. If you switch to full screen, set it to your monitor's size, for example 1920 × 1080. A capture warns you when the game's size doesn't match the setting.

### Where your data is kept

The latest scan, nicknames, links, the game screen size, screen captures (the last 10 pictures from **Read screen once** too), moved builds, the Fribbels location, downloaded icons and the text recognition model are stored in `%LOCALAPPDATA%\E7GearEquipper` (`settings.json` holds the settings). Ticks for **Done in game** are kept in your browser.

## About the scanner

The scanner works like Fribbels' auto importer: it listens to the game's network traffic (TCP ports 5222 and 3333) while the game loads, then sends what it captured to **Fribbels' decoding server**, the same one his optimizer uses, which returns your gear and heroes. Points to know:

- Only reading: nothing is sent to the game, so the ban risk is the same as using Fribbels' importer.
- The decoding server belongs to Fribbels. It has no public API and can change at any time; if his importer breaks, so does this one. It's used here for personal use; ask Fribbels before sharing this tool.
- The decoder is a separate part (`src/e7ge/scanner/decode.py`), so it can be swapped for another one later.

Icons and hero data (element, class, portrait) are downloaded from Fribbels' optimizer repository on GitHub the first time they're needed and cached on your PC. They are not part of this repository.

## How positions are worked out

Same method as the optimizer's own item locator (`app/js/lib/locator.js`): take every item of that slot that is not in storage, sort by one of the item's substats (highest first, newest item first on ties), and pick the substat that puts the item nearest the top. Positions use your latest scan, so scan again after getting, selling or storing gear.

Checked in the Steam client: **Substat 1** both sorts the list and hides items without that stat, items worn by heroes are in the list too, and a row holds 5 items.

| Status | Meaning |
|---|---|
| Already equipped | The hero wears it in game. Nothing to do. |
| On another hero | Another hero wears it; equipping it takes it off them. |
| In inventory | Nobody wears it. |
| In storage | Move it to your inventory first, then scan again. |
| Not in scan | The optimizer has it, but your latest scan doesn't: sold, extracted, or in storage. |
| Not scanned | The item has no in-game ID (entered by hand or via screenshots). Re-import it into the optimizer. |

## Terminal version

```bash
py -3.15 -m e7ge list --save path\to\autosave.json --width 5
```

Add `--hero Aki` for one hero, `--all` to include finished slots, `--no-scan` to ignore the app's own scan. Run from the repository folder with `set PYTHONPATH=src` first, or install it with `pip install .[scanner]`.

### Testing the mouse (first step of automatic equipping)

This checks that the app's clicks land in the right place on your screen. Open a hero's Manage Equipment screen in the game, then in a terminal in the repository folder:

```bash
set PYTHONPATH=src
py -3.15 -m e7ge input-test           # dry run: prints where it would point, sends nothing
py -3.15 -m e7ge input-test --live    # really moves the mouse
```

With `--live`, click the game window to bring it to the front, then let go of the mouse. The app points at the six slot tabs and the Change button, then clicks each slot tab in turn and ends on Weapon. It never clicks Change. Add `--no-clicks` to only point.

It stops straight away when you press **F12**, move the mouse, or switch to another window, and it never clicks outside the game.

## Development

```bash
py -3.15 -m pip install -e ".[dev,scanner,reader]"
py -3.15 -m pytest
```

- `src/e7ge/save.py`: reads the optimizer save.
- `src/e7ge/scanner/`: capture (`capture.py`), decoder (`decode.py`), conversion of raw game data (`convert.py`, a port of Fribbels' `scanner.js`).
- `src/e7ge/locator.py`: in-game list position (port of the optimizer's locator).
- `src/e7ge/overview.py`: heroes, links, duplicates, per-slot status and location.
- `src/e7ge/gamedata.py`: hero data and icons, downloaded and cached.
- `src/e7ge/moves.py`: moving builds between heroes and the Fribbels save export.
- `src/e7ge/fribbels.py`: finding and starting Fribbels' optimizer.
- `src/e7ge/screen.py`: screenshots of the game window and the game screen size setting.
- `src/e7ge/reader/`: reading the gear list from a screenshot (`gearlist.py`), Windows' text recognition (`ocr.py`), the number recognizer (`rec.py`), matching with the scan (`match.py`) and the messages (`assist.py`).
- `src/e7ge/inputs.py`: mouse and keys for the game (Windows SendInput), with a dry run and the F12 / mouse / window stops.
- `src/e7ge/server.py`, `src/e7ge/web/`: the local app (standard library only, binds to 127.0.0.1).
- `tests/`: sample optimizer save and decoder responses, and the tests.

## Roadmap

1. ✅ Viewer: what each hero should wear and where to find it.
2. ✅ Own gear scanner, icons, filters and sorting, duplicate heroes and nicknames.
3. ✅ Move builds between heroes, export to Fribbels, open Fribbels.
4. ✅ One menu, settings page, move-build page with search and hero creation, back/forward.
5. Screen reading of the Steam client (English): recognise screens, read item stats. No clicking. Done so far: **Save a screenshot of the game**, and **Read screen once** (finds the planned item in the gear list and checks the selected item).
6. Watch mode: the app keeps reading the game and updates the instructions as you click. Done: **Watch the game** (5 reads a second, equips seen in the game are saved in the scan).
7. Automatic equipping. Done: **Guide me**, **Equip for me** (one hero, including Change and its confirm dialog; worked end to end on 2026-12-05), **↩ Undo equip**, and **Equip several heroes** (goes from hero to hero through the hero screen's Search; not yet tried in the game). The input layer can be checked on its own with `input-test` (points at and clicks the slot tabs, never Change).

Automating the game breaks Epic Seven's terms of service and can get your account banned. Everything up to step 6 only reads. The `input-test --live` command clicks the slot tabs only.
