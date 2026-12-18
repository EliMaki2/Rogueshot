import json
import os
from pathlib import Path

import pygame

SAVE_PATH = Path(__file__).resolve().parent / "save.json"

STAT_DEFAULTS = {
    "runs": 0,
    "deaths": 0,
    "total_kills": 0,
    "kills_by_enemy": {},
    "most_kills_by_enemy": {},
    "most_kills_in_run": 0,
    "highest_level": 0,
    "longest_run_seconds": 0,
    "total_play_seconds": 0,
}


def _count_map(value):
    if not isinstance(value, dict):
        return {}
    return {str(key): count for key, count in value.items()
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0}


def is_exclusive(action):
    """Movement and fire bindings may not share a key with any other action."""
    return action.startswith(("move_", "aim_"))


def bindings_valid(bindings):
    for action, key in bindings.items():
        if any(other != action and bindings[other] == key and (is_exclusive(action) or is_exclusive(other))
               for other in bindings):
            return False
    return True


class SaveData:
    def __init__(self, path=SAVE_PATH):
        self.path = Path(path)
        self.settings = {}
        self.stats = json.loads(json.dumps(STAT_DEFAULTS))
        self.load()

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if isinstance(data.get("settings"), dict):
            self.settings = data["settings"]
        stats = data.get("stats")
        if isinstance(stats, dict):
            for key, default in STAT_DEFAULTS.items():
                value = stats.get(key)
                if isinstance(default, dict):
                    self.stats[key] = _count_map(value)
                elif isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                    self.stats[key] = value

    def save(self):
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps({"settings": self.settings, "stats": self.stats}, indent=2),
                            encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass

    def record_run(self, kills_by_enemy, level, seconds, died):
        stats = self.stats
        total = sum(kills_by_enemy.values())
        stats["runs"] += 1
        stats["deaths"] += 1 if died else 0
        stats["total_kills"] += total
        for enemy_id, count in kills_by_enemy.items():
            stats["kills_by_enemy"][enemy_id] = stats["kills_by_enemy"].get(enemy_id, 0) + count
            if count > stats["most_kills_by_enemy"].get(enemy_id, 0):
                stats["most_kills_by_enemy"][enemy_id] = count
        stats["most_kills_in_run"] = max(stats["most_kills_in_run"], total)
        stats["highest_level"] = max(stats["highest_level"], level)
        stats["longest_run_seconds"] = max(stats["longest_run_seconds"], seconds)
        stats["total_play_seconds"] += seconds
        self.save()

    def load_bindings(self, bindings):
        """Overlay saved key names onto bindings, ignoring invalid or duplicate entries."""
        saved = self.settings.get("bindings")
        if not isinstance(saved, dict):
            return
        loaded = dict(bindings)
        for action in bindings:
            name = saved.get(action)
            if not isinstance(name, str):
                continue
            try:
                loaded[action] = pygame.key.key_code(name)
            except ValueError:
                continue
        if bindings_valid(loaded):
            bindings.update(loaded)

    @staticmethod
    def bindings_to_names(bindings):
        return {action: pygame.key.name(key) for action, key in bindings.items()}
