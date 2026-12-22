"""Search a bus for Modbus devices by asking each unit number for one register.

This transmits, unlike listening: every question is a read (functions 3 and 4,
and 43 for the device's name), never a write. It must not run on a line another
master is polling. It stops at the first line setting where anything answered,
since a bus runs at one speed, unless every setting was asked for.

A refusal counts as a device: it is there and answering. Only a gateway's own
"nobody there" (exceptions 10 and 11) does not. Each device found is asked what
it is, by name where it can tell (function 43) and by its registers where a
register map fits, and becomes a source ready to be added.
"""

from __future__ import annotations

import asyncio
import time

from benchkit import regmap

from . import match
from .config import BAUDS, SERIAL_PATH, _host
from .sources.modbus import READ, ModbusBus, _errors, bus_key
from .words import EXCEPTION_WORDS, label, lower, shown

SWEEP = [(baud, parity) for baud in (9600, 19200, 115200, 38400, 57600, 4800, 2400) for parity in ("N", "E")] + [
    (9600, "O"), (19200, "O")]
PARITY_WORDS = {"N": "no parity", "E": "even parity", "O": "odd parity"}
SAMPLE = 6
PATIENCE_EACH = 12.0  # seconds spent finding out what one device is


class ScanError(ValueError):
    pass


def _whole(value, lo: int, hi: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ScanError(f"{what} is a whole number from {lo} to {hi}.")
    return value


def check(raw: dict) -> dict:
    """A clean scan request, or ScanError with a sentence."""
    first = _whole(raw.get("first", 1), 1, 247, "The first unit")
    last = _whole(raw.get("last", 16), 1, 247, "The last unit")
    if last < first:
        raise ScanError("The last unit comes before the first.")
    out = {"first": first, "last": last, "every": raw.get("every") is True}
    if raw.get("host"):
        host = _host(raw["host"])
        if not host:
            raise ScanError("The address is an IP address or a host name.")
        out.update(host=host, tcp_port=_whole(raw.get("tcp_port", 502), 1, 65535, "The port"), settings=[None])
        return out
    port = raw.get("port")
    if not isinstance(port, str) or not SERIAL_PATH.match(port) or ".." in port:
        raise ScanError("Choose a port from the list.")
    out["port"] = port
    if raw.get("baud"):
        if raw["baud"] not in BAUDS or raw.get("parity", "N") not in PARITY_WORDS:
            raise ScanError("Choose the baud rate and parity from the lists.")
        out["settings"] = [(raw["baud"], raw.get("parity", "N"))]
    else:
        out["settings"] = list(SWEEP)
    return out


def patience(setting: tuple[int, str] | None) -> float:
    """How long to wait for an answer: the question, up to 100 ms of thinking, the reply, and a slow USB adapter."""
    return 0.6 if setting is None else 0.16 + 30 * 11 / setting[0]


class Scan:
    def __init__(self, manager) -> None:
        self.manager = manager
        self.state: dict = {"running": False}
        self.cancel = False
        self.future = None

    def running(self) -> bool:
        return bool(self.future and not self.future.done())

    def start(self, raw: dict, loan=None) -> dict:
        want = check(raw)
        if self.running():
            raise ScanError("A search is already running. Stop it first.")
        self.cancel = False
        units = want["last"] - want["first"] + 1
        self.state = {"running": True, "port": want.get("port", ""), "host": want.get("host", ""), "found": [], "done": 0,
                      "total": units * len(want["settings"]), "says": "Opening the port" if "port" in want else "Connecting",
                      "started": time.time(),
                      "seconds": round(units * sum(patience(s) + 0.02 for s in want["settings"]))}
        self.future = asyncio.run_coroutine_threadsafe(self._run(want, loan), self.manager.loop)
        return self.status()

    def stop(self) -> None:
        self.cancel = True
        if self.future:
            try:
                self.future.result(6)
            except Exception:  # noqa: BLE001 - stopping is all that matters
                pass

    def status(self) -> dict:
        return {**self.state, "found": list(self.state.get("found", []))}

    async def _run(self, want: dict, loan) -> None:
        problem = ""
        try:
            await self._sweep(want)
        except Exception as err:  # noqa: BLE001 - the page gets a sentence whatever happened
            from .plain import error

            kind = {"type": "modbus-rtu", "port": want["port"]} if "port" in want else \
                {"type": "modbus-tcp", "host": want["host"], "tcp_port": want["tcp_port"]}
            says = error({**kind, "unit": want["first"]}, str(err) or err.__class__.__name__)
            problem = f"{says['title']}. {says['text']}"
        finally:
            if loan is not None:
                await asyncio.get_running_loop().run_in_executor(None, loan.restore)
        found = self.state["found"]
        if problem:
            says = problem
        elif found:
            says = f"Found {len(found)} device{'' if len(found) == 1 else 's'}."
        elif self.cancel:
            says = "Stopped. Nothing had answered yet."
        else:
            says = ("Nothing answered. Check the power, A and B (swapping them is harmless), the ground, and whether the "
                    "device's number is outside the range that was asked." if "port" in want else
                    "The gateway is there, but none of these units answered. Check the unit numbers.")
        self.state.update(running=False, says=says, problem=bool(problem), finished=time.time())

    def _cfg(self, want: dict, setting: tuple[int, str] | None) -> dict:
        wait = patience(setting)
        if setting is None:
            return {"type": "modbus-tcp", "host": want["host"], "tcp_port": want["tcp_port"], "timeout": wait}
        return {"type": "modbus-rtu", "port": want["port"], "baud": setting[0], "parity": setting[1], "bytesize": 8,
                "stopbits": 1, "timeout": wait, "inter_frame_ms": 20}

    async def _sweep(self, want: dict) -> None:
        errors = _errors()
        for setting in want["settings"]:
            cfg = self._cfg(want, setting)
            bus = ModbusBus(bus_key(cfg), cfg, self.manager.modbus_factory)
            where = f"at {setting[0]} baud, {PARITY_WORDS[setting[1]]}" if setting else f"at {want['host']}"
            hits = 0
            try:
                for unit in range(want["first"], want["last"] + 1):
                    if self.cancel:
                        return
                    self.state.update(says=f"Asking unit {unit} {where}", at=unit)
                    answer = await self._ask(bus, unit, errors, connect=unit == want["first"])
                    self.state["done"] += 1
                    if answer is None:
                        continue
                    hits += 1
                    self.state["says"] = f"Unit {unit} answered. Finding out what it is"
                    self.state["found"].append(await self._what(bus, unit, cfg, answer, errors))
            finally:
                await bus.close()
            if hits and not want["every"]:
                return

    async def _ask(self, bus: ModbusBus, unit: int, errors: tuple, connect: bool) -> str | None:
        """What a unit said to being asked for one register, or None for nothing."""
        for table in ("holding", "input"):
            try:
                rr = await bus.call(READ[table], 0, count=1, device_id=unit, drop=False, force=True)
            except errors:
                if connect and (bus.client is None or not bus.client.connected):
                    raise  # the port or the host is the problem, not this unit
                await asyncio.sleep(0.02)
                return None
            if not rr.isError():
                return "answered"
            code = rr.exception_code
            if code in (10, 11):
                return None
            if code != 1:  # "I do not know that function" is worth one more question
                return f"answered: {EXCEPTION_WORDS.get(code, f'exception {code}')}"
        return "answered: it does not know functions 3 and 4"

    async def _read(self, bus: ModbusBus, unit: int, table: str, address: int, count: int, errors: tuple) -> list[int] | None:
        try:
            rr = await bus.call(READ[table], address, count=count, device_id=unit, drop=False, force=True)
        except errors:
            return None
        return None if rr.isError() else list(rr.registers)

    async def _name(self, bus: ModbusBus, unit: int, errors: tuple) -> str:
        """The device's own words for itself (function 43). Most cheap meters do not have any."""
        try:
            rr = await bus.call("read_device_information", read_code=1, object_id=0, device_id=unit, drop=False, force=True)
        except (*errors, AttributeError, TypeError):
            return ""
        info = getattr(rr, "information", None)
        if rr.isError() or not isinstance(info, dict):
            return ""
        words = [v.decode("ascii", "replace").strip("\x00 ") if isinstance(v, bytes) else str(v) for v in (info.get(i) for i in (0, 1, 2)) if v]
        return " ".join("".join(c for c in w if c.isprintable()) for w in words)[:120]

    async def _what(self, bus: ModbusBus, unit: int, cfg: dict, answer: str, errors: tuple) -> dict:
        name = await self._name(bus, unit, errors)
        transport = "rtu" if cfg["type"] == "modbus-rtu" else "tcp"
        maps = [m for m in self.manager.maps.values() if m["transport"] == transport or transport == "tcp"]
        maps.sort(key=lambda m: (match.model_register(m) is None, m["defaults"].get("baudrate") != cfg.get("baud")))
        have: dict[tuple, list[int] | None] = {}

        async def read(table: str, start: int, count: int) -> list[int] | None:
            key = (table, start, count)
            if key not in have:
                have[key] = await self._read(bus, unit, table, start, count, errors)
            return have[key]

        best: list[dict] = []
        # A device that stays silent instead of refusing costs a timeout for every register it lacks.
        end = time.monotonic() + PATIENCE_EACH
        for m in maps:
            if self.cancel or time.monotonic() > end:
                break
            reg = match.model_register(m)
            if reg:
                words = await read(reg["table"], reg["address"], reg["words"])
                if words and match.is_model(m, regmap.decode_block(m, reg["table"], reg["address"], words)[reg["name"]]["raw"]):
                    best = [{"id": m["id"], "title": m["title"], "score": 1.0, "sure": True}]
                    break
                continue
            blocks = []
            for r in [x for x in regmap.read_plan(m) if x["table"] in ("holding", "input")][:3]:
                words = await read(r["table"], r["start"], r["count"])
                if words is None:
                    blocks = []
                    break  # a register the map needs is not there
                blocks.append((r["table"], r["start"], words))
            if blocks:
                best += match.from_blocks({m["id"]: m}, blocks)
        best.sort(key=lambda x: (not x["sure"], -x["score"]))
        fits = best[0] if best else None
        m = self.manager.maps.get(fits["id"]) if fits else None
        sample = []
        if m:
            for (table, start, _), words in have.items():
                if not words or len(sample) >= SAMPLE:
                    continue
                for reg_name, d in regmap.decode_block(m, table, start, words).items():
                    if d["measure"] and d["measure"] not in ("setpoint", "other") and len(sample) < SAMPLE:
                        value = shown(reg_name, d["text"] or d["value"], {reg_name: d["unit"]})
                        if (label(reg_name), value) not in sample:
                            sample.append((label(reg_name), value))
        source = {k: v for k, v in cfg.items() if k not in ("timeout",)}
        source.update(name=(m["title"] if m else name or f"Modbus unit {unit}")[:60], unit=unit, map=m["id"] if m else "")
        if m is None:
            source.update(table="holding", address=0, count=10)
        what = f"{'It is' if fits['sure'] else 'It looks like'} a{'n' if fits['title'][0] in 'AEIOU' else ''} {fits['title']}" if fits else \
            "No register map here fits it"
        return {"unit": unit, "answer": answer, "name": name, "map": fits, "says": what, "baud": cfg.get("baud", 0),
                "parity": cfg.get("parity", ""), "sample": [{"label": a, "value": b, "words": f"{lower(a)} {b}"} for a, b in sample], "cfg": source}
