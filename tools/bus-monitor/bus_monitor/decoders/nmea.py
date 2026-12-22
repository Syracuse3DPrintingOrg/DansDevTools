"""NMEA 0183 sentences: checksum check, and the fields of GGA, RMC, VTG, GSV and GLL.

    $GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47

The checksum is the XOR of every character between $ (or !) and *, as two hex
digits. A sentence with a wrong checksum is a fault. A receiver that reports
no position fix (GGA quality 0, RMC or GLL status V) is shown as a fault too,
since that is what someone at the bench is usually looking for.
"""

from __future__ import annotations

from .base import LineDecoder, make_item

FIX_QUALITY = {0: "No fix", 1: "GPS fix", 2: "Differential GPS", 3: "PPS fix", 4: "RTK fixed", 5: "RTK float",
               6: "Estimated (dead reckoning)", 7: "Manual input", 8: "Simulation"}
MODES = {"A": "Autonomous", "D": "Differential", "E": "Estimated", "F": "RTK float", "M": "Manual",
         "N": "Not valid", "P": "Precise", "R": "RTK fixed", "S": "Simulator"}


def checksum(body: str) -> int:
    out = 0
    for ch in body:
        out ^= ord(ch)
    return out


def _num(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _int(text: str) -> int | None:
    try:
        return int(text)
    except ValueError:
        return None


def latlon(value: str, hemi: str) -> float | None:
    """ddmm.mmmm (or dddmm.mmmm) and N/S/E/W to signed decimal degrees."""
    if not value or hemi not in ("N", "S", "E", "W"):
        return None
    try:
        dot = value.index(".") if "." in value else len(value)
        deg = int(value[:dot - 2])
        minutes = float(value[dot - 2:])
    except ValueError:
        return None
    out = deg + minutes / 60
    return round(-out if hemi in ("S", "W") else out, 6)


def _hms(text: str) -> str:
    if len(text) >= 6 and text[:6].isdigit():
        return f"{text[0:2]}:{text[2:4]}:{text[4:]}"
    return text


def _get(parts: list[str], i: int) -> str:
    return parts[i] if i < len(parts) else ""


def parse(line: str) -> dict:
    """One sentence to {"summary", "fields", "faults", "ok"} (no bytes)."""
    line = line.strip()
    faults: list[str] = []
    if not line or line[0] not in "$!":
        return {"summary": line[:120], "fields": {"text": line[:200]}, "faults": ["not an NMEA sentence"], "ok": False}
    body, star, given = line[1:].partition("*")
    ok = True
    fields: dict = {}
    if star:
        want = checksum(body)
        try:
            got = int(given[:2], 16)
        except ValueError:
            got = -1
        if got != want:
            faults.append(f"NMEA checksum: sentence says {given[:2] or 'nothing'}, bytes give {want:02X}")
            ok = False
        fields["checksum"] = given[:2]
    else:
        fields["checksum"] = "none"
    parts = body.split(",")
    address = parts[0]
    talker, kind = (address[:2], address[2:]) if not address.startswith("P") else (address[:1], address[1:])
    fields.update({"talker": talker, "sentence": kind})
    summary = f"{address}"
    if kind == "GGA":
        q = _int(_get(parts, 6))
        fields.update({"time_utc": _hms(_get(parts, 1)), "lat": latlon(_get(parts, 2), _get(parts, 3)),
                       "lon": latlon(_get(parts, 4), _get(parts, 5)), "fix": FIX_QUALITY.get(q, str(q)),
                       "satellites": _int(_get(parts, 7)), "hdop": _num(_get(parts, 8)),
                       "altitude_m": _num(_get(parts, 9)), "geoid_m": _num(_get(parts, 11))})
        if q == 0:
            faults.append("GPS reports no position fix")
        summary = f"{address} fix {fields['fix']}, {fields['satellites']} satellites, {fields['lat']}, {fields['lon']}"
    elif kind == "RMC":
        status = _get(parts, 2)
        fields.update({"time_utc": _hms(_get(parts, 1)), "status": "Valid" if status == "A" else "Warning",
                       "lat": latlon(_get(parts, 3), _get(parts, 4)), "lon": latlon(_get(parts, 5), _get(parts, 6)),
                       "speed_kn": _num(_get(parts, 7)), "course_deg": _num(_get(parts, 8)), "date": _get(parts, 9)})
        mv = _num(_get(parts, 10))
        if mv is not None:
            fields["magvar_deg"] = -mv if _get(parts, 11) == "W" else mv
        mode = _get(parts, 12)
        if mode:
            fields["mode"] = MODES.get(mode, mode)
        if status != "A":
            faults.append("GPS reports its fix is not valid (status V)")
        summary = f"{address} {fields['status']}, {fields['lat']}, {fields['lon']}, {fields['speed_kn']} kn"
    elif kind == "VTG":
        fields.update({"course_true": _num(_get(parts, 1)), "course_mag": _num(_get(parts, 3)),
                       "speed_kn": _num(_get(parts, 5)), "speed_kmh": _num(_get(parts, 7))})
        if _get(parts, 9):
            fields["mode"] = MODES.get(_get(parts, 9), _get(parts, 9))
        summary = f"{address} course {fields['course_true']}, {fields['speed_kmh']} km/h"
    elif kind == "GSV":
        sats = []
        for i in range(4, len(parts) - 3, 4):
            prn = _int(parts[i])
            if prn is None:
                continue
            sats.append({"prn": prn, "elevation": _int(parts[i + 1]), "azimuth": _int(parts[i + 2]),
                         "snr": _int(parts[i + 3])})
        fields.update({"messages": _int(_get(parts, 1)), "message": _int(_get(parts, 2)),
                       "in_view": _int(_get(parts, 3)), "satellites": sats})
        summary = f"{address} {fields['message']} of {fields['messages']}, {fields['in_view']} in view"
    elif kind == "GLL":
        status = _get(parts, 6)
        fields.update({"lat": latlon(_get(parts, 1), _get(parts, 2)), "lon": latlon(_get(parts, 3), _get(parts, 4)),
                       "time_utc": _hms(_get(parts, 5)), "status": "Valid" if status == "A" else "Warning"})
        if status and status != "A":
            faults.append("GPS reports its fix is not valid (status V)")
        summary = f"{address} {fields['lat']}, {fields['lon']} {fields['status']}"
    else:
        fields["values"] = parts[1:40]
        summary = f"{address} {','.join(parts[1:8])[:100]}"
    return {"summary": summary, "fields": fields, "faults": faults, "ok": ok}


class NmeaDecoder(LineDecoder):
    name = "nmea"

    def line_item(self, line: bytes) -> dict:
        r = parse(line.decode("ascii", errors="replace"))
        return make_item(r["summary"], line, r["fields"], r["faults"], ok=r["ok"], decoder=self.name)
