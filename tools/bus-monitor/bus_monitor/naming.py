"""Giving a bare register a name on the screen, instead of writing a register map by hand.

A Modbus device with no map shows as "Holding register 12: 17254". options()
reads that register, and the ones after it, every way devices are known to keep
a number, so a person can pick the one that looks right. save() puts the answer
in a register map of the source's own (own-<source>-<unit>.toml in the state
folder, the same format as every other map) and gives it to the source. The
registers nobody has named stay in that map under their numbers, or they would
no longer be read.
"""

from __future__ import annotations

import json
import re

from benchkit import codec, regmap

from .words import RAW_REG, TABLE_WORDS, label, number

WAYS = [("u16", "big", "Whole number, never below 0"), ("s16", "big", "Whole number, can be below 0"),
        ("f32", "big", "Decimal number, two registers"), ("f32", "little", "Decimal number, two registers, low half first"),
        ("u32", "big", "Big whole number, two registers"), ("u32", "little", "Big whole number, two registers, low half first"),
        ("s32", "big", "Big whole number, can be below 0"), ("s32", "little", "Big whole number, can be below 0, low half first")]
SCALES = (1, 0.1, 0.01, 0.001, 10)
UNIT = re.compile(r"^[A-Za-z0-9%°/. ²³µ]{0,12}$")


class NamingError(ValueError):
    pass


def own_id(source: str, unit: int) -> str:
    return f"own-{source}-{unit}"[:60]


def _place(mgr, key: str) -> dict:
    """Which register a value on the screen is: {"source", "unit", "table", "address", "map": own map or None}."""
    row = mgr.values.one(key)
    if row is None:
        raise NamingError("This value has not been heard since the tool started.")
    cfg = mgr.config_of(row["source"])
    m = re.fullmatch(r"Unit (\d+)", row["group"])
    if cfg is None or m is None or cfg["type"] not in ("modbus-sniff", "modbus-rtu", "modbus-tcp", "tcp-client", "tcp-server"):
        raise NamingError("Only the registers of a Modbus source can be named.")
    unit = int(m[1])
    given = cfg.get("map") or (cfg.get("unit_maps") or {}).get(str(unit), "")
    own = mgr.maps.get(own_id(cfg["id"], unit)) if given == own_id(cfg["id"], unit) else None
    raw = RAW_REG.match(row["name"])
    if raw:
        table, address = raw[1], int(raw[2])
    elif own and row["name"] in own["registers"]:
        reg = own["registers"][row["name"]]
        table, address = reg["table"], reg["address"]
    else:
        raise NamingError("This one has its name from a register map that came with the tool.")
    return {"source": cfg["id"], "unit": unit, "group": row["group"], "table": table, "address": address, "map": own,
            "name": "" if raw else row["name"]}


def can_name(mgr, key: str) -> bool:
    try:
        _place(mgr, key)
    except NamingError:
        return False
    return True


def _words(mgr, at: dict) -> list[int]:
    """The register and the one after it, as last heard. A named register gives back what it was made from."""
    got: dict[int, int] = {}
    rows, _ = mgr.values.list(at["source"], limit=1500, spark=0)
    for r in rows:
        if r["group"] != at["group"]:
            continue
        m = RAW_REG.match(r["name"])
        if m and m[1] == at["table"] and isinstance(r["value"], int):
            got[int(m[2])] = r["value"]
        elif at["map"] and r["name"] in at["map"]["registers"] and at["map"]["registers"][r["name"]]["table"] == at["table"]:
            reg = at["map"]["registers"][r["name"]]
            try:
                raw = r["value"] / reg["scale"] if reg["type"].startswith("f") else round(r["value"] / reg["scale"])
                for i, w in enumerate(codec.encode(raw, reg["type"], reg["word_order"])):
                    got[reg["address"] + i] = w
            except (codec.CodecError, TypeError, ZeroDivisionError):
                continue
    first = at["address"]
    return [got[first]] + ([got[first + 1]] if first + 1 in got else []) if first in got else []


def options(mgr, key: str) -> dict:
    at = _place(mgr, key)
    words = _words(mgr, at)
    where = f"{TABLE_WORDS[at['table']].capitalize()} {at['address']}"
    if at["table"] in ("coil", "discrete"):
        ways = [{"type": "bit", "order": "big", "says": "On or off", "value": "", "reads": words[0] if words else 0}]
    else:
        ways = []
        for kind, order, says in WAYS:
            need = codec.WORDS[kind]
            if len(words) < need:
                continue
            value = codec.decode(words[:need], kind, order)
            if value != value or abs(value) > 1e15 or (kind == "f32" and value and abs(value) < 1e-6):
                continue  # not a number anybody measured
            if kind == "s32" and value >= 0:
                continue  # the same as without a sign: one choice less to look through
            ways.append({"type": kind, "order": order, "says": says, "value": number(value), "reads": value})
    now = at["map"]["registers"].get(at["name"]) if at["map"] and at["name"] else None
    return {"where": where, "ways": ways, "scales": list(SCALES), "named": bool(now),
            "now": {"name": label(now["name"]), "type": now["type"], "order": now["word_order"], "scale": now["scale"],
                    "unit": now["unit"]} if now else None}


def _toml(m: dict, title: str) -> str:
    """The map as a file. JSON strings are valid TOML strings, so names and units are written with json.dumps."""
    out = ["# Made on the device's screen by naming registers one at a time.", f'format = "{regmap.FORMAT}"',
           f"id = {json.dumps(m['id'])}", f"title = {json.dumps(title, ensure_ascii=False)}", 'kind = "other"', ""]
    for name, r in sorted(m["registers"].items(), key=lambda x: (x[1]["table"], x[1]["address"])):
        out += [f"[registers.{name}]", f"address = {r['address']}", f'table = "{r["table"]}"']
        if r["type"] != "bit":
            out += [f'type = "{r["type"]}"', f'word_order = "{r["word_order"]}"', f"scale = {float(r['scale'])!r}"]
        if r["unit"]:
            out.append(f"unit = {json.dumps(r['unit'], ensure_ascii=False)}")
        out.append("")
    return "\n".join(out)


def save(mgr, key: str, body: dict) -> dict:
    """Name the register and give the map to its source. An empty name takes the name away again."""
    at = _place(mgr, key)
    text = body.get("name")
    if not isinstance(text, str) or len(text) > 40:
        raise NamingError("A name has at most 40 characters.")
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if text.strip() and not re.match(r"^[a-z]", slug):
        raise NamingError("A name starts with a letter from A to Z.")
    kind, order, scale, unit = body.get("type", "u16"), body.get("order", "big"), body.get("scale", 1), body.get("unit", "")
    bit = at["table"] in ("coil", "discrete")
    if not bit and (kind, order) not in [(k, o) for k, o, _ in WAYS]:
        raise NamingError("Pick one of the ways to read it.")
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 1e-6 <= abs(scale) <= 1e6:
        raise NamingError("The factor is a number such as 0.1.")
    if not isinstance(unit, str) or not UNIT.match(unit.strip()):
        raise NamingError("A unit is short, such as V or kWh.")
    size = 1 if bit else codec.WORDS[kind]
    regs = {n: dict(r) for n, r in at["map"]["registers"].items()} if at["map"] else {}
    regs.pop(at["name"], None)
    span = range(at["address"], at["address"] + (size if slug else 1))
    for n, r in list(regs.items()):
        if r["table"] == at["table"] and r["address"] in span or r["table"] == at["table"] and r["address"] < at["address"] < r["address"] + r["words"]:
            if RAW_REG.match(n):
                del regs[n]
            else:
                raise NamingError(f"That would take in register {r['address']}, which is already {label(n)}.")
    plain = {"table": at["table"], "type": "bit" if bit else "u16", "word_order": "big", "scale": 1, "unit": ""}
    if slug:
        if slug in regs:
            raise NamingError(f"Another register is already called {label(slug)}.")
        regs[slug] = {**plain, "address": at["address"], "type": "bit" if bit else kind, "word_order": order, "scale": scale, "unit": unit.strip()}
    # Everything else this unit has shown stays, by number.
    taken = {(r["table"], a) for r in regs.values() for a in range(r["address"], r["address"] + (1 if r["type"] == "bit" else codec.WORDS[r["type"]]))}
    old = at["map"]["registers"].values() if at["map"] else []
    seen = {(r["table"], a) for r in old for a in range(r["address"], r["address"] + r["words"])}
    rows, _ = mgr.values.list(at["source"], limit=1500, spark=0)
    seen |= {(m[1], int(m[2])) for r in rows if r["group"] == at["group"] and (m := RAW_REG.match(r["name"]))}
    seen.add((at["table"], at["address"]))
    for table, address in sorted(seen - taken):
        regs[f"{table}_{address}"] = {**plain, "table": table, "type": "bit" if table in ("coil", "discrete") else "u16", "address": address}
    cfg = mgr.config_of(at["source"])
    m = {"id": own_id(at["source"], at["unit"]), "registers": regs}
    source_text = _toml(m, f"{cfg['name']}, unit {at['unit']}")
    regmap.parse(source_text, "this map")  # the same check as an uploaded one
    path = mgr.state_dir / "maps" / f"{m['id']}.toml"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(source_text)
    tmp.replace(path)
    mgr.reload_library()
    if "map" in cfg:
        mgr.save({**cfg, "map": m["id"]})
    else:
        mgr.save({**cfg, "unit_maps": {**cfg.get("unit_maps", {}), str(at["unit"]): m["id"]}})
    mgr.values.keep(at["source"], at["group"], set(regs))
    return {"ok": True, "name": slug, "map": m["id"]}
