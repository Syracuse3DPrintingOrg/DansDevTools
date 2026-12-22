"""Drivers: one per source type, made from a channel's checked settings.

A driver either reads in a worker thread (`blocking = True`, `read_sync()`:
I2C, serial, HTTP, sockets) or on the poller's event loop (`read()`: Modbus,
through pymodbus's async client). Hardware and network libraries are imported
only when a channel that needs them starts, so a missing one shows as that
channel's error instead of stopping the tool.
"""

from __future__ import annotations

import threading

from ..vault import NoVault
from .i2c import Ads1115Clamp, I2CBus, Ina2xx


class ContextError(RuntimeError):
    pass


class Context:
    """What drivers share: the register maps, the I2C and Modbus buses, secrets and serial ports."""

    def __init__(self, maps: dict, smbus_factory=None, serial_factory=None, modbus_client_factory=None,
                 vault=None, hid_factory=None) -> None:
        self.maps = maps
        self.smbus_factory = smbus_factory
        self.serial_factory = serial_factory
        self.modbus_client_factory = modbus_client_factory
        self.hid_factory = hid_factory        # (kind, model, which) -> an open port, in place of /dev/hidraw
        self.vault = vault or NoVault()       # passwords and tokens, by address
        self.i2c_buses: dict[int, I2CBus] = {}
        self.modbus_buses: dict[tuple, object] = {}
        self._lock = threading.Lock()

    def i2c(self, number: int) -> I2CBus:
        with self._lock:
            if number not in self.i2c_buses:
                self.i2c_buses[number] = I2CBus(number, self.smbus_factory)
            return self.i2c_buses[number]

    def modbus_bus(self, cfg: dict):
        from .modbus import ModbusBus
        if cfg.get("transport") == "tcp":
            key: tuple = ("tcp", cfg["host"], cfg["tcp_port"])
            params = {"host": cfg["host"], "tcp_port": cfg["tcp_port"], "timeout": cfg.get("timeout", 1.0)}
        else:
            key = ("rtu", cfg["port"])
            params = {k: cfg[k] for k in ("port", "baudrate", "parity", "bytesize", "stopbits")}
            params.update(timeout=cfg.get("timeout", 1.0), inter_frame_ms=cfg.get("inter_frame_ms", 0.0))
        with self._lock:
            bus = self.modbus_buses.get(key)
            if bus is None:
                bus = ModbusBus(key[0], params, self.modbus_client_factory)
                self.modbus_buses[key] = bus
            elif key[0] == "rtu":
                line = ("baudrate", "parity", "bytesize", "stopbits")
                if any(bus.params[k] != params[k] for k in line):
                    raise ContextError(f"{cfg['port']} is already open at {bus.params['baudrate']} "
                                       f"{bus.params['bytesize']}{bus.params['parity']}{bus.params['stopbits']} for "
                                       "another channel. Devices on one bus share its line settings.")
            return bus

    def open_serial(self, port: str, baudrate: int, timeout: float):
        if self.serial_factory:
            return self.serial_factory(port, baudrate, timeout)
        from .serialdev import open_serial
        return open_serial(port, baudrate, timeout)

    def open_hid(self, kind: str, model: str, which: str, title: str):
        """A HID device a source reads, opened. port.about says what it is: {"vendor", "product", "name", ...}."""
        if self.hid_factory:
            return self.hid_factory(kind, model, which)
        from .. import hid
        from .serialdev import LineError
        about = hid.pick(hid.devices(), kind, model, which)
        if about is None:
            raise LineError(f"The {title} is not plugged in")
        port = hid.HidPort(about["path"])
        port.about = about
        return port

    def prune(self, channels: list[dict]) -> list:
        """Forget buses no channel uses any more. Returns the Modbus buses dropped, to be closed."""
        used_i2c = {c["bus"] for c in channels if c["type"] in ("ina2xx", "ads1115-ct")}
        used_mb = set()
        for c in channels:
            if c["type"] == "modbus" or c["type"] == "sunspec":
                if c["type"] == "sunspec" or c.get("transport") == "tcp":
                    used_mb.add(("tcp", c["host"], c["tcp_port"]))
                else:
                    used_mb.add(("rtu", c["port"]))
        dropped = []
        with self._lock:
            for n in list(self.i2c_buses):
                if n not in used_i2c:
                    self.i2c_buses.pop(n).close()
            for key in list(self.modbus_buses):
                if key not in used_mb:
                    dropped.append(self.modbus_buses.pop(key))
        return dropped


class _I2C:
    blocking = True

    def __init__(self, inner) -> None:
        self.inner = inner

    def read_sync(self):
        return self.inner.read()

    @property
    def burst(self):
        """Catching inrush: only the current sensors can read that fast."""
        return self.inner.burst if hasattr(self.inner, "burst") else None

    def close_sync(self) -> None:
        pass


def make(cfg: dict, ctx: Context):
    """The driver for one channel."""
    kind = cfg["type"]
    if kind == "ina2xx":
        return _I2C(Ina2xx(cfg, ctx.i2c(cfg["bus"])))
    if kind == "ads1115-ct":
        return _I2C(Ads1115Clamp(cfg, ctx.i2c(cfg["bus"])))
    if kind == "modbus":
        from .modbus import MapDriver
        return MapDriver(cfg, ctx)
    if kind == "sunspec":
        from .sunspec import SunSpecDriver
        return SunSpecDriver(cfg, ctx)
    if kind == "vedirect":
        from .serialdev import VeDirectDriver
        return VeDirectDriver(cfg, ctx)
    if kind == "scpi":
        from .serialdev import ScpiDriver
        return ScpiDriver(cfg, ctx)
    if kind == "mqtt":
        from .mqtt import MqttDriver
        return MqttDriver(cfg, ctx)
    if kind == "usbtester":
        from .usbtester import UsbTester
        return UsbTester(cfg, ctx)
    if kind == "dmm":
        from .dmm import ScpiDmm, UnitDmm
        return (UnitDmm if cfg["model"] == "ut61eplus" else ScpiDmm)(cfg, ctx)
    if kind == "eload":
        from .eload import HidLoad, SerialLoad
        return (HidLoad if cfg["model"] == "dl24-usb" else SerialLoad)(cfg, ctx)
    if kind == "demo" and cfg["kind"] in ("tester", "meter", "cell"):
        from ..pretend import demo_gear
        return demo_gear(cfg)
    if kind == "demo":
        from .demo import DemoDriver
        return DemoDriver(cfg, ctx)
    from . import net
    cls = {"shelly": net.Shelly, "tasmota": net.Tasmota, "esphome": net.EspHome, "kasa": net.Kasa,
           "iotawatt": net.IoTaWatt, "nut": net.Nut, "homeassistant": net.HomeAssistant}[kind]
    return cls(cfg, ctx)
