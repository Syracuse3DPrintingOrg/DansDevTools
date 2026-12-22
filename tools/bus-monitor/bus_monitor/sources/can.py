"""CAN and CAN FD through SocketCAN, read with python-can.

With a bitrate set, the source switches the interface on itself through
canlink's helper, listen-only unless told otherwise. With none, or where the
tool may not, it uses the interface as it finds it:

    sudo ip link set can0 up type can bitrate 500000 listen-only on

In listen-only mode the controller does not acknowledge frames or send error
frames, so it cannot disturb the bus, and any send from the Writes section
fails. A missing interface is checked in /sys/class/net first, because
python-can logs an error line on every failed open.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from benchkit import gate

from ..decoders import build_can
from ..decoders.base import make_item
from ..decoders.serial_misc import can_error_text
from .base import Source

FD_LENGTHS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)


def open_can(cfg: dict, root: Path = Path("/")):
    iface = cfg["interface"]
    net = root / "sys/class/net" / iface
    if not net.exists():
        raise OSError(f"{iface} does not exist. Bring it up first: "
                      f"ip link set {iface} up type can bitrate 500000 listen-only on")
    state = (net / "operstate").read_text().strip() if (net / "operstate").exists() else ""
    if state == "down":
        raise OSError(f"{iface} is down. Bring it up first: ip link set {iface} up type can bitrate 500000 listen-only on")
    import can  # lazy: python-can is only needed when a CAN source runs

    return can.Bus(interface="socketcan", channel=iface, fd=cfg.get("fd", False))


def to_dict(msg) -> dict:
    return {"id": msg.arbitration_id, "ext": bool(msg.is_extended_id), "data": bytes(msg.data),
            "fd": bool(getattr(msg, "is_fd", False)), "rtr": bool(msg.is_remote_frame),
            "error": bool(msg.is_error_frame), "ts": msg.timestamp}


class CanSource(Source):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.bus = None
        self.send_lock = threading.Lock()
        self.heard: dict[tuple[int, bool], float] = {}  # when another device last sent each identifier

    def _switch_on(self) -> None:
        link, cfg = getattr(self.ctx, "canlink", None), self.cfg
        if not cfg.get("bitrate") or link is None:
            return
        if not cfg.get("listen_only", True) and not gate.writes_state("bus-monitor")["on"]:
            # Acknowledging another device's frames is already talking on its bus.
            raise PermissionError("writes are off, and this source is not listen only")
        link.up(cfg["interface"], cfg["bitrate"], cfg.get("listen_only", True), 2000000 if cfg.get("fd") else 0)

    def run(self) -> None:
        self._switch_on()
        opener = self.ctx.openers.get("can")
        self.bus = opener(self.cfg) if opener else open_can(self.cfg, self.ctx.root)
        decoder = build_can(self.cfg["decoder"])
        self.running(f"reading {self.cfg['interface']}" + (" (CAN FD)" if self.cfg.get("fd") else ""))
        while not self.stopping.is_set():
            bus = self.bus
            if bus is None:
                return
            msg = bus.recv(0.2)
            if msg is None:
                continue
            m = to_dict(msg)
            self.counts["bytes"] += len(m["data"])
            if m["error"]:
                text = can_error_text(m["id"])
                self.emit(make_item(text, m["data"], {"id": f"{m['id']:08X}"}, [text], ok=False, decoder="can"))
                continue
            if len(self.heard) < 4096 or (m["id"], m["ext"]) in self.heard:
                self.heard[(m["id"], m["ext"])] = time.time()
            for item in decoder.feed_can(m):
                self.emit(item)

    def send(self, can_id: int, data: bytes, ext: bool, fd: bool) -> str:
        import can

        with self.send_lock:
            if self.bus is None or self.state != "running":
                raise RuntimeError("the interface is not open")
            self.bus.send(can.Message(arbitration_id=can_id, data=data, is_extended_id=ext, is_fd=fd), timeout=1.0)
        return "sent"

    def cleanup(self) -> None:
        bus, self.bus = self.bus, None
        if bus is not None:
            try:
                bus.shutdown()
            except Exception:  # noqa: BLE001
                pass
