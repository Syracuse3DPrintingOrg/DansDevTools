"""Senders and receivers of test frames (flood.py), started, followed and ended. Used by the worker on a test port and,
as the other end of somebody else's test, by the tool itself."""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MOST = 8


class Streams:
    def __init__(self) -> None:
        self.running: dict[int, dict] = {}
        self.count = itertools.count(1)

    async def start(self, way: str, options: dict) -> dict:
        if len([r for r in self.running.values() if not r["last"].get("done")]) >= MOST:
            raise RuntimeError("Too many test streams are running.")
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "network_tester.flood", way, json.dumps(options), cwd=HERE, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1", **{k: v for k, v in os.environ.items() if k == "PYTHONPATH"}})
        ident = next(self.count)
        one = self.running[ident] = {"proc": proc, "way": way, "last": {}}
        if way == "rx":
            line = await asyncio.wait_for(proc.stdout.readline(), 10)
            if not line:
                self.running.pop(ident)
                raise RuntimeError("The receiver did not start.")
            one["last"] = json.loads(line)
        one["task"] = asyncio.get_running_loop().create_task(self._follow(one))
        return {"id": ident, **one["last"]}

    @staticmethod
    async def _follow(one: dict) -> None:
        while line := await one["proc"].stdout.readline():
            try:
                one["last"] = {**one["last"], **json.loads(line)}
            except ValueError:
                continue
        await one["proc"].wait()
        if not one["last"].get("done"):
            one["last"] = {**one["last"], "done": True, "fault": "The test stream ended by itself."}

    def state(self, ident: int) -> dict:
        one = self.running.get(ident)
        return dict(one["last"]) if one else {"done": True, "gone": True}

    async def stop(self, ident: int) -> dict:
        """End it, and what it came to."""
        one = self.running.pop(ident, None)
        if not one:
            return {"done": True, "gone": True}
        try:
            one["proc"].stdin.close()
            await asyncio.wait_for(one["task"], 6)
        except (asyncio.TimeoutError, OSError):
            one["proc"].kill()
        return dict(one["last"])

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(i) for i in list(self.running)), return_exceptions=True)
