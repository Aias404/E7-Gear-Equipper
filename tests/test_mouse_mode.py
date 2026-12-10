"""The normal / animated mouse toggle (settings chibi.on) and which figure an animated run shows."""

import json
import shutil

from e7ge import appdata
from e7ge.chibi import helper, pack
from test_server import _get, _post, server  # noqa: F401  (the server fixture)


def _install(name="Lone Wolf (test)", ident="lone-wolf-test"):
    folder = pack.packs_dir() / ident
    shutil.copytree(pack.PLACEHOLDER, folder)
    info = json.loads((folder / "pack.json").read_text())
    info["name"] = name
    (folder / "pack.json").write_text(json.dumps(info))
    return folder


def test_the_figure_is_the_chosen_pack_or_the_built_in_one_with_the_reason():
    builtin = pack.available()[0]["name"]
    assert helper.figure({}) == {"name": builtin, "builtin": True, "problem": None}
    assert helper.figure({"chibi": {"pack": "gone"}}) == {"name": builtin, "builtin": True, "problem": 'The chibi pack "gone" isn\'t installed.'}
    folder = _install()
    assert helper.figure({"chibi": {"on": True, "pack": "lone-wolf-test"}}) == {"name": "Lone Wolf (test)", "builtin": False, "problem": None}
    (folder / "pack.json").write_text("{")
    got = helper.figure({"chibi": {"pack": "lone-wolf-test"}})
    assert got["name"] == builtin and got["builtin"] and "can't be used" in got["problem"]


def test_the_toggle_switches_runs_between_the_normal_mouse_and_the_animated_one(server):  # noqa: F811
    base, _ = server
    ov = json.loads(_get(base + "/api/overview")[1])
    assert ov["chibi"]["on"] is False and ov["chibiFigure"]["problem"] is None
    settings = appdata.load_settings()
    settings["chibi"] = {"pack": "peira", "size": 1.5}
    appdata.save_settings(settings)
    ov = _post(base, "/api/settings", {"chibi": {"on": True}})
    # only `on` changes: the chosen pack and size stay
    assert ov["chibi"]["on"] is True and ov["chibi"]["pack"] == "peira" and ov["chibi"]["size"] == 1.5
    assert "isn't installed" in ov["chibiFigure"]["problem"]
    assert isinstance(helper.from_settings(appdata.load_settings()), helper.RunHelper)
    ov = _post(base, "/api/settings", {"chibi": {"on": False}})
    assert ov["chibi"]["on"] is False and ov["chibi"]["pack"] == "peira"
    assert helper.from_settings(appdata.load_settings()) is None


def test_the_page_has_the_toggle_on_settings_the_hero_page_and_the_several_heroes_page(server):  # noqa: F811
    base, _ = server
    js = _get(base + "/app.js")[1].decode()
    assert js.count("mouseToggle()") >= 3 and "data-mouse" in js and "chibi: { on: animated }" in js
