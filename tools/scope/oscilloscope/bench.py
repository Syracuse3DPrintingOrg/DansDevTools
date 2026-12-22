"""Oscilloscopes on the network, over SCPI on a plain TCP socket: their screen, their waveforms, their measurements, and with
writes on their Run, Stop, Single and Auto keys.

Sources:
- Rigol DS1000Z: MSO1000Z/DS1000Z Programming Guide: :WAVeform (2-216), :DISPlay:DATA? (2-63), :MEASure:ITEM? (2-125; a value
  it cannot give is 9.9E37), :TRIGger:STATus?, :RUN, :STOP, :SINGle, :AUToscale, *IDN?
- Rigol DHO800 and DHO900: no copy of their guide could be had. ngscopeclient's scopehal/RigolOscilloscope.cpp speaks to them
  with the same :WAVeform commands, with 16-bit points in WORD, lowest byte first, volts = (code - YORigin - YREFerence) x
  YINCrement; and says that the number of points in their preamble is not to be trusted. So the length that comes is counted
- Siglent SDS1000X-E: Digital Oscilloscope Series Programming Guide PG01-E02D: WF? DAT2 with volts = code x vdiv / 25 - offset
  (p. 265), 14 divisions across, WFSU (p. 273), SCDP (p. 149, a BMP without a length in front), PAVA? (p. 122, **** for a value
  it cannot give), TRMD, ARM, STOP, ASET, SANU?, CHDR, and the socket on port 5025 (p. 14)
- Rigol's port 5555 is in neither guide. It is what every program for them uses, and can be changed on the page

Reading changes nothing a person would notice: the commands that choose what to read are the reading program's own. The keys
change the instrument, so they go through the writes switch."""

from __future__ import annotations

import ipaddress
import math
import re
import secrets
import socket
import threading
import time

from benchkit import gate

from .rules import Store, ToolError, choice, name, number

PORTS = {"rigol": 5555, "siglent": 5025}
MOST_BLOCK = 8_000_000                        # bytes in one answer
MOST_POINTS = 500_000
MOST_SCOPES = 12
HOST = re.compile(r"^(?=.{1,120}$)[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*$")
MEASURES = {"rigol": {"freq": "FREQuency", "vpp": "VPP", "mean": "VAVG", "rms": "VRMS", "high": "VTOP", "low": "VBASe", "rise": "RTIMe", "duty": "PDUTy"},
            "siglent": {"freq": "FREQ", "vpp": "PKPK", "mean": "MEAN", "rms": "RMS", "high": "TOP", "low": "BASE", "rise": "RISE", "duty": "DUTY"}}
KEYS = {"rigol": {"run": ":RUN", "stop": ":STOP", "single": ":SINGle", "auto": ":AUToscale"},
        "siglent": {"run": "TRMD AUTO", "stop": "STOP", "single": "TRMD SINGLE;ARM", "auto": "ASET"}}


class BenchError(ToolError):
    pass


def address(value) -> str:
    """An IP address or a name. Not this device itself, and not a whole network."""
    text = str(value or "").strip()
    try:
        ip = ipaddress.ip_address(text)
        if ip.is_multicast or ip.is_unspecified or text == "255.255.255.255":
            raise BenchError("That is not the address of one instrument.")
        return str(ip)
    except ValueError:
        pass
    if not HOST.match(text) or re.fullmatch(r"[0-9.]+", text):
        raise BenchError("Type an address such as 192.0.2.20. The oscilloscope shows it under Utility, LAN.")
    return text


def numeral(text: str) -> float | None:
    """The number an instrument sent, whatever stands around it: 5.00E-01V, 1.00GSa/s, 14Mpts. None when it has none."""
    m = re.search(r"([-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)\s*([GMkmun]?)(?=Sa|pts|[sSVH%]|$|\s|,)", text or "")
    if not m:
        return None
    v = float(m[1]) * {"G": 1e9, "M": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9}.get(m[2], 1)
    return None if not math.isfinite(v) or abs(v) > 9e36 else v


class Line:
    """One conversation over the socket: commands out, lines and blocks back."""

    def __init__(self, host: str, port: int, timeout: float = 4.0) -> None:
        try:
            self.sock = socket.create_connection((host, port), timeout=min(timeout, 3.0))
        except socket.gaierror:
            raise BenchError(f"There is no device called {host} on this network.") from None
        except TimeoutError:
            raise BenchError("Nothing answers at that address. Check that the oscilloscope is on and its network cable is in.") from None
        except OSError:
            raise BenchError("The device at that address does not take connections from programs. On the oscilloscope, look under Utility, LAN.") from None
        self.sock.settimeout(timeout)
        self.rest = b""

    def write(self, text: str) -> None:
        try:
            self.sock.sendall(text.encode("ascii") + b"\n")
        except OSError:
            raise BenchError("The connection to the oscilloscope broke.") from None

    def _more(self, wait: float | None = None) -> bytes:
        try:
            if wait is not None:
                self.sock.settimeout(wait)
            got = self.sock.recv(65536)
        except TimeoutError:
            raise BenchError("The oscilloscope took too long to answer. If it waits for a trigger, press Stop on it.") from None
        except OSError:
            raise BenchError("The connection to the oscilloscope broke.") from None
        if not got:
            raise BenchError("The oscilloscope ended the connection. Another program may be using it.")
        return got

    def read(self, count: int) -> bytes:
        while len(self.rest) < count:
            self.rest += self._more()
        out, self.rest = self.rest[:count], self.rest[count:]
        return out

    def line(self) -> str:
        while b"\n" not in self.rest:
            self.rest += self._more()
            if len(self.rest) > 65536:
                raise BenchError("The oscilloscope answered with something that is not text.")
        out, self.rest = self.rest.split(b"\n", 1)
        return out.decode("latin-1").strip()

    def ask(self, text: str) -> str:
        self.write(text)
        return self.line()

    def block(self, text: str) -> bytes:
        """An answer with its length in front: #, how many digits, the digits (IEEE 488.2). Siglent puts words before it."""
        self.write(text)
        seen = b""
        while not seen.endswith(b"#"):
            seen += self.read(1)
            if len(seen) > 64 or seen.endswith(b"\n") and len(seen) > 1:
                raise BenchError("The oscilloscope has no waveform for that channel. Is it switched on?")
        digits = self.read(1)
        if digits not in b"123456789":
            raise BenchError("The oscilloscope sent a waveform this tool cannot read.")
        count = self.read(int(digits))
        if not count.isdigit() or int(count) > MOST_BLOCK:
            raise BenchError("The oscilloscope sent more than this tool can take. Make its memory depth smaller.")
        return self.read(int(count))

    def tail(self) -> None:
        """What comes after a block: one line end, or two."""
        try:
            self.sock.settimeout(0.05)
            while True:
                got = self.sock.recv(16) if not self.rest else self.rest
                self.rest = b""
                if not got or got.strip(b"\r\n"):
                    self.rest = got.lstrip(b"\r\n")
                    break
        except OSError:
            pass
        finally:
            self.sock.settimeout(4.0)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def kind_of(idn: str) -> dict:
    """Who it is, from its answer to *IDN?: maker, model, serial number, firmware."""
    parts = [p.strip() for p in idn.split(",")]
    maker, model = (parts + ["", ""])[:2]
    out = {"maker": maker[:40], "model": model[:40], "kind": "", "family": "", "name": f"{maker.title().replace(' Technologies', '')} {model}"[:60]}
    if maker.upper().startswith("RIGOL"):
        if re.match(r"(DS|MSO)1\d{3}Z", model):
            out.update(kind="rigol", family="z")
        elif re.match(r"DHO[89]\d\d", model):
            out.update(kind="rigol", family="dho")
    elif maker.upper().startswith("SIGLENT") and re.match(r"SDS[12]\d{3}X-?[EU]?", model):
        out.update(kind="siglent", family="x")
    return out


class Bench:
    """The scopes a person has added, and one conversation at a time with each."""

    def __init__(self, store: Store, allowed=lambda: gate.require_writes("scope")) -> None:
        self.store, self.allowed = store, allowed
        self.lock = threading.RLock()
        self.items: dict[str, dict] = {k: v for k, v in (store.load("bench", {}) or {}).items() if isinstance(v, dict) and v.get("host")}
        self.lines: dict[str, Line] = {}
        self.locks: dict[str, threading.Lock] = {}

    def listing(self) -> list[dict]:
        with self.lock:
            return [{"id": i, **{k: v for k, v in s.items() if k != "serial"}} for i, s in self.items.items()]

    def get(self, ident) -> dict:
        got = self.items.get(ident) if isinstance(ident, str) else None
        if not got:
            raise BenchError("That oscilloscope is no longer in the list.")
        return got

    def add(self, asked: dict) -> dict:
        host = address(asked.get("host"))
        port = asked.get("port")
        if port and 9100 <= number(port, 1024, 65535, "The port") <= 9109:
            raise BenchError("That port belongs to printers, and one would print the question.")
        ports = [int(port)] if port else [PORTS["siglent"], PORTS["rigol"]]
        with self.lock:
            if len(self.items) >= MOST_SCOPES:
                raise BenchError("Take one off the list first.")
        said, last = "", None
        for p in ports:
            try:
                line = Line(host, p, 2.5)
            except BenchError as err:
                last = err
                continue
            try:
                said = line.ask("*IDN?")
                port = p
                break
            except BenchError as err:
                last = err
            finally:
                line.close()
        if not said:
            raise last or BenchError("Nothing answers at that address.")
        who = kind_of(said)
        if not who["kind"]:
            raise BenchError(f"That is a {who['name'].strip() or 'device'} which this tool does not know. It works with the Rigol DS1000Z and DHO800 and the Siglent SDS1000X-E.")
        ident = secrets.token_hex(4)
        with self.lock:
            for i, s in list(self.items.items()):
                if s["host"] == host and s["port"] == port:
                    ident = i
            self.items[ident] = {"host": host, "port": port, "name": name(asked.get("name"), who["name"]), **{k: who[k] for k in ("kind", "family", "model")}}
            self.store.save("bench", self.items)
            return {"id": ident, **self.items[ident]}

    def remove(self, ident: str) -> None:
        with self.lock:
            self.get(ident)
            self._drop(ident)
            del self.items[ident]
            self.store.save("bench", self.items)

    def _drop(self, ident: str) -> None:
        line = self.lines.pop(ident, None)
        if line:
            line.close()

    def close(self) -> None:
        with self.lock:
            for i in list(self.lines):
                self._drop(i)

    def talk(self, ident: str, work):
        """Run work(line, scope) with the scope's conversation, begun anew when it had broken."""
        scope = self.get(ident)
        with self.locks.setdefault(ident, threading.Lock()):
            for again in (False, True):
                line = self.lines.get(ident)
                fresh = line is None
                try:
                    if fresh:
                        line = self.lines[ident] = Line(scope["host"], scope["port"])
                        if scope["kind"] == "siglent":
                            line.write("CHDR SHORT")
                    return work(line, scope)
                except BenchError:
                    self._drop(ident)         # half an answer may still be on its way
                    if fresh or again:
                        raise
        raise BenchError("The connection to the oscilloscope broke.")

    # ---------- Reading ----------

    def status(self, ident: str) -> dict:
        def work(line: Line, s: dict) -> dict:
            if s["kind"] == "rigol":
                word = line.ask(":TRIGger:STATus?").upper()
                on = [line.ask(f":CHANnel{n}:DISPlay?").strip() in ("1", "ON") for n in self._numbers(s)]
                tdiv = numeral(line.ask(":TIMebase:MAIN:SCALe?"))
            else:
                word = line.ask("SAST?").upper().replace("SAST ", "")
                on = [line.ask(f"C{n}:TRA?").upper().endswith("ON") for n in self._numbers(s)]
                tdiv = numeral(line.ask("TDIV?"))
            says = {"TD": "Triggered", "TRIG'D": "Triggered", "WAIT": "Waiting for a trigger", "READY": "Waiting for a trigger", "ARM": "Waiting for a trigger", "RUN": "Running", "AUTO": "Running, no trigger",
                    "ROLL": "Rolling", "STOP": "Stopped"}.get(word, word.title()[:20])
            return {"state": says, "stopped": word == "STOP", "on": on, "tdiv": tdiv}
        return self.talk(ident, work)

    @staticmethod
    def _numbers(s: dict) -> range:
        """The channels it has: the last digit of the model says 2 or 4 on all of them."""
        m = re.search(r"(\d+)", s["model"])
        return range(1, 5 if m and m[1][-1] == "4" else 3)

    def screen(self, ident: str) -> tuple[bytes, str]:
        def work(line: Line, s: dict) -> bytes:
            if s["kind"] == "rigol":
                got = line.block(":DISPlay:DATA? ON,OFF,PNG" if s["family"] == "z" else ":DISPlay:DATA? PNG")
                line.tail()
                return got
            line.write("SCDP")                # a BMP with nothing in front: its own header says how long it is
            head = line.read(6)
            size = int.from_bytes(head[2:6], "little")
            if head[:2] != b"BM" or not 100 < size <= MOST_BLOCK:
                raise BenchError("The oscilloscope did not send its screen. Try again.")
            got = head + line.read(size - 6)
            line.tail()
            return got
        got = self.talk(ident, work)
        kind = "image/png" if got[:4] == b"\x89PNG" else "image/bmp" if got[:2] == b"BM" else "image/jpeg" if got[:2] == b"\xff\xd8" else ""
        if not kind:
            raise BenchError("The oscilloscope sent its screen in a form this tool cannot show.")
        return got, kind

    def measures(self, ident: str, ch: int) -> dict:
        n = int(choice(ch, (1, 2, 3, 4), "The channel"))

        def work(line: Line, s: dict) -> dict:
            out = {}
            for key, word in MEASURES[s["kind"]].items():
                if s["kind"] == "rigol":
                    v = numeral(line.ask(f":MEASure:ITEM? {word},CHANnel{n}"))
                    v = v * 100 if v is not None and key == "duty" else v
                else:
                    said = line.ask(f"C{n}:PAVA? {word}").split(",", 1)
                    v = numeral(said[1]) if len(said) == 2 and "*" not in said[1] else None
                out[key] = v
            return out
        return self.talk(ident, work)

    def waveform(self, ident: str, channels: list[int], deep: bool = False):
        """What is on its screen (or, stopped, in its memory) as a capture for the page's own tools. At most two channels."""
        import numpy as np
        from .capture import Kept

        def rigol(line: Line, s: dict, n: int):
            line.write(f":WAVeform:SOURce CHANnel{n}")
            line.write(f":WAVeform:MODE {'RAW' if deep else 'NORMal'}")
            wide = s["family"] == "dho"
            line.write(f":WAVeform:FORMat {'WORD' if wide else 'BYTE'}")
            pre = line.ask(":WAVeform:PREamble?").split(",")
            if len(pre) < 10:
                raise BenchError("The oscilloscope did not say how to read its waveform. Try again.")
            try:
                points, dt, t0, dy, y0, yref = int(float(pre[2])), float(pre[4]), float(pre[5]), float(pre[7]), float(pre[8]), float(pre[9])
            except ValueError:
                raise BenchError("The oscilloscope did not say how to read its waveform. Try again.") from None
            if not dt or not dy:
                raise BenchError(f"Channel {n} has no waveform yet.")
            parts, size = [], 2 if wide else 1
            if deep:
                depth = numeral(line.ask(":ACQuire:MDEPth?")) or points
                first, last, most = 1, int(min(depth, MOST_POINTS)), 125_000 if wide else 250_000
                while first <= last:
                    line.write(f":WAVeform:STARt {first}")
                    line.write(f":WAVeform:STOP {min(last, first + most - 1)}")
                    got = line.block(":WAVeform:DATA?")
                    line.tail()
                    if not got:
                        break
                    parts.append(got)
                    first += len(got) // size
            else:
                line.write(":WAVeform:STARt 1")
                line.write(f":WAVeform:STOP {1000 if wide else 1200}")
                parts.append(line.block(":WAVeform:DATA?"))
                line.tail()
            raw = b"".join(parts)
            x = np.frombuffer(raw[:len(raw) // size * size], "<u2" if wide else np.uint8)
            # :MATH and long records can be short of what was asked; what came is what counts.
            return x, dt, t0, dy, -(y0 + yref) * dy

        def siglent(line: Line, s: dict, n: int):
            vdiv, off = numeral(line.ask(f"C{n}:VDIV?")), numeral(line.ask(f"C{n}:OFST?"))
            tdiv, rate, count = numeral(line.ask("TDIV?")), numeral(line.ask("SARA?")), numeral(line.ask(f"SANU? C{n}")) or 0
            if None in (vdiv, off, tdiv, rate) or not rate:
                raise BenchError("The oscilloscope did not say how to read its waveform. Try again.")
            sparse = max(1, math.ceil(count / (MOST_POINTS if deep else 20_000)))
            line.write(f"WFSU SP,{sparse},NP,0,FP,0")
            try:
                raw = line.block(f"C{n}:WF? DAT2")
                line.tail()
            finally:
                line.write("WFSU SP,0,NP,0,FP,0")
            x = (np.frombuffer(raw, np.int8).astype(np.int16) + 128).astype(np.uint8)
            k = vdiv / 25
            return x, sparse / rate, -7 * tdiv, k, -128 * k - off

        def work(line: Line, s: dict):
            if deep and s["kind"] == "rigol" and line.ask(":TRIGger:STATus?").upper() != "STOP":
                raise BenchError("Its memory can only be read while it is stopped. Press Run/Stop on it first.")
            return s, [(rigol if s["kind"] == "rigol" else siglent)(line, s, n) for n in channels]
        channels = [int(choice(c, (1, 2, 3, 4), "The channel")) for c in channels[:2]]
        if not channels:
            raise BenchError("Choose a channel.")
        s, got = self.talk(ident, work)
        if any(g[0].size < 2 for g in got):
            raise BenchError("The oscilloscope sent no waveform. Is the channel switched on?")
        _, dt, t0, _, _ = got[0]
        data, k, b = [g[0] for g in got] + [None] * (2 - len(got)), [g[3] for g in got] + [1.0] * (2 - len(got)), [g[4] for g in got] + [0.0] * (2 - len(got))
        c = Kept(data, 0, rate=1 / dt, k=k, b=b, channels=[d is not None for d in data], trig=-t0 / dt, source=s["name"], triggered=True)
        c.bits = 16 if data[0].dtype != np.uint8 else 8
        c.bench = channels
        return c

    # ---------- Its keys ----------

    def press(self, ident: str, key: str) -> dict:
        s = self.get(ident)
        choice(key, tuple(KEYS["rigol"]), "The key")
        self.allowed()

        def work(line: Line, s: dict) -> None:
            for part in KEYS[s["kind"]][key].split(";"):
                line.write(part)
        self.talk(ident, work)
        time.sleep(0.1)
        return self.status(ident) if s else {}


def view_for(c) -> dict:
    """Settings under which a capture from a bench scope fills the picture."""
    import numpy as np
    from .rules import TDIVS, VDIVS, at_least
    lo, hi = c.span
    ch = []
    on = [i for i in (0, 1) if c.on[i]]
    for i in (0, 1):
        if not c.on[i]:
            ch.append({"on": False})
            continue
        v = c.volts(i, lo, hi)
        top, low = float(np.max(v)), float(np.min(v))
        vdiv = at_least(max(top - low, 0.05) / (6 if len(on) == 1 else 3.4), [x * m for m in (1, 10, 100) for x in VDIVS])
        probe = next((p for p in (1, 10, 100) if vdiv <= 5 * p), 100)
        centre = 0.0 if len(on) == 1 else (2.0 if i == on[0] else -2.0)
        ch.append({"on": True, "probe": probe, "vdiv": vdiv, "pos": round((centre - (top + low) / 2 / vdiv) * 2) / 2, "coupling": "dc"})
    span = (hi - lo) / c.rate
    middle = ((lo + hi) / 2 - c.trig) / c.rate
    return {"ch": ch, "tdiv": at_least(span / 12.5, TDIVS), "pos": middle if abs(middle) > span * 0.02 else 0.0}


# ---------- Finding them ----------

def discover(wait: float = 2.0) -> list[dict]:
    """Instruments that announce themselves over multicast DNS as LXI ones do (_lxi._tcp and _scpi-raw._tcp). One question to
    the network, and whoever is there answers; no address is tried."""
    names = ("_lxi._tcp.local", "_scpi-raw._tcp.local")
    ask = b"\0\0\0\0" + len(names).to_bytes(2, "big") + b"\0" * 6
    for n in names:
        ask += b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0\0\x0c\x80\x01"
    found: dict[str, dict] = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.3)
            s.sendto(ask, ("224.0.0.251", 5353))
            end = time.monotonic() + wait
            while time.monotonic() < end and len(found) < 40:
                try:
                    data, (host, _) = s.recvfrom(9000)
                except TimeoutError:
                    continue
                label = re.search(rb"([ -~]{3,60})\x04_(?:lxi|scpi)", data)
                found.setdefault(host, {"host": host, "name": (label[1].decode("ascii", "replace").strip(" .\x00") if label else host)[:60]})
    except OSError:
        raise BenchError("This device is not on a network.") from None
    return list(found.values())
