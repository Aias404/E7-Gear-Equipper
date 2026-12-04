# E7 Gear Equipper

A local tool for Epic Seven (Steam client). It reads gear plans from Fribbels' Epic 7 Optimizer
(https://github.com/fribbels/Fribbels-Epic-7-Optimizer) and shows, per hero:
- what the hero wears now (from the app's own gear scan),
- what the optimizer wants it to wear,
- how to find each piece fastest in game: which stat to sort the gear list by, plus row and column.

Long-term goal: equip the gear in the game automatically. See "Roadmap" below.

## User and setup

- Windows PC. The repo lives at `C:\Users\<user>\Documents\Programming\E7-Gear-Equipper`.
- Epic Seven runs on the **Steam client** in English, **in a window**: the game picture is 1493×840 on a 2560×1440 main monitor (a 1920×1080 second monitor sits to its left). The size is the `gameScreen` setting, so it can change later.
- **Python 3.15 only** (`py -3.15`; plain `py -3` still starts an old 3.9, so always say 3.15). Newer syntax is fine; there is no need to support older versions.
  - Packages installed from inside the Claude app land in its private AppData copy, which `run.bat` doesn't see. Ask the user to run `py -3.15 -m pip install …` themselves.
- Fribbels' optimizer is installed in its default folder, `C:\Program Files\FribbelsE7Optimizer\FribbelsE7Optimizer.exe`.
- Fribbels' auto importer works with the user's Steam client, so Npcap is installed. `scapy` is installed with pip for Python 3.15.
- The user starts the app with `run.bat`, which serves `http://127.0.0.1:8765/`.
- The user tests on the real game and reports problems. Ask design questions before big features; the user likes being asked.

## Run and test

```bash
py -3.15 -m pytest            # from the repo root; tests/conftest.py puts src/ on the path
set PYTHONPATH=src && py -3.15 -m e7ge serve        # or double-click run.bat
py -3.15 -m e7ge list --save path\to\autosave.json  # terminal version
```

- Runtime uses the **standard library only**. Optional extras: `scapy` for the scanner; numpy, `opencv-python-headless` and the `winrt-*` packages for the reader (`reader.REQUIREMENTS`, pyproject extra `reader`). `pytest` is for development only. Tests that need numpy/OpenCV skip without them.
- Tests never touch real app data: `conftest.py` sets `E7GE_DATA_DIR` to a temp folder and replaces hero data with fixed values, so nothing is downloaded.

## Architecture (`src/e7ge/`)

- `save.py`: reads a Fribbels save (`Documents/FribbelsOptimizerSaves/autosave.json`, shape `{heroes, items}`) into `Item` and `Hero` objects, keeping the original JSON in `.raw`.
  - Item fields used: `ingameId` (the game's item ID), `ingameEquippedId` (in-game unit wearing it at Fribbels' last import), `equippedById`/`equippedByName` (the optimizer hero it's planned for).
- `scanner/`:
  - `capture.py`: scapy sniffing of TCP ports 5222/3333, like Fribbels' `data/py/scanner.py`. Errors in scapy's sniffing thread are surfaced through `error()`.
  - `decode.py`: `FribbelsDecoder` POSTs the hex payloads to Fribbels' decoding server (the same endpoint as his `app/js/lib/scanner.js`). Any decoder only needs a `decode(list) -> dict` method.
  - `convert.py`: port of Fribbels' raw-to-item conversion. **Every hero is kept by in-game unit ID**, so duplicate heroes survive; Fribbels merges heroes by name.
  - `__init__.py`: `ScanSession` (start → stop → decode in a thread) and `import_fribbels_export` for a Fribbels `gear.txt`.
- `overview.py`: `build_overview(save, scan, settings)` builds the data the UI shows.
  - Heroes come from the scan when there is one, otherwise from the save.
  - Scanned units are linked to optimizer heroes: a manual link wins, then the only unit with that name, then a vote over the optimizer's own import data (`_greedy_match`).
  - Duplicates are numbered "Aki #1/#2" by unit ID; nicknames replace the name.
  - Each slot gets a status (equipped / on_other_hero / in_inventory / in_storage / missing / not_scanned / empty), a location, and what the hero wears now.
- `locator.py`: port of Fribbels' `app/js/lib/locator.js`. Within a slot, excluding storage, sort by each of the item's substats (highest first, ties → newest ingameId first) and take the best index. Row/column = index ÷ items per row (default 5).
- `moves.py`: moving a build from one optimizer hero to another, and heroes created in this app.
  - A move stores the exact item IDs it moves and the items it pushes off the target. It is applied on top of the save everywhere.
  - `export_fribbels_save` writes a Fribbels-loadable save (Importer → Save / Load optimizer data → Load data).
  - Moves and created heroes drop out by themselves once Fribbels' autosave contains them (`valid_moves`, `valid_created`). They are never applied twice.
  - Fribbels only needs `{id, name, rarity, attribute, role, stars, equipment, builds}` for a new hero. The name must be in Fribbels' herodata.
- `gamedata.py`: hero data (element, class, rarity, portrait) and icons (sets, gear, element, class), downloaded on demand from Fribbels' GitHub repo and cached.
  - Fribbels' repo has **no license**, so never copy his assets into this repo.
  - Icon URLs are built only from an allow-list.
- `screen.py`: screenshots of the game window (roadmap step 5), Windows only, through ctypes.
  - Finds the window titled "Epic Seven" and takes its client area with `PrintWindow`, which works when the window is covered. It falls back to copying the screen and refuses a black picture. It never sends input.
  - Writes PNGs with zlib (no Pillow) to `screens/` in the data folder; `/screens/<name>.png` serves them.
  - `gameScreen` setting `{width, height}`, default 1493×840. A capture reports whether the game's size matches it.
- `reader/`: reads the Manage Equipment screen from a capture (only reads, never clicks). `POST /api/reader/gear-list {heroKey}` → hero page **Check in game → Read gear list**.
  - OCR choice (tested on real captures, no Python downgrade needed): Windows' built-in OCR (`ocr.py`, via winrt) for labels, names and layout; RapidOCR's PP-OCRv6 small recognition model run by OpenCV DNN (`rec.py`) for the small numbers, because Windows' OCR misreads values with % signs. onnxruntime has no 3.15 build; OpenCV runs the ONNX file itself. The model is downloaded once to `cache/models/` and checked by SHA-256.
  - OpenCV's DNN crashes the process (exit 127, no traceback) when an input is wider than an earlier one, so `rec.read_line` always feeds a fixed 48×320 input, zero-padded.
  - `gearlist.py`: positions measured at 1493×840 and scaled by width. Reads title, hero name, open tab, whether Substat 1 is "All", each grid square (rank colour, portrait = worn, set glyph matched against Fribbels' set icons, main value) and the selected item's details panel.
  - `match.py`: tries every sort (each substat up/down, plus newest first) at every scroll position against the squares, so the sort is worked out, not assumed. `place` finds the planned item on screen or the rows to scroll; `compare_details` checks the selected item stat by stat (this is what makes sure the right item is chosen; the scan's position can be off); `identify` finds which scanned item is selected.
  - `assist.py`: the plain-English messages, a marked copy of the capture (`screens/read-*.png`, last 10 kept), a warning when the game shows another hero, and below 1152 px wide (shrunk captures read right down to 1024×576; the details panel fails at 960×540).
- `fribbels.py`: finds and launches `FribbelsE7Optimizer.exe`. The path is saved as `fribbelsExe` in settings.
- `appdata.py`: `%LOCALAPPDATA%\E7GearEquipper\`:
  - `scan.json`;
  - `settings.json` (`nicknames`, `links`, `moves`, `createdHeroes`, `fribbelsExe`, `gameScreen`);
  - `screens/` (game screen captures);
  - `cache/` (herodata, icons).
- `server.py`: stdlib `ThreadingHTTPServer` on 127.0.0.1. It serves `web/` and a JSON API under `/api/...` and `/icons/<kind>/<key>.png`. POSTs with a foreign `Origin` are refused.
- `web/`: one-page app in plain JS, with no build step.
  - Hash routes: `#/hero/<key>`, `#/move/<key>`, `#/settings`, so browser and mouse back/forward work.
  - One **☰ Menu** holds: scan, capture game screen, export, open Fribbels, open save, reload, settings.
  - Hero list: search, element/class filters, and sorting; the sorted stat is shown in each row.
  - Gear is laid out like the game: 2 columns × 3 rows, with Weapon/Helmet/Armor on the left and Necklace/Ring/Boots on the right.
  - Rank colours: Epic red, Heroic purple, lower ranks blue.
  - "Done in game" ticks are kept in localStorage.
- `tests/`: `sample_save.py` (optimizer save) and `sample_scan.py` (decoder responses) build the fixtures.

## Decisions already made (don't reopen without the user)

- **No sending to the game, ever**, until the auto-equip stage. Network decoding goes through Fribbels' server.
  - Building our own decoder was rejected: the traffic is likely encrypted, it would mean reverse-engineering the client, and that breaks the game's terms.
  - The server is fine for personal use. Ask Fribbels before sharing the tool.
- Scanner flow, the same as Fribbels: close Epic Seven → Start scan → open the game and load into the lobby (open storage for storage items) → Stop scan.
- Duplicate heroes are auto-numbered by unit ID, with optional nicknames.
- A build moved to a hero Fribbels doesn't have creates that hero. The export adds it to Fribbels.
- Fribbels' herodata has no plain "Moro", only "Bunny Girl Great Detective Moro".

## Confirmed in the Steam client

- The gear list: 5 items per row; items worn by heroes are in it; **Substat 1** sorts by that stat and hides items without it; ties are newest first. The locator's predictions matched.
- Manage Equipment is per hero (name top left). Clicking an item shows its details on the left; **Change** equips it (never press it before step 7).

## Not yet confirmed on real data

- That Fribbels' decoder returns both copies of a duplicate hero. Raw unit fields `id`, `name`, `g` (stars) and `z` (awaken) are read as in Fribbels' code.
- Loading an export that contains a created hero into the real Fribbels.

## Roadmap

1. ✅ Viewer: plan per hero and where to find each piece.
2. ✅ Own scanner, icons, filters/sorting, duplicate heroes, nicknames.
3. ✅ Move builds, export to Fribbels, open Fribbels.
4. ✅ One menu, settings page, move page with hero creation, back/forward.
5. Screen reading of the Steam client (English): recognise screens and read item stats. No clicking.
   - Done: **Capture game screen**; **Read gear list** (`reader/`).
   - Claude can look at the game itself with the computer-use tools (access name `epicseven_steam.exe`). Never use `open_application` on the game: it starts a second copy. Restore a minimised window with Win32 `ShowWindow`.
6. Assisted mode: show on screen what to click.
7. Fully automatic equipping with `pydirectinput`/`SendInput`, a dry run, per-hero confirmation, an F12 stop key, and re-reading the screen after every step.
   - This breaks Epic Seven's terms and can get the account banned. The user knows this.
   - Everything before this step only reads.

## Conventions

- Keep the README up to date with user-facing changes. Write it in plain English, for a non-developer.
- Commit to `main` and push after each finished feature, with tests passing.
- After each change, check the page in a browser.
