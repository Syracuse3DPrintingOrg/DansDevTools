"""The page's sums: sizes and how exact they are, the focus, and what differs between two boards."""

import math

import pytest
from PIL import Image

from inspection_camera import controls as K
from inspection_camera import demo

RATE = 1280 / demo.WIDE                 # pixels a millimetre of the drawn board
SCALE = {"ppmm": RATE, "rel": 0.002}


def reading(js, mark, scale=SCALE):
    return js("G.reading(a[0], a[1])", mark, scale)


def test_known_sizes(js):
    x, y = demo.HEADER["at"]
    pins = [[x * RATE, y * RATE, 1], [(x + 7 * 2.54) * RATE, y * RATE, 1]]
    assert reading(js, {"kind": "pitch", "n": 8, "pts": pins})["value"] == pytest.approx(2.54)
    assert reading(js, {"kind": "distance", "pts": pins})["value"] == pytest.approx(17.78)
    hx, hy = demo.HOLE["at"]
    rim = [[(hx + 1.6 * math.cos(t)) * RATE, (hy + 1.6 * math.sin(t)) * RATE, 1] for t in (0.3, 2.2, 4.4)]
    assert reading(js, {"kind": "circle", "pts": rim})["value"] == pytest.approx(3.2)
    w, h = demo.CHIP["size"]
    body = [[0, 0, 1], [w * RATE, 0, 1], [w * RATE, h * RATE, 1], [0, h * RATE, 1]]
    assert reading(js, {"kind": "area", "pts": body})["value"] == pytest.approx(w * h)
    assert reading(js, {"kind": "angle", "pts": [[10, 0, 1], [0, 0, 1], [0, 10, 1]]}) == {"value": pytest.approx(90), "give": pytest.approx(2 * math.degrees(2 * 0.7 / 10), rel=0.01), "power": 0, "unit": "deg"}
    assert reading(js, {"kind": "distance", "pts": pins}, None)["unit"] == "px"
    assert reading(js, {"kind": "circle", "pts": [[0, 0, 1], [1, 1, 1], [2, 2, 1]]}) is None     # three in a line
    assert reading(js, {"kind": "distance", "pts": [[0, 0, 1]]}) is None


def test_it_says_how_exact_it_is(js):
    def give(length, z, rel):
        return reading(js, {"kind": "distance", "pts": [[0, 0, z], [length * RATE, 0, z]]}, {"ppmm": RATE, "rel": rel})["give"]
    assert give(1, 1, 0) == pytest.approx(2 * math.hypot(0.7, 0.7) / RATE, rel=0.01)    # two points, twice the deviation
    assert give(1, 4, 0) < give(1, 1, 0) < give(1, 0.5, 0)                              # closer in, placed better
    assert give(1, 4, 0) == give(1, 40, 0)                                              # but never better than half a pixel
    assert give(20, 1, 0.01) == pytest.approx(0.4, rel=0.02)                            # a poor scale spoils long ones
    # Points moved about at random by as much as is said land inside the +-, about 19 times in 20.
    out = js("""(function () { var bad = 0, seed = 7; function r() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
      function n() { return Math.sqrt(-2 * Math.log(r())) * Math.cos(2 * Math.PI * r()); }
      var m = { kind: 'circle', pts: [[100, 0, 1], [-50, 86.6, 1], [-50, -86.6, 1]] }, t = G.value(m), g = G.reading(m, null).give;
      for (var i = 0; i < 4000; i++) { var v = G.value(m, m.pts.map(function (p) { return [p[0] + 0.7 * n(), p[1] + 0.7 * n()]; })); if (Math.abs(v - t) > g) bad++; }
      return bad / 4000; })()""")
    assert 0.03 < out < 0.07


def test_words_for_a_reading(js):
    def said(value, give, unit="mm", power=1, base="mm"):
        return js("G.said({ value: a[0], give: a[1], power: a[2], unit: a[4] }, a[3]).text", value, give, power, unit, base)
    assert said(2.5402, 0.047) == "2.54 mm \u00b10.05" and said(2.5402, 0.013) == "2.540 mm \u00b10.013" and said(17.78, 1.2) == "17.8 mm \u00b11.2"
    assert said(2.54, 0.05, "mil") == "100 mil \u00b12.0" or said(2.54, 0.05, "mil") == "100.0 mil \u00b12.0"
    assert said(25.4, 0.06, "in") == "1.000 in \u00b10.002" and said(25.4 ** 2, 1, "in", 2) == "1.0000 in\u00b2 \u00b10.0016"
    assert said(412.31, 2, "mm", 1, "px") == "412 px \u00b12" and said(90, 0.7, "mm", 0, "deg") == "90.0\u00b0 \u00b10.7"
    assert js("G.said(null, 'mm').text") == "--"


def test_a_scale_knows_when_it_does_not_hold(js):
    s = {"model": "a", "camera": "Microscope", "w": 1280, "h": 720, "zoom": 100}
    now = dict(s)
    assert js("G.misfit(a[0], a[1])", s, now) == ""
    assert "another camera" in js("G.misfit(a[0], a[1])", s, {**now, "model": "b"})
    assert "1920 \u00d7 1080" in js("G.misfit(a[0], a[1])", s, {**now, "w": 1920, "h": 1080})
    assert "zoom" in js("G.misfit(a[0], a[1])", s, {**now, "zoom": 200})
    assert js("G.misfit(a[0], a[1])", {**s, "zoom": None}, now) == ""            # a camera with no zoom to ask
    good, poor = js("G.scaleRel([0,0,1],[711,0,1],17.78,0.05)"), js("G.scaleRel([0,0,1],[64,0,1],1.6,0.1)")
    assert good < 0.004 and poor > 0.03


@pytest.mark.parametrize("turn, mirror, want", [(0, False, [10, 20]), (90, False, [700, 10]), (180, False, [1270, 700]), (270, False, [20, 1270]), (0, True, [1270, 20]), (90, True, [20, 10])])
def test_points_turn_with_the_picture(js, turn, mirror, want):
    assert js("G.orient(a[0], 1280, 720, a[1], a[2])", [10, 20], turn, mirror) == want


@pytest.fixture(scope="module")
def shots(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shots")

    def save(name, size=(480, 270), crop=None, light=None, focus=None, **more):
        cam = demo.FakeCamera(name, name, [], demo.microscope_controls(), **more)
        for ident, value in ((K.TORCH, light), (K.FOCUS, focus)):
            if value is not None:
                next(c for c in cam.controls if c["id"] == ident)["value"] = value
        im = cam.picture(1280, 720, 3).convert("L")
        im = im.crop(crop) if crop else im.resize(size, Image.Resampling.BOX)
        path = folder / f"{name}.raw"
        path.write_bytes(im.tobytes())
        return [str(path), *im.size]
    return save


def compared(js, kept, live, start="D.find(k, l).lay"):
    return js("(function () { var k = M(a[0]), l = M(a[1]), t = " + start + "; return { alike: D.alike(k, l, t), lay: t, found: D.differences(k, l, t).map(function (d) { return [d.kind, (d.x + d.w / 2) * 32 / 480, (d.y + d.h / 2) * 32 / 480]; }) }; function M(x) { return grey(x[0], x[1], x[2]); } })()", kept, live)


def near(found, kind, at, reach=1.5):
    return [f for f in found if f[0] == kind and math.dist(f[1:], at) < reach]


@pytest.mark.parametrize("move", [(0, 0, 0), (0.35, -0.2, 0.8), (2.5, -1.4, -5.0)])
def test_a_missing_part_and_a_turned_chip_are_found_and_nothing_else(js, shots, move):
    got = compared(js, shots("good"), shots("bad", faults=True, move=move))
    assert got["alike"] > 0.9
    assert near(got["found"], "missing", demo.PARTS["C3"][:2]) and near(got["found"], "turned", demo.AMP["at"]) and len(got["found"]) == 2, got["found"]


def test_a_good_board_in_other_light_has_no_differences(js, shots):
    for light, move in ((8, (0, 0, 0)), (3, (0.8, 0.5, 2.0)), (10, (-1.5, 1, -3))):
        got = compared(js, shots("good"), shots("other", light=light, move=move))
        assert got["found"] == [], (light, move, got)


def test_a_part_too_many(js, shots):
    got = compared(js, shots("bad", faults=True), shots("good"))
    assert near(got["found"], "extra", demo.PARTS["C3"][:2])


def test_two_points_and_the_pictures_say_the_rest(js, shots):
    kept, live = shots("good"), shots("bad", faults=True, move=(0.35, -0.2, 0.8))
    lay = js("D.fromPoints([60, 40], [420, 200], [64, 37], [425, 198])")
    rough = compared(js, kept, live, f"D.sized({{a: {lay['a']}, b: {lay['b']}, x: {lay['x']}, y: {lay['y']}}}, 1)")
    fine = compared(js, kept, live, "D.refine(k, l, D.fromPoints([60, 40], [420, 200], [64, 37], [425, 198]), 3).lay")
    assert rough["alike"] < fine["alike"] > 0.9 and len(fine["found"]) == 2
    assert js("D.fromPoints([10, 10], [11, 11], [0, 0], [100, 100])") is None
    p = js("D.put(D.back(a[0]), D.put(a[0], [12, 34]))", lay)
    assert p == [pytest.approx(12), pytest.approx(34)]


def test_another_board_altogether_does_not_line_up(js, shots, tmp_path):
    noise = tmp_path / "noise.raw"
    noise.write_bytes(Image.effect_noise((480, 270), 60).tobytes())
    r = js("(function () { var k = grey(a[0][0], 480, 270), l = grey(a[1], 480, 270), r = D.find(k, l); return r ? r.alike : -1; })()", shots("good"), str(noise))
    assert r < 0.45


def test_the_focus_figure_peaks_at_the_focus(js, shots):
    middle = (480, 240, 800, 480)
    for light in (8, 2):
        v = [js("F.sharpness(grey(a[0][0], 320, 240).g, 320, 240)", shots(f"f{light}-{n}", crop=middle, focus=n, light=light)) for n in (60, 80, 100, 110, 118, 126, 136, 156, 176)]
        assert max(v) == v[4] and v[:5] == sorted(v[:5]) and v[4:] == sorted(v[4:], reverse=True), v


def test_the_focus_words(js):
    out = js("""(function () { var t = F.tracker(); function run(l) { return l.map(function (v) { return t.feed(v).word; }); }
      return [run([20, 22, 30, 45, 70, 95, 110]), run([95, 70, 50, 35]), run([35, 35, 35]), run([50, 70, 90]), run([108, 109, 109])]; })()""")
    assert out[0][-1] == "Getting sharper" and out[1][-1] == "It was sharper: turn back" and out[2][-1] == "It was sharper: turn back"
    assert out[3][-1] == "Getting sharper" and out[4][-1] == "In focus: the sharpest so far"


def test_peaking_marks_sharp_edges_only(js, shots):
    n = {f: js("F.peaks(grey(a[0][0], 320, 240).g, 320, 240, 92, new Uint8ClampedArray(320 * 240 * 4), [1, 2, 3])", shots(f"p{f}", crop=(480, 240, 800, 480), focus=f)) for f in (118, 190)}
    assert n[118] > 1000 and n[190] < n[118] / 10
