"""Everything the page shows, kept up to date in the background: sockets, drives, work, and the log of all three."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from benchkit import gate, ports

from . import kernel, sockets, usbtree, verdicts
from .link import Down, Refused
from .lists import Lists
from .shelf import Download, Shelf
from .store import Store, drive_name

TOOL = "usb"
IDENTITY = ("name", "seq", "size", "serial", "model")
DESTROYS = {"quick", "full", "speed", "erase", "write", "clone"}
log = logging.getLogger("usb")


def pick(d) -> dict:
    """What the helper needs to know a drive again."""
    if not isinstance(d, dict):
        raise Refused("Choose a drive first.")
    out = {k: d.get(k) for k in IDENTITY}
    if not all(isinstance(out[k], str) and len(out[k]) <= 200 for k in ("name", "serial", "model")) or not all(isinstance(out[k], int) and not isinstance(out[k], bool) for k in ("seq", "size")):
        raise Refused("Choose a drive first.")
    return out


class Bench:
    def __init__(self, state: Path, link, scan=usbtree.scan, model: str | None = None, lists: Lists | None = None, shelf: Shelf | None = None, every: float = 1.0, holder=ports.holder, store: Store | None = None, writes=lambda: gate.writes_state(TOOL)["on"]) -> None:
        self.store = store or Store(state / "usb.db")
        self.link, self.scan, self.every, self.holder, self.writes = link, scan, every, holder, writes
        self.lists = lists or Lists(state / "lists.json")
        self.shelf = shelf or Shelf(state / "images", self.store)
        self.model = sockets.model() if model is None else model
        self.devices: list[dict] = []
        self.drives: list[dict] = []
        self.jobs: dict[str, dict] = {}
        self.sure = gate.Confirmations(ttl=120)
        self.why = ""                                   # why the drives are not shown, when they are not
        self.trouble: dict[str, dict] = {}              # a port to what the kernel last said is wrong with it
        self.turns: dict[str, list[float]] = {}         # a port to when things came and went in it
        self.seen_at = 0.0
        self.since: dict[str, float] = {}               # a device in place to when it came
        self.secret: dict = {}                          # passwords for the next card, never written down
        self.boot = self._boot()
        mark = self.store.get("kernel", {})
        self.line = mark.get("n", 0) if mark.get("boot") == self.boot else 0
        self.first, self.known_works = True, set()
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._run, name="watch", daemon=True)

    @staticmethod
    def _boot() -> str:
        try:
            return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            return ""

    def begin(self) -> Bench:
        self.thread.start()
        return self

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(5)
        self.store.close()

    # Watching ------------------------------------------------------------------------------------------

    def _run(self) -> None:
        turn = 0
        while not self.stop.is_set():
            try:
                self.look(turn)
            except Exception:  # noqa: BLE001  one bad reading does not end the watching
                log.exception("watching")
            turn += 1
            watched = time.monotonic() - self.seen_at < 10
            self.wake.wait(self.every if watched or any(j["state"] == "running" for j in self.jobs.values()) else self.every * 2.5)
            self.wake.clear()

    def look(self, turn: int = 0) -> None:
        found = self.scan()
        with self.lock:
            self._compare(found)
        try:
            got = self.link.ask("look", after=self.line, timeout=20)
            self.why = ""
        except Refused as err:
            self.why = str(err)
            if isinstance(err, Down):
                self.drives = []
            return
        with self.lock:
            self._kernel(got["kernel"])
            self.drives = got["drives"]
            self._work(got["jobs"])
            self.first = False

    def _compare(self, found: list[dict]) -> None:
        """What came and what went since the last look."""
        picture = self.picture()
        was, now = {self._key(d): d for d in self.devices}, {self._key(d): d for d in found}
        t = time.time()
        for key, d in was.items():
            if key not in now and not sockets.inside(d, picture):
                self.since.pop(key, None)
                self.store.event("out", f"{usbtree.title(d)} pulled out", self._where(d["path"]), "", d["path"], t)
                self._turn(d, t)
        for key, d in now.items():
            if key in was:
                continue
            self.since[key] = t
            self.trouble.pop(d["path"], None)
            if self.devices or not self.first:
                if not sockets.inside(d, picture):
                    bad = next((a for a in usbtree.advice(d, found) if a["tone"]), None)
                    self.store.event("in", f"{usbtree.title(d)} plugged in", f"{usbtree.kind(d)[0]}, {usbtree.speed(d['speed'])}. {self._where(d['path'])}" + (f" {bad['title']}." if bad else ""), bad["tone"] if bad else "", d["path"], t)
        self.devices = found

    @staticmethod
    def _key(d: dict) -> str:
        return f"{d['path']}/{d['number']}/{d['vid']:04x}{d['pid']:04x}"

    def _turn(self, d: dict, t: float) -> None:
        """A thing that comes and goes by itself is a plug that does not hold."""
        key = f"{d['path']}/{d['vid']:04x}{d['pid']:04x}"
        turns = self.turns[key] = [x for x in self.turns.get(key, []) if x > t - 60] + [t]
        if len(turns) >= 4:
            says = "It went in and out four times within a minute. The plug is loose, the cable is bad, or it gets too little power."
            self.trouble[d["path"]] = {"title": "Keeps dropping out", "text": says, "tone": "bad", "t": t, "kind": "loose"}
            self.store.event("loose", f"{usbtree.title(d)} keeps dropping out", says, "bad", d["path"], t)

    def _where(self, path: str) -> str:
        name = self.socket_name(path)
        return f"{name}." if name else f"Port {path}."

    def socket_name(self, path: str) -> str:
        picture = self.picture()
        ident, direct = sockets.place(picture, path)
        name = next((s["name"] for s in picture["sockets"] if s["id"] == ident), "")
        return name if direct or not name else f"Hub in the {name[0].lower()}{name[1:]}"

    def _kernel(self, lines: list[dict]) -> None:
        for x in lines:
            self.line = max(self.line, x["n"])
            got = kernel.explain(x["text"])
            if not got:
                continue
            path = got["path"]
            if got["disk"] and not path:
                path = next((d["path"] for d in self.drives if d["name"] == got["disk"]), "")
            # Work on a drive says itself what went wrong with it: the log has it once.
            where = f" {self._where(path)}" if path else ""
            self.store.event(got["kind"], got["title"], got["text"] + where, got["tone"], path, x["t"])
            if path and got["tone"] == "bad":
                self.trouble[path] = {"title": got["title"], "text": got["text"], "tone": "bad", "t": x["t"], "kind": got["kind"]}
            if got["kind"] in ("supply", "supply-ok", "dead"):
                self.trouble["device"] = {"title": got["title"], "text": got["text"], "tone": got["tone"], "t": x["t"], "kind": got["kind"]}
        if lines:
            self.store.set("kernel", {"n": self.line, "boot": self.boot})
        for path in [p for p, x in self.trouble.items() if time.time() - x["t"] > 300 or x["kind"] == "supply-ok"]:
            del self.trouble[path]

    def _work(self, jobs: list[dict]) -> None:
        for v in jobs:
            old, v = self.jobs.get(v["id"]), self.named(v)
            if not old or old["state"] == "running" != v["state"]:
                kept = v
                if v["state"] != "running":
                    try:
                        kept = self.named(self.link.ask("job", id=v["id"])["job"])      # with what its chart is drawn from
                    except Refused:
                        pass
                self.store.work({**kept, "boot": self.boot})
            self.jobs[v["id"]] = v
        alive = {v["id"] for v in jobs}
        for ident in [i for i in self.jobs if i not in alive]:
            del self.jobs[ident]
        if self.first or any(i not in alive for i in self.known_works):
            self.store.lost(alive)
        self.known_works = {v["id"] for v in jobs if v["state"] == "running"}

    def named(self, v: dict) -> dict:
        """An image by the name its project gives it, where that is known, and not by its file's."""
        title = (self.store.get("images", {}).get(v["about"].get("image")) or {}).get("title")
        return {**v, "about": {**v["about"], "title": title}} if title else v

    # For the page ------------------------------------------------------------------------------------------

    def picture(self) -> dict:
        return sockets.board(self.model, self.store.get("sockets"))

    def usb(self) -> dict:
        with self.lock:
            found, picture, trouble = list(self.devices), self.picture(), dict(self.trouble)
        out = []
        for d in found:
            if sockets.inside(d, picture) or d["ports"] and any(self._halves(d, x) for x in found):
                continue
            what, icon = usbtree.kind(d)
            ident, direct = sockets.place(picture, d["path"])
            who = next((w for w in (self.holder(f"/dev/{t}") for t in d["links"].get("tty", [])) if w), "")
            storage = any(f["class"][0] == 8 for f in d["faces"])
            out.append({"path": d["path"], "title": usbtree.title(d), "short": usbtree.short(d), "kind": what, "icon": icon, "speed": usbtree.speed(d["speed"]), "mbps": d["speed"], "power": d["power"], "own_supply": d["own_supply"], "socket": ident, "direct": direct,
                        "where": self.socket_name(d["path"]) or f"Port {d['path']}", "used": who, "advice": usbtree.advice(d, found), "trouble": trouble.get(d["path"]), "since": self.since.get(self._key(d), 0), "hub": bool(d["ports"]),
                        "ejected": storage and not d["links"].get("disk") and time.time() - self.since.get(self._key(d), 0) > 8, "drives": d["links"].get("disk", [])})
        here = {d["path"] for d in out}
        # What the kernel complains about in a port that holds nothing it knows.
        lost = [{"path": p, "where": self.socket_name(p) or ("This device" if p == "device" else f"Port {p}"), "socket": sockets.place(picture, p)[0], **x} for p, x in trouble.items() if p not in here]
        fed = [d["path"] + "." for d in out if d["hub"] and d["own_supply"]]      # what hangs on a hub with a supply of its own costs this device nothing
        return {"devices": out, "problems": lost, "board": picture, "asks": sum(d["power"] for d in out if not d["own_supply"] and d["socket"] and not any(d["path"].startswith(p) for p in fed))}

    @staticmethod
    def _halves(d: dict, x: dict) -> bool:
        """Whether d is the USB 2 half of the USB 3 hub x. One hub to a person, two to the kernel."""
        return d["speed"] < 5000 <= x["speed"] and bool(x["ports"]) and x["vid"] == d["vid"] and x["path"] in sockets.pair(d["path"])

    def device(self, path: str) -> dict:
        from . import descriptors
        d = next((d for d in self.devices if d["path"] == path), None)
        if not d:
            raise Refused("That device is not plugged in any more.")
        row = next((x for x in self.usb()["devices"] if x["path"] == path), {})
        return {**d, **row, "raw": descriptors.rows(self.raw(path), d["speed"])[:200], "usb": f"{d['vid']:04x}:{d['pid']:04x}"}

    raw = staticmethod(usbtree.raw)

    def last(self, d: dict, works: list[dict]) -> dict | None:
        """The last test of this very drive. A card in a reader has no number of its own, so there it counts for as long as it stays in."""
        reader = "reader" in d.get("product", "").lower()
        for v in works:
            if v["kind"] not in ("quick", "full", "check") or v["state"] != "done":
                continue
            o = v["drive"]
            if o.get("seq") == d["seq"] and v.get("boot") == self.boot or not reader and len(d["serial"]) >= 6 and all(o.get(k) == d[k] for k in ("serial", "size", "model")):
                return v
        return None

    def drive(self, d: dict, works: list[dict]) -> dict:
        found = d.get("contents") or {}
        last = self.last(d, works)
        out = {**pick(d), "title": drive_name(d), "claims": verdicts.size(d["size"]) if d["size"] else "No card", "path": d["path"], "where": self.socket_name(d["path"]) or f"Port {d['path']}", "mbps": d["speed"], "locked": d["locked"], "system": d["system"],
               "used": d["used"], "job": d["job"], "unit": d["unit"], "table": found.get("table", ""), "is": found.get("is", ""), "says": found.get("says", ""), "reading": not found and bool(d["size"]) and not d["job"],
               "parts": [{"number": p["number"], "size": p["size"], "claims": verdicts.size(p["size"]), "fs": p["fs"], "label": p["label"] or p["name"], "opens": p["fs"] in OPENS} for p in found.get("parts", [])],
               "last": {"id": last["id"], "t": last["ended"], "kind": last["kind"], **{k: verdicts.result(last)[k] for k in ("tone", "word", "title")}} if last else None}
        dev = next((x for x in self.devices if x["path"] == d["path"]), None)
        what = usbtree.kind(dev)[1] if dev else ""
        out["icon"] = what if what in ("card", "disk", "stick") else "stick"
        out["slow"] = bool(dev and dev["can"] >= 5000 and dev["speed"] == 480)
        # The one large word, worst news first.
        if d["system"]:
            out.update(word="THIS DEVICE", tone="", line="This device runs from it. It is never written to.")
        elif not d["size"]:
            out.update(word="NO CARD", tone="", line="Put a card in the reader.")
        elif d["job"]:
            j = self.jobs.get(d["job"])
            out.update(word="WORKING", tone="", line=f"{verdicts.DOING.get(j['kind'], 'Working on')} it, {j['pct']:.0f} %" if j else "Work is going on with it")
        elif d["used"]:
            out.update(word="IN USE", tone="warn", line=f"{d['used'][0].upper()}{d['used'][1:]} has it open. Take it out and put it back in to use it here.")
        elif found.get("is") == "unreadable":
            out.update(word="FAILING", tone="bad", line="Not even its beginning can be read. Try another reader or socket before giving up on it.")
        elif last:
            out.update(word=out["last"]["word"], tone=out["last"]["tone"], line=out["last"]["title"])
        else:
            out.update(word="NOT TESTED", tone="", line="Quick Test shows within minutes whether it is real.")
        return out

    def job(self, v: dict) -> dict:
        out = {k: v[k] for k in ("id", "kind", "state", "phase", "phase_id", "pct", "done", "total", "rate", "left", "firm", "started", "ended", "bad", "about")}
        out.update(name=verdicts.NAMES.get(v["kind"], "Work"), title=drive_name(v["drive"]), claims=verdicts.size(v["drive"].get("size")), drive=v["drive"], other=drive_name(v["other"]) if v.get("other") else "",
                   doing=f"{verdicts.DOING.get(v['kind'], 'Working on')} {drive_name(v['drive'])}", outcome=verdicts.result(v) if v["state"] != "running" else None)
        return out

    def state(self) -> dict:
        self.seen_at = time.monotonic()
        works = self.store.works(200)
        with self.lock:
            drives, jobs = list(self.drives), list(self.jobs.values())
        now = self.shelf.now
        return {"writes": self.writes(), "why": self.why, "usb": self.usb(), "drives": [self.drive(d, works) for d in drives], "jobs": [self.job(v) for v in sorted(jobs, key=lambda v: -v["started"])],
                "download": now.view() if now and (now.state == "running" or time.time() - now.ended < 3600) else None}

    def full(self, ident: str) -> dict:
        """One piece of work with its curves, going on or long over."""
        try:
            v = self.named(self.link.ask("job", id=ident)["job"])
        except Refused:
            v = self.store.one(ident)
            if not v:
                raise
        out = {**self.job(v), "phases": v.get("phases", []), "areas": v.get("areas", []), "curves": v.get("curves", {}), "size": v.get("size") or v["drive"].get("size"), "result": v["result"]}
        if v["result"].get("verdict") == "measured":
            out["classes"] = verdicts.classes(v["result"])
        return out

    # Doing ------------------------------------------------------------------------------------------------------

    def allowed(self) -> None:
        if not self.writes():
            raise Refused("Writes are off for this tool on this device. Turn them on from the DDT console (Allow writes, on a Dev device only).")

    def find(self, chosen) -> dict:
        want = pick(chosen)
        with self.lock:
            d = next((d for d in self.drives if pick(d) == want), None)
        if not d:
            raise Refused("That is not the drive that was chosen any more. It was taken out or changed: choose again.")
        return d

    def plan(self, kind: str, chosen, options: dict) -> dict:
        """What this work will do, in words, and a token that is good for exactly it."""
        d = self.find(chosen)
        if kind in DESTROYS or kind == "put" or kind == "backup" and options.get("to"):
            self.allowed()
        name, was = f"{drive_name(d)}, {verdicts.size(d['size'])}", (d.get("contents") or {}).get("says") or "unknown"
        victim, holds = name, was
        if kind == "clone":
            other = self.find(options.get("onto"))
            victim, holds = f"{drive_name(other)}, {verdicts.size(other['size'])}", (other.get("contents") or {}).get("says") or "unknown"
        return {"token": self.sure.issue(self._action(kind, chosen, options)), "erases": kind in DESTROYS, "drive": victim, "was": holds, "where": self.socket_name(d["path"] if kind != "clone" else other["path"])}

    @staticmethod
    def _action(kind: str, chosen, options: dict) -> dict:
        return {"kind": kind, "drive": pick(chosen), "options": options}

    def run(self, kind: str, chosen, options: dict, token: str) -> str:
        if not self.sure.redeem(token, self._action(kind, chosen, options)):
            raise Refused("That took too long, or something was changed in between. Look at it again and start it once more.")
        return self.start(kind, chosen, options)

    def start(self, kind: str, chosen, options: dict) -> str:
        if kind in DESTROYS or kind == "put" or kind == "backup" and options.get("to"):
            self.allowed()
        ident = self.link.ask("start", kind=kind, drive=pick(chosen), options=options)["id"]
        self.wake.set()
        try:
            v = self.named(self.link.ask("job", id=ident)["job"])
            with self.lock:
                self.jobs[ident] = v
            self.store.work({**v, "boot": self.boot})
        except Refused:
            pass
        return ident

    def fetch(self, item: dict, then: dict | None = None) -> Download:
        """Download an image, and write it to a drive once its checksum was right, if that was asked for with it."""
        if then:
            self.allowed()
            self.find(then["drive"])
        return self.shelf.fetch(item, then, self._fetched)

    def _fetched(self, d: Download) -> None:
        if not d.then or d.state != "done":
            return
        try:
            d.then["job"] = self.start("write", d.then["drive"], {**d.then["options"], "source": {"in": "images", "name": d.name}})
        except Refused as err:
            d.state, d.says = "failed", f"The image is on this device now, but writing it did not start. {err}"

    def summary(self) -> dict:
        with self.lock:
            jobs, drives, devices = list(self.jobs.values()), list(self.drives), len(self.usb()["devices"])
            trouble = [{"path": p, **x} for p, x in self.trouble.items() if x["tone"] == "bad"]
        alerts = [{"id": f"usb-{x['kind']}-{x['path']}", "title": x["title"], "text": x["text"][:160], "tone": x["tone"]} for x in trouble][:3]
        for v in jobs:
            if v["state"] in ("done", "failed") and time.time() - v["ended"] < 900 and v["ended"] - v["started"] > 45:
                r = verdicts.result(v)
                alerts.append({"id": f"job-{v['id']}", "title": f"{drive_name(v['drive'])}: {r['word'].capitalize()}", "text": r["title"], "tone": r["tone"]})
        going = [v for v in jobs if v["state"] == "running"]
        load = self.shelf.now if self.shelf.now and self.shelf.now.state == "running" else None
        if going:
            v = going[0]
            text, tone = f"{verdicts.DOING.get(v['kind'], 'Working on')} {drive_name(v['drive'])}, {v['pct']:.0f} %", "ok"
        elif load:
            text, tone = f"Downloading {load.item['name']}", "ok"
        elif trouble:
            text, tone = trouble[0]["title"], "bad"
        else:
            drives = [d for d in drives if not d["system"] and d["size"]]
            text = f"{devices} device{'s' if devices != 1 else ''}, {len(drives)} drive{'s' if len(drives) != 1 else ''}" if devices else "Nothing plugged in"
            tone = "ok" if devices else ""
        return {"text": text[:78], "tone": tone, "alerts": alerts[:6]}


OPENS = {"fat12", "fat16", "fat32", "exfat", "ntfs", "ext2", "ext3", "ext4", "iso9660"}


def device_zone() -> str:
    """This device's own time zone, to begin with."""
    try:
        zone = os.path.realpath("/etc/localtime").split("/zoneinfo/", 1)[1]
        return "UTC" if zone.startswith("Etc/") else zone
    except IndexError:
        return ""
