"""DBC files from comma.ai's opendbc (github.com/commaai/opendbc, MIT), fetched when a person asks for one.

Only GitHub is asked, for a public list and a public file: nothing about the car,
its make or this device goes out.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request

LIST = "https://api.github.com/repos/commaai/opendbc/contents/opendbc/dbc"
FILE = "https://raw.githubusercontent.com/commaai/opendbc/master/opendbc/dbc/"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.dbc$")
KEEP = 86400
MOST = 8 * 1024 * 1024
OFFLINE = "GitHub did not answer. Check that this device has the internet, and try again."


class Shelf:
    def __init__(self, opener=urllib.request.urlopen) -> None:
        self.opener, self.lock = opener, threading.Lock()
        self.kept: tuple[float, list[dict]] = (0.0, [])

    def _get(self, url: str, most: int) -> bytes:
        try:
            with self.opener(urllib.request.Request(url, headers={"User-Agent": "scan-tool/1.0"}), timeout=15) as r:
                data = r.read(most + 1)
        except (urllib.error.URLError, OSError, ValueError):
            raise ValueError(OFFLINE) from None
        if len(data) > most:
            raise ValueError("That file is too big (8 MB is the most).")
        return data

    def listing(self) -> list[dict]:
        with self.lock:
            if not self.kept[1] or time.monotonic() - self.kept[0] > KEEP:
                try:
                    rows = json.loads(self._get(LIST, 2_000_000))
                    found = [{"name": r["name"], "size": int(r.get("size") or 0), "title": title(r["name"])} for r in rows if isinstance(r.get("name"), str) and NAME.match(r["name"])]
                except (ValueError, TypeError, AttributeError) as err:
                    raise ValueError(str(err) if str(err) == OFFLINE else OFFLINE) from None
                self.kept = (time.monotonic(), sorted(found, key=lambda r: r["title"].lower())[:400])
            return self.kept[1]

    def read(self, name: str) -> bytes:
        if name not in {r["name"] for r in self.listing()}:
            raise ValueError("That file is not on opendbc's list.")
        return self._get(FILE + name, MOST)


def title(name: str) -> str:
    """"toyota_prius_2010_pt.dbc" as a person would say it."""
    long = {"pt": "Powertrain", "ptcan": "Powertrain", "ccan": "Chassis CAN", "mcan": "Multimedia CAN", "adas": "Driver Assistance", "vw": "Volkswagen", "gm": "GM", "bmw": "BMW", "mg": "MG", "psa": "Peugeot and Citroen", "fca": "FCA",
            "byd": "BYD", "can": "CAN", "esr": "Delphi ESR Radar", "bodycan": "Body CAN", "mqb": "MQB", "mlb": "MLB", "pq": "PQ", "mqbevo": "MQB Evo"}
    return " ".join(long.get(w.lower(), w if any(c.isdigit() for c in w) or w.isupper() else w.capitalize()) for w in name[:-4].split("_") if w)
