import re
import io
import json
import tarfile
from pathlib import Path

import pytest

from conftest import AUTH
from ddtlib import manifest

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / "examples" / "catalog"

PI_DEVICE = {"slug": "benchpi", "name": "Bench Pi", "role": "dev", "kind": "pi", "address": "192.0.2.10",
             "ssh_user": "pi", "screen": "Raspberry Pi Touch Display 2 (7 in)", "rotation": "270",
             "accessories": "FTDI RS485 adapter\nKinect v2", "tags": "usb3", "power": "27 W USB-C"}


def tgz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def publish(client, name: str, data: bytes | None = None):
    text = (ROOT / "tools" / name / "tool.toml").read_text()
    assert client.put(f"/ddt/api/v1/tools/{name}", content=text, headers=AUTH).status_code == 200
    data = data if data is not None else tgz({"install.sh": b"#!/bin/sh\n"})
    res = client.put(f"/ddt/api/v1/tools/{name}/bundle?repo=X&commit=abc123&dirty=false", content=data, headers=AUTH)
    assert res.status_code == 200, res.text
    return res.json()["id"]


def test_every_manifest_in_the_repo_is_valid():
    tools = manifest.all_tools(ROOT)
    assert {t["name"] for t in tools} == {"hello-bench", "camera-bench", "serial-monitor", "sensor-firmware"}
    monitor = next(t for t in tools if t["name"] == "serial-monitor")
    assert "busmon.service" in monitor["start"] and "busmon-firmware.service" not in monitor["start"]


@pytest.mark.parametrize("bad", [
    'name = "x"\nport = 1',
    'name = "ok-tool"\nport = 70000',
    'name = "ok-tool"\nport = 80\n[[accessories]]\nname = "a"\nusb = "zzzz"',
    'name = "ok-tool"\nport = 80\n[source]\nrepo = "../etc"\ninstall = "x"\nunits = ["a.service"]\n'
    '[[source.files]]\nfrom = "a"',
    'name = "ok-tool"\nkind = "esp32"',
])
def test_bad_manifests_are_refused(bad):
    with pytest.raises(manifest.ManifestError):
        manifest.parse(bad)


def test_overview_and_device_pages(client):
    res = client.post("/ddt/devices/new", data=PI_DEVICE, follow_redirects=False)
    assert res.status_code == 303
    client.post("/ddt/devices/new", data={"slug": "mainserver", "name": "Main server", "role": "production",
                                          "kind": "server", "address": "192.0.2.1"})
    publish(client, "camera-bench")
    page = client.get("/ddt/").text
    assert "Bench Pi" in page and "Main server" in page and "Production" in page
    assert "Camera bench" in client.get("/ddt/tools").text
    page = client.get("/ddt/devices/benchpi").text
    assert "Not read yet" in page
    assert 'aria-current="page">I/O' not in page and "?tab=io" in page
    page = client.get("/ddt/devices/benchpi?tab=config").text
    assert "Raspberry Pi Touch Display 2" in page and "FTDI RS485 adapter" in page
    page = client.get("/ddt/devices/benchpi?tab=io").text
    assert "Interfaces" in page and "Flashing Station" in page and "Restart Device" in page
    assert client.get("/ddt/devices/benchpi?tab=nonsense").status_code == 200
    assert "watched" not in page
    assert "never deploys" in client.get("/ddt/devices/mainserver").text


def test_device_form_rejects_bad_values(client):
    bad = dict(PI_DEVICE, address="-oProxyCommand=x")
    res = client.post("/ddt/devices/new", data=bad)
    assert res.status_code == 400 and "Address" in res.text
    bad = dict(PI_DEVICE, ssh_key="../../etc/passwd")
    assert client.post("/ddt/devices/new", data=bad).status_code == 400


def test_cross_site_posts_are_refused(client):
    res = client.post("/ddt/devices/new", data=PI_DEVICE, headers={"origin": "https://evil.example"})
    assert res.status_code == 403


def test_unknown_host_is_refused(client):
    assert client.get("/ddt/", headers={"host": "other.example"}).status_code == 421


def test_publish_needs_the_key(client):
    text = (ROOT / "tools" / "camera-bench" / "tool.toml").read_text()
    assert client.put("/ddt/api/v1/tools/kinect-bench", content=text).status_code == 401
    assert client.put("/ddt/api/v1/tools/kinect-bench", content=text,
                      headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.put("/ddt/api/v1/tools/hello-bench", content=text, headers=AUTH).status_code == 422


def test_bundle_must_match_the_kind(client):
    text = (ROOT / "tools" / "sensor-firmware" / "tool.toml").read_text()
    client.put("/ddt/api/v1/tools/sensor-firmware", content=text, headers=AUTH)
    res = client.put("/ddt/api/v1/tools/sensor-firmware/bundle", content=tgz({"a": b"b"}), headers=AUTH)
    assert res.status_code == 422
    image = b"\xe9" + b"\0" * 2048
    assert client.put("/ddt/api/v1/tools/sensor-firmware/bundle", content=image, headers=AUTH).status_code == 200


def test_production_devices_are_never_changed(client):
    client.post("/ddt/devices/new", data={"slug": "prodpi", "role": "production", "kind": "pi",
                                          "address": "192.0.2.2", "ssh_user": "root"})
    publish(client, "camera-bench")
    res = client.post("/ddt/devices/prodpi/jobs", data={"tool": "camera-bench", "action": "install"})
    assert res.status_code == 400 and "production" in res.text


def test_install_runs_through_flight(client, monkeypatch):
    from ddtlib import flight

    from ddt_console import jobs
    calls = []
    monkeypatch.setattr(flight, "inspect", lambda host, tools: {
        "units": {"busmon.service": {"active": "active", "enabled": "enabled", "present": True}},
        "installed": {}, "usb": [{"id": "045e:02c4", "product": "Kinect"}], "displays": [], "net": []})
    monkeypatch.setattr(flight, "stop", lambda host, tool, log=None: calls.append(("stop", tool["name"])))
    monkeypatch.setattr(flight, "install", lambda host, tool, data, meta, start, log, key="":
                        calls.append(("install", tool["name"], start, host.target)))
    client.post("/ddt/devices/new", data=PI_DEVICE)
    publish(client, "camera-bench")
    publish(client, "serial-monitor")
    res = client.post("/ddt/devices/benchpi/jobs", data={"tool": "camera-bench", "action": "install"},
                      follow_redirects=False)
    job_id = int(res.headers["location"].rsplit("/", 1)[1])
    jobs.run(job_id)
    # The pump monitor holds the screen, so it is stopped before the Kinect bench goes in.
    assert calls == [("stop", "serial-monitor"), ("install", "camera-bench", True, "pi@192.0.2.10")]
    j = client.get(f"/ddt/jobs/{job_id}/status").json()
    assert j["state"] == "ok"
    page = client.get("/ddt/").text
    assert "Bench Pi" in page and "Install" in page


def test_flash_uses_the_device_password(client, monkeypatch):
    from ddt_console import jobs, ota
    seen = {}

    def fake_flash(address, port, password, image, noise_psk=None, log=None):
        seen.update(address=address, port=port, password=password, image=Path(image).read_bytes()[:1])

    monkeypatch.setattr(ota, "flash", fake_flash)
    client.post("/ddt/devices/new", data={"slug": "feather", "kind": "esp32", "address": "192.0.2.20",
                                          "ota_secret": "board-ota"})
    text = (ROOT / "tools" / "sensor-firmware" / "tool.toml").read_text()
    client.put("/ddt/api/v1/tools/sensor-firmware", content=text, headers=AUTH)
    client.put("/ddt/api/v1/tools/sensor-firmware/bundle", content=b"\xe9" + b"\0" * 2048, headers=AUTH)
    res = client.post("/ddt/devices/feather/jobs", data={"tool": "sensor-firmware", "action": "flash"},
                      follow_redirects=False)
    jobs.run(int(res.headers["location"].rsplit("/", 1)[1]))
    assert seen == {"address": "192.0.2.20", "port": 3232, "password": "ota-pass", "image": b"\xe9"}


def test_proxy_routes_absolute_paths_back_to_the_tool(client, monkeypatch):
    import httpx

    from ddt_console import proxy
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("cookie")))
        if request.url.path == "/go":
            return httpx.Response(302, stream=httpx.ByteStream(b""), headers={"location": "/elsewhere"})
        return httpx.Response(200, stream=httpx.ByteStream(b"tool page"), headers={"x-frame-options": "DENY"})

    monkeypatch.setattr(proxy, "CLIENT", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.post("/ddt/devices/new", data=PI_DEVICE)
    publish(client, "camera-bench")
    res = client.get("/open/benchpi/camera-bench/", headers={"cookie": "p_session=secret; tool=1"})
    assert res.text == "tool page" and "x-frame-options" not in res.headers
    assert seen[-1] == ("http://192.0.2.10:8090/", "tool=1")
    res = client.get("/stats.json", headers={"referer": "http://testserver/open/benchpi/camera-bench/"})
    assert res.text == "tool page" and seen[-1][0] == "http://192.0.2.10:8090/stats.json"
    res = client.get("/open/benchpi/camera-bench/go", follow_redirects=False)
    assert res.headers["location"] == "/open/benchpi/camera-bench/elsewhere"
    assert client.get("/open/benchpi/unknown-tool/").status_code == 404
    client.cookies.clear()
    assert client.get("/stats.json").status_code == 404


def test_healthz(client):
    assert client.get("/ddt/healthz").json()["ok"] is True


def test_app_css_uses_tokens_only():
    css = (REPO / "console" / "ddt_console" / "static" / "app.css").read_text()
    assert "999px" not in css
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|oklch\(", css)


def test_theme_follows_the_cookie(client):
    client.cookies.update({"ui_theme": "jade", "ui_mode": "dark"})
    page = client.get("/ddt/").text
    assert 'data-theme="jade"' in page and 'class="dark"' in page
    assert '/ddt/static/uibroker/base.css' in page
    client.cookies.set("ui_theme", "<x>")
    assert 'data-theme="ink"' in client.get("/ddt/").text
    client.cookies.clear()
    assert client.get("/ddt/static/uibroker/theme-switcher.js").status_code == 200


def test_hello_bench_bundles_without_tests_or_venv(tmp_path):
    from ddtlib import bundle
    tool = manifest.load(ROOT / "tools" / "hello-bench" / "tool.toml")
    data, meta = bundle.pi_bundle(tool, ROOT)
    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
    assert "deploy/hello-bench.service" in names and "hello_bench/__main__.py" in names
    assert not any(".venv" in n or "__pycache__" in n for n in names)
    assert meta["format"] == "tar.gz" and tool["units"] == ["ddt-hello-bench.service"]


def test_addon_library_and_matching(client):
    client.post("/ddt/devices/new", data=PI_DEVICE)
    publish(client, "serial-monitor")
    res = client.post("/ddt/addons/new", data={"name": "USB RS485 adapter", "category": "serial",
                                              "usb": "0403:6001", "quantity": "1", "location": "Drawer 3",
                                              "device": "benchpi"}, follow_redirects=False)
    assert res.status_code == 303
    assert client.post("/ddt/addons/new", data={"name": "x", "usb": "nope"}).status_code == 400
    assert "Drawer 3" in client.get("/ddt/addons").text
    assert "USB RS485 adapter" in client.get("/ddt/devices/benchpi?tab=tools").text
    assert "On benchpi" in client.get("/ddt/tools/serial-monitor").text
    res = client.post("/ddt/api/v1/addons", json=[{"name": "HDMI capture card", "category": "capture",
                                                   "usb": "1e4e:7103"}], headers=AUTH)
    assert res.json() == {"saved": 1}
    client.post("/ddt/api/v1/addons", json=[{"name": "HDMI capture card", "category": "capture",
                                             "location": "Bench"}], headers=AUTH)
    page = client.get("/ddt/addons").text
    assert page.count("HDMI capture card") == 1 and "Bench" in page


def test_device_import(client):
    res = client.post("/ddt/api/v1/devices", json=[dict(PI_DEVICE, accessories=["Fan", "Case"])], headers=AUTH)
    assert res.json() == {"saved": 1}
    assert "Case" in client.get("/ddt/devices/benchpi?tab=config").text
    assert client.post("/ddt/api/v1/devices", json=[{"slug": "x"}], headers=AUTH).status_code == 422


def test_device_page_shows_what_it_is_in_use_for(client):
    client.post("/ddt/devices/new", data=dict(PI_DEVICE, purpose="Vacuum bench, run by hand",
                                              web_url="http://192.0.2.10:8080/"))
    page = client.get("/ddt/devices/benchpi").text
    assert "In Use" in page and "Vacuum bench, run by hand" in page and "Nothing from the console" not in page and 'href="http://192.0.2.10:8080/"' in page
    bad = client.post("/ddt/devices/benchpi/edit", data=dict(PI_DEVICE, web_url="javascript:alert(1)"))
    assert bad.status_code == 400 and "Web page must be" in bad.text


def test_in_use_prefers_running_then_last_loaded():
    from ddt_console import store
    d = {"slug": "x"}
    a = {"tool": {"name": "a"}, "state": "stopped"}
    b = {"tool": {"name": "b"}, "state": "running"}
    assert store.current_use(d, [a, b], {"tool": "a"}) == {"kind": "running", "tools": [b]}
    b["state"] = "stopped"
    assert store.current_use(d, [a, b], {"tool": "a", "finished": "t"})["tools"] == [a]
    assert store.current_use(d, [a, b], None) == {"kind": "note", "tools": []}


def test_inspect_drops_readings_a_board_does_not_have():
    from ddtlib import flight

    class FakeHost:
        def run(self, script, timeout=None, stdin=None):
            return ('input_volts="Command not registered"\nvolts=1.3500V\n'
                    "display=card0-Writeback-1 unknown\ndisplay=card0-HDMI-A-1 connected\n")

    parsed = flight.inspect(FakeHost(), [])
    assert "input_volts" not in parsed and parsed["volts"] == "1.3500V"
    assert [x["connector"] for x in parsed["displays"]] == ["HDMI-A-1"]


def test_a_shared_kiosk_unit_does_not_start_another_mode():
    from ddtlib import flight
    tool = {"name": "tub-control", "units": ["tub-web.service", "kiosk.service"],
            "start": ["tub-web.service", "kiosk.service"]}
    unit = lambda active: {"active": active, "enabled": "enabled", "present": True}
    facts = {"installed": {}, "units": {"tub-web.service": unit("inactive"), "kiosk.service": unit("active")}}
    assert flight.tool_state(tool, facts) == "stopped"
    facts["units"]["tub-web.service"] = unit("active")
    assert flight.tool_state(tool, facts) == "running"
    facts["units"]["kiosk.service"] = unit("failed")
    assert flight.tool_state(tool, facts) == "partial"


def test_a_catalog_tool_with_a_kiosk_gets_its_screen_unit():
    from ddtlib import flight, kiosk
    tool = manifest.parse('name = "bench-panel"\nport = 8750\nkiosk = "/?layout=kiosk"\nclaims = ["screen"]\n')
    assert tool["units"] == ["ddt-bench-panel.service", "ddt-bench-panel-kiosk.service"]
    assert tool["start"] == tool["units"]
    text = kiosk.unit(tool)
    assert "http://127.0.0.1:8750/?layout=kiosk" in text and "exit $$?" in text
    assert "ExecStartPost" not in text and "PartOf=ddt-bench-panel.service" in text
    # On a device with no screen the kiosk is not installed, and the tool still counts as running.
    unit = lambda active: {"active": active, "enabled": "enabled", "present": True}
    facts = {"installed": {}, "units": {"ddt-bench-panel.service": unit("active"),
                                        "ddt-bench-panel-kiosk.service": {"active": "inactive", "enabled": "",
                                                                          "present": False}}}
    assert flight.tool_state(tool, facts) == "running"
    facts["units"]["ddt-bench-panel-kiosk.service"] = unit("failed")
    assert flight.tool_state(tool, facts) == "partial"


@pytest.mark.parametrize("bad", ['kiosk = "no-slash"', 'kiosk = "/a b"', 'kiosk = "/%n"', 'kiosk = "/\\"x"'])
def test_bad_kiosk_paths_are_refused(bad):
    with pytest.raises(manifest.ManifestError):
        manifest.parse(f'name = "bench-panel"\nport = 8750\n{bad}\n')


def test_a_source_tool_cannot_ask_for_a_kiosk():
    with pytest.raises(manifest.ManifestError, match="kiosk"):
        manifest.parse('name = "x-tool"\nport = 1\nkiosk = "/"\n[source]\nrepo = "r"\ninstall = "i"\n'
                       'units = ["a.service"]\n[[source.files]]\nfrom = "a"\n')


@pytest.mark.parametrize("line, want", [("LANG=en_US.UTF-8", ["--lang=en-US", "--accept-lang=en-US,en"]), ('LANG="de_DE.UTF-8"', ["--lang=de-DE", "--accept-lang=de-DE,de"]),
                                        ("LANG=C.UTF-8", []), ("", [])])
def test_the_kiosk_browser_speaks_the_devices_language(tmp_path, line, want):
    import os
    import subprocess

    from ddtlib import kiosk
    (tmp_path / "locale").write_text(line + "\n")
    browser = tmp_path / "chromium"
    browser.write_text('#!/bin/sh\nfor a in "$@"; do echo "$a"; done\n')
    browser.chmod(0o755)
    script = kiosk.LAUNCHER_SCRIPT.replace("/etc/default/locale", str(tmp_path / "locale")).replace("wayvnc", "no-vnc-here").replace("/etc/ddt/screen", str(tmp_path / "screen"))
    done = subprocess.run(["sh", "-c", script, "kiosk", "http://127.0.0.1:1/"], capture_output=True, text=True, check=True,
                          env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path), "RUNTIME_DIRECTORY": str(tmp_path / "run")})
    args = done.stdout.splitlines()
    assert [a for a in args if "lang" in a] == want and args[-1] == "http://127.0.0.1:1/"


def test_a_kiosk_screen_can_be_turned_and_its_touch_turns_with_it():
    from ddtlib import kiosk
    assert "wlr-randr --output" in kiosk.LAUNCHER_SCRIPT and "/etc/ddt/screen" in kiosk.LAUNCHER_SCRIPT
    # The profile (theme, finish) is kept in the user's home; only the cache is in the runtime directory.
    assert '--user-data-dir="$profile" --disk-cache-dir="$dir/cache"' in kiosk.LAUNCHER_SCRIPT and 'profile="${HOME:-' in kiosk.LAUNCHER_SCRIPT
    assert "wlr-randr" in kiosk.PACKAGES
    conf, rule = kiosk.screen_files(180)
    assert "rotate=180" in conf and 'LIBINPUT_CALIBRATION_MATRIX}="-1 0 1 0 -1 1"' in rule
    with pytest.raises(ValueError):
        kiosk.screen_files(45)


def test_the_built_in_tools_are_valid_and_the_launcher_is_the_home_screen():
    tools = {t["name"]: t for t in manifest.all_tools(REPO)}
    assert {"launcher", "stream-deck", "workbench"} <= set(tools)
    assert tools["launcher"]["home"] and tools["launcher"]["units"][-1] == "ddt-launcher-kiosk.service"
    assert tools["stream-deck"]["udev"] and "plugdev" in tools["stream-deck"]["groups"]
    assert tools["workbench"]["deck"] == "/api/deck" and not tools["workbench"]["home"]
    assert (REPO / "tools" / "stream-deck" / "deploy" / "stream-deck.rules").read_text().count('"0fd9"') == 2


@pytest.mark.parametrize("bad, says", [
    ('home = true\n', "home needs kiosk"),
    ('kiosk = "/"\nhome = "yes"\n', "home is true or false"),
    ('udev = 1\n', "udev is true or false"),
    ('deck = "api/deck"\n', "deck is a path"),
])
def test_home_udev_and_deck_are_checked(bad, says):
    with pytest.raises(manifest.ManifestError, match=says):
        manifest.parse(f'name = "bench-panel"\nport = 8750\n{bad}')


def test_a_source_tool_cannot_be_the_home_screen_or_bring_a_udev_rule():
    for flag in ("home", "udev"):
        with pytest.raises(manifest.ManifestError, match="catalog tools"):
            manifest.parse(f'name = "x-tool"\nport = 1\n{flag} = true\n[source]\nrepo = "r"\ninstall = "i"\n'
                           'units = ["a.service"]\n[[source.files]]\nfrom = "a"\n')


def test_with_a_home_screen_installed_the_screen_is_shared():
    from ddtlib import flight
    bench = manifest.parse('name = "workbench"\nport = 8760\nkiosk = "/panel"\nclaims = ["screen"]\n')
    other = manifest.parse('name = "camera-wall"\nport = 8790\nkiosk = "/"\nclaims = ["screen", "camera"]\n')
    assert flight.conflicts(bench, [other]) == [other]
    assert flight.conflicts(bench, [other], shared_screen=True) == []
    cam = manifest.parse('name = "camera-two"\nport = 8791\nclaims = ["screen", "camera"]\n')
    assert flight.conflicts(cam, [other], shared_screen=True) == [other]


class FakeHost:
    def __init__(self, answers):
        self.answers, self.ran = answers, []

    def run(self, cmd, stdin=None, check=True):
        self.ran.append(cmd)
        for key, out in self.answers.items():
            if key in cmd:
                return out
        return ""


def test_the_home_tool_is_found_from_the_install_records_and_takes_the_screen():
    from ddtlib import flight
    host = FakeHost({"grep -ls": "/etc/ddt/launcher.json\n", "for f in /etc/systemd/system":
                     "ddt-launcher-kiosk.service\nddt-workbench-kiosk.service\n"})
    assert flight.home_tool(host) == "launcher" and flight.home_tool(host, "launcher") == ""
    launcher = manifest.parse('name = "launcher"\nport = 8700\nkiosk = "/"\nhome = true\n')
    said = []
    flight.take_screen(host, launcher, said.append)
    removed = [c for c in host.ran if "disable" in c]
    assert len(removed) == 1 and "ddt-workbench-kiosk.service" in removed[0]
    assert "turned off ddt-workbench-kiosk.service" in said[0]


def test_the_screen_gate_drops_input_unless_driving():
    from ddt_console.screen import Gate
    hello = b"RFB 003.008\n" + b"\x01" + b"\x01"
    enc = b"\x02\x00\x00\x02" + b"\x00\x00\x00\x00" + b"\xff\xff\xff\x21"
    want = b"\x03\x00\x00\x00\x00\x00\x05\x00\x02\xd0"
    tap = b"\x05\x01\x00\x10\x00\x20"
    key = b"\x04\x01\x00\x00\x00\x00\xff\x0d"
    clip = b"\x06\x00\x00\x00\x00\x00\x00\x02hi" + b"\x06\x00\x00\x00\xff\xff\xff\xfc" + b"\x01\x00\x00\x00"
    view = Gate(drive=False)
    # Split anywhere: the gate waits for whole messages.
    stream = hello + enc + tap + want + key + clip
    out = view.feed(stream[:7]) + view.feed(stream[7:20]) + view.feed(stream[20:])
    assert out == hello + enc + want
    drive = Gate(drive=True)
    assert drive.feed(stream) == stream
    with pytest.raises(ValueError):
        Gate(drive=True).feed(hello + b"\x99")
    with pytest.raises(ValueError):
        Gate(drive=False).feed(b"GET / HTTP/1.1\r\n")


def test_device_jobs_check_their_settings():
    from ddt_console import jobs, store
    assert jobs.check_params("interfaces", {"i2c": True, "spi": False}) == {"i2c": True, "spi": False}
    for bad in ({}, {"i2c": "yes"}, {"can": True}, {"i2c": True, "x": True}):
        with pytest.raises(store.Invalid):
            jobs.check_params("interfaces", bad)
    assert jobs.check_params("screen", {"rotate": 180}) == {"rotate": 180}
    with pytest.raises(store.Invalid):
        jobs.check_params("screen", {"rotate": 45})
    ok = jobs.check_params("flash-usb", {"port": "/dev/serial/by-id/usb-Silicon_Labs_CP2102-if00-port0", "baud": 921600})
    assert ok["baud"] == 921600
    for bad in ({"port": "/dev/sda"}, {"port": "/dev/ttyUSB0; reboot"}, {"port": "/dev/ttyUSB0", "baud": 9600}):
        with pytest.raises(store.Invalid):
            jobs.check_params("flash-usb", bad)
    with pytest.raises(store.Invalid):
        jobs.check_params("reboot", {"now": True})


def test_station_script_and_flash_command():
    from ddtlib import station
    text = station.script("pi")
    assert "esptool==" in text and "ModemManager" in text and station.RULES_PATH in text
    with pytest.raises(ValueError):
        station.script("pi; rm -rf /")
    cmd = station.flash_esp32_argv("/dev/ttyACM0", "/tmp/x.bin")
    assert "write-flash 0x10000" in cmd and "--port /dev/ttyACM0" in cmd
    with pytest.raises(ValueError):
        station.flash_esp32_argv("/dev/ttyACM0 --x", "/tmp/x.bin")


def test_a_tool_from_another_repository_gives_the_screen_back_to_the_home_tool():
    from ddtlib import flight
    host = FakeHost({"grep -ls": "/etc/ddt/launcher.json\n",
                     "for f in /etc/systemd/system": "ddt-launcher-kiosk.service\nmotion-demo-kiosk.service\n"
                                                     "pump-kiosk-rotation.service\n"})
    tool = {"name": "motion-demo", "title": "Motion Demo", "source": {"install": "x"}}
    said = []
    off = flight.yield_screen(host, tool, said.append)
    assert off == ["motion-demo-kiosk.service", "pump-kiosk-rotation.service"]
    assert not any("disable" in c and "ddt-launcher-kiosk" in c for c in host.ran)
    assert any("restart --no-block ddt-launcher-kiosk.service" in c for c in host.ran)
    assert "launcher keeps the screen" in said[0]
    # With no home tool on the device, the tool's own kiosk is left alone.
    bare = FakeHost({"for f in /etc/systemd/system": "motion-demo-kiosk.service\n"})
    assert flight.yield_screen(bare, tool) == [] and not any("disable" in c for c in bare.ran)


def test_a_turned_off_kiosk_from_another_repository_does_not_make_the_tool_partial():
    from ddtlib import flight
    tool = {"name": "pump-rs485", "source": {"install": "x"}, "kiosk": None,
            "units": ["pump-busmon.service", "pump-kiosk.service"],
            "start": ["pump-busmon.service", "pump-kiosk.service"]}
    facts = {"installed": ["pump-rs485"], "units": {
        "pump-busmon.service": {"active": "active", "enabled": "enabled", "present": True},
        "pump-kiosk.service": {"active": "inactive", "enabled": "disabled", "present": True}}}
    assert flight.tool_state(tool, facts) == "running"
