"""One frame taken apart: every field with its value, what it means and which bytes it came from.

parts() returns [{"label", "value", "means", "at": [first, end] or None, "tone"}]
in the order of the bytes. A part without a place in the bytes (a value worked
out from several, a CAN identifier) has at None. The screen colours the hex by
these parts, so they never overlap.
"""

from __future__ import annotations

import re

from benchkit.codec import crc16_modbus
from benchkit.modbus import FUNCTIONS

from .decoders import custom, j1939, obd
from .decoders.nmea import checksum as nmea_checksum
from .words import (EXCEPTION_WORDS, FC_TABLE, I2C_PARTS, RAW_REG, SOURCE_ADDRESS, TABLE_WORDS, asked_map, damaged_shape, label, number,
                    register_words, shown, unit_of)

MAX_PARTS = 300


def part(name: str, value, means: str = "", at: tuple[int, int] | None = None, tone: str = "") -> dict:
    return {"label": name, "value": str(value), "means": means, "at": list(at) if at else None, "tone": tone}


def raw_bytes(item: dict) -> bytes:
    try:
        return bytes.fromhex("".join(item.get("bytes", "").replace("...", "").split()))
    except ValueError:
        return b""


def _registers(item: dict, start: int, data_at: int, words: list[int], table: str, m: dict | None) -> list[dict]:
    """The register values of a reply, named by the map where it covers them."""
    fields, units = item.get("fields") or {}, item.get("units") or {}
    out, done = [], set()
    where = TABLE_WORDS.get(table, "register")
    if m:
        for r in register_words(m, table, start, len(words)):
            reg, i, n = r["reg"], r["at"], r["words"]
            value = fields.get(r["name"])
            means = (f"{where} {reg['address']}" if n == 1 else f"{where}s {reg['address']} to {reg['address'] + n - 1}") \
                + f", {reg['type']}"
            if reg["scale"] != 1:
                means += f" times {reg['scale']:g}"
            if reg["description"]:
                means += f". {reg['description']}"
            bad = any(f.startswith((f"{r['name']}:", f"{r['name']} ")) for f in item.get("faults", []))
            out.append(part(label(r["name"]), shown(r["name"], value, units) if value is not None else "no value",
                            means[:1].upper() + means[1:], (data_at + 2 * i, data_at + 2 * (i + n)), "bad" if bad else ""))
            done.update(range(i, i + n))
    rest = [i for i in range(len(words)) if i not in done]
    for a, b in _runs(rest) if m else [(i, i + 1) for i in rest]:
        name = f"{where.capitalize()} {start + a}" if b == a + 1 else f"{where.capitalize()}s {start + a} to {start + b - 1}"
        out.append(part(name, ", ".join(str(v) for v in words[a:min(b, a + 6)]) + (", ..." if b - a > 6 else "") if b > a + 1 else words[a],
                        "Not in the register map" if m else f"0x{words[a]:04X}", (data_at + 2 * a, data_at + 2 * b)))
    return sorted(out, key=lambda p: p["at"][0])


def _pdu(item: dict, data: bytes, at: int, end: int, cfg: dict | None, maps: dict) -> list[dict]:
    """Unit, function and what follows: the same on RTU and TCP. at is where the unit id sits, end where the PDU ends."""
    fields = item.get("fields") or {}
    out = [part("Unit", data[at], "Every device (broadcast)" if data[at] == 0 else "The device's address on the bus", (at, at + 1))]
    if end <= at + 1:
        return out
    fc = data[at + 1]
    if fc & 0x80:
        code = data[at + 2] if end > at + 2 else 0
        out.append(part("Function", f"{fc & 0x7F} refused", f"{FUNCTIONS.get(fc & 0x7F, 'Unknown')}, with the top bit set to say no",
                        (at + 1, at + 2), "bad"))
        why = EXCEPTION_WORDS.get(code, "not in the standard")
        out.append(part("Exception", code, why[:1].upper() + why[1:], (at + 2, at + 3), "bad"))
        return out
    out.append(part("Function", fc, FUNCTIONS.get(fc, "Not a standard function"), (at + 1, at + 2)))
    body, table = at + 2, FC_TABLE.get(fc, "")
    m = asked_map(cfg, maps, data[at])
    word = lambda i: data[i] << 8 | data[i + 1]  # noqa: E731
    if fc in (1, 2, 3, 4) and fields.get("role") == "response":
        n = data[body]
        out.append(part("Byte count", n, "How many bytes of values follow", (body, body + 1)))
        start = int((item.get("asked") or {}).get("address", 0))
        known = "asked" in item
        if table in ("holding", "input"):
            words = [word(i) for i in range(body + 1, min(body + 1 + n, end) - 1, 2)]
            out += _registers(item, start, body + 1, words, table, m) if known else [
                part(f"Value {i + 1}", v, f"0x{v:04X}. The question was not heard, so its register is not known",
                     (body + 1 + 2 * i, body + 3 + 2 * i)) for i, v in enumerate(words)]
        else:
            count = int((item.get("asked") or {}).get("count", n * 8))
            for i in range(body + 1, min(body + 1 + n, end)):
                first = start + (i - body - 1) * 8
                bits = [data[i] >> b & 1 for b in range(8) if (i - body - 1) * 8 + b < count]
                out.append(part(f"{TABLE_WORDS[table].capitalize()}s {first} to {first + len(bits) - 1}",
                                " ".join(str(b) for b in bits), "Lowest number first, 1 is on", (i, i + 1)))
        return out
    if fc in (1, 2, 3, 4, 5, 6, 15, 16) and end >= body + 4:
        out.append(part("First register" if table in ("holding", "input") else "First coil", word(body),
                        "Counted from 0. Manuals often add 1 and a table number, such as 40001", (body, body + 2)))
        if fc == 5:
            out.append(part("Value", {0xFF00: "On", 0: "Off"}.get(word(body + 2), f"{word(body + 2):04X}"), "FF 00 is on, 00 00 is off", (body + 2, body + 4)))
        elif fc == 6:
            out.append(part("Value", word(body + 2), f"0x{word(body + 2):04X}", (body + 2, body + 4)))
        else:
            out.append(part("How many", word(body + 2), "", (body + 2, body + 4)))
        if fc in (15, 16) and end > body + 5:
            n = data[body + 4]
            out.append(part("Byte count", n, "How many bytes of values follow", (body + 4, body + 5)))
            if fc == 16:
                out += _registers({"fields": {}}, word(body), body + 5, [word(i) for i in range(body + 5, min(body + 5 + n, end) - 1, 2)], table, None)
            else:
                out.append(part("Values", data[body + 5:body + 5 + n].hex(" ").upper(), "One bit for each coil", (body + 5, body + 5 + n)))
        return out
    if end > body:
        out.append(part("Data", data[body:end].hex(" ").upper(), "", (body, end)))
    return out


def _rtu(item: dict, data: bytes, cfg: dict | None, maps: dict) -> list[dict]:
    if not item.get("ok", True) or len(data) < 4:
        shape = damaged_shape(data)
        if not shape:
            return [part("Damaged bytes", f"{len(data)} bytes", "No frame with a right CRC starts here", (0, len(data)), "bad")]
        # As long as a whole frame would be: show what it says, without trusting it or its register map.
        item = {**item, "fields": {"role": shape}}
        cfg = None
    want = crc16_modbus(data[:-2])
    got = data[-2] | data[-1] << 8
    out = _pdu(item, data, 0, len(data) - 2, cfg, maps)
    out.append(part("CRC", f"{got:04X}", "Right: the frame arrived whole" if want == got else f"Wrong: the bytes give {want:04X}",
                    (len(data) - 2, len(data)), "ok" if want == got else "bad"))
    return out


def _mbap(item: dict, data: bytes, cfg: dict | None, maps: dict) -> list[dict]:
    if not item.get("ok", True) or len(data) < 8:
        return [part("Other bytes", f"{len(data)} bytes", "Not a Modbus TCP header", (0, len(data)), "bad")]
    return [part("Transaction", data[0] << 8 | data[1], "The reply carries the same number as its question", (0, 2)),
            part("Protocol", data[2] << 8 | data[3], "0 is Modbus", (2, 4)),
            part("Length", data[4] << 8 | data[5], "How many bytes follow", (4, 6))] + _pdu(item, data, 6, len(data), cfg, maps)


NMEA_FIELDS = {
    "GGA": ["time_utc", "lat", "", "lon", "", "fix", "satellites", "hdop", "altitude_m", "", "geoid_m", "", "Age of correction", "Correction station"],
    "RMC": ["time_utc", "status", "lat", "", "lon", "", "speed_kn", "course_deg", "date", "magvar_deg", "", "mode"],
    "VTG": ["course_true", "", "course_mag", "", "speed_kn", "", "speed_kmh", "", "mode"],
    "GLL": ["lat", "", "lon", "", "time_utc", "status", "Mode"],
}
HALVES = {"N": "North", "S": "South", "E": "East", "W": "West"}
SATELLITE = ("Satellite", "Height above the horizon", "Direction", "Signal")
TALKERS = {"GP": "GPS", "GL": "GLONASS", "GA": "Galileo", "GB": "BeiDou", "BD": "BeiDou", "GN": "Several satellite systems",
           "GQ": "QZSS", "II": "Integrated instrument", "SD": "Depth sounder", "WI": "Weather instrument", "HE": "Gyro compass",
           "HC": "Magnetic compass", "AI": "AIS", "P": "The maker's own"}


def _nmea(item: dict, data: bytes) -> list[dict]:
    text = data.decode("latin-1")
    if text[:1] not in ("$", "!") or "sentence" not in item.get("fields", {}):
        return [part("Text", text.strip(), "Not an NMEA sentence", (0, len(data)), "bad")]
    fields = item["fields"]
    star = text.find("*")
    end = star if star >= 0 else len(text.rstrip())
    out, at = [part("Start", text[0], "Every sentence starts with it", (0, 1))], 1
    names = NMEA_FIELDS.get(fields["sentence"], [])
    if fields["sentence"] == "GSV":
        names = ["Sentences in this set", "This one", "Satellites in view"] + [f"{x}" for _ in range(4) for x in SATELLITE]
    for i, piece in enumerate(text[1:end].split(",")):
        span = (at, at + len(piece))
        if i == 0:
            who = fields.get("talker", "")
            out.append(part("Sentence", piece, f"{TALKERS.get(who, 'Talker ' + who)}, {fields['sentence']}", span))
        elif piece:
            name = names[i - 1] if i - 1 < len(names) else f"Field {i}"
            if name:
                known = fields.get(name)
                out.append(part(label(name), shown(name, known, {}) if known is not None else piece,
                                f"Sent as {piece}" if known is not None and str(known) != piece else "", span))
            elif piece in HALVES:
                out.append(part("Hemisphere", HALVES[piece], "", span))
            else:
                out.append(part("Unit", {"M": "Metres", "K": "km/h", "N": "Knots", "T": "True north"}.get(piece, piece), "", span))
        at = span[1] + 1
    if star >= 0:
        want = nmea_checksum(text[1:star])
        given = text[star + 1:star + 3]
        right = given.upper() == f"{want:02X}"
        out.append(part("Checksum", given, "Right: the sentence arrived whole" if right else f"Wrong: the characters give {want:02X}",
                        (star, min(star + 3, len(data))), "ok" if right else "bad"))
    return out


def _j1939(item: dict, data: bytes) -> list[dict]:
    f, units = item["fields"], item.get("units") or {}
    out = []
    if "id" in f:
        out.append(part("Identifier", f["id"], "29 bits: priority, what it is about and who sent it"))
    if "priority" in f:
        out.append(part("Priority", f["priority"], "0 goes first, 7 last"))
    if "pgn" in f:
        out.append(part("Parameter group", f["pgn"], str(f.get("pgn_name", ""))))
    if "sa" in f:
        out.append(part("Sent by", f["sa"], SOURCE_ADDRESS.get(f["sa"], "Not one of the usual addresses")))
        out.append(part("Sent to", f["da"], SOURCE_ADDRESS.get(f["da"], "One controller")))
    if f.get("pgn") in (65226, 65227) and len(data) >= 2:
        lamps = [label(f"lamp_{k}") for k in ("mil", "red_stop", "amber_warning", "protect") if f.get(f"lamp_{k}") == "on"]
        out.append(part("Lamps", ", ".join(lamps) or "All off", "Which warning lamps the controller asks for", (0, 2), "bad" if lamps else ""))
        codes = iter(f.get("codes", []))
        for i in range(2, len(data) - 3, 4):
            chunk = data[i:i + 4]
            spn, fmi = chunk[0] | chunk[1] << 8 | (chunk[2] & 0xE0) << 11, chunk[2] & 0x1F
            if spn == 0x7FFFF or not any(chunk[:3]):
                continue
            c = next(codes, None)
            if c:
                out.append(part(f"SPN {spn}, FMI {fmi}", f"{c['spn_name']}", f"{c['fmi_text']}. Seen {'once' if c['oc'] == 1 else str(c['oc']) + ' times'}", (i, i + 4), "bad"))
        return out
    seen = set()
    for name, reader, i, scale, offset, unit in j1939.SIGNALS.get(f.get("pgn"), []):
        size = 2 if reader is j1939._u16 else 1
        if i + size > len(data):
            continue
        value = f.get(name)
        means = (("2 bytes, low byte first" if size == 2 else "1 byte") + (f", times {scale:g}" if scale != 1 else "")
                 + (f", {'plus' if offset > 0 else 'minus'} {abs(offset):g}" if offset else ""))
        out.append(part(label(name), shown(name, value, units) if value is not None else "Not available",
                        means if value is not None else "FF means the sender does not have it", (i, i + size)))
        seen.update(range(i, i + size))
    rest = [i for i in range(len(data)) if i not in seen]
    if rest and "pgn" in f:
        for a, b in _runs(rest):
            out.append(part(f"Byte {a + 1}" if b == a + 1 else f"Bytes {a + 1} to {b}", data[a:b].hex(" ").upper(),
                            "This tool does not name these", (a, b)))
    return out


def _runs(indices: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for i in indices:
        if out and out[-1][1] == i:
            out[-1] = (out[-1][0], i + 1)
        else:
            out.append((i, i + 1))
    return out


def _obd(item: dict, data: bytes) -> list[dict]:
    f, units = item["fields"], item.get("units") or {}
    out = [part("Identifier", f.get("id", ""), "7DF asks every module, 7E8 to 7EF are the answers")] if "id" in f else []
    at = 0
    # A short message still has its length byte in front. A long one was put back together without it.
    if data and data[0] <= 7 and len(data) <= 8:
        out.append(part("Length", data[0], "Bytes that count. The rest is filler", (0, 1)))
        at, data_end = 1, 1 + data[0]
    else:
        data_end = len(data)
    if data_end <= at or at >= len(data):
        return out
    data_end = min(data_end, len(data))
    mode = data[at]
    asked = "module" not in f
    name = "No" if mode == 0x7F else obd.MODES.get(mode if asked else mode - 0x40, "Service")
    out.append(part("Service", f"{mode:02X}", f"{name}" if asked else f"{name}, answered (the request plus 40)" if mode != 0x7F else "The module refused", (at, at + 1), "bad" if mode == 0x7F else ""))
    if at + 1 < data_end:
        pid = data[at + 1]
        known = obd.PIDS.get(pid)
        if mode in (0x01, 0x41):
            out.append(part("Reading", f"{pid:02X}", label(known[0]) if known else "Not one this tool names", (at + 1, at + 2)))
            if at + 2 < data_end:
                value = f.get(known[0]) if known else None
                out.append(part(label(known[0]) if known else "Data", shown(known[0], value, units) if value is not None else data[at + 2:data_end].hex(" ").upper(),
                                "", (at + 2, data_end)))
        elif "codes" in f:
            out.append(part("Trouble codes", ", ".join(f["codes"]) or "None", "Two bytes each", (at + 1, data_end), "bad" if f["codes"] else "ok"))
        else:
            out.append(part("Data", data[at + 1:data_end].hex(" ").upper(), str(f.get("nrc_text", f.get("vin", ""))), (at + 1, data_end)))
    if data_end < len(data):
        out.append(part("Filler", f"{len(data) - data_end} bytes", "Makes the frame 8 bytes long", (data_end, len(data))))
    return out


def _canopen(item: dict, data: bytes) -> list[dict]:
    f = item["fields"]
    out = [part("Identifier", f.get("cob_id", f.get("id", "")), "The kind of message and the node in one number")]
    if "function" in f:
        out.append(part("Kind", f["function"], {"EMCY": "Emergency: a node reports an error", "NMT": "The master starts and stops nodes",
                                                "SYNC": "Everyone acts on this", "Heartbeat": "The node says it is alive"}.get(f["function"], "")))
    if f.get("node"):
        out.append(part("Node", f["node"]))
    func = f.get("function", "")
    if func == "EMCY" and len(data) >= 3:
        out += [part("Error code", f["error_code"], f["error_text"], (0, 2), "bad" if f["error_code"] != "0000" else "ok"),
                part("Error register", f["error_register"], ", ".join(f.get("register_bits", [])) or "No bits set", (2, 3))]
        if len(data) > 3:
            out.append(part("Maker's own", data[3:].hex(" ").upper(), "Look it up in the node's manual", (3, len(data))))
    elif func.startswith("SDO") and len(data) >= 4:
        out += [part("Command", f"{data[0]:02X}", "Read, write, answer or abort", (0, 1)),
                part("Index", f["index"], "Low byte first", (1, 3)), part("Sub-index", f["subindex"], "", (3, 4))]
        if len(data) > 4:
            out.append(part("Refused" if "abort" in f else "Value", f.get("abort", f.get("value", data[4:].hex(" ").upper())),
                            f.get("abort_text", "Low byte first"), (4, len(data)), "bad" if "abort" in f else ""))
    elif func == "Heartbeat" and data:
        out.append(part("State", f"{data[0]:02X}", str(f.get("state", "")), (0, 1)))
    elif func == "NMT" and len(data) >= 2:
        out += [part("Command", f"{data[0]:02X}", str(f.get("command", "")), (0, 1)),
                part("Node", data[1], "0 is every node", (1, 2))]
    elif data:
        out.append(part("Data", data.hex(" ").upper(), "Its layout is in the node's EDS file", (0, len(data))))
    return out


def _custom(item: dict, data: bytes, defn: dict | None) -> list[dict]:
    if defn is None or not data:
        return _generic(item, data)
    if not item.get("fields") and not item.get("ok", True):
        return [part("Outside a frame", f"{len(data)} bytes", (item.get("faults") or [""])[0], (0, len(data)), "bad")]
    fr, cs, n = defn["framing"], defn["checksum"], len(data)
    spans: dict[int, dict] = {}

    def put(p: dict) -> None:
        a, b = p["at"]
        if 0 <= a < b <= n and not any(a < q["at"][1] and q["at"][0] < b for q in spans.values()):
            spans[a] = p

    if fr["start"]:
        put(part("Start", fr["start"].hex(" ").upper(), "Every frame starts with it", (0, len(fr["start"]))))
    if fr["end"] and data.endswith(fr["end"]):
        put(part("End", fr["end"].hex(" ").upper(), "Every frame ends with it", (n - len(fr["end"]), n)))
    if fr["length_offset"] is not None:
        a = fr["length_offset"]
        put(part("Length", int.from_bytes(data[a:a + fr["length_size"]], fr["length_order"]), "", (a, a + fr["length_size"])))
    sums = custom.checksum_of(defn, data)
    if sums:
        a = cs["at"] if cs["at"] >= 0 else n + cs["at"]
        w = cs["size"] * 2
        put(part("Checksum", f"{sums[0]:0{w}X}", "Right: the frame arrived whole" if sums[0] == sums[1] else f"Wrong: the bytes give {sums[1]:0{w}X}",
                 (a, a + cs["size"]), "ok" if sums[0] == sums[1] else "bad"))
    active = list(defn["fields"])
    for msg in defn["messages"]:
        if msg["name"] == item["fields"].get("message"):
            active += msg["fields"]
    packed: dict[int, list[str]] = {}
    for fd in active:
        a = fd["offset"] if fd["offset"] >= 0 else n + fd["offset"]
        size = fd.get("length", 0) if fd["type"] == "ascii" else custom.SIZES[fd["type"]]
        value = item["fields"].get(fd["name"])
        text = shown(fd["name"], value, item.get("units") or {}) if value is not None else "Not available"
        if fd["type"] == "bits":
            packed.setdefault(a, []).append(f"{label(fd['name'])}: {text}")
            continue
        bad = any(x.startswith(f"{fd['name']}:") for x in item.get("faults", []))
        put(part(label(fd["name"]), text, fd["description"] or fd["type"], (a, a + size), "bad" if bad else ""))
    for a, texts in packed.items():
        put(part("Bits", f"{data[a]:08b}" if a < n else "", ", ".join(texts), (a, a + 1)))
    covered = {i for p in spans.values() for i in range(*p["at"])}
    for a, b in _runs([i for i in range(n) if i not in covered]):
        spans[a] = part("Not described", data[a:b].hex(" ").upper(), "The frame definition says nothing about these", (a, b))
    out = [spans[a] for a in sorted(spans)]
    if item["fields"].get("message"):
        out.insert(0, part("Message", item["fields"]["message"], defn["title"]))
    return out


def _poll(item: dict, data: bytes, cfg: dict | None, maps: dict) -> list[dict]:
    m = maps.get((cfg or {}).get("map") or "")
    out, at = [part("Unit", item["fields"].get("unit", ""), "The device's address on the bus")], 0
    for read in item.get("reads") or []:
        if read["table"] in ("coil", "discrete"):
            for i in range(read["count"]):
                name = next((r["name"] for r in register_words(m, read["table"], read["start"], read["count"]) if r["at"] == i), "") if m else ""
                out.append(part(label(name) if name else f"{TABLE_WORDS[read['table']].capitalize()} {read['start'] + i}",
                                "On" if at + i < len(data) and data[at + i] else "Off", "", (at + i, at + i + 1)))
            at += read["count"]
            continue
        words = [data[i] << 8 | data[i + 1] for i in range(at, min(at + 2 * read["count"], len(data)) - 1, 2)]
        out += _registers(item, read["start"], at, words, read["table"], m)
        at += 2 * read["count"]
    if len(out) == 1:
        return out + _generic({**item, "fields": {k: v for k, v in item["fields"].items() if k != "unit"}}, b"")
    return out


def _lines(item: dict, data: bytes) -> list[dict]:
    return [part("Text", data.decode("utf-8", "replace").strip("\r\n"), "", (0, len(data)))] if data else []


def _sdi12(item: dict, data: bytes) -> list[dict]:
    f, text = item["fields"], data.decode("ascii", "replace")
    out = [part("Address", text[:1], "Which sensor", (0, 1))] if text else []
    end = len(text)
    if f.get("role") == "command":
        if end > 2:
            out.append(part("Command", text[1:end - 1], str(f.get("name", "")), (1, end - 1)))
        return out + [part("End", "!", "Every command ends with it", (end - 1, end))] if end > 1 else out
    if "crc" in f and end > 4:
        end -= 3
    if f.get("vendor") is not None and end > 19:
        out += [part("Version", f["sdi12_version"], "SDI-12 version", (1, 3)), part("Maker", f["vendor"], "", (3, 11)),
                part("Model", f["model"], "", (11, 17)), part("Firmware", f["firmware"], "", (17, 20))]
        return out + ([part("Serial number", f["serial"], "", (20, end))] if end > 20 else [])
    if "seconds" in f:
        return out + [part("Ready in", f"{f['seconds']} s", "", (1, 4)), part("Values", f.get("values", ""), "How many to ask for", (4, end))]
    at = 1
    for i, m in enumerate(re.finditer(r"[+-]\d+(?:\.\d+)?", text[1:end]), 1):
        out.append(part(f"Value {i}", number(float(m[0])), "", (1 + m.start(), 1 + m.end())))
        at = 1 + m.end()
    if at == 1 and end > 1:
        out.append(part("Reply", text[1:end], "", (1, end)))
    if "crc" in f:
        bad = any("CRC" in x for x in item.get("faults", []))
        out.append(part("CRC", f["crc"], "Wrong: the reply was damaged" if bad else "Right: the reply arrived whole", (end, end + 3), "bad" if bad else "ok"))
    return out


def _vedirect(item: dict, data: bytes) -> list[dict]:
    """Lines of label, tab, value. The bytes are the block as it was read, without its checksum line."""
    from benchkit.vedirect import NUMBERS

    out = []
    text = data.decode("latin-1")
    for m in re.finditer(r"\r\n([^\t\r\n]+)\t([^\r\n]*)", text):
        name = NUMBERS.get(m[1], ({"CS": "state", "ERR": "error", "MPPT": "mppt", "PID": "product-id", "FW": "firmware",
                                   "SER#": "serial", "LOAD": "load", "OR": "off-reason", "AR": "alarm-reason"}.get(m[1], m[1].lower()),))[0]
        value = item["fields"].get(name)
        out.append(part(label(name), shown(name, value, item.get("units") or {}) if value is not None else m[2],
                        f"Sent as {m[1]} {m[2]}", (m.start(1), m.end(2))))
    return out or _generic(item, data)


def _dmx(item: dict, data: bytes) -> list[dict]:
    f = item["fields"]
    if not data:
        return []
    out = [part("Start code", f.get("start_code", ""), f.get("start_name", ""), (0, 1))]
    if f.get("start_code") == "00":
        for i in range(1, min(len(data), 513)):
            if data[i]:
                out.append(part(f"Channel {i}", data[i], f"{round(data[i] / 2.55)} %", (i, i + 1)))
    elif len(data) > 1:
        out.append(part("Data", f"{len(data) - 1} bytes", "", (1, len(data))))
    return out


def _generic(item: dict, data: bytes) -> list[dict]:
    units = item.get("units") or {}
    out = []
    for name, value in (item.get("fields") or {}).items():
        if isinstance(value, dict):
            value = ", ".join(f"{k} {number(v)}" for k, v in list(value.items())[:20])
        out.append(part(label(name), shown(name, value, {name: unit_of(name, units)}), ""))
    if data:
        out.append(part("Bytes" if out else "Data", f"{len(data)} bytes", "", (0, len(data))))
    return out


def _i2c(item: dict, data: bytes) -> list[dict]:
    out = [part("Device", item["fields"].get("address", ""), "Its address on the bus")] if "address" in item.get("fields", {}) else []
    names = [k for k in item.get("fields", {}) if re.match(r"^reg_[0-9A-F]{2}$", k)]
    for i, name in enumerate(names[:len(data)]):
        out.append(part(label(name), f"{data[i]:02X}", f"{data[i]} in decimal, {data[i]:08b} in bits", (i, i + 1)))
    return out or _generic(item, data)


def _i2c_scan(item: dict) -> list[dict]:
    out = []
    for text in item["fields"].get("found") or []:
        what = I2C_PARTS.get(int(text, 16))
        out.append(part(f"Device {text}", "Answers", f"Often a{'n' if what[0] in 'AEIOaeiou' or what[:3] in ('LIS', 'HMC', 'SSD', 'SHT', 'MCP', 'MAX', 'MLX', 'MPU') else ''} {what}"
                        if what else "Not an address this tool knows a usual part for"))
    return out


def parts(item: dict, cfg: dict | None = None, maps: dict | None = None, frames: dict | None = None) -> list[dict]:
    decoder, data, maps = item.get("decoder", ""), raw_bytes(item), maps or {}
    item = {**item, "fields": item.get("fields") or {}}
    if decoder == "modbus-rtu":
        out = _rtu(item, data, cfg, maps)
    elif decoder == "mbap":
        out = _mbap(item, data, cfg, maps)
    elif decoder.startswith("poll:"):
        out = _poll(item, data, cfg, maps)
    elif decoder == "nmea":
        out = _nmea(item, data)
    elif decoder == "j1939":
        out = _j1939(item, data)
    elif decoder == "obd2":
        out = _obd(item, data)
    elif decoder == "canopen":
        out = _canopen(item, data)
    elif decoder == "can-raw":
        out = [part("Identifier", item["fields"].get("id", ""), "Which message it is. The lower number wins when two are sent at once")]
        out += [part(f"Byte {i + 1}", f"{b:02X}", f"{b} in decimal", (i, i + 1)) for i, b in enumerate(data)]
    elif decoder.startswith("custom:"):
        out = _custom(item, data, (frames or {}).get(decoder[7:]))
    elif decoder == "lines":
        out = _lines(item, data)
    elif decoder == "dmx":
        out = _dmx(item, data)
    elif decoder == "i2c-scan":
        out = _i2c_scan(item)
    elif decoder == "sdi12":
        out = _sdi12(item, data)
    elif decoder == "vedirect":
        out = _vedirect(item, data)
    elif decoder == "raw" and any(RAW_REG.match(k) or k.startswith("reg_") for k in item["fields"]):
        out = _i2c(item, data)
    else:
        out = _generic(item, data)
    return out[:MAX_PARTS]

