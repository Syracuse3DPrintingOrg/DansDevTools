"""The demo: the whole tool on a pretend scope that a pretend probe holds onto drawn signals.

/panel?demo=1 runs it from the USB bytes up, with the real one's lost samples, wrong zero and settling. It has a folder of
its own, which goes away with it."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from . import signals
from .auto import auto
from .bench import Bench
from .fake import GAINS, OFFS, FakeBus
from .fake_scpi import RigolDho, Server, Siglent
from .hantek import RANGES, ZERO
from .rules import Store, ToolError
from .tool import Tool


class Demo:
    def __init__(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="scope-demo-"))
        self.bus = FakeBus("square")
        self.tool = Tool(self.folder, self.bus, demo=self)
        self.tool.settings["warned"] = True
        # The pretend scope is as far off as a real one, and has been calibrated.
        self.tool.cal = {self.bus.model.id: {"at": self.tool.wall(), "gain": {f"{ch}/{r:g}": 1 / GAINS[ch] for ch in (0, 1) for r in RANGES},
                                             "zero": {f"{ch}/{r:g}/{how}": ZERO + OFFS[ch] for ch in (0, 1) for r in RANGES for how in ("slow", "fast")}}}
        # Whoever changes the probe on the page has moved the switch on the pretend probe too.
        self.bus.probes = lambda: tuple(c["probe"] for c in self.tool.settings["ch"])
        self.tool.job, self.tool.job_name = auto, "Looking at the signal"            # the first look shows something
        self.tool.start()
        self.benches = None

    def bench(self) -> Bench:
        """Two pretend scopes on this device's own network, made when first asked for."""
        if self.benches is None:
            servers = [Server(RigolDho()), Server(Siglent())]
            self.benches = Bench(Store(self.folder / "bench"), allowed=lambda: None)
            for s in servers:
                self.benches.add({"host": "127.0.0.1", "port": s.port})
            self.servers = servers
        return self.benches

    def view(self) -> dict:
        return {"scene": self.bus.scene, "plugged": self.bus.entry is not None,
                "scenes": [{"id": k, "name": v[0], "text": v[1]} for k, v in signals.SCENES.items()]}

    def for_test(self, test) -> None:
        """Put the pretend probe where a guided test wants it."""
        if test is None:
            self.bus.capacitor = False
            return
        o = test.options
        want = {"ripple": "ripple", "clock": "clock", "baud": "uart", "pwm": "servo" if o.get("part") == "servo" else "pwm", "hum": "open", "probe": "over"}[test.id]
        self.bus.capacitor = test.id == "ripple" and o["how"] == "cap"
        if not (test.id == "probe" and self.bus.scene in ("under", "square")):
            self.bus.show(want)

    def press(self, body: dict) -> None:
        if "scene" in body:
            scene = body["scene"]
            if not isinstance(scene, str) or scene not in signals.SCENES:
                raise ToolError("There is no such signal in the demo.")
            self.bus.show(scene)
            self.tool.ready(2.5)              # Auto may still be busy with the signal before
            with self.tool.lock:
                self.tool.set({"ch": {"0": {"probe": 10 if signals.SCENES[scene][4] else 1}}})
                if body.get("auto") is not False and self.tool.found and not self.tool.job and not self.tool.test:
                    self.tool.do("auto")
        if "plugged" in body:
            if body["plugged"]:
                if self.bus.entry is None:
                    self.bus.plug(cold=False)
            else:
                self.bus.unplug()
            self.tool.next_look = 0.0
            self.tool.wake.set()

    def close(self) -> None:
        self.tool.close()
        if self.benches:
            self.benches.close()
            for s in self.servers:
                s.close()
        shutil.rmtree(self.folder, ignore_errors=True)
