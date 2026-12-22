"""The modules a console starts with, and those added on its pages."""

from __future__ import annotations

import logging
import threading

from ddtlib import bundle, catalog, manifest, module

from . import store
from .config import get_settings
from .db import session

log = logging.getLogger(__name__)
SEEDED = "DDT"                  # who a build is by, when it came with the console
UPLOADED = "added here"
_loading = threading.Lock()


def load_built_in() -> list[str]:
    """Publish the modules that came with this console, when they are new or have changed.

    One that was published from a dev machine is left alone: somebody works on it there.
    """
    changed = []
    with _loading:
        for tool in catalog.Catalog.with_builtin(None).tools():
            name = tool["name"]
            with session() as conn:
                have = store.latest_build(conn, name)
                known = store.tool(conn, name)
            if (have and have["by"] != SEEDED) or (known and known["catalog"] not in ("", catalog.BUILTIN_LABEL)):
                continue
            try:
                data, meta = bundle.pi_bundle(tool, tool["root"])
            except (bundle.BundleError, OSError) as err:
                log.warning("%s was not loaded: %s", name, err)
                continue
            if have and have["meta"].get("tree") == meta["tree"]:
                continue
            if meta["commit"] == "unknown":
                meta["commit"] = get_settings().commit
            meta["repo"] = "DDT"
            text = (tool["root"] / "tools" / name / "tool.toml").read_text()
            with session() as conn:
                store.save_manifest(conn, text, catalog.BUILTIN_LABEL)
                store.save_build(conn, name, data, meta, SEEDED)
            changed.append(name)
    return changed


def add(data: bytes, by: str) -> dict:
    """Add a packed module (`ddt pack`), or a newer build of one that was added this way."""
    try:
        text, bundled, meta = module.unpack(data)
        tool = manifest.parse(text)
    except (module.ModuleError, manifest.ManifestError) as err:
        raise store.Invalid(str(err)) from err
    if tool["kind"] != "pi":
        raise store.Invalid("Add firmware with ESP32 Board in Add Device")
    for key in ("version", "author", "license"):
        if not tool[key]:
            raise store.Invalid(f"The module names no {key}. Whoever made it can add it to tool.toml")
    with session() as conn:
        known = store.tool(conn, tool["name"])
        if known and known["catalog"] != UPLOADED:
            where = "comes with DDT" if known["catalog"] == catalog.BUILTIN_LABEL else "was published with ddt publish"
            raise store.Invalid(f"There is a module called {tool['name']} already, which {where}")
        for other in store.tools(conn):
            if other["name"] != tool["name"] and other["port"] and other["port"] == tool["port"]:
                raise store.Invalid(f"Port {tool['port']} is {other['title']}'s, so both could not run on one device")
        meta["version"] = tool["version"]
        store.save_manifest(conn, text, UPLOADED)
        store.save_build(conn, tool["name"], bundled, meta, by or "Add Module")
    return tool


def remove(name: str) -> None:
    with session() as conn:
        t = store.tool(conn, name)
        if t is None:
            raise store.Invalid("There is no module by that name")
        if t["catalog"] == catalog.BUILTIN_LABEL:
            raise store.Invalid(f"{t['title']} comes with DDT. Leave it uninstalled where you do not want it")
        on = [d["name"] for d in store.devices(conn) if name in (d["facts"] or {}).get("installed", {})]
        if on:
            raise store.Invalid(f"Remove {t['title']} from {', '.join(on)} first")
        files = [store.build_path(b) for b in store.builds(conn, name)]
        conn.execute("DELETE FROM tools WHERE name=?", (name,))
    for path in files:
        path.unlink(missing_ok=True)
