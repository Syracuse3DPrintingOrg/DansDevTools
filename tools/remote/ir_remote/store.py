"""Remotes and sequences, in one JSON file."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from . import codes

MOST_REMOTES, MOST_KEYS, MOST_SEQUENCES, MOST_STEPS = 100, 120, 60, 40
KINDS = ("tv", "audio", "light", "fan", "ac", "other")


class StoreError(ValueError):
    """A sentence for the screen."""


def label(text, most: int = 40, need: str = "Give it a name.") -> str:
    if not isinstance(text, str):
        raise StoreError(need)
    text = " ".join("".join(c for c in text if c.isprintable()).split())[:most]
    if not text:
        raise StoreError(need)
    return text


def new_id() -> str:
    return uuid.uuid4().hex[:8]


class Store:
    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict = {"remotes": [], "sequences": [], "settings": {}}
        try:
            got = json.loads(path.read_text())
            self.data.update({k: got[k] for k in self.data if isinstance(got.get(k), type(self.data[k]))})
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            path.replace(path.with_suffix(".damaged"))     # kept, so that nothing learned is thrown away

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.data, separators=(",", ":")))
            os.replace(tmp, self.path)
        except OSError:
            raise StoreError("It could not be kept: the device's storage may be full.") from None

    # Remotes ---------------------------------------------------------------------------

    def remotes(self) -> list[dict]:
        with self.lock:
            return [{"id": r["id"], "name": r["name"], "kind": r["kind"], "keys": len(r["keys"]), "made": r["made"]} for r in self.data["remotes"]]

    def remote(self, ident: str) -> dict:
        with self.lock:
            for r in self.data["remotes"]:
                if r["id"] == ident:
                    return r
        raise StoreError("That remote is not here any more.")

    def key(self, remote: str, key: str) -> dict:
        for k in self.remote(remote)["keys"]:
            if k["id"] == key:
                return k
        raise StoreError("That key is not on the remote any more.")

    def add_remote(self, name: str, kind: str = "other", keys: list[dict] | None = None) -> dict:
        with self.lock:
            if len(self.data["remotes"]) >= MOST_REMOTES:
                raise StoreError(f"There are {MOST_REMOTES} remotes here already. Delete one first.")
            r = {"id": new_id(), "name": self._free(label(name)), "kind": kind if kind in KINDS else "other", "made": time.time(), "keys": []}
            for k in (keys or [])[:MOST_KEYS]:
                r["keys"].append({"id": new_id(), "name": label(k["name"], 24), "signal": codes.check(k["signal"])})
            self.data["remotes"].append(r)
            self.save()
            return r

    def _free(self, name: str) -> str:
        taken, n, out = {r["name"].lower() for r in self.data["remotes"]}, 2, name
        while out.lower() in taken:
            out, n = f"{name} {n}", n + 1
        return out

    def edit_remote(self, ident: str, name: str | None, kind: str | None) -> None:
        with self.lock:
            r = self.remote(ident)
            if name is not None:
                r["name"] = label(name)
            if kind in KINDS:
                r["kind"] = kind
            self.save()

    def drop_remote(self, ident: str) -> None:
        with self.lock:
            self.data["remotes"].remove(self.remote(ident))
            self.save()

    def put_key(self, ident: str, name: str, signal: dict) -> dict:
        """A key by its name: learned again, it keeps its place."""
        with self.lock:
            r, name, signal = self.remote(ident), label(name, 24), codes.check(signal)
            for k in r["keys"]:
                if k["name"].lower() == name.lower():
                    k["signal"] = signal
                    break
            else:
                if len(r["keys"]) >= MOST_KEYS:
                    raise StoreError(f"A remote has room for {MOST_KEYS} keys here.")
                k = {"id": new_id(), "name": name, "signal": signal}
                r["keys"].append(k)
            self.save()
            return k

    def edit_key(self, ident: str, key: str, name: str | None, signal: dict | None = None) -> None:
        with self.lock:
            k = self.key(ident, key)
            if name is not None:
                name = label(name, 24)
                if any(o is not k and o["name"].lower() == name.lower() for o in self.remote(ident)["keys"]):
                    raise StoreError("There is a key with that name on this remote.")
                k["name"] = name
            if signal is not None:
                k["signal"] = codes.check(signal)
            self.save()

    def drop_key(self, ident: str, key: str) -> None:
        with self.lock:
            self.remote(ident)["keys"].remove(self.key(ident, key))
            self.save()

    def find(self, signal: dict, most: int = 3) -> list[dict]:
        """The keys that send this."""
        with self.lock:
            return [{"remote": r["id"], "remote_name": r["name"], "key": k["id"], "name": k["name"]} for r in self.data["remotes"] for k in r["keys"]
                    if codes.same(k["signal"], signal)][:most]

    # Sequences -------------------------------------------------------------------------

    def sequences(self) -> list[dict]:
        """With the names their steps have now, and gone where a key has been deleted."""
        with self.lock:
            out = []
            for q in self.data["sequences"]:
                steps = []
                for s in q["steps"]:
                    try:
                        steps.append({**s, "gone": False, "says": f"{self.remote(s['remote'])['name']}: {self.key(s['remote'], s['key'])['name']}"})
                    except StoreError:
                        steps.append({**s, "gone": True, "says": "A key that was deleted"})
                out.append({"id": q["id"], "name": q["name"], "steps": steps})
            return out

    def sequence(self, ident: str) -> dict:
        for q in self.data["sequences"]:
            if q["id"] == ident:
                return q
        raise StoreError("That sequence is not here any more.")

    def put_sequence(self, ident: str, name: str, steps) -> dict:
        if not isinstance(steps, list) or not 1 <= len(steps) <= MOST_STEPS:
            raise StoreError(f"A sequence has 1 to {MOST_STEPS} steps.")
        clean = []
        for s in steps:
            if not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("remote", "key")):
                raise StoreError("Choose a key for every step.")
            times, pause = s.get("times", 1), s.get("pause", 500)
            if type(times) is not int or not 1 <= times <= 50 or type(pause) is not int or not 0 <= pause <= 60_000:
                raise StoreError("A key is sent 1 to 50 times, with up to 60 seconds after it.")
            with self.lock:
                self.key(s["remote"], s["key"])
            clean.append({"remote": s["remote"], "key": s["key"], "times": times, "pause": pause})
        with self.lock:
            if ident:
                q = self.sequence(ident)
            else:
                if len(self.data["sequences"]) >= MOST_SEQUENCES:
                    raise StoreError(f"There are {MOST_SEQUENCES} sequences here already. Delete one first.")
                q = {"id": new_id()}
                self.data["sequences"].append(q)
            q.update(name=label(name), steps=clean)
            self.save()
            return q

    def drop_sequence(self, ident: str) -> None:
        with self.lock:
            self.data["sequences"].remove(self.sequence(ident))
            self.save()

    # Settings --------------------------------------------------------------------------

    def get(self, key: str, default=None):
        return self.data["settings"].get(key, default)

    def set(self, key: str, value) -> None:
        with self.lock:
            self.data["settings"][key] = value
            self.save()
