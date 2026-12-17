import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import roguelike
import pygame


class WeaponRarityProgressionTests(unittest.TestCase):
    def setUp(self):
        definitions, _ = roguelike.load_weapon_data()
        self.weapon = roguelike.Weapon(definitions[0])
        self.other = roguelike.Weapon(definitions[1])
        self.game = SimpleNamespace(player=SimpleNamespace(weapons=[self.weapon, self.other]))
        upgrades = roguelike.weapon_upgrades(definitions)
        self.magazine = next(upgrade for upgrade in upgrades if upgrade.name == "Pistol: Extra Mag")
        self.trigger = next(upgrade for upgrade in upgrades if upgrade.name == "Pistol: Quick Trigger")

    def test_points_match_actual_upgrade_rarity(self):
        for rarity, points in (("Common", 1), ("Uncommon", 2), ("Rare", 3),
                               ("Epic", 4), ("Legendary", 5)):
            with self.subTest(rarity=rarity):
                weapon = roguelike.Weapon(self.weapon.definition)
                self.game.player.weapons = [weapon]
                self.magazine.at_rarity(rarity).apply(self.game)
                self.assertEqual(weapon.upgrade_count, points)
        self.game.player.weapons = [self.weapon]
        self.trigger.at_rarity("Uncommon").apply(self.game)
        self.assertEqual(self.weapon.upgrade_count, 2)

    def test_overflow_is_carried_and_weapons_progress_independently(self):
        self.magazine.at_rarity("Legendary").apply(self.game)
        self.assertEqual(self.weapon.definition["rarity"], "Uncommon")
        self.assertEqual(self.weapon.upgrade_count, 5)
        self.assertEqual(self.other.definition["rarity"], "Common")
        self.magazine.at_rarity("Rare").apply(self.game)
        self.assertEqual(self.weapon.definition["rarity"], "Rare")
        self.assertEqual(self.weapon.upgrade_count, 8)

    def test_arcane_with_overflow_doubles_stats_once_and_blocks_upgrades(self):
        for _ in range(9):
            self.magazine.at_rarity("Legendary").apply(self.game)
        self.assertEqual(self.weapon.definition["rarity"], "Mythical")
        stats = self.weapon.definition["stats"]
        before = dict(stats)
        self.magazine.at_rarity("Legendary").apply(self.game)
        self.assertEqual(self.weapon.upgrade_count, 50)
        self.assertEqual(self.weapon.definition["rarity"], "Arcane")
        self.assertAlmostEqual(stats["damage"], before["damage"] * 3)
        self.assertAlmostEqual(stats["cooldown"], before["cooldown"] / 3)
        self.assertEqual(stats["projectile_speed"], before["projectile_speed"] * 2)
        self.assertFalse(self.magazine.available(self.game, 0))
        with self.assertRaises(ValueError):
            self.magazine.at_rarity("Common").apply(self.game)

    def test_progress_costumes_cover_every_point_and_rarity(self):
        names = ("uncommon", "rare", "epic", "legendary", "mithical", "arcane")
        for name, requirement in zip(names, (3, 5, 7, 9, 11, 13)):
            self.assertEqual(self.weapon.progress_costume(), "empty")
            for progress in range(1, requirement):
                self.weapon.record_upgrade(1)
                self.assertEqual(self.weapon.progress_costume(), f"{name}{progress}")
            self.weapon.record_upgrade(1)
        self.assertIsNone(self.weapon.progress_costume())

    def test_hud_draws_overlay_for_each_weapon_but_not_arcane(self):
        self.magazine.at_rarity("Legendary").apply(self.game)
        definitions, _ = roguelike.load_weapon_data()
        arcane = roguelike.Weapon(definitions[2])
        arcane.record_upgrade(48)
        self.game.player.weapons.append(arcane)
        window = roguelike.GameWindow()
        window.player.weapons = self.game.player.weapons
        overlay = window.weapon_progress_sprite
        drawn = []

        def capture(sprite, surface):
            if sprite is overlay:
                drawn.append((sprite.image, sprite.x, sprite.y, sprite.scale_x))

        with patch.object(roguelike, "draw_static_sprite", side_effect=capture):
            window.draw_hud(pygame.Surface((window.width, window.height)))
        self.assertEqual(len(drawn), 2)
        self.assertIs(drawn[0][0], overlay.costumes[window.weapon_progress_costumes["rare2"]])
        self.assertIs(drawn[1][0], overlay.costumes[window.weapon_progress_costumes["empty"]])
        self.assertEqual(drawn[1][1] - drawn[0][1], min(76, (window.width - 16) / roguelike.MAX_WEAPONS))
        self.assertEqual(drawn[0][2], drawn[1][2])
        self.assertEqual(drawn[0][3], drawn[1][3])


if __name__ == "__main__":
    unittest.main()
