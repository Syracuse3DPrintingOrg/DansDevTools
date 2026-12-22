import time

import numpy as np
import pytest

from oscilloscope import hantek, signals
from oscilloscope.fake import FakeBus
from oscilloscope.tool import Tool


def codes(scene: str, rate: float, span: float = 5.0, ch: int = 0, probe: int = 1, count: int | None = None) -> np.ndarray:
    """A drawn signal as an ideal scope's converter would give it."""
    v = signals.table(scene, rate)[ch] / probe
    x = np.clip(np.rint(v / span * 128 + 128), 0, 255).astype(np.uint8)
    return x[:count] if count else x


def scale(span: float = 5.0, probe: int = 1) -> tuple[float, float]:
    k = 2 * span / 256 * probe
    return k, -128 * k


@pytest.fixture
def firmware(tmp_path, monkeypatch):
    """The Debian package's folder, with files of the right size and made-up contents."""
    folder = tmp_path / "firmware"
    folder.mkdir()
    for m in hantek.MODELS:
        (folder / m.firmware).write_bytes(bytes(i % 251 for i in range(16312)))
    monkeypatch.setattr(hantek, "FIRMWARE", folder)
    return folder


class Rig:
    """A tool on a pretend scope, in real time: the fake is as slow as a scope, so a second is a second."""

    def __init__(self, folder, scene="square", **kw) -> None:
        self.bus = FakeBus(scene, **kw)
        self.tool = Tool(folder, self.bus)
        self.bus.probes = lambda: tuple(c["probe"] for c in self.tool.settings["ch"])
        self.bus.perfect = True
        self.tool.look()
        self.tool.start()

    def until(self, what, seconds: float = 6.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.tool.look()
            got = what(self.tool)
            if got:
                return got
            time.sleep(0.01)
        raise AssertionError(f"it did not happen: {self.tool.state_word}, {self.tool.trouble!r}, {self.tool.job_error!r}, {self.tool.said}")

    def auto(self):
        self.until(lambda t: t.found and t.scope)
        self.tool.do("auto")
        self.until(lambda t: not t.job)
        n = self.tool.mv
        self.until(lambda t: t.mv > n + 1)
        return self.tool


@pytest.fixture
def rig(tmp_path):
    made = []

    def make(scene="square", **kw):
        made.append(Rig(tmp_path / f"state{len(made)}", scene, **kw))
        return made[-1]
    yield make
    for r in made:
        r.tool.close()
