"""Cars through an ELM327, or something that says it is one, over its serial text protocol.

Same ask() as isotp.Asker, so the rest of the tool does not know which one it has.

Sources: the ELM327 data sheet (ELM327DSL, version 2.3, Elm Electronics 2020) for
commands, replies and errors (pages 10 to 47 and 91 to 95); "ELM327 AT Commands",
Elm Electronics 2010, for the version each command came with, which is how a copy
gives itself away; the OBDLink Family Reference (FRPM) for ST commands.

What a copy cannot do is not guessed from its price: it claims a version, and is
asked for things every real one of that version has.
"""

from __future__ import annotations

import re
import time

from .isotp import Answer, Unit, unit_of

# Versions Elm Electronics released (data sheet, version history). 1.4a and 1.5 were never made.
RELEASED = ("1.0", "1.0a", "1.1", "1.2", "1.2a", "1.3", "1.3a", "1.4", "1.4b", "2.0", "2.1", "2.2", "2.3")
# Harmless commands, and the version each came with.
PROOF = (("ATRD", "1.4"), ("ATIGN", "1.4"), ("ATCSM1", "1.4b"), ("ATAMC", "2.0"), ("ATFT", "2.3"))
SPEEDS = (38400, 115200, 9600)
PROTOCOLS = {"1": "J1850 PWM (older Fords)", "2": "J1850 VPW (older GM and Chrysler)", "3": "ISO 9141-2", "4": "KWP2000", "5": "KWP2000",
             "6": "CAN, 500 kbit/s, 11 bit", "7": "CAN, 500 kbit/s, 29 bit", "8": "CAN, 250 kbit/s, 11 bit", "9": "CAN, 250 kbit/s, 29 bit"}
ERRORS = {
    "UNABLETOCONNECT": ("silent", "The car does not answer. Turn the ignition on, press the plug all the way in, and try again."),
    "CANERROR": ("fault", "The adapter had an error on the car's CAN wires. Press the plug all the way in and try again."),
    "BUSERROR": ("fault", "The adapter had an error on the car's wires. Press the plug all the way in and try again."),
    "BUSBUSY": ("fault", "The car's wires are never quiet long enough for the adapter to ask. Press the plug all the way in and try again."),
    "FBERROR": ("fault", "The adapter cannot drive the car's wires. It may be faulty, or the socket may have a bent pin."),
    "LVRESET": ("fault", "The adapter lost its power for a moment and started again. Try another USB socket or a shorter cable."),
    "ERR94": ("fault", "The adapter had a serious error on the CAN wires. Unplug it for ten seconds and plug it back in."),
    "BUFFERFULL": ("part", "The adapter could not keep up with a long answer, so part of it is missing. Cheap copies do this."),
    "STOPPED": ("part", ""), "DATAERROR": ("part", ""), "<RXERROR": ("part", ""), "ACTALERT": ("part", ""), "LPALERT": ("part", ""),
}


class ElmError(OSError):
    """In words, ready to show."""

    def __init__(self, text: str, kind: str = "fault") -> None:
        super().__init__(text)
        self.kind = kind


def order(version: str) -> tuple:
    m = re.match(r"(\d+)\.(\d+)([a-z]?)", version)
    return (int(m[1]), int(m[2]), m[3]) if m else (0, 0, "")


class Elm:
    kind = "elm"

    def __init__(self, serial_port, clock=time.monotonic, gap: float = 0.0) -> None:
        self.serial, self.clock, self.gap = serial_port, clock, gap
        self.protocol, self.ext, self.legacy = "", False, False
        self.about: dict = {}
        self.aimed: Unit | None = None
        self.halt = lambda: False     # says when to give up on an answer: finding the protocol takes half a minute
        self.note = ""                # something went wrong with the last answer, in words
        self.last, self.asked = 0.0, 0

    # The text protocol ----------------------------------------------------------------------

    def say(self, text: str, wait: float = 2.0) -> str:
        """Send a line, and what comes back up to the prompt. The prompt is '>' and nothing else ends an answer."""
        try:
            self.serial.reset_input_buffer()
            self.serial.write(text.encode("ascii") + b"\r")
            end, got = self.clock() + wait, bytearray()
            while self.clock() < end and len(got) < 65536:
                if self.halt():
                    self._stop()
                    raise ElmError("Stopped.", "cannot")
                more = self.serial.read(max(1, min(getattr(self.serial, "in_waiting", 0) or 1, 4096)))
                got += more
                if b">" in more:
                    break
                if any(b > 0x7E for b in more):
                    raise ElmError("The adapter answers at another speed.", "speed")     # it only ever sends plain letters
            else:
                self._stop()
                if not got:
                    raise ElmError("The adapter stopped answering. Unplug it, plug it back in and connect again.", "gone")
        except (OSError, TypeError) as err:
            if isinstance(err, ElmError):
                raise
            raise ElmError("The adapter was unplugged. Plug it back in and connect again.", "gone") from err
        # Some copies send stray nulls (which the data sheet says to ignore), and some echo whatever they are told.
        lines = bytes(got).replace(b"\0", b"").decode("ascii", "replace").replace("\n", "\r").split("\r")
        lines = [x.strip(" >") for x in lines]
        return "\r".join(x for x in lines if x and x.replace(" ", "").upper() != text.replace(" ", "").upper())

    def _stop(self) -> None:
        """Any character stops what the adapter is doing. The prompt that follows belongs to nobody."""
        self.serial.write(b"\r")
        end = self.clock() + 0.5
        while self.clock() < end and b">" not in self.serial.read(64):
            pass

    def start(self, first: int = SPEEDS[0]) -> dict:
        """Who is there, trying the likeliest speed first. Raises ElmError when it is not an ELM327."""
        said = ""
        for speed in sorted(SPEEDS, key=lambda s: s != first):
            try:
                self.serial.baudrate = speed
            except (OSError, ValueError):
                continue
            for text in ("ATZ", "ATI"):         # a copy can be slow to start, and answers the second time
                try:
                    said = self.say(text, 2.5)
                except ElmError as err:
                    if err.kind == "gone" and "unplugged" in str(err):
                        raise
                    said = ""
                    if err.kind == "speed":
                        break
                if re.search(r"ELM ?32\d|STN|OBDLink", said, re.I):
                    break
                said = ""
            if said:
                break
        else:
            raise ElmError("Something is plugged in there, but it does not speak like an ELM327. It may be a cable for something else.", "stranger")
        m = re.search(r"ELM ?32\d\s*v?(\d+\.\d+[a-z]?)", said, re.I)
        claims = m[1].lower() if m else ""
        for text in ("ATE0", "ATL0", "ATS1", "ATH1", "ATAT1"):
            self.say(text, 1.0)
        maker = ""
        stn = self.say("STI", 1.0)
        if re.match(r"STN\d", stn, re.I):
            device = self.say("STDI", 1.0)
            maker = device.split("\r")[0][:40] if "?" not in device else stn.split("\r")[0][:40]
        missing = [] if maker else [c for c, came in PROOF if claims and order(claims) >= order(came) and "?" in (self.say(c, 1.0) or "?")]
        volts = re.search(r"(\d+\.\d+)", self.say("ATRV", 1.0) or "")
        self.about = {"claims": claims, "maker": maker, "copy": bool(not maker and (missing or (claims and claims not in RELEASED))),
                      "never": bool(claims and claims not in RELEASED), "missing": len(missing), "volts": float(volts[1]) if volts else None, "speed": self.serial.baudrate}
        self.about["says"] = self.words()
        return self.about

    def words(self) -> str:
        a = self.about
        if a["maker"]:
            return f"{a['maker']}. A real one, and faster than an ELM327."
        if a["never"]:
            return (f"It says it is version {a['claims']}, which was never made, so it is a copy. It should read codes and live values. "
                    "Expect it to be slow, and it may lose part of a long answer.")
        if a["copy"]:
            return (f"It says it is version {a['claims']}, but does not know a command that every real one has, so it is a copy. It should read codes "
                    "and live values. Expect it to be slow, and it may not reach the brakes or airbags.")
        return f"ELM327 version {a['claims']}, and it does what that version should." if a["claims"] else "It speaks like an ELM327."

    def connect(self) -> str:
        """Let the adapter find how the car talks. Returns the protocol in words."""
        self.say("ATSP0", 1.0)
        said = self._lines(self.say("0100", 25.0))     # it tries every protocol, and two of them take 5 seconds to wake
        if not said:
            raise ElmError(ERRORS["UNABLETOCONNECT"][1], "silent")
        number = re.search(r"[0-9A-C]$", self.say("ATDPN", 1.0).strip().upper())    # A6 is protocol 6, found by itself
        self.protocol = number[0] if number else "6"
        self.ext, self.legacy = self.protocol in "79", self.protocol in "12345"
        return PROTOCOLS.get(self.protocol, "an unusual protocol")

    # Asking -----------------------------------------------------------------------------------

    def _aim(self, to: Unit | None) -> None:
        if to == self.aimed:
            return
        if to is None:
            for text in ("ATSHDB33F1" if self.ext else "ATSH7DF", "ATAR"):
                self.say(text, 1.0)
        elif to.ext:
            for text in ("ATCP18", f"ATSH{to.tx & 0xFFFFFF:06X}", f"ATCRA{to.rx:08X}"):
                self.say(text, 1.0)
        else:
            said = [self.say(text, 1.0) for text in (f"ATSH{to.tx:03X}", f"ATCRA{to.rx:03X}")]
            if to.rx != to.tx + 8:
                said += [self.say(text, 1.0) for text in (f"ATFCSH{to.tx:03X}", "ATFCSD300000", "ATFCSM1")]
            else:
                self.say("ATFCSM0", 1.0)
            if any("?" in s for s in said):
                self.aimed = None
                self.say("ATAR", 1.0)
                raise ElmError("This adapter does not know how to ask one module by its address. A copy often cannot.", "cannot")
        self.aimed = to

    def ask(self, payload: bytes, to: Unit | None = None, expect: int = 0, wait: float = 0.0, anyone: bool = False, is_answer=None, until_from: Unit | None = None) -> list[Answer]:
        if self.legacy and to is not None:
            raise ElmError("This car is from before CAN, and only its engine can be read.", "cannot")
        self._aim(to)
        pause = self.last + self.gap - self.clock()
        if pause > 0:
            time.sleep(pause)
        self.last, self.asked, self.note = self.clock(), self.asked + 1, ""
        for tries in range(3):
            got = self._answers(self._lines(self.say(payload.hex().upper(), 12.0)), payload)
            pending = [a for a in got if a.data[0] == 0x7F and a.data[2:3] == b"\x78"]
            got = [a for a in got if a not in pending and not (is_answer and a.data[0] != 0x7F and not is_answer(a.data))]
            if got or not pending:
                break
            # Before version 2.1 an ELM327 does not wait for the answer behind "response pending" (data sheet, page 47): ask again.
            time.sleep(0.4 * (tries + 1))
        return got

    def _lines(self, said: str) -> list[str]:
        out = []
        for line in said.split("\r"):
            flat = line.replace(" ", "").upper()
            if not flat or flat.startswith(("SEARCHING", "BUSINIT")) and not flat.endswith("ERROR"):
                flat = re.sub(r"^(SEARCHING\.*|BUSINIT:?\.*(OK)?)", "", flat)
                if not flat:
                    continue
            if flat == "NODATA":
                continue
            if flat == "?":
                raise ElmError("The adapter does not understand a question that every ELM327 should. It is a poor copy: use another one.", "cannot")
            for mark, (kind, text) in ERRORS.items():
                if mark in flat:
                    if kind != "part":
                        raise ElmError(text, kind)
                    self.note = text or "Part of an answer was lost."
                    flat = ""
                    break
            if flat.startswith("BUSINIT") and "ERROR" in flat:
                raise ElmError(ERRORS["UNABLETOCONNECT"][1], "silent")
            if re.fullmatch(r"[0-9A-F]+", flat):
                out.append(flat)
        return out

    def _answers(self, lines: list[str], payload: bytes) -> list[Answer]:
        return self._legacy(lines, payload) if self.legacy else self._can(lines, payload)

    def _can(self, lines: list[str], payload: bytes) -> list[Answer]:
        size, parts, order_ = 8 if self.ext else 3, {}, []
        for line in lines:
            if len(line) < size + 2:
                continue
            rx = int(line[:size], 16)
            raw = bytes.fromhex(line[size:][:len(line[size:]) // 2 * 2])
            if rx not in parts:
                parts[rx] = {"whole": [], "size": 0, "cf": {}, "first": b"", "turn": 0}
                order_.append(rx)
            p, kind = parts[rx], raw[0] >> 4
            if kind == 0 and 1 <= raw[0] <= 7 and len(raw) > raw[0]:
                p["whole"].append(raw[1:1 + raw[0]])
            elif kind == 1 and len(raw) >= 3:
                p["size"], p["first"], p["cf"], p["turn"] = (raw[0] & 0xF) << 8 | raw[1], raw[2:], {}, 0
            elif kind == 2 and p["size"]:
                # The number wraps at 16. Lines can come out of their order by a few, never by eight.
                n = raw[0] & 0xF
                n += 16 * round((p["turn"] - n) / 16)
                p["turn"] = max(p["turn"], n)
                p["cf"][n if n > 0 else n + 16] = raw[1:]
        out = []
        for rx in order_:
            p = parts[rx]
            if p["size"]:
                need = -(-(p["size"] - len(p["first"])) // 7)
                if all(i in p["cf"] for i in range(1, need + 1)):
                    p["whole"].append((p["first"] + b"".join(p["cf"][i] for i in range(1, need + 1)))[:p["size"]])
                else:
                    self.note = self.note or "Part of an answer was lost."
            unit = unit_of(rx, self.ext) or (self.aimed if self.aimed and self.aimed.rx == rx else None)
            for data in p["whole"]:
                if unit and data and (data[0] == payload[0] + 0x40 or (data[0] == 0x7F and len(data) >= 3 and data[1] == payload[0])):
                    out.append(Answer(unit, data, self.clock() - self.last))
        return out

    def _legacy(self, lines: list[str], payload: bytes) -> list[Answer]:
        """Three header bytes, up to seven of data and a checksum. A long answer is several messages with a number each."""
        by: dict[int, list[bytes]] = {}
        for line in lines:
            raw = bytes.fromhex(line[:len(line) // 2 * 2])
            if len(raw) < 5:
                continue
            by.setdefault(raw[2], []).append(raw[3:-1])
        out = []
        for source, parts in by.items():
            unit = Unit(source, source)
            good = [p for p in parts if p and (p[0] == payload[0] + 0x40 or (p[0] == 0x7F and len(p) >= 3))]
            if payload[0] == 9 and len(payload) > 1:
                rows = sorted((p for p in good if len(p) > 3 and p[0] == 0x49 and p[1] == payload[1]), key=lambda p: p[2])
                # Written the way a CAN car says it, so that everything above reads one form: a count, then the data.
                if rows:
                    out.append(Answer(unit, bytes([0x49, payload[1], 1]) + b"".join(p[3:] for p in rows).lstrip(b"\0" if payload[1] == 2 else b""), 0))
                    continue
            if payload[0] in (3, 7, 10):
                pairs = [p[i:i + 2] for p in good if p[0] == payload[0] + 0x40 for i in range(1, len(p) - 1, 2)]
                pairs = [x for x in pairs if x != b"\0\0"]
                if good and good[0][0] != 0x7F:
                    out.append(Answer(unit, bytes([payload[0] + 0x40, len(pairs)]) + b"".join(pairs), 0))
                    continue
            out += [Answer(unit, p, 0) for p in good]
        return out

    def close(self) -> None:
        try:
            self.serial.close()
        except OSError:
            pass
