"""Source classes by type."""

from __future__ import annotations

from .board import I2cSource, OneWireSource, SpiSource
from .can import CanSource
from .demo import DemoSource
from .modbus import ModbusPollSource
from .mqtt import MqttSource
from .streams import SerialSource, TcpClientSource, TcpServerSource, UdpSource

CLASSES = {
    "serial": SerialSource, "modbus-sniff": SerialSource, "modbus-rtu": ModbusPollSource,
    "modbus-tcp": ModbusPollSource, "tcp-client": TcpClientSource, "tcp-server": TcpServerSource,
    "udp": UdpSource, "can": CanSource, "i2c": I2cSource, "spi": SpiSource, "one-wire": OneWireSource,
    "mqtt": MqttSource, "demo": DemoSource,
}
