"""Another DDT device as the other end of a performance test.

The person at that device turns on Be the Other End in its Network Tester, for an hour. It then takes streams from this
device and sends some back, over the tool's own address. It only ever sends to the address that asked, and that asked
over TCP, so nobody can point it at a third one."""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import time

from .streams import Streams

FOR, PORT = 3600, 8820


class PeerError(Exception):
    """What to tell the person."""


class Host:
    """This device as the other end."""

    def __init__(self) -> None:
        self.until, self.streams, self.who = 0.0, Streams(), ""

    def on(self) -> bool:
        return time.time() < self.until

    async def turn(self, on: bool) -> None:
        self.until = time.time() + FOR if on else 0.0
        if not on:
            await self.streams.close()

    async def do(self, who: str, link: int | None, body: dict) -> dict:
        try:
            if not ipaddress.ip_address(who).is_private:
                raise ValueError
        except ValueError:
            raise PeerError("Only a device on a private network may test with this one.") from None
        if not self.on():
            raise PeerError("The other device is not set to be the other end. Turn it on there, on its Performance page.")
        self.who, op = who, body.get("op")
        if op == "hello":
            return {"ok": True, "link": link}
        if op == "start":
            o = {k: body.get(k) for k in ("frame", "port", "stream", "pps", "seconds", "tos")}
            if any(v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1e8) for v in o.values()) or not isinstance(o["frame"], int) or not 64 <= o["frame"] <= 9018:
                raise PeerError("The other end did not understand.")
            if body.get("way") == "rx":
                return await self.streams.start("rx", {"frame": o["frame"]})
            if not isinstance(o["port"], int) or not 1024 <= o["port"] <= 65535 or None in o.values() or o["seconds"] > 86400:
                raise PeerError("The other end did not understand.")
            return await self.streams.start("tx", {**{k: int(v) if k != "pps" else v for k, v in o.items()}, "to": who})
        if op == "state":
            return self.streams.state(body.get("id"))
        if op == "stop":
            return await self.streams.stop(body.get("id"))
        raise PeerError("The other end did not understand.")


class Local:
    """This device's own port as an end, with the interface of a test port."""

    def __init__(self, streams: Streams, counters) -> None:
        self.streams, self.counters = streams, counters

    async def do(self, what: str, **o) -> dict:
        if what == "stream":
            return await self.streams.start(o.pop("way"), o)
        if what == "stream_state":
            return self.streams.state(o["id"])
        if what == "stream_stop":
            return await self.streams.stop(o["id"])
        return {"counters": self.counters()}


class Far:
    """The other device, with the same interface."""

    def __init__(self, host: str, port: int = PORT) -> None:
        self.host, self.port = host, port

    def _ask(self, body: dict) -> dict:
        c = http.client.HTTPConnection(self.host, self.port, timeout=12)
        try:
            c.request("POST", "/api/peer", json.dumps(body), {"content-type": "application/json"})
            r = c.getresponse()
            got = json.loads(r.read(200_000))
        except (OSError, ValueError, http.client.HTTPException):
            raise PeerError(f"No Network Tester answers at {self.host}.") from None
        finally:
            c.close()
        if r.status != 200 or not isinstance(got, dict):
            raise PeerError(str(got.get("detail") if isinstance(got, dict) else "")[:200] or "The other end refused.")
        return got

    async def hello(self) -> dict:
        return await asyncio.to_thread(self._ask, {"op": "hello"})

    async def do(self, what: str, **o) -> dict:
        if what == "stream":
            o.pop("to", None)
            return await asyncio.to_thread(self._ask, {"op": "start", **o})
        if what in ("stream_state", "stream_stop"):
            return await asyncio.to_thread(self._ask, {"op": what[7:], "id": o["id"]})
        return {"counters": {}}
