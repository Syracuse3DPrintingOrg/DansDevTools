"""Reads what a board says when it starts, and finds the speed it says it at."""

from __future__ import annotations

import re

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FIRMWARE = [
    ("ESPHome", re.compile(r"ESPHome version ([0-9][\w.+-]{1,30})")),
    ("Tasmota", re.compile(r"Tasmota Version ([0-9][0-9.]{1,20})")),
    ("CircuitPython", re.compile(r"CircuitPython ([0-9][\w.+-]{1,30})")),
    ("MicroPython", re.compile(r"MicroPython v([0-9][\w.+-]{1,30})")),
    ("WLED", re.compile(r"WLED (?:v|version )?([0-9][\w.+-]{1,30})")),
    ("Meshtastic", re.compile(r"(?:Meshtastic|firmware)[ =v]{1,3}([0-9]+\.[0-9]+\.[0-9]+\.[0-9a-f]{5,10})")),
    ("Marlin", re.compile(r"Marlin (?:bugfix-)?([0-9][\w.+-]{1,30})")),
    ("Grbl", re.compile(r"Grbl ([0-9]\.[0-9][a-z]?)")),
]
PLAIN = [("ESPHome", re.compile(r"\[(?:logger|wifi|api|app|esp32|safe_mode)(?::\d+)?\]:|esphome", re.I)), ("Tasmota", re.compile(r"Tasmota|tele/tasmota")),
         ("WLED", re.compile(r"^Ada\s*$|WLED", re.M))]
RESET = re.compile(r"rst:0x[0-9a-f]+ \(([A-Z0-9_]+)\)|rst cause:(\d+)")
CRASH = re.compile(r"Guru Meditation Error: Core\s+\d+ panic'ed \(([^)]{1,60})\)|\b(abort\(\) was called|Stack smashing protect failure|assert failed: [^\n(]{1,70})|^(Exception \(\d+\)):", re.M)
TRACE = re.compile(r"0x4[0-9a-f]{7}(?=:0x3f)|(?<=MEPC    : )0x4[0-9a-f]{7}|(?<=RA      : )0x4[0-9a-f]{7}")
ELF = re.compile(r"ELF file SHA256:\s+([0-9a-f]{8,64})")
BLANK = re.compile(r"invalid header: 0x|flash read err|Invalid image block, can't boot|ets_main\.c \d+", re.I)
NO_APP = re.compile(r"No bootable app partitions|Image hash failed|image is corrupt|Checksum failed|Factory app partition is not bootable", re.I)
TOO_BIG = re.compile(r"Detected size\((\d+)k\) smaller than the size in the binary image header\((\d+)k\)")


def clean(raw: bytes) -> str:
    return ANSI.sub("", raw.decode("utf-8", "replace").replace("\r", ""))


def read(raw: bytes) -> dict:
    """{state, says, firmware, version, reset, crash, idf, trace}.

    state: silent, boots, crash (once), loop (over and over), blank, bootloader, power or noise.
    """
    text = clean(raw)
    out = {"state": "silent", "says": "It has said nothing.", "firmware": "", "version": "", "reset": "", "crash": "", "idf": "", "project": "", "trace": [], "elf": ""}
    if not text.strip("\x00 \n\ufffd"):
        return out
    if len(raw) >= 24 and score(raw) < 0.7:
        return {**out, "state": "noise", "says": "What comes in is not text at this speed."}
    for name, pattern in FIRMWARE:
        m = pattern.search(text)
        if m:
            out.update(firmware=name, version=m.group(1).rstrip("."))
            break
    else:
        out["firmware"] = next((name for name, p in PLAIN if p.search(text)), "")
    m = re.search(r"boot: ESP-IDF (\S{1,40})", text)
    out["idf"] = m.group(1) if m else ""
    m = re.search(r"Project name:\s+(\S{1,60})", text)
    out["project"] = m.group(1) if m else ""
    if not out["version"]:
        m = re.search(r"App version:\s+(\S{1,40})", text)
        out["version"] = m.group(1) if m else ""
    resets = [m.group(1) or f"cause {m.group(2)}" for m in RESET.finditer(text)]
    out["reset"] = resets[-1] if resets else ""
    crashes = [next(g for g in m.groups() if g).strip() for m in CRASH.finditer(text)]
    out["crash"] = crashes[-1] if crashes else ""
    m = ELF.search(text)
    out["elf"] = m.group(1) if m else ""
    out["trace"] = list(dict.fromkeys(TRACE.findall(text)))[:40]
    name = " ".join(x for x in (out["firmware"] or out["project"], out["version"]) if x)
    big = TOO_BIG.search(text)
    last = text[max(text.rfind("rst:0x"), 0):]   # only the latest start says where the board is now
    if "Brownout detector was triggered" in text:
        out.update(state="power", says="The board keeps losing power (a brownout). Use a shorter, thicker cable or a stronger USB port.")
    elif "waiting for download" in last or "(DOWNLOAD_BOOT" in last or "DOWNLOAD(USB" in last:
        out.update(state="bootloader", says="The board is in its bootloader, waiting for firmware. Tap RESET on it to start what is on it.")
    elif big:
        out.update(state="loop", says=f"This firmware was built for {int(big.group(2)) // 1024} MB of flash and the board has {int(big.group(1)) // 1024} MB, so it cannot start.")
    elif BLANK.search(text):
        out.update(state="blank", says="There is no firmware on this board that can start.")
    elif NO_APP.search(text):
        out.update(state="blank", says="The bootloader starts, but there is no app it can run.")
    elif len(crashes) >= 2 or len(resets) >= 4:
        out.update(state="loop", says=f"{name or 'The firmware'} restarts over and over" + (f" ({out['crash']})." if out["crash"] else "."))
    elif crashes:
        out.update(state="crash", says=f"{name or 'The firmware'} started, then crashed ({out['crash']}).")
    else:
        out.update(state="boots", says=f"{name} is running." if name else "It is running, and does not say what it is.")
    return out


# The speed -----------------------------------------------------------------------------

# In the order worth trying: what boards use most first.
TRY = (115200, 9600, 74880, 57600, 230400, 38400, 19200, 460800, 921600, 1500000, 4800, 2400, 250000)
GOOD = frozenset(b"\t\n\r\x1b\x07\x08") | frozenset(range(0x20, 0x7F))
COMMON = frozenset(b" etaoinsrhldcumETAOINSR0123456789.:,-=()[]/_\r\n")


def score(raw: bytes) -> float:
    """How much like text bytes are, from 0 to 1. Read at the wrong speed, text turns into a few odd bytes over and over."""
    raw = raw.strip(b"\0")
    if not raw:
        return 0.0
    n = len(raw)
    good = sum(b in GOOD for b in raw) / n
    # UTF-8 letters are not noise.
    try:
        text = raw.decode("utf-8")
        good = max(good, sum(c.isprintable() or c in "\r\n\t\x1b" for c in text) / len(text))
    except UnicodeDecodeError:
        pass
    common = sum(b in COMMON for b in raw) / n
    variety = min(1.0, len(set(raw)) / min(12, max(4, n / 4)))
    return good * (0.55 + 0.3 * min(1.0, common / 0.6) + 0.15 * variety)
