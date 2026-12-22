"""HID gear in sysfs: named without opening it, and only the ids that belong here."""

import re
from pathlib import Path

import pytest

from power_monitor import find, hid
from power_monitor.poller import Sieve
from power_monitor.words import plain

ROOT = Path(__file__).parent.parent


def plug(sys, dev, n, vendor, product, name, serial="", phys="usb-0000:01:00.0-1.2/input3", bus=3):
    at = sys / f"class/hidraw/hidraw{n}/device"
    at.mkdir(parents=True)
    (at / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={bus:04X}:{vendor:08X}:{product:08X}\nHID_NAME={name}\nHID_PHYS={phys}\nHID_UNIQ={serial}\nMODALIAS=hid:b0003\n")
    dev.mkdir(exist_ok=True)
    (dev / f"hidraw{n}").touch()


@pytest.fixture
def usb(tmp_path):
    return tmp_path / "sys", tmp_path / "dev"


def test_each_is_named_from_its_id_and_strangers_are_left_out(usb):
    sys, dev = usb
    plug(sys, dev, 0, 0x046D, 0xC52B, "Logitech USB Receiver")
    plug(sys, dev, 1, 0x2E3C, 0x5558, "FNIRSI FNB-58", "A1B2C3")
    plug(sys, dev, 2, 0x10C4, 0xEA80, "Silicon Labs CP2110 HID USB-to-UART Bridge", "0040ABCD")
    plug(sys, dev, 3, 0x0483, 0x5750, "ATORCH DL24 V1.1.0")
    plug(sys, dev, 4, 0x0483, 0x5750, "STMicroelectronics Joystick Demo")                # ST's own example id, on something else
    plug(sys, dev, 5, 0x2E3C, 0x5558, "A Bluetooth thing", bus=5)
    got = hid.devices(dev, sys)
    assert [(d["type"], d["model"], d["which"]) for d in got] == [("usbtester", "fnb58", "A1B2C3"), ("dmm", "ut61eplus", "0040ABCD"), ("eload", "dl24-usb", "")]
    items = find.gear(dev, sys)
    assert [i["title"] for i in items] == ["FNIRSI FNB58", "Multimeter Cable", "Atorch DL24"] and all(i["config"] for i in items)
    assert hid.devices(dev, dev) == []


def test_twins_are_told_apart(usb):
    sys, dev = usb
    plug(sys, dev, 0, 0x0483, 0x003A, "FNIRSI FNB-48", "0001A0000000", "usb-0000:01:00.0-1.1/input3")
    plug(sys, dev, 1, 0x0483, 0x003A, "FNIRSI FNB-48", "0001A0000000", "usb-0000:01:00.0-1.4/input3")     # every one has that serial number
    a, b = hid.devices(dev, sys)
    assert (a["which"], b["which"]) == ("usb-0000:01:00.0-1.1", "usb-0000:01:00.0-1.4")
    assert hid.pick([a, b], "usbtester", "fnb48", b["which"])["path"].endswith("hidraw1") and hid.pick([a, b], "usbtester", "fnb48", "gone") is None
    assert hid.pick([a, b], "usbtester", "fnb48")["path"].endswith("hidraw0") and hid.pick([a, b], "usbtester", "fnb58") is None


def test_one_that_is_read_already_is_marked(usb):
    a = {"type": "usbtester", "model": "fnb58", "which": ""}
    assert find.same_source(a, {**a, "which": "A1"}) and not find.same_source({**a, "which": "A2"}, {**a, "which": "A1"})
    assert not find.same_source(a, {**a, "model": "c1"})


def test_a_testers_serial_port_is_not_offered_as_an_adapter(tmp_path):
    dev, sys = tmp_path / "dev", tmp_path / "sys"
    (dev / "serial/by-id").mkdir(parents=True)
    for tty, name, vendor, product in (("ttyACM0", "usb-FNIRSI_FNB-58_A1-if01", "2e3c", "5558"), ("ttyACM1", "usb-Artery_AT32_board-if00", "2e3c", "df11")):
        (dev / tty).touch()
        (dev / "serial/by-id" / name).symlink_to(dev / tty)
        up = sys / "devices" / tty
        up.mkdir(parents=True)
        (up / "idVendor").write_text(vendor)
        (up / "idProduct").write_text(product)
        (sys / "class/tty" / tty).mkdir(parents=True)
        (sys / "class/tty" / tty / "device").symlink_to(up)
    assert [a["tty"] for a in find.adapters(dev, sys)] == [f"/dev/ttyACM1"]


def test_a_port_that_is_not_there_or_not_allowed(tmp_path):
    with pytest.raises(hid.HidError, match="not plugged in"):
        hid.HidPort(str(tmp_path / "hidraw9"))
    node = tmp_path / "hidraw1"
    node.touch()
    one = hid.HidPort(str(node))
    with pytest.raises(hid.HidError, match="Resource busy"):
        hid.HidPort(str(node))                                                                # another source in this tool has it
    one.close()
    hid.HidPort(str(node)).close()


def test_the_feature_request_is_linuxs():
    assert hid.SET_FEATURE | 9 << 16 == 0xC0094806                                              # HIDIOCSFEATURE(9)


def test_the_udev_rule_gives_exactly_the_ids_that_are_read():
    rules = (ROOT / "deploy/power-monitor.rules").read_text()
    given = {(int(v, 16), int(p, 16)) for v, p in re.findall(r'^SUBSYSTEM=="hidraw", ATTRS\{idVendor\}=="(\w{4})", ATTRS\{idProduct\}=="(\w{4})", GROUP="ddt-power-monitor", MODE="0660"$', rules, re.M)}
    assert given == set(hid.KNOWN)
    assert len([line for line in rules.splitlines() if line and not line.startswith("#")]) == len(given)        # and nothing else


def test_the_manifest_names_them(tmp_path):
    import tomllib
    tool = tomllib.loads((ROOT / "tool.toml").read_text())
    assert tool["udev"] is True and "User=ddt-power-monitor" in (ROOT / "deploy/power-monitor.service").read_text()
    named = {a["usb"] for a in tool["accessories"] if "usb" in a}
    assert {f"{v:04x}:{p:04x}" for v, p in hid.KNOWN} <= named


@pytest.mark.parametrize("kind,raw,says", [
    ("usbtester", "The FNIRSI FNB58 is not plugged in", "The USB tester is not plugged in."), ("usbtester", "The device was unplugged", "The USB tester was unplugged."),
    ("usbtester", "The USB tester sends no readings: FNIRSI FNB58", "The USB tester is plugged in and sends no readings."),
    ("dmm", "The multimeter's cable is there, and the meter sends nothing", "The meter's cable is there, but the meter sends nothing."),
    ("eload", "no answer from the electronic load", "The electronic load does not answer."), ("usbtester", "Could not open /dev/hidraw1: [Errno 13] Permission denied", "This tool is not allowed"),
    ("usbtester", "port in use by Bus Monitor", "Bus Monitor is using that adapter.")])
def test_errors_are_sentences(kind, raw, says):
    got = plain({"type": kind, "model": "x"}, raw)
    assert got["text"].startswith(says) and got["todo"] and "Errno" not in got["text"] + got["todo"]


# What is written down ------------------------------------------------------------------------------------------------------

def test_only_what_moves_is_logged_and_the_line_keeps_its_shape():
    s, rows = Sieve(), []
    for i in range(60):
        rows += s.rows(float(i), "usb.voltage", 0.0 if i < 45 else 5.0)
    assert len(rows) < 12
    assert (44.0, "usb.voltage", 0.0) in rows and (45.0, "usb.voltage", 5.0) in rows              # flat up to where it moved
    assert max(b[0] - a[0] for a, b in zip(rows, rows[1:])) <= 10                                  # and never a stretch that looks unread
    idle = Sieve()
    assert sum(len(idle.rows(float(i), "a", 0.00011 * (i % 2), 0.0005)) for i in range(60)) <= 14    # a tester's own flicker
    noisy = Sieve()
    assert sum(len(noisy.rows(float(i), "x", 5 + (i % 2) * 0.1)) for i in range(20)) == 20
