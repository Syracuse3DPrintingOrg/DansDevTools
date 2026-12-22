"""Work on boards: who may be touched, what is written, and what counts as done."""

import threading
import time

import pytest
from conftest import at, do, esp32, flashed, s3, wait_for

from board_programmer import helper, images, ports, serialport
from board_programmer.bench import Refused, Stack
from board_programmer.demo import MB, USUAL, esp_app, esp_full, hexed, uf2


def held(world, node: str, tool: str = "sdr-monitor", by: str = "SDR Monitor") -> None:
    world.open = [{"node": node, "pid": 1, "name": "python", "unit": "", "parents": [], "title": (tool, by)}]


@pytest.fixture
def opened(monkeypatch):
    """Every port this tool opens itself."""
    seen, real = [], serialport.Port.__init__

    def spy(self, path, *args, **more):
        seen.append(path)
        real(self, path, *args, **more)
    monkeypatch.setattr(serialport.Port, "__init__", spy)
    return seen


# Whose board it is ----------------------------------------------------------------------------------

def test_a_board_another_program_has_open_is_never_touched(world, bench, opened):
    esp32(world)
    held(world, "188:0")
    b = at(bench, "1-1.2")
    assert b["use"] == {"state": "used", "by": "SDR Monitor", "tool": "sdr-monitor"}
    fw = bench.shelf.add("x.bin", esp_full("ESP32", "x", "1"))
    for run in (lambda: bench.plan("identify", b["id"]), lambda: bench.plan("install", b["id"], fw["id"]), lambda: bench.plan("erase", b["id"]),
                lambda: bench.listen(b["id"], 115200, 8, "N", 1), lambda: bench.begin("identify", b["id"], "", bench.options({}))):
        with pytest.raises(Refused, match="SDR Monitor is using this board.*not touched"):
            run()
    assert opened == [] and not (world.home / "boards/1-1.2/do").exists()


def test_when_nobody_can_tell_nothing_is_touched(world, bench, opened):
    esp32(world)
    world.blind = True
    b = at(bench, "1-1.2")
    assert b["use"]["state"] == "unknown"
    with pytest.raises(Refused):
        bench.plan("identify", b["id"])
    with pytest.raises(Refused):
        bench.listen(b["id"], None, 8, "N", 1)
    assert opened == []


def test_a_board_a_tool_let_go_of_for_a_moment_is_still_its_own(world, bench):
    s3(world)
    held(world, "166:0")
    at(bench, "1-1.1")
    world.open = []
    time.sleep(0.25)
    b = at(bench, "1-1.1")
    assert b["use"]["state"] == "used" and b["use"]["lately"]
    with pytest.raises(Refused, match="a moment ago"):
        bench.plan("identify", b["id"])


def test_a_program_that_takes_the_board_part_way_stops_the_work(world, bench):
    flashed(esp32(world), "x", "1")
    do(bench, "identify", "1-1.2")
    fw = bench.shelf.add("y.bin", esp_full("ESP32", "y", "2"))
    plan = bench.plan("install", at(bench, "1-1.2")["id"], fw["id"], {"backup": True})
    before = world.boards["1-1.2"].flash.read_bytes()
    world.env["PROGRAMMER_PRETEND_PACE"] = "0.2"
    job = bench.start(plan["action"], plan["token"])
    wait_for(lambda: job.steps[1]["state"] == "now")
    held(world, "188:0")
    assert job.done.wait(30)
    assert job.state == "failed" and "SDR Monitor opened this board" in job.says
    assert world.boards["1-1.2"].flash.read_bytes() == before


def test_the_helper_sees_who_has_a_device_open(tmp_path):
    # A pseudo-terminal stands in for a USB one: same kind of file, another major number.
    import os
    import pty
    master, slave = pty.openpty()
    major = os.major(os.fstat(slave).st_rdev)
    old, helper.SERIAL = helper.SERIAL, major
    try:
        found, _ = helper.look()
    finally:
        helper.SERIAL = old
        os.close(master)
        os.close(slave)
    mine = [h for h in found if h["pid"] == os.getpid()]
    assert any(h["node"] == f"{major}:{os.minor(os.stat('/dev/null').st_rdev) * 0 + int(h['node'].split(':')[1])}" for h in mine)


def test_own_children_do_not_count_as_somebody_else(world):
    import os
    w = ports.Watch(lambda: {"holders": [{"node": "188:0", "pid": 999999, "name": "esptool", "unit": "", "parents": [55, os.getpid(), 1]}], "mounted": []})
    assert w.of(["188:0"], [])["state"] == "free"
    w = ports.Watch(lambda: {"holders": [{"node": "188:0", "pid": 999999, "name": "picocom", "unit": "", "parents": [1]}], "mounted": []})
    assert w.of(["188:0"], []) == {"state": "used", "by": "the program picocom", "tool": ""}


# Asking ----------------------------------------------------------------------------------------------

def test_identify_tells_the_chip_and_what_runs(world, bench):
    flashed(s3(world), "garage-door", "2026.11.0", b"ESPHome version 2026.11.0\0", flash=8)
    job = do(bench, "identify", "1-1.1")
    f = at(bench, "1-1.1")["facts"]
    assert job.state == "passed" and job.says == "ESPHome 2026.11.0 (garage-door)"
    assert (f["chip"], f["flash"], f["mac"], f["psram"], f["secure_boot"], f["encrypted"], f["running"]) == ("ESP32-S3", 8 * MB, "34:85:18:AA:10:01", "8MB", False, False, "app0")


def test_facts_go_with_the_board_and_not_with_the_socket(world, bench):
    b = flashed(esp32(world), "x", "1")
    do(bench, "identify", "1-1.2")
    first = at(bench, "1-1.2")
    b.unplug()
    b.info["dev"] = 40
    b.usb["devnum"] = "40"
    b.plug()
    now = at(bench, "1-1.2")
    assert first["facts"] and now["facts"] is None and now["id"] != first["id"]
    with pytest.raises(Refused, match="not plugged in"):
        bench.plan("erase", first["id"])


def test_a_locked_board_is_left_alone(world, bench):
    flashed(s3(world, encrypted=True), "x", "1")
    do(bench, "identify", "1-1.1")
    fw = bench.shelf.add("y.bin", esp_full("ESP32-S3", "y", "2"))
    with pytest.raises(Refused, match="encrypted"):
        bench.plan("install", at(bench, "1-1.1")["id"], fw["id"])


# Writing ------------------------------------------------------------------------------------------------

def test_install_backs_up_writes_checks_and_watches(world, bench):
    b = flashed(esp32(world), "old", "1")
    before = b.flash.read_bytes()
    do(bench, "identify", "1-1.2")
    data = esp_full("ESP32", "new", "2026.12.0", b"ESPHome version 2026.12.0\0", seed=9)
    job = do(bench, "install", "1-1.2", bench.shelf.add("new.bin", data)["id"], erase=True)
    assert job.state == "passed" and [s["state"] for s in job.steps] == ["done"] * 5, job.view(True)
    assert b.flash.read_bytes() == data.ljust(4 * MB, b"\xff")
    kept = bench.shelf.backup(job.result["backup"])
    assert bench.shelf.sound(kept).read_bytes() == before and kept["mac"] == "08:3A:F2:AA:20:02"
    assert job.result["improv"]["info"][0] == "ESPHome"
    h = bench.shelf.history()[0]
    assert (h["result"], h["mac"], h["version"]) == ("passed", "08:3A:F2:AA:20:02", "2026.12.0")


@pytest.mark.parametrize("fault, says", [("corrupt", "not what was sent"), ("unsure", "did not confirm"), ("gone", "dropped data"), ("noboot", "did not go into its bootloader")])
def test_a_write_that_did_not_take_is_a_failure(world, bench, fault, says):
    b = flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    b.save(fault=fault)
    job = do(bench, "install", "1-1.2", bench.shelf.add("new.bin", esp_full("ESP32", "new", "2"))["id"], backup=False)
    assert job.state == "failed" and says in job.says and job.fixes
    assert bench.shelf.history()[0]["result"] == "failed"


def test_firmware_that_does_not_start_is_a_failure_though_it_was_written(world, bench):
    b = flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    b.save(crashes=True)
    job = do(bench, "install", "1-1.2", bench.shelf.add("new.bin", esp_full("ESP32", "new", "2", b"ESPHome version 2026.12.0\0"))["id"], backup=False)
    assert job.state == "failed" and "restarts over and over" in job.says


def test_what_does_not_fit_is_not_offered(world, bench):
    flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    b = at(bench, "1-1.2")
    other, big, bare = (bench.shelf.add(n, d) for n, d in (("s3.bin", esp_full("ESP32-S3", "x", "1")), ("big.bin", esp_full("ESP32", "x", "1", flash=8)), ("raw.bin", bytes(range(256)) * 20)))
    assert "This board has an ESP32" in bench.fits(b, other)["why"]
    assert "8 MB of flash. This board has 4 MB" in bench.fits(b, big)["why"]
    assert "Set which chip" in bench.fits(b, bare)["why"]
    for item in (other, big, bare):
        with pytest.raises(Refused):
            bench.plan("install", b["id"], item["id"])


def test_an_app_replaces_the_one_that_runs_and_needs_a_board_that_has_one(world, bench):
    b = flashed(esp32(world), "old", "1")
    raw = bytearray(b.flash.read_bytes())
    # The board updated itself over the air once, so it runs from its second slot.
    import struct
    raw[0xF000:0xF020] = struct.pack("<I", 2) + bytes(20) + struct.pack("<II", 2, images.crc32_le(struct.pack("<I", 2)))
    app = esp_app("ESP32", "old", "1", size=60_000)
    raw[0x150000:0x150000 + len(app)] = app
    b.flash.write_bytes(raw)
    do(bench, "identify", "1-1.2")
    new = esp_app("ESP32", "new", "2", size=50_000)
    item = bench.shelf.add("update.bin", new)
    assert "app1, at 0x150000" in bench.plan("install", at(bench, "1-1.2")["id"], item["id"])["warnings"][0]
    do(bench, "install", "1-1.2", item["id"], backup=False)
    after = b.flash.read_bytes()
    assert after[0x150000:0x150000 + len(new)] == new and after[:0x150000] == bytes(raw[:0x150000])
    b.flash.write_bytes(b"\xff" * 4 * MB)
    do(bench, "identify", "1-1.2")
    with pytest.raises(Refused, match="only the app"):
        bench.plan("install", at(bench, "1-1.2")["id"], item["id"])


def test_what_was_written_is_known_without_asking_again(world, bench):
    flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    do(bench, "install", "1-1.2", bench.shelf.add("new.bin", esp_full("ESP32", "new", "2", b"ESPHome version 2026.12.0\0"))["id"], backup=False)
    f = at(bench, "1-1.2")["facts"]
    assert (f["running"], f["project"], [p["name"] for p in f["partitions"]]) == ("app0", "new", [r[0] for r in USUAL])
    app = bench.shelf.add("update.bin", esp_app("ESP32", "newer", "3"))
    assert do(bench, "install", "1-1.2", app["id"], backup=False).state == "passed"
    f = at(bench, "1-1.2")["facts"]
    assert (f["running"], f["project"], f["version"], len(f["partitions"])) == ("app0", "newer", "3", 5)
    do(bench, "erase", "1-1.2", backup=False)
    with pytest.raises(Refused, match="only the app"):
        bench.plan("install", at(bench, "1-1.2")["id"], app["id"])


def test_keep_means_the_settings_are_still_there(world, bench):
    b = flashed(esp32(world), "old", "1")
    raw = bytearray(b.flash.read_bytes())
    raw[0x9000:0x9010] = b"the wifi secrets"
    b.flash.write_bytes(raw)
    do(bench, "identify", "1-1.2")
    bid, same = at(bench, "1-1.2")["id"], bench.shelf.add("same.bin", esp_full("ESP32", "new", "2", seed=3))
    other = bench.shelf.add("other.bin", esp_full("ESP32", "new", "3", rows=[("nvs", 1, 2, 0x9000, 0x4000), *USUAL[1:]]))
    assert not any("not kept" in w for w in bench.plan("install", bid, same["id"])["warnings"])
    assert any("not kept" in w for w in bench.plan("install", bid, other["id"])["warnings"])
    do(bench, "install", "1-1.2", same["id"], backup=False)
    now = b.flash.read_bytes()
    assert now[0x9000:0x9010] == b"the wifi secrets" and now[0x10000:0x20000] == esp_full("ESP32", "new", "2", seed=3)[0x10000:0x20000]
    do(bench, "identify", "1-1.2")
    do(bench, "install", "1-1.2", same["id"], backup=False, erase=True)
    assert b.flash.read_bytes()[0x9000:0x9010] == b"\xff" * 16


def test_a_file_that_changed_on_the_storage_is_not_written(world, bench):
    b = flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    item = bench.shelf.add("new.bin", esp_full("ESP32", "new", "2"))
    path = bench.shelf.paths(item)[0][1]
    raw = bytearray(path.read_bytes())
    raw[-100] ^= 1
    path.write_bytes(raw)
    before = b.flash.read_bytes()
    job = do(bench, "install", "1-1.2", item["id"], backup=False)
    assert job.state == "failed" and "has changed" in job.says and b.flash.read_bytes() == before


def test_the_token_starts_one_thing_once(world, bench):
    flashed(esp32(world), "old", "1")
    do(bench, "identify", "1-1.2")
    p = bench.plan("backup", at(bench, "1-1.2")["id"])
    with pytest.raises(Refused, match="start again"):
        bench.start({**p["action"], "kind": "erase"}, p["token"])
    with pytest.raises(Refused, match="start again"):
        bench.start(p["action"], p["token"])   # the wrong try used it up


def test_a_backup_goes_back_and_says_when_it_is_from_another_board(world, bench):
    a = flashed(esp32(world), "one", "1")
    b = flashed(esp32(world, "1-1.3", "ttyUSB1", dev=13, mac="08:3A:F2:BB:00:09"), "two", "2")
    for path in ("1-1.2", "1-1.3"):
        do(bench, "identify", path)
    kept = bench.shelf.backup(do(bench, "backup", "1-1.2").result["backup"])
    assert not any("another board" in w for w in bench.plan("restore", at(bench, "1-1.2")["id"], kept["id"])["warnings"])
    assert any("another board (08:3A:F2:AA:20:02)" in w for w in bench.plan("restore", at(bench, "1-1.3")["id"], kept["id"])["warnings"])
    assert do(bench, "restore", "1-1.3", kept["id"], backup=False).state == "passed" and b.flash.read_bytes() == a.flash.read_bytes()
    two = bench.shelf.keep_backup(_copy(bench, b.flash.read_bytes()[:0x9000] + b"!" + b.flash.read_bytes()[0x9001:]), kind="esp", chip="ESP32")
    got = bench.shelf.compare(kept["id"], two["id"])
    assert not got["same"] and [x["name"] for x in got["areas"]] == ["nvs"]


def _copy(bench, data):
    to = bench.shelf.work()
    to.write_bytes(data)
    return to


# The other kinds of board ------------------------------------------------------------------------------------

def test_an_arduino_behind_an_adapter(world, bench):
    b = world.add("1-1.3", 0x1A86, 0x7523, "", "USB Serial", "", "ttyUSB1", dev=13, chip="ATmega328P", signature="1e950f", part="m328p", baud=57600, flash=32768)
    assert do(bench, "identify", "1-1.3").state == "failed"        # not an Espressif chip
    assert do(bench, "identify", "1-1.3", ask="avr").state == "passed"
    assert at(bench, "1-1.3")["chip"] == "ATmega328P"
    program = b"\x0c\x94\x34\x00\x0c\x94\x51\x00" + bytes(range(200))
    item = bench.shelf.add("blink.hex", hexed(program))
    with pytest.raises(Refused, match="Set which chip"):
        bench.plan("install", at(bench, "1-1.3")["id"], item["id"])
    bench.shelf.edit(item["id"], {"chips": ["ATmega328P"]})
    assert do(bench, "install", "1-1.3", item["id"]).state == "passed" and b.flash.read_bytes().startswith(program)
    b.save(fault="corrupt")
    assert do(bench, "install", "1-1.3", item["id"], backup=False).state == "failed"


def test_a_pico(world, bench):
    b = world.add("1-1.4", 0x2E8A, 0x0003, "Raspberry Pi", "RP2 Boot", "E0C9125B0D9B", dev=14, chip="RP2040", bootsel=True, flash=2 * MB, serial_number="")
    b.save(serial="E66138935F5A2C27")
    assert do(bench, "identify", "1-1.4").state == "passed"
    item = bench.shelf.add("blink.uf2", uf2(b"\1" * 4000))
    job = do(bench, "install", "1-1.4", item["id"])
    assert job.state == "passed" and "shows up as Pico" in job.says, job.view(True)
    assert b.flash.read_bytes()[:4000] == b"\1" * 4000
    two = bench.shelf.add("two.uf2", uf2(b"\2" * 4000, 0xE48BFF59))
    assert "RP2350" in bench.fits({**at(bench, "1-1.4"), "chip": "RP2040"}, two)["why"]


def test_an_stm32_by_probe_and_by_its_own_usb(world, bench):
    probe = world.add("1-3", 0x0483, 0x3748, "STMicroelectronics", "STM32 STLink", "", dev=16, chip="STM32F1", probe=True, code="6410", flash=128 * 1024)
    dfu = world.add("1-4", 0x0483, 0xDF11, "STMicroelectronics", "STM32  BOOTLOADER", "357236543131", dev=17, chip="STM32F4", dfu=True, flash=512 * 1024, map="04*016Kg,01*064Kg,03*128Kg")
    import struct
    arm = struct.pack("<2I", 0x20005000, 0x08000145) + bytes(4000) + b"end."
    item = bench.shelf.add("f.bin", arm)
    for path, board in (("1-3", probe), ("1-4", dfu)):
        assert do(bench, "identify", path).state == "passed"
        assert at(bench, path)["facts"]["flash"] == board.info["flash"]
        assert do(bench, "install", path, item["id"]).state == "passed" and board.flash.read_bytes().startswith(arm)
    # Its bootloader takes anything without complaint, so what is there is read back.
    dfu.save(fault="corrupt")
    assert do(bench, "install", "1-4", item["id"], backup=False).state == "failed"


def test_a_bootloader_drive_that_stays_did_not_take_the_file(world, bench):
    b = world.add("1-5", 0x239A, 0x0022, "Adafruit", "Feather M4", "ABC", dev=18, disk="sdb", chip="SAMD51", model="Feather M4 Express", board="SAMD51J19A-Feather-v0")
    assert do(bench, "identify", "1-5").state == "passed" and at(bench, "1-5")["chip"] == "SAMD51"
    wrong = bench.shelf.add("wrong.uf2", uf2(b"\1" * 3000, 0x68ED2B88))
    bench.shelf.edit(wrong["id"], {"chips": ["SAMD51"]})
    job = do(bench, "install", "1-5", wrong["id"])
    assert job.state == "failed" and "did not take the file" in job.says
    job = do(bench, "install", "1-5", bench.shelf.add("right.uf2", uf2(b"\1" * 3000, 0x55114460))["id"])
    assert job.state == "passed" and "shows up as" in job.says
    assert b.disk == ""


def test_a_missing_program_is_said_plainly(world, bench):
    esp32(world)
    (world.home / "bin/esptool").unlink()
    job = do(bench, "identify", "1-1.2")
    assert job.state == "failed" and "esptool is not on this device" in job.says and "Set Up" in job.fixes[0]


# A stack of boards -------------------------------------------------------------------------------------------------

def test_a_stack_only_takes_what_is_plugged_in_after_it_began(world, bench):
    old = flashed(s3(world, "1-1.1", "ttyACM0"), "somebody-elses", "1")
    before = old.flash.read_bytes()
    item = bench.shelf.add("new.bin", esp_full("ESP32-S3", "new", "2", b"ESPHome version 2026.12.0\0"))
    stack = bench.stack = Stack(bench, item, bench.options({"erase": True, "backup": False}), "", False)
    time.sleep(1.5)
    assert stack.view()["slots"] == []
    # That board's tool restarts it: it leaves USB and comes back.
    old.unplug()
    time.sleep(2.6)
    bench.boards()
    old.info["dev"] = 30
    old.usb["devnum"] = "30"
    old.plug()
    new = s3(world, "1-1.2", "ttyACM1", mac="34:85:18:AA:10:77", dev=31)
    slot = wait_for(lambda: next((s for s in stack.view()["slots"] if s["state"] == "passed"), None), 30)
    assert slot["path"] == "1-1.2" and slot["mac"] == "34:85:18:AA:10:77"
    assert old.flash.read_bytes() == before and new.flash.read_bytes() != before
    # The same board again, in another socket: it is known, and not written twice.
    new.unplug()
    wait_for(lambda: not stack.view()["slots"], 10)
    again = s3(world, "1-1.3", "ttyACM2", mac="34:85:18:AA:10:77", dev=32)
    slot = wait_for(lambda: next((s for s in stack.view()["slots"] if s["state"] != "running"), None), 30)
    assert slot["again"] and stack.done == {"passed": 1, "failed": 0}
    assert again.flash.read_bytes() == b"\xff" * 8 * MB


def test_a_stack_says_fail_for_the_wrong_board_and_leaves_a_used_one(world, bench):
    item = bench.shelf.add("new.bin", esp_full("ESP32", "new", "2"))
    stack = bench.stack = Stack(bench, item, bench.options({"erase": True, "backup": False}), "", False)
    held(world, "188:5")
    esp32(world, "1-2", "ttyUSB5", dev=41, mac="08:3A:F2:AA:00:05")
    esp32(world, "1-3", "ttyUSB6", dev=42, chip="ESP32-C3")
    slot = wait_for(lambda: next((s for s in stack.view()["slots"] if s["state"] == "failed"), None), 30)
    assert slot["path"] == "1-3" and "ESP32-C3" in slot["says"]
    assert [s["path"] for s in stack.view()["slots"]] == ["1-3"] and stack.done == {"passed": 0, "failed": 1}


def test_by_hand_each_board_waits_for_the_button(world, bench):
    jig = esp32(world)
    item = bench.shelf.add("new.bin", esp_full("ESP32", "new", "2", b"ESPHome version 2026.12.0\0"))
    stack = bench.stack = Stack(bench, item, bench.options({"erase": True, "backup": False}), at(bench, "1-1.2")["id"], True)
    wait_for(lambda: stack.done["passed"] == 1, 30)
    jig.swap(mac="08:3A:F2:AA:20:99")
    time.sleep(1.0)
    assert stack.done["passed"] == 1 and jig.flash.read_bytes() == b"\xff" * 4 * MB
    stack.next()
    wait_for(lambda: stack.done["passed"] == 2, 30)
    assert {h["mac"] for h in bench.shelf.history(batch=stack.id)} == {"08:3A:F2:AA:20:02", "08:3A:F2:AA:20:99"}


def test_four_at_once_and_no_more(world, bench):
    item = bench.shelf.add("new.bin", esp_full("ESP32-S3", "new", "2", b"ESPHome version 2026.12.0\0"))
    world.env["PROGRAMMER_PRETEND_PACE"] = "0.3"
    stack = bench.stack = Stack(bench, item, bench.options({"erase": False, "backup": False}), "", False)
    for n in range(5):
        s3(world, f"1-{n + 1}", f"ttyACM{n}", mac=f"34:85:18:AA:20:0{n}", dev=50 + n)
    most = 0
    end = time.monotonic() + 45
    while stack.done["passed"] < 5 and time.monotonic() < end:
        most = max(most, sum(s["state"] == "running" for s in stack.view()["slots"]))
        time.sleep(0.05)
    assert stack.done == {"passed": 5, "failed": 0} and 2 <= most <= 4
    assert threading.active_count() < 60


# Boards built into the tester ----------------------------------------------------------------------

def test_a_built_in_board_is_read_and_never_written(world, bench):
    flashed(s3(world), "receiver", "1")
    do(bench, "identify", "1-1.1")
    b, fw = at(bench, "1-1.1"), bench.shelf.add("x.bin", esp_full("ESP32-S3", "x", "1", flash=8))
    ready = bench.plan("install", b["id"], fw["id"], {"backup": False})
    before = world.boards["1-1.1"].flash.read_bytes()
    assert bench.mark(b["id"], True, "Radio", "sdr-monitor")["title"] == "SDR Monitor"
    b = at(bench, "1-1.1")
    assert b["built_in"]["name"] == "Radio" and not b["can"]["install"] and not b["can"]["erase"] and b["can"]["backup"]
    assert not bench.fits(b, bench.shelf.get(fw["id"]))["ok"]
    kept = do(bench, "backup", "1-1.1").result["backup"]
    for run in (lambda: bench.start(ready["action"], ready["token"]), lambda: bench.plan("install", b["id"], fw["id"]), lambda: bench.plan("erase", b["id"]),
                lambda: bench.plan("restore", b["id"], kept), lambda: bench.begin("erase", b["id"], "", bench.options({})),
                lambda: Stack(bench, bench.shelf.get(fw["id"]), bench.options({}), b["id"], False)):
        with pytest.raises(Refused, match="Radio is built into this tester for SDR Monitor"):
            run()
    assert world.boards["1-1.1"].flash.read_bytes() == before
    bench.mark(b["id"], False)
    assert at(bench, "1-1.1")["built_in"] is None
    assert do(bench, "install", "1-1.1", fw["id"], backup=False).state == "passed"


def test_another_board_beside_a_built_in_one_is_written(world, bench):
    s3(world)
    bench.mark(at(bench, "1-1.1")["id"], True, "Radio")
    s3(world, "1-1.3", "ttyACM1", "34:85:18:AA:10:09", dev=21)
    assert at(bench, "1-1.3")["built_in"] is None
    fw = bench.shelf.add("x.bin", esp_full("ESP32-S3", "x", "1", flash=8))
    do(bench, "identify", "1-1.3")
    assert do(bench, "install", "1-1.3", fw["id"], backup=False).state == "passed"


def test_a_built_in_board_is_known_by_its_chip_behind_another_adapter(world, bench):
    """Moved to another socket, on an adapter with no number of its own: only the chip says which board it is."""
    from benchkit import builtin
    board = flashed(esp32(world), "x", "1")
    builtin.add({"usb": "10c4:ea60", "serial": "0001", "socket": "1-9", "mac": "08:3A:F2:AA:20:02"}, "Radio", etc=world.home / "etc")
    fw, before = bench.shelf.add("y.bin", esp_full("ESP32", "y", "2")), board.flash.read_bytes()
    assert at(bench, "1-1.2")["built_in"] is None
    job = bench.begin("install", at(bench, "1-1.2")["id"], fw["id"], bench.options({"backup": False}))
    assert job.done.wait(30) and job.state == "failed" and "built into this tester" in job.says
    assert board.flash.read_bytes() == before


def test_a_stack_leaves_built_in_boards_alone(world, bench):
    from benchkit import builtin
    fw = bench.shelf.add("x.bin", esp_full("ESP32-S3", "x", "1", flash=8))
    builtin.add({"usb": "303a:1001", "serial": "34:85:18:AA:10:01", "socket": "1-1.1"}, "Radio", etc=world.home / "etc")
    stack = Stack(bench, bench.shelf.get(fw["id"]), bench.options({"backup": False}), "", False)
    s3(world)   # it restarts, or its cable is put back, while the stack runs
    s3(world, "1-1.3", "ttyACM1", "34:85:18:AA:10:09", dev=21)
    wait_for(lambda: stack.done["passed"] == 1, 30)
    stack.stop()
    assert "1-1.1" not in stack.slots and stack.done == {"passed": 1, "failed": 0}


def test_a_damaged_list_of_built_in_boards_stops_every_write(world, bench):
    s3(world)
    (world.home / "etc").mkdir(exist_ok=True)
    (world.home / "etc/built-in.json").write_text("{")
    with pytest.raises(Refused, match="damaged"):
        bench.plan("erase", at(bench, "1-1.1")["id"])
