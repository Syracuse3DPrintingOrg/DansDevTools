"""One WebSocket to Home Assistant: the states of the entities a tool names, kept current, and service calls.

Home Assistant's subscribe_entities sends the full state of each entity asked
for, then only what changes, in its compressed form:

    {"a": {entity: {"s": state, "a": attributes, "lc": changed, "lu": updated}}}   added
    {"c": {entity: {"+": {...the same keys...}, "-": {"a": [attribute names]}}}}   changed
    {"r": [entity, ...]}                                                         removed

Times are seconds since 1970. A missing "lu" means it equals "lc".
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

log = logging.getLogger("benchkit.ha")

# The attributes the page uses. Everything else stays on the server side of the socket.
KEEP = ("friendly_name", "unit_of_measurement", "device_class", "brightness", "supported_color_modes",
        "color_mode", "rgb_color", "color_temp_kelvin", "min_color_temp_kelvin", "max_color_temp_kelvin",
        "finishes_at", "remaining", "duration", "min", "max", "step", "last_triggered", "options",
        "percentage", "restore", "icon")


def slim(state: dict) -> dict:
    a = state.get("a") or {}
    return {"s": state.get("s"), "a": {k: a[k] for k in KEEP if k in a}, "lc": state.get("lc")}


def apply(states: dict[str, dict], message: dict) -> dict[str, dict | None]:
    """Fold one subscribe_entities event into states. Returns what changed: entity -> slim state, or None if removed."""
    changed: dict[str, dict | None] = {}
    for entity, st in (message.get("a") or {}).items():
        states[entity] = {"s": st.get("s"), "a": dict(st.get("a") or {}), "lc": st.get("lc"),
                          "lu": st.get("lu", st.get("lc"))}
        changed[entity] = slim(states[entity])
    for entity, diff in (message.get("c") or {}).items():
        cur = states.get(entity)
        if cur is None:
            continue
        plus = diff.get("+") or {}
        if "s" in plus:
            cur["s"] = plus["s"]
        if "lc" in plus:
            cur["lc"] = cur["lu"] = plus["lc"]
        elif "lu" in plus:
            cur["lu"] = plus["lu"]
        if "a" in plus:
            cur["a"].update(plus["a"])
        for name in (diff.get("-") or {}).get("a", []):
            cur["a"].pop(name, None)
        changed[entity] = slim(cur)
    for entity in message.get("r") or []:
        states.pop(entity, None)
        changed[entity] = None
    return changed


class CallError(RuntimeError):
    pass


class HomeAssistant:
    """Keeps one connection open, reconnecting with a backoff, and hands every change to on_change."""

    def __init__(self, url: str, token: str, entity_ids: list[str],
                 on_change: Callable[[dict[str, dict | None]], Awaitable[None] | None],
                 on_status: Callable[[dict], Awaitable[None] | None] | None = None) -> None:
        self.ws_url = url.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/api/websocket"
        self.token = token
        self.entity_ids = entity_ids
        self.on_change = on_change
        self.on_status = on_status
        self.states: dict[str, dict] = {}
        self.status = {"connected": False, "error": "Not connected yet", "since": time.time(), "version": ""}
        self._ws = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._task: asyncio.Task | None = None
        self._stopping = False

    # Lifecycle -----------------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        self._stopping = True
        if self._ws is not None:
            await self._ws.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _set_status(self, connected: bool, error: str = "", version: str = "") -> None:
        if self.status["connected"] == connected and self.status["error"] == error:
            return
        self.status = {"connected": connected, "error": error, "since": time.time(),
                       "version": version or self.status.get("version", "")}
        if self.on_status:
            result = self.on_status(dict(self.status))
            if asyncio.iscoroutine(result):
                await result

    async def _emit(self, changed: dict) -> None:
        if changed:
            result = self.on_change(changed)
            if asyncio.iscoroutine(result):
                await result

    async def _run(self) -> None:
        delay = 1.0
        while not self._stopping:
            try:
                await self._session()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except PermissionError as err:
                await self._set_status(False, str(err))
                delay = 60.0
            except (OSError, WebSocketException, asyncio.TimeoutError, ValueError) as err:
                await self._set_status(False, f"Cannot reach Home Assistant: {err.__class__.__name__}: {err}"[:200])
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(CallError("The connection to Home Assistant dropped"))
            self._pending.clear()
            self._ws = None
            if self._stopping:
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    async def _session(self) -> None:
        if not self.token:
            raise PermissionError("No Home Assistant token. Set the tool's ha-token secret.")
        async with connect(self.ws_url, max_size=16 * 2**20, open_timeout=10, ping_interval=20,
                           ping_timeout=20, close_timeout=2) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if hello.get("type") != "auth_required":
                raise ValueError("this is not Home Assistant's WebSocket API")
            await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            auth = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if auth.get("type") != "auth_ok":
                raise PermissionError("Home Assistant refused the token (ha-token). Make a new long-lived token.")
            self._ws, self._id = ws, 1
            await ws.send(json.dumps({"id": 1, "type": "subscribe_entities", "entity_ids": self.entity_ids}))
            # States from the last connection may be stale: start again from what this one sends.
            stale = set(self.states)
            self.states.clear()
            first = True
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "event" and msg.get("id") == 1:
                    changed = apply(self.states, msg.get("event") or {})
                    if first:
                        first = False
                        for gone in stale - set(self.states):
                            changed[gone] = None
                        await self._set_status(True, "", auth.get("ha_version", ""))
                    await self._emit(changed)
                elif msg.get("type") == "result":
                    if msg.get("id") == 1 and not msg.get("success"):
                        raise ValueError(f"subscribe_entities failed: {msg.get('error')}")
                    fut = self._pending.pop(msg.get("id"), None)
                    if fut and not fut.done():
                        if msg.get("success"):
                            fut.set_result(msg.get("result"))
                        else:
                            err = msg.get("error") or {}
                            fut.set_exception(CallError(str(err.get("message") or err.get("code") or "refused")))

    # Calls ------------------------------------------------------------------------

    async def ask(self, payload: dict, timeout: float = 8.0):
        """Send one command on the open socket and wait for its result."""
        ws = self._ws
        if ws is None:
            raise CallError("Home Assistant is not connected")
        self._id += 1
        msg_id = self._id
        fut = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        await ws.send(json.dumps({"id": msg_id, **payload}))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise CallError("Home Assistant did not answer in time") from None
        finally:
            self._pending.pop(msg_id, None)

    async def call(self, domain: str, service: str, entity_id: str | list[str], data: dict | None = None,
                   timeout: float = 8.0):
        return await self.ask({"type": "call_service", "domain": domain, "service": service,
                               "target": {"entity_id": entity_id}, "service_data": data or {}}, timeout)

    async def known(self, entity_ids: list[str]) -> set[str]:
        """Which of these entities Home Assistant has, from one get_states."""
        states = await self.ask({"type": "get_states"}, 20)
        wanted = set(entity_ids)
        return {s["entity_id"] for s in states or [] if s.get("entity_id") in wanted}
