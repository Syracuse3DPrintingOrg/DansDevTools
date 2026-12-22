"""What goes on: the receiver while somebody looks, the presses it hears, learning, testing, and what is being sent."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from pathlib import Path

from benchkit import gate

from . import codes
from .store import Store, StoreError
from .wire import CALL_S, RECEIVE, Ear, Hardware, WireError

TOOL = "remote"
WATCHED_S = 6.0         # the page asks more often than this while it is open
HOLD_S = 1.2            # a held key that stops saying so is let go after this long
LONGEST_HOLD_S = 15.0
# An address nobody is known to use, so that trying the LED switches nothing.
TRIAL = {"protocol": "NECext", "address": 0xE5A7, "command": 0x5AC3}
log = logging.getLogger("remote")


class Refused(RuntimeError):
    """A sentence for the screen."""


class Learning:
    """One remote, key by key."""

    def __init__(self, remote: str, names: list[str]) -> None:
        self.remote, self.names, self.at = remote, names, 0
        self.state, self.says, self.first, self.twin = "waiting", "", None, ""   # waiting, again, twin, done
        self.done: list[str] = []
        self.pending: dict | None = None

    @property
    def name(self) -> str:
        return self.names[self.at] if self.at < len(self.names) else ""

    def view(self) -> dict:
        return {"remote": self.remote, "name": self.name, "at": self.at, "names": self.names, "state": self.state if self.name else "done", "says": self.says,
                "twin": self.twin, "done": self.done}


class Testing:
    """Which keys still work. Of a remote that is known, its keys; of any other, every different code."""

    def __init__(self, remote: str) -> None:
        self.remote, self.keys, self.others = remote, {}, []

    def view(self) -> dict:
        return {"remote": self.remote, "keys": self.keys, "others": [{**codes.words(o["signal"]), "count": o["count"], "quality": o["quality"]} for o in self.others]}


class Bench:
    def __init__(self, state_dir: Path, hardware: Hardware | None = None) -> None:
        self.store, self.hw = Store(state_dir / "remotes.json"), hardware or Hardware()
        self.demo = self.hw.demo
        self.lock = threading.RLock()
        self.ear: Ear | None = None
        self.trouble, self.tried = "", -100.0
        self.looked = -100.0
        self.presses: deque[dict] = deque(maxlen=60)
        self.count, self.stirs, self.stirred_at = 0, 0, 0.0
        self.learning: Learning | None = None
        self.testing: Testing | None = None
        self.sender = None
        self.sending_lock = threading.Lock()
        self.toggle = 0
        self.sending = {"on": False, "says": "", "until": 0.0, "stop": threading.Event(), "ended": 0.0, "what": None}
        self.run: dict | None = None
        self.run_stop = threading.Event()
        self.trial: dict | None = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._mind, name="mind", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stopping.set()
        self.run_stop.set()
        self.sending["stop"].set()
        self.thread.join(2)
        self._deaf()
        with self.sending_lock:
            if self.sender:
                self.sender.close()
                self.sender = None

    # Listening ---------------------------------------------------------------------------

    def _mind(self) -> None:
        """Holds the receiver's pin only while somebody looks, so that Pins and Buses can have it otherwise."""
        while not self.stopping.wait(0.25):
            watched = time.monotonic() - self.looked < WATCHED_S
            ear = self.ear
            if ear and ear.trouble:
                self.trouble = ear.trouble
                self._deaf()
            elif watched and not ear and time.monotonic() - self.tried > 2.5:
                self._listen()
            elif not watched and ear:
                self._deaf()

    def _listen(self) -> None:
        self.tried = time.monotonic()
        try:
            receiver = self.hw.receiver(self.gpio())
            ear = Ear(receiver, self._heard, self._stir)
        except WireError as err:
            self.trouble = str(err)
            return
        self.trouble = ""
        ear.start()
        self.ear = ear

    def _deaf(self) -> None:
        ear, self.ear = self.ear, None
        if ear:
            ear.stop()

    def gpio(self) -> int:
        g = self.store.get("gpio", 24)
        return g if g in RECEIVE else 24

    def set_gpio(self, gpio: int) -> None:
        if gpio not in RECEIVE:
            raise Refused("Choose one of the pins in the list.")
        self.store.set("gpio", gpio)
        self._deaf()
        self.tried = -100.0

    def _stir(self, n: int) -> None:
        self.stirs += n
        self.stirred_at = time.time()

    def _heard(self, times: list[int]) -> None:
        got = codes.understand(times)
        own = self.sending["on"] or time.monotonic() - self.sending["ended"] < 0.35
        with self.lock:
            self.count += 1
            s = got["signal"]
            p = {"n": self.count, "at": time.time(), "signal": s, "words": codes.words(s) if s else None, "quality": got["quality"], "says": got["says"], "repeats": got["repeats"],
                 "off": got["off"], "spikes": got["spikes"], "excess": got["excess"], "ms": round(sum(times) / 1000), "own": own, "is": self.store.find(s) if s else [],
                 "times": times[:260]}
            self.presses.append(p)
            if own:
                if self.trial and self.trial["state"] == "sending" and s and codes.same(s, TRIAL):
                    self.trial.update(state="heard", quality=got["quality"], off=got["off"])
                return
            if self.learning and self.learning.name:
                self._learn(p)
            elif self.testing:
                self._test(p)

    # Learning ----------------------------------------------------------------------------

    def _learn(self, p: dict) -> None:
        le, s = self.learning, p["signal"]
        if le.state == "twin":
            return
        if not s:
            le.says = p["says"]
            return
        if s["protocol"] == "raw":
            # Without a protocol there is nothing to check it by but a second press.
            if le.first is None or not codes.same(le.first, s):
                le.says = "Once more, the same key." if le.first is None else "That was not the same as the first time. Press it once more."
                le.first, le.state = s, "again"
                return
        elif p["quality"] == "poor":
            le.says = p["says"]
            if le.first is None or not codes.same(le.first, s):
                le.first = s
                return
        twin = next((k["name"] for k in self.store.remote(le.remote)["keys"] if codes.same(k["signal"], s) and k["name"].lower() != le.name.lower()), "")
        if twin:
            le.state, le.twin, le.pending, le.says = "twin", twin, s, f"That is what {twin} sends."
            return
        self._keep(s)

    def _keep(self, s: dict) -> None:
        le = self.learning
        k = self.store.put_key(le.remote, le.name, s)
        le.done.append(k["name"])
        self._next(f"{k['name']}: {codes.words(s)['line']}")

    def _next(self, says: str = "") -> None:
        le = self.learning
        le.at, le.state, le.first, le.twin, le.pending, le.says = le.at + 1, "waiting", None, "", None, says

    def learn(self, op: str, remote: str = "", names: list[str] | None = None) -> None:
        with self.lock:
            if op == "start":
                self.store.remote(remote)
                self.testing, self.learning = None, Learning(remote, names or [])
            elif not self.learning:
                raise Refused("Nothing is being learned.")
            elif op == "add":
                self.learning.names += names or []
            elif op == "skip":
                self._next()
            elif op == "back" and self.learning.at:
                self.learning.at -= 1
                self.learning.state, self.learning.first, self.learning.says = "waiting", None, ""
            elif op == "keep" and self.learning.pending:
                self._keep(self.learning.pending)
            elif op == "retry":
                self.learning.state, self.learning.pending, self.learning.first, self.learning.says = "waiting", None, None, ""
            elif op == "stop":
                self.learning = None

    # Testing -----------------------------------------------------------------------------

    def _test(self, p: dict) -> None:
        t, s = self.testing, p["signal"]
        if not s:
            return
        if t.remote:
            hits = [k for k in self.store.remote(t.remote)["keys"] if codes.same(k["signal"], s)]
            for k in hits:
                old = t.keys.get(k["id"], {"count": 0})
                t.keys[k["id"]] = {"count": old["count"] + 1, "quality": p["quality"], "n": p["n"]}
            if hits:
                return
        for o in t.others:
            if codes.same(o["signal"], s):
                o["count"] += 1
                o["quality"] = p["quality"]
                return
        if len(t.others) < 200:
            t.others.append({"signal": s, "count": 1, "quality": p["quality"]})

    def test(self, op: str, remote: str = "") -> None:
        with self.lock:
            if op == "start":
                if remote:
                    self.store.remote(remote)
                self.learning, self.testing = None, Testing(remote)
            else:
                self.testing = None

    # Sending -----------------------------------------------------------------------------

    def writes(self) -> bool:
        return self.demo or gate.writes_state(TOOL)["on"]

    def allowed(self) -> None:
        if not self.writes():
            raise Refused("This tool only listens until writes are on. Turn on Allow Writes for Infrared Remotes in the DDT console.")

    def _out(self):
        if self.sender is None:
            self.sender = self.hw.sender()
        return self.sender

    def _send(self, signal: dict, more) -> int:
        """One press, held for as long as more() says so. Returns how many frames went out."""
        with self.sending_lock:
            out, hz, n = self._out(), codes.carrier(signal), 0
            self.toggle ^= 1
            for times, gap, may_end in codes.press(signal, self.toggle):
                out.send(times, hz)
                n += 1
                if may_end and not more(n):
                    break
                time.sleep(max(0.0, gap / 1e6 - CALL_S))
            return n

    def down(self, signal: dict, says: str = "") -> None:
        """A finger on a key. Said again while it stays there."""
        self.allowed()
        signal = codes.check(signal)
        now, s = time.monotonic(), self.sending
        if s["on"]:
            if s["what"] == signal:
                s["until"] = now + HOLD_S
                return
            raise Refused("Another key is being sent. Let go of it first.")
        if self.run and self.run["on"]:
            raise Refused("A sequence is running. Stop it first.")
        self._out()                                           # what is wrong with the LED's pin is said here, not in a thread
        s.update(on=True, says=says, what=signal, until=now + HOLD_S, began=now, wrong="")
        s["stop"] = stop = threading.Event()

        def more(n: int) -> bool:
            t = time.monotonic()
            return not stop.is_set() and t < s["until"] and t - now < LONGEST_HOLD_S

        def go() -> None:
            try:
                s["frames"] = self._send(signal, more)
            except WireError as err:
                s["wrong"] = str(err)
            finally:
                s["ended"] = time.monotonic()
                s["on"] = False
        threading.Thread(target=go, name="send", daemon=True).start()

    def up(self) -> None:
        self.sending["stop"].set()

    def tap(self, signal: dict) -> int:
        """One short press, done when this returns."""
        self.allowed()
        s = self.sending
        s.update(on=True, what=signal, says="")
        try:
            return self._send(codes.check(signal), lambda n: False)
        finally:
            s["ended"] = time.monotonic()
            s["on"] = False

    def start_run(self, ident: str) -> None:
        self.allowed()
        q = next((q for q in self.store.sequences() if q["id"] == ident), None)
        if not q:
            raise StoreError("That sequence is not here any more.")
        if any(s["gone"] for s in q["steps"]):
            raise Refused("A key in this sequence was deleted. Take that step out first.")
        if self.run and self.run["on"]:
            raise Refused("A sequence is running already.")
        self._out()
        signals = [self.store.key(s["remote"], s["key"])["signal"] for s in q["steps"]]
        self.run_stop = stop = threading.Event()
        run = self.run = {"id": ident, "name": q["name"], "on": True, "step": 0, "says": "", "count": len(signals)}

        def go() -> None:
            try:
                for i, (step, signal) in enumerate(zip(q["steps"], signals)):
                    run["step"] = i
                    for n in range(step["times"]):
                        if stop.is_set():
                            run["says"] = "Stopped."
                            return
                        self.tap(signal)
                        if n < step["times"] - 1 and stop.wait(0.15):
                            continue
                    if i < len(signals) - 1:
                        stop.wait(step["pause"] / 1000)
                run["says"] = "Done."
                run["step"] = len(signals)
            except (WireError, Refused) as err:
                run["says"] = str(err)
            finally:
                run["on"] = False
        threading.Thread(target=go, name="sequence", daemon=True).start()

    def stop_run(self) -> None:
        self.run_stop.set()

    def try_led(self) -> None:
        """Send something of our own, and see whether our own receiver hears it."""
        self.allowed()
        if self.trial and self.trial["state"] == "sending":
            return
        self._out()
        self.trial = {"state": "sending", "at": time.time()}

        def go() -> None:
            t = self.trial
            try:
                for _ in range(4):
                    self.tap(TRIAL)
                    if self.stopping.wait(0.45) or t["state"] == "heard":
                        break
                if t["state"] == "sending":
                    t["state"] = "silent"
                t.update(slow=bool(self.sender and self.sender.slow))
            except (WireError, Refused) as err:
                t.update(state="wrong", says=str(err))
        threading.Thread(target=go, name="trial", daemon=True).start()

    # For the page --------------------------------------------------------------------------

    def state(self) -> dict:
        self.looked = time.monotonic()
        with self.lock:
            ear = self.ear
            return {"writes": self.writes(), "n": self.count, "listening": bool(ear), "there": ear.there if ear else None, "how": ear.receiver.how if ear else "",
                    "trouble": self.trouble, "gpio": self.gpio(), "pin": RECEIVE[self.gpio()], "stirred": self.stirred_at,
                    "last": self.presses[-1] if self.presses else None, "sending": self.sending["on"], "wrong": self.sending.get("wrong", ""),
                    "learning": self.learning.view() if self.learning else None, "testing": self.testing.view() if self.testing else None,
                    "run": self.run, "trial": self.trial, "remotes": self.store.remotes()}

    def recent(self) -> list[dict]:
        with self.lock:
            return [{k: v for k, v in p.items() if k != "times"} for p in reversed(self.presses)]

    def summary(self) -> dict:
        if self.learning and self.learning.name:
            return {"text": f"Learning {self.learning.name}", "tone": "ok"}
        if self.run and self.run["on"]:
            return {"text": f"Running {self.run['name']}"[:78], "tone": "ok"}
        r = self.store.remotes()
        if not r:
            return {"text": "No remotes learned yet", "tone": ""}
        keys = sum(x["keys"] for x in r)
        return {"text": f"{len(r)} remote{'s' if len(r) > 1 else ''}, {keys} keys", "tone": "ok"}
