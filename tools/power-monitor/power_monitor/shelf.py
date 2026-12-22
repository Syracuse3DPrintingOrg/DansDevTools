"""What was found out with a tester or a meter: cables, chargers, what a phone took, and each meter's limits. gear.json in the state directory."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .channels import ID, write_json
from .settings import NAME, SettingsError, number

LISTS = ("cables", "chargers", "runs")
MOST = 60


def name_of(value, what: str = "a name") -> str:
    if not isinstance(value, str) or not NAME.match(value.strip()):
        raise SettingsError(f"Give it {what}: up to 40 characters, without < or >.")
    return value.strip()


def check_limits(data) -> dict | None:
    """{"lo", "hi"}, either one may be left out. None for none."""
    if data is None:
        return None
    if not isinstance(data, dict):
        raise SettingsError("Limits have a lowest and a highest value.")
    out = {k: number(data.get(k), "The limit", -1e12, 1e12, blank=True) for k in ("lo", "hi")}
    if out["lo"] is None and out["hi"] is None:
        return None
    if None not in out.values() and out["lo"] >= out["hi"]:
        raise SettingsError("The low limit has to be under the high one.")
    return out


class Shelf:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.data: dict = {**{k: [] for k in LISTS}, "meters": {}, "counting": {}}
        try:
            raw = json.loads(path.read_text()[:4_000_000])
        except (OSError, ValueError):
            raw = {}
        if not isinstance(raw, dict):
            return
        for k in LISTS:
            if isinstance(raw.get(k), list):
                self.data[k] = [r for r in raw[k] if isinstance(r, dict) and isinstance(r.get("id"), str)][:MOST]
        for k in ("meters", "counting"):
            if isinstance(raw.get(k), dict):
                self.data[k] = {c: v for c, v in raw[k].items() if ID.match(c) and isinstance(v, dict)}

    def _save(self) -> None:
        write_json(self.path, {"format": "power-monitor-gear/1", **self.data})

    def put(self, kind: str, item: dict) -> dict:
        """Keep one, newest first."""
        with self.lock:
            taken = {r["id"] for r in self.data[kind]}
            n = int(time.time() * 1000)
            while f"{n:x}" in taken:
                n += 1
            item = {**item, "id": f"{n:x}", "at": item.get("at") or time.time()}
            self.data[kind] = [item, *self.data[kind]][:MOST]
            self._save()
            return item

    def remove(self, kind: str, ident: str) -> dict:
        """Take one away, and answer with what puts it back."""
        with self.lock:
            at = next((i for i, r in enumerate(self.data[kind]) if r["id"] == ident), None)
            if at is None:
                raise SettingsError("It is gone already.")
            item = self.data[kind].pop(at)
            self._save()
            return item

    def rename(self, kind: str, ident: str, name: str) -> None:
        with self.lock:
            item = next((r for r in self.data[kind] if r["id"] == ident), None)
            if item is None:
                raise SettingsError("It is gone already.")
            item["name"] = name
            self._save()

    def keep(self, kind: str, cid: str, value: dict | None) -> None:
        """A source's own entry: a meter's limits, or a count under way. None forgets it."""
        with self.lock:
            if value is None and cid not in self.data[kind]:
                return
            self.data[kind] = {**{c: v for c, v in self.data[kind].items() if c != cid}, **({cid: value} if value is not None else {})}
            self._save()

    def of(self, kind: str):
        with self.lock:
            return list(self.data[kind]) if kind in LISTS else dict(self.data[kind])
