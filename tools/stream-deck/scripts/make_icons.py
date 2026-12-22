#!/usr/bin/env python3
"""Make stream_deck/assets/icons.json from the Lucide icon set (ISC, https://lucide.dev).

    npm pack lucide-static && tar xzf lucide-static-*.tgz
    python3 scripts/make_icons.py package

Each icon is what is inside its SVG (24 x 24, lines 2 wide), with the words it can be found by. Icons that are the same
drawing under another name are kept once, and the other names lead to it."""

import json
import re
import sys
from pathlib import Path


def main(package: Path) -> None:
    here = Path(__file__).resolve().parent.parent / "stream_deck/assets"
    tags, version = json.loads((package / "tags.json").read_text()), json.loads((package / "package.json").read_text())["version"]
    seen, out, also = {}, {}, {}
    for path in sorted((package / "icons").glob("*.svg"), key=lambda p: (p.stem not in tags, p.stem)):
        text = path.read_text()
        body = " ".join(re.search(r"<svg[^>]*>(.*)</svg>", text, re.S).group(1).split())
        if not re.fullmatch(r"(<(path|circle|rect|line|polyline|polygon|ellipse)( [a-z0-9]+=\"[^\"<>]*\")* ?/> ?)+", body):
            raise SystemExit(f"{path.name} has something in it that is not a plain shape")
        if body in seen:
            also[path.stem] = seen[body]
            out[seen[body]][1] += " " + path.stem.replace("-", " ")
            continue
        seen[body] = path.stem
        out[path.stem] = [body, " ".join(tags.get(path.stem, []))]
    (here / "icons.json").write_text(json.dumps({"from": f"lucide-static {version}", "also": dict(sorted(also.items())), "icons": dict(sorted(out.items()))}, separators=(",", ":")) + "\n")
    (here / "LICENSE-lucide").write_text((package / "LICENSE").read_text())
    print(len(out), "icons,", (here / "icons.json").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
