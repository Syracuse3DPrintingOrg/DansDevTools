"""Work on one or several devices, one after another: settings, firmware, backups.

Each step is done and then read back from the device, and the report says what it found there, not what the
device answered. Firmware stops at the first device that does not come back, so a bad release costs one device.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from benchkit import gate

from . import firmware, zones
from .kinds import DRIVERS, LABELS, POWER_ON, SETTINGS, Cannot, Refused
from .wire import NoAnswer, Trouble

log = logging.getLogger("devices")
WORDS = {"same": "Already so", "changed": "Changed", "refused": "Refused", "kept": "Did not take", "unknown": "Not confirmed", "none": "Not offered", "skipped": "Not tried"}
TONES = {"same": "", "changed": "ok", "refused": "bad", "kept": "bad", "unknown": "warn", "none": "", "skipped": "warn"}


def shown(setting: str, value, t=None) -> str:
    """A setting's value in words. A password is never one of them."""
    if value is None or value == "":
        return "Not set" if setting != "tz" else "Not known"
    if setting == "password":
        return "Set"
    if setting == "power_on":
        return POWER_ON.get(value, {"mixed": "Not the same for each output", "preset": "Starts with a preset"}.get(value, "Another way"))
    if setting == "cloud":
        return "On" if value else "Off"
    if setting == "mqtt":
        server = value.get("server") or f"{value.get('host', '')}:{value.get('port', '')}"
        return (server + (f" as {value['user']}" if value.get("user") else "")) if value["on"] else "Off"
    if setting == "address":
        return f"{value['ip']}, set by hand" if value["mode"] == "static" else "From the router"
    if setting == "tz" and isinstance(value, dict):
        return value["zone"] if value["zone"] != "99" else "Its own rules"
    if setting == "tz" and isinstance(value, int):
        return next((n for n, i in zones.WLED.items() if i == value), "Another zone")
    return str(value)


def plan(house, t, settings: dict) -> list[dict]:
    """What a set of settings would do to a device: [{id, label, was, want, state, says}]."""
    driver, v, out = DRIVERS[t.kind], t.view, []
    for s in SETTINGS:
        if s not in settings:
            continue
        row = {"id": s, "label": LABELS[s], "was": shown(s, v.get("settings", {}).get(s)) if s != "password" else {True: "Set", False: "None"}.get(v.get("password"), "Not known"),
               "want": shown(s, settings[s]), "state": "change", "says": ""}
        try:
            driver.put(v, s, settings[s])
            if s != "password" and driver.matches(v, s, settings[s]):
                # The device never shows its MQTT password, so only a working connection says that it is right.
                row["state"] = "change" if s == "mqtt" and settings[s].get("password") and v["mqtt"]["connected"] is False else "same"
        except Cannot as err:
            row.update(state="none", says=str(err))
        out.append(row)
    return out


class Job:
    """One piece of work, with a row for each device."""

    def __init__(self, kind: str, title: str, rows: list[dict]) -> None:
        self.id, self.kind, self.title = uuid.uuid4().hex[:10], kind, title
        self.rows = rows                        # {key, title, state: wait|run|ok|warn|bad|skip, says, done, steps}
        self.started, self.ended = time.time(), 0.0
        self.stopping = False
        self.says, self.tone = "", ""
        self.task: asyncio.Task | None = None

    def running(self) -> bool:
        return not self.ended

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "rows": self.rows, "running": self.running(), "stopping": self.stopping, "started": self.started, "ended": self.ended, "says": self.says, "tone": self.tone}


class Bench:
    """Runs one job at a time."""

    def __init__(self, house, releases, files) -> None:
        self.house, self.releases, self.files = house, releases, files
        self.job: Job | None = None

    def start(self, job: Job, each, stop_at_trouble: bool) -> Job:
        if self.job and self.job.running():
            raise Refused(f"{self.job.title} is still going on. Wait for it, or stop it.")
        self.job = job
        job.task = asyncio.get_running_loop().create_task(self._run(job, each, stop_at_trouble))
        return job

    def stop(self) -> None:
        if self.job and self.job.running():
            self.job.stopping = True            # after the device it is at: half an update is worse than one more

    async def _run(self, job: Job, each, stop_at_trouble: bool) -> None:
        halted = ""
        try:
            for row in job.rows:
                if halted or job.stopping:
                    row.update(state="skip", says=halted or "Stopped before this one.")
                    continue
                t = self.house.get(row["key"])
                row.update(state="run", says="Starting", at=time.time())
                try:
                    if not t:
                        raise Trouble("It is not in the list any more.")
                    await each(t, row)
                    if row["state"] == "run":
                        row["state"] = "ok"
                except (Trouble, Cannot, Refused) as err:
                    row.update(state="bad", says=str(err))
                except gate.WritesOff:
                    row.update(state="bad", says="Changes were turned off for this tool, so it stopped.")
                    halted = "Not tried: changes are off."
                except Exception:  # noqa: BLE001
                    log.exception("work on a device stopped early")
                    row.update(state="bad", says="Something in this tool went wrong here. The device may be half done: look at it.")
                row["done"] = None
                if row["state"] == "bad" and stop_at_trouble and not halted:
                    halted = f"Not tried, because {row['title']} did not go well."
                self.house.changed()
        finally:
            job.ended = time.time()
            good, bad = sum(r["state"] == "ok" for r in job.rows), sum(r["state"] in ("bad", "warn") for r in job.rows)
            left = sum(r["state"] == "skip" for r in job.rows)
            job.tone = "bad" if any(r["state"] == "bad" for r in job.rows) else "warn" if bad or left else "ok"
            words = {"setup": "set up", "update": "updated", "backup": "backed up", "restore": "restored"}[job.kind]
            job.says = ", ".join(filter(None, (f"{good} of {len(job.rows)} {words}" if len(job.rows) > 1 else f"{job.rows[0]['title']} is {words}" if good else f"{job.rows[0]['title']} is not {words}",
                                               f"{bad} to look at" if bad and len(job.rows) > 1 else "", f"{left} not tried" if left else ""))) + "."

    # Settings -----------------------------------------------------------------------------------------------

    def setup(self, wants: dict[str, dict]) -> Job:
        """wants: {key: {setting: value}}. A setting named update brings the newest firmware first."""
        rows = [{"key": k, "title": self.house.title(self.house.get(k)), "state": "wait", "says": "", "steps": []} for k in wants]

        async def each(t, row):
            await self._apply(t, dict(wants[row["key"]]), row)
        return self.start(Job("setup", "Setting up", rows), each, stop_at_trouble=False)

    async def _apply(self, t, want: dict, row: dict) -> None:
        house, driver = self.house, DRIVERS[t.kind]
        steps = row["steps"]

        def step(setting: str, state: str, says: str = "", was: str = "", now: str = "") -> None:
            steps.append({"id": setting, "label": LABELS.get(setting, "Firmware"), "state": state, "word": WORDS[state], "tone": TONES[state], "says": says, "was": was, "now": now})
        row["says"] = "Reading it"
        t = await house.look(t, deep=True)
        row["key"] = t.key
        if t.error:
            raise Trouble(t.error)
        if want.pop("update", False):
            newer, was = house.newest(t), t.view["firmware"]
            if not newer:
                step("update", "same", was=was, now=was)
            else:
                try:
                    now = await self._update(t, row, None)
                    step("update", "changed", was=was, now=now)
                except (Cannot, Refused) as err:
                    step("update", "refused" if isinstance(err, Refused) else "none", str(err), was=was)
                t = house.get(row["key"]) or t
        before = plan(house, t, want)
        waiting, restart = [], False
        for p in before:
            s = p["id"]
            if p["state"] in ("none", "same"):
                step(s, p["state"], p["says"], was=p["was"], now=p["was"] if p["state"] == "same" else "")
                continue
            row["says"] = f"Setting {p['label'].lower()}"
            if s == "address":
                continue                        # after everything else, and after a restart that the others need
            try:
                for ask in driver.put(t.view, s, want[s]):
                    driver.check(await house.door.change(t, ask))
                waiting.append(p)
                restart = restart or driver.after(s)
                if s == "password":             # from here on it asks for the one it was just given
                    t.wrong = False
                    house.door.vault.set(f"{t.key}:web", t.at.origin, want[s])
            except (Refused, Cannot) as err:
                step(s, "refused", str(err), was=p["was"])
            except NoAnswer as err:             # Tasmota restarts by itself after an MQTT change, sometimes before it answers
                if t.kind == "tasmota" and s == "mqtt":
                    waiting.append(p)
                else:
                    step(s, "refused", str(err), was=p["was"])
        if restart:
            t = await self._restart(t, row)
        elif waiting:
            await asyncio.sleep(house.pace / 3)
        if any(p["id"] == "mqtt" for p in waiting) and t.kind == "tasmota":
            await house.back(t, seconds=60)
        address = next((p for p in before if p["id"] == "address" and p["state"] == "change"), None)
        if waiting:
            row["says"] = "Reading it back"
            t = await house.look(t, deep=True)
            if t.error:
                raise Trouble("Its settings were sent, but it does not answer now. " + t.error)
            for p in waiting:
                s = p["id"]
                is_so = driver.matches(t.view, s, want[s])
                now = shown(s, t.view["settings"].get(s)) if s != "password" else {True: "Set", False: "None"}.get(t.view["password"], "Not known")
                if is_so:
                    step(s, "changed", was=p["was"], now=now)
                elif is_so is None:
                    step(s, "unknown", "The device took it, and has no way to show it.", was=p["was"])
                else:
                    if s == "password":
                        house.door.vault.forget(f"{t.key}:web")
                    step(s, "kept", "The device said yes, and still has the old setting.", was=p["was"], now=now)
        if address:
            await self._move(t, row, want["address"], address, step)
        row["title"] = house.title(house.get(row["key"]) or t)
        steps.sort(key=lambda x: (("update",) + SETTINGS).index(x["id"]))
        wrong = [x for x in steps if x["tone"] in ("bad", "warn")]
        done = sum(x["state"] == "changed" for x in steps)
        row.update(state="bad" if any(x["tone"] == "bad" for x in wrong) else "warn" if wrong else "ok",
                   says=f"{done} setting{'s' if done != 1 else ''} changed" + (f", {len(wrong)} not" if wrong else "") if done or wrong else "Everything was so already")

    async def _restart(self, t, row: dict):
        house, driver = self.house, DRIVERS[t.kind]
        row["says"] = "Restarting it"
        went = t.expected = time.time()
        driver.check(await house.door.change(t, driver.restart(t.view)))
        row["says"] = "Waiting for it to come back"
        if not await house.back(t, seconds=90, went=went):
            raise Trouble("It was restarted and has not come back. Check its power and its Wi-Fi.")
        return house.get(t.key) or t

    async def _move(self, t, row: dict, want: dict, p: dict, step) -> None:
        """Gives a device another address, and finds it there."""
        house, driver, old, had = self.house, DRIVERS[t.kind], t.at, t.key
        row["says"] = f"Moving it to {want['ip']}" if want["mode"] == "static" else "Giving its address back to the router"
        went = time.time()
        try:
            for ask in driver.put(t.view, "address", want):
                try:
                    driver.check(await house.door.change(t, ask))
                except NoAnswer:                # it can be gone before it answers
                    break
            if driver.after("address"):
                t.expected = went = time.time()
                try:
                    driver.check(await house.door.change(t, driver.restart(t.view)))
                except NoAnswer:
                    pass
        except (Refused, Cannot) as err:
            step("address", "refused", str(err), was=p["was"])
            return
        row["says"] = "Waiting for it at its new address"
        secrets = {n: house.door.vault.get(f"{t.key}:{n}", old.origin) for n in ("web", "ota")}
        # It is the same device under a new address, by this tool's own doing: its passwords go along.
        new = f"http://{want.get('ip', old.ip)}:80"
        for n, s in secrets.items():
            if s and want["mode"] == "static":
                house.door.vault.move(f"{t.key}:{n}", new)
        back = await house.back(t, want.get("ip", ""), 90, went=went if driver.after("address") else 0.0)
        t = house.get(had) or t
        if not back:
            for n, s in secrets.items():
                if s:
                    house.door.vault.move(f"{t.key}:{n}", old.origin)
            t = await house.look(t, deep=True)
            back = not t.error
            step("address", "kept", f"It did not show up at {want['ip']}. " + ("It still answers at its old address." if back else "It does not answer at its old address either. Search for it, or restart it.")
                 if want["mode"] == "static" else "It has not shown up again. Search for it.", was=p["was"])
        else:
            step("address", "changed" if driver.matches(t.view, "address", want) is not False else "kept", was=p["was"], now=shown("address", want))

    # Firmware ------------------------------------------------------------------------------------------------

    def update(self, keys: list[str], file: str = "") -> Job:
        rows = [{"key": k, "title": self.house.title(self.house.get(k)), "state": "wait", "says": "", "steps": [], "was": self.house.get(k).view.get("firmware", "")} for k in keys]

        async def each(t, row):
            t = await self.house.look(t, deep=True)
            if t.error:
                raise Trouble(t.error)
            data = await asyncio.to_thread(self.files.read, file) if file else None
            if data:
                firmware.suits(firmware.read(file, data), t)
            now = await self._update(t, row, (file, data) if file else None)
            row["now"], row["says"] = now, f"Now {now}" if now and now != row["was"] else "Updated. Its version number is the same."
        return self.start(Job("update", "Updating firmware", rows), each, stop_at_trouble=True)

    async def _update(self, t, row: dict, file: tuple[str, bytes] | None) -> str:
        """Puts firmware on one device and waits for it to come back with it. Returns its version."""
        house, driver, was = self.house, DRIVERS[t.kind], t.view["firmware"]
        want = "" if file else house.newest(t)
        if not file and t.kind == "wled":
            if not t.view["update"]["online"]:
                raise Cannot(t.view["update"]["how"])
            row["says"] = "Fetching the firmware"
            file = await self.releases.wled(t.view["release"])
        went = t.expected = time.time()
        if file:
            row["says"] = "Sending the firmware"

            def told(done: int, of: int) -> None:
                row["done"] = round(done / of, 3)
            try:
                for ask in driver.upload(t.view, t, *file):
                    driver.check(await house.door.change(t, ask, told if ask.body else None))
            except NoAnswer:
                if row.get("done") != 1:        # with the whole file there, some restart before they answer
                    raise
            row["done"] = None
        else:
            row["says"] = "Told to fetch its firmware"
            driver.check(await house.door.change(t, driver.update(t.view)))
        row["says"] = "Installing and restarting. Leave it on power."
        if t.kind == "esphome":                 # it may have no uptime to tell a restart by
            await asyncio.sleep(house.pace * 4)
        key, end, first = t.key, time.monotonic() + self.patience, 0.0
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise Trouble("It still answers, but it has not installed the firmware. It may not reach the place it fetches it from." if not t.error else
                              "It has not come back. Check that it has power, wait a few minutes and look at it again before trying anything else.")
            back = await house.back(t, seconds=min(30.0, left), went=went)
            t = house.get(key) or t
            t.expected = time.time()
            if not back or t.view.get("variant") == "minimal":  # Tasmota's small chips go by way of a minimal build
                continue
            if t.locked or file and not want or t.view.get("firmware") != was:
                break
            # Back with the old version. Some restart once more, so it gets a moment.
            first = first or time.monotonic()
            if time.monotonic() - first > self.patience / 6 and t.view.get("uptime") is not None:
                raise Trouble(f"It came back with the old firmware, {was}. The update did not take.")
        if t.locked:
            raise Trouble("It is back, and asks for a password that this tool does not have.")
        if t.kind == "esphome":
            await house.introduce(t)            # its version is in its introduction, not on its page
            t = await house.look(house.get(key) or t, deep=True)
        t.flashed = time.strftime("%Y-%m-%d")
        house.save(t)
        return t.view.get("firmware", "")

    patience = 300.0

    # Backups ---------------------------------------------------------------------------------------------------

    async def save(self, t) -> int:
        """A device's configuration, kept here."""
        config = await DRIVERS[t.kind].backup(self.house.door, t)
        return self.house.store.add_backup(t.key, {"kind": t.kind, "title": self.house.title(t), "model": t.view.get("model", ""), "firmware": t.view.get("firmware", ""), "ip": t.ip}, config)

    def backup(self, keys: list[str]) -> Job:
        rows = [{"key": k, "title": self.house.title(self.house.get(k)), "state": "wait", "says": "", "steps": []} for k in keys]

        async def each(t, row):
            row["says"] = "Reading its configuration"
            await self.save(t)
            row["says"] = "Saved"
        return self.start(Job("backup", "Backing up", rows), each, stop_at_trouble=False)

    def restore(self, t, saved: dict) -> Job:
        rows = [{"key": t.key, "title": self.house.title(t), "state": "wait", "says": "", "steps": []}]

        async def each(t, row):
            house, driver = self.house, DRIVERS[t.kind]
            t = await house.look(t, deep=True)
            if t.error:
                raise Trouble(t.error)
            row["says"] = "Saving how it is now"
            await self.save(t)
            asks, left = driver.restore(t.view, saved["config"])
            wrong = []
            went = t.expected = time.time()
            for n, ask in enumerate(asks):
                row.update(says=f"Putting back {ask.says}", done=round(n / len(asks), 3))
                try:
                    driver.check(await house.door.change(t, ask))
                except Refused as err:
                    wrong.append(f"{ask.says}: {err}")
            row["done"] = None
            whole = t.view["restore"] == "whole"
            if whole or t.view["restart"] and t.kind != "esphome":
                if not whole:
                    t = await self._restart(t, row)
                elif not await house.back(t, seconds=120, went=went):
                    raise Trouble("Its configuration was sent and it has not come back. It may have another address now: search for it.")
            t = await house.look(house.get(row["key"]) or t, deep=True)
            if t.error:
                raise Trouble("Its configuration was sent, but it does not answer now. " + t.error)
            now = await driver.backup(house.door, t)
            row["steps"] = [{"id": "left", "label": "Left Alone", "state": "none", "word": "", "tone": "", "says": x, "was": "", "now": ""} for x in left]
            different = [d for d in differences(saved["config"], now) if not d["quiet"]]
            row.update(state="warn" if wrong else "ok", says="; ".join(wrong)[:300] if wrong else "It is as it was saved" if not different else f"Put back. {len(different)} setting{'s' if len(different) != 1 else ''} still differ{'s' if len(different) == 1 else ''}, which Compare shows.")
        return self.start(Job("restore", "Restoring", rows), each, stop_at_trouble=True)


# Comparing ----------------------------------------------------------------------------------------------------

QUIET = {"cfg_rev", "kvs_rev", "schedule_rev", "webhook_rev", "uptime", "time", "unixtime", "SaveCount", "BootCount", "Uptime", "StartupUTC", "RestartReason", "Heap", "MqttCount", "file", "fw_id", "Sunrise",
         "Sunset", "ip", "connected", "LinkCount", "Downtime", "BCResetTime", "SaveAddress"}


def differences(a, b, path: str = "") -> list[dict]:
    """Where two configurations differ: [{where, a, b, quiet}]. Quiet ones change by themselves."""
    out: list[dict] = []

    def walk(x, y, at: tuple) -> None:
        if len(out) > 400:
            return
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted({*x, *y}, key=str):
                walk(x.get(k), y.get(k), (*at, str(k)))
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y) and any(isinstance(i, (dict, list)) for i in x):
            for i, (p, q) in enumerate(zip(x, y)):
                walk(p, q, (*at, str(i + 1)))
        elif x != y:
            out.append({"where": " \u203a ".join(at), "a": _short(x), "b": _short(y), "quiet": bool(at) and at[-1] in QUIET})
    walk(a, b, ())
    return out


def _short(x) -> str:
    if x is None:
        return "Nothing"
    if isinstance(x, bool):
        return "On" if x else "Off"
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return (s[:117] + "...") if len(s) > 120 else s or "Empty"
