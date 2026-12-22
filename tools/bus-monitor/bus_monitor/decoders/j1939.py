"""SAE J1939 on CAN: 29-bit identifiers, common parameter groups, and DM1 fault codes.

The identifier holds priority (3 bits), extended data page, data page, PDU
format (PF), PDU specific (PS) and source address. PF below 240 is PDU1: PS is
the destination and not part of the PGN. PF 240 and up is PDU2: broadcast,
and PS is the low byte of the PGN.

Messages longer than 8 bytes (a DM1 with more than one code) come through the
transport protocol, TP.CM then TP.DT; both broadcast (BAM) and connection mode
are put back together here by listening.
"""

from __future__ import annotations

from .base import make_item

PGNS = {
    0: "TSC1 Torque/speed control", 59392: "Acknowledgment", 59904: "Request", 60160: "TP.DT Transport data",
    60416: "TP.CM Transport connection", 60928: "Address claimed", 61440: "ERC1 Electronic retarder controller",
    61441: "EBC1 Brake controller", 61442: "ETC1 Transmission controller", 61443: "EEC2 Engine controller 2",
    61444: "EEC1 Engine controller 1", 65226: "DM1 Active diagnostic trouble codes",
    65227: "DM2 Previously active trouble codes", 65228: "DM3 Clear previously active codes",
    65248: "VD Vehicle distance", 65253: "HOURS Engine hours", 65257: "LFC Fuel consumption",
    65259: "CI Component identification", 65260: "VI Vehicle identification", 65262: "ET1 Engine temperature 1",
    65263: "EFL/P1 Engine fluid level and pressure", 65265: "CCVS Cruise control and vehicle speed",
    65266: "LFE Fuel economy", 65269: "AMB Ambient conditions", 65270: "IC1 Inlet and exhaust conditions",
    65271: "VEP1 Vehicle electrical power", 65272: "TRF1 Transmission fluids", 65276: "DD Dash display",
}

SPNS = {
    27: "EGR valve position", 84: "Wheel-based vehicle speed", 91: "Accelerator pedal position", 94: "Fuel delivery pressure",
    96: "Fuel level", 97: "Water in fuel", 98: "Engine oil level", 100: "Engine oil pressure",
    102: "Boost pressure", 105: "Intake manifold temperature", 108: "Barometric pressure",
    110: "Engine coolant temperature", 111: "Coolant level", 157: "Injector metering rail pressure",
    158: "Keyswitch battery potential", 168: "Battery potential", 171: "Ambient air temperature",
    172: "Air inlet temperature", 174: "Fuel temperature", 175: "Engine oil temperature", 190: "Engine speed",
    513: "Actual engine percent torque", 629: "Controller #1", 639: "J1939 network #1",
}

FMI = {
    0: "Data valid but above normal operating range, most severe level",
    1: "Data valid but below normal operating range, most severe level",
    2: "Data erratic, intermittent or incorrect",
    3: "Voltage above normal, or shorted to high source",
    4: "Voltage below normal, or shorted to low source",
    5: "Current below normal or open circuit",
    6: "Current above normal or grounded circuit",
    7: "Mechanical system not responding or out of adjustment",
    8: "Abnormal frequency or pulse width or period",
    9: "Abnormal update rate",
    10: "Abnormal rate of change",
    11: "Root cause not known",
    12: "Bad intelligent device or component",
    13: "Out of calibration",
    14: "Special instructions",
    15: "Data valid but above normal operating range, least severe level",
    16: "Data valid but above normal operating range, moderately severe level",
    17: "Data valid but below normal operating range, least severe level",
    18: "Data valid but below normal operating range, moderately severe level",
    19: "Received network data in error",
    20: "Data drifted high",
    21: "Data drifted low",
    22: "Reserved for SAE assignment",
    23: "Reserved for SAE assignment",
    24: "Reserved for SAE assignment",
    25: "Reserved for SAE assignment",
    26: "Reserved for SAE assignment",
    27: "Reserved for SAE assignment",
    28: "Reserved for SAE assignment",
    29: "Reserved for SAE assignment",
    30: "Reserved for SAE assignment",
    31: "Condition exists",
}

LAMP = {0: "off", 1: "on", 2: "error", 3: "not available"}


def split_id(can_id: int) -> dict:
    pf = (can_id >> 16) & 0xFF
    ps = (can_id >> 8) & 0xFF
    dp = (can_id >> 24) & 1
    edp = (can_id >> 25) & 1
    if pf < 240:
        pgn, da = (edp << 17) | (dp << 16) | (pf << 8), ps
    else:
        pgn, da = (edp << 17) | (dp << 16) | (pf << 8) | ps, 255
    return {"priority": (can_id >> 26) & 7, "pgn": pgn, "sa": can_id & 0xFF, "da": da, "pf": pf, "ps": ps}


def _u8(data: bytes, i: int, scale: float = 1, offset: float = 0) -> tuple[float | None, bool]:
    """(value, error). 0xFF is not available; 0xFE is the sender's error indicator."""
    if i >= len(data) or data[i] == 0xFF:
        return None, False
    if data[i] == 0xFE:
        return None, True
    return round(data[i] * scale + offset, 4), False


def _u16(data: bytes, i: int, scale: float = 1, offset: float = 0) -> tuple[float | None, bool]:
    if i + 1 >= len(data):
        return None, False
    raw = data[i] | data[i + 1] << 8
    if raw >= 0xFF00:
        return None, False
    if raw >= 0xFE00:
        return None, True
    return round(raw * scale + offset, 4), False


# name, reader, byte index (0-based), scale, offset, unit
SIGNALS = {
    61444: [("driver_demand_torque", _u8, 1, 1, -125, "%"), ("actual_torque", _u8, 2, 1, -125, "%"),
            ("engine_speed", _u16, 3, 0.125, 0, "rpm"), ("controlling_sa", _u8, 5, 1, 0, "")],
    65262: [("coolant_temp", _u8, 0, 1, -40, "°C"), ("fuel_temp", _u8, 1, 1, -40, "°C"),
            ("oil_temp", _u16, 2, 0.03125, -273, "°C"), ("intercooler_temp", _u8, 6, 1, -40, "°C")],
    65265: [("vehicle_speed", _u16, 1, 1 / 256, 0, "km/h")],
    65263: [("fuel_delivery_pressure", _u8, 0, 4, 0, "kPa"), ("oil_level", _u8, 2, 0.4, 0, "%"),
            ("oil_pressure", _u8, 3, 4, 0, "kPa"), ("coolant_level", _u8, 7, 0.4, 0, "%")],
    65271: [("battery_potential", _u16, 4, 0.05, 0, "V"), ("keyswitch_potential", _u16, 6, 0.05, 0, "V")],
    65269: [("barometric_pressure", _u8, 0, 0.5, 0, "kPa"), ("ambient_temp", _u16, 3, 0.03125, -273, "°C")],
    65276: [("fuel_level", _u8, 1, 0.4, 0, "%")],
}


def spn_text(spn: int) -> str:
    return SPNS.get(spn, f"SPN {spn}")


def decode_dm(data: bytes) -> tuple[dict, list[str]]:
    """DM1 or DM2: the four lamps and each code (SPN, FMI, occurrence count)."""
    fields: dict = {}
    faults: list[str] = []
    if len(data) < 2:
        return fields, ["DM message shorter than 2 bytes"]
    b0 = data[0]
    lamps = {"mil": LAMP[b0 >> 6 & 3], "red_stop": LAMP[b0 >> 4 & 3], "amber_warning": LAMP[b0 >> 2 & 3],
             "protect": LAMP[b0 & 3]}
    fields.update({f"lamp_{k}": v for k, v in lamps.items()})
    for k, v in lamps.items():
        if v == "on":
            faults.append(f"Lamp on: {k.replace('_', ' ')}")
    codes = []
    for i in range(2, len(data) - 3, 4):
        b = data[i:i + 4]
        spn = b[0] | b[1] << 8 | (b[2] & 0xE0) << 11
        fmi = b[2] & 0x1F
        oc = b[3] & 0x7F
        if spn == 0 and fmi == 0 and oc == 0:
            continue  # "no active codes" filler
        if spn == 0x7FFFF:
            continue  # not available filler
        codes.append({"spn": spn, "fmi": fmi, "oc": oc, "spn_name": spn_text(spn), "fmi_text": FMI[fmi]})
        faults.append(f"SPN {spn} ({spn_text(spn)}) FMI {fmi}: {FMI[fmi]}")
    fields["codes"] = codes
    return fields, faults


class J1939Decoder:
    name = "j1939"

    def __init__(self) -> None:
        self.sessions: dict[tuple[int, int], dict] = {}

    def _message(self, msg: dict, pgn: int, sa: int, da: int, data: bytes, head: dict) -> dict:
        name = PGNS.get(pgn, f"PGN {pgn}")
        fields: dict = {**head, "pgn_name": name}
        units: dict = {}
        faults: list[str] = []
        if pgn in (65226, 65227):
            f, faults = decode_dm(data)
            fields.update(f)
        for sig, reader, i, scale, offset, unit in SIGNALS.get(pgn, []):
            value, error = reader(data, i, scale, offset)
            if error:
                faults.append(f"{sig.replace('_', ' ')}: the sender reports a sensor error")
            elif value is not None:
                fields[sig] = value
                if unit:
                    units[sig] = unit
        shown = ", ".join(f"{k} {fields[k]}{units.get(k, '')}" for k in units)[:120]
        if pgn in (65226, 65227):
            shown = f"{len(fields['codes'])} codes" + (", lamps on" if any(f.startswith("Lamp") for f in faults) else "")
        summary = f"SA {sa:02X}{'' if da == 255 else f' to {da:02X}'} {name}" + (f": {shown}" if shown else "")
        return make_item(summary, data, fields, faults, ok=True, units=units, decoder=self.name)

    def _transport(self, msg: dict, pgn: int, sa: int, da: int, data: bytes, head: dict) -> list[dict]:
        key = (sa, da)
        if pgn == 60416 and data:
            ctrl = data[0]
            if ctrl in (16, 32) and len(data) >= 8:  # RTS or BAM
                size = data[1] | data[2] << 8
                self.sessions[key] = {"size": size, "packets": data[3], "pgn": data[5] | data[6] << 8 | data[7] << 16,
                                      "parts": {}}
                if len(self.sessions) > 64:
                    self.sessions.pop(next(iter(self.sessions)))
            elif ctrl == 255 and len(data) >= 8:  # connection abort
                self.sessions.pop((da, sa), None)
                self.sessions.pop(key, None)
                return [make_item(f"SA {sa:02X} transport aborted, reason {data[1]}", data, head,
                                  [f"J1939 transport aborted by SA {sa:02X} (reason {data[1]})"], ok=True,
                                  decoder=self.name)]
            return [make_item(f"SA {sa:02X} TP.CM control {ctrl}", data, head, [], decoder=self.name)]
        session = self.sessions.get(key)
        if not session or not data:
            return [make_item(f"SA {sa:02X} TP.DT packet with no session", data, head, [], decoder=self.name)]
        session["parts"][data[0]] = data[1:8]
        if len(session["parts"]) < session["packets"]:
            return []
        del self.sessions[key]
        whole = b"".join(session["parts"].get(i, b"\xff" * 7) for i in range(1, session["packets"] + 1))
        whole = whole[:session["size"]]
        item = self._message(msg, session["pgn"], sa, da, whole, {**head, "pgn": session["pgn"], "transport": True})
        missing = [i for i in range(1, session["packets"] + 1) if i not in session["parts"]]
        if missing:
            item["faults"].append(f"J1939 transport: packets {missing} missing")
            item["ok"] = False
        return [item]

    def feed_can(self, msg: dict) -> list[dict]:
        data = bytes(msg["data"])
        if not msg.get("ext"):
            return [make_item(f"{msg['id']:03X} [{len(data)}] 11-bit frame, not J1939", data,
                              {"id": f"{msg['id']:03X}"}, [], decoder=self.name)]
        parts = split_id(msg["id"])
        head = {"id": f"{msg['id']:08X}", "priority": parts["priority"], "pgn": parts["pgn"], "sa": parts["sa"],
                "da": parts["da"]}
        if parts["pgn"] in (60416, 60160):
            return self._transport(msg, parts["pgn"], parts["sa"], parts["da"], data, head)
        return [self._message(msg, parts["pgn"], parts["sa"], parts["da"], data, head)]
