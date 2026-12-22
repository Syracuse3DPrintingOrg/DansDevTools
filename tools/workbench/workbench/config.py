"""The workbench layout: which Home Assistant entities the page shows and may control.

The layout is a TOML file in the state directory (workbench.toml), edited on
the Configuration page. Every entity it names is checked here, and the page
can only act on entities the layout names, in the domains below.
"""

from __future__ import annotations

import re
import tomllib

ENTITY = re.compile(r"^[a-z][a-z0-9_]{0,40}\.[a-z0-9_]{1,120}$")
URL = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]{1,200}(/[A-Za-z0-9._~\-/]*)?$")
ICONS = ("plug", "iron", "hot-air", "desolder", "heater", "light", "lamp", "overhead", "strip", "usb", "fan",
         "cleaner", "supply", "scene", "automation", "timer", "power")
LAYOUTS = ("tiles", "list", "buttons")

# What the page may ask Home Assistant to do, by the domain of the entity.
CONTROLLABLE = {"switch", "input_boolean", "light", "fan", "scene", "automation", "timer", "number"}
# Entities the page only shows.
READABLE = {"sensor", "binary_sensor", "input_number", "number", "timer", "switch", "light", "fan", "scene",
            "automation", "input_boolean", "select", "climate"}

SUPPLY_FIELDS = {
    "output": {"switch", "input_boolean"},
    "voltage": {"sensor"}, "current": {"sensor"}, "power": {"sensor"},
    "set_voltage": {"number", "input_number"}, "set_current": {"number", "input_number"},
    "input_voltage": {"sensor"}, "temperature": {"sensor"},
    "mode": {"sensor", "binary_sensor", "select"}, "protection": {"binary_sensor", "sensor"},
    "link": {"binary_sensor"},
}

MAX_SECTIONS = 12
MAX_ITEMS = 40

EXAMPLE = '''# Workbench layout. Entity ids come from Home Assistant (Settings, Entities).
title = "Workbench"

[home_assistant]
url = "http://192.0.2.10:8123"
# The token is the tool's secret ha-token (ddt secret workbench ha-token).

[header]
# Readings across the top bar. The first one also draws the trend line.
readings = [
  { entity = "sensor.bench_power", label = "Power" },
  { entity = "sensor.bench_voltage", label = "Voltage" },
]
# Bench Kill turns all of these off.
kill = ["switch.soldering_iron", "switch.hot_air"]

[[section]]
title = "Rework bench"
column = 1
layout = "tiles"

[[section.item]]
entity = "switch.soldering_iron"
name = "Soldering iron"
icon = "iron"
timer = "timer.soldering_iron"   # optional: shows Off in, and +15 min
power = "sensor.soldering_iron_power"

[[section]]
title = "Lighting"
column = 3

[[section.item]]
entity = "light.bench"
name = "Bench lights"

[[section.item]]
entity = "scene.bench_bright"
name = "Bright"
'''


class ConfigError(ValueError):
    pass


def _entity(value, where: str, domains: set[str] | None = None) -> str:
    if not isinstance(value, str) or not ENTITY.match(value):
        raise ConfigError(f"{where}: {str(value)[:60]!r} is not an entity id like switch.bench_iron")
    if domains is not None and value.split(".")[0] not in domains:
        raise ConfigError(f"{where}: {value} must be one of {', '.join(sorted(domains))}")
    return value


def _text(data: dict, key: str, default: str = "", limit: int = 60) -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise ConfigError(f"{key} must be text")
    value = value.strip()
    if len(value) > limit or any(ord(c) < 32 for c in value):
        raise ConfigError(f"{key} is at most {limit} characters on one line")
    return value


def _number(data: dict, key: str, lo: float, hi: float, default=None):
    value = data.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ConfigError(f"{key} must be a number from {lo} to {hi}")
    return value


def _item(raw, where: str) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table")
    entity = _entity(raw.get("entity"), f"{where} entity", CONTROLLABLE | READABLE)
    icon = _text(raw, "icon", "")
    if icon and icon not in ICONS:
        raise ConfigError(f"{where} icon must be one of {', '.join(ICONS)}")
    item = {"entity": entity, "name": _text(raw, "name"), "icon": icon}
    if raw.get("timer") is not None:
        item["timer"] = _entity(raw["timer"], f"{where} timer", {"timer"})
    if raw.get("power") is not None:
        item["power"] = _entity(raw["power"], f"{where} power", {"sensor"})
    if raw.get("note") is not None:
        item["note"] = _text(raw, "note", limit=80)
    extend = _number(raw, "extend_minutes", 1, 240)
    if extend is not None:
        item["extend_minutes"] = int(extend)
    return item


def _supply(raw, where: str) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table")
    supply = {"name": _text(raw, "name", "Bench supply")}
    if raw.get("bridge") is not None:
        supply["bridge"] = _text(raw, "bridge", limit=24)
    for field, domains in SUPPLY_FIELDS.items():
        if raw.get(field) is not None:
            supply[field] = _entity(raw[field], f"{where} {field}", domains)
    presets = raw.get("presets", [3.3, 5, 12, 24])
    if not isinstance(presets, list) or len(presets) > 8:
        raise ConfigError(f"{where} presets is a list of at most 8 voltages")
    supply["max_voltage"] = _number(raw, "max_voltage", 0.1, 100, 60)
    supply["max_current"] = _number(raw, "max_current", 0.01, 50, 6)
    for p in presets:
        if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= supply["max_voltage"]:
            raise ConfigError(f"{where} presets must be voltages from 0 to max_voltage")
    supply["presets"] = [float(p) for p in presets]
    return supply


def parse(text: str) -> dict:
    """The checked layout, or ConfigError saying what is wrong and where."""
    if len(text) > 64_000:
        raise ConfigError("the layout is over 64 KB")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"not valid TOML: {err}") from None
    cfg = {"title": _text(data, "title", "Workbench"), "sections": []}

    ha = data.get("home_assistant", {})
    if not isinstance(ha, dict):
        raise ConfigError("[home_assistant] must be a table")
    url = _text(ha, "url", "", 200).rstrip("/")
    if url and not URL.match(url):
        raise ConfigError("[home_assistant] url is http:// or https://, a host and an optional port")
    cfg["home_assistant"] = {"url": url}

    header = data.get("header", {})
    if not isinstance(header, dict):
        raise ConfigError("[header] must be a table")
    readings = []
    for i, r in enumerate(header.get("readings", [])[:6]):
        if not isinstance(r, dict):
            raise ConfigError(f"[header] readings {i + 1} must be a table")
        readings.append({"entity": _entity(r.get("entity"), f"[header] readings {i + 1}", READABLE),
                         "label": _text(r, "label")})
    kill = [_entity(e, "[header] kill", {"switch", "input_boolean", "light", "fan"})
            for e in header.get("kill", [])[:MAX_ITEMS]]
    cfg["header"] = {"readings": readings, "kill": kill}

    sections = data.get("section", [])
    if not isinstance(sections, list) or len(sections) > MAX_SECTIONS:
        raise ConfigError(f"at most {MAX_SECTIONS} [[section]] tables")
    for n, raw in enumerate(sections, 1):
        where = f"section {n}"
        if not isinstance(raw, dict):
            raise ConfigError(f"{where} must be a table")
        section = {"title": _text(raw, "title", f"Section {n}"),
                   "column": int(_number(raw, "column", 1, 3, (n - 1) % 3 + 1))}
        collapse = raw.get("collapse", False)
        if not isinstance(collapse, bool):
            raise ConfigError(f"{where} collapse is true or false")
        if collapse:
            section["collapse"] = True
        # The bench screen's second page, for what does not fit on the first.
        page = _number(raw, "page", 1, 2)
        if page is not None and int(page) != page:
            raise ConfigError(f"{where} page is 1 or 2")
        if page == 2:
            section["page"] = 2
        # One meter for the section's tools together: a tool shows it while it is the only one on.
        if raw.get("power") is not None:
            section["power"] = _entity(raw["power"], f"{where} power", {"sensor"})
        if raw.get("supply") is not None:
            section["supply"] = _supply(raw["supply"], f"{where} supply")
        items = raw.get("item", [])
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise ConfigError(f"{where} has at most {MAX_ITEMS} items")
        section["items"] = [_item(it, f"{where} item {i}") for i, it in enumerate(items, 1)]
        layout = _text(raw, "layout", "")
        if layout and layout not in LAYOUTS:
            raise ConfigError(f"{where} layout must be one of {', '.join(LAYOUTS)}")
        if not layout:
            domains = {i["entity"].split(".")[0] for i in section["items"]}
            layout = "buttons" if domains == {"scene"} else "list" if domains == {"automation"} else "tiles"
        section["layout"] = layout
        cfg["sections"].append(section)
    return cfg


def entities(cfg: dict) -> list[str]:
    """Every entity the page shows, in a stable order: what the Home Assistant subscription asks for."""
    out: list[str] = [r["entity"] for r in cfg["header"]["readings"]] + list(cfg["header"]["kill"])
    for section in cfg["sections"]:
        for item in section["items"]:
            out += [item["entity"]] + [item[k] for k in ("timer", "power") if k in item]
        if "power" in section:
            out.append(section["power"])
        supply = section.get("supply")
        if supply:
            out += [supply[f] for f in SUPPLY_FIELDS if f in supply]
    return list(dict.fromkeys(out))


def supply_entities(cfg: dict) -> dict[str, dict]:
    """entity id -> the supply table it belongs to, for the writes that need a confirmation."""
    out = {}
    for section in cfg["sections"]:
        supply = section.get("supply")
        if supply:
            for field in ("output", "set_voltage", "set_current"):
                if field in supply:
                    out[supply[field]] = supply
    return out


def timers(cfg: dict) -> set[str]:
    return {item["timer"] for s in cfg["sections"] for item in s["items"] if "timer" in item}
