import pygame

from Pyscreen import Sprite, Window

ACHIEVEMENTS = (
    ("First Blood", "Kill your first enemy.", lambda s: s["total_kills"] >= 1),
    ("Slayer", "Kill 100 enemies in total.", lambda s: s["total_kills"] >= 100),
    ("Exterminator", "Kill 1000 enemies in total.", lambda s: s["total_kills"] >= 1000),
    ("Rampage", "Kill 200 enemies in a single run.", lambda s: s["most_kills_in_run"] >= 200),
    ("Survivor", "Survive for 5 minutes in a single run.", lambda s: s["longest_run_seconds"] >= 300),
    ("Powered Up", "Reach level 10.", lambda s: s["highest_level"] >= 10),
    ("Veteran", "Play 10 runs.", lambda s: s["runs"] >= 10),
)

BG = (28, 30, 40)
BUTTON = (60, 65, 90)
BUTTON_HOVER = (90, 100, 140)
TEXT = (235, 235, 245)
DIM = (160, 165, 185)
GOLD = (240, 200, 90)


def format_time(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class MainMenu(Window):
    def __init__(self, game, binding_labels, width=760, height=860):
        self.canvas = pygame.Surface((width, height))
        super().__init__(width, height, (1920 - width) // 2, (1080 - height) // 2,
                         draggable=False, resizable=False, closable=False, detailable=False,
                         sprites={"menu": [[Sprite(self.canvas, width / 2, height / 2)]]}, cache_ui=True)
        self.game = game
        self.save = game.save
        self.binding_labels = binding_labels
        self.title_font = pygame.font.Font(None, 96)
        self.heading_font = pygame.font.Font(None, 48)
        self.font = pygame.font.Font(None, 28)
        self.small_font = pygame.font.Font(None, 22)
        self.start_requested = False
        self.quit_requested = False
        self.buttons = []
        self.show()

    def show(self):
        self.view = "main"
        self.stats_tab = "Achievements"
        self.rebinding = None
        self.message = ""
        self.start_requested = False

    def go(self, view):
        self.view = view
        self.rebinding = None

    def start(self):
        self.start_requested = True

    def quit(self):
        self.quit_requested = True

    def adjust_fps(self, delta):
        self.game.target_fps = max(30, min(360, self.game.target_fps + delta))
        self.game.save_settings()

    def toggle_fps_display(self):
        self.game.show_fps = not self.game.show_fps
        self.game.save_settings()

    def begin_rebind(self, action):
        self.rebinding = action

    def set_stats_tab(self, tab):
        self.stats_tab = tab

    # ---------- input ----------
    def event_loop(self, event):
        super().event_loop(event)
        if event.type == pygame.KEYDOWN and self.rebinding is not None:
            if event.key != pygame.K_ESCAPE and event.key != pygame.K_UNKNOWN:
                if not self.game.rebind(self.rebinding, event.key):
                    self.message = "That key is reserved by a movement or fire binding."
                    self.rebinding = None
                    return
            self.message = ""
            self.rebinding = None
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rebinding is not None:
                self.rebinding = None
                return
            point = self.get_position_local(pygame.mouse.get_pos())
            for rect, callback in self.buttons:
                if rect.collidepoint(point):
                    callback()
                    break

    # ---------- drawing ----------
    def render(self):
        surface = self.canvas
        surface.fill(BG)
        self.buttons = []
        self.hover = self.get_position_local(pygame.mouse.get_pos())
        views = {"main": self.draw_main, "settings": self.draw_settings,
                 "stats": self.draw_stats, "unlocks": self.draw_unlocks}
        views[self.view](surface)
        super().render()

    def text(self, surface, string, font, color, **anchor):
        label = font.render(string, True, color)
        surface.blit(label, label.get_rect(**anchor))

    def button(self, surface, rect, label, callback, font=None, active=False):
        rect = pygame.Rect(rect)
        hovered = rect.collidepoint(self.hover)
        pygame.draw.rect(surface, BUTTON_HOVER if hovered or active else BUTTON, rect, border_radius=8)
        pygame.draw.rect(surface, GOLD if active else DIM, rect, 2, border_radius=8)
        self.text(surface, label, font or self.heading_font, TEXT, center=rect.center)
        self.buttons.append((rect, callback))

    def back_button(self, surface):
        self.button(surface, (self.width // 2 - 100, self.height - 80, 200, 50), "Back",
                    lambda: self.go("main"), self.font)

    def draw_main(self, surface):
        self.text(surface, "Rogueshot", self.title_font, GOLD, midtop=(self.width // 2, 70))
        entries = (("Start Game", self.start), ("Settings", lambda: self.go("settings")),
                   ("Achievements", lambda: self.go("stats")), ("Unlocks", lambda: self.go("unlocks")),
                   ("Quit", self.quit))
        for index, (label, callback) in enumerate(entries):
            self.button(surface, (self.width // 2 - 200, 220 + index * 100, 400, 76), label, callback)

    def draw_settings(self, surface):
        self.text(surface, "Settings", self.heading_font, GOLD, midtop=(self.width // 2, 50))
        game = self.game
        self.text(surface, "Target FPS", self.font, TEXT, topleft=(50, 120))
        self.button(surface, (200, 112, 40, 36), "-", lambda: self.adjust_fps(-10), self.font)
        self.text(surface, str(game.target_fps), self.font, TEXT, center=(285, 130))
        self.button(surface, (330, 112, 40, 36), "+", lambda: self.adjust_fps(10), self.font)
        self.button(surface, (420, 112, 290, 36), f"FPS display: {'On' if game.show_fps else 'Off'}",
                    self.toggle_fps_display, self.font)
        self.text(surface, self.message or "Click a binding, then press a key (Esc cancels). Movement and fire keys must be unique.",
                  self.small_font, GOLD if self.message else DIM, midtop=(self.width // 2, 175))
        per_column = (len(self.binding_labels) + 1) // 2
        for index, (action, label) in enumerate(self.binding_labels):
            column, row = divmod(index, per_column)
            rect = (40 + column * 350, 210 + row * 46, 330, 40)
            key = "..." if self.rebinding == action else pygame.key.name(game.bindings[action]).title()
            self.button(surface, rect, f"{label}: {key}", lambda action=action: self.begin_rebind(action),
                        self.small_font, active=self.rebinding == action)
        self.back_button(surface)

    def draw_stats(self, surface):
        self.text(surface, "Achievements", self.heading_font, GOLD, midtop=(self.width // 2, 50))
        for index, tab in enumerate(("Achievements", "Statistics")):
            self.button(surface, (self.width // 2 - 210 + index * 220, 110, 200, 40), tab,
                        lambda tab=tab: self.set_stats_tab(tab), self.font, active=self.stats_tab == tab)
        if self.stats_tab == "Achievements":
            self.draw_achievements(surface)
        else:
            self.draw_statistics(surface)
        self.back_button(surface)

    def draw_achievements(self, surface):
        stats = self.save.stats
        for index, (name, description, check) in enumerate(ACHIEVEMENTS):
            unlocked = check(stats)
            rect = pygame.Rect(40, 175 + index * 80, self.width - 80, 68)
            pygame.draw.rect(surface, BUTTON if unlocked else (40, 42, 55), rect, border_radius=8)
            pygame.draw.rect(surface, GOLD if unlocked else (70, 72, 90), rect, 2, border_radius=8)
            self.text(surface, name, self.font, TEXT if unlocked else DIM, topleft=(rect.x + 16, rect.y + 10))
            self.text(surface, description, self.small_font, DIM, topleft=(rect.x + 16, rect.y + 38))
            self.text(surface, "Unlocked" if unlocked else "Locked", self.small_font,
                      GOLD if unlocked else DIM, midright=(rect.right - 16, rect.centery))

    def draw_statistics(self, surface):
        stats = self.save.stats
        rows = (("Runs played", stats["runs"]), ("Deaths", stats["deaths"]),
                ("Total kills", stats["total_kills"]), ("Most kills in one run", stats["most_kills_in_run"]),
                ("Highest level", stats["highest_level"]),
                ("Longest run", format_time(stats["longest_run_seconds"])),
                ("Total play time", format_time(stats["total_play_seconds"])))
        for index, (label, value) in enumerate(rows):
            y = 170 + index * 34
            self.text(surface, label, self.font, DIM, topleft=(60, y))
            self.text(surface, str(value), self.font, TEXT, topright=(self.width - 60, y))
        y = 170 + len(rows) * 34 + 20
        self.text(surface, "Enemy", self.small_font, GOLD, topleft=(60, y))
        self.text(surface, "Total kills", self.small_font, GOLD, topright=(self.width - 230, y))
        self.text(surface, "Most in one run", self.small_font, GOLD, topright=(self.width - 60, y))
        names = {enemy_id: enemy["name"] for enemy_id, enemy in self.game.enemy_catalog.items()}
        enemy_ids = list(names) + [key for key in stats["kills_by_enemy"] if key not in names]
        for index, enemy_id in enumerate(enemy_ids):
            row_y = y + 30 + index * 30
            self.text(surface, names.get(enemy_id, enemy_id), self.font, TEXT, topleft=(60, row_y))
            self.text(surface, str(stats["kills_by_enemy"].get(enemy_id, 0)), self.font, TEXT,
                      topright=(self.width - 230, row_y))
            self.text(surface, str(stats["most_kills_by_enemy"].get(enemy_id, 0)), self.font, TEXT,
                      topright=(self.width - 60, row_y))

    def draw_unlocks(self, surface):
        self.text(surface, "Unlocks", self.heading_font, GOLD, midtop=(self.width // 2, 50))
        self.text(surface, "Nothing to unlock yet.", self.font, DIM, center=(self.width // 2, self.height // 2))
        self.back_button(surface)
