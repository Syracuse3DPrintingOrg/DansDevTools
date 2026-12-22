"""Emissivity, distance and noise: the parts of measuring that are the same for every sensor."""

from __future__ import annotations

import math

import numpy as np

KELVIN = 273.15


def reemit(picture, was: float, was_around: float, now: float, around: float, band=None) -> np.ndarray:
    """A picture worked out with one emissivity and surroundings, as it reads with others.

    What arrives is e T^4 from the object and (1 - e) Tr^4 that it only reflects. For the Melexis arrays this leaves out
    how their sensitivity changes with the object, which is 0.08 % a degree: 0.2 C when the correction itself is 20 C."""
    if band:
        # A FLIR says how its own sensor sees heat: 1 / (exp(B / T) - F), with its B and F. T^4 would be 11 C out for a
        # shiny part of 165 C.
        b, f = band
        sees = lambda c: 1 / (np.exp(b / (np.asarray(c, dtype=float) + KELVIN)) - f)  # noqa: E731
        own = (was * sees(picture) + (1 - was) * sees(was_around) - (1 - now) * sees(around)) / now
        return np.maximum(b / np.log(np.maximum(1 / np.maximum(own, 1e-9) + f, 1 + 1e-9)), 1.0) - KELVIN
    k = np.asarray(picture, dtype=float) + KELVIN
    arrives = was * k ** 4 + (1 - was) * (was_around + KELVIN) ** 4
    return np.maximum((arrives - (1 - now) * (around + KELVIN) ** 4) / now, 1.0) ** 0.25 - KELVIN


def coverage(view: tuple[float, float], width: int, height: int, distance_mm: float) -> dict:
    """What the picture covers at a distance: its size, and that of one point in the middle, in mm."""
    across, down = (2 * distance_mm * math.tan(math.radians(a) / 2) for a in view)
    # A point in the middle covers an equal share of the angle, which is less than its share of a wide picture.
    point = 2 * distance_mm * math.tan(math.radians(view[0]) / width / 2)
    return {"across": across, "down": down, "point": point, "part": point * 3}


class Calm:
    """Takes the noise out of a picture that stands still, without smearing one that moves.

    Each point is averaged with its past, the more so the less it changed. A change of twice the
    noise is let through a little, one of five times the noise at once. The noise may be a picture of its own: in the corners the lens gives a point less to go by,
    and it flickers up to four times as much as in the middle."""

    WEIGHT = {"off": 1.0, "normal": 0.35, "strong": 0.15}

    def __init__(self, strength: str = "normal") -> None:
        self.least, self.past = self.WEIGHT.get(strength, 0.35), None

    def reset(self) -> None:
        self.past = None

    def __call__(self, picture: np.ndarray, noise, fresh: np.ndarray | None = None) -> np.ndarray:
        if self.past is None or self.past.shape != picture.shape or self.least >= 1:
            self.past = picture.astype(np.float32, copy=True)
            return self.past
        change = picture - self.past
        noise = np.maximum(noise, 0.02)
        least = np.clip(self.least * np.min(noise) * 1.5 / noise, 0.08, self.least)
        weight = np.clip((np.maximum(np.abs(change) / noise - 2, 0) / 3) ** 2, least, 1.0)
        if fresh is not None:
            weight = np.where(fresh, weight, 0.0)
        self.past = (self.past + weight * change).astype(np.float32)
        return self.past
