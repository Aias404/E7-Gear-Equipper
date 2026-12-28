# E7 Gear Equipper

A local tool for Epic Seven (Steam client). It keeps a gear plan (heroes, ranks, setups, builds), finds builds with its
own optimizer, and shows, per hero:
- what the hero wears now (from the app's own gear scan),
- what the plan wants it to wear,
- how to find each piece fastest in game: which stat to sort the gear list by, plus row and column.

Long-term goal: equip the gear in the game automatically. See "Roadmap" below.

## Setup

- Windows only. Epic Seven runs on the **Steam client** in English, **in a window**. The game picture size is the `gameScreen` setting (default 1493×840).
- **Python 3.15 only** (`py -3.15`; plain `py -3` may start an older Python, so always say 3.15). Newer syntax is fine; there is no need to support older versions.
- Npcap for the scanner; `scapy` with pip for Python 3.15.
- The app starts with **`E7GearEquipper.exe`** from the GitHub release (or `run.bat` from source), which opens the app window (`desktop.py`) on `http://127.0.0.1:8765/`.
- **Releases** (v1.0.0 on 2026-12-05): `.github/workflows/release.yml` on a tag `v*` or a release published on GitHub's Releases page (Claude's cloud sessions can't push tags or make releases: the user does that step; run by hand = build only) runs the tests on windows-latest with Python 3.15, builds a one-file windowed exe with PyInstaller (`packaging/build.py`: `--collect-submodules scapy`, `--collect-all winrt`, the e7ge web files, icon from `desktop.icon_file`), runs `E7GearEquipper.exe selftest` (imports every optional package and checks web/; output lands in `app.log` since the exe has no console) and publishes the release with `packaging/RELEASE_NOTES.md`. Bump `pyproject.toml` and `__init__.__version__` first. Both workflows check out the full history (`fetch-depth: 0`) and stamp the build number; the release's exe is the in-app "big update". Frozen: `desktop.launcher()` returns the exe itself. Artifacts from Actions can't be downloaded from the cloud container (blob host blocked); ask the user to test.
- **Any PC** (user 2026-12-05: "check if this would work if downloaded from a different pc"): `auto.find_in_steam` finds Epic Seven by the name in its appmanifest in every Steam library (registry SteamPath + `libraryfolders.vdf`), so Reload works before the app has seen the game run; Settings → **Epic Seven** shows how Reload starts it and takes a path (`gameExe`, `POST /api/game/path`, empty = Steam). `save.documents_dir` asks Windows for Documents (SHGetKnownFolderPath), since OneDrive often moves it; the first plan looks for Fribbels' save there.
- One Python: 3.15.
- Personal setup notes (monitors, paths, how the owner tests) live in `CLAUDE.local.md`, which is gitignored.

## Run and test

```bash
py -3.15 -m pytest            # from the repo root; tests/conftest.py puts src/ on the path
set PYTHONPATH=src && py -3.15 -m e7ge serve        # or double-click run.bat
py -3.15 -m e7ge list                               # the plan in the terminal
```

- Runtime uses the **standard library only**. Optional extras: `scapy` for the scanner; numpy, `opencv-python-headless` and the `winrt-*` packages for the reader (`reader.REQUIREMENTS`, pyproject extra `reader`). `pytest` is for development only. Tests that need numpy/OpenCV skip without them.
- Tests never touch real app data: `conftest.py` sets `E7GE_DATA_DIR` to a temp folder and replaces hero data with fixed values, so nothing is downloaded.

## Architecture (`src/e7ge/`)

Details are in `docs/architecture/`. **Before changing a part, read its file** (only that one). Put new design notes and
history there, not here: this file is loaded into every session, so keep it short.

| File | Covers |
|---|---|
| `docs/architecture/plan.md` | the plan and its changes, undo, Fribbels' save, the data folder (`plan.py`, `save.py`, `appdata.py`) |
| `docs/architecture/scanner.md` | loading gear from traffic, the Gear tab, hero data and icons (`scanner/`, `scanner/edits.py`, `gamedata.py`) |
| `docs/architecture/overview.md` | the data the UI shows, gear to reforge, where to find a piece (`overview.py`, `locator.py`) |
| `docs/architecture/optimizer.md` | search engine, Find a build, saved builds, several heroes, modifications, scores (`optimizer.py`, `gearscore.py`) |
| `docs/architecture/reader.md` | screenshots, screen reader, equipping, navigation, input (`screen.py`, `reader/`, `reader/equip.py`, `reader/navigate.py`, `inputs.py`) |
| `docs/architecture/shop.md` | reading the shop and the shop refresh (`reader/shop.py`, `reader/shoprun.py`) |
| `docs/architecture/web.md` | JSON API, web/, phone page, desktop window, game pictures (`server.py`, `web/`, `remote.py`, `desktop.py`, `pictures.py`) |
| `docs/architecture/chibi.md` | overlay and stickman/hero animations (`overlay.py`) |
| `docs/architecture/update-and-tests.md` | self-update, boot, test fixtures (`update.py`, `tests/`) |

## Decisions already made (don't reopen without the user)

- **No sending to the game, ever**, until the auto-equip stage. Network decoding goes through Fribbels' server.
  - Building our own decoder was rejected: the traffic is likely encrypted, it would mean reverse-engineering the client, and that breaks the game's terms.
  - The server is fine for personal use. Ask Fribbels before sharing the tool.
- Scanner flow: the app listens all the time and loads gear each time the game starts; **Reload** restarts the game through Steam (no other way to make the game resend everything). The manual flow (close Epic Seven → Start scan → lobby → Stop scan) is on the Sync page.
- Duplicate heroes are auto-numbered by unit ID, with optional nicknames.
- The plan is the app's own since 2026-12-26; Fribbels' save is only read to bring a plan over (`plan.py`).
- A build moved to a hero that isn't in the plan adds that hero.
- Fribbels' herodata has no plain "Moro", only "Bunny Girl Great Detective Moro".
- Automation came **per hero first** (the user opened the hero's Manage Equipment screen, the app did the six slots), then the whole account (navigating the hero list). Since 2026-12-11 one-hero **Equip** also finds the hero itself from any screen (Henwei).
- The automation is one loop: read the screen → decide the next step → act → read again. "Act" is either an instruction to the user (watch/assisted mode), a logged dry-run step, or real input. Unknown screen, a dialog, or a ✗ check means stop, never retry blindly.

## Confirmed in the Steam client

- The gear list: 5 items per row; items worn by heroes are in it; **Substat 1** sorts by that stat and hides items without it; ties are newest first. The locator's predictions matched.
- Manage Equipment is per hero (name top left). Clicking an item shows its details on the left; **Change** equips it (never press it before step 7).
- **Equip for me** works end to end (2026-12-05, Ran): all six slots equipped by the app, incl. Change and the confirm dialog ("Finished: 6 of 6"). Wheel: 2 notches per row.
- The input layer works live (2026-12-05, `input-test --live` on Sea Phantom Politis): hovering and clicking the six slot tabs landed right and switched tabs, with the game on the main monitor of a two-monitor setup.

## Not yet confirmed on real data

- That Fribbels' decoder returns both copies of a duplicate hero. Raw unit fields `id`, `name`, `g` (stars) and `z` (awaken) are read as in Fribbels' code.

## Roadmap

1. ✅ Viewer: plan per hero and where to find each piece.
2. ✅ Own scanner, icons, filters/sorting, duplicate heroes, nicknames.
3. ✅ Move builds (the export to Fribbels was dropped 2026-12-26).
4. ✅ One menu (tabs since 2026-12-24), settings page, move page with hero creation, back/forward.
5. ✅ Screen reading of the Steam client (English): Save a screenshot, Read screen once, the Change confirm dialog (`reader/`). Used live by every Equip for me run.
6. ✅ Watch mode (`reader/watch.py`): re-reads every 0.2 s and updates the instructions as the user scrolls and clicks; equips seen in the game are saved in the scan.
7. ✅ Automatic equipping with `SendInput`, F12 / mouse-move stops, re-reading after every step: **Equip for me** (6/6 on Ran, 2026-12-05) and **Equip several heroes** (`reader/navigate.py`; Aki → Straze live, 2026-12-05). Pressing Change by the app: allowed by the user 2026-12-05.
   - Not yet tried live: **↩ Undo equip**, **▶ Resume**, starting a several-heroes run from the lobby, the force quit in Reload gear, storage via the late decode.
   - This breaks Epic Seven's terms and can get the account banned. The user knows this.

All roadmap steps are done (user, 2026-12-05). README is kept short for humans; details live here. Screenshots in `docs/images/` are taken with sample data and with Fribbels' icons blocked (his assets stay out of the repo). The README's stickman GIFs (`equip-animated.gif`, `stickman-moves.gif`; Henwei asked 2026-12-11 "to show off the app") are made by `tools/chibi/readme_gifs.py` with the built-in stickman on a drawn sketch of Manage Equipment: never a game capture or a hero pack (Peira is fan art, kept off the public repo).

## Conventions

- Keep the README up to date with user-facing changes. Write it in plain English, for a non-developer.
- Commit to `main` and push after each finished feature, with tests passing.
- After each change, check the page in a browser.

## Agent skills

For [Matt Pocock's engineering skills](https://github.com/mattpocock/skills) (`/triage`, `/to-spec`, `/to-tickets`, ...).

### Issue tracker

GitHub issues of this repo, which are public. See `docs/agents/issue-tracker.md`.

### Triage labels

The skills' five default labels. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root, made when first needed. See `docs/agents/domain.md`.
