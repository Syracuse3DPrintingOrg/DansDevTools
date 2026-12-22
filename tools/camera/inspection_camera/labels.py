"""What a code on a bag or a reel says, in words.

Digi-Key and Mouser print a Data Matrix in the format of ISO/IEC 15434: a
header, then fields with a separator (character 29) between them. Each field
begins with a data identifier (ANSI MH10.8.2) such as 1P, the maker's part
number. LCSC prints a QR code of its own, {pc:C1234,pm:...}. Plain bar codes on
reels often carry one such field each.
"""

from __future__ import annotations

import re
import time

HEADER = re.compile(r"^\[\)>\x1e?(\d\d)\x1d?")
IDENT = re.compile(r"^(\d{0,3}[A-Z])(.*)$", re.S)
# Data identifiers, the longest first where one begins with another's letters is not needed: digits come before the letter.
FIELDS = {
    "1P": ("mpn", "Part Number"), "P": ("sku", "Seller's Number"), "30P": ("sku", "Seller's Number"), "Q": ("qty", "Quantity"),
    "9D": ("date", "Date Code"), "10D": ("date", "Date Code"), "1T": ("lot", "Lot"), "K": ("po", "Your Order"), "1K": ("order", "Order"),
    "10K": ("invoice", "Invoice"), "11K": ("packing", "Packing List"), "14K": ("line", "Order Line"), "4L": ("origin", "Made In"),
    "1V": ("maker", "Maker"), "V": ("maker", "Maker"), "S": ("serial", "Serial Number"), "6D": ("made", "Date"),
}
SILENT = {"11Z", "12Z", "13Z", "20Z"}          # Digi-Key's own numbers for picking, and filler
ORDER = ["mpn", "qty", "maker", "date", "lot", "order", "po", "sku", "origin", "invoice", "line", "packing", "serial", "made"]
LCSC = {"pm": ("mpn", "Part Number"), "qty": ("qty", "Quantity"), "pc": ("sku", "LCSC Number"), "on": ("order", "Order"), "pbn": ("packing", "Packing List")}
GS1 = {"01": ("gtin", "Item Number (GTIN)"), "10": ("lot", "Lot"), "11": ("made", "Made"), "13": ("packed", "Packed"), "15": ("best", "Best Before"), "17": ("expires", "Expires"),
       "21": ("serial", "Serial Number"), "30": ("qty", "Quantity"), "37": ("qty", "Quantity"), "240": ("mpn", "Part Number"), "241": ("sku", "Customer's Number"), "00": ("sscc", "Shipment (SSCC)")}
COUNTRIES = {"AT": "Austria", "BE": "Belgium", "CH": "Switzerland", "CN": "China", "CR": "Costa Rica", "CZ": "Czechia", "DE": "Germany", "ES": "Spain", "FR": "France", "GB": "United Kingdom",
             "HK": "Hong Kong", "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel", "IN": "India", "IT": "Italy", "JP": "Japan", "KR": "South Korea", "MA": "Morocco",
             "MT": "Malta", "MX": "Mexico", "MY": "Malaysia", "NL": "Netherlands", "PH": "Philippines", "PL": "Poland", "PT": "Portugal", "RO": "Romania", "SG": "Singapore", "SK": "Slovakia",
             "SV": "El Salvador", "TH": "Thailand", "TR": "Turkey", "TW": "Taiwan", "US": "United States", "VN": "Vietnam"}


def week(code: str, year: int | None = None) -> str:
    """2145 is week 45 of 2021. Anything that cannot be a year and a week is left as it stands."""
    if not re.fullmatch(r"[0-9]{4}", code):
        return ""
    year = year or time.gmtime().tm_year
    y, w = 2000 + int(code[:2]), int(code[2:])
    return f"week {w} of {y}" if 1 <= w <= 53 and y <= year + 1 else ""


def shown(text: str) -> str:
    """Control characters as something a person can see."""
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: {"\x1d": " | ", "\x1e": " ", "\x04": "", "\n": " ", "\r": " ", "\t": " "}.get(m[0], ""), text).strip()


def field(ident: str, name: str, value: str) -> dict:
    out = {"id": ident, "label": name, "value": shown(value)[:200]}
    if ident == "date":
        out["says"] = week(value)
    elif ident == "origin":
        out["says"] = COUNTRIES.get(value.upper()[:2], "") if len(value) == 2 else ""
    return out


def _sorted(fields: list[dict]) -> list[dict]:
    seen, out = set(), []
    for f in sorted(fields, key=lambda f: ORDER.index(f["id"]) if f["id"] in ORDER else len(ORDER)):
        if f["value"] and (f["id"], f["value"]) not in seen:
            seen.add((f["id"], f["value"]))
            out.append(f)
    return out


def envelope(text: str) -> dict | None:
    """A distributor's label in the ISO/IEC 15434 format, with or without the separators some printers leave out."""
    m = HEADER.match(text)
    if not m or m[1] != "06":
        return None
    ids, fields = set(), []
    for part in re.split(r"[\x1d\x1e\x04]", text[m.end():])[:60]:
        got = IDENT.match(part)
        if not got:
            continue
        ids.add(got[1])
        if got[1] in FIELDS and got[2]:
            fields.append(field(*FIELDS[got[1]], got[2]))
    if not fields:
        return None
    seller = "Digi-Key" if ids & {"13Z", "20Z", "30P"} else "Mouser" if {"14K", "1V"} <= ids else ""
    # Digi-Key's P is its own number when there is no 30P, and the customer's when there is.
    sku = [f for f in fields if f["id"] == "sku"]
    if len(sku) > 1 and sku[0]["value"] == sku[-1]["value"]:
        fields.remove(sku[0])
    elif len(sku) > 1:
        sku[0]["label"] = "Your Number"
    if seller and sku:
        sku[-1]["label"] = f"{seller} Number"
    return {"kind": "label", "from": seller, "fields": _sorted(fields)}


def lcsc(text: str) -> dict | None:
    if not re.match(r"^\{[a-z]{2,4}:", text) or not text.rstrip().endswith("}"):
        return None
    pairs = dict(re.findall(r"([a-z]{2,4}):([^,}]*)", text)[:30])
    if not {"pc", "pm"} & pairs.keys():
        return None
    fields = [field(*LCSC[k], v) for k, v in pairs.items() if k in LCSC and v]
    return {"kind": "label", "from": "LCSC", "fields": _sorted(fields)} if fields else None


def gs1(hri: str) -> dict | None:
    """The bracketed form of a GS1 code: (01)09501101530003(17)280131."""
    pairs = re.findall(r"\((\d{2,4})\)([^(]*)", hri)[:20]
    if not pairs or not hri.startswith("("):
        return None
    out = []
    for ai, value in pairs:
        ident, name = GS1.get(ai, ("", f"Field {ai}"))
        if ident in ("made", "packed", "best", "expires") and re.fullmatch(r"[0-9]{6}", value):
            value = f"20{value[:2]}-{value[2:4]}" + (f"-{value[4:]}" if value[4:] != "00" else "")
        out.append({"id": ident or ai, "label": name, "value": value[:200]})
    return {"kind": "gs1", "from": "", "fields": out}


def single(text: str) -> dict | None:
    """One field in a plain bar code. Only shapes that are hard to mistake: a P or a K alone could be anything."""
    for pattern, ident in ((r"1P[A-Z0-9][A-Za-z0-9 .,/#+_()-]{2,40}", "1P"), (r"Q[0-9]{1,7}", "Q"), (r"1T[A-Z0-9][A-Za-z0-9 ./_-]{2,40}", "1T"),
                           (r"9D[0-9]{4}", "9D"), (r"4L[A-Z]{2}", "4L")):
        if re.fullmatch(pattern, text):
            return field(*FIELDS[ident], text[len(ident):])
    return None


def explain(text: str, format_: str, hri: str = "") -> dict:
    """{kind, from, fields, text} for what one code says."""
    got = envelope(text) or lcsc(text) or (gs1(hri) if hri.startswith("(") else None)
    if not got:
        got = {"kind": "text", "from": "", "fields": []}
        if re.match(r"^https?://", text, re.I):
            got["kind"] = "web"
        elif re.match(r"^WIFI:", text):
            got["kind"] = "wifi"
            name = re.search(r"(?:^WIFI:|;)S:((?:\\.|[^;\\])*)", text)
            got["fields"] = [{"id": "ssid", "label": "Wi-Fi Network", "value": re.sub(r"\\(.)", r"\1", name[1])[:64]}] if name else []
        elif format_ in ("Code 128", "Code 39"):
            one = single(text)
            if one:
                got.update(kind="field", fields=[one])
    return {**got, "text": shown(text)[:1000]}


def reel(codes: list[dict]) -> dict | None:
    """The bar codes of one reel put together: a part number in one, the quantity in the next."""
    fields = [f for c in codes if c["kind"] == "field" for f in c["fields"]]
    if len(fields) < 2 or not any(f["id"] == "mpn" for f in fields):
        return None
    return {"kind": "label", "from": "", "fields": _sorted(fields), "text": "  ".join(c["text"] for c in codes if c["kind"] == "field")}


# What is printed on a chip resistor or capacitor, as the Bench Reference takes it: 103, 4702, R047, 4R7, 01C.
MARKING = re.compile(r"^(?:[0-9]{3,4}|R[0-9]{2,3}|[0-9]{1,2}R[0-9]{1,2}|[0-9]{2}[A-FHRSXYZ]|[0-9]{3}[JKMFGZ])$")


def marking(word: str) -> str:
    word = word.strip().upper()
    return word if MARKING.match(word) else ""
