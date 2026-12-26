import json

import pytest

import sample_scan
from e7ge import appdata, scanner
from e7ge.overview import build_overview
from e7ge.save import parse_save
from e7ge.scanner.convert import convert_item, convert_response


def _scan(save_dict, **kw):
    result = convert_response(sample_scan.response_for(save_dict, **kw))
    return scanner.save_scan(result, "test")


def _hero(ov, display):
    return next(h for h in ov["heroes"] if h["displayName"] == display)


def _slot(hero, slot):
    return next(s for s in hero["slots"] if s["slot"] == slot)


def test_convert_item_matches_fribbels_conversion():
    raw = {"id": 42, "p": 1001, "f": "set_cri", "g": 5, "type": "neck", "mainStatValue": 0.65, "level": 88,
           "op": [["cri_dmg", 0.65], ["speed", 4], ["cri", 0.05], ["cri", 0.04], ["att_rate", 0.07],
                  ["max_hp", 180], ["speed", 2, "u"], ["att_rate", 0.03, "c"]]}
    item = convert_item(raw)
    assert item["gear"] == "Necklace" and item["set"] == "CriticalSet" and item["rank"] == "Epic"
    assert item["main"] == {"type": "CriticalHitDamagePercent", "value": 65}
    subs = {s["type"]: s for s in item["substats"]}
    assert subs["Speed"]["value"] == 6 and subs["Speed"]["rolls"] == 1  # 'u' adds value, not a roll
    assert subs["CriticalHitChancePercent"]["value"] == 9 and subs["CriticalHitChancePercent"]["rolls"] == 2
    assert subs["AttackPercent"]["value"] == 10 and subs["AttackPercent"].get("modified") is True
    assert item["enhance"] == 9  # (min(7 sub lines, 9) - 4 for Epic) * 3, as in Fribbels
    assert item["ingameId"] == "42" and item["ingameEquippedId"] == "1001"


def test_level_and_main_stat_the_decoder_leaves_out_are_worked_out():
    """Henwei, 2026-12-26: gear too new for the decoder came in as level 0 with a main stat of 0."""
    def convert(kind, base, *more):
        item = convert_item({"id": 1, "f": "set_counter", "g": 5, "type": "weapon", "op": [[kind, base], *more]})
        return item["level"], item["main"]["value"]

    assert convert("att", 103) == (88, 515) and convert("att", 100) == (85, 500)
    assert convert("max_hp", 553) == (88, 2765) and convert("def", 62) == (88, 310)
    assert convert("att_rate", 0.13) == (88, 65) and convert("cri", 0.11) == (85, 55)
    assert convert("speed", 9) == (88, 45) and convert("speed", 8) == (85, 40)
    assert convert("att", 105, ["speed", 4], ["speed", 1, "u"]) == (90, 525)  # "u": what reforging added
    assert convert("att", 95) == (0, 475)  # below 85: the main stat is right, the level isn't needed
    assert convert("att", None) == (0, 0)
    known = convert_item({"id": 1, "f": "set_counter", "g": 5, "type": "ring", "level": 78, "mainStatValue": 0.6,
                          "op": [["att_rate", 0.12]]})
    assert known["level"] == 78 and known["main"]["value"] == 60  # what the decoder knows stays


def test_gear_from_code_letter_and_unequipped():
    item = convert_item({"id": 1, "p": 0, "f": "set_speed", "g": 4, "code": "ecb5b_1", "op": [["speed", 40]],
                         "mainStatValue": 40})
    assert item["gear"] == "Boots" and item["ingameEquippedId"] == "" and item["rank"] == "Heroic"


def test_duplicate_heroes_are_all_kept(save_dict):
    result = convert_response(sample_scan.response_for(save_dict))
    akis = [h for h in result["heroes"] if h["name"] == "Aki"]
    assert sorted(h["unitId"] for h in akis) == ["2001", "2002"]
    assert len(result["heroes"]) == 5  # the shorter second unit list adds no copies


def test_scan_drives_current_gear_and_duplicates_are_numbered(save_dict):
    scan = _scan(save_dict, moved={"600": "1001"})  # armor already moved to Ruele in game
    ov = build_overview(parse_save(save_dict), scan, {})
    names = sorted(h["displayName"] for h in ov["heroes"])
    assert "Aki #1" in names and "Aki #2" in names
    assert _hero(ov, "Aki #1")["unitId"] == "2001"  # numbered by in-game ID
    ruele = _hero(ov, "Ruele of Light")
    assert _slot(ruele, "Armor")["status"] == "equipped"
    assert _slot(ruele, "Weapon")["current"]["ingameId"] is not None
    assert _hero(ov, "Bellona")["notScanned"] is True  # optimizer hero you don't own / wasn't scanned


def test_item_missing_from_scan(save_dict):
    scan = scanner.save_scan(convert_response(sample_scan.response_for(save_dict)), "t")
    scan["items"] = [i for i in scan["items"] if i["ingameId"] != "500"]  # sold the helmet
    ruele = _hero(build_overview(parse_save(save_dict), scan, {}), "Ruele of Light")
    assert _slot(ruele, "Helmet")["status"] == "missing"


def _save_with_aki(save_dict):
    # The optimizer knows one Aki; at its last import she wore weapon 1100 on unit 2002.
    save_dict["heroes"].append({"id": "hero-aki", "name": "Aki", "stars": 6, "equipment": {}})
    weapon = dict(save_dict["items"][0], id="uuid-aki-w", ingameId="1100", ingameEquippedId="2002",
                  equippedById="hero-aki", equippedByName="Aki")
    save_dict["items"].append(weapon)
    return save_dict


def test_optimizer_hero_links_to_the_right_duplicate_by_vote(save_dict):
    save_dict = _save_with_aki(save_dict)
    scan = _scan(save_dict)
    ov = build_overview(parse_save(save_dict), scan, {})
    assert _hero(ov, "Aki #2")["heroId"] == "hero-aki"
    assert _hero(ov, "Aki #1")["heroId"] is None
    assert _slot(_hero(ov, "Aki #2"), "Weapon")["status"] == "equipped"


def test_manual_link_and_nickname(save_dict):
    save_dict = _save_with_aki(save_dict)
    scan = _scan(save_dict)
    settings = {"links": {"hero-aki": "2001"}, "nicknames": {"2001": "Aki (speed)"}}
    ov = build_overview(parse_save(save_dict), scan, settings)
    aki = _hero(ov, "Aki (speed)")
    assert aki["heroId"] == "hero-aki" and aki["unitId"] == "2001"
    weapon = _slot(aki, "Weapon")
    assert weapon["status"] == "on_other_hero" and weapon["currentOwner"] == "Aki #2"
    assert _hero(ov, "Aki #2")["heroId"] is None


def test_scan_only_without_optimizer_save(save_dict):
    ov = build_overview(None, _scan(save_dict), {})
    kise = _hero(ov, "Kise")
    assert kise["wearing"] == 6 and kise["hasBuild"] is False and kise["element"] == "ice"


class FakeCapture:
    packets = 3

    def start(self):
        pass

    def stop(self):
        return ["00ff"]

    def error(self):
        return None

    def stop_quietly(self):
        pass


class DyingCapture(FakeCapture):
    """Like scapy when Npcap/libpcap is missing: the sniffing thread dies after start."""

    def error(self):
        return OSError("Cannot set filter: libpcap is not available")

    def stop(self):
        from e7ge.scanner.capture import CaptureError
        raise CaptureError("Capturing stopped with an error: libpcap is not available")


def test_capture_thread_failure_is_reported():
    session = scanner.ScanSession(decoder=FakeDecoder({}), capture_factory=DyingCapture)
    session.start()
    st = session.status()
    assert st["state"] == "error" and "libpcap" in st["message"]


class FakeDecoder:
    def __init__(self, response):
        self.response = response
        self.sent = None

    def decode(self, payloads):
        self.sent = payloads
        return self.response


def test_scan_session_saves_result(save_dict):
    decoder = FakeDecoder(sample_scan.response_for(save_dict))
    session = scanner.ScanSession(decoder=decoder, capture_factory=FakeCapture)
    session.start()
    assert session.status()["state"] == "capturing"
    session.stop(wait=True)
    assert decoder.sent == ["00ff"]
    assert session.status()["state"] == "done"
    assert len(scanner.load_scan()["heroes"]) == 5


def test_scan_session_reports_decoder_failure():
    session = scanner.ScanSession(decoder=FakeDecoder({"status": "ERROR"}), capture_factory=FakeCapture)
    session.start()
    session.stop(wait=True)
    st = session.status()
    assert st["state"] == "error" and "could not read" in st["message"]
    assert scanner.load_scan() is None


def test_a_level_the_scan_lacks_stays_as_the_save_has_it():
    from e7ge.plan import current_gear
    from e7ge.save import parse_save

    save = parse_save({"items": [{"id": "a", "ingameId": "1", "gear": "Ring", "level": 78, "enhance": 12}]})
    item = current_gear(save, {"items": [{"id": "1", "ingameId": "1", "gear": "Ring", "level": 0, "enhance": 15}]})[0].items[0]
    assert (item.level, item.enhance) == (78, 15)


def test_import_fribbels_gear_txt(save_dict):
    items = [dict(i) for i in save_dict["items"] if i.get("ingameId")]
    data = {"items": items, "heroes": [{"id": "2001", "name": "Aki", "stars": 5, "awaken": 3},
                                       {"id": "2002", "name": "Aki", "stars": 6, "awaken": 6}]}
    scan = scanner.import_fribbels_export(json.loads(json.dumps(data)))
    assert len(scan["heroes"]) == 2
    with pytest.raises(ValueError):
        scanner.import_fribbels_export({"items": []})


def test_settings_round_trip():
    s = appdata.load_settings()
    s["nicknames"]["1"] = "x"
    appdata.save_settings(s)
    assert appdata.load_settings()["nicknames"] == {"1": "x"}


def test_an_unlevelled_copy_is_never_linked_nor_equipped(save_dict):
    """The user (2026-12-06): of two Belians one was never levelled (plain stars, Lv. Max/50): skip it.
    5 or 6 coloured stars are fine."""
    from e7ge.overview import unlevelled
    from e7ge.reader.navigate import heroes_to_change
    assert unlevelled({"stars": 5, "awaken": None}) and unlevelled({"stars": 4, "awaken": 0})
    assert not unlevelled({"stars": 6, "awaken": None}) and not unlevelled({"stars": 5, "awaken": 5})
    assert not unlevelled({"stars": None, "awaken": None})
    save_dict["heroes"].append({"id": "hero-aki", "name": "Aki", "stars": 6, "equipment": {}})  # no votes
    units = [u for u in sample_scan.UNITS if u["id"] != 2001] + [{"id": 2001, "name": "Aki", "g": 5, "z": None}]
    ov = build_overview(parse_save(save_dict), _scan(save_dict, units=units), {})
    assert _hero(ov, "Aki #2")["heroId"] == "hero-aki" and not _hero(ov, "Aki #2")["spare"]
    assert _hero(ov, "Aki #1")["heroId"] is None and _hero(ov, "Aki #1")["spare"]
    linked = build_overview(parse_save(save_dict), _scan(save_dict, units=units), {"links": {"hero-aki": "2001"}})
    assert _hero(linked, "Aki #1")["heroId"] == "hero-aki" and not _hero(linked, "Aki #1")["spare"]  # linked by hand
    ov = build_overview(parse_save(save_dict), _scan(save_dict), {})  # awakened 3 times: both count, no votes
    assert _hero(ov, "Aki #1")["heroId"] is None and _hero(ov, "Aki #2")["heroId"] is None
    six = [{"status": "in_inventory"}] * 6
    assert heroes_to_change([{"key": "a", "unitId": "1", "slots": six, "spare": True},
                             {"key": "b", "unitId": "2", "slots": six}]) == [{"key": "b", "unitId": "2", "slots": six}]
