"""What the first page says, alarms, batteries, inrush, and the supply's timer and run log."""

import json
import math
import re

import pytest

from benchkit import regmap
from conftest import FakeIna238, FakeSMBus
from power_monitor import battery, channels, drivers, inrush, words
from power_monitor.desk import Desk
from power_monitor.drivers import demo
from power_monitor.drivers.i2c import I2CBus, Ina2xx
from power_monitor.history import History, PowerLog
from power_monitor.live import Live
from power_monitor.poller import Alarms, Poller
from power_monitor.settings import Settings, SettingsError
from power_monitor.supply import Supplies

MAPS, _ = regmap.load_all()
T = 1_797_900_000.0


# Words ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("value,unit,says", [
    (148.4, "W", "148 W"), (1240, "W", "1.24 kW"), (0.35, "W", "0.35 W"), (0.0, "A", "0 A"), (0.042, "A", "42 mA"), (-0.004, "A", "-4.0 mA"), (0.0375, "V", "37.5 mV"),
    (120.32, "V", "120.3 V"), (31.5, "C", "31.5 °C"), (9000, "s", "2 h 30 min"), (3600, "s", "1 h"), (97.2, "%", "97 %"), (None, "W", "no reading")])
def test_amounts(value, unit, says):
    assert words.amount(value, unit) == says


RAW = ["[Errno 121] Remote I/O error", "[Errno 2] No such file or directory: '/dev/i2c-1'", "No TI chip answers at 0x40 (manufacturer id 0x0000)",
       "Could not open /dev/ttyUSB0: [Errno 2] could not open port /dev/ttyUSB0: [Errno 2] No such file or directory: '/dev/ttyUSB0'",
       "Could not open /dev/ttyUSB0: [Errno 11] Could not exclusively lock port /dev/ttyUSB0: [Errno 11] Resource temporarily unavailable",
       "Could not open /dev/ttyUSB0: port in use by SDR Monitor", "[Errno 13] Permission denied: '/dev/i2c-1'", "No answer from 192.0.2.5:80: timed out", "No answer from 192.0.2.5:80: [Errno 111] Connection refused",
       "No answer from plug.example.com:80: [Errno -2] Name or service not known", "The device asked for a password, or refused the one set (401)",
       "Not found (404): /rpc/Switch.GetStatus", "The device answered 500", "The answer is not JSON", "sensor.x is unavailable",
       "sensor.x does not exist in Home Assistant", "No Home Assistant token on this device (secret ha-token)", "No NUT server on 192.0.2.5:3493 ([Errno 111] Connection refused)",
       "NUT: DATA-STALE", "/dev/ttyACM0: no answer to VOUT1?", "The supply answered 'ZZ', not a number", "192.0.2.5:502: no answer (Modbus Error: [Input/Output] No response)",
       "Not connected to 192.0.2.5:502 (x); next attempt in 1.5 s", "holding 0 to 9: Illegal data address: No such register", "No complete VE.Direct block from /dev/ttyUSB0 in 2.5 s (0 with a wrong checksum)",
       "KeyError", "'NoneType' object has no attribute 'get'", "Connected; no message yet on the topics given", "No SunSpec marker (SunS) at 40000, 0 or 50000: Illegal data address: x",
       "The device reports model 60182, which the map riden-rd6006 does not fit (60060 to 60069)."]


@pytest.mark.parametrize("raw", RAW)
def test_an_error_is_a_sentence_and_what_to_do(raw):
    for cfg in ({"type": "ina2xx", "address": 0x40}, {"type": "shelly", "host": "192.0.2.5"}, {"type": "scpi", "port": "/dev/ttyUSB0"},
                {"type": "homeassistant", "base_url": "http://192.0.2.5:8123"}):
        said = words.plain(cfg, raw)
        text = said["text"] + " " + said["todo"]
        assert re.match(r"^[A-Z0-9].*\.$", said["text"]) and said["todo"], text
        assert not re.search(r"Errno|Error|Exception|None|/dev/tty|\{|\}|\(4\d\d\)|0x0000|JSON", text), text


@pytest.mark.parametrize("cfg,raw,says", [
    ({"type": "shelly", "host": "192.0.2.5"}, "No answer from 192.0.2.5:80: [Errno 111] Connection refused", "192.0.2.5 is there, but refuses the connection."),
    ({"type": "shelly", "host": "192.0.2.5"}, "No answer from 192.0.2.5:80: [Errno 113] No route to host", "192.0.2.5 does not answer."),
    ({"type": "shelly", "host": "192.0.2.5"}, "No answer from 192.0.2.5:80: timed out", "192.0.2.5 does not answer."),
    ({"type": "scpi", "port": "/dev/ttyUSB0"}, RAW[4], "Another program is using that adapter."),
    ({"type": "scpi", "port": "/dev/ttyUSB0"}, RAW[3], "The USB adapter is not plugged in."),
    ({"type": "ina2xx", "address": 0x41}, RAW[0], "Nothing answers at address 0x41 on the I2C pins."),
    ({"type": "ina2xx", "address": 0x41}, RAW[1], "I2C is off on this device."),
    ({"type": "homeassistant", "base_url": "http://192.0.2.5:8123"}, "No answer from 192.0.2.5:8123: timed out", "Home Assistant does not answer."),
    ({"type": "homeassistant", "base_url": "http://192.0.2.5:8123"}, "sensor.x is unavailable", "Home Assistant has no reading for it: the sensor is unavailable.")])
def test_an_error_is_the_right_sentence(cfg, raw, says):
    assert words.plain(cfg, raw)["text"] == says


def test_each_source_has_a_line():
    for cfg in ({"type": "ina2xx"}, {"type": "ads1115-ct"}, {"type": "modbus", "map": "pzem-004t-v3", "port": "/dev/ttyUSB0"}, {"type": "sunspec", "host": "192.0.2.1"},
                {"type": "vedirect", "port": "/dev/serial0"}, {"type": "scpi", "port": "/dev/ttyACM0"}, {"type": "shelly", "host": "192.0.2.1"}, {"type": "nut"}, {"type": "demo"}):
        line = words.source_line(channels.check({"id": "x", **cfg}, MAPS), MAPS)
        assert line and "None" not in line and "/dev" not in line, line


# Alarms ------------------------------------------------------------------------------------------

@pytest.fixture
def alarms(tmp_path):
    return Alarms(tmp_path / "alarms.json")


def test_an_alarm_can_wait(alarms):
    alarms.save({"a.power": {"max": 15, "for": 10}})
    assert alarms.test("a.power", 20, T) is None and alarms.test("a.power", 20, T + 9) is None
    assert alarms.test("a.power", 10, T + 9.5) is None           # a short peak: nothing, and the wait starts again
    assert alarms.test("a.power", 20, T + 11) is None
    assert alarms.test("a.power", 21, T + 21)[0] == "alarm" and alarms.active["a.power"]["since"] == T + 21


def test_a_load_on_the_limit_is_one_alarm(alarms):
    alarms.save({"a.power": {"max": 15}})
    kinds = [alarms.test("a.power", 15.1 if i % 2 else 14.9, T + i * 2) for i in range(40)]
    assert [k[0] for k in kinds if k] == ["alarm"]
    assert alarms.test("a.power", 14.9, T + 200) is None         # just inside: not yet
    assert alarms.test("a.power", 14.9, T + 231)[0] == "alarm-cleared"
    alarms.test("a.power", 16, T + 300)
    assert alarms.test("a.power", 14, T + 302)[0] == "alarm-cleared"      # well inside: at once


def test_the_web_page_keeps_a_wait_it_does_not_know(alarms, tmp_path):
    alarms.save({"a.power": {"max": 15, "for": 60}})
    alarms.save({"a.power": {"min": None, "max": 20}, "b.power": {"max": 1}})
    assert alarms.limits == {"a.power": {"max": 20.0, "for": 60.0}, "b.power": {"max": 1.0}}
    assert Alarms(tmp_path / "alarms.json").limits == alarms.limits
    for bad in ({"max": 1, "for": -1}, {"max": 1, "for": "soon"}, {"max": 1, "for": True}):
        with pytest.raises(ValueError):
            alarms.save({"a.power": bad})


# The first page ------------------------------------------------------------------------------------

class Bench:
    """A poller read by hand, on a clock of the test's own."""

    def __init__(self, tmp_path, ctx=None):
        self.log = PowerLog(tmp_path / "power.db")
        self.history = History(tmp_path / "power.db")
        self.settings = Settings(tmp_path / "panel.json")
        self.poller = Poller(self.log, tmp_path, MAPS, ctx or drivers.Context(MAPS))
        self.poller.ensure_loop()
        self.live = Live(self.poller, self.history, self.settings)
        self.supplies = Supplies(self.poller)
        self.desk = Desk(self.poller, self.supplies, self.settings, self.live)
        self.values = {}

    def add(self, cid, **cfg):
        cfg = channels.check({"id": cid, "type": "shelly", "host": "192.0.2.9", **cfg}, MAPS)
        self.poller.save_channels([*[c for c in self.poller.channels if c["id"] != cid], cfg])
        return self.poller.run(cid)

    def read(self, cid, t, ok=True, faults=(), **values):
        """A reading, as the poller hands it over. power=12.5 is watts."""
        run = self.poller.run(cid)
        units = {"power": "W", "voltage": "V", "current": "A", "soc": "%", "runtime": "s"}
        if ok:
            run.status, run.error, run.updated = "ok", "", t
            run.reading = {"values": {k: {"value": v, "unit": units.get(k, ""), "measure": k if k in units else "state", "text": ""} for k, v in values.items()}, "faults": list(faults), "info": {}}
            self.log.add_samples([(t, f"{cid}.{k}", v) for k, v in values.items()])
            for k, v in values.items():
                self.poller.alarms.test(f"{cid}.{k}", v, t)
        else:
            run.status, run.error = "error", "No answer from 192.0.2.9:80: timed out"
        self.live.heard(run, t, ok)
        self.desk.heard(run, t, ok)

    def says(self, cid, t):
        return self.live.state(self.poller.run(cid), self.live.channel(cid), t)

    def close(self):
        self.poller.stop()
        self.history.close()
        self.log.close()


@pytest.fixture
def bench(tmp_path):
    b = Bench(tmp_path)
    yield b
    b.close()


def test_steady_varying_and_a_load_coming_on(bench):
    bench.add("plug")
    for i in range(200):
        bench.read("plug", T + i * 2, power=40 + (i % 3) * 0.3, voltage=120.0)
    assert bench.says("plug", T + 400)["says"] == "Steady for the last 5 min."
    bench.read("plug", T + 402, power=140, voltage=119.0)
    assert bench.says("plug", T + 410)["says"] == "A load came on 8 s ago, peak 140 W."
    for i in range(120):
        bench.read("plug", T + 404 + i * 2, power=140 if i % 40 < 20 else 40, voltage=119.0)
    assert bench.says("plug", T + 643)["says"].startswith("Between 40.") and "140 W" in bench.says("plug", T + 643)["says"]
    assert bench.says("plug", T + 700)["chip"] == "Late"


def test_nothing_drawn_and_no_mains(bench):
    bench.add("plug")
    for i in range(5):
        bench.read("plug", T + i * 2, power=0.0, voltage=120.0)
    assert bench.says("plug", T + 9)["says"] == "Nothing is drawing power."
    bench.read("plug", T + 10, power=0.0, voltage=0.0, current=0.0)
    assert "0 V" in bench.says("plug", T + 11)["says"]


def test_higher_than_usual(bench):
    bench.add("plug")
    bench.log.add_samples([(T - 86400 + i * 30, "plug.power", 50.0 + i % 5) for i in range(2000)])
    bench.history.add_up(T)
    bench.read("plug", T - 40, power=50)
    bench.live.slow(T)
    for i in range(60):
        bench.read("plug", T + i * 2, power=52)
    assert bench.says("plug", T + 119)["says"] == "Steady for the last 5 min." or "usual" not in bench.says("plug", T + 119)["says"]
    for i in range(120):
        bench.read("plug", T + 120 + i * 2, power=52 + i * 0.7)      # creeping up: no load coming on
    assert bench.says("plug", T + 359)["says"].startswith("Higher than usual. It mostly reads 50.")


def test_the_total_is_what_is_drawn_once(bench):
    bench.add("plug")
    bench.add("rail", type="ina2xx")
    bench.add("solar", type="sunspec", host="192.0.2.8")
    bench.add("cell", type="ina2xx", address=0x41)
    bench.add("toy", type="demo")
    bench.settings.change(battery={"cell": {"volts": "voltage", "amps": "current", "empty": 10.5}})
    for cid, watts in (("plug", 100.0), ("rail", 20.0), ("solar", 3000.0), ("cell", 9.0), ("toy", 55.0)):
        bench.read(cid, T, power=watts, voltage=12.0, current=1.0)
    total = bench.live.total(T + 1)
    assert (total["watts"], total["n"]) == (120.0, 2)                 # not what is made, stored, or made up
    bench.settings.change(total={"rail": False, "solar": True})
    assert bench.live.total(T + 1)["watts"] == 3100.0
    bench.poller.save_channels([c for c in bench.poller.channels if c["id"] == "toy"])
    assert bench.live.total(T + 1)["watts"] == 55.0                   # with nothing real, the demo has the page to itself
    assert bench.live.summary(T + 1)["text"] == "55.0 W (simulated)"


def test_only_a_source_that_answered_and_stopped_is_news(bench):
    bench.add("gone")
    bench.add("plug")
    for i in range(3):
        bench.read("gone", T + i * 5, ok=False)
        bench.read("plug", T + i * 5, power=30.0)
    assert bench.live.summary(T + 15)["alerts"] == [] and bench.live.summary(T + 15)["text"] == "30.0 W, 1 not answering"
    bench.read("plug", T + 20, ok=False)
    assert bench.live.alerts(T + 60) == []                            # half a minute is a restart, not a fault
    alert, = bench.live.alerts(T + 90)
    assert alert["id"] == "silent:plug" and alert["title"] == "plug stopped answering" and "Errno" not in alert["text"]
    bench.read("plug", T + 100, power=30.0)
    assert bench.live.alerts(T + 101) == []


def test_an_alarm_is_a_notification_in_words(bench):
    bench.add("plug", title="Test bench")
    bench.poller.alarms.save({"plug.power": {"max": 15}, "plug.voltage": {"min": 110}})
    bench.read("plug", T, power=18.3, voltage=120.0)
    s = bench.live.summary(T + 12)
    assert s["tone"] == "bad" and s["badge"] == "1" and s["text"] == "18.3 W, 1 alarm"
    assert s["alerts"] == [{"id": "alarm:plug.power:above", "title": "Test bench is over 15 W", "tone": "bad", "text": s["alerts"][0]["text"]}]
    bench.read("plug", T + 100, power=18.3, voltage=100.0)
    assert [a["title"] for a in bench.live.alerts(T + 101)] == ["Test bench is over 15 W", "Test bench voltage is under 110 V"]
    bench.poller.save_channels([{**c, "enabled": False} for c in bench.poller.channels])
    assert bench.poller.alarms.active == {} and bench.live.alerts(T + 102) == []


def test_a_ups_on_its_battery_is_news(bench):
    bench.add("ups", type="nut", title="Rack UPS")
    bench.read("ups", T, soc=97.0, runtime=900.0)
    assert bench.live.alerts(T + 1) == []
    bench.read("ups", T + 5, faults=["On battery"], soc=95.0, runtime=840.0)
    alert, = bench.live.alerts(T + 6)
    assert alert["title"] == "Rack UPS: on battery" and alert["text"] == "It says it can run for 14 min."


def test_the_quarter_hour_before_a_restart_is_on_the_card(tmp_path):
    first = Bench(tmp_path)
    first.add("plug")
    for i in range(100):
        first.read("plug", T + i * 5, power=float(i))
    first.close()
    second = Bench(tmp_path)
    second.read("plug", T + 505, power=100.0)
    points = [p for p in second.live.channel("plug").points(T + 506, 2) if p is not None]
    assert len(points) > 45 and points == sorted(points)
    second.close()


def test_a_slow_source_is_one_line_and_not_dots():
    from power_monitor.live import Channel
    c = Channel()
    for i in range(20):
        c.add(T + i * 45, 5.0)
    assert None not in c.points(T + 19 * 45 + 30, 45)[10:]


# Batteries -------------------------------------------------------------------------------------------

CELL = {"volts": "voltage", "amps": "current", "empty": 10.8, "capacity": 6.2, "full_at": T, "reverse": False}


def run_down(seconds, step=20):
    ticks = [T + i * step for i in range(int(seconds / step))]
    return [[t, demo.battery(t - T)["voltage"]] for t in ticks], [[t, demo.battery(t - T)["current"]] for t in ticks]


def test_time_left_by_charge_and_by_voltage():
    volts, amps = run_down(7200)
    e = battery.estimate(CELL, volts, amps, T + 7200)
    assert e["state"] == "discharging" and e["by"] == "charge"
    assert e["used"] == pytest.approx(3.0, rel=0.02) and e["percent"] == pytest.approx(51.6, abs=1.5)
    assert e["left"] == pytest.approx((6.2 - 3.0) / 1.5 * 3600, rel=0.03)
    e = battery.estimate({**CELL, "capacity": None, "full_at": None}, volts, amps, T + 7200)
    assert e["by"] == "voltage" and e["since"] == pytest.approx(T, abs=30)
    assert 7200 < e["left"] < 4 * 7200                # past the true two hours: said on the page to be the most it can be


def test_a_battery_that_is_empty_resting_or_charging():
    volts, amps = run_down(14400)
    e = battery.estimate(CELL, volts, amps, T + 14400)
    assert e["state"] == "empty" and e["gave"] == pytest.approx(6.0, rel=0.02) and e["left"] is None
    rest = [[T + i, 12.7] for i in range(100)], [[T + i, 0.001] for i in range(100)]
    assert battery.estimate(CELL, *rest, T + 100)["state"] == "resting"
    assert battery.estimate(CELL, rest[0], [[t, -2.0] for t, _ in rest[1]], T + 100)["state"] == "charging"
    assert battery.estimate(CELL, *rest, T + 5000)["state"] == "unknown"        # nobody has read it for an hour
    assert battery.estimate(CELL, [], [], T)["state"] == "unknown"


def test_too_little_to_go_on_says_nothing():
    volts, amps = run_down(200)
    assert battery.estimate({**CELL, "capacity": None, "full_at": None}, volts, amps, T + 200)["left"] is None


def test_a_battery_that_was_full_days_ago(bench):
    """The current goes back to when it was full; the fall of the voltage needs the last half hour, however long ago that was."""
    start = T - 5 * 86400
    bench.log.add_samples([row for i in range(5 * 1440) for row in (
        (start + i * 60, "cell.current", 0.1), (start + i * 60, "cell.voltage", 13.0 - i * 60 / 86400 * 0.2))])
    bench.history.add_up(T)
    cfg = {"volts": "voltage", "amps": "current", "empty": 10.5, "capacity": 100.0, "reverse": False, "full_at": start}
    e = bench.live.cell("cell", cfg, T)
    assert e["used"] == pytest.approx(12.0, rel=0.02) and e["by"] == "voltage"
    assert e["left"] == pytest.approx((12.0 - 10.5) / 0.2 * 86400, rel=0.05)


def test_a_gap_is_not_counted_as_drawn():
    amps = [[T + i * 10, 2.0] for i in range(361)] + [[T + 36000 + i * 10, 2.0] for i in range(361)]
    assert battery.net_charge(amps, T) == pytest.approx(4.0, rel=0.01)


# Inrush -------------------------------------------------------------------------------------------------

class Starting(FakeIna238):
    """A motor that is switched on after 200 readings of the shunt."""

    def __init__(self):
        super().__init__(shunt_v=0.0, bus_v=12.0)
        self.n = 0

    def read(self, reg, n):
        if reg == 0x04:
            self.n += 1
            t = self.n - 200
            self.shunt_v = 0.015 * (0 if t < 0 else 1.0 + 6.0 * math.exp(-t / 40))
        return super().read(reg, n)


def test_inrush_is_caught_and_the_chip_put_back():
    chip = Starting()
    clock = {"t": 0.0}

    def tick():
        clock["t"] += 0.0005
        return clock["t"]

    ready = []
    d = Ina2xx(channels.check({"type": "ina2xx", "id": "x"}, {}), I2CBus(1, lambda n: FakeSMBus({0x40: chip})))
    normal = d.read().values["current"]["value"]
    assert normal == 0.0 and chip.regs[0x01] == 0xFB6A

    class Never:
        def is_set(self):
            return False

    got = d.burst(1.0, Never(), 30.0, ready.append, clock=tick)
    assert chip.regs[0x01] == 0xA490 and ready == [0.0]
    m = inrush.measure(got["rows"], got["quiet"])
    assert m["peak"] == pytest.approx(7.0, abs=0.05) and m["peak_ms"] < 2 and m["settled"] == pytest.approx(1.0, abs=0.02)
    assert 30 < m["settle_ms"] < 100 and got["rows"][0][0] < 0
    thin = inrush.thin(got["rows"], 100)
    assert len(thin) <= 101 and max(r[1] for r in thin) == max(r[1] for r in got["rows"])
    d.read()
    assert chip.regs[0x01] == 0xFB6A                       # averaging again


def test_inrush_gives_up_when_nothing_comes_on():
    d = Ina2xx(channels.check({"type": "ina2xx", "id": "x"}, {}), I2CBus(1, lambda n: FakeSMBus({0x40: FakeIna238(shunt_v=0.0)})))
    clock = {"t": 0.0}

    def tick():
        clock["t"] += 0.01
        return clock["t"]

    class Never:
        def is_set(self):
            return False

    assert d.burst(1.0, Never(), 5.0, clock=tick)["rows"] == []


def test_a_fast_source_catches_the_first_second_by_itself(bench):
    bench.add("rail", type="ina2xx", interval=0.2)
    for i in range(10):
        bench.read("rail", T + i * 0.2, power=0.5, voltage=12.0, current=0.04)
    for i, w in enumerate((60.0, 84.0, 30.0, 14.0, 12.0, 12.0, 12.0)):
        bench.read("rail", T + 2 + i * 0.2, power=w, voltage=12.0, current=w / 12)
    seen = bench.live.channel("rail").inrush
    assert seen["peak"] == 84.0 and seen["settled"] == 12.0
    event, = [e for e in bench.log.events() if e["kind"] == "load-on"]
    assert "Peak 84.0 W in the first second, then 12.0 W." == words.story(event, {"rail": "Rail"}, lambda s: "W", {})["text"]


# The supply -------------------------------------------------------------------------------------------------

@pytest.fixture
def psu(bench, korad):
    """A Korad on the network of the test, with its output on."""
    korad.on, korad.vset, korad.iset = True, 12.0, 1.0
    bench.add("psu", type="scpi", transport="tcp", host="127.0.0.1", tcp_port=korad.port, title="Bench supply")
    bench.poller.listeners += [bench.live.heard, bench.desk.heard]
    assert bench.poller.poll_now("psu")["status"] == "ok"
    return bench


def writes(etc, on=True):
    path = etc / "power-monitor.allow-writes"
    path.write_text(json.dumps({"by": "test"})) if on else path.unlink()


def test_the_front_panel_in_words(psu, korad):
    v = psu.desk.view("psu")
    assert (v["on"], v["volts"], v["amps"], v["set_volts"], v["set_amps"], v["mode"]) == (True, 12.0, 0.25, 12.0, 1.0, "Constant voltage")
    assert v["allowed"] is False and v["limits"]["voltage"] == [0.0, 31.0] and v["simulated"] is False


def test_the_timer_switches_off_without_a_page(psu, korad, etc):
    writes(etc)
    now = psu.poller.run("psu").updated
    psu.desk.set_timer("psu", {"until": now + 60})
    psu.desk.tick(now + 59)
    assert korad.on
    psu.desk.tick(now + 61)
    assert not korad.on and psu.settings.timers == {}
    run, = psu.desk.log("psu")
    assert run["why"] == "Switched off by the timer." and run["volts"] == 12.0


def test_the_timer_is_still_there_after_a_restart(psu, korad, etc, tmp_path):
    writes(etc)
    psu.desk.set_timer("psu", {"until": T})
    again = Settings(tmp_path / "panel.json")
    assert again.timers == {"psu": {"until": T, "below": None}}


def test_a_timer_that_cannot_switch_off_says_so(psu, korad, etc):
    with pytest.raises(PermissionError):
        psu.desk.set_timer("psu", {"until": T})                    # writes are off: no false promise
    writes(etc)
    now = psu.poller.run("psu").updated
    psu.desk.set_timer("psu", {"until": now + 1})
    writes(etc, on=False)
    psu.desk.tick(now + 2)
    assert korad.on
    alert, = psu.live.alerts(now + 2)
    assert alert["title"] == "Bench supply may still be on" and "writes are off" in alert["text"]
    writes(etc)
    psu.desk.tick(now + 3)                                          # tried again until it goes
    assert not korad.on and psu.live.alerts(now + 3) == []


def test_off_when_the_battery_takes_no_more(psu, korad, etc):
    writes(etc)
    now = psu.poller.run("psu").updated
    psu.desk.set_timer("psu", {"below": 0.3})                       # the fake draws 0.25 A
    for i in range(9):
        psu.poller.run("psu").updated = now + i
        psu.desk.tick(now + i)
    assert korad.on
    psu.poller.run("psu").updated = now + 11
    psu.desk.tick(now + 11)
    assert not korad.on and psu.desk.log("psu")[0]["why"] == "Switched off when the current fell under 0.3 A."


def test_a_timer_needs_an_output_that_is_on(psu, korad, etc):
    writes(etc)
    korad.on = False
    psu.poller.poll_now("psu")
    with pytest.raises(SettingsError, match="Switch the output on"):
        psu.desk.set_timer("psu", {"until": T})
    for bad in ({}, {"until": "soon"}, {"below": -1}, None):
        with pytest.raises(SettingsError):
            korad.on = True
            psu.poller.poll_now("psu")
            psu.desk.set_timer("psu", bad)


def test_a_run_adds_up_and_knows_who_ended_it(bench):
    run = bench.add("psu", type="demo", kind="supply")
    run.driver.on = True

    def at(t, amps, on=1):
        run.driver.on = bool(on)
        reading = run.driver.read_sync().public()
        reading["values"]["current"]["value"], reading["values"]["voltage"]["value"] = amps, 10.0
        run.reading, run.status, run.updated = reading, "ok", t
        bench.desk.heard(run, t, True)

    for i in range(361):
        at(T + i * 10, 2.0)
    at(T + 3610, 0.0, on=0)
    got, = bench.desk.log("psu")
    assert got["wh"] == pytest.approx(20.0, rel=0.01) and got["ah"] == pytest.approx(2.0, rel=0.01) and got["seconds"] == 3610
    assert got["why"] == "Switched off at the supply."
    assert "ran for 1 h" in words.story(bench.log.events(kind="run")[0], {"psu": "PSU"}, lambda s: "", {})["title"]


def test_the_demo_supply_needs_no_switch_and_a_real_one_does(psu, korad):
    psu.add("toy", type="demo", kind="supply")
    psu.poller.poll_now("toy")
    p = psu.supplies.prepare({"channel": "toy", "op": "output_on"})
    assert p["confirm"] and p["says"] == "The output will come on at 12 V with a 2 A limit."
    assert psu.supplies.commit(p["token"], {"channel": "toy", "op": "output_on"})["ok"]
    with pytest.raises(PermissionError):
        psu.supplies.prepare({"channel": "psu", "op": "output_on"})
    with pytest.raises(PermissionError):
        psu.supplies.commit(None, {"channel": "psu", "op": "output_off"})
    assert korad.on


def test_the_question_leaves_out_the_command(psu, korad, etc):
    writes(etc)
    p = psu.supplies.prepare({"channel": "psu", "op": "set_voltage", "value": 5})
    assert "VSET1" in p["summary"] and p["says"] == "The voltage goes to 5 V. The output is on: the new setting takes effect at once."
