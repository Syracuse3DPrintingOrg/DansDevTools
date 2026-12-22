"""What the results mean, in one large word and a sentence that says what to do."""

from __future__ import annotations

from .store import drive_name

# What the marks on a card's label promise: steady writing in MB/s, and for the A classes 4 KiB reads and writes a second.
CLASSES = [("Class 10", 10), ("U1", 10), ("V10", 10), ("U3", 30), ("V30", 30), ("V60", 60), ("V90", 90)]
APPS = [("A1", 1500, 500), ("A2", 4000, 2000)]
DOING = {"quick": "Testing", "full": "Testing every block of", "check": "Checking", "speed": "Measuring", "erase": "Erasing", "write": "Writing to", "backup": "Backing up", "clone": "Copying", "put": "Copying files to", "download": "Downloading"}
NAMES = {"quick": "Quick Test", "full": "Full Test", "check": "Check Without Changes", "speed": "Speed Test", "erase": "Erase", "write": "Write an Image", "backup": "Backup", "clone": "Copy Drive to Drive", "put": "Copy Files", "download": "Download"}


def size(n: float | None) -> str:
    """As it is printed on the drive: 1000 bytes to a kB."""
    if n is None:
        return "unknown size"
    for unit, big in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= big:
            v = n / big
            return f"{v:.0f} {unit}" if v >= 100 or abs(v - round(v)) < 0.05 else f"{v:.1f} {unit}"
    return f"{n:.0f} bytes"


def rate(n: float | None) -> str:
    return f"{n / 1e6:.0f} MB/s" if n and n >= 1e7 else f"{(n or 0) / 1e6:.1f} MB/s"


def classes(r: dict) -> list[dict]:
    """[{"name", "ok", "needs", "got"}] for the marks a card can carry."""
    worst = r.get("write_worst") or 0
    out = [{"name": n, "ok": worst >= need * 1e6, "needs": f"{need} MB/s at its slowest", "got": rate(worst)} for n, need in CLASSES if n != "V10"]
    fast = r.get("write", 0) >= 10e6
    out += [{"name": n, "ok": r.get("random_read", 0) >= reads and r.get("random_write", 0) >= writes and fast, "needs": f"{reads} small reads and {writes} small writes a second",
             "got": f"{r.get('random_read', 0):.0f} and {r.get('random_write', 0):.0f}"} for n, reads, writes in APPS]
    return out


def result(v: dict) -> dict:
    """{"tone", "word", "title", "text", "next": [...]} for a piece of work that has ended. `next` names what the page offers."""
    r, kind, drive = v["result"], v["kind"], drive_name(v["drive"])
    claims = size(v["drive"].get("size"))
    if v["state"] == "stopped":
        half = v["firm"] or kind in ("write", "clone", "erase", "full", "quick", "speed")
        return {"tone": "warn", "word": "STOPPED", "title": f"{NAMES.get(kind, 'The work')} was stopped", "text": f"What was on {drive} is gone or unfinished. Write it again, or erase it for use." if half else "The drive was not changed.", "next": ["again", "format"] if half else ["again"]}
    if v["state"] == "failed":
        word = {"gone": "PULLED OUT", "bad": "FAILED", "small": "TOO SMALL", "locked": "LOCKED", "source": "BAD IMAGE", "full": "NO ROOM"}.get(v["why"], "NOT DONE")
        return {"tone": "bad", "word": word, "title": f"{NAMES.get(kind, 'The work')} did not finish", "text": v["says"], "next": ["test", "again"] if v["why"] == "bad" else ["again"]}
    verdict = r.get("verdict")
    if verdict == "good":
        slow = r.get("slow") or []
        tested = "Every block was written and read back" if kind == "full" else "Every block was read" if kind == "check" else f"{r.get('samples', 0)} places all over it were written and read back"
        extra = f" It is much slower in {len(slow)} place{'s' if len(slow) > 1 else ''}, which is how wear begins." if slow else ""
        if kind == "check":
            return {"tone": "warn" if slow else "ok", "word": "READS WELL", "title": "All of it can be read", "text": f"{tested} at {rate(r.get('read'))}. Nothing was changed.{extra} This does not show a fake: Quick Test does.", "next": ["backup"]}
        return {"tone": "warn" if slow else "ok", "word": "GENUINE" if kind == "quick" else "PASS", "title": f"It holds the {claims} it claims", "text": f"{tested}, at {rate(r.get('write'))} writing and {rate(r.get('read'))} reading.{extra}" + (" Full Test looks at every block for wear." if kind == "quick" else ""),
                "next": ["format", "write"] + (["full"] if kind == "quick" else [])}
    if verdict == "fake":
        real = r.get("real")
        how = "What is written past that lands on top of what is already there." if r.get("how") == "wraps" else "What is written past that is lost, without a word."
        return {"tone": "bad", "word": "FAKE", "title": f"It holds {size(real)}, not {claims}" if real else f"It does not hold the {claims} it claims", "text": f"{how} Files on it will be damaged once it fills up. Return it, and keep this report.", "next": ["report"]}
    if verdict == "short":
        return {"tone": "bad", "word": "FAILED", "title": f"Only the first {size(r.get('real'))} of {claims} works", "text": "Past that everything gives an error. It is either broken or a fake. Do not use it.", "next": ["report"]}
    if verdict == "dead":
        return {"tone": "bad", "word": "FAILED", "title": "Nothing written to it comes back", "text": "It takes data and keeps none of it. Many cards do this at the end of their life, to protect what they hold: old files may still be readable. Do not use it.", "next": ["report"]}
    if verdict == "bad":
        many = " So many places failed that the rest was not tested." if r.get("given_up") else ""
        if kind == "check":
            return {"tone": "bad", "word": "FAILING", "title": f"{size(r.get('bad_bytes'))} of it cannot be read", "text": f"Copy off what matters now: Back Up goes round the bad places. Then replace it.{many}", "next": ["backup", "report"]}
        if kind == "erase":
            return {"tone": "bad", "word": "WORN OUT", "title": f"{size(r.get('bad_bytes'))} did not come back as zeros", "text": "Parts of the drive no longer take data, and what was there may still be. Destroy it if that matters.", "next": ["report"]}
        lost = f"{size(r['bad_bytes'])} of it lost what was written." if r.get("bad_bytes") else "Some of what was written did not come back."
        return {"tone": "bad", "word": "WORN OUT", "title": "It has bad places", "text": f"{lost} The size is real, but it is failing: do not trust it with anything.{many}", "next": ["report"] + (["full"] if kind == "quick" else [])}
    if verdict == "measured":
        got = [c["name"] for c in classes(r) if c["ok"]]
        cap = " This socket tops out near 40 MB/s with this drive, so it may do better in a USB 3 reader." if v["drive"].get("speed") == 480 and (r.get("read", 0) > 33e6 or r.get("write", 0) > 33e6) else ""
        return {"tone": "ok" if "Class 10" in got else "warn", "word": f"{r['write'] / 1e6:.0f} MB/s", "title": f"As fast as {', '.join(got)} ask" if got else "Slower than Class 10, which asks for 10 MB/s", "text": f"Writes {rate(r['write'])}, never below {rate(r['write_worst'])}. Reads {rate(r['read'])}.{cap}", "next": ["format", "write"]}
    if verdict == "written":
        out = "Take it out: it is ready." if r.get("ejected") else "Eject it before you pull it out."
        first = " Its first start uses the settings you gave." if r.get("settings") else ""
        return {"tone": "ok", "word": "READY", "title": f"{v['about'].get('title') or v['about'].get('image', 'The image')} is on it", "text": f"{size(r['bytes'])} written, and every byte read back and compared.{first} {out}", "next": [] if r.get("ejected") else ["eject"]}
    if verdict in ("saved", "copied"):
        lost = r.get("lost")
        warn = f" {size(lost)} of the drive could not be read and is zeros in the copy." if lost else ""
        if verdict == "copied":
            return {"tone": "warn" if lost else "ok", "word": "COPIED", "title": "The second drive is the same as the first", "text": f"{size(r['bytes'])} copied, and every byte read back and compared.{warn} Do not use both in one machine: they carry the same identity.", "next": []}
        return {"tone": "warn" if lost else "ok", "word": "BACKED UP", "title": r.get("file", "The backup is stored"), "text": f"{size(r['bytes'])} packed into {size(r['packed'])}, then unpacked and compared.{warn}", "next": []}
    if verdict == "erased":
        fs = {"exfat": "exFAT", "fat32": "FAT32", "ext4": "ext4"}.get(r.get("fs", ""), "")
        return {"tone": "ok", "word": "ERASED", "title": f"Empty, formatted as {fs}" if fs else "Empty", "text": ("Every byte was overwritten with zeros and read back. Flash memory keeps spare blocks no program can reach: destroy the drive if what was on it must never be found." if v["about"].get("whole") else "The old files are gone from its tables, but a recovery program could still find them. Full Erase overwrites them.") + ("" if fs else " Format it before using it."), "next": [] if fs else ["format"]}
    if verdict == "stored":
        n = r.get("copied", 0)
        return {"tone": "ok", "word": "COPIED", "title": f"{n} file{'s' if n != 1 else ''} on the drive", "text": "The drive can be pulled.", "next": []}
    return {"tone": "", "word": "DONE", "title": NAMES.get(kind, "Done"), "text": "", "next": []}


def health(smart: dict) -> dict:
    """A disk's own report (smartctl's JSON) as {"known", "tone", "title", "text", "facts"}."""
    passed = (smart.get("smart_status") or {}).get("passed")
    rows = {r.get("id"): r for r in ((smart.get("ata_smart_attributes") or {}).get("table") or []) if isinstance(r, dict)}
    nvme = smart.get("nvme_smart_health_information_log") or {}

    def raw(ident: int):
        v = ((rows.get(ident) or {}).get("raw") or {}).get("value")
        return v if isinstance(v, int) else None
    if passed is None and not rows and not nvme:
        return {"known": False, "tone": "", "title": "This drive does not report on itself", "text": "Cards and most sticks have no such report. A test shows how it is.", "facts": []}
    hours, temp = (smart.get("power_on_time") or {}).get("hours"), (smart.get("temperature") or {}).get("current")
    moved, waiting, lost, crc = raw(5), raw(197), raw(198), raw(199)
    worn = nvme.get("percentage_used")
    facts = [[n, v] for n, v in (("Model", smart.get("model_name")), ("Serial", smart.get("serial_number")), ("Switched on for", f"{hours} hours" if isinstance(hours, int) else None), ("Temperature", f"{temp} °C" if isinstance(temp, int) else None),
             ("Bad sectors replaced", moved), ("Sectors waiting to be replaced", waiting), ("Sectors lost", lost), ("Cable errors", crc), ("Wear used up", f"{worn} %" if isinstance(worn, int) else None), ("Media errors", nvme.get("media_errors"))) if v is not None]
    if passed is False:
        return {"known": True, "tone": "bad", "title": "The drive says it is about to fail", "text": "Copy off what matters now, and replace it.", "facts": facts}
    if waiting or lost or nvme.get("media_errors"):
        return {"known": True, "tone": "bad", "title": "The drive has lost sectors", "text": "Parts of it can no longer be read. Copy off what matters, and replace it.", "facts": facts}
    if moved or isinstance(worn, int) and worn >= 90:
        return {"known": True, "tone": "warn", "title": "The drive shows wear", "text": f"It has replaced {moved} bad sectors with spare ones. Keep a copy of what is on it." if moved else "Most of its life is used up. Keep a copy of what is on it.", "facts": facts}
    return {"known": True, "tone": "ok", "title": "The drive reports no trouble", "text": "That is what the drive says of itself. A full test shows more.", "facts": facts}
