"""Run deploys, flashes and refreshes in the background, one at a time per device, devices side by side.

Every job writes its log to the jobs table as it goes, so the job page can
follow it. Production devices are refused here, whatever the page offered.
"""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from ddtlib import built_in, flight, station

from . import ota, store
from .config import get_settings
from .db import now, session

log = logging.getLogger(__name__)
# One worker for each device: its jobs run in the order they were asked for, and never hold up another device's.
_pools: dict[int, ThreadPoolExecutor] = {}
_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()

PI_ACTIONS = {"install", "stage", "update", "start", "stop", "restart", "remove", "inspect", "allow-writes", "deny-writes"}
WRITES_ACTIONS = {"allow-writes", "deny-writes"}
ESP_ACTIONS = {"flash"}
# Jobs on the device itself, with no tool: what it reads, its interfaces, its screen, a restart.
DEVICE_ACTIONS = {"inspect", "interfaces", "screen", "reboot", "setup", "built-in", "not-built-in"}
# A Pi writing firmware to a board plugged into its USB port.
USB_ACTIONS = {"flash-usb"}


def device_lock(device_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(device_id, threading.Lock())


def pool(device_id: int) -> ThreadPoolExecutor:
    with _locks_guard:
        if device_id not in _pools:
            _pools[device_id] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"ddt-job-{device_id}")
        return _pools[device_id]


def host_for(d: dict) -> flight.Host:
    settings = get_settings()
    if not d["ssh_user"]:
        raise flight.FlightError(f"{d['name']} has no SSH user set")
    key = settings.secret_path(d["ssh_key"])
    if key is None:
        raise flight.FlightError(f"the SSH key {d['ssh_key']} is not in the console's secrets")
    return flight.Host(f"{d['ssh_user']}@{d['address']}", identity=str(key), known_hosts=str(settings.known_hosts),
                       port=d["ssh_port"])


def check_request(conn, action: str, d: dict, t: dict | None, build_id: int | None) -> dict | None:
    """Refuse what must not run. Returns the build to use, if the action needs one."""
    if d["production"]:
        raise store.Invalid(f"{d['name']} is production. The console only watches it.")
    if action in DEVICE_ACTIONS:
        if not store.runs_tools(d):
            raise store.Invalid("The console signs in to a Pi or a server with a login only")
        if action == "interfaces" and d["kind"] != "pi":
            raise store.Invalid("Only a Raspberry Pi has these interfaces")
        return None
    if t is None:
        raise store.Invalid("Pick a tool")
    if action in USB_ACTIONS:
        if not store.runs_tools(d) or t["kind"] != "esp32":
            raise store.Invalid("A Pi or a server flashes ESP32 firmware to a board on its USB port")
    elif action in ESP_ACTIONS:
        if d["kind"] != "esp32" or t["kind"] != "esp32":
            raise store.Invalid("Firmware is flashed to an ESP32 only")
    elif action in PI_ACTIONS:
        if not store.runs_tools(d) or t["kind"] != "pi":
            raise store.Invalid(f"{t['title']} does not run on {d['name']}")
    else:
        raise store.Invalid("Unknown action")
    if action in WRITES_ACTIONS and not t["writes"]:
        raise store.Invalid(f"{t['title']} only reads: it has no writes to turn on")
    if action in ("install", "stage", "update", "flash", "flash-usb"):
        b = store.build(conn, build_id) if build_id else store.latest_build(conn, t["name"])
        if b is None or b["tool"] != t["name"]:
            raise store.Invalid(f"No build of {t['title']} has been published yet")
        if action == "flash" and b["meta"].get("image") == "factory":
            raise store.Invalid("This is a factory image, for a blank board on USB. Over the air a board takes the OTA image (firmware.ota.bin)")
        return b
    return None


def check_params(action: str, params: dict | None) -> dict:
    """What a device job may be given: interfaces as on or off, a screen turn, nothing else."""
    params = params or {}
    if action == "interfaces":
        out = {k: params[k] for k in flight.SWITCHABLE if k in params}
        if not out or any(not isinstance(v, bool) for v in out.values()) or set(params) - set(out):
            raise store.Invalid("Pick the interfaces to turn on or off")
        return out
    if action == "screen":
        if params.get("rotate") not in (0, 90, 180, 270) or set(params) != {"rotate"}:
            raise store.Invalid("The screen turns by 0, 90, 180 or 270 degrees")
        return {"rotate": params["rotate"]}
    if action == "built-in":
        out = {k: params.get(k, "") for k in ("port", "name", "tool")}
        if set(params) - set(out) or any(not isinstance(v, str) for v in out.values()) or not station.PORT.match(out["port"]):
            raise store.Invalid("Pick the serial port the board is on")
        if len(out["name"]) > 60 or not built_in.TOOL.match(out["tool"]):
            raise store.Invalid("A name has at most 60 characters, and the tool is one on this device")
        return out
    if action == "not-built-in":
        if set(params) != {"id"} or not isinstance(params["id"], str) or not built_in.ID.match(params["id"]):
            raise store.Invalid("Pick a board that is marked as built in")
        return {"id": params["id"]}
    if action == "flash-usb":
        port, baud = params.get("port", ""), params.get("baud", 460800)
        if not isinstance(port, str) or not station.PORT.match(port):
            raise store.Invalid("Pick the serial port the board is on")
        if baud not in (115200, 230400, 460800, 921600) or set(params) - {"port", "baud"}:
            raise store.Invalid("Pick a supported speed")
        return {"port": port, "baud": baud}
    if params:
        raise store.Invalid("That action takes no settings")
    return {}


def submit(action: str, d: dict, t: dict | None, build_id: int | None, by: str, params: dict | None = None,
           start: bool = True) -> int:
    """Queue a job. With start=False it waits for the console to start (see resume)."""
    with session() as conn:
        b = check_request(conn, action, d, t, build_id)
        params = check_params(action, params)
        cur = conn.execute("INSERT INTO jobs (action, device_id, device_name, tool, build_id, created, by, params) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (action, d["id"], d["name"], t["name"] if t else "", b["id"] if b else None, now(), by,
                            json.dumps(params) if params else ""))
        job_id = cur.lastrowid
    if start and get_settings().background:
        pool(d["id"]).submit(run, job_id)
    return job_id


def resume() -> None:
    """When the console starts: run what was still waiting, and say of what was running that it was cut off."""
    with session() as conn:
        conn.execute("UPDATE jobs SET state='failed', finished=?, log=log || 'Cut off: the console was restarted. Run it again.' || char(10) "
                     "WHERE state='running'", (now(),))
        waiting = conn.execute("SELECT id, device_id FROM jobs WHERE state='queued' ORDER BY id").fetchall()
        conn.execute("UPDATE jobs SET state='failed', finished=? WHERE state='queued' AND device_id IS NULL", (now(),))
    for row in waiting:
        if row["device_id"] is not None:
            pool(row["device_id"]).submit(run, row["id"])


class JobLog:
    def __init__(self, job_id: int) -> None:
        self.job_id = job_id

    def __call__(self, line: str) -> None:
        with session() as conn:
            conn.execute("UPDATE jobs SET log = log || ? WHERE id=?", (line.rstrip() + "\n", self.job_id))


def run(job_id: int) -> None:
    with session() as conn:
        j = store.job(conn, job_id)
        row = conn.execute("SELECT slug FROM devices WHERE id=?", (j["device_id"],)).fetchone() if j else None
    if not j or not row:
        return
    lock = device_lock(j["device_id"])
    say = JobLog(job_id)
    if not lock.acquire(blocking=False):
        say("Waiting for the device to finish being read")
        lock.acquire()
    try:
        with session() as conn:
            conn.execute("UPDATE jobs SET state='running', started=? WHERE id=?", (now(), job_id))
            d = store.device(conn, row["slug"])
            t = store.tool(conn, j["tool"]) if j["tool"] else None
            b = store.build(conn, j["build_id"]) if j["build_id"] else None
            catalog = store.tools(conn)
        params = json.loads(j["params"]) if j.get("params") else {}
        execute(j["action"], d, t, b, catalog, say, by=j["by"], params=params)
        state = "ok"
    except Exception as err:  # every failure ends up in the job's log
        say(f"Failed: {err}")
        log.info("job %s failed: %s", job_id, err)
        state = "failed"
    finally:
        lock.release()
    with session() as conn:
        conn.execute("UPDATE jobs SET state=?, finished=? WHERE id=?", (state, now(), job_id))


def execute(action: str, d: dict, t: dict | None, b: dict | None, catalog: list[dict], say, by: str = "",
            params: dict | None = None) -> None:
    if d["production"]:
        raise flight.FlightError("production devices are watched, not changed")
    if action in WRITES_ACTIONS and not t["writes"]:
        raise flight.FlightError(f"{t['name']} has no writes to turn on")
    if action == "flash":
        password = get_settings().secret(d["ota_secret"]) if d["ota_secret"] else None
        if d["ota_secret"] and password is None:
            raise flight.FlightError(f"the OTA password {d['ota_secret']} is not in the console's secrets")
        noise = get_settings().secret(d["ota_noise_secret"]) if d["ota_noise_secret"] else None
        say(f"Flashing {t['title']} build {b['id']} ({b['meta'].get('commit')}) to {d['address']}:{d['ota_port']}")
        ota.flash(d["address"], d["ota_port"], password, store.build_path(b), noise_psk=noise, log=say)
        say("Flashed. The board restarts on the new firmware.")
        return

    host = host_for(d)
    pi_tools = [x for x in catalog if x["kind"] == "pi"]
    if action == "inspect":
        refresh(d, host, pi_tools)
        say("Refreshed")
        return
    if action == "flash-usb":
        params = check_params(action, params)
        say(f"Flashing {t['title']} build {b['id']} ({b['meta'].get('commit')}) to the board on {params['port']}")
        flight.flash_usb(host, params["port"], store.build_path(b).read_bytes(), baud=params["baud"], log=say)
        say("Flashed. The board restarts on the new firmware.")
        return
    if action == "setup":
        flight.setup(host, log=say)
        refresh(d, host, pi_tools)
        return
    if action in ("built-in", "not-built-in"):
        params = check_params(action, params)
        if action == "built-in":
            flight.mark_built_in(host, params["port"], params["name"], params["tool"], by or "the console", log=say)
        else:
            flight.unmark_built_in(host, params["id"], log=say)
        refresh(d, host, pi_tools)
        return
    if action in ("interfaces", "screen", "reboot"):
        params = check_params(action, params)
        if action == "interfaces":
            flight.set_interfaces(host, params, log=say)
        elif action == "screen":
            flight.set_screen(host, params["rotate"], log=say)
        else:
            flight.reboot(host, log=say)
            say("The device is restarting. It shows as online again once it answers.")
            return
        refresh(d, host, pi_tools)
        return
    if action in ("install", "update", "start"):
        facts = flight.inspect(host, pi_tools)
        home_screen = any(r.get("home") for name, r in facts["installed"].items() if name != t["name"])
        for other in flight.conflicts(t, pi_tools, shared_screen=home_screen):
            if flight.tool_state(other, facts) in ("running", "partial"):
                shared = ", ".join(sorted(set(t["claims"]) & set(other["claims"])))
                say(f"Stopping {other['title']}, which holds the {shared}")
                flight.stop(host, other, log=say)
    try:
        if action in ("install", "stage", "update"):
            data = store.build_path(b).read_bytes()
            start = action != "stage"
            if action == "update":
                facts = flight.inspect(host, [t])
                start = flight.tool_state(t, facts) in ("running", "partial")
            say(f"Build {b['id']}: {b['meta'].get('repo')} {b['meta'].get('commit')}"
                + (" with uncommitted changes" if b["meta"].get("dirty") else ""))
            flight.install(host, t, data, b["meta"], start=start, log=say)
        elif action == "start":
            flight.start(host, t, log=say)
        elif action == "stop":
            flight.stop(host, t, log=say)
        elif action == "restart":
            flight.stop(host, t, log=say)
            flight.start(host, t, log=say)
        elif action == "remove":
            flight.remove(host, t, log=say)
        elif action in WRITES_ACTIONS:
            flight.set_writes(host, t, action == "allow-writes", by=by or "the console", log=say)
    finally:
        try:
            refresh(d, host, pi_tools)
        except flight.FlightError as err:
            say(f"Could not refresh the device afterwards: {err}")


def refresh(d: dict, host: flight.Host, pi_tools: list[dict]) -> dict:
    facts = flight.inspect(host, pi_tools)
    with session() as conn:
        conn.execute("UPDATE devices SET facts=?, facts_at=?, facts_error=NULL, online=1, last_seen=? WHERE id=?",
                     (json.dumps(facts), now(), now(), d["id"]))
    return facts
