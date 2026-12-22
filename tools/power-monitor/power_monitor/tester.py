"""Which kind of tester this is, and which adapters fit it for each source type (benchkit/hardware.toml)."""

from __future__ import annotations

import os
from pathlib import Path

from benchkit import hardware

# Source type -> the protocol in hardware.toml that carries it.
PROTOCOLS = {"ina2xx": "ina2xx", "ads1115-ct": "ct-clamp", "modbus": "modbus-rtu", "sunspec": "sunspec",
             "vedirect": "ve-direct", "scpi": "scpi", "shelly": "smart-plug", "tasmota": "smart-plug",
             "esphome": "smart-plug", "kasa": "smart-plug", "iotawatt": "iotawatt", "nut": "nut",
             "homeassistant": "home-assistant", "mqtt": "mqtt"}


def tester_id(model_file: str | None = None) -> tuple[str, str]:
    """(tester id, model text) from the device tree. Anything that is not a known Pi is a Linux PC."""
    path = Path(model_file or os.environ.get("POWER_MODEL_FILE", "/proc/device-tree/model"))
    try:
        model = path.read_bytes()[:200].rstrip(b"\x00").decode("ascii", "replace").strip()
    except OSError:
        return "linux-pc", ""
    low = model.lower()
    if "compute module 5" in low:
        return "cm5", model
    if "raspberry pi 5" in low:
        return "pi5", model
    if "raspberry pi 4" in low:
        return "pi4", model
    if "zero 2" in low:
        return "pi-zero-2w", model
    return "linux-pc", model


def hints(tester: str) -> list[dict]:
    """Per source type: the adapters that fit this tester, and the devices read that way."""
    try:
        hw = hardware.load()
    except (OSError, hardware.HardwareError, ValueError) as err:
        return [{"type": "", "protocol": "", "title": f"hardware.toml could not be read: {err}", "adapters": [],
                 "devices": []}]
    if tester not in hw["testers"]:
        tester = "linux-pc"
    out = []
    seen = set()
    for kind, proto in PROTOCOLS.items():
        if proto not in hw["protocols"]:
            continue
        key = proto
        types = [k for k, p in PROTOCOLS.items() if p == proto]
        if key in seen:
            continue
        seen.add(key)
        protos = [proto] + (["modbus-tcp"] if proto == "modbus-rtu" else [])
        adapters, devices = [], []
        for p in protos:
            for aid, a in hardware.adapters_for(hw, p, tester):
                if aid not in [x["id"] for x in adapters]:
                    adapters.append({"id": aid, "title": a["title"], "onboard": bool(a.get("onboard")),
                                     "usb": a.get("usb", ""), "notes": a.get("notes", "")})
            for did, d in hardware.devices_for(hw, p):
                if did not in [x["id"] for x in devices]:
                    devices.append({"id": did, "title": d["title"], "notes": d.get("notes", "")})
        out.append({"types": types, "protocol": proto, "title": hw["protocols"][proto]["title"],
                    "notes": hw["protocols"][proto].get("notes", ""), "adapters": adapters, "devices": devices})
    return out
