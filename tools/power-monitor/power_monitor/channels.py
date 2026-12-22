"""Channel settings: what each source is and how to reach it, checked field by field.

Channels are saved as JSON in the state directory (channels.json, mode 600).
No secret goes in it: passwords and tokens are in vault.py, each for one address.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
TITLE = re.compile(r"^[^\x00-\x1f<>]{0,80}$")
LABEL = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?"
                      r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*\.?$")
SERIAL = re.compile(r"^/dev/(?:tty(?:USB|ACM|AMA|S|SC|XRUSB)[0-9]{1,3}|serial[0-9]|"
                    r"serial/by-(?:id|path)/[A-Za-z0-9._:+-]{1,160})$")
USER = re.compile(r"^[A-Za-z0-9_.@-]{0,64}$")
ENTITY = re.compile(r"^[a-z_]{1,40}\.[a-z0-9_]{1,120}$")
TOPIC = re.compile(r"^[A-Za-z0-9_./ :-]{1,200}$")
JSON_PATH = re.compile(r"^(?:[A-Za-z0-9_-]{1,60}(?:\.[A-Za-z0-9_-]{1,60}){0,7})?$")
SENSOR = re.compile(r"^[A-Za-z0-9 _.()-]{1,60}$")
UPS = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
WHICH = re.compile(r"^[A-Za-z0-9 _.:+-]{0,80}$")
UNIT_TEXT = re.compile(r"^[A-Za-z%°]{0,6}$")

I2C_TYPES = ("ina2xx", "ads1115-ct")
NETWORK_TYPES = ("sunspec", "shelly", "tasmota", "esphome", "kasa", "iotawatt", "nut", "homeassistant", "mqtt")
TYPES = {
    "ina2xx": "INA219, INA226, INA228, INA237 or INA238 on I2C",
    "ads1115-ct": "Current clamp on an ADS1115",
    "modbus": "Modbus RTU or TCP device by register map",
    "sunspec": "SunSpec inverter (Modbus TCP)",
    "vedirect": "Victron VE.Direct",
    "scpi": "Bench supply over SCPI (Korad, Owon)",
    "usbtester": "USB power tester (FNIRSI, POWER-Z)",
    "dmm": "Multimeter (OWON XDM, SCPI, UNI-T UT61E+)",
    "eload": "Electronic load (Atorch DL24)",
    "shelly": "Shelly plug or relay",
    "tasmota": "Tasmota plug",
    "esphome": "ESPHome plug (web_server)",
    "kasa": "TP-Link Kasa plug (local protocol)",
    "iotawatt": "IoTaWatt",
    "nut": "UPS through NUT",
    "homeassistant": "Home Assistant sensors",
    "mqtt": "MQTT topics",
    "demo": "Simulated readings, to try the tool",
}
# Which secret file a source type reads, if any.
SECRETS = {"homeassistant": "ha-token", "mqtt": "mqtt-password", "esphome": "plug-password",
           "tasmota": "plug-password", "shelly": "plug-password", "iotawatt": "iotawatt-password"}
CHIPS = ("ina219", "ina226", "ina228", "ina237", "ina238")
ADS_INPUTS = ("a0", "a1", "a2", "a3", "a0-a1", "a0-a3", "a1-a3", "a2-a3")
ADS_GAINS = (6.144, 4.096, 2.048, 1.024, 0.512, 0.256)
SCPI_MODELS = {"korad-ka3005p": {"title": "Korad KA3005P", "baudrate": 9600, "max_voltage": 31.0, "max_current": 5.1},
               "owon-spe": {"title": "Owon SPE series", "baudrate": 115200, "max_voltage": 60.0, "max_current": 10.0}}
# Gear on its own USB port or a serial one: what it is, and how it is reached. The drivers hold the rest.
TESTERS = {"fnb58": "FNIRSI FNB58", "fnb48s": "FNIRSI FNB48S or FNB48P", "fnb48": "FNIRSI FNB48", "c1": "FNIRSI C1", "km003c": "POWER-Z KM003C"}
METERS = {"owon-xdm": "OWON XDM1041 or XDM1241", "scpi": "Another SCPI multimeter", "ut61eplus": "UNI-T UT61E+ family"}
METER_BAUD = {"owon-xdm": 115200, "scpi": 9600}
LOADS = {"dl24-serial": "Atorch DL24 with a serial port", "dl24-usb": "Atorch DL24 without a serial port"}
DEMO_KINDS = ("load", "battery", "supply", "tester", "meter", "cell")
MAX_CHANNELS = 64


class ChannelError(ValueError):
    pass


def _number(data: dict, key: str, default: float, lo: float, hi: float) -> float:
    value = data.get(key, default)
    if isinstance(value, str) and value.strip():
        try:
            value = float(value)
        except ValueError as err:
            raise ChannelError(f"{key} is a number") from err
    if value is None or value == "":
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ChannelError(f"{key} is a number")
    if not lo <= value <= hi:
        raise ChannelError(f"{key} is from {lo:g} to {hi:g}")
    return float(value)


def _int(data: dict, key: str, default: int, lo: int, hi: int) -> int:
    value = data.get(key, default)
    if value is None or value == "":
        value = default
    if isinstance(value, str):
        try:
            value = int(value, 0)
        except ValueError as err:
            raise ChannelError(f"{key} is a whole number") from err
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ChannelError(f"{key} is a whole number from {lo} to {hi}")
    return value


def _text(data: dict, key: str, default: str, pattern: re.Pattern, what: str) -> str:
    value = data.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise ChannelError(f"{key} is text")
    value = value.strip()
    if not pattern.match(value):
        raise ChannelError(f"{key}: {what}")
    return value


def _choice(data: dict, key: str, default, choices) -> object:
    value = data.get(key, default)
    if value in (None, ""):
        value = default
    if value not in choices:
        raise ChannelError(f"{key} is one of {', '.join(str(c) for c in choices)}")
    return value


def host(data: dict, key: str = "host", required: bool = True) -> str:
    """A host name or an IP address. No scheme, port, path or user."""
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ChannelError(f"{key} is a host name or address")
    value = value.strip().strip("[]")
    if not value:
        if required:
            raise ChannelError(f"{key} is needed")
        return ""
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    if not HOSTNAME.match(value) or value.replace(".", "").isdigit():
        raise ChannelError(f"{key} is a host name or address, without http:// or a path")
    return value


def base_url(value: object) -> str:
    """http(s)://host(:port) and nothing else: no user, path, query or fragment."""
    if not isinstance(value, str) or len(value) > 300:
        raise ChannelError("base_url is http://host:port or https://host")
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or parts.username or parts.password or parts.query \
            or parts.fragment or parts.path not in ("", "/") or not parts.hostname:
        raise ChannelError("base_url is http://host:port or https://host, with no path, user or query")
    host({"h": parts.hostname}, "h")
    try:
        port = parts.port
    except ValueError as err:
        raise ChannelError("base_url has a port that is not a number") from err
    name = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{name}" + (f":{port}" if port else "")


def origin(cfg: dict) -> str:
    """Where a source's password or token goes: scheme, host and port. "" for a type that sends none."""
    kind = cfg.get("type") if isinstance(cfg, dict) else None
    if kind not in SECRETS:
        return ""
    if kind == "homeassistant":
        parts = urlsplit(base_url(cfg.get("base_url")))
        scheme, name = parts.scheme, parts.hostname or ""
        port = parts.port if parts.port is not None else 443 if scheme == "https" else 80
    else:
        scheme, name = "mqtt" if kind == "mqtt" else "http", host(cfg)
        port = _int(cfg, "tcp_port", 1883, 1, 65535) if kind == "mqtt" else _int(cfg, "http_port", 80, 1, 65535)
    name = name.lower().rstrip(".")
    return f"{scheme}://{f'[{name}]' if ':' in name else name}:{port}"


def check(data: dict, maps: dict | None = None) -> dict:
    """One channel's settings, checked, with defaults filled in. Raises ChannelError."""
    if not isinstance(data, dict):
        raise ChannelError("a channel is an object")
    kind = data.get("type")
    if kind not in TYPES:
        raise ChannelError(f"type is one of {', '.join(TYPES)}")
    cid = _text(data, "id", "", ID, "lower case letters, digits and dashes, up to 31")
    title = _text(data, "title", "", TITLE, "up to 80 characters, no < or >") or cid
    low = 0.2 if kind in I2C_TYPES else 1.0 if kind in NETWORK_TYPES else 0.5
    out: dict = {"id": cid, "title": title, "type": kind, "enabled": bool(data.get("enabled", True))}
    out["interval"] = _number(data, "interval", max(low, 2.0 if kind in NETWORK_TYPES else 1.0), low, 3600)
    if kind == "modbus" and data.get("transport") == "tcp":
        out["interval"] = max(out["interval"], 1.0)
    if kind in ("scpi", "dmm") and data.get("transport") == "tcp":
        out["interval"] = max(out["interval"], 1.0)

    if kind == "ina2xx":
        out["chip"] = _choice(data, "chip", "ina238", CHIPS)
        out["bus"] = _int(data, "bus", 1, 0, 30)
        out["address"] = _int(data, "address", 0x40, 0x40, 0x4F)
        out["shunt_ohms"] = _number(data, "shunt_ohms", 0.015, 0.0001, 10.0)
        out["max_current"] = _number(data, "max_current", 10.0, 0.001, 500.0)
        out["adc_range"] = _choice(data, "adc_range", 0, (0, 1))
    elif kind == "ads1115-ct":
        out["bus"] = _int(data, "bus", 1, 0, 30)
        out["address"] = _int(data, "address", 0x48, 0x48, 0x4B)
        out["input"] = _choice(data, "input", "a0-a1", ADS_INPUTS)
        gain = _number(data, "gain", 2.048, 0.256, 6.144)
        if gain not in ADS_GAINS:
            raise ChannelError(f"gain is one of {', '.join(f'{g:g}' for g in ADS_GAINS)} (full scale in volts)")
        out["gain"] = gain
        out["amps_per_volt"] = _number(data, "amps_per_volt", 30.0, 0.01, 2000.0)
        out["samples"] = _int(data, "samples", 430, 50, 4000)
        out["mains_voltage"] = _number(data, "mains_voltage", 0.0, 0.0, 480.0)
        out["power_factor"] = _number(data, "power_factor", 1.0, 0.0, 1.0)
        out["interval"] = max(out["interval"], out["samples"] / 860 + 0.2)
    elif kind == "modbus":
        maps = maps or {}
        map_id = data.get("map")
        if map_id not in maps:
            raise ChannelError("map names no register map on this device")
        m = maps[map_id]
        d = m["defaults"]
        out["map"] = map_id
        out["transport"] = _choice(data, "transport", "tcp" if m.get("transport") == "tcp" else "rtu", ("rtu", "tcp"))
        out["unit"] = _int(data, "unit", d.get("unit", 1), 0, 255)
        if out["transport"] == "rtu":
            out["port"] = _text(data, "port", "", SERIAL, "a serial port such as /dev/ttyUSB0 or /dev/serial/by-id/...")
            out["baudrate"] = _int(data, "baudrate", d.get("baudrate", 9600), 300, 1_000_000)
            out["parity"] = _choice(data, "parity", d.get("parity", "N"), ("N", "E", "O"))
            out["bytesize"] = _choice(data, "bytesize", d.get("bytesize", 8), (7, 8))
            out["stopbits"] = _choice(data, "stopbits", d.get("stopbits", 1), (1, 2))
            out["inter_frame_ms"] = _number(data, "inter_frame_ms", d.get("inter_frame_ms", 0.0), 0.0, 1000.0)
        else:
            out["host"] = host(data)
            out["tcp_port"] = _int(data, "tcp_port", d.get("port", 502), 1, 65535)
        regs = data.get("registers") or []
        if not isinstance(regs, list) or len(regs) > 200 or any(r not in m["registers"] for r in regs):
            raise ChannelError("registers lists register names from the map")
        out["registers"] = list(dict.fromkeys(regs))
        out["timeout"] = _number(data, "timeout", 1.0, 0.1, 10.0)
    elif kind == "sunspec":
        out["host"] = host(data)
        out["tcp_port"] = _int(data, "tcp_port", 502, 1, 65535)
        out["unit"] = _int(data, "unit", 1, 0, 255)
        out["base"] = _choice(data, "base", "auto", ("auto", 40000, 0, 50000))
    elif kind == "vedirect":
        out["port"] = _text(data, "port", "", SERIAL, "a serial port such as /dev/ttyUSB0")
    elif kind == "scpi":
        model = _choice(data, "model", "korad-ka3005p", tuple(SCPI_MODELS))
        spec = SCPI_MODELS[model]
        out["model"] = model
        out["transport"] = _choice(data, "transport", "serial", ("serial", "tcp"))
        if out["transport"] == "serial":
            out["port"] = _text(data, "port", "", SERIAL, "a serial port such as /dev/ttyACM0")
            out["baudrate"] = _int(data, "baudrate", spec["baudrate"], 1200, 921600)
        else:
            out["host"] = host(data)
            out["tcp_port"] = _int(data, "tcp_port", 5025, 1, 65535)
        out["max_voltage"] = _number(data, "max_voltage", spec["max_voltage"], 0.0, spec["max_voltage"])
        out["max_current"] = _number(data, "max_current", spec["max_current"], 0.0, spec["max_current"])
    elif kind == "usbtester":
        out["model"] = _choice(data, "model", "fnb58", tuple(TESTERS))
        out["which"] = _text(data, "which", "", WHICH, "its serial number, or blank for the only one")
    elif kind == "dmm":
        out["model"] = _choice(data, "model", "owon-xdm", tuple(METERS))
        if out["model"] == "ut61eplus":
            out["which"] = _text(data, "which", "", WHICH, "its cable's serial number, or blank for the only one")
        else:
            out["transport"] = _choice(data, "transport", "serial", ("serial", "tcp"))
            if out["transport"] == "serial":
                out["port"] = _text(data, "port", "", SERIAL, "a serial port such as /dev/ttyUSB0")
                out["baudrate"] = _int(data, "baudrate", METER_BAUD[out["model"]], 1200, 921600)
            else:
                out["host"] = host(data)
                out["tcp_port"] = _int(data, "tcp_port", 5025, 1, 65535)
    elif kind == "eload":
        out["model"] = _choice(data, "model", "dl24-serial", tuple(LOADS))
        if out["model"] == "dl24-serial":
            out["port"] = _text(data, "port", "", SERIAL, "a serial port such as /dev/ttyUSB0")
            out["baudrate"] = 9600
        else:
            out["which"] = _text(data, "which", "", WHICH, "its serial number, or blank for the only one")
        out["max_current"] = _number(data, "max_current", 10.0, 0.1, 20.0)
        out["max_power"] = _number(data, "max_power", 100.0, 1.0, 150.0)
    elif kind in ("shelly", "tasmota", "esphome", "iotawatt"):
        out["host"] = host(data)
        out["http_port"] = _int(data, "http_port", 80, 1, 65535)
        if kind == "shelly":
            out["gen"] = _choice(data, "gen", 2, (1, 2))
            out["index"] = _int(data, "index", 0, 0, 7)
            out["user"] = _text(data, "user", "admin", USER, "letters, digits, _ . @ -")
        elif kind == "tasmota":
            out["user"] = _text(data, "user", "admin", USER, "letters, digits, _ . @ -")
        elif kind == "esphome":
            out["user"] = _text(data, "user", "admin", USER, "letters, digits, _ . @ -")
            sensors = data.get("sensors") or {}
            if not isinstance(sensors, dict):
                raise ChannelError("sensors maps power, voltage, current and energy to sensor names")
            out["sensors"] = {}
            for key, default in (("power", "Power"), ("voltage", "Voltage"), ("current", "Current"),
                                 ("energy", "Energy")):
                name = sensors.get(key, default)
                if name in ("", None):
                    continue
                if not isinstance(name, str) or not SENSOR.match(name):
                    raise ChannelError(f"sensors.{key} is a sensor name as the device shows it")
                out["sensors"][key] = name
        else:
            out["user"] = _text(data, "user", "", USER, "letters, digits, _ . @ -")
            names = data.get("series") or []
            if not isinstance(names, list) or len(names) > 12:
                raise ChannelError("series is a list of up to 12 IoTaWatt input or output names")
            out["series"] = []
            for name in names:
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,32}", name):
                    raise ChannelError("IoTaWatt names are letters, digits and _")
                out["series"].append(name)
    elif kind == "kasa":
        out["host"] = host(data)
        out["tcp_port"] = _int(data, "tcp_port", 9999, 1, 65535)
    elif kind == "nut":
        out["host"] = host({"host": data.get("host") or "127.0.0.1"})
        out["tcp_port"] = _int(data, "tcp_port", 3493, 1, 65535)
        ups = data.get("ups") or ""
        if ups and (not isinstance(ups, str) or not UPS.match(ups)):
            raise ChannelError("ups is the UPS name NUT uses, or blank for the first one")
        out["ups"] = ups
    elif kind == "homeassistant":
        out["base_url"] = base_url(data.get("base_url", ""))
        out["entities"] = _items(data.get("entities"), "entities", lambda item: {
            "entity_id": _text(item, "entity_id", "", ENTITY, "a sensor entity id such as sensor.plug_power"),
            "key": _text(item, "key", "", LABEL, "a short name such as power or pv-power")})
    elif kind == "demo":
        out["kind"] = _choice(data, "kind", "load", DEMO_KINDS)
    elif kind == "mqtt":
        out["host"] = host(data)
        out["tcp_port"] = _int(data, "tcp_port", 1883, 1, 65535)
        out["user"] = _text(data, "user", "", USER, "letters, digits, _ . @ -")
        out["topics"] = _items(data.get("topics"), "topics", lambda item: {
            "topic": _topic(item.get("topic")),
            "path": _text(item, "path", "", JSON_PATH, "a dotted JSON path such as ENERGY.Power, or blank"),
            "key": _text(item, "key", "", LABEL, "a short name such as power or pv-power"),
            "unit": _text(item, "unit", "", UNIT_TEXT, "a unit such as W, kWh, V or A")})
    return out


def _topic(value: object) -> str:
    if not isinstance(value, str) or not TOPIC.match(value) or value.startswith("$"):
        raise ChannelError("topic is a plain MQTT topic (no + or # wildcards)")
    return value


def _items(value: object, name: str, fn) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= 24:
        raise ChannelError(f"{name} is a list of 1 to 24 items")
    out = []
    keys = set()
    for item in value:
        if not isinstance(item, dict):
            raise ChannelError(f"each of {name} is an object")
        checked = fn(item)
        if checked["key"] in keys:
            raise ChannelError(f"{name}: {checked['key']} is used twice")
        keys.add(checked["key"])
        out.append(checked)
    return out


class ChannelStore:
    """channels.json in the state directory. Every entry is checked on load and on save."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.problems: list[str] = []

    def load(self, maps: dict) -> list[dict]:
        self.problems = []
        try:
            raw = json.loads(self.path.read_text()[:2_000_000])
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as err:
            self.problems.append(f"{self.path.name} could not be read: {err}")
            return []
        out = []
        for item in (raw.get("channels") if isinstance(raw, dict) else None) or []:
            try:
                out.append(check(item, maps))
            except ChannelError as err:
                self.problems.append(f"Channel {item.get('id', '?') if isinstance(item, dict) else '?'} "
                                     f"was not loaded: {err}")
        return out[:MAX_CHANNELS]

    def save(self, channels: list[dict]) -> None:
        write_json(self.path, {"format": "power-monitor-channels/1", "channels": channels})


def write_json(path: Path, data: dict) -> None:
    """Write to a temporary file and rename it over the old one, mode 600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
