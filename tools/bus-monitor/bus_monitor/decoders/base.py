"""What every decoder hands back, and the simplest decoders: raw bytes and text lines.

A decoded item is a dict:

    {"summary": "one line for the live view",
     "bytes": "01 03 00 00",          # the bytes it came from, as hex
     "fields": {"name": value},       # what was read out of it
     "units": {"name": "V"},          # optional, for fields that have one
     "faults": ["text", ...],         # anything wrong: bad checksum, a fault code
     "ok": True}                      # False when the frame itself is damaged

The manager adds "time" and "source". Stream decoders take bytes with
feed() and are told about a quiet gap on the line with idle(); CAN decoders
take one frame at a time with feed_can().
"""

from __future__ import annotations

from benchkit.codec import hexdump

MAX_ITEM_BYTES = 1024


def make_item(summary: str, data: bytes = b"", fields: dict | None = None, faults: list[str] | None = None,
              ok: bool | None = None, units: dict | None = None, decoder: str = "") -> dict:
    faults = [str(f)[:300] for f in (faults or [])]
    item = {"summary": summary[:300], "bytes": hexdump(bytes(data), MAX_ITEM_BYTES), "fields": fields or {},
            "faults": faults, "ok": (not faults) if ok is None else bool(ok)}
    if units:
        item["units"] = units
    if decoder:
        item["decoder"] = decoder
    return item


class StreamDecoder:
    """Base for decoders that read a byte stream (serial, TCP, UDP, a capture file)."""

    name = "stream"

    def feed(self, data: bytes) -> list[dict]:
        raise NotImplementedError

    def idle(self) -> list[dict]:
        """The line has been quiet for a while. Decoders that frame on silence finish a frame here."""
        return []


class RawDecoder(StreamDecoder):
    """Bytes as they come, cut into one item per burst (a quiet gap ends it) or every `chunk` bytes."""

    name = "raw"

    def __init__(self, chunk: int = 64) -> None:
        self.chunk = max(1, min(chunk, MAX_ITEM_BYTES))
        self.buf = bytearray()

    def _item(self, data: bytes) -> dict:
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in data)
        return make_item(f"{len(data)} bytes  {text[:48]}", data, decoder=self.name)

    def feed(self, data: bytes) -> list[dict]:
        self.buf += data
        out = []
        while len(self.buf) >= self.chunk:
            out.append(self._item(bytes(self.buf[:self.chunk])))
            del self.buf[:self.chunk]
        return out

    def idle(self) -> list[dict]:
        if not self.buf:
            return []
        data = bytes(self.buf)
        self.buf.clear()
        return [self._item(data)]


class LineDecoder(StreamDecoder):
    """Text, one item per line. Lines end at LF or CR; a line that never ends is cut at `limit`."""

    name = "lines"

    def __init__(self, limit: int = 512, encoding: str = "utf-8") -> None:
        self.buf = bytearray()
        self.limit = limit
        self.encoding = encoding

    def lines(self, data: bytes) -> list[bytes]:
        self.buf += data
        out = []
        while True:
            cut = [i for i in (self.buf.find(b"\n"), self.buf.find(b"\r")) if i >= 0]
            if not cut:
                break
            i = min(cut)
            line = bytes(self.buf[:i])
            del self.buf[:i + 1]
            if line:
                out.append(line)
        while len(self.buf) > self.limit:
            out.append(bytes(self.buf[:self.limit]))
            del self.buf[:self.limit]
        return out

    def line_item(self, line: bytes) -> dict:
        text = line.decode(self.encoding, errors="replace")
        faults = ["bytes that are not text"] if "\ufffd" in text else []
        return make_item(text[:200], line, {"text": text[:1000]}, faults, ok=True, decoder=self.name)

    def feed(self, data: bytes) -> list[dict]:
        return [self.line_item(line) for line in self.lines(data)]
