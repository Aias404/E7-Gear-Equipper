# E7 Gear Equipper

A Windows app for **Epic Seven** (Steam client) that puts the gear [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) planned onto your heroes, so you don't have to move every piece by hand.

For every hero it shows what the hero wears now, what the optimizer wants it to wear, and where each piece is. Then it can **equip the gear for you**: it clicks through the game's Manage Equipment screen, checks each item's stats before pressing Change, and stops the moment you move the mouse or press **F12**. It can do one hero or a whole list of heroes in one run, or guide you step by step while you click yourself.

> **Warning:** automating the game breaks Epic Seven's terms of service and can get your account banned. Only **Equip for me**, **↩ Undo equip** and **Equip several heroes** click in the game. Everything else only reads.

![A hero's page: the planned gear, where to find each piece, and the Equip for me button](docs/images/hero-page.png)

## What you need

- Windows 11 with **Python 3.15** ([python.org](https://www.python.org/downloads/)).
- [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer), for the builds.
- [Npcap](https://npcap.com/#download), the same driver Fribbels' auto importer uses, for loading your gear from the game.
- A few Python packages. In PowerShell:

  ```
  py -3.15 -m pip install pywebview scapy numpy opencv-python-headless winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams winrt-Windows.Globalization winrt-Windows.Foundation winrt-Windows.Foundation.Collections
  ```

  The first time the app reads the game screen, it also downloads a small text recognition model (about 21 MB).

## Getting started

1. **Start the app:** double-click **`run.bat`**. It opens in its own window. Run `run.bat shortcut` once for a desktop and Start menu shortcut.
2. **Load your gear:** keep the app open and start Epic Seven. Once you reach the lobby, the app reads all your gear and heroes by itself. Was the game already open? Use **☰ Menu → Reload gear (restarts the game)**.
3. **Load your builds:** in Fribbels' optimizer, click **Equip** on the builds you want. The app reads Fribbels' save by itself and picks up changes within a few seconds.
4. **Pick a hero** on the left. Heroes with gear to put on show **"N to equip"**.
5. **Equip it:** in the game, open that hero's **Manage Equipment** screen. In the app, press **Equip for me** and let go of the mouse. The app does the six slots and says *Finished: 6 of 6*.

Not sure what a button does? **Hover over it**: every button has a short description.

## Equipping

On a hero's page, the **In the game** box has these buttons:

| Button | Clicks in the game? | What it does |
|---|---|---|
| **Equip for me** | Yes | Puts the hero's whole plan on, slot by slot. |
| **Guide me** | No | Shows one step at a time. You do it, the app checks it and shows the next step. |
| **Watch the game** | No | Reads the game 5 times a second while you do everything yourself, and tells you where the planned item is and whether you picked the right one. |
| **Read screen once** | No | Does the same as Watch the game, but only once. |
| **↩ Undo equip** | Yes | Shows up after a run. Puts back what the hero wore before. Pieces taken from other heroes go to the inventory. |

- **Stopping:** press **F12** or move the mouse. The app also stops by itself when something unexpected shows up (another screen, a popup, an item that isn't the planned one). It never tries blindly again.
- **▶ Resume** goes on from where it stopped, leaving finished slots alone. It isn't offered when a check failed.
- While a run is going, the app window hides behind the game so a stray click can't take the focus away. A thin strip under the game shows the current step.

### Many heroes at once

**☰ Menu → Equip several heroes…** lists every hero with gear to put on. Untick the ones to leave alone, open the game on the lobby, the hero screen or any Manage Equipment screen, and press **Start**. The app finds each hero with the game's Search, equips it and goes on to the next. If two heroes have the same name, it tells them apart by the gear they wear. If a filter is on in the game's hero list, it sets Element, Class and Grade back to *All*. Builds with fewer than 6 pieces in Fribbels are left out; use **Equip for me** for those.

![The Equip several heroes page](docs/images/several-heroes.png)

## Loading your gear

The game only sends your gear and heroes when it starts, and the Steam client has no log out. So:

- **The app listens while it's open** and reads your gear each time Epic Seven reaches the lobby. To include storage, open your storage within three minutes of reaching the lobby.
- **To load again** after farming, enhancing or selling, use **☰ Menu → Reload gear (restarts the game)**. The app closes the game, starts it again through Steam, and you tap through the title screen.
- Equips done with this app are saved right away, without a reload.
- Every load also writes a **`gear.txt` for Fribbels** in `Documents\FribbelsOptimizerSaves`. In Fribbels: **Importer → Merge**, then pick that file.
- **☰ Menu → Load gear from the game…** turns auto-loading off. It also lets you scan by hand like Fribbels' importer, or import a `gear.txt`.

The app reads the game's network traffic the same way Fribbels' importer does, and decodes it with **Fribbels' decoding server**. Nothing is sent to the game.

## Everything else

![The menu](docs/images/menu.png)

- **Move a build to another hero:** on a hero's page, **Move build to another hero…**. This also works for a hero Fribbels doesn't have yet. Then **☰ Menu → Export moved builds to Fribbels** writes a save that Fribbels can load (**Importer → Save / Load optimizer data → Load data**).
- **Duplicate heroes** show as *Aki #1* and *Aki #2*, and you can give each one a nickname. If the app links the wrong copy to a Fribbels build, change it in the hero's **Optimizer build** list.
- **How to find it** on each slot says which stat to sort the in-game list by (**Substat 1**), and the row and column where the item will be.
- **☰ Menu → Settings:** items per row, where Fribbels is installed, which save file to read, and the game's screen size. The default 1493 × 840 window works well. Anything down to 1024 × 576 is read correctly.
- **Back and forward** with your mouse's side buttons or Alt + ← / →.
- `run.bat --browser` opens the app in your browser instead of its own window.

### Fribbels' auto importer and Python

Fribbels' auto importer starts plain `py`, which might start an older Python. To make it use 3.15 too, create the file `%LOCALAPPDATA%\py.ini` with:

```
[defaults]
python=3.15
```

Check it with `py --version`.

### Where your data is kept

Your gear, settings, nicknames, moved builds, icons and screenshots are all in `%LOCALAPPDATA%\E7GearEquipper`. Every equip run keeps the pictures it read in `screens\equip-…` or `screens\fleet-…` (the last 5 runs), so a problem can be looked at afterwards. If the app won't start from the shortcut, the reason is in `app.log` there.

## Status

Every planned feature is built:

- the viewer;
- loading gear from the game;
- moving builds and exporting them to Fribbels;
- screen reading and Watch the game;
- Equip for me (one hero);
- Equip several heroes.

**Equip for me** has equipped all six slots on its own, and **Equip several heroes** has searched for and equipped heroes. These parts haven't been used live yet:

- **↩ Undo equip**;
- **▶ Resume**;
- starting a several-heroes run from the lobby;
- the force quit in Reload gear.

Problems on your game? Use **☰ Menu → Save a screenshot of the game** and include the run's `screens` folder.

## For developers

```bash
py -3.15 -m pip install -e ".[dev,scanner,reader]"
py -3.15 -m pytest
```

The app uses only Python's standard library, plus the optional packages above. The code lives in `src/e7ge/`, and `CLAUDE.md` describes how it's built. `py -3.15 -m e7ge list` prints the plan in a terminal. `py -3.15 -m e7ge input-test --live` checks that clicks land in the right place: it clicks the six slot tabs, never Change.

## Thanks to Fribbels

This app wouldn't exist without **[Fribbels](https://github.com/fribbels)** and his [Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer). It uses his work in several ways:

- the builds come from his optimizer's save file;
- loading gear works like his auto importer and uses his decoding server;
- the "how to find it" positions are a port of his item locator;
- hero data and icons are downloaded from his repository. They aren't copied into this one, and the screenshots above leave them out.

All credit for the optimizer, the importer and the decoding server goes to him. If this is useful to you, give [his repository](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) a star. This app is for personal use: it relies on his server, so ask Fribbels before sharing it.
