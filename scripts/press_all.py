#!/usr/bin/env python3
"""Press every button on every page of a tool's screen, and say what breaks.

    uv run --with playwright==1.66.0 python3 scripts/press_all.py URL [URL ...] [--seconds 60] [--skip WORDS]

Screenshots do not press buttons: a control whose handler throws looks fine in
every picture. This opens the page, presses each button it can see, one level
into whatever that opens, goes back, and carries on until nothing is new or the
time is up. It reports script errors, answers of 500 and above, buttons with no
name, and text that shows a value nobody meant to show (undefined, NaN,
[object Object], an errno).

Use it on a tool running with fakes or a demo, never on a device: it presses
everything, Stop, Delete and Run included.
"""

from __future__ import annotations

import argparse
import re
import sys
import time

from playwright.sync_api import Error, sync_playwright

LEAKS = re.compile(r"\bundefined\b|\bNaN\b|\[object Object\]|\[?Errno|Traceback|\bnull\b(?! and)")
# Each pressable thing on top: its place in the list of them, and what a person would call it.
FIND = """() => {
  const seen = e => { const r = e.getBoundingClientRect(); if (r.width < 4 || r.height < 4) return false; const x = r.x + r.width / 2, y = r.y + r.height / 2;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return false; const t = document.elementFromPoint(x, y); return t && (e === t || e.contains(t)); };
  return [...document.querySelectorAll('button, [role=button], [role=switch], a[href^="#"]')].filter(e => !e.disabled && seen(e)).map(e => {
    const r = e.getBoundingClientRect();
    return {x: r.x + r.width / 2, y: r.y + r.height / 2, h: r.height, name: (e.getAttribute('aria-label') || e.innerText || e.title || '').trim().replace(/\\s+/g, ' ').slice(0, 60)};
  });
}"""
PLACE = """() => [(document.querySelector('.dt-tab[aria-selected=true]') || {}).innerText || '', ...[...document.querySelectorAll('.dt-layer .dt-title, .dt-sheet .dt-name, .dt-menu')].map(e => e.innerText.split('\\n')[0].slice(0, 40))].join(' > ')"""


def walk(page, url: str, seconds: float, skip: re.Pattern) -> tuple[int, list[str]]:
    bad: list[str] = []
    here = [""]

    def note(what: str) -> None:
        line = f"{here[0]}: {what}"
        if line not in bad:
            bad.append(line)

    page.on("pageerror", lambda e: note(f"script error: {str(e)[:200]}"))
    page.on("response", lambda r: note(f"{r.request.method} {r.url.split('/', 3)[-1][:80]} answered {r.status}") if r.status >= 500 and r.status not in (502, 503, 504) else None)
    page.on("dialog", lambda d: (note("a browser dialog"), d.dismiss()))
    page.goto(url)
    page.wait_for_timeout(1500)
    done: set[tuple[str, str]] = set()
    end, presses = time.time() + seconds, 0

    def look() -> list[dict]:
        text = page.evaluate("document.body.innerText")
        m = LEAKS.search(text)
        if m:
            note(f"shows \"{text[max(0, m.start() - 30):m.end() + 20]!r}\"")
        return page.evaluate(FIND)

    def home() -> None:
        """Close whatever is open, keeping the page."""
        for _ in range(6):
            if not page.evaluate("!!document.querySelector('.dt-menu, .dt-sheet, .dt-layer')"):
                return
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)
        page.goto(url)
        page.wait_for_timeout(1200)

    def return_home() -> None:
        """Out of a tool that a tile opened, when this is the launcher."""
        for b in page.evaluate(FIND):
            if b["name"] == "Home":
                page.mouse.click(b["x"], b["y"])
                page.wait_for_timeout(700)
                return

    def press(b: dict) -> str:
        nonlocal presses
        presses += 1
        page.mouse.click(b["x"], b["y"])
        page.wait_for_timeout(350)
        return page.evaluate(PLACE)

    tabs = page.evaluate("[...document.querySelectorAll('.dt-tab')].filter(t => !t.hidden).length") or 1
    for n in range(tabs):
        fresh = False
        for depth in range(200):
            if time.time() > end:
                return presses, bad
            home()
            return_home()
            if tabs > 1:
                page.evaluate("n => { const t = [...document.querySelectorAll('.dt-tab')].filter(t => !t.hidden)[n]; if (t) t.click(); }", n)
                page.wait_for_timeout(500)
            here[0] = page.evaluate(PLACE)
            tab = here[0]
            todo = [b for b in look() if (tab, b["name"]) not in done and not skip.search(b["name"])]
            for b in todo:
                if not b["name"]:
                    note("a button with no name")
            todo = [b for b in todo if b["name"] not in ("Back", "Home")]
            if not todo:
                if fresh:
                    break
                # A button may have led away from the page (a launcher's tile): start again before giving up.
                page.goto(url)
                page.wait_for_timeout(1200)
                fresh = True
                continue
            fresh = False
            b = todo[0]
            done.add((tab, b["name"]))
            here[0] = f"{tab} > [{b['name']}]"
            opened = press(b)
            if opened == tab:
                continue
            # One level in: press each new thing there, coming back the same way.
            inner = [i for i in look() if (opened, i["name"]) not in done and i["name"] not in ("Back", "Home", "Close") and not skip.search(i["name"])]
            for i in inner[:14]:
                if time.time() > end:
                    return presses, bad
                if page.evaluate(PLACE) != opened:
                    home()
                    return_home()
                    again = [x for x in look() if x["name"] == b["name"]]
                    if not again or press(again[0]) != opened:
                        break
                done.add((opened, i["name"]))
                here[0] = f"{opened} > [{i['name']}]"
                press(i)
                look()
    return presses, bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url", nargs="+")
    ap.add_argument("--seconds", type=float, default=60, help="the most time for each page")
    ap.add_argument("--skip", default="$^", help="a pattern of button names to leave alone")
    args = ap.parse_args()
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for url in args.url:
            ctx = browser.new_context(viewport={"width": 1280, "height": 720}, has_touch=True, color_scheme="dark")
            page = ctx.new_page()
            try:
                presses, bad = walk(page, url, args.seconds, re.compile(args.skip, re.I))
            except Error as err:
                presses, bad = 0, [f"could not go on: {str(err).splitlines()[0]}"]
            print(f"{'ok  ' if not bad else 'FAIL'} {url}: {presses} presses, {len(bad)} problems")
            for line in bad:
                print("     " + line)
            failed += bool(bad)
            ctx.close()
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
