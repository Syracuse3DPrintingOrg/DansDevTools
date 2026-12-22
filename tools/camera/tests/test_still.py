"""The picture other tools on this device may take: from the second camera, never from the thermal one's own screen."""

from fastapi.testclient import TestClient

from inspection_camera import demo
from inspection_camera.app import create_app

HERE = {"base_url": "http://127.0.0.1:8890", "client": ("127.0.0.1", 5000)}


def as_flir(cam):
    cam.about.update(model="09cb-100b-1", title="FLIR Camera")


def test_a_still_and_who_may_have_it(station, tmp_path, cams):
    app = create_app(tmp_path / "access", station=station)
    with TestClient(app, **HERE) as c:
        r = c.get("/api/still.jpg")
        assert r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff" and "no-store" in r.headers["cache-control"]
        assert station.hub.viewers == 0
        assert TestClient(app, base_url="http://192.0.2.10:8890", client=("192.0.2.77", 5000)).get("/api/still.jpg").status_code == 403


def test_the_thermal_cameras_own_webcam_is_left_alone(station, tmp_path, cams):
    as_flir(cams[0])
    with TestClient(create_app(tmp_path / "access", station=station), **HERE) as c:
        assert c.get("/api/still.jpg").status_code == 200
        assert cams[0].opened == 0 and cams[1].opened == 1               # and no page opens it by itself either
        assert station.hub.pick()["title"] == "Demo Webcam"


def test_without_a_second_camera_it_says_so(station, tmp_path, cams):
    as_flir(cams[0])
    cams[1].plugged = False
    with TestClient(create_app(tmp_path / "access", station=station), **HERE) as c:
        r = c.get("/api/still.jpg")
        assert r.status_code == 409 and "second camera" in r.json()["detail"] and cams[0].opened == 0
        station.hub.choose(cams[0].about["id"])
        station.hub.join()
        try:
            assert station.hub.next_frame(0, 3)                          # somebody looks at it on purpose
            assert "showing the thermal" in c.get("/api/still.jpg").json()["detail"]
        finally:
            station.hub.leave()
