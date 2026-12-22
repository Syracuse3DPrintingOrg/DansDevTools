"""Which drives may be touched. The kernel's side is a made-up /sys and /proc, and files stand in for the drives."""

import os

import pytest

from usb_drives.root import guard
from usb_drives.root.guard import Refused

PI = "devices/platform/scb/pcie/0000:01:00.0"
HOST = "36 1 {root} / / rw,noatime shared:1 - ext4 /dev/root rw\n40 36 0:22 / /run rw - tmpfs tmpfs rw\n"


class Drives(guard.Drives):
    """facts() asks the kernel about a descriptor: here the file's name says which drive it is."""

    how = staticmethod(lambda: 0)

    def __init__(self, box):
        super().__init__(box.sys, box.proc, box.dev, box.etc, box.root / "media")
        self.box = box

    def facts(self, fd):
        name = os.path.basename(os.readlink(f"/proc/self/fd/{fd}"))
        return dict(self.box.facts[name]) if name in self.box.facts else {}

    def mounts(self, fresh=False):
        return super().mounts(True)


class Box:
    def __init__(self, root):
        self.root, self.sys, self.proc, self.dev, self.etc = root, root / "sys", root / "proc", root / "dev", root / "etc"
        self.facts = {}
        for p in ("sys/block", "sys/class/block", "sys/dev/block", "proc/1/ns", "dev", "etc"):
            (root / p).mkdir(parents=True)
        os.symlink("mnt:[1]", self.proc / "1/ns/mnt")
        (self.proc / "swaps").write_text("Filename Type Size Used Priority\n")
        (self.proc / "cmdline").write_text("console=tty1 root=PARTUUID=aa-02 rootwait")
        self.disk("mmcblk0", "179:0", f"{PI}/mmc_host/mmc0/mmc0:0001/block/mmcblk0", 15_000_000_000, parts=2, uuid="aa")
        self.root_on("179:2")
        self.drives = Drives(self)

    def disk(self, name, number, where, size, seq=20, parts=0, uuid="", usb=None, ro=0):
        at = self.sys / where
        (at / "queue").mkdir(parents=True)
        for k, v in {"diskseq": seq, "size": size // 512, "ro": ro, "removable": 1, "dev": number, "queue/logical_block_size": 512, "queue/rotational": 0}.items():
            (at / k).write_text(f"{v}\n")
        (at.parent.parent / "vendor").write_text("SanDisk \n")
        (at.parent.parent / "model").write_text("Ultra           \n")
        if not (at / "device").exists():
            os.symlink(at.parent.parent, at / "device")
        major, minor = number.split(":")
        for n in range(parts + 1):
            node = at if n == 0 else at / f"{name}{'p' if name[-1].isdigit() else ''}{n}"
            if n:
                node.mkdir()
                (node / "partition").write_text(f"{n}\n")
                (node / "start").write_text(f"{8192 * n}\n")
                (node / "size").write_text("8192\n")
                (node / "uevent").write_text(f"DEVTYPE=partition\nPARTUUID={uuid}-0{n}\n")
            os.symlink(node, self.sys / "class/block" / node.name)
            os.symlink(node, self.sys / "dev/block" / f"{major}:{int(minor) + n}")
        os.symlink(at, self.sys / "block" / name)
        (self.dev / name).write_bytes(b"\0" * 8192)
        self.facts[name] = {"major": int(major), "number": number, "seq": seq, "size": size, "locked": bool(ro)}
        return at

    def stick(self, name="sda", number="8:0", port="1-1.2", size=32_000_000_000, serial="4C53", **more):
        dev = self.sys / f"{PI}/usb1/1-1/{port}"
        dev.mkdir(parents=True, exist_ok=True)
        for k, v in {"idVendor": "0781", "serial": serial, "speed": "480", "manufacturer": "SanDisk", "product": "Ultra"}.items():
            (dev / k).write_text(v + "\n")
        n = int(number.split(":")[1]) // 16
        return self.disk(name, number, f"{PI}/usb1/1-1/{port}/{port}:1.0/host{n}/target{n}:0:0/{n}:0:0:0/block/{name}", size, **more)

    def root_on(self, number):
        (self.proc / "1/mountinfo").write_text(HOST.format(root=number))

    def process(self, pid, line, unit="", space=None):
        at = self.proc / str(pid)
        (at / "ns").mkdir(parents=True)
        os.symlink(f"mnt:[{space or pid}]", at / "ns/mnt")
        (at / "mountinfo").write_text(line)
        (at / "cgroup").write_text(f"0::/system.slice/{unit}\n")

    def pick(self, name="sda"):
        return self.drives.info(name)


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def refused(box, chosen, write=True):
    with pytest.raises(Refused) as err:
        box.drives.take(chosen, write).close()
    return str(err.value)


def test_a_stick_can_be_taken_and_is_described(box):
    box.stick(parts=1)
    (row,) = box.drives.list()
    assert (row["name"], row["maker"], row["model"], row["path"], row["speed"], row["system"], row["used"]) == ("sda", "SanDisk", "Ultra", "1-1.2", 480, False, "")
    assert row["parts"] == [{"name": "sda1", "number": 1, "start": 8192 * 512, "size": 8192 * 512}]
    held = box.drives.take(row, True)
    assert held.disk.size == 32_000_000_000
    held.close()


def test_the_card_the_device_runs_from_is_never_listed_or_taken(box):
    assert box.drives.list() == [] and box.drives.info("mmcblk0") is None
    chosen = {"name": "mmcblk0", "seq": 20, "size": 15_000_000_000, "serial": "", "model": ""}
    assert "Choose a drive" in refused(box, chosen)


def test_a_device_that_boots_from_usb_never_offers_that_disk(box):
    box.stick(parts=2)
    chosen = box.pick()
    box.root_on("8:2")
    (row,) = box.drives.list()
    assert row["system"]
    assert "runs from that disk" in refused(box, chosen)


def test_a_root_hidden_under_an_overlay_is_found_by_the_kernels_command_line(box):
    box.stick(parts=2, uuid="bb")
    (box.proc / "1/mountinfo").write_text("36 1 0:30 / / rw - overlay overlay rw,lowerdir=/ro\n")
    (box.proc / "cmdline").write_text("root=PARTUUID=bb-02 overlayroot=tmpfs")
    assert "runs from that disk" in refused(box, box.pick())


def test_when_the_root_cannot_be_told_nothing_is_written(box):
    box.stick()
    (box.proc / "1/mountinfo").write_text("36 1 0:30 / / rw - overlay overlay rw\n")
    (box.proc / "cmdline").write_text("quiet")
    assert box.drives.system() is None and not box.drives.list()[0]["system"]
    assert "nothing is written" in refused(box, box.pick())


def test_swap_and_boot_make_a_disk_the_systems(box):
    box.stick(parts=1)
    (box.proc / "1/mountinfo").write_text(HOST.format(root="179:2") + "41 36 8:1 / /boot/firmware rw - vfat /dev/sda1 rw\n")
    assert "runs from that disk" in refused(box, box.pick())


def test_a_drive_mounted_in_another_services_own_namespace_is_seen_and_named(box):
    box.stick(parts=1)
    box.process(700, HOST.format(root="179:2") + "99 36 8:1 / /run/ddt-launcher/media/sda1 ro - vfat /dev/sda1 ro\n", "ddt-launcher-helper.service")
    (row,) = box.drives.list()
    assert row["used"] == "Files on the home screen" and not row["system"]
    assert refused(box, row).startswith("Files on the home screen has this drive open")
    assert refused(box, row, False).startswith("Files on the home screen has this drive open")


def test_this_tools_own_look_inside_does_not_count_as_somebody_else(box):
    box.stick(parts=1)
    box.process(701, f"99 36 8:1 / {box.root}/media/sda1 ro - vfat /dev/sda1 ro\n", "ddt-usb-helper.service")
    assert box.drives.used("sda") == ""


def test_a_mapped_disk_on_a_stick_counts_as_the_stick(box):
    box.stick(parts=1)
    at = box.sys / "devices/virtual/block/dm-0"
    (at / "slaves/sda1").mkdir(parents=True)
    for link in ("class/block/dm-0", "dev/block/253:0"):
        os.symlink(at, box.sys / link)
    box.process(702, "99 36 253:0 / /mnt/vault rw - ext4 /dev/mapper/vault rw\n")
    assert box.drives.used("sda")


@pytest.mark.parametrize("change", [{"seq": 21}, {"size": 64_000_000_000}, {"serial": "other"}, {"model": "Extreme"}])
def test_another_stick_under_the_same_name_is_refused(box, change):
    box.stick()
    assert "not the drive that was chosen" in refused(box, {**box.pick(), **change})


def test_a_swap_between_the_look_and_the_opening_is_caught_on_the_descriptor(box):
    box.stick()
    chosen = box.pick()
    box.facts["sda"]["seq"] = 21
    assert "changed just now" in refused(box, chosen)
    box.facts["sda"].update(seq=20, size=1)
    assert "changed just now" in refused(box, chosen)


def test_a_name_that_leads_to_another_kind_of_disk_is_refused(box):
    """The node says sda, the kernel says it opened the card slot."""
    box.stick()
    chosen = box.pick()
    box.facts["sda"] = {**box.facts["mmcblk0"], "seq": 20, "size": 32_000_000_000}
    assert "not a USB drive" in refused(box, chosen)
    box.facts["sda"]["major"] = 8
    assert "not a USB drive" in refused(box, chosen)


def test_a_sata_disk_is_not_a_usb_one(box):
    box.disk("sdb", "8:16", f"{PI}/ata1/host1/target1:0:0/1:0:0:0/block/sdb", 500_000_000_000)
    assert box.drives.info("sdb") is None and box.drives.list() == []


def test_a_link_in_dev_is_not_followed(box):
    box.stick()
    chosen = box.pick()
    (box.dev / "sda").unlink()
    os.symlink(box.dev / "mmcblk0", box.dev / "sda")
    assert "could not be opened" in refused(box, chosen)


@pytest.mark.parametrize("name", ["sda1", "../sda", "/dev/sda", "sda\n", "loop0", "", None, 7, "nvme0n1", "zram0"])
def test_only_names_of_whole_drives_are_taken(box, name):
    box.stick()
    refused(box, {**box.pick(), "name": name})


def test_a_locked_card_can_be_read_and_not_written(box):
    box.stick(ro=1)
    assert "locked" in refused(box, box.pick())
    box.drives.take(box.pick(), False).close()


def test_two_programs_do_not_work_on_one_drive(box):
    box.stick()
    held = box.drives.take(box.pick(), True)
    assert "Another program" in refused(box, box.pick())
    held.close()
    box.drives.take(box.pick(), True).close()


def test_a_reader_without_a_card(box):
    box.stick(size=0)
    assert "no card" in refused(box, box.pick())


def test_the_units_keep_their_locks():
    """The helper may open SCSI disks and the kernel's messages, the page's program no device at all."""
    from pathlib import Path
    deploy = Path(__file__).parents[1] / "deploy"
    helper, page = ((deploy / n).read_text().splitlines() for n in ("usb-helper.service", "usb.service"))
    assert "DevicePolicy=closed" in helper and [x for x in helper if x.startswith("DeviceAllow=")] == ["DeviceAllow=block-sd rw", "DeviceAllow=/dev/kmsg r"]
    assert "DevicePolicy=closed" in page and not [x for x in page if x.startswith("DeviceAllow=")] and "CapabilityBoundingSet=" in page and "User=ddt-usb" in page
