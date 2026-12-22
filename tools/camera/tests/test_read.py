"""Codes and labels. The label texts follow the layout of real ones, with made-up numbers."""

import io
import shutil

import pytest
import zxingcpp
from PIL import Image

from inspection_camera import demo, labels, picture, read

GS, RS, EOT = "\x1d", "\x1e", "\x04"
DIGIKEY = f"[)>{RS}06{GS}PQ-1001-ND{GS}1PRC0603FR-0710KL{GS}30P311-10.0KHRCT-ND{GS}K{GS}1K10000001{GS}10K20000002{GS}9D2514{GS}1TA7{GS}11K1{GS}4LTW{GS}Q5000{GS}11ZPICK{GS}12Z7{GS}13Z9{GS}20Z0000{RS}{EOT}"
MOUSER = f"[)>06{GS}KWEB-7{GS}14K003{GS}1PLM358DR{GS}Q25{GS}11K30000003{GS}4LMY{GS}1VTI"


def by(label):
    return {f["id"]: f["value"] for f in label["fields"]}


def test_distributor_labels():
    d = labels.explain(DIGIKEY, "Data Matrix")
    assert d["from"] == "Digi-Key" and by(d) == {"mpn": "RC0603FR-0710KL", "qty": "5000", "date": "2514", "lot": "A7", "order": "10000001", "sku": "311-10.0KHRCT-ND", "origin": "TW", "invoice": "20000002", "packing": "1"}
    said = {f["id"]: f.get("says") for f in d["fields"]}
    assert said["date"] == "week 14 of 2025" and said["origin"] == "Taiwan" and [f["id"] for f in d["fields"]][:2] == ["mpn", "qty"]
    assert "\x1d" not in d["text"]
    m = labels.explain(MOUSER, "Data Matrix")
    assert m["from"] == "Mouser" and by(m)["mpn"] == "LM358DR" and by(m)["maker"] == "TI" and by(m)["po"] == "WEB-7"
    c = labels.explain("{pbn:PICK1,on:SO1,pc:C25804,pm:0603WAF1002T5E,qty:100,mc:,cc:1}", "QR Code")
    assert c["from"] == "LCSC" and by(c) == {"mpn": "0603WAF1002T5E", "qty": "100", "order": "SO1", "sku": "C25804", "packing": "PICK1"}


def test_what_is_no_label():
    for text in ("[)>", "[)>06", f"[)>{RS}05{GS}0112345", "{a:b}", "{not json", "()", "", "\x1d\x1d", "(01"):
        got = labels.explain(text, "QR Code", text)
        assert got["kind"] in ("text", "gs1") and got["from"] == ""
    assert labels.explain("https://example.com/a", "QR Code")["kind"] == "web"
    assert by(labels.explain(r"WIFI:T:WPA;S:Bench\;Net;P:not shown;;", "QR Code")) == {"ssid": "Bench;Net"}
    assert labels.week("9953", 2026) == "" and labels.week("2500", 2026) == "" and labels.week("\u00b2\u00b2\u00b2\u00b2") == ""


def test_gs1_and_reels():
    g = labels.explain("0109501101530003172801311012AB", "Data Matrix", "(01)09501101530003(17)280131(10)12AB")
    assert by(g) == {"gtin": "09501101530003", "expires": "2028-01-31", "lot": "12AB"}
    codes = [labels.explain(t, "Code 128") for t in ("1PGRM188R71C104KA01D", "Q4000", "9D2448", "SOMETHING ELSE")]
    reel = labels.reel(codes)
    assert by(reel) == {"mpn": "GRM188R71C104KA01D", "qty": "4000", "date": "2448"}
    assert labels.reel(codes[1:]) is None                         # a quantity of what?
    assert labels.explain("P1234", "Code 128")["kind"] == "text"   # that could be anything


def test_markings_the_reference_knows():
    for good in ("103", "4702", "R047", "4R7", "01C", "104K"):
        assert labels.marking(good) == good
    for bad in ("74HC14D", "10", "HELLO", "1 03", "", "\u00b9\u00b2\u00b3"):
        assert labels.marking(bad) == ""


def jpeg(im, quality=85):
    out = io.BytesIO()
    im.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def test_codes_on_the_board(cams):
    frame = picture.whole(cams[0].frame("MJPG", 1280, 720, 0))[0]
    got = {c["format"]: c for c in read.codes(frame)["codes"]}
    assert by(got["Data Matrix"])["mpn"] == "SN74HC14DR" and got["Data Matrix"]["from"] == "Digi-Key" and got["QR Code"]["text"] == demo.QR["text"]
    x, y = demo.TAG["at"]
    at = got["Data Matrix"]["at"]
    assert abs(sum(p[0] for p in at) / 4 - x * 40) < 30 and abs(sum(p[1] for p in at) / 4 - y * 40) < 30


def test_bar_codes_and_a_reel_label():
    sheet = Image.new("L", (900, 500), 255)
    for n, text in enumerate(("1PRC0402JR-0710KL", "Q10000")):
        code = Image.fromarray(zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.Code128).to_image(scale=3)).convert("L")
        sheet.paste(code.resize((min(860, code.width), 120)), (20, 40 + n * 220))
    got = read.codes(jpeg(sheet))
    assert {c["format"] for c in got["codes"]} == {"Code 128"} and by(got["reel"]) == {"mpn": "RC0402JR-0710KL", "qty": "10000"}
    assert read.codes(jpeg(Image.new("RGB", (640, 480), (30, 90, 60)))) == {"codes": [], "reel": None, "w": 640, "h": 480}


def test_a_code_to_scan_can_be_scanned():
    svg = read.qr_svg("https://example.com/?q=<\"&'>")
    assert "<\"" not in svg and svg.count("<path") == 1
    import re
    side = int(re.search(r'viewBox="0 0 (\d+)', svg)[1])
    im = Image.new("L", (side, side), 255)
    for x, y in re.findall(r"M(\d+) (\d+)h1", svg):
        im.putpixel((int(x), int(y)), 0)
    assert zxingcpp.read_barcodes(im.resize((side * 6, side * 6), 0))[0].text == "https://example.com/?q=<\"&'>"


def test_text_goes_to_the_program_as_a_picture_and_nothing_else(reads, board_jpeg):
    reads([[1, 93.1, "74HC14D"], [2, 62, "2514"], [2, 88, "TW"], [3, 30, "|"], [4, 12, "xq"]])
    got = read.text(board_jpeg, (120, 100, 200, 90))
    # Every word nobody can be sure of is left out, and a line is only as sure as its least sure word.
    assert got == {"lines": [{"text": "74HC14D", "sure": 93, "marking": ""}, {"text": "2514 TW", "sure": 62, "marking": ""}], "turn": 0, "guess": False}
    args, _, env = reads.log()[0]
    assert args == ["stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "6", "--dpi", "300", "tsv"] and "OMP_THREAD_LIMIT" in env
    assert not [e for e in env if e.startswith(("DDT", "HOME", "PYTHON"))]


@pytest.fixture
def board_jpeg():
    return jpeg(demo.board(640, 360))


def test_a_chip_that_lies_the_other_way(reads, board_jpeg):
    # A tall box turned by a quarter gives a wide picture: only that one reads well.
    reads({"*": [[1, 20, "~"]]})
    read.text(board_jpeg, (100, 50, 60, 200))
    heads = {h for _, h, _ in reads.log()}
    wide = next(h for h in heads if int(h.split()[0]) > int(h.split()[1]))
    reads({wide: [[1, 96, "LM358"]], "*": [[1, 22, "~a"]]})
    got = read.text(board_jpeg, (100, 50, 60, 200))
    assert got["turn"] in (90, 270) and got["lines"][0]["text"] == "LM358"


def test_text_that_is_not_there(reads, board_jpeg):
    reads([])
    assert read.text(board_jpeg)["lines"] == []
    reads([[1, 5, "zz"]])
    assert read.text(board_jpeg) == {"lines": [], "turn": 0, "guess": True}
    for answer, says in (("crash", "stopped"), ("junk", "something else")):
        reads(answer)
        with pytest.raises(read.NoReader, match=says):
            read.text(board_jpeg)
    with pytest.raises(read.NoReader, match="too small"):
        read.text(board_jpeg, (10, 10, 3, 3))
    with pytest.raises(read.NoReader, match="too small"):
        read.text(board_jpeg, (5000, 5000, 100, 100))


def test_without_the_program_it_says_how_to_get_it(monkeypatch, board_jpeg):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(read.NoReader, match="Install this tool again"):
        read.text(board_jpeg)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract is not installed here")
def test_the_real_reader_on_the_board(cams):
    frame = picture.whole(cams[0].frame("MJPG", 1280, 720, 0))[0]
    k = 1280 / demo.WIDE
    assert [x["text"] for x in read.text(frame, (5.3 * k, 7.5 * k, 8.2 * k, 3.4 * k))["lines"]] == ["74HC14D", "2514 TW"]
    turned = read.text(frame, (20.6 * k, 7.8 * k, 4.5 * k, 3.4 * k))
    assert turned["turn"] == 180 and turned["lines"][0]["text"] == "LM358"
    assert read.text(frame, (2.85 * k, 14.55 * k, 1.2 * k, 0.9 * k))["lines"][0]["marking"] == "103"
