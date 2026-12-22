"""The API behind the USB, Meter and Battery Test pages. Errors are sentences for the person at the screen."""

from __future__ import annotations

import csv
import io
import math

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response

from benchkit import gate
from benchkit.store import iso

from . import gear
from .drivers.stream import thin
from .settings import CHEMISTRIES, SettingsError
from .shelf import LISTS, name_of
from .supply import ConfirmError
from .words import plain

OFF = "Writes are off for this tool, so it only reads. Turn on Allow Writes for it in the DDT console first."


def said(fn):
    """Run it, with what went wrong as a sentence and its code."""
    try:
        return fn()
    except gate.WritesOff as err:
        raise HTTPException(403, OFF) from err
    except ConfirmError as err:
        raise HTTPException(409, str(err)) from err
    except SettingsError as err:
        raise HTTPException(400, str(err)) from err


def routes(poller, live, finder, shelf, usb, meters, discharge) -> APIRouter:
    api = APIRouter()

    def of(kind: str) -> list[dict]:
        """The sources of one kind, with how each is."""
        out = []
        for run in list(poller.runs.values()):
            if getattr(run.driver, "gear", "") == kind or run.driver is None and run.cfg["type"] == kind:
                state = plain(run.cfg, run.error) if run.status == "error" else {"text": "", "todo": "", "fix": ""}
                out.append({"id": run.cfg["id"], "title": run.cfg["title"], "enabled": run.cfg["enabled"], "status": run.status, "says": state["text"], "todo": state["todo"],
                            "simulated": bool(getattr(run.driver, "simulated", False))})
        return out

    def driver(cid: str, kind: str):
        run = poller.run(cid)
        if run is None or getattr(run.driver, "gear", "") != kind:
            raise HTTPException(404, "That source is gone, or it is paused. Go back and choose another.")
        return run.driver

    def plugged(kind: str) -> list[dict]:
        return [i for i in finder.fresh() if i["config"]["type"] == kind]

    @api.get("/api/gear")
    def to_buy():
        return {"prices": gear.PRICES_FROM, "gear": gear.GEAR}

    # USB testers --------------------------------------------------------------------------------

    @api.get("/api/usb")
    def usb_list():
        return {"testers": of("usbtester"), "plugged": plugged("usbtester"), "results": usb.results()}

    @api.get("/api/usb/{cid}")
    def usb_view(cid: str):
        driver(cid, "usbtester")
        return said(lambda: usb.view(cid))

    @api.get("/api/usb/{cid}/scope")
    def scope(cid: str, seconds: float = Query(10, ge=1, le=600), lo: float | None = Query(None, alias="from"), hi: float | None = Query(None, alias="to"),
              points: int = Query(1000, ge=50, le=3000)):
        """The samples as the tester sent them, or each step's lowest and highest where they are too many to draw."""
        d = driver(cid, "usbtester")
        now = d.clock()
        if lo is not None and hi is not None:
            if not (math.isfinite(lo) and math.isfinite(hi)) or not 0 < hi - lo <= 3600:
                raise HTTPException(400, "Choose a stretch of time.")
        else:
            lo, hi = now - seconds, now + 1
        rows = d.ring.between(lo, hi)
        shown = thin(rows, points)
        return {"now": now, "every": len(shown) == len(rows), "rate": d.rate, "x": [round(r[0], 3) for r in shown],
                **{k: [None if r[i] != r[i] else round(r[i], 5) for r in shown] for i, k in ((1, "volts"), (2, "amps"))}}

    @api.get("/api/usb/{cid}/scope.csv")
    def scope_csv(cid: str):
        d = driver(cid, "usbtester")
        buf = io.StringIO()
        out = csv.writer(buf)
        out.writerow(["time_utc", "volts", "amps", "watts", "dplus_volts", "dminus_volts"])
        for t, v, a, dp, dn in d.ring.between(0, d.clock() + 1):
            out.writerow([iso(t), f"{v:.5f}", f"{a:.5f}", f"{v * a:.5f}", f"{dp:.3f}", f"{dn:.3f}"])
        return Response(buf.getvalue(), media_type="text/csv")

    @api.post("/api/usb/{cid}/cable")
    def cable(cid: str, data: dict = Body(...)):
        driver(cid, "usbtester")
        return {"cable": said(lambda: usb.cable(cid, str(data.get("do")), data.get("name")))}

    @api.post("/api/usb/{cid}/count")
    def count(cid: str, data: dict = Body(...)):
        driver(cid, "usbtester")
        do = data.get("do")
        if do == "start":
            return {"count": said(lambda: usb.start_count(cid, data))}
        if do == "stop":
            return {"count": said(lambda: usb.stop_count(cid))}
        said(lambda: usb.clear_count(cid))
        return {"count": None}

    @api.post("/api/usb/{cid}/charger")
    def keep_charger(cid: str, data: dict = Body(...)):
        driver(cid, "usbtester")
        return {"charger": said(lambda: usb.keep_charger(cid, data.get("name")))}

    @api.post("/api/results/{kind}/{do}")
    def results(kind: str, do: str, data: dict = Body(...)):
        """Take a cable, a charger or a count away, put it back, or give it another name."""
        if kind not in LISTS or do not in ("remove", "restore", "rename"):
            raise HTTPException(404, "There is no such list.")
        if do == "remove":
            return {"undo": said(lambda: shelf.remove(kind, str(data.get("id"))))}
        if do == "rename":
            said(lambda: shelf.rename(kind, str(data.get("id")), name_of(data.get("name"))))
            return {"ok": True}
        item = data.get("item")
        numbers = (int, float, type(None), bool)
        flat = isinstance(item, dict) and len(item) <= 24 and all(isinstance(k, str) and len(k) < 20 and (
            isinstance(v, numbers) or isinstance(v, str) and len(v) < 300 or isinstance(v, list) and len(str(v)) < 600) for k, v in item.items())
        if not flat:
            raise HTTPException(400, "That cannot be put back.")
        said(lambda: name_of(item.get("name")))
        return {"item": said(lambda: shelf.put(kind, {k: v for k, v in item.items() if k != "id"}))}

    # Multimeters ------------------------------------------------------------------------------------

    @api.get("/api/meters")
    def meter_list():
        return {"meters": of("dmm"), "plugged": plugged("dmm")}

    @api.get("/api/meters/{cid}")
    def meter_view(cid: str, trace: float = Query(0, ge=0, le=600)):
        driver(cid, "dmm")
        out = said(lambda: meters.view(cid))
        if trace:
            out["trace"] = meters.trace(cid, trace)
        return out

    @api.post("/api/meters/{cid}")
    def meter_set(cid: str, data: dict = Body(...)):
        driver(cid, "dmm")
        return said(lambda: meters.set(cid, data))

    @api.post("/api/meters/{cid}/function")
    def meter_function(cid: str, data: dict = Body(...)):
        d = driver(cid, "dmm")
        try:
            said(lambda: meters.set_function(cid, data.get("function")))
        except HTTPException:
            raise
        except Exception as err:  # noqa: BLE001 - it did not answer
            raise HTTPException(502, plain(d.cfg, str(err))["text"]) from err
        return {"ok": True}

    # Battery tests --------------------------------------------------------------------------------------

    @api.get("/api/battery-tests")
    def tests():
        return {"loads": of("eload"), "plugged": plugged("eload"), "tests": discharge.tests(), "chemistries": CHEMISTRIES}

    @api.get("/api/battery-tests/{ident}")
    def test(ident: str):
        got = said(lambda: discharge.test(ident))
        return {"test": got, "before": discharge.before(got["name"], got["at"])}

    @api.post("/api/battery-tests/{ident}/remove")
    def test_remove(ident: str):
        return {"undo": said(lambda: discharge.remove(ident))}

    @api.post("/api/battery-tests/restore")
    def test_restore(data: dict = Body(...)):
        said(lambda: discharge.restore(data.get("test")))
        return {"ok": True}

    @api.get("/api/loads/{cid}")
    def load_view(cid: str):
        driver(cid, "eload")
        return said(lambda: discharge.view(cid))

    @api.post("/api/loads/{cid}/here")
    def load_here(cid: str):
        """A page is looking on. Without this a test is paused after LEASE seconds."""
        discharge.renew(cid)
        return {"ok": True}

    @api.post("/api/loads/{cid}/prepare")
    def load_prepare(cid: str, data: dict = Body(...)):
        driver(cid, "eload")
        return said(lambda: discharge.prepare_resume(cid) if data.get("resume") else discharge.prepare(cid, data.get("test")))

    @api.post("/api/loads/{cid}/start")
    def load_start(cid: str, data: dict = Body(...)):
        driver(cid, "eload")
        return said(lambda: discharge.resume(cid, data.get("token")) if data.get("resume") else discharge.start(cid, data.get("test"), data.get("token")))

    @api.post("/api/loads/{cid}/stop")
    def load_stop(cid: str, data: dict = Body(default={})):
        driver(cid, "eload")
        return said(lambda: discharge.stop(cid, data.get("finish") is True))

    @api.post("/api/loads/{cid}/clear")
    def load_clear(cid: str):
        discharge.clear(cid)
        return {"ok": True}

    # The demo: what somebody would do with their hands ----------------------------------------------------

    @api.post("/api/pretend/{cid}")
    def pretend(cid: str, data: dict = Body(...)):
        run = poller.run(cid)
        if run is None or not getattr(run.driver, "simulated", False) or not hasattr(run.driver, "pretend"):
            raise HTTPException(400, "That is a real device: do it with your hands.")
        scene = data.get("scene")
        if scene not in [s[0] for s in run.driver.pretend["scenes"]]:
            raise HTTPException(400, "Choose one of the scenes.")
        run.driver.pretend["pick"](scene)
        return {"ok": True}

    return api
