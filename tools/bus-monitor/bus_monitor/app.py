"""The bus monitor's web app: the page, its JSON API, and /api/v1/ for machines (bearer key)."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from benchkit import gate, regmap, web
from benchkit.ports import holder
from benchkit.store import iso

from . import __version__, config, explain, faulthelp, naming, plain, system, uibroker_theme, words
from .config import CAN_IFACE
from .decoders import CAN, custom
from .manager import Busy, Manager, fault_key
from .scan import ScanError
from .sources import replay
from .sources.modbus import ModbusPollSource
from .writes import TOOL, Contested, SendFailed, WriteError, Writes

STATIC = Path(__file__).parent / "static"
MAX_MAP = 256 * 1024
MAX_JSON = 64 * 1024
FILE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
KINDS = {"frames": ("frame", "fault"), "faults": ("fault",), "sent": ("write",), "events": ("status", "error")}
CAPTURE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}\.bin(\.1)?$")


async def read_capped(request: Request, limit: int) -> bytes:
    """The request body, refused with 413 past `limit` bytes before it is all read."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise HTTPException(413, f"at most {limit // 1024} KB")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, f"at most {limit // 1024} KB")
    return bytes(body)


async def read_json(request: Request) -> dict:
    try:
        data = json.loads(await read_capped(request, MAX_JSON) or b"{}")
    except ValueError as err:
        raise HTTPException(400, "the body is not JSON") from err
    if not isinstance(data, dict):
        raise HTTPException(400, "the body is a JSON object")
    return data


def parse_time(value: str | None, default: float) -> float:
    """Seconds since 1970, or an ISO 8601 time such as 2026-01-31T12:00:00Z."""
    if not value:
        return default
    value = value.strip()[:40]
    try:
        return float(value)
    except ValueError:
        pass
    from datetime import datetime, timezone

    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as err:
        raise HTTPException(400, "a time is seconds since 1970 or ISO 8601 (2026-01-31T12:00:00Z)") from err
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def refused(err: config.ConfigError) -> JSONResponse:
    """What is wrong with a source's settings: the short texts for the web page, sentences for the screen."""
    says = {k: plain.field(v) for k, v in err.errors.items()}
    return JSONResponse({"error": str(err), "fields": err.errors, "says": says, "detail": " ".join(says.values())}, 400)


def map_summary(m: dict, builtin: bool) -> dict:
    return {"id": m["id"], "title": m["title"], "kind": m["kind"], "manufacturer": m["manufacturer"],
            "model": m["model"], "verified": m["verified"], "registers": len(m["registers"]),
            "writable": sum(1 for r in m["registers"].values() if r["access"] == "rw"), "builtin": builtin}


def create_app(state_dir: Path | None = None, start: bool = True, manager: Manager | None = None,
               root: Path = Path("/"), link=None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("BUS_STATE_DIR", "state"))
    mgr = manager or Manager(state_dir, root=root, link=link)
    writes = Writes(mgr)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start:
            mgr.start()
        yield
        if start:
            await run_in_threadpool(mgr.stop)

    app = FastAPI(title="Bus Monitor", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.manager = mgr
    app.state.writes = writes
    # The touch kit first: the /static mount would otherwise answer /static/touch/... with 404.
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/v1/"):
            ok = web.key_ok(TOOL, request.headers.get("authorization"))
            if ok is None:
                return JSONResponse({"error": "No key is set for this tool on this device"}, 503)
            if not ok:
                return JSONResponse({"error": "A valid key is required"}, 401, headers={"WWW-Authenticate": "Bearer"})
        elif not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            # A page on another site must not drive the bench through a visitor's browser.
            return JSONResponse({"error": "Cross-site request refused",
                                 "detail": "Refused: this request came from another site's page."}, 403)
        return await call_next(request)

    def bad(err: Exception, code: int = 400) -> HTTPException:
        return HTTPException(code, str(err))

    # Page ---------------------------------------------------------------------

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return FileResponse(STATIC / "favicon.ico", media_type="image/x-icon")

    def themed(name: str, request: Request, desk: bool = False) -> Response:
        page = web.page((STATIC / name).read_text(), request.cookies, uibroker_theme, desk=desk).replace("__V__", __version__)
        return Response(page, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/")
    async def index(request: Request):
        """The tool's page for a computer: the same pages as the device's screen, laid out for a desk."""
        return themed("panel.html", request, desk=True)

    @app.get("/panel")
    async def panel(request: Request):
        """The device's own screen: everything the tool does, set up and used by touch."""
        return themed("panel.html", request)

    @app.get("/configuration")
    async def configuration(request: Request):
        """Every setting, register map and adapter as tables, for a computer."""
        return themed("index.html", request)

    # State and setup ----------------------------------------------------------

    @app.get("/api/meta")
    async def meta():
        return {"version": __version__, "schema": config.SCHEMA, "common": config.COMMON,
                "decoders": {"stream": mgr.decoders()["stream"], "can": CAN, "mqtt": config.MQTT_DECODERS},
                "tables": config.TABLES, "parities": config.PARITIES,
                "maps": {k: {"title": m["title"], "kind": m["kind"], "transport": m["transport"], "defaults": m["defaults"],
                             "registers": sorted(m["registers"]),
                             "writable": sorted(n for n, r in m["registers"].items() if r["access"] == "rw")}
                         for k, m in mgr.maps.items()}}

    @app.get("/api/state")
    async def state():
        st = mgr.status()
        events = mgr.log.events(limit=1)
        return {"version": __version__, "now": time.time(), "writes": gate.writes_state(TOOL), **st,
                "last_event": events[-1]["id"] if events else 0}

    @app.get("/api/device")
    async def device(request: Request):
        """Where people reach the web page: the screen itself opens it on 127.0.0.1."""
        return {**await run_in_threadpool(system.address), "port": request.url.port or 80}

    @app.get("/api/ports")
    async def ports():
        return await run_in_threadpool(system.buses, mgr.root)

    @app.get("/api/adapters")
    async def adapters():
        return await run_in_threadpool(system.adapter_hints, mgr.root)

    @app.get("/api/sources")
    async def sources():
        return {"sources": mgr.configs}

    @app.post("/api/sources")
    async def save_source(request: Request):
        body = await read_json(request)
        try:
            config.check(body, mgr.check_ctx())
            await run_in_threadpool(mgr.preview.stop)  # it may hold the port this source is about to open
            cfg = await run_in_threadpool(mgr.save, body)
        except config.ConfigError as err:
            return refused(err)
        return {"source": cfg}

    @app.delete("/api/sources/{sid}")
    async def delete_source(sid: str):
        if not config.SOURCE_ID.match(sid) or not await run_in_threadpool(mgr.remove, sid):
            raise HTTPException(404, "no such source")
        return {"ok": True}

    @app.post("/api/sources/{sid}/{action}")
    async def source_action(sid: str, action: str, request: Request):
        cfg = mgr.config_of(sid) if config.SOURCE_ID.match(sid) else None
        if cfg is None:
            raise HTTPException(404, "no such source")
        if action in ("start", "stop"):
            try:
                await run_in_threadpool(mgr.set_enabled, sid, action == "start")
            except config.ConfigError as err:
                return refused(err)
            return {"ok": True}
        if action in ("scan", "scan-cancel"):
            src = mgr.sources.get(sid)
            if not isinstance(src, ModbusPollSource) or src.stopping.is_set():
                raise HTTPException(409, "start the Modbus poll source first")
            if action == "scan-cancel":
                src.scan["cancel"] = True
                return {"ok": True}
            if src.scan.get("running"):
                raise HTTPException(409, "a scan is already running")
            body = await read_json(request)
            try:
                first = int(body.get("first", 1))
                last = int(body.get("last", 16))
                address = int(body.get("address", 0))
            except (TypeError, ValueError) as err:
                raise HTTPException(400, "first, last and address are numbers") from err
            table = body.get("table", "holding")
            if not 1 <= first <= last <= 247 or not 0 <= address <= 65535 or table not in config.TABLES:
                raise HTTPException(400, "units 1 to 247 (first up to last), address 0 to 65535, a known table")
            asyncio.run_coroutine_threadsafe(src.run_scan(first, last, table, address), mgr.loop)
            return {"ok": True, "units": last - first + 1}
        raise HTTPException(404, "no such action")

    # Live view, faults, export ------------------------------------------------

    @app.get("/api/events")
    async def events(since: int = Query(0, ge=0), source: str = Query("", max_length=40),
                     kind: str = Query("", max_length=20), limit: int = Query(500, ge=1, le=5000)):
        rows = await run_in_threadpool(mgr.log.events, since, source, kind, limit)
        return {"events": rows, "last": rows[-1]["id"] if rows else since}

    @app.get("/api/faults")
    async def faults():
        return {"faults": mgr.faults.list(), "counts": mgr.faults.counts()}

    @app.post("/api/faults/clear")
    async def clear_faults(request: Request):
        body = await read_json(request)
        n = await run_in_threadpool(mgr.faults.clear, str(body.get("source", ""))[:60], str(body.get("fault", ""))[:300])
        return {"ok": True, "cleared": n}

    def export_rows(since: float, until: float, source: str, faults_only: bool):
        return mgr.read_events(since, until, source, "fault" if faults_only else "")

    def check_export(since, until, source):
        now = time.time()
        t0 = parse_time(since, now - 3600)
        t1 = parse_time(until, now)
        if t1 < t0:
            raise HTTPException(400, "the end is before the start")
        if source and not config.SOURCE_ID.match(source) and not source.startswith("replay-"):
            raise HTTPException(400, "unknown source")
        return t0, t1

    @app.get("/api/export.csv")
    async def export_csv(since: str = Query("", max_length=40), until: str = Query("", max_length=40),
                         source: str = Query("", max_length=60), faults: bool = False):
        t0, t1 = check_export(since, until, source)

        def rows():
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["time_utc", "source", "kind", "summary", "ok", "faults", "bytes", "fields"])
            yield buf.getvalue()
            for row in export_rows(t0, t1, source, faults):
                buf.seek(0)
                buf.truncate()
                d = row["data"]
                w.writerow([iso(row["ts"]), row["source"], row["kind"], d.get("summary", ""), d.get("ok", True),
                            " | ".join(d.get("faults", [])), d.get("bytes", ""),
                            json.dumps(d.get("fields", {}), default=str)])
                yield buf.getvalue()

        name = f"bus-monitor-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.csv"
        return StreamingResponse(rows(), media_type="text/csv",
                                 headers={"content-disposition": f'attachment; filename="{name}"'})

    @app.get("/api/export.jsonl")
    async def export_jsonl(since: str = Query("", max_length=40), until: str = Query("", max_length=40),
                           source: str = Query("", max_length=60), faults: bool = False):
        t0, t1 = check_export(since, until, source)

        def rows():
            for row in export_rows(t0, t1, source, faults):
                yield json.dumps({"id": row["id"], "kind": row["kind"], **row["data"]}, default=str) + "\n"

        name = f"bus-monitor-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.jsonl"
        return StreamingResponse(rows(), media_type="application/x-ndjson",
                                 headers={"content-disposition": f'attachment; filename="{name}"'})

    @app.get("/api/captures")
    async def captures():
        folder = mgr.state_dir / "captures"
        for src in list(mgr.sources.values()):
            if src.capture:
                src.capture.flush()  # or a recording that has just begun shows as empty
        files = [{"name": p.name, "bytes": p.stat().st_size, "modified": p.stat().st_mtime}
                 for p in sorted(folder.iterdir()) if CAPTURE_NAME.match(p.name)]
        return {"captures": files}

    @app.get("/api/captures/{name}")
    async def capture_file(name: str):
        path = mgr.state_dir / "captures" / name
        if not CAPTURE_NAME.match(name) or not path.is_file():
            raise HTTPException(404, "no such capture")
        src = mgr.sources.get(name.split(".")[0])
        if src is not None and src.capture:
            src.capture.flush()
        return FileResponse(path, media_type="application/octet-stream", filename=name)

    @app.post("/api/replay")
    async def replay_capture(request: Request, decoder: str = Query(..., max_length=80),
                             format: str = Query("binary", max_length=10), name: str = Query("capture", max_length=40),
                             unit_maps: str = Query("", max_length=2000)):
        data = await read_capped(request, replay.MAX_BYTES)
        label = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:30] or "capture"
        sid = f"replay-{label}"
        if format == "candump":
            if decoder not in CAN:
                raise HTTPException(400, f"a candump capture takes one of {', '.join(CAN)}")
        elif decoder not in mgr.decoders()["stream"]:
            raise HTTPException(400, "unknown decoder")
        try:
            um = config.check_field({"kind": "unit-maps", "default": {}}, unit_maps or {}, mgr.check_ctx())
        except ValueError as err:
            raise HTTPException(400, f"unit maps: {err}") from err

        def go():
            return replay.run(data, decoder, format, lambda item: mgr.record(sid, item, limit=False), mgr.maps,
                              {int(k): v for k, v in um.items()}, mgr.frames)

        try:
            counts = await run_in_threadpool(go)
        except ValueError as err:
            raise bad(err) from err
        return {"source": sid, **counts}

    # Register maps and frame definitions ---------------------------------------

    @app.get("/api/maps")
    async def maps():
        own = set()
        for p in (mgr.state_dir / "maps").glob("*.toml"):
            try:
                own.add(regmap.load(p)["id"])
            except regmap.MapError:
                pass
        return {"maps": [map_summary(m, m["id"] not in own) for m in mgr.maps.values()],
                "problems": mgr.library_problems}

    @app.get("/api/maps/{map_id}")
    async def one_map(map_id: str):
        m = mgr.maps.get(map_id)
        if m is None:
            raise HTTPException(404, "no such map")
        return m

    @app.post("/api/maps")
    async def upload_map(request: Request):
        text = (await read_capped(request, MAX_MAP)).decode("utf-8", errors="replace")
        try:
            m = regmap.parse(text, "uploaded map")
        except regmap.MapError as err:
            raise bad(err) from err
        (mgr.state_dir / "maps" / f"{m['id']}.toml").write_text(text)
        mgr.reload_library()
        return {"id": m["id"], "registers": len(m["registers"])}

    @app.delete("/api/maps/{map_id}")
    async def delete_map(map_id: str):
        path = mgr.state_dir / "maps" / f"{map_id}.toml"
        if not FILE_ID.match(map_id) or not path.is_file():
            raise HTTPException(404, "only uploaded maps can be deleted")
        users = [c["name"] for c in mgr.configs if map_id == c.get("map") or map_id in (c.get("unit_maps") or {}).values()]
        if users:
            raise HTTPException(409, f"{words.and_list(users)} {'uses' if len(users) == 1 else 'use'} this map. "
                                     "Choose another device there first.")
        path.unlink()
        mgr.reload_library()
        return {"ok": True}

    @app.get("/api/frames")
    async def frames():
        return {"frames": [{"id": d["id"], "title": d["title"], "notes": d["notes"], "builtin": d.get("builtin", False),
                            "checksum": d["checksum"]["type"], "fields": len(d["fields"]) + sum(len(m["fields"]) for m in d["messages"]),
                            "messages": [m["name"] for m in d["messages"]]} for d in mgr.frames.values()],
                "problems": mgr.library_problems}

    @app.get("/api/frames/{frame_id}")
    async def one_frame(frame_id: str):
        if not FILE_ID.match(frame_id):
            raise HTTPException(404, "no such definition")
        for folder in (mgr.state_dir / "frames", custom.BUILTIN):
            path = folder / f"{frame_id}.toml"
            if path.is_file():
                return Response(path.read_text(), media_type="text/plain; charset=utf-8")
        raise HTTPException(404, "no such definition")

    @app.post("/api/frames")
    async def upload_frame(request: Request):
        text = (await read_capped(request, custom.MAX_TEXT)).decode("utf-8", errors="replace")
        try:
            d = custom.parse(text, "uploaded definition")
        except custom.FrameError as err:
            raise bad(err) from err
        (mgr.state_dir / "frames" / f"{d['id']}.toml").write_text(text)
        mgr.reload_library()
        return {"id": d["id"]}

    @app.delete("/api/frames/{frame_id}")
    async def delete_frame(frame_id: str):
        path = mgr.state_dir / "frames" / f"{frame_id}.toml"
        if not FILE_ID.match(frame_id) or not path.is_file():
            raise HTTPException(404, "only uploaded definitions can be deleted")
        path.unlink()
        mgr.reload_library()
        return {"ok": True}

    # Writes -------------------------------------------------------------------

    @app.get("/api/writes")
    async def writes_state():
        return gate.writes_state(TOOL)

    @app.post("/api/write/prepare")
    async def write_prepare(request: Request):
        body = await read_json(request)
        try:
            return await run_in_threadpool(writes.prepare, body.get("action", body))
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from err
        except WriteError as err:
            raise bad(err, 409 if isinstance(err, Contested) else 400) from err

    @app.post("/api/write/commit")
    async def write_commit(request: Request):
        body = await read_json(request)
        try:
            return await run_in_threadpool(writes.commit, body.get("token", ""), body.get("action", {}))
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from err
        except WriteError as err:
            raise bad(err, 409 if isinstance(err, Contested) else 400) from err
        except SendFailed as err:
            raise bad(err, 502) from err

    @app.post("/api/write/check")
    async def write_check(request: Request):
        """Exactly what a send would put on the wire. Nothing is sent, so this works with writes off."""
        body = await read_json(request)
        try:
            return await run_in_threadpool(writes.describe, body.get("action", body))
        except WriteError as err:
            raise bad(err, 409 if isinstance(err, Contested) else 400) from err

    # The device's screen --------------------------------------------------------
    # The same data as above, with everything already in words. Polled once a second, so what it needs
    # comes from memory or from one bounded query.

    @app.get("/api/summary")
    async def summary():
        return mgr.summary()

    @app.get("/api/overview")
    async def overview():
        return {"version": __version__, "now": time.time(), "writes": gate.writes_state(TOOL)["on"],
                "problems": mgr.problems + mgr.library_problems, "fault_kinds": len(mgr.faults.recent(time.time() - 600)),
                "listening": mgr.identify.running(), "scanning": mgr.scan.running(), **mgr.overview()}

    @app.get("/api/live")
    async def live(since: int = Query(0, ge=0), before: int = Query(0, ge=0), source: str = Query("", max_length=60),
                   kind: str = Query("", max_length=10), q: str = Query("", max_length=80), questions: bool = True,
                   limit: int = Query(100, ge=1, le=400)):
        return await run_in_threadpool(lambda: mgr.page(since=since, before=before, source=source, kinds=KINDS.get(kind, ()),
                                                        q=q, questions=questions, limit=limit))

    @app.get("/api/frame/{event_id}")
    async def frame(event_id: int):
        def go():
            rows = mgr.query("id = ?", [event_id], "id", 1)
            if not rows:
                return None
            row = rows[0]
            data = row["data"]
            older = mgr.query("source = ? AND ts <= ? AND id < ?", [row["source"], row["ts"], event_id], "ts DESC, id DESC", 1)
            newer = mgr.query("source = ? AND ts >= ? AND id > ?", [row["source"], row["ts"], event_id], "ts, id", 1)
            return {**mgr.line(row), "bytes": explain.raw_bytes(data).hex(" ").upper(), "cut": "..." in data.get("bytes", ""),
                    "parts": explain.parts(data, mgr.config_of(row["source"]), mgr.maps, mgr.frames),
                    "faults": [{"text": f, "fault": fault_key(f), **faulthelp.explain(f)} for f in data.get("faults", [])],
                    "decoder": data.get("decoder", ""), "older": older[0]["id"] if older else 0, "newer": newer[0]["id"] if newer else 0}

        got = await run_in_threadpool(go)
        if got is None:
            raise HTTPException(404, "That frame is no longer in the log.")
        return got

    @app.get("/api/values")
    async def value_list(source: str = Query("", max_length=60), q: str = Query("", max_length=80)):
        rows, total = mgr.values.list(source, q)
        for r in rows:
            r["source_name"] = mgr.name_of(r["source"])
        return {"values": rows, "total": total, "now": time.time()}

    @app.get("/api/values/{key}")
    async def one_value(key: str):
        got = mgr.values.one(key[:32])
        if got is None:
            raise HTTPException(404, "This value has not been heard since the tool started.")
        return {**got, "source_name": mgr.name_of(got["source"]), "can_name": naming.can_name(mgr, key[:32]), "now": time.time()}

    @app.get("/api/values/{key}/ways")
    async def value_ways(key: str):
        """The ways a bare register can be read, for a person to pick the one that looks right."""
        try:
            return await run_in_threadpool(naming.options, mgr, key[:32])
        except naming.NamingError as err:
            raise bad(err) from err

    @app.post("/api/values/{key}/name")
    async def name_value(key: str, request: Request):
        body = await read_json(request)
        try:
            return await run_in_threadpool(naming.save, mgr, key[:32], body)
        except (naming.NamingError, regmap.MapError) as err:
            raise bad(err) from err
        except config.ConfigError as err:
            return refused(err)

    @app.get("/api/faults/explained")
    async def faults_explained():
        now = time.time()
        rows = [{**f, **{k: v for k, v in faulthelp.explain(f["text"]).items() if k == "title"},
                 "name": mgr.name_of(f["source"]), "now": now - f["last"] < 60} for f in mgr.faults.list()[:300]]
        return {"faults": rows, "traffic": mgr.meter.read(None, now), "now": now}

    @app.get("/api/faults/one")
    async def fault_one(source: str = Query(..., max_length=60), fault: str = Query(..., max_length=300)):
        row = mgr.faults.one(source, fault)
        if row is None:
            raise HTTPException(404, "That fault has been cleared.")
        around = await run_in_threadpool(mgr.around, row["event"]) if row.get("event") else []
        return {**row, **faulthelp.explain(row["text"]), "name": mgr.name_of(source), "around": around, "now": time.time()}

    @app.get("/api/found")
    async def found_ports():
        has = await run_in_threadpool(system.found, mgr.root)
        used = {}
        for c in mgr.configs:
            if c["enabled"]:
                used.setdefault(c.get("interface") or config.device_of(c), c["name"])
        for p in has["serial"]:
            p["used_by"] = used.get(p["path"]) or used.get(p["device"]) or ""
            p["held_by"] = "" if p["used_by"] else await run_in_threadpool(holder, p["device"])   # by another tool
        for c in has["can"]:
            c["used_by"] = used.get(c["name"], "")
        return {**has, "can_switch": mgr.canlink is not None}

    def device_cfg(body: dict) -> dict:
        port = str(body.get("port", ""))[:300]
        return {"type": "can", "interface": port} if CAN_IFACE.match(port) else {"type": "serial", "port": port}

    def borrow(cfg: dict, body: dict, share: bool = False):
        """The port for a preview, a search or a listen, or 409 with who has it."""
        try:
            return mgr.borrow(cfg, body.get("pause") is True, share)
        except Busy as err:
            raise HTTPException(409, f"{err} Pause {'it' if len(err.names) == 1 else 'them'} for a moment?") from err

    @app.post("/api/preview")
    async def preview_start(request: Request):
        body = await read_json(request)

        def go():
            cfg = config.check({**body, "enabled": True}, mgr.check_ctx())
            mgr.preview.stop()
            loan = borrow(cfg, body, share=True)
            try:
                return mgr.preview.start(body, loan)
            except Exception:
                loan.restore()
                raise

        try:
            return await run_in_threadpool(go)
        except config.ConfigError as err:
            return refused(err)

    @app.get("/api/preview")
    async def preview_state():
        return mgr.preview.status()

    @app.post("/api/preview/stop")
    async def preview_stop():
        await run_in_threadpool(mgr.preview.stop)
        return {"ok": True}

    @app.post("/api/identify")
    async def identify_start(request: Request):
        """Listen on a port and say what it carries. Never writes to it."""
        body = await read_json(request)

        def go():
            if mgr.scan.running():
                raise HTTPException(409, "A Modbus search is running. Stop that first.")
            if mgr.identify.running():
                raise HTTPException(409, "It is already listening. Stop that first.")
            mgr.preview.stop()
            loan = borrow(device_cfg(body), body)
            try:
                return mgr.identify.start(str(body.get("port", ""))[:300], loan)
            except (ValueError, RuntimeError) as err:
                loan.restore()
                raise bad(err) from err

        return await run_in_threadpool(go)

    @app.get("/api/identify")
    async def identify_state():
        return mgr.identify.status()

    @app.post("/api/identify/stop")
    async def identify_stop():
        await run_in_threadpool(mgr.identify.stop)
        return mgr.identify.status()

    @app.post("/api/scan")
    async def scan_start(request: Request):
        """Search a bus for Modbus devices. Sends reads, never writes."""
        body = await read_json(request)

        def go():
            if mgr.identify.running():
                raise HTTPException(409, "Identify is listening. Stop that first.")
            if mgr.scan.running():
                raise HTTPException(409, "A search is already running. Stop it first.")
            mgr.preview.stop()
            cfg = {"type": "modbus-tcp", "host": body["host"], "tcp_port": body.get("tcp_port", 502)} if body.get("host") \
                else {"type": "serial", "port": str(body.get("port", ""))[:300]}
            loan = borrow(cfg, body)
            try:
                return mgr.scan.start(body, loan)
            except ScanError as err:
                loan.restore()
                raise bad(err) from err

        return await run_in_threadpool(go)

    @app.get("/api/scan")
    async def scan_state():
        return mgr.scan.status()

    @app.post("/api/scan/stop")
    async def scan_stop():
        await run_in_threadpool(mgr.scan.stop)
        return mgr.scan.status()

    @app.get("/api/registers")
    async def registers(q: str = Query("", max_length=80)):
        """Registers of every map whose name, unit, address or description has all the words."""
        need = [w for w in q.lower().split() if w]
        out = []
        for m in mgr.maps.values():
            for r in m["registers"].values():
                text = f"{words.label(r['name'])} {r['name']} {r['unit']} {r['address']} {r['description']} {m['title']}".lower()
                if need and all(w in text for w in need):
                    out.append({"map": m["id"], "title": m["title"], "label": words.label(r["name"]), **r})
        return {"registers": out[:300], "total": len(out)}

    @app.post("/api/captures/{name}/replay")
    async def replay_kept(name: str, decoder: str = Query(..., max_length=80)):
        """A raw capture this tool kept, through a decoder, into the log as a recording."""
        path = mgr.state_dir / "captures" / name
        if not CAPTURE_NAME.match(name) or not path.is_file():
            raise HTTPException(404, "That recording is gone.")
        if decoder not in mgr.decoders()["stream"]:
            raise HTTPException(400, "Choose a decoder from the list.")
        src = mgr.sources.get(name.split(".")[0])
        cfg = mgr.config_of(name.split(".")[0]) or {}

        def go():
            if src is not None and src.capture:
                src.capture.flush()
            data = path.read_bytes()[-replay.MAX_BYTES:]
            sid = f"replay-{name.split('.')[0]}"[:40]
            return {"source": sid, **replay.run(data, decoder, "binary", lambda item: mgr.record(sid, item, limit=False),
                                                mgr.maps, {int(k): v for k, v in cfg.get("unit_maps", {}).items()}, mgr.frames)}

        return await run_in_threadpool(go)

    # Machines -----------------------------------------------------------------

    @app.get("/api/v1/status")
    async def v1_status():
        st = mgr.status()
        return {"version": __version__, "writes": gate.writes_state(TOOL),
                "sources": [{k: s[k] for k in ("id", "name", "type", "state", "error", "counts", "fault_total")}
                            for s in st["sources"]],
                "faults": mgr.faults.list()[:200]}

    @app.get("/api/v1/events")
    async def v1_events(since: int = Query(0, ge=0), source: str = Query("", max_length=60),
                        kind: str = Query("", max_length=20), limit: int = Query(500, ge=1, le=5000)):
        rows = await run_in_threadpool(mgr.log.events, since, source, kind, limit)
        return {"events": rows, "last": rows[-1]["id"] if rows else since}

    return app
