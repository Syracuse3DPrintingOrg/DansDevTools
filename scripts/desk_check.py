#!/usr/bin/env python3
"""Drive the touch kit's gallery as a web page for a computer and say what does not work.

    uv run --with playwright==1.66.0 python3 scripts/desk_check.py

The gallery is served with the mark benchkit.web.page(desk=True) puts on a tool's
page at "/", and is used with a mouse and a keyboard. Takes a few seconds.
"""

from __future__ import annotations

import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
GALLERY = "/benchkit/touch/gallery.html"


class Desk(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.split("?")[0] != GALLERY:
            return super().do_GET()
        text = (ROOT / GALLERY[1:]).read_text().replace("<html", "<html data-dt-desk", 1)
        data = text.replace("</head>", '<link rel="stylesheet" href="desk.css"></head>', 1).encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    failed = []

    def check(what, ok, got=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({got})" if not ok and got != "" else ""))
        if not ok:
            failed.append(what)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Desk, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}{GALLERY}"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(4000)
        page.goto(base + "?page=list")
        page.wait_for_selector(".dt-item")
        js, wait = page.evaluate, page.wait_for_timeout
        frame = "document.querySelector('.dt')"

        nav, main_ = page.locator(".dt-nav").bounding_box(), page.locator(".dt-main").bounding_box()
        check("the pages are down the side", nav["x"] + nav["width"] <= main_["x"] and nav["height"] > nav["width"] / 2)
        check("the system bar is gone", not page.locator(".dt-sysbar").is_visible())
        first = js("location.href")
        page.locator(".dt-tab").nth(2).click()
        wait(200)
        check("a page has an address", "#page=" in js("location.hash") and js("location.href") != first, js("location.href"))
        page.go_back()
        wait(200)
        check("the browser's Back goes to the page before", js("pages.now()") == "list", js("pages.now()"))

        js("""window.T = window.DDTTouch; window.kitFrame = window.f || window.frame_;""")
        ready = js("typeof f === 'object' && typeof f.open === 'function'")
        check("the gallery's frame can be reached", ready)
        js("""() => { const main = document.querySelector('.dt-page:not([hidden])'); const b = document.createElement('button'); b.id = 'one'; b.textContent = 'one';
            b.style.cssText = 'position:absolute;top:0;right:0;z-index:9'; b.onclick = () => f.open('Detail ' + (window.n = (window.n || 0) + 1), x => { x.textContent = 'Text'; }); main.appendChild(b); }""")
        page.click("#one")
        wait(300)
        layer, main_ = page.locator(".dt-layer").bounding_box(), page.locator(".dt-main").bounding_box()
        check("detail opens beside the list", main_["x"] + main_["width"] <= layer["x"] + 1, (main_, layer))
        page.click("#one")
        wait(300)
        check("the next pick takes its place", page.locator(".dt-layer").count() == 1 and "Detail 2" in page.locator(".dt-layer").inner_text())
        page.keyboard.press("Escape")
        wait(200)
        check("Escape closes it, and the list has its room again", page.locator(".dt-layer").count() == 0
              and not js(f"{frame}.classList.contains('dt-split')"))
        js("() => { f.open('Columns', x => { x.style.gridTemplateColumns = '1fr 1fr'; }); }")
        wait(200)
        check("detail in columns takes the page's place", not js(f"{frame}.classList.contains('dt-split')"))
        page.keyboard.press("Escape")

        js("() => { f.number({title: 'Volts', unit: 'V', value: 5, min: 0, max: 30, digits: 1}).then(v => { window.got = v; }); }")
        page.wait_for_selector(".dt-sheet input")
        wait(120)
        check("a number is typed, not tapped", page.locator(".dt-keypad").count() == 0)
        page.keyboard.type("45")
        page.keyboard.press("Enter")
        check("a number past its limit is refused in words", "most is 30" in page.locator(".dt-sheet").inner_text(), page.locator(".dt-sheet").inner_text())
        page.fill(".dt-sheet input", "12,34")
        page.keyboard.press("Enter")
        wait(100)
        check("a number is rounded to its digits", js("window.got") == 12.3, js("window.got"))

        js("""() => { f.sheet('Form', b => { window.g = T.form(b, [{id: 'n', label: 'Count', type: 'number', min: 1, max: 9, value: 3}], f); }); }""")
        page.fill(".dt-sheet input", "50")
        page.keyboard.press("Tab")
        check("a field keeps its last good number", js("g.values().n") == 3 and page.input_value(".dt-sheet input") == "3")
        page.fill(".dt-sheet input", "7")
        page.keyboard.press("Tab")
        check("a field takes a typed number", js("g.values().n") == 7, js("g.values().n"))
        page.keyboard.press("Escape")

        for width in (1024, 390):
            page.set_viewport_size({"width": width, "height": 800})
            wait(200)
            check(f"nothing hangs out of a window {width} wide", js("document.documentElement.scrollWidth") <= width)
        framed = browser.new_page()
        framed.goto(base + "?in=launcher")
        check("a page of its own is not the launcher's", framed.locator(".dt-desk").count() == 1)
        check("no script errors", not errors, errors[:3])
        browser.close()
    server.shutdown()
    print(f"{len(failed)} failed" if failed else "all well")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
