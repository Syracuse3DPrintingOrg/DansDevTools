"""Modbus off the wire: RTU frames sniffed from an RS-485 bus, and Modbus TCP (MBAP) streams.

Both name what they see with benchkit.modbus. When a unit id has a register
map, a read reply is decoded by register name, using the request that came
just before it (RTU) or the request with the same transaction id (TCP).
"""

from __future__ import annotations

from benchkit import regmap
from benchkit.modbus import RtuSplitter, describe, exception_text

from .base import StreamDecoder, make_item

TABLE_OF = {1: "coil", 2: "discrete", 3: "holding", 4: "input"}


class Matcher:
    """Pairs read requests with their replies and decodes replies with the unit's register map."""

    def __init__(self, maps: dict[str, dict], unit_maps: dict[int, str]) -> None:
        self.maps = maps
        self.unit_maps = unit_maps
        self.pending: dict = {}

    def note_request(self, key, frame: dict) -> None:
        if frame.get("role") == "request" and frame.get("function") in TABLE_OF:
            self.pending[key] = (frame["function"], frame["address"], frame["count"])
            if len(self.pending) > 512:
                self.pending.pop(next(iter(self.pending)))

    def decode_reply(self, key, frame: dict) -> tuple[dict, dict, list[str]]:
        """fields, units and faults for a read reply, by register name when there is a map."""
        req = self.pending.pop(key, None)
        values = frame.get("registers")
        if values is None and frame.get("bits") is not None:
            values = frame["bits"]
        if values is None:
            return {}, {}, []
        if req is None or req[0] != frame["function"]:
            return {"values": values[:125]}, {}, []
        fc, address, count = req
        values = values[:count]
        m = self.maps.get(self.unit_maps.get(frame["unit"], ""))
        if not m:
            return {f"{TABLE_OF[fc]}_{address + i}": v for i, v in enumerate(values)}, {}, []
        fields, units, faults = {}, {}, []
        for name, d in regmap.decode_block(m, TABLE_OF[fc], address, values).items():
            fields[name] = d["text"] or d["value"]
            if d["unit"]:
                units[name] = d["unit"]
            faults += [f"{name}: {f}" for f in d["faults"]]
            if d["alarm"]:
                faults.append(f"{name} {d['alarm']}")
        return fields, units, faults


def frame_item(frame: dict, matcher: Matcher, key, decoder: str, prefix: str = "") -> dict:
    faults: list[str] = []
    fields: dict = {"unit": frame["unit"], "function": frame["function"]}
    units: dict = {}
    for k in ("role", "address", "count", "value"):
        if k in frame:
            fields[k] = frame[k]
    summary = prefix + frame["summary"]
    # The question a reply or a refusal belongs to, so its registers can be named later.
    req = matcher.pending.get(key) if frame.get("role") != "request" else None
    asked = {"table": TABLE_OF[req[0]], "address": req[1], "count": req[2]} \
        if req and req[0] == frame["function"] else None
    if "exception" in frame:
        faults.append(f"unit {frame['unit']}: {exception_text(frame['exception'])}")
        matcher.pending.pop(key, None)
    elif frame.get("role") == "request":
        matcher.note_request(key, frame)
    elif frame.get("role") == "response":
        f, units, more = matcher.decode_reply(key, frame)
        fields.update(f)
        faults += more
        named = [f"{k} {v}{units.get(k, '')}" for k, v in f.items() if k != "values"][:6]
        if named:
            summary = prefix + f"unit {frame['unit']}: " + ", ".join(named)
    if frame.get("write"):
        fields["write"] = True
    item = make_item(summary, bytes.fromhex(frame["bytes"]), fields, faults, ok=True, units=units, decoder=decoder)
    if asked:
        item["asked"] = asked
    return item


class RtuSniffDecoder(StreamDecoder):
    """Passive Modbus RTU: frames found by their CRC, bytes that fit no frame grouped as noise."""

    name = "modbus-rtu"

    def __init__(self, maps: dict | None = None, unit_maps: dict | None = None) -> None:
        self.splitter = RtuSplitter()
        self.matcher = Matcher(maps or {}, unit_maps or {})
        self.noise = bytearray()

    def _flush_noise(self) -> list[dict]:
        if not self.noise:
            return []
        data = bytes(self.noise)
        self.noise.clear()
        item = make_item(f"{len(data)} bytes that start no valid frame", data, {},
                         ["CRC: bytes that fit no Modbus frame (noise, wrong baud, or a collision)"],
                         ok=False, decoder=self.name)
        req = self.matcher.pending.get(data[0])
        if req and len(data) > 1 and data[1] & 0x7F == req[0]:
            item["asked"] = {"table": TABLE_OF[req[0]], "address": req[1], "count": req[2]}
        return [item]

    def feed(self, data: bytes) -> list[dict]:
        out = []
        for frame in self.splitter.feed(data):
            if frame["kind"] == "noise":
                self.noise += bytes.fromhex(frame["bytes"])
                if len(self.noise) >= 256:
                    out += self._flush_noise()
                continue
            out += self._flush_noise()
            out.append(frame_item(frame, self.matcher, frame["unit"], self.name))
        return out

    def idle(self) -> list[dict]:
        # A frame cannot straddle a quiet gap. Whatever is left over is noise.
        leftover = bytes(self.splitter.buf)
        self.splitter.buf.clear()
        self.noise += leftover
        return self._flush_noise()


class MbapDecoder(StreamDecoder):
    """Modbus TCP: a 7-byte MBAP header (transaction, protocol 0, length, unit) then the PDU."""

    name = "mbap"

    def __init__(self, maps: dict | None = None, unit_maps: dict | None = None) -> None:
        self.buf = bytearray()
        self.matcher = Matcher(maps or {}, unit_maps or {})

    def feed(self, data: bytes) -> list[dict]:
        self.buf += data
        out = []
        while len(self.buf) >= 8:
            tid = int.from_bytes(self.buf[0:2], "big")
            proto = int.from_bytes(self.buf[2:4], "big")
            length = int.from_bytes(self.buf[4:6], "big")
            if proto != 0 or not 2 <= length <= 254:
                bad = bytes(self.buf[:1])
                del self.buf[:1]
                if out and out[-1].get("_resync"):
                    out[-1]["bytes"] += " " + bad.hex()
                    continue
                item = make_item("bytes that are not a Modbus TCP header", bad, {},
                                 ["MBAP: protocol id is not 0 or the length is out of range"], ok=False,
                                 decoder=self.name)
                item["_resync"] = True
                out.append(item)
                continue
            if len(self.buf) < 6 + length:
                break
            adu = bytes(self.buf[:6 + length])
            del self.buf[:6 + length]
            unit, pdu = adu[6], adu[7:]
            # benchkit's describe() reads an RTU frame; give it one with a dummy CRC.
            frame = describe(bytes([unit]) + pdu + b"\0\0")
            frame["bytes"] = adu.hex(" ")
            item = frame_item(frame, self.matcher, tid, self.name, prefix=f"tid {tid} ")
            item["fields"]["transaction"] = tid
            out.append(item)
        for item in out:
            item.pop("_resync", None)
        return out
