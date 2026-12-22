"""Which I2C buses are the person's own. Getting this wrong either hides the bus or talks to the touch screen."""

import pytest

from header_io import i2c

SOC = "devices/platform/soc"


@pytest.fixture
def tree(tmp_path):
    """A /sys and /dev as on a Raspberry Pi 4 with a Touch Display 2, both HDMI ports and I2C on."""
    sys_root, dev = tmp_path / "sys", tmp_path / "dev"
    (sys_root / "bus/i2c/devices").mkdir(parents=True)
    dev.mkdir()

    def add(n, where, name, node=True):
        real = sys_root / where / f"i2c-{n}"
        (real / "i2c-dev").mkdir(parents=True)   # every adapter has this folder: it is not a multiplexer channel
        (real / "name").write_text(name + "\n")
        (sys_root / f"bus/i2c/devices/i2c-{n}").symlink_to(real)
        if node:
            (dev / f"i2c-{n}").touch()
        return real
    add(22, f"{SOC}/fe205000.i2c", "bcm2835 (i2c@7e205000)")
    add(0, f"{SOC}/fe205000.i2c/i2c-22", "i2c-22-mux (chan_id 0)")
    display = add(10, f"{SOC}/fe205000.i2c/i2c-22", "i2c-22-mux (chan_id 1)")
    (display / "10-005d").mkdir()
    add(20, f"{SOC}/fef04500.i2c", "fef04500.i2c")
    add(21, f"{SOC}/fef09500.i2c", "fef09500.i2c")
    return sys_root, dev, add


def test_only_the_headers_bus_is_offered_never_the_touch_screens(tree):
    sys_root, dev, add = tree
    assert i2c.buses(str(sys_root), str(dev)) == []
    add(1, f"{SOC}/fe804000.i2c", "bcm2835 (i2c@7e804000)")
    found = i2c.buses(str(sys_root), str(dev))
    assert [(b["n"], b["where"], b["open"]) for b in found] == [(1, "GPIO 2 and 3", True)]


def test_a_bus_that_programs_cannot_reach_is_not_called_off(tree):
    sys_root, dev, add = tree
    assert "off" in i2c.why_none(i2c.buses(str(sys_root), str(dev)))["title"]
    add(1, f"{SOC}/fe804000.i2c", "bcm2835 (i2c@7e804000)", node=False)
    says = i2c.why_none(i2c.buses(str(sys_root), str(dev)))
    assert "cannot reach it" in says["title"] and says["steps"] == [["/etc/modules-load.d/i2c.conf", "i2c-dev"]]


def test_a_usb_adapter_is_the_persons_own_and_kernel_drivers_are_named(tree):
    sys_root, dev, add = tree
    real = add(23, "devices/platform/scb/pci/usb1/1-1/1-1.2", "MCP2221 usb-i2c bridge")
    (sys_root / "bus/i2c/drivers/rtc-ds1307").mkdir(parents=True)
    (real / "23-0068").mkdir()
    (real / "23-0068/driver").symlink_to(sys_root / "bus/i2c/drivers/rtc-ds1307")
    found = i2c.buses(str(sys_root), str(dev))
    assert [(b["n"], b["where"], b["taken"]) for b in found] == [(23, "USB adapter", {0x68: "rtc-ds1307"})]
