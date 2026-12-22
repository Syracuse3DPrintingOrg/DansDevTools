"""How fast, and where it is slow: pings that go on, paths, iperf3 on the LAN and a speed test to the internet."""

from __future__ import annotations

import asyncio
import collections
import fcntl
import json
import re
import shutil
import socket
import struct
import threading
import time

from . import icmp, verdicts

HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?$|^[0-9A-Fa-f:]{2,45}$")
MAX_TARGETS = 4
ROWS = 7200


def good_host(text) -> str:
    """A name or address somebody typed, tidied, or "" when it is neither."""
    t = str(text or "").strip().strip("[]")[:260]
    t = re.sub(r"^[a-z]{2,8}://", "", t).split("/")[0]
    return t if HOST.match(t) and ".." not in t else ""


# Pings that go on --------------------------------------------------------------------------


class Monitor:
    """Up to four targets, each pinged once a beat, for as long as it is left on (12 hours at most, or 10 minutes at several a second)."""

    def __init__(self) -> None:
        self.targets: list[dict] = []
        self.rows: collections.deque = collections.deque(maxlen=ROWS)
        self.first = 0                  # the number of the oldest row kept
        self.gap, self.started = 1.0, 0.0
        self.task: asyncio.Task | None = None
        self.outages: list[dict] = []
        self.run_id = 0

    def running(self) -> bool:
        return bool(self.task and not self.task.done())

    async def start(self, wanted: list[dict], gap: float, device: str) -> None:
        """wanted: [{name, host}]. Names are looked up once, so a DNS fault does not look like lost packets."""
        self.stop()
        ips = await asyncio.gather(*(icmp.resolve(w["host"]) for w in wanted))
        missing = [w["name"] for w, ip in zip(wanted, ips) if not ip]
        if missing:
            raise ValueError(f"There is no address for {missing[0]}. Check the spelling, or type an address.")
        try:
            pingers = [icmp.Pinger(ip, device) for ip in ips]
        except OSError:
            raise ValueError("This device does not let the tool ping.") from None
        self.targets = [{"name": w["name"], "host": w["host"], "ip": ip} for w, ip in zip(wanted, ips)]
        self.rows.clear()
        self.first, self.outages, self.gap, self.started = 0, [], gap, time.time()
        self.run_id += 1
        self.task = asyncio.get_running_loop().create_task(self._run(pingers))

    def stop(self) -> None:
        if self.running():
            self.task.cancel()

    async def _run(self, pingers: list) -> None:
        loop = asyncio.get_running_loop()
        # Several a second is for a close look, not for a night: that would be a burden on whoever answers.
        end, beat = loop.time() + (12 * 3600 if self.gap >= 1 else 600), loop.time()
        pending: set[asyncio.Task] = set()
        try:
            while loop.time() < end:
                task = loop.create_task(self._beat(pingers))
                pending.add(task)
                task.add_done_callback(pending.discard)
                beat += self.gap
                await asyncio.sleep(max(0.01, beat - loop.time()))
        finally:
            for p in pingers:
                p.close()

    async def _beat(self, pingers: list) -> None:
        t = time.time()
        got = await asyncio.gather(*(p.send(max(1.0, min(2.0, self.gap * 2))) for p in pingers))
        self.add(t, list(got))

    def add(self, t: float, times: list[float | None]) -> None:
        if len(self.rows) == self.rows.maxlen:
            self.first += 1
        self.rows.append((round(t, 2), *times))
        for i, ms in enumerate(times):
            open_ = next((o for o in reversed(self.outages) if o["target"] == i and not o["end"]), None)
            if ms is None:
                if open_:
                    open_["lost"] += 1
                elif len(self.outages) < 300:
                    self.outages.append({"target": i, "start": t, "end": 0.0, "lost": 1})
            elif open_:
                open_["end"] = t

    def snapshot(self, since: int = 0, run: int = 0) -> dict:
        """Rows from number `since` on. A page that shows an older run, or has fallen behind, starts over."""
        rows = list(self.rows)
        if run != self.run_id or since < self.first or since > self.first + len(rows):
            since = self.first
        sent = rows[since - self.first:][:ROWS]
        window = rows[-max(10, int(60 / self.gap)):]
        stats = []
        for i, t in enumerate(self.targets):
            s = icmp.summary([r[i + 1] for r in window])
            whole = icmp.summary([r[i + 1] for r in rows])
            stats.append({**t, **s, "total_loss": whole["loss"], "total_max": whole["max"], "now": rows[-1][i + 1] if rows else None})
        long = [o for o in self.outages if o["lost"] >= 3]
        return {"run": self.run_id, "running": self.running(), "gap": self.gap, "started": self.started, "from": since,
                "next": self.first + len(rows), "rows": sent, "targets": stats, "outages": long[-30:], "outage_count": len(long),
                **ping_says(stats, len(rows))}


def ping_says(stats: list[dict], beats: int) -> dict:
    """The sentence above the chart."""
    if not stats:
        return {"tone": "", "says": ""}
    if beats < 3:
        return {"tone": "", "says": "Starting."}
    dead = [s for s in stats if s["lost"] == s["sent"]]
    lossy = [s for s in stats if s not in dead and (s["loss"] or 0) >= 2]
    slow = [s for s in stats if s["avg"] is not None and s["max"] > max(100, 5 * s["avg"])]
    names = lambda l: " and ".join(s["name"] for s in l)  # noqa: E731
    if dead:
        rest = "" if len(dead) == len(stats) else f" {names([s for s in stats if s not in dead])} {'does' if len(stats) - len(dead) == 1 else 'do'}, so the fault is beyond that."
        return {"tone": "bad", "says": f"{names(dead)} {'does' if len(dead) == 1 else 'do'} not answer.{rest}"}
    if lossy:
        where = "Start with the cable and the router." if lossy[0] is stats[0] and len(stats) > 1 else "The first target is clean, so the loss is further out." if len(stats) > 1 else "Follow it on Path."
        return {"tone": "bad" if lossy[0]["loss"] >= 10 else "warn",
                "says": f"{lossy[0]['name']} loses {lossy[0]['loss']:g} % of the packets. {where}"}
    if slow:
        return {"tone": "warn", "says": f"{slow[0]['name']} answers in {verdicts.ms_text(slow[0]['avg'])}, with jumps to {verdicts.ms_text(slow[0]['max'])}."}
    return {"tone": "ok", "says": "Steady. " + ", ".join(f"{s['name']} {verdicts.ms_text(s['avg'])}" for s in stats) + ", nothing lost."}


# iperf3 --------------------------------------------------------------------------------------


def lan_says(down: float | None, up: float | None, link: int | None) -> dict:
    """Bits a second each way against what the port can carry."""
    found = [v for v in (down, up) if v]
    if not found:
        return {"tone": "bad", "says": "Nothing got through."}
    worst = min(found) / 1e6
    text = " and ".join(filter(None, (f"{down / 1e6:.0f} Mb/s down" if down else "", f"{up / 1e6:.0f} Mb/s up" if up else "")))
    if not link:
        return {"tone": "ok", "says": f"{text}."}
    share = worst / link
    if share >= 0.85:
        return {"tone": "ok", "says": f"{text}: all that a {verdicts.speed_text(link)} port can carry."}
    if share >= 0.5:
        return {"tone": "ok", "says": f"{text}, on a {verdicts.speed_text(link)} port."}
    return {"tone": "warn", "says": f"{text}, well under this {verdicts.speed_text(link)} port. The other end or a link between is slower."}


class Iperf:
    """The iperf3 program, as a client and as a server that turns itself off."""

    def __init__(self) -> None:
        self.server: asyncio.subprocess.Process | None = None
        self.server_until = 0.0
        self.result: dict = {}
        self.task: asyncio.Task | None = None
        self.found: list[dict] | None = None

    @staticmethod
    def there() -> bool:
        return bool(shutil.which("iperf3", path="/usr/bin:/usr/local/bin:/bin"))

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def serving(self) -> bool:
        return bool(self.server and self.server.returncode is None)

    async def serve(self, on: bool, minutes: int = 30) -> None:
        if self.serving():
            self.server.terminate()
            try:
                await asyncio.wait_for(self.server.wait(), 3)
            except asyncio.TimeoutError:
                self.server.kill()
        self.server = None
        if on:
            self.server = await asyncio.create_subprocess_exec(
                "iperf3", "-s", "-p", "5201", stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            self.server_until = time.time() + minutes * 60
            asyncio.get_running_loop().call_later(minutes * 60, self._expire, self.server)

    def _expire(self, server) -> None:
        if server.returncode is None:
            server.terminate()

    def run(self, host: str, seconds: int, link: int | None) -> None:
        self.result = {"running": True, "host": host, "phase": "down", "seconds": seconds, "t": time.time(), "down": None,
                       "up": None, "retries": None, "tone": "", "says": "", "link": link}
        self.task = asyncio.get_running_loop().create_task(self._run(host, seconds, link))

    def stop(self) -> None:
        if self.busy():
            self.task.cancel()
            self.result.update(running=False, tone="", says="Stopped.")

    async def _run(self, host: str, seconds: int, link: int | None) -> None:
        r = self.result
        for way, extra in (("down", ["-R"]), ("up", [])):
            r.update(phase=way, t=time.time())
            got = await self._client(host, seconds, extra)
            if "error" in got:
                r.update(running=False, tone="bad", says=got["error"])
                return
            r[way] = got["bits"]
            r["retries"] = (r["retries"] or 0) + (got["retries"] or 0)
        r.update(running=False, phase="", **lan_says(r["down"], r["up"], link))

    @staticmethod
    async def _client(host: str, seconds: int, extra: list[str]) -> dict:
        proc = await asyncio.create_subprocess_exec(
            "iperf3", "-c", host, "-p", "5201", "-J", "-t", str(seconds), "--connect-timeout", "3000", *extra,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), seconds + 15)
        except (asyncio.TimeoutError, asyncio.CancelledError) as err:
            if proc.returncode is None:
                proc.kill()
            if isinstance(err, asyncio.CancelledError):
                raise
            return {"error": "The other end stopped answering."}
        return read_iperf(out)


def read_iperf(out: bytes) -> dict:
    """{bits, retries} or {error} from iperf3 -J."""
    try:
        got = json.loads(out)
    except ValueError:
        return {"error": "iperf3 gave no result."}
    fault = str(got.get("error", "")) if isinstance(got, dict) else "?"
    if fault:
        if "refused" in fault:
            return {"error": "There is no iperf3 server there. Start one with: iperf3 -s"}
        if "busy" in fault:
            return {"error": "That server is testing with somebody else. Try again in a minute."}
        if "timed out" in fault or "route" in fault or "unreachable" in fault:
            return {"error": "Nothing answers at that address."}
        return {"error": "The test did not finish. Try again."}
    end = got.get("end") or {}
    bits = (end.get("sum_received") or {}).get("bits_per_second")
    if not isinstance(bits, (int, float)):
        return {"error": "iperf3 gave no result."}
    return {"bits": float(bits), "retries": (end.get("sum_sent") or {}).get("retransmits")}


# The internet, against Cloudflare's open speed test ------------------------------------------------


SERVICE = "speed.cloudflare.com"
SIZES = {"quick": {"label": "Quick", "down": 40_000_000, "up": 15_000_000},
         "standard": {"label": "Standard", "down": 200_000_000, "up": 75_000_000},
         "full": {"label": "Full", "down": 1_000_000_000, "up": 300_000_000}}
SECONDS = 10.0             # each way, however much data that turns out to be
STREAMS = 6
FILLER = memoryview(bytes(1 << 17))


class Internet:
    """Several streams each way, in threads, over plain HTTP: this board's processor has no help for encryption, and
    the data is nothing but filler."""

    def __init__(self) -> None:
        self.state: dict = {"running": False}
        self.halt = threading.Event()
        self.during: list[float | None] = []
        self.task: asyncio.Task | None = None

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def run(self, size: str, link: int | None = None) -> None:
        self.halt = threading.Event()
        self.state = {"running": True, "phase": "ping", "size": size, "t": time.time(), "down": None, "up": None, "ping": None,
                      "jitter": None, "loaded": None, "used": 0, "live": 0.0, "place": "", "short": False, "link": link, "tone": "", "says": ""}
        self.task = asyncio.get_running_loop().create_task(self._run(SIZES[size]))

    def stop(self) -> None:
        self.halt.set()

    async def _run(self, size: dict) -> None:
        s = self.state
        ip = await icmp.resolve(SERVICE)
        if not ip:
            s.update(running=False, tone="bad", says="The speed test service cannot be reached. Run Check to see why.")
            return
        quiet = await icmp.ping(ip, 10, 0.1, 1.5)
        s.update(ping=quiet["avg"], jitter=quiet["jitter"])
        s["place"] = await asyncio.to_thread(self._place, ip)
        fault = ""
        for way in ("down", "up"):
            if self.halt.is_set():
                break
            s.update(phase=way, live=0.0)
            busy = asyncio.create_task(self._meanwhile(ip)) if way == "down" else None
            rate, fault = await self._way(ip, way, size[way])
            if busy:
                busy.cancel()
                times = [t for t in self.during if t is not None]
                s["loaded"] = round(sum(times) / len(times), 1) if len(times) >= 4 else None
            if fault:
                break
            s[way] = rate
        s.update(running=False, phase="", **(internet_says(s) if not fault and not self.halt.is_set() else
                                             {"tone": "" if self.halt.is_set() else "bad", "says": fault or "Stopped."}))

    async def _meanwhile(self, ip: str) -> None:
        """Pings for as long as the line is full: what everything else feels."""
        self.during = []
        p = icmp.Pinger(ip)
        try:
            await asyncio.sleep(0.3)
            while True:
                self.during.append(await p.send(2.0))
                await asyncio.sleep(0.15)
        finally:
            p.close()

    @staticmethod
    def _place(ip: str) -> str:
        """The city code of the server that answers, such as AMS."""
        try:
            with socket.create_connection((ip, 80), 4) as c:
                c.sendall(f"GET /cdn-cgi/trace HTTP/1.1\r\nHost: {SERVICE}\r\nConnection: close\r\n\r\n".encode())
                m = re.search(rb"colo=([A-Z]{3})\b", c.recv(4096))
                return m.group(1).decode() if m else ""
        except OSError:
            return ""

    async def _way(self, ip: str, way: str, total: int) -> tuple[float | None, str]:
        """(bits a second, what went wrong)"""
        counts, faults = [0] * STREAMS, []
        # The service gives out any size up to 10 MB, and above that only a few round ones.
        pool = _Pool(total, (3_000_000 if total < 100_000_000 else 10_000_000 if total < 500_000_000 else 25_000_000)
                     if way == "down" else len(FILLER))
        t0 = time.perf_counter()
        work = self._download if way == "down" else self._upload
        jobs = [asyncio.create_task(asyncio.to_thread(work, ip, pool, t0 + SECONDS, counts, i, faults)) for i in range(STREAMS)]
        marks, used = [(t0, 0)], self.state["used"]
        while not all(j.done() for j in jobs):
            await asyncio.sleep(0.1)
            marks.append((time.perf_counter(), sum(counts)))
            old = next(m for m in marks if marks[-1][0] - m[0] < 1.0)
            if marks[-1][0] > old[0]:
                self.state["live"] = (marks[-1][1] - old[1]) * 8 / (marks[-1][0] - old[0])
            self.state["used"] = used + marks[-1][1]
        if faults and marks[-1][1] < total // 20:
            return None, faults[0]
        if way == "down" and marks[-1][0] - t0 < 2 and not self.halt.is_set():
            self.state["short"] = True          # over before the line was up to speed
        return line_rate(marks), ""

    def _download(self, ip: str, pool: _Pool, end: float, counts: list[int], i: int, faults: list[str]) -> None:
        room = memoryview(bytearray(1 << 18))
        try:
            with socket.create_connection((ip, 80), 5) as c:
                c.settimeout(5)
                while (want := pool.take()) and time.perf_counter() < end and not self.halt.is_set():
                    c.sendall(f"GET /__down?bytes={want} HTTP/1.1\r\nHost: {SERVICE}\r\n\r\n".encode())
                    head = _head(c)
                    if not _served(head, faults):
                        return
                    got = len(head.split(b"\r\n\r\n", 1)[1])
                    counts[i] += got
                    while got < want:
                        if time.perf_counter() > end or self.halt.is_set():
                            return
                        n = c.recv_into(room, min(len(room), want - got))
                        if not n:
                            return
                        got += n
                        counts[i] += n
        except OSError:
            faults.append("The connection to the speed test broke off.")

    def _upload(self, ip: str, pool: _Pool, end: float, counts: list[int], i: int, faults: list[str]) -> None:
        """One request a stream, for more than there is to send, broken off when all of it has gone: asking anew for
        every piece would leave the line idle in between."""
        room, sent = bytearray(4), 0
        try:
            with socket.create_connection((ip, 80), 5) as c:
                c.settimeout(5)

                def waiting() -> int:
                    """Counts what the other end has said it got. The rest is still in this device's own queue."""
                    fcntl.ioctl(c.fileno(), 0x5411, room)                # SIOCOUTQ
                    queue = struct.unpack("i", room)[0]
                    counts[i] = max(0, sent - queue)
                    return queue
                c.sendall(f"POST /__up HTTP/1.1\r\nHost: {SERVICE}\r\nContent-Type: application/octet-stream\r\n"
                          f"Content-Length: {99_000_000}\r\nConnection: close\r\n\r\n".encode())
                while sent < 98_000_000 and (size := pool.take()) and time.perf_counter() < end and not self.halt.is_set():
                    c.sendall(FILLER[:size])
                    sent += size
                    waiting()
                while waiting() and time.perf_counter() < end and not self.halt.is_set():
                    time.sleep(0.005)
        except OSError:
            faults.append("The connection to the speed test broke off.")


class _Pool:
    """The bytes still to move, handed out in pieces, so that every stream stays busy until the end."""

    def __init__(self, total: int, piece: int) -> None:
        self.left, self.piece, self.lock = total, piece, threading.Lock()

    def take(self) -> int:
        with self.lock:
            n = min(self.piece, self.left)
            self.left -= n
            return n


def line_rate(marks: list[tuple[float, int]], slice_: float = 0.5) -> float | None:
    """Bits a second from (seconds, bytes so far): the upper quartile of half-second slices. Like other speed tests,
    this leaves out the slow start of the connections and the odd stall."""
    marks = [m for i, m in enumerate(marks) if not i or m[1] > marks[i - 1][1]]       # nothing moves after the last byte
    rates = []
    for i, (t, n) in enumerate(marks):
        old = next((m for m in reversed(marks[:i]) if t - m[0] >= slice_), None)
        if old:
            rates.append((n - old[1]) * 8 / (t - old[0]))
    if len(rates) >= 3:
        rates.sort()
        return rates[int(len(rates) * 0.75)]
    took = marks[-1][0] - marks[0][0]
    return marks[-1][1] * 8 / took if took > 0 and marks[-1][1] else None


def _head(c: socket.socket) -> bytes:
    """An answer up to the end of its headers, and whatever of the body came with them."""
    head = b""
    while b"\r\n\r\n" not in head and len(head) < 16384:
        part = c.recv(4096)
        if not part:
            break
        head += part
    return head


def _served(head: bytes, faults: list[str]) -> bool:
    status = head.split(b" ", 2)[1:2]
    if status == [b"200"]:
        return True
    faults.append("The speed test service asks for a pause. Try again in a few minutes." if status == [b"429"]
                  else "The speed test service refused. Try again later.")
    return False


def internet_says(s: dict) -> dict:
    """What the figures are good for, and whether a full line makes everything else wait."""
    down, up = (s.get("down") or 0) / 1e6, (s.get("up") or 0) / 1e6
    if not down and not up:
        return {"tone": "bad", "says": "Nothing got through."}
    fits = "as much as this port can carry" if s.get("link") and down >= 0.9 * s["link"] else \
        "more than enough for a house or a small office" if down >= 100 else "enough for several people at once" if down >= 25 else \
        "enough for one or two people" if down >= 8 else "slow: video and large files will struggle"
    show = lambda v: f"{v:.0f}" if v >= 10 else f"{v:.1f}"  # noqa: E731
    least = "At least " if s.get("short") and down >= 50 else ""
    says = f"{least}{show(down)} Mb/s down and {show(up)} Mb/s up, {fits}."
    ping, loaded = s.get("ping"), s.get("loaded")
    if ping and loaded and loaded - ping > 100:
        return {"tone": "warn", "says": f"{says} While it is busy, everything else waits {loaded:.0f} ms, so calls will break up."}
    return {"tone": "ok" if down >= 8 else "warn", "says": says}
