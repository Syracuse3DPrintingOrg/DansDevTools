"""OBD-II over CAN (ISO 15765-4): requests and replies, with common mode 01 PIDs and trouble codes.

Requests go to 7DF (every module) or 7E0 to 7E7; replies come from 7E8 to
7EF. With 29-bit ids, 18DB33F1 asks every module and 18DAF1xx are replies.
Each frame starts with an ISO-TP byte: 0x0N a single frame of N bytes, 0x1N
the first frame of a long reply, 0x2N the next ones, 0x3N flow control.

Listening shows what a scan tool asks and what the car answers. Asking the
car yourself sends frames, so it needs writes on (the Writes section).
"""

from __future__ import annotations

from .base import make_item

# pid: (name, unit, function of the data bytes)
PIDS = {
    0x04: ("engine_load", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x05: ("coolant_temp", "°C", lambda d: d[0] - 40),
    0x0B: ("intake_pressure", "kPa", lambda d: d[0]),
    0x0C: ("engine_speed", "rpm", lambda d: (d[0] * 256 + d[1]) / 4),
    0x0D: ("vehicle_speed", "km/h", lambda d: d[0]),
    0x0F: ("intake_temp", "°C", lambda d: d[0] - 40),
    0x10: ("maf", "g/s", lambda d: (d[0] * 256 + d[1]) / 100),
    0x11: ("throttle", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x1F: ("run_time", "s", lambda d: d[0] * 256 + d[1]),
    0x2F: ("fuel_level", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x33: ("barometric_pressure", "kPa", lambda d: d[0]),
    0x42: ("module_voltage", "V", lambda d: (d[0] * 256 + d[1]) / 1000),
    0x46: ("ambient_temp", "°C", lambda d: d[0] - 40),
    0x5C: ("oil_temp", "°C", lambda d: d[0] - 40),
}
PID_LENGTH = {0x0C: 2, 0x10: 2, 0x1F: 2, 0x42: 2}

MODES = {1: "Current data", 2: "Freeze frame", 3: "Stored trouble codes", 4: "Clear trouble codes",
         7: "Pending trouble codes", 9: "Vehicle information", 10: "Permanent trouble codes"}

NRC = {0x10: "General reject", 0x11: "Service not supported", 0x12: "Sub-function not supported",
       0x13: "Incorrect message length or format", 0x22: "Conditions not correct",
       0x31: "Request out of range", 0x33: "Security access denied", 0x78: "Response pending"}


def dtc(a: int, b: int) -> str:
    """Two bytes to a code such as P0133: the top two bits pick P, C, B or U."""
    return f"{'PCBU'[a >> 6]}{(a >> 4) & 3}{a & 0xF:X}{b:02X}"


def is_request_id(can_id: int, ext: bool) -> bool:
    if ext:
        return (can_id & 0x1FFF0000) == 0x18DB0000 or (can_id & 0x1FFF00FF) == 0x18DA00F1
    return can_id == 0x7DF or 0x7E0 <= can_id <= 0x7E7


def is_reply_id(can_id: int, ext: bool) -> bool:
    if ext:
        return (can_id & 0x1FFFFF00) == 0x18DAF100
    return 0x7E8 <= can_id <= 0x7EF


def decode_payload(payload: bytes, request: bool) -> tuple[str, dict, dict, list[str]]:
    """summary, fields, units and faults for one OBD message (the ISO-TP payload, mode first)."""
    if not payload:
        return "empty OBD message", {}, {}, []
    mode = payload[0]
    fields: dict = {}
    units: dict = {}
    faults: list[str] = []
    if request:
        fields["mode"] = mode
        name = MODES.get(mode, f"mode {mode:02X}")
        if mode in (1, 2) and len(payload) > 1:
            fields["pids"] = [f"{p:02X}" for p in payload[1:]]
            return f"request {name} PID {' '.join(fields['pids'])}", fields, units, faults
        return f"request {name}", fields, units, faults
    if mode == 0x7F and len(payload) >= 3:
        code = payload[2]
        text = NRC.get(code, f"code {code:02X}")
        fields.update({"refused_mode": payload[1], "nrc": code, "nrc_text": text})
        if code != 0x78:
            faults.append(f"Module refused mode {payload[1]:02X}: {text}")
        return f"refused mode {payload[1]:02X}: {text}", fields, units, faults
    service = mode - 0x40
    fields["mode"] = service
    if service == 1:
        i = 1
        shown = []
        while i < len(payload):
            pid = payload[i]
            if pid == 0x01 and i + 1 < len(payload):
                a = payload[i + 1]
                fields["mil"] = "on" if a & 0x80 else "off"
                fields["dtc_count"] = a & 0x7F
                if a & 0x80:
                    faults.append(f"Check engine lamp on, {a & 0x7F} stored codes")
                shown.append(f"MIL {fields['mil']}, {a & 0x7F} codes")
                i += 5
                continue
            if pid in (0x00, 0x20, 0x40, 0x60, 0x80, 0xA0, 0xC0):
                bits = payload[i + 1:i + 5]
                supported = [pid + 1 + n for n in range(32) if len(bits) == 4 and bits[n // 8] >> (7 - n % 8) & 1]
                fields[f"supported_{pid:02X}"] = [f"{p:02X}" for p in supported]
                shown.append(f"{len(supported)} PIDs supported")
                i += 5
                continue
            if pid in PIDS:
                name, unit, fn = PIDS[pid]
                n = PID_LENGTH.get(pid, 1)
                data = payload[i + 1:i + 1 + n]
                if len(data) == n:
                    fields[name] = fn(data)
                    units[name] = unit
                    shown.append(f"{name} {fields[name]} {unit}")
                i += 1 + n
                continue
            fields[f"pid_{pid:02X}"] = payload[i + 1:].hex(" ")
            shown.append(f"PID {pid:02X}")
            break
        return "current data: " + ", ".join(shown), fields, units, faults
    if service in (3, 7, 10):
        body = payload[1:]
        if len(body) % 2 == 1:  # CAN replies carry a count byte first
            fields["count"] = body[0]
            body = body[1:]
        codes = [dtc(body[i], body[i + 1]) for i in range(0, len(body) - 1, 2) if body[i] or body[i + 1]]
        fields["codes"] = codes
        label = {3: "stored", 7: "pending", 10: "permanent"}[service]
        faults += [f"Trouble code {c} ({label})" for c in codes]
        return f"{label} trouble codes: {', '.join(codes) or 'none'}", fields, units, faults
    if service == 4:
        return "trouble codes cleared", fields, units, faults
    if service == 9 and len(payload) >= 2:
        fields["info"] = payload[1]
        if payload[1] == 0x02 and len(payload) > 3:
            fields["vin"] = payload[3:].decode("ascii", errors="replace").strip("\x00")
            return f"VIN {fields['vin']}", fields, units, faults
        return f"vehicle information {payload[1]:02X}", fields, units, faults
    return f"reply to mode {service:02X}, {len(payload)} bytes", fields, units, faults


class ObdDecoder:
    name = "obd2"

    def __init__(self) -> None:
        self.long: dict[int, dict] = {}

    def feed_can(self, msg: dict) -> list[dict]:
        data = bytes(msg["data"])
        can_id, ext = msg["id"], bool(msg.get("ext"))
        request, reply = is_request_id(can_id, ext), is_reply_id(can_id, ext)
        head = {"id": f"{can_id:08X}" if ext else f"{can_id:03X}"}
        if not (request or reply) or not data:
            return [make_item(f"{head['id']} [{len(data)}] not an OBD-II id", data, head, [], decoder=self.name)]
        kind = data[0] >> 4
        if kind == 0:
            payload = data[1:1 + (data[0] & 0xF)]
        elif kind == 1:
            size = (data[0] & 0xF) << 8 | data[1]
            self.long[can_id] = {"size": size, "data": bytearray(data[2:]), "next": 1}
            return []
        elif kind == 2:
            entry = self.long.get(can_id)
            if not entry:
                return [make_item(f"{head['id']} consecutive frame with no first frame", data, head,
                                  ["ISO-TP: consecutive frame with no first frame"], ok=False, decoder=self.name)]
            if (data[0] & 0xF) != entry["next"] & 0xF:
                del self.long[can_id]
                return [make_item(f"{head['id']} frame out of order", data, head,
                                  ["ISO-TP: consecutive frame out of sequence"], ok=False, decoder=self.name)]
            entry["data"] += data[1:]
            entry["next"] += 1
            if len(entry["data"]) < entry["size"]:
                return []
            payload = bytes(entry["data"][:entry["size"]])
            del self.long[can_id]
            data = payload
        else:
            return [make_item(f"{head['id']} flow control", data, head, [], decoder=self.name)]
        summary, fields, units, faults = decode_payload(payload, request)
        fields.update(head)
        if reply:
            fields["module"] = f"{(can_id & 0xFF) if ext else can_id - 0x7E8:X}"
        return [make_item(f"{head['id']} {summary}", data, fields, faults, ok=True, units=units, decoder=self.name)]


def request_frame(mode: int, pid: int | None, ext: bool = False) -> tuple[int, bytes]:
    """The id and 8 data bytes of a functional request (to every module). Used by the gated send."""
    if mode not in (1, 3, 7, 9, 10) or (pid is not None and not 0 <= pid <= 0xFF):
        raise ValueError("mode is 01, 03, 07, 09 or 0A, and a PID is 00 to FF")
    body = bytes([mode]) + (bytes([pid]) if pid is not None and mode in (1, 9) else b"")
    data = bytes([len(body)]) + body
    return (0x18DB33F1 if ext else 0x7DF), data + b"\x00" * (8 - len(data))
