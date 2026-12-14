import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

import roguelike


class WeaponMagazineTests(unittest.TestCase):
    def setUp(self):
        definitions, _ = roguelike.load_weapon_data()
        definition = next(item for item in definitions if item["id"] == "lance")
        definition["stats"].update(magazine_size=2, reload_speed=0.5, cooldown=100)
        self.weapon = roguelike.Weapon(definition)
        self.game = SimpleNamespace(
            player=SimpleNamespace(weapons=[self.weapon], fire_delay=1),
            frames=0,
            shots=[],
        )
        self.game.fire = lambda weapon, direction: roguelike.GameWindow.fire(self.game, weapon, direction)
        self.game.fire_projectile_group = lambda weapon, shot, direction: self.game.shots.append(
            (self.game.frames, shot["count"])
        )
        self.aim = roguelike.Vector(1, 0)
        self.idle = roguelike.Vector(0, 0)

    def tick(self, aim):
        self.game.frames += 1
        roguelike.GameWindow.update_weapons(self.game, aim)

    def test_magazine_delay_reload_and_fire_again(self):
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 1)
        self.assertEqual(self.weapon.ammo_progress, 0.5)
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 0)
        self.assertEqual(self.weapon.ammo_progress, 0)
        for _ in range(roguelike.RELOAD_DELAY_FRAMES):
            self.tick(self.aim)
            self.assertEqual(self.weapon.ammo_progress, 0)
        self.assertEqual(self.game.shots, [(1, 1), (2, 1), (7, 2), (8, 2)])
        for _ in range(15):
            self.tick(self.aim)
        self.assertAlmostEqual(self.weapon.ammo_progress, 0.5)
        self.assertEqual(len(self.game.shots), 4)
        for _ in range(14):
            self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 0)
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 1)
        self.assertEqual(self.game.shots[-1], (38, 1))

    def test_reload_advances_without_aim_and_clears_cooldown(self):
        self.weapon.ammo = 1
        self.game.player.fire_delay = 1000
        self.tick(self.aim)
        for _ in range(roguelike.RELOAD_DELAY_FRAMES + 30):
            self.tick(self.idle)
        self.assertEqual(self.weapon.ammo, 2)
        self.assertEqual(self.weapon.ammo_progress, 1)
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 1)

    def test_delayed_projectile_is_held_during_reload(self):
        self.weapon.ammo = 1
        self.weapon.definition["projectiles"][1]["delay_frames"] = 10
        self.tick(self.aim)
        for _ in range(roguelike.RELOAD_DELAY_FRAMES + 29):
            self.tick(self.idle)
        self.assertEqual(self.game.shots, [(1, 1)])
        self.tick(self.idle)
        self.assertEqual(self.game.shots, [(1, 1), (37, 2)])

    def test_hud_draws_ammo_and_reload_progress(self):
        game = SimpleNamespace(
            width=1000, height=700, frames=0, kills=0,
            player=SimpleNamespace(weapons=[self.weapon], hp=100, max_hp=100,
                                   xp=0, xp_needed=lambda: 10, level=1),
            font=pygame.font.Font(None, 24),
            weapon_icons={"rocket": roguelike.create_sprite("weapons", "rocket", 0, 0)},
            cooldown_sprite=roguelike.create_sprite("weapons", "weapon_cooldown", 0, 0),
            ammo_sprite=roguelike.create_sprite("weapons", "weapon_ammo", 0, 0),
            draw_ability_hud=lambda surface: None,
        )
        surface = pygame.Surface((game.width, game.height))
        x = round(game.width / 2 - 2.5 * 60 - 16)
        y = round(game.height - 36 - 8 - 22)
        roguelike.GameWindow.draw_hud(game, surface)
        self.assertEqual(surface.get_at((x + 25, y))[:3], (80, 255, 120))
        game.ammo_sprite.costumes[16].fill((15, 30, 45, 255), (0, 0, 16, 4))
        self.weapon.ammo = 1
        roguelike.GameWindow.draw_hud(game, surface)
        self.assertEqual(surface.get_at((x + 10, y + 1))[:3], (15, 30, 45))
        self.assertEqual(surface.get_at((x + 25, y))[:3], (20, 60, 30))
        self.weapon.ammo = 0
        self.weapon.reload_elapsed = 0
        roguelike.GameWindow.draw_hud(game, surface)
        self.assertEqual(surface.get_at((x + 10, y))[:3], (20, 60, 30))
        self.weapon.reload_elapsed = roguelike.RELOAD_DELAY_FRAMES + 15
        roguelike.GameWindow.draw_hud(game, surface)
        self.assertEqual(surface.get_at((x + 10, y + 1))[:3], (15, 30, 45))
        self.assertEqual(surface.get_at((x + 25, y))[:3], (20, 60, 30))

    def test_invalid_magazine_and_reload_values_are_rejected(self):
        definitions, _ = roguelike.load_weapon_data()
        for stat, value in (("magazine_size", 0), ("magazine_size", 1.5),
                            ("magazine_size", True), ("reload_speed", 0),
                            ("reload_speed", float("inf")), ("reload_speed", True)):
            with self.subTest(stat=stat, value=value):
                original = definitions[0]["stats"][stat]
                definitions[0]["stats"][stat] = value
                with patch.object(roguelike.json, "load", side_effect=[definitions, []]):
                    with self.assertRaisesRegex(ValueError, stat):
                        roguelike.load_weapon_data()
                definitions[0]["stats"][stat] = original


if __name__ == "__main__":
    unittest.main()
