"""The page's program: what it shows of made-up sockets and drives, and what it refuses."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import MIB
from usb_drives.app import create_app
from usb_drives.bench import Bench
from usb_drives.demo import USB
from usb_drives.link import Direct, Down
from usb_drives.lists import Lists, row
from usb_drives.pretend import GB, Machine, Virtual, boot_sector, pi_image
from usb_drives.root.helper import Helper
from usb_drives.shelf import Shelf
from usb_drives.store import Store

STICK = next(d for d in USB if d["path"] == "1-1.2")
HUB = next(d for d in USB if d["path"] == "1-1")


class Rig:
    """The tool without its thread: look() is called by hand, so nothing depends on time."""

    def __init__(self, home):
        self.home, self.m, self.found, self.on = home, Machine(home), [HUB], True
        self.store = Store(":memory:")
        self.helper = Helper(self.m)
        self.shelf = Shelf(self.m.images, self.store)
        self.lists = Lists(home / "lists.json", sources={"X": lambda get: []})
        self.bench = Bench(home, Direct(self.helper), scan=lambda: list(self.found), model="Raspberry Pi 4 Model B Rev 1.5", lists=self.lists, shelf=self.shelf, store=self.store, writes=lambda: self.on, holder=lambda p: "")
        self.bench.begin = lambda: self.bench
        self.client = TestClient(create_app(home, self.bench))

    def look(self, n=1):
        for _ in range(n):
            self.bench.look()

    def plug(self, disk=None, name="sda", **more):
        info = self.m.plug(name, disk or Virtual(256 * MIB), "SanDisk", "Ultra", "4C530001240717112345", files=self.home / name, **more)
        self.look()
        for _ in range(200):
            self.look()
            d = next(d for d in self.get("/api/state")["drives"] if d["name"] == name)
            if not d["reading"]:
                return {k: info[k] for k in ("name", "seq", "size", "serial", "model")}
            time.sleep(0.01)
        raise AssertionError("never read")

    def get(self, path):
        r = self.client.get(path)
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, path, body=None, status=200):
        r = self.client.post(path, json=body or {})
        assert r.status_code == status, r.text
        return r.json()

    def work(self, kind, drive, **options):
        body = {"kind": kind, "drive": drive, "options": options}
        plan = self.post("/api/plan", body)
        got = self.post("/api/run", {**body, "token": plan["token"]})
        assert self.helper.jobs[got["job"]].over.wait(30)
        self.look()
        return self.get(f"/api/job/{got['job']}")


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    with r.client:
        yield r


def test_the_page_and_the_plain_answers(rig):
    assert rig.get("/healthz")["ok"] and "USB and Drives" in rig.client.get("/").text and "__V__" not in rig.client.get("/panel").text
    assert rig.client.get("/static/touch/touch.js").status_code == 200 and rig.client.get("/favicon.ico").status_code == 200
    rig.look()
    assert rig.get("/api/summary")["text"] == "Nothing plugged in" and rig.get("/api/state")["usb"]["devices"] == []


def test_what_comes_and_goes_is_logged(rig):
    rig.look()
    rig.found = [HUB, STICK]
    rig.look(3)
    (d,) = rig.get("/api/state")["usb"]["devices"]
    assert (d["title"], d["where"], d["advice"][0]["title"]) == ("SanDisk Ultra", "Lower USB 3 socket", "Running at USB 2 speed")
    rig.found = [HUB]
    rig.look()
    events = rig.get("/api/log")["events"]
    assert [e["kind"] for e in events] == ["out", "in"] and "Lower USB 3 socket" in events[1]["text"] and events[1]["tone"] == "warn"
    assert rig.get("/api/summary")["text"] == "Nothing plugged in"


def test_what_was_in_at_the_start_is_not_news(rig):
    rig.found = [HUB, STICK]
    rig.look(2)
    assert rig.get("/api/log")["events"] == []


def test_a_plug_that_does_not_hold_is_told(rig):
    rig.look()
    for i in range(4):
        rig.found = [HUB, {**STICK, "number": 10 + i}]
        rig.look()
        rig.found = [HUB]
        rig.look()
    assert rig.get("/api/log")["events"][0]["title"] == "SanDisk Ultra keeps dropping out"
    assert rig.get("/api/state")["usb"]["problems"][0]["title"] == "Keeps dropping out" and rig.get("/api/summary")["tone"] == "bad"


def test_a_cable_that_does_not_work_shows_at_its_socket_and_is_counted(rig):
    for _ in range(9):
        rig.m.kernel.say("usb 1-1.4: device descriptor read/64, error -71")
    rig.look(2)
    (p,) = rig.get("/api/state")["usb"]["problems"]
    assert p["where"] == "Lower USB 2 socket" and p["socket"] == "b"
    (e,) = rig.get("/api/log")["events"]
    assert e["times"] == 9
    alert = rig.get("/api/summary")["alerts"][0]
    assert alert["id"] == "usb-cable-1-1.4" and alert["tone"] == "bad"
    rig.found = [HUB, {**STICK, "path": "1-1.4"}]       # another cable: it starts
    rig.look()
    assert rig.get("/api/state")["usb"]["problems"] == []


def test_a_fake_is_found_and_stays_known(rig):
    drive = rig.plug(Virtual(64 * GB // MIB * MIB, 8 * GB // MIB * MIB, "wraps"))
    before = rig.get("/api/state")["drives"][0]
    assert before["word"] == "NOT TESTED" and before["claims"] == "64 GB"
    job = rig.work("quick", drive)
    assert job["outcome"]["word"] == "FAKE" and job["outcome"]["title"] == "It holds 8 GB, not 64 GB" and job["curves"]["write"]
    after = rig.get("/api/state")["drives"][0]
    assert (after["word"], after["tone"]) == ("FAKE", "bad")
    for _ in range(100):
        rig.look()
        after = rig.get("/api/state")["drives"][0]
        if after["says"]:
            break
        time.sleep(0.01)
    assert after["says"] == "Nothing but the marks of a test"
    csv = rig.client.get("/api/work.csv").text
    assert "SanDisk Ultra" in csv and ",fake,8.0," in csv
    assert rig.get("/api/work")["work"][0]["outcome"]["word"] == "FAKE"


def test_nothing_starts_without_the_token_for_exactly_it(rig):
    drive = rig.plug()
    body = {"kind": "erase", "drive": drive, "options": {"fs": "", "label": "", "whole": False}}
    assert "Look at it again" in rig.post("/api/run", {**body, "token": "x"}, 409)["detail"]
    token = rig.post("/api/plan", body)["token"]
    assert rig.post("/api/run", {**body, "options": {**body["options"], "whole": True}, "token": token}, 409)
    token = rig.post("/api/plan", body)["token"]
    assert rig.post("/api/run", {**body, "token": token})["job"]
    rig.post("/api/run", {**body, "token": token}, 409)        # good once


def test_writes_off_stops_all_that_writes_and_nothing_else(rig):
    drive = rig.plug()
    rig.on = rig.m.on = False
    for kind in ("quick", "full", "speed", "erase", "write", "clone", "put"):
        got = rig.post("/api/plan", {"kind": kind, "drive": drive, "options": {"onto": drive} if kind == "clone" else {}}, 409)
        assert "Writes are off" in got["detail"], kind
    assert rig.work("check", drive)["outcome"]["word"] == "READS WELL"
    assert rig.m.drives["sda"]["disk"].store.starts == []


def test_a_plan_names_what_is_lost(rig):
    disk = Virtual(256 * MIB)
    disk.write(pi_image(), 0)
    drive = rig.plug(disk)
    plan = rig.post("/api/plan", {"kind": "full", "drive": drive})
    assert plan["erases"] and plan["drive"] == "SanDisk Ultra, 268 MB" and plan["was"] == "Raspberry Pi OS of 2026-12-22"
    rig.post("/api/plan", {"kind": "full", "drive": {**drive, "seq": 1}}, 409)


def test_an_image_with_settings_and_the_password_goes_nowhere(rig):
    (rig.m.images / "2026-12-22-raspios-trixie-arm64.img").write_bytes(pi_image())
    rig.shelf.note("2026-12-22-raspios-trixie-arm64.img", title="Raspberry Pi OS (64-bit)")
    drive = rig.plug()
    settings = {"form": "cloudinit-rpi", "host": "garage-pi", "user": "sam", "password": "correct horse", "ssh": "password", "ssid": "Shop", "wifi": "battery staple", "country": "US", "use_kept": True}
    bad = rig.post("/api/plan", {"kind": "write", "drive": drive, "options": {"source": {"in": "images", "name": "x.img"}, "settings": {**settings, "host": "a b"}}}, 400)
    assert "host name" in bad["detail"]
    job = rig.work("write", drive, source={"in": "images", "name": "2026-12-22-raspios-trixie-arm64.img"}, settings=settings, eject=True)
    assert job["outcome"]["word"] == "READY" and job["outcome"]["title"] == "Raspberry Pi OS (64-bit) is on it" and job["result"]["ejected"], job
    places = rig.get("/api/places")
    assert places["kept"]["host"] == "garage-pi" and places["has"] == {"password": True, "wifi": "Shop"} and "America/New_York" in places["zones"]
    everything = json.dumps([job, places, rig.get("/api/state"), rig.get("/api/work")]) + "".join(rig.store.db.iterdump())
    assert "correct horse" not in everything and "battery staple" not in everything and "$6$" not in everything
    # The next card takes them again without their being typed, and only for the same user.
    drive = rig.plug()
    again = {**settings, "password": "", "wifi": ""}
    assert rig.work("write", drive, source={"in": "images", "name": "2026-12-22-raspios-trixie-arm64.img"}, settings=again)["outcome"]["word"] == "READY"
    rig.look()
    drive = rig.plug()
    rig.post("/api/plan", {"kind": "write", "drive": drive, "options": {"source": {"in": "images", "name": "2026-12-22-raspios-trixie-arm64.img"}, "settings": {**again, "user": "eve"}}}, 400)


def test_a_download_is_written_to_the_drive_it_was_held_for(rig):
    from usb_drives.demo import Web
    site = Web()
    rig.shelf.open = site.open
    rig.lists.rows = {"X": site.rows()}
    ident = rig.lists.rows["X"][0]["id"]
    drive = rig.plug()
    body = {"kind": "write", "drive": drive, "options": {"source": {"in": "list", "id": ident}}}
    got = rig.post("/api/run", {**body, "token": rig.post("/api/plan", body)["token"]})
    assert got["download"] and rig.shelf.now.over.wait(20) and rig.shelf.now.state == "done", rig.shelf.now.says
    job = next(iter(rig.helper.jobs.values()))
    assert job.over.wait(20) and job.state == "done"
    # The same with the stick swapped while it downloads: the image stays, the new stick is left alone.
    rig.shelf.delete(rig.shelf.now.name)
    old = rig.plug()
    body = {"kind": "write", "drive": old, "options": {"source": {"in": "list", "id": ident}}}
    rig.post("/api/run", {**body, "token": rig.post("/api/plan", body)["token"]})
    rig.plug()
    assert rig.shelf.now.over.wait(20) and rig.shelf.now.state == "failed" and "did not start" in rig.shelf.now.says and rig.shelf.items()
    assert rig.m.drives["sda"]["disk"].store.starts == []


def test_files_on_a_drive_are_handed_over_and_never_shown(rig):
    disk = Virtual(256 * MIB)
    disk.write(boot_sector("fat32", disk.size, "DATA"), 0)
    (rig.home / "sda").mkdir()
    (rig.home / "sda" / "ü page.html").write_text("<script>1</script>")
    drive = rig.plug(disk)
    assert rig.post("/api/drive/dir", {"drive": drive, "number": 0, "path": []})["rows"][0]["name"] == "ü page.html"
    r = rig.client.get("/api/drive/file", params={"drive": json.dumps(drive), "number": 0, "path": json.dumps(["ü page.html"])})
    assert r.text == "<script>1</script>" and r.headers["content-type"] == "application/octet-stream" and r.headers["content-disposition"].startswith("attachment") and "sandbox" in r.headers["content-security-policy"]
    for path in ('["..", "x"]', "x", '["/etc/passwd"]'):
        assert rig.client.get("/api/drive/file", params={"drive": json.dumps(drive), "number": 0, "path": path}).status_code in (400, 409)


def test_an_ejected_drive_is_gone_from_the_list(rig):
    drive = rig.plug()
    assert rig.post("/api/drive/eject", {"drive": drive})["ok"]
    rig.look()
    assert rig.get("/api/state")["drives"] == []


def test_when_the_helper_is_away_the_page_says_so_and_shows_no_drives(rig):
    rig.plug()

    class Away:
        def ask(self, do, **m):
            raise Down("The part of this tool that works with drives is not answering.")
    rig.bench.link = Away()
    rig.look()
    s = rig.get("/api/state")
    assert s["drives"] == [] and "not answering" in s["why"]
    assert rig.client.post("/api/image", json={"source": {}}).status_code == 503


def test_work_that_was_going_on_when_the_device_restarted_is_not_left_running(rig):
    v = {"id": "abc", "started": 1.0, "ended": 0.0, "kind": "write", "state": "running", "why": "", "says": "", "firm": True, "drive": {"size": 5}, "about": {}, "result": {}, "other": None, "phase": "", "phase_id": "", "pct": 4, "done": 1, "total": 2, "rate": None, "left": None, "bad": 0}
    rig.store.work(v)
    rig.look()
    (w,) = rig.get("/api/work")["work"]
    assert w["state"] == "failed" and "restarted" in w["outcome"]["text"]


def test_sockets_are_learned(rig):
    assert not rig.get("/api/state")["usb"]["board"]["checked"]
    got = rig.post("/api/sockets", {"sockets": {"a": "1-1.1", "b": "1-1.2", "c": "1-1.3", "d": "1-1.4"}})
    assert got["checked"] and next(s for s in got["sockets"] if s["id"] == "a")["ports"] == ["1-1.1", "2-1"]
    rig.post("/api/sockets", {"sockets": {"a": "1-1.1", "b": "2-1"}}, 400)      # the two halves of one socket
    rig.post("/api/sockets", {"sockets": {"z": "1-1.1"}}, 400)
    rig.post("/api/sockets", {"sockets": {"a": "../x"}}, 400)
    assert not rig.post("/api/sockets", {"reset": True})["checked"]


@pytest.mark.parametrize("path,body", [("/api/plan", {"kind": "format"}), ("/api/plan", {"kind": "quick", "drive": "sda"}), ("/api/plan", {"kind": "quick", "drive": {"name": "sda"}}), ("/api/plan", {"kind": "quick", "options": []}), ("/api/run", {"kind": 5}), ("/api/drive/format", {"drive": {}}),
                                       ("/api/drive/eject", {}), ("/api/download", {"id": "nope"}), ("/api/images/delete", {"name": "../usb.db"}), ("/api/clear", {"what": "all"}), ("/api/keys", {"user": "a/b"}), ("/api/keys", {"user": "x" * 70}), ("/api/image", {"source": {"in": "images", "name": "../usb.db"}})])
def test_nonsense_is_refused_with_a_sentence(rig, path, body):
    r = rig.client.post(path, json=body)
    assert 400 <= r.status_code < 500 and r.json()["detail"]


def test_another_sites_page_cannot_act(rig):
    r = rig.client.post("/api/clear", json={"what": "events"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403


def test_a_drive_that_names_itself_like_a_formula(rig):
    disk = Virtual(256 * MIB)
    rig.m.plug("sda", disk, "=cmd()", "x", "+1")
    rig.look()
    rig.work("check", {k: rig.m.drives["sda"]["info"][k] for k in ("name", "seq", "size", "serial", "model")})
    assert ",'=cmd() x,'+1," in rig.client.get("/api/work.csv").text


def test_two_hundred_files_and_a_long_log(rig):
    rig.look()
    for i in range(250):
        rig.store.event("in", f"Thing {i}", "x")
    assert len(rig.get("/api/log")["events"]) == 250
    folder = rig.home / "sda"
    folder.mkdir()
    for i in range(3100):
        (folder / f"{i:05}.txt").touch()
    disk = Virtual(256 * MIB)
    disk.write(boot_sector("fat32", disk.size, "DATA"), 0)
    got = rig.post("/api/drive/dir", {"drive": rig.plug(disk), "number": 0, "path": []})
    assert len(got["rows"]) == 3000 and got["more"]


def test_the_demo_is_whole_and_apart(rig):
    s = rig.get("/demo/api/state")
    assert len(s["drives"]) == 4 and s["writes"] and rig.get("/api/state")["drives"] == []
    assert rig.get("/demo/api/lists")["items"] is not None and rig.get("/demo/api/images")["items"] and rig.get("/demo/api/log")["events"]
    d = rig.get("/demo/api/device?path=1-1.2")
    assert d["usb"] == "0781:5581" and d["raw"]
