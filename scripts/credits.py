#!/usr/bin/env python3
"""Write THIRD_PARTY.md from ddtlib/credits.toml and ddtlib/packages.json. With --check, only say whether it is up to date."""

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD_PARTY.md"


def text() -> str:
    data = tomllib.loads((ROOT / "ddtlib" / "credits.toml").read_text())
    packages = json.loads((ROOT / "ddtlib" / "packages.json").read_text())
    out = ["# Third-party projects", "",
           "DDT's own code is under the MIT License. It is built on the work of the projects below, each under its own licence. "
           "Thank you to everybody who makes them.", "",
           "No code under the GPL is part of DDT. Programs under the GPL are installed on a device from Debian or PyPI and run as programs "
           "of their own. Libraries under the LGPL and the MPL are used unchanged, and each can be replaced. A module that needs to include "
           "code under a licence that does not go with MIT is made and shared separately (see docs/MODULES.md)."]
    for key, title in data["groups"].items():
        out += ["", f"## {title}", "", "| Project | Licence | What for |", "|---|---|---|"]
        for p in data["project"]:
            if p["group"] == key:
                name = f"[{p['name']}]({p['url']})" if p.get("url") else p["name"]
                licence = f"[{p['license']}]({p['text']})" if p.get("text") else p["license"]
                out.append(f"| {name} | {licence} | {p['for']} |")
    out += ["", "## Python packages", "",
            "Installed from PyPI at the versions in each `uv.lock`, for the console and the tools named. Each brings its licence with it.", "",
            "| Package | Version | Licence | Used by |", "|---|---|---|---|"]
    for p in packages:
        used = p["used_by"]
        who = ", ".join(used) if len(used) < 7 else f"{len(used)} of DDT's parts"
        out.append(f"| [{p['name']}]({p['url']}) | {p['version']} | {p['license']} | {who} |")
    return "\n".join(out) + "\n"


def main() -> None:
    if "--check" in sys.argv:
        if not OUT.is_file() or OUT.read_text() != text():
            sys.exit("THIRD_PARTY.md is out of date: run python3 scripts/credits.py")
        print("THIRD_PARTY.md is up to date")
        return
    OUT.write_text(text())
    print(f"Wrote {OUT.name}")


if __name__ == "__main__":
    main()
