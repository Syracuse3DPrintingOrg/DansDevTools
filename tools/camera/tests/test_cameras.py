"""Which nodes are cameras. The Raspberry Pi's list is what a Pi 4 on Debian 13 answered to QUERYCAP."""

import errno
import os

from inspection_camera import v4l2
from inspection_camera.cameras import Finder, is_camera

PI = [("video10", "bcm2835-codec", "bcm2835-codec-decode", "platform:bcm2835-codec", 0x4204000), ("video11", "bcm2835-codec", "bcm2835-codec-encode", "platform:bcm2835-codec", 0x4204000),
      ("video12", "bcm2835-codec", "bcm2835-codec-isp", "platform:bcm2835-codec", 0x4204000), ("video13", "bcm2835-isp", "bcm2835-isp", "platform:bcm2835-isp", 0x4200002),
      ("video14", "bcm2835-isp", "bcm2835-isp", "platform:bcm2835-isp", 0x4200001), ("video15", "bcm2835-isp", "bcm2835-isp", "platform:bcm2835-isp", 0x4200001),
      ("video16", "bcm2835-isp", "bcm2835-isp", "platform:bcm2835-isp", 0x4A00000), ("video18", "bcm2835-codec", "bcm2835-codec-image_fx", "platform:bcm2835-codec", 0x4204000),
      ("video19", "rpi-hevc-dec", "rpi-hevc-dec", "platform:rpi-hevc-dec", 0x4204000), ("video31", "bcm2835-codec", "bcm2835-codec-encode_image", "platform:bcm2835-codec", 0x4204000)]
UVC, UVC_META = 0x04200001, 0x04A00000


class Bench:
    """A /sys and a /dev with nodes that answer."""

    def __init__(self, tmp_path):
        self.sys, self.dev, self.usb = tmp_path / "sys", tmp_path / "dev", tmp_path / "usb"
        for d in (self.sys, self.dev, self.usb):
            d.mkdir()
        self.answers, self.asked = {}, []
        self.finder = Finder(self.sys, self.dev, self.open)

    def open(self, path):
        name = path.rsplit("/", 1)[-1]
        self.asked.append(name)
        answer = self.answers[name]
        if isinstance(answer, OSError):
            raise answer

        class D:
            def about(self):
                return answer

            def formats(self):
                return [{"format": "YUYV", "w": w, "h": h, "rates": [25.0]} for w, h in answer.get("sizes", [(640, 480)])]

            def close(self):
                pass
        return D()

    def node(self, name, driver, card, bus, caps, usb=None, label=None):
        folder = self.sys / name
        folder.mkdir()
        (folder / "name").write_text((label or card) + "\n")
        if usb:
            port, vendor, product, maker, title, serial = usb
            dev = self.usb / port
            at = dev / f"{port}:1.0"
            at.mkdir(parents=True, exist_ok=True)
            for k, v in (("idVendor", vendor), ("idProduct", product), ("manufacturer", maker), ("product", title), ("serial", serial)):
                if v:
                    (dev / k).write_text(v + "\n")
            os.symlink(at, folder / "device")
        self.answers[name] = {"driver": driver, "card": card, "bus": bus, "caps": caps}

    def pull(self, name):
        for f in (self.sys / name).iterdir():
            f.unlink()
        (self.sys / name).rmdir()


def test_none_of_a_pis_own_nodes_is_a_camera(tmp_path):
    for _, driver, card, bus, caps in PI:
        assert not is_camera({"driver": driver, "card": card, "bus": bus, "caps": caps}), card
    b = Bench(tmp_path)
    for n in PI:
        b.node(*n, label="unknown to the list of names")
    assert b.finder.find() == []


def test_a_microscope_is_found_once_and_not_its_metadata(tmp_path):
    b = Bench(tmp_path)
    for n in PI:
        b.node(*n)
    usb = ("1-1.2", "a168", "0990", "Example Optics", "USB Microscope", "")
    b.node("video0", "uvcvideo", "USB Microscope: USB Microscope", "usb-0000:01:00.0-1.2", UVC, usb)
    b.node("video1", "uvcvideo", "USB Microscope: USB Microscope", "usb-0000:01:00.0-1.2", UVC_META, usb)
    (cam,) = b.finder.find()
    assert cam["title"] == "Example Optics USB Microscope" and cam["node"] == "video0" and cam["port"] == "1-1.2"
    assert cam["model"] == "a168-0990" and cam["id"] == "a168-0990-1-1-2" and cam["path"].endswith("/video0")
    assert sorted(set(b.asked)) == ["video0", "video1"]          # the processors are known by name and not even opened
    b.asked.clear()
    assert b.finder.find() == [cam] and b.asked == []            # asked once, not every second
    b.pull("video0")
    assert b.finder.find() == []


def test_two_of_a_kind_and_one_that_cannot_be_opened(tmp_path):
    b = Bench(tmp_path)
    for n, port in enumerate(("1-1", "1-2")):
        b.node(f"video{n}", "uvcvideo", "Webcam", f"usb-{port}", UVC, (port, "046d", "0825", "", "Webcam C270", ""))
    ids = [c["id"] for c in b.finder.find()]
    assert len(set(ids)) == 2 and len({c["model"] for c in b.finder.find()}) == 1        # one scale does for both
    b.answers["video5"] = PermissionError(errno.EACCES, "no")
    (b.sys / "video5").mkdir()
    (b.sys / "video5" / "name").write_text("Other cam\n")
    assert len(b.finder.find()) == 2                              # not USB and not saying what it is: no camera
    at = b.usb / "1-3" / "1-3:1.0"
    at.mkdir(parents=True)
    (b.usb / "1-3" / "idVendor").write_text("1111\n")
    (b.usb / "1-3" / "idProduct").write_text("2222\n")
    os.symlink(at, b.sys / "video5" / "device")
    b.finder.known.clear()
    bad = [c for c in b.finder.find() if c["why"]]
    assert len(bad) == 1 and "video group" in bad[0]["why"] and "Errno" not in bad[0]["why"]
    b.answers["video5"] = {"driver": "uvcvideo", "card": "Other cam", "bus": "usb-3", "caps": UVC}
    assert not [c for c in b.finder.find() if c["why"]]           # asked again until it answers


def test_a_loopback_counts_and_an_output_does_not():
    assert is_camera({"driver": "v4l2 loopback", "card": "Dummy", "bus": "platform:v4l2loopback-000", "caps": UVC})
    assert not is_camera({"driver": "uvcvideo", "card": "x", "bus": "usb-1", "caps": v4l2.CAP_OUTPUT | v4l2.CAP_STREAMING})
    assert not is_camera({"driver": "uvcvideo", "card": "x", "bus": "usb-1", "caps": v4l2.CAP_CAPTURE})


def test_a_thermal_camera_is_left_to_its_own_tool(tmp_path):
    b = Bench(tmp_path)
    b.node("video0", "uvcvideo", "USB Camera", "usb-1", UVC, ("1-1", "0bda", "5830", "", "USB Camera", ""))
    b.answers["video0"]["sizes"] = [(256, 192), (256, 384)]
    (cam,) = b.finder.find()
    assert "Thermal Camera tool" in cam["why"]
    b.asked.clear()
    assert b.finder.find() == [cam] and b.asked == []            # that will not change: it is asked once
