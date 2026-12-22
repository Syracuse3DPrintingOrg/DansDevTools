"""What is on this wire? Listens, and only listens, until it can say.

On a serial port it waits for traffic, reads the same traffic at one line
setting after another and runs every decoder on what each gave. A setting is
right when frames pass their checksums, which noise hardly ever does. On a CAN
interface it tries the bitrates instead, listen-only, and then looks at which
identifiers go by.

Nothing is ever written to the port. The result is a sentence, how sure it is,
the evidence, and sources ready to be added.
"""

from __future__ import annotations

import fcntl
import re
import struct
import threading
import time

from benchkit.modbus import RtuSplitter

from . import match
from .canlink import LinkError
from .config import CAN_IFACE, SERIAL_PATH
from .decoders import CAN, build_stream, j1939, obd
from .decoders.nmea import parse as nmea_parse
from .words import SOURCE_ADDRESS, and_list

# The line settings to try, the usual ones first. Seven data bits need no setting of their
# own: 7E1 is as long as 8N1, so they are read out of the 8N1 capture.
SETTINGS = [(9600, "N"), (19200, "E"), (115200, "N"), (19200, "N"), (9600, "E"), (4800, "N"), (38400, "N"),
            (57600, "N"), (2400, "N"), (1200, "N"), (38400, "E"), (115200, "E"), (57600, "E"), (250000, "N"),
            (230400, "N"), (9600, "O"), (19200, "O"), (4800, "E"), (2400, "E"), (1200, "E"), (38400, "O"),
            (115200, "O"), (460800, "N"), (921600, "N"), (14400, "N"), (500000, "N"), (1000000, "N"), (600, "N"),
            (300, "N")]
CAN_ORDER = [500000, 250000, 125000, 1000000, 100000, 50000, 83333, 33333, 800000, 20000, 10000]
PARITY_WORDS = {"N": "no parity", "E": "even parity", "O": "odd parity"}
NAMES = {"modbus-rtu": "Modbus RTU", "nmea": "a GPS or other NMEA 0183 device", "vedirect": "a Victron VE.Direct port",
         "sdi12": "SDI-12 sensors", "dmx": "DMX512 lighting", "lines": "plain text", "raw": "something this tool does not know"}
SURE, LIKELY, MAYBE = 0.9, 0.7, 0.4
ENOUGH = 3000        # bytes at one setting
IDLE = 0.004         # a gap this long ends a frame, at least
TIOCGICOUNT = 0x545D


def sure_words(score: float) -> str:
    return "Sure" if score >= SURE else "Very likely" if score >= LIKELY else "Perhaps" if score >= MAYBE else "A guess"


def strip_parity(data: bytes, parity: str) -> tuple[bytes, float]:
    """7-bit characters with parity, read as 8N1: the characters, and the share whose top bit is right."""
    odd = parity == "O"
    right = sum((bin(b).count("1") % 2 == 1) == odd for b in data)
    return bytes(b & 0x7F for b in data), right / len(data) if data else 0.0


def bursts(chunks: list[tuple[float, bytes]], gap: float) -> list[bytes]:
    out: list[bytearray] = []
    last = None
    for ts, data in chunks:
        if last is None or ts - last > gap:
            out.append(bytearray())
        out[-1] += data
        last = ts
    return [bytes(b) for b in out]


def _checked(good: int, bits: int, covered: float) -> float:
    """How sure a decoder is: how many checksums passed, how strong they are, and how much of the traffic they explain.

    The same garbage comes round every time a master repeats itself, and may pass by luck each time, so frames that
    explain next to nothing of what was heard count for little however many they are."""
    evidence = min(1.0, good * bits / 40)
    return evidence * (0.2 + 0.8 * min(1.0, 1.1 * covered))


def score(chunks: list[tuple[float, bytes]], baud: int, parity: str, frames: dict | None = None) -> list[dict]:
    """What the bytes heard at one setting look like, best first: [{"decoder", "score", "good", "covered", "bytesize", "parity"}]."""
    data = b"".join(c for _, c in chunks)[:ENOUGH * 2]
    if not data:
        return []
    out = []

    def add(decoder: str, value: float, good: int, covered: float, **more) -> None:
        if value > 0:
            out.append({"decoder": decoder, "score": round(min(value, 0.99), 3), "good": good, "covered": round(covered, 3),
                        "bytesize": 8, "parity": parity, **more})

    split, ok, n = RtuSplitter(), 0, 0
    for burst in bursts(chunks, 0.05):
        for fr in split.feed(burst):
            if fr["kind"] == "frame":
                ok, n = ok + 1, n + len(bytes.fromhex(fr["bytes"]))
        split.buf.clear()  # a frame does not straddle a gap
    add("modbus-rtu", _checked(ok, 16, n / len(data)), ok, n / len(data))

    lines = [x for x in re.split(rb"[\r\n]+", data) if x]
    good = [x for x in lines if x[:1] in b"$!" and b"*" in x and nmea_parse(x.decode("latin-1"))["ok"]]
    if good:
        covered = sum(len(x) + 2 for x in good) / len(data)
        add("nmea", _checked(len(good), 8 + 8, min(1.0, covered)), len(good), min(1.0, covered))

    try:
        ve = build_stream("vedirect")
        ve.feed(b"\n")  # not at a block's start, so a first half block is not called damaged
        blocks = [i for i in ve.feed(data) if i["ok"]]
        # A block's bytes are not kept, so the share is taken from the text that came through.
        covered = min(1.0, sum(len(b["bytes"].split()) + 12 for b in blocks) / len(data)) if blocks else 0
        add("vedirect", _checked(2 * len(blocks), 16, covered), len(blocks), covered)
    except ValueError:
        pass

    for fid, defn in (frames or {}).items():
        cs = defn["checksum"]
        if cs["type"] == "none" or not (defn["framing"]["start"] or defn["framing"]["length_offset"] is not None):
            continue
        dec = build_stream(f"custom:{fid}", None, None, frames)
        items = [i for _, c in chunks for i in dec.feed(c)]
        passed = [i for i in items if i["ok"]]
        covered = sum(len(i["bytes"].split()) for i in passed) / len(data)
        # A start byte that also has to be there counts for something beside the checksum.
        add(f"custom:{fid}", _checked(len(passed), 8 * cs["size"] + 4 * len(defn["framing"]["start"]), min(1.0, covered)),
            len(passed), min(1.0, covered))

    if baud == 250000 and parity == "N":
        packets = lighting(bursts(chunks, IDLE))
        if packets:
            add("dmx", 0.75 if packets > 5 else 0.6, packets, 1.0, stopbits=2)

    if parity == "N":
        for p7 in ("E", "O"):
            text, right = strip_parity(data, p7)
            asked = re.findall(rb"[0-9A-Za-z?][A-Z]{0,2}\d?!", text)
            if right > 0.97 and any(b & 0x80 for b in data):
                if baud == 1200 and asked:
                    add("sdi12", min(0.95, 0.6 + 0.1 * len(asked)), len(asked), 1.0, bytesize=7, parity=p7)
                elif text_share(text) > 0.97 and len(text) >= 12 and len(set(text)) > 4:
                    add("lines", min(0.85, 0.5 + len(text) / 400), text.count(b"\n"), 1.0, bytesize=7, parity=p7)
    share = text_share(data)
    if share > 0.9 and len(data) >= 6 and len(set(data)) > 4:
        # Random bytes are text about two times in five, so a run of nothing but text is strong evidence.
        add("lines", (0.45 + 0.4 * min(1.0, len(data) / 80)) * (share - 0.5) * 2 * (1 if re.search(rb"[\r\n]", data) else 0.7),
            data.count(b"\n"), share)
    return sorted(out, key=lambda x: -x["score"])


def lighting(heard: list[bytes]) -> int:
    """How many DMX512 packets these bursts are, or 0 when they are something else.

    DMX has no checksum, and a slower line read at 250000 baud looks a little like it: each of its bits is a long
    low or high, which reads as 0 or as a byte with a single edge in it (C0, E0 up to FE), in bursts as regular as
    whoever is asking. So nearly every packet has to start with 0 and be one length, and they have to hold values such a
    line hardly gives, or be a whole universe of 512 channels when every lamp is off or full on."""
    whole = [b for b in heard[1:] if len(b) >= 25 and b[0] == 0]  # the first may have been cut into
    if len(whole) < 3 or len(whole) < 0.8 * (len(heard) - 1):
        return 0
    size = max({len(b) for b in whole}, key=[len(b) for b in whole].count)
    same = [b for b in whole if len(b) == size]
    if len(same) < 0.8 * len(whole):
        return 0
    data = b"".join(same)
    edges = sum(b in (0xC0, 0xE0, 0xF0, 0xF8, 0xFC, 0xFE) for b in data)
    real = sum(b not in (0, 0xFF) for b in data) - edges
    return len(same) if size == 513 or real > edges else 0


def text_share(data: bytes) -> float:
    return sum(32 <= b < 127 or b in (9, 10, 13) for b in data) / len(data) if data else 0.0


def line_errors(port) -> tuple[int, int] | None:
    """Framing and parity errors the port has counted, for drivers that count them (TIOCGICOUNT)."""
    try:
        buf = fcntl.ioctl(port.fileno(), TIOCGICOUNT, b"\0" * 80)
    except (OSError, AttributeError, TypeError, ValueError):
        return None
    counts = struct.unpack("20i", buf)
    return counts[6], counts[8]


def check_parity_too(port) -> None:
    """Have the kernel turn a byte with wrong parity into 0. pyserial leaves that off, and then even and odd read alike."""
    try:
        import termios

        attrs = termios.tcgetattr(port.fileno())
        attrs[0] |= termios.INPCK
        termios.tcsetattr(port.fileno(), termios.TCSANOW, attrs)
    except Exception:  # noqa: BLE001 - not a real port, or a driver that refuses: E and O then stay alike
        pass


class Identify:
    """One listening run at a time. start() returns at once; the page polls status()."""

    def __init__(self, manager) -> None:
        self.manager = manager
        self.lock = threading.Lock()
        self.stop_now = threading.Event()
        self.thread: threading.Thread | None = None
        self.state: dict = {"running": False}
        self.wait_s, self.dwell_min, self.dwell_max, self.can_dwell = 25.0, 0.9, 5.0, 1.2
        self.enough = ENOUGH

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, port: str, loan=None) -> dict:
        serial, can = bool(SERIAL_PATH.match(port)) and ".." not in port, bool(CAN_IFACE.match(port))
        if not serial and not can:
            raise ValueError("Choose a port from the list.")
        with self.lock:
            if self.running():
                raise RuntimeError("It is already listening. Stop that first.")
            self.stop_now.clear()
            self.state = {"running": True, "port": port, "phase": "opening", "says": "Opening the port", "started": time.time(),
                          "done": 0, "total": len(SETTINGS) if serial else len(CAN_ORDER), "tries": [], "bytes": 0}
            self.thread = threading.Thread(target=self._run, args=(port, serial, loan), name="identify", daemon=True)
            self.thread.start()
        return self.status()

    def stop(self) -> None:
        self.stop_now.set()
        if self.thread:
            self.thread.join(6)

    def status(self) -> dict:
        return dict(self.state)

    def _say(self, **changes) -> None:
        self.state = {**self.state, **changes}

    def _run(self, port: str, serial: bool, loan) -> None:
        try:
            result = self._serial(port) if serial else self._can(port)
            if self.stop_now.is_set() and not result.get("proposals"):
                result = {"kind": "stopped", "title": "Stopped", "text": "Nothing was decided.", "proposals": []}
        except Exception as err:  # noqa: BLE001 - whatever the port did, the page gets a sentence
            from .plain import error

            says = error({"type": "serial" if serial else "can", "port": port, "interface": port, "tcp_port": 0}, str(err) or err.__class__.__name__)
            result = {"kind": "error", "title": says["title"], "text": says["text"], "proposals": []}
        finally:
            if loan is not None:
                loan.restore()
        self._say(running=False, phase="done", result=result, finished=time.time())

    # Serial -------------------------------------------------------------------

    def _listen(self, port, seconds: float) -> list[tuple[float, bytes]]:
        chunks, n, end = [], 0, time.monotonic() + seconds
        while time.monotonic() < end and n < self.enough and not self.stop_now.is_set():
            data = port.read(4096)
            if data:
                chunks.append((time.monotonic(), bytes(data)))
                n += len(data)
        return chunks

    def _serial(self, path: str) -> dict:
        from .sources.streams import open_serial

        opener = self.manager.openers.get("serial", open_serial)
        cfg = {"port": path, "baud": 9600, "bytesize": 8, "parity": "N", "stopbits": 1}
        port = opener(cfg, 0.01)
        try:
            return self._sweep(port, path)
        finally:
            try:
                port.close()
            except Exception:  # noqa: BLE001
                pass

    def _sweep(self, port, path: str) -> dict:
        self._say(phase="waiting", says="Waiting for something to be said on the line")
        first = self._wait(port)
        if not first:
            return {"kind": "silent", "title": "Nothing was heard", "proposals": [],
                    "text": f"The line stayed silent for {round(self.wait_s)} seconds. Any traffic would have shown, even at "
                            "the wrong speed. Either nobody is talking, or the wires are not on the right terminals: check "
                            "A, B and ground, and that the devices are on. A meter with no controller only talks when it is "
                            "asked, so search for Modbus devices instead."}
        # How long to stay at each setting: long enough for the slowest rhythm heard so far.
        times = [ts for ts, _ in first]
        longest = max((b - a for a, b in zip(times, times[1:])), default=0.0)
        dwell = min(self.dwell_max, max(self.dwell_min, 1.4 * longest))
        best: list[dict] = []
        quiet: list[tuple[int, str]] = []
        clean: list[dict] = []   # settings where the port counted no wrong bits
        counts = False           # whether this port counts them at all: some drivers never do
        self._say(phase="trying", dwell=round(dwell, 1))
        for i, (baud, parity) in enumerate(SETTINGS):
            if self.stop_now.is_set():
                break
            self._say(done=i, says=f"Trying {baud} baud, {PARITY_WORDS[parity]}")
            found = self._try(port, baud, parity, dwell)
            if found is None:
                quiet.append((baud, parity))
                continue
            counts = counts or bool(found["wrong"])
            if found["wrong"] == 0 and found["bytes"] >= 40 and not found["looks"]:
                clean.append({"decoder": "raw", "score": 0.35, "good": 0, "covered": 0, "bytesize": 8, "parity": parity,
                              "baud": baud, "bytes": found["bytes"]})
            best = sorted(best + found["looks"], key=lambda x: -x["score"])[:6]
            if best and best[0]["score"] >= SURE:
                break
        # Settings the line happened to be quiet at get a second, longer look when nothing is sure yet.
        if (not best or best[0]["score"] < LIKELY) and not self.stop_now.is_set():
            for baud, parity in quiet[:8]:
                if self.stop_now.is_set():
                    break
                self._say(says=f"Going back to {baud} baud, {PARITY_WORDS[parity]}")
                found = self._try(port, baud, parity, min(self.dwell_max, 2 * dwell))
                if found:
                    best = sorted(best + found["looks"], key=lambda x: -x["score"])[:6]
                    if best and best[0]["score"] >= SURE:
                        break
        self._say(done=len(SETTINGS))
        if counts and (not best or best[0]["score"] < MAYBE):
            best = clean[:1] + best
        return self._tell(port, path, best, dwell)

    def _wait(self, port) -> list[tuple[float, bytes]]:
        end = time.monotonic() + self.wait_s
        while time.monotonic() < end and not self.stop_now.is_set():
            data = port.read(4096)
            if data:
                now = time.monotonic()
                self._say(phase="rhythm", says="Something is talking. Listening to how often")
                got = [(now, bytes(data))] + self._listen(port, min(3.0, self.dwell_max))
                self._say(bytes=sum(len(d) for _, d in got))
                return got
            self._say(left=max(0, round(end - time.monotonic())))
        return []

    def _set(self, port, baud: int, parity: str, bytesize: int = 8, stopbits: float = 1) -> None:
        port.baudrate, port.parity, port.bytesize, port.stopbits = baud, parity, bytesize, stopbits
        check_parity_too(port)
        flush = getattr(port, "reset_input_buffer", None)
        if flush:
            flush()

    def _try(self, port, baud: int, parity: str, dwell: float) -> dict | None:
        """Listen at one setting. None when nothing was said meanwhile."""
        self._set(port, baud, parity)
        before = line_errors(port)
        chunks = self._listen(port, dwell)
        n = sum(len(d) for _, d in chunks)
        if not n:
            self.state["tries"].append({"baud": baud, "parity": parity, "bytes": 0, "look": "Quiet", "score": 0})
            return None
        after = line_errors(port)
        looks = score(chunks, baud, parity, self.manager.frames)
        wrong = (after[0] - before[0] + after[1] - before[1]) / n if before and after else None
        for x in looks:
            x.update(baud=baud, bytes=n)
        if wrong is not None:
            if wrong > 0.05 and looks and looks[0]["decoder"] in ("lines", "dmx"):
                looks = []  # by accident: neither has a checksum, and the port itself says the bits do not fit
        top = looks[0] if looks else None
        self.state["tries"].append({"baud": baud, "parity": parity, "bytes": n, "score": top["score"] if top else 0,
                                    "look": self._name(top["decoder"]) if top and top["score"] >= MAYBE else "Makes no sense"})
        self._say(bytes=self.state["bytes"] + n)
        return {"looks": looks, "wrong": wrong, "bytes": n}

    def _name(self, decoder: str) -> str:
        if decoder.startswith("custom:"):
            defn = self.manager.frames.get(decoder[7:])
            return defn["title"] if defn else decoder[7:]
        return NAMES.get(decoder, decoder)

    def _tell(self, port, path: str, best: list[dict], dwell: float) -> dict:
        best = [x for x in best if x["score"] >= MAYBE or x["decoder"] == "raw"]
        if not best:
            return {"kind": "unknown", "title": "Something is talking, but nothing fits", "sure": "", "score": 0,
                    "text": "Bytes arrived at every setting, and none of them made whole frames of a protocol this tool "
                            "knows. If A and B are swapped every byte is wrong, so swap them and listen again. Otherwise "
                            "add the port as raw bytes and look at what comes.",
                    "proposals": [{"title": "Raw Bytes at 9600 Baud", "cfg": self._cfg(path, {"decoder": "raw", "baud": 9600, "parity": "N", "bytesize": 8}, {})}]}
        top = best[0]
        more = self._details(port, top, max(dwell, 1.5)) if not self.stop_now.is_set() else {}
        settings = f"{top['baud']} baud, {PARITY_WORDS[top['parity']]}" + (f", {top['bytesize']} data bits" if top["bytesize"] != 8 else "")
        text = f"This looks like {self._name(top['decoder'])} at {settings}."
        if top["decoder"] == "raw":
            text = (f"The bits fit {settings}, but the bytes are no protocol this tool knows. Add it as raw bytes, or "
                    "describe its frames in a frame definition.")
        if more.get("says"):
            text += " " + more["says"]
        proof = {"modbus-rtu": f"{top['good']} frames passed their CRC", "nmea": f"{top['good']} sentences passed their checksum",
                 "vedirect": f"{top['good']} blocks passed their checksum", "dmx": f"{top['good']} packets of the same length",
                 "sdi12": f"{top['good']} commands with the right parity", "lines": "Nearly every byte is text",
                 "raw": "The port counted no framing errors"}.get(top["decoder"], f"{top['good']} frames passed their checksum")
        if top["covered"] and top["decoder"] not in ("lines", "raw", "sdi12"):
            proof += f", {round(top['covered'] * 100)} % of the bytes"
        proposals = [{"title": self._title(top), "cfg": self._cfg(path, top, more), "sure": sure_words(top["score"])}]
        for x in best[1:]:
            if x["score"] >= MAYBE and (x["decoder"], x["baud"]) not in [(p["cfg"]["decoder"] if "decoder" in p["cfg"] else "modbus-rtu", p["cfg"]["baud"]) for p in proposals]:
                proposals.append({"title": self._title(x), "cfg": self._cfg(path, x, {}), "sure": sure_words(x["score"])})
        return {"kind": "found", "title": self._title(top), "text": text, "sure": sure_words(top["score"]), "score": top["score"],
                "proof": proof + ".", "units": more.get("units", []), "proposals": proposals[:3]}

    def _title(self, look: dict) -> str:
        name = {"modbus-rtu": "Modbus RTU", "nmea": "GPS (NMEA 0183)", "vedirect": "Victron VE.Direct", "sdi12": "SDI-12",
                "dmx": "DMX512", "lines": "Text", "raw": "Raw Bytes"}.get(look["decoder"], self._name(look["decoder"]))
        return f"{name} at {look['baud']} Baud"

    def _cfg(self, path: str, look: dict, more: dict) -> dict:
        line = {"port": path, "baud": look["baud"], "parity": look["parity"], "bytesize": look["bytesize"],
                "stopbits": look.get("stopbits", 1)}
        if look["decoder"] == "modbus-rtu":
            return {"type": "modbus-sniff", "name": "Modbus Line", **line,
                    "unit_maps": {str(u["unit"]): u["map"]["id"] for u in more.get("units", [])
                                  if u.get("map") and 1 <= u["unit"] <= 247}}
        name = {"nmea": "GPS", "vedirect": "Solar Charger", "sdi12": "SDI-12 Sensors", "dmx": "Lighting",
                "lines": "Serial Text", "raw": "Serial Port"}.get(look["decoder"], self._name(look["decoder"])[:60])
        return {"type": "serial", "name": name, **line, "decoder": look["decoder"]}

    def _details(self, port, look: dict, dwell: float) -> dict:
        """A little longer at the right setting: who is talking, and what they are."""
        if look["decoder"] != "modbus-rtu":
            return {}
        self._say(phase="details", says="Listening for who is talking")
        self._set(port, look["baud"], look["parity"], look["bytesize"])
        dec = build_stream("modbus-rtu")
        blocks: dict[int, dict] = {}
        for _, data in self._listen(port, 2 * dwell):
            for item in dec.feed(data):
                f = item["fields"]
                if not item["ok"] or "unit" not in f:
                    continue
                unit = blocks.setdefault(f["unit"], {"asked": 0, "answered": 0, "refused": 0, "blocks": {}})
                if f.get("role") == "request":
                    unit["asked"] += 1
                elif item["faults"]:
                    unit["answered"], unit["refused"] = unit["answered"] + 1, unit["refused"] + 1
                else:
                    unit["answered"] += 1
                    asked = item.get("asked")
                    if asked and asked["table"] in ("holding", "input"):
                        raw = bytes.fromhex(item["bytes"].replace(" ", ""))[3:-2]
                        unit["blocks"][(asked["table"], asked["address"])] = [raw[i] << 8 | raw[i + 1] for i in range(0, len(raw) - 1, 2)]
        units = []
        for n, u in sorted(blocks.items()):
            maps = match.from_blocks(self.manager.maps, [(t, a, v) for (t, a), v in u["blocks"].items()], "rtu")
            units.append({"unit": n, "answers": u["answered"] > 0, "map": maps[0] if maps else None})
        talking = [str(u["unit"]) for u in units if u["answers"]]
        silent = [str(u["unit"]) for u in units if not u["answers"]]
        says = ""
        if talking:
            says = f"Unit{'s' if len(talking) > 1 else ''} {and_list(talking)} {'are' if len(talking) > 1 else 'is'} talking."
        if silent:
            says += f" Unit{'s' if len(silent) > 1 else ''} {and_list(silent)} {'are' if len(silent) > 1 else 'is'} asked and did not answer."
        for u in units:
            if u["map"]:
                says += f" Unit {u['unit']} {'is' if u['map']['sure'] else 'looks like'} a{'n' if u['map']['title'][0] in 'AEIOU' else ''} {u['map']['title']}."
        return {"units": units, "says": says.strip()}

    # CAN ----------------------------------------------------------------------

    def _can(self, iface: str) -> dict:
        from .sources.can import open_can, to_dict

        opener = self.manager.openers.get("can")
        link = self.manager.canlink
        order = CAN_ORDER if link else [0]
        self._say(total=len(order))
        for i, bitrate in enumerate(order):
            if self.stop_now.is_set():
                break
            self._say(done=i, phase="trying", says=f"Trying {bitrate // 1000} kbit/s" if bitrate else "Listening on the bus")
            if bitrate:
                try:
                    link.up(iface, bitrate, True)
                except LinkError as err:
                    if "does not exist" in str(err):
                        raise
                    self.state["tries"].append({"baud": bitrate, "parity": "", "bytes": 0, "score": 0, "look": "The adapter refused it"})
                    continue
            bus = opener({"interface": iface}) if opener else open_can({"interface": iface}, self.manager.root)
            try:
                good, bad = self._hear(bus, to_dict, self.can_dwell if bitrate else 5.0)
            finally:
                bus.shutdown()
            looks = "Frames" if good else "Only errors" if bad else "Quiet"
            self.state["tries"].append({"baud": bitrate, "parity": "", "bytes": len(good), "score": 1.0 if good and bad < len(good) else 0, "look": looks})
            if len(good) >= 2 and bad <= len(good):
                return self._tell_can(iface, bitrate, good)
        heard = any(t["look"] == "Only errors" for t in self.state["tries"])
        text = ("Something is on the bus, but no frame came through whole at any bitrate. Check CAN high and low, and the two "
                "120 ohm resistors." if heard else
                "No frame came by at any bitrate. A car's bus sleeps with the ignition off. Check CAN high, low and ground.")
        if not link:
            text = ("Nothing was heard at the bitrate the interface is set to. This tool may not change the bitrate on this "
                    "device: install it again to give it that right.")
        return {"kind": "silent", "title": "Nothing made sense" if heard else "Nothing was heard", "text": text, "proposals": []}

    def _hear(self, bus, to_dict, seconds: float) -> tuple[list[dict], int]:
        good, bad, end = [], 0, time.monotonic() + seconds
        while time.monotonic() < end and len(good) < 2000 and not self.stop_now.is_set():
            msg = bus.recv(0.05)
            if msg is None:
                continue
            m = to_dict(msg)
            if m["error"]:
                bad += 1
            else:
                good.append(m)
        return good, bad

    def _tell_can(self, iface: str, bitrate: int, msgs: list[dict]) -> dict:
        kind, value, says = classify_can(msgs)
        rate = f"{bitrate / 1000:g} kbit/s" if bitrate else "the bitrate the interface is set to"
        name = {"j1939": "SAE J1939, as trucks and heavy machines use", "obd2": "a car answering a scan tool (OBD-II)",
                "canopen": "CANopen, as industrial machines use", "can-raw": "a CAN bus of the maker's own"}[kind]
        cfg = {"type": "can", "name": {"j1939": "Truck Bus", "obd2": "Car Bus", "canopen": "CANopen Bus"}.get(kind, "CAN Bus"),
               "interface": iface, "bitrate": bitrate, "listen_only": True, "decoder": kind}
        proposals = [{"title": f"{CAN[kind]} on {iface}", "cfg": cfg, "sure": sure_words(value)}]
        if kind != "can-raw":
            proposals.append({"title": f"Raw CAN Frames on {iface}", "cfg": {**cfg, "name": "CAN Bus", "decoder": "can-raw"}, "sure": "Sure"})
        return {"kind": "found", "title": f"{CAN[kind]} at {rate}", "text": f"This looks like {name}, at {rate}. {says}".strip(),
                "sure": sure_words(value), "score": value, "proof": f"{len(msgs)} frames arrived whole.", "units": [], "proposals": proposals}


def classify_can(msgs: list[dict]) -> tuple[str, float, str]:
    """Which protocol a set of frames is: (decoder, how sure, a sentence)."""
    n = len(msgs)
    ids = {(m["id"], bool(m["ext"])) for m in msgs}
    ext = [m for m in msgs if m["ext"]]
    if len(ext) > n * 0.6:
        split = [j1939.split_id(m["id"]) for m in ext]
        known = sum(s["pgn"] in j1939.PGNS for s in split) / len(ext)
        if known >= 0.15:
            who = sorted({s["sa"] for s in split})
            names = [SOURCE_ADDRESS.get(a, f"address {a}") for a in who]
            return "j1939", round(min(0.99, 0.6 + known), 2), f"Talking: {and_list([x[:1].lower() + x[1:] for x in names[:5]])}."
        if any(obd.is_reply_id(m["id"], True) for m in ext):
            return "obd2", 0.85, ""
        return "can-raw", 0.95, f"{len(ids)} different identifiers, 29 bits long."
    if any(obd.is_reply_id(i, e) for i, e in ids) and any(obd.is_request_id(i, e) for i, e in ids):
        return "obd2", 0.9, "A scan tool is asking and the car answers."
    beats = {m["id"] & 0x7F for m in msgs if not m["ext"] and 0x701 <= m["id"] <= 0x77F and len(m["data"]) == 1
             and m["data"][0] & 0x7F in (0, 4, 5, 0x7F)}
    if beats:
        nodes = sorted(beats)
        return "canopen", 0.95 if len(nodes) > 1 else 0.85, \
            f"Node{'s' if len(nodes) > 1 else ''} {and_list([str(x) for x in nodes[:8]])} {'send' if len(nodes) > 1 else 'sends'} a heartbeat."
    return "can-raw", 0.95, f"{len(ids)} different identifiers."

