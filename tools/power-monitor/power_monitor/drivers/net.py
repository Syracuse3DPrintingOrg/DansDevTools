"""Sources on the LAN: Shelly, Tasmota, ESPHome and Kasa plugs, IoTaWatt, Home Assistant and NUT.

Every request is a GET (Kasa and NUT: a read command) with a 4 s timeout and
a cap on the answer's size. Redirects are not followed, so a device cannot
send the tool somewhere else. Home Assistant is read through /api/states
only: no service is ever called.

Formats, from each project's own documentation:

- Shelly Gen1: GET /status, `meters[n]` (power, total in watt-minutes) or
  `emeters[n]` (power, voltage, current, pf, total in Wh). Basic auth.
- Shelly Gen2 and later: GET /rpc/Switch.GetStatus?id=n: apower, voltage,
  current, freq, pf, aenergy.total (Wh), temperature.tC, errors. Digest auth
  (SHA-256), user admin.
- Tasmota: GET /cm?cmnd=Status%208, StatusSNS.ENERGY (Total in kWh).
- ESPHome web_server: GET /sensor/<name>, {"value", "state": "12.3 W"}. Basic auth.
- Kasa (older firmware): TCP 9999, a 4-byte length and the JSON XORed with
  the autokey starting at 171. Newer firmware (KLAP) needs the cloud login,
  which is not supported: read those plugs through Home Assistant.
- IoTaWatt: GET /status?inputs&outputs, and /query?select=[time.iso,X.watts]
  for named inputs and outputs. Digest auth when a password is set.
- NUT: LIST VAR over upsd's text protocol on 3493.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..units import Reading

TIMEOUT = 4.0
LIMIT = 256 * 1024


class SourceError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _digest(method: str, uri: str, user: str, password: str, challenge: str) -> str:
    """An Authorization header answering an HTTP digest challenge (MD5 or SHA-256, qop auth)."""
    fields = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', challenge)}
    algo = fields.get("algorithm", "MD5").upper()
    h = {"MD5": hashlib.md5, "SHA-256": hashlib.sha256}.get(algo)
    if h is None:
        raise SourceError(f"The device asks for {algo} digest authentication, which is not supported")

    def H(text: str) -> str:
        return h(text.encode()).hexdigest()

    realm, nonce = fields.get("realm", ""), fields.get("nonce", "")
    cnonce = os.urandom(8).hex()
    ha1, ha2 = H(f"{user}:{realm}:{password}"), H(f"{method}:{uri}")
    if "auth" in fields.get("qop", ""):
        resp = H(f"{ha1}:{nonce}:00000001:{cnonce}:auth:{ha2}")
        extra = f', qop=auth, nc=00000001, cnonce="{cnonce}"'
    else:
        resp = H(f"{ha1}:{nonce}:{ha2}")
        extra = ""
    opaque = f', opaque="{fields["opaque"]}"' if "opaque" in fields else ""
    return (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", '
            f'algorithm={algo}, response="{resp}"{opaque}{extra}')


def get_json(url: str, headers: dict | None = None, user: str = "", password: str = "", digest: bool = False):
    """GET a JSON document. Basic auth when user and password are given, or digest on a 401 challenge."""
    headers = {"Accept": "application/json", **(headers or {})}
    if user and password and not digest:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    for attempt in (1, 2):
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with _OPENER.open(req, timeout=TIMEOUT) as reply:
                body = reply.read(LIMIT + 1)
            break
        except urllib.error.HTTPError as err:
            if err.code == 401 and digest and password and attempt == 1:
                challenge = err.headers.get("WWW-Authenticate", "")
                if challenge.lower().startswith("digest"):
                    parts = urllib.parse.urlsplit(url)
                    uri = parts.path + (f"?{parts.query}" if parts.query else "")
                    headers["Authorization"] = _digest("GET", uri, user or "admin", password, challenge)
                    continue
            if err.code == 401:
                raise SourceError("The device asked for a password, or refused the one set (401)") from err
            if err.code == 404:
                raise SourceError(f"Not found (404): {urllib.parse.urlsplit(url).path}") from err
            if 300 <= err.code < 400:
                raise SourceError(f"The device redirects ({err.code}); redirects are not followed") from err
            raise SourceError(f"The device answered {err.code}") from err
        except (urllib.error.URLError, OSError) as err:
            reason = getattr(err, "reason", err)
            raise SourceError(f"No answer from {urllib.parse.urlsplit(url).netloc}: {reason}") from err
    if len(body) > LIMIT:
        raise SourceError("The answer is too large")
    try:
        return json.loads(body)
    except ValueError as err:
        raise SourceError("The answer is not JSON") from err


def _url(cfg: dict, path: str) -> str:
    host = cfg["host"]
    if ":" in host:
        host = f"[{host}]"
    port = cfg.get("http_port", 80)
    return f"http://{host}{'' if port == 80 else f':{port}'}{path}"


def _num(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


class Driver:
    """read_sync, or for a source that may want a password `ask(password)`: it gets the one kept for its address."""

    blocking = True

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.ctx = ctx

    def read_sync(self) -> Reading:
        from ..channels import SECRETS, origin
        return self.ctx.vault.use(SECRETS[self.cfg["type"]], origin(self.cfg), self.ask)

    def ask(self, pw: str) -> Reading:
        raise NotImplementedError

    def close_sync(self) -> None:
        pass


class Shelly(Driver):
    def ask(self, pw: str) -> Reading:
        rd = Reading()
        n = self.cfg["index"]
        if self.cfg["gen"] == 1:
            data = get_json(_url(self.cfg, "/status"), user=self.cfg["user"], password=pw)
            em = (data.get("emeters") or [])
            meters = (data.get("meters") or [])
            if len(em) > n:
                m = em[n]
                rd.add("power", _num(m.get("power")), "W")
                rd.add("voltage", _num(m.get("voltage")), "V")
                rd.add("current", _num(m.get("current")), "A")
                rd.add("power-factor", _num(m.get("pf")), "")
                rd.add("energy", _num(m.get("total")), "Wh")
            elif len(meters) > n:
                m = meters[n]
                rd.add("power", _num(m.get("power")), "W")
                total = _num(m.get("total"))
                rd.add("energy", None if total is None else total / 60, "Wh")  # watt-minutes
            else:
                raise SourceError(f"The Shelly has no meter {n}")
            relays = data.get("relays") or []
            if len(relays) > n and relays[n].get("overpower"):
                rd.fault("Overpower: the relay switched off")
            if data.get("overtemperature"):
                rd.fault("Over temperature")
            if _num(data.get("temperature")) is not None:
                rd.add("temperature", _num(data.get("temperature")), "C")
        else:
            data = get_json(_url(self.cfg, f"/rpc/Switch.GetStatus?id={n}"), user="admin", password=pw, digest=True)
            rd.add("power", _num(data.get("apower")), "W")
            rd.add("voltage", _num(data.get("voltage")), "V")
            rd.add("current", _num(data.get("current")), "A")
            if "freq" in data:
                rd.add("frequency", _num(data.get("freq")), "Hz")
            if "pf" in data:
                rd.add("power-factor", _num(data.get("pf")), "")
            rd.add("energy", _num((data.get("aenergy") or {}).get("total")), "Wh")
            temp = (data.get("temperature") or {}).get("tC")
            if _num(temp) is not None:
                rd.add("temperature", _num(temp), "C")
            if "output" in data:
                rd.add("state", int(bool(data["output"])), "", "state", "On" if data["output"] else "Off")
            names = {"overpower": "Overpower", "overtemp": "Over temperature", "overvoltage": "Over voltage",
                     "undervoltage": "Under voltage", "overcurrent": "Over current"}
            for e in (data.get("errors") or [])[:10]:
                rd.fault(names.get(str(e), str(e)[:60]))
        return rd


class Tasmota(Driver):
    def ask(self, pw: str) -> Reading:
        query = "cmnd=Status%208"
        if pw:
            query += "&" + urllib.parse.urlencode({"user": self.cfg["user"], "password": pw})
        data = get_json(_url(self.cfg, f"/cm?{query}"))
        if isinstance(data, dict) and data.get("WARNING"):
            raise SourceError(f"Tasmota: {str(data['WARNING'])[:80]}")
        energy = ((data or {}).get("StatusSNS") or {}).get("ENERGY")
        if not isinstance(energy, dict):
            raise SourceError("This Tasmota device reports no ENERGY readings")

        def first(v):
            return v[0] if isinstance(v, list) and v else v

        rd = Reading()
        for name, key, unit in (("Power", "power", "W"), ("Voltage", "voltage", "V"), ("Current", "current", "A"),
                                ("Factor", "power-factor", ""), ("ApparentPower", "apparent-power", "VA"),
                                ("ReactivePower", "reactive-power", "var"), ("Total", "energy", "kWh"),
                                ("Frequency", "frequency", "Hz")):
            if name in energy:
                rd.add(key, _num(first(energy[name])), unit)
        return rd


class EspHome(Driver):
    def ask(self, pw: str) -> Reading:
        rd = Reading()
        found = 0
        for key, name in self.cfg["sensors"].items():
            try:
                data = get_json(_url(self.cfg, "/sensor/" + urllib.parse.quote(name)),
                                user=self.cfg["user"] if pw else "", password=pw)
            except SourceError as err:
                if "404" in str(err):
                    continue
                raise
            found += 1
            unit = ""
            state = str(data.get("state", ""))
            if " " in state:
                unit = state.rsplit(" ", 1)[1]
            default = {"power": "W", "voltage": "V", "current": "A", "energy": "kWh"}[key]
            rd.add(key, _num(data.get("value")), unit or default)
        if not found:
            raise SourceError("None of the sensors named were found (check the names as the device shows them)")
        return rd


class IoTaWatt(Driver):
    def ask(self, pw: str) -> Reading:
        user = self.cfg["user"] or "admin"
        rd = Reading()
        status = get_json(_url(self.cfg, "/status?inputs&outputs"), user=user, password=pw, digest=True)
        inputs = (status.get("inputs") or []) if isinstance(status, dict) else []
        for item in inputs:
            if "Vrms" in item:
                rd.add("voltage", _num(item.get("Vrms")), "V")
                if "Hz" in item:
                    rd.add("frequency", _num(item.get("Hz")), "Hz")
                break
        for item in inputs:
            if "Watts" in item and isinstance(item.get("channel"), int):
                rd.add(f"input{item['channel']}-power", _num(item.get("Watts")), "W")
        for item in (status.get("outputs") or [])[:32] if isinstance(status, dict) else []:
            name = re.sub(r"[^a-z0-9]+", "-", str(item.get("name", "")).lower()).strip("-")[:40]
            if name and str(item.get("units", "")).lower() == "watts":
                rd.add(f"{name}-power", _num(item.get("value")), "W")
        if self.cfg["series"]:
            select = ",".join(["time.iso"] + [f"{n}.watts" for n in self.cfg["series"]])
            rows = get_json(_url(self.cfg, f"/query?select=[{select}]&begin=s-10s&end=s&group=auto&format=json"),
                            user=user, password=pw, digest=True)
            if isinstance(rows, list) and rows and isinstance(rows[-1], list):
                for name, value in zip(self.cfg["series"], rows[-1][1:]):
                    rd.add(f"{name.lower().replace('_', '-')}-power", _num(value), "W")
        if not rd.values:
            raise SourceError("The IoTaWatt reported no inputs or outputs")
        return rd


class HomeAssistant(Driver):
    """Read only: GET /api/states/<entity_id> with a long-lived token. Never a service call."""

    def ask(self, token: str) -> Reading:
        if not token:
            raise SourceError("No Home Assistant token on this device (secret ha-token)")
        rd = Reading()
        ok = 0
        for item in self.cfg["entities"]:
            try:
                state = get_json(f"{self.cfg['base_url']}/api/states/{item['entity_id']}",
                                 headers={"Authorization": f"Bearer {token}"})
            except SourceError as err:
                if "404" in str(err):
                    rd.fault(f"{item['entity_id']} does not exist in Home Assistant")
                    rd.add(item["key"], None)
                    continue
                raise
            unit = str((state.get("attributes") or {}).get("unit_of_measurement") or "")
            value = _num(state.get("state"))
            if value is None and str(state.get("state")).lower() in ("on", "off"):
                value = 1.0 if state["state"].lower() == "on" else 0.0
            if value is None:
                rd.fault(f"{item['entity_id']} is {str(state.get('state'))[:30]}")
            else:
                ok += 1
            rd.add(item["key"], value, unit)
        if not ok and self.cfg["entities"]:
            raise SourceError("; ".join(rd.faults) or "No entity has a value")
        return rd


# Kasa ----------------------------------------------------------------------

def kasa_encrypt(text: str) -> bytes:
    key = 171
    out = bytearray()
    for byte in text.encode():
        key ^= byte
        out.append(key)
    return len(out).to_bytes(4, "big") + bytes(out)


def kasa_decrypt(data: bytes) -> str:
    key = 171
    out = bytearray()
    for byte in data:
        out.append(key ^ byte)
        key = byte
    return out.decode("utf-8", "replace")


class Kasa(Driver):
    def read_sync(self) -> Reading:
        request = json.dumps({"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}})
        try:
            with socket.create_connection((self.cfg["host"], self.cfg["tcp_port"]), timeout=TIMEOUT) as sock:
                sock.sendall(kasa_encrypt(request))
                head = _recv(sock, 4)
                length = int.from_bytes(head, "big")
                if not 0 < length <= LIMIT:
                    raise SourceError("The plug sent an answer of an impossible length")
                body = _recv(sock, length)
        except OSError as err:
            raise SourceError(f"No answer on {self.cfg['host']}:{self.cfg['tcp_port']} ({err}). Newer Kasa firmware "
                              "does not answer the local protocol: read it through Home Assistant") from err
        try:
            data = json.loads(kasa_decrypt(body))
        except ValueError as err:
            raise SourceError("The plug's answer did not decode. It may use the newer protocol (KLAP), "
                              "which is not supported: read it through Home Assistant") from err
        rt = (data.get("emeter") or {}).get("get_realtime") or {}
        if rt.get("err_code", 0) != 0:
            raise SourceError(f"The plug has no energy meter ({str(rt.get('err_msg', rt.get('err_code')))[:60]})")
        rd = Reading()
        if "power_mw" in rt:
            rd.add("power", _num(rt.get("power_mw")), "mW")
            rd.add("voltage", _num(rt.get("voltage_mv")), "mV")
            rd.add("current", _num(rt.get("current_ma")), "mA")
            rd.add("energy", _num(rt.get("total_wh")), "Wh")
        else:
            rd.add("power", _num(rt.get("power")), "W")
            rd.add("voltage", _num(rt.get("voltage")), "V")
            rd.add("current", _num(rt.get("current")), "A")
            rd.add("energy", _num(rt.get("total")), "kWh")
        info = (data.get("system") or {}).get("get_sysinfo") or {}
        if "relay_state" in info:
            on = bool(info["relay_state"])
            rd.add("state", int(on), "", "state", "On" if on else "Off")
        for key in ("alias", "model"):
            if info.get(key):
                rd.info[key] = str(info[key])[:60]
        return rd


def _recv(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:
            raise SourceError("The connection closed in the middle of the answer")
        buf += chunk
    return buf


# NUT -----------------------------------------------------------------------

def nut_query(host: str, port: int, command: str, timeout: float = TIMEOUT) -> list[str]:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(command.encode() + b"\n")
        f = sock.makefile("r", encoding="utf-8", errors="replace")
        lines: list[str] = []
        for _ in range(600):
            line = f.readline()
            if not line:
                break
            line = line.rstrip("\r\n")
            if line.startswith("ERR "):
                raise SourceError(f"NUT: {line[4:]}")
            lines.append(line)
            if line.startswith("END LIST") or not line.startswith(("BEGIN LIST", "UPS ", "VAR ")):
                break
        try:
            sock.sendall(b"LOGOUT\n")
        except OSError:
            pass
        return lines


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return text.replace('\\"', '"').replace("\\\\", "\\").strip()


NUT_VARS = (("battery.voltage", "battery-voltage", "V"), ("battery.charge", "soc", "%"),
            ("input.voltage", "input-voltage", "V"), ("output.voltage", "output-voltage", "V"),
            ("input.frequency", "frequency", "Hz"), ("ups.load", "load", "%"),
            ("ups.realpower", "power", "W"), ("battery.runtime", "runtime", "s"),
            ("ups.temperature", "temperature", "C"), ("battery.temperature", "battery-temperature", "C"))
NUT_FLAGS = {"OB": "On battery", "LB": "Low battery", "RB": "Replace battery", "OVER": "Overload",
             "FSD": "Forced shutdown", "BYPASS": "On bypass", "OFF": "Output off", "ALARM": "Alarm"}


class Nut(Driver):
    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.ups = cfg["ups"]

    def read_sync(self) -> Reading:
        host, port = self.cfg["host"], self.cfg["tcp_port"]
        try:
            if not self.ups:
                names = [line.split(" ", 2)[1] for line in nut_query(host, port, "LIST UPS") if line.startswith("UPS ")]
                if not names:
                    raise SourceError("NUT has no UPS configured")
                self.ups = names[0]
            values: dict[str, str] = {}
            for line in nut_query(host, port, f"LIST VAR {self.ups}"):
                if line.startswith("VAR "):
                    parts = line.split(" ", 3)
                    if len(parts) == 4:
                        values[parts[2]] = _unquote(parts[3])
        except OSError as err:
            raise SourceError(f"No NUT server on {host}:{port} ({err})") from err
        rd = Reading()
        for var, key, unit in NUT_VARS:
            if var in values:
                rd.add(key, _num(values[var]), unit, "other" if key in ("load", "runtime") else "")
        status = values.get("ups.status", "")
        flags = status.split()
        rd.add("state", 0 if "OL" in flags else 1 if "OB" in flags else 2, "", "state", status)
        for flag in flags:
            if flag in NUT_FLAGS:
                rd.fault(NUT_FLAGS[flag])
        rd.info["ups"] = self.ups
        for key in ("device.model", "ups.model", "device.serial", "ups.serial"):
            if key in values:
                rd.info[key] = values[key][:60]
        return rd
