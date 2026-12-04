import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

import sample_save  # noqa: E402


@pytest.fixture
def save_dict():
    return sample_save.build()


@pytest.fixture
def save_file(tmp_path, save_dict):
    p = tmp_path / "autosave.json"
    p.write_text(json.dumps(save_dict), encoding="utf-8")
    return p
