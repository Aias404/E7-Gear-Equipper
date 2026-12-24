"""Loads gear without pressing Scan: listens while the app runs and reads the login traffic each time
Epic Seven starts. Also restarts the game on request (Reload), since the game only sends the whole
gear and hero list when it starts; the Steam client has no log out or return-to-title.

Each game start costs at most MAX_DECODES requests to Fribbels' decoding server: one after the
login traffic goes quiet (more only if that one had no gear yet), plus one LATE_DECODE_AFTER
later, so storage opened in the first minutes is included.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from e7ge import appdata, screen
from e7ge.scanner.capture import Capture, CaptureError
from e7ge.scanner.convert import convert_response
from e7ge.scanner.decode import DecodeError, FribbelsDecoder

OFF, WAITING, MISSED, CAPTURING, DECODING, LOADED, ERROR = (
    "off", "waiting", "missed", "capturing", "decoding", "loaded", "error")

QUIET = 20.0  # seconds without new game traffic before decoding (the lobby has loaded)
LATE_DECODE_AFTER = 180.0  # one more decode this long after loading, if traffic came in since (storage)
MAX_DECODES = 4  # per game start, to go easy on Fribbels' server
CLOSE_TIMEOUT = 20.0  # Reload: seconds to wait for the game to close by itself
CLOSE_BY_HAND = 120.0  # then how long to wait for the user to close it
START_TIMEOUT = 120.0  # Reload: seconds to wait for the game window after starting it


# --- finding the game in Steam ---

def steam_app_id(exe: str | Path) -> str | None:
    """Steam's app ID for a game exe in <library>/steamapps/common/<dir>/..., read from the
    library's appmanifest_<id>.acf whose installdir is <dir>."""
    parts = Path(exe).parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i].lower() == "common" and parts[i - 1].lower() == "steamapps":
            steamapps, installdir = Path(*parts[:i]), parts[i + 1]
            break
    else:
        return None
    try:
        manifests = sorted(steamapps.glob("appmanifest_*.acf"))
    except OSError:
        return None
    for m in manifests:
        try:
            text = m.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = re.search(r'"installdir"\s+"([^"]*)"', text)
        app = re.search(r'"appid"\s+"(\d+)"', text)
        if found and app and found.group(1).lower() == installdir.lower():
            return app.group(1)
    return None


GAME_NAME = "Epic Seven"  # the "name" in its Steam appmanifest


def steam_dirs() -> list:
    """Steam's own folder: from the registry (where Steam keeps it), else the default install folders."""
    found = []
    try:
        import winreg
        for root, key, value in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(root, key) as k:
                    found.append(Path(winreg.QueryValueEx(k, value)[0]))
            except OSError:
                pass
    except ImportError:  # not Windows
        pass
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(env):
            found.append(Path(os.environ[env]) / "Steam")
    out = []
    for d in found:
        if d not in out:
            out.append(d)
    return out


def steam_libraries(steam: Path) -> list:
    """`steamapps` folders of every Steam library (libraryfolders.vdf lists the extra drives)."""
    libs = [steam / "steamapps"]
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return libs
    for m in re.finditer(r'"path"\s+"([^"]*)"', text):
        lib = Path(m.group(1).replace("\\\\", "\\")) / "steamapps"
        if lib not in libs:
            libs.append(lib)
    return libs


def find_in_steam(dirs=None) -> dict | None:
    """Epic Seven in the Steam libraries: {"appId", "folder"}, found by the name in its appmanifest.
    Works on any PC with the game installed through Steam, before the app has seen the game run."""
    for steam in (steam_dirs() if dirs is None else dirs):
        for lib in steam_libraries(Path(steam)):
            try:
                manifests = sorted(lib.glob("appmanifest_*.acf"))
            except OSError:
                continue
            for m in manifests:
                try:
                    text = m.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                name = re.search(r'"name"\s+"([^"]*)"', text)
                app = re.search(r'"appid"\s+"(\d+)"', text)
                folder = re.search(r'"installdir"\s+"([^"]*)"', text)
                if name and app and name.group(1).strip().lower() == GAME_NAME.lower():
                    return {"appId": app.group(1),
                            "folder": str(lib / "common" / folder.group(1)) if folder else None}
    return None


def game_launch(settings: dict, finder=find_in_steam) -> dict:
    """How Reload will start the game: {"how": "steam"|"exe"|None, "appId", "exe"}."""
    exe = settings.get("gameExe")
    app_id = settings.get("gameSteamAppId") or (steam_app_id(exe) if exe else None)
    if not app_id and not (exe and Path(exe).is_file()):
        found = finder()
        app_id = found["appId"] if found else None
    if app_id:
        return {"how": "steam", "appId": app_id, "exe": exe}
    if exe and Path(exe).is_file():
        return {"how": "exe", "appId": None, "exe": exe}
    return {"how": None, "appId": None, "exe": exe}


def _chibi():
    """The chibi for the app's own clicks (None while Settings say Normal mouse)."""
    try:
        from e7ge.chibi import helper
        return helper.from_settings(appdata.load_settings())
    except Exception:  # noqa: BLE001  the click goes on without it
        return None


def confirm_quit(game, grab=None, make_input=None, make_helper=_chibi) -> bool:
    """Closing the window makes the game ask "Are you sure you want to quit the game?". If that
    dialog shows, bring the game to the front and click its Confirm. False if it isn't there.
    With the animated mouse on, the chibi walks there and plays its Confirm (like in an equip run)."""
    try:
        from e7ge.reader import gearlist
        from e7ge.reader.assist import to_bgr
        w, h, bgra = (grab or screen.capture)()
        img = to_bgr(w, h, bgra)
        at = gearlist.read_quit_dialog(img, gearlist._Scale(w, h))
    except (ImportError, screen.ScreenError):
        return False
    if at is None:
        return False
    game.to_front()
    if make_input is None:
        from e7ge import inputs
        make_input = lambda: inputs.Input(dry_run=False)  # noqa: E731
    inp = make_input()
    deadline = time.monotonic() + 3
    while not inp.backend.in_front():  # the game needs a moment to come to the front
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    chibi = make_helper() if make_helper is not None else None
    if chibi is not None and getattr(inp, "presenter", None) is None:
        inp.presenter = chibi
    with chibi.session() if chibi is not None else contextlib.nullcontext(), inp:
        inp.click(*at, "dialog")
    return True


def start_game(settings: dict, opener=None, popen=None, finder=find_in_steam) -> str:
    """Start Epic Seven through Steam (or its exe if the Steam app ID is unknown). Returns how."""
    opener = opener or getattr(os, "startfile", None)
    popen = popen or subprocess.Popen
    way = game_launch(settings, finder)
    if way["how"] == "steam" and opener is not None:
        opener(f"steam://rungameid/{way['appId']}")
        return "steam"
    exe = way["exe"]
    if exe and Path(exe).is_file():
        popen([exe], cwd=str(Path(exe).parent))
        return "exe"
    raise RuntimeError("The app can't find Epic Seven in Steam. Start the game once yourself while the app "
                       "is open, or set its path in Settings, then Reload works.")


class AutoScanner:
    """Captures all the time the app runs (only the game's ports). The capture is replaced whenever
    the game closes, so it always holds the traffic since the game last started. Once no decode
    can come any more (after the late decode, the decodes used up, or a missed login) it stops
    recording and frees the traffic until the game closes."""

    def __init__(self, decoder=None, capture_factory=Capture, game=None, on_done=None,
                 clock=time.monotonic, quiet=QUIET, late=LATE_DECODE_AFTER, starter=start_game,
                 confirm=confirm_quit):
        self.decoder = decoder or FribbelsDecoder()
        self.capture_factory = capture_factory
        self.game = game or screen.GameProcess()
        self.on_done = on_done
        self.clock, self.quiet, self.late, self.starter, self.confirm = clock, quiet, late, starter, confirm
        self._lock = threading.Lock()
        self._capture = None
        self._thread = None
        self._stop = threading.Event()
        self.state, self.message = OFF, ""
        self.reload_state, self.reload_message = "", ""
        self._reset_game_session()
        self._running_before = None

    def _reset_game_session(self):
        self._packets_seen, self._changed_at, self._decoded_at_packets = 0, None, 0
        self._decodes, self._loaded_at, self._items_loaded, self._late_done = 0, None, 0, False

    # --- public ---

    def status(self) -> dict:
        with self._lock:
            return {"state": self.state, "message": self.message,
                    "packets": self._capture.packets if self._capture is not None else 0,
                    "reload": self.reload_state, "reloadMessage": self.reload_message}

    def start(self, interval: float = 1.0) -> None:
        """Start listening (in a thread). Errors like a missing Npcap show in status()."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
        if not self._new_capture():
            return
        self._thread = threading.Thread(target=self._loop, args=(interval,), daemon=True, name="auto-scan")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            if self._capture is not None:
                self._capture.stop_quietly()
            self._capture = None
            self.state, self.message = OFF, ""

    def reload(self) -> None:
        """Force quit the game (else close it and confirm its question), start it again and load the gear when it has logged in (in a thread)."""
        with self._lock:
            if self.reload_state in ("closing", "starting"):
                raise RuntimeError("A reload is already running.")
            if self.state in (OFF, ERROR):
                raise RuntimeError("Loading from the game is off. Turn it on first." if self.state == OFF
                                   else self.message)
            self.reload_state, self.reload_message = "closing", "Closing Epic Seven…"
        threading.Thread(target=self._reload, daemon=True, name="reload").start()

    # --- the loop ---

    def _new_capture(self) -> bool:
        capture = self.capture_factory()
        try:
            capture.start()
        except CaptureError as e:
            with self._lock:
                self._capture, self.state, self.message = None, ERROR, str(e)
            return False
        with self._lock:
            old, self._capture = self._capture, capture
            if self.state in (OFF, ERROR):
                self.state, self.message = WAITING, ""
        if old is not None:
            old.stop_quietly()
        self._reset_game_session()
        return True

    def _loop(self, interval: float) -> None:
        while not self._stop.wait(interval):
            try:
                self.tick()
            except Exception as e:  # keep the app running; show what went wrong
                with self._lock:
                    self.state, self.message = ERROR, f"Loading from the game stopped: {e}"
                return

    def tick(self) -> None:
        if self._stop.is_set() or self._capture is None:
            return
        failure = self._capture.error()
        if failure is not None:
            with self._lock:
                self.state, self.message = ERROR, f"Capturing stopped with an error: {failure}"
            self._capture.stop_quietly()
            self._capture = None
            return
        running = self.game.running()
        was = self._running_before
        self._running_before = running
        if running:
            self.game.remember(appdata)
        if not running:
            if was:  # the game closed: start over, so the next start is captured from its first packet
                self._new_capture()
            self._set(WAITING, "")
            return
        if was is None or self.state == MISSED:
            # The game was already open when listening started: its login was missed.
            self._set(MISSED, "")
            self._capture.release()
            return
        if self.state == WAITING:
            self._set(CAPTURING, "")
        now = self.clock()
        packets = self._capture.packets
        if packets != self._packets_seen:
            self._packets_seen, self._changed_at = packets, now
        if self._changed_at is None:
            return
        quiet = now - self._changed_at >= self.quiet
        if self.state == CAPTURING and quiet and packets > self._decoded_at_packets \
                and self._decodes < MAX_DECODES - 1:
            self._decode(final=False)
        elif self.state == LOADED and not self._late_done and self._loaded_at is not None \
                and now - self._loaded_at >= self.late:
            self._late_done = True
            if packets > self._decoded_at_packets and self._decodes < MAX_DECODES:
                self._decode(final=True)
        if self._late_done or (self.state == CAPTURING and self._decodes >= MAX_DECODES - 1):
            self._capture.release()  # no decode can come before the game restarts

    def _set(self, state: str, message: str) -> None:
        with self._lock:
            self.state, self.message = state, message

    def _decode(self, final: bool) -> None:
        payloads = self._capture.snapshot()
        self._decoded_at_packets = self._packets_seen
        self._decodes += 1
        previous = self.state
        if not final:
            self._set(DECODING, "Reading your gear…")
        try:
            result = convert_response(self.decoder.decode(payloads))
        except (DecodeError, ValueError) as e:
            self._set(previous if final else CAPTURING, f"Couldn't read the gear yet: {e}")
            return
        items, heroes = result["items"], result["heroes"]
        if not items or not heroes or (final and len(items) <= self._items_loaded):
            self._set(previous if final else CAPTURING, "" if final else "Waiting for the lobby…")
            return
        from e7ge.scanner import load_scan, save_scan, scan_lock
        with scan_lock:
            now = load_scan() if final else None
            if now and now.get("equipsSeen"):  # this traffic holds what was worn at login: keep the equips made since
                worn = {str(d.get("ingameId")): d.get("ingameEquippedId") for d in now["items"] if isinstance(d, dict)}
                for d in items:
                    d["ingameEquippedId"] = worn.get(str(d.get("ingameId")), d.get("ingameEquippedId"))
            save_scan(result, "game start")
        self._items_loaded = len(items)
        if not final:
            self._loaded_at = self.clock()
        self._set(LOADED, f"Loaded {len(items)} items and {len(heroes)} heroes.")
        if self.reload_state == "starting":
            with self._lock:
                self.reload_state, self.reload_message = "done", "Reloaded."
        if self.on_done:
            self.on_done()

    # --- Reload ---

    def _reload(self) -> None:
        try:
            kill = getattr(self.game, "kill", None)
            if self.game.running() and kill is not None and kill():
                self._wait_closed(5.0)  # force quit: no quit question
            if self.game.running():
                self.game.close()
                if not self._wait_closed(2.0) and self.confirm(self.game):
                    self._reload_msg("closing", "Confirmed the game's quit question…")
                if not self._wait_closed(CLOSE_TIMEOUT):
                    self._reload_msg("closing", "Epic Seven didn't close. If it asks whether to quit, "
                                                "click Confirm; otherwise close it yourself.")
                    if not self._wait_closed(CLOSE_BY_HAND):
                        raise RuntimeError("Epic Seven is still open, so Reload stopped.")
            # Let the loop see the game closed, so the new start is captured from the beginning.
            deadline = time.monotonic() + 5
            while self.state not in (WAITING, ERROR) and time.monotonic() < deadline:
                time.sleep(0.2)
            how = self.starter(appdata.load_settings())
            self._reload_msg("starting", "Starting Epic Seven" + (" through Steam" if how == "steam" else "")
                             + "… Tap through the title screen into the lobby. The gear loads by itself.")
            deadline = time.monotonic() + START_TIMEOUT
            while not self.game.running():
                if time.monotonic() > deadline:
                    raise RuntimeError("Epic Seven didn't start. Start it yourself; the gear still loads.")
                time.sleep(0.5)
        except Exception as e:
            self._reload_msg("error", str(e))

    def _wait_closed(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while self.game.running():
            if time.monotonic() > deadline or self._stop.is_set():
                return False
            time.sleep(0.25)
        return True

    def _reload_msg(self, state: str, message: str) -> None:
        with self._lock:
            self.reload_state, self.reload_message = state, message
