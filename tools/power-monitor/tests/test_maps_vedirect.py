from pathlib import Path

import pytest

from benchkit import codec, regmap
from benchkit.vedirect import VeDirectParser, make_block

MAPS = sorted((Path(regmap.__file__).parent / "maps").glob("*.toml"))
SUPPLIES = {"riden-rd6006", "riden-rd6012", "riden-rd6018", "dps5005"}


def test_every_map_is_there():
    ids = {p.stem for p in MAPS}
    assert ids >= {"pzem-004t-v3", "pzem-017", "eastron-sdm120", "eastron-sdm630", "riden-rd6006", "riden-rd6012",
                   "riden-rd6018", "dps5005", "epever-tracer", "renogy-rover", "growatt-min", "victron-gx-system"}


@pytest.mark.parametrize("path", MAPS, ids=lambda p: p.stem)
def test_map_loads_and_is_honest(path):
    m = regmap.load(path)
    assert m["id"] == path.stem
    assert m["verified"] is False
    assert m["sources"] and all(isinstance(s, str) and s for s in m["sources"])
    assert "NOT VERIFIED ON HARDWARE" in path.read_text()
    assert regmap.read_plan(m)
    writable = [r for r in m["registers"].values() if r["access"] == "rw"]
    if m["id"] in SUPPLIES:
        assert set(m["supply"]) >= {"voltage_set", "current_set", "output_enable"}
        assert m["identify"]["register"] == "model_id"
        assert {r["name"] for r in writable} == {"voltage_set", "current_set", "output_enable"}
    else:
        assert not writable, "only supplies have writable registers"
        assert not m["supply"]


def test_pzem_low_word_first():
    m = regmap.load(next(p for p in MAPS if p.stem == "pzem-004t-v3"))
    # current 0x0001 (low) 0x0002 (high): 4567 + 0 * 65536 mA
    decoded = regmap.decode_block(m, "input", 0, [1203, 4567, 1, 5480, 0, 0, 0, 600, 95, 0xFFFF])
    assert decoded["voltage"]["value"] == 120.3
    assert decoded["current"]["value"] == pytest.approx((4567 + 65536) * 0.001)
    assert decoded["alarm"]["faults"] == ["Power above the alarm threshold"]


def test_riden_scales_differ_and_ranges_hold():
    rd6006 = regmap.load(next(p for p in MAPS if p.stem == "riden-rd6006"))
    rd6018 = regmap.load(next(p for p in MAPS if p.stem == "riden-rd6018"))
    assert rd6006["registers"]["current_set"]["scale"] == 0.001
    assert rd6018["registers"]["current_set"]["scale"] == 0.01
    assert regmap.to_raw(rd6006["registers"]["voltage_set"], 12.34) == [1234]
    assert regmap.to_raw(rd6018["registers"]["current_set"], 17.5) == [1750]
    with pytest.raises(regmap.MapError):
        regmap.to_raw(rd6006["registers"]["current_set"], 6.5)
    with pytest.raises(regmap.MapError):
        regmap.to_raw(rd6006["registers"]["voltage_set"], float("nan"))


def test_epever_status_bits():
    m = regmap.load(next(p for p in MAPS if p.stem == "epever-tracer"))
    d = regmap.decode_block(m, "input", 0x3200, [0x0012, (1 << 15) | (1 << 10) | 1])
    assert "Battery under-voltage" not in d["battery_status"]["faults"]  # 0x12 is a code plus a bit
    assert "Battery over temperature" in d["battery_status"]["faults"]
    assert "Input over current" in d["charging_status"]["faults"]


def test_sdm120_floats():
    m = regmap.load(next(p for p in MAPS if p.stem == "eastron-sdm120"))
    d = regmap.decode_block(m, "input", 0, codec.encode(230.5, "f32") + [0] * 4 + codec.encode(1.25, "f32"))
    assert d["voltage"]["value"] == pytest.approx(230.5)
    assert d["current"]["value"] == pytest.approx(1.25)


# VE.Direct -----------------------------------------------------------------------

MPPT = {"PID": "0xA053", "FW": "159", "SER#": "HQ0000AAAAA", "V": "12800", "I": "-120", "VPV": "18450", "PPV": "54",
        "CS": "3", "MPPT": "2", "OR": "0x00000000", "ERR": "0", "LOAD": "ON", "IL": "300", "H19": "1234",
        "H20": "12", "H21": "60", "H22": "15", "H23": "65", "HSDS": "42"}


def test_vedirect_block_decodes():
    p = VeDirectParser()
    blocks = p.feed(make_block(MPPT))
    assert len(blocks) == 1
    b = blocks[0]
    assert b["ok"] and b["faults"] == []
    d = b["decoded"]
    assert d["voltage"] == {"value": 12.8, "unit": "V"}
    assert d["current"]["value"] == -0.12
    assert d["pv-voltage"]["value"] == 18.45 and d["pv-power"]["value"] == 54
    assert d["state"]["text"] == "Bulk" and d["mppt"]["text"] == "MPP tracker active"
    assert d["yield-total-energy"] == {"value": 12340, "unit": "Wh"}
    assert d["yield-today-energy"]["value"] == 120
    assert b["fields"]["SER#"] == "HQ0000AAAAA"


def test_vedirect_byte_by_byte_with_hex_frames_and_faults():
    p = VeDirectParser()
    bad = dict(MPPT, ERR="33", AR="5", OR="0x00000001")
    data = make_block(MPPT) + make_block(bad)
    # A HEX reply arrives in the middle of the second block's text; it is not part of the checksum.
    cut = len(make_block(MPPT)) + 20
    data = data[:cut] + b":A0102000543\n" + data[cut:]
    out = []
    for i in range(len(data)):
        out += p.feed(data[i:i + 1])
    assert [b["ok"] for b in out] == [True, True]
    assert p.hex_lines == [":A0102000543"]
    faults = out[1]["faults"]
    assert "Error 33: Input voltage too high (solar panel)" in faults
    assert "Alarm: Low voltage" in faults and "Alarm: Low SOC" in faults
    assert out[1]["decoded"]["off-reason"]["text"] == "No input power"


def test_vedirect_checksum_byte_can_be_a_colon_or_tab():
    p = VeDirectParser()
    hits = 0
    for n in range(2000):
        block = make_block({"V": "12000", "SER#": "A" * (n % 40) + "Z" * (n // 40 % 20)})
        got = p.feed(block)
        assert got and got[0]["ok"], f"checksum byte {block[-1]:#x}"
        hits += block[-1] in (0x3A, 0x09, 0x0D, 0x0A)
    assert hits >= 4


def test_vedirect_bad_checksum_and_mid_stream_start():
    good = make_block(MPPT)
    corrupt = bytearray(good)
    corrupt[10] ^= 0x01
    p = VeDirectParser()
    out = p.feed(bytes(corrupt) + good)
    assert [b["ok"] for b in out] == [False, True]
    assert out[0]["decoded"] == {}
    late = VeDirectParser()
    assert late.feed(good[25:]) == []          # joined mid-block: that block is not reported
    assert late.feed(good)[0]["ok"]


def test_vedirect_garbage_does_not_grow_forever():
    p = VeDirectParser()
    assert p.feed(b"\r\n" + b"x" * 5000) == []
    assert len(p.label) <= 16 and len(p.value) <= 64
    assert p.feed(make_block(MPPT))[0]["ok"]
