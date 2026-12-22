"""The sums are JavaScript, so that the page and the tests use the same ones. The tests ask node for them."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CALC = Path(__file__).parent.parent / "bench_reference" / "static"
LOOP = """
const path = process.argv[1], M = {};
for (const m of ['core', 'elec', 'bits', 'radio', 'shop', 'qr', 'made', 'answers']) M[m] = require(path + '/calc/' + m + '.js');
M.draw = require(path + '/draw.js'); M.pinout = require(path + '/pinout.js'); M.calcs = require(path + '/calcs.js');
const plain = (k, v) => typeof v === 'bigint' ? Number(v) : typeof v === 'function' ? undefined : typeof v === 'number' && !isFinite(v) ? String(v) : v;
require('readline').createInterface({ input: process.stdin }).on('line', line => {
  let out;
  try { out = { ok: new Function(...Object.keys(M), 'a', 'return (' + JSON.parse(line)[0] + ')')(...Object.values(M), JSON.parse(line)[1]) }; if (out.ok === undefined) out.ok = null; }
  catch (e) { out = { wrong: e.message, kind: e.name }; }
  process.stdout.write(JSON.stringify(out, plain) + '\\n');
});
"""


class Wrong(Exception):
    """What the page would tell the person."""


class JS:
    def __init__(self) -> None:
        self.p = subprocess.Popen(["node", "-e", LOOP, str(CALC)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def __call__(self, expr: str, *args):
        self.p.stdin.write(json.dumps([expr, args]) + "\n")
        out = json.loads(self.p.stdout.readline())
        if "wrong" in out:
            assert out["kind"] == "Wrong", f"{expr}: {out['wrong']}"      # a fault in the code, not a person's mistake
            raise Wrong(out["wrong"])
        return out["ok"]


@pytest.fixture(scope="session")
def js():
    if not shutil.which("node"):
        pytest.skip("node is not here, and the sums are JavaScript")
    j = JS()
    yield j
    j.p.stdin.close()
    j.p.wait(5)
