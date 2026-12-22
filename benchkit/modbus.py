"""Modbus words: function names, exception texts, and RTU frames read off a bus without joining it.

Standard library only. The tools talk to devices through pymodbus; this is
for naming what they see and for decoding a bus another master is driving.
"""

from __future__ import annotations

from .codec import crc16_modbus

FUNCTIONS = {
    1: "Read coils", 2: "Read discrete inputs", 3: "Read holding registers", 4: "Read input registers",
    5: "Write single coil", 6: "Write single register", 7: "Read exception status", 8: "Diagnostics",
    11: "Get comm event counter", 12: "Get comm event log", 15: "Write multiple coils",
    16: "Write multiple registers", 17: "Report server ID", 20: "Read file record", 21: "Write file record",
    22: "Mask write register", 23: "Read/write multiple registers", 24: "Read FIFO queue",
    43: "Encapsulated interface (device identification)",
}
WRITES = {5, 6, 15, 16, 21, 22, 23}

EXCEPTIONS = {
    1: ("Illegal function", "The device does not support this function code."),
    2: ("Illegal data address", "That register or coil does not exist on this device. The device is there and answering."),
    3: ("Illegal data value", "The value or count is not allowed for that register."),
    4: ("Server device failure", "The device failed while handling the request. On a gateway, the device behind it may be absent."),
    5: ("Acknowledge", "Accepted; the device needs more time. Poll again later."),
    6: ("Server device busy", "The device is busy. Retry after a pause."),
    8: ("Memory parity error", "The device found a parity error in its own memory."),
    10: ("Gateway path unavailable", "The gateway has no path to that unit id. Check the gateway's configuration."),
    11: ("Gateway target failed to respond", "The gateway passed the request on and nothing answered: wrong unit id, baud or wiring behind the gateway."),
}


def exception_text(code: int) -> str:
    name, why = EXCEPTIONS.get(code, (f"Exception {code}", "Not a standard Modbus exception code."))
    return f"{name}: {why}"


def _expected_length(buf: bytes, is_response: bool | None) -> list[int]:
    """Plausible frame lengths (with CRC) for the bytes at the start of buf. Several when it is ambiguous."""
    if len(buf) < 2:
        return []
    fc = buf[1]
    if fc & 0x80:
        return [5]
    out = []
    if fc in (1, 2, 3, 4):
        out.append(8)  # request: unit, fc, addr(2), count(2), crc(2)
        if len(buf) >= 3:
            out.append(5 + buf[2])  # response: unit, fc, bytecount, data, crc
    elif fc in (5, 6):
        out.append(8)
    elif fc in (15, 16):
        out.append(8)  # response
        if len(buf) >= 7:
            out.append(9 + buf[6])  # request: unit, fc, addr, count, bytecount, data, crc
    elif fc == 23:
        if len(buf) >= 11:
            out.append(13 + buf[10])
        if len(buf) >= 3:
            out.append(5 + buf[2])
    elif fc in (7,):
        out += [4, 5]
    elif fc == 17:
        out.append(4)
        if len(buf) >= 3:
            out.append(5 + buf[2])
    elif fc == 43 and len(buf) >= 3:
        out.append(7)
    if is_response is True:
        out.reverse()
    return out


class RtuSplitter:
    """Cuts a stream of bytes from a Modbus RTU bus into frames by checking the CRC.

    Silence between frames is not visible through a USB adapter, so frames are
    found by trying each plausible length and keeping the one whose CRC is
    right. Bytes that fit no frame are reported as noise.
    """

    def __init__(self, limit: int = 512) -> None:
        self.buf = bytearray()
        self.limit = limit

    def feed(self, data: bytes) -> list[dict]:
        self.buf += data
        out = []
        while len(self.buf) >= 4:
            found = False
            for length in _expected_length(bytes(self.buf), None):
                if length > 256 or len(self.buf) < length:
                    continue
                frame = bytes(self.buf[:length])
                if crc16_modbus(frame[:-2]) == int.from_bytes(frame[-2:], "little"):
                    out.append(describe(frame))
                    del self.buf[:length]
                    found = True
                    break
            if found:
                continue
            waiting = [n for n in _expected_length(bytes(self.buf), None) if n <= 256 and len(self.buf) < n]
            if waiting and len(self.buf) < self.limit:
                break  # wait for the rest of a frame that could still be right
            out.append({"kind": "noise", "bytes": bytes(self.buf[:1]).hex(" "), "ok": False,
                        "summary": "byte that starts no valid frame"})
            del self.buf[:1]
        return out


def describe(frame: bytes) -> dict:
    """What a CRC-checked RTU frame is: unit, function and its fields."""
    unit, fc = frame[0], frame[1]
    body = frame[2:-2]
    item = {"kind": "frame", "unit": unit, "function": fc & 0x7F, "bytes": frame.hex(" "), "ok": True,
            "write": (fc & 0x7F) in WRITES}
    name = FUNCTIONS.get(fc & 0x7F, f"Function {fc & 0x7F}")
    if fc & 0x80:
        code = body[0] if body else 0
        item.update({"exception": code, "fault": exception_text(code),
                     "summary": f"unit {unit}: {name} refused, {EXCEPTIONS.get(code, ('exception ' + str(code),))[0]}"})
        return item
    if fc in (1, 2, 3, 4) and len(body) == 4:
        addr, count = int.from_bytes(body[:2], "big"), int.from_bytes(body[2:], "big")
        item.update({"role": "request", "address": addr, "count": count,
                     "summary": f"unit {unit}: {name} {count} from {addr}"})
    elif fc in (3, 4) and body and body[0] == len(body) - 1:
        regs = [int.from_bytes(body[1 + i:3 + i], "big") for i in range(0, body[0] - 1, 2)]
        item.update({"role": "response", "registers": regs,
                     "summary": f"unit {unit}: {len(regs)} registers {regs[:8]}{' ...' if len(regs) > 8 else ''}"})
    elif fc in (1, 2) and body and body[0] == len(body) - 1:
        bits = [(byte >> i) & 1 for byte in body[1:] for i in range(8)]
        item.update({"role": "response", "bits": bits, "summary": f"unit {unit}: {body[0]} bytes of bits"})
    elif fc in (5, 6) and len(body) == 4:
        addr, value = int.from_bytes(body[:2], "big"), int.from_bytes(body[2:], "big")
        item.update({"address": addr, "value": value, "summary": f"unit {unit}: {name} {addr} = {value}"})
    elif fc in (15, 16) and len(body) == 4:
        addr, count = int.from_bytes(body[:2], "big"), int.from_bytes(body[2:], "big")
        item.update({"role": "response", "address": addr, "count": count,
                     "summary": f"unit {unit}: wrote {count} from {addr}"})
    elif fc in (15, 16) and len(body) >= 5:
        addr, count = int.from_bytes(body[:2], "big"), int.from_bytes(body[2:4], "big")
        item.update({"role": "request", "address": addr, "count": count,
                     "summary": f"unit {unit}: {name} {count} from {addr}"})
    else:
        item["summary"] = f"unit {unit}: {name}, {len(body)} bytes"
    return item


def rtu_request(unit: int, fc: int, address: int, count_or_value: int) -> bytes:
    """A read (1 to 4) or single write (5, 6) request with its CRC."""
    if not 0 <= unit <= 247 or fc not in (1, 2, 3, 4, 5, 6) or not 0 <= address <= 0xFFFF \
            or not 0 <= count_or_value <= 0xFFFF:
        raise ValueError("unit 0 to 247, function 1 to 6, address and value 0 to 65535")
    body = bytes([unit, fc]) + address.to_bytes(2, "big") + count_or_value.to_bytes(2, "big")
    return body + crc16_modbus(body).to_bytes(2, "little")
