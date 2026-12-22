"""Requests to public services: a fixed list of hosts, a time limit, a size limit and one plain name.

Nothing here knows where the device is. A caller that has to name a place rounds
it first (geo.rounded).
"""

from __future__ import annotations

import email.utils
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import __version__

log = logging.getLogger("map")
AGENT = f"ddt-map/{__version__} (offline map for a test bench)"
HOSTS = {
    "build-metadata.protomaps.dev", "build.protomaps.com",
    "data.fcc.gov", "transition.fcc.gov",
    "www.weather.gov", "api.weather.gov", "services.swpc.noaa.gov",
    "api.adsb.lol", "earthquake.usgs.gov", "celestrak.org",
    "mesonet.agron.iastate.edu", "api.rainviewer.com", "tilecache.rainviewer.com",
    "api.open-meteo.com",
}


class NetError(Exception):
    """A sentence for the screen. wait is how many seconds the service asked to be left alone."""

    def __init__(self, says: str, status: int = 0, wait: float = 0) -> None:
        super().__init__(says)
        self.status, self.wait = status, wait


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"user-agent": AGENT}, timeout=httpx.Timeout(20, connect=6),
                             follow_redirects=False, transport=transport)


def allowed(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise NetError("That address is not one this tool uses.")
    return url


def _wait(value: str | None) -> float:
    if not value:
        return 0
    if value.isascii() and value.isdigit():
        return min(86400.0, float(value[:6]))
    try:
        return max(0.0, min(86400.0, email.utils.parsedate_to_datetime(value).timestamp() - time.time()))
    except (TypeError, ValueError):
        return 0


def problem(name: str, status: int) -> str:
    if status in (301, 302, 307, 308) or status in (500, 502, 503, 504):
        return f"{name} is down for now. The tool tries again later."
    if status == 429:
        return f"{name} asked for a pause. The tool tries again later."
    if status in (403, 404, 410):
        return f"{name} did not have what was asked for. It may have changed how it works."
    return f"{name} answered with error {status}."


async def get(http: httpx.AsyncClient, name: str, url: str, params: dict | None = None, *, limit: int = 8_000_000,
              timeout: float = 20, headers: dict | None = None) -> bytes:
    """The body of a page. Raises NetError with a sentence naming the service."""
    allowed(url)
    try:
        async with http.stream("GET", url, params=params, timeout=timeout, headers=headers) as r:
            if r.status_code not in (200, 206):
                raise NetError(problem(name, r.status_code), r.status_code, _wait(r.headers.get("retry-after")))
            parts, size = [], 0
            async for part in r.aiter_bytes():
                size += len(part)
                if size > limit:
                    raise NetError(f"{name} sent more than expected, so it was not used.")
                parts.append(part)
            return b"".join(parts)
    except httpx.TimeoutException:
        raise NetError(f"{name} took too long to answer.") from None
    except httpx.HTTPError:
        raise NetError(f"{name} cannot be reached. Check that the device is online.") from None


async def get_json(http: httpx.AsyncClient, name: str, url: str, params: dict | None = None, **more):
    data = await get(http, name, url, params, **more)
    try:
        return json.loads(data)
    except ValueError:
        raise NetError(f"{name} sent something that could not be read.") from None


def write(path: Path, data: bytes) -> None:
    """Replace a file whole, so a power cut leaves the old one or the new one."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
