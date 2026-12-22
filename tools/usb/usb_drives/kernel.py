"""What the kernel says when something about USB goes wrong, as sentences.

Plugging in and pulling out are seen in sysfs (watch.py). This is for what sysfs
does not show: a device that never got as far as being one, a socket that was
switched off, a card that gives errors.
"""

from __future__ import annotations

import re

PORT = re.compile(r"^(?:usb|hub) (usb\d+|\d+-[\d.]+(?::\d+\.\d+)?)(?:-port(\d+))?: ")
DISK = re.compile(r"\[(sd[a-z]+)\]|dev (sd[a-z]+)")

# (what to look for, what kind it is, tone, title, sentence). The first that fits is used.
CASES = [(re.compile(a, re.I), *rest) for a, *rest in (
    (r"over-?current (condition|change)", "power", "bad", "Too much current", "The socket was switched off to protect the device: what is plugged in draws too much, or its cable or plug has a short. Pull it out. Do not put it back before the cable is checked."),
    (r"undervoltage detected", "supply", "warn", "This device's own supply is low", "Its voltage dropped. USB devices drop out when that happens. Use the supply made for it, and a shorter or thicker cable."),
    (r"Voltage normalised", "supply-ok", "ok", "This device's supply is back to normal", ""),
    (r"insufficient available bus power", "power", "bad", "Not enough power for it", "The device asked for more than this socket or hub may give, so it was left off. Plug it straight into the device, or use a hub with its own supply."),
    (r"Cannot enable\. Maybe the USB cable is bad", "cable", "bad", "Does not get going: try another cable", "Something is plugged in, but it does not start. That is most often the cable, and next a dirty or loose plug."),
    (r"device not accepting address|unable to enumerate USB device|device descriptor read|unable to read config|can't read configurations", "cable", "bad", "Plugged in, but does not answer", "The device started and then did not answer. Try another cable first, then another socket. If it is the same everywhere, the device itself is broken."),
    (r"can't set config|string descriptor \d+ read error|config \d+ .*(invalid|too short)|config index \d+ descriptor", "odd", "warn", "Answers with mistakes", "What the device says about itself does not add up. It may work all the same. If it does not, try another cable."),
    (r"disabled by hub \(EMI", "noise", "warn", "Switched off by interference", "The link was disturbed and was started again. Look for a poor cable, or a strong radio or motor beside it."),
    (r"not enough bandwidth", "busy", "warn", "The bus is full", "There is no room left on this bus for what the device wants to send. Move it, or another busy one such as a camera, to a socket on the other side."),
    (r"reset (low|full|high|SuperSpeed|SuperSpeedPlus)\S*.* USB device|Warm reset", "reset", "warn", "Was restarted by the kernel", "The device stopped answering and was reset. Once in a while that is nothing. Again and again it is the cable, the plug or too little power."),
    (r"HC died|host controller not responding|xHCI host.*died", "dead", "bad", "The USB controller stopped", "Every socket is dead until this device is restarted."),
    (r"critical medium error|Unrecovered read error|Medium Error", "medium", "bad", "Part of a drive cannot be read", "The memory itself is failing in places. Copy off what matters now: Back Up goes round the bad places."),
    (r"I/O error, dev sd|Buffer I/O error on dev", "io", "bad", "A drive gave an error", "A read or a write did not work. If the drive was just pulled out that is why. If not, test it."),
    (r"Write Protect is on", "locked", "warn", "A drive is locked against writing", "A card or its adapter has a small lock switch on the side."),
    (r"(EXT4|FAT|exFAT)-fs.*(error|corrupt|was not properly unmounted)|ntfs3.*(dirty|corrupt)", "dirty", "warn", "A drive was pulled before it was ready", "Its file system has marks of that. Use Eject before pulling a drive."),
)]


def explain(text: str) -> dict | None:
    """{"kind", "tone", "title", "text", "path", "disk"}, or None for a line nobody needs to see."""
    for pattern, kind, tone, title, says in CASES:
        if pattern.search(text):
            return {"kind": kind, "tone": tone, "title": title, "text": says, "path": path(text), "disk": next((x for m in [DISK.search(text)] if m for x in m.groups() if x), "")}
    return None


def path(text: str) -> str:
    """The port a line is about, named as sysfs names a device in it: usb 1-1-port3 and hub 1-1:1.0 port 3 are 1-1.3."""
    m = PORT.match(text)
    if not m:
        return ""
    where, port = m[1].split(":")[0], m[2]
    if where.startswith("usb"):
        return f"{where[3:]}-{port}" if port else ""
    if port:
        return f"{where}.{port}"
    return where
