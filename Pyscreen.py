import pygame
import math

from assets.sprite_sets import load_sprite

pygame.init()

desktop_sizes = pygame.display.get_desktop_sizes()
user_width, user_height = desktop_sizes[0]
user_width -= 30
user_height -= 30
target_width = 1920
target_height = 1080
width_ratio = user_width / target_width
height_ratio = user_height / target_height
print(f"User screen size: width={user_width}, height={user_height}, target_width={target_width}, target_height={target_height}, width_ratio={width_ratio}, height_ratio={height_ratio}")

screen = pygame.display.set_mode((target_width*width_ratio, target_height*height_ratio))

def import_image(set_name, name, costume=0):
    costumes, _ = load_sprite(set_name, name)
    if not 0 <= costume < len(costumes):
        raise ValueError(f"Invalid costume index {costume} for {set_name}/{name}")
    return costumes[costume]

mouse_down = False

def point_to_logical(point):
    return (point[0] / width_ratio, point[1] / height_ratio)

def put_item_on_top(list, item):
    if item in list:
        list.remove(item)
    list.append(item)

class Vector:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def add(self, other):
        return Vector(self.x + other.x, self.y + other.y)

    def subtract(self, other):
        return Vector(self.x - other.x, self.y - other.y)

    def multiply(self, scalar):
        return Vector(self.x * scalar, self.y * scalar)

    def normalise(self):
        magnitude = self.magnitude()
        if magnitude == 0:
            return Vector(0, 0)
        return Vector(self.x / magnitude, self.y / magnitude)

    def magnitude(self):
        return (self.x ** 2 + self.y ** 2) ** 0.5

    def to_tuple(self):
        return (self.x, self.y)

class Sprite:
    """Set cache_scaled only for stable images; invalidate it after editing their pixels."""
    def __init__(
            self, 
            image, 
            x, 
            y, 
            hitboxes:list[pygame.Rect]=None, 
            scale=1, 
            rotation=0, 
            pivot:tuple[int,int]=(0,0), 
            scale_x=None, 
            scale_y=None, 
            costumes=None,
            cache_scaled=False):
        self.image = image
        self.x = x
        self.y = y
        self.scale_x = scale if scale_x is None else scale_x
        self.scale_y = scale if scale_y is None else scale_y
        if self.scale_x <= 0 or self.scale_y <= 0:
            raise ValueError("Sprite scale factors must be positive")
        self.rotation = rotation
        self._original_hitboxes = [hitbox.copy() for hitbox in (hitboxes or [])]
        self.hitboxes = []
        self.pivot_offset = pivot
        self._update_hitboxes()
        self.costumes = costumes
        self.cache_scaled = cache_scaled
        self._scaled_image_key = None
        self._scaled_image = None

    @property
    def pivot(self):
        return (self.x + self.pivot_offset[0], self.y + self.pivot_offset[1])

    def _scaled_size(self):
        return (
            max(1, round(self.image.get_width() * self.scale_x)),
            max(1, round(self.image.get_height() * self.scale_y)),
        )

    def _image_center(self):
        pivot_offset = pygame.math.Vector2(self.pivot[0] - self.x, self.pivot[1] - self.y)
        rotated_offset = pivot_offset.rotate(-self.rotation)
        return (self.pivot[0] + rotated_offset[0], self.pivot[1] + rotated_offset[1])

    def _update_hitboxes(self):
        width, height = self._scaled_size()
        image_width, image_height = self.image.get_size()
        center = pygame.Rect(0, 0, 0, 0)
        center.center = self._image_center()
        hitboxes = []
        for hitbox in self._original_hitboxes:
            points = []
            for x, y in (hitbox.topleft, hitbox.topright, hitbox.bottomleft, hitbox.bottomright):
                offset = pygame.math.Vector2(
                    x * width / image_width - width / 2,
                    y * height / image_height - height / 2,
                ).rotate(-self.rotation)
                points.append((center.centerx + offset.x, center.centery + offset.y))
            left = math.floor(round(min(point[0] for point in points), 9))
            top = math.floor(round(min(point[1] for point in points), 9))
            right = math.ceil(round(max(point[0] for point in points), 9))
            bottom = math.ceil(round(max(point[1] for point in points), 9))
            hitboxes.append(pygame.Rect(left, top, right - left, bottom - top))
        self.hitboxes = hitboxes

    def invalidate_scaled_cache(self):
        """Call after editing the pixels of a cached sprite image."""
        self._scaled_image_key = None
        self._scaled_image = None

    def draw_loop(self, target_surface):
        size = self._scaled_size()
        if size == self.image.get_size():
            scaled_image = self.image
        elif self.cache_scaled:
            key = (self.image, size)
            if self._scaled_image_key != key:
                self._scaled_image = pygame.transform.smoothscale(self.image, size)
                self._scaled_image_key = key
            scaled_image = self._scaled_image
        else:
            scaled_image = pygame.transform.smoothscale(self.image, size)
        if self.rotation % 360 == 0:
            rotated_image = scaled_image
        else:
            rotated_image = pygame.transform.rotozoom(scaled_image, self.rotation, 1)
        rect = rotated_image.get_rect(center=self._image_center())
        target_surface.blit(rotated_image, rect.topleft)

    def rotate(self, angle):
        self.rotation += angle
        self._update_hitboxes()

    def change_costume(self, index):
        if index < 0 or index >= len(self.costumes):
            raise ValueError("Invalid costume index")
        self.image = self.costumes[index]
        self._update_hitboxes()

    def scale(self, factor_x=1, factor_y=None):
        if factor_y is None:
            factor_y = factor_x
        if factor_x <= 0 or factor_y <= 0:
            raise ValueError("Sprite scale factors must be positive")
        self.scale_x *= factor_x
        self.scale_y *= factor_y
        self._update_hitboxes()

    def collide_point(self, point):
        for hitbox in self.hitboxes:
            if hitbox.collidepoint(point):
                return True
        return False

def create_sprite(set_name, name, x, y, tint=(0,0,0), scale=1, rotation=0, pivot=(0,0), scale_x=None, scale_y=None, costume=0):
    costumes, hitboxes = load_sprite(set_name, name)
    if not 0 <= costume < len(costumes):
        raise ValueError(f"Invalid costume index {costume} for {set_name}/{name}")
    for image in costumes:
        tint_surface = pygame.Surface(image.get_size(), pygame.SRCALPHA)
        tint_surface.fill((*tint, 0))
        image.blit(tint_surface, (0, 0), special_flags=pygame.BLEND_RGBA_ADD)
    return Sprite(costumes[costume], x, y, hitboxes=hitboxes, scale=scale, rotation=rotation,
                  pivot=pivot, scale_x=scale_x, scale_y=scale_y, costumes=costumes)

class Window:
    """Set cache_ui only for stable UI images; invalidate it after editing their pixels."""
    def __init__(self, width, height, x, y, draggable=True, resizable=True, closable=True, detailable=True, ui_tint=(200,200,200), sprites: dict[str, list[list[Sprite]]]={}, timer = -1, cache_ui=False, ui_set="ui_elements"):
        self.width = width
        self.height = height
        self.x = x
        self.y = y
        self.screen = pygame.Surface((self.width, self.height))
        self.sprites = sprites
        self.closing = False
        self.closable = closable
        self.selected = False
        self.dragging = False
        self.resizing = False
        self.draggable = draggable
        self.resizable = resizable
        self.detail_toggle = False
        self.detailable = detailable
        self.drag_offset = (0, 0)
        self.animation_frame = 0
        self.ui_tint = ui_tint
        self.ui_set = ui_set
        ui_names = {
            "topbar": "window_topbar",
            "rightbar": "window_rightbar",
            "leftbar": "window_leftbar",
            "bottombar": "window_bottombar",
            "resize_button": "window_resize_button",
            "close_button": "window_close_button",
            "detail_button": "window_detail_button",
            "timer": "timer",
        }
        self.ui_elements = {key: create_sprite(ui_set, name, 0, 0) for key, name in ui_names.items()}
        for key, sprite in self.ui_elements.items():
            if key != "timer" and len(sprite.costumes) < 2:
                raise ValueError(f"UI sprite {ui_set}/{ui_names[key]} requires at least two costumes")
        self.timer = timer
        self.max_time = timer
        self.cache_ui = cache_ui
        self._ui_cache_key = None
        self._ui_surface = None
        self._selection_surface = None
        self._ui_costume_states = {}

    def get_screen(self):
        return self.screen

    def is_in_screen(self, position):
        local_x, local_y = self.get_position_local(position)
        if local_x < 0 or local_y < 0 or local_x >= self.width or local_y >= self.height:
            return False
        return True

    def is_in_topbar(self, position):
        if not self.is_in_screen(position):
            return False
        local_x, local_y = self.get_position_local(position)
        if local_y < 0 or local_y >= 30:  # Assuming top bar height is 30 pixels
            return False
        return True

    def is_in_close_button(self, position):
        if not self.is_in_screen(position):
            return False
        if not self.is_in_topbar(position):
            return False
        local_x, local_y = self.get_position_local(position)
        if local_x < self.width - 35 or local_x >= self.width+5:  # Assuming close button is 30x30 pixels at top-right
            return False
        return True

    def is_in_resize_button(self, position):
        if not self.is_in_screen(position):
            return False
        local_x, local_y = self.get_position_local(position)
        if local_x < self.width - 35 or local_x >= self.width+5:  # Assuming resize button is 30x30 pixels at bottom-right
            return False
        if local_y < self.height - 35 or local_y >= self.height+5:
            return False
        return True

    def is_in_detail_button(self, position):
        if not self.is_in_screen(position):
            return False
        if not self.is_in_topbar(position):
            return False
        local_x, local_y = self.get_position_local(position)
        if local_x < self.width - 70 or local_x >= self.width-40:  # Assuming detail button is 30x30 pixels at top-right, next to close button
            return False
        if local_y < 0 or local_y >= 30:
            return False
        return True

    def get_position_local(self, position):
        position = point_to_logical(position)
        local_x = position[0] - self.x
        local_y = position[1] - self.y
        return (local_x, local_y)

    def invalidate_ui_cache(self):
        """Call after editing pixels of a cached window UI image."""
        self._ui_cache_key = None
        self._ui_surface = None

    def _render_ui(self):
        ui = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        left = self.ui_elements["leftbar"].image
        right = self.ui_elements["rightbar"].image
        top = self.ui_elements["topbar"].image
        bottom = self.ui_elements["bottombar"].image
        for y in range(0, self.height, left.get_height()):
            ui.blit(left, (0, y))
        for y in range(0, self.height, right.get_height()):
            ui.blit(right, (self.width - right.get_width(), y))
        for x in range(0, self.width, top.get_width()):
            ui.blit(top, (x, 0))
        for x in range(0, self.width, bottom.get_width()):
            ui.blit(bottom, (x, self.height - bottom.get_height()))
        if self.detailable:
            ui.blit(self.ui_elements["detail_button"].image, (self.width - self.ui_elements["detail_button"].image.get_width() - 30, 0))
        if self.closable:
            ui.blit(self.ui_elements["close_button"].image, (self.width - self.ui_elements["close_button"].image.get_width(), 0))
        if self.resizable:
            ui.blit(self.ui_elements["resize_button"].image, (self.width - self.ui_elements["resize_button"].image.get_width(), self.height - self.ui_elements["resize_button"].image.get_height()))
        if self.timer != -1:
            ui.blit(self.ui_elements["timer"].image, (0, 0))
        ui.fill(self.ui_tint, special_flags=pygame.BLEND_RGB_MULT)
        return ui

    def draw_loop(self, target_surface):
        self.render()
        target_surface.blit(self.screen, (0, 0))

    def render(self):
        if self.screen.get_size() != (self.width, self.height):
            self.screen = pygame.Surface((self.width, self.height))
        self.screen.fill((0, 0, 0))
        if self.cache_ui:
            key = (self.width, self.height, tuple(self.ui_tint), self.detailable,
                   self.closable, self.resizable, self.timer != -1,
                   tuple(sprite.image for sprite in self.ui_elements.values()))
            if self._ui_cache_key != key:
                self._ui_surface = self._render_ui()
                self._ui_cache_key = key
            ui = self._ui_surface
        else:
            ui = self._render_ui()

        for key in self.sprites:
            for sprite in self.sprites[key]:
                sprite = sprite[0]
                sprite.draw_loop(self.screen)

        self.screen.blit(ui, (0, 0))
        if self.selected:
            if self._selection_surface is None or self._selection_surface.get_size() != (self.width, self.height):
                self._selection_surface = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
                self._selection_surface.fill((255, 255, 200, 50))
            self.screen.blit(self._selection_surface, (0, 0))

    @staticmethod
    def _ui_sprite_state(sprite):
        return (sprite.image, sprite.x, sprite.y, sprite.scale_x, sprite.scale_y,
                sprite.rotation, sprite.pivot_offset,
                tuple(tuple(rect) for rect in sprite._original_hitboxes),
                tuple(tuple(rect) for rect in sprite.hitboxes))

    def _change_ui_costume(self, sprite, index):
        if (0 <= index < len(sprite.costumes) and sprite.image is sprite.costumes[index]
                and self._ui_costume_states.get(sprite) == self._ui_sprite_state(sprite)):
            return
        sprite.change_costume(index)
        self._ui_costume_states[sprite] = self._ui_sprite_state(sprite)

    def update_loop(self):
        global selected_window
        if selected_window == self:
            if self.timer != -1:
                self.timer -= 1
            if self.timer == 0:
                self.closing = True
        if self.timer != -1:
            self._change_ui_costume(self.ui_elements["timer"], round(self.timer / self.max_time * (len(self.ui_elements["timer"].costumes)-1)))
        if self.dragging:
            mouse_pos = pygame.mouse.get_pos()
            mouse_x, mouse_y = point_to_logical(mouse_pos)
            self.x = mouse_x + self.drag_offset[0]
            self.y = mouse_y + self.drag_offset[1]
        if self.resizing:
            mouse_pos = pygame.mouse.get_pos()
            mouse_x, mouse_y = point_to_logical(mouse_pos)
            self.width = round(max(60, mouse_x - self.x+10))
            self.height = round(max(60, mouse_y - self.y+10))
            self.screen = pygame.Surface((self.width, self.height))
        if self.x < 0 or self.x + self.width > target_width:
            self.x = max(0, min(self.x, target_width - self.width))
        if self.y < 0 or self.y + self.height > target_height:
            self.y = max(0, min(self.y, target_height - self.height))
        if self.detail_toggle:
            for key in self.ui_elements:
                if not key == "timer":
                    self._change_ui_costume(self.ui_elements[key], 1)
        else:
            for key in self.ui_elements:
                if not key == "timer":
                    self._change_ui_costume(self.ui_elements[key], 0)

    def event_loop(self, event):
        global selected_window, mouse_down
        mouse_pos = pygame.mouse.get_pos()
        if event.type == pygame.MOUSEBUTTONDOWN:
            if self.is_in_topbar(mouse_pos) and self.draggable:
                mouse_local = point_to_logical(mouse_pos)
                drag_x = self.x - mouse_local[0]
                drag_y = self.y - mouse_local[1]
                if not self.dragging:
                    self.drag_offset = (drag_x, drag_y)
                self.dragging = True
            if self.is_in_resize_button(mouse_pos) and self.resizable:
                self.resizing = True
            if self.is_in_detail_button(mouse_pos) and self.detailable:
                self.detail_toggle = not self.detail_toggle
            if self.is_in_close_button(mouse_pos) and self.closable:
                self.closing = True
        if event.type == pygame.MOUSEBUTTONUP:
            self.dragging = False
            self.resizing = False

windows:list[Window] = []
selected_window: Window | None = None

class App:
    def __init__(self, image, window:Window, x, y, size = 50, single_open=True, name="App"):
        self.image = image
        self.name = name
        self.x = x
        self.y = y
        self.size = size
        self.clicked = False
        self.double_click_time = 0
        self.window_to_open = window
        self.single_open = single_open
        self.dragging = False
        self.drag_offset = (0, 0)

    def is_in_app(self, position):
        if position[0] > self.x and position[0] < self.x+self.size and position[1] > self.y and position[1] < self.y + self.size:
            return True
        return False 

    def open_window(self):
        window = Window(self.window_to_open.width, self.window_to_open.height, self.window_to_open.x, self.window_to_open.y, ui_tint=self.window_to_open.ui_tint, ui_set=self.window_to_open.ui_set)
        global selected_window
        if not selected_window:
            selected_window = window
        windows.append(window)

    def draw_loop(self,screen:pygame.Surface):
        width, height = self.image.get_size()
        scale = min(self.size / width, self.size / height)
        scaled_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        source = pygame.Surface((width, height), pygame.SRCALPHA)
        source.blit(self.image, (0, 0))
        image = pygame.transform.smoothscale(source, scaled_size)
        screen.blit(image, image.get_rect(center=(self.size // 2, self.size // 2)))

    def update_loop(self):
        if self.double_click_time > 0:
            self.double_click_time -= 1
        
    def event_loop(self,event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mouse_pos = point_to_logical(event.pos)
            if self.is_in_app(mouse_pos):
                self.clicked = True
                self.drag_offset = (mouse_pos[0] - self.x, mouse_pos[1] - self.y)
        elif event.type == pygame.MOUSEMOTION and self.clicked:
            mouse_pos = point_to_logical(event.pos)
            if not self.dragging:
                dx = mouse_pos[0] - (self.x + self.drag_offset[0])
                dy = mouse_pos[1] - (self.y + self.drag_offset[1])
                if dx * dx + dy * dy >= 25:
                    self.dragging = True
                    self.double_click_time = 0
            if self.dragging:
                self.x = mouse_pos[0] - self.drag_offset[0]
                self.y = mouse_pos[1] - self.drag_offset[1]
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.clicked:
            if self.dragging:
                mouse_pos = point_to_logical(event.pos)
                self.x = mouse_pos[0] - self.drag_offset[0]
                self.y = mouse_pos[1] - self.drag_offset[1]
            elif self.double_click_time > 0:
                self.open_window()
                self.double_click_time = 0
            else:
                self.double_click_time = 30
            self.clicked = False
            self.dragging = False
            self.drag_offset = (0, 0)

apps:list[App] = []
app_name_font = pygame.font.Font(None, 20)

def update_screen_loop():
    for window in windows:
        window.update_loop()
        if window.closing:
            windows.remove(window)
    for app in apps:
        app.update_loop()

def event_screen_loop(event):
    global selected_window
    for window in windows:
        if selected_window != window:
            if event.type == pygame.MOUSEBUTTONDOWN:
                if window.is_in_screen(event.pos):
                    selected_window = window
                    put_item_on_top(windows, window)
            continue
        window.event_loop(event)
    for app in apps:
        app.event_loop(event)

_scaled_buffers = {}

def draw_screen_loop(target_surface, width_scale, height_scale):
    target_surface.fill((50, 50, 50))
    for app in apps:
        app_surface = pygame.Surface((app.size, app.size), pygame.SRCALPHA)
        app.draw_loop(app_surface)
        scaled_app_surface = pygame.transform.scale(
            app_surface,
            (int(app.size * width_scale), int(app.size * height_scale))
        )
        target_surface.blit(
            scaled_app_surface,
            (int(app.x * width_scale), int(app.y * height_scale))
        )
        label = app_name_font.render(app.name, True, (255, 255, 255))
        label = pygame.transform.smoothscale(
            label,
            (max(1, round(label.get_width() * width_scale)),
             max(1, round(label.get_height() * height_scale)))
        )
        label_rect = label.get_rect(midtop=(
            round((app.x + app.size / 2) * width_scale),
            round((app.y + app.size + 2) * height_scale),
        ))
        label_rect.x = max(0, min(label_rect.x, target_surface.get_width() - label_rect.width))
        target_surface.blit(label, label_rect)
    for window in windows:
        window.render()
        scaled_size = (int(window.width * width_scale), int(window.height * height_scale))
        pos = (int(window.x * width_scale), int(window.y * height_scale))
        if scaled_size == window.screen.get_size():
            target_surface.blit(window.screen, pos)
            continue
        scaled_surface = _scaled_buffers.get(window)
        if scaled_surface is None or scaled_surface.get_size() != scaled_size:
            scaled_surface = pygame.Surface(scaled_size)
            _scaled_buffers[window] = scaled_surface
        pygame.transform.scale(window.screen, scaled_size, scaled_surface)
        target_surface.blit(scaled_surface, pos)

if __name__ == "__main__":
    running = True
    clock = pygame.time.Clock()
    windows.append(Window(500, 500, 500, 500))
    windows.append(Window(100, 100, 100, 100))
    windows.append(Window(200, 200, 150, 150))
    windows.append(Window(300, 300, 200, 200))
    while running:
        update_screen_loop()
        draw_screen_loop(screen, width_ratio, height_ratio)
        pygame.display.flip()
        for event in pygame.event.get():
            event_screen_loop(event)
            if event.type == pygame.QUIT:
                running = False
        clock.tick(60)
    pygame.quit()