"""Fakes for the hardware, so the suite runs on any machine with nothing plugged in."""

import asyncio
import queue
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bus_monitor.app import create_app
from bus_monitor.manager import Manager


@pytest.fixture(autouse=True)
def etc(tmp_path, monkeypatch):
    """benchkit.gate and benchkit.web read /etc/ddt; every test gets its own empty one."""
    folder = tmp_path / "etc"
    folder.mkdir()
    monkeypatch.setenv("DDT_ETC", str(folder))
    monkeypatch.delenv("DDT_KEY_SHA256", raising=False)
    return folder


class FakeSerial:
    """Bytes put in with feed() come out of read(); what the tool writes is kept in .written."""

    def __init__(self, cfg=None, timeout=0.01):
        self.cfg = cfg
        self.timeout = timeout
        self.incoming: queue.Queue = queue.Queue()
        self.written = bytearray()
        self.closed = False

    def feed(self, data: bytes) -> None:
        self.incoming.put(data)

    def read(self, n):
        if self.closed:
            raise OSError("closed")
        try:
            return self.incoming.get(timeout=self.timeout)
        except queue.Empty:
            return b""

    def write(self, data):
        self.written += data
        return len(data)

    def flush(self):
        pass

    def cancel_read(self):
        pass

    def close(self):
        self.closed = True


def uart(data: bytes, sent=(9600, "N", 8, 1), read=(9600, "N", 8, 1)) -> bytes:
    """What a UART set to `read` makes of bytes sent at `sent`: (baud, parity, data bits, stop bits).

    The bits are laid out in time and sampled in the middle of each bit the reader expects, so a wrong speed or
    parity gives the garbage a real port gives. A byte with a wrong stop or parity bit comes out as 0, as the
    kernel does it with INPCK on.
    """
    baud, parity, size, stops = sent
    bits: list[int] = [1, 1]
    for byte in data:
        body = [byte >> i & 1 for i in range(size)]
        bits += [0, *body] + ([] if parity == "N" else [(sum(body) + (parity == "O")) % 2]) + [1] * int(stops)
    slot = 1 / baud
    baud, parity, size, _ = read
    step = 1 / baud
    level = lambda t: bits[int(t / slot)] if int(t / slot) < len(bits) else 1  # noqa: E731
    out, i = bytearray(), 1
    while i < len(bits):
        if not (bits[i] == 0 and bits[i - 1] == 1):
            i += 1
            continue
        at = i * slot + 1.5 * step
        body = [level(at + k * step) for k in range(size)]
        at += size * step
        good = True
        if parity != "N":
            good = level(at) == (sum(body) + (parity == "O")) % 2
            at += step
        good = good and level(at) == 1
        out.append(sum(b << k for k, b in enumerate(body)) if good else 0)
        i = max(i + 1, int(at / slot) + (1 if level(at) else 0))
    return bytes(out)


class Line:
    """A serial line with traffic on it, seen through a port whose settings can be changed while it is open."""

    def __init__(self, said: list[bytes], sent=(9600, "N", 8, 1), pause: float = 0.002):
        self.said, self.sent, self.pause = said, sent, pause
        self.baudrate, self.parity, self.bytesize, self.stopbits = 9600, "N", 8, 1
        self.written, self.closed, self.n = bytearray(), False, 0
        self.settings: list[tuple] = []

    def read(self, n):
        time.sleep(self.pause)
        if not self.said:
            return b""
        now = (self.baudrate, self.parity, self.bytesize, self.stopbits)
        if not self.settings or self.settings[-1] != now:
            self.settings.append(now)
        burst = self.said[self.n % len(self.said)]
        self.n += 1
        return uart(burst, self.sent, now)

    def write(self, data):
        self.written += data
        return len(data)

    def flush(self):
        pass

    def cancel_read(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


class FakeSMBus:
    def __init__(self, devices: dict[int, bytes]):
        self.devices = devices
        self.probed: list[int] = []
        self.writes: list[tuple] = []

    def read_byte(self, addr):
        self.probed.append(addr)
        if addr not in self.devices:
            raise OSError(121, "Remote I/O error")
        return self.devices[addr][0]

    def read_i2c_block_data(self, addr, reg, count):
        if addr not in self.devices:
            raise OSError(121, "Remote I/O error")
        return list(self.devices[addr][reg:reg + count])

    def write_i2c_block_data(self, addr, reg, data):
        self.writes.append((addr, reg, list(data)))

    def close(self):
        pass


class FakeSpi:
    def __init__(self, regs: bytes):
        self.regs = regs
        self.sent: list[list[int]] = []

    def xfer(self, data):
        self.sent.append(list(data))
        reg = data[0] & 0x7F
        return [0] + list(self.regs[reg:reg + len(data) - 1])

    def close(self):
        pass


class Hardware:
    """Openers handed to the manager, and the fakes they return."""

    def __init__(self):
        self.serial: dict[str, FakeSerial] = {}
        self.i2c = FakeSMBus({0x48: bytes([0x19, 0x80, 0, 0]), 0x50: bytes(4), 0x76: bytes([0x60, 1, 2, 3])})
        self.spi = FakeSpi(bytes(range(16)))
        self.can_channel = f"test-{time.monotonic_ns()}"

    def open_serial(self, cfg, timeout):
        port = self.serial.setdefault(cfg["port"], FakeSerial(cfg))
        port.closed = False
        return port

    def open_can(self, cfg):
        import can

        return can.Bus(interface="virtual", channel=self.can_channel, fd=cfg.get("fd", False))

    def openers(self):
        return {"serial": self.open_serial, "i2c": lambda path: self.i2c,
                "spi": lambda path, mode, speed: self.spi, "can": self.open_can}


@pytest.fixture
def hw():
    return Hardware()


@pytest.fixture
def root(tmp_path):
    """A fake / with a Pi 5 model, two USB serial adapters, an I2C bus, a CAN interface and 1-Wire sensors."""
    r = tmp_path / "root"
    (r / "proc/device-tree").mkdir(parents=True)
    (r / "proc/device-tree/model").write_text("Raspberry Pi 5 Model B Rev 1.0\x00")
    usb = r / "sys/devices/platform/usb1/1-1"
    (usb / "1-1:1.0/ttyUSB0").mkdir(parents=True)
    for k, v in {"idVendor": "0403", "idProduct": "6001", "manufacturer": "FTDI", "product": "FT232R USB UART",
                 "serial": "A10K1234"}.items():
        (usb / k).write_text(v + "\n")
    (r / "sys/class/tty/ttyUSB0").mkdir(parents=True)
    (r / "sys/class/tty/ttyUSB0/device").symlink_to(usb / "1-1:1.0/ttyUSB0")
    (r / "sys/bus/usb/devices").mkdir(parents=True)
    (r / "sys/bus/usb/devices/1-1").symlink_to(usb)
    (r / "dev/serial/by-id").mkdir(parents=True)
    (r / "dev/ttyUSB0").write_text("")
    (r / "dev/ttyAMA0").write_text("")
    (r / "dev/i2c-1").write_text("")
    (r / "dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A10K1234-if00-port0").symlink_to("../../ttyUSB0")
    net = r / "sys/class/net/can0"
    net.mkdir(parents=True)
    (net / "type").write_text("280\n")
    (net / "operstate").write_text("up\n")
    eth = r / "sys/class/net/eth0"
    eth.mkdir(parents=True)
    (eth / "type").write_text("1\n")
    w1 = r / "sys/bus/w1/devices"
    (w1 / "28-0000075a1b2c").mkdir(parents=True)
    (w1 / "28-0000075a1b2c/w1_slave").write_text(
        "72 01 4b 46 7f ff 0e 10 57 : crc=57 YES\n72 01 4b 46 7f ff 0e 10 57 t=23125\n")
    (w1 / "28-00000bad0001").mkdir()
    (w1 / "28-00000bad0001/w1_slave").write_text(
        "50 05 4b 46 7f ff 0c 10 1c : crc=1c NO\n50 05 4b 46 7f ff 0c 10 1c t=85000\n")
    (w1 / "w1_bus_master1").mkdir()
    return r


@pytest.fixture
def make(tmp_path, hw, root):
    """make() -> (TestClient, Manager), started; closed at the end of the test."""
    made = []

    def _make(state=None, **kw):
        mgr = Manager(state or tmp_path / "state", openers=hw.openers(), root=root, **kw)
        client = TestClient(create_app(manager=mgr), base_url="http://bench.example.com")
        client.__enter__()
        made.append(client)
        return client, mgr

    yield _make
    for c in made:
        c.__exit__(None, None, None)


def wait_for(fn, timeout=5.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    raise AssertionError("timed out waiting")


def events(client, mgr, **params):
    mgr.drain()
    return client.get("/api/events", params=params).json()["events"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ModbusServer:
    """A pymodbus 3.16 TCP server on localhost in its own thread: units 1 and 3, registers 0 to 199.

    Unit 1 answers register 150 and up with exception 2 (illegal data address). Unknown units get no
    answer at all (ignore_missing_devices), as on a real RS-485 line.
    """

    def __init__(self):
        from pymodbus.constants import ExcCodes
        from pymodbus.server import ModbusTcpServer
        from pymodbus.simulator import DataType, SimData, SimDevice

        self.port = free_port()
        self.writes: list = []
        outer = self

        async def action(fc, start, addr, count, regs, set_values):
            if addr >= 150:
                return ExcCodes.ILLEGAL_ADDRESS
            if set_values is not None:
                outer.writes.append((fc, addr, list(set_values)))
            return None

        values = [0] * 200
        values[0] = 2314  # voltage x 0.1
        values[1] = 0x0004  # status: bit 2
        values[2] = 50  # setpoint
        devices = [SimDevice(id=u, simdata=[SimData(0, count=200, values=list(values), datatype=DataType.REGISTERS)],
                             action=action) for u in (1, 3)]
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

        async def build():
            # pymodbus binds its transport to the running loop, so the server is made on it.
            self.server = ModbusTcpServer(devices, address=("127.0.0.1", self.port), ignore_missing_devices=True)
            self.task = asyncio.create_task(self.server.serve_forever())

        asyncio.run_coroutine_threadsafe(build(), self.loop).result(5)
        wait_for(self._accepts)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _accepts(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                return True
        except OSError:
            return False

    def close(self):
        fut = asyncio.run_coroutine_threadsafe(self.server.shutdown(), self.loop)
        try:
            fut.result(3)
        except Exception:  # noqa: BLE001
            pass
        self.loop.call_soon_threadsafe(self.task.cancel)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(3)


@pytest.fixture
def modbus_server():
    s = ModbusServer()
    yield s
    s.close()


METER_MAP = """
format = "ddt-register-map/1"
id = "bench-meter"
title = "Bench meter"
[registers.voltage]
address = 0
table = "holding"
scale = 0.1
unit = "V"
[registers.status]
address = 1
table = "holding"
fault_bits = { 2 = "Over temperature" }
[registers.setpoint]
address = 2
table = "holding"
access = "rw"
unit = "V"
min = 0
max = 60
"""


@pytest.fixture
def meter_map() -> str:
    return METER_MAP


def allow_writes(etc: Path) -> None:
    (etc / "bus-monitor.allow-writes").write_text('{"on": "2026-12-17T10:00:00Z", "by": "bench"}')
