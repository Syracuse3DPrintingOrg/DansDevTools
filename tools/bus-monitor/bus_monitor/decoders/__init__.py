"""The decoders a source can use, by id, and how to build one.

Byte streams (serial, TCP, UDP, capture files): raw, lines, modbus-rtu, mbap,
nmea, sdi12, dmx, vedirect (when benchkit has its parser) and custom:<id>.
CAN frames: can-raw, j1939, obd2, canopen.
"""

from __future__ import annotations

from .base import LineDecoder, RawDecoder, make_item
from .canopen import CanopenDecoder
from .custom import CustomDecoder
from .j1939 import J1939Decoder
from .modbus import MbapDecoder, RtuSniffDecoder
from .nmea import NmeaDecoder
from .obd import ObdDecoder
from .serial_misc import CanRawDecoder, DmxDecoder, Sdi12Decoder

try:  # Written alongside this tool; used only if this copy of benchkit has it.
    from benchkit.vedirect import VeDirectParser
except ImportError:  # pragma: no cover - depends on the benchkit copy
    VeDirectParser = None

STREAM = {
    "raw": "Raw bytes (hex)",
    "lines": "Text lines",
    "modbus-rtu": "Modbus RTU (sniff)",
    "mbap": "Modbus TCP (MBAP)",
    "nmea": "NMEA 0183",
    "sdi12": "SDI-12",
    "dmx": "DMX512",
}
if VeDirectParser is not None:
    STREAM["vedirect"] = "Victron VE.Direct"
CAN = {"can-raw": "Raw CAN frames", "j1939": "SAE J1939", "obd2": "OBD-II", "canopen": "CANopen"}


class VeDirectDecoder:
    """Victron VE.Direct text blocks through benchkit's parser, one item per block."""

    name = "vedirect"

    def __init__(self) -> None:
        self.parser = VeDirectParser()

    def feed(self, data: bytes) -> list[dict]:
        out = []
        for block in self.parser.feed(data):
            raw = block.get("fields", {})
            text = "".join(f"\r\n{k}\t{v}" for k, v in raw.items()).encode("latin-1", errors="replace")
            faults = list(block.get("faults", []))
            fields: dict = {}
            units: dict = {}
            if block.get("ok"):
                for key, d in block.get("decoded", {}).items():
                    fields[key] = d.get("text", d.get("value")) if "unit" not in d else d.get("value")
                    if d.get("unit"):
                        units[key] = d["unit"]
            else:
                fields = dict(raw)
                faults.insert(0, "VE.Direct checksum: the block does not add up to zero")
            shown = ", ".join(f"{k} {v}{units.get(k, '')}" for k, v in list(fields.items())[:6])
            out.append(make_item(f"VE.Direct: {shown}", text, fields, faults, ok=bool(block.get("ok")), units=units,
                                 decoder=self.name))
        return out

    def idle(self) -> list[dict]:
        return []


def stream_ids(frames: dict) -> dict[str, str]:
    out = dict(STREAM)
    for fid, d in frames.items():
        out[f"custom:{fid}"] = f"Frame definition: {d['title']}"
    return out


def build_stream(decoder: str, maps: dict | None = None, unit_maps: dict | None = None,
                 frames: dict | None = None):
    maps, frames = maps or {}, frames or {}
    if decoder == "raw":
        return RawDecoder()
    if decoder == "lines":
        return LineDecoder()
    if decoder == "modbus-rtu":
        return RtuSniffDecoder(maps, unit_maps or {})
    if decoder == "mbap":
        return MbapDecoder(maps, unit_maps or {})
    if decoder == "nmea":
        return NmeaDecoder()
    if decoder == "sdi12":
        return Sdi12Decoder()
    if decoder == "dmx":
        return DmxDecoder()
    if decoder == "vedirect" and VeDirectParser is not None:
        return VeDirectDecoder()
    if decoder.startswith("custom:") and decoder[7:] in frames:
        return CustomDecoder(frames[decoder[7:]])
    raise ValueError(f"no decoder {decoder!r}")


def build_can(decoder: str):
    return {"can-raw": CanRawDecoder, "j1939": J1939Decoder, "obd2": ObdDecoder, "canopen": CanopenDecoder}[decoder]()
