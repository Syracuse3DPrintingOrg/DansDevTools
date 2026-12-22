"""What a stranger's install rests on: the password, the modules that come along, Add Device, Add Module, and the notices."""

import io
import json
import re
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

from conftest import AUTH
from ddtlib import bundle, catalog, flight, login, manifest, module, station

REPO = Path(__file__).resolve().parents[2]
PACKED: dict = {}
PASSWORD = "correct horse battery"
KEY = "ssh-ed25519 " + "A" * 68 + " ddt-console"
GOOD = {"os": "Debian GNU/Linux 13", "family": "debian ", "arch": "x86_64", "bits": "64", "hostname": "Bench-Box.lan", "model": "Some PC",
        "python": "3.13", "systemd": "yes", "apt": "yes", "sudo": "yes", "disk": "20000000", "mem": "8000000", "net": "yes"}


@pytest.fixture(autouse=True)
def packed_once(monkeypatch):
    """DDT's own modules do not change while the tests run, so each is packed one time."""
    real = bundle.pi_bundle

    def pi_bundle(tool, root, mode="auto"):
        if Path(root) != REPO:
            return real(tool, root, mode=mode)
        if tool["name"] not in PACKED:
            PACKED[tool["name"]] = real(tool, root, mode=mode)
        data, meta = PACKED[tool["name"]]
        return data, dict(meta)
    monkeypatch.setattr(bundle, "pi_bundle", pi_bundle)


@pytest.fixture
def locked(env, monkeypatch):
    """A console with a password, as a new install has."""
    from fastapi.testclient import TestClient

    from ddt_console import about, auth, config, db
    from ddt_console.app import app
    monkeypatch.setenv("DDT_AUTH", "password")
    config.get_settings.cache_clear()
    auth._failed.clear()
    db.migrate()
    about.accept_notice()
    with TestClient(app, headers={"origin": "http://testserver"}, follow_redirects=False) as c:
        yield c


def enter(client, password=PASSWORD, **more):
    return client.post("/ddt/login", data={"password": password, **more})


# Signing in ---------------------------------------------------------------------------

def test_nothing_opens_without_signing_in(locked):
    from ddt_console.app import app
    page = locked.get("/ddt/tools?x=1", headers={"accept": "text/html"})
    assert page.status_code == 302 and page.headers["location"] == "/ddt/login?next=%2Fddt%2Ftools%3Fx%3D1"
    open_to_all = {"/ddt/healthz", "/ddt/login"}
    asked = 0

    def every(routes):
        for route in routes:
            inner = getattr(route, "original_router", None) or getattr(route, "router", None)
            yield from every(inner.routes) if inner else (route,)
    listed = list(every(app.routes))
    assert {"/ddt/setup/computer", "/ddt/settings", "/ddt/modules/new", "/ddt/devices/{slug}"} <= {getattr(r, "path", "") for r in listed}
    for route in listed:
        path = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or ()) or path in open_to_all or path.startswith("/ddt/api/v1/"):
            continue
        asked += 1
        at = re.sub(r"\{job_id\}|\{addon_id\}", "1", path)
        at = re.sub(r"\{[a-z_:]+\}", "bench", at)
        assert locked.get(at).status_code == 401, path
    assert asked > 25
    for path in ("/ddt/devices/new", "/ddt/setup/computer", "/ddt/settings/publish-key", "/ddt/notice", "/open/a/b/c"):
        assert locked.post(path).status_code == 401, path
    assert locked.get("/ddt/healthz").status_code == 200
    assert locked.get("/ddt/api/v1/tools").status_code == 401 and locked.get("/ddt/api/v1/tools", headers=AUTH).status_code == 200


def test_websockets_need_it_too(locked):
    from starlette.websockets import WebSocketDisconnect

    for path in ("/ddt/devices/bench/screen/ws", "/open/bench/scope/ws", "/ws"):
        with pytest.raises(WebSocketDisconnect) as err, locked.websocket_connect(path):
            pass
        assert err.value.code == 1008


def test_the_first_password_is_set_on_the_machine_only(locked):
    from ddt_console import auth
    page = locked.get("/ddt/login").text
    assert "No password is set yet" in page and 'name="password"' not in page
    assert enter(locked, "").status_code == 401 and enter(locked, PASSWORD).status_code == 401
    with pytest.raises(auth.Refused):
        auth.set_password("short")
    auth.set_password(PASSWORD)
    assert enter(locked, "wrong password").status_code == 401
    res = enter(locked, next="/ddt/tools")
    assert res.status_code == 303 and res.headers["location"] == "/ddt/tools"
    cookie = res.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert locked.get("/ddt/tools").status_code == 200
    # Neither the password nor the cookie is kept as it is.
    from ddt_console.config import get_settings
    raw = b"".join(p.read_bytes() for p in get_settings().data_dir.glob("console.db*"))
    assert PASSWORD.encode() not in raw and locked.cookies["ddt_session"].encode() not in raw
    locked.post("/ddt/logout")
    assert locked.get("/ddt/tools").status_code == 401


@pytest.mark.parametrize("where", ["https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)", "/ddt/login"])
def test_signing_in_never_leads_elsewhere(locked, where):
    from ddt_console import auth
    auth.set_password(PASSWORD)
    assert enter(locked, next=where).headers["location"] == "/ddt/"


def test_guessing_is_stopped_and_headers_do_not_help(locked):
    from ddt_console import auth
    auth.set_password(PASSWORD)
    for n in range(auth.TRIES):
        assert enter(locked, f"guess number {n}").status_code == 401
    res = enter(locked)
    assert res.status_code == 401 and "Too many" in res.text
    # What a proxy would say of who is there counts for nothing here.
    assert locked.get("/ddt/tools", headers={"remote-user": "admin", "remote-email": "a@example.com"}).status_code == 401


def test_a_new_password_signs_everybody_out(locked):
    from ddt_console import auth
    auth.set_password(PASSWORD)
    other = auth.start_session()
    enter(locked)
    form = {"old": PASSWORD, "new": "another long one", "again": "another long one"}
    assert locked.post("/ddt/settings/password", data={**form, "old": "wrong password"}).status_code == 400
    assert locked.post("/ddt/settings/password", data={**form, "again": "something else"}).status_code == 400
    assert auth.signed_in({"ddt_session": other})
    assert locked.post("/ddt/settings/password", data=form).status_code == 200
    assert not auth.signed_in({"ddt_session": other}) and locked.get("/ddt/tools").status_code == 200


def test_which_addresses_it_answers_to(locked):
    for host, ok in (("192.0.2.4:8795", True), ("[2001:db8::1]:8795", True), ("bench.local", True), ("bench", True),
                     ("evil.example", False), ("bench.local.evil.example", False)):
        assert (locked.get("/ddt/healthz", headers={"host": host}).status_code == 200) is ok, host


def test_an_unknown_way_to_sign_in_is_refused(monkeypatch):
    from ddt_console import config
    monkeypatch.setenv("DDT_AUTH", "none")
    with pytest.raises(ValueError):
        config.Settings()


# The console on the device itself --------------------------------------------------------

def test_a_tool_is_always_told_that_a_request_was_passed_on():
    """The launcher, the camera and the map let the device's own screen do more, and know it by 127.0.0.1 without this header."""
    from ddt_console import live, proxy

    class Asked:
        headers = {"x-forwarded-for": "127.0.0.1", "x-real-ip": "127.0.0.1", "forwarded": "for=127.0.0.1", "accept": "*/*", "cookie": "ddt_session=x; theme=1"}
        client = type("C", (), {"host": "192.0.2.7"})
    sent = proxy._request_headers(Asked)
    assert sent == {"x-forwarded-for": "192.0.2.7", "accept": "*/*", "cookie": "theme=1"}
    Asked.client = None
    assert proxy._request_headers(Asked)["x-forwarded-for"]
    assert live.CLIENT.headers["x-forwarded-for"]


def test_jobs_wait_for_a_start_and_a_cut_off_one_says_so(client, monkeypatch):
    from ddt_console import db, jobs, store
    client.post("/ddt/devices/new", data={"slug": "box", "kind": "server", "address": "127.0.0.1", "ssh_user": "ddt-deploy"})
    with db.session() as conn:
        d = store.device(conn, "box")
    first = jobs.submit("setup", d, None, None, "", start=False)
    second = jobs.submit("inspect", d, None, None, "", start=False)
    with db.session() as conn:
        conn.execute("UPDATE jobs SET state='running' WHERE id=?", (first,))
    ran = []
    monkeypatch.setattr(jobs, "run", ran.append)
    jobs.resume()
    jobs.pool(d["id"]).submit(lambda: None).result(5)
    with db.session() as conn:
        assert store.job(conn, first)["state"] == "failed" and "restarted" in store.job(conn, first)["log"]
    assert ran == [second]


# Servers ------------------------------------------------------------------------------------

def test_a_server_takes_tools_once_it_has_a_login(client):
    from ddt_console import db, jobs, modules, store
    client.post("/ddt/devices/new", data={"slug": "watched", "kind": "server", "address": "192.0.2.1"})
    client.post("/ddt/devices/new", data={"slug": "box", "kind": "server", "address": "192.0.2.2", "ssh_user": "ddt-deploy"})
    assert "?tab=tools" not in client.get("/ddt/devices/watched").text
    page = client.get("/ddt/devices/box").text
    assert "?tab=tools" in page and "?tab=io" in page
    assert "GPIO" not in client.get("/ddt/devices/box?tab=io").text and "<h2>Interfaces" not in client.get("/ddt/devices/box?tab=io").text
    modules.load_built_in()
    with db.session() as conn:
        t = store.tool(conn, "reference")
        watched, box = store.device(conn, "watched"), store.device(conn, "box")
    with pytest.raises(store.Invalid):
        jobs.submit("install", watched, t, None, "")
    with pytest.raises(store.Invalid):
        jobs.submit("interfaces", box, None, None, "", {"i2c": True})
    assert jobs.submit("install", box, t, None, "")


# The modules that come along -----------------------------------------------------------------

def test_the_built_in_modules_load_once_and_leave_others_alone(client):
    from ddt_console import db, modules, store
    names = {p.parent.name for p in (REPO / "tools").glob("*/tool.toml")}
    assert len(names) >= 23 and set(modules.load_built_in()) == names
    assert modules.load_built_in() == []
    with db.session() as conn:
        t, b = store.tool(conn, "reference"), store.latest_build(conn, "reference")
        assert t["catalog"] == "built-in" and b["meta"]["version"] == t["version"] and b["meta"]["tree"]
        # Somebody works on this one: their build stays the newest.
        store.save_build(conn, "reference", store.build_path(b).read_bytes(), {"commit": "abc"}, "ddt publish")
        store.save_build(conn, "nfc", store.build_path(b).read_bytes(), {"tree": "older"}, modules.SEEDED)
    assert modules.load_built_in() == ["nfc"]
    page = client.get("/ddt/tools").text
    assert "Built-in" in page and "github.com/Syracuse3DPrintingOrg/DansDevTools" in page


def test_an_update_is_a_change_of_what_is_in_it_not_of_the_commit():
    from ddt_console import store
    build = {"meta": {"commit": "bbb", "tree": "t1"}}
    assert not store.newer({"record": {"commit": "aaa", "tree": "t1"}}, build)
    assert store.newer({"record": {"commit": "aaa", "tree": "t0"}}, build)
    assert store.newer({"record": {"commit": "aaa"}}, build)          # installed before there was a tree


def test_every_built_in_module_says_where_it_comes_from_and_is_ready():
    tools = catalog.Catalog.with_builtin(None).tools()
    assert len(tools) >= 23
    for t in tools:
        wrong, _ = module.check(t, t["root"], tools)
        assert not wrong, (t["name"], wrong)
        assert t["license"] == "MIT" and t["homepage"].endswith(f"/tools/{t['name']}")


# A module of one's own --------------------------------------------------------------------------

@pytest.fixture
def made(tmp_path):
    module.create(tmp_path, "soil-probe", "Soil Probe", author="Somebody", taken={9100})
    tool = manifest.load(tmp_path / "tools" / "soil-probe" / "tool.toml")
    return tmp_path, {**tool, "root": tmp_path}


def test_a_new_module_is_ready_to_run(made):
    root, tool = made
    assert tool["port"] == 9101 and tool["version"] == "0.1.0" and tool["author"] == "Somebody"
    wrong, better = module.check(tool, root)
    assert wrong == [] and len(better) == 1 and "homepage" in better[0]
    assert not any("hello" in p.read_text().lower() for p in (root / "tools").rglob("*") if p.is_file())
    for bad in ({"name": "Soil Probe"}, {"name": "../up"}, {"name": "x-y", "title": 'a"\nb'}, {"name": "x-y", "port": 9100}, {"name": "soil-probe"}):
        with pytest.raises(module.ModuleError):
            module.create(root, taken={9100}, **bad)


def test_check_finds_what_would_go_wrong(made):
    root, tool = made
    folder = root / "tools" / "soil-probe"
    unit = folder / "deploy" / "soil-probe.service"
    unit.write_text(unit.read_text().replace("User=ddt-soil-probe", "User=root"))
    (folder / "pyproject.toml").write_text((folder / "pyproject.toml").read_text().replace("0.1.0", "0.2.0"))
    wrong, _ = module.check({**tool, "license": ""}, root, [{"name": "other", "port": 9101}])
    said = " ".join(wrong)
    for word in ("never runs as root", "0.2.0", "license", "other's"):
        assert word in said


def send(client, data, trust="yes"):
    return client.post("/ddt/modules/new", files={"file": ("m.ddt.tar.gz", data)}, data={"trust": trust}, follow_redirects=False)


def test_a_module_is_added_updated_and_deleted_on_the_page(client, made):
    from ddt_console import db, modules, store
    modules.load_built_in()
    root, tool = made
    data = module.pack(tool, root)
    assert send(client, data, trust="").status_code == 400
    assert send(client, data).headers["location"] == "/ddt/tools/soil-probe"
    page = client.get("/ddt/tools/soil-probe").text
    assert "Third-party" in page and "Somebody" in page and "0.1.0" in page and "Delete Module" in page
    with db.session() as conn:
        b = store.latest_build(conn, "soil-probe")
    with tarfile.open(store.build_path(b)) as tar:
        names = {n.removeprefix("./") for n in tar.getnames()}
    assert "tool.toml" in names and module.MANIFEST not in names
    assert send(client, data).status_code == 303
    path = store.build_path(b)
    assert client.post("/ddt/tools/soil-probe/delete", follow_redirects=False).status_code == 303 and not path.exists()
    assert client.get("/ddt/tools/soil-probe").status_code == 404
    assert client.post("/ddt/tools/reference/delete").status_code == 400
    assert "Delete Module" not in client.get("/ddt/tools/reference").text


def test_a_module_cannot_take_the_place_of_another(client, made):
    from ddt_console import modules
    modules.load_built_in()
    root, tool = made
    path = root / "tools" / "soil-probe" / "tool.toml"
    text = path.read_text()
    for change, word in ((("soil-probe", "reference"), "comes with DDT"), (("9101", "8850"), "Bench Reference"), (('license = "MIT"\n', ""), "license")):
        body = module.pack(tool, root)
        out = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(body)) as old, tarfile.open(fileobj=out, mode="w:gz") as new:
            for m in old:
                raw = old.extractfile(m).read()
                if m.name == module.MANIFEST:
                    raw = text.replace(*change).encode()
                    m.size = len(raw)
                new.addfile(m, io.BytesIO(raw))
        res = send(client, out.getvalue())
        assert res.status_code == 400 and word in res.text


def test_a_packed_file_that_climbs_out_is_refused():
    def packed(name, **kind):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            info = tarfile.TarInfo(name)
            for k, v in kind.items():
                setattr(info, k, v)
            tar.addfile(info, io.BytesIO(b""))
        return out.getvalue()
    for bad in (packed("../../etc/passwd"), packed("/etc/passwd"), packed("a", type=tarfile.SYMTYPE, linkname="/etc/passwd"),
                packed("a", type=tarfile.CHRTYPE), packed("fine"), b"not a tar", b""):
        with pytest.raises(module.ModuleError):
            module.unpack(bad)


def test_a_machine_without_git_can_still_pack(made, monkeypatch):
    root, tool = made
    monkeypatch.setenv("PATH", "/nowhere")
    data, meta = bundle.pi_bundle(tool, root)
    assert data and meta["commit"] == "unknown" and meta["tree"]
    with pytest.raises(bundle.BundleError, match="not installed"):
        bundle.fetch("https://example.com/a/b.git", "main")


def test_the_same_files_have_the_same_tree(made):
    root, tool = made
    one, two = (bundle.pi_bundle(tool, root)[1]["tree"] for _ in range(2))
    (root / "tools" / "soil-probe" / "README.md").write_text("changed")
    assert one == two != bundle.pi_bundle(tool, root)[1]["tree"]


# Add Device ------------------------------------------------------------------------------------------

def test_the_command_that_lets_the_console_in():
    text = login.paste(KEY)
    assert KEY in text and "NOPASSWD" in text and 'from="127.0.0.1,::1"' not in text
    assert 'from="127.0.0.1,::1"' in login.script(KEY, only_here=True)
    for bad in ("", "ssh-ed25519 AAAA'; reboot '", KEY + "\nroot", 'command="x" ' + KEY):
        with pytest.raises(ValueError):
            login.script(bad)
    assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0


def test_a_computer_is_checked_then_added_with_its_tools(client, monkeypatch):
    from ddt_console import db, keys, modules, store
    modules.load_built_in()
    monkeypatch.setattr(keys, "public_key", lambda: KEY)
    page = client.get("/ddt/setup/computer?kind=pi").text
    assert "Raspberry Pi Imager" in page and "ddt-deploy" in page and "AAAA" in page
    monkeypatch.setattr(flight.Host, "run", lambda self, script, **kw: "\n".join(f"{k}={v}" for k, v in GOOD.items()))
    form = {"address": "192.0.2.9", "ssh_user": "ddt-deploy", "ssh_port": "22"}
    page = client.post("/ddt/setup/computer/check", data=form).text
    assert 'value="bench-box"' in page and "Add Device and Install" in page
    ticked = set(re.findall(r'name="tool" value="([a-z-]+)"[^>]* checked', page))
    assert {"launcher", "network", "reference"} <= ticked and not {"header", "home-assistant"} & ticked
    res = client.post("/ddt/setup/computer", data={**form, "kind": "server", "slug": "bench-box", "name": "Bench Box", "tool": ["reference", "launcher", "no-such"]},
                      follow_redirects=False)
    assert res.headers["location"] == "/ddt/devices/bench-box?tab=history"
    with db.session() as conn:
        assert [(j["action"], j["tool"]) for j in reversed(store.jobs(conn))] == [("setup", ""), ("install", "launcher"), ("install", "reference")]


def test_a_small_pi_gets_a_few_tools_ticked(client, monkeypatch):
    from ddt_console import modules
    modules.load_built_in()
    said = {**GOOD, "model": "Raspberry Pi Zero 2 W", "mem": "430000", "arch": "aarch64"}
    monkeypatch.setattr(flight.Host, "run", lambda self, script, **kw: "\n".join(f"{k}={v}" for k, v in said.items()))
    page = client.post("/ddt/setup/computer/check", data={"address": "192.0.2.9"}).text
    ticked = set(re.findall(r'name="tool" value="([a-z-]+)"[^>]* checked', page))
    assert ticked == {"launcher", "bus-monitor", "network", "programmer", "reference", "header"} and "less than 2 GB" in page


@pytest.mark.parametrize("change, word", [({"sudo": "no"}, "asks for a password"), ({"arch": "armv7l"}, "64-bit"), ({"bits": "32"}, "32-bit"),
                                          ({"python": "3.9"}, "3.11"), ({"disk": "900000"}, "Free some space"), ({"net": "no"}, "Not reachable"),
                                          ({"family": "fedora"}, "Debian 12")])
def test_what_is_missing_is_said_before_anything_is_installed(client, monkeypatch, change, word):
    monkeypatch.setattr(flight.Host, "run", lambda self, script, **kw: "\n".join(f"{k}={v}" for k, v in {**GOOD, **change}.items()))
    page = client.post("/ddt/setup/computer/check", data={"address": "192.0.2.9"}).text
    assert word in page and "Not ready" in page and "Add Device and Install" not in page


def test_no_way_in_says_what_to_do(client, monkeypatch):
    def refuse(self, script, **kw):
        raise flight.FlightError("failed on x (exit 255):\n\nPermission denied (publickey).")
    monkeypatch.setattr(flight.Host, "run", refuse)
    assert "does not accept the console&#39;s key" in client.post("/ddt/setup/computer/check", data={"address": "192.0.2.9"}).text
    assert client.post("/ddt/setup/computer/check", data={"address": "-oProxyCommand=x"}).status_code == 400
    assert client.post("/ddt/setup/computer/check", data={"address": "192.0.2.9", "ssh_user": "-x"}).status_code == 400


def test_a_new_board_gets_a_configuration_and_keeps_its_password(client):
    from ddt_console import db, store
    from ddt_console.config import get_settings
    form = {"name": 'Green "house"', "board": "esp32-s3-devkitc-1", "state": "new"}
    res = client.post("/ddt/setup/esp", data=form, follow_redirects=False)
    assert res.headers["location"] == "/ddt/setup/esp/green-house"
    text = client.get("/ddt/setup/esp/green-house.yaml").text
    key, again = re.findall(r'encryption:\n +key: "([^"]+)"', text)
    assert "name: green-house" in text and 'friendly_name: "Green \\"house\\""' in text and len(key) == 44 and key == again
    assert get_settings().secret("noise-green-house") == key
    with db.session() as conn:
        d = store.device(conn, "green-house")
        assert d["kind"] == "esp32" and d["ota_secret"] == "" and d["ota_noise_secret"] == "noise-green-house" and store.tool(conn, "green-house")["kind"] == "esp32"
    assert "esphome run green-house.yaml" in client.get("/ddt/setup/esp/green-house").text
    assert client.post("/ddt/setup/esp", data=form).status_code == 400          # the name is taken
    for bad in ({"name": "x", "slug": "../up"}, {"name": "x", "slug": "ok-name", "board": "made-up"}, {"name": "x", "slug": "ok-name", "state": "running"},
                {"name": "x", "slug": "ok-name", "state": "running", "address": "192.0.2.20", "key": "short"}):
        assert client.post("/ddt/setup/esp", data={**form, **bad}).status_code == 400
    assert client.get("/ddt/setup/esp/..%2f..%2fsecrets.yaml").status_code == 404


def test_a_running_board_is_added_as_it_is(client):
    from ddt_console.config import get_settings
    res = client.post("/ddt/setup/esp", data={"name": "Fan", "slug": "fan-1", "state": "running", "address": "192.0.2.20", "ota": "secret pass"}, follow_redirects=False)
    assert res.headers["location"] == "/ddt/devices/fan-1" and get_settings().secret("ota-fan-1") == "secret pass"
    assert client.get("/ddt/setup/esp/fan-1.yaml").status_code == 404


def image(kind):
    data = bytearray(b"\xff" * 0x9000)
    if kind == "app":
        data[0] = 0xE9
    else:
        data[0x1000 if kind == "esp32" else 0] = 0xE9
        data[0x8000:0x8002] = b"\xaa\x50"
    return bytes(data)


def test_a_factory_image_goes_to_the_start_of_a_blank_board(client, monkeypatch):
    from ddt_console import db, jobs, store
    assert [station.image_kind(image(k)) for k in ("app", "esp32", "s3")] == ["app", "factory", "factory"]
    assert station.image_kind(b"\xff" * 0x9000) == "" and station.image_kind(b"") == ""
    client.post("/ddt/setup/esp", data={"name": "Fan", "slug": "fan-1", "state": "new"})
    with db.session() as conn:
        store.save_build(conn, "fan-1", image("esp32"), {}, "")
        d, t = store.device(conn, "fan-1"), store.tool(conn, "fan-1")
    with pytest.raises(store.Invalid, match="factory"):
        jobs.submit("flash", d, t, None, "")
    sent = []
    monkeypatch.setattr(flight, "ensure_station", lambda host, log=None: None)
    monkeypatch.setattr(flight.Host, "run", lambda self, script, **kw: sent.append(script) or "")
    host = flight.Host("pi@192.0.2.10")
    flight.flash_usb(host, "/dev/ttyUSB0", image("esp32"))
    flight.flash_usb(host, "/dev/ttyUSB0", image("app"))
    flashes = [s for s in sent if "write-flash" in s]
    assert "write-flash 0x0 " in flashes[0] and "write-flash 0x10000 " in flashes[1]
    assert sum("check" in s for s in sent) == 2                                 # a built-in board is still asked about first


# Keys ---------------------------------------------------------------------------------------------------

def test_a_console_without_a_key_makes_one(client):
    from ddt_console import keys
    from ddt_console.config import get_settings
    (get_settings().secrets_dir / "ssh_key").unlink()
    keys.ensure_ssh_key()
    path = get_settings().secret_path("ssh_key")
    assert path.parent == get_settings().kept_secrets_dir and path.stat().st_mode & 0o77 == 0
    assert login.KEY.match(keys.public_key())
    before = path.read_bytes()
    keys.ensure_ssh_key()
    assert path.read_bytes() == before


def test_a_publish_key_is_shown_once_and_works(client):
    from ddt_console.config import get_settings
    assert client.post("/ddt/settings/publish-key").status_code == 400          # set by a file: not ours to replace
    (get_settings().secrets_dir / "publish-key.sha256").unlink()
    key = re.search(r"ddt_[A-Za-z0-9_-]{40,}", client.post("/ddt/settings/publish-key").text)[0]
    assert key not in client.get("/ddt/settings").text
    assert client.get("/ddt/api/v1/tools", headers={"Authorization": f"Bearer {key}"}).status_code == 200


# The notice and the credits ---------------------------------------------------------------------------------

def test_the_notice_comes_before_the_first_page(client):
    from ddt_console import db
    with db.session() as conn:
        conn.execute("DELETE FROM settings")
    assert client.get("/ddt/", follow_redirects=False).headers["location"] == "/ddt/notice"
    page = client.get("/ddt/notice").text
    for words in ("hobby use only", "federal, state or local law", "not responsible for any damage", "modules made by anybody else"):
        assert words in page
    assert client.post("/ddt/notice", follow_redirects=False).headers["location"] == "/ddt/setup"
    assert client.get("/ddt/", follow_redirects=False).status_code == 200


def test_about_names_the_modules_and_the_projects(client):
    from ddt_console import modules
    modules.load_built_in()
    page = client.get("/ddt/about").text
    for words in ("Bench Reference", "noVNC", "MPL-2.0", "ESPHome", "OpenStreetMap", "Tesseract", "MIT License"):
        assert words in page


def test_every_project_included_here_brings_its_licence():
    data = tomllib.loads((REPO / "ddtlib" / "credits.toml").read_text())
    included = [p for p in data["project"] if p["group"] == "included"]
    assert len(included) >= 11 and all(p.get("text") for p in included)
    for p in data["project"]:
        assert p["group"] in data["groups"] and p["license"] and p["for"]
        if p.get("text"):
            assert (REPO / p["text"]).stat().st_size > 300, p["name"]


def test_the_lists_of_projects_are_up_to_date():
    for script in ("credits.py", "packages.py"):
        out = subprocess.run([sys.executable, str(REPO / "scripts" / script), "--check"], capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
    assert all(p["license"] for p in json.loads((REPO / "ddtlib" / "packages.json").read_text()))


def test_nothing_of_one_site_is_in_the_repository():
    """The rule at the top of AGENTS.md, over every file and not only the bundles."""
    files = subprocess.run(["git", "-C", str(REPO), "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True).stdout.splitlines()
    if not files:
        pytest.skip("not a checkout")
    bad, read = [], 0
    for name in files:
        path = REPO / name
        if not path.is_file() or "/vendor/" in name or name.startswith("licenses/") or name.endswith((".lock", "/AUTHORS")) or "LICENSE" in name:
            continue
        raw = path.read_bytes()
        if b"\0" in raw[:4096]:
            continue
        read += 1
        for what, pattern in bundle.PRIVATE:
            if what == "a LAN address" and "/tests/" in name:
                continue
            for hit in pattern.findall(raw):
                bad.append((name, what, hit[:60]))
    assert read > 500
    # noVNC names its authors, "you" is nobody, and the rest are addresses made up for a test or an example.
    left = [b for b in bad if b[2] != b"/home/you" and "/novnc/" not in b[0] and not b[2].endswith((b"@github.com", b".example", b".example.com"))]
    assert left == [], "\n".join(map(str, left))
