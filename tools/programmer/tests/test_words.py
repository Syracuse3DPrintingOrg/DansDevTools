"""What boards say: boot logs, speeds, crashes, Improv. The logs are what real firmware printed."""

import os
import struct
from pathlib import Path

import pytest

from board_programmer import boot, elf, improv, programs
from board_programmer.demo import BLANK, ESPHOME, IMAGE_LOOP, ROM, garble

LOG = Path(__file__).parent / "logs"
TEXT = (ROM + "".join(ESPHOME).replace("{version}", "2026.11.0").replace("{flash}", "4")).encode()


@pytest.mark.parametrize("name, state, firmware, version", [("tasmota", "crash", "Tasmota", "16.1.0"), ("micropython", "boots", "MicroPython", "1.29.0"), ("esphome", "crash", "ESPHome", "")])
def test_real_logs(name, state, firmware, version):
    got = boot.read((LOG / f"{name}.log").read_bytes())
    assert (got["state"], got["firmware"], got["version"]) == (state, firmware, version)
    assert name == "micropython" or len(got["trace"]) >= 8


def test_what_is_wrong_is_said():
    def state(text: str) -> str:
        return boot.read(text.encode())["state"]
    assert boot.read(b"")["state"] == "silent"
    assert state(ROM.split("configsip")[0] + "".join(BLANK)) == "blank"
    assert state((ROM + "Guru Meditation Error: Core  1 panic'ed (LoadProhibited). Exception was unhandled.\r\nRebooting...\r\n") * 4) == "loop"
    assert state(ROM + "Brownout detector was triggered\r\n") == "power"
    assert state("ESP-ROM:esp32s3-20210327\r\nrst:0x15 (USB_UART_CHIP_RESET),boot:0x0 (DOWNLOAD(USB/UART0))\r\nwaiting for download\r\n") == "bootloader"
    small = boot.read((ROM + "E (412) spi_flash: Detected size(4096k) smaller than the size in the binary image header(8192k). Probe failed.\r\n" + IMAGE_LOOP).encode())
    assert small["state"] == "loop" and "built for 8 MB" in small["says"] and "has 4 MB" in small["says"]


def test_a_board_that_left_its_bootloader_is_not_said_to_be_in_it():
    before = "rst:0x1 (POWERON_RESET),boot:0x3 (DOWNLOAD_BOOT(UART0/UART1/SDIO_REI_REO_V2))\r\nwaiting for download\r\n"
    assert boot.read((before + ROM + "MicroPython v1.29.0 on 2026-08-24").encode())["state"] == "boots"


@pytest.mark.parametrize("sent", [9600, 57600, 74880, 115200, 230400])
def test_only_the_right_speed_looks_like_text(sent):
    scores = {read: boot.score(garble(TEXT, sent, read)) for read in boot.TRY}
    assert max(scores, key=scores.get) == sent and scores[sent] >= 0.85
    assert all(s < 0.6 for read, s in scores.items() if read != sent), scores


def test_noise_is_not_text():
    assert boot.score(os.urandom(300)) < 0.6 and boot.score(b"\xff" * 200) < 0.6 and boot.score(b"\0" * 200) == 0
    assert boot.score("Température: 21,5 °C\r\n".encode() * 3) > 0.85


def test_improv_packets_among_a_log():
    r = improv.Reader()
    p = improv.packet(improv.RESULT, bytes([improv.INFO, 8]) + b"\3abc\3def")
    raw = b"[I][wifi]: IMPROV is on\r\n" + p + b"[D]: more\r\n" + p[:-2] + b"\0\n" + improv.packet(improv.STATE, b"\2")
    got = [x for i in range(0, len(raw), 5) for x in r.feed(raw[i:i + 5])]
    assert [k for k, _ in got] == [improv.RESULT, improv.STATE]   # the one with a wrong checksum is left out
    assert improv.strings(got[0][1]) == (improv.INFO, ["abc", "def"])
    # The example in the standard.
    assert improv.join("MyWirelessAP", "mysecurepassword") == b"IMPROV\x01\x03\x20\x01\x1e\x0cMyWirelessAP\x10mysecurepassword" + bytes([sum(b"IMPROV\x01\x03\x20\x01\x1e\x0cMyWirelessAP\x10mysecurepassword") & 0xFF]) + b"\n"
    with pytest.raises(ValueError):
        improv.join("x" * 33, "")


def test_functions_are_found_by_address(tmp_path):
    names = b"\0_ZN7esphome4wifi5setupEv\0main\0"
    symbols = b"".join(struct.pack("<IIIBBH", n, v, size, 2, 0, 1) for n, v, size in ((1, 0x400D1000, 0x80), (26, 0x400D2000, 0x40)))
    body = bytes(52) + symbols + names
    heads = [bytes(40), struct.pack("<10I", 0, 2, 0, 0, 52, len(symbols), 2, 0, 4, 16), struct.pack("<10I", 0, 3, 0, 0, 52 + len(symbols), len(names), 0, 0, 1, 0)]
    head = bytearray(body)
    head[:52] = b"\x7fELF\x01\x01\x01" + bytes(9) + struct.pack("<HHIIIIIHHHHHH", 2, 94, 1, 0, 0, len(body), 0, 52, 0, 0, 40, 3, 0)
    f = tmp_path / "a.elf"
    f.write_bytes(bytes(head) + b"".join(heads))
    assert [x["name"] for x in elf.where(f, ["0x400d1010", "0x400d2000", "0x400d3000"])] == ["esphome::wifi::setup + 16", "main + 0", ""]


@pytest.mark.parametrize("program, said, words", [
    ("esptool", "A fatal error occurred: This chip is ESP32, not ESP32-S3. Wrong chip argument?", "is an ESP32, and the firmware is for the ESP32-S3"),
    ("esptool", "NOTE: noise\nA fatal error occurred: Failed to connect to ESP32: No serial data received.", "did not go into its bootloader"),
    ("esptool", "A fatal error occurred: MD5 of file does not match data in flash!", "not what was sent"),
    ("esptool", "something new nobody has seen", "stopped before it was done"),
    ("avrdude", "avrdude: stk500_getsync() attempt 10 of 10: not in sync: resp=0x00", "bootloader did not answer"),
    ("openocd", "Error: init mode failed (unable to connect to the target)", "the chip did not answer"),
    ("picotool", "No accessible RP-series devices in BOOTSEL mode were found.", "not in BOOTSEL mode")])
def test_failures_are_sentences_with_something_to_try(program, said, words):
    err = programs.failed(program, said)
    assert words in err.says and err.fixes and "fatal" not in err.says
