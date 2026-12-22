import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from stream_deck import layout, links, render
from stream_deck.app import create_app
from stream_deck.controller import Controller
from stream_deck.icons import ALSO, BY_TONE, IconError, Icons, raster
from stream_deck.layout import DEVICE, Layouts, Now
from stream_deck.render import Look
from stream_deck.settings import Settings, Status
from stream_deck.world import World

SIZES = {6: ((3, 2), 80, "BMP"), 15: ((5, 3), 72, "JPEG"), 32: ((8, 4), 96, "JPEG")}
TOOLS = [{"name": "workbench", "title": "Workbench", "port": 1, "deck": "/api/deck", "up": True},
         {"name": "bus-monitor", "title": "Bus monitor", "port": 2, "deck": "", "up": False}]
OFFERED = {"title": "Workbench", "keys": [{"id": "switch.iron", "label": "Iron", "tone": "heat", "state": "on", "icon": "iron", "detail": "12 min"},
                                         {"id": "bench-kill", "label": "Bench Kill", "tone": "danger", "hold": True}]}
ICONS = Icons()
IRON = {"do": "press", "tool": "workbench", "id": "switch.iron"}


def now(tools=TOOLS, offered=OFFERED, **more):
    return Now(tools, {"workbench": offered}, **more)


def many(n):
    return [{"name": f"t{i:02d}", "title": f"Tool {i}", "port": 1, "deck": "", "up": True} for i in range(n)]


def laid(place, slots, page=0, at=None, keys=None, asked=1):
    at = at or now()
    return layout.lay(place, layout.automatic(place, at) if keys is None else keys, slots, page, at, {}, ICONS, asked)


# What is on a page -----------------------------------------------------------------------

@pytest.mark.parametrize("slots", [6, 8, 15, 32])
def test_home_has_a_key_per_tool_on_every_size(slots):
    keys, page, pages = laid("home", slots)
    assert (len(keys), page, pages) == (slots, 0, 1)
    assert [k.action for k in keys[:3]] == [("open", "workbench"), ("open", "bus-monitor"), ()]
    assert keys[0].look.icon == "tool:workbench" and keys[1].look.detail == "No answer" and keys[1].look.state == "down"
    assert laid("home", slots, at=now(open="workbench"))[0][0].look.state == "open"


def test_more_pages_through_what_does_not_fit_and_comes_back_round():
    at = now(many(13))
    first, _, pages = laid("home", 6, at=at)
    assert pages == 3 and first[-1].look.label == "More" and first[-1].look.detail == "1 of 3" and first[-1].index is None
    last, page, _ = laid("home", 6, 2, at=at)
    assert [k.look.label for k in last[:4]] == ["Tool 10", "Tool 11", "Tool 12", ""] and last[-1].action == ("more", 0)
    assert laid("home", 6, 7, at=at)[1] == 1                 # a page that is not there any more
    assert laid("home", 15, at=at)[2] == 1                   # 13 fit on 15 without More


def test_a_tools_page_starts_with_home_and_checks_what_the_tool_sent():
    sent = {"keys": OFFERED["keys"] + [{"id": ""}, "junk", {"id": "x", "tone": "laser", "state": "melting", "icon": "../x"}]}
    keys, _, _ = laid("tool:workbench", 6, at=now(offered=sent))
    assert keys[0].action == ("go", "home") and keys[0].index is None
    assert [k.action for k in keys[1:5]] == [("press", "workbench", "switch.iron"), ("press", "workbench", "bench-kill"), ("press", "workbench", "x"), ()]
    assert keys[1].look.icon == "soldering-iron" and keys[2].look.hold and keys[3].look.tone == "neutral" and keys[3].look.state == "unknown"


def test_every_free_place_is_on_exactly_one_page():
    for place in ("home", "tool:x"):
        for slots in layout.SIZES:
            for count in range(0, 70):
                for asked in (1, 2, 5):
                    _, per, pages = layout.shape(place, count, slots, asked)
                    keys = [IRON] * count
                    seen = [k.index for p in range(pages) for k in laid(place, slots, p, keys=keys, asked=asked)[0] if k.index is not None]
                    assert seen == list(range(per * pages)) and per * pages >= count and pages >= asked


def test_a_key_that_was_placed_keeps_its_name_when_its_tool_is_silent():
    key = {**IRON, "was": "Iron", "tone": "pink"}
    look, action = layout.look_of(key, now(offered=None), {}, ICONS)
    assert (look.label, look.detail, look.state, action) == ("Iron", "No answer", "unknown", ())     # and it does nothing
    look, action = layout.look_of({**key, "label": "Tip", "icon": "flame", "show": "icon"}, now(), {}, ICONS)
    assert (look.label, look.icon, look.tone, look.show, look.detail, action[0]) == ("Tip", "flame", "pink", "icon", "12 min", "press")
    assert layout.look_of({"do": "tool", "tool": "gone", "was": "Gone"}, now(), {}, ICONS)[1] == ()
    assert layout.look_of({"do": "page", "page": "page:00000000", "was": "Old"}, now(), {}, ICONS)[1] == ()


def test_turned_reverses_the_key_order():
    assert layout.physical(0, 15, True) == 14 and layout.physical(0, 15, False) == 0


# Changing it -------------------------------------------------------------------------------

@pytest.fixture
def board(tmp_path):
    b = Layouts(tmp_path / "layouts.json", ICONS)
    b.do = lambda slots=15, place="home", at=None, **body: b.change(slots, {"rev": b.rev, "place": place, **({} if at is None else {"at": at}), **body}, now())
    b.keys = lambda slots=15, place="home": b.page(slots, place, now())[0]
    return b


def test_a_page_is_automatic_until_somebody_changes_it(board):
    assert board.page(15, "home", now())[2] is True and len(board.page(15, "home", now(many(5)))[0]) == 5
    board.do(do="set", at=4, key=IRON)
    keys, _, auto = board.page(15, "home", now(many(5)))
    assert not auto and [k and k.get("tool") for k in keys] == ["workbench", "bus-monitor", None, None, "workbench"]
    assert board.page(6, "home", now())[2] is True                                   # another size of deck is another layout
    board.do(do="move", at=4, to=0)
    assert [k and k["do"] for k in board.keys()] == ["press", "tool", None, None, "tool"]
    board.do(do="clear", at=4)
    assert len(board.keys()) == 2
    board.do(do="reset")
    assert board.page(15, "home", now())[2] is True


def test_every_change_can_be_taken_back(board):
    board.do(do="set", at=0, key=IRON)
    place = board.do(do="new", name=" Audio  keys ")["place"]
    board.do(place=place, do="set", at=0, key={"do": "device", "what": "clock"})
    board.do(do="set", at=1, key={"do": "page", "page": place})
    board.do(place=place, do="delete")
    assert place not in board.pages(15) and len(board.keys()) == 1                  # the key that led there went with it
    board.do(do="undo")
    assert board.pages(15)[place]["name"] == "Audio keys" and board.keys()[1]["page"] == place
    for _ in range(4):
        board.do(do="undo")
    assert board.pages(15) == {}
    with pytest.raises(layout.LayoutError, match="nothing to take back"):
        board.do(do="undo")


def test_what_cannot_be_is_refused_and_changes_nothing(board):
    board.do(do="set", at=0, key=IRON)
    before = json.dumps(board.sizes)
    for bad in ({"do": "set", "at": 15, "key": IRON}, {"do": "set", "at": True, "key": IRON}, {"do": "set", "at": 0, "key": {"do": "shell", "run": "x"}}, {"do": "set", "at": 0, "key": None}, {"do": "dance", "at": 0},
                {"do": "move", "at": 0, "to": 99}, {"do": "set", "at": 0, "key": {"do": "page", "page": "page:00000000"}}, {"do": "delete"}, {"do": "rename", "name": "x"}, {"do": "new", "name": " "},
                {"do": "set", "at": 0, "key": IRON, "place": "page:00000000"}, {"do": "set", "at": 0, "key": IRON, "place": "tool:bus-monitor"}, {"do": "set", "at": 0, "key": IRON, "place": "../x"}, {}):
        with pytest.raises(layout.LayoutError):
            board.do(**bad)
        assert json.dumps(board.sizes) == before, bad
    with pytest.raises(layout.Stale):
        board.change(15, {"rev": board.rev - 1, "do": "clear", "at": 0, "place": "home"}, now())
    with pytest.raises(layout.LayoutError):
        board.change(7, {"rev": board.rev}, now())
    with pytest.raises(layout.LayoutError, match="not known yet"):                  # never save an empty home over the tools
        board.change(6, {"rev": board.rev, "do": "clear", "at": 0, "place": "home"}, now([]))


def test_a_page_grows_and_shrinks(board):
    assert board.do(6, do="longer")["page"] == 1
    board.do(6, do="set", at=9, key=IRON)                                            # the last key of the second page
    with pytest.raises(layout.LayoutError, match="keys on the last page"):
        board.do(6, do="shorter")
    board.do(6, do="clear", at=9)
    board.do(6, do="shorter")
    assert layout.lay("home", board.keys(6), 6, 0, now(), {}, ICONS, board.page(6, "home", now())[1])[2] == 1


def test_only_what_is_known_is_kept():
    key = layout.clean({**IRON, "label": "  A\nb\x00 ", "icon": "flame", "tone": "heat", "show": "icon", "extra": 1, "hold": False}, ICONS)
    assert key == {**IRON, "label": "A b", "icon": "flame", "tone": "heat", "show": "icon"}
    assert layout.clean({**IRON, "icon": "image:../../etc", "tone": "x", "show": "x"}, ICONS) == IRON
    for bad in (None, 5, {}, {"do": "tool"}, {"do": "tool", "tool": "../x"}, {"do": "press", "tool": "a-b", "id": ""}, {"do": "press", "tool": "ab", "id": "x" * 201}, {"do": "device", "what": "reboot"}, {"do": "page", "page": 5}):
        assert layout.clean(bad, ICONS) is None


def test_the_file_is_read_again_and_a_damaged_one_does_no_harm(board, tmp_path):
    board.do(do="set", at=3, key=IRON)
    again = Layouts(tmp_path / "layouts.json", ICONS)
    assert again.page(15, "home", now())[0] == board.keys() and again.rev == board.rev
    for text in ("{", "[]", '{"rev": "x", "sizes": {}}', '{"rev": 3, "sizes": {"15": {"home": {"keys": [5, {"do": "x"}]}, "bad": 1}, "7": {}}}', '{"rev": 1, "sizes": {"15": 5}}'):
        (tmp_path / "layouts.json").write_text(text)
        assert Layouts(tmp_path / "layouts.json", ICONS).page(15, "home", now())[0] in ([], layout.automatic("home", now()))


# Icons and faces ---------------------------------------------------------------------------------

def test_every_icon_that_is_named_somewhere_is_there():
    names = [*ALSO.values(), *BY_TONE.values(), *(d[1] for d in DEVICE.values()), "house", "ellipsis", "folder", "app-window"]
    assert [n for n in names if not ICONS.known(n)] == []
    assert ICONS.pick("iron") == "soldering-iron" and ICONS.pick("no-such", "heat") == "flame" and ICONS.pick(None) == "circle-dot"
    assert ICONS.known("music") and ICONS.draw("music", 40, (255, 0, 0)).getbbox()        # an older name of one


def test_every_icon_can_be_drawn():
    for name in list(ICONS.lines)[::40] + ["soldering-iron"]:
        assert ICONS.draw(name, 32, (255, 255, 255)).getbbox(), name


def test_icons_are_found_by_what_they_show():
    assert ICONS.find("fan")[0] == "fan" and ICONS.find("camera")[0] == "camera" and "soldering-iron" in ICONS.find("solder")
    assert ICONS.find("") == [] and ICONS.find("zzzz") == [] and len(ICONS.find("a")) == 120


def test_a_logo_that_reaches_outside_is_not_drawn():
    draw = lambda body: raster(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 8 8">{body}</svg>', 16)  # noqa: E731
    assert draw('<defs><linearGradient id="g"><stop stop-color="red"/></linearGradient></defs><rect width="8" height="8" fill="url(#g)"/>').getbbox()
    for bad in ('<image href="/etc/hostname"/>', '<image xlink:href="file:///etc/passwd"/>', '<rect fill="url(http://192.0.2.1/x)"/>'):
        with pytest.raises(ValueError):
            draw(bad)
    broken = Icons(None, lambda name: b"<svg")
    broken.load_logos(["workbench"])
    assert broken.draw("tool:workbench", 40, (0, 0, 0)) is None


def test_a_picture_of_ones_own(tmp_path):
    icons = Icons(tmp_path / "images")
    out = io.BytesIO()
    Image.new("RGB", (600, 300), "red").save(out, "PNG")
    name = icons.keep(out.getvalue())
    assert icons.known(name) and icons.images() == [name] and icons.keep(out.getvalue()) == name
    pic = icons.draw(name, 48, (0, 0, 0))
    assert pic.getpixel((24, 24)) == (255, 0, 0, 255) and pic.getpixel((24, 2))[3] == 0          # whole, with room above and below
    for bad in (b"", b"<svg/>", b"\x89PNG\r\n\x1a\n", out.getvalue()[:60]):
        with pytest.raises(IconError):
            icons.keep(bad)


@pytest.mark.parametrize("size", [72, 80, 96])
def test_faces_draw_at_every_key_size(size):
    for look in (Look("Hot air station long name", "12 min", "wind", "heat", "on"), Look("Bench", icon="lamp-desk", tone="light", state="off"), Look("Antidisestablishmentarianism", "No answer", "tool:nope", "tool", "down"),
                 Look("\u041f\u0430\u044f\u043b\u044c\u043d\u0438\u043a", icon="flame"), Look(big="15:42", label="Tue Dec 22"), Look("Name only", show="label"), Look("x", icon="fan", show="icon"), Look()):
        for more in ({}, {"note": "Writes off"}, {"fill": 0.5}, {"busy": 3}):
            assert render.face(look, size, ICONS, **more).size == (size, size)
    held = render.face(Look("Kill", tone="danger", icon="octagon-x", hold=True), size, ICONS, fill=0.5)
    left, right = held.getpixel((2, size // 2)), held.getpixel((size - 3, size // 2))
    assert left[0] > 150 > right[0] and max(right) < 60


def test_on_and_off_can_be_told_apart_without_colour():
    """By how light they are, for eyes that do not see the colours."""
    light = lambda look: sum(render.face(look, 72, ICONS).convert("L").resize((1, 1)).tobytes())  # noqa: E731
    for tone in ("heat", "light", "plug", "neutral", "tool"):
        assert light(Look("A", icon="fan", tone=tone, state="on")) > light(Look("A", icon="fan", tone=tone, state="off")) * 1.6, tone


# Links ---------------------------------------------------------------------------------

@pytest.fixture
def fake_device():
    """A launcher and a tool with deck keys on one local server."""
    seen = {"screen": [], "pressed": [], "device": []}
    state = {"open": "", "seq": 0}

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            port = self.server.server_address[1]
            if self.path == "/api/tools":
                self._send(200, {"tools": [{**TOOLS[0], "port": port}, {**TOOLS[1], "port": port}, {"name": "../etc", "port": 3},
                                           {"name": "ok-tool", "port": 70000}]})
            elif self.path == "/api/screen":
                self._send(200, state)
            elif self.path == "/api/tools/workbench/icon.svg":
                raw = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8" fill="#ff0000"/></svg>'
                self.send_response(200)
                self.end_headers()
                self.wfile.write(raw)
            elif self.path == "/api/deck":
                time.sleep(state.get("slow", 0))
                self._send(200, OFFERED)
            else:
                self._send(404, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if self.path in ("/api/screenshot", "/api/device/screen"):
                seen["device"].append((self.path, body))
                self._send(200, {"ok": True})
            elif self.path == "/api/screen":
                seen["screen"].append(body["open"])
                if body["open"] != state["open"]:
                    state.update(open=body["open"], seq=state["seq"] + 1)
                self._send(200, state)
            elif self.path == "/api/deck":
                seen["pressed"].append(body["id"])
                time.sleep(state.get("slow", 0))
                if body["id"] == "switch.iron":
                    self._send(403, {"detail": "Writes are off for workbench. Turn them on in the console."})
                else:
                    self._send(200, {"ok": True})

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield links.Device(server.server_address[1]), seen, state
    server.shutdown()


def test_the_launchers_list_is_checked_and_presses_come_back_short(fake_device):
    device, seen, _ = fake_device
    tools = device.tools()
    assert device.launcher and [t["name"] for t in tools] == ["workbench", "bus-monitor"]
    assert device.keys(tools[0])["keys"][0]["id"] == "switch.iron"
    with pytest.raises(links.LinkError, match="Writes off"):
        device.press(tools[0], "switch.iron")
    assert device.press(tools[0], "bench-kill") == ""
    device.show("workbench")
    assert device.screen() == ("workbench", 1)


def test_without_a_launcher_tools_come_from_the_manifests(tmp_path, monkeypatch):
    (tmp_path / "workbench").mkdir()
    (tmp_path / "workbench" / "tool.toml").write_text('name = "workbench"\nport = 8760\ndeck = "/api/deck"\n')
    (tmp_path / "launcher").mkdir()
    (tmp_path / "launcher" / "tool.toml").write_text('name = "launcher"\nport = 8700\n')
    (tmp_path / "stream-deck").mkdir()
    (tmp_path / "stream-deck" / "tool.toml").write_text('name = "stream-deck"\nport = 8770\n')
    monkeypatch.setenv("STREAM_DECK_TOOLS_DIR", str(tmp_path))
    device = links.Device(1)  # nothing listens on port 1
    assert [t["name"] for t in device.tools()] == ["workbench"] and not device.launcher
    assert device.screen() is None


# Settings and page ---------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, fake_device):
    device, seen, state = fake_device
    world = World(device)
    world.look()
    world._ask(world.tools[0])
    app = create_app(Settings(tmp_path / "settings.json"), drive=False, world=world)
    c = TestClient(app)
    c.world = world
    return c


def test_settings_are_checked_and_kept(client, tmp_path):
    assert client.post("/api/settings", json={"brightness": 80, "turned": True}).json()["brightness"] == 80
    assert Settings(tmp_path / "settings.json").get()["turned"] is True
    for bad in ({"brightness": 101}, {"turned": "yes"}):
        assert client.post("/api/settings", json=bad).status_code == 400
    assert client.post("/api/settings", json={"dim_after": 0}).json()["dim_after"] == 0
    assert client.post("/api/settings", json={"brightness": 50}, headers={"origin": "http://evil.example"}).status_code == 403


def test_page_and_health(client):
    assert client.get("/healthz").json()["ok"] is True
    page = client.get("/").text
    assert "deck.js" in page and "editor.js" in page and "data-theme" in page and "__V__" not in page
    assert client.get("/api/status").json()["deck"] is None and client.get("/api/summary").json()["text"] == "No deck plugged in"


def test_the_editor_without_a_deck(client):
    s = client.get("/api/editor").json()
    assert (s["size"], s["columns"], s["rows"], s["auto"], len(s["cells"])) == (15, 5, 3, True, 15)
    assert [p["id"] for p in s["places"]] == ["home", "tool:workbench"] and s["cells"][0]["goes"] == "tool:workbench"
    png = client.get(f"/api/faces/{s['cells'][0]['face']}.png")
    assert Image.open(io.BytesIO(png.content)).size == (144, 144) and client.get("/api/faces/nope.png").status_code == 404
    edit = lambda **b: client.post("/api/editor", json={"rev": s["rev"], "size": 15, "place": "home", "page": 0, **b})  # noqa: E731
    r = edit(do="set", at=2, key=IRON)
    assert r.json()["cells"][2]["label"] == "Iron" and r.json()["cells"][2]["detail"] == "12 min" and not r.json()["auto"] and r.json()["undo"] == 1
    assert edit(do="clear", at=2).status_code == 409                                  # somebody else was quicker
    assert client.post("/api/editor", json={"rev": r.json()["rev"], "size": 7, "do": "clear"}).status_code == 400
    assert client.post("/api/editor", json={"do": "clear"}).status_code == 400
    new = client.post("/api/editor", json={"rev": r.json()["rev"], "size": 15, "do": "new", "name": "Audio"}).json()
    assert new["place"].startswith("page:") and new["cells"][0]["label"] == "Home" and new["own"]
    assert client.get("/api/editor?size=99").status_code == 400 and client.get("/api/editor?place=../x").json()["place"] == "home"


def test_what_can_be_put_on_a_key(client):
    lib = client.get("/api/library").json()
    assert [g["name"] for g in lib["groups"]] == ["Tools", "Workbench", "Pages", "This Device"]
    for g in lib["groups"]:
        for i in g["items"]:
            assert layout.clean(i["key"], ICONS) is not None and client.get(f"/api/faces/{i['face']}.png").status_code == 200, i
    assert lib["groups"][1]["items"][1]["text"] == "Has to be held"
    found = client.get("/api/icons?q=fan&tone=heat").json()["icons"]
    assert found[0]["name"] == "fan" and client.get(f"/api/faces/{found[0]['face']}.png").status_code == 200
    out = io.BytesIO()
    Image.new("RGB", (50, 50), "red").save(out, "PNG")
    name = client.post("/api/images", content=out.getvalue()).json()["icon"]
    assert client.get("/api/icons").json()["icons"][0]["name"] == name
    assert client.post("/api/images", content=b"x").status_code == 400 and client.post("/api/images", content=b"x" * (8 * 1024 * 1024 + 1)).status_code == 413


# The controller with a deck that is not there --------------------------------------------

class FakeDeck:
    def __init__(self, keys):
        (self.cols, self.rows), self.size, self.fmt = SIZES[keys]
        self.keys = keys
        self.images = {}
        self.brightness = []
        self.callback = None
        self.lock = threading.RLock()
        self.plugged = True

    def __enter__(self):
        self.lock.acquire()
        return self

    def __exit__(self, *a):
        self.lock.release()

    def is_visual(self): return True
    def open(self): pass
    def close(self): self.plugged = False
    def reset(self): pass
    def connected(self): return self.plugged
    def deck_type(self): return f"Fake {self.keys}"
    def key_count(self): return self.keys
    def key_layout(self): return (self.rows, self.cols)
    def get_serial_number(self): return "FAKE"
    def get_firmware_version(self): return "1.0"
    def set_brightness(self, pct): self.brightness.append(pct)
    def set_key_callback(self, cb): self.callback = cb
    def set_key_image(self, key, image): self.images[key] = image

    def key_image_format(self):
        return {"size": (self.size, self.size), "format": self.fmt, "flip": (True, True), "rotation": 0}

    def press(self, key, hold=0.0):
        self.callback(self, key, True)
        time.sleep(hold or 0.15)
        self.callback(self, key, False)


def wait(cond, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Bench:
    def __init__(self, keys, device, folder, monkeypatch):
        import StreamDeck.DeviceManager as dm
        self.deck = FakeDeck(keys)
        monkeypatch.setattr(dm.DeviceManager, "enumerate", lambda self_: [self.deck])
        monkeypatch.setattr(dm.DeviceManager, "__init__", lambda self_, *a, **k: None)
        self.status, self.settings, self.icons = Status(), Settings(folder / "s.json"), Icons(folder / "images", device.logo)
        self.world, self.layouts = World(device), Layouts(folder / "layouts.json", self.icons)
        self.world.on_tools = self.icons.load_logos
        self.world.start()
        self.c = Controller(self.settings, self.status, self.world, self.layouts, self.icons)
        self.c.start()
        assert wait(lambda: len(self.deck.images) == keys and self.world.offers.get("workbench") is None and self.world.tools)
        assert wait(lambda: self.place() == "home")

    def place(self):
        return self.status.get()["place"]

    def put(self, at, key, slots=6):
        self.layouts.change(slots, {"rev": self.layouts.rev, "do": "set", "at": at, "place": "home", "key": key}, self.world.now())
        time.sleep(0.2)

    def close(self):
        self.c.stopping.set()
        self.c.join(3)
        self.world.stop()


@pytest.fixture
def bench(fake_device, tmp_path, monkeypatch):
    made = []

    def make(keys):
        made.append(Bench(keys, fake_device[0], tmp_path, monkeypatch))
        return made[-1]
    yield make
    for b in made:
        b.close()


@pytest.mark.parametrize("keys", [6, 15, 32])
def test_a_deck_of_each_size_paints_every_key_and_follows_presses(keys, bench, fake_device):
    _, seen, state = fake_device
    b = bench(keys)
    assert b.status.get()["deck"]["keys"] == keys and b.deck.images.keys() == set(range(keys))
    b.deck.press(0)  # Workbench
    assert wait(lambda: seen["screen"] == ["workbench"] and b.place() == "tool:workbench")
    time.sleep(0.2)
    b.deck.press(2, hold=1.8)  # Bench Kill, held
    assert wait(lambda: seen["pressed"] == ["bench-kill"])
    b.deck.press(1)  # Iron: refused, the key says why
    assert wait(lambda: seen["pressed"] == ["bench-kill", "switch.iron"])
    b.deck.press(0)  # Home
    assert wait(lambda: seen["screen"][-1] == "" and b.place() == "home")
    # The screen changes on its own (a touch on the launcher): the deck follows.
    state.update(open="workbench", seq=state["seq"] + 1)
    assert wait(lambda: b.place() == "tool:workbench")
    # A tool with no keys of its own leaves Home on the deck, with that tool's key marked.
    state.update(open="bus-monitor", seq=state["seq"] + 1)
    assert wait(lambda: b.place() == "home")


def test_a_short_press_on_a_hold_key_does_nothing(bench, fake_device):
    b = bench(6)
    b.deck.press(0)
    assert wait(lambda: b.place() == "tool:workbench")
    time.sleep(0.2)
    b.deck.press(2, hold=0.3)
    time.sleep(1.8)
    assert fake_device[1]["pressed"] == []


def test_a_key_of_a_tool_on_home_works_there_and_still_has_to_be_held(bench, fake_device):
    b, seen = bench(6), fake_device[1]
    b.world.ask("workbench")
    assert wait(lambda: b.world.offers.get("workbench"))
    b.put(3, IRON)
    b.put(4, {"do": "press", "tool": "workbench", "id": "bench-kill"})
    b.deck.press(3)
    assert wait(lambda: seen["pressed"] == ["switch.iron"]) and b.place() == "home"
    time.sleep(0.4)
    b.deck.press(4)
    time.sleep(0.5)
    assert seen["pressed"] == ["switch.iron"]
    b.deck.press(4, hold=1.8)
    assert wait(lambda: seen["pressed"] == ["switch.iron", "bench-kill"])


def test_a_slow_tool_holds_up_nothing_and_nothing_is_kept_for_later(bench, fake_device):
    _, seen, state = fake_device
    b = bench(6)
    b.world.ask("workbench")
    assert wait(lambda: b.world.offers.get("workbench"))
    b.put(3, IRON)
    b.put(4, {"do": "device", "what": "screenshot"})
    state["slow"] = 1.2
    b.deck.press(3)
    assert wait(lambda: seen["pressed"] == ["switch.iron"])
    time.sleep(0.35)
    first = b.deck.images[3]
    assert wait(lambda: b.deck.images[3] != first, 1)                                 # it turns while it waits
    b.deck.press(4)                                                                  # says Wait, and is not done afterwards
    b.deck.press(0)                                                                  # and the deck goes on
    assert wait(lambda: b.place() == "tool:workbench", 1.0)
    state["slow"] = 0
    time.sleep(1.6)
    assert seen["pressed"] == ["switch.iron"] and seen["device"] == []


def test_the_devices_own_keys(bench, fake_device):
    b, seen = bench(6), fake_device[1]
    for at, what in ((2, "screenshot"), (3, "screen"), (4, "dimmer"), (5, "sleep")):
        b.put(at, {"do": "device", "what": what})
    b.deck.press(2)
    assert wait(lambda: seen["device"] == [("/api/screenshot", {})])
    time.sleep(0.2)
    b.deck.press(3)
    assert wait(lambda: seen["device"][-1] == ("/api/device/screen", {"on": False}) and b.world.screen_off)
    time.sleep(0.2)
    b.deck.press(3)
    assert wait(lambda: seen["device"][-1] == ("/api/device/screen", {"on": True}))
    time.sleep(0.2)
    b.deck.press(4)
    assert wait(lambda: b.settings.get()["brightness"] == 40 and b.deck.brightness[-1] == 40)
    time.sleep(0.2)
    b.deck.press(5)
    assert wait(lambda: b.deck.brightness[-1] == 0)
    b.deck.press(2)                                                                  # the first press only wakes it
    assert wait(lambda: b.deck.brightness[-1] == 40) and len(seen["device"]) == 3


def test_a_change_in_the_editor_is_on_the_deck_at_once(bench):
    b = bench(15)
    was = b.deck.images[7]
    b.put(7, {"do": "device", "what": "clock"}, 15)
    assert wait(lambda: b.deck.images[7] != was, 1)


def test_logos_come_from_the_launcher_and_are_tried_again(fake_device):
    device = fake_device[0]
    device.tools()
    icons = Icons(None, device.logo)
    assert icons.load_logos(["workbench", "bus-monitor"], True) is True and icons.load_logos(["workbench"]) is False
    assert icons.draw("tool:workbench", 20, (0, 0, 0)).getpixel((10, 10)) == (255, 0, 0, 255)
    assert icons.draw("tool:bus-monitor", 20, (0, 0, 0)) is None and device.logo("../x") is None
