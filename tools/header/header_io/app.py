"""Pins and Buses: the 40-pin header of a Raspberry Pi on a touch screen.

GET  /api/state                     the board, the writes switch, what is driven
GET  /api/pins, /api/pins/<gpio>    what each pin is and is doing     GET /api/levels?since=
POST /api/pins/<gpio>               {"do": "input" | "output" | "blink" | "hold" | "release" | "put_back" | "test", ...}
GET  /api/jobs/<id>                 what goes where
/api/i2c...                         scan, identify, read, registers, write
/api/spi..., /api/w1...             flash chips and temperature probes
/api/measure..., /api/make...       one signal measured, one signal made
/api/capture, /api/captures...      the logic analyzer, its captures and their decoders

Everything that changes a pin or sends a value needs the writes switch. An answer {"confirm": token, "says": ...}
means a person has to agree first: the same request with the token goes through, once.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, board, capture, decode, i2c, maker, parts, record, sensors, sigrok, spi, waves
from . import uibroker_theme as theme
from .hardware import BoardError, Hardware
from .onewire import OneWire
from .pins import Pins

STATIC = Path(__file__).parent / "static"
TOOL = "header"
KEEP = 20   # captures
CAPTURE_ID = re.compile(r"^[0-9a-f]{12}$")
log = logging.getLogger("header")


class Real:
    """What there is on a Raspberry Pi. demo.py has another of these."""

    def __init__(self) -> None:
        self.board = Hardware()

    def onewire(self, state_dir: Path) -> OneWire:
        return OneWire(state_dir)

    def i2c_buses(self) -> list[dict]:
        return i2c.buses()

    def i2c_open(self, n: int):
        return i2c.Bus(n)

    def spi_ports(self) -> list[dict]:
        return spi.ports()

    def spi_open(self, path: str):
        return spi.Spi(path)


class Tool:
    def __init__(self, state_dir: Path, real) -> None:
        self.real, self.hw, self.dir = real, real.board, state_dir
        self.confirms = gate.Confirmations()
        self.pins = Pins(self.hw, state_dir)
        self.recorder, self.meter = record.Recorder(self.hw, self.pins), record.Meter(self.hw, self.pins)
        self.recorder.done = self.keep
        self.maker = maker.Maker(self.hw, self.pins)
        self.w1 = real.onewire(state_dir)
        self.copy = spi.Copy(state_dir)
        self.decoders, self.analyzers = sigrok.Decoders(state_dir), sigrok.Analyzers()
        self.open: dict[int, object] = {}                      # I2C buses
        self.sessions: dict[tuple[int, int], sensors.Session] = {}
        self.scans: dict[int, dict] = {}
        self.memory = b""
        self.shelf = state_dir / "captures"
        self.shelf.mkdir(exist_ok=True)
        self.captures: dict[str, capture.Capture] = {}

    def close(self) -> None:
        self.recorder.finish()
        self.meter.finish()
        self.maker.stop()
        self.pins.close()
        self.w1.close()
        self.copy.stop.set()
        for session in self.sessions.values():
            session.close()
        for bus in self.open.values():
            bus.close()

    # Asking first ---------------------------------------------------------------------------

    def writes(self) -> None:
        gate.require_writes(TOOL)

    def agreed(self, body: dict, action: dict, says: str) -> dict | None:
        """None when a person has agreed to this action, else the question for the page."""
        if self.confirms.redeem(str(body.get("confirm", ""))[:64], action):
            return None
        return {"confirm": self.confirms.issue(action), "says": says}

    def take(self, body: dict, gpios: list[int], what: str) -> tuple[bool, dict | None]:
        """(whether special functions may be stopped, the question still open) for pins about to be set."""
        asks = [a for a in (self.pins.needs_ask(g) for g in gpios) if a]
        if not asks:
            return False, None
        return True, self.agreed(body, {"do": what, "pins": gpios}, " ".join(asks))

    # Captures -------------------------------------------------------------------------------

    def keep(self, cap: capture.Capture) -> None:
        cap.id = uuid.uuid4().hex[:12]
        cap.title = cap.title or ", ".join(c.name for c in cap.channels[:4]) + ("..." if len(cap.channels) > 4 else "")
        self.save(cap)
        kept = sorted(self.shelf.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in kept[KEEP:]:
            old.unlink(missing_ok=True)
            self.captures.pop(old.stem, None)

    def save(self, cap: capture.Capture) -> None:
        self.captures[cap.id] = cap
        while len(self.captures) > 4:      # in memory: the last few. The rest are read from their files.
            self.captures.pop(next(iter(self.captures)))
        try:
            tmp = self.shelf / f"{cap.id}.tmp"
            tmp.write_text(cap.dump())
            os.replace(tmp, self.shelf / f"{cap.id}.json")
        except OSError:
            cap.notes.append("This capture could not be kept: the device's storage may be full.")

    def capture(self, ident: str) -> capture.Capture:
        if not CAPTURE_ID.match(ident):
            raise HTTPException(404, "There is no such capture.")
        if ident not in self.captures:
            try:
                self.captures[ident] = capture.Capture.load((self.shelf / f"{ident}.json").read_text(), ident)
            except (OSError, ValueError, KeyError, TypeError):
                raise HTTPException(404, "That capture is gone. The last 20 are kept.") from None
        return self.captures[ident]

    def shelf_list(self) -> list[dict]:
        out = []
        for path in sorted(self.shelf.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:KEEP]:
            try:
                out.append(self.capture(path.stem).meta())
            except HTTPException:
                continue
        return out

    # I2C --------------------------------------------------------------------------------------

    def bus(self, n: int):
        """A bus on the header or behind a USB adapter, and no other: the touch screen has one of its own."""
        found = next((b for b in self.real.i2c_buses() if b["n"] == n and b["open"]), None)
        if not found:
            raise HTTPException(404, "That bus is not there. It may have been unplugged.")
        if n not in self.open:
            self.open[n] = self.real.i2c_open(n)
        return self.open[n], found

    def part(self, n: int, address: int):
        bus, found = self.bus(n)
        if not i2c.FIRST <= address <= i2c.LAST:
            raise HTTPException(400, "An I2C address is 0x08 to 0x77.")
        if address in found["taken"]:
            raise HTTPException(409, f"The system itself uses the part at 0x{address:02X} ({found['taken'][address]}), so it is "
                                     "left alone here.")
        return bus

    def session(self, n: int, address: int, name: str, options: dict) -> sensors.Session:
        bus, key = self.part(n, address), (n, address)
        got = self.sessions.get(key)
        if got is None or got.name != name or got.options != options:
            keep = got.dev.state if got and got.name == name else None
            if got and keep is None:
                got.close()
            new = sensors.Session(bus, address, name, options)
            if keep is not None:           # another shunt value: the same part, still awake
                new.dev.state, new.dev.restore = keep, got.dev.restore
            got = self.sessions[key] = new
        for other in [k for k, s in self.sessions.items() if k != key and time.monotonic() - s.used > 60]:
            self.sessions.pop(other).close()
        return got


def whole(body: dict, name: str, label: str, low: int, high: int) -> int:
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise HTTPException(400, f"{label} is a whole number from {low} to {high}.")
    return value


def trigger_of(body: dict, gpios: list[int]) -> dict | None:
    """The page's trigger as levels to wait for."""
    t = body.get("trigger")
    if not isinstance(t, dict) or t.get("kind") in (None, "none"):
        return None
    if t["kind"] == "pattern":
        want = t.get("levels")
        pairs = [(int(g), v) for g, v in want.items() if str(g).isdigit()] if isinstance(want, dict) else []
        if not pairs or any(g not in gpios or v not in (0, 1) for g, v in pairs):
            raise HTTPException(400, "Give the pattern a level for at least one of the captured pins.")
        return {"care": sum(1 << g for g, _ in pairs), "want": sum(v << g for g, v in pairs), "edge": False}
    gpio = t.get("gpio")
    if gpio not in gpios:
        raise HTTPException(400, "The trigger has to be one of the captured pins.")
    if t["kind"] == "level" and t.get("level") in (0, 1):
        return {"care": 1 << gpio, "want": t["level"] << gpio, "edge": False}
    if t["kind"] == "edge" and t.get("edge") in ("rising", "falling", "either"):
        want = {"rising": 1 << gpio, "falling": 0, "either": None}[t["edge"]]
        return {"care": 1 << gpio, "want": want, "edge": True}
    raise HTTPException(400, "Choose an edge, a level or a pattern for the trigger.")


def create_app(state_dir: Path | None = None, real=None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("HEADER_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = real or Real()
    tool = Tool(state_dir, real)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tool.w1.start()
        yield
        tool.close()

    app = FastAPI(title="Pins and Buses", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tool = tool
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(BoardError)
    async def board_error(request: Request, err: BoardError):
        return JSONResponse({"detail": str(err)}, status_code=409)

    @app.exception_handler(gate.WritesOff)
    async def writes_off(request: Request, err: gate.WritesOff):
        return JSONResponse({"detail": str(err)}, status_code=403)

    def page(name: str, request: Request) -> Response:
        text = web.page((STATIC / name).read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "version": __version__, "header": tool.pins.info["ok"]}

    @app.get("/favicon.ico")
    def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    @app.get("/panel")
    def panel(request: Request):
        return page("panel.html", request)

    @app.get("/api/summary")
    def summary():
        return tool.pins.summary()

    @app.get("/api/state")
    def state():
        return {"version": __version__, "demo": tool.hw.demo, "writes": gate.writes_state(TOOL)["on"], "board": tool.pins.info,
                "summary": tool.pins.summary()}

    # Pins ---------------------------------------------------------------------------------------

    @app.get("/api/pins")
    def pins():
        return {"pins": tool.pins.pins(), "writes": gate.writes_state(TOOL)["on"], "summary": tool.pins.summary()}

    @app.get("/api/levels")
    def levels(since: float = 0.0):
        return tool.pins.levels(since)

    @app.get("/api/jobs/{ident}")
    def jobs(ident: str):
        got = board.job(ident, tool.pins.pins())
        if not got:
            raise HTTPException(404, "There is no such thing in the list.")
        return got

    @app.get("/api/jobs")
    def all_jobs():
        return [{k: j[k] for k in ("id", "title", "icon", "text")} for j in board.JOBS]

    @app.post("/api/pins/release")
    def release():
        tool.maker.stop()
        return {"ok": True, "released": tool.pins.release_all()}   # turning things off never needs the switch

    @app.post("/api/pins/test")
    def test_all():
        tool.writes()
        out = []
        for pin in tool.pins.pins():
            if pin.get("state") == "free" and pin["gpio"] not in (0, 1):
                got = record.self_test(tool.hw, tool.pins, pin["gpio"], 10)
                out.append({**got, "place": pin["place"], "name": pin["name"]})
        return {"pins": out}

    @app.get("/api/pins/{gpio}")
    def pin(gpio: int):
        return {**tool.pins.one(gpio), "writes": gate.writes_state(TOOL)["on"]}

    @app.post("/api/pins/{gpio}")
    def set_pin(gpio: int, body: dict = Body(...)):
        what = body.get("do")
        tool.pins.check(gpio)
        if what == "release" and gpio in tool.pins.jobs and tool.pins.jobs[gpio]["use"] in ("output", "blink", "hold"):
            tool.pins.let_go(gpio)
            return tool.pins.one(gpio)
        tool.writes()
        if what == "put_back":
            tool.pins.put_back(gpio)
        elif what == "test":
            return record.self_test(tool.hw, tool.pins, gpio)
        elif what in ("input", "output", "blink", "hold"):
            over, question = tool.take(body, [gpio], "set")
            if question:
                return question
            if what == "input":
                tool.pins.set_input(gpio, str(body.get("pull", ""))[:8], over)
            elif what == "output":
                tool.pins.set_output(gpio, body.get("level"), over)
            elif what == "blink":
                tool.pins.blink(gpio, body.get("hz"), over)
            else:
                tool.pins.hold(gpio, body.get("level"), over)
                return {"ok": True}      # several times a second while the finger is down
            log.info("GPIO %d: %s", gpio, what)
        else:
            raise HTTPException(400, "Choose what the pin should do.")
        return tool.pins.one(gpio)

    # I2C ----------------------------------------------------------------------------------------

    @app.get("/api/i2c")
    def i2c_state():
        found = real.i2c_buses()
        return {"off": i2c.why_none(found), "writes": gate.writes_state(TOOL)["on"], "parts": len(parts.PARTS),
                "buses": [{**{k: b[k] for k in ("n", "name", "where", "open")}, "scan": tool.scans.get(b["n"])} for b in found]}

    @app.post("/api/i2c/{n}/scan")
    def i2c_scan(n: int):
        bus, found = tool.bus(n)
        # Only the pins of the bus on GPIO 2 and 3 are known; a USB adapter's lines cannot be looked at.
        word = tool.hw.levels() if found["where"] == "GPIO 2 and 3" else None
        began = time.monotonic()
        with bus.lock:
            got = i2c.scan(bus, found["taken"], None if word is None else lambda g: word >> g & 1)
        rows = []
        for d in got:
            likely = parts.likely(d["address"])
            was = next((r for r in (tool.scans.get(n) or {}).get("found", []) if r["address"] == d["address"]), {})
            rows.append({**d, "likely": likely, "known": was.get("known"), "can_ask": parts.can_ask(d["address"]),
                         "warning": parts.warning(d["address"])})
        tool.scans[n] = {"t": time.time(), "took": round(time.monotonic() - began, 2), "found": rows}
        return tool.scans[n]

    @app.post("/api/i2c/{n}/{address}/identify")
    def i2c_identify(n: int, address: int):
        bus = tool.part(n, address)
        with bus.lock:
            got = parts.identify(bus, address, time.sleep)
        for row in (tool.scans.get(n) or {}).get("found", []):
            if row["address"] == address and got["name"]:
                row["known"] = got
        return got

    @app.post("/api/i2c/{n}/{address}/read")
    def i2c_read(n: int, address: int, body: dict = Body(...)):
        name, options = str(body.get("driver", ""))[:20], body.get("options")
        session = tool.session(n, address, name, options if isinstance(options, dict) else {})
        return {**session.read(), "options": sensors.options_for(name)}

    @app.post("/api/i2c/{n}/{address}/close")
    def i2c_close(n: int, address: int):
        session = tool.sessions.pop((n, address), None)
        if session:
            session.close()
        return {"ok": True}

    @app.post("/api/i2c/{n}/{address}/registers")
    def i2c_registers(n: int, address: int, body: dict = Body(...)):
        start, count = whole(body, "start", "The first register", 0, 255), whole(body, "count", "The number of registers", 1, 256)
        wide = body.get("wide") is True
        bus, out = tool.part(n, address), []
        with bus.lock:
            for at in range(start, min(256, start + count)):
                if wide:
                    out.append(int.from_bytes(bus.transfer(address, bytes([at]), 2), "big"))
                elif (at - start) % 16 == 0:
                    out += bus.transfer(address, bytes([at]), min(16, start + count - at, 256 - at))
        return {"start": start, "values": out, "wide": wide}

    @app.post("/api/i2c/{n}/{address}/write")
    def i2c_write(n: int, address: int, body: dict = Body(...)):
        tool.writes()
        data = body.get("data")
        if not isinstance(data, list) or not 1 <= len(data) <= 32 or any(
                isinstance(b, bool) or not isinstance(b, int) or not 0 <= b <= 255 for b in data):
            raise HTTPException(400, "Give 1 to 32 bytes, each 00 to FF.")
        bus = tool.part(n, address)
        shown = " ".join(f"{b:02X}" for b in data)
        question = tool.agreed(body, {"i2c": [n, address, data]}, f"Send {shown} to the part at 0x{address:02X} on bus {n}? "
                               "A wrong value can change how the part works until its power is cut, or for good.")
        if question:
            return question
        bus.transfer(address, bytes(data))
        log.info("i2c %d 0x%02x write %s", n, address, shown)
        return {"ok": True, "says": f"Sent {shown}."}

    @app.post("/api/i2c/{n}/{address}/memory")
    def i2c_memory(n: int, address: int, body: dict = Body(...)):
        size = whole(body, "size", "The size", 128, 65536)
        if size & (size - 1):
            raise HTTPException(400, "Memory chips come in powers of two, such as 256 or 4096 bytes.")
        blocks = max(1, size // 256) if size <= 2048 else 1
        out = bytearray()
        for b in range(blocks):
            bus = tool.part(n, address + b)     # up to 2 kB, each 256 bytes have an address of their own
            for at in range(0, size // blocks, 32):
                # A repeated start follows the address, so a chip that takes it for data never stores it.
                where = bytes([at]) if size <= 2048 else at.to_bytes(2, "big")
                out += bus.transfer(address + b, where, min(32, size // blocks - at))
        tool.memory = bytes(out)
        return {"size": size, "sha256": hashlib.sha256(tool.memory).hexdigest(), "head": tool.memory[:512].hex(),
                "blank": all(b == 0xFF for b in out)}

    @app.get("/api/i2c/memory.bin")
    def i2c_memory_file():
        if not tool.memory:
            raise HTTPException(404, "No memory chip has been read yet.")
        return Response(tool.memory, media_type="application/octet-stream")

    @app.post("/api/i2c/{n}/{address}/act")
    def i2c_act(n: int, address: int, body: dict = Body(...)):
        tool.writes()
        what = body.get("do")
        if what == "pin":
            name = str(body.get("driver", ""))[:20]
            number, level = whole(body, "pin", "The pin", 0, 15), whole(body, "level", "The level", 0, 1)
            session = tool.session(n, address, name, {})
            question = tool.agreed(body, {"expander": [n, address, number]}, "Set this pin as an output? Something else may be "
                                   "driving it. You are asked once for each pin.") if number not in session.dev.state.get("agreed", []) \
                else None
            if question:
                return question
            session.dev.state.setdefault("agreed", []).append(number)
            with session.dev.bus.lock:
                sensors.set_pin(session, number, level)
        elif what == "pattern":
            sensors.show_pattern(sensors.Dev(tool.part(n, address), address), 32 if body.get("rows") == 32 else 64)
        elif what == "channels":
            bus, found = tool.bus(n)
            tool.part(n, address)
            return {"channels": sensors.behind(bus, address, i2c.scan, found["taken"])}
        else:
            raise HTTPException(400, "Choose what to do with the part.")
        return {"ok": True}

    # SPI ----------------------------------------------------------------------------------------

    def port_of(ident: str):
        got = next((p for p in real.spi_ports() if p["id"] == ident), None)
        if not got:
            raise HTTPException(404, "That SPI port is not there.")
        return real.spi_open(got["path"])

    def speed(body: dict) -> int:
        return whole(body, "hz", "The speed", 10_000, 50_000_000)

    @app.get("/api/spi")
    def spi_state():
        found = real.spi_ports()
        return {"off": None if found else spi.OFF, "copy": tool.copy.state, "writes": gate.writes_state(TOOL)["on"],
                "ports": [{k: p[k] for k in ("id", "name", "where")} for p in found]}

    @app.post("/api/spi/copy/stop")
    def spi_stop():
        tool.copy.stop.set()
        return {"ok": True}

    @app.get("/api/spi/copy.bin")
    def spi_file():
        if tool.copy.state["state"] != "done" or not tool.copy.path().exists():
            raise HTTPException(404, "No chip has been copied yet.")
        return FileResponse(tool.copy.path(), media_type="application/octet-stream")

    @app.post("/api/spi/{ident}/identify")
    def spi_identify(ident: str, body: dict = Body(...)):
        port = port_of(ident)
        try:
            return spi.identify(port, speed(body))
        finally:
            port.close()

    @app.post("/api/spi/{ident}/copy")
    def spi_copy(ident: str, body: dict = Body(...)):
        size, hz = whole(body, "size", "The size", 4096, spi.MAX_BYTES), speed(body)
        tool.copy.start(port_of(ident), size, hz, re.sub(r"[^A-Za-z0-9 _.-]", "", str(body.get("name", "")))[:40])
        return tool.copy.state

    @app.post("/api/spi/{ident}/send")
    def spi_send(ident: str, body: dict = Body(...)):
        tool.writes()
        hz, mode = speed(body), whole(body, "mode", "The mode", 0, 3)
        text = re.sub(r"[\s,]|0x", "", str(body.get("data", ""))[:2000])
        if not re.fullmatch(r"(?:[0-9A-Fa-f]{2}){1,256}", text):
            raise HTTPException(400, "Give up to 256 bytes as pairs of hex digits, such as 9F 00 00 00.")
        data = bytes.fromhex(text)
        question = tool.agreed(body, {"spi": [ident, text, mode]}, f"Send {len(data)} bytes to whatever is on SPI {ident}? A memory "
                               "chip can be erased by the wrong bytes.")
        if question:
            return question
        port = port_of(ident)
        try:
            back = port.transfer(data, hz, mode)
        finally:
            port.close()
        return {"sent": data.hex(" ").upper(), "back": back.hex(" ").upper(), "same": back == data}

    # 1-Wire -------------------------------------------------------------------------------------

    @app.get("/api/w1")
    def w1_state():
        return tool.w1.state()

    @app.get("/api/w1/{ident}/points")
    def w1_points(ident: str, since: float = 0.0):
        return tool.w1.points(ident[:20], since)

    @app.post("/api/w1/{ident}")
    def w1_name(ident: str, body: dict = Body(...)):
        if ident not in [d["id"] for d in tool.w1.state()["devices"]]:
            raise HTTPException(404, "That device is not on the wire.")
        name = " ".join(str(body.get("name", "")).split())
        if len(name) > 40 or not name.isprintable():
            raise HTTPException(400, "A name is up to 40 characters.")
        tool.w1.name(ident, name)
        return {"ok": True}

    # Signals ------------------------------------------------------------------------------------

    @app.post("/api/measure")
    def measure(body: dict = Body(...)):
        tool.meter.start(tool.pins.check(body.get("gpio")))
        return tool.meter.reading()

    @app.get("/api/measure")
    def reading():
        return tool.meter.reading()

    @app.post("/api/measure/reset")
    def measure_reset():
        tool.meter.reset()
        return tool.meter.reading()

    @app.post("/api/measure/stop")
    def measure_stop():
        tool.meter.finish()
        return {"ok": True}

    @app.get("/api/make")
    def making():
        return {**tool.maker.state(), "writes": gate.writes_state(TOOL)["on"]}

    @app.post("/api/make")
    def make(body: dict = Body(...)):
        tool.writes()
        spec = maker.check(body)
        gpios = [tool.pins.check(g) for g in tool.maker.pins_of(spec)]
        tool.maker.stop()
        over, question = tool.take(body, gpios, "signal")
        if question:
            return question
        tool.maker.start(spec, over)
        log.info("signal %s on GPIO %s", spec["mode"], gpios)
        return tool.maker.state()

    @app.post("/api/make/change")
    def make_change(body: dict = Body(...)):
        tool.writes()
        allowed = {k: v for k, v in body.items() if k in ("hz", "duty", "us", "lo_us", "hi_us", "sweep", "seconds")}
        if not tool.maker.change(allowed):
            raise HTTPException(409, "The signal is not running. Start it first.")
        return {"ok": True}

    @app.post("/api/make/stop")
    def make_stop():
        tool.maker.stop()
        return {"ok": True}

    # Logic --------------------------------------------------------------------------------------

    @app.get("/api/logic")
    def logic():
        return {"limits": record.LIMITS, "fast": tool.pins.info["fast"], "burst_ms": record.BURST_MS, "rates": sigrok.RATES,
                "sigrok": bool(sigrok.program()), "analyzers": tool.analyzers.list(), "status": tool.recorder.status(),
                "most_samples": sigrok.MAX_SAMPLES}

    @app.post("/api/capture")
    def start_capture(body: dict = Body(...)):
        source = body.get("source")
        if source == "usb":
            return usb_capture(body)
        gpios = body.get("gpios")
        if not isinstance(gpios, list) or not 1 <= len(gpios) <= 8 or len(set(map(str, gpios))) != len(gpios):
            raise HTTPException(400, "Choose 1 to 8 pins to watch.")
        gpios = [tool.pins.check(g) for g in gpios]
        seconds, trigger = body.get("seconds"), trigger_of(body, gpios)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise HTTPException(400, "Say how long to capture.")
        names = {p["gpio"]: p["name"] + (f" {p['short']}" if p["state"] in ("special", "taken") and p["short"].isupper() else "")
                 for p in tool.pins.pins() if p.get("gpio") in gpios}
        if source == "burst":
            if not 0.0005 <= seconds <= 0.1:
                raise HTTPException(400, "A fast burst is up to 0.1 s long.")
            tool.recorder.start(tool.recorder.fast(gpios, seconds * 1000, trigger, 60 if trigger else 1, names))
        elif source == "pins":
            if not 0.001 <= seconds <= 600:
                raise HTTPException(400, "A capture is 1 ms to 10 minutes long.")
            for g in gpios:
                tool.pins.may_take(g, watch=True)
            tool.recorder.start(tool.recorder.edges(gpios, seconds, trigger, min(0.5, seconds * 0.1) if trigger else 0, names))
        else:
            raise HTTPException(400, "Choose where to capture from.")
        return tool.recorder.status()

    def usb_capture(body: dict) -> dict:
        device = next((a for a in tool.analyzers.list() if a["id"] == body.get("device")), None)
        if not device:
            raise HTTPException(409, "The logic analyzer is not plugged in.")
        channels, ms, t = body.get("channels"), body.get("seconds"), body.get("trigger")
        if not isinstance(channels, list) or not channels or any(c not in device["channels"][:8] for c in channels):
            raise HTTPException(400, "Choose 1 to 8 of the analyzer's channels.")
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0.0001 <= ms <= 60:
            raise HTTPException(400, "A capture is 0.1 ms to 60 s long.")
        rate = whole(body, "rate", "The sample rate", 20_000, 48_000_000)
        trigger = ""
        if isinstance(t, dict) and t.get("kind") == "edge":
            if t.get("channel") not in channels or t.get("edge") not in ("rising", "falling", "either"):
                raise HTTPException(400, "The trigger has to be one of the captured channels.")
            trigger = f"{t['channel']}={ {'rising': 'r', 'falling': 'f', 'either': 'e'}[t['edge']] }"
        tool.recorder.start(lambda: sigrok.record(device, channels, rate, ms * 1000, trigger))
        return tool.recorder.status()

    @app.get("/api/capture")
    def capture_state():
        return tool.recorder.status()

    @app.post("/api/capture/{what}")
    def capture_do(what: str):
        if what == "stop":
            tool.recorder.finish()
        elif what == "trigger":
            tool.recorder.force.set()
        else:
            raise HTTPException(404, "There is no such thing to do.")
        return tool.recorder.status()

    @app.get("/api/captures")
    def captures():
        return tool.shelf_list()

    @app.post("/api/captures/example")
    def example():
        cap = waves.example()
        tool.keep(cap)
        return cap.meta()

    @app.get("/api/captures/{ident}")
    def capture_meta(ident: str):
        return tool.capture(ident).meta()

    @app.post("/api/captures/{ident}")
    def capture_name(ident: str, body: dict = Body(...)):
        cap = tool.capture(ident)
        title = " ".join(str(body.get("title", "")).split())
        if not 1 <= len(title) <= 60 or not title.isprintable():
            raise HTTPException(400, "A name is 1 to 60 characters.")
        cap.title = title
        tool.save(cap)
        return cap.meta()

    @app.delete("/api/captures/{ident}")
    def capture_delete(ident: str):
        tool.capture(ident)
        tool.captures.pop(ident, None)
        (tool.shelf / f"{ident}.json").unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/api/captures/{ident}/edges")
    def capture_edges(ident: str):
        return Response(tool.capture(ident).packed(), media_type="application/octet-stream")

    @app.get("/api/captures/{ident}/file.{kind}")
    def capture_file(ident: str, kind: str):
        if kind not in ("vcd", "csv"):
            raise HTTPException(404, "VCD and CSV are the files there are.")
        cap = tool.capture(ident)
        return Response(capture.vcd(cap) if kind == "vcd" else capture.csv(cap), media_type="text/plain")

    @app.get("/api/captures/{ident}/measure")
    def capture_measure(ident: str):
        cap = tool.capture(ident)
        return [capture.measure(c.first, c.edges, cap.ns) for c in cap.channels]

    @app.get("/api/captures/{ident}/guess")
    def capture_guess(ident: str):
        return decode.guess(tool.capture(ident))

    @app.get("/api/decoders")
    def decoders():
        return tool.decoders.list()

    @app.post("/api/captures/{ident}/decode")
    def capture_decode(ident: str, body: dict = Body(...)):
        cap = tool.capture(ident)
        if isinstance(body.get("stack"), list):
            stack = []
            for one in body["stack"][:4]:
                if not isinstance(one, dict):
                    raise HTTPException(400, "Choose a decoder from the list.")
                stack.append((tool.decoders.find(str(one.get("id", ""))[:40]), one.get("channels") if isinstance(one.get("channels"), dict)
                              else {}, one.get("options") if isinstance(one.get("options"), dict) else {}))
            if not stack:
                raise HTTPException(400, "Choose a decoder from the list.")
            return sigrok.decode(cap, stack)
        return decode.run(cap, *own_decoder(cap, body))

    def own_decoder(cap: capture.Capture, body: dict) -> tuple[str, dict, dict]:
        name = body.get("decoder")
        needs = {"uart": (("rx",), ()), "i2c": (("scl", "sda"), ()), "spi": (("clk",), ("mosi", "miso", "cs")),
                 "onewire": (("data",), ()), "pwm": (("data",), ()), "servo": (("data",), ())}.get(name)
        if not needs:
            raise HTTPException(400, "Choose a decoder.")
        given = body.get("lines") if isinstance(body.get("lines"), dict) else {}
        lines = {k: given.get(k) for k in (*needs[0], *needs[1])}
        for k, v in lines.items():
            if v is None and k not in needs[0]:
                continue
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < len(cap.channels):
                raise HTTPException(400, f"Choose a channel for {k.upper()}.")
        if name == "spi" and lines["mosi"] is None and lines["miso"] is None:
            raise HTTPException(400, "Choose a channel for MOSI or MISO.")
        picked = [v for v in lines.values() if v is not None]
        if len(set(picked)) != len(picked):
            raise HTTPException(400, "Each line needs a channel of its own.")
        o, options = body.get("options") if isinstance(body.get("options"), dict) else {}, {}
        if o.get("baud") is not None:
            options["baud"] = whole(o, "baud", "The baud rate", 50, 10_000_000)
        if o.get("format") is not None:
            if not re.fullmatch(r"[5-9][NEO][12]", str(o["format"])):
                raise HTTPException(400, "The format is data bits, parity and stop bits, such as 8N1.")
            options["format"] = str(o["format"])
        if isinstance(o.get("invert"), bool):
            options["invert"] = o["invert"]
        if o.get("mode") is not None:
            options["mode"] = whole(o, "mode", "The mode", 0, 3)
        if o.get("bits") is not None:
            options["bits"] = whole(o, "bits", "The word length", 4, 32)
        options["lsb"] = o.get("lsb") is True
        return name, lines, options

    return app
