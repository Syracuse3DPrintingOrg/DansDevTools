"""Follows the port under test: the link, the address and which network this is. Runs a check when a cable goes in."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path

from . import discover, system

log = logging.getLogger("network")


def network_id(subnet: str, gateway_mac: str) -> str:
    """The same network again after a week away, and another one with the same addresses not."""
    return hashlib.sha256(f"{subnet} {gateway_mac}".encode()).hexdigest()[:16]


class Watcher:
    def __init__(self, store, ear, devices, state_dir: Path) -> None:
        self.store, self.ear, self.devices = store, ear, devices
        self.path = state_dir / "link.json"
        self.checker = None
        self.iface, self.network = "", ""
        self.link: dict = {"up": False, "present": False}
        self.addr: dict = {"ip": "", "subnet": "", "gateway": "", "mask": "", "ip6": [], "gateway6": ""}
        self.base: dict | None = None               # the error counters when the cable went in
        self.changed = 0.0                          # when the link last changed while the tool watched
        self.task: asyncio.Task | None = None
        self._unknown_since = 0.0
        self._ear_mac = ""

    def start(self) -> None:
        self.task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.devices.detach()
        self.ear.close()

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 (a port that vanishes half way must not end the watching)
                log.exception("watching the port")
            await asyncio.sleep(1)

    async def tick(self) -> None:
        settings = self.store.settings()
        iface = system.pick(settings["iface"], system.interfaces())
        link = system.link(iface) if iface else {"up": False, "present": False, "changes": 0, "mac": ""}
        first = iface != self.iface
        moved = not first and link["changes"] != self.link.get("changes", 0)
        was_up = self.link.get("up", False)
        self.link = link
        if first or link["mac"] != self._ear_mac:
            self.iface, self._ear_mac = iface, link["mac"]
            if self.checker:
                self.checker.stop()
            self.devices.detach()
            self.network = ""
            if iface and link["present"]:
                self.ear.open(iface, link["mac"])
            self._baseline(fresh=False)
        elif moved or link["up"] != was_up:
            self.changed = time.time()
            self.ear.forget()
            self._baseline(fresh=True)
            if not link["up"]:
                if self.checker:
                    self.checker.stop()
                self.devices.detach()
                self.network = ""
            elif self.checker and settings["auto_check"]:
                self.checker.start("cable")
        await self.look_async()
        if link["up"]:
            self.devices.tick(bool(settings["watch"]))

    # Errors since the cable went in ---------------------------------------------------------------

    def _baseline(self, fresh: bool) -> None:
        """Counted from the plug-in. After a restart of the tool the count goes on, if the cable has stayed in."""
        if not self.iface or not self.link.get("present"):
            self.base = None
            return
        now = {"boot": system.boot_id(), "iface": self.iface, "changes": self.link["changes"], "t": time.time(),
               "counts": system.counters(self.iface)}
        if not fresh:
            try:
                old = json.loads(self.path.read_text())
                if all(old[k] == now[k] for k in ("boot", "iface", "changes")) and isinstance(old["counts"], dict):
                    self.base = old
                    return
            except (OSError, ValueError, KeyError, TypeError):
                pass
        self.base = now
        try:
            self.path.write_text(json.dumps(now))
        except OSError:
            pass

    def errors(self) -> tuple[dict[str, int], float | None]:
        """({what: how many}, seconds) since the plug-in."""
        if not self.base or not self.iface:
            return {}, None
        now = system.counters(self.iface)
        out = {what: max(0, now[k] - int(self.base["counts"].get(k, 0))) for k, what in system.ERRORS.items()}
        # rx_errors counts the damaged and misaligned ones again.
        out["receive errors"] = max(0, out["receive errors"] - out["damaged frames"] - out["misaligned frames"])
        return out, max(0.0, time.time() - self.base["t"])

    # Which network -----------------------------------------------------------------------------------

    def look(self) -> None:
        self.addr = system.address(self.iface) if self.iface and self.link.get("up") else \
            {"ip": "", "subnet": "", "gateway": "", "mask": "", "ip6": [], "gateway6": ""}

    async def look_async(self) -> None:
        self.look()
        a = self.addr
        if not a["ip"]:
            if self.devices.net:
                self.devices.detach()
            self.network = ""
            return
        net = {"iface": self.iface, "ip": a["ip"], "mac": self.link["mac"], "subnet": a["subnet"], "gateway": a["gateway"]}
        if self.network and self.devices.net == net:
            return
        mac = system.neighbours(self.iface).get(a["gateway"], "") if a["gateway"] else ""
        if a["gateway"] and not mac:
            self._unknown_since = self._unknown_since or time.monotonic()
            if time.monotonic() - self._unknown_since < 6:
                await discover.nudge(a["ip"], [a["gateway"]])
                return
        self._unknown_since = 0.0
        self.network = network_id(a["subnet"], mac)
        self.store.network(self.network, a["subnet"], a["gateway"])
        self.devices.attach(self.network, net)
        if mac:
            self.devices.arp(a["gateway"], mac)
