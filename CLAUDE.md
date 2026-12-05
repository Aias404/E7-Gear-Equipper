# E7 Gear Equipper

A local tool for Epic Seven (Steam client). It reads gear plans from Fribbels' Epic 7 Optimizer
(https://github.com/fribbels/Fribbels-Epic-7-Optimizer) and shows, per hero:
- what the hero wears now (from the app's own gear scan),
- what the optimizer wants it to wear,
- how to find each piece fastest in game: which stat to sort the gear list by, plus row and column.

Long-term goal: equip the gear in the game automatically. See "Roadmap" below.

## User and setup

- Windows PC. The repo lives at `C:\Users\<user>\Documents\Programming\E7-Gear-Equipper`.
- Epic Seven runs on the **Steam client** in English, **in a window**: the game picture is 1493×840. The size is the `gameScreen` setting, so it can change later.
- **Python 3.15 only** (`py -3.15`; plain `py -3` still starts an old 3.9, so always say 3.15). Newer syntax is fine; there is no need to support older versions.
  - Packages installed from inside the Claude app land in its private AppData copy, which `run.bat` doesn't see. Ask the user to run `py -3.15 -m pip install …` themselves.
- Fribbels' optimizer is installed in its default folder, `C:\Program Files\FribbelsE7Optimizer\FribbelsE7Optimizer.exe`.
- Fribbels' auto importer works with the user's Steam client, so Npcap is installed. `scapy` is installed with pip for Python 3.15.
- The user starts the app with `run.bat` (or the shortcut), which opens the app window (`desktop.py`) on `http://127.0.0.1:8765/`.
- One Python: 3.15. Fribbels' auto importer runs plain `py` (its `scanner.js`), which used to pick 3.9; README "One Python" makes 3.15 the default.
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
  - `__init__.py`: `ScanSession` (start → stop → decode in a thread) and `import_fribbels_export` for a Fribbels `gear.txt`. Every saved scan (and every `record_equip`) also writes a Fribbels importer **`gear.txt`** (`fribbels_gear`: items as they are, heroes `{id, name, stars, awaken}`, which is all his `MergeHero` reads) into `Documents/FribbelsOptimizerSaves/`, only if that folder exists; path in `scan["gearTxt"]`. Not written for a scan imported from a gear.txt. Asked by the user 2026-12-05.
  - `auto.py`: `AutoScanner`, loading gear **without pressing Scan** (the user chose "both" on 2026-12-05). The Steam client has **no log out / return to title** (Esc closes the game, user 2026-12-05), and the game only sends all gear and heroes at login. So: capture runs all the time the app is open (`cli serve` starts it; setting `autoScan`, default on); the capture is replaced whenever the game closes, so it holds the traffic since the game started. With the game open, it decodes once the traffic has been quiet `QUIET` (20 s); no gear yet (title screen) → waits for more traffic; once loaded, one more decode `LATE_DECODE_AFTER` (180 s) if traffic came in (storage). ≤ `MAX_DECODES` (4) requests to Fribbels' server per game start. Game already open when the app started → `missed`. **Reload** (`reload()`): force quit first (`GameProcess.kill()`, TerminateProcess, the user asked 2026-12-05), else `GameProcess.close()` (WM_CLOSE to the window) and confirm its question, wait, then `start_game`: `steam://rungameid/<id>` with the ID read from the library's `appmanifest_*.acf` (`steam_app_id`, from the exe path), else the exe. `screen.GameProcess`: the "Epic Seven" window whose exe name contains "epicseven"; its exe is kept as `gameExe` in settings. API: `GET /api/auto/status`, `POST /api/auto/enable {on}`, `POST /api/auto/reload`; `overview.autoScan`. WM_CLOSE makes the game ask "Are you sure you want to quit the game?" (seen 2026-12-05: brown Cancel, dark blue Confirm, the Change dialog's button boxes 80 px higher, `gearlist.QUIT_*`, `read_quit_dialog`); `confirm_quit` brings the game to the front and clicks Confirm with `Input`. Worked live 2026-12-05: Reload restarted the game through Steam and the auto-load read 3027 items and 379 heroes and wrote gear.txt. The app's Confirm click worked (user). Not yet confirmed: force quit, storage via the late decode.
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
  - Also read: the Substat 1 list when open (`read_sort_popup`: 12 options in a fixed 2×6 layout, `sort_option_box` gives each one's place; the picked one is white and its ▲▼ toggle's white circle shows the direction), a dialog on top (`is_covered`: the usually white spots in `BRIGHT_SPOTS` (title, hero name, Enhance button) are dimmed; no real dialog captured yet), and with no item selected the hero's six squares (rank and set) and stats column (`read_hero_panel`, values with `rec`).
  - The Change button is grey while no item is selected (green when one is): `change_enabled`. Hit set icons on the hero's smaller squares are usually not recognised (None, never a wrong set).
  - The confirm dialog after **Change** (captured 2026-12-05 on Politis, Saria and Young Senya; items worn by another hero and unworn): title "Change", "Equipment will change as follows:", CP before > after, brown Cancel and green Change buttons. `read_change_dialog` finds it by the two buttons' colours (`DIALOG_CHANGE`/`DIALOG_CANCEL`) and reads the CP with `rec`; `GearListScreen.dialog`. Confirming sends the game back to the **Weapon tab with nothing selected**, so the details panel never shows the new wearer: `assist.ChangeTracker` sees planned item selected → dialog → nothing selected + the hero's square for that slot fits the planned rank/set, and is used by watch mode and the equip loop (`next_step` returns a `confirm` step for the dialog; `Equipper` turns the slot into `next_slot` with `equipped_now`). The same dialog comes up for an item nobody wears (seen on Young Senya).
  - Details panel: the rank and slot can be on one line ("Epic Armor"); `parse_details` accepts both. A modified substat has a ⟳ icon after its label, read as a stray letter or two (`_stat_label` drops it).
  - Final check: hero stats in game vs the optimizer's `stats` for the build (`compare_stats`). On Aki every stat matched except Attack (5930 in game, 5727 in Fribbels), so differences are notes, not stops.
  - `assist.py`: the plain-English messages, a marked copy of the capture (`screens/read-*.png`, last 10 kept), a warning when the game shows another hero, and below 1152 px wide (shrunk captures read right down to 1024×576; the details panel fails at 960×540). `HeroContext` holds one hero's plan and the scan for explaining any reading; `confirmed_equip` spots the planned item shown worn by this hero (not when the previous wearer has the same name: duplicates can't be told apart by name).
  - `watch.py`: watch mode, a read every 0.2 s (`POST /api/watch/start|stop`, `GET /api/watch/status`, `GET /api/watch/frame.jpg`; the page polls every 200 ms). A full read takes ~0.35 s, so `LiveReader` does the quick parts each tick (~0.1 s) and reads the slow ones (numbers under the squares, the left panel) only once their region is still on two ticks, then reuses them until the region changes (shrunk grey signatures). A tick whose whole picture didn't change does nothing. Stops after 15 s without a poll, or on an unexpected error.
  - Equips seen while watching are written into `scan.json` with `scanner.record_equip` (the item's `ingameEquippedId`; the unit's old item of that slot goes back to the inventory).
  - `record.py`: while watching, `Recorder` keeps the last 3 s of full frames and saves them plus the next 2 s as PNGs when a fact changes (covered, title, Change green/grey, selected item, worn by, the hero's squares, an equip recorded), into `screens/watch-<time>/` with `log.jsonl` (one line per read, incl. `gearlist.bright_levels` for tuning `is_covered`). Last 5 sessions kept, ≤400 frames each; PNGs written on a background thread. Built for the supervised Change test (roadmap step 5).
- `reader/equip.py`: equipping one hero (roadmap step 7). `next_step(reading, HeroContext, slot)` is pure and returns one `Step` (click / scroll / change / wait / next_slot / stop) with capture-pixel coordinates; `Equipper` runs read → decide → act → read in a thread, slot by slot. Modes: `guide` (never clicks, waits until the user did the step) and `live` (clicks through `e7ge.inputs.Input`, built in its own thread; Stopped from F12 / mouse move ends the run). Live mode reads the Change button's label first (`read_button_label`, `CHANGE_LABEL` box is a GUESS): "Unequip"/"Remove" = the hero already wears it (slot done, recorded), anything but "Change" = stop. The game ignores Change on an item the hero already wears (no dialog, still selected; user, 2026-12-05), so a second Change asked for right after the app pressed it = slot done, recorded. Then it presses Change and the dialog's Change itself (`allow_change=True`, the user asked for it on 2026-12-05; `False` hands both clicks to the user, the mouse via `Input.hand_over()`). After a Change (by app or user) the slot is done once nothing is selected (Cancel keeps the item selected), even if the dialog was never read (it can come and go between two reads). **The hero's square is not a check** (the user 2026-12-05: many items look alike; the item's stats checked before Change are what count; Elvira's Heroic helmet read as no rank and stopped a good equip). The hero squares' rank samples the bottom-left corner twice (`_rank` weights); it's still used for telling twins apart. First live run (Ran, 2026-12-05): Substat 1 → Speed, 7 scrolls (learned 2 wheel notches per row), clicked the right weapon, waited for Change. Repeated clicks (3) or scrolls (40) stop the run. A tab that can't be read (`_active_tab` None) is a `wait`, never a tab click (a tab click resets the list's sort). Every reading is saved as `screens/equip-<time>/frame-NNN.png` + `log.jsonl` (step and a summary of the reading; ≤400 per run, last 5 runs). Wheel notches per row are learned from the first scrolls. GUESS constants: `CLOSE_POPUP_AT` (empty spot to close the Substat 1 list), `DOWN_ARROW_DX` (the ▼ half of the toggle), `NOTCHES_PER_ROW`. Undo: the first run of a hero keeps `worn_now` (by the scan) in `undo.json` (data folder); `POST /api/equip/start {undo: true}` runs live with `restore_context` (that gear as the plan, locator sort per item) and forgets it once every slot that had an item is done; `overview.undoHeroes`, button **↩ Undo equip**. Details panel: the main stat's icon can read as "O" (or "V") and the value can come on the same OCR line (Ran's necklace, 2026-12-05). API: `POST /api/equip/start {heroKey, mode, undo}`, `/api/equip/stop`, `GET /api/equip/status`, `/api/equip/frame.jpg`. Hero page buttons **Guide me** and **Equip for me**.
- `reader/navigate.py`: several heroes in one run (roadmap step 7, "the whole account"). The way (the user + captures, 2026-12-05): Manage Equipment "<" (`BACK_AT`) → hero screen; its left icon column picks the page (`lit_page`: the lit icon is bright blue; gearing page = 2nd icon); hero list on the right (`CARDS`, names read with Windows OCR), **Search** button above it (`SEARCH_AT`; reads **Cancel**, white, while the list is filtered); Search opens a box (white field `INPUT`, green Search `GO`, ✖ `CLEAR_AT`; empty = "Select to enter"); the search matches parts of names ("Ran" also gives Taranor Guard), the game then shows the first card found; **Manage Equipment** at `MANAGE_AT`. `read_nav` → `NavScreen` (gear_list / hero / unknown); `nav_step(shown, Goal)` is pure (back → Search/Cancel → type → Search → card → gearing page → Manage Equipment → `arrived`); `name_is` matches names word by word (stray icon letters before, a cut-off last word on cards). Duplicates: on arrival, `which_twin` compares the six squares (`read_hero_panel`) to each same-name unit's gear in the scan, goes back for the next card if it's the other one, remembers which card was which (`Fleet._picks`). `Fleet` runs the queue in a thread with one `Input`: per hero `_go` then an `Equipper` (live) built by the server (`_equip_parts`: undo snapshot, record_equip), `run()` in the same thread; `stoppedBy` in the Equipper's status (user/game/check/error) decides: user/game stop the run, otherwise the hero is "failed" and the run goes on (3 in a row stop it). An unknown screen for ~5 s (`UNKNOWN_LOOKS`; screens mix for a moment during a transition, seen live) raises `Lost` and stops the run. First live run (2026-12-05): Aki → Search → typed "Straze" → card → Manage Equipment → equipped, all as planned. Second run: long names are cut on the cards ("Dragon King") or unreadable, so after a search the title (the game shows the first card found) is enough for a hero without duplicates (`Goal.twins == 1`); in a list filtered by the whole name a card that starts the name counts (`name_starts`). Duplicates always click a card. A filter (element/class) left on hides heroes from the search: the filter icon left of "Level" turns white (`FILTER_ICON`) and the list reads "There are no Heroes to display." (`no_heroes`); then the app opens the filter window (`FILTER_AT`, the "Level" button; captured 2026-12-05), clicks "All" for Element/Class/Grade where another choice is lit (`read_filter_window`, `FILTER_ALL`; the user: those three do it). The window dims everything behind it, the lit page icon too, so it is recognised by OCR of its "Element" heading (`FILTER_LABEL`) when no page icon is lit, and closes it by clicking `FILTER_AT` again (it lies outside the window; the user 2026-12-05: Level opens it, any click outside closes it). After one pass a white icon is ignored for the rest of the run (`Goal.filters_ok`). the user: set the filters to "All". The hero's small set badges read Torrent as Speed on Straze, which stopped a correct ring equip (✗ after Change, nothing recorded): `read_hero_panel` now needs `HERO_SET_MIN` (0.5) for a set, so those squares go by rank (and twins mostly by rank). Frames: `screens/fleet-<time>/nav-NNN.png` + `log.jsonl`, each hero's equip frames in `hero-NN/`. API: `POST /api/fleet/start {heroKeys}` (None = `heroes_to_change`), `/api/fleet/stop`, `GET /api/fleet/status`, `/api/fleet/frame.jpg`; `overview.toChange`. Page `#/several` (menu **Equip several heroes…**, unticked heroes kept in localStorage `fleetOff`). Confirmed by the user (2026-12-05): the field must be clicked before typing (the `type` step clicks it first), and **Cancel** fully clears the search text. From the lobby (the user 2026-12-05: the lobby looks different each time, so only the menu button top right counts): `menu_icon` tells the four blue squares ("menu" → `lobby`) from the blue ✖ of the open menu ("close"; `menu` only if OCR finds "Hero" in `MENU_GRID`, else unknown) by the shape of the blue pixels; `nav_step` clicks `MENU_AT`, then the Hero icon (`hero_at`, `MENU_ICON_ABOVE` over its label). A lobby left alone hides its buttons: a run whose first `WAKE_AFTER` (3) looks are unknown taps `WAKE_AT` (middle) once; never after a known screen (a daily reset later isn't tapped). Measured on two user screenshots, not yet tried live. GUESS: `CARDS_SCROLL_AT` (wheel on the hero list), that a card click selects that hero. Not yet tried in the game.
- `inputs.py`: the input layer for step 7. `Input(backend=None, dry_run=True)` used as a context manager: `click`, `move`, `scroll(x, y, notches)` (positive = list down, one 120 wheel notch at a time), `drag`, `key` (only esc/enter), `wait` (checks every 10 ms), `check()`, and `log` (one dict per step).
  - Positions are game-picture pixels (client area = capture size), turned into screen pixels with ClientToScreen at each call; absolute SendInput over the virtual desktop (second monitor on the left gives negative x), then SetCursorPos if rounding missed.
  - `check()` also works before `begin()` (to wait for the game to come to the front); actions need `begin()`.
  - `hand_over()`: the user's turn (the equip loop calls it before the user presses Change): no mouse-moved / not-in-front stops until the next `begin()`; F12 still stops in `check()`. The loop takes the mouse back (1.5 s hands-off, `begin()`, wait for the game in front) only right before its next own click.
  - Stops (`Stopped(reason)`, latched until `begin()`): F12 (`stop_key`), cursor more than 4 px from where the layer left it (`mouse_moved`, live only), game not in front (`not_in_front`, live only; never brings it forward), window gone. A watcher thread polls F12 and the mouse every 15 ms. The mouse button is always released, even when stopped mid-click or mid-drag. Outside the game picture → `InputError`.
  - `type_text(name)`: types a hero name into the search box with KEYEVENTF_UNICODE (only `[A-Za-z0-9 .,'&()-]`, ≤40 chars; F12 checked between characters). Keys allowed: esc, enter, backspace. Not yet tried in the game.
  - `FakeBackend` for tests. `run_test` / `py -3.15 -m e7ge input-test [--live] [--no-clicks]`: hover the six slot tabs and Change, then click the six tabs (never Change).
- `desktop.py`: the app as a Windows desktop window (pywebview → Edge WebView2; `serve` uses it when pywebview is installed, `--browser` for the old way). Window title "E7 Gear Equipper"; a second start brings it forward (port taken). `RunGuard` polls `run_status` (equip or fleet running) every 0.1 s: while a run goes (one hero or several) it disables the app window (`EnableWindow`), puts it right below the game, brings the game to the front, shows `web/overlay.html` as a topmost click-through, never-activated strip under the game window (`strip_place`), and stops the run on F12 (guide mode too). `e7ge shortcut` makes desktop/Start menu shortcuts to `pythonw -m e7ge` with a generated icon; pythonw output goes to `app.log`. localStorage lives in `<data>/webview`.
- `fribbels.py`: finds and launches `FribbelsE7Optimizer.exe`. The path is saved as `fribbelsExe` in settings.
- `appdata.py`: `%LOCALAPPDATA%\E7GearEquipper\` (writes are atomic; `os.replace` is retried for 1 s and reads share the lock, because Windows refuses the replace while the file is open, seen on `scan.json`):
  - `scan.json`;
  - `settings.json` (`nicknames`, `links`, `moves`, `createdHeroes`, `fribbelsExe`, `gameScreen`, `autoScan`, `gameExe`, `gameSteamAppId`);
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
- Scanner flow: the app listens all the time and loads gear each time the game starts; **Reload** restarts the game through Steam (no other way to make the game resend everything). The manual flow (close Epic Seven → Start scan → lobby → Stop scan) is still in the Load gear dialog.
- Duplicate heroes are auto-numbered by unit ID, with optional nicknames.
- A build moved to a hero Fribbels doesn't have creates that hero. The export adds it to Fribbels.
- Fribbels' herodata has no plain "Moro", only "Bunny Girl Great Detective Moro".
- Automation comes **per hero first**: the user opens the hero's Manage Equipment screen, the app does the six slots. The whole account in one run (navigating the hero list) comes later.
- The automation is one loop: read the screen → decide the next step → act → read again. "Act" is either an instruction to the user (watch/assisted mode), a logged dry-run step, or real input. Unknown screen, a dialog, or a ✗ check means stop, never retry blindly.

## Confirmed in the Steam client

- The gear list: 5 items per row; items worn by heroes are in it; **Substat 1** sorts by that stat and hides items without it; ties are newest first. The locator's predictions matched.
- Manage Equipment is per hero (name top left). Clicking an item shows its details on the left; **Change** equips it (never press it before step 7).
- **Equip for me** works end to end (2026-12-05, Ran): all six slots equipped by the app, incl. Change and the confirm dialog ("Finished: 6 of 6"). Wheel: 2 notches per row.
- The input layer works live (2026-12-05, `input-test --live` on Sea Phantom Politis): hovering and clicking the six slot tabs landed right and switched tabs, with the game on the main monitor.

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
   - Done: the confirm dialog after **Change** (see `read_change_dialog`). Still to do: a live end-to-end test of Read gear list on a hero with gear to equip.
6. ✅ Watch mode (`reader/watch.py`): re-reads every 0.2 s (the user asked for this; scrolling is fast) and updates the instructions as the user scrolls and clicks; equips seen in the game are saved in the scan, so the slot shows as equipped. Checked live with a scroll. Not yet seen live: an actual equip being recorded (needs the user to press Change).
7. Automatic equipping, **per hero first**, with `SendInput`, a dry run, per-hero confirmation, an F12 stop key, stop when the user moves the mouse, and re-reading the screen after every step. Per slot: tab → Substat 1 → scroll with feedback (re-read, refit the row) → click item → ✓ details check → Change → dialog → check the hero's square and finally the stats. Pressing **Change** by the app: allowed by the user 2026-12-05; first full run on Ran succeeded the same day. Not yet tried live: **↩ Undo equip**.
   - Several heroes in one run: built (`reader/navigate.py`, page **Equip several heroes**), not yet tried live.
   - This breaks Epic Seven's terms and can get the account banned. The user knows this.
   - Everything before this step only reads.

## Conventions

- Keep the README up to date with user-facing changes. Write it in plain English, for a non-developer.
- Commit to `main` and push after each finished feature, with tests passing.
- After each change, check the page in a browser.
