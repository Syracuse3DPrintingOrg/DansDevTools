import random

import pytest

from nfc_tags import ndef


def words(message):
    return [ndef.words(r) for r in ndef.decode(message)]


def test_the_example_in_the_ntag_data_sheet():
    """NTAG213/215/216 rev. 3.2, table 14."""
    memory = bytes.fromhex("0103a00c340328d101245501" "6e78702e636f6d2f696e6465782e68746d6c3f6d3d" + "30" * 14 + "fe")
    at, message = ndef.find(memory)
    assert at == 5 and words(message)[0]["text"] == "http://www.nxp.com/index.html?m=00000000000000"
    assert ndef.compose("url", {"url": "http://www.nxp.com/index.html?m=00000000000000"}) == message
    assert ndef.wrap(message) == memory[5:]


def test_room():
    """What phones say these tags hold: 137, 492 and 868 bytes, and 716 on a MIFARE Classic 1K."""
    assert [ndef.most(n) for n in (139, 496, 872, 720)] == [137, 492, 868, 716]
    for room in range(3, 700):
        n = ndef.most(room)
        assert len(ndef.wrap(bytes(n), room)) <= room < len(ndef.wrap(bytes(n + 1), room))


def android(payload):
    """The way NfcWifiProtectedSetup.java takes a Wi-Fi record apart: a credential, then ssid, key and security in it."""
    at = 0
    while at < len(payload):
        kind, n = int.from_bytes(payload[at:at + 2], "big"), int.from_bytes(payload[at + 2:at + 4], "big")
        if kind == 0x100E:
            inner, out, i = payload[at + 4:at + 4 + n], {}, 0
            while i < len(inner):
                k, m = int.from_bytes(inner[i:i + 2], "big"), int.from_bytes(inner[i + 2:i + 4], "big")
                assert i + 4 + m <= len(inner)
                out[k] = inner[i + 4:i + 4 + m]
                i += 4 + m
            return out
        at += 4 + n


def test_wifi_as_a_phone_reads_it():
    tnf, kind, payload = ndef.decode(ndef.compose("wifi", {"ssid": "Café", "password": "correct horse"}))[0]
    got = android(payload)
    assert (tnf, kind) == (2, b"application/vnd.wfa.wsc")
    assert got[0x1045].decode() == "Café" and got[0x1027] == b"correct horse" and got[0x1003] == b"\x00\x20"
    open_one = android(ndef.decode(ndef.compose("wifi", {"ssid": "Guest", "password": ""}))[0][2])
    assert open_one[0x1003] == b"\x00\x01" and open_one[0x1027] == b""
    assert ndef.words((tnf, kind, payload))["secret"] == "correct horse"


def test_home_assistant_and_the_rest_in_words():
    assert words(ndef.compose("ha", {"tag": "front-door"}))[0] | {"fields": 0} == {
        "kind": "ha", "icon": "home", "title": "Home Assistant Tag", "text": "front-door", "fields": 0, "secret": ""}
    app = ndef.encode([ndef.uri_record("https://www.home-assistant.io/tag/x"), (4, b"android.com:pkg", b"io.homeassistant.companion.android")])
    assert [w["kind"] for w in words(app)] == ["ha", "app"]
    card = words(ndef.compose("contact", {"name": "Lee, Ann; PE", "phone": "+1 555 0100", "email": "ann@example.com"}))[0]
    assert card["text"] == "Lee, Ann; PE" and ["Phone", "+1 555 0100"] in card["fields"]
    assert words(ndef.compose("phone", {"phone": "(555) 010-0199"}))[0]["text"] == "5550100199"
    poster = ndef.encode([(1, b"Sp", ndef.encode([ndef.uri_record("https://example.com"), (1, b"T", b"\x02enShop")]))])
    assert words(poster)[0]["text"] == "https://example.com" and words(poster)[0]["fields"][0] == ["Label", "Shop"]


@pytest.mark.parametrize("kind,values", [
    ("url", {"url": ""}), ("url", {"url": "not an address"}), ("url", {"url": "javascript:alert(1)"}), ("url", {"url": "https://example.com/a b"}),
    ("wifi", {"ssid": "", "password": "12345678"}), ("wifi", {"ssid": "x", "password": "short"}), ("wifi", {"ssid": "é" * 20, "password": ""}),
    ("phone", {"phone": "call me"}), ("ha", {"tag": "../x"}), ("contact", {"name": "x", "email": "nobody"}), ("text", {"text": " "}), ("other", {})])
def test_what_does_not_go_on_a_tag(kind, values):
    with pytest.raises(ndef.NdefError) as err:
        ndef.compose(kind, values)
    assert str(err.value).endswith(".")


def test_anything_at_all_can_be_on_a_tag():
    rng = random.Random(7)
    good = ndef.wrap(ndef.compose("contact", {"name": "A", "url": "https://example.com"}))
    for i in range(4000):
        data = bytearray(good) if i % 2 else bytearray(rng.randbytes(rng.randrange(1, 80)))
        for _ in range(3):
            data[rng.randrange(len(data))] = rng.randrange(256)
        try:
            _, message = ndef.find(bytes(data))
            for w in words(message or b""):
                assert "\u202e" not in w["text"] and "\x00" not in w["text"]
        except ndef.NdefError:
            pass


def test_a_record_in_pieces():
    whole = b"\xb2\x0a\x03text/plainabc" + b"\x36\x00\x02de" + b"\x56\x00\x01f"
    assert ndef.decode(whole) == [(2, b"text/plain", b"abcdef")]
    with pytest.raises(ndef.NdefError):
        ndef.decode(whole[:15])
