"""The root helper's commands, on made-up drives. The engine, the images and the files are the real ones."""

import json
import os
import shutil
import socket
import threading
import time

import pytest

from conftest import MIB
from usb_drives.pretend import GB, Machine, Virtual, boot_sector, peek, pi_image
from usb_drives.root import fat, helper, media


@pytest.fixture
def rig(tmp_path):
    m = Machine(tmp_path)
    return m, helper.Helper(m)


def ask(rig, do, **m):
    return helper.answer(rig[1], {"do": do, **m})


def pick(info):
    return {k: info[k] for k in ("name", "seq", "size", "serial", "model")}


def finish(rig, got, seconds=30):
    assert got["ok"], got
    job = rig[1].jobs[got["id"]]
    assert job.over.wait(seconds)
    return job


def drives(rig):
    """The drives, once what is on them has been read."""
    for _ in range(200):
        rows = ask(rig, "look")["drives"]
        if all(r["contents"] or r["job"] or r["system"] for r in rows):
            return {r["name"]: r for r in rows}
        time.sleep(0.02)
    raise AssertionError("the drives were never read")


def test_drives_are_listed_with_what_is_on_them(rig):
    m, _ = rig
    disk = Virtual(256 * MIB)
    disk.write(pi_image(), 0)
    m.plug("sda", disk, "SanDisk", "Ultra", "4C53")
    m.plug("sdb", Virtual(GB // MIB * MIB))
    got = drives(rig)
    assert got["sda"]["contents"]["says"] == "Raspberry Pi OS of 2026-12-22" and got["sdb"]["contents"]["is"] == "blank"


def test_an_image_is_written_with_its_settings_and_the_drive_let_go(rig):
    m, h = rig
    (m.images / "pi.img").write_bytes(pi_image())
    info = m.plug("sda", Virtual(512 * MIB), "SanDisk", "Ultra", "4C53")
    drives(rig)
    got = ask(rig, "start", kind="write", drive=pick(info), options={"source": {"in": "images", "name": "pi.img"}, "settings": {"files": {"user-data": "#cloud-config\nhostname: a\n", "meta-data": "instance-id: x\n"}, "cmdline": " ds=nocloud;i=x"}})
    job = finish(rig, got)
    assert job.state == "done" and job.result["settings"] and job.about["image"] == "pi.img", job.view(True)
    disk = m.drives["sda"]["disk"]
    part = media.table(lambda a, n: peek(disk, a, n), disk.size)[1][0]
    f = fat.Fat(lambda a, n: peek(disk, a, n), None, part["start"], part["size"])
    assert f.read("user-data") == b"#cloud-config\nhostname: a\n" and f.read("cmdline.txt").endswith(b"rootwait ds=nocloud;i=x")
    assert not h.busy and not m.taken and drives(rig)["sda"]["contents"]["is"] == "rpios"


@pytest.mark.parametrize("settings", [{"files": {"config.txt": "x"}}, {"files": {"user-data": 1}}, {"files": {}, "cmdline": "x\ny"}, {"files": {}, "cmdline": " init=$(sh)"}, {"files": [], "cmdline": ""}])
def test_only_the_first_boot_files_can_be_stored(rig, settings):
    m, _ = rig
    (m.images / "pi.img").write_bytes(pi_image())
    info = m.plug("sda", Virtual(512 * MIB))
    got = ask(rig, "start", kind="write", drive=pick(info), options={"source": {"in": "images", "name": "pi.img"}, "settings": settings})
    assert not got["ok"] and "settings" in got["says"] and not m.taken


def test_nothing_that_writes_starts_while_writes_are_off(rig):
    m, h = rig
    m.on = False
    (m.images / "a.img").write_bytes(b"x" * 4096)
    a, b = m.plug("sda", Virtual(GB // MIB * MIB)), m.plug("sdb", Virtual(GB // MIB * MIB))
    for kind, options in (("quick", {}), ("full", {}), ("speed", {}), ("erase", {}), ("write", {"source": {"in": "images", "name": "a.img"}}), ("clone", {"onto": pick(b)}), ("backup", {"to": pick(b), "name": "x"}), ("put", {"names": ["a.img"], "from": "images"})):
        got = ask(rig, "start", kind=kind, drive=pick(a), options=options)
        assert not got["ok"] and "Writes are off" in got["says"], kind
    assert not h.jobs and not m.drives["sda"]["disk"].store.starts
    assert ask(rig, "start", kind="check", drive=pick(a))["ok"]


@pytest.mark.parametrize("kind", ["quick", "full", "speed", "erase", "write", "check", "backup", "clone", "put"])
def test_no_work_touches_the_systems_disk_or_a_swapped_one(rig, kind):
    m, h = rig
    (m.images / "a.img").write_bytes(b"x" * 4096)
    boot = m.plug("sda", Virtual(GB // MIB * MIB), system=True)
    other = m.plug("sdb", Virtual(GB // MIB * MIB))
    options = {"source": {"in": "images", "name": "a.img"}, "onto": pick(other), "name": "b", "names": ["a.img"], "from": "images"}
    assert not ask(rig, "start", kind=kind, drive=pick(boot), options=options)["ok"]
    swapped = {**pick(other), "seq": other["seq"] - 1}
    got = ask(rig, "start", kind=kind, drive=swapped, options={**options, "onto": pick(boot)})
    assert not got["ok"] and "not the drive that was chosen" in got["says"]
    if kind == "clone":
        assert not ask(rig, "start", kind=kind, drive=pick(other), options={"onto": pick(boot)})["ok"]
    assert not h.busy and not m.taken and not m.drives["sda"]["disk"].store.starts and not m.drives["sdb"]["disk"].store.starts


def test_one_drive_has_one_job(rig):
    m, h = rig
    a = m.plug("sda", Virtual(64 * GB // MIB * MIB, lapse=2000))
    b = m.plug("sdb", Virtual(64 * GB // MIB * MIB))
    first = ask(rig, "start", kind="full", drive=pick(a))
    assert first["ok"]
    for kind, drive, options in (("quick", a, {}), ("clone", b, {"onto": pick(a)}), ("backup", b, {"to": pick(a), "name": "x"})):
        got = ask(rig, "start", kind=kind, drive=pick(drive), options=options)
        assert not got["ok"] and "already going on" in got["says"]
    assert not ask(rig, "eject", drive=pick(a))["ok"] and not ask(rig, "dir", drive=pick(a))["ok"]
    assert ask(rig, "stop", id=first["id"])["ok"]
    assert finish(rig, first).state == "stopped" and not h.busy


def test_a_backup_to_this_device_and_back_onto_another_card(rig):
    if not shutil.which("zstd"):
        pytest.skip("no zstd here")
    m, _ = rig
    disk = Virtual(256 * MIB)
    image = pi_image()
    disk.write(image, 0)
    a = m.plug("sda", disk)
    plan = ask(rig, "room", drive=pick(a))
    assert plan["ok"] and plan["end"] == len(image) and plan["guess"] < len(image)
    job = finish(rig, ask(rig, "start", kind="backup", drive=pick(a), options={"name": "Kitchen Pi"}))
    assert job.state == "done" and job.result["file"] == "Kitchen Pi.img.zst", job.view(True)
    assert not ask(rig, "start", kind="backup", drive=pick(a), options={"name": "Kitchen Pi"})["ok"]
    b = m.plug("sdb", Virtual(128 * MIB))
    assert finish(rig, ask(rig, "start", kind="write", drive=pick(b), options={"source": {"in": "images", "name": "Kitchen Pi.img.zst"}})).state == "done"
    assert peek(m.drives["sdb"]["disk"], 0, len(image)) == image


def test_a_backup_onto_a_stick_and_a_clone(rig, tmp_path):
    m, _ = rig
    disk = Virtual(256 * MIB)
    disk.write(pi_image(), 0)
    a = m.plug("sda", disk)
    stick = Virtual(32 * GB // MIB * MIB)
    stick.write(boot_sector("exfat", stick.size, "DATA"), 0)
    b = m.plug("sdb", stick, files=tmp_path / "stick")
    assert drives(rig)["sdb"]["contents"]["says"] == "exFAT drive named DATA"
    job = finish(rig, ask(rig, "start", kind="backup", drive=pick(a), options={"name": "one", "how": "raw", "to": pick(b), "number": 0}))
    assert job.state == "done" and (tmp_path / "stick/one.img").read_bytes() == pi_image()[:0] + peek(disk, 0, len(pi_image()))
    c = m.plug("sdc", Virtual(512 * MIB))
    assert finish(rig, ask(rig, "start", kind="clone", drive=pick(a), options={"onto": pick(c)})).state == "done"
    assert drives(rig)["sdc"]["contents"]["is"] == "rpios"


def test_a_big_backup_does_not_go_on_fat32(rig, tmp_path):
    m, _ = rig
    disk = Virtual(64 * GB // MIB * MIB)
    a = m.plug("sda", disk)
    stick = Virtual(128 * GB // MIB * MIB)
    stick.write(boot_sector("fat32", stick.size, "DATA"), 0)
    b = m.plug("sdb", stick, files=tmp_path / "stick")
    drives(rig)
    job = finish(rig, ask(rig, "start", kind="backup", drive=pick(a), options={"name": "one", "how": "raw", "to": pick(b), "number": 0}))
    assert job.state == "failed" and ("exFAT" in job.says or "room" in job.says) and os.listdir(tmp_path / "stick") == []


def test_erase_leaves_a_drive_ready_for_use(rig):
    m, _ = rig
    disk = Virtual(32 * GB // MIB * MIB)
    disk.write(pi_image(), 0)
    a = m.plug("sda", disk)
    drives(rig)
    job = finish(rig, ask(rig, "start", kind="erase", drive=pick(a), options={"fs": "exfat", "label": "Bench"}))
    assert job.state == "done"
    got = drives(rig)["sda"]["contents"]
    assert got["says"] == "exFAT drive named Bench" and len(got["parts"]) == 1
    assert not ask(rig, "start", kind="erase", drive=pick(a), options={"fs": "exfat", "label": "a;b"})["ok"]


def test_files_on_a_drive(rig, tmp_path):
    m, _ = rig
    stick = Virtual(32 * GB // MIB * MIB)
    stick.write(boot_sector("fat32", stick.size, "DATA"), 0)
    home = tmp_path / "stick"
    (home / "Photos").mkdir(parents=True)
    (home / "Photos/a.jpg").write_bytes(b"jpeg")
    os.symlink("/etc/passwd", home / "link")
    os.symlink("/etc", home / "etc")
    a = m.plug("sda", stick, files=home)
    drives(rig)
    rows = ask(rig, "dir", drive=pick(a))["rows"]
    assert [r["name"] for r in rows] == ["Photos"]
    got = ask(rig, "open", drive=pick(a), path=["Photos", "a.jpg"])
    assert os.read(got["fd"], 10) == b"jpeg" and got["size"] == 4
    os.close(got["fd"])
    for path in (["link"], ["etc", "passwd"], ["..", "a"], ["Photos/a.jpg"], [""], ["Photos"], [], "x", ["\0"], [7]):
        assert not ask(rig, "open", drive=pick(a), path=path)["ok"], path
    (m.files / "Screen 1.png").write_bytes(b"png")
    (home / "Screen 1.png").write_bytes(b"older")
    job = finish(rig, ask(rig, "start", kind="put", drive=pick(a), options={"from": "files", "names": ["Screen 1.png"]}))
    assert job.state == "done" and (home / "Screen 1 (2).png").read_bytes() == b"png" and (home / "Screen 1.png").read_bytes() == b"older"
    assert not ask(rig, "start", kind="put", drive=pick(a), options={"from": "files", "names": ["../../etc/passwd"]})["ok"]


def test_a_drive_pulled_in_the_middle(rig):
    m, h = rig
    a = m.plug("sda", Virtual(32 * GB // MIB * MIB, lapse=1500))
    got = ask(rig, "start", kind="full", drive=pick(a))
    time.sleep(0.3)
    m.pull("sda")
    job = finish(rig, got)
    assert job.state == "failed" and job.why == "gone" and not h.busy
    assert ask(rig, "look")["jobs"][0]["why"] == "gone"


@pytest.mark.parametrize("m", [{}, [], None, 7, {"do": "answer"}, {"do": "__init__"}, {"do": "_writing"}, {"do": "start"}, {"do": "start", "kind": "quick", "drive": []}, {"do": "job", "id": []}, {"do": "look", "after": "x"},
                               {"do": "dir", "drive": {"name": "../x"}}, {"do": "image", "source": {"in": "images", "name": "../../x"}}, {"do": "image", "source": {"in": "etc", "name": "passwd"}}, {"do": "eject", "drive": {"name": "sda"}}])
def test_nonsense_gets_a_sentence(rig, m):
    got = helper.answer(rig[1], m)
    assert got["ok"] is False and got["says"].endswith(".")


def test_the_socket_answers_the_tools_user_and_passes_a_file(rig, tmp_path):
    m, h = rig
    stick = Virtual(GB // MIB * MIB)
    stick.write(boot_sector("fat32", stick.size, "DATA"), 0)
    home = tmp_path / "stick"
    home.mkdir()
    (home / "a.txt").write_bytes(b"hello")
    a = m.plug("sda", stick, files=home)
    from usb_drives.link import Link
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(tmp_path / "s"))
    server.listen()

    def serve(allowed):
        conn, _ = server.accept()
        helper.serve_one(h, conn, allowed)
    link = Link(tmp_path / "s")
    for allowed, works in (({os.getuid()}, True), ({os.getuid() + 1}, False)):
        t = threading.Thread(target=serve, args=(allowed,))
        t.start()
        if works:
            got = link.ask("open", drive=pick(a), path=["a.txt"])
            with os.fdopen(got["fd"], "rb") as f:
                assert f.read() == b"hello"
        else:
            with pytest.raises(Exception, match="helper"):
                link.ask("look")
        t.join()
    assert json.dumps(ask(rig, "look"))
