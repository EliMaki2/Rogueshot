import json
import math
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
            player=SimpleNamespace(weapons=[self.weapon], fire_delay=1, reload_speed=100),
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

    def test_player_reload_upgrade_applies_to_all_weapons_and_stacks(self):
        definitions, _ = roguelike.load_weapon_data()
        player = roguelike.Player()
        self.assertEqual(player.reload_speed, 100)
        first = roguelike.Weapon(definitions[0])
        player.weapons = [first]
        self.game.player = player
        upgrade = next(item for item in roguelike.PLAYER_UPGRADES if item.name == "Reload Speed Up")
        upgrade.at_rarity("Uncommon").apply(self.game)
        upgrade.at_rarity("Uncommon").apply(self.game)
        self.assertAlmostEqual(player.reload_speed, 110.25)
        second = roguelike.Weapon(definitions[1])
        player.weapons.append(second)
        for weapon in player.weapons:
            weapon.definition["stats"]["reload_speed"] = 1
            weapon.ammo = 0
            weapon.reload_elapsed = 0
        specific = next(item for item in roguelike.weapon_upgrades(definitions)
                        if item.name == "Pistol: Tweaked Loader")
        specific.at_rarity("Common").apply(self.game)
        for _ in range(roguelike.RELOAD_DELAY_FRAMES + 49):
            self.tick(self.idle)
        self.assertEqual(first.ammo, 0)
        self.assertEqual(second.ammo, 0)
        self.tick(self.idle)
        self.assertEqual(first.ammo, first.definition["stats"]["magazine_size"])
        self.assertEqual(second.ammo, 0)
        for _ in range(5):
            self.tick(self.idle)
        self.assertEqual(second.ammo, second.definition["stats"]["magazine_size"])
        self.game.projectile_definitions = roguelike.load_weapon_data()[1]
        lines = roguelike.GameWindow.pause_item_stats(self.game, "Weapons", first.definition, 0)
        self.assertIn(f"Reload time: {1 / 1.1 / 1.1025:g} s", lines)

    def test_magazine_delay_reload_and_fire_again(self):
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 1)
        self.assertEqual(self.weapon.ammo_progress(self.game.player.reload_speed), 0.5)
        self.tick(self.aim)
        self.assertEqual(self.weapon.ammo, 0)
        self.assertEqual(self.weapon.ammo_progress(self.game.player.reload_speed), 0)
        for _ in range(roguelike.RELOAD_DELAY_FRAMES):
            self.tick(self.aim)
            self.assertEqual(self.weapon.ammo_progress(self.game.player.reload_speed), 0)
        self.assertEqual(self.game.shots, [(1, 1), (2, 1), (7, 2), (8, 2)])
        for _ in range(15):
            self.tick(self.aim)
        self.assertAlmostEqual(self.weapon.ammo_progress(self.game.player.reload_speed), 0.5)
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
        self.assertEqual(self.weapon.ammo_progress(self.game.player.reload_speed), 1)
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
            player=SimpleNamespace(weapons=[self.weapon], hp=100, max_hp=100, reload_speed=100,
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

    def test_hud_reload_progress_uses_player_speed(self):
        self.weapon.ammo = 0
        self.weapon.reload_elapsed = roguelike.RELOAD_DELAY_FRAMES + 15
        game = SimpleNamespace(
            width=1000, height=700, frames=0, kills=0,
            player=SimpleNamespace(weapons=[self.weapon], hp=100, max_hp=100, reload_speed=150,
                                   xp=0, xp_needed=lambda: 10, level=1),
            font=pygame.font.Font(None, 24),
            weapon_icons={"rocket": roguelike.create_sprite("weapons", "rocket", 0, 0)},
            cooldown_sprite=roguelike.create_sprite("weapons", "weapon_cooldown", 0, 0),
            ammo_sprite=roguelike.create_sprite("weapons", "weapon_ammo", 0, 0),
            draw_ability_hud=lambda surface: None,
        )
        with patch.object(game.ammo_sprite, "change_costume", wraps=game.ammo_sprite.change_costume) as change:
            roguelike.GameWindow.draw_hud(game, pygame.Surface((1000, 700)))
        change.assert_called_once_with(round(0.75 * (len(game.ammo_sprite.costumes) - 1)))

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


class WeaponRarityTests(unittest.TestCase):
    def setUp(self):
        self.definitions, self.projectiles = roguelike.load_weapon_data()
        self.pistol = roguelike.Weapon(self.definitions[0])
        self.other = roguelike.Weapon(self.definitions[3])
        self.game = SimpleNamespace(player=SimpleNamespace(weapons=[self.pistol, self.other]))
        self.upgrades = roguelike.weapon_upgrades(self.definitions)
        self.magazine = next(upgrade for upgrade in self.upgrades if upgrade.name == "Pistol: Extra Mag")
        self.multishot = next(upgrade for upgrade in self.upgrades if upgrade.name == "Pistol: Extra Barrel")

    def test_acquired_weapons_start_common_without_changing_offer_rarity(self):
        self.assertEqual(self.definitions[3]["rarity"], "Uncommon")
        self.assertEqual(self.other.definition["rarity"], "Common")
        self.assertEqual(self.other.upgrade_count, 0)

    def test_rarity_advancement_increases_base_stats_and_preserves_magazine_bonuses(self):
        stats = self.pistol.definition["stats"]
        initial = dict(stats)
        for _ in range(2):
            self.magazine.at_rarity("Common").apply(self.game)
        self.assertEqual(self.pistol.definition["rarity"], "Common")
        self.assertEqual(stats["magazine_size"], 18)
        self.magazine.at_rarity("Common").apply(self.game)
        self.assertEqual(self.pistol.definition["rarity"], "Uncommon")
        self.assertEqual(stats["magazine_size"], 27)
        self.assertAlmostEqual(stats["damage"], initial["damage"] * 1.5)
        self.assertAlmostEqual(stats["cooldown"], initial["cooldown"] / 1.5)
        self.assertAlmostEqual(stats["reload_speed"], initial["reload_speed"] / 1.5)
        self.assertEqual(self.other.upgrade_count, 0)
        self.assertEqual(self.other.definition["rarity"], "Common")
        for _ in range(5):
            self.magazine.at_rarity("Common").apply(self.game)
        self.assertEqual(self.pistol.definition["rarity"], "Rare")
        self.assertEqual(stats["magazine_size"], 27 + 24)

    def test_arcane_doubles_weapon_stats_and_blocks_only_that_weapons_upgrades(self):
        for _ in range(47):
            self.magazine.at_rarity("Common").apply(self.game)
        stats = self.pistol.definition["stats"]
        before = dict(stats)
        self.multishot.at_rarity("Rare").apply(self.game)
        self.assertEqual(self.pistol.definition["rarity"], "Arcane")
        self.assertEqual(self.pistol.upgrade_count, 48)
        self.assertAlmostEqual(stats["damage"], before["damage"] * 1.5 * 2)
        self.assertAlmostEqual(stats["cooldown"], before["cooldown"] / 1.5 / 2)
        self.assertAlmostEqual(stats["reload_speed"], before["reload_speed"] / 1.5 / 2)
        self.assertEqual(stats["magazine_size"], (before["magazine_size"] +
                         math.floor(12 * 1.5 ** 6 + 0.5) - math.floor(12 * 1.5 ** 5 + 0.5)) * 2)
        self.assertEqual(stats["projectile_speed"], before["projectile_speed"] * 2)
        self.assertEqual(stats["projectile_life"], before["projectile_life"] * 2)
        self.assertEqual(stats["multishot"], 2)
        self.assertFalse(self.magazine.available(self.game, 0))
        with self.assertRaises(ValueError):
            self.magazine.at_rarity("Common").apply(self.game)
        missile_upgrade = next(upgrade for upgrade in self.upgrades if upgrade.name == "Missile: Bigger Warhead")
        self.assertTrue(missile_upgrade.available(self.game, 0))

    def test_all_rarity_thresholds(self):
        for old_tier, tier, requirement in zip(roguelike.WEAPON_RARITIES, roguelike.WEAPON_RARITIES[1:],
                                                (3, 5, 7, 9, 11, 13)):
            for _ in range(requirement - 1):
                self.magazine.at_rarity("Common").apply(self.game)
            self.assertEqual(self.pistol.definition["rarity"], old_tier)
            self.magazine.at_rarity("Common").apply(self.game)
            self.assertEqual(self.pistol.definition["rarity"], tier)

    def test_each_weapon_has_its_own_progress(self):
        missile = next(upgrade for upgrade in self.upgrades if upgrade.name == "Missile: Bigger Warhead")
        for _ in range(3):
            self.magazine.at_rarity("Common").apply(self.game)
        for _ in range(2):
            missile.at_rarity("Common").apply(self.game)
        self.assertEqual(self.other.definition["rarity"], "Common")
        missile.at_rarity("Common").apply(self.game)
        self.assertEqual(self.other.definition["rarity"], "Uncommon")
        self.assertEqual(self.pistol.upgrade_count, 3)

    def test_multishot_affects_fired_projectiles_and_stats_display(self):
        self.multishot.at_rarity("Rare").apply(self.game)
        self.game.player.shots = 1
        self.game.player.pos = roguelike.Vector(0, 0)
        self.game.player.projectile_speed = 10
        self.game.player.projectile_life = 60
        self.game.player.damage = 10
        self.game.player.pierce = 0
        self.game.player.fire_delay = 24
        self.game.player.reload_speed = 100
        self.game.projectile_definitions = self.projectiles
        self.game.projectiles = []
        shot = self.pistol.definition["projectiles"][0]
        roguelike.GameWindow.fire_projectile_group(self.game, self.pistol, shot, roguelike.Vector(1, 0))
        self.assertEqual(len(self.game.projectiles), 2)
        lines = roguelike.GameWindow.pause_item_stats(self.game, "Weapons", self.pistol.definition, 0)
        self.assertTrue(any("Group 1: 2 bullet" in line for line in lines))

    def test_weapon_icons_have_seven_distinct_rarity_costumes(self):
        with (roguelike.DATA_DIR / "assets" / "sprite_sets" / "weapons.json").open(encoding="utf-8") as file:
            sprites = {sprite["name"]: sprite for sprite in json.load(file)["sprites"]}
        for icon in {definition["icon"] for definition in self.definitions}:
            with self.subTest(icon=icon):
                self.assertEqual([costume["name"] for costume in sprites[icon]["costumes"]],
                                 [rarity.lower() for rarity in roguelike.WEAPON_RARITIES])
                sprite = roguelike.create_sprite("weapons", icon, 0, 0)
                self.assertEqual(len(sprite.costumes), len(roguelike.WEAPON_RARITIES))
                images = {pygame.image.tobytes(image, "RGBA") for image in sprite.costumes}
                self.assertEqual(len(images), len(roguelike.WEAPON_RARITIES))

    def test_hud_uses_each_weapons_rarity_even_for_shared_icons(self):
        sniper = roguelike.Weapon(self.definitions[2])
        repulsor = roguelike.Weapon(self.definitions[6])
        repulsor.definition["rarity"] = "Arcane"
        icon = roguelike.create_sprite("weapons", "rifle", 0, 0)
        game = SimpleNamespace(
            width=1000, height=700, frames=0, kills=0,
            player=SimpleNamespace(weapons=[sniper, repulsor], hp=100, max_hp=100, reload_speed=100,
                                   xp=0, xp_needed=lambda: 10, level=1),
            font=pygame.font.Font(None, 24), weapon_icons={"rifle": icon},
            cooldown_sprite=roguelike.create_sprite("weapons", "weapon_cooldown", 0, 0),
            ammo_sprite=roguelike.create_sprite("weapons", "weapon_ammo", 0, 0),
            draw_ability_hud=lambda surface: None,
        )
        drawn = []
        with patch.object(roguelike, "draw_static_sprite",
                          side_effect=lambda sprite, surface: drawn.append(sprite.image) if sprite is icon else None):
            roguelike.GameWindow.draw_hud(game, pygame.Surface((1000, 700)))
        self.assertEqual(drawn, [icon.costumes[0], icon.costumes[-1]])


if __name__ == "__main__":
    unittest.main()
