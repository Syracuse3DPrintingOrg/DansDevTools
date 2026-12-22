"""Improv Serial: how ESPHome, WLED, Tasmota and others take their Wi-Fi over USB.

https://www.improv-wifi.com/serial/ : "IMPROV", version 1, a type, a length, the data and a
checksum (the sum of all before it), ended by a line end.
"""

from __future__ import annotations

HEAD = b"IMPROV\x01"
STATE, ERROR, CALL, RESULT = 1, 2, 3, 4
JOIN, CURRENT, INFO, SCAN = 1, 2, 3, 4
STATES = {1: "waiting", 2: "ready", 3: "joining", 4: "joined"}
ERRORS = {1: "The firmware did not understand that.", 2: "This firmware cannot do that.", 3: "It could not join. Check the password, and that the network is 2.4 GHz and in range.",
          4: "The board wants a button on it pressed first.", 0xFF: "The board could not do that."}


def packet(kind: int, data: bytes) -> bytes:
    body = HEAD + bytes([kind, len(data)]) + data
    return body + bytes([sum(body) & 0xFF]) + b"\n"


def call(command: int, data: bytes = b"") -> bytes:
    return packet(CALL, bytes([command, len(data)]) + data)


def join(ssid: str, password: str) -> bytes:
    a, b = ssid.encode(), password.encode()
    if not 1 <= len(a) <= 32 or len(b) > 64:
        raise ValueError("A network's name has 1 to 32 characters and a password up to 64.")
    return call(JOIN, bytes([len(a)]) + a + bytes([len(b)]) + b)


def strings(data: bytes) -> tuple[int, list[str]]:
    """(the command answered, its strings)."""
    if len(data) < 2:
        return 0, []
    out, at, end = [], 2, min(len(data), 2 + data[1])
    while at < end:
        n = data[at]
        out.append(data[at + 1:min(end, at + 1 + n)].decode("utf-8", "replace"))
        at += 1 + n
    return data[0], out


class Reader:
    """Finds Improv packets in what a board says, among its ordinary log."""

    def __init__(self) -> None:
        self.buffer = b""

    def feed(self, data: bytes) -> list[tuple[int, bytes]]:
        self.buffer = (self.buffer + data)[-8192:]
        out = []
        while True:
            at = self.buffer.find(HEAD)
            if at < 0:
                self.buffer = self.buffer[-len(HEAD):]
                return out
            b = self.buffer[at:]
            if len(b) < 9 or len(b) < 10 + b[8]:
                self.buffer = b
                return out
            size = 9 + b[8]
            if sum(b[:size]) & 0xFF == b[size]:
                out.append((b[7], b[9:size]))
                self.buffer = b[size + 1:]
            else:
                self.buffer = b[1:]
