"""What every channel is doing now, in words, answered from memory.

The poller tells this module about each reading. It keeps the last quarter
hour of every channel's main reading, notices a load coming on, and knows what
a channel usually draws, so the first page can say "Higher than usual" instead
of leaving a person to work it out. Nothing here waits for a device or a disk
while a page is asking.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from . import battery as bat
from .channels import origin
from .words import amount, limit, plain, reading_name, source_line, span

BUCKET = 10.0          # seconds a point on a card's line stands for
KEEP = 90              # points: a quarter of an hour
FAST = 0.35            # a channel read at least this often can catch the first second of a load
METERED = ("ina2xx", "ads1115-ct", "shelly", "tasmota", "esphome", "kasa", "homeassistant", "mqtt", "demo")
ICONS = {"ina2xx": "chip", "ads1115-ct": "sensor", "modbus": "bus", "sunspec": "sun", "vedirect": "battery", "scpi": "sliders",
         "shelly": "plug", "tasmota": "plug", "esphome": "plug", "kasa": "plug", "iotawatt": "gauge", "nut": "ups",
         "homeassistant": "plug", "mqtt": "cloud", "usbtester": "usb", "dmm": "gauge", "eload": "battery"}


DEMO_ICONS = {"tester": "usb", "meter": "gauge", "cell": "battery"}


def icon_of(cfg: dict, cell: bool, supply: bool) -> str:
    if cfg.get("kind") in DEMO_ICONS:
        return DEMO_ICONS[cfg["kind"]]
    if cell or cfg.get("kind") == "battery":
        return "battery"
    return "sliders" if supply else ICONS.get(cfg["type"], "plug")


def pick_main(cfg: dict, values: dict, supply: bool = False, cell: dict | None = None) -> list[str]:
    """The channel's readings with the one that matters first, then the ones that go beside it."""
    if cell:
        first = [k for k in (cell["volts"], cell["amps"], "power", "soc") if k in values]
    elif "function" in values:                    # a multimeter: the one thing it is set to
        return list(values)[:1] + [k for k in values if k != "function" and k != list(values)[0]]
    elif cfg["type"] == "nut":
        first = [k for k in ("soc", "load", "runtime", "power", "input-voltage") if k in values]
    elif supply:
        first = [k for k in ("voltage", "current", "power") if k in values]
    else:
        first = [k for k in ("power", "voltage", "current") if k in values]
    order = ("power", "current", "voltage", "soc", "temperature", "energy")
    rest = sorted((k for k, v in values.items() if k not in first and v["measure"] in order),
                  key=lambda k: (order.index(values[k]["measure"]), list(values).index(k)))
    if not first or (not cell and cfg["type"] != "nut" and not supply and "power" not in first):
        powers = [k for k in rest if values[k]["measure"] == "power"]
        first = powers[:1] + first
        rest = [k for k in rest if k not in first]
    return list(dict.fromkeys(first + rest + [k for k in values if values[k]["measure"] not in ("state", "setpoint", "other")]))


class Channel:
    """What is remembered of one channel between readings."""

    def __init__(self) -> None:
        self.main = ""
        self.trace: deque = deque(maxlen=KEEP)            # [bucket, total, count]
        self.recent: deque = deque(maxlen=8)
        self.answered = False                             # since the tool started
        self.failing: float | None = None
        self.last_seen: float | None = None               # from the log, for one that has not answered yet
        self.on_at: float | None = None
        self.on_from = 0.0
        self.peak: float | None = None
        self.catching: float | None = None
        self.inrush: dict | None = None
        self.usual: tuple[float, float] | None = None
        self.usual_at: float | None = None
        self.today: float | None = None
        self.battery: dict | None = None

    def add(self, t: float, v: float) -> None:
        k = int(t // BUCKET)
        if self.trace and self.trace[-1][0] == k:
            self.trace[-1][1] += v
            self.trace[-1][2] += 1
        elif not self.trace or k > self.trace[-1][0]:
            self.trace.append([k, v, 1])

    def points(self, now: float, interval: float) -> list[float | None]:
        """The last quarter hour in equal steps. A slow channel's reading stands until its next one is due."""
        have = {k: total / n for k, total, n in self.trace}
        end, hold = int(now // BUCKET), max(1, int(interval * 2.5 // BUCKET))
        out: list[float | None] = []
        for k in range(end - KEEP + 1, end + 1):
            v = have.get(k)
            if v is None:
                v = next((have[k - i] for i in range(1, hold + 1) if k - i in have), None)
            out.append(None if v is None else float(f"{v:.5g}"))
        return out

    def average(self, now: float, seconds: float) -> float | None:
        rows = [(total, n) for k, total, n in self.trace if (k + 1) * BUCKET > now - seconds]
        n = sum(r[1] for r in rows)
        return sum(r[0] for r in rows) / n if n else None


class Live:
    def __init__(self, poller, history, settings) -> None:
        self.poller, self.history, self.settings = poller, history, settings
        self.lock = threading.RLock()
        self.channels: dict[str, Channel] = {}
        self.notes: dict[str, dict] = {}                  # alerts other parts raise: {id: {"title", "text", "tone"}}
        self.started = time.time()

    def channel(self, cid: str) -> Channel:
        with self.lock:
            return self.channels.setdefault(cid, Channel())

    # Each reading ---------------------------------------------------------------------

    @staticmethod
    def floor(run) -> float:
        """Under this a reading is nothing: a meter's own offset."""
        unit = run.reading["values"].get(run.main, {}).get("unit", "") if getattr(run, "main", "") else ""
        if unit == "A":
            return 0.02
        return 0.1 if run.cfg["type"] in ("ina2xx", "scpi", "usbtester", "eload") or run.cfg.get("kind") in DEMO_ICONS else 1.0

    def heard(self, run, now: float, ok: bool) -> None:
        cid = run.cfg["id"]
        c = self.channel(cid)
        if not ok:
            c.failing = c.failing or now
            return
        values = run.reading["values"]
        keys = pick_main(run.cfg, values, getattr(run.driver, "is_supply", False), self.settings.battery.get(cid))
        main = keys[0] if keys else ""
        with self.lock:
            c.answered, c.failing, c.last_seen = True, None, now
            if main != c.main:
                c.main = main
                c.trace.clear()
                c.recent.clear()
                self._seed(c, cid, now)
            run.main = main
            v = values.get(main, {}).get("value") if main else None
            if v is None:
                return
            c.add(now, v)
            self._load_on(run, c, now, v, values[main]["unit"])
            c.recent.append(v)

    def _seed(self, c: Channel, cid: str, now: float) -> None:
        """The quarter hour before the tool was restarted, from the log."""
        if not c.main:
            return
        for t, v in self.history.recent(f"{cid}.{c.main}", now - KEEP * BUCKET, now - 0.001):
            c.add(t, v)

    def _load_on(self, run, c: Channel, now: float, v: float, unit: str) -> None:
        if unit not in ("W", "A"):
            return
        fast = run.cfg["interval"] <= FAST
        if c.catching is not None:
            if now <= c.catching:
                c.peak = max(c.peak or v, v)
                return
            c.catching = None
            c.inrush = {"at": c.on_at, "peak": c.peak, "settled": v, "unit": unit}
            self.poller.log.add_event(run.cfg["id"], "load-on", {"from": c.on_from, "peak": c.peak, "settled": v, "unit": unit}, c.on_at)
            return
        if len(c.recent) < 3:
            return
        quiet = sum(list(c.recent)[-3:]) / 3
        if v > quiet + max(2 * self.floor(run), 0.3 * abs(quiet)) and now - (c.on_at or 0) > 30:
            c.on_at, c.on_from, c.peak, c.inrush = now, quiet, v, None
            if fast:
                c.catching = now + 1.0
        elif c.on_at and now - c.on_at <= 5:
            c.peak = max(c.peak or v, v)

    # Now and then ----------------------------------------------------------------------

    def slow(self, now: float | None = None) -> None:
        """What needs the log: what is usual, today's energy, how long a battery has. Every minute, off the page's path."""
        now = now or time.time()
        midnight = time.mktime((*time.localtime(now)[:3], 0, 0, 0, 0, 0, -1))
        names = self.history.series()
        for run in list(self.poller.runs.values()):
            cid = run.cfg["id"]
            c = self.channel(cid)
            if c.last_seen is None:
                mine = [n for n in names if n.startswith(cid + ".")]
                c.last_seen = max((t for t in (self.history.last(n) for n in mine) if t), default=None)
            unit = run.reading["values"].get(c.main, {}).get("unit")
            if c.main and unit in ("W", "A") and not getattr(run.driver, "gear", "") and (c.usual_at is None or now - c.usual_at > 600):      # a week of minutes to sort
                c.usual_at = now
                c.usual = self.history.usual(f"{cid}.{c.main}", now)
            c.today = None
            if c.main and unit == "W":
                got = self.history.stats(f"{cid}.{c.main}", midnight, now)
                c.today = got.get("sum")
            cell = self.settings.battery.get(cid)
            c.battery = self.cell(cid, cell, now) if cell else None
        for cid in [k for k in self.channels if k not in self.poller.runs]:
            self.channels.pop(cid, None)

    def cell(self, cid: str, cfg: dict, now: float) -> dict:
        """A battery's estimate: the current from as far back as it was full, or half a day; the voltage of the last hour, finely."""
        full = cfg.get("full_at")
        lo = max(now - 14 * 86400, min(now if full is None else full, now - 43200))
        volts = [[r[0], r[1]] for r in self.history.rows(f"{cid}.{cfg['volts']}", now - 3600, now, 800)]
        amps = [[r[0], r[1]] for r in self.history.rows(f"{cid}.{cfg['amps']}", lo, now, 3000)] if cfg["amps"] else []
        if cfg["reverse"]:
            amps = [[t, -a] for t, a in amps]
        return bat.estimate(cfg, volts, amps, now)

    # For the page -----------------------------------------------------------------------

    def fresh(self, run, now: float) -> bool:
        return run.status == "ok" and run.updated is not None and now - run.updated < max(15.0, 3 * run.cfg["interval"])

    def counted(self, run) -> bool:
        """Whether this channel's watts belong in the total: what is drawn, not what is made or passed on."""
        said = self.settings.total.get(run.cfg["id"])
        if said is not None:
            return said
        kind = run.cfg["type"]
        if kind == "modbus":
            return self.poller.maps.get(run.cfg["map"], {}).get("kind") == "meter"
        return kind in METERED and run.cfg["id"] not in self.settings.battery and run.cfg.get("kind", "load") == "load"

    def state(self, run, c: Channel, now: float) -> dict:
        """{"chip", "tone", "says", "todo", "fix"}: how it is, and what stands out about it."""
        cfg, values = run.cfg, run.reading["values"]
        if not cfg["enabled"]:
            return {"chip": "Paused", "tone": "", "says": "Not being read. Resume it to go on.", "todo": "", "fix": "resume"}
        if run.status == "waiting":
            said = plain(cfg, run.error) if run.error else {"text": "Waiting for the first reading.", "todo": "", "fix": ""}
            return {"chip": "Waiting", "tone": "warn", "says": said["text"], "todo": said["todo"], "fix": said["fix"]}
        if run.status == "error":
            said = plain(cfg, run.error)
            since = c.last_seen if c.last_seen else None
            if since:
                said["text"] += f" The last reading was {span(now - since)} ago."
            return {"chip": "Not Answering", "tone": "bad", "says": said["text"], "todo": said["todo"], "fix": said["fix"]}
        chip = "Simulated" if cfg["type"] == "demo" else "Live"
        out = {"chip": chip, "tone": "power" if cfg["type"] == "demo" else "ok", "says": "", "todo": "", "fix": ""}
        if not self.fresh(run, now):
            return {**out, "chip": "Late", "tone": "warn", "says": f"The last reading was {span(now - (run.updated or now))} ago."}
        prefix = cfg["id"] + "."
        for series, a in list(self.poller.alarms.active.items()):
            if series.startswith(prefix):
                item = values.get(series[len(prefix):], {})
                side = "Over" if a["side"] == "above" else "Under"
                what = "" if series == prefix + c.main else f"{reading_name(series[len(prefix):])}: "
                return {**out, "tone": "bad", "chip": "Simulated Alarm" if cfg["type"] == "demo" else "Alarm",
                        "says": f"{what}{side.lower() if what else side} its {limit(a['limit'], item.get('unit', ''))} limit for {span(now - a['since'])}."}
        if run.reading["faults"]:
            fault = run.reading["faults"][0]
            said = plain(cfg, fault)["text"] if " is unavailable" in fault or " is unknown" in fault else f"It reports: {fault}."
            return {**out, "tone": "warn", "chip": "Fault" if chip == "Live" else chip, "says": said}
        out["says"] = self._stands_out(run, c, now)
        return out

    def _stands_out(self, run, c: Channel, now: float) -> str:
        values, item = run.reading["values"], run.reading["values"].get(c.main)
        cell = c.battery
        if cell and cell["state"] != "unknown":
            if cell["left"] is not None:
                return f"About {span(cell['left'])} left" + (f" at {amount(cell['drain'], 'A')}." if cell["drain"] else ".")
            return {"empty": "At its empty voltage. Take the load off.", "charging": "Charging.", "resting": "Resting, nothing is drawn from it.",
                    "discharging": "Discharging. Time left shows after a few minutes."}.get(cell["state"], "")
        gear = getattr(run.driver, "gear", "")
        if gear == "dmm":
            held = " It is on HOLD." if run.reading["info"].get("hold") else ""
            return f"Set to {values['function']['text']}." + (held if item and item["value"] is not None else f" {item['text'] if item else 'No reading'}.")
        if not item or item["value"] is None:
            return "It answers, but has no number to show."
        volts = values.get("voltage", {}).get("value")
        if getattr(run.driver, "is_supply", False):
            on = next((values[k]["value"] for k in ("output", "output_enable") if k in values), None)
            return "" if on is None else "The output is on." if on else "The output is off."
        if item["unit"] not in ("W", "A"):
            runtime = values.get("runtime", {}).get("value")
            if runtime is not None:
                return f"It says it can run for {span(runtime)}."
            return ""
        if gear == "usbtester" and (volts or 0) < 3:
            return "Nothing is plugged into the tester."
        if gear == "eload":
            return "The load is on." if values.get("output", {}).get("value") else "The load is off."
        if volts == 0 and item["value"] == 0:
            return "Reads 0 V: nothing feeds it, or its meter is off."
        floor = self.floor(run)
        v = c.average(now, 60)
        v = item["value"] if v is None else v
        if c.on_at and now - c.on_at < 60 and item["value"] > floor:
            return f"A load came on {span(now - c.on_at)} ago, peak {amount(c.peak, item['unit'])}."
        if c.usual:
            low, high = c.usual
            if v > high * 1.3 and v > high + 5 * floor:
                return f"Higher than usual. It mostly reads {amount(low, item['unit'])} to {amount(high, item['unit'])}."
            if low > 5 * floor and v < low * 0.7:
                return f"Lower than usual. It mostly reads {amount(low, item['unit'])} to {amount(high, item['unit'])}."
        if abs(v) < floor:
            return "Nothing is drawing power."
        band = [total / n for k, total, n in c.trace if (k + 1) * BUCKET > now - 300]
        if len(band) >= 12:
            low, high = min(band), max(band)
            if high - low <= max(0.06 * abs(high), 2 * floor):
                return "Steady for the last 5 min."
            return f"Between {amount(low, item['unit'])} and {amount(high, item['unit'])} in the last 5 min."
        return ""

    def card(self, run, now: float) -> dict:
        cfg = run.cfg
        cid = cfg["id"]
        c = self.channel(cid)
        values = run.reading["values"]
        supply = bool(getattr(run.driver, "is_supply", False))
        keys = pick_main(cfg, values, supply, self.settings.battery.get(cid))
        fresh = self.fresh(run, now)
        read = [{"key": k, "name": reading_name(k), "value": values[k]["value"], "unit": values[k]["unit"], "text": values[k]["text"],
                 "measure": values[k]["measure"]} for k in [*keys, *(k for k in values if k not in keys)]]
        prefix = cid + "."
        return {"id": cid, "title": cfg["title"], "type": cfg["type"], "icon": icon_of(cfg, cid in self.settings.battery, supply),
                "source": source_line(cfg, self.poller.maps), "address": origin(cfg), "enabled": cfg["enabled"], "status": run.status, "fresh": fresh,
                "main": c.main or (keys[0] if keys else ""), "readings": read, "updated": run.updated, "interval": cfg["interval"],
                "state": self.state(run, c, now), "spark": c.points(now, cfg["interval"]) if c.main else [],
                "supply": supply, "simulated": cfg["type"] == "demo", "counted": self.counted(run), "today": c.today,
                "battery": c.battery, "inrush": c.inrush, "burst": bool(getattr(run.driver, "burst", None)),
                "faults": [f for f in run.reading["faults"]][:8] if fresh else [],
                "alarms": sum(1 for s in self.poller.alarms.limits if s.startswith(prefix))}

    def in_total(self) -> list:
        """The channels added up. Simulated ones only when there is nothing else."""
        runs = [r for r in list(self.poller.runs.values()) if r.cfg["enabled"] and self.counted(r)]
        real = [r for r in runs if r.cfg["type"] != "demo"]
        return real or runs

    def total(self, now: float) -> dict:
        """{"watts", "n", "spark", "today", "silent"} across what is counted. watts is None when nothing measures power."""
        watts, n, today, silent = 0.0, 0, None, 0
        lines = []
        for run in self.in_total():
            c = self.channel(run.cfg["id"])
            item = run.reading["values"].get(c.main)
            if not self.fresh(run, now):
                silent += 1
                continue
            if not item or item["unit"] != "W" or item["value"] is None:
                continue
            watts += item["value"]
            n += 1
            lines.append(c.points(now, run.cfg["interval"]))
            if c.today is not None:
                today = (today or 0.0) + c.today
        spark = [None if all(v is None for v in at) else round(sum(v for v in at if v is not None), 3) for at in zip(*lines)] if lines else []
        return {"watts": round(watts, 3) if n else None, "n": n, "spark": spark, "today": today, "silent": silent}

    def headline(self, now: float, total: dict | None = None) -> dict:
        """The first page's answer to "What is it drawing?"."""
        runs = [r for r in list(self.poller.runs.values()) if r.cfg["enabled"]]
        total = total or self.total(now)
        silent = [r for r in runs if r.status == "error"]
        out = {"big": "", "text": "", "tone": "ok"}
        if not self.poller.runs:
            return {"big": "", "text": "No sources yet", "tone": ""}
        if not runs:
            return {"big": "", "text": "Every source is paused.", "tone": ""}
        if total["n"]:
            out["big"] = amount(total["watts"], "W")
            if total["n"] == 1:
                one = next(r for r in self.in_total() if self.fresh(r, now) and r.reading["values"].get(self.channel(r.cfg["id"]).main, {}).get("unit") == "W")
                out["text"] = f"Drawn by {one.cfg['title']}."
            else:
                out["text"] = f"Drawn by {total['n']} sources together."
        else:
            live = sum(1 for r in runs if self.fresh(r, now))
            out["text"] = f"{live} source{'' if live == 1 else 's'} answering." if live else "Nothing is answering."
        if silent:
            out["tone"] = "warn" if len(silent) < len(runs) else "bad"
            out["text"] += f" {silent[0].cfg['title']} is not answering." if len(silent) == 1 else f" {len(silent)} are not answering." if total["n"] or len(silent) < len(runs) else ""
        if self.poller.alarms.active:
            out["tone"] = "bad"
        return out

    def snapshot(self, now: float | None = None) -> dict:
        now = now or time.time()
        total = self.total(now)
        return {"now": now, "headline": self.headline(now, total), "total": total,
                "channels": [self.card(r, now) for r in list(self.poller.runs.values())]}

    # For the launcher -----------------------------------------------------------------------

    def alarm_words(self, series: str, a: dict, now: float) -> dict:
        cid, _, key = series.partition(".")
        run = self.poller.run(cid)
        title = run.cfg["title"] if run else cid
        unit = run.reading["values"].get(key, {}).get("unit", "") if run else ""
        side = "over" if a["side"] == "above" else "under"
        what = "" if key in ("power",) or (run and key == self.channel(cid).main) else f" {reading_name(key).lower()}"
        return {"series": series, "channel": cid, "title": f"{title}{what} is {side} {limit(a['limit'], unit)}",
                "text": f"{reading_name(key)} is {amount(a['value'], unit)}, {side} the limit for {span(now - a['since'])}."
                if run and self.fresh(run, now) else f"{reading_name(key)} was {amount(a['value'], unit)} when it last answered.",
                "since": a["since"], "value": a["value"], "limit": a["limit"], "side": a["side"], "unit": unit}

    def alerts(self, now: float) -> list[dict]:
        out = []
        for series, a in list(self.poller.alarms.active.items()):
            said = self.alarm_words(series, a, now)
            out.append({"id": f"alarm:{series}:{a['side']}", "title": said["title"], "text": said["text"], "tone": "bad"})
        for run in list(self.poller.runs.values()):
            cid = run.cfg["id"]
            c = self.channel(cid)
            # One that answered and stopped is news. One that never has since the start is on the Sources page.
            if run.cfg["enabled"] and c.answered and c.failing and now - c.failing > 60 and run.cfg["type"] != "demo":
                out.append({"id": f"silent:{cid}", "title": f"{run.cfg['title']} stopped answering", "text": plain(run.cfg, run.error)["text"], "tone": "warn"})
            if run.cfg["type"] == "nut" and self.fresh(run, now):
                out += [{"id": f"ups:{cid}:{f}", "title": f"{run.cfg['title']}: {f[:1].lower()}{f[1:]}", "text": self._stands_out(run, c, now),
                         "tone": "bad" if f == "Low battery" else "warn"} for f in run.reading["faults"][:3]]
            if c.battery and c.battery["state"] == "empty" and run.cfg["type"] != "demo":
                out.append({"id": f"empty:{cid}", "title": f"{run.cfg['title']} is empty", "text": f"{amount(c.battery['volts'], 'V')}. Take the load off.", "tone": "bad"})
        out += [{"id": k, **v} for k, v in list(self.notes.items())]
        return out[:10]

    def summary(self, now: float | None = None) -> dict:
        now = now or time.time()
        head, alerts = self.headline(now), self.alerts(now)
        runs = [r for r in list(self.poller.runs.values()) if r.cfg["enabled"]]
        silent = sum(1 for r in runs if r.status == "error")
        text = head["big"] or head["text"].rstrip(".")
        bad = len(self.poller.alarms.active)
        if bad:
            text += f", {bad} alarm{'' if bad == 1 else 's'}"
        elif head["big"] and silent:
            text += f", {silent} not answering"
        if all(r.cfg["type"] == "demo" for r in runs) and runs:
            text += " (simulated)"
        return {"text": text[:80], "tone": head["tone"], "badge": str(bad) if bad else "", "alerts": alerts}
