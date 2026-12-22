"""Job folders: what goes into one, what it does when files go, and what comes out."""

import io
import json
import zipfile
import zlib

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_device import HERE, device  # noqa: F401

from launcher import jobs as jobs_module
from launcher.app import create_app
from launcher.files import Files
from launcher.jobs import JobError, Jobs, shrunk, table


def png(w=400, h=300, mode="RGB", colour=(200, 40, 40)):
    out = io.BytesIO()
    Image.new(mode, (w, h), colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def own(device):  # noqa: F811
    return TestClient(create_app(watch=False), **HERE)


def text_in(pdf):
    out, at = b"", 0
    while (at := pdf.find(b"/FlateDecode", at)) >= 0:
        start = pdf.index(b"stream\n", at) + 7
        out += zlib.decompress(pdf[start:pdf.index(b"\nendstream", start)])
        at = start
    return out


def test_what_is_saved_goes_into_the_job_that_collects(own):
    save = lambda name, tool="one", data=b"x": own.post(f"/api/files?name={name}&tool={tool}", content=data).json()  # noqa: E731
    assert save("before.txt")["job"] == ""
    job = own.post("/api/jobs", json={"name": "  Amp,\nleft  ", "notes": "No sound\n<b>"}).json()
    assert job["name"] == "Amp, left" and job["current"] and job["items"] == []
    assert save("a.png", data=png())["job"] == "Amp, left"
    save("b.csv", tool="../evil")
    items = own.get(f"/api/jobs/{job['id']}").json()["items"]
    assert [(i["file"], i["tool"], i["title"]) for i in items] == [("a.png", "one", "One"), ("b.csv", "", "")]
    assert own.get("/api/tools").json()["job"] == {"id": job["id"], "name": "Amp, left"}
    own.post("/api/jobs/collect", json={"id": ""})
    assert save("after.txt")["job"] == "" and own.get("/api/tools").json()["job"] is None
    assert {f["name"]: f["jobs"] for f in own.get("/api/files").json()["files"]}["a.png"] == ["Amp, left"]


def test_adding_moving_captions_and_taking_out(own):
    for n in "abc":
        own.post(f"/api/files?name={n}.txt", content=b"x")
    ident = own.post("/api/jobs", json={"name": "J"}).json()["id"]
    do = lambda **b: own.post(f"/api/jobs/{ident}/files", json=b)  # noqa: E731
    names = lambda r: [i["file"] for i in r.json()["items"]]  # noqa: E731
    assert names(do(add=["a.txt", "b.txt", "c.txt", "a.txt"])) == ["a.txt", "b.txt", "c.txt"]
    assert names(do(file="c.txt", do="up")) == ["a.txt", "c.txt", "b.txt"]
    assert names(do(file="a.txt", do="up")) == ["a.txt", "c.txt", "b.txt"]
    assert do(file="a.txt", do="caption", caption="Before\nthe fix").json()["items"][0]["caption"] == "Before the fix"
    assert names(do(file="c.txt", do="remove")) == ["a.txt", "b.txt"]
    for bad in ({"add": ["nope.txt"]}, {"add": ["../settings.json"]}, {"add": []}, {"add": "a.txt"}, {"file": "c.txt", "do": "up"}, {"file": "a.txt", "do": "dance"}, {}):
        assert do(**bad).status_code == 400
    # A deleted file goes from the job, and one that gets its name later is not in it.
    own.post("/api/files/delete", json={"files": ["a.txt"]})
    own.post("/api/jobs/collect", json={"id": ""})
    own.post("/api/files?name=a.txt", content=b"other")
    assert names(own.get(f"/api/jobs/{ident}")) == ["b.txt"]
    # Deleting the job leaves its files.
    assert own.post(f"/api/jobs/{ident}", json={"delete": True}).json()["ok"] and own.get(f"/api/jobs/{ident}").status_code == 400
    assert "b.txt" in [f["name"] for f in own.get("/api/files").json()["files"]]


def test_only_the_device_changes_jobs_and_a_computer_may_read_them(own):
    ident = own.post("/api/jobs", json={"name": "J", "notes": "n"}).json()["id"]
    desk = TestClient(own.app, base_url="http://192.0.2.10:8700", client=("192.0.2.77", 5000))
    for path, body in (("", {"name": "x"}), ("/collect", {"id": ""}), (f"/{ident}", {"delete": True}), (f"/{ident}/files", {"add": ["a"]}), (f"/{ident}/report", {})):
        assert desk.post("/api/jobs" + path, json=body).status_code == 403
    assert desk.get("/api/jobs").json()["jobs"][0]["name"] == "J" and desk.get(f"/api/jobs/{ident}/report.pdf").content[:5] == b"%PDF-"


def test_the_report(own):
    ident = own.post("/api/jobs", json={"name": "Amp (left)", "notes": "Capacitor C4 was dry"}).json()["id"]
    csv = "# taken today\ntime_utc,volts,state\n2026-01-01T00:00:00Z,4.5,ok\n2026-01-01T00:00:01Z,5.5,ok\n"
    for name, data in (("heat.png", png()), ("clear.png", png(mode="RGBA", colour=(0, 0, 0, 0))), ("volts.csv", csv.encode()), ("log.txt", b"line one\n" * 50), ("dump.bin", b"\0\1"), ("broken.png", b"\x89PNG\r\n\x1a\nxx")):
        assert own.post(f"/api/files?name={name}&tool=one", content=data).json()["job"]
    own.post(f"/api/jobs/{ident}/files", json={"file": "heat.png", "do": "caption", "caption": "C4 at 80 degrees"})
    pdf = own.get(f"/api/jobs/{ident}/report.pdf?paper=a4").content
    text = text_in(pdf)
    for words in (b"Amp \\(left\\)", b"Capacitor C4 was dry", b"C4 at 80 degrees", b"2 rows", b"volts: 4.5 to 5.5, average 5", b"state: ok", b"taken today", b"line one", b"20 more lines", b"dump.bin, with the files", b"broken.png"):
        assert words in text, words
    assert pdf.count(b"/Subtype /Image") == 2
    kept = own.post(f"/api/jobs/{ident}/report", json={"format": "html"}).json()
    assert kept["name"] == "Amp (left) report.html"
    assert "Amp (left) report.html" not in [i["file"] for i in own.get(f"/api/jobs/{ident}").json()["items"]]     # not in the job itself
    for bad in ("report.exe", "report.pdf?paper=a0"):
        assert own.get(f"/api/jobs/{ident}/{bad}").status_code == 400
    empty = own.post("/api/jobs", json={"name": "E"}).json()["id"]
    assert own.get(f"/api/jobs/{empty}/report.pdf").status_code == 400


def test_everything_in_one_file(own, device):  # noqa: F811
    ident = own.post("/api/jobs", json={"name": "J/1"}).json()["id"]
    own.post("/api/files?name=a.png", content=png())
    r = own.get(f"/api/jobs/{ident}/files.zip")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.namelist() == ["J-1 report.pdf", "a.png"] and z.read("a.png") == png() and 'filename="J-1.zip"' in r.headers["content-disposition"]
    assert list((device[0] / "state").glob("*.zip")) == []


def test_small_pictures(own, tmp_path, monkeypatch):
    own.post("/api/files?name=a.png", content=png(2000, 1000))
    r = own.get("/api/files/a.png/thumb")
    assert Image.open(io.BytesIO(r.content)).size == (240, 120)
    own.post("/api/files?name=a.txt", content=b"x")
    assert own.get("/api/files/a.txt/thumb").status_code == 404 and own.get("/api/files/nope.png/thumb").status_code == 404
    monkeypatch.setattr(jobs_module, "MOST_POINTS", 1000)          # one that would not fit in memory is left alone
    (tmp_path / "big.png").write_bytes(png())
    assert shrunk(tmp_path / "big.png") is None


def test_jobs_are_there_after_a_restart_and_a_damaged_one_is_passed_over(tmp_path):
    files = Files(tmp_path / "files")
    files.save("a.txt", b"x")
    j = Jobs(tmp_path / "jobs", files)
    ident = j.make("One")
    j.add(ident, ["a.txt"])
    (tmp_path / "jobs" / "0123456789ab.json").write_text("{")
    (tmp_path / "jobs" / "0123456789ac.json").write_text(json.dumps({"name": "x", "made": 1, "changed": 1, "items": [{"file": "../../etc/passwd", "at": 1}]}))
    again = Jobs(tmp_path / "jobs", files)
    assert again.now() == {"id": ident, "name": "One"} and len(again.view(ident)["items"]) == 1
    assert again.view("0123456789ac")["items"] == [] and "0123456789ab" not in again.jobs
    for bad in ("", None, "../x", "0" * 12):
        with pytest.raises(JobError):
            again.view(bad)
    with pytest.raises(JobError):
        again.make("  ")


def test_what_a_table_says():
    assert table("") == ["The table is empty."]
    assert table("\n".join([",".join(["1.5"] * 32)] * 24)) == ["32 x 24 numbers, 1.5 to 1.5"]
    assert table("1,2\n3,4\n") == ["2 rows", "Column 1: 1 to 3, average 2", "Column 2: 2 to 4, average 3"]
    assert table("a,b\n1\n,nan\n")[:2] == ["2 rows", "a: 1"]
    assert table('a\n"unclosed\n')                                 # never an error
