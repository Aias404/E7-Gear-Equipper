import sys

if getattr(sys, "frozen", False):  # the release exe: run newer downloaded code if there is some (e7ge.update)
    from e7ge import boot
else:
    boot = None
if boot is not None:
    boot.start()

if sys.stdout is None:  # started with pythonw (the shortcut) or the exe: no console, so keep the output in a log
    from e7ge import appdata

    sys.stdout = sys.stderr = open(appdata.data_dir() / "app.log", "w", encoding="utf-8", buffering=1)

try:
    from e7ge.cli import main

    raise SystemExit(main())
except Exception:
    if sys.stderr is not None:
        import traceback
        traceback.print_exc()
    if boot is not None and boot.failed_to_start():  # a broken update: start again with the exe's own code
        import os
        import subprocess
        subprocess.Popen([sys.executable, *sys.argv[1:]], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1",
                                                               "E7GE_RESTART": "1"})
        raise SystemExit(1)
    if sys.platform == "win32" and not sys.stdin:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "E7 Gear Equipper couldn't start. Details are in app.log in "
                                         "%LOCALAPPDATA%\\E7GearEquipper.", "E7 Gear Equipper", 0x10)
    raise
