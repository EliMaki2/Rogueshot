import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

import Pyscreen
from Pyscreen import Vector
from roguelike import GameWindow, Orb, FPS, ORB_LIFETIME, ORB_MERGE_DISTANCE


class OrbMergingTests(unittest.TestCase):
    def setUp(self):
        self.player = SimpleNamespace(
            pos=Vector(1000, 1000), pickup_range=70, radius=16, speed=4,
            xp=0, level=1, xp_needed=lambda: 8,
        )
        self.game = SimpleNamespace(player=self.player, orbs=[], start_level_up=Mock())

    def update(self):
        GameWindow.update_orbs(self.game)

    def test_nearby_orbs_merge_across_cell_boundaries(self):
        distance = ORB_MERGE_DISTANCE
        self.game.orbs = [
            Orb(Vector(-1, 0), 2),
            Orb(Vector(1, 0), 3),
            Orb(Vector(-1, distance), 4),
            Orb(Vector(100, 100), 5),
        ]
        self.update()
        self.assertEqual([orb.value for orb in self.game.orbs], [9, 5])
        self.assertEqual(self.player.xp, 0)

    def test_orbs_outside_distance_do_not_merge(self):
        distance = ORB_MERGE_DISTANCE
        self.game.orbs = [Orb(Vector(0, 0), 2), Orb(Vector(distance, 1), 3)]
        self.update()
        self.assertEqual([orb.value for orb in self.game.orbs], [2, 3])

    def test_merged_orb_awards_full_experience(self):
        self.game.orbs = [Orb(Vector(0, 0), 3), Orb(Vector(1, 0), 7)]
        self.update()
        self.player.pos = Vector(0, 0)
        self.update()
        self.assertEqual(self.game.orbs, [])
        self.assertEqual(self.player.xp, 2)
        self.assertEqual(self.player.level, 2)
        self.game.start_level_up.assert_called_once()

    def test_orb_expires_after_full_lifetime(self):
        orb = Orb(Vector(0, 0), 3)
        self.game.orbs = [orb]
        for _ in range(ORB_LIFETIME - 1):
            self.update()
        self.assertEqual(orb.lifetime, 1)
        self.assertEqual(self.game.orbs, [orb])
        self.update()
        self.assertEqual(self.game.orbs, [])
        self.assertEqual(self.player.xp, 0)

    def test_merge_resets_lifetime_in_either_order(self):
        for old_first in (True, False):
            with self.subTest(old_first=old_first):
                old = Orb(Vector(0, 0), 3)
                old.lifetime = 2
                new = Orb(Vector(1, 0), 7)
                self.game.orbs = [old, new] if old_first else [new, old]
                self.update()
                self.assertEqual(len(self.game.orbs), 1)
                self.assertEqual(self.game.orbs[0].value, 10)
                self.assertEqual(self.game.orbs[0].lifetime, ORB_LIFETIME)

    def test_flashing_only_in_final_eighth(self):
        game = GameWindow()
        orb = Orb(Vector(100, 100), 1)
        game.orbs = [orb]
        surface = pygame.Surface((game.width, game.height))
        for lifetime, visible in ((ORB_LIFETIME // 8 + FPS // 4, True),
                                  (ORB_LIFETIME // 8, True),
                                  (ORB_LIFETIME // 8 - 1, False),
                                  (ORB_LIFETIME // 8 - FPS // 4, False),
                                  (ORB_LIFETIME // 8 - FPS // 4 - 1, True)):
            with self.subTest(lifetime=lifetime):
                orb.lifetime = lifetime
                with patch("roguelike.draw_static_sprite") as draw:
                    game.draw_world(surface)
                orb_draws = [call for call in draw.call_args_list if call.args[0] is game.orb_sprite]
                self.assertEqual(bool(orb_draws), visible)

    def test_paused_game_does_not_age_orbs(self):
        game = GameWindow()
        game.orbs = [Orb(Vector(100, 100), 1)]
        game.state = "paused"
        with patch.object(Pyscreen, "selected_window", game):
            game.update_loop()
        self.assertEqual(game.orbs[0].lifetime, ORB_LIFETIME)


if __name__ == "__main__":
    unittest.main()
