"""Live logs, and devices that answer only over an encrypted connection."""
import asyncio

import pytest

from smart_devices import feeds, pretend
from smart_devices.asks import Ask
from smart_devices.kinds import DRIVERS
from smart_devices.wire import NeedsPassword

from conftest import run


async def lines(b, t, enough=3):
    log = b.tool.feeds.open(t)
    for _ in range(300):
        got = log.after(0)
        if len(got) >= enough:
            return log, got
        await asyncio.sleep(0.01)
    raise AssertionError(log.says or "nothing came")


def test_each_log_that_can_be_read(bench, allow, monkeypatch):
    monkeypatch.setattr(feeds, "QUIET", 0.3)

    async def go():
        node = pretend.Esphome("192.0.2.23", "020000000004", title="Node", entities=[pretend.entity("sensor/Heat", "20", 20.0, "\u00b0C"), pretend.entity("switch/Relay", "OFF", False)], moves={"sensor/Heat": (20, 2)})
        b = bench(pretend.Tasmota("192.0.2.20", "020000000001"), pretend.Shelly2("192.0.2.21", "020000000002", log=True), pretend.Shelly1("192.0.2.22", "020000000003"), node)
        await b.find()
        log, got = await lines(b, b.at("192.0.2.20"))
        assert "WIF: Connecting" in " ".join(x["text"] for x in got) and [x["n"] for x in got] == list(range(1, len(got) + 1))
        _, got = await lines(b, b.at("192.0.2.21"))
        assert got[0]["level"] == "info" and "\n" not in got[0]["text"]
        old = b.at("192.0.2.22")
        await b.door.change(old, DRIVERS["shelly1"].log_on(True))
        await b.house.look(old, deep=True)
        assert old.view["log"] == "live"
        first, got = await lines(b, old)
        await asyncio.sleep(0.1)
        assert len(first.after(0)) == len(got) == 12            # the same file again is not new
        t = b.at("192.0.2.23")
        _, got = await lines(b, t)
        assert "\x1b" not in got[0]["text"] and {x["level"] for x in got} <= {"debug", "warn"}
        assert t.feed and t.feed.entities                       # its page now reads the stream
        asked = len(b.world.asked)
        await b.house.look(t)
        assert len(b.world.asked) == asked and not t.error
        await asyncio.sleep(0.8)
        assert all(x.task.done() for x in b.tool.feeds.logs.values()) and t.feed is None      # nobody reads it any more
    run(go())


def test_a_shelly_that_wants_encryption(bench):
    """It is asked again where it points to, and a password given for the plain address stays behind."""
    async def go():
        d = pretend.Shelly2("192.0.2.20", "020000000001", name="Lamp", password="right-one")
        b = bench(d)
        await b.find()
        t = b.at("192.0.2.20")
        b.tool.vault.set(f"{t.key}:web", t.at.origin, "right-one")
        await b.house.look(t, deep=True)
        assert t.view["name"] == "Lamp" and t.at.origin == "http://192.0.2.20:80"
        d.tls_only = True
        await b.house.look(t, deep=True)
        assert t.at.origin == "https://192.0.2.20:443" and t.locked and t.at.page == "https://192.0.2.20/"
        b.tool.vault.move(f"{t.key}:web", t.at.origin)
        await b.house.look(t, deep=True)
        assert not t.locked and not t.error
        with pytest.raises(NeedsPassword):
            t.wrong = True
            await b.door.read(t, Ask("shelly2", "/rpc/Shelly.GetStatus"))
    run(go())
