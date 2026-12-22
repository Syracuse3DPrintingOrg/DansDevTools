"""What is done to a tag, against tags that behave as their data sheets say."""

import pytest

from nfc_tags import ndef, pretend as P, tags

UID = "04:A1:B2:C3:D4:E5:80"
URL = ndef.compose("url", {"url": "https://example.com/shelf/12"})
LONG = ndef.compose("text", {"text": "x" * 400})


def on(chip, reader, tag, password=None):
    chip.field = [tag]
    return tags.handler(reader, reader.look()[0], password)


def read(chip, reader, tag, password=None):
    chip.field = [tag]
    return tags.inspect(reader, reader.look()[0], password)


@pytest.mark.parametrize("storage,name,room", [(0x0F, "NTAG213", 137), (0x11, "NTAG215", 492), (0x13, "NTAG216", 868)])
def test_an_ntag_is_named_written_read_erased_and_locked(chip, reader, storage, name, room):
    tag = P.PretendNtag(UID, storage)
    r = read(chip, reader, tag)
    assert (r.title, r.room, r.state, r.locked) == (name, room, "empty", "no")
    before = bytes(tag.mem[:21 if storage == 0x0F else 16])
    message = URL if storage == 0x0F else LONG
    shares = []
    on(chip, reader, tag).write(message, shares.append)
    assert read(chip, reader, tag).message == message and shares[-1] == 1
    assert tag.mem[:len(before)] == before          # its number, its locks, its container and the lock control TLV
    on(chip, reader, tag).erase()
    r = read(chip, reader, tag)
    assert r.state == "empty" and not any(tag.mem[24:4 * (tag.last + 1)])
    on(chip, reader, tag).write(message)
    on(chip, reader, tag).lock_for_good()
    r = read(chip, reader, tag)
    assert r.locked == "yes" and r.message == message and tag.mem[15] == 0x0F
    tag.select()
    for page in [3, *range(4, tag.last + 1), tag.cfg, tag.cfg + 1]:
        before = bytes(tag.mem[4 * page:4 * page + 4])
        try:
            tag.put(page, b"\xff\xff\xff\xff")
        except P.Silent:
            pass
        assert page == 3 or bytes(tag.mem[4 * page:4 * page + 4]) == before, f"page {page} can still be written"
    with pytest.raises(tags.Refused, match="locked for good"):
        on(chip, reader, tag).write(URL)


def test_a_full_tag_and_one_byte_too_many(chip, reader):
    tag = P.PretendNtag(UID)
    fits = ndef.encode([(1, b"T", b"\x02en" + b"x" * (137 - 7))])
    assert len(fits) == 137
    on(chip, reader, tag).write(fits)
    assert read(chip, reader, tag).message == fits
    with pytest.raises(tags.Refused, match="138 bytes.*137"):
        on(chip, reader, tag).write(ndef.encode([(1, b"T", b"\x02en" + b"x" * (138 - 7))]))
    assert read(chip, reader, tag).message == fits


@pytest.mark.parametrize("after", range(16, 34, 2))
def test_a_tag_that_leaves_half_way_reads_as_empty_and_not_as_nonsense(chip, reader, after):
    tag = P.PretendNtag(UID, message=ndef.compose("text", {"text": "what was there before, and is longer than what comes"}))
    h = on(chip, reader, tag)
    chip.leave_after = after
    try:
        h.write(URL)
    except tags.Left:
        pass
    chip.leave_after = None
    r = read(chip, reader, tag)
    assert r.state == "empty" or r.message in (URL, ndef.compose("text", {"text": "what was there before, and is longer than what comes"}))


def test_a_worn_page_is_found(chip, reader):
    tag = P.PretendNtag(UID)
    tag.worn = 8
    with pytest.raises(tags.Refused, match="worn out"):
        on(chip, reader, tag).write(URL)


def test_a_password_on_changes(chip, reader):
    tag = P.PretendNtag(UID, message=URL)
    on(chip, reader, tag).set_password(b"abcd", False)
    r = read(chip, reader, tag)
    assert r.guard == "write" and r.message == URL and r.tries == 0
    with pytest.raises(P.Silent):
        tag.put(2, b"\x00\x00\xff\xff")             # a stranger cannot lock it either
    with pytest.raises(tags.NeedsPassword):
        on(chip, reader, tag).write(LONG[:20])
    with pytest.raises(tags.NeedsPassword):
        on(chip, reader, tag).clear_password()
    new = ndef.compose("text", {"text": "changed"})
    on(chip, reader, tag, b"abcd").write(new)
    assert read(chip, reader, tag).message == new
    on(chip, reader, tag, b"abcd").clear_password()
    r = read(chip, reader, tag)
    assert r.guard == "" and bytes(tag.mem[4 * tag.cfg + 8:4 * tag.cfg + 12]) == b"\xff" * 4
    on(chip, reader, tag).write(URL)


@pytest.mark.parametrize("storage", [0x0F, 0x11, 0x13])
def test_a_password_on_reading_shows_nothing_and_no_other_pages_instead(chip, reader, storage):
    """READ starts over from page 0 when it meets the password: those bytes are not what is on the tag."""
    tag = P.PretendNtag(UID, storage, message=URL)
    on(chip, reader, tag).set_password(b"\x01\x02\x03\x04", True)
    r = read(chip, reader, tag)
    assert (r.state, r.guard, r.message, r.tries) == ("hidden", "read", None, None)
    assert [bool(m[1]) for m in r.memory[:6]] == [True] * 4 + [False] * 2
    assert read(chip, reader, tag, b"\x01\x02\x03\x04").message == URL


def test_a_wrong_password_is_said_once(chip, reader):
    tag = P.PretendNtag(UID, message=URL).password(b"good", True, tries=3)
    chip.said.clear()
    with pytest.raises(tags.Refused, match="not this tag's password"):
        read(chip, reader, tag, b"evil")
    assert tag.wrong == 1 and sum(c[:2] == b"\x42\x1b" for c in chip.said) == 1


def test_reading_never_tries_a_password(chip, reader):
    tag = P.PretendNtag(UID, message=URL).password(b"good", True, tries=1)
    read(chip, reader, tag)
    assert tag.wrong == 0


def test_passwords_as_people_type_them():
    assert tags.password_bytes("1a2B3c4D") == bytes.fromhex("1a2b3c4d") and tags.password_bytes("ab#1") == b"ab#1"
    for bad in ("", "abc", "abcde", "1234567g", "\u00e9abc"):
        with pytest.raises(tags.Refused):
            tags.password_bytes(bad)


# ---------- MIFARE Classic ----------

def test_published_examples():
    """AN10787's own directory and its CRC, and the access bytes in AN1305's annex and the data sheet."""
    assert tags.mad_crc(bytes.fromhex("01 0108 0108 0108 0000 0000 0000 0400 0310 0310 0210 0210 0000 0000 0000 1130")) == 0x89
    assert tags.directory()[:4] == bytes.fromhex("140103e1")
    assert tags.access_bits((0, 0, 0), (0, 0, 1)) == tags.FACTORY
    assert tags.access_bits((0, 0, 0), (0, 1, 1)) == tags.NDEF_TRAILER[:3]
    assert tags.access_bits((1, 0, 0), (0, 1, 1)) == tags.MAD_TRAILER[:3]
    assert tags.access_bits((0, 1, 0), (1, 1, 0)) == tags.NDEF_LOCKED[:3] == tags.MAD_LOCKED[:3]


def test_a_new_card_becomes_a_tag_and_its_first_block_is_never_written(chip, reader):
    tag = P.PretendClassic("9A:5C:11:22")
    first = bytes(tag.blocks[0])
    assert read(chip, reader, tag).state == "blank"
    on(chip, reader, tag).write(LONG)
    r = read(chip, reader, tag)
    assert r.message == LONG and r.room == 716 and not r.can["write"]
    assert bytes(tag.blocks[3]) == bytes.fromhex("a0a1a2a3a4a5787788c1ffffffffffff")
    assert bytes(tag.blocks[7]) == bytes.fromhex("d3f7d3f7d3f77f078840ffffffffffff")
    on(chip, reader, tag).write(URL)
    assert read(chip, reader, tag).message == URL
    on(chip, reader, tag).erase()
    assert read(chip, reader, tag).state == "empty" and not any(tag.blocks[5])
    assert bytes(tag.blocks[0]) == first
    assert not any(c[:3] == b"\x40\x01\xa0" and c[3] == 0 for c in chip.said)


@pytest.mark.parametrize("after", [70, 90, 120, 150, 175])
def test_setting_a_card_up_can_be_taken_up_again(chip, reader, after):
    tag = P.PretendClassic("9A:5C:11:22")
    h = on(chip, reader, tag)
    h.load()
    chip.leave_after = after - 64
    with pytest.raises((tags.Left, tags.Refused)):
        h.write(URL)
    chip.leave_after = None
    on(chip, reader, tag).write(URL)
    assert read(chip, reader, tag).message == URL


def test_locking_a_card(chip, reader):
    tag = P.PretendClassic("9A:5C:11:22", message=URL)
    on(chip, reader, tag).lock_for_good()
    r = read(chip, reader, tag)
    assert r.locked == "yes" and r.message == URL
    before = [bytes(b) for b in tag.blocks]
    for block in range(1, 64):
        for key, code in ((tags.PUBLIC_NDEF, 0x60), (tags.PUBLIC_MAD, 0x60), (tags.DEFAULT, 0x61)):
            try:
                tag.do(bytes([code, block]) + key + tag.uid)
                tag.do(bytes([0xA0, block]) + bytes(16))
            except P.Silent:
                pass
    assert [bytes(b) for b in tag.blocks] == before


@pytest.mark.parametrize("own", [range(16), [1], [5, 6]])
def test_an_access_card_is_left_alone(chip, reader, own):
    tag = P.PretendClassic("9A:5C:11:22", {n: b"secret" for n in own})
    chip.said.clear()
    r = read(chip, reader, tag)
    assert r.state == "private" and all(r.can.values())
    tried = {c[4:10] for c in chip.said if c[:1] == b"\x40" and c[2] in (0x60, 0x61)}
    assert tried <= {tags.DEFAULT, tags.PUBLIC_MAD, tags.PUBLIC_NDEF}
    with pytest.raises(tags.Refused, match="access card"):
        on(chip, reader, tag).write(URL)


def test_what_is_not_a_tag(chip, reader):
    r = read(chip, reader, P.PretendCard())
    assert r.family == "card" and all(r.can.values())
    chip.field = [P.PretendOther("felica")]
    assert reader.look() == [] and reader.other() == "felica"


def test_an_ntag_shows_its_own_number_in_what_is_read(chip, reader):
    tag = P.PretendNtag(UID, message=URL)
    tag.mem[4 * tag.cfg], tag.mem[4 * tag.cfg + 2] = 0x44, 9
    tag.power()
    assert read(chip, reader, tag).message == URL
