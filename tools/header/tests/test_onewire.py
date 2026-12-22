import pytest

from header_io.demo import fill_w1
from header_io.onewire import OneWire


@pytest.fixture
def wire(tmp_path):
    root = tmp_path / "w1"
    (root / "w1_bus_master1").mkdir(parents=True)
    return root, OneWire(tmp_path, str(root))


def slave(root, ident, text):
    (root / ident).mkdir(exist_ok=True)
    (root / ident / "w1_slave").write_text(text)


def test_an_open_wire_is_noise_not_a_device(wire):
    # With no pull-up the kernel finds a device of family 00, as seen on a Raspberry Pi with nothing on GPIO 4.
    root, w1 = wire
    slave(root, "00-800000000000", "")
    got = w1.state()
    assert got["devices"] == [] and got["noise"] and got["off"] is None


def test_off_is_not_the_same_as_empty(tmp_path):
    assert "dtoverlay=w1-gpio" in str(OneWire(tmp_path, str(tmp_path / "none")).state()["off"])


def test_figures_that_are_not_temperatures(wire):
    root, w1 = wire
    slave(root, "28-000000000001", "50 05 : crc=1c YES\n50 05 t=85000\n")
    slave(root, "28-000000000002", "ff ff : crc=c9 NO\nff ff t=-62\n")
    slave(root, "28-000000000003", "5f ff : crc=1c YES\n5f ff t=-10062\n")
    (root / "28-000000000004").mkdir()
    w1.look()
    got = {d["id"][-1]: d for d in w1.state()["devices"]}
    assert got["1"]["value"] is None and "before it has measured" in got["1"]["why"]
    assert got["2"]["value"] is None and "check byte" in got["2"]["why"]
    assert got["3"]["value"] == -10.062
    assert "Not answering" in got["4"]["why"]


def test_a_sensor_that_drops_out_stays_on_the_page(tmp_path):
    root = tmp_path / "w1"
    fill_w1(root)
    w1 = OneWire(tmp_path, str(root))
    w1.look()
    w1.name("28-0b2391f1c07e", "Tank")
    (root / "28-0b2391f1c07e/w1_slave").unlink()
    (root / "28-0b2391f1c07e").rmdir()
    got = {d["id"]: d for d in w1.state()["devices"]}["28-0b2391f1c07e"]
    assert got["value"] is None and got["why"] == "Gone from the wire." and got["name"] == "Tank"
    assert len(w1.points("28-0b2391f1c07e", 0)) == 1
    assert OneWire(tmp_path, str(root)).names == {"28-0b2391f1c07e": "Tank"}
