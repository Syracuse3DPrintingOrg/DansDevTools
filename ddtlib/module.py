"""Modules: starting one, checking one, and packing one into a single file to share.

A module is a tool's folder (tools/<name>/ with a tool.toml in it) and everything
it needs to run. Packed, it is one .ddt.tar.gz: the bundle a device gets, with the
manifest and a note of where it was built beside it. The console's Add Module page
and `ddt publish` both read that.

Standard library only.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import tarfile
import tomllib
from pathlib import Path

from . import bundle, manifest

TEMPLATE = Path(__file__).resolve().parent.parent / "examples" / "catalog" / "tools" / "hello-bench"
MANIFEST = ".ddt-module.toml"
META = ".ddt-module.json"
SUFFIX = ".ddt.tar.gz"
SMALL = 64 * 1024
MOST_FILES = 20_000
MOST_BYTES = 512 * 1024 * 1024
PORTS = range(9100, 9400)      # for modules made elsewhere: DDT's own are below


class ModuleError(ValueError):
    pass


# A new one ------------------------------------------------------------------------

def free_port(taken: set[int]) -> int:
    return next(p for p in PORTS if p not in taken)


def create(catalog: Path, name: str, title: str = "", port: int | None = None, author: str = "", taken: set[int] = frozenset()) -> Path:
    """A working module in catalog/tools/<name>, copied from the example and renamed."""
    if not manifest.NAME.match(name):
        raise ModuleError("A module's name is lower case letters, digits and dashes, such as soil-probe")
    title = " ".join(title.split()) or name.replace("-", " ").capitalize()
    for what, value in (("title", title), ("author", author)):
        if len(value) > 80 or re.search(r"[\"\\<>&{}\x00-\x1f]", value):
            raise ModuleError(f"The {what} is plain text of at most 80 characters")
    port = port or free_port(set(taken))
    if not 1024 <= port <= 65535 or port in taken:
        raise ModuleError(f"Port {port} is not free. Pick one from {PORTS.start} to {PORTS.stop - 1}")
    dest = catalog / "tools" / name
    if dest.exists():
        raise ModuleError(f"{dest} is there already")
    package = name.replace("-", "_")
    swap = (("hello-bench", name), ("hello_bench", package), ("Hello bench", title), ("8799", str(port)))
    for src in sorted(TEMPLATE.rglob("*")):
        rel = src.relative_to(TEMPLATE)
        if not src.is_file() or set(rel.parts) & (bundle.SKIP - {"tests"}) or src.suffix == ".pyc":
            continue
        text, path = src.read_text(), rel.as_posix()
        for old, new in swap:
            text, path = text.replace(old, new), path.replace(old, new)
        if path == "tool.toml":
            text = re.sub(r'(?m)^homepage = .*\n', "", text)
            text = re.sub(r'(?m)^author = .*$', f'author = "{author}"', text)
            text = re.sub(r'(?m)^version = .*$', 'version = "0.1.0"', text)
        if path == "pyproject.toml":
            text = re.sub(r'(?m)^version = .*$', 'version = "0.1.0"', text)
        out = dest / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
    manifest.load(dest / "tool.toml")
    return dest


# Checking ---------------------------------------------------------------------------

def _pyproject(folder: Path) -> dict:
    try:
        return tomllib.loads((folder / "pyproject.toml").read_text()).get("project", {})
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as err:
        raise ModuleError(f"pyproject.toml: {err}") from err


def check(tool: dict, root: Path, others: list[dict] = (), mode: str = "auto") -> tuple[list[str], list[str]]:
    """What stops a module from working or being shared, and what is only worth fixing."""
    folder = root / "tools" / tool["name"]
    wrong, better = [], []
    if folder.name != tool["name"] or not folder.is_dir():
        wrong.append(f"The folder has to be tools/{tool['name']}, the module's own name")
    if not tool["version"]:
        wrong.append("tool.toml names no version")
    if not tool["license"]:
        wrong.append("tool.toml names no license, so nobody else may use it")
    if not tool["author"]:
        wrong.append("tool.toml names no author")
    if not (tool["homepage"] or (tool.get("source") or tool.get("firmware") or {}).get("git_url")):
        better.append("No homepage, so nobody can tell where it came from or look for a newer one")
    for file, why in (("README.md", "what it is, what it needs and how to use it"), ("icon.svg", "its tile and its favicon")):
        if not (folder / file).is_file():
            better.append(f"No {file}: {why}")
    for o in others:
        if o["name"] != tool["name"] and tool["port"] and o.get("port") == tool["port"]:
            wrong.append(f"Port {tool['port']} is {o['name']}'s")
    if tool["kind"] == "pi" and tool["source"] is None:
        unit = folder / "deploy" / f"{tool['name']}.service"
        text = unit.read_text() if unit.is_file() else ""
        if not text:
            wrong.append(f"No deploy/{tool['name']}.service")
        else:
            if not re.search(rf"(?m)^User=ddt-{re.escape(tool['name'])}$", text):
                wrong.append(f"The unit has to say User=ddt-{tool['name']}: a module never runs as root")
            if f"/opt/ddt/{tool['name']}/" not in text:
                wrong.append(f"The unit has to start the program from /opt/ddt/{tool['name']}")
            if str(tool["port"]) not in text:
                wrong.append(f"The unit does not name port {tool['port']}")
            for line in ("NoNewPrivileges=yes", "ProtectSystem=strict", "MemoryMax="):
                if line not in text:
                    better.append(f"The unit has no {line.rstrip('=')}")
        project = _pyproject(folder)
        if not project:
            wrong.append("No pyproject.toml")
        elif tool["version"] and project.get("version") != tool["version"]:
            wrong.append(f"tool.toml says version {tool['version']}, pyproject.toml {project.get('version')}")
        if not (folder / "uv.lock").is_file():
            wrong.append("No uv.lock: run uv lock in the module's folder")
        if tool["udev"] and not (folder / "deploy" / f"{tool['name']}.rules").is_file():
            wrong.append(f"udev is on and there is no deploy/{tool['name']}.rules")
    if tool["kind"] == "pi" and not wrong:
        data, _ = bundle.pi_bundle(tool, root, mode=mode)
        found = bundle.site_data(data)
        wrong += [f"Something private: {line}" for line in found[:10]]
        if len(found) > 10:
            wrong.append(f"... and {len(found) - 10} more private lines (ddt share-check {tool['name']})")
    return wrong, better


# One file -----------------------------------------------------------------------------

def pack(tool: dict, root: Path, mode: str = "auto") -> bytes:
    """The module as one file: its bundle, its manifest, and where it was built from."""
    if tool["kind"] != "pi":
        raise ModuleError("Firmware is shared as its image: build it with ddt build, or upload the .bin")
    data, meta = bundle.pi_bundle(tool, root, mode=mode)
    text = (root / "tools" / tool["name"] / "tool.toml").read_bytes()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as new, tarfile.open(fileobj=io.BytesIO(data)) as old:
        # First, so they are found without reading the rest.
        for name, body in ((MANIFEST, text), (META, json.dumps(meta).encode())):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), 0o644
            new.addfile(info, io.BytesIO(body))
        for member in old:
            new.addfile(member, old.extractfile(member) if member.isfile() else None)
    return out.getvalue()


def unpack(data: bytes) -> tuple[str, bytes, dict]:
    """A packed module's manifest, the bundle for a device, and its notes. Everything in it is checked: it came from anywhere."""
    text, meta, files, size = "", {}, 0, 0
    out = io.BytesIO()
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as old, tarfile.open(fileobj=out, mode="w:gz") as new:
            for member in old:
                name = member.name.removeprefix("./")
                files, size = files + 1, size + member.size
                if files > MOST_FILES or size > MOST_BYTES:
                    raise ModuleError("The module is too large")
                if name.startswith("/") or ".." in name.split("/") or not (member.isfile() or member.isdir()):
                    raise ModuleError(f"The module holds something that does not belong in one: {name[:80]}")
                if name in (MANIFEST, META):
                    if member.size > SMALL:
                        raise ModuleError("The module's manifest is too large")
                    body = old.extractfile(member).read().decode("utf-8")
                    if name == MANIFEST:
                        text = body
                    else:
                        meta = json.loads(body)
                    continue
                new.addfile(member, old.extractfile(member) if member.isfile() else None)
    except (tarfile.TarError, EOFError, OSError, UnicodeDecodeError) as err:
        raise ModuleError("That is not a packed module. Make one with ddt pack") from err
    except ValueError as err:
        if isinstance(err, ModuleError):
            raise
        raise ModuleError("The module's notes cannot be read") from err
    if not text:
        raise ModuleError("That is not a packed module: it has no manifest in it. Make one with ddt pack")
    bundled = out.getvalue()
    meta = {k: str(v)[:200] for k, v in meta.items() if isinstance(k, str)} if isinstance(meta, dict) else {}
    meta["tree"] = bundle.tree_id(bundled)
    return text, bundled, meta
