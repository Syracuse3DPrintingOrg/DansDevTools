"""What a sweep means, in words and one number: antennas, cables, filters and parts.

Every function takes corrected S parameters and returns plain values, with sentences ready for the page.
"""

from __future__ import annotations

import math

from . import cables, rf, tdr

GOOD, USABLE, POOR = 1.5, 2.0, 3.0


# Antennas ---------------------------------------------------------------------------------------

def lowest(freqs: list[float], s11: list[complex], i: int) -> tuple[float, float]:
    """The bottom of a dip between the points of the sweep. Its power is a parabola there; its size is a V, and is not."""
    f, p = rf.vertex([float(x) for x in freqs], [abs(g) ** 2 for g in s11], i)
    return f, math.sqrt(max(0.0, p))


def dips(freqs: list[float], s11: list[complex], least: float = 1.0) -> list[dict]:
    """The frequencies an antenna is tuned to: where less comes back than on both sides, by at least 1 dB.

    And by 3 % of the wave too: where next to nothing comes back, a little noise is many dB.
    """
    loss = [rf.return_loss(g) for g in s11]
    n = len(loss)
    out = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and loss[j + 1] == loss[i]:
            j += 1
        if (i == 0 or loss[i - 1] < loss[i]) and (j == n - 1 or loss[j + 1] < loss[i]) and 0 < i and j < n - 1:
            top = loss[i]
            left = right = top
            k = i
            while k > 0 and loss[k - 1] <= top:
                k -= 1
                left = min(left, loss[k])
            k = j
            while k < n - 1 and loss[k + 1] <= top:
                k += 1
                right = min(right, loss[k])
            if top - max(left, right) >= least and 10 ** (-max(left, right) / 20) - 10 ** (-top / 20) >= 0.03:
                f, m = lowest(freqs, s11, i)
                out.append({"f": f, "swr": rf.swr(m), "loss": top})
        i = j + 1
    return out


def width(freqs: list[float], s11: list[complex], f: float, limit: float = USABLE) -> dict | None:
    """The stretch around f where the SWR stays under the limit. lo or hi is None when it runs out of the sweep."""
    m = [abs(g) for g in s11]
    level = (limit - 1) / (limit + 1)
    here = rf.at(freqs, s11, f)
    if here is None or abs(here) > level:
        return None
    i = min(range(len(freqs)), key=lambda k: abs(freqs[k] - f))
    xs = [float(x) for x in freqs]
    if m[i] > level:                 # the nearest point is over, though the line between two points is under
        i = i + 1 if i + 1 < len(m) and m[i + 1] <= level else max(0, i - 1)
    return {"lo": rf.crossing(xs, m, level, i, -1), "hi": rf.crossing(xs, m, level, i, 1), "limit": limit}


def percent(v: float) -> str:
    return f"{v:.0f}" if v < 99.5 else "over 99"


def swr_text(v: float) -> str:
    return "over 100" if v >= 100 else f"{v:.0f}" if v >= 20 else f"{v:.1f}" if v >= 9.95 else f"{v:.2f}"


def antenna(freqs: list[float], s11: list[complex], band: dict) -> dict:
    """Is this antenna any good for this band?"""
    f0 = band["f"]
    here = rf.at(freqs, s11, f0)
    if here is None:
        return {"grade": "none", "title": "The sweep does not reach this band", "says": "Choose another band, or another analyzer.", "do": ""}
    s = rf.swr(here)
    z = rf.impedance(here)
    inside = [g for f, g in zip(freqs, s11) if band["lo"] <= f <= band["hi"]] + [x for x in (rf.at(freqs, s11, band["lo"]), rf.at(freqs, s11, band["hi"])) if x is not None]
    worst = max(rf.swr(g) for g in inside) if inside else s
    found = dips(freqs, s11)
    useful = [d for d in found if d["swr"] < 6] or found
    tuned = min(useful, key=lambda d: abs(math.log(d["f"] / f0)) + 0.02 * min(d["swr"], 10)) if useful else None
    out = {"f": f0, "swr": s, "loss": rf.return_loss(here), "power": rf.delivered(here), "r": z.real, "x": z.imag, "worst": worst, "tuned": tuned, "others": [d for d in found if d is not tuned][:4],
           "width": width(freqs, s11, tuned["f"]) if tuned else width(freqs, s11, f0), "long": f0 / tuned["f"] - 1 if tuned else None}
    sizes = [abs(g) for g in s11]
    wide = freqs[-1] / max(1.0, freqs[0]) > 1.25
    who = rf.hertz(f0)
    if min(sizes) > 0.9:
        low = rf.degrees(s11[0])
        guess = ("Nothing is on the plug, the cable is broken, or the antenna is for a very different frequency."
                 if abs(low) < 150 else "There is a short: in the plug, in the cable, or in the antenna itself. Some antennas are a short to a meter and still work, but not one that sends nothing back out here.")
        out.update(grade="nothing", title="Nothing here takes the power", says="Nearly everything comes back at every frequency.", do=guess)
        return out
    if wide and max(sizes) < 0.2:
        out.update(grade="dummy", title="This is a dummy load, not an antenna", says=f"It takes the power at every frequency alike (SWR {swr_text(max(rf.swr(g) for g in s11))} at worst).",
                   do="An antenna has one or a few places where it works. A terminator or a long, lossy cable looks like this, and sends nothing out.")
        return out
    off = out["long"]
    shift = tuned and abs(off) > (0.012 if tuned["swr"] < POOR else 0.03)       # a poor match blurs where the tuning is
    where = f"It is tuned to {rf.hertz(tuned['f'])}. " if tuned else ""
    back = f"{100 - 100 * out['power']:.0f} %"
    fix = ""
    if shift and off > 0:
        fix = f"It is about {off * 100:.0f} % too long for {who}: shorten it, or use another."
    elif shift:
        fix = f"It is about {-off * 100:.0f} % too short for {who}: lengthen it, or use another."
    if s <= GOOD:
        good = worst <= USABLE
        out.update(grade="good", title="Yes, this is a good antenna" if good else "Good here, but not across the band",
                   says=where + (f"SWR {swr_text(worst)} or better from {rf.hertz(band['lo'])} to {rf.hertz(band['hi'])}." if good else f"At the edges of the band the SWR rises to {swr_text(worst)}."),
                   do="Nothing to do." if good else fix or "Fine on this frequency. Look for a wider antenna to use the whole band.")
    elif s <= USABLE:
        out.update(grade="usable", title="It will do", says=where + f"Within the band the SWR stays under {swr_text(worst)}.", do=fix or "Most radios are content under 2. Move it away from metal and look again.")
    else:
        if tuned and shift and tuned["swr"] < POOR:
            title = f"No, it is tuned to {rf.hertz(tuned['f'])}"
            says = f"There it is {'good' if tuned['swr'] <= GOOD else 'fair'} (SWR {swr_text(tuned['swr'])}), but at {who} {back} of the power comes back."
            do = fix
        elif tuned and not shift:
            title = "Tuned right, but a poor match"
            says = f"It is tuned to {rf.hertz(tuned['f'])}, with {z.real:.0f} ohm where a radio wants 50."
            do = ("A whip needs metal or wires under it as a ground. Try it where it will be used, not in the hand." if z.real < 50 else "Look at the plug and the cable first, then try it away from other things.")
        else:
            title = "No, not on this frequency"
            says = f"At {who} {back} of the power comes back." if not tuned else f"The nearest place it works a little is {rf.hertz(tuned['f'])}, with an SWR of {swr_text(tuned['swr'])}."
            do = "It is made for another band, or it is broken. Open it in Sweep and look wider."
        out.update(grade="poor" if s <= POOR else "bad", title=title, says=says, do=do)
    return out


def facts(freqs: list[float], s11: list[complex], s21: list[complex] | None) -> dict:
    """The headline of a sweep: where the least comes back, how wide it is, and the most that gets through."""
    k = min(range(len(s11)), key=lambda i: abs(s11[i]))
    f, m = lowest(freqs, s11, k)
    out = {"best": {"f": f, "swr": rf.swr(m), "edge": k in (0, len(s11) - 1)}, "width": width(freqs, s11, freqs[k])}
    if s21:
        g = [rf.db(v) for v in s21]
        t = max(range(len(g)), key=lambda i: g[i])
        out["through"] = {"f": freqs[t], "db": g[t]}
    return out


# Filters and amplifiers --------------------------------------------------------------------------

FLOOR = -65.0        # under this a NanoVNA mostly hears itself


def filtered(freqs: list[float], s21: list[complex], pad: float = 0.0) -> dict:
    """What a two-port does to a signal. pad is the dB of an attenuator in the line, put back into the reading."""
    g = [rf.db(v) + pad for v in s21]
    xs = [float(f) for f in freqs]
    n = len(g)
    top = max(range(n), key=lambda i: g[i])
    peak = rf.vertex(xs, g, top)[1] if 0 < top < n - 1 and abs(rf.vertex(xs, g, top)[1] - g[top]) < 1 else g[top]
    low = min(range(n), key=lambda i: g[i])
    out: dict = {"peak": peak, "peak_f": xs[top], "least": g[low], "least_f": xs[low], "kind": "", "lo": None, "hi": None, "centre": None, "bandwidth": None, "stop": None, "points": []}
    if peak < FLOOR + pad + 15:
        out.update(kind="nothing", title="Nothing gets through", says="Check that the part is between port 1 and port 2, the right way round, and that it has power if it needs it.")
        return out
    level = peak - 3.0
    ends = min(g[0], g[-1])
    amp = peak > 1.0
    if peak - g[low] < 1.5:
        mean = sum(g) / n
        if amp:
            out.update(kind="amplifier", title=f"An amplifier: {mean:.1f} dB", says=f"Level within {peak - g[low]:.1f} dB over the whole sweep.")
        elif mean > -0.5:
            out.update(kind="through", title="Straight through", says=f"It loses {max(0.0, -mean):.2f} dB, as a short cable does.")
        else:
            out.update(kind="pad", title=f"An attenuator: {-mean:.1f} dB", says=f"The same at every frequency within {peak - g[low]:.1f} dB.")
        return out
    if ends > peak - 4 and g[low] < peak - 10 and 0 < low < n - 1:
        lo, hi = rf.crossing(xs, g, level, low, -1), rf.crossing(xs, g, level, low, 1)
        f, deep = rf.vertex(xs, g, low)
        out.update(kind="notch", lo=lo, hi=hi, centre=f, bandwidth=hi - lo if lo and hi else None, title=f"A notch at {rf.hertz(f)}",
                   says=f"It takes out {peak - min(deep, g[low]):.0f} dB there" + (f", {rf.about(hi - lo)} wide at 3 dB." if lo and hi else "."))
        return out
    lo, hi = rf.crossing(xs, g, level, top, -1), rf.crossing(xs, g, level, top, 1)
    out.update(lo=lo, hi=hi)
    loss = f"It loses {max(0.0, -peak):.1f} dB" if not amp else f"It adds {peak:.1f} dB"
    out["points"] = [{"db": d, "lo": rf.crossing(xs, g, peak - d, top, -1), "hi": rf.crossing(xs, g, peak - d, top, 1)} for d in (3, 20, 40)]

    def held(test) -> float | None:
        far = [v for f, v in zip(xs, g) if test(f)]
        return peak - max(far) if far else None

    if lo and hi:
        c, b = math.sqrt(lo * hi), hi - lo
        middle = [v for f, v in zip(xs, g) if lo + b * 0.1 <= f <= hi - b * 0.1]
        out.update(centre=c, bandwidth=b, ripple=max(middle) - min(middle) if len(middle) > 3 else None, stop=held(lambda f: f < lo - 2 * b or f > hi + 2 * b))
        kind = "amplifier" if amp else "band"
        out.update(kind=kind, title=f"A band pass filter at {rf.hertz(c)}" if not amp else f"An amplifier: {peak:.1f} dB at {rf.hertz(xs[top])}",
                   says=f"{loss} in the pass band, which is {rf.about(b)} wide.")
    elif hi:
        out.update(kind="amplifier" if amp else "low", stop=held(lambda f: f > 2 * hi), title=f"A low pass filter to {rf.about(hi, 4)}" if not amp else f"An amplifier: {peak:.1f} dB, up to {rf.about(hi, 4)}",
                   says=f"{loss} below that.")
    elif lo:
        out.update(kind="amplifier" if amp else "high", stop=held(lambda f: f < lo / 2), title=f"A high pass filter from {rf.about(lo, 4)}" if not amp else f"An amplifier: {peak:.1f} dB, from {rf.about(lo, 4)}",
                   says=f"{loss} above that.")
    elif amp:
        out.update(kind="amplifier", title=f"An amplifier: {peak:.1f} dB", says=f"Between {g[low]:.1f} and {peak:.1f} dB over this sweep, so its edges lie outside it.")
    else:
        out.update(kind="uneven", title=f"{loss} at best", says=f"It changes by {peak - g[low]:.0f} dB over this sweep, with no clear edge.")
    if out["stop"] is not None:
        deep = peak - (FLOOR + pad)
        out["says"] += f" Away from it, it holds back {out['stop']:.0f} dB or more." if out["stop"] < deep else f" Away from it, it holds back more than {deep:.0f} dB, which is as much as this analyzer can see."
    return out


def headroom(source: float, gain: float, pad: float, limit: float) -> dict:
    """What an amplifier would put into port 2, against what the port stands."""
    level = source + gain - pad
    need = max(0.0, level - (limit - 10))
    if level <= limit - 10:
        return {"ok": True, "level": level, "says": f"About {level:.0f} dBm reaches port 2, which stands {limit:.0f} dBm. Good."}
    pads = next((p for p in (3, 6, 10, 20, 30, 40, 50, 60) if p >= need), 60)
    return {"ok": False, "level": level, "says": f"About {level:.0f} dBm would reach port 2, and {limit:.0f} dBm breaks it. Put {pads} dB more attenuation after the amplifier, before port 2."}


# Parts --------------------------------------------------------------------------------------------

FIXTURES = {"end": "From the middle of port 1 to its shell", "series": "Between port 1 and port 2", "shunt": "From the line between the ports to ground"}


def across(fixture: str, s11: list[complex], s21: list[complex] | None) -> list[complex]:
    if fixture == "end":
        return [rf.impedance(g) for g in s11]
    if not s21:
        return []
    return [rf.series_part(v) if fixture == "series" else rf.shunt_part(v) for v in s21]


def part(freqs: list[float], z: list[complex]) -> dict:
    """An inductor, a capacitor or a resistor from its impedance over frequency."""
    xs, n = [float(f) for f in freqs], len(z)
    size = [abs(v) for v in z]
    if rf.median(size) > 5000 or min(size) > 2500:
        return {"kind": "open", "title": "Nothing is connected", "says": "The two sides do not touch each other. Put the part in the fixture."}
    if max(size) < 0.7:
        return {"kind": "short", "title": "A short", "says": "Less than an ohm at every frequency: a wire, or a part that has failed. Take the part out and look again."}
    if max(abs(v.imag) for v in z) < 0.35 * min(max(1e-6, abs(v.real)) for v in z) or rf.median([abs(v.imag) / max(1e-9, abs(v)) for v in z]) < 0.25:
        r = rf.median([v.real for v in z[: max(3, n // 2)]])
        return {"kind": "resistor", "value": r, "unit": "\u03a9", "f": xs[0], "title": f"A resistor of {rf.si(r, chr(0x3a9))}", "says": "It stays a resistor over this sweep." if r > 1 else "This is a short, or a very small resistance."}
    # What it is shows at the lowest frequencies where its reactance is more than the error of the calibration. A big
    # part turns into its opposite within a few steps of a wide sweep, so an average over many points would mislead.
    clear = [v.imag > 0 for v in z if abs(v.imag) > 0.003 * (rf.Z0 + abs(v) ** 2 / rf.Z0)][:3]
    kind = "inductor" if sum(clear) * 2 > len(clear) else "capacitor"
    turn = None
    # Where it stops being what it is: the reactance passes zero, slowly for a capacitor, by way of a peak for a coil.
    for i in range(1, n):
        if (z[i - 1].imag > 0) != (z[i].imag > 0) and (z[i - 1].imag > 0) == (kind == "inductor"):
            a, b = z[i - 1], z[i]
            if kind == "inductor":       # follow the admittance: it goes through zero in a straight line
                ya, yb = (1 / a).imag, (1 / b).imag
                turn = xs[i - 1] + (xs[i] - xs[i - 1]) * (-ya) / (yb - ya) if yb != ya else xs[i]
            else:
                turn = xs[i - 1] + (xs[i] - xs[i - 1]) * (-a.imag) / (b.imag - a.imag)
            break
    usable = [i for i in range(n) if (z[i].imag > 0) == (kind == "inductor") and (turn is None or xs[i] < turn * 0.4)] or [0]
    k = min(usable, key=lambda i: abs(math.log(max(1e-6, size[i]) / rf.Z0)))
    near = [i for i in usable if abs(i - k) <= 3]
    bend = (lambda f: 1 - (f / turn) ** 2) if turn else (lambda f: 1.0)
    w = [math.tau * xs[i] for i in near]
    if kind == "inductor":
        value, unit = rf.median([z[i].imag / q * bend(xs[i]) for i, q in zip(near, w)]), "H"
    else:
        value, unit = rf.median([-1 / (q * z[i].imag) * bend(xs[i]) for i, q in zip(near, w)]), "F"
    esr = rf.median([z[i].real for i in near])
    q = abs(z[k].imag) / esr if esr > 0 else math.inf
    if value <= 0 or (unit == "F" and value < 0.15e-12):
        return {"kind": "open", "title": "Nothing is connected", "says": "All there is to measure is the stray capacitance of the fixture. Put the part in it."}
    if (unit == "H" and value < 0.15e-9) or (unit == "F" and size[k] < 0.05):
        return {"kind": "short", "title": "A short", "says": "Next to nothing at every frequency: a wire, a very big capacitor, or a part that has failed."}
    sure = esr > 0.004 * (rf.Z0 + size[k] ** 2 / rf.Z0)     # under half a percent of what comes back is calibration, not the part
    out = {"kind": kind, "value": value, "unit": unit, "f": xs[k], "q": min(q, 9999.0) if sure else None, "esr": esr if sure else None, "srf": turn, "size": size[k],
           "title": f"{'An inductor' if kind == 'inductor' else 'A capacitor'} of {rf.si(value, unit)}"}
    out["says"] = f"Measured at {rf.about(xs[k])}, where it is {rf.si(size[k], chr(0x3a9))}. "
    if turn:
        out["says"] += f"At {rf.about(turn)} it resonates with its own stray {'capacitance' if kind == 'inductor' else 'inductance'}, and above that it is a{' capacitor' if kind == 'inductor' else 'n inductor'}."
    else:
        out["says"] += "It does not resonate within this sweep."
    if size[k] > 2500 or size[k] < 1:
        out["warn"] = ("Its impedance is far above 50 ohm over the whole sweep, so the value is rough. Sweep higher, or use the series fixture." if size[k] > 2500 else
                       "Its impedance is far below 50 ohm over the whole sweep, so the value is rough. Sweep lower for a big capacitor or higher for a small coil, or use the shunt fixture.")
    return out


def resistance(z: list[complex]) -> list[float | None]:
    """The resistive part where it can be told from the error of the calibration, and None where it cannot."""
    return [v.real if v.real > 0.004 * (rf.Z0 + abs(v) ** 2 / rf.Z0) else None for v in z]


def crystal(freqs: list[float], s21: list[complex]) -> dict:
    """A quartz crystal between the ports: its two resonances and what it is made of (IEC 60444 in spirit).

    At the series resonance fs the crystal is a small resistance Rm, and the signal dips to it. The 3 dB width there
    is that of Lm with everything in the loop, Rm and both 50 ohm ports. Just above, at fp, it blocks.
    """
    g = [rf.db(v) for v in s21]
    xs = [float(f) for f in freqs]
    n = len(g)
    top = max(range(n), key=lambda i: g[i])
    if top in (0, n - 1) or g[top] < -45:
        return {"kind": "none", "title": "No resonance here", "says": "Sweep around the frequency printed on the crystal, with the crystal between port 1 and port 2."}
    fs, peak = rf.vertex(xs, g, top)
    lo, hi = rf.crossing(xs, g, peak - 3, top, -1), rf.crossing(xs, g, peak - 3, top, 1)
    after = [i for i in range(top, n)]
    bottom = min(after, key=lambda i: g[i])
    fp = rf.vertex(xs, g, bottom)[0] if bottom < n - 1 and g[bottom] < peak - 20 else None
    out = {"kind": "crystal", "fs": fs, "fp": fp, "loss": -peak, "title": f"A crystal at {rf.hertz(fs)}", "f": fs}
    step = xs[1] - xs[0]
    inside = (hi - lo) / step if lo and hi else 0
    if not lo or not hi or inside < 4:
        b = max(200.0, (hi - lo) if lo and hi else 3 * step)
        out["wants"] = {"start": round(fs - 12 * b), "stop": round(max(fs + 12 * b, (fp or 0) + 4 * b if fp and fp - fs < 60 * b else 0))}
        out["says"] = "Looking closer: its resonance is narrower than this sweep can show."
        return out
    rm = max(0.0, 2 * rf.Z0 * (10 ** (-peak / 20) - 1))
    lm = (2 * rf.Z0 + rm) / (math.tau * (hi - lo))
    cm = 1 / ((math.tau * fs) ** 2 * lm)
    out.update(rm=rm, lm=lm, cm=cm, bandwidth=hi - lo, q=math.tau * fs * lm / rm if rm > 0.5 else None)
    if fp and fp > fs:
        out["c0"] = cm / ((fp / fs) ** 2 - 1)
    out["says"] = f"Its series resistance is {rf.si(rm, chr(0x3a9))}" + (", and its Q about " + f"{out['q']:,.0f}".replace(",", " ") if out["q"] else "") + "."
    return out


# Cables -------------------------------------------------------------------------------------------

def cable(freqs: list[float], s11: list[complex], vf: float, window: str = "normal", kind: dict | None = None, known: float | None = None, at: float | None = None) -> dict:
    """Where the cable ends, what lies on the way, its loss and its impedance."""
    got = tdr.echo(freqs, s11, window)
    dt = got["t"]
    fine = tdr.resolution(freqs[-1], vf, window)
    found = tdr.peaks(freqs, got, window, vf)
    z = tdr.profile(got["step"])
    out: dict = {"vf": vf, "resolution": fine, "reach": rf.C * vf / 2 / freqs[0], "places": [], "end": None, "length": None, "loss": None, "impedance": None}
    plug = [p for p in found if p["m"] < fine * 0.75]
    far = [p for p in found if p["m"] >= fine * 0.75]
    strong = max(far, key=lambda p: abs(p["size"])) if far else None
    if plug and abs(plug[0]["size"]) > 0.6:
        opened = plug[0]["size"] > 0
        out.update(title="No cable on the plug" if opened else "A short right at the plug", kind="plug", says="Everything comes back at the plug itself. " + ("Screw the cable onto port 1." if opened else "Look for a stray strand of the shield in it."))
        return _curves(out, got, z, vf, 1.0)
    if not strong:
        out.update(kind="matched", title="No end found", says=f"Nothing comes back from the first {rf.C * vf / 2 / freqs[0] * 0.8:.0f} m or so. The cable ends in something that takes the power, such as a load or a good antenna. Take that off to measure the length.")
        return _curves(out, got, z, vf, out["reach"] * 0.8)
    # The end is the strongest echo. What comes after it has been there and back more than once.
    end = strong
    for p in far:
        if p["m"] < end["m"] and abs(p["size"]) > 0.8 * abs(end["size"]):
            end = p
            break
    if known and end["m"]:
        out["vf_found"] = known * vf / end["m"]           # the speed that makes this echo fit the length given
    m, opened = end["m"], end["size"] > 0
    out.update(kind="open" if opened else "short", length=m, end={"m": m, "size": end["size"]})
    before = [p for p in found if fine * 0.75 <= p["m"] < m - fine * 0.75]
    h, taken = got["impulse"], -1.0
    for p in before:
        r, place = p["size"], p["m"]
        if place <= taken:
            continue
        # A crushed spot is a little capacitor and a loose plug a little coil, and the echo of either is a pair of
        # peaks, one each way. It is one spot, between the two.
        half = int(1.7 * fine / tdr.metres(dt, vf)) + 1
        other = max(range(max(0, p["i"] - half), min(len(h), p["i"] + half)), key=lambda k: -h[k] * r)
        if h[other] * r < 0 and abs(h[other]) > 0.45 * abs(r):
            second = tdr.metres(other * dt, vf)
            r = r if second > place else -r                # the one that comes first tells which kind it is
            place, taken = (place + second) / 2, max(place, second) + fine * 0.3
        out["places"].append({"m": place, "size": r, "says": ("The impedance goes up here: a loose plug, a damaged shield, or a piece of 75 ohm cable." if r > 0 else "The impedance goes down here: water, a crushed spot, or a T piece.")})
    span = [v for k, v in enumerate(z) if max(fine * 1.2, m * 0.1) < tdr.metres(k * dt, vf) < m - max(fine * 1.2, m * 0.2)]
    if len(span) >= 3:
        out["impedance"] = rf.median(span)
    each = max(3, round(rf.C * vf / (2 * m) / freqs[0]))        # points in one ripple of the cable's own echo
    if abs(end["size"]) > 0.05:
        raw = [max(0.0, rf.return_loss(g) / 2) for g in s11]
        mean = rf.smooth(raw, each)
        k1, k2 = fit_loss(freqs, mean)
        f = at or freqs[-1]
        f = min(max(f, freqs[0]), freqs[-1] * 1.5)      # a little above the sweep the curve still knows
        lost = _loss(k1, k2, f)
        out["loss"] = {"f": f, "db": lost, "per100": lost / m * 100, "k1": k1, "k2": k2, "kept": 10 ** (-lost / 10)}
        if kind:
            book = cables.loss(kind, f, m)
            if book is not None:
                out["loss"]["book"] = book
    word = "open" if opened else "shorted"
    out["title"] = f"{m:.2f} m to the {'open end' if opened else 'short'}"
    out["says"] = f"The cable is {word} there" + (": that is its end if nothing is on it, or where it is broken." if opened else ": its end if you put a short on it, or where the shield touches the middle.")
    if out["places"]:
        n = len(out["places"])
        out["says"] += f" On the way there {'is 1 spot' if n == 1 else f'are {n} spots'} worth a look, the first at {out['places'][0]['m']:.2f} m."
    return _curves(out, got, z, vf, m * 1.18 + 2 * fine)


def _loss(k1: float, k2: float, f: float) -> float:
    return max(0.0, k1 * math.sqrt(f / 1e6) + k2 * f / 1e6)


def fit_loss(freqs: list[float], db: list[float]) -> tuple[float, float]:
    """k1 sqrt(f) + k2 f through the points, f in MHz: how skin effect and dielectric make a cable's loss grow."""
    a = b = c = p = q = 0.0
    for f, y in zip(freqs, db):
        m = f / 1e6
        r = math.sqrt(m)
        a += m
        b += m * r
        c += m * m
        p += r * y
        q += m * y
    det = a * c - b * b
    if abs(det) < 1e-12:
        return 0.0, 0.0
    k1, k2 = (p * c - q * b) / det, (a * q - b * p) / det
    if k1 < 0:
        return 0.0, q / c
    if k2 < 0:
        return p / a, 0.0
    return k1, k2


def _curves(out: dict, got: dict, z: list[float], vf: float, upto: float, most: int = 600) -> dict:
    """The echo and the impedance against distance, for the page."""
    dt = got["t"]
    n = max(16, min(len(z), int(upto / tdr.metres(dt, vf)) + 2))
    step = max(1, n // most)
    out["curve"] = {"m": [round(tdr.metres(k * dt, vf), 4) for k in range(0, n, step)], "echo": [round(got["impulse"][k], 4) for k in range(0, n, step)], "z": [round(z[k], 2) for k in range(0, n, step)]}
    return out


# Cutting an antenna to length ---------------------------------------------------------------------

KINDS = {"whip": ("Whip, a quarter wave", 0.25), "dipole": ("Dipole, both halves", 0.5), "long": ("Whip, five eighths", 0.625)}


def trim(target: float, tuned: float, swr_here: float, kind: str, length: float | None, history: list[dict], inches: bool = False) -> dict:
    """How much to cut now. Lengths in metres. history: [{"f", "cut"}], oldest first, before this measurement.

    A wire's frequency goes as one over its length. So length * f0 / target is the right length, and what is over is the
    cut. When earlier cuts have shown how far each millimetre really moves it, that is used instead. Only part of it is
    ever asked for: a cut cannot be taken back.
    """
    off = tuned / target - 1
    guess = length or KINDS[kind][1] * 0.95 * rf.C / tuned
    say = _inches if inches else _mm
    out = {"tuned": tuned, "target": target, "off": off, "length": guess, "measured": bool(length), "cut": 0.0, "whole": 0.0, "done": False}
    last = history[-1] if history else None
    moved = tuned / last["f"] - 1 if last and last.get("cut") else None
    if abs(off) <= 0.005 or (abs(off) <= 0.012 and swr_here <= 1.3):
        out.update(done=True, title="On frequency", says=f"Tuned to {rf.hertz(tuned)}, with an SWR of {swr_text(swr_here)} at {rf.hertz(target)}. Stop cutting.")
        return out
    if off > 0:
        short = guess * off
        out.update(title="Too short: do not cut", says=f"It is tuned to {rf.hertz(tuned)}, above {rf.hertz(target)}, so it is about {say(round(short, 3))} too short. Pull it out of its holder a little, or start again with a longer wire.", whole=-short)
        return out
    whole = guess * (1 - tuned / target)
    used = "length"
    if moved is not None:
        if moved < 0.0005:
            out.update(title="The last cut changed nothing", says="Its frequency did not move after the last cut. Check that this is the part that sends, and that nothing has touched the antenna or its cable.", stuck=True)
            return out
        each = math.log(tuned / last["f"]) / last["cut"]                  # per metre
        learnt = math.log(target / tuned) / each
        if 0.3 * whole < learnt < 3 * whole:
            whole, used = learnt, "cuts"
    if whole < 0.0006:
        out.update(done=True, title="As near as a cutter gets", says=f"Tuned to {rf.hertz(tuned)}, with an SWR of {swr_text(swr_here)} at {rf.hertz(target)}. What is left is less than a cutter can take off: stop here.")
        return out
    part = 0.85 if used == "cuts" else 0.7
    cut = whole * part
    cut = max(0.0005, math.floor(cut * 2000) / 2000)                      # half millimetres, rounded to the safe side
    out.update(cut=cut, whole=whole, used=used, title=f"Cut {say(cut)}", says=f"It is tuned to {rf.hertz(tuned)} and is about {say(round(whole, 3))} too long for {rf.hertz(target)}. "
               + ("Going by how far the last cut moved it, " if used == "cuts" else "To be safe, ") + f"take off {part * 100:.0f} % of that, then measure again."
               + (" From both halves together: half on each side." if kind == "dipole" else ""))
    return out


def _inches(m: float) -> str:
    return f"{m / 0.0254:.2f} in"


def _mm(m: float) -> str:
    v = m * 1000
    return f"{v:.0f} mm" if v >= 10 or v == int(v) else f"{v:.1f} mm"
