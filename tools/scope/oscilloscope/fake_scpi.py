"""Pretend bench scopes: a Rigol DS1104Z, a Rigol DHO804 and a Siglent SDS1104X-E on local TCP ports, with the answers and the
odd habits their guides describe (sources in bench.py): 9.9E37 and **** for what cannot be measured, points in batches, a
preamble whose count is wrong on the DHO, units behind Siglent's numbers, a BMP without a length."""

from __future__ import annotations

import math
import re
import socketserver
import struct
import threading
import zlib
from functools import cache


def drawn(width: int = 400, height: int = 240) -> list[bytearray]:
    """A screen like theirs, line by line in RGB: a grid, a sine and a square wave."""
    rows = [bytearray(b"\x08\x0c\x12" * width) for _ in range(height)]

    def dot(x: int, y: int, colour: bytes) -> None:
        if 0 <= x < width and 0 <= y < height:
            rows[y][3 * x:3 * x + 3] = colour
    for i in range(1, 12):
        for y in range(0, height, 3):
            dot(i * width // 12, y, b"\x40\x48\x50")
    for i in range(1, 8):
        for x in range(0, width, 3):
            dot(x, i * height // 8, b"\x40\x48\x50")
    last = [None, None]
    for x in range(width):
        t = (x / width - 0.5) * 2.4e-3
        for ch, y in enumerate((height * 0.27 - math.sin(2 * math.pi * 1000 * t) * height / 8, height * 0.87 - (2 if (t * 1000) % 1 < 0.5 else 0) * height / 8)):
            y, was = int(y), last[ch] if last[ch] is not None else int(y)
            for k in range(min(y, was), max(y, was) + 2):
                dot(x, k, (b"\xf0\xd0\x30", b"\x30\xc8\xe0")[ch])
            last[ch] = y
    return rows


@cache
def png() -> bytes:
    rows = drawn()
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]) // 3, len(rows), 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"".join(b"\0" + bytes(r) for r in rows))) + chunk(b"IEND", b""))


@cache
def bmp() -> bytes:
    """Blue first, and the lowest line first."""
    rows = drawn()
    body = b"".join(bytes(v for i in range(0, len(r), 3) for v in (r[i + 2], r[i + 1], r[i])) for r in reversed(rows))
    return b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, len(rows[0]) // 3, len(rows), 1, 24, 0, len(body), 0, 0, 0, 0) + body


class Instrument:
    """1 V high, 1 kHz sine and 2 V square on channels 1 and 2, 200 us/div, 1 V/div."""
    tdiv, vdiv = 2e-4, 1.0
    status = "TD"

    def __init__(self) -> None:
        self.on = {1: True, 2: True, 3: False, 4: False}
        self.said: list[str] = []
        self.source, self.mode, self.start, self.stop = 1, "NORM", 1, 1200

    def volts(self, ch: int, t: float) -> float:
        return math.sin(2 * math.pi * 1000 * t) if ch == 1 else (2.0 if (t * 1000) % 1 < 0.5 else 0.0)


class RigolZ(Instrument):
    idn = "RIGOL TECHNOLOGIES,DS1104Z,DS1ZA000000000,00.04.04.SP4"
    depth, rate, per_screen, most = 12000, 5e6, 1200, 250000
    wide = False

    def points(self) -> tuple[int, float]:
        return (self.depth, 1 / self.rate) if self.mode == "RAW" else (self.per_screen, self.tdiv * 12 / self.per_screen)

    def preamble(self) -> str:
        n, dt = self.points()
        dy = self.vdiv / (25 if not self.wide else 25 * 256)
        ref = 127 if not self.wide else 32768
        return f"{1 if self.wide else 0},{2 if self.mode == 'RAW' else 0},{n if not self.wide else 1000},1,{dt:.6e},{-n / 2 * dt:.6e},0,{dy:.6e},0,{ref}"

    def answer(self, text: str) -> bytes | None:
        self.said.append(text)
        t = text.upper()
        if t == "*IDN?":
            return self.idn.encode()
        if m := re.match(r":WAV\w*:SOUR\w* CHAN\w*(\d)", t):
            self.source = int(m[1])
        elif m := re.match(r":WAV\w*:MODE (\w+)", t):
            self.mode = "RAW" if m[1] == "RAW" else "NORM"
            self.start, self.stop = 1, self.points()[0]
        elif m := re.match(r":WAV\w*:STAR\w* (\d+)", t):
            self.start = int(m[1])
        elif m := re.match(r":WAV\w*:STOP (\d+)", t):
            self.stop = int(m[1])
        elif re.match(r":WAV\w*:PRE\w*\?", t):
            return self.preamble().encode()
        elif re.match(r":WAV\w*:DATA\?", t):
            if not self.on[self.source]:
                return b"#9000000000"
            n, dt = self.points()
            last = min(self.stop, n, self.start + self.most - 1)
            step = self.vdiv / (25 if not self.wide else 6400)
            ref = 127 if not self.wide else 32768
            codes = [round(self.volts(self.source, (i - n / 2) * dt) / step) + ref for i in range(self.start - 1, last)]
            body = struct.pack(f"<{len(codes)}H", *codes) if self.wide else bytes(max(0, min(255, c)) for c in codes)
            return b"#9%09d" % len(body) + body
        elif t.startswith(":DISP"):
            body = png()
            return b"#9%09d" % len(body) + body
        elif m := re.match(r":MEAS\w*:ITEM\? (\w+),CHAN\w*(\d)", t):
            table = {1: {"FREQUENCY": 1000.0, "VPP": 2.0, "VAVG": 0.0, "VRMS": 0.7071, "VTOP": 1.0, "VBASE": -1.0, "RTIME": 2.95e-4, "PDUTY": 0.5},
                     2: {"FREQUENCY": 1000.0, "VPP": 2.0, "VAVG": 1.0, "VRMS": 1.414, "VTOP": 2.0, "VBASE": 0.0, "PDUTY": 0.5}}
            return f"{table.get(int(m[2]), {}).get(m[1], 9.9e37):.6e}".encode()
        elif re.match(r":TRIG\w*:STAT\w*\?", t):
            return self.status.encode()
        elif m := re.match(r":CHAN\w*(\d):DISP\w*\?", t):
            return b"1" if self.on.get(int(m[1])) else b"0"
        elif re.match(r":TIM\w*:MAIN:SCAL\w*\?", t):
            return f"{self.tdiv:.7e}".encode()
        elif re.match(r":ACQ\w*:MDEP\w*\?", t):
            return b"AUTO" if self.status != "STOP" else str(self.depth).encode()
        elif t in (":RUN", ":STOP", ":SINGLE", ":AUTOSCALE"):
            self.status = {":RUN": "TD", ":STOP": "STOP", ":SINGLE": "WAIT", ":AUTOSCALE": "TD"}[t]
        return None


class RigolDho(RigolZ):
    idn = "RIGOL TECHNOLOGIES,DHO804,DHO8A000000000,00.01.03"
    per_screen, most, wide = 1000, 125000, True


class Siglent(Instrument):
    idn = "Siglent Technologies,SDS1104X-E,SDSMMEBX000000,8.2.6.1.37R9"
    rate, count, status = 5e6, 14000, "Trig'd"

    def __init__(self) -> None:
        super().__init__()
        self.sparse = 1

    def answer(self, text: str) -> bytes | None:
        self.said.append(text)
        t = text.upper()
        if t == "*IDN?":
            return self.idn.encode()
        if m := re.match(r"WFSU SP,(\d+)", t):
            self.sparse = max(1, int(m[1]))
        elif m := re.match(r"C(\d):WF\? DAT2", t):
            ch = int(m[1])
            if not self.on[ch]:
                return f"C{ch}:WF DAT2,#9000000000\n".encode()
            codes = [round((self.volts(ch, -7 * self.tdiv + i / self.rate) - 0.5) / (self.vdiv / 25)) for i in range(0, self.count, self.sparse)]
            body = bytes(max(-128, min(127, c)) & 0xFF for c in codes)
            return f"C{ch}:WF DAT2,#9{len(body):09d}".encode() + body + b"\n"
        elif m := re.match(r"C(\d):VDIV\?", t):
            return f"C{m[1]}:VDIV {self.vdiv:.2E}V".encode()
        elif m := re.match(r"C(\d):OFST\?", t):
            return f"C{m[1]}:OFST -5.00E-01V".encode()
        elif t == "TDIV?":
            return f"TDIV {self.tdiv:.2E}S".encode()
        elif t == "SARA?":
            return b"SARA 5.00E+06Sa/s"
        elif t.startswith("SANU?"):
            return b"SANU 1.40E+04pts"
        elif t == "SCDP":
            return bmp()
        elif m := re.match(r"C(\d):PAVA\? (\w+)", t):
            table = {1: {"FREQ": "1.00E+03Hz", "PKPK": "2.00E+00V", "MEAN": "0.00E+00V", "RMS": "7.07E-01V", "TOP": "1.00E+00V", "BASE": "-1.00E+00V"},
                     2: {"FREQ": "1.00E+03Hz", "PKPK": "2.00E+00V", "DUTY": "5.00E+01%"}}
            return f"C{m[1]}:PAVA {m[2]},{table.get(int(m[1]), {}).get(m[2], '****')}".encode()
        elif t == "SAST?":
            return f"SAST {self.status}".encode()
        elif m := re.match(r"C(\d):TRA\?", t):
            return f"C{m[1]}:TRA {'ON' if self.on.get(int(m[1])) else 'OFF'}".encode()
        elif t in ("STOP", "ARM", "ASET") or t.startswith("TRMD"):
            self.status = "Stop" if t == "STOP" else "Ready" if "SINGLE" in t else self.status if t == "ARM" else "Trig'd"
        return None


class Server:
    """One instrument on a local port."""

    def __init__(self, instrument: Instrument) -> None:
        self.instrument = instrument
        self.cut = False                      # end the connection in the middle of the next long answer
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                while line := self.rfile.readline(4096):
                    got = outer.instrument.answer(line.decode("ascii", "replace").strip())
                    if got is None:
                        continue
                    if outer.cut and len(got) > 500:
                        outer.cut = False
                        self.wfile.write(got[:len(got) // 2])
                        return
                    self.wfile.write(got + b"\n")

        class Tcp(socketserver.ThreadingTCPServer):
            daemon_threads, allow_reuse_address = True, True
        self.tcp = Tcp(("127.0.0.1", 0), Handler)
        self.port = self.tcp.server_address[1]
        threading.Thread(target=self.tcp.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.tcp.shutdown()
        self.tcp.server_close()
