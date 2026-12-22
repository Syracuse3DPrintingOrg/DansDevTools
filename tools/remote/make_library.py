#!/usr/bin/env python3
"""Make ir_remote/library.json.gz, the remotes that come with the tool, from a clone of Flipper-IRDB.

    git clone --filter=blob:none https://github.com/Lucaslhm/Flipper-IRDB.git /tmp/irdb
    python3 make_library.py /tmp/irdb

Flipper-IRDB is under CC0-1.0, which allows passing it on, but only from commit 2319685 (August 2025): its README says
that what was there before is not covered. So a file is taken only when neither its content, nor its path, nor its name
existed before that commit. The _Converted_ folder, which comes from other collections, is left out as well.
"""

from __future__ import annotations

import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

from ir_remote import formats
from ir_remote.codes import CodeError

FROM = "2319685f2cbf0cd3f809609622cade14d24fb819"
KIND = {"TVs": "tv", "Audio_and_Video_Receivers": "audio", "SoundBars": "audio", "Speakers": "audio", "CD_Players": "audio", "LED_Lighting": "light", "Fans": "fan", "ACs": "ac"}
WHAT = {"TVs": "Television", "Audio_and_Video_Receivers": "Receiver", "SoundBars": "Sound Bar", "Speakers": "Speaker", "CD_Players": "CD Player", "LED_Lighting": "Light", "Fans": "Fan",
        "ACs": "Air Conditioner", "Projectors": "Projector", "Heaters": "Heater", "Streaming_Devices": "Streaming Box", "Air_Purifiers": "Air Purifier", "Fireplaces": "Fireplace",
        "Monitors": "Monitor", "DVB-T": "Tuner", "DVD_Players": "DVD Player", "Vacuum_Cleaners": "Vacuum Cleaner", "Toys": "Toy", "Touchscreen_Displays": "Display", "Miscellaneous": "Other", "Computers": "Computer", "Clocks": "Clock", "Digital_Signs": "Digital Sign", "Cameras": "Camera",
        "Converters": "Converter", "Picture_Frames": "Picture Frame", "Humidifiers": "Humidifier", "Consoles": "Console", "Head_Units": "Head Unit", "Whiteboards": "Whiteboard", "KVMs": "KVM"}
# Not to be tried out from a list: a lift for people, and other people's hotel rooms.
NOT = ("Handicap_Ceiling_Lifts/", "TVs/Hotels/")


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=false", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def tree(repo: str, commit: str) -> list[tuple[str, str]]:
    rows = [line.split("\t", 1) for line in git(repo, "ls-tree", "-r", commit).splitlines()]
    return [(meta.split()[2], path) for meta, path in rows if path.endswith(".ir")]


def words(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_]+", " ", text)).strip()


def main() -> None:
    repo = sys.argv[1]
    head = git(repo, "rev-parse", "origin/HEAD").strip()
    old = tree(repo, FROM)
    blobs, paths, names = {b for b, _ in old}, {p for _, p in old}, {p.rsplit("/", 1)[-1].lower() for _, p in old}
    out, seen, left = [], set(), 0
    for blob, path in tree(repo, head):
        if path.startswith(("_Converted_", *NOT)) or blob in blobs or path in paths or path.rsplit("/", 1)[-1].lower() in names:
            continue
        try:
            keys, _ = formats.from_flipper(git(repo, "cat-file", "blob", blob))
        except (CodeError, UnicodeDecodeError):
            left += 1
            continue
        folder, *middle, file = path[:-3].split("/")
        raw = sum(len(k["signal"].get("data", ())) for k in keys)
        same = json.dumps(sorted(json.dumps(k["signal"], sort_keys=True) for k in keys))
        if len(keys) < 3 or raw > 12_000 or same in seen:
            left += 1
            continue
        seen.add(same)
        maker = words(middle[0]) if middle else ""
        model = words(file)
        if maker and model.lower().startswith(maker.lower()):
            model = model[len(maker):].strip(" -") or maker
        out.append({"maker": maker[:40], "model": model[:60], "what": WHAT.get(folder, words(folder)), "kind": KIND.get(folder, "other"),
                    "keys": [[k["name"], k["signal"]] for k in keys]})
    out.sort(key=lambda r: ((r["maker"] or r["model"]).lower(), r["what"], r["model"].lower()))
    data = {"source": "Flipper-IRDB", "url": "https://github.com/Lucaslhm/Flipper-IRDB", "licence": "CC0-1.0", "commit": head, "remotes": out}
    to = Path(__file__).parent / "ir_remote" / "library.json.gz"
    to.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(), 9, mtime=0))
    print(f"{len(out)} remotes, {sum(len(r['keys']) for r in out)} keys, {to.stat().st_size} bytes. {left} files left out.")


if __name__ == "__main__":
    main()
