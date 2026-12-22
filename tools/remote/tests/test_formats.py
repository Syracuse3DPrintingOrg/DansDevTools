import json

import pytest

from ir_remote import codes, formats as F

SAMPLES = [{"protocol": p, "address": 0x2B & a, "command": 0x5A & c} for p, (_, a, c) in codes.PROTOCOLS.items()]
RAW = {"protocol": "raw", "frequency": 36000, "data": [3500, 1700] + [430, 430, 430, 1290] * 20 + [430]}


@pytest.mark.parametrize("s", SAMPLES, ids=lambda s: s["protocol"])
def test_there_and_back(s):
    assert F.from_pronto(F.to_pronto(s)) == s
    assert F.from_broadlink(F.to_broadlink(s)) == s
    keys, wrong = F.from_flipper(F.to_flipper([{"name": "Power", "signal": s}]))
    assert keys == [{"name": "Power", "signal": s}] and not wrong


def test_raw_there_and_back():
    assert codes.same(F.from_pronto(F.to_pronto(RAW)), RAW) and F.from_pronto(F.to_pronto(RAW))["frequency"] == 36000
    assert F.from_flipper(F.to_flipper([{"name": "x", "signal": RAW}]))[0][0]["signal"] == RAW


def test_flippers_own_example():
    """InfraredFileFormats.md, whole."""
    text = """Filetype: IR signals file
Version: 1
#
name: Button_1
type: parsed
protocol: NECext
address: EE 87 00 00
command: 5D A0 00 00
#
name: Button_2
type: raw
frequency: 38000
duty_cycle: 0.330000
data: 504 3432 502 483 500 484 510 502 502 482 501 485 509 1452 504 1458 509 1452 504 481 501 474 509 3420 503
#
name: Vol_up
type: parsed
protocol: SIRC
address: 01 00 00 00
command: 15 00 00 00
#
name: Broken
type: parsed
protocol: Nonsense
address: 01 00 00 00
command: 15 00 00 00
"""
    keys, wrong = F.from_flipper(text)
    assert [k["name"] for k in keys] == ["Button 1", "Button 2", "Volume Up"] and wrong == ["Broken"]
    assert keys[0]["signal"] == {"protocol": "NECext", "address": 0x87EE, "command": 0xA05D}
    assert keys[1]["signal"]["data"][:3] == [504, 3432, 502] and keys[2]["signal"] == {"protocol": "SIRC", "address": 1, "command": 0x15}


def test_esphomes_own_pronto_example_is_read():
    s = F.from_pronto("0000 006D 0010 0000 0008 0020 0008 0046 000A 0020 0008 0020 0008 001E 000A 001E 000A 0046 000A 001E 0008 0020 0008 0020 0008 0046 "
                      "000A 0046 000A 0046 000A 001E 000A 001E 0008 06C3")
    assert s == {"protocol": "Denon", "address": 2, "command": 226}


def test_broadlinks_units():
    """protocol.md: 8920 µs is 0x124 and 4450 µs is 0x92 in its units."""
    import base64
    d = base64.b64decode(F.to_broadlink({"protocol": "raw", "frequency": 38000, "data": [8920, 4450, 560]}))
    assert d[:2] == b"\x26\x00" and d[4] == 0 and abs(int.from_bytes(d[5:7], "big") - 0x124) <= 1 and abs(d[7] - 0x92) <= 1 and (len(d) + 4) % 16 == 0
    assert d[4 + int.from_bytes(d[2:4], "little") - 3:][:1] == b"\x00"        # the long silence at the end


def test_for_the_house():
    tv = [{"name": "Power", "signal": {"protocol": "Samsung32", "address": 7, "command": 2}}, {"name": "Power", "signal": {"protocol": "NEC", "address": 4, "command": 8}},
          {"name": 'Say "Hi"', "signal": {"protocol": "SIRC", "address": 1, "command": 21}}, {"name": "Fan", "signal": RAW}]
    y = F.to_esphome("Living Room", tv)
    assert "transmit_samsung:\n          data: 0xE0E040BF" in y and "address: 0xFB04\n          command: 0xF708" in y
    assert "data: 0xA90\n          nbits: 12" in y and '"Living Room Say \\"Hi\\""' in y and "code: [3500, -1700, 430, -430" in y and "carrier_frequency: 36000Hz" in y
    ha = F.to_home_assistant("Living Room", tv)
    assert "living_room_power:" in ha and "living_room_power_2:" in ha and '"b64:' in ha
    lines = [x for x in F.to_tasmota("Living Room", tv).split("\n") if x.startswith("IRsend")]
    assert json.loads(lines[0][7:]) == {"Protocol": "SAMSUNG", "Bits": 32, "Data": "0xE0E040BF"} and lines[3].startswith("IRsend 36000,3500,1700,430")


def test_pasted_text():
    power, mute = SAMPLES[0], SAMPLES[4]
    keys, wrong = F.anything(f"Power: {F.to_pronto(power)}\n\nMute\n{F.to_pronto(mute)}\nb64:{F.to_broadlink(power)}\n")
    assert [k["name"] for k in keys] == ["Power", "Mute", "Key 3"] and keys[2]["signal"] == power and not wrong
    assert F.anything(F.to_pronto(power).replace(" 0015", "\n0015", 3))[0][0]["signal"] == power


@pytest.mark.parametrize("text", ["", "hello there", "0000 006D 0022", "0100 006D 0001 0000 0157 00AC", "0000 006D 0022 0002 0157 00AC", "Filetype: Flipper SubGhz Key File\nVersion: 1",
                                  "sgCAAA0NDQ0NDQ0N", "JgAAAA==", "x" * 500_000, "Filetype: IR signals file\nVersion: 1\n", "Filetype: IR signals file\nname: a\ntype: raw\ndata: 1 2 99999999\n#\n"])
def test_what_is_no_remote(text):
    try:
        keys, wrong = F.anything(text)
    except codes.CodeError as err:
        assert str(err).endswith(".")
    else:
        assert not keys and wrong


def test_every_remote_in_the_library_can_be_sent():
    from ir_remote import library
    index = library.index()
    assert index["licence"] == "CC0-1.0" and len(index["remotes"]) > 150
    for r in index["remotes"]:
        one = library.one(r["n"])
        assert one["name"] and len(one["keys"]) == r["keys"] >= 3
        for k in one["keys"]:
            assert codes.check(k["signal"]) == k["signal"] and 0 < len(k["name"]) <= 24
    assert library.one(-1) is None and library.one(10_000) is None


@pytest.mark.parametrize("given,read", [("Vol_up", "Volume Up"), ("NETFLIX", "Netflix"), ("HDMI", "HDMI"), ("Brightness_dn", "Brightness Down"), ("Ch_next", "Channel Up"), ("OK", "OK"), ("3", "3")])
def test_names_as_people_say_them(given, read):
    assert F.key_name(given) == read
