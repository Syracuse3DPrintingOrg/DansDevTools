"""sigrok-cli, when it is installed: its hundred or so protocol decoders, and USB logic analyzers.

It is a separate program (GPL-3), run with an argument list and a time limit. Captures go to it as raw samples in a
file, and its decoders answer in the trace format of `--protocol-decoder-jsontrace`.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .capture import Capture, from_samples, to_samples
from .hardware import BoardError

ID = re.compile(r"^[a-z0-9_-]{1,40}$")
VALUE = re.compile(r"^[A-Za-z0-9 _.+/-]{0,40}$")
RATES = (24_000_000, 16_000_000, 12_000_000, 8_000_000, 4_000_000, 2_000_000, 1_000_000, 500_000, 250_000, 100_000, 50_000, 20_000)
MAX_SAMPLES = 24_000_000
MAX_ROWS = 20_000
# Capture hardware only: the many meters, scales and supplies sigrok also knows belong to other tools.
ANALYZERS = ("fx2lafw", "dreamsourcelab-dslogic", "saleae-logic16", "saleae-logic-pro", "kingst-la2016", "zeroplus-logic-cube",
             "hantek-4032l", "sysclk-lwla", "sysclk-sla5032", "ikalogic-scanalogic2", "lecroy-logicstudio", "asix-sigma",
             "chronovu-la", "raspberrypi-pico")


def program() -> str:
    return shutil.which("sigrok-cli") or ""


def _run(args: list[str], timeout: float) -> str:
    path = program()
    if not path:
        raise BoardError("The sigrok-cli program is not installed on this device.")
    try:
        done = subprocess.run([path, *args], capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise BoardError("sigrok took too long. Try a shorter capture or another decoder.") from None
    except OSError:
        raise BoardError("sigrok could not be started.") from None
    if done.returncode:
        raise BoardError(explain(done.stderr))
    return done.stdout


def explain(stderr: str) -> str:
    text = stderr.strip().splitlines()
    joined = " ".join(text)
    if "No devices found" in joined:
        return "The logic analyzer is not answering. Unplug it, plug it in again and wait five seconds."
    if "Unable to claim" in joined or "ACCESS" in joined or "Permission" in joined:
        return "This tool is not allowed to open the logic analyzer. Its user needs the plugdev group."
    if "Failed to load protocol decoder" in joined:
        return "This version of sigrok does not have that decoder."
    if "firmware" in joined.lower():
        return "The analyzer has no firmware. The package sigrok-firmware-fx2lafw has it."
    if "option" in joined.lower() or "channel" in joined.lower():
        return "sigrok did not accept those settings. Check the decoder's channels and options."
    return "sigrok could not do that with this capture."


# ---------- Decoders ----------

def parse_list(text: str) -> list[dict]:
    """[{"id", "name"}] from the end of `sigrok-cli -L`."""
    out, here = [], False
    for line in text.splitlines():
        if line.startswith("Supported protocol decoders"):
            here = True
        elif here and (m := re.match(r"^\s+([a-z0-9_-]+)\s+(\S.*)$", line)):
            out.append({"id": m[1], "name": m[2].strip()})
    return out


def parse_show(text: str) -> dict:
    """One decoder from `sigrok-cli -P id --show`: its inputs, channels, options and rows."""
    out = {"id": "", "name": "", "long": "", "about": "", "takes": [], "gives": [], "channels": [], "options": []}
    section = ""
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Za-z ]+):\s*(.*)$", line)
        if m:
            section, rest = m[1], m[2]
            key = {"ID": "id", "Name": "name", "Long name": "long", "Description": "about"}.get(section)
            if key and not out[key]:
                out[key] = rest.strip()
            if section == "Documentation":
                break
            continue
        m = re.match(r"^- (.*)$", line)
        if not m:
            continue
        item = m[1].strip()
        if section == "Possible decoder input IDs":
            out["takes"].append(item)
        elif section == "Possible decoder output IDs":
            out["gives"].append(item)
        elif section in ("Required channels", "Optional channels"):
            if c := re.match(r"^(\S+) \((.*?)\): (.*)$", item):
                out["channels"].append({"id": c[1], "name": c[2], "about": c[3], "must": section.startswith("Required")})
        elif section == "Options":
            if o := re.match(r"^(\S+): (.*?)(?: \(([^()]*)\))?$", item):
                inside = o[3] or ""
                default = re.search(r"default (.*)$", inside)
                before = inside[: default.start()] if default else inside
                strip = lambda t: t.strip().strip("'")  # noqa: E731
                out["options"].append({"id": o[1], "label": o[2], "default": strip(default[1]) if default else "",
                                       "choices": [strip(c) for c in before.split(",") if c.strip()]})
    return out


class Decoders:
    """The list of decoders, read once in the background: asking about each takes a tenth of a second on a Pi."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "decoders.json"
        self.lock, self.items, self.reading = threading.Lock(), [], False

    def _key(self) -> str:
        path = program()
        try:
            return f"{path} {Path(path).stat().st_mtime_ns}" if path else ""
        except OSError:
            return path

    def list(self) -> dict:
        key = self._key()
        if not key:
            return {"installed": False, "ready": True, "decoders": []}
        with self.lock:
            if not self.items:
                try:
                    kept = json.loads(self.path.read_text())
                    if kept["key"] == key:
                        self.items = kept["items"]
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            if not self.items and not self.reading:
                self.reading = True
                threading.Thread(target=self._read, args=(key,), daemon=True).start()
            return {"installed": True, "ready": bool(self.items), "decoders": self.items}

    def _read(self, key: str) -> None:
        items = []
        try:
            for one in parse_list(_run(["-L"], 30)):
                try:
                    items.append(parse_show(_run(["-P", one["id"], "--show"], 20)))
                except BoardError:
                    continue
            self.path.write_text(json.dumps({"key": key, "items": items}))
        except (BoardError, OSError):
            pass
        finally:
            with self.lock:
                self.items, self.reading = [i for i in items if i["id"]], False

    def find(self, ident: str) -> dict:
        got = next((d for d in self.list()["decoders"] if d["id"] == ident), None)
        if not got:
            raise BoardError("That decoder is not in the list.")
        return got


def spec(decoder: dict, channels: dict, options: dict, count: int) -> str:
    """'uart:rx=0:baudrate=9600', from checked parts only."""
    out = [decoder["id"]]
    for c in decoder["channels"]:
        n = channels.get(c["id"])
        if n is None:
            if c["must"]:
                raise BoardError(f"Choose a channel for {c['name']}.")
            continue
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < count:
            raise BoardError(f"{c['name']} is not one of this capture's channels.")
        out.append(f"{c['id']}={n}")
    for o in decoder["options"]:
        value = options.get(o["id"])
        if value in (None, "", o["default"]):
            continue
        value = str(value)
        if (o["choices"] and value not in o["choices"]) or not VALUE.match(value):
            raise BoardError(f"{o['label']} cannot be \u201c{value[:20]}\u201d.")
        out.append(f"{o['id']}={value}")
    return ":".join(out)


def best_rate(cap: Capture) -> int:
    """Samples a second that keep the shortest pulse at least four samples long, within what is sensible to write."""
    shortest = min((b - a for c in cap.channels for a, b in zip(c.edges, c.edges[1:]) if b > a), default=1_000_000)
    want = min(48_000_000, max(10_000, 4e9 / max(1, shortest)))
    most = MAX_SAMPLES / max(1e-6, cap.ns / 1e9)
    rate = min(want, most)
    return int(10 ** math.floor(math.log10(rate)) * (int(rate / 10 ** math.floor(math.log10(rate))) or 1))


def decode(cap: Capture, stack: list[tuple[dict, dict, dict]]) -> dict:
    """stack: [(decoder, channels, options)], each one after the first fed by the one before."""
    # Only the first reads wires; the others read what the one before them found.
    specs = [spec(d if i == 0 else {**d, "channels": []}, c, o, len(cap.channels)) for i, (d, c, o) in enumerate(stack)]
    rate = best_rate(cap)
    with tempfile.TemporaryDirectory(prefix="header-") as folder:
        path = Path(folder) / "capture.bin"
        path.write_bytes(to_samples(cap, rate))
        text = _run(["-I", f"binary:numchannels=8:samplerate={rate}", "-i", str(path), "-P", ",".join(specs),
                     "--protocol-decoder-jsontrace"], 60)
    items, more = parse_trace(text, stack[-1][0]["id"])
    name = stack[-1][0]["name"] or stack[-1][0]["id"]
    bad = sum(1 for i in items if i["kind"] == "bad")
    order = sorted(dict.fromkeys(i["row"] for i in items), key=lambda r: next(i["rank"] for i in items if i["row"] == r))
    top = [i for i in items if i["row"] == order[0]] if items else []
    says = f"{name} found nothing in this capture. Check the channels and options."
    if items:
        says = f"{name}: {top[0]['text'][:80]}" + (f", and {len(top) - 1} more" if len(top) > 1 else "") + (
            f". {bad} warning{'s' if bad > 1 else ''}." if bad else ".")
    used = sorted({n for n in stack[0][1].values() if n is not None})
    return {"items": items, "says": says + (" Only the first part is shown." if more else ""), "tone": "ok" if items else "warn",
            "text": "\n".join(f"{i['t0'] / 1e9:.6f} {i['row']}: {i['text']}" for i in items[:4000]), "decoder": "sigrok", "order": order,
            "name": name, "channels": used, "good": 1 if items else 0,
            "stack": [{"id": d["id"], "channels": c, "options": o} for d, c, o in stack]}


def parse_trace(text: str, top: str = "") -> tuple[list[dict], bool]:
    """Chrome trace events, a begin and an end for each annotation, as items for the traces.

    rank puts the rows in the order a person reads them: what the last decoder made of it (top), then the decoders
    under it, then single bits, then warnings.
    """
    items, open_, more = [], {}, False
    for line in text.splitlines():
        line = line.strip().rstrip(",")
        if not line.startswith('{"ph"'):
            continue
        try:
            e = json.loads(line)
            key, t = (e["pid"], e["tid"], e["name"]), round(float(e["ts"]) * 1000)
        except (ValueError, KeyError, TypeError):
            continue
        if e["ph"] == "B":
            open_.setdefault(key, []).append(t)
        elif e["ph"] == "E" and open_.get(key):
            start = open_[key].pop()
            if len(items) >= MAX_ROWS:
                more = True
                break
            row = str(e["tid"])[:40]
            wrong = "warning" in row.lower() or "error" in str(e["name"]).lower()
            rank = (3 if "warning" in row.lower() else 2 if "bit" in row.lower() else 0 if str(e["pid"]).startswith(top + "-") else 1)
            items.append({"row": row, "t0": start, "t1": max(t, start), "text": str(e["name"])[:200],
                          "kind": "bad" if wrong else "data", "note": str(e["name"])[:200], "rank": rank})
    items.sort(key=lambda i: i["t0"])
    return items, more


# ---------- USB logic analyzers ----------

class Analyzers:
    def __init__(self) -> None:
        self.lock, self.found, self.looked, self.running = threading.Lock(), [], 0.0, False

    @staticmethod
    def parse_scan(text: str) -> list[dict]:
        out = []
        for line in text.splitlines():
            m = re.match(r"^([a-z0-9-]+)(?::conn=([0-9.]+))? - (.*) with (\d+) channels?: (.*)$", line.strip())
            if m and m[1] in ANALYZERS:
                names = [c for c in m[5].split() if re.fullmatch(r"[A-Za-z0-9_.-]{1,12}", c)][:16]
                out.append({"id": m[1] + (f":conn={m[2]}" if m[2] else ""), "driver": m[1], "name": re.sub(r"\s*\[.*?\]", "", m[3])[:60],
                            "channels": names})
        return out

    def list(self, now: bool = False) -> list[dict]:
        """What was plugged in at the last look. Looking takes seconds, so it runs behind, at most every 20 s."""
        if not program():
            return []
        with self.lock:
            due = time.monotonic() - self.looked > 20 or not self.looked
            if (due or now) and not self.running:
                self.running = True
                threading.Thread(target=self._look, daemon=True).start()
            return self.found

    def _look(self) -> None:
        found = []
        try:
            for driver in ("fx2lafw", "dreamsourcelab-dslogic", "saleae-logic16", "kingst-la2016", "raspberrypi-pico"):
                if _plugged(driver):
                    try:
                        found += self.parse_scan(_run(["-d", driver, "--scan"], 15))
                    except BoardError:
                        continue
        finally:
            with self.lock:
                self.found, self.looked, self.running = found, time.monotonic(), False


USB_IDS = {"fx2lafw": ("0925:3881", "1d50:608c", "1d50:608d", "0925:3882", "08a9:0014", "08a9:0009", "04b4:8613", "16d0:0498",
                       "1d50:608e", "1d50:608f"),
           "dreamsourcelab-dslogic": ("2a0e:0001", "2a0e:0002", "2a0e:0003", "2a0e:0020", "2a0e:0021"),
           "saleae-logic16": ("21a9:1001",), "kingst-la2016": ("77a1:01a2",), "raspberrypi-pico": ("cafe:4011",)}


def _plugged(driver: str, root: str = "/sys/bus/usb/devices") -> bool:
    """Whether an analyzer of this kind is plugged in, from sysfs: no other USB device is opened to find out."""
    for path in Path(root).glob("*/idVendor") if Path(root).exists() else []:
        try:
            ident = f"{path.read_text().strip()}:{(path.parent / 'idProduct').read_text().strip()}".lower()
        except OSError:
            continue
        if ident in USB_IDS[driver]:
            return True
    return False


def record(device: dict, channels: list[str], rate: int, ms: float, trigger: str = "", wait: float = 30) -> Capture:
    """A capture from a USB analyzer. trigger is sigrok's 'D0=r'."""
    if rate not in RATES:
        raise BoardError("Choose a sample rate from the list.")
    samples = int(rate * ms / 1000)
    if not 100 <= samples <= MAX_SAMPLES:
        raise BoardError("That is more than fits in memory. Take a shorter capture or a lower rate.")
    with tempfile.TemporaryDirectory(prefix="header-") as folder:
        path = Path(folder) / "samples.bin"
        args = ["-d", device["id"], "--config", f"samplerate={rate}", "--samples", str(samples), "--channels", ",".join(channels)]
        if trigger:
            args += ["--triggers", trigger, "--wait-trigger"]
        _run([*args, "-O", "binary", "-o", str(path)], ms / 1000 + 20 + (wait if trigger else 0))
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
    if not data:
        raise BoardError("The analyzer gave no samples. At high rates it needs a USB port to itself: try a lower rate.")
    # Every channel up to the last one asked for has its own bit, so the ones not asked for are dropped here.
    order = device["channels"][:8]
    data = data[:: (len(device["channels"]) + 7) // 8]   # a 16-channel analyzer writes two bytes a sample
    cap = from_samples(data, rate, order)
    cap.channels = [c for c in cap.channels if c.name in channels]
    if len(data) < samples * 0.95 and not trigger:     # with a trigger, what came before it is counted too
        cap.notes.append("The analyzer stopped early. USB was too busy for this rate.")
    return cap
