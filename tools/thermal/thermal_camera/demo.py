"""The demo: a pretend MLX90640 in front of a drawn scene, on a tool of its own with its own folder.

/panel?demo=1 runs the whole tool on it, from the bytes on the bus up. Three scenes: a circuit board with a part that
fails, a hand, and a wall with a cold corner. The board is powered from the demo's own button, and gets hot the way
parts do: each towards a temperature of its own, at a pace of its own, warming what is around it."""

from __future__ import annotations

import math
import shutil
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .fake import FakeMlx90640, example_eeprom
from .tool import Tool

H, W = 24, 32
Y, X = np.mgrid[0:H, 0:W].astype(float)
ROOM = 23.0


def spot(x: float, y: float, sx: float, sy: float | None = None) -> np.ndarray:
    return np.exp(-(((X - x) / sx) ** 2 + ((Y - y) / (sy or sx)) ** 2) / 2)


def box(x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    soft = lambda v: 1 / (1 + np.exp(-3 * v))  # noqa: E731
    return soft(X - x0) * soft(x1 - X) * soft(Y - y0) * soft(y1 - Y)


class Board:
    """A power board. Part, where, size, how warm it gets, and how many seconds it takes to get most of the way."""

    PARTS = {True: [("U3, shorted", 21.5, 8.0, 0.95, 92.0, 5.0), ("the trace that feeds it", 15.0, 9.5, 2.6, 11.0, 26.0), ("the regulator", 8.0, 14.5, 1.4, 26.0, 24.0)],
             False: [("the regulator", 8.0, 14.5, 1.4, 30.0, 26.0), ("the processor", 20.0, 14.0, 2.2, 17.0, 30.0), ("the inductor", 12.5, 6.5, 1.3, 21.0, 34.0)]}

    def __init__(self) -> None:
        self.fault, self.on, self.since, self.level = True, True, -30.0, None        # warm already: the first look shows something

    def power(self, on: bool, t: float) -> None:
        self.level = self.warmth(t)
        self.on, self.since = on, t

    def warmth(self, t: float) -> list[float]:
        parts, gone = self.PARTS[self.fault], max(0.0, t - self.since)
        start = self.level if self.level and len(self.level) == len(parts) else [0.0] * len(parts)
        return [goal + (s - goal) * math.exp(-gone / (tau if self.on else tau * 1.6))
                for s, (goal, tau) in zip(start, ((p[4] if self.on else 0.0, p[5]) for p in parts))]

    def __call__(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        temps, e = np.full((H, W), ROOM), np.full((H, W), 0.94)
        on_board = box(2.5, 2.5, 28.5, 20.5)
        temps += on_board * 0.6
        e = e * (1 - on_board) + 0.91 * on_board
        levels = self.warmth(t)
        for (_, x, y, size, *_), v in zip(self.PARTS[self.fault], levels):
            temps += v * spot(x, y, size) + v * 0.10 * spot(x, y, size * 3.2) * on_board
        metal = box(24.2, 14.5, 27.2, 18.5)                       # a shiny connector: warm, and it reads as the room
        temps += metal * 0.12 * sum(levels)
        return temps, e * (1 - metal) + 0.12 * metal


def hand(t: float) -> tuple[np.ndarray, np.ndarray]:
    x, y = 15.5 + 2.2 * math.sin(t / 4), 1.0 + 0.8 * math.sin(t / 2.7)
    shape = box(x - 4.6, y + 11, x + 4.4, y + 19) + box(x - 3.2, y + 18, x + 3.0, y + 30)
    for i, (dx, top, w) in enumerate(((-3.9, 4.0, 0.85), (-1.4, 2.0, 0.9), (1.1, 2.6, 0.9), (3.4, 5.2, 0.75))):
        shape += box(x + dx - w, y + top, x + dx + w, y + 12)
    shape += box(x + 4.0, y + 11.5, x + 7.4, y + 13.6)
    shape = np.clip(shape, 0, 1)
    skin = 33.6 - 2.2 * np.clip((y + 9 - Y) / 8, 0, 1) - 0.5 * spot(x, y + 14, 3)
    return ROOM + (skin - ROOM) * shape, np.where(shape > 0.5, 0.98, 0.94)


def wall(t: float) -> tuple[np.ndarray, np.ndarray]:
    temps = np.full((H, W), 20.4) - (Y / H) * 0.9
    for x in (4.0, 14.5, 25.0):                                   # studs
        temps -= 0.8 * np.exp(-((X - x) / 0.55) ** 2 / 2)
    temps -= 4.6 * box(14.9, -2, 24.6, 9.5)                       # a batt that is not there
    temps -= 5.2 * spot(31.5, 23.5, 4.5, 5.0)                     # the cold corner, where damp starts
    temps += 0.15 * math.sin(t / 7) * spot(8, 12, 9)
    return temps, np.full((H, W), 0.91)


class Demo:
    """The finder of a tool that has a pretend sensor, and the buttons only a demo has."""

    SCENES = (("board", "A Circuit Board"), ("hand", "A Hand"), ("wall", "A Wall"))

    def __init__(self, clock=time.monotonic, sleep=time.sleep, wall=time.time, bus_hz: float = 400_000, noise: float = 0.14) -> None:
        self.clock, self.wall, self.name, self.board = clock, wall, "board", Board()
        self.board.since = clock() - 30
        self.info = {"n": 1, "open": True, "clock": int(bus_hz), "taken": {}}
        self.problem = ""
        self.chip = FakeMlx90640(self.scene, example_eeprom(broken=(200,), outliers=(411,), tgc=0), clock=clock, sleep=sleep, bus_hz=bus_hz, noise=noise)

    def scene(self, t: float):
        return {"board": self.board, "hand": hand, "wall": wall}[self.name](t)

    def view(self) -> dict:
        return {"scene": self.name, "scenes": [{"id": i, "name": n} for i, n in self.SCENES], "power": self.board.on, "fault": self.board.fault}

    def press(self, body: dict) -> None:
        if body.get("scene") in dict(self.SCENES):
            self.name = body["scene"]
        if isinstance(body.get("fault"), bool):
            self.board.fault, self.board.level = body["fault"], None
            self.board.power(False, self.clock())
            self.board.level = None
        if isinstance(body.get("power"), bool) and body["power"] != self.board.on:
            self.board.power(body["power"], self.clock())
        if body.get("cool") is True:
            self.board.level, self.board.on = None, False

    # What a finder does -----------------------------------------------------------------------

    def look(self) -> list[dict]:
        return [{"id": "i2c-33", "kind": "mlx90640", "title": "MLX90640", "where": "I2C, GPIO 2 and 3", "address": 0x33}]

    def there(self, found: dict) -> bool:
        return True

    def make(self, found: dict):
        from .sensors import Mlx90640
        sensor = Mlx90640(self.chip, 0x33, clock_hz=self.info["clock"], sleep=self.chip.sleep, clock=self.clock, wall=self.wall)
        sensor.bus = "I2C"
        return sensor

    def off(self):
        return None

    def close(self) -> None:
        pass


class DemoTool:
    """Made when somebody opens the demo, and asleep when nobody looks at it."""

    def __init__(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="thermal-demo-"))
        demo = Demo()
        self.tool = Tool(self.folder, demo, demo).start()
        self.tool.settings["lens"] = "55"
        self.tool.met = 0.0
        self.lock = threading.Lock()

    def close(self) -> None:
        self.tool.close()
        shutil.rmtree(self.folder, ignore_errors=True)
