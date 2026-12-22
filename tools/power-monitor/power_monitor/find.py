"""Finds what can be read, so adding a source starts from a list instead of a form.

- The I2C pins: only addresses a supported chip can have, and only reads.
- Testers and meters on a USB port of their own: known by their USB id, from /sys.
- USB serial adapters: listed from /dev and /sys. None is opened until a person
  says so (`Tries`), and then it is only asked, never set.
- The network: smart plugs that announce themselves, or one address, asked over
  their own local API with GET.
- Home Assistant's sensors, with the token this device has.
- A UPS that NUT serves.

What comes back is a list of items, each with a channel's settings ready to try.
"""

from __future__ import annotations

import json
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from benchkit import regmap
from benchkit.codec import crc16_modbus
from benchkit.modbus import rtu_request
from benchkit.ports import holder
from benchkit.vedirect import VeDirectParser

from . import hid, mdns
from .channels import ENTITY, SENSOR, TESTERS, base_url
from .drivers import net
from .drivers.i2c import DIE_ID, MFG_TI, I2CBus
from .units import UNITS, measure_of, normalize
from .words import amount, reading_name

DEV = Path("/dev")
SYS = Path("/sys")
SERVICES = ["_shelly._tcp.local", "_esphomelib._tcp.local", "_http._tcp.local", "_home-assistant._tcp.local"]
HA_LIMIT = 24 * 1024 * 1024
# Boards that show as a serial port but are not a meter's adapter.
BOARDS = {"303a": "This is an ESP32 board, not a meter's adapter.", "2341": "This is an Arduino.", "2e8a": "This is a Raspberry Pi Pico.",
          "1366": "This is a debug probe.", "0483": "This may be a microcontroller board."}


def item(title: str, text: str = "", icon: str = "", config: dict | None = None, **more) -> dict:
    return {"title": title[:80], "text": text[:200], "icon": icon, "config": config, **more}


# The I2C pins ---------------------------------------------------------------------

def buses(dev: Path = DEV, sys: Path = SYS) -> list[int]:
    """Bus 1, the pins, and any USB I2C adapter. The Pi's other buses belong to the screen and the camera."""
    out = []
    for path in sorted(dev.glob("i2c-*"), key=lambda p: p.name):
        number = path.name[4:]
        if not number.isdigit():
            continue
        try:
            usb = "/usb" in str((sys / "class/i2c-dev" / path.name).resolve())
        except OSError:
            usb = False
        if number == "1" or usb:
            out.append(int(number))
    return out


def chip_at(bus: I2CBus, addr: int) -> dict | None:
    """Which chip answers at an address, from its identity registers. None when nothing does."""
    def read(reg: int) -> int | None:
        with bus.lock:
            try:
                return int.from_bytes(bus.read(addr, reg, 2), "big")
            except OSError:
                return None

    first = read(0x00)
    if first is None:
        return None
    if read(0x3E) == MFG_TI:
        die = (read(0x3F) or 0) >> 4
        chip = next((c for c, d in DIE_ID.items() if d == die and c != "ina226"), None)
        return {"chip": chip, "title": chip.upper()} if chip else {"chip": None, "title": "A TI power monitor this tool does not know"}
    if read(0xFE) == MFG_TI:
        die = read(0xFF) or 0
        if die >> 4 == 0x226:
            return {"chip": "ina226", "title": "INA226"}
        return {"chip": None, "title": {0x227: "INA260", 0x322: "INA3221"}.get(die >> 4, "A TI power monitor") + ", which this tool cannot read"}
    if addr < 0x4C and read(0x02) == 0x8000 and read(0x03) == 0x7FFF:
        return {"chip": "ads1115", "title": "ADS1115"}
    if first in (0x399F, 0x398D):
        return {"chip": "ina219", "title": "INA219"}
    return {"chip": None, "title": "A chip this tool does not know"}


def scan_i2c(numbers: list[int], factory=None, skip: set[tuple[int, int]] = frozenset()) -> list[dict]:
    """Every chip that answers at 0x40 to 0x4F. skip: (bus, address) already in use."""
    out = []
    for number in numbers:
        bus = I2CBus(number, factory)
        where = "on the I2C pins" if number == 1 else f"on I2C bus {number}"
        try:
            for addr in range(0x40, 0x50):
                if (number, addr) in skip:
                    continue
                got = chip_at(bus, addr)
                if got is None:
                    continue
                at = f"Address 0x{addr:02x} {where}"
                if got["chip"] == "ads1115":
                    out.append(item("ADS1115 for a current clamp", at, "sensor", {"type": "ads1115-ct", "bus": number, "address": addr}))
                elif got["chip"]:
                    out.append(item(f"{got['title']} current sensor", at, "chip", {
                        "type": "ina2xx", "chip": got["chip"], "bus": number, "address": addr,
                        "shunt_ohms": 0.015 if got["chip"] in ("ina238", "ina237", "ina228") else 0.1,
                        "max_current": 10.0 if got["chip"] in ("ina238", "ina237", "ina228") else 3.2 if got["chip"] == "ina219" else 0.8}))
                else:
                    out.append(item(got["title"], at, "chip", None))
        finally:
            bus.close()
    return out


# Testers and meters on USB ---------------------------------------------------------------

def gear(dev: Path = DEV, sys: Path = SYS) -> list[dict]:
    """The HID gear plugged in, each ready to be tried. Opens none: what the shared ids really are shows when one is tapped."""
    out = []
    for d in hid.devices(dev, sys):
        config = {"type": d["type"], "model": d["model"], "which": d["which"]}
        if d["type"] == "usbtester":
            title = TESTERS[d["model"]]
            if d["model"] == "c1" and "28" in d["name"]:
                title = "FNIRSI FNAC-28"
            icon, text = "usb", "A USB power tester, ready to read"
        elif d["type"] == "eload":
            icon, title, text = "battery", "Atorch DL24", "An electronic load, for battery tests"
        else:
            icon, title, text = "gauge", "Multimeter Cable", "The kind UNI-T sells for the UT61E+ and its family. Switch the meter on, and hold its USB button until an S shows."
        who = holder(d["path"])
        out.append(item(title, f"In use by {who}. Stop that first: hold its tile on the home screen." if who else text, icon, None if who else config, held=who))
    return out


# USB serial adapters ------------------------------------------------------------------

def adapters(dev: Path = DEV, sys: Path = SYS) -> list[dict]:
    """The serial adapters plugged in, by the name that stays the same: {"port", "tty", "title", "note", "held"}.

    held names the other tool that has it open. Opens none."""
    out = []
    folder = dev / "serial/by-id"
    try:
        links = sorted(folder.iterdir())
    except OSError:
        return out
    for link in links[:20]:
        tty = link.resolve().name
        name = re.sub(r"-if\d+(-port\d+)?$", "", link.name.removeprefix("usb-"))
        words = [w for w in name.split("_") if w]
        if len(words) > 1 and re.fullmatch(r"[0-9A-Fa-f:]{6,}|[A-Z0-9]{8,}|\d+", words[-1]):
            words.pop()                      # its serial number
        vendor = product = ""
        try:
            where = (sys / "class/tty" / tty / "device").resolve()
            for up in (where, *where.parents[:3]):
                if (up / "idVendor").exists():
                    vendor = (up / "idVendor").read_text().strip()
                    product = (up / "idProduct").read_text().strip() if (up / "idProduct").exists() else ""
                    break
        except OSError:
            pass
        try:
            if (int(vendor, 16), int(product, 16)) in hid.KNOWN:      # a tester's second face: it is read as what it is
                continue
        except ValueError:
            pass
        out.append({"port": f"/dev/serial/by-id/{link.name}", "tty": f"/dev/{tty}", "title": " ".join(words)[:60] or tty,
                    "note": BOARDS.get(vendor, ""), "held": holder(dev / tty)})
    return out


class Tries:
    """Tries the meters and supplies this tool knows on one adapter, a question at a time. Nothing is written to a register."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.job: dict = {"state": "idle"}
        self.halt = threading.Event()
        self.lock = threading.Lock()

    def start(self, port: str) -> dict:
        with self.lock:
            if self.job["state"] == "trying":
                return self.job
            self.halt.clear()
            self.job = {"state": "trying", "port": port, "step": 0, "of": 0, "trying": "", "found": [], "error": ""}
            threading.Thread(target=self._go, args=(port, self.job), name="serial-tries", daemon=True).start()
            return self.job

    def _go(self, port: str, job: dict) -> None:
        steps = [("Atorch DL24 load", 9600, self._atorch), ("Victron VE.Direct", 19200, self._vedirect), ("Korad supply", 9600, self._korad),
                 ("Owon multimeter or supply", 115200, self._owon), ("SCPI multimeter", 9600, self._scpi)]
        maps = [m for m in self.ctx.maps.values() if m["transport"] != "tcp"]
        for m in sorted(maps, key=lambda m: (m["defaults"].get("baudrate", 9600), m["title"])):
            steps.append((m["title"], m["defaults"].get("baudrate", 9600), lambda dev, port, m=m: self._modbus(dev, port, m)))
        job["of"] = len(steps)
        try:
            for i, (title, baud, ask) in enumerate(steps):
                if self.halt.is_set():
                    job["state"] = "stopped"
                    return
                job.update(step=i + 1, trying=title)
                dev = self.ctx.open_serial(port, baud, 0.05)
                try:
                    got = ask(dev, port)
                finally:
                    dev.close()
                if got:
                    job["found"] = [*job["found"], got]
            job["state"] = "done"
        except Exception as err:  # noqa: BLE001 - the adapter went, or is in use: said in words by the page's API
            job.update(state="failed", error=str(err))

    @staticmethod
    def _gather(dev, seconds: float, want: int = 0, limit: int = 1024) -> bytes:
        """What comes back: up to `want` bytes, or until the line has gone quiet."""
        buf, end, quiet = b"", time.monotonic() + seconds, None
        while time.monotonic() < end and len(buf) < limit:
            chunk = dev.read(min(max(getattr(dev, "in_waiting", 0) or 1, 1), 256))
            if chunk:
                buf += chunk
                quiet = None
                if want and len(buf) >= want:
                    break
            elif buf:
                quiet = quiet or time.monotonic()
                if time.monotonic() - quiet > 0.08:
                    break
        return buf

    def _vedirect(self, dev, port: str) -> dict | None:
        parser, end = VeDirectParser(), time.monotonic() + 2.4          # it speaks by itself, once a second
        while time.monotonic() < end and not self.halt.is_set():
            for block in parser.feed(self._gather(dev, 0.3)):
                if block["ok"]:
                    got = block["decoded"]
                    values = [f"{reading_name(k)} {amount(v['value'], v.get('unit', ''))}" for k, v in got.items() if v.get("value") is not None and v.get("unit")]
                    return item("Victron device on VE.Direct", ", ".join(values[:3]), "battery", {"type": "vedirect", "port": port})
        return None

    def _korad(self, dev, port: str) -> dict | None:
        dev.write(b"*IDN?")
        said = self._gather(dev, 0.7).decode("ascii", "replace")
        if re.search(r"KORAD|KA\d{4}|TENMA|RND|VELLEMAN", said, re.I):
            return item("Korad bench supply", re.sub(r"[^\x20-\x7e]", "", said)[:60], "sliders", {"type": "scpi", "model": "korad-ka3005p", "port": port})
        return None

    def _owon(self, dev, port: str) -> dict | None:
        dev.write(b"*IDN?\n")
        said = self._gather(dev, 0.7).decode("ascii", "replace")
        return instrument(said, {"port": port})

    def _scpi(self, dev, port: str) -> dict | None:
        """Any other bench instrument. An Owon at this speed was set to it in its menu."""
        dev.write(b"*IDN?\n")
        return instrument(self._gather(dev, 0.7).decode("ascii", "replace"), {"port": port}, 9600)

    def _atorch(self, dev, port: str) -> dict | None:
        """A DL24 sends a report by itself every second, so it is listened for before anything is asked."""
        buf, end = b"", time.monotonic() + 1.4
        while time.monotonic() < end and not self.halt.is_set() and b"\xff\x55\x01\x02" not in buf:
            buf = (buf + self._gather(dev, 0.3))[-400:]
        if b"\xff\x55\x01\x02" not in buf:
            return None
        self._gather(dev, 0.2)
        dev.write(b"\xb1\xb2\x11\x00\x00\xb6")
        m = re.search(rb"\xca\xcb(...)\xce\xcf", self._gather(dev, 0.4), re.S)
        return item("Atorch DL24 load", f"{amount(int.from_bytes(m[1], 'big') / 1000, 'V')} on its clamps" if m else "It sends its readings", "battery",
                    {"type": "eload", "model": "dl24-serial", "port": port})

    def _read(self, dev, unit: int, block: dict) -> list[int] | None:
        """One read request. None for silence, a refusal, or a wrong checksum."""
        fc = {"holding": 3, "input": 4}.get(block["table"])
        if fc is None:
            return None
        dev.write(rtu_request(unit, fc, block["start"], block["count"]))
        want = 5 + 2 * block["count"]
        got = self._gather(dev, 0.6 if getattr(dev, "baudrate", 9600) > 4800 else 1.2, want)
        time.sleep(0.02)
        if len(got) < want or got[0] != unit or got[1] != fc or got[2] != 2 * block["count"]:
            return None
        frame = got[:want]
        if crc16_modbus(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
            return None
        return [int.from_bytes(frame[i:i + 2], "big") for i in range(3, want - 2, 2)]

    def _modbus(self, dev, port: str, m: dict) -> dict | None:
        unit = m["defaults"].get("unit", 1)
        ident = m.get("identify")
        if ident:
            reg = m["registers"][ident["register"]]
            raw = self._read(dev, unit, {"table": reg["table"], "start": reg["address"], "count": reg["words"]})
            if not raw or not ident.get("min", raw[0]) <= raw[0] <= ident.get("max", raw[0]) or raw[0] in ident.get("exclude", []):
                return None
        decoded: dict = {}
        wanted = [n for n, r in m["registers"].items() if r["table"] in ("holding", "input") and
                  (r["measure"] in ("voltage", "current", "power", "frequency", "soc") or r["measure"] == "state" and (r["enum"] or r["faults"]))]
        for block in regmap.read_plan(m, wanted)[:4]:
            raw = self._read(dev, unit, block)
            if raw is None:
                return None
            decoded.update(regmap.decode_block(m, block["table"], block["start"], raw))
        odd = [n for n, v in decoded.items() if v["measure"] == "state" and v["raw"] != 0
               and v["raw"] not in m["registers"][n]["enum"] and v["raw"] not in m["registers"][n]["faults"]]
        if not plausible(decoded, bool(ident), bool(odd)):
            return None
        values = [f"{reading_name(k)} {amount(v['value'], v['unit'])}" for k, v in decoded.items() if v["unit"] in ("W", "V", "A", "Hz") and k in wanted]
        return item(m["title"], ", ".join(values[:4]), "sliders" if m["supply"] else "bus", {"type": "modbus", "map": m["id"], "transport": "rtu", "port": port})


def instrument(said: str, at: dict, baudrate: int = 0) -> dict | None:
    """What answered *IDN? with this. An Owon meter and an Owon supply differ only in the model they give."""
    said = re.sub(r"[^\x20-\x7e]", "", said)[:120]
    speed = {"baudrate": baudrate} if baudrate and "port" in at else {}
    where = {**at, **speed} if "port" in at else {**at, "transport": "tcp"}
    if re.search(r"XDM\s?\d{3}", said, re.I):
        m = re.search(r"XDM\s?\d{3,4}[A-Z]?", said, re.I)
        return item(f"OWON {m[0].upper()} multimeter", said[:60], "gauge", {"type": "dmm", "model": "owon-xdm", **where})
    if re.search(r"OWON|SPE\d", said, re.I) and not baudrate:
        return item("Owon bench supply", said[:60] if "port" in at else f"At {at['host']}", "sliders", {"type": "scpi", "model": "owon-spe", **where})
    parts = [p.strip() for p in said.split(",")]
    if len(parts) >= 3 and re.search(r"DMM|SDM|DM\d|344\d\d|2000|2100|2110|2010|HMC8012|GDM|34[14]\d", parts[1], re.I):
        return item(f"{parts[0].title()} {parts[1]} multimeter"[:60], "It answers as a SCPI meter", "gauge", {"type": "dmm", "model": "scpi", **where})
    return None


def plausible(decoded: dict[str, dict], identified: bool, odd: bool = False) -> bool:
    """Whether registers read by a map make sense as what it says they are. Another device's answer seldom does.

    odd: a state or flag register holds a value the map has no word for.
    """
    volts = [v["value"] for v in decoded.values() if v["measure"] == "voltage" and v["value"] is not None]
    if any(abs(v) > 1500 or v != v for v in volts):
        return False
    if identified:
        return True
    hertz = [v["value"] for v in decoded.values() if v["measure"] == "frequency" and v["value"] is not None]
    if hertz:
        return all(45 <= h <= 65 for h in hertz) and any(80 <= v <= 520 for v in volts)
    charge = [v["value"] for v in decoded.values() if v["measure"] == "soc" and v["value"] is not None]
    if any(not 0 <= c <= 100 for c in charge):
        return False
    cells = [v["value"] for k, v in decoded.items() if k == "battery_voltage" and v["value"] is not None]
    if cells:
        return all(7 <= c <= 70 for c in cells)
    # A plain DC meter has little to tell it by, and its neighbour reads as one at a tenth of the voltage:
    # its flags have to be ones the map knows.
    if odd:
        return False
    amps = [v["value"] for v in decoded.values() if v["measure"] == "current" and v["value"] is not None]
    return any(0.5 <= v <= 400 for v in volts) and all(abs(a) <= 400 for a in amps)


# Plugs and meters on the network ----------------------------------------------------------

def _at(host: str, port: int = 80) -> dict:
    return {"host": host, **({} if port == 80 else {"http_port": port})}


def _spaced(model: str) -> str:
    """Plus1PM is Plus 1PM on the box."""
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", model)[:40]


def ask_shelly(host: str, port: int = 80) -> list[dict]:
    about = net.get_json(net._url({"host": host, "http_port": port}, "/shelly"))
    if not isinstance(about, dict):
        return []
    if about.get("gen"):
        model = f"Shelly {_spaced(str(about.get('app') or ''))}".strip()
        name = str(about.get("name") or model)
        base = {"type": "shelly", "gen": 2, **_at(host, port)}
        if about.get("auth_en"):
            return [item(name, f"{model} at {host}, with a password", "plug", {**base, "index": 0}, needs="password")]
        status = net.get_json(net._url({"host": host, "http_port": port}, "/rpc/Shelly.GetStatus"))
        out = []
        switches = sorted(k for k in status if k.startswith("switch:") and "apower" in (status[k] or {}))
        for key in switches[:8]:
            n = int(key.split(":")[1])
            out.append(item(name + (f", switch {n + 1}" if len(switches) > 1 else ""), f"{model} at {host}, {amount(net._num(status[key]['apower']), 'W')}",
                            "plug", {**base, "index": n}))
        return out or [item(name, f"{model} at {host}. It has no power meter this tool can read.", "plug", None)]
    if "type" in about and "mac" in about:
        base, name = {"type": "shelly", "gen": 1, **_at(host, port)}, f"Shelly {about['type']}"
        if about.get("auth"):
            return [item(name, f"At {host}, with a password", "plug", {**base, "index": 0}, needs="password")]
        meters = net._num(about.get("num_emeters")) or net._num(about.get("num_meters")) or 0
        return [item(name + (f", meter {n + 1}" if meters > 1 else ""), f"At {host}", "plug", {**base, "index": n}) for n in range(int(min(meters, 8)))] \
            or [item(name, f"At {host}. It has no power meter.", "plug", None)]
    return []


def ask_tasmota(host: str, port: int = 80) -> list[dict]:
    got = net.get_json(net._url({"host": host, "http_port": port}, "/cm?cmnd=Status%208"))
    base = {"type": "tasmota", **_at(host, port)}
    if isinstance(got, dict) and got.get("WARNING"):
        return [item("Tasmota plug", f"At {host}, with a password", "plug", base, needs="password")]
    if not isinstance(got, dict) or "StatusSNS" not in got:
        return []
    energy = got["StatusSNS"].get("ENERGY")
    if not isinstance(energy, dict):
        return [item("Tasmota device", f"At {host}. It has no power meter.", "plug", None)]
    power = energy.get("Power")
    return [item("Tasmota plug", f"At {host}, {amount(net._num(power[0] if isinstance(power, list) and power else power), 'W')}", "plug", base)]


def ask_esphome(host: str, port: int = 80, name: str = "", seconds: float = 2.5) -> list[dict]:
    """An ESPHome device lists its sensors on its event stream. Its names fill in the settings."""
    sensors: dict[str, list[str]] = {"power": [], "voltage": [], "current": [], "energy": []}
    now: dict[str, float] = {}
    title, heard, end = name, False, time.monotonic() + seconds
    req = urllib.request.Request(net._url({"host": host, "http_port": port}, "/events"), headers={"Accept": "text/event-stream"})
    base = {"type": "esphome", **_at(host, port)}
    try:
        with net._OPENER.open(req, timeout=net.TIMEOUT) as reply:
            if "event-stream" not in reply.headers.get("content-type", ""):
                return []
            size, buf = 0, b""
            while time.monotonic() < end and size < 128 * 1024:
                try:
                    chunk = reply.read1(4096)
                except (TimeoutError, OSError):
                    break
                if not chunk:
                    break
                size += len(chunk)
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    if not line.startswith(b"data:"):
                        continue
                    try:
                        data = json.loads(line[5:])
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    heard = True
                    title = title or str(data.get("title") or "")[:60]
                    ident = str(data.get("id") or "")
                    if not re.match(r"^sensor[-/]", ident):
                        continue
                    label = str(data.get("name") or re.sub(r"^sensor[-/]", "", ident))
                    unit = str(data.get("uom") or (str(data.get("state", "")).rsplit(" ", 1) + [""])[1]).strip()
                    kind = {"W": "power", "V": "voltage", "A": "current", "Wh": "energy"}.get(UNITS.get(unit.lower(), (1, ""))[1])
                    if kind and SENSOR.match(label) and label not in sensors[kind]:
                        sensors[kind].append(label)
                        if kind == "power" and "power" not in now and net._num(data.get("value")) is not None:
                            now["power"] = normalize(net._num(data["value"]), unit)[0]
    except urllib.error.HTTPError as err:
        if err.code == 401 and "esphome" in (err.headers.get("WWW-Authenticate", "") + title).lower() or err.code == 401 and name:
            return [item(name or "ESPHome device", f"At {host}, with a password", "plug", base, needs="password")]
        return []
    except (urllib.error.URLError, OSError):
        return []
    if not heard:
        return []
    if not sensors["power"] and not sensors["current"]:
        return [item(title or "ESPHome device", f"At {host}. It does not measure power.", "plug", None)]
    picked = {k: v[0] for k, v in sensors.items() if v}
    picked.update({k: "" for k, v in sensors.items() if not v})
    return [item(title or "ESPHome plug", f"ESPHome at {host}" + (f", {amount(now['power'], 'W')}" if now else ""), "plug", {**base, "sensors": picked},
                 choices={k: v[:30] for k, v in sensors.items()})]


def ask_iotawatt(host: str, port: int = 80) -> list[dict]:
    path, base = "/status?inputs&outputs", {"type": "iotawatt", **_at(host, port)}
    try:
        got = net.get_json(net._url({"host": host, "http_port": port}, path))
    except net.SourceError as err:
        if "password" in str(err) and "iotawatt" in _realm(host, port, path):
            return [item("IoTaWatt", f"At {host}, with a password", "gauge", base, needs="password")]
        return []
    # A first generation Shelly has a list of inputs there too: its switches, which measure nothing.
    inputs = [i for i in got.get("inputs") or [] if isinstance(i, dict) and "channel" in i] if isinstance(got, dict) else []
    if not any("Watts" in i or "Vrms" in i for i in inputs):
        return []
    n = sum(1 for i in inputs if "Watts" in i)
    return [item("IoTaWatt", f"At {host}, {n} circuit{'' if n == 1 else 's'}", "gauge", base)]


def _realm(host: str, port: int, path: str) -> str:
    """What a device that wants a password calls itself when it asks, in lower case."""
    try:
        net._OPENER.open(net._url({"host": host, "http_port": port}, path), timeout=net.TIMEOUT).close()
    except urllib.error.HTTPError as err:
        return err.headers.get("WWW-Authenticate", "").lower()
    except (urllib.error.URLError, OSError):
        pass
    return ""


def ask_kasa(host: str) -> list[dict]:
    from .channels import check
    cfg = check({"type": "kasa", "id": "find", "host": host})
    rd = net.Kasa(cfg, None).read_sync()
    return [item(rd.info.get("alias", "Kasa plug"), f"Kasa {rd.info.get('model', 'plug')} at {host}, {amount(rd.values['power']['value'], 'W')}", "plug",
                 {"type": "kasa", "host": host})]


def ask_nut(host: str, port: int = 3493) -> list[dict]:
    out = []
    for line in net.nut_query(host, port, "LIST UPS", timeout=2.0):
        if line.startswith("UPS "):
            _, name, *rest = line.split(" ", 2)
            said = net._unquote(rest[0]) if rest else ""
            where = "On this device" if host in ("127.0.0.1", "localhost") else f"At {host}"
            out.append(item(said if said and said.lower() != "description unavailable" else f"UPS {name}", f"{where}, through NUT as {name}", "ups",
                            {"type": "nut", "host": host, "ups": name, **({} if port == 3493 else {"tcp_port": port})}))
    return out[:12]


def ask_home(host: str, port: int = 8123) -> list[dict]:
    got = net.get_json(f"http://{host}:{port}/manifest.json")
    if isinstance(got, dict) and "home assistant" in str(got.get("name", "")).lower():
        return [item("Home Assistant", f"At {host}", "home", None, base_url=f"http://{host}:{port}")]
    return []


def _tcp_read(host: str, port: int, unit: int, start: int, count: int) -> list[int] | None:
    with socket.create_connection((host, port), timeout=2.0) as sock:
        sock.settimeout(2.0)
        sock.sendall(struct.pack(">HHHBBHH", 1, 0, 6, unit, 3, start, count))
        head = net._recv(sock, 9)
        if head[7] != 3 or head[8] != 2 * count:
            return None
        body = net._recv(sock, head[8])
    return [int.from_bytes(body[i:i + 2], "big") for i in range(0, len(body), 2)]


def ask_modbus(host: str, maps: dict) -> list[dict]:
    """A SunSpec inverter by its marker, a supply by its model number, or just something that speaks Modbus."""
    socket.create_connection((host, 502), timeout=2.0).close()
    for base in (40000, 0, 50000):
        try:
            if _tcp_read(host, 502, 1, base, 2) == [0x5375, 0x6E53]:
                return [item("Solar inverter", f"SunSpec at {host}", "sun", {"type": "sunspec", "host": host})]
        except (OSError, net.SourceError):
            continue
    for m in maps.values():
        ident = m.get("identify")
        if not ident:
            continue
        reg = m["registers"][ident["register"]]
        try:
            raw = _tcp_read(host, 502, m["defaults"].get("unit", 1), reg["address"], 1) if reg["table"] == "holding" else None
        except (OSError, net.SourceError):
            continue
        if raw and ident.get("min", raw[0]) <= raw[0] <= ident.get("max", raw[0]) and raw[0] not in ident.get("exclude", []):
            return [item(m["title"], f"Modbus at {host}", "sliders" if m["supply"] else "bus", {"type": "modbus", "map": m["id"], "transport": "tcp", "host": host})]
    return [item("A Modbus device", f"At {host}. Choose its model.", "bus", None, model=host)]


def ask_scpi(host: str) -> list[dict]:
    with socket.create_connection((host, 5025), timeout=2.0) as sock:
        sock.settimeout(1.5)
        sock.sendall(b"*IDN?\n")
        said = sock.recv(200).decode("ascii", "replace")
    got = instrument(said, {"host": host})
    return [got] if got else []


def identify(host: str, maps: dict, ports: dict | None = None) -> list[dict]:
    """Everything this tool can read at one address, asked all at once."""
    p = {"http": 80, "nut": 3493, "home": 8123, **(ports or {})}
    asks = [lambda: ask_shelly(host, p["http"]), lambda: ask_tasmota(host, p["http"]), lambda: ask_esphome(host, p["http"]),
            lambda: ask_iotawatt(host, p["http"]), lambda: ask_kasa(host), lambda: ask_nut(host, p["nut"]), lambda: ask_home(host, p["home"]),
            lambda: ask_modbus(host, maps), lambda: ask_scpi(host)]
    return [i for got in together(asks) for i in got]


def together(asks: list) -> list[list[dict]]:
    """Run each, a few at a time. One that fails has found nothing."""
    def safe(ask):
        try:
            return ask() or []
        except Exception:  # noqa: BLE001 - whatever a stranger's device answers, it is only "not one of ours"
            return []

    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="find") as pool:
        return list(pool.map(safe, asks))


# Home Assistant -------------------------------------------------------------------------

TAIL = re.compile(r"[ _](active|apparent|reactive|total|today|daily|monthly|current|consumption|power|voltage|energy|factor|frequency|"
                  r"battery|level|charge|usage|now|sum|import|export|\d)$", re.I)
WANTED = {"W": "power", "V": "voltage", "A": "current", "Wh": "energy"}


def _stem(text: str) -> str:
    while (short := TAIL.sub("", text)) != text:
        text = short
    return text


def ha_sensors(url: str, token: str) -> list[dict]:
    """Home Assistant's power sensors, put together by device: [{"title", "text", "readings": [...]}], those with watts first."""
    if not token:
        raise net.SourceError("No Home Assistant token on this device (secret ha-token)")
    req = urllib.request.Request(f"{base_url(url)}/api/states", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with net._OPENER.open(req, timeout=12) as reply:
            body = reply.read(HA_LIMIT + 1)
    except urllib.error.HTTPError as err:
        raise net.SourceError("The device asked for a password, or refused the one set (401)" if err.code == 401 else f"The device answered {err.code}") from err
    except (urllib.error.URLError, OSError) as err:
        raise net.SourceError(f"No answer from {url}: {getattr(err, 'reason', err)}") from err
    if len(body) > HA_LIMIT:
        raise net.SourceError("The answer is too large")
    try:
        states = json.loads(body)
    except ValueError as err:
        raise net.SourceError("The answer is not JSON") from err
    groups: dict[str, dict] = {}
    for state in states if isinstance(states, list) else []:
        entity = str(state.get("entity_id", "")) if isinstance(state, dict) else ""
        if not entity.startswith("sensor.") or not ENTITY.match(entity):
            continue
        attrs = state.get("attributes") or {}
        unit = UNITS.get(str(attrs.get("unit_of_measurement") or "").lower(), (1, ""))[1]
        kind = WANTED.get(unit) or ("soc" if unit == "%" and attrs.get("device_class") == "battery" else None)
        if not kind:
            continue
        value = net._num(state.get("state"))
        if value is not None:
            value = normalize(value, str(attrs["unit_of_measurement"]))[0]
        name = " ".join(str(attrs.get("friendly_name") or entity.removeprefix("sensor.").replace("_", " ").title()).split())
        stem = _stem(entity.removeprefix("sensor."))
        group = groups.setdefault(stem, {"id": stem, "title": _stem(name)[:80] or name[:80], "readings": []})
        group["readings"].append({"entity_id": entity, "name": name[:100], "kind": kind, "unit": unit, "value": value})
    out = []
    for group in groups.values():
        kinds = [r["kind"] for r in group["readings"]]
        if not {"power", "current", "voltage"} & set(kinds):
            continue
        order = ["power", "voltage", "current", "energy", "soc"]
        group["readings"].sort(key=lambda r: (order.index(r["kind"]), r["value"] is None, len(r["entity_id"]), r["entity_id"]))
        used: set[str] = set()
        for r in group["readings"]:              # the names they get in the channel: power, voltage, then power-2
            key, n = r["kind"], 2
            while key in used:
                key, n = f"{r['kind']}-{n}", n + 1
            used.add(key)
            r["key"] = key
        first: dict[str, dict] = {}
        for r in group["readings"]:
            first.setdefault(r["kind"], r)
        group["text"] = ", ".join(amount(r["value"], r["unit"]) for r in list(first.values())[:3] if r["value"] is not None) or "No reading now"
        group["picked"] = [r["entity_id"] for r in first.values()]
        group["power"] = "power" in kinds
        out.append(group)
    out.sort(key=lambda g: (not g["power"], g["title"].lower()))
    return out[:600]


# All of it ----------------------------------------------------------------------------------

def same_source(a: dict, b: dict) -> bool:
    """Whether two channels' settings read the same thing."""
    if a.get("type") != b.get("type"):
        return False
    if "which" in a or "which" in b:  # blank is the only one of its kind there was
        return a.get("model") == b.get("model") and (a.get("which") == b.get("which") or not a.get("which") or not b.get("which"))
    if a["type"] == "nut":           # no name is the first UPS it lists, which is mostly the only one
        return a.get("host") == b.get("host") and (a.get("ups") == b.get("ups") or not a.get("ups") or not b.get("ups"))
    keys = {"ina2xx": ("bus", "address"), "ads1115-ct": ("bus", "address"), "shelly": ("host", "index"),
            "modbus": ("host", "port", "unit"), "scpi": ("host", "port"), "vedirect": ("port",), "dmm": ("host", "port"), "eload": ("port",)}.get(a["type"], ("host",))
    return a["type"] not in ("homeassistant", "mqtt", "demo") and all(a.get(k) == b.get(k) or k in ("unit", "index") and a.get(k, 0) == b.get(k, 0) for k in keys)


class Finder:
    """One look round, in parts that each finish when they finish. The page asks for `state` while it runs."""

    GROUPS = ("gear", "i2c", "usb", "network", "home", "ups")

    def __init__(self, poller, ctx, dev: Path = DEV, sys: Path = SYS, browse=mdns.browse) -> None:
        self.poller, self.ctx, self.dev, self.sys, self.browse = poller, ctx, dev, sys, browse
        self.groups: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.at = 0.0
        self.gear_at, self.gear_now = 0.0, []
        self.heard: dict[tuple, tuple[float, dict]] = {}      # services, by type and name, and when

    def start(self) -> None:
        with self.lock:
            if any(g["state"] == "looking" for g in self.groups.values()) and time.time() - self.at < 40:
                return
            self.at = time.time()
            self.groups = {g: {"state": "looking", "items": [], "says": ""} for g in self.GROUPS}
            groups = self.groups
        for look, names in ((self._gear, ("gear",)), (self._i2c, ("i2c",)), (self._usb, ("usb",)), (self._network, ("network", "home")), (self._ups, ("ups",))):
            threading.Thread(target=self._run, args=(look, names, groups), name=f"find-{names[0]}", daemon=True).start()

    @staticmethod
    def _run(look, names, groups: dict) -> None:
        try:
            look(groups)
        except Exception:  # noqa: BLE001 - a look that fails has found nothing, and says so
            groups[names[0]]["says"] = groups[names[0]]["says"] or "This part of the search did not work. Search again."
        for name in names:
            groups[name]["state"] = "done"

    def _i2c(self, groups: dict) -> None:
        numbers = [1] if self.ctx.smbus_factory else buses(self.dev, self.sys)
        if not numbers:
            groups["i2c"]["says"] = "I2C is off on this device. Turn it on in the device's own settings to use a current sensor on its pins."
            return
        groups["i2c"]["items"] = scan_i2c(numbers, self.ctx.smbus_factory, {(c["bus"], c["address"]) for c in self.poller.channels if c["type"] in ("ina2xx", "ads1115-ct")})

    def _gear(self, groups: dict) -> None:
        groups["gear"]["items"] = gear(self.dev, self.sys)

    def fresh(self) -> list[dict]:
        """Gear in a USB port that no source reads yet. A look in /sys, and not more often than every three seconds."""
        if time.time() - self.gear_at > 3:
            self.gear_at, self.gear_now = time.time(), gear(self.dev, self.sys)
        return [i for i in self.gear_now if i["config"] and not any(same_source(c, i["config"]) for c in self.poller.channels)]

    def _usb(self, groups: dict) -> None:
        groups["usb"]["items"] = [item(a["title"], f"In use by {a['held']}. To use it here, stop that first: hold its tile on the home screen.", "usb",
                                       held=a["held"]) if a["held"] else
                                  item(a["title"], a["note"] or "A USB serial adapter. A meter or a supply may be on it.", "usb", None,
                                       port=a["port"], tty=a["tty"], board=bool(a["note"])) for a in adapters(self.dev, self.sys)]

    def _network(self, groups: dict) -> None:
        # Not every device answers each time, so what was heard in the last quarter hour still counts.
        now = time.time()
        self.heard = {k: v for k, v in self.heard.items() if now - v[0] < 900}
        self.heard.update({(s["type"], s["name"]): (now, s) for s in self.browse(SERVICES)})
        seen = [s for _t, s in self.heard.values()]
        web = {s["address"] for s in seen if s["type"] == "_http"}
        asks, quiet, taken = [], 0, set()
        for s in seen:
            name, host, port = s["name"].lower(), s["address"], s["port"] or 80
            if s["type"] == "_home-assistant":
                groups["home"]["items"] = [*groups["home"]["items"], item("Home Assistant", f"{s['name']} at {host}", "home", None, base_url=f"http://{host}:{s['port'] or 8123}")]
            elif s["type"] == "_esphomelib":
                if host in web:
                    label = s["txt"].get("friendly_name") or s["name"]
                    asks.append(lambda host=host, label=label: ask_esphome(host, 80, label))
                else:
                    quiet += 1
            elif host in taken:
                continue
            elif s["type"] == "_shelly" or name.startswith("shelly"):
                taken.add(host)
                asks.append(lambda host=host, port=port: ask_shelly(host, port))
            elif name.startswith("tasmota"):
                taken.add(host)
                asks.append(lambda host=host, port=port: ask_tasmota(host, port))
            elif name.startswith("iotawatt"):
                taken.add(host)
                asks.append(lambda host=host, port=port: ask_iotawatt(host, port))
        found = [i for got in together(asks) for i in got]
        groups["network"]["items"] = [i for i in found if i["config"]]
        rest = len(found) - len(groups["network"]["items"])
        says = []
        if rest:
            says.append(f"{rest} more smart device{' has' if rest == 1 else 's have'} no power meter.")
        if quiet:
            says.append(f"{quiet} ESPHome device{' has' if quiet == 1 else 's have'} no local web page. Read {'it' if quiet == 1 else 'them'} through Home Assistant.")
        groups["network"]["says"] = " ".join(says)

    def _ups(self, groups: dict) -> None:
        groups["ups"]["items"] = together([lambda: ask_nut("127.0.0.1")])[0]

    def state(self) -> dict:
        """The groups, each item marked with the source that already reads it. What is in a USB port is looked up anew
        each time, so something plugged in while the page is open shows on it."""
        out = {}
        for name, look in (("gear", self._gear), ("usb", self._usb)):
            if self.groups.get(name, {}).get("state") == "done":
                try:
                    look(self.groups)
                except OSError:
                    pass
        for name, group in self.groups.items():
            items = []
            for i in group["items"]:
                used = next((c["title"] for c in self.poller.channels if i.get("config") and same_source(c, i["config"])
                             or i.get("port") and c.get("port") in (i["port"], i.get("tty"))), "")
                items.append({**i, "used": used})
            out[name] = {**group, "items": items}
        return {"looking": any(g["state"] == "looking" for g in out.values()), "groups": out, "at": self.at}


def summarize(values: dict[str, dict]) -> list[dict]:
    """A reading's values for the page, in words."""
    return [{"key": k, "name": reading_name(k), "value": v["value"], "unit": v["unit"], "measure": v.get("measure") or measure_of(k),
             "text": v["text"] or amount(v["value"], v["unit"])} for k, v in values.items()]
