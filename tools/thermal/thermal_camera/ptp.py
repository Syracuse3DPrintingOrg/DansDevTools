"""The pictures kept in a FLIR camera, over the cable it is plugged in with: the Picture Transfer Protocol (ISO 15740).

A FLIR C5 is a webcam and a picture store at once, on interfaces of their own, so its pictures can be listed and read
while its live picture runs. Only reading is in here: nothing on the camera is changed or deleted."""

from __future__ import annotations

import ctypes
import errno
import os
import struct
import threading
import time
from pathlib import Path

from .flir import CLAIM, RELEASE, _ioc, _libc
from .record_errors import ImportProblem

OPEN, CLOSE, STORAGES, HANDLES, INFO, GET = 0x1002, 0x1003, 0x1004, 0x1007, 0x1008, 0x1009
OK, OPEN_ALREADY, FOLDER = 0x2001, 0x201E, 0x3001
MOST_BYTES = 16 * 1024 * 1024
MOST_THINGS = 3000
PIECE = 16384


class PtpError(ImportProblem):
    """What to tell the person."""


GONE = "The camera was unplugged."
SILENT = "The camera does not hand over its pictures. Switch it on, or unplug it and plug it in again."


class _Bulk(ctypes.Structure):
    _fields_ = [("endpoint", ctypes.c_uint), ("length", ctypes.c_uint), ("timeout", ctypes.c_uint), ("data", ctypes.c_void_p)]


BULK, CLEAR_HALT = _ioc(3, 2, ctypes.sizeof(_Bulk)), _ioc(2, 21, 4)


def places(descriptors: bytes) -> tuple[int, int, int] | None:
    """(interface, endpoint in, endpoint out) of the picture store."""
    at, mine, ins, outs = 0, None, 0, 0
    while at + 2 <= len(descriptors):
        size = descriptors[at]
        if size < 2 or at + size > len(descriptors):
            break
        d = descriptors[at:at + size]
        at += size
        if d[1] == 4 and size >= 9:
            if mine is not None and ins and outs:
                break
            mine, ins, outs = (d[2] if (d[5], d[6], d[7]) == (6, 1, 1) else None), 0, 0
        elif d[1] == 5 and size >= 7 and mine is not None and d[3] & 3 == 2:
            if d[2] & 0x80:
                ins = d[2]
            else:
                outs = d[2]
    return (mine, ins, outs) if mine is not None and ins and outs else None


class Pipe:
    """The two bulk endpoints."""

    def __init__(self, port: str, sys_root: str = "/sys", dev: str = "/dev") -> None:
        here = Path(f"{sys_root}/bus/usb/devices/{port}")
        self.fd = -1
        try:
            found = places((here / "descriptors").read_bytes())
            node = f"{dev}/bus/usb/{int((here / 'busnum').read_text()):03d}/{int((here / 'devnum').read_text()):03d}"
        except (OSError, ValueError):
            raise PtpError(GONE) from None
        if not found:
            raise PtpError("This camera does not hand over its pictures over USB.")
        self.interface, self.ins, self.outs = found
        try:
            self.fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)
            self._ioctl(CLAIM, ctypes.byref(ctypes.c_uint(self.interface)))
        except OSError as err:
            self.close()
            if err.errno == errno.EBUSY:
                raise PtpError("Another program is reading the camera's pictures. Close it there first.") from None
            raise PtpError("This tool is not allowed to open the camera." if err.errno in (errno.EACCES, errno.EPERM) else GONE) from None

    def _ioctl(self, request: int, arg) -> int:
        got = _libc.ioctl(self.fd, request, arg)
        if got < 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        return got

    def _bulk(self, endpoint: int, buffer, timeout: float) -> int:
        try:
            return self._ioctl(BULK, ctypes.byref(_Bulk(endpoint, len(buffer), int(timeout * 1000), ctypes.addressof(buffer))))
        except OSError as err:
            if err.errno == errno.EPIPE:
                try:
                    self._ioctl(CLEAR_HALT, ctypes.byref(ctypes.c_uint(endpoint)))
                except OSError:
                    pass
            raise PtpError(GONE if err.errno in (errno.ENODEV, errno.ESHUTDOWN) else SILENT) from None

    def write(self, data: bytes) -> None:
        self._bulk(self.outs, ctypes.create_string_buffer(data, len(data)), 3)

    def read(self) -> bytes:
        buffer = ctypes.create_string_buffer(PIECE)
        size = self._bulk(self.ins, buffer, 6)
        return buffer.raw[:size]

    def close(self) -> None:
        if self.fd >= 0:
            _libc.ioctl(self.fd, RELEASE, ctypes.byref(ctypes.c_uint(getattr(self, "interface", 0))))
            os.close(self.fd)
            self.fd = -1


class Store:
    """One session with the camera."""

    def __init__(self, pipe) -> None:
        self.pipe, self.turn = pipe, 0
        try:
            code, _ = self.ask(OPEN, 1)
            if code == OPEN_ALREADY:                       # left open by a program that was killed
                self.ask(CLOSE)
                self.turn = 0
                code, _ = self.ask(OPEN, 1)
            if code != OK:
                raise PtpError(SILENT)
        except PtpError:
            pipe.close()
            raise

    def ask(self, code: int, *args: int, most: int = MOST_BYTES) -> tuple[int, bytes]:
        """One request: what the camera answers, and the data that came with it."""
        turn, self.turn = self.turn, self.turn + 1
        self.pipe.write(struct.pack(f"<IHHI{len(args)}I", 12 + 4 * len(args), 1, code, turn, *args))
        data, end = b"", time.monotonic() + 30
        for _ in range(8):
            got = self.pipe.read()
            if len(got) < 12:
                continue                                   # the empty packet after data that fills its last one
            size, kind, answer, _ = struct.unpack_from("<IHHI", got)
            if kind == 3:
                return answer, data
            if kind != 2 or not 12 <= size <= most + 12:
                raise PtpError(SILENT)
            parts, have = [got], len(got)
            while have < size:
                more = self.pipe.read()
                if not more or time.monotonic() > end:
                    raise PtpError(SILENT)
                parts.append(more)
                have += len(more)
            whole = b"".join(parts)
            data = whole[12:size]
            if have > size:                                # the answer came in the same piece
                return struct.unpack_from("<H", whole, size + 6)[0] if have >= size + 12 else OK, data
        raise PtpError(SILENT)

    def numbers(self, code: int, *args: int) -> list[int]:
        answer, data = self.ask(code, *args)
        if answer != OK or len(data) < 4:
            return []
        n = min(struct.unpack_from("<I", data)[0], (len(data) - 4) // 4)
        return list(struct.unpack_from(f"<{n}I", data, 4))

    def about(self, handle: int) -> dict | None:
        answer, data = self.ask(INFO, handle)
        if answer != OK or len(data) < 53:
            return None
        texts, at = [], 52
        for _ in range(3):                                 # its name, when it was taken, when it was changed
            n = data[at] if at < len(data) else 0
            texts.append(data[at + 1:at + 1 + 2 * n].decode("utf-16-le", "replace").rstrip("\0"))
            at += 1 + 2 * n
        return {"handle": handle, "folder": struct.unpack_from("<H", data, 4)[0] == FOLDER, "size": struct.unpack_from("<I", data, 8)[0],
                "name": texts[0][:80], "taken": when(texts[2]) or when(texts[1])}

    def pictures(self) -> list[dict]:
        """Every JPEG below DCIM, the newest first."""
        out, seen, waiting = [], 0, []
        for storage in self.numbers(STORAGES):
            for handle in self.numbers(HANDLES, storage, 0, 0xFFFFFFFF):
                a = self.about(handle)
                if a and a["folder"] and a["name"].upper() == "DCIM":
                    waiting.append((storage, handle, 0))
        while waiting:
            storage, folder, deep = waiting.pop()
            for handle in self.numbers(HANDLES, storage, 0, folder):
                seen += 1
                if seen > MOST_THINGS:
                    break
                a = self.about(handle)
                if a and a["folder"] and deep < 4:
                    waiting.append((storage, handle, deep + 1))
                elif a and a["name"].lower().endswith((".jpg", ".jpeg")) and 0 < a["size"] <= MOST_BYTES:
                    out.append(a)
        return sorted(out, key=lambda a: (-a["taken"], a["name"]))

    def read(self, handle: int) -> bytes:
        answer, data = self.ask(GET, handle)
        if answer != OK or not data:
            raise PtpError("That picture is not on the camera any more.")
        return data

    def close(self) -> None:
        try:
            self.ask(CLOSE)
        except PtpError:
            pass
        self.pipe.close()


def when(text: str) -> float:
    """"20261222T084622" in unix seconds, by this device's clock, or 0."""
    try:
        return time.mktime(time.strptime(text[:15], "%Y%m%dT%H%M%S"))
    except (ValueError, OverflowError):
        return 0.0


_one = threading.Lock()


def listing(port: str, pipe=Pipe) -> list[dict]:
    with _one:
        store = Store(pipe(port))
        try:
            return [{k: a[k] for k in ("name", "size", "taken")} for a in store.pictures()]
        finally:
            store.close()


def fetch(port: str, names: list[str], pipe=Pipe):
    """(name, the picture) for each of these. A handle holds for one session only, so they are looked up by name again."""
    with _one:
        store = Store(pipe(port))
        try:
            have = {a["name"]: a["handle"] for a in reversed(store.pictures())}
            for name in names:
                if name not in have:
                    raise PtpError("That picture is not on the camera any more.")
                yield name, store.read(have[name])
        finally:
            store.close()
