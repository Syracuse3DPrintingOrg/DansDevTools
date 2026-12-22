from .base import LABELS, POWER_ON, SETTINGS, Cannot, Driver, Refused, view
from .esphome import Esphome, Feed
from .others import Govee, Kasa
from .shelly import Shelly1, Shelly2
from .tasmota import Tasmota
from .wled import Wled

DRIVERS: dict[str, Driver] = {d.kind: d for d in (Shelly1(), Shelly2(), Esphome(), Tasmota(), Wled(), Kasa(), Govee())}

__all__ = ["DRIVERS", "LABELS", "POWER_ON", "SETTINGS", "Cannot", "Driver", "Feed", "Refused", "view"]
