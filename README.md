# E7 Gear Equipper

Fribbels' [Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) finds the best gear for your heroes, but you still have to move every piece by hand in the game. This tool reads the optimizer's save file and shows, hero by hero:

- which item goes in each slot,
- whether the hero already wears it, another hero wears it, or it is in your inventory or storage,
- **how to find it fastest**: which stat to sort the in-game gear list by, and the row and column the item lands on.

It only reads the optimizer's save file. It does not touch the game.

The long-term goal is to equip the gear automatically in the Steam client (see [Roadmap](#roadmap)).

## Requirements

- Windows with **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/)). Nothing else to install.
- Fribbels' Epic 7 Optimizer, with gear imported through its **auto importer** (that is what gives each item its in-game ID).

## Use it

1. In the optimizer: import your gear and heroes with the auto importer, optimize, and click **Equip** on the builds you want.
   The optimizer saves this to `Documents\FribbelsOptimizerSaves\autosave.json`.
2. Double-click **`run.bat`**. Your browser opens the viewer at `http://127.0.0.1:8765/`.
   - Different save file? Use **Open save…** in the page, or run `run.bat --save "C:\path\to\export.json"`.
3. Pick a hero on the left. Each slot card shows the item and **How to find it**, e.g.
   *Open Ruele of Light → Helmet, then sort the list by Speed → row 3, column 2.*
4. Tick **Done in game** as you go. Ticks are kept in your browser.

The page picks up new optimizer saves by itself every few seconds.

### Items per row

Row and column depend on how many items fit in one row of the in-game gear list. Set **Items per row** in the top bar to match your game window (the optimizer calls this the *locator width*; default 5).

### Terminal version

```bash
python -m e7ge list --save path\to\autosave.json --width 5
```

Add `--hero Ruele` for one hero, `--all` to include finished slots. Run from the repository folder with `set PYTHONPATH=src` first, or install it with `pip install .`.

## How positions are worked out

Same method as the optimizer's own item locator (`app/js/lib/locator.js`): take every item of that slot that is not in storage, sort by one of the item's substats (highest first, newest item first on ties), and pick the substat that puts the item nearest the top.

Positions are as of your **last import**. Gear you got, sold or moved into storage since then shifts them, so re-import if a position is off.

What the statuses mean:

| Status | Meaning |
|---|---|
| Already equipped | The hero wears it in game. Nothing to do. |
| On another hero | Another hero wears it; equipping it takes it off them. |
| In inventory | Nobody wears it. |
| In storage | Move it to your inventory first, then re-import. |
| Not scanned | The item has no in-game ID (entered by hand or via screenshots). Re-import with the auto importer. |

The save file doesn't record which in-game hero is which optimizer hero. The tool works it out from the gear each hero wore at the last import, so "On another hero" names are a best guess when lots of gear has moved.

## Development

```bash
pip install -e ".[dev]"
pytest
```

- `src/e7ge/save.py`: reads the optimizer save.
- `src/e7ge/locator.py`: in-game list position (port of the optimizer's locator).
- `src/e7ge/overview.py`: per-hero, per-slot status and location.
- `src/e7ge/server.py`, `src/e7ge/web/`: local viewer (standard library only, binds to 127.0.0.1).
- `tests/sample_save.py`: builds the sample save in `tests/fixtures/`.

## Roadmap

1. ✅ Viewer: what each hero should wear and where to find it.
2. Screen reading on saved screenshots of the Steam client (1920×1080, English): recognise screens, read item stats (OpenCV + OCR). No clicking.
3. Assisted mode: highlight what to click.
4. Fully automatic equipping, with dry run, per-hero confirmation and an F12 stop key.

Automating the game breaks Epic Seven's terms of service and can get your account banned. Stages 1–3 don't click anything.
