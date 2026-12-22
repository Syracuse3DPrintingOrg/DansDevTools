"""What is kept: sessions (the samples, with everything needed to look at them again) and reference traces.

Each is a JSON file with the facts and a .bin beside it with the numbers. No numpy at the top: the list is asked for before
any scope is there."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

ID = re.compile(r"^[a-z0-9]{8,24}$")
MOST_BYTES = 500_000_000
MOST_SAMPLES = 2_000_000                      # of each channel, around what is in the picture
MOST_KEPT = 300
MOST_REFS = 4                                 # shown at once
LINES = 200_000                               # in one CSV file


class ShelfError(ValueError):
    pass


class Shelf:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.items: dict[str, dict] = {}
        for p in sorted(folder.glob("*.json")):
            try:
                facts = json.loads(p.read_text())
                if ID.match(p.stem) and facts.get("kind") in ("session", "ref") and p.with_suffix(".bin").exists():
                    self.items[p.stem] = facts
            except (OSError, ValueError, AttributeError):
                continue

    def listing(self) -> list[dict]:
        with self.lock:
            return sorted(({"id": i, **f} for i, f in self.items.items() if not f.get("gone")), key=lambda f: -f["t"])

    def shown(self) -> list[dict]:
        """The reference traces that are laid over the picture."""
        with self.lock:
            return [{"id": i, "name": f["name"]} for i, f in self.items.items() if f["kind"] == "ref" and f.get("shown") and not f.get("gone")]

    def get(self, ident: str) -> dict:
        with self.lock:
            got = self.items.get(ident) if ID.match(ident or "") else None
            if not got or got.get("gone"):
                raise ShelfError("That is no longer kept.")
            return got

    def data(self, ident: str) -> bytes:
        self.get(ident)
        try:
            return (self.folder / f"{ident}.bin").read_bytes()
        except OSError:
            raise ShelfError("That can no longer be read.") from None

    def add(self, facts: dict, data: bytes) -> str:
        with self.lock:
            self._sweep()
            live = [f for f in self.items.values() if not f.get("gone")]
            if len(live) >= MOST_KEPT:
                raise ShelfError(f"{MOST_KEPT} things are kept already. Delete some first.")
            if sum(f.get("size", 0) for f in self.items.values()) + len(data) > MOST_BYTES:
                raise ShelfError("The space for kept captures is full. Delete some first.")
            ident = secrets.token_hex(6)
            facts = {**facts, "size": len(data)}
            try:
                (self.folder / f"{ident}.bin").write_bytes(data)
                self._write(ident, facts)
            except OSError:
                (self.folder / f"{ident}.bin").unlink(missing_ok=True)
                raise ShelfError("There is no space left on this device.") from None
            self.items[ident] = facts
            return ident

    def _write(self, ident: str, facts: dict) -> None:
        tmp = self.folder / f"{ident}.part"
        tmp.write_text(json.dumps(facts))
        os.replace(tmp, self.folder / f"{ident}.json")

    def change(self, ident: str, changes: dict) -> dict:
        with self.lock:
            facts = {**self.get(ident), **changes}
            if changes.get("shown") and sum(1 for f in self.items.values() if f.get("shown") and not f.get("gone")) >= MOST_REFS and not self.items[ident].get("shown"):
                raise ShelfError(f"{MOST_REFS} reference traces are on the picture already. Take one off first.")
            self._write(ident, facts)
            self.items[ident] = facts
            return {"id": ident, **facts}

    def delete(self, ident: str) -> None:
        """Gone from the list at once, and from the disk a few minutes later, so Undo has something to bring back."""
        with self.lock:
            self.items[ident] = {**self.get(ident), "gone": time.time(), "shown": False}
            self._write(ident, self.items[ident])

    def restore(self, ident: str) -> None:
        with self.lock:
            got = self.items.get(ident) if ID.match(ident or "") else None
            if not got:
                raise ShelfError("That is no longer kept.")
            got = {k: v for k, v in got.items() if k != "gone"}
            self._write(ident, got)
            self.items[ident] = got

    def _sweep(self) -> None:
        for ident, f in list(self.items.items()):
            if f.get("gone") and time.time() - f["gone"] > 600:
                for end in (".json", ".bin"):
                    (self.folder / f"{ident}{end}").unlink(missing_ok=True)
                del self.items[ident]


# ---------- Sessions ----------

def keep_session(tool, title: str, note: str = "") -> str:
    """The capture in hand: what is in the picture and as much around it as MOST_SAMPLES allow."""
    import numpy as np
    from .capture import frozen
    with tool.lock:
        c = tool.capture
        if c is None:
            raise ShelfError("There is no capture to keep yet.")
        a, b = (int(v) for v in tool.shown)
        spare = max(0, (MOST_SAMPLES - (b - a)) // 2)
        if b - a > MOST_SAMPLES:
            a, b = (a + b) // 2 - MOST_SAMPLES // 2, (a + b) // 2 + MOST_SAMPLES // 2
        k = frozen(c, a - spare, b + spare)
        if k.trig < k.begins or k.trig > k.begins + max((d.size for d in k.data if d is not None), default=0):
            pass                              # the trigger lies outside what is kept: its place is still right
        about = {"kind": "session", "name": title, "note": note, "t": tool.wall(), "rate": k.rate, "k": k.k, "b": k.b, "on": k.on, "trig": k.trig - k.begins,
                 "source": k.source, "bits": k.bits, "triggered": k.triggered, "holes": [[h[0] - k.begins, h[1] - k.begins] for h in k.holes],
                 "sizes": [0 if d is None else int(d.size) for d in k.data], "view": {key: tool.settings[key] for key in ("ch", "tdiv", "pos", "trigger")},
                 "says": tool.said.get("title", ""), "seconds": max((d.size for d in k.data if d is not None), default=0) / k.rate}
        kinds = "<u1" if k.bits == 8 else "<u2"
        about["type"] = kinds
        return tool.shelf.add(about, b"".join(np.ascontiguousarray(d).astype(kinds).tobytes() for d in k.data if d is not None))


def open_session(tool, ident: str) -> None:
    import numpy as np
    from .capture import Kept
    f, raw = tool.shelf.get(ident), tool.shelf.data(ident)
    try:
        kind = {"<u1": "<u1", "<u2": "<u2"}[f["type"]]
        all_of_it, at, data = np.frombuffer(raw, kind), 0, []
        for size in f["sizes"]:
            data.append(all_of_it[at:at + size] if size else None)
            at += size
        if at != all_of_it.size or not any(d is not None for d in data):
            raise ValueError
        c = Kept(data, 0, rate=float(f["rate"]), k=f["k"], b=f["b"], channels=f["on"], trig=float(f["trig"]), source=f["source"], triggered=bool(f["triggered"]))
        c.holes, c.bits = [tuple(h) for h in f["holes"]], int(f["bits"])
    except (KeyError, ValueError, TypeError):
        raise ShelfError("That session is damaged and cannot be opened.") from None
    c.source = f["name"]
    tool.open_capture(c, f["view"])


def csv(tool):
    """The picture's samples as lines of text: time from the trigger, then each channel's volts."""
    import numpy as np
    with tool.lock:
        c = tool.capture
        if c is None:
            raise ShelfError("There is no capture yet.")
        a, b = c.clip(int(np.floor(tool.shown[0])), int(np.ceil(tool.shown[1])) + 1)
        step = max(1, -(-(b - a) // LINES))
        on = [ch for ch in (0, 1) if c.on[ch]]
        names = [tool.settings["ch"][ch]["name"] or f"Channel {ch + 1}" for ch in on]
        t = (np.arange(a, b, step) - c.trig) / c.rate
        columns = [c.volts(ch, a, b)[::step] for ch in on]
        size = min([t.size] + [x.size for x in columns])
    safe = lambda s: "'" + s if s[:1] in "=+-@\t\r" else s.replace(",", " ").replace('"', "")  # noqa: E731
    digits = 12 if c.rate > 1e6 else 9
    yield "time_s," + ",".join(f"{safe(n)}_V" for n in names) + "\n"
    for i in range(0, size, 2000):
        rows = zip(t[i:i + 2000].tolist(), *(x[i:i + 2000].tolist() for x in columns))
        yield "".join(f"{r[0]:.{digits}f}," + ",".join(f"{v:.5g}" for v in r[1:]) + "\n" for r in rows)


# ---------- Reference traces ----------

def keep_reference(tool, title: str) -> str:
    """The picture as it stands, to lay over later ones."""
    with tool.lock:
        about, parts = tool.facts.get("traces") or [], tool.traces
        if not about:
            raise ShelfError("There is no picture to keep yet.")
        facts = {"kind": "ref", "name": title, "note": "", "t": tool.wall(), "traces": about, "t0": tool.facts["t0"], "t1": tool.facts["t1"],
                 "view": {key: tool.settings[key] for key in ("ch", "tdiv", "pos", "trigger")}, "says": tool.said.get("title", ""), "shown": False, "source": tool.capture.source}
        return tool.shelf.add(facts, b"".join(parts))


def reference_parts(facts: dict, raw: bytes) -> list[bytes]:
    """A kept reference's numbers, one piece an array, as Tool.traces has them."""
    out, at = [], 0
    for tr in facts["traces"]:
        for _ in range(2 if tr["two"] else 1):
            out.append(raw[at:at + tr["n"] * 2])
            at += tr["n"] * 2
    if at != len(raw):
        raise ShelfError("That reference is damaged.")
    return out


def compare(facts: dict, raw: bytes, tool) -> dict:
    """How far the picture is from a reference, channel by channel."""
    import numpy as np
    out = {}
    with tool.lock:
        now, parts = tool.facts.get("traces") or [], tool.traces
        t = np.linspace(max(facts["t0"], tool.facts.get("t0", 0)), min(facts["t1"], tool.facts.get("t1", 0)), 500)
        if t[-1] <= t[0]:
            raise ShelfError("The reference and the picture show different moments. Set the same time/div.")

        def curves(about, pieces):
            i, got = 0, {}
            for tr in about:
                arrays = [np.frombuffer(p, "<u2").astype(np.float32) * tr["k"] + tr["b"] for p in pieces[i:i + (2 if tr["two"] else 1)]]
                i += len(arrays)
                got[tr["ch"]] = np.interp(t, tr["at"] + np.arange(tr["n"]) * tr["step"], (arrays[0] + arrays[-1]) / 2, np.nan, np.nan)
            return got
        a, b = curves(facts["traces"], reference_parts(facts, raw)), curves(now, parts)
    for ch in a.keys() & b.keys():
        d = b[ch] - a[ch]
        d = d[np.isfinite(d)]
        if d.size:
            out[str(ch)] = {"mean": float(d.mean()), "most": float(np.abs(d).max()), "rms": float(np.sqrt(np.mean(d ** 2)))}
    return out
