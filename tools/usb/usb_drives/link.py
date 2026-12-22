"""How the page's program reaches the root helper. It opens no drive itself: it asks."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path


class Refused(ValueError):
    """A sentence from the helper, said to the person as it is."""


class Down(Refused):
    """The helper does not answer."""


ASLEEP = "The part of this tool that works with drives is not answering. It may be starting: try again in a few seconds."


class Link:
    def __init__(self, path: Path | str = "/run/ddt-usb/helper.sock") -> None:
        self.path = str(path)

    def ask(self, do: str, timeout: float = 60, **m) -> dict:
        """One question. An answer to `open` holds an open file as "fd", which is the caller's to close."""
        fds: list[int] = []
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(self.path)
                s.sendall(json.dumps({"do": do, **m}).encode() + b"\n")
                raw, fds, _, _ = socket.recv_fds(s, 65536, 1)
                parts = [raw]
                while not parts[-1].endswith(b"\n"):
                    part = s.recv(262_144)
                    if not part:
                        break
                    parts.append(part)
            got = json.loads(b"".join(parts))
        except TimeoutError:
            self._drop(fds)
            raise Refused("The drive took too long to answer. Take it out and put it back in.") from None
        except (OSError, ValueError):
            self._drop(fds)
            raise Down(ASLEEP.replace("is not answering", "(its root helper) is not answering")) from None
        if not got.get("ok"):
            self._drop(fds)
            raise Refused(str(got.get("says") or "The device could not do that."))
        if fds:
            got["fd"] = fds[0]
        return got

    @staticmethod
    def _drop(fds) -> None:
        for fd in fds:
            os.close(fd)


class Direct:
    """The same questions to a helper in this program: the demo's, on made-up drives."""

    def __init__(self, helper) -> None:
        self.helper = helper

    def ask(self, do: str, timeout: float = 60, **m) -> dict:
        from .root.helper import answer
        got = answer(self.helper, json.loads(json.dumps({"do": do, **m})))
        if not got.get("ok"):
            raise Refused(got["says"])
        return got
