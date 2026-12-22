"""Function names out of an ELF file, for the addresses in a crash. Its symbol table is enough: no debug data is read."""

from __future__ import annotations

import bisect
import functools
import re
import struct
from pathlib import Path


@functools.lru_cache(maxsize=2)
def symbols(path: Path, stamp: float) -> tuple[list[int], list[tuple[int, str]]]:
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x01\x01":   # 32 bit, little end first: every chip here
        return [], []
    shoff, = struct.unpack_from("<I", data, 32)
    size, count = struct.unpack_from("<HH", data, 46)
    if size < 40 or shoff + size * count > len(data):
        return [], []
    sections = [struct.unpack_from("<10I", data, shoff + i * size) for i in range(count)]
    out = []
    for s in sections:
        if s[1] != 2 or s[6] >= count:   # SHT_SYMTAB, and its strings
            continue
        table, names = data[s[4]:s[4] + s[5]], sections[s[6]]
        text = data[names[4]:names[4] + names[5]]
        for at in range(0, min(len(table) - 15, 16 * 400_000), 16):
            name, value, length, info = struct.unpack_from("<IIIB", table, at)
            if info & 15 == 2 and value and name < len(text):   # a function
                out.append((value & ~1, length, text[name:text.index(b"\0", name)].decode("ascii", "replace")))
    out.sort()
    return [v for v, _, _ in out], [(n, name) for _, n, name in out]


def readable(name: str) -> str:
    """The plain names inside a C++ symbol: _ZN7esphome4wifi5setupEv is esphome::wifi::setup."""
    m = re.match(r"_ZN?K?", name)
    if not m:
        return name[:120]
    at, parts = m.end(), []
    while True:
        n = re.match(r"\d{1,3}", name[at:])
        if not n:
            break
        at += n.end()
        parts.append(name[at:at + int(n.group())])
        at += int(n.group())
    return "::".join(parts)[:120] or name[:120]


def where(path: Path, addresses: list[str]) -> list[dict]:
    """[{address, name}] with the function each address is in, and how far in."""
    values, names = symbols(path, path.stat().st_mtime)
    out = []
    for text in addresses[:60]:
        a = int(text, 16)
        i = bisect.bisect_right(values, a) - 1
        hit = ""
        if i >= 0 and (a < values[i] + names[i][0] or not names[i][0] and a - values[i] < 4096):
            hit = f"{readable(names[i][1])} + {a - values[i]}"
        out.append({"address": text, "name": hit})
    return out
