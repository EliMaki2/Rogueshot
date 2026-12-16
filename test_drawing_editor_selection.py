import copy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from assets.pygame_drawing_saver import Editor


class DrawingEditorSelectionTests(unittest.TestCase):
    def setUp(self):
        self.editor = Editor()
        self.shapes = [
            {"type": "rect", "points": [[2, 2], [12, 12]], "color": [1, 2, 3], "width": 0},
            {"type": "rect", "points": [[18, 2], [28, 12]], "color": [4, 5, 6], "width": 1},
            {"type": "line", "points": [[2, 20], [12, 20]], "color": [7, 8, 9], "width": 2},
        ]
        self.editor.data = {"sprites": [{"size": [32, 32], "costumes": [{"shapes": self.shapes}]}]}
        self.editor.tool = "select"
        self.editor.update_view()

    def tearDown(self):
        pygame.quit()

    def mouse(self, event_type, pos, button=1):
        self.editor.handle_event(pygame.event.Event(event_type, pos=pos, button=button))

    def shift_click(self, point):
        pos = self.editor.screen_point(point, True)
        with patch("pygame.key.get_mods", return_value=pygame.KMOD_SHIFT):
            self.mouse(pygame.MOUSEBUTTONDOWN, pos)
            self.mouse(pygame.MOUSEBUTTONUP, pos)

    def test_shift_click_adds_and_removes_shapes_including_handles(self):
        self.shift_click([2, 2])
        self.assertIs(self.editor.selected_shape, self.shapes[0])
        self.shift_click([18, 5])
        self.assertEqual(len(self.editor.multi), 2)
        self.assertIsNone(self.editor.selected_shape)
        self.shift_click([2, 2])
        self.assertIs(self.editor.selected_shape, self.shapes[1])
        self.assertEqual(self.editor.multi, [])
        self.shift_click([18, 5])
        self.assertEqual(self.editor.selection_shapes(), [])
        self.assertFalse(self.editor.dirty)

    def test_shift_drag_pans_without_toggling_selection(self):
        self.editor.zoom = 2
        self.editor.update_view()
        self.editor.selected_shape = self.shapes[0]
        start = self.editor.screen_point([11, 10], True)
        end = (start[0] + 30, start[1] + 10)
        center = self.editor.view_center[:]
        with patch("pygame.key.get_mods", return_value=pygame.KMOD_SHIFT):
            self.mouse(pygame.MOUSEBUTTONDOWN, start)
            self.editor.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(30, 10), buttons=(1, 0, 0)))
            self.mouse(pygame.MOUSEBUTTONUP, end)
        self.assertNotEqual(self.editor.view_center, center)
        self.assertIs(self.editor.selected_shape, self.shapes[0])
        self.assertFalse(self.editor.dirty)

    def test_group_context_edit_updates_only_selected_shapes(self):
        self.shift_click([5, 5])
        self.shift_click([18, 5])
        pos = self.editor.screen_point([5, 5], True)
        self.mouse(pygame.MOUSEBUTTONDOWN, pos, button=3)
        self.editor.menu["items"][0][1]()
        self.assertEqual(self.editor.dialog["title"], "Edit shapes")
        self.editor.dialog["submit"](["20", "30", "40", "3"])
        self.assertEqual([shape["color"] for shape in self.shapes], [[20, 30, 40], [20, 30, 40], [7, 8, 9]])
        self.assertEqual([shape["width"] for shape in self.shapes], [3, 3, 2])
        self.assertIsNot(self.shapes[0]["color"], self.shapes[1]["color"])
        self.assertTrue(self.editor.dirty)

    def test_shift_selected_group_can_still_be_moved(self):
        self.shift_click([5, 5])
        self.shift_click([18, 5])
        start = self.editor.screen_point([5, 5], True)
        end = self.editor.screen_point([7, 7], True)
        self.mouse(pygame.MOUSEBUTTONDOWN, start)
        self.editor.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(0, 0), buttons=(1, 0, 0)))
        self.mouse(pygame.MOUSEBUTTONUP, end)
        self.assertEqual(self.shapes[0]["points"], [[4, 4], [14, 14]])
        self.assertEqual(self.shapes[1]["points"], [[20, 4], [30, 14]])
        self.assertTrue(self.editor.dirty)

    def test_group_edit_rejects_zero_width_when_line_selected_atomically(self):
        self.editor.multi = [self.shapes[0], self.shapes[2]]
        before = copy.deepcopy(self.shapes)
        self.editor.open_menu((400, 200), self.shapes[0])
        self.editor.menu["items"][0][1]()
        with self.assertRaisesRegex(ValueError, "Line thickness"):
            self.editor.dialog["submit"](["10", "20", "30", "0"])
        self.assertEqual(self.shapes, before)
        self.assertFalse(self.editor.dirty)

    def test_context_edit_unselected_shape_does_not_change_selection(self):
        self.editor.multi = self.shapes[:2]
        self.editor.open_menu((400, 200), self.shapes[2])
        self.editor.menu["items"][0][1]()
        self.editor.dialog["submit"](["10", "20", "30", "1"])
        self.assertEqual(self.shapes[0]["color"], [1, 2, 3])
        self.assertEqual(self.shapes[1]["color"], [4, 5, 6])
        self.assertEqual(self.shapes[2]["color"], [10, 20, 30])


if __name__ == "__main__":
    unittest.main()
