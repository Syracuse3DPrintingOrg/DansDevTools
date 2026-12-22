"""What the page says: the search, every calculator in every setting, and every drawing."""

import re

import pytest

from bench_reference import library

LIB = library.load()
LEAK = re.compile(r"\bundefined\b|\bNaN\b|\[object Object\]|\bInfinity\b")


@pytest.mark.parametrize("asked,big,opens", [
    ("0x1F", "31", "bases"), ("0b11111", "31", "bases"), ("31", "0x1F", "bases"), ("2.2k 5%", "Red, Red, Red, Gold", "bands"), ("4k7", "Yellow, Violet, Red, Gold", "bands"), ("14 awg", "1.63 mm, 2.08 mm²", "wire"),
    ("12v 2a", "6 Ω, 24 W", "ohm"), ("12v 100 ohm", "120 mA, 1.44 W", "ohm"), ("5V 330", "15.15 mA, 75.76 mW", "ohm"), ("baud 115200", "8.681 µs a bit", "uart"), ("103", "10 kΩ", "smd"), ("104K", "100 nF", "capcode"),
    ("0.1uF", "Marked 104", "capcode"), ("10k 100n", "159.2 Hz", "rc"), ("m6", "Drill 5 mm to tap", "thread"), ("1/4-20", "Drill #7, 5.11 mm to tap", "thread"), ("10 nm ftlb", "7.3756 ft·lb", "units"), ("72 F", "22.222 °C", "units"),
    ("25 mm in", "0.98425 in", "units"), ("0x18FEEE00", "419360256", "bases"), ("wifi 36", "5180 MHz", "wifi"), ("433 mhz", "164.4 mm quarter wave", "antenna"), ("20 dbm", "100 mW", "dbm"), ("pt100 50c", "119.4 Ω", "rtd"),
    ("k 500c", "20.64 mV", "thermocouple"), ("11 03 00 6B 00 03 76 87", "Asks unit 17 for 3 registers from address 107.", "modbus-read"), ("crc 01 03 00 00 00 0A", "C5 CD", "crc"), ("3.7v 2000mah", "7.4 Wh", "battery"), ("pgn 65262", "FEEE hex", "j1939")])
def test_the_search_box_answers(js, asked, big, opens):
    card = js("answers.answer(a[0])[0]", asked)
    assert card["big"] == big and card["open"]["calc"] == opens


def test_an_answer_hands_over_what_was_asked(js):
    # Each answer opens a calculator with values its fields know, and that calculator then says the same.
    for asked in ("0x1F", "2.2k 5%", "14 awg", "12v 2a", "24w 12v", "baud 9600", "103", "104", "0.1uF", "m6", "6-32", "5 mm", "wifi 11", "2437 mhz", "20 dbm", "100 mw", "pt100 120 ohm", "k 4.1mv", "pgn 61444", "0x43668000", "3.7v 2ah"):
        for card in js("answers.answer(a[0])", asked):
            if not (card.get("open") or {}).get("calc"):
                continue
            r = js("""(() => { const c = calcs.get(a[0].calc), v = calcs.defaults(c), extra = a[0].values, given = c.linked ? c.linked.filter(k => k in extra && (!extra.have || extra.have.includes(k)) && (!extra.from || extra.from === k)) : [];
              for (const k in extra) if (k in v) v[k] = extra[k]; else if (k !== 'have' && k !== 'from') return { unknown: k };
              return c.run(v, { given: given.slice(0, (c.given || []).length), table: () => null }); })()""", card["open"])
            assert "unknown" not in r, (asked, card["open"], r)
            assert r["big"] not in ("--", ""), asked


def test_what_the_search_leaves_alone(js):
    assert js("['', ' ', 'hello world', '192.0.2.10', '0x', '##', 'null', '999999999999999999999999', '((((', 'constructor', '__proto__'].map(t => answers.answer(t).length)") == [0] * 11


@pytest.mark.parametrize("asked,first", [("resistor", "bands"), ("rs485", "rs485"), ("awg", "awg"), ("baud", "baud"), ("usb c", "usb-c"), ("raspberry", "raspberry-pi"), ("obd", "obd2"), ("ascii", "ascii"), ("crc", "crcs"), ("poe", "poe"), ("jst", "connector-families"), ("ohm", "ohm")])
def test_words_find_the_right_page(js, asked, first):
    things = "calcs.list.map(c => ({id: c.id, title: c.title, words: c.words, group: c.group, boost: 0.5})).concat(a[0].pinouts, a[0].tables, made.map(t => ({id: t.id, title: t.title, words: t.words, group: t.group})))"
    found = [t["id"] for t in js(f"answers.find({things}, a[1], 5)", {k: [{x: i[x] for x in ("id", "title", "words", "group")} for i in v] for k, v in LIB.items()}, asked)]
    assert first in found[:4], found


def test_a_plain_word_leads_straight_there(js):
    things = "calcs.list.map(c => ({id: c.id, title: c.title, words: c.words, group: c.group, boost: 0.5}))"
    assert [js(f"answers.find({things}, a[0], 1)[0].id", w) for w in ("resistor", "wire", "bolt", "baud", "rs485", "thermocouple", "led")] == ["bands", "wire", "bolt", "baud", "rs485", "thermocouple", "led"]


@pytest.mark.parametrize("asked,table,row", [("tcp 502", "tcp-ports", "502"), ("404", "http-status", "404"), ("0x76", "i2c-addresses", "0x76"), ("bme280", "i2c-addresses", "0x76"), ("65262", "j1939-pgns", "65262"), ("sac305", "solder", "SAC305 (Sn96.5 Ag3 Cu0.5)"), ("m92", "gcode", "M92")])
def test_lines_of_a_table_are_found(js, asked, table, row):
    hits = js("answers.findRows(a[0].concat(made), a[1], 6).map(h => [h.table.id, h.row[0]])", LIB["tables"], asked)
    assert [table, row] in hits[:3], hits


def test_every_calculator_in_every_setting(js):
    # Each choice of each field, from the starting values: an answer, or a sentence. Never a fault, and no leaked value.
    out = js("""(() => { const lib = a[0].concat(made), ctx = c => ({ given: (c.given || []).slice(), table: id => lib.find(t => t.id === id) || null }), bad = [], said = [];
      for (const c of calcs.list) {
        const tries = [{}];
        for (const x of c.fields) {
          if (x.type === 'seg' || x.type === 'pick') for (const o of (typeof x.options === 'function' ? x.options(calcs.defaults(c)) : x.options)) tries.push({ [x.id]: o.value });
          else if (x.type === 'value' || x.type === 'number') for (const n of [1e-9, 1, 1e6, x.min, x.max]) if (n != null) tries.push({ [x.id]: n });
          if (x.optional) tries.push({ [x.id]: null });
          if (x.type === 'colour') for (const n of x.options) tries.push({ [x.id]: n });
          if (['hex', 'digits', 'code'].includes(x.type)) for (const t of ['', '0', 'FF', '12', 'ZZ', '9'.repeat(18)]) tries.push({ [x.id]: t });
        }
        for (const t of tries) {
          const v = Object.assign(calcs.defaults(c), t);
          if (c.change) for (const k in t) Object.assign(v, c.change(v, k, calcs.defaults(c)[k]) || {});
          let r; const x = ctx(c); try { calcs.check(c, v, x.given); r = c.run(v, x); } catch (e) { if (e.name === 'Wrong') { said.push(e.message); continue; } bad.push([c.id, t, String(e)]); continue; }
          const text = JSON.stringify(r, (k, x) => typeof x === 'bigint' ? String(x) : typeof x === 'number' && !isFinite(x) ? 'NaN' : x);
          if (!r.says || r.big === undefined || /undefined|NaN|\\[object|infinite/.test(text)) bad.push([c.id, t, text.slice(0, 160)]);
        }
      }
      return { bad, said: [...new Set(said)], n: calcs.list.length }; })()""", LIB["tables"])
    assert out["bad"] == []
    assert out["n"] >= 50
    for s in out["said"]:
        assert s[0].isupper() or s[0] in "0123456789“", s
        assert s.rstrip()[-1] == ".", s


def test_where_a_result_goes_next_exists(js):
    out = js("""calcs.list.flatMap(c => (c.run(calcs.defaults(c), { given: (c.given || []).slice(), table: id => a[0].concat(made).find(t => t.id === id) }).next || []).map(n => n.table ? (a[0].concat(made).some(t => t.id === n.table) ? null : n.table)
      : !calcs.get(n.calc) ? n.calc : Object.keys(n.values).filter(k => !calcs.get(n.calc).fields.some(x => x.id === k)).join() || null)).filter(Boolean)""", LIB["tables"])
    assert out == []


def test_every_calculator_explains_itself(js):
    for c in js("calcs.list.map(c => ({ id: c.id, group: c.group, help: c.help, words: c.words, says: c.says, ids: c.fields.map(f => f.id) }))"):
        assert c["help"]["formula"] and c["help"]["assumes"] and c["says"], c["id"]
        assert c["group"] in js("calcs.GROUPS") and len(set(c["ids"])) == len(c["ids"]), c["id"]


def test_made_tables_are_whole(js):
    for t in js("made.map(t => ({ id: t.id, title: t.title, group: t.group, says: t.says, columns: t.columns, rows: t.rows, sources: t.sources }))"):
        assert t["rows"] and all(len(r) == len(t["columns"]) and all(isinstance(x, str) for x in r) for r in t["rows"]), t["id"]
        assert not LEAK.search(str(t)) and t["sources"], t["id"]
    ids = js("made.map(t => t.id)") + [t["id"] for t in LIB["tables"]]
    assert len(ids) == len(set(ids))


# ---------- Drawings ----------

@pytest.mark.parametrize("p", LIB["pinouts"], ids=lambda p: p["id"])
def test_a_pinout_is_drawn_and_mirrored(js, p):
    one, two = js("pinout.at(a[0], false).pins", p), js("pinout.at(a[0], true).pins", p)
    assert {q["id"] for q in one} == {x[0] for x in p["pins"]}
    # Turned over, left and right change places and nothing else does.
    width = max(q["x"] for q in one)
    assert [(q["id"], round(width - q["x"], 6), q["y"]) for q in one] == [(q["id"], round(q["x"], 6), q["y"]) for q in two]
    spots = [(round(q["x"], 3), round(q["y"], 3)) for q in one]
    assert len(set(spots)) == len(spots), "two pins in one place"
    for flip in ("true", "false"):
        art = js(f"pinout.draw(a[0], {{flip: {flip}, on: a[1]}})", p, p["pins"][0][0])
        assert not LEAK.search(art["inner"]) and art["inner"].count("data-pin=") >= len(p["pins"])


# Landmarks that must stay where they are, whatever is edited: what is at the left end of the first line of pins, in the view named.
LANDMARKS = {
    "usb-c": ("into the socket", ["A1", "A2", "A3"]), "usb-b": ("into the socket", ["2", "1"]), "usb-micro-b": ("into the socket", ["1", "2", "3", "4", "5"]), "rj45": ("into the jack", ["1", "2", "3", "4", "5", "6", "7", "8"]),
    "obd2": ("into the car's socket", ["1", "2", "3", "4"]), "hdmi": ("into the socket", ["19", "17", "15"]), "vga": ("into the computer's socket", ["5", "4", "3", "2", "1"]), "rs232-db9": ("(male)", ["1", "2", "3", "4", "5"]),
    "can-db9": ("(male)", ["1", "2", "3", "4", "5"]), "atx24": ("into the board's socket", ["24", "23", "22"]), "eps8": ("into the board's socket", ["8", "7", "6", "5"]), "pcie8": ("into the card's socket", ["8", "7", "6", "5"]),
    "sata-power": ("the drive's connector", ["1", "2", "3"]), "pc-fan": ("down on the board's pins", ["4", "3", "2", "1"]), "swd10": ("down on the board's header", ["2", "4", "6", "8", "10"])}


@pytest.mark.parametrize("name", LANDMARKS)
def test_landmarks(name):
    p = next(p for p in LIB["pinouts"] if p["id"] == name)
    face, row = LANDMARKS[name]
    assert face in p["view"] and p["rows"][0].split()[:len(row)] == row


def test_the_pins_that_do_harm():
    # Checked by hand against the sources in each file: the supply pins, by number.
    pins = {p["id"]: {x[0]: x for x in p["pins"]} for p in LIB["pinouts"]}
    assert {n for n, x in pins["raspberry-pi"].items() if x[2] == "power"} == {"2", "4"} and {n for n, x in pins["raspberry-pi"].items() if x[2] == "v3"} == {"1", "17"}
    assert {n for n, x in pins["raspberry-pi"].items() if x[2] == "gnd"} == {"6", "9", "14", "20", "25", "30", "34", "39"}
    assert {n for n, x in pins["usb-c"].items() if x[2] == "power"} == {"A4", "A9", "B4", "B9"} and {n for n, x in pins["usb-c"].items() if x[2] == "gnd"} == {"A1", "A12", "B1", "B12"}
    assert {n for n, x in pins["atx24"].items() if x[1] == "12 V"} == {"10", "11"} and pins["atx24"]["16"][1] == "PS_ON" and pins["atx24"]["9"][1] == "5 V standby" and pins["atx24"]["14"][1] == "\u221212 V"
    assert all(pins["eps8"][n][1] == "GND" for n in "1234") and all(pins["eps8"][n][1] == "12 V" for n in "5678")
    assert all(pins["pcie8"][n][1] == "12 V" for n in "123") and all(pins["pcie8"][n][1] == "GND" for n in "578")
    assert pins["obd2"]["16"][2] == "power" and pins["obd2"]["6"][1] == "CAN H" and pins["obd2"]["14"][1] == "CAN L" and pins["can-db9"]["7"][1] == "CAN_H" and pins["can-db9"]["2"][1] == "CAN_L"
    assert pins["j1939-9pin"]["B"][2] == "power" and pins["j1939-9pin"]["A"][2] == "gnd" and pins["j1939-9pin"]["C"][1] == "CAN H"
    assert {n for n, x in pins["pico"].items() if x[2] == "gnd"} == {"3", "8", "13", "18", "23", "28", "33", "38"}
