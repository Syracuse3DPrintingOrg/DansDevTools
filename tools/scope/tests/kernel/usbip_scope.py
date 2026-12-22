"""The pretend 6022 as a USB device that a Linux kernel believes in, for trying usbfs.py on the real thing.

vhci_hcd is the kernel's half of USB/IP: it takes a socket and treats what speaks at its other end as a device on a USB port
(Documentation/usb/usbip_protocol.rst). Here that is oscilloscope.fake. It needs root, so it runs in a throwaway virtual
machine: see run.sh."""

import errno
import socket
import struct
import threading
import time

import numpy as np

from oscilloscope import hantek
from oscilloscope.usbfs import UsbError

VHCI = "/sys/devices/platform/vhci_hcd.0/"


def descriptors(entry):
    device = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x200, 255, 255, 255, 64, entry.vid, entry.pid, entry.version, 1, 2, 3, 1)
    config = (struct.pack("<BBHBBBBB", 9, 2, 25, 1, 1, 0, 0x80, 55) + struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 1, 255, 0, 0, 0) +
              struct.pack("<BBBBHB", 7, 5, hantek.ENDPOINT, 2, 512, 0))
    qualifier = struct.pack("<BBHBBBBBB", 10, 6, 0x200, 0, 0, 0, 64, 1, 0)
    texts = [struct.pack("<BBH", 4, 3, 0x409)] + [struct.pack("<BB", 2 + 2 * len(s), 3) + s.encode("utf-16-le") for s in ("sigrok", "fx2lafw", entry.serial or "none")]
    return {1: device, 2: config, 6: qualifier}, texts


class Plug:
    """Keeps the bus's scope plugged into a port, through its coming back with firmware, until pull()."""

    def __init__(self, bus, port=0):
        self.bus, self.port, self.pulled, self.sock = bus, port, False, None
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.pulled:
            there = self.bus.list()
            if there:
                self.session(there[0])
            time.sleep(0.05)

    def session(self, entry):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with open(VHCI + "attach", "w") as f:
            f.write(f"{self.port} {theirs.fileno()} {1 << 16 | self.bus.number} 3")
        theirs.close()
        self.sock, dev = ours, self.bus.open(entry)
        kinds, texts = descriptors(entry)
        writing, waiting, over = threading.Lock(), {}, threading.Event()

        def reply(seq, status, data=b"", length=None):
            with writing:
                ours.sendall(struct.pack(">IIIIIiiiii8x", 3, seq, 0, 0, 0, status, len(data) if length is None else length, 0, 0, 0) + data)

        def deliver():
            while not over.is_set():
                try:
                    for seq, n in dev.reap(0.05):
                        room = waiting.pop(seq, None)
                        if room is not None:
                            reply(seq, 0, room[:n].tobytes())
                except (UsbError, OSError):
                    return

        def read(n):
            out = b""
            while len(out) < n:
                more = ours.recv(n - len(out))
                if not more:
                    raise EOFError
                out += more
            return out

        def control(seq, setup, data):
            kind, request, value, _, size = struct.unpack("<BBHHH", setup)
            if kind == 0x40:
                dev.control(request, value, data)
                reply(seq, 0, length=len(data))
                if dev.pulled:
                    raise EOFError            # it left to come back with its firmware
            elif kind & 0x60:
                raise UsbError(errno.EPIPE, "stall")
            elif request == 6:                # GET_DESCRIPTOR
                which, i = value >> 8, value & 255
                body = (texts[i] if i < len(texts) else None) if which == 3 else kinds.get(which)
                if body is None:
                    raise UsbError(errno.EPIPE, "stall")
                reply(seq, 0, body[:size])
            else:
                reply(seq, 0, b"\0\0" if request == 0 else b"")
        threading.Thread(target=deliver, daemon=True).start()
        try:
            while True:
                head = read(48)
                command, seq, _, way, endpoint = struct.unpack(">IIIII", head[:20])
                length = struct.unpack(">i", head[24:28])[0]
                if command == 2:              # take back a request
                    victim = struct.unpack(">I", head[20:24])[0]
                    was = waiting.pop(victim, None)
                    for r in [r for r in dev.flying if r.tag == victim]:
                        dev.flying.remove(r)
                    with writing:
                        ours.sendall(struct.pack(">IIIIIi24x", 4, seq, 0, 0, 0, -errno.ECONNRESET if was is not None else 0))
                elif endpoint == 0:
                    data = read(length) if way == 0 and length else b""
                    try:
                        control(seq, head[40:48], data)
                    except UsbError:
                        reply(seq, -errno.EPIPE)
                else:
                    waiting[seq] = np.zeros(length, np.uint8)
                    dev.queue(seq, waiting[seq], hantek.ENDPOINT)
        except (EOFError, OSError, UsbError):
            pass
        over.set()
        dev.closed = True
        try:
            with open(VHCI + "detach", "w") as f:
                f.write(str(self.port))
        except OSError:
            pass                              # the kernel had noticed already
        ours.close()

    def pull(self):
        self.pulled = True
        self.bus.unplug()
        self.sock.shutdown(socket.SHUT_RDWR)
