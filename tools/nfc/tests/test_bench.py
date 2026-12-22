"""The reader's thread: what a person sees when tags come and go."""

import time

import pytest

from conftest import until
from nfc_tags import ndef, pretend as P, rows, tags

URL = ndef.compose("url", {"url": "https://example.com/1"})


def ntag(n, **kw):
    return P.PretendNtag(f"04:00:00:00:00:{n:02X}:80", **kw)


def begin(bench, kind, **options):
    p = bench.plan(kind, options)
    return bench.start(p["action"], p["token"])


def test_a_tag_is_read_and_remembered_and_shown_after_it_left(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    chip.field = [ntag(1, message=URL)]
    s = until(b, lambda s: s["tag"] and s["tag"]["here"])
    assert s["tag"]["line"] == "https://example.com/1"
    chip.field = []
    s = until(b, lambda s: not s["tag"]["here"])
    assert s["tag"]["line"] == "https://example.com/1" and b.book.tags()[0]["uid"] == "04:00:00:00:00:01:80"


def test_an_expander_at_the_readers_address_is_never_written_to_unasked(chip, make_bench):
    b = make_bench(expander=True, known=False)
    s = until(b, lambda s: s["reader"].get("asks"))
    time.sleep(0.2)
    assert b.finder.bus.written == [] and s["reader"]["state"] == "none"


def test_what_turns_out_not_to_be_a_reader_is_not_asked_again(chip, make_bench):
    chip.ic = 0x07
    b = make_bench(known=False)
    until(b, lambda s: s["reader"].get("asks"))
    b.choose("i2c")
    s = until(b, lambda s: s["reader"].get("trouble"))
    assert "not a PN532" in s["reader"]["trouble"] and b.book.get("i2c") is False


def test_nothing_is_sent_while_nobody_looks(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    b.looked = -100.0
    time.sleep(0.6)
    n = len(chip.said)
    time.sleep(0.8)
    assert len(chip.said) <= n and chip.on is False


def test_writing_asks_before_it_writes_over_something(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    old = ntag(1, message=ndef.compose("text", {"text": "keep me"}))
    chip.field = [old]
    until(b, lambda s: s["tag"])
    begin(b, "write", what="url", values={"url": "https://example.com/1"})
    s = until(b, lambda s: s["job"]["state"] == "asking")
    assert "keep me" in s["job"]["says"] and b"keep me" in old.mem
    b.answer("replace")
    until(b, lambda s: s["job"]["state"] == "passed")
    s = until(b, lambda s: s["tag"]["line"] == "https://example.com/1")
    assert b.book.log()[0]["result"] == "passed"


def test_two_tags_at_once_are_not_written(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    one, two = ntag(1), ntag(2)
    chip.field = [one, two]
    begin(b, "write", what="url", values={"url": "https://example.com/1"})
    s = until(b, lambda s: "Two tags" in s["job"]["says"])
    assert b"example" not in one.mem and b"example" not in two.mem and s["pair"]
    chip.field = [two]
    until(b, lambda s: s["job"]["state"] == "passed")
    assert b"example" in two.mem and b"example" not in one.mem


def test_a_copy_goes_on_another_tag(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    chip.field = [ntag(1, message=URL)]
    until(b, lambda s: s["tag"])
    begin(b, "copy")
    until(b, lambda s: "Take this tag away" in s["job"]["says"])
    new = ntag(2)
    chip.field = [new]
    until(b, lambda s: s["job"]["state"] == "passed")
    assert ndef.find(bytes(new.mem[16:]))[1] == URL and new.uid.hex() == "04000000000280"


def test_locking_is_for_the_tag_it_was_asked_for(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    first, other = ntag(1, message=URL), ntag(2, message=URL)
    chip.field = [first]
    until(b, lambda s: s["tag"])
    p = b.plan("lock", {})
    assert "cannot be undone" in p["warnings"][0]
    chip.field = [other]
    until(b, lambda s: s["tag"]["uid"].endswith("02:80"))
    b.start(p["action"], p["token"])
    until(b, lambda s: "another tag" in s["job"]["says"])
    assert other.mem[10:12] == b"\x00\x00"
    chip.field = [first]
    until(b, lambda s: s["job"]["state"] == "passed")
    assert first.mem[10:12] == b"\xff\xff"
    until(b, lambda s: s["tag"]["locked"] == "yes")


def test_a_tag_that_leaves_is_waited_for(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    tag = ntag(1)
    chip.field = [tag]
    until(b, lambda s: s["tag"])
    chip.leave_after = 14
    begin(b, "write", what="text", values={"text": "a text that takes a while to write"})
    until(b, lambda s: s["job"]["state"] == "waiting" and "left the reader" in s["job"]["says"])
    chip.field = [tag]
    until(b, lambda s: s["job"]["state"] in ("passed", "asking"))


def test_the_password_goes_on_and_off(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    tag = ntag(1, message=URL)
    chip.field = [tag]
    until(b, lambda s: s["tag"])
    begin(b, "password", new="1234", reading_too=True)
    until(b, lambda s: s["job"]["state"] == "passed")
    until(b, lambda s: s["tag"]["guard"] == "read" and s["tag"]["opened"])
    b.answer("close")
    chip.field = []
    until(b, lambda s: not s["tag"]["here"])
    chip.field = [ntag(2)]
    until(b, lambda s: s["tag"]["uid"].endswith("02:80"))      # another tag: the password is forgotten
    chip.field = [tag]
    until(b, lambda s: s["tag"]["state"] == "hidden")
    begin(b, "open", password="nope")
    until(b, lambda s: s["job"]["state"] == "password")
    b.answer("password", "1234")
    until(b, lambda s: s["job"]["state"] == "passed" and s["tag"]["line"] == "https://example.com/1")
    begin(b, "clear")
    until(b, lambda s: s["job"]["state"] == "passed" and s["tag"]["guard"] == "")


def test_the_reader_unplugged_in_the_middle_comes_back(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    chip.field = [ntag(1, message=URL)]
    until(b, lambda s: s["tag"])
    b.finder.bus.there = False
    until(b, lambda s: s["reader"]["state"] == "none")
    chip.asleep, b.finder.bus.there = True, True
    until(b, lambda s: s["reader"]["state"] == "ready" and s["tag"]["here"])


def test_a_stack_uses_a_number_only_for_a_tag_that_passes(chip, make_bench):
    b = make_bench()
    until(b, lambda s: s["reader"]["state"] == "ready")
    table = rows.parse(b"Bin,Page\nA1,one\nA2,two\nA3,three\n")
    b.begin_stack(rows.Plan("url", {"url": "https://example.com/{Page}"}, "rows", table=table, names="{Bin}"), False, False)

    def put(tag, state):
        chip.field = [tag]
        s = until(b, lambda s: (s["stack"]["slot"]["state"], s["stack"]["slot"]["uid"]) == (state, tags.hexed(tag.uid)))
        chip.field = []
        until(b, lambda s: not s["tag"]["here"])
        return s["stack"]
    good = [ntag(n) for n in (1, 2, 3)]
    worn = ntag(9)
    worn.worn = 7
    assert put(good[0], "pass")["next"]["n"] == 2
    assert put(worn, "fail")["next"]["n"] == 2
    assert "https://example.com/1" in put(ntag(8, message=URL), "skip")["slot"]["says"]
    assert put(good[0], "again")["passed"] == 1
    assert put(good[1], "pass")["next"]["n"] == 3
    last = put(good[2], "pass")
    assert last["on"] is False and (last["passed"], last["failed"], last["skipped"]) == (3, 1, 1)
    assert [ndef.words(ndef.decode(ndef.find(bytes(t.mem[16:]))[1])[0])["text"][-4:] for t in good] == ["/one", "/two", "hree"]
    assert [b.book.name_of(tags.hexed(t.uid)) for t in good] == ["A1", "A2", "A3"]
    log = b.book.log_csv(last["id"])
    assert log.count("passed") == 3 and "04:00:00:00:00:09:80" in log


def test_plans_for_a_stack():
    p = rows.Plan("url", {"url": "https://example.com/{n}"}, "count", 5, 5, 3, names="Bin {n}")
    assert [p.item(i)["what"][-3:] for i in range(3)] == ["005", "010", "015"] and p.item(1)["name"] == "Bin 010"
    ids = rows.Plan("ha", {"tag": "{id}"}, "count")
    assert len({ids.item(i)["what"] for i in range(5)}) == 5
    with pytest.raises(rows.RowsError, match="{n}"):
        rows.Plan("url", {"url": "https://example.com/"}, "count")
    table = rows.parse("Größe;Seite\n1;a b\n2;c\n".encode("latin-1"))
    assert table["columns"] == ["Größe", "Seite"]
    with pytest.raises(rows.RowsError, match="no column called other"):
        rows.Plan("url", {"url": "https://example.com/{Seite}/{other}"}, "rows", table=table)
    with pytest.raises(rows.RowsError, match="Tag 1"):
        rows.Plan("url", {"url": "https://example.com/{Seite}"}, "rows", table=table).check()
    for bad in (b"", b"only a header\n", b"a\0b\n1\n", b"x" * 1_100_000, b"a\n" + b"1\n" * 2001):
        with pytest.raises(rows.RowsError):
            rows.parse(bad)
