"""What changed between two snapshots, and a snapshot as one page to print or send."""

from __future__ import annotations

import html
import time

from . import health, obd, vin as vins
from .uds import unit_name

HEAD = ("05", "0C", "42", "07", "09", "2F", "46")
STYLE = """body{font:15px/1.45 system-ui,sans-serif;color:#1b1b1b;max-width:46em;margin:2em auto;padding:0 1em}h1{font-size:1.5em;margin:0}h2{font-size:1.05em;margin:1.4em 0 .4em;border-bottom:1px solid #bbb}
p{margin:.3em 0}.big{font-size:1.35em;font-weight:600;border-left:6px solid #888;padding:.3em .7em;margin:.8em 0}.ok{border-color:#2e7d32}.warn{border-color:#c77700}.bad{border-color:#b3261e}
table{border-collapse:collapse;width:100%}td{padding:.2em .6em .2em 0;vertical-align:top;border-bottom:1px solid #e4e4e4}td:first-child{white-space:nowrap}small{color:#555}ul{margin:.2em 0 .5em 1.2em;padding:0}@media print{body{margin:0}}"""


def number(n: int) -> str:
    return {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}.get(n, str(n))


def day(t: float) -> str:
    # Written out, so that nobody reads March 4 as April 3.
    d = time.localtime(t)
    return f"{time.strftime('%B', d)} {d.tm_mday}" + (f", {d.tm_year}" if d.tm_year != time.localtime().tm_year else "")


def _software(s: dict) -> dict[str, str]:
    out = {unit_name(x["unit"]): ", ".join(x["calibration"]) for x in s.get("software") or [] if x["calibration"]}
    for u in ((s.get("modules") or {}).get("units")) or []:
        for label, text in u["identity"]:
            if "Software" in label or "Part" in label:
                out[f"{u['name']}, {label.lower()}"] = text
    return out


def compare(new: dict, old: dict, us: bool) -> dict:
    """{"says", "since", "rows": [{"tone", "says"}]}: what is different, the worst first."""
    a, b = {c["code"]: c for c in old["codes"]}, {c["code"]: c for c in new["codes"]}
    came, went = [c for c in b if c not in a], [c for c in a if c not in b]
    rows = []
    if came:
        rows.append({"tone": "bad" if any(b[c]["urgency"] == "stop" for c in came) else "warn", "says": f"New: {health.join(came)}."})
    if went:
        rows.append({"tone": "ok", "says": f"Gone: {health.join(went)}."})
    if new["monitors"]["light"] != old["monitors"]["light"]:
        rows.append({"tone": "bad" if new["monitors"]["light"] else "ok", "says": "The check engine light is " + ("on now, and was off." if new["monitors"]["light"] else "off now, and was on.")})
    t0, t1 = old["monitors"]["tests"], new["monitors"]["tests"]
    lost, done = [k for k in t1 if t0.get(k) and not t1[k]], [k for k in t1 if t0.get(k) is False and t1[k]]
    name = lambda ks: health.join([health.said(k) for k in ks])  # noqa: E731
    if lost:
        rows.append({"tone": "warn", "says": f"Self-tests that have to run again: {name(lost)}. The codes were cleared, or the battery was disconnected."})
    if done:
        rows.append({"tone": "ok", "says": f"Self-tests finished since: {name(done)}."})
    va, vb = old.get("values") or {}, new.get("values") or {}
    for key, least, what in (("07", 8, "The fuel correction on bank 1 went from {a} to {b}."), ("09", 8, "The fuel correction on bank 2 went from {a} to {b}.")):
        if all(isinstance(v.get(key), (int, float)) for v in (va, vb)) and abs(vb[key] - va[key]) >= least:
            rows.append({"tone": "warn" if abs(vb[key]) > abs(va[key]) else "ok", "says": what.format(a=obd.show(key, va[key], us), b=obd.show(key, vb[key], us))})
    sa, sb = _software(old), _software(new)
    for k in sb:
        if k in sa and sa[k] != sb[k]:
            rows.append({"tone": "", "says": f"{k[0].upper() + k[1:]} has other software or is another part: {sb[k]}, and it was {sa[k]}."})
    if all(isinstance(v.get("A6"), (int, float)) for v in (va, vb)) and vb["A6"] > va["A6"]:
        rows.append({"tone": "", "says": f"Driven {obd.show('A6', vb['A6'] - va['A6'], us)} in between."})
    today = time.localtime(old["t"])[:3] == time.localtime(new["t"])[:3]
    since = f"{time.strftime('%H:%M', time.localtime(old['t']))} the same day" if today else day(old["t"])
    if came:
        says = f"{number(len(came)).capitalize()} new code{'s' * (len(came) != 1)} since {since}"
    elif went:
        says = f"{number(len(went)).capitalize()} code{'s' * (len(went) != 1)} gone since {since}"
    else:
        says = f"{'The same codes' if b else 'No codes,'} as {'at' if today else 'on'} {since}"
    return {"says": says, "since": old["t"], "rows": rows, "with": old["id"]}


def parts(snap: dict, car: dict, change: dict | None, us: bool, with_vin: bool) -> list[tuple[str, list]]:
    """The report as (heading, lines), for both forms. A line is text, a pair, or (text, [list])."""
    out: list[tuple[str, list]] = []
    v = snap["verdict"]
    head = [v["says"], *v["extra"]]
    who = [["Car", car["name"]], ["Date", f"{day(snap['t'])}, {time.strftime('%H:%M', time.localtime(snap['t']))}"]]
    if car["vin"]:
        who.append(["VIN", car["vin"] if with_vin else vins.mask(car["vin"])])
    if isinstance(snap["values"].get("A6"), (int, float)):
        who.append(["Odometer", obd.show("A6", snap["values"]["A6"], us)])
    out.append(("", who + head))
    if snap["codes"]:
        rows = []
        for c in snap["codes"]:
            rows.append((f"{c['full']}  {c['name']} ({c['kind_says'].split(':')[0].lower()}). {c['says']}", ([f"Likely: {c['why'][0]}"] if c["why"] else []) + c["check"][:2]))
        out.append((f"Codes ({len(snap['codes'])})", rows + [f["says"] for f in snap["frames"] if f.get("says")]))
    out.append(("Inspection", [snap["readiness"]["says"]] + ([("To finish the self-tests:", snap["readiness"]["drive"])] if snap["readiness"]["drive"] else [])))
    if change and change["rows"]:
        out.append((change["says"], [r["says"] for r in change["rows"]]))
    values = [[obd.PIDS[k].name, obd.show(k, snap["values"][k], us)] for k in HEAD if k in snap["values"]]
    if values:
        out.append(("Values at That Moment", values))
    m = snap.get("modules")
    if m and m["units"]:
        out.append(("Modules", [m["says"]] + [[u["name"], ", ".join(f"{c['full']} ({c['words'] or c['state']})" for c in u["codes"]) if u["codes"] else "No faults" if u["codes"] is not None else u["why"]] for u in m["units"]]))
    if snap.get("note"):
        out.append(("Note", [snap["note"]]))
    return out


def as_text(snap: dict, car: dict, change: dict | None, us: bool, with_vin: bool = False) -> str:
    lines = ["VEHICLE REPORT", "", snap["verdict"]["answer"].upper(), ""]
    for title, rows in parts(snap, car, change, us, with_vin):
        if title:
            lines += ["", title, "-" * len(title)]
        for r in rows:
            if isinstance(r, list):
                lines.append(f"{r[0] + ':':<26}{r[1]}")
            elif isinstance(r, tuple):
                lines += [r[0], *(f"  * {x}" for x in r[1])]
            else:
                lines.append(r)
    return "\n".join(lines) + "\n"


def as_html(snap: dict, car: dict, change: dict | None, us: bool, with_vin: bool = False) -> str:
    e = html.escape
    out = [f"<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\"><title>{e(car['name'])}, {day(snap['t'])}</title><style>{STYLE}</style>",
           f"<h1>Vehicle Report</h1><p class=\"big {snap['verdict']['tone']}\">{e(snap['verdict']['answer'])}</p>"]
    for title, rows in parts(snap, car, change, us, with_vin):
        if title:
            out.append(f"<h2>{e(title)}</h2>")
        table = False
        for r in rows:
            if isinstance(r, list) != table:
                table = not table
                out.append("<table>" if table else "</table>")
            if isinstance(r, list):
                out.append(f"<tr><td>{e(r[0])}</td><td>{e(r[1])}</td></tr>")
            elif isinstance(r, tuple):
                out.append(f"<p>{e(r[0])}</p><ul>{''.join(f'<li>{e(x)}</li>' for x in r[1])}</ul>")
            else:
                out.append(f"<p>{e(r)}</p>")
        if table:
            out.append("</table>")
    out.append("<p><small>Read over the car's diagnostic socket. It says what the car knows, and a car does not know about its tires, brakes or rust.</small></p></html>")
    return "".join(out)
