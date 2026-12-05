"""Packs the app code for the in-app updater (`e7ge.update`).

    python packaging/code_pack.py stamp            # writes src/e7ge/_build.json (build number, commit, version, repo)
    python packaging/code_pack.py pack --out DIR   # DIR/e7ge-code-<build>.zip + DIR/update.json

The build number is the number of commits on the branch, so it only goes up. Both GitHub workflows stamp the code
first: the release exe knows its build, and the code update's build tells the app whether it is newer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "e7ge"
BUILD_FILE = PACKAGE / "_build.json"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def _constant(name: str) -> str:
    m = re.search(rf'^{name}\s*=\s*"?([^"\n]+)"?', (PACKAGE / "__init__.py").read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit(f"{name} not found in e7ge/__init__.py")
    return m.group(1).strip()


def stamp(repo: str | None = None) -> dict:
    info = {"build": int(_git("rev-list", "--count", "HEAD")), "commit": _git("rev-parse", "HEAD"),
            "version": _constant("__version__"), "runtime": int(_constant("RUNTIME")),
            "repo": repo or os.environ.get("GITHUB_REPOSITORY") or None, "date": _git("log", "-1", "--format=%cI")}
    BUILD_FILE.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def pack(out: Path, package: Path = PACKAGE, notes: str = "") -> dict:
    info = json.loads((package / "_build.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    name = f"e7ge-code-{info['build']}.zip"
    with zipfile.ZipFile(out / name, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(package.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".pyo"):
                z.write(f, Path("e7ge") / f.relative_to(package))
    blob = (out / name).read_bytes()
    manifest = {**info, "zip": name, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob),
                "notes": notes, "packedAt": int(time.time())}
    (out / "update.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("stamp")
    st.add_argument("--repo", help="owner/name on GitHub (default: $GITHUB_REPOSITORY)")
    pk = sub.add_parser("pack")
    pk.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.cmd == "stamp":
        print(json.dumps(stamp(args.repo)))
    else:
        notes = _git("log", "-1", "--format=%s")
        print(json.dumps(pack(args.out, notes=notes)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
