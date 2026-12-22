"""The tool with a receiver, an LED and three remotes that are not there, for /panel?demo=1. All of it is made up."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from . import codes, formats
from .bench import Bench, Refused
from .pretend import Light, PretendHardware, remote_presses


def _keys(protocol: str, address: int, names: dict[str, int]) -> list[dict]:
    return [{"name": n, "signal": {"protocol": protocol, "address": address, "command": c}} for n, c in names.items()]


TV = _keys("Samsung32", 0x07, {"Power": 0x02, "Source": 0x01, "1": 0x04, "2": 0x05, "3": 0x06, "4": 0x08, "5": 0x09, "6": 0x0A, "7": 0x0C, "8": 0x0D, "9": 0x0E, "0": 0x11,
                               "Volume Up": 0x07, "Volume Down": 0x0B, "Mute": 0x0F, "Channel Up": 0x12, "Channel Down": 0x10, "Up": 0x60, "Down": 0x61, "Left": 0x65,
                               "Right": 0x62, "OK": 0x68, "Back": 0x58, "Home": 0x79, "Menu": 0x1A, "Play": 0x47, "Pause": 0x4A, "Stop": 0x46, "Rewind": 0x45, "Forward": 0x48})
AMP = _keys("SIRC", 0x10, {"Power": 0x15, "Volume Up": 0x12, "Volume Down": 0x13, "Mute": 0x14, "Input": 0x25, "Play": 0x32, "Stop": 0x38})
FAN = [{"name": n, "signal": {"protocol": "raw", "frequency": 38000, "data": d}} for n, d in {
    "Power": [1300, 420, 1300, 420, 460, 1260, 1300, 420, 1300, 420, 460, 1260, 460, 1260, 460, 1260, 460, 1260, 460, 1260, 460, 1260, 1300],
    "Speed": [1300, 420, 1300, 420, 460, 1260, 1300, 420, 1300, 420, 460, 1260, 460, 1260, 460, 1260, 460, 1260, 1300, 420, 460, 1260, 460],
    "Swing": [1300, 420, 1300, 420, 460, 1260, 1300, 420, 1300, 420, 460, 1260, 460, 1260, 1300, 420, 460, 1260, 460, 1260, 460, 1260, 460],
    "Timer": [1300, 420, 1300, 420, 460, 1260, 1300, 420, 1300, 420, 460, 1260, 1300, 420, 460, 1260, 460, 1260, 460, 1260, 460, 1260, 460]}.items()]
IN_HAND = {"tv": ("A Television's Remote", "tv", TV, ("Rewind", "7")), "amp": ("An Amplifier's Remote", "audio", AMP, ()), "fan": ("A Fan's Remote", "fan", FAN, ())}
FILE = formats.to_flipper([{"name": k["name"].lower().replace(" ", "_"), "signal": k["signal"]} for k in _keys("NEC", 0x20, {"Power": 0x10, "Vol up": 0x40, "Vol dn": 0xC0, "Input": 0xD0, "Ch next": 0, "Ch prev": 0x80})])


class Demo:
    def __init__(self) -> None:
        self.folder = tempfile.TemporaryDirectory(prefix="remote-demo-")
        self.light = Light()
        self.hw = PretendHardware(self.light, real_time=True)
        self.bench = Bench(Path(self.folder.name), self.hw)
        store = self.bench.store
        tv = store.add_remote("Living Room TV", "tv", TV)
        amp = store.add_remote("Amplifier", "audio", AMP[:4])
        ids = {k["name"]: k["id"] for k in tv["keys"]}
        store.put_sequence("", "Movie Night", [{"remote": tv["id"], "key": ids["Power"], "times": 1, "pause": 3000}, {"remote": amp["id"], "key": amp["keys"][0]["id"], "times": 1, "pause": 1500},
                                               {"remote": tv["id"], "key": ids["Source"], "times": 2, "pause": 800}, {"remote": tv["id"], "key": ids["OK"], "times": 1, "pause": 0}])
        self.toggle = 0

    def touch(self) -> "Demo":
        return self

    def listing(self) -> dict:
        return {"remotes": [{"id": i, "name": name, "keys": [{"name": k["name"], "dead": k["name"] in dead} for k in keys]} for i, (name, _, keys, dead) in IN_HAND.items()],
                "receiver": self.light.connected, "led": self.light.mirror}

    def do(self, op: str, ident: str = "", key: str = "") -> dict:
        if op == "press":
            name, _, keys, dead = IN_HAND.get(ident) or (_ for _ in ()).throw(Refused("There is no such remote in the demo."))
            signal = next((k["signal"] for k in keys if k["name"] == key), None)
            if signal and key not in dead:
                self._press(signal)
        elif op == "wanted":
            # Whatever is being learned, or the next key of a test: pressed for the person.
            le, te = self.bench.learning, self.bench.testing
            if le and le.name:
                known = {k["name"].lower(): k["signal"] for k in TV + AMP + FAN}
                at = le.at
                signal = known.get(le.name.lower()) or {"protocol": "NEC", "address": 0x33, "command": (at * 7 + 9) & 0xFF}
                self._press(signal)
            elif te and te.remote:
                done, dead = te.keys, IN_HAND["tv"][3]
                left = [k for k in self.bench.store.remote(te.remote)["keys"] if k["id"] not in done and k["name"] not in dead]
                for k in left[:4]:
                    self._press(k["signal"])
                    time.sleep(0.32)
        elif op == "lamp":
            self.light.shine([40, 300, 35, 900, 50, 420, 45, 1200, 38, 260, 44])
        elif op == "receiver":
            self.light.connected = not self.light.connected
        elif op == "led":
            self.light.mirror = not self.light.mirror
        else:
            raise Refused("The demo cannot do that.")
        return self.listing()

    def _press(self, signal: dict) -> None:
        self.toggle ^= 1
        remote_presses(self.light, signal, 3 if signal["protocol"] in codes.SIRC.values() else 2, self.toggle)

    def files(self) -> list[dict]:
        return [{"name": "projector.ir", "size": len(FILE), "time": time.time() - 86400}]

    def file(self, name: str) -> bytes:
        return FILE.encode()

    def close(self) -> None:
        self.bench.close()
        self.folder.cleanup()
