import pytest
from fastapi.testclient import TestClient

from benchkit.ha import CallError
from media import config, view
from media.app import create_app

HOUSE = '''
summary = "sensor.now_playing"
[scripts]
play_pause = "script.media_play_pause"
volume = "script.media_volume"
skip = "script.media_skip"
[[shelf]]
name = "Playlists"
entity = "sensor.shelves"
attribute = "playlists"
script = "script.play_music"
[[shelf]]
name = "Shows"
entity = "sensor.shelves"
attribute = "shows"
script = "script.play_show"
'''
ONE = 'player = "media_player.den"\nvolume_max = 40\n'


class FakeHA:
    def __init__(self, url, token, entity_ids, on_change):
        self.url, self.token, self.entity_ids = url, token, entity_ids
        self.status = {"connected": True, "error": ""}
        self.calls, self.fail = [], False
        self.states = {
            "sensor.now_playing": {"s": "playing", "a": {
                "title": "Song", "subtitle": "Band", "where": "Den", "kind": "music", "volume": 30.0,
                "volume_max": 75, "volume_entity": "media_player.avr", "muted": False,
                "art": "http://elsewhere.example/x.jpg"}},
            "sensor.shelves": {"s": "2", "a": {
                "playlists": [{"title": "Mix", "subtitle": "Me", "id": "library://1"}, {"title": "", "id": "x"}, 5],
                "shows": "Pilot|S1|plex://a/1;;broken;;Two|a|b|plex://a/2"}},
            "media_player.den": {"s": "playing", "a": {
                "media_title": "Tune", "volume_level": 0.38, "media_position": 100, "media_duration": 120,
                "media_position_updated_at": "2020-01-01T00:00:00+00:00"}}}

    def start(self):
        pass

    async def stop(self):
        pass

    async def call(self, domain, service, entity, data=None):
        if self.fail:
            raise CallError("no")
        self.calls.append((f"{domain}.{service}", entity, data or {}))


@pytest.fixture
def make(tmp_path, monkeypatch):
    etc = tmp_path / "etc"
    etc.mkdir()
    monkeypatch.setenv("DDT_ETC", str(etc))
    (etc / "media.url").write_text("http://192.0.2.1:8123/\n")
    (etc / "media.ha-token").write_text("secret-token")

    def run(text, writes=True):
        if writes:
            (etc / "media.allow-writes").write_text("{}")
        (tmp_path / "s").mkdir(exist_ok=True)
        (tmp_path / "s" / "media.toml").write_text(text)
        client = TestClient(create_app(tmp_path / "s", FakeHA))
        client.__enter__()
        return client, client.app.state.media.ha
    return run


def test_state_shows_what_plays_and_no_secret(make):
    client, ha = make(HOUSE)
    s = client.get("/api/state")
    assert s.json()["now"]["title"] == "Song" and s.json()["shelves"] == ["Playlists", "Shows"]
    assert s.json()["art"] == ""   # a cover on another site is not offered
    assert client.get("/api/art").status_code == 404
    assert "secret-token" not in s.text + client.get("/api/config").text


def test_dial_rules():
    assert view.turn(30, 75, 1, 0.5) == 30.5
    assert view.turn(30, 75, 3, 0.5) == 33
    assert view.turn(30, 75, 40, 0.5) == 36      # 6 at most on the way up
    assert view.turn(73, 75, 8, 0.5) == 75       # and never past the top
    assert view.turn(80, 75, 5, 0.5) == 80       # already past it: holds
    assert view.turn(30, 75, -40, 0.5) == 0      # down has no limit


def test_turning_goes_through_the_volume_script_and_quick_turns_add_up(make):
    client, ha = make(HOUSE)
    assert client.post("/api/act", json={"op": "turn", "clicks": 2}).json()["volume"] == 32
    assert client.post("/api/act", json={"op": "turn", "clicks": 1}).json()["volume"] == 32.5
    assert ha.calls[-1] == ("script.turn_on", "script.media_volume", {"variables": {"level": 32.5}})
    for bad in (0, 1.5, True, "3", 61, None):
        assert client.post("/api/act", json={"op": "turn", "clicks": bad}).status_code == 400


def test_writes_off_changes_nothing(make):
    client, ha = make(HOUSE, writes=False)
    assert client.get("/api/state").json()["writes"] is False
    for path, body in (("/api/act", {"op": "play_pause"}), ("/api/act", {"op": "turn", "clicks": 1}),
                       ("/api/play", {"shelf": 0, "id": "library://1"}), ("/api/deck", {"id": "next"}),
                       ("/api/config", {"text": ONE})):
        assert client.post(path, json=body).status_code == 403
    assert ha.calls == []


def test_skip_mute_and_a_refusal(make):
    client, ha = make(HOUSE)
    client.post("/api/act", json={"op": "forward"})
    assert ha.calls[-1][2] == {"variables": {"what": "forward", "seconds": 30}}
    client.post("/api/act", json={"op": "mute"})
    assert ha.calls[-1] == ("media_player.volume_mute", "media_player.avr", {"is_volume_muted": True})
    assert client.post("/api/act", json={"op": "reboot"}).status_code == 400
    ha.fail = True
    assert client.post("/api/act", json={"op": "next"}).status_code == 502
    ha.status["connected"] = False
    assert client.post("/api/act", json={"op": "next"}).status_code == 503


def test_only_what_is_on_a_shelf_plays_and_the_tv_is_asked_about(make):
    client, ha = make(HOUSE)
    assert [i["title"] for i in client.get("/api/shelf/1").json()["items"]] == ["Pilot", "Two"]
    assert client.post("/api/play", json={"shelf": 0, "id": "library://9"}).status_code == 404
    assert client.post("/api/play", json={"shelf": 5, "id": "library://1"}).status_code == 404
    assert client.post("/api/play", json={"shelf": 0, "id": "library://1", "shuffle": True}).json()["ok"]
    assert ha.calls == [("script.turn_on", "script.play_music",
                         {"variables": {"media_id": "library://1", "shuffle": True}})]
    ha.states["sensor.now_playing"]["a"]["kind"] = "tv"
    first = client.post("/api/play", json={"shelf": 0, "id": "library://1"}).json()
    assert "TV is in use" in first["says"] and len(ha.calls) == 1
    # The confirmation is for that pick only, and once.
    assert "confirm" in client.post("/api/play", json={"shelf": 1, "id": "plex://a/1", "confirm": first["confirm"]}).json()
    again = client.post("/api/play", json={"shelf": 0, "id": "library://1"}).json()["confirm"]
    assert client.post("/api/play", json={"shelf": 0, "id": "library://1", "confirm": again}).json()["ok"]


def test_one_player_without_scripts(make):
    client, ha = make(ONE)
    assert ha.entity_ids == ["media_player.den"]
    assert client.post("/api/act", json={"op": "turn", "clicks": 9}).json()["volume"] == 40
    assert ha.calls[-1] == ("media_player.volume_set", "media_player.den", {"volume_level": 0.4})
    client.post("/api/act", json={"op": "back"})
    assert ha.calls[-1][0] == "media_player.media_seek" and 0 <= ha.calls[-1][2]["seek_position"] <= 118


def test_another_sites_page_is_refused(make):
    client, ha = make(HOUSE)
    r = client.post("/api/act", json={"op": "play_pause"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403 and ha.calls == []


@pytest.mark.parametrize("text", ["", "player = 5", 'player = "light.x"', 'player = "media_player.a"\nsummary = "sensor.b"',
                                  'summary = "sensor.b"', ONE + "extra = 1", ONE + "click = 90", "nonsense"])
def test_bad_configurations(text):
    with pytest.raises(config.ConfigError):
        config.parse(text)


def test_the_tile_says_what_plays(make):
    client, ha = make(HOUSE)
    assert client.get("/api/summary").json() == {"text": "Playing Song", "tone": "ok"}
    ha.states["sensor.now_playing"]["s"] = "off"
    assert client.get("/api/summary").json()["text"] == "Nothing playing"
    ha.status["connected"] = False
    assert client.get("/api/summary").json()["tone"] == "warn"


def test_the_example_is_valid_and_pages_open(make):
    config.parse(config.EXAMPLE)
    client, _ = make(HOUSE)
    assert "panel.js" in client.get("/panel").text and "Configuration" in client.get("/configuration").text
    assert "data-dt-desk" in client.get("/").text and "data-dt-desk" not in client.get("/panel").text
    assert {k["id"] for k in client.get("/api/deck").json()["keys"]} >= {"play_pause", "volume_up"} and all(k["icon"] for k in client.get("/api/deck").json()["keys"])
    assert client.get("/static/touch/touch.js").status_code == 200
