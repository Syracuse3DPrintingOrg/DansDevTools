"""Register values and checksums.

Modbus registers are 16 bits, big-endian inside the register. Which register
carries the high word of a wider value is the vendor's choice: `big` puts the
high word at the lower address (the common choice), `little` the low word.
"""

from __future__ import annotations

import math
import struct

WORDS = {"u16": 1, "s16": 1, "u32": 2, "s32": 2, "f32": 2, "u48": 3, "s48": 3, "u64": 4, "s64": 4, "f64": 4}
TYPES = tuple(WORDS)
ORDERS = ("big", "little")


class CodecError(ValueError):
    pass


def _bits(kind: str) -> int:
    return WORDS[kind] * 16


def decode(words: list[int], kind: str = "u16", order: str = "big") -> int | float:
    """Turn registers into a value. words must be exactly as many as the type needs."""
    if kind not in WORDS:
        raise CodecError(f"unknown type {kind}")
    if order not in ORDERS:
        raise CodecError("word order is big or little")
    if len(words) != WORDS[kind] or any(not 0 <= w <= 0xFFFF for w in words):
        raise CodecError(f"a {kind} is {WORDS[kind]} registers of 0 to 65535")
    seq = list(words) if order == "big" else list(reversed(words))
    raw = b"".join(w.to_bytes(2, "big") for w in seq)
    if kind == "f32":
        return struct.unpack(">f", raw)[0]
    if kind == "f64":
        return struct.unpack(">d", raw)[0]
    return int.from_bytes(raw, "big", signed=kind.startswith("s"))


def encode(value: int | float, kind: str = "u16", order: str = "big") -> list[int]:
    """Turn a value into registers. Raises on a value the type cannot hold, rather than masking it."""
    if kind not in WORDS:
        raise CodecError(f"unknown type {kind}")
    if order not in ORDERS:
        raise CodecError("word order is big or little")
    if kind in ("f32", "f64"):
        if not math.isfinite(float(value)):
            raise CodecError(f"{value!r} is not a finite number")
        try:
            raw = struct.pack(">f" if kind == "f32" else ">d", float(value))
        except OverflowError as err:
            raise CodecError(f"{value!r} does not fit a {kind}") from err
    else:
        if isinstance(value, float):
            if not value.is_integer():
                raise CodecError(f"{value!r} is not a whole number")
            value = int(value)
        bits = _bits(kind)
        lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if kind.startswith("s") else (0, (1 << bits) - 1)
        if not lo <= value <= hi:
            raise CodecError(f"{value} does not fit a {kind} ({lo} to {hi})")
        raw = int(value).to_bytes(bits // 8, "big", signed=kind.startswith("s"))
    words = [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]
    return words if order == "big" else list(reversed(words))


# Checksums ------------------------------------------------------------------

def crc16_modbus(data: bytes) -> int:
    """CRC-16/MODBUS (poly 0xA001 reflected, init 0xFFFF). Sent low byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, not reflected)."""
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def crc8(data: bytes, poly: int = 0x07, init: int = 0x00, xor_out: int = 0x00) -> int:
    """CRC-8, not reflected. poly 0x07 init 0 is CRC-8/SMBUS; Balboa spa packs use init and xor_out 0x02."""
    crc = init
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ xor_out


def sum8(data: bytes) -> int:
    return sum(data) & 0xFF


def xor8(data: bytes) -> int:
    out = 0
    for byte in data:
        out ^= byte
    return out


def lrc(data: bytes) -> int:
    """Modbus ASCII LRC: the two's complement of the byte sum."""
    return (-sum(data)) & 0xFF


CHECKSUMS = {
    "none": (0, None),
    "sum8": (1, sum8),
    "xor8": (1, xor8),
    "lrc": (1, lrc),
    "crc8": (1, crc8),
    "crc16-modbus": (2, crc16_modbus),
    "crc16-ccitt": (2, crc16_ccitt),
}


def hexdump(data: bytes, limit: int = 4096) -> str:
    text = data[:limit].hex(" ")
    return text + (" ..." if len(data) > limit else "")


def parse_hex(text: str, limit: int = 1024) -> bytes:
    """Bytes from text such as '01 03 00 00 00 0A' or '0x01,0x03'. Raises CodecError on anything else."""
    cleaned = text.replace("0x", " ").replace("0X", " ").replace(",", " ").replace(":", " ")
    try:
        data = bytes.fromhex("".join(cleaned.split()))
    except ValueError as err:
        raise CodecError("bytes are pairs of hex digits, for example 01 03 00 00") from err
    if len(data) > limit:
        raise CodecError(f"at most {limit} bytes")
    return data
