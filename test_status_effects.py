import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pygame

from Pyscreen import Vector
from roguelike import FPS, EnemyBuffs, GameWindow, Projectile, load_weapon_data, status_overlay_image
from status_effects import apply_status, load_status_effects, stat_multiplier


def enemy(x=0, hp=100):
    return SimpleNamespace(pos=Vector(x, 0), vel=Vector(0, 0), hp=hp, max_hp=hp,
                           statuses={}, tier=0, xp_mult=1, definition=None, damage=10)


class StatusEffectsTests(unittest.TestCase):
    def setUp(self):
        self.definitions = load_status_effects()
        self.definitions["burn"].update(duration_seconds=4, max_stacks=3)
        self.game = GameWindow.__new__(GameWindow)
        self.game.player = SimpleNamespace(pos=Vector(0, 0), invuln=0, radius=16, hp=100)
        self.game.enemies = []
        self.game.enemy_buffs = EnemyBuffs()
        self.game.orbs = []
        self.game.kills = 0
        self.game.status_definitions = self.definitions

    def advance(self, frames):
        for _ in range(frames):
            self.game.update_statuses()

    def test_projectile_stacks_refresh_and_lasting_expiry(self):
        target = enemy()
        self.game.enemies = [target]
        projectile = SimpleNamespace(damage=1, vel=Vector(1, 0),
                                     definition={"knockback": 0, "statuses": ["burn"]})
        self.game.damage_enemy(target, projectile)
        self.advance(FPS)
        self.game.damage_enemy(target, projectile)
        self.game.damage_enemy(target, projectile)
        self.game.damage_enemy(target, projectile)
        self.assertEqual(target.statuses["burn"].stacks, 3)
        self.assertEqual(target.hp, 94)
        self.advance(FPS * 4)
        self.assertEqual(target.hp, 70)
        self.assertEqual(target.statuses["burn"].stacks, 2)
        self.advance(FPS * 4)
        self.assertEqual(target.statuses["burn"].stacks, 1)
        self.advance(FPS * 4)
        self.assertNotIn("burn", target.statuses)

    def test_timed_stat_modifiers_stack_and_expire(self):
        target = enemy()
        self.game.enemies = [target]
        definition = copy.deepcopy(self.definitions["confusion"])
        definition["max_stacks"] = 2
        definition["stats"][0]["percent"] = -50
        apply_status(target, definition)
        apply_status(target, definition)
        self.assertEqual(stat_multiplier(target, "damage"), 1)
        self.advance(FPS // 2)
        self.assertEqual(stat_multiplier(target, "damage"), 0.25)
        self.advance(FPS // 4)
        self.assertEqual(stat_multiplier(target, "damage"), 1)

    def test_active_stacks_compound_and_lasting_removes_one_multiplier(self):
        target = enemy()
        self.game.enemies = [target]
        definition = copy.deepcopy(self.definitions["contagion"])
        definition["max_stacks"] = 2
        definition["stats"][0]["percent"] = 90
        definition["abilities"] = [{"type": "lasting"}]
        definition["duration_seconds"] = 1
        apply_status(target, definition)
        self.assertAlmostEqual(stat_multiplier(target, "speed"), 0.9)
        apply_status(target, definition)
        self.assertAlmostEqual(stat_multiplier(target, "speed"), 0.81)
        self.advance(FPS)
        self.assertAlmostEqual(stat_multiplier(target, "speed"), 0.9)
        self.advance(FPS)
        self.assertEqual(stat_multiplier(target, "speed"), 1)

    def test_different_status_modifiers_compound_including_zero(self):
        target = enemy()
        first = copy.deepcopy(self.definitions["contagion"])
        first["max_stacks"] = 2
        first["stats"][0]["percent"] = 90
        second = copy.deepcopy(self.definitions["burn"])
        second["stats"] = [{"stat": "speed", "percent": 50, "when": "active"}]
        apply_status(target, first)
        apply_status(target, first)
        apply_status(target, second)
        self.assertAlmostEqual(stat_multiplier(target, "speed"), 0.405)
        second["stats"][0]["percent"] = 0
        self.assertEqual(stat_multiplier(target, "speed"), 0)

    def test_jumping_spreads_every_status_to_nearest_living_targets(self):
        source, near, far, outside = enemy(), enemy(10), enemy(20), enemy(200)
        self.game.enemies = [source, far, outside, near]
        apply_status(source, self.definitions["contagion"])
        apply_status(source, self.definitions["burn"])
        apply_status(source, self.definitions["burn"])
        self.advance(FPS * 2)
        for target in (near, far):
            self.assertEqual(set(target.statuses), {"burn", "contagion"})
            self.assertEqual(target.statuses["burn"].stacks, 1)
        self.assertEqual(outside.statuses, {})

    def test_splash_projectile_applies_status_to_direct_and_splash_hits(self):
        direct, splash = enemy(0), enemy(10)
        direct.projectile_hit = lambda *args: (0, 1, "body")
        splash.projectile_hit = lambda *args: None
        self.game.enemies = [direct, splash]
        definition = {"pierce": 0, "radius": 1, "knockback": 0, "splash_radius": 20,
                      "statuses": ["burn"]}
        projectile = Projectile(Vector(-1, 0), Vector(1, 0), 1, 1, 20, 0, definition,
                                {"movement": "straight"}, 1)
        self.game.projectiles = [projectile]
        self.game.update_projectiles()
        self.assertIn("burn", direct.statuses)
        self.assertIn("burn", splash.statuses)

    def test_projectile_rolls_each_status_independently_for_each_enemy(self):
        direct, splash = enemy(0), enemy(10)
        direct.projectile_hit = lambda *args: (0, 1, "body")
        splash.projectile_hit = lambda *args: None
        self.game.enemies = [direct, splash]
        definition = {"pierce": 0, "radius": 1, "knockback": 0, "splash_radius": 20,
                      "statuses": [
                          {"id": "burn", "chance_percent": 50, "duration_percent": 200, "stacks": 2},
                          {"id": "confusion", "chance_percent": 50, "duration_percent": 50, "stacks": 1}]}
        self.game.projectiles = [Projectile(Vector(-1, 0), Vector(1, 0), 1, 1, 20, 0,
                                            definition, {"movement": "straight"}, 1)]
        with patch("status_effects.random.random", side_effect=[0.49, 0.5, 0.5, 0.49]):
            self.game.update_projectiles()
        self.assertEqual(set(direct.statuses), {"burn"})
        self.assertEqual(direct.statuses["burn"].stacks, 2)
        self.assertEqual(direct.statuses["burn"].remaining, 8)
        self.assertEqual(set(splash.statuses), {"confusion"})
        self.assertEqual(splash.statuses["confusion"].remaining, 2)

    def test_chance_boundaries_stack_cap_and_longer_duration_refresh(self):
        target = enemy()
        self.game.enemies = [target]
        definition = self.definitions["burn"]
        with patch("status_effects.random.random", side_effect=AssertionError("unexpected roll")):
            self.assertFalse(apply_status(target, definition, chance_percent=0))
            self.assertTrue(apply_status(target, definition, stacks=10, duration_percent=200))
        status = target.statuses["burn"]
        self.assertEqual(status.stacks, 3)
        self.advance(FPS)
        with patch("status_effects.random.random", return_value=0.8):
            self.assertFalse(apply_status(target, definition, chance_percent=50, duration_percent=500))
        self.assertAlmostEqual(status.remaining, 7)
        apply_status(target, definition, duration_percent=50)
        self.assertAlmostEqual(status.remaining, 7)
        self.assertAlmostEqual(status.duration, 7)
        self.advance(FPS * 7)
        self.assertEqual(status.stacks, 2)
        self.assertAlmostEqual(status.remaining, 7)
        apply_status(target, definition, duration_percent=200)
        self.assertEqual(status.remaining, 8)

    def test_jumping_uses_configured_rolls_duration_and_stacks(self):
        source, target = enemy(), enemy(10)
        self.game.enemies = [source, target]
        definition = copy.deepcopy(self.definitions["contagion"])
        definition["abilities"][0].update(chance_percent=50, duration_percent=200, stacks=3)
        apply_status(source, definition)
        apply_status(source, self.definitions["burn"])
        with patch("status_effects.random.random", side_effect=[0.8, 0.2]):
            self.advance(FPS * 2)
        self.assertEqual(set(target.statuses), {"burn"})
        self.assertEqual(target.statuses["burn"].stacks, 3)
        self.assertEqual(target.statuses["burn"].remaining, 8)

    def test_invalid_application_settings_are_rejected(self):
        definition = self.definitions["burn"]
        for settings in ({"chance_percent": -1}, {"chance_percent": 101},
                         {"duration_percent": 0}, {"duration_percent": float("inf")},
                         {"stacks": 0}, {"stacks": True}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                apply_status(enemy(), definition, **settings)

    def test_projectile_definitions_validate_status_applications(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "weapons.json").write_text((root / "weapons.json").read_text(encoding="utf-8"),
                                               encoding="utf-8")
            projectiles = json.loads((root / "projectiles.json").read_text(encoding="utf-8"))
            projectiles[0]["statuses"] = [
                {"id": "burn", "chance_percent": 30, "duration_percent": 150, "stacks": 2},
                "confusion"]
            projectile_path = path / "projectiles.json"
            projectile_path.write_text(json.dumps(projectiles), encoding="utf-8")
            with patch("roguelike.DATA_DIR", path):
                _, loaded = load_weapon_data()
                self.assertEqual(loaded[projectiles[0]["id"]]["statuses"], projectiles[0]["statuses"])
                projectiles[0]["statuses"][0]["chance_percent"] = 101
                projectile_path.write_text(json.dumps(projectiles), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "invalid status application"):
                    load_weapon_data()
                projectiles[0]["statuses"] = ["burn", {"id": "burn"}]
                projectile_path.write_text(json.dumps(projectiles), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "duplicate status ID"):
                    load_weapon_data()

    def test_jumping_configuration_rejects_invalid_application_settings(self):
        definitions = copy.deepcopy(list(self.definitions.values()))
        contagion = next(item for item in definitions if item["id"] == "contagion")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "statuses.json"
            for key, value in (("chance_percent", -1), ("duration_percent", 0), ("stacks", 0)):
                with self.subTest(key=key):
                    ability = contagion["abilities"][0]
                    original = ability[key]
                    ability[key] = value
                    path.write_text(json.dumps(definitions), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "invalid jumping application"):
                        load_status_effects(path)
                    ability[key] = original

    def test_confusion_refreshes_target_only_at_configured_ticks(self):
        target = enemy()
        self.game.enemies = [target]
        apply_status(target, self.definitions["confusion"])
        status = target.statuses["confusion"]
        with patch("roguelike.random.uniform", side_effect=[1, 2, 3, 4]):
            self.game.update_confusion_target(status)
            self.game.player.pos = Vector(100, 100)
            self.advance(FPS - 1)
            self.assertEqual(status.target.to_tuple(), (1, 2))
            self.advance(1)
            self.assertEqual(status.target.to_tuple(), (103, 104))

    def test_tick_kill_uses_normal_death_and_does_not_spread(self):
        target, neighbor = enemy(hp=1), enemy(1)
        self.game.enemies = [target, neighbor]
        apply_status(target, self.definitions["burn"])
        self.advance(FPS)
        self.assertEqual(self.game.kills, 1)
        self.assertEqual(len(self.game.orbs), 1)
        self.assertEqual(self.game.enemies, [neighbor])

    def test_active_speed_modifier_affects_movement_and_expires(self):
        target = enemy(100)
        target.speed, target.friction, target.radius, target.age = 2, 0.9, 10, 0
        self.game.enemies = [target]
        self.game.width = self.game.height = 640
        definition = copy.deepcopy(self.definitions["contagion"])
        definition["stats"][0]["percent"] = -100
        definition["duration_seconds"] = 1
        apply_status(target, definition)
        self.game.update_enemies()
        self.assertGreater(target.vel.x, 0)
        self.advance(FPS)
        self.assertEqual(stat_multiplier(target, "speed"), 1)

    def test_maximum_health_clamps_on_application_and_buff_expiry(self):
        target = enemy()
        self.game.enemies = [target]
        definition = copy.deepcopy(self.definitions["contagion"])
        definition["stats"] = [{"stat": "hp", "percent": 50, "when": "active"}]
        self.game.status_definitions["contagion"] = definition
        projectile = SimpleNamespace(damage=0, vel=Vector(0, 0),
                                     definition={"knockback": 0, "statuses": ["contagion"]})
        self.game.damage_enemy(target, projectile)
        self.assertEqual(target.hp, 50)
        target.statuses.clear()
        definition["stats"][0]["percent"] = 200
        definition["duration_seconds"] = 1
        apply_status(target, definition)
        target.hp = 150
        self.advance(FPS)
        self.assertEqual(target.hp, 100)

    def test_xp_drop_modifier_applies_on_death(self):
        target = enemy()
        target.tier = 3
        definition = copy.deepcopy(self.definitions["burn"])
        definition["stats"] = [{"stat": "xp_drop", "percent": 50, "when": "active"}]
        apply_status(target, definition)
        self.game.kill(target)
        self.assertEqual(self.game.orbs[0].value, 2)

    def test_overlay_surface_is_half_opacity(self):
        game = GameWindow(width=640, height=480)
        image = status_overlay_image(game.status_overlays["burn"], (32, 32))
        self.assertEqual(image.get_alpha(), 128)
        self.assertGreater(image.get_at((16, 16)).a, 0)
        surface = pygame.Surface((32, 32))
        surface.fill((0, 0, 0))
        surface.blit(image, (0, 0))
        self.assertAlmostEqual(surface.get_at((16, 16)).r, 128, delta=1)


if __name__ == "__main__":
    unittest.main()
