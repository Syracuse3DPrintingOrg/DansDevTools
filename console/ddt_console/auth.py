"""Who may use the console.

DDT_AUTH says how people sign in:

password   (the default) one password, set on the machine the console runs on with
           `python -m ddt_console password`. Until there is one, nobody gets in, so
           nobody else on the network can be first.
proxy      a sign-in proxy in front of the console has already asked. The console
           believes its Remote-User and Remote-Email headers, so its port must be
           reachable from that proxy only.

The machine API (/ddt/api/v1/) checks its own key in both.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time

from . import db
from .config import get_settings

COOKIE = "ddt_session"
DAYS = 30
SHORTEST = 10
LONGEST = 200
TRIES, WINDOW = 10, 15 * 60
OPEN = ("/ddt/healthz", "/ddt/login")
OPEN_UNDER = ("/ddt/static/", "/ddt/api/v1/")
N, R, P = 2 ** 15, 8, 1

_failed: dict[str, list[float]] = {}
_guard = threading.Lock()
_hashing = threading.BoundedSemaphore(2)    # each takes 32 MB for a moment


class Refused(ValueError):
    pass


def by_password() -> bool:
    return get_settings().auth == "password"


def is_open(path: str) -> bool:
    return path in OPEN or path.startswith(OPEN_UNDER)


# The password -----------------------------------------------------------------------

def _hash(password: str, salt: bytes) -> bytes:
    with _hashing:
        return hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, maxmem=64 * 1024 * 1024, dklen=32)


def password_set() -> bool:
    with db.session() as conn:
        return bool(db.setting(conn, "password"))


def set_password(password: str) -> None:
    """Save a new password. Every browser that is signed in has to sign in again."""
    if not SHORTEST <= len(password) <= LONGEST:
        raise Refused(f"The password needs {SHORTEST} to {LONGEST} characters")
    salt = os.urandom(16)
    line = f"scrypt${salt.hex()}${_hash(password, salt).hex()}"
    with db.session() as conn:
        db.save_setting(conn, "password", line)
        conn.execute("DELETE FROM sessions")


def _right(password: str) -> bool:
    with db.session() as conn:
        line = db.setting(conn, "password")
    if not line or len(password) > LONGEST:
        return False
    _, salt, want = line.split("$")
    return hmac.compare_digest(_hash(password, bytes.fromhex(salt)).hex(), want)


def check_password(password: str, peer: str) -> None:
    """Raises Refused. Ten wrong ones from one address in a quarter of an hour, and it has to wait."""
    at = time.monotonic()
    with _guard:
        recent = [t for t in _failed.get(peer, []) if at - t < WINDOW]
        if len(recent) >= TRIES:
            raise Refused("Too many wrong passwords from this address. Try again in a quarter of an hour.")
        # Counted before it is checked, so tries sent side by side are counted too.
        _failed[peer] = [*recent, at]
        if len(_failed) > 5000:
            _failed.pop(next(iter(_failed)))
    if not _right(password):
        raise Refused("That password is not right.")
    with _guard:
        _failed.pop(peer, None)


# Sessions -----------------------------------------------------------------------------

def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session() -> str:
    token = secrets.token_urlsafe(32)
    with db.session() as conn:
        conn.execute("DELETE FROM sessions WHERE expires < ?", (int(time.time()),))
        conn.execute("INSERT INTO sessions (digest, expires) VALUES (?, ?)", (_digest(token), int(time.time()) + DAYS * 86400))
    return token


def end_session(token: str) -> None:
    with db.session() as conn:
        conn.execute("DELETE FROM sessions WHERE digest=?", (_digest(token),))


def end_every_session() -> None:
    with db.session() as conn:
        conn.execute("DELETE FROM sessions")


def signed_in(cookies) -> bool:
    if not by_password():
        return True
    token = cookies.get(COOKIE, "")
    if not token or len(token) > 100:
        return False
    with db.session() as conn:
        return conn.execute("SELECT 1 FROM sessions WHERE digest=? AND expires > ?", (_digest(token), int(time.time()))).fetchone() is not None
