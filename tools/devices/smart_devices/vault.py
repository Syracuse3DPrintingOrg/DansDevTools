"""Passwords and keys, each kept for the address it was given for and sent to no other.

A device is known by its MAC address, but its password belongs to an origin (scheme, address, port): after a
router hands the address to something else, that something must not be sent it. A person can say that a
password goes along to a device's new address, and this tool does so itself after it moved the device.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path


class Vault:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.kept: dict[str, dict] = {}          # name: {"at": origin, "user": text, "secret": text}
        try:
            raw = json.loads(path.read_text()[:2_000_000]) if path else {}
        except (OSError, ValueError):
            raw = {}
        for name, v in raw.items() if isinstance(raw, dict) else ():
            if isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ("at", "user", "secret")):
                self.kept[name] = {k: v[k] for k in ("at", "user", "secret")}

    def _save(self) -> None:
        if not self.path:
            return
        tmp = self.path.with_suffix(".part")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.kept, f)
        tmp.replace(self.path)

    def get(self, name: str, at: str) -> tuple[str, str] | None:
        """(user, secret) when one is kept for this address."""
        with self.lock:
            v = self.kept.get(name)
            return (v["user"], v["secret"]) if v and at and v["at"] == at else None

    def has(self, name: str) -> bool:
        with self.lock:
            return name in self.kept

    def elsewhere(self, name: str, at: str) -> str:
        """The address one is kept for, when it is not this one."""
        with self.lock:
            v = self.kept.get(name)
            return v["at"] if v and v["at"] != at else ""

    def set(self, name: str, at: str, secret: str, user: str = "admin") -> None:
        if not secret or len(secret) > 512 or len(user) > 128 or re.search(r"[\x00-\x1f\x7f]", secret + user):
            raise ValueError("A password is one line of text.")
        with self.lock:
            if len(self.kept) > 2000:
                raise ValueError("No more passwords fit on this device.")
            self.kept[name] = {"at": at, "user": user, "secret": secret}
            self._save()

    def move(self, name: str, at: str) -> None:
        """The same device now answers at another address, and somebody who knows said so."""
        with self.lock:
            if name in self.kept:
                self.kept[name]["at"] = at
                self._save()

    def forget(self, name: str) -> None:
        with self.lock:
            if self.kept.pop(name, None):
                self._save()
