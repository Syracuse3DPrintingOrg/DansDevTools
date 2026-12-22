"""The one way to a device, and the one place where something that changes a device is let through.

read() and listen() send only what asks.reads() knows to be harmless. change() is the only call that sends
anything else: it needs the writes switch, read again for every single request, and it leaves a line in the
history. Nothing else in this tool has the network (tests/test_door.py).
"""

from __future__ import annotations

import asyncio

from benchkit import gate

from .asks import Ask, reads
from .wire import At, Moved, NeedsPassword, NoAnswer, Reply, Trouble

TOOL = "devices"


class NotARead(RuntimeError):
    """A mistake in this tool: something that may change a device was sent as if it only read."""


class Door:
    def __init__(self, wire, vault, wrote=None, allowed=None) -> None:
        self._wire, self.vault = wire, vault
        self.wrote = wrote or (lambda t, says: None)
        self.allowed = allowed or (lambda: gate.require_writes(TOOL))
        self.busy = asyncio.Semaphore(12)       # requests at once, over every device

    def signed(self, t) -> bool:
        """Whether the device wants a password, and has been given the right one."""
        return t.asks_password and not t.locked

    async def read(self, t, ask: Ask) -> Reply:
        if not reads(ask):
            raise NotARead(f"{ask.kind} {ask.method} {ask.path}")
        return await self._send(t, ask)

    async def change(self, t, ask: Ask, told=None) -> Reply:
        self.allowed()                          # raises gate.WritesOff
        self.wrote(t, ask.says or "changed")
        return await self._send(t, ask, told)

    async def listen(self, t, ask: Ask):
        """What a device goes on saying. Its other requests go on beside it."""
        if not reads(ask):
            raise NotARead(f"{ask.kind} {ask.method} {ask.path}")
        if not t.ip:
            raise NoAnswer("Its address is not known any more. Search for it again.")
        for _ in range(3):
            auth = self._auth(t, ask) if t.asks_password else None
            stream = self._wire.listen(t.at, ask, auth)
            try:
                async for item in stream:
                    yield item
                return
            except Moved as moved:
                self._encrypted(t, moved)
            except NeedsPassword as err:
                self._asked(t, ask, err)
            finally:
                await stream.aclose()
        raise NeedsPassword(True)

    # Signing in --------------------------------------------------------------------------------------

    def _auth(self, t, ask: Ask):
        if t.wrong and ask.kind != "espota":    # it said no to this one: asking again and again locks some devices up
            return None
        return self.vault.get(f"{t.key}:{'ota' if ask.kind == 'espota' else 'web'}", t.at.origin)

    def _asked(self, t, ask: Ask, err: NeedsPassword) -> None:
        """It wants a password: go on when there is one for this address that has not been tried, else say so."""
        t.asks_password = True
        t.wrong = t.wrong or err.wrong
        if t.wrong or not self._auth(t, ask):
            t.locked = True
            raise NeedsPassword(t.wrong, err.server)

    @staticmethod
    def _encrypted(t, moved: Moved) -> None:
        if t.tls:
            raise Trouble("It sends this tool round in circles.")
        t.port, t.tls = moved.port, True        # another origin: a password kept for the plain one stays behind

    async def _send(self, t, ask: Ask, told=None) -> Reply:
        if not t.ip:
            raise NoAnswer("Its address is not known any more. Search for it again.")
        async with t.line, self.busy:           # one request at a time: these are small machines
            for _ in range(3):
                # A device that has not asked for a password is not sent one.
                auth = self._auth(t, ask) if t.asks_password or ask.kind == "espota" else None
                try:
                    got = await self._wire.carry(t.at, ask, auth, told)
                except Moved as moved:
                    self._encrypted(t, moved)
                    continue
                except NeedsPassword as err:
                    if ask.kind == "espota":
                        raise
                    self._asked(t, ask, err)
                    continue
                if ask.kind != "espota" and auth:
                    t.locked = False
                return got
            raise NeedsPassword(True)

    # Finding devices, which asks everyone and changes nothing ------------------------------------------

    def network(self) -> dict:
        return self._wire.network()

    def macs(self) -> dict[str, str]:
        return self._wire.macs()

    async def announced(self) -> dict[str, dict]:
        return await self._wire.announced()

    async def shouted(self) -> list[tuple[str, str, dict]]:
        return await self._wire.shouted()

    async def open_ports(self, targets: list[str], told=None) -> dict[str, list[int]]:
        return await self._wire.open_ports(targets, told=told)


class Thing:
    """One device, as this tool knows it."""

    def __init__(self, key: str, kind: str, ip: str, port: int = 80, tls: bool = False) -> None:
        self.key, self.kind, self.ip, self.port, self.tls = key, kind, ip, port, tls
        self.facts: dict = {}                   # what it said while it was being found
        self.view: dict = {}
        self.first = self.last = self.looked = self.deep = 0.0
        self.error = ""
        self.asks_password = self.locked = self.wrong = False
        self.note, self.careful = "", None      # careful: None until a person says
        self.starts: list[list] = []            # [when it started, whether this tool made it]
        self.uptime: list[float] = []           # the last uptime it gave, and when
        self.flashed = ""
        self.recent: list[list] = []            # [time, watts, signal], while somebody looks
        self.signals: list[float] = []          # the last few, however far apart
        self.expected = self.saved = 0.0        # when this tool restarted it, and when it was last written down
        self.feed = None
        self.line = asyncio.Lock()
        self.looking = asyncio.Lock()

    @property
    def at(self) -> At:
        return At(self.ip, self.port, self.tls)
