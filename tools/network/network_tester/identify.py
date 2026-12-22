"""What a device probably is, and why, from everything it says about itself.

Each clue adds weight to a kind and the heaviest wins; the reasons are kept
and shown, because "probably a camera" is worth little without "it streams
video on port 554". Then the makers whose devices answer without a password
are asked for their version and state: ESPHome (by mDNS), Shelly, Tasmota,
WLED, Hue, Sonos, Roku and Cast.
"""

from __future__ import annotations

import asyncio
import html
import re
from collections import defaultdict

from . import fetch
from .discover import local_part, xml_words
from .wire import text

# port: (what it is, is it a page to open)
PORTS: dict[int, tuple[str, str]] = {
    21: ("FTP", ""), 22: ("SSH, a command line", ""), 23: ("Telnet, an old command line", ""), 53: ("DNS", ""),
    80: ("Web page", "http"), 102: ("Siemens S7 controller", ""), 139: ("Windows file sharing", ""),
    443: ("Web page, secure", "https"), 445: ("File sharing (SMB)", ""), 502: ("Modbus TCP", ""),
    515: ("Printing (LPD)", ""), 548: ("Apple file sharing", ""), 554: ("Camera video (RTSP)", ""),
    631: ("Printing (IPP)", ""), 1400: ("Sonos", ""), 1883: ("MQTT messages", ""), 2020: ("Camera (ONVIF)", ""),
    2049: ("File sharing (NFS)", ""), 3000: ("Web app", "http"), 3389: ("Remote Desktop", ""),
    4840: ("OPC UA", ""), 5000: ("Web app", "http"), 5001: ("Web app, secure", "https"), 5201: ("iperf3 speed test", ""),
    5900: ("Remote screen (VNC)", ""), 6053: ("ESPHome", ""), 7000: ("AirPlay", ""), 8006: ("Proxmox", "https"),
    8008: ("Google Cast", ""), 8009: ("Google Cast", ""), 8060: ("Roku", ""), 8080: ("Web page", "http"),
    8123: ("Home Assistant", "http"), 8443: ("Web page, secure", "https"), 8554: ("Camera video (RTSP)", ""),
    8883: ("MQTT messages, secure", ""), 9000: ("Web app", "http"), 9090: ("Web app", "http"),
    9100: ("Printing (raw)", ""), 9999: ("TP-Link Kasa", ""), 32400: ("Plex", "http"),
    34567: ("Video recorder", ""), 37777: ("Dahua video recorder", ""), 44818: ("EtherNet/IP controller", ""),
    49152: ("UPnP", ""), 62078: ("iPhone or iPad", ""),
}

KINDS = {"router": "Router", "switch": "Switch", "ap": "Access point", "printer": "Printer", "camera": "Camera",
         "recorder": "Video recorder", "nas": "Storage (NAS)", "server": "Server", "computer": "Computer",
         "pi": "Raspberry Pi", "phone": "Phone or tablet", "tv": "TV or streaming box", "speaker": "Speaker or receiver",
         "smart": "Smart home device", "esp": "ESP board", "hub": "Home automation hub", "power": "Power equipment",
         "controller": "Industrial controller", "phone-desk": "Desk phone", "game": "Game console",
         "vm": "Virtual machine", "container": "Container", "tester": "This tester",
         "unknown": "Not recognised"}

# What to call a kind when its maker makes one thing.
CALLED = {"ESPHome": "ESPHome device", "Shelly": "Shelly device", "Tasmota": "Tasmota device", "WLED": "WLED light",
          "Philips Hue": "Hue bridge", "Home Assistant": "Home Assistant", "Raspberry Pi": "Raspberry Pi",
          "Roku": "Roku", "Unraid": "Unraid server", "Espressif": "ESP board"}

# (pattern on the maker of the network chip, kind, weight, make to show)
MAKERS: list[tuple[str, str, int, str]] = [
    (r"raspberry pi", "pi", 5, "Raspberry Pi"), (r"espressif", "esp", 3, "Espressif"),
    (r"shelly|allterco", "smart", 5, "Shelly"), (r"tuya", "smart", 4, "Tuya"), (r"signify|philips lighting", "smart", 4, "Philips Hue"),
    (r"sonos", "speaker", 6, "Sonos"), (r"\bbose\b|denon|harman|d&m holdings|yamaha|onkyo", "speaker", 4, ""), (r"roku", "tv", 5, "Roku"),
    (r"vizio|hisense|\btcl\b", "tv", 4, ""), (r"lg electronics|lg innotek", "tv", 2, "LG"),
    (r"hikvision", "camera", 4, "Hikvision"), (r"dahua", "camera", 4, "Dahua"), (r"reolink", "camera", 5, "Reolink"),
    (r"amcrest", "camera", 5, "Amcrest"), (r"axis communications", "camera", 5, "Axis"),
    (r"hanwha|uniview|vivotek|mobotix|wyze|\barlo\b|ring llc|swann|lorex", "camera", 4, ""),
    (r"synology", "nas", 5, "Synology"), (r"qnap", "nas", 5, "QNAP"), (r"western digital", "nas", 2, "Western Digital"),
    (r"zebra", "printer", 5, "Zebra"), (r"brother", "printer", 5, "Brother"), (r"seiko epson", "printer", 5, "Epson"),
    (r"lexmark|kyocera|ricoh|xerox|star micronics|bambu", "printer", 5, ""), (r"canon", "printer", 3, "Canon"),
    (r"hp inc|hewlett[- ]packard(?! enterprise)", "printer", 1, "HP"),
    (r"ubiquiti", "ap", 2, "Ubiquiti"), (r"ruckus|cambium|aruba", "ap", 3, ""), (r"tp-link", "switch", 1, "TP-Link"),
    (r"mikrotik|routerboard", "router", 3, "MikroTik"), (r"netgear", "switch", 1, "Netgear"), (r"cisco", "switch", 2, "Cisco"),
    (r"juniper", "switch", 3, "Juniper"), (r"fortinet|sonicwall|watchguard|palo alto|peplink|netgate", "router", 4, ""),
    (r"arcadyan|actiontec|sagemcom|technicolor|arris|commscope|askey", "router", 3, ""),
    (r"google|nest labs", "smart", 2, "Google"), (r"amazon", "smart", 2, "Amazon"), (r"ecobee|honeywell|resideo|\bwiz\b|chamberlain|smlight|ikea|lutron|belkin|itead", "smart", 4, ""),
    (r"apple", "phone", 1, "Apple"), (r"samsung electronics", "phone", 1, "Samsung"), (r"oneplus|xiaomi|motorola mobility", "phone", 2, ""),
    (r"nintendo|sony interactive", "game", 5, ""), (r"american power conversion|cyberpower|eaton|tripp|solaredge|enphase|sma solar|fronius|victron", "power", 4, ""),
    (r"polycom|yealink|grandstream|mitel|avaya|snom|fanvil", "phone-desk", 4, ""),
    (r"siemens|rockwell|allen-bradley|beckhoff|wago|phoenix contact|omron|schneider|automationdirect", "controller", 3, ""),
    (r"super ?micro|dell|lenovo|asustek|micro-star|giga-?byte|intel corporate|acer|framework", "computer", 2, ""),
    (r"vmware|proxmox|xensource", "vm", 5, ""), (r"microsoft", "computer", 1, ""),
]
# Made-up addresses that a program hands out always start the same way.
VIRTUAL = (("52:54:00", "vm", "its address is one that QEMU gives virtual machines"), ("02:42:", "container", "its address is one that Docker gives containers"))

PORT_CLUES: list[tuple[int, str, int, str]] = [
    (554, "camera", 3, "it streams video on port 554"), (8554, "camera", 1, "it streams video on port 8554"),
    (2020, "camera", 2, "it answers as a camera on port 2020"), (37777, "recorder", 4, "Dahua's recorder port is open"),
    (34567, "recorder", 4, "a video recorder's port is open"), (9100, "printer", 4, "it takes print jobs on port 9100"),
    (515, "printer", 2, "it takes print jobs (LPD)"), (631, "printer", 1, "it takes print jobs (IPP)"),
    (3389, "computer", 3, "Remote Desktop is open"), (445, "computer", 1, "it shares files"),
    (5900, "computer", 1, "its screen can be shared (VNC)"), (62078, "phone", 6, "an iPhone or iPad's sync port is open"),
    (8009, "tv", 2, "it takes Google Cast"), (8060, "tv", 4, "Roku's control port is open"),
    (1400, "speaker", 3, "Sonos' port is open"), (8123, "hub", 5, "Home Assistant's port is open"),
    (6053, "esp", 5, "ESPHome's port is open"), (9999, "smart", 2, "a Kasa plug's port is open"),
    (502, "controller", 3, "it speaks Modbus"), (102, "controller", 3, "it speaks Siemens S7"),
    (44818, "controller", 4, "it speaks EtherNet/IP"), (4840, "controller", 3, "it speaks OPC UA"),
    (8006, "server", 4, "Proxmox's port is open"), (2049, "nas", 2, "it shares files (NFS)"), (53, "router", 1, "it answers DNS"),
]

# (pattern on a web page's title, server name and sign-in name, or a UPnP or ONVIF name, kind, weight, make)
WORDS: list[tuple[str, str, int, str]] = [
    (r"home assistant", "hub", 8, "Home Assistant"), (r"tasmota", "smart", 8, "Tasmota"), (r"\bwled\b", "smart", 8, "WLED"),
    (r"shelly", "smart", 8, "Shelly"), (r"esphome", "esp", 8, "ESPHome"), (r"philips hue|hue bridge", "smart", 8, "Philips Hue"),
    (r"network video recorder|\bnvr\b|\bdvr\b|xmeye|netsurveillance|blue iris|frigate", "recorder", 7, ""),
    (r"hikvision|app-webs|dnvrs-webs", "camera", 4, "Hikvision"), (r"dahua|dh-ipc", "camera", 4, "Dahua"),
    (r"reolink", "camera", 5, "Reolink"), (r"ip ?camera|network camera|ipcam|webcam|networkvideotransmitter", "camera", 5, ""),
    (r"synology|diskstation", "nas", 6, "Synology"), (r"qnap", "nas", 6, "QNAP"), (r"truenas|freenas|unraid|openmediavault", "nas", 6, ""),
    (r"proxmox|esxi|vmware|idrac|\bilo\b|supermicro|portainer", "server", 5, ""),
    (r"octoprint|mainsail|fluidd|klipper|bambu", "printer", 7, ""), (r"zebra|zpl|zebranet", "printer", 6, "Zebra"),
    (r"laserjet|officejet|deskjet|hp http server|epson|brother|lexmark|kyocera|ricoh|printer|printdevice", "printer", 6, ""),
    (r"omada|jetstream|tl-s[gx]|unifi switch|managed switch|web switch", "switch", 5, ""), (r"\beap\d{3}|access point|unifi|tp-link httpd", "ap", 4, ""),
    (r"^\S+/login$", "nas", 5, "Unraid"), (r"slzb", "smart", 6, "SMLIGHT"),
    (r"routeros|mikrotik|openwrt|luci|pfsense|opnsense|edgeos|router|gateway|fios|xfinity|internetgatewaydevice", "router", 5, ""),
    (r"mediarenderer|chromecast|google tv|android ?tv|apple ?tv|smart ?tv|bravia|webos|roku", "tv", 5, ""),
    (r"sonos|zoneplayer|heos|soundbar|speaker|receiver|\bavr\b", "speaker", 6, ""), (r"windows", "computer", 4, ""),
    (r"pi-hole|adguard|nginx proxy|grafana|jellyfin|plex", "server", 4, ""),
    (r"network management card|powerchute|\bups\b", "power", 5, ""),
]

HOSTS: list[tuple[str, str, int]] = [
    (r"iphone|ipad|android|galaxy|pixel|oneplus", "phone", 4), (r"desktop-|laptop|^win-|macbook|imac|mac-?mini|-pc\b|^pc-|thinkpad", "computer", 4),
    (r"^epson|^brw|^brn|^npi[0-9a-f]{6}|printer|laserjet", "printer", 4), (r"nvr|dvr", "recorder", 4), (r"cam(era)?\b|doorbell", "camera", 3),
    (r"roku|firetv|fire-tv|chromecast|google-?tv|apple-?tv|shield|\btv\b", "tv", 4), (r"echo-|alexa|nest|ecobee|thermostat", "smart", 3),
    (r"sonos|soundbar", "speaker", 4), (r"shelly|tasmota|wled|wiz_|kasa|tapo", "smart", 5), (r"^esp[-_0-9]", "esp", 4),
    (r"raspberry|^pi\d?$|\bpi\b", "pi", 4), (r"switch|^sw-|-sw\d", "switch", 3), (r"^ap-|-ap\d?$|^eap", "ap", 3), (r"router|gateway", "router", 3),
    (r"nas|diskstation|synology", "nas", 4), (r"playstation|^ps[45]|xbox|nintendo", "game", 5), (r"server|proxmox|docker", "server", 3),
]

# mDNS service: (kind, weight, why, make)
MDNS_CLUES: dict[str, tuple[str, int, str, str]] = {
    "_esphomelib._tcp": ("esp", 10, "it announces itself as an ESPHome device", "ESPHome"),
    "_shelly._tcp": ("smart", 10, "it announces itself as a Shelly", "Shelly"),
    "_wled._tcp": ("smart", 10, "it announces itself as WLED", "WLED"),
    "_home-assistant._tcp": ("hub", 10, "it announces itself as Home Assistant", "Home Assistant"),
    "_googlecast._tcp": ("tv", 6, "it takes Google Cast", "Google"), "_androidtvremote2._tcp": ("tv", 7, "it is an Android or Google TV", ""),
    "_sonos._tcp": ("speaker", 10, "it announces itself as a Sonos", "Sonos"), "_hue._tcp": ("smart", 10, "it is a Hue bridge", "Philips Hue"),
    "_ipp._tcp": ("printer", 6, "it offers printing", ""), "_ipps._tcp": ("printer", 6, "it offers printing", ""),
    "_pdl-datastream._tcp": ("printer", 7, "it offers printing", ""), "_printer._tcp": ("printer", 5, "it offers printing", ""),
    "_hap._tcp": ("smart", 3, "it works with HomeKit", ""), "_matter._tcp": ("smart", 4, "it is a Matter device", ""),
    "_meshcop._udp": ("smart", 2, "it is a Thread border router", ""), "_axis-video._tcp": ("camera", 9, "it is an Axis camera", "Axis"),
    "_smb._tcp": ("computer", 2, "it shares files", ""), "_afpovertcp._tcp": ("computer", 2, "it shares files", ""),
    "_adisk._tcp": ("nas", 4, "it takes Time Machine backups", ""), "_workstation._tcp": ("computer", 2, "it runs Linux", ""),
    "_octoprint._tcp": ("printer", 9, "it runs OctoPrint", ""), "_plexmediasvr._tcp": ("server", 5, "it runs Plex", ""),
    "_nvstream._tcp": ("computer", 5, "it streams games", ""), "_mqtt._tcp": ("server", 4, "it is an MQTT broker", ""),
    "_spotify-connect._tcp": ("speaker", 3, "it plays Spotify", ""),
    "_airplay._tcp": ("tv", 2, "it takes AirPlay", ""), "_companion-link._tcp": ("phone", 1, "it is an Apple device", "Apple"),
}
# Those whose devices tell their version and state (see ask_maker).
TELLING = {"_esphomelib._tcp", "_shelly._tcp", "_wled._tcp", "_hue._tcp", "_sonos._tcp", "_home-assistant._tcp"}
HAP_KINDS = {"2": "Bridge", "3": "Fan", "4": "Garage door", "5": "Light", "6": "Door lock", "7": "Outlet", "8": "Switch",
             "9": "Thermostat", "10": "Sensor", "11": "Security system", "12": "Door", "13": "Window", "14": "Window covering",
             "17": "Camera", "18": "Video doorbell", "19": "Air purifier", "26": "Speaker", "28": "Sprinkler", "31": "Television"}


def _service(facts: dict, kind: str) -> dict | None:
    return next((s for s in facts.get("services", []) if s["type"] == kind), None)


def guess(facts: dict) -> dict:
    """{kind, what, make, model, why, sure} from {maker, private, host, names, ports, services, web, upnp, wsd,
    netbios, api, gateway}. sure is 2 for a device that says so itself, 1 for likely, 0 for a guess."""
    scores: dict[str, int] = defaultdict(int)
    why: list[tuple[int, str]] = []
    make = model = ""

    def clue(kind: str, weight: int, because: str, by: str = "") -> None:
        nonlocal make
        scores[kind] += weight
        why.append((weight, because))
        if by and not make:
            make = by

    if facts.get("gateway"):
        clue("router", 12, "it is this network's way out")
    api = facts.get("api") or {}
    if api.get("kind"):
        clue(api["kind"], 12, f"it answers as {api['is']}", api.get("make", ""))
        model = api.get("model", "")
    for s in facts.get("services", []):
        got = MDNS_CLUES.get(s["type"])
        if got:
            clue(got[0], got[1], got[2], got[3])
        t = s["txt"]
        if s["type"] == "_googlecast._tcp" and re.search(r"mini|home|audio|speaker", t.get("md", ""), re.I):
            clue("speaker", 6, f"it calls itself {t['md']}")
        if s["type"] == "_hap._tcp" and HAP_KINDS.get(t.get("ci", "")):
            clue("camera" if t["ci"] in ("17", "18") else "smart", 3, f"HomeKit lists it as: {HAP_KINDS[t['ci']].lower()}")
        # Samba calls every file server an Xserve, and AirPlay's sound service keeps something else under "md".
        if s["type"] not in ("_device-info._tcp", "_raop._tcp"):
            model = model or t.get("ty", "") or t.get("md", "") or t.get("model", "")
    maker = facts.get("maker", "").rstrip(". ")
    lldp = facts.get("lldp") or {}
    if lldp:
        clue("switch" if "Switch" in lldp["does"] else "router", 8, "it introduces itself on this cable as a switch")
        model = model or lldp["about"]
    for start, kind, because in VIRTUAL:
        if (facts.get("mac") or "").startswith(start):
            clue(kind, 5, because)
    for pattern, kind, weight, by in MAKERS:
        if maker and re.search(pattern, maker, re.I):
            clue(kind, weight, f"its network chip is registered to {maker}", by)
            break
    ports = set(facts.get("ports") or [])
    for port, kind, weight, because in PORT_CLUES:
        if port in ports:
            clue(kind, weight, because)
    web, upnp, wsd = facts.get("web") or {}, facts.get("upnp") or {}, facts.get("wsd") or {}
    if "Computer" in wsd.get("types", ""):
        clue("computer", 4, "it introduces itself as a computer")
    if wsd.get("onvif"):
        clue("camera", 7, "it answers as an ONVIF camera")
    said = [("its web page says", web.get("title", "")), ("its web server says", web.get("server", "")),
            ("its sign-in says", web.get("realm", "")),
            ("by UPnP it says", upnp.get("name", "")), ("by UPnP it says", upnp.get("model", "")), ("by UPnP it says", upnp.get("kind", "")),
            ("it says", " ".join(filter(None, (wsd.get("name"), wsd.get("model")))))]
    for where, words in said:
        for pattern, kind, weight, by in WORDS:
            if words and re.search(pattern, words, re.I):
                clue(kind, weight, f'{where} "{words[:60]}"', by)
                break
    make = make or upnp.get("maker", "")
    model = model or upnp.get("model", "") or wsd.get("model", "")
    for name in dict.fromkeys(filter(None, (facts.get("host"), facts.get("dns"), (facts.get("netbios") or {}).get("name")))):
        hit = next(((k, w) for p, k, w in HOSTS if re.search(p, name, re.I)), None)
        if hit:
            clue(hit[0], hit[1], f'it is called "{name[:40]}"')
            break
    if (facts.get("netbios") or {}).get("name"):
        clue("computer", 2, "it answers to a Windows name")
    if facts.get("private") and not scores:
        clue("phone", 1, "it uses a made-up address, as phones and laptops do on Wi-Fi")
    if ports == {22} and not scores:
        clue("computer", 1, "only a command line is open")
    if not scores:
        return {"kind": "unknown", "what": KINDS["unknown"], "make": make, "model": model, "sure": 0,
                "why": ["It answers, and says nothing else about itself."]}
    if scores["recorder"] >= 4:                       # a recorder also looks like a camera
        scores["recorder"] += scores["camera"]
    if scores["pi"] and scores["hub"] < 5 and scores["pi"] >= 4:
        scores["pi"] += scores["computer"] + scores["server"]
    kind, top = max(scores.items(), key=lambda kv: kv[1])
    make = make or short_maker(maker)
    seen: dict[str, None] = {}
    for _, because in sorted(why, key=lambda w: -w[0]):
        seen.setdefault(because)
    called = CALLED.get(make, "") if kind in ("smart", "esp", "hub", "pi", "tv", "nas", "server") else ""
    plain = KINDS[kind]
    what = called or (f"{make} {plain[0].lower() + plain[1:] if plain[1:2].islower() else plain}"
                      if make and kind not in ("vm", "container", "pi") and make.lower() not in plain.lower() else plain)
    return {"kind": kind, "what": what, "make": make, "model": model[:80], "sure": 2 if top >= 7 else 1 if top >= 3 else 0,
            "why": [w[0].upper() + w[1:] + "." for w in list(seen)[:6]]}


def short_maker(maker: str) -> str:
    """The one word of a company's name that people know it by."""
    words = [w for w in re.split(r"[\s,]+", maker) if w and not PLACE.match(w)]
    return words[0].strip(".") if words else ""


PLACE = re.compile(r"^(the|shenzhen|hangzhou|guangzhou|beijing|shanghai|zhejiang|dongguan|xiamen|sichuan|nanjing|suzhou|hong|kong|hon|hai|"
                   r"taiwan|china|zhuhai|wuhan|chengdu|ningbo|fujian|jiangsu|guangdong)$", re.I)
NO_NAME = re.compile(r"^(none|null|unknown|localhost|android|espressif|esp32|esp8266|router|device|[0-9a-f-]{12,}|android_[0-9a-f]{16,})(-\d+)?$", re.I)


def best_name(facts: dict, kind: str = "") -> str:
    """What to call it before a person has: its own friendly name first, a host name next. "" when it has none."""
    api = facts.get("api") or {}
    if api.get("name"):
        return api["name"]
    for service, key in (("_esphomelib._tcp", "friendly_name"), ("_googlecast._tcp", "fn"), ("_home-assistant._tcp", "location_name")):
        s = _service(facts, service)
        if s and s["txt"].get(key):
            return s["txt"][key]
    said = ["_airplay._tcp", "_hap._tcp", "_androidtvremote2._tcp"]
    if kind == "printer":                             # a computer also announces the printers it shares
        said += ["_ipp._tcp", "_ipps._tcp", "_pdl-datastream._tcp", "_printer._tcp"]
    for service in said:
        s = _service(facts, service)
        if s:
            return s["name"]
    upnp, wsd = facts.get("upnp") or {}, facts.get("wsd") or {}
    web = _service(facts, "_http._tcp")
    node = re.match(r"^(\S{1,60}) - Proxmox", (facts.get("web") or {}).get("title", ""))
    names = (node.group(1) if node else "", re.sub(r"\s*\(?\d+\.\d+\.\d+\.\d+\)?\s*", " ", upnp.get("name", "")).strip(), (facts.get("lldp") or {}).get("name", ""),
             (facts.get("dns") or "").split(".")[0], (facts.get("netbios") or {}).get("name", ""), facts.get("host", ""),
             web["name"] if web else "", wsd.get("name", ""))
    return next((n for n in names if n and not NO_NAME.match(n)), "")


# Asking the device itself -------------------------------------------------------------------


async def open_ports(ip: str, slots: asyncio.Semaphore, ports=tuple(PORTS), timeout: float = 0.8) -> list[int]:
    """Which of these answer. A connection is opened and closed; nothing is sent, so a printer prints nothing."""
    found = await _try_ports(ip, slots, ports, timeout, 6)
    if not found and len(ports) > 10:                 # a small device on Wi-Fi drops several questions at once
        found = await _try_ports(ip, slots, (80, 6053), 2.0, 1)
    return found


async def _try_ports(ip: str, slots: asyncio.Semaphore, ports, timeout: float, at_once: int) -> list[int]:
    few = asyncio.Semaphore(at_once)

    async def one(port: int) -> int | None:
        async with few, slots:
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
            except (OSError, asyncio.TimeoutError):
                return None
            writer.close()
            return port
    return [p for p in await asyncio.gather(*(one(p) for p in ports)) if p]


async def web_page(ip: str, ports: list[int]) -> dict:
    """The front page's title, the server's name and what its sign-in calls itself."""
    for port in (p for p in (80, 8080, 8123, 5000, 3000, 9000, 443, 8443, 8006) if p in ports):
        tls = PORTS[port][1] == "https"
        path = "/"
        for _ in range(3):
            try:
                r = await fetch.get(ip, port, path, tls=tls, limit=48 * 1024)
            except fetch.FetchError:
                break
            to = r.headers.get("location", "")
            if r.status in (301, 302, 303, 307, 308) and to:
                # Only the way back to this same device is followed, whatever name the page uses for it.
                if to.startswith("https://") and not tls and 443 in ports:
                    port, tls, path = 443, True, "/"
                    continue
                here = local_part(to) if to.startswith("http://") else (port, to) if to.startswith("/") and not to.startswith("//") else None
                if here and here != (port, path) and here[0] in ports:
                    port, path = here
                    continue
            title = re.search(r"<title[^>]{0,100}>([^<]{1,200})", r.text(), re.I)
            realm = re.search(r'realm="([^"]{1,80})"', r.headers.get("www-authenticate", ""))
            return {"port": port, "tls": tls, "title": text(html.unescape(title.group(1)).encode(), 100) if title else "",
                    "server": text(r.headers.get("server", "").encode(), 80),
                    "realm": text(realm.group(1).encode(), 80) if realm else ""}
    return {}


async def upnp_page(ip: str, seen: dict) -> dict:
    out = {"name": "", "maker": "", "model": "", "kind": "", "server": seen.get("server", "")}
    for url in seen.get("locations", []):
        where = local_part(url)
        if not where:
            continue
        try:
            r = await fetch.get(ip, where[0], where[1], limit=64 * 1024)
        except fetch.FetchError:
            continue
        w = xml_words(r.text(), "friendlyName", "manufacturer", "modelName", "modelNumber", "deviceType")
        if w:
            model = " ".join(dict.fromkeys(filter(None, (w.get("modelName"), w.get("modelNumber")))))
            out.update(name=w.get("friendlyName", ""), maker=w.get("manufacturer", ""), model=model[:80],
                       kind=(re.search(r":device:([A-Za-z0-9_-]+)", w.get("deviceType", "")) or ["", ""])[1])
            break
    return out


async def _json(ip: str, path: str, port: int = 80):
    try:
        r = await fetch.get(ip, port, path, limit=96 * 1024)
    except fetch.FetchError:
        return None
    return r.json() if r.status == 200 else None


def _word(value, limit: int = 80) -> str:
    return text(str(value).encode(), limit) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def read_shelly(info: dict, status: dict) -> dict:
    gen2 = "gen" in info
    model = _word(info.get("app") or info.get("model") or info.get("type"))
    live = []
    if gen2:
        for key, part in status.items():
            if isinstance(part, dict) and re.match(r"^(switch|light|cover):\d$", key):
                label = key.split(":")[0].title() + ("" if key.endswith(":0") else " " + str(int(key[-1]) + 1))
                if "output" in part:
                    live.append([label, "On" if part["output"] else "Off"])
                if isinstance(part.get("apower"), (int, float)):
                    live.append([f"{label} Power", f"{part['apower']:g} W"])
    else:
        for i, relay in enumerate(status.get("relays") or []):
            if isinstance(relay, dict):
                live.append(["Relay" + (f" {i + 1}" if i else ""), "On" if relay.get("ison") else "Off"])
        for meter in (status.get("meters") or [])[:4]:
            if isinstance(meter, dict) and isinstance(meter.get("power"), (int, float)):
                live.append(["Power", f"{meter['power']:g} W"])
    wifi = _dict(status.get("wifi") or status.get("wifi_sta"))
    if isinstance(wifi.get("rssi"), int):
        live.append(["Wi-Fi Signal", f"{wifi['rssi']} dBm"])
    locked = bool(info.get("auth") or info.get("auth_en"))
    if locked:
        live.append(["State", "Behind a password"])
    return {"is": "a Shelly", "kind": "smart", "make": "Shelly", "model": model, "name": _word(info.get("name")),
            "version": _word(info.get("ver") or info.get("fw")).split("/")[-1].split("@")[0].split("-g")[0].lstrip("v"), "live": live}


def read_tasmota(got: dict) -> dict:
    s, sts = _dict(got.get("Status")), _dict(got.get("StatusSTS"))
    names = s.get("FriendlyName")
    name = _word(s.get("DeviceName")) or _word(names[0] if isinstance(names, list) and names else "")
    live = [[k.title().replace("Power", "Output ").strip(), str(v).title()] for k, v in sts.items()
            if re.match(r"^POWER\d?$", str(k)) and isinstance(v, str)]
    energy = _dict(_dict(got.get("StatusSNS")).get("ENERGY"))
    if isinstance(energy.get("Power"), (int, float)):
        live.append(["Power", f"{energy['Power']:g} W"])
    wifi = _dict(sts.get("Wifi"))
    if isinstance(wifi.get("Signal"), int):
        live.append(["Wi-Fi Signal", f"{wifi['Signal']} dBm"])
    if sts.get("Uptime"):
        live.append(["Running For", _word(sts["Uptime"])])
    return {"is": "Tasmota", "kind": "smart", "make": "Tasmota", "model": _word(_dict(got.get("StatusFWR")).get("Hardware")),
            "name": name, "version": _word(_dict(got.get("StatusFWR")).get("Version")).split("(")[0], "live": live}


def read_wled(info: dict, state: dict) -> dict:
    leds = _dict(info.get("leds"))
    live = []
    if "on" in state:
        live.append(["Light", "On" if state["on"] else "Off"])
    if isinstance(state.get("bri"), int):
        live.append(["Brightness", f"{round(state['bri'] / 255 * 100)} %"])
    if isinstance(leds.get("count"), int):
        live.append(["LEDs", str(leds["count"])])
    if isinstance(_dict(info.get("wifi")).get("signal"), int):
        live.append(["Wi-Fi Signal", f"{info['wifi']['signal']} %"])
    return {"is": "WLED", "kind": "smart", "make": "WLED", "model": _word(info.get("arch")).upper(), "name": _word(info.get("name")),
            "version": _word(info.get("ver")), "live": live}


def read_esphome(txt: dict) -> dict:
    live = [[label, txt[k]] for k, label in (("project_name", "Project"), ("project_version", "Project Version")) if txt.get(k)]
    if txt.get("network"):
        live.append(["Connected By", {"wifi": "Wi-Fi", "ethernet": "Ethernet", "thread": "Thread"}.get(txt["network"], txt["network"])])
    if "api_encryption" in txt or "api_encryption_supported" in txt:
        live.append(["Encryption", "On" if "api_encryption" in txt else "Off"])
    return {"is": "ESPHome", "kind": "esp", "make": "ESPHome", "model": " ".join(filter(None, (txt.get("platform"), txt.get("board")))),
            "name": txt.get("friendly_name", ""), "version": txt.get("version", ""), "live": live}


async def ask_maker(ip: str, facts: dict) -> dict:
    """The device's version and state, from an address its maker leaves open. Each is asked only when another clue
    points at that maker, so nothing else on the network gets a stranger's question."""
    ports = set(facts.get("ports") or [])
    web = facts.get("web") or {}
    hints = " ".join(filter(None, (facts.get("maker"), facts.get("host"), facts.get("dns"), web.get("title"), web.get("server"),
                                   web.get("realm"), (facts.get("upnp") or {}).get("model"), (facts.get("upnp") or {}).get("name")))).lower()
    esphome = _service(facts, "_esphomelib._tcp")
    if esphome:
        return read_esphome(esphome["txt"])
    if 80 in ports and (_service(facts, "_shelly._tcp") or "shelly" in hints or "allterco" in hints):
        info = await _json(ip, "/shelly")
        if isinstance(info, dict) and ("mac" in info or "id" in info):
            locked = info.get("auth") or info.get("auth_en")
            status = None if locked else await _json(ip, "/rpc/Shelly.GetStatus" if "gen" in info else "/status")
            return read_shelly(info, _dict(status))
    shelly = _service(facts, "_shelly._tcp")
    if shelly and shelly["txt"].get("app"):           # it was too busy to answer, and says the main thing by mDNS
        return read_shelly({"gen": shelly["txt"].get("gen"), "app": shelly["txt"]["app"], "ver": shelly["txt"].get("ver")}, {})
    if 80 in ports and (_service(facts, "_wled._tcp") or "wled" in hints):
        info = await _json(ip, "/json/info")
        if isinstance(info, dict) and info.get("brand", "WLED") == "WLED" and "ver" in info:
            return read_wled(info, _dict(await _json(ip, "/json/state")))
    if 80 in ports and "tasmota" in hints:
        got = await _json(ip, "/cm?cmnd=Status%200")
        if isinstance(got, dict) and "Status" in got:
            return read_tasmota(got)
    if 80 in ports and (_service(facts, "_hue._tcp") or "hue" in hints or "philips lighting" in hints or "signify" in hints):
        got = await _json(ip, "/api/config")
        if isinstance(got, dict) and "bridgeid" in got:
            return {"is": "a Hue bridge", "kind": "smart", "make": "Philips Hue", "model": _word(got.get("modelid")),
                    "name": _word(got.get("name")), "version": _word(got.get("swversion")), "live": []}
    if 1400 in ports and ("sonos" in hints or _service(facts, "_sonos._tcp")):
        try:
            w = xml_words((await fetch.get(ip, 1400, "/xml/device_description.xml", limit=64 * 1024)).text(),
                          "roomName", "modelName", "displayName", "softwareVersion", "displayVersion")
        except fetch.FetchError:
            w = {}
        if w:
            return {"is": "a Sonos", "kind": "speaker", "make": "Sonos", "model": w.get("modelName", ""), "name": w.get("roomName", ""),
                    "version": w.get("displayVersion") or w.get("softwareVersion", ""), "live": []}
    if 8060 in ports:
        try:
            w = xml_words((await fetch.get(ip, 8060, "/query/device-info", limit=64 * 1024)).text(),
                          "user-device-name", "model-name", "software-version", "power-mode", "network-type")
        except fetch.FetchError:
            w = {}
        if w.get("model-name"):
            live = [["Power", "On" if w["power-mode"] == "PowerOn" else "Standby"]] if w.get("power-mode") else []
            return {"is": "a Roku", "kind": "tv", "make": "Roku", "model": w["model-name"], "name": w.get("user-device-name", ""),
                    "version": w.get("software-version", ""), "live": live}
    if 8008 in ports:
        got = await _json(ip, "/setup/eureka_info", 8008)
        if isinstance(got, dict) and got.get("name"):
            cast = _service(facts, "_googlecast._tcp")
            return {"is": "a Google Cast device", "kind": "tv", "make": "Google Cast", "model": (cast or {"txt": {}})["txt"].get("md", ""),
                    "name": _word(got["name"]), "version": _word(got.get("cast_build_revision") or got.get("build_version")), "live": []}
    ha = _service(facts, "_home-assistant._tcp")
    if ha:
        return {"is": "Home Assistant", "kind": "hub", "make": "Home Assistant", "model": "", "name": ha["txt"].get("location_name", ""),
                "version": ha["txt"].get("version", ""), "live": []}
    return {}
