import json

from e7ge import gamedata

URL = gamedata.RAW_BASE + "data/cachedimages/c9999_s.png"


def _fake(monkeypatch, versions):
    calls = []

    def download(url, timeout=20):
        calls.append(url)
        return json.dumps(versions[min(len(calls), len(versions)) - 1]).encode()
    monkeypatch.setattr(gamedata, "_download", download)
    monkeypatch.setattr(gamedata, "_heroes", None)
    monkeypatch.setattr(gamedata, "_heroes_loaded_at", 0.0)
    monkeypatch.setattr(gamedata, "_last_forced", 0.0)
    return calls


def test_new_hero_downloads_hero_data_again(monkeypatch):
    old = {"Aki": {"code": "c1", "attribute": "fire", "role": "warrior", "rarity": 5, "assets": {"icon": ""}}}
    new = dict(old, **{"New Hero": {"code": "c9999", "attribute": "ice", "role": "mage", "rarity": 5,
                                    "assets": {"icon": URL}}})
    calls = _fake(monkeypatch, [old, new])
    assert gamedata.lookup("Aki")["code"] == "c1"
    assert len(calls) == 1
    info = gamedata.lookup("New Hero")
    assert info["code"] == "c9999" and info["icon"] == URL
    assert len(calls) == 2
    assert gamedata.icon_url("hero", "c9999") == URL


def test_unknown_hero_retries_at_most_once_an_hour(monkeypatch):
    calls = _fake(monkeypatch, [{}])
    assert gamedata.lookup("Nobody") == {}
    assert gamedata.lookup("Nobody") == {}
    assert len(calls) == 2  # the first load, then one forced retry


def test_artifact_data_is_asked_for_once_when_offline(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("fresh_gamedata", gamedata.__file__)  # conftest replaced the real one
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    calls = []

    def offline(url, timeout=20):
        calls.append(url)
        raise OSError("offline")
    monkeypatch.setattr(fresh, "_download", offline)
    assert fresh.artifact_data() == {} == fresh.artifact_data() and len(calls) == 1


def test_only_skills_that_deal_damage_are_kept_for_the_optimizer():
    heal = {"hitTypes": [], "options": [{"name": "S2 heal", "pow": 0, "rate": 0, "selfHpScaling": .2}]}
    hero = {"calculatedStatus": {"a": 1}, "skills": {"S1": {"pow": 1, "rate": .9}, "S2": heal, "S3": {"pow": 1, "rate": 0}}}
    assert gamedata._summary(hero)["status"] == {"a": 1, "skills": {"s1": {"pow": 1, "rate": .9}}}
    assert gamedata._summary({"calculatedStatus": {"a": 1}})["status"] == {"a": 1, "skills": {}}
    assert gamedata._summary({})["status"] is None


def test_aether_and_an_element_the_app_does_not_know_yet():
    """Psyche (2026-12-10) brought the game's sixth element."""
    assert gamedata._summary({"attribute": "aether"})["element"] == "aether"
    assert gamedata.icon_url("element", "aether").endswith("/cm_icon_proaether.png")
    assert gamedata._summary({"attribute": "void"})["element"] is None and gamedata.icon_url("element", "void") is None
