"""One open serial port: what comes in, what is sent, and finding the speed.

The session keeps the last couple of megabytes. A page asks for what is new since the last thing it
saw, so it can sleep, reload or fall behind without losing its place.
"""

from __future__ import annotations

import base64
import threading
import time
from collections import deque

from . import boot, improv
from .serialport import Port, PortError

KEEP = 2_000_000
CHUNK = 48_000


class Session:
    """open_port(baud, bits, parity, stop) opens the board's port wherever it is now, or raises PortError."""

    def __init__(self, open_port, board: dict, baud: int | None, bits: int = 8, parity: str = "N", stop: int = 1) -> None:
        self.open_port, self.board = open_port, board
        self.auto = baud is None and board["kind"] != "esp"   # an Espressif chip's own USB port has no speed to find
        self.format = (bits, parity, stop)
        self.baud = baud or 115200
        self.state, self.says = "opening", ""
        self.items: deque = deque()
        self.n, self.size, self.dropped = 0, 0, 0
        self.lock = threading.RLock()
        self.news = threading.Condition(self.lock)
        self.packets: list[tuple[int, bytes]] = []
        self.reader = improv.Reader()
        self.recent = bytearray()
        self.quiet = bytearray()    # what came in since the speed was last judged
        self.seen_at = 0.0
        self.read_at, self.reading = 0.0, boot.read(b"")
        self.stop_ = threading.Event()
        self.port: Port | None = open_port(self.baud, *self.format)
        self.state = "open"
        self.thread = threading.Thread(target=self._run, name="terminal", daemon=True)
        self.thread.start()

    # What came in --------------------------------------------------------------------

    def _add(self, way: str, data: bytes) -> None:
        with self.news:
            last = self.items[-1] if self.items else None
            # Bytes that arrive together are one entry, unless a page has already been given it.
            if last and last[2] == way == "in" and time.time() - last[1] < 0.03 and len(last[3]) < 4096 and not last[4]:
                last[3].extend(data)
            else:
                self.n += 1
                self.items.append([self.n, time.time(), way, bytearray(data), False])
            self.size += len(data)
            while self.size > KEEP and len(self.items) > 1:
                gone = self.items.popleft()
                self.size -= len(gone[3])
                self.dropped = gone[0]
            self.news.notify_all()

    def note(self, text: str) -> None:
        self._add("note", text.encode())

    def _take(self, data: bytes) -> None:
        self.seen_at = time.time()
        self.recent = (self.recent + data)[-16_384:]
        found = self.reader.feed(data)
        if found:
            with self.news:
                self.packets = (self.packets + found)[-50:]
        self._add("in", data)

    def _run(self) -> None:
        while not self.stop_.is_set():
            try:
                data = self.port.read(0.1)
            except PortError as err:
                if not self._again(err):
                    return
                continue
            except (AttributeError, ValueError):
                return
            if not data:
                continue
            if self.auto:
                self.quiet += data
                if len(self.quiet) >= 48 and boot.score(bytes(self.quiet)) < 0.6 and self._find():
                    continue
                if len(self.quiet) >= 400:
                    self.quiet = self.quiet[-100:]
            self._take(data)

    def _find(self) -> bool:
        """The speed at which what comes in is text. What came in at the others is dropped."""
        self.state = "finding"
        best = (boot.score(bytes(self.quiet)), self.baud, bytes(self.quiet))
        first = self.baud
        for baud in [b for b in boot.TRY if b != first]:
            if self.stop_.is_set():
                return True
            try:
                self.port.setup(baud, *self.format)
                got, until = b"", time.monotonic() + 1.2
                while time.monotonic() < until and len(got) < 160:
                    got += self.port.read(0.1)
            except PortError:
                break   # the loop that called this one finds out why
            if len(got) >= 24:
                s = boot.score(got)
                if s > best[0]:
                    best = (s, baud, got)
                if s >= 0.85:
                    break
        self.quiet.clear()
        self.state = "open"
        try:
            self.port.setup(best[1], *self.format)
        except PortError:
            return True
        if best[1] == first:
            return False
        self.baud = best[1]
        self.note(f"Found the speed: {best[1]} baud")
        self._take(best[2])
        return True

    def _again(self, err: PortError) -> bool:
        """After the port went: a board on its own USB comes back a moment after it restarts."""
        with self.lock:
            if self.port:
                self.port.close()
            self.state, self.says = "gone", str(err)
        self.note("The board restarted or was unplugged")
        until = time.monotonic() + 45
        while time.monotonic() < until and not self.stop_.wait(0.25):
            try:
                port = self.open_port(self.baud, *self.format)
            except PortError as again:
                self.says = str(again)
                continue
            with self.lock:
                if self.stop_.is_set():
                    port.close()
                    return False
                self.port, self.state, self.says = port, "open", ""
            self.note("Connected again")
            return True
        self.state = "closed"
        return False

    def view(self, after: int = 0, wait: float = 0.0) -> dict:
        """What is new after an entry, and the session as it is now."""
        with self.news:
            if wait and self.n <= after and self.state in ("open", "finding"):
                self.news.wait(wait)
            out, size = [], 0
            for item in self.items:
                if item[0] <= after:
                    continue
                item[4] = True
                out.append({"n": item[0], "t": round(item[1], 3), "way": item[2], "data": base64.b64encode(bytes(item[3])).decode()})
                size += len(item[3])
                if size > CHUNK:
                    break
            if time.monotonic() - self.read_at > 0.8:
                self.read_at, self.reading = time.monotonic(), boot.read(self._since_reset())
            return {"items": out, "n": out[-1]["n"] if out else max(after, 0), "last": self.n, "dropped": self.dropped > after > 0,
                    "state": self.state, "says": self.says, "baud": self.baud, "auto": self.auto, "format": list(self.format),
                    "board": self.board["id"], "name": self.board.get("title") or self.board["name"], "reading": self.reading,
                    "seen": self.seen_at, "lines": self.port.lines() if self.port and self.state == "open" and self.port.fd >= 0 else None}

    def _since_reset(self) -> bytes:
        """The last start, or as many as there are when it keeps restarting."""
        raw = bytes(self.recent)
        starts = raw.count(b"rst:0x")
        if 1 < starts < 4:
            return raw[raw.rfind(b"rst:0x"):]
        return raw

    def log(self) -> bytes:
        with self.lock:
            return b"".join(bytes(i[3]) if i[2] == "in" else b"" for i in self.items)

    # Sending ----------------------------------------------------------------------------

    def _ready(self) -> Port:
        if self.state != "open" or self.port is None:
            raise PortError(self.says or "The port is not open.")
        return self.port

    def send(self, data: bytes, show: bool = True) -> None:
        self._ready().write(data)
        if show:
            self._add("out", data)

    def do(self, op: str) -> None:
        port = self._ready()
        lines = port.lines()
        if lines is None:
            raise PortError("This port has no DTR and RTS lines, so the board cannot be restarted from here. Tap RESET on it.")
        if op == "restart":
            self.recent.clear()
            port.restart()
            self.note("Restarted the board")
        elif op == "bootloader":
            port.bootloader(self.board["kind"] == "esp")
            self.note("Asked the board to start in its bootloader")
        elif op in ("dtr", "rts"):
            lines[op] = not lines[op]
            port.set_lines(lines["dtr"], lines["rts"])
            self.note(f"{op.upper()} {'on' if lines[op] else 'off'}")

    def improv(self, data: bytes, wait: float, until=None) -> list[tuple[int, bytes]]:
        """Send an Improv packet and gather the answers: until(kind, data) is true, or for wait seconds. Nothing sent here is shown."""
        with self.news:
            self.packets = []
        self._ready().write(data)
        end = time.monotonic() + wait
        got: list[tuple[int, bytes]] = []
        while time.monotonic() < end:
            with self.news:
                if not self.packets:
                    self.news.wait(0.1)
                fresh, self.packets = self.packets, []
            got += fresh
            if any(until(*p) for p in fresh) if until else fresh:
                break
        return got

    def close(self) -> None:
        self.stop_.set()
        with self.news:
            if self.port:
                self.port.close()
            self.state = "closed"
            self.news.notify_all()
        if threading.current_thread() is not self.thread:
            self.thread.join(2)
