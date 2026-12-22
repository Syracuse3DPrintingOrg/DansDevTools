"""The tool on a header that is not there: what it must refuse, and what must be off again afterwards."""

import json
import time

import pytest

from header_io import board, hardware, maker, rt, sigrok
from header_io.pins import Pins


def pin(client, gpio):
    return client.get(f"/api/pins/{gpio}").json()


def until(check, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = check()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


# ---------- What a pin is ----------

def test_the_header_is_the_header():
    # Pin 1 is 3.3 V, 2 and 4 are 5 V, and these eight are ground: get this wrong and somebody's board burns.
    assert [i for i, w in enumerate(board.HEADER, 1) if w == "3V3"] == [1, 17]
    assert [i for i, w in enumerate(board.HEADER, 1) if w == "5V"] == [2, 4]
    assert [i for i, w in enumerate(board.HEADER, 1) if w == "GND"] == [6, 9, 14, 20, 25, 30, 34, 39]
    assert sorted(board.PLACE) == list(range(28)) and len(board.HEADER) == 40
    assert {g: board.PLACE[g] for g in (2, 3, 4, 14, 15, 17, 18, 10, 9, 11, 8, 7, 21)} == {
        2: 3, 3: 5, 4: 7, 14: 8, 15: 10, 17: 11, 18: 12, 10: 19, 9: 21, 11: 23, 8: 24, 7: 26, 21: 40}


def test_what_pinctrl_prints():
    # As a Raspberry Pi 4 prints it (kernel 6.18), and as a Raspberry Pi 5 does for a pin with nothing on it.
    got = hardware.parse_pinctrl(" 2: a0    pu | hi // GPIO2 = SDA1\n 7: op -- pu | hi // GPIO7 = output\n"
                                 "14: a5    pn | hi // GPIO14 = TXD1\n17: ip    pd | lo // GPIO17 = input\n"
                                 "22: no    pd | -- // GPIO22 = none\n")
    assert got[2] == {"function": "SDA1", "alt": "a0", "pull": "up", "level": 1}
    assert got[7]["function"] == "output" and got[14]["pull"] == "none" and got[17]["level"] == 0
    assert got[22] == {"function": "none", "alt": "", "pull": "down", "level": None}


def test_a_pin_the_kernel_has_is_taken_though_it_gives_no_name(tmp_path, demo):
    # libgpiod says "in use" with an empty name for the I2C and SPI pins of a Raspberry Pi.
    from types import SimpleNamespace as N

    class Chip:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def get_line_info(self, n): return N(used=n in (2, 7), consumer="spi0 CS1" if n == 7 else "", direction=None, bias=N(name="X"))
    hw = hardware.Hardware.__new__(hardware.Hardware)
    hw.chip, hw._map, hw.gpiod = "x", None, N(Chip=Chip, line=N(Direction=N(OUTPUT=1)))
    hw._pinctrl = lambda *a: "\n".join(f"{n}: {'a0' if n == 2 else 'ip'} pu | hi // GPIO{n} = {'SDA1' if n == 2 else 'input'}"
                                       for n in range(28))
    got = hw.read()
    assert got[2]["consumer"] == "kernel" and got[7]["consumer"] == "spi0 CS1" and got[17]["consumer"] == ""


def test_functions_are_words():
    assert board.words("SPI0_CE1_N") == "SPI 0 chip select 1" and board.words("TXD1") == "Serial 1 transmit (TXD)"
    assert board.words("PWM0_1") == "Hardware PWM 0, channel 1" and board.words("SOMETHING") == "SOMETHING"
    assert board.in_words(["SA5", "SDA3", "-", "GPCLK0"])[-1] == "Parallel memory bus"


def test_taken_pins_say_by_whom_and_cannot_be_driven(make):
    client = make()
    assert pin(client, 4)["by"] == "the 1-Wire driver" and pin(client, 8)["by"] == "SPI, as its chip select"
    assert pin(client, 2)["state"] == "taken" and "I2C 1 data" in pin(client, 2)["by"]
    for gpio in (2, 4, 8, 11):
        r = client.post(f"/api/pins/{gpio}", json={"do": "output", "level": 1})
        assert r.status_code == 409 and "in use by" in r.json()["detail"]


def test_nothing_is_set_until_writes_are_on(make):
    client = make(writes=False)
    for body in ({"do": "output", "level": 1}, {"do": "input", "pull": "up"}, {"do": "blink", "hz": 2}, {"do": "hold", "level": 1},
                 {"do": "test"}, {"do": "put_back"}):
        assert client.post("/api/pins/17", json=body).status_code == 403
    for path, body in (("/api/make", {"mode": "pwm", "gpio": 18, "hz": 100, "duty": 50}), ("/api/i2c/1/118/write", {"data": [1]}),
                       ("/api/i2c/1/32/act", {"do": "pin", "driver": "mcp23017", "pin": 1, "level": 1}), ("/api/pins/test", None),
                       ("/api/spi/0.0/send", {"data": "9F", "hz": 1000000, "mode": 0})):
        assert client.post(path, json=body).status_code == 403
    assert pin(client, 17)["state"] == "free"


def test_another_sites_page_cannot_act(make):
    client = make()
    r = client.post("/api/pins/17", json={"do": "output", "level": 1}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403 and pin(client, 17)["state"] == "free"


# ---------- Setting pins ----------

def test_an_output_is_an_input_again_when_let_go(make, demo):
    client = make()
    assert client.post("/api/pins/17", json={"do": "output", "level": 1}).json()["use"] == "output"
    assert pin(client, 17)["level"] == 1 and "GPIO 17" in client.get("/api/summary").json()["text"]
    client.post("/api/pins/17", json={"do": "output", "level": 0})
    assert demo.board.pins[17]["out"] == 0
    assert client.post("/api/pins/release", json={}).json()["released"] == 1
    assert demo.board.pins[17]["function"] == "input" and client.get("/api/summary").json()["text"] == "Nothing driven"


def test_pins_left_driven_by_a_crash_are_inputs_at_the_next_start(tmp_path, demo):
    first = Pins(demo.board, tmp_path)
    first.set_output(27, 1)
    demo.board.pins[27]["consumer"] = ""        # killed: the kernel frees the pin and leaves it driven
    assert demo.board.pins[27]["function"] == "output"
    Pins(demo.board, tmp_path)
    assert demo.board.pins[27]["function"] == "input"


def test_a_pin_another_program_drives_is_left_alone_at_the_start(tmp_path, demo):
    (tmp_path / "driven.json").write_text('{"driven": [27], "was": {}}')
    demo.board.pins[27].update(function="output", consumer="fan")
    Pins(demo.board, tmp_path)
    assert demo.board.pins[27]["function"] == "output"


@pytest.mark.parametrize("text", ["", "[1, 2]", '{"driven": ["x", 99], "was": {"a": 1}}', "null"])
def test_a_broken_state_file_does_not_stop_the_tool(tmp_path, demo, text):
    (tmp_path / "driven.json").write_text(text)
    Pins(demo.board, tmp_path)


def test_a_held_button_lets_go_when_the_finger_is_gone(make, demo):
    client = make()
    client.post("/api/pins/17", json={"do": "hold", "level": 1})
    assert demo.board.pins[17]["out"] == 1 and demo.board.pins[17]["function"] == "output"
    until(lambda: demo.board.pins[17]["function"] == "input", 3)


def test_the_console_pin_asks_first_and_can_be_put_back(make, demo):
    client = make()
    asked = client.post("/api/pins/14", json={"do": "output", "level": 1}).json()
    assert "serial console" in asked["says"] and demo.board.pins[14]["function"] == "TXD1"
    # The yes was for GPIO 14, not for its neighbour, and it is good once.
    assert "confirm" in client.post("/api/pins/15", json={"do": "output", "level": 1, "confirm": asked["confirm"]}).json()
    asked = client.post("/api/pins/14", json={"do": "output", "level": 1}).json()
    done = client.post("/api/pins/14", json={"do": "output", "level": 1, "confirm": asked["confirm"]}).json()
    assert done["use"] == "output" and done["was"] == "Serial 1 transmit (TXD)"
    client.post("/api/pins/14", json={"do": "put_back"})
    assert demo.board.pins[14]["function"] == "TXD1" and demo.board.pins[14]["alt"] == "a5"


@pytest.mark.parametrize("path, body", [
    ("/api/pins/99", {"do": "input"}), ("/api/pins/17", {"do": "explode"}), ("/api/pins/17", {"do": "output", "level": 2}),
    ("/api/pins/17", {"do": "output", "level": True}), ("/api/pins/17", {"do": "blink", "hz": 1e9}),
    ("/api/pins/17", {"do": "blink", "hz": "2"}), ("/api/pins/17", {"do": "input", "pull": "sideways"}),
    ("/api/make", {"mode": "pwm", "gpio": 17, "hz": 1e6, "duty": 50}), ("/api/make", {"mode": "pwm", "gpio": 17, "hz": 100, "duty": 101}),
    ("/api/make", {"mode": "servo", "gpio": 17, "us": 9000, "lo_us": 1000, "hi_us": 2000, "seconds": 2}),
    ("/api/make", {"mode": "step", "gpio": 17, "dir_gpio": 17, "steps": 5, "speed": 100, "accel": 100}),
    ("/api/capture", {"source": "pins", "gpios": [17, 17], "seconds": 1}), ("/api/capture", {"source": "pins", "gpios": [], "seconds": 1}),
    ("/api/capture", {"source": "pins", "gpios": [17], "seconds": 1e9}),
    ("/api/capture", {"source": "pins", "gpios": [17], "seconds": 1, "trigger": {"kind": "edge", "gpio": 18, "edge": "rising"}}),
    ("/api/capture", {"source": "magic", "gpios": [17], "seconds": 1}), ("/api/measure", {"gpio": "17"}),
    ("/api/i2c/10/56/registers", {"start": 0, "count": 1}), ("/api/i2c/1/3/registers", {"start": 0, "count": 1}),
    ("/api/i2c/1/118/registers", {"start": 250, "count": 900}), ("/api/i2c/1/118/write", {"data": [256]}),
    ("/api/i2c/1/118/read", {"driver": "../etc"}), ("/api/i2c/1/64/read", {"driver": "ina219", "options": {"shunt": 0}}),
    ("/api/i2c/1/87/memory", {"size": 1000}), ("/api/spi/9.9/identify", {"hz": 1000000}),
    ("/api/spi/0.0/send", {"data": "xyz", "hz": 1000000, "mode": 0}), ("/api/spi/0.0/copy", {"size": 10**12, "hz": 1000000}),
    ("/api/w1/28-000000000000", {"name": "x"})])
def test_nonsense_is_refused_in_words(make, path, body):
    r = make().post(path, json=body)
    assert 400 <= r.status_code < 500
    says = r.json()["detail"]
    assert isinstance(says, str) and says.endswith(".") and "Error" not in says


def test_the_touch_screens_bus_is_never_reached(make):
    client = make()
    assert [b["n"] for b in client.get("/api/i2c").json()["buses"]] == [1]
    for n in (0, 10, 20, 21, 22):
        assert client.post(f"/api/i2c/{n}/scan").status_code == 404
        assert client.post(f"/api/i2c/{n}/93/registers", json={"start": 0, "count": 1}).status_code == 404


def test_self_test_moves_the_pin_and_puts_its_pull_back(make, demo):
    client = make()
    got = client.post("/api/pins/17", json={"do": "test"}).json()
    assert got["tone"] == "ok" and got["seen"] == got["sent"] == 100 and "works" in got["says"]
    assert demo.board.pins[17]["pull"] == "down" and demo.board.pins[17]["consumer"] == ""
    demo.board.held[22] = 0
    assert "holds GPIO 22 low" in client.post("/api/pins/22", json={"do": "test"}).json()["says"]


def test_what_goes_where_passes_over_pins_in_use(make, demo):
    client = make()
    led = client.get("/api/jobs/led").json()
    assert led["wires"][0]["gpio"] == 17 and led["next"]["pin"] == 17
    client.post("/api/pins/17", json={"do": "output", "level": 1})
    assert client.get("/api/jobs/led").json()["wires"][0]["gpio"] == 27
    # A bus that is on has its pins, which is as it should be. The console on the serial pins is worth saying.
    assert client.get("/api/jobs/i2c").json()["problems"] == [] == client.get("/api/jobs/display").json()["problems"]
    assert "serial console" in client.get("/api/jobs/uart").json()["problems"][0]
    demo.board.pins[2].update(function="input", consumer="")
    demo.board.pins[18].update(function="output", consumer="fan")
    time.sleep(0.2)       # what the pins do is read afresh after 0.15 s
    assert "I2C is off" in client.get("/api/jobs/i2c").json()["problems"][0]
    assert "GPIO 18 is in use" in client.get("/api/jobs/servo").json()["problems"][0]
    for job in client.get("/api/jobs").json():
        wires = client.get(f"/api/jobs/{job['id']}").json()["wires"]
        places = [w["place"] for w in wires]
        assert len(set(places)) == len(places) or job["id"] in ("i2c",), job["id"]
        for w in wires:     # what the list says and what the drawing lights are the same pin
            what = board.HEADER[w["place"] - 1]
            assert (what == w["gpio"]) if w["gpio"] is not None else board.SUPPLY[what][0] == w["name"]


# ---------- Signals ----------

def test_measuring_a_signal(make, demo):
    client = make(writes=False)       # looking needs no switch
    client.post("/api/measure", json={"gpio": 23})
    got = until(lambda: (r := client.get("/api/measure").json())["hz"] and r["edges"] > 50 and r)
    assert got["hz"] == pytest.approx(1000, rel=0.01) and got["duty"] == pytest.approx(30, abs=1) and got["missed"] == 0
    client.post("/api/measure/stop")
    assert demo.board.pins[23]["consumer"] == ""
    client.post("/api/measure", json={"gpio": 14})     # in use by the console: looked at without being held
    got = until(lambda: (r := client.get("/api/measure").json())["how"] == "burst" and r)
    assert got["borrowed"] and demo.board.pins[14]["function"] == "TXD1" and got["level"] == 1


def test_a_signal_stops_when_nobody_asks_after_it(make, demo, monkeypatch):
    monkeypatch.setattr(maker, "QUIET_S", 0.6)
    client = make()
    client.post("/api/make", json={"mode": "pwm", "gpio": 18, "hz": 200, "duty": 25})
    got = until(lambda: (r := client.get("/api/make").json()).get("edges", 0) > 20 and r)
    assert got["on"] and "GPIO 18" in client.get("/api/summary").json()["text"]
    assert client.post("/api/make/change", json={"duty": 75}).json()["ok"]
    assert client.post("/api/make/change", json={"duty": 175}).status_code == 409
    until(lambda: demo.board.pins[18]["function"] == "input", 5)
    assert client.get("/api/summary").json()["text"] == "Nothing driven"


def test_a_train_of_pulses_sends_exactly_that_many(make):
    client = make()
    client.post("/api/make", json={"mode": "train", "gpio": 18, "count": 25, "width_us": 500, "period_us": 2000})
    got = until(lambda: not (r := client.get("/api/make").json())["on"] and r)
    assert got["says"] == "Done." and got["sent"] == got["total"] == 25


def test_the_signals_as_they_are_made():
    def first(spec, n):
        out, t = [], 0
        for gap, change in rt.edges(spec, dict(spec)):
            out.append((t, change))
            t += gap
            if len(out) == n:
                break
        return out, t
    out, t = first({"mode": "pwm", "gpio": 1, "hz": 1000, "duty": 25}, 4)
    assert [(a, c[1]) for a, c in out] == [(0, 1), (250_000, 0), (1_000_000, 1), (1_250_000, 0)]
    out, _ = first({"mode": "servo", "gpio": 1, "us": 1500, "lo_us": 1000, "hi_us": 2000}, 3)
    assert out[1][0] == 1_500_000 and out[2][0] == 20_000_000
    out, t = first({"mode": "train", "gpio": 1, "count": 3, "width_us": 10, "period_us": 100, "level": 1}, 99)
    assert len(out) == 6 and t == 300_000
    steps, _ = first({"mode": "step", "gpio": 1, "dir_gpio": 2, "dir": 1, "steps": 400, "speed": 1000, "accel": 2000}, 9999)
    assert steps[0][1] == {2: 1} and sum(1 for _, c in steps if c.get(1) == 1) == 400
    rises = [t for t, c in steps if c.get(1) == 1]
    gaps = [b - a for a, b in zip(rises, rises[1:])]
    assert gaps[0] > 5 * min(gaps) and gaps[-1] > 2 * min(gaps) and min(gaps) >= 999_000    # starts and stops gently
    assert all(b - a > 0 for a, b in zip(rises, rises[1:]))


def test_a_servo_sweep_stays_between_its_ends():
    spec = {"mode": "servo", "gpio": 1, "us": 1500, "lo_us": 1200, "hi_us": 1800, "sweep": True, "seconds": 0.5}
    state, highs = dict(spec), []
    for gap, change in rt.edges(spec, state):
        if change[1]:
            highs.append(gap / 1000)
        if len(highs) > 120:
            break
    assert 1200 <= min(highs) < 1230 and 1770 < max(highs) <= 1800


# ---------- Captures ----------

class Register:
    """One level for each look."""

    def __init__(self, levels):
        self.levels = iter(levels)

    def __getitem__(self, _):
        return next(self.levels)


def test_the_fast_look_waits_for_its_trigger_and_keeps_changes():
    def look(levels, trigger, ns=100, forced=None, **more):
        clock = iter(range(0, 10**12, more.pop("tick", 10)))
        return rt.collect(Register(levels), 0, lambda: next(clock), {"mask": 3, "ns": ns, "trigger": trigger, **more}, forced)
    rising = {"care": 1, "want": 1, "edge": True}
    # High from the start is not an edge. The other pin (bit 1) changes too and does not set it off.
    got = look([1, 3, 1, 0, 2, 0, 1, 1, 1, 0, 0, 1] + [1] * 9999, rising, ns=1000)
    levels = [c[1] for c in got["changes"]]
    assert got["triggered"] and levels == [1, 3, 1, 0, 2, 0, 1, 0, 1]     # with what came before it
    assert [c[1] for c in got["changes"] if c[0] >= got["at"]] == [1, 0, 1]
    assert look([1] * 9999, {"care": 1, "want": 1})["at"] is None         # a level that is there needs no waiting
    late = look([0] * 200 + [1] * 9999, {"care": 1, "want": 1})
    assert late["at"] is not None and late["changes"][-1][1] == 1
    assert look([2, 2, 0] + [0] * 9999, {"care": 2, "want": None, "edge": True})["at"] is not None
    assert look([0] * 99999, rising, wait=1e-6) == {"triggered": False}
    assert look([0] * 99999, rising, wait=1, forced=[1])["triggered"]
    # Pins nobody asked for do not count as changes.
    assert len(look([0, 4, 8, 4, 0] * 4000, None)["changes"]) == 1


def capture_of(client, body):
    client.post("/api/capture", json=body).raise_for_status()
    state = until(lambda: (r := client.get("/api/capture").json())["state"] in ("done", "failed") and r, 6)
    assert state["state"] == "done", state["says"]
    return client.get(f"/api/captures/{state['id']}").json()


def test_capture_decode_and_export(make):
    client = make(writes=False)
    cap = capture_of(client, {"source": "burst", "gpios": [5, 6, 24], "seconds": 0.1,
                              "trigger": {"kind": "edge", "gpio": 5, "edge": "falling"}})
    assert cap["trigger"] is not None and cap["channels"][0]["edges"] > 10
    best = client.get(f"/api/captures/{cap['id']}/guess").json()
    assert best[0]["decoder"] == "i2c" and best[0]["lines"] == {"scl": 1, "sda": 0}
    got = client.post(f"/api/captures/{cap['id']}/decode", json=best[0]).json()
    assert "0x76" in got["says"]
    assert "$enddefinitions" in client.get(f"/api/captures/{cap['id']}/file.vcd").text
    assert client.get(f"/api/captures/{cap['id']}/file.csv").text.startswith('time_s,"GPIO 5"')
    assert len(client.get(f"/api/captures/{cap['id']}/edges").content) == 8 * cap["edges"]
    slow = capture_of(client, {"source": "pins", "gpios": [23], "seconds": 0.2})
    assert 380 <= slow["edges"] <= 420 and slow["missed"] == 0
    assert client.get("/api/captures").json()[0]["id"] == slow["id"]
    assert client.delete(f"/api/captures/{slow['id']}").json()["ok"]
    assert client.get(f"/api/captures/{slow['id']}").status_code == 404
    assert client.get("/api/captures/..%2f..%2fetc").status_code == 404


def test_a_pin_in_use_is_only_watched_from_outside(make):
    client = make()
    r = client.post("/api/capture", json={"source": "pins", "gpios": [14], "seconds": 0.1})
    assert r.status_code == 409 and "Fast Burst" in r.json()["detail"]
    client.post("/api/pins/17", json={"do": "output", "level": 1})
    assert client.post("/api/capture", json={"source": "pins", "gpios": [17], "seconds": 0.1}).status_code == 409
    assert pin(client, 17)["use"] == "output"
    assert capture_of(client, {"source": "burst", "gpios": [14, 17], "seconds": 0.005})["channels"][1]["first"] == 1
    assert pin(client, 17)["use"] == "output"


def test_a_trigger_that_does_not_come_can_be_stopped_or_forced(make):
    client = make()
    body = {"source": "pins", "gpios": [22], "seconds": 0.05, "trigger": {"kind": "edge", "gpio": 22, "edge": "rising"}}
    client.post("/api/capture", json=body)
    until(lambda: client.get("/api/capture").json()["state"] == "waiting")
    assert pin(client, 22)["use"] == "capture"
    client.post("/api/capture/stop")
    end = until(lambda: (r := client.get("/api/capture").json())["state"] == "failed" and r)
    assert "before the trigger" in end["says"] and until(lambda: pin(client, 22)["state"] == "free")
    client.post("/api/capture", json=body)
    client.post("/api/capture/trigger")
    until(lambda: client.get("/api/capture").json()["state"] == "done")


def test_only_the_last_twenty_captures_are_kept(make, tmp_path):
    client = make()
    ids = [client.post("/api/captures/example").json()["id"] for _ in range(23)]
    kept = [c["id"] for c in client.get("/api/captures").json()]
    assert len(kept) == 20 and ids[-1] in kept
    assert len(list((tmp_path / "state/captures").glob("*.json"))) == 20


# ---------- sigrok ----------

SHOW = """ID: uart
Name: UART
Long name: Universal Asynchronous Receiver/Transmitter
Description: Asynchronous, serial bus.
License: gplv2+
Possible decoder input IDs:
- logic
Possible decoder output IDs:
- uart
Annotation classes:
- rx-data: RX data
Required channels:
None.
Optional channels:
- rx (RX): UART receive line
- tx (TX): UART transmit line
Options:
- baudrate: Baud rate (default 115200)
- parity: Parity ('none', 'odd', 'even', 'zero', 'one', 'ignore', default 'none')
- rx_packet_delim: RX packet delimiter (decimal) (default -1)
Documentation:
- not an option: (default 1)
"""
TRACE = """{"traceEvents": [
{"ph": "B", "ts": 907.000000, "pid": "uart-1", "tid": "RX", "name": "48"},
{"ph": "E", "ts": 1741.000000, "pid": "uart-1", "tid": "RX", "name": "48"},
{"ph": "B", "ts": 1947.000000, "pid": "uart-1", "tid": "RX warnings", "name": "Frame error"},
{"ph": "E", "ts": 2781.000000, "pid": "uart-1", "tid": "RX warnings", "name": "Frame error"}
]}
"""


@pytest.fixture
def sigrok_cli(tmp_path, monkeypatch):
    """A sigrok-cli that answers as 0.7.2 does and writes down how it was called."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "show.txt").write_text(SHOW)
    (folder / "trace.txt").write_text(TRACE)
    script = folder / "sigrok-cli"
    script.write_text(f"""#!/usr/bin/env python3
import sys, json, shutil
args = sys.argv[1:]
open({str(folder / 'calls')!r}, 'a').write(json.dumps(args) + '\\n')
if args == ['-L']:
    print('Supported hardware drivers:\\n  fx2lafw  fx2lafw\\n\\nSupported protocol decoders:\\n  uart                 Universal')
elif '--show' in args:
    print(open({str(folder / 'show.txt')!r}).read())
elif '--protocol-decoder-jsontrace' in args:
    shutil.copy(args[args.index('-i') + 1], {str(folder / 'given.bin')!r})
    print(open({str(folder / 'trace.txt')!r}).read())
else:
    sys.exit('No devices found.')
""")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    return folder


def test_sigrok_decoders(make, sigrok_cli):
    client = make(writes=False)
    got = until(lambda: (r := client.get("/api/decoders").json())["ready"] and r)
    uart = got["decoders"][0]
    assert uart["name"] == "UART" and [c["id"] for c in uart["channels"]] == ["rx", "tx"]
    assert [(o["id"], o["default"], o["choices"][:2]) for o in uart["options"]] == [
        ("baudrate", "115200", []), ("parity", "none", ["none", "odd"]), ("rx_packet_delim", "-1", [])]
    cap = client.post("/api/captures/example").json()
    ask = {"stack": [{"id": "uart", "channels": {"rx": 2}, "options": {"baudrate": "9600", "parity": "none"}}]}
    out = client.post(f"/api/captures/{cap['id']}/decode", json=ask).json()
    assert [(i["row"], i["t0"], i["t1"], i["text"], i["kind"]) for i in out["items"]] == [
        ("RX", 907000, 1741000, "48", "data"), ("RX warnings", 1947000, 2781000, "Frame error", "bad")]
    assert out["order"] == ["RX", "RX warnings"] and out["says"] == "UART: 48. 1 warning."
    call = json.loads((sigrok_cli / "calls").read_text().splitlines()[-1])
    assert call[call.index("-P") + 1] == "uart:rx=2:baudrate=9600"
    assert (sigrok_cli / "given.bin").stat().st_size > 1000
    for bad in ({"id": "uart; rm", "channels": {}}, {"id": "uart", "channels": {"rx": 9}},
                {"id": "uart", "channels": {"rx": 2}, "options": {"parity": "none:x=1"}},
                {"id": "uart", "channels": {"rx": 2}, "options": {"baudrate": "9600,i2c"}}):
        assert client.post(f"/api/captures/{cap['id']}/decode", json={"stack": [bad]}).status_code == 409


def test_usb_analyzers_from_a_scan():
    found = sigrok.Analyzers.parse_scan(
        "The following devices were found:\ndemo - Demo device with 13 channels: D0 D1\n"
        "fx2lafw:conn=1.15 - Saleae Logic with 8 channels: D0 D1 D2 D3 D4 D5 D6 D7\n")
    assert found == [{"id": "fx2lafw:conn=1.15", "driver": "fx2lafw", "name": "Saleae Logic",
                      "channels": [f"D{i}" for i in range(8)]}]


def test_what_one_page_calls_in_another_is_there_before_that_page_is_opened():
    # A page is built when it is first shown. A function made while building it is missing until then.
    import re
    from header_io.app import STATIC
    files = {p.name: p.read_text() for p in STATIC.glob("*.js")}
    made = re.compile(r"^ {4,}HD\.(\w+) = (?:function\b|[a-z]\w*;)", re.M)
    inside = {(name, fn) for name, text in files.items() for fn in made.findall(text)}
    assert inside     # the pattern still finds the ones there are
    for home, fn in inside:
        assert not [n for n, text in files.items() if n != home and re.search(rf"HD\.{fn}\(", text)], f"HD.{fn} from {home}"


def test_the_page_and_the_manifest(make):
    client = make()
    for path in ("/", "/panel", "/static/touch/touch.js", "/static/panel.js", "/healthz", "/favicon.ico"):
        assert client.get(path).status_code == 200
    assert client.get("/api/state").json()["demo"] is True
