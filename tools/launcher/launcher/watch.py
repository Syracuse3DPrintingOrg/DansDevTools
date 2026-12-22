"""What the tools say about themselves, and the notifications that come of it.

Every few seconds each running tool with a `summary` address is asked for its
line and its alerts. An alert is shown once: it stays in the list until the tool
stops sending it, or until somebody clears it, and then only comes back if the
tool lets it go and raises it again. The launcher adds alerts of its own: a tool
that stopped by itself, heat, low power, a full disk.
"""

from __future__ import annotations

import asyncio
import json
import time

from . import gadgets

TONES = {"ok", "warn", "bad", ""}
MOST = 60
DOWN_SECONDS = 40


def _text(value, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) else ""


async def fetch(port: int, path: str, timeout: float = 1.5, most: int = 65_536) -> dict | None:
    """One small JSON answer from a tool on this device."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        writer.write(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nAccept: application/json\r\n\r\n".encode())
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(most), timeout)
        while len(raw) < most:
            part = await asyncio.wait_for(reader.read(most - len(raw)), timeout)
            if not part:
                break
            raw += part
        head, _, body = raw.partition(b"\r\n\r\n")
        if b" 200" not in head.split(b"\r\n", 1)[0]:
            return None
        data = json.loads(body)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, asyncio.TimeoutError):
        return None
    finally:
        writer.close()


def check(data: dict | None) -> dict:
    """A tool's summary with only what is expected in it."""
    data = data or {}
    alerts = []
    for a in data.get("alerts", [])[:10] if isinstance(data.get("alerts"), list) else []:
        if isinstance(a, dict) and _text(a.get("title"), 80):
            alerts.append({"id": _text(a.get("id") or a.get("title"), 80), "title": _text(a["title"], 80), "text": _text(a.get("text"), 240),
                           "tone": a.get("tone") if a.get("tone") in TONES else "warn"})
    return {"text": _text(data.get("text"), 80), "tone": data.get("tone") if data.get("tone") in TONES else "",
            "badge": _text(data.get("badge"), 4), "alerts": alerts}


class Notices:
    """The list behind the pull-down panel."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.cleared: set[str] = set()   # alerts put away while the tool still sends them
        self.seq = 0

    def add(self, tool: str, title: str, text: str = "", tone: str = "", key: str = "",
            opens: list[str] | None = None) -> dict | None:
        title = _text(title, 80)
        if not title:
            return None
        self.seq += 1
        item = {"id": self.seq, "tool": tool, "title": title, "text": _text(text, 240), "tone": tone if tone in TONES else "",
                "time": time.time(), "key": key, "live": bool(key)}
        if opens:
            item["opens"] = opens
        self.items = [item, *self.items][:MOST]
        return item

    def alerts(self, tool: str, now: list[dict], of: str = "") -> list[dict]:
        """Take in a tool's alerts as they are now, or the launcher's own about a tool (of). Returns the new ones."""
        source, tool = (f"about {of}", of) if of else (tool, tool)
        keys = {f"{source}:{a['id']}": a for a in now}
        fresh = []
        have = {i["key"] for i in self.items if i["live"]}
        for key, a in keys.items():
            if key not in have and key not in self.cleared:
                fresh.append(self.add(tool, a["title"], a["text"], a["tone"], key))
            for i in self.items:
                if i["key"] == key and i["live"]:
                    i["text"] = a["text"]
        for i in self.items:
            if i["live"] and i["key"].startswith(source + ":") and i["key"] not in keys:
                i["live"] = False
        if of:   # it runs again: nothing is left to know
            self.items = [i for i in self.items if not (i["key"].startswith(source + ":") and i["key"] not in keys)]
        self.cleared -= {k for k in self.cleared if k.startswith(source + ":") and k not in keys}
        return [f for f in fresh if f]

    def clear(self, ident: int | None = None) -> None:
        gone = [i for i in self.items if ident is None or i["id"] == ident]
        self.cleared |= {i["key"] for i in gone if i["live"] and i["key"]}
        self.items = [i for i in self.items if i not in gone]


class Watch:
    def __init__(self, tools, vitals, tell, installed=lambda: [], usb: gadgets.Gadgets | None = None, showing=lambda: "") -> None:
        self.tools, self.vitals, self.tell, self.installed = tools, vitals, tell, installed
        self.usb = usb or gadgets.Gadgets()
        self.showing = showing
        self.notices = Notices()
        self.lines: dict[str, dict] = {}
        self.seen: set[str] = set()         # tools that have answered since the launcher started
        self.down: dict[str, float] = {}    # and since when one of them does not
        self.meant: dict[str, float] = {}   # tools somebody has just stopped or restarted

    async def look(self) -> None:
        listing = await self.tools()
        up = [t for t in listing if t["up"] and t.get("summary")]
        got = await asyncio.gather(*(fetch(t["port"], t["summary"]) for t in up))
        self.lines = {t["name"]: check(s) for t, s in zip(up, got)}
        fresh = []
        for t in listing:
            line = self.lines.get(t["name"])
            fresh += self.notices.alerts(t["name"], line["alerts"] if line else [])
            # Down since when. An update restarts a tool in well under half a minute: that is not a stop.
            if t["up"]:
                self.seen.add(t["name"])
                self.down.pop(t["name"], None)
            elif t["name"] in self.seen:
                self.down.setdefault(t["name"], time.monotonic())
            gone = self.down.get(t["name"])
            stopped = gone is not None and time.monotonic() - gone >= DOWN_SECONDS and time.time() - self.meant.get(t["name"], 0) > 90
            if stopped or t["up"]:
                fresh += self.notices.alerts("", [{"id": "stopped", "title": f"{t['title']} stopped", "tone": "bad",
                                                   "text": "It has not answered for a while. Hold its tile to restart it or read its log."}] if stopped else [], of=t["name"])
        fresh += self.notices.alerts("", self.own(self.vitals()))
        fresh += self.gear({t["name"] for t in listing if t["up"]})
        for item in fresh:
            self.tell("notice", item)

    def gear(self, running: set[str]) -> list[dict]:
        """What has just been plugged in and a tool here knows. Its notification goes when it is unplugged."""
        fresh = self.usb.look()
        self.notices.items = [i for i in self.notices.items if not i["key"].startswith("gadget:") or self.usb.around(i["key"][7:])]
        out = []
        installed = self.installed() if fresh else []
        for g in fresh:
            found = sorted(gadgets.match(g, installed), key=lambda m: m["tool"] not in running)   # those that run first
            # Some gear comes back as another device once its tool has given it a program. Whoever has that tool open knows.
            if found and self.showing() not in [m["tool"] for m in found]:
                w = gadgets.words(g, found)
                out.append(self.notices.add(w["opens"][0], w["title"], w["text"], "", f"gadget:{g['key']}", w["opens"]))
        return out

    @staticmethod
    def own(v: dict) -> list[dict]:
        out = []
        if (v.get("temp") or 0) >= 80:
            out.append({"id": "heat", "title": "This device is hot", "text": f"{v['temp']:.0f} °C. It slows itself down from 80 °C. Give it more air.", "tone": "bad"})
        if v.get("low_power"):
            out.append({"id": "power", "title": "The power supply is too weak", "text": "The device's 5 V is low. Use the official supply and a short, thick cable, or unplug a USB device.", "tone": "bad"})
        disk = v.get("disk") or {}
        if disk.get("total") and disk["free"] / disk["total"] < 0.08:
            out.append({"id": "disk", "title": "Storage is nearly full", "text": f"{disk['free'] / 1e9:.1f} GB left. Delete files, or copy them to a USB stick.", "tone": "warn"})
        return out

    async def forever(self, every: float = 5.0) -> None:
        while True:
            try:
                await self.look()
            except Exception as err:  # noqa: BLE001  one bad answer must not end the watch
                print(f"watch: {type(err).__name__}: {err}", flush=True)
            await asyncio.sleep(every)
