#!/usr/bin/env python3
"""Write ddtlib/packages.json: every Python package DDT installs, with its version, licence and address.

    for d in console tools/*/; do (cd $d && uv sync --frozen --no-dev); done
    python3 scripts/packages.py            write it
    python3 scripts/packages.py --check    fail when a lock file has moved on

What is installed is read from each uv.lock, without the packages only the tests use. The licences
come from the packages themselves, so they have to be installed when the file is written.
"""

import json
import re
import sys
import tomllib
from email.parser import HeaderParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ddtlib" / "packages.json"
# Said by the project itself, where its package names no licence or only a file.
KNOWN = json.loads((ROOT / "scripts" / "package-licences.json").read_text())
# In the lock files for other systems or older Pythons, and not installed on a device or in the console.
ELSEWHERE = re.compile(r"^(pyobjc-|winrt-|backports-zstd$|brotlicffi$|chardet$)")
CLASSIFIER = "License :: OSI Approved :: "


def locked(folder: Path) -> dict[str, str]:
    """The packages a normal install brings, from the project's own dependencies down."""
    lock = tomllib.loads((folder / "uv.lock").read_text())
    by = {}
    for p in lock["package"]:
        by.setdefault(p["name"], []).append(p)
    name = tomllib.loads((folder / "pyproject.toml").read_text())["project"]["name"]
    todo, seen, out = [(name, ())], set(), {}
    while todo:
        at, extras = todo.pop()
        if (at, extras) in seen:
            continue
        seen.add((at, extras))
        for p in by.get(at, []):
            if at != name:
                out[at] = p.get("version", "")
            deps = list(p.get("dependencies", []))
            for e in extras:
                deps += p.get("optional-dependencies", {}).get(e, [])
            todo += [(d["name"], tuple(sorted(d.get("extra", [])))) for d in deps]
    return out


def licence(meta) -> str:
    said = meta.get("License-Expression") or ""
    if not said:
        short = (meta.get("License") or "").strip()
        said = short if short and len(short) < 60 and "\n" not in short and short.upper() != "UNKNOWN" else ""
    if not said:
        said = " OR ".join(c[len(CLASSIFIER):] for c in meta.get_all("Classifier") or [] if c.startswith(CLASSIFIER))
    return said


def address(meta) -> str:
    urls = {}
    for line in meta.get_all("Project-URL") or []:
        label, _, url = line.partition(",")
        urls[label.strip().lower()] = url.strip()
    for key in ("source", "source code", "repository", "github", "homepage", "home"):
        if urls.get(key):
            return urls[key]
    return meta.get("Home-page") or next(iter(urls.values()), "")


def main() -> None:
    folders = [ROOT / "console", *sorted(p.parent for p in (ROOT / "tools").glob("*/uv.lock"))]
    used: dict[tuple[str, str], list[str]] = {}
    for f in folders:
        for name, version in locked(f).items():
            if ELSEWHERE.match(name):
                continue
            used.setdefault((name, version), []).append(f.name)
    if "--check" in sys.argv:
        have = {(p["name"], p["version"]) for p in json.loads(OUT.read_text())}
        moved = sorted(set(used) ^ have)
        if moved:
            sys.exit("ddtlib/packages.json is out of date: " + ", ".join(" ".join(m) for m in moved[:12]) + ". Run scripts/packages.py")
        print(f"{len(have)} packages, up to date")
        return
    metas = {}
    for f in folders:
        for path in (f / ".venv").glob("lib/python*/site-packages/*.dist-info/METADATA"):
            m = HeaderParser().parsestr(path.read_text(errors="replace"))
            metas[(re.sub(r"[-_.]+", "-", m["Name"]).lower(), m["Version"])] = m
    rows, missing = [], []
    for (name, version), where in sorted(used.items()):
        m = metas.get((name, version))
        known = KNOWN.get(name, {})
        said = known.get("license") or (licence(m) if m else "")
        if not said:
            missing.append(f"{name} {version}" + ("" if m else " (not installed here)"))
        rows.append({"name": name, "version": version, "license": said, "url": known.get("url") or (address(m) if m else "") or f"https://pypi.org/project/{name}/",
                     "used_by": sorted(where)})
    if missing:
        sys.exit("No licence found for: " + ", ".join(missing) + ". Look each up and add it to scripts/package-licences.json")
    OUT.write_text(json.dumps(rows, indent=1) + "\n")
    print(f"{len(rows)} packages")


if __name__ == "__main__":
    main()
