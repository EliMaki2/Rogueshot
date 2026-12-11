import random
import unittest
from unittest.mock import patch

import pygame

import roguelike
from Pyscreen import Sprite, Vector


class ProjectileCollisionTests(unittest.TestCase):
    def setUp(self):
        image = pygame.Surface((32, 24))
        sprites = {
            "body": Sprite(image, 0, 0, hitboxes=[pygame.Rect(2, 1, 28, 22)], scale=1.5),
            "head": Sprite(image, 0, 0, hitboxes=[pygame.Rect(-5, 0, 38, 24)], scale=2),
        }
        self.enemy = roguelike.Enemy(Vector(-50, 40), 100, 1, 1, sprites)

    def exact_hit(self, start, end, radius):
        hits = []
        for index, part in enumerate(("head", "body")):
            sprite = self.enemy.sprites[part]
            sprite.rotation = self.enemy.rotation
            time = roguelike.sprite_hit_time(sprite, self.enemy.part_center(part), start, end, radius)
            if time is not None:
                hits.append((time, index, part))
        return min(hits) if hits else None

    def test_swept_hits_match_exact_collision_at_various_angles(self):
        rng = random.Random(12345)
        for angle in (0, 45, 90, 180, 270):
            self.enemy.rotation = angle
            for _ in range(400):
                start = Vector(rng.uniform(-160, 60), rng.uniform(-70, 150))
                end = Vector(start.x + rng.uniform(-100, 100), start.y + rng.uniform(-100, 100))
                radius = rng.uniform(0, 12)
                self.assertEqual(self.enemy.projectile_hit(start, end, radius),
                                 self.exact_hit(start, end, radius))

    def test_fast_projectile_crossing_enemy_is_not_skipped(self):
        self.enemy.rotation = 37
        start, end = Vector(-300, 40), Vector(200, 40)
        hit = self.enemy.projectile_hit(start, end, 5)
        self.assertIsNotNone(hit)
        self.assertEqual(hit, self.exact_hit(start, end, 5))

    def test_projectile_grazes_extended_head_hitbox(self):
        tangent = Vector(13, 40)
        hit = self.enemy.projectile_hit(tangent, tangent, 5)
        self.assertIsNotNone(hit)
        self.assertEqual(hit, self.exact_hit(tangent, tangent, 5))
        miss = Vector(13.01, 40)
        self.assertIsNone(self.enemy.projectile_hit(miss, miss, 5))

    def test_distant_projectiles_skip_detailed_hitboxes(self):
        with patch("roguelike.sprite_hit_time", wraps=roguelike.sprite_hit_time) as hit_time:
            for y in range(220):
                self.enemy.pos = Vector(500, y * 100)
                self.assertIsNone(self.enemy.projectile_hit(Vector(0, 0), Vector(10, 0), 5))
            hit_time.assert_not_called()


if __name__ == "__main__":
    unittest.main()
