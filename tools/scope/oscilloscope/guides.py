"""The guided tests: what to connect, how the scope sets itself, and a verdict in words that is worked out again with every
picture. A verdict says "cannot tell" when the measurement could not have shown the fault."""

from __future__ import annotations

import math

from . import hantek
from .rules import DEFAULTS, ToolError, choice, number, sound
from .words import si, volts

LIST = [
    {"id": "ripple", "title": "Supply Ripple", "icon": "plug", "text": "How clean a supply is, against a limit",
     "why": "A supply that is not smooth makes boards restart, radios deaf and audio hum. This measures what is left on top of the steady voltage.",
     "steps": [["Load the supply", "Measure with the circuit running. A supply with nothing to do looks clean."],
               ["Put a capacitor in the way", "0.1 to 1 \u00b5F, rated above the supply's voltage, between the probe's tip and the supply. It keeps the steady voltage out, and the scope can look closely. Set the probe to x1."],
               ["Use the ground spring", "Take the hat and the clip off the probe. The spring from the probe's bag goes on the ring behind the tip, and touches ground right beside the supply's output. The long clip lead catches spikes of its own."]]},
    {"id": "clock", "title": "Is This Clock Running", "icon": "clock", "text": "A crystal, an oscillator or a clock line",
     "why": "A processor without its clock does nothing at all. This finds the clock, its frequency and whether it swings far enough.",
     "steps": [["Set the probe to x10", "On the probe and here. At x1 its cable is enough to stop a crystal."],
               ["Touch the crystal's output leg", "Try both legs: one swings more. The clip goes on ground."]]},
    {"id": "baud", "title": "What Baud Rate Is This", "icon": "terminal", "text": "The speed and format of a serial line, and what it says",
     "why": "Finds the speed from the shortest pulse, tries the formats, and shows the text, so you can set a terminal to it.",
     "steps": [["Connect to TX and ground", "The line that sends. A ground pin beside it gets the clip."],
               ["Make it talk", "Restart the board: most print something then."]]},
    {"id": "pwm", "title": "PWM to a Fan or Servo", "icon": "gauge", "text": "Whether the control signal is one the part understands",
     "why": "Fans, servos and speed controllers each want their own frequency and pulse length. This says what is there and what it asks for.",
     "steps": [["Connect to the control wire", "Of a fan it is the fourth wire, often blue. Of a servo it is the white, yellow or orange one."],
               ["5 V needs x10", "Set the probe to x10, on the probe and here."]]},
    {"id": "hum", "title": "Audio Hum", "icon": "volume", "text": "Which kind of hum, and where it comes from",
     "why": "Hum at the mains frequency and hum at twice that have different causes and different cures.",
     "steps": [["Connect to the signal", "At the amplifier's input, or the output of whatever plays. The clip goes on the signal's own ground."],
               ["Play nothing", "What is left is the hum and the noise."]]},
    {"id": "probe", "title": "Probe and Test Output", "icon": "target", "text": "Checks the probe on the scope's own 1 kHz output, and helps to trim it",
     "why": "A x10 probe has a small screw that has to be set to the scope it is used with. Set wrong, every edge and every height above a few kHz is wrong.",
     "steps": [["Hook the probe on the test output", "The two metal loops on the front of the scope: tip on the one with the square wave, clip on the other."],
               ["Turn the screw", "In the probe's plug or handle, with a plastic screwdriver, until the tops are flat."]]},
]
IDS = {g["id"]: g for g in LIST}
RAILS = (1.8, 3.3, 5.0, 9.0, 12.0, 24.0, 48.0)


def _said(tone: str, title: str, text: str, rows: list | None = None) -> dict:
    return {"tone": tone, "title": title, "text": text, "rows": rows or []}


class Test:
    """One guided test that is going on. before is how the scope was set, to go back to."""

    def __init__(self, ident: str, options: dict, tool) -> None:
        self.guide = IDS[choice(ident, tuple(IDS), "The test")]
        self.id, self.before = ident, tool.settings
        self.channel = choice(options.get("channel", 0), (0, 1), "The channel")
        self.options = getattr(self, f"_{ident}_options")(options)
        self.verdict = _said("", "Measuring", "")
        self.began = tool.clock()

    def view(self) -> dict:
        return {"id": self.id, "options": self.options, "channel": self.channel, "verdict": self.verdict}

    def settings(self, now: dict) -> dict:
        """How the scope is set for it."""
        s = sound({**now, "ch": [dict(c) for c in now["ch"]]})
        for i in (0, 1):
            s["ch"][i]["on"] = i == self.channel
        s["trigger"].update(source=self.channel, kind="rise", mode="auto", level=0.0)
        s.update(pos=0.0, acquire="peak", sampling="auto")
        getattr(self, f"_{self.id}_setup")(s, s["ch"][self.channel])
        return sound(s)

    def judge(self, capture, measured: dict, tool) -> None:
        m = measured.get(str(self.channel))
        if not m or not m["v"]:
            return
        if m.get("clipped"):
            self.verdict = _said("bad", "The signal is too large", "It goes past what the scope can take. Take the probe off, set it to x10 on the probe and here, and try again.")
            return
        self.verdict = getattr(self, f"_{self.id}_judge")(m, capture, tool)

    # ---------- Ripple ----------

    def _ripple_options(self, o: dict) -> dict:
        rail = number(o.get("rail", 5.0), 0.5, 60, "The supply's voltage")
        limit = o.get("limit")
        return {"rail": rail, "limit": number(limit, 0.001, 5, "The limit") if limit is not None else round(rail * 0.01, 4), "how": choice(o.get("how", "cap"), ("cap", "direct"))}

    def _ripple_setup(self, s: dict, c: dict) -> None:
        o = self.options
        if o["how"] == "cap":
            c.update(probe=1, coupling="dc", pos=0.0)
            c["vdiv"] = next((v for v in (0.02, 0.05, 0.1, 0.2) if v * 4 >= o["limit"] * 1.2), 0.2)
        else:
            c.update(probe=1 if o["rail"] < 4.6 else 10, coupling="nodc", pos=0.0)
            c["vdiv"] = 0.05 * c["probe"]
        s["tdiv"] = 1e-3

    def _ripple_judge(self, m: dict, capture, tool) -> dict:
        import numpy as np
        from . import spectrum
        o, ch = self.options, self.channel
        step = abs(capture.k[ch])
        lo, hi = capture.span
        a, b = max(lo, hi - 1_200_000), hi
        x = capture.take(ch, a, b)
        size = x.size
        if size < 2000:
            return self.verdict
        group = max(1, int(capture.rate * 0.5e-6))
        n = size // group
        # The slow part, without spikes: half a microsecond at a time, which also makes finer steps of the converter's.
        smooth = np.ascontiguousarray(x[:n * group]).reshape(n, group).mean(1, dtype=np.float32) * step
        ripple = float(np.percentile(smooth, 99.9) - np.percentile(smooth, 0.1))
        whole = float(int(x.max()) - int(x.min())) * step
        got = spectrum.amounts(x[:262144].astype(np.float32) * step, capture.rate, 2e6)
        peak = [p for p in spectrum.peaks(*got)[:1] if p["rms"] * 2.8 > 0.7 * step] if got else []       # not one of the noise
        slow = spectrum.amounts(x.astype(np.float32) * step, capture.rate, 2000.0)
        hum = [p for p in spectrum.peaks(*slow) if any(abs(p["hz"] - f) < max(8.0, 1.5 * slow[1]) for f in (100, 120))] if slow else []
        shares = o["limit"] / step
        at = f" at {si(peak[0]['hz'], 'Hz')}" if peak else ""
        rows = [["Ripple", volts(ripple) + " peak to peak"], ["With the spikes", volts(whole)], ["Limit", volts(o["limit"])], ["One step of the scope", volts(step)]]
        if peak:
            rows.insert(2, ["Strongest at", si(peak[0]["hz"], "Hz")])
        if shares < 4:
            better = ("Put a 0.1 to 1 \u00b5F capacitor between the tip and the supply, and choose With a Capacitor." if o["how"] == "direct" else "Choose a larger limit, or a scope with more bits.")
            return _said("warn", "This way it cannot tell", f"One step of the scope is {volts(step)} here, too coarse for a limit of {volts(o['limit'])}. {better}", rows)
        if m.get("quiet") and ripple < 2.2 * step and whole < 16 * step and not peak:
            return _said("warn", "Nothing but the scope's own noise", "Either the supply is very clean, or the probe does not touch it. Touch the tip with a finger: hum has to appear.", rows)
        source = " Most of the slow part is at twice the mains frequency: a rectifier's capacitor is getting old or is too small." if hum and hum[0]["rms"] > 0.25 * ripple / 2.8 else ""
        if ripple > o["limit"]:
            return _said("bad", f"Fail: {volts(ripple)} of ripple", f"That is over the limit of {volts(o['limit'])}{at}. Look at the output capacitors first.{source}", rows)
        if whole > 1.5 * o["limit"]:
            return _said("warn", f"Ripple passes at {volts(ripple)}, the spikes do not", f"Spikes reach {volts(whole)}. With the ground spring instead of the clip lead they are often much smaller. If they stay, they are real.{source}", rows)
        return _said("ok", f"Pass: {volts(ripple)} of ripple{at}", f"Under the limit of {volts(o['limit'])}.{source}", rows)

    # ---------- Clock ----------

    def _clock_options(self, o: dict) -> dict:
        want = o.get("hz")
        return {"hz": number(want, 1, 20e6, "The frequency") if want is not None else None}

    def _clock_setup(self, s: dict, c: dict) -> None:
        c.update(probe=10, coupling="dc", vdiv=1.0, pos=-2.0)
        s["trigger"]["level"] = 1.0
        want = self.options["hz"]
        s["tdiv"] = min(5e-6, max(1e-7, 0.5 / want)) if want and want > 1e5 else (0.5 / want if want else 5e-7)

    def _clock_judge(self, m: dict, capture, tool) -> dict:
        v, want = m["v"], self.options["hz"]
        if m.get("quiet") or "freq" not in v:
            return _said("bad", "No clock here", f"The line stands still at {volts(v['mean'])}. Try the crystal's other leg, and check that the board has power. Some processors stop their clock while they sleep.")
        rows = [["Frequency", si(v["freq"], "Hz", 5)], ["Swing", volts(v["vpp"])], ["From", f"{volts(v['low'])} to {volts(v['high'])}"]]
        if not m["steady"]:
            return _said("warn", "Something moves, but not evenly", "This is not a clock, or the probe barely touches. Hold it still, and check the clip.", rows)
        if v["freq"] < 100 and not m["rests"]:
            return _said("bad", "Only hum", "What is here comes from the mains, through the air. The clock is not running, or the tip is not on it.", rows)
        note = " A scope that ends at 20 MHz shows it smaller and rounder than it is." if v["freq"] > 8e6 else ""
        if want:
            off = (v["freq"] - want) / want
            rows.append(["Off by", f"{off * 100:+.2f} %"])
            if abs(off) > 0.01:
                return _said("bad", f"Running, but at {si(v['freq'], 'Hz', 4)}", f"{si(want, 'Hz', 4)} was expected. It may be another clock, or a crystal running at the wrong harmonic.{note}", rows)
        if v["vpp"] < 0.4:
            return _said("warn", f"Running at {si(v['freq'], 'Hz', 4)}, but weakly", f"Only {volts(v['vpp'])} of swing. It may not start when cold. Check the two small capacitors at the crystal.{note}", rows)
        return _said("ok", f"Running at {si(v['freq'], 'Hz', 4)}", f"It swings {volts(v['vpp'])}.{note} The scope's own clock is good to about 0.01 %, so do not judge a crystal's exact frequency by it.", rows)

    # ---------- Baud ----------

    def _baud_options(self, o: dict) -> dict:
        return {}

    def _baud_setup(self, s: dict, c: dict) -> None:
        c.update(coupling="dc", vdiv=1.0 * c["probe"] if c["probe"] == 1 else 1.0, pos=-2.0)
        s["trigger"].update(level=1.4, kind="fall")
        s["tdiv"] = 1e-3

    def _baud_judge(self, m: dict, capture, tool) -> dict:
        got = tool.bits
        v = m["v"]
        if m.get("quiet") or m["edges"] < 6:
            idle = "It rests high, as a serial line does." if v["mean"] > 1.5 else "It rests at 0 V. A serial line rests high, so this may be the wrong pin, or the board is off."
            keep = self.verdict if self.verdict["title"].startswith("Serial") else None
            return keep or _said("warn", "Quiet right now", f"The line is at {volts(v['mean'])}. {idle} Make the board send something.")
        if not got or got["kind"] != "uart":
            return _said("warn", "Not serial, as far as it can tell", "The pulses do not fit into characters. It may be a clock, PWM or another bus.", [["Shortest rhythm", si(v.get("freq", 0), "Hz")]])
        r = got["result"]
        rows = [["Speed", f"{r['baud']} baud"], ["Format", r["format"]], ["Levels", f"{volts(v['low'])} and {volts(v['high'])}"], ["Characters", str(r["count"])]]
        text = r["text"].strip().replace("\n", " \u21b5 ")[:160]
        odd = " The idle level is low: RS-232 straight from a plug, or an inverted line. A 3.3 V adapter cannot read it." if r["inverted"] or v["low"] < -1 else ""
        if r["good"] < 0.8:
            return _said("warn", f"Perhaps {r['baud']} baud", f"But one character in {max(1, round(1 / max(0.01, 1 - r['good'])))} does not fit.{odd}", rows)
        return _said("ok", f"Serial, {r['baud']} baud, {r['format']}", (f"It says: {text}" if r["readable"] > 0.8 else "The bytes are not text.") + odd, rows)

    # ---------- PWM ----------

    def _pwm_options(self, o: dict) -> dict:
        return {"part": choice(o.get("part", "fan"), ("fan", "servo", "other"))}

    def _pwm_setup(self, s: dict, c: dict) -> None:
        c.update(probe=10, coupling="dc", vdiv=2.0, pos=-2.0)
        s["trigger"]["level"] = 1.5
        s["tdiv"] = 1e-5 if self.options["part"] == "fan" else 5e-3 if self.options["part"] == "servo" else 1e-3

    def _pwm_judge(self, m: dict, capture, tool) -> dict:
        v, part = m["v"], self.options["part"]
        if m.get("quiet") or "freq" not in v or "duty" not in v:
            full = v["mean"] > 2.5
            return _said("warn", f"No pulses: a steady {volts(v['mean'])}", ("Steadily high is full speed for a fan." if full else "Steadily low stops a fan, or nothing drives the wire.") if part == "fan"
                         else "There is no control signal on this wire.")
        rows = [["Frequency", si(v["freq"], "Hz")], ["Duty", f"{v['duty']:.0f} %"], ["Pulse", si(v["width"], "s")], ["High level", volts(v["high"])]]
        weak = f" The high level is only {volts(v['high'])}: many parts want 5 V, though most take 3.3 V." if v["high"] < 3.0 else ""
        if part == "fan":
            if 21e3 <= v["freq"] <= 28e3:
                return _said("ok", f"Good for a fan: {v['duty']:.0f} % speed", f"Four-wire fans want 25 kHz, and this is {si(v['freq'], 'Hz')}.{weak}", rows)
            return _said("bad", f"Wrong for a four-wire fan: {si(v['freq'], 'Hz')}", f"They want 21 to 28 kHz. At a low frequency many whine or run at full speed.{weak}", rows)
        if part == "servo":
            ms = v["width"] * 1e3
            if not 40 <= v["freq"] <= 400:
                return _said("bad", f"Wrong for a servo: {si(v['freq'], 'Hz')}", "A servo wants a pulse of 1 to 2 ms about 50 times a second.", rows)
            if 0.45 <= ms <= 2.6:
                degrees = (ms - 1.5) * 90
                return _said("ok", f"Good for a servo: {ms:.2f} ms", f"That asks for {abs(degrees):.0f} degrees {'to one side' if degrees > 0 else 'to the other side'} of the middle.{weak}" if abs(degrees) > 2
                             else f"That is the middle position.{weak}", rows)
            return _said("bad", f"The pulse is {ms:.2f} ms", "Outside the 0.5 to 2.5 ms a servo understands.", rows)
        return _said("ok", f"PWM at {si(v['freq'], 'Hz')}, {v['duty']:.0f} % duty", f"On average {volts(v['mean'])}.", rows)

    # ---------- Hum ----------

    def _hum_options(self, o: dict) -> dict:
        return {}

    def _hum_setup(self, s: dict, c: dict) -> None:
        c.update(probe=1, coupling="nodc", vdiv=0.1, pos=0.0)
        s["tdiv"] = 1e-2
        s["acquire"] = "smooth"

    def _hum_judge(self, m: dict, capture, tool) -> dict:
        import numpy as np
        from . import spectrum
        ch = self.channel
        lo, hi = capture.span
        x = capture.volts(ch, max(lo, hi - int(capture.rate * 0.6)), hi)
        got = spectrum.amounts(x, capture.rate, 1200.0)
        if not got or got[1] > 8 or x.size < capture.rate * 0.25:
            return _said("", "Listening", "This takes half a second.")
        rms, step = got

        def tone(hz: float) -> float:
            i = int(round(hz / step))
            return float(np.sqrt(np.sum(rms[max(0, i - 2):i + 3] ** 2) / 1.5))
        table = {f: [tone(f * n) for n in (1, 2, 3, 4, 5, 6)] for f in (50, 60)}
        mains = max(table, key=lambda f: sum(v * v for v in table[f]))
        parts = table[mains]
        single, double = math.hypot(parts[0], parts[2], parts[4]), math.hypot(parts[1], parts[3], parts[5])
        total = float(np.std(x))
        rows = [[f"At {mains} Hz and its odd multiples", volts(single)], [f"At {2 * mains} Hz and its multiples", volts(double)], ["Everything, RMS", volts(total)]]
        floor = 1.2 * abs(capture.k[ch]) / math.sqrt(12)
        size = max(single, double)
        if size < max(0.0005, floor):
            return _said("ok", "No hum", f"Under {volts(max(0.0005, floor))}, which is as small as the scope can see here. What you hear comes from somewhere after this point.", rows)
        level = 20 * math.log10(size / 0.316)
        loud = f"{volts(size)} RMS, {abs(level):.0f} dB {'below' if level < 0 else 'above'} the usual line level."
        if single >= double:
            return _said("bad" if level > -50 else "warn", f"Hum at {mains} Hz", f"{loud} This comes in from outside: a loop between two grounds, a cable without its shield, or an open input. Unplug the cables one by one; the one that ends the hum is the one.", rows)
        return _said("bad" if level > -50 else "warn", f"Hum at {2 * mains} Hz", f"{loud} This is made inside, by the power supply: twice the mains frequency is what a rectifier leaves. Look at the large capacitors.", rows)

    # ---------- Probe ----------

    def _probe_options(self, o: dict) -> dict:
        return {"probe": choice(o.get("probe", 10), (1, 10), "The probe")}

    def _probe_setup(self, s: dict, c: dict) -> None:
        c.update(probe=self.options["probe"], coupling="dc", vdiv=0.5, pos=-2.0)
        s["trigger"]["level"] = 1.0
        s["tdiv"] = 2e-4

    def _probe_judge(self, m: dict, capture, tool) -> dict:
        import numpy as np
        v, probe = m["v"], self.options["probe"]
        if m.get("quiet") or "freq" not in v:
            return _said("warn", "No square wave here", "Hook the tip on the scope's test output, the loop with the small square wave beside it.")
        if abs(v["freq"] - 1000) > 60 or not m["steady"]:
            return _said("warn", f"{si(v['freq'], 'Hz')} is not the test output", "The test output gives 1 kHz. Check where the tip is hooked.")
        ch = self.channel
        # One picture's worth, laid over itself period by period, takes the noise away.
        lo, hi = capture.span
        a, b = max(lo, int(capture.trig)), min(hi, int(capture.trig + 0.0009 * capture.rate))
        x = capture.volts(ch, a, b)
        half = int(capture.rate * 0.0005)
        if x.size < half:
            return self.verdict
        t = np.arange(half) / capture.rate
        early = float(np.mean(x[:half][(t > 8e-6) & (t < 40e-6)]))
        late = float(np.mean(x[:half][(t > 330e-6) & (t < 460e-6)]))
        base = v["low"] if m["rests"] else v["min"]
        height = late - base
        rows = [["Height", volts(height)], ["Right after the edge", f"{100 * (early - base) / height:.0f} %"], ["Frequency", si(v["freq"], "Hz")]]
        # The manual gives about 2 V for the output, so ten times that or a tenth is the switch, not the scope.
        if height > 8:
            return _said("bad", "The switch on the probe stands at x1", f"The test output is about 2 V, and this reads {volts(height)}. Move the switch to x10.", rows)
        if height < 0.6:
            return _said("bad", "The switch on the probe stands at x10", f"The test output is about 2 V, and this reads {volts(height)}. Move the switch to x1, or choose x10 here.", rows)
        off = 100 * (early - late) / height
        if probe == 1:
            return _said("ok", "The probe works", "At x1 there is nothing to trim. Choose x10 to trim the probe for the fast signals.", rows)
        if off > 2.5:
            return {**_said("warn", "Too much: turn the screw back", f"The corners stand {off:.0f} % above the top. Turn until the top is flat.", rows), "shape": "over"}
        if off < -2.5:
            return {**_said("warn", "Too little: turn the screw on", f"The corners are {-off:.0f} % too low, and the top climbs. Turn until it is flat.", rows), "shape": "under"}
        return {**_said("ok", "The probe is trimmed", "The top is flat. This holds for this probe on this channel: do the other one too.", rows), "shape": "flat"}


# ---------- Calibration ----------

def zero(tool) -> str:
    """With both probes on ground: where the converter's zero is, in each range, slow and fast."""
    import numpy as np
    found = {}
    for span in sorted(hantek.RANGES):
        for fast in (False, True):
            if fast:
                one, two = tool.quick(hantek.Setup(48e6, 1, [span, span])), tool.quick(hantek.Setup(24e6, 2, [span, span]))
                got = [one[0] if one else None, two[1] if two else None]
            else:
                got = tool.gather(hantek.Setup(4e6, 2, [span, span]), 0.05)
            for ch, x in enumerate(got):
                if x is None:
                    continue
                if np.ptp(x) > 24 and np.std(x) > 3:
                    raise ToolError(f"Channel {ch + 1} is not still. Put both probes on ground: the tip and the clip on the clip's loop of the test output.")
                mean = float(np.mean(x, dtype=np.float64))
                if abs(mean - hantek.ZERO) > 40:
                    raise ToolError(f"Channel {ch + 1} is not at 0 V. Put both probes on ground and try again.")
                found[f"{ch}/{span:g}/{'fast' if fast else 'slow'}"] = round(mean, 3)
    with tool.lock:
        mine = tool.cal.setdefault(tool.found["id"], {})
        mine["zero"], mine["at"] = found, tool.wall()
        tool.store.save("calibration", tool.cal)
    return "Done. Zero is now zero in every range."


def gain(ch: int, real: float):
    """With a known voltage on a channel: what the scope's reading has to be multiplied by, in every range that holds it."""
    def work(tool) -> str:
        import numpy as np
        probe = tool.settings["ch"][ch]["probe"]
        at_socket = abs(real) / probe
        fits = [r for r in sorted(hantek.RANGES) if 0.3 * r <= at_socket <= 0.95 * r]
        if not fits:
            raise ToolError(f"With a x{probe} probe, use a voltage between {0.15 * probe:g} and {4.7 * probe:g} V.")
        found = {}
        for span in fits:
            x = tool.gather(hantek.Setup(4e6, 2, [span, span]), 0.05)[ch]
            if np.std(x) > 6:
                raise ToolError("That voltage is not steady. Use a battery or a bench supply.")
            k, b = tool.scale(ch, span, False)
            was = tool.cal.get(tool.found["id"], {}).get("gain", {}).get(f"{ch}/{span:g}", 1.0)
            read = (float(np.mean(x, dtype=np.float64)) * k + b + (tool.dc[ch] if tool.settings["ch"][ch]["coupling"] == "nodc" else 0.0)) / was
            right = real / read if read else 0.0
            if not 0.8 <= right <= 1.25:
                raise ToolError(f"The scope reads {volts(read)} where you typed {volts(real)}. That is too far apart to be the scope's error: check the probe's switch, the clip and the number.")
            found[f"{ch}/{span:g}"] = round(right, 5)
        with tool.lock:
            mine = tool.cal.setdefault(tool.found["id"], {})
            mine.setdefault("gain", {}).update(found)
            mine["at"] = tool.wall()
            tool.store.save("calibration", tool.cal)
        spans = " and ".join(f"\u00b1{r * probe:g} V" for r in fits)
        return f"Done, for the range{'s' if len(fits) > 1 else ''} {spans}. Repeat with another voltage for the others."
    return work


def forget(tool) -> None:
    with tool.lock:
        tool.cal.pop(tool.found["id"] if tool.found else "", None)
        tool.store.save("calibration", tool.cal)
        tool._touched()


assert set(IDS) == {"ripple", "clock", "baud", "pwm", "hum", "probe"} and DEFAULTS
