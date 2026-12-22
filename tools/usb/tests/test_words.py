"""USB devices, descriptors, sockets and the kernel's lines, from a made-up /sys and in words."""

import os
import struct

import pytest

from usb_drives import descriptors, kernel, names, sockets, usbtree, verdicts
from usb_drives.store import drive_name

PI4 = sockets.board("Raspberry Pi 4 Model B Rev 1.5")


def bos(*caps):
    body = b"".join(bytes([len(c) + 2, 0x10]) + c for c in caps)
    return bytes([5, 0x0F]) + struct.pack("<HB", 5 + len(body), len(caps)) + body


SUPER = bytes([3, 0]) + struct.pack("<HBBH", 0x000E, 1, 10, 0x07FF)
LPM = bytes([2]) + struct.pack("<I", 6)


class Tree:
    def __init__(self, root):
        self.root = root
        self.base = root / "bus/usb/devices"
        self.base.mkdir(parents=True)

    def add(self, path, vid, pid, speed, cls=(0, 0, 0), faces=(), **more):
        at = self.base / path
        at.mkdir()
        files = {"idVendor": f"{vid:04x}", "idProduct": f"{pid:04x}", "speed": speed, "bDeviceClass": f"{cls[0]:02x}", "bDeviceSubClass": f"{cls[1]:02x}", "bDeviceProtocol": f"{cls[2]:02x}", "bMaxPower": "100mA", "bmAttributes": "80",
                 "busnum": path.split("-")[0], "devnum": "7", "maxchild": "0", "version": " 2.00", **more}
        for k, v in files.items():
            (at / k).write_bytes(v if isinstance(v, bytes) else f"{v}\n".encode())
        for i, (c, driver, *links) in enumerate(faces):
            face = at / f"{path}:1.{i}"
            face.mkdir()
            for k, v in zip(("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol"), c, strict=True):
                (face / k).write_text(f"{v:02x}\n")
            (face / "bInterfaceNumber").write_text(f"{i:02x}\n")
            if driver:
                (self.root / "drivers" / driver).mkdir(parents=True, exist_ok=True)
                os.symlink(self.root / "drivers" / driver, face / "driver")
            for link in links:
                (face / link).mkdir(parents=True)


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


DISK = (8, 6, 0x50)


def test_a_usb_3_stick_at_usb_2_speed_is_told_from_a_usb_2_stick(tree):
    tree.add("1-1.2", 0x0781, 0x5581, 480, faces=[(DISK, "usb-storage", "host0/target0:0:0/0:0:0:0/block/sda")], manufacturer="SanDisk", product="Ultra", version=" 2.10", bos_descriptors=bos(LPM, SUPER))
    tree.add("1-1.4", 0x0951, 0x1666, 480, faces=[(DISK, "usb-storage", "host1/target1:0:0/1:0:0:0/block/sdb")], manufacturer="Kingston", product="DataTraveler", version=" 2.10", bos_descriptors=bos(LPM))
    slow, fine = usbtree.scan(tree.root)
    assert (slow["can"], slow["speed"], slow["links"]) == (5000, 480, {"disk": ["sda"]})
    assert usbtree.advice(slow)[0]["title"] == "Running at USB 2 speed" and "blue socket" in usbtree.advice(slow)[0]["text"]
    assert fine["can"] == 480 and usbtree.advice(fine) == []


def test_the_slow_half_of_a_usb_3_hub_is_not_a_fault(tree):
    tree.add("1-1.1", 0x05E3, 0x0610, 480, cls=(9, 0, 1), maxchild="4", version=" 2.10", bos_descriptors=bos(SUPER))
    tree.add("2-1", 0x05E3, 0x0620, 5000, cls=(9, 0, 3), maxchild="4", version=" 3.20")
    all_ = usbtree.scan(tree.root)
    assert not any(usbtree.advice(d, all_) for d in all_)
    assert usbtree.advice(all_[0], all_[:1])[0]["title"] == "Running at USB 2 speed"      # alone it is one


@pytest.mark.parametrize("vid,pid,cls,faces,what", [
    (0x10C4, 0xEA60, (0, 0, 0), [((255, 0, 0), "cp210x", "ttyUSB0/tty/ttyUSB0")], "USB serial adapter with a CP210x chip"),
    (0x1A86, 0x7523, (255, 0, 0), [((255, 1, 2), "ch341", "ttyUSB1")], "USB serial adapter with a CH340 chip"),
    (0x303A, 0x1001, (0xEF, 2, 1), [((2, 2, 0), "cdc_acm", "tty/ttyACM0"), ((10, 2, 0), "cdc_acm")], "Device with a serial port"),
    (0x046D, 0xC077, (0, 0, 0), [((3, 1, 2), "usbhid")], "Mouse"),
    (0x046D, 0xC52B, (0, 0, 0), [((3, 1, 1), "usbhid"), ((3, 1, 2), "usbhid")], "Keyboard and mouse"),
    (0x0BDA, 0x8153, (0, 0, 0), [((255, 255, 0), "r8152", "net/eth1")], "Network adapter"),
    (0x152D, 0x0578, (0, 0, 0), [((8, 6, 0x62), "uas", "host0/target0:0:0/0:0:0:0/block/sda")], "USB disk or SSD"),
    (0x05E3, 0x0749, (0, 0, 0), [(DISK, "usb-storage", "host0/target0:0:0/0:0:0:0/block/sda", "host0/target0:0:0/0:0:0:1/block/sdb")], "Card reader"),
    (0x046D, 0x0825, (0xEF, 2, 1), [((14, 1, 0), "uvcvideo", "video4linux/video0"), ((1, 1, 0), "snd-usb-audio", "sound/card1")], "Camera"),
    (0x0483, 0xDF11, (0, 0, 0), [((0xFE, 1, 2), "")], "Board waiting for firmware (DFU)"),
    (0x0A12, 0x0001, (0xE0, 1, 1), [((0xE0, 1, 1), "btusb", "bluetooth/hci1")], "Bluetooth adapter"),
    (0x1234, 0x5678, (255, 0, 0), [((255, 0, 0), "")], "USB device")])
def test_what_a_device_is_in_words(tree, vid, pid, cls, faces, what):
    tree.add("1-1.3", vid, pid, 12, cls, faces)
    (d,) = usbtree.scan(tree.root)
    assert usbtree.kind(d)[0] == what and usbtree.title(d)


def test_a_device_with_a_nasty_name_does_no_harm(tree):
    tree.add("1-1.3", 0x1234, 0x5678, 12, manufacturer=b"\x1b[31m<b>\xff\xfe\n\n", product=b"A" * 900, serial=b"\0\0", bMaxPower="lots", bos_descriptors=b"\x05\x0f\xff\xff\xff\x00\x00", idProduct="zzzz")
    (d,) = usbtree.scan(tree.root)
    assert d["maker"] == "[31m<b>" and len(d["product"]) == 80 and d["serial"] == "" and d["power"] == 0 and d["pid"] == 0


def test_descriptors_as_rows():
    raw = bytes.fromhex("12010002ef0201403a3001100101010203010902620003010 0c0fa080b000202020000090400000102020000052400100105240100010424020205240600010705820340000109040100020a0200000705010240000007058102400000090402000 2ffff010007050202400000070583024000 00".replace(" ", ""))
    rows = descriptors.rows(raw)
    assert rows[0]["title"] == "Device" and ["USB version", "2.00"] in rows[0]["facts"] and ["Power", "its own supply"] in rows[1]["facts"] and ["Asks for", "500 mA"] in rows[1]["facts"]
    assert any(r["title"] == "Endpoint 2 in" and ["Transfer", "Interrupt"] in r["facts"] for r in rows)
    for cut in range(len(raw)):
        descriptors.rows(raw[:cut])
        descriptors.rows(raw[cut:])
        descriptors.best_speed(raw[cut:])


def test_ten_gigabits():
    plus = bytes([0x0A, 0]) + struct.pack("<IHHII", 1, 0x1100, 0, 0x000A40B0, 0x000A40B0)
    assert descriptors.best_speed(bos(SUPER, plus)) == 10000


def test_the_database_knows_names():
    assert "SanDisk" in names.maker(0x0781) and names.product(0x0781, 0x5581) == "Ultra" and names.maker(0xFFFE) == ""
    assert names.kind(8) == "Mass Storage" and names.full(8, 6, 0x50) == "Mass Storage, SCSI, Bulk-Only"


# Sockets ---------------------------------------------------------------------------------------

def test_where_a_device_is():
    assert sockets.place(PI4, "1-1.3") == ("a", True) and sockets.place(PI4, "2-1") == ("c", True) and sockets.place(PI4, "1-1.1.4.2") == ("c", False)
    assert sockets.place(PI4, "1-1") == ("", False) and sockets.place(PI4, "1-1.30") == ("", False)
    assert sockets.inside({"path": "1-1", "ports": 4}, PI4) and not sockets.inside({"path": "1-1.1", "ports": 4}, PI4)
    assert not PI4["checked"] and sockets.board("Some Other Board")["sockets"] == []


def test_what_a_person_showed_wins_over_what_was_assumed():
    b = sockets.board("Raspberry Pi 4 Model B Rev 1.4", {"a": ["1-1.1", "2-1"], "c": ["1-1.3", "2-3"], "b": 7, "d": ["../x"]})
    assert sockets.place(b, "1-1.1")[0] == "a" and sockets.place(b, "1-1.3")[0] == "c" and sockets.place(b, "1-1.4")[0] == "b" and not b["checked"]
    assert sockets.board("Raspberry Pi 4 Model B", {k: [f"1-1.{i}"] for i, k in enumerate("abcd", 1)})["checked"]
    assert sockets.pair("2-2") == ["1-1.2", "2-2"] and sockets.pair("3-1") == ["3-1"]


# The kernel -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("line,kind,path", [
    ("usb 1-1-port3: over-current change #2", "power", "1-1.3"),
    ("usb usb2-port1: over-current condition", "power", "2-1"),
    ("usb 1-1.4: device descriptor read/64, error -71", "cable", "1-1.4"),
    ("usb 1-1.4: device not accepting address 9, error -110", "cable", "1-1.4"),
    ("usb 1-1-port4: Cannot enable. Maybe the USB cable is bad?", "cable", "1-1.4"),
    ("usb 1-1-port4: unable to enumerate USB device", "cable", "1-1.4"),
    ("usb 2-2: reset SuperSpeed USB device number 3 using xhci_hcd", "reset", "2-2"),
    ("usb 1-1.2: reset high-speed USB device number 8 using xhci_hcd", "reset", "1-1.2"),
    ("usb 1-1.2: rejected 1 configuration due to insufficient available bus power", "power", "1-1.2"),
    ("hwmon hwmon1: Undervoltage detected!", "supply", ""),
    ("xhci_hcd 0000:01:00.0: HC died; cleaning up", "dead", ""),
    ("critical medium error, dev sda, sector 123456 op 0x0:(READ) flags 0x0 phys_seg 1 prio class 2", "medium", ""),
    ("I/O error, dev sdb, sector 0 op 0x1:(WRITE) flags 0x800 phys_seg 1 prio class 2", "io", "")])
def test_kernel_errors_become_sentences(line, kind, path):
    got = kernel.explain(line)
    assert got["kind"] == kind and got["path"] == path and got["text"].endswith(".") and "error -" not in got["text"]


@pytest.mark.parametrize("line", ["usb 1-1.3: new high-speed USB device number 5 using xhci_hcd", "usb 1-1.3: USB disconnect, device number 5", "usb 1-1.3: New USB device found, idVendor=0781", "sd 0:0:0:0: [sda] Attached SCSI removable disk", "sd 0:0:0:0: [sda] Write Protect is off"])
def test_ordinary_lines_are_left_out(line):
    assert kernel.explain(line) is None


# Results --------------------------------------------------------------------------------------------------

DRIVE = {"maker": "SanDisk", "model": "Ultra", "product": "SanDisk Ultra", "size": 64_000_000_000, "speed": 480, "unit": "0:0:0:0"}


def view(kind, state="done", why="", says="", firm=False, **result):
    return {"kind": kind, "state": state, "why": why, "says": says, "firm": firm, "drive": DRIVE, "about": {}, "result": result}


def test_the_large_word():
    r = verdicts.result(view("quick", verdict="fake", how="wraps", real=31_104_958_464))
    assert (r["word"], r["title"], r["tone"]) == ("FAKE", "It holds 31.1 GB, not 64 GB", "bad")
    assert verdicts.result(view("quick", verdict="good", samples=9, write=2e7, read=4e7))["word"] == "GENUINE"
    assert verdicts.result(view("full", verdict="good", write=2e7, read=4e7, slow=[[0, 1]]))["tone"] == "warn"
    assert verdicts.result(view("write", "failed", "gone", "It was pulled."))["word"] == "PULLED OUT"
    assert verdicts.result(view("erase", "stopped"))["tone"] == "warn" and "not changed" in verdicts.result(view("check", "stopped"))["text"]


@pytest.mark.parametrize("kind", list(verdicts.NAMES))
@pytest.mark.parametrize("state", ["done", "failed", "stopped"])
@pytest.mark.parametrize("verdict", ["good", "fake", "short", "dead", "bad", "erased", None])
def test_no_end_is_without_words(kind, state, verdict):
    r = verdicts.result(view(kind, state, "bad", "It failed.", verdict=verdict))
    assert r["word"] and r["title"] and "None" not in r["title"] + r["text"]
    assert not (state != "done" and r["tone"] == "ok")


def test_classes_go_by_the_slowest_stretch():
    r = {"write": 40e6, "write_worst": 22e6, "read": 90e6, "random_read": 1600, "random_write": 450}
    got = {c["name"]: c["ok"] for c in verdicts.classes(r)}
    assert got == {"Class 10": True, "U1": True, "U3": False, "V30": False, "V60": False, "V90": False, "A1": False, "A2": False}


def test_names_of_drives():
    assert drive_name(DRIVE) == "SanDisk Ultra"
    assert drive_name({"maker": "Generic-", "model": "SD/MMC", "product": "Generic USB3.0 Card Reader", "unit": "0:0:0:1"}) == "Card in Generic USB3.0 Card Reader, slot 2"
    assert drive_name({"maker": "", "model": "", "product": ""}) == "USB drive"


def test_a_disks_own_report():
    assert not verdicts.health({"smartctl": {}})["known"]
    bad = verdicts.health({"smart_status": {"passed": True}, "ata_smart_attributes": {"table": [{"id": 197, "raw": {"value": 8}}]}, "power_on_time": {"hours": 41000}})
    assert bad["tone"] == "bad" and ["Sectors waiting to be replaced", 8] in bad["facts"]
    assert verdicts.health({"smart_status": {"passed": False}})["title"].startswith("The drive says")
    assert verdicts.health({"smart_status": {"passed": True}, "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}]}})["tone"] == "ok"
