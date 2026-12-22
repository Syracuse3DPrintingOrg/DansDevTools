"""The login the console uses on a device: ddt-deploy, with the console's key and nothing else.

Installing a tool takes root (packages, units, users), so this login may use sudo
without a password. It has no password of its own, so the key is the only way in.
Nobody's own account is changed. Standard library only.
"""

from __future__ import annotations

import re
import shlex

USER = "ddt-deploy"
HOME = f"/var/lib/{USER}"
SUDOERS = f"/etc/sudoers.d/{USER}"
KEY = re.compile(r"^(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa) [A-Za-z0-9+/=]{40,1000}(?: [A-Za-z0-9@._-]{1,80})?$")


def script(public_key: str, only_here: bool = False) -> str:
    """The commands, run as root on the device. Running them again puts a new key in place of the old one."""
    if not KEY.match(public_key):
        raise ValueError("not a public key")
    line = ('from="127.0.0.1,::1" ' if only_here else "") + public_key
    return f"""set -e
id {USER} >/dev/null 2>&1 || useradd --system --create-home --home-dir {HOME} --shell /bin/bash {USER}
usermod -p '*' {USER}
install -d -m 700 -o {USER} -g {USER} {HOME}/.ssh
echo {shlex.quote(line)} > {HOME}/.ssh/authorized_keys
chown {USER}: {HOME}/.ssh/authorized_keys
chmod 600 {HOME}/.ssh/authorized_keys
echo "{USER} ALL=(ALL) NOPASSWD: ALL" > {SUDOERS}
chmod 440 {SUDOERS}
"""


def undo() -> str:
    return f"sudo rm -f {SUDOERS} && sudo userdel -r {USER}"


def paste(public_key: str) -> str:
    """The same as one command to paste into a terminal on the device."""
    return "sudo bash <<'DDT'\n" + script(public_key) + "echo Ready for DDT\nDDT"
