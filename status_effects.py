"""Projectile status definitions and runtime state.

Add entries like ``{"id": "burn", "chance_percent": 50,
"duration_percent": 150, "stacks": 2}`` to a projectile's ``statuses`` list.
Each entry rolls independently; omitted settings default to 100%, 100%, and one
stack. Plain status IDs also use these defaults. Jumping abilities accept the
same settings for each status they spread, with an independent roll per target.
Definitions in status_effects.json provide the base duration, tick interval,
tick damage, stack limit, alignment and overlay sprite. Reapplication adds
stacks up to the limit and keeps the longer of the remaining and newly applied
durations, without resetting the tick interval. Lasting uses that duration for
its next timer. Tick damage scales with stacks.

Stats are percentage modifiers to hp (maximum health), speed, damage, or xp_drop.
Each stack multiplies the already modified stat by its percentage; multiple
modifiers also multiply together. Active modifiers last for the whole status;
tick modifiers start at each tick and last for their configured duration.
Health is clamped to its modified maximum; zero maximum health kills the enemy.
Zero XP drops produce no orb, while negative drops subtract XP when collected.

Jumping spreads every status to the nearest configured number of
enemies in range every configured number of ticks. Confusion tracks a fixed
player-position snapshot with random per-axis offsets, refreshed at its configured
tick interval. Lasting removes one stack and restarts the duration at expiry.
"""

import json
import math
import random
from pathlib import Path


STATUS_FILE = Path(__file__).resolve().parent / "status_effects.json"
STATS = ("hp", "speed", "damage", "xp_drop")


def _number(value, minimum=None, positive=False):
    return (type(value) in (int, float) and math.isfinite(value)
            and (minimum is None or value >= minimum) and (not positive or value > 0))


def application_settings(data):
    chance = data.get("chance_percent", 100)
    duration = data.get("duration_percent", 100)
    stacks = data.get("stacks", 1)
    if (not _number(chance, minimum=0) or chance > 100
            or not _number(duration, positive=True)
            or type(stacks) is not int or stacks < 1):
        raise ValueError("Invalid status application chance, duration or stacks")
    return chance, duration, stacks


def parse_status_application(entry):
    if isinstance(entry, str):
        return entry, (100, 100, 1)
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
        raise ValueError("Status application must have an ID")
    return entry["id"], application_settings(entry)


def load_status_effects(path=STATUS_FILE):
    with path.open(encoding="utf-8") as file:
        definitions = json.load(file)
    if not isinstance(definitions, list):
        raise ValueError("status_effects.json must contain a list")
    result = {}
    for definition in definitions:
        if not isinstance(definition, dict):
            raise ValueError("Invalid status definition")
        status_id = definition.get("id")
        if not isinstance(status_id, str) or not status_id.isidentifier() or status_id in result:
            raise ValueError(f"Invalid or duplicate status ID: {status_id!r}")
        if (not isinstance(definition.get("name"), str) or not definition["name"]
                or definition.get("alignment") not in ("positive", "negative")
                or not _number(definition.get("duration_seconds"), positive=True)
                or not _number(definition.get("tick_seconds"), positive=True)
                or not _number(definition.get("damage_per_tick"), minimum=0)
                or type(definition.get("max_stacks")) is not int or definition["max_stacks"] < 1):
            raise ValueError(f"{status_id}: invalid status properties")
        overlay = definition.get("overlay")
        if (not isinstance(overlay, dict)
                or any(not isinstance(overlay.get(key), str) or not overlay[key]
                       for key in ("set", "sprite"))):
            raise ValueError(f"{status_id}: invalid overlay")
        modifiers = definition.get("stats")
        if not isinstance(modifiers, list):
            raise ValueError(f"{status_id}: stats must be a list")
        for modifier in modifiers:
            if (not isinstance(modifier, dict) or modifier.get("stat") not in STATS
                    or not _number(modifier.get("percent"))
                    or modifier.get("when") not in ("active", "tick")
                    or (modifier["when"] == "tick"
                        and not _number(modifier.get("duration_seconds"), positive=True))):
                raise ValueError(f"{status_id}: invalid stat modifier")
        abilities = definition.get("abilities")
        if not isinstance(abilities, list):
            raise ValueError(f"{status_id}: abilities must be a list")
        seen = set()
        for ability in abilities:
            if not isinstance(ability, dict) or ability.get("type") not in ("jumping", "confusion", "lasting"):
                raise ValueError(f"{status_id}: invalid ability")
            kind = ability["type"]
            if kind in seen:
                raise ValueError(f"{status_id}: duplicate {kind} ability")
            seen.add(kind)
            if kind in ("jumping", "confusion") and (
                    type(ability.get("every_ticks")) is not int or ability["every_ticks"] < 1):
                raise ValueError(f"{status_id}: every_ticks must be a positive integer")
            if kind == "jumping" and (
                    type(ability.get("targets")) is not int or ability["targets"] < 1
                    or not _number(ability.get("range"), positive=True)):
                raise ValueError(f"{status_id}: invalid jumping settings")
            if kind == "jumping":
                try:
                    application_settings(ability)
                except ValueError as exc:
                    raise ValueError(f"{status_id}: invalid jumping application") from exc
            if kind == "confusion" and not _number(ability.get("offset_range"), minimum=0):
                raise ValueError(f"{status_id}: invalid confusion offset_range")
        result[status_id] = definition
    return result


class ActiveStatus:
    def __init__(self, definition, duration, stacks):
        self.definition = definition
        self.stacks = min(stacks, definition["max_stacks"])
        self.duration = duration
        self.remaining = duration
        self.until_tick = definition["tick_seconds"]
        self.ticks = 0
        self.modifier_remaining = [0.0] * len(definition["stats"])
        self.target = None

    def refresh(self, duration, stacks):
        self.stacks = min(self.stacks + stacks, self.definition["max_stacks"])
        self.duration = max(self.remaining, duration)
        self.remaining = self.duration

    def ability(self, kind):
        return next((ability for ability in self.definition["abilities"] if ability["type"] == kind), None)

    def stat_multiplier(self, stat):
        return math.prod((modifier["percent"] / 100) ** self.stacks
                         for index, modifier in enumerate(self.definition["stats"])
                         if modifier["stat"] == stat
                         and (modifier["when"] == "active" or self.modifier_remaining[index] > 0))

    def advance(self, elapsed):
        """Return the number of ticks due, preserving fractional frame time."""
        active_elapsed = min(elapsed, max(0.0, self.remaining))
        self.remaining -= elapsed
        self.until_tick -= active_elapsed
        self.modifier_remaining = [
            remaining - elapsed if remaining - elapsed > modifier.get("duration_seconds", 0) * 1e-9 else 0.0
            for remaining, modifier in zip(self.modifier_remaining, self.definition["stats"])
        ]
        due = 0
        while self.until_tick <= self.definition["tick_seconds"] * 1e-9:
            self.until_tick += self.definition["tick_seconds"]
            self.ticks += 1
            due += 1
            for index, modifier in enumerate(self.definition["stats"]):
                if modifier["when"] == "tick":
                    self.modifier_remaining[index] = modifier["duration_seconds"]
        return due


def apply_status(enemy, definition, chance_percent=100, duration_percent=100, stacks=1):
    application_settings({"chance_percent": chance_percent, "duration_percent": duration_percent, "stacks": stacks})
    if chance_percent == 0 or (chance_percent < 100 and random.random() >= chance_percent / 100):
        return False
    duration = definition["duration_seconds"] * (duration_percent / 100)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"{definition['id']}: invalid applied status duration")
    status_id = definition["id"]
    if status_id in enemy.statuses:
        enemy.statuses[status_id].refresh(duration, stacks)
    else:
        enemy.statuses[status_id] = ActiveStatus(definition, duration, stacks)
    return True


def stat_multiplier(enemy, stat):
    return math.prod(status.stat_multiplier(stat) for status in enemy.statuses.values())
