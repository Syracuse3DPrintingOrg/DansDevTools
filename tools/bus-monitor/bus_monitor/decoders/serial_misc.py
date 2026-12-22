"""Smaller line protocols: SDI-12 and DMX512, and raw CAN frames.

SDI-12 runs at 1200 baud 7E1 on one wire. A data recorder sends a command
such as `0M!` and the sensor replies with a line ending CR LF. The C variants
(aMC!, aCC!, aRC0!) make the following data replies carry a three-character
CRC, which is checked here.

DMX512 sends a break, then a start code and up to 512 channel bytes. A USB
serial adapter does not report the break, so a live port is cut into frames
at quiet gaps, which is only right when the controller leaves a gap between
frames longer than the adapter's latency. Captures that keep frames apart
(one per line of hex, or a logic analyzer export) decode exactly.
"""

from __future__ import annotations

import re

from .base import LineDecoder, StreamDecoder, make_item

# CAN error frame classes, from linux/can/error.h
CAN_ERR = {0x1: "TX timeout", 0x2: "lost arbitration", 0x4: "controller problem", 0x8: "protocol violation",
           0x10: "transceiver status", 0x20: "no ACK on transmission", 0x40: "bus off", 0x80: "bus error",
           0x100: "controller restarted"}


def can_error_text(can_id: int) -> str:
    parts = [t for bit, t in CAN_ERR.items() if can_id & bit]
    return "CAN error frame: " + (", ".join(parts) or "unspecified")


class CanRawDecoder:
    name = "can-raw"

    def feed_can(self, msg: dict) -> list[dict]:
        data = bytes(msg["data"])
        ident = f"{msg['id']:08X}" if msg.get("ext") else f"{msg['id']:03X}"
        fields = {"id": ident, "dlc": len(data)}
        if msg.get("fd"):
            fields["fd"] = True
        if msg.get("rtr"):
            fields["rtr"] = True
        return [make_item(f"{ident} [{len(data)}] {data.hex(' ')}", data, fields, [], decoder=self.name)]


# SDI-12 -------------------------------------------------------------------

SDI_COMMANDS = {"": "Acknowledge active", "I": "Send identification", "M": "Start measurement",
                "MC": "Start measurement with CRC", "C": "Start concurrent measurement",
                "CC": "Start concurrent measurement with CRC", "D": "Send data", "R": "Continuous measurement",
                "RC": "Continuous measurement with CRC", "V": "Start verification", "A": "Change address",
                "X": "Extended command", "H": "High volume measurement"}
COMMAND = re.compile(r"^([0-9A-Za-z?])([A-Z]*)(\d?)(.*)!$")


def crc16_arc(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def sdi12_crc_chars(data: bytes) -> str:
    crc = crc16_arc(data)
    return "".join(chr(0x40 | (crc >> shift & 0x3F)) for shift in (12, 6, 0))


class Sdi12Decoder(LineDecoder):
    name = "sdi12"

    def __init__(self) -> None:
        super().__init__(limit=200, encoding="ascii")
        self.crc_mode: dict[str, bool] = {}
        self.last: dict[str, str] = {}

    def lines(self, data: bytes) -> list[bytes]:
        # A command ends with "!" and no line ending; a reply ends with CR LF.
        self.buf += bytes(b & 0x7F for b in data)
        out = []
        while True:
            bang, nl = self.buf.find(b"!"), self.buf.find(b"\n")
            ends = [i for i in (bang, nl) if i >= 0]
            if not ends:
                break
            i = min(ends)
            out.append(bytes(self.buf[:i + 1]).strip(b"\r\n"))
            del self.buf[:i + 1]
        if len(self.buf) > self.limit:
            out.append(bytes(self.buf))
            self.buf.clear()
        return [o for o in out if o]

    def line_item(self, line: bytes) -> dict:
        text = line.decode("ascii", errors="replace").rstrip("\r")
        m = COMMAND.match(text)
        if m:
            addr, cmd, digit, rest = m.groups()
            name = SDI_COMMANDS.get(cmd, f"command {cmd}")
            if addr == "?":
                name = "Address query"
            self.last[addr] = cmd
            if cmd in ("M", "C", "R", "MC", "CC", "RC"):
                self.crc_mode[addr] = cmd.endswith("C") and cmd != "C"
            fields = {"role": "command", "address": addr, "command": cmd + digit, "name": name}
            return make_item(f"to {addr}: {text} {name}", line, fields, [], decoder=self.name)
        addr = text[:1]
        body = text[1:]
        fields: dict = {"role": "reply", "address": addr}
        faults: list[str] = []
        last = self.last.get(addr, "")
        if last == "I" and len(body) >= 19:
            fields.update({"sdi12_version": f"{body[0]}.{body[1]}", "vendor": body[2:10].strip(),
                           "model": body[10:16].strip(), "firmware": body[16:19], "serial": body[19:].strip()})
            return make_item(f"from {addr}: {fields['vendor']} {fields['model']}", line, fields, faults,
                             decoder=self.name)
        if last in ("M", "MC", "V", "C", "CC") and re.fullmatch(r"\d{4,5}", body):
            fields.update({"seconds": int(body[:3]), "values": int(body[3:])})
            return make_item(f"from {addr}: {fields['values']} values ready in {fields['seconds']} s", line, fields,
                             faults, decoder=self.name)
        values_text = body
        if self.crc_mode.get(addr) and len(body) >= 3 and last.startswith(("D", "R")):
            given, values_text = body[-3:], body[:-3]
            want = sdi12_crc_chars((addr + values_text).encode())
            fields["crc"] = given
            if given != want:
                faults.append(f"SDI-12 CRC: reply says {given}, bytes give {want}")
        values = [float(v) for v in re.findall(r"[+-]\d+(?:\.\d+)?", values_text)]
        if values:
            fields["values"] = values
            return make_item(f"from {addr}: {' '.join(f'{v:g}' for v in values)}", line, fields, faults,
                             ok=not faults, decoder=self.name)
        return make_item(f"from {addr}: {body or 'acknowledged'}", line, fields, faults, ok=not faults,
                         decoder=self.name)


# DMX512 -------------------------------------------------------------------

START_CODES = {0x00: "Dimmer data", 0x17: "Text packet", 0x55: "Test packet", 0x91: "Manufacturer id",
               0xCC: "RDM", 0xCF: "System information"}


def decode_dmx(frame: bytes) -> dict:
    """One DMX512 packet: the bytes after the break and mark-after-break."""
    faults: list[str] = []
    if not frame:
        return make_item("empty DMX packet", frame, {}, ["DMX: no start code"], ok=False, decoder="dmx")
    start = frame[0]
    slots = frame[1:]
    fields: dict = {"start_code": f"{start:02X}", "start_name": START_CODES.get(start, "Alternate start code"),
                    "slots": len(slots)}
    if len(slots) > 512:
        faults.append(f"DMX: {len(slots)} slots, more than 512 (two packets run together, or no break seen)")
    if start == 0xCC:
        # RDM: sub start code, length, destination and source UIDs, ..., 16-bit sum.
        if len(frame) >= 26 and frame[1] == 0x01:
            length = frame[2]
            if len(frame) >= length + 2:
                want = sum(frame[:length]) & 0xFFFF
                got = frame[length] << 8 | frame[length + 1]
                fields.update({"rdm_length": length, "destination": frame[3:9].hex(":"), "source": frame[9:15].hex(":"),
                               "command_class": f"{frame[20]:02X}", "pid": f"{frame[21] << 8 | frame[22]:04X}"})
                if want != got:
                    faults.append(f"RDM checksum: packet says {got:04X}, bytes give {want:04X}")
            else:
                faults.append("RDM: packet shorter than its length byte says")
        else:
            faults.append("RDM: packet too short or wrong sub start code")
        return make_item(f"RDM {fields.get('pid', '')}", frame, fields, faults, ok=not faults, decoder="dmx")
    lit = [i + 1 for i, v in enumerate(slots[:512]) if v]
    fields["channels"] = {str(i + 1): v for i, v in enumerate(slots[:512]) if v}
    summary = f"{fields['start_name']}, {len(slots)} channels, {len(lit)} non-zero"
    if lit:
        summary += ": " + " ".join(f"{c}={slots[c - 1]}" for c in lit[:8]) + (" ..." if len(lit) > 8 else "")
    return make_item(summary, frame, fields, faults, ok=not faults, decoder="dmx")


class DmxDecoder(StreamDecoder):
    """Frames cut at quiet gaps (see the module note on breaks and USB adapters)."""

    name = "dmx"

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[dict]:
        self.buf += data
        if len(self.buf) > 1024:
            frame = bytes(self.buf)
            self.buf.clear()
            return [decode_dmx(frame)]
        return []

    def idle(self) -> list[dict]:
        if not self.buf:
            return []
        frame = bytes(self.buf)
        self.buf.clear()
        return [decode_dmx(frame)]
