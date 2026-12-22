#!/usr/bin/env python3
"""Drive the touch kit's gallery with real touches and say what does not work.

    uv run --with playwright==1.66.0 python3 scripts/touch_check.py [--shots DIR]

It serves this repository on a free loopback port, opens
benchkit/touch/gallery.html at 1280x720 in Chromium with the kiosk add-on
(ddtlib/kiosk_ext) loaded, and uses the DevTools protocol's touch events, which
move the focus and scroll as a finger does. Takes about half a minute.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "ddtlib" / "kiosk_ext"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Finger:
    """Touches through the DevTools protocol."""

    def __init__(self, page):
        self.page, self.cdp = page, page.context.new_cdp_session(page)

    def send(self, kind, points):
        self.cdp.send("Input.dispatchTouchEvent", {
            "type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]})

    def tap(self, x, y):
        self.send("touchStart", [(x, y)])
        self.page.wait_for_timeout(40)
        self.send("touchEnd", [])

    def on(self, selector, nth=0):
        b = self.page.locator(selector).nth(nth).bounding_box()
        self.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)

    def drag(self, a, b, steps=12, wait=12):
        self.send("touchStart", [a])
        for i in range(1, steps + 1):
            self.send("touchMove", [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)])
            self.page.wait_for_timeout(wait)
        self.send("touchEnd", [])

    def pinch(self, x, y, start, stop, steps=12):
        self.send("touchStart", [(x - start, y), (x + start, y)])
        for i in range(1, steps + 1):
            d = start + (stop - start) * i / steps
            self.send("touchMove", [(x - d, y), (x + d, y)])
            self.page.wait_for_timeout(12)
        self.send("touchEnd", [])

    def hold(self, x, y, ms=700):
        self.send("touchStart", [(x, y)])
        self.page.wait_for_timeout(ms)
        self.send("touchEnd", [])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--shots", type=Path, help="save a picture of each page here")
    args = ap.parse_args()
    failed: list[str] = []

    def check(what, ok, got=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({got})" if not ok and got != "" else ""))
        if not ok:
            failed.append(what)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/benchkit/touch/gallery.html"
    with sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        ctx = p.chromium.launch_persistent_context(
            profile, headless=True, channel="chromium", viewport={"width": 1280, "height": 720}, has_touch=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--use-gl=swiftshader"])
        page = ctx.pages[0]
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url + "?page=list")
        page.wait_for_selector(".dt-item")
        f = Finger(page)
        js, wait = page.evaluate, page.wait_for_timeout

        def shot(name):
            if args.shots:
                args.shots.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(args.shots / f"{name}.png"))

        shot("list")
        f.drag((600, 500), (600, 180))
        wait(900)
        top = js("list.el.scrollTop")
        check("a list scrolls with a finger", top > 200, top)
        wait(1200)
        check("live updates keep the place", abs(js("list.el.scrollTop") - top) < 2, js("list.el.scrollTop"))
        check("scrolling opens nothing", js("taps.length") == 0 and js("document.querySelectorAll('.dt-layer').length") == 0)
        js("list.el.scrollTop = 0")
        wait(600)
        for _ in range(8):   # row 2 changes twice a second: a slow tap on it must still count
            b = page.locator(".dt-item").nth(1).bounding_box()
            f.send("touchStart", [(b["x"] + 200, b["y"] + 20)])
            wait(330)
            f.send("touchEnd", [])
            wait(120)
            js("document.querySelector('.dt-layer .dt-icon') && document.querySelector('.dt-layer .dt-icon').click()")
            wait(160)
        check("no tap is lost on a row that changes", js("taps.length") == 8, js("taps.length"))
        b = page.locator(".dt-item").nth(3).bounding_box()
        f.hold(b["x"] + 200, b["y"] + 20)
        wait(100)
        check("a hold opens the row's menu", js("!!document.querySelector('.dt-menu')"))
        check("and is not also a tap", js("document.querySelectorAll('.dt-layer').length") == 0)
        shot("menu")
        f.tap(1100, 60)
        wait(100)
        check("a tap outside closes the menu", js("!document.querySelector('.dt-menu')"))
        b = page.locator(".dt-item").nth(2).bounding_box()
        f.tap(b["x"] + 200, b["y"] + 20)
        wait(300)
        check("a tap opens the detail page", js("!!document.querySelector('.dt-layer')"))
        f.drag((5, 400), (300, 410), steps=8)
        wait(200)
        check("a swipe from the left edge goes back", js("!document.querySelector('.dt-layer')"))

        f.drag((900, 400), (500, 405), steps=6, wait=8)
        wait(700)
        check("a swipe goes to the next page", js("pages.now()") == "chart", js("pages.now()"))
        wait(500)
        shot("chart")
        f.pinch(600, 300, 60, 240)
        wait(400)
        seen = js("window.seen")
        check("a pinch zooms the chart", bool(seen) and 300 < seen[1] - seen[0] < 1500, seen)
        f.drag((700, 300), (400, 300))
        wait(1800)   # it coasts for a moment, then tells the page where it stopped
        moved = js("window.seen")
        check("a drag moves the chart", moved[0] > seen[0] + 50, [seen, moved])
        check("and stays on its page", js("pages.now()") == "chart")
        f.tap(640, 300)
        wait(150)
        check("a tap reads the values", js("!document.querySelector('.dt-chart-read').hidden"))
        shot("chart-zoomed")
        f.tap(640, 300)
        wait(80)
        f.tap(640, 300)
        wait(500)
        check("a double tap shows everything", js("window.seen[1] - window.seen[0]") > 2900, js("window.seen"))

        f.on(".dt-tab", 2)
        wait(400)
        shot("form")
        f.on(".dt-form .dt-input")
        wait(500)
        key = js("getComputedStyle(document.documentElement).getPropertyValue('--ddt-keyboard')")
        check("the keyboard opens for a text box", key.endswith("px"), key)
        size = js("getComputedStyle(document.getElementById('screen')).fontSize")
        shot("keyboard")
        kb = page.locator("ddt-keyboard").bounding_box()
        # Row 3 of the letters: a s d f g h j k l; the closed shadow root is hit by position.
        row = kb["y"] + 6 + 56 * 2 + 31
        for n in range(3):
            f.tap(640 - 2.6 * 120 + n * 120, row)
            wait(60)
        typed = js("document.querySelector('.dt-form .dt-input').value")
        check("keys type into it", len(typed) == 3, typed)
        check("the text keeps its size", size == js("getComputedStyle(document.getElementById('screen')).fontSize"))
        box = js("document.querySelector('.dt-form .dt-input').getBoundingClientRect().bottom")
        check("the box stays above the keyboard", box < kb["y"], [box, kb["y"]])
        page.keyboard.press("x")
        wait(200)
        wait(1500)   # a finger's focus counts again once the keys have been quiet
        check("a real key closes the keyboard", js("getComputedStyle(document.documentElement).getPropertyValue('--ddt-keyboard')") == "")
        f.on(".dt-select")
        wait(200)
        shot("select")
        f.on(".dt-menu-item", 1)
        wait(200)
        # A selector the browser does not understand drops its whole rule without a word: compare what was written with what was kept.
        lost = js("""(async () => { const text = await (await fetch('touch.css')).text(); const css = new CSSStyleSheet(); css.replaceSync(text);
            const own = text.replace(/\\/\\*[^]*?\\*\\//g, ''); const wrote = [...own.matchAll(/([^{};]+)\\{/g)].map(m => m[1].trim()).filter(s => s && !/^(@|from$|to$|\\d+%)/.test(s));
            return wrote.filter(s => { try { document.querySelector(s.replace(/&/g, '*')); return false; } catch (e) { return true; } }); })()""")
        check("the browser understands every rule of the kit", not lost, lost[:3])
        sizes = js("[...document.querySelectorAll('input.dt-input')].filter(e => e.offsetHeight).map(e => e.offsetHeight)")
        check("text boxes are a finger's height", bool(sizes) and min(sizes) >= 44, sizes)
        check("a pick list picks", js("form.values().kind") == "tcp")
        check("fields follow what was picked", js("[...document.querySelectorAll('.dt-field')].filter(e => !e.hidden && /Baud/.test(e.textContent)).length") == 0)
        check("a missing value is said in words", js("form.check()") is False and "Fill this in." in js("document.querySelector('.dt-form').textContent"))

        f.on(".dt-tab", 3)
        wait(300)
        shot("empty")
        f.on(".dt-empty .dt-btn")
        wait(600)
        check("a question opens with the keyboard", js("getComputedStyle(document.documentElement).getPropertyValue('--ddt-keyboard')").endswith("px"))
        shot("prompt")
        top = page.locator(".dt-sheet").bounding_box()
        check("its sheet fits above the keyboard", top["y"] >= 0 and top["y"] + top["height"] <= page.locator("ddt-keyboard").bounding_box()["y"] + 1, top)
        js("f.close()")
        got = js("""() => { const seen = []; window.addEventListener('message', e => { if (e.data && e.data.ddt) seen.push(e.data.ddt + ':' + (e.data.phase || '')); }); window.edge = seen; return 1; }""")
        f.drag((640, 6), (640, 320))
        wait(200)
        edge = js("window.edge")
        check("a pull from the top edge is told to the launcher", edge[:1] == ["pull:start"] and edge[-1] == "pull:end" or "pull:start" in edge and "pull:end" in edge, edge[:4])
        f.on(".dt-sysbar [aria-label=Help]")
        wait(200)
        check("help opens", js("!!document.querySelector('.dt-help-row')"))
        shot("help")
        # A page of short panels scrolls from wherever the finger lands, on a panel too.
        js("""(() => { const b = document.createElement('div'); b.id = 'tall'; b.className = 'dt-scroll'; b.style.cssText = 'position:fixed;inset:0;z-index:99;height:100%';
            for (let i = 0; i < 9; i++) b.innerHTML += '<section class="dt-panel"><div class="dt-panel-body"><p style="height:160px">Panel</p></div></section>';
            document.getElementById('screen').appendChild(b); })()""")
        wait(200)
        f.drag((640, 600), (640, 200), steps=10)
        wait(500)
        moved = js("document.getElementById('tall').scrollTop")
        js("document.getElementById('tall').remove()")
        check("a drag that begins on a panel scrolls the page around it", moved > 200, moved)

        # In the launcher's frame, a tool that went to another page of its own still speaks to the launcher.
        other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
        threading.Thread(target=other.serve_forever, daemon=True).start()
        outer = page.context.new_page()
        outer.goto(f"http://127.0.0.1:{other.server_port}/LICENSE" if (ROOT / "LICENSE").exists() else f"http://127.0.0.1:{other.server_port}/README.md")
        outer.evaluate("""u => { window.heard = []; addEventListener('message', e => heard.push(e.data.title || e.data.ddt));
            document.body.innerHTML = ''; const f = document.createElement('iframe'); f.src = u; f.style.cssText = 'width:1200px;height:680px'; document.body.append(f); }""",
                       f"http://127.0.0.1:{server.server_port}/benchkit/touch/gallery.html?in=launcher")
        outer.wait_for_timeout(900)
        outer.frames[1].evaluate("location.href = location.pathname + '?in=launcher&again=1'")
        outer.wait_for_timeout(900)
        outer.evaluate("heard.length = 0")
        outer.frames[1].evaluate("window.DDTTouch.notify('Still here')")
        outer.wait_for_timeout(200)
        heard = outer.evaluate("heard")
        outer.close()
        other.shutdown()
        check("a tool that reloads itself still reaches the launcher", "Still here" in heard, heard)

        # Last, on a fresh page: a quick swipe from the list to the chart, and at once a tap on another tab.
        counted = 0
        for _ in range(3):
            page.reload()
            wait(700)
            js("pages.show(document.querySelector('.dt-tab') && 'list')")
            wait(300)
            f.drag((900, 400), (400, 402), steps=5, wait=8)
            wait(500)
            f.on(".dt-tab", 2)
            wait(250)
            counted += js("pages.now()") not in ("list", "chart")
        check("the tap after a quick swipe counts", counted == 3, counted)
        check("no script errors", not errors, errors[:3])
        ctx.close()
    server.shutdown()
    print(f"{len(failed)} failed" if failed else "all well")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
