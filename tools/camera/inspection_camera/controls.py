"""The picture controls a camera offers, in the words and the order a person looks for them.

V4L2 numbers the usual ones; a camera may add its own, which keep the name it
gives. Turning a control that the camera is setting by itself first puts the
camera's hand off it: that is what somebody moving a slider means.
"""

from __future__ import annotations

EXPOSURE_AUTO, EXPOSURE, FOCUS, FOCUS_AUTO, ZOOM = 0x9A0901, 0x9A0902, 0x9A090A, 0x9A090C, 0x9A090D
WB_AUTO, WB, GAIN_AUTO, GAIN, HUE_AUTO, HUE = 0x98090C, 0x98091A, 0x980912, 0x980913, 0x980919, 0x980903
BRIGHTNESS, BRIGHTNESS_AUTO, TORCH, LAMP1, LAMP2 = 0x980900, 0x980920, 0x9C0908, 0x980925, 0x980926

GROUPS = ["Light", "Focus", "Exposure", "Colour", "Picture", "View", "More"]
# id: (key for the page, what it is called, group, how the value reads)
KNOWN = {
    TORCH: ("light", "Light", "Light", ""), LAMP1: ("light", "Light", "Light", ""), LAMP2: ("light2", "Second Light", "Light", ""),
    FOCUS_AUTO: ("focus-auto", "Auto Focus", "Focus", ""), FOCUS: ("focus", "Focus", "Focus", ""),
    EXPOSURE_AUTO: ("exposure-auto", "Auto Exposure", "Exposure", ""), EXPOSURE: ("exposure", "Exposure Time", "Exposure", "ms10"),
    GAIN_AUTO: ("gain-auto", "Auto Gain", "Exposure", ""), GAIN: ("gain", "Gain", "Exposure", ""),
    0x98091C: ("backlight", "Backlight Compensation", "Exposure", ""), 0x980918: ("mains", "Anti-Flicker", "Exposure", ""),
    0x9A0903: ("rate-first", "Lower Frame Rate in Low Light", "Exposure", ""),
    WB_AUTO: ("white-auto", "Auto White Balance", "Colour", ""), WB: ("white", "White Balance", "Colour", "K"),
    0x980902: ("saturation", "Saturation", "Colour", ""), HUE_AUTO: ("hue-auto", "Auto Hue", "Colour", ""), HUE: ("hue", "Hue", "Colour", ""),
    BRIGHTNESS: ("brightness", "Brightness", "Picture", ""), BRIGHTNESS_AUTO: ("brightness-auto", "Auto Brightness", "Picture", ""),
    0x980901: ("contrast", "Contrast", "Picture", ""), 0x98091B: ("sharpness", "Sharpness", "Picture", ""), 0x980910: ("gamma", "Gamma", "Picture", ""),
    ZOOM: ("zoom", "Camera Zoom", "View", ""), 0x9A0908: ("pan", "Pan", "View", ""), 0x9A0909: ("tilt", "Tilt", "View", ""),
}
# A control and the one that sets it by itself, with the value that means "by hand".
AUTO = {EXPOSURE: EXPOSURE_AUTO, GAIN: GAIN_AUTO, FOCUS: FOCUS_AUTO, WB: WB_AUTO, HUE: HUE_AUTO, BRIGHTNESS: BRIGHTNESS_AUTO}
MANUAL = {EXPOSURE_AUTO: 1}
EXPOSURE_WORDS = {0: "Auto", 1: "Manual", 2: "Shutter Priority", 3: "Aperture Priority"}


class ControlError(ValueError):
    pass


def described(raw: list[dict]) -> list[dict]:
    """The camera's list with this tool's words, grouped and in order."""
    out = []
    for c in raw:
        key, name, group, unit = KNOWN.get(c["id"], ("", c["name"], "More", ""))
        if c["kind"] == "int" and c["max"] <= c["min"]:
            continue
        item = {**c, "key": key, "name": name, "group": group, "unit": unit, "auto": AUTO.get(c["id"]) if any(x["id"] == AUTO.get(c["id"]) for x in raw) else None}
        if c["id"] == EXPOSURE_AUTO and c["kind"] == "menu":
            item["options"] = [{**o, "label": EXPOSURE_WORDS.get(o["value"], o["label"])} for o in c["options"]]
        out.append(item)
    order = {k: n for n, k in enumerate(KNOWN)}
    return sorted(out, key=lambda c: (GROUPS.index(c["group"]), order.get(c["id"], 999)))


def fitted(c: dict, value) -> int:
    """A value from the page as one the camera takes, or ControlError."""
    if isinstance(value, bool):
        value = int(value)
    if not isinstance(value, (int, float)) or value != value or abs(value) > 2**31:
        raise ControlError("That is not a value for this control.")
    if c["kind"] == "button":
        return 1
    if c["kind"] == "bool":
        return int(bool(value))
    if c["kind"] == "menu":
        if int(value) not in [o["value"] for o in c.get("options", [])]:
            raise ControlError("The camera has no such choice.")
        return int(value)
    v = max(c["min"], min(c["max"], round(value)))
    return min(c["max"], c["min"] + round((v - c["min"]) / c["step"]) * c["step"])


def steps(raw: list[dict], ident: int, value) -> list[tuple[int, int]]:
    """What to set, in order: the control itself, after the one that would undo it is put to "by hand"."""
    by_id = {c["id"]: c for c in raw}
    c = by_id.get(ident)
    if not c:
        raise ControlError("This camera has no such control.")
    out = []
    boss = by_id.get(AUTO.get(ident, 0))
    if boss:
        hand = MANUAL.get(boss["id"], 0)
        if boss["value"] != hand and (boss["kind"] != "menu" or hand in [o["value"] for o in boss["options"]]):
            out.append((boss["id"], hand))
    out.append((ident, fitted(c, value)))
    return out


def defaults(raw: list[dict]) -> list[tuple[int, int]]:
    """Back to how the camera came: the ones set by hand first, the automatic ones last, so none is refused."""
    bosses = set(AUTO.values())
    plain = [c for c in raw if c["kind"] in ("int", "bool", "menu")]
    return [(c["id"], c["default"]) for c in sorted(plain, key=lambda c: c["id"] in bosses)]
