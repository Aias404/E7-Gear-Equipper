"""Compiles src/e7ge/optimizer.c, the optimizer's inner loop, next to its source:

    python packaging/native.py

Needs gcc or clang (GitHub's Windows machines have both). The app also works without it, slower. Plain x86-64
code, so that it runs on every PC; AVX2 was hardly faster.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def build(out: Path | None = None) -> Path:
    from e7ge.optimizer import NATIVE

    out = out or NATIVE
    compiler = shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        raise SystemExit("No gcc or clang found.")
    static = ["-static"] if sys.platform == "win32" else ["-fPIC"]  # no DLL of the compiler needed on the user's PC
    subprocess.run([compiler, "-O3", "-fno-trapping-math", "-shared", *static, "-o", str(out),
                    str(ROOT / "src" / "e7ge" / "optimizer.c")], check=True)
    return out


if __name__ == "__main__":
    print(build())
