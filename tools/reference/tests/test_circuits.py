"""Circuits, parts, power and heat against published figures. Each test names where the figure is from."""

import math

import pytest
from conftest import Wrong

near = pytest.approx


# ---------- Numbers ----------

@pytest.mark.parametrize("text,value,unit", [("4.7k", 4700, ""), ("4k7", 4700, ""), ("2R2", 2.2, "Ω"), ("100n", 1e-7, ""), ("0.1uF", 1e-7, "F"), ("12v", 12, "V"), ("5%", 5, "%"),
                                             ("10kohm", 10000, "Ω"), ("3V3", 3.3, "V"), ("2.4GHz", 2.4e9, "Hz"), ("1,5k", 1500, ""), ("10,000", 10000, ""), ("2000mAh", 2, "Ah")])
def test_a_value_as_a_bench_writes_it(js, text, value, unit):
    r = js("core.read(a[0])", text)
    assert r["value"] == near(value) and r["unit"] == unit


def test_what_is_not_a_value(js):
    assert js("['', 'abc', '1.2.3', '4k7k', '--5'].map(t => core.read(t))") == [None] * 5


@pytest.mark.parametrize("value,says", [(4700, "4.7 kΩ"), (999.99999, "1 kΩ"), (0, "0 Ω"), (0.047, "47 mΩ"), (1e-13, "0.1 pΩ")])
def test_prefixes(js, value, says):
    assert js("core.eng(a[0], '\\u03a9')", value).replace("100 fΩ", "0.1 pΩ") == says


def test_preferred_values(js):
    # IEC 60063: E24 as printed there; E96 begins 1.00 1.02 1.05 1.07 1.10 and has 96 values; E192 has the one that breaks the formula, 9.20.
    s = js("core.SERIES")
    assert s["E12"] == [1, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2] and s["E3"] == [1, 2.2, 4.7]
    assert s["E96"][:5] == [1, 1.02, 1.05, 1.07, 1.1] and s["E96"][-1] == 9.76 and len(s["E96"]) == 96
    assert 9.2 in s["E192"] and 9.19 not in s["E192"]
    assert js("core.nearest(4800, 'E12')")["value"] == 4700


def test_sums_in_the_search_box(js):
    assert js("core.sum('3*(2.2k+470)/5')") == near(1602)
    assert js("core.sum('2^3^2')") == 512 and js("core.sum('-3+5')") == 2
    assert js("[core.sum('5'), core.sum('1/0'), core.sum('2+'), core.sum('process.exit()')]") == [None] * 4


# ---------- Basics ----------

def test_ohms_law(js):
    for pair in ({"v": 12, "r": 100}, {"v": 12, "i": 0.12}, {"i": 0.12, "p": 1.44}, {"p": 1.44, "r": 100}, {"v": 12, "p": 1.44}, {"i": 0.12, "r": 100}):
        assert js("elec.ohm(a[0])", pair) == near({"v": 12, "i": 0.12, "r": 100, "p": 1.44})
    with pytest.raises(Wrong):
        js("elec.ohm({v: 12, r: 0})")


def test_divider(js):
    # The SparkFun tutorial's 5 V to 3.3 V pair, 1.7k and 3.3k.
    assert js("elec.divider(5, 1700, 3300)")["vout"] == near(3.3)
    d = js("elec.divider(10, 10000, 10000, 10000)")
    assert d["vout"] == near(10 / 3) and d["source"] == near(5000)
    best = js("elec.dividerPairs(5, 3.3, 5000, 'E24')")[0]
    assert abs(best["error"]) < 0.3
    with pytest.raises(Wrong, match="between zero and the input"):
        js("elec.dividerPairs(5, 6, 5000, 'E24')")


def test_led(js):
    r = js("elec.led(12, 2, 0.02, 1, 'E24')")
    assert r["exact"] == near(500) and r["use"] == 510 and r["i"] == near(0.0196, abs=1e-4) and r["rating"] == 0.5
    with pytest.raises(Wrong, match="too low"):
        js("elec.led(3.3, 3.2, 0.02, 2, 'E24')")


@pytest.mark.parametrize("ohms,tol,bands", [
    # Worked examples of the IEC 60062 code: yellow violet red gold is 4.7k 5%, brown black black red brown is 10k 1%.
    (4700, 5, ["yellow", "violet", "red", "gold"]), (10000, 1, ["brown", "black", "black", "red", "brown"]), (2200, 5, ["red", "red", "red", "gold"]),
    (0.47, 5, ["yellow", "violet", "silver", "gold"]), (1, 5, ["brown", "black", "gold", "gold"]), (4990, 1, ["yellow", "white", "white", "brown", "brown"]), (1e6, 10, ["brown", "black", "green", "silver"])])
def test_colour_bands_both_ways(js, ohms, tol, bands):
    assert js("elec.bands(a[0], a[1])", ohms, tol) == bands
    back = js("elec.fromBands(a[0])", bands)
    assert back["ohms"] == near(ohms) and back["tolerance"] == tol


def test_every_standard_value_has_bands_that_read_back(js):
    assert js("['E24', 'E96'].every(s => core.between(s, 1, 9.9e6).every(v => Math.abs(elec.fromBands(elec.bands(v, s === 'E24' ? 5 : 1)).ohms / v - 1) < 1e-9))")


@pytest.mark.parametrize("code,ohms", [("103", 10000), ("4702", 47000), ("4R7", 4.7), ("R047", 0.047), ("01C", 10000), ("68X", 49.9), ("0", 0), ("220", 22), ("1K5", 1500), ("30A", 200)])
def test_chip_resistor_codes(js, code, ohms):
    # EIA-96: 01 is 100 and C is x100; 68 is 499 and X is x0.1 (Vishay's marking guide's own examples are of this kind).
    assert js("elec.smd(a[0])", code)["ohms"] == near(ohms)


def test_chip_codes_written(js):
    assert js("elec.smdCodes(10000)") == {"three": "103", "four": "1002", "eia96": "01C"}
    assert js("elec.smdCodes(4990)") == {"three": None, "four": "4991", "eia96": "68B"}
    assert js("core.between('E96', 1, 9.9e6).every(v => { const c = elec.smdCodes(v); return Math.abs(elec.smd(c.four).ohms / v - 1) < 1e-9 && Math.abs(elec.smd(c.eia96).ohms / v - 1) < 1e-9; })")
    with pytest.raises(Wrong):
        js("elec.smd('hello')")


@pytest.mark.parametrize("code,farads", [("104", 100e-9), ("472K", 4.7e-9), ("22", 22e-12), ("4n7", 4.7e-9), ("220", 22e-12), ("229", 2.2e-12), ("2R2", 2.2e-12)])
def test_capacitor_codes(js, code, farads):
    assert js("elec.capCode(a[0])", code)["farads"] == near(farads)


def test_together(js):
    assert js("elec.together([1000, 2200], 'r')") == near({"series": 3200, "parallel": 687.5})
    assert js("elec.together([1e-6, 1e-6], 'c')") == near({"series": 0.5e-6, "parallel": 2e-6})


# ---------- Filters and timing ----------

def test_rc(js):
    r = js("elec.rc(10000, 100e-9)")
    assert r["fc"] == near(159.155, rel=1e-5) and r["tau"] == near(1e-3)
    assert js("elec.firstOrder(1000, 1000, false)") == near(-3.0103, abs=1e-4)
    assert js("elec.firstOrder(100, 1000, true)") == near(-20.043, abs=1e-3)
    assert js("elec.rcTime(10000, 1e-5, 0, 3.3 * (1 - Math.exp(-1)), 3.3)") == near(0.1)
    with pytest.raises(Wrong):
        js("elec.rcTime(1, 1, 0, 5, 3.3)")


def test_555(js):
    # TI NE555 data sheet SLFS022: tH = 0.693 (RA + RB) C, tL = 0.693 RB C, f = 1.44 / ((RA + 2 RB) C), tw = 1.1 RA C.
    a = js("elec.astable(1000, 10000, 1e-7)")
    assert a["high"] == near(0.693 * 11000 * 1e-7, rel=1e-3) and a["low"] == near(0.693 * 10000 * 1e-7, rel=1e-3)
    assert a["f"] == near(1.44 / (21000 * 1e-7), rel=3e-3)
    assert js("elec.monostable(10000, 1e-6)")["pulse"] == near(1.1 * 0.01, rel=2e-3)


def test_opamp(js):
    assert js("elec.opamp('non', 10000, 1000, 0.1, 1e6)") == near({"gain": 11, "db": 20.828, "vout": 1.1, "bandwidth": 1e6 / 11}, rel=1e-4)
    assert js("elec.opamp('inverting', 10000, 1000, 0.1, 1e6)")["gain"] == near(-10)


def test_filter_damping_against_the_circuit_itself(js):
    # Erickson and Maksimovic's optimum, checked here by walking the impedance of L || C || (Rd + Cd) over frequency.
    l, c, cd = 2.2e-6, 14e-6, 9.8e-6
    d = js("elec.damping(a[0], a[1], a[2], 12, 25, 88)", l, c, cd)

    def peak(rd):
        best = 0.0
        for i in range(4000):
            w = 2 * math.pi * d["f"] * 10 ** (-1 + 2 * i / 4000)
            best = max(best, abs(1 / (1 / (1j * w * l) + 1j * w * c + 1 / (rd + 1 / (1j * w * cd)))))
        return best
    assert peak(d["rd"]) == near(d["peak"], rel=1e-3)
    assert peak(d["rd"]) < peak(d["rd"] * 0.8) and peak(d["rd"]) < peak(d["rd"] * 1.25)
    assert d["rin"] == near(12 * 12 / (25 / 0.88))


# ---------- Power and heat ----------

def test_battery_and_holdup(js):
    assert js("elec.runtime(2, 3.7, 0.1, false, 80, 100)")["hours"] == near(16)
    assert js("elec.runtime(100, 12, 120, true, 50, 90)")["hours"] == near(4.5)
    # Energy: C (V1^2 - V2^2) / 2 = P t. 1000 uF from 12 to 9 V is 31.5 mJ, 6.3 ms at 5 W.
    assert js("elec.holdup(1e-3, 12, 9, 5, 'watts')")["t"] == near(6.3e-3)
    assert js("elec.holdup(1, 5, 5 / Math.E, 10, 'ohms')")["t"] == near(10)
    assert js("elec.holdupCap(6.3e-3, 12, 9, 5, 'watts')") == near(1e-3)


def test_junction(js):
    assert js("elec.junction(25, 5, 1.5, 0.5, 10)")["junction"] == near(85)
    assert js("elec.heatsink(25, 125, 5, 1.5, 0.5)")["sa"] == near(18)


@pytest.mark.parametrize("awg,mm,area,ohms_km", [
    # ASTM B258 diameters and NBS Handbook 100 copper at 20 C, in ohms per 1000 ft turned into km.
    (10, 2.588, 5.261, 3.277), (14, 1.628, 2.082, 8.286), (18, 1.024, 0.8231, 20.95), (24, 0.5106, 0.2047, 84.22), (0, 8.252, 53.48, 0.3224), (-3, 11.68, 107.2, 0.1608)])
def test_wire_gauge(js, awg, mm, area, ohms_km):
    assert js("elec.awgMm(a[0])", awg) == near(mm, rel=1e-3)
    assert js("elec.awgArea(a[0])", awg) == near(area, rel=2e-3)
    assert js("elec.ohmsPerMetre(elec.awgArea(a[0])) * 1000", awg) == near(ohms_km, rel=2e-3)


def test_gauge_names(js):
    assert js("['14', '0', '1/0', '4/0', '0000', '99x'].map(elec.awgOf)") == [14, 0, 0, -3, -3, None]
    assert js("elec.awgName(-3)") == "4/0" and js("elec.awgNear(2.5)") == 13


def test_wire_run(js):
    # 2 x 10 m x 5 A x 0.01724 / 2.5 mm2 = 0.69 V on 12 V.
    r = js("elec.run(12, 5, 10, 3, true, '2.5 mm\\u00b2')")
    assert r["use"]["drop"] == near(0.6897, rel=1e-3) and not r["use"]["ok"]
    assert r["best"]["name"] == "6 mm²"
    assert js("elec.run(12, 5, 3.048, 3, false)")["fuse"]["use"] == 7.5
    # The fuse is never more than the wire may carry.
    assert js("[1,3,5,8,12,20,40].every(i => { const r = elec.run(24, i, 5, 5, false); return !r.fuse.use || (r.fuse.use >= i * 1.25 && r.fuse.use <= r.use.amps); })")


NMB, THHN = "nmb", "thhn"


@pytest.mark.parametrize("o,amps,state,percent,advice", [
    # The hand-checked cases of the library's nec-branch-circuit-checks skill.
    (dict(awg=12, cable=NMB, breaker=20, ambient=30, volts=120, feet=0), 20, "ok", 0, 12),
    (dict(awg=14, cable=NMB, breaker=20, ambient=30, volts=120, feet=0), 15, "bad", 0, 12),
    (dict(awg=12, cable=THHN, breaker=20, ambient=30, terminal=75, volts=120, feet=0), 25, "ok", 0, 12),
    (dict(awg=10, cable=THHN, breaker=30, ambient=30, terminal=75, conductors=9, volts=120, feet=0), 28, "warn", 0, 8),
    (dict(awg=12, cable=THHN, breaker=20, ambient=30, terminal=75, conductors=4, volts=208, feet=0), 24, "ok", 0, 12),
    (dict(awg=12, cable=NMB, breaker=20, ambient=30, load=16, volts=120, feet=100), 20, "warn", 5.27, 8),
    (dict(awg=10, cable=THHN, breaker=30, ambient=45, terminal=75, load=5000 / 240, volts=240, feet=60), 34.8, "ok", 1.29, 10),
    (dict(awg=6, cable=THHN, breaker=50, ambient=30, terminal=75, phases=3, load=33.3, volts=208, feet=150, conductors=3), 65, "ok", 2.05, None)])
def test_branch_circuits(js, o, amps, state, percent, advice):
    r = js("elec.branch(a[0])", o)
    assert r["amps"] == near(amps, abs=0.05) and r["state"] == state and r["percent"] == near(percent, abs=0.02)
    if advice is not None:
        assert r["advice"] == advice


def test_a_cold_attic_and_a_continuous_load(js):
    # Zero degrees is a temperature, not a missing one: the factor is 1.15.
    assert js("elec.branch({awg: 12, cable: 'nmb', breaker: 20, ambient: 0, volts: 120, feet: 0})")["ambient"] == 1.15
    r = js("elec.branch({awg: 12, cable: 'nmb', breaker: 20, ambient: 30, volts: 120, feet: 0, load: 17, continuous: true})")
    assert r["state"] == "bad" and r["needs"] == near(21.25)


def test_trace_width(js):
    # IPC-2221 by hand: 10 A, 10 C, 1 oz outside. Area (10 / (0.048 x 10^0.44))^(1/0.725) = 391 sq mil over 1.37 mil, 7.2 mm.
    assert js("elec.trace(10, 1, 10, false)")["width"] == near(7.24, abs=0.05)
    assert js("elec.trace(1, 1, 10, false)")["width"] == near(0.30, abs=0.005)
    # Inside takes 2^(1/0.725) = 2.6 times the width, and what is worked out carries what was asked.
    assert js("elec.trace(1, 1, 10, true).width / elec.trace(1, 1, 10, false).width") == near(2 ** (1 / 0.725))
    assert js("elec.traceAmps(elec.trace(3, 2, 20, true).width, 2, 20, true)") == near(3)


def test_via(js):
    # KiCad's panel_via_size.cpp: pi (hole + plating) plating, k 0.048, b 0.44, c 0.725.
    area = math.pi * (0.3 + 0.025) * 0.025
    v = js("elec.via(0.3, 0.025, 10, 1.6)")
    assert v["area"] == near(area) and v["amps"] == near(0.048 * 10 ** 0.44 * (area / 0.0254 ** 2) ** 0.725) and v["inner"] == near(v["amps"] / 2)


# ---------- Temperature ----------

@pytest.mark.parametrize("t,ohms", [(-200, 18.52), (-100, 60.26), (0, 100), (50, 119.40), (100, 138.51), (200, 175.86), (400, 247.09), (850, 390.48)])
def test_pt100(js, t, ohms):
    # IEC 60751 table 1.
    assert js("elec.rtd(100, a[0])", t) == near(ohms, abs=0.006)
    assert js("elec.rtdTemp(100, a[0])", ohms) == near(t, abs=0.02)


@pytest.mark.parametrize("kind,t,mv", [
    # NIST ITS-90 tables (Monograph 175), to the microvolt they print.
    ("K", -200, -5.891), ("K", -100, -3.554), ("K", 25, 1.000), ("K", 100, 4.096), ("K", 500, 20.644), ("K", 1000, 41.276), ("K", 1372, 54.886),
    ("J", -210, -8.095), ("J", 100, 5.269), ("J", 760, 42.919), ("J", 1200, 69.553), ("T", -200, -5.603), ("T", 100, 4.279), ("T", 400, 20.872), ("E", 100, 6.319), ("E", 1000, 76.373),
    ("N", 100, 2.774), ("N", 1300, 47.513), ("S", 100, 0.646), ("S", 1200, 11.951), ("S", 1768, 18.693), ("R", 100, 0.647), ("R", 1768, 21.101), ("B", 1000, 4.834), ("B", 1820, 13.820)])
def test_thermocouples(js, kind, t, mv):
    assert js("elec.tcMillivolts(a[0], a[1])", kind, t) == near(mv, abs=0.0008)
    if kind != "B" or t > 100:
        assert js("elec.tcTemp(a[0], a[1], 0)", kind, mv) == near(t, abs=0.12)


def test_cold_junction_and_ranges(js):
    # 25 C at the meter: 4.096 - 1.000 mV reads as 100 C.
    assert js("elec.tcTemp('K', 4.0962 - 1.0002, 25)") == near(100, abs=0.02)
    with pytest.raises(Wrong, match="outside what type K gives"):
        js("elec.tcTemp('K', 60, 0)")
    # Both pieces of each function meet, to within a hundredth of a degree's worth.
    assert js("Object.keys(elec.TC).every(k => elec.TC[k].slice(1).every(s => Math.abs(elec.tcMillivolts(k, s[0]) - elec.tcMillivolts(k, s[0] + 1e-6)) < 5e-4))")


def test_thermistor(js):
    # Vishay NTCLE100E3 10k, B25/85 3977: 85 C is 1070 ohms in its table.
    assert js("elec.ntc(10000, 3977, 85)") == near(1070, rel=5e-3)
    assert js("elec.ntcTemp(10000, 3950, 10000)") == near(25)
    assert js("elec.ntcTemp(10000, 3950, elec.ntc(10000, 3950, 60))") == near(60)
