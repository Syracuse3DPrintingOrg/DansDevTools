"""The device's own screens: what only the device may do, files, notifications, and the root helper's checks."""

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from launcher import helper, tools
from launcher.app import create_app, on_the_device
from launcher.files import FileError, Files, clean
from launcher.watch import Notices, Watch, check

HERE = {"base_url": "http://127.0.0.1:8700", "client": ("127.0.0.1", 50000)}


@pytest.fixture
def device(tmp_path, monkeypatch):
    """Two installed tools that want the same adapter, and a helper that records what it is asked."""
    opt, etc = tmp_path / "opt", tmp_path / "etc"
    for name, port in (("one", 9101), ("two", 9102)):
        (opt / name).mkdir(parents=True)
        etc.mkdir(exist_ok=True)
        (etc / f"{name}.json").write_text(json.dumps({"tool": name, "kind": "pi", "title": name.title(), "port": port, "claims": ["screen", "usb-serial"],
                                                      "units": [f"{name}.service", f"{name}-kiosk.service"], "category": "Buses", "panel": "/touch", "commit": "abc"}))
    monkeypatch.setenv("LAUNCHER_TOOLS_DIR", str(opt))
    monkeypatch.setenv("LAUNCHER_RECORDS_DIR", str(etc))
    monkeypatch.setenv("LAUNCHER_STATE_DIR", str(tmp_path / "state"))
    sock, asked, ready = str(tmp_path / "h.sock"), [], threading.Event()
    monkeypatch.setenv("LAUNCHER_HELPER", sock)

    async def one(r, w):
        m = json.loads(await r.readline())
        asked.append(m)
        w.write((json.dumps({"ok": False, "says": "No."} if m.get("level") == 13 else {"ok": True}) + "\n").encode())
        await w.drain()
        w.close()

    loop = asyncio.new_event_loop()

    async def serve():
        s = await asyncio.start_unix_server(one, sock)
        ready.set()
        async with s:
            await s.serve_forever()
    threading.Thread(target=lambda: loop.run_until_complete(serve()), daemon=True).start()
    ready.wait(3)
    return tmp_path, asked


def test_only_the_devices_own_screen_may_change_it(device):
    _, asked = device
    acts = [("/api/device/power", {"action": "off"}), ("/api/device/brightness", {"level": 50}), ("/api/device/wifi", {"action": "scan"}),
            ("/api/tools/one/stop", {}), ("/api/settings", {"dim": 5}), ("/api/usb", {"action": "list"}), ("/api/screenshot", {}),
            ("/api/device/time", {"zone": "UTC"}), ("/api/files/delete", {"files": ["a"]}), ("/api/notices", {"title": "x"}), ("/api/device/screen", {"on": False})]
    app = create_app(watch=False)
    others = [TestClient(app, base_url="http://192.0.2.10:8700", client=("192.0.2.77", 5000)),   # another computer
              TestClient(app, base_url="http://192.0.2.10:8700", client=("127.0.0.1", 5000)),    # a proxy on this one
              TestClient(app, headers={"x-forwarded-for": "192.0.2.77"}, **HERE),
              TestClient(app, base_url="http://evil.example", client=("127.0.0.1", 5000))]       # a name pointed at loopback
    for c in others:
        for path, body in acts:
            assert c.post(path, json=body).status_code == 403, path
        assert c.post("/api/files?name=a.txt", content=b"x").status_code == 403
        assert c.get("/api/tools/one/log").status_code == 403
        assert c.get("/api/device").json()["local"] is False
    assert asked == []
    own = TestClient(app, **HERE)
    assert own.post("/api/device/brightness", json={"level": 50}).status_code == 200
    assert own.get("/api/device").json()["settings"]["level"] == 50
    assert asked == [{"do": "brightness", "level": 50}]
    assert own.post("/api/device/brightness", json={"level": 13}).json()["detail"] == "No."
    assert on_the_device.__doc__


def test_a_start_stops_what_holds_the_same_hardware(device, monkeypatch):
    _, asked = device
    running = {"one"}

    async def up(port, path, timeout=0.8):
        return (port == 9101 and "one" in running) or (port == 9102 and {"do": "start", "tool": "two"} in asked)
    monkeypatch.setattr(tools, "up", up)
    c = TestClient(create_app(watch=False), **HERE)
    assert c.get("/api/tools/two").json()["in_the_way"] == [{"name": "one", "title": "One"}]
    assert c.post("/api/tools/two/start", json={}).json()["stopped"] == ["One"]
    assert asked == [{"do": "stop", "tool": "one"}, {"do": "start", "tool": "two"}]
    assert c.post("/api/tools/nope/start", json={}).status_code == 404
    assert c.post("/api/tools/two/purge", json={}).status_code == 404


def test_a_record_gives_the_panel_and_place_and_screen_is_nobodys_claim(device):
    t = {x["name"]: x for x in tools.installed()}["one"]
    assert t["path"] == "/touch" and t["category"] == "Buses" and t["claims"] == ["usb-serial"]


def test_settings_are_checked_and_kept(device):
    tmp, _ = device
    c = TestClient(create_app(watch=False), **HERE)
    for bad in ({"dim": -1}, {"dim": True}, {"sleep": "5"}, {"pinned": ["../x"]}, {"other": 1}, {}):
        assert c.post("/api/settings", json=bad).status_code == 400
    assert c.post("/api/settings", json={"pinned": ["two"], "sleep": 0}).status_code == 200
    again = TestClient(create_app(watch=False), **HERE).get("/api/tools").json()["settings"]
    assert again["pinned"] == ["two"] and again["sleep"] == 0
    (tmp / "state/settings.json").write_text('{"dim": "soon", "sleep": 5}')
    assert TestClient(create_app(watch=False), **HERE).get("/api/tools").json()["settings"] == {"dim": 10, "sleep": 5, "pinned": None, "level": None}


def test_files_keep_what_is_there_and_stay_in_their_folder(tmp_path):
    files = Files(tmp_path / "f")
    assert files.save("../../etc/passwd", b"1")["name"] == "passwd"
    assert files.save("a.csv", b"1")["name"] == "a.csv" and files.save("a.csv", b"2")["name"] == "a (2).csv"
    assert (tmp_path / "f/a.csv").read_bytes() == b"1"
    (tmp_path / "f/link").symlink_to("/etc/hostname")
    assert "link" not in [x["name"] for x in files.listing()]
    for bad in ("../a.csv", "link", ".hidden", "nope"):
        with pytest.raises(FileError):
            files.path(bad)
    assert clean("Trace 1/2: 5 V.csv") == "2- 5 V.csv"
    with pytest.raises(FileError):
        clean("...")


def test_a_saved_page_cannot_run(device):
    c = TestClient(create_app(watch=False), **HERE)
    c.post("/api/files?name=x.html", content=b"<script>1</script>")
    r = c.get("/api/files/x.html")
    assert r.headers["content-type"] == "application/octet-stream" and "sandbox" in r.headers["content-security-policy"]


def test_an_alert_shows_once_and_again_only_after_it_went_away():
    n = Notices()
    low = [{"id": "low", "title": "Battery low", "text": "11.2 V", "tone": "warn"}]
    assert len(n.alerts("ups", low)) == 1
    assert n.alerts("ups", [{**low[0], "text": "11.1 V"}]) == [] and n.items[0]["text"] == "11.1 V"
    n.clear(n.items[0]["id"])
    assert n.alerts("ups", low) == [] and n.items == []     # put away: it does not nag
    n.alerts("ups", [])
    assert len(n.alerts("ups", low)) == 1                     # it went away and came back
    assert n.alerts("other", low)[0]["tool"] == "other"


def test_a_summary_is_cut_down_to_what_is_expected():
    got = check({"text": "x" * 500, "tone": "<b>", "alerts": [{"title": "A", "tone": "bad", "x": 1}, {"text": "no title"}, "junk"], "more": 1})
    assert len(got["text"]) == 80 and got["tone"] == "" and got["alerts"] == [{"id": "A", "title": "A", "text": "", "tone": "bad"}]
    assert check(None)["alerts"] == [] and check({"alerts": "junk"})["alerts"] == []


def test_a_tool_that_stops_by_itself_is_told_but_one_that_was_stopped_is_not():
    state, told = {"up": True}, []

    async def listing():
        return [{"name": "one", "title": "One", "port": 1, "summary": "", "up": state["up"]}]
    w = Watch(listing, lambda: {"temp": 85, "disk": {"total": 100, "free": 50}}, lambda kind, item: told.append(item["title"]))
    asyncio.run(w.look())
    assert told == ["This device is hot"]
    def go(up, seconds=0.0):
        state["up"] = up
        asyncio.run(w.look())
        if "one" in w.down:
            w.down["one"] -= seconds       # as if that long had passed
        asyncio.run(w.look())
    go(False, 20)                           # an update restarts it: nobody is told
    go(True)
    assert told == ["This device is hot"]
    go(False, 60)
    assert told[-1] == "One stopped" and w.notices.items[0]["tool"] == "one"
    go(True)
    assert not [i for i in w.notices.items if i["title"] == "One stopped"]   # and it is taken back
    w.meant["one"] = time.time()
    go(False, 60)
    assert told.count("One stopped") == 1


# The root helper ------------------------------------------------------------------------

@pytest.fixture
def root(tmp_path, monkeypatch):
    ran = []

    class Done:
        returncode, stdout, stderr = 0, b"", b""

    def run(*argv, **kw):
        ran.append(argv)
        d = Done()
        d.stdout = {"nmcli": b"wlan0:wifi:connected\n"}.get(argv[0], b"") if "DEVICE,TYPE,STATE" in argv else b""
        return d
    monkeypatch.setattr(helper, "run", run)
    monkeypatch.setattr(helper, "RECORDS", tmp_path)
    monkeypatch.setattr(helper.shutil, "which", lambda n: "/usr/bin/" + n)
    (tmp_path / "one.json").write_text(json.dumps({"units": ["one.service", "one-kiosk.service", "bad name; rm"], "start": ["one.service", "one-kiosk.service"]}))
    return ran


def ask(m):
    return helper.answer(json.dumps(m).encode())


def test_the_helper_runs_only_a_tools_own_units(root):
    assert ask({"do": "start", "tool": "one"})["ok"]
    assert root[-1] == ("systemctl", "enable", "--now", "one.service")    # the launcher has the screen: no kiosk
    ask({"do": "stop", "tool": "one"})
    assert [a[-1] for a in root[-2:]] == ["one.service", "one-kiosk.service"]
    n = len(root)
    for bad in ("launcher", "../one", "one;reboot", "", None, 5, "missing"):
        assert ask({"do": "stop", "tool": bad})["ok"] is False
    assert len(root) == n


def test_the_helper_refuses_what_it_does_not_know(root):
    for m in ({"do": "shell", "x": 1}, {"do": "power", "action": "halt"}, [], "x", {"do": "time", "zone": "../../etc/passwd"},
              {"do": "wifi", "action": "join", "ssid": "a" * 40}, {"do": "wifi", "action": "join", "ssid": "x", "password": "short"},
              {"do": "wifi", "action": "join", "ssid": "x\npsk=1", "password": "longenough"}, {"do": "brightness", "level": 0}, {"do": "brightness", "level": True}):
        a = helper.answer(json.dumps(m).encode())
        assert a["ok"] is False and a["says"], m
    assert helper.answer(b"not json")["ok"] is False


def test_a_wifi_password_is_never_on_a_command_line(root, tmp_path, monkeypatch):
    written = {}
    real_open = helper.os.open

    def keep(path, flags, mode=0o777, **kw):
        assert str(path).startswith("/etc/NetworkManager/system-connections/ddt-") and mode == 0o600
        written["path"] = tmp_path / "profile"
        return real_open(written["path"], flags, mode)
    monkeypatch.setattr(helper.os, "open", keep)
    assert ask({"do": "wifi", "action": "join", "ssid": "Bench [2]", "password": "open sesame"})["ok"]
    text = written["path"].read_text()
    assert "psk=open sesame" in text and "ssid=" + ";".join(str(b) for b in b"Bench [2]") + ";" in text
    assert not any("sesame" in str(a) for a in root)
    assert (written["path"].stat().st_mode & 0o777) == 0o600


def test_only_files_by_name_are_copied_to_a_stick(root, monkeypatch):
    monkeypatch.setattr(helper, "sticks", lambda: [{"id": "sda1"}])
    for m in ({"stick": "sda1", "files": ["../../etc/shadow"]}, {"stick": "sda1", "files": []}, {"stick": "sdb1", "files": ["a"]}, {"stick": "mmcblk0p2", "files": ["a"]}):
        assert ask({"do": "usb", "action": "copy", **m})["ok"] is False
    assert not any(a[0] == "mount" for a in root)


# Gear -----------------------------------------------------------------------------------

def usb(bus, node, vid, pid, product="", maker="", serial="", classes=("ff",)):
    at = bus / node
    at.mkdir(parents=True)
    for name, value in (("idVendor", vid), ("idProduct", pid), ("product", product), ("manufacturer", maker), ("serial", serial)):
        if value:
            (at / name).write_text(value + "\n")
    for i, c in enumerate(classes):
        (at / f"{node}:1.{i}").mkdir()
        (at / f"{node}:1.{i}" / "bInterfaceClass").write_text(c + "\n")
    return at


def test_what_is_plugged_in_is_read_without_hubs(tmp_path):
    from launcher import gadgets
    usb(tmp_path, "1-1", "2109", "3431", "USB2.0 Hub", classes=("09",))
    usb(tmp_path, "1-1.4", "10C4", "EA60", "CP2102N USB to UART", "Silicon Labs", "77")
    usb(tmp_path, "1-1.2", "0781", "5583", "Ultra Fit", "SanDisk", classes=("08",))
    (tmp_path / "1-1.4:1.0").mkdir()
    (tmp_path / "usb1").mkdir()
    assert [(g["usb"], g["name"], g["classes"]) for g in gadgets.plugged(tmp_path)] == [
        ("0781:5583", "SanDisk Ultra Fit", ["08"]), ("10c4:ea60", "Silicon Labs CP2102N USB to UART", ["ff"])]
    assert gadgets.plugged(tmp_path / "gone") == []


def test_a_gadget_finds_its_tools_the_exact_one_first():
    from launcher import gadgets
    have = [{"name": "drives", "title": "Drives", "accessories": gadgets.accessories([{"name": "Any stick", "usb_class": "08"}])},
            {"name": "bus", "title": "Bus Monitor", "accessories": gadgets.accessories([{"name": "RS-485", "usb": "0403:6001"}, {"usb": "x"}, "junk"])},
            {"name": "power", "title": "Power Monitor", "accessories": gadgets.accessories([{"name": "Meter cable", "usb": "0403:6001"}])}]
    stick, cable = {"usb": "0781:5583", "name": "Ultra Fit", "classes": ["08"]}, {"usb": "0403:6001", "name": "FT232R", "classes": ["ff"]}
    assert [m["tool"] for m in gadgets.match(stick, have)] == ["drives"]
    assert gadgets.words(cable, gadgets.match(cable, have)) == {"title": "FT232R plugged in", "text": "Tap to open Bus Monitor or Power Monitor.", "opens": ["bus", "power"]}
    assert gadgets.words(stick, gadgets.match(stick, have))["title"] == "Any stick plugged in"
    many = [{"tool": f"t{n}", "title": f"Tool {n}", "name": "Cable"} for n in range(6)]
    assert gadgets.words(cable, many)["text"] == "Tap to choose what to open it with: Tool 0, or 5 others."
    assert gadgets.match({"usb": "1111:2222", "name": "", "classes": ["03"]}, have) == []


def test_plugging_in_is_told_once_and_a_restarting_board_is_not_news():
    from launcher import gadgets
    clock, here = [0.0], [{"key": "board", "usb": "303a:1001", "name": "Board", "classes": ["ff"]}]
    told = []

    async def listing():
        return []
    have = [{"name": "sdr", "title": "SDR Monitor", "accessories": gadgets.accessories([{"name": "ESP32 board", "usb": "303a:1001"}, {"name": "Radio", "usb": "0bda:2838"}])}]
    w = Watch(listing, dict, lambda n, i: told.append(i["title"]), lambda: have, gadgets.Gadgets(lambda: list(here), lambda: clock[0]))

    def go(seconds):
        clock[0] += seconds
        asyncio.run(w.look())
    go(0)
    assert told == []                                   # it was there all along
    board = here.pop()
    go(5)
    here.append(board)
    go(5)
    assert told == []                                   # it only restarted
    here.append({"key": "radio", "usb": "0bda:2838", "name": "RTL2838", "classes": ["ff"]})
    go(5)
    go(5)
    assert told == ["Radio plugged in"] and w.notices.items[0]["opens"] == ["sdr"]
    here.pop()
    go(5)
    assert w.notices.items                              # for a minute it may be a restart
    go(61)
    assert not w.notices.items
    here.append({"key": "radio", "usb": "0bda:2838", "name": "RTL2838", "classes": ["ff"]})
    go(5)
    assert told == ["Radio plugged in"] * 2
    here.append({"key": "mouse", "usb": "046d:c077", "name": "Mouse", "classes": ["03"]})
    go(5)
    assert len(told) == 2                               # nothing here uses a mouse
    w.showing = lambda: "sdr"
    here.append({"key": "again", "usb": "0bda:2838", "name": "RTL2838", "classes": ["ff"]})
    go(5)
    assert len(told) == 2                               # its tool is on the screen already


def test_the_gear_page_lists_what_the_tools_work_with(device, monkeypatch):
    from launcher import gadgets
    record = device_record(tools.records_dir() / "one.json", accessories=[{"name": "CAN adapter", "usb": "1d50:606f", "note": "Listen first."}])
    assert record
    monkeypatch.setattr(gadgets, "plugged", lambda: [{"key": "k", "usb": "1d50:606f", "name": "CANable", "classes": ["ff"]}])
    got = TestClient(create_app(watch=False), **HERE).get("/api/gear").json()
    assert got["plugged"] == [{"name": "CANable", "usb": "1d50:606f", "tools": [{"tool": "one", "title": "One", "name": "CAN adapter"}]}]
    assert got["known"] == [{"tool": "one", "title": "One", "name": "CAN adapter", "note": "Listen first.", "usb": "1d50:606f"}]


def device_record(path, **more):
    path.write_text(json.dumps({**json.loads(path.read_text()), **more}))
    return path


# Waking ------------------------------------------------------------------------------------

def test_only_what_a_person_touches_wakes_the_screen(tmp_path):
    def one(n, name, *keys):
        at = tmp_path / f"event{n}" / "device"
        (at / "capabilities").mkdir(parents=True)
        (at / "name").write_text(name + "\n")
        bits = sum(1 << k for k in keys)
        (at / "capabilities/key").write_text(" ".join(f"{bits >> s & (1 << 64) - 1:x}" for s in range(704, -1, -64)) + "\n")
    one(0, "vc4-hdmi-0", 30, 57)                                # a television's remote
    one(1, "vc4-hdmi-0 HDMI Jack")
    one(4, "10-005d Goodix Capacitive TouchScreen", 0x14A)
    one(5, "Logitech Mouse", 0x110)
    one(6, "Keyboard", 30, 57)
    one(7, "Power Button", 116)
    assert [p.rsplit("/", 1)[1] for p in helper.wakers(tmp_path)] == ["event4", "event5", "event6"]


@pytest.mark.parametrize("early", [False, True])
def test_a_touch_turns_the_light_on_even_when_no_page_does(tmp_path, early):
    import os
    power, pipe = tmp_path / "bl_power", tmp_path / "event4"
    power.write_text("4\n")
    os.mkfifo(pipe)
    keep = os.open(pipe, os.O_RDWR | os.O_NONBLOCK)
    t = threading.Thread(target=helper.wake, args=(power, lambda: [str(pipe)]), kwargs={"settle": 0.4}, daemon=True)
    t.start()
    time.sleep(0.15)
    if early:                                                    # the finger that turned it off, still leaving the glass
        os.write(keep, bytes(24))
        time.sleep(0.1)
        assert power.read_text().strip() == "4"
    time.sleep(0.4)
    os.write(keep, bytes(24))
    t.join(3)
    os.close(keep)
    assert not t.is_alive() and power.read_text().strip() == "0"


def test_the_watch_ends_when_the_light_is_turned_on_another_way(tmp_path):
    power = tmp_path / "bl_power"
    power.write_text("4")
    t = threading.Thread(target=helper.wake, args=(power, lambda: []), daemon=True)
    t.start()
    power.write_text("0")
    t.join(3)
    assert not t.is_alive()
