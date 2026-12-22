"""Remotes in other programs' words.

In: Flipper Zero .ir files, Pronto hex, Broadlink base64. Out: those, ESPHome, Tasmota and Home Assistant.

Where each format is written down: Flipper's InfraredFileFormats.md; Pronto in ESPHome's pronto_protocol.cpp and at
harctoolbox.org (IrpTransmogrifier's glossary); Broadlink in python-broadlink's protocol.md and remote.py; ESPHome in its
Remote Transmitter page and the encoders in components/remote_base; Tasmota in its IRsend command and its
"IRSend RAW Encoding" page, with the bit counts and bit orders of IRremoteESP8266, which it uses.

A file comes from anywhere: sizes are bounded, and names are only ever text.
"""

from __future__ import annotations

import base64
import binascii
import json
import re

from . import codes
from .codes import CodeError

FLIPPER = ("NEC", "NECext", "NEC42", "NEC42ext", "Samsung32", "RC6", "RC5", "RC5X", "SIRC", "SIRC15", "SIRC20", "Kaseikyo", "RCA")
PRONTO_HZ = 4145146                 # the clock a Pronto counts its carrier with
MOST_KEYS, MOST_BYTES = 200, 400_000
# The names of Flipper's own libraries, as a person reads them.
KNOWN = {"vol_up": "Volume Up", "vol_dn": "Volume Down", "vol_down": "Volume Down", "ch_next": "Channel Up", "ch_prev": "Channel Down", "ch_up": "Channel Up",
         "ch_dn": "Channel Down", "ch_down": "Channel Down", "ok": "OK", "tv": "TV", "hdmi": "HDMI", "av": "AV", "usb": "USB", "dvd": "DVD"}


SHORT = {"vol": "Volume", "ch": "Channel", "dn": "Down", "prev": "Previous", "fwd": "Forward", "rew": "Rewind", "rec": "Record"}


def key_name(name: str) -> str:
    """A file's name for a key as a label."""
    name = "".join(c for c in name if c.isprintable()).strip()
    low = name.lower()
    if low in KNOWN or low in SHORT and low not in ("vol", "ch", "dn"):
        return KNOWN.get(low) or SHORT[low]
    if "_" in name or name.islower() or name.isupper() and len(name) > 4 or " dn" in low or low.startswith(("vol ", "ch ")):
        return " ".join(_word(w) for w in name.replace("_", " ").split())[:24]
    return name[:24]


def _word(w: str) -> str:
    low = w.lower()
    if low in KNOWN:
        return KNOWN[low]
    if low in SHORT:
        return SHORT[low]
    return w[:1].upper() + (w[1:].lower() if w.isupper() and len(w) > 4 else w[1:])


# ---------- Flipper ----------

def from_flipper(text: str) -> tuple[list[dict], list[str]]:
    """([{"name", "signal"}], [what could not be read])."""
    if len(text) > MOST_BYTES:
        raise CodeError("That file is too big for a remote.")
    lines = text.replace("\r", "").split("\n")
    if not re.match(r"^\ufeff?Filetype: IR (signals|library) file\s*$", lines[0] if lines else ""):
        raise CodeError("That is not a Flipper Zero infrared file. The first line of one says IR signals file.")
    keys, wrong, now = [], [], {}

    def done() -> None:
        if not now.get("name"):
            return
        name = key_name(now["name"]) or f"Key {len(keys) + 1}"
        try:
            keys.append({"name": name, "signal": _flipper_signal(now)})
        except (CodeError, ValueError):
            wrong.append(name)
    for line in lines[1:]:
        if line.startswith("#"):
            continue
        key, mark, value = line.partition(":")
        if not mark:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "name":
            done()
            now = {}
            if len(keys) >= MOST_KEYS:
                wrong.append(f"everything after the first {MOST_KEYS} keys")
                break
        now[key] = value
    else:
        done()
    if not keys and not wrong:
        raise CodeError("There are no keys in that file.")
    return keys, wrong


def _flipper_signal(d: dict) -> dict:
    if d.get("type") == "raw":
        data = [int(x) for x in re.findall(r"[0-9]{1,7}", d.get("data", ""))[:codes.MOST]]
        return _named(data if len(data) % 2 else data[:-1], int(d.get("frequency", "38000")))
    parts = [bytes.fromhex(d.get(k, "")) for k in ("address", "command")]
    if any(len(p) != 4 for p in parts):
        raise CodeError("A number is not four bytes long.")
    return codes.check({"protocol": d.get("protocol", ""), "address": int.from_bytes(parts[0], "little"), "command": int.from_bytes(parts[1], "little")})


def to_flipper(keys: list[dict]) -> str:
    out = ["Filetype: IR signals file", "Version: 1"]
    for k in keys:
        s = k["signal"]
        out += ["#", "name: " + (re.sub(r"[^ -~]+", "?", k["name"]).strip() or "Key")]
        if s["protocol"] in FLIPPER:
            out += ["type: parsed", f"protocol: {s['protocol']}"] + [f"{n}: " + s[n].to_bytes(4, "little").hex(" ").upper() for n in ("address", "command")]
        else:
            data = s["data"] if s["protocol"] == "raw" else codes.once(s)
            out += ["type: raw", f"frequency: {codes.carrier(s)}", "duty_cycle: 0.330000", "data: " + " ".join(map(str, data[:codes.MOST - 1]))]
    return "\n".join(out) + "\n"


# ---------- Pronto ----------

def from_pronto(text: str) -> dict:
    """One learned code: 0000, the carrier, two lengths, then times counted in periods of the carrier."""
    words = text.split()
    if len(words) < 6 or len(words) > 2 * codes.MOST + 8 or not all(re.fullmatch(r"[0-9A-Fa-f]{4}", w) for w in words):
        raise CodeError("Pronto hex is groups of four digits, 0000 first, as in 0000 006D 0022 0002 0157 00AC.")
    n = [int(w, 16) for w in words]
    if n[0] != 0:
        raise CodeError("Only learned Pronto codes can be read here. They begin with 0000.")
    first, again = n[2], n[3]
    if not n[1] or len(n) != 4 + 2 * (first + again):
        raise CodeError("That Pronto code is not complete: it has fewer or more times than it says.")
    hz = PRONTO_HZ / n[1]
    pairs = n[4:4 + 2 * first] or n[4:]
    data = [max(1, round(x * 1e6 / hz)) for x in pairs[:-1]]
    return _named(data, round(hz / 100) * 100)


def to_pronto(s: dict) -> str:
    hz = codes.carrier(s)
    unit = round(PRONTO_HZ / hz)
    real = PRONTO_HZ / unit
    parts: list[list[int]] = [[], []]
    frames = codes.press(s)
    for part in parts:
        while True:
            times, gap, may_end = next(frames)
            part += [*times, gap]
            if may_end:
                break
    if s["protocol"] == "raw" or parts[0] == parts[1]:
        parts = [[], parts[0]]                             # nothing but a part that repeats
    numbers = [0, unit, len(parts[0]) // 2, len(parts[1]) // 2]
    for part in parts:
        numbers += [max(1, min(0xFFFF, round(x * real / 1e6))) for x in part]
    return " ".join(f"{x:04X}" for x in numbers)


def _named(data: list[int], hz: int) -> dict:
    """Times out of a file, as the protocol they are when that sends the same."""
    if not 20000 <= hz <= 60000:
        raise CodeError(f"A carrier of {hz / 1000:.0f} kHz cannot be sent here. 20 to 60 kHz can.")
    got = codes.understand(data)
    # Only when every part of it is that protocol: a longer code may begin with something that looks like one.
    return got["signal"] if got["signal"] and got["signal"]["protocol"] != "raw" and got["whole"] else codes.check({"protocol": "raw", "frequency": hz, "data": data[:codes.MOST]})


# ---------- Broadlink, and with it Home Assistant ----------

TICK = 8192 / 269                   # µs


def from_broadlink(text: str) -> dict:
    text = re.sub(r"\s+", "", text).removeprefix("b64:")
    try:
        d = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise CodeError("That is not a Broadlink code. One is a long line of letters and digits, most often beginning with JgB or Jg.") from None
    if len(d) < 6 or d[0] != 0x26:
        raise CodeError("That Broadlink code is for radio, not for infrared." if d[:1] in (b"\xb2", b"\xd7") else "That is not a Broadlink infrared code.")
    end, at, data = min(len(d), 4 + int.from_bytes(d[2:4], "little")), 4, []
    while at < end:
        v = d[at]
        at += 1
        if v == 0:
            if at + 2 > end:
                break
            v = d[at] << 8 | d[at + 1]
            at += 2
        data.append(max(1, round(v * TICK)))
    if len(data) % 2 == 0:
        data = data[:-1]
    if not data:
        raise CodeError("There is nothing in that code.")
    return _named(data, 38000)


def to_broadlink(s: dict) -> str:
    out = bytearray()
    for us in [*codes.once(s), 100_000]:
        n = max(1, round(us / TICK))
        out += bytes([n]) if n < 256 else bytes([0, min(n, 0xFFFF) >> 8, min(n, 0xFFFF) & 0xFF])
    body = bytes([0x26, 0]) + len(out).to_bytes(2, "little") + bytes(out)
    return base64.b64encode(body + bytes(-(len(body) + 4) % 16)).decode()      # the sender fills its packets to 16 bytes


def quoted(name: str) -> str:
    return json.dumps(name, ensure_ascii=False)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "key"


def _slugs(keys: list[dict]) -> list[str]:
    out: list[str] = []
    for k in keys:
        base, n = slug(k["name"]), 2
        name = base
        while name in out:
            name, n = f"{base}_{n}", n + 1
        out.append(name)
    return out


def to_home_assistant(title: str, keys: list[dict]) -> str:
    """A script for each key, for a Broadlink remote."""
    out = [f"# {title}", "# For Home Assistant's scripts.yaml, with a Broadlink RM. Put your own remote's entity in place of remote.broadlink."]
    for k, name in zip(keys, _slugs(keys)):
        out += [f"{slug(title)}_{name}:", f"  alias: {quoted(title + ' ' + k['name'])}", "  sequence:", "    - action: remote.send_command",
                "      target:", "        entity_id: remote.broadlink", "      data:", "        command:", f"          - {quoted('b64:' + to_broadlink(k['signal']))}"]
    return "\n".join(out) + "\n"


# ---------- ESPHome ----------

def _msb(bits: list[int]) -> int:
    return int("".join(map(str, bits)), 2)


def esphome_action(s: dict) -> list[str]:
    """remote_transmitter's action for a signal. Its values are the bits as they go out, the first one highest."""
    p, a, c = s["protocol"], s.get("address"), s.get("command")
    if p == "NEC":
        a, c, p = a | (~a & 0xFF) << 8, c | (~c & 0xFF) << 8, "NECext"
    if p == "NECext":
        return ["remote_transmitter.transmit_nec:", f"  address: 0x{a:04X}", f"  command: 0x{c:04X}"]
    if p == "Samsung32":
        return ["remote_transmitter.transmit_samsung:", f"  data: 0x{_msb(codes.bits_of(s)):08X}"]
    if p in codes.SIRC.values():
        bits = codes.bits_of(s)
        return ["remote_transmitter.transmit_sony:", f"  data: 0x{_msb(bits):0{(len(bits) + 3) // 4}X}", f"  nbits: {len(bits)}", "  repeat:", "    times: 3", "    wait_time: 25ms"]
    if p in ("RC5", "RC6"):
        return [f"remote_transmitter.transmit_{p.lower()}:", f"  address: 0x{a:02X}", f"  command: 0x{c:02X}"]
    if p == "JVC":
        return ["remote_transmitter.transmit_jvc:", f"  data: 0x{_msb(codes.bits_of(s)):04X}"]
    if p == "Denon":
        return ["remote_transmitter.transmit_denon:", f"  address: {a}", f"  command: {c}"]
    if p == "Kaseikyo":
        bits = codes.bits_of(s)
        return ["remote_transmitter.transmit_panasonic:", f"  address: 0x{_msb(bits[:16]):04X}", f"  command: 0x{_msb(bits[16:]):08X}"]
    data = codes.once(s)
    return ["remote_transmitter.transmit_raw:", f"  carrier_frequency: {codes.carrier(s)}Hz", "  code: [" + ", ".join(str(x if i % 2 == 0 else -x) for i, x in enumerate(data)) + "]"]


def to_esphome(title: str, keys: list[dict]) -> str:
    out = [f"# {title}", "# Set pin to the one your infrared LED is on.", "remote_transmitter:", "  pin: GPIO4", "  carrier_duty_percent: 50%", "", "button:"]
    for k in keys:
        lines = esphome_action(k["signal"])
        out += ["  - platform: template", f"    name: {quoted(title + ' ' + k['name'])}", "    on_press:", "      - " + lines[0]] + ["        " + x for x in lines[1:]]
    return "\n".join(out) + "\n"


# ---------- Tasmota ----------

def tasmota_line(s: dict) -> str:
    """IRsend's JSON, with the bits as they go out. What the common firmware has no name for goes out as times."""
    names = {"NEC": "NEC", "NECext": "NEC", "Samsung32": "SAMSUNG", "SIRC": "SONY", "SIRC15": "SONY", "SIRC20": "SONY", "JVC": "JVC", "Kaseikyo": "PANASONIC"}
    p = s["protocol"]
    if p in names:
        bits = codes.bits_of(s)
        extra = {"Repeat": 2} if names[p] == "SONY" else {}
        return "IRsend " + json.dumps({"Protocol": names[p], "Bits": len(bits), "Data": f"0x{_msb(bits):0{(len(bits) + 3) // 4}X}", **extra}, separators=(",", ":"))
    if p == "RC5":
        return "IRsend " + json.dumps({"Protocol": "RC5", "Bits": 12, "Data": f"0x{s['address'] << 6 | s['command']:X}"}, separators=(",", ":"))
    if p == "RC6":
        return "IRsend " + json.dumps({"Protocol": "RC6", "Bits": 20, "Data": f"0x{s['address'] << 8 | s['command']:X}"}, separators=(",", ":"))
    return f"IRsend {codes.carrier(s)}," + ",".join(map(str, codes.once(s)))


def to_tasmota(title: str, keys: list[dict]) -> str:
    return f"# {title}\n# One command for each key, for Tasmota's console or an MQTT message to cmnd/<device>/IRsend.\n" + \
        "".join(f"\n# {k['name']}\n{tasmota_line(k['signal'])}\n" for k in keys)


def to_pronto_list(title: str, keys: list[dict]) -> str:
    return f"{title}\n\n" + "".join(f"{k['name']}\n{to_pronto(k['signal'])}\n\n" for k in keys)


EXPORTS = {
    "flipper": ("Flipper Zero", ".ir", lambda t, k: to_flipper(k)),
    "esphome": ("ESPHome", "-esphome.yaml", to_esphome),
    "homeassistant": ("Home Assistant with a Broadlink", "-home-assistant.yaml", to_home_assistant),
    "tasmota": ("Tasmota", "-tasmota.txt", to_tasmota),
    "pronto": ("Pronto Hex", "-pronto.txt", to_pronto_list)}


# ---------- Whatever it is ----------

def anything(text: str) -> tuple[list[dict], list[str]]:
    """The keys in a file or in pasted text: Flipper, a list of names and Pronto codes, or Broadlink codes."""
    if len(text) > MOST_BYTES:
        raise CodeError("That is too big for a remote.")
    text = text.replace("\r", "").strip()
    if not text:
        raise CodeError("There is nothing in it.")
    if re.match(r"^\ufeff?Filetype:", text):
        return from_flipper(text)
    keys, wrong, name = [], [], ""
    lines = [x.strip() for x in text.split("\n") if x.strip() and not x.lstrip().startswith("#")]
    if all(re.fullmatch(r"[0-9A-Fa-f]{4}(\s+[0-9A-Fa-f]{4})*", x) for x in lines):
        lines = [" ".join(lines)] if lines[0].startswith("0000") and sum(x.startswith("0000") for x in lines) == 1 else lines
    for line in lines[:3 * MOST_KEYS]:
        m = re.match(r"^(?:(?!b64:)(.{1,40}?)\s*[:=,\t]\s*)?[\"'-]*\s*((?:[0-9A-Fa-f]{4}\s+){5,}[0-9A-Fa-f]{4}|(?:b64:)?J[gC][A-Za-z0-9+/=]{10,})[\"']?$", line)
        if not m:
            name = line if len(line) <= 40 else ""
            continue
        label = key_name(m[1] or name) or f"Key {len(keys) + 1}"
        name = ""
        try:
            keys.append({"name": label, "signal": from_pronto(m[2]) if re.match(r"^[0-9A-Fa-f]{4}\s", m[2]) else from_broadlink(m[2])})
        except CodeError as err:
            if len(lines) <= 2:
                raise
            wrong.append(f"{label}: {err}")
        if len(keys) >= MOST_KEYS:
            break
    if not keys:
        raise CodeError(wrong[0] if wrong else "No codes were found in it. A Flipper .ir file, Pronto hex and Broadlink base64 can be read.")
    return keys, wrong
