import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

import roguelike
from assets.sprite_sets import load_sprite


class AbilityIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = roguelike.GameWindow()
        cls.surface = pygame.Surface((cls.game.width, cls.game.height))

    def test_icons_load_and_draw_in_hud_and_choices(self):
        game = self.game
        for definition in game.ability_definitions:
            with self.subTest(ability=definition["id"]):
                images, _ = load_sprite("player_effects", definition["icon"])
                self.assertGreater(images[0].get_bounding_rect().width, 0)
                ability = roguelike.Ability(definition)
                game.player.abilities = [ability]
                icon = game.ability_icons[definition["icon"]]
                for cooldown in (0, ability.cooldown_total / 2, ability.cooldown_total):
                    ability.cooldown = cooldown
                    with patch.object(roguelike, "draw_static_sprite",
                                      wraps=roguelike.draw_static_sprite) as draw:
                        game.draw_ability_hud(self.surface)
                    self.assertTrue(any(call.args[0] is icon for call in draw.call_args_list))

                choice = roguelike.AbilityChoice(definition, game.ability_icons)
                enemy = roguelike.ENEMY_BUFFS[0].at_rarity(choice.rarity)
                game.state = "pick_player"
                game.choices = [roguelike.LevelUpChoice(choice, enemy)] * 3
                with patch.object(roguelike, "draw_static_sprite",
                                  wraps=roguelike.draw_static_sprite) as draw:
                    game.draw_choices(self.surface)
                self.assertEqual(sum(call.args[0] is icon for call in draw.call_args_list), 3)


if __name__ == "__main__":
    unittest.main()
