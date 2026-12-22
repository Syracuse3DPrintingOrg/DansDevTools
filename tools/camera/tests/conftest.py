import json
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

from inspection_camera import demo
from inspection_camera.station import Station

STATIC = Path(__file__).parent.parent / "inspection_camera" / "static"
LOOP = """
const path = process.argv[1], fs = require('fs'), M = { G: require(path + '/geom.js'), F: require(path + '/focus.js'), D: require(path + '/diff.js') };
M.grey = (file, w, h) => ({ g: new Uint8Array(fs.readFileSync(file)), w, h });
require('readline').createInterface({ input: process.stdin }).on('line', line => {
  const [code, args] = JSON.parse(line);
  let out;
  try { out = { ok: new Function(...Object.keys(M), 'a', 'return (' + code + ')')(...Object.values(M), args) }; if (out.ok === undefined) out.ok = null; } catch (e) { out = { wrong: e.stack }; }
  process.stdout.write(JSON.stringify(out) + '\\n');
});
"""


class JS:
    """The page's sums are JavaScript files without a page in them. The tests run the same files with node."""

    def __init__(self) -> None:
        self.p = subprocess.Popen(["node", "-e", LOOP, str(STATIC)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def __call__(self, code: str, *args):
        self.p.stdin.write(json.dumps([code, args]) + "\n")
        out = json.loads(self.p.stdout.readline())
        assert "wrong" not in out, out["wrong"]
        return out["ok"]


@pytest.fixture(scope="session")
def js():
    if not shutil.which("node"):
        pytest.skip("node is not here, and the sums are JavaScript")
    j = JS()
    yield j
    j.p.stdin.close()
    j.p.wait(5)


@pytest.fixture
def cams():
    return demo.cameras()


@pytest.fixture
def station(tmp_path, cams):
    s = Station(tmp_path / "state", demo.FakeFinder(cams), holder_=lambda path: "", linger=0.15)
    s.hub.retry = 0.1
    yield s
    s.close()


@pytest.fixture
def reads(tmp_path, monkeypatch):
    """A stand-in for tesseract. reads([[line, confidence, word], ...]) says what it finds; a dictionary says it for each
    size of picture ("600 200"), with "*" for the rest."""
    folder = tmp_path / "bin"
    folder.mkdir()
    said, log = folder / "said.json", folder / "log"
    said.write_text("[]")
    prog = folder / "tesseract"
    prog.write_text(f"""#!/usr/bin/env python3
import json, os, sys
data = sys.stdin.buffer.read()
head = data.split(b"\\n", 2)[1].decode()
answers = json.load(open({str(said)!r}))
with open({str(log)!r}, "a") as f: f.write(json.dumps([sys.argv[1:], head, sorted(os.environ)]) + "\\n")
words = answers.get(head, answers.get("*", [])) if isinstance(answers, dict) else answers
if words == "crash": sys.exit(3)
if words == "junk": print("hello"); sys.exit(0)
print("level\\tpage_num\\tblock_num\\tpar_num\\tline_num\\tword_num\\tleft\\ttop\\twidth\\theight\\tconf\\ttext")
for i, (line, conf, word) in enumerate(words): print(f"5\\t1\\t1\\t1\\t{{line}}\\t{{i}}\\t0\\t0\\t9\\t9\\t{{conf}}\\t{{word}}")
""")
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")

    def answer(words):
        said.write_text(json.dumps(words))
    answer.log = lambda: [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return answer


def wait_for(what, seconds: float = 15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.01)
    raise AssertionError("it never came")
