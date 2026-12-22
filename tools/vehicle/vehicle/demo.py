"""The tool on a car that is not there, to try before buying the adapter: /panel?demo=1.

The car is fake.py's, and everything above it is the real code. It has a history,
so that there is something to compare with. Nothing here reaches a real adapter.
"""

from __future__ import annotations

import copy
import time

from . import fake, fakeelm, health

# A Ford by its maker's code, of a model that does not exist, with a check digit that fits.
VIN = "1FAXX0X00E5000001"
OTHER = "JTDXX0X0XA0000007"
FACTS = {"model": "Demo Sedan", "rows": [["Model", "Demo Sedan"], ["Body", "Sedan"], ["Engine", "2.0 L 4 cylinders"], ["Fuel", "Gasoline"], ["Drive", "Front wheel drive"], ["Transmission", "6 speed Automatic"]]}


class DemoGear:
    demo = True

    def __init__(self) -> None:
        self.car = fake.Car(vin=VIN)

    def found(self) -> list[dict]:
        return [{"id": "demo-can", "kind": "can", "title": "CANable or candleLight adapter", "text": "Ready to use, as can0", "sure": True, "busy": "", "path": "can0"},
                {"id": "demo-elm", "kind": "elm", "title": "USB serial adapter (CH340)", "text": "It may be an ELM327, or a cable for something else. It is only asked when you say so.", "sure": False, "busy": "", "path": "/dev/ttyUSB3"}]

    def wire(self, row: dict) -> fake.Wire:
        self.car = fake.Car(vin=VIN)
        return fake.Wire(self.car)

    def serial(self, path: str, speed: int) -> fakeelm.FakeElm:
        self.car = fake.Car(vin=VIN)
        return fakeelm.FakeElm(self.car, claims="1.5", really="1.3a", copy=True, slow=0.02)

    def bus_monitor(self, iface: str) -> bool:
        return False

    def lookup(self, vin: str) -> dict:
        time.sleep(0.4)
        return copy.deepcopy(FACTS)


def history(store) -> None:
    """Two cars with a past."""
    store.set("us", True)
    now = time.time()
    tests = dict.fromkeys(("misfire", "fuel", "parts", "catalyst", "evap", "o2", "heater", "egr"), True)

    def past(car: int, days: float, codes: dict, light: bool, unready: tuple, values: dict, why: str, note: str = "") -> None:
        scan = {"t": now - days * 86400, "monitors": {"light": light, "count": len(codes.get("stored", ())), "diesel": False, "tests": {**tests, **dict.fromkeys(unready, False)}, "by": {}},
                **{k: {"7E0": list(codes.get(k, ()))} for k in ("stored", "pending", "permanent")}, "values": values}
        c = store.car(car)
        rows = health.merge(scan, c["make"])
        data = {"monitors": scan["monitors"], "codes": rows, "readiness": health.readiness(scan["monitors"], c["year"]), "verdict": health.verdict(scan, rows, True), "frames": [], "values": values,
                "software": [{"unit": "7E0", "calibration": ["DEMO-ENG-014.A1"], "check": ["77D0C2B1"]}], "misfires": {}, "modules": None, "link": "500 kbit/s, 11 bit"}
        ident = store.snapshot(car, why, data, scan["t"])
        if note:
            store.remark(ident, note)

    first = store.meet(VIN, "2014 Ford", "Ford", 2014)
    past(first, 288, {}, False, (), {"05": 90, "07": 3.1, "0C": 710, "42": 14.2, "A6": 136820.2, "30": 88, "31": 4100}, "First check", "Before the trip")
    past(first, 131, {"pending": ["P0171"]}, False, (), {"05": 89, "07": 9.4, "0C": 716, "42": 14.1, "A6": 140211.7, "30": 140, "31": 7490}, "By itself, after a check")
    other = store.meet(OTHER, "The Old Toyota", "Toyota", 2010)
    past(other, 40, {"stored": ["P0420"]}, True, (), {"05": 91, "07": 1.6, "0C": 655, "42": 13.9, "A6": 221904.0, "30": 60, "31": 2900}, "First check")
    past(other, 12, {"permanent": ["P0420"]}, False, ("catalyst", "evap"), {"05": 90, "07": 0.8, "0C": 660, "42": 14.0, "A6": 222413.6, "30": 9, "31": 512}, "After the new converter", "New converter and rear sensor")
    store.edit(other, seen=now - 12 * 86400)


class Files:
    """The demo's Files: one CAN database that fits the demo's car."""

    def listing(self) -> list[dict]:
        return [{"name": "demo-sedan.dbc", "title": "Demo Sedan", "size": len(fake.DBC), "time": time.time() - 86400}]

    def read(self, name: str) -> bytes:
        return fake.DBC.encode()

    @property
    def web(self):
        return self
