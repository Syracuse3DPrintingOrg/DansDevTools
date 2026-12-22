"""What each key is and does, for any deck size. No hardware and no network here.

A layout belongs to a deck size (6, 15 or 32 keys) and has pages: "home", one for each tool that offers keys
("tool:workbench"), and any that somebody made ("page:<id>"). Each is a list of keys, longer than the deck when it has
to be. Until somebody changes one it is automatic: home has a key for every tool, a tool's page every key it offers.

Two places are not free. On every page but home the first key is Home, so there is always a way back. When a page is
longer than the deck, its last key is More."""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .icons import Icons
from .render import TONES, Look

SIZES = {6: (3, 2), 8: (4, 2), 15: (5, 3), 32: (8, 4)}
TOOL = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
PLACE = re.compile(r"^(home|tool:[a-z][a-z0-9-]{1,40}|page:[0-9a-f]{8})$")
MOST_KEYS, MOST_PAGES, MOST_UNDO = 160, 40, 40
SHOWS = ("both", "icon", "label")
# What the device itself does at a key. (name, icon, tone, what it is)
DEVICE = {"screenshot": ("Picture", "camera", "teal", "A picture of the screen, into Files and the job that collects"),
          "screen": ("Screen Off", "monitor-off", "teal", "The screen off, and on again"),
          "brighter": ("Brighter", "sun", "light", "The deck's keys, 20 % brighter"),
          "dimmer": ("Dimmer", "sun-dim", "light", "The deck's keys, 20 % dimmer"),
          "sleep": ("Deck Off", "moon", "nav", "The deck dark, until a key is pressed"),
          "clock": ("Clock", "clock", "nav", "The time and the day")}


class LayoutError(ValueError):
    """What to tell the person."""


class Stale(LayoutError):
    """Somebody else changed the layout in the meantime."""


def words(value, most: int) -> str:
    return "".join(c for c in " ".join(value.split()) if c.isprintable())[:most] if isinstance(value, str) else ""


# One key as it is kept --------------------------------------------------------------------------------


def clean(raw, icons: Icons) -> dict | None:
    """A key from the editor or from the file, with only what is known in it. None for one that is empty or makes no sense."""
    if not isinstance(raw, dict):
        return None
    do, out = raw.get("do"), {}
    if do == "tool" and isinstance(raw.get("tool"), str) and TOOL.match(raw["tool"]):
        out = {"do": do, "tool": raw["tool"]}
    elif do == "press" and isinstance(raw.get("tool"), str) and TOOL.match(raw["tool"]) and isinstance(raw.get("id"), str) and 0 < len(raw["id"]) <= 200:
        out = {"do": do, "tool": raw["tool"], "id": raw["id"]}
    elif do == "page" and isinstance(raw.get("page"), str) and PLACE.match(raw["page"]):
        out = {"do": do, "page": raw["page"]}
    elif do == "device" and raw.get("what") in DEVICE:
        out = {"do": do, "what": raw["what"]}
    else:
        return None
    if words(raw.get("was"), 40):
        out["was"] = words(raw["was"], 40)             # its name when it was put there, for when its tool does not answer
    if words(raw.get("label"), 40):
        out["label"] = words(raw["label"], 40)
    if raw.get("icon") and icons.known(raw["icon"]):
        out["icon"] = raw["icon"]
    if raw.get("tone") in TONES:
        out["tone"] = raw["tone"]
    if raw.get("show") in SHOWS[1:]:
        out["show"] = raw["show"]
    return out


# What is on the device now -------------------------------------------------------------------------------


@dataclass
class Now:
    """What the keys are drawn from (world.World makes one)."""
    tools: list[dict]
    offers: dict[str, dict | None]           # for each tool that offers keys: its answer, or None
    open: str = ""                           # the tool on the screen
    screen_off: bool = False
    at: float = 0.0

    def tool(self, name: str) -> dict | None:
        return next((t for t in self.tools if t["name"] == name), None)

    def offered(self, name: str) -> list[dict]:
        keys = (self.offers.get(name) or {}).get("keys")
        return [k for k in keys[:64] if isinstance(k, dict) and isinstance(k.get("id"), str) and 0 < len(k["id"]) <= 200] if isinstance(keys, list) else []


@dataclass(frozen=True)
class Key:
    look: Look = Look()
    action: tuple = ()                       # ("open", tool), ("go", page), ("more", n), ("press", tool, id), ("device", what)
    index: int | None = None                 # its place in the page's list; None for Home and More


def look_of(key: dict, now: Now, pages: dict, icons: Icons) -> tuple[Look, tuple]:
    """How a key looks and what it does, at this moment."""
    do, label, detail, icon, tone, state, hold, big, action = key["do"], "", "", "", "neutral", "action", False, "", ()
    if do == "tool":
        t = now.tool(key["tool"])
        label, icon, tone = t["title"] if t else key.get("was", key["tool"]), f"tool:{key['tool']}", "tool"
        if not t:
            state, detail = "down", "Not here"
        else:
            state, action = "open" if now.open == t["name"] else "up" if t.get("up") else "down", ("open", t["name"])
            detail = "" if t.get("up") else "No answer"
    elif do == "press":
        k = next((k for k in now.offered(key["tool"]) if k["id"] == key["id"]), None)
        label = key.get("was") or key["id"]
        if k is None:
            state, detail, icon = "unknown", "No answer" if not now.offers.get(key["tool"]) else "Not here", icons.pick("", "neutral")
        else:
            tone = k.get("tone") if k.get("tone") in TONES else "neutral"
            state = k.get("state") if k.get("state") in ("on", "off", "action") else "action" if "state" not in k else "unknown"
            label, detail, hold, icon = words(k.get("label"), 40) or label, words(k.get("detail"), 24), k.get("hold") is True, icons.pick(k.get("icon"), tone)
            action = ("press", key["tool"], key["id"])
    elif do == "page":
        page = pages.get(key["page"])
        name = key["page"].partition(":")[2]
        t = now.tool(name) if key["page"].startswith("tool:") else None
        label = "Home" if key["page"] == "home" else page.get("name") if page and page.get("name") else t["title"] if t else key.get("was", "Page")
        icon = "house" if key["page"] == "home" else f"tool:{name}" if t else page.get("icon") if page and page.get("icon") else "folder"
        tone = "nav"
        if key["page"] == "home" or t or page is not None:
            action = ("go", key["page"])
        else:
            state, detail = "down", "Not here"
    elif do == "device":
        label, icon, tone, _ = DEVICE[key["what"]]
        action = ("device", key["what"])
        if key["what"] == "clock":
            local = time.localtime(now.at or time.time())
            big, label, icon, action = time.strftime("%H:%M", local), time.strftime("%a %b ", local) + str(local.tm_mday), "", ()
        elif key["what"] == "screen" and now.screen_off:
            label, icon, state = "Screen On", "monitor", "on"
    icon = key.get("icon") or icon
    return Look(label=key.get("label") or label, detail=detail, icon=icon, tone=key.get("tone") or tone, state=state, hold=hold, show=key.get("show", "both"),
                big="" if key.get("icon") else big, version=icons.version(icon)), action


# A page on a deck ---------------------------------------------------------------------------------------------


def automatic(place: str, now: Now) -> list[dict]:
    """The keys of a page that nobody has changed."""
    if place == "home":
        return [{"do": "tool", "tool": t["name"], "was": t["title"]} for t in now.tools]
    if place.startswith("tool:"):
        name = place[5:]
        return [{"do": "press", "tool": name, "id": k["id"], "was": words(k.get("label"), 40)} for k in now.offered(name)]
    return []


def shape(place: str, count: int, slots: int, asked: int = 1) -> tuple[int, int, int]:
    """(keys before the free ones, free keys on each page, pages)"""
    first = 0 if place == "home" else 1
    if asked <= 1 and count <= slots - first:
        return first, slots - first, 1
    per = max(1, slots - first - 1)
    return first, per, max(2 if asked > 1 else 1, asked, -(-count // per))


def lay(place: str, keys: list, slots: int, page: int, now: Now, pages: dict, icons: Icons, asked: int = 1) -> tuple[list[Key], int, int]:
    """(a Key for every key of the deck, which page this is, of how many)"""
    first, per, many = shape(place, len(keys), slots, asked)
    page %= many
    out = [Key(Look("Home", icon="house", tone="nav"), ("go", "home"))] if first else []
    for i in range(page * per, (page + 1) * per):
        key = keys[i] if i < len(keys) else None
        look, action = look_of(key, now, pages, icons) if key else (Look(), ())
        out.append(Key(look, action, i))
    if many > 1:
        out.append(Key(Look("More", f"{page + 1} of {many}", "ellipsis", "nav"), ("more", (page + 1) % many)))
    return out, page, many


# What is kept -----------------------------------------------------------------------------------------------------


class Layouts:
    """The layouts, in one file. Every change is one step that can be taken back."""

    def __init__(self, path: Path, icons: Icons) -> None:
        self.path, self.icons, self.lock = path, icons, threading.RLock()
        self.rev, self.sizes, self.before = 1, {}, []
        try:
            raw = json.loads(path.read_text())
            self.rev = max(1, int(raw["rev"]))
            self.sizes = {int(n): self._pages(pages) for n, pages in raw["sizes"].items() if int(n) in SIZES}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _pages(self, raw) -> dict[str, dict]:
        out = {}
        for place, page in raw.items():
            if PLACE.match(place) and isinstance(page, dict) and isinstance(page.get("keys"), list):
                asked = page.get("pages")
                out[place] = {"keys": trimmed([clean(k, self.icons) for k in page["keys"][:MOST_KEYS]]), "pages": asked if isinstance(asked, int) and 1 <= asked <= 20 else 1}
                if place.startswith("page:"):
                    out[place]["name"] = words(page.get("name"), 40) or "Page"
                    if page.get("icon") and self.icons.known(page["icon"]):
                        out[place]["icon"] = page["icon"]
        return out

    def pages(self, slots: int) -> dict[str, dict]:
        with self.lock:
            return self.sizes.get(slots, {})

    def page(self, slots: int, place: str, now: Now) -> tuple[list, int, bool]:
        """(its keys, pages asked for, whether it is automatic)"""
        with self.lock:
            page = self.pages(slots).get(place)
            return (automatic(place, now), 1, True) if page is None else (list(page["keys"]), page["pages"], False)

    def exists(self, slots: int, place: str, now: Now) -> bool:
        return place == "home" or place in self.pages(slots) or place.startswith("tool:") and bool(now.offered(place[5:]))

    def used_images(self) -> set[str]:
        with self.lock:
            return {k["icon"] for pages in self.sizes.values() for p in pages.values() for k in [*filter(None, p["keys"]), p] if k.get("icon", "").startswith("image:")}

    def tools_on(self, slots: int, place: str) -> set[str]:
        """The tools whose keys are on this page: these have to be asked how they are."""
        with self.lock:
            page = self.pages(slots).get(place)
            out = {k["tool"] for k in page["keys"] if k and k["do"] == "press"} if page else set()
            return out | ({place[5:]} if place.startswith("tool:") else set())

    # Changing ---------------------------------------------------------------------------------------------

    def change(self, slots: int, body: dict, now: Now) -> dict:
        """One change from the editor: {"rev", "do", ...}. Answers what the editor should show next: {"place", "page"}."""
        if slots not in SIZES:
            raise LayoutError("There is no such deck.")
        with self.lock:
            if body.get("rev") != self.rev:
                raise Stale("The keys were changed somewhere else in the meantime. They are shown as they are now: try again.")
            if body.get("do") == "undo":
                if not self.before:
                    raise LayoutError("There is nothing to take back.")
                self.sizes = self.before.pop()
                self._save()
                return {}
            was = copy.deepcopy(self.sizes)
            try:
                out = self._change(self.sizes.setdefault(slots, {}), slots, body, now)
            except Exception:
                self.sizes = was
                raise
            self.before = [*self.before, was][-MOST_UNDO:]
            self._save()
            return out

    def _change(self, pages: dict, slots: int, body: dict, now: Now) -> dict:
        do, place = body.get("do"), body.get("place")
        if do == "new":
            name = words(body.get("name"), 40)
            if not name:
                raise LayoutError("Give the page a name.")
            if sum(p.startswith("page:") for p in pages) >= MOST_PAGES:
                raise LayoutError(f"{MOST_PAGES} pages is the most.")
            place = f"page:{uuid.uuid4().hex[:8]}"
            pages[place] = {"name": name, "keys": [], "pages": 1}
            if self.icons.known(body.get("icon")):
                pages[place]["icon"] = body["icon"]
            return {"place": place}
        if not isinstance(place, str) or not PLACE.match(place) or not self.exists(slots, place, now):
            raise LayoutError("That page is not there any more.")
        if do == "reset":
            if place.startswith("page:"):
                raise LayoutError("Only Home and the tools' pages can be automatic.")
            pages.pop(place, None)
            return {}
        if do == "delete":
            if not place.startswith("page:"):
                raise LayoutError("Home and the tools' pages cannot be deleted.")
            del pages[place]
            for page in pages.values():                    # the keys that led there go too
                page["keys"] = trimmed([None if k and k["do"] == "page" and k["page"] == place else k for k in page["keys"]])
            return {"place": "home"}
        if do == "rename":
            if not place.startswith("page:"):
                raise LayoutError("Home and the tools' pages keep their names.")
            pages[place]["name"] = words(body.get("name"), 40) or pages[place]["name"]
            if body.get("icon") and self.icons.known(body["icon"]):
                pages[place]["icon"] = body["icon"]
            return {}
        # From here on it is about the keys: a page that was automatic becomes the person's own, as it looks now.
        page = pages.get(place)
        if page is None:
            if place == "home" and not now.tools:
                raise LayoutError("The tools on this device are not known yet. Try again in a moment.")
            page = pages[place] = {"keys": automatic(place, now), "pages": 1}
        keys, per = page["keys"], shape(place, len(page["keys"]), slots, page["pages"])
        if do == "longer":
            if per[1] * per[2] >= MOST_KEYS - slots:
                raise LayoutError("This page is as long as it can be.")
            page["pages"] = per[2] + 1
            return {"page": page["pages"] - 1}
        if do == "shorter":
            many = page["pages"] = max(1, per[2] - 1)
            if shape(place, len(keys), slots, many)[2] >= per[2]:
                raise LayoutError("There are keys on the last page. Move or remove them first.")
            return {}
        room = max(per[1] * per[2], len(keys))
        at = place_in(body.get("at"), room)
        keys += [None] * (room - len(keys))
        if do == "set":
            key = clean(body.get("key"), self.icons)
            if key is None:
                raise LayoutError("That cannot be put on a key.")
            if key["do"] == "page" and not self.exists(slots, key["page"], now):
                raise LayoutError("That page is not there any more.")
            keys[at] = key
        elif do == "clear":
            keys[at] = None
        elif do == "move":
            to = place_in(body.get("to"), room)
            keys[at], keys[to] = keys[to], keys[at]
        else:
            raise LayoutError("Choose what to change.")
        page["keys"], page["pages"] = trimmed(keys), per[2]
        return {}

    def _save(self) -> None:
        self.rev += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rev": self.rev, "sizes": self.sizes}, indent=1) + "\n")
        os.replace(tmp, self.path)


def place_in(value, room: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < room:
        raise LayoutError("There is no such key on this page.")
    return value


def trimmed(keys: list) -> list:
    while keys and keys[-1] is None:
        keys.pop()
    return keys


def physical(slot: int, slots: int, turned: bool) -> int:
    """The key a slot lands on: with the deck turned 180 degrees, the order runs backwards."""
    return slots - 1 - slot if turned else slot
