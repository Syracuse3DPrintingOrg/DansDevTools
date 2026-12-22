"""The Lookups page: DNS, a port, a certificate, who owns a name or an address, a maker, a subnet, a Wi-Fi code.

Each gives {tone, says, facts, ...}: a sentence first, then what is behind it.
Names and addresses of this network are never sent to an outside service.
"""

from __future__ import annotations

import asyncio
import datetime
import ipaddress
import socket
import ssl
import time

from . import dns, fetch, icmp, identify, oui, qr
from .speed import good_host
from .verdicts import duration, ms_text
from .wire import text

COMMON = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA", "CAA")
PUBLIC = {"1.1.1.1": "Cloudflare", "8.8.8.8": "Google", "9.9.9.9": "Quad9"}


class Wrong(ValueError):
    """Something typed that cannot be looked up, with a sentence."""


def _host(value, what: str = "Type a name such as example.com, or an address.") -> str:
    host = good_host(value)
    if not host:
        raise Wrong(what)
    return host


async def _address(host: str) -> str:
    """The address to connect to. This device itself is not offered: its other tools are not for testing from here."""
    ip = await icmp.resolve(host)
    if not ip:
        raise Wrong(f"There is no address for {host}. Check the spelling.")
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    if a.is_loopback or a.is_unspecified or a.is_multicast:
        raise Wrong("That is this device itself. Type the address of another one.")
    return ip


# DNS -----------------------------------------------------------------------------------------


def show_value(kind: str, value) -> str:
    if isinstance(value, list):
        return " ".join(str(v) for v in value)
    if not isinstance(value, dict):
        return str(value)
    if kind == "MX":
        return f"{value['host']}, priority {value['priority']}" if value["host"] else "takes no mail"
    if kind == "SRV":
        return f"{value['host']} port {value['port']}, priority {value['priority']}, weight {value['weight']}"
    if kind == "SOA":
        return f"{value['server']}, serial {value['serial']}, contact {value['mail'].replace('.', '@', 1)}"
    if kind == "CAA":
        return f"{value['tag']} {value['value']}"
    return f"{value['host'] or 'this name'}, priority {value['priority']}"


async def dns_lookup(name, kind, server, servers: list[str], device: str = "") -> dict:
    name = str(name or "").strip().rstrip(".")[:253]
    kinds = list(COMMON) if kind == "common" else [kind]
    if any(k not in dns.TYPES for k in kinds):
        raise Wrong("Pick a record type from the list.")
    try:
        ipaddress.ip_address(name)
        kinds, name = ["PTR"], dns.reverse_name(name)         # an address asks for its name
    except ValueError:
        if not name or not all(c.isalnum() or c in "._-*" for c in name):
            raise Wrong("Type a name such as example.com, or an address.") from None
    if server == "auto":
        if not servers:
            raise Wrong("This network has no DNS server set. Pick another one.")
        asked = servers[0]
    else:
        try:
            asked = str(ipaddress.ip_address(str(server).strip()))
        except ValueError:
            raise Wrong("The server is an address, such as 192.0.2.1.") from None
    got = await asyncio.gather(*(dns.ask(asked, name, dns.TYPES[k], device=device if asked in servers else "") for k in kinds),
                               return_exceptions=True)
    fine = [g for g in got if isinstance(g, dict)]
    if not fine:
        fault = next((str(g) for g in got if isinstance(g, dns.DnsError)), "The server did not answer")
        return {"tone": "bad", "says": f"{fault} ({asked}).", "records": [], "server": asked}
    records, seen = [], set()
    for g in fine:
        for r in g["answers"]:
            label = dns.NAMES.get(r["type"], str(r["type"]))
            value = show_value(label, r["value"])[:600]
            if (r["name"].lower(), label, value) not in seen and len(records) < 200:
                seen.add((r["name"].lower(), label, value))
                records.append({"type": label, "name": r["name"], "value": value, "ttl": r["ttl"]})
    ms = min(g["ms"] for g in fine)
    code = fine[0]["code"]
    took = f"{asked} answered in {ms_text(ms)}."
    here = [r["value"] for r in records if r["type"] in ("A", "AAAA")]
    if code == 3:
        return {"tone": "warn", "says": f"There is no such name as {name}. {took}", "records": [], "server": asked}
    if code:
        return {"tone": "bad", "says": f"{dns.CODES.get(code, 'The server gave an error')}. {took}", "records": records, "server": asked}
    if not records:
        what = "records of the common types" if len(kinds) > 1 else f"{kinds[0]} record"
        return {"tone": "warn", "says": f"{name} exists, and has no {what}. {took}", "records": [], "server": asked}
    if kinds == ["PTR"]:
        says = f"The address is called {records[0]['value'].rstrip('.')}. {took}"
    elif here:
        says = f"{name} is at {here[0]}" + (f" and {len(here) - 1} more" if len(here) > 1 else "") + f". {took}"
    else:
        says = f"{len(records)} record{'s' if len(records) > 1 else ''} for {name}. {took}"
    return {"tone": "ok", "says": says, "records": records, "server": asked}


# One port --------------------------------------------------------------------------------------


MOST_SCAN = 1024


async def port_scan(host, first, last) -> dict:
    """Which TCP ports of one device on a private network are open. Nothing is sent once a port opens."""
    host = _host(host)
    if any(isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= 65535 for p in (first, last)) or last < first:
        raise Wrong("Type the first and the last port, from 1 to 65535.")
    if last - first >= MOST_SCAN:
        raise Wrong(f"{MOST_SCAN} ports is the most at once.")
    ip = await _address(host)
    if not ipaddress.ip_address(ip).is_private:
        raise Wrong("Only a device on a private network is scanned.")
    gate, found, closed = asyncio.Semaphore(64), [], 0

    async def one(port: int) -> None:
        nonlocal closed
        async with gate:
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), 1.0)
                writer.close()
                found.append(port)
            except ConnectionRefusedError:
                closed += 1
            except (OSError, asyncio.TimeoutError):
                pass
    await asyncio.gather(*(one(p) for p in range(first, last + 1)))
    silent = last - first + 1 - closed - len(found)
    facts = [["Address", ip], *([str(p), identify.PORTS.get(p, ("", ""))[0] or _service(p) or "Open"] for p in sorted(found)), ["Closed", str(closed)], ["No Answer", str(silent) if silent else ""]]
    if not found and not closed:
        return {"tone": "bad", "says": f"No port of {host} answers at all. It is off, or a firewall hides it.", "facts": facts}
    return {"tone": "ok", "says": f"{len(found)} of {last - first + 1} ports are open." if found else f"None of these ports is open. {host} is there and refuses them.", "facts": facts}


async def port_test(host, port) -> dict:
    host = _host(host)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise Wrong("A port is a number from 1 to 65535.")
    ip = await _address(host)
    what = identify.PORTS.get(port, ("", ""))[0] or _service(port)
    facts = [["Address", ip], ["Port", f"{port}" + (f", {what}" if what else "")]]
    t0 = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), 5)
    except ConnectionRefusedError:
        return {"tone": "warn", "says": f"Port {port} is closed. {host} answers, but nothing listens there.", "facts": facts}
    except (OSError, asyncio.TimeoutError):
        up = await icmp.ping(ip, 3, 0.2, 1.0)
        if up["lost"] < up["sent"]:
            return {"tone": "bad", "says": f"Port {port} does not answer, though {host} answers ping. A firewall holds it back.", "facts": facts}
        return {"tone": "bad", "says": f"Port {port} does not answer, and neither does ping. {host} is off, or a firewall hides it.", "facts": facts}
    ms = (time.perf_counter() - t0) * 1000
    said = b""
    try:
        if port not in (9100, 515, 631):                # a printer would wait for the rest of a job
            said = await asyncio.wait_for(reader.read(200), 1.0)
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()
    facts.append(["Opened In", ms_text(ms)])
    if said:
        facts.append(["It Says", text(said.split(b"\n")[0], 120)])
    return {"tone": "ok", "says": f"Port {port} is open on {host}" + (f": {what}." if what else "."), "facts": facts}


def _service(port: int) -> str:
    try:
        return socket.getservbyport(port, "tcp")
    except OSError:
        return ""


# Certificates ------------------------------------------------------------------------------------


def _der(data: bytes, at: int = 0) -> tuple[int, bytes, int]:
    """(tag, content, where the next one starts) of one DER value."""
    tag, size = data[at], data[at + 1]
    at += 2
    if size & 0x80:
        n = size & 0x7F
        if not 1 <= n <= 4:
            raise ValueError("length")
        size, at = int.from_bytes(data[at:at + n], "big"), at + n
    if at + size > len(data):
        raise ValueError("ends early")
    return tag, data[at:at + size], at + size


def _parts(data: bytes, most: int = 200) -> list[tuple[int, bytes]]:
    out, at = [], 0
    while at < len(data) and len(out) < most:
        tag, body, at = _der(data, at)
        out.append((tag, body))
    return out


def _name(body: bytes) -> dict[str, str]:
    known = {b"\x55\x04\x03": "CN", b"\x55\x04\x0a": "O"}
    out: dict[str, str] = {}
    for _, group in _parts(body):
        for _, pair in _parts(group):
            fields = _parts(pair)
            if len(fields) >= 2 and fields[0][1] in known:
                out.setdefault(known[fields[0][1]], text(fields[1][1].replace(b"\0", b"") if fields[1][0] == 30 else fields[1][1], 120))
    return out


def _when(tag: int, body: bytes) -> float:
    s = body.decode("ascii")
    if tag == 0x17:
        s = ("19" if int(s[:2]) >= 50 else "20") + s
    return datetime.datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(tzinfo=datetime.timezone.utc).timestamp()


def read_certificate(der: bytes) -> dict:
    """{subject, issuer, start, end, names, serial, key} of an X.509 certificate."""
    _, cert, _ = _der(der)
    fields = _parts(_der(cert)[1])
    if fields[0][0] == 0xA0:
        fields = fields[1:]
    serial, _alg, issuer, valid, subject, key = (f[1] for f in fields[:6])
    (t1, start), (t2, end) = _parts(valid)[:2]
    names: list[str] = []
    for tag, body in fields[6:]:
        if tag != 0xA3:
            continue
        for _, extension in _parts(_der(body)[1]):
            e = _parts(extension)
            if e[0][1] == b"\x55\x1d\x11":                    # subjectAltName
                for kind, value in _parts(_der(e[-1][1])[1], 400):
                    if kind == 0x82:
                        names.append(text(value, 253))
                    elif kind == 0x87 and len(value) in (4, 16):
                        names.append(str(ipaddress.ip_address(value)))
    algorithm = _parts(_parts(key)[0][1])[0][1]
    kinds = {bytes.fromhex("2a864886f70d010101"): "RSA", bytes.fromhex("2a8648ce3d0201"): "ECDSA", bytes.fromhex("2b6570"): "Ed25519"}
    return {"subject": _name(subject), "issuer": _name(issuer), "start": _when(t1, start), "end": _when(t2, end), "names": names,
            "serial": serial.lstrip(b"\0").hex(), "key": kinds.get(algorithm, "")}


def covers(names: list[str], host: str) -> bool:
    h = host.lower().rstrip(".")
    return any(n.lower() == h or n.startswith("*.") and "." in h and h.split(".", 1)[1] == n[2:].lower() for n in names)


def certificate_says(cert: dict, host: str, trust: str, now: float) -> dict:
    """trust: "" when the system trusts it for this name, else the reason OpenSSL gives."""
    left = cert["end"] - now
    issuer = cert["issuer"].get("O") or cert["issuer"].get("CN") or "nobody known"
    if left < 0:
        return {"tone": "bad", "says": f"The certificate ran out {duration(-left)} ago. Browsers refuse it."}
    if cert["start"] > now:
        return {"tone": "bad", "says": f"The certificate is not good yet: it starts in {duration(cert['start'] - now)}. Check the clocks at both ends."}
    good = f"It is good for another {duration(left)}"
    if not covers(cert["names"] or [cert["subject"].get("CN", "")], host):
        shown = ", ".join(cert["names"][:3]) or cert["subject"].get("CN", "another name")
        return {"tone": "warn", "says": f"The certificate is for {shown}, not for {host}, so browsers warn about it. {good}."}
    if "self" in trust:
        return {"tone": "warn", "says": f"The device signed its own certificate, as most do on a home network. Browsers warn about it. {good}."}
    if trust:
        return {"tone": "warn", "says": f"The certificate comes from {issuer}, which this device does not trust, or a certificate in between is missing. {good}."}
    if left < 14 * 86400:
        return {"tone": "warn", "says": f"The certificate is good, but only for another {duration(left)}. Renew it now."}
    return {"tone": "ok", "says": f"The certificate is good for another {duration(left)}, covers {host}, and comes from {issuer}."}


def _handshake(ip: str, port: int, host: str, check: bool) -> tuple[bytes, str, str]:
    context = ssl.create_default_context() if check else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if not check:
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        context.set_ciphers("DEFAULT:@SECLEVEL=0")            # old gear is exactly what gets tested here
        context.minimum_version = ssl.TLSVersion.TLSv1
    with socket.create_connection((ip, port), 6) as raw, context.wrap_socket(raw, server_hostname=host) as s:
        return s.getpeercert(True) or b"", s.version() or "", (s.cipher() or ("",))[0]


async def certificate(host, port) -> dict:
    host = _host(host)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise Wrong("A port is a number from 1 to 65535.")
    ip = await _address(host)
    try:
        der, version, cipher = await asyncio.wait_for(asyncio.to_thread(_handshake, ip, port, host, False), 15)
        cert = read_certificate(der)
    except (ssl.SSLError, ValueError, IndexError):
        return {"tone": "bad", "says": f"Something answers on port {port}, but not with a certificate. It may be a plain web page.", "facts": []}
    except (OSError, asyncio.TimeoutError):
        return {"tone": "bad", "says": f"{host} does not answer on port {port}.", "facts": []}
    trust = ""
    try:
        await asyncio.wait_for(asyncio.to_thread(_handshake, ip, port, host, True), 15)
    except ssl.SSLCertVerificationError as err:
        trust = str(err.verify_message or "not trusted")
    except (OSError, ssl.SSLError, asyncio.TimeoutError):
        trust = "an old protocol"
    date = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t))  # noqa: E731
    old = version in ("TLSv1", "TLSv1.1", "SSLv3")
    got = certificate_says(cert, host, trust, time.time())
    if old and got["tone"] == "ok":
        got = {"tone": "warn", "says": got["says"] + " The connection itself uses an old protocol that browsers refuse."}
    return {**got, "facts": [["Good From", date(cert["start"])], ["Good Until", date(cert["end"])],
                             ["For", cert["subject"].get("CN", "")], ["Covers", ", ".join(cert["names"][:20])],
                             ["Signed By", ", ".join(dict.fromkeys(filter(None, (cert["issuer"].get("O"), cert["issuer"].get("CN")))))],
                             ["Protocol", version.replace("TLSv", "TLS ")], ["Cipher", cipher], ["Key", cert["key"]], ["Address", ip],
                             ["Serial Number", cert["serial"][:60]]]}


# Who owns it ------------------------------------------------------------------------------------------


_rdap: dict[str, tuple[float, dict]] = {}


async def whois(what, ask=None) -> dict:
    """Who a domain, a public address or an AS number is registered to, from the registries' RDAP."""
    what = str(what or "").strip().rstrip(".").lower()[:253]
    kind, private = "domain", ""
    try:
        a = ipaddress.ip_address(what)
        kind, what = "ip", str(a)
        if not a.is_global:
            private = "That is a private address. Anyone may use it on their own network, so no registry knows it."
    except ValueError:
        if what[:2] == "as" and what[2:].isascii() and what[2:].isdigit() and len(what) < 13:
            kind, what = "autnum", what[2:]
        elif not good_host(what):
            raise Wrong("Type a domain such as example.com, a public address, or an AS number such as AS64500.") from None
        elif dns.is_local_name(what):
            private = "That name belongs to a local network. No registry knows it."
    if private:
        return {"tone": "warn", "says": private, "facts": []}
    key = f"{kind}/{what}"
    if key in _rdap and time.time() - _rdap[key][0] < 3600:
        return _rdap[key][1]
    ask = ask or (lambda path: fetch.public_json(f"https://rdap.org/{path}", accept="application/rdap+json"))
    tries = [what]
    if kind == "domain":                                          # www.example.com is registered as example.com
        labels = what.split(".")
        tries = [".".join(labels[i:]) for i in range(max(0, len(labels) - 3), len(labels) - 1)]
    try:
        for name in tries:
            status, got = await ask(f"{kind}/{name}")
            if status == 200 and isinstance(got, dict):
                out = read_rdap(kind, name, got, time.time())
                if len(_rdap) > 200:
                    _rdap.clear()
                _rdap[key] = (time.time(), out)
                return out
            if status == 429:
                return {"tone": "bad", "says": "The registry asks for a pause. Try again in a minute.", "facts": []}
    except fetch.FetchError as err:
        return {"tone": "bad", "says": f"The registry could not be asked. {err}.", "facts": []}
    if kind == "domain":
        return {"tone": "warn", "says": f"Nobody has registered {tries[-1]}, or its registry does not say.", "facts": []}
    return {"tone": "warn", "says": "The registry has nothing on that.", "facts": []}


def _entity(entities, role: str) -> str:
    for e in entities if isinstance(entities, list) else []:
        if not isinstance(e, dict):
            continue
        if role in (e.get("roles") or []):
            card = e.get("vcardArray")
            rows = card[1] if isinstance(card, list) and len(card) > 1 and isinstance(card[1], list) else []
            for row in rows:
                if isinstance(row, list) and len(row) > 3 and row[0] in ("fn", "org") and isinstance(row[3], str) and row[3].strip():
                    return text(row[3].encode(), 100)
        inner = _entity(e.get("entities"), role)
        if inner:
            return inner
    return ""


def read_rdap(kind: str, name: str, got: dict, now: float) -> dict:
    dates = {}
    for e in got.get("events") if isinstance(got.get("events"), list) else []:
        if isinstance(e, dict) and isinstance(e.get("eventDate"), str):
            dates.setdefault(e.get("eventAction"), e["eventDate"][:10])
    owner = _entity(got.get("entities"), "registrant")
    if kind != "domain":
        label = text(str(got.get("name") or "").encode(), 80)
        first, last = got.get("startAddress") or got.get("startAutnum"), got.get("endAddress") or got.get("endAutnum")
        who = owner or label or "somebody the registry does not name"
        return {"tone": "ok", "says": (f"{'AS' if kind == 'autnum' else ''}{name} belongs to {who}" + (f", in {got['country'][:2].upper()}" if isinstance(got.get("country"), str) and got["country"] else "")).rstrip(".") + ".",
                "facts": [["Owner", owner], ["Network Name", label], ["Range", f"{first} to {last}" if first and first != last else ""],
                          ["Registered", dates.get("registration", "")], ["Report Abuse To", _entity(got.get("entities"), "abuse")]]}
    registrar, end = _entity(got.get("entities"), "registrar"), dates.get("expiration", "")
    left = None
    try:
        left = datetime.datetime.fromisoformat(end).replace(tzinfo=datetime.timezone.utc).timestamp() - now if end else None
    except ValueError:
        pass
    servers = [text(str(n.get("ldhName", "")).lower().encode(), 120) for n in (got.get("nameservers") or [])[:8] if isinstance(n, dict)]
    status = [text(str(s).encode(), 60) for s in (got.get("status") or [])[:8]]
    says = f"{name} is registered" + (f" to {owner}" if owner and "redacted" not in owner.lower() and "privacy" not in owner.lower() else "") + (f" through {registrar}" if registrar else "")
    tone = "ok"
    if left is not None and left < 0:
        tone, says = "bad", f"The registration of {name} ran out on {end}"
    elif left is not None:
        says += f", and paid until {end}"
        if left < 30 * 86400:
            tone, says = "warn", says + f", which is {duration(left)} away"
    return {"tone": tone, "says": says.rstrip(".") + ".", "facts": [
        ["Owner", owner], ["Registrar", registrar], ["Registered", dates.get("registration", "")], ["Paid Until", end],
        ["Changed", dates.get("last changed", "")], ["Name Servers", ", ".join(servers)], ["Status", ", ".join(status)]]}


# A MAC address --------------------------------------------------------------------------------------------


def mac(value) -> dict:
    n = oui.norm(str(value or "")[:40])
    if len(n) < 6 or len(n) > 12:
        raise Wrong("Type a MAC address such as 02:00:00:12:34:56, or at least its first six digits.")
    shown = ":".join(n[i:i + 2] for i in range(0, len(n), 2)).upper()
    if int(n[:2], 16) & 1:
        return {"tone": "ok", "says": f"{shown} is a group address: it stands for many devices, not for one.", "facts": []}
    if oui.is_private(n):
        return {"tone": "warn", "says": f"{shown} is made up by the device itself, so it does not tell the maker.",
                "facts": [["Used By", "Phones and laptops on Wi-Fi, virtual machines and containers"]]}
    maker = oui.maker(n)
    if not maker:
        return {"tone": "warn", "says": f"No maker is registered for {shown}.", "facts": []}
    return {"tone": "ok", "says": f"{shown} belongs to {maker.rstrip('.')}.", "facts": [["Note", "This is who made the network chip. The device around it may carry another name."]]}


# Subnets ------------------------------------------------------------------------------------------------------


def subnet(value, inside="") -> dict:
    raw = " ".join(str(value or "").split())[:80].replace(" /", "/").replace("/ ", "/")
    try:
        iface = ipaddress.ip_interface(raw.replace(" ", "/") if "/" not in raw else raw)
    except ValueError:
        raise Wrong("Type a network such as 192.0.2.0/24, or an address and a mask.") from None
    net = iface.network
    v4 = net.version == 4
    size = net.num_addresses
    if v4 and net.prefixlen < 31:
        first, last, room = net[1], net[-2], size - 2
    else:
        first, last, room = net[0], net[-1], size
    many = f"{room:,}" if room < 10**9 else f"about {room:.1e}".replace("e+", " x 10^")
    says = f"{net} has room for {many} device{'s' if room != 1 else ''}, from {first} to {last}."
    tone = "ok"
    if str(inside or "").strip():
        try:
            other = ipaddress.ip_address(str(inside).strip()[:60])
        except ValueError:
            raise Wrong("The address to look for does not look like one.") from None
        if other in net:
            says = f"Yes, {other} is in {net}."
        else:
            tone, says = "warn", f"No, {other} is not in {net}. A device there needs a router to reach it."
    facts = [["Network", str(net)], ["First Address", str(first)], ["Last Address", str(last)], ["Room For", many]]
    if v4:
        facts[1:1] = [["Mask", str(net.netmask)], ["Wildcard", str(net.hostmask)], ["Broadcast", str(net.broadcast_address)]]
    if iface.ip != net.network_address:
        facts.append(["The Address Typed", str(iface.ip)])
    facts.append(["Kind", "Public" if net.is_global else "Private or reserved"])
    halves = [f"/{p}: {2 ** (p - net.prefixlen)} networks of {2 ** (32 - p) - 2}" for p in range(net.prefixlen + 1, min(net.prefixlen + 4, 31))] if v4 else []
    if halves:
        facts.append(["Split Into", "; ".join(halves)])
    return {"tone": tone, "says": says, "facts": facts}


# Codes to scan ----------------------------------------------------------------------------------------------------


def code(words: str) -> str:
    """An SVG of a QR code. The densest level is the last try, for a long password."""
    for level in ("M", "L"):
        try:
            return qr.svg(words, level)
        except ValueError:
            continue
    raise Wrong("That is too long for a code.")


def wifi_code(name, password, kind, hidden) -> dict:
    name, password = str(name or ""), str(password or "")
    if not 1 <= len(name.encode()) <= 32:
        raise Wrong("A Wi-Fi name is 1 to 32 characters.")
    if kind not in ("WPA", "WEP", "nopass"):
        raise Wrong("Pick how the network is secured.")
    if kind == "WPA" and not 8 <= len(password) <= 63:
        raise Wrong("A Wi-Fi password is 8 to 63 characters.")
    if kind == "WEP" and not password:
        raise Wrong("Type the password.")
    safe = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)  # noqa: E731
    words = f"WIFI:T:{kind};S:{safe(name)};" + (f"P:{safe(password)};" if kind != "nopass" else "") + ("H:true;" if hidden else "") + ";"
    return {"tone": "ok", "says": f"Point a phone's camera at the code to join {name}.", "facts": [], "svg": code(words)}
