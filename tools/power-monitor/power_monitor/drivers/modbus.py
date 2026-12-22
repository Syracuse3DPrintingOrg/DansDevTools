"""Modbus RTU and TCP through pymodbus 3.16: one client per physical bus, devices read by register map.

Following the pymodbus-async-client notes:

- `device_id=` is the unit keyword (3.10 and later).
- pymodbus's own reconnect is off (`reconnect_delay=0`). Each bus keeps its
  own backoff, 0.5 s doubling to 30 s, and fails calls at once while it waits.
- One client per serial port or per host and port, with an asyncio lock
  around every transaction. A sequence that must not be split (read the
  output state, then switch it) holds the lock through `session()`.
- A poll is never cancelled while a request is in flight: the poller stops
  between transactions.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from benchkit import regmap
from benchkit.modbus import exception_text
from benchkit.ports import require_free

from ..units import Reading

log = logging.getLogger("power_monitor.modbus")
# pymodbus logs every failed frame with a dump of the last frames. The tool
# shows each failure on the channel itself, so only pymodbus's own crashes are logged.
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)


class BusError(RuntimeError):
    """The connection failed or is waiting to retry: the device's state is unknown."""


class DeviceError(RuntimeError):
    """The device answered with a Modbus exception: it is there, and refused this request."""

    def __init__(self, code: int, what: str = "") -> None:
        super().__init__((f"{what}: " if what else "") + exception_text(code))
        self.code = code


class ModbusBus:
    """One physical bus: a serial port, or a TCP host and port."""

    def __init__(self, kind: str, params: dict, client_factory=None) -> None:
        self.kind = kind
        self.params = dict(params)
        self.client_factory = client_factory
        self.client = None
        self.lock = asyncio.Lock()
        self.delay = 0.5
        self.next_try = 0.0
        self.failures = 0
        self.last_error = ""
        self.inter_frame = params.get("inter_frame_ms", 0.0) / 1000

    @property
    def label(self) -> str:
        return self.params["port"] if self.kind == "rtu" else f"{self.params['host']}:{self.params['tcp_port']}"

    def _make(self):
        if self.client_factory:
            return self.client_factory(self.kind, self.params)
        from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
        timeout = self.params.get("timeout", 1.0)
        if self.kind == "tcp":
            return AsyncModbusTcpClient(self.params["host"], port=self.params["tcp_port"], timeout=timeout,
                                        retries=0, reconnect_delay=0, reconnect_delay_max=0)
        return AsyncModbusSerialClient(self.params["port"], baudrate=self.params["baudrate"],
                                       parity=self.params["parity"], bytesize=self.params["bytesize"],
                                       stopbits=self.params["stopbits"], timeout=timeout, retries=0,
                                       reconnect_delay=0, reconnect_delay_max=0)

    def _failed(self, err: Exception) -> None:
        if self.client is not None:
            try:
                self.client.close()
            except Exception:  # noqa: BLE001 - closing a broken client must not raise
                pass
        self.client = None
        self.failures += 1
        self.last_error = str(err) or type(err).__name__
        self.next_try = time.monotonic() + self.delay
        if self.failures == 1:
            log.warning("Modbus %s: %s", self.label, self.last_error)
        self.delay = min(self.delay * 2, 30.0)

    async def _ensure(self) -> None:
        if self.client is not None and getattr(self.client, "connected", False):
            return
        wait = self.next_try - time.monotonic()
        if wait > 0:
            raise BusError(f"Not connected to {self.label} ({self.last_error}); next attempt in {wait:.1f} s")
        try:
            if self.kind != "tcp" and not self.client_factory:
                require_free(self.params["port"])
            self.client = self._make()
            ok = await self.client.connect()
        except Exception as err:  # noqa: BLE001 - any failure to open is a connection failure
            self._failed(err)
            raise BusError(f"Could not open {self.label}: {err}") from err
        if not ok:
            err = BusError(f"Could not connect to {self.label}")
            self._failed(err)
            raise err

    def _ok(self) -> None:
        if self.failures:
            log.info("Modbus %s answering again", self.label)
        self.failures = 0
        self.delay = 0.5
        self.last_error = ""

    async def _call(self, name: str, *args, what: str = "", **kw):
        await self._ensure()
        from pymodbus.exceptions import ModbusException
        try:
            reply = await getattr(self.client, name)(*args, **kw)
        except (ModbusException, TimeoutError, OSError, asyncio.TimeoutError) as err:
            self._failed(err)
            raise BusError(f"{self.label}: no answer ({err or type(err).__name__})") from err
        finally:
            if self.inter_frame:
                await asyncio.sleep(self.inter_frame)
        self._ok()
        if reply.isError():
            raise DeviceError(getattr(reply, "exception_code", 0) or 0, what)
        return reply

    @asynccontextmanager
    async def session(self):
        async with self.lock:
            yield Session(self)

    async def close(self) -> None:
        async with self.lock:
            if self.client is not None:
                try:
                    self.client.close()
                except Exception:  # noqa: BLE001
                    pass
                self.client = None


class Session:
    """Transactions on a bus while its lock is held."""

    def __init__(self, bus: ModbusBus) -> None:
        self.bus = bus

    async def read(self, table: str, start: int, count: int, unit: int) -> list:
        fn = {"holding": "read_holding_registers", "input": "read_input_registers",
              "coil": "read_coils", "discrete": "read_discrete_inputs"}[table]
        reply = await self.bus._call(fn, start, count=count, device_id=unit, what=f"{table} {start} to {start + count - 1}")
        if table in ("coil", "discrete"):
            return list(reply.bits[:count])
        regs = list(reply.registers)
        if len(regs) < count:
            raise BusError(f"{self.bus.label}: asked for {count} registers, got {len(regs)}")
        return regs[:count]

    async def write_registers(self, address: int, values: list[int], unit: int) -> None:
        if len(values) == 1:
            await self.bus._call("write_register", address, values[0], device_id=unit, what=f"write {address}")
        else:
            await self.bus._call("write_registers", address, values, device_id=unit, what=f"write {address}")

    async def write_coil(self, address: int, value: bool, unit: int) -> None:
        await self.bus._call("write_coil", address, value, device_id=unit, what=f"write coil {address}")


async def read_map(session: Session, m: dict, unit: int, names: list[str] | None = None) -> dict[str, dict]:
    """Every register of the map (or the names given), decoded. A block a device refuses is read register by register."""
    out: dict[str, dict] = {}
    for block in regmap.read_plan(m, names or None):
        try:
            values = await session.read(block["table"], block["start"], block["count"], unit)
            out.update(regmap.decode_block(m, block["table"], block["start"], values))
        except DeviceError as err:
            if err.code != 2 or len(block["names"]) == 1:
                raise
            for name in block["names"]:  # illegal address: some register in the gap does not exist
                reg = m["registers"][name]
                try:
                    values = await session.read(reg["table"], reg["address"], reg["words"], unit)
                except DeviceError as inner:
                    if inner.code == 2:
                        continue
                    raise
                out.update(regmap.decode_block(m, reg["table"], reg["address"], values))
    return out


def to_reading(decoded: dict[str, dict]) -> Reading:
    rd = Reading()
    for name, item in decoded.items():
        value = item["value"]
        rd.add(name, value, item["unit"], item["measure"] or "other", item["text"])
        for f in item["faults"]:
            rd.fault(f"{name}: {f}")
    return rd


class MapDriver:
    """A Modbus device read through its register map. Supplies (maps with [supply]) can also be written."""

    blocking = False

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.ctx = ctx
        self.m = ctx.maps[cfg["map"]]
        self.unit = cfg["unit"]
        self.bus: ModbusBus = ctx.modbus_bus(cfg)
        self.identified: bool | None = None
        self.model_value = None

    @property
    def is_supply(self) -> bool:
        s = self.m["supply"]
        return all(k in s for k in ("voltage_set", "current_set", "output_enable"))

    async def _identify(self, s: Session) -> None:
        ident = self.m.get("identify")
        if not ident or self.identified:
            return
        reg = self.m["registers"][ident["register"]]
        values = await s.read(reg["table"], reg["address"], reg["words"], self.unit)
        raw = regmap.decode_block(self.m, reg["table"], reg["address"], values)[reg["name"]]["raw"]
        self.model_value = raw
        lo, hi = ident.get("min", raw), ident.get("max", raw)
        if not (lo <= raw <= hi) or raw in ident.get("exclude", []):
            self.identified = False
            raise regmap.MapError(f"The device reports model {raw}, which the map {self.m['id']} does not fit "
                                  f"({lo} to {hi}). {ident.get('note', '')}".strip())
        self.identified = True

    async def read(self) -> Reading:
        async with self.bus.session() as s:
            await self._identify(s)
            decoded = await read_map(s, self.m, self.unit, self.cfg.get("registers") or None)
        rd = to_reading(decoded)
        if self.model_value is not None:
            rd.info["model"] = str(self.model_value)
        return rd

    async def close(self) -> None:
        pass

    # Supply control: called only by supply.py, after the writes switch and a confirmation.

    def _reg(self, role: str) -> dict:
        return self.m["registers"][self.m["supply"][role]]

    async def _read_regs(self, s: Session, roles: list[str]) -> dict[str, dict]:
        names = [self.m["supply"][r] for r in roles if r in self.m["supply"]]
        decoded = await read_map(s, self.m, self.unit, names)
        return {role: decoded.get(self.m["supply"][role]) for role in roles if role in self.m["supply"]}

    async def supply_state(self) -> dict:
        async with self.bus.session() as s:
            await self._identify(s)
            got = await self._read_regs(s, ["voltage_set", "current_set", "output_enable"])
        on_value = self.m["supply"].get("output_on", 1)
        return {"voltage_set": got["voltage_set"]["value"], "current_set": got["current_set"]["value"],
                "output_on": got["output_enable"]["raw"] == on_value, "limits": self.limits()}

    def limits(self) -> dict:
        return {what: [self._reg(role)["min"], self._reg(role)["max"]]
                for what, role in (("voltage", "voltage_set"), ("current", "current_set"))}

    def plan_write(self, op: str, value: float | None = None) -> dict:
        """What a write will put on the line, checked against the register's range. Raises MapError."""
        if op == "set_voltage":
            reg = self._reg("voltage_set")
        elif op == "set_current":
            reg = self._reg("current_set")
        elif op in ("output_on", "output_off"):
            reg = self._reg("output_enable")
            value = self.m["supply"].get(op, 1 if op == "output_on" else 0)
        else:
            raise regmap.MapError("unknown action")
        raw = regmap.to_raw(reg, float(value))
        return {"register": reg["name"], "table": reg["table"], "address": reg["address"],
                "raw": raw if isinstance(raw, bool) else list(raw), "value": float(value), "unit": reg["unit"],
                "text": (f"Write {raw if isinstance(raw, bool) else ', '.join(str(r) for r in raw)} to {reg['table']} "
                         f"register {reg['address']} ({reg['name']}) on unit {self.unit} at {self.bus.label}")}

    async def write(self, op: str, value: float | None, expect: dict | None = None) -> dict:
        """Write one supply setting and read it back. expect: setpoints seen when the write was confirmed."""
        plan = self.plan_write(op, value)
        on_value = self.m["supply"].get("output_on", 1)
        async with self.bus.session() as s:
            await self._identify(s)
            before = await self._read_regs(s, ["voltage_set", "current_set", "output_enable"])
            for role in ("voltage_set", "current_set"):
                item = before.get(role)
                reg = self._reg(role)
                v = item["value"] if item else None
                if v is None or v != v or (reg["min"] is not None and v < reg["min"]) or \
                        (reg["max"] is not None and v > reg["max"]):
                    if op != "output_off":
                        raise regmap.MapError(f"The supply reports {role.replace('_', ' ')} {v!r}, outside its range: "
                                              "nothing was written")
            was_on = before["output_enable"]["raw"] == on_value
            if op == "output_on" and expect is not None:
                for role in ("voltage_set", "current_set"):
                    if abs(before[role]["value"] - expect.get(role, float("nan"))) > 1e-9:
                        raise regmap.MapError(f"The {role.replace('_', ' ')} changed to {before[role]['value']:g} since "
                                              "this was confirmed: nothing was written. Confirm again.")
            if op == "output_on" and was_on:
                return {"ok": True, "written": False, "message": "The output was already on: nothing was written.",
                        "readback": before["output_enable"]["raw"], "was_on": True}
            reg = self.m["registers"][plan["register"]]
            if reg["table"] == "coil":
                await s.write_coil(reg["address"], bool(plan["raw"]), self.unit)
            else:
                await s.write_registers(reg["address"], plan["raw"], self.unit)
            back = (await read_map(s, self.m, self.unit, [reg["name"]]))[reg["name"]]
        want = plan["value"]
        got = back["value"]
        ok = got is not None and abs(got - want) <= abs(reg["scale"]) / 2 + 1e-9
        return {"ok": ok, "written": True, "was_on": was_on, "readback": got, "unit": reg["unit"],
                "message": (f"Read back {got:g} {reg['unit']}".strip() if ok else
                            f"Mismatch: wrote {want:g}, the supply reads back {got!r}")}
