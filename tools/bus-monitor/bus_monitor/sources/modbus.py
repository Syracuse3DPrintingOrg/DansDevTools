"""Modbus RTU and TCP polling through pymodbus 3.16, and the read-only scan for unit ids.

Following the library's known traps: the unit keyword is device_id=; the
client's own reconnect is off and this module keeps its own backoff (0.5 s
doubling to 30 s); one client per physical bus (the serial port, or host and
port), shared by every source on it, with an asyncio lock around each
transaction; a stop waits for the request in flight instead of cancelling it.
"""

from __future__ import annotations

import asyncio
import time

from benchkit import ports, regmap
from benchkit.modbus import exception_text

from ..decoders.base import make_item
from .base import AsyncSource

READ = {"holding": "read_holding_registers", "input": "read_input_registers", "coil": "read_coils",
        "discrete": "read_discrete_inputs"}


class NotConnected(ConnectionError):
    pass


def _errors():
    from pymodbus.exceptions import ModbusException

    return (ModbusException, TimeoutError, asyncio.TimeoutError, OSError)


def make_client(key: tuple, cfg: dict):
    """A pymodbus client for a bus. Lazy import: pymodbus is only loaded when a poll runs."""
    from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient

    common = {"timeout": cfg.get("timeout", 1.0), "retries": 0, "reconnect_delay": 0, "reconnect_delay_max": 0}
    if key[0] == "rtu":
        ports.require_free(cfg["port"])
        return AsyncModbusSerialClient(cfg["port"], baudrate=cfg["baud"], bytesize=cfg["bytesize"],
                                       parity=cfg["parity"], stopbits=int(cfg["stopbits"]), **common)
    return AsyncModbusTcpClient(cfg["host"], port=cfg["tcp_port"], **common)


def bus_key(cfg: dict) -> tuple:
    if cfg["type"] == "modbus-rtu":
        return ("rtu", cfg["port"])
    return ("tcp", cfg["host"], cfg["tcp_port"])


class ModbusBus:
    """One physical bus. Every transaction on it goes through call()."""

    def __init__(self, key: tuple, cfg: dict, factory=make_client) -> None:
        self.key = key
        self.cfg = cfg
        self.factory = factory
        self.client = None
        self.lock = asyncio.Lock()
        self.delay = 0.5
        self.next_try = 0.0
        self.users = 0
        self.inter_frame = cfg.get("inter_frame_ms", 0) / 1000 if key[0] == "rtu" else 0

    def label(self) -> str:
        return self.key[1] if self.key[0] == "rtu" else f"{self.key[1]}:{self.key[2]}"

    def _drop(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            except Exception:  # noqa: BLE001
                pass
        self.next_try = time.monotonic() + self.delay
        self.delay = min(self.delay * 2, 30.0)

    async def _ensure(self, force: bool = False) -> None:
        if self.client is not None and self.client.connected:
            return
        wait = self.next_try - time.monotonic()
        if wait > 0 and not force:
            raise NotConnected(f"{self.label()}: not connected, next attempt in {wait:.1f} s")
        if self.client is None:
            self.client = self.factory(self.key, self.cfg)
        if not await self.client.connect():
            self._drop()
            raise NotConnected(f"{self.label()}: could not connect")

    async def call(self, method: str, *args, drop: bool = True, force: bool = False, **kwargs):
        async with self.lock:
            await self._ensure(force)
            try:
                result = await getattr(self.client, method)(*args, **kwargs)
            except _errors():
                if drop:
                    self._drop()
                raise
            else:
                self.delay = 0.5
                return result
            finally:
                if self.inter_frame:
                    await asyncio.sleep(self.inter_frame)

    async def close(self) -> None:
        async with self.lock:
            if self.client is not None:
                self.client.close()
                self.client = None


def words_bytes(values) -> bytes:
    if values and isinstance(values[0], bool):
        return bytes(int(v) for v in values)
    return b"".join(int(v).to_bytes(2, "big") for v in values)


class ModbusPollSource(AsyncSource):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.bus: ModbusBus | None = None
        self.scan: dict = {}
        self.last_values: dict = {}

    def extra(self) -> dict:
        return {"scan": self.scan, "values": self.last_values}

    async def arun(self) -> None:
        if self.bus is None:
            self.bus = self.ctx.modbus_bus(self.cfg)
        cfg = self.cfg
        while not self.stopping.is_set():
            t0 = time.monotonic()
            item = await self.poll_once()
            self.emit(item)
            if await self.sleep(cfg["interval"] - (time.monotonic() - t0)):
                return

    async def poll_once(self) -> dict:
        cfg = self.cfg
        unit = cfg["unit"]
        m = self.ctx.maps.get(cfg["map"]) if cfg["map"] else None
        if cfg["map"] and m is None:
            raise RuntimeError(f"register map {cfg['map']} is not loaded")
        reads = regmap.read_plan(m) if m else [{"table": cfg["table"], "start": cfg["address"], "count": cfg["count"]}]
        fields: dict = {"unit": unit}
        units: dict = {}
        faults: list[str] = []
        raw = b""
        answered = False
        got: list[dict] = []  # what the bytes hold, block by block
        for read in reads:
            rr = await self.bus.call(READ[read["table"]], read["start"], count=read["count"], device_id=unit)
            answered = True
            if rr.isError():
                faults.append(f"unit {unit} {read['table']} {read['start']}: {exception_text(rr.exception_code)}")
                continue
            values = list(rr.bits[:read["count"]]) if read["table"] in ("coil", "discrete") else list(rr.registers)
            raw += words_bytes(values)
            got.append({"table": read["table"], "start": read["start"], "count": len(values)})
            if m:
                for name, d in regmap.decode_block(m, read["table"], read["start"], values).items():
                    fields[name] = d["text"] or d["value"]
                    if d["unit"]:
                        units[name] = d["unit"]
                    faults += [f"{name}: {f}" for f in d["faults"]]
                    if d["alarm"]:
                        faults.append(f"{name} {d['alarm']}")
            else:
                for i, v in enumerate(values):
                    fields[f"{read['table']}_{read['start'] + i}"] = int(v)
        if answered:
            self.running(f"polling unit {unit} on {self.bus.label()}")
        shown = ", ".join(f"{k} {v}{units.get(k, '')}" for k, v in fields.items() if k != "unit")
        self.last_values = {k: v for k, v in fields.items()}
        item = make_item(f"unit {unit}: {shown}"[:300], raw, fields, faults, ok=True, units=units,
                         decoder=f"poll:{cfg['map'] or 'raw'}")
        item["reads"] = got
        return item

    async def run_scan(self, first: int, last: int, table: str, address: int) -> None:
        """Read one register from each unit id in turn. Read only; stops between requests if asked."""
        if self.bus is None:
            self.bus = self.ctx.modbus_bus(self.cfg)
        tcp = self.bus.key[0] == "tcp"
        found = []
        self.scan = {"running": True, "first": first, "last": last, "at": first, "found": found, "started": time.time()}
        errors = _errors()
        for unit in range(first, last + 1):
            if self.stopping.is_set() or self.scan.get("cancel"):
                break
            self.scan["at"] = unit
            try:
                rr = await self.bus.call(READ[table], address, count=1, device_id=unit, drop=False, force=True)
            except errors:
                await asyncio.sleep(0.02)
                continue
            if rr.isError():
                code = rr.exception_code
                if tcp and code in (10, 11):
                    # The gateway answers for it, but nothing behind it did.
                    await asyncio.sleep(0.02)
                    continue
                found.append({"unit": unit, "answer": exception_text(code)})
            else:
                found.append({"unit": unit, "answer": "answered"})
            await asyncio.sleep(0.02)
        self.scan["running"] = False
        self.scan["finished"] = time.time()
        units = ", ".join(str(f["unit"]) for f in found) or "none"
        self.emit(make_item(f"scan of units {first} to {last} on {self.bus.label()}: found {units}", b"",
                            {"found": found, "table": table, "address": address}, [], decoder="scan"))

    async def write(self, unit: int, table: str, address: int, values) -> str:
        if table == "coil":
            rr = await self.bus.call("write_coil", address, bool(values), device_id=unit)
        elif len(values) == 1:
            rr = await self.bus.call("write_register", address, values[0], device_id=unit)
        else:
            rr = await self.bus.call("write_registers", address, values, device_id=unit)
        if rr.isError():
            raise RuntimeError(f"unit {unit} refused the write: {exception_text(rr.exception_code)}")
        return "written"

    async def aclose(self) -> None:
        if self.bus is not None:
            await self.ctx.release_bus(self.bus)
            self.bus = None
