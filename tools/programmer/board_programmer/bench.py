"""The bench: the boards that are plugged in, what is known of each, and the work on them.

A board is touched in one place, present(), which looks at USB and at who has it open again every
time, right before a program or the terminal opens it. Anything else only reads.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from benchkit import builtin, gate

from . import boot, elf, flows, images, improv, known, ports, usb
from .jobs import Job
from .programs import Failed, Stopped
from .serialport import Port, PortError
from .shelf import Shelf, ShelfError
from .terminal import Session

TOOL = "programmer"
AT_ONCE = 4                  # boards written at the same time in a stack
GONE_AFTER = 8.0             # a board that is away longer than this was unplugged, not restarted
WRITES = {"install", "restore", "erase"}   # what a board built into the tester is kept from
LATELY = 60.0                # how long a board stays another tool's after that tool let go of it
SETTINGS = {2, 4, 5, 0x81, 0x82, 0x83}   # data partitions that hold what a person set: NVS and its keys, files
log = logging.getLogger("programmer")


class Refused(Exception):
    """Said to the person as it is, with an HTTP status."""

    def __init__(self, says: str, status: int = 409) -> None:
        super().__init__(says)
        self.status = status


def a(chip: str) -> str:
    """The chip with its article: an ESP32, an STM32F4, a SAMD21."""
    return ("an " if chip[:1] in "AERn" or chip.startswith(("STM", "SPI")) else "a ") + chip


def mb(n: int) -> str:
    return "" if not n else f"{n // 1024 ** 2} MB" if n >= 1024 ** 2 else f"{n // 1024} kB"


class Bench:
    def __init__(self, state: Path, sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev"), watch: ports.Watch | None = None, helper=ports.ask, writes=None, built_in=None,
                 programs: str = "", env: dict | None = None, patience: float = 1.0) -> None:
        self.shelf = Shelf(state)
        self.roots, self.watch, self.helper = (sys_root, dev_root), watch or ports.Watch(), helper
        self.programs, self.env = programs, env   # another folder of programs, for tests and the demo
        self.patience = patience                  # how long a board is given to say something: less in tests
        self.writes = writes or (lambda: gate.writes_state(TOOL)["on"])
        self.built_in = built_in or builtin.entries   # the boards inside the tester, read again every time
        self.confirms = gate.Confirmations(ttl=600)   # long enough to read what will happen
        self.lock = threading.RLock()
        self.ids: dict[str, dict] = {}       # path: {identity, n, seen}
        self.count = 0
        self.facts: dict[str, dict] = {}     # board id: what is known
        self.before: dict[str, dict] = {}    # what was known before the last write
        self.others: dict[tuple, dict] = {}  # boards another tool has used: {by, tool, at}
        self.jobs: dict[str, Job] = {}       # path: the latest job there
        self.session: Session | None = None
        self.stack: Stack | None = None
        self.loose: list[dict] = []
        self.ended: list[Job] = []

    def close(self) -> None:
        if self.stack:
            self.stack.stop()
        if self.session:
            self.session.close()
        # A write that is under way is let finish: stopped half way, it leaves a board that does not start.
        end = time.monotonic() + 80
        for job in list(self.jobs.values()):
            if not job.firm:
                job.cancel.set()
            if job.state == "running" and not job.done.wait(max(0.0, end - time.monotonic())):
                job.cancel.set()
                job.done.wait(8)
        self.shelf.close()

    # What is plugged in ----------------------------------------------------------------------

    def boards(self, fresh: bool = False) -> list[dict]:
        found, loose = usb.scan(*self.roots)
        now, out = time.monotonic(), []
        with self.lock:
            self.loose = loose
            for b in found:
                known_as = self.ids.get(b["path"])
                if not known_as or known_as["identity"] != b["identity"]:
                    if known_as:
                        self.facts.pop(known_as["id"], None)
                    self.count += 1
                    known_as = self.ids[b["path"]] = {"identity": b["identity"], "id": f"{b['path']}@{self.count}", "since": time.time()}
                known_as["seen"] = now
                b.update(id=known_as["id"], since=known_as["since"], port=0)
                out.append(b)
            for path in [p for p, k in self.ids.items() if now - k["seen"] > GONE_AFTER]:
                self.facts.pop(self.ids.pop(path)["id"], None)
        for b in out:
            self.describe(b, fresh)
        return out

    def describe(self, b: dict, fresh: bool = False) -> None:
        f = b["facts"] = self.facts.get(b["id"])
        chips = [f["chip"]] if f and f["chip"] else b["chips"]
        b["chip"] = chips[0] if len(chips) == 1 else ""
        b["title"] = ", ".join(x for x in (f["chip"], mb(f["flash"])) if x) if f and f["chip"] else b["name"]
        b["mac"] = f["mac"] if f and f["mac"] else b["mac"]
        me = (b["path"], b["identity"][0], b["serial"])
        with self.lock:
            job = self.jobs.get(b["path"])
        # While a flasher of ours runs, the lock is in its name. That is no other tool's, so nobody is asked then.
        working = bool(job and job.state == "running")
        use = {"state": "busy", "by": job.title, "tool": ""} if working else self.watch.of(b["nodes"], b["ports"], fresh)
        with self.lock:
            if use["state"] == "used":
                self.others[me] = {"by": use["by"], "tool": use["tool"], "at": time.monotonic()}
            last = self.others.get(me)
        if use["state"] == "free" and last and time.monotonic() - last["at"] < LATELY:
            # A tool that restarts its board lets go of it for a moment. It is still that tool's.
            use = {"state": "used", "by": last["by"], "tool": last["tool"], "lately": True}
        if self.session and self.session.state != "closed" and self.session.board["path"] == b["path"] and use["state"] == "free":
            use = {"state": "here", "by": "the Terminal", "tool": ""}
        b["use"] = use
        flow = flows.pick(b)
        b["can"] = {"identify": bool(flow), "backup": bool(flow and flow.reads), "install": bool(flow and flow.writes), "terminal": bool(b["ports"]),
                    "erase": b["kind"] in ("uart", "esp", "isp", "pico", "picorun", "dfu", "spi") and not (f and known.FAMILY.get(f["chip"]) == "AVR" and b["kind"] != "isp")}
        b["with"] = b["extra"].get("with", "")
        try:
            b["built_in"] = self.inside(b)
        except builtin.BuiltInError as err:
            b["built_in"] = {"id": "", "name": "", "tool": "", "title": "", "how": "unknown", "says": str(err)}
        if b["built_in"]:
            b["can"].update(install=False, erase=False)
        b["runs"] = self.runs(f)

    @staticmethod
    def runs(f: dict | None) -> str:
        """What is on a board now, in words."""
        if not f:
            return ""
        name = " ".join(x for x in (f["firmware"] or f["project"], f["version"]) if x)
        if name and f["firmware"] and f["project"] and f["project"].lower() != f["firmware"].lower():
            name += f" ({f['project']})"
        return name or ("Nothing: its flash is empty" if f["blank"] else "")

    def board(self, ident: str) -> dict:
        b = next((b for b in self.boards() if b["id"] == ident), None)
        if not b:
            raise Refused("That board is not plugged in any more.", 404)
        return b

    def inside(self, b: dict, mac: str = "") -> dict | None:
        """What is said of a board that is built into the tester, or None for any other."""
        e = builtin.find({"usb": b["usb"], "serial": b["serial"], "socket": b["path"], "mac": mac or b["mac"]}, self.built_in())
        return {**{k: e[k] for k in ("id", "name", "tool", "title", "how")}, "says": builtin.refusal(e)} if e else None

    def spare(self, kind: str, b: dict, mac: str = "") -> None:
        """Refuses to write over a board that is built into the tester. Reading it and backing it up are fine."""
        if kind not in WRITES:
            return
        try:
            e = self.inside(b, mac)
        except builtin.BuiltInError as err:
            raise Refused(str(err)) from None
        if e:
            raise Refused(e["says"], 423)

    def mark(self, board_id: str, on: bool, name: str = "", tool: str = "") -> dict:
        """Mark a board as built in, or take the mark off. The list belongs to root, so the helper writes it."""
        b = self.board(board_id)
        if on:
            self.helper({"do": "built-in", "op": "add", "usb": b["usb"], "serial": b["serial"], "socket": b["path"], "mac": b["mac"],
                         "name": name.strip() or b["title"], "tool": tool})
        else:
            if not b["built_in"] or not b["built_in"]["id"]:
                raise Refused("That board is not marked as built in.")
            self.helper({"do": "built-in", "op": "remove", "id": b["built_in"]["id"]})
        return self.board(board_id)["built_in"] or {}

    def free(self, b: dict) -> None:
        """Refuses anything but a board that is known to be free."""
        self.describe(b, fresh=True)
        use = b["use"]
        if use["state"] == "used":
            by = use["by"]
            raise Refused(f"{by[:1].upper() + by[1:]} " + ("was using this board a moment ago. Wait a minute, or stop it there." if use.get("lately") else "is using this board. Stop it there first.") + " It was not touched.")
        if use["state"] == "unknown":
            raise Refused(self.watch.why or "This device cannot tell whether another program is using this board, so it was not touched.")
        if use["state"] == "busy":
            raise Refused(f"This board is busy: {use['by']}.")

    def present(self, was: dict, cancel: threading.Event, wait: float, kinds: tuple = ()) -> dict:
        """The board a job is working on, as it is now. Waits for one that is restarting, and refuses one another program took."""
        end = time.monotonic() + wait
        while True:
            now = next((b for b in usb.scan(*self.roots)[0] if b["path"] == was["path"]), None)
            if now and was["kind"] == "uart" and now["identity"] != was["identity"]:
                raise Failed("The board was unplugged part way through.", "Leave it plugged in until it says it is done.")
            if now and (not kinds or now["kind"] in kinds) and (now["ports"] or now["kind"] in ("pico", "picorun", "dfu", "probe", "isp", "uf2", "spi")):
                use = self.watch.of(now["nodes"], now["ports"], fresh=True)
                if use["state"] == "used":
                    raise Failed(f"{use['by'][:1].upper() + use['by'][1:]} opened this board, so the work on it was stopped.", "Stop it there, then try again.")
                if use["state"] == "unknown":
                    raise Failed(self.watch.why or "This device can no longer tell who is using the board.")
                return now
            if time.monotonic() > end:
                raise Failed("The board is not there any more.", "Check its cable, and plug it in again.")
            if cancel.wait(0.25):
                raise Stopped

    def allowed(self) -> None:
        if not self.writes():
            raise Refused("This tool only listens until Allow Writes is on for Board Programmer in the DDT console.", 403)

    # What fits ------------------------------------------------------------------------------------

    @staticmethod
    def fits(b: dict, item: dict) -> dict:
        """{ok, why, sure}: whether firmware suits a board, and what is in the way. sure is false while the chip is not known."""
        def no(why: str, **more) -> dict:
            return {"ok": False, "why": why, "sure": True, **more}
        kind, chips, f = item["kind"], item["chips"], b.get("facts")
        if b.get("built_in"):
            return no(b["built_in"]["says"])
        if kind == "elf":
            return no("It names the functions in a crash. It is not written to a board.")
        if kind == "raw" or not chips:
            return no("Set which chip it is for first.")
        if item["unsure"]:
            return no("Set where in the chip it goes first.")
        ways = {"uart": ("esp", "avr", "stm32"), "esp": ("esp",), "avr": ("avr",), "isp": ("avr",), "pico": ("pico",), "picorun": ("pico",), "dfu": ("stm32",),
                "probe": ("stm32",), "uf2": ("uf2",), "spi": ()}.get(b["kind"], ())
        if kind not in ways:
            return no("It is for the " + " and ".join(chips) + ".")
        chip = b.get("chip") or (f or {}).get("chip", "")
        if not chip:
            return {"ok": True, "why": "", "sure": False}
        if not known.same_family(chips, chip):
            return no(f"It is for the {' and '.join(chips)}. This board has {a(chip)}.")
        if f and f["encrypted"]:
            return no("This board's flash is encrypted by its maker. Plain firmware on it would not start.")
        if f and f["secure_boot"]:
            return no("This board only starts firmware signed with its maker's key.")
        flash = (f or {}).get("flash", 0)
        if flash and item["needs"] > flash:
            return no(f"It needs {mb(item['needs'])} of flash. This board has {mb(flash)}.")
        return {"ok": True, "why": "", "sure": True}

    # Work -----------------------------------------------------------------------------------------------

    def plan(self, kind: str, board_id: str, ident: str = "", options: dict | None = None) -> dict:
        """What will happen, in steps and warnings, and a token that starts exactly that."""
        o = self.options(options)
        b = self.board(board_id)
        self.spare(kind, b)
        self.free(b)
        flow = flows.pick(b, o["ask"])
        if not flow:
            raise Refused(f"This tool cannot program it. Use {b['with']}." if b["with"] else "This tool cannot program that.")
        f, warn, steps = b["facts"], [], []
        item = self.shelf.get(ident) if kind == "install" else self.shelf.backup(ident) if kind == "restore" else None
        if kind != "identify" and not f:
            return {"need": "identify", "says": "Find out what this board is first. It takes a few seconds and restarts the board."}
        flash = (f or {}).get("flash", 0)
        if kind == "install":
            fit = self.fits(b, item)
            if not fit["ok"]:
                raise Refused(fit["why"])
            warn += self.warnings(b, item, o)
        elif kind == "restore":
            warn += self.restoring(b, item)
        elif kind == "erase":
            warn.append("Everything on it goes: its firmware, its settings and its Wi-Fi.")
        o["backup"] = o["backup"] and kind != "backup" and flow.reads and kind != "identify"
        steps.append(("check", "Check the board", 4))
        if kind == "backup" or o["backup"]:
            steps.append(("backup", f"Back up {mb(flash)}".strip(), self.reading(b, o, flash)))
        if kind == "erase" or o["erase"] and kind == "install":
            steps.append(("erase", "Erase everything", 15 if f and known.FAMILY.get(f["chip"]) == "Espressif" else 8))
        if kind in ("install", "restore"):
            count = item["size"]
            steps.append(("write", f"Write {mb(count)} and check it", self.writing(b, o, count)))
        if kind in ("install", "restore") and flow.start is not flows.Flow.start:
            steps.append(("start", "Watch it start", 10))
        action = {"kind": kind, "board": board_id, "id": ident, "options": o}
        return {"need": "", "title": self.name(kind, item), "steps": [{"id": i, "label": label, "seconds": round(s)} for i, label, s in steps],
                "seconds": round(sum(s for *_, s in steps)), "warnings": warn, "options": o, "speeds": list(flow.speeds), "can_backup": flow.reads,
                "backup_size": flash, "action": action, "token": self.confirms.issue(action)}

    @staticmethod
    def options(o: dict | None) -> dict:
        o = o if isinstance(o, dict) else {}
        speed = o.get("speed") or 0
        if isinstance(speed, bool) or speed not in (0, 115200, 230400, 460800, 921600):
            raise Refused("That is not a speed this tool uses.", 400)
        ask = o.get("ask") or ""
        if ask not in ("", "esp", "avr", "stm32", "nano-old", "mega"):
            raise Refused("Unknown kind of board.", 400)
        return {"backup": o.get("backup") is not False, "erase": o.get("erase") is True, "speed": speed, "ask": {"nano-old": "avr", "mega": "avr"}.get(ask, ask),
                "avr": ask if ask in ("nano-old", "mega") else ""}

    @staticmethod
    def name(kind: str, item: dict | None) -> str:
        return {"identify": "Identifying", "backup": "Backing up", "erase": "Erasing"}.get(kind) or \
            ("Installing " + item["title"] if kind == "install" else "Restoring the backup of " + time.strftime("%-d %B", time.localtime(item["added"])))

    @staticmethod
    def reading(b: dict, o: dict, count: int) -> float:
        kind, f = b["kind"], b.get("facts") or {}
        if kind == "esp":
            return count / 350_000 + 4
        if kind == "uart" and known.FAMILY.get(f.get("chip", "")) == "Espressif":
            return count * 10.5 / min(o["speed"] or 460800, 460800) + 4
        return count / {"spi": 180_000, "pico": 400_000, "picorun": 400_000, "dfu": 40_000, "probe": 60_000}.get(kind, 7_000) + 3

    @staticmethod
    def writing(b: dict, o: dict, count: int) -> float:
        kind, f = b["kind"], b.get("facts") or {}
        if kind == "esp":
            return count / 200_000 + 5
        if kind == "uart" and known.FAMILY.get(f.get("chip", "")) == "Espressif":
            return max(count * 6.5 / (o["speed"] or 460800), count / 150_000) + 5   # sent packed, and flash has a pace of its own
        return count / {"spi": 60_000, "pico": 150_000, "picorun": 150_000, "dfu": 20_000, "probe": 25_000, "uf2": 60_000}.get(kind, 4_000) + 4

    def warnings(self, b: dict, item: dict, o: dict) -> list[str]:
        f, out = b["facts"] or {}, []
        if not item["whole"]:
            run = next((p for p in f.get("partitions", []) if p["name"] == f.get("running")), None)
            if not run:
                raise Refused("This file is only the app, and this board has no bootloader for it to start from. Use the full image instead: its name often has factory or merged in it.")
            if item["size"] > run["size"]:
                raise Refused(f"This file is only the app, and it is bigger than the {mb(run['size'])} the board sets aside for one. Use the full image instead.")
            out.append(f"This file is only the app. It replaces the one that runs now ({run['name']}, at {run['offset']:#x}) and keeps the board's bootloader and layout.")
        elif item["kind"] == "esp" and not o["erase"] and f.get("partitions"):
            if not self.keeps(f, item):
                out.append("The board's settings and Wi-Fi are not kept: this firmware lays its flash out in another way, or covers the place they are in.")
        if item["kind"] == "esp" and o["erase"]:
            out.append("The board's settings and Wi-Fi are erased as well.")
        if item["kind"] == "stm32" and item["parts"][0]["offset"] not in (known.STM32_FLASH, 0):
            out.append(f"It starts at {item['parts'][0]['offset']:#x}, after a bootloader that has to be on the chip already.")
        if item["note"] and item["kind"] in ("esp", "pico", "uf2"):
            out.append(item["note"])
        if item["source"] and item["checked"] == "none":
            out.append("Its maker publishes no checksum, so only its own structure was checked.")
        return out

    def restoring(self, b: dict, item: dict) -> list[str]:
        f, out = b["facts"] or {}, []
        if not known.same_family([item["chip"]], f.get("chip", "")):
            raise Refused(f"This backup is of {a(item['chip'])}. This board has {a(f['chip']) if f.get('chip') else 'another chip'}.")
        if f.get("flash") and item["size"] > f["flash"]:
            raise Refused(f"This backup is {mb(item['size'])}, and this board has {mb(f['flash'])} of flash.")
        if item.get("encrypted") or f.get("encrypted"):
            raise Refused("Its flash is encrypted with a key that never leaves the chip, so a backup cannot be written back over USB.")
        mine = item.get("mac") or item.get("serial")
        if mine and mine != (f.get("mac") or f.get("serial")):
            out.append(f"This backup is from another board ({mine}). Its Wi-Fi, names, keys and radio calibration come with it. Two boards that share them get in each other's way on a network, so do not run both.")
        out.append("Everything on the board now is replaced.")
        return out

    def start(self, action: dict, token: str) -> Job:
        """Begin what a plan described. The token is good once, and only for that."""
        self.allowed()
        if not isinstance(action, dict) or set(action) != {"kind", "board", "id", "options"} or not self.confirms.redeem(token, action):
            raise Refused("That took a while, or something changed. Check the summary and start again.")
        return self.begin(action["kind"], str(action["board"]), str(action["id"]), action["options"])

    def begin(self, kind: str, board_id: str, ident: str, o: dict, stack: str = "") -> Job:
        with self.lock:
            b = self.board(board_id)
            self.spare(kind, b)
            self.free(b)
            if kind == "identify":
                b["facts"] = None   # asked anew: what was known before may be of another board on the same adapter
            item = self.shelf.get(ident) if kind == "install" else self.shelf.backup(ident) if kind == "restore" else None
            if self.session and self.session.board["path"] == b["path"]:
                self.session.close()
                self.session = None
            steps = {"identify": [("chip", "Read the chip")]}.get(kind) or [("check", "Check the board")]
            esp = b["kind"] == "esp" or b["kind"] == "uart" and o["ask"] in ("", "esp") and known.FAMILY.get((b["facts"] or {}).get("chip") or "ESP32") == "Espressif"
            if kind == "identify" and esp:
                steps += [("security", "Read its security settings"), ("flash", "See what is on it"), ("start", "Listen to it start")]
            if kind == "backup" or o["backup"] and kind in ("install", "restore", "erase"):
                steps.append(("backup", "Back it up"))
            if kind == "erase" or o["erase"] and kind == "install":
                steps.append(("erase", "Erase it"))
            if kind in ("install", "restore"):
                steps.append(("write", "Write and check"))
            flow = flows.pick(b, o["ask"])
            if kind in ("install", "restore") and flow.start is not flows.Flow.start:
                steps.append(("start", "Watch it start"))
            job = Job(kind, self.name(kind, item), b, steps, firmware=item["id"] if kind == "install" else "", backup=item["id"] if kind == "restore" else "",
                      again={"kind": kind, "board": b["id"], "id": ident, "options": o}, stack=stack, item=item)
            self.jobs[b["path"]] = job
        if o.get("avr"):
            b = {**b, "facts": {**(b["facts"] or flows.facts()), "avr": o["avr"]}}
        job.run(lambda j: self.work(j, flow(self, j, b, o), item, o), self.finish)
        return job

    def work(self, job: Job, flow: flows.Flow, item: dict | None, o: dict) -> None:
        kind, b = job.kind, job.board
        try:
            if kind == "identify":
                self.keep_facts(b, flow.know())
                job.result["title"] = ", ".join(x for x in (flow.facts["chip"], mb(flow.facts["flash"])) if x)
                if any(s["id"] == "start" for s in job.steps):
                    with job.step("start") as flow.step:
                        self.heard(b, flow.start())
                job.says = self.runs(self.facts.get(b["id"])) or flow.facts["says"] or "It does not say what runs on it."
                return
            with job.step("check") as flow.step:
                f = flow.check()
                self.keep_facts(b, f)
                try:
                    self.spare(kind, b, f["mac"])   # behind a plain adapter only the chip itself says which board it is
                except Refused as err:
                    raise Failed(str(err)) from None
                if item and kind == "install":
                    fit = self.fits({**b, "facts": f, "chip": f["chip"]}, item)
                    if not fit["ok"]:
                        raise Failed(fit["why"], "Choose firmware for this board.")
                if job.about.get("stack") and self.stack and self.stack.has(f):
                    job.result["done_before"] = True
                    job.says = "This one is done already."
                    return
                esp = known.FAMILY.get(f["chip"]) == "Espressif" and f["chip"] != "ESP8266"
                if kind == "install" and esp and not f["encrypted"] and (not item["whole"] or not o["erase"]) and not f["partitions"]:
                    flow.contents()
                self.keep_facts(b, f)
            if any(s["id"] == "backup" for s in job.steps):
                with job.step("backup") as flow.step:
                    self.back_up(job, flow, f)
            if any(s["id"] == "erase" for s in job.steps):
                with job.step("erase") as flow.step:
                    job.firm = True
                    flow.wipe()
                    self.forget(b, blank=True)
            if kind in ("install", "restore"):
                with job.step("write") as flow.step:
                    pieces, made, args = self.pieces(f, item, o) if kind == "install" else ([(item["offset"], self.shelf.sound(item))], [], [])
                    job.firm = True
                    try:
                        flow.write(pieces, backup=kind == "restore", args=args)
                        self.forget(b)
                        self.learn(b, item, pieces, kind == "install")
                    finally:
                        for path in made:
                            path.unlink(missing_ok=True)
                    job.firm = False
            job.says = {"backup": f"Backed up. {mb(f['flash'])} is kept on this device.", "erase": "Everything on it is erased."}.get(kind, "Written, and checked against the file.")
            if any(s["id"] == "start" for s in job.steps):
                with job.step("start") as flow.step:
                    self.judge(job, flow.start(), item)
        finally:
            flow.leave()
            flow.keep.release()

    def keep_facts(self, b: dict, f: dict) -> None:
        with self.lock:
            now = self.ids.get(b["path"])
            if now and now["id"] == b["id"]:
                self.facts[b["id"]] = f

    def forget(self, b: dict, blank: bool = False) -> None:
        """After its flash changed, the chip is the same and what was on it is not."""
        with self.lock:
            f = self.facts.get(b["id"])
            if f:
                self.before[b["id"]] = f
                self.facts[b["id"]] = {**f, "firmware": "", "version": "", "project": "", "built": "", "partitions": [], "running": "", "blank": blank, "says": ""}

    def learn(self, b: dict, item: dict, pieces: list[tuple[int, Path]], new: bool) -> None:
        """What is on a board now is what was just written to it and compared, so it need not be asked again."""
        with self.lock:
            f = self.facts.get(b["id"])
            if not f:
                return
            if known.FAMILY.get(f["chip"]) == "Espressif" and f["chip"] != "ESP8266":
                parts = [(at, path.read_bytes()) for at, path in pieces]

                def read(at: int, count: int) -> bytes:
                    out = bytearray(b"\xff" * count)
                    for start, data in parts:
                        lo, hi = max(at, start), min(at + count, start + len(data))
                        if lo < hi:
                            out[lo - at:hi - at] = data[lo - start:hi - start]
                    return bytes(out)
                got = images.inside(read)
                if got["partitions"]:
                    f = {**f, **got}
                elif new:   # the app alone: the layout is the one that was there
                    was = self.before.pop(b["id"], {})
                    f = {**f, "partitions": was.get("partitions", []), "running": was.get("running", "")}
            if new:
                f = {**f, "firmware": item["firmware"], "project": f["project"] or item["project"], "version": item["version"], "blank": False}
            self.facts[b["id"]] = f

    def heard(self, b: dict, reading: dict | None) -> None:
        """Adds what a board said as it started to what is known of it."""
        with self.lock:
            f = self.facts.get(b["id"])
            if not f or not reading:
                return
            f["says"] = reading["says"]
            if reading["firmware"] and (not f["firmware"] or f["firmware"] in ("Arduino", reading["firmware"])):
                f["firmware"] = reading["firmware"]
                f["version"] = reading["version"] or f["version"]
            elif reading["version"] and not f["version"]:
                f["version"] = reading["version"]
            f["state"] = reading["state"]

    def back_up(self, job: Job, flow: flows.Flow, f: dict) -> None:
        self.shelf.room(f["flash"] or 16 * 1024 ** 2)
        to = self.shelf.work()
        try:
            got = flow.read(to)
            raw = to.read_bytes()
            if len(set(raw)) == 1:
                flow.step["says"] = "It was empty"
            kept = self.shelf.keep_backup(to, kind="esp" if known.FAMILY.get(f["chip"]) == "Espressif" else job.board["kind"], chip=f["chip"], mac=f["mac"], serial=f["serial"],
                                          board=job.board["name"], offset=got["offset"], firmware=self.runs(self.facts.get(job.board["id"])), flash=f["flash"],
                                          empty=len(set(raw)) == 1, encrypted=bool(f["encrypted"]))
            job.result["backup"] = kept["id"]
        finally:
            to.unlink(missing_ok=True)

    # Where each part goes --------------------------------------------------------------------------------

    @staticmethod
    def keeps(f: dict, item: dict) -> bool:
        """Whether the board's settings stay when a full image is written without erasing."""
        return bool(item["layout"]) and item["bare"] and item["layout"] == images.layout(f.get("partitions") or [])

    def pieces(self, f: dict, item: dict, o: dict) -> tuple[list[tuple[int, Path]], list[Path], list[str]]:
        """(what goes where, files made on the way, esptool's extra options)."""
        parts, made = self.shelf.paths(item), []
        args = ["--flash-size", "detect"] if item.get("resize") else []
        if item["kind"] != "esp" or f["chip"] == "ESP8266":
            return parts, made, []
        if not item["whole"]:
            run = next((p for p in f["partitions"] if p["name"] == f["running"]), None)
            if not run or item["size"] > run["size"]:
                raise Failed("This file is only the app, and this board has no place for it.", "Use the full image: its name often has factory or merged in it.")
            return [(run["offset"], parts[0][1])], made, args
        if o["erase"] or len(parts) != 1:
            return parts, made, args
        # A full image has nothing (FF) where a board keeps its settings, and writing that nothing erases them.
        # When the layouts are the same, those stretches are left out and the settings stay.
        at, path = parts[0]
        data = path.read_bytes()
        table = images.partitions(data, images.TABLE_AT - at)
        if not self.keeps(f, item):
            return parts, made, args
        cuts = sorted((p["offset"], p["offset"] + p["size"]) for p in table if p["type"] == 1 and p["sub"] in SETTINGS)
        out, begin = [], at
        for lo, hi in [*cuts, (at + len(data), at + len(data))]:
            lo, hi = max(lo, at), min(hi, at + len(data))
            if lo >= hi and lo != at + len(data) or data[lo - at:hi - at].strip(b"\xff"):
                continue
            piece = data[begin - at:lo - at]
            if piece.strip(b"\xff"):
                to = self.shelf.work()
                to.write_bytes(piece)
                made.append(to)
                out.append((begin, to))
            begin = hi
        return out, made, args

    def judge(self, job: Job, reading: dict, item: dict | None) -> None:
        """Whether what was written runs, from what the board said."""
        job.result["reading"] = {k: v for k, v in reading.items() if k != "text"}
        job.result["heard"] = reading.get("text", "")
        job.result["improv"] = reading.get("improv")
        self.heard(job.board, reading)
        step = job.steps[-1]
        if reading["state"] in ("loop", "blank", "power", "bootloader"):
            raise Failed(f"It was written and checked, but {reading['says'][:1].lower() + reading['says'][1:]}" if reading["says"][:1] in "TI" else f"It was written and checked, but it does not start: {reading['says']}",
                         "Tap RESET on the board: some boards need it once after they are written." if reading["state"] == "bootloader" else "",
                         "Install it again and choose Erase Everything First." if reading["state"] == "loop" else "", "Check that this is the build for this very board.")
        if reading["state"] == "crash":
            step["state"] = "warn"
            job.says = f"Written and checked. {reading['says']}"
        elif reading["state"] in ("silent", "noise"):
            step["state"] = "warn"
            job.says = "Written, and checked against the file. " + (reading["says"] if "restarted" in reading["says"] else "It said nothing as it started, which some firmware does.")
        elif item and not reading["firmware"] and "shows up" not in reading["says"]:
            job.says = f"{item.get('title') or 'What was on it'} is on it, and it starts."
        else:
            job.says = reading["says"]

    def finish(self, job: Job) -> None:
        f = self.facts.get(job.board["id"]) or {}
        item = job.about.get("item") or {}
        with self.lock:
            self.ended = ([job] + self.ended)[:20]
        self.watch.look(fresh=True)
        if job.kind == "identify" or job.result.get("done_before"):
            return
        self.shelf.record({"kind": job.kind, "result": job.state, "says": job.says, "board": job.board["name"], "chip": f.get("chip", "") or (item.get("chips") or [""])[0],
                           "mac": f.get("mac") or f.get("serial") or job.board["mac"], "what": item.get("title") or (f"Backup of {item['chip']}" if item.get("chip") else ""),
                           "version": item.get("version", ""), "sha256": item.get("sha256", ""), "seconds": round(job.ended - job.started), "batch": job.about.get("stack", ""),
                           "backup": job.result.get("backup", ""), "fixes": job.fixes, "heard": job.result.get("heard", "")[-3000:]}, "\n".join(job.said))

    def stop(self, path: str) -> None:
        job = self.jobs.get(path)
        if job and job.state == "running":
            job.cancel.set()

    # The terminal --------------------------------------------------------------------------------------------

    def listen(self, board_id: str, baud: int | None, bits: int, parity: str, stop: int, which: int = 0) -> Session:
        b = self.board(board_id)
        if not b["ports"]:
            raise Refused("This board has no serial port to listen to.")
        if self.session:
            self.session.close()
            self.session = None
        self.free(b)
        b["port"] = max(0, min(which, len(b["ports"]) - 1))

        def open_port(speed: int, bits: int, parity: str, stop: int) -> Port:
            now = next((x for x in usb.scan(*self.roots)[0] if x["path"] == b["path"]), None)
            if not now or not now["ports"] or now["identity"][0] != b["identity"][0]:
                raise PortError("The board is not plugged in.", gone=True)
            if self.watch.of(now["nodes"], now["ports"], fresh=True)["state"] != "free":
                raise PortError("Another program is using this port now.")
            return Port(now["ports"][min(b["port"], len(now["ports"]) - 1)], speed, bits, parity, stop)
        try:
            self.session = Session(open_port, b, baud, bits, parity, stop)
        except PortError as err:
            raise Refused(str(err)) from None
        return self.session

    def talking(self) -> Session:
        if not self.session or self.session.state == "closed":
            raise Refused("The Terminal is not listening to a board.")
        return self.session

    def hush(self) -> None:
        if self.session:
            self.session.close()
            self.session = None

    def decode(self, reading: dict) -> dict | None:
        """The functions in a crash, when the ELF file of that very build is in the library."""
        if not reading["trace"]:
            return None
        for item in self.shelf.firmware():
            if item["kind"] == "elf" and reading["elf"] and item["sha256"].startswith(reading["elf"]):
                path = self.shelf.paths(item)[0][1]
                return {"file": item["title"], "frames": elf.where(path, reading["trace"])}
        return {"file": "", "frames": []}

    def wifi(self, op: str, ssid: str = "", password: str = "") -> dict:
        """Improv: ask the firmware who it is, what networks it hears, or have it join one. The password is passed on and kept nowhere."""
        s = self.talking()
        if op == "info":
            got = s.improv(improv.call(improv.CURRENT) + improv.call(improv.INFO), 2.0, lambda k, d: k == improv.RESULT)
            info = next((improv.strings(d)[1] for k, d in got if k == improv.RESULT and d[:1] == bytes([improv.INFO])), None)
            state = next((improv.STATES.get(d[0], "") for k, d in got if k == improv.STATE and d), "")
            return {"speaks": bool(info or state), "state": state, "info": info or []}
        if op == "scan":
            got = s.improv(improv.call(improv.SCAN), 12.0, lambda k, d: k == improv.ERROR and d[:1] != b"\0" or k == improv.RESULT and improv.strings(d) == (improv.SCAN, []))
            seen: dict[str, dict] = {}
            for k, d in got:
                row = improv.strings(d)[1] if k == improv.RESULT and d[:1] == bytes([improv.SCAN]) else []
                if len(row) >= 3 and row[0]:
                    signal = int(row[1]) if row[1].lstrip("-").isdecimal() else -100
                    if row[0] not in seen or signal > seen[row[0]]["signal"]:
                        seen[row[0]] = {"ssid": row[0][:32], "signal": signal, "locked": row[2].upper() == "YES"}
            return {"networks": sorted(seen.values(), key=lambda n: -n["signal"])[:40]}
        self.spare("install", s.board)   # its Wi-Fi is part of what it is
        try:
            data = improv.join(ssid, password)
        except ValueError as err:
            raise Refused(str(err), 400) from None
        got = s.improv(data, 40.0, lambda k, d: k == improv.ERROR and d[:1] != b"\0" or k == improv.RESULT)
        for k, d in got:
            if k == improv.RESULT:
                urls = [u for u in improv.strings(d)[1] if u.startswith("http")]
                return {"ok": True, "address": urls[0][:200] if urls else ""}
            if k == improv.ERROR and d[:1] != b"\0":
                raise Refused(improv.ERRORS.get(d[0], "The board could not do that."))
        raise Refused("The board did not say whether it joined. Look at what it says in the Terminal.")


class Stack:
    """The same firmware on one board after another. A board is only touched when it was plugged in after this
    began, or when a person says so: what was there before may be somebody else's."""

    def __init__(self, bench: Bench, item: dict, options: dict, first: str, by_hand: bool) -> None:
        self.bench, self.item, self.options, self.by_hand = bench, item, {**options, "ask": options.get("ask", "")}, by_hand
        self.id, self.started, self.on = f"{time.time():.0f}", time.time(), True
        self.done: dict[str, int] = {"passed": 0, "failed": 0}
        self.macs: set[str] = set()
        self.slots: dict[str, dict] = {}     # path: {state, job, gone}
        self.path = ""                       # by hand: the adapter the boards are tried on
        boards = bench.boards()
        chosen = next((b for b in boards if b["id"] == first), None)
        if by_hand and not chosen:
            raise Refused("Choose the adapter the boards go on.")
        self.leave_be = {(b["path"], *map(str, b["identity"])) for b in boards if b is not chosen}
        if chosen:
            bench.spare("install", chosen)
            bench.free(chosen)
            if by_hand:
                self.path = chosen["path"]
                self.leave_be |= {(chosen["path"], *map(str, chosen["identity"]))}
            self.take(chosen)
        self.quit = threading.Event()
        threading.Thread(target=self.watch, name="stack", daemon=True).start()

    def has(self, f: dict) -> bool:
        return bool(f.get("mac")) and f["mac"] in self.macs

    def take(self, b: dict) -> None:
        try:
            job = self.bench.begin("install", b["id"], self.item["id"], self.options, stack=self.id)
        except (Refused, ShelfError) as err:
            self.slots[b["path"]] = {"state": "failed", "says": str(err), "job": None, "gone": 0.0, "name": b["name"]}
            self.done["failed"] += 1
            return
        self.slots[b["path"]] = {"state": "running", "says": "", "job": job, "gone": 0.0, "name": b["name"]}

    def next(self) -> None:
        """By hand: the board on the adapter was changed for the next one."""
        slot = self.slots.get(self.path)
        if slot and slot["state"] == "running":
            raise Refused("Wait until this board is done.")
        b = next((b for b in self.bench.boards() if b["path"] == self.path), None)
        if not b:
            raise Refused("The adapter is not plugged in any more.")
        with self.bench.lock:
            self.bench.facts.pop(b["id"], None)   # another board now, behind the same adapter
        self.take(self.bench.board(b["id"]))

    def watch(self) -> None:
        while not self.quit.wait(0.4 * self.bench.patience):
            try:
                self.look()
            except Exception:  # noqa: BLE001  one bad look must not end the stack
                log.exception("stack")

    def look(self) -> None:
        now, boards = time.monotonic(), self.bench.boards()
        here = {b["path"]: b for b in boards}
        for path, slot in list(self.slots.items()):
            job = slot["job"]
            if slot["state"] == "running" and job and job.done.is_set():
                again = job.result.get("done_before")
                slot.update(state="passed" if job.state == "passed" else "failed", says=job.says, ended=time.time(), again=bool(again))
                if not again:
                    self.done[slot["state"]] += 1
                f = self.bench.facts.get(job.board["id"]) or {}
                slot["mac"] = f.get("mac", "")
                if slot["state"] == "passed" and f.get("mac"):
                    self.macs.add(f["mac"])
            if self.by_hand or slot["state"] == "running":
                continue
            # A board that restarts leaves USB for a moment. The socket is free once it has stayed empty.
            if path in here:
                slot["gone"] = 0.0
            else:
                slot["gone"] = slot["gone"] or now
                if now - slot["gone"] > 2.0 * self.bench.patience:
                    del self.slots[path]
        if self.by_hand or not self.on:
            return
        self.leave_be = {k for k in self.leave_be if k[0] in here and (k[0], *map(str, here[k[0]]["identity"])) == k or k[0] not in here}
        running = sum(s["state"] == "running" for s in self.slots.values())
        for b in boards:
            me = (b["path"], *map(str, b["identity"]))
            if b["built_in"]:   # never part of a stack, whatever is plugged in when
                continue
            if b["path"] in self.slots or me in self.leave_be or running >= AT_ONCE or (b["path"], b["identity"][0], b["serial"]) in self.bench.others:
                continue
            if b["use"]["state"] != "free" or not self.bench.fits(b, self.item)["ok"]:
                continue
            if time.time() - b["since"] < self.bench.patience:   # let its port settle
                continue
            running += 1
            self.take(b)

    def stop(self) -> None:
        """No more boards. One that is being written is finished."""
        self.on = False
        if not any(s["state"] == "running" for s in self.slots.values()):
            self.quit.set()

    def view(self) -> dict:
        slots = [{"path": p, "state": s["state"], "says": s["says"], "name": s["name"], "mac": s.get("mac", ""), "again": s.get("again", False),
                  "job": s["job"].view() if s["job"] else None} for p, s in sorted(self.slots.items())]
        return {"id": self.id, "on": self.on, "firmware": self.item["title"], "chips": self.item["chips"], "by_hand": self.by_hand, "started": self.started,
                "passed": self.done["passed"], "failed": self.done["failed"], "slots": slots, "erase": self.options["erase"]}
