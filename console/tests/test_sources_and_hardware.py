"""Built-in catalog, git sources, upstream checks, publish requests, the writes switch and the hardware matrix."""

import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from conftest import AUTH
from ddtlib import bundle, catalog, hardware, manifest

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "examples" / "catalog"
PI = {"slug": "benchpi", "name": "Bench Pi", "role": "dev", "kind": "pi", "address": "192.0.2.10", "ssh_user": "pi"}
WRITER = '''name = "writer"
port = 8800
writes = "Sends bytes on the serial port."
secrets = ["mqtt-password"]
'''


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "bench@example.com")
    git(path, "config", "user.name", "Bench")
    (path / "app").mkdir()
    (path / "app" / "run.sh").write_text("echo one\n")
    (path / "install.sh").write_text("#!/bin/sh\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "first")
    return path


# Manifests ---------------------------------------------------------------------

def test_source_takes_a_git_url_and_ref():
    t = manifest.parse('name = "x-tool"\nport = 80\n[source]\ngit_url = "https://github.com/example/bench.git"\n'
                       'ref = "v1.2"\ninstall = "./install.sh"\nunits = ["a.service"]\n[[source.files]]\nfrom = "a"')
    assert t["source"]["git_url"].endswith("bench.git") and t["source"]["ref"] == "v1.2" and t["source"]["repo"] == ""
    assert manifest.repo_label(t["source"]) == "bench"
    t = manifest.parse('name = "x-tool"\nport = 80\n[source]\nrepo = "bench"\ngit_url = "git@github.com:example/bench"\n'
                       'install = "./install.sh"\nunits = ["a.service"]\ngit = true')
    assert t["source"]["ref"] == "main"


@pytest.mark.parametrize("url", ["https://user:token@github.com/a/b.git", "file:///etc", "http://example.com/a/b",
                                 "https://github.com/a/../b", "--upload-pack=x", "https://github.com/a/b c"])
def test_git_urls_with_credentials_or_odd_schemes_are_refused(url):
    with pytest.raises(manifest.ManifestError):
        manifest.parse(f'name = "x-tool"\nport = 80\n[source]\ngit_url = "{url}"\ninstall = "x"\n'
                       'units = ["a.service"]\ngit = true')


@pytest.mark.parametrize("ref", ["-x", "a..b", "a//b", "a/", "a b", "x;rm"])
def test_bad_refs_are_refused(ref):
    with pytest.raises(manifest.ManifestError):
        manifest.parse(f'name = "x-tool"\nport = 80\n[source]\ngit_url = "https://github.com/a/b.git"\n'
                       f'ref = "{ref}"\ninstall = "x"\nunits = ["a.service"]\ngit = true')


def test_writes_and_secrets_are_read():
    t = manifest.parse(WRITER)
    assert t["writes"].startswith("Sends") and t["secrets"] == ["mqtt-password"]
    with pytest.raises(manifest.ManifestError):
        manifest.parse(WRITER.replace('"mqtt-password"', '"../x"'))


# Catalogs ------------------------------------------------------------------------

def test_builtin_tools_are_valid_and_a_site_tool_overrides_one(tmp_path):
    builtin = catalog.Catalog.with_builtin(None).tools()
    names = {t["name"] for t in builtin}
    assert all(t["catalog"] == "built-in" for t in builtin)
    site = tmp_path / "site"
    (site / "tools" / "hello-bench").mkdir(parents=True)
    (site / "tools" / "hello-bench" / "tool.toml").write_text('name = "hello-bench"\nport = 9999\n')
    merged = catalog.Catalog([("built-in", EXAMPLES), ("site", site)])
    hello = merged.find("hello-bench")
    assert hello["port"] == 9999 and hello["catalog"] == "site" and hello["root"] == site.resolve()
    assert {t["name"] for t in merged.tools()} >= {"camera-bench", "hello-bench"}
    assert names <= {t["name"] for t in catalog.Catalog.with_builtin(site).tools()} | {"hello-bench"}


def test_builtin_tools_bundle_with_the_shared_library():
    for tool in catalog.Catalog.with_builtin(None).tools():
        if tool["kind"] != "pi":
            continue
        data, meta = bundle.pi_bundle(tool, tool["root"])
        names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
        assert "benchkit/regmap.py" in names and "benchkit/hardware.toml" in names, tool["name"]
        assert f"deploy/{tool['name']}.service" in names
        # Links are copied as the files they point to.
        member = tarfile.open(fileobj=io.BytesIO(data)).getmember("benchkit/hardware.toml")
        assert member.isfile()


def test_links_out_of_the_repository_are_refused(tmp_path):
    root = tmp_path / "cat"
    (root / "tools" / "leaky" / "deploy").mkdir(parents=True)
    (root / "tools" / "leaky" / "tool.toml").write_text('name = "leaky"\nport = 80\n')
    secret = tmp_path / "outside.txt"
    secret.write_text("private\n")
    (root / "tools" / "leaky" / "data.txt").symlink_to(secret)
    tool = manifest.load(root / "tools" / "leaky" / "tool.toml")
    with pytest.raises(bundle.BundleError, match="outside"):
        bundle.pi_bundle(tool, root)


# Git sources -----------------------------------------------------------------------

def git_tool(url: str, ref: str = "main", whole: bool = False) -> dict:
    return {"name": "remote-tool", "kind": "pi", "source": {"repo": "", "git_url": url, "ref": ref, "git": whole,
                                                           "files": [] if whole else [{"from": "app", "to": "app"}],
                                                           "install": "./install.sh", "prerequisites": ""}}


def test_publish_from_git_takes_the_committed_ref_not_the_working_tree(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_CACHE_DIR", str(tmp_path / "cache"))
    upstream = make_repo(tmp_path / "upstream")
    head = git(upstream, "rev-parse", "HEAD")
    (upstream / "app" / "run.sh").write_text("uncommitted\n")
    data, meta = bundle.pi_bundle(git_tool(f"file://{upstream}"), tmp_path, mode="git")
    tar = tarfile.open(fileobj=io.BytesIO(data))
    assert tar.extractfile("app/run.sh").read() == b"echo one\n"
    assert meta["commit"] == head[:12] and meta["from"] == "git" and meta["dirty"] is False
    assert bundle.remote_head(f"file://{upstream}", "main") == head
    # A new commit upstream is fetched into the same cache next time.
    git(upstream, "commit", "-qam", "second")
    data, meta = bundle.pi_bundle(git_tool(f"file://{upstream}"), tmp_path, mode="git")
    assert meta["commit"] == git(upstream, "rev-parse", "--short=12", "HEAD")
    with pytest.raises(bundle.BundleError, match="no branch or tag"):
        bundle.pi_bundle(git_tool(f"file://{upstream}", ref="nope"), tmp_path, mode="git")


def test_a_git_tools_logo_comes_from_the_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_CACHE_DIR", str(tmp_path / "cache"))
    upstream = make_repo(tmp_path / "upstream")
    tool = git_tool(f"file://{upstream}")
    icon = tmp_path / "tools" / "remote-tool" / "icon.svg"
    icon.parent.mkdir(parents=True)
    icon.write_text("<svg/>")
    data, _ = bundle.pi_bundle(tool, tmp_path, mode="git")
    tar = tarfile.open(fileobj=io.BytesIO(data))
    assert tar.extractfile(".ddt-icon.svg").read() == b"<svg/>"
    assert tar.extractfile("app/run.sh").read() == b"echo one\n"
    icon.write_text("not a picture")
    with pytest.raises(bundle.BundleError, match="SVG"):
        bundle.pi_bundle(tool, tmp_path, mode="git")


def test_git_true_sends_a_clean_checkout_with_its_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_CACHE_DIR", str(tmp_path / "cache"))
    upstream = make_repo(tmp_path / "upstream")
    data, meta = bundle.pi_bundle(git_tool(f"file://{upstream}", whole=True), tmp_path, mode="git")
    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
    assert "./install.sh" in names and any(n.startswith("./.git") for n in names)


def test_auto_prefers_the_local_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_CODE_DIR", str(tmp_path))
    make_repo(tmp_path / "bench")
    tool = git_tool("https://github.com/example/bench.git")
    tool["source"]["repo"] = "bench"
    (tmp_path / "bench" / "app" / "run.sh").write_text("trying something\n")
    data, meta = bundle.pi_bundle(tool, tmp_path / "catalog", mode="auto")
    assert tarfile.open(fileobj=io.BytesIO(data)).extractfile("app/run.sh").read() == b"trying something\n"
    assert meta["from"] == "local" and meta["dirty"] is True and meta["remote"].endswith("bench.git")


# Console ---------------------------------------------------------------------------

def publish(client, text: str, catalog_label: str = "", commit: str = "abc123def456", extra: str = ""):
    name = manifest.parse(text)["name"]
    res = client.put(f"/ddt/api/v1/tools/{name}", content=text, headers={**AUTH, "X-DDT-Catalog": catalog_label})
    assert res.status_code == 200, res.text
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("install.sh")
        tar.addfile(info, io.BytesIO(b""))
    res = client.put(f"/ddt/api/v1/tools/{name}/bundle?repo=bench&commit={commit}&dirty=false{extra}",
                     content=buf.getvalue(), headers=AUTH)
    assert res.status_code == 200, res.text
    return name


SOURCED = ('name = "sourced"\nport = 8801\n[source]\nrepo = "bench"\ngit_url = "https://github.com/example/bench.git"\n'
           'install = "./install.sh"\nunits = ["a.service"]\ngit = true\n')


def test_upstream_report_and_publish_request(client):
    publish(client, SOURCED, "site", extra="&from=git&remote=https://github.com/example/bench.git&ref=main")
    page = client.get("/ddt/tools/sourced").text
    assert "Not checked" in page and "github.com/example/bench.git" in page
    head = "a" * 40
    res = client.put("/ddt/api/v1/tools/sourced/upstream", headers=AUTH,
                     content=json.dumps({"remote": "https://github.com/example/bench.git", "ref": "main", "head": head}))
    assert res.status_code == 200
    assert "Newer commits" in client.get("/ddt/tools/sourced").text
    assert "Newer commits" in client.get("/ddt/tools").text
    listing = client.get("/ddt/api/v1/tools", headers=AUTH).json()["tools"]
    row = next(t for t in listing if t["name"] == "sourced")
    assert row["catalog"] == "site" and row["build"]["commit"] == "abc123def456" and row["upstream"]["state"] == "outdated"
    # Asking twice makes one request.
    for _ in range(2):
        assert client.post("/ddt/tools/sourced/publish-request", follow_redirects=False).status_code == 303
    pending = client.get("/ddt/api/v1/requests", headers=AUTH).json()["requests"]
    assert [r["tool"] for r in pending] == ["sourced"]
    assert "Publish requested" in client.get("/ddt/tools/sourced").text
    res = client.post(f"/ddt/api/v1/requests/{pending[0]['id']}", headers=AUTH,
                      content=json.dumps({"state": "done", "note": "published"}))
    assert res.status_code == 200
    assert client.get("/ddt/api/v1/requests", headers=AUTH).json()["requests"] == []
    # Once the published build has the head's commit, the tool is up to date.
    publish(client, SOURCED, "site", commit=head[:12])
    assert "Up to date" in client.get("/ddt/tools/sourced").text


def test_upstream_input_is_checked(client):
    publish(client, SOURCED)
    for body in ({"remote": "https://u:p@github.com/a/b.git"}, {"head": "not-a-sha"}, {"ref": "-x"}):
        assert client.put("/ddt/api/v1/tools/sourced/upstream", headers=AUTH, content=json.dumps(body)).status_code == 422
    assert client.put("/ddt/api/v1/tools/sourced/upstream", content="{}").status_code == 401
    assert client.get("/ddt/api/v1/requests").status_code == 401
    assert client.put("/ddt/api/v1/tools/missing/upstream", headers=AUTH, content="{}").status_code == 404
    res = client.put("/ddt/api/v1/tools/sourced", content=SOURCED, headers={**AUTH, "X-DDT-Catalog": "<script>"})
    assert res.status_code == 422


def test_writes_switch_runs_on_dev_only_and_only_for_tools_with_writes(client, monkeypatch):
    from ddtlib import flight

    from ddt_console import jobs
    calls = []
    monkeypatch.setattr(flight, "inspect", lambda host, tools: {
        "units": {"ddt-writer.service": {"active": "active", "enabled": "enabled", "present": True}},
        "installed": {"writer": {"tool": "writer"}}, "usb": [], "displays": [], "net": [], "writes": []})
    monkeypatch.setattr(flight, "set_writes", lambda host, tool, on, by="", log=None: calls.append((tool["name"], on)))
    client.post("/ddt/devices/new", data=PI)
    client.post("/ddt/devices/new", data={**PI, "slug": "prodpi", "role": "production", "address": "192.0.2.11"})
    publish(client, WRITER, "built-in")
    publish(client, 'name = "reader"\nport = 8802\n')
    res = client.post("/ddt/devices/benchpi/jobs", data={"tool": "writer", "action": "allow-writes"},
                      follow_redirects=False)
    assert res.status_code == 303
    jobs.run(int(res.headers["location"].rsplit("/", 1)[1]))
    assert calls == [("writer", True)]
    res = client.post("/ddt/devices/prodpi/jobs", data={"tool": "writer", "action": "allow-writes"})
    assert res.status_code == 400 and "production" in res.text
    res = client.post("/ddt/devices/benchpi/jobs", data={"tool": "reader", "action": "allow-writes"})
    assert res.status_code == 400 and "only reads" in res.text
    with pytest.raises(flight.FlightError):
        jobs.execute("allow-writes", {"production": True}, manifest.parse(WRITER), None, [], print)


def test_writes_state_shows_on_the_device_page(client, monkeypatch):
    from ddt_console import db, store
    client.post("/ddt/devices/new", data=PI)
    publish(client, WRITER, "built-in")
    facts = {"units": {"ddt-writer.service": {"active": "active", "enabled": "enabled", "present": True}},
             "installed": {"writer": {"tool": "writer"}}, "usb": [], "displays": [], "net": [], "writes": []}
    with db.session() as conn:
        conn.execute("UPDATE devices SET facts=? WHERE slug='benchpi'", (json.dumps(facts),))
    page = client.get("/ddt/devices/benchpi?tab=tools").text
    assert "Read only" in page and "Allow Writes" in page and "Built-in" in client.get("/ddt/tools/writer").text
    assert "Writes on" not in client.get("/ddt/devices/benchpi").text
    facts["writes"] = ["writer"]
    with db.session() as conn:
        conn.execute("UPDATE devices SET facts=? WHERE slug='benchpi'", (json.dumps(facts),))
    page = client.get("/ddt/devices/benchpi?tab=tools").text
    assert "Writes on" in page and "Turn Writes Off" in page
    assert store.ACTIONS["allow-writes"] == "Allow writes"


def test_inspect_reads_the_writes_switches():
    from ddtlib import flight

    class FakeHost:
        def run(self, script, timeout=0, check=True, stdin=None):
            return "writes=bus-monitor\nwrites=../bad\nunit=x.service active enabled present"
    facts = flight.inspect(FakeHost(), [])
    assert facts["writes"] == ["bus-monitor"]


def test_set_writes_and_secret_steps():
    from ddtlib import flight
    scripts = []

    class FakeHost:
        def run(self, script, check=True, stdin=None, timeout=0):
            scripts.append((script, stdin))
            return ""
    tool = {**manifest.parse(WRITER), "name": "writer"}
    flight.set_writes(FakeHost(), tool, True, by="bench")
    assert "/etc/ddt/writer.allow-writes" in scripts[-1][0] and b'"by": "bench"' in scripts[-1][1].encode()
    flight.set_writes(FakeHost(), tool, False)
    assert scripts[-1][0] == "sudo rm -f /etc/ddt/writer.allow-writes"
    flight.put_secret(FakeHost(), tool, "mqtt-password", "hunter2\n")
    assert "/etc/ddt/writer.mqtt-password" in scripts[-1][0] and "-g ddt-writer" in scripts[-1][0]
    assert "hunter2" not in scripts[-1][0]
    with pytest.raises(flight.FlightError):
        flight.put_secret(FakeHost(), tool, "ha-token", "x")
    with pytest.raises(flight.FlightError):
        flight.set_writes(FakeHost(), manifest.parse('name = "reader"\nport = 1\n'), True)


# Hardware --------------------------------------------------------------------------

def test_hardware_file_is_consistent():
    hw = hardware.load()
    assert {"pi5", "linux-pc", "esp32-s3-rs485-can"} <= set(hw["testers"])
    assert {"rs485", "modbus-rtu", "can", "i2c", "mqtt", "ina2xx", "sunspec", "ve-direct"} <= set(hw["protocols"])
    pi = [k for k, _ in hardware.adapters_for(hw, "rs485", "pi5")]
    assert "usb-rs485-ftdi" in pi and "max485-ttl" in pi
    assert "usb-rs485-ftdi" not in [k for k, _ in hardware.adapters_for(hw, "rs485", "esp32")]
    # Devices being measured are not adapters.
    assert "riden-rd60xx" not in [k for k, _ in hardware.adapters_for(hw, "modbus-rtu", "pi5")]
    assert "riden-rd60xx" in [k for k, _ in hardware.devices_for(hw, "modbus-rtu")]


def test_stock_marks_from_the_library():
    hw = hardware.load()
    m = hardware.matrix(hw, [{"adapter": "usb-rs485-ftdi", "quantity": 1},
                             {"name": "MAX485 TTL to RS-485 module", "quantity": 10}])
    row = next(r for r in m["rows"] if r["id"] == "rs485")
    cell = {a["id"]: a for a in row["cells"]["pi5"]}
    assert cell["usb-rs485-ftdi"]["stocked"] and cell["max485-ttl"]["quantity"] == 10
    assert not cell["usb-rs485-ch340"]["stocked"]
    missing = {a["id"] for a in m["missing"]}
    assert "usb-rs485-ch340" in missing and "usb-rs485-ftdi" not in missing and "network" not in missing
    text = hardware.markdown(hw, [{"adapter": "usb-rs485-ftdi", "quantity": 1}])
    assert "(stocked: 1)" in text and "## Not stocked" in text


def test_hardware_page_and_adapter_field(client):
    page = client.get("/ddt/hardware").text
    assert "Raspberry Pi 5" in page and "RS-485" in page and "Not Stocked" in page
    res = client.post("/ddt/addons/new", data={"name": "Blue stick", "category": "serial", "quantity": "2",
                                                "adapter": "usb-rs485-ch340"}, follow_redirects=False)
    assert res.status_code == 303
    page = client.get("/ddt/hardware").text
    assert 'badge-success">2</span> USB to RS-485 dongle (CH340 with MAX485)' in page
    assert client.post("/ddt/addons/new", data={"name": "x", "adapter": "made-up"}).status_code == 400
    form = client.get("/ddt/addons/new?adapter=usb-can-gsusb").text
    assert "1d50:606f" in form
    res = client.post("/ddt/api/v1/addons", headers=AUTH,
                      content=json.dumps([{"name": "FTDI stick", "adapter": "usb-rs485-ftdi", "quantity": 1}]))
    assert res.status_code == 200
