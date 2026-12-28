# The plan and app data

Paths are under `src/e7ge/` unless they say otherwise.

- `plan.py`: **the plan is the app's own** (Henwei 2026-12-26: "we have fully replaced fribbels features. Can we move this app to a standalone app rather than relying on fribbels"): `plan.json` in the data folder, a `Plan` (a `Save` whose heroes are in rank order, plus `links`, `mods`, `hidden`, `votes`, `last`). Nothing lies over it any more: every change is made to it.
  - **Changing it**: `with state.edit() as plan:` gives a copy, which is the plan once the block ends without an error. Each change says what it was in `plan.last` (`put`, `move`, `add`, `remove`, `rank`, `set_up`, `save_build`, `link`, …); without one nothing is written. `commit` keeps the plan from before in `plan-undo/<stamp>.json.gz` (`UNDO_STEPS`, 20); changes with the same `group` right after each other are one step. `POST /api/settings {undoPlan: true}` puts the last one back; overview `undoPlan` = what it would undo (button **↶ Undo**, top bar). Not in it: nicknames, locks, gear corrections.
  - `move(from, to)`: the target gets the build, its old gear is free, the source has nothing planned then. `put(hero, gear)` (chosen builds, Keep worn): the hero that had a piece planned loses it.
  - With a gear load only the pieces in the plan and in saved builds are in the file; the rest, and every piece's stats, come from the scan (`current_gear`).
  - `_tidy` (no undo step): modifications done in the game drop out (`valid_mods`), and the unit each hero was linked to is written down, so a second copy later doesn't undo it. One written down stays: a gear load without that unit shows a guess, but doesn't change it.
  - **From Fribbels, once**: without a `plan.json`, `first` reads his autosave (or `fribbels-save.json`, the copy older versions kept) and `carry_over` applies what older versions had in settings.json (`moves`, `createdHeroes`, `keeps`, `setups`, `builds`, `heroOrder`, `removedHeroes`, `links`, …). Those settings stay in the file, unread. Checked on 240 made-up accounts with random changes: the old and the new version showed the same plan. No save = an empty plan, looked for again each start until something is in the plan. His removed heroes go in `removed` too. A save that can't be read, or a broken `plan.json`, shows as `planError` and refuses changes. `POST /api/plan/import` (Sync tab) = his save replaces the plan, one undo step. Which copy of a duplicate hero a build belongs to is voted on his save as it was (`votes`).
  - His locks went to `locked.json` (`edits.lock`), set on the Gear tab now.
  - Gone on purpose, all in git before this: the export to Fribbels, Open Fribbels, the `gear.txt` for his importer, the save path setting. Still his: the decoding server and the hero data. Looked for something else 2026-12-26: the other tools use his server too, or one for the Chinese game; no other list found has base stats, imprints and exclusive equipment.
- `save.py`: reads a Fribbels save (`Documents/FribbelsOptimizerSaves/autosave.json`, shape `{heroes, items}`) into `Item` and `Hero` objects, keeping the original JSON in `.raw`.
  - Item fields used: `ingameId` (the game's item ID), `ingameEquippedId` (in-game unit wearing it at Fribbels' last import), `equippedById`/`equippedByName` (the hero of the plan it's planned for).
- `appdata.py`: `%LOCALAPPDATA%\E7GearEquipper\` (writes are atomic; `os.replace` is retried for 1 s and reads share the lock, because Windows refuses the replace while the file is open, seen on `scan.json`):
  - `scan.json`;
  - `plan.json`, `plan-undo/`;
  - `gear-edits.json`, `locked.json` (corrections and locks from the Gear tab);
  - `settings.json` (`nicknames`, `gameScreen`, `autoScan`, `gameExe`, `gameSteamAppId`, `chibi`, `remote`, `autoUpdate`; older versions also left the plan's changes there);
  - `screens/` (game screen captures);
  - `cache/` (herodata, icons).
