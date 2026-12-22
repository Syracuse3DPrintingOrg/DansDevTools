"""The test ports, as the tool sees them: USB adapters that were set aside, each with a program of its own on it."""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import socket
import time

HELPER = os.environ.get("NETWORK_HELPER", "/run/ddt-network/helper.sock")
NO_HELPER = "Test ports need the tool's helper, which does not answer. Install the tool again from the DDT console."
# What is known of the chips in USB adapters: how fast, and what to expect. By the driver's name.
DRIVERS = {"r8152": "Realtek", "ax88179_178a": "ASIX", "asix": "ASIX 100 Mb/s", "aqc111": "Aquantia", "cdc_ncm": "Standard (NCM)", "cdc_ether": "Standard (ECM)", "lan78xx": "Microchip", "smsc95xx": "Microchip 100 Mb/s"}


class LabError(Exception):
    """What to tell the person."""


async def helper(ask: dict) -> tuple[dict, int | None]:
    def talk():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(20)
            s.connect(HELPER)
            s.sendall(json.dumps(ask).encode())
            raw, fds, _, _ = socket.recv_fds(s, 65536, 1)
            return json.loads(raw), fds[0] if fds else None
    try:
        out, fd = await asyncio.to_thread(talk)
    except (OSError, ValueError):
        raise LabError(NO_HELPER) from None
    if "refused" in out:
        raise LabError(str(out["refused"]))
    return out, fd


class TestPort:
    """One adapter, or two joined to one wire."""

    def __init__(self, names: list[str]) -> None:
        self.names, self.since = names, time.time()
        self.waiting: dict[int, asyncio.Future] = {}
        self.count = itertools.count(1)
        self.writer: asyncio.StreamWriter | None = None
        self.task: asyncio.Task | None = None
        self.gone = False

    ident = property(lambda self: "+".join(self.names))

    async def open(self, fd: int) -> None:
        reader, self.writer = await asyncio.open_connection(sock=socket.socket(fileno=fd), limit=1 << 22)
        self.task = asyncio.get_running_loop().create_task(self._read(reader))

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while raw := await reader.readline():
                got = json.loads(raw)
                f = self.waiting.pop(got.get("n"), None)
                if f and not f.done():
                    f.set_exception(LabError(str(got["wrong"]))) if "wrong" in got else f.set_result(got.get("ok"))
        except (OSError, ValueError, ConnectionError):
            pass
        self.gone = True
        for f in self.waiting.values():
            if not f.done():
                f.set_exception(LabError("The test port is gone: the adapter was unplugged."))

    async def do(self, what: str, timeout: float = 15, **more) -> dict:
        if self.gone:
            raise LabError("The test port is gone: the adapter was unplugged.")
        n = next(self.count)
        f = self.waiting[n] = asyncio.get_running_loop().create_future()
        self.writer.write(json.dumps({"n": n, "do": what, **more}).encode() + b"\n")
        try:
            return await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            raise LabError("The test port does not answer.") from None
        finally:
            self.waiting.pop(n, None)

    def close(self) -> None:
        if self.writer:
            self.writer.close()                             # the program inside ends, and the port comes back
        self.gone = True


class Lab:
    def __init__(self) -> None:
        self.ports: dict[str, TestPort] = {}
        self.lock = asyncio.Lock()

    def tidy(self) -> None:
        for k in [k for k, p in self.ports.items() if p.gone]:
            self.ports.pop(k).close()

    async def look(self) -> dict:
        self.tidy()
        try:
            got, _ = await helper({"do": "look"})
            why = ""
        except LabError as err:
            got, why = {"ports": []}, str(err)
        for p in got["ports"]:
            p["chip"] = DRIVERS.get(p["driver"], p["driver"])
            p["title"] = " ".join(x for x in (p["maker"], p["product"]) if x) or "USB network adapter"
            p["limit"] = "" if p["bus_speed"] >= 5000 else f"It is in a USB 2 socket, or is a USB 2 adapter: about {300 if p['bus_speed'] == 480 else 9} Mb/s is the most it can carry."
        held = []
        for t in list(self.ports.values()):
            try:
                held.append({"id": t.ident, "names": t.names, "since": t.since, **await t.do("state", 5)})
            except LabError:
                continue
        return {"adapters": got["ports"], "held": held, "why": why}

    async def take(self, names: list[str]) -> TestPort:
        async with self.lock:
            self.tidy()
            t = TestPort(names)
            if t.ident in self.ports:
                return self.ports[t.ident]
            _, fd = await helper({"do": "take", "ports": names})
            if fd is None:
                raise LabError(NO_HELPER)
            await t.open(fd)
            self.ports[t.ident] = t
        try:
            await t.do("state", 12)
        except LabError:
            self.give(t.ident)
            raise LabError("The test port did not start. Unplug the adapter, plug it in again, and try once more.") from None
        return t

    def get(self, ident) -> TestPort:
        self.tidy()
        t = self.ports.get(ident) if isinstance(ident, str) else None
        if not t:
            raise LabError("That test port is not set aside any more.")
        return t

    def give(self, ident: str) -> None:
        t = self.ports.pop(ident, None)
        if t:
            t.close()

    def close(self) -> None:
        for k in list(self.ports):
            self.give(k)
