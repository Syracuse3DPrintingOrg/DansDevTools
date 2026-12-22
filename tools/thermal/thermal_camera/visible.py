"""An ordinary photo whose outlines are laid over the thermal picture, and where it can come from.

The outlines are found and drawn by the page. Here the photo is only kept, checked and fetched: from the device's Files,
from a file sent by a browser, or from the Inspection Camera, once or again every few seconds.

Who may see that camera is decided on the device (its app.Door). A picture from it is not a way round that: whoever may
not look there gets none of it here, neither now nor from a kept picture (may_look)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MOST_BYTES = 12 * 1024 * 1024
LAUNCHER = "http://127.0.0.1:8700"

CAMERA = "http://127.0.0.1:8890"          # the Inspection Camera


class PhotoError(ValueError):
    pass


def picture_type(data: bytes) -> str:
    """image/jpeg or image/png by what the bytes are, or "". Nothing else is taken."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return ""


def check(data: bytes) -> bytes:
    if len(data) > MOST_BYTES:
        raise PhotoError("That photo is over 12 MB. Use a smaller one.")
    if not picture_type(data):
        raise PhotoError("That is not a JPEG or PNG photo.")
    return data


def fetch(url: str, timeout: float = 4.0, says: str = "The device's Files do not answer. Try again in a moment.") -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as answer:       # only addresses on this device, built below
            return answer.read(MOST_BYTES + 1)
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read(4000)).get("detail")
        except (OSError, ValueError, AttributeError):
            detail = None
        raise PhotoError(detail if isinstance(detail, str) and detail else says) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise PhotoError(says) from None


def on_the_device(host: str, client: str, passed_on: bool) -> bool:
    return client in ("127.0.0.1", "::1") and host.rsplit(":", 1)[0] in ("127.0.0.1", "localhost") and not passed_on


def may_look(host: str, client: str, passed_on: bool) -> bool:
    """Whether this caller may see what the Inspection Camera sees, by that tool's own rule."""
    if on_the_device(host, client, passed_on):
        return True
    try:
        return json.loads(fetch(f"{CAMERA}/api/access", 2.0)).get("others") is True
    except (PhotoError, ValueError, AttributeError):
        return False


def in_files() -> list[dict]:
    """The photos in the device's Files, the newest first."""
    try:
        listing = json.loads(fetch(f"{LAUNCHER}/api/files", 3.0))["files"]
        return [{"name": str(f["name"])[:120], "time": float(f["time"]), "size": int(f["size"])} for f in listing[:2000]
                if str(f["name"]).lower().endswith((".jpg", ".jpeg", ".png")) and int(f["size"]) <= MOST_BYTES][:200]
    except (ValueError, KeyError, TypeError):
        raise PhotoError("The device's Files do not answer. Try again in a moment.") from None


def from_files(name: str) -> bytes:
    if not isinstance(name, str) or not 0 < len(name) <= 120 or "/" in name or "\\" in name or name.startswith("."):
        raise PhotoError("Choose a photo from the list.")
    return check(fetch(f"{LAUNCHER}/api/files/{urllib.parse.quote(name, safe='')}"))


def from_camera() -> bytes:
    return check(fetch(f"{CAMERA}/api/still.jpg", 9.0, "The Inspection Camera does not answer. It has to be installed and running on this device."))


class Photo:
    """The photo in use now, and how it lies on the thermal picture: two places marked in both."""

    def __init__(self, folder: Path) -> None:
        self.file, self.facts_file = folder / "photo.bin", folder / "photo.json"
        self.n, self.align, self.live = 0, None, False
        try:
            kept = json.loads(self.facts_file.read_text())
            self.live = isinstance(kept, dict) and kept.get("live") is True
            self.set_align(kept if isinstance(kept, dict) and "photo" in kept else None)
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def there(self) -> bool:
        return self.file.is_file()

    def data(self) -> bytes | None:
        try:
            return self.file.read_bytes()
        except OSError:
            return None

    def put(self, data: bytes, live: bool = False, again: bool = False) -> None:
        """A new photo. again: from the camera that the last one came from, which has not moved, so it lies as that did."""
        check(data)
        self.live = live or self.live           # said before the picture is there, so that nobody gets it in between
        tmp = self.file.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(self.file)
        self.live = live
        self.n += 1
        self.set_align(self.align if again and live else None)

    def set_align(self, align: dict | None) -> None:
        """{"photo": [[x, y], [x, y]], "thermal": [[x, y], [x, y]], "aspect": w / h}, in fractions of each picture."""
        if align is not None:
            clean = {}
            for side in ("photo", "thermal"):
                pts = align.get(side)
                if not isinstance(pts, list) or len(pts) != 2 or not all(
                        isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and -1 <= v <= 2 for v in p) for p in pts):
                    raise PhotoError("Mark two places in both pictures.")
                clean[side] = [[round(float(v), 4) for v in p] for p in pts]
                if abs(pts[0][0] - pts[1][0]) + abs(pts[0][1] - pts[1][1]) < 0.1:
                    raise PhotoError("The two places are too close together. Choose two that are far apart.")
            aspect = align.get("aspect")
            if isinstance(aspect, bool) or not isinstance(aspect, (int, float)) or not 0.1 <= aspect <= 10:
                raise PhotoError("Mark two places in both pictures.")
            align = {**clean, "aspect": round(float(aspect), 4)}
        self.align = align
        self.facts_file.write_text(json.dumps({**(align or {}), "live": self.live}))

    def remove(self) -> None:
        self.file.unlink(missing_ok=True)
        self.facts_file.unlink(missing_ok=True)
        self.align, self.live = None, False
        self.n += 1

    def view(self) -> dict | None:
        return {"n": self.n, "align": self.align, "live": self.live} if self.there else None
