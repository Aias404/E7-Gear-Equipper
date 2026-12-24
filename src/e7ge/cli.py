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
    from e7ge import cursor
    try:
        server = _start_server(path, args.port, auto, updater)
    except OSError:  # the port is taken: most likely the app is already open
        if desktop.bring_forward():
            boot.started()  # this start ran the update far enough; else the next start marks it bad
            return 0  # (that app may have the arrow hidden for a run: leave it)
        cursor.restore_leftover()
        raise
    except BaseException:
        cursor.restore_leftover()
        raise
    boot.started()  # a downloaded update got this far: it works
    cursor.restore_leftover()  # the app last stopped with the arrow hidden (chibi helper): put it back
    updater.busy = lambda: desktop.run_status(server.state)["running"]
    updater.start()
    if appdata.load_settings().get("autoScan", True):
        auto.start()  # a missing Npcap/scapy shows on the page, it doesn't stop the app
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    if not args.browser and not args.no_browser and desktop.available():
        print(f"E7 Gear Equipper {__version__}: the app window is open. Close it to stop.")
        try:
            desktop.run(server, url, server.state, appdata.data_dir(), args.minimized)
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
        guard = desktop.RunGuard(lambda: desktop.run_status(server.state), lambda: desktop.stop_runs(server.state),
                                 idle=cursor.restore_unless_kept)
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
        desktop.stop_runs(server.state)
        cursor.restore()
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
    if getattr(sys, "frozen", False):
        from e7ge.optimizer import native
        print("ok      optimizer.c" if native() else "FAILED  optimizer.c isn't in this exe or can't be loaded")
        failed += [] if native() else ["optimizer.c"]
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
    """Hover over the slot tabs and the Change button, then click the six tabs (never Change).
    With --overlay, a dot drawn over the game shows each spot first (chibi helper, phase 1); with --chibi,
    the chibi walks to each spot instead."""
    from e7ge import inputs, screen

    helper = None
    try:
        w, h = screen.window_size()
        if args.overlay or args.chibi is not None:
            from e7ge import overlay
            helper = overlay.Overlay(scene=_chibi_scene(args, w, h) if args.chibi is not None else None).start()
        inp = inputs.Input(dry_run=not args.live, presenter=helper)
    except (screen.ScreenError, inputs.InputError, RuntimeError, ValueError) as e:
        print(e, file=sys.stderr)
        if helper is not None:
            helper.close()
        return 1
    try:
        return _input_test(args, inp, helper, w, h)
    finally:
        if helper is not None:
            helper.close()


def _input_test(args, inp, helper, w, h) -> int:
    import time
    from e7ge import inputs

    mode = "LIVE: the mouse will move" + (" and click the six slot tabs" if not args.no_clicks else "")
    print(f"Game picture {w} x {h}. {mode if args.live else 'Dry run: nothing is sent.'}")
    if helper is not None:
        print("Watch the game: you should see the dot on each spot (the capture check can't see it, by design).")
    if helper is not None:
        st = helper.status()
        print(("Overlay on: the chibi walks to each spot. " if helper.scene is not None else
               "Overlay on: a magenta dot shows each spot. ")
              + ("Windows leaves it out of screen captures." if st["excluded"]
                 else "WARNING: Windows refused to leave it out of screen captures (needs Windows 10 2004+)."))
    print("Open a hero's Manage Equipment screen. F12 or moving the mouse stops the test.")
    if args.live or helper is not None:
        print(f"Click the game window to bring it to the front (waiting up to {args.wait} s)...")
        end = time.monotonic() + args.wait
        while not inp.backend.in_front():
            if time.monotonic() > end:
                print("The game never came to the front. Nothing was sent.", file=sys.stderr)
                return 1
            time.sleep(0.1)
        if args.live:
            print("Game in front. Hands off the mouse: starting in 2 s.")
            time.sleep(2)
    try:
        log = inputs.run_test(inp, w, h, click_tabs=not args.no_clicks, dwell=args.dwell)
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
    if helper is not None:
        code = max(code, _overlay_report(helper, inp))
    print("Done." if code == 0 else "Not finished.")
    return code


def _chibi_scene(args, width: int, height: int):
    """The chibi for --chibi / chibi-demo: the pack asked for (or the stickman), at the game's size."""
    from e7ge.chibi import pack, player

    chosen, problem = pack.load(args.chibi or None)
    if problem:
        print(problem + " Using the stickman.", file=sys.stderr)
    print(f"Chibi: {chosen.name}" + (f" by {chosen.author}" if chosen.author else ""))
    return player.ChibiScene(player.Player(chosen, width=width, height=height, size=args.size, speed=args.speed,
                                           dash_at=args.dash_at, impact=not getattr(args, "no_impact", False)))


def cmd_chibi_demo(args) -> int:
    """The chibi plays every animation over the game at the spots a run uses. Sends nothing to the game."""
    import time
    from e7ge import inputs, overlay, screen
    from e7ge.chibi import demo

    try:
        w, h = screen.window_size()
        helper = overlay.Overlay(scene=_chibi_scene(args, w, h)).start()
    except (screen.ScreenError, RuntimeError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    try:
        inp = inputs.Input(dry_run=True)
        print(f"Game picture {w} x {h}. Nothing is sent to the game. F12 stops the demo.")
        print(f"Click the game window to bring it to the front (waiting up to {args.wait} s)...")
        end = time.monotonic() + args.wait
        while not inp.backend.in_front():
            if time.monotonic() > end:
                print("The game never came to the front.", file=sys.stderr)
                return 1
            time.sleep(0.1)
        try:
            for _ in range(max(1, args.repeat)):
                demo.run(helper, helper.scene.mood, inp.wait, w, h, dwell=args.dwell)
        except inputs.Stopped as e:
            print(e)
            return 2
        st = helper.status()
        taken = st["focusTaken"]
        print(f"Frames drawn {st['frames']}; overlay took the focus: {'no (good)' if taken == 0 else f'YES, {taken} times'}")
        if st["error"]:
            print(f"Drawing error: {st['error']}")
        return 1 if st["error"] or st["focusTaken"] else 0
    finally:
        helper.close()


def _chibi_options(parser) -> None:
    parser.add_argument("--size", type=float, default=1.0, help="chibi size, times its normal size (default 1)")
    parser.add_argument("--speed", type=float, default=1.0, help="chibi speed, times its normal speed (default 1)")
    parser.add_argument("--dash-at", type=float, default=None,
                        help="trips longer than this share of the game's width are dashed (default: the pack's)")
    parser.add_argument("--no-impact", action="store_true", help="no click impacts (the effect on each button, the hit-stop)")


def _overlay_report(helper, inp) -> int:
    """After the overlay test: did it take the focus, and is the dot left out of the app's captures?"""
    import time
    from e7ge import inputs, overlay, screen

    end = time.monotonic() + 1.0
    while not helper.shown and time.monotonic() < end:  # the last frame may still be on its way
        time.sleep(0.05)
    st = helper.status()
    try:
        front = inp.backend.in_front()
    except inputs.Stopped:  # the game closed during the test
        front = False
    taken = st["focusTaken"]
    print("Overlay:")
    print(f"  frames drawn {st['frames']}, dot shown now: {'yes' if st['shown'] else 'no'}")
    print(f"  overlay took the focus: {'no (good)' if taken == 0 else f'YES, {taken} times'}")
    print(f"  game still in front: {'yes (good)' if front else 'NO'}")
    if st["error"]:
        print(f"  drawing error: {st['error']}")
    bad = st["focusTaken"] > 0 or not front or bool(st["error"])
    if getattr(helper, "scene", None) is not None:
        print("  capture check: only with the dot (--overlay); the chibi uses the same window")
        return 1 if bad else 0
    if st["dot"] is not None and st["shown"]:
        try:
            check = overlay.check_captures(st["dot"], save_to=screen.screens_dir())
        except (screen.ScreenError, OSError) as e:
            print(f"  capture check failed: {e}")
            return 1
        print(f"  dot pixels near {tuple(check['dot'])}: game's own capture {check['printWindow']},"
              f" screen copy {check['screenCopy']}")
        print("  dot left out of captures: " + ("yes (good)" if check["leftOut"] else "NO: the reader would see it"))
        print(f"  captures saved: {check.get('screen-copy')}")
        bad = bad or not check["leftOut"]
    else:
        print("  capture check skipped: the dot isn't on screen (game not in front?)")
        bad = True
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="e7ge", description="Show the gear plan from Fribbels' Epic 7 Optimizer.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="open the app window (default; the browser if pywebview isn't installed)")
    serve.add_argument("--save", help="save file (default: Documents/FribbelsOptimizerSaves/autosave.json)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--browser", action="store_true", help="open it in your browser instead of its own window")
    serve.add_argument("--no-browser", action="store_true", help="only serve; open nothing")
    serve.add_argument("--minimized", action="store_true", help="open the app window minimised (start with Windows)")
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
    test.add_argument("--overlay", action="store_true",
                      help="draw a dot over the game at each spot first, then check it stays out of captures")
    test.add_argument("--dwell", type=float, default=0.6, help="seconds to stay on each spot (default 0.6)")
    test.add_argument("--chibi", nargs="?", const="", default=None, metavar="PACK",
                      help="the chibi walks to each spot instead of the dot (an imported pack's id, or the stickman)")
    _chibi_options(test)
    test.set_defaults(func=cmd_input_test)

    cd = sub.add_parser("chibi-demo", help="the chibi plays every animation over the game (sends nothing to the game)")
    cd.add_argument("--chibi", default="", metavar="PACK", help="an imported pack's id (default: the stickman)")
    cd.add_argument("--wait", type=int, default=20, help="seconds to wait for the game to come to the front")
    cd.add_argument("--dwell", type=float, default=1.0, help="seconds to stay after each animation (default 1)")
    cd.add_argument("--repeat", type=int, default=1, help="play the demo this many times")
    _chibi_options(cd)
    cd.set_defaults(func=cmd_chibi_demo)

    args = parser.parse_args(argv)
    if not args.command:
        args = parser.parse_args(["serve", *(argv if argv is not None else sys.argv[1:])])
    return args.func(args)
