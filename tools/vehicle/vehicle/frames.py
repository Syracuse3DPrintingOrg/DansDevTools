"""CAN frames in and out: the kernel's sockets, and a CANable that still has the serial-line firmware.

Everything above this file talks to a Port: send, recv, hear and close. The fake
car has one too (fake.py). Each part of the tool opens a Port of its own, because
an answer must be heard within milliseconds and a shared reader is too late
(ISO-TP gives up after 75 ms without flow control).

Sources: linux/can.h, linux/can/raw.h and linux/can/error.h; the CANable 2.0
firmware's README and slcan.c (github.com/normaldotcom/canable2-fw).
"""

from __future__ import annotations

import errno
import socket
import struct
import threading
import time
from collections import deque
from typing import NamedTuple

EXT, RTR, ERR = 0x80000000, 0x40000000, 0x20000000   # flags in a kernel can_id
CAN_RAW_FILTER, CAN_RAW_ERR_FILTER, SOL_CAN_RAW = 1, 2, 101
ERR_CTRL, ERR_PROT, ERR_ACK, ERR_BUSOFF, ERR_BUSERROR = 0x004, 0x008, 0x020, 0x040, 0x080


class PortError(OSError):
    """In words, ready to show."""


class Frame(NamedTuple):
    id: int
    ext: bool
    data: bytes
    ts: float
    error: int = 0        # an error frame's class bits, and then the rest says little

    @property
    def unanswered(self) -> bool:
        """The adapter says nobody acknowledged what it sent."""
        return bool(self.error & ERR_ACK)

    @property
    def garbled(self) -> bool:
        """Something is on the wires that is not at this speed, or the wires are wrong."""
        return bool(self.error & (ERR_PROT | ERR_BUSERROR)) and not self.unanswered


class SocketCan:
    """One raw socket on can0. Frames from another program on the same adapter are heard too, this one's own are not."""

    kind = "can"

    def __init__(self, iface: str) -> None:
        self.iface = iface
        try:
            self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            self.sock.setsockopt(SOL_CAN_RAW, CAN_RAW_ERR_FILTER, struct.pack("=I", 0x1FFFFFFF))
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            self.sock.bind((iface,))
        except OSError as err:
            raise PortError(self._say(err)) from err

    def _say(self, err: OSError) -> str:
        if err.errno in (errno.ENODEV, errno.ENXIO):
            return "The CAN adapter was unplugged. Plug it back in and connect again."
        if err.errno == errno.ENETDOWN:
            return "The CAN adapter was switched off by another program. Connect again."
        return "The CAN adapter does not answer. Pull it out, plug it back in and connect again."

    def hear(self, wanted: list[tuple[int, int, bool]] | None) -> None:
        """Only these identifiers from now on, as (id, mask, 29 bit). None hears everything."""
        rows = [(0, 0)] if wanted is None else [((i | EXT) if ext else i, (m | EXT | RTR) & 0xFFFFFFFF) for i, m, ext in wanted]
        self.sock.setsockopt(SOL_CAN_RAW, CAN_RAW_FILTER, b"".join(struct.pack("=II", i, m) for i, m in rows))

    def send(self, can_id: int, data: bytes, ext: bool = False) -> None:
        raw = struct.pack("=IB3x8s", can_id | (EXT if ext else 0), len(data), data.ljust(8, b"\0"))
        for _ in range(40):
            try:
                self.sock.send(raw, socket.MSG_DONTWAIT)
                return
            except OSError as err:
                # The adapter's queue is full: what was sent before is still waiting for somebody to acknowledge it.
                if err.errno not in (errno.EAGAIN, errno.ENOBUFS):
                    raise PortError(self._say(err)) from err
                time.sleep(0.005)
        raise PortError("The adapter could not send: nothing on the wires acknowledges it. Check the cable, and that the ignition is on.")

    def recv(self, timeout: float) -> Frame | None:
        self.sock.settimeout(max(timeout, 0.0005))
        try:
            raw = self.sock.recv(72)
        except (TimeoutError, BlockingIOError, InterruptedError):
            return None
        except OSError as err:
            raise PortError(self._say(err)) from err
        if len(raw) < 16:
            return None
        can_id, size = struct.unpack_from("=IB", raw)
        if can_id & ERR:
            return Frame(0, False, raw[8:16], time.time(), can_id & 0x1FFFFFFF or 1)
        if can_id & RTR:
            return Frame(can_id & 0x1FFFFFFF, bool(can_id & EXT), b"", time.time())
        return Frame(can_id & 0x1FFFFFFF, bool(can_id & EXT), raw[8:8 + min(size, len(raw) - 8)], time.time())

    def drain(self) -> None:
        while self.recv(0) is not None:
            pass

    def close(self) -> None:
        self.sock.close()


class Slcan:
    """A CANable with the serial-line firmware it ships with. It sends no acknowledgement for commands, so opening
    it proves nothing: the first frame heard, or the first answer, does.

    One serial port, several readers: open() makes the hub, port() gives each reader its own queue."""

    kind = "slcan"
    SPEEDS = {10000: 0, 20000: 1, 50000: 2, 100000: 3, 125000: 4, 250000: 5, 500000: 6, 1000000: 8}

    def __init__(self, serial_port, clock=time.time) -> None:
        self.serial, self.clock = serial_port, clock
        self.lock, self.ports, self.dead = threading.Lock(), [], ""
        self.closing = False
        self.thread = threading.Thread(target=self._read, name="slcan", daemon=True)
        self.thread.start()

    def _say(self, text: str) -> None:
        try:
            with self.lock:
                self.serial.write(text.encode() + b"\r")
        except OSError as err:   # pyserial's SerialException is one
            self.dead = "The CANable was unplugged. Plug it back in and connect again."
            raise PortError(self.dead) from err

    def up(self, bitrate: int, listen_only: bool = True, one_shot: bool = False) -> None:
        """C, then S and M while closed, then O: the firmware takes settings only before the channel is open."""
        for command in ("C", f"S{self.SPEEDS[bitrate]}", "M1" if listen_only else "M0", "A0" if one_shot else "A1", "O"):
            self._say(command)
            time.sleep(0.01)

    def down(self) -> None:
        self._say("C")

    def port(self) -> SlcanPort:
        p = SlcanPort(self)
        self.ports.append(p)
        return p

    @staticmethod
    def parse(line: bytes, ts: float) -> Frame | None:
        """tIIILDD.. or TIIIIIIIILDD.. with hex digits; r and R are requests with no data."""
        kind = line[:1]
        size = {b"t": 3, b"T": 8, b"r": 3, b"R": 8}.get(kind)
        if not size or len(line) < 2 + size:
            return None
        try:
            can_id, n = int(line[1:1 + size], 16), int(line[1 + size:2 + size], 16)
            data = b"" if kind in b"rR" else bytes.fromhex(line[2 + size:2 + size + 2 * n].decode())
        except ValueError:
            return None
        if n > 8 or (kind in b"tT" and len(data) != n):
            return None
        return Frame(can_id, size == 8, data, ts)

    def _read(self) -> None:
        held = b""
        while not self.closing:
            try:
                got = self.serial.read(1)
                if got:
                    got += self.serial.read(min(self.serial.in_waiting or 0, 4096))
            except (OSError, TypeError, AttributeError):
                if not self.closing:
                    self.dead = "The CANable was unplugged. Plug it back in and connect again."
                return
            held = (held + got)[-8192:]
            *lines, held = held.split(b"\r")
            for line in lines:
                f = self.parse(line.lstrip(b"\n\a"), self.clock())
                if f:
                    for p in self.ports[:]:
                        p.take(f)

    def close(self) -> None:
        if self.closing:
            return
        try:
            self._say("C")
        except PortError:
            pass
        self.closing = True
        self.thread.join(1)
        self.serial.close()


class Queued:
    """A Port whose frames somebody else puts in: the hub above, and the fake car's bus."""

    def __init__(self) -> None:
        self.cond, self.queue, self.wanted = threading.Condition(), deque(maxlen=20000), None

    def hear(self, wanted) -> None:
        with self.cond:
            self.wanted = wanted
            self.queue.clear()

    def take(self, f: Frame) -> None:
        w = self.wanted
        if w is not None and not f.error and not any(f.ext == ext and f.id & m == i & m for i, m, ext in w):
            return
        with self.cond:
            self.queue.append(f)
            self.cond.notify()

    def dead(self) -> str:
        return ""

    def recv(self, timeout: float) -> Frame | None:
        with self.cond:
            if not self.queue and timeout > 0:
                self.cond.wait(timeout)
            if self.queue:
                return self.queue.popleft()
        why = self.dead()
        if why:
            raise PortError(why)
        return None

    def drain(self) -> None:
        with self.cond:
            self.queue.clear()


class SlcanPort(Queued):
    kind = "slcan"

    def __init__(self, hub: Slcan) -> None:
        super().__init__()
        self.hub = hub

    def dead(self) -> str:
        return self.hub.dead

    def send(self, can_id: int, data: bytes, ext: bool = False) -> None:
        self.hub._say((f"T{can_id:08X}" if ext else f"t{can_id:03X}") + f"{len(data)}{data.hex().upper()}")

    def close(self) -> None:
        if self in self.hub.ports:
            self.hub.ports.remove(self)
