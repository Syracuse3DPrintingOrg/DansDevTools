import threading
import urllib.request
from http.server import ThreadingHTTPServer

from hello_bench.__main__ import Handler


def test_the_pages_answer():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert urllib.request.urlopen(base + "/healthz").read() == b"ok"
        assert b"<h1>" in urllib.request.urlopen(base + "/").read()
    finally:
        server.shutdown()
