"""Storage and rendering for set-scoped, editable sprite drawing commands."""

import json
import os
from pathlib import Path
import re
import tempfile

import pygame


SET_DIRECTORY = Path(__file__).resolve().parent / "sprite_sets"
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


def valid_name(name):
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise ValueError("Names must be 1-64 letters, digits, underscores or hyphens.")
    return name


def set_path(name, directory=SET_DIRECTORY):
    return Path(directory) / (valid_name(name) + ".json")


def _integer(value, minimum, maximum, description):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{description} must be an integer from {minimum} to {maximum}.")


def validate_set(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Unsupported or invalid sprite set format.")
    valid_name(data.get("name"))
    sprites = data.get("sprites")
    if not isinstance(sprites, list):
        raise ValueError("Sprites must be a list.")
    sprite_names = set()
    for sprite in sprites:
        if not isinstance(sprite, dict):
            raise ValueError("Invalid sprite.")
        name = valid_name(sprite.get("name"))
        if name in sprite_names:
            raise ValueError(f"Duplicate sprite: {name}")
        sprite_names.add(name)
        size = sprite.get("size")
        if not isinstance(size, list) or len(size) != 2:
            raise ValueError("Sprite size must contain width and height.")
        for value in size:
            _integer(value, 1, 2048, "Sprite dimension")
        hitboxes = sprite.get("hitboxes")
        if not isinstance(hitboxes, list):
            raise ValueError("Hitboxes must be a list.")
        for box in hitboxes:
            if not isinstance(box, list) or len(box) != 4:
                raise ValueError("Each hitbox must contain x, y, width and height.")
            for value in box[:2]:
                _integer(value, -2048, 2048, "Hitbox position")
            for value in box[2:]:
                _integer(value, 1, 2048, "Hitbox dimension")
        costumes = sprite.get("costumes")
        if not isinstance(costumes, list) or not costumes:
            raise ValueError("Every sprite needs at least one costume.")
        costume_names = set()
        for costume in costumes:
            if not isinstance(costume, dict):
                raise ValueError("Invalid costume.")
            name = valid_name(costume.get("name"))
            if name in costume_names:
                raise ValueError(f"Duplicate costume: {name}")
            costume_names.add(name)
            shapes = costume.get("shapes")
            if not isinstance(shapes, list):
                raise ValueError("Shapes must be a list.")
            for shape in shapes:
                _validate_shape(shape)
    return data


def _validate_shape(shape):
    if not isinstance(shape, dict) or shape.get("type") not in ("rect", "circle", "polygon", "line"):
        raise ValueError("Invalid shape type.")
    color = shape.get("color")
    if not isinstance(color, list) or len(color) != 3:
        raise ValueError("Shape color must contain red, green and blue.")
    for channel in color:
        _integer(channel, 0, 255, "Color channel")
    _integer(shape.get("width"), 0, 2048, "Thickness")
    points = shape.get("points")
    kind = shape["type"]
    if kind == "line" and shape["width"] == 0:
        raise ValueError("Line thickness must be at least 1.")
    if not isinstance(points, list) or (len(points) != 2 if kind != "polygon" else len(points) < 3):
        raise ValueError("Invalid shape points.")
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError("Each point must contain x and y.")
        for coordinate in point:
            _integer(coordinate, -2048, 2048, "Shape coordinate")
    if kind == "rect" and (points[0][0] == points[1][0] or points[0][1] == points[1][1]):
        raise ValueError("Rectangles must have nonzero width and height.")
    if kind == "circle" and points[0] == points[1]:
        raise ValueError("Circles must have a nonzero radius.")
    if kind == "line" and points[0] == points[1]:
        raise ValueError("Lines must have distinct endpoints.")


def list_sets(directory=SET_DIRECTORY):
    directory = Path(directory)
    return sorted(path.stem for path in directory.glob("*.json") if NAME_PATTERN.fullmatch(path.stem))


def load_set(name, directory=SET_DIRECTORY):
    path = set_path(name, directory)
    with path.open(encoding="utf-8") as file:
        data = validate_set(json.load(file))
    if data["name"] != name:
        raise ValueError(f"Set name does not match filename: {path.name}")
    return data


def save_set(data, directory=SET_DIRECTORY, previous_name=None):
    validate_set(data)
    directory = Path(directory)
    if previous_name and previous_name != data["name"] and previous_name.casefold() == data["name"].casefold():
        raise ValueError("Set renames must change more than letter case.")
    path = set_path(data["name"], directory)
    old_path = set_path(previous_name, directory) if previous_name else None
    if path.exists() and path != old_path:
        raise FileExistsError(f"Set already exists: {data['name']}")
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory,
                                         suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump(data, file, indent=2)
            file.write("\n")
        os.replace(temporary, path)
        temporary = None
        if old_path is not None and old_path != path:
            old_path.unlink()
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return data["name"]


def draw_shape(surface, shape):
    kind = shape["type"]
    points = shape["points"]
    color = shape["color"]
    width = shape["width"]
    if kind == "rect":
        rect = pygame.Rect(points[0], (points[1][0] - points[0][0], points[1][1] - points[0][1]))
        rect.normalize()
        pygame.draw.rect(surface, color, rect, width)
    elif kind == "circle":
        radius = round(pygame.Vector2(points[0]).distance_to(points[1]))
        pygame.draw.circle(surface, color, points[0], radius, width)
    elif kind == "line":
        pygame.draw.line(surface, color, points[0], points[1], width)
    else:
        pygame.draw.polygon(surface, color, points, width)


def render_costume(sprite, costume):
    surface = pygame.Surface(sprite["size"], pygame.SRCALPHA)
    for shape in costume["shapes"]:
        draw_shape(surface, shape)
    return surface


def load_sprite(set_name, sprite_name, directory=SET_DIRECTORY):
    """Return (costume surfaces, hitboxes) for a sprite in the specified set."""
    data = load_set(set_name, directory)
    for sprite in data["sprites"]:
        if sprite["name"] == sprite_name:
            return ([render_costume(sprite, costume) for costume in sprite["costumes"]],
                    [pygame.Rect(box) for box in sprite["hitboxes"]])
    raise KeyError(f"Sprite {sprite_name!r} not found in set {set_name!r}")
