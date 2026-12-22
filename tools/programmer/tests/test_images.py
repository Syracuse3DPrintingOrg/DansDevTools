"""What a firmware file is, where it goes and whether it is whole."""

import io
import json
import struct
import zipfile

import pytest

from board_programmer import images, known
from board_programmer.demo import MB, USUAL, esp_app, esp_full, hexed, table, uf2


def test_a_full_image_goes_at_the_start_and_an_app_does_not():
    full = images.read("a.bin", esp_full("ESP32", "shed", "1.2.3", b"ESPHome version 2026.11.0\0"))
    assert (full["kind"], full["chips"], full["whole"], full["parts"][0]["offset"], full["flash"]) == ("esp", ["ESP32"], True, 0, 4 * MB)
    assert (full["firmware"], full["project"]) == ("ESPHome", "shed")
    app = images.read("b.bin", esp_app("ESP32-C3", "shed", "1.2.3"))
    assert (app["chips"], app["whole"], app["parts"][0]["offset"], app["version"]) == (["ESP32-C3"], False, 0x10000, "1.2.3")


def test_an_image_without_its_empty_start_goes_where_the_bootloader_belongs():
    # MicroPython's ESP32 file begins with the bootloader. Written at 0 the board would never start.
    whole = esp_full("ESP32", "micropython", "v1.29.0", b"MicroPython v1.29.0 on")
    got = images.read("ESP32_GENERIC.bin", whole[0x1000:])
    assert got["parts"][0]["offset"] == 0x1000 and got["whole"] and got["version"] == "1.29.0"
    # An S3's bootloader is at 0, so nothing is missing from its file.
    assert images.read("s3.bin", esp_full("ESP32-S3", "micropython", "v1.29.0"))["parts"][0]["offset"] == 0


@pytest.mark.parametrize("break_it, says", [(lambda d: d[:-5000], "cut short"), (lambda d: d[:300_000] + bytes([d[300_000] ^ 1]) + d[300_001:], "damaged"), (lambda d: b"", "empty"),
                                            (lambda d: b"\x1f\x8b" + d, "packed"), (lambda d: b"<!doctype html><title>404</title>", "not firmware"), (lambda d: b"just words\n" * 50, "text file")])
def test_a_damaged_or_wrong_file_is_refused(break_it, says):
    with pytest.raises(images.ImageError, match=says):
        images.read("x.bin", break_it(esp_full("ESP32", "shed", "1")))


def test_every_byte_counts_in_the_checksum():
    data = bytearray(esp_app("ESP32", "x", "1", size=20_000))
    data[23] = 0                       # no SHA-256 after it: the one-byte checksum has to catch it
    images.esp_image(bytes(data), 0)
    data[9_999] ^= 0x10
    with pytest.raises(images.ImageError, match="damaged"):
        images.esp_image(bytes(data), 0)


def test_uf2_says_its_chip_and_a_missing_block_is_noticed():
    data = uf2(b"\1" * 5000)
    assert images.read("p.uf2", data)["chips"] == ["RP2040"]
    assert images.read("p.uf2", uf2(b"\1" * 5000, 0xE48BFF59))["chips"] == ["RP2350"]
    # The first block of an RP2350 file is for that chip's erratum and points at the end of a 16 MB flash.
    odd = struct.pack("<8I", 0x0A324655, 0x9E5D5157, 0x2000, 0x10FFFF00, 256, 0, 2, 0xE48BFF57) + bytes(476) + struct.pack("<I", 0x0AB16F30)
    got = images.read("p.uf2", odd + uf2(b"\1" * 5000, 0xE48BFF59))
    assert got["chips"] == ["RP2350"] and got["flash"] < 10_000
    with pytest.raises(images.ImageError, match="cut short"):
        images.read("p.uf2", data[:-100])


def test_hex_and_bare_binaries():
    avr = struct.pack("<4H", 0x940C, 0x34, 0x940C, 0x51) + bytes(3000)
    got = images.read("blink.hex", hexed(avr))
    assert (got["kind"], got["chips"], got["size"]) == ("avr", [], len(avr))
    lines = hexed(avr).splitlines()
    with pytest.raises(images.ImageError, match="line 6"):
        images.read("blink.hex", b"\n".join([*lines[:5], lines[5][:12] + b"7" + lines[5][13:], *lines[6:]]))
    with pytest.raises(images.ImageError, match="last line is missing"):
        images.read("blink.hex", b"\n".join(lines[:-1]))
    # One that can only be a whole program, and one that could as well sit behind a printer board's bootloader:
    # written to the wrong place it would take that bootloader with it, so it is not guessed.
    sure = images.read("f.bin", struct.pack("<2I", 0x20005000, 0x08000145) + bytes(4000))
    assert (sure["kind"], sure["parts"][0]["offset"], sure["unsure"]) == ("stm32", known.STM32_FLASH, False)
    assert images.read("firmware.bin", struct.pack("<3I", 0x20020000, 0x0800C101, 0x08008901) + bytes(200_000))["unsure"]


def zipped(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def test_a_zip_of_parts_keeps_each_in_its_place():
    boot, app = esp_app("ESP32-S3", desc=False, size=2000), esp_app("ESP32-S3", "shed", "2")
    listed = {"flasher_args.json": json.dumps({"flash_files": {"0x0": "bootloader/bootloader.bin", "0x8000": "partition_table/partition-table.bin", "0x10000": "shed.bin"}}),
              "bootloader/bootloader.bin": boot, "partition_table/partition-table.bin": table(USUAL), "shed.bin": app}
    got = images.read("build.zip", zipped(listed))
    assert [(p["offset"], len(p["data"])) for p in got["parts"]] == [(0, len(boot)), (0x8000, 0xC00), (0x10000, len(app))]
    assert got["chips"] == ["ESP32-S3"] and got["version"] == "2"
    named = {"sketch.ino.bin": app, "sketch.ino.bootloader.bin": boot, "sketch.ino.partitions.bin": table(USUAL)}
    assert [p["offset"] for p in images.read("sketch.zip", zipped(named))["parts"]] == [0, 0x8000, 0x10000]


def test_a_zip_cannot_reach_out_or_mix_chips():
    with pytest.raises(images.ImageError, match="points outside"):
        images.read("x.zip", zipped({"../../etc/passwd.bin": b"x"}))
    mixed = {"a.ino.bin": esp_app("ESP32", "x", "1"), "a.bootloader.bin": esp_app("ESP32-S3", desc=False, size=2000), "a.partitions.bin": table(USUAL)}
    with pytest.raises(images.ImageError, match="different chips"):
        images.read("x.zip", zipped(mixed))
    with pytest.raises(images.ImageError, match="missing"):
        images.read("x.zip", zipped({"flasher_args.json": json.dumps({"flash_files": {"0x0": "gone.bin"}})}))


def test_the_app_that_runs_is_the_one_the_update_record_picks():
    rows = images.partitions(table(USUAL))

    def entry(seq: int, state: int = 2) -> bytes:
        return struct.pack("<I", seq) + bytes(20) + struct.pack("<II", state, images.crc32_le(struct.pack("<I", seq)))
    blank = b"\xff" * 0x1000
    assert images.running(rows, blank * 2)["name"] == "app0"
    assert images.running(rows, entry(1).ljust(0x1000, b"\xff") + entry(2).ljust(0x1000, b"\xff"))["name"] == "app1"
    # A slot the bootloader gave up on, and one whose checksum is wrong, do not count.
    assert images.running(rows, entry(1).ljust(0x1000, b"\xff") + entry(2, state=3).ljust(0x1000, b"\xff"))["name"] == "app0"
    assert images.running(rows, entry(1).ljust(0x1000, b"\xff") + (struct.pack("<I", 2) + bytes(28)).ljust(0x1000, b"\xff"))["name"] == "app0"


def test_the_update_records_checksum_is_the_bootloaders():
    # From a real board's record: sequence 1 is written with this number.
    assert images.crc32_le(struct.pack("<I", 1)) == 0x4743989A
