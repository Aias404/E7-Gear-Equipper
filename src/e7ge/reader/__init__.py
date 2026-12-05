"""Reading the game's screens from captures (roadmap step 5). It only looks; it never clicks.

Optional, like the scanner: it needs numpy, OpenCV and Windows' own text recognition
(through the winrt packages). Everything else in the app works without them.

- `ocr.py`: Windows' built-in OCR (labels, names, layout).
- `rec.py`: RapidOCR's recognition model run by OpenCV (the small numbers).
- `gearlist.py`: reads a capture of the Manage Equipment screen: hero, tab, grid squares, the
  selected item's details.
- `match.py`: matches what was read to the scan and the plan (pure Python, no image libraries).
- `assist.py`: puts it together for one planned item, with plain-English messages.
- `equip.py`: equips one hero, step by step; `navigate.py`: goes from hero to hero for several.
"""

from __future__ import annotations

import importlib.util

# pip names, and the module each one provides
REQUIREMENTS = {
    "numpy": "numpy",
    "opencv-python-headless": "cv2",
    "winrt-runtime": "winrt",
    "winrt-Windows.Media.Ocr": "winrt.windows.media.ocr",
    "winrt-Windows.Graphics.Imaging": "winrt.windows.graphics.imaging",
    "winrt-Windows.Storage.Streams": "winrt.windows.storage.streams",
    "winrt-Windows.Globalization": "winrt.windows.globalization",
    "winrt-Windows.Foundation": "winrt.windows.foundation",
    "winrt-Windows.Foundation.Collections": "winrt.windows.foundation.collections",
}


class ReaderUnavailable(RuntimeError):
    """A package the reader needs isn't installed; the message says how to install it."""


def missing() -> list:
    out = []
    for pip_name, module in REQUIREMENTS.items():
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            out.append(pip_name)
    return out


def install_command() -> str:
    return "py -3.15 -m pip install " + " ".join(REQUIREMENTS)


def require() -> None:
    gone = missing()
    if gone:
        raise ReaderUnavailable("Reading the game screen needs a few extra packages (" + ", ".join(gone)
                                + "). Install them in PowerShell with: " + install_command())
