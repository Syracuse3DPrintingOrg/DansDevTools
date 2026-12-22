"""The deck's view of this device: the launcher, and each tool's own keys. Standard library HTTP.

Everything runs on 127.0.0.1. Answers from other processes are checked
before they are used: names, ports and paths the same way the launcher
checks manifests.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
PATH = re.compile(r"^/(?!/)[A-Za-z0-9._~/?&=-]{0,200}$")
SELF = "stream-deck"
LAUNCHER_PORT = int(os.environ.get("STREAM_DECK_LAUNCHER_PORT", "8700"))
MAX_ANSWER = 256_000


class LinkError(RuntimeError):
    """A short reason, shown on the key that was pressed."""


def _request(url: str, body: dict | None = None, timeout: float = 2.0) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"content-type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(MAX_ANSWER)
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read(4000)).get("detail")
        except (ValueError, AttributeError):
            detail = None
        raise LinkError(_short(detail) if isinstance(detail, str) else f"Error {err.code}") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise LinkError("No answer") from None
    try:
        out = json.loads(raw)
    except ValueError:
        raise LinkError("Bad answer") from None
    if not isinstance(out, dict):
        raise LinkError("Bad answer")
    return out


def _short(text: str) -> str:
    """A refusal in a few words for a key: 'Writes are off ...' becomes 'Writes off'."""
    low = text.lower()
    if "writes are off" in low:
        return "Writes off"
    if "not connected" in low:
        return "Offline"
    return text[:18]


def _checked(raw: dict) -> dict | None:
    name, port = raw.get("name"), raw.get("port")
    if not isinstance(name, str) or not NAME.match(name) or name == SELF:
        return None
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        return None
    deck = raw.get("deck") if isinstance(raw.get("deck"), str) and PATH.match(raw["deck"]) else ""
    title = raw.get("title") if isinstance(raw.get("title"), str) else name
    return {"name": name, "title": " ".join(title.split())[:40] or name, "port": port, "deck": deck,
            "up": raw.get("up") is True}


def from_manifests(root: Path | None = None) -> list[dict]:
    """The tools on this device read from /opt/ddt, for when the launcher is not installed."""
    root = root or Path(os.environ.get("STREAM_DECK_TOOLS_DIR", "/opt/ddt"))
    out = []
    for manifest in sorted(root.glob("*/tool.toml")) if root.is_dir() else []:
        try:
            data = tomllib.loads(manifest.read_text()[:64_000])
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            continue
        if data.get("kind", "pi") != "pi" or data.get("name") == "launcher":
            continue
        tool = _checked({**data, "up": True})
        if tool:
            out.append(tool)
    return sorted(out, key=lambda t: t["title"].lower())


class Device:
    """The launcher (when installed) and the tools it lists."""

    def __init__(self, launcher_port: int = LAUNCHER_PORT) -> None:
        self.base = f"http://127.0.0.1:{launcher_port}"
        self.launcher = False

    def tools(self) -> list[dict]:
        try:
            answer = _request(self.base + "/api/tools")
            self.launcher = True
            raw = answer.get("tools") if isinstance(answer.get("tools"), list) else []
            return [t for t in (_checked(x) for x in raw[:100] if isinstance(x, dict)) if t]
        except LinkError:
            self.launcher = False
            return from_manifests()

    def screen(self) -> tuple[str, int] | None:
        """(the tool on the launcher's screen or '', its change number), or None without a launcher."""
        try:
            answer = _request(self.base + "/api/screen", timeout=1.0)
        except LinkError:
            return None
        name, seq = answer.get("open"), answer.get("seq")
        if not isinstance(name, str) or (name and not NAME.match(name)) or not isinstance(seq, int):
            return None
        return name, seq

    def show(self, name: str) -> None:
        """Open a tool on the launcher's screen ('' for its home). Nothing happens without a launcher."""
        try:
            _request(self.base + "/api/screen", {"open": name})
        except LinkError:
            pass

    def device(self, what: str, body: dict) -> dict:
        """Ask the launcher for something the device does: a picture of the screen, the screen off. It takes that from this device only."""
        if not self.launcher:
            raise LinkError("No launcher")
        return _request(f"{self.base}/api/{what}", body, timeout=12.0)

    def logo(self, name: str) -> bytes | None:
        """A tool's logo, as the launcher shows it, or from its folder."""
        if not NAME.match(name):
            return None
        try:
            if self.launcher:
                with urllib.request.urlopen(f"{self.base}/api/tools/{name}/icon.svg", timeout=2.0) as r:
                    return r.read(65537)[:65536]
            for file in ("icon.svg", ".ddt-icon.svg"):
                path = Path(os.environ.get("STREAM_DECK_TOOLS_DIR", "/opt/ddt")) / name / file
                if path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536:
                    return path.read_bytes()
        except (urllib.error.URLError, OSError):
            pass
        return None

    @staticmethod
    def keys(tool: dict) -> dict | None:
        if not tool.get("deck"):
            return None
        try:
            return _request(f"http://127.0.0.1:{tool['port']}{tool['deck']}")
        except LinkError:
            return None

    @staticmethod
    def press(tool: dict, key_id: str) -> str:
        """Press one of a tool's keys. Returns a short note for the key ('' when it simply worked)."""
        if not tool.get("deck"):
            return "No keys"
        answer = _request(f"http://127.0.0.1:{tool['port']}{tool['deck']}", {"id": key_id}, timeout=8.0)
        note = answer.get("note")
        return _short(note) if isinstance(note, str) else ""
