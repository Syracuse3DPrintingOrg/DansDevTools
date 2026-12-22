"""What is plugged in, without a setting: the sensors on the header's I2C bus and USB thermal cameras.

Looking costs four empty writes on the bus and a glance at the system's list of cameras, every few seconds. numpy, which
takes half of this program's memory, is loaded only when something answers.
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path

from . import i2c

USB_IDS = {"0bda:5830"}
FLIR_IDS = {"09cb:100b"}
# Where each could be, in the order they are preferred when there are several.
PLACES = ((0x33, "melexis"), (0x69, "amg8833"), (0x68, "amg8833"), (0x5A, "mlx90614"))
ORDER = ("usb", "flir", "mlx90640", "mlx90641", "amg8833", "mlx90614")
TITLES = {"usb": "USB thermal camera", "flir": "FLIR camera", "mlx90640": "MLX90640", "mlx90641": "MLX90641", "amg8833": "AMG8833 Grid-EYE", "mlx90614": "MLX90614"}


def plugged(sys_root: str = "/sys", dev: str = "/dev") -> list[dict]:
    """USB cameras with one of these numbers: [{"node", "usb", "name"}]. Looks at the system's list only."""
    out = []
    for path in sorted(glob.glob(f"{sys_root}/class/video4linux/video*"), key=lambda p: int(re.sub(r"\D", "", p.rsplit("/", 1)[1]) or 0)):
        here = Path(os.path.realpath(f"{path}/device"))
        for up in (here, *here.parents[:3]):
            try:
                usb = f"{(up / 'idVendor').read_text().strip()}:{(up / 'idProduct').read_text().strip()}"
            except OSError:
                continue
            if usb in USB_IDS:
                try:
                    name = Path(f"{path}/name").read_text().strip()[:60]
                except OSError:
                    name = ""
                out.append({"node": f"{dev}/{path.rsplit('/', 1)[1]}", "usb": usb, "name": name})
            break
    return out


class Cameras:
    """The same, but looked up again only when a video device has come or gone: a Raspberry Pi has a dozen of its own, and
    asking each what it is takes longer than the rest of a look together."""

    def __init__(self, sys_root: str = "/sys", dev: str = "/dev") -> None:
        self.places, self.names, self.found = (sys_root, dev), None, []

    def __call__(self) -> list[dict]:
        try:
            names = sorted(os.listdir(f"{self.places[0]}/class/video4linux"))
        except OSError:
            names = []
        if names != self.names:
            self.names, self.found = names, plugged(*self.places) if names else []
        return self.found


class Flirs:
    """The USB ports with a FLIR camera, such as ["1-1.2"]. Not looked for among the webcams: it is none while this tool, or a
    program that was killed, has it. Looked up again only when a USB device has come or gone."""

    def __init__(self, sys_root: str = "/sys") -> None:
        self.root, self.names, self.found = f"{sys_root}/bus/usb/devices", None, []

    def __call__(self) -> list[str]:
        try:
            names = sorted(n for n in os.listdir(self.root) if ":" not in n)
        except OSError:
            names = []
        if names != self.names:
            self.names, self.found = names, [n for n in names if self._usb(n) in FLIR_IDS]
        return self.found

    def _usb(self, name: str) -> str:
        try:
            return ":".join(Path(f"{self.root}/{name}/{part}").read_text().strip() for part in ("idVendor", "idProduct"))
        except OSError:
            return ""

    def orphan(self, port: str) -> bool:
        """Whether no driver has it: a program was killed while it had borrowed the camera."""
        return os.path.isdir(f"{self.root}/{port}/{port}:1.0") and not os.path.exists(f"{self.root}/{port}/{port}:1.0/driver")


class Finder:
    """Looks on the device. look() gives what is there; make() opens one of them."""

    def __init__(self, header=i2c.header_bus, open_bus=i2c.Bus, cameras=None, flirs=None) -> None:
        self.header, self.open_bus, self.cameras, self.flirs = header, open_bus, cameras or Cameras(), flirs or Flirs()
        self.line, self.number = None, None
        self.info: dict | None = None
        self.known: dict[int, str] = {}      # what each address was found to be, "" for a part that is not ours
        self.usb: dict[str, bool] = {}
        self.mended: set[str] = set()        # FLIR cameras that were given back to the system once
        self.problem = ""

    def close(self) -> None:
        if self.line:
            self.line.close()
        self.line, self.number = None, None

    def bus(self):
        """The header's bus, opened once. None when it is off."""
        self.info = self.header()
        if not self.info or not self.info["open"]:
            self.close()
            return None
        if self.line is None or self.number != self.info["n"]:
            self.close()
            self.line, self.number = self.open_bus(self.info["n"]), self.info["n"]
        return self.line

    def look(self) -> list[dict]:
        self.problem, out = "", []
        cameras = self.cameras()
        self.usb = {node: yes for node, yes in self.usb.items() if any(c["node"] == node for c in cameras)}
        for cam in cameras:
            if cam["node"] not in self.usb:
                self.usb[cam["node"]] = self._temperatures(cam["node"])
            if self.usb[cam["node"]]:
                out.append({"id": "usb", "kind": "usb", "title": TITLES["usb"], "where": "USB", "node": cam["node"]})
        ports = self.flirs()
        self.mended &= set(ports)
        for port in ports:
            if port not in self.mended and self.flirs.orphan(port):
                self.mended.add(port)
                self._give_back(port)
            out.append({"id": "flir", "kind": "flir", "title": TITLES["flir"], "where": "USB", "port": port})
        try:
            line = self.bus()
            for address, what in PLACES if line else ():
                if address in self.info["taken"]:
                    continue
                if not line.answers(address):
                    self.known.pop(address, None)
                    continue
                if address not in self.known:       # a stranger is asked once, not every few seconds
                    self.known[address] = self._ask(line, address, what)
                kind = self.known[address]
                if kind:
                    out.append({"id": f"i2c-{address:02x}", "kind": kind, "title": TITLES[kind], "where": "I2C, GPIO 2 and 3", "address": address})
        except i2c.BusError as err:
            self.problem = str(err)
        return sorted(out, key=lambda f: ORDER.index(f["kind"]))

    def _temperatures(self, node: str) -> bool:
        from . import sensors, usbcam
        try:
            return usbcam.has_temperatures(node)
        except sensors.SensorError as err:
            self.problem = str(err)
            return False

    @staticmethod
    def _give_back(port: str) -> None:
        from . import flir
        flir.give_back(port)

    @staticmethod
    def _ask(line, address: int, what: str) -> str:
        from . import sensors
        if what == "melexis":
            return sensors.melexis_kind(line, address)
        if what == "amg8833":
            return "amg8833" if sensors.is_grid_eye(line, address) else ""
        return "mlx90614" if sensors.is_mlx90614(line, address) else ""

    def there(self, found: dict) -> bool:
        """Whether something found earlier still is, asked as gently as can be."""
        if found["kind"] == "usb":
            return any(c["node"] == found["node"] for c in self.cameras())
        if found["kind"] == "flir":
            return found["port"] in self.flirs()
        try:
            line = self.bus()
            return bool(line) and line.answers(found["address"])
        except i2c.BusError:
            return False

    def make(self, found: dict):
        """The sensor, not yet opened."""
        from . import flir, sensors, usbcam
        if found["kind"] == "flir":
            return flir.Flir(found["port"])
        if found["kind"] == "usb":
            return usbcam.UsbCamera(found["node"])
        kinds = {"mlx90640": sensors.Mlx90640, "mlx90641": sensors.Mlx90641, "amg8833": sensors.Amg8833, "mlx90614": sensors.Mlx90614}
        more = {"clock_hz": self.info["clock"]} if found["kind"] in ("mlx90640", "mlx90641") else {}
        sensor = kinds[found["kind"]](self.bus(), found["address"], **more)
        sensor.bus = "I2C"
        return sensor

    def off(self) -> dict | None:
        """What stands between the person and the I2C bus, and what puts it right."""
        if self.info is None:
            return {"title": "I2C is off on this device", "text": "The two I2C pins are ordinary pins until I2C is switched on in the device's "
                    "start-up settings. It takes two lines and a restart.",
                    "steps": [["/boot/firmware/config.txt", "dtparam=i2c_arm=on"], ["/etc/modules-load.d/i2c.conf", "i2c-dev"]]}
        if not self.info["open"]:
            return {"title": "The I2C bus is on, but programs cannot reach it", "text": "One part of the system, i2c-dev, is not loaded. It takes one line and a restart.",
                    "steps": [["/etc/modules-load.d/i2c.conf", "i2c-dev"]]}
        return None
