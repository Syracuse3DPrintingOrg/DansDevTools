"""Charts, totals and records from the logged samples, quick enough for a month on a Pi.

The log keeps every sample for 30 days: over a million rows for a series read
every two seconds. Charts of a long range read a second file instead,
power-minutes.db, which holds each minute's lowest, highest and average. It is
made from the log, a little at a time, and can be deleted: it is made again.

Reads go through a connection of this module's own (the log is in WAL mode),
so a long chart never makes the poller wait.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from pathlib import Path

from benchkit.store import Log, iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS minutes (series TEXT NOT NULL, t INTEGER NOT NULL, lo REAL NOT NULL, hi REAL NOT NULL,
    total REAL NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (series, t)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS marks (series TEXT PRIMARY KEY, upto INTEGER NOT NULL);
"""
# A poll is logged with the time it began, so a slow one can arrive late: a minute is added up after this long.
SETTLE = 90
NICE = (2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400)
RAW_SPAN = 2 * 3600     # a range up to this long is drawn from the samples themselves


class PowerLog(Log):
    """The bench log, which can also forget a series (the demo readings, when they are removed)."""

    def forget(self, prefix: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM samples WHERE series >= ? AND series < ?", (prefix + ".", prefix + "/"))
            self._db.execute("DELETE FROM events WHERE source = ? OR (source >= ? AND source < ?)",
                             (prefix, prefix + ".", prefix + "/"))


def integrate(points: list[list[float]], max_gap: float = 300.0) -> dict:
    """Watt-hours under a power series by the trapezoid rule.

    A gap longer than max_gap, or three times the usual spacing for a slowly
    polled channel, is a time the channel was not read: it is not bridged.
    """
    wh, covered = 0.0, 0.0
    steps = sorted(b[0] - a[0] for a, b in zip(points, points[1:]))
    if steps:
        max_gap = max(max_gap, 3 * steps[len(steps) // 2])
    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        dt = t1 - t0
        if 0 < dt <= max_gap:
            wh += (p0 + p1) / 2 * dt / 3600
            covered += dt
    return {"wh": round(wh, 4), "covered_seconds": round(covered, 1),
            "average_w": round(wh * 3600 / covered, 3) if covered else None, "samples": len(points)}


def usual_step(times: list[float]) -> float:
    steps = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
    return steps[len(steps) // 2] if steps else 1.0


def gaps(times: list[float]) -> list[int]:
    """The steps that are a stretch nobody read, by index. A step is judged against the ones around it, so a channel
    that was read every minute and is now read every second has none."""
    steps = [b - a for a, b in zip(times, times[1:])]
    out = []
    for i, step in enumerate(steps):
        if step <= 10:
            continue
        near = sorted(steps[max(0, i - 4):i] + steps[i + 1:i + 5])
        if not near or step > 3.5 * near[len(near) // 2]:
            out.append(i)
    return out


def bucketed(rows: list[tuple], width: float) -> list[tuple]:
    """[(t, average, lowest, highest)] in steps of width, on whole multiples of it so a sliding chart does not shimmer."""
    out: list[list] = []
    for t, v in rows:
        k = int(t // width)
        if out and out[-1][0] == k:
            b = out[-1]
            b[1] += v
            b[2] += 1
            b[3] = min(b[3], v)
            b[4] = max(b[4], v)
        else:
            out.append([k, v, 1, v, v])
    return [((k + 0.5) * width, total / n, lo, hi) for k, total, n, lo, hi in out]


class History:
    def __init__(self, log_path: Path, keep_days: float = 30) -> None:
        self.keep = keep_days * 86400
        self._lock = threading.Lock()
        path = log_path.with_name("power-minutes.db")
        try:
            self._db = self._open(path, log_path)
        except sqlite3.DatabaseError:       # damaged, by a power cut for one: it is only a summary, so make it again
            for suffix in ("", "-wal", "-shm"):
                path.with_name(path.name + suffix).unlink(missing_ok=True)
            self._db = self._open(path, log_path)
        self._pruned = 0.0

    @staticmethod
    def _open(path: Path, log_path: Path) -> sqlite3.Connection:
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=5, uri=True)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(SCHEMA)
            db.execute("ATTACH DATABASE ? AS raw", (f"file:{log_path.resolve()}?mode=ro",))
        except sqlite3.DatabaseError:
            db.close()
            raise
        return db

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # Adding up the minutes -----------------------------------------------------------

    def series(self) -> list[str]:
        """Every series in the log. Steps from name to name in the index instead of reading every row."""
        with self._lock:
            return [r[0] for r in self._db.execute(
                "WITH RECURSIVE s(name) AS (SELECT MIN(series) FROM raw.samples UNION ALL "
                "SELECT (SELECT MIN(series) FROM raw.samples WHERE series > s.name) FROM s WHERE s.name IS NOT NULL) "
                "SELECT name FROM s WHERE name IS NOT NULL")]

    def _mark(self, name: str) -> int:
        row = self._db.execute("SELECT upto FROM marks WHERE series=?", (name,)).fetchone()
        return row[0] if row else 0

    def add_up(self, now: float | None = None, pause: float = 0.0) -> int:
        """Add every finished minute since the last time. A day at a time, so charts can be read in between."""
        now = now or time.time()
        end = int((now - SETTLE) // 60) * 60
        added = 0
        for name in self.series():
            while True:
                with self._lock:
                    at = self._mark(name)
                    first = self._db.execute("SELECT MIN(ts) FROM raw.samples WHERE series=? AND ts>=?", (name, at)).fetchone()[0]
                    if first is None or first >= end:
                        break
                    at = max(at, int(first // 60) * 60)
                    upto = min(end, at + 86400)
                    rows = self._db.execute(
                        "SELECT series, CAST(ts / 60 AS INTEGER) * 60 AS t, MIN(value), MAX(value), SUM(value), COUNT(*) "
                        "FROM raw.samples WHERE series=? AND ts>=? AND ts<? GROUP BY t", (name, at, upto)).fetchall()
                    self._db.execute("BEGIN IMMEDIATE")
                    self._db.executemany("INSERT OR REPLACE INTO minutes VALUES (?, ?, ?, ?, ?, ?)", rows)
                    self._db.execute("INSERT OR REPLACE INTO marks VALUES (?, ?)", (name, upto))
                    self._db.execute("COMMIT")
                    added += len(rows)
                if upto >= end:
                    break
                if pause:
                    time.sleep(pause)
        if now - self._pruned > 3600:
            self._pruned = now
            with self._lock:
                self._db.execute("DELETE FROM minutes WHERE t < ?", (now - self.keep,))
        return added

    def forget(self, prefix: str) -> None:
        """Drop a channel's minutes, to be added up again from what the log has now."""
        with self._lock:
            for table in ("minutes", "marks"):
                self._db.execute(f"DELETE FROM {table} WHERE series >= ? AND series < ?", (prefix + ".", prefix + "/"))

    # Reading ---------------------------------------------------------------------------

    def _raw(self, name: str, lo: float, hi: float, limit: int = 200_000) -> list[tuple]:
        return self._db.execute("SELECT ts, value FROM raw.samples WHERE series=? AND ts>=? AND ts<=? ORDER BY ts LIMIT ?",
                                (name, lo, hi, limit)).fetchall()

    def _grouped(self, name: str, lo: float, hi: float, width: float) -> list[tuple]:
        return [((k + 0.5) * width, avg, low, high) for k, avg, low, high in self._db.execute(
            "SELECT CAST(ts / ? AS INTEGER) AS k, AVG(value), MIN(value), MAX(value) FROM raw.samples "
            "WHERE series=? AND ts>=? AND ts<=? GROUP BY k ORDER BY k", (width, name, lo, hi))]

    def rows(self, name: str, lo: float, hi: float, points: int = 800) -> list[tuple]:
        """[(t, average, lowest, highest)] for a range, at most about `points` of them. Every sample when they fit."""
        want = max(hi - lo, 1.0) / max(points, 10)
        width = next((w for w in NICE if w >= want), NICE[-1])
        with self._lock:
            if hi - lo <= RAW_SPAN:
                raw = self._raw(name, lo, hi)
                if len(raw) <= points * 1.5:
                    return [(t, v, v, v) for t, v in raw]
                return bucketed(raw, want if want < 2 else width)
            if width < 60:
                return self._grouped(name, lo, hi, width)
            mark = min(self._mark(name), hi)
            old = self._db.execute(
                "SELECT CAST(t / ? AS INTEGER) AS k, SUM(total) / SUM(n), MIN(lo), MAX(hi) FROM minutes "
                "WHERE series=? AND t>=? AND t<? GROUP BY k ORDER BY k", (width, name, lo - 60, mark)).fetchall() if mark > lo else []
            out = [((k + 0.5) * width, avg, low, high) for k, avg, low, high in old]
            new = self._grouped(name, max(lo, mark), hi, width)
        if out and new and out[-1][0] == new[0][0]:      # the step both halves fall in
            a, b = out.pop(), new.pop(0)
            out.append((a[0], (a[1] + b[1]) / 2, min(a[2], b[2]), max(a[3], b[3])))
        return out + new

    def chart(self, names: list[str], lo: float, hi: float, points: int = 800) -> dict:
        """The series on one set of times, for a chart: {"x": [...], "y": [[...]], "lo", "hi"}.

        None is a stretch the channel was not read (the line breaks). False is
        only a moment another series was read at (the line goes on).
        """
        every, breaks = {}, {}
        for name in names:
            rows = self.rows(name, lo, hi, points)
            times = [r[0] for r in rows]
            every[name] = {r[0]: r for r in rows}
            breaks[name] = [(times[i] + times[i + 1]) / 2 for i in gaps(times)]
        xs = sorted({t for rows in every.values() for t in rows} | {t for cuts in breaks.values() for t in cuts})
        out = {"x": [round(t, 3) for t in xs], "y": [], "lo": [], "hi": []}
        for name in names:
            rows, cuts = every[name], set(breaks[name])
            for key, i in (("y", 1), ("lo", 2), ("hi", 3)):
                out[key].append([round(rows[t][i], 6) if t in rows else None if t in cuts else False for t in xs])
        return out

    def _averages(self, name: str, lo: float, hi: float) -> list[list[float]]:
        """[t, value] close enough to add up: every sample for a short range, minute averages for a long one."""
        with self._lock:
            if hi - lo <= RAW_SPAN:
                return [[t, v] for t, v in self._raw(name, lo, hi)]
            mark = max(lo, min(self._mark(name), hi))
            old = self._db.execute("SELECT t + 30, total / n FROM minutes WHERE series=? AND t>=? AND t<? ORDER BY t",
                                   (name, lo, mark)).fetchall()
            new = self._raw(name, mark, hi)
        return [[t, v] for t, v in old] + [[t, v] for t, v in new]

    def stats(self, name: str, lo: float, hi: float) -> dict:
        """Lowest, highest (and when), the average over time, and what adds up over the range (Wh or Ah)."""
        points = self._averages(name, lo, hi)
        if not points:
            return {"n": 0}
        sums = integrate(points)
        out = {"n": len(points), "average": sums["average_w"] if sums["average_w"] is not None else round(points[-1][1], 4),
               "sum": sums["wh"], "covered": sums["covered_seconds"], "first": points[0][0], "last": points[-1][0]}
        for key, sign in (("lowest", "ASC"), ("highest", "DESC")):
            value, at = self._extreme(name, lo, hi, sign, points)
            out[key], out[key + "_t"] = value, at
        return out

    def _extreme(self, name: str, lo: float, hi: float, order: str, points: list) -> tuple[float, float]:
        with self._lock:
            if hi - lo > RAW_SPAN:
                col = "lo" if order == "ASC" else "hi"
                row = self._db.execute(f"SELECT t, {col} FROM minutes WHERE series=? AND t>=? AND t<? ORDER BY {col} {order} LIMIT 1",
                                       (name, lo, hi)).fetchone()
                best = self._best(name, row[0], row[0] + 60, order) if row else None
                tail = self._best(name, max(lo, self._mark(name)), hi, order)
                found = [b for b in (best, tail) if b] or ([(row[0], row[1])] if row else [])
            else:
                found = [b for b in (self._best(name, lo, hi, order),) if b]
        if not found:
            return points[-1][1], points[-1][0]
        t, v = (min if order == "ASC" else max)(found, key=lambda b: b[1])
        return v, t

    def _best(self, name: str, lo: float, hi: float, order: str) -> tuple | None:
        return self._db.execute(f"SELECT ts, value FROM raw.samples WHERE series=? AND ts>=? AND ts<=? ORDER BY value {order}, ts LIMIT 1",
                                (name, lo, hi)).fetchone()

    def usual(self, name: str, now: float, days: float = 7) -> tuple[float, float] | None:
        """What a reading mostly is: the band its minute averages sit in nine times in ten. None before six hours of them."""
        with self._lock:
            values = sorted(r[0] for r in self._db.execute(
                "SELECT total / n FROM minutes WHERE series=? AND t>=? AND t<?", (name, now - days * 86400, now - 900)))
        if len(values) < 360:
            return None
        return values[len(values) // 20], values[-1 - len(values) // 20]

    def last(self, name: str) -> float | None:
        with self._lock:
            return self._db.execute("SELECT MAX(ts) FROM raw.samples WHERE series=?", (name,)).fetchone()[0]

    def recent(self, name: str, lo: float, hi: float) -> list[tuple]:
        with self._lock:
            return self._raw(name, lo, hi)

    def csv(self, names: dict[str, str], lo: float, hi: float, minutes: bool = False) -> str:
        """A table with a column per series, for a spreadsheet. names: {series: heading}. Times in UTC."""
        columns: dict[float, dict[str, float]] = {}
        for name in names:
            rows = self._averages(name, lo, hi) if minutes and hi - lo > RAW_SPAN else self.recent(name, lo, hi)
            for t, v in rows:
                columns.setdefault(round(t, 3), {})[name] = v
        buf = io.StringIO()
        out = csv.writer(buf)
        out.writerow(["time_utc", *names.values()])
        for t in sorted(columns):
            out.writerow([iso(t), *(columns[t].get(n, "") for n in names)])
        return buf.getvalue()
