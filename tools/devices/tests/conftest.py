import asyncio

import pytest

from smart_devices import pretend
from smart_devices.app import Tool
from smart_devices.door import Door


@pytest.fixture
def etc(tmp_path, monkeypatch):
    d = tmp_path / "etc"
    d.mkdir()
    monkeypatch.setenv("DDT_ETC", str(d))
    return d


@pytest.fixture
def allow(etc):
    """Turns the writes switch on, as DDT does."""
    (etc / "devices.allow-writes").write_text('{"on": "now", "by": "test"}')


class Bench:
    """A tool on a made-up network, with the real gate."""

    def __init__(self, *devices, state=None) -> None:
        self.world = pretend.World(list(devices), 0.0)
        self.tool = Tool(state, self.world)
        self.tool.demo, self.tool.door.allowed = False, Door(None, None).allowed
        self.house, self.door = self.tool.house, self.tool.door
        self.house.pace, self.tool.work.patience = 0.01, 1.5

    async def find(self):
        self.house.find()
        await self.house.finding

    def at(self, ip):
        return next(t for t in self.house.things.values() if t.ip == ip)

    async def work(self, job):
        await job.task
        return job

    @property
    def changed(self):
        return self.world.changed


@pytest.fixture
def bench(etc, tmp_path):
    made = []

    def make(*devices):
        made.append(Bench(*devices))
        return made[-1]
    yield make


def run(work):
    return asyncio.run(work)
