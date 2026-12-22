"""The connection to one car, from the plug to the verdict.

One thread asks, one question at a time: an answer belongs to the question before
it, and two at once would get each other's. The page's requests hand it work and
wait. It listens before it says anything, and it asks only while a page is there
to look: a page that goes away, or goes quiet, ends the questions at once.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import threading
import time
from collections import deque
from pathlib import Path

from . import codes, health, obd, uds
from . import vin as vins
from .car import Car, Silent
from .elm import Elm, ElmError
from .frames import PortError
from .isotp import Asker

log = logging.getLogger("vehicle")
SPEEDS = (500000, 250000)          # the two ISO 15765-4 has
LISTEN = 1.2                       # seconds at each speed. A car that is awake says something every 10 to 100 ms
LEASE = 3.0                        # live values stop this long after the page last asked
CLEARING = 2.0                     # seconds a car gets after a clear before it is read again
AWAY = 120.0                       # the adapter is switched off this long after the last page
STEPS = {"adapter": "Adapter", "listen": "Listen", "power": "Power", "agree": "Your Go-Ahead", "ask": "First Question", "units": "Modules", "car": "Which Car"}


class Refused(Exception):
    """What a person asked for cannot be done now. In words."""


class Stopped(Exception):
    pass


class Recorder:
    """Live values into a CSV file, one row each time round."""

    MOST = 20_000_000

    def __init__(self, folder: Path, name: str, keys: list[str], us: bool) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        clean = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:40] or "car"
        self.path = folder / f"{clean}-{time.strftime('%Y-%m-%d-%H%M%S')}.csv"
        self.keys, self.us, self.rows, self.start = keys, us, 0, time.time()
        self.file = self.path.open("w", newline="")
        self.out = csv.writer(self.file)
        self.out.writerow(["Time (UTC)", "Seconds"] + [f"{obd.PIDS[k].name} ({obd.unit(k, us)[0]})".replace(" ()", "") for k in keys])
        for old in sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime)[:-50]:
            old.unlink(missing_ok=True)

    def add(self, t: float, values: dict) -> bool:
        def cell(k: str):
            v = values.get(k)
            return "" if v is None else v if isinstance(v, str) else round(obd.convert(k, v, self.us), 4)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"
        self.out.writerow([stamp, round(t - self.start, 3)] + [cell(k) for k in self.keys])
        self.rows += 1
        return self.file.tell() < self.MOST

    def close(self) -> None:
        self.file.close()


class Session:
    def __init__(self, gear, store, folder: Path, clock=time.monotonic) -> None:
        self.gear, self.store, self.folder, self.clock = gear, store, folder, clock
        self.lock = threading.Condition()
        self.thread: threading.Thread | None = None
        self.work: deque = deque()
        self.closing = False
        self.cancel = False               # stops the piece of work that runs now
        self.seen = clock()
        self.traffic = None
        self.reset()

    def reset(self) -> None:
        self.state = "idle"               # idle, connecting, agree, connected, limited, lost
        self.steps: list[dict] = []
        self.problem: dict | None = None
        self.adapter: dict | None = None
        self.wire = self.asker = self.car = None
        self.speed, self.shared = 0, ""
        self.heard: set = set()
        self.vehicle: int | None = None   # its id in the store
        self.vin: dict = {}
        self.link_says = ""
        self.scan: dict | None = None
        self.modules: dict | None = None
        self.job: dict | None = None
        self.rows: deque = deque(maxlen=2400)
        self.seq, self.live_keys, self.live_until, self.turn = 0, [], 0.0, 0
        self.latest: dict = {}
        self.latest_at: dict = {}
        self.counts: dict = {}
        self.counted, self.quiet = 0.0, 0
        self.recorder: Recorder | None = None
        self.recorded: dict | None = None

    # Steps, for the page -----------------------------------------------------------------------

    def step(self, ident: str, state: str, says: str) -> None:
        with self.lock:
            row = next((s for s in self.steps if s["id"] == ident), None)
            if row is None:
                row = {"id": ident, "title": STEPS[ident]}
                self.steps.append(row)
            row.update(state=state, says=says)

    def fail(self, title: str, says: str, do: list[str], tool: str = "") -> None:
        self.problem = {"title": title, "says": says, "do": do, "tool": tool}

    # The thread ----------------------------------------------------------------------------------

    def connect(self, ident: str) -> None:
        row = next((a for a in self.gear.found() if a["id"] == ident), None)
        if row is None:
            raise Refused("That adapter is not plugged in any more.")
        if row["busy"]:
            raise Refused(f"{row['title']} is in use by {row['busy']}. Close it there first.")
        self.disconnect()
        self.reset()
        self.adapter, self.state, self.seen = row, "connecting", self.clock()
        self.closing = self.cancel = False
        self.thread = threading.Thread(target=self._main, name="car", daemon=True)
        self.thread.start()

    def disconnect(self) -> None:
        t = self.thread
        if t and t.is_alive() and t is not threading.current_thread():
            with self.lock:
                self.closing = self.cancel = True
                self.lock.notify_all()
            t.join(8)
        self.thread = None

    def leave(self) -> None:
        """The page is gone: no more questions. The connection stays for a while in case it comes back."""
        self.live_until = 0.0
        self.cancel = True
        if self.traffic:
            self.traffic.wanted = 0
        if self.recorder:
            self.stop_recording()

    def agree(self) -> None:
        self.store.set("agreed", True)
        with self.lock:
            self.lock.notify_all()

    def _stop(self) -> bool:
        return self.closing or self.cancel

    def _main(self) -> None:
        try:
            self._connect()
            if self.state in ("connected", "limited"):
                self._serve()
        except Stopped:
            pass
        except (PortError, ElmError, Silent, OSError) as err:
            if self._stop() and self.state in ("connecting", "agree"):
                return                    # it was told to stop, and did
            kind = getattr(err, "kind", "")
            for s in self.steps:
                if s["state"] == "run":
                    s.update(state="bad", says="It stopped here.")
            self.fail("The connection was lost" if self.state in ("connected", "limited") else "Not connected", str(err) if isinstance(err, (PortError, ElmError, Silent)) or err.errno is None else
                      "The adapter does not answer any more. Pull it out, plug it back in and connect again.",
                      ["Turn the ignition on. The engine does not have to run.", "Press the plug all the way into the car's socket."] if kind == "silent" else [])
        except Exception:
            log.exception("the connection failed")
            self.fail("The connection was lost", "Something in this tool went wrong. Connect again.", [])
        finally:
            self._shut()

    def _shut(self) -> None:
        if self.recorder:
            self.stop_recording()
        for part in (self.traffic, self.asker, self.wire):
            try:
                if part is not None:
                    (part.stop if part is self.traffic else part.close)()
            except OSError:
                pass
        self.traffic = self.asker = self.wire = None
        with self.lock:
            self.job, self.live_until = None, 0.0
            self.state = "lost" if self.problem else "idle"
            waiting, self.work = list(self.work), deque()
            for w in waiting:
                w["error"], w["done"] = Refused("The car is not connected any more."), True
            self.lock.notify_all()

    # Connecting ------------------------------------------------------------------------------------

    def _connect(self) -> None:
        a = self.adapter
        self.step("adapter", "run", "Looking at it")
        if a["kind"] == "elm":
            self._connect_elm()
        else:
            self._connect_can()
        if self._stop():
            raise Stopped
        if self.problem:
            return
        self._meet()

    def _consent(self) -> None:
        """Said once: what it means to ask a car a question. Then the person decides."""
        if self.store.get("agreed"):
            return
        self.step("agree", "wait", "Before it asks the car anything, it needs your go-ahead.")
        self.state = "agree"
        until = self.clock() + 600
        with self.lock:
            while not self.store.get("agreed"):
                if self._stop() or self.clock() > until or self.clock() - self.seen > AWAY:
                    raise Stopped
                self.lock.wait(0.5)
        self.state = "connecting"
        self.step("agree", "ok", "Given")

    def _connect_can(self) -> None:
        a = self.adapter
        self.wire = wire = self.gear.wire(a)
        st = wire.state()
        self.step("adapter", "ok", a["title"])
        speeds, quiet, garbled = list(SPEEDS), True, 0
        self.step("listen", "run", "Listening, and saying nothing")
        if st.get("up"):
            # Somebody else switched it on. Both can use it, but the speed is theirs to choose.
            who = "Bus Monitor" if self.gear.bus_monitor(a["path"]) else "Another program"
            self.shared = who
            if st["listen_only"]:
                self.step("listen", "bad", f"{who} has it, set to only listen")
                return self.fail(f"{who} is using this adapter", f"{who} switched it to only listen, and then nobody can ask the car a question.",
                                 [f"Stop the CAN source in {who}, then connect again.", "Or turn Listen Only off for that source there, and both can work side by side."], "bus-monitor" if who == "Bus Monitor" else "")
            speeds = [st["bitrate"]]
            frames, garbled = self._listen()
            quiet = not frames
            self.step("listen", "ok", f"{who} runs it at {st['bitrate'] // 1000} kbit/s, and it is shared. {self._heard_says(frames)}")
        else:
            if not wire.can_set():
                self.step("listen", "bad", "Not allowed to switch it on")
                return self.fail("The adapter is switched off", "This tool may not switch it on here. It gets that right when it is installed on the device.", [])
            told = []
            for speed in list(speeds):
                if self._stop():
                    raise Stopped
                self.step("listen", "run", f"Listening at {speed // 1000} kbit/s, and saying nothing")
                wire.up(speed, listen_only=True)
                frames, bad = self._listen()
                if frames >= 3:
                    speeds, quiet = [speed], False
                    told = [f"{speed // 1000} kbit/s. {self._heard_says(frames)}"]
                    break
                if bad:
                    # Something is there at another speed. A question at this one would disturb it.
                    garbled += bad
                    speeds.remove(speed)
            if not speeds:
                self.step("listen", "bad", "There is traffic, but none of it can be read")
                return self.fail("The wires talk, but make no sense", "Something is on them that is not at 500 or 250 kbit/s, or the two wires are swapped.",
                                 ["Is CAN H on pin 6 of the car's socket, and CAN L on pin 14?", "Some adapters have the two labels the wrong way round: swap them and try again.", "A car from before 2008 may use these pins for something else."])
            self.step("listen", "ok", told[0] if told else "Quiet. Many cars say nothing here until they are asked.")
        self._consent()
        self.step("ask", "run", "Asking what is there")
        unanswered = 0
        for speed in speeds:
            for ext in (False, True):
                if self._stop():
                    raise Stopped
                if not self.shared and not ext:
                    wire.up(speed, listen_only=False, one_shot=True)
                asker = Asker(wire.port(), ext, clock=self.clock)
                car = Car(asker, self._stop)
                try:
                    met = car.meet()
                except PortError:
                    if not quiet:
                        raise
                    met = False           # it could not send: on dead wires that is the answer
                unanswered += asker.stats.unanswered
                if met:
                    if not self.shared:
                        # From one try per frame to the normal way, for everything that follows.
                        asker.close()
                        wire.up(speed, listen_only=False)
                        asker = Asker(wire.port(), ext, clock=self.clock)
                        car.asker = asker
                    self.asker, self.car, self.speed = asker, car, speed
                    self.link_says = f"{speed // 1000} kbit/s, {'29' if ext else '11'} bit"
                    self.step("ask", "ok", f"It answers, at {self.link_says} addresses")
                    return
                asker.close()
                if quiet and (asker.stats.unanswered or asker.stats.garbled):
                    break                 # nobody even acknowledged: the other kind of address will not change that
        if quiet:
            self.step("ask", "bad", "Nobody is there" if unanswered else "No answer")
            return self.fail("The car does not answer", "Nothing on these two wires acknowledges a question." if unanswered else "Nothing came back.",
                             ["Turn the ignition on. The engine does not have to run. A push-button car: press Start without the brake.", "Press the plug all the way in, and check CAN H on pin 6 and CAN L on pin 14.",
                              "A car from before 2008 may not have CAN there. That needs an OBD-II plug (ELM327 or STN)."])
        if not self.shared:
            wire.up(speeds[0], listen_only=False)
        self.asker = Asker(wire.port(), False, clock=self.clock)
        self.car, self.speed = Car(self.asker, self._stop), speeds[0]
        self.link_says = f"{speeds[0] // 1000} kbit/s"
        self.step("ask", "warn", "The car is awake, but no module answers the standard questions")

    def _heard_says(self, frames: int) -> str:
        return f"The car is awake: {len(self.heard)} different messages." if frames else "Quiet."

    def _listen(self) -> tuple[int, int]:
        """(good frames, frames that make no sense) in a second, and which identifiers the car uses itself."""
        port, frames, bad = self.wire.port(), 0, 0
        try:
            end = self.clock() + LISTEN
            while self.clock() < end and not self._stop():
                f = port.recv(0.1)
                if f is None:
                    continue
                if f.error:
                    bad += f.garbled
                else:
                    frames += 1
                    self.heard.add((f.id, f.ext))
        finally:
            port.close()
        return frames, 0 if frames >= 3 else bad

    def _connect_elm(self) -> None:
        a = self.adapter
        elm = self.asker = Elm(self.gear.serial(a["path"], 38400), clock=self.clock)
        elm.halt = self._stop
        about = elm.start(115200 if a["sure"] else 38400)       # plugs with an STN chip talk faster
        self.step("adapter", "warn" if about["copy"] else "ok", about["says"])
        self.adapter = {**a, "about": about}
        if about["volts"] is not None and about["volts"] < 9:
            self.step("power", "bad", f"No battery voltage at the plug ({about['volts']:.1f} V)")
            return self.fail("The plug has no power from the car", "The car's socket gives 12 V all the time, even with the ignition off, and it is not there.",
                             ["Press the plug all the way in.", "The fuse of the lighter socket often feeds this one too: check it."])
        if about["volts"]:
            self.step("power", "ok", f"Battery {about['volts']:.1f} V at the car's socket")
        self._consent()
        self.step("ask", "run", "Trying every way a car can talk. This can take half a minute.")
        self.link_says = elm.connect()
        self.car = Car(elm, self._stop)
        if not self.car.meet():
            self.step("ask", "bad", "No answer")
            return self.fail("The car does not answer", "The adapter found a way to talk, but no module says what it can do.", ["Turn the ignition on and connect again."])
        self.step("ask", "ok", f"It answers over {self.link_says}")

    def _meet(self) -> None:
        car = self.car
        if car.units:
            names = [health.join([_unit(u) for u in car.units])]
            self.step("units", "ok", f"{len(car.units)} answer{'s' * (len(car.units) == 1)}: {names[0]}")
            self.step("car", "run", "Asking for its VIN")
            number = car.vin()
            self.vin = vins.decode(number) if number else {}
            if number and self.vin["ok"]:
                name = " ".join(str(x) for x in (self.vin["year"], self.vin["make"]) if x) or "Car"
                self.vehicle = self.store.meet(number, name, self.vin["make"], self.vin["year"])
                self.step("car", "ok" if self.vin["valid"] else "warn", self.store.car(self.vehicle)["name"])
            else:
                self.step("car", "warn", "It gives no VIN. Say which car it is.")
            self.state = "connected"
            self.post(self._scan, "Checking", wait=False)
        else:
            self.state = "limited"

    # Work -----------------------------------------------------------------------------------------

    def post(self, fn, says: str, wait: bool = True, timeout: float = 60.0):
        """Have the thread do something, and wait for what it returns."""
        w = {"fn": fn, "says": says, "done": False, "out": None, "error": None}
        with self.lock:
            if self.state not in ("connected", "limited"):
                raise Refused("Connect to a car first.")
            if len(self.work) > 5:
                raise Refused("It is still busy with what you asked before.")
            self.work.append(w)
            self.lock.notify_all()
            if not wait:
                return None
            until = time.monotonic() + timeout
            while not w["done"]:
                if time.monotonic() > until:
                    raise Refused("The car takes too long to answer. Try again.")
                self.lock.wait(0.5)
        if w["error"]:
            raise w["error"]
        return w["out"]

    def tell(self, done: int = 0, of: int = 0, says: str = "") -> None:
        if self.job:
            self.job.update(done=done, of=of, **({"says": says} if says else {}))

    def _serve(self) -> None:
        while not self.closing:
            with self.lock:
                if not self.work and self.clock() > self.live_until:
                    self.lock.wait(0.3)
                w = self.work.popleft() if self.work else None
            if self.clock() - self.seen > AWAY:
                return
            if w:
                self.cancel = False
                self.job = {"says": w["says"], "done": 0, "of": 0}
                try:
                    w["out"] = w["fn"]()
                except Refused as err:
                    w["error"] = err
                except (ElmError, PortError) as err:
                    w["error"] = Refused(str(err))
                    if getattr(err, "kind", "fault") not in ("cannot", "silent"):
                        raise                 # the adapter is gone, or as good as: _main says so
                except BaseException:
                    w["error"] = Refused("Something in this tool went wrong. Try again.")
                    raise
                finally:
                    with self.lock:
                        w["done"], self.job = True, None
                        self.lock.notify_all()
            elif self.clock() <= self.live_until:
                self.cancel = False
                try:
                    self._live()
                except ElmError as err:
                    if err.kind != "cannot":       # stopped in the middle of an answer
                        raise

    # Health ---------------------------------------------------------------------------------------

    def _need(self) -> Car:
        if self.state != "connected" or not self.car:
            raise Refused("This car does not answer the standard questions, so there is nothing to read here. The Modules page can still look for what else is there.")
        return self.car

    def make(self) -> str:
        c = self.store.car(self.vehicle) if self.vehicle else None
        return c["make"] if c else ""

    def _why_silent(self) -> str:
        return self.wire.trouble(self.speed) if self.wire else ""

    def _keep(self, values: dict) -> dict:
        now = self.clock()
        self.latest |= values
        self.latest_at |= dict.fromkeys(values, now)
        return values

    def _scan(self) -> dict:
        car, us = self._need(), self.store.get("us")
        self.tell(1, 6, "Reading the check engine light and the self-tests")
        out = {"t": time.time(), "monitors": car.monitors()}
        if not out["monitors"]["by"] and not self._stop():
            out["monitors"] = car.monitors()          # once more, before saying anything about it
        if self._stop():
            raise Refused("Stopped.")
        if not out["monitors"]["by"]:
            raise Refused(self._why_silent() or "The car stopped answering. Is the ignition still on? Turn it on and check again.")
        for n, (name, service, says) in enumerate((("stored", 3, "Reading stored codes"), ("pending", 7, "Reading pending codes"), ("permanent", 0x0A, "Reading permanent codes"))):
            self.tell(n + 2, 6, says)
            out[name] = car.codes(service)
            if service == 3 and car.units[0].key not in out[name]:
                out[name] = car.codes(service)
                out["unread"] = car.units[0].key not in out[name]
        self.tell(5, 6, "Reading what was kept with them")
        out["frames"] = car.freeze() if out["monitors"]["count"] or any(out["stored"].values()) or any(out["pending"].values()) else []
        keys = [k for k in ("05", "0C", "0D", "42", "30", "31", "21", "4D", "4E", "A6") if k in car.keys()]
        out["values"] = self._keep(car.values(keys))
        if self._stop():
            raise Refused("Stopped.")
        c = self.store.car(self.vehicle) if self.vehicle else None
        rows = health.merge(out, self.make())
        out["codes"] = rows
        out["readiness"] = health.readiness(out["monitors"], c["year"] if c else self.vin.get("year"))
        out["verdict"] = health.verdict(out, rows, us)
        for f in out["frames"]:
            f["says"] = health.frame_words(f, us)
        self.scan = out
        self._keep_by_itself(out)
        return out

    def _keep_by_itself(self, scan: dict) -> None:
        """A history nobody has to think of: a snapshot when something changed since the last one, or once a day."""
        if not self.vehicle:
            return
        last = next(iter(self.store.snapshots(self.vehicle)), None)
        if last is None or time.time() - last["t"] > 86400 or set(last["codes"]) != {c["code"] for c in scan["codes"]}:
            self.store.snapshot(self.vehicle, "By itself, after a check" if last else "First check", self._everything(scan))

    def _everything(self, scan: dict) -> dict:
        """All a snapshot holds: the check, every value at this moment, software numbers, misfires and the units."""
        car = self.car
        self.tell(0, 0, "Keeping every value of this moment")
        values = dict(scan["values"]) | self._keep(car.values(car.keys()))
        self._count(True)
        return {"scan_t": scan["t"], "monitors": scan["monitors"], "codes": scan["codes"], "readiness": scan["readiness"], "verdict": scan["verdict"], "frames": scan["frames"], "values": values,
                "software": car.software(), "misfires": {str(k): v for k, v in self.counts.items()}, "modules": self.modules, "link": self.link_says}

    def snapshot(self, why: str) -> int:
        if not self.vehicle:
            raise Refused("Say which car this is first, on the Car page.")

        def go() -> int:
            return self.store.snapshot(self.vehicle, why, self._everything(self._scan()))
        return self.post(go, "Taking a snapshot", timeout=90)

    def moving(self) -> bool:
        at = self.latest_at.get("0D")
        return bool(at and self.clock() - at < 6 and self.latest.get("0D"))

    def clear_check(self) -> dict:
        """Before clearing: is it safe, what is there, and a snapshot of it."""
        def go() -> dict:
            car = self._need()
            now = self._keep(car.values(["0D", "0C"]))
            if now.get("0D"):
                raise Refused("The car is moving. Stop, and put it in Park first.")
            scan = self._scan()
            kept = self.store.snapshot(self.vehicle, "Before clearing the codes", self._everything(scan)) if self.vehicle else None
            return {"speed": now.get("0D"), "running": (now.get("0C") or 0) > 200, "codes": [c["code"] for c in scan["codes"]], "frames": len(scan["frames"]), "tests": sum(scan["monitors"]["tests"].values()), "kept": kept}
        return self.post(go, "Keeping everything first", timeout=90)

    def clear(self, standing: bool) -> dict:
        def go() -> dict:
            car = self._need()
            now = car.values(["0D", "0C"])          # again, at the last moment
            if now.get("0D"):
                raise Refused("The car is moving. Nothing was cleared.")
            if "0D" not in now and not standing:
                raise Refused("This car does not say how fast it goes. Confirm that it stands still.")
            log.info("clearing codes")
            said = car.clear()
            self.tell(0, 0, "Waiting, then reading them again")
            time.sleep(CLEARING)
            scan = self._scan()
            left = [c["code"] for c in scan["codes"]]
            refused = [(u, why) for u, why in said.items() if why]
            if not said:
                says, tone = "The car did not answer. Nothing was cleared.", "bad"
            elif refused and len(refused) == len(said):
                says, tone = "The car refused. Switch the engine off, leave the ignition on, and try again.", "bad"
            elif [c for c in scan["codes"] if c["kinds"] != ["permanent"]]:
                says, tone = f"Cleared, but {health.join([c['code'] for c in scan['codes'] if c['kinds'] != ['permanent']])} came straight back: that fault is there right now.", "warn"
            else:
                says, tone = "Cleared. " + ("A permanent code stays until the car has tested itself: that is how it should be." if left else "The self-tests start again, so an inspection has to wait."), "ok"
            return {"says": says, "tone": tone, "left": left, "scan": scan}
        return self.post(go, "Clearing", timeout=60)

    # Live values ------------------------------------------------------------------------------------

    def watch(self, keys: list[str]) -> None:
        """Ask for these until told otherwise, or until the page goes quiet."""
        car = self._need()
        have = car.keys()
        with self.lock:
            self.live_keys = [k for k in keys if k in have][:80]
            self.live_until = self.clock() + LEASE
            self.lock.notify_all()

    def _count(self, now: bool = False) -> None:
        """Misfires by cylinder, from the car's own test results. They change slowly."""
        if now or self.clock() - self.counted > 5:
            self.counted = self.clock()
            self.counts = obd.misfires(self.car.tests((0xA1, 0xAD)))

    def _live(self) -> None:
        car, keys = self.car, list(self.live_keys)
        started = self.clock()
        fast = [k for k in keys if not obd.PIDS[k].slow]
        slow = [k for k in keys if obd.PIDS[k].slow]
        n = 6
        turn = [slow[(self.turn * n + i) % len(slow)] for i in range(min(n, len(slow)))] if slow else []
        if not self.rows:
            turn = slow                 # everything once, so that no tile stays empty
        self.turn += 1
        always = ["0D"] if "0D" in car.keys() and "0D" not in fast else []
        got = self._keep(car.values(fast + turn + always))
        self.quiet = 0 if got or not keys or self._stop() else self.quiet + 1
        if self.quiet >= 6:
            why = self._why_silent()
            if why:
                raise PortError(why)
            raise Silent("The car stopped answering. That is what it does when the ignition is turned off.")
        if self.counts is not None and self.want_misfires:
            self._count()
        if self._stop():
            return
        t = time.time()
        shown = {k: self.latest[k] for k in keys if k in self.latest and self.clock() - self.latest_at[k] < 30}
        with self.lock:
            self.seq += 1
            self.rows.append((self.seq, t, {k: v for k, v in got.items() if k in keys}))
        try:
            if self.recorder and shown and not self.recorder.add(t, shown):
                self.stop_recording("The file is full, so the recording stopped.")
        except (OSError, ValueError):
            self.stop_recording("This device's storage is full, so the recording stopped.")
        rest = 0.12 - (self.clock() - started)
        if rest > 0:
            time.sleep(rest)            # eight times a second is as fast as anybody can read

    want_misfires = False

    def record(self, keys: list[str]) -> None:
        self._need()
        if self.recorder:
            raise Refused("It is already recording.")
        c = self.store.car(self.vehicle) if self.vehicle else None
        have = self.car.keys()
        self.recorded = None
        self.recorder = Recorder(self.folder / "recordings", c["name"] if c else "Car", [k for k in keys if k in have][:80], self.store.get("us"))

    def stop_recording(self, why: str = "") -> dict | None:
        r, self.recorder = self.recorder, None
        if not r:
            return self.recorded
        try:
            r.close()
        except OSError:
            pass
        if not r.rows:
            r.path.unlink(missing_ok=True)
            self.recorded = {"name": "", "rows": 0, "why": why}
        else:
            self.recorded = {"name": r.path.name, "rows": r.rows, "seconds": round(time.time() - r.start), "why": why}
        return self.recorded

    # Control units ------------------------------------------------------------------------------------

    def look(self, deep: bool) -> dict:
        def go() -> dict:
            if deep and self.car.units:
                now = self._keep(self.car.values(["0D"]))
                if now.get("0D"):
                    raise Refused("The car is moving. Looking address by address is for a car that stands still.")
            heard = set(self.heard) | (self.traffic.heard() - self.asker.sent if self.traffic and self.traffic.alive() else set())
            # What the car sends by itself is not a diagnostic address. The standard's own ones are, whoever was heard on them.
            heard = {(i, x) for i, x in heard if not (x and i & 0x1FFE0000 == 0x18DA0000)}
            found = self.car.look(heard, deep, lambda n, of, got: self.tell(n, of, f"Asking every address, {got} found"))
            out = []
            for n, u in enumerate(found):
                if self._stop():
                    break
                self.tell(n, len(found), "Reading each module")
                try:
                    out.append(self.car.unit(u, self.make()))
                except ElmError as err:
                    if err.kind != "cannot":
                        raise
                    out.append({"key": u.key, "answers": f"{u.rx:03X}", "name": uds.unit_name(u.key, self.make()), "identity": [], "codes": None, "why": str(err), "slow": False})
            for one in out:
                for c in one["codes"] or []:
                    c.update({k: v for k, v in codes.explain(c["code"], c["ftb"], self.make()).items() if k in ("full", "name", "says", "why", "check", "kind", "urgency", "urgency_says", "tone", "own", "source")})
            stopped = self._stop()
            self.modules = {"t": time.time(), "deep": deep, "stopped": stopped, "units": out, **modules_says(out)}
            return self.modules
        return self.post(go, "Asking who is there", timeout=240)


def modules_says(units: list[dict]) -> dict:
    """The sentence on top of the list of modules. One whose faults cannot be read is not one without any."""
    read, bad = [u for u in units if u["codes"] is not None], [u for u in units if u["codes"]]
    count, now = sum(len(u["codes"]) for u in bad), sum(c["state"] == "now" for u in bad for c in u["codes"])
    missed = len(units) - len(read)
    more = f" {missed} could not be read." if missed else ""

    def modules(n: int) -> str:
        return f"{n} module{'s' * (n != 1)}"
    if not units:
        return {"says": "No module answered.", "tone": "warn"}
    if not read:
        return {"says": f"{modules(len(units))} answer{'s' * (len(units) == 1)}, but their faults cannot be read.", "tone": "warn"}
    if not bad:
        return {"says": f"{modules(len(read))} read, and none holds a fault.{more}", "tone": "" if missed else "ok"}
    return {"says": f"{count} fault{'s' * (count != 1)} in {health.join([u['name'] for u in bad])}" + (f". {now} of them {'is' if now == 1 else 'are'} there right now." if now else ".") + more, "tone": "warn"}


def _unit(u) -> str:
    name = uds.unit_name(u.key)
    return name if name.startswith("Module") else name[0].lower() + name[1:]


def read_csv(path: Path) -> dict:
    """A recording as columns, for the chart."""
    with path.open(newline="") as f:
        rows = list(csv.reader(io.StringIO(f.read(Recorder.MOST + 4096))))
    if len(rows) < 2:
        return {"names": [], "columns": []}
    step = max(1, len(rows) // 4000)
    body = rows[1::step]

    def number(x: str):
        try:
            return float(x)
        except ValueError:
            return None
    columns = [[number(r[i]) if i < len(r) else None for r in body] for i in range(1, len(rows[0]))]
    keep = [i for i, c in enumerate(columns) if i == 0 or any(v is not None for v in c)]
    return {"names": [rows[0][1:][i] for i in keep], "columns": [columns[i] for i in keep]}
