"""Images onto cards and back, with the real unpacking programs and files that act as cards."""

import gzip
import lzma
import os
import random
import shutil
import subprocess
import zipfile

import pytest

from conftest import MIB, Bad, File, Pulled, Wraps, job
from usb_drives.pretend import fat_image, pi_image
from usb_drives.root import fat, imaging, media
from usb_drives.root.engine import Stopped, Trouble

IMAGE = random.Random(1).randbytes(MIB) * 9 + bytes(3 * MIB) + random.Random(2).randbytes(700_001)


def packed(folder, kind, data=IMAGE):
    at = folder / f"image.img.{kind}"
    if kind == "raw":
        at.write_bytes(data)
    elif kind == "gz":
        at.write_bytes(gzip.compress(data, 1))
    elif kind == "xz":
        at.write_bytes(lzma.compress(data, preset=0))
    elif kind == "zip":
        with zipfile.ZipFile(at, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("readme.txt", "hello")
            z.writestr("disk.img", data)
    else:
        if not shutil.which("zstd"):
            pytest.skip("no zstd here")
        at.write_bytes(subprocess.run(["zstd", "-1", "-c"], input=data, capture_output=True, check=True).stdout)
    return at


def write(j, disk, path, **more):
    fd = os.open(path, os.O_RDONLY)
    try:
        return imaging.write(j, disk, imaging.Source(fd), **more)
    finally:
        os.close(fd)


def content(disk, size=len(IMAGE)):
    buf = bytearray(size)
    disk.read(buf, 0)
    return bytes(buf)


@pytest.mark.parametrize("kind", ["raw", "gz", "xz", "zip", "zst"])
def test_every_kind_of_image_arrives_whole(tmp_path, card, kind):
    disk = card(File, 64 * MIB)
    disk.write(b"old backup table" * 32, 64 * MIB - 512)
    j = job(disk)
    out = write(j, disk, packed(tmp_path, kind))
    assert out["verdict"] == "written" and out["checked"] and len(IMAGE) <= out["bytes"] < len(IMAGE) + 4096
    assert content(disk) == IMAGE
    tail = bytearray(512)
    disk.read(tail, 64 * MIB - 512)
    assert not any(tail)
    assert [p["id"] for p in j.phases] == ["wipe", "write", "back", "table"] and not j.firm


@pytest.mark.parametrize("kind", ["raw", "xz", "zip"])
def test_the_unpacked_size_is_known_before(tmp_path, kind):
    fd = os.open(packed(tmp_path, kind), os.O_RDONLY)
    assert imaging.Source(fd).size == len(IMAGE)
    os.close(fd)


def test_a_zstd_file_of_known_size_says_it(tmp_path):
    if not shutil.which("zstd"):
        pytest.skip("no zstd here")
    (tmp_path / "a.img").write_bytes(IMAGE)
    subprocess.run(["zstd", "-1", "-q", str(tmp_path / "a.img")], check=True)
    fd = os.open(tmp_path / "a.img.zst", os.O_RDONLY)
    assert imaging.Source(fd).size == len(IMAGE)
    os.close(fd)


@pytest.mark.parametrize("kind", ["gz", "xz", "zst"])
def test_a_cut_off_file_leaves_a_card_that_looks_empty(tmp_path, card, kind):
    at = packed(tmp_path, kind)
    at.write_bytes(at.read_bytes()[:-200_000])
    disk = card(File, 64 * MIB)
    disk.write(b"\xaa" * 4096, 0)
    with pytest.raises(Trouble) as err:
        write(job(disk), disk, at)
    assert err.value.why == "source" and not any(content(disk, 4 * MIB))


def test_an_image_bigger_than_the_card(tmp_path, card):
    disk = card(File, 8 * MIB)
    for kind in ("raw", "gz"):      # one says its size, the other shows it on the way
        with pytest.raises(Trouble) as err:
            write(job(disk), disk, packed(tmp_path, kind))
        assert err.value.why == "small"


def test_a_fake_card_does_not_pass_a_write(tmp_path, card):
    disk = card(Wraps, 64 * MIB, 8 * MIB)
    with pytest.raises(Trouble) as err:
        write(job(disk), disk, packed(tmp_path, "raw"))
    assert err.value.why == "bad" and "did not read back" in str(err.value)


def test_a_card_that_flips_one_bit_does_not_pass(tmp_path, card):
    disk = card(File, 64 * MIB)
    real = disk.write

    def flip(buf, at):
        data = bytearray(buf)
        if at == 4 * MIB:
            data[1234] ^= 4
        real(data, at)
    disk.write = flip
    with pytest.raises(Trouble) as err:
        write(job(disk), disk, packed(tmp_path, "raw"))
    assert err.value.why == "bad"


def test_a_card_pulled_while_it_is_written(tmp_path, card):
    disk = card(Pulled, 64 * MIB, 11 * MIB)
    with pytest.raises(Trouble) as err:
        write(job(disk), disk, packed(tmp_path, "xz"))
    assert err.value.why == "gone"


def test_a_stopped_write_leaves_nothing_that_starts(tmp_path, card):
    disk = card(File, 64 * MIB)
    j = job(disk)
    real = disk.write

    def once(buf, at):
        real(buf, at)
        if at == 4 * MIB:
            j.cancel.set()
    disk.write = once
    with pytest.raises(Stopped):
        write(j, disk, packed(tmp_path, "raw"))
    assert not any(content(disk, 4 * MIB))


@pytest.mark.parametrize("how", ["zst", "gz", "raw"])
def test_a_backup_reads_back_and_restores_to_the_same_card(tmp_path, card, how):
    if not shutil.which(imaging.PACK[how][0]):
        pytest.skip("not here")
    disk = card(File, 24 * MIB)
    disk.write(IMAGE + bytes(-len(IMAGE) % 512), 0)
    out = os.open(tmp_path / f"b.img.{how}", os.O_RDWR | os.O_CREAT)
    got = imaging.save(job(disk), disk, 20 * MIB, out, how)
    assert got["verdict"] == "saved" and got["bytes"] == 20 * MIB and not got["lost"]
    os.close(out)
    new = card(File, 24 * MIB)
    write(job(new), new, tmp_path / f"b.img.{how}")
    assert content(new) == IMAGE


def test_a_backup_of_a_failing_card_goes_round_the_bad_places(tmp_path, card):
    disk = card(File, 16 * MIB)
    disk.write(IMAGE[:12 * MIB], 0)
    disk.__class__, disk.spots = Bad, [(5 * MIB + 4096, 5 * MIB + 12288)]
    out = os.open(tmp_path / "b.img", os.O_RDWR | os.O_CREAT)
    j = job(disk)
    got = imaging.save(j, disk, 16 * MIB, out, "raw")
    os.close(out)
    want = bytearray(IMAGE[:12 * MIB] + bytes(4 * MIB))
    want[5 * MIB + 4096:5 * MIB + 12288] = bytes(8192)
    assert got["lost"] == 8192 and j.areas == [[5 * MIB + 4096, 5 * MIB + 12288]]
    assert (tmp_path / "b.img").read_bytes() == bytes(want)


def test_a_backup_stops_before_it_fills_the_place_it_goes_to(tmp_path, card):
    disk = card(File, 32 * MIB)
    out = os.open(tmp_path / "b.img", os.O_RDWR | os.O_CREAT)
    room = iter([1, 1, 0, 0])
    with pytest.raises(Trouble) as err:
        imaging.save(job(disk), disk, 32 * MIB, out, "raw", left=lambda: next(room))
    os.close(out)
    assert err.value.why == "full"


def test_one_card_onto_another(card):
    a, b = card(File, 16 * MIB), card(File, 20 * MIB)
    a.write(IMAGE[:12 * MIB], 0)
    out = imaging.clone(job(b), a, b, 12 * MIB)
    assert out["verdict"] == "copied" and content(b, 12 * MIB) == IMAGE[:12 * MIB]
    small = card(File, 8 * MIB)
    with pytest.raises(Trouble) as err:
        imaging.clone(job(small), a, small, 12 * MIB)
    assert err.value.why == "small"


# What is on it, and the boot partition's files ----------------------------------------------------

def reader(data):
    return lambda at, size: bytes(data[at:at + size]).ljust(size, b"\0")


def test_a_pi_image_is_known_and_its_date_read():
    data = pi_image("2026-05-06")
    got = media.look(reader(data), len(data))
    assert (got["table"], got["is"], got["says"]) == ("mbr", "rpios", "Raspberry Pi OS of 2026-05-06")
    assert [(p["fs"], p["label"]) for p in got["parts"]] == [("fat32", "bootfs"), ("ext4", "rootfs")]
    assert got["end"] == len(data)


def test_a_table_from_a_stranger_does_no_harm():
    rng = random.Random(9)
    base = bytearray(pi_image()[:9 * MIB])
    for _ in range(400):
        data = bytearray(base)
        for _ in range(rng.randrange(1, 40)):
            data[rng.choice((rng.randrange(440, 512), 4 * MIB + rng.randrange(0, 512), 4 * MIB + rng.randrange(0, 90_000)))] = rng.randrange(256)
        media.look(reader(data), len(data))
        try:
            f = fat.Fat(reader(data), None, 4 * MIB, 5 * MIB)
            f.read("cmdline.txt")
        except fat.FatError:
            pass


def test_a_loop_of_partitions_ends():
    data = bytearray(4 * MIB)
    data[446:462] = b"\0" * 4 + b"\x05" + b"\0" * 3 + (8).to_bytes(4, "little") + (100).to_bytes(4, "little")
    data[510:512] = b"\x55\xaa"
    at = 8 * 512
    data[at + 462:at + 478] = b"\0" * 4 + b"\x05" + b"\0" * 3 + bytes(4) + (100).to_bytes(4, "little")
    data[at + 510:at + 512] = b"\x55\xaa"
    assert media.table(reader(data), len(data)) == ("mbr", [])


@pytest.mark.parametrize("size", [16 * MIB, 40 * MIB])
def test_files_in_the_boot_partition(size):
    data = bytearray(fat_image({"cmdline.txt": b"root=x rootwait\n", "config.txt": b"a" * 3000}, size, "bootfs"))

    def put(at, new):
        data[at:at + len(new)] = new
    big = random.Random(3).randbytes(70_000)
    for name, text in (("user-data", b"#cloud-config\n"), ("network-config", b"x" * 5000), ("user-data", big), ("firstrun.sh", b"#!/bin/sh\n"), ("cmdline.txt", b"root=x rootwait ds=nocloud;i=1"), ("empty", b"")):
        fat.Fat(reader(data), put, 0, size).write(name, text)
        assert fat.Fat(reader(data), None, 0, size).read(name) == text
    f = fat.Fat(reader(data), None, 0, size)
    assert f.read("config.txt") == b"a" * 3000 and f.label() == "bootfs"
    names = [x["name"] for x in f.files() if not x["attr"] & 8]
    assert sorted(names) == ["cmdline.txt", "config.txt", "empty", "firstrun.sh", "network-config", "user-data"]
    # Nothing is owned twice and nothing is lost: the chains add up to what is in use.
    used = {n for n in range(2, f.last + 1) if f._next(n)}
    chains = [f._chain(x["cluster"]) for x in f.files() if x["cluster"]] + ([f._chain(f.root)] if f.bits == 32 else [])
    assert sorted(used) == sorted(n for c in chains for n in c)


def test_a_full_boot_partition_says_so():
    data = bytearray(fat_image({"a.txt": b"x"}, 5 * MIB, "bootfs"))

    def put(at, new):
        data[at:at + len(new)] = new
    f = fat.Fat(reader(data), put, 0, len(data))
    with pytest.raises(fat.FatError, match="full"):
        for i in range(12):
            f.write(f"big{i}", bytes(MIB))


def test_the_table_for_a_fresh_drive():
    table, size = media.new_table(32_000_000_000, 0x07, 4 * MIB)
    kind, parts = media.table(lambda at, n: table[at:at + n].ljust(n, b"\0"), 32_000_000_000)
    assert kind == "mbr" and parts[0]["start"] == 4 * MIB and parts[0]["size"] == size and size % (4 * MIB) == 0 and 4 * MIB + size <= 32_000_000_000
