"""Names used in Fribbels' save files, and readable labels for them."""

from __future__ import annotations

GEAR_SLOTS = ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"]

SET_NAMES = [
    "SpeedSet", "AttackSet", "HealthSet", "DefenseSet", "CriticalSet", "HitSet", "DestructionSet",
    "LifestealSet", "CounterSet", "ResistSet", "UnitySet", "RageSet", "ImmunitySet", "PenetrationSet",
    "RevengeSet", "InjurySet", "ProtectionSet", "TorrentSet", "ReversalSet", "RiposteSet", "WarfareSet",
    "PursuitSet", "WeakeningSet", "FervorSet",
]

SUBSTAT_TYPES = [
    "AttackPercent", "Attack", "HealthPercent", "Health", "DefensePercent", "Defense",
    "Speed", "CriticalHitChancePercent", "CriticalHitDamagePercent",
    "EffectivenessPercent", "EffectResistancePercent",
]

STAT_LABELS = {
    "Attack": "Attack",
    "AttackPercent": "Attack %",
    "Defense": "Defense",
    "DefensePercent": "Defense %",
    "Health": "Health",
    "HealthPercent": "Health %",
    "Speed": "Speed",
    "CriticalHitChancePercent": "Crit Chance %",
    "CriticalHitDamagePercent": "Crit Damage %",
    "EffectivenessPercent": "Effectiveness %",
    "EffectResistancePercent": "Effect Resistance %",
    "DualAttackChancePercent": "Dual Attack %",
}

# Stat keys in the raw in-game "op" arrays (same table as Fribbels' scanner.js / locator.js).
OP_STAT_TO_TYPE = {
    "att_rate": "AttackPercent",
    "max_hp_rate": "HealthPercent",
    "def_rate": "DefensePercent",
    "att": "Attack",
    "max_hp": "Health",
    "def": "Defense",
    "speed": "Speed",
    "res": "EffectResistancePercent",
    "cri": "CriticalHitChancePercent",
    "cri_dmg": "CriticalHitDamagePercent",
    "acc": "EffectivenessPercent",
    "coop": "DualAttackChancePercent",
}

# Reforging level 85 gear to 90: the new main stat, and what each substat gains by its number of rolls.
REFORGED_MAIN = {
    "Attack": 525, "Health": 2835, "Defense": 310, "Speed": 45, "CriticalHitChancePercent": 60,
    "CriticalHitDamagePercent": 70, "AttackPercent": 65, "HealthPercent": 65, "DefensePercent": 65,
    "EffectivenessPercent": 65, "EffectResistancePercent": 65,
}
_PERCENT_GAIN = (0, 1, 3, 4, 5, 7, 8)
REFORGE_GAIN = {
    "Attack": (0, 11, 22, 33, 44, 55, 66), "Health": (0, 56, 112, 168, 224, 280, 336),
    "Defense": (0, 9, 18, 27, 36, 45, 54), "Speed": (0, 0, 1, 2, 3, 4, 4),
    "CriticalHitChancePercent": (0, 1, 2, 3, 4, 5, 6), "CriticalHitDamagePercent": (0, 1, 2, 3, 4, 6, 7),
    "AttackPercent": _PERCENT_GAIN, "HealthPercent": _PERCENT_GAIN, "DefensePercent": _PERCENT_GAIN,
    "EffectivenessPercent": _PERCENT_GAIN, "EffectResistancePercent": _PERCENT_GAIN,
}

# Substats the game never puts on a slot (the main stat and the item's other substats are out as well).
NEVER_ON = {"Weapon": ("Defense", "DefensePercent"), "Armor": ("Attack", "AttackPercent")}


def stat_label(stat_type: str) -> str:
    return STAT_LABELS.get(stat_type, stat_type)


def set_label(set_name: str | None) -> str:
    if not set_name:
        return "Unknown set"
    return set_name[:-3] if set_name.endswith("Set") else set_name


def format_stat(stat_type: str, value) -> str:
    if value is None:
        value = 0
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    suffix = "%" if stat_type.endswith("Percent") else ""
    return f"{stat_label(stat_type).replace(' %', '')} {value}{suffix}"
