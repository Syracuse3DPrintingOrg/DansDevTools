"""How a device is doing, in words: what is wrong first, each with what to do about it."""

from __future__ import annotations

import re
import time

DAY = 86400.0


def numbers(version: str) -> list[int]:
    m = re.search(r"\d+(?:\.\d+)+", version or "")
    return [int(x) for x in m.group(0).split(".")[:5]] if m and len(m.group(0)) < 40 else []


def older(a: str, b: str) -> bool:
    x, y = numbers(a), numbers(b)
    if not x or not y:
        return False
    n = max(len(x), len(y))
    if (x + [0] * n)[:n] == (y + [0] * n)[:n]:
        return bool(re.search(r"beta|rc|b\d", a)) and not re.search(r"beta|rc|b\d", b)
    return x + [0] * (n - len(x)) < y + [0] * (n - len(y))


def signal(dbm: float | None) -> tuple[str, str]:
    """(word, tone)"""
    if dbm is None:
        return "", ""
    return ("Strong", "ok") if dbm >= -60 else ("Good", "ok") if dbm >= -70 else ("Weak", "warn") if dbm >= -80 else ("Very Weak", "bad")


def usual(t) -> float | None:
    """Its signal over the last few looks: one reading beside a limit would come and go as a fault."""
    seen = t.signals or ([t.view["signal"]] if t.view.get("signal") is not None else [])
    return sum(seen) / len(seen) if seen else None


def restarts(t, now: float | None = None) -> list[float]:
    """When it started by itself in the last day. The oldest start known is not a restart: nobody saw one before it."""
    now = now or time.time()
    return [s for i, (s, ours) in enumerate(t.starts) if not ours and i and now - s < DAY]


def findings(t, newer: str, here: bool) -> list[dict]:
    """[{tone, chip, title, text, do}], the worst first. do names a button the page knows, or nothing."""
    v, out = t.view, []

    def say(tone: str, chip: str, title: str, text: str, do: str = "") -> None:
        out.append({"tone": tone, "chip": chip, "title": title, "text": text, "do": do})
    if t.locked:
        say("warn", "Password", "It asks for a password", "Type the password it was given. It is kept on this device for this address only.", "password")
    elif not here:
        say("bad", "Not Answering", "It does not answer", "It may be off, out of reach of the Wi-Fi, or have a new address. Check that it has power, then search again.", "find")
    elif t.error:
        say("warn", "Look", t.error, "Look at it again in a moment.", "look")
    if not v:
        return out
    for wrong in v.get("faults", []):
        say("bad", "Fault", wrong, "Unplug what it feeds, let it cool, and check the load against what the device may carry.")
    level = usual(t)
    word, tone = signal(level)
    if tone in ("warn", "bad"):
        say(tone, "Weak Signal", f"Its Wi-Fi signal is {word.lower()} ({level:.0f} dBm)", "It can drop off or answer late. Move the access point or the device, or add an access point nearer to it.")
    again = restarts(t)
    if len(again) >= 2:
        why = f" The last time: {v['why'][0].lower() + v['why'][1:]}." if v.get("why") else ""
        say("bad" if len(again) >= 4 else "warn", "Restarts", f"It restarted {len(again)} times in the last day", f"A weak power supply, a weak signal or a missing server can do that.{why}", "log" if v.get("log") else "")
    heat = v.get("heat")
    if heat is not None and heat >= 85:
        say("bad" if heat >= 95 else "warn", "Hot", f"It is hot inside: {heat:.0f} \u00b0C", "Check that it has air around it and that its load is not too big.")
    if v.get("clock") is False:
        say("warn", "No Clock", "It does not know the time", "Its timers and schedules will not run. It needs to reach a time server.")
    mqtt = v.get("mqtt") or {}
    if mqtt.get("on") and mqtt.get("connected") is False:
        say("warn", "No MQTT", "It cannot reach its MQTT server", f"It is set to {mqtt['server'] or 'no server'}. Check the address, the user and the password.", "settings")
    if v.get("restart_needed"):
        say("warn", "Restart", "A setting waits for a restart", "Restart it when what it switches can be off for a moment.", "restart")
    if any(c.get("loose") for c in v.get("controls", [])):
        say("", "", "Its wall switch only reports", "The switch or button does not work the output by itself, so it does nothing while Home Assistant is down.")
    for tone, title, text, do, *chip in v.get("notes", []):
        say(tone, chip[0] if chip else "Look" if tone else "", title, text, do)
    if newer:
        say("power", "Update", f"Newer firmware is there: {newer}", f"It runs {v.get('firmware') or 'an unknown version'}.", "update")
    if v.get("cloud") in ("on", "connected"):
        say("", "", "Its maker's cloud is on", "It can be used from outside through its maker's server. It works on this network without that.", "settings")
    if v.get("password") is False and v.get("web"):
        say("", "", "It has no password", "Anybody on this network can switch it and change its settings.", "settings" if "password" in v.get("offers", []) else "")
    order = {"bad": 0, "warn": 1, "power": 2, "": 3}
    out.sort(key=lambda f: order[f["tone"]])
    return out


def says(t, found: list[dict]) -> tuple[str, str, str]:
    """(tone, the sentence at the top of its page, a line under it)"""
    bad = [f for f in found if f["tone"] in ("bad", "warn")]
    if not bad:
        v = t.view
        if not v.get("controls") and not v.get("readings") and v.get("signal") is None:
            return "ok", "It answers, and says no more here", ""       # nobody has seen it work
        return "ok", "It works well", ""
    more = f"{len(bad) - 1} more thing{'s' if len(bad) > 2 else ''} below" if len(bad) > 1 else ""
    return bad[0]["tone"], bad[0]["title"], more
