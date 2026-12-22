"""Radio and workshop sums, QR codes and test data against published figures. Each test names where the figure is from."""

import math

import pytest
from conftest import Wrong

near = pytest.approx


def test_levels(js):
    # Keysight's dBm table: 0 dBm is 1 mW and 223.6 mV RMS in 50 ohms, 106.99 dBuV; 30 dBm is 1 W.
    l = js("radio.level(0, 50)")
    assert l["w"] == near(1e-3) and l["rms"] == near(0.2236, abs=1e-4) and l["dbuv"] == near(106.99, abs=0.01) and l["pp"] == near(0.6325, abs=1e-4)
    assert js("radio.dbm(1)") == near(30) and js("radio.fromVolts(0.7746, 600)") == near(0, abs=0.001)


def test_waves_and_paths(js):
    # ITU-R P.525: loss = 32.4 + 20 log f(MHz) + 20 log d(km).
    assert js("radio.pathLoss(1000, 2.4e9)") == near(32.45 + 20 * math.log10(2400), abs=0.01)
    assert js("radio.wave(300e6, 1).full") == near(0.9993, abs=1e-4)
    assert js("radio.wave(433.92e6, 1).quarter") == near(0.1727, abs=1e-4)
    l = js("radio.link({metres: 1000, f: 2.4e9, tx: 20, gainTx: 2, gainRx: 2, sensitivity: -90})")
    assert js("radio.link({metres: a[0], f: 2.4e9, tx: 20, gainTx: 2, gainRx: 2, sensitivity: -90}).margin", l["range"]) == near(0, abs=1e-6)


def test_wifi_channels(js):
    # IEEE 802.11: 1 is 2412, 14 is 2484, 36 is 5180, 165 is 5825, 6 GHz 1 is 5955 and 233 is 7115.
    assert js("[['2.4',1],['2.4',14],['5',36],['5',165],['6',1],['6',233]].map(x => radio.wifi(x[0], x[1]) / 1e6)") == [2412, 2484, 5180, 5825, 5955, 7115]
    assert js("radio.wifiAt(2437e6)") == [{"band": "2.4", "channel": 6}]


@pytest.mark.parametrize("name,table", [
    # The makers' tables, dB per 100 ft: Times Microwave LMR sheets, Belden 8259, 8267, 83284, 1694A, Fairview RG174.
    ("LMR-400", {30: .7, 150: 1.5, 450: 2.7, 900: 3.9, 2000: 6.0, 5800: 10.8}), ("LMR-240", {50: 1.7, 150: 3.0, 450: 5.3, 900: 7.6, 2500: 12.9, 5800: 20.4}), ("LMR-195", {50: 2.5, 450: 7.8, 900: 11.1, 5800: 29.9}),
    ("LMR-200", {50: 2.3, 450: 7.0, 900: 9.9, 5800: 26.4}), ("LMR-600", {150: 1.0, 900: 2.5, 5800: 7.3}), ("RG-58", {100: 5.4, 400: 12.4, 1000: 22.8}), ("RG-213", {100: 1.9, 400: 4.1, 1000: 8.0, 4000: 21.5}),
    ("RG-174", {100: 8.4, 400: 19, 1000: 32}), ("RG-316", {100: 8.3, 400: 17.5, 1000: 29.0, 2400: 47.2}), ("RG-6", {100: 1.95, 360: 3.69, 1000: 6.3, 3000: 11.5})])
def test_coax_against_the_makers_tables(js, name, table):
    for mhz, db in table.items():
        assert js("radio.coax(a[0], a[1], 30.48).db", name, mhz * 1e6) == near(db, rel=0.065, abs=0.051), mhz


def test_vswr(js):
    v = js("radio.vswr(2)")
    assert v["back"] == near(11.11, abs=0.01) and v["loss"] == near(9.542, abs=0.001) and js("radio.vswr(1)")["loss"] == "Infinity"


# ---------- Workshop ----------

@pytest.mark.parametrize("kind,value,a,b,want", [
    # NIST SP 811, appendix B.8.
    ("length", 1, "in", "mm", 25.4), ("length", 1, "mi", "km", 1.609344), ("mass", 1, "lb", "kg", 0.45359237), ("force", 1, "lbf", "N", 4.4482216), ("pressure", 1, "psi", "kPa", 6.894757), ("pressure", 1, "atm", "psi", 14.69595),
    ("pressure", 1, "inHg", "kPa", 3.386389), ("torque", 1, "ft·lb", "Nm", 1.355818), ("torque", 1, "in·lb", "Nm", 0.1129848), ("torque", 1, "kgf·cm", "in·oz", 13.88739), ("temperature", 100, "°C", "°F", 212),
    ("temperature", -40, "°F", "°C", -40), ("temperature", 0, "K", "°C", -273.15), ("speed", 1, "mph", "km/h", 1.609344), ("speed", 1, "kn", "km/h", 1.852), ("flow", 1, "cfm", "L/min", 28.31685), ("flow", 1, "gpm", "L/min", 3.785412),
    ("energy", 1, "BTU", "J", 1055.056), ("energy", 1, "kWh", "J", 3.6e6), ("power", 1, "hp", "W", 745.6999), ("power", 1, "PS", "W", 735.4988), ("volume", 1, "gal", "L", 3.785412), ("volume", 1, "imp gal", "L", 4.54609), ("area", 1, "kcmil", "mm²", 0.5067075)])
def test_units(js, kind, value, a, b, want):
    assert js("shop.convert(a[0], a[1], a[2], a[3])", kind, value, a, b) == near(want, rel=1e-6)
    assert js("shop.convert(a[0], a[1], a[2], a[3])", kind, want, b, a) == near(value, rel=1e-6, abs=1e-6)


def test_absolute_zero(js):
    with pytest.raises(Wrong, match="absolute zero"):
        js("shop.convert('temperature', -300, '\\u00b0C', 'K')")


def test_threads(js):
    # ISO 2306 and ISO 273 for M6; the usual inch chart for 6-32 and 1/4-20.
    m6 = js("shop.thread('m6')")
    assert (m6["tap"], m6["fine"], m6["medium"], m6["spanner"], m6["key"]) == (5, 6.4, 6.6, 10, 5)
    assert js("shop.thread('6-32')")["tapName"] == "#36" and js("shop.thread('1/4-20')")["tapName"] == "#7" and js("shop.thread('m10x1.25')")["tap"] == 8.8
    assert js("shop.thread('m7')") is None
    # Every tapping drill leaves a thread a tap can cut and a screw can hold by, and every clearance hole clears.
    assert js("shop.METRIC.concat(shop.UNIFIED).filter(t => { const e = shop.engagement(t.d, t.pitch, t.tap); return e < 63 || e > 87; }).map(t => t.name)") == []
    assert js("shop.METRIC.every(t => t.d < t.fine && t.fine < t.medium && t.medium < t.coarse) && shop.UNIFIED.every(t => t.d < t.close && t.close < t.free)")


def test_drills(js):
    assert js("[shop.drill('#7'), shop.drill('F'), shop.drill('27/64'), shop.drill('1-1/64')]") == near([0.201, 0.257, 0.421875, 1.015625])
    assert js("shop.nearDrill(5)")["name"] == "#9" and js("shop.nearDrill(6.35)")["name"] in ("E", "1/4 in")
    # Number drills only get smaller, letters only larger, and the letters begin where the numbers end.
    assert js("shop.NUMBER.every((v, i, a) => !i || v < a[i - 1]) && shop.LETTER.every((v, i, a) => !i || v > a[i - 1]) && shop.LETTER[0] > shop.NUMBER[0]")


def test_bolts(js):
    # ISO 898-1: stress areas M8 36.6, M10 58.0, M12 84.3 mm2. T = K D F: M8 8.8 at 75% of proof and K 0.2 is 25.5 Nm.
    assert js("[[8, 1.25], [10, 1.5], [12, 1.75], [6, 1]].map(x => shop.stressArea(x[0], x[1]))") == near([36.6, 58.0, 84.3, 20.1], abs=0.05)
    assert js("shop.boltTorque(8, 1.25, '8.8', 0.2, 75)")["torque"] == near(25.5, abs=0.1)
    # The usual chart: 1/2-13 grade 5, dry, 75 to 76 ft lb. Its stress area is 0.1419 sq in.
    b = js("shop.boltTorque(12.7, 25.4 / 13, 'sae5', 0.2, 75, true)")
    assert b["torque"] / 1.355818 == near(75.5, abs=1.0) and b["area"] / 645.16 == near(0.1419, abs=2e-4)
    assert js("shop.boltTorque(20, 2.5, '8.8', 0.2, 75)")["proof"] == 600


def test_motion(js):
    # Prusa's calculator: 1.8 degree motor, 1/16, GT2, 20 teeth is 80; T8 with 8 mm lead is 400.
    assert js("shop.steps('belt', {full: 200, micro: 16, pitch: 2, teeth: 20})")["steps"] == 80
    assert js("shop.steps('screw', {full: 200, micro: 16, lead: 8})")["steps"] == 400
    assert js("shop.calibrate(93, 100, 95)") == near(97.895, abs=0.001)
    # Two equal pulleys: twice the centres and one turn of belt.
    b = js("shop.belt(2, 20, 20, 100)")
    assert b["length"] == near(240) and b["teeth"] == 120 and b["centre"] == near(100) and b["grip"] == near(10)
    with pytest.raises(Wrong, match="touch"):
        js("shop.belt(2, 60, 60, 30)")
    assert js("shop.spindle(100, 6, 2, 0.03)") == near({"rpm": 5305.2, "feed": 318.3}, abs=0.1)


def test_filament_coils_and_doses(js):
    # A kilo of 1.75 mm PLA is about 335 m (Prusa's and most makers' figure is 330 to 335).
    assert js("shop.filament(1.75, 1.24, 1000)")["metres"] == near(335.3, abs=0.1)
    # One flat layer: pi (D + d) for each turn.
    c = js("shop.coil(10, 20, 0.5, 40, 0.45)")
    assert c["perLayer"] == 40 and c["layers"] == 1 and c["metres"] == near(math.pi * 10.5 * 40 / 1000)
    assert js("shop.coil(10, 20, 0.5, 41, 0)")["layers"] == 2
    # BD 10 mL, 14.5 mm bore: 0.1651 mL for a mm.
    assert js("shop.syringe(14.5, 1, 1, 0.8, 3200)")["perMm"] == near(0.16513, abs=1e-5)


def test_sheet_and_wire_gauges(js):
    # Aluminium sheet and wire share Brown and Sharpe: 18 is 0.0403 in. Steel 18 is 0.0478, 20 SWG is 0.036.
    assert js("shop.awgInches(18)") == near(0.0403, abs=5e-5)
    sheet = {r[0]: r for r in js("shop.SHEET")}
    assert sheet[18][1:] == [0.0478, 0.0516, 0.05] and js("shop.SWG[20]") == 0.036


# ---------- QR codes and test data ----------

def test_qr_worked_examples(js):
    # ISO/IEC 18004 annex I ("01234567" at 1-M) and Thonky's "HELLO WORLD" at 1-Q.
    data = [0x10, 0x20, 0x0C, 0x56, 0x61, 0x80, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]
    assert bytes(js("qr.correction(a[0], 10)", data)).hex(" ").upper() == "A5 24 D4 C1 ED 36 C7 87 2C 55"
    words = js("qr.codewords('HELLO WORLD', 1, 'Q')")
    assert words == [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236]
    assert js("qr.correction(a[0], 13)", words) == [168, 72, 22, 82, 217, 54, 156, 0, 46, 15, 180, 122, 16]
    assert [f"{js('qr.formatBits(a[0], 0)', l):015b}" for l in "LMQH"] == ["111011111000100", "101010000010010", "011010101011111", "001011010001001"]
    assert js("qr.versionBits(7)") == 0x07C94


def test_qr_blocks_and_placement(js):
    total = [26, 44, 70, 100, 134, 172, 196, 242, 292, 346]
    assert js("Object.keys(qr.BLOCKS).every(l => qr.BLOCKS[l].every((b, i) => b.slice(1).reduce((t, g) => t + g[0] * (g[1] + b[0]), 0) === a[0][i]))", total)
    for text in ("https://example.com/a?b=c", "WIFI:T:WPA;S:Shop;P:secret;;", "é" * 60, "A" * 180):
        assert js("(m => JSON.stringify(qr.readBack(m).slice(0, a[1])) === JSON.stringify(qr.interleave(qr.codewords(a[0], m.version, m.level), m.version, m.level)))(qr.matrix(a[0], 'M'))", text, 9999), text[:20]
    with pytest.raises(Wrong, match="too long"):
        js("qr.matrix('x'.repeat(400), 'M')")


def test_wifi_code_escapes_its_marks(js):
    assert js("qr.wifi('Shop;1', 'p:w\"', 'WPA', true)") == 'WIFI:T:WPA;S:Shop\\;1;P:p\\:w\\";H:true;;'
    with pytest.raises(Wrong):
        js("qr.wifi('Shop', '', 'WPA')")


def test_prbs(js):
    # ITU-T O.150: a sequence of 2^n - 1 bits with one more one than zeros, that then repeats.
    for n in (7, 9, 15):
        p = js("qr.prbs(a[0], a[1])", n, 2 * (2 ** n - 1))
        half = 2 ** n - 1
        assert sum(p[:half]) == 2 ** (n - 1) and p[:half] == p[half:]
    assert js("qr.pattern('walk', 8)") == [1, 2, 4, 8, 16, 32, 64, 128] and js("qr.pattern('alternate', 3)") == [0x55, 0xAA, 0x55]
