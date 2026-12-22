"""What runs in the virtual machine: sigrok's own driver and then this tool, on the same pretend USB scope. sigrok-cli has
never heard of this tool, so what it reads says whether the pretend scope behaves like the one its authors had."""

import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = ["/kernel", "/tool"]
subprocess.run(["modprobe", "vhci-hcd"], check=True)
time.sleep(0.5)

import numpy as np  # noqa: E402
from usbip_scope import Plug  # noqa: E402

from oscilloscope import hantek, signals, usbfs  # noqa: E402
from oscilloscope.fake import FakeBus  # noqa: E402
from oscilloscope.stream import Ring, Stream  # noqa: E402
from oscilloscope.tool import Tool  # noqa: E402

failed = []


def check(what: str, ok, got="") -> None:
    print(("ok    " if ok else "FAIL  ") + what + (f"  ({got})" if got != "" else ""), flush=True)
    if not ok:
        failed.append(what)


def pretend(scene: str, number: int) -> FakeBus:
    """A cold scope with its signals drawn beforehand: an emulated processor is too slow to do it while the kernel waits."""
    bus = FakeBus(scene, cold=True)
    bus.number = number
    for rate in hantek.RATES:
        bus.tables[(scene, rate)] = signals.table(scene, rate, 1 << 15, 1 << 18)
    bus.volts = lambda rate: bus.tables[(scene, rate)]
    return bus


def sigrok(*more: str) -> str:
    return subprocess.run(["sigrok-cli", "-d", "hantek-6xxx", *more], capture_output=True, text=True, timeout=120).stdout


one = pretend("square", 7)
plug = Plug(one)
time.sleep(2)
check("sigrok finds it cold and gives it the firmware", "Hantek 6022BE" in sigrok("--scan"))
time.sleep(3)
check("and finds it again with it", "conn=" in sigrok("--scan"))
volts = [float(line.split(":")[1].split()[0]) for line in sigrok("--config", "samplerate=1m", "--samples", "4096").splitlines() if line.startswith("CH1")]
volts = np.array(volts or [float(x.split(",")[0]) for x in sigrok("--config", "samplerate=1m", "--samples", "4096", "-O", "csv").splitlines() if x[:1] in "-0123456789"])
check("sigrok reads its square wave", volts.size >= 4000 and volts.max() > 2.4 and volts.min() < 0.2, f"{volts.size} samples")

bus = usbfs.Bus()
entry, model, warm = hantek.find(bus)[0]
scope = hantek.Hantek(bus, entry, model)
for rate, n in ((1e5, 2), (1e6, 2), (4e6, 1), (8e6, 1)):
    scope.setup(hantek.Setup(rate, n))
    s = Stream(scope, Ring(1 << 22), lambda: None)
    s.start()
    time.sleep(3)
    s.stop()
    check(f"{rate / 1e6} MS/s x {n} streams", s.error is None and s.ring.written > 2.7 * rate * n, f"{s.ring.written} bytes, {s.error}")
try:
    usbfs.Device(entry)
    check("a second program is refused", False)
except OSError as err:
    check("a second program is refused", "in use by" in str(hantek.explain(err, entry.node)))
scope.setup(hantek.Setup(48e6, 1))
room, catch = np.zeros(5120, np.uint8), [np.zeros(4096, np.uint8), np.zeros(512, np.uint8), np.zeros(512, np.uint8)]
check("bursts", sum(bool(scope.burst(room, catch)) for _ in range(6)) >= 4)
scope.setup(hantek.Setup(1e6, 2))
s = Stream(scope, Ring(1 << 20), lambda: None)
s.start()
time.sleep(1)
plug.pull()
s.join(4)
check("pulled in the middle", "unplugged" in str(s.error))
scope.close()

two = pretend("uart", 20)
plug = Plug(two, 1)
tool = Tool(Path("/tmp/state"), bus)
tool.look()
tool.start()
end = time.monotonic() + 60
while time.monotonic() < end and not (tool.scope and tool.n > 2):
    tool.look()
    time.sleep(0.2)
check("the tool loads the package's firmware by itself", two.loaded == (hantek.FIRMWARE / hantek.MODELS[0].firmware).read_bytes())
tool.do("auto")
end = time.monotonic() + 40
while time.monotonic() < end and not (tool.said["kind"] == "uart" and not tool.job):
    tool.look()
    time.sleep(0.1)
check("Auto reads the serial line", "115200" in tool.said["title"], tool.said["title"])
tool.close()
print("ALL GOOD" if not failed else f"{len(failed)} FAILED", flush=True)
