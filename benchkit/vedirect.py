"""Victron VE.Direct text protocol: blocks of label and value lines, each ending in a checksum.

A device sends one block about once a second at 19200 8N1:

    \\r\\nPID\\t0xA053\\r\\nV\\t12800\\r\\nI\\t-120 ... \\r\\nChecksum\\t<one byte>

Every byte of a block, from the first \\r\\n to the checksum byte itself, adds
up to 0 modulo 256. The checksum byte can be any value (a colon or a tab
included), so it is taken as one byte whatever it is.

HEX protocol frames (`:` up to `\\n`) can arrive in the middle of text
blocks when something on the port asks for them. They are left out of the
checksum and skipped; the last few are kept in `hex_lines` for whoever wants
them.

Field names and value meanings follow Victron's "VE.Direct Protocol" document
(version 3.3x). Not checked against every product: MPPT chargers, BMV and
SmartShunt monitors, and Phoenix inverters each send a different set of fields.

Standard library only.
"""

from __future__ import annotations

CS = {0: "Off", 1: "Low power", 2: "Fault", 3: "Bulk", 4: "Absorption", 5: "Float", 6: "Storage",
      7: "Equalize (manual)", 9: "Inverting", 11: "Power supply", 245: "Starting up",
      246: "Repeated absorption", 247: "Auto equalize or recondition", 248: "BatterySafe",
      252: "External control"}

ERR = {0: "No error", 2: "Battery voltage too high", 17: "Charger temperature too high",
       18: "Charger over current", 19: "Charger current reversed", 20: "Bulk time limit exceeded",
       21: "Current sensor issue (sensor bias or broken)", 26: "Terminals overheated",
       28: "Converter issue (dual converter models only)", 33: "Input voltage too high (solar panel)",
       34: "Input current too high (solar panel)", 38: "Input shutdown (excessive battery voltage)",
       39: "Input shutdown (current flow during off mode)", 65: "Lost communication with one of the devices",
       66: "Synchronised charging device configuration issue", 67: "BMS connection lost",
       68: "Network misconfigured", 116: "Factory calibration data lost",
       117: "Invalid or incompatible firmware", 119: "User settings invalid"}

AR = {1: "Low voltage", 2: "High voltage", 4: "Low SOC", 8: "Low starter voltage", 16: "High starter voltage",
      32: "Low temperature", 64: "High temperature", 128: "Mid voltage", 256: "Overload", 512: "DC ripple",
      1024: "Low V AC out", 2048: "High V AC out", 4096: "Short circuit", 8192: "BMS lockout"}

OR = {0x1: "No input power", 0x2: "Switched off (power switch)", 0x4: "Switched off (device mode register)",
      0x8: "Remote input", 0x10: "Protection active", 0x20: "Paygo", 0x40: "BMS",
      0x80: "Engine shutdown detection", 0x100: "Analysing input voltage"}

MPPT = {0: "Off", 1: "Voltage or current limited", 2: "MPP tracker active"}

MODE = {1: "Charger", 2: "Inverter", 4: "Off", 5: "Eco", 253: "Hibernate"}

# Fields in milli-units and other scales: label -> (key, factor, unit).
NUMBERS = {
    "V": ("voltage", 0.001, "V"), "V2": ("voltage-2", 0.001, "V"), "V3": ("voltage-3", 0.001, "V"),
    "VS": ("starter-voltage", 0.001, "V"), "VM": ("mid-voltage", 0.001, "V"),
    "DM": ("mid-deviation", 0.1, "%"), "VPV": ("pv-voltage", 0.001, "V"), "PPV": ("pv-power", 1, "W"),
    "I": ("current", 0.001, "A"), "I2": ("current-2", 0.001, "A"), "I3": ("current-3", 0.001, "A"),
    "IL": ("load-current", 0.001, "A"), "P": ("power", 1, "W"), "CE": ("consumed", 0.001, "Ah"),
    "SOC": ("soc", 0.1, "%"), "TTG": ("time-to-go", 1, "min"), "T": ("temperature", 1, "C"),
    "H19": ("yield-total-energy", 10, "Wh"), "H20": ("yield-today-energy", 10, "Wh"),
    "H21": ("max-power-today", 1, "W"), "H22": ("yield-yesterday-energy", 10, "Wh"),
    "H23": ("max-power-yesterday", 1, "W"), "AC_OUT_V": ("ac-out-voltage", 0.01, "V"),
    "AC_OUT_I": ("ac-out-current", 0.1, "A"), "AC_OUT_S": ("ac-out-apparent-power", 1, "VA"),
}

MAX_LABEL = 16
MAX_VALUE = 64
MAX_FIELDS = 60
WAIT, LABEL, VALUE, CHECKSUM, HEX = range(5)


def _int(text: str) -> int | None:
    try:
        return int(text, 0) if text.lower().startswith("0x") else int(text)
    except ValueError:
        return None


def decode(fields: dict[str, str]) -> tuple[dict, list[str]]:
    """Named values and fault texts for one block's fields."""
    out: dict = {}
    faults: list[str] = []
    for label, (key, factor, unit) in NUMBERS.items():
        raw = _int(fields.get(label, ""))
        if raw is None:
            continue
        value = raw * factor
        out[key] = {"value": round(value, 6), "unit": unit}
    if "CS" in fields and (code := _int(fields["CS"])) is not None:
        out["state"] = {"value": code, "text": CS.get(code, f"State {code}")}
    if "MPPT" in fields and (code := _int(fields["MPPT"])) is not None:
        out["mppt"] = {"value": code, "text": MPPT.get(code, f"MPPT {code}")}
    if "MODE" in fields and (code := _int(fields["MODE"])) is not None:
        out["mode"] = {"value": code, "text": MODE.get(code, f"Mode {code}")}
    if "ERR" in fields and (code := _int(fields["ERR"])) is not None:
        out["error"] = {"value": code, "text": ERR.get(code, f"Error {code}")}
        if code:
            faults.append(f"Error {code}: {ERR.get(code, 'not a code in the VE.Direct document')}")
    if "AR" in fields and (bits := _int(fields["AR"])) is not None:
        texts = [text for bit, text in AR.items() if bits & bit]
        out["alarm-reason"] = {"value": bits, "text": ", ".join(texts) or "None"}
        faults += [f"Alarm: {t}" for t in texts]
    if "WARN" in fields and (bits := _int(fields["WARN"])) is not None:
        texts = [text for bit, text in AR.items() if bits & bit]
        out["warning"] = {"value": bits, "text": ", ".join(texts) or "None"}
    if "OR" in fields and (bits := _int(fields["OR"])) is not None:
        texts = [text for bit, text in OR.items() if bits & bit]
        out["off-reason"] = {"value": bits, "text": ", ".join(texts) or "None"}
    for label in ("LOAD", "Relay", "Alarm"):
        if label in fields:
            on = fields[label].upper() == "ON"
            out[label.lower()] = {"value": int(on), "text": "On" if on else "Off"}
    if fields.get("Alarm", "").upper() == "ON" and not any(f.startswith("Alarm:") for f in faults):
        faults.append("Alarm on")
    for label, key in (("PID", "product-id"), ("FW", "firmware"), ("SER#", "serial")):
        if label in fields:
            out[key] = {"text": fields[label]}
    return out, faults


class VeDirectParser:
    """Feed it bytes as they arrive; it returns each complete text block.

    A block is {"fields": {label: value}, "ok": checksum right, "faults": [...],
    "decoded": {key: {"value", "unit" or "text"}}}. Blocks with a wrong
    checksum are returned with ok False and their fields as received, so a
    bus view can show them; a reading should use only ok blocks.
    """

    def __init__(self, keep_hex: int = 20) -> None:
        self.state = WAIT
        self.prev = WAIT
        self.total = 0
        self.label = bytearray()
        self.value = bytearray()
        self.fields: dict[str, str] = {}
        self.synced = False
        self.started = False
        self.hex_lines: list[str] = []
        self.hex_buf = bytearray()
        self.keep_hex = keep_hex
        self.bad = 0

    def _reset(self) -> None:
        self.state = WAIT
        self.total = 0
        self.label.clear()
        self.value.clear()
        self.fields = {}

    def feed(self, data: bytes) -> list[dict]:
        out: list[dict] = []
        for byte in data:
            if not self.started:
                self.started = True
                self.synced = byte == 0x0D  # the stream opened exactly at a block's start
            if byte == 0x3A and self.state not in (CHECKSUM, HEX):  # ':' starts a HEX frame
                self.prev = self.state
                self.state = HEX
                self.hex_buf = bytearray(b":")
                continue
            if self.state == HEX:
                if byte == 0x0A:
                    line = self.hex_buf.decode("ascii", "replace").strip()
                    self.hex_lines = (self.hex_lines + [line])[-self.keep_hex:]
                    self.state = self.prev
                elif len(self.hex_buf) < 200:
                    self.hex_buf.append(byte)
                continue
            self.total = (self.total + byte) & 0xFF
            if self.state == WAIT:
                if byte == 0x0A:
                    self.state = LABEL
                    self.label.clear()
                elif byte != 0x0D:
                    self._garbage()
            elif self.state == LABEL:
                if byte == 0x09:
                    if self.label == b"Checksum":
                        self.state = CHECKSUM
                    else:
                        self.state = VALUE
                        self.value.clear()
                elif len(self.label) >= MAX_LABEL or byte < 0x20:
                    self._garbage()
                else:
                    self.label.append(byte)
            elif self.state == VALUE:
                if byte == 0x0D:
                    if len(self.fields) < MAX_FIELDS:
                        self.fields[self.label.decode("ascii", "replace")] = self.value.decode("ascii", "replace")
                    self.state = WAIT
                elif len(self.value) >= MAX_VALUE:
                    self._garbage()
                else:
                    self.value.append(byte)
            elif self.state == CHECKSUM:
                ok = self.total == 0
                if self.synced:
                    decoded, faults = decode(self.fields) if ok else ({}, [])
                    out.append({"fields": dict(self.fields), "ok": ok, "faults": faults, "decoded": decoded})
                    if not ok:
                        self.bad += 1
                self.synced = True
                self._reset()
        return out

    def _garbage(self) -> None:
        """Bytes that fit no block: drop what was gathered and wait for the next block."""
        self.bad += 1
        self._reset()


def checksum_byte(body: bytes) -> int:
    """The byte that makes a block (which ends in b'Checksum\\t') add up to zero. For tests and simulators."""
    return (-sum(body)) & 0xFF


def make_block(fields: dict[str, str]) -> bytes:
    """A complete block with a correct checksum."""
    body = b"".join(b"\r\n" + k.encode() + b"\t" + v.encode() for k, v in fields.items()) + b"\r\nChecksum\t"
    return body + bytes([checksum_byte(body)])
