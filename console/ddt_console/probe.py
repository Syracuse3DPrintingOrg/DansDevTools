"""Background checks: is each device answering, what runs on each Pi, and do
the running tools pass their health checks."""

from __future__ import annotations

import logging
import shlex
import socket
import threading
import time
from datetime import UTC, datetime

import httpx

from ddtlib import flight

from . import jobs, store
from .config import get_settings
from .db import now, session

log = logging.getLogger(__name__)


def reachable(address: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


def _age(stamp: str | None) -> float:
    if not stamp:
        return float("inf")
    then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


def on_device(d: dict, tools: list[dict]) -> list[str]:
    """Which of these tools answer their health check when asked on the device itself."""
    script = "\n".join(
        f"curl -fsS -m 3 {shlex.quote(flight.health_url(t))} 2>/dev/null | head -c 4000 | "
        f"grep -qF -- {shlex.quote(t['health_says'])} && echo up={t['name']} || true" for t in tools)
    said = {line[3:] for line in jobs.host_for(d).run(script, timeout=30).splitlines() if line.startswith("up=")}
    return [t["name"] for t in tools if t["name"] in said]


def check_health(d: dict, tools: list[dict]) -> None:
    facts = d["facts"] or {}
    results: dict[str, tuple[int, str, int]] = {}
    refused: list[dict] = []
    for t in tools:
        if t["kind"] != "pi":
            continue
        state = flight.tool_state(t, {"units": facts.get("units", {}), "installed": facts.get("installed", {})})
        if state not in ("running", "partial"):
            continue
        url = flight.health_url(t, d["address"])
        try:
            res = httpx.get(url, timeout=4)
            ok = res.status_code == 200 and (not t["health_says"] or t["health_says"] in res.text)
            detail = f"HTTP {res.status_code}"
        except httpx.HTTPError as err:
            ok, detail = False, type(err).__name__
            if isinstance(err, httpx.ConnectError):
                refused.append(t)
        results[t["name"]] = (int(ok), detail, 0)
    # Some tools listen on the device alone, for its own screen: ask those there.
    if refused:
        try:
            for name in on_device(d, refused):
                results[name] = (1, "Answers on the device only", 1)
        except (flight.FlightError, OSError) as err:
            log.info("on-device check of %s failed: %s", d["slug"], err)
    stamp = now()
    with session() as conn:
        conn.execute("DELETE FROM health WHERE device_id=?", (d["id"],))
        conn.executemany("INSERT INTO health (device_id, tool, ok, detail, local, checked) VALUES (?, ?, ?, ?, ?, ?)",
                         [(d["id"], name, *r, stamp) for name, r in results.items()])


def check_device(d: dict, tools: list[dict], inspect_every: int) -> None:
    online = reachable(d["address"], d["probe_port"])
    stamp = now()
    with session() as conn:
        if online:
            conn.execute("UPDATE devices SET online=1, last_seen=?, last_checked=? WHERE id=?", (stamp, stamp, d["id"]))
        else:
            conn.execute("UPDATE devices SET online=0, last_checked=? WHERE id=?", (stamp, d["id"]))
    if not online or not store.runs_tools(d) or not d["ssh_user"] or d["production"]:
        return
    if _age(d["facts_at"]) >= inspect_every:
        lock = jobs.device_lock(d["id"])
        if lock.acquire(blocking=False):  # a running job refreshes the device itself
            try:
                d["facts"] = jobs.refresh(d, jobs.host_for(d), [t for t in tools if t["kind"] == "pi"])
            except flight.FlightError as err:
                with session() as conn:
                    conn.execute("UPDATE devices SET facts_error=? WHERE id=?", (str(err)[:500], d["id"]))
            finally:
                lock.release()
    check_health(d, tools)


def sweep() -> None:
    settings = get_settings()
    with session() as conn:
        devices = store.devices(conn)
        tools = store.tools(conn)
    for d in devices:
        try:
            check_device(d, tools, settings.inspect_every)
        except Exception:  # one bad device must not stop the others
            log.exception("check of %s failed", d["slug"])


def loop(stop: threading.Event) -> None:
    every = get_settings().probe_every
    while not stop.is_set():
        started = time.monotonic()
        sweep()
        stop.wait(max(5.0, every - (time.monotonic() - started)))


def start() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), name="ddt-probe", daemon=True).start()
    return stop

