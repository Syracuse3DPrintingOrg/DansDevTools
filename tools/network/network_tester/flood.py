"""Numbered test frames, as many as the port can carry, sent and counted from Python.

Python is far too slow to send 200,000 packets a second one by one, and does not have to: sendmmsg and recvmmsg give the
kernel a few hundred at a time. The packets lie side by side in one block of memory. Only their number and time change,
and those are written into all of them at once, as every n-th word of an array.

Each packet is UDP: a mark, the stream, its number, when it was sent, then a pattern. The receiver tells lost, doubled and
late ones by the number, and damaged ones by the pattern: the port drops a frame with a wrong checksum before that, so
what is lost on a cable between two ports is what the cable spoilt."""

from __future__ import annotations

import array
import ctypes
import errno
import random
import select
import socket
import struct
import sys
import threading
import time

MARK = 0x4444544E45543031                 # "DDTNET01"
HEAD = 32                                  # mark, stream, number, nanoseconds: 8 bytes each
UDP_IP = 28
ETH = 18                                   # addresses, kind and checksum: a frame is counted with these, as on a data sheet
GAP = 20                                   # preamble and pause: on the wire, and in no frame
BATCH = 256
SO_RCVBUFFORCE, SO_SNDBUFFORCE, SO_NO_CHECK = 33, 32, 11
SO_MEMINFO, SO_TIMESTAMPNS = 55, 35
MSG_DONTWAIT, MSG_WAITFORONE = 0x40, 0x10000

_libc = ctypes.CDLL(None, use_errno=True)


class _Iov(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("size", ctypes.c_size_t)]


class _Msg(ctypes.Structure):
    _fields_ = [("name", ctypes.c_void_p), ("namelen", ctypes.c_uint32), ("iov", ctypes.POINTER(_Iov)), ("iovlen", ctypes.c_size_t),
                ("control", ctypes.c_void_p), ("controllen", ctypes.c_size_t), ("flags", ctypes.c_int)]


class _Mmsg(ctypes.Structure):
    _fields_ = [("hdr", _Msg), ("len", ctypes.c_uint)]


_libc.sendmmsg.argtypes = [ctypes.c_int, ctypes.POINTER(_Mmsg), ctypes.c_uint, ctypes.c_int]
_libc.recvmmsg.argtypes = [ctypes.c_int, ctypes.POINTER(_Mmsg), ctypes.c_uint, ctypes.c_int, ctypes.c_void_p]


def line_pps(mbits: float, frame: int) -> float:
    """Frames a second that a link of this speed can carry."""
    return mbits * 1e6 / ((frame + GAP) * 8)


def udp_size(frame: int, vlan: bool = False) -> int:
    """The payload that makes a frame of this size."""
    return frame - ETH - UDP_IP


class _Block:
    """BATCH packets side by side, with the kernel's description of them."""

    def __init__(self, size: int, count: int = BATCH) -> None:
        self.stride = (size + 7) // 8                     # in words of 8 bytes: each packet starts at one
        self.size, self.count = size, count
        self.words = array.array("Q", bytes(self.stride * 8 * count))
        base, _ = self.words.buffer_info()
        self.iov, self.msgs = (_Iov * count)(), (_Mmsg * count)()
        for i in range(count):
            self.iov[i].base, self.iov[i].size = base + i * self.stride * 8, size
            self.msgs[i].hdr.iov = ctypes.pointer(self.iov[i])
            self.msgs[i].hdr.iovlen = 1

    def column(self, word: int, n: int | None = None) -> array.array:
        return self.words[word:(self.count if n is None else n) * self.stride:self.stride]


def pattern(stride: int, seed: int = 1) -> array.array:
    """The filler after the head: the same for sender and receiver, and full of changes from 0 to 1, which is what a
    poor cable stumbles over."""
    r = random.Random(seed)
    return array.array("Q", (r.getrandbits(64) for _ in range(max(0, stride - HEAD // 8))))


class Sender:
    """One stream to one address. run() blocks: it belongs in a thread."""

    def __init__(self, sock: socket.socket, to: tuple[str, int], frame: int, stream: int) -> None:
        size = udp_size(frame)
        if size < HEAD - 14:                              # 64 byte frames leave 18 bytes: the head is cut to fit
            raise ValueError("frame too small")
        self.sock, self.frame, self.short = sock, frame, size < HEAD
        sock.connect(to)
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_SNDBUFFORCE, 8 << 20)
        except OSError:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20)
        self.block = b = _Block(size)
        fill = pattern(b.stride)
        for i in range(b.count):
            at = i * b.stride
            if self.short:
                b.words[at] = MARK & 0xFFFFFFFF | stream << 32         # mark and stream share the first word, the number has the second
            else:
                b.words[at], b.words[at + 1] = MARK, stream
                b.words[at + 4:at + b.stride] = fill
        self.sent, self.full, self.halt, self.fault = 0, 0, threading.Event(), ""

    def run(self, pps: float, seconds: float) -> int:
        """Send at this rate for this long. Behind schedule it sends what it can: `sent` says how many that were."""
        b, fd, out = self.block, self.sock.fileno(), _libc.sendmmsg
        word = 1 if self.short else 2
        most = min(b.count, max(1, int(pps / 500)))       # small rates in small steps, or they come in bursts
        begin = time.perf_counter()
        end, start = begin + seconds, self.sent
        while not self.halt.is_set():
            now = time.perf_counter()
            if now >= end:
                break
            due = int((now - begin) * pps) - (self.sent - start)
            if due < most:
                time.sleep(max(0.00005, (most - due) / pps * 0.9))
                continue
            if due > pps * 0.05 + b.count:                # far behind: the rate is more than this device can do
                begin = now - (self.sent - start) / pps
            n = min(due, b.count)
            b.words[word:n * b.stride:b.stride] = array.array("Q", range(self.sent, self.sent + n))
            if not self.short:
                b.words[3:n * b.stride:b.stride] = array.array("Q", [time.time_ns()]) * n
            got = out(fd, b.msgs, n, 0)
            if got < 0:
                e = ctypes.get_errno()
                if e in (errno.ENOBUFS, errno.EAGAIN, errno.EINTR):
                    self.full += 1
                    time.sleep(0.0002)
                    continue
                if e == errno.ECONNREFUSED:               # an earlier packet found nobody listening
                    continue
                self.fault = "The port went away." if e in (errno.ENETDOWN, errno.ENODEV, errno.ENETUNREACH) else "This device could not send."
                break
            self.sent += got
        return self.sent - start


class Receiver:
    """Counts streams as they arrive. run() blocks until stop()."""

    def __init__(self, sock: socket.socket, frame: int = 1518) -> None:
        self.sock = sock
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_RCVBUFFORCE, 32 << 20)
        except OSError:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        self.block = _Block(max(HEAD, udp_size(frame)))
        self.frame, self.short = frame, udp_size(frame) < HEAD
        self.fill = pattern(self.block.stride)
        # The kernel's own note of when the first packet of each batch came in: this program may look a moment later.
        self.note = ctypes.create_string_buffer(64)
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
        except OSError:
            pass
        self.drops0 = self.drops()
        self.streams: dict[int, Tally] = {}
        self.halt, self.lock = threading.Event(), threading.Lock()

    def drops(self) -> int:
        """Packets that came in and that this program was too slow to take: its own fault, not the network's."""
        try:
            return struct.unpack("9I", self.sock.getsockopt(socket.SOL_SOCKET, SO_MEMINFO, 36))[8]
        except (OSError, struct.error):
            return 0

    def own_drops(self) -> int:
        return self.drops() - self.drops0

    def tally(self, stream: int) -> Tally:
        with self.lock:
            return self.streams.setdefault(stream, Tally())

    def run(self) -> None:
        b, fd, take = self.block, self.sock.fileno(), _libc.recvmmsg
        self.sock.setblocking(False)
        ready, first = select.poll(), b.msgs[0].hdr
        ready.register(fd, select.POLLIN)
        turn = 0
        while not self.halt.is_set():
            if not ready.poll(200):
                continue
            first.control, first.controllen = ctypes.addressof(self.note), 64
            got = take(fd, b.msgs, b.count, MSG_WAITFORONE, None)
            if got <= 0:
                if got < 0 and ctypes.get_errno() not in (errno.EAGAIN, errno.EINTR, errno.ECONNREFUSED):
                    break
                continue
            now = time.time_ns()
            if first.controllen >= 32:
                _size, _level, kind, sec, ns = struct.unpack("QiiQQ", self.note.raw[:32])
                now = sec * 10**9 + ns if kind == SO_TIMESTAMPNS else now
            turn += 1
            if self.short:
                heads, numbers = b.column(0, got), b.column(1, got)
                for stream in {h >> 32 for h in heads if h & 0xFFFFFFFF == MARK & 0xFFFFFFFF}:
                    self.tally(stream).add(array.array("Q", (n for h, n in zip(heads, numbers) if h >> 32 == stream)), None, now)
                continue
            marks, streams = b.column(0, got), b.column(1, got)
            if marks.count(MARK) == got and streams.count(streams[0]) == got:          # as it nearly always is
                t = self.tally(streams[0])
                t.add(b.column(2, got), b.words[3], now)
                if self.fill and turn % 8 == 0 and b.words[4:b.stride - 1] != self.fill[:b.stride - 5]:
                    t.damaged += 1
                continue
            for i in range(got):
                at = i * b.stride
                if b.words[at] == MARK:
                    self.tally(b.words[at + 1]).add(b.words[at + 2:at + 3], b.words[at + 3], now)

    def stop(self) -> None:
        self.halt.set()


class Tally:
    """What came of one stream: how many, in what order, and how long they took."""

    def __init__(self) -> None:
        self.got, self.next, self.late, self.doubled, self.damaged, self.bursts, self.longest = 0, 0, 0, 0, 0, 0, 0
        self.first = self.last = 0
        self.times: list[float] = []                       # milliseconds, of one packet in each batch
        self.last_ms: float | None = None
        self.jitter = 0.0
        self.missing: dict[int, None] = {}                 # the last few thousand numbers not seen yet, to tell late from doubled

    def add(self, numbers, sent_ns: int | None, now_ns: int) -> None:
        n = len(numbers)
        if not n:
            return
        self.first = self.first or now_ns
        self.last = now_ns
        self.got += n
        if numbers[0] == self.next and numbers[-1] == self.next + n - 1 and (n < 3 or numbers[n // 2] == self.next + n // 2):
            self.next += n                                 # all in a row
        else:
            for x in numbers:
                if x >= self.next:
                    gap = x - self.next
                    if gap:
                        self.bursts += 1
                        self.longest = max(self.longest, gap)
                        for m in range(max(self.next, x - 4096), x):
                            self.missing[m] = None
                        while len(self.missing) > 8192:
                            self.missing.pop(next(iter(self.missing)))
                    self.next = x + 1
                elif x in self.missing:
                    del self.missing[x]
                    self.late += 1
                else:
                    self.doubled += 1
        if sent_ns:
            ms = (now_ns - sent_ns) / 1e6
            if self.last_ms is not None:
                self.jitter += (abs(ms - self.last_ms) - self.jitter) / 16         # RFC 3550
            self.last_ms = ms
            if len(self.times) < 20000:
                self.times.append(ms)
            else:
                self.times[random.randrange(20000)] = ms

    def view(self, sent: int | None = None) -> dict:
        unique = self.got - self.doubled
        should = max(sent if sent is not None else self.next, unique)
        t = sorted(self.times)
        return {"got": unique, "lost": should - unique, "loss": round(100 * (should - unique) / should, 5) if should else None, "late": self.late, "doubled": self.doubled, "damaged": self.damaged,
                "gaps": self.bursts, "longest": self.longest, "jitter": round(self.jitter, 4) if t else None,
                "ms": {"min": round(t[0], 4), "avg": round(sum(t) / len(t), 4), "p99": round(t[int(len(t) * 0.99)], 4), "max": round(t[-1], 4)} if t else None}


def udp(address: str = "", port: int = 0, device: str = "", tos: int = 0) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if device:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
    if tos:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, tos)
    s.bind((address, port))
    return s


# As a program of its own ------------------------------------------------------------------------------------
# Each stream has a process: a sender and a receiver in one would share one processor. It says how far it is on its
# output, a line of JSON twice a second, and ends when its input is closed.


def main(argv: list[str]) -> int:
    import json
    way, o = argv[0], json.loads(argv[1])

    def say(**what) -> None:
        print(json.dumps(what, separators=(",", ":")), flush=True)

    def until_closed(halt: threading.Event) -> None:
        while sys.stdin.readline():
            pass
        halt.set()
    if way == "rx":
        rx = Receiver(udp(port=o.get("port", 0), device=o.get("device", "")), o["frame"])
        threading.Thread(target=until_closed, args=(rx.halt,), daemon=True).start()
        th = threading.Thread(target=rx.run, daemon=True)
        th.start()
        say(port=rx.sock.getsockname()[1])
        while not rx.halt.wait(0.5):
            say(streams={str(k): t.view() for k, t in list(rx.streams.items())}, own=rx.own_drops())
        th.join(2)
        say(streams={str(k): t.view() for k, t in list(rx.streams.items())}, own=rx.own_drops(), done=True)
        return 0
    tx = Sender(udp(device=o.get("device", ""), tos=o.get("tos", 0)), (o["to"], o["port"]), o["frame"], o["stream"])
    threading.Thread(target=until_closed, args=(tx.halt,), daemon=True).start()
    th = threading.Thread(target=tx.run, args=(o["pps"], o["seconds"]), daemon=True)
    t0 = time.perf_counter()
    th.start()
    while th.is_alive():
        th.join(0.5)
        say(sent=tx.sent, seconds=round(time.perf_counter() - t0, 3), fault=tx.fault, **({} if th.is_alive() else {"done": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
