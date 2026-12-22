"""Small pieces every built-in tool's web app needs: key checks, secrets and the origin guard.

The page for people has no sign-in: it is for the bench LAN, or opened
through the DDT console's SSO. Anything for machines (an MCP endpoint, the
/api/v1/ routes) takes a bearer key, of which the device keeps only the
SHA-256 (/etc/ddt/<tool>.keyhash, written by `ddt fly` from DDT_TOOL_KEY).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path

from .gate import etc_dir

SECRET = re.compile(r"^[a-z][a-z0-9-]{0,30}$")

# The touch kit every tool's device screen uses (touch.css, touch.js). A tool
# serves it at /static/touch/, mounted before its own /static so that one does
# not catch it: app.mount("/static/touch", StaticFiles(directory=TOUCH)).
TOUCH = Path(__file__).parent / "touch"


def key_hash(tool: str) -> str:
    env = os.environ.get("DDT_KEY_SHA256", "").strip().lower()
    if env:
        return env
    try:
        return (etc_dir() / f"{tool}.keyhash").read_text().strip().lower()[:64]
    except OSError:
        return ""


def key_ok(tool: str, authorization: str | None) -> bool | None:
    """None when no key is set (machine routes then answer 503), else whether the bearer key matches."""
    expected = key_hash(tool)
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return False
    return hmac.compare_digest(hashlib.sha256(token.strip().encode()).hexdigest(), expected)


def secret(tool: str, name: str) -> str:
    """One of the tool's secrets, from /etc/ddt/<tool>.<name> (written by `ddt secret`). Empty if missing."""
    if not SECRET.match(name):
        return ""
    path = Path(os.environ.get(f"DDT_SECRET_{name.upper().replace('-', '_')}_FILE", "")) \
        if os.environ.get(f"DDT_SECRET_{name.upper().replace('-', '_')}_FILE") else etc_dir() / f"{tool}.{name}"
    try:
        return path.read_text().strip()[:8192]
    except OSError:
        return ""


def same_origin(method: str, origin: str | None, host: str | None) -> bool:
    """A state-changing request from another site's page is refused: its Origin must match the Host."""
    if method in ("GET", "HEAD", "OPTIONS") or not origin:
        return True
    bare = re.sub(r"^https?://", "", origin).rstrip("/")
    return bool(host) and bare == host


def page(html: str, cookies, theme, desk: bool = False) -> str:
    """Put UIBroker's theme attributes on a static page's <html>, from the theme cookies.

    desk=True serves a touch kit page for a computer: the same screens, laid out by desk.css.
    A tool gives that at "/" and the device's own screen at "/panel".
    """
    mark = " data-dt-desk" if desk else ""
    html = html.replace('<html lang="en">', f"<html {theme.html_attrs(cookies)}{mark}>", 1)
    if desk:
        html = html.replace(", maximum-scale=1, user-scalable=no", "", 1)
        html = html.replace("</head>", '<link rel="stylesheet" href="/static/touch/desk.css?v=__V__">\n</head>', 1)
    return html.replace('<meta name="color-scheme" content="light dark">',
                        f'<meta name="color-scheme" content="{theme.color_scheme(cookies)}">', 1)
