"""Test ports against the real kernel, in a container (run.sh): a switch with a router, DHCP, DNS and a tagged VLAN on
one side, and two "adapters" on the other. Needs no hardware. What it cannot show is that a real adapter comes back to
the device when its program ends: a pretend one is deleted with its network."""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, "/src")
SOCK = "/run/ddt-network/helper.sock"
os.environ.update(NETWORK_HELPER=SOCK, PYTHONPATH="/src", NETWORK_STATE_DIR="/var/lib/network", PYTHONDONTWRITEBYTECODE="1")
from network_tester import capture, lab, perf  # noqa: E402
from network_tester.root import helper  # noqa: E402

PROFILE = {"name": "Office", "speed": 1000, "lookup": "door.test", "internet": False, "gateway_ms": 50,
           "targets": [{"kind": "ping", "host": "10.9.0.1", "limit": 50}, {"kind": "tcp", "host": "door.test", "port": 80, "limit": 100},
                       {"kind": "http", "host": "http://door.test/", "contains": "hello"}, {"kind": "tcp", "host": "10.9.0.1", "port": 81}]}
FOLDER = Path("/var/lib/network/captures")
fails = []


def sh(text: str) -> str:
    return subprocess.run(text, shell=True, check=True, capture_output=True, text=True).stdout


def expect(what: str, got, ok) -> None:
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else f": {json.dumps(got, default=str)[:900]}"), flush=True)
    if not ok:
        fails.append(what)


def world() -> None:
    sh("""ip netns add net; ip -n net link add br0 type bridge vlan_filtering 1 vlan_default_pvid 1; ip -n net link set br0 up; ip -n net link set lo up
    for p in a b; do ip link add usb$p type veth peer name sw$p netns net; ip -n net link set sw$p master br0 up; ip netns exec net bridge vlan add dev sw$p vid 20; done
    ip netns exec net bridge vlan add dev br0 vid 20 self; ip -n net addr add 10.9.0.1/24 dev br0
    ip -n net link add link br0 name v20 type vlan id 20; ip -n net addr add 10.20.0.1/24 dev v20; ip -n net link set v20 up""")
    Path("/tmp/www").mkdir(exist_ok=True)
    Path("/tmp/www/index.html").write_text("hello from the door")
    for argv in ("dnsmasq -k --user=root --no-hosts --no-resolv --address=/door.test/10.9.0.1 --dhcp-range=10.9.0.50,10.9.0.60,1h --dhcp-range=10.20.0.50,10.20.0.60,1h --dhcp-authoritative --no-ping --leasefile-ro",
                 "python3 -m http.server 80 --directory /tmp/www"):
        subprocess.Popen(["ip", "netns", "exec", "net", *argv.split()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def autotest(t, profile: dict, **more) -> dict:
    await t.do("autotest", profile=profile, **more)
    r = {}
    for _ in range(300):
        await asyncio.sleep(0.2)
        r = (await t.do("state"))["test"]
        if not r["running"]:
            break
    return r


async def ports(here) -> None:
    try:
        await here.take(["lo"])
        expect("the device's own ports are refused", None, False)
    except lab.LabError as err:
        expect("the device's own ports are refused", str(err), "built in" in str(err) or "Only Ethernet" in str(err))
    a = await here.take(["usba"])
    expect("the adapter is gone from the device", None, not Path("/sys/class/net/usba").exists())
    await asyncio.sleep(1)
    s = await a.do("state")
    expect("it is up on its own", s, s["link"]["up"])
    pid = int(sh("pgrep -f network_tester.worker").split()[0])
    rights = {x.split(":")[0]: x.split()[1] for x in Path(f"/proc/{pid}/status").read_text().splitlines() if x.startswith(("Uid", "CapEff", "NoNewPrivs"))}
    expect("the program inside is an ordinary user with two rights", rights, rights["Uid"] != "0" and int(rights["CapEff"], 16) == 0x3000 and rights["NoNewPrivs"] == "1")

    r = await autotest(a, PROFILE)
    by = {x["title"]: x for x in r["steps"]}
    expect("AutoTest: an address by DHCP", r, by.get("Address", {}).get("state") == "ok" and by["Address"]["value"].startswith("10.9.0."))
    expect("AutoTest: router, names, ping, connect and page", r, all(by.get(k, {}).get("state") == "ok" for k in ("Router", "Name Lookup", "Ping: 10.9.0.1", "Connect: door.test:80", "Web Page: http://door.test/")))
    expect("AutoTest: a closed port fails the profile", r, by.get("Connect: 10.9.0.1:81", {}).get("state") == "bad" and r["tone"] == "bad")
    r = await autotest(a, {**PROFILE, "vlan": 20, "priority": 5, "lookup": "", "targets": [{"kind": "ping", "host": "10.20.0.1"}]})
    expect("AutoTest on a tagged VLAN", r, r["tone"] == "ok" and r["figures"]["address"].startswith("10.20.0."))
    r = await autotest(a, {**PROFILE, "vlan": 30, "lookup": "", "targets": []})
    expect("AutoTest where there is no DHCP server", r, r["tone"] == "bad" and "No DHCP server" in r["says"])
    r = await autotest(a, {**PROFILE, "address": "static", "ip": "10.9.0.200", "prefix": 24, "gateway": "10.9.0.1", "dns": ["10.9.0.1"], "targets": []})
    expect("AutoTest with a fixed address", r, r["tone"] == "ok" and r["figures"]["address"] == "10.9.0.200")
    r = await a.do("tune", mac="02:11:22:33:44:55", mtu=1400)
    expect("another MAC address and packet size", r, r["mac"] == "02:11:22:33:44:55" and r["mtu"] == 1400)
    await a.do("tune", mtu=1500)
    r = await a.do("cable", timeout=25)
    expect("a cable test that the chip cannot do says so", r, r["can"] is False)


async def sign_in(here) -> None:
    """Signing in to a switch port with 802.1X."""
    Path("/tmp/eap").write_text('"bench" PEAP\n"bench" MSCHAPV2 "right word" [2]\n')
    sh("cd /tmp && openssl req -x509 -newkey rsa:2048 -nodes -keyout k.pem -out c.pem -days 2 -subj /CN=radius.test 2>/dev/null; ip link add usbe type veth peer name guard")
    Path("/tmp/hostapd").write_text("interface=guard\ndriver=wired\nieee8021x=1\neap_server=1\neap_user_file=/tmp/eap\nserver_cert=/tmp/c.pem\nprivate_key=/tmp/k.pem\nca_cert=/tmp/c.pem\nuse_pae_group_addr=1\n")
    sh("ip link set guard up")
    guard = subprocess.Popen(["hostapd", "/tmp/hostapd"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    e = await here.take(["usbe"])
    eap = {"name": "Sign in", "speed": 0, "lookup": "", "internet": False, "eap": "PEAP", "identity": "bench", "address": "static", "ip": "10.8.0.2", "prefix": 24}
    r = await autotest(e, eap, password="right word")
    one = next((x for x in r["steps"] if x["id"] == "eap"), {})
    expect("802.1X with the right password", r, one.get("state") == "ok")
    r = await autotest(e, eap, password="wrong word")
    one = next((x for x in r["steps"] if x["id"] == "eap"), {})
    expect("802.1X with a wrong one", r, one.get("state") == "bad" and "refuses" in one["says"])
    expect("the password is left nowhere", None, "right word".encode().hex() not in sh("cat /tmp/eap-* 2>/dev/null; true"))
    guard.kill()
    here.give("usbe")


async def pair(here) -> None:
    """Two adapters, numbered frames from one to the other."""
    a = await here.take(["usba"])
    b = await here.take(["usbb"])
    for t, ip in ((a, "198.18.77.1"), (b, "198.18.77.2")):
        await t.do("address", ip=ip, prefix=24)
    rx = await b.do("stream", way="rx", frame=1518)
    tx = await a.do("stream", way="tx", to="198.18.77.2", port=rx["port"], frame=1518, stream=1, pps=20000, seconds=3)
    await asyncio.sleep(3.8)
    sent, got = await a.do("stream_state", id=tx["id"]), await b.do("stream_stop", id=rx["id"])
    s1 = got["streams"]["1"]
    expect("60,000 numbered frames from one adapter to the other", (sent, got), sent.get("done") and 55000 < sent["sent"] < 61000 and sent["sent"] - s1["got"] <= got["own"] + 5 and s1["ms"]["avg"] < 5)


async def measure(here) -> None:
    """The performance tests between two adapters, and what they say of a line with a fault."""
    a, b = await here.take(["usba"]), await here.take(["usbb"])
    for t, ip in ((a, "198.18.77.1"), (b, "198.18.77.2")):
        await t.do("address", ip=ip, prefix=24)
    expect("through a switch is not one cable", None, not await perf.is_direct(a, b))
    ends = [perf.End(t, ip, 1000, n) for t, ip, n in ((a, "198.18.77.1", "A"), (b, "198.18.77.2", "B"))]
    p = perf.Performance()

    async def run(**o) -> dict:
        p.start(*ends, perf.options(o))
        await p.task
        return p.now
    r = await run(kind="service", rate=100, frame=512, seconds=5)
    expect("a service of 100 Mb/s both ways", {**r, "points": len(r["points"])}, r["tone"] == "ok" and 95 < r["up"]["mbits"] < 105 and r["down"]["got"] and len(r["points"]) >= 3)
    r = await run(kind="cable", seconds=10)
    print("     ", r["says"])
    expect("the cable test", {**r, "points": 0}, r["tone"] == "ok" and r["up"]["lost"] == 0)
    # A link in between that carries 200 Mb/s
    sh("ip netns exec net tc qdisc add dev swb root tbf rate 200mbit burst 32k latency 5ms")
    r = await run(kind="capacity", sizes=[1518], seconds=2, both=False)
    print("     ", r["says"])
    expect("a bottleneck of 200 Mb/s is found", r["rows"], 150 < r["rows"][0]["mbits"] < 215)
    sh("ip netns exec net tc qdisc del dev swb root; ip netns exec net tc qdisc add dev swb root netem loss 1%")
    r = await run(kind="service", rate=50, seconds=5, both=False)
    print("     ", r["says"])
    expect("1 % loss fails a limit of 0.3 %", r["up"], r["tone"] == "bad" and 0.6 < r["up"]["loss"] < 1.4)
    sh("ip netns exec net tc qdisc del dev swb root")


async def direct(here) -> None:
    """Two adapters joined by a cable, and nothing else."""
    sh("ip link add usbx type veth peer name usby")
    a, b = await here.take(["usbx"]), await here.take(["usby"])
    await asyncio.sleep(1)
    expect("one cable between them is noticed", None, await perf.is_direct(a, b))
    for t, ip in ((a, "198.18.77.1"), (b, "198.18.77.2")):
        await t.do("address", ip=ip, prefix=24)
    p = await a.do("ping", ip="198.18.77.2")
    expect("and they reach each other after", p, p["lost"] == 0)


async def packets(here) -> None:
    a = await here.take(["usba"])
    await a.do("join", address="dhcp", timeout=20)
    c = await a.do("capture", protocol="icmp", size=1)
    await a.do("ping", ip="10.9.0.1")
    await asyncio.sleep(1.2)
    c = await a.do("capture_stop")
    got = capture.summary(capture.find(FOLDER, c["id"]))
    expect("a capture with a filter", got, got["packets"] == 10 and got["protocols"][0][0] == "ICMP")
    here.give("usba")
    await asyncio.sleep(1.5)
    left = subprocess.run(["pgrep", "-fa", "network_tester.worker|network_tester.flood|wpa_supplicant"], capture_output=True, text=True).stdout
    expect("nothing of it is left running", left, not left)


async def wire(here) -> None:
    """Two adapters as one wire, between the switch and a device."""
    sh("ip link add usbc type veth peer name far; ip link add usbd type veth peer name swd netns net; ip -n net link set swd master br0 up; ip netns add dev; ip link set far netns dev; ip -n dev addr add 10.9.0.77/24 dev far; ip -n dev link set far up; ip netns exec dev sysctl -qw net.ipv4.ping_group_range='0 0'")
    tap = await here.take(["usbc", "usbd"])
    await asyncio.sleep(1)

    def ping() -> dict:
        code = "import sys;sys.path.insert(0,'/src');import asyncio,json;from network_tester import icmp;print(json.dumps(asyncio.run(icmp.ping('10.9.0.1',5,0.1,2))))"
        return json.loads(subprocess.run(["ip", "netns", "exec", "dev", "python3", "-c", code], capture_output=True, text=True).stdout or '{"lost": 99, "avg": null}')
    await tap.do("capture", size=1)
    p = await asyncio.to_thread(ping)
    expect("a device works through the wire", p, p["lost"] == 0)
    await asyncio.sleep(1)
    c = await tap.do("capture_stop")
    got = capture.summary(capture.find(FOLDER, c["id"]))
    expect("and everything it says is seen", got, got["packets"] >= 10)
    await tap.do("worse", delay=40, jitter=0, loss=0, rate=0)
    p = await asyncio.to_thread(ping)
    expect("a wire made slow on purpose: 40 ms each way", p, p["avg"] and 75 < p["avg"] < 100)


PARTS = {"ports": ports, "sign_in": sign_in, "pair": pair, "packets": packets, "wire": wire, "measure": measure, "direct": direct}

if __name__ == "__main__":
    world()
    for d in ("/run/ddt-network", "/var/lib/network"):
        Path(d).mkdir(parents=True, exist_ok=True)
    sh("chown -R ddt-network /var/lib/network /run/ddt-network")
    real = helper.why_not
    h = helper.Helper(argv=[sys.executable, "-m", "network_tester.worker"], judge=lambda n: "" if n.startswith("usb") and Path(f"/sys/class/net/{n}").exists() else real(n))
    threading.Thread(target=h.serve, args=(SOCK,), daemon=True).start()
    time.sleep(0.5)

    async def main() -> None:
        here = lab.Lab()
        for name in sys.argv[1:] or PARTS:
            await PARTS[name](here)
            here.close()
            await asyncio.sleep(1)
    asyncio.run(asyncio.wait_for(main(), 200))
    print(f"{len(fails)} failed" if fails else "all good")
    os._exit(bool(fails))
