"""Byte-stream sources: serial ports (and the Modbus RTU sniffer on one), TCP client, TCP server, UDP.

Each reads in its own thread and passes the bytes to its decoder. pyserial is
imported only when a serial source starts, so the app runs without it.
"""

from __future__ import annotations

import socket
import threading

from benchkit import ports

from ..decoders import build_stream
from .base import Sink, Source


def open_serial(cfg: dict, timeout: float):
    import serial  # lazy: pyserial is only needed when a serial source runs

    ports.require_free(cfg["port"])

    return serial.Serial(cfg["port"], baudrate=cfg["baud"], bytesize=cfg["bytesize"], parity=cfg["parity"],
                         stopbits=cfg["stopbits"], timeout=timeout, exclusive=True)


class SerialSource(Source):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.port = None
        self.write_lock = threading.Lock()

    def decoder(self):
        if self.cfg["type"] == "modbus-sniff":
            return build_stream("modbus-rtu", self.ctx.maps, {int(k): v for k, v in self.cfg["unit_maps"].items()})
        return build_stream(self.cfg["decoder"], self.ctx.maps, {}, self.ctx.frames)

    def run(self) -> None:
        idle = self.cfg.get("idle_ms", 20)
        timeout = max(min(0.02, idle / 2000), 0.005)
        opener = self.ctx.openers.get("serial", open_serial)
        self.port = opener(self.cfg, timeout)
        sink = Sink(self, self.decoder(), idle)
        self.running(f"opened {self.cfg['port']} at {self.cfg['baud']} {self.cfg['bytesize']}"
                     f"{self.cfg['parity']}{self.cfg['stopbits']:g}")
        while not self.stopping.is_set():
            data = self.port.read(4096)
            if data:
                sink.got(data)
            else:
                sink.tick()
        sink.tick(force=True)

    def send(self, data: bytes) -> int:
        with self.write_lock:
            if self.port is None or self.state != "running":
                raise RuntimeError("the port is not open")
            n = self.port.write(data)
            self.port.flush()
            return n or len(data)

    def close(self) -> None:
        port = self.port
        if port is not None:
            try:
                port.cancel_read()
            except Exception:  # noqa: BLE001 - not every port object has it
                pass

    def cleanup(self) -> None:
        port, self.port = self.port, None
        if port is not None:
            try:
                port.close()
            except Exception:  # noqa: BLE001
                pass


class TcpClientSource(Source):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.sock: socket.socket | None = None
        self.write_lock = threading.Lock()

    def run(self) -> None:
        cfg = self.cfg
        self.sock = socket.create_connection((cfg["host"], cfg["tcp_port"]), timeout=5)
        self.sock.settimeout(0.05)
        um = {int(k): v for k, v in cfg.get("unit_maps", {}).items()}
        sink = Sink(self, build_stream(cfg["decoder"], self.ctx.maps, um, self.ctx.frames), cfg.get("idle_ms", 20))
        self.running(f"connected to {cfg['host']}:{cfg['tcp_port']}")
        while not self.stopping.is_set():
            try:
                data = self.sock.recv(4096)
            except (TimeoutError, socket.timeout):
                sink.tick()
                continue
            if not data:
                sink.tick(force=True)
                raise ConnectionError(f"{cfg['host']}:{cfg['tcp_port']} closed the connection")
            sink.got(data)

    def send(self, data: bytes) -> int:
        with self.write_lock:
            if self.sock is None or self.state != "running":
                raise RuntimeError("not connected")
            self.sock.sendall(data)
            return len(data)

    def close(self) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


class TcpServerSource(Source):
    """Listens; each client that connects gets its own decoder. At most 8 at once."""

    can_send = True
    MAX_CLIENTS = 8

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.server: socket.socket | None = None
        self.clients: dict[str, socket.socket] = {}
        self.lock = threading.Lock()

    def run(self) -> None:
        cfg = self.cfg
        family = socket.AF_INET6 if ":" in cfg["bind"] else socket.AF_INET
        self.server = socket.socket(family, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((cfg["bind"], cfg["tcp_port"]))
        self.server.listen(4)
        self.server.settimeout(0.2)
        self.running(f"listening on {cfg['bind']}:{cfg['tcp_port']}")
        while not self.stopping.is_set():
            try:
                conn, addr = self.server.accept()
            except (TimeoutError, socket.timeout):
                continue
            peer = f"{addr[0]}:{addr[1]}"
            with self.lock:
                if len(self.clients) >= self.MAX_CLIENTS:
                    conn.close()
                    continue
                self.clients[peer] = conn
            threading.Thread(target=self._client, args=(conn, peer), daemon=True).start()

    def _client(self, conn: socket.socket, peer: str) -> None:
        cfg = self.cfg
        um = {int(k): v for k, v in cfg.get("unit_maps", {}).items()}
        sink = Sink(self, build_stream(cfg["decoder"], self.ctx.maps, um, self.ctx.frames), cfg.get("idle_ms", 20),
                    {"peer": peer})
        self.ctx.record(self.id, {"summary": f"{peer} connected", "bytes": "", "fields": {"peer": peer},
                                  "faults": [], "ok": True}, kind="status")
        conn.settimeout(0.05)
        try:
            while not self.stopping.is_set():
                try:
                    data = conn.recv(4096)
                except (TimeoutError, socket.timeout):
                    sink.tick()
                    continue
                except OSError:
                    break
                if not data:
                    break
                sink.got(data)
        finally:
            sink.tick(force=True)
            with self.lock:
                self.clients.pop(peer, None)
            try:
                conn.close()
            except OSError:
                pass
            if not self.stopping.is_set():
                self.ctx.record(self.id, {"summary": f"{peer} disconnected", "bytes": "", "fields": {"peer": peer},
                                          "faults": [], "ok": True}, kind="status")

    def send(self, data: bytes) -> int:
        with self.lock:
            clients = list(self.clients.values())
        if not clients:
            raise RuntimeError("no client is connected")
        for conn in clients:
            conn.sendall(data)
        return len(data) * len(clients)

    def extra(self) -> dict:
        with self.lock:
            return {"clients": sorted(self.clients)}

    def close(self) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        server, self.server = self.server, None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        with self.lock:
            clients, self.clients = list(self.clients.values()), {}
        for conn in clients:
            try:
                conn.close()
            except OSError:
                pass


class UdpSource(Source):
    """Each datagram is one frame for the raw decoder; others see the datagrams joined."""

    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.sock: socket.socket | None = None

    def run(self) -> None:
        cfg = self.cfg
        family = socket.AF_INET6 if ":" in cfg["bind"] else socket.AF_INET
        self.sock = socket.socket(family, socket.SOCK_DGRAM)
        self.sock.bind((cfg["bind"], cfg["tcp_port"]))
        self.sock.settimeout(0.2)
        decoder = build_stream(cfg["decoder"], self.ctx.maps, {}, self.ctx.frames)
        self.running(f"listening on {cfg['bind']}:{cfg['tcp_port']} (UDP)")
        while not self.stopping.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except (TimeoutError, socket.timeout):
                continue
            sink = Sink(self, decoder, 0, {"peer": f"{addr[0]}:{addr[1]}"})
            sink.got(data)
            sink.tick(force=True)

    def send_to(self, host: str, port: int, data: bytes) -> int:
        sock = self.sock
        if sock is None or self.state != "running":
            raise RuntimeError("the socket is not open")
        return sock.sendto(data, (host, port))

    def close(self) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
