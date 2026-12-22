"""Settings from the environment. Every path has a default that suits the container."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

SECRET_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DDT_DATA_DIR", "/data")))
    secrets_dir: Path = field(default_factory=lambda: Path(os.environ.get("DDT_SECRETS_DIR", "/secrets")))
    hosts: tuple[str, ...] = field(default_factory=lambda: tuple(
        h.strip().lower() for h in os.environ.get("DDT_HOSTS", "127.0.0.1,localhost").split(",")
        if h.strip()))
    probe_every: int = field(default_factory=lambda: int(os.environ.get("DDT_PROBE_EVERY", "60")))
    inspect_every: int = field(default_factory=lambda: int(os.environ.get("DDT_INSPECT_EVERY", "300")))
    background: bool = field(default_factory=lambda: os.environ.get("DDT_BACKGROUND", "1") == "1")
    auth: str = field(default_factory=lambda: os.environ.get("DDT_AUTH", "password").strip().lower())
    # Publish the modules that came with the console when it starts.
    built_in: bool = field(default_factory=lambda: os.environ.get("DDT_BUILT_IN", "1") == "1")
    commit: str = field(default_factory=lambda: os.environ.get("APP_COMMIT", "unknown"))

    def __post_init__(self) -> None:
        if self.auth not in ("password", "proxy"):
            raise ValueError("DDT_AUTH is password or proxy")

    @property
    def kept_secrets_dir(self) -> Path:
        """What the console made itself. The secrets folder is somebody else's, and may be read-only."""
        return self.data_dir / "secrets"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "console.db"

    @property
    def builds_dir(self) -> Path:
        return self.data_dir / "builds"

    @property
    def known_hosts(self) -> Path:
        return self.data_dir / "known_hosts"

    @property
    def publish_key_hash_file(self) -> Path:
        return self.secret_path("publish-key.sha256") or self.secrets_dir / "publish-key.sha256"

    @staticmethod
    def name_ok(name: str) -> bool:
        return bool(name and SECRET_NAME.match(name))

    def secret_path(self, name: str) -> Path | None:
        """A file in the secrets folder, or one the console made, by a name that cannot leave them."""
        if not self.name_ok(name):
            return None
        return next((p for p in (self.secrets_dir / name, self.kept_secrets_dir / name) if p.is_file()), None)

    def secret(self, name: str) -> str | None:
        path = self.secret_path(name)
        return path.read_text().strip() if path else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
