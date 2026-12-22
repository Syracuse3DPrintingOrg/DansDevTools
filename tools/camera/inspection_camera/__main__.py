import argparse
import logging

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="camera", description="An inspection station from a USB microscope or webcam")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8890)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # Frames are JPEG already: squeezing them again would take a core and save nothing.
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2,
                ws_per_message_deflate=False, ws_max_size=65536)


if __name__ == "__main__":
    main()
