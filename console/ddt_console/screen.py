"""A device's own screen in the console: noVNC in the browser, the device's VNC server on its loopback.

The browser's websocket ends here. The bytes go on to the device through
the console's SSH connection (ssh's stdin and stdout, joined to
127.0.0.1:5900 on the device), so the device has nothing listening on the
network. Everything the browser sends is read message by message: in View
Only, and always on a production device, its touches, clicks, keys and
clipboard are dropped here, so viewing cannot change the device whatever
the page does.
"""

from __future__ import annotations

import asyncio
import logging

from starlette.websockets import WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)

# Client to server RFB messages: type -> fixed length, or None for the variable ones handled below.
FIXED = {0: 20, 3: 10, 4: 8, 5: 6, 150: 10}
INPUT = {4, 5, 6}  # KeyEvent, PointerEvent, ClientCutText


class Gate:
    """Splits the browser's byte stream into RFB messages and drops input unless driving."""

    def __init__(self, drive: bool):
        self.drive = drive
        self.buf = b""
        self.stage = "version"  # version (12 bytes), security (1), init (1), then messages

    def feed(self, data: bytes) -> bytes:
        """What may go on to the device. Raises ValueError on a message it does not know."""
        self.buf += data
        out = bytearray()
        while True:
            msg = self._next()
            if msg is None:
                break
            kind, raw = msg
            if kind is not None and not self.drive and (kind in INPUT or (kind == 255 and raw[1:2] == b"\x00")):
                continue
            out += raw
        return bytes(out)

    def _take(self, n: int) -> bytes | None:
        if len(self.buf) < n:
            return None
        raw, self.buf = self.buf[:n], self.buf[n:]
        return raw

    def _next(self):
        b = self.buf
        if self.stage == "version":
            raw = self._take(12)
            if raw is None:
                return None
            if not raw.startswith(b"RFB 003."):
                raise ValueError("not RFB")
            self.stage = "security"
            return None, raw
        if self.stage in ("security", "init"):
            raw = self._take(1)
            if raw is None:
                return None
            self.stage = "init" if self.stage == "security" else "messages"
            return None, raw
        if not b:
            return None
        kind = b[0]
        if kind in FIXED:
            n = FIXED[kind]
        elif kind == 2:  # SetEncodings
            if len(b) < 4:
                return None
            n = 4 + 4 * int.from_bytes(b[2:4], "big")
        elif kind == 6:  # ClientCutText
            if len(b) < 8:
                return None
            # The extended clipboard sends its length negative (RFB community extension).
            n = 8 + abs(int.from_bytes(b[4:8], "big", signed=True))
            if n > 1 << 20:
                raise ValueError("clipboard too large")
        elif kind == 248:  # Fence
            if len(b) < 9:
                return None
            n = 9 + b[8]
        elif kind == 251:  # SetDesktopSize
            if len(b) < 8:
                return None
            n = 8 + 16 * b[6]
        elif kind == 255:  # QEMU: extended key event (sub 0) only
            if len(b) < 2:
                return None
            if b[1] != 0:
                raise ValueError("unknown QEMU message")
            n = 12
        else:
            raise ValueError(f"unknown message {kind}")
        raw = self._take(n)
        return None if raw is None else (kind, raw)


async def bridge(ws: WebSocket, argv: list[str], drive: bool) -> None:
    """Join the browser's websocket to the device's screen until either side ends."""
    sub = "binary" if "binary" in ws.scope.get("subprotocols", []) else None
    await ws.accept(subprotocol=sub)
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    gate = Gate(drive)

    async def down():
        while True:
            data = await proc.stdout.read(65536)
            if not data:
                break
            await ws.send_bytes(data)

    async def up():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            data = msg.get("bytes") or (msg.get("text") or "").encode()
            allowed = gate.feed(data)
            if allowed:
                proc.stdin.write(allowed)
                await proc.stdin.drain()

    tasks = [asyncio.create_task(down()), asyncio.create_task(up())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception() and not isinstance(t.exception(), (WebSocketDisconnect, ConnectionError)) \
                    and type(t.exception()).__name__ != "ClientDisconnected":
                log.warning("screen bridge ended: %s", t.exception())
    finally:
        for t in tasks:
            t.cancel()
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        try:
            await ws.close()
        except Exception:  # the browser has already gone
            pass
