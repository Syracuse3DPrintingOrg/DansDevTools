"""What the About page shows: the notice, the modules, and the projects DDT is built on."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

import ddtlib

from . import db

ROOT = Path(ddtlib.__file__).resolve().parent.parent
NOTICE_VERSION = "1"        # raise it when DISCLAIMER.md changes in substance: it is then shown again


@lru_cache(maxsize=1)
def notice() -> list[tuple[str, list[str] | str]]:
    """DISCLAIMER.md as ("h" | "p" | "ul", text) blocks. It uses headings, paragraphs and lists only."""
    out: list[tuple[str, list[str] | str]] = []
    for block in (ROOT / "DISCLAIMER.md").read_text().split("\n\n"):
        block = block.strip()
        if block.startswith("# ") or not block:
            continue
        if block.startswith("## "):
            out.append(("h", block[3:]))
        elif block.startswith("- "):
            out.append(("ul", [" ".join(x.split()) for x in block[2:].split("\n- ")]))
        else:
            out.append(("p", " ".join(block.split())))
    return out


@lru_cache(maxsize=1)
def credits() -> list[dict]:
    """The projects in ddtlib/credits.toml, by group."""
    data = tomllib.loads((ROOT / "ddtlib" / "credits.toml").read_text())
    groups: dict[str, list[dict]] = {}
    for item in data["project"]:
        groups.setdefault(item["group"], []).append(item)
    return [{"title": data["groups"][k], "rows": groups[k]} for k in data["groups"] if k in groups]


def notice_read() -> bool:
    with db.session() as conn:
        return db.setting(conn, "notice").split(" ")[0] == NOTICE_VERSION


def accept_notice() -> None:
    with db.session() as conn:
        db.save_setting(conn, "notice", f"{NOTICE_VERSION} {db.now()}")
