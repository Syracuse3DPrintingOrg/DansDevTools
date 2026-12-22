"""Firmware from projects people know, fetched from the project's own releases.

Nothing about this device or its boards is sent: these are plain downloads. Each file is checked
against the checksum its project publishes; where a project publishes none, that is said. Only the
hosts below are ever spoken to, redirects included.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

from . import images, known
from .shelf import Shelf, ShelfError

HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com", "raw.githubusercontent.com",
         "micropython.org", "downloads.circuitpython.org", "espargos.net", "api.meshtastic.org"}
MOST_BYTES = 32 * 1024 * 1024
FRESH = 6 * 3600
log = logging.getLogger("programmer")

WLED_BOOT = "https://raw.githubusercontent.com/wled/WLED-WebInstaller/e18a58cfa333f90e01d85aab9935c0946a38c432/bin/boot/"
ESP = ("ESP8266", "ESP32", "ESP32-S2", "ESP32-S3", "ESP32-C2", "ESP32-C3", "ESP32-C5", "ESP32-C6")

PROJECTS = [
    {"id": "esphome", "title": "ESPHome", "what": "A starter for Home Assistant. It joins your Wi-Fi, then ESPHome takes over to add what the board should do.",
     "licence": "MIT and GPL-3.0", "home": "esphome.io", "from": "github", "repo": "esphome/firmware", "name": "ESPHome Starter",
     "assets": {**{c: f"esphome-web-{known.esp_arg(c)}.factory.bin" for c in (*ESP, "ESP32-C61")}, "RP2040": "esphome-web-rp2040.uf2", "RP2350": "esphome-web-rp2350.uf2"}},
    {"id": "tasmota", "title": "Tasmota", "what": "For plugs, switches and sensors. Set up on its own web page, talks MQTT.",
     "licence": "GPL-3.0", "home": "tasmota.github.io", "from": "github", "repo": "arendst/Tasmota",
     "assets": {"ESP8266": "tasmota.bin", "ESP32": "tasmota32.factory.bin", **{c: f"tasmota32{known.esp_arg(c)[5:]}.factory.bin" for c in ("ESP32-S2", "ESP32-S3", "ESP32-C2", "ESP32-C3", "ESP32-C5", "ESP32-C6", "ESP32-C61")}}},
    {"id": "wled", "title": "WLED", "what": "Drives strips of addressable LEDs, with effects and an app.",
     "licence": "EUPL-1.2", "home": "kno.wled.ge", "from": "github", "repo": "wled/WLED",
     "assets": {"ESP8266": "WLED_{v}_ESP8266.bin", "ESP32": "WLED_{v}_ESP32.bin", "ESP32-C3": "WLED_{v}_ESP32-C3.bin", "ESP32-S3": "WLED_{v}_ESP32-S3_8MB_qspi.bin"},
     # WLED's releases hold the app alone. These are its web installer's bootloaders and layouts, at one commit and with their sums.
     "boot": {"ESP32": [(0x1000, "bootloaders/esp32/bootloader_esp32_8m.bin", "a0a868b8a402964e413269272392cb5884258bcb1a674ad0e022a46df4166a32"),
                        (0x8000, "partitions/partitions_c3_4m.bin", "ab7a19ebb0ea19e684687802f2d8f199225a270c6b7dd72d73e8a8876f382e73")],
              "ESP32-C3": [(0x0, "bootloaders/esp32-c3/bootloader_c3_8m.bin", "0d677b336cec0ee7f874b3dfde3013cefbdb65211ba544c0ae06727b74ac7c14"),
                           (0x8000, "partitions/partitions_c3_4m.bin", "ab7a19ebb0ea19e684687802f2d8f199225a270c6b7dd72d73e8a8876f382e73")],
              "ESP32-S3": [(0x0, "bootloaders/esp32-s3/bootloader_s3.bin", "53f1e17c81e72cdd99ce362ad9a8181a229d3879b11561b2e76052e1afa17c45"),
                           (0x8000, "partitions/partitions_s3_8m.bin", "e8aa17f1c41de77622bf54b393d470f9d01163e66852709f9573e425f9cc6eb8")]},
     "notes": {"ESP32-S3": "For 8 MB of flash, with or without quad PSRAM."}},
    {"id": "micropython", "title": "MicroPython", "what": "Python on the board, with a prompt in the Terminal.",
     "licence": "MIT", "home": "micropython.org", "from": "micropython",
     "assets": {"ESP8266": ["ESP8266_GENERIC"], **{c: ["ESP32_GENERIC" + c[5:].replace("-", "_")] for c in ("ESP32", "ESP32-S2", "ESP32-S3", "ESP32-C2", "ESP32-C3", "ESP32-C5", "ESP32-C6", "ESP32-P4")},
                "RP2040": ["RPI_PICO", "RPI_PICO_W"], "RP2350": ["RPI_PICO2", "RPI_PICO2_W"]}},
    {"id": "circuitpython", "title": "CircuitPython", "what": "Python by Adafruit. The board shows up as a drive that holds your program.",
     "licence": "MIT", "home": "circuitpython.org", "from": "circuitpython", "repo": "adafruit/circuitpython",
     "assets": {"RP2040": ["raspberry_pi_pico", "raspberry_pi_pico_w"], "RP2350": ["raspberry_pi_pico2", "raspberry_pi_pico2_w"], "ESP32": ["espressif_esp32_devkitc_v4_wroom_32e"],
                "ESP32-S2": ["espressif_esp32s2_devkitc_1_n4"], "ESP32-S3": ["espressif_esp32s3_devkitc_1_n8"], "ESP32-C3": ["espressif_esp32c3_devkitm_1_n4"],
                "ESP32-C6": ["espressif_esp32c6_devkitc_1_n8"]}},
    {"id": "meshtastic", "title": "Meshtastic", "what": "Text messages over LoRa radio, without a network. For boards with a LoRa chip: choose yours by name.",
     "licence": "GPL-3.0", "home": "meshtastic.org", "from": "meshtastic", "assets": {"ESP32": 1, "ESP32-S3": 1, "ESP32-C3": 1, "ESP32-C6": 1, "RP2040": 1, "nRF52840": 1}},
    {"id": "esp-sdr", "title": "ESP-SDR", "what": "Turns an ESP32 into a receiver for the 2.4 GHz band. SDR Monitor listens through it.",
     "licence": "GPL-3.0", "home": "espargos.net/espsdr", "from": "esp-sdr", "assets": {c: 1 for c in ("ESP32", "ESP32-S2", "ESP32-S3", "ESP32-C2", "ESP32-C3", "ESP32-C5", "ESP32-C6", "ESP32-C61", "ESP32-H2")}},
    {"id": "debugprobe", "title": "Debug Probe", "what": "Makes a Pico into a debug probe and USB serial adapter for other boards.",
     "licence": "MIT", "home": "github.com/raspberrypi/debugprobe", "from": "github", "repo": "raspberrypi/debugprobe",
     "assets": {"RP2040": "debugprobe_on_pico.uf2", "RP2350": "debugprobe_on_pico2.uf2"}},
    {"id": "grbl", "title": "Grbl", "what": "Runs a small CNC mill or laser from an Arduino Uno.",
     "licence": "GPL-3.0", "home": "github.com/gnea/grbl", "from": "github", "repo": "gnea/grbl", "assets": {"ATmega328P": "grbl_v{v}.hex"}},
]
BY_ID = {p["id"]: p for p in PROJECTS}
MESH_CHIPS = {"esp32": "ESP32", "esp32-s3": "ESP32-S3", "esp32-c3": "ESP32-C3", "esp32-c6": "ESP32-C6", "rp2040": "RP2040", "nrf52840": "nRF52840"}
WORD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,80}$")


class FetchError(RuntimeError):
    """Said to the person as it is."""


class Careful(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        permitted(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def permitted(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS or parts.port not in (None, 443) or parts.username:
        raise FetchError("The project's download points somewhere this tool does not know, so it was not followed.")
    return url


def get(url: str, most: int = MOST_BYTES, on=None, cancel: threading.Event | None = None) -> bytes:
    """One download, bounded in size and time. on(bytes so far, total or 0) as it comes."""
    request = urllib.request.Request(permitted(url), headers={"User-Agent": "board-programmer", "Accept": "*/*"})
    end = time.monotonic() + 300
    try:
        with urllib.request.build_opener(Careful).open(request, timeout=20) as r:
            total = int(r.headers.get("Content-Length") or 0)
            if total > most:
                raise FetchError("The file is bigger than any firmware this tool handles.")
            out = bytearray()
            while True:
                part = r.read(65536)
                if not part:
                    break
                out += part
                if len(out) > most:
                    raise FetchError("The file is bigger than any firmware this tool handles.")
                if cancel is not None and cancel.is_set() or time.monotonic() > end:
                    raise FetchError("The download was stopped.")
                if on:
                    on(len(out), total)
            if total and len(out) != total:
                raise FetchError("The download was cut short. Try again.")
            return bytes(out)
    except urllib.error.HTTPError as err:
        raise FetchError("GitHub allows only so many requests an hour from one address. Try again later." if err.code in (403, 429) else
                         "The project no longer has this file where it was. Try again later." if err.code == 404 else "The project's site had a problem. Try again later.") from None
    except (urllib.error.URLError, OSError, ValueError) as err:
        if isinstance(err, FetchError):
            raise
        raise FetchError("The project's site could not be reached. Check that this device is on the internet. What is in the library works without it.") from None


def read_json(url: str):
    try:
        return json.loads(get(url, 8 * 1024 * 1024))
    except ValueError:
        raise FetchError("The project's list could not be read. Try again later.") from None


# Each reader gives {version, published, builds: [{id, title, chips, parts: [{url, offset, size, sha256, md5}], note}]} --------------

def github(p: dict) -> dict:
    d = read_json(f"https://api.github.com/repos/{p['repo']}/releases/latest")
    tag = str(d.get("tag_name", ""))
    version = re.sub(r"^(?:v|debugprobe-v)", "", tag)[:40]
    assets = {str(a.get("name")): a for a in d.get("assets", []) if isinstance(a, dict)}
    builds = []
    for chip, name in p["assets"].items():
        a = assets.get(name.replace("{v}", version))
        if not a:
            continue
        digest = str(a.get("digest") or "")
        whole = {"url": str(a["browser_download_url"]), "offset": -1, "size": int(a.get("size") or 0), "sha256": digest[7:] if digest.startswith("sha256:") else "", "md5": ""}
        boots = [{"url": WLED_BOOT + path, "offset": at, "size": 0, "sha256": sha, "md5": ""} for at, path, sha in p.get("boot", {}).get(chip, [])]
        if boots:
            whole["offset"] = 0x10000
        builds.append({"id": known.esp_arg(chip), "title": chip, "chips": [chip], "parts": [*boots, whole], "resize": bool(boots), "note": p.get("notes", {}).get(chip, "")})
    return {"version": version, "published": str(d.get("published_at", ""))[:10], "builds": builds}


def micropython(p: dict) -> dict:
    """MicroPython has no list to read, so each board's page is asked for its newest release when it is fetched."""
    d = read_json("https://api.github.com/repos/micropython/micropython/releases/latest")
    names = {"RPI_PICO": "Pico", "RPI_PICO_W": "Pico W", "RPI_PICO2": "Pico 2", "RPI_PICO2_W": "Pico 2 W"}
    return {"version": str(d.get("tag_name", "")).lstrip("v")[:40], "published": str(d.get("published_at", ""))[:10],
            "builds": [{"id": b.lower().replace("_", "-"), "title": names.get(b, chip), "chips": [chip], "page": b, "parts": [], "note": ""} for chip, boards in p["assets"].items() for b in boards]}


def micropython_parts(build: dict) -> list[dict]:
    board = build["page"]
    end = "uf2" if board.startswith("RPI") else "bin"
    page = get(f"https://micropython.org/download/{quote(board)}/", 2 * 1024 * 1024).decode("utf-8", "replace")
    m = re.search(rf"/resources/firmware/{re.escape(board)}-\d{{8}}-v[0-9.]+\.{end}\b", page)
    if not m:
        raise FetchError("MicroPython has no release for this board yet.")
    return [{"url": "https://micropython.org" + m.group(0), "offset": -1, "size": 0, "sha256": "", "md5": ""}]


def circuitpython(p: dict) -> dict:
    d = read_json(f"https://api.github.com/repos/{p['repo']}/releases/latest")
    version = str(d.get("tag_name", ""))[:40]
    if not WORD.match(version):
        raise FetchError("The project's list could not be read. Try again later.")
    builds = []
    for chip, boards in p["assets"].items():
        for b in boards:
            end = "uf2" if chip.startswith("RP") else "bin"
            builds.append({"id": b.replace("_", "-"), "title": {"raspberry_pi_pico": "Pico", "raspberry_pi_pico_w": "Pico W", "raspberry_pi_pico2": "Pico 2", "raspberry_pi_pico2_w": "Pico 2 W"}.get(b, f"{chip} dev board"),
                           "chips": [chip], "note": "" if chip.startswith("RP") else "Built for Espressif's own dev board. Another board may have its pins elsewhere.",
                           "parts": [{"url": f"https://downloads.circuitpython.org/bin/{b}/en_US/adafruit-circuitpython-{b}-en_US-{version}.{end}", "offset": -1, "size": 0, "sha256": "", "md5": ""}]})
    return {"version": version, "published": str(d.get("published_at", ""))[:10], "builds": builds}


def meshtastic(p: dict) -> dict:
    releases = read_json("https://api.meshtastic.org/github/firmware/list")["releases"]["stable"]
    version = str(releases[0]["id"]).lstrip("v")
    if not WORD.match(version):
        raise FetchError("The project's list could not be read. Try again later.")
    builds = []
    for d in read_json("https://api.meshtastic.org/resource/deviceHardware"):
        chip, target = MESH_CHIPS.get(str(d.get("architecture"))), str(d.get("platformioTarget", ""))
        if chip and d.get("activelySupported") and WORD.match(target):
            builds.append({"id": target, "title": " ".join(str(d.get("displayName", target)).split())[:60], "chips": [chip], "target": target, "parts": [], "note": ""})
    return {"version": version, "published": "", "builds": sorted(builds, key=lambda b: b["title"])[:200]}


def meshtastic_parts(build: dict, version: str) -> list[dict]:
    target = build["target"]
    base = f"https://raw.githubusercontent.com/meshtastic/meshtastic.github.io/master/firmware-{version}/"
    d = read_json(f"{base}firmware-{quote(target)}-{version}.mt.json")
    files = {str(f["name"]): f for f in d["files"]}
    full, uf2 = f"firmware-{target}-{version}.factory.bin", f"firmware-{target}-{version}.uf2"
    if uf2 in files and full not in files:
        return [{"url": base + quote(uf2), "offset": -1, "size": int(files[uf2]["bytes"]), "sha256": "", "md5": str(files[uf2]["md5"])}]
    if full not in files:
        raise FetchError("Meshtastic has no full image for this board in this release.")
    places = {str(x["name"]): int(str(x["offset"]), 0) for x in d.get("part", [])}
    out = [{"url": base + quote(full), "offset": 0, "size": int(files[full]["bytes"]), "sha256": "", "md5": str(files[full]["md5"])}]
    for f in d["files"]:   # its second app, for updates over Bluetooth, and its files
        name, part = str(f["name"]), str(f.get("part_name", ""))
        if part in ("app1", "spiffs") and part in places and WORD.match(name):
            out.append({"url": base + quote(name), "offset": places[part], "size": int(f["bytes"]), "sha256": "", "md5": str(f["md5"])})
    return out


def esp_sdr(p: dict) -> dict:
    base = "https://espargos.net/espsdr/app/firmware/"
    d, builds, date = read_json(base + "manifest.json"), [], ""
    for name, v in d["variants"].items():
        if v.get("chip") not in p["assets"] or not WORD.match(name) or "stream" in name:
            continue
        date = str(v.get("build_date", ""))[:10]
        builds.append({"id": name, "title": v["chip"], "chips": [v["chip"]], "resize": True, "note": "",
                       "parts": [{"url": f"{base}{quote(name)}/{quote(str(x['name']))}", "offset": int(x["offset"]), "size": int(x["size"]), "sha256": str(x["sha256"]), "md5": ""} for x in v["parts"][:8]]})
    return {"version": date or str(d.get("version", ""))[:8], "published": date, "builds": builds}


READERS = {"github": github, "micropython": micropython, "circuitpython": circuitpython, "meshtastic": meshtastic, "esp-sdr": esp_sdr}


class Projects:
    def __init__(self, shelf: Shelf) -> None:
        self.shelf = shelf
        self.lock = threading.Lock()
        self.work: dict | None = None
        self.cancel = threading.Event()

    def listing(self) -> list[dict]:
        out = []
        for p in PROJECTS:
            have = self.shelf.setting(f"project.{p['id']}") or {}
            out.append({**{k: p[k] for k in ("id", "title", "what", "licence", "home")}, "chips": list(p["assets"]), "version": have.get("version", ""), "seen": have.get("seen", 0)})
        return out

    def latest(self, ident: str, fresh: bool = False) -> dict:
        """A project's newest release. Kept for some hours, and used from then on when the site cannot be reached."""
        p = BY_ID.get(ident)
        if not p:
            raise FetchError("That project is not in the list.")
        have = self.shelf.setting(f"project.{ident}")
        if have and not fresh and time.time() - have["seen"] < FRESH:
            return {**have, "old": False}
        try:
            got = READERS[p["from"]](p)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            raise FetchError("The project's list could not be read. Try again later.") from None
        except FetchError:
            if have:
                return {**have, "old": True}
            raise
        got["seen"] = time.time()
        self.shelf.set(f"project.{ident}", got)
        return {**got, "old": False}

    def fetch(self, ident: str, build_id: str) -> dict:
        with self.lock:
            if self.work and self.work["state"] == "running":
                raise FetchError("Another download is running. Wait until it is done.")
            p, got = BY_ID.get(ident), self.latest(ident)
            build = next((b for b in got["builds"] if b["id"] == build_id), None)
            if not build:
                raise FetchError("That build is not in the project's list any more.")
            self.cancel.clear()
            self.work = {"project": ident, "build": build_id, "title": f"{p['title']} for {build['title']}", "state": "running", "got": 0, "size": 0, "says": "", "id": ""}
            threading.Thread(target=self._fetch, args=(p, got["version"], build, self.work), name="fetch", daemon=True).start()
            return self.work

    def _fetch(self, p: dict, version: str, build: dict, work: dict) -> None:
        try:
            parts = build["parts"] or (micropython_parts(build) if p["from"] == "micropython" else meshtastic_parts(build, version))
            work["size"] = sum(x["size"] for x in parts)
            files, sure, before = [], True, 0
            for x in parts:
                def on(n: int, total: int) -> None:
                    work["got"], work["size"] = before + n, max(work["size"], before + (total or n))
                data = get(x["url"], on=on, cancel=self.cancel)
                before += len(data)
                if x["sha256"] and hashlib.sha256(data).hexdigest() != x["sha256"] or x["md5"] and hashlib.md5(data, usedforsecurity=False).hexdigest() != x["md5"]:
                    raise FetchError("What arrived does not match the project's own checksum, so it was thrown away. Try again.")
                sure = sure and bool(x["sha256"] or x["md5"])
                files.append((x["offset"], x["url"].rsplit("/", 1)[-1], data))
            name = files[-1][1] if len(files) > 1 and p["id"] != "meshtastic" else files[0][1]
            read = images.read(name, files[0][2]) if len(files) == 1 else images.together(files)
            if read["kind"] == "avr":
                read["chips"] = build["chips"]
            if not set(read["chips"]) & set(build["chips"]):
                raise FetchError("What arrived is for another chip than it says, so it was thrown away.")
            sha = hashlib.sha256(files[0][2] if len(files) == 1 else b"".join(hashlib.sha256(d).digest() for _, _, d in files)).hexdigest()
            # An image can carry its framework's version instead of its own. ESPHome's releases are numbered apart from what is in them.
            said = read["version"] if p["id"] == "esphome" and read["version"] else version
            title = f"{p.get('name', p['title'])} {said}" + (f", {build['title']}" if build["title"] not in read["chips"] else "")
            read["note"], read["version"] = build.get("note", ""), said
            item = self.shelf.keep(name, read, sha, title=title[:80], source=p["id"], licence=p["licence"], home=p["home"], checked="published" if sure else "none", resize=build.get("resize", False))
            work.update(state="done", id=item["id"], says="It was here already." if item.get("again") else "")
        except (FetchError, images.ImageError, ShelfError) as err:
            work.update(state="failed", says=str(err))
        except Exception:  # noqa: BLE001  the page gets a sentence, the log the reason
            log.exception("fetch %s", p["id"])
            work.update(state="failed", says="The download could not be used. Try again later.")

    def stop(self) -> None:
        self.cancel.set()
