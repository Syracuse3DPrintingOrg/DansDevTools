"""The tools a command or the console can see: DDT's own built-in tools, then a site's catalog.

DDT ships a catalog of its own (`tools/` at the top of this repository): bench
tools any site can use, such as the bus monitor and the power monitor. A site
keeps its own catalog in a repository of its own. Both are read together, the
site's last, so a site tool with the same name as a built-in one replaces it.

Standard library only.
"""

from __future__ import annotations

from pathlib import Path

from . import manifest

BUILTIN = Path(__file__).resolve().parent.parent
BUILTIN_LABEL = "built-in"


class Catalog:
    """Several catalog folders read as one. Later folders override earlier ones by tool name."""

    def __init__(self, roots: list[tuple[str, Path]]) -> None:
        seen: list[Path] = []
        self.roots: list[tuple[str, Path]] = []
        for label, root in roots:
            root = root.resolve()
            if root in seen or not (root / "tools").is_dir():
                continue
            seen.append(root)
            self.roots.append((label, root))

    @classmethod
    def with_builtin(cls, site: Path | None, builtin: bool = True) -> Catalog:
        roots = [(BUILTIN_LABEL, BUILTIN)] if builtin else []
        if site is not None:
            roots.append((site.resolve().name, site))
        return cls(roots)

    @property
    def site(self) -> Path | None:
        """The last catalog given: where repositories named by folder are looked for."""
        return self.roots[-1][1] if self.roots else None

    def _paths(self) -> dict[str, tuple[str, Path]]:
        found: dict[str, tuple[str, Path]] = {}
        for label, root in self.roots:
            for path in sorted((root / "tools").glob("*/tool.toml")):
                found[path.parent.name] = (label, path)
        return found

    def tools(self) -> list[dict]:
        out = []
        for name, (label, path) in sorted(self._paths().items()):
            tool = manifest.load(path)
            tool["catalog"] = label
            tool["root"] = path.parent.parent.parent
            out.append(tool)
        return out

    def find(self, name: str) -> dict | None:
        hit = self._paths().get(name)
        if not hit:
            return None
        label, path = hit
        tool = manifest.load(path)
        tool["catalog"] = label
        tool["root"] = path.parent.parent.parent
        return tool

    def manifest_path(self, name: str) -> Path | None:
        hit = self._paths().get(name)
        return hit[1] if hit else None
