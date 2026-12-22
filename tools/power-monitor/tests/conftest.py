"""Fakes for every source, so the tests need no hardware and no network beyond localhost."""

import asyncio
import base64
import hashlib
import json
import math
import re
import socket
import socketserver
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture(autouse=True)
def etc(tmp_path, monkeypatch):
    """A private /etc/ddt for each test: no writes switch, no key, no secrets unless a test adds them."""
    d = tmp_path / "etc"
    d.mkdir()
    monkeypatch.setenv("DDT_ETC", str(d))
    monkeypatch.delenv("DDT_KEY_SHA256", raising=False)
    monkeypatch.setenv("POWER_MODEL_FILE", str(tmp_path / "no-model"))
    return d


class Given:
    """Secrets for a driver on its own, whatever its address. The rules about addresses are vault.py's, and test_vault.py's."""

    def __init__(self, **secrets) -> None:
        self.secrets = {k.replace("_", "-"): v for k, v in secrets.items()}

    def get(self, name, at):
        return self.secrets.get(name, "")

    def first(self, name, at):
        return ""

    def elsewhere(self, name, at):
        return []

    def worked(self, name, at):
        pass

    release = worked

    def use(self, name, at, ask):
        return ask(self.get(name, at))


# I2C ------------------------------------------------------------------------

class FakeIna238:
    """Register-level INA238: the chip's arithmetic from SHUNT_CAL, VSHUNT and VBUS, as the datasheet gives it."""

    def __init__(self, shunt_v=0.075, bus_v=12.0, temp_c=31.5) -> None:
        self.shunt_v, self.bus_v, self.temp_c = shunt_v, bus_v, temp_c
        self.regs = {0x00: 0, 0x01: 0xFB68, 0x02: 0x1000, 0x0B: 0x0001, 0x3E: 0x5449, 0x3F: 0x2381}
        self.writes = []

    def _adcrange(self):
        return (self.regs[0x00] >> 4) & 1

    def read(self, reg, n):
        lsb = 1.25e-6 if self._adcrange() else 5e-6
        cal = self.regs[0x02] / (4 if self._adcrange() else 1)
        vsh_raw = max(-32768, min(32767, round(self.shunt_v / lsb)))
        vbus_raw = round(self.bus_v / 3.125e-3)
        # CURRENT = Vshunt / (CURRENT_LSB x R), and CURRENT_LSB x R = SHUNT_CAL / 819.2e6
        cur_raw = max(-32768, min(32767, round(self.shunt_v * 819.2e6 / cal))) if cal else 0
        power_raw = round(abs(cur_raw) * vbus_raw / 64)  # 0.2 x CURRENT_LSB per count
        temp_raw = (round(self.temp_c / 0.125) << 4) & 0xFFFF
        values = {0x04: vsh_raw & 0xFFFF, 0x05: vbus_raw, 0x06: temp_raw, 0x07: cur_raw & 0xFFFF, 0x08: power_raw}
        value = values.get(reg, self.regs.get(reg, 0))
        return list(value.to_bytes(n, "big"))

    def write(self, reg, data):
        self.writes.append((reg, int.from_bytes(bytes(data), "big")))
        self.regs[reg] = int.from_bytes(bytes(data), "big")


class FakeAds1115:
    """A 60 Hz sine on the selected input: amplitude in volts, plus a bias for single-ended inputs."""

    def __init__(self, vrms=0.5, bias=0.0) -> None:
        self.vrms, self.bias = vrms, bias
        self.config = 0
        self.n = 0

    def read(self, reg, n):
        if reg == 0x01:
            return list(self.config.to_bytes(2, "big"))
        fs = {0: 6.144, 1: 4.096, 2: 2.048, 3: 1.024, 4: 0.512, 5: 0.256}[(self.config >> 9) & 7]
        t = self.n / 860.0
        self.n += 1
        v = self.bias + self.vrms * math.sqrt(2) * math.sin(2 * math.pi * 60 * t)
        raw = max(-32768, min(32767, round(v / fs * 32768)))
        return list((raw & 0xFFFF).to_bytes(2, "big"))

    def write(self, reg, data):
        if reg == 0x01:
            self.config = int.from_bytes(bytes(data), "big")


class FakeSMBus:
    """smbus2.SMBus stand-in: devices by address, block reads and writes only, as the drivers use."""

    def __init__(self, devices) -> None:
        self.devices = devices
        self.closed = False

    def read_i2c_block_data(self, addr, reg, n):
        if addr not in self.devices:
            raise OSError(121, "Remote I/O error")
        return self.devices[addr].read(reg, n)

    def write_i2c_block_data(self, addr, reg, data):
        if addr not in self.devices:
            raise OSError(121, "Remote I/O error")
        self.devices[addr].write(reg, data)

    def close(self):
        self.closed = True


# HTTP devices -----------------------------------------------------------------

def _digest_ok(header, method, password, realm="shelly", user="admin"):
    if not header or not header.startswith("Digest "):
        return False
    f = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', header)}
    algo = f.get("algorithm", "MD5").upper()
    h = hashlib.sha256 if algo == "SHA-256" else hashlib.md5
    H = lambda s: h(s.encode()).hexdigest()  # noqa: E731
    ha1 = H(f"{f['username']}:{realm}:{password}")
    ha2 = H(f"{method}:{f['uri']}")
    want = H(f"{ha1}:{f['nonce']}:{f['nc']}:{f['cnonce']}:auth:{ha2}")
    return f.get("response") == want and f["username"] == user


class FakeDevices:
    """One HTTP server that answers as a Shelly Gen1 and Gen2, Tasmota, ESPHome, IoTaWatt and Home Assistant."""

    def __init__(self) -> None:
        self.password = ""          # Basic for Gen1 and ESPHome, digest for Gen2 and IoTaWatt
        self.ha_token = "ha-secret"
        self.ha_states = {"sensor.plug_power": {"state": "1.25", "attributes": {"unit_of_measurement": "kW"}},
                          "sensor.plug_energy": {"state": "unavailable", "attributes": {}},
                          "sensor.bat_soc": {"state": "88", "attributes": {"unit_of_measurement": "%"}}}
        self.ha_methods = []
        self.paths = []
        self.sent = []              # every request with a secret in it: the header, or Tasmota's address
        self.redirect_to = ""       # send every request on to there
        self.kind = ""              # what it is when asked: gen1, gen2, tasmota, esphome, iotawatt, ha
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, data=None, headers=None):
                body = json.dumps(data).encode() if data is not None else b""
                self.send_response(code)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def basic_ok(self):
                if not outer.password:
                    return True
                want = "Basic " + base64.b64encode(f"admin:{outer.password}".encode()).decode()
                return self.headers.get("Authorization") == want

            def digest_gate(self, realm, algo):
                if not outer.password:
                    return True
                if _digest_ok(self.headers.get("Authorization"), "GET", outer.password, realm):
                    return True
                self.send(401, {"error": "auth"}, {"WWW-Authenticate":
                                                   f'Digest qop="auth", realm="{realm}", nonce="abc123", algorithm={algo}'})
                return False

            def about(self, p):
                """The addresses that say what a device is. True when this one has answered."""
                kind = outer.kind
                if p == "/shelly" and kind == "gen1":
                    self.send(200, {"type": "SHPLG-S", "mac": "AABBCC", "auth": bool(outer.password), "num_meters": 1})
                elif p == "/shelly" and kind == "gen2":
                    self.send(200, {"name": None, "gen": 2, "app": "Plus1PM", "auth_en": bool(outer.password)})
                elif p == "/rpc/Shelly.GetStatus" and kind == "gen2":
                    self.send(200, {"switch:0": {"apower": 12.5}, "switch:1": {"apower": 0}, "wifi": {}})
                elif p == "/events" and kind == "esphome":
                    body = (b'event: ping\ndata: {"title":"Bench Plug"}\n\n'
                            b'event: state\ndata: {"id":"sensor-plug_watts","name":"Plug Watts","state":"60.5 W","value":60.5}\n\n'
                            b'event: state\ndata: {"id":"sensor-plug_volts","name":"Plug Volts","state":"119.9 V","value":119.9}\n\n'
                            b'event: state\ndata: {"id":"switch-relay","state":"ON","value":true}\n\n')
                    self.send_response(200)
                    self.send_header("content-type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(body)
                elif p == "/manifest.json" and kind == "ha":
                    self.send(200, {"name": "Home Assistant"})
                elif p == "/api/states" and kind == "ha":
                    if self.headers.get("Authorization") != f"Bearer {outer.ha_token}":
                        self.send(401, {})
                    else:
                        self.send(200, [{"entity_id": k, **v} for k, v in outer.ha_states.items()])
                elif kind != "tasmota" and p.startswith("/cm") or kind != "iotawatt" and p.startswith("/status?") or kind != "gen1" and p == "/status":
                    self.send(404, {})
                else:
                    return False
                return True

            def do_POST(self):
                outer.ha_methods.append(("POST", self.path))
                self.send(405, {"message": "read only test"})

            def do_GET(self):
                outer.paths.append(self.path)
                p = self.path
                if self.headers.get("Authorization") or "password=" in p:
                    outer.sent.append(self.headers.get("Authorization") or p)
                if outer.redirect_to:
                    return self.send(302, {}, {"Location": outer.redirect_to + p})
                if outer.kind and self.about(p):
                    return
                if p == "/status":
                    if not self.basic_ok():
                        return self.send(401, {})
                    return self.send(200, {"meters": [{"power": 42.5, "total": 6000, "is_valid": True}],
                                           "relays": [{"ison": True, "overpower": False}], "temperature": 40.1,
                                           "overtemperature": False})
                if p.startswith("/rpc/Switch.GetStatus"):
                    if not self.digest_gate("shelly", "SHA-256"):
                        return
                    return self.send(200, {"id": 0, "output": True, "apower": 230.4, "voltage": 121.3, "current": 1.9,
                                           "freq": 60.0, "pf": 0.98, "aenergy": {"total": 1234.5},
                                           "temperature": {"tC": 45.2}, "errors": ["overtemp"]})
                if p.startswith("/cm?cmnd=Status%208"):
                    if outer.password and not p.endswith("password=" + outer.password):
                        return self.send(200, {"WARNING": "Need user=<username>&password=<password>"})
                    return self.send(200, {"StatusSNS": {"ENERGY": {"Total": 3.21, "Power": 15, "Voltage": 120,
                                                                     "Current": 0.13, "Factor": 0.9}}})
                if p.startswith("/sensor/"):
                    if not self.basic_ok():
                        return self.send(401, {})
                    name = p[len("/sensor/"):]
                    values = {"Power": (60.5, "60.5 W"), "Voltage": (119.9, "119.9 V"), "Energy": (1.5, "1.5 kWh")}
                    if name not in values:
                        return self.send(404, {})
                    v, st = values[name]
                    return self.send(200, {"id": f"sensor-{name.lower()}", "value": v, "state": st})
                if p.startswith("/status?inputs"):
                    if not self.digest_gate("iotawatt", "MD5"):
                        return
                    return self.send(200, {"inputs": [{"channel": 0, "Vrms": 121.1, "Hz": 59.98},
                                                      {"channel": 1, "Watts": " 512.3", "Pf": 0.97}],
                                           "outputs": [{"name": "Heat_Pump", "units": "Watts", "value": 1500.2}]})
                if p.startswith("/query?select=[time.iso,Main.watts]"):
                    if not self.digest_gate("iotawatt", "MD5"):
                        return
                    return self.send(200, [["2026-12-17T10:00:00", 700.0], ["2026-12-17T10:00:05", 710.5]])
                if p.startswith("/api/states/"):
                    if self.headers.get("Authorization") != f"Bearer {outer.ha_token}":
                        return self.send(401, {"message": "Unauthorized"})
                    entity = p[len("/api/states/"):]
                    if entity not in outer.ha_states:
                        return self.send(404, {"message": "Entity not found."})
                    return self.send(200, {"entity_id": entity, **outer.ha_states[entity]})
                if p == "/redirect":
                    return self.send(302, {}, {"Location": "http://example.com/"})
                self.send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def devices():
    d = FakeDevices()
    yield d
    d.server.shutdown()


# Kasa and NUT ---------------------------------------------------------------------

def _kasa_enc(text):
    key, out = 171, bytearray()
    for b in text.encode():
        key ^= b
        out.append(key)
    return len(out).to_bytes(4, "big") + bytes(out)


def _kasa_dec(data):
    key, out = 171, bytearray()
    for b in data:
        out.append(key ^ b)
        key = b
    return out.decode()


class FakeKasa:
    def __init__(self, new_style=True) -> None:
        self.requests = []
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                head = self.request.recv(4)
                n = int.from_bytes(head, "big")
                body = b""
                while len(body) < n:
                    body += self.request.recv(n - len(body))
                outer.requests.append(json.loads(_kasa_dec(body)))
                rt = ({"voltage_mv": 120500, "current_ma": 830, "power_mw": 98700, "total_wh": 4321, "err_code": 0}
                      if new_style else {"voltage": 120.5, "current": 0.83, "power": 98.7, "total": 4.321, "err_code": 0})
                reply = {"system": {"get_sysinfo": {"alias": "Bench plug", "model": "KP115(US)", "relay_state": 1}},
                         "emeter": {"get_realtime": rt}}
                self.request.sendall(_kasa_enc(json.dumps(reply)))

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def kasa():
    k = FakeKasa()
    yield k
    k.server.shutdown()


NUT_VARS = {"battery.charge": "97", "battery.voltage": "27.3", "battery.runtime": "900", "input.voltage": "121.0",
            "ups.load": "23", "ups.realpower": "180", "ups.status": "OB DISCHRG LB", "device.model": "Smart-UPS 1500"}


class FakeNut:
    def __init__(self) -> None:
        outer = self
        self.vars = dict(NUT_VARS)

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    line = raw.decode().strip()
                    if line == "LIST UPS":
                        self.wfile.write(b'BEGIN LIST UPS\nUPS rack "Test UPS"\nEND LIST UPS\n')
                    elif line.startswith("LIST VAR "):
                        name = line.split()[2]
                        if name != "rack":
                            self.wfile.write(b"ERR UNKNOWN-UPS\n")
                            continue
                        body = "".join(f'VAR rack {k} "{v}"\n' for k, v in outer.vars.items())
                        self.wfile.write(f"BEGIN LIST VAR rack\n{body}END LIST VAR rack\n".encode())
                    elif line == "LOGOUT":
                        self.wfile.write(b"OK Goodbye\n")
                        return

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def nut():
    n = FakeNut()
    yield n
    n.server.shutdown()


# MQTT -------------------------------------------------------------------------

def _remaining(n):
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


class FakeBroker:
    """Just enough MQTT 3.1.1 for paho: CONNACK, SUBACK, then the retained message of each subscribed topic."""

    def __init__(self, retained) -> None:
        self.retained = retained
        self.subscribed = []
        self.published = []
        self.connects = []          # each CONNECT packet, where a password would be
        self.password = ""
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def read_packet(self):
                head = self.request.recv(1)
                if not head:
                    return None, b""
                mult, length = 1, 0
                while True:
                    b = self.request.recv(1)[0]
                    length += (b & 0x7F) * mult
                    mult *= 128
                    if not b & 0x80:
                        break
                body = b""
                while len(body) < length:
                    body += self.request.recv(length - len(body))
                return head[0], body

            def handle(self):
                while True:
                    kind, body = self.read_packet()
                    if kind is None:
                        return
                    t = kind >> 4
                    if t == 1:
                        outer.connects.append(body)
                        good = outer.password.encode() in body
                        self.request.sendall(b"\x20\x02\x00" + (b"\x00" if good else b"\x05"))
                        if not good:
                            return
                    elif t == 8:
                        pid = body[:2]
                        i, topics = 2, []
                        while i < len(body):
                            n = int.from_bytes(body[i:i + 2], "big")
                            topics.append(body[i + 2:i + 2 + n].decode())
                            i += 2 + n + 1
                        outer.subscribed += topics
                        self.request.sendall(bytes([0x90]) + _remaining(2 + len(topics)) + pid + b"\x00" * len(topics))
                        for topic in topics:
                            if topic in outer.retained:
                                tb = topic.encode()
                                payload = outer.retained[topic].encode()
                                var = len(tb).to_bytes(2, "big") + tb + payload
                                self.request.sendall(bytes([0x31]) + _remaining(len(var)) + var)
                    elif t == 3:
                        outer.published.append(body)
                    elif t == 12:
                        self.request.sendall(b"\xd0\x00")
                    elif t == 14:
                        return

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def broker():
    b = FakeBroker({"tele/plug/SENSOR": json.dumps({"ENERGY": {"Power": 75.5, "Voltage": 120}}),
                    "bench/volts": "13.2"})
    yield b
    b.server.shutdown()


# SCPI supplies ------------------------------------------------------------------

class FakeScpi:
    """A Korad KA3005P (no line endings, quiet-line replies) or an Owon SPE (newlines) on TCP."""

    def __init__(self, model="korad") -> None:
        self.model = model
        self.vset, self.iset, self.on = 5.0, 1.0, False
        self.commands = []
        self.ignore_vset = False
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                buf = b""
                self.request.settimeout(0.05)
                while True:
                    try:
                        chunk = self.request.recv(256)
                        if not chunk:
                            return
                        buf += chunk
                    except (TimeoutError, socket.timeout):
                        pass
                    if outer.model == "owon":
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            self.answer(line.decode().strip())
                    elif buf:
                        # Korad: commands have no ending; the fake splits on known command shapes.
                        for cmd in re.findall(rb"\*IDN\?|STATUS\?|[VI]SET1\?|[VI]OUT1\?|[VI]SET1:[0-9.]+|OUT[01]", buf):
                            self.answer(cmd.decode())
                        buf = b""

            def answer(self, cmd):
                outer.commands.append(cmd)
                o = outer
                reply = None
                if o.model == "korad":
                    if cmd == "*IDN?":
                        reply = "KORAD KA3005P V5.8 SN:00000000"
                    elif cmd == "VSET1?":
                        reply = f"{o.vset:05.2f}"
                    elif cmd == "ISET1?":
                        reply = f"{o.iset:.3f}"
                    elif cmd == "VOUT1?":
                        reply = f"{o.vset if o.on else 0:05.2f}"
                    elif cmd == "IOUT1?":
                        reply = f"{0.25 if o.on else 0:.3f}"
                    elif cmd == "STATUS?":
                        self.request.sendall(bytes([(0x40 if o.on else 0) | 0x01]))
                    elif cmd.startswith("VSET1:"):
                        if not o.ignore_vset:
                            o.vset = float(cmd[6:])
                    elif cmd.startswith("ISET1:"):
                        o.iset = float(cmd[6:])
                    elif cmd in ("OUT1", "OUT0"):
                        o.on = cmd == "OUT1"
                    if reply is not None:
                        self.request.sendall(reply.encode())
                else:
                    if cmd == "*IDN?":
                        reply = "OWON,SPE3103,0000,FV:V1.0"
                    elif cmd == "MEAS:VOLT?":
                        reply = f"{o.vset if o.on else 0:.3f}"
                    elif cmd == "MEAS:CURR?":
                        reply = f"{0.5 if o.on else 0:.3f}"
                    elif cmd == "VOLT?":
                        reply = f"{o.vset:.3f}"
                    elif cmd == "CURR?":
                        reply = f"{o.iset:.3f}"
                    elif cmd == "OUTP?":
                        reply = "ON" if o.on else "OFF"
                    elif cmd.startswith("VOLT "):
                        o.vset = float(cmd[5:])
                    elif cmd.startswith("CURR "):
                        o.iset = float(cmd[5:])
                    elif cmd.startswith("OUTP "):
                        o.on = cmd[5:] == "ON"
                    if reply is not None:
                        self.request.sendall((reply + "\n").encode())

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def korad():
    s = FakeScpi("korad")
    yield s
    s.server.shutdown()


@pytest.fixture
def owon():
    s = FakeScpi("owon")
    yield s
    s.server.shutdown()


# Modbus TCP: a SunSpec 103 inverter, a Riden RD6006 and a PZEM-004T --------------------

def _s16(v):
    return v & 0xFFFF


def _f32(v):
    raw = struct.unpack(">I", struct.pack(">f", v))[0]
    return [raw >> 16, raw & 0xFFFF]


def _string(text, regs):
    raw = text.encode().ljust(regs * 2, b"\x00")
    return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, regs * 2, 2)]


def sunspec_registers(base=40000, float_model=False, mppt=True):
    """A SunSpec chain at base: SunS, model 1, model 103 (or 113), model 160, end."""
    regs = {}
    out = [0x5375, 0x6E53]
    common = (_string("Example Solar", 16) + _string("EX-5000", 16) + _string("", 8) + _string("1.2.3", 8)
              + _string("SN0042", 16) + [1, 0x8000])
    out += [1, len(common)] + common
    if not float_model:
        b = [0] * 50
        b[0], b[4] = 2153, _s16(-2)              # 21.53 A
        b[8], b[11] = 2401, _s16(-1)             # 240.1 V
        b[12], b[13] = 5120, 0                   # 5120 W
        b[14], b[15] = 6001, _s16(-2)            # 60.01 Hz
        b[20], b[21] = _s16(-985), _s16(-1)      # -98.5 percent
        b[22], b[23], b[24] = 123456 >> 16, 123456 & 0xFFFF, 0   # 123456 Wh
        b[25], b[26] = 0xFFFF, 0                 # DC current not implemented
        b[27], b[28] = 3805, _s16(-1)            # 380.5 V
        b[29], b[30] = 5300, 0                   # 5300 W
        b[31], b[35] = 452, _s16(-1)             # 45.2 C
        b[36] = 4                                # MPPT
        b[38], b[39] = 0, (1 << 7) | (1 << 1)    # over temperature, DC over voltage
        out += [103, 50] + b
    else:
        b = [0] * 60
        for off, v in ((0, 21.53), (14, 240.1), (20, 5120.0), (22, 60.01), (28, 98.5), (30, 123456.0),
                       (32, 13.9), (34, 380.5), (36, 5300.0), (38, 45.2)):
            b[off:off + 2] = _f32(v)
        b[46] = 4
        b[48], b[49] = 0, 0
        out += [113, 60] + b
    if mppt:
        block = [_s16(-2), _s16(-1), 0, 0, 0, 0, 2, 0]
        for i, (a, v, w) in enumerate(((812, 3801, 3090), (650, 3795, 2470))):
            m = [i + 1] + _string(f"PV{i + 1}", 8) + [a, v, w, 0, 0, 0, 0, 0, 4, 0, 0]
            block += m
        out += [160, len(block)] + block
    out += [0xFFFF, 0]
    for i, v in enumerate(out):
        regs[base + i] = v
    return regs


class ModbusServer:
    """A pymodbus TCP server on its own loop, with one simulated device per unit id."""

    def __init__(self) -> None:
        from pymodbus.server import ModbusTcpServer
        from pymodbus.simulator import DataType, SimData, SimDevice

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        self.holding = {}
        self.writes = []

        def table(values: dict):
            regs = [0] * 65536
            for a, v in values.items():
                regs[a] = v
            return regs

        def dev(unit, holding=None, inputs=None, action=None):
            bits = [SimData(0, count=16, values=False, datatype=DataType.BITS)]
            # A list of values is one block: count repeats the whole list, so it stays 1.
            h = [SimData(0, count=1, values=table(holding or {}), datatype=DataType.REGISTERS)]
            i = [SimData(0, count=1, values=table(inputs or {}), datatype=DataType.REGISTERS)]
            return SimDevice(id=unit, simdata=(bits, bits, h, i), action=action)

        riden = {0: 60062, 1: 0, 2: 1234, 3: 128, 5: 28, 8: 500, 9: 1000, 10: 0, 11: 0, 12: 0, 13: 0, 14: 2400,
                 16: 0, 17: 0, 18: 0}
        pzem = {0: 1203, 1: 4567, 2: 0, 3: 5480, 4: 0, 5: 0x2345, 6: 1, 7: 600, 8: 95, 9: 0}
        outer = self

        async def riden_action(fc, start, addr, count, regs, set_values):
            if set_values is not None:
                outer.writes.append((addr, list(set_values)))
            return None

        devices = [dev(1, holding=sunspec_registers()), dev(2, holding=riden, action=riden_action),
                   dev(3, inputs=pzem), dev(4, holding=sunspec_registers(base=0, float_model=True, mppt=False)),
                   dev(5, holding={0: 60182})]
        self.loop = asyncio.new_event_loop()
        self.server = None

        async def serve():
            # pymodbus builds its transport on the running loop, so the server is made inside it.
            self.server = ModbusTcpServer(devices, address=("127.0.0.1", self.port))
            await self.server.serve_forever()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.create_task(serve())
            self.loop.run_forever()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)

    def stop(self):
        async def down():
            await self.server.shutdown()
        try:
            asyncio.run_coroutine_threadsafe(down(), self.loop).result(5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)


@pytest.fixture(scope="module")
def modbus_server():
    m = ModbusServer()
    yield m
    m.stop()
