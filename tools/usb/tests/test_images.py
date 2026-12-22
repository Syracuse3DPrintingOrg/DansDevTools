"""First-start settings, the lists, and downloads."""

import hashlib
import io
import json
import lzma
import subprocess
import time
import urllib.error

import pytest
import yaml

from usb_drives import firstboot, lists
from usb_drives.firstboot import BadSetting
from usb_drives.shelf import Shelf, ShelfError, clean
from usb_drives.store import Store

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMadeUpKeyForTheTestsOnlyMadeUpKeyForTheTest me@example.com"
FULL = {"host": "garage-pi", "user": "sam", "password": "correct horse", "ssh": "key", "keys": KEY, "ssid": "Work \"shop\" \\ ü", "wifi": "pass: 'word' \"$(x)\" \\", "country": "us", "zone": "America/New_York", "keyboard": "us", "hidden": True}


# First start --------------------------------------------------------------------------------------

def test_the_password_hash_is_the_one_linux_makes():
    # From openssl passwd -6.
    assert firstboot.crypt("Hello world!", "saltstring") == "$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJuesI68u4OTLiBFdcbYEdFCoEOfaS35inz1"
    assert firstboot.crypt("a" * 70, "x") == "$6$x$xPhKewFgSVKWqxLGd6.VqJLwTNS6Y1TL9TDH9Ldr5gnwLihuiUW06wVa8IsncuJUiPG7.lhQN.7VHZQHE5fTr."
    assert firstboot.crypt("a") != firstboot.crypt("a") and firstboot.HASH.match(firstboot.crypt("a"))


def test_cloud_init_files_say_what_was_set():
    made = firstboot.files(firstboot.check(FULL), "cloudinit-rpi")
    user, net = yaml.safe_load(made["files"]["user-data"]), yaml.safe_load(made["files"]["network-config"])
    assert made["files"]["user-data"].startswith("#cloud-config\n")
    assert user["hostname"] == "garage-pi" and user["timezone"] == "America/New_York" and user["user"]["name"] == "sam" and user["ssh_pwauth"] is False
    assert user["user"]["ssh_authorized_keys"] == [KEY] and user["user"]["passwd"].startswith("$6$") and user["user"]["sudo"] is None and ["systemctl", "enable", "--now", "ssh"] in user["runcmd"]
    ap = net["network"]["wifis"]["wlan0"]
    assert ap["access-points"] == {FULL["ssid"]: {"hidden": True, "password": FULL["wifi"]}} and ap["regulatory-domain"] == "US" and net["network"]["ethernets"]["eth0"]["dhcp4"] is True
    ident = yaml.safe_load(made["files"]["meta-data"])["instance-id"]
    assert made["cmdline"] == f" cfg80211.ieee80211_regdom=US ds=nocloud;i={ident}"


def test_an_open_network_and_no_user():
    made = firstboot.files(firstboot.check({"ssid": "Cafe", "country": "DE"}), "cloudinit")
    assert yaml.safe_load(made["files"]["network-config"])["network"]["wifis"]["wlan0"]["access-points"]["Cafe"] == {"auth": {"key-management": "none"}}
    assert "user" not in yaml.safe_load(made["files"]["user-data"])
    assert "network-config" not in firstboot.files(firstboot.check({"host": "a"}), "cloudinit")["files"]


def test_the_script_for_older_images_is_sound_and_keeps_what_was_typed_out_of_the_shell(tmp_path):
    made = firstboot.files(firstboot.check(FULL), "systemd")
    text = made["files"]["firstrun.sh"]
    assert made["cmdline"].startswith(" cfg80211.ieee80211_regdom=US systemd.run=/boot/firstrun.sh systemd.run_success_action=reboot ")
    assert subprocess.run(["sh", "-n"], input=text, text=True, capture_output=True).returncode == 0
    # Run the line that sets the Wi-Fi with a stand-in for imager_custom, and see what reaches it.
    fake = tmp_path / "custom"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    start = text.index("if [ -f /usr/lib/raspberrypi-sys-mods/imager_custom ]; then\n   IMAGER_WLAN_PASS")
    got = subprocess.run(["sh"], input=text[start:text.index("else", start)].replace("/usr/lib/raspberrypi-sys-mods/imager_custom", str(fake)) + "fi\n", text=True, capture_output=True).stdout.splitlines()
    assert got == ["set_wlan", "-h", "-p", FULL["ssid"], FULL["wifi"], "US"]
    assert text.endswith("sed -i 's| systemd.run.*||g' /boot/cmdline.txt\nexit 0\n")


@pytest.mark.parametrize("change,says", [
    ({"host": "a b"}, "host name"), ({"host": "x\nruncmd: [reboot]"}, "host name"), ({"user": "root"}, "user name"), ({"user": "Sam"}, "user name"), ({"user": "a`id`"}, "user name"), ({"password": "", "ssh": "password"}, "password"),
    ({"keys": "hello"}, "public key"), ({"keys": KEY + "\ncommand=\"x\" " + KEY}, "public key"), ({"keys": ""}, "needs the key"), ({"wifi": "short"}, "8 to 63"), ({"country": ""}, "country"), ({"country": "U$"}, "country"), ({"zone": "../etc"}, "time zone"),
    ({"keyboard": "us'"}, "keyboard"), ({"ssid": "x" * 40}, "Wi-Fi name"), ({"user": ""}, "a name"), ({"hash": "$6$x$y"}, "password"), ({"host": 7}, "host name")])
def test_wrong_settings_get_a_sentence(change, says):
    with pytest.raises(BadSetting, match=says):
        firstboot.check({**FULL, **change})


def test_images_that_take_no_settings():
    with pytest.raises(BadSetting):
        firstboot.files(firstboot.check({"host": "a"}), "")
    assert firstboot.guess("2026-12-22-raspios-trixie-arm64.img.xz") == "cloudinit-rpi" and firstboot.guess("2024-07-04-raspios-bookworm-armhf.img.xz") == "systemd" and firstboot.guess("haos_rpi4.img.xz") == ""


# The lists ---------------------------------------------------------------------------------------------

SHA = "ab" * 32


def test_the_raspberry_pi_list_is_read_and_what_cannot_be_checked_is_left_out():
    item = {"name": "Raspberry Pi OS (64-bit)", "description": "d", "url": "https://downloads.example.com/a.img.xz", "extract_size": 9, "extract_sha256": SHA, "image_download_size": 5, "release_date": "2026-12-22", "init_format": "cloudinit-rpi", "devices": ["pi4-64bit"]}
    data = {"os_list": [item, {"name": "Other", "subitems": [{**item, "name": "No sum", "extract_sha256": None}, {**item, "name": "bz2", "url": "https://x.example.com/a.bz2"}, {**item, "name": "Here", "url": "http://127.0.0.1/a.img"}, {**item, "name": "File", "url": "file:///etc/a.img"},
                                                             {**item, "name": "Local", "url": "http://localhost/a.img"}, {**item, "name": "<b>Odd\x07", "init_format": "evil", "image_download_size": "x", "release_date": 5}, 7, {"name": 3}]}]}
    got = lists.raspberry(data)
    assert [r["name"] for r in got] == ["Raspberry Pi OS (64-bit)", "<b>Odd"]
    assert got[0]["first"] and got[0]["plain_sha256"] == SHA and got[0]["sha256"] == "" and got[1]["init"] == "" and got[1]["packed"] is None and got[1]["group"] == "Other"


def test_the_other_lists():
    pages = {lists.HA_VERSIONS: json.dumps({"hassos": {"green": "18.4", "generic-x86-64": "18.4", "odroid-n2": "../x"}}), lists.HA_RELEASE.format("18.4"): json.dumps({"published_at": "2026-10-27T12:42:15Z", "assets": [{"name": "haos_green-18.4.img.xz", "size": 5, "digest": f"sha256:{SHA}", "browser_download_url": "https://github.com/x/haos_green-18.4.img.xz"}]}),
             lists.DEBIAN.format("amd64") + "SHA256SUMS": f"{SHA}  debian-13.8.0-amd64-netinst.iso\n{SHA}  debian-edu-13.8.0-amd64-netinst.iso\n", lists.DEBIAN.format("arm64") + "SHA256SUMS": "nothing",
             lists.UBUNTU_LTS: "Dist: noble\nVersion: 24.04.5 LTS\nDist: resolute\n", lists.UBUNTU.format("resolute") + "SHA256SUMS": f"{SHA} *ubuntu-26.04-live-server-amd64.iso\n{SHA} *ubuntu-26.04.1-live-server-amd64.iso\n"}

    def get(url):
        return pages[url].encode()
    assert [r["name"] for r in lists.home_assistant(get)] == ["Home Assistant OS 18.4, Home Assistant Green"]
    assert [r["name"] for r in lists.debian(get)] == ["Debian 13.8 installer, PC (x86-64)"]
    assert [r["name"] for r in lists.ubuntu(get)] == ["Ubuntu Server 26.04.1 LTS installer, PC (x86-64)"]


def wait(what, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return
        time.sleep(0.01)
    raise AssertionError("it never came")


def test_lists_stay_when_the_network_goes(tmp_path):
    row = lists.row("A", "", "g", "https://x.example.com/a.img", sha=SHA)
    one = lists.Lists(tmp_path / "l.json", sources={"X": lambda get: [row], "Y": lambda get: [][1]} | {"Y": lambda get: (_ for _ in ()).throw(OSError())})
    one.refresh()
    wait(lambda: one.read)
    wait(lambda: not one.busy.locked())
    assert len(one.view()["items"]) == 1 and "Y" in one.why

    def down(get):
        raise OSError("no route")
    two = lists.Lists(tmp_path / "l.json", sources={"X": down})
    assert len(two.view()["items"]) == 1
    two.refresh()       # not a day old: nothing is asked
    assert not two.busy.locked()
    two.refresh(True)
    wait(lambda: two.why)
    assert "internet" in two.why and len(two.view()["items"]) == 1


# Downloads -------------------------------------------------------------------------------------------------

PLAIN = b"image " * 400_000
PACKED = lzma.compress(PLAIN, preset=0) + b""


class Web:
    """A server that can drop the connection, ignore a range, or send something else."""

    def __init__(self, data=PACKED, drops=0, ranges=True, code=0):
        self.data, self.drops, self.ranges, self.code, self.asked = data, drops, ranges, code, []

    def open(self, url, start=0):
        self.asked.append(start)
        if self.code:
            raise urllib.error.HTTPError(url, self.code, "x", {}, None)
        start = start if self.ranges else 0
        body, cut = self.data[start:], self.drops > 0
        self.drops -= 1

        class Answer(io.BytesIO):
            status = 206 if start else 200
            headers = {"Content-Length": str(len(body))}

            def read(self, n=-1):
                if cut and self.tell() > len(body) // 3:
                    raise ConnectionResetError
                return super().read(200)
        return Answer(body)


def item(**more):
    return {"name": "An Image", "url": "https://x.example.com/dir/an%20image.img.xz", "packed": len(PACKED), "size": len(PLAIN), "sha256": hashlib.sha256(PACKED).hexdigest(), "plain_sha256": "", "init": "systemd", "group": "G", **more}


@pytest.fixture
def shelf(tmp_path):
    def make(web):
        return Shelf(tmp_path / "images", Store(":memory:"), web.open)
    return make


def fetched(s, it):
    d = s.fetch(it)
    assert d.over.wait(20)
    return d


def test_a_download_is_kept_once_its_checksum_is_right(shelf):
    s = shelf(Web())
    d = fetched(s, item())
    assert d.state == "done", d.says
    (row,) = s.items()
    assert (row["name"], row["title"], row["init"], row["checked"], row["size"]) == ("an image.img.xz", "An Image", "systemd", True, len(PLAIN))
    with pytest.raises(ShelfError, match="already"):
        s.fetch(item())


def test_only_the_unpacked_sum_is_published(shelf):
    s = shelf(Web())
    assert fetched(s, item(sha256="", plain_sha256=hashlib.sha256(PLAIN).hexdigest())).state == "done"
    s.delete("an image.img.xz")
    d = fetched(s, item(sha256="", plain_sha256=SHA))
    assert d.state == "failed" and "checksum" in d.says and s.items() == []


def test_a_wrong_download_is_thrown_away(shelf):
    s = shelf(Web(PACKED[:-1] + b"x"))
    d = fetched(s, item())
    assert d.state == "failed" and "checksum" in d.says and list(s.folder.iterdir()) == []


@pytest.mark.parametrize("ranges", [True, False])
def test_a_dropped_connection_carries_on(shelf, monkeypatch, ranges):
    web = Web(drops=2, ranges=ranges)
    s = shelf(web)
    monkeypatch.setattr("usb_drives.shelf.min", lambda *a: 0.01, raising=False)
    d = fetched(s, item())
    assert d.state == "done" and len(web.asked) == 3 and web.asked[1] > 0


def test_a_file_that_is_gone_and_a_device_that_is_full(shelf, monkeypatch):
    s = shelf(Web(code=404))
    assert "not have this file" in fetched(s, item()).says
    monkeypatch.setattr(s, "free", lambda: 10)
    with pytest.raises(ShelfError, match="room"):
        s.fetch(item())


def test_stopping_a_download_leaves_nothing(shelf):
    s = shelf(Web(PACKED * 50))
    d = s.fetch(item(packed=len(PACKED) * 50))
    d.cancel.set()
    assert d.over.wait(5) and d.state == "stopped" and list(s.folder.iterdir()) == []


@pytest.mark.parametrize("name", ["notes.txt", "", "...", "/", "a.img.exe"])
def test_only_images_are_kept(name):
    with pytest.raises(ShelfError):
        clean(name)
    assert clean("C:\\x\\My Card (1).img.gz") == "My Card (1).img.gz" and clean("../../etc/a.img") == "a.img"
