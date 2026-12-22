import json
import time

import pytest

from board_programmer.demo import MB, World, esp_full


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path / "w", pace=0)
    yield w
    w.close()


@pytest.fixture
def bench(world):
    b = world.bench(patience=0.06)
    yield b
    b.close()


def esp32(world, path="1-1.2", tty="ttyUSB0", **more):
    """An ESP32 on a USB serial adapter."""
    return world.add(path, 0x10C4, 0xEA60, "Silicon Labs", "CP2102N", "0001", tty, dev=more.pop("dev", 12), quick=True,
                     **{"chip": "ESP32", "mac": "08:3A:F2:AA:20:02", "features": "Wi-Fi, BT", **more})


def s3(world, path="1-1.1", tty="ttyACM0", mac="34:85:18:AA:10:01", **more):
    """An ESP32-S3 on its own USB port."""
    return world.add(path, 0x303A, 0x1001, "Espressif", "USB JTAG/serial debug unit", mac, tty, dev=more.pop("dev", 11), quick=True,
                     **{"chip": "ESP32-S3", "mac": mac, "flash": 8 * MB, "features": "Wi-Fi, BT 5 (LE), Embedded PSRAM 8MB (AP_3v3)", **more})


def flashed(board, *args, **more):
    board.flash.write_bytes(esp_full(board.info["chip"], *args, **more).ljust(board.info["flash"], b"\xff"))
    return board


def at(bench, path):
    return next(b for b in bench.boards() if b["path"] == path)


def do(bench, kind, path, ident="", **options):
    """Plan it, start it, and wait for the end."""
    plan = bench.plan(kind, at(bench, path)["id"], ident, options)
    assert not plan["need"], plan
    job = bench.start(plan["action"], plan["token"])
    assert job.done.wait(60), json.dumps(job.view(True), indent=1)
    return job


def wait_for(what, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("it never came")
