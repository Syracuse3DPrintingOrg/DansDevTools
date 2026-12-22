"""The PN532's frames and its two links."""

import pytest

from nfc_tags import pretend as P
from nfc_tags.pn532 import ACK, NACK, I2cLink, Pn532, ReaderError, SerialLink, pack, targets, unpack


def test_the_manuals_own_frames():
    assert pack(b"\x02") == bytes.fromhex("0000ff02fed4022a00")
    # UM0701-02's answer of a PN532: IC 32, version 1.6, all three protocols
    assert unpack(bytes.fromhex("0000ff06fad50332010607e800"))[:2] == ("data", bytes.fromhex("d50332010607"))
    assert unpack(ACK)[0] == "ack" and unpack(NACK)[0] == "nack"
    assert unpack(bytes.fromhex("0000ff01ff7f8100"))[0] == "error"


def test_a_long_frame_and_a_damaged_one():
    body = b"\xd4" + bytes(range(256)) + b"\x01\x02"
    long = pack(body[1:])
    assert long[3:5] == b"\xff\xff" and unpack(long)[1] == body
    assert unpack(long[:40])[0] == "more"
    bad = bytearray(pack(b"\x02\x01"))
    bad[7] ^= 1
    assert unpack(bytes(bad))[0] == "bad"


def test_a_sleeping_chip_is_woken_and_named(chip):
    bus = P.PretendBus(chip)
    assert chip.asleep
    assert Pn532(I2cLink(bus)).begin() == "1.6"


def test_a_damaged_answer_is_asked_for_again_and_nothing_is_done_twice(chip):
    bus = P.PretendBus(chip)
    r = Pn532(I2cLink(bus))
    r.begin()
    chip.field = [P.PretendNtag("04:11:22:33:44:55:80")]
    r.look()
    bus.damage, chip.exchanges = 1, 0
    assert len(r.exchange(1, b"\x30\x00")) == 16
    assert chip.exchanges == 1


def test_unplugged_wires_are_said_in_words(chip):
    bus = P.PretendBus(chip)
    r = Pn532(I2cLink(bus))
    r.begin()
    bus.there = False
    with pytest.raises(ReaderError) as err:
        r.look()
    assert err.value.gone and "wires" in str(err.value)


def test_a_reader_on_a_serial_adapter(chip):
    r = Pn532(SerialLink(P.PretendSerial(chip)))
    assert r.begin() == "1.6"
    chip.field = [P.PretendNtag("04:11:22:33:44:55:80")]
    assert r.look()[0]["uid"].hex() == "04112233445580"
    r.link.port.there = False
    with pytest.raises(ReaderError) as err:
        r.look()
    assert err.value.gone


@pytest.mark.parametrize("what", ["silent", "chatty"])
def test_an_adapter_with_something_else_on_it(chip, what):
    r = Pn532(SerialLink(P.PretendSerial(chip, what)))
    r.first = 0.05
    with pytest.raises(ReaderError):
        r.begin()


def test_another_chip_that_speaks_the_same_frames(chip):
    chip.ic = 0x33
    with pytest.raises(ReaderError, match="not a PN532"):
        Pn532(I2cLink(P.PretendBus(chip))).begin()


@pytest.mark.parametrize("answer", ["", "01", "0101004400ff", "010100440007041122", "02010044000704112233445580", "0101000420 04 08112233 ff".replace(" ", "")])
def test_an_answer_that_lies_about_its_lengths(answer):
    for t in targets(bytes.fromhex(answer)):
        assert len(t["uid"]) in (4, 7, 10)
