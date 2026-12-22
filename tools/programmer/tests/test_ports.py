"""Whose port it is. The locks here are real ones: another process has the port open, as another tool would."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import at, do, esp32, flashed, s3, wait_for
from fastapi.testclient import TestClient

from benchkit import ports as locks
from board_programmer import programs, serialport
from board_programmer.app import create_app
from board_programmer.bench import Refused
from board_programmer.demo import esp_full, hexed
from board_programmer.ports import Watch

ROOT = Path(__file__).resolve().parents[1]
# Another tool: opens the port with a lock, as pyserial's exclusive=True does, and says when it has it.
OTHER = "import fcntl,os,sys,time; f=os.open(sys.argv[1],os.O_RDWR|os.O_NOCTTY); fcntl.flock(f,fcntl.LOCK_EX); print('has it',flush=True); time.sleep(60)"


@pytest.fixture
def other():
    running = []

    def take(path: str) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, "-c", OTHER, path], stdout=subprocess.PIPE)
        running.append(p)
        assert p.stdout.readline() == b"has it\n"
        return p
    yield take
    for p in running:
        p.kill()
        p.wait()


@pytest.fixture
def ran(monkeypatch):
    """Every program that is started, and every port that is opened, by this tool."""
    seen, run, opened = [], programs.run, os.open

    def spy(argv, *args, **more):
        seen.append(Path(argv[0]).name)
        return run(argv, *args, **more)

    def look(path, *args, **more):
        if "/dev/tty" in str(path):
            seen.append(str(path))
        return opened(path, *args, **more)
    monkeypatch.setattr(programs, "run", spy)
    monkeypatch.setattr(os, "open", look)
    return seen


def owned(world, bench, monkeypatch, etc: Path, port: str, title: str = "SDR Monitor") -> None:
    """The kernel's list as it is when a tool's service has the port. The root helper has not noticed a thing."""
    etc.mkdir(exist_ok=True)
    (etc / "sdr-monitor.json").write_text(json.dumps({"title": title}))
    monkeypatch.setenv("DDT_ETC", str(etc))
    st, proc = os.stat(port), world.home / "proc"
    (proc / "4242").mkdir(parents=True, exist_ok=True)
    (proc / "4242/cgroup").write_text("0::/system.slice/ddt-sdr-monitor.service\n")
    (proc / "locks").write_text(f"1: FLOCK  ADVISORY  WRITE 4242 {os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino} 0 EOF\n")
    bench.watch.proc = proc


# 1. Every list says whose it is ------------------------------------------------------------------------------------

def test_a_held_board_is_shown_as_its_tools_and_offers_no_work(world, bench, monkeypatch, tmp_path):
    esp32(world)
    owned(world, bench, monkeypatch, tmp_path / "etc", world.boards["1-1.2"].port)
    with TestClient(create_app(world.home / "state", bench)) as client:
        b = client.get("/api/state").json()["boards"][0]
        assert b["use"] == {"state": "used", "by": "SDR Monitor", "tool": "sdr-monitor"}
        assert client.get("/api/summary").json()["text"].endswith("used by SDR Monitor")


def test_the_page_says_it_plainly_and_leaves_the_work_out():
    # The words are made on the page: this keeps them, and keeps the work away from a board that is not ours.
    js = (ROOT / "board_programmer/static/panel.js").read_text()
    assert "'In use by ' + u.by" in js and "so there is nothing to work on" in js
    menu = js[js.index("function boardMenu"):js.index("function fact")]
    held, ours = menu.split("return [{ head: b.title },\n      { label: 'Identify'")
    assert "b.use.state === 'used' || b.use.state === 'unknown'" in held
    assert not any(word in held for word in ("B.identify", "B.work", "B.listenTo", "'install'")) and "B.work('erase'" in ours


# 2. The server refuses before anything opens it -----------------------------------------------------------------------

def test_a_locked_port_is_refused_before_it_is_opened(world, bench, other, ran):
    flashed(esp32(world), "x", "1")
    b = at(bench, "1-1.2")
    fw = bench.shelf.add("x.bin", esp_full("ESP32", "x", "2"))
    plan = bench.plan("identify", b["id"])          # free when it was planned
    other(world.boards["1-1.2"].port)
    ran.clear()
    for run in (lambda: bench.start(plan["action"], plan["token"]), lambda: bench.plan("identify", b["id"]), lambda: bench.plan("install", b["id"], fw["id"]),
                lambda: bench.plan("backup", b["id"]), lambda: bench.plan("erase", b["id"]), lambda: bench.listen(b["id"], 115200, 8, "N", 1),
                lambda: bench.begin("erase", b["id"], "", bench.options({}))):
        with pytest.raises(Refused, match="Another program is using this board.*not touched"):
            run()
    assert ran == []
    with pytest.raises(serialport.PortError, match="Another program is using this port"):
        serialport.Port(world.boards["1-1.2"].port)
    assert ran == []


def test_a_program_without_a_lock_is_still_seen_by_the_helper(world, bench, ran):
    esp32(world)
    world.open = [{"node": "188:0", "pid": 1, "name": "avrdude", "unit": "", "parents": []}]
    assert locks.holder(world.boards["1-1.2"].port) == ""      # the lock list knows nothing of it
    with pytest.raises(Refused, match="avrdude is using this board"):
        bench.plan("identify", at(bench, "1-1.2")["id"])
    assert ran == []


def test_a_board_taken_between_two_steps_stops_the_job_before_the_next_program(world, bench, other, ran, monkeypatch):
    flashed(esp32(world), "x", "1")
    do(bench, "identify", "1-1.2")
    fw = bench.shelf.add("y.bin", esp_full("ESP32", "y", "2"))
    before, again = world.boards["1-1.2"].flash.read_bytes(), []
    from board_programmer import ports

    def lost(self):   # the moment after esptool let go: another tool is quicker
        if not again:
            again.append(other(self.path))
    monkeypatch.setattr(ports.Keeper, "again", lost)
    ran.clear()
    job = do(bench, "install", "1-1.2", fw["id"], backup=False)
    assert job.state == "failed" and "Another program opened this board" in job.says, job.view(True)
    assert ran.count("esptool") == 1 and world.boards["1-1.2"].flash.read_bytes() == before


# 3. Others see the port as ours ----------------------------------------------------------------------------------------

SEEN = """import sys,time; sys.path.insert(0, sys.argv[2])
from benchkit.ports import holder
last = time.monotonic(); worst = held = 0.0
print('looking', flush=True)
import threading; stop = threading.Event(); threading.Thread(target=lambda: (sys.stdin.read(), stop.set()), daemon=True).start()
began = False
while not stop.is_set():
    now = time.monotonic()
    if holder(sys.argv[1]):
        if began: worst = max(worst, now - last)
        began, last, held = True, now, held + 1
    time.sleep(0.002)
print(worst, held)"""


@pytest.fixture
def watched():
    """Another process asking all the time who has a port. ends() gives the longest it looked free between two looks that did not."""
    running = []

    def begin(path: str):
        p = subprocess.Popen([sys.executable, "-c", SEEN, path, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        running.append(p)
        assert p.stdout.readline() == "looking\n"

        def ends() -> tuple[float, int]:
            out, _ = p.communicate("", timeout=10)
            worst, held = out.split()
            return float(worst), int(float(held))
        return ends
    yield begin
    for p in running:
        p.kill()


def test_the_terminal_holds_the_port_for_others_to_see(world, bench, watched):
    flashed(esp32(world), "x", "1")
    ends = watched(world.boards["1-1.2"].port)
    bench.listen(at(bench, "1-1.2")["id"], 115200, 8, "N", 1)
    time.sleep(0.5)
    bench.hush()
    time.sleep(0.1)
    worst, held = ends()
    assert held > 20 and worst < 0.15
    assert locks.holder(world.boards["1-1.2"].port) == ""


def test_a_job_holds_the_port_through_all_its_steps(world, bench, watched):
    flashed(esp32(world), "x", "1")
    do(bench, "identify", "1-1.2")
    fw = bench.shelf.add("y.bin", esp_full("ESP32", "y", "2", b"ESPHome version 2026.12.0\0"))
    world.env["PROGRAMMER_PRETEND_PACE"] = "0.2"
    ends = watched(world.boards["1-1.2"].port)
    job = do(bench, "install", "1-1.2", fw["id"], erase=True)
    worst, held = ends()
    assert job.state == "passed" and job.ended - job.started > 1.5, job.view(True)
    # esptool takes its lock itself: between ours and its own there are some hundredths of a second, five times over.
    assert held > 100 and worst < 0.4, worst


def test_a_flasher_without_a_lock_of_its_own_runs_under_ours(world, bench, watched):
    world.add("1-1.3", 0x1A86, 0x7523, "", "USB Serial", "", "ttyUSB1", dev=13, chip="ATmega328P", signature="1e950f", part="m328p", baud=115200, flash=32768)
    do(bench, "identify", "1-1.3", ask="avr")
    item = bench.shelf.add("blink.hex", hexed(b"\x0c\x94\x34\x00\x0c\x94\x51\x00" + bytes(range(200))))
    bench.shelf.edit(item["id"], {"chips": ["ATmega328P"]})
    world.env["PROGRAMMER_PRETEND_PACE"] = "0.2"
    ends = watched(world.boards["1-1.3"].port)
    assert do(bench, "install", "1-1.3", item["id"]).state == "passed"
    worst, held = ends()
    assert held > 100 and worst < 0.15, worst      # never let go of, from the first step to the last
    assert locks.holder(world.boards["1-1.3"].port) == ""


def test_our_own_flasher_is_not_taken_for_another_tool(world, bench, other):
    s3(world)
    port = world.boards["1-1.1"].port
    child = other(port)
    # The kernel lists the lock under the flasher's number; the helper knows it for a child of this process.
    ours = Watch(lambda: {"holders": [{"node": "166:0", "pid": child.pid, "name": "esptool", "unit": "", "parents": [os.getpid()]}], "mounted": []})
    assert ours.of(["166:0"], [port])["state"] == "free"
    nobody = Watch(lambda: {"holders": [], "mounted": []})
    assert nobody.of(["166:0"], [port]) == {"state": "used", "by": "another program", "tool": ""}


def test_a_page_that_looks_on_does_not_make_our_work_somebody_elses(world, bench):
    """The page asks for the boards all through a job, and the helper's last answer is from before the flasher began."""
    flashed(esp32(world), "x", "1")
    world.env["PROGRAMMER_PRETEND_PACE"] = "0.15"
    plan = bench.plan("identify", at(bench, "1-1.2")["id"])
    job, seen = bench.start(plan["action"], plan["token"]), set()
    while not job.done.is_set():
        seen.add(at(bench, "1-1.2")["use"]["state"])
        time.sleep(0.01)
    assert job.state == "passed" and seen <= {"busy", "free"}
    assert at(bench, "1-1.2")["use"]["state"] == "free" and bench.others == {}
    assert do(bench, "backup", "1-1.2").state == "passed"


def test_a_lock_is_named_even_when_the_helper_is_down(world, bench, other):
    esp32(world)
    world.blind = True
    assert at(bench, "1-1.2")["use"]["state"] == "unknown"
    other(world.boards["1-1.2"].port)
    assert at(bench, "1-1.2")["use"]["state"] == "used"
    assert threading.active_count() < 60 and wait_for(lambda: True)
