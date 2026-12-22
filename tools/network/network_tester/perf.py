"""How much a network really carries: numbered frames from one end to the other, counted there.

Two ends are needed. Either both are test ports of this device, one on each side of what is to be tested, or the other
one is a second DDT device whose Network Tester was told to be the other end. Three tests:

    service   a steady stream at a rate and frame size, held against limits for loss, delay and jitter
    capacity  the most that gets through without loss, for each frame size (as RFC 2544 describes)
    cable     as much as the port can send, both ways, for as long as you like: every lost frame is a mark against the
              cable, and the number of good bits says how sure that is

What this device could not send or take in is never blamed on the network."""

from __future__ import annotations

import asyncio
import logging
import random
import time

from . import flood, verdicts
from .autotest import BadProfile, number

log = logging.getLogger("network")
SIZES = (64, 128, 256, 512, 1024, 1280, 1518)
RATES = (1, 10, 50, 100, 250, 500, 1000, 2500, 5000)
DSCP = {0: "Best effort", 46: "Voice (EF)", 34: "Video (AF41)", 26: "Signalling (AF31)", 10: "Bulk (AF11)"}
MOST_POINTS = 720


class End:
    """One end of a test. A test port (lab.TestPort) does what is asked of it over its socket."""

    def __init__(self, port, ip: str, link: int | None, name: str, clock: str = "") -> None:
        self.port, self.ip, self.link, self.name, self.clock = port, ip, link, name, clock          # clock: whose, "" for this device's

    async def start(self, way: str, **o) -> dict:
        return await self.port.do("stream", way=way, **o)

    async def state(self, ident: int) -> dict:
        return await self.port.do("stream_state", id=ident)

    async def stop(self, ident: int) -> dict:
        return await self.port.do("stream_stop", id=ident)

    async def counters(self) -> dict:
        return (await self.port.do("state")).get("counters", {})


async def is_direct(a, b) -> bool:
    """Whether one cable joins them: then the link of one goes when the other's does."""
    before = (await b.do("state"))["link"]["up"]
    await a.do("light", on=False)
    try:
        for _ in range(12):
            await asyncio.sleep(0.25)
            if not (await b.do("state"))["link"]["up"]:
                return before
        return False
    finally:
        await a.do("light", on=True)
        for _ in range(40):
            await asyncio.sleep(0.25)
            if all([(await p.do("state"))["link"]["up"] for p in (a, b)]):
                break
        await asyncio.sleep(0.5)


def settle(sent: int, got: dict, stream: int) -> dict:
    """What one direction came to: the receiver's own drops are taken off the loss."""
    v = got.get("streams", {}).get(str(stream)) or {"got": 0, "late": 0, "doubled": 0, "damaged": 0, "gaps": 0, "longest": 0, "jitter": None, "ms": None}
    missing = max(0, sent - v["got"])
    own = min(missing, got.get("own", 0))
    lost = missing - own
    return {**v, "sent": sent, "own": own, "lost": lost, "loss": 100 * lost / sent if sent else None}


def one_clock(up: dict | None, down: dict | None) -> str:
    """Two devices never agree on the time to the millisecond, so what was measured is the delay plus the difference.
    With frames both ways the difference is half of what the two fastest differ by, if the way out is as quick as the
    way back. With one way only the delay cannot be known, and is left out. Jitter needs none of this."""
    if up and down and up["ms"] and down["ms"]:
        off = (up["ms"]["min"] - down["ms"]["min"]) / 2
        up["ms"], down["ms"] = {k: round(v - off, 4) for k, v in up["ms"].items()}, {k: round(v + off, 4) for k, v in down["ms"].items()}
        return "split"
    for w in (up, down):
        if w:
            w["ms"] = None
    return "none"


async def trial(a: End, b: End, frame: int, mbits: float, seconds: float, both: bool, tos: int = 0, beat=None) -> dict:
    """One run. {"up": from a to b, "down": from b to a or None}, each as settle() gives it, with the rate that was reached."""
    pps = flood.line_pps(mbits, frame)
    ways = [("up", a, b)] + ([("down", b, a)] if both else [])
    live = []
    try:
        for n, (way, src, dst) in enumerate(ways, random.randrange(1, 1 << 20)):
            rx = await dst.start("rx", frame=frame)
            live.append({"way": way, "src": src, "dst": dst, "rx": rx["id"], "port": rx["port"], "stream": n, "tx": None})
        for w in live:
            w["tx"] = (await w["src"].start("tx", to=w["dst"].ip, port=w["port"], frame=frame, stream=w["stream"], pps=pps, seconds=seconds, tos=tos))["id"]
        end = time.monotonic() + seconds + 8
        while time.monotonic() < end:
            await asyncio.sleep(0.5)
            states = await asyncio.gather(*(w["src"].state(w["tx"]) for w in live), *(w["dst"].state(w["rx"]) for w in live))
            if beat:
                beat([(w["way"], w["stream"], states[i], states[len(live) + i]) for i, w in enumerate(live)])
            if all(s.get("done") for s in states[:len(live)]):
                break
        await asyncio.sleep(0.4)                              # what is still on its way
        out: dict = {"up": None, "down": None, "frame": frame, "want": mbits, "seconds": seconds}
        for w in live:
            tx, rx = await w["src"].stop(w["tx"]), await w["dst"].stop(w["rx"])
            w["tx"] = w["rx"] = None
            took = max(0.1, tx.get("seconds") or seconds)
            r = settle(tx.get("sent", 0), rx, w["stream"])
            r["mbits"] = r["got"] * (frame + flood.GAP) * 8 / took / 1e6
            r["sent_mbits"] = r["sent"] * (frame + flood.GAP) * 8 / took / 1e6
            r["fault"] = tx.get("fault", "")
            out[w["way"]] = r
        out["clock"] = one_clock(out["up"], out["down"]) if a.clock != b.clock else ""
        return out
    finally:
        for w in live:
            for end_, key in ((w["src"], "tx"), (w["dst"], "rx")):
                if w[key] is not None:
                    try:
                        await end_.stop(w[key])
                    except Exception:  # noqa: BLE001 (the port may be gone, which is why this ends)
                        pass


def options(body: dict) -> dict:
    """What the page asked for, checked."""
    kind = body.get("kind")
    if kind not in ("service", "capacity", "cable"):
        raise BadProfile("Choose a test.")
    o = {"kind": kind, "both": body.get("both") is not False}
    if kind == "service":
        o["frame"] = number(body.get("frame", 512), 64, 9018, "The frame size")
        rate = body.get("rate", 10)
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0.1 <= rate <= 10000:
            raise BadProfile("The rate has to be from 0.1 to 10000 Mb/s.")
        o["rate"], o["seconds"] = float(rate), number(body.get("seconds", 10), 5, 86400, "The time in seconds")
        o["tos"] = number(body.get("dscp", 0), 0, 63, "The DSCP value") << 2
        for key, usual, most, what in (("loss", 0.3, 100, "The loss limit"), ("delay", 100, 10000, "The delay limit"), ("jitter", 20, 10000, "The jitter limit")):
            v = body.get(key, usual)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= most:
                raise BadProfile(f"{what} has to be from 0 to {most}.")
            o[key] = float(v)
    elif kind == "capacity":
        sizes = body.get("sizes", list(SIZES))
        if not isinstance(sizes, list) or not 1 <= len(sizes) <= 9 or not all(isinstance(s, int) and not isinstance(s, bool) and 64 <= s <= 9018 for s in sizes):
            raise BadProfile("Choose the frame sizes from the list.")
        o["sizes"], o["seconds"] = sorted(set(sizes)), number(body.get("seconds", 5), 2, 60, "The time for each step")
    else:
        o["seconds"] = number(body.get("seconds", 60), 10, 86400, "The time in seconds")
    return o


class Performance:
    """One test at a time. `now` is what the page shows."""

    def __init__(self) -> None:
        self.now: dict | None = None
        self.task: asyncio.Task | None = None

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def start(self, a: End, b: End, o: dict, done=None) -> None:
        self.now = {"running": True, "t": time.time(), **o, "a": a.name, "b": b.name, "link": min((x for x in (a.link, b.link) if x), default=None), "points": [], "rows": [], "up": None, "down": None, "tone": "", "says": "Starting.", "at": ""}
        self.task = asyncio.get_running_loop().create_task(self._guarded(a, b, o, done))

    def stop(self) -> None:
        if self.busy():
            self.task.cancel()

    async def _guarded(self, a: End, b: End, o: dict, done) -> None:
        r = self.now
        try:
            await {"service": self._service, "capacity": self._capacity, "cable": self._cable}[o["kind"]](a, b, o)
        except asyncio.CancelledError:
            r.update(tone="", says="Stopped.")
        except Exception as err:  # noqa: BLE001 (the page must hear that it ended)
            log.info("performance: %r", err)
            r.update(tone="bad", says=str(err) if type(err).__name__ in ("LabError", "BadProfile", "PeerError") else "The test broke off. Check that both ends are still connected.")
        r["running"] = False
        if done and r["tone"]:
            done(r)

    def _beat(self, frame: int):
        """Figures for the chart, once or so a second: what came in since the last ones."""
        r, last, t0 = self.now, {}, time.monotonic()
        gap = max(1.0, r.get("seconds", 10) / MOST_POINTS)

        def beat(states) -> None:
            t = time.monotonic() - t0
            if last and t - last["t"] < gap:
                return
            point = {"t": round(t, 1)}
            for way, stream, tx, rx in states:
                v = rx.get("streams", {}).get(str(stream)) or {}
                got, sent = v.get("got", 0), tx.get("sent", 0)
                was = last.get(way, (0, 0, 0.0))
                took = max(0.1, t - was[2])
                point[way] = {"mbits": round((got - was[0]) * (frame + flood.GAP) * 8 / took / 1e6, 2), "lost": max(0, sent - got - rx.get("own", 0)) if tx.get("done") else max(0, v.get("lost", 0) - rx.get("own", 0)),
                              "ms": (v.get("ms") or {}).get("avg"), "jitter": v.get("jitter")}
                last[way] = (got, sent, t)
            last["t"] = t
            r["points"].append(point)
            del r["points"][:-MOST_POINTS]
        return beat

    async def _service(self, a: End, b: End, o: dict) -> None:
        r = self.now
        r["says"] = "Sending."
        got = await trial(a, b, o["frame"], o["rate"], o["seconds"], o["both"], o["tos"], self._beat(o["frame"]))
        r.update(up=got["up"], down=got["down"], clock=got.get("clock", ""), **service_says(got, o))

    async def _cable(self, a: End, b: End, o: dict) -> None:
        r, frame = self.now, 1518
        link = r["link"] or 1000
        before = await asyncio.gather(a.counters(), b.counters())
        r["says"] = "Sending as much as the port can carry."
        got = await trial(a, b, frame, link, o["seconds"], o["both"], 0, self._beat(frame))
        after = await asyncio.gather(a.counters(), b.counters())
        spoilt = sum(max(0, y.get(k, 0) - x.get(k, 0)) for x, y in zip(before, after) for k in ("rx_crc_errors", "rx_frame_errors", "rx_errors"))
        r.update(up=got["up"], down=got["down"], clock=got.get("clock", ""), spoilt=spoilt, **cable_says(got, spoilt, link, o["seconds"]))

    async def _capacity(self, a: End, b: End, o: dict) -> None:
        r = self.now
        link = r["link"] or 1000
        for i, size in enumerate(o["sizes"]):
            row = {"frame": size, "mbits": None, "share": None, "ms": None, "loss": None, "limited": False, "tries": 0}
            r["rows"].append(row)
            low, high, best, own = 0.0, float(link), None, False
            rate = high
            while row["tries"] < 9:
                row["tries"] += 1
                r.update(at=f"{size} byte frames at {rate:.0f} Mb/s", part=(i + row["tries"] / 9) / len(o["sizes"]))
                got = await trial(a, b, size, rate, o["seconds"], o["both"])
                ways = [w for w in (got["up"], got["down"]) if w]
                sent = min(w["sent_mbits"] for w in ways)
                clean = all(w["lost"] == 0 for w in ways)
                # A sender that falls short, or a receiver that cannot keep up, has found this device's limit.
                if clean and (sent < rate * 0.97 or any(w["own"] > w["sent"] * 0.001 for w in ways)):
                    own = True
                    rate_ = sent if not any(w["own"] for w in ways) else rate * 0.8
                    if best is None or rate_ > best[0]:
                        best = (min(sent, rate_), ways)
                    break
                if clean:
                    low, best = rate, (min(w["mbits"] for w in ways), ways)
                else:
                    high, row["loss"] = rate, max(w["loss"] or 0 for w in ways)
                if clean and rate >= link or high - low <= max(1.0, link * 0.01):
                    break
                rate = (low + high) / 2
            if best:
                times = [w["ms"]["avg"] for w in best[1] if w["ms"]]
                row.update(mbits=best[0], share=100 * best[0] / link, ms=sum(times) / len(times) if times else None, limited=own)
            else:
                row.update(mbits=0.0, share=0.0)
        r.update(at="", part=1, **capacity_says(r["rows"], link))


# What it means ---------------------------------------------------------------------------------------------


def both_ways(got: dict) -> list[tuple[str, dict]]:
    return [(name, got[key]) for key, name in (("up", "out"), ("down", "back")) if got.get(key)]


def service_says(got: dict, o: dict) -> dict:
    wrong = []
    for name, w in both_ways(got):
        if w["fault"]:
            return {"tone": "bad", "says": w["fault"]}
        if not w["got"]:
            return {"tone": "bad", "says": f"Nothing arrived on the way {name}. A firewall may block UDP, or the ends cannot reach each other."}
        if (w["loss"] or 0) > o["loss"]:
            wrong.append(f"{w['loss']:.2g} % lost on the way {name}, the limit is {o['loss']:g} %")
        if w["ms"] and w["ms"]["avg"] > o["delay"]:
            wrong.append(f"{verdicts.ms_text(w['ms']['avg'])} delay on the way {name}, the limit is {o['delay']:g} ms")
        if w["jitter"] is not None and w["jitter"] > o["jitter"]:
            wrong.append(f"{verdicts.ms_text(w['jitter'])} jitter on the way {name}, the limit is {o['jitter']:g} ms")
    short = [w for _, w in both_ways(got) if w["sent_mbits"] < o["rate"] * 0.95]
    note = f" This device could send only {min(w['sent_mbits'] for w in short):.0f} Mb/s at this frame size." if short else ""
    if wrong:
        return {"tone": "bad", "says": "Failed: " + "; ".join(wrong) + "." + note}
    lost = sum(w["lost"] for _, w in both_ways(got))
    return {"tone": "warn" if short else "ok", "says": (f"Passed. {lost} frames lost" if lost else "Passed. Nothing lost") + f" of {sum(w['sent'] for _, w in both_ways(got)):,}." + note}


def cable_says(got: dict, spoilt: int, link: int, seconds: int) -> dict:
    ways = [w for _, w in both_ways(got)]
    if any(w["fault"] for w in ways):
        return {"tone": "bad", "says": next(w["fault"] for w in ways if w["fault"])}
    good, lost = sum(w["got"] for w in ways), sum(w["lost"] for w in ways)
    if not good:
        return {"tone": "bad", "says": "Nothing arrived. Check that the cable joins the two adapters, directly or through a switch."}
    bits = good * 1518 * 8
    reached = min(w["mbits"] for w in ways)
    pace = f"{reached:.0f} Mb/s each way" if len(ways) > 1 else f"{reached:.0f} Mb/s"
    ratio = f"fewer than 1 bit in {power(bits / 3)} is wrong"           # none in N: with 95 % certainty below 3 / N
    if spoilt or lost:
        share = lost / (good + lost)
        return {"tone": "bad" if share > 1e-5 or spoilt > 10 else "warn", "bits": bits,
                "says": f"{lost} frames lost" + (f" and {spoilt} arrived damaged" if spoilt else "") + f" of {good + lost:,}, at {pace}. A good cable loses none: try another one, or a lower speed." if share < 0.01 else
                f"{100 * share:.1f} % of the frames are lost at {pace}. Something in between cannot carry this speed."}
    enough = bits >= 3e10
    return {"tone": "ok", "bits": bits, "says": f"Not one frame lost of {good:,}, at {pace} for {verdicts.duration(seconds)}: {ratio}." + ("" if enough else " Run it longer to be surer.")}


def power(n: float) -> str:
    """1.2e11 as "120 billion"."""
    for size, name in ((1e15, "quadrillion"), (1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if n >= size:
            return f"{n / size:.3g} {name}"
    return f"{n:.0f}"


def capacity_says(rows: list[dict], link: int) -> dict:
    real = [r for r in rows if not r["limited"]]
    big = rows[-1]
    if not big["mbits"]:
        return {"tone": "bad", "says": "Nothing gets through without loss, even slowly."}
    text = f"{big['mbits']:.0f} Mb/s without loss at {big['frame']} bytes" + (", as much as the port can carry." if big["share"] >= 97 else f", {big['share']:.0f} % of what the port can carry.")
    limited = [str(r["frame"]) for r in rows if r["limited"]]
    if limited:
        text += f" At {', '.join(limited)} bytes this device sets the limit, not the network."
    return {"tone": "ok" if big["share"] >= 90 or big["limited"] else "warn", "says": text, "real": len(real)}
