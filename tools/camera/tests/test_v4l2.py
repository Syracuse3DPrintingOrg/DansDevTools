"""The kernel's structures by the kernel's own header, and the capture against a make-believe kernel built from it."""

import errno
import os
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from inspection_camera import controls, v4l2

HERE = Path(__file__).parent
# What <linux/videodev2.h> answered on x86-64 and on arm64 (a Raspberry Pi 4, Debian 13). It was the same.
ABI = {k: int(v) for k, v in (line.rsplit(" ", 1) for line in (HERE / "abi.txt").read_text().splitlines())}
NAMES = {"QUERYCAP": "v4l2_capability", "ENUM_FMT": "v4l2_fmtdesc", "FORMAT": "v4l2_format", "REQBUFS": "v4l2_requestbuffers", "BUFFER": "v4l2_buffer", "PARM": "v4l2_streamparm",
         "CONTROL": "v4l2_control", "QUERYCTRL": "v4l2_queryctrl", "QUERYMENU": "v4l2_querymenu", "ENUM_FRAMESIZES": "v4l2_frmsizeenum", "ENUM_FRAMEINTERVALS": "v4l2_frmivalenum"}


def test_the_recorded_header_is_this_machines_header(tmp_path):
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc or not Path("/usr/include/linux/videodev2.h").exists():
        pytest.skip("no C compiler or no kernel headers here")
    subprocess.run([cc, "-o", tmp_path / "abi", HERE / "abi.c"], check=True, timeout=60)
    out = subprocess.run([tmp_path / "abi"], capture_output=True, text=True, check=True, timeout=10).stdout
    assert out == (HERE / "abi.txt").read_text()


def test_numbers_and_sizes():
    for shape, name in NAMES.items():
        assert v4l2.STRUCTS[shape].size == ABI[f"sizeof {name}"], name
    for name in v4l2.IOCTLS:
        assert v4l2.number(name) == ABI[f"VIDIOC_{name}"], name
    assert v4l2.fourcc("MJPG") == ABI["V4L2_PIX_FMT_MJPEG"] and v4l2.fourcc("YUYV") == ABI["V4L2_PIX_FMT_YUYV"]
    for ours, theirs in ((v4l2.CAP_CAPTURE, "CAP_VIDEO_CAPTURE"), (v4l2.CAP_M2M, "CAP_VIDEO_M2M"), (v4l2.CAP_M2M_MPLANE, "CAP_VIDEO_M2M_MPLANE"), (v4l2.CAP_META, "CAP_META_CAPTURE"), (v4l2.CAP_STREAMING, "CAP_STREAMING"),
                         (v4l2.CAP_DEVICE_CAPS, "CAP_DEVICE_CAPS"), (v4l2.PER_FRAME, "CAP_TIMEPERFRAME"), (v4l2.FLAG_ERROR, "BUF_FLAG_ERROR"), (v4l2.NEXT_CTRL, "CTRL_FLAG_NEXT_CTRL"), (v4l2.INACTIVE, "CTRL_FLAG_INACTIVE"),
                         (v4l2.DISABLED, "CTRL_FLAG_DISABLED"), (v4l2.GRABBED, "CTRL_FLAG_GRABBED"), (v4l2.READ_ONLY, "CTRL_FLAG_READ_ONLY"), (v4l2.WRITE_ONLY, "CTRL_FLAG_WRITE_ONLY")):
        assert ours == ABI[f"V4L2_{theirs}"], theirs
    for ours, theirs in ((controls.EXPOSURE_AUTO, "EXPOSURE_AUTO"), (controls.EXPOSURE, "EXPOSURE_ABSOLUTE"), (controls.FOCUS, "FOCUS_ABSOLUTE"), (controls.FOCUS_AUTO, "FOCUS_AUTO"), (controls.ZOOM, "ZOOM_ABSOLUTE"),
                         (controls.WB_AUTO, "AUTO_WHITE_BALANCE"), (controls.WB, "WHITE_BALANCE_TEMPERATURE"), (controls.GAIN_AUTO, "AUTOGAIN"), (controls.GAIN, "GAIN"), (controls.BRIGHTNESS, "BRIGHTNESS"),
                         (controls.BRIGHTNESS_AUTO, "AUTOBRIGHTNESS"), (controls.HUE, "HUE"), (controls.HUE_AUTO, "HUE_AUTO"), (controls.TORCH, "FLASH_TORCH_INTENSITY"), (controls.LAMP1, "ILLUMINATORS_1"), (controls.LAMP2, "ILLUMINATORS_2")):
        assert ours == ABI[f"V4L2_CID_{theirs}"], theirs


class Kernel:
    """Answers ioctls the way the header lays them out: every field is found by the offset the C compiler gave, not by
    v4l2.py. The camera's memory is a file, so mapping it is real."""

    def __init__(self, tmp_path, frames=()):
        self.path = tmp_path / "video0"
        self.size = 4096 * 16
        self.path.write_bytes(bytes(self.size * 4))
        self.frames, self.queued, self.streaming = list(frames), [], False
        self.log, self.set_errno = [], {}
        self.values = {0x9A0902: 250, 0x9A0901: 3}
        self.count = 0

    def put(self, buf, field, value, kind="I"):
        struct.pack_into(kind, buf, ABI[field], value)

    def read(self, buf, field, kind="I"):
        return struct.unpack_from(kind, buf, ABI[field])[0]

    def __call__(self, fd, number, buf, mutate):
        name = next(k[7:] for k, v in ABI.items() if k.startswith("VIDIOC_") and v == number)
        self.log.append(name)
        assert len(buf) == (number >> 16 & 0x3FFF)
        if name in self.set_errno:
            raise OSError(self.set_errno[name], "made to fail")
        getattr(self, name)(buf)
        return 0

    def QUERYCAP(self, b):
        struct.pack_into("16s32s32s", b, 0, b"uvcvideo", b"USB Microscope: USB Microscope", b"usb-0000:01:00.0-1.2")
        self.put(b, "v4l2_capability.capabilities", 0x84A00001)
        self.put(b, "v4l2_capability.device_caps", 0x04200001)

    def ENUM_FMT(self, b):
        n = struct.unpack_from("I", b)[0]
        if n > 1:
            raise OSError(errno.EINVAL, "")
        self.put(b, "v4l2_fmtdesc.pixelformat", ABI["V4L2_PIX_FMT_MJPEG"] if n == 0 else ABI["V4L2_PIX_FMT_YUYV"])

    def ENUM_FRAMESIZES(self, b):
        n = struct.unpack_from("I", b)[0]
        if n > 1:
            raise OSError(errno.EINVAL, "")
        self.put(b, "v4l2_frmsizeenum.type", 1)
        self.put(b, "v4l2_frmsizeenum.discrete.width", (1280, 640)[n])
        self.put(b, "v4l2_frmsizeenum.discrete.height", (720, 480)[n])

    def ENUM_FRAMEINTERVALS(self, b):
        n, w = struct.unpack_from("I", b)[0], self.read(b, "v4l2_frmivalenum.width")
        if n > (1 if w == 1280 else 0):
            raise OSError(errno.EINVAL, "")
        self.put(b, "v4l2_frmivalenum.type", 1)
        self.put(b, "v4l2_frmivalenum.discrete.numerator", 333333)
        self.put(b, "v4l2_frmivalenum.discrete.denominator", (10000000, 5000000)[n])

    def QUERYCTRL(self, b):
        after = struct.unpack_from("I", b)[0] & 0x7FFFFFFF
        table = [(0x980900, 1, b"Brightness", -64, 64, 1, 0, 0), (0x980918, 3, b"Power Line Frequency", 0, 2, 1, 1, 0), (0x98F000, 6, b"A class", 0, 0, 0, 0, 0), (0x9A0901, 3, b"Auto Exposure", 0, 3, 1, 3, 0),
                 (0x9A0902, 1, b"Exposure Time, Absolute", 3, 2047, 1, 250, 0x10), (0x9A0999, 1, b"Read only", 0, 1, 1, 0, 0x4)]
        for ident, kind, name, low, high, step, default, flags in table:
            if ident > after:
                struct.pack_into("II32siiiiI", b, 0, ident, kind, name, low, high, step, default, flags)
                return
        raise OSError(errno.EINVAL, "")

    def QUERYMENU(self, b):
        ident, n = struct.unpack_from("II", b)
        words = {0x980918: {0: b"Disabled", 1: b"50 Hz", 2: b"60 Hz"}, 0x9A0901: {1: b"Manual Mode", 3: b"Aperture Priority Mode"}}[ident]
        if n not in words:
            raise OSError(errno.EINVAL, "")
        struct.pack_into("32s", b, ABI["v4l2_querymenu.name"], words[n])

    def G_CTRL(self, b):
        self.put(b, "v4l2_control.value", self.values.get(self.read(b, "v4l2_control.id"), 0), "i")

    def S_CTRL(self, b):
        self.values[self.read(b, "v4l2_control.id")] = self.read(b, "v4l2_control.value", "i")

    def S_FMT(self, b):
        self.asked = (self.read(b, "v4l2_format.fmt.pix.width"), self.read(b, "v4l2_format.fmt.pix.height"), self.read(b, "v4l2_format.fmt.pix.pixelformat"))
        self.put(b, "v4l2_format.fmt.pix.height", 720)          # the driver has its own idea
        self.put(b, "v4l2_format.fmt.pix.bytesperline", 2560)

    def S_PARM(self, b):
        self.rate = self.read(b, "v4l2_streamparm.parm.capture.timeperframe.denominator") / self.read(b, "v4l2_streamparm.parm.capture.timeperframe.numerator")
        self.put(b, "v4l2_streamparm.parm.capture.timeperframe.numerator", 1)
        self.put(b, "v4l2_streamparm.parm.capture.timeperframe.denominator", 25)

    def REQBUFS(self, b):
        assert self.read(b, "v4l2_requestbuffers.memory") == ABI["V4L2_MEMORY_MMAP"]
        self.put(b, "v4l2_requestbuffers.count", 3)

    def QUERYBUF(self, b):
        n = self.read(b, "v4l2_buffer.index")
        self.put(b, "v4l2_buffer.m.offset", n * self.size)
        self.put(b, "v4l2_buffer.length", self.size)

    def QBUF(self, b):
        self.queued.append(self.read(b, "v4l2_buffer.index"))

    def DQBUF(self, b):
        if not self.frames:
            raise BlockingIOError(errno.EAGAIN, "")
        data, flags = self.frames.pop(0)
        n = self.queued.pop(0)
        with open(self.path, "r+b") as f:
            f.seek(n * self.size)
            f.write(data)
        self.put(b, "v4l2_buffer.index", n)
        self.put(b, "v4l2_buffer.bytesused", len(data))
        self.put(b, "v4l2_buffer.flags", flags)

    def STREAMON(self, b):
        self.streaming = True

    def STREAMOFF(self, b):
        self.streaming = False


def test_what_a_camera_says_of_itself(tmp_path):
    k = Kernel(tmp_path)
    d = v4l2.Device(str(k.path), ioctl=k)
    assert d.about() == {"driver": "uvcvideo", "card": "USB Microscope: USB Microscope", "bus": "usb-0000:01:00.0-1.2", "caps": 0x04200001}
    modes = d.formats()
    assert modes[0] == {"format": "MJPG", "w": 1280, "h": 720, "rates": [30.0, 15.0]} and modes[1]["rates"] == [30.0]
    assert [m["format"] for m in modes] == ["MJPG", "MJPG", "YUYV", "YUYV"]
    c = {x["id"]: x for x in d.controls()}
    assert set(c) == {0x980900, 0x980918, 0x9A0901, 0x9A0902}                       # no class heading, nothing that cannot be set
    assert c[0x9A0901]["options"] == [{"value": 1, "label": "Manual Mode"}, {"value": 3, "label": "Aperture Priority Mode"}]
    assert c[0x9A0902]["held"] and c[0x9A0902]["value"] == 250 and c[0x980900]["min"] == -64
    d.set(0x980900, -12)
    assert k.values[0x980900] == -12 and d.get(0x980900) == -12
    d.close()


def test_the_newest_whole_frame_is_given_and_every_buffer_goes_back(tmp_path):
    k = Kernel(tmp_path, [(b"old", 0), (b"older than it was", 0), (b"newest", 0)])
    d = v4l2.Device(str(k.path), ioctl=k)
    got = d.start("MJPG", 1280, 700, 30)
    assert k.asked == (1280, 700, ABI["V4L2_PIX_FMT_MJPEG"]) and k.rate == 30 and k.streaming
    assert got == {"format": "MJPG", "w": 1280, "h": 720, "fps": 25.0, "line": 2560}       # what the driver made of it
    assert d.frame(0.5) == b"newest"
    assert sorted(k.queued) == [0, 1, 2]
    k.frames = [(b"torn", ABI["V4L2_BUF_FLAG_ERROR"])]
    assert d.frame(0.05) is None and sorted(k.queued) == [0, 1, 2]                       # a broken frame is no frame
    k.set_errno["DQBUF"] = errno.ENODEV
    with pytest.raises(OSError) as e:
        d.frame(0.5)
    assert e.value.errno == errno.ENODEV
    fd = d.fd
    d.close()
    d.close()
    assert not k.streaming and d.maps == []
    with pytest.raises(OSError):
        os.fstat(fd)


def test_a_camera_with_one_rate_still_starts(tmp_path):
    k = Kernel(tmp_path)
    k.set_errno["S_PARM"] = errno.ENOTTY
    d = v4l2.Device(str(k.path), ioctl=k)
    assert d.start("YUYV", 640, 480, 30)["fps"] == 30
    d.close()


def test_who_has_the_camera_can_be_seen_and_is_left_alone(tmp_path):
    k = Kernel(tmp_path)
    first, second = v4l2.Device(str(k.path), ioctl=k), v4l2.Device(str(k.path), ioctl=k)
    first.start("MJPG", 1280, 720, 30)
    assert second.about()["driver"] == "uvcvideo"                 # asking what it is takes nothing from anybody
    k.log.clear()
    with pytest.raises(OSError) as e:
        second.start("MJPG", 640, 480, 30)
    assert e.value.errno == errno.EBUSY and k.log == []            # its picture size was not touched
    first.close()
    second.start("MJPG", 640, 480, 30)
    second.close()
