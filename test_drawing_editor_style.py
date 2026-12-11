import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from assets.pygame_drawing_saver import Editor


class DrawingEditorStyleTests(unittest.TestCase):
    def setUp(self):
        self.editor = Editor()

    def tearDown(self):
        pygame.quit()

    def test_sliders_drag_and_typed_channels_apply(self):
        editor = self.editor
        editor.edit_style()
        editor.draw_dialog()
        slider = editor.color_slider_rect(editor.dialog_box(), 0)
        editor.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=slider.topleft))
        editor.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=(slider.right + 30, slider.centery)))
        editor.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1,
                                               pos=(slider.right + 30, slider.centery)))
        self.assertEqual(editor.dialog["fields"][0][1], "255")
        editor.focus_field(1)
        editor.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="42"))
        editor.draw_dialog()
        editor.focus_field(2)
        editor.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="0"))
        editor.submit_dialog()
        self.assertEqual(editor.color, [255, 42, 0])
        self.assertIsNone(editor.dialog)

    def test_shape_validation_and_cancel_preserve_original(self):
        editor = self.editor
        shape = {"type": "line", "color": [1, 2, 3], "width": 1}
        editor.edit_style(shape)
        editor.dialog["fields"][0][1] = "256"
        editor.submit_dialog()
        self.assertIn("0 to 255", editor.dialog["hint"])
        editor.dialog["fields"][0][1] = "7"
        editor.dialog["fields"][3][1] = "0"
        editor.submit_dialog()
        self.assertIn("at least 1", editor.dialog["hint"])
        self.assertEqual(shape["color"], [1, 2, 3])
        self.assertFalse(editor.dirty)
        editor.close_dialog()
        self.assertEqual(shape["width"], 1)
        editor.edit_style(shape)
        editor.dialog["fields"][0][1] = "7"
        editor.submit_dialog()
        self.assertEqual(shape["color"], [7, 2, 3])
        self.assertTrue(editor.dirty)

    def test_invalid_text_can_be_replaced_with_slider(self):
        editor = self.editor
        editor.edit_style()
        editor.dialog["fields"][0][1] = ""
        editor.draw_dialog()
        slider = editor.color_slider_rect(editor.dialog_box(), 0)
        editor.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                               pos=(slider.left, slider.centery)))
        editor.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1,
                                               pos=(slider.left - 10, slider.centery)))
        self.assertEqual(editor.dialog["fields"][0][1], "0")
        editor.submit_dialog()
        self.assertEqual(editor.color[0], 0)


if __name__ == "__main__":
    unittest.main()
