import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import roguelike


class UpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = roguelike.GameWindow()

    def setUp(self):
        self.game.player.weapons = [roguelike.Weapon(self.game.weapon_definitions[0])]
        self.game.player.abilities = []

    def test_min_tier_and_per_tier_values(self):
        multishot = next(u for u in roguelike.PLAYER_UPGRADES if u.name == "Multishot")
        self.assertEqual(multishot.min_index, roguelike.RARITY_INDEX["Rare"])
        with self.assertRaises(ValueError):
            multishot.at_rarity("Common")
        self.assertEqual(multishot.at_rarity("Legendary").value, 2)

    def test_specific_upgrades_require_owned_item(self):
        game = self.game
        weapon_id = game.player.weapons[0].definition["id"]
        ability = game.ability_definitions[0]
        legendary = len(roguelike.RARITIES) - 1
        for _ in range(30):
            game.start_level_up()
            for choice in game.choices:
                name = choice.player_choice.name
                for other in game.weapon_definitions:
                    if other["id"] != weapon_id:
                        self.assertFalse(name.startswith(other["name"] + ":"))
                self.assertFalse(name.startswith(ability["name"] + ":"))
        upgrade = next(u for u in game.player_upgrades if u.name.startswith(ability["name"] + ":"))
        self.assertFalse(upgrade.available(game, legendary))
        game.player.abilities = [roguelike.Ability(ability)]
        self.assertTrue(upgrade.available(game, legendary))

    def test_weapon_and_ability_upgrades_change_only_owned_copy(self):
        game = self.game
        weapon = game.player.weapons[0]
        base = game.weapon_definitions[0]["stats"]["damage"]
        upgrade = next(u for u in game.player_upgrades if u.name == f"{weapon.definition['name']}: Damage")
        upgrade.at_rarity("Common").apply(game)
        self.assertAlmostEqual(weapon.definition["stats"]["damage"], base * 1.10)
        self.assertEqual(game.weapon_definitions[0]["stats"]["damage"], base)

        definition = next(d for d in game.ability_definitions if d["type"] == "dash")
        ability = roguelike.Ability(definition)
        game.player.abilities = [ability]
        recharge = next(u for u in game.player_upgrades if u.name == "Dash: Recharge speed")
        recharge.at_rarity("Uncommon").apply(game)
        self.assertLess(ability.cooldown_total, definition["cooldown_frames"])
        self.assertEqual(ability.cooldown_total, ability.definition["cooldown_frames"])


if __name__ == "__main__":
    unittest.main()
