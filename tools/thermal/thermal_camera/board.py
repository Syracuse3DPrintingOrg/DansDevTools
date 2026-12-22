"""What Is Hot on This Board: a cold picture, then only what warmed up since, in the order it did.

A short, or a part that has failed as one, warms before anything else and faster than anything else, because it takes
the most power in the least area. So the order and the speed say more than the temperature. The steps:

  aim    the board is in view, nothing is measured yet
  cold   a few seconds of pictures are averaged, and how much each point flickers is noted
  wait   ready for power: the first point that warms, or the person, says when it came on
  run    spots are found as they appear, and each is followed
  done   the verdict stands
"""

from __future__ import annotations

import math

import numpy as np

COLD_TIME = 4.0          # seconds of cold pictures
LEAST = 1.0              # C: less than this is not called warm
SIGMAS = 5.0             # nor less than this many times the flicker of the point
STAYS, TIMES = 0.6, 5    # seconds, and pictures, a point has to stay warm before it is believed
COLD_COUNT = 24          # and at least this many cold pictures, for a sensor on a slow bus
COLD_MOST = 80
MINOR = 0.12             # a spot that rises less than this share of the hottest one is heat that spread
MOST_SPOTS = 12
QUIET = 45.0             # seconds after power with nothing warm before saying so
SETTLED = 20.0           # seconds of running before the order is called certain
RATE_TIME = 4.0          # a spot's speed is taken over its first seconds


class Board:
    def __init__(self) -> None:
        self.again()

    def again(self) -> None:
        self.state, self.began, self.zero, self.now = "aim", 0.0, 0.0, 0.0
        self.base = self.sigma = self.rise = self.smooth = self.warm_since = self.warm_count = None
        self.cold_ones: list[np.ndarray] = []
        self.last, self.shown = 0.0, None
        self.areas: list[tuple[float, float]] = []
        self.hand: tuple[float, float] | None = None
        self.spots: list[dict] = []
        self.told = False                 # whether the person said when the power came on
        self.moved = self.uneasy = ""
        self.drift = 0.0

    @property
    def busy(self) -> bool:
        return self.state in ("cold", "wait", "run")

    # What the person does --------------------------------------------------------------------

    def cold(self) -> None:
        self.again()
        self.state = "cold"

    def powered(self, now: float) -> None:
        if self.state == "wait":
            self.state, self.zero, self.told = "run", now, True

    def finish(self) -> None:
        if self.state in ("wait", "run"):
            self.state = "done"

    # Pictures --------------------------------------------------------------------------------

    def take(self, t: float, picture: np.ndarray, noise, fresh: np.ndarray | None = None) -> None:
        """One picture as the sensor gave it, not smoothed for the eye: that smoothing lets a single stray reading stand
        for a while, which is what a warm part looks like. noise: how much each point flickers. fresh: which are new."""
        self.now = t
        if self.state == "cold":
            self._cold(t, picture.astype(float), noise)
        elif self.state in ("wait", "run"):
            if picture.shape != self.base.shape:
                self.again()
                return
            self._warm(t, picture.astype(float), fresh)

    def _cold(self, t: float, picture: np.ndarray, noise) -> None:
        if not self.cold_ones or self.cold_ones[0].shape != picture.shape:
            self.began, self.cold_ones = t, []
        if len(self.cold_ones) < COLD_MOST:
            self.cold_ones.append(picture.astype(np.float32))
        n = len(self.cold_ones)
        if t - self.began < COLD_TIME or (n < COLD_COUNT and (t - self.began <= 3 * COLD_TIME or n < 4)):
            return
        # The median, not the average: a hand that went through, or a part that was still hot in the first picture, would
        # leave a point with so much flicker that nothing there could ever stand out from it.
        all_ = np.array(self.cold_ones)
        self.base = np.median(all_, axis=0).astype(float)
        spread = 1.4826 * np.median(np.abs(all_ - self.base), axis=0)
        # A few seconds are too short to see all of the flicker, so what the sensor is known for counts too. After the
        # averaging, here and as the board warms, 0.56 of one reading's flicker is left.
        self.sigma = 0.56 * np.maximum(spread, np.maximum(0.05, np.asarray(noise) * 0.9))
        trend = np.abs(np.median(all_[n // 2:], axis=0) - np.median(all_[:n // 2], axis=0))
        # Still cooling or warming from before: what changes now would pass for the fault later.
        if float(np.percentile(trend, 99)) > max(1.0, 8 * float(np.median(self.sigma))):
            self.uneasy = "Something on the board was still warming up or cooling down while the cold picture was taken. Let it rest for a few minutes and start again."
        self.state, self.cold_ones = "wait", []
        self.smooth, self.last = np.zeros_like(self.base), t
        self.warm_since, self.warm_count = np.full_like(self.base, np.inf), np.zeros(self.base.shape, dtype=int)

    def _warm(self, t: float, picture: np.ndarray, fresh: np.ndarray | None) -> None:
        change = picture - self.base
        # Half a second of averaging. Points that were not measured this time wait for their turn, which comes with the next.
        step = min(5.0, max(0.02, t - self.last)) * (1 if fresh is None else 2)
        weight = 1 - math.exp(-step / 0.5)
        self.smooth += (weight if fresh is None else np.where(fresh, weight, 0.0)) * (change - self.smooth)
        self.last = t
        # The sensor's own drift moves every point alike. The coolest fifth of the picture stands for it.
        self.drift = float(np.clip(np.percentile(self.smooth, 20), -3.0, 1.0))
        rise = self.smooth - self.drift
        need = np.maximum(LEAST, SIGMAS * self.sigma)
        if self.state == "wait":
            need = need * 1.6         # nothing is expected yet, so a point has to be surer before it starts the clock
        over = rise > need
        self.warm_since = np.where(over, np.minimum(self.warm_since, t), np.inf)
        self.warm_count = np.where(over, self.warm_count + 1, 0)
        warm = (t - self.warm_since >= STAYS) & (self.warm_count >= TIMES)
        # Only what warmed up is shown: a corner that flickers by a degree is not.
        self.shown = np.where(rise > 0.75 * need, rise, np.minimum(rise, 0.5))
        if self._hand(over, t):
            return
        self.rise = rise
        if self._swung(rise, need):
            return
        if self.state == "wait":
            if not warm.any():
                return
            self.state, self.zero = "run", float(self.warm_since[warm].min())
        for spot in self.spots:
            self._follow(spot, rise, t)
        # What went away again before it was twice as warm as it had to be never was a spot.
        self.spots = [s for s in self.spots if not (s["rise"] < 0.6 * need[s["r"], s["c"]] and s["top"] < 2 * need[s["r"], s["c"]])]
        self._find(rise, warm, t)

    def _hand(self, over: np.ndarray, t: float) -> bool:
        """Whether something warm was just put into the picture. Heat in a board spreads; a hand comes in from the edge and
        covers a good part of it at once. Nothing is counted until it is out again, or has been there for ten seconds."""
        area = float(over.mean())
        self.areas = [(at, a) for at, a in self.areas if t - at <= 0.6] + [(t, area)]
        edge = bool(over[0].any() or over[-1].any() or over[:, 0].any() or over[:, -1].any())
        if self.hand is None and edge and area - self.areas[0][1] > 0.1:
            self.hand = (t, self.areas[0][1])
        if self.hand and (area < self.hand[1] + 0.04 or t - self.hand[0] > 10):
            self.hand = None
            self.warm_since, self.warm_count = np.where(over, t, np.inf), np.where(over, 1, 0)
        return self.hand is not None

    def _swung(self, rise: np.ndarray, need: np.ndarray) -> bool:
        """Whether the board or the camera was moved: then much of the picture is warmer and much of it colder at once."""
        up, down = float((rise > need).mean()), float((rise < -need).mean())
        if down > 0.06 and up > 0.02 and up + down > 0.15:
            self.moved = "The board or the camera moved, so the cold picture no longer fits. Start again, and hold both still."
            self.state = "done"
            return True
        return False

    def _find(self, rise: np.ndarray, warm: np.ndarray, t: float) -> None:
        h, w = rise.shape
        reach = max(1, w // 32)                      # points on a side that belong to one peak
        padded = np.pad(rise, reach, constant_values=-1e9)
        around = np.max([padded[reach + i:reach + i + h, reach + j:reach + j + w]
                         for i in range(-reach, reach + 1) for j in range(-reach, reach + 1) if i or j], axis=0)
        peaks = np.argwhere((rise >= around) & warm)
        for r, c in sorted(peaks.tolist(), key=lambda p: -rise[p[0], p[1]]):
            if len(self.spots) >= MOST_SPOTS:
                return
            if any(self._same(rise, (r, c), s) for s in self.spots):
                continue
            v = float(rise[r, c])
            n = next(i for i in range(1, MOST_SPOTS + 2) if all(s["n"] != i for s in self.spots))
            self.spots.append({"n": n, "r": r, "c": c, "t": float(self.warm_since[r, c]), "early": [(t, v)], "rise": v, "top": v, "rate": 0.0})

    def _same(self, rise: np.ndarray, at: tuple[int, int], spot: dict) -> bool:
        """Whether a peak is a part of a spot that is known: near it, or joined to it without a real dip between."""
        r, c = at
        far = math.hypot(r - spot["r"], c - spot["c"])
        if far < max(2.5, rise.shape[1] / 14):
            return True
        n = int(far * 2) + 2
        rows = np.linspace(r, spot["r"], n).round().astype(int)
        cols = np.linspace(c, spot["c"], n).round().astype(int)
        lowest = float(rise[rows, cols].min())
        return lowest > 0.7 * min(float(rise[r, c]), float(rise[spot["r"], spot["c"]]))

    @staticmethod
    def _follow(spot: dict, rise: np.ndarray, t: float) -> None:
        h, w = rise.shape
        r0, c0 = max(0, spot["r"] - 1), max(0, spot["c"] - 1)
        near = rise[r0:min(h, spot["r"] + 2), c0:min(w, spot["c"] + 2)]
        spot["rise"] = float(near.max())
        spot["top"] = max(spot["top"], spot["rise"])
        if t - spot["t"] <= RATE_TIME:
            spot["early"].append((t, spot["rise"]))
            if len(spot["early"]) >= 3:
                ts, vs = np.array(spot["early"]).T
                ts = ts - ts.mean()
                if float((ts ** 2).sum()) > 0:
                    spot["rate"] = max(0.0, float((ts * vs).sum() / (ts ** 2).sum()))

    # What it says ----------------------------------------------------------------------------

    def seconds(self) -> float:
        return max(0.0, self.now - self.zero) if self.zero else 0.0

    def ranked(self) -> list[dict]:
        """The spots in the order they warmed up: by when each passed the threshold, and by speed when that was together."""
        if self.base is None or self.rise is None:
            return []
        h, w = self.base.shape
        most = max((s["rise"] for s in self.spots), default=0.0)
        out = [{"n": s["n"], "x": round((s["c"] + 0.5) / w, 4), "y": round((s["r"] + 0.5) / h, 4), "after": round(max(0.0, s["t"] - self.zero), 1),
                "rise": round(s["rise"], 1), "top": round(s["top"], 1), "rate": round(s["rate"], 2), "minor": s["rise"] < max(1.5, MINOR * most) and s["rise"] < most,
                "v": round(float(self.base[s["r"], s["c"]]) + s["rise"], 1)} for s in self.spots]
        out.sort(key=lambda s: (s["minor"], int(s["after"] / 0.6), -s["rate"]))
        for i, s in enumerate(out):
            s["order"] = i + 1
        return out

    def verdict(self) -> dict:
        """{"title", "text", "tone", "first": the order number of the spot to look at, or 0}."""
        said = lambda title, text, tone="", first=0: {"title": title, "text": text, "tone": tone, "first": first}  # noqa: E731
        if self.state == "aim":
            return said("Take a picture of the board while it is cold", "Unpowered, and rested for a few minutes if it was on. Fill the picture with it, and stand the camera so that nothing moves.")
        if self.state == "cold":
            return said("Hold still", "Taking the cold picture. Keep your hands and tools out of the way.")
        if self.moved:
            return said("Start again", self.moved, "warn")
        if self.hand:
            return said("Something warm is in the picture", "A hand, perhaps. Take it out: nothing is counted while it is there.", "warn")
        spots, s = self.ranked(), self.seconds()
        if self.state == "wait":
            return said("Now power the board", (self.uneasy + " " if self.uneasy else "") + "It starts by itself when something warms up. Tap Power Is On at the same moment for exact times.",
                        "warn" if self.uneasy else "ok")
        if not spots:
            if self.state == "run" and s < QUIET:
                return said("Nothing is warming up yet", f"{s:.0f} s since the power came on. A hard short shows within a few seconds.")
            return said("Nothing warmed up", "No point rose by more than a degree. Check that the board draws current at all. If it does, the heat is on the "
                        "other side, under a connector or a shield, or in a shiny part: those hide from this camera. Turn the board over and try again.", "warn")
        first = spots[0]
        later = [x for x in spots[1:] if not x["minor"]]
        gap = later[0]["after"] - first["after"] if later else math.inf
        faster = first["rate"] / max(0.05, max((x["rate"] for x in later), default=0.05))
        certain = self.state == "done" or s - first["after"] > SETTLED
        if not certain and not later and s - first["after"] < 6:
            return said("One place is warming up", "Wait a little to see what follows.", "heat", 1)
        slow = first["rate"] < 0.15
        if not later:
            if slow:
                return said("One place warms up, slowly", "Slow and alone is what a working regulator or a loaded resistor does. A short is faster than this.", "ok", 1)
            return said("Look at number 1 first", "It is the only thing that warms up, and it does so fast. That is what a shorted part looks like, or a part that feeds a "
                        "short further on. Check it, and what it supplies, with a meter.", "bad", 1)
        if (faster > 2.5 or gap > 3.0 and faster > 1.8) and not slow:
            return said("Look at number 1 first", f"It warmed up {'first, and ' if gap > 0.3 else ''}{faster:.0f} times as fast as anything else." if faster < 20 else
                        "It warmed up first, and far faster than anything else.", "bad", 1)
        if len(later) >= 2:
            return said("Several parts warm up together", "No one of them stands out, which is what a board at work looks like. Compare it with a good board of the same "
                        "kind: save this, and do the same with that one.", "ok")
        return said("Two places warm up alike", "Neither is clearly first. One may feed the other: check the one that supplies the other.", "warn", 1)

    def view(self) -> dict:
        part = 0.0
        if self.state == "cold" and self.began:
            part = min(1.0, (self.now - self.began) / COLD_TIME)
        return {"state": self.state, "part": round(part, 2), "seconds": round(self.seconds(), 1), "spots": self.ranked(), "verdict": self.verdict(),
                "told": self.told, "auto": self.state in ("run", "done") and not self.told and bool(self.zero)}
