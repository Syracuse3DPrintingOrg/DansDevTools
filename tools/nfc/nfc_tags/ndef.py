"""NDEF: what is on a tag, in words, and the bytes of what somebody wants on one.

The format is the NFC Forum's NDEF 1.0 with its URI, Text and Smart Poster record types. The Wi-Fi record is the Wi-Fi
Alliance's Simple Configuration token, laid out here the way Android's own reader takes it apart
(NfcWifiProtectedSetup.java), and an app's record is Android's (android.com:pkg). Home Assistant's address for a tag is
the one its phone apps write (https://www.home-assistant.io/tag/ and an id).

What is read came off a stranger's sticker: every length is checked against what is left, and text is only ever text.
"""

from __future__ import annotations

import re
import urllib.parse

MOST_RECORDS = 40
# URI record type definition 1.0, table 3.
PREFIXES = ("", "http://www.", "https://www.", "http://", "https://", "tel:", "mailto:", "ftp://anonymous:anonymous@",
            "ftp://ftp.", "ftps://", "sftp://", "smb://", "nfs://", "ftp://", "dav://", "news:", "telnet://", "imap:",
            "rtsp://", "urn:", "pop:", "sip:", "sips:", "tftp:", "btspp://", "btl2cap://", "btgoep://", "tcpobex://",
            "irdaobex://", "file://", "urn:epc:id:", "urn:epc:tag:", "urn:epc:pat:", "urn:epc:raw:", "urn:epc:", "urn:nfc:")
EMPTY, WELL_KNOWN, MEDIA, ABSOLUTE, EXTERNAL, UNKNOWN, UNCHANGED = range(7)
WIFI, HA_TAG = "application/vnd.wfa.wsc", "https://www.home-assistant.io/tag/"
HA_ADDRESS = re.compile(r"^(?:https?://(?:www\.)?home-assistant\.io/tag/|homeassistant://tag/)([^/?#]{1,120})")


class NdefError(ValueError):
    """A sentence for the screen."""


# ---------- Records ----------

def encode(records: list[tuple[int, bytes, bytes]]) -> bytes:
    """A message of (name format, type, payload) records."""
    out = bytearray()
    for i, (tnf, kind, payload) in enumerate(records):
        short = len(payload) < 256
        out.append((0x80 if i == 0 else 0) | (0x40 if i == len(records) - 1 else 0) | (0x10 if short else 0) | tnf)
        out.append(len(kind))
        out += bytes([len(payload)]) if short else len(payload).to_bytes(4, "big")
        out += kind + payload
    return bytes(out)


def decode(data: bytes, depth: int = 0) -> list[tuple[int, bytes, bytes]]:
    out, at, last, chunk = [], 0, False, None
    while at < len(data) and not last:
        if len(out) >= MOST_RECORDS:
            raise NdefError("There are more records on this tag than make sense.")
        head = data[at]
        tnf, last = head & 7, bool(head & 0x40)
        size = 1 if head & 0x10 else 4
        if at + 2 + size > len(data):
            raise NdefError("A record on this tag is cut off.")
        type_n = data[at + 1]
        n = int.from_bytes(data[at + 2:at + 2 + size], "big")
        at += 2 + size
        id_n = 0
        if head & 0x08:
            if at >= len(data):
                raise NdefError("A record on this tag is cut off.")
            id_n = data[at]
            at += 1
        if at + type_n + id_n + n > len(data):
            raise NdefError("A record on this tag is cut off.")
        kind = data[at:at + type_n]
        payload = data[at + type_n + id_n:at + type_n + id_n + n]
        at += type_n + id_n + n
        if chunk is not None:                       # the middle or the end of a record sent in pieces
            if tnf != UNCHANGED:
                raise NdefError("A record on this tag is cut off.")
            chunk[2] += payload
            if not head & 0x20:
                out.append((chunk[0], chunk[1], bytes(chunk[2])))
                chunk = None
        elif head & 0x20:
            chunk = [tnf, kind, bytearray(payload)]
        else:
            out.append((tnf, kind, payload))
    if chunk is not None:
        raise NdefError("A record on this tag is cut off.")
    return out


# ---------- In words ----------

def clean(text: str, most: int = 600) -> str:
    """Text for the screen: no control characters and nothing that turns the line around."""
    keep = "".join(c for c in text if c in "\n\t" or (c.isprintable() and not 0x202A <= ord(c) <= 0x202E and not 0x2066 <= ord(c) <= 0x2069))
    return keep[:most] + ("..." if len(keep) > most else "")


def uri_of(payload: bytes) -> str:
    if not payload:
        return ""
    code = payload[0]
    return (PREFIXES[code] if code < len(PREFIXES) else "") + payload[1:].decode("utf-8", "replace")


def words(record: tuple[int, bytes, bytes], depth: int = 0) -> dict:
    """{"kind", "icon", "title", "text", "fields": [[name, value]], "secret"} for one record."""
    tnf, kind, payload = record
    name = kind.decode("latin-1").lower()
    if tnf == EMPTY:
        return _say("empty", "info", "Empty", "A record with nothing in it.")
    if tnf == WELL_KNOWN and kind == b"U":
        return address(uri_of(payload))
    if tnf == ABSOLUTE:
        return address(kind.decode("utf-8", "replace"))
    if tnf == WELL_KNOWN and kind == b"T" and payload:
        n = payload[0] & 0x3F
        language = payload[1:1 + n].decode("ascii", "replace")
        text = payload[1 + n:].decode("utf-16" if payload[0] & 0x80 else "utf-8", "replace")
        return _say("text", "file", "Text", clean(text), [["Language", clean(language, 20)]] if language not in ("", "en") else [])
    if tnf == WELL_KNOWN and kind == b"Sp" and depth == 0:
        inner = [words(r, 1) for r in decode(payload)]
        where = next((r for r in inner if r["kind"] not in ("text", "other", "empty")), None)
        label = next((r["text"] for r in inner if r["kind"] == "text"), "")
        if where:
            return {**where, "fields": ([["Label", label]] if label else []) + where["fields"]}
        return _say("text", "file", "Smart Poster", label or "With no address in it.")
    if tnf == EXTERNAL and name == "android.com:pkg":
        return _say("app", "phone", "Android App", clean(payload.decode("utf-8", "replace"), 200), [["What it does", "Opens this app, or its page in the store"]])
    if tnf == MEDIA:
        if name == WIFI:
            return wifi_words(payload)
        if name in ("text/vcard", "text/x-vcard"):
            return contact_words(payload)
        if name == "application/vnd.bluetooth.ep.oob":
            return bluetooth_words(payload)
        if name.startswith("text/"):
            return _say("text", "file", "Text", clean(payload.decode("utf-8", "replace")), [["Kind", clean(name, 60)]])
        return _say("other", "file", "Data for a Program", f"{len(payload)} bytes of {clean(name, 80)}")
    if tnf == EXTERNAL:
        return _say("other", "file", "Data for a Program", f"{len(payload)} bytes of {clean(name, 80)}")
    return _say("other", "file", "Unknown Data", f"{len(payload)} bytes this tool has no name for")


def _say(kind: str, icon: str, title: str, text: str, fields=None, secret: str = "") -> dict:
    return {"kind": kind, "icon": icon, "title": title, "text": text, "fields": fields or [], "secret": secret}


def address(uri: str) -> dict:
    uri = clean(uri, 2000)
    found = HA_ADDRESS.match(uri)
    if found:
        return _say("ha", "home", "Home Assistant Tag", clean(urllib.parse.unquote(found[1]), 120), [["Address", uri]])
    scheme, _, rest = uri.partition(":")
    scheme = scheme.lower()
    if scheme in ("http", "https"):
        return _say("url", "globe", "Web Address", uri)
    if scheme == "tel":
        return _say("phone", "phone", "Phone Number", rest)
    if scheme in ("mailto", "sms", "smsto"):
        to, _, query = rest.partition("?")
        extra = dict(urllib.parse.parse_qsl(query)[:6])
        fields = [[label, clean(extra[k], 300)] for k, label in (("subject", "Subject"), ("body", "Message")) if extra.get(k)]
        return _say("mail" if scheme == "mailto" else "sms", "send", "Email" if scheme == "mailto" else "Text Message", to, fields)
    if scheme == "geo":
        return _say("place", "pin", "Place", rest)
    if scheme == "wifi":
        return _say("other", "wifi", "Wi-Fi as Text", uri)
    return _say("url", "link", "Address", uri)


def _attributes(data: bytes) -> list[tuple[int, bytes]]:
    out, at = [], 0
    while at + 4 <= len(data) and len(out) < 60:
        kind, n = int.from_bytes(data[at:at + 2], "big"), int.from_bytes(data[at + 2:at + 4], "big")
        if at + 4 + n > len(data):
            break
        out.append((kind, data[at + 4:at + 4 + n]))
        at += 4 + n
    return out


AUTH = {0x0001: "Open", 0x0002: "WPA", 0x0008: "WPA with a sign-in", 0x0010: "WPA2 with a sign-in", 0x0020: "WPA2", 0x0022: "WPA or WPA2"}


def wifi_words(payload: bytes) -> dict:
    for kind, value in _attributes(payload):
        if kind == 0x100E:
            got = dict(_attributes(value))
            ssid = clean(got.get(0x1045, b"").decode("utf-8", "replace"), 64)
            key = got.get(0x1027, b"").decode("utf-8", "replace")
            security = AUTH.get(int.from_bytes(got.get(0x1003, b""), "big"), "Not said")
            return _say("wifi", "wifi", "Wi-Fi Network", ssid or "With no name", [["Security", security]], clean(key, 128))
    return _say("wifi", "wifi", "Wi-Fi Network", "Its settings are not complete.")


def contact_words(payload: bytes) -> dict:
    text = re.sub(r"\r?\n[ \t]", "", payload[:20000].decode("utf-8", "replace"))
    fields, name = [], ""
    for line in text.splitlines()[:80]:
        head, _, value = line.partition(":")
        key = head.split(";")[0].upper().rsplit(".", 1)[-1]
        value = clean(re.sub(r"\\([,;\\nN])", lambda m: "\n" if m[1] in "nN" else m[1], value), 200).strip()
        if not value:
            continue
        if key == "FN":
            name = value
        elif key == "N" and not name:
            name = " ".join(p for p in reversed(value.split(";")[:2]) if p)
        elif key in ("TEL", "EMAIL", "ORG", "TITLE", "URL", "ADR"):
            fields.append([{"TEL": "Phone", "EMAIL": "Email", "ORG": "Company", "TITLE": "Title", "URL": "Website", "ADR": "Address"}[key],
                           ", ".join(p for p in value.split(";") if p) if key in ("ADR", "ORG") else value])
    return _say("contact", "book", "Contact", name or "With no name", fields[:12])


def bluetooth_words(payload: bytes) -> dict:
    """Bluetooth's out of band data: a length, the address back to front, then named fields."""
    if len(payload) < 8:
        return _say("other", "bluetooth", "Bluetooth Device", "Its data is not complete.")
    mac, name, at = ":".join(f"{b:02X}" for b in reversed(payload[2:8])), "", 8
    while at + 1 < len(payload) and payload[at]:
        n = payload[at]
        if payload[at + 1] in (8, 9):
            name = clean(payload[at + 2:at + 1 + n].decode("utf-8", "replace"), 80)
        at += n + 1
    return _say("bluetooth", "bluetooth", "Bluetooth Device", name or mac, [["Address", mac]] if name else [])


def headline(says: list[dict]) -> str:
    """One line for a list: the first thing that is on the tag."""
    if not says:
        return ""
    first = says[0]
    return {"ha": "Home Assistant tag ", "wifi": "Wi-Fi: ", "contact": "Contact: ", "app": "App: ", "phone": "Phone: ",
            "text": "", "url": ""}.get(first["kind"], first["title"] + ": ") + first["text"].replace("\n", " ")[:160]


# ---------- What a person wants on a tag ----------

KINDS = ("url", "text", "wifi", "contact", "phone", "ha")


def _field(values: dict, key: str, most: int, need: str = "", lines: bool = False) -> str:
    v = values.get(key, "")
    if not isinstance(v, str):
        raise NdefError("That is not text.")
    v = v.strip() if key != "password" else v
    if len(v) > most:
        raise NdefError(f"That is too long: {most} characters is the most here.")
    if any(ord(c) < 32 and not (lines and c in "\n\t") for c in v.replace("\r\n", "\n")):
        raise NdefError("There is a character in it that does not belong on a tag.")
    if need and not v:
        raise NdefError(need)
    return v.replace("\r\n", "\n")


def uri_record(uri: str) -> tuple[int, bytes, bytes]:
    """The longest prefix that has a number saves the most room."""
    code = max((i for i, p in enumerate(PREFIXES) if p and uri.startswith(p)), key=lambda i: len(PREFIXES[i]), default=0)
    return WELL_KNOWN, b"U", bytes([code]) + uri[len(PREFIXES[code]):].encode()


def _tlv(kind: int, value: bytes) -> bytes:
    return kind.to_bytes(2, "big") + len(value).to_bytes(2, "big") + value


def _escape(text: str) -> str:
    return re.sub(r"([\\,;])", r"\\\1", text).replace("\n", "\\n")


def compose(kind: str, values: dict) -> bytes:
    """The message for one of KINDS, or NdefError with what is wrong with it."""
    if kind == "url":
        uri = _field(values, "url", 1500, "Type the address.")
        if re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(?=[:/?#]|$)", uri, re.I):
            uri = "https://" + uri
        if not re.match(r"^[a-z][a-z0-9+.-]{1,30}:[^\s]{1,}$", uri, re.I):
            raise NdefError("That is not an address. One looks like https://example.com/shelf/12.")
        if re.match(r"^(javascript|data|vbscript|blob):", uri, re.I):
            raise NdefError("Phones do not open that kind of address from a tag.")
        return encode([uri_record(uri)])
    if kind == "text":
        text = _field(values, "text", 850, "Type the text.", True)
        return encode([(WELL_KNOWN, b"T", b"\x02en" + text.encode())])
    if kind == "phone":
        number = re.sub(r"[\s().-]", "", _field(values, "phone", 40, "Type the number."))
        if not re.fullmatch(r"\+?[0-9*#,;]{2,30}", number):
            raise NdefError("A phone number has digits, and a + in front when it starts with a country.")
        return encode([uri_record("tel:" + number)])
    if kind == "ha":
        tag = _field(values, "tag", 100, "Type the tag's id, or have one made.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._~-]{0,99}", tag):
            raise NdefError("A tag's id has letters, digits, dashes, dots and underscores.")
        return encode([uri_record(HA_TAG + tag)])
    if kind == "wifi":
        ssid, key = _field(values, "ssid", 32, "Type the network's name."), _field(values, "password", 64)
        if len(ssid.encode()) > 32:
            raise NdefError("A network's name is at most 32 bytes. Accents and symbols take more than one.")
        if key and (len(key) < 8 or not all(32 <= ord(c) < 127 for c in key)):
            raise NdefError("A Wi-Fi password has 8 to 63 plain characters.")
        if len(key) == 64 and not re.fullmatch(r"[0-9A-Fa-f]{64}", key):
            raise NdefError("A Wi-Fi password has 8 to 63 plain characters.")
        inner = _tlv(0x1026, b"\x01") + _tlv(0x1045, ssid.encode()) + _tlv(0x1003, b"\x00\x20" if key else b"\x00\x01") \
            + _tlv(0x100F, b"\x00\x08" if key else b"\x00\x01") + _tlv(0x1027, key.encode()) + _tlv(0x1020, b"\xff" * 6)
        return encode([(MEDIA, WIFI.encode(), _tlv(0x100E, inner))])
    if kind == "contact":
        name = _field(values, "name", 80, "Type a name.")
        lines = ["BEGIN:VCARD", "VERSION:3.0", "N:" + _escape(name) + ";;;;", "FN:" + _escape(name)]
        for key, tag, most in (("phone", "TEL", 40), ("email", "EMAIL", 120), ("company", "ORG", 80), ("url", "URL", 200)):
            v = _field(values, key, most)
            if key == "email" and v and not re.fullmatch(r"[^\s@]+@[^\s@]+", v):
                raise NdefError("That is not an email address.")
            if v:
                lines.append(f"{tag}:{_escape(v)}")
        return encode([(MEDIA, b"text/vcard", "\r\n".join(lines + ["END:VCARD", ""]).encode())])
    raise NdefError("Choose what goes on the tag.")


# ---------- In a tag's memory ----------

def wrap(message: bytes, room: int | None = None) -> bytes:
    """The message in its TLV, with the end marker when there is room for one (Type 2 Tag Operation, 2.3)."""
    n = len(message)
    out = b"\x03" + (bytes([n]) if n < 255 else b"\xff" + n.to_bytes(2, "big")) + message
    return out + b"\xfe" if room is None or len(out) < room else out


def find(area: bytes) -> tuple[int, bytes | None]:
    """(where the NDEF TLV starts, the message in it). None: there is none. Raises when it is cut off."""
    at = 0
    while at < len(area):
        kind = area[at]
        if kind == 0:
            at += 1
            continue
        if kind == 0xFE or at + 1 >= len(area):
            break
        n, start = area[at + 1], at + 2
        if n == 0xFF:
            n, start = int.from_bytes(area[at + 2:at + 4], "big"), at + 4
        if kind == 3:
            if start + n > len(area):
                raise NdefError("What is on this tag is cut off.")
            return at, area[start:start + n]
        if kind not in (1, 2, 0xFD):
            break
        at = start + n
    return 0, None


def most(room: int) -> int:
    """The longest message that fits in this many bytes of memory."""
    return max(0, room - 2 if room - 2 < 255 else room - 4 if room - 4 >= 255 else 254)
