"""What the picture shows, in a sentence, what it most likely is, and what to look at next.

Written for somebody who has never used an oscilloscope: they know what they connected the probe to, not what 'a duty of
50 %' would look like. So: what it is, the numbers that matter, a guess with its reason, one next step."""

from __future__ import annotations

import math

BUSES = {"i2c": "I2C", "spi": "SPI", "uart": "Serial"}      # also decode.NAMES, which needs numpy
RAILS = (1.8, 2.5, 3.3, 5.0, 9.0, 12.0, 19.0, 24.0)
LOGIC = (1.2, 1.8, 2.5, 3.3, 5.0, 12.0, 24.0)


def si(v: float, unit: str, digits: int = 3) -> str:
    """0.00333 V as 3.33 mV."""
    if not math.isfinite(v):
        return "--"
    a = abs(v)
    if a < 1e-12:
        return f"0 {unit}"
    for size, letter in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "\u00b5"), (1e-9, "n")):
        if a >= size * 0.9995:
            v, unit = v / size, letter + unit
            break
    else:
        v, unit = v / 1e-9, "n" + unit
    v = float(f"{v:.{digits}g}")               # 99.996 becomes 100 before its places are counted
    whole = len(str(int(abs(v)))) if abs(v) >= 1 else 1
    return f"{v:.{max(0, digits - whole)}f} {unit}"


def volts(v: float) -> str:
    return si(v, "V", 3 if abs(v) >= 1 else 2)


def near(v: float, table, by: float = 0.06):
    best = min(table, key=lambda r: abs(r - v))
    return best if abs(best - v) <= by * best else None


def _next(label: str, go: str, **more) -> dict:
    return {"label": label, "go": go, **more}


def describe(m: dict, bits: dict | None = None, ch: int = 0, probe: int = 1, rate: float = 0.0) -> dict:
    """{"title", "text", "next": [{"label", "go"}], "kind"} for one channel's measurements (measure.measure). bits is a
    decoded guess (decode.guess), looked for only when the signal has two levels and no even rhythm."""
    v = m["v"]
    if not v:
        return {"title": "Nothing to see yet.", "text": "", "next": [], "kind": "none"}
    hint = ""
    if probe == 10 and v["max"] - min(0, v["min"]) > 11 and near(v.get("high", v["mean"]) / 10, (3.3, 5.0), 0.04):
        hint = " If that is ten times too much, the switch on the probe stands at x1."
    if probe == 1 and near(v.get("high", v["mean"]) * 10, (3.3, 5.0), 0.03):
        hint = " If that is ten times too little, the switch on the probe stands at x10."
    if m.get("clipped"):
        return {"title": "The signal is larger than this range can hold.",
                "text": "The top or the bottom is cut off, so the numbers are wrong. Set the probe to x10, on the probe and here." if probe == 1
                else "The top or the bottom is cut off, so the numbers are wrong. Make volts/div larger.",
                "next": [_next("Probe Settings", "channel")], "kind": "clipped"}
    if m.get("quiet"):
        dc = v["mean"]
        if abs(dc) < 0.03 * probe + 2 * abs(v.get("vpp", 0)):
            return {"title": f"A flat line at 0 V{'' if ch == 0 else ' on channel 2'}.",
                    "text": "The probe is on ground, the circuit is off, or the tip does not touch. Touch the tip with a finger: hum shows that the probe works.",
                    "next": [_next("Check the Probe", "probe")], "kind": "nothing"}
        rail = near(dc, RAILS)
        return {"title": f"A steady {volts(dc)}.", "text": (f"That is what a {rail:g} V supply gives. " if rail else "") + "To see how clean it is, run the ripple test." + hint,
                "next": [_next("Supply Ripple Test", "ripple")], "kind": "dc"}
    freq, high, low, vpp = v.get("freq"), v["high"], v["low"], v["vpp"]
    if bits and bits["kind"] in ("i2c", "spi"):
        return {"title": f"{BUSES[bits['kind']]} traffic, up to {volts(high)}.", "text": bits["result"]["says"], "next": [_next("Decode It", "decode")], "kind": bits["kind"]}
    level = f"{volts(high)} high" if abs(low) < 0.08 * abs(high - low) else f"{volts(low)} to {volts(high)}"
    ring = f" It rings by {volts(m['ring'])} at the edges." if m.get("ring", 0) > 0.05 * (high - low) and m["rests"] else ""

    if freq and m["steady"]:
        hz, duty = si(freq, "Hz"), v.get("duty")
        mains = next((f for f in (50, 60) if abs(freq - f) < 0.015 * f), None)
        if abs(v["mean"]) > 1.0 * probe ** 0.3 and vpp < 0.12 * abs(v["mean"]):
            kind = ("Most likely the ripple of a switching supply." if 2e4 <= freq <= 5e6 else
                    "Twice the mains frequency: ripple from a rectifier." if near(freq, (100, 120), 0.02) else "")
            return {"title": f"{volts(v['mean'])} with {volts(vpp)} of ripple at {hz}.", "text": (kind + " The ripple test shows it properly and says whether it is too much.").strip(),
                    "next": [_next("Supply Ripple Test", "ripple")], "kind": "ripple"}
        if mains and not m["rests"]:
            return {"title": f"A {mains} Hz wave, {volts(vpp)} peak to peak.",
                    "text": "This is most likely hum from the mains, picked up through the air. The probe is not connected to anything, or its ground clip is not.",
                    "next": [_next("Audio Hum Test", "hum")], "kind": "hum"}
        if m["rests"]:
            return _square(v, m, hz, duty, level, ring, hint)
        if m.get("fast"):
            what = _crystal(freq)
            return {"title": f"A fast signal, {volts(vpp)} peak to peak, {hz}.", "text": f"Too fast for this scope to show whether it is round or square.{f' Most likely {what}.' if what else ''}{hint}",
                    "next": [_next("Is This Clock Running", "clock")], "kind": "fast"}
        crest = m.get("crest", 0)
        if 1.33 <= crest <= 1.6 or (crest < 1.75 and vpp < 0.6):
            text = "A tone you could hear." if 20 <= freq <= 16000 else "An oscillator or a radio signal gives this." if freq > 1e5 else ""
            return {"title": f"A sine wave, {volts(vpp)} peak to peak, {hz}.", "text": (text + " The spectrum shows how clean it is." + hint).strip(),
                    "next": [_next("Spectrum", "spectrum")], "kind": "sine"}
        if 2e4 <= freq <= 5e6 and vpp < 0.5 * probe and crest > 1.6:
            return {"title": f"{volts(vpp)} peak to peak at {hz}.", "text": "Small, fast and with spikes: most likely the ripple of a switching supply, seen without its steady voltage.",
                    "next": [_next("Supply Ripple Test", "ripple")], "kind": "ripple"}
        if 1.6 < crest <= 1.85:
            return {"title": f"A triangle or saw-tooth wave, {volts(vpp)} peak to peak, {hz}.", "text": "Regulators and motor drivers make this at their coils and capacitors." + hint,
                    "next": [_next("Spectrum", "spectrum")], "kind": "triangle"}
        return {"title": f"A repeating signal, {volts(vpp)} peak to peak, {hz}.", "text": "It is neither square nor a sine. The spectrum shows what it is made of." + hint,
                "next": [_next("Spectrum", "spectrum")], "kind": "complex"}

    if m["rests"] and m["edges"] >= 4:
        if bits and bits["kind"] == "uart":
            got = bits["result"]
            text = got["text"].replace("\n", " ").strip()
            text = text[:40] + ("\u2026" if len(text) > 40 else "")
            sample = f" It says \u201c{text}\u201d." if got["readable"] > 0.85 and len(text) > 2 else ""
            return {"title": f"Serial data at {got['baud']} baud, {level}.", "text": f"Pulses of a common length without an even rhythm: a serial line.{sample}",
                    "next": [_next("Read the Text", "decode")], "kind": "uart"}
        return {"title": f"A digital signal, {level}, without an even rhythm.", "text": "Data of some kind. Stop on a burst and decode it, or look at the shortest pulse to find its speed." + ring,
                "next": [_next("What Baud Rate Is This", "baud"), _next("Decode It", "decode")], "kind": "digital"}
    if m["edges"] < 4 and (m["rests"] or m["edges"]):
        return {"title": f"A signal between {volts(low)} and {volts(high)} that changes slowly.", "text": "Less than two periods are in the picture. Make time/div larger, or press Auto.",
                "next": [_next("Auto", "auto")], "kind": "slow"}
    return {"title": f"Noise, or a signal without a rhythm, {volts(vpp)} peak to peak.",
            "text": f"Around {volts(v['mean'])}. Check that the ground clip is connected, and look at the spectrum for something that stands out." + hint,
            "next": [_next("Spectrum", "spectrum")], "kind": "noise"}


def _crystal(freq: float) -> str:
    if abs(freq - 32768) < 130:
        return "a watch crystal"
    return "a crystal oscillator, or a clock made from one" if freq >= 1e6 and near(freq / 1e6, (1, 2, 4, 8, 10, 12, 16, 20), 0.004) else ""


def _square(v: dict, m: dict, hz: str, duty: float | None, level: str, ring: str, hint: str) -> dict:
    freq, width = v["freq"], v.get("width", 0)
    moving = m.get("duties", 0) > 0.01
    if 40 <= freq <= 400 and 0.0004 <= width <= 0.0026 and duty and duty < 60 and abs(freq - 400) > 1:
        return {"title": f"A servo signal: {width * 1e3:.2f} ms long, {hz}, {level}.",
                "text": "The length of the pulse is the position: 1.0 ms is one end, 1.5 ms the middle, 2.0 ms the other end." + hint,
                "next": [_next("PWM to a Fan or Servo", "pwm")], "kind": "servo"}
    if duty is not None and (abs(duty - 50) > 3 or moving):
        fan = " A four-wire fan is told its speed at this frequency." if 21e3 <= freq <= 28e3 else ""
        return {"title": f"PWM at {hz}, {duty:.0f} % duty, {level}.",
                "text": ("The duty moves. " if moving else "") + f"On average that is {volts(v['mean'])}.{fan}{ring}{hint}",
                "next": [_next("PWM to a Fan or Servo", "pwm")], "kind": "pwm"}
    what = _crystal(freq)
    text = f"This is {what}." if what else "At 1.00 kHz it could be the scope's own test output." if abs(freq - 1000) < 5 and 1.5 < v["high"] < 3.6 else ""
    return {"title": f"A square wave, {level}, {hz}, {duty if duty is not None else 50:.0f} % duty.{ring}", "text": (text + hint).strip(),
            "next": [_next("Is This Clock Running", "clock")], "kind": "square"}
