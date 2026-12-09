"""Hiding the Windows arrow while the chibi stands in for it, and always getting it back (chibi helper).

During a live run with the chibi on, the arrow would sit right on top of the chibi's hand, so it is swapped
for a blank one (SetSystemCursor, for every standard cursor shape). Getting it back is
SystemParametersInfo(SPI_SETCURSORS), which reloads the user's own cursor scheme from the registry.

The arrow must never stay hidden, so it comes back in five places:
- when the run ends (`chibi.helper.RunHelper`, at the end of its session);
- on any stop: F12, a moved mouse, the game leaving the front (`inputs.Input.stop`), a check, the page;
- when the user gets the mouse (`inputs.Input.hand_over`);
- when the app closes (`atexit`, and the desktop window's own exit);
- on the next start of the app, if it crashed with the arrow hidden: a marker file in the data folder
  (`MARKER`) is written before hiding and removed after restoring (`restore_leftover`).
The desktop window's run guard also puts it back whenever no run goes (`desktop.RunGuard`), except while
the chibi keeps cheering after a finished run (Henwei, 2026-12-09: "keep her finished animation going
until the mouse moved again"; `keep`): then the first mouse move or F12 brings it back.

Windows only (ctypes, standard library). Tests use a fake backend (`use`).
"""

from __future__ import annotations

import atexit
import sys
import threading

MARKER = "cursor-hidden.json"
# OCR_NORMAL, IBEAM, WAIT, CROSS, UP, SIZENWSE, SIZENESW, SIZEWE, SIZENS, SIZEALL, NO, HAND, APPSTARTING, HELP
SHAPES = (32512, 32513, 32514, 32515, 32516, 32642, 32643, 32644, 32645, 32646, 32648, 32649, 32650, 32651)
SPI_SETCURSORS = 0x0057


class Win32Cursors:
    """The two Windows calls: every standard shape blank, and the user's scheme back."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        self.ctypes = ctypes
        u = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.CreateCursor.argtypes = [w.HINSTANCE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_void_p, ctypes.c_void_p]
        u.CreateCursor.restype = w.HANDLE
        u.SetSystemCursor.argtypes = [w.HANDLE, w.DWORD]
        u.SetSystemCursor.restype = w.BOOL
        u.DestroyCursor.argtypes = [w.HANDLE]
        u.DestroyCursor.restype = w.BOOL
        u.GetSystemMetrics.argtypes, u.GetSystemMetrics.restype = [ctypes.c_int], ctypes.c_int
        u.SystemParametersInfoW.argtypes = [w.UINT, w.UINT, ctypes.c_void_p, w.UINT]
        u.SystemParametersInfoW.restype = w.BOOL
        k.GetModuleHandleW.argtypes, k.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE
        self.hinst = k.GetModuleHandleW(None)

    def hide(self) -> None:
        ctypes, u = self.ctypes, self.user32
        width, height = u.GetSystemMetrics(13) or 32, u.GetSystemMetrics(14) or 32  # SM_CXCURSOR, SM_CYCURSOR
        row = (width + 15) // 16 * 2  # mask rows are whole 16-bit words
        and_mask = (ctypes.c_ubyte * (row * height))(*([0xFF] * (row * height)))  # 1: the screen shows through
        xor_mask = (ctypes.c_ubyte * (row * height))()  # 0: nothing drawn
        for shape in SHAPES:
            # SetSystemCursor takes the handle over (and destroys it), so each shape gets its own
            handle = u.CreateCursor(self.hinst, 0, 0, width, height, and_mask, xor_mask)
            if not handle:
                continue
            if not u.SetSystemCursor(handle, shape):
                u.DestroyCursor(handle)

    def restore(self) -> None:
        if not self.user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0):
            raise OSError(f"Windows didn't reload the cursors (error {self.ctypes.get_last_error()}).")


_lock = threading.RLock()
_backend = None
_hidden = False
_hooked = False
_owners: set = set()  # who wants it hidden (a run's chibi; one still cheering after its run)


def use(backend) -> None:
    """Tests: a fake backend (with hide() and restore()), or None for Windows' own."""
    global _backend, _hidden
    with _lock:
        _backend, _hidden = backend, False
        _owners.clear()
        _kept.clear()


def _get():
    global _backend
    if _backend is None:
        if sys.platform != "win32":
            return None
        _backend = Win32Cursors()
    return _backend


def _marker(on: bool) -> None:
    from e7ge import appdata

    try:
        if on:
            appdata.write_json(MARKER, {"hidden": True})
        else:
            (appdata.data_dir() / MARKER).unlink(missing_ok=True)
    except OSError:
        pass


def hidden() -> bool:
    return _hidden


_kept: set = set()  # who keeps it hidden on purpose with no run going (a chibi cheering after its run)


def keep(on: bool, owner=None) -> None:
    """The chibi keeps the arrow hidden on purpose after a finished run, until the mouse moves
    (`chibi.helper.RunHelper` watches for that): the run guard's idle tick leaves it alone meanwhile.
    Kept per owner, so one cheer ending never lets the guard take the arrow from another."""
    key = "app" if owner is None else id(owner)
    with _lock:
        if on:
            _kept.add(key)
        else:
            _kept.discard(key)


def restore_unless_kept() -> bool:
    """The run guard's safety net while no run goes: the arrow back, unless the chibi is keeping it."""
    with _lock:
        if _kept:
            return False
        return restore()


def position():
    """Where the mouse is (screen pixels), or None when that can't be told (not Windows)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    p = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(p)):
        return None
    return p.x, p.y


def f12_down() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000)


def hide(owner=None) -> bool:
    """Blank arrow from now on, for `owner` (it stays hidden while anyone wants it so). True if it is
    hidden (False: not on Windows, or Windows refused)."""
    global _hidden, _hooked
    with _lock:
        if _hidden:
            _owners.add("app" if owner is None else id(owner))
            return True
        backend = _get()
        if backend is None:
            return False  # nothing hidden: no owner kept either (it would never be given back)
        _owners.add("app" if owner is None else id(owner))
        _marker(True)  # first: a crash right after hiding still finds it on the next start
        if not _hooked:
            atexit.register(restore)
            _hooked = True
        try:
            backend.hide()
        except Exception:  # noqa: BLE001  some shapes may already be blank: put them all back
            _hidden = True
            restore()
            return False
        _hidden = True
        return True


def restore(owner=None) -> bool:
    """`owner` doesn't want it hidden any more: the user's arrow back once nobody does. With no owner
    (a stop of everything, the app closing, the run guard's safety net): back now, whoever wanted it
    hidden. True if it came back."""
    global _hidden
    with _lock:
        if owner is None:
            _owners.clear()
        else:
            _owners.discard(id(owner))
        if not _hidden or _owners:
            return False
        backend = _get()
        try:
            if backend is not None:
                backend.restore()
        except Exception:  # noqa: BLE001  the marker stays, so the next start tries again
            return True
        _hidden = False
        _marker(False)
        return True


def restore_leftover() -> bool:
    """At start: the app last stopped with the arrow hidden (a crash, a killed process). Put it back."""
    from e7ge import appdata

    with _lock:
        if _hidden:
            return False  # hidden by this app right now (a chibi cheering after its run), not left over
        try:
            left = (appdata.data_dir() / MARKER).is_file()
        except OSError:
            return False
        if not left:
            return False
        backend = _get()
        try:
            if backend is not None:
                backend.restore()
        except Exception:  # noqa: BLE001  try again next time
            return False
        _marker(False)
        return True
