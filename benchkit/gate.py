"""The writes switch and one-time confirmations.

A built-in tool only reads until two things are true:

1. Writes are on for it on this device: DDT writes /etc/ddt/<tool>.allow-writes
   (the console's Allow writes, or `ddt allow-writes`). The console refuses
   that on production devices. The file is read again on every write, so
   turning writes off takes effect at once.
2. The person confirmed this one write: the page first asks for a
   confirmation, which names exactly what will be sent and is good once, for
   one minute.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path


class WritesOff(PermissionError):
    pass


def etc_dir() -> Path:
    return Path(os.environ.get("DDT_ETC", "/etc/ddt"))


def switch_path(tool: str) -> Path:
    return etc_dir() / f"{tool}.allow-writes"


def writes_state(tool: str) -> dict:
    """{"on": bool, "since": text, "by": text}. Read on every call."""
    path = switch_path(tool)
    try:
        text = path.read_text()[:2000]
    except FileNotFoundError:
        return {"on": False, "since": "", "by": ""}
    except OSError:
        return {"on": False, "since": "", "by": "", "error": f"cannot read {path}"}
    try:
        info = json.loads(text or "{}")
    except ValueError:
        info = {}
    return {"on": True, "since": str(info.get("on", ""))[:40], "by": str(info.get("by", ""))[:120]}


def require_writes(tool: str) -> None:
    if not writes_state(tool)["on"]:
        raise WritesOff("Writes are off for this tool on this device. Turn them on from the DDT console "
                        "(Allow writes, on a Dev device only).")


class Confirmations:
    """Short-lived, single-use confirmations bound to the exact action they describe."""

    def __init__(self, ttl: float = 60.0) -> None:
        self.ttl = ttl
        self._pending: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _digest(action: dict) -> str:
        return hashlib.sha256(json.dumps(action, sort_keys=True, default=str).encode()).hexdigest()

    def issue(self, action: dict) -> str:
        token = secrets.token_urlsafe(18)
        with self._lock:
            now = time.monotonic()
            self._pending = {k: v for k, v in self._pending.items() if v[0] > now}
            if len(self._pending) > 200:
                self._pending.clear()
            self._pending[token] = (now + self.ttl, self._digest(action))
        return token

    def redeem(self, token: str, action: dict) -> bool:
        """True once, for the action the token was issued for, before it expires."""
        with self._lock:
            entry = self._pending.pop(token or "", None)
        if not entry or entry[0] < time.monotonic():
            return False
        return hmac.compare_digest(entry[1], self._digest(action))
