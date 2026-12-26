"""The phone page and Phone Hub: equip heroes, plan their builds and refresh the Secret Shop from a phone (plans: shop refresh,
phase 5, https://claude.ai/artifact/VZhNsEA295SYfv6FLt4PuG; gear optimizer, phase 6,
https://claude.ai/artifact/8gTFh5MAut4Zh41yoU11Df).

The app keeps listening on 127.0.0.1 only. Tailscale Serve, on this PC, passes requests from the owner's own
devices on to it as https://<pc>.<tailnet>.ts.net:<port>, and puts who asks in `Tailscale-User-Login` (it removes
that header from the request itself first, so it can't be made up from outside). `server.py` answers such a request
only for that name and that login, and only for what the phone page needs (`GET`, `POST`): never the rest of the
API, which can start programs and read files.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

GET = {"/", "/remote.webmanifest", "/icon-192.png", "/icon-512.png", "/api/shop/status", "/api/fleet/status",
       "/api/fleet/heroes", "/shared.js", "/api/optimize/heroes", "/api/gamedata/heroes"}
ICONS = re.compile(r"/icons/(banner|hero|set)/[\w.%-]+\.png")  # game pictures, from fixed addresses
POST = {f"/api/{run}/{what}" for run in ("shop", "fleet") for what in ("start", "stop", "resume")}
POST |= {"/api/optimize", "/api/optimize/cancel", "/api/optimize/use", "/api/optimize/plan", "/api/optimize/several", "/api/hero-setup"}
# What /api/optimize/plan takes of /api/settings: changes to the plan, never the settings.
PLAN = {"rank", "setup", "saveBuild", "addHero", "removeHero", "move", "keeps"}


def allowed(settings: dict, headers, method: str, path: str) -> bool:
    """A request that came through Tailscale, from the owner, for something the phone page uses."""
    cfg = settings.get("remote")
    return (bool(cfg) and headers.get("Host", "").lower() == cfg["host"]
            and headers.get("Tailscale-User-Login") == cfg["login"]
            and (path in {"GET": GET, "POST": POST}.get(method, ()) or method == "GET" and bool(ICONS.fullmatch(path))))


def _tailscale(*args: str, timeout: float = 20) -> str:
    exe = shutil.which("tailscale") or str(Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                                           / "Tailscale" / "tailscale.exe")
    try:
        done = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out, ok = done.stdout, done.returncode == 0
    except FileNotFoundError:
        raise RuntimeError("Tailscale isn't installed on this PC. Get it at https://tailscale.com/download and sign "
                           "in, on the PC and on your phone, then try again.") from None
    except subprocess.TimeoutExpired as e:  # `serve` waits until the owner allowed it on Tailscale's website
        out, ok = e.stdout or b"", False
    except OSError as e:
        raise RuntimeError(f"Tailscale couldn't be started: {e}") from e
    text = out.decode("utf-8", "replace").strip()
    if ok:
        return text
    if consent := re.search(r"https://login\.tailscale\.com/\S+", text):
        raise RuntimeError(f"Tailscale asks for your OK once: open {consent[0]} and allow it, then try again.")
    raise RuntimeError(f"Tailscale didn't do that: {text[-300:] or 'no answer'}")


def turn_on(port: int) -> dict:
    """Let the owner's devices reach the app through Tailscale Serve, which remembers it after a restart.
    Returns the `remote` setting: the name they reach it at and whose devices may."""
    try:
        status = json.loads(_tailscale("status", "--json"))
        if status.get("BackendState") != "Running":
            raise RuntimeError("Tailscale isn't connected on this PC. Open Tailscale, sign in, then try again.")
        me = status["Self"]
        name, login = me["DNSName"].rstrip(".").lower(), status["User"][str(me["UserID"])]["LoginName"]
    except (ValueError, KeyError, TypeError) as e:
        raise RuntimeError(f"Tailscale's status couldn't be read ({e!r}).") from e
    if me.get("Tags") or not name or not login:  # a tagged PC belongs to nobody: no login to check against
        raise RuntimeError("This PC has no owner or name in Tailscale. Sign in to Tailscale with your own account.")
    _tailscale("serve", "--bg", f"--https={port}", f"http://127.0.0.1:{port}")
    return {"host": f"{name}:{port}", "login": login}


def turn_off(port: int) -> None:
    _tailscale("serve", f"--https={port}", "off")
