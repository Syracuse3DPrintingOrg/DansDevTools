"""Passwords and tokens, each kept for the address it was given for and sent to no other.

An address is an origin: scheme, host and port (channels.origin). Anybody who
can open the page can change where a source is read from, so a secret cannot
simply follow the source: it would go to whatever address was typed last.

- One typed on the device's screen belongs to the address it was typed for.
  The same password for two plugs is typed twice.
- One DDT put in /etc/ddt comes without an address. It belongs to the first
  address it works with, and to that one from then on.
- The first start with this file binds what is stored to the addresses the
  channels have then, so an install from before it goes on working.

secrets.json, mode 600: {"format", "typed": {name: {origin: value}},
"device": {name: [origins]}}. The DDT secrets stay in their own files.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

from benchkit import web

from .channels import SECRETS, origin, write_json
from .settings import TOOL, SettingsError

log = logging.getLogger("power_monitor")
FORMAT = "power-monitor-secrets/2"
NAMES = tuple(sorted(set(SECRETS.values())))


class KeptElsewhere(RuntimeError):
    """The device wants a secret, and the one here belongs to another address."""

    def __init__(self, name: str) -> None:
        super().__init__(f"The {'token' if name == 'ha-token' else 'password'} on this device was given for another address "
                         "and is not sent to this one. Type it again for this address on the device's screen")


def wanted(err: Exception) -> bool:
    """Whether a source failed for want of a password or a token."""
    return bool(re.search(r"\(401\)|Need user|No Home Assistant token", str(err)))


class Vault:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.typed: dict[str, dict[str, str]] = {}
        self.device: dict[str, list[str]] = {}
        self.trying: dict[str, str] = {}         # an address a DDT secret without one is being tried on
        self.flat: dict[str, str] = {}           # from the format before: values without an address
        self.settled = False
        try:
            raw = json.loads(path.read_text()[:1_000_000])
        except FileNotFoundError:
            return
        except (OSError, ValueError) as err:     # what is not known is not guessed: the secrets are asked for again
            log.warning("%s could not be read, so no stored secret has an address: %s", path.name, type(err).__name__)
            self.settled = True
            return
        if not isinstance(raw, dict) or raw.get("format") != FORMAT:
            self.flat = {k: v for k, v in raw.items() if k in NAMES and isinstance(v, str)} if isinstance(raw, dict) else {}
            return
        self.settled = True
        for name in NAMES:
            typed, device = (raw.get(k) if isinstance(raw.get(k), dict) else {} for k in ("typed", "device"))
            if isinstance(typed.get(name), dict):
                self.typed[name] = {o: v for o, v in typed[name].items() if isinstance(v, str)}
            if isinstance(device.get(name), list):
                self.device[name] = [o for o in device[name] if isinstance(o, str)]

    def _save(self) -> None:
        write_json(self.path, {"format": FORMAT, "typed": self.typed, "device": self.device})

    def settle(self, channels: list[dict]) -> None:
        """The first start: bind what is stored to the addresses its channels have now. Never again after that."""
        with self.lock:
            if self.settled:
                return
            for name in NAMES:
                now = list(dict.fromkeys(origin(c) for c in channels if SECRETS.get(c["type"]) == name))
                if name in self.flat and now:
                    self.typed[name] = {at: self.flat[name] for at in now}
                if web.secret(TOOL, name) and now:
                    self.device[name] = now
            self.flat, self.settled = {}, True
            self._save()

    # Which one an address gets -------------------------------------------------------------

    def get(self, name: str, at: str) -> str:
        """The secret that belongs to an address, or nothing."""
        with self.lock:
            if not at:
                return ""
            return self.typed.get(name, {}).get(at) or (web.secret(TOOL, name) if at in self.device.get(name, []) else "")

    def elsewhere(self, name: str, at: str) -> list[str]:
        """The addresses a secret is kept for, when this is not one of them."""
        with self.lock:
            if self.get(name, at):
                return []
            return sorted({*self.typed.get(name, {}), *(self.device.get(name, []) if web.secret(TOOL, name) else [])})

    def first(self, name: str, at: str) -> str:
        """The secret DDT set, while it belongs to no address. One address at a time may try it: worked or release ends that."""
        with self.lock:
            value = web.secret(TOOL, name) if at and self.settled and not self.device.get(name) else ""
            if not value or self.trying.get(name, at) != at:
                return ""
            self.trying[name] = at
            return value

    def worked(self, name: str, at: str) -> None:
        with self.lock:
            if self.trying.get(name) != at:
                return
            del self.trying[name]
            if not self.device.get(name):
                self.device[name] = [at]
                self._save()

    def release(self, name: str, at: str) -> None:
        with self.lock:
            if self.trying.get(name) == at:
                del self.trying[name]

    def use(self, name: str, at: str, ask):
        """ask(secret) with the one kept for an address. Without one it is asked with "" first, so a device that
        wants no password is never sent one."""
        key = self.get(name, at)
        try:
            return ask(key)
        except Exception as err:
            if key or not wanted(err):
                raise
            reason = err
        key = self.first(name, at)
        if key:
            try:
                got = ask(key)
            except Exception:
                self.release(name, at)
                raise
            self.worked(name, at)
            return got
        if self.elsewhere(name, at):
            raise KeptElsewhere(name) from reason
        raise reason

    # What a person does ----------------------------------------------------------------------

    def set(self, name: str, at: str, value: str) -> None:
        """Keep one for an address, or forget it when the value is blank."""
        if name not in NAMES:
            raise SettingsError("That is not a password this tool uses.")
        if not at:
            raise SettingsError("Say which address it is for.")
        if not isinstance(value, str) or len(value) > 4096 or re.search(r"[\x00-\x1f]", value.strip()):
            raise SettingsError("A password or token is one line of text.")
        with self.lock:
            kept = {o: v for o, v in self.typed.get(name, {}).items() if o != at}
            if value.strip():
                if len(kept) >= 100:
                    raise SettingsError("A hundred addresses is the most.")
                kept[at] = value.strip()
            self.typed[name] = kept
            self._save()

    def state(self) -> dict:
        """Where each is stored, never what it is: on this device by DDT, typed on its screen, or nowhere."""
        with self.lock:
            return {n: "screen" if self.typed.get(n) else "device" if web.secret(TOOL, n) else "" for n in NAMES}


class NoVault:
    """For a driver made without one: it has no secrets, so it sends none."""

    def get(self, name: str, at: str) -> str:
        return ""

    first = get

    def elsewhere(self, name: str, at: str) -> list[str]:
        return []

    def worked(self, name: str, at: str) -> None:
        pass

    release = worked

    def use(self, name: str, at: str, ask):
        return ask("")
