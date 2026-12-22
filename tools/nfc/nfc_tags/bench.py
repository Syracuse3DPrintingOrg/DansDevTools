"""The reader's own thread: it finds the reader, watches for tags, and does the work asked for, one thing at a time.

The page only asks for things and looks at the state. Nothing is read while nobody looks: the reader's field is off then.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path

from benchkit import gate

from . import ndef, tags
from .book import Book
from .finder import Finder
from .pn532 import Pn532, ReaderError
from .rows import Plan, RowsError
from .tags import Left, NeedsPassword, Reading, Refused, hexed

TOOL = "nfc"
WATCHED_S = 6.0          # the page asks more often than this while it is open
log = logging.getLogger("nfc")
TITLES = {"write": "Write a Tag", "copy": "Copy a Tag", "erase": "Erase a Tag", "lock": "Lock a Tag", "password": "Set a Password",
          "clear": "Remove the Password", "open": "Open With the Password"}
DONE = {"write": "It was written, and what was read back is the same.", "copy": "The copy was written, and what was read back is the same.",
        "erase": "The tag is empty.", "lock": "The tag is locked for good. Phones can still read it.",
        "password": "The password is on.", "clear": "The password is gone. Anybody can write this tag again.", "open": "The password was right."}


class Job:
    def __init__(self, kind: str, **more) -> None:
        self.id, self.kind, self.state, self.says, self.pct = uuid.uuid4().hex[:10], kind, "waiting", "", 0
        self.uid: str = more.get("uid", "")               # only this tag
        self.not_uid: str = more.get("not_uid", "")       # any tag but this one: a copy's source
        self.message: bytes | None = more.get("message")
        self.what: str = more.get("what", "")
        self.name: str = more.get("name", "")
        self.replace: bool = more.get("replace", False)
        self.then_lock: bool = more.get("lock", False)
        self.password: bytes | None = more.get("password")
        self.new: bytes | None = more.get("new")
        self.reading_too: bool = more.get("reading_too", False)
        self.settings: bool = more.get("settings", True)
        self.at, self.ended, self.tag = time.time(), 0.0, ""

    @property
    def over(self) -> bool:
        return self.state in ("passed", "failed", "stopped")

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": TITLES[self.kind], "state": self.state, "says": self.says, "pct": round(self.pct * 100),
                "what": self.what, "bytes": len(self.message) if self.message is not None else None, "uid": self.uid, "tag": self.tag}


class Stack:
    def __init__(self, plan: Plan, replace: bool, lock: bool) -> None:
        self.id, self.plan, self.replace, self.lock = time.strftime("%Y%m%d-%H%M%S"), plan, replace, lock
        self.on, self.passed, self.failed, self.skipped = True, 0, 0, 0
        self.next, self.began = plan.item(0), time.time()
        self.done: dict[str, str] = {}      # uid -> what went on it
        self.slot = {"state": "waiting", "uid": "", "what": "", "says": "", "pct": 0, "n": 0}

    def view(self) -> dict:
        return {"id": self.id, "on": self.on, "passed": self.passed, "failed": self.failed, "skipped": self.skipped, "slot": self.slot, "lock": self.lock,
                "next": {k: self.next[k] for k in ("n", "what", "name")} if self.next else None, "total": self.plan.total, "how": self.plan.how}


class Bench:
    def __init__(self, state_dir: Path, finder: Finder | None = None, demo: bool = False, start: bool = True) -> None:
        self.book, self.finder, self.demo = Book(state_dir / "nfc.db"), finder or Finder(), demo
        self.lock, self.wake = threading.RLock(), threading.Event()
        self.confirm = gate.Confirmations()
        self.reader: Pn532 | None = None
        self.reader_id, self.trouble = "", ""
        self.pins: dict = {"on": True, "there": False, "says": ""}
        self.adapters: list[dict] = []
        self.wanted = ""                         # the reader a person has just pointed at
        self.reading: Reading | None = None
        self.here, self.number, self.read_at = False, 0, 0.0
        self.pair = False                        # two tags at once
        self.present: dict | None = None
        self.password: tuple[str, bytes] | None = None
        self.job: Job | None = None
        self.stack: Stack | None = None
        self.looked, self.searched, self.misses, self.field_on = 0.0, 0.0, 0, False
        self.stopping = False
        self.thread = threading.Thread(target=self._run, name="reader", daemon=True)
        if start:
            self.thread.start()

    def close(self) -> None:
        self.stopping = True
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(3)
        if self.reader:
            try:
                self.reader.field(False)
            except (ReaderError, OSError):
                pass
            self.reader.link.close()
            self.reader = None
        self.book.close()

    # For the page ------------------------------------------------------------------------------

    def writes(self) -> bool:
        return self.demo or gate.writes_state(TOOL)["on"]

    def allowed(self) -> None:
        if not self.writes():
            raise Refused("This tool only reads until writes are on. Turn on Allow Writes for NFC Tags in the DDT console.")

    def state(self) -> dict:
        fresh = time.monotonic() - self.looked > WATCHED_S
        self.looked = time.monotonic()
        if fresh:
            self.wake.set()
        with self.lock:
            return {"writes": self.writes(), "reader": self.reader_view(), "tag": self.tag_view(), "pair": self.pair,
                    "job": self.job.view() if self.job else None, "stack": self.stack.view() if self.stack else None}

    def reader_view(self) -> dict:
        if self.reader:
            by = next((a["title"] for a in self.adapters if a["id"] == self.reader_id), "")
            return {"state": "ready", "how": "i2c" if self.reader_id == "i2c" else "usb", "version": self.reader.version,
                    "title": "PN532 on the header's I2C pins" if self.reader_id == "i2c" else f"PN532 on {by or 'a USB serial adapter'}"}
        return {"state": "none", "trouble": self.trouble, "pins": self.pins, "asks": self.pins["there"] and self.book.get("i2c") is not True,
                "adapters": self.adapters}

    def tag_view(self, full: bool = False) -> dict | None:
        r = self.reading
        if not r:
            return None
        says = [{**s, "secret": s["secret"] if full else bool(s["secret"])} for s in r.says]
        uid = hexed(r.uid)
        out = {"n": self.number, "here": self.here, "uid": uid, "name": self.book.name_of(uid) if uid else "", "title": r.title, "family": r.family,
               "size": r.size, "room": r.room, "used": r.used, "state": r.state, "locked": r.locked, "guard": r.guard, "tries": r.tries, "says": says,
               "notes": r.notes, "taps": r.taps, "can": r.can, "at": self.read_at, "opened": bool(self.password and self.password[0] == uid),
               "line": ndef.headline(r.says)}
        if full:
            out["memory"] = [{"at": label, "hex": data.hex(" ").upper() if data else None,
                              "text": "".join(chr(b) if 32 <= b < 127 else "." for b in data) if data else ""} for label, data in r.memory]
            out["ndef"] = r.message.hex() if r.message else ""
        return out

    def choose(self, ident: str) -> None:
        """A person says: that is the reader."""
        with self.lock:
            known = [a["id"] for a in self.adapters if not a["by"]] + (["i2c"] if self.pins["there"] else [])
            if ident not in known:
                raise Refused("That is not there any more, or another tool is using it.")
            self.wanted, self.trouble = ident, ""
        self.wake.set()

    def forget_reader(self) -> None:
        with self.lock:
            self.book.set("i2c", False)
            self.book.set("usb", "")
            self._drop("")
        self.wake.set()

    # What is asked for -------------------------------------------------------------------------

    def _now(self) -> Reading:
        if not self.reading or not self.here:
            raise Refused("Put the tag on the reader first.")
        return self.reading

    def plan(self, kind: str, options: dict) -> dict:
        """What a piece of work will do, and a token for exactly that."""
        self.allowed()
        o, warnings = options, []
        action: dict = {"kind": kind}
        with self.lock:
            if self.stack and self.stack.on:
                raise Refused("A stack is being written. Finish it first.")
            if kind in ("write", "copy"):
                if kind == "copy":
                    message = self._now().message
                    if not message:
                        raise Refused(self.reading.can["copy"] or "There is nothing on it to copy.")
                    action["not_uid"] = hexed(self.reading.uid)
                elif o.get("from"):
                    row = self.book.tag(o["from"])
                    if not row or not row["message"]:
                        raise Refused("What was on that tag was not kept.")
                    message = row["message"]
                else:
                    message = ndef.compose(o.get("what", ""), o.get("values") or {})
                action["message"] = message.hex()
                action["replace"], action["lock"] = o.get("replace") is True, o.get("lock") is True
                action["what"] = ndef.headline([ndef.words(r) for r in ndef.decode(message)])
                if action["lock"]:
                    warnings.append("The tag is locked for good as soon as it passes. That cannot be undone.")
            else:
                r = self._now()
                if kind not in TITLES:
                    raise Refused("Unknown kind of work.")
                action["uid"] = hexed(r.uid)
                why = r.can.get({"clear": "password", "open": "password"}.get(kind, kind), "")
                if why and kind != "open":
                    raise Refused(why)
                if kind == "lock":
                    action["settings"] = o.get("settings", True) is True
                    warnings.append("Locking cannot be undone, by this tool or any other. Nobody can write or erase this tag again.")
                if kind == "password":
                    action["new"] = tags.password_bytes(o.get("new", "")).hex()
                    action["reading_too"] = o.get("reading_too") is True
                    warnings.append("Write the password down. Without it this tag cannot be changed again, and nobody can look it up.")
                if kind == "open" or o.get("password"):
                    if r.tries is None:
                        warnings.append("This tag does not say whether it counts wrong passwords. Some lock themselves for ever after a few.")
                    elif r.tries:
                        warnings.append(f"This tag locks itself for ever after {r.tries} wrong passwords.")
            if o.get("password"):
                action["password"] = tags.password_bytes(o["password"]).hex()
        return {"action": action, "token": self.confirm.issue(action), "warnings": warnings, "bytes": len(bytes.fromhex(action.get("message", "")))}

    def start(self, action: dict, token: str) -> Job:
        self.allowed()
        if not isinstance(action, dict) or not self.confirm.redeem(token, action):
            raise Refused("That was asked too long ago. Try again.")
        a = dict(action)
        for key in ("message", "password", "new"):
            if key in a:
                a[key] = bytes.fromhex(a[key])
        with self.lock:
            if self.job and self.job.state == "working":
                raise Refused("The reader is busy with a tag. Wait a moment.")
            if self.stack and self.stack.on:
                raise Refused("A stack is being written. Finish it first.")
            self.job = Job(**a)
        self.wake.set()
        return self.job

    def answer(self, op: str, password: str = "") -> None:
        """What a person says to a job that waits for them."""
        with self.lock:
            j = self.job
            if not j:
                return
            if op == "close":
                if j.state == "working":
                    raise Refused("The tag is being written. Wait a moment.")
                self.job = None
            elif op == "replace" and j.state == "asking":
                self.allowed()
                j.replace, j.state = True, "waiting"
            elif op == "password" and j.state == "password":
                self.allowed()
                j.password, j.state = tags.password_bytes(password), "waiting"
            elif op == "again" and j.over:
                self.allowed()
                if j.state == "passed" and not j.uid:
                    j.not_uid, j.replace = j.tag, False      # the same on another tag
                j.id, j.state, j.says, j.pct, j.at = uuid.uuid4().hex[:10], "waiting", "", 0, time.time()
        self.wake.set()

    def begin_stack(self, plan: Plan, replace: bool, lock: bool) -> None:
        self.allowed()
        plan.check()
        with self.lock:
            if self.stack and self.stack.on:
                raise Refused("A stack is already going. Finish it first.")
            if self.job and self.job.state == "working":
                raise Refused("The reader is busy with a tag. Wait a moment.")
            self.job, self.stack = None, Stack(plan, replace, lock)
        self.wake.set()

    def end_stack(self, close: bool) -> None:
        with self.lock:
            if self.stack:
                if self.stack.slot["state"] == "working":
                    raise Refused("A tag is being written. Wait a moment.")
                self.stack.on = False
                if close:
                    self.stack = None

    # The thread --------------------------------------------------------------------------------

    def _run(self) -> None:
        while not self.stopping:
            try:
                pause = self.tick()
            except ReaderError as err:
                self._drop(str(err))
                pause = 1.0
            except Exception:
                log.exception("the reader's thread")
                pause = 2.0
            self.wake.wait(pause)
            self.wake.clear()

    def busy(self) -> bool:
        """Whether anybody waits for the reader. Work that nobody brings a tag for ends by itself."""
        j, s, now = self.job, self.stack, time.time()
        if j and not j.over and j.state != "working" and now - j.at > 900:
            self._end(j, "stopped", "No tag was put on the reader, so this ended by itself.")
        if s and s.on and s.slot["state"] != "working" and now - max(s.began, self.read_at) > 1800:
            s.on = False
        return time.monotonic() - self.looked < WATCHED_S or bool(self.stack and self.stack.on) or bool(self.job and not self.job.over)

    def tick(self) -> float:
        """One round. Returns how long to rest after it."""
        if not self.reader:
            every = 2.5 if self.busy() else 60.0
            if self.wanted or time.monotonic() - self.searched >= every:
                self._search()
            return 0.05 if self.reader else 1.0
        if not self.busy():
            if self.field_on:
                self.reader.field(False)
                self.field_on, self.present, self.here = False, None, False
            return 2.0
        self.field_on = True
        return self._watch()

    def _drop(self, why: str) -> None:
        with self.lock:
            if self.reader:
                self.reader.link.close()
            self.reader, self.present, self.here, self.trouble, self.searched = None, None, False, why, time.monotonic()
            if self.job and self.job.state == "working":
                self._end(self.job, "failed", "The reader stopped answering in the middle. Check its wires, then write the tag again.")
            if self.stack and self.stack.slot["state"] == "working":
                self.stack.slot.update(state="lost", says="The reader stopped answering. Check its wires.")

    def _search(self) -> None:
        self.searched = time.monotonic()
        pins, adapters = self.finder.pins(), self.finder.adapters()
        with self.lock:
            self.pins, self.adapters = pins, adapters
            chosen, asked = self.wanted, bool(self.wanted)
            self.wanted = ""
            if not chosen and pins["there"] and self.book.get("i2c") is True:
                chosen = "i2c"
            if not chosen:
                known = self.book.get("usb", "")
                chosen = next((a["id"] for a in adapters if a["id"] == known and a["sure"] and not a["by"]), "")
        if not chosen:
            return
        try:
            reader = Pn532(self.finder.open(chosen))
        except ReaderError as err:
            self.trouble = str(err)
            return
        try:
            reader.begin()
        except ReaderError as err:
            reader.link.close()
            self.trouble = str(err)
            if chosen == "i2c" and "not a PN532" in str(err):
                self.book.set("i2c", False)      # something else took its address: do not talk to it again unasked
            if asked:
                self.trouble = (f"{err} Check the reader's two small switches: 1 on and 2 off is I2C. They count when it gets power, so unplug it for a moment after a change."
                                if chosen == "i2c" else f"{err} Check that its two small switches are both off, and that TXD and RXD are crossed.")
            return
        self.book.set("i2c", True) if chosen == "i2c" else self.book.set("usb", chosen)
        with self.lock:
            self.reader, self.reader_id, self.trouble, self.misses = reader, chosen, "", 0

    def _watch(self) -> float:
        found = self.reader.look(1)
        if not found:
            self.misses += 1
            if self.misses < 3:
                return 0.08        # a tag that has just been spoken to can miss one call
            if self.misses % 5 == 3 and not (self.job and not self.job.over) and not (self.stack and self.stack.on):
                kind = self.reader.other()
                if kind:
                    self._show(tags.named(kind), new=not self.here or not self.reading or self.reading.family != kind)
                    self.present, self.misses = None, 2      # and ask again at once: it has no other way to say it left
                    return 0.5
            with self.lock:
                self.present, self.here, self.pair = None, False, False
                if self.stack and self.stack.slot["state"] == "two":
                    self.stack.slot["state"] = "waiting"
            return 0.25
        self.misses = 0
        target = found[0]
        uid = hexed(target["uid"])
        same = self.present is not None and self.present["uid"] == target["uid"]
        self.present = target
        if self.password and self.password[0] != uid:
            self.password = None
        if not same or not self.reading or hexed(self.reading.uid) != uid:
            try:
                self._show(tags.inspect(self.reader, target, self.password[1] if self.password else None))
            except Left:
                self.present = None
                return 0.05
            except Refused:            # the password changed since it was last here
                self.password = None
                self.present = None
                return 0.05
            same = False
        else:
            self.here = True
        if self.stack and self.stack.on:
            if not same or self.stack.slot["state"] == "two":
                self._stack(target, uid)
        elif self.job and self.job.state == "waiting":
            self._job(target, uid)
        return 0.25

    def _show(self, r: Reading, new: bool = True) -> None:
        with self.lock:
            self.reading, self.here = r, True
            if not new:
                return
            self.number, self.read_at = self.number + 1, time.time()
        if r.uid and r.title != "Phone or Smart Card":     # a phone has another number every time
            line = ndef.headline(r.says) or {"empty": "Empty", "blank": "Never written", "hidden": "Behind its password", "private": "Access card"}.get(r.state, "")
            # A Wi-Fi password is on the tag for anybody to read, but it does not have to be in this device's book too.
            keep = None if any(s["secret"] for s in r.says) else r.message
            self.book.seen(hexed(r.uid), r.title, line, r.says[0]["icon"] if r.says else {"private": "lock", "hidden": "lock"}.get(r.state, "tag"), r.state, keep)

    def _again(self, target: dict, password: bytes | None = None) -> None:
        """Read it anew after a change."""
        try:
            target = next((t for t in self.reader.look(1) if t["uid"] == target["uid"]), None)
            if target:
                self._show(tags.inspect(self.reader, target, password))
        except (Left, Refused):
            self.present = None

    def _two(self, target: dict) -> bool:
        """Whether another tag is in the field as well: the next sticker on the roll, most often."""
        self.pair = len(self.reader.look(2)) > 1
        now = [t for t in self.reader.look(1, target["uid"]) if t["uid"] == target["uid"]]
        if now:
            target.update(now[0])
        return self.pair

    # One piece of work -------------------------------------------------------------------------

    def _end(self, job: Job, state: str, says: str) -> None:
        job.state, job.says, job.ended = state, says, time.time()

    def _job(self, target: dict, uid: str) -> None:
        job, r = self.job, self.reading
        if job.uid and uid != job.uid:
            job.says = "That is another tag. Put the first one back."
            return
        if job.not_uid and uid == job.not_uid:
            job.says = "Take this tag away, and put the next one on."
            return
        if self._two(target):
            job.says = "Two tags are on the reader. Take one away."
            return
        job.tag = uid
        if job.password and self.password != (uid, job.password):
            try:
                self.password = (uid, job.password)
                self._show(tags.inspect(self.reader, target, job.password))
                r = self.reading
            except Left as err:
                job.says, self.present, self.password = str(err), None, None
                return
            except Refused as err:
                self.password, job.password = None, None
                job.state, job.says = "password", str(err)
                self._again(target)
                return
        if job.kind in ("write", "copy") and not r.can["write"] and r.state in ("content", "odd") and r.message != job.message and not job.replace:
            job.state = "asking"
            job.says = f"This tag already has something on it: {ndef.headline(r.says)}." if r.says else "There is data on this tag already."
            return
        job.state, job.says, job.pct = "working", "", 0
        began = time.time()
        password = after = self.password[1] if self.password and self.password[0] == uid else None
        try:
            h = tags.handler(self.reader, target, password)
            if job.kind in ("write", "copy"):
                h.write(job.message, lambda share: setattr(job, "pct", share))
                if job.then_lock:
                    self._fresh_handler(target, password).lock_for_good(job.settings)
            elif job.kind == "erase":
                h.erase(lambda share: setattr(job, "pct", share))
            elif job.kind == "lock":
                h.lock_for_good(job.settings)
            elif job.kind == "password":
                h.set_password(job.new, job.reading_too)
                after = job.new
            elif job.kind == "clear":
                h.clear_password()
                after = None
            self.password = (uid, after) if after else None
            self._end(job, "passed", DONE[job.kind] + (" It is locked for good." if job.then_lock else ""))
        except NeedsPassword as err:
            job.state, job.says = "password", str(err)
            return
        except Left as err:
            job.state, job.says = "waiting", str(err)
            self.present = None
            return
        except Refused as err:
            self._end(job, "failed", str(err))
        if job.state == "passed" and job.name:
            self.book.rename(uid, job.name)
        if job.kind != "open":
            self.book.note(job.kind, uid, r.title, job.state, job.what, job.says if job.state == "failed" else "", time.time() - began)
        self._again(target, after)

    def _fresh_handler(self, target: dict, password: bytes | None):
        found = [t for t in self.reader.look(1) if t["uid"] == target["uid"]]
        if not found:
            raise Left()
        return tags.handler(self.reader, found[0], password)

    # One tag of a stack ------------------------------------------------------------------------

    def _stack(self, target: dict, uid: str) -> None:
        s, r = self.stack, self.reading
        item = s.next
        slot = {"uid": uid, "what": item["what"], "says": "", "pct": 0, "n": item["n"], "state": "working"}
        if uid in s.done:
            s.slot = {**slot, "state": "again", "what": s.done[uid]}
            return
        if self._two(target):
            s.slot = {**slot, "state": "two", "uid": ""}
            return
        began, result, says = time.time(), "", ""
        if r.can["write"]:
            result, says = "failed", r.can["write"]
        elif r.state in ("content", "odd") and not s.replace:
            result, says = "skipped", f"It already has something on it: {ndef.headline(r.says) or 'data in another form'}."
        else:
            s.slot = slot
            try:
                h = tags.handler(self.reader, target)
                h.write(item["message"], lambda share: slot.__setitem__("pct", round(share * 100)))
                if s.lock:
                    self._fresh_handler(target, None).lock_for_good()
                result = "passed"
            except Left as err:
                s.slot = {**slot, "state": "lost", "says": str(err)}
                self.present = None
                return
            except NeedsPassword:
                result, says = "failed", "It has a password."
            except Refused as err:
                result, says = "failed", str(err)
        self.book.note("stack", uid, r.title, result, item["what"] if result == "passed" else "", says, time.time() - began, s.id)
        if result == "passed":
            self._again(target)
            if item["name"]:
                self.book.rename(uid, item["name"])
        with self.lock:
            s.slot = {**slot, "state": {"passed": "pass", "failed": "fail", "skipped": "skip"}[result], "says": says, "pct": 100}
            if result == "passed":
                s.passed += 1
                s.done[uid] = item["what"]
                if s.plan.total is not None and item["n"] >= s.plan.total:
                    s.next, s.on = None, False
                    return
                try:
                    s.next = s.plan.item(item["n"])
                except RowsError as err:
                    s.next, s.on = None, False
                    s.slot["says"] = str(err)
            elif result == "failed":
                s.failed += 1
            else:
                s.skipped += 1

    # The tile ----------------------------------------------------------------------------------

    def summary(self) -> dict:
        s = self.stack
        if s and s.on:
            return {"text": f"Stack: {s.passed} passed, {s.failed} failed", "tone": "warn" if s.failed else "ok", "badge": str(s.passed)}
        if not self.reader:
            return {"text": "No reader connected", "tone": ""}
        r = self.reading
        if r and self.here:
            return {"text": (ndef.headline(r.says) or r.title)[:78], "tone": "ok"}
        return {"text": "Reader ready", "tone": "ok"}
