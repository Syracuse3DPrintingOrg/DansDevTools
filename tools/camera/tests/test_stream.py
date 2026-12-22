"""One capture for everybody, on only while somebody looks, and back by itself when the plug comes back."""

import errno
import io

import pytest
from conftest import wait_for
from PIL import Image

from inspection_camera import controls as K
from inspection_camera import demo, picture
from inspection_camera.controls import ControlError
from inspection_camera.stream import NoCamera, best_mode, fault, modes


@pytest.fixture
def hub(station):
    return station.hub


def look(hub):
    hub.join()
    return wait_for(lambda: hub.state == "on" and hub.frame)


def test_it_is_on_only_while_somebody_looks(hub, cams):
    assert hub.cameras() and cams[0].opened == 0 and hub.state == "off"
    f = look(hub)
    assert cams[0].opened == 1 and (f.w, f.h) == (1280, 720) and hub.mode["format"] == "MJPG"
    hub.join()
    hub.leave()
    first = hub.frame.seq
    assert hub.next_frame(first, 2).seq > first                  # one of two went: the picture goes on
    assert cams[0].opened == 1                                    # and one capture was enough for both
    hub.leave()
    wait_for(lambda: cams[0].opened == 0 and hub.state == "off")
    look(hub)                                                     # and it comes on again
    hub.leave()


def test_what_a_browser_gets_is_a_whole_jpeg(hub, cams):
    raw = cams[0].frame("MJPG", 1280, 720, 0)
    assert b"\xff\xc4" not in raw[:2000]                          # the camera leaves the Huffman tables out
    f = look(hub)
    assert f.jpeg.count(picture.HUFFMAN) == 1
    im = Image.open(io.BytesIO(f.jpeg))
    im.load()
    assert im.size == (1280, 720)


def test_a_raw_camera_costs_nothing_until_a_page_is_ready(hub, cams, monkeypatch):
    made = []
    real = picture.encode
    monkeypatch.setattr(picture, "encode", lambda *a: made.append(1) or real(*a))
    hub.choose("demo-webcam")
    look(hub)
    assert hub.mode["format"] == "YUYV" and (hub.mode["w"], hub.mode["fps"]) == (640, 30.0)
    n = len(made)
    hub.next_frame(hub.seq, 0)
    import time
    time.sleep(0.5)
    idle = len(made) - n
    seq, got = hub.seq, 0
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        f = hub.next_frame(seq, 1)
        seq, got = f.seq, got + 1
    assert idle <= 2 and got > 8
    hub.leave()


def test_unplugged_in_the_middle_and_back_again(hub, cams):
    look(hub)
    cams[0].plugged = False
    why = wait_for(lambda: hub.state == "waiting" and hub.why)
    assert why["code"] == "gone" and why["title"] == "Demo Microscope was unplugged"
    import time
    time.sleep(1.0)
    assert hub.state == "waiting" and cams[1].opened == 0         # the other camera is not put in its place unasked
    cams[0].plugged = True
    wait_for(lambda: hub.state == "on")
    cams[0].plugged = False
    wait_for(lambda: hub.state == "waiting")
    hub.choose("demo-webcam")                                      # but it can be chosen
    wait_for(lambda: hub.state == "on" and hub.camera["id"] == "demo-webcam")
    hub.leave()


@pytest.mark.parametrize("code, says", [(errno.EBUSY, "In use by Bus Monitor"), (errno.ENOSPC, "Not enough USB bandwidth"), (errno.EACCES, "not allowed"), (errno.EIO, "stopped")])
def test_what_goes_wrong_is_said_in_words(hub, cams, code, says):
    hub.holder = lambda path: "Bus Monitor"
    if code == errno.EBUSY:
        cams[0].held_by = "x"
    else:
        cams[0].wrong = code
    hub.join()
    why = wait_for(lambda: hub.state == "waiting" and hub.why)
    assert says in why["title"] and "rrno" not in why["title"] + why["text"] and why["text"]
    if code == errno.ENOSPC:
        assert hub.view()["offers"]                               # a smaller picture can still be chosen
        cams[0].wrong = 0
        hub.set_mode({"w": 640, "h": 480, "fps": 15.0})
    cams[0].held_by, cams[0].wrong = "", 0
    wait_for(lambda: hub.state == "on")
    hub.leave()


def test_silence_and_nonsense_from_a_camera(hub, cams, monkeypatch):
    from inspection_camera import stream
    monkeypatch.setattr(stream, "QUIET", 0.3)
    monkeypatch.setattr(cams[0], "frame", lambda *a: b"not a picture")
    hub.join()
    assert wait_for(lambda: hub.state == "waiting" and hub.why)["code"] == "silent"
    hub.leave()
    cams[0].formats = [{"format": "H264", "w": 1280, "h": 720, "rates": [30.0]}]
    hub.join()
    assert wait_for(lambda: hub.why and hub.why["code"] == "format")
    hub.leave()


def test_modes():
    many = [{"format": "YUYV", "w": 1280, "h": 720, "rates": [10.0]}, {"format": "MJPG", "w": 1280, "h": 720, "rates": [30.0, 15.0]}, {"format": "MJPG", "w": 2592, "h": 1944, "rates": [5.0]},
            {"format": "YUYV", "w": 320, "h": 240, "rates": [30.0]}, {"format": "H264", "w": 1920, "h": 1080, "rates": [30.0]}]
    assert best_mode(many) == {"format": "MJPG", "w": 1280, "h": 720, "fps": 30.0}
    assert best_mode(many, {"format": "MJPG", "w": 2592, "h": 1944, "fps": 5.0})["w"] == 2592
    assert best_mode(many, {"format": "MJPG", "w": 999, "h": 1, "fps": 5.0})["w"] == 1280
    assert best_mode([many[0], many[3]])["w"] == 320              # sent raw, ten a second is too slow to focus by
    assert best_mode([many[4]]) is None
    assert [(m["format"], m["w"]) for m in modes(many)] == [("MJPG", 2592), ("MJPG", 1280), ("YUYV", 320)]


def test_the_size_is_remembered_for_the_model(hub, station, cams):
    look(hub)
    with pytest.raises(NoCamera):
        hub.set_mode({"w": 1280, "h": 720, "fps": 29.0})
    hub.set_mode({"w": 640, "h": 480, "fps": 15.0})
    wait_for(lambda: hub.state == "on" and hub.mode["w"] == 640)
    hub.leave()
    wait_for(lambda: hub.state == "off")
    look(hub)
    assert hub.mode["w"] == 640 and hub.mode["fps"] == 15.0
    hub.leave()


def test_moving_a_slider_takes_it_from_the_automatic(hub, cams):
    with pytest.raises(NoCamera):
        hub.controls()                                            # off: there is nobody to ask
    look(hub)
    c = {x["id"]: x for x in hub.controls()}
    assert c[K.EXPOSURE]["held"] and c[K.EXPOSURE]["name"] == "Exposure Time" and c[K.EXPOSURE]["group"] == "Exposure"
    c = {x["id"]: x for x in hub.control(K.EXPOSURE, 400)}
    assert c[K.EXPOSURE]["value"] == 400 and not c[K.EXPOSURE]["held"] and c[K.EXPOSURE_AUTO]["value"] == 1
    hub.control(K.WB, 3333)
    assert cams[0].value(K.WB) == 3330 and cams[0].value(K.WB_AUTO) == 0       # in the camera's own steps
    hub.control(K.FOCUS, 9999)
    assert cams[0].value(K.FOCUS) == 250
    for bad in ("x", None, float("nan")):
        with pytest.raises(ControlError):
            hub.control(K.FOCUS, bad)
    with pytest.raises(ControlError):
        hub.control(12345, 1)
    with pytest.raises(ControlError):
        hub.control(K.EXPOSURE_AUTO, 2)                           # not in this camera's menu


def test_settings_come_back_with_the_plug_and_go_with_reset(hub, cams):
    look(hub)
    hub.control(K.EXPOSURE, 400)
    hub.control(K.ZOOM, 200)
    assert hub.view()["zoom"] == 200                              # the page watches it: a scale depends on it
    hub.leave()
    wait_for(lambda: hub.state == "off")
    for c in cams[0].controls:                                    # unplugged, it forgets
        c["value"] = c["default"]
    look(hub)
    assert cams[0].value(K.EXPOSURE) == 400 and cams[0].value(K.ZOOM) == 200 and cams[0].value(K.EXPOSURE_AUTO) == 1
    hub.reset_controls()
    assert all(c["value"] == c["default"] for c in cams[0].controls) and hub.view()["zoom"] == 100
    hub.leave()
    wait_for(lambda: hub.state == "off")
    look(hub)
    assert cams[0].value(K.EXPOSURE) == 250
    hub.leave()


def test_unplugged_while_a_slider_moves(hub, cams):
    look(hub)
    cams[0].plugged = False
    with pytest.raises(NoCamera) as e:
        for _ in range(100):
            hub.control(K.FOCUS, 10)
    assert "unplugged" in str(e.value) or "off" in str(e.value)
    hub.leave()


def test_every_fault_is_a_sentence_with_what_to_do():
    for code in (errno.EBUSY, errno.ENODEV, errno.EACCES, errno.ENOSPC, errno.ETIMEDOUT, errno.ENOTSUP, errno.EIO, None):
        f = fault(OSError(code, "raw"), {"title": "Cam"})
        assert f["title"] and f["text"].endswith(".") and "raw" not in f["title"] + f["text"]


def test_the_fakes_focus_blurs(cams):
    sharp = cams[0].picture(640, 480)
    next(c for c in cams[0].controls if c["id"] == K.FOCUS)["value"] = 200
    soft = cams[0].picture(640, 480)
    assert sharp.tobytes() != soft.tobytes() and demo.BEST_FOCUS == 118


def test_a_camera_that_cannot_be_shown_is_not_the_first_choice(hub, cams):
    cams[0].about["why"] = "It is a thermal camera."
    look(hub)
    assert hub.camera["id"] == "demo-webcam"
    hub.choose("demo-microscope")
    why = wait_for(lambda: hub.state == "waiting" and hub.why)
    assert why["text"] == "It is a thermal camera." and "Microscope" in why["title"]
    hub.leave()
