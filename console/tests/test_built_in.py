"""The boards built into a tester: how one is known, and that nothing else writes to it."""
import json
import os
import subprocess
import sys

import pytest

from ddtlib import built_in, flight

S3 = {"usb": "303a:1001", "serial": "02:00:00:AA:10:01", "socket": "1-1.3"}
C6 = {"usb": "10c4:ea60", "serial": "887c0000ea1c", "socket": "1-1.4"}
PLAIN = {"usb": "1a86:7523", "serial": "", "socket": "1-1.2"}


@pytest.fixture
def etc(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    return tmp_path / "etc"


def test_a_board_is_known_by_its_number_and_a_plain_one_by_its_socket(etc):
    assert built_in.find(S3) is None
    for b, name in ((S3, "S3"), (C6, "C6"), (PLAIN, "Plain")):
        built_in.add(b, name)
    assert built_in.find({**S3, "socket": "1-2"})["how"] == "board"              # moved
    assert built_in.find({**S3, "usb": "303a:4001", "serial": "x"})["how"] == "socket"   # its firmware brings its own USB
    assert built_in.find({**S3, "serial": "02:00:00:AA:10:09"}) is None          # another board of the same make
    assert built_in.find({**S3, "serial": "02:00:00:AA:10:09", "socket": "1-2"}) is None
    assert built_in.find({**PLAIN, "socket": "1-1.1"}) is None and built_in.find(PLAIN)["name"] == "Plain"
    assert built_in.find({"usb": "1a86:7523", "serial": "", "socket": "2-1", "mac": "020000aa1001"})["name"] == "S3"


def test_numbers_that_every_adapter_has_tell_nothing(etc):
    built_in.add({"usb": "10c4:ea60", "serial": "0001", "socket": "1-1"}, "Inside")
    assert built_in.find({"usb": "10c4:ea60", "serial": "0001", "socket": "1-2"}) is None
    with pytest.raises(built_in.BuiltInError):
        built_in.add({"usb": "10c4:ea60", "serial": "0001", "socket": ""}, "Nowhere")


def test_marking_again_renames_and_the_mark_comes_off(etc):
    first = built_in.add(S3, "One")
    again = built_in.add(S3, "Two", "sdr-monitor", "SDR Monitor")
    assert again["id"] == first["id"] and [e["name"] for e in built_in.entries()] == ["Two"]
    assert "for SDR Monitor" in built_in.refusal(built_in.find(S3)) and not built_in.refusal(built_in.find(S3), "sdr-monitor")
    assert os.stat(etc / "built-in.json").st_mode & 0o777 == 0o644
    built_in.remove(first["id"])
    assert built_in.entries() == []


def test_a_damaged_list_stops_writes(etc):
    etc.mkdir()
    for text in ("{", "[]", '{"boards": [{"id": "x"}]}'):
        (etc / "built-in.json").write_text(text)
        with pytest.raises(built_in.BuiltInError, match="nothing was written"):
            built_in.find(S3)


def test_a_port_is_read_without_opening_it(tmp_path):
    dev = tmp_path / "sys/devices/usb1/1-1/1-1.3"
    (dev / "1-1.3:1.0/tty/ttyACM1").mkdir(parents=True)
    for k, v in (("idVendor", "303a"), ("idProduct", "1001"), ("serial", S3["serial"]), ("product", "USB JTAG")):
        (dev / k).write_text(v + "\n")
    (tmp_path / "sys/class/tty/ttyACM1").mkdir(parents=True)
    (tmp_path / "sys/class/tty/ttyACM1/device").symlink_to(dev / "1-1.3:1.0")
    got = built_in.on_port("/dev/ttyACM1", tmp_path)
    assert {k: got[k] for k in S3} == S3 and [p["tty"] for p in built_in.on_ports(tmp_path)] == ["/dev/ttyACM1"]
    for bad in ("/dev/sda", "/dev/ttyUSB7", "/dev/../etc/passwd"):
        with pytest.raises(built_in.BuiltInError):
            built_in.on_port(bad, tmp_path)


class Shell(flight.Host):
    """Runs what flight sends, here."""
    def __init__(self):
        self.ran = []

    def run(self, script, **more):
        self.ran.append(script)
        return subprocess.run(["sh", "-c", script.replace("sudo ", "").replace("python3 -I", f"{sys.executable} -I", 1)],
                              capture_output=True, text=True, check=True).stdout.strip()


def test_flash_over_usb_asks_the_device_first(etc):
    etc.mkdir()
    (etc / "built-in.json").write_text("{")
    host = Shell()
    with pytest.raises(flight.FlightError, match="Nothing is plugged in at /dev/ttyUSB99"):
        flight.flash_usb(host, "/dev/ttyUSB99", b"x")
    assert len(host.ran) == 1


def test_facts_say_which_port_is_built_in():
    e = {"id": "0a0b0c0d", "name": "Radio", "tool": "sdr-monitor", "title": "SDR Monitor", **S3}

    class Host:
        def run(self, *a, **k):
            return "\n".join(["port=usb-X-if00 /dev/ttyACM1", "builtin=" + json.dumps(e),
                              "board=" + json.dumps({"tty": "/dev/ttyACM1", **S3, "built_in": e["id"]})])
    facts = flight.inspect(Host(), [])
    assert facts["built_in"][0]["name"] == "Radio" and facts["built_in_error"] == ""
    assert facts["ports"][0]["built_in"] == e["id"]


def test_the_jobs_check_what_they_are_given():
    from ddt_console import jobs, store
    ok = {"port": "/dev/ttyACM1", "name": "Radio", "tool": "sdr-monitor"}
    assert jobs.check_params("built-in", ok) == ok and jobs.check_params("not-built-in", {"id": "0a0b0c0d"})
    for action, bad in (("built-in", {**ok, "port": "/dev/sda"}), ("built-in", {**ok, "tool": "../x"}), ("built-in", {**ok, "x": 1}),
                        ("not-built-in", {"id": "$(reboot)"}), ("not-built-in", {})):
        with pytest.raises(store.Invalid):
            jobs.check_params(action, bad)


def test_the_device_page_marks_a_board_and_keeps_it_off_the_flash_list(client):
    from test_console import PI_DEVICE

    from ddt_console import db
    client.post("/ddt/devices/new", data=PI_DEVICE)
    inside, other = "/dev/serial/by-id/usb-Inside-if00", "/dev/serial/by-id/usb-Other-if00"
    facts = {"ports": [{"path": inside, "name": "usb-Inside-if00", "tty": "/dev/ttyACM0", "built_in": "0a0b0c0d"},
                       {"path": other, "name": "usb-Other-if00", "tty": "/dev/ttyACM1", "built_in": ""}],
             "built_in": [{"id": "0a0b0c0d", "name": "Radio", "tool": "sdr-monitor", "title": "SDR Monitor", **S3},
                          {"id": "0a0b0c0e", "name": "Meter", "tool": "", "title": "", **C6}]}
    with db.session() as conn:
        conn.execute("UPDATE devices SET facts=? WHERE slug='benchpi'", (json.dumps(facts),))
    page = client.get("/ddt/devices/benchpi?tab=io").text
    assert "Radio, for SDR Monitor" in page and "Meter is marked as built in and is not plugged in" in page
    assert f'<option value="{other}">' in page and f'<option value="{inside}">' not in page
    go = lambda **form: client.post("/ddt/devices/benchpi/jobs", data=form, follow_redirects=False).status_code
    assert go(action="built-in", port=other, name="Second", **{"for": ""}) == 303
    assert go(action="not-built-in", id="0a0b0c0d") == 303
    assert go(action="built-in", port="/dev/sda") == 400
