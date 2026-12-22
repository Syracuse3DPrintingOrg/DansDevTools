"""The API behind the device's screen (/panel): what it draws, and everything that is set up on it.

The web page keeps the older routes in app.py. Both write the same channel
file and the same alarm limits. Errors here are sentences for the person at the
screen: the engine's own wording goes through words.plain.
"""

from __future__ import annotations

import math
import re
import time

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response

from benchkit import gate

from . import __version__, drivers, find
from .channels import DEMO_KINDS, LOADS, MAX_CHANNELS, METER_BAUD, METERS, SCPI_MODELS, SECRETS, TESTERS, ChannelError, check, host, origin
from .drivers import demo
from .poller import SERIES
from .settings import CHEMISTRIES, SettingsError
from .supply import TOOL, ActionError
from .words import plain, reading_name, source_line, story

DAY = 86400.0
FIELDS = {"host": "The address", "base_url": "Home Assistant's address", "port": "The USB adapter", "id": "The name", "title": "The name",
          "map": "The model", "unit": "The device number", "baudrate": "The baud rate", "address": "The I2C address", "shunt_ohms": "The shunt",
          "max_current": "The highest current", "max_voltage": "The highest voltage", "interval": "How often it is read", "topics": "The topic",
          "topic": "The topic", "entities": "The sensors", "http_port": "The port", "tcp_port": "The port", "ups": "The UPS name", "user": "The user name",
          "amps_per_volt": "The clamp's rating", "mains_voltage": "The mains voltage", "power_factor": "The power factor", "model": "The model", "which": "Which one it is",
          "max_power": "The highest power"}
DEMO = {"load": ("demo-bench", "Demo Bench"), "battery": ("demo-battery", "Demo Battery"), "supply": ("demo-supply", "Demo Supply"),
        "tester": ("demo-usb", "Demo USB Tester"), "meter": ("demo-meter", "Demo Multimeter"), "cell": ("demo-cell", "Demo Battery Tester")}


def friendly(err: Exception) -> str:
    """The settings check names its own fields. Say the ones the screen shows."""
    text = str(err)
    m = re.match(r"^([a-z0-9_]+)(:?) (.*)$", text, re.S)
    if m and m[1] in FIELDS:
        rest = m[3] if not m[2] else "is " + m[3]
        return f"{FIELDS[m[1]]} {rest}".rstrip(".") + "."
    return text[:1].upper() + text[1:].rstrip(".") + "."


def slug(title: str, taken) -> str:
    """An id for a new source, from its name. One that was used before is not given out again: its history would come with it."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:26].strip("-") or "source"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


def routes(poller, history, settings, vault, live, desk, inrush, finder, tries, maps) -> APIRouter:
    api = APIRouter()
    log = poller.log

    def run_of(cid: str):
        run = poller.run(cid)
        if run is None:
            raise HTTPException(404, "That source is gone. Go back to the list.")
        return run

    def titles() -> dict[str, str]:
        return {c["id"]: c["title"] for c in poller.channels}

    def unit_of(series: str) -> str:
        cid, _, key = series.partition(".")
        run = poller.run(cid)
        got = run.reading["values"].get(key, {}).get("unit") if run else None
        if got is not None:
            return got
        return {"power": "W", "voltage": "V", "current": "A", "energy": "Wh"}.get(key.replace("_", "-").rsplit("-", 1)[-1], "")

    def about(series: str) -> dict:
        cid, _, key = series.partition(".")
        run = poller.run(cid)
        limits = poller.alarms.limits.get(series, {})
        return {"series": series, "channel": cid, "title": run.cfg["title"] if run else cid, "name": reading_name(key), "unit": unit_of(series),
                "min": limits.get("min"), "max": limits.get("max")}

    def names(series: list[str], most: int = 8) -> list[str]:
        out = [s for item in series for s in item.split(",") if s]
        if not out or len(out) > most or any(not SERIES.match(s) for s in out):
            raise HTTPException(400, f"Choose one to {most} readings.")
        return list(dict.fromkeys(out))

    def bounds(lo: float | None, hi: float | None) -> tuple[float, float]:
        now = time.time()
        hi = now if hi is None or not math.isfinite(hi) else min(hi, now)
        lo = hi - 3600 if lo is None or not math.isfinite(lo) else lo
        lo = max(lo, now - 31 * DAY)
        if hi - lo < 1:
            lo = hi - 1
        return lo, hi

    def save(channels: list[dict]) -> None:
        try:
            poller.save_channels(channels)
        except drivers.ContextError as err:
            raise HTTPException(400, str(err)) from err

    # Now ------------------------------------------------------------------------------

    @api.get("/api/now")
    def now():
        t = time.time()
        writes = gate.writes_state(TOOL)
        return {**live.snapshot(t), "version": __version__, "writes": writes["on"], "price": settings.price, "currency": settings.currency,
                "active": [live.alarm_words(s, a, t) for s, a in list(poller.alarms.active.items())],
                "limits": poller.alarms.limits, "problems": len(poller.store.problems), "plugged": finder.fresh(),
                "testing": [cid for cid in list(poller.runs) if poller.busy(cid)]}

    @api.get("/api/summary")
    def summary():
        return live.summary()

    # Charts and totals ------------------------------------------------------------------

    @api.get("/api/chart")
    def chart(series: list[str] = Query(...), lo: float | None = Query(None, alias="from"), hi: float | None = Query(None, alias="to"),
              points: int = Query(700, ge=20, le=2000)):
        want = names(series)
        lo, hi = bounds(lo, hi)
        return {"from": lo, "to": hi, "series": [about(s) for s in want], **history.chart(want, lo, hi, points)}

    @api.get("/api/stats")
    def stats(series: list[str] = Query(...), lo: float | None = Query(None, alias="from"), hi: float | None = Query(None, alias="to")):
        want = names(series, 16)
        lo, hi = bounds(lo, hi)
        return {"from": lo, "to": hi, "series": [{**about(s), **history.stats(s, lo, hi)} for s in want]}

    @api.get("/api/chart.csv")
    def chart_csv(series: list[str] = Query(...), lo: float | None = Query(None, alias="from"), hi: float | None = Query(None, alias="to"),
                  minutes: bool = False):
        want = names(series)
        lo, hi = bounds(lo, hi)
        heads = {}
        for s in want:
            a = about(s)
            heads[s] = f"{a['title']} {a['name'].lower()}" + (f" ({a['unit']})" if a["unit"] else "")
        # Every sample for up to two days: a month of them would not fit in this device's memory.
        return Response(history.csv(heads, lo, hi, minutes or hi - lo > 2 * DAY), media_type="text/csv")

    # Sources -----------------------------------------------------------------------------

    def checked(data: dict, cid: str = "") -> dict:
        cfg = data.get("config")
        if not isinstance(cfg, dict):
            raise HTTPException(400, "Choose what to read first.")
        try:
            return check({**cfg, "id": cid or "new", "title": data.get("title") or cfg.get("title") or ""}, maps)
        except ChannelError as err:
            raise HTTPException(400, friendly(err)) from err

    @api.get("/api/sources/options")
    def options():
        return {"maps": [{"id": m["id"], "title": m["title"], "kind": m["kind"], "transport": m["transport"], "supply": bool(m["supply"]),
                          "baudrate": m["defaults"].get("baudrate", 9600), "unit": m["defaults"].get("unit", 1), "verified": m["verified"]}
                         for m in sorted(maps.values(), key=lambda m: m["title"])],
                "scpi": [{"id": k, **v} for k, v in SCPI_MODELS.items()], "testers": TESTERS, "meters": METERS, "meter_baud": METER_BAUD, "loads": LOADS, "secrets": vault.state(), "secret_for": SECRETS,
                "chemistries": CHEMISTRIES, "home": sorted({c["base_url"] for c in poller.channels if c["type"] == "homeassistant"}),
                "ports": find.adapters(finder.dev, finder.sys)}

    @api.post("/api/sources/try")
    def try_source(data: dict = Body(...)):
        """Read it once without keeping it. A failure is an answer, not an error."""
        cfg = checked(data)
        if data.get("replaces") and (why := poller.busy(str(data["replaces"]))):
            raise HTTPException(409, why)
        try:
            got = poller.probe(cfg, str(data.get("replaces") or ""))
        except Exception as err:  # noqa: BLE001 - whatever went wrong is what the person wants to know
            return {"ok": False, **plain(cfg, str(err) or type(err).__name__), "source": source_line(cfg, maps)}
        faults = [plain(cfg, f)["text"] if " is unavailable" in f or " is unknown" in f else f for f in got["faults"]]
        return {"ok": True, "values": find.summarize(got["values"]), "faults": faults, "info": got["info"], "supply": got["supply"],
                "source": source_line(cfg, maps)}

    @api.post("/api/sources")
    def keep(data: dict = Body(...)):
        """Add a source, or save one that was edited (replaces: its id)."""
        cid = str(data.get("replaces") or "")
        if cid:
            old = run_of(cid).cfg
            cfg = checked({**data, "title": data.get("title") or old["title"]}, cid)
            channels = [cfg if c["id"] == cid else c for c in poller.channels]
        else:
            if len(poller.channels) >= MAX_CHANNELS:
                raise HTTPException(400, f"{MAX_CHANNELS} sources is the most. Remove one first.")
            cfg = checked(data)
            taken = {c["id"] for c in poller.channels} | {s.partition(".")[0] for s in history.series()}
            cfg["id"] = slug(cfg["title"] if cfg["title"] != "new" else cfg["type"], taken)
            channels = [*poller.channels, cfg]
        save(channels)
        return {"ok": True, "channel": cfg}

    @api.post("/api/sources/{cid}/set")
    def set_source(cid: str, data: dict = Body(...)):
        """Rename or pause one, or change how often it is read, without touching how it is reached."""
        old = run_of(cid).cfg
        want = {**old, **{k: data[k] for k in ("title", "enabled", "interval") if k in data}}
        if not str(want["title"]).strip():
            raise HTTPException(400, "Give it a name.")
        try:
            cfg = check(want, maps)
        except ChannelError as err:
            raise HTTPException(400, friendly(err)) from err
        save([cfg if c["id"] == cid else c for c in poller.channels])
        return {"ok": True, "channel": cfg}

    @api.post("/api/sources/{cid}/remove")
    def remove(cid: str):
        """Remove one and answer with what puts it back. Its history stays in the log, so an undo loses nothing."""
        cfg = run_of(cid).cfg
        at = next(i for i, c in enumerate(poller.channels) if c["id"] == cid)
        prefix = cid + "."
        undo = {"channel": cfg, "at": at, "alarms": {s: v for s, v in poller.alarms.limits.items() if s.startswith(prefix)},
                "battery": settings.battery.get(cid), "total": settings.total.get(cid)}
        save([c for c in poller.channels if c["id"] != cid])
        poller.alarms.save({s: v for s, v in poller.alarms.limits.items() if not s.startswith(prefix)})
        settings.change(battery={k: v for k, v in settings.battery.items() if k != cid}, total={k: v for k, v in settings.total.items() if k != cid})
        return {"ok": True, "undo": undo}

    @api.post("/api/sources/restore")
    def restore(data: dict = Body(...)):
        try:
            cfg = check(data.get("channel") or {}, maps)
        except ChannelError as err:
            raise HTTPException(400, friendly(err)) from err
        if any(c["id"] == cfg["id"] for c in poller.channels) or len(poller.channels) >= MAX_CHANNELS:
            raise HTTPException(409, "It is there already.")
        at = data.get("at")
        at = at if isinstance(at, int) and not isinstance(at, bool) and 0 <= at <= len(poller.channels) else len(poller.channels)
        save([*poller.channels[:at], cfg, *poller.channels[at:]])
        prefix = cfg["id"] + "."
        alarms = {s: v for s, v in (data.get("alarms") or {}).items() if isinstance(s, str) and s.startswith(prefix)}
        try:
            poller.alarms.save({**poller.alarms.limits, **alarms})
            if data.get("battery"):
                settings.change(battery={**settings.battery, cfg["id"]: data["battery"]})
            if data.get("total") is not None:
                settings.change(total={**settings.total, cfg["id"]: bool(data["total"])})
        except (ValueError, SettingsError) as err:
            raise HTTPException(400, str(err)) from err
        return {"ok": True}

    @api.post("/api/demo")
    def demo_readings(data: dict = Body(...)):
        """Add the simulated sources with a day of history, or take them and their history away."""
        ids = {cid for cid, _ in DEMO.values()}
        if data.get("on") is not True:
            save([c for c in poller.channels if c["type"] != "demo"])
            for cid in ids:
                log.forget(cid)
                history.forget(cid)
            poller.alarms.save({s: v for s, v in poller.alarms.limits.items() if s.partition(".")[0] not in ids})
            settings.change(battery={k: v for k, v in settings.battery.items() if k not in ids})
            return {"ok": True}
        t = time.time()
        have = {c["id"] for c in poller.channels}
        rows = []
        for kind in DEMO_KINDS:
            cid, _title = DEMO[kind]
            if cid in have or kind not in ("load", "battery"):
                continue
            fn = demo.load if kind == "load" else demo.battery
            for i in range(int(DAY / 20)):
                at = t - DAY + i * 20
                rows += [(at, f"{cid}.{key}", round(value, 3)) for key, value in fn(at).items()]
        for start in range(0, len(rows), 5000):          # small writes, so the real sources' readings get in between
            log.add_samples(rows[start:start + 5000])
        for cid in ids:
            history.forget(cid)
        settings.change(battery={**settings.battery, DEMO["battery"][0]: {"volts": "voltage", "amps": "current", "empty": 10.8, "capacity": 6.2,
                                                                          "full_at": demo.last_full(t)}})
        new = [check({"type": "demo", "kind": kind, "id": DEMO[kind][0], "title": DEMO[kind][1], "interval": 1.0}, maps)
               for kind in DEMO_KINDS if DEMO[kind][0] not in have]
        save([*poller.channels, *new][:MAX_CHANNELS])
        history.add_up()
        return {"ok": True, "added": len(new)}

    # Finding --------------------------------------------------------------------------------

    @api.get("/api/find")
    def found():
        return finder.state()

    @api.post("/api/find")
    def look():
        finder.start()
        return finder.state()

    @api.post("/api/find/address")
    def address(data: dict = Body(...)):
        """What answers at one address."""
        try:
            at = host({"host": data.get("host")})
        except ChannelError as err:
            raise HTTPException(400, "Type an address such as 192.0.2.10, or a name, without http://.") from err
        items = find.identify(at, maps)
        return {"host": at, "items": [{**i, "used": next((c["title"] for c in poller.channels if i.get("config") and find.same_source(c, i["config"])), "")}
                                      for i in items]}

    @api.get("/api/find/serial")
    def serial_state():
        job = {k: v for k, v in tries.job.items() if k != "error"}
        if tries.job.get("error"):
            job["says"] = plain({"type": "scpi", "port": tries.job["port"]}, tries.job["error"])
        return job

    @api.post("/api/find/serial")
    def serial_try(data: dict = Body(...)):
        port = data.get("port")
        known = {p for a in find.adapters(finder.dev, finder.sys) for p in (a["port"], a["tty"])}
        if port not in known:
            raise HTTPException(400, "That adapter is not plugged in any more.")
        held = next((a["held"] for a in find.adapters(finder.dev, finder.sys) if port in (a["port"], a["tty"])), "")
        if held:
            raise HTTPException(409, f"{held} has that adapter open. Stop it on the home screen first.")
        same = {p for a in find.adapters(finder.dev, finder.sys) if port in (a["port"], a["tty"]) for p in (a["port"], a["tty"])}
        used = next((c["title"] for c in poller.channels if c.get("port") in same and c["enabled"]), "")
        if used:
            raise HTTPException(409, f"{used} reads that adapter. Pause it first.")
        tries.start(port)
        return serial_state()

    @api.post("/api/find/serial/stop")
    def serial_stop():
        tries.halt.set()
        return serial_state()

    @api.post("/api/find/home")
    def home(data: dict = Body(...)):
        """Home Assistant's power sensors, by device."""
        cfg = {"type": "homeassistant", "base_url": str(data.get("base_url") or "")}
        try:
            devices = vault.use("ha-token", origin(cfg), lambda token: find.ha_sensors(cfg["base_url"], token))
        except ChannelError as err:
            raise HTTPException(400, "Type Home Assistant's address, such as http://192.0.2.10:8123.") from err
        except Exception as err:  # noqa: BLE001 - said in words
            return {"ok": False, **plain(cfg, str(err)), "kept_for": vault.elsewhere("ha-token", origin(cfg))}
        used = {e["entity_id"]: c["title"] for c in poller.channels if c["type"] == "homeassistant" for e in c["entities"]}
        for d in devices:
            d["used"] = next((used[r["entity_id"]] for r in d["readings"] if r["entity_id"] in used), "")
        return {"ok": True, "devices": devices}

    @api.post("/api/secret")
    def secret(data: dict = Body(...)):
        """Keep a password or token for one address: that of a source (channel), or of settings not saved yet (config).

        address is the one the person was shown. A source whose address was changed meanwhile does not get what they typed.
        """
        cfg = run_of(str(data["channel"])).cfg if data.get("channel") else data.get("config")
        try:
            at = origin(cfg)
            if not at or SECRETS[cfg["type"]] != data.get("name"):
                raise SettingsError("Say which address it is for.")
            if data.get("channel") and data.get("address") != at:
                raise HTTPException(409, "Its address was changed just now. Look at it before you type this again.")
            vault.set(str(data.get("name")), at, data.get("value") if data.get("value") is not None else "")
        except ChannelError as err:
            raise HTTPException(400, friendly(err)) from err
        except SettingsError as err:
            raise HTTPException(400, str(err)) from err
        for run in list(poller.runs.values()):
            if origin(run.cfg) == at:
                poller.let_go(run.cfg["id"])        # an MQTT connection holds the password it began with
        return {"ok": True, "secrets": vault.state(), "address": at}

    # Settings ---------------------------------------------------------------------------------

    @api.get("/api/settings")
    def get_settings():
        return {**settings.public(), "secrets": vault.state()}

    @api.post("/api/settings")
    def set_settings(data: dict = Body(...)):
        try:
            settings.change(**{k: data[k] for k in ("price", "currency", "total", "presets") if k in data})
        except SettingsError as err:
            raise HTTPException(400, str(err)) from err
        return get_settings()

    @api.post("/api/battery/{cid}")
    def set_battery(cid: str, data: dict = Body(...)):
        """Say that a source is a battery, or with null that it is not."""
        run = run_of(cid)
        cell = data.get("battery")
        rest = {k: v for k, v in settings.battery.items() if k != cid}
        try:
            settings.change(battery={**rest, cid: cell} if cell else rest)
        except SettingsError as err:
            raise HTTPException(400, str(err)) from err
        c = live.channel(cid)
        c.battery = live.cell(cid, settings.battery[cid], time.time()) if cell else None
        live.heard(run, run.updated or time.time(), run.status == "ok")
        return {"ok": True, "battery": c.battery, "settings": settings.battery.get(cid)}

    # Alarms and the log -------------------------------------------------------------------------

    @api.get("/api/alarms/list")
    def alarm_list():
        t = time.time()
        known = {c["id"] for c in poller.channels}
        limits = []
        for series, lim in poller.alarms.limits.items():
            if series.partition(".")[0] not in known:
                continue
            run = poller.run(series.partition(".")[0])
            item = run.reading["values"].get(series.partition(".")[2], {})
            limits.append({**about(series), "for": lim.get("for", 0), "value": item.get("value"), "active": series in poller.alarms.active,
                           "enabled": run.cfg["enabled"], "fresh": live.fresh(run, t)})
        return {"active": [live.alarm_words(s, a, t) for s, a in list(poller.alarms.active.items())], "limits": limits}

    @api.post("/api/alarms/one")
    def set_alarm(data: dict = Body(...)):
        """One reading's limits. With neither a low nor a high one it has none."""
        series = data.get("series")
        if not isinstance(series, str) or not SERIES.match(series) or poller.run(series.partition(".")[0]) is None:
            raise HTTPException(400, "Choose a reading first.")
        rest = {s: v for s, v in poller.alarms.limits.items() if s != series}
        one = {k: data.get(k) for k in ("min", "max", "for")}
        try:
            poller.alarms.save({**rest, series: {**one, "for": one["for"] or 0}} if one["min"] is not None or one["max"] is not None else rest)
        except ValueError as err:
            raise HTTPException(400, "The low limit has to be under the high one." if "above the high" in str(err) else "Type a number.") from err
        return {"ok": True}

    @api.get("/api/log")
    def history_log(group: str = Query("", pattern="^[a-z]{0,10}$"), channel: str = Query("", pattern="^[a-z0-9-]{0,31}$"),
                    limit: int = Query(100, ge=1, le=300)):
        """What happened, newest first, in words."""
        named, cfgs, out = titles(), {c["id"]: c for c in poller.channels}, []
        for event in reversed(log.events(limit=2000)):
            if event["source"].partition(".")[0] not in named:
                continue
            line = story(event, named, unit_of, cfgs)
            if line is None or group and line["group"] != group or channel and line["channel"] != channel:
                continue
            out.append(line)
            if len(out) >= limit:
                break
        return {"events": out}

    # The supply -----------------------------------------------------------------------------------

    @api.get("/api/desk")
    def desk_view():
        return {"writes": gate.writes_state(TOOL)["on"], "presets": settings.presets,
                "supplies": [desk.view(r.cfg["id"]) for r in list(poller.runs.values()) if getattr(r.driver, "is_supply", False)]}

    @api.get("/api/desk/{cid}/log")
    def desk_log(cid: str):
        run_of(cid)
        return {"runs": desk.log(cid)}

    @api.post("/api/desk/{cid}/timer")
    def desk_timer(cid: str, data: dict = Body(...)):
        try:
            if data.get("timer") is None:
                desk.supply(cid)
                desk.clear_timer(cid)
                return {"ok": True, "timer": None}
            return {"ok": True, "timer": desk.set_timer(cid, data["timer"])}
        except gate.WritesOff as err:
            raise HTTPException(403, "Writes are off, so the timer could not switch it off. Turn on Allow Writes for this tool first.") from err
        except (SettingsError, ActionError) as err:
            raise HTTPException(400, str(err)) from err

    # Inrush -----------------------------------------------------------------------------------------

    def said(job: dict, cfg: dict) -> dict:
        out = {k: v for k, v in job.items() if k != "error"}
        if job.get("error"):
            out["says"] = plain(cfg, job["error"])
        if job.get("until"):
            out["left"] = max(0.0, job["until"] - time.time())
        return out

    @api.get("/api/inrush/{cid}")
    def inrush_state(cid: str):
        return said(inrush.get(cid), run_of(cid).cfg)

    @api.post("/api/inrush/{cid}")
    def inrush_arm(cid: str, data: dict = Body(default={})):
        run = run_of(cid)
        if data.get("stop"):
            inrush.stop(cid)
            return {"ok": True}
        if not getattr(run.driver, "burst", None):
            raise HTTPException(400, "This source cannot be read fast enough. Catching inrush needs a current sensor on the I2C pins.")
        return said(inrush.arm(cid), run.cfg)

    return api
