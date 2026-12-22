"""The launcher's page and API.

Read by anyone on the bench network:

GET  /                 the home screen (the kiosk shows it)
GET  /api/tools        the tools on this device, whether each answers, and its status line
GET  /api/tools/<name>/icon.svg  a tool's logo
GET  /api/screen       what the screen shows now: {"open": name or "", "path", "seq": n}
POST /api/screen       show a tool, or the home screen with "open": ""
GET  /api/events       server-sent events: "screen", "notice", "device"
GET  /api/gear         what is plugged into USB and what the tools here work with
GET  /api/device       the device: model, address, heat, memory, storage
GET  /api/files, /api/files/<name>   what is in Files, /thumb for a small picture
GET  /api/jobs, /api/jobs/<id>       the job folders; /report.pdf and /files.zip to take one away

Only for the device's own screen (a request from loopback, for loopback):
starting and stopping tools, logs, brightness, power, Wi-Fi, time zone, USB
sticks, screenshots, settings, and changing Files and jobs. Those go through the root
helper (helper.py), which has a fixed list of things it does.

The Stream Deck tool reads /api/tools and posts /api/screen, so the deck and
the screen follow each other. The screen posts what it shows when someone
touches it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from benchkit import web

from . import __version__, device, gadgets, tools
from .files import KEEP_FREE, MOST_BYTES, FileError, Files
from .jobs import JobError, Jobs, file_name, shrunk
from .uibroker_theme import color_scheme, html_attrs
from .watch import Watch

STATIC = Path(__file__).parent / "static"
LOOPBACK = {"127.0.0.1", "::1"}
DEFAULTS = {"dim": 10, "sleep": 30, "pinned": None, "level": None}   # minutes; 0 is never


class Events:
    """Everybody listening, and what they are told."""

    def __init__(self) -> None:
        self.listeners: set[asyncio.Queue] = set()

    def tell(self, name: str, data: dict) -> None:
        chunk = f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
        for q in list(self.listeners):
            if q.qsize() < 50:
                q.put_nowait(chunk)


class Screen:
    """What the device's screen shows."""

    def __init__(self, events: Events) -> None:
        self.open, self.path, self.seq, self.events = "", "", 0, events

    def view(self) -> dict:
        return {"open": self.open, "path": self.path, "seq": self.seq}

    def show(self, name: str, path: str = "") -> dict:
        if name != self.open or (path and path != self.path):
            self.open, self.path = name, path
            self.seq += 1
            self.events.tell("screen", self.view())
        return self.view()


class Settings:
    """The launcher's settings, in one small file."""

    def __init__(self, path: Path) -> None:
        self.path, self.values = path, dict(DEFAULTS)
        try:
            saved = json.loads(path.read_text())
            self.values.update({k: saved[k] for k in DEFAULTS if k in saved and self.fits(k, saved[k])})
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def fits(key: str, value) -> bool:
        if key in ("dim", "sleep"):
            return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 240
        if key == "level":
            return value is None or (isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 100)
        return value is None or (isinstance(value, list) and len(value) <= 60 and all(isinstance(n, str) and tools.NAME.match(n) for n in value))

    def set(self, values: dict) -> dict:
        if not values or not all(k in DEFAULTS and self.fits(k, v) for k, v in values.items()):
            raise HTTPException(400, "That setting does not look right.")
        self.values.update(values)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.values))
        tmp.replace(self.path)
        return self.values


def on_the_device(request: Request) -> bool:
    """Whether a request comes from the device's own screen. One passed on by a proxy does not."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    passed_on = any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
    return bool(request.client) and request.client.host in LOOPBACK and host in ("127.0.0.1", "localhost") and not passed_on


def create_app(state_dir: Path | None = None, watch: bool = True) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("LAUNCHER_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    events, meter = Events(), device.Meter()
    screen, settings, files = Screen(events), Settings(state_dir / "settings.json"), Files(state_dir / "files")
    jobs = Jobs(state_dir / "jobs", files)
    look = Watch(tools.listing, lambda: device.vitals(meter), events.tell, tools.installed, showing=lambda: screen.open)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.get_running_loop().create_task(look.forever()) if watch else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Launcher", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.screen, app.state.watch, app.state.files, app.state.jobs = screen, look, files, jobs
    # The shared touch kit, before /static so that mount does not catch it.
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(JobError)
    async def job_error(request: Request, err: JobError):
        return JSONResponse({"detail": str(err)}, status_code=400)

    def here(request: Request) -> None:
        if not on_the_device(request):
            raise HTTPException(403, "This can only be done on the device's own screen.")

    async def helper(command: dict) -> dict:
        try:
            return await device.ask(command)
        except device.HelperError as err:
            raise HTTPException(502, str(err)) from None

    def installed(name: str) -> dict:
        for t in tools.installed():
            if t["name"] == name:
                return t
        raise HTTPException(404, f"{name[:41]} is not installed on this device")

    # The page --------------------------------------------------------------------

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon",
                        headers={"cache-control": "max-age=86400"})

    @app.get("/")
    async def index(request: Request):
        text = (STATIC / "index.html").read_text()
        text = text.replace('<html lang="en"', f'<html lang="en" {html_attrs(request.cookies)}', 1)
        text = text.replace('content="light dark"', f'content="{color_scheme(request.cookies)}"', 1)
        text = text.replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    # Tools -------------------------------------------------------------------------

    @app.get("/api/tools")
    async def tool_list(request: Request):
        listing = await tools.listing()
        for t in listing:
            line = look.lines.get(t["name"]) if t["up"] else None
            t["line"] = {k: line[k] for k in ("text", "tone", "badge")} if line else None
        about = device.about()
        return {"device": about["name"], "address": device.address(), "tools": listing, "local": on_the_device(request),
                "settings": settings.values, "notices": len(look.notices.items), "job": jobs.now()}

    @app.get("/api/tools/{name}/icon.svg")
    async def tool_icon(name: str):
        svg = tools.icon(name)
        if svg is None:
            raise HTTPException(404, "This tool has no logo")
        # Shown as an image. Opened on its own, it still may not run anything.
        return Response(svg, media_type="image/svg+xml", headers={
            "cache-control": "max-age=300", "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})

    @app.get("/api/tools/{name}")
    async def tool_detail(name: str):
        t = installed(name)
        running = {x["name"] for x in await tools.listing() if x["up"]}
        return {**{k: t[k] for k in ("name", "title", "description", "port", "notes", "writes", "category")}, **tools.record(name),
                "up": name in running, "in_the_way": tools.in_the_way(name, running),
                **device.usage({name: t["units"]}).get(name, {"memory": None})}

    @app.post("/api/tools/{name}/{action}")
    async def tool_action(name: str, action: str, request: Request):
        here(request)
        t = installed(name)
        if action not in ("start", "stop", "restart"):
            raise HTTPException(404, "Unknown action")
        look.meant[name] = time.time()
        stopped = []
        if action == "start":
            running = {x["name"] for x in await tools.listing() if x["up"]}
            for other in tools.in_the_way(name, running):
                look.meant[other["name"]] = time.time()
                await helper({"do": "stop", "tool": other["name"]})
                stopped.append(other["title"])
        await helper({"do": action, "tool": name})
        if action != "stop":
            for _ in range(40):
                if await tools.up(t["port"], t["health"]):
                    break
                await asyncio.sleep(0.5)
            else:
                raise HTTPException(504, f"{t['title']} has started but does not answer yet. Its log says what it is doing.")
        look.meant[name] = time.time()
        return {"ok": True, "stopped": stopped}

    @app.get("/api/tools/{name}/log")
    async def tool_log(name: str, request: Request):
        here(request)
        installed(name)
        return await helper({"do": "log", "tool": name})

    # The screen ----------------------------------------------------------------------

    @app.get("/api/screen")
    async def get_screen():
        return screen.view()

    @app.post("/api/screen")
    async def set_screen(body: dict = Body(...)):
        name, path = body.get("open", ""), body.get("path", "")
        if not isinstance(name, str) or not isinstance(path, str) or (path and not tools.PATH.match(path)):
            raise HTTPException(400, "open is a tool's name, or empty for the home screen")
        if name and name not in {t["name"] for t in tools.installed()}:
            raise HTTPException(404, f"{name[:41]} is not installed on this device")
        return screen.show(name, path)

    @app.get("/api/events")
    async def stream_events(request: Request):
        q: asyncio.Queue = asyncio.Queue()
        events.listeners.add(q)

        async def stream():
            try:
                data = json.dumps(screen.view(), separators=(",", ":"))
                yield f"retry: 2000\nevent: screen\ndata: {data}\n\n"
                while True:
                    try:
                        chunk = await asyncio.wait_for(q.get(), 15)
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            return
                        yield ": keepalive\n\n"
                        continue
                    yield chunk
            finally:
                events.listeners.discard(q)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # The device ------------------------------------------------------------------------

    @app.get("/api/device")
    async def device_view(request: Request):
        all_units = {t["name"]: t["units"] for t in tools.installed()}
        return {**device.about(), "version": __version__, "address": device.address(), "links": device.links(), "local": on_the_device(request),
                "use": device.usage(all_units), **device.vitals(meter), "settings": settings.values}

    @app.get("/api/gear")
    async def gear():
        have = tools.installed()
        here = [{"name": g["name"], "usb": g["usb"], "tools": gadgets.match(g, have)} for g in gadgets.plugged()]
        known = [{"tool": t["name"], "title": t["title"], **{k: a[k] for k in ("name", "note", "usb")}} for t in have for a in t["accessories"]]
        return {"plugged": here, "known": known}

    @app.post("/api/device/brightness")
    async def brightness(request: Request, body: dict = Body(...)):
        here(request)
        answer = await helper({"do": "brightness", "level": body.get("level")})
        if not body.get("passing"):   # dimming is not a setting
            settings.set({"level": body["level"]})
        return answer

    @app.post("/api/device/screen")
    async def screen_power(request: Request, body: dict = Body(...)):
        here(request)
        return await helper({"do": "screen", "on": bool(body.get("on"))})

    @app.post("/api/device/power")
    async def device_power(request: Request, body: dict = Body(...)):
        here(request)
        if body.get("action") == "screen":
            return await helper({"do": "kiosk"})
        return await helper({"do": "power", "action": body.get("action")})

    @app.post("/api/device/wifi")
    async def wifi(request: Request, body: dict = Body(...)):
        here(request)
        return await helper({"do": "wifi", **{k: body[k] for k in ("action", "ssid", "password") if k in body}})

    @app.get("/api/device/zones")
    async def time_zones():
        return {"zones": device.zones()}

    @app.post("/api/device/time")
    async def set_time(request: Request, body: dict = Body(...)):
        here(request)
        return await helper({"do": "time", "zone": body.get("zone")})

    @app.post("/api/settings")
    async def save_settings(request: Request, body: dict = Body(...)):
        here(request)
        return settings.set(body)

    # Notifications ---------------------------------------------------------------------

    @app.get("/api/notices")
    async def notices():
        return {"items": look.notices.items, "now": time.time()}

    @app.post("/api/notices")
    async def add_notice(request: Request, body: dict = Body(...)):
        here(request)
        name = body.get("tool", "")
        if name:
            installed(str(name))
        item = look.notices.add(str(name), body.get("title", ""), body.get("text", ""), body.get("tone", ""))
        if item is None:
            raise HTTPException(400, "A notification needs a title.")
        events.tell("notice", item)
        return item

    @app.post("/api/notices/clear")
    async def clear_notices(request: Request, body: dict = Body(...)):
        here(request)
        ident = body.get("id")
        look.notices.clear(ident if isinstance(ident, int) else None)
        return {"ok": True}

    # Files -------------------------------------------------------------------------------

    @app.get("/api/files")
    async def file_list():
        held = jobs.holding()
        return {"files": [{**f, "jobs": held.get(f["name"], [])} for f in files.listing()], "free": device.vitals(meter)["disk"]["free"]}

    @app.get("/api/files/{name}")
    async def file_get(name: str, download: bool = False):
        try:
            path = files.path(name)
        except FileError as err:
            raise HTTPException(404, str(err)) from None
        # Shown, never run: a saved file came from a tool, and may hold what a radio or a bus sent.
        return FileResponse(path, media_type=files.kind(name), headers={
            "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'; sandbox",
            "content-disposition": f'{"attachment" if download else "inline"}; filename="{name}"', "cache-control": "no-store"})

    @app.get("/api/files/{name}/thumb")
    def file_thumb(name: str):
        try:
            small = shrunk(files.path(name), 240, 75)
        except FileError as err:
            raise HTTPException(404, str(err)) from None
        if not small:
            raise HTTPException(404, "There is no small picture of this file.")
        return Response(small[0], media_type="image/jpeg", headers={"x-content-type-options": "nosniff", "cache-control": "private, max-age=86400"})

    def kept(name: str, data: bytes, tool: str = "") -> dict:
        """Save a file, and put it in the job that collects."""
        out = files.save(name, data)
        by = next((t for t in tools.installed() if t["name"] == tool), None)
        return {**out, "job": jobs.saved(out["name"], by["name"] if by else "", by["title"] if by else "Launcher" if tool == "launcher" else "")}

    @app.post("/api/files")
    async def file_save(request: Request, name: str, tool: str = ""):
        here(request)
        data = b""
        async for part in request.stream():
            data += part
            if len(data) > MOST_BYTES:
                raise HTTPException(413, "That file is too big to keep on this device (64 MB is the most).")
        try:
            return kept(name, data, tool)
        except FileError as err:
            raise HTTPException(400, str(err)) from None

    @app.post("/api/files/delete")
    async def file_delete(request: Request, body: dict = Body(...)):
        here(request)
        names = body.get("files")
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise HTTPException(400, "Choose the files to delete.")
        for n in names[:2000]:
            try:
                files.delete(n)
            except FileError:
                continue
        jobs.gone(names)
        return {"ok": True}

    # Jobs ----------------------------------------------------------------------------------

    @app.get("/api/jobs")
    def job_list():
        return {"jobs": jobs.listing(), "current": jobs.now()}

    @app.get("/api/jobs/{ident}")
    def job_view(ident: str):
        return jobs.view(ident)

    @app.post("/api/jobs")
    def job_make(request: Request, body: dict = Body(...)):
        here(request)
        return jobs.view(jobs.make(body.get("name"), body.get("notes")))

    @app.post("/api/jobs/collect")
    def job_collect(request: Request, body: dict = Body(...)):
        here(request)
        ident = body.get("id")
        if not isinstance(ident, str):
            raise JobError("Choose a job.")
        jobs.collect(ident)
        return {"current": jobs.now()}

    @app.post("/api/jobs/{ident}")
    def job_edit(ident: str, request: Request, body: dict = Body(...)):
        here(request)
        if body.get("delete") is True:
            jobs.delete(ident)
            return {"ok": True}
        jobs.edit(ident, body)
        return jobs.view(ident)

    @app.post("/api/jobs/{ident}/files")
    def job_files(ident: str, request: Request, body: dict = Body(...)):
        here(request)
        if "add" in body:
            jobs.add(ident, body["add"])
        else:
            jobs.item(ident, body)
        return jobs.view(ident)

    @app.post("/api/jobs/{ident}/report")
    def job_report_keep(ident: str, request: Request, body: dict = Body(...)):
        """Make the report and put it in Files, beside the job and not in it: the next one would have it inside."""
        here(request)
        data, name = jobs.report(ident, body.get("format", "pdf"), body.get("paper", "letter"))
        try:
            return files.save(name, data)
        except FileError as err:
            raise JobError(str(err)) from None

    @app.get("/api/jobs/{ident}/report.{form}")
    def job_report(ident: str, form: str, paper: str = "letter"):
        data, name = jobs.report(ident, form, paper)
        return Response(data, media_type="application/pdf" if form == "pdf" else "text/html; charset=utf-8", headers={
            "content-disposition": f'attachment; filename="{name}"', "x-content-type-options": "nosniff", "cache-control": "no-store",
            "content-security-policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"})

    @app.get("/api/jobs/{ident}/files.zip")
    def job_zip(ident: str):
        """Everything in the job and its report, as one file for a computer."""
        job = jobs.view(ident)
        report, name = jobs.report(ident)
        need, free = sum(i["size"] for i in job["items"]) + len(report), device.vitals(meter)["disk"]["free"]
        if free < KEEP_FREE + need:
            raise JobError("The device's storage is nearly full. Delete or copy some files first.")
        fd, path = tempfile.mkstemp(suffix=".zip", dir=state_dir)
        gone = BackgroundTask(lambda: Path(path).unlink(missing_ok=True))
        try:
            with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w") as z:          # pictures do not get smaller
                z.writestr(name, report)
                for i in job["items"]:
                    z.write(files.path(i["file"]), i["file"])
        except (OSError, FileError):
            Path(path).unlink(missing_ok=True)
            raise JobError("The files could not be put together. Try again.") from None
        return FileResponse(path, media_type="application/zip", filename=file_name(job["name"]) + ".zip", background=gone)

    @app.post("/api/screenshot")
    async def screenshot(request: Request):
        here(request)
        png = base64.b64decode((await helper({"do": "screenshot"}))["png"])
        try:
            return kept(time.strftime("Screen %Y-%m-%d %H.%M.%S.png"), png, screen.open or "launcher")
        except FileError as err:
            raise HTTPException(400, str(err)) from None

    @app.post("/api/usb")
    async def usb(request: Request, body: dict = Body(...)):
        here(request)
        return await helper({"do": "usb", **{k: body[k] for k in ("action", "stick", "files") if k in body}})

    return app
