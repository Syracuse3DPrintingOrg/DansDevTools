"""The console's own keys: the SSH key it signs in to devices with, and the publish key for `ddt publish`.

A key that is put in the secrets folder is used as it is. Without one the console
makes its own and keeps it with its data.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import subprocess
from pathlib import Path

from .config import get_settings


def _write(name: str, value: str) -> Path:
    folder = get_settings().kept_secrets_dir
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / name
    fd = os.open(path.with_name(name + ".new"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    os.replace(path.with_name(name + ".new"), path)
    return path


def save(name: str, value: str) -> None:
    """Keep a secret the console made itself, such as a new board's key."""
    if not get_settings().name_ok(name):
        raise ValueError("not a secret's name")
    _write(name, value.strip() + "\n")


def ensure_ssh_key() -> None:
    settings = get_settings()
    if settings.secret_path("ssh_key"):
        return
    folder = settings.kept_secrets_dir
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "ddt-console", "-f", str(folder / "ssh_key")],
                   check=True, capture_output=True, timeout=30)


def public_key() -> str:
    """The public half of the console's SSH key, or "" when it cannot be read."""
    path = get_settings().secret_path("ssh_key")
    if path is None:
        return ""
    try:
        out = subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", str(path)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return " ".join(out.stdout.split()[:2] + ["ddt-console"]) if out.returncode == 0 and out.stdout.strip() else ""


def new_publish_key() -> str:
    """A new key for `ddt publish`. Only its SHA-256 is kept, so it is shown this once."""
    key = "ddt_" + secrets.token_urlsafe(32)
    _write("publish-key.sha256", hashlib.sha256(key.encode()).hexdigest() + "\n")
    return key


def forget_host(address: str, port: int) -> None:
    """Drop a device's recorded host key, after it was set up again."""
    path = get_settings().known_hosts
    if path.is_file():
        name = address if port == 22 else f"[{address}]:{port}"
        subprocess.run(["ssh-keygen", "-R", name, "-f", str(path)], capture_output=True, timeout=10)
