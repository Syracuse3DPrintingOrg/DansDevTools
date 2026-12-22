"""Source settings: what each kind of source takes, checked field by field before it is saved.

The page builds its forms from SCHEMA (GET /api/meta), and every value that
comes back is checked here: device paths against the few patterns the tool
opens, hosts and ports, bauds from a fixed list, bounded text. Sources are
kept in sources.json in the state directory.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading
from pathlib import Path

from . import canlink

SERIAL_PATH = re.compile(r"^(/dev/serial/by-id/[A-Za-z0-9._:+,=@-]{1,200}|/dev/tty(USB|ACM|AMA|S)[0-9]{1,3})$")
I2C_PATH = re.compile(r"^/dev/i2c-[0-9]{1,2}$")
SPI_PATH = re.compile(r"^/dev/spidev[0-9]{1,2}\.[0-9]{1,2}$")
CAN_IFACE = re.compile(r"^(v?can|slcan)[0-9]{1,2}$")
HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
MAP_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
PRINTABLE = re.compile(r"^[\x20-\x7e]*$")

BAUDS = [300, 600, 1200, 2400, 4800, 9600, 14400, 19200, 38400, 57600, 115200, 230400, 250000, 460800, 500000,
         576000, 921600, 1000000, 1500000, 2000000, 3000000, 4000000]
SPI_SPEEDS = [100000, 250000, 500000, 1000000, 2000000, 4000000, 8000000, 10000000]
PARITIES = {"N": "None", "E": "Even", "O": "Odd", "M": "Mark", "S": "Space"}
BYTESIZES = [5, 6, 7, 8]
STOPBITS = [1, 1.5, 2]
TABLES = {"holding": "Holding registers (3)", "input": "Input registers (4)", "coil": "Coils (1)",
          "discrete": "Discrete inputs (2)"}
MQTT_DECODERS = {"text": "Text", "json": "JSON", "raw": "Raw bytes (hex)"}
CAN_DECODERS = {"can-raw": "Raw CAN frames", "j1939": "SAE J1939", "obd2": "OBD-II", "canopen": "CANopen"}
# 0 leaves the interface at the bitrate it was brought up with.
CAN_BITRATES = [0, *canlink.BITRATES]


def F(name, label, kind, default=None, hint="", **extra) -> dict:
    return {"name": name, "label": label, "kind": kind, "default": default, "hint": hint, **extra}


LINE = [
    F("port", "Port", "serial-port", "", "A USB adapter by its id (stays the same across restarts), or a UART."),
    F("baud", "Baud", "choice", 9600, options=BAUDS),
    F("parity", "Parity", "choice", "N", options=list(PARITIES)),
    F("bytesize", "Data bits", "choice", 8, options=BYTESIZES),
    F("stopbits", "Stop bits", "choice", 1, options=STOPBITS),
]
CAPTURE = [
    F("capture", "Keep a raw capture", "bool", False, "Every byte received, to a file in the state folder."),
    F("capture_mb", "Capture size limit (MB)", "int", 8, min=1, max=64),
]
IDLE = F("idle_ms", "Gap that ends a frame (ms)", "int", 20, "Quiet time on the line that ends a burst.",
         min=0, max=2000)
POLL = [
    F("unit", "Unit id", "int", 1, min=1, max=247),
    F("map", "Register map", "map", "", "Leave empty to read a range of registers instead."),
    F("table", "Table", "choice", "holding", options=list(TABLES)),
    F("address", "First register", "int", 0, "0-based protocol address.", min=0, max=65535),
    F("count", "Count", "int", 10, min=1, max=120),
    F("interval", "Interval (s)", "float", 2.0, min=0.2, max=3600),
    F("timeout", "Timeout (s)", "float", 1.0, min=0.05, max=10),
]

SCHEMA = {
    "serial": {"title": "Serial (RS-232, RS-485, UART)", "protocols": ["rs232", "rs485", "rs422", "uart", "nmea0183",
               "dmx512", "sdi12", "lin", "ve-direct"],
               "fields": LINE + [F("decoder", "Decoder", "decoder-stream", "raw"), IDLE] + CAPTURE},
    "modbus-sniff": {"title": "Modbus RTU sniff", "protocols": ["modbus-rtu", "rs485"],
                     "fields": LINE + [F("unit_maps", "Register maps by unit", "unit-maps", {},
                                         "Replies from these units are decoded by register name."), IDLE] + CAPTURE},
    "modbus-rtu": {"title": "Modbus RTU poll", "protocols": ["modbus-rtu", "rs485"],
                   "fields": LINE + POLL + [F("inter_frame_ms", "Quiet time after each request (ms)", "int", 20,
                                              min=0, max=1000)]},
    "modbus-tcp": {"title": "Modbus TCP poll", "protocols": ["modbus-tcp"],
                   "fields": [F("host", "Host", "host", ""), F("tcp_port", "Port", "port", 502)] + POLL},
    "tcp-client": {"title": "TCP client", "protocols": ["tcp"],
                   "fields": [F("host", "Host", "host", ""), F("tcp_port", "Port", "port", 4001),
                              F("decoder", "Decoder", "decoder-stream", "raw"),
                              F("unit_maps", "Register maps by unit (Modbus TCP decoder)", "unit-maps", {}),
                              IDLE] + CAPTURE},
    "tcp-server": {"title": "TCP server (listen)", "protocols": ["tcp"],
                   "fields": [F("bind", "Listen on", "bind", "0.0.0.0", "0.0.0.0 for every interface."),
                              F("tcp_port", "Port", "port", 5020, "Ports below 1024 need root; use one above."),
                              F("decoder", "Decoder", "decoder-stream", "raw"),
                              F("unit_maps", "Register maps by unit (Modbus TCP decoder)", "unit-maps", {}),
                              IDLE] + CAPTURE},
    "udp": {"title": "UDP listen", "protocols": ["tcp"],
            "fields": [F("bind", "Listen on", "bind", "0.0.0.0"), F("tcp_port", "Port", "port", 5005),
                       F("decoder", "Decoder", "decoder-stream", "raw")] + CAPTURE},
    "can": {"title": "CAN and CAN FD (SocketCAN)", "protocols": ["can", "can-fd", "j1939", "obd2", "canopen"],
            "fields": [F("interface", "Interface", "can-iface", "can0",
                         "A CAN adapter shows up as can0. Choose its bitrate, or bring it up yourself first."),
                       F("bitrate", "Bitrate", "choice", 0, "0 uses the interface as it is. Cars are usually 500000, "
                         "trucks 250000 or 500000.", options=CAN_BITRATES),
                       F("listen_only", "Listen only", "bool", True, "On, the adapter cannot disturb the bus. Off, it "
                         "acknowledges frames and can send, which needs writes on."),
                       F("fd", "CAN FD", "bool", False),
                       F("decoder", "Decoder", "choice", "can-raw", options=list(CAN_DECODERS))]},
    "i2c": {"title": "I2C", "protocols": ["i2c"],
            "fields": [F("bus", "Bus", "i2c-bus", "/dev/i2c-1"),
                       F("mode", "Mode", "choice", "scan", options=["scan", "poll"]),
                       F("include_reserved", "Also probe 0x30-0x37 and 0x50-0x5F", "bool", False,
                         "Off by default, like i2cdetect: some parts there react to a read."),
                       F("i2c_address", "Device address", "byte", 0x48, min=0x03, max=0x77),
                       F("register", "First register", "byte", 0, min=0, max=255),
                       F("count", "Bytes", "int", 2, min=1, max=32),
                       F("interval", "Interval (s)", "float", 2.0, min=0.2, max=3600),
                       F("decoder", "Decoder", "decoder-block", "raw")]},
    "spi": {"title": "SPI (register reads)", "protocols": ["spi"],
            "fields": [F("device", "Device", "spi-dev", "/dev/spidev0.0"),
                       F("spi_mode", "Mode", "choice", 0, options=[0, 1, 2, 3]),
                       F("speed", "Clock (Hz)", "choice", 1000000, options=SPI_SPEEDS),
                       F("register", "First register", "byte", 0, min=0, max=255),
                       F("read_flag", "Read flag", "byte", 0x80, "Or-ed into the register byte; 0x80 on most parts.",
                         min=0, max=255),
                       F("count", "Bytes", "int", 2, min=1, max=64),
                       F("interval", "Interval (s)", "float", 2.0, min=0.2, max=3600),
                       F("decoder", "Decoder", "decoder-block", "raw")]},
    "one-wire": {"title": "1-Wire (w1-gpio)", "protocols": ["one-wire"],
                 "fields": [F("interval", "Interval (s)", "float", 10.0, min=1, max=3600)]},
    "mqtt": {"title": "MQTT", "protocols": ["mqtt"],
             "fields": [F("host", "Broker", "host", ""), F("tcp_port", "Port", "port", 1883),
                        F("tls", "TLS", "bool", False), F("topic", "Topic filter", "topic", "#"),
                        F("username", "User name", "text", "", "The password is typed on the device's screen, or is "
                          "the tool's mqtt-password secret.", max=100),
                        F("decoder", "Decoder", "choice", "text", options=list(MQTT_DECODERS))]},
    "demo": {"title": "Demo meters (simulated)", "protocols": [],
             "fields": [F("interval", "Interval (s)", "float", 1.0, min=0.2, max=60),
                        F("fault_every", "Rounds between faults", "int", 12, "0 for none.", min=0, max=1000)]},
}
# The register maps of the two simulated meters (sources/demo.py). Not a setting: there is nothing to choose.
DEMO_MAPS = {"1": "eastron-sdm120", "5": "pzem-004t-v3"}
COMMON = [F("name", "Name", "text", "", max=60), F("enabled", "Running", "bool", True)]


class ConfigError(ValueError):
    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _host(value) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return value if HOSTNAME.match(value) and not value.replace(".", "").isdigit() else None


def _topic(value) -> str | None:
    if not isinstance(value, str) or not 1 <= len(value) <= 200 or not PRINTABLE.match(value):
        return None
    levels = value.split("/")
    for i, level in enumerate(levels):
        if "#" in level and (level != "#" or i != len(levels) - 1):
            return None
        if "+" in level and level != "+":
            return None
    return value


def _number(value, kind: str, spec: dict):
    if isinstance(value, bool):
        raise ValueError("a number")
    if isinstance(value, str):
        text = value.strip()
        if kind == "byte" and text.lower().startswith("0x"):
            value = int(text, 16)
        else:
            value = float(text) if kind == "float" else int(text, 10)
    if kind in ("int", "byte"):
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError("a whole number")
            value = int(value)
        if not isinstance(value, int):
            raise ValueError("a whole number")
    else:
        if not isinstance(value, (int, float)):
            raise ValueError("a number")
        value = float(value)
    lo, hi = spec.get("min"), spec.get("max")
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        raise ValueError(f"from {lo} to {hi}" if kind != "byte" else f"from 0x{lo:02X} to 0x{hi:02X}")
    return value


def check_field(spec: dict, value, ctx: dict):
    kind = spec["kind"]
    if value is None or value == "":
        value = spec["default"]
    if kind == "serial-port":
        if not isinstance(value, str) or not SERIAL_PATH.match(value) or ".." in value:
            raise ValueError("a port under /dev/serial/by-id, or /dev/ttyUSBn, ttyACMn, ttyAMAn, ttySn")
        return value
    if kind == "i2c-bus":
        if not isinstance(value, str) or not I2C_PATH.match(value):
            raise ValueError("/dev/i2c-N")
        return value
    if kind == "spi-dev":
        if not isinstance(value, str) or not SPI_PATH.match(value):
            raise ValueError("/dev/spidevN.M")
        return value
    if kind == "can-iface":
        if not isinstance(value, str) or not CAN_IFACE.match(value):
            raise ValueError("an interface name such as can0, vcan0 or slcan0")
        return value
    if kind == "choice":
        options = spec["options"]
        for option in options:
            if value == option or str(value) == str(option):
                return option
        raise ValueError(f"one of {', '.join(str(o) for o in options)}")
    if kind in ("int", "float", "byte"):
        return _number(value, kind, spec)
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if value in ("true", "on", "1", 1):
            return True
        if value in ("false", "off", "0", 0):
            return False
        raise ValueError("on or off")
    if kind == "host":
        host = _host(value)
        if not host:
            raise ValueError("an IP address or a host name")
        return host
    if kind == "bind":
        try:
            return str(ipaddress.ip_address(value))
        except ValueError as err:
            raise ValueError("an IP address of this device, or 0.0.0.0") from err
    if kind == "port":
        return _number(value, "int", {"min": 1, "max": 65535})
    if kind == "topic":
        topic = _topic(value)
        if topic is None:
            raise ValueError("a topic filter up to 200 characters; # only at the end, + only as a whole level")
        return topic
    if kind == "text":
        if not isinstance(value, str) or len(value) > spec.get("max", 100) or not PRINTABLE.match(value):
            raise ValueError(f"plain text up to {spec.get('max', 100)} characters")
        return value.strip()
    if kind == "map":
        if value in ("", None):
            return ""
        if not isinstance(value, str) or not MAP_ID.match(value) or value not in ctx.get("maps", {}):
            raise ValueError("a register map from the Register maps list")
        return value
    if kind in ("decoder-stream", "decoder-block"):
        allowed = ctx.get("stream_decoders", {})
        if kind == "decoder-block":
            allowed = {k: v for k, v in allowed.items() if k == "raw" or k.startswith("custom:")}
        if value not in allowed:
            raise ValueError("one of the decoders listed")
        return value
    if kind == "unit-maps":
        if isinstance(value, str):
            value = parse_unit_maps(value)
        if not isinstance(value, dict) or len(value) > 32:
            raise ValueError("unit = map pairs, at most 32")
        out = {}
        for unit, map_id in value.items():
            try:
                u = int(unit)
            except (TypeError, ValueError) as err:
                raise ValueError("unit ids are numbers from 1 to 247") from err
            if not 1 <= u <= 247:
                raise ValueError("unit ids are numbers from 1 to 247")
            if map_id not in ctx.get("maps", {}):
                raise ValueError(f"unit {u}: {str(map_id)[:60]} is not in the Register maps list")
            out[str(u)] = map_id
        return out
    raise ValueError("unknown field")


def parse_unit_maps(text: str) -> dict:
    """'1=pzem-004t-v3, 2=other' from the form, to {"1": "pzem-004t-v3", "2": "other"}."""
    out = {}
    for part in re.split(r"[,\n]", text[:2000]):
        if not part.strip():
            continue
        unit, sep, map_id = part.partition("=")
        if not sep:
            raise ValueError("write unit=map, separated by commas")
        out[unit.strip()] = map_id.strip()
    return out


def check(raw: dict, ctx: dict) -> dict:
    """A clean source dict from what the form sent. Raises ConfigError with a message per field."""
    if not isinstance(raw, dict):
        raise ConfigError({"source": "a JSON object"})
    kind = raw.get("type")
    if kind not in SCHEMA:
        raise ConfigError({"type": f"one of {', '.join(SCHEMA)}"})
    out: dict = {"type": kind}
    errors: dict[str, str] = {}
    sid = raw.get("id") or ""
    if sid and (not isinstance(sid, str) or not SOURCE_ID.match(sid)):
        errors["id"] = "lower case letters, digits and dashes"
    out["id"] = sid or f"{kind}-{secrets.token_hex(3)}"
    for spec in COMMON + SCHEMA[kind]["fields"]:
        try:
            out[spec["name"]] = check_field(spec, raw.get(spec["name"]), ctx)
        except ValueError as err:
            errors[spec["name"]] = str(err)
    if not errors and not out["name"]:
        out["name"] = out["id"]
    if kind == "demo":
        out["unit_maps"] = {u: m for u, m in DEMO_MAPS.items() if m in ctx.get("maps", {})}
    if errors:
        raise ConfigError(errors)
    return out


def device_of(source: dict) -> str:
    """What the source holds open: a serial port, bus or socket. Two sources cannot share one,
    except Modbus RTU polls on one port at the same line settings (they share a client)."""
    t = source["type"]
    if t in ("serial", "modbus-sniff", "modbus-rtu"):
        return source["port"]
    if t == "i2c":
        return ""  # I2C transactions are atomic in the kernel; sharing a bus is fine
    if t == "spi":
        return source["device"]
    if t in ("tcp-server", "udp"):
        return f"{t}:{source['bind']}:{source['tcp_port']}"
    return ""


def conflicts(sources: list[dict], new: dict) -> str:
    dev = device_of(new)
    if not dev or not new.get("enabled"):
        return ""
    for s in sources:
        if s["id"] == new["id"] or not s.get("enabled") or device_of(s) != dev:
            continue
        if new["type"] == "modbus-rtu" and s["type"] == "modbus-rtu":
            same = all(s[k] == new[k] for k in ("baud", "parity", "bytesize", "stopbits"))
            if same:
                continue
            return f"{dev} is polled by {s['name']} at other line settings; use the same baud, parity and framing"
        return f"{dev} is already open by {s['name']}; stop that source first"
    return ""


class Store:
    """sources.json, written whole through a temporary file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> tuple[list[dict], list[str]]:
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return [], []
        except (OSError, ValueError) as err:
            return [], [f"{self.path.name}: {err}"]
        if not isinstance(data, list):
            return [], [f"{self.path.name}: not a list"]
        return [d for d in data if isinstance(d, dict)][:64], []

    def save(self, sources: list[dict]) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(sources, indent=2))
            os.replace(tmp, self.path)
