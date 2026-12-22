"""How a source is doing, in words, with what to do about it.

verdict() turns a source's state, its error and its last minute of traffic into
{"tone", "title", "text", "action"}. The errors come from the kernel, pyserial,
pymodbus, paho and the socket layer; a person sees what went wrong and the next
step, never an errno. action names the button the screen offers: identify,
resume, edit, scan or bitrate.
"""

from __future__ import annotations

import re

from .words import number

SERIAL = ("serial", "modbus-sniff", "modbus-rtu")
QUIET_AFTER = 8.0  # seconds with nothing heard before saying so


def _says(tone: str, title: str, text: str, action: str = "") -> dict:
    return {"tone": tone, "title": title, "text": text, "action": action}


def error(cfg: dict, text: str) -> dict:
    """What went wrong with a source, from the error text it kept."""
    kind, low = cfg["type"], text.lower()

    def has(*words: str) -> bool:
        return any(w in low for w in words)

    if kind in SERIAL:
        if has("no such file", "errno 2]", "filenotfound"):
            return _says("bad", "The adapter is not plugged in",
                         "Plug it back in. It carries on by itself within half a minute.", "edit")
        held = re.search(r"port in use by (.{1,60})$", text)
        if held:
            return _says("bad", f"{held[1][:1].upper()}{held[1][1:]} is using this port",
                         "Stop it on the home screen (hold its tile), or choose another adapter.", "edit")
        if has("exclusively lock", "resource busy", "errno 16", "errno 11]", "temporarily unavailable"):
            return _says("bad", "Another program is using this port",
                         "Close the other tool or program that has this adapter open, or choose another adapter.", "edit")
        if has("permission denied", "errno 13"):
            return _says("bad", "This tool may not open the port",
                         "Its user is not in the group that owns the port. Install the tool again to put that right.")
        if has("returned no data", "input/output error", "errno 5]", "errno 6]", "no such device", "bad file descriptor"):
            return _says("bad", "The adapter was unplugged or lost power",
                         "Check its plug. It carries on by itself once the adapter is back.")
        if kind == "modbus-rtu" and has("no response", "timeout", "timed out"):
            return _says("bad", f"Unit {cfg['unit']} does not answer",
                         "Check the unit number, the baud rate and the parity, then the wiring: power, A, B and ground. "
                         "Search the bus to see what does answer.", "scan")
        if kind == "modbus-rtu" and has("could not connect", "not connected"):
            return _says("bad", "The port does not open",
                         "The adapter is unplugged, or another program has it open.", "edit")
    if kind in ("modbus-tcp", "tcp-client", "mqtt"):
        where = f"{cfg.get('host', '')}"
        port = cfg.get("tcp_port", "")
        if has("refused the connection", "not authorized", "not authorised", "bad user name"):
            return _says("bad", "The broker refused to let this tool in",
                         "Check the user name and the password in the source's settings.", "edit")
        if has("connection refused", "errno 111"):
            return _says("bad", f"{where} is there, but nothing listens on port {port}",
                         "Check the port number, and that the service is switched on in the device's own settings.", "edit")
        if has("name or service", "name resolution", "getaddrinfo", "nodename", "errno -2]", "errno -3]"):
            return _says("bad", f"The name {where} is not known here",
                         "Check its spelling, or use the device's address instead, such as 192.0.2.10.", "edit")
        if has("no route", "unreachable", "errno 113", "errno 101"):
            return _says("bad", f"{where} cannot be reached from here",
                         "Check that this device is on the same network, and the address.", "edit")
        if kind == "modbus-tcp" and has("no response"):
            return _says("bad", f"{where} is there, but unit {cfg['unit']} does not answer",
                         "Check the unit number. Search the units to see which ones answer.", "scan")
        if has("closed the connection", "connection reset", "broken pipe", "lost the broker", "connection lost"):
            return _says("bad", f"{where} closed the connection",
                         "Many devices take only one connection at a time. Close the other program that is talking to it.")
        if has("timed out", "timeout", "could not connect", "not connected", "no response"):
            return _says("bad", f"{where} does not answer",
                         "Check that it is switched on, that the address is right and that this device is on the same "
                         "network.", "edit")
        if has("certificate", "ssl", "tls"):
            return _says("bad", "The secure connection failed",
                         "The broker's certificate is not one this device trusts, or the port is not the secure one "
                         "(usually 8883).", "edit")
    if kind in ("tcp-server", "udp"):
        if has("address already in use", "errno 98"):
            return _says("bad", f"Port {cfg['tcp_port']} is taken on this device",
                         "Another program listens there. Choose another port.", "edit")
        if has("cannot assign", "errno 99"):
            return _says("bad", f"This device has no address {cfg['bind']}", "Use 0.0.0.0 to listen on every address.", "edit")
        if has("permission denied", "errno 13"):
            return _says("bad", f"This tool may not listen on port {cfg['tcp_port']}", "Choose a port above 1023.", "edit")
    if kind == "can":
        iface = cfg["interface"]
        if has("does not exist"):
            return _says("bad", "The CAN adapter is not plugged in", f"Nothing called {iface} is on this device. Plug the "
                         "adapter in. It carries on by itself.", "edit")
        if has("is down", "network is down", "errno 100"):
            return _says("bad", f"{iface} is switched off", "Choose the bus's bitrate in this source's settings and it is "
                         "switched on, listening only.", "bitrate")
        if has("writes are off"):
            return _says("bad", "This source would talk on the bus", "It is set to acknowledge frames, which needs sending "
                         "to be allowed on this device. Turn Listen Only on.", "edit")
        if has("not supported", "invalid argument"):
            return _says("bad", "The adapter does not take that bitrate", "Choose another bitrate.", "edit")
    if kind == "i2c":
        if has("no such file", "errno 2]"):
            return _says("bad", "This device has no such I2C bus", "I2C is switched off in the device's start-up settings "
                         "(dtparam=i2c_arm=on in config.txt), or the bus has another number.", "edit")
    if kind == "spi" and has("no such file", "errno 2]"):
        return _says("bad", "This device has no such SPI bus", "SPI is switched off in the device's start-up settings "
                     "(dtparam=spi=on in config.txt).", "edit")
    if kind == "one-wire":
        return _says("bad", "1-Wire is not switched on", "It is off in the device's start-up settings "
                     "(dtoverlay=w1-gpio in config.txt, then a restart).")
    if has("permission denied"):
        return _says("bad", "This tool may not open it", "Its user is not in the group that owns the device.")
    clean = re.sub(r"\[errno -?\d+\]\s*", "", text, flags=re.I).strip()
    if " " not in clean.strip("'\""):
        # A bare name (a KeyError's key, an exception's class) tells nobody anything.
        return _says("bad", "It stopped", "Something went wrong inside this tool. It tries again by itself. If it keeps "
                     "stopping, remove the source and add it again.")
    return _says("bad", "It stopped", clean[:1].upper() + clean[1:200] + ("" if clean.endswith(".") else ".")
                 + " It tries again by itself.")


def silent(cfg: dict) -> dict:
    """Connected, and nothing has arrived."""
    kind = cfg["type"]
    if kind in ("serial", "modbus-sniff"):
        return _says("warn", "Connected, but the line is silent",
                     "Either nothing is talking, or the wires are not on the right terminals. Check A, B and ground, and "
                     "that the other device is on. A meter only talks when something asks it.")
    if kind == "can":
        return _says("warn", "Connected, but the bus is silent",
                     "Check CAN high, low and ground. A car's bus sleeps with the ignition off.")
    if kind == "mqtt":
        return _says("warn", "Connected, but no messages yet",
                     f"Nothing has been published on {cfg.get('topic', '')} since it connected. A wider topic such as # "
                     "shows everything.", "edit")
    if kind == "tcp-server":
        return _says("warn", "Waiting for a device to connect", f"Point the other device at this one, port {cfg['tcp_port']}.")
    if kind == "udp":
        return _says("warn", "Waiting for the first message", f"Point the other device at this one, UDP port {cfg['tcp_port']}.")
    return _says("warn", "Connected, but nothing heard yet", "Nothing has arrived since it started.")


def rate_words(per_second: float) -> str:
    if per_second <= 0:
        return "nothing right now"
    if per_second < 0.8:
        each = round(1 / per_second)
        return "about one frame a second" if each <= 1 else f"about one frame every {each} s"
    return f"{number(round(per_second, 1))} frames a second"


def verdict(cfg: dict, row: dict, traffic: dict, now: float) -> dict:
    """row is the source's status(), traffic what Meter.read() says about it."""
    state, counts = row["state"], row.get("counts") or {}
    if not cfg.get("enabled", True) or state == "stopped":
        return _says("", "Paused", "Nothing is read while it is paused.", "resume")
    if state == "error":
        return error(cfg, row.get("error", ""))
    if state == "starting":
        return _says("", "Connecting", "This takes a moment.")
    items, got_bytes = counts.get("items", 0), counts.get("bytes", 0)
    up = now - row.get("since", now)
    good = traffic["items"] - traffic["damaged"]
    if not items and not got_bytes:
        return silent(cfg) if up > QUIET_AFTER else _says("", "Listening", "Nothing heard yet.")
    if traffic["items"] and good == 0 and (traffic["items"] >= 3 or got_bytes >= 60):
        if cfg["type"] in ("serial", "modbus-sniff"):
            return _says("bad", "Bytes arrive, but none make sense",
                         "The baud rate or the parity is wrong, or the line carries something else.", "identify")
        return _says("bad", "Everything that arrives is damaged", "Check the settings first, then the wiring.",
                     "identify" if cfg["type"] == "can" else "edit")
    share = traffic["share"]
    if share >= 0.2:
        return _says("bad", "Many frames are damaged", f"{round(share * 100)} % failed their check in the last minute. "
                     "Faults says what to look at.")
    if share >= 0.01:
        return _says("warn", "Some frames are damaged", f"{number(round(share * 100, 1))} % failed their check in the last "
                     "minute, and the rest read well.")
    last = row.get("last_item") or 0
    patience = max(30.0, 5 * float(cfg.get("interval") or 0))
    if last and now - last > patience:
        return _says("warn", "It has gone quiet", f"The last frame came {ago(now - last)} ago.")
    if not items:
        return _says("warn", "Bytes arrive, but no whole frame yet", "Wait a moment. If it stays like this, the settings are "
                     "wrong.", "identify" if cfg["type"] in ("serial", "modbus-sniff") else "")
    if traffic["faults"] and share == 0:
        return _says("warn", "It reads well, and reports faults", "The line is fine. The device says something is wrong: see "
                     "Faults.")
    return _says("ok", "It reads well", rate_words(traffic["rate"])[:1].upper() + rate_words(traffic["rate"])[1:] + ".")


def send_error(text: str) -> str:
    """Why a send failed, and what to think of it."""
    low = text.lower()
    m = re.search(r"unit (\d+) refused the write: (.+)", text)
    if m:
        why = m[2]
        return f"Unit {m[1]} refused it: {why[:1].lower()}{why[1:]}"
    if any(w in low for w in ("no response", "timeout", "timed out")):
        return "No answer came back, so it may or may not have arrived. Read the value before trying again."
    if any(w in low for w in ("not running", "not open", "not connected", "no client")):
        return "Nothing was sent: the source is not connected."
    if any(w in low for w in ("no buffer", "transmit", "errno 105")):
        return "The frame did not go out: nobody on the bus acknowledges it, or the interface only listens."
    return f"It could not be sent: {text[:1].lower()}{text[1:200]}."


def field(text: str) -> str:
    """What the settings check says about one field, as a sentence to put under it."""
    text = text.strip()
    m = re.match(r"\S+ is already open by (.+); stop that source first$", text)
    if m:
        return f"{m[1]} already uses this one. Pause that source first, or choose another."
    m = re.match(r"\S+ is polled by (.+) at other line settings", text)
    if m:
        return f"{m[1]} already asks on this port at another speed. Two on one line need the same baud rate and parity."
    if re.match(r"(a|an|one of|from|plain|on or off|unit =|at most|lower case|/dev)\b", text):
        text = f"This takes {text}"
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")


def ago(seconds: float) -> str:
    s = max(0, round(seconds))
    return f"{s} s" if s < 60 else f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d} min" if s < 86400 \
        else f"{s // 86400} days"
