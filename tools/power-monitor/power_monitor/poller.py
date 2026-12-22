"""Polls every channel on its own schedule and logs what it reads.

The poller runs an asyncio loop in a thread of its own. Each channel is a task
on it: blocking drivers read in a worker thread, Modbus drivers on the loop
itself (so one pymodbus client can serve every device on a bus). A failing
channel backs off (its interval, then 2, 4, 8 s up to a minute) and shows its
last error; it never stops the others or the page.

A task is never cancelled in the middle of a request: stopping sets an event
the task checks between reads, and the poller waits for it to finish.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import threading
import time
from pathlib import Path

from benchkit.store import Log

from . import drivers
from .channels import ChannelStore, write_json
from .drivers.mqtt import Waiting

log = logging.getLogger("power_monitor")
SERIES = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}\.[a-z0-9][a-z0-9_-]{0,60}$")


class Alarms:
    """Low and high limits per series, saved in alarms.json. A crossing is logged once, and so is the return.

    `for` (seconds) waits before it raises. An alarm goes once the reading is
    2 percent inside its limit, or has been inside it for half a minute: a load
    that sits right on the limit is one alarm, not one a second.
    """

    MARGIN = 0.02
    INSIDE = 30.0

    def __init__(self, path: Path) -> None:
        self.path = path
        self.limits: dict[str, dict] = {}
        self.active: dict[str, dict] = {}
        self.pending: dict[str, float] = {}      # over its limit, but not for long enough yet
        self.inside: dict[str, float] = {}       # back inside, but only just
        self.lock = threading.Lock()
        try:
            import json
            raw = json.loads(path.read_text()[:500_000])
            self.limits = self.check(raw.get("alarms", {}))
        except (OSError, ValueError, TypeError, AttributeError):
            self.limits = {}

    @staticmethod
    def check(data) -> dict[str, dict]:
        if not isinstance(data, dict) or len(data) > 200:
            raise ValueError("alarms is an object of series to {min, max}, at most 200")
        out = {}
        for series, item in data.items():
            if not isinstance(series, str) or not SERIES.match(series) or not isinstance(item, dict):
                raise ValueError(f"{series!r} is not a series name")
            limits = {}
            for key in ("min", "max"):
                v = item.get(key)
                if v is None or v == "":
                    continue
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f"{series}: {key} is a number")
                limits[key] = float(v)
            if "min" in limits and "max" in limits and limits["min"] > limits["max"]:
                raise ValueError(f"{series}: the low limit is above the high limit")
            hold = item.get("for")
            if hold is not None and (isinstance(hold, bool) or not isinstance(hold, (int, float)) or not 0 <= hold <= 86400):
                raise ValueError(f"{series}: for is seconds, up to a day")
            if limits:
                out[series] = {**limits, "for": float(hold)} if hold else limits
        return out

    def save(self, data) -> dict:
        limits = self.check(data)
        with self.lock:
            for series, item in limits.items():      # the web page sends min and max only: keep the wait
                if "for" not in (data.get(series) or {}) and self.limits.get(series, {}).get("for"):
                    item["for"] = self.limits[series]["for"]
            self.limits = limits
            self.active = {k: v for k, v in self.active.items() if k in limits}
        write_json(self.path, {"format": "power-monitor-alarms/1", "alarms": limits})
        return limits

    def drop(self, wanted: set[str]) -> None:
        """Forget what is in alarm on channels that were removed or paused: nothing would ever clear it."""
        with self.lock:
            for each in (self.active, self.pending, self.inside):
                for series in [s for s in each if s.partition(".")[0] not in wanted]:
                    del each[series]

    def test(self, series: str, value: float, ts: float) -> tuple[str, dict] | None:
        """('alarm' or 'alarm-cleared', details) when the series crosses a limit, else None."""
        with self.lock:
            lim = self.limits.get(series)
            if not lim:
                return None
            if "min" in lim and value < lim["min"]:
                state = {"series": series, "value": value, "limit": lim["min"], "side": "below"}
            elif "max" in lim and value > lim["max"]:
                state = {"series": series, "value": value, "limit": lim["max"], "side": "above"}
            else:
                state = None
            was = self.active.get(series)
            if state:
                self.inside.pop(series, None)
                if was:
                    was.update(state)
                    return None
                if ts - self.pending.setdefault(series, ts) < lim.get("for", 0):
                    return None
                del self.pending[series]
                self.active[series] = {**state, "since": ts}
                return "alarm", state
            self.pending.pop(series, None)
            if was:
                edge = was["limit"]
                back = value - edge if was["side"] == "below" else edge - value
                if back < self.MARGIN * abs(edge) and ts - self.inside.setdefault(series, ts) < self.INSIDE:
                    was["value"] = value
                    return None
                self.inside.pop(series, None)
                del self.active[series]
                return "alarm-cleared", {"series": series, "value": value, "since": was["since"]}
        return None


class Sieve:
    """What is worth logging of gear that is read all the time: a reading that moved, or every ten seconds.

    A tester with nothing plugged in would fill the log with zeros. The reading before a move is written too, at its
    own time, so the line stays flat up to where it moved and does not slope there from ten seconds back.
    """

    EVERY = 9.5             # under the ten seconds history.gaps() takes for a stretch nobody read
    MOVED = 0.002

    def __init__(self) -> None:
        self.kept: dict[str, tuple[float, float]] = {}
        self.held: dict[str, tuple[float, float]] = {}

    def rows(self, now: float, series: str, value: float, grain: float = 0.0) -> list[tuple]:
        """grain: a change that is only the last digit's noise. An idle tester's current flickers between 0 and 0.1 mA."""
        was = self.kept.get(series)
        if was and now - was[0] < self.EVERY and abs(value - was[1]) <= max(grain, self.MOVED * max(abs(was[1]), abs(value))):
            self.held[series] = (now, value)
            return []
        out = []
        held = self.held.pop(series, None)
        if held and was and now - was[0] < self.EVERY:
            out.append((held[0], series, held[1]))
        self.kept[series] = (now, value)
        return [*out, (now, series, value)]


class Run:
    """One channel's task and what it last saw."""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.driver = None
        self.task: asyncio.Task | None = None
        self.stop: asyncio.Event | None = None
        self.status = "waiting" if cfg["enabled"] else "disabled"
        self.reading: dict = {"values": {}, "faults": [], "info": {}}
        self.error = ""
        self.updated: float | None = None
        self.tried: float | None = None
        self.failures = 0
        self.next_try: float | None = None
        self.faults: set[str] = set()
        self.main = ""                              # the reading its card shows, set by live.py
        self.sieve: Sieve | None = None             # for gear that is read all the time
        self.halt: threading.Event | None = None    # ends an inrush capture that is waiting
        self.lock = asyncio.Lock()  # one read at a time, whether from the schedule or Read now

    def public(self) -> dict:
        return {"id": self.cfg["id"], "title": self.cfg["title"], "type": self.cfg["type"],
                "status": self.status, "error": self.error, "updated": self.updated, "tried": self.tried,
                "next_try": self.next_try, "failures": self.failures, "values": self.reading["values"],
                "faults": self.reading["faults"], "info": self.reading["info"], "config": self.cfg,
                "supply": bool(getattr(self.driver, "is_supply", False))}


class Poller:
    def __init__(self, log_: Log, state_dir: Path, maps: dict, ctx: drivers.Context | None = None) -> None:
        self.log = log_
        self.maps = maps
        self.ctx = ctx or drivers.Context(maps)
        self.store = ChannelStore(state_dir / "channels.json")
        self.alarms = Alarms(state_dir / "alarms.json")
        self.channels: list[dict] = self.store.load(maps)
        self.runs: dict[str, Run] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._tasks_on = False
        self.busy = lambda cid: ""      # why a source may not be changed now, or nothing (a battery test on it)
        self.listeners: list = []       # called with (run, time, answered) after each read, in a worker thread

    # The loop thread ----------------------------------------------------------

    def start(self) -> None:
        if self.thread:
            return
        self.thread = threading.Thread(target=self._main, name="power-monitor-poller", daemon=True)
        self.thread.start()
        self._ready.wait(5)
        self.call(self._apply(self.channels, start_tasks=True))

    def ensure_loop(self) -> None:
        """Start the loop without starting any channel tasks (tests poll by hand)."""
        if self.thread:
            return
        self.thread = threading.Thread(target=self._main, name="power-monitor-poller", daemon=True)
        self.thread.start()
        self._ready.wait(5)
        self.call(self._apply(self.channels, start_tasks=False))

    def _main(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self._ready.set()
        self.loop.run_forever()

    def call(self, coro, timeout: float = 20.0):
        """Run a coroutine on the poller's loop from any other thread and wait for its result."""
        if self.loop is None:
            raise RuntimeError("the poller is not running")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def stop(self) -> None:
        if not self.loop:
            return
        try:
            self.call(self._shutdown(), timeout=10)
        except Exception:  # noqa: BLE001 - shutting down regardless
            log.exception("poller shutdown")
        self.loop.call_soon_threadsafe(self.loop.stop)
        if self.thread:
            self.thread.join(5)
        self.thread = None
        self.loop = None

    async def _shutdown(self) -> None:
        for run in list(self.runs.values()):
            await self._stop_run(run)
        for bus in self.ctx.prune([]):
            await bus.close()

    # Channels -------------------------------------------------------------------

    def public(self) -> list[dict]:
        return [run.public() for run in list(self.runs.values())]

    def run(self, cid: str) -> Run | None:
        return self.runs.get(cid)

    def save_channels(self, channels: list[dict]) -> None:
        """Replace the channel list (already checked) and restart what changed. Raises ContextError for one that is busy."""
        new = {c["id"]: c for c in channels}
        for cid, run in list(self.runs.items()):
            if new.get(cid) != run.cfg and (why := self.busy(cid)):
                raise drivers.ContextError(why)
        self.store.save(channels)
        self.channels = channels
        if self.loop:
            self.call(self._apply(channels, start_tasks=self.started))

    @property
    def started(self) -> bool:
        return self._tasks_on

    async def _apply(self, channels: list[dict], start_tasks: bool) -> None:
        self._tasks_on = start_tasks
        wanted = {c["id"]: c for c in channels}
        self.alarms.drop({c["id"] for c in channels if c["enabled"]})
        for cid, run in list(self.runs.items()):
            if cid not in wanted or wanted[cid] != run.cfg:
                await self._stop_run(run)
                del self.runs[cid]
        for bus in self.ctx.prune([c for c in channels if c["enabled"]]):
            await bus.close()
        for cid, cfg in wanted.items():
            if cid in self.runs:
                continue
            run = Run(cfg)
            self.runs[cid] = run
            if not cfg["enabled"]:
                continue
            try:
                run.driver = drivers.make(cfg, self.ctx)
            except Exception as err:  # noqa: BLE001 - a bad channel is shown, never fatal
                run.status, run.error = "error", str(err)
                continue
            run.sieve = Sieve() if getattr(run.driver, "thins", False) else None
            if start_tasks:
                run.stop = asyncio.Event()
                run.task = asyncio.create_task(self._loop(run), name=f"channel-{cid}")
        self.runs = {cid: self.runs[cid] for cid in wanted}      # a changed one keeps its place on the page

    async def _stop_run(self, run: Run) -> None:
        if run.halt:
            run.halt.set()
        if run.task:
            run.stop.set()
            try:
                await asyncio.wait_for(asyncio.shield(run.task), 8.0)
            except asyncio.TimeoutError:
                run.task.cancel()  # only after the current request had its chance to finish
            except Exception:  # noqa: BLE001
                pass
            run.task = None
        if run.driver is not None:
            try:
                if getattr(run.driver, "blocking", True):
                    await asyncio.to_thread(run.driver.close_sync)
                else:
                    await run.driver.close()
            except Exception:  # noqa: BLE001
                pass

    async def _loop(self, run: Run) -> None:
        while not run.stop.is_set():
            await self.poll(run)
            delay = run.cfg["interval"]
            if run.status == "error":
                # Gear in a USB port is looked for in /sys, which costs nothing: it is found soon after it is plugged in.
                delay = min(max(delay, 2.0 ** min(run.failures - 1, 6)), max(delay, getattr(run.driver, "retry", 60.0)), 60.0)
            run.next_try = time.time() + delay
            try:
                await asyncio.wait_for(run.stop.wait(), delay)
            except asyncio.TimeoutError:
                pass

    async def poll(self, run: Run) -> dict:
        """Read a channel once, log its values, and check alarms. Never raises."""
        async with run.lock:
            return await self._poll(run)

    async def _poll(self, run: Run) -> dict:
        now = time.time()
        run.tried = now
        try:
            if run.driver is None:
                raise RuntimeError(run.error or "The channel has no driver")
            if getattr(run.driver, "blocking", True):
                rd = await asyncio.to_thread(run.driver.read_sync)
            else:
                rd = await run.driver.read()
        except Waiting as err:
            run.status, run.error = "waiting", str(err)
            return run.public()
        except Exception as err:  # noqa: BLE001 - every failure is the channel's error, shown on the page
            run.failures += 1
            text = str(err) or type(err).__name__
            if run.status != "error" or run.error != text:
                await asyncio.to_thread(self.log.add_event, run.cfg["id"], "error", {"error": text})
            run.status, run.error = "error", text
            await asyncio.to_thread(self._tell, run, now, False)
            return run.public()
        if run.status == "error":
            await asyncio.to_thread(self.log.add_event, run.cfg["id"], "recovered", {"after": run.failures})
        run.failures = 0
        run.status, run.error = "ok", ""
        run.updated = now
        run.reading = rd.public()
        rows, events = [], []
        for key, item in rd.values.items():
            if item["value"] is None:
                continue
            series = f"{run.cfg['id']}.{key}"
            if item.get("keep", True):
                rows += run.sieve.rows(now, series, item["value"], run.driver.grain.get(item["unit"], 0.0)) if run.sieve else [(now, series, item["value"])]
            crossed = self.alarms.test(series, item["value"], now)
            if crossed:
                events.append((series, crossed[0], crossed[1]))
        faults = set(rd.faults)
        for f in faults - run.faults:
            events.append((run.cfg["id"], "fault", {"fault": f}))
        for f in run.faults - faults:
            events.append((run.cfg["id"], "fault-cleared", {"fault": f}))
        run.faults = faults

        def record() -> None:
            self.log.add_samples(rows)
            for source, kind, data in events:
                self.log.add_event(source, kind, data, now)
            self._tell(run, now, True)

        await asyncio.to_thread(record)
        return run.public()

    def _tell(self, run: Run, now: float, answered: bool) -> None:
        for listener in self.listeners:
            try:
                listener(run, now, answered)
            except Exception:  # noqa: BLE001 - what follows a reading must never stop the readings
                log.exception("after reading %s", run.cfg["id"])

    def poll_now(self, cid: str) -> dict:
        """Poll one channel from another thread (the page's Read now, and tests)."""
        run = self.runs[cid]
        return self.call(self.poll(run))

    # Trying a source, and catching inrush --------------------------------------------

    def probe(self, cfg: dict, replaces: str = "", wait: float = 8.0) -> dict:
        """Read a source once without adding it. {"values", "faults", "info", "supply"}. Raises what the driver raises.

        replaces: the channel being edited, which lets go of its port for the moment.
        """
        return self.call(self._probe(cfg, self.runs.get(replaces), wait), timeout=wait + 40)

    async def _probe(self, cfg: dict, old: Run | None, wait: float) -> dict:
        if old is None:
            return await self._read_once(cfg, wait)
        async with old.lock:
            if old.driver is not None and getattr(old.driver, "blocking", True):
                await asyncio.to_thread(old.driver.close_sync)
            return await self._read_once(cfg, wait)

    async def _read_once(self, cfg: dict, wait: float) -> dict:
        driver = drivers.make(cfg, self.ctx)
        blocking = getattr(driver, "blocking", True)
        end = time.monotonic() + wait
        try:
            while True:
                try:
                    rd = await asyncio.to_thread(driver.read_sync) if blocking else await driver.read()
                    return {**rd.public(), "supply": bool(getattr(driver, "is_supply", False))}
                except Waiting:            # MQTT: connected, and waiting for the first message
                    if time.monotonic() > end:
                        raise
                    await asyncio.sleep(0.25)
        finally:
            await (asyncio.to_thread(driver.close_sync) if blocking else driver.close())
            for bus in self.ctx.prune([c for c in self.channels if c["enabled"]]):
                await bus.close()

    def let_go(self, cid: str) -> None:
        """Close a channel's connection. Its next read opens a new one."""
        run = self.runs.get(cid)

        async def go() -> None:
            async with run.lock:
                await asyncio.to_thread(run.driver.close_sync)

        if run is not None and run.driver is not None and getattr(run.driver, "blocking", True):
            self.call(go())

    def burst(self, cid: str, seconds: float, wait: float, on_wait=None) -> dict:
        """Read a channel as fast as it goes once its current steps up. Its ordinary readings pause meanwhile."""
        run = self.runs[cid]
        run.halt = threading.Event()

        async def go() -> dict:
            async with run.lock:
                return await asyncio.to_thread(run.driver.burst, seconds, run.halt, wait, on_wait)

        try:
            return self.call(go(), timeout=wait + seconds + 15)
        finally:
            run.halt = None
