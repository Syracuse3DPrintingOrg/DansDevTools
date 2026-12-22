"""Bytes into values and words: the parts that can be wrong without anybody noticing."""

import random
import re

import pytest

from vehicle import advice, codes, dbc, health, obd, report, traffic, uds, vin
from vehicle.frames import Frame

# PIDs ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key, data, value", [
    ("04", "ff", 100), ("05", "00", -40), ("05", "82", 90), ("06", "80", 0), ("06", "00", -100), ("07", "96", 17.1875), ("0A", "64", 300), ("0B", "65", 101), ("0C", "1af8", 1726), ("0D", "ff", 255),
    ("0E", "80", 0), ("10", "0154", 3.4), ("11", "80", 50.1961), ("14v", "5aff", 0.45), ("14t", "5aff", None), ("14t", "5a80", 0), ("22", "0064", 7.9), ("23", "0064", 1000), ("24l", "80000000", 1.0),
    ("24v", "00002000", 1.0), ("32", "fffc", -1), ("34i", "80008000", 0), ("3C", "1194", 410), ("42", "3714", 14.1), ("43", "00ff", 100), ("44", "8000", 1.0), ("5D", "6900", 0), ("5E", "0014", 1), ("61", "7d", 0),
    ("67a", "018200", 90), ("67b", "018200", None), ("78b", "0200001194000000 00", 410), ("A6", "0015dd2a", 143287.4), ("B2", "fe", 99.6078), ("51", "04", "Diesel"), ("03", "0200", "Closed loop"),
])
def test_scaling(key, data, value):
    got = obd.value(key, bytes.fromhex(data))
    assert got == value if value is None or isinstance(value, str) else got == pytest.approx(value, abs=1e-3)


def test_every_value_survives_any_bytes():
    rng = random.Random(1)
    for key, p in obd.PIDS.items():
        assert obd.value(key, b"") is None and obd.SIZES[p.id] == p.size
        for _ in range(20):
            v = obd.value(key, rng.randbytes(p.size))
            assert v is None or "nan" not in obd.show(key, v, True) + obd.show(key, v, False)


def test_which_ones_a_car_has():
    # The example of the Wikipedia article: BE 1F A8 13.
    assert obd.supported(0, bytes.fromhex("be1fa813")) == {0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x13, 0x15, 0x1C, 0x1F, 0x20}


def test_several_in_one_answer():
    # The ELM327 data sheet's example, page 47: load, coolant, manifold pressure and speed.
    got = obd.split(bytes.fromhex("41043f05440b210c17b8"), [4, 5, 0x0B, 0x0C])
    assert got == {4: b"\x3f", 5: b"\x44", 0x0B: b"\x21", 0x0C: b"\x17\xb8"}
    assert obd.split(bytes.fromhex("41043f05440b210c17b8000000"), [4, 5, 0x0B, 0x0C]) == got       # filling counted in
    assert obd.split(bytes.fromhex("41043f99"), [4, 0x99]) is None and obd.split(b"\x41\x0c\x17", [0x0C]) is None
    assert obd.split(bytes.fromhex("420c001af80500 82".replace(" ", "")), [0x0C, 5], 2) == {0x0C: b"\x1a\xf8", 5: b"\x82"}


@pytest.mark.parametrize("raw, code", [("0143", "P0143"), ("0196", "P0196"), ("0a80", "P0A80"), ("4035", "C0035"), ("9342", "B1342"), ("c121", "U0121"), ("2187", "P2187"), ("ffff", "U3FFF")])
def test_code_bytes(raw, code):
    a, b = bytes.fromhex(raw)
    assert obd.dtc(a, b) == code


def test_a_list_with_and_without_its_count():
    assert obd.codes(bytes.fromhex("43020171 0442".replace(" ", ""))) == ["P0171", "P0442"]
    assert obd.codes(bytes.fromhex("4301710442")) == ["P0171", "P0442"]
    assert obd.codes(b"\x43\x00") == [] and obd.codes(b"\x43") == [] and obd.codes(bytes.fromhex("43000000000000")) == []


def test_readiness_bits():
    m = obd.monitors(bytes.fromhex("8207e505"))
    assert m["light"] and m["count"] == 2 and not m["diesel"]
    assert m["tests"] == {"misfire": True, "fuel": True, "parts": True, "catalyst": False, "evap": False, "o2": True, "heater": True, "egr": True}
    d = obd.monitors(bytes.fromhex("000fcb03"))
    assert d["diesel"] and d["tests"] == {"misfire": True, "fuel": True, "parts": True, "nmhc": False, "nox": False, "boost": True, "dpf": True, "egr": True}


def test_misfires_and_other_results():
    rows = obd.results(bytes.fromhex("46a20b24003d0000ffffa20c2400540000ffff"))
    assert obd.misfires(rows) == {1: {"lately": 61, "now": 84}} and all(r["pass"] for r in rows)
    signed = obd.results(bytes.fromhex("4631819bff9cff000010"))[0]
    assert signed["value"] == -100 and signed["min"] == -256 and signed["max"] == 16 and signed["pass"]
    assert obd.results(bytes.fromhex("4621802000000000 0000".replace(" ", "")))[0]["ran"] is False


# Control units ---------------------------------------------------------------------------------------

def test_codes_of_a_unit_and_their_status():
    got = uds.codes(bytes.fromhex("5902ff" "40351308" "c1210009" "017100af" "50016450" "00000000" "0420"))
    assert [(c["code"], c["ftb"], c["state"]) for c in got] == [("C0035", 0x13, "stored"), ("U0121", 0, "now"), ("P0171", 0, "now")]
    assert "not confirmed" not in got[2]["words"] and "warning light" in got[2]["words"]


def test_a_code_that_was_never_tested_is_not_a_fault():
    assert uds.codes(bytes.fromhex("5902ff500164500a801250")) == []


def test_identification_as_people_read_it():
    assert uds.readable(b"DEMO-2C219-AE\0\0\0") == "DEMO-2C219-AE" and uds.readable(b"\x01\x02\x03") == "01 02 03" and uds.readable(b"\xff\xff") == ""


def test_unit_names_go_by_the_make():
    assert uds.unit_name("760", "Lincoln") == "Brakes (ABS)" and uds.unit_name("760", "Toyota", "SKID") == "SKID" and uds.unit_name("7E0") == "Engine"


# Codes in words ---------------------------------------------------------------------------------------

def test_advice_agrees_with_the_standards_own_names():
    """The bank, the cylinder and the sensor a code speaks of, against the names in the table."""
    for code in advice.BY_CODE:
        name = codes.row(code)
        assert name, f"{code} is not in the standard"
        says = advice.find(code)["says"]
        if re.search(r"\bbank [12]\b", says) and re.search(r"Bank [12]\b", name[0]):
            assert re.search(r"bank (\d)", says)[1] == re.search(r"Bank (\d)", name[0])[1], f"{code}: {name[0]} / {says}"
        cylinder = re.search(r"Cylinder (\d+) Misfire", name[0])
        if cylinder:
            assert f"ylinder {cylinder[1]} " in says
        if "Sensor 1" in name[0] and "O2" in name[0]:
            assert "after the catalytic" not in says, code
        if re.search(r"O2 .*Sensor [23]", name[0]):
            assert "before the catalytic" not in says and "front" not in says, code
        assert not [x for x in (says, *advice.find(code)["why"], *advice.find(code)["check"]) if "{" in x]


def test_what_the_urgent_ones_say():
    stops = {c for c in advice.BY_CODE if advice.find(c)["urgency"] == "stop"}
    assert stops == {"P0217", "P0524", "P0218", "P0AA6"}
    assert codes.explain("P0442")["urgency"] == "later" and codes.explain("P0301")["urgency"] == "soon"


def test_a_makers_own_code_is_not_guessed_at():
    for code in ("P1693", "P3001", "B1342", "C1201", "U1000"):
        got = codes.explain(code, None, "Ford")
        assert got["own"] and "Ford" in got["name"] and not got["why"]
    assert not codes.explain("P2187")["own"] and not codes.explain("P3400")["own"]


def test_every_generic_code_has_a_name_and_something_to_say():
    rng = random.Random(2)
    for code in rng.sample(sorted(codes._index()), 400):
        got = codes.explain(code)
        assert got["name"] and got["says"] and got["check"] and got["urgency"] in codes.URGENCY


# Is it healthy? ----------------------------------------------------------------------------------------

READY = dict.fromkeys(("misfire", "fuel", "parts", "catalyst", "evap", "o2", "heater", "egr"), True)


def scan(stored=(), pending=(), permanent=(), light=False, count=None, values=None, unread=False, **tests):
    return {"t": 1.0, "monitors": {"light": light, "count": len(stored) if count is None else count, "diesel": False, "tests": {**READY, **tests}, "by": {"7E0": {}}}, "stored": {"7E0": list(stored)}, "pending": {"7E0": list(pending)},
            "permanent": {"7E0": list(permanent)}, "frames": [], "values": values or {"30": 60, "31": 3000}, "unread": unread}


def answer(s):
    rows = health.merge(s, "")
    return health.verdict(s, rows, True)


@pytest.mark.parametrize("s, word, tone", [
    (scan(), "Yes", "ok"), (scan(["P0442"], light=True), "Mostly", "warn"), (scan(["P0442", "P0171"], light=True), "No: get it", "warn"), (scan(["P0171", "P0524"], light=True), "No: stop now", "bad"),
    (scan(pending=["P0302"]), "Probably", "warn"), (scan(pending=["P0217"]), "No: stop now", "bad"), (scan(permanent=["P0420"]), "Yes", "ok"), (scan(light=True), "Not sure", "warn"),
    (scan(values={"30": 1, "31": 12}), "Too early", "warn"), (scan(values={"05": 121, "30": 60}), "No: stop now", "bad"),
    (scan(unread=True), "Not sure", "warn"), (scan(count=2), "Not sure", "warn"),        # silence is not health
])
def test_the_one_answer(s, word, tone):
    v = answer(s)
    assert v["answer"].startswith(word) and v["tone"] == tone


@pytest.mark.parametrize("year, light, unready, tone, words", [
    (2014, False, (), "ok", "would pass"), (2014, False, ("evap",), "warn", "most states"), (2014, False, ("catalyst",), "warn", "California"), (2014, False, ("catalyst", "evap"), "bad", "would not pass"),
    (1999, False, ("catalyst", "evap"), "warn", "most states"), (2014, True, (), "bad", "light is on"), (None, False, ("catalyst", "evap"), "bad", "would not pass"),
])
def test_inspection(year, light, unready, tone, words):
    got = health.readiness({"light": light, "tests": {**READY, **dict.fromkeys(unready, False)}}, year)
    assert got["tone"] == tone and words in got["says"] and bool(got["drive"]) == bool(unready)


def test_a_freeze_frame_as_a_sentence():
    says = health.frame_words({"code": "P0171", "values": {"05": 90, "0C": 748.0, "0D": 0, "04": 27.0, "06": 6.25, "07": 17.97}}, True)
    assert says == "When P0171 was stored, the engine was warm (194 °F), standing still at 748 rpm, under light load and adding 24 % fuel because it ran lean."


@pytest.mark.parametrize("view, live, tone, words", [
    ("trims", {"05": 90, "0C": 720, "07": 17, "06": 5}, "bad", "Lean"), ("trims", {"05": 90, "0C": 720, "07": 3, "06": -2}, "ok", "Normal"), ("trims", {"05": 90, "0C": 720, "07": 12, "06": 0, "09": 14, "08": 1}, "warn", "both banks"),
    ("trims", {"05": 90, "0C": 720, "07": 1, "06": 0, "09": -15, "08": 0}, "warn", "Rich on bank 2"), ("trims", {"0C": 0, "07": 20}, "", "Start the engine"), ("trims", {"05": 20, "0C": 1100, "07": 20}, "", "warming up"),
    ("charging", {"42": 14.1, "0C": 700}, "ok", "Charging"), ("charging", {"42": 12.2, "0C": 700}, "bad", "Not charging"), ("charging", {"42": 12.6, "0C": 0}, "ok", "well charged"), ("charging", {"42": 11.6, "0C": 0}, "warn", "nearly empty"), ("charging", {"42": 15.6, "0C": 700}, "bad", "Too high"),
    ("temps", {"05": 121, "0C": 700}, "bad", "Too hot"), ("temps", {"05": 90, "0C": 700}, "ok", "Normal"),
])
def test_ready_views(view, live, tone, words):
    got = health.view_says(view, live, True)
    assert got[0] == tone and words in got[1]


def test_misfires_by_cylinder():
    assert "Cylinder 2" in health.view_says("misfires", {}, True, {0: {"now": 87}, 1: {"now": 1}, 2: {"now": 84}})[1]
    assert "spread" in health.view_says("misfires", {}, True, {1: {"now": 50}, 2: {"now": 60}, 3: {"now": 40}})[1]
    assert health.view_says("misfires", {}, True, {1: {"now": 1}, 2: {"now": 0}})[0] == "ok"


# VIN ---------------------------------------------------------------------------------------------------

def test_check_digit():
    assert vin.check("11111111111111111") and vin.check("1M8GDM9AXKP042788") and not vin.check("1M8GDM9A1KP042788")


@pytest.mark.parametrize("number, year", [("1FAXX0X0XER000001", 2014), ("1FAXXX0X8ER000001", 1984), ("1FAXX0A08ER000001", 2014), ("1FAXX0008AR000001", 2010), ("1FAXX0008YR000001", 2000), ("1FAXX00089R000001", 2009), ("1FAXX0X089R000001", 2009), ("WVWZZZ1KZ8W000001", 2008)])
def test_model_year_by_position_seven(number, year):
    # A digit there is 1980 to 2009, except that nothing before the diagnostic socket is believed.
    want = 2014 if year == 1984 else year
    assert vin.year(number, now=2026) == want


def test_the_table_of_makers_and_plants():
    for wmi, make in (("1FA", "Ford"), ("1HG", "Honda"), ("4T1", "Toyota"), ("5YJ", "Tesla"), ("WBA", "BMW"), ("KMH", "Hyundai"), ("3VW", "Volkswagen")):
        assert vin.decode(wmi + "XX0X0X" + "GA000001")["make"].lower() == make.lower()
    assert "Fremont" in vin.decode("5YJXX0X0XJF000001")["plant"]
    # The letter R alone also fits a plant in California, and no car that begins with a 3 was built there.
    assert "California" not in vin.decode("3FAXX0X0XER000001")["plant"]


def test_plants_change_hands():
    assert vin.plant("R2008=Old Town|R2016=New Town|A2008=Elsewhere", "R", 2012) == "Old Town" and vin.plant("R2008=Old Town|R2016=New Town", "R", 2020) == "New Town" and vin.plant("", "R", 2020) == ""


def test_only_the_shared_part_goes_out():
    asked = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, n):
            return b'{"Results": [{"Model": "Example", "DisplacementL": "2.0", "EngineCylinders": "4", "Trim": "Not Applicable", "PlantCity": "HERMOSILLO"}]}'

    def opener(request, timeout):
        asked.append(request.full_url)
        return Reply()
    got = vin.online("1FAXX0X0XER123456", opener)
    assert asked == [vin.VPIC + "1FAXX0X0*ER?format=json"] and "123456" not in asked[0]
    assert got["model"] == "Example" and ["Engine", "2.0 L 4 cylinders"] in got["rows"] and not [r for r in got["rows"] if r[0] == "Trim"]

    def broken(request, timeout):
        raise OSError("no route")
    with pytest.raises(ValueError, match="has the internet"):
        vin.online("1FAXX0X0XER123456", broken)


# DBC, and finding a signal --------------------------------------------------------------------------------

@pytest.mark.parametrize("line, data, value", [
    # What cantools says of the same bytes.
    ("7|16@0+ (0.25,0)", "0bb8000000000000", 750.0), ("0|12@1- (1,0)", "ff0f000000000000", -1), ("12|10@0- (0.5,-10)", "0012340000000000", -231.0), ("20|13@1+ (0.1,-40)", "00001055aa000000", 96.1),
    ("51|12@0+ (1,0)", "0000000000000a5c", 2652), ("39|24@0- (0.01,0)", "00000000fedcba00", -745.66), ("0|32@1- (1,0)", "ffffffff00000000", -1),
])
def test_signals(line, data, value):
    text = f'BO_ 291 Demo: 8 X\n SG_ One : {line} [0|0] "u" X\n'
    assert dbc.parse(text)[(291, False)].decode(bytes.fromhex(data))[0]["value"] == pytest.approx(value)


def test_a_dbc_with_a_multiplexer_floats_and_29_bits():
    text = ('BO_ 2566834709 Far: 8 X\n SG_ Pick M : 0|8@1+ (1,0) [0|0] "" X\n SG_ A m0 : 8|8@1+ (1,0) [0|0] "" X\n SG_ B m1 : 8|8@1+ (1,0) [0|0] "" X\n SG_ F : 32|32@1- (1,0) [0|0] "" X\n'
            'SIG_VALTYPE_ 2566834709 F : 1;\nVAL_ 2566834709 B 7 "Seven" ;\nBO_ 3221225472 VECTOR__INDEPENDENT_SIG_MSG: 0 X\n SG_ Lost : 0|8@1+ (1,0) [0|0] "" X\n')
    m = dbc.parse(text)
    assert list(m) == [(2566834709 & 0x1FFFFFFF, True)]          # and not the message that holds signals nobody sends
    got = {s["name"]: s["value"] for s in next(iter(m.values())).decode(bytes.fromhex("0107000000004841"))}
    assert got == {"Pick": 1, "B": "Seven", "F": 12.5}


def test_a_file_that_is_not_a_dbc():
    for text in ("", "hello", "BO_ nonsense", "BO_ 1 A: 8 X\n SG_ broken"):
        if text.startswith("BO_ 1"):
            assert dbc.parse(text)[(1, False)].signals == []
        else:
            with pytest.raises(dbc.DbcError):
                dbc.parse(text)


def play(finder, press, seconds=14.0, held_at_start=False):
    """A bus with a counter, its checksum, a slow counter, a noisy value, and a pedal pressed at the given times."""
    rng = random.Random(3)
    t = 0.0
    while t < finder.SETTLE + seconds:
        on = any(0 <= t - p < 0.5 for p in press) or (held_at_start and t < 5)
        n = int(t * 10) & 0xF
        for key, data in (((0x120, False), bytes([0x10 | 0x20 * on, 0, n, (n + 7 + on * 9) & 0xFF])), ((0x200, False), bytes([rng.randrange(256), 0])), ((0x300, False), bytes([int(t), 0x55])), ((0x18FF0001, True), bytes([on]))):
            finder.take(key, data, t)
        t += 0.1


def test_the_pedal_is_found_among_counters_and_checksums():
    f = traffic.Finder(5, 0.0)
    play(f, [4 + 1.4 * i for i in range(5)])
    f.finish(20)
    got = f.view(20, None)
    assert got["phase"] == "done" and [(r["id"], r["byte"], r["mask"]) for r in got["results"][:2]] == [("120", 0, "20"), ("18FF0001", 0, "01")]
    assert all(r["exact"] for r in got["results"][:2]) and not [r for r in got["results"] if r["exact"] and r["id"] in ("200", "300")]


def test_a_press_while_it_learns_does_not_hide_the_pedal():
    f = traffic.Finder(4, 0.0)
    play(f, [1.0, *(4 + 1.4 * i for i in range(4))])
    assert f.results(None)[0]["id"] == "120" and f.results(None)[0]["exact"]


def test_names_turn_a_release_round():
    base = dbc.parse('BO_ 288 Pedals: 4 X\n SG_ Brake : 5|1@1+ (1,0) [0|1] "" X\n SG_ Roll_Counter : 16|4@1+ (1,0) [0|15] "" X\nVAL_ 288 Brake 0 "Not_Pressed" 1 "Pressed" ;\n')
    f = traffic.Finder(2, 0.0)
    play(f, [], held_at_start=True)
    r = [x for x in f.results(base) if x["id"] == "120"][0]
    assert (r["signal"], r["off"], r["on"]) == ("Brake", "Not_Pressed", "Pressed")


def test_changed_bytes_are_lit():
    class Port:
        def hear(self, w):
            pass

        def recv(self, t):
            return None

        def close(self):
            pass
    now = [100.0]
    t = traffic.Traffic(Port(), clock=lambda: now[0])
    t.take(Frame(0x120, False, b"\x01\x02", 100.0))
    t.take(Frame(0x120, False, b"\x01\x03", 100.1))
    now[0] = 100.2
    assert t.view(None)["rows"][0]["hot"] == "02"
    now[0] = 102.0
    assert t.view(None)["rows"][0]["hot"] == "01"
    t.stop()


# What changed ------------------------------------------------------------------------------------------------

def test_two_new_codes_since_march():
    def snap(ident, t, codes_, light, values, soft):
        s = scan(codes_, light=light, values=values)
        rows = health.merge(s, "")
        return {"id": ident, "t": t, "codes": rows, "monitors": s["monitors"], "values": values, "software": [{"unit": "7E0", "calibration": [soft], "check": []}], "modules": None}
    march, now = 1772600000, 1797900000
    got = report.compare(snap(2, now, ["P0171", "P0442"], True, {"07": 17.0, "A6": 1500.0}, "A2"), snap(1, march, [], False, {"07": 3.0, "A6": 1000.0}, "A1"), True)
    assert got["says"].startswith("Two new codes since March")
    text = " ".join(r["says"] for r in got["rows"])
    assert "New: P0171 and P0442." in text and "light is on now" in text and "from 3.0 % to 17.0 %" in text and "A2" in text and "311 mi" in text
    back = report.compare(snap(3, now, [], False, {}, "A2"), snap(2, march, ["P0171"], True, {}, "A2"), True)
    assert back["says"].startswith("One code gone since March")
