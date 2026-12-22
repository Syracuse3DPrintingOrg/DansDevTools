"""Capture replay: a file sent from the page, run through a decoder, results in the log.

Formats:
- binary: the bytes as they came off the wire (a raw capture from this tool, or any other).
- hex: one frame or burst per line, as hex. Each line ends a burst, so DMX and raw
  frames come out one per line.
- candump: Linux can-utils output, `candump -L` (`(1700000000.123456) can0 18FECA00#04FF6E00`)
  or the default columns (`can0  18FECA00   [8]  04 FF 6E 00 03 01 FF FF`). For the CAN decoders.
"""

from __future__ import annotations

import re

from benchkit.codec import CodecError, parse_hex

from ..decoders import build_can, build_stream
from ..decoders.base import make_item

MAX_BYTES = 8 << 20
MAX_ITEMS = 100_000
FORMATS = ("binary", "hex", "candump")
LOG_LINE = re.compile(r"^\((\d+\.\d+)\)\s+\S+\s+([0-9A-Fa-f]{1,8})#(#[0-9A-Fa-f])?([0-9A-Fa-f]*)$")
COL_LINE = re.compile(r"^\s*\S+\s+([0-9A-Fa-f]{1,8})\s+\[(\d+)\]\s*((?:[0-9A-Fa-f]{2}\s*)*)$")


def can_lines(text: str):
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = LOG_LINE.match(line)
        if m:
            ident, fd, data = m.group(2), m.group(3), m.group(4)
            yield n, {"id": int(ident, 16), "ext": len(ident) > 3, "data": bytes.fromhex(data), "fd": bool(fd),
                      "ts": float(m.group(1))}
            continue
        m = COL_LINE.match(line)
        if m:
            ident = m.group(1)
            yield n, {"id": int(ident, 16), "ext": len(ident) > 3, "data": bytes.fromhex("".join(m.group(3).split()))}
            continue
        yield n, None


def run(data: bytes, decoder: str, fmt: str, emit, maps=None, unit_maps=None, frames=None) -> dict:
    """Decode a capture. emit(item) is called for each item. Returns counts."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"a capture is at most {MAX_BYTES >> 20} MB")
    if fmt not in FORMATS:
        raise ValueError(f"format is one of {', '.join(FORMATS)}")
    counts = {"items": 0, "faults": 0, "skipped_lines": 0}

    def out(items):
        for item in items:
            if counts["items"] >= MAX_ITEMS:
                return
            counts["items"] += 1
            counts["faults"] += bool(item["faults"])
            emit(item)

    if fmt == "candump":
        dec = build_can(decoder)
        for n, msg in can_lines(data.decode("ascii", errors="replace")):
            if msg is None:
                counts["skipped_lines"] += 1
                if counts["skipped_lines"] <= 5:
                    out([make_item(f"line {n} is not a candump line", b"", {"line": n}, [], ok=False,
                                   decoder="replay")])
                continue
            out(dec.feed_can(msg))
        return counts
    dec = build_stream(decoder, maps, unit_maps, frames)
    if fmt == "hex":
        for n, line in enumerate(data.decode("ascii", errors="replace").splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                chunk = parse_hex(line, limit=4096)
            except CodecError:
                counts["skipped_lines"] += 1
                continue
            out(dec.feed(chunk))
            out(dec.idle())
        return counts
    for i in range(0, len(data), 4096):
        out(dec.feed(data[i:i + 4096]))
    out(dec.idle())
    return counts
