"""Command line: `python -m e7ge serve` opens the viewer, `python -m e7ge list` prints it."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from e7ge import __version__
from e7ge import appdata, scanner
from e7ge.overview import EQUIPPED, IN_INVENTORY, IN_STORAGE, MISSING, NOT_SCANNED, ON_OTHER_HERO, build_overview
from e7ge.save import default_save_path, load_save

STATUS_TEXT = {
    EQUIPPED: "already equipped",
    ON_OTHER_HERO: "take from {owner}",
    IN_INVENTORY: "in inventory",
    IN_STORAGE: "in storage - move it to the inventory first",
    NOT_SCANNED: "no in-game ID - rescan gear with the auto importer",
    MISSING: "not in your latest scan (sold, extracted or in storage?)",
}


def _save_path(arg: str | None) -> Path:
    return Path(arg).expanduser() if arg else default_save_path()


def cmd_serve(args) -> int:
    from e7ge import desktop
    from e7ge.scanner.auto import AutoScanner

    from e7ge import boot
    from e7ge.update import Updater

    path = _save_path(args.save)
    auto = AutoScanner()
    updater = Updater()
    restarted = bool(os.environ.get("E7GE_RESTART"))
    try:
        server = _start_server(path, args.port, auto, updater)
    except OSError:  # the port is taken: most likely the app is already open
        if desktop.bring_forward():
            return 0
        raise
    boot.started()  # a downloaded update got this far: it works
    updater.busy = lambda: desktop.run_status(server.state)["running"]
    updater.start()
    if appdata.load_settings().get("autoScan", True):
        auto.start()  # a missing Npcap/scapy shows on the page, it doesn't stop the app
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    if not args.browser and not args.no_browser and desktop.available():
        print(f"E7 Gear Equipper {__version__}: the app window is open. Close it to stop.")
        try:
            desktop.run(server, url, server.state, appdata.data_dir())
        finally:
            auto.stop()
            updater.stop()
        return 0
    print(f"E7 Gear Equipper {__version__} running at {url}")
    print(f"Save file: {path}{'' if path.is_file() else '  (not found - pick one in the page)'}")
    if not args.browser and not args.no_browser and sys.platform == "win32":
        print("Tip: install pywebview to get the app in its own window: py -3.15 -m pip install pywebview")
    print("Press Ctrl+C to stop.")
    guard = None
    if sys.platform == "win32":  # F12 stops Guide me too (the app window isn't there to lock)
        guard = desktop.RunGuard(lambda: desktop.run_status(server.state), lambda: desktop.stop_runs(server.state))
        guard.start()
    if not args.no_browser and not restarted:  # a restart keeps the open page
        webbrowser.open(url)
    updater.quit = lambda: threading.Thread(target=server.shutdown, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        auto.stop()
        updater.stop()
        if guard is not None:
            guard.close()
        server.server_close()
    return 0


def _start_server(path, port, auto, updater):
    """make_server; after an update restart, wait for the old app to free the port."""
    from e7ge.server import make_server

    deadline = time.monotonic() + (20 if os.environ.pop("E7GE_RESTART", None) else 0)
    while True:
        try:
            return make_server(path, port=port, auto=auto, updater=updater)
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def cmd_shortcut(args) -> int:
    from e7ge import desktop

    if sys.platform != "win32":
        print("Shortcuts are for Windows.")
        return 1
    if not desktop.available():
        print("Install pywebview first, so the shortcut opens the app window:  py -3.15 -m pip install pywebview")
        return 1
    for link in desktop.make_shortcuts(desktop.icon_file(appdata.data_dir())):
        print(f"Made {link}")
    target, arguments, workdir = desktop.launcher()
    print(f"It runs: {target} {arguments}  (in {workdir})")
    return 0


def cmd_selftest(args) -> int:
    """Imports everything the app loads later on, so a release exe that misses a package fails its build."""
    import importlib
    from importlib import resources

    from e7ge.reader import REQUIREMENTS

    modules = ["webview", "scapy.all", "e7ge.update", *REQUIREMENTS.values()]
    failed = []
    for name in modules + (["webview.platforms.winforms"] if sys.platform == "win32" else []):
        try:
            importlib.import_module(name)
            print(f"ok      {name}")
        except Exception as e:  # noqa: BLE001 - any failure counts
            print(f"FAILED  {name}: {type(e).__name__}: {e}")
            failed.append(name)
    page = resources.files("e7ge") / "web" / "index.html"
    if page.is_file():
        print("ok      web/index.html")
    else:
        print("FAILED  web/index.html is missing")
        failed.append("web")
    from e7ge import boot
    build = boot.bundled_info().get("build")
    print(f"{'ok' if build else 'note'}    build {build or 'not stamped (no updates for this copy)'}")
    print(f"E7 Gear Equipper {__version__}: {'all good' if not failed else f'{len(failed)} failed'}")
    return 1 if failed else 0


def cmd_list(args) -> int:
    path = _save_path(args.save)
    try:
        save = load_save(path)
    except FileNotFoundError:
        print(f"Save file not found: {path}. Pass --save PATH.", file=sys.stderr)
        return 1
    overview = build_overview(save, None if args.no_scan else scanner.load_scan(), appdata.load_settings())
    heroes = overview["heroes"]
    if args.hero:
        heroes = [h for h in heroes if args.hero.lower() in h["displayName"].lower()]
    if not args.all:
        heroes = [h for h in heroes if h["toEquip"]]
    for hero in heroes:
        print(f"\n{hero['displayName']}  ({hero['toEquip']} to equip, {hero['equipped']} already on)")
        for slot in hero["slots"]:
            item = slot["item"]
            if item is None:
                continue
            if slot["status"] == EQUIPPED and not args.all:
                continue
            desc = f"{item['set']} +{item['enhance']} {item['main']} | {', '.join(s['text'] for s in item['substats'])}"
            status = STATUS_TEXT.get(slot["status"], slot["status"]).format(owner=slot["currentOwner"])
            where = ""
            loc = slot["location"]
            if loc and slot["status"] != EQUIPPED:
                row = loc["index"] // args.width + 1
                col = loc["index"] % args.width + 1
                where = f" -> sort by {loc['sortByLabel']}: row {row}, column {col}"
            print(f"  {slot['slot']:<8} {desc}\n           {status}{where}")
    if not heroes:
        print("Nothing to equip." if not args.hero else "No matching hero.")
    return 0


def cmd_input_test(args) -> int:
    """Hover over the slot tabs and the Change button, then click the six tabs (never Change)."""
    import time
    from e7ge import inputs, screen

    try:
        inp = inputs.Input(dry_run=not args.live)
        w, h = screen.window_size()
    except (screen.ScreenError, inputs.InputError) as e:
        print(e, file=sys.stderr)
        return 1
    mode = "LIVE: the mouse will move" + (" and click the six slot tabs" if not args.no_clicks else "")
    print(f"Game picture {w} x {h}. {mode if args.live else 'Dry run: nothing is sent.'}")
    print("Open a hero's Manage Equipment screen. F12 or moving the mouse stops the test.")
    if args.live:
        print(f"Click the game window to bring it to the front (waiting up to {args.wait} s)...")
        end = time.monotonic() + args.wait
        while not inp.backend.in_front():
            if time.monotonic() > end:
                print("The game never came to the front. Nothing was sent.", file=sys.stderr)
                return 1
            time.sleep(0.1)
        print("Game in front. Hands off the mouse: starting in 2 s.")
        time.sleep(2)
    try:
        log = inputs.run_test(inp, w, h, click_tabs=not args.no_clicks)
    except inputs.Stopped as e:
        print(e)
        log, code = inp.log, 2
    except inputs.InputError as e:
        print(e, file=sys.stderr)
        log, code = inp.log, 1
    else:
        code = 0
    for step in log:
        if step["action"] in ("move", "click"):
            print(f"  {step['action']:<5} {step.get('label', ''):<9} game ({step['x']}, {step['y']})"
                  f" -> screen ({step['screenX']}, {step['screenY']})")
    print("Done." if code == 0 else "Not finished.")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="e7ge", description="Show the gear plan from Fribbels' Epic 7 Optimizer.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="open the app window (default; the browser if pywebview isn't installed)")
    serve.add_argument("--save", help="save file (default: Documents/FribbelsOptimizerSaves/autosave.json)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--browser", action="store_true", help="open it in your browser instead of its own window")
    serve.add_argument("--no-browser", action="store_true", help="only serve; open nothing")
    serve.set_defaults(func=cmd_serve)

    lst = sub.add_parser("list", help="print what to equip in the terminal")
    lst.add_argument("--save", help="save file (default: Documents/FribbelsOptimizerSaves/autosave.json)")
    lst.add_argument("--hero", help="only heroes whose name contains this")
    lst.add_argument("--all", action="store_true", help="also show heroes and slots that are already done")
    lst.add_argument("--no-scan", action="store_true", help="ignore the app's own scan, use only the save")
    lst.add_argument("--width", type=int, default=5, help="items per row in the in-game gear list (default 5)")
    lst.set_defaults(func=cmd_list)

    st = sub.add_parser("selftest", help="check every package the app needs can be loaded (used by the release build)")
    st.set_defaults(func=cmd_selftest)

    sc = sub.add_parser("shortcut", help="put an E7 Gear Equipper shortcut on the desktop and in the Start menu")
    sc.set_defaults(func=cmd_shortcut)

    test = sub.add_parser("input-test", help="check clicks land right: hover the slot tabs, click them (never Change)")
    test.add_argument("--live", action="store_true", help="really move and click (default: dry run, sends nothing)")
    test.add_argument("--no-clicks", action="store_true", help="only hover, don't click the tabs")
    test.add_argument("--wait", type=int, default=20, help="seconds to wait for the game to come to the front")
    test.set_defaults(func=cmd_input_test)

    args = parser.parse_args(argv)
    if not args.command:
        args = parser.parse_args(["serve", *(argv if argv is not None else sys.argv[1:])])
    return args.func(args)
