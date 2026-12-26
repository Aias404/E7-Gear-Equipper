import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

import sample_save  # noqa: E402

HERO_DATA = {
    "Ruele of Light": {"code": "c2002", "element": "light", "role": "manauser", "rarity": 5,
                       "icon": "https://raw.githubusercontent.com/fribbels/Fribbels-Epic-7-Optimizer/main/data/cachedimages/c2002_s.png"},
    "Tamarinne": {"code": "c1067", "element": "fire", "role": "manauser", "rarity": 5, "icon": None},
    "Kise": {"code": "c1047", "element": "ice", "role": "assassin", "rarity": 5, "icon": None},
    "Aki": {"code": "c1155", "element": "dark", "role": "assassin", "rarity": 5, "icon": None},
}


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    """Every test gets its own app data folder and fixed hero data (no downloads)."""
    from e7ge import gamedata
    monkeypatch.setenv("E7GE_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))  # where Fribbels' save is looked for
    from e7ge import save
    monkeypatch.setattr(save, "documents_dir", lambda: tmp_path / "home" / "Documents")
    from e7ge.scanner import auto
    monkeypatch.setattr(auto, "steam_dirs", lambda: [])  # never the real Steam
    from e7ge import screen

    def no_game(width, height):
        raise screen.ScreenError("No game in tests.")
    monkeypatch.setattr(screen, "fit_window", no_game)  # never resize the real game window
    gamedata.set_hero_data(dict(HERO_DATA))
    monkeypatch.setattr(gamedata, "artifact_data", dict)  # nothing downloaded
    yield
    gamedata._heroes = None


@pytest.fixture
def save_dict():
    return sample_save.build()


@pytest.fixture
def save_file(tmp_path, save_dict):
    p = tmp_path / "autosave.json"
    p.write_text(json.dumps(save_dict), encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def no_covered_button_wait(monkeypatch):
    """A Change button that doesn't read Change is looked at again after a pause: none in tests."""
    from e7ge.reader import equip
    monkeypatch.setattr(equip, "COVERED_WAIT", 0.0)
