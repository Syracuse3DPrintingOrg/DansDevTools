"""First-start settings for Raspberry Pi OS and its relatives, in the form each image takes them.

Raspberry Pi's own list says which form that is (init_format):

    cloudinit-rpi, cloudinit   three files for cloud-init in the boot partition: user-data, network-config and
                               meta-data. Raspberry Pi OS since Debian 13 (trixie), and Ubuntu.
    systemd                    a script, firstrun.sh, that the kernel's command line starts once. Raspberry Pi OS
                               up to Debian 12 (bookworm), which the list calls Legacy.

The files are those Raspberry Pi Imager 2.1 writes (its customization_generator.cpp, Apache-2.0): what it learned
about each release, such as `sudo: null` and switching ssh on by a command, is kept as it is.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shlex
import time

HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
USER = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")
KEY = re.compile(r"^(ssh-(rsa|ed25519|dss)|ecdsa-sha2-nistp(256|384|521)|sk-(ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com) [A-Za-z0-9+/]{40,2000}={0,3}( [ -~]{0,200})?$")
ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]{0,30}(/[A-Za-z0-9_+-]{1,30}){0,2}$")
HASH = re.compile(r"^\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}$")
RESERVED = {"root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news", "uucp", "proxy", "www-data", "backup", "list", "irc", "nobody", "sshd", "messagebus"}


class BadSetting(ValueError):
    pass


def _word(v, name: str, most: int) -> str:
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > most or not v.isprintable():
        raise BadSetting(f"The {name} is not right.")
    return v


def check(s: dict) -> dict:
    """The settings as they may be used, or a sentence about what is wrong with them."""
    if not isinstance(s, dict):
        raise BadSetting("The settings are not right.")
    out = {"host": _word(s.get("host"), "host name", 63).strip(), "user": _word(s.get("user"), "user name", 32).strip(), "password": _word(s.get("password"), "password", 128), "hash": _word(s.get("hash"), "password", 200),
           "ssh": s.get("ssh") if s.get("ssh") in ("off", "key", "password") else "off", "ssid": _word(s.get("ssid"), "Wi-Fi name", 32), "wifi": _word(s.get("wifi"), "Wi-Fi password", 64),
           "hidden": s.get("hidden") is True, "country": _word(s.get("country"), "country", 2).upper(), "zone": _word(s.get("zone"), "time zone", 64), "keyboard": _word(s.get("keyboard"), "keyboard", 12).lower()}
    keys = s.get("keys") or ""
    if not isinstance(keys, str) or len(keys) > 20_000:
        raise BadSetting("The SSH key is not right.")
    out["keys"] = [k.strip() for k in keys.splitlines() if k.strip() and not k.strip().startswith("#")]
    if out["host"] and not HOST.match(out["host"]):
        raise BadSetting("A host name has letters, numbers and dashes, up to 63 of them.")
    if out["user"] and (not USER.match(out["user"]) or out["user"] in RESERVED):
        raise BadSetting("A user name begins with a small letter, has small letters, numbers, dashes and underscores, and is not one the system uses itself.")
    if out["hash"] and not HASH.match(out["hash"]):
        raise BadSetting("The password is not right. Type it again.")
    if len(out["keys"]) > 20 or any(not KEY.match(k) for k in out["keys"]):
        raise BadSetting("That is not an SSH public key. One begins with ssh-ed25519 or ssh-rsa, and is the file whose name ends in .pub.")
    if out["ssh"] == "key" and not out["keys"]:
        raise BadSetting("Signing in with a key needs the key. Add it, or choose Password.")
    if out["user"] and not (out["password"] or out["hash"] or out["ssh"] == "key"):
        raise BadSetting("The user needs a password, or a key to sign in with.")
    if (out["password"] or out["hash"] or out["ssh"] != "off") and not out["user"]:
        raise BadSetting("Give the user a name. Nobody can sign in to the new system without one.")
    if out["ssid"] and len(out["ssid"].encode()) > 32:
        raise BadSetting("A Wi-Fi name has up to 32 characters.")
    if out["wifi"] and not (8 <= len(out["wifi"].encode()) <= 63 or re.match(r"^[0-9A-Fa-f]{64}$", out["wifi"])):
        raise BadSetting("A Wi-Fi password has 8 to 63 characters.")
    if out["country"] and not re.match(r"^[A-Z]{2}$", out["country"]):
        raise BadSetting("Choose the country the Wi-Fi is used in.")
    if out["ssid"] and not out["country"]:
        raise BadSetting("Choose the country the Wi-Fi is used in: the radio stays off without it.")
    if out["zone"] and not ZONE.match(out["zone"]):
        raise BadSetting("Choose a time zone from the list.")
    if out["keyboard"] and not re.match(r"^[a-z]{2,10}$", out["keyboard"]):
        raise BadSetting("Choose a keyboard from the list.")
    return out


# Passwords --------------------------------------------------------------------------------------------

ALPHABET = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def crypt(password: str, salt: str = "") -> str:
    """SHA-512 crypt ($6$), which every Linux of the last fifteen years signs in with. Python has no crypt any more."""
    key, salt = password.encode(), (salt or "".join(secrets.choice(ALPHABET) for _ in range(16)))[:16]
    s, h = salt.encode(), hashlib.sha512
    b = h(key + s + key).digest()
    a = h(key + s + (b * (len(key) // 64 + 1))[:len(key)])
    n = len(key)
    while n:
        a.update(b if n & 1 else key)
        n >>= 1
    a = a.digest()
    p = (h(key * len(key)).digest() * (len(key) // 64 + 1))[:len(key)]
    q = (h(s * (16 + a[0])).digest() * (len(s) // 64 + 1))[:len(s)]
    for i in range(5000):
        c = h(p if i & 1 else a)
        if i % 3:
            c.update(q)
        if i % 7:
            c.update(p)
        c.update(a if i & 1 else p)
        a = c.digest()
    out = ""
    x, y, z = 0, 21, 42
    for _ in range(21):
        v = a[x] << 16 | a[y] << 8 | a[z]
        for _ in range(4):
            out += ALPHABET[v & 63]
            v >>= 6
        x, y, z = y + 1, z + 1, x + 1
    v = a[63]
    return f"$6${salt}${out}{ALPHABET[v & 63]}{ALPHABET[v >> 6]}"


# The files ----------------------------------------------------------------------------------------------

def _q(text: str) -> str:
    """A YAML string in double quotes. JSON's are the same, and what JSON leaves alone and YAML does not cannot get this far."""
    return json.dumps(text, ensure_ascii=False)


def _key_file(text: str) -> str:
    """As NetworkManager's files want it, which undo these again."""
    text = text.replace("\\", "\\\\").replace("\t", "\\t")
    return "\\s" + text[1:] if text.startswith(" ") else text


def files(s: dict, form: str) -> dict:
    """{"files": {name: text}, "cmdline": what is added to the kernel's command line}, from checked settings."""
    hashed = crypt(s["password"]) if s["password"] else s["hash"]
    region = f" cfg80211.ieee80211_regdom={s['country']}" if s["country"] else ""
    if form == "systemd":
        return {"files": {"firstrun.sh": _script(s, hashed)}, "cmdline": f"{region} systemd.run=/boot/firstrun.sh systemd.run_success_action=reboot systemd.unit=kernel-command-line.target"}
    if form not in ("cloudinit", "cloudinit-rpi"):
        raise BadSetting("This image does not take settings.")
    ident = f"rpi-imager-{time.time_ns() // 1_000_000}"
    out = {"meta-data": f"instance-id: {ident}\n", "user-data": _user_data(s, hashed)}
    if s["ssid"]:
        out["network-config"] = _network(s)
    return {"files": out, "cmdline": f"{region} ds=nocloud;i={ident}"}


def _user_data(s: dict, hashed: str) -> str:
    y = ["#cloud-config", "manage_resolv_conf: false", ""]
    if s["host"]:
        y += [f"hostname: {_q(s['host'])}", "manage_etc_hosts: true", "packages:", "- avahi-daemon", "apt:", "  preserve_sources_list: true", "  conf: |", "    Acquire {", '      Check-Date "false";', "    };"]
    if s["zone"]:
        y.append(f"timezone: {_q(s['zone'])}")
    if s["keyboard"]:
        y += ["keyboard:", "  model: pc105", f"  layout: {_q(s['keyboard'])}"]
    if s["user"]:
        y += ["user:", f"  name: {_q(s['user'])}", "  shell: /bin/bash"]
        y += ["  lock_passwd: false", f"  passwd: {_q(hashed)}"] if hashed else ["  lock_passwd: true"]
        if s["ssh"] != "off" and s["keys"]:
            y += ["  ssh_authorized_keys:", *(f"    - {_q(k)}" for k in s["keys"])]
        # Without a password there would be no way to use sudo at all.
        y.append("  sudo: null" if hashed else "  sudo: ALL=(ALL) NOPASSWD:ALL")
    if s["ssh"] != "off":
        y.append(f"ssh_pwauth: {'true' if s['ssh'] == 'password' else 'false'}")
    commands = []
    if s["ssh"] != "off":
        commands.append("  - [ systemctl, enable, --now, ssh ]")
    if s["country"] and not s["ssid"]:
        commands += ["  - [ rfkill, unblock, wifi ]", '  - [ sh, -c, "for f in /var/lib/systemd/rfkill/*:wlan; do echo 0 > \\"$f\\"; done" ]']
    return "\n".join(y + (["runcmd:", *commands] if commands else [])) + "\n"


def _network(s: dict) -> str:
    y = ["network:", "  version: 2", "  ethernets:", "    eth0:", "      dhcp4: true", "      dhcp6: true", "      optional: true", "  wifis:", "    wlan0:", "      dhcp4: true",
         f"      regulatory-domain: {_q(s['country'])}", "      access-points:", f"        {_q(s['ssid'])}:"]
    if s["hidden"]:
        y.append("          hidden: true")
    y += [f"          password: {_q(s['wifi'])}"] if s["wifi"] else ["          auth:", "            key-management: none"]
    return "\n".join([*y, "      optional: true"]) + "\n"


def _script(s: dict, hashed: str) -> str:
    q, custom = shlex.quote, "/usr/lib/raspberrypi-sys-mods/imager_custom"
    x = ["#!/bin/sh", "", "set +e", ""]
    if s["host"]:
        x += ["CURRENT_HOSTNAME=$(cat /etc/hostname | tr -d \" \\t\\n\\r\")", f"if [ -f {custom} ]; then", f"   {custom} set_hostname {q(s['host'])}", "else", f"   echo {q(s['host'])} >/etc/hostname",
              f"   sed -i \"s/127.0.1.1.*$CURRENT_HOSTNAME/127.0.1.1\\t{s['host']}/g\" /etc/hosts", "fi"]
    x += ["FIRSTUSER=$(getent passwd 1000 | cut -d: -f1)", "FIRSTUSERHOME=$(getent passwd 1000 | cut -d: -f6)"]
    if s["ssh"] == "key":
        x += [f"if [ -f {custom} ]; then", f"   {custom} enable_ssh -k {' '.join(q(k) for k in s['keys'])}", "else", '   install -o "$FIRSTUSER" -m 700 -d "$FIRSTUSERHOME/.ssh"',
              f"   printf '%s\\n' {' '.join(q(k) for k in s['keys'])} >\"$FIRSTUSERHOME/.ssh/authorized_keys\"", '   chown "$FIRSTUSER:$FIRSTUSER" "$FIRSTUSERHOME/.ssh/authorized_keys"', '   chmod 600 "$FIRSTUSERHOME/.ssh/authorized_keys"',
              "   echo 'PasswordAuthentication no' >>/etc/ssh/sshd_config", "   systemctl enable ssh", "fi"]
    elif s["ssh"] == "password":
        x += [f"if [ -f {custom} ]; then", f"   {custom} enable_ssh", "else", "   systemctl enable ssh", "fi"]
    if s["user"]:
        user = s["user"]
        x += ["if [ -f /usr/lib/userconf-pi/userconf ]; then", f"   /usr/lib/userconf-pi/userconf {q(user)} {q(hashed)}", "else"]
        if hashed:
            x.append(f"   echo \"$FIRSTUSER:\"{q(hashed)} | chpasswd -e")
        x += [f"   if [ \"$FIRSTUSER\" != {q(user)} ]; then", f"      usermod -l {q(user)} \"$FIRSTUSER\"", f"      usermod -m -d /home/{user} {q(user)}", f"      groupmod -n {q(user)} \"$FIRSTUSER\"",
              '      if grep -q "^autologin-user=" /etc/lightdm/lightdm.conf ; then', f"         sed /etc/lightdm/lightdm.conf -i -e \"s/^autologin-user=.*/autologin-user={user}/\"", "      fi",
              "      if [ -f /etc/systemd/system/getty@tty1.service.d/autologin.conf ]; then", f"         sed /etc/systemd/system/getty@tty1.service.d/autologin.conf -i -e \"s/$FIRSTUSER/{user}/\"", "      fi",
              "      if [ -f /etc/sudoers.d/010_pi-nopasswd ]; then", f"         sed -i \"s/^$FIRSTUSER /{user} /\" /etc/sudoers.d/010_pi-nopasswd", "      fi", "   fi", "fi"]
    if s["ssid"]:
        raw = bool(re.match(r"^[0-9A-Fa-f]{64}$", s["wifi"]))
        x += [f"if [ -f {custom} ]; then", f"   IMAGER_WLAN_PASS={q(s['wifi'])}"]
        if _key_file(s["wifi"]) != s["wifi"]:
            # Later versions of imager_custom paste the password into NetworkManager's file as it is.
            x.append(f"   if grep -qF 'psk=${{PASS}}' {custom}; then IMAGER_WLAN_PASS={q(_key_file(s['wifi']))}; fi")
        x += [f"   {custom} set_wlan {'-h ' if s['hidden'] else ''}{'-p ' if s['wifi'] and not raw else ''}{q(s['ssid'])} \"$IMAGER_WLAN_PASS\" {q(s['country'])}", "else",
              "cat >/etc/wpa_supplicant/wpa_supplicant.conf <<'WPAEOF'", f"country={s['country']}", "ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev", "ap_scan=1", "", "update_config=1", "network={",
              *(["\tscan_ssid=1"] if s["hidden"] else []), f"\tssid={s['ssid'].encode().hex()}", *([f"\tpsk={s['wifi']}" if raw else f"\tpsk=\"{s['wifi']}\""] if s["wifi"] else ["\tkey_mgmt=NONE"]), "}", "WPAEOF",
              "   chmod 600 /etc/wpa_supplicant/wpa_supplicant.conf", "   rfkill unblock wifi", "   for filename in /var/lib/systemd/rfkill/*:wlan ; do", "       echo 0 > $filename", "   done", "fi"]
    elif s["country"]:
        x += ["rfkill unblock wifi", "for filename in /var/lib/systemd/rfkill/*:wlan ; do", "  echo 0 > $filename", "done"]
    if s["keyboard"] or s["zone"]:
        x += [f"if [ -f {custom} ]; then", *([f"   {custom} set_keymap {q(s['keyboard'])}"] if s["keyboard"] else []), *([f"   {custom} set_timezone {q(s['zone'])}"] if s["zone"] else []), "else"]
        if s["zone"]:
            x += ["   rm -f /etc/localtime", f"   echo {q(s['zone'])} >/etc/timezone", "   dpkg-reconfigure -f noninteractive tzdata"]
        if s["keyboard"]:
            x += ["cat >/etc/default/keyboard <<'KBEOF'", 'XKBMODEL="pc105"', f'XKBLAYOUT="{s["keyboard"]}"', 'XKBVARIANT=""', 'XKBOPTIONS=""', "", "KBEOF", "   dpkg-reconfigure -f noninteractive keyboard-configuration"]
        x.append("fi")
    return "\n".join([*x, "rm -f /boot/firstrun.sh", "sed -i 's| systemd.run.*||g' /boot/cmdline.txt", "exit 0"]) + "\n"


def guess(name: str) -> str:
    """How an image that came without a list takes its settings, from its name. "" when that cannot be told."""
    low = name.lower()
    if "raspios" in low or "raspbian" in low:
        if any(w in low for w in ("trixie", "forky", "duke")):
            return "cloudinit-rpi"
        if any(w in low for w in ("bookworm", "bullseye", "buster")):
            return "systemd"
    if "ubuntu" in low and "raspi" in low and "server" in low:
        return "cloudinit"
    return ""
