"""Who made a network device, from its MAC address, looked up on this device alone.

oui.tsv.gz is made from the IEEE's own registries (scripts/make_oui.py), one
"prefix<TAB>maker" line each, sorted. It is kept as one block of text: a table
of 58,000 entries would take ten times the memory for a few lookups a minute.
"""

from __future__ import annotations

import functools
import gzip
from pathlib import Path

DATA = Path(__file__).with_name("oui.tsv.gz")
LENGTHS = (9, 7, 6)     # MA-S, MA-M and MA-L blocks, the smallest first


@functools.cache
def _table() -> bytes:
    try:
        return b"\n" + gzip.decompress(DATA.read_bytes())
    except OSError:
        return b""


def norm(mac: str) -> str:
    return "".join(c for c in (mac or "").lower() if c in "0123456789abcdef")


def is_private(mac: str) -> bool:
    """A made-up address, which phones and laptops use on Wi-Fi, and virtual machines everywhere."""
    n = norm(mac)
    return len(n) >= 2 and bool(int(n[:2], 16) & 2)


@functools.lru_cache(maxsize=2048)
def maker(mac: str) -> str:
    n = norm(mac)
    if len(n) < 6 or is_private(n):
        return ""
    table = _table()
    for size in LENGTHS:
        if len(n) < size:
            continue
        at = table.find(b"\n" + n[:size].encode() + b"\t")
        if at >= 0:
            return table[at + size + 2:table.find(b"\n", at + 1)].decode("utf-8", "replace").strip()
    return ""
