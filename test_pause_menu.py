import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

import Pyscreen
from roguelike import Ability, GameWindow, Weapon, advance_screen_updates


class PauseMenuTests(unittest.TestCase):
    def setUp(self):
        self.game = GameWindow()
        Pyscreen.selected_window = self.game
        self.game.player.weapons = [Weapon(self.game.weapon_definitions[0])]
        self.game.player.abilities = [Ability(definition) for definition in self.game.ability_definitions[:2]]

    def key(self, key):
        self.game.event_loop(pygame.event.Event(pygame.KEYDOWN, key=key))

    def click(self, rect):
        pos = ((self.game.x + rect.centerx) * Pyscreen.width_ratio,
               (self.game.y + rect.centery) * Pyscreen.height_ratio)
        self.game.event_loop(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))

    def draw(self):
        self.game.draw_world(pygame.Surface((self.game.width, self.game.height)))

    def test_pause_freezes_game_and_restores_choice_state(self):
        self.game.state = "play"
        self.game.player.abilities[0].cooldown = 10
        self.key(pygame.K_ESCAPE)
        with patch.object(self.game, "tick") as tick:
            self.game.update_loop()
            tick.assert_not_called()
        self.assertEqual(self.game.frames, 0)
        self.assertEqual(self.game.player.abilities[0].cooldown, 10)
        self.key(pygame.K_ESCAPE)
        self.assertEqual(self.game.state, "play")

        self.game.state = "pick_player"
        choices = self.game.choices
        self.key(pygame.K_ESCAPE)
        self.key(pygame.K_1)
        self.key(pygame.K_ESCAPE)
        self.assertEqual(self.game.state, "pick_player")
        self.assertIs(self.game.choices, choices)

    def test_rebinding_swaps_controls_and_cancel(self):
        self.game.state = "play"
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.pause_tab_rects)["Settings"])
        self.draw()
        self.click(dict(self.game.binding_rects)["ability_1"])
        self.key(pygame.K_w)
        self.assertEqual(self.game.bindings["ability_1"], pygame.K_w)
        self.assertEqual(self.game.bindings["move_up"], pygame.K_SPACE)
        self.draw()
        self.click(dict(self.game.binding_rects)["ability_1"])
        self.game.event_loop(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(0, 0)))
        self.assertIsNone(self.game.rebinding_action)
        self.assertEqual(self.game.bindings["ability_1"], pygame.K_w)
        self.click(dict(self.game.binding_rects)["ability_1"])
        self.key(pygame.K_ESCAPE)
        self.assertEqual(self.game.bindings["ability_1"], pygame.K_ESCAPE)
        self.assertEqual(self.game.bindings["pause"], pygame.K_w)
        self.key(pygame.K_w)
        self.assertEqual(self.game.state, "play")
        self.game.reset()
        self.assertEqual(self.game.bindings["ability_1"], pygame.K_ESCAPE)

    def test_bound_key_activates_ability(self):
        self.game.rebind("ability_1", pygame.K_e)
        keys = {key: False for key in (pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d,
                                       pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN,
                                       *(self.game.bindings[f"ability_{i}"] for i in range(1, 4)))}
        keys[pygame.K_e] = True
        with patch("pygame.key.get_pressed", return_value=keys), \
             patch.object(self.game, "use_ability") as use, \
             patch.object(self.game, "spawn_enemies"), \
             patch.object(self.game, "update_enemies"), \
             patch.object(self.game, "update_projectiles"), \
             patch.object(self.game, "update_orbs"):
            self.game.tick()
        use.assert_called_once()
        self.assertIs(use.call_args.args[0], self.game.player.abilities[0])

    def test_enemy_pool_and_scroll(self):
        self.game.active_enemies = list(self.game.enemy_definitions)
        self.game.state = "play"
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.stats_tab_rects)["Enemies"])
        self.draw()
        self.assertGreater(self.game.pause_scroll_max, 0)
        self.game.event_loop(pygame.event.Event(pygame.MOUSEWHEEL, y=-100, x=0))
        self.assertEqual(self.game.pause_scroll, self.game.pause_scroll_max)
        self.draw()
        self.click(dict(self.game.stats_tab_rects)["Weapons"])
        self.assertEqual(self.game.pause_scroll, 0)

    def test_tab_switch_does_not_leave_hidden_ability_click_targets(self):
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.stats_tab_rects)["Abilities"])
        self.draw()
        ability_rect = self.game.pause_item_rects[0][1]
        self.click(dict(self.game.stats_tab_rects)["Weapons"])
        self.click(ability_rect)
        self.assertIsNone(self.game.pause_selected)
        self.assertIsNone(self.game.rebinding_action)

    def test_select_items_and_show_stats_and_previews(self):
        self.game.active_enemies = list(self.game.enemy_definitions)
        self.key(pygame.K_ESCAPE)
        for tab in ("Weapons", "Abilities", "Enemies"):
            self.draw()
            self.click(dict(self.game.stats_tab_rects)[tab])
            self.draw()
            self.click(self.game.pause_item_rects[0][1])
            self.draw()
            self.assertEqual(self.game.pause_selected, 0)
            definitions = {
                "Weapons": self.game.player.weapons,
                "Abilities": self.game.player.abilities,
                "Enemies": self.game.active_enemies,
            }
            item = definitions[tab][0]
            definition = item if tab == "Enemies" else item.definition
            stats = self.game.pause_item_stats(tab, definition, 0)
            if tab == "Weapons":
                self.assertIn("Damage per projectile: 10", stats)
                self.assertIn("Cooldown: 0.4 s", stats)
            elif tab == "Abilities":
                self.assertIn("Cooldown: 3 s", stats)
            else:
                self.assertIn("HP: 100%", stats)
                self.assertGreater(self.game.enemy_previews[definition["id"]].get_bounding_rect().width, 0)

    def test_detail_scrolls_without_moving_list(self):
        self.game = GameWindow(height=440)
        Pyscreen.selected_window = self.game
        self.game.active_enemies = list(self.game.enemy_definitions)
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.stats_tab_rects)["Enemies"])
        self.draw()
        self.game.event_loop(pygame.event.Event(pygame.MOUSEWHEEL, y=-100, x=0))
        self.draw()
        self.click(self.game.pause_item_rects[-1][1])
        self.draw()
        self.assertGreater(self.game.pause_detail_scroll_max, 0)
        detail_pos = ((self.game.x + self.game.pause_detail_rect.centerx) * Pyscreen.width_ratio,
                      (self.game.y + self.game.pause_detail_rect.centery) * Pyscreen.height_ratio)
        list_scroll = self.game.pause_scroll
        with patch("pygame.mouse.get_pos", return_value=detail_pos):
            self.game.event_loop(pygame.event.Event(pygame.MOUSEWHEEL, y=-1, x=0))
        self.assertEqual(self.game.pause_detail_scroll, min(60, self.game.pause_detail_scroll_max))
        self.assertEqual(self.game.pause_scroll, list_scroll)

    def test_special_weapon_and_enemy_stats(self):
        lance = next(item for item in self.game.weapon_definitions if item["id"] == "lance")
        self.game.player.pierce = 1
        stats = self.game.pause_item_stats("Weapons", lance, 0)
        self.assertIn("Pierce: 3, radius: 6", stats)
        self.assertIn("Group delay: 6 frames", stats)
        missile = next(item for item in self.game.weapon_definitions if item["id"] == "missile")
        self.assertIn("Seek range: 300, turn: 5 deg/frame", self.game.pause_item_stats("Weapons", missile, 0))
        juggernaut = next(item for item in self.game.enemy_definitions if item["id"] == "juggernaut")
        stats = self.game.pause_item_stats("Enemies", juggernaut, 0)
        self.assertIn("Regeneration: 2% HP / s", stats)
        self.assertIn("Dash: x3 every 200 frames", stats)
        self.assertTrue(all(preview.get_bounding_rect().width for preview in self.game.enemy_previews.values()))

    def test_remapped_movement_aim_and_choice(self):
        self.game.rebind("move_up", pygame.K_e)
        self.game.rebind("aim_right", pygame.K_f)
        keys = {key: False for key in self.game.bindings.values()}
        keys[pygame.K_e] = True
        keys[pygame.K_f] = True
        with patch("pygame.key.get_pressed", return_value=keys), \
             patch.object(self.game, "update_weapons") as update_weapons, \
             patch.object(self.game, "spawn_enemies"), \
             patch.object(self.game, "update_enemies"), \
             patch.object(self.game, "update_projectiles"), \
             patch.object(self.game, "update_orbs"):
            self.game.tick()
        self.assertLess(self.game.player.pos.y, 0)
        self.assertEqual(update_weapons.call_args.args[0].x, 1)
        self.game.rebind("choice_2", pygame.K_q)
        with patch.object(self.game, "choose") as choose:
            self.key(pygame.K_q)
        choose.assert_called_once_with(1)

    def test_settings_framerate_validation_and_persistence(self):
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.pause_tab_rects)["Settings"])
        self.draw()
        self.click(self.game.fps_input_rect)
        self.game.event_loop(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, unicode="1"))
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.target_fps, 60)
        self.assertTrue(self.game.editing_fps)
        self.key(pygame.K_BACKSPACE)
        for character in "144":
            self.game.event_loop(pygame.event.Event(pygame.KEYDOWN, key=ord(character), unicode=character))
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.target_fps, 144)
        self.assertFalse(self.game.editing_fps)
        self.game.reset()
        self.assertEqual(self.game.target_fps, 144)

    def test_fixed_updates_do_not_depend_on_render_rate(self):
        for elapsed in ([25] * 40, [10] * 100, [5] * 200):
            with self.subTest(render_frames=len(elapsed)), \
                 patch("Pyscreen.update_screen_loop") as update:
                accumulator = 0
                for interval in elapsed:
                    accumulator = advance_screen_updates(accumulator, interval)
                self.assertEqual(update.call_count, 60)
                self.assertEqual(accumulator, 0)

    def test_fixed_updates_advance_real_game_at_same_rate(self):
        keys = {key: False for key in self.game.bindings.values()}
        for intervals in ([25] * 40, [10] * 100, [5] * 200):
            self.game.reset()
            self.game.state = "play"
            ability = Ability(self.game.ability_definitions[0])
            ability.cooldown = 120
            self.game.player.abilities = [ability]
            with patch("pygame.key.get_pressed", return_value=keys), \
                 patch("Pyscreen.update_screen_loop", side_effect=self.game.update_loop), \
                 patch.object(self.game, "spawn_enemies"), \
                 patch.object(self.game, "update_enemies"), \
                 patch.object(self.game, "update_projectiles"), \
                 patch.object(self.game, "update_orbs"):
                accumulator = 0
                for interval in intervals:
                    accumulator = advance_screen_updates(accumulator, interval)
            self.assertEqual(self.game.frames, 60)
            self.assertEqual(ability.cooldown, 60)

    def test_fps_shortcut_can_be_rebound(self):
        self.game.state = "play"
        keys = {key: False for key in self.game.bindings.values()}
        keys.update({pygame.K_RETURN: True, pygame.K_KP_ENTER: False,
                     pygame.K_LSHIFT: True, pygame.K_TAB: True})
        self.game.update_fps_shortcut(keys)
        self.assertTrue(self.game.show_fps)
        self.game.update_fps_shortcut(keys)
        self.assertTrue(self.game.show_fps)
        self.game.rebind("fps", pygame.K_w)
        self.assertEqual(self.game.bindings["move_up"], pygame.K_TAB)
        keys[pygame.K_w] = False
        self.game.update_fps_shortcut(keys)
        keys[pygame.K_w] = True
        self.game.update_fps_shortcut(keys)
        self.assertFalse(self.game.show_fps)

    def test_run_buttons_resume_restart_and_quit(self):
        self.game.state = "play"
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.pause_tab_rects)["Run"])
        self.draw()
        self.click(dict(self.game.run_button_rects)["Resume"])
        self.assertEqual(self.game.state, "play")
        self.game.frames = 123
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.run_button_rects)["Restart"])
        self.draw()
        self.click(dict(self.game.run_button_rects)["Cancel"])
        self.assertEqual(self.game.frames, 123)
        self.draw()
        self.click(dict(self.game.run_button_rects)["Restart"])
        self.draw()
        self.click(dict(self.game.run_button_rects)["Confirm"])
        self.assertEqual(self.game.state, "pick_weapon")
        self.assertEqual(self.game.frames, 0)
        self.key(pygame.K_ESCAPE)
        self.draw()
        self.click(dict(self.game.pause_tab_rects)["Run"])
        self.draw()
        self.click(dict(self.game.run_button_rects)["Quit"])
        self.draw()
        self.click(dict(self.game.run_button_rects)["Confirm"])
        self.assertTrue(self.game.quit_requested)

    def test_choice_navigation_uses_rebound_movement_and_select(self):
        self.game.rebind("move_right", pygame.K_f)
        self.game.rebind("select", pygame.K_e)
        self.key(pygame.K_f)
        self.key(pygame.K_f)
        self.key(pygame.K_f)
        self.assertEqual(self.game.choice_selected, 2)
        with patch.object(self.game, "choose") as choose:
            self.key(pygame.K_e)
        choose.assert_called_once_with(2)
        self.game.start_level_up()
        self.assertEqual(self.game.choice_selected, 0)
        self.key(pygame.K_a)
        self.assertEqual(self.game.choice_selected, 0)
        with patch.object(self.game, "choose") as choose:
            self.key(pygame.K_e)
        choose.assert_called_once_with(0)

    def test_select_applies_highlighted_starting_weapon(self):
        self.game.player.weapons = []
        weapon_id = self.game.choices[1].definition["id"]
        self.key(pygame.K_d)
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.state, "play")
        self.assertEqual(self.game.player.weapons[-1].definition["id"], weapon_id)

    def test_keyboard_settings_scroll_rebind_and_framerate(self):
        self.key(pygame.K_ESCAPE)
        self.key(pygame.K_d)
        self.key(pygame.K_RETURN)
        self.key(pygame.K_s)
        self.key(pygame.K_RETURN)
        for character in "144":
            self.game.event_loop(pygame.event.Event(pygame.KEYDOWN, key=ord(character), unicode=character))
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.target_fps, 144)
        select_index = next(i for i, binding in enumerate(self.game.bindings) if binding == "select") + 1
        for _ in range(select_index):
            self.key(pygame.K_s)
        self.draw()
        self.assertGreater(self.game.pause_scroll, 0)
        self.assertIn("select", dict(self.game.binding_rects))
        self.key(pygame.K_RETURN)
        self.key(pygame.K_e)
        self.assertEqual(self.game.bindings["select"], pygame.K_e)
        self.key(pygame.K_e)
        self.key(pygame.K_e)
        self.assertIsNone(self.game.rebinding_action)

    def test_digit_select_and_movement_can_set_framerate(self):
        self.game.rebind("select", pygame.K_1)
        self.key(pygame.K_ESCAPE)
        self.key(pygame.K_d)
        self.key(pygame.K_1)
        self.key(pygame.K_s)
        self.key(pygame.K_1)
        self.key(pygame.K_d)
        self.key(pygame.K_w)
        self.game.event_loop(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, unicode="1"))
        self.assertEqual(self.game.target_fps, 71)
        self.assertFalse(self.game.editing_fps)

    def test_keyboard_stats_item_and_detail_scrolling(self):
        self.game = GameWindow(height=440)
        Pyscreen.selected_window = self.game
        self.game.active_enemies = list(self.game.enemy_definitions)
        self.key(pygame.K_ESCAPE)
        self.key(pygame.K_s)
        self.key(pygame.K_d)
        self.key(pygame.K_d)
        self.key(pygame.K_RETURN)
        self.key(pygame.K_s)
        for _ in self.game.active_enemies[1:]:
            self.key(pygame.K_s)
        self.draw()
        self.assertGreater(self.game.pause_scroll, 0)
        self.assertEqual(self.game.pause_focus, ("items", len(self.game.active_enemies) - 1))
        self.key(pygame.K_RETURN)
        self.draw()
        self.assertGreater(self.game.pause_detail_scroll_max, 0)
        self.key(pygame.K_d)
        self.key(pygame.K_s)
        self.assertGreater(self.game.pause_detail_scroll, 0)
        self.key(pygame.K_a)
        self.assertEqual(self.game.pause_focus[0], "items")

    def test_keyboard_run_confirmation_and_death_restart(self):
        self.game.state = "play"
        self.key(pygame.K_ESCAPE)
        self.key(pygame.K_d)
        self.key(pygame.K_d)
        self.key(pygame.K_RETURN)
        self.key(pygame.K_s)
        self.key(pygame.K_s)
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.run_confirmation, "Restart")
        self.key(pygame.K_s)
        self.key(pygame.K_RETURN)
        self.assertIsNone(self.game.run_confirmation)
        self.key(pygame.K_s)
        self.key(pygame.K_s)
        self.key(pygame.K_RETURN)
        self.key(pygame.K_RETURN)
        self.assertTrue(self.game.quit_requested)
        self.game.state = "dead"
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.state, "pick_weapon")


if __name__ == "__main__":
    unittest.main()
