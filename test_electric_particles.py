import copy
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from Pyscreen import Vector
from roguelike import FPS, MAX_PARTICLES, GameWindow
from status_effects import apply_status, load_status_effects


def enemy(x):
    return SimpleNamespace(pos=Vector(x, 0), hp=100, max_hp=100, statuses={})


class ElectricParticleTests(unittest.TestCase):
    def setUp(self):
        self.game = GameWindow.__new__(GameWindow)
        self.game.particles = deque(maxlen=MAX_PARTICLES)
        self.definitions = load_status_effects()
        self.electric = copy.deepcopy(self.definitions["electric"])
        self.electric["damage_per_tick"] = 0
        self.electric["tick_seconds"] = 1 / FPS
        self.jump = self.electric["abilities"][0]
        self.jump.update(every_ticks=1, targets=2, chance_percent=100)
        self.source = enemy(0)
        apply_status(self.source, self.electric)

    def test_successful_jumps_travel_to_moving_targets_and_expire(self):
        first, second, outside = enemy(60), enemy(100), enemy(200)
        self.game.enemies = [self.source, first, second, outside]
        self.game.update_statuses()
        self.assertIn("electric", first.statuses)
        self.assertIn("electric", second.statuses)
        self.assertNotIn("electric", outside.statuses)
        self.assertEqual(len(self.game.particles), 2)
        particle = self.game.particles[0]
        self.assertEqual(particle.position().to_tuple(), (0, 0))
        for _ in range(particle.lifetime // 2):
            self.game.update_particles()
        first.pos = Vector(80, 20)
        self.assertEqual(particle.position().to_tuple(), (40, 10))
        self.assertEqual(particle.diameter(), 32)
        for _ in range(particle.lifetime // 2):
            self.game.update_particles()
        self.assertEqual(particle.position().to_tuple(), first.pos.to_tuple())
        self.game.update_particles()
        self.assertFalse(self.game.particles)

    def test_no_particle_if_electric_fails_even_when_other_status_spreads(self):
        target = enemy(60)
        self.game.enemies = [self.source, target]
        burn = self.definitions["burn"]
        self.source.statuses.clear()
        apply_status(self.source, burn)
        apply_status(self.source, self.electric)
        self.jump["chance_percent"] = 50
        with patch("status_effects.random.random", side_effect=[0.1, 0.9]):
            self.game.update_statuses()
        self.assertIn("burn", target.statuses)
        self.assertNotIn("electric", target.statuses)
        self.assertFalse(self.game.particles)

    def test_reapplication_to_existing_electric_emits_particle(self):
        target = enemy(60)
        apply_status(target, self.electric)
        self.game.enemies = [self.source, target]
        self.game.update_statuses()
        self.assertEqual(target.statuses["electric"].stacks, 2)
        self.assertEqual(len(self.game.particles), 2)


if __name__ == "__main__":
    unittest.main()
