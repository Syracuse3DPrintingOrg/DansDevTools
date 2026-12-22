import numpy as np
import pytest

from thermal_camera.demo import Demo
from thermal_camera.tool import Tool


class Clock:
    """Time that passes only when somebody sleeps, so a minute of pictures takes a second."""

    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += max(seconds, 1e-5)


@pytest.fixture
def clock():
    return Clock()


class Rig:
    """A tool on the demo's pretend chip, driven a turn at a time."""

    def __init__(self, folder, clock, bus_hz=400_000, noise=0.0) -> None:
        self.clock = clock
        self.demo = Demo(clock=clock, sleep=clock.sleep, wall=clock, bus_hz=bus_hz, noise=noise)
        self.demo.board.on, self.demo.board.level = False, None
        self.tool = Tool(folder, self.demo, None, clock=clock, wall=clock)
        self.tool.until = float("inf")
        self.tool.set({"surface": "own", "emissivity": 0.95, "reflected": 24})

    def run(self, seconds: float):
        end = self.clock.t + seconds
        while self.clock.t < end:
            before = self.clock.t
            self.tool.step()
            if self.clock.t == before:
                self.clock.t += 0.01
        return self.tool

    def scene(self, picture, emissivity=0.95):
        picture = np.asarray(picture, dtype=float)
        self.demo.chip.scene = lambda t: (picture, np.full((24, 32), emissivity))


@pytest.fixture
def rig(tmp_path, clock):
    r = Rig(tmp_path, clock)
    yield r
    r.tool.close()
