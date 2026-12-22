"""Answer / with the host name and uptime, and /healthz with ok. Standard library only."""

import argparse
import html
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            body, kind = b"ok", "text/plain"
        elif self.path == "/":
            with open("/proc/uptime") as f:
                minutes = int(float(f.read().split()[0]) // 60)
            body = (f"<!doctype html><title>Hello bench</title><h1>{html.escape(socket.gethostname())}</h1>"
                    f"<p>Up {minutes} minutes.</p>").encode()
            kind = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
