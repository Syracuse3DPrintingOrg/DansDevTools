"""What is on this device: the tools, the keys they offer, and what the screen shows. For the deck and for the editor.

One thread asks. Nobody waits for it: a tool that takes its time leaves the others and the deck alone. The keys of a
tool are asked for every second while somebody has said that they matter (want), and otherwise not at all."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .layout import Now
from .links import Device, LinkError

log = logging.getLogger("stream_deck")
TOOLS_EVERY, KEYS_EVERY, SCREEN_EVERY, WANTED_FOR = 5.0, 1.0, 0.5, 6.0


class World:
    def __init__(self, device: Device | None = None) -> None:
        self.device = device or Device()
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="deck-http")
        self.tools: list[dict] = []
        self.offers: dict[str, dict | None] = {}
        self.asked: dict[str, float] = {}            # when each was asked last
        self.asking: set[str] = set()
        self.wanted: dict[str, float] = {}           # until when each tool's keys matter
        self.screen: tuple[str, int] | None = None
        self.screen_off = False
        self.stopping, self.changed = threading.Event(), threading.Event()
        self.thread: threading.Thread | None = None
        self.tools_at = 0.0
        self.on_tools = lambda names, anew: False     # called on a thread of its own after each look at the tools

    def start(self) -> "World":
        self.thread = threading.Thread(target=self._run, name="deck-world", daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.stopping.set()
        if self.thread:
            self.thread.join(3)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _run(self) -> None:
        last_screen = 0.0
        while not self.stopping.wait(0.1):
            now = time.monotonic()
            try:
                if now - self.tools_at > TOOLS_EVERY:
                    self.look()
                if self.device.launcher and now - last_screen > SCREEN_EVERY:
                    last_screen = now
                    shown = self.device.screen()
                    if shown is not None and shown != self.screen:
                        self.screen = shown
                        self.changed.set()
                for name in [n for n, until in list(self.wanted.items()) if until > now]:
                    if now - self.asked.get(name, 0) > KEYS_EVERY:
                        self.ask(name)
            except Exception:
                log.exception("while looking at the device")

    def look(self) -> None:
        """The list of tools, now."""
        tools = self.device.tools()
        with self.lock:
            was, self.tools, self.tools_at = [t["name"] for t in self.tools], tools, time.monotonic()
            self.offers = {n: o for n, o in self.offers.items() if any(t["name"] == n and t["deck"] for t in tools)}
        names = [t["name"] for t in tools]

        def tell():
            if self.on_tools(names, was != names):
                self.changed.set()
        try:
            self.pool.submit(tell)
        except RuntimeError:                         # stopping
            pass

    def want(self, names) -> None:
        until = time.monotonic() + WANTED_FOR
        for name in names:
            self.wanted[name] = until

    def want_all(self) -> None:
        self.want([t["name"] for t in self.tools if t["deck"]])

    def ask(self, name: str) -> None:
        """Ask a tool for its keys, on a thread of its own. Not again while it has not answered."""
        with self.lock:
            tool = next((t for t in self.tools if t["name"] == name and t["deck"]), None)
            if tool is None or name in self.asking or self.stopping.is_set():
                return
            self.asking.add(name)
            self.asked[name] = time.monotonic()
        try:
            self.pool.submit(self._ask, tool)
        except RuntimeError:                         # stopping
            self.asking.discard(name)

    def _ask(self, tool: dict) -> None:
        try:
            answer = self.device.keys(tool)
        finally:
            self.asking.discard(tool["name"])
        with self.lock:
            if self.offers.get(tool["name"]) != answer:
                self.offers[tool["name"]] = answer
                self.changed.set()
            self.offers.setdefault(tool["name"], answer)

    def press(self, name: str, key: str) -> str:
        """Press a tool's key and read its keys again, so that what is drawn next is what came of it. A short note, or ""."""
        tool = next((t for t in self.tools if t["name"] == name), None)
        if tool is None:
            return "Not here"
        try:
            note = self.device.press(tool, key)
        except LinkError as err:
            note = str(err)
        answer = self.device.keys(tool)
        with self.lock:
            self.offers[name], self.asked[name] = answer, time.monotonic()
        return note

    def now(self) -> Now:
        with self.lock:
            return Now(list(self.tools), dict(self.offers), self.screen[0] if self.screen else "", self.screen_off, time.time())
