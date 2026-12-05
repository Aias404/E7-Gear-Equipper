import sys

if sys.stdout is None:  # started with pythonw (the shortcut): no console, so keep the output in a log
    from e7ge import appdata

    sys.stdout = sys.stderr = open(appdata.data_dir() / "app.log", "w", encoding="utf-8", buffering=1)

from e7ge.cli import main

try:
    raise SystemExit(main())
except Exception:
    if sys.stderr is not None:
        import traceback
        traceback.print_exc()
    if sys.platform == "win32" and not sys.stdin:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "E7 Gear Equipper couldn't start. Details are in app.log in "
                                         "%LOCALAPPDATA%\\E7GearEquipper.", "E7 Gear Equipper", 0x10)
    raise
