import asyncio
import time

import pytest
from conftest import LAYOUT, STATES, layout
from fastapi.testclient import TestClient

from workbench import config, ha
from workbench.app import Hub, create_app


# The layout -------------------------------------------------------------------------

def test_the_layout_reads_and_lists_every_entity_once():
    cfg = config.parse(layout(1))
    assert cfg["title"] == "Test bench"
    ents = config.entities(cfg)
    assert len(ents) == len(set(ents))
    assert {"switch.iron", "timer.iron", "sensor.iron_power", "number.psu_voltage_set"} <= set(ents)
    lights = cfg["sections"][2]
    assert lights["layout"] == "tiles"
    assert config.timers(cfg) == {"timer.iron"}


def test_the_example_layout_is_valid():
    config.parse(config.EXAMPLE)


@pytest.mark.parametrize("bad, says", [
    ('[[section]]\n[[section.item]]\nentity = "lock.front_door"', "must be one of"),
    ('[[section]]\n[[section.item]]\nentity = "switch.x; rm -rf"', "not an entity id"),
    ('[home_assistant]\nurl = "file:///etc/passwd"', "url"),
    ('[[section]]\n[[section.item]]\nentity = "switch.a"\ntimer = "switch.b"', "timer"),
    ('[[section]]\n[section.supply]\nset_voltage = "switch.x"', "set_voltage"),
    ('[[section]]\n[section.supply]\nmax_voltage = 30\npresets = [48]', "presets"),
    ('[header]\nkill = ["scene.bright"]', "kill"),
    ('title = "a\\nb"', "one line"),
    ("not toml =", "TOML"),
])
def test_a_bad_layout_says_what_is_wrong(bad, says):
    with pytest.raises(config.ConfigError, match=says):
        config.parse(bad)


# The compressed state stream ----------------------------------------------------------

def test_compressed_states_are_folded_in():
    states = {}
    changed = ha.apply(states, {"a": {"light.x": {"s": "on", "a": {"brightness": 10, "secret": 1}, "lc": 5.0}}})
    assert changed["light.x"] == {"s": "on", "a": {"brightness": 10}, "lc": 5.0}
    assert states["light.x"]["lu"] == 5.0
    ha.apply(states, {"c": {"light.x": {"+": {"a": {"brightness": 200}, "lu": 6.0}}}})
    assert states["light.x"]["lc"] == 5.0 and states["light.x"]["a"]["brightness"] == 200
    changed = ha.apply(states, {"c": {"light.x": {"+": {"s": "off", "lc": 7.0}, "-": {"a": ["brightness"]}}}})
    assert changed["light.x"] == {"s": "off", "a": {}, "lc": 7.0}
    assert ha.apply(states, {"r": ["light.x"]}) == {"light.x": None} and not states


def test_a_slow_listener_is_dropped_not_waited_for():
    async def go():
        hub = Hub()
        slow = hub.add()
        for _ in range(600):
            hub.send("s", {"x": 1})
        return slow not in hub.queues
    assert asyncio.run(go())


# The app against a fake Home Assistant ---------------------------------------------------

def connected(client, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        snap = client.get("/api/state").json()
        if snap["ha"]["connected"] and snap["states"]:
            return snap
        time.sleep(0.05)
    raise AssertionError(f"never connected: {snap['ha']}")


@pytest.fixture
def bench(tmp_path, fake_ha, token):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "workbench.toml").write_text(layout(fake_ha.port))
    with TestClient(create_app(tmp_path / "state"), base_url="http://127.0.0.1") as client:
        connected(client)
        yield client, fake_ha


def test_it_subscribes_to_the_layout_only_and_slims_attributes(bench):
    client, fake = bench
    snap = client.get("/api/state").json()
    assert set(fake.subscribed[0]) == set(config.entities(snap["layout"]))
    assert snap["states"]["light.bench"]["a"] == {"brightness": 255, "supported_color_modes": ["rgb"]}
    assert snap["ha"]["version"] == "2026.12.2"
    assert client.get("/healthz").json()["home_assistant"] is True


def test_the_tile_names_a_hot_tool_and_warns_when_nothing_will_turn_it_off(bench):
    client, _ = bench
    states = client.app.state.bench.ha.states
    states["switch.iron"] = {"s": "off", "a": {}, "lc": time.time(), "lu": 0}
    states["switch.hot_air"] = {"s": "off", "a": {}, "lc": time.time(), "lu": 0}
    assert "Iron" not in client.get("/api/summary").json()["text"]
    states["switch.iron"] = {"s": "on", "a": {}, "lc": time.time() - 3600, "lu": 0}
    states["timer.iron"] = {"s": "idle", "a": {}, "lc": 0, "lu": 0}
    got = client.get("/api/summary").json()
    assert got["text"] == "Iron on" and got["alerts"][0]["title"] == "Iron is still on" and "60 minutes" in got["alerts"][0]["text"]
    end = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 600))
    states["timer.iron"] = {"s": "active", "a": {"finishes_at": end}, "lc": 0, "lu": 0}
    got = client.get("/api/summary").json()
    assert got["text"].startswith("Iron on, ") and got["alerts"] == []


def test_pages_render_with_the_theme_and_version(bench):
    client, _ = bench
    client.cookies.set("ui_theme", "slate")
    client.cookies.set("ui_mode", "dark")
    page = client.get("/").text
    assert 'data-theme="slate"' in page and "__V__" not in page
    assert "Configuration" in client.get("/configuration").text


def test_nothing_is_sent_while_writes_are_off(bench):
    client, fake = bench
    r = client.post("/api/act", json={"entity": "switch.iron", "op": "toggle"})
    assert r.status_code == 403 and "Writes are off" in r.json()["detail"]
    assert client.post("/api/kill").status_code == 403
    assert not fake.calls


def test_a_tap_becomes_one_service_call(bench, writes_on):
    client, fake = bench
    assert client.post("/api/act", json={"entity": "switch.iron", "op": "toggle"}).json()["ok"]
    assert client.post("/api/act", json={"entity": "light.bench", "op": "brightness", "value": 40}).json()["ok"]
    assert client.post("/api/act", json={"entity": "scene.bright", "op": "activate"}).json()["ok"]
    assert client.post("/api/act", json={"entity": "timer.iron", "op": "extend"}).json()["ok"]
    assert client.post("/api/act", json={"entity": "automation.iron_timer", "op": "off"}).json()["ok"]
    got = [(c["domain"], c["service"], c["target"]["entity_id"], c["service_data"]) for c in fake.calls]
    assert got == [("switch", "toggle", "switch.iron", {}),
                   ("light", "turn_on", "light.bench", {"brightness_pct": 40}),
                   ("scene", "turn_on", "scene.bright", {}),
                   ("timer", "change", "timer.iron", {"duration": 900}),
                   ("automation", "turn_off", "automation.iron_timer", {})]


@pytest.mark.parametrize("body, code", [
    ({"entity": "switch.not_on_layout", "op": "toggle"}, 404),
    ({"entity": "sensor.bench_power", "op": "toggle"}, 404),
    ({"entity": "switch.iron", "op": "brightness", "value": 50}, 400),
    ({"entity": "light.bench", "op": "brightness", "value": 500}, 400),
    ({"entity": "light.bench", "op": "rgb", "value": [1, 2]}, 400),
    ({"entity": "timer.iron", "op": "on"}, 400),
    ({"entity": "number.psu_voltage_set", "op": "set", "value": 31}, 400),
    ({"entity": "number.psu_voltage_set", "op": "set", "value": True}, 400),
    ({"entity": "switch.iron", "op": "rm"}, 400),
])
def test_what_the_layout_does_not_allow_is_refused(bench, writes_on, body, code):
    client, fake = bench
    assert client.post("/api/act", json=body).status_code == code
    assert not fake.calls


def test_the_supply_asks_for_a_confirmation_but_turns_off_at_once(bench, writes_on):
    client, fake = bench
    first = client.post("/api/act", json={"entity": "number.psu_voltage_set", "op": "set", "value": 5}).json()
    assert first["says"] == "Set RD6006 voltage to 5.00 V" and first["confirm"] and not fake.calls
    # A confirmation is for the exact value it named.
    other = client.post("/api/act", json={"entity": "number.psu_voltage_set", "op": "set", "value": 24,
                                          "confirm": first["confirm"]}).json()
    assert "confirm" in other and not fake.calls
    again = client.post("/api/act", json={"entity": "number.psu_voltage_set", "op": "set", "value": 5}).json()
    done = client.post("/api/act", json={"entity": "number.psu_voltage_set", "op": "set", "value": 5,
                                         "confirm": again["confirm"]}).json()
    assert done["ok"] and fake.calls[-1]["service_data"] == {"value": 5.0}
    on = client.post("/api/act", json={"entity": "switch.psu_output", "op": "toggle"}).json()
    assert "confirm" in on and on["says"] == "Turn RD6006 output on"
    fake.push({"c": {"switch.psu_output": {"+": {"s": "on", "lc": 2000.0}}}})
    time.sleep(0.2)
    off = client.post("/api/act", json={"entity": "switch.psu_output", "op": "toggle"}).json()
    assert off["ok"] and fake.calls[-1]["service"] == "turn_off"


def test_bench_kill_turns_off_the_list_and_the_supply(bench, writes_on):
    client, fake = bench
    assert client.post("/api/kill").json()["ok"]
    targets = sorted(e for c in fake.calls for e in c["target"]["entity_id"])
    assert targets == ["switch.hot_air", "switch.iron", "switch.psu_output"]
    assert {c["service"] for c in fake.calls} == {"turn_off"}


def test_changes_reach_the_snapshot_and_it_reconnects(bench):
    client, fake = bench
    fake.push({"c": {"switch.hot_air": {"+": {"s": "on", "lc": 3000.0}}}})
    time.sleep(0.2)
    assert client.get("/api/state").json()["states"]["switch.hot_air"]["s"] == "on"
    fake.drop_clients()
    end = time.time() + 8
    while len(fake.subscribed) < 2 and time.time() < end:
        time.sleep(0.05)
    assert len(fake.subscribed) == 2
    snap = connected(client, 8)
    assert snap["states"]["switch.hot_air"]["s"] == STATES["switch.hot_air"]["s"]


def test_saving_the_layout_needs_writes_and_a_valid_layout(bench, writes_on, etc):
    client, fake = bench
    good = layout(fake.port).replace('title = "Test bench"', 'title = "Renamed"')
    assert client.post("/api/config", json={"text": "nope ="}).status_code == 400
    assert client.post("/api/config", json={"text": good}).json()["ok"]
    assert connected(client)["layout"]["title"] == "Renamed"
    (etc / "workbench.allow-writes").unlink()
    assert client.post("/api/config", json={"text": good}).status_code == 403


def test_check_looks_entities_up_in_home_assistant(bench):
    client, fake = bench
    text = layout(fake.port) + '\n[[section]]\n[[section.item]]\nentity = "switch.gone"\n'
    r = client.post("/api/config/check", json={"text": text}).json()
    assert r["ok"] and r["missing"] == ["switch.gone"]


def test_a_wrong_token_says_so(tmp_path, fake_ha, etc):
    (etc / "workbench.ha-token").write_text("wrong")
    (tmp_path / "workbench.toml").write_text(layout(fake_ha.port))
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        end = time.time() + 5
        while time.time() < end:
            err = client.get("/api/state").json()["ha"]["error"]
            if "refused the token" in err:
                break
            time.sleep(0.05)
        assert "refused the token" in err


def test_no_layout_yet_is_a_page_not_a_crash(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        snap = client.get("/api/state").json()
        assert snap["layout"] is None and "Configuration" in snap["problem"]
        assert client.post("/api/act", json={"entity": "switch.a", "op": "on"}).status_code == 409
        assert client.get("/healthz").json()["ok"]


def test_another_sites_page_cannot_press_buttons(bench, writes_on):
    client, fake = bench
    r = client.post("/api/act", json={"entity": "switch.iron", "op": "toggle"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403 and not fake.calls


# The Home Assistant card ----------------------------------------------------------------

def test_ha_card_writes_the_bundle_and_its_configuration(tmp_path):
    import json
    from workbench import config, hacard
    layout = tmp_path / "workbench.toml"
    layout.write_text(LAYOUT)
    js, yml = hacard.write(tmp_path / "out", layout)
    text = js.read_text()
    assert "customElements.define('workbench-card'" in text
    assert "window.WorkbenchUI" in text
    assert "__CSS__" not in text and "__KEEP__" not in text
    card = json.loads(yml.read_text())
    assert card["type"] == "custom:workbench-card"
    assert card["layout"] == config.parse(LAYOUT)
    assert card["entities"] == config.entities(card["layout"])


def test_ha_card_styles_are_scoped_to_the_card_and_carry_one_theme():
    from workbench import hacard
    css = hacard.scoped_css("ink")
    assert ":root" not in css
    assert "[data-theme='ink']" in css
    assert "data-theme='tokyo-night'" not in css
    assert css.count("{") == css.count("}")


# Folding sections, history and screens ----------------------------------------------------

def test_a_section_can_fold_and_says_so_only_when_asked():
    text = LAYOUT.replace('title = "Rework"', 'title = "Rework"\ncollapse = true', 1)
    cfg = config.parse(text)
    assert cfg["sections"][0].get("collapse") is True
    assert all("collapse" not in s for s in config.parse(LAYOUT)["sections"])
    with pytest.raises(config.ConfigError, match="collapse is true or false"):
        config.parse(LAYOUT.replace('title = "Rework"', 'title = "Rework"\ncollapse = "yes"', 1))


@pytest.mark.parametrize("hours,kind,period", [(1, "history/history_during_period", None),
                                                (24, "recorder/statistics_during_period", "5minute"),
                                                (168, "recorder/statistics_during_period", "hour")])
def test_history_is_asked_of_home_assistant_for_layout_sensors(bench, hours, kind, period):
    client, fake = bench
    r = client.get("/api/history", params={"entity": "sensor.iron_power", "hours": hours})
    assert r.status_code == 200 and "sensor.iron_power" in r.json()
    sent = fake.calls[-1]
    assert sent["type"] == kind and sent.get("period") == period


@pytest.mark.parametrize("params,code", [({"entity": "switch.iron", "hours": 1}, 404),
                                         ({"entity": "sensor.iron_power", "hours": 3}, 400),
                                         ({"entity": "sensor.secret", "hours": 1}, 404)])
def test_history_is_refused_for_anything_else(bench, params, code):
    client, _ = bench
    assert client.get("/api/history", params=params).status_code == code


def test_screens_lists_the_other_tools_on_the_device(bench, tmp_path, monkeypatch):
    client, _ = bench
    root = tmp_path / "opt"
    for name, body in (("workbench", 'name = "workbench"\nport = 8750\n'),
                       ("bus-monitor", 'name = "bus-monitor"\ntitle = "Bus monitor"\nport = 1\nhealth = "/healthz"\n'),
                       ("broken", 'name = = "x"'),
                       ("no-port", 'name = "no-port"\n')):
        (root / name).mkdir(parents=True)
        (root / name / "tool.toml").write_text(body)
    monkeypatch.setenv("WORKBENCH_TOOLS_DIR", str(root))
    got = client.get("/api/screens").json()["screens"]
    assert got == [{"name": "bus-monitor", "title": "Bus monitor", "port": 1, "path": "/?layout=kiosk", "up": False}]


# The bench screen ----------------------------------------------------------------------------

def test_the_bench_screen_page_is_served_and_is_the_kiosk(bench):
    client, _ = bench
    page = client.get("/panel")
    assert page.status_code == 200 and "panel.js" in page.text and 'data-view="panel"' in page.text
    import tomllib
    from pathlib import Path
    tool = tomllib.loads((Path(__file__).parents[1] / "tool.toml").read_text())
    assert tool["kiosk"] == "/panel"


def test_a_timer_is_started_cancelled_and_only_for_the_offered_lengths(bench, writes_on):
    client, fake = bench
    assert client.post("/api/act", json={"entity": "timer.iron", "op": "start", "value": 30}).json()["ok"]
    assert client.post("/api/act", json={"entity": "timer.iron", "op": "cancel"}).json()["ok"]
    got = [(c["service"], c["service_data"]) for c in fake.calls]
    assert got == [("start", {"duration": "00:30:00"}), ("cancel", {})]
    for bad in (45, 0, "30", True):
        assert client.post("/api/act", json={"entity": "timer.iron", "op": "start", "value": bad}).status_code == 400
    assert len(fake.calls) == 2


def test_a_timers_length_is_changed_with_its_name_or_refused_without_admin(bench, writes_on):
    client, fake = bench
    refused = client.post("/api/act", json={"entity": "timer.iron", "op": "default", "value": 15})
    assert refused.status_code == 403 and "administrator" in refused.json()["detail"]
    fake.admin = True
    assert client.post("/api/act", json={"entity": "timer.iron", "op": "default", "value": 15}).json()["ok"]
    sent = fake.calls[-1]
    assert {k: v for k, v in sent.items() if k != "id"} == {
        "type": "timer/update", "timer_id": "iron", "duration": "00:15:00", "name": "Bench Iron",
        "icon": "mdi:soldering-iron", "restore": True}


def test_a_section_takes_a_page_a_shared_meter_and_a_supply_its_link():
    text = LAYOUT.replace('title = "Rework"', 'title = "Rework"\npage = 2\npower = "sensor.bench_power"', 1)
    cfg = config.parse(text)
    rework = next(s for s in cfg["sections"] if s["title"] == "Rework")
    assert rework["page"] == 2 and rework["power"] == "sensor.bench_power"
    assert "page" not in next(s for s in cfg["sections"] if s["title"] != "Rework")
    with pytest.raises(config.ConfigError, match="page"):
        config.parse(LAYOUT.replace('title = "Rework"', 'title = "Rework"\npage = 1.5', 1))
    supply = config.parse(LAYOUT.replace('name = "RD6006"', 'name = "RD6006"\nbridge = "ESP8266"\nlink = "binary_sensor.psu_status"', 1))
    sup = next(s["supply"] for s in supply["sections"] if "supply" in s)
    assert sup["bridge"] == "ESP8266" and "binary_sensor.psu_status" in config.entities(supply)


def test_ha_card_is_the_bench_screen_unless_asked_for_the_grid(tmp_path):
    import json
    from workbench import hacard
    layout_file = tmp_path / "workbench.toml"
    layout_file.write_text(LAYOUT)
    js, yml = hacard.write(tmp_path / "out", layout_file)
    text = js.read_text()
    assert "window.WorkbenchPanel" in text and "__PANEL_CSS__" not in text and ".bp-card" in text
    assert json.loads(yml.read_text())["view"] == "panel"
    _, grid = hacard.write(tmp_path / "grid", layout_file, view="grid")
    assert "view" not in json.loads(grid.read_text())


def test_deck_keys_follow_the_layout_and_end_with_bench_kill(bench):
    client, _ = bench
    deck = client.get("/api/deck").json()
    keys = {k["id"]: k for k in deck["keys"]}
    assert all(k["icon"] for k in deck["keys"]) and keys["switch.iron"]["icon"] == "soldering-iron"
    # Switches, lights, scenes and automations get a key; the supply and sensors do not.
    assert list(keys) == ["switch.iron", "switch.hot_air", "light.bench", "scene.bright", "automation.iron_timer",
                          "bench-kill"]
    assert keys["switch.iron"]["tone"] == "heat" and keys["switch.iron"]["state"] == "on"
    assert keys["switch.iron"]["detail"] == "0 min"  # its timer finished in the past
    assert keys["light.bench"]["tone"] == "light"
    assert keys["scene.bright"]["state"] == "action"
    assert keys["bench-kill"]["hold"] is True and keys["bench-kill"]["tone"] == "danger"


def test_a_deck_press_toggles_activates_or_kills_and_needs_writes(bench, writes_on):
    client, fake = bench
    assert client.post("/api/deck", json={"id": "switch.iron"}).json()["ok"]
    assert client.post("/api/deck", json={"id": "scene.bright"}).json()["ok"]
    assert client.post("/api/deck", json={"id": "bench-kill"}).json()["ok"]
    got = [(c["domain"], c["service"]) for c in fake.calls]
    assert got[:2] == [("switch", "toggle"), ("scene", "turn_on")]
    assert {s for _, s in got[2:]} == {"turn_off"}
    assert client.post("/api/deck", json={"id": "sensor.bench_power"}).status_code == 404
    assert client.post("/api/deck", json={"id": 7}).status_code == 400


def test_deck_presses_are_refused_while_writes_are_off(bench):
    client, fake = bench
    assert client.post("/api/deck", json={"id": "switch.iron"}).status_code == 403
    assert not fake.calls
