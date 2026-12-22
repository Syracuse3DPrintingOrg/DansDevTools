"""Devices on a serial port or a raw TCP socket: SCPI bench supplies and Victron VE.Direct.

Serial ports are opened through pyserial with exclusive=True, so two channels
(or this tool and the bus monitor) never share one port by accident.

SCPI command sets, from the vendors' manuals and the community libraries
that drive them (not yet checked on a supply here):

| Supply | Set | Read | Output |
|---|---|---|---|
| Korad KA3005P (and Tenma 72-2540, RS Pro twins) | VSET1:12.00, ISET1:1.000 | VOUT1?, IOUT1?, VSET1?, ISET1? | OUT1, OUT0; STATUS? bit 6 is the output, bit 0 is CV (1) or CC (0) |
| Owon SPE series | VOLT 12.000, CURR 1.000 | MEAS:VOLT?, MEAS:CURR?, VOLT?, CURR? | OUTP ON, OUTP OFF, OUTP? |

The Korad takes commands with no line ending and answers with none, so a
reply is read until the line goes quiet. The Owon uses newlines.
"""

from __future__ import annotations

import math
import socket
import threading
import time

from benchkit.ports import require_free
from benchkit.vedirect import VeDirectParser

from ..units import Reading


class LineError(RuntimeError):
    pass


def open_serial(port: str, baudrate: int, timeout: float = 0.2):
    import serial  # pyserial, imported here so the tool starts without it
    try:
        require_free(port)
        return serial.Serial(port, baudrate=baudrate, timeout=timeout, exclusive=True)
    except OSError as err:   # a SerialException is one
        raise LineError(f"Could not open {port}: {err}") from err


class Line:
    """A byte stream: a serial port or a TCP connection, opened when first used."""

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.ctx = ctx
        self.dev = None
        self.sock: socket.socket | None = None

    @property
    def label(self) -> str:
        return self.cfg.get("port") or f"{self.cfg['host']}:{self.cfg['tcp_port']}"

    def open(self) -> None:
        if self.dev is not None or self.sock is not None:
            return
        if self.cfg.get("transport") == "tcp":
            try:
                self.sock = socket.create_connection((self.cfg["host"], self.cfg["tcp_port"]), timeout=2.0)
            except OSError as err:
                raise LineError(f"Could not connect to {self.label}: {err}") from err
            self.sock.settimeout(0.2)
        else:
            self.dev = self.ctx.open_serial(self.cfg["port"], self.cfg["baudrate"], 0.1)

    def close(self) -> None:
        for thing in (self.dev, self.sock):
            try:
                if thing is not None:
                    thing.close()
            except OSError:
                pass
        self.dev = None
        self.sock = None

    def write(self, data: bytes) -> None:
        self.open()
        try:
            if self.sock is not None:
                self.sock.sendall(data)
            else:
                self.dev.write(data)
        except OSError as err:
            self.close()
            raise LineError(f"{self.label}: {err}") from err

    def read_some(self, limit: int = 4096) -> bytes:
        """What arrives within the read timeout (0.1 to 0.2 s). Empty when the line is quiet."""
        self.open()
        try:
            if self.sock is not None:
                try:
                    data = self.sock.recv(limit)
                except (socket.timeout, TimeoutError):
                    return b""
                if not data:
                    self.close()
                    raise LineError(f"{self.label} closed the connection")
                return data
            waiting = getattr(self.dev, "in_waiting", 0) or 1
            return self.dev.read(min(max(waiting, 1), limit))
        except OSError as err:
            self.close()
            raise LineError(f"{self.label}: {err}") from err

    def drain(self) -> None:
        for _ in range(20):
            if not self.read_some():
                return


# SCPI supplies ---------------------------------------------------------------

class ScpiDriver:
    """A bench supply. Reading never changes anything; writes come only through supply.py."""

    blocking = True
    is_supply = True

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.line = Line(cfg, ctx)
        self.lock = threading.Lock()
        self.korad = cfg["model"] == "korad-ka3005p"
        self.res_v = 0.01 if self.korad else 0.001
        self.res_i = 0.001
        self.idn = ""

    # Reply lengths the Korad sends with no ending: 5 characters for a value, 1 byte for STATUS?.
    KORAD_LENGTH = {"VSET1?": 5, "ISET1?": 5, "VOUT1?": 5, "IOUT1?": 5, "STATUS?": 1}

    def _ask_raw(self, cmd: str, first: float = 1.0) -> bytes:
        """Send a query and gather the reply: up to a newline (Owon), its known length or a quiet line (Korad)."""
        self.line.write(cmd.encode() + (b"" if self.korad else b"\n"))
        want = self.KORAD_LENGTH.get(cmd) if self.korad else None
        buf = b""
        start = time.monotonic()
        quiet_since = None
        while time.monotonic() - start < first + 1.0:
            chunk = self.line.read_some(256)
            if chunk:
                buf += chunk
                quiet_since = None
                if not self.korad and b"\n" in buf:
                    break
                if (want and len(buf) >= want) or len(buf) > 256:
                    break
            else:
                if buf and self.korad:
                    if quiet_since is None:
                        quiet_since = time.monotonic()
                    elif time.monotonic() - quiet_since >= 0.05:
                        break
                if not buf and time.monotonic() - start > first:
                    break
        if not buf:
            raise LineError(f"{self.line.label}: no answer to {cmd}")
        return buf[:want] if want else buf

    def _ask(self, cmd: str, first: float = 1.0) -> str:
        return self._ask_raw(cmd, first).decode("ascii", "replace").strip()

    def _send(self, cmd: str) -> None:
        self.line.write(cmd.encode() + (b"" if self.korad else b"\n"))
        time.sleep(0.06)  # the Korad drops a command sent too soon after the last one

    @staticmethod
    def _num(text: str) -> float:
        try:
            value = float(text.strip().rstrip("VAW").strip())
        except ValueError as err:
            raise LineError(f"The supply answered {text[:40]!r}, not a number") from err
        if not math.isfinite(value):
            raise LineError("The supply answered a value that is not a number")
        return value

    def _state(self) -> dict:
        if self.korad:
            byte = self._ask_raw("STATUS?")[0]
            out = {"output_on": bool(byte & 0x40), "mode": "Constant voltage" if byte & 0x01 else "Constant current",
                   "voltage_set": self._num(self._ask("VSET1?")), "current_set": self._num(self._ask("ISET1?"))}
        else:
            o = self._ask("OUTP?").upper()
            out = {"output_on": o in ("ON", "1"), "mode": "",
                   "voltage_set": self._num(self._ask("VOLT?")), "current_set": self._num(self._ask("CURR?"))}
        out["limits"] = self.limits()
        return out

    def limits(self) -> dict:
        return {"voltage": [0.0, self.cfg["max_voltage"]], "current": [0.0, self.cfg["max_current"]]}

    def read_sync(self) -> Reading:
        with self.lock:
            try:
                if not self.idn:
                    self.line.drain()
                    try:
                        self.idn = self._ask("*IDN?")[:120]
                    except LineError:
                        self.idn = "?"
                v = self._num(self._ask("VOUT1?" if self.korad else "MEAS:VOLT?"))
                i = self._num(self._ask("IOUT1?" if self.korad else "MEAS:CURR?"))
                st = self._state()
            except LineError:
                self.line.close()
                self.idn = ""
                raise
        rd = Reading()
        rd.add("voltage", v, "V")
        rd.add("current", i, "A")
        rd.add("power", round(v * i, 4), "W")
        rd.add("voltage-setpoint", st["voltage_set"], "V", "setpoint")
        rd.add("current-setpoint", st["current_set"], "A", "setpoint")
        rd.add("output", int(st["output_on"]), "", "state", "On" if st["output_on"] else "Off")
        if st["mode"]:
            rd.info["mode"] = st["mode"]
        rd.info["identity"] = self.idn
        return rd

    def supply_state_sync(self) -> dict:
        with self.lock:
            try:
                return self._state()
            except LineError:
                self.line.close()
                raise

    def plan_write(self, op: str, value: float | None = None) -> dict:
        if op in ("set_voltage", "set_current"):
            if value is None or isinstance(value, bool) or not math.isfinite(value):
                raise ValueError("a value is a finite number")
            limit = self.cfg["max_voltage"] if op == "set_voltage" else self.cfg["max_current"]
            if not 0 <= value <= limit:
                raise ValueError(f"{value:g} is outside 0 to {limit:g} {'V' if op == 'set_voltage' else 'A'} "
                                 "(the channel's limit)")
            if self.korad:
                cmd = f"VSET1:{value:05.2f}" if op == "set_voltage" else f"ISET1:{value:.3f}"
            else:
                cmd = f"VOLT {value:.3f}" if op == "set_voltage" else f"CURR {value:.3f}"
            unit = "V" if op == "set_voltage" else "A"
        elif op in ("output_on", "output_off"):
            on = op == "output_on"
            cmd = ("OUT1" if on else "OUT0") if self.korad else ("OUTP ON" if on else "OUTP OFF")
            value, unit = float(on), ""
        else:
            raise ValueError("unknown action")
        return {"command": cmd, "value": float(value), "unit": unit, "text": f"Send {cmd} to {self.line.label}"}

    def write_sync(self, op: str, value: float | None, expect: dict | None = None) -> dict:
        plan = self.plan_write(op, value)
        with self.lock:
            try:
                before = self._state()
                for key in ("voltage_set", "current_set"):
                    lo, hi = 0.0, self.cfg["max_voltage" if key == "voltage_set" else "max_current"]
                    if op != "output_off" and not lo <= before[key] <= hi + 1e-9:
                        raise ValueError(f"The supply reports {key.replace('_', ' ')} {before[key]:g}, above this "
                                         f"channel's limit {hi:g}: nothing was sent")
                if op == "output_on":
                    if expect is not None:
                        for key in ("voltage_set", "current_set"):
                            if abs(before[key] - expect.get(key, float("nan"))) > 1e-9:
                                raise ValueError(f"The {key.replace('_', ' ')} changed to {before[key]:g} since this "
                                                 "was confirmed: nothing was sent. Confirm again.")
                    if before["output_on"]:
                        return {"ok": True, "written": False, "was_on": True,
                                "message": "The output was already on: nothing was sent."}
                self._send(plan["command"])
                after = self._state()
            except LineError:
                self.line.close()
                raise
        if op == "set_voltage":
            got, tol = after["voltage_set"], self.res_v * 0.6
        elif op == "set_current":
            got, tol = after["current_set"], self.res_i * 0.6
        else:
            got, tol = float(after["output_on"]), 0.1
        ok = abs(got - plan["value"]) <= tol + 1e-9
        return {"ok": ok, "written": True, "was_on": before["output_on"], "readback": got, "unit": plan["unit"],
                "message": f"Read back {got:g} {plan['unit']}".strip() if ok else
                f"Mismatch: sent {plan['command']}, the supply reads back {got:g}"}

    def close_sync(self) -> None:
        with self.lock:
            self.line.close()


# Victron VE.Direct -------------------------------------------------------------

class VeDirectDriver:
    """Reads the text blocks a Victron device sends each second and keeps the newest good one."""

    blocking = True

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = {**cfg, "baudrate": 19200, "transport": "serial"}
        self.line = Line(self.cfg, ctx)
        self.parser = VeDirectParser()

    def read_sync(self) -> Reading:
        good = None
        deadline = time.monotonic() + 2.5
        try:
            while time.monotonic() < deadline:
                data = self.line.read_some(4096)
                for block in self.parser.feed(data):
                    if block["ok"]:
                        good = block
                if good is not None and not data:
                    break
        except LineError:
            self.parser = VeDirectParser()
            raise
        if good is None:
            raise LineError(f"No complete VE.Direct block from {self.line.label} in 2.5 s "
                            f"({self.parser.bad} with a wrong checksum)")
        rd = Reading()
        for key, item in good["decoded"].items():
            if "value" in item:
                rd.add(key, item["value"], item.get("unit", ""), text=item.get("text", ""))
            elif item.get("text"):
                rd.info[key] = item["text"]
        for f in good["faults"]:
            rd.fault(f)
        return rd

    def close_sync(self) -> None:
        self.line.close()
