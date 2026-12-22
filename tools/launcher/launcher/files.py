"""The device's Files: screenshots, and what tools save. One flat folder in the launcher's state."""

from __future__ import annotations

import re
import time
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
MOST_BYTES = 64 * 1024 * 1024
MOST_FILES = 2000
KEEP_FREE = 512 * 1024 * 1024
KINDS = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "csv": "text/csv",
         "json": "application/json", "txt": "text/plain", "log": "text/plain", "md": "text/plain", "toml": "text/plain",
         "geojson": "application/json", "vcd": "text/plain", "jsonl": "text/plain"}


class FileError(ValueError):
    pass


def clean(name: str) -> str:
    """A safe file name from what a tool offers, or FileError."""
    name = re.sub(r"[^A-Za-z0-9._ ()-]+", "-", str(name).rsplit("/", 1)[-1]).strip(" .-")[:120]
    if not NAME.match(name):
        raise FileError("That is not a file name.")
    return name


class Files:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        p = self.folder / name
        if not NAME.match(name) or p.is_symlink() or not p.is_file():
            raise FileError("That file is not here any more.")
        return p

    def listing(self) -> list[dict]:
        out = []
        for p in self.folder.iterdir():
            if p.is_file() and not p.is_symlink() and NAME.match(p.name) and not p.name.endswith(".part"):
                st = p.stat()
                out.append({"name": p.name, "size": st.st_size, "time": st.st_mtime, "type": KINDS.get(p.suffix[1:].lower(), "")})
        return sorted(out, key=lambda f: -f["time"])[:MOST_FILES]

    def save(self, name: str, data: bytes) -> dict:
        import shutil
        if len(data) > MOST_BYTES:
            raise FileError("That file is too big to keep on this device (64 MB is the most).")
        if shutil.disk_usage(self.folder).free < KEEP_FREE + len(data):
            raise FileError("The device's storage is nearly full. Delete or copy some files first.")
        name = clean(name)
        stem, dot, end = name.rpartition(".")
        if not dot:
            stem, end = name, ""
        n, final = 1, name
        while (self.folder / final).exists():   # never over a file that is there
            n += 1
            final = f"{stem[:110]} ({n}){dot}{end}"
        tmp = self.folder / (final[:110] + ".part")
        tmp.write_bytes(data)
        tmp.replace(self.folder / final)
        return {"name": final, "size": len(data), "time": time.time()}

    def delete(self, name: str) -> None:
        self.path(name).unlink()

    def kind(self, name: str) -> str:
        return KINDS.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream")
