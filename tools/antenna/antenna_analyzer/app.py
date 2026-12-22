"""Antenna Analyzer: a NanoVNA and a tinySA on a touch screen.

GET  /api/state?need=vna            what is plugged in, connecting what this page needs
POST /api/ask {id}                  ask a port nobody can name who it is      POST /api/release  let the analyzers go
GET  /api/lists                     bands, cables, fixtures, gear
POST /api/plan                      what to sweep, and for which page         POST /api/pause {on}   POST /api/fresh
GET  /api/live?since=&want=         the sweep, its answer in words, and nothing when nothing is new
/api/cal...                         calibrations and the guide through making one
/api/traces..., /api/export         saved traces, Touchstone and CSV
/api/trim..., /api/headroom         cutting an antenna to length; what an amplifier would put into port 2
/api/generator                      the tinySA's signal generator: writes and a confirmation
/demo/api/...                       the same on made-up analyzers (demo.py)

Sweeping needs no writes switch: that is measuring, with about a tenth of a milliwatt into what is on the plug. Sending
with the generator and writing a calibration into the analyzer do.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, bands, cables, cal, gear, instruments, measure, rf, touchstone
from . import uibroker_theme as theme
from .bench import Bench, Job, Plan, Refused, columns, held, peaks
from .serialport import PortError
from .tdr import WINDOWS
from .tdr import plan as cable_plan

STATIC = Path(__file__).parent / "static"
TOOL = "antenna"
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()+-]{0,119}$")
PAGES = ("antenna", "sweep", "trim", "cable", "filter", "part", "spectrum")
COLUMNS = ("swr", "loss", "phase", "r", "x", "z", "re", "im", "power", "gain", "through", "delay")
MOST_POINTS = 2001
log = logging.getLogger("antenna")


# What comes in ------------------------------------------------------------------------------------

def bad(says: str) -> HTTPException:
    return HTTPException(400, says)


def number(body: dict, name: str, label: str, low: float, high: float, default: float | None = None) -> float:
    v = body.get(name, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise bad(f"{label} is a number from {low:g} to {high:g}.")
    return float(v)


def hertz(body: dict, name: str, label: str) -> int:
    v = body.get(name)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 1 <= v <= 1e10:
        raise bad(f"{label} is a frequency up to 10 GHz.")
    return round(v)


def pick(body: dict, name: str, label: str, among, default=None):
    v = body.get(name, default)
    if not isinstance(v, (str, type(None))) or v not in among:
        raise bad(f"Choose one of the {label}.")
    return v


def words(body: dict, name: str, most: int = 60, default: str = "") -> str:
    v = body.get(name, default)
    if not isinstance(v, str):
        raise bad("That is not a name.")
    return "".join(c for c in v if c.isprintable()).strip()[:most]


def kit_of(body: dict) -> dict:
    k = body.get("kit")
    if not isinstance(k, dict) or not k:
        return dict(cal.IDEAL)
    out = {"open_c": number(k, "open_c", "The open's capacitance", 0, 500, 0.0), "open_ps": number(k, "open_ps", "The open's delay", 0, 500, 0.0),
           "short_ps": number(k, "short_ps", "The short's delay", 0, 500, 0.0), "load_r": number(k, "load_r", "The load's resistance", 20, 120, 50.0)}
    plain = out == {n: cal.IDEAL[n] for n in out}
    return {"name": "Ideal" if plain else "My kit", **out}


def launcher(path: str, most: int) -> bytes:
    """Something from the device's own Files. The launcher lets anyone read them."""
    try:
        port = int(json.loads((gate.etc_dir() / "launcher.json").read_text())["port"])
    except (OSError, ValueError, KeyError, TypeError):
        port = 8700
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
            data = r.read(most + 1)
    except (urllib.error.URLError, OSError, ValueError):
        raise HTTPException(404, "The device's Files could not be read. They belong to the home screen, which may not be on this device.") from None
    if len(data) > most:
        raise HTTPException(413, "That file is too big: 8 MB is the most.")
    return data


def filename(name: str, ending: str) -> str:
    return (re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60] or "sweep") + "." + ending


# What goes out --------------------------------------------------------------------------------------

def written(kind: str, name: str, freqs: list, s11: list, s21: list | None, notes: list[str]) -> Response:
    if kind == "csv":
        two = s21 is not None
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["Frequency (Hz)", "SWR", "Return loss (dB)", "R (ohm)", "X (ohm)", "S11 real", "S11 imaginary"] + (["S21 (dB)", "S21 phase (deg)", "S21 real", "S21 imaginary"] if two else []))
        for i, f in enumerate(freqs):
            g, z = s11[i], rf.impedance(s11[i])
            row = [f"{f:.0f}", f"{rf.swr(g):.4f}", f"{rf.return_loss(g):.3f}", f"{z.real:.3f}", f"{z.imag:.3f}", f"{g.real:.7f}", f"{g.imag:.7f}"]
            if two:
                row += [f"{rf.db(s21[i]):.3f}", f"{rf.degrees(s21[i]):.2f}", f"{s21[i].real:.7f}", f"{s21[i].imag:.7f}"]
            w.writerow(row)
        text, media = out.getvalue(), "text/csv"
    else:
        if kind == "s2p" and s21 is None:
            raise bad("There is no second port in this trace. Save it as .s1p.")
        text, media = touchstone.write(freqs, s11, s21 if kind == "s2p" else None, notes), "text/plain"
    return Response(text, media_type=media, headers={"content-disposition": f'attachment; filename="{filename(name, kind)}"', "x-content-type-options": "nosniff"})


def routes(get_bench, may_write) -> APIRouter:
    """The tool's API on one bench: the real one, or the demo's."""
    api = APIRouter()
    confirms = gate.Confirmations()

    @api.get("/state")
    def state(need: str = ""):
        if need not in ("", "vna", "sa"):
            raise bad("Ask for vna or sa.")
        b = get_bench()
        return {**b.state(need), "writes": may_write(), "units": b.settings["units"], "guide": b.guide.about() if b.guide else None}

    @api.post("/ask")
    def ask(body: dict = Body(...)):
        return get_bench().ask(words(body, "id", 40))

    @api.post("/release")
    def release():
        get_bench().let_go()
        return {"ok": True}

    @api.get("/lists")
    def lists():
        return {"bands": bands.BANDS, "cables": [{**c, "book": "k1" in c} for c in cables.CABLES], "gear": gear.GEAR, "priced": gear.PRICED, "safe": gear.SAFE,
                "trims": [{"id": k, "name": v[0]} for k, v in measure.KINDS.items()]}

    @api.post("/units")
    def units(body: dict = Body(...)):
        return {"units": get_bench().set(units=pick(body, "units", "units", ("metric", "us")))["units"]}

    # Sweeps -------------------------------------------------------------------------------------------

    @api.post("/plan")
    def plan(body: dict = Body(...)):
        b = get_bench()
        page = pick(body, "page", "pages", PAGES)
        kind = "sa" if page == "spectrum" else "vna"
        speed = pick(body, "speed", "speeds", instruments.SPEEDS, "fast")
        average = int(number(body, "average", "Averaging", 1, 64, 1))
        o = body.get("opts") if isinstance(body.get("opts"), dict) else {}
        opts: dict = {}
        if page in ("antenna", "trim"):
            if page == "antenna" and o.get("band") in bands.BY_ID:
                opts["band"] = o["band"]
            else:
                f = hertz(o, "f", "The frequency that matters")
                lo, hi = (hertz(o, k, "The edge of the band") if o.get(k) else f for k in ("lo", "hi"))
                if not lo <= f <= hi:
                    raise bad("The frequency that matters lies inside the band.")
                opts["custom"] = {"id": "", "name": words(o, "name", 60) or rf.hertz(f), "f": f, "lo": lo, "hi": hi}
        elif page == "cable":
            opts = {"vf": number(o, "vf", "The velocity factor", 0.3, 1.0), "window": pick(o, "window", "windows", WINDOWS, "normal"), "cable": pick(o, "cable", "cables", ["", *cables.BY_ID], "")}
            if o.get("known"):
                opts["known"] = number(o, "known", "The length", 0.05, 2000)
            if o.get("at"):
                opts["at"] = hertz(o, "at", "The frequency")
        elif page == "filter":
            opts = {"pad": number(o, "pad", "The attenuator", 0, 80, 0.0)}
        elif page == "part":
            opts = {"what": pick(o, "what", "kinds of part", ("part", "crystal"), "part"), "fixture": pick(o, "fixture", "fixtures", measure.FIXTURES, "end")}
            if opts["what"] == "crystal":
                opts["fixture"] = "series"
        s = b.need(kind)
        if page == "cable" and body.get("length"):
            length = number(body, "length", "The length", 0.1, 500)
            p = cable_plan(length, opts["vf"], max(50_000, s.inst.low), s.inst.high, max(401, min(1024, s.inst.most)), opts.get("at", 0.0))
            start, stop, points = p["start"], p["stop"], p["points"]
        else:
            start, stop = hertz(body, "start", "The start"), hertz(body, "stop", "The stop")
            points = int(number(body, "points", "The number of points", 11, MOST_POINTS, 401))
        if stop <= start:
            raise bad("The stop has to be higher than the start.")
        if stop - start < points:
            raise bad("That range is narrower than one hertz a point.")
        rbw = body.get("rbw")
        if rbw is not None and (kind != "sa" or rbw not in s.inst.rbws):
            raise bad("Choose one of the resolution bandwidths this tinySA has.")
        attenuate = body.get("attenuate")
        if attenuate is not None:
            attenuate = int(number(body, "attenuate", "The attenuation", 0, 31))
        return b.plan(Plan(page, start, stop, points, speed, average, opts, rbw, attenuate), kind)

    @api.get("/live")
    def live(kind: str = "vna", since: int = -1, want: str = "", wait: float = 0.0, hold: bool = False):
        b = get_bench()
        if kind not in ("vna", "sa"):
            raise bad("Ask for vna or sa.")
        names = [n for n in want.split(",") if n in COLUMNS][:8]
        s = b.wait(kind, since, max(0.0, min(2.0, wait)) if math.isfinite(wait) else 0.0)
        with s.cond:
            seq, d = s.seq, s.live
            out: dict = {"seq": seq, "paused": s.paused, "problem": s.problem, "battery": s.battery}
            if seq == since:
                return {**out, "same": True}
            if not d:
                return {**out, "plan": None, "f": [], "cols": {}}
            n = d.filled
            freqs, a, c = d.freqs[:n], d.a[:n], d.b[:n]
            out.update(plan=d.plan.about(), count=d.count, total=len(d.freqs), at=d.at, cal=d.cal, outside=d.outside, f=freqs, model=s.inst.model)
            if hold:
                out["held"] = held(names, d, n) if kind == "vna" else {"level": [None, [None if v is None else round(v, 2) for v in d.high[:n]]]}
        if kind == "sa":
            out["cols"] = {"level": [round(v, 2) for v in a]}
            if d.whole:
                out["peaks"], out["floor"] = peaks(freqs, a), round(rf.median(a), 1)
            return out
        two = bool(c) and c[0] is not None
        out["cols"] = columns(names, freqs, a, c if two else None)
        out["answer"] = b.answer(s)
        return out

    @api.post("/pause")
    def pause(body: dict = Body(...)):
        s = get_bench().need(pick(body, "kind", "analyzers", ("vna", "sa"), "vna"))
        with s.cond:
            s.paused = bool(body.get("on"))
            s.touch()
            s.looked = s.wanted
            s.seq += 1
            s.cond.notify_all()
        return {"paused": s.paused}

    @api.post("/fresh")
    def fresh(body: dict = Body({})):
        get_bench().recut(pick(body, "kind", "analyzers", ("vna", "sa"), "vna"))
        return {"ok": True}

    @api.post("/headroom")
    def headroom(body: dict = Body(...)):
        i = get_bench().need("vna").inst
        return measure.headroom(i.source, number(body, "gain", "The gain", 0, 80), number(body, "pad", "The attenuator", 0, 80), i.limit)

    # Calibration ----------------------------------------------------------------------------------------

    @api.get("/cal")
    def cal_state():
        b = get_bench()
        s = b.session("vna")
        return {"guide": b.guide.about() if b.guide else None, "list": b.list_cals(), "use": b.settings["use"], "kit": b.settings["kit"], "own": bool(s and s.inst.own), "keeps": bool(s and isinstance(s.inst, instruments.NanoVna)),
                "low": s.inst.low if s else None, "high": s.inst.high if s else None, "model": s.inst.model if s else "", "writes": may_write()}

    @api.post("/cal/begin")
    def cal_begin(body: dict = Body(...)):
        b = get_bench()
        start, stop = hertz(body, "start", "The start"), hertz(body, "stop", "The stop")
        slot = body.get("slot")
        if slot is not None:
            slot = int(number(body, "slot", "The place in the analyzer", 0, 4))
            if not may_write():
                gate.require_writes(TOOL)
        kit = kit_of(body)
        b.set(kit=kit)
        return b.begin(start, stop, int(number(body, "points", "The number of points", 51, 1601, 401)), kit, slot, body.get("isolation") is True)

    @api.post("/cal/step", status_code=202)
    def cal_step(body: dict = Body(...)):
        return get_bench().step(pick(body, "step", "standards", cal.STEPS), body.get("sure") is True)

    @api.post("/cal/finish")
    def cal_finish(body: dict = Body(...)):
        b = get_bench()
        g = b.guide
        name = words(body, "name") or (f"{rf.about(g.start)} to {rf.about(g.stop)}" if g else "")
        return b.finish(name)

    @api.post("/cal/cancel")
    def cal_cancel():
        get_bench().cancel()
        return {"ok": True}

    @api.post("/cal/use")
    def cal_use(body: dict = Body(...)):
        b = get_bench()
        use = words(body, "use", 12)
        if use not in ("auto", "own", "none") and use not in b.cals:
            raise bad("That calibration is gone.")
        b.set(use=use)
        return {"use": use}

    @api.post("/cal/forget")
    def cal_forget(body: dict = Body(...)):
        get_bench().forget_cal(words(body, "id", 12))
        return {"ok": True}

    @api.post("/cal/check")
    def cal_check(body: dict = Body(...)):
        return get_bench().check(words(body, "id", 12), pick(body, "step", "standards", ("open", "short", "load", "thru"), "load"))

    # Saved traces ------------------------------------------------------------------------------------------

    @api.get("/traces")
    def traces():
        return {"traces": get_bench().traces()}

    @api.post("/traces/keep")
    def trace_keep(body: dict = Body(...)):
        b = get_bench()
        s, d, n = b.data()
        with s.cond:
            f, a, c = d.freqs[:n], d.a[:n], d.b[:n]
        said = {"ours": f"calibrated ({d.cal.get('name', '')})", "own": "calibrated by the analyzer itself"}.get(d.cal.get("use"), "not calibrated")
        return b.keep(words(body, "name") or time.strftime("%b %d, %H:%M"), f, a, c if c[0] is not None and (d.cal.get("two") or d.cal.get("use") != "ours") else None, f"{s.inst.model}, {said}", words(body, "note", 300))

    def s_of(d: dict) -> tuple[list, list, list | None]:
        return d["freqs"], [complex(*v) for v in d["s11"]], [complex(*v) for v in d["s21"]] if d.get("s21") else None

    @api.get("/traces/{ident}")
    def trace(ident: str, want: str = ""):
        b = get_bench()
        d = b.trace(ident)
        f, a, c = s_of(d)
        return {**b.about_trace(d), "f": f, "cols": columns([n for n in want.split(",") if n in COLUMNS][:8], f, a, c), "facts": measure.facts(f, a, c)}

    @api.get("/traces/{ident}/file")
    def trace_file(ident: str, kind: str = "s1p"):
        d = get_bench().trace(ident)
        f, a, c = s_of(d)
        if kind not in ("s1p", "s2p", "csv"):
            raise bad("Choose .s1p, .s2p or .csv.")
        return written(kind, d["name"], f, a, c, [d["name"], d.get("source", ""), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d["at"]))])

    @api.post("/traces/rename")
    def trace_rename(body: dict = Body(...)):
        name = words(body, "name")
        if not name:
            raise bad("Give the trace a name.")
        return get_bench().rename(words(body, "id", 12), name)

    @api.post("/traces/delete")
    def trace_delete(body: dict = Body(...)):
        get_bench().drop(words(body, "id", 12))
        return {"ok": True}

    def opened(name: str, raw: bytes) -> dict:
        got = touchstone.read(raw.decode("utf-8", "replace"), name)
        note = " ".join(got["notes"])[:300]
        if got["z0"] != 50:
            note = f"Measured against {got['z0']:g} ohm, shown against 50. " + note
        return get_bench().keep(re.sub(r"\.s[12]p$", "", name, flags=re.I)[:60] or "File", got["freqs"], got["s11"], got["s21"], f"File {name}", note)

    @api.post("/traces/upload")
    async def trace_upload(request: Request, name: str = "file.s1p"):
        data = b""
        async for part in request.stream():
            data += part
            if len(data) > touchstone.MOST_BYTES:
                raise HTTPException(413, "That file is too big: 8 MB is the most.")
        clean = re.sub(r"[^A-Za-z0-9._ ()+-]+", "-", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .-")[:80] or "file.s1p"
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(opened, clean, data)

    @api.get("/files")
    def files():
        got = json.loads(launcher("/api/files", 4_000_000))
        return {"files": [{"name": x["name"], "size": x["size"], "time": x["time"]} for x in got.get("files", []) if isinstance(x.get("name"), str) and re.search(r"\.s[12]p$", x["name"], re.I)][:500]}

    @api.post("/traces/from-files")
    def from_files(body: dict = Body(...)):
        name = words(body, "name", 120)
        if not FILE.match(name):
            raise bad("That is not a file name.")
        return opened(name, launcher(f"/api/files/{quote(name)}", touchstone.MOST_BYTES))

    @api.get("/export")
    def export(kind: str = "s1p", name: str = "sweep"):
        if kind not in ("s1p", "s2p", "csv"):
            raise bad("Choose .s1p, .s2p or .csv.")
        s, d, n = get_bench().data()
        with s.cond:
            f, a, c = d.freqs[:n], d.a[:n], d.b[:n]
        said = {"ours": "calibrated", "own": "calibrated by the analyzer itself"}.get(d.cal.get("use"), "not calibrated")
        return written(kind, name, f, a, c if c[0] is not None else None, [s.inst.model + ", " + said, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d.at))])

    # Cutting to length ----------------------------------------------------------------------------------------

    def trim_state(b: Bench) -> dict:
        return b._read("trim.json")

    @api.get("/trim")
    def trim(look: bool = True):
        """Where the trimming stands, with what to do now when there is a fresh sweep for it."""
        b = get_bench()
        t = trim_state(b)
        if not t:
            return {"on": False}
        out = {"on": True, **t, "advice": None, "reading": None}
        s = b.session("vna")
        if not look or not s or not s.live or not s.plan or s.plan.page != "trim" or s.live.count < 1:
            return out
        got = b.answer(s)
        if not got:
            return out
        out["reading"] = {k: got.get(k) for k in ("grade", "title", "says", "do", "swr", "power", "tuned")}
        if got.get("tuned") and got["grade"] not in ("nothing", "dummy"):
            out["advice"] = measure.trim(t["f"], got["tuned"]["f"], got["swr"], t["kind"], t.get("length"), t["history"], b.settings["units"] == "us")
        return out

    @api.post("/trim/start")
    def trim_start(body: dict = Body(...)):
        b = get_bench()
        f = hertz(body, "f", "The frequency")
        length = number(body, "length", "The length", 0.005, 200) if body.get("length") else None
        b._write("trim.json", {"f": f, "name": words(body, "name", 60) or rf.hertz(f), "kind": pick(body, "kind", "kinds of antenna", measure.KINDS, "whip"), "length": length, "first": length, "history": [], "began": time.time()})
        return trim(False)

    @api.post("/trim/cut")
    def trim_cut(body: dict = Body(...)):
        """The person has cut this much off: remember it with where the antenna was tuned before."""
        b = get_bench()
        t = trim_state(b)
        if not t:
            raise Refused("Start with a frequency first.")
        cut = number(body, "cut", "The cut", 0.0001, 5)
        now = trim(True)
        advice = now.get("advice")
        if not advice:
            raise Refused("Measure the antenna first: put it on port 1 and wait for a sweep.")
        t["history"] = (t["history"] + [{"f": advice["tuned"], "swr": now["reading"]["swr"], "cut": cut, "at": time.time()}])[-40:]
        if t.get("length"):
            t["length"] = max(0.001, t["length"] - cut)
        b._write("trim.json", t)
        b.recut()
        return trim(False)

    @api.post("/trim/undo")
    def trim_undo():
        b = get_bench()
        t = trim_state(b)
        if t and t.get("history"):
            last = t["history"].pop()
            if t.get("length"):
                t["length"] += last["cut"]
            b._write("trim.json", t)
        return trim(False)

    @api.post("/trim/stop")
    def trim_stop():
        b = get_bench()
        (b.dir / "trim.json").unlink(missing_ok=True)
        return {"on": False}

    # The tinySA's signal generator -------------------------------------------------------------------------------

    @api.get("/generator")
    def generator():
        """Asked every few seconds while the generator's page is open: that keeps it on."""
        s = get_bench().need("sa")
        s.touch()
        if s.inst.sending:
            s.sent_at = time.monotonic()
        return {"sending": s.inst.sending, "ranges": s.inst.gen["ranges"], "writes": may_write()}

    @api.post("/generator")
    def generate(body: dict = Body(...)):
        b = get_bench()
        s = b.need("sa")
        if body.get("on") is not True:
            s.paused = True
            s.give(Job(lambda i: i.quiet(), "quiet")).wait(25)      # turning it off never needs the switch
            return {"sending": False}
        if not may_write():
            gate.require_writes(TOOL)
        f = hertz(body, "f", "The frequency")
        level = number(body, "level", "The level", -120, 20)
        modulation = pick(body, "modulation", "kinds of modulation", ("off", "am", "fm"), "off")
        room = s.inst.room(f, level)
        plug = f"the {room['name']} plug" if room["name"] else "its RF plug"
        action = {"do": "send", "f": f, "level": level, "modulation": modulation}
        if not confirms.redeem(str(body.get("confirm", ""))[:64], action):
            return {"confirm": confirms.issue(action), "says": f"This sends {rf.hertz(f)} at {level:g} dBm out of {plug}. Have a cable, an attenuator or a load on it, not an antenna: sending on the air here needs a license for that frequency.\n"
                                                              "It stops when you close this page."}
        s.paused = True

        def run(i):
            s.sent_at = time.monotonic()
            return i.send(f, level, modulation)
        return {"sending": True, "plug": s.give(Job(run, "send")).wait(25)}

    return api


def create_app(state_dir: Path | None = None, bench: Bench | None = None, make_demo=None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("ANTENNA_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = bench or Bench(state_dir)
    made: dict = {}
    making = threading.Lock()

    def demo():
        with making:
            if "demo" in made and made["demo"].old:
                made.pop("demo").close()
            if "demo" not in made:
                if make_demo:
                    made["demo"] = make_demo()
                else:
                    from .demo import Demo
                    made["demo"] = Demo()
            return made["demo"].touch()

    def tidy() -> None:
        """A demo nobody looks at any more goes away with its threads."""
        with making:
            if "demo" in made and made["demo"].old:
                made.pop("demo").close()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if "demo" in made:
            made["demo"].close()
        real.close()

    app = FastAPI(title="Antenna Analyzer", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bench = real
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def says(status: int):
        async def handler(request: Request, err: Exception):
            return JSONResponse({"detail": str(err)}, status_code=status)
        return handler
    for kind, status in ((Refused, 409), (PortError, 409), (instruments.Unknown, 409), (touchstone.FileError, 400), (gate.WritesOff, 403)):
        app.add_exception_handler(kind, says(status))

    def page(request: Request) -> Response:
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    async def index(request: Request):
        return page(request)

    @app.get("/panel")
    async def panel(request: Request):
        return page(request)

    @app.get("/api/summary")
    def summary():
        tidy()
        return real.summary()

    @app.get("/demo/api/bench")
    def demo_bench():
        return demo().about()

    @app.post("/demo/api/bench")
    def demo_put(body: dict = Body(...)):
        cut = number(body, "cut", "The cut", 0, 1) if body.get("cut") else None
        d = demo()
        out = d.put(on=words(body, "on", 20) or None, fixture=words(body, "fixture", 10) or None, cut=cut, fresh=body.get("fresh") is True, plug=body.get("plug") if isinstance(body.get("plug"), bool) else None,
                    analyzer=words(body, "analyzer", 10) or None)
        if body.get("on") or body.get("fixture") or cut or body.get("fresh"):
            try:
                d.bench.recut()
            except Refused:
                pass
        return out

    app.include_router(routes(lambda: real, lambda: gate.writes_state(TOOL)["on"]), prefix="/api")
    app.include_router(routes(lambda: demo().bench, lambda: True), prefix="/demo/api")
    return app
