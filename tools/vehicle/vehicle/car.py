"""One connected car: what it can be asked, and its answers as values.

Works over any asker (isotp.Asker, elm.Elm). Most cars speak the classic form,
SAE J1979. From model year 2023 some speak only J1979-2, the same content as UDS:
PID xx is 22 F4xx, vehicle information xx is 22 F8xx, codes are 19 42 33 and 19 55
33. The mapping is from the Equipment and Tool Institute's "OBDonUDS" talk and
Softing's article on J1979-2 and -3 (2026); no car has proved it here yet.

Every question here reads. clear() is the one that changes something, and session.py
only calls it behind the writes switch.
"""

from __future__ import annotations

import time
from typing import Callable

from . import obd, uds
from .elm import ElmError
from .isotp import Unit


class Silent(OSError):
    """The car does not answer any more. In words."""

    kind = "silent"


class Car:
    ELEVEN, MORE = range(0x700, 0x7F8), range(0x01, 0xF0)      # where look() asks: 11 bit identifiers, 29 bit addresses

    def __init__(self, asker, stop: Callable[[], bool] = lambda: False) -> None:
        self.asker, self.stop = asker, stop
        self.units: list[Unit] = []              # those that answer to the standard questions
        self.has: dict[str, set[int]] = {}       # unit key: PIDs
        self.modern = False                      # J1979-2: the same questions as UDS
        self.owner: dict[int, str] = {}          # PID: the unit whose value counts
        self.single = False                      # asks one PID at a time: this car wants it so
        self.misses: dict[int, int] = {}
        self.also: list[dict] = []               # units found by their address

    # Getting to know it ----------------------------------------------------------------------

    def meet(self) -> bool:
        """Ask who is there, and what each can be asked. False when nobody answers."""
        got = self.asker.ask(b"\x01\x00")
        first = [a for a in got if a.data[0] == 0x41 and len(a.data) >= 6]
        stats = getattr(self.asker, "stats", None)
        if not first and stats and (stats.unanswered or stats.garbled):
            return False                 # nobody acknowledged, or this is not the car's speed: one question is enough to know
        if not first:
            again = self.asker.ask(b"\x01\x00", wait=0.3)      # a unit that was asleep answers the second time
            first = [a for a in again if a.data[0] == 0x41 and len(a.data) >= 6]
        if not first and self.asker.kind != "elm":
            first = [a for a in self.asker.ask(b"\x22\xf4\x00", wait=0.3) if a.data[0] == 0x62 and len(a.data) >= 7]
            self.modern = bool(first)
        if not first:
            return False
        self.units = sorted({a.unit for a in first}, key=lambda u: u.tx)
        for a in first:
            self.has[a.unit.key] = obd.supported(0, a.data[3 if self.modern else 2:])
        for base in range(0x20, 0xE0, 0x20):
            if self.stop() or not any(base in s for s in self.has.values()):
                break
            for u, d in self._pid(base).items():
                self.has.setdefault(u, set()).update(obd.supported(base, d))
        for u in self.units:       # the engine first: its value counts when several have one
            for pid in self.has.get(u.key, ()):
                self.owner.setdefault(pid, u.key)
        return True

    def keys(self) -> list[str]:
        """The readings this car has, in the order of the table."""
        return [k for k, p in obd.PIDS.items() if p.id in self.owner and self.misses.get(p.id, 0) < 5]

    def _pid(self, pid: int) -> dict[str, bytes]:
        """{unit: data} for one PID, whichever way this car is asked."""
        if self.modern:
            got = self.asker.ask(bytes([0x22, 0xF4, pid]), expect=self._holders([pid]))
            return {a.unit.key: a.data[3:] for a in got if a.data[:3] == bytes([0x62, 0xF4, pid])}
        got = self.asker.ask(bytes([0x01, pid]), expect=self._holders([pid]))
        return {a.unit.key: a.data[2:] for a in got if a.data[:2] == bytes([0x41, pid])}

    def _holders(self, pids: list[int]) -> int:
        """How many units answer a question about these, so that the last answer ends the wait."""
        return sum(1 for s in self.has.values() if any(p in s for p in pids))

    def read(self, pids: list[int]) -> dict[int, bytes]:
        """Values of several PIDs, up to six in one question where the car takes that (J1979 6.1.2.3)."""
        out: dict[int, bytes] = {}
        pids = [p for p in dict.fromkeys(pids) if p in self.owner]
        many = self.asker.kind != "elm" or not self.asker.legacy
        step = 1 if self.single or self.modern or not many else 6
        for i in range(0, len(pids), step):
            if self.stop():
                return out
            some = pids[i:i + step]
            if len(some) == 1:
                got = self._pid(some[0])
                if self.owner[some[0]] in got:
                    out[some[0]] = got[self.owner[some[0]]]
            else:
                parts = {}
                for a in self.asker.ask(bytes([0x01, *some]), expect=self._holders(some)):
                    if a.data[0] == 0x41:
                        got = obd.split(a.data, some)
                        if got is None:
                            parts = {}
                            break
                        for p, d in got.items():
                            if self.owner.get(p) == a.unit.key:
                                parts[p] = d
                if not parts and not self.single:
                    # It says nothing to several at once, or something that does not add up. Ask one by one from now on.
                    self.single = True
                    return out | self.read(pids[i:])
                out |= parts
        # A value that never comes while others do is left out. When nothing comes, the car is silent, not the value missing.
        for p in pids if out else ():
            self.misses[p] = 0 if p in out else self.misses.get(p, 0) + 1
        return out

    def values(self, keys: list[str]) -> dict[str, float | str]:
        got = self.read([obd.PIDS[k].id for k in keys if k in obd.PIDS])
        out = {}
        for k in keys:
            if k in obd.PIDS and obd.PIDS[k].id in got:
                v = obd.value(k, got[obd.PIDS[k].id])
                if v is not None:
                    out[k] = v
        return out

    # Who it is -------------------------------------------------------------------------------

    def info(self, kind: int, wait: float = 0.0) -> dict[str, bytes]:
        """{unit: data} of vehicle information (service 09), without the count in front."""
        if self.modern:
            got = self.asker.ask(bytes([0x22, 0xF8, kind]), wait=wait)
            return {a.unit.key: a.data[3:] for a in got if a.data[:3] == bytes([0x62, 0xF8, kind])}
        got = self.asker.ask(bytes([0x09, kind]), wait=wait)
        return {a.unit.key: a.data[3:] for a in got if a.data[:2] == bytes([0x49, kind]) and len(a.data) > 3}

    def vin(self) -> str:
        for data in self.info(0x02).values():
            v = obd.text(data).replace(" ", "")
            if len(v) >= 17:
                return v[-17:].upper()
        return ""

    def software(self) -> list[dict]:
        """Calibration names and check numbers (09 04, 09 06), which change when a dealer updates a unit."""
        names, sums = self.info(0x04), self.info(0x06)
        out = []
        for u, data in names.items():
            ids = [obd.text(data[i:i + 16]) for i in range(0, len(data), 16)]
            out.append({"unit": u, "calibration": [x for x in ids if x][:6], "check": [sums.get(u, b"")[i:i + 4].hex().upper() for i in range(0, len(sums.get(u, b"")), 4)][:6]})
        return out

    # Faults ----------------------------------------------------------------------------------

    def codes(self, service: int) -> dict[str, list]:
        """{unit: codes} for 3 (stored), 7 (pending) or 0A (permanent). A unit without codes has to say so (J1979 6.3.1)."""
        if not self.modern:
            return {a.unit.key: obd.codes(a.data) for a in self.asker.ask(bytes([service]), expect=len(self.units)) if a.data[0] == service + 0x40}
        if service == 0x0A:
            asked, step, at = b"\x19\x55\x33", 4, 5       # 59 55, group, bits kept, format, then code and status
        else:
            asked, step, at = bytes([0x19, 0x42, 0x33, 8 if service == 3 else 4, 0x1E]), 5, 6
        out = {}
        for a in self.asker.ask(asked, expect=len(self.units)):
            if a.data[:2] != bytes([0x59, asked[1]]):
                continue
            rows = []
            for i in range(at, len(a.data) - step + 1, step):
                b = a.data[i + step - 4:i + step]
                if b[0] or b[1]:
                    rows.append({"code": obd.dtc(b[0], b[1]), "ftb": b[2], "status": b[3]})
            out[a.unit.key] = rows
        return out

    def monitors(self) -> dict:
        """PID 01 of every unit: the light if any asks for it, the tests of all together."""
        out = {"light": False, "count": 0, "diesel": False, "tests": {}, "by": {}}
        for u, d in self._pid(0x01).items():
            m = obd.monitors(d)
            out["light"] |= m["light"]
            out["count"] += m["count"]
            out["diesel"] |= m["diesel"]
            for k, ready in m["tests"].items():
                out["tests"][k] = out["tests"].get(k, True) and ready
            out["by"][u] = {"light": m["light"], "count": m["count"]}
        return out

    def freeze(self) -> list[dict]:
        """What the car was doing when a code was stored (service 02, frame 0)."""
        if self.modern:
            return []        # 19 04, one code at a time and laid out by the maker: not read
        out = []
        for a in self.asker.ask(b"\x02\x02\x00"):
            if a.data[:2] != b"\x42\x02" or len(a.data) < 5 or not (a.data[3] or a.data[4]):
                continue
            unit, has = a.unit, set()
            for base in (0x00, 0x20, 0x40):
                if base and base not in has:
                    break
                for b in self.asker.ask(bytes([0x02, base, 0]), until_from=unit):
                    if b.unit == unit and b.data[:2] == bytes([0x42, base]):
                        has |= obd.supported(base, b.data[3:])
            wanted = [p for p in dict.fromkeys(p.id for p in obd.PIDS.values()) if p in has]
            values = {}
            for i in range(0, len(wanted), 1 if self.single or self.asker.kind == "elm" else 3):
                some = wanted[i:i + (1 if self.single or self.asker.kind == "elm" else 3)]
                if self.stop():
                    break
                for b in self.asker.ask(bytes([0x02, *(x for p in some for x in (p, 0))]), until_from=unit):
                    if b.unit != unit or b.data[0] != 0x42:
                        continue
                    for pid, d in (obd.split(b.data, some, 2) or {}).items():
                        for k in obd.keys_of(pid):
                            v = obd.value(k, d)
                            if v is not None:
                                values[k] = v
            out.append({"unit": unit.key, "code": obd.dtc(a.data[3], a.data[4]), "values": values})
        return out

    def tests(self, only: tuple[int, int] | None = None) -> list[dict]:
        """Results of the car's own tests (service 06, CAN only). only: a range of monitors, for the misfires alone."""
        if self.asker.kind == "elm" and self.asker.legacy or self.modern:
            return []
        out = []
        for base in ([0xA0] if only else range(0, 0xE0, 0x20)):
            if self.stop():
                break
            got = [a for a in self.asker.ask(bytes([0x06, base])) if a.data[:2] == bytes([0x46, base])]
            has: dict[str, set[int]] = {a.unit.key: obd.supported(base, a.data[2:]) for a in got}
            for mid in sorted(set().union(*has.values()) if has else ()):
                if mid % 0x20 == 0 or (only and not only[0] <= mid <= only[1]) or self.stop():
                    continue
                for a in self.asker.ask(bytes([0x06, mid]), expect=sum(mid in s for s in has.values())):
                    if a.data[0] == 0x46:
                        out += [{**r, "unit": a.unit.key} for r in obd.results(a.data)]
            if not any(base + 0x20 in s for s in has.values()):
                break
        return out

    def clear(self) -> dict[str, str]:
        """Clear the codes (service 04). {unit: "" when it did, else why not}."""
        out = {}
        for a in self.asker.ask(b"\x14\xff\xff\x33" if self.modern else b"\x04", wait=2.0 if self.asker.kind != "elm" else 0):
            out[a.unit.key] = uds.REFUSAL.get(a.data[2], uds.REFUSAL[0x10]) if a.data[0] == 0x7F else ""
        return out

    # Every control unit ------------------------------------------------------------------------

    def look(self, heard: set[tuple[int, bool]], deep: bool, tell: Callable[[int, int, int], None]) -> list[Unit]:
        """Units that answer "are you there" (3E 00). First everybody at once, then, when deep, address by address.
        heard: identifiers the car itself uses. Those are never sent."""
        found: dict[str, Unit] = {u.key: u for u in self.units}
        alive = lambda d: d[0] == 0x7E  # noqa: E731
        for a in self.asker.ask(b"\x3e\x00", wait=0.25):
            found[a.unit.key] = a.unit
        if not deep:
            return sorted(found.values(), key=lambda u: (u.ext, u.tx))
        if self.asker.kind == "elm":
            raise ElmError("Looking address by address needs the CAN adapter. An ELM327 takes minutes for it, and many cannot.", "cannot")
        eleven = [(i, False) for i in self.ELEVEN if (i, False) not in heard and i != 0x7DF and not 0x7E8 <= i <= 0x7EF]
        more = [(0x18DA00F1 | n << 8, True) for n in self.MORE if (0x18DA00F1 | n << 8, True) not in heard]
        # The 11 bit addresses twice: the first question can be what wakes a unit up.
        todo, before = [*eleven, *more, *eleven], None
        for n, (tx, ext) in enumerate(todo):
            if self.stop():
                break
            if n % 8 == 0:
                tell(n, len(todo), len(found))
            to = Unit(tx, 0x18DAF100 | tx >> 8 & 0xFF, True) if ext else Unit(tx, tx + 8)
            if to.key in found or (not ext and any(u.rx == tx for u in found.values())):
                continue
            for a in self.asker.ask(b"\x3e\x00", to=to, wait=0.045, anyone=not ext, is_answer=alive):
                if (a.unit.rx, a.unit.ext) in heard or any(u.rx == a.unit.rx and u.ext == a.unit.ext for u in found.values()):
                    continue
                # A slow unit answers while the next address is being asked. So ask again, and the one before too.
                for tx_ in (tx, before):
                    pair = Unit(tx_, a.unit.rx, a.unit.ext) if tx_ else None
                    if pair and self.asker.ask(b"\x3e\x00", to=pair, wait=0.15):
                        found[pair.key] = pair
                        break
                break
            before = tx if not ext else None
        return sorted(found.values(), key=lambda u: (u.ext, u.tx))

    def unit(self, u: Unit, make: str) -> dict:
        """What one unit says about itself, and its codes."""
        out = {"key": u.key, "answers": f"{u.rx:08X}" if u.ext else f"{u.rx:03X}", "identity": [], "codes": None, "why": "", "slow": False}
        said, seen = "", set()
        for did, label in uds.IDENTITY:
            if self.stop():
                break
            got = self.asker.ask(bytes([0x22, did >> 8, did & 0xFF]), to=u)
            if not got:
                out["why"] = out["why"] or "It answered once and then went quiet. It may be going to sleep: turn the ignition on and look again."
                break
            a = got[0]
            if a.data[:3] == bytes([0x62, did >> 8, did & 0xFF]) and len(a.data) > 3:
                text = uds.readable(a.data[3:])[:60]
                if text and (label, text) not in seen:
                    seen.add((label, text))
                    if did == 0xF197:
                        said = text
                    out["identity"].append([label, text])
            elif a.data[0] == 0x7F and a.data[2] in (0x11, 0x7F):
                break          # it does not know the question at all
        started = time.monotonic()
        got = self.asker.ask(bytes([0x19, 0x02, uds.MASK]), to=u)
        out["slow"] = time.monotonic() - started > 1.0
        if got and got[0].data[0] == 0x59:
            out["codes"], out["why"] = uds.codes(got[0].data), ""
        elif got and got[0].data[0] == 0x7F:
            nrc = got[0].data[2]
            out["why"] = "It is an older kind of module, and keeps its codes where only the maker's tool reads them." if nrc == 0x11 else uds.REFUSAL.get(nrc, uds.REFUSAL[0x10])
        elif not out["why"]:
            out["why"] = "It did not answer when asked for its codes."
        out["name"] = uds.unit_name(u.key, make, said)
        return out
