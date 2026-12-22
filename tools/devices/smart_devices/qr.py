"""QR codes with no library (ISO/IEC 18004), standard library only.

    from qr import matrix, svg
    svg("A0A1A2A3")            # an SVG string, dark on white, quiet zone included
    matrix("HELLO", level="Q")  # rows of booleans, True for dark

Alphanumeric mode when the text allows it (upper case hex and IDs do), byte
mode otherwise, versions 1 to 10, error correction L, M (default), Q or H.
Every mask is scored and the best kept; any mask gives a valid code, the
score only makes it easier to read. read_back() is for tests: it takes the
format bits off a symbol and returns the codewords placed in it.
"""
from __future__ import annotations

from typing import Iterable

ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
LEVELS = {"L": 1, "M": 0, "Q": 3, "H": 2}   # the two format bits for each level

# (EC codewords per block, [(blocks, data codewords per block), ...]) by
# version 1 to 10 and level; every row adds up to the version's codewords.
BLOCKS = {
    "L": [(7, [(1, 19)]), (10, [(1, 34)]), (15, [(1, 55)]), (20, [(1, 80)]), (26, [(1, 108)]),
          (18, [(2, 68)]), (20, [(2, 78)]), (24, [(2, 97)]), (30, [(2, 116)]),
          (18, [(2, 68), (2, 69)])],
    "M": [(10, [(1, 16)]), (16, [(1, 28)]), (26, [(1, 44)]), (18, [(2, 32)]), (24, [(2, 43)]),
          (16, [(4, 27)]), (18, [(4, 31)]), (22, [(2, 38), (2, 39)]), (22, [(3, 36), (2, 37)]),
          (26, [(4, 43), (1, 44)])],
    "Q": [(13, [(1, 13)]), (22, [(1, 22)]), (18, [(2, 17)]), (26, [(2, 24)]), (18, [(2, 15), (2, 16)]),
          (24, [(4, 19)]), (18, [(2, 14), (4, 15)]), (22, [(4, 18), (2, 19)]), (20, [(4, 16), (4, 17)]),
          (24, [(6, 19), (2, 20)])],
    "H": [(17, [(1, 9)]), (28, [(1, 16)]), (22, [(2, 13)]), (16, [(4, 9)]), (22, [(2, 11), (2, 12)]),
          (28, [(4, 15)]), (26, [(4, 13), (1, 14)]), (26, [(4, 14), (2, 15)]), (24, [(4, 12), (4, 13)]),
          (28, [(6, 15), (2, 16)])],
}
ALIGNMENT = [[], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42],
             [6, 26, 46], [6, 28, 50]]
# Remainder bits after the codewords, by version 1 to 10.
REMAINDER = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]
MAX_VERSION = 10


# -- Reed-Solomon over GF(256), polynomial 0x11D ------------------------------------------

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _generator(degree: int) -> list[int]:
    """The generator polynomial (x - a^0)(x - a^1)...(x - a^(degree-1)),
    highest power first."""
    poly = [1]
    for i in range(degree):
        poly = [a ^ _mul(b, _EXP[i]) for a, b in zip(poly + [0], [0] + poly)]
    return poly


def ec_codewords(data: list[int], degree: int) -> list[int]:
    """The error correction codewords for one block."""
    gen = _generator(degree)
    rest = list(data) + [0] * degree
    for i in range(len(data)):
        factor = rest[i]
        if factor:
            for j in range(1, len(gen)):
                rest[i + j] ^= _mul(gen[j], factor)
    return rest[len(data):]


# -- the bits ------------------------------------------------------------------------------------

def _data_codewords(version: int, level: str) -> int:
    return sum(n * size for n, size in BLOCKS[level][version - 1][1])


def _bits_for(text: str, version: int) -> list[int] | None:
    """The data bits: mode, count and the text, before the terminator."""
    bits: list[int] = []

    def put(value: int, width: int) -> None:
        bits.extend((value >> (width - 1 - i)) & 1 for i in range(width))

    if all(c in ALPHANUMERIC for c in text):
        put(0b0010, 4)
        put(len(text), 9 if version <= 9 else 11)
        for i in range(0, len(text) - 1, 2):
            put(ALPHANUMERIC.index(text[i]) * 45 + ALPHANUMERIC.index(text[i + 1]), 11)
        if len(text) % 2:
            put(ALPHANUMERIC.index(text[-1]), 6)
    else:
        data = text.encode("utf-8")
        put(0b0100, 4)
        put(len(data), 8 if version <= 9 else 16)
        for byte in data:
            put(byte, 8)
    return bits


def codewords(text: str, version: int, level: str = "M") -> list[int] | None:
    """The data codewords for ``text`` at a version and level, padded, or
    None when it does not fit."""
    capacity = _data_codewords(version, level) * 8
    bits = _bits_for(text, version)
    if bits is None or len(bits) > capacity:
        return None
    bits += [0] * min(4, capacity - len(bits))
    bits += [0] * (-len(bits) % 8)
    out = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    while len(out) < capacity // 8:
        out.append(pad[(len(out) - len(bits) // 8) % 2])
    return out


def interleaved(data: list[int], version: int, level: str) -> list[int]:
    """Data split into blocks, each given its error correction, and both
    read out a column at a time, as they are placed in the symbol."""
    degree, groups = BLOCKS[level][version - 1]
    blocks, at = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(data[at:at + size])
            at += size
    ecs = [ec_codewords(b, degree) for b in blocks]
    out = [b[i] for i in range(max(len(b) for b in blocks)) for b in blocks if i < len(b)]
    out += [e[i] for i in range(degree) for e in ecs]
    return out


def format_bits(level: str, mask: int) -> int:
    data = LEVELS[level] << 3 | mask
    rest = data
    for _ in range(10):
        rest = (rest << 1) ^ ((rest >> 9) * 0x537)
    return (data << 10 | rest) ^ 0x5412


def version_bits(version: int) -> int:
    rest = version
    for _ in range(12):
        rest = (rest << 1) ^ ((rest >> 11) * 0x1F25)
    return version << 12 | rest


# -- the symbol -------------------------------------------------------------------------------

MASKS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
]


class _Symbol:
    """Modules indexed [y][x], y the row and x the column."""

    def __init__(self, version: int) -> None:
        self.version = version
        self.size = 17 + 4 * version
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x: int, y: int, dark: bool) -> None:
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    def patterns(self) -> None:
        size = self.size
        for i in range(size):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        ring = max(abs(dx), abs(dy))
                        self.put(x, y, ring not in (2, 4))
        centres = ALIGNMENT[self.version - 1]
        last = len(centres) - 1
        for i, cy in enumerate(centres):
            for j, cx in enumerate(centres):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue     # the finders are there
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.format(0)           # reserves the format areas
        if self.version >= 7:
            bits = version_bits(self.version)
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = size - 11 + i % 3, i // 3
                self.put(a, b, bit)
                self.put(b, a, bit)

    def format(self, bits: int) -> None:
        size = self.size
        bit = lambda i: (bits >> i) & 1 == 1          # noqa: E731
        for i in range(6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(8):
            self.put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, size - 15 + i, bit(i))
        self.put(8, size - 8, True)                   # the dark module

    def place(self, data: list[int]) -> None:
        """The codewords' bits, two columns at a time from the bottom right,
        up and down in turn, round everything already fixed."""
        size, index, total = self.size, 0, len(data) * 8
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5                             # the timing column
            upward = ((right + 1) & 2) == 0
            for step in range(size):
                y = size - 1 - step if upward else step
                for x in (right, right - 1):
                    if not self.fixed[y][x]:
                        if index < total:
                            self.dark[y][x] = (data[index >> 3] >> (7 - (index & 7))) & 1 == 1
                        index += 1
            right -= 2

    def apply(self, mask: int) -> None:
        test = MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and test(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self) -> int:
        size, grid, score = self.size, self.dark, 0
        lines = [row for row in grid] + [[grid[y][x] for y in range(size)] for x in range(size)]
        finder = (True, False, True, True, True, False, True)
        for line in lines:
            run, colour = 0, None
            for module in line:
                if module == colour:
                    run += 1
                else:
                    if run >= 5:
                        score += 3 + run - 5
                    run, colour = 1, module
            if run >= 5:
                score += 3 + run - 5
            for i in range(len(line) - 6):
                if tuple(line[i:i + 7]) == finder:
                    before = line[max(0, i - 4):i]
                    after = line[i + 7:i + 11]
                    if (len(before) == 4 and not any(before)) or (len(after) == 4 and not any(after)):
                        score += 40
        for y in range(size - 1):
            for x in range(size - 1):
                if grid[y][x] == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]:
                    score += 3
        dark = sum(sum(row) for row in grid)
        score += 10 * (abs(dark * 20 - size * size * 10) // (size * size))
        return score


def matrix(text: str, level: str = "M") -> list[list[bool]]:
    """The QR code for ``text``: rows of modules, True for dark, no quiet
    zone. ValueError when it does not fit version 10."""
    if level not in LEVELS:
        raise ValueError(f"Error correction is L, M, Q or H, not {level!r}.")
    for version in range(1, MAX_VERSION + 1):
        data = codewords(text, version, level)
        if data is not None:
            break
    else:
        raise ValueError("That is too long for a QR code of version 10.")
    symbol = _Symbol(version)
    symbol.patterns()
    symbol.place(interleaved(data, version, level))
    best, best_score = 0, None
    for mask in range(8):
        symbol.apply(mask)
        symbol.format(format_bits(level, mask))
        score = symbol.penalty()
        symbol.apply(mask)                            # undoes it
        if best_score is None or score < best_score:
            best, best_score = mask, score
    symbol.apply(best)
    symbol.format(format_bits(level, best))
    return symbol.dark


def svg(text: str, level: str = "M", module: int = 8, quiet: int = 4) -> str:
    """The QR code as an SVG, dark on white with a quiet zone, which every
    phone camera needs to find it."""
    grid = matrix(text, level)
    size = len(grid) + 2 * quiet
    path = "".join(f"M{x + quiet},{y + quiet}h1v1h-1z"
                   for y, row in enumerate(grid) for x, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            f'width="{size * module}" height="{size * module}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def read_back(grid: Iterable[Iterable[bool]]) -> tuple[str, int, list[int]]:
    """Read a symbol this module drew: its level and mask from the format
    bits, then its codewords with the mask taken off. For the tests, which
    check that what was placed is what was meant."""
    grid = [list(row) for row in grid]
    size = len(grid)
    version = (size - 17) // 4
    bits = 0
    for i in range(6):
        bits |= grid[i][8] << i
    bits |= grid[7][8] << 6 | grid[8][8] << 7 | grid[8][7] << 8
    for i in range(9, 15):
        bits |= grid[8][14 - i] << i
    level_mask = next((lv, m) for lv in LEVELS for m in range(8) if format_bits(lv, m) == bits)
    level, mask = level_mask
    symbol = _Symbol(version)
    symbol.patterns()
    out, value, count = [], 0, 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for step in range(size):
            y = size - 1 - step if upward else step
            for x in (right, right - 1):
                if not symbol.fixed[y][x]:
                    value = value << 1 | (grid[y][x] ^ MASKS[mask](x, y))
                    count += 1
                    if count == 8:
                        out.append(value)
                        value, count = 0, 0
        right -= 2
    return level, mask, out
