"""python -m oscilloscope --check: what this computer's USB carries from a real scope, rate by rate. For the first hour
with the hardware, and for a hub or a cable one does not trust. Close the tool's page first: only one program can have the
scope."""

from __future__ import annotations

import time

from . import hantek
from .stream import Ring, Stream
from .usbfs import Bus


def check(bus=None, seconds: float = 3.0, say=print) -> int:
    bus = bus or Bus()
    there = hantek.find(bus)
    if not there:
        say("No scope found." + (" There is a logic analyzer: if it is a 6022BL, press its H/P button in and plug it in again." if hantek.in_analyzer_mode(bus) else ""))
        return 1
    entry, model, warm = there[0]
    say(f"{model.name} on port {entry.path}, {'its firmware runs' if warm else 'without firmware'}, {entry.speed} Mbit/s")
    try:
        if not warm:
            began = time.monotonic()
            hantek.load_firmware(bus, entry, model)
            while time.monotonic() - began < 5 and not any(w for _, _, w in there):
                time.sleep(0.05)
                there = hantek.find(bus)
            if not any(w for _, _, w in there):
                say("It took the firmware and did not come back.")
                return 1
            say(f"Came back with its firmware after {time.monotonic() - began:.1f} s")
            entry, model, _ = next(x for x in there if x[2])
            time.sleep(0.5)                   # udev gives the new device its owner
        scope = hantek.Hantek(bus, entry, model)
    except OSError as err:
        say(str(hantek.explain(err, entry.node) if not isinstance(err, hantek.ScopeError) else err))
        return 1
    ring = Ring()
    try:
        for rate, n in ((1e6, 2), (8e6, 2), (12e6, 2), (24e6, 1), (16e6, 2), (30e6, 1), (24e6, 2), (48e6, 1)):
            scope.setup(hantek.Setup(rate, n))
            stream = Stream(scope, ring, lambda: None)
            began = time.monotonic()
            stream.start()
            time.sleep(seconds)
            stream.stop()
            took = time.monotonic() - began
            if stream.error:
                say(f"{rate / 1e6:5.1f} MS/s x {n}: {stream.error}")
                return 1
            say(f"{rate / 1e6:5.1f} MS/s x {n}: {ring.written / took / 1e6:5.1f} of {rate * n / 1e6:.0f} MB/s, {100 * stream.losses.share(time.monotonic(), seconds):.1f} % lost")
        import numpy as np
        scope.setup(hantek.Setup(48e6, 1))
        room, catch = np.zeros(5120, np.uint8), [np.zeros(4096, np.uint8), np.zeros(512, np.uint8), np.zeros(512, np.uint8)]
        began, good = time.monotonic(), 0
        for _ in range(50):
            good += bool(scope.burst(room, catch))
        say(f"Bursts at 48 MS/s: {good} of 50 clean, {(time.monotonic() - began) / 50 * 1000:.1f} ms each")
        return 0
    finally:
        scope.close()
