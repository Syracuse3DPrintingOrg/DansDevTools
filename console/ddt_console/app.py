"""The DDT console: devices, tools, deploys and the tool viewer.

People sign in with the console's password, or through a sign-in proxy whose
Remote-* headers say who they are (DDT_AUTH, see auth.py). Machines (ddt
publish) use a bearer key on /ddt/api/v1/, which a proxy has to let through.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import shlex
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask

from ddtlib import flight, manifest, station

from .uibroker_theme import color_scheme, html_attrs
from . import __version__, about, account, auth, db, jobs, keys, live, modules, probe, proxy, screen, store, wizard
from .config import get_settings

HERE = Path(__file__).parent
TZ = ZoneInfo(os.environ.get("DDT_TZ", "UTC"))
MAX_BUNDLE = 64 * 1024 * 1024
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
log = logging.getLogger(__name__)

templates = Jinja2Templates(directory=str(HERE / "templates"))


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def ago(stamp: str | None) -> str:
    then = _parse(stamp)
    if then is None:
        return "never"
    seconds = int((datetime.now(UTC) - then).total_seconds())
    if seconds < 90:
        return "just now"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size * (2 if unit != "minute" else 1):
            n = seconds // size
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return f"{seconds} s ago"


def local(stamp: str | None) -> str:
    then = _parse(stamp)
    return then.astimezone(TZ).strftime("%Y-%m-%d %H:%M") if then else ""


def kib(value) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return ""
    for unit in ("KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "KB" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def duration(seconds) -> str:
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    return f"{d} d {h} h" if d else (f"{h} h {m} min" if h else f"{m} min")


def moment(seconds) -> str:
    """A device's own time stamp (Unix seconds), in the console's time zone."""
    try:
        return datetime.fromtimestamp(float(seconds), TZ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def first_words(value: str) -> str:
    """A tool's description up to its first stop: the line under its name on a tile."""
    return re.split(r"[:.,]", value, maxsplit=1)[0]


templates.env.filters.update(ago=ago, local=local, kib=kib, duration=duration, moment=moment, first_words=first_words)
templates.env.globals.update(ADDON_KINDS=store.ADDON_KINDS, ROLES=store.ROLES, KINDS=store.KINDS, ACTIONS=store.ACTIONS, version=__version__,
                             throttle_text=store.throttle_text, by_password=auth.by_password, runs_tools=store.runs_tools)


def device_strip() -> list[dict]:
    with db.session() as conn:
        return store.devices(conn)


templates.env.globals["device_strip"] = device_strip


def _asset_version() -> str:
    """In every static file's address: it changes with the files, so a deploy is seen at once."""
    digest = hashlib.sha256()
    for path in sorted((HERE / "static").rglob("*")):
        if path.is_file() and path.suffix in (".css", ".js"):
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


ASSET_VERSION = _asset_version()
templates.env.globals["asset_version"] = ASSET_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    keys.ensure_ssh_key()
    if get_settings().built_in:
        threading.Thread(target=modules.load_built_in, name="ddt-modules", daemon=True).start()
    if get_settings().background:
        jobs.resume()
    stop = probe.start() if get_settings().background else None
    yield
    if stop:
        stop.set()


app = FastAPI(title="DDT", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/ddt/static", StaticFiles(directory=str(HERE / "static")), name="static")


def who(request) -> str:
    """Who the sign-in proxy says it is. Without one, anybody could send these headers."""
    if auth.by_password():
        return ""
    for header in ("remote-email", "remote-user", "remote-name"):
        value = request.headers.get(header, "").strip()
        if value:
            return value[:120]
    return ""


def _host_ok(host: str) -> bool:
    name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    name = name.lower()
    if name in get_settings().hosts:
        return True
    # With a password, a page of another site gets nowhere without the cookie, which is this host's
    # own. So the console answers to its address and its name on the network without being told them.
    if not auth.by_password():
        return False
    try:
        ipaddress.ip_address(name.strip("[]"))
        return True
    except ValueError:
        return bool(re.fullmatch(r"[a-z0-9-]{1,63}(?:\.local)?", name))


def _ws_ok(ws: WebSocket) -> bool:
    host = ws.headers.get("host", "")
    return _host_ok(host) and ws.headers.get("origin", "") in (f"https://{host}", f"http://{host}") and auth.signed_in(ws.cookies)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not _host_ok(request.headers.get("host", "")):
        return Response("Unknown host", status_code=421, media_type="text/plain")
    path = request.url.path
    if request.method in UNSAFE and not path.startswith("/ddt/api/v1/"):
        origin = request.headers.get("origin", "")
        host = request.headers.get("host", "")
        if origin not in (f"https://{host}", f"http://{host}"):
            return Response("Cross-site request refused", status_code=403, media_type="text/plain")
    if not auth.is_open(path) and not auth.signed_in(request.cookies):
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            asked = path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/ddt/login?next={quote(asked, safe='')}", status_code=302, headers={"cache-control": "no-store"})
        return Response("Sign in first", status_code=401, media_type="text/plain", headers={"cache-control": "no-store"})
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Robots-Tag", "noindex")
    if path.startswith("/ddt/") and not path.startswith("/ddt/static/"):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'self'; form-action 'self'")
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def page(request: Request, name: str, status: int = 200, **context) -> HTMLResponse:
    context.setdefault("uibroker_attrs", html_attrs(request.cookies))
    context.setdefault("uibroker_scheme", color_scheme(request.cookies))
    return templates.TemplateResponse(request, name, context, status_code=status)


def not_found(request: Request, what: str) -> HTMLResponse:
    return page(request, "error.html", 404, title="Not found", message=f"There is no {what} by that name.")


# Health -------------------------------------------------------------------

@app.get("/ddt/healthz")
def healthz():
    with db.session() as conn:
        conn.execute("SELECT 1").fetchone()
    return {"ok": True, "version": __version__, "commit": get_settings().commit}


# Pages --------------------------------------------------------------------

@app.get("/")
def root(request: Request):
    # A tool's own link to its first page, from inside the viewer.
    target = proxy.from_page(request)
    if target:
        return proxy.redirect(request, target)
    return RedirectResponse("/ddt/", status_code=302)


def device_summary(conn, d: dict) -> dict:
    facts = d["facts"] or {}
    running, failing = [], []
    health = store.health(conn, d["id"])
    for t in store.tools(conn):
        if t["kind"] == "pi" and store.runs_tools(d) and facts:
            info = store.tool_on_device(t, d, health)
            if info["state"] in ("running", "partial"):
                running.append(t)
                if d["online"] and info["health"] and not info["health"]["ok"]:
                    failing.append(t)
    return {"device": d, "running": running, "failing": failing}


def tool_rows(conn) -> list[dict]:
    rows = []
    for t in store.tools(conn):
        build = store.latest_build(conn, t["name"])
        rows.append({"tool": t, "last": store.last_load_of_tool(conn, t["name"]), "build": build,
                     "source": store.source_status(conn, t, build), "section": store.section(t)})
    return rows


@app.get("/ddt/", response_class=HTMLResponse)
def index(request: Request):
    if not about.notice_read():
        return RedirectResponse("/ddt/notice", status_code=302)
    with db.session() as conn:
        devices = [device_summary(conn, d) for d in store.devices(conn)]
        recent = store.jobs(conn, limit=8)
        count = len(store.tools(conn))
    return page(request, "index.html", devices=devices, recent=recent, tool_count=count)


@app.get("/ddt/tools", response_class=HTMLResponse)
def tools_page(request: Request):
    with db.session() as conn:
        rows = tool_rows(conn)
    sections = [(name, sorted((r for r in rows if r["section"] == name and r["tool"]["kind"] == "pi"),
                              key=lambda r: r["tool"]["title"].lower())) for name in store.SECTIONS]
    sections.append(("Firmware", [r for r in rows if r["tool"]["kind"] == "esp32"]))
    return page(request, "tools.html", sections=[x for x in sections if x[1]])


@app.get("/ddt/activity", response_class=HTMLResponse)
def activity_page(request: Request):
    with db.session() as conn:
        recent = store.jobs(conn, limit=200)
    return page(request, "activity.html", recent=recent)


@app.get("/ddt/search.json")
def search_index():
    """What Search looks through: the console's pages, devices, and tools with the devices they run on."""
    out = [{"title": t, "text": x, "href": h, "icon": ""} for t, x, h in (
        ("Devices", "Every device", "/ddt/"), ("Tools", "Every published tool", "/ddt/tools"),
        ("Add-ons", "Hardware the tools plug into", "/ddt/addons"),
        ("Hardware", "Which adapter for which protocol", "/ddt/hardware"),
        ("Activity", "Installs, starts, stops and flashes", "/ddt/activity"),
        ("Add Device", "Set up a Raspberry Pi, a server or an ESP32 board", "/ddt/setup"),
        ("Add Module", "A tool somebody else made", "/ddt/modules/new"),
        ("Settings", "Password and keys", "/ddt/settings"),
        ("About", "Versions, licences and the notice", "/ddt/about"))]
    with db.session() as conn:
        for d in store.devices(conn):
            s = device_summary(conn, d)
            out.append({"title": d["name"], "text": f"{store.KINDS[d['kind']]}, {d['address']}", "icon": "",
                        "href": f"/ddt/devices/{d['slug']}"})
            if d["online"]:
                out += [{"title": t["title"], "text": f"On {d['name']}. {t['description']}"[:200],
                         "href": f"/ddt/view/{d['slug']}/{t['name']}", "icon": f"/ddt/tools/{t['name']}/icon.svg"}
                        for t in s["running"] if not t.get("home")]
        out += [{"title": t["title"], "text": f"Builds and details. {t['description']}"[:200],
                 "href": f"/ddt/tools/{t['name']}", "icon": f"/ddt/tools/{t['name']}/icon.svg"} for t in store.tools(conn)]
    return JSONResponse({"items": out}, headers={"cache-control": "no-store"})


@lru_cache(maxsize=256)
def _icon(build_id: int) -> bytes | None:
    with db.session() as conn:
        b = store.build(conn, build_id)
    return store.tool_icon(b) if b and b["meta"].get("format") == "tar.gz" else None


@app.get("/ddt/tools/{name}/icon.svg")
def tool_icon(name: str):
    with db.session() as conn:
        b = store.latest_build(conn, name) if store.tool(conn, name) else None
    svg = _icon(b["id"]) if b else None
    # Shown as an image. Opened on its own, it still may not run anything.
    return Response(svg or (HERE / "static" / "tool.svg").read_bytes(), media_type="image/svg+xml", headers={
        "cache-control": "max-age=300", "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


@app.get("/ddt/devices/new", response_class=HTMLResponse)
def device_new(request: Request):
    blank = {"slug": "", "name": "", "role": "dev", "kind": "pi", "address": "", "ssh_user": "",
             "ssh_port": 22, "ssh_key": "ssh_key", "probe_port": "", "ota_port": 3232, "ota_secret": "",
             "ota_noise_secret": "", "config": {"rotation": "0"}}
    return page(request, "device_form.html", device=blank, new=True, screens=store.SCREENS,
                rotations=store.ROTATIONS, error="")


def _form_device(form) -> dict:
    """The form's values in the shape the form template reads, to show them again after an error."""
    values = dict(form)
    values["config"] = {k: values.get(k, "") for k in ("screen", "rotation", "board", "power", "location", "notes", "purpose", "web_url")}
    values["config"]["accessories"] = [a for a in str(values.get("accessories", "")).splitlines() if a.strip()]
    values["config"]["tags"] = str(values.get("tags", "")).split()
    return values


@app.post("/ddt/devices/new", response_class=HTMLResponse)
async def device_create(request: Request):
    form = dict(await request.form())
    try:
        values = store.check_device(form)
        with db.session() as conn:
            store.save_device(conn, values)
    except store.Invalid as err:
        return page(request, "device_form.html", 400, device=_form_device(form), new=True, screens=store.SCREENS,
                    rotations=store.ROTATIONS, error=str(err))
    return RedirectResponse(f"/ddt/devices/{values['slug']}", status_code=303)


@app.get("/ddt/devices/{slug}", response_class=HTMLResponse)
async def device_page(request: Request, slug: str):
    with db.session() as conn:
        d = store.device(conn, slug)
        if d is None:
            return not_found(request, "device")
        health = store.health(conn, d["id"])
        attached = store.addons(conn, device_id=d["id"])
        tools = [store.tool_on_device(t, d, health, attached) for t in store.tools(conn)]
        builds = {t["tool"]["name"]: store.latest_build(conn, t["tool"]["name"]) for t in tools}
        history = store.jobs(conn, device_id=d["id"], limit=15)
        last = store.last_load_on_device(conn, d["id"])
    fitting = [t for t in tools if t["fits"]]
    installed = sorted((t for t in fitting if t["state"] in ("running", "partial", "stopped")),
                       key=lambda t: t["tool"]["title"].lower())
    for t in installed:
        t["newer"] = store.newer(t, builds.get(t["tool"]["name"]))
    available = [t for t in fitting if t not in installed]
    # Firmware a Pi can write to a board on its USB port.
    firmware = [t["tool"] for t in tools if store.runs_tools(d) and t["tool"]["kind"] == "esp32"
                and builds.get(t["tool"]["name"])]
    home = next((t for t in installed if t["tool"].get("home")), None)
    tiles = [t for t in installed if t is not home]
    by_name = {t["tool"]["name"]: t for t in tiles}
    sections = [("Pinned", [by_name[n] for n in store.FIRST if n in by_name][:4])]
    sections += [(name, [t for t in tiles if t["section"] == name]) for name in store.SECTIONS]
    has_launcher = bool(home and home["state"] in ("running", "partial"))
    tabs = [("overview", "Home")]
    if store.runs_tools(d) and d["ssh_user"]:
        tabs.append(("screen", "Screen"))
    if has_launcher:
        tabs.append(("files", "Files"))
    if d["kind"] == "esp32" or store.runs_tools(d):
        tabs.append(("tools", "Firmware" if d["kind"] == "esp32" else "Tools"))
    if store.runs_tools(d):
        tabs += [("io", "I/O"), ("system", "System")]
    tabs += [("history", "History"), ("config", "Configuration")]
    tab = request.query_params.get("tab", "overview")
    if tab not in {key for key, _ in tabs}:
        tab = "overview"
    kept, problem = {"files": [], "free": None}, ""
    if tab == "files":
        try:
            kept = await live.files(d, home["tool"])
        except live.Unanswered as err:
            problem = str(err)
    return page(request, "device.html", d=d, installed=installed, available=available, builds=builds,
                history=history, attached=attached, in_use=store.current_use(d, fitting, last), home=home,
                has_launcher=has_launcher, sections=[x for x in sections if x[1]], tabs=tabs, tab=tab, files=kept,
                files_problem=problem, firmware=firmware, interface_labels=flight.INTERFACE_LABELS,
                outdated=[t for t in installed if t["newer"]],
                switchable=flight.SWITCHABLE, rotations=(0, 90, 180, 270), station_version=station.VERSION)


def _launcher(conn, d: dict) -> dict | None:
    """The home tool's manifest when it runs on this device."""
    if not store.runs_tools(d) or not d["facts"]:
        return None
    for t in store.tools(conn):
        if t.get("home") and store.tool_on_device(t, d, {})["state"] in ("running", "partial"):
            return t
    return None


@app.get("/ddt/devices/{slug}/live")
async def device_live(slug: str):
    """What the device's Home shows beside the console's own records, asked every few seconds."""
    with db.session() as conn:
        d = store.device(conn, slug)
        if d is None:
            raise HTTPException(404)
        home = _launcher(conn, d)
        running = [t for t in store.tools(conn) if t["kind"] == "pi" and d["facts"]
                   and store.tool_on_device(t, d, {})["state"] in ("running", "partial")]
    if not store.runs_tools(d) or not d["online"]:
        return JSONResponse({"launcher": home is not None, "tools": {}, "problem": "" if d["online"] else "Offline"})
    return JSONResponse(await live.read(d, home, running), headers={"cache-control": "no-store"})


@app.post("/ddt/devices/{slug}/show")
async def device_show(request: Request, slug: str):
    """Put a tool, or the home screen, on the device's own screen."""
    form = dict(await request.form())
    name = str(form.get("tool", ""))
    with db.session() as conn:
        d = store.device(conn, slug)
        t = store.tool(conn, name) if name else None
        home = _launcher(conn, d) if d else None
    if d is None or (name and t is None):
        return not_found(request, "tool on that device")
    if d["production"]:
        return page(request, "error.html", 400, title="Not shown",
                    message=f"{d['name']} is production. The console only watches it.")
    if home is None:
        return page(request, "error.html", 400, title="Not shown",
                    message=f"{d['name']} has no launcher running, so its screen shows one tool only.")
    try:
        await live.show(d, home, name)
    except live.Unanswered as err:
        return page(request, "error.html", 502, title="Not shown", message=str(err))
    log.info("%s put %s on the screen of %s", who(request) or "someone", name or "the home screen", slug)
    if request.headers.get("accept", "").startswith("application/json"):
        return JSONResponse({"ok": True, "screen": name})
    return RedirectResponse(f"/ddt/devices/{slug}?tab=screen", status_code=303)


@app.get("/ddt/devices/{slug}/files/{name}")
async def device_file(request: Request, slug: str, name: str):
    with db.session() as conn:
        d = store.device(conn, slug)
        home = _launcher(conn, d) if d else None
    if home is None:
        return not_found(request, "file")
    try:
        res = await live.file(d, home, name)
    except live.Unanswered as err:
        return page(request, "error.html", 404, title="Not found", message=str(err))
    kind = res.headers.get("content-type", "").split(";")[0].strip()
    picture = kind in live.PICTURES and request.query_params.get("download") != "1"
    headers = {"cache-control": "no-store", "content-security-policy": "default-src 'none'; sandbox",
               "content-disposition": ("inline" if picture else "attachment") + "; filename*=UTF-8''" + quote(name, safe="")}
    return StreamingResponse(res.aiter_bytes(), media_type=kind if picture else "application/octet-stream",
                             headers=headers, background=BackgroundTask(res.aclose))


@app.get("/ddt/devices/{slug}/log/{name}", response_class=HTMLResponse)
def tool_log(request: Request, slug: str, name: str):
    """The tool's own log on the device, read over SSH."""
    with db.session() as conn:
        d = store.device(conn, slug)
        t = store.tool(conn, name)
    if d is None or t is None or t["kind"] != "pi" or not store.runs_tools(d) or d["production"]:
        return not_found(request, "tool on that device")
    text, error = "", ""
    try:
        units = " ".join(f"-u {shlex.quote(u)}" for u in t["units"])
        text = jobs.host_for(d).run(f"sudo journalctl {units} -n 300 --no-pager -o short-iso", check=False, timeout=30)
    except flight.FlightError as err:
        error = str(err)
    return page(request, "log.html", d=d, t=t, text=text, error=error)


@app.post("/ddt/devices/{slug}/update-all")
def device_update_all(request: Request, slug: str):
    """Update every tool on the device that has a newer build. One job each, one after the other."""
    with db.session() as conn:
        d = store.device(conn, slug)
        if d is None:
            return not_found(request, "device")
        names = [t for t in store.tools(conn) if t["kind"] == "pi" and store.newer(
            store.tool_on_device(t, d, {}), store.latest_build(conn, t["name"]))]
    try:
        for t in names:
            jobs.submit("update", d, t, None, who(request))
    except store.Invalid as err:
        return page(request, "error.html", 400, title="Not started", message=str(err))
    return RedirectResponse(f"/ddt/devices/{slug}?tab=history", status_code=303)


@app.get("/ddt/devices/{slug}/edit", response_class=HTMLResponse)
def device_edit(request: Request, slug: str):
    with db.session() as conn:
        d = store.device(conn, slug)
    if d is None:
        return not_found(request, "device")
    return page(request, "device_form.html", device=d, new=False, screens=store.SCREENS, rotations=store.ROTATIONS,
                error="")


@app.post("/ddt/devices/{slug}/edit", response_class=HTMLResponse)
async def device_update(request: Request, slug: str):
    form = dict(await request.form())
    with db.session() as conn:
        d = store.device(conn, slug)
        if d is None:
            return not_found(request, "device")
        try:
            values = store.check_device(form)
            store.save_device(conn, values, d["id"])
        except store.Invalid as err:
            return page(request, "device_form.html", 400, device={**_form_device(form), "slug": slug}, new=False,
                        screens=store.SCREENS, rotations=store.ROTATIONS, error=str(err))
    return RedirectResponse(f"/ddt/devices/{values['slug']}", status_code=303)


@app.post("/ddt/devices/{slug}/delete")
def device_delete(request: Request, slug: str):
    with db.session() as conn:
        d = store.device(conn, slug)
        if d is None:
            return not_found(request, "device")
        conn.execute("DELETE FROM devices WHERE id=?", (d["id"],))
    return RedirectResponse("/ddt/", status_code=303)


def job_params(action: str, form: dict) -> dict:
    """Turn a device form into a job's settings; jobs.check_params decides what is allowed."""
    if action == "interfaces":
        return {k: form.get(k) == "on" for k in flight.SWITCHABLE}
    if action == "screen":
        rotate = str(form.get("rotate", ""))
        return {"rotate": int(rotate) if rotate.isdigit() else rotate}
    if action == "built-in":
        return {k: str(form.get(k, "")).strip() for k in ("port", "name")} | {"tool": str(form.get("for", ""))}
    if action == "not-built-in":
        return {"id": str(form.get("id", ""))}
    if action == "flash-usb":
        baud = str(form.get("baud", "460800"))
        return {"port": str(form.get("port", "")), "baud": int(baud) if baud.isdigit() else baud}
    return {}


def _start_job(request: Request, form: dict, d: dict | None, t: dict | None):
    if d is None:
        return page(request, "error.html", 400, title="Pick a device", message="Choose a device to deploy to.")
    build_id = form.get("build")
    build_id = int(build_id) if str(build_id or "").isdigit() else None
    action = str(form.get("action", ""))
    try:
        job_id = jobs.submit(action, d, t, build_id, who(request), params=job_params(action, form))
    except store.Invalid as err:
        return page(request, "error.html", 400, title="Not started", message=str(err))
    return RedirectResponse(f"/ddt/jobs/{job_id}", status_code=303)


@app.post("/ddt/devices/{slug}/jobs")
async def device_job(request: Request, slug: str):
    form = dict(await request.form())
    with db.session() as conn:
        d = store.device(conn, slug)
        t = store.tool(conn, str(form.get("tool", ""))) if form.get("tool") else None
    if d is None:
        return not_found(request, "device")
    return _start_job(request, form, d, t)


@app.get("/ddt/tools/{name}", response_class=HTMLResponse)
def tool_page(request: Request, name: str):
    with db.session() as conn:
        t = store.tool(conn, name)
        if t is None:
            return not_found(request, "tool")
        devices = store.devices(conn)
        library = store.addons(conn)
        for acc in t["accessories"]:
            acc["library"] = store.matching_addons(acc, library)
        places = []
        for d in devices:
            info = store.tool_on_device(t, d, store.health(conn, d["id"]), [a for a in library if a["device_id"] == d["id"]])
            if info["fits"]:
                places.append({"device": d, **info})
        builds = store.builds(conn, name)
        history = store.jobs(conn, tool_name=name, limit=15)
        source = store.source_status(conn, t, builds[0] if builds else None)
    return page(request, "tool.html", t=t, places=places, builds=builds, history=history, source=source)


@app.post("/ddt/tools/{name}/publish-request")
def tool_publish_request(request: Request, name: str):
    """Ask the dev machine to publish the tool again from its repository (`ddt sync` picks it up)."""
    with db.session() as conn:
        t = store.tool(conn, name)
        if t is None:
            return not_found(request, "tool")
        store.request_publish(conn, name, who(request))
    return RedirectResponse(f"/ddt/tools/{name}#source", status_code=303)


@app.get("/ddt/hardware", response_class=HTMLResponse)
def hardware_page(request: Request):
    with db.session() as conn:
        matrix = store.adapter_matrix(conn)
    groups: dict[str, list[dict]] = {}
    for row in matrix["rows"]:
        groups.setdefault(row.get("group", "Other"), []).append(row)
    return page(request, "hardware.html", matrix=matrix, groups=groups,
                adapters=store.hardware_data()["adapters"])


@app.post("/ddt/tools/{name}/jobs")
async def tool_job(request: Request, name: str):
    form = dict(await request.form())
    with db.session() as conn:
        t = store.tool(conn, name)
        d = store.device(conn, str(form.get("device", "")))
    if t is None:
        return not_found(request, "tool")
    return _start_job(request, form, d, t)


@app.post("/ddt/tools/{name}/firmware", response_class=HTMLResponse)
async def firmware_upload(request: Request, name: str):
    form = await request.form()
    upload = form.get("image")
    with db.session() as conn:
        t = store.tool(conn, name)
        if t is None:
            return not_found(request, "tool")
        if t["kind"] != "esp32" or upload is None or not hasattr(upload, "read"):
            return page(request, "error.html", 400, title="Not uploaded", message="Choose a firmware image (.bin).")
        data = await upload.read(MAX_BUNDLE + 1)
        if len(data) > MAX_BUNDLE:
            return page(request, "error.html", 400, title="Not uploaded", message="The image is too large.")
        meta = {"repo": "upload", "commit": str(form.get("label", ""))[:40] or (upload.filename or "")[:40],
                "built": db.now(), "file": (upload.filename or "")[:60]}
        try:
            store.save_build(conn, name, data, meta, who(request))
        except store.Invalid as err:
            return page(request, "error.html", 400, title="Not uploaded", message=str(err))
    return RedirectResponse(f"/ddt/tools/{name}", status_code=303)


@app.get("/ddt/jobs/{job_id}", response_class=HTMLResponse)
def job_page(request: Request, job_id: int):
    with db.session() as conn:
        j = store.job(conn, job_id)
        d = conn.execute("SELECT slug FROM devices WHERE id=?", (j["device_id"],)).fetchone() if j else None
    if j is None:
        return not_found(request, "job")
    return page(request, "job.html", j=j, device_slug=d["slug"] if d else "")


@app.get("/ddt/jobs/{job_id}/status")
def job_json(job_id: int):
    with db.session() as conn:
        j = store.job(conn, job_id)
    if j is None:
        raise HTTPException(404)
    return {"state": j["state"], "log": j["log"], "finished": j["finished"]}


@app.get("/ddt/view/{slug}/{name}", response_class=HTMLResponse)
async def viewer(request: Request, slug: str, name: str):
    with db.session() as conn:
        d = store.device(conn, slug)
        t = store.tool(conn, name)
        info = store.tool_on_device(t, d, store.health(conn, d["id"])) if d and t else None
        home = _launcher(conn, d) if d else None
    if d is None or t is None or t["kind"] != "pi" or not store.runs_tools(d):
        return not_found(request, "tool on that device")
    if t.get("home"):
        return RedirectResponse(f"/ddt/devices/{slug}", status_code=302)   # the console's own page of it
    panel, two = store.panel_path(t), False
    if not info["local"] and panel != "/":
        two = await proxy.two_pages(slug, name, panel)
    asked = request.query_params.get("page")
    web_page = two and asked != "panel"
    path = "/" if web_page else panel
    # The device the console itself runs on is reached at the address this page was.
    address = (request.url.hostname or "") if d["address"] in ("127.0.0.1", "::1", "localhost") else d["address"]
    if ":" in address:
        address = f"[{address}]"
    return page(request, "view.html", d=d, t=t, info=info, two=two, path=path, panel=panel, has_launcher=home is not None,
                direct=f"http://{address}:{t['port']}{path}")


# Add-ons ------------------------------------------------------------------

@app.get("/ddt/addons", response_class=HTMLResponse)
def addons_page(request: Request):
    with db.session() as conn:
        rows = store.addons(conn)
    return page(request, "addons.html", addons=rows, kinds=store.ADDON_KINDS)


def _addon_form(request: Request, addon: dict, new: bool, error: str = "", status: int = 200):
    with db.session() as conn:
        devices = store.devices(conn)
    adapters = sorted(((k, a["title"]) for k, a in store.hardware_data()["adapters"].items() if not a.get("onboard")),
                      key=lambda kv: kv[1])
    return page(request, "addon_form.html", status, addon=addon, new=new, error=error, devices=devices,
                kinds=store.ADDON_KINDS, adapters=adapters)


@app.get("/ddt/addons/new", response_class=HTMLResponse)
def addon_new(request: Request):
    adapter = request.query_params.get("adapter", "")
    known = store.hardware_data()["adapters"].get(adapter)
    return _addon_form(request, {"name": known["title"] if known else "", "category": "other",
                                 "usb": known.get("usb", "") if known else "", "quantity": 1, "location": "",
                                 "device_slug": "", "source": "", "notes": "", "adapter": adapter if known else ""},
                       True)


@app.post("/ddt/addons/new", response_class=HTMLResponse)
async def addon_create(request: Request):
    form = dict(await request.form())
    try:
        with db.session() as conn:
            store.save_addon(conn, store.check_addon(conn, form))
    except store.Invalid as err:
        return _addon_form(request, {**form, "device_slug": form.get("device", "")}, True, str(err), 400)
    return RedirectResponse("/ddt/addons", status_code=303)


@app.get("/ddt/addons/{addon_id}", response_class=HTMLResponse)
def addon_edit(request: Request, addon_id: int):
    with db.session() as conn:
        a = store.addon(conn, addon_id)
    if a is None:
        return not_found(request, "add-on")
    return _addon_form(request, a, False)


@app.post("/ddt/addons/{addon_id}", response_class=HTMLResponse)
async def addon_update(request: Request, addon_id: int):
    form = dict(await request.form())
    with db.session() as conn:
        a = store.addon(conn, addon_id)
        if a is None:
            return not_found(request, "add-on")
        if form.get("delete") == "1":
            conn.execute("DELETE FROM addons WHERE id=?", (addon_id,))
            return RedirectResponse("/ddt/addons", status_code=303)
        try:
            store.save_addon(conn, store.check_addon(conn, form), addon_id)
        except store.Invalid as err:
            return _addon_form(request, {**a, **form, "device_slug": form.get("device", "")}, False, str(err), 400)
    return RedirectResponse("/ddt/addons", status_code=303)


# Machine API --------------------------------------------------------------

def require_key(request: Request) -> None:
    path = get_settings().publish_key_hash_file
    expected = path.read_text().strip().lower() if path.is_file() else ""
    sent = request.headers.get("authorization", "")
    if not expected or not sent.startswith("Bearer "):
        raise HTTPException(401, "A bearer key is required")
    digest = hashlib.sha256(sent[7:].strip().encode()).hexdigest()
    if not hmac.compare_digest(digest, expected):
        raise HTTPException(401, "That key is not accepted")


async def read_body(request: Request, limit: int) -> bytes:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, "Too large")
        chunks.append(chunk)
    return b"".join(chunks)


@app.put("/ddt/api/v1/tools/{name}")
async def api_manifest(request: Request, name: str):
    require_key(request)
    text = (await read_body(request, 64 * 1024)).decode("utf-8", errors="strict")
    try:
        tool = manifest.parse(text)
    except manifest.ManifestError as err:
        raise HTTPException(422, str(err)) from err
    if tool["name"] != name:
        raise HTTPException(422, "The manifest's name does not match the address")
    with db.session() as conn:
        try:
            store.save_manifest(conn, text, request.headers.get("x-ddt-catalog", "")[:60])
        except store.Invalid as err:
            raise HTTPException(422, str(err)) from err
    return {"tool": name}


@app.get("/ddt/api/v1/tools")
def api_tools(request: Request):
    """Every published tool, its catalog and the newest build's source, for `ddt check` and `ddt sync`."""
    require_key(request)
    with db.session() as conn:
        out = []
        for t in store.tools(conn):
            b = store.latest_build(conn, t["name"])
            src = store.source_status(conn, t, b)
            out.append({"name": t["name"], "kind": t["kind"], "catalog": t["catalog"],
                        "build": ({"id": b["id"], **{k: b["meta"].get(k, "") for k in
                                                     ("repo", "commit", "dirty", "built", "remote", "ref", "from")}}
                                  if b else None),
                        "upstream": {k: src[k] for k in ("remote", "ref", "head", "state", "checked", "error")}})
    return JSONResponse({"tools": out})


@app.put("/ddt/api/v1/tools/{name}/upstream")
async def api_upstream(request: Request, name: str):
    """What the dev machine saw at the tool's repository: the head of its branch or tag."""
    require_key(request)
    try:
        body = json.loads(await read_body(request, 8 * 1024) or b"{}")
        if not isinstance(body, dict):
            raise ValueError
    except ValueError as err:
        raise HTTPException(422, "Send a JSON object") from err
    with db.session() as conn:
        if store.tool(conn, name) is None:
            raise HTTPException(404, "No such tool")
        try:
            store.save_upstream(conn, name, store.check_upstream(body))
        except store.Invalid as err:
            raise HTTPException(422, str(err)) from err
    return {"tool": name}


@app.get("/ddt/api/v1/requests")
def api_requests(request: Request):
    """Publish requests made on the console's pages, waiting for `ddt sync` on the dev machine."""
    require_key(request)
    with db.session() as conn:
        return JSONResponse({"requests": store.pending_requests(conn)})


@app.post("/ddt/api/v1/requests/{request_id}")
async def api_request_done(request: Request, request_id: int):
    require_key(request)
    try:
        body = json.loads(await read_body(request, 4 * 1024) or b"{}")
        if not isinstance(body, dict):
            raise ValueError
    except ValueError as err:
        raise HTTPException(422, "Send a JSON object") from err
    with db.session() as conn:
        try:
            ok = store.finish_request(conn, request_id, str(body.get("state", "")), str(body.get("note", "")))
        except store.Invalid as err:
            raise HTTPException(422, str(err)) from err
    if not ok:
        raise HTTPException(404, "No pending request with that number")
    return {"request": request_id}


@app.put("/ddt/api/v1/tools/{name}/bundle")
async def api_bundle(request: Request, name: str):
    require_key(request)
    data = await read_body(request, MAX_BUNDLE)
    with db.session() as conn:
        try:
            build_id = store.save_build(conn, name, data, dict(request.query_params), "ddt publish")
        except store.Invalid as err:
            raise HTTPException(422, str(err)) from err
    return {"tool": name, "id": build_id}


@app.post("/ddt/api/v1/addons")
async def api_addons(request: Request):
    """Add or update add-ons by name, for loading a library from an inventory system."""
    require_key(request)
    try:
        items = json.loads(await read_body(request, 512 * 1024))
    except ValueError as err:
        raise HTTPException(422, "Send a JSON list of add-ons") from err
    if not isinstance(items, list) or len(items) > 500:
        raise HTTPException(422, "Send a JSON list of at most 500 add-ons")
    done = []
    with db.session() as conn:
        for item in items:
            if not isinstance(item, dict):
                raise HTTPException(422, "Each add-on is an object")
            try:
                values = store.check_addon(conn, {k: v for k, v in item.items() if v is not None})
            except store.Invalid as err:
                raise HTTPException(422, f"{item.get('name', '?')}: {err}") from err
            row = conn.execute("SELECT id FROM addons WHERE name=?", (values["name"],)).fetchone()
            done.append(store.save_addon(conn, values, row["id"] if row else None))
    return {"saved": len(done)}


@app.post("/ddt/api/v1/devices")
async def api_devices(request: Request):
    """Add or update devices by short name, with the same fields as the device form."""
    require_key(request)
    try:
        items = json.loads(await read_body(request, 256 * 1024))
    except ValueError as err:
        raise HTTPException(422, "Send a JSON list of devices") from err
    if not isinstance(items, list) or len(items) > 200:
        raise HTTPException(422, "Send a JSON list of at most 200 devices")
    with db.session() as conn:
        for item in items:
            form = {k: ("\n".join(v) if isinstance(v, list) and k == "accessories" else
                        " ".join(v) if isinstance(v, list) else v) for k, v in item.items()}
            try:
                values = store.check_device(form)
            except store.Invalid as err:
                raise HTTPException(422, f"{item.get('slug', '?')}: {err}") from err
            existing = store.device(conn, values["slug"])
            store.save_device(conn, values, existing["id"] if existing else None)
    return {"saved": len(items)}


@app.get("/ddt/api/v1/status")
def api_status(request: Request):
    require_key(request)
    with db.session() as conn:
        out = []
        for d in store.devices(conn):
            health = store.health(conn, d["id"])
            tools = [{"tool": i["tool"]["name"], "state": i["state"],
                      "healthy": bool(i["health"]["ok"]) if i["health"] else None}
                     for i in (store.tool_on_device(t, d, health) for t in store.tools(conn)) if i["fits"]]
            out.append({"device": d["slug"], "role": d["role"], "kind": d["kind"], "online": bool(d["online"]),
                        "last_seen": d["last_seen"], "tools": tools})
    return JSONResponse({"devices": out})


app.include_router(account.router(page, who))
app.include_router(wizard.router(page, who))

# Tool proxy (last, so it only gets what nothing above matched) -------------

ALL = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.api_route("/open/{slug}/{name}", methods=ALL)
def open_bare(slug: str, name: str):
    return RedirectResponse(f"/open/{slug}/{name}/", status_code=307, headers={"cache-control": "no-store"})


@app.api_route("/open/{slug}/{name}/{path:path}", methods=ALL)
async def open_tool(request: Request, slug: str, name: str, path: str):
    base = proxy.resolve(slug, name)
    if base is None:
        return not_found(request, "tool on that device")
    response = await proxy.forward(request, base, proxy.prefix(slug, name))
    response.set_cookie(proxy.COOKIE, f"{slug}/{name}", httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")
    return response


@app.get("/ddt/devices/{slug}/screen", response_class=HTMLResponse)
def device_screen(request: Request, slug: str):
    with db.session() as conn:
        d = store.device(conn, slug)
    if d is None or not store.runs_tools(d):
        return not_found(request, "Pi")
    return page(request, "screen.html", d=d, embed=request.query_params.get("embed") == "1")


@app.websocket("/ddt/devices/{slug}/screen/ws")
async def device_screen_ws(ws: WebSocket, slug: str):
    if not _ws_ok(ws):
        await ws.close(code=1008)
        return
    with db.session() as conn:
        d = store.device(conn, slug)
    if d is None or not store.runs_tools(d):
        await ws.close(code=1008)
        return
    try:
        target = jobs.host_for(d)
    except flight.FlightError:
        await ws.close(code=1011)
        return
    drive = ws.query_params.get("drive") == "1" and not d["production"]
    (log.warning if drive else log.info)("screen of %s opened by %s%s", d["slug"], who(ws) or "someone",
                                        ", driving" if drive else ", view only")
    await screen.bridge(ws, flight.screen_argv(target), drive)


@app.websocket("/open/{slug}/{name}/{path:path}")
async def open_tool_ws(ws: WebSocket, slug: str, name: str, path: str):
    await _ws(ws, slug, name, path)


async def _ws(ws: WebSocket, slug: str, name: str, path: str):
    if not _ws_ok(ws):
        await ws.close(code=1008)
        return
    base = proxy.resolve(slug, name)
    if base is None:
        await ws.close(code=1008)
        return
    await proxy.forward_ws(ws, base, path)


@app.websocket("/{path:path}")
async def tool_ws(ws: WebSocket, path: str):
    target = proxy.pick_target(ws)
    if target is None:
        await ws.close(code=1008)
        return
    await _ws(ws, target[0], target[1], path)


@app.api_route("/{path:path}", methods=ALL)
async def tool_paths(request: Request, path: str):
    if path.startswith("ddt/"):
        return not_found(request, "page")
    target = proxy.pick_target(request)
    base = proxy.resolve(*target) if target else None
    if base is None:
        return not_found(request, "page")
    if request.method in ("GET", "HEAD"):
        return proxy.redirect(request, target)
    return await proxy.forward(request, base, proxy.prefix(*target))
