"""Read and write small files in the first folder of a FAT partition, on a drive that is already open.

A Raspberry Pi image keeps its first-boot settings in its FAT boot partition.
Mounting that would mean letting go of the drive after it was checked, so the
few files are written here, through the same descriptor the image went through.

read(offset, size) returns bytes, write(offset, data) stores them. Nothing in
the file system is trusted: every number is checked against the partition.
"""

from __future__ import annotations

import struct
import time

MOST_FILE = 1 << 20


class FatError(ValueError):
    pass


class Fat:
    def __init__(self, read, write, at: int, size: int) -> None:
        self._read, self._write, self.at, self.size = read, write, at, size
        b = read(at, 512)
        if len(b) < 512 or b[510:512] != b"\x55\xaa" or b[0] not in (0xEB, 0xE9):
            raise FatError("not FAT")
        self.sector, self.per, reserved, self.copies, roots, small, _, fat16 = struct.unpack_from("<HBHBHHBH", b, 11)
        big, fat32 = struct.unpack_from("<I", b, 32)[0], struct.unpack_from("<I", b, 36)[0]
        total = small or big
        if self.sector not in (512, 1024, 2048, 4096) or self.per not in (1, 2, 4, 8, 16, 32, 64, 128) or not reserved or self.copies not in (1, 2):
            raise FatError("not FAT")
        self.fat_size = (fat16 or fat32) * self.sector
        self.fat_at = reserved * self.sector
        self.roots_at = self.fat_at + self.copies * self.fat_size
        self.roots_size = -(-roots * 32 // self.sector) * self.sector
        self.data_at = self.roots_at + self.roots_size
        self.cluster = self.per * self.sector
        count = (total * self.sector - self.data_at) // self.cluster
        if not self.fat_size or count < 1 or total * self.sector > size or self.data_at >= size:
            raise FatError("not FAT")
        self.bits = 12 if count < 4085 else 16 if count < 65525 else 32
        self.kind, self.last = f"fat{self.bits}", count + 1
        if self.bits != 12 and self.fat_size < (count + 2) * self.bits // 8:
            raise FatError("damaged FAT")
        self.root = struct.unpack_from("<I", b, 44)[0] if self.bits == 32 else 0
        if self.bits == 32 and not 2 <= self.root <= self.last:
            raise FatError("damaged FAT")
        self.info = struct.unpack_from("<H", b, 48)[0] if self.bits == 32 else 0
        self.name = b[71:82] if self.bits == 32 else b[43:54]
        self._table: bytearray | None = None

    # Clusters ---------------------------------------------------------------------------

    def _load(self) -> bytearray:
        if self._table is None:
            if self.fat_size > 64 << 20:
                raise FatError("that FAT is too big")
            self._table = bytearray(self._read(self.at + self.fat_at, self.fat_size))
        return self._table

    def _next(self, n: int) -> int:
        t = self._load()
        if self.bits == 32:
            return struct.unpack_from("<I", t, n * 4)[0] & 0x0FFFFFFF
        if self.bits == 16:
            return struct.unpack_from("<H", t, n * 2)[0]
        v = struct.unpack_from("<H", t, n + n // 2)[0]
        return v >> 4 if n & 1 else v & 0xFFF

    def _link(self, n: int, to: int) -> None:
        t = self._load()
        if self.bits == 32:
            struct.pack_into("<I", t, n * 4, struct.unpack_from("<I", t, n * 4)[0] & 0xF0000000 | to & 0x0FFFFFFF)
        elif self.bits == 16:
            struct.pack_into("<H", t, n * 2, to & 0xFFFF)
        else:
            raise FatError("this kind of FAT is not written")

    def _chain(self, first: int, most: int = 65536) -> list[int]:
        end = {12: 0xFF8, 16: 0xFFF8, 32: 0x0FFFFFF8}[self.bits]
        out, seen, n = [], set(), first
        while 2 <= n <= self.last:
            if n in seen or len(out) >= most:
                raise FatError("damaged FAT")
            seen.add(n)
            out.append(n)
            n = self._next(n)
        if n < end and out:
            raise FatError("damaged FAT")
        return out

    def _place(self, n: int) -> int:
        return self.data_at + (n - 2) * self.cluster

    def _free(self, count: int) -> list[int]:
        out = []
        for n in range(2, self.last + 1):
            if not self._next(n):
                out.append(n)
                if len(out) == count:
                    return out
        raise FatError("The boot partition is full.")

    # The first folder -----------------------------------------------------------------------

    def _folder(self) -> tuple[bytearray, list[tuple[int, int]]]:
        """(its bytes, where each stretch of them is)."""
        spots = [(self._place(n), self.cluster) for n in self._chain(self.root, 1024)] if self.bits == 32 else [(self.roots_at, self.roots_size)]
        return bytearray(b"".join(self._read(self.at + at, size) for at, size in spots)), spots

    def files(self, folder: bytearray | None = None) -> list[dict]:
        if folder is None:
            folder, _ = self._folder()
        out, parts, first = [], {}, 0
        for i in range(0, len(folder) - 31, 32):
            row = folder[i:i + 32]
            if not row[0]:
                break
            if row[0] == 0xE5:
                parts = {}
                continue
            if row[11] & 0x3F == 0x0F:
                if row[0] & 0x40:
                    parts, first = {}, i
                parts[row[0] & 0x1F] = row[1:11] + row[14:26] + row[28:32]
                continue
            long = b"".join(bytes(parts[k]) for k in sorted(parts)).decode("utf-16-le", "replace").split("\0", 1)[0].rstrip("\uffff") if parts else ""
            stem, end = row[:8].decode("cp437").rstrip(), row[8:11].decode("cp437").rstrip()
            short = (stem.lower() if row[12] & 8 else stem) + ("." + (end.lower() if row[12] & 16 else end) if end else "")
            high, low, size = struct.unpack_from("<H", row, 20)[0], struct.unpack_from("<H", row, 26)[0], struct.unpack_from("<I", row, 28)[0]
            out.append({"name": long or short, "short": bytes(row[:11]), "attr": row[11], "cluster": (high << 16 if self.bits == 32 else 0) | low, "size": size,
                        "from": first if parts else i, "to": i + 32})
            parts = {}
        return out

    def label(self) -> str:
        """The partition's name. Only the first piece of the folder is read: the table of a big drive takes seconds."""
        first = (self._place(self.root), self.cluster) if self.bits == 32 else (self.roots_at, self.roots_size)
        rows = self.files(bytearray(self._read(self.at + first[0], first[1])))
        raw = next((f["short"] for f in rows if f["attr"] & 0x08 and not f["attr"] & 0x10), self.name)
        text = raw.decode("cp437").strip(" \0")
        return "" if text == "NO NAME" else "".join(c for c in text if c.isprintable())

    def _find(self, name: str) -> dict | None:
        return next((f for f in self.files() if f["name"].lower() == name.lower() and not f["attr"] & 0x18), None)

    def read(self, name: str, most: int = MOST_FILE) -> bytes:
        f = self._find(name)
        if not f:
            raise FatError(f"There is no {name}.")
        size = min(f["size"], most)
        data = b"".join(self._read(self.at + self._place(n), self.cluster) for n in self._chain(f["cluster"])[:-(-size // self.cluster)])
        return data[:size]

    def write(self, name: str, data: bytes) -> None:
        """Put a file in the first folder, in place of one of the same name."""
        if self._write is None or self.bits == 12:
            raise FatError("This boot partition cannot be written.")
        if len(data) > MOST_FILE:
            raise FatError("That file is too big.")
        folder, spots = self._folder()
        old = self._find(name)
        if old:
            for n in self._chain(old["cluster"]) if old["cluster"] else []:
                self._link(n, 0)
            # Its entry stays, long name and all: the Pi's own firmware reads these files too.
            at, rows, case = old["from"], [bytes(folder[i:i + 32]) for i in range(old["from"], old["to"], 32)], folder[old["to"] - 20]
            rows[-1] = rows[-1][:11]
        else:
            rows, case = self._rows(name, {f["short"] for f in self.files()})
            at = self._gap(folder, len(rows))
        if at < 0:
            if self.bits != 32:
                raise FatError("The boot partition's folder is full.")
            more = self._free(1)[0]
            self._link(self._chain(self.root, 1024)[-1], more)
            self._link(more, 0x0FFFFFFF)
            folder += bytes(self.cluster)
            spots.append((self._place(more), self.cluster))
            at = self._gap(folder, len(rows))
        clusters = self._free(-(-len(data) // self.cluster)) if data else []
        for i, n in enumerate(clusters):
            self._link(n, clusters[i + 1] if i + 1 < len(clusters) else 0x0FFFFFFF)
            self._write(self.at + self._place(n), data[i * self.cluster:(i + 1) * self.cluster].ljust(self.cluster, b"\0"))
        now = time.localtime()
        clock, day = now.tm_hour << 11 | now.tm_min << 5 | now.tm_sec // 2, (max(1980, now.tm_year) - 1980) << 9 | now.tm_mon << 5 | now.tm_mday
        first = clusters[0] if clusters else 0
        rows[-1] += struct.pack("<BBBHHHHHHHI", 0x20, case, 0, clock, day, day, first >> 16, clock, day, first & 0xFFFF, len(data))
        folder[at:at + 32 * len(rows)] = b"".join(rows)
        for i in range(self.copies):
            self._write(self.at + self.fat_at + i * self.fat_size, bytes(self._load()))
        done = 0
        for place, size in spots:
            self._write(self.at + place, bytes(folder[done:done + size]))
            done += size
        if self.info:
            # How much is free is a hint, which is now wrong: say it is not known.
            spot = self.at + self.info * self.sector
            hint = bytearray(self._read(spot, self.sector))
            if hint[:4] == b"RRaA" and hint[484:488] == b"rrAa":
                hint[488:496] = b"\xff" * 8
                self._write(spot, bytes(hint))

    @staticmethod
    def _gap(folder: bytearray, need: int) -> int:
        run = 0
        for i in range(0, len(folder) - 31, 32):
            run = run + 1 if folder[i] in (0, 0xE5) else 0
            if run == need:
                return i - 32 * (need - 1)
        return -1

    @staticmethod
    def _rows(name: str, taken: set[bytes]) -> tuple[list[bytes], int]:
        """(the long name's entries and the first 11 bytes of the short one, the short name's case)."""
        stem, _, end = name.rpartition(".") if "." in name else (name, "", "")
        plain = all(c.isascii() and (c.isalnum() or c in "_-") for c in stem + end)
        if plain and 1 <= len(stem) <= 8 and len(end) <= 3 and stem in (stem.lower(), stem.upper()) and end in (end.lower(), end.upper()):
            return [stem.upper().encode().ljust(8) + end.upper().encode().ljust(3)], (8 if stem != stem.upper() else 0) | (16 if end != end.upper() else 0)
        stem, end = ("".join(c for c in x.upper() if c.isascii() and (c.isalnum() or c in "_-")) for x in (stem, end))
        short = next(s for s in (f"{stem[:6]}~{i}".encode().ljust(8) + end[:3].encode().ljust(3) for i in range(1, 10)) if s not in taken)
        check = 0
        for c in short:
            check = ((check & 1) << 7 | check >> 1) + c & 0xFF
        raw = name.encode("utf-16-le")
        raw += b"\0\0" if len(raw) % 26 else b""
        raw = raw.ljust(-(-len(raw) // 26) * 26, b"\xff")
        rows, count = [], len(raw) // 26
        for i in range(count, 0, -1):
            part = raw[(i - 1) * 26:i * 26]
            rows.append(bytes([i | (0x40 if i == count else 0)]) + part[:10] + b"\x0f\0" + bytes([check]) + part[10:22] + b"\0\0" + part[22:26])
        return [*rows, short], 0
