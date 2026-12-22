"""The helper that may switch a CAN interface on, and nothing else."""

import json
import socket
import subprocess
import threading

import pytest

from bus_monitor import canlink


def test_only_two_fixed_things():
    up = canlink.commands({"op": "up", "iface": "can0", "bitrate": 500000})
    assert up == [["ip", "link", "set", "can0", "down"],
                  ["ip", "link", "set", "can0", "type", "can", "bitrate", "500000", "listen-only", "on", "restart-ms", "100"],
                  ["ip", "link", "set", "can0", "up"]]
    assert canlink.commands({"op": "down", "iface": "can0"}) == [["ip", "link", "set", "can0", "down"]]
    fd = canlink.commands({"op": "up", "iface": "can0", "bitrate": 500000, "data_bitrate": 2000000, "listen_only": False})[1]
    assert "dbitrate" in fd and fd[fd.index("listen-only") + 1] == "off"


@pytest.mark.parametrize("request_", [
    {"op": "up", "iface": "eth0", "bitrate": 500000}, {"op": "down", "iface": "eth0"}, {"op": "down", "iface": "can0;reboot"},
    {"op": "down", "iface": "can0\n"}, {"op": "up", "iface": "can0", "bitrate": 12345}, {"op": "delete", "iface": "can0"},
    {"op": "up", "iface": "can0"}, {"op": "up", "iface": "can0", "bitrate": 500000, "data_bitrate": 7}, {},
])
def test_everything_else_is_refused(request_, root):
    ran = []
    assert "error" in canlink.act(request_, run=lambda *a, **k: ran.append(a), root=root) and ran == []


def test_an_interface_that_is_not_can_is_left_alone(root):
    (root / "sys/class/net/can5").mkdir()
    (root / "sys/class/net/can5/type").write_text("1\n")  # an ethernet card somebody renamed
    assert canlink.act({"op": "down", "iface": "can5"}, run=None, root=root) == {"error": "can5 does not exist"}


def test_what_ip_says_comes_back(root):
    def run(argv, **kw):
        code = 2 if "type" in argv else 0
        return subprocess.CompletedProcess(argv, code, "", "RTNETLINK answers: Operation not supported\n")

    got = canlink.act({"op": "up", "iface": "can0", "bitrate": 500000}, run=run, root=root)
    assert got == {"error": "RTNETLINK answers: Operation not supported"}


def test_asking_the_helper_over_its_socket(monkeypatch):
    asked = []
    monkeypatch.setattr(canlink, "act", lambda r: asked.append(r) or ({"ok": True} if r["iface"] == "can0" else {"error": "no"}))
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    t = threading.Thread(target=canlink.serve, args=(theirs,), daemon=True)
    t.start()
    link = canlink.Link(ours)
    link.up("can0", 250000)
    assert asked == [{"op": "up", "iface": "can0", "bitrate": 250000, "listen_only": True, "data_bitrate": 0}]
    with pytest.raises(canlink.LinkError, match="can1: no"):
        link.down("can1")
    ours.send(b"not json")
    assert json.loads(ours.recv(4096)) == {"error": "not a request"}
    ours.close()
    t.join(2)
    assert not t.is_alive()


def test_no_helper_without_the_capability(tmp_path):
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nCapEff:\t0000000000000000\n")
    assert not canlink.has_capability(str(status))
    status.write_text("CapEff:\t0000000000001000\n")
    assert canlink.has_capability(str(status))
