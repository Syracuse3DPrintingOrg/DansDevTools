"""What the marks measure. A point of the picture stands for the middle of what it covers."""

from __future__ import annotations

import math

import numpy as np


def sample(picture: np.ndarray, x, y) -> np.ndarray:
    """The picture at places between its points, the way it is drawn: straight between the four around each."""
    h, w = picture.shape
    px, py = np.clip(np.asarray(x) * w - 0.5, 0, w - 1), np.clip(np.asarray(y) * h - 0.5, 0, h - 1)
    x0, y0 = np.floor(px).astype(int), np.floor(py).astype(int)
    x1, y1, fx, fy = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1), px - x0, py - y0
    top = picture[y0, x0] * (1 - fx) + picture[y0, x1] * fx
    return top * (1 - fy) + (picture[y1, x0] * (1 - fx) + picture[y1, x1] * fx) * fy


def cells(mark: dict, shape: tuple[int, int]) -> tuple[slice, slice]:
    """The points of the picture whose middle lies in an area, and at least one."""
    h, w = shape
    def side(a: float, b: float, n: int) -> slice:
        first, last = math.ceil(a * n - 0.5), math.floor(b * n - 0.5)
        if last < first:
            first = last = min(n - 1, int((a + b) / 2 * n))
        return slice(max(0, first), min(n, last + 1))
    return side(mark["y"], mark["y2"], h), side(mark["x"], mark["x2"], w)


def measure(mark: dict, picture: np.ndarray) -> dict:
    """{"v": the number a limit is held against, and for an area or a line "max", "min", "avg" and where the hottest is}."""
    if mark["kind"] == "spot":
        return {"v": float(sample(picture, mark["x"], mark["y"]))}
    h, w = picture.shape
    if mark["kind"] == "area":
        rows, cols = cells(mark, picture.shape)
        part = picture[rows, cols]
        r, c = np.unravel_index(int(part.argmax()), part.shape)
        at = ((cols.start + c + 0.5) / w, (rows.start + r + 0.5) / h)
    else:
        part = profile(mark, picture)
        i = int(part.argmax()) / (len(part) - 1)
        at = (mark["x"] + (mark["x2"] - mark["x"]) * i, mark["y"] + (mark["y2"] - mark["y"]) * i)
    top = float(part.max())
    return {"v": top, "max": top, "min": float(part.min()), "avg": float(part.mean()), "x": round(at[0], 4), "y": round(at[1], 4)}


def profile(mark: dict, picture: np.ndarray) -> np.ndarray:
    """The temperatures along a line, two for each point of the picture it crosses."""
    h, w = picture.shape
    n = int(2 * max(abs(mark["x2"] - mark["x"]) * w, abs(mark["y2"] - mark["y"]) * h)) + 2
    f = np.linspace(0, 1, max(2, n))
    return sample(picture, mark["x"] + (mark["x2"] - mark["x"]) * f, mark["y"] + (mark["y2"] - mark["y"]) * f)
