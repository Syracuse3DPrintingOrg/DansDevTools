"""Testers, protocols and adapters (hardware.toml), and the matrix of which adapter to use where.

Standard library only, so the console, the `ddt` command and the bench tools
can all read it. A site's stock is its add-on library: an add-on that names an
adapter's id in `adapter` (or has the same USB id or name) counts as stocked.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

PATH = Path(__file__).resolve().parent / "hardware.toml"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")


class HardwareError(ValueError):
    pass


def load(path: Path = PATH) -> dict:
    data = tomllib.loads(path.read_text())
    if data.get("format") != "ddt-hardware/1":
        raise HardwareError(f"{path.name}: format must be ddt-hardware/1")
    testers, protocols, adapters = data.get("testers", {}), data.get("protocols", {}), data.get("adapters", {})
    for group, table in (("testers", testers), ("protocols", protocols), ("adapters", adapters)):
        for key, item in table.items():
            if not ID.match(key) or not isinstance(item.get("title"), str):
                raise HardwareError(f"{group}.{key}: needs an id of lower case and dashes, and a title")
    interfaces = {i for t in testers.values() for i in t.get("interfaces", [])}
    for key, a in adapters.items():
        if a.get("usb") and not USB_ID.match(a["usb"]):
            raise HardwareError(f"adapters.{key}: usb looks like 0403:6001")
        if a.get("connects") not in interfaces and not a.get("testers"):
            raise HardwareError(f"adapters.{key}: connects {a.get('connects')!r} is no tester's interface")
        for p in a.get("protocols", []):
            if p not in protocols:
                raise HardwareError(f"adapters.{key}: unknown protocol {p}")
        for t in a.get("testers", []):
            if t not in testers:
                raise HardwareError(f"adapters.{key}: unknown tester {t}")
    for key, p in protocols.items():
        if p.get("over") and p["over"] not in protocols and p["over"] != "network":
            raise HardwareError(f"protocols.{key}: over names an unknown protocol")
    return {"testers": testers, "protocols": protocols, "adapters": adapters}


def fits(adapter: dict, tester_id: str, tester: dict) -> bool:
    if adapter.get("testers"):
        return tester_id in adapter["testers"]
    return adapter.get("connects") in tester.get("interfaces", [])


def adapters_for(hw: dict, protocol: str, tester_id: str | None = None) -> list[tuple[str, dict]]:
    """Adapters that carry a protocol, on one tester or on any."""
    out = []
    for key, a in hw["adapters"].items():
        if protocol not in a.get("protocols", []) or a.get("device"):
            continue
        if tester_id is not None and not fits(a, tester_id, hw["testers"][tester_id]):
            continue
        out.append((key, a))
    # Onboard first, then what is popular, then the rest by name.
    return sorted(out, key=lambda kv: (not kv[1].get("onboard"), not kv[1].get("popular"), kv[1]["title"]))


def devices_for(hw: dict, protocol: str) -> list[tuple[str, dict]]:
    """Meters, supplies and plugs read over a protocol."""
    return sorted(((k, a) for k, a in hw["adapters"].items() if a.get("device") and protocol in a.get("protocols", [])),
                  key=lambda kv: kv[1]["title"])


def stock_of(hw: dict, library: list[dict]) -> dict[str, int]:
    """How many of each adapter the add-on library holds: by its adapter id, else USB id plus name, else name."""
    counts: dict[str, int] = {}
    by_name = {a["title"].lower(): key for key, a in hw["adapters"].items()}
    for addon in library:
        qty = int(addon.get("quantity") or 0)
        key = (addon.get("adapter") or "").strip()
        if key not in hw["adapters"]:
            key = by_name.get(str(addon.get("name", "")).lower(), "")
        if key:
            counts[key] = counts.get(key, 0) + qty
    return counts


def matrix(hw: dict, library: list[dict] | None = None) -> dict:
    """Per protocol and tester: the adapters to use, each with stocked (None when no library was given)."""
    stock = stock_of(hw, library) if library is not None else None
    rows = []
    for pid, p in hw["protocols"].items():
        cells = {}
        for tid in hw["testers"]:
            cells[tid] = [{"id": key, "title": a["title"], "onboard": bool(a.get("onboard")),
                           "popular": bool(a.get("popular")),
                           "stocked": None if stock is None else (bool(a.get("onboard")) or stock.get(key, 0) > 0),
                           "quantity": None if stock is None else stock.get(key, 0)}
                          for key, a in adapters_for(hw, pid, tid)]
        devices = [{"id": key, "title": a["title"],
                    "stocked": None if stock is None else stock.get(key, 0) > 0} for key, a in devices_for(hw, pid)]
        rows.append({"id": pid, **p, "cells": cells, "devices": devices})
    missing = []
    if stock is not None:
        for key, a in hw["adapters"].items():
            if not a.get("onboard") and stock.get(key, 0) <= 0:
                missing.append({"id": key, **a})
    return {"testers": hw["testers"], "rows": rows, "missing": missing, "stock": stock}


def markdown(hw: dict, library: list[dict] | None = None) -> str:
    """The matrix as Markdown: one section per protocol group."""
    m = matrix(hw, library)
    lines = ["# Adapters by protocol and tester", ""]
    if library is None:
        lines += ["Which adapter to use for each protocol on each kind of tester. Onboard means the tester has it.", ""]
    else:
        lines += ["Which adapter to use for each protocol on each kind of tester, and whether it is stocked. "
                  "Onboard means the tester has it.", ""]
    groups: dict[str, list[dict]] = {}
    for row in m["rows"]:
        groups.setdefault(row.get("group", "Other"), []).append(row)
    testers = list(m["testers"].items())
    for group, rows in groups.items():
        lines += [f"## {group}", "", "| Protocol | " + " | ".join(t["title"] for _, t in testers) + " |",
                  "|---|" + "---|" * len(testers)]
        for row in rows:
            cells = []
            for tid, _ in testers:
                items = []
                for a in row["cells"][tid]:
                    mark = ""
                    if a["stocked"] is not None and not a["onboard"]:
                        mark = f" (stocked: {a['quantity']})" if a["stocked"] else " (not stocked)"
                    items.append(("onboard: " if a["onboard"] else "") + a["title"] + mark)
                cells.append("<br>".join(items) or "none")
            lines.append(f"| {row['title']} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Devices read", "", "| Device | Read over | Notes |", "|---|---|---|"]
    for key, a in hw["adapters"].items():
        if not a.get("device"):
            continue
        protos = ", ".join(hw["protocols"][p]["title"] for p in a.get("protocols", []))
        mark = ""
        if m["stock"] is not None:
            mark = " (stocked)" if m["stock"].get(key, 0) > 0 else " (not stocked)"
        lines.append(f"| {a['title']}{mark} | {protos} | {a.get('notes', '')} |")
    lines += ["", "## Adapters", "", "| Adapter | USB id | Protocols | Notes |", "|---|---|---|---|"]
    for key, a in hw["adapters"].items():
        if a.get("onboard") or a.get("device"):
            continue
        protos = ", ".join(hw["protocols"][p]["title"] for p in a.get("protocols", []))
        lines.append(f"| {a['title']} (`{key}`) | {a.get('usb', '')} | {protos} | {a.get('notes', '')} |")
    lines.append("")
    if library is not None:
        lines += ["## Not stocked", ""]
        for a in m["missing"]:
            lines.append(f"- {a['title']}" + (" (popular)" if a.get("popular") else ""))
        lines.append("")
    return "\n".join(lines)
