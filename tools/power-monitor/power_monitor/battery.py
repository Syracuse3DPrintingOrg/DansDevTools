"""How long a battery has left, from its own readings.

Two ways, and the page says which one it used:

- By charge: the amp-hours taken since it was full, against its capacity. The
  better one, and the only one that is right while the voltage is flat.
- By voltage: how fast the voltage falls now, down to the voltage it is empty
  at. Every chemistry falls faster near the end, so this is the most it can be.

The shorter of the two is given. All of it is arithmetic on lists, so the tests
can hand it a discharge.
"""

from __future__ import annotations

from .history import usual_step

FLOOR = 0.02        # amps under which a battery is resting: the offset of a shunt monitor, not a load
WINDOW = 900.0      # the drain and the slope are judged on this long


def net_charge(amps: list[list[float]], since: float) -> float:
    """Amp-hours that left the battery since a time (discharge positive). Times nobody read are not guessed at."""
    points = [p for p in amps if p[0] >= since]
    limit = max(300.0, 3 * usual_step([p[0] for p in points]))
    ah = 0.0
    for (t0, a0), (t1, a1) in zip(points, points[1:]):
        if 0 < t1 - t0 <= limit:
            ah += (a0 + a1) / 2 * (t1 - t0) / 3600
    return ah


def slope(points: list[list[float]]) -> float | None:
    """Least squares, per second. None when there is too little to go on."""
    n = len(points)
    if n < 10 or points[-1][0] - points[0][0] < 300:
        return None
    t0 = points[0][0]
    mt = sum(p[0] - t0 for p in points) / n
    mv = sum(p[1] for p in points) / n
    top = sum((p[0] - t0 - mt) * (p[1] - mv) for p in points)
    under = sum((p[0] - t0 - mt) ** 2 for p in points)
    return top / under if under else None


def started(amps: list[list[float]]) -> float | None:
    """When the discharge under way began: back from now until the battery rested, charged, or was not read."""
    if not amps or amps[-1][1] < FLOOR:
        return None
    limit = max(300.0, 5 * usual_step([p[0] for p in amps]))
    at, rested = amps[-1][0], 0.0
    for (t0, a0), (t1, _a1) in zip(reversed(amps[:-1]), reversed(amps[1:])):
        if t1 - t0 > limit:
            break
        if a0 < FLOOR:
            rested += t1 - t0
            if rested > 120:        # a load that pauses for a moment has not ended the discharge
                break
        else:
            rested, at = 0.0, t0
    return at


def estimate(cfg: dict, volts: list[list[float]], amps: list[list[float]], now: float) -> dict:
    """{"state", "left" (seconds), "by", "used", "percent", "since", "drain", "volts"}. amps: discharge positive."""
    out = {"state": "unknown", "left": None, "by": "", "used": None, "percent": None, "since": None, "drain": None,
           "volts": volts[-1][1] if volts else None, "empty": cfg["empty"], "capacity": cfg.get("capacity"), "gave": None}
    if not volts or now - volts[-1][0] > max(300.0, 5 * usual_step([v[0] for v in volts])):
        return out
    late = [a[1] for a in amps if a[0] >= amps[-1][0] - WINDOW] if amps else []
    now_amps = sum(a[1] for a in amps[-5:]) / len(amps[-5:]) if amps else None
    if out["volts"] <= cfg["empty"]:
        out["state"] = "empty"
    elif now_amps is None:
        out["state"] = "watching"      # a channel with a voltage only
    elif now_amps <= -FLOOR:
        out["state"] = "charging"
    elif now_amps < FLOOR:
        out["state"] = "resting"
    else:
        out["state"] = "discharging"
    out["since"] = started(amps) if out["state"] in ("discharging", "empty") else None
    full, capacity = cfg.get("full_at"), cfg.get("capacity")
    if full is not None and amps:
        out["used"] = max(0.0, net_charge(amps, full))
        if capacity:
            out["percent"] = max(0.0, min(100.0, 100 * (1 - out["used"] / capacity)))
        if out["state"] == "empty":
            out["gave"] = out["used"]
    elif out["since"] is not None:
        out["used"] = max(0.0, net_charge(amps, out["since"]))
    if out["state"] not in ("discharging", "watching"):
        return out
    ways = []
    if out["state"] == "discharging":
        since = max(out["since"] or 0, amps[-1][0] - WINDOW)
        load = [a[1] for a in amps if a[0] >= since] or late
        out["drain"] = sum(load) / len(load)
        if out["percent"] is not None and out["drain"] > 0:
            ways.append((max(0.0, capacity - out["used"]) / out["drain"] * 3600, "charge"))
    # The first minutes under a new load are the voltage settling, not the battery running down.
    begin = max((out["since"] or 0) + 120, volts[-1][0] - 2 * WINDOW)
    fall = slope([v for v in volts if v[0] >= begin])
    if fall is not None and fall < -1e-7:
        ways.append(((out["volts"] - cfg["empty"]) / -fall, "voltage"))
    if ways:
        left, out["by"] = min(ways)
        out["left"] = min(left, 30 * 86400)
    return out
