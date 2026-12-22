"""Register maps: one TOML file per device model, checked when loaded.

The format follows BodgeHub's Modbus profiles (address, type, table, scale,
unit, access, min and max per register, factory line settings, an identify
signature), with what a bus or power monitor needs on top: what each value
measures, names for enumerated values, and the values or bits that mean a
fault. A new model is a new file, not new code.

    format = "ddt-register-map/1"
    id = "pzem-004t-v3"
    title = "PZEM-004T v3 AC meter"
    kind = "meter"                 # meter, supply, inverter, charge-controller, bms, other
    verified_on_hardware = false
    sources = ["Peacefair PZEM-004T V3.0 user manual"]
    word_order = "little"          # big: high word first (the usual); little: low word first

    [defaults]                     # factory line settings
    unit = 1
    baudrate = 9600

    [registers.voltage]
    address = 0                    # 0-based protocol address, not 3xxxx or 4xxxx
    table = "input"                # holding (read 3, write 6/16), input (4), coil (1, write 5), discrete (2)
    type = "u16"                   # u16 s16 u32 s32 f32 u48 s48 u64 s64 f64
    scale = 0.1
    unit = "V"
    measure = "voltage"            # voltage current power energy frequency power-factor temperature soc state
    access = "r"                   # rw lets a write through, after the writes switch and a confirmation
    min = 0                        # range in engineering units: writes outside it are refused
    max = 260
    enum = { 0 = "Off", 1 = "On" } # names for raw values
    faults = { 1 = "Over-voltage" }     # raw values that mean a fault
    fault_bits = { 0 = "Over temperature" }  # bits of the raw value that mean a fault
    alarm_below = 180              # engineering values to highlight
    alarm_above = 255

    [supply]                       # for bench supplies: which registers do what
    voltage_set = "voltage_set"
    current_set = "current_set"
    output_enable = "output_enable"
"""

from __future__ import annotations

import math
import re
import tomllib
from decimal import Decimal
from pathlib import Path

from . import codec

FORMAT = "ddt-register-map/1"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
REG = re.compile(r"^[a-z][a-z0-9_]{0,60}$")
TABLES = ("holding", "input", "coil", "discrete")
KINDS = ("meter", "supply", "inverter", "charge-controller", "bms", "sensor", "other")
MEASURES = ("voltage", "current", "power", "apparent-power", "reactive-power", "energy", "frequency",
            "power-factor", "temperature", "soc", "state", "setpoint", "other")
TOP_KEYS = {"format", "id", "title", "manufacturer", "model", "kind", "transport", "verified_on_hardware",
            "sources", "notes", "word_order", "defaults", "registers", "identify", "supply", "blocks"}
REG_KEYS = {"address", "table", "type", "scale", "unit", "measure", "access", "min", "max", "enum", "faults",
            "fault_bits", "alarm_below", "alarm_above", "description", "word_order"}
MAX_READ = 120  # registers in one read; the standard allows 125
MAX_BITS = 2000


class MapError(ValueError):
    pass


def _num(item: dict, key: str, where: str) -> float | None:
    value = item.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise MapError(f"{where}: {key} must be a number")
    return float(value)


def _codes(item: dict, key: str, where: str, limit: int = 4096) -> dict[int, str]:
    table = item.get(key, {})
    if not isinstance(table, dict):
        raise MapError(f"{where}: {key} is a table of value = \"text\"")
    out = {}
    for raw, text in table.items():
        try:
            number = int(raw, 0) if isinstance(raw, str) else int(raw)
        except ValueError as err:
            raise MapError(f"{where}: {key} keys are numbers") from err
        if not isinstance(text, str) or len(text) > 200 or not 0 <= number <= (1 << 64):
            raise MapError(f"{where}: {key} {raw} needs a short text")
        out[number] = text
    if len(out) > limit:
        raise MapError(f"{where}: too many {key}")
    return out


def check(data: dict, name: str = "map") -> dict:
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise MapError(f"{name}: unknown keys {', '.join(sorted(unknown))}")
    if data.get("format") != FORMAT:
        raise MapError(f"{name}: format must be {FORMAT}")
    map_id = data.get("id", "")
    if not isinstance(map_id, str) or not ID.match(map_id):
        raise MapError(f"{name}: id is lower case letters, digits and dashes")
    order = data.get("word_order", "big")
    if order not in codec.ORDERS:
        raise MapError(f"{name}: word_order is big or little")
    kind = data.get("kind", "other")
    if kind not in KINDS:
        raise MapError(f"{name}: kind is one of {', '.join(KINDS)}")
    defaults = dict(data.get("defaults", {}))
    for key, check_fn in (("unit", lambda v: isinstance(v, int) and 0 <= v <= 255),
                          ("baudrate", lambda v: isinstance(v, int) and 300 <= v <= 4_000_000),
                          ("parity", lambda v: v in ("N", "E", "O")),
                          ("bytesize", lambda v: v in (7, 8)),
                          ("stopbits", lambda v: v in (1, 2)),
                          ("port", lambda v: isinstance(v, int) and 1 <= v <= 65535),
                          ("inter_frame_ms", lambda v: isinstance(v, (int, float)) and 0 <= v <= 1000)):
        if key in defaults and not check_fn(defaults[key]):
            raise MapError(f"{name}: defaults.{key} is out of range")
    regs = {}
    for reg_name, item in (data.get("registers") or {}).items():
        where = f"{name}: registers.{reg_name}"
        if not REG.match(reg_name) or not isinstance(item, dict):
            raise MapError(f"{where}: names are lower case with underscores")
        bad = set(item) - REG_KEYS
        if bad:
            raise MapError(f"{where}: unknown keys {', '.join(sorted(bad))}")
        address = item.get("address")
        if not isinstance(address, int) or not 0 <= address <= 0xFFFF:
            raise MapError(f"{where}: address is 0 to 65535")
        table = item.get("table", "holding")
        if table not in TABLES:
            raise MapError(f"{where}: table is one of {', '.join(TABLES)}")
        kind_ = item.get("type", "u16" if table in ("holding", "input") else "bit")
        if table in ("coil", "discrete"):
            kind_ = "bit"
        elif kind_ not in codec.WORDS:
            raise MapError(f"{where}: type is one of {', '.join(codec.TYPES)}")
        words = 1 if kind_ == "bit" else codec.WORDS[kind_]
        if address + words > 0x10000:
            raise MapError(f"{where}: runs past register 65535")
        access = item.get("access", "r")
        if access not in ("r", "rw") or (access == "rw" and table in ("input", "discrete")):
            raise MapError(f"{where}: access is r or rw, and input and discrete tables are read only")
        scale = _num(item, "scale", where)
        scale = 1.0 if scale is None else scale
        if not 1e-9 <= abs(scale) <= 1e9:
            raise MapError(f"{where}: scale is out of range")
        measure = item.get("measure", "")
        if measure and measure not in MEASURES:
            raise MapError(f"{where}: measure is one of {', '.join(MEASURES)}")
        reg = {
            "name": reg_name, "address": address, "table": table, "type": kind_, "words": words,
            "scale": scale, "unit": str(item.get("unit", ""))[:20], "measure": measure, "access": access,
            "min": _num(item, "min", where), "max": _num(item, "max", where),
            "alarm_below": _num(item, "alarm_below", where), "alarm_above": _num(item, "alarm_above", where),
            "enum": _codes(item, "enum", where), "faults": _codes(item, "faults", where),
            "fault_bits": _codes(item, "fault_bits", where, 64),
            "description": str(item.get("description", ""))[:300],
            "word_order": item.get("word_order", order),
        }
        if reg["word_order"] not in codec.ORDERS:
            raise MapError(f"{where}: word_order is big or little")
        if reg["min"] is not None and reg["max"] is not None and reg["min"] > reg["max"]:
            raise MapError(f"{where}: min is above max")
        regs[reg_name] = reg
    if not regs:
        raise MapError(f"{name}: no registers")
    spans: dict[str, list[tuple[int, int, str]]] = {}
    for reg in regs.values():
        spans.setdefault(reg["table"], []).append((reg["address"], reg["address"] + reg["words"], reg["name"]))
    for table, items in spans.items():
        items.sort()
        for (a0, a1, n0), (b0, _b1, n1) in zip(items, items[1:]):
            if b0 < a1:
                raise MapError(f"{name}: {n0} and {n1} overlap in the {table} table")
    supply = dict(data.get("supply") or {})
    for key, value in supply.items():
        if key in ("output_on", "output_off"):
            continue
        if value not in regs:
            raise MapError(f"{name}: supply.{key} names no register")
        if key in ("voltage_set", "current_set", "output_enable") and regs[value]["access"] != "rw":
            raise MapError(f"{name}: supply.{key} must name a writable register")
    identify = data.get("identify")
    if identify is not None:
        if identify.get("register") not in regs:
            raise MapError(f"{name}: identify.register names no register")
    return {
        "id": map_id, "title": str(data.get("title", map_id))[:120], "manufacturer": str(data.get("manufacturer", "")),
        "model": str(data.get("model", "")), "kind": kind, "transport": data.get("transport", "rtu"),
        "verified": bool(data.get("verified_on_hardware", False)), "sources": list(data.get("sources", []))[:20],
        "notes": str(data.get("notes", ""))[:4000], "word_order": order, "defaults": defaults, "registers": regs,
        "identify": identify, "supply": supply,
    }


def load(path: Path) -> dict:
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise MapError(f"{path.name}: {err}") from err
    return check(data, path.name)


def parse(text: str, name: str = "map") -> dict:
    try:
        return check(tomllib.loads(text), name)
    except tomllib.TOMLDecodeError as err:
        raise MapError(f"{name}: {err}") from err


BUILTIN = Path(__file__).resolve().parent / "maps"


def load_all(*folders: Path) -> tuple[dict[str, dict], list[str]]:
    """Every map in the built-in folder and the folders given (later ones win). Returns maps and problems."""
    maps: dict[str, dict] = {}
    problems: list[str] = []
    for folder in (BUILTIN, *folders):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.toml")):
            try:
                m = load(path)
            except MapError as err:
                problems.append(str(err))
                continue
            maps[m["id"]] = m
    return maps, problems


# Reading and decoding -------------------------------------------------------

def read_plan(m: dict, names: list[str] | None = None, max_words: int = MAX_READ, gap: int = 8) -> list[dict]:
    """Group registers into as few reads as the protocol allows. Small gaps are read through."""
    regs = [m["registers"][n] for n in (names or m["registers"])]
    plan: list[dict] = []
    for table in TABLES:
        items = sorted((r for r in regs if r["table"] == table), key=lambda r: r["address"])
        limit = MAX_BITS if table in ("coil", "discrete") else max_words
        for reg in items:
            end = reg["address"] + reg["words"]
            if plan and plan[-1]["table"] == table and reg["address"] - plan[-1]["end"] <= gap \
                    and end - plan[-1]["start"] <= limit:
                plan[-1]["end"] = max(plan[-1]["end"], end)
                plan[-1]["names"].append(reg["name"])
            else:
                plan.append({"table": table, "start": reg["address"], "end": end, "names": [reg["name"]]})
    for read in plan:
        read["count"] = read["end"] - read["start"]
    return plan


def engineering(reg: dict, raw: int | float) -> float:
    """raw x scale, without float product error where the scale is a whole fraction (0.01)."""
    scale = reg["scale"]
    per = 1 / scale
    if abs(per - round(per)) <= 1e-9 * abs(per) and round(per) != 0:
        return float(raw / round(per))
    return float(Decimal(str(scale)) * Decimal(str(raw)))


def describe(reg: dict, raw: int | float) -> dict:
    """One register's value, its text, and any faults or alarms it shows."""
    value = raw if reg["type"] == "bit" else engineering(reg, raw)
    faults = []
    if isinstance(raw, int):
        if raw in reg["faults"]:
            faults.append(reg["faults"][raw])
        for bit, text in reg["fault_bits"].items():
            if raw >> bit & 1:
                faults.append(text)
    alarm = ""
    if isinstance(value, (int, float)) and math.isfinite(value):
        if reg["alarm_below"] is not None and value < reg["alarm_below"]:
            alarm = f"below {reg['alarm_below']:g} {reg['unit']}".strip()
        elif reg["alarm_above"] is not None and value > reg["alarm_above"]:
            alarm = f"above {reg['alarm_above']:g} {reg['unit']}".strip()
    text = reg["enum"].get(raw) if isinstance(raw, int) else None
    return {"name": reg["name"], "raw": raw, "value": value, "unit": reg["unit"], "measure": reg["measure"],
            "text": text or "", "faults": faults, "alarm": alarm, "description": reg["description"]}


def decode_block(m: dict, table: str, start: int, values: list[int] | list[bool]) -> dict[str, dict]:
    """Decode every register of the map that lies wholly inside a block read from start."""
    out = {}
    end = start + len(values)
    for reg in m["registers"].values():
        if reg["table"] != table or reg["address"] < start or reg["address"] + reg["words"] > end:
            continue
        i = reg["address"] - start
        if reg["type"] == "bit":
            raw: int | float = int(bool(values[i]))
        else:
            raw = codec.decode([int(v) for v in values[i:i + reg["words"]]], reg["type"], reg["word_order"])
        out[reg["name"]] = describe(reg, raw)
    return out


def to_raw(reg: dict, value: float) -> list[int] | bool:
    """What to write for an engineering value: registers, or a bit. Refuses values outside the register's range."""
    if reg["access"] != "rw":
        raise MapError(f"{reg['name']} is read only")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise MapError("a value is a finite number")
    if reg["min"] is not None and value < reg["min"]:
        raise MapError(f"{reg['name']}: {value:g} is below its minimum {reg['min']:g}")
    if reg["max"] is not None and value > reg["max"]:
        raise MapError(f"{reg['name']}: {value:g} is above its maximum {reg['max']:g}")
    if reg["type"] == "bit":
        if value not in (0, 1):
            raise MapError(f"{reg['name']} is 0 or 1")
        return bool(value)
    if reg["type"] in ("f32", "f64"):
        return codec.encode(value / reg["scale"], reg["type"], reg["word_order"])
    raw = round(value / reg["scale"])
    try:
        return codec.encode(raw, reg["type"], reg["word_order"])
    except codec.CodecError as err:
        raise MapError(f"{reg['name']}: {err}") from err
