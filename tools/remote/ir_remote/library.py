"""The remotes that come with the tool: make_library.py says where they are from and why only these.

The file is read when somebody opens the library, and only its index is kept.
"""

from __future__ import annotations

import gzip
import json
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).parent / "library.json.gz"


def _read() -> dict:
    return json.loads(gzip.decompress(PATH.read_bytes()))


@lru_cache(maxsize=1)
def index() -> dict:
    d = _read()
    return {"source": d["source"], "licence": d["licence"], "url": d["url"],
            "remotes": [{"n": i, "maker": r["maker"], "model": r["model"], "what": r["what"], "keys": len(r["keys"])} for i, r in enumerate(d["remotes"])]}


@lru_cache(maxsize=2)
def one(n: int) -> dict | None:
    """{"name", "kind", "what", "keys": [{"id", "name", "signal"}]}"""
    rows = _read()["remotes"]
    if not 0 <= n < len(rows):
        return None
    r = rows[n]
    return {"n": n, "name": f"{r['maker']} {r['model']}".strip()[:40], "kind": r["kind"], "what": r["what"],
            "keys": [{"id": str(i), "name": name, "signal": signal} for i, (name, signal) in enumerate(r["keys"])]}
