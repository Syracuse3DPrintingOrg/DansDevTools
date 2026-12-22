"""Words for a person: what a reading is called, how much it is, and what went wrong.

The engine's errors are written for whoever set the channel up and often carry
the system's own message. The device's screen shows `plain()` instead: one
sentence on what is wrong and one on what to do about it.
"""

from __future__ import annotations

import re

NAMES = {"soc": "Charge", "power-factor": "Power factor", "shunt-voltage": "Shunt voltage", "state": "State",
         "clamp-voltage": "Clamp output", "bias-voltage": "Clamp bias", "voltage-set": "Voltage setting",
         "current-set": "Current limit", "voltage-setpoint": "Voltage setting", "current-setpoint": "Current limit",
         "output-enable": "Output", "import-energy": "Energy taken", "export-energy": "Energy sent back",
         "runtime": "Time left", "load": "Load", "regulation": "Mode", "model-id": "Model number",
         "voltage-low": "Lowest voltage", "current-peak": "Highest current", "dplus-voltage": "D+ voltage", "dminus-voltage": "D- voltage",
         "diode-voltage": "Diode voltage", "duty-cycle": "Duty cycle", "function": "Set to", "field": "Mains nearby", "gain": "Transistor gain"}
WORDS = {"pv": "Solar", "ac": "AC", "dc": "DC", "l1": "L1", "l2": "L2", "l3": "L3", "id": "ID", "soc": "charge"}
SIMPLE = {"W": "power", "V": "voltage", "A": "current", "Wh": "energy"}


# Units whose readings span more than a person counts in zeros: each step, and the letter for it.
ENGINEERS = {"\u03a9": ((1e6, "M"), (1e3, "k"), (1.0, "")), "F": ((1e-3, "m"), (1e-6, "\u00b5"), (1e-9, "n"), (1e-12, "p"))}


def reading_name(key: str) -> str:
    """pv-power is Solar power, mppt1_current is Tracker 1 current."""
    plain = key.replace("_", "-")
    if plain in NAMES:
        return NAMES[plain]
    out = []
    for i, word in enumerate(plain.split("-")):
        tracker = re.fullmatch(r"mppt(\d+)", word)
        if tracker:
            word = f"Tracker {tracker[1]}" if i == 0 else f"tracker {tracker[1]}"
        elif word in WORDS:
            word = WORDS[word]
        elif i == 0:
            word = word[:1].upper() + word[1:]
        out.append(word)
    return " ".join(out)


def span(seconds: float) -> str:
    """45 s, 12 min, 3 h 05 min, 2 days."""
    s = max(0, round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h {s % 3600 // 60:02d} min" if s % 3600 >= 60 else f"{s // 3600} h"
    days = s // 86400
    return f"{days} day{'' if days == 1 else 's'}"


def amount(value: float | None, unit: str = "") -> str:
    """148 W, 1.24 kW, 42 mA, 12.05 V."""
    if value is None:
        return "no reading"
    a = abs(value)
    if a == 0 and unit in ("W", "A", "V", "Wh"):
        return f"0 {unit}"
    if unit == "s":
        return span(value)
    if unit == "C":
        return f"{value:.1f} °C"
    if unit == "%":
        return f"{value:.0f} %"
    if unit in ENGINEERS and a:
        scale, letter = next(((s, p) for s, p in ENGINEERS[unit] if a >= s), ENGINEERS[unit][-1])
        x = value / scale
        return f"{x:.{0 if abs(x) >= 1000 else 1 if abs(x) >= 100 else 2 if abs(x) >= 10 else 3}f} {letter}{unit}"
    if unit == "Hz" and a >= 10_000:
        return f"{value / 1e6:.3f} MHz" if a >= 1e6 else f"{value / 1000:.2f} kHz"
    if unit in ("W", "Wh", "VA", "var") and a >= 1000:
        return f"{value / 1000:.2f} k{unit}"
    if unit in ("A", "V") and 0 < a < 0.1:
        return f"{value * 1000:.{1 if a < 0.01 or unit == 'V' else 0}f} m{unit}"
    digits = 0 if a >= 1000 else 1 if a >= 100 and unit != "W" else 0 if a >= 100 else 1 if a >= 10 and unit == "W" else 2
    return f"{value:.{digits}f} {unit}".strip()


def limit(value: float | None, unit: str = "") -> str:
    """A figure somebody typed, as they typed it: 40 W and not 40.0 W."""
    return re.sub(r"(\.\d*?)0+(?= |$)", lambda m: "" if m[1] == "." else m[1], amount(value, unit))


def _host(cfg: dict) -> str:
    if cfg.get("base_url"):
        return re.sub(r"^https?://", "", cfg["base_url"])
    return cfg.get("host") or "the device"


def source_line(cfg: dict, maps: dict | None = None) -> str:
    """What a source is and where, in a line: INA238 at 0x40 on the I2C pins."""
    kind = cfg["type"]
    wire = "on a USB adapter" if cfg.get("port", "").startswith(("/dev/serial/by-", "/dev/ttyUSB", "/dev/ttyACM")) else "on the serial pins"
    if kind == "ina2xx":
        return f"{cfg['chip'].upper()} at 0x{cfg['address']:02x} on " + ("the I2C pins" if cfg["bus"] == 1 else f"I2C bus {cfg['bus']}")
    if kind == "ads1115-ct":
        return f"Current clamp on an ADS1115 at 0x{cfg['address']:02x}, input {cfg['input'].upper().replace('-', ' and ')}"
    if kind == "modbus":
        title = (maps or {}).get(cfg["map"], {}).get("title", cfg["map"])
        return f"{title} " + (f"at {cfg['host']}" if cfg["transport"] == "tcp" else wire)
    if kind == "scpi":
        from .channels import SCPI_MODELS
        return f"{SCPI_MODELS[cfg['model']]['title']} supply " + (f"at {cfg['host']}" if cfg["transport"] == "tcp" else wire)
    if kind == "vedirect":
        return f"Victron VE.Direct {wire}"
    if kind == "homeassistant":
        n = len(cfg["entities"])
        return f"Home Assistant, {n} reading{'' if n == 1 else 's'}"
    if kind == "mqtt":
        return f"MQTT at {cfg['host']}, {len(cfg['topics'])} topic{'' if len(cfg['topics']) == 1 else 's'}"
    if kind == "nut":
        return "UPS on this device" if cfg["host"] in ("127.0.0.1", "localhost") else f"UPS at {cfg['host']}"
    if kind == "demo":
        from .drivers.demo import KINDS
        return f"Simulated: {KINDS[cfg['kind']][:1].lower()}{KINDS[cfg['kind']][1:]}"
    if kind == "usbtester":
        from .channels import TESTERS
        return f"{TESTERS[cfg['model']]} on USB"
    if kind == "dmm":
        from .channels import METERS
        title = "Multimeter over SCPI" if cfg["model"] == "scpi" else METERS[cfg["model"]]
        return f"{title} " + ("on its USB cable" if cfg["model"] == "ut61eplus" else f"at {cfg['host']}" if cfg["transport"] == "tcp" else wire)
    if kind == "eload":
        return "Atorch DL24 load " + ("on USB" if cfg["model"] == "dl24-usb" else wire)
    names = {"shelly": "Shelly", "tasmota": "Tasmota plug", "esphome": "ESPHome", "kasa": "Kasa plug",
             "iotawatt": "IoTaWatt", "sunspec": "SunSpec inverter"}
    return f"{names.get(kind, kind)} at {cfg.get('host', '')}"


# What an engine error means. Each row: what it says, the sentence, what to do, and the setting that would fix it.
# {host}, {port} and {addr} come from the channel.
ERRORS: tuple[tuple[str, str, str, str], ...] = (
    (r"^The (.{3,60}) is not plugged in$|^The device is not plugged in$", "The {gear} is not plugged in.", "Plug it in. It is picked up by itself.", ""),
    (r"^The device was unplugged$", "The {gear} was unplugged.", "Plug it back in. It is picked up by itself.", ""),
    (r"The USB tester sends no readings", "The {gear} is plugged in and sends no readings.",
     "Unplug its own USB cable from this device and plug it back in. With an old firmware, update it with FNIRSI's program first.", ""),
    (r"^The multimeter's cable is there", "The meter's cable is there, but the meter sends nothing.",
     "Switch the meter on, then hold its USB button until an S shows on its display.", ""),
    (r"no answer from the multimeter", "{it} does not answer as a multimeter.", "Check that it is switched on, and that its baud rate is the one set here.", "edit"),
    (r"no answer from the electronic load", "The electronic load does not answer.",
     "Switch on its own power supply, then unplug its USB cable and plug it in again.", ""),
    (r"^The load did not take", "{raw}", "Look at its own screen, then try again.", ""),
    (r"given for another address", "The {secret} on this device was given for another address, so it was not sent to {where}.",
     "If {where} is right, type the {secret} again for it.", "password"),
    (r"No Home Assistant token", "Home Assistant's access token is not set on this device.", "Set the token, then read again.", "token"),
    (r"No such file or directory: '?/dev/i2c|/dev/i2c-\d+.*No such file", "I2C is off on this device.",
     "Turn on I2C in the device's own settings and restart it.", ""),
    (r"Remote I/O|Errno 121\b|\[Errno 5\]|\[Errno 110\]|Input/output error", "Nothing answers at address {addr} on the I2C pins.",
     "Check 3.3 V, ground, SDA and SCL, and the board's address jumpers.", "edit"),
    (r"No TI chip answers", "Something answers at address {addr}, but it is not the chip that was chosen.",
     "Check which board is at that address, or choose another chip.", "edit"),
    (r"Permission denied", "This tool is not allowed to open that port.", "Install the tool again from the DDT console, which sets its permissions.", ""),
    (r"(port) in use by ([^\n]{1,60}?)(?:\)?; next attempt.*|\))?$", "{m2} is using that adapter.",
     "Stop it on the home screen (hold its tile), or plug in a second adapter.", "edit"),
    (r"exclusively lock|Resource busy|Errno 1[16]\b|temporarily unavailable", "Another program is using that adapter.",
     "Close the other tool that has it open, or plug in a second adapter.", "edit"),
    (r"could not open port|Could not open /dev/|No such file or directory: '?/dev/", "The USB adapter is not plugged in.",
     "Plug it back in. It is picked up by itself.", "edit"),
    (r"asked for a password, or refused|\(401\)|Need user", "{refused}", "{again}", "password"),
    (r"^(sensor|number|input_number|binary_sensor|switch)\.\S+ is (unavailable|unknown)", "Home Assistant has no reading for it: the sensor is {m2}.",
     "Check that the device has power and is on the network.", ""),
    (r"does not exist in Home Assistant", "Home Assistant no longer has that sensor.", "Edit the source and pick the sensor again.", "edit"),
    (r"Not found \(404\)", "{host} answers, but has no readings where this kind of device keeps them.",
     "Check that the right kind of device was chosen.", "edit"),
    (r"redirects", "{host} sends requests somewhere else.", "Use the address it redirects to.", "edit"),
    (r"(Name or service|nodename|No address associated|Temporary failure in name)", "The name {host} is not known on this network.",
     "Check the spelling, or use the IP address.", "edit"),
    (r"Connection refused", "{host} is there, but refuses the connection.", "Check the port, and that its local access is turned on.", "edit"),
    (r"No NUT server", "No UPS service answers at {host}.", "Check that NUT is running there and lets this device read it.", "edit"),
    (r"NUT has no UPS|UNKNOWN-UPS", "NUT is running there, but has no UPS by that name.", "Check the UPS name, or leave it blank for the first one.", "edit"),
    (r"NUT: DATA-STALE", "NUT has lost touch with the UPS.", "Check the UPS's USB cable.", ""),
    (r"NUT: ACCESS", "NUT does not let this device read it.", "Allow this device in NUT's settings.", ""),
    (r"broker refused", "The MQTT broker refused the connection.", "Check the user and password.", "password"),
    (r"^Connecting to |Disconnected from the broker", "Waiting for the MQTT broker at {host}.", "Check its address if this stays.", "edit"),
    (r"no message yet", "Connected to the broker. Nothing has been sent on the topic yet.", "Check the topic if this stays.", "edit"),
    (r"No complete VE\.Direct block", "Nothing readable comes from the VE.Direct cable.",
     "Check that the cable is in the VE.Direct socket and the device is on.", "edit"),
    (r"No answer on .*Newer Kasa|did not decode", "{host} does not answer the local Kasa protocol.",
     "Newer Kasa firmware has none. Read the plug through Home Assistant instead.", "edit"),
    (r"no energy meter|no ENERGY readings|has no meter", "{host} answers, but does not measure power.",
     "Choose a plug with a power meter.", "edit"),
    (r"None of the sensors named were found", "{host} answers, but has no power sensors by those names.",
     "Edit the source and find it again: the names are filled in for you.", "edit"),
    (r"No SunSpec marker|No inverter model", "{host} answers, but not as a SunSpec inverter.",
     "Turn on SunSpec Modbus TCP in the inverter's settings.", "edit"),
    (r"^The calibration for", "The shunt and the highest current do not go together.", "Check both values against the board.", "edit"),
    (r"is already open at", "Another source uses that adapter at a different speed.", "Devices on one adapter share its speed and parity.", "edit"),
    (r"^The device answered \d", "{it} answered with an error of its own.", "Restart it, then read again.", ""),
    (r"digest authentication", "{it} asks for a kind of password this tool cannot give.", "Read it through Home Assistant instead.", ""),
    (r"Illegal (data|function)|Not a standard Modbus", "The device is there, but has no readings where this model keeps them.", "Check that the right model was chosen.", "edit"),
    (r"The device reports model", "A different model answers.", "Edit the source and choose the model that is on its label.", "edit"),
    (r"not a number|cannot be decoded|not JSON|too large|closed in the middle|impossible length", "It answered with something that is not a reading.",
     "Check that the right kind of device was chosen.", "edit"),
    (r"no answer|did not answer|Not connected to|Could not connect|Could not open|No answer|closed the connection|timed out|No route|unreachable",
     "{it} does not answer.", "{check}", "edit"),
)


GEAR = {"usbtester": "USB tester", "dmm": "multimeter's cable", "eload": "electronic load"}


def plain(cfg: dict, raw: str) -> dict:
    """{"text", "todo", "fix"}: what is wrong, what to do, and which setting would fix it ("" when none would)."""
    raw = str(raw or "")
    if not raw:
        return {"text": "", "todo": "", "fix": ""}
    serial = bool(cfg.get("port"))
    fields = {"host": _host(cfg), "port": cfg.get("port", ""), "addr": f"0x{cfg['address']:02x}" if "address" in cfg else "",
              "it": "The device on the USB adapter" if serial else _host(cfg)[:1].upper() + _host(cfg)[1:],
              "check": "Check that it is switched on, the wiring, and the baud rate." if serial else
              "Check that it has power and is on this network, and its address."}
    if cfg.get("type") == "homeassistant":
        fields["it"], fields["host"] = "Home Assistant", "Home Assistant"
        fields["check"] = "Check that it is running, and its address."
    fields.update(gear=GEAR.get(cfg.get("type"), "device"), raw=raw[:160])
    if cfg.get("type") == "dmm" and not serial:
        fields["it"] = _host(cfg)[:1].upper() + _host(cfg)[1:]
    home = cfg.get("type") == "homeassistant"
    fields.update(secret="token" if home else "password", where=str(cfg.get("base_url")) if home else fields["host"],
                  refused="Home Assistant refused the access token." if home else f"{fields['host']} wants a password, or refused the one that is set.",
                  again="Set a new token, then read again." if home else "Set the password, then read again.")
    for pattern, text, todo, fix in ERRORS:
        m = re.search(pattern, raw)
        if m:
            fields["m2"] = m[2] if m.re.groups >= 2 else ""
            if fix == "password" and home:
                fix = "token"
            text = text.format(**fields)
            return {"text": text[:1].upper() + text[1:], "todo": todo.format(**fields), "fix": fix}
    return {"text": "It answered in a way this tool does not understand.",
            "todo": "Read it again. If it stays, check that the right kind of device was chosen.", "fix": "edit"}


# The log, in words ---------------------------------------------------------------

def story(event: dict, titles: dict[str, str], unit_of, cfgs: dict[str, dict]) -> dict | None:
    """One line of history from a logged event: {id, t, title, text, tone, icon, channel, group}. None for one not worth a line."""
    kind, data, source = event["kind"], event["data"], event["source"]
    cid, _, key = source.partition(".")
    name = titles.get(cid) or cid
    out = {"id": event["id"], "t": event["ts"], "title": name, "text": "", "tone": "", "icon": "info", "channel": cid, "group": "source"}
    if kind in ("alarm", "alarm-cleared"):
        what, unit = reading_name(key), unit_of(source)
        out["group"] = "alarm"
        if kind == "alarm":
            side = "over" if data.get("side") == "above" else "under"
            out.update(title=f"{name} went {side} {limit(data.get('limit'), unit)}", tone="bad", icon="alert",
                       text=f"{what} was {amount(data.get('value'), unit)}.")
        else:
            out.update(title=f"{name} is back inside its limit", tone="ok", icon="check",
                       text=f"{what} is {amount(data.get('value'), unit)}, after {span(event['ts'] - data.get('since', event['ts']))}.")
    elif kind in ("fault", "fault-cleared"):
        out["group"] = "alarm"
        gone = kind == "fault-cleared"
        fault = str(data.get("fault", ""))
        fault = fault if not re.match(r"^\w+\.\w+ is ", fault) else "A sensor has no reading in Home Assistant"
        out.update(title=f"{name}: {'no longer reports a fault' if gone else 'reports a fault'}", text=fault,
                   tone="ok" if gone else "warn", icon="check" if gone else "alert")
    elif kind == "error":
        said = plain(cfgs.get(cid, {"type": ""}), data.get("error", ""))
        out.update(title=f"{name} stopped answering", text=said["text"], tone="warn", icon="link")
    elif kind == "recovered":
        out.update(title=f"{name} answers again", tone="ok", icon="link")
    elif kind == "load-on":
        unit = data.get("unit", "")
        out.update(title=f"{name}: a load came on", icon="bolt", group="load",
                   text=f"Peak {amount(data.get('peak'), unit)} in the first second, then {amount(data.get('settled'), unit)}.")
    elif kind == "inrush":
        out.update(title=f"{name}: inrush caught", icon="bolt", group="load",
                   text=f"Peak {amount(data.get('peak'), 'A')}, {data.get('peak_ms', 0):g} ms after switch-on.")
    elif kind == "write":
        ops = {"set_voltage": "Voltage set to", "set_current": "Current limit set to", "output_on": "Output switched on",
               "output_off": "Output switched off"}
        text = ops.get(data.get("op"), "Changed")
        if data.get("op") in ("set_voltage", "set_current"):
            text += " " + amount(data.get("value"), "V" if data["op"] == "set_voltage" else "A")
        by = str(data.get("by", ""))
        out.update(title=f"{name}: {text[:1].lower() + text[1:]}", icon="power", group="supply", tone="" if data.get("ok", True) else "warn",
                   text=("By " + by + "." if by.startswith("the ") else "") + ("" if data.get("ok", True) else " The supply did not confirm it."))
    elif kind == "write-refused":
        out.update(title=f"{name}: nothing was sent", text="The supply's settings had changed since it was confirmed." if "changed" in
                   str(data.get("error")) else "The value was outside the supply's range.", icon="power", group="supply", tone="warn")
    elif kind == "usb-count":
        out.update(title=f"{data.get('name') or name} {'gave' if data.get('kind') == 'bank' else 'took'} {amount(data.get('wh'), 'Wh')}", icon="usb", group="load",
                   text=f"{data.get('ah', 0):.2f} Ah in {span(data.get('seconds', 0))}. {data.get('why', '')}".strip())
    elif kind == "discharge":
        out.update(title=f"{name}: {data.get('name') or 'a battery'} gave {data.get('ah', 0):.2f} Ah", icon="battery", group="load",
                   text=f"{amount(data.get('wh'), 'Wh')} at {amount(data.get('current'), 'A')} in {span(data.get('seconds', 0))}. {data.get('why', '')}".strip())
    elif kind == "discharge-stop":
        out.update(title=f"{name}: battery test paused", text=str(data.get("why", ""))[:200], icon="pause", group="load", tone="warn")
    elif kind == "run":
        out.update(title=f"{name} ran for {span(data.get('seconds', 0))}", icon="timer", group="supply",
                   text=f"{amount(data.get('wh'), 'Wh')}, {data.get('ah', 0):.2f} Ah, peak {amount(data.get('peak_a'), 'A')}. {data.get('why', '')}".strip())
    else:
        return None
    return out
