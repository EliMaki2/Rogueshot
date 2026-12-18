import math
import random
import json
import operator
from collections import deque
from functools import lru_cache
from itertools import chain
from pathlib import Path

import pygame

import Pyscreen
from assets.sprite_sets import load_set
from main_menu import MainMenu
from Pyscreen import Sprite, Window, Vector, windows, create_sprite
from save_data import SaveData, bindings_valid, is_exclusive
from status_effects import (application_settings, apply_status, load_status_effects,
                            parse_status_application, stat_multiplier)

FPS = 60
RELOAD_DELAY_FRAMES = FPS // 10
TOP_INSET = 34  # keeps the HUD clear of the window's top bar
MAX_ENEMIES = 220
SPAWN_MARGIN = 40
ORB_MERGE_DISTANCE = 48
ORB_LIFETIME = 60 * FPS
ENEMY_REPEL = 0.08  # velocity pushed apart per pixel of overlap
BURST_BOOST = 1.5  # extra acceleration multiplier when starting to move
BURST_FRAMES = 12  # how quickly the burst fades while moving
MAX_WEAPONS = 6
MAX_ABILITIES = 3
MAX_PARTICLES = 3000
DEFAULT_BINDINGS = (
    ("move_up", "Move up", pygame.K_w),
    ("move_down", "Move down", pygame.K_s),
    ("move_left", "Move left", pygame.K_a),
    ("move_right", "Move right", pygame.K_d),
    ("aim_up", "Fire up", pygame.K_UP),
    ("aim_down", "Fire down", pygame.K_DOWN),
    ("aim_left", "Fire left", pygame.K_LEFT),
    ("aim_right", "Fire right", pygame.K_RIGHT),
    ("ability_1", "Ability slot 1", pygame.K_SPACE),
    ("ability_2", "Ability slot 2", pygame.K_LSHIFT),
    ("ability_3", "Ability slot 3", pygame.K_RSHIFT),
    ("choice_1", "Choose option 1", pygame.K_1),
    ("choice_2", "Choose option 2", pygame.K_2),
    ("choice_3", "Choose option 3", pygame.K_3),
    ("select", "Menu select", pygame.K_RETURN),
    ("pause", "Pause / resume", pygame.K_ESCAPE),
    ("restart", "Restart after death", pygame.K_r),
    ("fps", "Toggle FPS display", pygame.K_TAB),
)
DATA_DIR = Path(__file__).resolve().parent


def clone_sprite(template, costume=0):
    return Sprite(template.costumes[costume], 0, 0, hitboxes=template._original_hitboxes, cache_scaled=True)


@lru_cache(maxsize=256)
def tinted_enemy_image(image, color):
    tinted = image.copy()
    tinted.fill((*color, 255), special_flags=pygame.BLEND_RGBA_MULT)
    return tinted


@lru_cache(maxsize=256)
def transformed_static_image(image, size, rotation):
    scaled = pygame.transform.smoothscale(image, size)
    return pygame.transform.rotozoom(scaled, rotation, 1)


@lru_cache(maxsize=256)
def status_overlay_image(image, size):
    overlay = pygame.transform.smoothscale(image, size)
    overlay.set_alpha(128)
    return overlay


def draw_static_sprite(sprite, surface):
    image = transformed_static_image(sprite.image, sprite._scaled_size(), sprite.rotation)
    surface.blit(image, image.get_rect(center=sprite._image_center()))


def segment_rect_hit(start, delta, left, top, right, bottom):
    entry, exit = 0.0, 1.0
    for origin, velocity, low, high in ((start.x, delta.x, left, right),
                                        (start.y, delta.y, top, bottom)):
        if velocity == 0:
            if origin < low or origin > high:
                return None
        else:
            a, b = (low - origin) / velocity, (high - origin) / velocity
            entry, exit = max(entry, min(a, b)), min(exit, max(a, b))
            if entry > exit:
                return None
    return entry


def sprite_hit_time(sprite, center, start, end, radius):
    """Earliest swept circle hit against the sprite's rotated rectangular hitboxes."""
    origin = pygame.Vector2(start.x - center.x, start.y - center.y).rotate(sprite.rotation)
    delta = pygame.Vector2(end.x - start.x, end.y - start.y).rotate(sprite.rotation)
    width, height = sprite._scaled_size()
    image_width, image_height = sprite.image.get_size()
    hits = []
    for box in sprite._original_hitboxes:
        left = box.left * width / image_width - width / 2
        right = box.right * width / image_width - width / 2
        top = box.top * height / image_height - height / 2
        bottom = box.bottom * height / image_height - height / 2
        for bounds in ((left - radius, top, right + radius, bottom),
                       (left, top - radius, right, bottom + radius)):
            hit = segment_rect_hit(origin, delta, *bounds)
            if hit is not None:
                hits.append(hit)
        speed_squared = delta.length_squared()
        for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
            relative = origin - pygame.Vector2(x, y)
            c = relative.length_squared() - radius * radius
            if c <= 0:
                hits.append(0.0)
            elif speed_squared:
                b = relative.dot(delta)
                discriminant = b * b - speed_squared * c
                if discriminant >= 0:
                    hit = (-b - math.sqrt(discriminant)) / speed_squared
                    if 0 <= hit <= 1:
                        hits.append(hit)
    return min(hits) if hits else None


def expanding_ring_hits(start, end, center, start_radius, end_radius, target_radius):
    start = start.subtract(center)
    delta = end.subtract(center).subtract(start)
    radius_delta = end_radius - start_radius
    for time in (0, 1):
        distance = start.add(delta.multiply(time)).magnitude()
        if abs(distance - (start_radius + radius_delta * time)) <= target_radius:
            return True
    # Crossing either edge of the target circle also catches fast movement between frames.
    for offset in (-target_radius, target_radius):
        radius = start_radius + offset
        a = delta.x ** 2 + delta.y ** 2 - radius_delta ** 2
        b = 2 * (start.x * delta.x + start.y * delta.y - radius * radius_delta)
        c = start.x ** 2 + start.y ** 2 - radius ** 2
        if abs(a) < 1e-12:
            roots = () if abs(b) < 1e-12 else (-c / b,)
        else:
            discriminant = b * b - 4 * a * c
            if discriminant < 0:
                continue
            root = math.sqrt(discriminant)
            roots = ((-b - root) / (2 * a), (-b + root) / (2 * a))
        if any(0 <= time <= 1 and radius + radius_delta * time >= 0 for time in roots):
            return True
    return False


class Player:
    def __init__(self):
        self.pos = Vector(0, 0)
        self.radius = 16
        self.max_hp = 100
        self.hp = 100
        self.speed = 4.0
        self.damage = 10
        self.fire_delay = 24  # frames between shots
        self.reload_speed = 100
        self.projectile_speed = 10
        self.projectile_life = 60
        self.pierce = 0
        self.shots = 1
        self.pickup_range = 70
        self.regen = 0.0  # hp per second
        self.invuln = 0
        self.vel = Vector(0, 0)
        self.friction = 0.85
        self.angle = 0.0
        self.move_frames = 0
        self.luck = 0.0
        self.weapons = []
        self.abilities = [None] * MAX_ABILITIES
        self.level = 1
        self.xp = 0
        self.sprite = create_sprite("player_effects", "player", 0, 0)

    def xp_needed(self):
        return 5 + self.level * 3


class Enemy:
    def __init__(self, pos, hp, speed, damage, sprites, definition=None, radius=14):
        self.pos = pos
        self.hp = hp
        self.max_hp = hp
        self.speed = speed  # top speed
        self.vel = Vector(0, 0)
        self.friction = 0.9
        self.damage = damage
        self.radius = radius
        self.sprites = sprites
        self.rotation = 0.0
        self.definition = definition
        self.tier = 0
        self.age = 0
        self.xp_mult = 1.0
        self.statuses = {}
        self.projectile_hit_radius = 0
        for part in ("head", "body"):
            sprite = self.sprites[part]
            width, height = sprite._scaled_size()
            image_width, image_height = sprite.image.get_size()
            offset = self.sprites["body"]._scaled_size()[0] / 2 if part == "head" else 0
            for box in sprite._original_hitboxes:
                for x, y in (box.topleft, box.topright, box.bottomleft, box.bottomright):
                    distance = offset + math.hypot(x * width / image_width - width / 2,
                                                   y * height / image_height - height / 2)
                    self.projectile_hit_radius = max(self.projectile_hit_radius, distance)

    def part_center(self, part):
        distance = self.sprites["body"]._scaled_size()[0] / 2
        if part == "body":
            return self.pos
        if part == "tail":
            distance = -distance
        angle = math.radians(self.rotation)
        return self.pos.add(Vector(distance * math.cos(angle), -distance * math.sin(angle)))

    def projectile_hit(self, start, end, radius):
        reach = self.projectile_hit_radius + radius
        if (self.pos.x < min(start.x, end.x) - reach
                or self.pos.x > max(start.x, end.x) + reach
                or self.pos.y < min(start.y, end.y) - reach
                or self.pos.y > max(start.y, end.y) + reach):
            return None
        hits = []
        for part in ("head", "body"):
            sprite = self.sprites[part]
            sprite.rotation = self.rotation
            time = sprite_hit_time(sprite, self.part_center(part), start, end, radius)
            if time is not None:
                hits.append((time, 0 if part == "head" else 1, part))
        return min(hits) if hits else None


class Projectile:
    def __init__(self, pos, direction, speed, damage, life, pierce, definition, movement, size):
        self.pos = pos
        self.vel = direction.multiply(speed)
        self.damage = damage
        self.life = life
        self.pierce = pierce + definition["pierce"]
        self.definition = definition
        self.movement = movement
        self.size = size
        self.radius = definition["radius"] * size
        self.hit = set()
        self.age = 0
        self.explode_frame = None  # frames since exploding; None while flying


EXPLOSION_FRAMES = FPS // 2


class Particle:
    def __init__(self, kind, pos, vel, lifetime, size):
        self.kind = kind
        self.pos = Vector(pos.x, pos.y)
        self.vel = vel
        self.lifetime = lifetime
        self.age = 0
        self.size = size

    def update(self):
        self.pos = self.pos.add(self.vel)
        self.age += 1
        return self.age < self.lifetime

    def diameter(self):
        progress = self.age / self.lifetime
        if self.kind == "blast":
            return max(1, round(self.size * max(0.05, progress)))
        return max(1, round(self.size * (1 - progress)))

    def position(self):
        return self.pos


class ElectricParticle(Particle):
    def __init__(self, pos, target):
        super().__init__("electric", pos, Vector(0, 0), FPS // 5, 32)
        self.target = target

    def update(self):
        self.age += 1
        return self.age <= self.lifetime

    def diameter(self):
        return self.size

    def position(self):
        return self.pos.add(self.target.pos.subtract(self.pos).multiply(self.age / self.lifetime))


class EnemyExplosion(Particle):
    def __init__(self, pos, radius, damage, frame, ring_ratio):
        super().__init__("blast", pos, Vector(0, 0), EXPLOSION_FRAMES, radius * 2)
        self.damage = damage
        self.born_frame = frame
        self.ring_ratio = ring_ratio
        self.hit_player = False


class Orb:
    def __init__(self, pos, value):
        self.pos = pos
        self.value = value
        self.lifetime = ORB_LIFETIME


class EnemyBuffs:
    def __init__(self):
        self.hp = 1.0
        self.speed = 1.0
        self.damage = 1.0
        self.spawn = 1.0
        self.xp_drop = 1.0


RARITIES = [
    # name, color, roll weight
    ("Common", (205, 127, 50), 80),
    ("Uncommon", (80, 200, 80), 25),
    ("Rare", (70, 130, 255), 4),
    ("Epic", (220, 60, 60), .7),
    ("Legendary", (255, 215, 0), .3),
]

RARITY_INDEX = {rarity[0]: index for index, rarity in enumerate(RARITIES)}

WEAPON_RARITIES = (
    "Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythical", "Arcane",
)
WEAPON_RARITY_INDEX = {rarity: index for index, rarity in enumerate(WEAPON_RARITIES)}
WEAPON_RARITY_COLORS = [rarity[1] for rarity in RARITIES] + [(255, 100, 255), (255, 218, 111)]
WEAPON_FIRST_RARITY_UPGRADES = 3
WEAPON_RARITY_UPGRADE_INCREMENT = 2


def weapon_rarity_threshold(tier):
    return tier * (2 * WEAPON_FIRST_RARITY_UPGRADES +
                   (tier - 1) * WEAPON_RARITY_UPGRADE_INCREMENT) // 2


def load_weapon_data():
    with (DATA_DIR / "weapons.json").open(encoding="utf-8") as file:
        weapons = json.load(file)
    if not isinstance(weapons, list) or len(weapons) < 3:
        raise ValueError("weapons.json must contain at least three weapons")
    with (DATA_DIR / "projectiles.json").open(encoding="utf-8") as file:
        projectile_data = json.load(file)
    if not isinstance(projectile_data, list):
        raise ValueError("projectiles.json must contain a list of projectiles")
    statuses = load_status_effects()
    projectile_catalog = {}
    for definition in projectile_data:
        projectile_id = definition["id"]
        if not isinstance(projectile_id, str) or not projectile_id.isidentifier() or projectile_id in projectile_catalog:
            raise ValueError(f"Invalid or duplicate projectile ID: {projectile_id!r}")
        if definition["radius"] <= 0 or any(definition[key] < 0 for key in ("pierce", "knockback", "splash_radius")):
            raise ValueError(f"Invalid projectile definition: {projectile_id}")
        applications = definition.get("statuses", [])
        if not isinstance(applications, list):
            raise ValueError(f"{projectile_id}: statuses must be a list")
        status_ids = set()
        for application in applications:
            try:
                status_id, _ = parse_status_application(application)
            except ValueError as exc:
                raise ValueError(f"{projectile_id}: invalid status application") from exc
            if status_id not in statuses or status_id in status_ids:
                raise ValueError(f"{projectile_id}: unknown or duplicate status ID {status_id!r}")
            status_ids.add(status_id)
        projectile_catalog[projectile_id] = definition
    ids = set()
    projectiles = {}
    for weapon in weapons:
        weapon_id = weapon["id"]
        if weapon_id in ids or weapon["rarity"] not in RARITY_INDEX:
            raise ValueError(f"Invalid ID or rarity for weapon {weapon_id!r}")
        ids.add(weapon_id)
        if not weapon["projectiles"]:
            raise ValueError(f"Invalid projectiles for weapon {weapon_id!r}")
        for stat in ("damage", "cooldown", "projectile_speed", "projectile_life"):
            if weapon["stats"][stat] <= 0:
                raise ValueError(f"{weapon_id}: {stat} must be positive")
        size = weapon["stats"]["projectile_size"]
        if type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
            raise ValueError(f"{weapon_id}: projectile_size must be a positive number")
        magazine_size = weapon["stats"]["magazine_size"]
        reload_speed = weapon["stats"]["reload_speed"]
        if type(magazine_size) is not int or magazine_size < 1:
            raise ValueError(f"{weapon_id}: magazine_size must be a positive integer")
        if type(reload_speed) not in (int, float) or not math.isfinite(reload_speed) or reload_speed <= 0:
            raise ValueError(f"{weapon_id}: reload_speed must be a positive number of seconds")
        for shot in weapon["projectiles"]:
            if shot["movement"] not in ("straight", "homing") or shot["count"] < 1:
                raise ValueError(f"{weapon_id}: invalid projectile movement or count")
            delay = shot.get("delay_frames", 0)
            if type(delay) is not int or delay < 0:
                raise ValueError(f"{weapon_id}: delay_frames must be a non-negative integer")
            if shot["movement"] == "homing" and (shot["turn_rate_degrees"] <= 0 or shot["seek_range"] <= 0):
                raise ValueError(f"{weapon_id}: homing settings must be positive")
            projectile_id = shot["type"]
            if projectile_id not in projectile_catalog:
                raise ValueError(f"{weapon_id}: unknown projectile type {projectile_id!r}")
            projectiles[projectile_id] = projectile_catalog[projectile_id]
    return weapons, projectiles


MOVEMENT_TYPES = ("chase", "zigzag")
ABILITY_TYPES = ("dash", "regenerate", "explode_on_death")


def load_enemy_data():
    with (DATA_DIR / "enemies.json").open(encoding="utf-8") as file:
        enemies = json.load(file)
    if not isinstance(enemies, list) or not enemies:
        raise ValueError("enemies.json must contain at least one enemy")
    ids = set()
    for enemy in enemies:
        enemy_id = enemy["id"]
        if enemy_id in ids or enemy["rarity"] not in RARITY_INDEX:
            raise ValueError(f"Invalid ID or rarity for enemy {enemy_id!r}")
        ids.add(enemy_id)
        look = enemy["look"]
        color = look.get("color")
        if (not isinstance(color, list) or len(color) != 3
                or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color)):
            raise ValueError(f"{enemy_id}: color must contain three RGB integers from 0 to 255")
        for part in ("head", "body", "tail"):
            sprite = look["sprites"][part]
            if (not sprite["costumes"] or sprite["scale"] <= 0
                    or any(not isinstance(index, int) or index < 0 for index in sprite["costumes"])):
                raise ValueError(f"{enemy_id}: invalid {part} sprite")
        if any(enemy["stats"][stat] <= 0 for stat in ("hp", "speed", "damage", "xp_drop")):
            raise ValueError(f"{enemy_id}: stats must be positive")
        movement = enemy["movement"]
        if movement["type"] not in MOVEMENT_TYPES:
            raise ValueError(f"{enemy_id}: unknown movement {movement['type']!r}")
        if movement["type"] == "zigzag" and (movement["amplitude_degrees"] <= 0 or movement["period_frames"] <= 0):
            raise ValueError(f"{enemy_id}: zigzag settings must be positive")
        for ability in enemy["abilities"]:
            if ability["type"] not in ABILITY_TYPES:
                raise ValueError(f"{enemy_id}: unknown ability {ability['type']!r}")
    return enemies


class EnemyChoice:
    """Level-up card that adds an enemy type to the spawn pool."""

    def __init__(self, definition):
        self.definition = definition
        self.name = definition["name"]
        self.desc = "Adds to spawns: " + definition["description"]
        self.rarity = definition["rarity"]
        self.color = RARITIES[RARITY_INDEX[self.rarity]][1]

    def apply(self, game):
        game.add_enemy_type(self.definition)


class Weapon:
    def __init__(self, definition):
        # own copy of the stats so weapon upgrades never touch the shared data
        self.definition = {**definition, "stats": dict(definition["stats"])}
        self.definition["rarity"] = WEAPON_RARITIES[0]
        self.definition["stats"].setdefault("multishot", 0)
        self.base_magazine_size = self.definition["stats"]["magazine_size"]
        self.upgrade_count = 0
        self.cooldown = 0.0
        self.cooldown_total = 1.0
        self.pending_shots = []
        self.ammo = self.definition["stats"]["magazine_size"]
        self.reload_elapsed = None

    def record_upgrade(self, points):
        tier = WEAPON_RARITY_INDEX[self.definition["rarity"]] + 1
        if tier >= len(WEAPON_RARITIES):
            raise ValueError("An Arcane weapon cannot receive weapon upgrades")
        self.upgrade_count += points
        while tier < len(WEAPON_RARITIES):
            if self.upgrade_count < weapon_rarity_threshold(tier):
                break
            stats = self.definition["stats"]
            stats["damage"] *= 1.5
            stats["cooldown"] /= 1.5
            stats["reload_speed"] /= 1.5
            old_base = math.floor(self.base_magazine_size * 1.5 ** (tier - 1) + 0.5)
            new_base = math.floor(self.base_magazine_size * 1.5 ** tier + 0.5)
            stats["magazine_size"] += new_base - old_base
            self.definition["rarity"] = WEAPON_RARITIES[tier]
            if tier == len(WEAPON_RARITIES) - 1:
                for stat in ("damage", "magazine_size", "projectile_speed", "projectile_life", "multishot"):
                    stats[stat] *= 2
                stats["cooldown"] /= 2
                stats["reload_speed"] /= 2
            tier += 1

    def progress_costume(self):
        tier = WEAPON_RARITY_INDEX[self.definition["rarity"]]
        if tier == len(WEAPON_RARITIES) - 1:
            return None
        progress = self.upgrade_count - weapon_rarity_threshold(tier)
        if progress == 0:
            return "empty"
        next_rarity = WEAPON_RARITIES[tier + 1].lower()
        if next_rarity == "mythical":
            next_rarity = "mithical"
        return f"{next_rarity}{progress}"

    def ammo_progress(self, reload_speed):
        stats = self.definition["stats"]
        if self.reload_elapsed is None:
            return self.ammo / stats["magazine_size"]
        return min(1, max(0, self.reload_elapsed - RELOAD_DELAY_FRAMES) * reload_speed
                   / (100 * stats["reload_speed"] * FPS))


class WeaponChoice:
    def __init__(self, definition, icons):
        self.definition = definition
        self.name = definition["name"]
        self.desc = definition["description"] + " Starts at Common."
        self.rarity = definition["rarity"]
        self.color = RARITIES[RARITY_INDEX[self.rarity]][1]
        self.icon = icons[definition["icon"]]
        self.enemy = None  # enemy type granted when picked as the starting weapon
    def apply(self, game):
        if len(game.player.weapons) >= MAX_WEAPONS:
            raise ValueError("Cannot equip more than six weapons")
        if any(w.definition["id"] == self.definition["id"] for w in game.player.weapons):
            raise ValueError(f"Cannot equip another {self.name}")
        game.player.weapons.append(Weapon(self.definition))
        if game.state == "pick_weapon" and self.enemy:
            game.add_enemy_type(self.enemy)


def load_ability_data():
    with (DATA_DIR / "abilities.json").open(encoding="utf-8") as file:
        abilities = json.load(file)
    required = {"dash": ("speed",), "nova": ("radius", "damage", "knockback"), "magnet": ("radius",),
                "shield": ("duration_frames",), "heal": ("heal_percent",)}
    ids = set()
    for ability in abilities:
        ability_id = ability["id"]
        if ability_id in ids or ability["rarity"] not in RARITY_INDEX or ability["type"] not in required:
            raise ValueError(f"Invalid ID, rarity or type for ability {ability_id!r}")
        ids.add(ability_id)
        for stat in ("cooldown_frames",) + required[ability["type"]]:
            if ability.get(stat, 0) <= 0:
                raise ValueError(f"{ability_id}: {stat} must be positive")
    return abilities


class Ability:
    def __init__(self, definition):
        self.definition = dict(definition)  # own copy so ability upgrades never touch the shared data
        self.cooldown = 0.0

    @property
    def cooldown_total(self):
        return float(self.definition["cooldown_frames"])


class AbilityChoice:
    def __init__(self, definition, icons):
        self.definition = definition
        self.name = definition["name"]
        self.desc = definition["description"]
        self.rarity = definition["rarity"]
        self.color = RARITIES[RARITY_INDEX[self.rarity]][1]
        self.icon = icons[definition["icon"]]

    def apply(self, game, slot=None):
        player = game.player
        if all(ability is not None for ability in player.abilities):
            raise ValueError("Cannot equip more than three abilities")
        if any(a is not None and a.definition["id"] == self.definition["id"]
               for a in player.abilities):
            raise ValueError(f"Cannot equip another {self.name}")
        if slot is None:
            slot = next(i for i, ability in enumerate(player.abilities) if ability is None)
        if not 0 <= slot < MAX_ABILITIES:
            raise ValueError(f"Invalid ability slot: {slot}")
        if player.abilities[slot] is not None:
            raise ValueError(f"Ability slot {slot + 1} is already occupied")
        player.abilities[slot] = Ability(self.definition)

OPERATORS = {"add": operator.add, "sub": operator.sub, "mult": operator.mul, "divide": operator.truediv}


class Upgrade:
    """effects is a list of {"stat", "value", "operator", "max", "min", "of"} dicts, applied in order.

    value is a number, or a list with one number per rarity starting at min_tier; the upgrade cannot
    appear below min_tier. operator is one of OPERATORS (default add). max and min clamp the stat after
    the operator and may be a number or the name of another stat on the same target. "of" scales value
    to that percent of another stat (e.g. restore 50% of max_hp). target maps the game to the objects
    whose stats change, and requires is an optional game -> bool check (e.g. the weapon is owned).
    """

    def __init__(self, name, desc, min_tier, effects, target, requires=None):
        self.min_index = RARITY_INDEX[min_tier]
        tiers = len(RARITIES) - self.min_index
        self.effects = []
        for effect in effects:
            effect = {"operator": "add", "max": None, "min": None, **effect}
            if effect["operator"] not in OPERATORS:
                raise ValueError(f"{name}: unknown operator {effect['operator']!r}")
            if not isinstance(effect["value"], list):
                effect["value"] = [effect["value"]] * tiers
            if len(effect["value"]) != tiers:
                raise ValueError(f"{name}: needs one value for each rarity from {min_tier} up")
            self.effects.append(effect)
        self.name = name
        self.desc = desc
        self.target = target
        self.requires = requires

    def available(self, game, rarity_index):
        return rarity_index >= self.min_index and (self.requires is None or self.requires(game))

    def at_rarity(self, rarity):
        index = RARITY_INDEX[rarity]
        if index < self.min_index:
            raise ValueError(f"{self.name} cannot appear at {rarity}")
        return Choice(self, rarity, RARITIES[index][1], index - self.min_index)

    def display_value(self, offset):
        """First effect's value for card text; mult and divide show as a percent change."""
        effect = self.effects[0]
        value = effect["value"][offset]
        if effect["operator"] in ("mult", "divide"):
            value = (value - 1) * 100
        return f"{round(value, 2):g}"

    def apply(self, game, offset):
        for target in self.target(game):
            for effect in self.effects:
                self._apply_effect(target, effect, offset)

    @staticmethod
    def _apply_effect(target, effect, offset):
        def read(stat):
            return target[stat] if isinstance(target, dict) else getattr(target, stat)

        value = effect["value"][offset]
        if "of" in effect:
            value = value * read(effect["of"]) / 100
        result = OPERATORS[effect["operator"]](read(effect["stat"]), value)
        for bound, pick in ((effect["max"], min), (effect["min"], max)):
            if bound is not None:
                result = pick(result, read(bound) if isinstance(bound, str) else bound)
        if isinstance(target, dict):
            target[effect["stat"]] = result
        else:
            setattr(target, effect["stat"], result)


def roll_rarity(luck=0.0):
    # luck makes each higher rarity step more likely
    weights = [r[2] * (1 + luck) ** i for i, r in enumerate(RARITIES)]
    return random.choices(range(len(RARITIES)), weights=weights)[0]


class Choice:
    def __init__(self, upgrade, rarity, color, offset):
        self.name = upgrade.name
        self.desc = upgrade.desc.format(value=upgrade.display_value(offset))
        self.rarity = rarity
        self.color = color
        self.offset = offset
        self.upgrade = upgrade

    def apply(self, game):
        self.upgrade.apply(game, self.offset)


class LevelUpChoice:
    def __init__(self, player_choice, enemy_choice):
        self.player_choice = player_choice
        self.enemy_choice = enemy_choice
        self.color = player_choice.color

    def apply(self, game):
        self.player_choice.apply(game)
        self.enemy_choice.apply(game)


def load_upgrade_data():
    with (DATA_DIR / "upgrades.json").open(encoding="utf-8") as file:
        return json.load(file)


UPGRADE_DATA = load_upgrade_data()


def _build(spec, target, requires=None):
    return Upgrade(spec["name"], spec["desc"], spec["min_tier"], spec["effects"], target, requires)


PLAYER_UPGRADES = [_build(spec, lambda game: [game.player]) for spec in UPGRADE_DATA["player"]]
ENEMY_BUFFS = [_build(spec, lambda game: [game.enemy_buffs]) for spec in UPGRADE_DATA["enemy"]]


def weapon_upgrades(weapon_definitions):
    """Each weapon's own upgrades; they only appear while it is owned and only change that weapon."""
    upgrades = []
    for weapon in weapon_definitions:
        weapon_id = weapon["id"]

        def held(game, weapon_id=weapon_id):
            return [w for w in game.player.weapons if w.definition["id"] == weapon_id
                    and w.definition["rarity"] != WEAPON_RARITIES[-1]]

        upgrades += [WeaponUpgrade(spec, held)
                     for spec in UPGRADE_DATA["weapon"].get(weapon_id, [])]
    return upgrades


class WeaponUpgrade(Upgrade):
    def __init__(self, spec, held):
        self.held = held
        super().__init__(spec["name"], spec["desc"], spec["min_tier"], spec["effects"],
                         lambda game: [weapon.definition["stats"] for weapon in held(game)],
                         lambda game: bool(held(game)))

    def apply(self, game, offset):
        weapons = self.held(game)
        if not weapons:
            raise ValueError(f"{self.name}: weapon is not equipped or is already Arcane")
        super().apply(game, offset)
        for weapon in weapons:
            weapon.record_upgrade(self.min_index + offset + 1)


def ability_upgrades(ability_definitions):
    """Each ability's own upgrades; they only appear while it is equipped and only change that ability."""
    upgrades = []
    for ability in ability_definitions:
        ability_id = ability["id"]

        def held(game, ability_id=ability_id):
            return [a for a in game.player.abilities
                    if a is not None and a.definition["id"] == ability_id]

        upgrades += [_build(spec, lambda game, held=held: [a.definition for a in held(game)],
                            lambda game, held=held: bool(held(game)))
                     for spec in UPGRADE_DATA["ability"].get(ability_id, [])]
    return upgrades


class GameWindow(Window):
    def __init__(self, width=1900, height=1060, x=10, y=10, save_data=None):
        self.world = Sprite(pygame.Surface((width, height)), width / 2, height / 2)
        super().__init__(width, height, x, y, resizable=False, closable=False, detailable=False,
                         sprites={"world": [[self.world]]}, cache_ui=True)
        self.detail_toggle = False
        self.font = pygame.font.Font(None, 24)
        self.big_font = pygame.font.Font(None, 56)
        self.enemy_definitions = load_enemy_data()
        self.enemy_catalog = {enemy["id"]: enemy for enemy in self.enemy_definitions}
        self.enemy_templates = {}
        for enemy in self.enemy_definitions:
            look = enemy["look"]
            for part in look["sprites"].values():
                key = (look["set"], part["sprite"])
                if key not in self.enemy_templates:
                    self.enemy_templates[key] = create_sprite(*key, 0, 0)
                if any(index >= len(self.enemy_templates[key].costumes) for index in part["costumes"]):
                    raise ValueError(f"{enemy['id']}: invalid costume for {key}")
        self.orb_sprite = create_sprite("player_effects", "exp_orb", 0, 0)
        self.status_definitions = load_status_effects()
        self.status_overlays = {}
        for status_id, definition in self.status_definitions.items():
            overlay = definition["overlay"]
            self.status_overlays[status_id] = create_sprite(overlay["set"], overlay["sprite"], 0, 0).image
        self.weapon_definitions, self.projectile_definitions = load_weapon_data()
        self.weapon_icons = {weapon["icon"]: create_sprite("weapons", weapon["icon"], 0, 0)
                             for weapon in self.weapon_definitions}
        for icon, sprite in self.weapon_icons.items():
            if len(sprite.costumes) != len(WEAPON_RARITIES):
                raise ValueError(f"{icon}: expected {len(WEAPON_RARITIES)} weapon rarity costumes")
        self.projectile_sprites = {key: create_sprite("projectiles", definition["sprite"], 0, 0)
                                   for key, definition in self.projectile_definitions.items()}
        particle_sprite = create_sprite("particles", "particle", 0, 0)
        blast_sprite = create_sprite("particles", "blast", 0, 0)
        electric_sprite = create_sprite("particles", "electric", 0, 0)
        particle_definitions = {sprite["name"]: sprite for sprite in load_set("particles")["sprites"]}
        self.particle_images = {}
        for kind, sprite in (("hurt", particle_sprite), ("trail", particle_sprite), ("blast", blast_sprite)):
            name = "blast" if kind == "blast" else "particle"
            indices = {costume["name"]: index for index, costume
                       in enumerate(particle_definitions[name]["costumes"])}
            self.particle_images[kind] = sprite.costumes[indices[kind]]
        self.particle_images["electric"] = electric_sprite.image
        blast_image = self.particle_images["blast"]
        bounds = blast_image.get_bounding_rect()
        if not bounds:
            raise ValueError("particles/blast: blast costume must not be empty")
        width, height = blast_image.get_size()
        self.blast_ring_ratio = max(abs(bounds.left / width - 0.5), abs(bounds.right / width - 0.5),
                                    abs(bounds.top / height - 0.5), abs(bounds.bottom / height - 0.5))
        self.cooldown_sprite = create_sprite("weapons", "weapon_cooldown", 0, 0)
        self.ammo_sprite = create_sprite("weapons", "weapon_ammo", 0, 0)
        self.ammo_reload_costumes = [self.recolor_ammo(costume) for costume in self.ammo_sprite.costumes]
        self.fire_rate_sprite = create_sprite("weapons", "weapon_fire_rate", 0, 0)
        self.weapon_progress_sprite = create_sprite("weapons", "weapon_progress", 0, 0)
        progress_definition = next(sprite for sprite in load_set("weapons")["sprites"]
                                   if sprite["name"] == "weapon_progress")
        self.weapon_progress_costumes = {costume["name"]: index
                                        for index, costume in enumerate(progress_definition["costumes"])}
        expected = {"empty"}
        for tier, rarity in enumerate(WEAPON_RARITIES[1:], 1):
            name = "mithical" if rarity == "Mythical" else rarity.lower()
            count = weapon_rarity_threshold(tier) - weapon_rarity_threshold(tier - 1)
            expected.update(f"{name}{progress}" for progress in range(1, count))
        missing = expected - self.weapon_progress_costumes.keys()
        if missing:
            raise ValueError(f"weapon_progress: missing costumes: {', '.join(sorted(missing))}")
        self.ability_definitions = load_ability_data()
        self.player_upgrades = (PLAYER_UPGRADES + weapon_upgrades(self.weapon_definitions)
                                + ability_upgrades(self.ability_definitions))
        self.ability_icons = {ability["icon"]: create_sprite("player_effects", ability["icon"], 0, 0)
                              for ability in self.ability_definitions}
        self.enemy_previews = {enemy["id"]: self.make_enemy_preview(enemy) for enemy in self.enemy_definitions}
        self.show_fps = False
        self.fps_shortcut_held = False
        self.measured_fps = 0.0
        self.bindings = {action: key for action, _, key in DEFAULT_BINDINGS}
        self.legacy_fps_shortcut = True
        self.target_fps = FPS
        self.quit_requested = False
        self.menu_requested = False
        self.save = save_data or SaveData()
        self.apply_settings()
        self.reset()

    def apply_settings(self):
        settings = self.save.settings
        self.save.load_bindings(self.bindings)
        fps = settings.get("target_fps")
        if isinstance(fps, int) and not isinstance(fps, bool) and 30 <= fps <= 360:
            self.target_fps = fps
        if isinstance(settings.get("show_fps"), bool):
            self.show_fps = settings["show_fps"]
        if isinstance(settings.get("legacy_fps_shortcut"), bool):
            self.legacy_fps_shortcut = settings["legacy_fps_shortcut"]

    def save_settings(self):
        self.save.settings = {
            "bindings": SaveData.bindings_to_names(self.bindings),
            "target_fps": self.target_fps,
            "show_fps": self.show_fps,
            "legacy_fps_shortcut": self.legacy_fps_shortcut,
        }
        self.save.save()

    def finish_run(self, died):
        if self.run_recorded:
            return
        self.run_recorded = True
        if self.frames or self.run_kills:
            self.save.record_run(self.run_kills, self.player.level, self.frames // FPS, died)

    def reset(self):
        self.player = Player()
        self.enemies: list[Enemy] = []
        self.projectiles: list[Projectile] = []
        self.particles = deque(maxlen=MAX_PARTICLES)
        self.enemy_explosions: list[EnemyExplosion] = []
        self.particle_random = random.Random()
        self.orbs: list[Orb] = []
        self.enemy_buffs = EnemyBuffs()
        self.active_enemies: list[dict] = []
        self.frames = 0
        self.spawn_timer = 0
        self.kills = 0
        self.run_kills = {}
        self.run_recorded = False
        self.state = "pick_weapon"
        self.choices = [WeaponChoice(weapon, self.weapon_icons)
                        for weapon in random.sample(self.weapon_definitions, 3)]
        taken = set()
        for choice in self.choices:
            choice.enemy = self.pick_enemy(RARITY_INDEX[choice.rarity], taken)
            if choice.enemy:
                taken.add(choice.enemy["id"])
        self.card_rects: list[pygame.Rect] = []
        self.choice_selected = 0
        self.pending_levels = 0
        self.pause_previous_state = None
        self.pause_tab = "Stats"
        self.stats_tab = "Weapons"
        self.pause_scroll = 0
        self.pause_scroll_max = 0
        self.pause_tab_rects = []
        self.stats_tab_rects = []
        self.pause_item_rects = []
        self.ability_slot_rects = []
        self.pause_selected = None
        self.pause_detail_rect = None
        self.pause_detail_scroll = 0
        self.pause_detail_scroll_max = 0
        self.binding_rects = []
        self.run_button_rects = []
        self.fps_input_rect = None
        self.rebinding_action = None
        self.editing_fps = False
        self.fps_input = ""
        self.run_confirmation = None
        self.pause_message = ""
        self.pause_focus = ("tabs", 0)
        self.pause_focus_reveal = False
        self.pending_ability_choice = None
        self.ability_choice_slot_rects = []
        self.ability_slot_selected = 0

    # ---------- logic ----------
    def update_loop(self):
        super().update_loop()
        if self.state == "play" and Pyscreen.selected_window is self:
            self.tick()

    def tick(self):
        keys = pygame.key.get_pressed()
        player = self.player
        self.frames += 1
        self.update_particles()
        previous_player_pos = player.pos

        bindings = self.bindings
        move = Vector(keys[bindings["move_right"]] - keys[bindings["move_left"]],
                      keys[bindings["move_down"]] - keys[bindings["move_up"]]).normalise()
        # acceleration chosen so the terminal velocity equals player.speed
        accel = player.speed * (1 - player.friction) / player.friction
        if move.x or move.y:
            accel *= 1 + BURST_BOOST * math.exp(-player.move_frames / BURST_FRAMES)
            player.move_frames += 1
        else:
            player.move_frames = 0
        player.vel = player.vel.add(move.multiply(accel)).multiply(player.friction)
        player.pos = player.pos.add(player.vel)
        if self.frames % 5 == 0:
            self.emit_trail(player.pos, player.vel)
        if player.vel.magnitude() > 0.5:
            target = math.degrees(math.atan2(-player.vel.y, player.vel.x))
            diff = (target - player.angle + 180) % 360 - 180
            player.angle += diff * 0.25

        aim = Vector(keys[bindings["aim_right"]] - keys[bindings["aim_left"]],
                     keys[bindings["aim_down"]] - keys[bindings["aim_up"]])
        self.update_weapons(aim)

        for index, ability in enumerate(player.abilities):
            if ability is None:
                continue
            key = bindings[f"ability_{index + 1}"]
            ability.cooldown = max(0, ability.cooldown - 1)
            if keys[key] and ability.cooldown <= 0:
                self.use_ability(ability, move)
                ability.cooldown = ability.cooldown_total

        player.hp = min(player.max_hp, player.hp + player.regen / FPS)
        player.invuln = max(0, player.invuln - 1)

        self.spawn_enemies()
        self.update_enemies()
        self.update_projectiles()
        self.update_enemy_explosions(previous_player_pos)
        self.update_orbs()

        if player.hp <= 0:
            self.state = "dead"
            self.finish_run(True)

    def update_weapons(self, aim):
        player = self.player
        for weapon in player.weapons:
            if weapon.reload_elapsed is not None:
                weapon.reload_elapsed += 1
                if weapon.ammo_progress(player.reload_speed) >= 1:
                    weapon.ammo = weapon.definition["stats"]["magazine_size"]
                    weapon.reload_elapsed = None
                    weapon.cooldown = 0
            pending = weapon.pending_shots
            weapon.pending_shots = []
            for frame, shot, direction in pending:
                if (frame <= self.frames
                        and (weapon.reload_elapsed is None or weapon.reload_elapsed <= RELOAD_DELAY_FRAMES)):
                    self.fire_projectile_group(weapon, shot, direction)
                else:
                    weapon.pending_shots.append((frame, shot, direction))
            weapon.cooldown = max(0, weapon.cooldown - 1)
            if (aim.x or aim.y) and weapon.cooldown <= 0 and weapon.reload_elapsed is None:
                self.fire(weapon, aim.normalise())
                weapon.ammo -= 1
                if weapon.ammo == 0:
                    weapon.reload_elapsed = 0
                weapon.cooldown_total = max(1, player.fire_delay * weapon.definition["stats"]["cooldown"] / 100)
                weapon.cooldown = weapon.cooldown_total

    def use_ability(self, ability, move):
        player = self.player
        definition = ability.definition
        kind = definition["type"]
        if kind == "dash":
            direction = move if (move.x or move.y) else Vector(math.cos(math.radians(player.angle)),
                                                              -math.sin(math.radians(player.angle)))
            player.vel = player.vel.add(direction.normalise().multiply(definition["speed"]))
        elif kind == "nova":
            self.emit_blast(player.pos, definition["radius"] * 2)
            for enemy in list(self.enemies):
                offset = enemy.pos.subtract(player.pos)
                if offset.magnitude() < definition["radius"] + enemy.radius:
                    enemy.vel = enemy.vel.add(offset.normalise().multiply(definition["knockback"]))
                    damage = player.damage * definition["damage"] / 10
                    enemy.hp -= damage
                    if damage > 0:
                        self.emit_hurt(enemy.pos)
                    if enemy.hp <= 0:
                        self.kill(enemy)
            self.enemies = [e for e in self.enemies if e.hp > 0]
        elif kind == "magnet":
            for orb in self.orbs:
                if orb.pos.subtract(player.pos).magnitude() < definition["radius"]:
                    orb.pos = Vector(player.pos.x, player.pos.y)
        elif kind == "shield":
            player.invuln = max(player.invuln, definition["duration_frames"])
        elif kind == "heal":
            player.hp = min(player.max_hp, player.hp + player.max_hp * definition["heal_percent"] / 100)

    def fire(self, weapon, direction):
        delay = 0
        for shot in weapon.definition["projectiles"]:
            delay += shot.get("delay_frames", 0)
            if delay:
                weapon.pending_shots.append((self.frames + delay, shot, direction))
            else:
                self.fire_projectile_group(weapon, shot, direction)

    def fire_projectile_group(self, weapon, shot, direction):
        player = self.player
        base = math.atan2(direction.y, direction.x)
        stats = weapon.definition["stats"]
        count = shot["count"] + player.shots - 1 + stats["multishot"]
        spread = math.radians(shot["spread_degrees"])
        for i in range(count):
            angle = base + (i - (count - 1) / 2) * spread
            self.projectiles.append(Projectile(
                Vector(player.pos.x, player.pos.y), Vector(math.cos(angle), math.sin(angle)),
                player.projectile_speed * stats["projectile_speed"] / 100,
                player.damage * stats["damage"] / 100,
                player.projectile_life * stats["projectile_life"] / 100,
                player.pierce, self.projectile_definitions[shot["type"]], shot, stats["projectile_size"]))

    def spawn_enemies(self):
        self.spawn_timer -= 1
        if self.spawn_timer > 0 or len(self.enemies) >= MAX_ENEMIES:
            return
        minutes = self.frames / FPS / 60
        rate = self.enemy_buffs.spawn * (1 + minutes * 0.5)
        self.spawn_timer = max(5, 50 / rate)

        hw, hh = self.width / 2 + SPAWN_MARGIN, self.height / 2 + SPAWN_MARGIN
        if random.random() < hw / (hw + hh):
            offset = Vector(random.uniform(-hw, hw), random.choice((-hh, hh)))
        else:
            offset = Vector(random.choice((-hw, hw)), random.uniform(-hh, hh))
        definition = random.choice(self.active_enemies or [self.enemy_definitions[0]])
        look, stats = definition["look"], definition["stats"]
        parts = look["sprites"]
        tier = random.randint(0, min(max(len(part["costumes"]) for part in parts.values()) - 1,
                                     int(minutes / 1.5)))
        buffs = self.enemy_buffs
        scale = 1 + minutes * 0.15
        hp = (16 + tier * 12) * scale * buffs.hp * stats["hp"] / 100
        speed = (1.6 + tier * 0.3) * buffs.speed * random.uniform(0.85, 1.15) * stats["speed"] / 100
        damage = (8 + tier * 4) * buffs.damage * stats["damage"] / 100
        sprites = {}
        for name, part in parts.items():
            costumes = part["costumes"]
            sprite = clone_sprite(self.enemy_templates[(look["set"], part["sprite"])],
                                  costumes[min(tier, len(costumes) - 1)])
            sprite.image = tinted_enemy_image(sprite.image, tuple(look["color"]))
            sprite.scale_x = sprite.scale_y = part["scale"]
            sprites[name] = sprite
        enemy = Enemy(self.player.pos.add(offset), hp, speed, damage, sprites, definition,
                      radius=14 * parts["body"]["scale"])
        enemy.tier = tier
        enemy.xp_mult = stats["xp_drop"] / 100
        self.enemies.append(enemy)

    def add_enemy_type(self, definition):
        if all(active["id"] != definition["id"] for active in self.active_enemies):
            self.active_enemies.append(definition)

    def separate_enemies(self):
        # soft collision: overlapping enemies push each other's velocity apart
        cell = 32
        grid = {}
        for i, enemy in enumerate(self.enemies):
            grid.setdefault((int(enemy.pos.x // cell), int(enemy.pos.y // cell)), []).append(i)
        for i, a in enumerate(self.enemies):
            cx, cy = int(a.pos.x // cell), int(a.pos.y // cell)
            for gx in (cx - 1, cx, cx + 1):
                for gy in (cy - 1, cy, cy + 1):
                    for j in grid.get((gx, gy), ()):
                        if j <= i:
                            continue
                        b = self.enemies[j]
                        delta = b.pos.subtract(a.pos)
                        dist = delta.magnitude()
                        overlap = a.radius + b.radius - dist
                        if overlap <= 0:
                            continue
                        if dist == 0:
                            angle = random.uniform(0, math.tau)
                            delta = Vector(math.cos(angle), math.sin(angle))
                        push = delta.normalise().multiply(overlap * ENEMY_REPEL)
                        a.vel = a.vel.subtract(push)
                        b.vel = b.vel.add(push)

    def update_enemies(self):
        player = self.player
        self.update_statuses()
        self.separate_enemies()
        for enemy in self.enemies:
            to_player = player.pos.subtract(enemy.pos)
            enemy.age += 1
            confused = next((status for status in enemy.statuses.values()
                             if status.ability("confusion")), None)
            if confused:
                if confused.target is None:
                    self.update_confusion_target(confused)
                movement_target = confused.target.subtract(enemy.pos)
            else:
                movement_target = to_player
            direction = movement_target.normalise()
            speed = enemy.speed * stat_multiplier(enemy, "speed")
            definition = enemy.definition
            if definition:
                movement = definition["movement"]
                if movement["type"] == "zigzag":
                    swing = math.radians(movement["amplitude_degrees"]) * math.sin(
                        enemy.age * 2 * math.pi / movement["period_frames"])
                    cos, sin = math.cos(swing), math.sin(swing)
                    direction = Vector(direction.x * cos - direction.y * sin, direction.x * sin + direction.y * cos)
                for ability in definition["abilities"]:
                    if ability["type"] == "regenerate":
                        max_hp = enemy.max_hp * stat_multiplier(enemy, "hp")
                        enemy.hp = min(max_hp, enemy.hp + max_hp * ability["percent_per_second"] / 100 / FPS)
                    elif ability["type"] == "dash" and enemy.age % ability["interval_frames"] == 0:
                        enemy.vel = enemy.vel.add(direction.multiply(speed * ability["boost"]))
            accel = speed * (1 - enemy.friction) / enemy.friction
            enemy.vel = enemy.vel.add(direction.multiply(accel)).multiply(enemy.friction)
            enemy.pos = enemy.pos.add(enemy.vel)
            if enemy.age % 5 == 0:
                self.emit_trail(enemy.pos, enemy.vel)
            enemy.rotation = math.degrees(math.atan2(-movement_target.y, movement_target.x))
            if definition and any(
                    ability["type"] == "explode_on_death"
                    and enemy.pos.subtract(player.pos).magnitude() <= ability["radius"] * 0.8
                    for ability in definition["abilities"]):
                enemy.hp = 0
                self.kill(enemy)
                continue
            if player.invuln == 0 and to_player.magnitude() < enemy.radius + player.radius:
                damage = enemy.damage * stat_multiplier(enemy, "damage")
                player.hp -= damage
                if damage > 0:
                    self.emit_hurt(player.pos)
                player.invuln = 30

        # drop enemies that fell far behind the player
        limit = max(self.width, self.height) * 1.5
        self.enemies = [e for e in self.enemies
                        if e.hp > 0 and e.pos.subtract(player.pos).magnitude() < limit]

    def update_confusion_target(self, status):
        radius = status.ability("confusion")["offset_range"]
        status.target = self.player.pos.add(Vector(random.uniform(-radius, radius), random.uniform(-radius, radius)))

    def clamp_enemy_health(self, enemy):
        enemy.hp = min(enemy.hp, max(0, enemy.max_hp * stat_multiplier(enemy, "hp")))
        if enemy.hp <= 0:
            self.kill(enemy)
            return False
        return True

    def update_statuses(self):
        spreads = []
        for enemy in self.enemies:
            for status_id, status in list(enemy.statuses.items()):
                elapsed = 1 / FPS
                while elapsed > 1e-9:
                    step = min(elapsed, status.remaining, status.until_tick)
                    due = status.advance(step)
                    elapsed -= step
                    if not self.clamp_enemy_health(enemy):
                        break
                    for tick in range(status.ticks - due + 1, status.ticks + 1):
                        damage = status.definition["damage_per_tick"] * status.stacks
                        enemy.hp -= damage
                        if damage > 0:
                            self.emit_hurt(enemy.pos)
                        if enemy.hp <= 0:
                            self.kill(enemy)
                            break
                        confusion = status.ability("confusion")
                        if confusion and tick % confusion["every_ticks"] == 0:
                            self.update_confusion_target(status)
                        jumping = status.ability("jumping")
                        if jumping and tick % jumping["every_ticks"] == 0:
                            nearby = sorted(
                                (other for other in self.enemies
                                 if other is not enemy and other.hp > 0
                                 and other.pos.subtract(enemy.pos).magnitude() <= jumping["range"]),
                                key=lambda other: other.pos.subtract(enemy.pos).magnitude())
                            definitions = [active.definition for active in enemy.statuses.values()]
                            spreads.extend((Vector(enemy.pos.x, enemy.pos.y), other, definitions, jumping)
                                           for other in nearby[:jumping["targets"]])
                    if enemy.hp <= 0:
                        break
                    if status.remaining <= status.duration * 1e-9:
                        if status.ability("lasting") and status.stacks > 1:
                            status.stacks -= 1
                            status.remaining = status.duration
                        else:
                            del enemy.statuses[status_id]
                            self.clamp_enemy_health(enemy)
                            break
                        if not self.clamp_enemy_health(enemy):
                            break
                if enemy.hp <= 0:
                    break
        self.enemies = [enemy for enemy in self.enemies if enemy.hp > 0]
        for origin, enemy, definitions, jumping in spreads:
            if enemy.hp > 0:
                for definition in definitions:
                    applied = apply_status(enemy, definition, *application_settings(jumping))
                    if applied and definition["id"] == "electric":
                        self.particles.append(ElectricParticle(origin, enemy))
                self.clamp_enemy_health(enemy)
        self.enemies = [enemy for enemy in self.enemies if enemy.hp > 0]

    def update_projectiles(self):
        alive = []
        for proj in self.projectiles:
            if proj.explode_frame is not None:
                proj.explode_frame += 1
                if proj.explode_frame < EXPLOSION_FRAMES:
                    alive.append(proj)
                continue
            if proj.movement["movement"] == "homing":
                target = None
                nearest_distance = proj.movement["seek_range"] ** 2
                for enemy in self.enemies:
                    if enemy.hp <= 0:
                        continue
                    dx = enemy.pos.x - proj.pos.x
                    dy = enemy.pos.y - proj.pos.y
                    distance = dx * dx + dy * dy
                    if distance <= nearest_distance and (target is None or distance < nearest_distance):
                        target = enemy
                        nearest_distance = distance
                if target is not None:
                    desired = target.pos.subtract(proj.pos)
                    current_angle = math.atan2(proj.vel.y, proj.vel.x)
                    target_angle = math.atan2(desired.y, desired.x)
                    difference = (target_angle - current_angle + math.pi) % math.tau - math.pi
                    turn = math.radians(proj.movement["turn_rate_degrees"])
                    angle = current_angle + max(-turn, min(turn, difference))
                    speed = proj.vel.magnitude()
                    proj.vel = Vector(math.cos(angle) * speed, math.sin(angle) * speed)
            previous_pos = proj.pos
            proj.pos = proj.pos.add(proj.vel)
            proj.age += 1
            if proj.age % 5 == 0:
                self.emit_trail(proj.pos, proj.vel)
            proj.life -= 1
            collisions = []
            for enemy in self.enemies:
                if enemy.hp <= 0 or id(enemy) in proj.hit:
                    continue
                hit = enemy.projectile_hit(previous_pos, proj.pos, proj.radius)
                if hit is not None:
                    collisions.append((hit[0], hit[1], enemy, hit[2]))
            for _, _, enemy, part in sorted(collisions, key=lambda collision: (collision[0], collision[1])):
                if enemy.hp > 0:
                    proj.hit.add(id(enemy))
                    self.damage_enemy(enemy, proj, 1.5 if part == "head" else 1.0)
                    splash_radius = proj.definition["splash_radius"]
                    if splash_radius:
                        for other in self.enemies:
                            if other is not enemy and other.hp > 0:
                                dx = other.pos.x - enemy.pos.x
                                dy = other.pos.y - enemy.pos.y
                                if dx * dx + dy * dy <= splash_radius * splash_radius:
                                    self.damage_enemy(other, proj)
                    if splash_radius:
                        proj.explode_frame = 0
                        proj.vel = Vector(0, 0)
                        self.emit_blast(proj.pos, splash_radius * 2)
                        break
                    proj.pierce -= 1
                    if proj.pierce < 0:
                        break
            splash_radius = proj.definition["splash_radius"]
            if proj.explode_frame is None and proj.life <= 0 and splash_radius:
                for other in self.enemies:
                    if other.hp > 0:
                        dx = other.pos.x - proj.pos.x
                        dy = other.pos.y - proj.pos.y
                        if dx * dx + dy * dy <= splash_radius * splash_radius:
                            self.damage_enemy(other, proj)
                proj.explode_frame = 0
                proj.vel = Vector(0, 0)
                self.emit_blast(proj.pos, splash_radius * 2)
            if proj.explode_frame is not None or (proj.life > 0 and proj.pierce >= 0):
                alive.append(proj)
        self.projectiles = alive
        self.enemies = [e for e in self.enemies if e.hp > 0]

    def damage_enemy(self, enemy, projectile, multiplier=1.0):
        damage = projectile.damage * multiplier
        enemy.hp -= damage
        if damage > 0:
            self.emit_hurt(enemy.pos)
        enemy.vel = enemy.vel.add(projectile.vel.normalise().multiply(projectile.definition["knockback"]))
        if enemy.hp <= 0:
            self.kill(enemy)
        else:
            for entry in projectile.definition.get("statuses", ()):
                status_id, settings = parse_status_application(entry)
                apply_status(enemy, self.status_definitions[status_id], *settings)
            self.clamp_enemy_health(enemy)

    def kill(self, enemy):
        abilities = enemy.definition["abilities"] if enemy.definition else ()
        explosions = [ability for ability in abilities if ability["type"] == "explode_on_death"]
        if explosions:
            for ability in explosions:
                damage = enemy.damage * stat_multiplier(enemy, "damage") * ability["damage_percent"] / 100
                self.enemy_explosions.append(EnemyExplosion(
                    enemy.pos, ability["radius"], damage, self.frames, self.blast_ring_ratio))
        else:
            self.emit_blast(enemy.pos, enemy.radius * 2)
        self.kills += 1
        enemy_id = enemy.definition.get("id") if enemy.definition else None
        if enemy_id:
            self.run_kills[enemy_id] = self.run_kills.get(enemy_id, 0) + 1
        base_value = max(1, round((1 + enemy.tier) * self.enemy_buffs.xp_drop * enemy.xp_mult))
        value = round(base_value * stat_multiplier(enemy, "xp_drop"))
        if value:
            self.orbs.append(Orb(Vector(enemy.pos.x, enemy.pos.y), value))
    def update_particles(self):
        self.particles = deque((particle for particle in self.particles if particle.update()),
                               maxlen=MAX_PARTICLES)

    def update_enemy_explosions(self, previous_player_pos):
        player = self.player
        alive = []
        for explosion in self.enemy_explosions:
            if explosion.age >= explosion.lifetime:
                continue
            start_radius = explosion.diameter() * explosion.ring_ratio
            start_pos = previous_player_pos
            if explosion.born_frame == self.frames:
                start_pos = player.pos
            else:
                explosion.age += 1
            end_radius = explosion.diameter() * explosion.ring_ratio
            if (not explosion.hit_player and player.invuln == 0
                    and expanding_ring_hits(start_pos, player.pos, explosion.pos,
                                            start_radius, end_radius, player.radius)):
                player.hp -= explosion.damage
                if explosion.damage > 0:
                    self.emit_hurt(player.pos)
                player.invuln = 30
                explosion.hit_player = True
            alive.append(explosion)
        self.enemy_explosions = alive

    def emit_blast(self, pos, diameter):
        self.particles.append(Particle("blast", pos, Vector(0, 0), EXPLOSION_FRAMES, diameter))

    def emit_hurt(self, pos):
        for _ in range(6):
            angle = self.particle_random.uniform(0, math.tau)
            speed = self.particle_random.uniform(1, 3)
            velocity = Vector(math.cos(angle) * speed, math.sin(angle) * speed)
            self.particles.append(Particle("hurt", pos, velocity, FPS // 3, 8))

    def emit_trail(self, pos, velocity):
        if velocity.magnitude() > 0.5:
            self.particles.append(Particle("trail", pos, Vector(0, 0), FPS // 3, 8))

    def update_orbs(self):
        player = self.player
        remaining = []
        orb_cells = {}
        for orb in self.orbs:
            orb.lifetime -= 1
            if orb.lifetime <= 0:
                continue
            to_player = player.pos.subtract(orb.pos)
            dist = to_player.magnitude()
            if dist < player.pickup_range:
                orb.pos = orb.pos.add(to_player.normalise().multiply(max(5, player.speed + 2)))
            if dist < player.radius:
                player.xp += orb.value
            else:
                cell_x = math.floor(orb.pos.x / ORB_MERGE_DISTANCE)
                cell_y = math.floor(orb.pos.y / ORB_MERGE_DISTANCE)
                nearby = (other
                          for x in range(cell_x - 1, cell_x + 2)
                          for y in range(cell_y - 1, cell_y + 2)
                          for other in orb_cells.get((x, y), ()))
                match = next((other for other in nearby
                              if (orb.pos.x - other.pos.x) ** 2 + (orb.pos.y - other.pos.y) ** 2
                              <= ORB_MERGE_DISTANCE ** 2), None)
                if match is not None:
                    match.value += orb.value
                    match.lifetime = ORB_LIFETIME
                else:
                    remaining.append(orb)
                    orb_cells.setdefault((cell_x, cell_y), []).append(orb)
        self.orbs = remaining
        if player.xp >= player.xp_needed():
            player.xp -= player.xp_needed()
            player.level += 1
            player.luck += 0.01
            self.start_level_up()

    def pick_upgrades(self, pool, rarities):
        """One distinct upgrade per rarity, each allowed at that rarity and by its requirements."""
        picked = []
        for rarity in rarities:
            options = [u for u in pool if u.available(self, rarity)]
            fresh = [u for u in options if u not in picked]
            picked.append(random.choice(fresh or options))
        return picked

    def start_level_up(self):
        self.state = "pick_player"
        self.choice_selected = 0
        rarities = [roll_rarity(self.player.luck) for _ in range(3)]
        upgrades = self.pick_upgrades(self.player_upgrades, rarities)
        self.choices = [u.at_rarity(RARITIES[r][0]) for u, r in zip(upgrades, rarities)]
        if len(self.player.weapons) < MAX_WEAPONS and random.random() < 0.2:
            index = random.randrange(3)
            rarity = RARITY_INDEX[self.choices[index].rarity]
            candidates = []
            for definition in self.weapon_definitions:
                owned = any(weapon.definition["id"] == definition["id"] for weapon in self.player.weapons)
                if not owned and RARITY_INDEX[definition["rarity"]] <= rarity:
                    candidates.append(definition)
            if candidates:
                highest = max(RARITY_INDEX[weapon["rarity"]] for weapon in candidates)
                candidates = [weapon for weapon in candidates if RARITY_INDEX[weapon["rarity"]] == highest]
                self.choices[index] = WeaponChoice(random.choice(candidates), self.weapon_icons)
        if any(ability is None for ability in self.player.abilities) and random.random() < 0.2:
            slots = [i for i, c in enumerate(self.choices) if not isinstance(c, WeaponChoice)]
            if slots:
                index = random.choice(slots)
                rarity = RARITY_INDEX[self.choices[index].rarity]
                owned = {a.definition["id"] for a in self.player.abilities if a is not None}
                candidates = [d for d in self.ability_definitions
                              if d["id"] not in owned and RARITY_INDEX[d["rarity"]] <= rarity]
                if candidates:
                    highest = max(RARITY_INDEX[d["rarity"]] for d in candidates)
                    self.choices[index] = AbilityChoice(
                        random.choice([d for d in candidates if RARITY_INDEX[d["rarity"]] == highest]),
                        self.ability_icons)
        enemy_upgrades = self.pick_upgrades(ENEMY_BUFFS, [RARITY_INDEX[c.rarity] for c in self.choices])
        enemy_choices = [enemy.at_rarity(player.rarity) for player, enemy in zip(self.choices, enemy_upgrades)]
        taken = set()
        for index, buff in enumerate(enemy_choices):
            if random.random() >= 0.2:
                continue
            pick = self.pick_enemy(RARITY_INDEX[buff.rarity], taken)
            if pick:
                taken.add(pick["id"])
                enemy_choices[index] = EnemyChoice(pick)
        self.choices = [LevelUpChoice(player, enemy) for player, enemy in zip(self.choices, enemy_choices)]

    def pick_enemy(self, rarity, excluded=()):
        """Random unowned enemy of the rarity, else of the highest lower rarity that has one."""
        candidates = [enemy for enemy in self.enemy_definitions
                      if RARITY_INDEX[enemy["rarity"]] <= rarity and enemy["id"] not in excluded
                      and all(active["id"] != enemy["id"] for active in self.active_enemies)]
        if not candidates:
            return None
        highest = max(RARITY_INDEX[enemy["rarity"]] for enemy in candidates)
        return random.choice([enemy for enemy in candidates if RARITY_INDEX[enemy["rarity"]] == highest])

    def choose(self, index):
        choice = self.choices[index]
        if isinstance(choice, LevelUpChoice) and isinstance(choice.player_choice, AbilityChoice):
            self.pending_ability_choice = choice
            self.ability_slot_selected = next(
                (i for i, ability in enumerate(self.player.abilities) if ability is None), 0)
            self.ability_choice_slot_rects = []
            self.state = "pick_ability_slot"
            return
        choice.apply(self)
        self.state = "play"
        self.choices = []

    def choose_ability_slot(self, slot):
        if (self.pending_ability_choice is None or not 0 <= slot < MAX_ABILITIES
                or self.player.abilities[slot] is not None):
            return
        choice = self.pending_ability_choice
        choice.player_choice.apply(self, slot)
        choice.enemy_choice.apply(self)
        self.pending_ability_choice = None
        self.ability_choice_slot_rects = []
        self.state = "play"
        self.choices = []

    # ---------- input ----------
    def update_fps_shortcut(self, keys):
        pressed = keys[self.bindings["fps"]]
        if self.legacy_fps_shortcut:
            pressed = (pressed and (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT])
                       and (keys[pygame.K_RETURN] or keys[pygame.K_KP_ENTER]))
        if pressed and not self.fps_shortcut_held and self.state != "paused":
            self.show_fps = not self.show_fps
            self.save_settings()
        self.fps_shortcut_held = bool(pressed)

    def resume(self):
        self.state = self.pause_previous_state
        self.pause_previous_state = None

    def rebind(self, action, key):
        """Returns False when the key is reserved by a movement/fire binding that cannot be swapped."""
        old_key = self.bindings[action]
        candidate = dict(self.bindings)
        candidate[action] = key
        for other, assigned in self.bindings.items():
            if other != action and assigned == key and (is_exclusive(action) or is_exclusive(other)):
                candidate[other] = old_key
        if not bindings_valid(candidate):
            return False
        changed = {name for name in candidate if candidate[name] != self.bindings[name]}
        self.bindings.update(candidate)
        if "fps" in changed:
            self.legacy_fps_shortcut = False
        self.save_settings()
        return True

    def set_pause_tab(self, tab):
        self.pause_tab = tab
        self.pause_scroll = 0
        self.pause_item_rects = []
        self.pause_selected = None
        self.binding_rects = []
        self.run_button_rects = []
        self.fps_input_rect = None
        self.stats_tab_rects = []
        self.pause_detail_scroll = 0
        self.run_confirmation = None
        self.pause_message = ""

    def set_stats_tab(self, tab):
        self.stats_tab = tab
        self.pause_scroll = 0
        self.pause_item_rects = []
        self.pause_selected = None
        self.pause_detail_scroll = 0
        self.ability_slot_rects = []

    def pause_definitions(self):
        if self.stats_tab == "Weapons":
            return [weapon.definition for weapon in self.player.weapons]
        if self.stats_tab == "Abilities":
            return [ability.definition if ability is not None else None
                    for ability in self.player.abilities]
        return self.active_enemies or [self.enemy_definitions[0]]

    def move_ability(self, source, target):
        if not (0 <= source < MAX_ABILITIES and 0 <= target < MAX_ABILITIES):
            return
        if source == target or self.player.abilities[source] is None:
            return
        self.player.abilities[source], self.player.abilities[target] = (
            self.player.abilities[target], self.player.abilities[source])
        self.pause_selected = target
        self.pause_focus = ("items", target)

    def run_action(self, action):
        if action == "Resume":
            self.resume()
        elif action in ("Restart", "Quit"):
            self.run_confirmation = action
            self.run_button_rects = []
            self.pause_focus = ("run", 0)
        elif action == "Cancel":
            self.run_confirmation = None
            self.run_button_rects = []
            self.pause_focus = ("run", 0)
        elif action == "Confirm":
            if self.run_confirmation == "Restart":
                self.finish_run(False)
                self.reset()
            elif self.run_confirmation == "Quit":
                self.finish_run(False)
                self.menu_requested = True

    def navigate_pause(self, key):
        directions = {self.bindings["move_up"]: "up", self.bindings["move_down"]: "down",
                      self.bindings["move_left"]: "left", self.bindings["move_right"]: "right"}
        direction = directions.get(key)
        group, index = self.pause_focus
        tabs = ("Stats", "Settings", "Run")
        stats_tabs = ("Weapons", "Abilities", "Enemies")
        if direction:
            if group == "tabs":
                if direction in ("left", "right"):
                    index = max(0, min(len(tabs) - 1, index + (-1 if direction == "left" else 1)))
                elif direction == "down":
                    if self.pause_tab == "Stats":
                        group, index = "stats_tabs", stats_tabs.index(self.stats_tab)
                    elif self.pause_tab == "Settings":
                        group, index = "settings", 0
                    else:
                        group, index = "run", 0
            elif group == "stats_tabs":
                if direction in ("left", "right"):
                    index = max(0, min(len(stats_tabs) - 1, index + (-1 if direction == "left" else 1)))
                elif direction == "up":
                    group, index = "tabs", tabs.index(self.pause_tab)
                elif direction == "down" and self.pause_definitions():
                    group, index = "items", 0
            elif group == "items":
                if direction == "up":
                    if index == 0:
                        group, index = "stats_tabs", stats_tabs.index(self.stats_tab)
                    else:
                        index -= 1
                elif direction == "down":
                    index = min(len(self.pause_definitions()) - 1, index + 1)
                elif direction == "right" and self.pause_selected is not None:
                    group = "detail"
            elif group == "detail":
                if direction == "left":
                    group, index = "items", self.pause_selected
                elif direction in ("up", "down"):
                    delta = -60 if direction == "up" else 60
                    self.pause_detail_scroll = max(0, min(self.pause_detail_scroll_max,
                                                          self.pause_detail_scroll + delta))
            elif group in ("settings", "run"):
                count = len(DEFAULT_BINDINGS) + 1 if group == "settings" else (2 if self.run_confirmation else 3)
                if direction == "up":
                    if index == 0:
                        group, index = "tabs", tabs.index(self.pause_tab)
                    else:
                        index -= 1
                elif direction == "down":
                    index = min(count - 1, index + 1)
            self.pause_focus = (group, index)
            self.pause_focus_reveal = True
        elif (group == "items" and self.stats_tab == "Abilities"
              and self.pause_selected is not None):
            target = next((i for i in range(MAX_ABILITIES)
                           if key == self.bindings[f"choice_{i + 1}"]), None)
            if target is not None:
                self.move_ability(self.pause_selected, target)
                self.pause_focus_reveal = True
        elif key == self.bindings["select"]:
            if group == "tabs":
                self.set_pause_tab(tabs[index])
            elif group == "stats_tabs":
                self.set_stats_tab(stats_tabs[index])
            elif group == "items":
                self.pause_selected = index
                self.pause_detail_scroll = 0
            elif group == "settings":
                if index == 0:
                    self.editing_fps = True
                    self.fps_input = ""
                    self.pause_message = "Move to adjust, type 30-360, then Select. Esc cancels."
                else:
                    self.rebinding_action = DEFAULT_BINDINGS[index - 1][0]
                    self.pause_message = "Press a key to bind; Select or right-click cancels."
            elif group == "run":
                buttons = ("Confirm", "Cancel") if self.run_confirmation else ("Resume", "Restart", "Quit")
                self.run_action(buttons[index])

    def event_loop(self, event):
        super().event_loop(event)
        if event.type == pygame.KEYDOWN:
            if self.state == "paused":
                if self.rebinding_action is not None:
                    if event.key == self.bindings["select"]:
                        self.rebinding_action = None
                        self.pause_message = "Binding cancelled."
                    elif event.key == pygame.K_UNKNOWN:
                        self.pause_message = "This key cannot be bound. Try another key."
                    else:
                        if self.rebind(self.rebinding_action, event.key):
                            self.pause_message = "Binding updated."
                        else:
                            self.pause_message = "That key is reserved by a movement or fire binding."
                        self.rebinding_action = None
                elif self.editing_fps:
                    if (event.key == pygame.K_ESCAPE and event.key not in
                            (self.bindings["select"], self.bindings["move_up"], self.bindings["move_down"],
                             self.bindings["move_left"], self.bindings["move_right"])):
                        self.editing_fps = False
                        self.pause_message = "Framerate change cancelled."
                    elif (event.key == self.bindings["select"]
                          or (event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
                              and event.key not in (self.bindings["move_up"], self.bindings["move_down"],
                                                    self.bindings["move_left"], self.bindings["move_right"]))):
                        if self.fps_input and 30 <= int(self.fps_input) <= 360:
                            self.target_fps = int(self.fps_input)
                            self.save_settings()
                            self.editing_fps = False
                            self.pause_message = "Framerate updated."
                        else:
                            self.pause_message = "Enter a framerate between 30 and 360."
                    elif event.key in (self.bindings["move_up"], self.bindings["move_down"],
                                       self.bindings["move_left"], self.bindings["move_right"]):
                        adjustments = {self.bindings["move_up"]: 1, self.bindings["move_down"]: -1,
                                       self.bindings["move_left"]: -10, self.bindings["move_right"]: 10}
                        value = int(self.fps_input) if self.fps_input else self.target_fps
                        self.fps_input = str(max(30, min(360, value + adjustments[event.key])))
                    elif event.key == pygame.K_BACKSPACE:
                        self.fps_input = self.fps_input[:-1]
                    elif len(self.fps_input) < 3:
                        character = getattr(event, "unicode", "")
                        if len(character) == 1 and character in "0123456789":
                            self.fps_input += character
                elif event.key == self.bindings["pause"]:
                    if self.run_confirmation:
                        self.run_confirmation = None
                        self.pause_focus = ("run", 0)
                    else:
                        self.resume()
                else:
                    self.navigate_pause(event.key)
                return
            if event.key == self.bindings["pause"]:
                self.pause_previous_state = self.state
                self.state = "paused"
                self.pause_scroll = 0
                self.pause_message = ""
                self.pause_focus = ("tabs", ("Stats", "Settings", "Run").index(self.pause_tab))
            elif self.state == "pick_ability_slot":
                available = [i for i, ability in enumerate(self.player.abilities) if ability is None]
                if event.key in (self.bindings["move_left"], self.bindings["move_up"]):
                    position = available.index(self.ability_slot_selected)
                    self.ability_slot_selected = available[max(0, position - 1)]
                elif event.key in (self.bindings["move_right"], self.bindings["move_down"]):
                    position = available.index(self.ability_slot_selected)
                    self.ability_slot_selected = available[min(len(available) - 1, position + 1)]
                elif event.key == self.bindings["select"]:
                    self.choose_ability_slot(self.ability_slot_selected)
                else:
                    for index in available:
                        if event.key == self.bindings[f"choice_{index + 1}"]:
                            self.choose_ability_slot(index)
                            break
            elif self.state in ("pick_weapon", "pick_player"):
                if event.key in (self.bindings["move_left"], self.bindings["move_up"]):
                    self.choice_selected = max(0, self.choice_selected - 1)
                elif event.key in (self.bindings["move_right"], self.bindings["move_down"]):
                    self.choice_selected = min(len(self.choices) - 1, self.choice_selected + 1)
                elif event.key == self.bindings["select"]:
                    self.choose(self.choice_selected)
                else:
                    for index in range(3):
                        if event.key == self.bindings[f"choice_{index + 1}"]:
                            self.choose(index)
                            break
            elif self.state == "dead" and event.key in (self.bindings["restart"], self.bindings["select"]):
                self.menu_requested = True
        elif self.state == "paused":
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3 and self.rebinding_action is not None:
                self.rebinding_action = None
                self.pause_message = "Binding cancelled."
            elif event.type == pygame.MOUSEWHEEL:
                local = self.get_position_local(pygame.mouse.get_pos())
                if self.pause_tab == "Stats" and self.pause_detail_rect and self.pause_detail_rect.collidepoint(local):
                    self.pause_detail_scroll = max(
                        0, min(self.pause_detail_scroll_max, self.pause_detail_scroll - event.y * 60))
                else:
                    self.pause_scroll = max(0, min(self.pause_scroll_max, self.pause_scroll - event.y * 60))
                    self.pause_item_rects = []
                    self.binding_rects = []
            elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                  and self.rebinding_action is None and not self.editing_fps):
                local = self.get_position_local(event.pos)
                for tab, rect in self.pause_tab_rects:
                    if rect.collidepoint(local):
                        self.set_pause_tab(tab)
                        self.pause_focus = ("tabs", ("Stats", "Settings", "Run").index(tab))
                        break
                else:
                    if self.pause_tab == "Stats":
                        for source, target, rect in self.ability_slot_rects:
                            if rect.collidepoint(local):
                                self.move_ability(source, target)
                                break
                        else:
                            for tab, rect in self.stats_tab_rects:
                                if rect.collidepoint(local):
                                    self.set_stats_tab(tab)
                                    self.pause_focus = ("stats_tabs", ("Weapons", "Abilities", "Enemies").index(tab))
                                    break
                            else:
                                for index, rect in self.pause_item_rects:
                                    if rect.collidepoint(local):
                                        self.pause_selected = index
                                        self.pause_focus = ("items", index)
                                        self.pause_detail_scroll = 0
                                        break
                    elif self.pause_tab == "Settings":
                        if self.fps_input_rect and self.fps_input_rect.collidepoint(local):
                            self.editing_fps = True
                            self.pause_focus = ("settings", 0)
                            self.fps_input = ""
                            self.pause_message = "Move to adjust, type 30-360, then Select. Esc cancels."
                        else:
                            for action, rect in self.binding_rects:
                                if rect.collidepoint(local):
                                    self.rebinding_action = action
                                    self.pause_focus = ("settings", next(
                                        i + 1 for i, binding in enumerate(DEFAULT_BINDINGS) if binding[0] == action))
                                    self.pause_message = "Press a key to bind; Select or right-click cancels."
                                    break
                    elif self.pause_tab == "Run":
                        for action, rect in self.run_button_rects:
                            if rect.collidepoint(local):
                                self.run_action(action)
                                break
        elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
              and self.state == "pick_ability_slot"):
            local = self.get_position_local(event.pos)
            for index, rect in self.ability_choice_slot_rects:
                if rect.collidepoint(local):
                    self.choose_ability_slot(index)
                    break
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.state in ("pick_weapon", "pick_player"):
            local = self.get_position_local(event.pos)
            for i, rect in enumerate(self.card_rects):
                if rect.collidepoint(local):
                    self.choose(i)
                    break

    # ---------- drawing ----------
    def render(self):
        surface = self.world.image
        if surface.get_size() != (self.width, self.height):
            surface = pygame.Surface((self.width, self.height))
        self.draw_world(surface)
        self.world.image = surface
        self.world.x, self.world.y = self.width / 2, self.height / 2
        super().render()

    def to_screen(self, pos):
        return (pos.x - self.player.pos.x + self.width / 2, pos.y - self.player.pos.y + self.height / 2)

    def draw_world(self, surface):
        player = self.player
        surface.fill((28, 30, 36))
        grid = 80
        ox = -player.pos.x % grid
        oy = -player.pos.y % grid
        for gx in range(int(ox) - grid, self.width + grid, grid):
            surface.fill((40, 43, 52), (gx, 0, 1, self.height))
        for gy in range(int(oy) - grid, self.height + grid, grid):
            surface.fill((40, 43, 52), (0, gy, self.width, 1))

        for particle in chain(self.particles, self.enemy_explosions):
            diameter = particle.diameter()
            image = transformed_static_image(self.particle_images[particle.kind], (diameter, diameter), 0)
            center = self.to_screen(particle.position())
            surface.blit(image, image.get_rect(center=(round(center[0]), round(center[1]))))

        for orb in self.orbs:
            if orb.lifetime <= ORB_LIFETIME // 8 and orb.lifetime // (FPS // 4) % 2:
                continue
            self.orb_sprite.x, self.orb_sprite.y = self.to_screen(orb.pos)
            self.orb_sprite.scale_x = self.orb_sprite.scale_y = 0.8 + 0.2 * min(orb.value, 4)
            draw_static_sprite(self.orb_sprite, surface)
        for enemy in self.enemies:
            for part in ("tail", "body", "head"):
                sprite = enemy.sprites[part]
                sprite.x, sprite.y = self.to_screen(enemy.part_center(part))
                sprite.rotation = enemy.rotation
                sprite.draw_loop(surface)
            for status_id in enemy.statuses:
                image = self.status_overlays[status_id]
                diameter = max(1, round(enemy.radius * 2))
                overlay = status_overlay_image(image, (diameter, diameter))
                center = self.to_screen(enemy.pos)
                surface.blit(overlay, overlay.get_rect(center=(round(center[0]), round(center[1]))))
        for proj in self.projectiles:
            if proj.explode_frame is not None:
                continue
            sprite = self.projectile_sprites[proj.movement["type"]]
            sprite.x, sprite.y = self.to_screen(proj.pos)
            sprite.scale_x = sprite.scale_y = proj.size
            draw_static_sprite(sprite, surface)

        player.sprite.x, player.sprite.y = self.width / 2, self.height / 2
        player.sprite.rotation = player.angle
        if player.invuln % 6 < 3:
            player.sprite.draw_loop(surface)

        self.draw_hud(surface)
        if self.state in ("pick_weapon", "pick_player"):
            self.draw_choices(surface)
        elif self.state == "pick_ability_slot":
            self.draw_ability_slot_choice(surface)
        elif self.state == "dead":
            self.draw_game_over(surface)
        elif self.state == "paused":
            self.draw_pause_menu(surface)
        if self.show_fps:
            label = self.font.render(f"FPS: {self.measured_fps:.0f}", True, (255, 255, 255))
            surface.blit(label, label.get_rect(topright=(self.width - 15, TOP_INSET + 6)))

    @staticmethod
    def recolor_ammo(image):
        """Red copy of an ammo bar costume, used while the weapon reloads."""
        red = image.copy()
        pixels = pygame.PixelArray(red)
        pixels.replace((80, 255, 120), (255, 70, 70))
        pixels.replace((20, 60, 30), (60, 20, 20))
        pixels.close()
        return red

    def draw_hud(self, surface):
        player = self.player
        y = TOP_INSET + 6
        surface.fill((90, 20, 20), (20, y, 200, 14))
        surface.fill((220, 50, 50), (20, y, 200 * max(0, player.hp) / player.max_hp, 14))
        surface.fill((20, 60, 30), (20, y + 20, 200, 10))
        surface.fill((80, 255, 120), (20, y + 20, 200 * player.xp / player.xp_needed(), 10))
        seconds = self.frames // FPS
        text = f"Lv {player.level}   HP {max(0, math.ceil(player.hp))}/{player.max_hp}   Kills {self.kills}   {seconds // 60}:{seconds % 60:02d}"
        surface.blit(self.font.render(text, True, (255, 255, 255)), (20, y + 36))
        spacing = min(76, max(1, (self.width - 16) / MAX_WEAPONS))
        scale = min(1.25, spacing / 60)
        for index in range(MAX_WEAPONS):
            x = self.width / 2 + (index - (MAX_WEAPONS - 1) / 2) * spacing
            y = self.height - 36 * scale - 8
            self.cooldown_sprite.x, self.cooldown_sprite.y = x, y
            self.cooldown_sprite.scale_x = self.cooldown_sprite.scale_y = scale
            if index < len(player.weapons):
                weapon = player.weapons[index]
            self.cooldown_sprite.change_costume(0)
            draw_static_sprite(self.cooldown_sprite, surface)
            if index < len(player.weapons):
                icon = self.weapon_icons[weapon.definition["icon"]]
                icon.change_costume(WEAPON_RARITY_INDEX[weapon.definition["rarity"]])
                icon.x, icon.y = x, y
                icon.scale_x = icon.scale_y = scale
                draw_static_sprite(icon, surface)
                progress_costume = weapon.progress_costume()
                if progress_costume is not None:
                    self.weapon_progress_sprite.change_costume(self.weapon_progress_costumes[progress_costume])
                    self.weapon_progress_sprite.x, self.weapon_progress_sprite.y = x, y
                    self.weapon_progress_sprite.scale_x = self.weapon_progress_sprite.scale_y = scale
                    draw_static_sprite(self.weapon_progress_sprite, surface)
                # both bars sit at the bottom of the weapon frame, ammo above fire rate with a 1px gap
                self.ammo_sprite.x, self.ammo_sprite.y = x, y + 18 * scale
                self.ammo_sprite.scale_x = self.ammo_sprite.scale_y = scale
                costume = round(weapon.ammo_progress(player.reload_speed) * (len(self.ammo_sprite.costumes) - 1))
                costumes = self.ammo_sprite.costumes if weapon.reload_elapsed is None else self.ammo_reload_costumes
                self.ammo_sprite.image = costumes[costume]
                draw_static_sprite(self.ammo_sprite, surface)
                fire_rate = max(0, min(1, 1 - weapon.cooldown / weapon.cooldown_total))
                self.fire_rate_sprite.x, self.fire_rate_sprite.y = x, y + 23 * scale
                self.fire_rate_sprite.scale_x, self.fire_rate_sprite.scale_y = scale, scale * 2
                self.fire_rate_sprite.change_costume(round(fire_rate * (len(self.fire_rate_sprite.costumes) - 1)))
                draw_static_sprite(self.fire_rate_sprite, surface)
        self.draw_ability_hud(surface)

    def draw_ability_hud(self, surface):
        size, gap = 44, 10
        left = self.width - 20 - MAX_ABILITIES * size - (MAX_ABILITIES - 1) * gap
        top = self.height - size - 12
        for index in range(MAX_ABILITIES):
            key = self.bindings[f"ability_{index + 1}"]
            key_name = pygame.key.name(key).title()
            rect = pygame.Rect(left + index * (size + gap), top, size, size)
            surface.fill((20, 22, 28), rect)
            ability = self.player.abilities[index]
            if ability is not None:
                color = RARITIES[RARITY_INDEX[ability.definition["rarity"]]][1]
                ready = ability.cooldown <= 0
                surface.fill(color if ready else (70, 72, 80), rect.inflate(-8, -8))
                icon = self.ability_icons[ability.definition["icon"]]
                icon.x, icon.y = rect.center
                icon.scale_x = icon.scale_y = 1
                draw_static_sprite(icon, surface)
                if not ready:
                    fill = int((size - 8) * ability.cooldown / ability.cooldown_total)
                    if fill:
                        shade = pygame.Surface((size - 8, fill), pygame.SRCALPHA)
                        shade.fill((20, 22, 28, 180))
                        surface.blit(shade, (rect.x + 4, rect.y + 4))
            pygame.draw.rect(surface, (120, 125, 140), rect, 2)
            label = self.font.render(key_name, True, (200, 200, 210))
            if label.get_width() > size + gap:
                label = pygame.transform.smoothscale(label, (size + gap, label.get_height()))
            surface.blit(label, label.get_rect(midbottom=(rect.centerx, rect.y - 2)))

    def make_enemy_preview(self, definition):
        look = definition["look"]
        sprites = {}
        for name, part in look["sprites"].items():
            sprite = clone_sprite(self.enemy_templates[(look["set"], part["sprite"])], part["costumes"][0])
            sprite.image = tinted_enemy_image(sprite.image, tuple(look["color"]))
            sprite.scale_x = sprite.scale_y = part["scale"]
            sprites[name] = sprite
        enemy = Enemy(Vector(128, 64), 1, 1, 1, sprites, definition)
        canvas = pygame.Surface((256, 128), pygame.SRCALPHA)
        for part in ("tail", "body", "head"):
            center = enemy.part_center(part)
            sprites[part].x, sprites[part].y = center.x, center.y
            draw_static_sprite(sprites[part], canvas)
        bounds = canvas.get_bounding_rect()
        if not bounds.width or not bounds.height:
            return canvas
        image = canvas.subsurface(bounds)
        scale = min(80 / bounds.width, 50 / bounds.height)
        return pygame.transform.smoothscale(image, (max(1, round(bounds.width * scale)),
                                                     max(1, round(bounds.height * scale))))

    def pause_item_stats(self, tab, definition, index):
        if tab == "Weapons":
            stats = definition["stats"]
            player = self.player
            lines = [
                f"Damage per projectile: {player.damage * stats['damage'] / 100:g}",
                f"Cooldown: {max(1, player.fire_delay * stats['cooldown'] / 100) / FPS:g} s",
                f"Magazine size: {stats['magazine_size']}",
                f"Reload time: {stats['reload_speed'] * 100 / player.reload_speed:g} s",
                f"Projectile speed: {player.projectile_speed * stats['projectile_speed'] / 100:g} / frame",
                f"Projectile life: {player.projectile_life * stats['projectile_life'] / 100 / FPS:g} s",
            ]
            for number, shot in enumerate(definition["projectiles"], 1):
                projectile = self.projectile_definitions[shot["type"]]
                lines.append(f"Group {number}: {shot['count'] + player.shots - 1 + stats['multishot']} {shot['type']}, "
                             f"{shot['movement']}, spread {shot['spread_degrees']} deg")
                lines.append(f"Pierce: {player.pierce + projectile['pierce']}, "
                             f"radius: {projectile['radius'] * stats['projectile_size']:g}")
                if projectile["knockback"]:
                    lines.append(f"Knockback: {projectile['knockback']:g}")
                if projectile["splash_radius"]:
                    lines.append(f"Splash radius: {projectile['splash_radius']:g}")
                if shot["movement"] == "homing":
                    lines.append(f"Seek range: {shot['seek_range']:g}, turn: {shot['turn_rate_degrees']:g} deg/frame")
                if shot.get("delay_frames", 0):
                    lines.append(f"Group delay: {shot['delay_frames']} frames")
            return lines
        if tab == "Abilities":
            if definition is None:
                return ["Empty slot"]
            ability = self.player.abilities[index]
            lines = [f"Cooldown: {ability.cooldown_total / FPS:g} s",
                     f"Ready in: {ability.cooldown / FPS:g} s"]
            labels = {"speed": "Dash boost", "radius": "Radius", "knockback": "Knockback",
                      "heal_percent": "Max HP restored"}
            for key, label in labels.items():
                if key in definition:
                    suffix = "%" if key == "heal_percent" else ""
                    lines.append(f"{label}: {definition[key]:g}{suffix}")
            if "damage" in definition:
                lines.append(f"Damage: {self.player.damage * definition['damage'] / 10:g}")
            if "duration_frames" in definition:
                lines.append(f"Duration: {definition['duration_frames'] / FPS:g} s")
            return lines
        lines = ["Base stat multipliers:"]
        for key, label in (("hp", "HP"), ("speed", "Speed"), ("damage", "Damage"), ("xp_drop", "XP drop")):
            lines.append(f"{label}: {definition['stats'][key]}%")
        movement = definition["movement"]
        lines.append(f"Movement: {movement['type'].replace('_', ' ').title()}")
        if movement["type"] == "zigzag":
            lines.append(f"Zigzag: {movement['amplitude_degrees']} deg / {movement['period_frames']} frames")
        for ability in definition["abilities"]:
            if ability["type"] == "dash":
                lines.append(f"Dash: x{ability['boost']:g} every {ability['interval_frames']} frames")
            elif ability["type"] == "regenerate":
                lines.append(f"Regeneration: {ability['percent_per_second']:g}% HP / s")
            elif ability["type"] == "explode_on_death":
                lines.append(f"Explodes within {ability['radius'] * 0.8:g} units: "
                             f"radius {ability['radius']}, {ability['damage_percent']}% damage")
        return lines

    def draw_pause_menu(self, surface):
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 195))
        surface.blit(overlay, (0, 0))
        panel = pygame.Rect(60, TOP_INSET + 20, self.width - 120, self.height - TOP_INSET - 60)
        surface.fill((35, 38, 48), panel)
        pygame.draw.rect(surface, (120, 125, 140), panel, 2)
        title = self.big_font.render("Paused", True, (120, 220, 255))
        surface.blit(title, (panel.x + 20, panel.y + 12))
        pause_key = pygame.key.name(self.bindings["pause"]).title()
        select_key = pygame.key.name(self.bindings["select"]).title()
        hint = self.font.render(f"Move: navigate  |  {select_key}: select  |  {pause_key}: resume",
                                True, (200, 200, 210))
        surface.blit(hint, (panel.x + 22, panel.y + 68))

        self.pause_tab_rects = []
        for index, tab in enumerate(("Stats", "Settings", "Run")):
            rect = pygame.Rect(panel.x + 20 + index * 150, panel.bottom - 42, 140, 32)
            self.pause_tab_rects.append((tab, rect))
            surface.fill((80, 110, 135) if tab == self.pause_tab else (55, 59, 72), rect)
            if self.pause_focus == ("tabs", index):
                pygame.draw.rect(surface, (255, 255, 255), rect, 2)
            label = self.font.render(tab, True, (255, 255, 255))
            surface.blit(label, label.get_rect(center=rect.center))

        if self.pause_tab == "Stats":
            self.draw_pause_stats(surface, panel)
        elif self.pause_tab == "Settings":
            self.draw_pause_settings(surface, panel)
        else:
            self.draw_pause_run(surface, panel)
        self.pause_focus_reveal = False
        message = self.pause_message
        if not message and self.pause_tab == "Settings":
            message = "Select a control to rebind it or change the framerate."
        if message:
            surface.blit(self.font.render(message, True, (200, 200, 210)),
                         (panel.x + 20, panel.bottom - 70))

    def draw_pause_stats(self, surface, panel):
        self.stats_tab_rects = []
        for index, tab in enumerate(("Weapons", "Abilities", "Enemies")):
            rect = pygame.Rect(panel.x + 20 + index * 150, panel.y + 100, 140, 34)
            self.stats_tab_rects.append((tab, rect))
            surface.fill((80, 110, 135) if tab == self.stats_tab else (55, 59, 72), rect)
            if self.pause_focus == ("stats_tabs", index):
                pygame.draw.rect(surface, (255, 255, 255), rect, 2)
            label = self.font.render(tab, True, (255, 255, 255))
            surface.blit(label, label.get_rect(center=rect.center))

        definitions = self.pause_definitions()
        if self.stats_tab == "Weapons":
            empty = "No weapons equipped."
        elif self.stats_tab == "Abilities":
            empty = "No abilities equipped yet."
        else:
            empty = "No enemies in the spawn pool."

        content = pygame.Rect(panel.x + 20, panel.y + 145, panel.width - 350, panel.height - 230)
        detail = pygame.Rect(content.right + 10, content.y, 300, content.height)
        self.pause_detail_rect = detail
        rows = []
        for definition in definitions:
            description = (definition["description"] if definition is not None
                           else "Choose an ability to fill this slot.")
            width = content.width - 170 if self.stats_tab == "Abilities" else content.width - 110
            lines = self.wrap(description, width)
            rows.append((definition, lines, max(64, 38 + 22 * len(lines))))
        self.pause_scroll_max = max(0, sum(height + 8 for _, _, height in rows) - content.height)
        self.pause_scroll = min(self.pause_scroll, self.pause_scroll_max)
        if self.pause_focus_reveal and self.pause_focus[0] == "items":
            selected_index = self.pause_focus[1]
            row_top = sum(height + 8 for _, _, height in rows[:selected_index])
            row_bottom = row_top + rows[selected_index][2]
            self.pause_scroll = max(0, min(self.pause_scroll_max,
                max(row_bottom - content.height, min(self.pause_scroll, row_top))))
        self.pause_item_rects = []
        self.ability_slot_rects = []
        previous_clip = surface.get_clip()
        surface.set_clip(content.clip(previous_clip))
        y = content.y - self.pause_scroll
        if not rows:
            surface.blit(self.font.render(empty, True, (200, 200, 210)), (content.x + 10, y + 10))
        for index, (definition, lines, height) in enumerate(rows):
            rect = pygame.Rect(content.x, y, content.width, height)
            surface.fill((70, 85, 100) if index == self.pause_selected else (50, 54, 65), rect)
            if self.pause_focus == ("items", index):
                pygame.draw.rect(surface, (255, 255, 255), rect, 2)
            if definition is None:
                color = (200, 200, 210)
                heading = f"Slot {index + 1}: Empty"
            else:
                color = (WEAPON_RARITY_COLORS[WEAPON_RARITY_INDEX[definition["rarity"]]]
                         if self.stats_tab == "Weapons" else RARITIES[RARITY_INDEX[definition["rarity"]]][1])
                heading = (f"Slot {index + 1}: {definition['name']} - {definition['rarity']}"
                           if self.stats_tab == "Abilities"
                           else f'{definition["name"]} - {definition["rarity"]}')
            visible_rect = rect.clip(content)
            if visible_rect.height:
                self.pause_item_rects.append((index, visible_rect))
            text_width = rect.width - (170 if self.stats_tab == "Abilities" else 100)
            surface.set_clip(content.clip(previous_clip).clip(
                pygame.Rect(rect.x, rect.y, text_width, rect.height)))
            surface.blit(self.font.render(heading, True, color), (rect.x + 10, rect.y + 8))
            for line_index, line in enumerate(lines):
                surface.blit(self.font.render(line, True, (200, 200, 210)),
                             (rect.x + 10, rect.y + 32 + line_index * 22))
            surface.set_clip(content.clip(previous_clip))
            if definition is None:
                image = None
            elif self.stats_tab == "Enemies":
                image = self.enemy_previews[definition["id"]]
            else:
                icons = self.weapon_icons if self.stats_tab == "Weapons" else self.ability_icons
                sprite = icons[definition["icon"]]
                image = (sprite.costumes[WEAPON_RARITY_INDEX[definition["rarity"]]]
                         if self.stats_tab == "Weapons" else sprite.image)
                image = transformed_static_image(image, (48, 48), 0)
            if image is not None:
                surface.blit(image, image.get_rect(center=(rect.right - 50, rect.centery)))
            if self.stats_tab == "Abilities" and definition is not None:
                for slot in range(MAX_ABILITIES):
                    button = pygame.Rect(rect.right - 154 + slot * 28, rect.centery - 12, 24, 24)
                    self.ability_slot_rects.append((index, slot, button.clip(content)))
                    surface.fill((90, 120, 145) if slot == index else (65, 69, 82), button)
                    pygame.draw.rect(surface, (160, 165, 180), button, 1)
                    label = self.font.render(str(slot + 1), True, (255, 255, 255))
                    surface.blit(label, label.get_rect(center=button.center))
            y += height + 8
        surface.set_clip(previous_clip)
        surface.fill((44, 47, 58), detail)
        pygame.draw.rect(surface, (100, 105, 120), detail, 1)
        if self.pause_focus[0] == "detail":
            pygame.draw.rect(surface, (255, 255, 255), detail, 2)
        if self.pause_selected is None:
            for index, line in enumerate(self.wrap("Select an item to see its stats.", detail.width - 24)):
                surface.blit(self.font.render(line, True, (200, 200, 210)),
                             (detail.x + 12, detail.y + 12 + index * 22))
        else:
            definition = definitions[self.pause_selected]
            if definition is None:
                surface.blit(self.font.render(f"Slot {self.pause_selected + 1} is empty.",
                                              True, (200, 200, 210)), (detail.x + 12, detail.y + 12))
                self.pause_detail_scroll_max = 0
                self.pause_detail_scroll = 0
                return
            color = (WEAPON_RARITY_COLORS[WEAPON_RARITY_INDEX[definition["rarity"]]]
                     if self.stats_tab == "Weapons" else RARITIES[RARITY_INDEX[definition["rarity"]]][1])
            name = (f"Slot {self.pause_selected + 1}: {definition['name']}"
                    if self.stats_tab == "Abilities" else definition["name"])
            surface.blit(self.font.render(name, True, color), (detail.x + 12, detail.y + 12))
            hint_lines = []
            if self.stats_tab == "Abilities":
                slot_keys = "/".join(
                    pygame.key.name(self.bindings[f"choice_{slot + 1}"]).title()
                    for slot in range(MAX_ABILITIES))
                hint_lines = self.wrap(f"Click a slot or press {slot_keys} to move/swap.",
                                       detail.width - 24)
            stats_rect = pygame.Rect(detail.x + 12, detail.y + 42, detail.width - 24,
                                     detail.height - 54 - 22 * len(hint_lines))
            lines = []
            for stat in self.pause_item_stats(self.stats_tab, definition, self.pause_selected):
                lines.extend(self.wrap(stat, stats_rect.width))
            self.pause_detail_scroll_max = max(0, len(lines) * 22 - stats_rect.height)
            self.pause_detail_scroll = min(self.pause_detail_scroll, self.pause_detail_scroll_max)
            surface.set_clip(stats_rect.clip(previous_clip))
            for index, line in enumerate(lines):
                surface.blit(self.font.render(line, True, (200, 200, 210)),
                             (stats_rect.x, stats_rect.y + index * 22 - self.pause_detail_scroll))
            surface.set_clip(previous_clip)
            for index, line in enumerate(hint_lines):
                surface.blit(self.font.render(line, True, (200, 200, 210)),
                             (detail.x + 12, detail.bottom - 12 - 22 * len(hint_lines) + index * 22))
    def draw_pause_settings(self, surface, panel):
        label = self.font.render("Target framerate (30-360):", True, (255, 255, 255))
        surface.blit(label, (panel.x + 20, panel.y + 103))
        self.fps_input_rect = pygame.Rect(panel.x + 270, panel.y + 96, 130, 32)
        surface.fill((80, 110, 135), self.fps_input_rect)
        if self.pause_focus == ("settings", 0):
            pygame.draw.rect(surface, (255, 255, 255), self.fps_input_rect, 2)
        value = self.fps_input + "_" if self.editing_fps else str(self.target_fps)
        surface.blit(self.font.render(value, True, (255, 255, 255)), (self.fps_input_rect.x + 10, self.fps_input_rect.y + 6))
        viewport = pygame.Rect(panel.x + 20, panel.y + 140, panel.width - 40, panel.height - 225)
        self.pause_scroll_max = max(0, len(DEFAULT_BINDINGS) * 38 - viewport.height)
        self.pause_scroll = min(self.pause_scroll, self.pause_scroll_max)
        if self.pause_focus_reveal and self.pause_focus[0] == "settings" and self.pause_focus[1] > 0:
            row_top = (self.pause_focus[1] - 1) * 38
            self.pause_scroll = max(0, min(self.pause_scroll_max,
                max(row_top + 32 - viewport.height, min(self.pause_scroll, row_top))))
        self.binding_rects = []
        previous_clip = surface.get_clip()
        surface.set_clip(viewport.clip(previous_clip))
        for index, (action, name, _) in enumerate(DEFAULT_BINDINGS):
            rect = pygame.Rect(viewport.x, viewport.y + index * 38 - self.pause_scroll, viewport.width, 32)
            visible = rect.clip(viewport)
            if visible.height:
                self.binding_rects.append((action, visible))
            surface.fill((50, 54, 65), rect)
            if self.pause_focus == ("settings", index + 1):
                pygame.draw.rect(surface, (255, 255, 255), rect, 2)
            if action.startswith("ability_"):
                slot = int(action[-1]) - 1
                ability = self.player.abilities[slot]
                if ability is not None:
                    name += f" ({ability.definition['name']})"
            key_name = pygame.key.name(self.bindings[action]).title()
            if action == "fps" and self.legacy_fps_shortcut:
                key_name = "Shift + Tab + Enter"
            surface.blit(self.font.render(name, True, (255, 255, 255)), (rect.x + 10, rect.y + 6))
            key_label = self.font.render(key_name, True, (120, 220, 255))
            surface.blit(key_label, key_label.get_rect(midright=(rect.right - 12, rect.centery)))
        surface.set_clip(previous_clip)

    def draw_pause_run(self, surface, panel):
        self.pause_scroll_max = 0
        self.run_button_rects = []
        if self.run_confirmation:
            title = "Quit to the main menu?" if self.run_confirmation == "Quit" else "Restart the current run?"
            surface.blit(self.font.render(title, True, (255, 255, 255)), (panel.x + 20, panel.y + 105))
            buttons = ("Confirm", "Cancel")
        else:
            buttons = ("Resume", "Restart", "Quit")
        for index, action in enumerate(buttons):
            rect = pygame.Rect(panel.x + 20, panel.y + 145 + index * 52, 220, 42)
            self.run_button_rects.append((action, rect))
            surface.fill((80, 110, 135), rect)
            if self.pause_focus == ("run", index):
                pygame.draw.rect(surface, (255, 255, 255), rect, 2)
            label = self.font.render(action, True, (255, 255, 255))
            surface.blit(label, label.get_rect(center=rect.center))

    def draw_choices(self, surface):
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 160))
        surface.blit(overlay, (0, 0))
        if self.state == "pick_weapon":
            title = "Choose your starting weapon"
        else:
            title = "LEVEL UP! Choose an upgrade"
        label = self.big_font.render(title, True, (120, 220, 255))
        surface.blit(label, label.get_rect(center=(self.width / 2, self.height * 0.2)))
        select_key = pygame.key.name(self.bindings["select"]).title()
        hint = self.font.render(f"Move to choose  |  {select_key}: select", True, (200, 200, 210))
        surface.blit(hint, hint.get_rect(center=(self.width / 2, self.height * 0.2 + 38)))

        card_w, card_h, gap = 240, 330 if self.state == "pick_player" else 260, 30
        total = 3 * card_w + 2 * gap
        left = (self.width - total) / 2
        top = self.height / 2 - card_h / 2
        self.card_rects = []
        for i, choice in enumerate(self.choices):
            rect = pygame.Rect(left + i * (card_w + gap), top, card_w, card_h)
            self.card_rects.append(rect)
            hovered = rect.collidepoint(self.get_position_local(pygame.mouse.get_pos()))
            surface.fill(choice.color, rect)
            surface.fill((70, 75, 95) if hovered else (45, 48, 62), rect.inflate(-6, -6))
            if i == self.choice_selected:
                pygame.draw.rect(surface, (255, 255, 255), rect.inflate(-8, -8), 3)
            key_name = pygame.key.name(self.bindings[f"choice_{i + 1}"]).title()
            key_font = self.big_font if len(key_name) <= 2 else self.font
            surface.blit(key_font.render(key_name, True, choice.color), (rect.x + 14, rect.y + 10))
            if isinstance(choice, LevelUpChoice):
                for heading, item, offset in (("PLAYER", choice.player_choice, 50),
                                               ("ENEMIES", choice.enemy_choice, 180)):
                    label = self.font.render(f"{heading} - {item.rarity}", True, item.color)
                    surface.blit(label, label.get_rect(midtop=(rect.centerx, rect.y + offset)))
                    name_label = self.font.render(item.name, True, (255, 255, 255))
                    surface.blit(name_label, name_label.get_rect(center=(rect.centerx, rect.y + offset + 30)))
                    for n, line in enumerate(self.wrap(item.desc, card_w - 30)):
                        line_label = self.font.render(line, True, (200, 200, 210))
                        surface.blit(line_label, line_label.get_rect(center=(rect.centerx, rect.y + offset + 55 + n * 22)))
                    if isinstance(item, (WeaponChoice, AbilityChoice)):
                        if isinstance(item, WeaponChoice):
                            item.icon.change_costume(0)
                        item.icon.x, item.icon.y = rect.right - 28, rect.y + 28
                        item.icon.scale_x = item.icon.scale_y = 1
                        draw_static_sprite(item.icon, surface)
                surface.fill((100, 105, 120), (rect.x + 15, rect.y + 165, card_w - 30, 2))
                continue
            if isinstance(choice, WeaponChoice):
                choice.icon.change_costume(0)
                choice.icon.x, choice.icon.y = rect.right - 28, rect.y + 28
                choice.icon.scale_x = choice.icon.scale_y = 1
                draw_static_sprite(choice.icon, surface)
            rarity_label = self.font.render(choice.rarity, True, choice.color)
            surface.blit(rarity_label, rarity_label.get_rect(midtop=(rect.centerx, rect.y + 56)))
            name_label = self.font.render(choice.name, True, (255, 255, 255))
            surface.blit(name_label, name_label.get_rect(center=(rect.centerx, rect.y + 100)))
            for n, line in enumerate(self.wrap(choice.desc, card_w - 30)):
                line_label = self.font.render(line, True, (200, 200, 210))
                surface.blit(line_label, line_label.get_rect(center=(rect.centerx, rect.y + 135 + n * 22)))
            if isinstance(choice, WeaponChoice) and self.state == "pick_weapon" and choice.enemy:
                enemy = choice.enemy
                color = RARITIES[RARITY_INDEX[enemy["rarity"]]][1]
                surface.fill((100, 105, 120), (rect.x + 15, rect.bottom - 62, card_w - 30, 2))
                heading = self.font.render("Adds enemy:", True, (200, 200, 210))
                surface.blit(heading, heading.get_rect(midtop=(rect.centerx, rect.bottom - 54)))
                enemy_label = self.font.render(f"{enemy['name']} - {enemy['rarity']}", True, color)
                surface.blit(enemy_label, enemy_label.get_rect(midtop=(rect.centerx, rect.bottom - 32)))

    def draw_ability_slot_choice(self, surface):
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 210))
        surface.blit(overlay, (0, 0))
        title = self.big_font.render("Choose an ability slot", True, (120, 220, 255))
        surface.blit(title, title.get_rect(center=(self.width / 2, self.height * 0.28)))
        self.ability_choice_slot_rects = []
        width, height, gap = 240, 150, 24
        left = (self.width - MAX_ABILITIES * width - (MAX_ABILITIES - 1) * gap) / 2
        top = self.height / 2 - height / 2
        for index, ability in enumerate(self.player.abilities):
            rect = pygame.Rect(left + index * (width + gap), top, width, height)
            self.ability_choice_slot_rects.append((index, rect))
            surface.fill((45, 70, 58) if ability is None else (40, 42, 52), rect)
            border = (255, 255, 255) if index == self.ability_slot_selected else (120, 125, 140)
            pygame.draw.rect(surface, border, rect, 3 if index == self.ability_slot_selected else 1)
            key = pygame.key.name(self.bindings[f"choice_{index + 1}"]).title()
            label = "Empty" if ability is None else ability.definition["name"]
            surface.blit(self.font.render(f"Slot {index + 1} - {label}", True, (255, 255, 255)),
                         (rect.x + 12, rect.y + 40))
            surface.blit(self.font.render(key, True, (200, 200, 210)),
                         (rect.x + 12, rect.y + 82))
        select_key = pygame.key.name(self.bindings["select"]).title()
        hint = self.font.render(
            f"Click a slot or press its key. {select_key} confirms; occupied slots stay unchanged.",
            True, (200, 200, 210))
        surface.blit(hint, hint.get_rect(center=(self.width / 2, top + height + 40)))

    def wrap(self, text, width):
        lines, current = [], ""
        for word in text.split():
            trial = f"{current} {word}".strip()
            if self.font.size(trial)[0] > width and current:
                lines.append(current)
                current = word
            else:
                current = trial
        lines.append(current)
        return lines

    def draw_game_over(self, surface):
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((80, 0, 0, 150))
        surface.blit(overlay, (0, 0))
        restart_key = pygame.key.name(self.bindings["restart"]).title()
        select_key = pygame.key.name(self.bindings["select"]).title()
        for text, dy, font in (("YOU DIED", -20, self.big_font),
                               (f"Level {self.player.level}  Kills {self.kills}   -   "
                                f"press {restart_key} or {select_key} for the main menu", 30, self.font)):
            label = font.render(text, True, (255, 255, 255))
            surface.blit(label, label.get_rect(center=(self.width / 2, self.height / 2 + dy)))


def advance_screen_updates(accumulator, elapsed_ms):
    accumulator += elapsed_ms * FPS
    while accumulator >= 1000:
        Pyscreen.update_screen_loop()
        accumulator -= 1000
    return accumulator


def main():
    save_data = SaveData()
    game = GameWindow(save_data=save_data)
    menu = MainMenu(game, [(action, label) for action, label, _ in DEFAULT_BINDINGS])
    windows.append(menu)
    Pyscreen.selected_window = menu
    clock = pygame.time.Clock()
    running = True
    elapsed_ms = 0
    accumulator = 0
    while running:
        for event in pygame.event.get():
            Pyscreen.event_screen_loop(event)
            if event.type == pygame.QUIT or menu.quit_requested or game.quit_requested:
                running = False
        if not running:
            break
        if menu in windows and menu.start_requested:
            windows.remove(menu)
            menu.start_requested = False
            game.menu_requested = False
            game.reset()
            windows.append(game)
            Pyscreen.selected_window = game
        elif game in windows and game.menu_requested:
            windows.remove(game)
            game.menu_requested = False
            game.finish_run(game.state == "dead")
            menu.show()
            windows.append(menu)
            Pyscreen.selected_window = menu
        if game in windows:
            game.update_fps_shortcut(pygame.key.get_pressed())
        game.measured_fps = clock.get_fps()
        accumulator = advance_screen_updates(accumulator, elapsed_ms)
        Pyscreen.draw_screen_loop(Pyscreen.screen, Pyscreen.width_ratio, Pyscreen.height_ratio)
        pygame.display.flip()
        elapsed_ms = clock.tick(game.target_fps)
    game.finish_run(False)
    game.save_settings()
    pygame.quit()


if __name__ == "__main__":
    main()
