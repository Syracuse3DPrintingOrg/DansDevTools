"""An ELM327 that is not there, with the faults of a copy when told to.

It looks like a pyserial port. Words, defaults and errors are those of the data
sheet (see elm.py). What copies do wrong is from the same table of commands: they
claim a version and answer "?" to things it should have, forget to turn the echo
off, send stray nulls, and lose the end of a long answer.
"""

from __future__ import annotations

import re
import time
from collections import deque

from .elm import PROOF, order

KNOWN = r"^(Z|I|@1|E[01]|L[01]|S[01]|H[01]|D|D[01]|WS|SP[0-9A-C]|SPA?[0-9A-C]+|TP[0-9A-C]+|DP|DPN|RV|AT[012]|ST[0-9A-F]{2}|SH[0-9A-F]{3,8}|CP[0-9A-F]{2}|AR|CAF[01]|FE|PC)$"


class FakeElm:
    def __init__(self, car, claims: str = "1.4b", really: str = "", speed: int = 38400, copy: bool = False, volts: float = 12.4, protocol: str = "6", stn: str = "", most_lines: int = 0, slow: float = 0.0) -> None:
        """claims: the version it says. really: the one whose commands it knows. protocol "2" is a car from before CAN."""
        self.car, self.claims, self.really, self.right, self.copy = car, claims, really or claims, speed, copy
        self.volts, self.protocol, self.stn, self.most_lines, self.slow = volts, protocol, stn, most_lines, slow
        self.baudrate, self.out, self.line = 38400, deque(), b""
        self.timeout, self.gone, self.asked = 0.1, False, []
        self.wanted = "0"
        self.defaults()

    def defaults(self) -> None:
        self.echo, self.feed, self.spaces, self.heads = True, False, True, False
        self.header, self.cra = "", ""

    # What pyserial has ------------------------------------------------------------------------

    @property
    def in_waiting(self) -> int:
        return len(self.out)

    def reset_input_buffer(self) -> None:
        self._there()
        self.out.clear()

    def _there(self) -> None:
        if self.gone:
            raise OSError(5, "Input/output error")

    def read(self, n: int = 1) -> bytes:
        self._there()
        if not self.out:
            time.sleep(0.001)
            return b""
        return bytes(self.out.popleft() for _ in range(min(n, len(self.out))))

    def write(self, data: bytes) -> int:
        self._there()
        if self.baudrate != self.right:
            self.out.extend(b"\xf8\x80\xf8")
            return len(data)
        for b in data:
            if b == 13:
                self._command(self.line.decode("ascii", "replace"))
                self.line = b""
            else:
                self.line += bytes([b])
        return len(data)

    def close(self) -> None:
        self.gone = True

    # What it does ----------------------------------------------------------------------------------

    def say(self, *lines: str) -> None:
        end = "\r\n" if self.feed else "\r"
        text = "".join(x + end for x in lines) + end + ">"
        self.out.extend((("\0" if self.copy else "") + text).encode())

    def _command(self, raw: str) -> None:
        if self.echo or self.copy:            # a copy echoes whatever it is told
            self.out.extend(raw.encode() + b"\r")
        text = raw.replace(" ", "").upper()
        self.asked.append(text)
        if self.slow:
            time.sleep(self.slow)
        if text.startswith("ST") and self.stn:
            return self.say({"STI": self.stn, "STDI": "OBDLink SX r4.2"}.get(text, "OK" if text.startswith("STP") else "?"))
        if text.startswith("AT"):
            return self._at(text[2:])
        if re.fullmatch(r"([0-9A-F]{2})+", text):
            return self._question(bytes.fromhex(text))
        self.say("?" if text else "")

    def knows(self, came: str) -> bool:
        return order(self.really) >= order(came)

    def _at(self, c: str) -> None:
        if c in ("Z", "WS"):
            self.defaults()
            return self.say("", f"ELM327 v{self.claims}")
        proof = dict((k[2:], v) for k, v in PROOF)
        if c in proof:
            return self.say({"RD": "00", "IGN": "ON", "AMC": "00"}.get(c, "OK") if self.knows(proof[c]) else "?")
        if c.startswith(("CRA", "FCS")):
            if not self.knows("1.3" if c.startswith("CRA") else "1.1") or self.copy:
                return self.say("?")
            if c.startswith("CRA"):
                self.cra = c[3:]
            return self.say("OK")
        if not re.match(KNOWN, c):
            return self.say("?")
        if c == "I":
            return self.say(f"ELM327 v{self.claims}")
        if c == "@1":
            return self.say("OBDII to RS232 Interpreter")
        if c == "RV":
            return self.say(f"{self.volts:.1f}V")
        if c == "DPN":
            return self.say(("A" if self.wanted == "0" else "") + self.protocol)
        if c[0] in "ELSH" and c[1:] in ("0", "1"):
            setattr(self, {"E": "echo", "L": "feed", "S": "spaces", "H": "heads"}[c[0]], c[1] == "1")
        elif c.startswith("SP"):
            self.wanted = c[2:]
        elif c.startswith("SH"):
            self.header = c[2:]
        elif c == "AR":
            self.cra = ""
        elif c == "D":
            self.defaults()
        self.say("OK")

    def _bytes(self, data: bytes) -> str:
        return data.hex(" " if self.spaces else "").upper() if self.spaces else data.hex().upper()

    def _question(self, q: bytes) -> None:
        ext = self.protocol in "79"
        tx = None if self.header in ("", "7DF", "DB33F1") else int(self.header, 16) | (0x18000000 if ext else 0)
        if not self.car.awake:
            return self.say(*(["SEARCHING..."] if self.wanted == "0" else []), "UNABLE TO CONNECT")
        lines = ["SEARCHING..."] if self.wanted == "0" and len([a for a in self.asked if not a.startswith("AT")]) == 1 else []
        got = self.car.answers(q, tx, ext)
        if self.protocol in "12345":
            for u, _, a in got:
                lines += [self._bytes(b"\x48\x6b" + bytes([0x10 + 8 * (u.tx - 0x7E0)]) + part + b"\xc4") for part in self._old(a)]
            return self.say(*(lines if got else [*lines, "NO DATA"]))
        rows = []
        for u, slow, a in got:
            if self.cra and int(self.cra, 16) != u.rx:
                continue
            head = f"{u.rx:08X}" if ext else f"{u.rx:03X}"
            if ext and self.spaces:
                head = " ".join(head[i:i + 2] for i in range(0, 8, 2))
            frames = [bytes([len(a)]) + a] if len(a) < 8 else \
                [bytes([0x10 | len(a) >> 8, len(a) & 0xFF]) + a[:6]] + [bytes([0x20 | (i + 1) & 0xF]) + a[6 + 7 * i:13 + 7 * i] for i in range(-(-(len(a) - 6) // 7))]
            if slow and not self.knows("2.1"):
                u.told = getattr(u, "told", 0) + 1
                frames = [bytes([3, 0x7F, q[0], 0x78])] + (frames if u.told % 2 == 0 else [])
            rows.append([head + (" " if self.spaces else "") + self._bytes(f.ljust(8, b"\0")) for f in frames])
        # Two units talk at once, so their lines come mixed.
        while any(rows):
            for r in rows:
                if r:
                    lines.append(r.pop(0))
        if self.most_lines and len(lines) > self.most_lines:
            lines = [*lines[:self.most_lines], "BUFFER FULL"]
        self.say(*(lines if got else [*lines, "NO DATA"]))

    @staticmethod
    def _old(a: bytes) -> list[bytes]:
        """An answer as a car from before CAN gives it: messages of up to seven bytes (J1979 5.3 and 5.9)."""
        if a[0] in (0x43, 0x47, 0x4A):
            codes = a[2:] or b"\0" * 6
            return [a[:1] + codes[i:i + 6].ljust(6, b"\0") for i in range(0, len(codes), 6)]
        if a[0] == 0x49 and len(a) > 7:
            data = a[3:].rjust(-(-len(a[3:]) // 4) * 4, b"\0")
            return [a[:2] + bytes([i // 4 + 1]) + data[i:i + 4] for i in range(0, len(data), 4)]
        return [a[:7]]
