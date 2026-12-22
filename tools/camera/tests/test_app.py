"""The page's API: what it keeps, what it refuses, recordings, inspections and reports."""

import io
import json
import re
import struct
import time
import zlib

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image

from benchkit import report
from inspection_camera import clips, demo, picture
from inspection_camera.app import FRAME, create_app
from inspection_camera.shelf import Shelf


@pytest.fixture
def client(station, tmp_path):
    with TestClient(create_app(tmp_path / "access", station=station), base_url="http://127.0.0.1:8890", client=("127.0.0.1", 5000)) as c:
        c.station = station
        yield c


def jpeg(w=640, h=360, colour=(20, 90, 60)):
    out = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(out, "JPEG")
    return out.getvalue()


def keep(client, **about):
    doc = client.post("/api/pictures", content=jpeg()).json()
    return client.post(f"/api/pictures/{doc['id']}", json=about).json() if about else doc


MARK = {"kind": "distance", "name": "J1", "says": "17.78 mm \u00b10.06", "pts": [[10, 10, 1], [300.123, 12, 2]]}


def test_the_page(client):
    for path in ("/", "/panel", "/panel?demo=1"):
        r = client.get(path)
        assert r.status_code == 200 and "Inspection Camera" in r.text and "__V__" not in r.text
    assert client.get("/healthz").json()["ok"] is True
    assert client.get("/static/touch/touch.js").status_code == 200 and client.get("/static/diff.js").status_code == 200


def live(ws, want=1):
    frames, says = [], []
    while len(frames) < want:
        m = ws.receive()
        if m.get("bytes"):
            frames.append(m["bytes"])
            ws.send_text('{"ready": 1}')
        else:
            says.append(json.loads(m["text"]))
    return frames, says


def test_live_frames_come_as_fast_as_they_are_asked_for(client, cams):
    with client.websocket_connect("ws://127.0.0.1:8890/api/live") as ws:
        assert json.loads(ws.receive_text())["state"] == "off" and cams[0].opened == 0
        ws.send_text("nonsense")
        ws.send_text("[1]")
        ws.send_text('{"watch": true}')
        frames, says = live(ws, 6)
        assert says[-1]["state"] == "on" and says[-1]["camera"]["title"] == "Demo Microscope"
        magic, _, w, h, _ = FRAME.unpack(frames[0][:16])
        assert (magic, w, h, frames[0][16:18]) == (b"CAMF", 1280, 720, b"\xff\xd8")
        seqs = [FRAME.unpack(f[:16])[1] for f in frames]
        assert seqs == sorted(set(seqs))
        assert client.get("/api/state").json()["live"]["viewers"] == 1 and client.get("/api/summary").json()["text"] == "Camera on: Demo Microscope"
        for _ in range(3):                                         # what was on its way, and then silence: it was not asked for more
            ws.receive()
        ws.send_text('{"watch": false}')
        wait_for(lambda: cams[0].opened == 0)
        ws.send_text('{"watch": true}')
        live(ws, 1)
    wait_for(lambda: cams[0].opened == 0)                          # the page was closed
    assert client.station.hub.viewers == 0 and client.station.hub.wants == 0


def test_another_sites_page_can_do_nothing(client, cams):
    evil = {"origin": "https://evil.example"}
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("ws://127.0.0.1:8890/api/live", headers=evil) as ws:
        ws.receive_text()
    for path in ("/api/pictures", "/api/camera", "/api/record", "/api/read/codes", "/demo/api/record", "/api/pictures/delete"):
        assert client.post(path, headers=evil, json={}).status_code == 403
    assert cams[0].opened == 0
    with client.websocket_connect("ws://127.0.0.1:8890/api/live", headers={"origin": "http://127.0.0.1:8890"}) as ws:
        assert ws.receive_text()


def test_the_camera_and_its_controls(client):
    assert client.get("/api/controls").status_code == 409
    assert client.post("/api/camera", json={"id": "nope"}).status_code == 409
    with client.websocket_connect("ws://127.0.0.1:8890/api/live") as ws:
        ws.send_text('{"watch": true}')
        live(ws)
        c = client.get("/api/controls").json()["controls"]
        assert c[0]["name"] == "Light" and all(x["group"] for x in c)
        r = client.post("/api/controls", json={"id": c[0]["id"], "value": 3})
        assert r.json()["controls"][0]["value"] == 3
        for bad in ({"id": True, "value": 1}, {"id": "x"}, {}, {"id": c[0]["id"], "value": "x"}, {"id": 1, "value": 1}):
            assert client.post("/api/controls", json=bad).status_code == 400
        assert client.post("/api/camera", json={"w": 1, "h": 1, "fps": 1}).status_code == 409
        assert client.post("/api/controls", json={"reset": True}).json()["controls"][0]["value"] == 8


def test_a_picture_with_its_measurements(client):
    doc = client.post("/api/pictures", content=jpeg()).json()
    assert doc["name"] == "Picture 1" and (doc["w"], doc["h"]) == (640, 360)
    body = {"name": "Board <b>", "notes": "line 1\nline 2\x00", "tags": ["rev B", "Rev b", " "], "camera": "Cam", "scale": {"name": "1x", "ppmm": 40, "rel": 0.002, "more": 1}, "marks": [MARK]}
    doc = client.post(f"/api/pictures/{doc['id']}", json=body).json()
    assert doc["tags"] == ["rev B"] and doc["notes"] == "line 1\nline 2" and doc["scale"] == {"name": "1x", "ppmm": 40.0, "rel": 0.002}
    assert doc["marks"][0]["pts"] == [[10.0, 10.0, 1.0], [300.12, 12.0, 2.0]] and doc["camera"] == "Cam"
    assert client.get(f"/api/pictures/{doc['id']}/drawn.jpg").status_code == 404
    drawn = client.post(f"/api/pictures/{doc['id']}/drawn", content=jpeg(colour=(200, 0, 0))).json()
    assert drawn["drawn"]
    r = client.get(f"/api/pictures/{doc['id']}/drawn.jpg")
    assert r.headers["content-type"] == "image/jpeg" and r.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/api/pictures/{doc['id']}/picture.jpg").content == jpeg()          # the original is as it was
    assert client.post(f"/api/pictures/{doc['id']}", json={"marks": []}).json()["drawn"] is False
    assert client.get(f"/api/pictures/{doc['id']}/drawn.jpg").status_code == 404
    assert client.post("/api/pictures/delete", json={"pictures": [doc["id"]]}).json() == {"deleted": 1}
    assert client.get("/api/pictures").json()["pictures"] == [] and not list((client.station.folder / "pictures").iterdir())
    assert keep(client)["name"] == "Picture 2"                     # a number is not used twice


def test_what_is_refused_at_the_door(client):
    assert client.post("/api/pictures", content=b"<svg onload=alert(1)>").status_code == 400
    assert client.post("/api/pictures", content=b"\xff\xd8\xff" + b"\0" * (picture.MOST_BYTES + 1)).status_code == 413
    doc = keep(client)
    many = {"kind": "distance", "pts": [[0, 0], [1, 1]]}
    for bad in ({"marks": [{**MARK, "kind": "evil"}]}, {"marks": [{**MARK, "pts": [[1, 2]]}]}, {"marks": [{**MARK, "pts": [[1, 2], ["a", 2]]}]}, {"marks": [{**MARK, "pts": [[1, 2], [1e9, 2]]}]}, {"marks": [many] * 61},
                {"marks": "x"}, {"scale": {"ppmm": 0}}, {"scale": 5}, {"tags": "x"}, {"name": 5}, {"marks": [{**MARK, "pts": [[1, 2], [True, 2]]}]}):
        r = client.post(f"/api/pictures/{doc['id']}", json=bad)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), bad
    for path in ("../../etc/passwd", "zz", "A" * 12, "0" * 12):
        assert client.get(f"/api/pictures/{path}").status_code in (400, 404)
        assert client.get(f"/api/pictures/{path}/picture.jpg").status_code in (400, 404)
    assert client.post("/api/pictures/delete", json={"pictures": ["../x"]}).status_code == 400
    assert client.get("/api/qr.svg", params={"text": "x" * 601}).status_code == 400
    assert client.get("/api/qr.svg", params={"text": "<script>"}).headers["content-type"].startswith("image/svg")


def test_a_full_card_is_said_in_words(client, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda p: type("U", (), {"free": 1000})())
    r = client.post("/api/pictures", content=jpeg())
    assert r.status_code == 400 and "nearly full" in r.json()["detail"]
    assert "nearly full" in client.post("/api/record", json={"kind": "clip"}).json()["detail"]


def test_reading_from_a_sent_a_kept_and_a_live_picture(client, cams, reads):
    out = io.BytesIO()
    demo.board(1280, 720).save(out, "JPEG", quality=90)
    sent = client.post("/api/read/codes", content=out.getvalue()).json()
    assert {c["format"] for c in sent["codes"]} == {"QR Code", "Data Matrix"}
    doc = client.post("/api/pictures", content=out.getvalue()).json()
    assert client.post(f"/api/read/codes?picture={doc['id']}").json()["codes"] == sent["codes"]
    assert client.post("/api/read/codes").status_code == 409       # nobody looks: the camera is not turned on for this
    assert cams[0].opened == 0
    with client.websocket_connect("ws://127.0.0.1:8890/api/live") as ws:
        ws.send_text('{"watch": true}')
        live(ws)
        assert len(client.post("/api/read/codes").json()["codes"]) == 2
    reads([[1, 91, "103"]])
    r = client.post("/api/read/text?x=10&y=10&w=400&h=200&turn=0", content=out.getvalue()).json()
    assert r["lines"] == [{"text": "103", "sure": 91, "marking": "103"}]
    assert client.post("/api/read/text?turn=45", content=out.getvalue()).status_code == 400
    assert client.post("/api/read/codes", content=b"junk").status_code == 400


def test_the_list_of_what_was_read(client):
    r = client.post("/api/reads", json={"what": "Reel Label", "from": "Digi-Key", "text": "x", "fields": [{"id": "mpn", "label": "Part Number", "value": "LM358"}, 5]}).json()
    assert r["fields"] == [{"id": "mpn", "label": "Part Number", "value": "LM358"}]
    assert client.post("/api/reads", json={"fields": "x"}).status_code == 400 and client.post("/api/reads", json={"fields": []}).status_code == 400
    assert client.get("/api/state").json()["counts"]["read"] == 1
    assert client.post("/api/reads/delete", json={"reads": [r["id"]]}).json() == {"deleted": 1}


def test_scales(client):
    body = {"name": "Ring at 40x", "model": "m", "camera": "Cam", "w": 1280, "h": 720, "zoom": None, "px": 711.2, "mm": 17.78, "rel": 0.003, "how": "Pin header"}
    s = client.post("/api/scales", json=body).json()
    assert s["ppmm"] == pytest.approx(40) and client.get("/api/scales").json()["scales"][0]["id"] == s["id"]
    for bad in ({"mm": 0}, {"px": 1}, {"px": "x"}, {"w": None}, {"rel": 2}, {"mm": float("1e9")}):
        assert client.post("/api/scales", json={**body, **bad}).status_code == 400
    client.post("/api/scales/delete", json={"scales": [s["id"]]})
    assert client.get("/api/scales").json()["scales"] == []


# Recordings ---------------------------------------------------------------------------


def test_a_clip(client):
    assert client.post("/api/record", json={"kind": "film"}).status_code == 400
    r = client.post("/api/record", json={"kind": "clip"}).json()
    assert r["name"] == "Clip 1"
    assert client.post("/api/record", json={"kind": "clip"}).status_code == 400          # one at a time
    wait_for(lambda: (client.get("/api/state").json()["recording"] or {}).get("taken", 0) >= 8)
    note = client.post("/api/record/stop").json()["note"]
    assert note["title"] == "Clip Saved"
    (clip,) = client.get("/api/pictures").json()["clips"]
    assert clip["count"] >= 8 and 0 < clip["fps"] <= 16 and client.get("/api/state").json()["recording"] is None
    f = client.get(f"/api/clips/{clip['id']}/frame/{clip['count'] - 1}.jpg")
    assert Image.open(io.BytesIO(f.content)).size == (1280, 720)
    assert client.get(f"/api/clips/{clip['id']}/frame/{clip['count']}.jpg").status_code == 400
    avi = client.get(f"/api/clips/{clip['id']}/clip.avi")
    assert "attachment" in avi.headers["content-disposition"] and len(avi.content) == clip["bytes"]
    data = avi.content
    assert data[:4] == b"RIFF" and struct.unpack_from("<I", data, 4)[0] == len(data) - 8 and data[clips.HEAD - 4:clips.HEAD] == b"movi"
    at = data.index(b"idx1", clips.HEAD)
    assert struct.unpack_from("<I", data, at + 4)[0] == 16 * clip["count"] == len(data) - at - 8
    name, _, where, size = struct.unpack_from("<4sIII", data, at + 8 + 16 * 3)
    assert name == b"00dc" and data[clips.HEAD - 4 + where + 8:][:2] == b"\xff\xd8" and data[clips.HEAD - 4 + where:][:4] == b"00dc" and size > 1000
    assert client.post(f"/api/clips/{clip['id']}", json={"name": "New name"}).json()["name"] == "New name"
    client.post("/api/pictures/delete", json={"clips": [clip["id"]]})
    assert not list((client.station.folder / "clips").iterdir())


def test_a_time_lapse_goes_on_with_nobody_looking(client, cams):
    r = client.post("/api/record", json={"kind": "lapse", "every": 1, "count": 2, "name": "Paste"}).json()
    assert r["of"] == 2
    text = wait_for(lambda: (s := client.get("/api/summary").json())["text"].startswith("Time lapse: 1") and s)["text"]
    assert text == "Time lapse: 1 of 2 pictures"
    done = wait_for(lambda: client.get("/api/summary").json()["alerts"])
    assert done[0]["title"] == "Time Lapse Saved" and "Paste: 2 pictures" in done[0]["text"]
    wait_for(lambda: cams[0].opened == 0)
    for bad in ({"every": 0}, {"every": "x"}, {"every": 5, "count": 1e9}, {"every": 5, "count": -1}):
        assert client.post("/api/record", json={"kind": "lapse", **bad}).status_code == 400


def test_the_camera_rests_between_pictures_far_apart(station, cams):
    rec = clips.Recording(station.hub, station.shelf, "lapse", "Slow", 30, 0, settle=0.2)
    rec.start()
    wait_for(lambda: rec.taken == 1)
    wait_for(lambda: cams[0].opened == 0)
    assert rec.is_alive() and 25 < rec.view()["next"] - time.time() < 31
    rec.stop()
    rec.join(3)
    assert rec.doc["count"] == 1 and station.hub.viewers == 0


def test_unplugged_during_a_clip_keeps_what_there_is(client, cams):
    client.post("/api/record", json={"kind": "clip"})
    wait_for(lambda: (client.get("/api/state").json()["recording"] or {}).get("taken", 0) >= 3)
    cams[0].plugged = False
    note = wait_for(lambda: client.get("/api/state").json()["notes"])[0]
    assert note["title"] == "Clip Saved" and "stopped" in note["text"]
    assert client.post("/api/camera", json={"id": "demo-microscope"}).status_code == 409


def test_nothing_plugged_in(client, cams):
    for c in cams:
        c.plugged = False
    r = client.post("/api/record", json={"kind": "clip"})
    assert r.status_code == 409 and "Plug a camera in" in r.json()["detail"]
    with client.websocket_connect("ws://127.0.0.1:8890/api/live") as ws:
        ws.send_text('{"watch": true}')
        said = [json.loads(ws.receive_text()) for _ in range(2)][-1]
        assert said["state"] == "waiting" and said["why"]["title"] == "No camera plugged in"


def test_a_recording_that_a_power_cut_ended(tmp_path):
    shelf = Shelf(tmp_path)
    w = clips.Writer(tmp_path / "clips" / "lapse-1.part", 320, 180)
    pics = [demo_jpeg(n) for n in range(4)]
    for p in pics:
        assert w.add(p)
    w.file.close()                                                 # no index, no true header
    with open(w.path, "ab") as f:
        f.write(b"00dc" + struct.pack("<I", 9999) + b"\xff\xd8half a frame")
    (tmp_path / "clips" / "clip-2.part").write_bytes(b"")
    assert clips.recover(tmp_path / "clips", shelf) == 1
    (doc,) = shelf.all("clip")
    path = tmp_path / "clips" / f"{doc['id']}.avi"
    assert doc["count"] == 4 and [clips.one(path, n, clips.frames(path)) for n in range(4)] == pics
    assert sorted(p.suffix for p in (tmp_path / "clips").iterdir()) == [".avi"]
    shelf.close()


def demo_jpeg(n):
    out = io.BytesIO()
    Image.new("RGB", (320, 180), (n * 40, 90, 60)).save(out, "JPEG", quality=50 + n)
    return out.getvalue()


# Inspections and reports ------------------------------------------------------------------


def test_an_inspection_from_a_checklist_to_a_report(client):
    d = client.get("/api/walks").json()
    assert [t["name"] for t in d["templates"]] == ["Soldered Board", "Repair, Before and After", "Incoming Parts"] and d["walks"] == []
    t = client.post("/api/templates", json={"name": "Mine", "places": [{"name": "IC1", "look": "No bridges"}, {"name": "J1"}, {"name": "Underside"}]}).json()
    w = client.post("/api/walks", json={"template": t["id"], "name": "Motor board 12", "who": "Sam"}).json()
    assert w["verdict"]["word"] == "Not Finished"
    p = keep(client, name="x", marks=[MARK], scale={"name": "1x", "ppmm": 40, "rel": 0})
    q = keep(client)
    go = lambda **b: client.post(f"/api/walks/{w['id']}", json=b)  # noqa: E731
    go(place=0, picture=q["id"])
    assert go(place=0, picture=p["id"]).json()["places"][0]["picture"] == p["id"]
    assert client.get(f"/api/pictures/{q['id']}").status_code == 404                      # taken again: the first one is gone
    go(place=0, result="fail", note="Bridge between pins 3 and 4")
    go(place=1, result="pass")
    assert go(place=2, result="skip").json()["verdict"] == {"tone": "bad", "word": "Failed", "says": "1 of 3 failed: IC1"}
    for bad in ({"place": 3, "result": "pass"}, {"place": 0, "result": "maybe"}, {"place": 0, "picture": "0" * 12}, {"place": True, "result": "pass"}):
        assert go(**bad).status_code in (400, 404)
    assert client.post("/api/pictures/delete", json={"pictures": [p["id"]]}).status_code == 400      # it belongs to the record
    r = client.post("/api/report", json={"walk": w["id"], "format": "html"})
    assert r.headers["content-disposition"] == 'attachment; filename="Motor board 12.html"' and "sandbox" in r.headers["content-security-policy"]
    page = r.text
    assert "Failed" in page and "Bridge between pins 3 and 4" in page and "J1: 17.78 mm \u00b10.06" in page and "by Sam" in page and page.count("data:image/jpeg;base64,") == 1
    assert client.post("/api/report", json={"walk": w["id"]}).content[:5] == b"%PDF-"
    go(place=0, result="pass")
    assert client.get("/api/walks").json()["walks"][0]["verdict"]["word"] == "Passed"
    assert go(delete=True).json() == {"deleted": 1} and client.get("/api/pictures").json()["pictures"] == []


def test_checklists_are_checked_and_keep_their_good_pictures(client):
    for bad in ({"name": ""}, {"name": "x", "places": []}, {"name": "x", "places": [{"name": ""}]}, {"name": "x", "places": [{"name": "a"}] * 61}, {"name": "x", "places": "a"}, {"name": "x", "places": [5]}):
        assert client.post("/api/templates", json=bad).status_code == 400
    p = keep(client)
    t = client.post("/api/templates", json={"name": "With good", "places": [{"name": "IC1", "good": p["id"]}, {"name": "J1", "good": "../../x"}]}).json()
    assert [x["good"] for x in t["places"]] == [p["id"], ""]
    w = client.post("/api/walks", json={"template": t["id"]}).json()
    assert w["name"] == "Board 1" and w["places"][0]["good"] == p["id"]
    client.post(f"/api/walks/{w['id']}", json={"place": 0, "picture": p["id"]})
    client.post(f"/api/walks/{w['id']}", json={"delete": True})
    assert client.get(f"/api/pictures/{p['id']}").status_code == 200                       # still the checklist's good one
    t2 = client.post("/api/templates", json={"id": t["id"], "name": "Renamed", "places": [{"name": "IC1"}]}).json()
    assert t2["id"] == t["id"] and client.post("/api/walks", json={"template": "0" * 12}).status_code == 404


def parse(pdf: bytes) -> str:
    """Follow the PDF's own table to every object, as a reader does, and return the text it shows."""
    at = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", pdf)[1])
    assert pdf[at:at + 5] == b"xref\n"
    count = int(re.match(rb"xref\n0 (\d+)\n", pdf[at:])[1])
    rows = pdf[at:].split(b"\n")[2:2 + count]
    text = []
    for n, row in enumerate(rows):
        assert len(row) == 19
        if n:
            obj = pdf[int(row[:10]):]
            assert obj.startswith(b"%d 0 obj\n" % n)
            head, _, rest = obj.partition(b"stream\n")
            m = re.search(rb"/Length (\d+)", head)
            if m and b"endobj" not in head:
                body = rest[:int(m[1])]
                assert rest[int(m[1]):].startswith(b"\nendstream")
                if b"FlateDecode" in head:
                    text += [re.sub(rb"\\([\\()])", rb"\1", t).decode("cp1252") for t in re.findall(rb"\(((?:\\.|[^\\()])*)\) Tj", zlib.decompress(body))]
                else:
                    assert body[:2] == b"\xff\xd8" and picture.opened(body)
    return "\n".join(text)


def test_a_pdf_a_reader_can_follow(client):
    ids = [keep(client, name=f"Shot {n} (rev \\B) \u03a9 \u2713", notes="Long words " * 60, marks=[MARK], scale={"name": "1x", "ppmm": 40, "rel": 0})["id"] for n in range(5)]
    r = client.post("/api/report", json={"pictures": ids, "title": "Boards / week 51", "notes": "All of them.", "paper": "a4"})
    assert r.headers["content-disposition"] == 'attachment; filename="Boards - week 51.pdf"' and r.headers["content-type"] == "application/pdf"
    said = parse(r.content)
    assert "Shot 4 (rev \\B) ohm ?" in said and "J1: 17.78 mm \u00b10.06" in said and "1 of" in said
    assert r.content.count(b"/Subtype /Image") == 5 and b"595.28 841.89" in r.content
    for bad in ({"pictures": []}, {"pictures": ids * 9}, {"pictures": ["x"]}, {"pictures": ids, "format": "exe"}, {"pictures": ids, "paper": "a0"}, {}):
        assert client.post("/api/report", json=bad).status_code == 400


def test_lines_fit_the_page():
    for text in ("word " * 200, "A" * 500, "", "a\nb", "https://example.com/" + "x" * 300):
        lines = report.wrap(text, 10, 200)
        assert all(report.width(x, 10) <= 200 for x in lines) and "".join(lines).replace(" ", "") == text.replace(" ", "").replace("\n", "")
    out = report.page({"title": "<script>alert(1)</script>", "lines": ["<i>"], "notes": "\"><b>", "items": [{"name": "<u>", "lines": [], "notes": "&", "jpeg": None}]}).decode()
    assert "<script>" not in out and "<i>" not in out and "<b>" not in out and "<u>" not in out


def test_the_demo_has_its_own_bench(client, cams):
    s = client.get("/demo/api/state").json()
    assert s["demo"] and s["counts"]["picture"] == 1 and {c["title"] for c in s["cameras"]} == {"Demo Microscope", "Demo Webcam"}
    client.post("/demo/api/pictures", content=jpeg())
    assert client.get("/api/state").json()["counts"]["picture"] == 0 and cams[0].opened == 0


# Who may look -------------------------------------------------------------------------------------

def test_only_the_devices_own_screen_sees_the_camera_until_somebody_there_allows_others(station, tmp_path):
    from starlette.websockets import WebSocketDisconnect
    app = create_app(tmp_path / "s", station=station)
    here = TestClient(app, base_url="http://127.0.0.1:8890", client=("127.0.0.1", 5000))
    away = [TestClient(app, base_url="http://192.0.2.10:8890", client=("192.0.2.77", 5000)),            # another computer
            TestClient(app, base_url="http://127.0.0.1:8890", client=("127.0.0.1", 5000), headers={"x-forwarded-for": "192.0.2.77"}),   # through a proxy
            TestClient(app, base_url="http://evil.example", client=("127.0.0.1", 5000))]                 # a name pointed at loopback
    with here:
        assert here.get("/api/state").status_code == 200 and here.get("/api/access").json() == {"here": True, "others": False}
        kept = here.post("/api/pictures", content=jpeg()).json()["id"]
        for c in away:
            for path in ("/api/state", "/api/pictures", f"/api/pictures/{kept}", f"/api/pictures/{kept}/picture.jpg", "/api/controls", "/api/walks"):
                assert c.get(path).status_code == 403, path
            assert c.post("/api/access", json={"others": True}).status_code == 403
            with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/live") as ws:
                ws.receive_text()
            assert c.get("/healthz").status_code == 200 and c.get("/api/summary").status_code == 200
            assert "shut.js" in c.get("/panel").text and "shut.js" not in c.get("/panel?demo=1").text
        assert here.post("/api/access", json={"others": "yes"}).status_code == 400
        assert here.post("/api/access", json={"others": True}).json() == {"here": True, "others": True}
        assert away[0].get("/api/state").status_code == 200 and "shut.js" not in away[0].get("/panel").text
        here.post("/api/access", json={"others": False})
        assert away[0].get("/api/state").status_code == 403


def test_nothing_new_gets_past_the_door(station, tmp_path):
    """Every route under /api but the two named ones is behind it, those added later included."""
    app = create_app(tmp_path / "s", station=station)
    away = TestClient(app, base_url="http://192.0.2.10:8890", client=("192.0.2.77", 5000))
    paths = {p for p in app.openapi()["paths"] if p.startswith("/api/")} - {"/api/summary", "/api/access"}
    assert len(paths) > 15
    for path in paths:
        assert away.request("GET", path.replace("{ident}", "x").replace("{what}", "x").replace("{n}", "1")).status_code == 403, path
