"""The deck's settings, kept as JSON in the state directory, and what the controller reports back."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DEFAULTS = {"brightness": 60, "dim_after": 10, "dim_to": 10, "turned": False}
LIMITS = {"brightness": (5, 100), "dim_after": (0, 240), "dim_to": (0, 100)}


class SettingsError(ValueError):
    pass


def state_dir() -> Path:
    return Path(os.environ.get("STREAM_DECK_STATE_DIR", "/var/lib/stream-deck"))


def check(raw: dict) -> dict:
    """Settings from a form or a file, checked. Missing fields keep their defaults."""
    if not isinstance(raw, dict):
        raise SettingsError("Settings are an object")
    out = dict(DEFAULTS)
    for key, (low, high) in LIMITS.items():
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise SettingsError(f"{key} is a whole number from {low} to {high}")
        out[key] = value
    if "turned" in raw:
        if not isinstance(raw["turned"], bool):
            raise SettingsError("turned is true or false")
        out["turned"] = raw["turned"]
    return out


class Settings:
    """Read once at start, saved on change; the controller watches `version`."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or state_dir() / "settings.json"
        self.lock = threading.Lock()
        self.version = 0
        try:
            self.values = check(json.loads(self.path.read_text()))
        except (OSError, ValueError):
            self.values = dict(DEFAULTS)

    def get(self) -> dict:
        with self.lock:
            return dict(self.values)

    def save(self, raw: dict) -> dict:
        values = check({**self.get(), **raw})
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(values, indent=1) + "\n")
            os.replace(tmp, self.path)
            self.values = values
            self.version += 1
        return values


class Status:
    """What the controller knows, for the page: the deck, what it shows, and the last problem."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.deck: dict | None = None
        self.place, self.page = "home", 0
        self.problem = ""

    def set(self, **values) -> None:
        with self.lock:
            for k, v in values.items():
                setattr(self, k, v)

    def get(self) -> dict:
        with self.lock:
            return {"deck": self.deck, "place": self.place, "page": self.page, "problem": self.problem}
