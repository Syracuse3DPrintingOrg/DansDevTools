"""Is it healthy? One answer from everything the car said, in words.

What an inspection accepts: 40 CFR 85.2222 (c)(2), no more than one unfinished
self-test from model year 2001 and two before that, and none with the light on.
States can be stricter: California lets a gasoline car of 2000 or later through
with only the fuel vapor test unfinished (bar.ca.gov, On-Board Diagnostic Test
Reference, fall 2025). The drives that finish a self-test are general: the exact
ones are the maker's.
"""

from __future__ import annotations

from . import codes, obd

TESTS = {
    "misfire": ("Misfire", "Watches for cylinders that do not burn. Any drive finishes it."),
    "fuel": ("Fuel System", "Watches the mixture. Any drive finishes it."),
    "parts": ("Sensors and Wiring", "Watches every sensor. Any drive finishes it."),
    "catalyst": ("Catalytic Converter", "Compares the exhaust before and after the converter."),
    "heated": ("Heated Catalyst", "Checks the converter's heater on a cold start."),
    "evap": ("Fuel Vapor (EVAP)", "Looks for leaks in the tank and its hoses."),
    "air": ("Secondary Air", "Checks the pump that blows air into the exhaust on a cold start."),
    "gpf": ("Particulate Filter", "Checks the filter in the exhaust of a gasoline engine."),
    "o2": ("Oxygen Sensors", "Checks how fast the oxygen sensors react."),
    "heater": ("Oxygen Sensor Heaters", "Checks that the sensors heat up."),
    "egr": ("EGR and Valve Timing", "Checks exhaust recirculation and variable valve timing."),
    "nmhc": ("Oxidation Catalyst", "Checks the first catalyst of a diesel."),
    "nox": ("NOx Aftertreatment", "Checks the part that uses DEF."),
    "boost": ("Boost Pressure", "Checks the turbo's pressure."),
    "gas": ("Exhaust Sensors", "Checks the sensors in the exhaust."),
    "dpf": ("Particulate Filter", "Checks the diesel particulate filter."),
}
# One drive that suits every test, in order, and which tests need each part of it.
DRIVE = (
    ("Park it overnight with the tank between a quarter and three quarters full.", ("evap", "air", "heated", "heater")),
    ("Start it cold and let it idle for three minutes, with the heater fan and rear defroster on.", ("heater", "air", "heated", "o2", "evap")),
    ("Drive ten minutes in town, gently, until the engine is warm.", ("misfire", "fuel", "parts", "evap", "o2", "egr", "gas", "boost")),
    ("Drive ten to fifteen minutes on the highway at a steady 55 mph.", ("catalyst", "o2", "egr", "gpf", "nmhc", "nox", "dpf", "gas")),
    ("Take your foot off the gas and let it roll down to 20 mph without braking. Do that three times.", ("catalyst", "egr", "o2", "gpf", "boost")),
    ("Drive twenty minutes on the highway above 50 mph, so the particulate filter can clean itself.", ("dpf", "nmhc", "nox")),
    ("Let it idle for two minutes, then switch it off.", ("catalyst", "o2", "evap")),
)


def readiness(mon: dict, year: int | None) -> dict:
    tests = [{"id": k, "name": TESTS[k][0], "about": TESTS[k][1], "ready": ok} for k, ok in mon["tests"].items()]
    todo = [t for t in tests if not t["ready"]]
    allowed = 2 if year and year <= 2000 else 1
    names = join([said(t["id"]) for t in todo])
    verb = "are" if len(todo) != 1 else "is"
    if not tests:
        says, tone = "This car does not say which self-tests it has finished.", ""
    elif mon["light"]:
        says, tone = "It would not pass an inspection today: the check engine light is on" + (f", and {len(todo)} self-test{'s' * (len(todo) != 1)} {verb} not finished: {names}." if todo else "."), "bad"
    elif not todo:
        says, tone = "It would pass the computer part of an inspection today. Every self-test is finished.", "ok"
    elif len(todo) > allowed:
        says, tone = f"It would not pass an inspection today: {len(todo)} self-tests are not finished ({names}).", "bad"
    else:
        strict = [t for t in todo if t["id"] != "evap"]
        says = f"It would pass in most states today. {len(todo)} self-test{'s' * (len(todo) != 1)} {verb} not finished: {names}." + (" California would send it away." if strict else "")
        tone = "warn"
    ids = {t["id"] for t in todo}
    return {"tests": tests, "todo": len(todo), "says": says, "tone": tone, "drive": [text for text, needs in DRIVE if ids & set(needs)] if ids - {"misfire", "fuel", "parts"} else
            (["Drive ten minutes in town and ten on the highway."] if ids else [])}


def said(test: str) -> str:
    """The name of a self-test inside a sentence."""
    name = TESTS[test][0].replace(" (EVAP)", "")
    return name if name.startswith(("EGR", "NOx")) else name.lower()


def join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def frame_words(frame: dict, us: bool) -> str:
    """A freeze frame as a sentence: what the car was doing when the code was stored."""
    v = frame.get("values") or {}
    bits = []
    cool, rpm, speed, load = v.get("05"), v.get("0C"), v.get("0D"), v.get("04")
    if cool is not None:
        bits.append(f"the engine was {'cold' if cool < 40 else 'still warming up' if cool < 75 else 'warm' if cool < 110 else 'too hot'} ({obd.show('05', cool, us)})")
    if speed is not None:
        going = "standing still" if speed == 0 else f"driving {obd.show('0D', speed, us)}"
        if rpm is not None:
            going += " with the engine off" if rpm < 50 else f" at {rpm:,.0f} rpm"
        bits.append(going)
    elif rpm is not None:
        bits.append(f"running at {rpm:,.0f} rpm")
    if load is not None and rpm:
        bits.append("under light load" if load < 35 else "under a fair load" if load < 70 else "under heavy load")
    trims = [v[a] + v.get(b, 0) for a, b in (("07", "06"), ("09", "08")) if v.get(a) is not None]
    if trims and max(trims, key=abs) >= 10:
        bits.append(f"adding {max(trims):.0f} % fuel because it ran lean")
    elif trims and min(trims) <= -10:
        bits.append(f"taking away {-min(trims):.0f} % fuel because it ran rich")
    return f"When {frame['code']} was stored, {join(bits)}." if bits else f"The car kept a picture of the moment {frame['code']} was stored, but nothing useful is in it."


def merge(scan: dict, make: str) -> list[dict]:
    """Every code once, with where it was seen: stored, pending, permanent, and by which units. The worst first."""
    out: dict[str, dict] = {}
    for kind in ("stored", "pending", "permanent"):
        for unit, found in (scan.get(kind) or {}).items():
            for c in found:
                code, ftb = (c, None) if isinstance(c, str) else (c["code"], c.get("ftb"))
                one = out.setdefault(code, {**codes.explain(code, ftb, make), "kinds": [], "units": []})
                if kind not in one["kinds"]:
                    one["kinds"].append(kind)
                if unit not in one["units"]:
                    one["units"].append(unit)
    rank = {"stop": 0, "soon": 1, "later": 2}
    for one in out.values():
        one["kind_says"] = kind_says(one["kinds"])
        # Only a permanent code left: it was fixed or cleared, and the car wants to test it again.
        if one["kinds"] == ["permanent"]:
            one["urgency"], one["urgency_says"], one["tone"] = "later", "Drive on", "ok"
    return sorted(out.values(), key=lambda c: (rank[c["urgency"]], "stored" not in c["kinds"], c["code"]))


def kind_says(kinds: list[str]) -> str:
    if "stored" in kinds:
        return "Stored" + (", and back again this drive" if "pending" in kinds else "")
    if "pending" in kinds:
        return "Pending: seen once, not certain yet"
    return "Permanent: cleared, and waiting for the car's own test to agree"


def verdict(scan: dict, rows: list[dict], us: bool) -> dict:
    """{"answer", "says", "tone", "extra"}: the one large answer."""
    mon, live = scan["monitors"], scan.get("values") or {}
    stored, pending = [c for c in rows if "stored" in c["kinds"]], [c for c in rows if c["kinds"] and c["kinds"][0] == "pending"]
    active = stored + pending
    extra = []
    miles, warmups = live.get("31"), live.get("30")
    if (warmups is not None and warmups < 5) or (miles is not None and miles < 80):
        when = " and ".join(filter(None, (obd.show("31", miles, us) if miles is not None else "", f"{warmups} warm-up{'s' * (warmups != 1)}" if warmups is not None else "")))
        extra.append(f"The codes were cleared only {when} ago, so a fault may not have had the time to come back.")
    hot = live.get("05")
    if hot is not None and hot >= 118:
        return {"answer": "No: stop now", "says": f"The engine is overheating ({obd.show('05', hot, us)}). Stop, switch it off and let it cool.", "tone": "bad", "extra": extra}
    volts, rpm = live.get("42"), live.get("0C")
    if volts and rpm and rpm > 400 and volts < 13.0:
        extra.append(f"The battery is not being charged: {volts:.1f} V with the engine running. Look at Charging on the Live page.")
    lamp = "The check engine light is on. " if mon["light"] else ""
    if scan.get("unread") or (mon["count"] and not stored):
        # Silence is not health. The light's unit counts the codes, and they did not come.
        return {"answer": "Not sure", "says": f"{lamp}{'The engine did not give its codes' if not mon['count'] else 'The engine says it has ' + str(mon['count']) + ' and did not give them'}. Leave the ignition on and check again.", "tone": "warn", "extra": extra}
    if active:
        worst = codes.worst(active)
        count = " and ".join(filter(None, (f"{len(stored)} stored code{'s' * (len(stored) != 1)}" if stored else "", f"{len(pending)} pending" if pending else "")))
        first = next(c for c in active if c["urgency"] == worst)
        if not stored:
            return {"answer": "No: stop now" if worst == "stop" else "Probably: something was seen once", "says": f"{lamp}{count}: {first['says'] or first['name']}", "tone": "bad" if worst == "stop" else "warn", "extra": extra}
        answer = {"stop": "No: stop now", "soon": "No: get it looked at soon", "later": "Mostly: drive on, and fix it when it suits"}[worst]
        return {"answer": answer, "says": f"{lamp}{count[0].upper() + count[1:]}. {first['says'] or first['name']}", "tone": "bad" if worst == "stop" else "warn", "extra": extra}
    if mon["light"]:
        return {"answer": "Not sure", "says": "The check engine light is on, but no module here gives a reason. Look on the Modules page.", "tone": "warn", "extra": extra}
    if extra:
        return {"answer": "Too early to say", "says": "No codes now. " + extra.pop(0), "tone": "warn", "extra": extra}
    says = "No codes, and the check engine light is off."
    if rows:
        says += " A permanent code remains until the car has tested itself."
    return {"answer": "Yes, as far as the car knows", "says": says, "tone": "ok", "extra": extra}


# The ready views of the Live page ------------------------------------------------------------------

VIEWS = {
    "trims": {"title": "Fuel Trims", "keys": ["06", "07", "08", "09", "0C", "10", "05", "03"], "icon": "drop", "normal": "Short and long added together stay within 10 % of zero on a warm engine.",
              "about": "The oxygen sensors tell the engine whether its mixture is right, and it corrects. How much it corrects tells you what is wrong."},
    "misfires": {"title": "Misfires", "keys": ["0C", "04", "05"], "icon": "bolt", "normal": "A handful of misfires in a drive is nothing. Hundreds on one cylinder is a plug, a coil or an injector.",
                 "about": "The engine counts for each cylinder how often it did not burn."},
    "charging": {"title": "Charging", "keys": ["42", "0C", "04"], "icon": "battery", "normal": "12.4 to 12.8 V with the engine off, 13.5 to 14.8 V with it running.", "about": "The voltage the engine computer sees tells you about the battery and the alternator."},
    "temps": {"title": "Temperatures", "keys": ["05", "0F", "46", "5C", "3C", "3D", "33"], "icon": "temp", "normal": "Coolant climbs steadily to about 195 °F (90 °C) and stays there.", "about": "How warm the engine, the air and the exhaust are."},
}


def flag(key: str, v, live: dict) -> tuple[str, str]:
    """(tone, words) for one live value: what is not normal. Quiet when the engine is cold, or there is too little to go by."""
    if not isinstance(v, (int, float)):
        return "", ""
    cool, rpm = live.get("05"), live.get("0C") or 0
    warm, runs = cool is None or cool >= 70, rpm > 400
    if key == "05":
        return ("bad", "Too hot: stop the engine") if v >= 115 else ("warn", "Hotter than normal") if v >= 108 else ("", "")
    if key == "42" and v > 5:
        if v > 15.2:
            return "bad", "Too high"
        if runs:
            return ("bad", "Not charging") if v < 12.6 else ("warn", "Low for a running engine") if v < 13.2 else ("", "")
        return ("warn", "The battery is weak") if v < 12.0 else ("", "")
    if key in ("07", "09") and runs and warm:
        total = v + (live.get("06" if key == "07" else "08") or 0)
        if abs(total) >= 20:
            return "bad", "Far too lean" if total > 0 else "Far too rich"
        if abs(total) >= 10:
            return "warn", "Lean" if total > 0 else "Rich"
    if key == "0C" and runs and warm and live.get("0D") == 0 and (live.get("11") is None or live["11"] < 22) and (v < 500 or v > 1200):
        return "warn", "Idles too slowly" if v < 500 else "Idles too fast"
    if key.startswith("3") and key in ("3C", "3D", "3E", "3F") and v >= 900:
        return "bad", "The converter is being damaged"
    if key == "5C" and v >= 135:
        return "bad", "The oil is too hot"
    return "", ""


def view_says(view: str, live: dict, us: bool, counts: dict | None = None) -> tuple[str, str]:
    """(tone, sentence) on top of a ready view."""
    cool, rpm = live.get("05"), live.get("0C")
    runs = (rpm or 0) > 400
    if view == "trims":
        if not runs:
            return "", "Start the engine: fuel trims only mean something while it runs."
        if cool is not None and cool < 70:
            return "", f"The engine is still warming up ({obd.show('05', cool, us)}). Wait a few minutes."
        banks = [(n, live[a] + (live.get(b) or 0)) for n, a, b in ((1, "07", "06"), (2, "09", "08")) if isinstance(live.get(a), (int, float))]
        if not banks:
            return "", "This car does not give its fuel trims."
        n, t = max(banks, key=lambda x: abs(x[1]))
        both = len(banks) == 2 and all(abs(x[1]) >= 10 and (x[1] > 0) == (t > 0) for x in banks)
        where = "both banks" if both else f"bank {n}" if len(banks) == 2 else "the engine"
        if abs(t) < 10:
            return "ok", "Normal. The mixture is right."
        if t > 0:
            why = "Both together points at the air flow sensor, a big air leak or weak fuel pressure." if both else "Look for an air leak first."
            return "bad" if t >= 20 else "warn", f"Lean on {where}: the engine adds {t:.0f} % fuel. {why}" if where != "the engine" else f"Lean: the engine adds {t:.0f} % fuel. Look for an air leak first."
        return "bad" if t <= -20 else "warn", f"Rich on {where}: the engine takes away {-t:.0f} % fuel. Look at the purge valve, the injectors and the fuel pressure."
    if view == "charging":
        v = live.get("42")
        if v is None:
            return "", "This car does not say its voltage."
        if v > 15.2:
            return "bad", f"Too high, {v:.1f} V. The alternator's regulator is faulty, and it can damage the car's electronics."
        if runs:
            if v >= 13.2:
                return "ok", f"Charging, {v:.1f} V with the engine running."
            return ("bad", f"Not charging, {v:.1f} V with the engine running. The alternator, its belt or its wires.") if v < 12.6 else \
                ("warn", f"Low, {v:.1f} V with the engine running. Many newer cars do that on purpose now and then. Raise the engine speed and switch the lights on: it should go up.")
        return ("ok", f"The battery is well charged, {v:.1f} V. Start the engine to see it charge.") if v >= 12.4 else ("warn", f"The battery is {'weak' if v >= 12.0 else 'nearly empty'}, {v:.1f} V with the engine off.")
    if view == "temps":
        if cool is None:
            return "", "This car does not say how warm its coolant is."
        if cool >= 115:
            return "bad", f"Too hot, {obd.show('05', cool, us)}. Stop the engine and let it cool."
        if cool >= 108:
            return "warn", f"Hotter than normal, {obd.show('05', cool, us)}. Watch it, and check that the fan runs."
        if cool < 75:
            return "", f"Still warming up, {obd.show('05', cool, us)}." if runs else f"Cold, {obd.show('05', cool, us)}."
        return "ok", f"Normal, {obd.show('05', cool, us)}."
    if view == "misfires":
        if not counts:
            return "", "This car does not count its misfires where a scan tool can read them."
        per = {c: r.get("now", 0) for c, r in counts.items() if c}
        total = sum(per.values())
        if total < 20:
            return "ok", "No misfires worth a thought in this drive." if total else "No misfires in this drive."
        c, n = max(per.items(), key=lambda x: x[1])
        if n > 0.6 * total:
            return "bad" if n > 200 else "warn", f"Cylinder {c} misfired {n:,} times this drive, the others hardly. Its spark plug, coil or injector."
        return "warn", f"{total:,} misfires this drive, spread over the cylinders. That is air, fuel or worn plugs, not one coil."
    return "", ""
