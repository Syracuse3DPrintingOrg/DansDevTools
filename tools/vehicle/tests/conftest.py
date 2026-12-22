import time

import pytest
from fastapi.testclient import TestClient

from vehicle import fake, isotp, session
from vehicle.app import create_app

VIN = "1FAXX0X0XER000001"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """A car talks within a tenth of a second here: no need to listen for a whole one."""
    monkeypatch.setattr(session, "LISTEN", 0.08)
    monkeypatch.setattr(session, "CLEARING", 0.05)
    monkeypatch.setattr(isotp, "GAP", 0.0)
    monkeypatch.setattr(isotp, "P2", 0.02)
    monkeypatch.setattr(isotp, "MARGIN", 0.02)


@pytest.fixture
def bus():
    """bus() is a fake car and an asker on it, already at the right speed."""
    wires = []

    def make(ext=False, **kw):
        car = fake.Car(vin=VIN, **kw)
        wire = fake.Wire(car)
        wire.up(car.bitrate, listen_only=False)
        wires.append(wire)
        return car, isotp.Asker(wire.port(), ext, gap=0.0)
    yield make
    for w in wires:
        w.close()


class Gear:
    """One adapter on one fake car, of whichever kind a test wants."""

    demo = False

    def __init__(self, car, kind="can", shared=None, elm=None, sure=True):
        self.car, self.kind, self.shared, self.elm, self.sure = car, kind, shared, elm, sure
        self.wires, self.monitor, self.gone, self.busy = [], False, False, ""

    def found(self):
        return [] if self.gone else [{"id": "a", "kind": self.kind, "title": "An adapter", "text": "", "sure": self.sure, "busy": self.busy, "path": "can0"}]

    def wire(self, row):
        self.wires.append(fake.Wire(self.car, self.shared))
        return self.wires[-1]

    def serial(self, path, speed):
        return self.elm

    def bus_monitor(self, iface):
        return self.monitor

    def unplug(self):
        self.gone = True
        for w in self.wires:
            w.unplugged = True
        if self.elm:
            self.elm.gone = True


class Web:
    """opendbc, with a file that fits and one that is broken."""

    def listing(self):
        return [{"name": "demo_2014_pt.dbc", "size": 10, "title": "Demo 2014 Powertrain"}]

    def read(self, name):
        if name != "demo_2014_pt.dbc":
            raise ValueError("That file is not on opendbc's list.")
        return fake.DBC.encode()


class Files:
    web = Web()

    def __init__(self):
        self.rows = {"demo.dbc": fake.DBC.encode(), "broken.dbc": b"nothing in here"}

    def listing(self):
        return [{"name": n, "size": len(d), "time": 0} for n, d in self.rows.items()]

    def read(self, name):
        return self.rows[name]


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """tool(gear) is a client on the app, with .go() to connect and .wait() for a state."""
    etc = tmp_path / "etc"
    etc.mkdir()
    monkeypatch.setenv("DDT_ETC", str(etc))
    clients = []

    def make(gear, writes=False, agreed=True):
        if writes:
            (etc / "vehicle.allow-writes").write_text("{}")
        c = TestClient(create_app(tmp_path / "state", adapter=gear, files=Files()))
        c.__enter__()
        clients.append(c)
        c.gear, c.etc = gear, etc
        if agreed:
            c.app.state.tool.store.set("agreed", True)

        def state():
            return c.get("/api/state").json()

        def wait(*states, idle=True, seconds=12):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                s = state()
                if s["state"] in states and not (idle and s["job"]):
                    return s
                time.sleep(0.02)
            raise AssertionError(f"still {s['state']}: {s['steps']} {s['problem']}")

        def go(*states):
            r = c.post("/api/connect", json={"id": "a"})
            assert r.status_code == 200, r.text
            return wait(*(states or ("connected",)))
        c.state, c.wait, c.go = state, wait, go
        return c
    yield make
    for c in clients:
        c.__exit__(None, None, None)
    # Nothing goes on asking once the tool has closed.


@pytest.fixture
def gear():
    return Gear
