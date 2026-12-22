"""The bench: which analyzer is plugged in, the one thread that talks to it, and the sweep everyone looks at.

Nothing runs while no analyzer is connected: what is plugged in is looked up when a page asks. A connected analyzer
is let go 45 seconds after the last page stopped asking, with its own screen running and its settings as they were.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path

from benchkit import ports

from . import bands, cables, cal, instruments, measure, rf, usb
from .serialport import Port, PortError

log = logging.getLogger("antenna")
KEEP_CALS, KEEP_TRACES = 12, 100
IDENT = re.compile(r"^[0-9a-f]{12}$")
LOOK_EVERY = 1.5
SWEEP_FOR = 8.0        # seconds a sweep goes on after the last time a page asked for it
RELEASE = 45.0         # and how long the port is kept after that
TRY_AGAIN = 2.0        # after something its owner has to put right on its own screen
SEND_FOR = 12.0        # seconds the signal generator goes on without its page


class Refused(ValueError):
    """Something that cannot be done now, said to the person as it is."""


# The sweep ---------------------------------------------------------------------------------------

class Plan:
    """What to sweep and what for. Two plans with the same sweep share its data."""

    def __init__(self, page: str, start: int, stop: int, points: int, speed: str = "fast", average: int = 1, opts: dict | None = None, rbw: float | None = None, attenuate: int | None = None) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.page, self.start, self.stop, self.points, self.speed, self.average = page, start, stop, points, speed, average
        self.opts, self.rbw, self.attenuate = opts or {}, rbw, attenuate

    def sweep(self) -> tuple:
        return self.start, self.stop, self.points, self.speed, self.average, self.rbw, self.attenuate

    def about(self) -> dict:
        return {"id": self.id, "page": self.page, "start": self.start, "stop": self.stop, "points": self.points, "speed": self.speed, "average": self.average, "opts": self.opts,
                "rbw": self.rbw, "attenuate": self.attenuate}


class Live:
    """The data of a plan, filled piece by piece and then renewed piece by piece."""

    def __init__(self, plan: Plan, kind: str) -> None:
        self.plan, self.kind = plan, kind
        self.freqs: list[float] = [float(f) for f in rf.grid(plan.start, plan.stop, plan.points)]
        n = len(self.freqs)
        self.a: list = [None] * n              # S11, or level in dBm
        self.b: list = [None] * n              # S21
        self.low: list = [None] * n            # held: the least and most that came back
        self.high: list = [None] * n
        self.low2: list = [None] * n
        self.high2: list = [None] * n
        self.filled, self.count, self.outside, self.cal = 0, 0, 0, {"use": "none"}
        self.began, self.at = time.time(), 0.0

    def put(self, at: int, freqs: list[float], a: list, b: list | None) -> None:
        n, k = max(1, self.plan.average), self.count
        for i, f in enumerate(freqs):
            j = at + i
            x, y = a[i], b[i] if b else None
            if self.a[j] is not None and n > 1:
                w = min(n, k + 1)
                x = self.a[j] + (x - self.a[j]) / w
                y = self.b[j] + (y - self.b[j]) / w if y is not None else None
            self.freqs[j], self.a[j], self.b[j] = f, x, y
            m = abs(x) if self.kind == "vna" else x
            self.low[j] = m if self.low[j] is None else min(self.low[j], m)
            self.high[j] = m if self.high[j] is None else max(self.high[j], m)
            if y is not None:
                g = abs(y)
                self.low2[j] = g if self.low2[j] is None else min(self.low2[j], g)
                self.high2[j] = g if self.high2[j] is None else max(self.high2[j], g)
        self.filled = max(self.filled, at + len(freqs))
        self.at = time.time()

    def clear_held(self) -> None:
        n = len(self.freqs)
        self.low, self.high, self.low2, self.high2 = [None] * n, [None] * n, [None] * n, [None] * n

    @property
    def whole(self) -> bool:
        return self.filled >= len(self.freqs)


def pieces(points: int, most: int) -> list[tuple[int, int]]:
    """(first, count) of each scan: as few as possible, and all about the same size."""
    n = max(1, math.ceil(points / most))
    edges = [round(points * k / n) for k in range(n + 1)]
    return [(a, b - a) for a, b in zip(edges, edges[1:])]


class Job:
    """One thing to do between sweeps, for one caller who waits or looks back later."""

    def __init__(self, run, name: str = "") -> None:
        self.run, self.name, self.done = run, name, threading.Event()
        self.result, self.error = None, ""

    def wait(self, seconds: float):
        if not self.done.wait(seconds):
            raise Refused("The analyzer is still busy. Try again in a moment.")
        if self.error:
            raise Refused(self.error)
        return self.result


class Session(threading.Thread):
    """The only one that talks to an analyzer, from the opening of its port to the end."""

    def __init__(self, bench: "Bench", found: dict) -> None:
        super().__init__(name="analyzer", daemon=True)
        self.bench, self.found = bench, found
        self.cond, self.quit = threading.Condition(), threading.Event()
        self.state, self.problem, self.gone, self.closing = "connecting", "", False, False
        self.inst = None
        self.plan: Plan | None = None
        self.live: Live | None = None
        self.jobs: list[Job] = []
        self.seq, self.paused, self.battery, self.speed = 0, False, None, ""
        self.wanted = self.looked = time.monotonic()
        self.battery_at = self.sent_at = 0.0
        self.answered: tuple = ()

    # From other threads -------------------------------------------------------------------------

    def touch(self, looking: bool = False) -> None:
        self.wanted = time.monotonic()
        if looking:
            self.looked = self.wanted
            if self.plan and not self.paused:
                with self.cond:
                    self.cond.notify_all()

    def set_plan(self, plan: Plan) -> Plan:
        with self.cond:
            if self.plan and self.live and self.plan.sweep() == plan.sweep() and self.state == "ready":
                plan.id = self.plan.id if self.plan.page == plan.page else plan.id      # the same sweep: go on with its data
                self.plan = self.live.plan = plan
            else:
                self.plan, self.live = plan, Live(plan, self.inst.kind if self.inst else "vna")
            self.seq += 1
            self.paused = False
            self.touch()
            self.looked = self.wanted
            self.cond.notify_all()
        return plan

    def give(self, job: Job) -> Job:
        with self.cond:
            if self.state != "ready":
                raise Refused(self.problem or "The analyzer is not ready yet.")
            self.touch()
            self.jobs.append(job)
            self.cond.notify_all()
        return job

    def close(self, wait: float = 3.0) -> None:
        with self.cond:
            self.closing = True
            self.quit.set()
            self.cond.notify_all()
        if self is not threading.current_thread():
            self.join(wait)

    # The thread ----------------------------------------------------------------------------------

    def run(self) -> None:
        port = None
        try:
            port = Port(self.found["port"])
            self.inst = instruments.who(port, self.quit, self.found["serial"])
            with self.cond:
                self.state = "ready"
                if self.plan:
                    self.live = Live(self.plan, self.inst.kind)
                self.cond.notify_all()
            self._work()
        except instruments.Stopped:
            pass
        except (PortError, instruments.Unknown) as err:
            self.problem, self.gone = str(err), getattr(err, "gone", False)
        except Exception:
            log.exception("the analyzer's thread ended")
            self.problem = "The analyzer answered in a way this tool does not understand. Unplug it and plug it in again."
        finally:
            if port:
                if self.inst and not self.gone:
                    try:
                        self.inst.finish()
                    except (PortError, instruments.Stopped, instruments.Unknown, OSError):
                        pass
                port.close()
            with self.cond:
                self.state = "closed"
                left, self.jobs = self.jobs, []
                self.cond.notify_all()
            for job in left:
                job.error = self.problem or "The analyzer was let go before this was done. Try again."
                job.done.set()

    def _sweeping(self) -> bool:
        return bool(self.plan) and not self.paused and time.monotonic() - self.looked < SWEEP_FOR

    def _work(self) -> None:
        failures = 0
        while True:
            with self.cond:
                while not self.closing and not self.jobs and not self._sweeping():
                    if time.monotonic() - self.wanted > RELEASE:
                        return
                    if getattr(self.inst, "sending", False) and time.monotonic() - self.sent_at > SEND_FOR:
                        self.inst.quiet()                  # the page that turned it on is gone
                    self.cond.wait(1.0)
                if self.closing:
                    return
                job = self.jobs.pop(0) if self.jobs else None
            if job:
                try:
                    job.result = job.run(self.inst)
                except (PortError, instruments.Unknown, ValueError) as err:
                    job.error = str(err)
                    if getattr(err, "gone", False):
                        self.problem = job.error
                        raise
                except instruments.Stopped:
                    job.error = "Stopped."
                    raise
                except Exception:
                    log.exception("a job failed")
                    job.error = "That did not work. Try again."
                finally:
                    job.done.set()
                continue
            try:
                self._battery()
                self._sweep()
                failures = 0
            except PortError as err:
                failures += 1
                if err.gone or failures >= 3:
                    raise
                # A garbled answer: clear the line and go on. The same twice more is a real fault.
                shell = getattr(self.inst, "shell", None)
                if shell and not shell.sync():
                    raise
                if not shell:
                    self.inst.port.drain(0.1, 1.0)
                if "garbled" not in str(err) and "fewer" not in str(err) and "stopped" not in str(err):
                    # Something a person can put right, such as a keypad open on its screen: say it, and look again soon.
                    failures = 0
                    with self.cond:
                        if self.problem != str(err):
                            self.problem = str(err)
                            self.seq += 1
                            self.cond.notify_all()
                        self.cond.wait(TRY_AGAIN)

    def _battery(self) -> None:
        if time.monotonic() - self.battery_at > 60 or not self.battery_at:
            self.battery_at = time.monotonic()
            self.battery = self.inst.battery()

    def _sweep(self) -> None:
        """One pass over the plan, in as many scans as the analyzer needs."""
        plan, live, inst = self.plan, self.live, self.inst
        if live is None or live.plan is not plan:
            return
        use = None
        if inst.kind == "vna":
            if self.speed != plan.speed:
                inst.speed(plan.speed)
                self.speed = plan.speed
            use, about = self.bench.calibration_for(self, plan.start, plan.stop)
            inst.uncorrected(about["use"] != "own")
            if about != live.cal and live.filled:
                with self.cond:                            # another calibration: what was held or averaged before does not mix with it
                    live = self.live = Live(plan, inst.kind)
            live.cal = about
        else:
            inst.ready(plan.start, plan.stop, plan.rbw, plan.attenuate)
        grid = rf.grid(plan.start, plan.stop, plan.points)
        size = min(inst.most, 101) if plan.speed == "precise" else inst.most
        outside, todo = 0, pieces(plan.points, size)
        while todo:
            at, count = todo.pop(0)
            if count < 2:
                at, count = at - 1, 2
            try:
                got = inst.scan(grid[at], grid[at + count - 1], count)
            except instruments.Fewer as err:
                todo = [(a, n) for a, n in pieces(plan.points, err.most) if a + n > at]
                continue
            if inst.kind == "vna":
                freqs, a, b = got
                if use:
                    a, b, out = use.apply(freqs, a, b)
                    outside += out
            else:
                (freqs, a), b = got, None
            with self.cond:
                if self.live is not live or self.closing:
                    return
                live.put(at, freqs, a, b)
                if not todo:
                    live.count += 1
                    live.outside = outside
                self.problem = ""
                self.seq += 1
                self.cond.notify_all()
            if self.jobs or self.paused:
                return



# The guide through a calibration ------------------------------------------------------------------

class Guide:
    """A calibration being made: which standards are in, and what was said about the last."""

    def __init__(self, start: int, stop: int, points: int, kit: dict, slot: int | None, isolation: bool = False) -> None:
        self.start, self.stop, self.points, self.kit, self.slot, self.isolation = start, stop, points, kit, slot, isolation
        self.freqs = rf.grid(start, stop, points)
        self.raw: dict[str, list[complex]] = {}
        self.busy, self.part, self.said, self.begun = "", 0.0, None, time.time()

    def about(self) -> dict:
        return {"start": self.start, "stop": self.stop, "points": self.points, "kit": self.kit["name"], "slot": self.slot, "isolation": self.isolation, "done": [s for s in cal.STEPS if s in self.raw],
                "busy": self.busy, "part": round(self.part, 2), "said": self.said}


# The bench ------------------------------------------------------------------------------------------

class Bench:
    def __init__(self, state_dir: Path, sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev")) -> None:
        self.dir, self.sys_root, self.dev_root = state_dir, sys_root, dev_root
        for name in ("calibrations", "traces"):
            (state_dir / name).mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.sessions: dict[str, Session] = {}
        self.seen: list[dict] = []
        self.seen_at = -10.0
        self.failed: dict[str, tuple[float, str]] = {}
        self.off: set[str] = set()                     # let go on purpose: not opened again until somebody asks
        self.guide: Guide | None = None
        self.cals: dict[str, cal.Calibration] = {}
        self._load_cals()
        self.settings = {"use": "auto", "units": "metric", "kit": dict(cal.IDEAL), **self._read("settings.json")}

    def close(self) -> None:
        with self.lock:
            every = list(self.sessions.values())
        for s in every:
            s.close()

    # Files ------------------------------------------------------------------------------------------

    def _read(self, name: str) -> dict:
        try:
            got = json.loads((self.dir / name).read_text())
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, name: str, data: dict) -> None:
        tmp = self.dir / f"{name}.tmp"
        try:
            tmp.write_text(json.dumps(data))
            os.replace(tmp, self.dir / name)
        except OSError:
            raise Refused("This could not be kept: the device's storage may be full.") from None

    def set(self, **more) -> dict:
        with self.lock:
            self.settings.update(more)
            self._write("settings.json", self.settings)
            return self.settings

    def _load_cals(self) -> None:
        for path in (self.dir / "calibrations").glob("*.json"):
            try:
                c = cal.Calibration.load(json.loads(path.read_text()))
                c.id = path.stem
                self.cals[c.id] = c
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("a calibration could not be read: %s", path.name)

    # What is plugged in ------------------------------------------------------------------------------

    def look(self, fresh: bool = False) -> list[dict]:
        now = time.monotonic()
        with self.lock:
            if fresh or now - self.seen_at > LOOK_EVERY:
                self.seen, self.seen_at = usb.scan(self.sys_root, self.dev_root), now
                here = {d["id"] for d in self.seen}
                for ident, s in list(self.sessions.items()):
                    if s.state == "closed":
                        del self.sessions[ident]
                        if s.problem and not s.gone:
                            self.failed[ident] = (now, s.problem)
                    elif ident not in here:
                        s.gone = True
                        s.close(0)
                self.failed = {k: v for k, v in self.failed.items() if k in here}
                self.off &= here
            return self.seen

    def session(self, kind: str) -> Session | None:
        """The connected analyzer of a kind: "vna" or "sa"."""
        with self.lock:
            for s in self.sessions.values():
                if s.state == "ready" and s.inst.kind == kind:
                    return s
        return None

    def need(self, kind: str) -> Session:
        s = self.session(kind)
        if not s:
            raise Refused("The analyzer is not connected." if kind == "vna" else "The tinySA is not connected.")
        return s

    def state(self, need: str = "") -> dict:
        """What there is, opening what this page needs when it is certain what it is."""
        found = self.look()
        now = time.monotonic()
        out = {"devices": [], "vna": None, "sa": None}
        with self.lock:
            for d in found:
                s = self.sessions.get(d["id"])
                kind = "sa" if d["family"] == "sa" else "vna"
                by = "" if s else ports.holder(d["port"])
                bad = self.failed.get(d["id"])
                if not s and d["sure"] and not by and kind == need and d["id"] not in self.off and not self.session(kind) and (not bad or now - bad[0] > 10):
                    s = self.connect(d)
                if s and s.state == "ready" and s.inst.kind == need:
                    s.touch()
                row = {"id": d["id"], "name": d["name"], "usb": d["usb"], "kind": kind, "sure": d["sure"], "by": by, "problem": bad[1] if bad and not s else "", "state": "free"}
                if s:
                    row["state"] = s.state
                    if s.state == "ready":
                        row.update(self._about(s))
                        out[s.inst.kind] = row
                elif by:
                    row["state"] = "used"
                elif d["id"] in self.off:
                    row["state"] = "off"
                out["devices"].append(row)
        return out

    @staticmethod
    def _about(s: Session) -> dict:
        i = s.inst
        row = {"kind": i.kind, "model": i.model, "version": i.version, "low": i.low, "high": i.high, "most": i.most, "battery": s.battery, "limit": i.limit, "sure": True}
        if i.kind == "vna":
            row.update(own=i.own, keeps=isinstance(i, instruments.NanoVna), source=i.source)
        else:
            row.update(ultra=i.ultra, rbws=i.rbws, generator=i.gen, sending=i.sending)
        return row

    def connect(self, d: dict) -> Session:
        with self.lock:
            self.failed.pop(d["id"], None)
            self.off.discard(d["id"])
            s = self.sessions[d["id"]] = Session(self, d)
            s.start()
            return s

    def ask(self, ident: str) -> dict:
        """A person said to ask a port who it is."""
        d = next((x for x in self.look(True) if x["id"] == ident), None)
        if not d:
            raise Refused("That is not plugged in any more.")
        by = ports.holder(d["port"])
        if by:
            raise Refused(f"{by[:1].upper() + by[1:]} is using this port. Stop it there first.")
        with self.lock:
            s = self.sessions.get(ident)
            if not s or s.state == "closed":
                s = self.connect(d)
        until = time.monotonic() + 8
        with s.cond:
            while s.state == "connecting" and time.monotonic() < until:
                s.cond.wait(0.2)
        if s.state != "ready":
            raise Refused(s.problem or "It does not answer.")
        return self._about(s)

    def let_go(self) -> None:
        """Give the analyzers their own screens back, and leave them alone."""
        if self.guide and self.guide.busy:
            raise Refused("A standard is being measured. Wait for it to finish.")
        with self.lock:
            every = list(self.sessions.values())
            self.off |= set(self.sessions)
            self.guide = None
        for s in every:
            s.close()

    def summary(self) -> dict:
        """For the tile. Looks at nothing that costs time."""
        try:
            found = self.look()
        except OSError:
            found = []
        with self.lock:
            ready = [s for s in self.sessions.values() if s.state == "ready"]
        if any(getattr(s.inst, "sending", False) for s in ready):
            return {"text": "Signal generator is on", "tone": "warn"}
        if ready:
            s = ready[0]
            text = s.inst.model + (" connected" if s.battery is None else f", battery {s.battery:.1f} V")
            if s.battery is not None and s.battery < 3.4:
                return {"text": text, "tone": "warn", "alerts": [{"id": "analyzer-battery", "title": "Analyzer battery low", "text": f"{s.inst.model}: {s.battery:.2f} V. It charges from this device's USB.", "tone": "warn"}]}
            return {"text": text, "tone": "ok"}
        sure = [d for d in found if d["sure"]]
        if sure:
            return {"text": f"{sure[0]['name']} plugged in", "tone": "ok"}
        return {"text": "No analyzer plugged in", "tone": ""}

    # Calibration ------------------------------------------------------------------------------------

    def belongs(self, c: cal.Calibration, s: Session) -> bool:
        return c.model == s.inst.model and (not c.device or not s.inst.serial or c.device == s.inst.serial)

    def calibration_for(self, s: Session, start: int, stop: int) -> tuple[cal.Calibration | None, dict]:
        """The calibration to use for a range, and what to say about it."""
        want = self.settings.get("use", "auto")
        with self.lock:
            mine = [c for c in self.cals.values() if self.belongs(c, s)]
        if want == "none":
            return None, {"use": "none", "says": "Calibration is off."}
        if want == "own" and s.inst.own:
            return None, {"use": "own", "says": "The calibration inside the analyzer."}
        chosen = next((c for c in mine if c.id == want), None)
        if not chosen:
            whole = [c for c in mine if c.covers(start, stop)]
            if whole:                         # the closest fit has its points closest together
                chosen = min(whole, key=lambda c: (round(math.log2((c.stop - c.start) / max(1, stop - start) + 1)), -c.made))
            elif s.inst.own:
                return None, {"use": "own", "says": "The calibration inside the analyzer."}
            else:
                part = [c for c in mine if c.start < stop and c.stop > start]
                chosen = max(part, key=lambda c: (min(c.stop, stop) - max(c.start, start), c.made)) if part else None
        if not chosen:
            return None, {"use": "none", "says": "Not calibrated for this range."}
        about = {"use": "ours", "id": chosen.id, "name": chosen.name, "made": chosen.made, "start": chosen.start, "stop": chosen.stop, "two": chosen.two, "covers": chosen.covers(start, stop)}
        return chosen, about

    def list_cals(self) -> list[dict]:
        s = self.session("vna")
        with self.lock:
            return [{**c.about(), "mine": bool(s and self.belongs(c, s))} for c in sorted(self.cals.values(), key=lambda c: -c.made)]

    def begin(self, start: int, stop: int, points: int, kit: dict, slot: int | None = None, isolation: bool = False) -> dict:
        s = self.need("vna")
        if self.guide and self.guide.busy:
            raise Refused("A standard is being measured. Wait for it to finish.")
        i = s.inst
        if not i.low <= start < stop <= i.high:
            raise Refused(f"The {i.model} measures from {rf.hertz(i.low)} to {rf.hertz(i.high)}.")
        if slot is not None and not isinstance(i, instruments.NanoVna):
            raise Refused(f"The {i.model} cannot be given a calibration over USB. It is kept on this device.")
        s.paused = True
        self.guide = Guide(start, stop, points, kit, slot, isolation)
        if slot is not None:
            s.give(Job(lambda inst: inst.own_begin(start, stop), "own"))
        return self.guide.about()

    def step(self, step: str, sure: bool = False) -> dict:
        """Measure one standard, twice, and take it in if it can be what it should be."""
        g, s = self.guide, self.need("vna")
        if not g:
            raise Refused("Start a calibration first.")
        if g.busy:
            raise Refused("A standard is being measured. Wait for it to finish.")
        g.busy, g.part, g.said = step, 0.0, None
        before = max((c for c in self.cals.values() if self.belongs(c, s)), key=lambda c: c.made, default=None)

        def run(inst):
            try:
                if s.speed != "normal":
                    inst.speed("normal")
                    s.speed = "normal"
                inst.uncorrected(True)
                a, b = self._pass(inst, g, 0)
                a2, b2 = self._pass(inst, g, 1)
                said = cal.judge(step, a, b, g.raw, a2, before, g.freqs)
                if said["kind"] == "refuse" or (said["kind"] == "ask" and not sure):
                    g.said = {**said, "step": step}
                    return
                mean = [(x + y) / 2 for x, y in zip(a, a2)]
                mean2 = [(x + y) / 2 for x, y in zip(b, b2)]
                if step == "thru":
                    g.raw["thru"], g.raw["thru_s11"] = mean2, mean
                elif step == "isolation":
                    g.raw["isolation"] = mean2
                else:
                    g.raw[step] = mean
                    if step == "load":
                        g.raw["load_s21"] = mean2
                if g.slot is not None:
                    inst.own_step(step)
                g.said = {"ok": True, "kind": "", "says": "", "step": step}
            except (PortError, instruments.Unknown) as err:
                g.said = {"ok": False, "kind": "refuse", "says": str(err), "step": step}
                raise
            finally:
                g.busy = ""
        try:
            s.give(Job(run, "calibrate"))
        except Refused:
            g.busy = ""
            raise
        return g.about()

    def _pass(self, inst, g: Guide, half: int) -> tuple[list[complex], list[complex]]:
        a: list[complex] = []
        b: list[complex] = []
        most = inst.most
        while len(a) < g.points:
            todo = pieces(g.points, most)
            at, count = next((p, n) for p, n in todo if p + n > len(a))
            try:
                _, x, y = inst.scan(g.freqs[at], g.freqs[at + count - 1], count)
            except instruments.Fewer as err:
                most, a, b = err.most, [], []
                continue
            a, b = a[:at] + x, b[:at] + y
            g.part = (half + len(a) / g.points) / 2
        return a, b

    def finish(self, name: str) -> dict:
        g, s = self.guide, self.need("vna")
        if not g or g.busy or not all(k in g.raw for k in cal.NEEDED):
            raise Refused("The open, the short and the load all have to be measured first.")
        raw = {k: v for k, v in g.raw.items() if k != "load_s21"}
        ident = uuid.uuid4().hex[:12]
        try:
            c = cal.Calibration(g.freqs, raw, g.kit, id=ident, name=name, made=time.time(), device=s.inst.serial, model=s.inst.model, breaks=s.inst.breaks)
        except ValueError:
            raise Refused("The three standards read alike, so nothing can be worked out from them. Start again.") from None
        if g.slot is not None:
            s.give(Job(lambda inst: inst.own_done(g.slot), "own")).wait(20)
        self._write(f"calibrations/{ident}.json", c.dump())
        with self.lock:
            self.cals[ident] = c
            old = sorted(self.cals.values(), key=lambda x: -x.made)[KEEP_CALS:]
            for x in old:
                self.cals.pop(x.id, None)
                (self.dir / f"calibrations/{x.id}.json").unlink(missing_ok=True)
        if self.settings.get("use") not in ("auto",):
            self.set(use="auto")
        self.guide = None
        s.speed = ""
        return c.about()

    def cancel(self) -> None:
        if self.guide and self.guide.busy:
            raise Refused("A standard is being measured. Wait for it to finish.")
        self.guide = None
        s = self.session("vna")
        if s:
            s.speed = ""

    def forget_cal(self, ident: str) -> None:
        with self.lock:
            if not IDENT.match(ident) or not self.cals.pop(ident, None):
                raise Refused("That calibration is gone already.")
            (self.dir / f"calibrations/{ident}.json").unlink(missing_ok=True)
            if self.settings.get("use") == ident:
                self.set(use="auto")

    def check(self, ident: str, step: str) -> dict:
        s = self.need("vna")
        with self.lock:
            c = self.cals.get(ident)
        if not c:
            raise Refused("That calibration is gone.")
        if not self.belongs(c, s):
            raise Refused(f"That calibration was made with another analyzer ({c.model}).")

        def run(inst):
            inst.uncorrected(True)
            f, a, b = inst.scan(c.start, c.stop, min(inst.most, 101))
            return cal.check(c, step, f, a, b)
        return s.give(Job(run, "check")).wait(14)

    # Sweeps -------------------------------------------------------------------------------------------

    def plan(self, plan: Plan, kind: str = "vna") -> dict:
        s = self.need(kind)
        i = s.inst
        if not i.low * 0.999 <= plan.start < plan.stop <= i.high * 1.0001:
            raise Refused(f"The {i.model} measures from {rf.hertz(i.low)} to {rf.hertz(i.high)}.")
        if kind == "vna" and self.guide and (self.guide.busy or self.guide.raw):
            raise Refused("A calibration is under way. Finish it or stop it first.")
        if kind == "sa":
            i.plug(plan.start, plan.stop)
            if i.sending:
                raise Refused("The signal generator is on. Turn it off first.")
        self.guide = None if kind == "vna" else self.guide
        plan.start, plan.stop = max(plan.start, i.low), min(plan.stop, i.high)
        return s.set_plan(plan).about()

    def wait(self, kind: str, since: int, seconds: float) -> Session:
        """The session, after something new came in or the time was up."""
        s = self.need(kind)
        s.touch(True)
        until = time.monotonic() + seconds
        with s.cond:
            while s.seq == since and s.state == "ready":
                left = until - time.monotonic()
                if left <= 0:
                    break
                s.cond.wait(left)
        if s.state != "ready":
            raise Refused(s.problem or "The analyzer was unplugged. Plug it in again.")
        return s

    def recut(self, kind: str = "vna") -> None:
        """Forget what has been measured and start the same sweep again: something was changed on the port."""
        s = self.need(kind)
        with s.cond:
            if s.plan:
                s.live = Live(s.plan, s.inst.kind)
                s.seq += 1
                s.cond.notify_all()

    def data(self, whole: bool = True) -> tuple[Session, Live, int]:
        """What the analyzer has measured, for keeping or sending away."""
        s = self.need("vna")
        live = s.live
        if not live or not live.filled or (whole and not live.whole):
            raise Refused("There is no whole sweep yet. Wait for it to finish.")
        return s, live, live.filled

    def answer(self, s: Session) -> dict | None:
        """The answer to the plan's question, worked out once for each sweep."""
        with s.cond:
            live, key = s.live, (s.seq, s.plan.id if s.plan else "", json.dumps(s.plan.opts, sort_keys=True) if s.plan else "")
            if not live or not live.whole or not s.plan:
                return None
            if s.answered and s.answered[0] == key:
                return s.answered[1]
            f, a, b = list(live.freqs), list(live.a), list(live.b)
        got = answer(live.plan, f, a, b if b[0] is not None else None, bool(live.cal.get("two") or live.cal.get("use") == "own"))
        s.answered = (key, got)
        return got

    # Traces ---------------------------------------------------------------------------------------------

    def keep(self, name: str, freqs: list[float], s11: list[complex], s21: list[complex] | None, source: str, note: str = "") -> dict:
        ident = uuid.uuid4().hex[:12]
        data = {"id": ident, "name": name, "at": time.time(), "source": source[:120], "note": note[:400], "freqs": freqs, "s11": [[round(v.real, 7), round(v.imag, 7)] for v in s11],
                "s21": [[round(v.real, 7), round(v.imag, 7)] for v in s21] if s21 else None}
        if len(list((self.dir / "traces").glob("*.json"))) >= KEEP_TRACES:
            raise Refused(f"There are {KEEP_TRACES} saved traces, which is the most. Delete some first.")
        self._write(f"traces/{ident}.json", data)
        return self.about_trace(data)

    @staticmethod
    def about_trace(d: dict) -> dict:
        s = [complex(a, b) for a, b in d["s11"]]
        k = min(range(len(s)), key=lambda i: abs(s[i]))
        return {"id": d["id"], "name": d["name"], "at": d["at"], "source": d.get("source", ""), "note": d.get("note", ""), "start": d["freqs"][0], "stop": d["freqs"][-1], "points": len(d["freqs"]), "two": bool(d.get("s21")),
                "best": {"f": d["freqs"][k], "swr": rf.swr(s[k])}}

    def trace(self, ident: str) -> dict:
        if not IDENT.match(ident):
            raise Refused("There is no such trace.")
        try:
            d = json.loads((self.dir / f"traces/{ident}.json").read_text())
            n = len(d["freqs"])
            if n < 2 or len(d["s11"]) != n or (d.get("s21") and len(d["s21"]) != n):
                raise ValueError
            return d
        except (OSError, ValueError, KeyError, TypeError):
            raise Refused("That trace is gone, or could not be read.") from None

    def traces(self) -> list[dict]:
        out = []
        for path in (self.dir / "traces").glob("*.json"):
            try:
                out.append(self.about_trace(self.trace(path.stem)))
            except (Refused, KeyError, TypeError, ValueError):
                continue
        return sorted(out, key=lambda t: -t["at"])

    def rename(self, ident: str, name: str) -> dict:
        d = self.trace(ident)
        d["name"] = name
        self._write(f"traces/{ident}.json", d)
        return self.about_trace(d)

    def drop(self, ident: str) -> None:
        self.trace(ident)
        (self.dir / f"traces/{ident}.json").unlink(missing_ok=True)


# Numbers for the page ----------------------------------------------------------------------------------

def _round(v: float, digits: int) -> float | None:
    return None if v is None or not math.isfinite(v) else round(v, digits)


def columns(names: list[str], freqs: list[float], s11: list[complex], s21: list[complex] | None) -> dict:
    """The lines a view needs, each as long as the sweep."""
    out: dict = {}
    for name in names:
        if name == "swr":
            out[name] = [_round(rf.swr(g), 4) for g in s11]
        elif name == "loss":
            out[name] = [_round(rf.return_loss(g), 3) for g in s11]
        elif name == "phase":
            out[name] = [_round(rf.degrees(g), 2) for g in s11]
        elif name in ("r", "x", "z"):
            z = [rf.impedance(g) for g in s11]
            pick = {"r": lambda v: v.real, "x": lambda v: v.imag, "z": abs}[name]
            out[name] = [_round(max(-99999.0, min(99999.0, pick(v))), 2) for v in z]
        elif name in ("re", "im"):
            out[name] = [_round(g.real if name == "re" else g.imag, 5) for g in s11]
        elif name == "power":
            out[name] = [_round(100 * rf.delivered(g), 2) for g in s11]
        elif s21 and name == "gain":
            out[name] = [_round(rf.db(v), 3) for v in s21]
        elif s21 and name == "through":
            out[name] = [_round(rf.degrees(v), 2) for v in s21]
        elif s21 and name == "delay":
            out[name] = [_round(1e9 * d, 3) for d in rf.group_delay(freqs, s21)]
    return out


def held(names: list[str], live: Live, n: int) -> dict:
    """The least and most seen, in the units of a view. Only sizes are held: a phase has no least."""
    out: dict = {}
    for name in names:
        if name in ("swr", "loss", "power"):
            f = {"swr": lambda m: rf.swr(complex(m)), "loss": lambda m: rf.return_loss(complex(m)), "power": lambda m: 100 * rf.delivered(complex(m))}[name]
            a, b = live.low[:n], live.high[:n]
        elif name == "gain":
            f, a, b = rf.db, live.low2[:n], live.high2[:n]
        else:
            continue
        lo = [None if v is None else _round(f(v), 3) for v in a]
        hi = [None if v is None else _round(f(v), 3) for v in b]
        out[name] = [lo, hi] if name in ("swr", "gain") else [hi, lo]
    return out


def answer(plan: Plan, freqs: list[float], s11: list[complex], s21: list[complex] | None, two: bool) -> dict | None:
    """What the page that asked for this sweep wants to know from it."""
    o = plan.opts
    try:
        if plan.page == "antenna":
            return measure.antenna(freqs, s11, bands.BY_ID.get(o.get("band", "")) or o["custom"])
        if plan.page == "trim":
            band = o["custom"]
            got = measure.antenna(freqs, s11, band)
            return got
        if plan.page == "cable":
            kind = cables.BY_ID.get(o.get("cable", ""))
            return measure.cable(freqs, s11, o["vf"], o.get("window", "normal"), kind, o.get("known"), o.get("at"))
        if plan.page == "filter":
            return {**measure.filtered(freqs, s21, o.get("pad", 0.0)), "corrected": two}
        if plan.page == "part":
            if o.get("what") == "crystal":
                return measure.crystal(freqs, s21)
            z = measure.across(o.get("fixture", "end"), s11, s21)
            if o.get("fixture") == "shunt" and rf.median([abs(v) for v in s21]) < 0.0015:
                return {"kind": "open", "title": "Nothing arrives at port 2", "says": "The two ports are not joined, or the line between them is shorted to ground."}
            return {**measure.part(freqs, z), "curve": {"f": freqs, "z": [_round(min(99999.0, abs(v)), 3) for v in z], "r": [_round(v, 3) for v in measure.resistance(z)]}}
        if plan.page == "sweep":
            return measure.facts(freqs, s11, s21)
    except (ValueError, ZeroDivisionError, OverflowError, KeyError, IndexError):
        log.exception("an answer could not be worked out")
        return {"grade": "none", "kind": "none", "title": "This sweep cannot be read", "says": "Check what is connected, and calibrate for this range.", "do": ""}
    return None


def peaks(freqs: list[float], level: list[float], most: int = 14) -> list[dict]:
    """The signals that stand out of the noise, strongest first, with who usually lives there."""
    n = len(level)
    if n < 5:
        return []
    floor = rf.median(level)
    out: list[dict] = []
    order = sorted((i for i in range(n) if level[i] > floor + 10), key=lambda i: -level[i])
    taken = [False] * n
    for i in order:
        if taken[i]:
            continue
        # The whole hill belongs to its top: as far down as it goes on falling, a few dB of noise allowed.
        lo = hi = i
        for way in (-1, 1):
            k, least = i, level[i]
            while 0 <= k + way < n and level[k + way] < least + 4 and level[k + way] > floor + 4 and not taken[k + way]:
                k += way
                least = min(least, level[k])
            lo, hi = (k, hi) if way < 0 else (lo, k)
        for k in range(max(0, lo - 1), min(n, hi + 2)):
            taken[k] = True
        f, top = rf.vertex([float(x) for x in freqs], level, i)
        out.append({"f": f, "db": round(max(top, level[i]), 1), "over": round(level[i] - floor, 1), "wide": freqs[hi] - freqs[lo], **bands.neighbour(f)})
        if len(out) >= most:
            break
    return out
