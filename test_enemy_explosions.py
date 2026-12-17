import random
import unittest
from collections import deque
from types import SimpleNamespace

from assets.sprite_sets import load_sprite
from Pyscreen import Vector
from roguelike import (EXPLOSION_FRAMES, MAX_PARTICLES, EnemyBuffs, GameWindow,
                       expanding_ring_hits)


def explosive_enemy(x=0):
    return SimpleNamespace(
        pos=Vector(x, 0), vel=Vector(0, 0), hp=10, max_hp=10, speed=0, friction=0.9,
        damage=10, radius=14, age=0, tier=0, xp_mult=1, statuses={},
        definition={"movement": {"type": "chase"}, "abilities": [
            {"type": "explode_on_death", "radius": 100, "damage_percent": 200}]})


class EnemyExplosionTests(unittest.TestCase):
    def setUp(self):
        self.game = GameWindow.__new__(GameWindow)
        self.game.frames = 0
        self.game.player = SimpleNamespace(pos=Vector(80, 0), radius=10, hp=100, invuln=0)
        self.game.enemies = []
        self.game.enemy_explosions = []
        self.game.particles = deque(maxlen=MAX_PARTICLES)
        self.game.particle_random = random.Random(1)
        self.game.enemy_buffs = EnemyBuffs()
        blast = load_sprite("particles", "blast")[0][0]
        self.game.blast_ring_ratio = (blast.get_bounding_rect().right / blast.get_width() - 0.5)
        self.game.orbs = []
        self.game.kills = 0
        self.game.width = self.game.height = 640

    def advance_explosion(self, previous_pos=None):
        self.game.frames += 1
        self.game.update_enemy_explosions(previous_pos or self.game.player.pos)

    def test_self_destruct_threshold_and_delayed_damage(self):
        target = explosive_enemy()
        self.game.enemies = [target]
        self.game.player.pos = Vector(80.01, 0)
        self.game.update_enemies()
        self.assertEqual(self.game.enemies, [target])
        self.game.player.pos = Vector(80, 0)
        self.game.update_enemies()
        self.assertFalse(self.game.enemies)
        self.assertEqual((self.game.kills, len(self.game.orbs)), (1, 1))
        self.assertEqual(self.game.player.hp, 100)
        self.game.update_enemy_explosions(self.game.player.pos)
        self.assertEqual(self.game.player.hp, 100)
        for _ in range(21):
            self.advance_explosion()
        self.assertEqual(self.game.player.hp, 100)
        self.advance_explosion()
        self.assertEqual(self.game.player.hp, 80)
        for _ in range(EXPLOSION_FRAMES):
            self.game.player.invuln = 0
            self.advance_explosion()
        self.assertEqual(self.game.player.hp, 80)
        self.assertFalse(self.game.enemy_explosions)

    def test_killed_enemy_explosion_respects_invulnerability_and_can_be_escaped(self):
        self.game.kill(explosive_enemy())
        self.game.player.invuln = 30
        for _ in range(22):
            self.advance_explosion()
        self.assertEqual(self.game.player.hp, 100)
        self.game.player.invuln = 0
        self.game.player.pos = Vector(200, 0)
        self.advance_explosion(Vector(200, 0))
        for _ in range(EXPLOSION_FRAMES):
            self.advance_explosion()
        self.assertEqual(self.game.player.hp, 100)

    def test_instant_ring_contact_and_visual_particle_limit(self):
        self.game.player.pos = Vector(0, 0)
        self.game.kill(explosive_enemy())
        for _ in range(MAX_PARTICLES + 1):
            self.game.emit_trail(Vector(1, 0), Vector(1, 0))
        self.game.update_enemy_explosions(self.game.player.pos)
        self.assertEqual(self.game.player.hp, 80)
        self.assertEqual(len(self.game.enemy_explosions), 1)

    def test_full_size_ring_can_hit_at_outer_boundary(self):
        self.game.player.pos = Vector(200 * self.game.blast_ring_ratio + 10, 0)
        self.game.kill(explosive_enemy())
        for _ in range(EXPLOSION_FRAMES - 1):
            self.advance_explosion()
        self.assertEqual(self.game.player.hp, 100)
        self.advance_explosion()
        self.assertEqual(self.game.player.hp, 80)
        self.assertEqual(self.game.enemy_explosions[0].diameter(), 200)

    def test_fast_crossing_deals_damage(self):
        self.game.player.pos = Vector(200, 0)
        self.game.kill(explosive_enemy())
        for _ in range(10):
            self.advance_explosion()
        self.game.player.pos = Vector(0, 0)
        self.advance_explosion(Vector(200, 0))
        self.assertEqual(self.game.player.hp, 80)

    def test_nova_emits_blast_and_preserves_damage_and_knockback(self):
        self.game.player.damage = 10
        target = explosive_enemy(95)
        target.hp = 100
        self.game.enemies = [target]
        ability = SimpleNamespace(definition={"type": "nova", "radius": 100, "damage": 20, "knockback": 10})
        self.game.use_ability(ability, Vector(0, 0))
        blast = next(p for p in self.game.particles if p.kind == "blast")
        self.assertEqual((blast.pos.to_tuple(), blast.size), ((80, 0), 200))
        self.assertEqual(target.hp, 80)
        self.assertEqual(target.vel.to_tuple(), (10, 0))
        self.game.player.pos = Vector(1000, 0)
        self.game.enemies = []
        self.game.use_ability(ability, Vector(0, 0))
        self.assertEqual([p.pos.to_tuple() for p in self.game.particles if p.kind == "blast"],
                         [(80, 0), (1000, 0)])
        initial_diameter = blast.diameter()
        for _ in range(EXPLOSION_FRAMES // 2):
            self.game.update_particles()
        self.assertGreater(blast.diameter(), initial_diameter)
        for _ in range(EXPLOSION_FRAMES // 2):
            self.game.update_particles()
        self.assertFalse(any(p.kind == "blast" for p in self.game.particles))

    def test_fast_crossing_and_moving_away(self):
        center = Vector(0, 0)
        self.assertTrue(expanding_ring_hits(Vector(10, 0), Vector(100, 0), center, 40, 45, 5))
        self.assertFalse(expanding_ring_hits(Vector(50, 0), Vector(100, 0), center, 40, 45, 5))
        self.assertFalse(expanding_ring_hits(Vector(0, 0), Vector(10, 0), center, 40, 45, 5))


if __name__ == "__main__":
    unittest.main()
