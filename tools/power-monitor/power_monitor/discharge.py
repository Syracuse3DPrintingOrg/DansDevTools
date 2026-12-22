"""Battery tests: a load takes a set current until the battery is down to its cut-off, and what came out is counted.

The load cannot be trusted to end it. The newer DL24 shows a cut-off voltage
and does not obey it (drivers/eload.py), and a lithium cell taken too low is
damaged, or dangerous when it is charged again. So the test is ended here, and
it goes on only while somebody could see it:

| What happens | What is done |
|---|---|
| The voltage is at the cut-off for a second | load off, the test is done |
| The time limit is up | load off, done. The load has the same limit of its own |
| No page of this tool has asked for LEASE seconds: the screen went to another tool, was closed, or lost the network | load off, paused |
| The tool is stopped or restarted | load off as it stops, and once more when it starts, paused |
| Writes are switched off | load off, paused |
| The load gets hot, draws something else than was set, or switched itself off | load off, paused |
| The load stops answering | off is sent until it answers, with an alarm meanwhile |

A paused test keeps its count and its curve, and goes on from there.

Starting, and going on, need writes on and a confirmation (benchkit.gate).
Switching the load off to end a test that was started here is always sent, also
when writes have just been turned off: it only finishes what they allowed, and
a battery left on a load is the one thing here that does harm by itself.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path

from benchkit import gate

from .channels import write_json
from .drivers.eload import most_watts
from .settings import CHEMISTRIES, TOOL, SettingsError, number
from .shelf import name_of
from .supply import ConfirmError
from .words import amount, span

log = logging.getLogger("power_monitor")
LEASE = 90.0            # seconds without a page before the load goes off. A browser lets a hidden page act once a minute
SILENT = 6.0            # seconds without a reading before the test is stopped
HOT = 85.0              # degrees at the load's transistor
POINTS = 500            # of a curve: past this, every other one goes
MOST = 100              # tests kept
LONGEST = 18 * 60       # minutes: what the serial kind's own timer can hold
FILE = re.compile(r"^[0-9a-f]{6,20}$")


def check_test(data, limits: dict) -> dict:
    """What a test is, checked against what the load may do. Sentences for the screen."""
    if not isinstance(data, dict):
        raise SettingsError("Say what to test.")
    out = {"name": name_of(data.get("name"), "the battery a name"),
           "current": round(number(data.get("current"), "The current", 0.05, 20), 2),
           "cutoff": round(number(data.get("cutoff"), "The cut-off voltage", 0.5, 200), 2),
           "capacity": number(data.get("capacity"), "The capacity on the label", 0.01, 1000, blank=True),
           "minutes": int(number(data.get("minutes"), "The time limit", 1, LONGEST, blank=True) or 0),
           "pack": data.get("pack") if isinstance(data.get("pack"), str) and data["pack"].partition("|")[0] in CHEMISTRIES else ""}
    if out["current"] > limits["amps"]:
        raise SettingsError(f"This load is set to {amount(limits['amps'], 'A')} at most. Choose less, or change that in its settings.")
    if not out["minutes"]:                     # half again what the label promises, or as long as it can be
        out["minutes"] = min(LONGEST, max(10, math.ceil(out["capacity"] / out["current"] * 90))) if out["capacity"] else LONGEST
    return out


class Discharge:
    """At most one test for each load. Its state is a dict the page can have as it is, less what begins with _."""

    def __init__(self, poller, live, folder: Path) -> None:
        self.poller, self.live, self.folder = poller, live, folder
        self.lock = threading.RLock()
        self.confirm = gate.Confirmations(ttl=60)
        self.jobs: dict[str, dict] = {}
        self.owed: dict[str, float] = {}        # loads that still have to be told to go off, and since when
        self.tried: dict[str, float] = {}
        self.lease: dict[str, float] = {}
        self.clock = time.time
        self.mono = time.monotonic
        folder.mkdir(parents=True, exist_ok=True)
        self._restore()

    @property
    def active(self) -> bool:
        return bool(self.owed) or any(j["state"] == "running" for j in self.jobs.values())

    def busy(self, cid: str) -> str:
        """Why a source must be left as it is: taking it away would leave its load on. One that has not answered for a
        minute may go: it would otherwise be there for good."""
        waiting = cid in self.owed and self.clock() - self.owed[cid] < 60
        return "A battery test is running on it. Stop the test first." if self.jobs.get(cid, {}).get("state") == "running" or waiting else ""

    # What survives a restart -----------------------------------------------------------------------

    def _restore(self) -> None:
        try:
            raw = json.loads((self.folder / "running.json").read_text()[:4_000_000])
        except (OSError, ValueError):
            return
        for cid, job in (raw.get("jobs") if isinstance(raw, dict) and isinstance(raw.get("jobs"), dict) else {}).items():
            if not isinstance(job, dict) or not {"state", "spec", "curve", "ah", "wh", "seconds"} <= set(job):
                continue
            if job["state"] == "running":        # it was stopped without a word: the load may still be on
                self.owed[cid] = self.clock()
                job.update(state="paused", why="The tool was restarted.", pauses=job.get("pauses", 0) + 1)
            job["_step"] = float(job.get("step", 2.0))
            self.jobs[cid] = job

    def _keep(self) -> None:
        jobs = {cid: {**{k: v for k, v in j.items() if not k.startswith("_")}, "step": j.get("_step", 2.0)} for cid, j in self.jobs.items() if j["state"] in ("running", "paused")}
        if jobs:
            write_json(self.folder / "running.json", {"format": "power-monitor-discharge/1", "jobs": jobs})
        else:
            (self.folder / "running.json").unlink(missing_ok=True)

    # Starting -----------------------------------------------------------------------------------------

    def driver(self, cid: str):
        run = self.poller.run(cid)
        if run is None or getattr(run.driver, "gear", "") != "eload":
            raise SettingsError("That source is not an electronic load.")
        return run.driver

    def _gate(self, driver) -> None:
        if not driver.simulated:
            gate.require_writes(TOOL)

    def _look(self, driver, spec: dict) -> float:
        """The battery's voltage with the load off, when everything is as it has to be for a start. Raises a sentence."""
        now = driver.now
        if now is None or not driver.running or driver.clock() - now["t"] > 3:
            raise SettingsError("The load does not answer yet. Look at its card on the first page.")
        volts = now["v"]
        if volts < 0.5:
            raise SettingsError("There is no battery on the load, or it is the wrong way round.")
        if volts <= spec["cutoff"]:
            raise SettingsError(f"The battery is at {amount(volts, 'V')}, which is under the cut-off of {amount(spec['cutoff'], 'V')} already. Charge it first.")
        top = min(driver.limits()["watts"], most_watts(volts))
        if volts * spec["current"] > top:
            raise SettingsError(f"{amount(spec['current'], 'A')} at {amount(volts, 'V')} is {amount(volts * spec['current'], 'W')}, and this load may take {amount(top, 'W')}. Choose less current.")
        if spec["pack"]:
            kind, _, pack = spec["pack"].partition("|")
            cells = CHEMISTRIES[kind]["cells"].get(pack)
            if cells and volts > cells * CHEMISTRIES[kind]["full"] * 1.08:
                raise SettingsError(f"The load reads {amount(volts, 'V')}, too much for a {pack} {CHEMISTRIES[kind]['title']} battery. Check which one is connected.")
        return volts

    def prepare(self, cid: str, data) -> dict:
        """Look at a test before it starts: {"says", "token", "spec"}. Nothing is sent."""
        driver = self.driver(cid)
        self._gate(driver)
        spec = check_test(data, driver.limits())
        with self.lock:
            if self.jobs.get(cid, {}).get("state") == "running":
                raise SettingsError("A test is running on this load. Stop it first.")
        volts = self._look(driver, spec)
        says = [f"Take {amount(spec['current'], 'A')} from {spec['name']}, now at {amount(volts, 'V')}, until it is down to {amount(spec['cutoff'], 'V')}."]
        if spec["capacity"]:
            says.append(f"With what its label says that takes about {span(spec['capacity'] / spec['current'] * 3600)}. It ends after {span(spec['minutes'] * 60)} at the latest.")
        says.append("Keep this tool on the screen: the load goes off a minute and a half after it is left. Do not leave a battery alone with a load.")
        return {"says": "\n".join(says), "token": self.confirm.issue({"cid": cid, "spec": spec, "go": "start"}), "spec": spec}

    def prepare_resume(self, cid: str) -> dict:
        driver = self.driver(cid)
        self._gate(driver)
        job = self._paused(cid)
        volts = self._look(driver, job["spec"])
        return {"says": f"Go on taking {amount(job['spec']['current'], 'A')} from {job['spec']['name']}, now at {amount(volts, 'V')}?",
                "token": self.confirm.issue({"cid": cid, "go": "resume"})}

    def _paused(self, cid: str) -> dict:
        job = self.jobs.get(cid)
        if not job or job["state"] != "paused":
            raise SettingsError("No test is waiting to go on.")
        if cid in self.owed:
            raise SettingsError("The load has not said yet that it is off. Wait for that first.")
        return job

    def start(self, cid: str, data, token) -> dict:
        driver = self.driver(cid)
        self._gate(driver)
        spec = check_test(data, driver.limits())
        if not isinstance(token, str) or not self.confirm.redeem(token, {"cid": cid, "spec": spec, "go": "start"}):
            raise ConfirmError("That took too long, or something was changed since. Look at it once more, then start.")
        rest = self._look(driver, spec)
        with self.lock:
            if self.jobs.get(cid, {}).get("state") == "running":
                raise SettingsError("A test is running on this load. Stop it first.")
            self.jobs[cid] = {"state": "running", "why": "", "spec": spec, "at": self.clock(), "seconds": 0.0, "ah": 0.0, "wh": 0.0, "rest": round(rest, 3), "ohms": None,
                              "pauses": 0, "curve": [[0, round(rest, 3), 0.0]], "simulated": driver.simulated, "_step": 2.0}
        return self._go(cid, driver, spec["minutes"])

    def resume(self, cid: str, token) -> dict:
        driver = self.driver(cid)
        self._gate(driver)
        if not isinstance(token, str) or not self.confirm.redeem(token, {"cid": cid, "go": "resume"}):
            raise ConfirmError("That took too long. Look at it once more, then go on.")
        job = self._paused(cid)
        self._look(driver, job["spec"])
        with self.lock:
            job.update(state="running", why="")
        return self._go(cid, driver, max(1, math.ceil(job["spec"]["minutes"] - job["seconds"] / 60)))

    def _go(self, cid: str, driver, minutes: int) -> dict:
        job = self.jobs[cid]
        with self.lock:
            job.update(_last=None, _arming=True, _since=self.mono(), _low=0.0, _odd=0.0, _near=False, _seen=driver.clock(), _saved=self.mono())
            self.lease[cid] = self.mono() + LEASE
            self._keep()                         # first on disk, then on the load: a crash between them still switches it off
        try:
            driver.set_up(job["spec"]["current"], job["spec"]["cutoff"], minutes)
            driver.on()
            with self.lock:                      # the watch on it begins now, and not while it was being set
                job.update(_seen=driver.clock(), _since=self.mono(), _arming=False)
        except Exception as err:
            self._halt(cid, "It could not be started.")
            if job["seconds"] == 0:
                with self.lock:
                    self.jobs.pop(cid, None)
                    self._keep()
            raise SettingsError(str(err) if str(err).startswith("The load did not take") else "The load did not answer, so nothing was started. Check its power and its USB cable.") from err
        return self.view(cid)

    # Ending -----------------------------------------------------------------------------------------------

    def renew(self, cid: str) -> None:
        """A page is there."""
        if self.jobs.get(cid, {}).get("state") == "running":
            self.lease[cid] = self.mono() + LEASE

    def _off(self, cid: str) -> bool:
        run = self.poller.run(cid)
        driver = run.driver if run else None
        if driver is None or getattr(driver, "gear", "") != "eload":
            return False
        try:
            return bool(driver.off())
        except Exception:  # noqa: BLE001 - tried again until it goes
            return False

    def _halt(self, cid: str, why: str, done: bool = False, empty: bool = False) -> None:
        """Load off, then the state. What cannot be switched off now is tried again every tick."""
        gone = self._off(cid)
        with self.lock:
            job = self.jobs.get(cid)
            if not gone:
                self.owed.setdefault(cid, self.clock())
            if job and job["state"] == "running":
                job.update(state="paused", why=why, pauses=job["pauses"] + (0 if done else 1))
                if done:
                    self._finish(cid, job, why, empty)
                else:
                    self.poller.log.add_event(cid, "discharge-stop", {"why": why})
                # For the home screen, until its page has been looked at.
                self.live.notes[f"battery-test:{cid}"] = {"title": f"{job['spec']['name']} {'held' if empty else 'gave'} {job['ah']:.2f} Ah" if done else "Battery test paused",
                                                          "text": why if done else f"{why} The load is off." if gone else why, "tone": "ok" if done else "warn"}
            self._keep()

    def _finish(self, cid: str, job: dict, why: str, empty: bool = False) -> None:
        """empty: it got down to its cut-off. Only then does the count say what the battery holds."""
        spec, last = job["spec"], job.get("_last")
        if last and last["on"] and job["seconds"] > job["curve"][-1][0]:
            job["curve"].append([round(job["seconds"], 1), round(last["v"], 3), round(job["ah"], 4)])       # where it ended
        run = self.poller.run(cid)
        out = {"id": f"{int(job['at'] * 1000):x}", "at": job["at"], "name": spec["name"], "pack": spec["pack"], "current": spec["current"], "cutoff": spec["cutoff"],
               "capacity": spec["capacity"], "ah": round(job["ah"], 4), "wh": round(job["wh"], 3), "seconds": round(job["seconds"]), "why": why, "empty": empty, "rest": job["rest"],
               "ohms": job["ohms"], "pauses": job["pauses"], "load": run.cfg["title"] if run else "", "simulated": job["simulated"], "curve": job["curve"]}
        job.update(state="done", why=why, empty=empty, result=out["id"])
        if out["ah"] > 0:
            write_json(self.folder / f"{out['id']}.json", out)
            self.poller.log.add_event(cid, "discharge", {k: out[k] for k in ("name", "ah", "wh", "seconds", "current", "why")})
            for old in self._files()[MOST:]:
                old.unlink(missing_ok=True)

    def stop(self, cid: str, finish: bool) -> dict:
        """The Stop button, and Finish on a test that is paused."""
        job = self.jobs.get(cid)
        if job and job["state"] == "running":
            self._halt(cid, "Ended here." if finish else "Paused here.", finish)
        elif job and job["state"] == "paused" and finish:
            with self.lock:
                self._finish(cid, job, "Ended here.")
                self._keep()
        return self.view(cid)

    def clear(self, cid: str) -> None:
        with self.lock:
            if self.jobs.get(cid, {}).get("state") == "done":
                del self.jobs[cid]

    def shut(self) -> None:
        """The tool is being stopped: off first."""
        for cid in [c for c, j in self.jobs.items() if j["state"] == "running"]:
            self._halt(cid, "The tool was stopped.")

    # A few times a second, while something runs ----------------------------------------------------------------

    def tick(self) -> None:
        for cid in list(self.owed):
            self._settle(cid)
        for cid, job in list(self.jobs.items()):
            if job["state"] == "running" and not job.get("_arming"):
                self._follow(cid, job)

    def _settle(self, cid: str) -> None:
        """A load that is owed its Off, by this run of the tool or the one before."""
        note = f"discharge:{cid}"
        if self.mono() - self.tried.get(cid, -9.0) < 1.0:
            return
        self.tried[cid] = self.mono()
        run = self.poller.run(cid)
        if run is None or getattr(run.driver, "gear", "") != "eload" or self._off(cid):
            self.owed.pop(cid, None)
            self.live.notes.pop(note, None)
            return
        if self.clock() - self.owed[cid] > 5:
            self.live.notes[note] = {"title": f"{run.cfg['title']} may still be on", "tone": "bad",
                                     "text": "It does not answer, so it could not be switched off. Take the battery off the load."}

    def _follow(self, cid: str, job: dict) -> None:
        run = self.poller.run(cid)
        driver = run.driver if run else None
        spec, mono = job["spec"], self.mono()
        now = getattr(driver, "now", None)
        if now is not None and now["t"] > job["_seen"]:
            with self.lock:
                job["_seen"], job["_heard"] = now["t"], mono
                self._count(job, now, driver.speed)
        why, done, empty = "", False, False
        quiet = mono - max(job.get("_heard", 0.0), job["_since"])
        if now is not None and quiet < SILENT and job["_last"] is not None:
            v, a, up = now["v"], now["a"], mono - job["_since"]
            job["_low"] = (job["_low"] or mono) if v <= spec["cutoff"] else 0.0
            odd = up > 4 and abs(a - spec["current"]) > max(0.1, 0.25 * spec["current"])
            job["_odd"] = (job["_odd"] or mono) if odd else 0.0
            if job["_low"] and mono - job["_low"] >= 1.0:
                why, done, empty = f"Down to {amount(spec['cutoff'], 'V')}.", True, True
            elif job["seconds"] >= spec["minutes"] * 60:
                why, done = "The time limit was up.", True
            elif now.get("temp") is not None and now["temp"] >= HOT:
                why = f"The load got to {now['temp']:.0f} \u00b0C. Let it cool, and check its fan."
            elif not now["on"] and up > 3:
                done = empty = v <= spec["cutoff"] * 1.04 or job["_near"]
                why = f"Down to {amount(spec['cutoff'], 'V')}." if done else "The load switched itself off."
            elif a > spec["current"] * 1.5 + 0.3:
                why = f"It drew {amount(a, 'A')} in place of {amount(spec['current'], 'A')}."
            elif job["_odd"] and mono - job["_odd"] > 8:
                why = f"It draws {amount(a, 'A')} and not the {amount(spec['current'], 'A')} that was set. Set the load to constant current (CC) on its own buttons."
            job["_near"] = v <= spec["cutoff"] * 1.02
        if not why and quiet >= SILENT:
            why = "The load stopped answering."
        if not why and mono > self.lease.get(cid, 0.0):
            why = "This screen was left."
        if not why and driver is not None and not driver.simulated and not gate.writes_state(TOOL)["on"]:
            why = "Writes were switched off."
        if why:
            self._halt(cid, why, done, empty)
        elif mono - job["_saved"] > 30:
            with self.lock:
                job["_saved"] = mono
                self._keep()

    @staticmethod
    def _count(job: dict, now: dict, speed: float) -> None:
        """Add one reading. The time the load was away is not made up."""
        last, job["_last"] = job["_last"], now
        if last is None or not now["on"]:
            return
        dt = now["t"] - last["t"]
        if not 0 < dt <= SILENT:
            return
        amps, volts = (last["a"] + now["a"]) / 2, (last["v"] + now["v"]) / 2
        hours = dt * speed / 3600
        job["seconds"] += dt * speed
        job["ah"] += amps * hours
        job["wh"] += amps * volts * hours
        if job["ohms"] is None and now["a"] > 0.8 * job["spec"]["current"] and job["seconds"] >= 1 and job["rest"] > now["v"]:
            job["ohms"] = round((job["rest"] - now["v"]) / now["a"], 4)        # the battery, its holder and the wires
        if job["seconds"] - job["curve"][-1][0] >= job["_step"]:
            job["curve"].append([round(job["seconds"]), round(now["v"], 3), round(job["ah"], 4)])
            if len(job["curve"]) > POINTS:
                job["curve"], job["_step"] = [job["curve"][0], *job["curve"][1::2]], job["_step"] * 2

    # For the page ------------------------------------------------------------------------------------------------

    def view(self, cid: str) -> dict:
        driver = self.driver(cid)
        now = driver.now
        fresh = driver.running and now is not None and driver.clock() - now["t"] < 4
        self.live.notes.pop(f"battery-test:{cid}", None)                # somebody is looking
        with self.lock:
            job = self.jobs.get(cid)
            out = None
            if job:
                out = {k: v for k, v in job.items() if not k.startswith("_")}
                cap, spec = job["spec"]["capacity"], job["spec"]
                out["left"] = max(0.0, (cap - job["ah"]) / spec["current"] * 3600) if cap and job["state"] == "running" else None
                out["may_go_on"] = job["state"] == "paused" and cid not in self.owed
            return {"fresh": fresh, "now": {k: now[k] for k in ("v", "a", "temp", "on")} if fresh else None, "limits": driver.limits(),
                    "allowed": driver.simulated or gate.writes_state(TOOL)["on"], "simulated": driver.simulated, "speed": driver.speed, "job": out,
                    "owed": cid in self.owed, "lease": LEASE,
                    "pretend": {"scenes": driver.pretend["scenes"], "now": driver.pretend["now"]()} if driver.simulated else None}

    def _files(self) -> list[Path]:
        return sorted((p for p in self.folder.glob("*.json") if FILE.match(p.stem)), key=lambda p: p.stem, reverse=True)

    def test(self, ident: str) -> dict:
        if not isinstance(ident, str) or not FILE.match(ident):
            raise SettingsError("That test is gone.")
        try:
            got = json.loads((self.folder / f"{ident}.json").read_text()[:1_000_000])
        except (OSError, ValueError) as err:
            raise SettingsError("That test is gone.") from err
        if not isinstance(got, dict):
            raise SettingsError("That test is gone.")
        return got

    def tests(self) -> list[dict]:
        """Every test kept, newest first, without its curve."""
        out = []
        for path in self._files()[:MOST]:
            try:
                got = json.loads(path.read_text()[:1_000_000])
                out.append({k: v for k, v in got.items() if k != "curve"})
            except (OSError, ValueError, AttributeError):
                continue
        return out

    def before(self, name: str, than: float) -> dict | None:
        """The test of the same battery before this one, to compare with: the last that emptied it."""
        for t in self.tests():
            if t["name"].lower() == name.lower() and t["at"] < than and t.get("empty"):
                return self.test(t["id"])
        return None

    def remove(self, ident: str) -> dict:
        got = self.test(ident)
        (self.folder / f"{ident}.json").unlink(missing_ok=True)
        return got

    def restore(self, data) -> None:
        """Undo a removal."""
        keys = {"id", "at", "name", "current", "cutoff", "ah", "wh", "seconds", "curve"}
        if not isinstance(data, dict) or not keys <= set(data) or not isinstance(data["id"], str) or not FILE.match(data["id"]) or len(json.dumps(data)) > 200_000 \
                or not isinstance(data["curve"], list):
            raise SettingsError("That cannot be put back.")
        write_json(self.folder / f"{data['id']}.json", data)
