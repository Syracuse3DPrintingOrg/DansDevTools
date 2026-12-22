"""Ping and traceroute without root: the kernel's ICMP datagram sockets, and its error queue for the hops.

A reply's time is the kernel's own receive stamp, so a busy screen does not
show up as a slow network. Routers on the way answer "time exceeded", which
an unprivileged socket reads from its error queue (IP_RECVERR), so no other
program is needed for a path.
"""

from __future__ import annotations

import asyncio
import collections
import ipaddress
import socket
import statistics
import struct
import time

SO_TIMESTAMPNS = 35
IP_RECVERR, IPV6_RECVERR, MSG_ERRQUEUE = 11, 25, 0x2000
MAX_HOPS = 30
PAYLOAD = b"network tester ping".ljust(56, b".")


class Pinger:
    """One target. Many pings may be on their way at once; each send() is one future of (ms or None)."""

    def __init__(self, ip: str, device: str = "") -> None:
        self.ip, self.v6 = ip, ":" in ip
        self.sock = socket.socket(socket.AF_INET6 if self.v6 else socket.AF_INET, socket.SOCK_DGRAM,
                                  socket.IPPROTO_ICMPV6 if self.v6 else socket.IPPROTO_ICMP)
        self.sock.setblocking(False)
        self.waiting: dict[int, tuple[asyncio.Future, int, float]] = {}
        self.seq = 0
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
            if device:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
        except OSError:
            pass
        self.loop = asyncio.get_running_loop()
        self.loop.add_reader(self.sock.fileno(), self._read)

    def close(self) -> None:
        if self.sock.fileno() >= 0:
            self.loop.remove_reader(self.sock.fileno())
            self.sock.close()
        for future, _, _ in self.waiting.values():
            if not future.done():
                future.set_result(None)
        self.waiting.clear()

    def _read(self) -> None:
        for _ in range(32):
            try:
                data, extra, _flags, _addr = self.sock.recvmsg(256, 128)
            except BlockingIOError:
                return
            except OSError:              # an unreachable reported for an earlier ping: that ping times out
                continue
            if len(data) < 8 or data[0] != (129 if self.v6 else 0):
                continue
            entry = self.waiting.pop(struct.unpack("!H", data[6:8])[0], None)
            if entry is None or entry[0].done():
                continue
            future, sent_ns, sent = entry
            ms = (time.perf_counter() - sent) * 1000
            for level, kind, raw in extra:
                if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS and len(raw) >= 16:
                    seconds, nanos = struct.unpack("qq", raw[:16])
                    stamped = (seconds * 10**9 + nanos - sent_ns) / 1e6
                    if 0 < stamped <= ms + 0.5:      # unless the clock was set in between
                        ms = stamped
            future.set_result(round(ms, 3))

    async def send(self, timeout: float = 1.0) -> float | None:
        self.seq = seq = self.seq + 1 & 0xFFFF
        future = self.loop.create_future()
        self.waiting[seq] = (future, time.time_ns(), time.perf_counter())
        packet = struct.pack("!BBHHH", 128 if self.v6 else 8, 0, 0, 0, seq) + PAYLOAD
        try:
            self.sock.sendto(packet, (self.ip, 0))
            return await asyncio.wait_for(future, timeout)
        except (OSError, asyncio.TimeoutError):
            return None
        finally:
            self.waiting.pop(seq, None)


def summary(times: list[float | None]) -> dict:
    """What a run of pings says: loss in percent, and the times of those that came back."""
    good = [t for t in times if t is not None]
    steps = [abs(a - b) for a, b in zip(good, good[1:])]
    return {"sent": len(times), "lost": len(times) - len(good),
            "loss": round((len(times) - len(good)) / len(times) * 100, 1) if times else None,
            "min": round(min(good), 2) if good else None, "max": round(max(good), 2) if good else None,
            "avg": round(statistics.fmean(good), 2) if good else None,
            "jitter": round(statistics.fmean(steps), 2) if steps else None}


async def ping(ip: str, count: int = 5, gap: float = 0.2, timeout: float = 1.0, device: str = "") -> dict:
    try:
        p = Pinger(ip, device)
    except OSError:
        return summary([None] * count)
    try:
        async def one(i: int):
            await asyncio.sleep(i * gap)
            return await p.send(timeout)
        return summary(list(await asyncio.gather(*(one(i) for i in range(count)))))
    finally:
        p.close()


async def resolve(host: str, timeout: float = 4.0) -> str:
    """An address for a name or address somebody typed, IPv4 first. "" when there is none."""
    host = host.strip().strip("[]")
    try:
        return str(ipaddress.ip_address(host.split("%")[0]))
    except ValueError:
        pass
    try:
        found = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM), timeout)
    except (OSError, UnicodeError, asyncio.TimeoutError):
        return ""
    found.sort(key=lambda f: f[0] != socket.AF_INET)
    return found[0][4][0].split("%")[0] if found else ""


# A path, looked at again and again ----------------------------------------------------------


class Path:
    """Every hop to a target, probed once a round, like mtr."""

    def __init__(self, target: str, ip: str, gap: float = 1.0, device: str = "") -> None:
        self.target, self.ip, self.gap = target, ip, gap
        self.hops: dict[int, dict] = {}
        self.names: dict[str, str] = {}
        self.length = MAX_HOPS          # how far the target is, once it has answered
        self.rounds, self.started, self.running = 0, time.time(), True
        self.sent: dict[int, tuple[int, int, float]] = {}
        self.seq = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
        self.sock.setblocking(False)
        self.sock.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
        if device:
            try:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
            except OSError:
                pass

    async def run(self, rounds: int = 3600) -> None:
        loop = asyncio.get_running_loop()
        loop.add_reader(self.sock.fileno(), self._read)
        try:
            while self.rounds < rounds:
                t0 = loop.time()
                reach = min(self.length, MAX_HOPS)
                for ttl in range(1, reach + 1):
                    if ttl > self.length:
                        break
                    self._probe(ttl)
                    await asyncio.sleep(0.02)       # a round is spread out, not a burst at the first router
                await asyncio.sleep(max(0.25, self.gap - (loop.time() - t0)))
                self.rounds += 1
                self._expire()
        finally:
            loop.remove_reader(self.sock.fileno())
            self.sock.close()
            self.running = False

    def _probe(self, ttl: int) -> None:
        self.seq = seq = self.seq + 1 & 0xFFFF
        hop = self.hops.setdefault(ttl, {"ttl": ttl, "ip": "", "others": [], "sent": 0, "back": 0,
                                         "times": collections.deque(maxlen=100)})
        hop["sent"] += 1
        self.sent[seq] = (ttl, time.time_ns(), time.perf_counter())
        try:
            self.sock.sendmsg([struct.pack("!BBHHH", 8, 0, 0, 0, seq) + PAYLOAD],
                              [(socket.IPPROTO_IP, socket.IP_TTL, struct.pack("i", ttl))], 0, (self.ip, 0))
        except OSError:
            pass

    def _expire(self) -> None:
        now = time.perf_counter()
        for seq in [s for s, (_, _, t) in self.sent.items() if now - t > 3]:
            del self.sent[seq]

    def _read(self) -> None:
        for flags in (MSG_ERRQUEUE, 0):
            for _ in range(64):
                try:
                    data, extra, _f, addr = self.sock.recvmsg(256, 512, flags)
                except (BlockingIOError, InterruptedError):
                    break
                except OSError:
                    continue
                self._answer(data, extra, addr[0] if addr and not flags else "", bool(flags))

    def _answer(self, data: bytes, extra: list, source: str, error: bool) -> None:
        stamp = None
        for level, kind, raw in extra:
            if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS and len(raw) >= 16:
                seconds, nanos = struct.unpack("qq", raw[:16])
                stamp = seconds * 10**9 + nanos
            elif error and level == socket.IPPROTO_IP and kind == IP_RECVERR and len(raw) >= 24:
                # sock_extended_err, then the address of whoever sent the error
                if raw[4] == 2:                     # it came as an ICMP message
                    source = socket.inet_ntoa(raw[20:24])
        if len(data) < 8 or not source:
            return
        entry = self.sent.pop(struct.unpack("!H", data[6:8])[0], None)
        if entry is None:
            return
        ttl, sent_ns, sent = entry
        ms = (time.perf_counter() - sent) * 1000
        if stamp and 0 < (stamp - sent_ns) / 1e6 <= ms + 0.5:
            ms = (stamp - sent_ns) / 1e6
        self.took(ttl, source, ms)

    def took(self, ttl: int, source: str, ms: float) -> None:
        if source == self.ip and ttl < self.length:
            self.length = ttl
            for far in [t for t in self.hops if t > ttl]:
                del self.hops[far]
        hop = self.hops.get(ttl)
        if hop is None:
            return
        hop["back"] += 1
        hop["times"].append(round(ms, 2))
        if not hop["ip"]:
            hop["ip"] = source
        elif source != hop["ip"] and source not in hop["others"] and len(hop["others"]) < 4:
            hop["others"].append(source)

    def table(self) -> list[dict]:
        out = []
        waiting = collections.Counter(ttl for ttl, _, _ in self.sent.values())
        for ttl in sorted(self.hops):
            h = self.hops[ttl]
            times = list(h["times"])
            counted = max(h["sent"] - waiting[ttl], h["back"])      # those still on their way are not lost
            out.append({"ttl": ttl, "ip": h["ip"], "others": h["others"], "name": self.names.get(h["ip"], ""),
                        "sent": counted, "loss": round((counted - h["back"]) / counted * 100, 1) if counted else None,
                        "last": times[-1] if times else None, "min": min(times) if times else None,
                        "avg": round(statistics.fmean(times), 2) if times else None, "max": max(times) if times else None})
        # Silent hops after the last one that answered are the same silence, said once.
        while len(out) > 1 and not out[-1]["ip"] and not out[-2]["ip"]:
            out.pop()
        # Loss counts where the hops after it have it too. Alone, it is a router too busy to answer for itself.
        least = 100.0
        for h in reversed(out):
            if h["ip"]:
                least = min(least, h["loss"] or 0.0)
            h["real"] = bool(h["ip"]) and least >= 2
        return out


def path_says(hops: list[dict], target: str, arrived: bool, near: bool = False) -> dict:
    """The sentence above the table: does it arrive, and where does the delay or the loss begin."""
    heard = [h for h in hops if h["ip"]]
    if not heard and near:
        return {"tone": "bad", "says": f"{target} is on this network and does not answer. It may be off, or it ignores ping."}
    if not heard:
        return {"tone": "bad", "says": f"Nothing on the way to {target} answers. Check the cable and the router first."}
    last = heard[-1]
    who = lambda h: h["name"] or h["ip"]  # noqa: E731
    if not arrived:
        return {"tone": "warn", "says": f"The path is clear as far as hop {last['ttl']} ({who(last)}). Nothing after it "
                                        f"answers. {target} may be down, or it ignores ping."}
    end = f"{target} is {last['ttl']} hop{'s' if last['ttl'] > 1 else ''} away and answers in {last['avg']:.0f} ms" \
        if last["avg"] >= 10 else f"{target} is {last['ttl']} hop{'s' if last['ttl'] > 1 else ''} away and answers in {last['avg']:.1f} ms"
    if last["sent"] >= 5 and (last["loss"] or 0) >= 2:
        # A router that drops only its own answers shows loss that the hops after it do not have.
        first = last
        for h in reversed(heard):
            if (h["loss"] or 0) >= max(2, last["loss"] / 2):
                first = h
            else:
                break
        return {"tone": "bad" if last["loss"] >= 10 else "warn",
                "says": f"{end}, and {last['loss']:g} % of the packets are lost. The loss starts at hop "
                        f"{first['ttl']} ({who(first)}).", "hop": first["ttl"]}
    if last["avg"] >= 80 and len(heard) > 1:
        # The largest step that the rest of the way keeps.
        best, at, before = 0.0, last, 0.0
        for i, h in enumerate(heard):
            step = min(x["avg"] for x in heard[i:]) - before
            if step > best:
                best, at = step, h
            before = max(before, min(x["avg"] for x in heard[i:]))
        return {"tone": "warn", "says": f"{end}. Most of the delay starts at hop {at['ttl']} ({who(at)}), "
                                        f"{best:.0f} ms of it.", "hop": at["ttl"]}
    return {"tone": "ok", "says": end + ", with nothing lost." if not last["loss"] else end + "."}
