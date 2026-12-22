"""Runs the sources, keeps the log and counts the faults.

- Sources that block (serial, sockets, CAN, I2C, SPI, 1-Wire, MQTT) each have
  a thread; Modbus polls are tasks on one asyncio loop of their own (the bus
  loop), where the shared pymodbus clients live.
- Items go through a queue to one writer thread, so a slow SD card never
  holds up a reader. Frames that are not faults are logged at most
  BUS_MAX_PER_SECOND a second per source (default 200); faults are always
  logged.
- The fault book counts each fault per source. It is rebuilt from the log
  when the tool starts, without the faults that were cleared.
- The traffic meter and the latest values (readout.py) are kept in memory for
  the device's screen, which asks once a second.
- Identify, the Modbus search and a preview need a port to themselves. borrow()
  pauses the sources that hold it and gives back a loan to restore them with.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import queue
import re
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path

from benchkit import regmap
from benchkit.store import Log, iso

from . import config, faulthelp, plain, words
from .decoders import STREAM, custom, stream_ids
from .identify import Identify
from .preview import Preview
from .readout import Meter, Values
from .scan import Scan
from .sources import CLASSES
from .sources.modbus import ModbusBus, bus_key, make_client

MAX_SOURCES = 32
ALERT_FOR = 600.0     # seconds a fault stays an alert after it was last seen
RECENT_TIMES = 100    # occurrences kept for each fault, with the frame each was in


def env_number(name: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError:
        return default
    return value if lo <= value <= hi else default


def fault_key(text: str) -> str:
    """The part of a fault's text that stays the same from one occurrence to the next."""
    text = re.sub(r"\b(says|give) [0-9A-Fa-f]+\b", r"\1 ..", text)
    return re.sub(r"\[[^\]]*\]", "[..]", text)[:200]


class FaultBook:
    """Each fault once per source, with how often and when. Clearing one is remembered across restarts."""

    def __init__(self, path: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.rows: dict[tuple[str, str], dict] = {}
        self.per_source: dict[str, int] = {}
        self.path = path
        self.cleared: dict[str, float] = {}
        if path is not None:
            try:
                data = json.loads(path.read_text())
                self.cleared = {str(k)[:300]: float(v) for k, v in list(data.items())[:1000]}
            except (OSError, ValueError, AttributeError, TypeError):
                pass

    def _was_cleared(self, key: tuple[str, str], ts: float) -> bool:
        return ts <= max(self.cleared.get("", 0.0), self.cleared.get("\n".join(key), 0.0))

    def add(self, source: str, faults: list[str], ts: float, summary: str, event_id: int | None = None,
            simulated: bool = False) -> None:
        with self.lock:
            for text in faults:
                key = (source, fault_key(text))
                if self._was_cleared(key, ts):
                    continue
                row = self.rows.get(key)
                if row is None:
                    if len(self.rows) >= 2000:
                        continue
                    row = self.rows[key] = {"source": source, "fault": key[1], "count": 0, "first": ts,
                                            "simulated": simulated, "_times": deque(maxlen=RECENT_TIMES),
                                            "_minutes": {}, "_quarters": {}}
                row.update(count=row["count"] + 1, last=ts, text=text, example=summary[:200])
                row["_times"].append((ts, event_id or 0))
                for name, size, keep in (("_minutes", 60, 60), ("_quarters", 900, 96)):
                    slots, slot = row[name], int(ts // size)
                    slots[slot] = slots.get(slot, 0) + 1
                    if len(slots) > keep + 10:
                        for old in [k for k in slots if k <= slot - keep]:
                            del slots[old]
                if event_id:
                    row["event"] = event_id
                self.per_source[source] = self.per_source.get(source, 0) + 1

    def clear(self, source: str = "", fault: str = "") -> int:
        """Forget every fault, or one. Returns how many went."""
        with self.lock:
            if not source:
                n = len(self.rows)
                self.rows.clear()
                self.per_source.clear()
                self.cleared = {"": time.time()}
            else:
                row = self.rows.pop((source, fault), None)
                n = 1 if row else 0
                if row:
                    self.per_source[source] = max(0, self.per_source.get(source, 0) - row["count"])
                    if not self.per_source[source]:
                        del self.per_source[source]
                    self.cleared["\n".join((source, fault))] = time.time()
            if self.path is not None and n:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(dict(list(self.cleared.items())[-1000:])))
                os.replace(tmp, self.path)
            return n

    def list(self) -> list[dict]:
        with self.lock:
            return sorted(({k: v for k, v in r.items() if k[0] != "_"} for r in self.rows.values()),
                          key=lambda r: -r["last"])

    def one(self, source: str, fault: str) -> dict | None:
        """A fault with when it happened: the latest times, a count for each minute and for each quarter of an hour."""
        with self.lock:
            row = self.rows.get((source, fault))
            if row is None:
                return None
            out = {k: v for k, v in row.items() if k[0] != "_"}
            out["times"] = [{"ts": t, "event": e} for t, e in reversed(row["_times"])]
            out["minutes"] = sorted((k * 60, n) for k, n in row["_minutes"].items())
            out["quarters"] = sorted((k * 900, n) for k, n in row["_quarters"].items())
            return out

    def recent(self, since: float) -> list[dict]:
        with self.lock:
            return sorted(({k: v for k, v in r.items() if k[0] != "_"} for r in self.rows.values() if r["last"] >= since),
                          key=lambda r: -r["last"])

    def counts(self) -> dict[str, int]:
        with self.lock:
            return dict(self.per_source)


class Passwords:
    """What sources sign in with, in a file only this tool can read. No page gets one back."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, sid: str) -> str:
        return str(self._load().get(sid, ""))

    def set(self, sid: str, password: str | None) -> None:
        with self.lock:
            data = self._load()
            if password:
                data[sid] = password
            elif data.pop(sid, None) is None:
                return
            tmp = self.path.with_suffix(".tmp")
            tmp.unlink(missing_ok=True)
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
                fh.write(json.dumps(data))
            os.replace(tmp, self.path)


class Busy(RuntimeError):
    """The port is in use by sources that would have to pause."""

    def __init__(self, names: list[str]) -> None:
        self.names = names
        super().__init__(f"{words.and_list(names)} {'uses' if len(names) == 1 else 'use'} this port.")


class Loan:
    """Sources paused so something else can have their port. restore() starts them again, once."""

    def __init__(self, manager, ids: list[str]) -> None:
        self.manager, self.ids = manager, ids
        self.lock = threading.Lock()

    def restore(self) -> None:
        with self.lock:
            ids, self.ids = self.ids, []
        for sid in ids:
            self.manager.wake(sid)


class Manager:
    def __init__(self, state_dir: Path, *, openers: dict | None = None, root: Path = Path("/"),
                 modbus_factory=make_client, link=None) -> None:
        self.state_dir = state_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        for sub in ("maps", "frames", "captures"):
            (state_dir / sub).mkdir(exist_ok=True)
        self.root = root
        self.openers = openers or {}
        self.modbus_factory = modbus_factory
        self.keep_days = env_number("BUS_KEEP_DAYS", 14, 1, 365)
        self.max_rate = env_number("BUS_MAX_PER_SECOND", 200, 1, 100000)
        self.db_path = state_dir / "bus.db"
        # benchkit's log runs WAL with synchronous=NORMAL, so a commit does not wait for the SD card.
        self.log = Log(self.db_path, keep_days=self.keep_days)
        self.store = config.Store(state_dir / "sources.json")
        self.faults = FaultBook(state_dir / "faults-cleared.json")
        self.passwords = Passwords(state_dir / "passwords.json")
        self.canlink = link  # canlink.Link where this tool may switch CAN interfaces on, else None
        self.meter, self.values = Meter(), Values()
        self.lent: set[str] = set()
        self.sources: dict[str, object] = {}
        self.configs: list[dict] = []
        self.problems: list[str] = []
        self.maps: dict = {}
        self.frames: dict = {}
        self.library_problems: list[str] = []
        self.buses: dict[tuple, ModbusBus] = {}
        self.queue: queue.Queue = queue.Queue(maxsize=50000)
        self.rate: dict[str, list] = {}
        self.rate_lock = threading.Lock()
        self.dropped_queue = 0
        self.loop: asyncio.AbstractEventLoop | None = None
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self.lock = threading.RLock()
        self.identify, self.scan, self.preview = Identify(self), Scan(self), Preview(self)
        self.reload_library()

    # Library ------------------------------------------------------------------

    def reload_library(self) -> None:
        maps, map_problems = regmap.load_all(self.state_dir / "maps")
        frames, frame_problems = custom.load_all(self.state_dir / "frames")
        self.maps, self.frames = maps, frames
        self.library_problems = map_problems + frame_problems

    def check_ctx(self) -> dict:
        return {"maps": self.maps, "stream_decoders": stream_ids(self.frames)}

    # Lifecycle ----------------------------------------------------------------

    def start(self) -> None:
        self._stop.clear()
        self.loop = asyncio.new_event_loop()
        t = threading.Thread(target=self.loop.run_forever, name="bus-loop", daemon=True)
        t.start()
        w = threading.Thread(target=self._writer, name="log-writer", daemon=True)
        w.start()
        self._threads = [t, w]
        self._rebuild_faults()
        raw, self.problems = self.store.load()
        for item in raw:
            try:
                cfg = config.check(item, self.check_ctx())
            except config.ConfigError as err:
                self.problems.append(f"source {str(item.get('id', ''))[:40]}: {err}; it was not started")
                cfg = None
            if cfg:
                self.configs.append(cfg)
        for cfg in self.configs:
            if cfg["enabled"]:
                self._start_source(cfg)

    def stop(self) -> None:
        self.preview.stop()
        self.identify.stop()
        if self.loop:
            self.scan.stop()
        for src in list(self.sources.values()):
            src.stop(2.0)
        self.sources.clear()
        if self.loop:
            for bus in list(self.buses.values()):
                fut = asyncio.run_coroutine_threadsafe(bus.close(), self.loop)
                try:
                    fut.result(2)
                except Exception:  # noqa: BLE001
                    pass
            self.buses.clear()
            self.loop.call_soon_threadsafe(self.loop.stop)
        self._stop.set()
        for t in self._threads:
            t.join(3)
        self._flush()
        self.log.close()

    # Sources ------------------------------------------------------------------

    def _start_source(self, cfg: dict) -> None:
        src = CLASSES[cfg["type"]](cfg, self)
        self.sources[cfg["id"]] = src
        src.start()

    def _stop_source(self, sid: str) -> None:
        src = self.sources.pop(sid, None)
        if src:
            src.stop()

    def save(self, raw: dict) -> dict:
        with self.lock:
            cfg = config.check(raw, self.check_ctx())
            password = raw.get("password")
            others = [c for c in self.configs if c["id"] != cfg["id"]]
            if len(others) >= MAX_SOURCES:
                raise config.ConfigError({"source": f"at most {MAX_SOURCES} sources"})
            clash = config.conflicts(others, cfg)
            if clash:
                raise config.ConfigError({"port" if cfg["type"] in ("serial", "modbus-sniff", "modbus-rtu")
                                          else "source": clash})
            was = self.config_of(cfg["id"])
            self._stop_source(cfg["id"])
            # In its old place, so a source that was changed does not jump to the end of the list.
            self.configs = [cfg if c["id"] == cfg["id"] else c for c in self.configs] if was else others + [cfg]
            self.store.save(self.configs)
            if cfg["type"] == "mqtt" and isinstance(password, str) and len(password) <= 200:
                self.passwords.set(cfg["id"], password)
            if was and any(was.get(k) != cfg.get(k) for k in ("type", "decoder", "map", "unit", "unit_maps")):
                self.values.forget(cfg["id"])  # the old names would stay beside the new ones
            if cfg["enabled"] and cfg["id"] not in self.lent:
                self._start_source(cfg)
            return cfg

    def remove(self, sid: str) -> bool:
        with self.lock:
            if not any(c["id"] == sid for c in self.configs):
                return False
            self._stop_source(sid)
            self.configs = [c for c in self.configs if c["id"] != sid]
            self.store.save(self.configs)
            self.meter.forget(sid)
            self.values.forget(sid)
            return True

    def set_enabled(self, sid: str, on: bool) -> dict:
        cfg = next((c for c in self.configs if c["id"] == sid), None)
        if cfg is None:
            raise KeyError(sid)
        return self.save({**cfg, "enabled": on})

    def config_of(self, sid: str) -> dict | None:
        return next((c for c in self.configs if c["id"] == sid), None)

    def password(self, sid: str) -> str:
        return self.passwords.get(sid)

    # Lending a port ------------------------------------------------------------

    def borrow(self, cfg: dict, pause: bool, share: bool = False) -> Loan:
        """The port or bus a config needs, for something that is not a saved source. Raises Busy when sources
        hold it and pause is off. share: a Modbus poll may join others at the same settings."""
        with self.lock:
            def device_of(c: dict) -> str:
                # Many network devices take one connection, so an address counts as a port here.
                return c.get("interface") or config.device_of(c) or (f"{c['host']}:{c['tcp_port']}" if c.get("host") else "")

            device = device_of(cfg)

            def holds(c: dict) -> bool:
                if c["id"] == cfg.get("id"):
                    return True  # trying out a change to a source: the source itself steps aside
                if not device or device_of(c) != device:
                    return False
                return not share or bool(config.conflicts([c], {**cfg, "enabled": True}))

            held = [c for c in self.configs if c["enabled"] and c["id"] in self.sources and holds(c)]
            if held and not pause:
                raise Busy([c["name"] for c in held])
            for c in held:
                self.lent.add(c["id"])
                self._stop_source(c["id"])
            return Loan(self, [c["id"] for c in held])

    def wake(self, sid: str) -> None:
        """Start a source that lent its port, if it is still there and still wanted."""
        with self.lock:
            self.lent.discard(sid)
            cfg = self.config_of(sid)
            if cfg and cfg["enabled"] and sid not in self.sources and not self._stop.is_set():
                self._start_source(cfg)

    # Modbus buses (called on the bus loop) -----------------------------------

    def modbus_bus(self, cfg: dict) -> ModbusBus:
        key = bus_key(cfg)
        bus = self.buses.get(key)
        if bus is None:
            bus = self.buses[key] = ModbusBus(key, cfg, self.modbus_factory)
        bus.users += 1
        return bus

    async def release_bus(self, bus: ModbusBus) -> None:
        bus.users -= 1
        if bus.users <= 0:
            self.buses.pop(bus.key, None)
            await bus.close()

    def on_loop(self, coro, timeout: float = 30.0):
        """Run a coroutine on the bus loop from another thread and wait for its result."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    # Recording ----------------------------------------------------------------

    def record(self, source: str, item: dict, kind: str | None = None, limit: bool = True) -> None:
        ts = time.time()
        item = {"time": iso(ts), "source": source, **item}
        if kind is None:
            kind = "fault" if item.get("faults") or not item.get("ok", True) else "frame"
        src = self.sources.get(source)
        if src is not None and kind in ("frame", "fault"):
            src.counts["items"] += 1
            if kind == "fault":
                src.counts["faults"] += 1
        if kind in ("frame", "fault"):
            if not source.startswith("replay-"):  # a recording played back is not traffic
                self.meter.add(source, not item.get("ok", True), kind == "fault", ts)
            self.values.add(source, item, ts)
        if limit and kind == "frame" and not self._allowed(source, ts):
            if src is not None:
                src.counts["not_logged"] += 1
            return
        try:
            self.queue.put_nowait((ts, source, kind, item))
        except queue.Full:
            self.dropped_queue += 1

    def _allowed(self, source: str, ts: float) -> bool:
        second = int(ts)
        with self.rate_lock:
            slot = self.rate.setdefault(source, [second, 0])
            if slot[0] != second:
                slot[0], slot[1] = second, 0
            slot[1] += 1
            return slot[1] <= self.max_rate

    def _writer(self) -> None:
        while not self._stop.is_set():
            self._flush(0.1)

    def _flush(self, wait: float = 0.0) -> None:
        try:
            first = self.queue.get(timeout=wait) if wait else self.queue.get_nowait()
        except queue.Empty:
            return
        batch = [first]
        while len(batch) < 2000:
            try:
                batch.append(self.queue.get_nowait())
            except queue.Empty:
                break
        for ts, source, kind, item in batch:
            try:
                event_id = self.log.add_event(source, kind, item, ts)
            except sqlite3.Error:
                continue
            if kind == "fault":
                faults = item.get("faults") or [item.get("summary", "damaged frame")]
                self.faults.add(source, faults, ts, item.get("summary", ""), event_id, bool(item.get("simulated")))

    def drain(self) -> None:
        """Write everything queued now (tests and shutdown)."""
        while not self.queue.empty():
            self._flush()

    def _rebuild_faults(self) -> None:
        since = time.time() - self.keep_days * 86400
        for row in self.read_events(since, None, kind="fault", limit=50000):
            data = row["data"]
            faults = data.get("faults") or [data.get("summary", "damaged frame")]
            self.faults.add(row["source"], faults, row["ts"], data.get("summary", ""), row["id"],
                            bool(data.get("simulated")))

    # Reading the log ----------------------------------------------------------

    def read_events(self, since: float, until: float | None, source: str = "", kind: str = "",
                    limit: int = 200000):
        """Events in a time range, oldest first, from a read-only connection of its own.

        An export is read a row at a time by whichever worker thread is free, one after another and never two at
        once, so the connection must not be tied to the thread that opened it: the download would break off."""
        try:
            db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=10, check_same_thread=False)
        except sqlite3.Error:
            return
        try:
            sql, args = "SELECT id, ts, source, kind, data FROM events WHERE ts >= ?", [since]
            if until:
                sql += " AND ts <= ?"
                args.append(until)
            if source:
                sql += " AND source = ?"
                args.append(source)
            if kind:
                sql += " AND kind = ?"
                args.append(kind)
            sql += " ORDER BY id LIMIT ?"
            args.append(limit)
            for eid, ts, src, k, data in db.execute(sql, args):
                try:
                    parsed = json.loads(data)
                except ValueError:
                    parsed = {}
                yield {"id": eid, "ts": ts, "source": src, "kind": k, "data": parsed}
        finally:
            db.close()

    def query(self, where: str, args: list, order: str, limit: int) -> list[dict]:
        """Rows of the log on a read-only connection of its own, so a long look back never holds up the writer."""
        try:
            db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=5)
        except sqlite3.Error:
            return []
        try:
            rows = db.execute(f"SELECT id, ts, source, kind, data FROM events WHERE {where} ORDER BY {order} LIMIT ?",
                              [*args, limit]).fetchall()
        except sqlite3.Error:
            return []
        finally:
            db.close()
        out = []
        for eid, ts, src, kind, data in rows:
            try:
                out.append({"id": eid, "ts": ts, "source": src, "kind": kind, "data": json.loads(data)})
            except ValueError:
                continue
        return out

    def name_of(self, sid: str) -> str:
        cfg = self.config_of(sid)
        if cfg:
            return cfg["name"]
        return f"Recording {sid[7:]}" if sid.startswith("replay-") else sid

    def line(self, row: dict) -> dict:
        """One row of the live list: what happened in words, and enough to colour and open it."""
        data = row["data"]
        fields = data.get("fields") or {}
        return {"id": row["id"], "ts": round(row["ts"], 3), "source": row["source"], "name": self.name_of(row["source"]),
                "kind": row["kind"], "words": words.line(data, row["kind"], self.config_of(row["source"]), self.maps),
                "damaged": row["kind"] == "fault" and not data.get("ok", True),
                "question": fields.get("role") in ("request", "command") and not fields.get("write"),
                "simulated": bool(data.get("simulated")), "size": len(data.get("bytes", "").split())}

    def page(self, *, since: int = 0, before: int = 0, source: str = "", kinds: tuple = (), q: str = "",
             questions: bool = True, limit: int = 100) -> dict:
        """The live list, newest first. A text filter reads the words, so it looks through a bounded number of rows:
        at says how far back it got, and more whether there can be older ones."""
        where, args = ["id > ?"], [since]
        if source:
            where.append("source = ?")
            args.append(source)
        if kinds:
            where.append(f"kind IN ({','.join('?' * len(kinds))})")
            args += kinds
        need, out, at = [w for w in q.lower().split() if w], [], before
        end = time.monotonic() + 0.5
        for _ in range(12):
            rows = self.query(" AND ".join(where + (["id < ?"] if at else [])), args + ([at] if at else []), "id DESC",
                              max(limit, 400) if need or not questions else limit)
            for row in rows:
                at = row["id"]
                item = self.line(row)
                if not questions and item["question"]:
                    continue
                if need:
                    text = f"{item['words']} {item['name']} {row['data'].get('bytes', '')}".lower()
                    if not all(w in text for w in need):
                        continue
                out.append(item)
                if len(out) >= limit:
                    return {"items": out, "at": at, "more": True}
            if len(rows) < limit or time.monotonic() > end:
                return {"items": out, "at": at, "more": len(rows) >= limit}
        return {"items": out, "at": at, "more": True}

    def around(self, event_id: int, before: int = 6, after: int = 4) -> list[dict]:
        """The frames next to one, on the same source, newest first."""
        here = self.query("id = ?", [event_id], "id", 1)
        if not here:
            return []
        row = here[0]
        # By time, which the log has an index for together with the source.
        old = self.query("source = ? AND ts <= ? AND id < ?", [row["source"], row["ts"], event_id], "ts DESC, id DESC", before)
        new = self.query("source = ? AND ts >= ? AND id > ?", [row["source"], row["ts"], event_id], "ts, id", after)
        return [self.line(r) for r in [*reversed(new), row, *old]]

    # Status -------------------------------------------------------------------

    def with_link(self, cfg: dict, says: dict) -> dict:
        """A verdict that offers to switch a CAN interface on, where this tool may not."""
        if says.get("action") == "bitrate" and self.canlink is None:
            return {**says, "action": "", "text": "This tool was not given the right to switch it on. Install it again on "
                    "this device to get that, or switch the interface on by hand."}
        return says

    def overview(self) -> dict:
        """Every source as the screen shows it: a verdict in words, and its traffic."""
        now, rows = time.time(), []
        for row in self.status()["sources"]:
            cfg = self.config_of(row["id"])
            if cfg is None:
                continue
            traffic = self.meter.read(row["id"], now)
            says = plain.verdict(cfg, row, traffic, now)
            if row["id"] in self.lent:
                says = {"tone": "", "title": "Lent out", "text": "Its port is in use by a search or a preview. It goes on "
                        "by itself.", "action": ""}
            rows.append({"id": row["id"], "name": row["name"], "type": row["type"], "state": row["state"],
                         "enabled": cfg["enabled"], "verdict": self.with_link(cfg, says), "traffic": traffic,
                         "counts": row["counts"], "last": row.get("last_item", 0), "since": row.get("since", 0),
                         "faults": row["fault_total"], "simulated": cfg["type"] == "demo", "can_send": row["can_send"]})
        return {"sources": rows, "traffic": self.meter.read(None, now)}

    def summary(self) -> dict:
        """The tool's tile on the launcher and its alerts, from memory. Simulated faults are nobody's problem."""
        now, alerts = time.time(), []
        rows = self.overview()["sources"]
        live = [r for r in rows if r["enabled"]]
        for r in live:
            if r["state"] == "error":
                alerts.append({"id": f"source-{r['id']}", "title": f"{r['name']}: {r['verdict']['title']}"[:100],
                               "text": r["verdict"]["text"][:200], "tone": "bad"})
        faults = [f for f in self.faults.recent(now - ALERT_FOR) if not f["simulated"] and self.config_of(f["source"])]
        for f in faults[:8]:
            says = faulthelp.explain(f["text"])
            mark = hashlib.sha256(f"{f['source']}\0{f['fault']}".encode()).hexdigest()[:12]
            alerts.append({"id": f"fault-{mark}", "title": says["title"][:100],
                           "text": f"{self.name_of(f['source'])}, {f['count']} time{'' if f['count'] == 1 else 's'}", "tone": "warn"})
        if not rows:
            return {"text": "Nothing set up yet", "tone": "ok", "badge": "", "alerts": []}
        down = sum(r["state"] == "error" for r in live)
        text = f"{len(live)} source{'' if len(live) == 1 else 's'}" if live else "Paused"
        if live and all(r["simulated"] for r in live):
            text = "Demo meters"
        if down:
            text += f", {down} not working"
        elif faults:
            text += f", {len(faults)} fault{'' if len(faults) == 1 else 's'}"
        tone = "bad" if down else "warn" if faults else "ok"
        return {"text": text, "tone": tone, "badge": str(down + len(faults)) if down or faults else "", "alerts": alerts[:10]}

    def status(self) -> dict:
        names = {c["id"]: c for c in self.configs}
        out = []
        counts = self.faults.counts()
        for cfg in self.configs:
            src = self.sources.get(cfg["id"])
            row = src.status() if src else {"id": cfg["id"], "name": cfg["name"], "type": cfg["type"],
                                            "state": "stopped", "error": "", "counts": {}, "can_send": False,
                                            "extra": {}}
            row["fault_total"] = counts.get(cfg["id"], 0)
            row["enabled"] = cfg["enabled"]
            out.append(row)
        others = {k: v for k, v in counts.items() if k not in names}
        return {"sources": out, "other_faults": others, "problems": self.problems + self.library_problems,
                "not_logged_queue": self.dropped_queue}

    def decoders(self) -> dict:
        return {"stream": stream_ids(self.frames), "builtin_stream": STREAM}
