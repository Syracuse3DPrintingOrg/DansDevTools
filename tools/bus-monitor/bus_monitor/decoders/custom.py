"""Frame definitions: describe a vendor's framing, checksum and fields in a TOML file, no code.

    format = "bus-monitor-frame/1"
    id = "my-device"                 # lower case, digits, dashes
    title = "My device's status bus"

    [framing]
    start = "7E"                     # hex bytes a frame starts with (optional)
    end = "7E"                       # hex bytes it ends with (optional)
    length_offset = 1                # where a length field sits (optional)
    length_size = 1                  # 1 or 2 bytes
    length_order = "big"             # for a 2-byte length
    length_adjust = 2                # whole frame = length value + adjust
    length = 0                       # a fixed frame length, when there is no length field
    max_length = 256

    [checksum]
    type = "crc8"                    # none sum8 xor8 lrc crc8 crc16-modbus crc16-ccitt
    from = 1                         # first byte covered
    to = -2                          # end of the range, not included; negative counts from the end
    at = -2                          # where the checksum is in the frame
    order = "big"                    # byte order of a 2-byte checksum
    poly = 0x07                      # crc8 only
    init = 0x02                      # crc8 and crc16-ccitt
    xor_out = 0x02                   # crc8 only

    [[fields]]                       # read from every frame
    name = "channel"
    offset = 2                       # negative counts from the end
    type = "u8"                      # u8 s8 u16be u16le s16be s16le u32be u32le f32be ascii bits
    scale = 1.0
    add = 0                          # added after scaling (for example -40)
    unit = ""
    missing = 255                    # raw value that means "not available"
    enum = { 0 = "Off", 1 = "On" }
    faults = { 3 = "Sensor open" }   # raw values that are faults
    fault_bits = { 7 = "Overheat" }  # bits of the raw value that are faults

    [[messages]]                     # fields that apply only when a byte has a value
    name = "Status"
    match = { offset = 4, value = 0x13 }
    [[messages.fields]]
    name = "temperature"
    offset = 7
    type = "u8"

A bits field reads `width` bits starting at `bit` (0 is the lowest) of the byte
at offset. An ascii field reads `length` bytes.
"""

from __future__ import annotations

import math
import re
import struct
import tomllib
from pathlib import Path

from benchkit import codec

from .base import StreamDecoder, make_item

FORMAT = "bus-monitor-frame/1"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
SIZES = {"u8": 1, "s8": 1, "u16be": 2, "u16le": 2, "s16be": 2, "s16le": 2, "u32be": 4, "u32le": 4, "f32be": 4,
         "ascii": 0, "bits": 1}
MAX_TEXT = 65536
BUILTIN = Path(__file__).resolve().parent.parent / "frames"


class FrameError(ValueError):
    pass


def _hex(table: dict, key: str, where: str) -> bytes:
    value = table.get(key, "")
    if not isinstance(value, str):
        raise FrameError(f"{where}: {key} is hex text such as \"7E\"")
    try:
        data = codec.parse_hex(value, limit=8)
    except codec.CodecError as err:
        raise FrameError(f"{where}: {key}: {err}") from err
    return data


def _int(table: dict, key: str, where: str, lo: int, hi: int, default: int | None = None) -> int | None:
    value = table.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise FrameError(f"{where}: {key} is a whole number from {lo} to {hi}")
    return value


def _codes(table: dict, key: str, where: str, hi: int) -> dict[int, str]:
    raw = table.get(key, {})
    if not isinstance(raw, dict) or len(raw) > 256:
        raise FrameError(f"{where}: {key} is a table of value = \"text\" (at most 256)")
    out = {}
    for k, text in raw.items():
        try:
            n = int(k, 0)
        except ValueError as err:
            raise FrameError(f"{where}: {key} keys are numbers") from err
        if not 0 <= n <= hi or not isinstance(text, str) or len(text) > 120:
            raise FrameError(f"{where}: {key} {k} is out of range or its text is too long")
        out[n] = text
    return out


def _field(item: dict, where: str) -> dict:
    if not isinstance(item, dict):
        raise FrameError(f"{where}: each field is a table")
    allowed = {"name", "offset", "type", "length", "bit", "width", "scale", "add", "unit", "missing", "enum",
               "faults", "fault_bits", "description"}
    bad = set(item) - allowed
    if bad:
        raise FrameError(f"{where}: unknown keys {', '.join(sorted(bad))}")
    name = item.get("name", "")
    if not isinstance(name, str) or not NAME.match(name):
        raise FrameError(f"{where}: name is lower case with underscores")
    where = f"{where} {name}"
    kind = item.get("type", "u8")
    if kind not in SIZES:
        raise FrameError(f"{where}: type is one of {', '.join(SIZES)}")
    field = {"name": name, "type": kind, "offset": _int(item, "offset", where, -1024, 1023, 0),
             "unit": str(item.get("unit", ""))[:16], "description": str(item.get("description", ""))[:200]}
    if kind == "ascii":
        field["length"] = _int(item, "length", where, 1, 64, 1)
    if kind == "bits":
        field["bit"] = _int(item, "bit", where, 0, 7, 0)
        field["width"] = _int(item, "width", where, 1, 8, 1)
        if field["bit"] + field["width"] > 8:
            raise FrameError(f"{where}: bit + width must stay inside the byte")
    for key in ("scale", "add"):
        value = item.get(key, 1.0 if key == "scale" else 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or abs(value) > 1e9:
            raise FrameError(f"{where}: {key} is a number")
        field[key] = float(value)
    if field["scale"] == 0:
        raise FrameError(f"{where}: scale cannot be 0")
    hi = (1 << 32) - 1
    field["missing"] = _int(item, "missing", where, -(1 << 31), hi)
    field["enum"] = _codes(item, "enum", where, hi)
    field["faults"] = _codes(item, "faults", where, hi)
    field["fault_bits"] = _codes(item, "fault_bits", where, 31)
    return field


def _fields(items, where: str) -> list[dict]:
    if not isinstance(items, list) or len(items) > 64:
        raise FrameError(f"{where}: fields is a list of at most 64")
    return [_field(item, f"{where} field {i + 1}") for i, item in enumerate(items)]


def check(data: dict, name: str = "definition") -> dict:
    unknown = set(data) - {"format", "id", "title", "notes", "framing", "checksum", "fields", "messages"}
    if unknown:
        raise FrameError(f"{name}: unknown keys {', '.join(sorted(unknown))}")
    if data.get("format") != FORMAT:
        raise FrameError(f"{name}: format must be {FORMAT}")
    fid = data.get("id", "")
    if not isinstance(fid, str) or not ID.match(fid):
        raise FrameError(f"{name}: id is lower case letters, digits and dashes")
    fr = data.get("framing", {})
    if not isinstance(fr, dict):
        raise FrameError(f"{name}: [framing] is a table")
    bad = set(fr) - {"start", "end", "length_offset", "length_size", "length_order", "length_adjust", "length",
                     "max_length"}
    if bad:
        raise FrameError(f"{name}: unknown framing keys {', '.join(sorted(bad))}")
    framing = {"start": _hex(fr, "start", name), "end": _hex(fr, "end", name),
               "length_offset": _int(fr, "length_offset", name, 0, 64),
               "length_size": _int(fr, "length_size", name, 1, 2, 1),
               "length_order": fr.get("length_order", "big"),
               "length_adjust": _int(fr, "length_adjust", name, -64, 64, 0),
               "length": _int(fr, "length", name, 0, 4096, 0),
               "max_length": _int(fr, "max_length", name, 2, 4096, 256)}
    if framing["length_order"] not in ("big", "little"):
        raise FrameError(f"{name}: length_order is big or little")
    cs = data.get("checksum", {"type": "none"})
    if not isinstance(cs, dict):
        raise FrameError(f"{name}: [checksum] is a table")
    bad = set(cs) - {"type", "from", "to", "at", "order", "poly", "init", "xor_out"}
    if bad:
        raise FrameError(f"{name}: unknown checksum keys {', '.join(sorted(bad))}")
    kind = cs.get("type", "none")
    if kind not in codec.CHECKSUMS:
        raise FrameError(f"{name}: checksum type is one of {', '.join(codec.CHECKSUMS)}")
    size = codec.CHECKSUMS[kind][0]
    checksum = {"type": kind, "size": size, "from": _int(cs, "from", name, -1024, 1023, 0),
                "to": _int(cs, "to", name, -1024, 1024, -size if size else 0),
                "at": _int(cs, "at", name, -1024, 1023, -size if size else 0),
                "order": cs.get("order", "big"),
                "poly": _int(cs, "poly", name, 0, 0xFF, 0x07), "xor_out": _int(cs, "xor_out", name, 0, 0xFF, 0),
                "init": _int(cs, "init", name, 0, 0xFFFF, 0xFFFF if kind == "crc16-ccitt" else 0)}
    if checksum["order"] not in ("big", "little"):
        raise FrameError(f"{name}: checksum order is big or little")
    if kind == "crc8" and checksum["init"] > 0xFF:
        raise FrameError(f"{name}: a crc8 init is 0 to 255")
    if not (framing["start"] or framing["end"] or framing["length_offset"] is not None or framing["length"]):
        # No framing at all: each burst (quiet gap) or each poll is one frame.
        framing["bursts"] = True
    messages = []
    raw_messages = data.get("messages", [])
    if not isinstance(raw_messages, list) or len(raw_messages) > 64:
        raise FrameError(f"{name}: messages is a list of at most 64")
    for i, msg in enumerate(raw_messages):
        where = f"{name} message {i + 1}"
        if not isinstance(msg, dict) or set(msg) - {"name", "match", "fields"}:
            raise FrameError(f"{where}: a message has name, match and fields")
        match = msg.get("match", {})
        if not isinstance(match, dict) or set(match) - {"offset", "value", "values"}:
            raise FrameError(f"{where}: match has offset and value (or values)")
        values = match.get("values", [match["value"]] if "value" in match else [])
        if not isinstance(values, list) or not values or len(values) > 32 \
                or any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 255 for v in values):
            raise FrameError(f"{where}: match needs a byte value, 0 to 255")
        messages.append({"name": str(msg.get("name", f"message {i + 1}"))[:60],
                         "offset": _int(match, "offset", where, -1024, 1023, 0), "values": values,
                         "fields": _fields(msg.get("fields", []), where)})
    return {"id": fid, "title": str(data.get("title", fid))[:120], "notes": str(data.get("notes", ""))[:2000],
            "framing": framing, "checksum": checksum, "fields": _fields(data.get("fields", []), name),
            "messages": messages}


def parse(text: str, name: str = "definition") -> dict:
    if len(text) > MAX_TEXT:
        raise FrameError(f"{name}: larger than {MAX_TEXT // 1024} KB")
    try:
        return check(tomllib.loads(text), name)
    except tomllib.TOMLDecodeError as err:
        raise FrameError(f"{name}: {err}") from err


def load_all(*folders: Path) -> tuple[dict[str, dict], list[str]]:
    defs: dict[str, dict] = {}
    problems: list[str] = []
    for folder in (BUILTIN, *folders):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.toml")):
            try:
                d = parse(path.read_text(errors="replace")[:MAX_TEXT + 1], path.name)
            except (FrameError, OSError) as err:
                problems.append(str(err))
                continue
            d["builtin"] = folder == BUILTIN
            defs[d["id"]] = d
    return defs, problems


# Decoding -------------------------------------------------------------------

def _pos(offset: int, length: int) -> int:
    return offset if offset >= 0 else length + offset


def read_field(field: dict, frame: bytes) -> tuple[object, object, list[str]]:
    """(value shown, raw value, faults). Raw is None when the frame is too short for the field."""
    start = _pos(field["offset"], len(frame))
    kind = field["type"]
    size = field.get("length", 0) if kind == "ascii" else SIZES[kind]
    chunk = frame[start:start + size] if start >= 0 else b""
    if len(chunk) < size:
        return None, None, []
    if kind == "ascii":
        text = chunk.decode("ascii", errors="replace").rstrip("\x00 ")
        return text, text, []
    if kind == "f32be":
        raw = struct.unpack(">f", chunk)[0]
    elif kind == "bits":
        raw = chunk[0] >> field["bit"] & ((1 << field["width"]) - 1)
    else:
        raw = int.from_bytes(chunk, "little" if kind.endswith("le") else "big", signed=kind.startswith("s"))
    faults = []
    if isinstance(raw, int):
        if field["missing"] is not None and raw == field["missing"]:
            return None, raw, []
        if raw in field["faults"]:
            faults.append(f"{field['name']}: {field['faults'][raw]}")
        for bit, text in field["fault_bits"].items():
            if raw >> bit & 1:
                faults.append(f"{field['name']}: {text}")
        if raw in field["enum"]:
            return field["enum"][raw], raw, faults
    value = raw * field["scale"] + field["add"]
    if isinstance(raw, int) and field["scale"] == 1.0 and field["add"] == 0:
        value = raw
    elif isinstance(value, float):
        value = round(value, 6)
    return value, raw, faults


def checksum_of(defn: dict, frame: bytes) -> tuple[int, int] | None:
    """(given, computed), or None when the definition has no checksum or the frame is too short."""
    cs = defn["checksum"]
    if cs["type"] == "none":
        return None
    n = len(frame)
    lo, hi, at = _pos(cs["from"], n), (cs["to"] if cs["to"] > 0 else n + cs["to"]), _pos(cs["at"], n)
    if not 0 <= lo <= hi <= n or at < 0 or at + cs["size"] > n:
        return None
    covered = frame[lo:hi]
    if cs["type"] == "crc8":
        computed = codec.crc8(covered, cs["poly"], cs["init"], cs["xor_out"])
    elif cs["type"] == "crc16-ccitt":
        computed = codec.crc16_ccitt(covered, cs["init"])
    else:
        computed = codec.CHECKSUMS[cs["type"]][1](covered)
    given = int.from_bytes(frame[at:at + cs["size"]], cs["order"])
    return given, computed


def decode_frame(defn: dict, frame: bytes) -> dict:
    faults: list[str] = []
    ok = True
    fr = defn["framing"]
    if fr["end"] and not frame.endswith(fr["end"]):
        faults.append(f"{defn['id']}: frame does not end with {fr['end'].hex(' ')}")
        ok = False
    sums = checksum_of(defn, frame)
    width = defn["checksum"]["size"] * 2
    if sums is None and defn["checksum"]["type"] != "none":
        faults.append(f"{defn['id']}: frame too short for its checksum")
        ok = False
    elif sums and sums[0] != sums[1]:
        faults.append(f"{defn['checksum']['type']}: frame says {sums[0]:0{width}X}, bytes give {sums[1]:0{width}X}")
        ok = False
    fields: dict = {}
    units: dict = {}
    message = ""
    active = list(defn["fields"])
    for msg in defn["messages"]:
        i = _pos(msg["offset"], len(frame))
        if 0 <= i < len(frame) and frame[i] in msg["values"]:
            message = msg["name"]
            active += msg["fields"]
            break
    for field in active:
        value, raw, more = read_field(field, frame)
        if raw is None and value is None:
            continue
        fields[field["name"]] = value
        if field["unit"] and value is not None:
            units[field["name"]] = field["unit"]
        faults += more
    if message:
        fields = {"message": message, **fields}
    shown = ", ".join(f"{k} {v}{units.get(k, '')}" for k, v in list(fields.items())[:6] if v is not None)
    return make_item(f"{defn['title'][:40]}: {shown}"[:300], frame, fields, faults, ok=ok, units=units,
                     decoder=f"custom:{defn['id']}")


class CustomDecoder(StreamDecoder):
    def __init__(self, defn: dict) -> None:
        self.defn = defn
        self.name = f"custom:{defn['id']}"
        self.buf = bytearray()
        self.junk = bytearray()

    def _junk(self) -> list[dict]:
        if not self.junk:
            return []
        data = bytes(self.junk)
        self.junk.clear()
        return [make_item(f"{len(data)} bytes outside a frame", data, {},
                          [f"{self.defn['id']}: bytes outside a frame"], ok=False, decoder=self.name)]

    def _drop(self, n: int) -> None:
        self.junk += self.buf[:n]
        del self.buf[:n]

    def feed(self, data: bytes) -> list[dict]:
        fr = self.defn["framing"]
        self.buf += data
        out: list[dict] = []
        if fr.get("bursts"):
            if len(self.buf) > fr["max_length"]:
                out.append(decode_frame(self.defn, bytes(self.buf[:fr["max_length"]])))
                del self.buf[:fr["max_length"]]
            return out
        while self.buf:
            start = fr["start"]
            if start:
                i = self.buf.find(start)
                if i < 0:
                    keep = len(start) - 1
                    self._drop(len(self.buf) - keep)
                    break
                if i:
                    self._drop(i)
            if fr["length_offset"] is not None:
                need = fr["length_offset"] + fr["length_size"]
                if len(self.buf) < need:
                    break
                value = int.from_bytes(self.buf[fr["length_offset"]:need], fr["length_order"])
                total = value + fr["length_adjust"]
                if not max(need, 1) <= total <= fr["max_length"]:
                    out += self._junk()
                    out.append(make_item(f"length field says {value}, out of range", bytes(self.buf[:need]), {},
                                         [f"{self.defn['id']}: length out of range"], ok=False, decoder=self.name))
                    del self.buf[:1]
                    continue
            elif fr["length"]:
                total = fr["length"]
            else:
                end = fr["end"]
                j = self.buf.find(end, len(start))
                if j < 0:
                    if len(self.buf) > fr["max_length"]:
                        self._drop(1)
                        continue
                    break
                total = j + len(end)
            if len(self.buf) < total:
                if total > fr["max_length"]:
                    self._drop(1)
                    continue
                break
            frame = bytes(self.buf[:total])
            del self.buf[:total]
            out += self._junk()
            out.append(decode_frame(self.defn, frame))
        if len(self.junk) >= 256:
            out += self._junk()
        return out

    def idle(self) -> list[dict]:
        out = []
        if self.defn["framing"].get("bursts") and self.buf:
            out.append(decode_frame(self.defn, bytes(self.buf)))
            self.buf.clear()
        return out + self._junk()
