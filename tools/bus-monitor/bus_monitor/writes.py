"""Everything that sends: checked, described exactly, confirmed once, then sent.

Reading and polling never come here. Sending bytes on a serial port or a
socket, CAN frames, OBD-II requests, Modbus writes, I2C writes and SPI
transfers do, and each needs both:

1. writes on for this tool on this device (benchkit.gate, the console's Allow writes);
2. a confirmation: prepare() describes exactly what will go out and returns a
   one-time token; commit() with the same action and that token sends it.

The action is checked again at commit, and writes must still be on.

A CAN frame on an identifier another device is sending right now is refused
unless the action says anyway: two senders on one identifier make the receiver
see both values in turn, and on a vehicle that is worse than nothing.
"""

from __future__ import annotations

import ipaddress
import logging
import time

from benchkit import codec, gate, regmap

from . import plain, words
from .config import HOSTNAME
from .decoders import obd

TOOL = "bus-monitor"
log = logging.getLogger("bus-monitor")
ACTIONS = {
    "serial-send": ("serial", "modbus-sniff"),
    "tcp-send": ("tcp-client", "tcp-server"),
    "udp-send": ("udp",),
    "can-send": ("can",),
    "obd-request": ("can",),
    "modbus-write": ("modbus-rtu", "modbus-tcp"),
    "i2c-write": ("i2c",),
    "spi-transfer": ("spi",),
}
FD_LENGTHS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)


CONTESTED_S = 2.0  # an identifier heard this recently belongs to somebody


class WriteError(ValueError):
    pass


class Contested(WriteError):
    """Another device is sending this CAN identifier."""


class SendFailed(RuntimeError):
    """It was confirmed and could not be sent, or was refused."""


def _int(action: dict, key: str, lo: int, hi: int, base: int = 0) -> int:
    value = action.get(key)
    try:
        if isinstance(value, bool):
            raise ValueError
        n = int(value, base) if isinstance(value, str) else int(value)
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
    except (TypeError, ValueError) as err:
        raise WriteError(f"{key} is a whole number") from err
    if not lo <= n <= hi:
        raise WriteError(f"{key} is {lo} to {hi}")
    return n


def _bytes(action: dict, limit: int) -> bytes:
    try:
        data = codec.parse_hex(str(action.get("hex", ""))[:limit * 5], limit=limit)
    except codec.CodecError as err:
        raise WriteError(str(err)) from err
    if not data:
        raise WriteError("give the bytes to send, as hex")
    return data


def plan(manager, action: dict) -> tuple[dict, str]:
    """A clean copy of the action and the exact description of what it sends. Raises WriteError."""
    if not isinstance(action, dict):
        raise WriteError("an action is a JSON object")
    kind = action.get("type")
    if kind not in ACTIONS:
        raise WriteError(f"type is one of {', '.join(ACTIONS)}")
    sid = str(action.get("source", ""))[:40]
    cfg = manager.config_of(sid)
    src = manager.sources.get(sid)
    if cfg is None or cfg["type"] not in ACTIONS[kind]:
        raise WriteError(f"{kind} needs a source of type {' or '.join(ACTIONS[kind])}")
    if src is None or src.state != "running":
        raise WriteError(f"{cfg['name']} is not running")
    clean: dict = {"type": kind, "source": sid}
    name = cfg["name"]
    if kind in ("serial-send", "tcp-send"):
        data = _bytes(action, 1024)
        clean["hex"] = data.hex(" ")
        where = cfg["port"] if kind == "serial-send" else (
            f"{cfg['host']}:{cfg['tcp_port']}" if cfg["type"] == "tcp-client" else "every connected client")
        return clean, f"Send {len(data)} bytes to {where} ({name}): {data.hex(' ')}"
    if kind == "udp-send":
        data = _bytes(action, 1400)
        host = str(action.get("host", ""))
        try:
            host = str(ipaddress.ip_address(host))
        except ValueError:
            if not HOSTNAME.match(host):
                raise WriteError("host is an IP address or a host name") from None
        port = _int(action, "port", 1, 65535)
        clean.update(hex=data.hex(" "), host=host, port=port)
        return clean, f"Send a {len(data)}-byte UDP datagram to {host}:{port} from {name}: {data.hex(' ')}"
    if kind == "can-send":
        ext = bool(action.get("ext"))
        fd = bool(action.get("fd"))
        if fd and not cfg.get("fd"):
            raise WriteError(f"{name} is not set for CAN FD")
        can_id = _int(action, "id", 0, 0x1FFFFFFF if ext else 0x7FF, 16)
        hex_text = str(action.get("hex", "")).strip()
        try:
            data = codec.parse_hex(hex_text, limit=64) if hex_text else b""
        except codec.CodecError as err:
            raise WriteError(str(err)) from err
        if (not fd and len(data) > 8) or (fd and len(data) not in FD_LENGTHS):
            raise WriteError("a CAN frame carries 0 to 8 bytes (CAN FD: 12, 16, 20, 24, 32, 48 or 64 too)")
        clean.update(id=f"{can_id:X}", ext=ext, fd=fd, hex=data.hex(" "))
        ident = f"{can_id:08X}" if ext else f"{can_id:03X}"
        _may_talk(cfg, manager)
        heard = src.heard.get((can_id, ext), 0.0)
        if time.time() - heard < CONTESTED_S and action.get("anyway") is not True:
            raise Contested(f"Another device is sending {ident} on this bus right now. With two senders on one identifier "
                            "the receiver sees both values in turn.")
        if action.get("anyway") is True:
            clean["anyway"] = True
        return clean, f"Send one {'CAN FD' if fd else 'CAN'} frame on {cfg['interface']}: {ident} [{len(data)}] {data.hex(' ')}"
    if kind == "obd-request":
        mode = _int(action, "mode", 1, 10, 16)
        pid = action.get("pid")
        pid_n = _int(action, "pid", 0, 255, 16) if pid not in (None, "") else None
        ext = bool(action.get("ext"))
        try:
            can_id, data = obd.request_frame(mode, pid_n, ext)
        except ValueError as err:
            raise WriteError(str(err)) from err
        _may_talk(cfg, manager)
        clean.update(mode=f"{mode:02X}", pid="" if pid_n is None else f"{pid_n:02X}", ext=ext)
        ident = f"{can_id:08X}" if ext else f"{can_id:03X}"
        return clean, (f"Ask every OBD-II module on {cfg['interface']}: {ident} [8] {data.hex(' ')} "
                       f"({obd.MODES.get(mode, 'mode')}{'' if pid_n is None else f', PID {pid_n:02X}'})")
    if kind == "modbus-write":
        unit = _int(action, "unit", 1, 247)
        m = manager.maps.get(cfg["map"]) if cfg["map"] else None
        reg_name = str(action.get("register", ""))
        if reg_name:
            if not m or reg_name not in m["registers"]:
                raise WriteError(f"{reg_name[:60]} is not a register of {cfg['map'] or 'this source (it has no map)'}")
            reg = m["registers"][reg_name]
            value = action.get("value")
            try:
                value = float(value)
            except (TypeError, ValueError) as err:
                raise WriteError("value is a number") from err
            try:
                raw = regmap.to_raw(reg, value)
            except regmap.MapError as err:
                raise WriteError(str(err)) from err
            table, address = reg["table"], reg["address"]
            values = raw if isinstance(raw, list) else bool(raw)
            clean.update(unit=unit, register=reg_name, value=value)
            shown = f"{reg_name} = {value:g} {reg['unit']}".strip()
        else:
            table = action.get("table", "holding")
            if table not in ("holding", "coil"):
                raise WriteError("table is holding or coil")
            address = _int(action, "address", 0, 65535)
            if table == "coil":
                values = bool(_int(action, "value", 0, 1))
                shown = f"coil {address} = {int(values)}"
                clean.update(unit=unit, table=table, address=address, value=int(values))
            else:
                raw_values = action.get("values")
                if isinstance(raw_values, str):
                    raw_values = [v for v in raw_values.replace(",", " ").split() if v]
                if not isinstance(raw_values, list) or not 1 <= len(raw_values) <= 120:
                    raise WriteError("values is a list of 1 to 120 register values")
                values = [_int({"v": v}, "v", 0, 65535) for v in raw_values]
                shown = f"registers {address} to {address + len(values) - 1} = {values}"
                clean.update(unit=unit, table=table, address=address, values=values)
        if table == "coil":
            fc = "function 5"
            detail = f"{'ON (FF00)' if values else 'OFF (0000)'}"
        else:
            fc = "function 6" if len(values) == 1 else "function 16"
            detail = " ".join(f"{v:04X}" for v in values)
        clean["_send"] = {"table": table, "address": address, "values": values}
        return clean, f"Write to unit {unit} on {name}: {shown}, {fc} at {table} {address}: {detail}"
    if kind == "i2c-write":
        addr = _int(action, "address", 0x03, 0x77, 16)
        reg = _int(action, "register", 0, 255, 16)
        data = _bytes(action, 32)
        clean.update(address=f"{addr:02X}", register=f"{reg:02X}", hex=data.hex(" "))
        return clean, f"Write to I2C device 0x{addr:02X} on {cfg['bus']}, register 0x{reg:02X}: {data.hex(' ')}"
    if kind == "spi-transfer":
        data = _bytes(action, 64)
        clean["hex"] = data.hex(" ")
        return clean, f"Clock out {len(data)} bytes on {cfg['device']}: {data.hex(' ')}"
    raise WriteError("unknown action")


def _may_talk(cfg: dict, manager) -> None:
    if cfg.get("bitrate") and cfg.get("listen_only", True) and manager.canlink is not None:
        raise WriteError(f"{cfg['name']} only listens. Turn Listen Only off in its settings to send on this bus.")


def on_the_wire(manager, action: dict) -> str:
    """The bytes a send puts on the wire, as hex: the whole frame for Modbus, the payload for the rest."""
    kind = action["type"]
    if kind == "obd-request":
        return obd.request_frame(int(action["mode"], 16), int(action["pid"], 16) if action["pid"] else None, action["ext"])[1].hex(" ").upper()
    if kind == "modbus-write":
        s = action["_send"]
        head = bytes([action["unit"]])
        at = s["address"].to_bytes(2, "big")
        if s["table"] == "coil":
            pdu = bytes([5]) + at + (b"\xff\x00" if s["values"] else b"\x00\x00")
        elif len(s["values"]) == 1:
            pdu = bytes([6]) + at + s["values"][0].to_bytes(2, "big")
        else:
            data = b"".join(v.to_bytes(2, "big") for v in s["values"])
            pdu = bytes([16]) + at + len(s["values"]).to_bytes(2, "big") + bytes([len(data)]) + data
        frame = head + pdu
        if manager.config_of(action["source"])["type"] == "modbus-rtu":
            frame += codec.crc16_modbus(frame).to_bytes(2, "little")
        return frame.hex(" ").upper()
    if kind == "i2c-write":
        return f"{action['register']} {action['hex']}".upper()
    return action.get("hex", "").upper()


def in_words(manager, action: dict) -> str:
    """What a send does, in a sentence a person can say yes or no to."""
    cfg = manager.config_of(action["source"])
    kind, name = action["type"], cfg["name"]
    if kind == "modbus-write":
        if "register" in action:
            reg = manager.maps[cfg["map"]]["registers"][action["register"]]
            value = words.shown(action["register"], action["value"], {action["register"]: reg["unit"]})
            return f"Set {words.lower(words.label(action['register']))} of unit {action['unit']} to {value}"
        if action["table"] == "coil":
            return f"Switch coil {action['address']} of unit {action['unit']} {'on' if action['value'] else 'off'}"
        first, n = action["address"], len(action["values"])
        where = f"register {first}" if n == 1 else f"registers {first} to {first + n - 1}"
        values = ", ".join(map(str, action["values"][:8])) + (" and more" if n > 8 else "")
        return f"Write {values} to holding {where} of unit {action['unit']}"
    if kind == "obd-request":
        pid = int(action["pid"], 16) if action["pid"] else None
        what = words.lower(words.label(obd.PIDS[pid][0])) if pid in obd.PIDS else words.lower(obd.MODES.get(int(action["mode"], 16), "data"))
        return f"Ask every module in the car for {what}"
    if kind == "can-send":
        return f"Send one frame with identifier {action['id'].zfill(8 if action['ext'] else 3)} on {name}"
    n = len(action.get("hex", "").split())
    some = f"{n} byte{'' if n == 1 else 's'}"
    return {"serial-send": f"Send {some} on {name}", "tcp-send": f"Send {some} to {name}",
            "udp-send": f"Send {some} to {action.get('host')}, port {action.get('port')}",
            "i2c-write": f"Write {some} to device 0x{action.get('address')}, register 0x{action.get('register')}",
            "spi-transfer": f"Clock {some} out to {name}"}[kind]


def public(action: dict) -> dict:
    return {k: v for k, v in action.items() if not k.startswith("_")}


def execute(manager, action: dict) -> str:
    kind = action["type"]
    src = manager.sources[action["source"]]
    if kind in ("serial-send", "tcp-send"):
        n = src.send(bytes.fromhex(action["hex"]))
        return f"sent {n} bytes"
    if kind == "udp-send":
        n = src.send_to(action["host"], action["port"], bytes.fromhex(action["hex"]))
        return f"sent {n} bytes"
    if kind == "can-send":
        return src.send(int(action["id"], 16), bytes.fromhex(action["hex"]), action["ext"], action["fd"])
    if kind == "obd-request":
        can_id, data = obd.request_frame(int(action["mode"], 16), int(action["pid"], 16) if action["pid"] else None,
                                         action["ext"])
        return src.send(can_id, data, action["ext"], False)
    if kind == "modbus-write":
        s = action["_send"]
        return manager.on_loop(src.write(action["unit"], s["table"], s["address"], s["values"]), 15)
    if kind == "i2c-write":
        return src.write(int(action["address"], 16), int(action["register"], 16), bytes.fromhex(action["hex"]))
    if kind == "spi-transfer":
        reply = src.transfer(bytes.fromhex(action["hex"]))
        return f"sent; the device answered {reply.hex(' ')}"
    raise WriteError("unknown action")


class Writes:
    def __init__(self, manager) -> None:
        self.manager = manager
        self.confirmations = gate.Confirmations(ttl=60)

    def describe(self, action: dict) -> dict:
        """What a send would put on the wire. Sends nothing, so it works with writes off."""
        clean, summary = plan(self.manager, action)
        out = {"summary": summary, "action": public(clean), "words": in_words(self.manager, clean),
               "bytes": on_the_wire(self.manager, clean)}
        src = self.manager.sources[clean["source"]]
        if clean.get("register") and clean["type"] == "modbus-write" and clean["register"] in getattr(src, "last_values", {}):
            reg = clean["register"]
            unit = self.manager.maps[src.cfg["map"]]["registers"][reg]["unit"]
            out["now"] = words.shown(reg, src.last_values[reg], {reg: unit})
        return out

    def prepare(self, action: dict) -> dict:
        gate.require_writes(TOOL)
        told = self.describe(action)
        return {"token": self.confirmations.issue(told["action"]), "expires_in": 60, **told}

    def commit(self, token: str, action: dict) -> dict:
        gate.require_writes(TOOL)
        clean, summary = plan(self.manager, action)
        if not self.confirmations.redeem(str(token or "")[:100], public(clean)):
            raise WriteError("that confirmation is used, expired or for a different action; prepare it again")
        try:
            result = execute(self.manager, clean)
        except (AttributeError, TypeError, LookupError, NameError) as err:
            log.exception("a send failed inside the tool")
            raise SendFailed("Something went wrong inside this tool, and it is not certain whether it was sent.") from err
        except Exception as err:
            raise SendFailed(plain.send_error(str(err) or err.__class__.__name__)) from err
        self.manager.record(clean["source"], {"summary": f"{summary}: {result}"[:300], "bytes": "",
                                              "fields": {"action": public(clean), "result": str(result)[:200]},
                                              "faults": [], "ok": True}, kind="write", limit=False)
        return {"summary": summary, "result": result}
