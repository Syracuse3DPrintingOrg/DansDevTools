"""Numbers, checks, frames and timing against published figures. Each test names where the figure is from."""

import binascii
import struct

import pytest
from conftest import Wrong

near = pytest.approx


def test_whole_numbers_and_bases(js):
    assert js("['0x1F', '1Fh', '0b11111', '0o37', '31', '$1F'].map(t => bits.whole(t).value)") == [31] * 6
    assert js("['1F', '0x', 'hello', '1.5', ''].map(t => bits.whole(t))") == [None] * 5
    b = js("bits.bases(-1n, 16)")
    assert b["hex"] == "FFFF" and b["unsigned"] == 65535 and b["signed"] == -1
    f = js("bits.field(0xABCDn, 11, 8)")
    assert f["unsigned"] == 0xB and f["signed"] == -5 and f["mask"] == 0x0F00


def test_registers_in_all_four_orders(js):
    # 230.5 is 43 66 80 00 (struct). Each way a meter may send it must come out under its own name, and be picked.
    a, b, c, d = struct.pack(">f", 230.5)
    sent = {"ABCD": (a << 8 | b, c << 8 | d), "CDAB": (c << 8 | d, a << 8 | b), "BADC": (b << 8 | a, d << 8 | c), "DCBA": (d << 8 | c, b << 8 | a)}
    for order, regs in sent.items():
        r = js("bits.registers(a[0])", regs)
        assert r["best"]["order"] == order and r["best"]["float"] == 230.5 and r["asFloat"], order
        assert [m["regs"] for m in js("bits.toRegisters(230.5, 'float')") if m["order"] == order] == [list(regs)]


def test_registers_that_hold_a_whole_number(js):
    r = js("bits.registers([0, 1234])")
    assert r["best"]["int"] == 1234 and not r["asFloat"]
    assert js("bits.registers([0xFFFF, 0xFF85])")["rows"][0]["int"] == -123
    assert js("bits.longRegisters([0x4037, 0, 0, 0])")[0]["float"] == 23.0
    with pytest.raises(Wrong):
        js("bits.registers([1, 70000])")


def test_float_parts(js):
    # The example in Wikipedia's article on binary32: 0.15625 is 0, 124, 1.25.
    f = js("bits.ieee(0.15625, 32)")
    assert (f["sign"], f["exponent"], f["significand"], f["kind"]) == (0, 124, 1.25, "normal")
    assert bytes(js("bits.ieee(0.1, 64)")["bytes"]) == struct.pack(">d", 0.1)
    assert js("bits.ieee(1e-45, 32)")["kind"] == "subnormal"


def test_every_crc_gives_its_catalogue_check(js):
    # Greg Cook's catalogue gives each one's value for "123456789". 45 of them.
    assert js("bits.CRCS.filter(c => bits.crc(c, bits.textBytes('123456789')) !== c.check).map(c => c.name)") == []
    assert js("bits.CRCS.length") == 45


def test_checks_against_python(js):
    data = bytes(range(0, 250, 7)) + b"bench"
    by = {c["name"]: c["value"] for c in js("bits.allChecks(a[0])", list(data))}
    assert by["CRC-32/ISO-HDLC"] == binascii.crc32(data)
    assert by["CRC-16/XMODEM"] == binascii.crc_hqx(data, 0) and by["CRC-16/IBM-3740"] == binascii.crc_hqx(data, 0xFFFF)
    assert by["LRC"] == -sum(data) & 0xFF and by["Sum of the bytes"] == sum(data) & 0xFF
    # Wikipedia's Fletcher-16 example: "abcde" is C8F0.
    assert {c["name"]: c["value"] for c in js("bits.allChecks(bits.textBytes('abcde'))")}["Fletcher-16"] == 0xC8F0
    # NMEA 0183: the XOR of what lies between $ and *, as in the usual GGA example (*47).
    gga = "GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"
    assert {c["name"]: c["value"] for c in js("bits.allChecks(bits.textBytes(a[0]))", gga)}["XOR of the bytes"] == 0x47


def test_lin_checksum(js):
    # LIN 2.1 specification, 2.8.3: 4A 55 93 E5 gives E6.
    assert js("bits.SUMS.filter(s => s.name === 'LIN')[0].of([0x4A, 0x55, 0x93, 0xE5])") is not None
    assert js("bits.SUMS.filter(s => s.name === 'LIN')[0].of([0x4A, 0x55, 0x93, 0xE5])") == 0xE6


def test_which_check_is_it(js):
    frame = bytes.fromhex("1103006B0003") + struct.pack("<H", 0x8776)
    hits = js("bits.whichFrame(a[0])", list(frame))
    assert hits[0]["name"] == "CRC-16/MODBUS" and hits[0]["order"] == "low byte first"
    data = b"\x01\x02\x03\x04\x05"
    hits = js("bits.which(a[0], a[1], 32)", list(data), binascii.crc32(data))
    assert [h["name"] for h in hits] == ["CRC-32/ISO-HDLC"]
    assert js("bits.which([1,2,3,4,5], 0x12345678, 32)") == []


def test_hex_as_it_is_pasted(js):
    for t in ("01 03 0A", "0x01,0x03,0x0A", "01030A", "01-03-0a", "[1, 3, a]"):
        assert js("bits.bytesOf(a[0])", t) == [1, 3, 10], t
    with pytest.raises(Wrong, match="not hex"):
        js("bits.bytesOf('01 zz')")
    with pytest.raises(Wrong, match="odd number"):
        js("bits.bytesOf('010')")


# ---------- Modbus: the examples printed in the Modbus documents ----------

def test_modbus_requests(js):
    # Modicon Modbus Protocol Reference Guide PI-MBUS-300: unit 11 hex, registers 40108 to 40110, CRC 76 87; its ASCII form ends in 7E.
    f = js("bits.modbusBuild({unit: 0x11, fn: 3, address: 0x6B, count: 3})")
    assert bytes(f["rtu"]).hex(" ") == "11 03 00 6b 00 03 76 87"
    assert f["ascii"].startswith(":1103006B00037E")
    assert bytes(f["tcp"]).hex(" ") == "00 01 00 00 00 06 11 03 00 6b 00 03"
    # Modbus Application Protocol V1.1b3: 16 writes 000A and 0102 from address 1; 15 writes ten coils from 0013, CD 01; 5 turns coil 00AC on.
    assert bytes(js("bits.modbusBuild({unit: 1, fn: 16, address: 1, values: [0x000A, 0x0102]})")["pdu"]).hex(" ") == "10 00 01 00 02 04 00 0a 01 02"
    assert bytes(js("bits.modbusBuild({unit: 1, fn: 15, address: 0x13, values: [1,0,1,1,0,0,1,1,1,0]})")["pdu"]).hex(" ") == "0f 00 13 00 0a 02 cd 01"
    assert bytes(js("bits.modbusBuild({unit: 1, fn: 5, address: 0xAC, values: [true]})")["pdu"]).hex(" ") == "05 00 ac ff 00"
    with pytest.raises(Wrong, match="1 to 125"):
        js("bits.modbusBuild({unit: 1, fn: 3, address: 0, count: 126})")


def test_modbus_answers(js):
    r = js("bits.modbusRead('11 03 06 AE 41 56 52 43 40 49 AD')")
    assert r["good"] and r["type"] == "answer" and r["values"] == [0xAE41, 0x5652, 0x4340]
    q = js("bits.modbusRead('11 03 00 6B 00 03 76 87')")
    assert q["type"] == "request" and q["address"] == 107 and q["count"] == 3 and "40108" in str(q["fields"])
    e = js("bits.modbusRead('0A 81 02 B0 53')")
    assert e["type"] == "exception" and "no such register" in e["says"]
    t = js("bits.modbusRead('00 01 00 00 00 06 11 03 00 6B 00 03')")
    assert t["kind"] == "TCP" and t["type"] == "request"
    assert js("bits.modbusRead(':1103006B00037E')")["good"]
    swapped = js("bits.modbusRead('11 03 00 6B 00 03 87 76')")
    assert not swapped["good"] and "wrong way round" in swapped["notes"][0]


def test_whatever_is_built_reads_back(js):
    assert js("""[1,2,3,4].every(fn => { const f = bits.modbusBuild({unit: 7, fn, address: 500, count: 9}), r = bits.modbusRead(bits.hexBytes(f.rtu)), t = bits.modbusRead(bits.hexBytes(f.tcp)), a = bits.modbusRead(f.ascii);
      return [r, t, a].every(x => x.good && x.type === 'request' && x.address === 500 && x.count === 9 && x.unit === 7); })""")


# ---------- Timing ----------

@pytest.mark.parametrize("clock,rate,over,ubrr,error", [
    # ATmega328P data sheet, the tables of UBRR settings for common crystals.
    (16e6, 9600, 16, 103, 0.2), (16e6, 115200, 16, 8, -3.5), (16e6, 115200, 8, 16, 2.1), (8e6, 9600, 16, 51, 0.2), (11.0592e6, 115200, 16, 5, 0.0), (20e6, 57600, 16, 21, -1.4), (1.8432e6, 9600, 16, 11, 0.0)])
def test_baud_error(js, clock, rate, over, ubrr, error):
    b = js("bits.baud(a[0], a[1], a[2])", clock, rate, over)
    assert b["register"] == ubrr and b["error"] == near(error, abs=0.06)


def test_serial_timing(js):
    # Modbus over Serial Line V1.02: 11 bits a character, 3.5 of them between frames, 1.75 ms fixed over 19200.
    u = js("bits.uart(9600, 8, true, 1, 8)")
    assert u["bits"] == 11 and u["char"] == near(11 / 9600) and u["gap35"] == near(4.01e-3, abs=1e-5)
    assert js("bits.uart(115200, 8, false, 1, 1)")["gap35"] == 1.75e-3
    assert js("bits.uart(115200, 8, false, 1, 1)")["perSecond"] == 11520


def test_can_timing(js):
    # The usual STM32 and MCP2515 settings: 80 MHz, 500 kbit/s, 87.5%; CiA 301 samples 1 Mbit/s at 75%.
    best = js("bits.canTiming(80e6, 500e3, 87.5)")[0]
    assert (best["brp"], best["seg1"], best["seg2"], best["sample"], best["error"]) == (10, 13, 2, 87.5, 0)
    assert js("bits.canTiming(16e6, 1e6, 75)")[0]["sample"] == 75 and js("bits.canSample(1e6)") == 75
    assert js("""[8e6,16e6,40e6,80e6].every(c => [125e3,250e3,500e3].every(r => bits.canTiming(c, r, 80).every(t => Math.abs(c / t.brp / (1 + t.seg1 + t.seg2) - t.rate) < 1e-6 && t.seg1 <= 16 && t.seg2 <= 8)))""")
    assert js("bits.canTiming(8e6, 83333, 87.5).length > 0")


def test_i2c_pullups(js):
    # NXP UM10204 7.1: Rp(min) = (VDD - 0.4) / 3 mA, Rp(max) = tr / (0.8473 Cb). 5 V: 1.53k. 200 pF at 400 kHz: 1.77k.
    p = js("bits.pullup(5, 200e-12, 'fast')")
    assert p["least"] == near(1533, abs=1) and p["most"] == near(1770, abs=1) and p["ok"]
    assert not js("bits.pullup(5, 1e-9, 'fast')")["ok"]


def test_rs485_bias(js):
    # TI SLYT324: 4.75 V, 250 mV, Z0 120 and 32 unit loads give RB 528, with 135 at the biased end and 120 at the other.
    g = 1 / 120 - 1 / (2 * 528)
    assert 1 / g == near(135.4, abs=0.2)
    assert js("bits.bias(4.75, 528, [120, a[0]], 32)", 1 / g)["idle"] == near(0.250, abs=0.001)
    up = js("bits.biasFor(5, 0.2, [120, 120], 32)")
    assert js("bits.bias(5, a[0], [120, 120], 32)", up)["idle"] == near(0.2)


def test_j1939(js):
    # SAE J1939-21's layout; the identifiers every truck sends: 0CF00400 engine speed, 18FEEE00 coolant, 18EAFF00 a request to all.
    r = js("bits.j1939(0x0CF00400)")
    assert (r["priority"], r["pgn"], r["source"], r["destination"]) == (3, 61444, 0, None)
    assert js("bits.j1939(0x18FEEE00)")["pgn"] == 65262
    q = js("bits.j1939(0x18EAFFF9)")
    assert (q["pgn"], q["destination"], q["source"]) == (59904, 255, 249)
    assert js("bits.j1939Id(6, 59904, 249, 0)") == 0x18EA00F9
    assert js("[0x0CF00400, 0x18FEEE00, 0x1CEC2100, 0x18FECA03].every(i => { const j = bits.j1939(i); return bits.j1939Id(j.priority, j.pgn, j.source, j.destination) === i; })")
