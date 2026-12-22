"""What can be downloaded: the official lists, read into one kind of row.

    Raspberry Pi    the list Raspberry Pi Imager itself uses: Raspberry Pi OS, Ubuntu, Home Assistant for
                    the Pi boards, media players and more
    Home Assistant  its releases for boards and PCs that are not a Raspberry Pi
    Debian, Ubuntu  the installers for PCs

Every row carries the SHA-256 its project publishes, of the file or of what it
unpacks to. Something with neither is left out: it could not be checked.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .root import imaging

PI = "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json"
HA_VERSIONS = "https://version.home-assistant.io/stable.json"
HA_RELEASE = "https://api.github.com/repos/home-assistant/operating-system/releases/tags/{}"
DEBIAN = "https://cdimage.debian.org/debian-cd/current/{}/iso-cd/"
UBUNTU_LTS, UBUNTU = "https://changelogs.ubuntu.com/meta-release-lts", "https://releases.ubuntu.com/{}/"
AGENT = "ddt-usb-and-drives"
SHA = re.compile(r"^[0-9a-f]{64}$")
KEEP = 24 * 3600
HA_BOARDS = {"generic-x86-64": "PC (x86-64)", "green": "Home Assistant Green", "generic-aarch64": "ARM server (UEFI)", "odroid-n2": "ODROID-N2", "odroid-m1": "ODROID-M1", "odroid-m1s": "ODROID-M1S", "odroid-c4": "ODROID-C4", "khadas-vim3": "Khadas VIM3"}
FIRST = ("Raspberry Pi OS (64-bit)", "Raspberry Pi OS Lite (64-bit)")
log = logging.getLogger("usb")


class ListError(ValueError):
    pass


def fetch(url: str, most: int = 8_000_000, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(most + 1)
    if len(data) > most:
        raise ListError("too long")
    return data


def _text(v, most: int = 200) -> str:
    return " ".join("".join(c for c in v if c.isprintable()).split())[:most] if isinstance(v, str) else ""


def _size(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 1 << 42 else None


def row(name: str, text: str, group: str, url: str, packed=None, size=None, sha: str = "", plain_sha: str = "", date: str = "", init: str = "", boards=()) -> dict | None:
    """One image, or None when it is of a kind this tool cannot check or unpack."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    sha, plain_sha = (s if isinstance(s, str) and SHA.match(s) else "" for s in (sha, plain_sha))
    host = parts.hostname or ""
    # A name with a dot and letters: never an address, and never this device.
    if parts.scheme not in ("https", "http") or not re.search(r"\.[a-z]{2,}$", host) or parts.username or not (sha or plain_sha) or not imaging.kind(parts.path):
        return None
    name = _text(name, 100)
    if not name:
        return None
    return {"id": hashlib.sha256(url.encode()).hexdigest()[:12], "name": name, "text": _text(text), "group": _text(group, 80), "url": url, "packed": _size(packed), "size": _size(size), "sha256": sha, "plain_sha256": plain_sha,
            "date": date if isinstance(date, str) and re.match(r"^\d{4}-\d\d-\d\d$", date) else "", "init": init if init in ("cloudinit-rpi", "cloudinit", "systemd") else "", "boards": [b for b in boards if isinstance(b, str)][:20]}


def raspberry(data: dict) -> list[dict]:
    out: list[dict] = []

    def walk(items, path: tuple, deep: int = 0) -> None:
        for o in items if isinstance(items, list) else []:
            if not isinstance(o, dict) or deep > 6 or len(out) >= 600:
                continue
            if "subitems" in o:
                walk(o["subitems"], (*path, _text(o.get("name"), 60)), deep + 1)
                continue
            devices = o.get("devices") if isinstance(o.get("devices"), list) else []
            got = row(o.get("name"), o.get("description"), path[-1] if path else "Raspberry Pi OS", o.get("url") if isinstance(o.get("url"), str) else "", o.get("image_download_size"), o.get("extract_size"),
                      o.get("image_download_sha256"), o.get("extract_sha256"), o.get("release_date"), o.get("init_format"), devices)
            if got:
                got["first"] = got["name"] in FIRST
                out.append(got)
    walk(data.get("os_list"), ())
    return out


def home_assistant(get) -> list[dict]:
    versions = json.loads(get(HA_VERSIONS)).get("hassos") or {}
    out, releases = [], {}
    for board, title in HA_BOARDS.items():
        v = versions.get(board)
        if not isinstance(v, str) or not re.match(r"^\d{1,3}\.\d{1,3}$", v):
            continue
        if v not in releases:
            releases[v] = json.loads(get(HA_RELEASE.format(v)))
        name = f"haos_{board}-{v}.img.xz"
        a = next((a for a in releases[v].get("assets") or [] if a.get("name") == name), None)
        if a:
            out.append(row(f"Home Assistant OS {v}, {title}", "Home automation that runs at home", "Home Assistant", a.get("browser_download_url", ""), a.get("size"), None, str(a.get("digest") or "").removeprefix("sha256:"), "", str(releases[v].get("published_at") or "")[:10]))
    return [r for r in out if r]


def _sums(text: str) -> dict[str, str]:
    return {m[2]: m[1] for m in re.finditer(r"^([0-9a-f]{64}) [ *]([A-Za-z0-9._+-]{5,120})$", text, re.M)}


def debian(get) -> list[dict]:
    out = []
    for arch, title in (("amd64", "PC (x86-64)"), ("arm64", "ARM server (UEFI)")):
        base = DEBIAN.format(arch)
        for name, sha in _sums(get(base + "SHA256SUMS").decode("ascii", "replace")).items():
            m = re.match(rf"^debian-(\d+)\.(\d+)\.(\d+)-{arch}-netinst\.iso$", name)
            if m:
                out.append(row(f"Debian {m[1]}.{m[2]} installer, {title}", "Starts from the stick and installs over the network", "Installers", base + name, None, None, sha))
    return [r for r in out if r]


def ubuntu(get) -> list[dict]:
    names = re.findall(r"^Dist: ([a-z]{3,20})$", get(UBUNTU_LTS).decode("ascii", "replace"), re.M)
    if not names:
        return []
    base = UBUNTU.format(names[-1])
    found = []
    for name, sha in _sums(get(base + "SHA256SUMS").decode("ascii", "replace")).items():
        m = re.match(r"^ubuntu-([\d.]+)-(live-server|desktop)-amd64\.iso$", name)
        if m:
            found.append((tuple(int(x) for x in m[1].split(".")), m[2], m[1], name, sha))
    out = []
    for kind, title in (("live-server", "Server"), ("desktop", "Desktop")):
        best = max((f for f in found if f[1] == kind), default=None)
        if best:
            out.append(row(f"Ubuntu {title} {best[2]} LTS installer, PC (x86-64)", "Starts from the stick and installs", "Installers", base + best[3], None, None, best[4]))
    return [r for r in out if r]


SOURCES = {"Raspberry Pi": lambda get: raspberry(json.loads(get(PI))), "Home Assistant": home_assistant, "Debian": debian, "Ubuntu": ubuntu}


class Lists:
    """The lists as last read, kept on this device so they are there without a network."""

    def __init__(self, path: Path, get=fetch, sources=None) -> None:
        self.path, self.get, self.sources = path, get, sources or SOURCES
        self.rows: dict[str, list[dict]] = {}
        self.read = 0.0
        self.why = ""
        self.busy = threading.Lock()
        try:
            kept = json.loads(path.read_text())
            self.rows, self.read = kept["rows"], kept["read"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def view(self) -> dict:
        return {"items": [r for rows in self.rows.values() for r in rows], "read": self.read, "busy": self.busy.locked(), "why": self.why}

    def find(self, ident: str) -> dict:
        found = next((r for rows in self.rows.values() for r in rows if r["id"] == ident), None)
        if not found:
            raise ListError("That image is not on the list any more. Read the list again.")
        return found

    def refresh(self, force: bool = False) -> None:
        """Read them again in the background, when they are a day old or somebody asks."""
        if not force and time.time() - self.read < KEEP or not self.busy.acquire(blocking=False):
            return
        threading.Thread(target=self._read, name="lists", daemon=True).start()

    def _read(self) -> None:
        try:
            missing = []
            for name, how in self.sources.items():
                try:
                    got = how(self.get)
                    if got:
                        self.rows[name] = got
                except (OSError, ValueError, KeyError, AttributeError, TypeError) as err:
                    log.info("list %s: %s", name, err)
                    missing.append(name)
            if len(missing) == len(self.sources):
                self.why = "The lists could not be read. This device has no way out to the internet just now." + (" What is shown is from the last time." if self.rows else "")
                return
            self.why = f"The list of {' and '.join(missing)} could not be read this time." if missing else ""
            self.read = time.time()
            tmp = self.path.with_suffix(".new")
            tmp.write_text(json.dumps({"rows": self.rows, "read": self.read}))
            tmp.replace(self.path)
        except OSError as err:
            log.warning("lists: %s", err)
        finally:
            self.busy.release()
