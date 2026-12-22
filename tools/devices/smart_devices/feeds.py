"""A device's log as it goes, while somebody reads it, and an ESPHome device's stream while its page is open."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import deque

from .asks import Ask
from .door import NotARead
from .kinds import Feed
from .wire import NeedsPassword, Trouble

ANSI = re.compile(r"\x1b\[[0-9;]*m")
KEEP, QUIET = 600, 20.0
ESPHOME = {"E": "error", "W": "warn", "I": "info", "C": "info", "D": "debug", "V": "debug"}


class Log:
    """The lines of one device, numbered, and the task that fetches them."""

    def __init__(self, house, t) -> None:
        self.house, self.t = house, t
        self.lines: deque = deque(maxlen=KEEP)
        self.n, self.wanted, self.says = 0, time.monotonic(), ""
        self.task = asyncio.get_running_loop().create_task(self._run())

    def add(self, text: str, level: str = "info", at: float | None = None) -> None:
        text = "".join(c for c in ANSI.sub("", text) if c.isprintable() or c == "\t").rstrip()
        if text:
            self.n += 1
            self.lines.append({"n": self.n, "t": round(at or time.time(), 2), "level": level, "text": text[:600]})

    def after(self, n: int) -> list[dict]:
        self.wanted = time.monotonic()
        return [x for x in self.lines if x["n"] > n][-300:]

    async def _run(self) -> None:
        run = {"esphome": self._esphome, "shelly2": self._shelly2, "shelly1": self._shelly1, "tasmota": self._tasmota}[self.t.kind]
        wait = 1.0
        try:
            while time.monotonic() - self.wanted < QUIET:
                try:
                    await run()
                except NeedsPassword as err:
                    self.says = str(err)
                    return
                except Trouble as err:
                    self.says = f"{err} Trying again."
                await asyncio.sleep(wait * self.house.pace / 3)
                wait = min(wait * 2, 15.0)
        except NotARead:
            raise
        finally:
            self.t.feed = None

    async def _pump(self, stream, took) -> None:
        """Hands on what a stream says until nobody wants it any more."""
        try:
            while time.monotonic() - self.wanted < QUIET:
                task = asyncio.ensure_future(anext(stream))
                while not task.done():
                    await asyncio.wait({task}, timeout=2.0)
                    if time.monotonic() - self.wanted > QUIET and not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                        return
                try:
                    kind, data = task.result()
                except StopAsyncIteration:
                    return
                self.says = ""
                took(kind, data)
        finally:
            await stream.aclose()

    async def _esphome(self) -> None:
        feed = Feed()

        def took(kind: str, data: str) -> None:
            feed.take(kind, data)
            if feed.entities:
                self.t.feed = feed              # from here on the page reads this, and asks nothing more
            if kind == "log":
                feed.lines.clear()
                for line in data.split("\n"):
                    m = re.match(r"\s*\[(?:[\d:.]+\]\[)?([EWICDV])\]", ANSI.sub("", line))
                    self.add(line, ESPHOME.get(m.group(1), "info") if m else "info")
        try:
            await self._pump(self.house.door.listen(self.t, Ask("esphome", "/events")), took)
        finally:
            self.t.feed = None

    async def _shelly2(self) -> None:
        def took(_kind: str, data: str) -> None:
            try:
                d = json.loads(data)
                self.add(str(d["data"]), {0: "error", 1: "warn", 2: "info"}.get(d.get("level"), "debug"), float(d["ts"]) if isinstance(d.get("ts"), (int, float)) else None)
            except (ValueError, KeyError, TypeError):
                self.add(data)
        await self._pump(self.house.door.listen(self.t, Ask("shelly2", "/debug/log")), took)

    async def _tasmota(self) -> None:
        at = "0"
        while time.monotonic() - self.wanted < QUIET:
            got = (await self.house.door.read(self.t, Ask("tasmota", "/cs", (("c2", at),)))).text()
            parts = got.split("}1", 2)
            if len(parts) == 3 and re.fullmatch(r"\d{1,9}", parts[0].strip()):
                at = parts[0].strip()
                for line in parts[2].removesuffix("}1").split("\n"):
                    self.add(line, "error" if "ERR" in line[13:24] else "info")
                self.says = ""
            await asyncio.sleep(1.5 * self.house.pace / 3)

    async def _shelly1(self) -> None:
        last = ""
        while time.monotonic() - self.wanted < QUIET:
            got = await self.house.door.read(self.t, Ask("shelly1", "/debug/log", timeout=8.0))
            if got.status != 200:
                raise Trouble("Its log is off.")
            lines = [x for x in got.text().split("\n") if x.strip()][-200:]
            fresh = lines[len(lines) - 1 - lines[::-1].index(last) + 1:] if last in lines else lines
            for line in fresh:
                self.add(line)
            last, self.says = lines[-1] if lines else last, ""
            await asyncio.sleep(5.0 * self.house.pace / 3)


class Feeds:
    def __init__(self, house) -> None:
        self.house, self.logs = house, {}

    def open(self, t) -> Log:
        log = self.logs.get(t.key)
        if log is None or log.task.done() or log.t is not t:
            for key in [k for k, v in self.logs.items() if v.task.done()]:
                del self.logs[key]
            log = self.logs[t.key] = Log(self.house, t)
        log.wanted = time.monotonic()
        return log

    async def close(self) -> None:
        for log in self.logs.values():
            log.task.cancel()
        await asyncio.gather(*(x.task for x in self.logs.values()), return_exceptions=True)
