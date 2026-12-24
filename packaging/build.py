"""Builds the release exe: dist/E7GearEquipper.exe (one file, no console window).

    py -3.15 -m pip install pyinstaller pywebview scapy numpy opencv-python-headless winrt-runtime ...
    py -3.15 packaging/build.py

The GitHub workflow .github/workflows/release.yml runs this for every tag v*.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
BUILD = ROOT / "build"
sys.path.insert(0, str(SRC))


def main() -> None:
    import PyInstaller.__main__

    import native
    from e7ge import desktop
    from e7ge.reader import REQUIREMENTS

    BUILD.mkdir(exist_ok=True)
    icon = desktop.icon_file(BUILD)
    hidden = ["e7ge.reader.equip", "webview.platforms.winforms", "webview.platforms.edgechromium",
              *REQUIREMENTS.values()]
    args = [
        str(SRC / "e7ge" / "__main__.py"),
        "--name", "E7GearEquipper",
        "--onefile", "--windowed", "--noconfirm", "--clean",
        "--icon", str(icon),
        "--paths", str(SRC),
        "--distpath", str(ROOT / "dist"), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
        "--collect-submodules", "e7ge", "--collect-data", "e7ge",
        "--add-binary", f"{native.build()}{os.pathsep}e7ge",
        "--collect-submodules", "scapy",  # scapy.all loads its layers by name
        "--collect-all", "winrt",  # the OCR bindings are separate compiled modules
        "--exclude-module", "pytest", "--exclude-module", "tkinter",
    ]
    for name in hidden:
        args += ["--hidden-import", name]
    PyInstaller.__main__.run(args)


if __name__ == "__main__":
    main()
