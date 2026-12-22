"""What Home Assistant's states mean for the screen: what is playing, and what is on a shelf."""

from __future__ import annotations

MAX_ITEMS = 60
LIVE = {"playing": "playing", "buffering": "playing", "paused": "paused", "on": "on", "idle": "on"}


def _text(value, most: int = 200) -> str:
    return " ".join(str(value).split())[:most] if value not in (None, "None") else ""


def _number(value) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= 100 else None


def playing(cfg: dict, states: dict) -> dict:
    """{state, title, subtitle, where, kind, volume, volume_max, volume_entity, muted, art}.

    volume is None when nothing can be turned up or down. art is the cover's
    path on Home Assistant; the page is given only whether there is one.
    """
    st = states.get(cfg["player"] or cfg["summary"]) or {}
    a = st.get("a") or {}
    if cfg["summary"]:
        state = st.get("s") if st.get("s") in ("playing", "paused", "on") else "off"
        return {"state": state, "title": _text(a.get("title")), "subtitle": _text(a.get("subtitle")),
                "where": _text(a.get("where"), 60), "kind": "tv" if a.get("kind") == "tv" else "music",
                "volume": _number(a.get("volume")), "volume_max": _number(a.get("volume_max")) or 100.0,
                "volume_entity": _text(a.get("volume_entity")), "muted": a.get("muted") in (True, "True"),
                "art": _text(a.get("art") or a.get("picture"), 1000)}
    level = a.get("volume_level")
    return {"state": LIVE.get(st.get("s"), "off"), "title": _text(a.get("media_title") or a.get("app_name")),
            "subtitle": _text(a.get("media_artist") or a.get("media_series_title") or a.get("media_album_name")),
            "where": _text(a.get("friendly_name"), 60),
            "kind": "tv" if a.get("media_content_type") in ("tvshow", "movie", "video", "episode") else "music",
            "volume": round(level * 200) / 2 if isinstance(level, (int, float)) and 0 <= level <= 1 else None,
            "volume_max": cfg["volume_max"], "volume_entity": cfg["player"],
            "muted": a.get("is_volume_muted") is True,
            "art": _text(a.get("entity_picture_local") or a.get("entity_picture"), 1000)}


def items(value) -> list[dict]:
    """A shelf's things to play: a list of {title, subtitle, id}, or "title|subtitle|id" joined with ";;"."""
    out = []
    if isinstance(value, str):
        rows = []
        for part in value.split(";;"):
            bits = part.split("|")
            if len(bits) >= 3:
                rows.append({"title": bits[0], "subtitle": "|".join(bits[1:-1]), "id": bits[-1]})
    else:
        rows = [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []
    for row in rows[:MAX_ITEMS]:
        title, ident = _text(row.get("title"), 120), str(row.get("id") or "").strip()
        if title and 0 < len(ident) <= 500:
            out.append({"title": title, "subtitle": _text(row.get("subtitle"), 120), "id": ident})
    return out


def shelves(cfg: dict, states: dict) -> list[dict]:
    return [{"name": s["name"], "items": items(((states.get(s["entity"]) or {}).get("a") or {}).get(s["attribute"]))}
            for s in cfg["shelves"]]


def turn(now: float, top: float, clicks: int, click: float) -> float:
    """The volume after turning the dial, by the rules a volume knob needs.

    One click is the smallest step and more at once are a whole point each,
    so a slow turn is fine and a quick one gets there. Up is at most 6 points
    a message and stops at top (a volume already past top holds there). Down
    has no limit.
    """
    move = click if abs(clicks) == 1 else max(1.0, click) * abs(clicks)
    if clicks > 0:
        return min(now + min(move, 6.0), max(now, top))
    return max(0.0, now - move)
