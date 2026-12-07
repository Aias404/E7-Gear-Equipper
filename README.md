# E7 Gear Equipper

A Windows app for **Epic Seven** (Steam client) that puts the gear [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) planned onto your heroes, so you don't have to move every piece by hand.

For every hero it shows what the hero wears now, what the optimizer wants it to wear, and where each piece is. Then it can **equip the gear for you**: it clicks through the game's Manage Equipment screen, checks each item's stats before pressing Change, and stops the moment you move the mouse or press **F12**. It can do one hero or a whole list of heroes in one run, or guide you step by step while you click yourself.

> **Warning:** automating the game breaks Epic Seven's terms of service and can get your account banned. Only **Equip**, **↩ Undo** and **Equip several heroes** click in the game. Everything else only reads.

![A hero's page: the planned gear, where to find each piece, and the Equip button](docs/images/hero-page.png)

## What you need

- Windows 11.
- [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer), for the builds.
- [Npcap](https://npcap.com/#download), the same driver Fribbels' auto importer uses, for loading your gear from the game.

The first time the app reads the game screen, it downloads a small text recognition model (about 21 MB).

## Getting started

1. **Download** `E7GearEquipper.exe` from the [latest release](https://github.com/Aias404/E7-Gear-Equipper/releases/latest) and put it in any folder. Nothing to install: double-click it. Windows may warn that it doesn't know the app: **More info → Run anyway**. Right-click it → **Pin to Start** or **Send to → Desktop** for a shortcut.
2. **Load your gear:** keep the app open and start Epic Seven. Once you reach the lobby, the app reads all your gear and heroes by itself. Was the game already open? Use **☰ Menu → Reload gear**.
3. **Load your builds:** in Fribbels' optimizer, click **Equip** on the builds you want. The app reads Fribbels' save by itself and picks up changes within a few seconds.
4. **Pick a hero** on the left. Heroes with gear to put on show **"N to equip"**. The six small squares next to each hero are its gear slots, laid out like in the game: green is on, gold is still to equip, an orange ring can't be equipped yet (storage or not in your gear), an empty square has nothing planned.
5. **Equip it:** in the game, open that hero's **Manage Equipment** screen. In the app, press **Equip** and let go of the mouse. The app does the six slots and says *Finished: 6 of 6*.

Not sure what a button does? **Hover over it**: every button has a short description.

**Updates come by themselves.** The app checks GitHub when it starts and every 6 hours. Small fixes download in the background and are used from the next start (or press **Restart to update** at the top). A bigger update, a new version of the exe, shows an **Update to v…** button: it downloads the new exe, swaps it in and restarts the app. Your gear, settings and nicknames stay, because they are kept outside the exe. **App** in the top bar shows your version and what the updater is doing: checking, downloading, update ready, or up to date. Turn it off or check by hand in **Settings → Updates**.

## Equipping

On a hero's page, the **Equip in game** box has these buttons:

| Button | Clicks in the game? | What it does |
|---|---|---|
| **Equip** | Yes | Puts the hero's whole plan on: picks the planned piece on each tab, then presses **Change** once for all of them. |
| **Guide me** | No | Shows one step at a time. You do it, the app checks it and shows the next step. |
| **Read screen** | No | Reads the game once: where the planned item of the open tab is, and whether the selected item is the right one. |
| **↩ Undo** | Yes | Shows up after a run. Puts back what the hero wore before. Pieces taken from other heroes go to the inventory. |

- **Stopping:** press **F12** or move the mouse. The app also stops by itself when something unexpected shows up (another screen, a popup, an item that isn't the planned one). It never tries blindly again.
- **▶ Resume** goes on from where it stopped, leaving finished slots alone. It isn't offered when a check failed.
- While a run is going, the app window hides behind the game so a stray click can't take the focus away. A thin strip under the game shows the current step.

### Many heroes at once

**☰ Menu → Equip several heroes…** lists every hero with gear to put on. Untick the ones to leave alone, open the game on the lobby, the hero screen or any Manage Equipment screen, and press **Start**. The app finds each hero with the game's Search, equips it and goes on to the next. If two heroes have the same name, it tells them apart by the gear they wear. A spare copy that was never levelled (plain stars, max level 50) is skipped when you have a levelled one. If a filter is on in the game's hero list, it sets Element, Class and Grade back to *All*. Builds with fewer than 6 pieces in Fribbels are left out; use **Equip** on the hero's page for those.

![The Equip several heroes page](docs/images/several-heroes.png)

## Loading your gear

The game only sends your gear and heroes when it starts, and the Steam client has no log out. So:

- **The app listens while it's open** and reads your gear each time Epic Seven reaches the lobby. To include storage, open your storage within three minutes of reaching the lobby.
- **To load again** after farming, enhancing or selling, use **☰ Menu → Reload gear**. The app closes the game, starts it again through Steam, and you tap through the title screen.
- Equips done with this app are saved right away, without a reload.
- Every load also writes a **`gear.txt` for Fribbels** in `Documents\FribbelsOptimizerSaves`. In Fribbels: **Importer → Merge**, then pick that file.
- **☰ Menu → Load gear…** turns auto-loading off. It also lets you scan by hand like Fribbels' importer, or import a `gear.txt`.

The app reads the game's network traffic the same way Fribbels' importer does, and decodes it with **Fribbels' decoding server**. Nothing is sent to the game.

## Everything else

![The menu](docs/images/menu.png)

- **Move a build to another hero:** on a hero's page, **Move build…**. This also works for a hero Fribbels doesn't have yet. Then **☰ Menu → Export to Fribbels** writes `e7ge-export.json` (replaced on every export) next to your Fribbels saves, which Fribbels can load (**Importer → Save / Load optimizer data → Load data**). The export also carries each item's current stats from your latest gear load, so reforges and substat changes made in the game reach Fribbels too.
- **Duplicate heroes** show as *Aki #1* and *Aki #2*, and you can give each one a nickname. If the app links the wrong copy to a Fribbels build, change it in the hero's **Optimizer build** list.
- **Gear to reforge:** **☰ Menu → Gear to reforge** shows a table of every hero's level 85 gear that isn't reforged yet, for the planned builds or for what each hero wears now. Heroes come in the order of Fribbels' hero rank (change it with **Set rank** in Fribbels' Heroes tab), 15 at a time. **Hide** leaves a hero off the list, **Only +15 gear** leaves out pieces that still need enhancing (shown faded otherwise), and **Most items** sorts by how much is left. Pieces that can be reforged also get a **Reforge** tag on the hero's page, and the hero list can be sorted by rank or by gear to reforge. Reforged gear drops off the list the next time your gear loads.
- **Find it** on each slot says which stat to sort the in-game list by (**Substat 1**), and the row and column where the item will be.
- **☰ Menu → Settings:** items per row, where Fribbels is installed, how Reload gear starts the game (found in your Steam libraries by itself), which save file to read, and the game's screen size. The default 1493 × 840 window works well. Anything down to 1024 × 576 is read correctly.
- **Back and forward** with your mouse's side buttons or Alt + ← / →.

### Fribbels' auto importer and Python

Fribbels' auto importer starts plain `py`, which might start an older Python. To make it use 3.15 too, create the file `%LOCALAPPDATA%\py.ini` with:

```
[defaults]
python=3.15
```

Check it with `py --version`.

### Where your data is kept

Your gear, settings, nicknames, moved builds, icons and screenshots are all in `%LOCALAPPDATA%\E7GearEquipper`. Every equip run keeps the pictures it read in `screens\equip-…` or `screens\fleet-…` (the last 5 runs), so a problem can be looked at afterwards. If the app won't start, the reason is in `app.log` there.

## Status

Every planned feature is built:

- the viewer;
- loading gear from the game;
- moving builds and exporting them to Fribbels;
- screen reading;
- Equip (one hero);
- Equip several heroes.

**Equip** has equipped all six slots on its own, and **Equip several heroes** has searched for and equipped heroes. These parts haven't been used live yet:

- **↩ Undo**;
- **▶ Resume**;
- starting a several-heroes run from the lobby;
- the force quit in Reload gear.

Problems on your game? Use **☰ Menu → Screenshot the game** and include the run's `screens` folder.

## For developers

To run from the source code instead of the exe, you need **Python 3.15**:

```bash
py -3.15 -m pip install -e ".[dev,scanner,reader,desktop]"
py -3.15 -m pytest
```

Then start it with `run.bat` (`run.bat --browser` opens it in your browser instead of its own window; `run.bat shortcut` makes a shortcut).

**Updates:** every push to `main` that changes `src/e7ge/` and passes the tests is packed by `.github/workflows/app-update.yml` onto the GitHub release `code-latest`; the exe downloads it by itself (`src/e7ge/update.py`). When a change needs a new exe (a new package, a change to `packaging/build.py`), raise `RUNTIME` in `src/e7ge/__init__.py` and make a release: the app then waits for that release. Updates need the repository to be public, since the app downloads without signing in.

**Releases:** put the new version in `pyproject.toml` and `src/e7ge/__init__.py`, write `packaging/RELEASE_NOTES.md`, then push a tag such as `v1.0.1`, or publish a release with that tag on GitHub's Releases page. GitHub builds `E7GearEquipper.exe` (`packaging/build.py`, PyInstaller), checks that it loads every package (`E7GearEquipper.exe selftest`) and publishes the release. To build it yourself: `py -3.15 -m pip install pyinstaller` and `py -3.15 packaging/build.py`.

The app uses only Python's standard library, plus the optional packages above. The code lives in `src/e7ge/`, and `CLAUDE.md` describes how it's built. `py -3.15 -m e7ge list` prints the plan in a terminal. `py -3.15 -m e7ge input-test --live` checks that clicks land in the right place: it clicks the six slot tabs, never Change.

## License

MIT, see [LICENSE](LICENSE). This covers this app's own code only: Fribbels' icons and hero data are downloaded from his repository when the app runs and are not part of it.

## Thanks to Fribbels

This app wouldn't exist without **[Fribbels](https://github.com/fribbels)** and his [Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer).

### PS 
Also much thanks for mister Claude, without it I couldn't have done this project
