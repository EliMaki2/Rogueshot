import unittest
from types import SimpleNamespace

from roguelike import Ability, AbilityChoice, GameWindow, LevelUpChoice, MAX_ABILITIES


def ability_definition(ability_id):
    return {"id": ability_id, "name": ability_id.title(), "description": "",
            "rarity": "Common", "icon": ability_id, "cooldown_frames": 60}


class AbilitySlotTests(unittest.TestCase):
    def test_new_ability_uses_the_selected_empty_slot(self):
        game = SimpleNamespace(player=SimpleNamespace(abilities=[None] * MAX_ABILITIES))
        choice = AbilityChoice(ability_definition("dash"), {"dash": None})

        choice.apply(game, 2)

        self.assertIsNone(game.player.abilities[0])
        self.assertIsNone(game.player.abilities[1])
        self.assertEqual(game.player.abilities[2].definition["id"], "dash")

    def test_moving_ability_swaps_slots_and_can_move_into_an_empty_slot(self):
        game = GameWindow.__new__(GameWindow)
        first = Ability(ability_definition("dash"))
        second = Ability(ability_definition("nova"))
        game.player = SimpleNamespace(abilities=[first, None, second])

        game.move_ability(0, 2)
        self.assertEqual(game.player.abilities, [second, None, first])

        game.move_ability(2, 1)
        self.assertEqual(game.player.abilities, [second, first, None])

    def test_acquiring_ability_applies_the_level_choice_after_slot_selection(self):
        game = GameWindow.__new__(GameWindow)
        game.player = SimpleNamespace(abilities=[None] * MAX_ABILITIES)
        enemy_choice = SimpleNamespace(applied=False)
        enemy_choice.apply = lambda _game: setattr(enemy_choice, "applied", True)
        level_choice = LevelUpChoice(
            AbilityChoice(ability_definition("dash"), {"dash": None}), enemy_choice)
        game.pending_ability_choice = None
        game.ability_choice_slot_rects = []
        game.ability_slot_selected = 0
        game.state = "pick_player"
        game.choices = [level_choice]

        game.choose(0)

        self.assertEqual(game.state, "pick_ability_slot")
        self.assertIsNone(game.player.abilities[1])
        self.assertFalse(enemy_choice.applied)

        game.choose_ability_slot(1)

        self.assertEqual(game.player.abilities[1].definition["id"], "dash")
        self.assertTrue(enemy_choice.applied)
        self.assertEqual(game.state, "play")
        self.assertEqual(game.choices, [])
        self.assertIsNone(game.pending_ability_choice)


if __name__ == "__main__":
    unittest.main()
