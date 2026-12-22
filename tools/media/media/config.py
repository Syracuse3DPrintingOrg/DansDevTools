"""The configuration: which player the screen shows, and the shelves on its Browse tab. TOML."""

from __future__ import annotations

import re
import tomllib

ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]{1,120}$")
WORD = re.compile(r"^[a-z][a-z0-9_]{0,60}$")
SCRIPTS = ("play_pause", "volume", "skip")

EXAMPLE = '''# One player: everything goes to it, and nothing else is needed.
player = "media_player.living_room"
volume_max = 75        # the dial stops here
click = 0.5            # how far one click of the dial moves the volume

# Or, for the whole house, a summary sensor and three scripts in place of
# player and volume_max (the README has what each one needs):
# summary = "sensor.now_playing"
# [scripts]
# play_pause = "script.media_play_pause"
# volume = "script.media_volume"
# skip = "script.media_skip"

# A shelf on the Browse tab: a sensor's attribute that lists things to play,
# and the script that plays one of them.
# [[shelf]]
# name = "Playlists"
# entity = "sensor.music_shelves"
# attribute = "playlists"
# script = "script.play_music"
'''


class ConfigError(ValueError):
    pass


def _entity(value, what: str, domain: str = "") -> str:
    if not isinstance(value, str) or not ENTITY.match(value) or (domain and not value.startswith(domain + ".")):
        raise ConfigError(f"{what} must be {'a ' + domain if domain else 'an'} entity, such as {domain or 'sensor'}.name")
    return value


def _number(value, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ConfigError(f"{what} is a number from {low:g} to {high:g}")
    return float(value)


def parse(text: str) -> dict:
    if len(text) > 32768:
        raise ConfigError("The configuration is longer than 32 KB")
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"Not valid TOML: {err}") from None
    unknown = set(raw) - {"player", "summary", "scripts", "volume_max", "click", "shelf"}
    if unknown:
        raise ConfigError(f"Unknown setting: {', '.join(sorted(unknown))}")
    if ("player" in raw) == ("summary" in raw):
        raise ConfigError("Set either player or summary")
    cfg: dict = {"player": "", "summary": "", "scripts": {}, "shelves": [],
                 "volume_max": _number(raw.get("volume_max", 100), "volume_max", 1, 100),
                 "click": _number(raw.get("click", 0.5), "click", 0.5, 5)}
    if "player" in raw:
        cfg["player"] = _entity(raw["player"], "player", "media_player")
    else:
        cfg["summary"] = _entity(raw["summary"], "summary", "sensor")
        scripts = raw.get("scripts")
        if not isinstance(scripts, dict) or set(scripts) != set(SCRIPTS):
            raise ConfigError("With summary, [scripts] needs play_pause, volume and skip")
        cfg["scripts"] = {k: _entity(scripts[k], k, "script") for k in SCRIPTS}
    shelves = raw.get("shelf", [])
    if not isinstance(shelves, list) or len(shelves) > 8:
        raise ConfigError("There can be up to 8 shelves")
    for n, shelf in enumerate(shelves, 1):
        if not isinstance(shelf, dict) or set(shelf) != {"name", "entity", "attribute", "script"}:
            raise ConfigError(f"Shelf {n} needs name, entity, attribute and script")
        name = shelf["name"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 24:
            raise ConfigError(f"Shelf {n}'s name is 1 to 24 characters")
        if not isinstance(shelf["attribute"], str) or not WORD.match(shelf["attribute"]):
            raise ConfigError(f"Shelf {n}'s attribute is not a name")
        cfg["shelves"].append({"name": name.strip(), "attribute": shelf["attribute"],
                               "entity": _entity(shelf["entity"], f"Shelf {n}'s entity"),
                               "script": _entity(shelf["script"], f"Shelf {n}'s script", "script")})
    return cfg


def entities(cfg: dict) -> list[str]:
    """What to follow in Home Assistant."""
    return list(dict.fromkeys([cfg["player"] or cfg["summary"], *(s["entity"] for s in cfg["shelves"])]))
