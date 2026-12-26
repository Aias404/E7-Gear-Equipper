"""Development only: checks the optimizer against a real Fribbels save. Reads the save, changes nothing, and
prints hero names and numbers, never gear.

    py -3.15 tools/optimizer_check.py [autosave.json] [seconds per search]

1. Reforge prediction: our numbers against the `reforgedStats` Fribbels saved on every item.
2. Hero setups: artifact, imprint and exclusive equipment added up, against what Fribbels saved on the hero.
3. Stats: every hero with six planned items, against the stats Fribbels saved on the hero.
4. Modifications: the substats modified in game, against the most our table says a gem gives.
5. Speed: every search saved in Fribbels, run by our own engine.
"""

import math
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from e7ge import gamedata, optimizer as opt, save as saves, setups  # noqa: E402


def reforge(save):
    wrong = checked = 0
    for item in save.items:
        his = item.raw.get("reforgedStats")
        if not his or (opt.reforgeable(item) and item.enhance < 15):  # we only reforge gear at +15, he predicts all
            continue
        want = Counter({k: his.get(k) or 0 for k in opt.STAT_OF})
        want[his["mainType"]] += his["mainValue"]
        checked += 1
        wrong += +want != +Counter(opt.item_stats(item))
    print(f"Reforge prediction: {checked - wrong} of {checked} items the same")


def _same(field, a, b):
    """His numbers are 32-bit, and an empty one is 0."""
    if field in ("artifactName", "artifactLevel", "imprintNumber", "eeNumber"):
        return setups._text(a) == setups._text(b)
    return math.isclose(setups._number(a) or 0, setups._number(b) or 0, rel_tol=1e-5, abs_tol=1e-5)


def hero_setups(save):
    artifacts, same, checked = gamedata.artifact_data(), 0, 0
    for hero in save.heroes:
        info = gamedata.lookup(hero.name)
        now = setups.describe(hero.raw, info, artifacts)
        if not info or all(now[k] is None for k in ("artifact", "imprint", "ee")):
            continue
        checked += 1
        try:
            ours = setups.make_setup(hero.raw, info, artifacts, now)
        except ValueError as e:
            print(f"  {hero.name}: {e}")
            continue
        off = {k: (v, hero.raw.get(k)) for k, v in ours.items() if not _same(k, hero.raw.get(k), v)}
        same += not off
        if off:
            print(f"  {hero.name}: (ours, Fribbels) {off}")
    print(f"Hero setups: {same} of {checked} the same")


def stats(save, status):
    items = {i.id: i for i in save.items}
    same = near = checked = 0
    for hero in save.heroes:
        worn = [items.get(i.get("id")) for i in hero.equipment.values()]
        if len(worn) < 6 or None in worn or hero.name not in status:
            continue
        checked += 1
        unit = opt.Unit(status[hero.name], hero.raw)
        off = []
        for after in (True, False):  # the save doesn't say whether the stats count reforges
            ours = opt.build_stats(unit, worn, after)
            off.append({n: (ours[n], hero.raw[n]) for n in opt.STATS + opt.RATINGS if hero.raw.get(n, ours[n]) != ours[n]})
        off = min(off, key=len)
        same += not off
        near += bool(off) and all(abs(a - b) <= 1 for a, b in off.values())
        if any(abs(a - b) > 1 for a, b in off.values()):
            print(f"  {hero.name}, {dict(Counter(i.set for i in worn))}: (ours, Fribbels) {off}")
    print(f"Stats: {same} of {checked} heroes the same, {near} more within 1 (rounding)")


def modifications(save):
    over = checked = 0
    for item in save.items:
        for sub in item.raw.get("substats") or []:
            if sub.get("modified") and sub.get("type") in opt.GEM and (rolls := opt._rolls(sub)) <= 5:
                most = opt.GEM[sub["type"]][rolls - 1][1] + (opt.REFORGE_GAIN[sub["type"]][rolls] if item.level == 90 else 0)
                checked += 1
                if sub["value"] > most:
                    over += 1
                    print(f"  level {item.level}, {sub['type']}, rolls {sub.get('rolls')}: {sub['value']}, our table's highest {most}")
    print(f"Modified substats: {checked - over} of {checked} within our table")


def speed(save, status, seconds):
    took, stopped, combinations = [], 0, 0
    for hero in save.heroes:
        asked = hero.raw.get("optimizationRequest")
        if not asked or hero.name not in status:
            continue
        req = opt.Request.from_fribbels(asked)
        start = time.perf_counter()
        found = opt.search(save, hero.id, status[hero.name], req, seconds=seconds)
        took.append(time.perf_counter() - start)
        stopped += not found.complete
        combinations += math.prod(found.candidates.values())
        if took[-1] > 2 or not found.complete:
            print(f"  {took[-1]:.1f} s, {'done' if found.complete else 'STOPPED'}: {hero.name}, {req.sets}, {req.limits}, "
                  f"top {req.top}%, {len(found.builds)} builds, items {list(found.candidates.values())}")
    took.sort()
    if took:
        print(f"Searches: {len(took)}, {stopped} stopped after {seconds:g} s, {sum(t < 1 for t in took)} under 1 s, "
              f"median {took[len(took) // 2]:.2f} s, 9 of 10 within {took[int(len(took) * .9)]:.2f} s, longest {took[-1]:.2f} s")
        print(f"{combinations:.2e} combinations in {sum(took):.1f} s = {combinations / sum(took):.1e} a second")


def main():
    save = saves.load_save(sys.argv[1] if len(sys.argv) > 1 else saves.default_save_path())
    print(f"{len(save.heroes)} heroes, {len(save.items)} items, "
          f"{'compiled inner loop' if opt.native() else 'numpy only (python packaging/native.py compiles the fast one)'}")
    status = {n: h["status"] for n, h in gamedata.hero_data().items() if h.get("status")}
    reforge(save)
    hero_setups(save)
    stats(save, status)
    modifications(save)
    speed(save, status, float(sys.argv[2]) if len(sys.argv) > 2 else 5)


if __name__ == "__main__":
    main()
