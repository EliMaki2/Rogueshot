"""A small editor for set-scoped sprite drawing commands."""

import copy
import json
import math

import pygame

if __package__:
    from . import sprite_sets
else:
    import sprite_sets


WINDOW_SIZE = (1060, 720)
CANVAS = pygame.Rect(300, 137, 742, 540)
BG = (32, 35, 42)
PANEL = (46, 50, 60)
TEXT = (235, 238, 244)
ACCENT = (86, 150, 210)


class Editor:
    def __init__(self):
        pygame.init()
        self.window = pygame.display.set_mode(WINDOW_SIZE)
        pygame.display.set_caption("Sprite set editor")
        self.font = pygame.font.Font(None, 22)
        self.small = pygame.font.Font(None, 19)
        self.clock = pygame.time.Clock()
        self.data = None
        self.saved_name = None
        self.sprite_index = 0
        self.costume_index = 0
        self.offsets = {"sets": 0, "sprites": 0, "costumes": 0}
        self.tool = "polygon"
        self.clipboard = None
        self.hover_shape = None
        self.menu = None
        self.color = [255, 255, 255]
        self.width = 0
        self.points = []
        self.drag_start = None
        self.selected_shape = None
        self.handle_drag = None
        self.multi = []
        self.move_targets = []
        self.marquee = None
        self.pan_drag = None
        self.zoom = 1.0
        self.view_center = None
        self.view_key = None
        self.show_grid = False
        self.dirty = False
        self.message = "Create or select a set to begin."
        self.dialog = None
        self.buttons = []
        self.running = True
        self.canvas_rect = pygame.Rect(0, 0, 0, 0)

    @property
    def sprite(self):
        sprites = self.data["sprites"] if self.data else []
        return sprites[self.sprite_index] if 0 <= self.sprite_index < len(sprites) else None

    @property
    def costume(self):
        sprite = self.sprite
        return sprite["costumes"][self.costume_index] if sprite else None

    def notify_error(self, error):
        self.message = str(error)
        self.open_dialog("Error", [], lambda values: None, str(error), confirm="OK")

    def open_dialog(self, title, fields, submit, hint="", confirm="Apply", extra=None):
        self.dialog = {
            "title": title, "fields": [[label, str(value)] for label, value in fields],
            "submit": submit, "hint": hint, "confirm": confirm, "extra": extra,
            "active": 0, "replace": True,
        }
        pygame.key.start_text_input()

    def close_dialog(self):
        self.dialog = None
        pygame.key.stop_text_input()

    def guarded(self, action):
        if self.dirty:
            self.open_dialog("Discard unsaved changes?", [], lambda values: action(),
                             "Save first to keep your changes.", confirm="Discard")
        else:
            action()

    def clear_drawing(self):
        self.points = []
        self.drag_start = None
        self.selected_shape = None
        self.handle_drag = None
        self.multi = []
        self.move_targets = []
        self.marquee = None
        self.hover_shape = None
        self.menu = None

    def load(self, name):
        self.data = sprite_sets.load_set(name)
        self.saved_name = name
        self.sprite_index = self.costume_index = 0
        self.offsets["sprites"] = self.offsets["costumes"] = 0
        self.dirty = False
        self.clear_drawing()
        self.message = f"Loaded {name}."

    def new_set(self):
        def create(values):
            name = sprite_sets.valid_name(values[0])
            if name.casefold() in (existing.casefold() for existing in sprite_sets.list_sets()):
                raise ValueError(f"Set already exists: {name}")
            self.data = {"version": 1, "name": name, "sprites": []}
            self.saved_name = None
            self.sprite_index = self.costume_index = 0
            self.dirty = True
            self.clear_drawing()
            self.message = "New set created. Save to persist it."
        self.guarded(lambda: self.open_dialog("New set", [("Name", "")], create))

    def rename_set(self):
        if self.data is None:
            return
        def rename(values):
            name = sprite_sets.valid_name(values[0])
            if name != self.saved_name and name in sprite_sets.list_sets():
                raise ValueError(f"Set already exists: {name}")
            self.data["name"] = name
            self.dirty = True
        self.open_dialog("Rename set", [("Name", self.data["name"])], rename)

    def delete_set(self):
        if self.data is None:
            return
        def delete(values):
            if self.saved_name is not None:
                sprite_sets.set_path(self.saved_name).unlink()
            self.data = None
            self.saved_name = None
            self.dirty = False
            self.clear_drawing()
            self.message = "Set deleted."
        self.open_dialog("Delete set?", [], delete, "This permanently deletes the saved set.", confirm="Delete")

    def save(self):
        if self.data is None:
            return
        self.saved_name = sprite_sets.save_set(self.data, previous_name=self.saved_name)
        self.dirty = False
        self.message = f"Saved {self.saved_name}."

    def edit_sprite(self, new=False):
        if self.data is None or (not new and self.sprite is None):
            return
        sprite = self.sprite
        fields = [("Name", "" if new else sprite["name"]),
                  ("Width", "64" if new else sprite["size"][0]),
                  ("Height", "64" if new else sprite["size"][1]),
                  ("Hitboxes: x,y,w,h; ...", "" if new else
                   "; ".join(",".join(map(str, box)) for box in sprite["hitboxes"]))]

        def apply(values):
            name = sprite_sets.valid_name(values[0])
            size = [int(values[1]), int(values[2])]
            hitboxes = [[int(part.strip()) for part in box.split(",")]
                        for box in values[3].split(";") if box.strip()]
            candidate = copy.deepcopy(self.data)
            if new:
                candidate["sprites"].append({"name": name, "size": size, "hitboxes": hitboxes,
                                              "costumes": [{"name": "default", "shapes": []}]})
            else:
                candidate["sprites"][self.sprite_index].update(name=name, size=size, hitboxes=hitboxes)
            sprite_sets.validate_set(candidate)
            self.data = candidate
            if new:
                self.sprite_index = len(candidate["sprites"]) - 1
                self.costume_index = 0
            self.clear_drawing()
            self.dirty = True
        self.open_dialog("New sprite" if new else "Edit sprite", fields, apply,
                         "Names: letters, digits, _ or -. Hitboxes may be empty.")

    def delete_sprite(self):
        if self.sprite is None:
            return
        def delete(values):
            del self.data["sprites"][self.sprite_index]
            self.sprite_index = max(0, min(self.sprite_index, len(self.data["sprites"]) - 1))
            self.costume_index = 0
            self.clear_drawing()
            self.dirty = True
        self.open_dialog("Delete sprite?", [], delete, "All its costumes will be deleted.", confirm="Delete")

    def edit_costume(self, new=False):
        if self.sprite is None:
            return
        def apply(values):
            name = sprite_sets.valid_name(values[0])
            candidate = copy.deepcopy(self.data)
            costumes = candidate["sprites"][self.sprite_index]["costumes"]
            if new:
                costumes.append({"name": name, "shapes": []})
            else:
                costumes[self.costume_index]["name"] = name
            sprite_sets.validate_set(candidate)
            self.data = candidate
            if new:
                self.costume_index = len(costumes) - 1
            self.clear_drawing()
            self.dirty = True
        self.open_dialog("New costume" if new else "Rename costume",
                         [("Name", "" if new else self.costume["name"])], apply)

    def delete_costume(self):
        if self.costume is None:
            return
        if len(self.sprite["costumes"]) == 1:
            raise ValueError("A sprite must retain at least one costume.")
        def delete(values):
            del self.sprite["costumes"][self.costume_index]
            self.costume_index = min(self.costume_index, len(self.sprite["costumes"]) - 1)
            self.clear_drawing()
            self.dirty = True
        self.open_dialog("Delete costume?", [], delete, "Its shapes will be deleted.", confirm="Delete")

    def edit_style(self, shape=None, shapes=None):
        color = self.color if shape is None else shape["color"]
        width = self.width if shape is None else shape["width"]
        targets = [] if shape is None else (shapes if shapes is not None else [shape])
        def apply(values):
            try:
                new_color = [int(value.strip()) for value in values[:3]]
            except ValueError:
                raise ValueError("Color must be three integers from 0 to 255.")
            if any(not 0 <= channel <= 255 for channel in new_color):
                raise ValueError("Color must be three integers from 0 to 255.")
            new_width = int(values[3])
            if not 0 <= new_width <= 2048:
                raise ValueError("Thickness must be between 0 and 2048.")
            if new_width == 0 and (any(item["type"] == "line" for item in targets)
                                   if shape is not None else self.tool == "line"):
                raise ValueError("Line thickness must be at least 1.")
            if shape is None:
                self.color, self.width = new_color, new_width
            else:
                for item in targets:
                    item["color"], item["width"] = new_color[:], new_width
                self.dirty = True
        title = "Drawing style" if shape is None else ("Edit shapes" if len(targets) > 1 else "Edit shape")
        hint = ("Applies all fields to selection; 0 fills, lines require at least 1."
                if len(targets) > 1 else "Thickness 0 fills shapes; lines require at least 1.")
        self.open_dialog(title,
                         list(zip(("Red", "Green", "Blue"), color)) + [("Thickness", width)],
                         apply, hint)
        self.dialog["color_sliders"] = True
        self.dialog["slider_drag"] = None

    def selection_shapes(self):
        if self.multi:
            return list(self.multi)
        return [self.selected_shape] if self.selected_shape is not None else []

    def delete_shapes(self, shapes):
        shapes = [s for s in shapes if self.shape_index(s) is not None]
        if not shapes:
            return
        self.costume["shapes"][:] = [s for s in self.costume["shapes"]
                                     if not any(s is t for t in shapes)]
        self.clear_drawing()
        self.dirty = True
        self.message = f"Deleted {len(shapes)} shape(s)."

    def select_tool(self, name):
        self.tool = name
        self.clear_drawing()
        if name == "line" and self.width == 0:
            self.width = 1
            self.message = "Line thickness set to 1; use Style to change it."

    def add_shape(self, points, kind=None, width=None):
        shape = {"type": kind or self.tool, "points": points, "color": self.color[:],
                 "width": self.width if width is None else width}
        sprite_sets._validate_shape(shape)
        self.costume["shapes"].append(shape)
        self.dirty = True
        self.clear_drawing()

    def add_pixel(self, point):
        self.add_shape([point[:], point[:], point[:]], "polygon", 0)

    def copy_shape(self):
        group = self.selection_shapes()
        if not group:
            self.message = "Select a shape to copy."
            return
        self.clipboard = copy.deepcopy(group)
        self.message = f"Copied {len(group)} shape(s)."

    def paste_shape(self):
        if not self.clipboard:
            self.message = "Nothing to paste."
        elif self.costume is None:
            self.message = "Select a sprite and costume to paste into."
        else:
            shapes = copy.deepcopy(self.clipboard)
            for shape in shapes:
                sprite_sets._validate_shape(shape)
            self.costume["shapes"].extend(shapes)
            self.clear_drawing()
            if len(shapes) == 1:
                self.selected_shape = shapes[0]
            else:
                self.multi = shapes
            self.dirty = True
            self.message = f"Pasted {len(shapes)} shape(s)."

    def shape_index(self, shape):
        for index, item in enumerate(self.costume["shapes"]):
            if item is shape:
                return index
        return None

    def reorder_shapes(self, shapes, mode):
        items = self.costume["shapes"]
        before = list(items)
        chosen = [s for s in items if any(s is t for t in shapes)]
        if mode in ("top", "bottom"):
            rest = [s for s in items if not any(s is t for t in chosen)]
            items[:] = rest + chosen if mode == "top" else chosen + rest
        else:
            step = 1 if mode == "up" else -1
            for shape in (reversed(chosen) if mode == "up" else chosen):
                index = self.shape_index(shape)
                neighbor = index + step
                if 0 <= neighbor < len(items) and not any(items[neighbor] is t for t in chosen):
                    items[index], items[neighbor] = items[neighbor], items[index]
        if any(a is not b for a, b in zip(before, items)):
            self.dirty = True
        self.hover_shape = None

    def open_menu(self, pos, shape):
        group = self.multi if any(shape is s for s in self.multi) else [shape]
        items = [("Edit", lambda: self.edit_style(shape, group)),
                 ("Delete", lambda: self.delete_shapes(group)),
                 ("Bring to top", lambda: self.reorder_shapes(group, "top")),
                 ("Move up", lambda: self.reorder_shapes(group, "up")),
                 ("Move down", lambda: self.reorder_shapes(group, "down")),
                 ("Send to bottom", lambda: self.reorder_shapes(group, "bottom"))]
        rect = pygame.Rect(pos, (140, 24 * len(items) + 4))
        rect.clamp_ip(self.window.get_rect())
        self.menu = {"rect": rect, "items": items}

    def fill_canvas(self):
        if self.costume is None:
            self.message = "Select a sprite and costume before filling."
            return
        width, height = self.sprite["size"]
        shape = {"type": "polygon", "points": [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                 "color": self.color[:], "width": 0}
        sprite_sets._validate_shape(shape)
        self.costume["shapes"].append(shape)
        self.clear_drawing()
        self.dirty = True

    def update_view(self):
        width, height = self.sprite["size"]
        key = (id(self.sprite), width, height)
        if key != self.view_key:
            self.view_key, self.zoom, self.view_center = key, 1.0, None
        self.fit_scale = min(CANVAS.width / width, CANVAS.height / height)
        scale = self.fit_scale * self.zoom
        center = self.view_center or [width / 2, height / 2]
        self.view_center = [max(0, min(width, center[0])), max(0, min(height, center[1]))]
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        self.canvas_rect = pygame.Rect(0, 0, *size)
        self.canvas_rect.topleft = (round(CANVAS.centerx - self.view_center[0] * scale),
                                    round(CANVAS.centery - self.view_center[1] * scale))

    def sprite_coords(self, pos):
        width, height = self.sprite["size"]
        return ((pos[0] - self.canvas_rect.x) * width / self.canvas_rect.width,
                (pos[1] - self.canvas_rect.y) * height / self.canvas_rect.height)

    def grid_coords(self, pos):
        width, height = self.sprite["size"]
        x, y = self.sprite_coords(pos)
        return (max(0, min(width - 1, math.floor(x))), max(0, min(height - 1, math.floor(y))))

    def zoom_at(self, pos, steps):
        x, y = self.sprite_coords(pos)
        self.zoom = max(1.0, min(40.0, self.zoom * 1.25 ** steps))
        scale = self.fit_scale * self.zoom
        self.view_center = [x - (pos[0] - CANVAS.centerx) / scale, y - (pos[1] - CANVAS.centery) / scale]
        self.update_view()

    def canvas_point(self, pos):
        if not self.sprite or not CANVAS.collidepoint(pos) or not self.canvas_rect.collidepoint(pos):
            return None
        width, height = self.sprite["size"]
        return [min(width - 1, int((pos[0] - self.canvas_rect.x) * width / self.canvas_rect.width)),
                min(height - 1, int((pos[1] - self.canvas_rect.y) * height / self.canvas_rect.height))]

    def shape_hit(self, shape, point):
        surface = pygame.Surface(self.sprite["size"], pygame.SRCALPHA)
        sprite_sets.draw_shape(surface, shape)
        return bool(surface.get_at(point).a)

    def shape_bounds(self, shape):
        points = shape["points"]
        if shape["type"] == "circle":
            radius = round(pygame.Vector2(points[0]).distance_to(points[1]))
            return pygame.Rect(points[0][0] - radius, points[0][1] - radius, radius * 2 + 1, radius * 2 + 1)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return pygame.Rect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)

    def shape_at(self, point):
        for shape in reversed(self.costume["shapes"]):
            if self.shape_hit(shape, point):
                return shape
        return None

    def screen_point(self, point, center=False):
        width, height = self.sprite["size"]
        offset = 0.5 if center else 0
        return (self.canvas_rect.x + round((point[0] + offset) * self.canvas_rect.width / width),
                self.canvas_rect.y + round((point[1] + offset) * self.canvas_rect.height / height))

    def draw_outline(self, shape, color=(255, 220, 60)):
        points = [self.screen_point(point, shape["type"] != "rect") for point in shape["points"]]
        if shape["type"] == "circle":
            radius = round(pygame.Vector2(points[0]).distance_to(points[1]))
            pygame.draw.circle(self.window, color, points[0], max(1, radius), 1)
        elif shape["type"] == "line":
            pygame.draw.line(self.window, color, points[0], points[1], 1)
        elif shape["type"] == "rect":
            rect = pygame.Rect(points[0], (points[1][0] - points[0][0], points[1][1] - points[0][1]))
            rect.normalize()
            pygame.draw.rect(self.window, color, rect, 1)
        elif len(set(map(tuple, shape["points"]))) == 1:
            rect = pygame.Rect(self.screen_point(shape["points"][0]), (0, 0))
            rect.size = (max(2, self.screen_point([1, 0])[0] - self.canvas_rect.x),
                         max(2, self.screen_point([0, 1])[1] - self.canvas_rect.y))
            pygame.draw.rect(self.window, color, rect, 1)
        else:
            pygame.draw.polygon(self.window, color, points, 1)

    def preview_shape(self, point):
        if self.tool == "pixel":
            return {"type": "polygon", "points": [point[:], point[:], point[:]]}
        if self.tool == "polygon" and self.points:
            return {"type": "polygon", "points": self.points + [point]} if len(self.points) > 1 else \
                {"type": "line", "points": [self.points[0], point]}
        if self.drag_start is not None and self.tool in ("circle", "line"):
            return {"type": self.tool, "points": [self.drag_start, point]}
        return None

    def pick_shape(self, point):
        shape = self.shape_at(point)
        if shape is None:
            self.message = "No shape at that point."
        else:
            self.edit_style(shape)

    def shape_handles(self):
        if self.selected_shape is None:
            return []
        shape = self.selected_shape
        points = shape["points"]
        if shape["type"] == "rect":
            return [((x, y), [points[x][0], points[y][1]])
                    for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        return [(index, point) for index, point in enumerate(points)]

    def handle_position(self, point):
        width, height = self.sprite["size"]
        x = self.canvas_rect.x + round((point[0] + 0.5) * self.canvas_rect.width / width)
        y = self.canvas_rect.y + round((point[1] + 0.5) * self.canvas_rect.height / height)
        return (max(self.canvas_rect.left, min(self.canvas_rect.right, x)),
                max(self.canvas_rect.top, min(self.canvas_rect.bottom, y)))

    def handle_at(self, pos):
        if not CANVAS.collidepoint(pos):
            return None
        for handle, point in reversed(self.shape_handles()):
            if pygame.Vector2(pos).distance_to(self.handle_position(point)) <= 8:
                return handle, point
        return None

    def set_handle_position(self, handle, original, position):
        shape = self.selected_shape
        x, y = position
        points = copy.deepcopy(original)
        if shape["type"] == "rect":
            points[handle[0]][0] = x
            points[handle[1]][1] = y
        elif shape["type"] == "circle" and handle == 0:
            dx = x - original[0][0]
            dy = y - original[0][1]
            points = [[point[0] + dx, point[1] + dy] for point in original]
        else:
            points[handle] = [x, y]
        sprite_sets._validate_shape(dict(shape, points=points))
        shape["points"] = points
        return points != original

    def edit_handle(self, handle, point):
        original = copy.deepcopy(self.selected_shape["points"])
        def apply(values):
            position = [int(values[0]), int(values[1])]
            changed = self.set_handle_position(handle, original, position)
            self.dirty = self.dirty or changed
            self.message = "Point updated." if changed else "Point unchanged."
        self.open_dialog("Edit point", [("X", point[0]), ("Y", point[1])], apply,
                         "Integer coordinates from -2048 to 2048.")

    def move_handle(self, pos):
        handle, original, original_dirty, start = self.handle_drag
        width, height = self.sprite["size"]
        x = max(0, min(width - 1, math.floor((pos[0] - self.canvas_rect.x) * width / self.canvas_rect.width)))
        y = max(0, min(height - 1, math.floor((pos[1] - self.canvas_rect.y) * height / self.canvas_rect.height)))
        if handle == "move":
            x, y = self.grid_coords(pos)
            dx, dy = x - start[0], y - start[1]
            xs = [p[0] for points in original for p in points]
            ys = [p[1] for points in original for p in points]
            dx = max(-2048 - min(xs), min(2048 - max(xs), dx))
            dy = max(-2048 - min(ys), min(2048 - max(ys), dy))
            for shape, points in zip(self.move_targets, original):
                shape["points"] = [[p[0] + dx, p[1] + dy] for p in points]
            self.dirty = original_dirty or bool(dx or dy)
            self.message = "Shape moved."
            return
        if self.selected_shape["type"] == "circle" and handle == 0:
            x = max(original[0][0] - 2048 - original[1][0],
                    min(original[0][0] + 2048 - original[1][0], x))
            y = max(original[0][1] - 2048 - original[1][1],
                    min(original[0][1] + 2048 - original[1][1], y))
        try:
            changed = self.set_handle_position(handle, original, [x, y])
        except ValueError as error:
            self.message = str(error)
            return
        self.dirty = original_dirty or changed
        self.message = "Shape updated."

    def list_click(self, kind, index):
        if kind == "sets":
            name = sprite_sets.list_sets()[index]
            if name != self.saved_name:
                self.guarded(lambda: self.load(name))
        elif kind == "sprites":
            self.sprite_index = index
            self.costume_index = 0
            self.offsets["costumes"] = 0
            self.clear_drawing()
        else:
            self.costume_index = index
            self.clear_drawing()

    def draw_text(self, text, pos, color=TEXT, small=False):
        self.window.blit((self.small if small else self.font).render(str(text), True, color), pos)

    def button(self, rect, text, action, selected=False):
        rect = pygame.Rect(rect)
        pygame.draw.rect(self.window, ACCENT if selected else (65, 70, 82), rect, border_radius=3)
        label = self.small.render(text, True, TEXT)
        self.window.blit(label, label.get_rect(center=rect.center))
        self.buttons.append((rect, action))

    def draw_list(self, kind, title, names, rect, selected):
        rect = pygame.Rect(rect)
        pygame.draw.rect(self.window, PANEL, rect)
        self.draw_text(title, (rect.x + 6, rect.y + 5))
        count = (rect.height - 30) // 23
        offset = min(self.offsets[kind], max(0, len(names) - count))
        self.offsets[kind] = offset
        for row, name in enumerate(names[offset:offset + count]):
            index = offset + row
            item = pygame.Rect(rect.x + 4, rect.y + 27 + row * 23, rect.width - 8, 21)
            if index == selected:
                pygame.draw.rect(self.window, ACCENT, item)
            self.draw_text(name[:29], (item.x + 4, item.y + 3), small=True)
            self.buttons.append((item, lambda k=kind, i=index: self.list_click(k, i)))
        return rect

    def draw_canvas(self):
        pygame.draw.rect(self.window, (23, 25, 30), CANVAS)
        self.canvas_rect = pygame.Rect(0, 0, 0, 0)
        if self.costume is None:
            self.draw_text("Select a sprite and costume to draw.", (CANVAS.x + 20, CANVAS.y + 20))
            return
        self.update_view()
        width, height = self.sprite["size"]
        rect = self.canvas_rect
        sx, sy = rect.width / width, rect.height / height
        vis = rect.clip(CANVAS)
        self.window.set_clip(CANVAS)
        pygame.draw.rect(self.window, (200, 200, 200), vis)
        tile = 12
        for y in range(rect.top + (vis.top - rect.top) // tile * tile, vis.bottom, tile):
            for x in range(rect.left + (vis.left - rect.left) // tile * tile, vis.right, tile):
                if ((x - rect.left) // tile + (y - rect.top) // tile) % 2:
                    pygame.draw.rect(self.window, (165, 165, 165), (x, y, tile, tile))
        image = sprite_sets.render_costume(self.sprite, self.costume)
        x0, y0 = max(0, int((vis.left - rect.left) / sx)), max(0, int((vis.top - rect.top) / sy))
        x1 = min(width, math.ceil((vis.right - rect.left) / sx))
        y1 = min(height, math.ceil((vis.bottom - rect.top) / sy))
        if x1 > x0 and y1 > y0:
            part = image.subsurface((x0, y0, x1 - x0, y1 - y0))
            part = pygame.transform.scale(part, (max(1, round((x1 - x0) * sx)), max(1, round((y1 - y0) * sy))))
            self.window.blit(part, (rect.x + round(x0 * sx), rect.y + round(y0 * sy)))
        if self.show_grid:
            if sx < 2 or sy < 2:
                self.draw_text("Grid unavailable: sprite pixels are too small on screen.",
                               (CANVAS.x + 8, CANVAS.y + 8), (255, 100, 100), small=True)
            else:
                grid = pygame.Surface(vis.size, pygame.SRCALPHA)
                for x in range(x0 + 1, x1 + 1):
                    screen_x = rect.x + round(x * sx) - vis.x
                    pygame.draw.line(grid, (0, 0, 0, 110), (screen_x, 0), (screen_x, vis.height - 1))
                for y in range(y0 + 1, y1 + 1):
                    screen_y = rect.y + round(y * sy) - vis.y
                    pygame.draw.line(grid, (0, 0, 0, 110), (0, screen_y), (vis.width - 1, screen_y))
                self.window.blit(grid, vis)
        for point in self.points:
            pygame.draw.circle(self.window, (255, 80, 80), self.screen_point(point, True), 4)
        pygame.draw.rect(self.window, (115, 120, 130), rect, 1)
        for shape in self.multi:
            self.draw_outline(shape, (255, 160, 50))
        if self.marquee is not None:
            start, end = (self.screen_point(p) for p in self.marquee)
            box = pygame.Rect(start, (end[0] - start[0], end[1] - start[1]))
            box.normalize()
            pygame.draw.rect(self.window, (255, 220, 60), box, 1)
        if self.dialog is None and self.menu is None:
            pos = pygame.mouse.get_pos()
            point = self.canvas_point(pos)
            if point is not None:
                preview = self.preview_shape(point)
                if preview is not None:
                    self.draw_outline(preview)
        if self.hover_shape is not None and self.shape_index(self.hover_shape) is not None \
                and self.dialog is None and self.menu is None and self.drag_start is None \
                and self.handle_drag is None and self.marquee is None and self.pan_drag is None:
            self.draw_outline(self.hover_shape)
        for _, point in self.shape_handles():
            position = self.handle_position(point)
            pygame.draw.circle(self.window, (25, 25, 25), position, 7)
            pygame.draw.circle(self.window, (255, 210, 80), position, 5)
        self.window.set_clip(None)

    def dialog_box(self):
        height = 130 + len(self.dialog["fields"]) * 54
        box = pygame.Rect(0, 0, 590, height)
        box.center = self.window.get_rect().center
        return box

    def color_slider_rect(self, box, index):
        return pygame.Rect(box.x + 175, box.y + 81 + index * 54, 256, 26)

    def set_color_slider(self, index, x):
        slider = self.color_slider_rect(self.dialog_box(), index)
        value = max(0, min(255, x - slider.x))
        self.dialog["fields"][index][1] = str(value)
        self.focus_field(index)

    def draw_dialog(self):
        dialog = self.dialog
        if dialog is None:
            return
        box = self.dialog_box()
        pygame.draw.rect(self.window, (20, 22, 27), box.inflate(4, 4))
        pygame.draw.rect(self.window, (55, 60, 72), box)
        self.draw_text(dialog["title"], (box.x + 15, box.y + 12))
        self.draw_text(dialog["hint"][:72], (box.x + 15, box.y + 38), small=True)
        for index, (label, value) in enumerate(dialog["fields"]):
            y = box.y + 62 + index * 54
            self.draw_text(label, (box.x + 15, y), small=True)
            if dialog.get("color_sliders") and index < 3:
                slider = self.color_slider_rect(box, index)
                pygame.draw.line(self.window, (130, 135, 145),
                                 (slider.left, slider.centery), (slider.right - 1, slider.centery), 4)
                try:
                    channel = int(value.strip())
                except ValueError:
                    channel = -1
                if 0 <= channel <= 255:
                    pygame.draw.circle(self.window, ACCENT, (slider.x + channel, slider.centery), 7)
                field = pygame.Rect(box.right - 115, y + 19, 100, 26)
            else:
                field = pygame.Rect(box.x + 15, y + 19, box.width - 30, 26)
            pygame.draw.rect(self.window, (90, 100, 115) if index == dialog["active"] else (36, 39, 46), field)
            self.draw_text(value[-67:], (field.x + 5, field.y + 4), small=True)
            self.buttons.append((field, lambda i=index: self.focus_field(i)))
        y = box.bottom - 42
        self.button((box.right - 190, y, 80, 28), "Cancel", self.close_dialog)
        self.button((box.right - 100, y, 85, 28), dialog["confirm"], self.submit_dialog)
        if dialog["extra"]:
            self.button((box.x + 15, y, 85, 28), dialog["extra"][0], self.dialog_extra)

    def focus_field(self, index):
        self.dialog["active"] = index
        self.dialog["replace"] = True

    def submit_dialog(self):
        dialog = self.dialog
        try:
            dialog["submit"]([field[1] for field in dialog["fields"]])
        except ValueError as error:
            dialog["hint"] = str(error)
            self.message = str(error)
            return
        if self.dialog is dialog:
            self.close_dialog()

    def dialog_extra(self):
        dialog = self.dialog
        dialog["extra"][1]()
        if self.dialog is dialog:
            self.close_dialog()

    def draw(self):
        self.window.fill(BG)
        self.buttons = []
        self.draw_text("SPRITE SET EDITOR", (10, 10))
        self.draw_text((self.data["name"] + (" *" if self.dirty else "")) if self.data else "No set",
                       (300, 10))
        self.button((920, 35, 120, 25), "[x] Grid" if self.show_grid else "[ ] Grid",
                    self.toggle_grid, self.show_grid)
        self.button((10, 38, 62, 25), "New set", self.new_set)
        self.button((76, 38, 62, 25), "Rename", self.rename_set)
        self.button((142, 38, 62, 25), "Delete", self.delete_set)
        self.button((208, 38, 62, 25), "Save", self.save)
        names = sprite_sets.list_sets()
        selected = names.index(self.saved_name) if self.saved_name in names else -1
        self.list_rects = {
            "sets": self.draw_list("sets", "Sets (scroll)", names, (10, 70, 270, 155), selected),
            "sprites": self.draw_list("sprites", "Sprites (scroll)",
                                      [s["name"] for s in self.data["sprites"]] if self.data else [],
                                      (10, 263, 270, 175), self.sprite_index if self.sprite else -1),
            "costumes": self.draw_list("costumes", "Costumes (scroll)",
                                       [c["name"] for c in self.sprite["costumes"]] if self.sprite else [],
                                       (10, 476, 270, 175), self.costume_index if self.costume else -1),
        }
        for y, actions in ((230, (("New", lambda: self.edit_sprite(True)),
                                  ("Edit", self.edit_sprite), ("Delete", self.delete_sprite))),
                           (443, (("New", lambda: self.edit_costume(True)),
                                  ("Rename", self.edit_costume), ("Delete", self.delete_costume)))):
            for i, (label, action) in enumerate(actions):
                self.button((10 + i * 91, y, 86, 26), label, action)
        self.draw_text("Shapes", (300, 42))
        for i, tool in enumerate(("select", "circle", "polygon", "pixel")):
            self.button((300 + i * 75, 66, 70, 28), tool.title(),
                        lambda name=tool: self.select_tool(name), self.tool == tool)
        self.button((600, 66, 65, 28), "Fill", self.fill_canvas)
        self.button((670, 66, 70, 28), "Line", lambda: self.select_tool("line"), self.tool == "line")
        self.button((745, 66, 70, 28), "Style", self.edit_style)
        self.draw_text(f"RGB {','.join(map(str, self.color))}  thickness {self.width}", (820, 72), small=True)
        self.draw_text("Select: Shift+click toggles, drag empty space to box-select, drag shape to move, Del deletes.",
                       (300, 106), small=True)
        self.draw_canvas()
        self.draw_text("Right-click shape: style/layer; handle: coordinates. Wheel zooms; Shift+drag pans.",
                       (300, 685), small=True)
        self.draw_text(self.message[:125], (10, 704), small=True)
        if self.menu:
            pygame.draw.rect(self.window, (20, 22, 27), self.menu["rect"].inflate(4, 4))
            pygame.draw.rect(self.window, (55, 60, 72), self.menu["rect"])
            for row, (label, _) in enumerate(self.menu["items"]):
                self.draw_text(label, (self.menu["rect"].x + 8, self.menu["rect"].y + 6 + row * 24), small=True)
        if self.dialog:
            self.buttons = []
            self.draw_dialog()
        pygame.display.flip()

    def toggle_grid(self):
        self.show_grid = not self.show_grid

    def handle_event(self, event):
        if event.type == pygame.QUIT:
            self.guarded(lambda: setattr(self, "running", False))
            return
        if self.dialog:
            if event.type == pygame.TEXTINPUT and self.dialog["fields"]:
                field = self.dialog["fields"][self.dialog["active"]]
                field[1] = ("" if self.dialog["replace"] else field[1]) + event.text
                self.dialog["replace"] = False
            elif event.type == pygame.KEYDOWN:
                fields = self.dialog["fields"]
                if event.key == pygame.K_ESCAPE:
                    self.close_dialog()
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.submit_dialog()
                elif fields and event.key == pygame.K_TAB:
                    self.focus_field((self.dialog["active"] + 1) % len(fields))
                elif fields and event.key == pygame.K_BACKSPACE:
                    field = fields[self.dialog["active"]]
                    field[1] = "" if self.dialog["replace"] else field[1][:-1]
                    self.dialog["replace"] = False
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if self.dialog.get("color_sliders"):
                    box = self.dialog_box()
                    for index in range(3):
                        if self.color_slider_rect(box, index).collidepoint(event.pos):
                            self.dialog["slider_drag"] = index
                            self.set_color_slider(index, event.pos[0])
                            return
                for rect, action in reversed(self.buttons):
                    if rect.collidepoint(event.pos):
                        action()
                        break
            elif event.type == pygame.MOUSEMOTION and self.dialog.get("slider_drag") is not None:
                self.set_color_slider(self.dialog["slider_drag"], event.pos[0])
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if self.dialog.get("slider_drag") is not None:
                    self.set_color_slider(self.dialog["slider_drag"], event.pos[0])
                    self.dialog["slider_drag"] = None
            return
        if self.menu is not None:
            if event.type == pygame.MOUSEBUTTONDOWN:
                menu, self.menu = self.menu, None
                if event.button == 1 and menu["rect"].collidepoint(event.pos):
                    row = (event.pos[1] - menu["rect"].y - 2) // 24
                    if 0 <= row < len(menu["items"]):
                        menu["items"][row][1]()
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.menu = None
            return
        if self.pan_drag is not None:
            if event.type == pygame.MOUSEMOTION:
                start, center, shape, moved = self.pan_drag
                if moved or pygame.Vector2(event.pos).distance_to(start) >= 4:
                    self.pan_drag = (start, center, shape, True)
                    scale = self.canvas_rect.width / self.sprite["size"][0]
                    self.view_center = [center[0] - (event.pos[0] - start[0]) / scale,
                                        center[1] - (event.pos[1] - start[1]) / scale]
                    self.update_view()
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                start, center, shape, moved = self.pan_drag
                self.pan_drag = None
                if not moved and shape is not None:
                    group = self.selection_shapes()
                    if any(shape is item for item in group):
                        group = [item for item in group if item is not shape]
                    else:
                        group.append(shape)
                    self.selected_shape = group[0] if len(group) == 1 else None
                    self.multi = group if len(group) > 1 else []
                    self.message = f"Selected {len(group)} shape(s)."
            return
        if (self.handle_drag is not None or self.marquee is not None) and not (
                event.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP) or
                (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE)):
            return
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                if self.handle_drag is not None:
                    handle, original, original_dirty, _ = self.handle_drag
                    if handle == "move":
                        for shape, points in zip(self.move_targets, original):
                            shape["points"] = points
                    else:
                        self.selected_shape["points"] = original
                    self.dirty = original_dirty
                self.clear_drawing()
            elif event.key == pygame.K_DELETE:
                self.delete_shapes(self.selection_shapes())
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.tool == "polygon" and self.points:
                if len(self.points) < 3:
                    raise ValueError("A polygon needs at least three points.")
                self.add_shape(self.points[:])
            elif event.key == pygame.K_s and event.mod & pygame.KMOD_CTRL:
                self.save()
            elif event.key == pygame.K_c and event.mod & pygame.KMOD_CTRL:
                self.copy_shape()
            elif event.key == pygame.K_v and event.mod & pygame.KMOD_CTRL:
                self.paste_shape()
        elif event.type == pygame.MOUSEWHEEL:
            pos = pygame.mouse.get_pos()
            if self.sprite and CANVAS.collidepoint(pos):
                self.zoom_at(pos, event.y)
                return
            for kind, rect in self.list_rects.items():
                if rect.collidepoint(pos):
                    self.offsets[kind] = max(0, self.offsets[kind] - event.y)
                    break
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1:
                for rect, action in reversed(self.buttons):
                    if rect.collidepoint(event.pos):
                        action()
                        return
                if self.sprite and CANVAS.collidepoint(event.pos) and pygame.key.get_mods() & pygame.KMOD_SHIFT:
                    point = self.canvas_point(event.pos)
                    shape = self.shape_at(point) if self.tool == "select" and point is not None else None
                    self.pan_drag = (event.pos, list(self.view_center), shape, False)
                    return
                if self.tool == "select":
                    selected_handle = self.handle_at(event.pos)
                    if selected_handle is not None:
                        self.handle_drag = (selected_handle[0], copy.deepcopy(self.selected_shape["points"]),
                                            self.dirty, None)
                        return
                    point = self.canvas_point(event.pos)
                    if point is None:
                        return
                    top = self.shape_at(point)
                    group = self.selection_shapes()
                    if group and (any(top is s for s in group) or (
                            top is None and len(group) == 1 and self.shape_bounds(group[0]).collidepoint(point))):
                        self.move_targets = group
                        self.handle_drag = ("move", [copy.deepcopy(s["points"]) for s in group],
                                            self.dirty, self.grid_coords(event.pos))
                        return
                    self.selected_shape, self.multi = top, []
                    if top is None:
                        coords = self.sprite_coords(event.pos)
                        self.marquee = [coords, coords]
                    return
                point = self.canvas_point(event.pos)
                if point is not None:
                    if self.tool == "polygon":
                        self.points.append(point)
                    elif self.tool == "pixel":
                        self.add_pixel(point)
                    else:
                        self.drag_start = point
            elif event.button == 3:
                selected_handle = self.handle_at(event.pos)
                if selected_handle is not None:
                    self.edit_handle(*selected_handle)
                    return
                point = self.canvas_point(event.pos)
                if point is not None:
                    shape = self.shape_at(point)
                    if shape is None:
                        self.message = "No shape at that point."
                    else:
                        self.open_menu(event.pos, shape)
        elif event.type == pygame.MOUSEMOTION:
            if self.marquee is not None:
                self.marquee[1] = self.sprite_coords(event.pos)
            elif self.handle_drag is not None:
                self.move_handle(event.pos)
            else:
                point = self.canvas_point(event.pos)
                self.hover_shape = self.shape_at(point) if point is not None and self.costume else None
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.marquee is not None:
                (x0, y0), (x1, y1) = self.marquee
                self.marquee = None
                scale = self.canvas_rect.width / self.sprite["size"][0]
                if max(abs(x1 - x0), abs(y1 - y0)) * scale >= 4:
                    left, top = math.floor(min(x0, x1)), math.floor(min(y0, y1))
                    area = pygame.Rect(left, top, max(1, math.ceil(max(x0, x1)) - left),
                                       max(1, math.ceil(max(y0, y1)) - top))
                    found = [s for s in self.costume["shapes"] if self.shape_bounds(s).colliderect(area)]
                    if len(found) == 1:
                        self.selected_shape = found[0]
                    else:
                        self.multi = found
                    self.message = f"Selected {len(found)} shape(s)."
            elif self.handle_drag is not None:
                self.move_handle(event.pos)
                self.handle_drag = None
                self.move_targets = []
            elif self.drag_start is not None:
                point = self.canvas_point(event.pos)
                start = self.drag_start
                self.drag_start = None
                if point is not None:
                    self.add_shape([start, point])

    def run(self):
        while self.running:
            self.draw()
            for event in pygame.event.get():
                try:
                    self.handle_event(event)
                except (ValueError, OSError, json.JSONDecodeError) as error:
                    self.notify_error(error)
            self.clock.tick(60)
        pygame.quit()


if __name__ == "__main__":
    Editor().run()
