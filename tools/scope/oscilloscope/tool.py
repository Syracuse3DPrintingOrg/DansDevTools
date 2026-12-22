"""The scope behind the page.

One thread owns the scope: it finds it, gives it its firmware, keeps the stream going while somebody looks, finds the
trigger, and makes the pictures. With nobody looking it lets the scope go, and with no scope it looks for one every few
seconds in sysfs, which opens nothing. This file loads no numpy: what needs it is loaded when a scope is there."""

from __future__ import annotations

import errno
import json
import logging
import struct
import threading
import time
from pathlib import Path

from . import gear, hantek, plan, words
from .hantek import ScopeError, Setup
from .rules import ACROSS, DEFAULTS, Store, ToolError, change, choice, number, sound

log = logging.getLogger("scope")
LOOK_EVERY = 4.0                              # seconds between looks for a scope
LINGER = 8.0                                  # seconds the scope goes on after the last page has gone
PACE = 1 / 25                                 # seconds between pictures
MEASURE_EVERY = 0.25
GUESS_EVERY = 1.0
WAKES = 3.0                                   # seconds a scope may take to come back with its firmware


class Tool:
    def __init__(self, folder: Path, bus, demo=None, clock=time.monotonic, wall=time.time, sleep=None) -> None:
        self.folder, self.bus, self.demo, self.clock, self.wall = folder, bus, demo, clock, wall
        self.store = Store(folder)
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.sleep = sleep or (lambda s: (self.wake.wait(s), self.wake.clear()))
        self.settings = sound(self.store.load("settings"))
        self.cal = self.store.load("calibration", {}) or {}
        self.until = 0.0                      # looked at until
        self.listeners: list = []
        self.closing = False
        self.thread: threading.Thread | None = None
        # The scope
        self.scope = self.stream = self.ring = None
        self.found: dict | None = None
        self.trouble = ""
        self.boots = 0.0                      # when a scope was given its firmware
        self.boot_tries = 0
        self.limit = hantek.STREAM_MOST
        self.next_look = 0.0
        self.met = ("", 0.0)                  # the USB device that was seen last, and since when
        self.glanced = 0.0
        self.caught = 0.0                     # when a trigger came while nobody was looking
        # What it is doing
        self.running, self.single, self.armed_at = True, False, 0.0
        self.hunter = None
        self.searched = 0
        self.last_trig = 0.0
        self.last_picture = 0.0
        self.changed = True                   # the settings are not yet the scope's
        self.stumbles: list[float] = []       # when the stream had to be started again
        self.redraw = False                   # a stopped picture has to be drawn again
        self.dc = [0.0, 0.0]
        self.capture = None
        self.shown = (0.0, 0.0)
        self.state_word = "wait"
        self.job = None                       # something that needs the scope to itself: (name, a function)
        self.job_name, self.job_error = "", ""
        self.average = None
        self.rooms = None
        # What was worked out
        self.n, self.traces, self.body = 0, [], {}
        self.facts = {"n": 0, "rev": 0, "state": "wait", "rate": 0, "t0": 0, "t1": 0, "traces": [], "hole": False, "short": False, "made": 0, "mv": 0}
        self.rev = 0
        self.measured: dict = {}
        self.mv, self.measured_at, self.guessed_at = 0, 0.0, 0.0
        self.bits: dict | None = None
        self.stats = None
        self.said = {"title": "", "text": "", "next": [], "kind": "none"}
        self.test = None                      # a guided test (guides.py)
        self.mask = None                      # a pass and fail band (mask.py)
        from .shelf import Shelf
        self.shelf = Shelf(folder / "kept")
        self.bench = None                     # network scopes (bench.py), made when first asked for

    # ---------- For the page ----------

    def look(self) -> None:
        """Somebody is looking."""
        first = self.clock() > self.until
        self.until = self.clock() + LINGER
        self.caught = 0.0
        if first:
            self.next_look = 0.0
            self.wake.set()

    def glance(self) -> None:
        """Somebody has a page open that needs no pictures: only see whether a scope is there."""
        if not self.found and self.clock() - self.glanced > 1.0:
            self.glanced = self.clock()
            self.next_look = 0.0
            self.wake.set()

    def set(self, asked: dict) -> dict:
        with self.lock:
            was, now = self.settings, change(self.settings, asked)
            if now["trigger"]["mode"] != was["trigger"]["mode"] or now["trigger"] != was["trigger"]:
                self.last_trig = self.clock()
            self.settings = now
            self._touched()
            self.store.save("settings", {k: v for k, v in now.items()})
        return self.state()

    def _touched(self) -> None:
        self.rev += 1
        self.average = None
        self.stats = None
        if self.running or self.single:
            self.changed = True
        else:
            self.redraw = True
        self.wake.set()

    def do(self, what: str) -> dict:
        with self.lock:
            choice(what, ("run", "stop", "single", "auto", "half", "clear", "centre"))
            if what in ("run", "single", "auto") and not self.found:
                raise ToolError("There is no oscilloscope connected.")
            if what == "stop":
                self.stop()
            elif what == "run":
                self.running, self.single, self.changed, self.last_trig = True, False, True, self.clock()
            elif what == "single":
                self.running, self.single, self.changed, self.armed_at = True, True, True, self.clock()
            elif what == "auto":
                from .auto import auto
                self.begin("Looking at the signal", auto)
            elif what == "half":
                m = (self.measured.get("ch") or {}).get(str(self.settings["trigger"]["source"]))
                if not m or m["v"].get("max") is None:
                    raise ToolError("There is no signal yet to take the level from.")
                self.settings["trigger"]["level"] = (m["v"]["max"] + m["v"]["min"]) / 2 if m["quiet"] else (m["v"]["high"] + m["v"]["low"]) / 2
                self._touched()
            elif what == "clear":
                self.stats = self.average = None
                if self.mask:
                    self.mask.clear()
                self.rev += 1
            elif what == "centre":
                self.settings["pos"] = 0.0
                self._touched()
            self.wake.set()
        return self.state()

    def stop(self) -> None:
        if self.running:
            self.running = self.single = False
            self.redraw = True
            self.rev += 1

    def ready(self, wait: float = 1.5) -> None:
        """Wait out the moment after a change in which there is no capture. Called without the lock."""
        end = time.monotonic() + wait
        while (self.job or (self.capture is None and self.running and self.found)) and time.monotonic() < end:
            self.look()
            time.sleep(0.02)

    def begin(self, name: str, work) -> None:
        """Have the scope's thread do something that takes a while and needs the scope to itself."""
        if not self.found:
            raise ToolError("There is no oscilloscope connected.")
        if self.job:
            raise ToolError("The scope is busy for a moment. Try again.")
        self.job, self.job_name, self.job_error = work, name, ""
        if self.scope is None:
            self.next_look = 0.0
        self.rev += 1
        self.wake.set()

    def state(self) -> dict:
        with self.lock:
            s = self.settings
            rate, n, burst = plan.sampling(s, self.limit, self._waiting())
            out = {
                "rev": self.rev, "settings": s, "running": self.running, "single": self.single, "busy": self.job_name,
                "job_error": self.job_error, "trouble": self.trouble, "scope": self.found, "rate": rate, "burst": burst,
                "ranges": [plan.range_for(s, i, self.dc[i]) for i in (0, 1)], "limit": self.limit, "limit_low": self.limit < hantek.STREAM_MOST,
                "capture": None, "calibrated": self._calibrated(), "test": self.test.view() if self.test else None,
                "mask": self.mask.view() if self.mask else None, "refs": self.shelf.shown(), "clock": self.wall(),
                "analyzer": not self.found and hantek.in_analyzer_mode(self.bus) if not self.demo else False,
            }
            if self.capture is not None and not self.running:
                c = self.capture
                lo, hi = c.span
                out["capture"] = {"source": c.source, "rate": c.rate, "from": (lo - c.trig) / c.rate, "to": (hi - c.trig) / c.rate, "samples": hi - lo,
                                  "holes": bool(c.holes)}
            if self.demo:
                out["demo"] = self.demo.view()
            return out

    def picture(self, since: int, mv: int) -> tuple[int, bytes] | None:
        """The newest picture's bytes, with the measurements when the page has older ones."""
        with self.lock:
            if not self.n or self.n == since:
                return None
            fresh = self.mv != mv
            if fresh not in self.body:
                facts = dict(self.facts)
                if fresh:
                    facts["mv"], facts["m"], facts["said"] = self.mv, self.measured, self.said
                head = json.dumps(facts, separators=(",", ":"), allow_nan=False).encode()
                head += b" " * (-len(head) % 4)
                self.body[fresh] = struct.pack("<4sI", b"SCOP", len(head)) + head + b"".join(self.traces)
            return self.n, self.body[fresh]

    def summary(self) -> dict:
        """For the launcher, from memory."""
        with self.lock:
            if self.mask and self.mask.fails and self.mask.on:
                return {"text": f"Mask: {self.mask.fails} failed", "tone": "bad", "badge": "!",
                        "alerts": [{"id": f"mask-{self.mask.began:.0f}", "title": "Mask test failed", "text": "A signal left its band.", "tone": "bad"}]}
            if self.caught:
                return {"text": "The trigger came", "tone": "ok", "badge": "1",
                        "alerts": [{"id": f"caught-{self.caught:.0f}", "title": "The oscilloscope caught it", "text": "The trigger came. Open the oscilloscope to look at it.", "tone": "ok"}]}
            if self.single and self.found:
                return {"text": "Waiting for a trigger", "tone": "ok"}
            if self.found:
                return {"text": f"{self.found['name']} connected", "tone": "ok"}
            return {"text": self.trouble or "No oscilloscope connected", **({"tone": "warn"} if self.trouble else {})}

    # ---------- The thread ----------

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="scope", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.closing = True
        self.wake.set()
        if self.thread:
            self.thread.join(5)
        self.release()
        if self.bench:
            self.bench.close()

    def _loop(self) -> None:
        while not self.closing:
            try:
                self.step()
            except ScopeError as err:
                self._fell_over(str(err), err.errno)
            except Exception:                 # a fault of ours must not end the scope for good
                log.exception("the scope's thread")
                self._fell_over("Something went wrong inside the tool. It is starting over.", 0)
                time.sleep(1.0)

    def wanted(self) -> bool:
        return self.clock() < self.until or bool(self.job) or (self.running and self.single and self.scope is not None) or bool(self.mask and self.mask.on)

    def step(self) -> None:
        """One turn. Returns after a picture, or after a rest."""
        now = self.clock()
        if self.scope is None or not self.wanted():
            if self.scope is not None:
                self.release()
            if now >= self.next_look:
                self.next_look = now + LOOK_EVERY
                self.find()
            if self.scope is None:
                if self.redraw and self.capture is not None:
                    self._draw_stopped()
                    return
                return self.sleep(0.5 if self.wanted() or self.boots else LOOK_EVERY)
        if self.job:
            return self._work()
        with self.lock:
            if self.running and self.changed:
                self._configure()
        if not self.running:
            if self.redraw:
                self._draw_stopped()
            else:
                self._still_there()
                self.sleep(0.5)
            return
        if self.burst:
            self._burst()
        else:
            self._stream()

    def _fell_over(self, text: str, code: int | None) -> None:
        with self.lock:
            gone = code in (errno.ENODEV, errno.ESHUTDOWN)
            self.release()
            self.trouble = "" if gone and not self.capture else text
            self.job = None
            self.job_name = ""
            if gone:
                self.found = None
                self.running, self.single = True, False
            self.next_look = self.clock() + (1.0 if gone else 3.0)
            self.rev += 1
        self._tell()

    def _still_there(self) -> None:
        """A stopped scope sends nothing, so a plug that is pulled shows only here."""
        if self.clock() >= self.next_look:
            self.next_look = self.clock() + 2.0
            if self.scope and self.scope.entry not in self.bus.list():
                raise ScopeError(errno.ENODEV, "The scope was unplugged.")

    def find(self) -> None:
        """Look for a scope, and wake it when somebody wants it."""
        now, there = self.clock(), hantek.find(self.bus)
        with self.lock:
            if not there:
                waiting = self.boots and now - self.boots < WAKES
                if self.found and not waiting:
                    self.found, self.rev = None, self.rev + 1
                    self._tell()
                if self.boots and not waiting:
                    self.boots = 0.0
                    self.trouble = "The scope took its program and did not come back. Unplug it, wait two seconds and plug it back in."
                    self.rev += 1
                return
            entry, model, warm = there[0]
            if self.met[0] != entry.node:
                self.met = (entry.node, now)
            facts = {"id": model.id, "name": model.name, "note": model.note, "couples": model.couples, "slow": entry.speed < 480, "ready": warm, "path": entry.path}
            if facts != self.found:
                self.found, self.rev = facts, self.rev + 1
            if not self.wanted():
                return
        try:
            if not warm:
                if self.boots and now - self.boots < WAKES:
                    return
                if self.boot_tries >= 3:
                    return
                self.boot_tries += 1
                hantek.load_firmware(self.bus, entry, model)
                self.boots, self.next_look = self.clock(), self.clock() + 0.3
                return
            self.scope = hantek.Hantek(self.bus, entry, model)
        except ScopeError as err:
            self._say(str(err))
            return
        except OSError as err:
            if err.errno == errno.EACCES and now - self.met[1] < 2.0:
                self.next_look = now + 0.2    # it is new, and udev has yet to say who may open it
                return
            self._say(str(hantek.explain(err, entry.node)))
            return
        from .measure import Statistics
        from .stream import Ring
        self.boots, self.boot_tries = 0.0, 0
        self.stats = Statistics()
        self.ring = self.ring or Ring()
        self.changed, self.last_trig = True, self.clock()
        self._say("")
        log.info("%s on %s", model.name, entry.path)

    def _say(self, text: str) -> None:
        with self.lock:
            if text != self.trouble:
                self.trouble = text
                self.rev += 1
        self._tell()

    def release(self) -> None:
        """Let the scope go, for another program to use."""
        with self.lock:
            if self.stream:
                self.stream.stop()
                self.stream = None
            if self.scope:
                self.scope.close()
                self.scope = None
            self.hunter = None

    # ---------- Sampling ----------

    def _waiting(self) -> bool:
        return self.single or self.settings["trigger"]["mode"] == "normal"

    def _calibrated(self) -> dict | None:
        got = self.cal.get(self.found["id"]) if self.found else None
        return {"at": got.get("at"), "zero": bool(got.get("zero")), "gain": bool(got.get("gain"))} if got else None

    def scale(self, ch: int, span: float, fast: bool) -> tuple[float, float]:
        """(k, b) for a channel in a range: volts at the probe's tip are code * k + b."""
        c, cal = self.settings["ch"][ch], self.cal.get(self.found["id"] if self.found else "", {})
        zero = cal.get("zero", {}).get(f"{ch}/{span:g}/{'fast' if fast else 'slow'}", hantek.ZERO)
        gain = cal.get("gain", {}).get(f"{ch}/{span:g}", 1.0)
        k = 2 * span / 256 * gain * c["probe"]
        return k, -zero * k - (self.dc[ch] if c["coupling"] == "nodc" else 0.0)

    def _configure(self) -> None:
        """Make the scope sample as the settings ask. A change that is only of the picture leaves the stream alone."""
        s = self.settings
        rate, n, burst = plan.sampling(s, self.limit, self._waiting())
        self.spans = [plan.range_for(s, i, self.dc[i]) for i in (0, 1)]
        self.setup(Setup(rate, n, list(self.spans), [s["ch"][i]["coupling"] == "ac" for i in (0, 1)]), burst)
        self.changed = False
        self.k, self.b = zip(*(self.scale(i, self.spans[i], burst) for i in (0, 1)))
        self._new_hunter()

    def setup(self, want: Setup, burst: bool = False) -> None:
        """Put the scope into a state, and start the stream unless it is for bursts."""
        same = self.scope.now == want and self.burst == burst if self.scope.now else False
        if same and (burst or (self.stream and self.stream.is_alive() and not self.stream.error)):
            return
        if self.stream:
            self.stream.stop()
            self.stream = None
        try:
            self.scope.setup(want)
        except OSError as err:
            raise hantek.explain(err, self.scope.entry.node) from err
        self.burst = burst
        self.searched = 0
        if self.capture is not None and getattr(self.capture, "ring", None) is self.ring:
            self.capture = None               # its samples are about to be written over
        self.rate, self.width = want.rate, want.channels
        if not burst:
            from .stream import Stream
            self.fresh = threading.Event()
            self.stream = Stream(self.scope, self.ring, self.fresh.set, self.clock)
            self.stream.start()

    turn = 0.0
    burst = False
    rate, width = 1e6, 2
    spans = [5.0, 5.0]
    k, b = (1.0, 1.0), (0.0, 0.0)

    def _new_hunter(self) -> None:
        from .trigger import Hunter
        t = self.settings["trigger"]
        i = t["source"]
        level = (t["level"] - self.b[i]) / self.k[i]
        # A fifth of a division, and never less than the converter's own flicker.
        band = max(1.5, 0.2 * self.settings["ch"][i]["vdiv"] / abs(self.k[i]))
        self.hunter = Hunter(level, band, t["kind"], t["width"] * self.rate, t["high"])

    def _capture_kw(self, triggered: bool, trig: float) -> dict:
        s = self.settings
        return {"rate": self.rate, "k": list(self.k), "b": list(self.b), "channels": [s["ch"][0]["on"], s["ch"][1]["on"] and self.width == 2],
                "trig": trig, "source": self.found["name"] if self.found else "", "triggered": triggered}

    def _stream(self) -> None:
        """Wait for samples, look for the trigger in every one of them, and show a picture when it is time."""
        from .capture import RingCapture
        from .stream import SKIP
        stream, now = self.stream, self.clock()
        # A long picture is a lot to draw and moves slowly, so it comes less often.
        wait = self.last_picture + max(PACE, ACROSS * self.settings["tdiv"] / 200) - now
        if wait > 0:
            self.sleep(wait)
        elif not self.fresh.is_set():
            self.fresh.wait(0.1)
        self.turn = self.clock()
        self.fresh.clear()
        if stream.error:
            raise stream.error
        if stream.stumbled:
            with self.lock:
                self.stumbles = [s for s in self.stumbles if self.clock() - s < 10] + [self.clock()]
                if len(self.stumbles) > 5:
                    self.stumbles = []
                    raise ScopeError(errno.EPROTO, "The scope keeps breaking off. Try another cable, and a socket of the device itself instead of a hub.")
                self.scope.now, self.changed = None, True
                self._configure()
            return
        with self.lock:
            if self.changed or not self.running or self.job:
                return
            self._keeping_up(stream)
            now, n = self.clock(), self.width
            t0, t1 = plan.view(self.settings)
            newest, before, after = self.ring.written // n, max(0.0, -t0) * self.rate, max(0.0, t1) * self.rate
            oldest = max(-(-self.ring.oldest // n), SKIP // n)
            window = t1 - t0
            if window >= plan.ROLL and not self._waiting() and self.settings["trigger"]["mode"] == "auto":
                if newest > oldest:
                    self._show(RingCapture(self.ring, n, **self._capture_kw(False, newest - t1 * self.rate)), "roll")
                return
            hi = int(newest - after - 10)
            lo = max(self.searched, int(oldest + before + 10))
            if not self._waiting() and hi - lo > 1 << 20:
                lo = hi - (1 << 20)           # a live picture needs the newest, not all of them
            got = None
            if hi - lo > 8:
                seen, source = RingCapture(self.ring, n, **self._capture_kw(False, 0)), self.settings["trigger"]["source"]
                near = hi - max(65536, int(1.5 * window * self.rate))
                hits = x = None
                if not self._waiting() and near > lo:            # the last trigger is wanted, and is mostly close to the end
                    self.hunter.side = None
                    x, hits = seen.take(source, near, hi), None
                    hits = self.hunter.feed(x, near)
                    lo = near if hits.size else lo
                if hits is None or not hits.size:
                    if lo != self.searched:
                        self.hunter.side = None
                    x = seen.take(source, lo, hi)
                    hits = self.hunter.feed(x, lo)
                self.searched = hi
                if hits.size:
                    at = int(hits[0] if self.single else hits[-1])
                    got = self._fine(x, at, lo)
            if got is not None:
                self.last_trig = now
                self._show(RingCapture(self.ring, n, **self._capture_kw(True, got)), "trig", losses=True)
                if self.single:
                    self._caught()
            elif self._waiting():
                if now - self.last_trig > 0.5 and self.state_word != "wait":
                    self.state_word = "wait"
                    self._announce()
            elif now - self.last_trig > max(0.15, 1.5 * window + 0.1) and hi > oldest + before:
                self._show(RingCapture(self.ring, n, **self._capture_kw(False, float(hi))), "free", losses=True)

    def _fine(self, x, at: int, base: int) -> float:
        """The trigger's place between two samples."""
        from .trigger import edges, exact
        a = max(0, at - base - 402)
        piece = x[a:at - base + 2]
        import numpy as np
        rising = np.array([bool(piece[-1] > piece[0]) if piece.size > 1 else True])
        kind = self.settings["trigger"]["kind"]
        if kind in ("rise", "fall"):
            rising[0] = kind == "rise"
        elif kind in ("longer", "shorter"):
            rising[0] = not self.settings["trigger"]["high"]
        else:
            _, ways = edges(piece, self.hunter.level, self.hunter.band)
            if ways.size:
                rising[0] = ways[-1]
        return base + a + float(exact(piece, np.array([at - base - a]), rising, self.hunter.level, self.hunter.band)[0])

    def _keeping_up(self, stream) -> None:
        """When the USB cannot carry what was asked of it, ask for less, and say so."""
        share, often = stream.losses.share(self.clock()), stream.losses.often(self.clock())
        if share > 0.01 and often >= 5:       # once is the computer being busy, all the time is the link
            flow = stream.scope.now.flow
            lower = sorted(r * self.width for r in hantek.RATES if r * self.width < flow)
            if lower and flow > 4e6:
                self.limit = lower[-1]
                log.warning("%.0f %% of the samples were lost at %.0f MB/s, going down to %.0f", share * 100, flow / 1e6, self.limit / 1e6)
                self.changed, self.rev = True, self.rev + 1

    def _burst(self) -> None:
        """Start, take what the scope's 2 KB let through whole, stop, and look for the trigger in it."""
        import numpy as np
        from .capture import Kept
        wait = self.last_picture + PACE - self.clock()
        if wait > 0:
            self.sleep(wait)
        self.turn = self.clock()
        if self.rooms is None:
            self.rooms = (np.zeros(5120, np.uint8), [np.zeros(4096, np.uint8), np.zeros(512, np.uint8), np.zeros(512, np.uint8)])
        room, catchers = self.rooms
        try:
            got = self.scope.burst(room, catchers)
        except OSError as err:
            raise hantek.explain(err, self.scope.entry.node) from err
        if not got:
            return
        with self.lock:
            if self.changed or not self.running or self.job:
                return
            n, now = self.width, self.clock()
            good = room[hantek.SETTLE - 1024:hantek.BURST_SURE - 1024].copy()
            data = [good[ch::n] if ch < n else None for ch in (0, 1)]
            t0, t1 = plan.view(self.settings)
            before, after = int(max(0.0, -t0) * self.rate) + 9, int(max(0.0, t1) * self.rate) + 9
            x = data[self.settings["trigger"]["source"]]
            self.hunter.side = self.hunter.last = None
            hits = self.hunter.feed(x, 0)
            hits = hits[(hits >= before) & (hits < x.size - after)]
            if hits.size:
                self.last_trig = now
                self._show(Kept(data, **self._capture_kw(True, self._fine(x, int(hits[0]), 0))), "trig")
                if self.single:
                    self._caught()
            elif not self._waiting() and now - self.last_trig > 0.2:
                self._show(Kept(data, **self._capture_kw(False, float(before))), "free")
            elif self._waiting() and self.state_word != "wait":
                self.state_word = "wait"
                self._announce()

    def _caught(self) -> None:
        self.running = self.single = False
        self.caught = self.wall() if self.clock() > self.until else 0.0
        self.state_word = "stop"
        self.facts["state"] = "stop"
        self.rev += 1
        self.facts["rev"] = self.rev
        if self.stream:
            self.stream.stop()                # so that what was caught stays
            self.stream = None
        self.scope.now = None

    # ---------- Pictures ----------

    def _show(self, capture, word: str, losses: bool = False) -> None:
        if losses and self.stream:
            n = self.width
            capture.holes = [(r[0] // n, r[1] // n) for r in self.stream.losses.recent]
        self.capture, self.state_word = capture, word
        self.last_picture = self.turn         # when the work on it began, or the work would be added to every pause
        self._draw(capture, word)
        self._announce()                      # the picture goes out now, and the numbers with the next one
        if self.clock() >= self.measured_at:
            began = self.clock()
            self._measure(capture, live=True)
            # On a small computer the numbers take a while. They come less often there, so that the picture does not wait.
            self.measured_at = began + max(MEASURE_EVERY, 6 * (self.clock() - began))

    def _draw(self, capture, word: str) -> None:
        import numpy as np
        from . import picture
        s = self.settings
        t0, t1 = plan.view(s)
        start, stop = capture.trig + t0 * capture.rate, capture.trig + t1 * capture.rate
        how, about, parts = s["acquire"], [], []
        size = 256 if capture.bits == 8 else 1
        for ch in (0, 1):
            if not capture.on[ch]:
                continue
            got = self._averaged(capture, ch, start, stop) if how == "average" and self.running and word in ("trig", "free") else None
            got = got or picture.draw(capture, ch, start, stop, "peak" if how == "peak" else "smooth")
            if not got:
                continue
            about.append({"ch": ch, "at": (got["at"] - capture.trig) / capture.rate, "step": got["step"] / capture.rate, "n": int(got["lo"].size),
                          "two": got["hi"] is not None, "k": capture.k[ch] / size, "b": capture.b[ch]})
            for a in (got["lo"], got["hi"]):
                if a is not None:
                    parts.append(np.clip(np.rint(a * size), 0, 65535).astype("<u2").tobytes())
        lo, hi = capture.span
        self.shown = (start, stop)
        self.n += 1
        self.traces = parts
        self.facts = {"n": self.n, "rev": self.rev, "state": word, "rate": capture.rate, "t0": t0, "t1": t1, "traces": about, "hole": capture.broken(start, stop),
                      "short": bool(start < lo - 2 or stop > hi + 2), "made": self.wall(), "mv": self.mv}
        if self.mask and self.mask.on and word == "trig":
            if self.mask.judge(about, parts, self.wall()) and self.mask.halt:
                self.running, self.rev = False, self.rev + 1
        if self.mask:
            self.facts["mask"] = self.mask.view()
        self.body = {}

    def _averaged(self, capture, ch: int, start: float, stop: float):
        """The mean of the last pictures, place by place."""
        from . import picture
        got = picture.on_grid(capture, ch, start, stop)
        if got is None:
            return None
        now, offset, step = got
        if self.average is None:
            self.average = {}
        old = self.average.get(ch)
        if old is None or old[1].size != now.size:
            self.average[ch] = old = [0, now]
        old[0] = min(old[0] + 1, self.settings["averages"])
        old[1] = old[1] + (now - old[1]) / old[0]
        return {"at": start + offset, "step": step, "lo": old[1], "hi": None}

    def _draw_stopped(self) -> None:
        with self.lock:
            self.redraw = False
            if self.capture is None:
                return
            if self.stream:
                self.stream.stop()
                self.stream = None
                if self.scope:
                    self.scope.now = None
            c = self.capture
            c.on = [self.settings["ch"][i]["on"] and (c.take(i, *self._first_two(c)).size > 0) for i in (0, 1)]
            self.state_word = "stop"
            self._draw(c, "stop")
            self._announce()
            self._measure(c, live=False)
            self.n += 1                       # nothing else is coming that could carry the numbers
            self.facts["n"] = self.n
            self._announce()

    @staticmethod
    def _first_two(c) -> tuple[int, int]:
        lo, hi = c.span
        return lo, min(hi, lo + 2)

    def _announce(self) -> None:
        self.facts = {**self.facts, "state": self.state_word, "rev": self.rev, "mv": self.mv}
        if self.state_word == "wait":
            self.n += 1
            self.facts["n"], self.facts["made"] = self.n, self.wall()
        self.body = {}
        self._tell()

    def _tell(self) -> None:
        for fn in self.listeners:
            fn()

    # ---------- Numbers ----------

    def _part(self, capture, live: bool) -> tuple[int, int, bool]:
        """Which samples to measure: those in the picture, or more of them when the picture holds less than two periods."""
        from .measure import MOST
        lo, hi = capture.span
        a, b = max(lo, int(self.shown[0])), min(hi, int(self.shown[1]))
        return a, b, live and b - a < MOST

    def _measure(self, capture, live: bool) -> None:
        import numpy as np
        from . import measure
        if self.stats is None:
            self.stats = measure.Statistics()
        lo, hi = capture.span
        a, b, may_grow = self._part(capture, live)
        if b - a < 16:
            return
        out, xs = {}, {}
        for ch in (0, 1):
            if not capture.on[ch]:
                continue
            step = max(1, (b - a) // measure.MOST)
            x = np.ascontiguousarray(capture.take(ch, a, b)[::step])
            kw = {"eight": capture.bits == 8, "limit_rise": measure.SCOPE_RISE if capture.bits == 8 else None}
            m = measure.measure(x, capture.rate / step, capture.k[ch], capture.b[ch], **kw)
            if (may_grow or not live) and (m["edges"] < 5):
                # The picture shows a part of a period: take what came before it too.
                p = max(lo, b - measure.MOST)
                wide = np.ascontiguousarray(capture.take(ch, p, b))
                more = measure.measure(wide, capture.rate, capture.k[ch], capture.b[ch], **kw)
                if more["edges"] < 5 and b - lo > 2 * measure.MOST and capture.rate > 2e5:
                    step = (b - lo) // measure.MOST
                    wide = np.ascontiguousarray(capture.take(ch, lo, b)[::step])
                    more = measure.measure(wide, capture.rate / step, capture.k[ch], capture.b[ch], **kw)
                if more["edges"] > m["edges"]:
                    m, x = more, wide
                    m["beyond"] = True
            elif live and m["edges"] < 40 and m["v"].get("freq"):
                # A few periods give a rough frequency. Forty give a good one, and cost little.
                need = min(measure.MOST, max(int(40 * capture.rate / m["v"]["freq"]), 2000))
                p = max(lo, b - need)
                q = min(hi, max(b, p + need))
                if q - p > 1.5 * (b - a):
                    more = measure.measure(np.ascontiguousarray(capture.take(ch, p, q)), capture.rate, capture.k[ch], capture.b[ch], **kw)
                    if more["steady"] or not m["steady"]:
                        for name in ("freq", "period", "duty", "width", "gap"):
                            if name in more["v"]:
                                m["v"][name] = more["v"][name]
                                m["doubt"].pop(name, None)
                                if name in more["doubt"]:
                                    m["doubt"][name] = more["doubt"][name]
                        m["steady"], m["duties"] = more["steady"], more.get("duties", 0.0)
            m["probe"] = self.settings["ch"][ch]["probe"]
            out[str(ch)], xs[ch] = m, x
            if live and self.settings["ch"][ch]["coupling"] == "nodc":
                self._take_out(ch, m)
        both = measure.phase(xs[0], xs[1], out["0"], out["1"]) if len(xs) == 2 and xs[0].size == xs[1].size else None
        self.measured = {"ch": out, "phase": {"deg": both["deg"], "delay": both["delay"] / capture.rate} if both else None}
        for ch, m in out.items():
            self.stats.add({"v": {f"{ch}/{k}": v for k, v in m["v"].items() if k not in m["doubt"]}})
        if both:
            self.stats.add({"v": {"phase": both["deg"]}})
        self.measured["stats"] = self.stats.view()
        main = self.settings["trigger"]["source"]
        main = main if str(main) in out else next((int(c) for c in out), 0)
        if not live or self.clock() - self.guessed_at >= GUESS_EVERY:
            self.guessed_at = self.clock()
            self.bits = self._bits(capture, out) if any(m["rests"] and not m["steady"] and m["edges"] >= 6 for m in out.values()) else None
        if str(main) in out:
            self.said = words.describe(out[str(main)], self.bits, main, self.settings["ch"][main]["probe"], capture.rate)
        if self.test:
            self.test.judge(capture, out, self)
        self.mv += 1
        self.body = {}

    def _take_out(self, ch: int, m: dict) -> None:
        """Follow the average of a channel that is shown without it."""
        mean = m["v"].get("mean", 0.0) + self.dc[ch]
        if abs(mean - self.dc[ch]) > 0.1 * self.settings["ch"][ch]["vdiv"]:
            self.dc[ch] = mean
            self.changed = True

    def _bits(self, capture, measured: dict) -> dict | None:
        """A quick try at reading the signal, on a stretch short enough not to be felt."""
        from . import decode
        lo, hi = capture.span
        a = max(lo, min(int(self.shown[0]), hi - 100_000))
        b = min(hi, a + 200_000)
        wires = []
        for ch in (0, 1):
            wires.append(decode.digital(capture.take(ch, a, b), capture.rate, str(ch + 1))[0] if capture.on[ch] else None)
        if sum(1 for w in wires if w) == 1:
            decode.after_a_pause(next(w for w in wires if w))
        return decode.guess(wires, decode.shorten(wires, int((b - a) / capture.rate * 1e9), 700))

    # ---------- Work that needs the scope to itself ----------

    def _work(self) -> None:
        work = self.job
        try:
            text = work(self) or ""
        except ToolError as err:
            text = str(err)
        with self.lock:
            self.job, self.job_name, self.job_error = None, "", text
            self.changed, self.last_trig = True, self.clock()
            self.average = self.stats = None
            self.store.save("settings", self.settings)
            self.rev += 1
        self._announce()

    def gather(self, setup: Setup, seconds: float) -> list:
        """Samples of a length of time, for a job: one array of codes for each channel in the stream."""
        import numpy as np
        from .stream import SKIP
        self.setup(setup)
        n = setup.channels
        want = SKIP + int(seconds * setup.rate) * n
        end = self.clock() + seconds + 3.0
        while self.ring.written < want:
            if self.stream.error:
                raise self.stream.error
            if self.stream.stumbled:
                self.scope.now = None
                self.setup(setup)
            if self.clock() > end:
                raise ScopeError(errno.ETIMEDOUT, "The scope stopped sending. Unplug it, wait two seconds and plug it back in.")
            self.fresh.wait(0.05)
            self.fresh.clear()
        b = self.ring.written // n * n
        a = max(SKIP, b - int(seconds * setup.rate) * n)
        whole = np.array(self.ring.take(a, b))
        return [whole[i::n] for i in range(n)]

    def quick(self, setup: Setup) -> list | None:
        """One burst, for a job."""
        import numpy as np
        if self.rooms is None:
            self.rooms = (np.zeros(5120, np.uint8), [np.zeros(4096, np.uint8), np.zeros(512, np.uint8), np.zeros(512, np.uint8)])
        self.setup(setup, burst=True)
        for _ in range(4):
            if self.scope.burst(*self.rooms):
                good = self.rooms[0][hantek.SETTLE - 1024:hantek.BURST_SURE - 1024].copy()
                return [good[i::setup.channels] for i in range(setup.channels)]
        return None

    # ---------- Opened from elsewhere ----------

    def open_capture(self, capture, view: dict | None = None) -> None:
        """Show samples that did not come from the scope just now: a kept session, a bench scope's record."""
        with self.lock:
            self.running = self.single = False
            if self.stream:
                self.stream.stop()
                self.stream = None
            if self.scope:
                self.scope.now = None
            if view:
                self.settings = sound({**self.settings, **view})
            self.capture = capture
            self.stats = self.average = None
            self.redraw = True
            self.rev += 1
            self.wake.set()


def facts() -> dict:
    """What never changes, for the page."""
    from . import guides
    from .measure_names import NAMES
    return {"gear": gear.GEAR, "prices_from": gear.PRICES_FROM, "limits": gear.LIMITS, "names": NAMES, "guides": guides.LIST, "across": ACROSS,
            "defaults": DEFAULTS, "bench": gear.BENCH}


__all__ = ["Tool", "ToolError", "facts", "number"]
