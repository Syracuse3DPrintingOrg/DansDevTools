"""SunSpec inverters over Modbus TCP: find the "SunS" marker, walk the model chain, decode what is there.

From the SunSpec Information Model Specification and the model definitions
(models 1, 101 to 103, 111 to 113 and 160). Holding registers, read with
function 3. The base is usually 40000; some devices use 0 or 50000.

- Models 101 to 103 carry integers with scale factors: value x 10^SF, where
  the scale factor is a signed register of its own.
- Models 111 to 113 carry 32-bit floats instead.
- "Not implemented" is 0xFFFF in a u16, 0x8000 in an s16 or a scale factor,
  0 in an accumulator, NaN in a float. Those are left out, not shown as zero.

Read only. Nothing in an inverter is written by this tool.
"""

from __future__ import annotations

import math
import struct
import time

from ..units import Reading
from .modbus import DeviceError, BusError, Session

MARKER = [0x5375, 0x6E53]  # "SunS"
BASES = (40000, 0, 50000)
END = 0xFFFF

STATES = {1: "Off", 2: "Sleeping (auto-shutdown)", 3: "Starting up", 4: "Tracking power point (MPPT)",
          5: "Throttled", 6: "Shutting down", 7: "Fault", 8: "Standby"}
EVT1 = {0: "Ground fault", 1: "DC over voltage", 2: "AC disconnect open", 3: "DC disconnect open",
        4: "Grid disconnect", 5: "Cabinet open", 6: "Manual shutdown", 7: "Over temperature",
        8: "Frequency above limit", 9: "Frequency under limit", 10: "AC voltage above limit",
        11: "AC voltage under limit", 12: "Blown string fuse on input", 13: "Under temperature",
        14: "Generic memory or communication error (internal)", 15: "Hardware test failure"}
MODEL_NAMES = {1: "Common", 101: "Inverter, single phase", 102: "Inverter, split phase", 103: "Inverter, three phase",
               111: "Inverter, single phase (float)", 112: "Inverter, split phase (float)",
               113: "Inverter, three phase (float)", 160: "Multiple MPPT"}


def text(regs: list[int]) -> str:
    raw = b"".join(r.to_bytes(2, "big") for r in regs)
    return raw.split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def u16(v: int) -> int | None:
    return None if v == 0xFFFF else v


def s16(v: int) -> int | None:
    return None if v == 0x8000 else v - 0x10000 if v & 0x8000 else v


def acc32(hi: int, lo: int) -> int | None:
    v = (hi << 16) | lo
    return None if v == 0 else v


def u32(hi: int, lo: int) -> int | None:
    v = (hi << 16) | lo
    return None if v == 0xFFFFFFFF else v


def f32(hi: int, lo: int) -> float | None:
    v = struct.unpack(">f", ((hi << 16) | lo).to_bytes(4, "big"))[0]
    return None if not math.isfinite(v) else v


def scaled(raw: int | None, sf: int | None) -> float | None:
    if raw is None or sf is None or not -10 <= sf <= 10:
        return None
    return raw * 10.0 ** sf


def decode_common(body: list[int]) -> dict[str, str]:
    out = {"manufacturer": text(body[0:16]), "model": text(body[16:32])}
    if len(body) >= 48:
        out["version"] = text(body[40:48])
    if len(body) >= 64:
        out["serial"] = text(body[48:64])
    return {k: v for k, v in out.items() if v}


def _faults(rd: Reading, state: int | None, evt1: int | None) -> None:
    if state is not None:
        rd.add("state", state, "", "state", STATES.get(state, f"State {state}"))
        if state == 7:
            rd.fault("The inverter reports a fault")
    if evt1:
        for bit, name in EVT1.items():
            if evt1 >> bit & 1:
                rd.fault(name)


def decode_int_inverter(body: list[int], rd: Reading) -> None:
    """Models 101, 102 and 103 (50 registers)."""
    b = body
    a_sf, v_sf, w_sf, hz_sf = s16(b[4]), s16(b[11]), s16(b[13]), s16(b[15])
    rd.add("current", scaled(u16(b[0]), a_sf), "A")
    rd.add("voltage", scaled(u16(b[8]), v_sf), "V")
    rd.add("power", scaled(s16(b[12]), w_sf), "W")
    rd.add("frequency", scaled(u16(b[14]), hz_sf), "Hz")
    rd.add("power-factor", scaled(s16(b[20]), s16(b[21])), "%")
    if rd.values["power-factor"]["value"] is not None:
        rd.values["power-factor"]["value"] /= 100  # SunSpec PF is in percent
        rd.values["power-factor"]["unit"] = ""
    rd.add("energy", scaled(acc32(b[22], b[23]), s16(b[24])), "Wh")
    rd.add("dc-current", scaled(u16(b[25]), s16(b[26])), "A")
    rd.add("dc-voltage", scaled(u16(b[27]), s16(b[28])), "V")
    rd.add("dc-power", scaled(s16(b[29]), s16(b[30])), "W")
    rd.add("temperature", scaled(s16(b[31]), s16(b[35])), "C")
    _faults(rd, u16(b[36]), u32(b[38], b[39]))


def decode_float_inverter(body: list[int], rd: Reading) -> None:
    """Models 111, 112 and 113 (60 registers)."""
    b = body

    def f(i: int) -> float | None:
        return f32(b[i], b[i + 1])

    rd.add("current", f(0), "A")
    rd.add("voltage", f(14), "V")
    rd.add("power", f(20), "W")
    rd.add("frequency", f(22), "Hz")
    pf = f(28)
    rd.add("power-factor", None if pf is None else pf / 100, "")
    rd.add("energy", f(30), "Wh")
    rd.add("dc-current", f(32), "A")
    rd.add("dc-voltage", f(34), "V")
    rd.add("dc-power", f(36), "W")
    rd.add("temperature", f(38), "C")
    _faults(rd, u16(b[46]), u32(b[48], b[49]))


def decode_mppt(body: list[int], rd: Reading) -> None:
    """Model 160: a fixed block of 8 registers, then 20 per tracker."""
    a_sf, v_sf, w_sf = s16(body[0]), s16(body[1]), s16(body[2])
    count = min(body[6] if body[6] != 0xFFFF else 0, 8, max((len(body) - 8) // 20, 0))
    for i in range(count):
        m = body[8 + 20 * i: 28 + 20 * i]
        rd.add(f"mppt{i + 1}-current", scaled(u16(m[9]), a_sf), "A")
        rd.add(f"mppt{i + 1}-voltage", scaled(u16(m[10]), v_sf), "V")
        rd.add(f"mppt{i + 1}-power", scaled(u16(m[11]), w_sf), "W")


async def read_block(s: Session, start: int, count: int, unit: int) -> list[int]:
    out: list[int] = []
    while count > 0:
        n = min(count, 120)
        out += await s.read("holding", start, n, unit)
        start += n
        count -= n
    return out


async def discover(s: Session, unit: int, base: int | str = "auto") -> tuple[int, list[dict]]:
    """The base address and every model in the chain: [{"id", "address" of the body, "length"}]."""
    for b in (BASES if base == "auto" else (int(base),)):
        try:
            if await s.read("holding", b, 2, unit) == MARKER:
                break
        except DeviceError:
            continue
    else:
        raise DeviceError(2, "No SunSpec marker (SunS) at 40000, 0 or 50000")
    models = []
    addr = b + 2
    for _ in range(80):
        mid, length = await s.read("holding", addr, 2, unit)
        if mid == END:
            break
        models.append({"id": mid, "address": addr + 2, "length": length, "name": MODEL_NAMES.get(mid, "")})
        addr += 2 + length
        if addr > 0xFFFF:
            break
    return b, models


class SunSpecDriver:
    blocking = False

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.bus = ctx.modbus_bus({**cfg, "transport": "tcp", "timeout": 2.0})
        self.unit = cfg["unit"]
        self.base: int | None = None
        self.models: list[dict] = []
        self.common: dict[str, str] = {}
        self.found = 0.0

    async def read(self) -> Reading:
        async with self.bus.session() as s:
            try:
                if not self.models or time.monotonic() - self.found > 600:
                    self.base, self.models = await discover(s, self.unit, self.cfg.get("base", "auto"))
                    self.found = time.monotonic()
                    self.common = {}
                rd = Reading()
                inverter = False
                for model in self.models:
                    mid, length = model["id"], model["length"]
                    if mid == 1 and not self.common:
                        self.common = decode_common(await read_block(s, model["address"], min(length, 66), self.unit))
                    elif mid in (101, 102, 103) and length >= 50 and not inverter:
                        decode_int_inverter(await read_block(s, model["address"], 50, self.unit), rd)
                        inverter = True
                    elif mid in (111, 112, 113) and length >= 60 and not inverter:
                        decode_float_inverter(await read_block(s, model["address"], 60, self.unit), rd)
                        inverter = True
                    elif mid == 160 and length >= 8:
                        decode_mppt(await read_block(s, model["address"], min(length, 8 + 20 * 8), self.unit), rd)
            except (DeviceError, BusError, ValueError):
                self.models = []
                raise
        if not inverter:
            rd.fault("No inverter model (101 to 103 or 111 to 113) in the SunSpec chain")
        rd.info.update(self.common)
        rd.info["models"] = ", ".join(str(m["id"]) for m in self.models)
        rd.info["base"] = str(self.base)
        return rd

    async def close(self) -> None:
        pass
