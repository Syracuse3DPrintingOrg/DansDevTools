"""Names for USB numbers, from the usb.ids database kept with this tool.

One line each: "0781<TAB>SanDisk Corp." for a maker, "07815581<TAB>Ultra" for a
product, "C08<TAB>Mass Storage" and longer for classes. Kept as one block of
text and searched, which costs 750 kB of memory where a table would cost ten times that.
"""

from __future__ import annotations

import functools
import gzip
from pathlib import Path

DATA = Path(__file__).with_name("usb_ids.tsv.gz")


@functools.cache
def _table() -> bytes:
    try:
        return b"\n" + gzip.decompress(DATA.read_bytes())
    except OSError:
        return b""


@functools.lru_cache(maxsize=1024)
def _find(key: str) -> str:
    table = _table()
    at = table.find(b"\n" + key.encode() + b"\t")
    return table[at + len(key) + 2:table.find(b"\n", at + 1)].decode("utf-8", "replace").strip()[:80] if at >= 0 else ""


def maker(vid: int) -> str:
    return _find(f"{vid:04x}")


def product(vid: int, pid: int) -> str:
    return _find(f"{vid:04x}{pid:04x}")


def kind(cls: int, sub: int | None = None, proto: int | None = None) -> str:
    """The class in the words of the standard: the closest there is."""
    for key in ([f"C{cls:02x}{sub:02x}{proto:02x}"] if sub is not None and proto is not None else []) + ([f"C{cls:02x}{sub:02x}"] if sub is not None else []) + [f"C{cls:02x}"]:
        got = _find(key)
        if got and got.lower() not in ("none", "reserved", "unused"):
            return got
    return ""


def full(cls: int, sub: int, proto: int) -> str:
    """All the standard says of a class: "Mass Storage, SCSI, Bulk-Only"."""
    out = []
    for n in (kind(cls), kind(cls, sub), kind(cls, sub, proto)):
        if n and n not in out:
            out.append(n)
    return ", ".join(out)


def version() -> str:
    return _table()[1:80].decode("ascii", "replace").split(",")[0].removeprefix("# usb.ids ")
